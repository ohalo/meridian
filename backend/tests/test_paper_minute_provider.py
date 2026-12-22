# -*- coding: utf-8 -*-
"""分钟 K 线 provider：新浪主/东财备、熔断、落缓存、TTL、保留期清理。"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

from flask import Flask

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

_SINA_BARS = [
    {"day": "2026-12-15 10:29:00", "open": "10.0", "high": "10.1",
     "low": "9.9", "close": "10.05", "volume": "1000"},
    {"day": "2026-12-15 10:30:00", "open": "10.05", "high": "10.2",
     "low": "10.0", "close": "10.15", "volume": "1200"},
]
_EM_BARS = [
    "2026-12-15 10:29:00,10.0,10.05,10.1,9.9,1000,10050",
    "2026-12-15 10:30:00,10.05,10.15,10.2,10.0,1200,12180",
]


class MinuteProviderTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self._old_env = {k: os.environ.get(k) for k in
                         ("BACKTEST_BASE_DIR", "BACKTEST_PAPER_DB_PATH")}
        os.environ["BACKTEST_BASE_DIR"] = str(self.base)
        os.environ["BACKTEST_PAPER_DB_PATH"] = str(self.base / "paper.sqlite3")
        app = Flask(__name__)
        app.config.update(DB_TYPE="sqlite",
                          BACKTEST_BASE_DIR=str(self.base), TESTING=True)
        self.app_ctx = app.app_context()
        self.app_ctx.push()

    def tearDown(self):
        self.app_ctx.pop()
        for k, v in self._old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self.tmp.cleanup()

    def _provider(self, interval=1):
        from app.paper.minute_provider import MinuteBarProvider
        return MinuteBarProvider(interval_min=interval)

    def test_sina_primary_and_cache_persist(self):
        import app.paper.minute_provider as mp
        calls = []

        def fake_http(url, referer=""):
            calls.append(url)
            if "sina.cn" in url:
                return list(_SINA_BARS)
                # 注意：fetch 失败时才会走到 eastmoney
            raise AssertionError("eastmoney 不应被调用")

        mp._http_get_json = fake_http
        try:
            p = self._provider()
            bars = p.get_bars("600519.XSHG")
            self.assertEqual(len(bars), 2)
            self.assertEqual(bars[-1]["close"], 10.15)
            self.assertEqual(bars[-1]["datetime"], "2026-12-15 10:30:00")
            self.assertIn("scale=1", calls[0])
            # 落库：直接查缓存表
            from app.paper.db import paper_transaction
            with paper_transaction() as db:
                row = db.fetchone(
                    "SELECT * FROM paper_minute_cache"
                    " WHERE order_book_id='600519.XSHG'"
                    " AND minute_dt='2026-12-15 10:30:00'")
            self.assertEqual(row["close"], 10.15)
        finally:
            import importlib
            importlib.reload(mp)

    def test_eastmoney_fallback(self):
        import app.paper.minute_provider as mp

        def fake_http(url, referer=""):
            if "sina.cn" in url:
                raise OSError("sina down")
            return {"data": {"klines": list(_EM_BARS)}}

        mp._http_get_json = fake_http
        try:
            p = self._provider()
            bars = p.get_bars("600519.XSHG")
            self.assertEqual(len(bars), 2)
            self.assertAlmostEqual(bars[-1]["amount"], 12180.0)
        finally:
            import importlib
            importlib.reload(mp)

    def test_circuit_breaker_and_all_sources_fail(self):
        import app.paper.minute_provider as mp
        mp._http_get_json = lambda url, referer="": (_ for _ in ()).throw(
            OSError("net down"))
        try:
            p = self._provider()
            for _ in range(mp._CIRCUIT_BREAK_THRESHOLD):
                with self.assertRaises(RuntimeError):
                    p.get_bars("600519.XSHG")
            self.assertTrue(p._breaker_open)
            # 熔断打开后不再尝试网络（直接抛 RuntimeError，带 cached=False）
            with self.assertRaises(RuntimeError):
                p.get_bars("600519.XSHG")
        finally:
            import importlib
            importlib.reload(mp)

    def test_ttl_cache_avoids_refetch(self):
        import app.paper.minute_provider as mp
        count = {"n": 0}

        def fake_http(url, referer=""):
            count["n"] += 1
            return list(_SINA_BARS)

        mp._http_get_json = fake_http
        try:
            p = self._provider()
            p.get_bars("600519.XSHG")
            p.get_bars("600519.XSHG")   # TTL 内命中内存
            self.assertEqual(count["n"], 1)
        finally:
            import importlib
            importlib.reload(mp)

    def test_load_cached_and_purge(self):
        import app.paper.minute_provider as mp
        mp._http_get_json = lambda url, referer="": list(_SINA_BARS)
        try:
            p = self._provider()
            p.get_bars("600519.XSHG")
            cached = p.load_cached("2026-12-15", "2026-12-15 00:00:00",
                                   "2026-12-15 23:59:59")
            self.assertEqual(len(cached), 2)
            removed = p.purge(retention_days=0)   # purge 严格「早于今日」；fixture 固定 12-15，系统日期只会前进，恒可清
            self.assertGreaterEqual(removed, 2)
            self.assertEqual(p.load_cached("2026-12-15",
                                           "2026-12-15 00:00:00",
                                           "2026-12-15 23:59:59"), [])
        finally:
            import importlib
            importlib.reload(mp)


@unittest.skipUnless(os.environ.get("PAPER_LIVE_NET") == "1",
                     "真实网络验证需 PAPER_LIVE_NET=1（手动执行）")
class MinuteProviderLiveTestCase(unittest.TestCase):
    def test_live_sina_minute(self):
        from app.paper.minute_provider import MinuteBarProvider
        p = MinuteBarProvider()
        bars = p.get_bars("000300.XSHG")
        self.assertTrue(bars)


if __name__ == "__main__":
    unittest.main()