# -*- coding: utf-8 -*-
"""分钟 K 线缓存 LRU：容量上限逐出 + TTL 语义不变 + 多线程读写安全。

原模块级裸 dict：60s TTL 但无容量上限、无淘汰——(symbol, scale, limit)
键空间随访问增长，长驻 gunicorn worker 内存缓涨。改为 OrderedDict LRU
（_MINUTE_CACHE_MAX_ENTRIES=128，超限 popitem(last=False) 逐出最久未用）
+ threading.Lock（get/move_to_end/popitem 复合操作非原子，GIL 只保单个
dict 操作）+ 写入时顺带清过期键。TTL 命中判定与旧实现逐字一致：
``now - ts < TTL`` 才命中（>= TTL 即 miss）。
"""
import sys
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import jwt
from flask import Flask

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.api import market_data_api as md  # noqa: E402

_FAKE_BARS = [{"datetime": "2026-12-17 10:00:00", "open": 10.0,
               "high": 10.5, "low": 9.8, "close": 10.2,
               "volume": 1000.0, "amount": 10200.0}]


class MinuteKlineCacheHelperTest(unittest.TestCase):
    def setUp(self):
        md._minute_kline_cache.clear()
        self.addCleanup(md._minute_kline_cache.clear)

    def test_evicts_oldest_over_maxsize(self):
        now = time.time()
        for i in range(md._MINUTE_CACHE_MAX_ENTRIES + 5):
            md._minute_cache_put((f"sh{i:06d}", 5, 100), now, "sina", _FAKE_BARS)
        self.assertLessEqual(len(md._minute_kline_cache),
                             md._MINUTE_CACHE_MAX_ENTRIES)
        # 最旧的 5 个被逐出，最新的仍在
        for i in range(5):
            self.assertNotIn((f"sh{i:06d}", 5, 100), md._minute_kline_cache)
        self.assertIn((f"sh{md._MINUTE_CACHE_MAX_ENTRIES + 4:06d}", 5, 100),
                      md._minute_kline_cache)

    def test_lru_get_promotes_key(self):
        now = time.time()
        with patch.object(md, "_MINUTE_CACHE_MAX_ENTRIES", 2):
            md._minute_cache_put(("sh600519", 5, 100), now, "sina", _FAKE_BARS)
            md._minute_cache_put(("sh600000", 5, 100), now, "sina", _FAKE_BARS)
            # 读 600519 → 提升为最近使用；再插新键 → 逐出最久未用的 600000
            self.assertIsNotNone(
                md._minute_cache_get(("sh600519", 5, 100), now))
            md._minute_cache_put(("sh600004", 5, 100), now, "sina", _FAKE_BARS)
            self.assertIn(("sh600519", 5, 100), md._minute_kline_cache)
            self.assertIn(("sh600004", 5, 100), md._minute_kline_cache)
            self.assertNotIn(("sh600000", 5, 100), md._minute_kline_cache)

    def test_ttl_semantics_unchanged(self):
        now = time.time()
        ttl = md._MINUTE_CACHE_TTL_SECONDS
        # 命中判定与旧实现一致：now - ts < TTL
        md._minute_cache_put(("sh600519", 5, 100), now - (ttl - 1),
                             "sina", _FAKE_BARS)
        self.assertIsNotNone(md._minute_cache_get(("sh600519", 5, 100), now))
        # ts 恰好 TTL 秒前 → miss（旧实现 60 < 60 为 False，同判）
        md._minute_cache_put(("sh600000", 5, 100), now - ttl,
                             "sina", _FAKE_BARS)
        self.assertIsNone(md._minute_cache_get(("sh600000", 5, 100), now))
        # 过期读取顺带清掉条目
        self.assertNotIn(("sh600000", 5, 100), md._minute_kline_cache)

    def test_put_sweeps_expired_keys(self):
        now = time.time()
        ttl = md._MINUTE_CACHE_TTL_SECONDS
        md._minute_cache_put(("sh600000", 1, 100), now - ttl - 30,
                             "sina", _FAKE_BARS)
        md._minute_cache_put(("sh600001", 1, 100), now - ttl - 30,
                             "sina", _FAKE_BARS)
        md._minute_cache_put(("sh600519", 5, 100), now, "sina", _FAKE_BARS)
        # 写入时顺带清过期键：两个陈旧条目不残留（长驻 worker 不囤死条目）
        self.assertEqual(list(md._minute_kline_cache),
                         [("sh600519", 5, 100)])

    def test_overwrite_same_key_no_growth(self):
        now = time.time()
        md._minute_cache_put(("sh600519", 5, 100), now, "sina", _FAKE_BARS)
        md._minute_cache_put(("sh600519", 5, 100), now, "eastmoney", [])
        self.assertEqual(len(md._minute_kline_cache), 1)
        entry = md._minute_cache_get(("sh600519", 5, 100), now)
        self.assertEqual(entry[1], "eastmoney")

    def test_concurrent_read_write_safe(self):
        errors = []
        now = time.time()

        def worker(idx):
            try:
                for i in range(300):
                    key = (f"sh{idx:06d}", 1 + (i % 5), 100)
                    md._minute_cache_put(key, now, "sina", _FAKE_BARS)
                    md._minute_cache_get(key, now)
                    md._minute_cache_get(("sh999999", 5, 100), now)
            except BaseException as exc:  # noqa: BLE001
                errors.append(exc)

        threads = [threading.Thread(target=worker, args=(t,))
                   for t in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=60)
        self.assertEqual(errors, [])
        self.assertLessEqual(len(md._minute_kline_cache),
                             md._MINUTE_CACHE_MAX_ENTRIES)
        # 缓存仍可用
        self.assertIsNotNone(
            md._minute_cache_get(("sh000000", 1, 100), time.time()))


class MinuteKlineEndpointTest(unittest.TestCase):
    """端点级：二次命中 cached=True；过期条目重新拉取（TTL 行为不变）。"""

    def setUp(self):
        from app.api.market_data_api import bp_market_data
        app = Flask(__name__)
        app.config.update(SECRET_KEY="test-secret", TESTING=True)
        app.register_blueprint(bp_market_data)
        self.app = app
        self.client = app.test_client()
        md._minute_kline_cache.clear()
        self.addCleanup(md._minute_kline_cache.clear)

    def _headers(self):
        token = jwt.encode(
            {"user_id": 1, "is_admin": True,
             "exp": datetime.now(timezone.utc) + timedelta(hours=1)},
            self.app.config["SECRET_KEY"], algorithm="HS256")
        return {"Authorization": token}

    def _get(self):
        return self.client.get(
            "/api/market-data/minute-kline?symbol=600519&scale=5&limit=100",
            headers=self._headers())

    def test_second_call_served_from_cache(self):
        with patch.object(md, "_fetch_minute_kline_sina",
                          return_value=_FAKE_BARS) as fetcher:
            first = self._get()
            second = self._get()
        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertFalse(first.get_json()["cached"])
        self.assertTrue(second.get_json()["cached"])
        self.assertEqual(second.get_json()["bars"], _FAKE_BARS)
        fetcher.assert_called_once()   # 二次命中不发网络请求

    def test_expired_entry_refetches(self):
        # 预置过期条目（ts 超 TTL）→ 端点视同 miss，重新拉取
        md._minute_cache_put(("sh600519", 5, 100),
                             time.time() - md._MINUTE_CACHE_TTL_SECONDS - 1,
                             "sina", [{"stale": True}])
        with patch.object(md, "_fetch_minute_kline_sina",
                          return_value=_FAKE_BARS) as fetcher:
            resp = self._get()
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(resp.get_json()["cached"])
        self.assertEqual(resp.get_json()["bars"], _FAKE_BARS)
        fetcher.assert_called_once()


if __name__ == "__main__":
    unittest.main()
