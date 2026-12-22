# -*- coding: utf-8 -*-
"""模拟实盘日线 provider：抓取水位防重复抓取 / 源顺序 / 只读连接不抢写锁。

零真实网络（三个源全部 patch）。时间相关的用例一律按 date.today() 相对取日，
避免固定日期在跨日后语义翻转。
"""
import os
import sys
import tempfile
import time
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from flask import Flask

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def _bars_from(start: date, end: date, obid: str, price: float = 10.0):
    """合成 [start, end] 内工作日日线（不含周末）——模拟源的合法应答。"""
    out = []
    day = start
    while day <= end:
        if day.weekday() < 5:
            out.append({"date": day.isoformat(), "open": price, "close": price,
                        "high": price + 0.1, "low": price - 0.1,
                        "volume": 1000.0, "amount": 10000.0})
        day += timedelta(days=1)
    return out


def _recent_weekday(offset: int = 0) -> date:
    """今天往前第 offset 个交易日口径的日期（周末回退到周五）。"""
    day = date.today() - timedelta(days=offset)
    while day.weekday() >= 5:
        day -= timedelta(days=1)
    return day


class _BaseCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self._old_env = {k: os.environ.get(k)
                         for k in ("BACKTEST_BASE_DIR", "BACKTEST_PAPER_DB_PATH")}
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

    def _provider(self):
        from app.paper.data_provider import DailyBarProvider
        return DailyBarProvider()

    def _patch_sources(self, counter, available_until=None):
        """腾讯/新浪恒空（合法空应答），东财给合成日线，按 counter 记调用次数。"""
        import app.paper.data_provider as dp

        def _em(self, obid, start, end):
            counter["eastmoney"] = counter.get("eastmoney", 0) + 1
            limit = available_until or end
            return _bars_from(start, min(end, limit), obid)

        def _empty(name):
            def _fn(self, obid, start, end):
                counter[name] = counter.get(name, 0) + 1
                return []
            return _fn

        return [
            patch.object(dp.DailyBarProvider, "_fetch_tencent", _empty("tencent")),
            patch.object(dp.DailyBarProvider, "_fetch_eastmoney", _em),
            patch.object(dp.DailyBarProvider, "_fetch_sina", _empty("sina")),
        ]

    def _patch_all_empty(self, counter):
        """三个源全部正常应答但无数据（停牌/未来窗口的常态）。"""
        import app.paper.data_provider as dp

        def _empty(name):
            def _fn(self, obid, start, end):
                counter[name] = counter.get(name, 0) + 1
                return []
            return _fn

        return [
            patch.object(dp.DailyBarProvider, "_fetch_tencent", _empty("tencent")),
            patch.object(dp.DailyBarProvider, "_fetch_eastmoney", _empty("eastmoney")),
            patch.object(dp.DailyBarProvider, "_fetch_sina", _empty("sina")),
        ]

    @staticmethod
    def _stack(patchers):
        from contextlib import ExitStack
        stack = ExitStack()
        for p in patchers:
            p.start()
            stack.callback(p.stop)
        return stack

    def _set_mark_age(self, obid, win_start, win_end, fetched_at):
        from app.paper.db import paper_transaction
        with paper_transaction() as db:
            db.replace_into(
                "paper_bar_fetch_mark",
                ["order_book_id", "win_start", "win_end", "source", "fetched_at"],
                (obid, win_start, win_end, "eastmoney", fetched_at))


class FetchMarkTestCase(_BaseCase):
    """抓取水位：窗口末端落在未来/非交易日时不得反复抓全窗口。"""

    def test_future_ending_window_fetches_once_across_runs(self):
        """末端在未来的窗口（get_bar 固定 +10 天）：抓一次记水位，同日再跑零网络。"""
        from app.paper.db import paper_read
        from app.paper.data_provider import _fmt_date

        day = _recent_weekday()
        start, end = day - timedelta(days=60), day + timedelta(days=10)
        counter = {}
        # 行情只发布到 day（窗口末端永远差一截）→ 只能靠水位收敛
        with self._stack(self._patch_sources(counter, available_until=day)):
            bars = self._provider()._ensure_range("000001.XSHE", start, end)
            self.assertIn(day.isoformat(), bars)
            self.assertEqual(counter.get("eastmoney"), 1, msg=counter)

            counter.clear()
            bars2 = self._provider()._ensure_range("000001.XSHE", start, end)
            self.assertIn(day.isoformat(), bars2)
            self.assertEqual(counter, {}, "同日重复取数又跑了网络（水位失效）")

        row = None
        with paper_read() as db:
            row = db.fetchone("SELECT * FROM paper_bar_fetch_mark"
                              " WHERE order_book_id = '000001.XSHE'")
        self.assertIsNotNone(row)
        self.assertEqual(row["win_start"], _fmt_date(start))
        self.assertEqual(row["win_end"], _fmt_date(end))
        self.assertEqual(row["source"], "eastmoney")

    def test_empty_source_answer_also_marks_and_stops_retry(self):
        """三源正常应答但区间无数据（停牌/代码无日线）也是合法结论：不再逐次重试。"""
        day = _recent_weekday()
        start, end = day - timedelta(days=60), day + timedelta(days=10)
        counter = {}
        with self._stack(self._patch_all_empty(counter)):
            self.assertIsNone(self._provider().get_bar("002888.XSHE", day))
            self.assertGreater(counter.get("eastmoney", 0), 0, msg=counter)

            counter.clear()
            # 新实例 = 新一次运行（进程内 None 缓存不参与），水位必须挡住网络
            self.assertIsNone(self._provider().get_bar("002888.XSHE", day))
            self.assertEqual(counter, {}, msg=counter)

    def test_open_window_refetches_after_ttl(self):
        """末端含今天/未来的窗口：水位新鲜时不抓，过期后必须补抓（收盘行情晚到）。"""
        from app.paper import data_provider as dp
        from app.paper.data_provider import _fmt_date

        day = date.today()
        start, end = day - timedelta(days=60), day + timedelta(days=10)
        counter = {}
        # 行情只到 day（今天尚未收盘）→ 窗口末端无 bar，判定只能落在水位上
        with self._stack(self._patch_sources(counter, available_until=day)):
            self._provider()._ensure_range("000001.XSHE", start, end)
            self.assertEqual(counter.get("eastmoney"), 1, msg=counter)

            counter.clear()
            self._provider()._ensure_range("000001.XSHE", start, end)
            self.assertEqual(counter, {}, "水位新鲜时仍抓网络（TTL 未生效）")

            stale = (datetime.now()
                     - timedelta(minutes=dp._MARK_TTL_MINUTES + 10)).isoformat(
                         timespec="seconds")
            self._set_mark_age("000001.XSHE", _fmt_date(start), _fmt_date(end), stale)
            counter.clear()
            self._provider()._ensure_range("000001.XSHE", start, end)
            self.assertEqual(counter.get("eastmoney"), 1,
                             "水位过期后没有补抓（当日行情永远补不上）")

    def test_historical_window_mark_valid_whole_day(self):
        """纯历史窗口：同一天内水位全天有效；隔日过期（补数据仍能自愈）。"""
        from app.paper.data_provider import DailyBarProvider, _fmt_date

        day = _recent_weekday(200)
        start, end = day - timedelta(days=60), day + timedelta(days=10)
        win_start, win_end = _fmt_date(start), _fmt_date(end)
        counter = {}
        with self._stack(self._patch_sources(counter)):
            self._provider()._ensure_range("600000.XSHG", start, end)
            self.assertEqual(counter.get("eastmoney"), 1, msg=counter)

            # 清掉 bar 缓存，只留「当天凌晨」的水位：历史窗口仍不抓网络
            from app.paper.db import paper_transaction
            with paper_transaction() as db:
                db.execute("DELETE FROM paper_bar_cache WHERE order_book_id = ?",
                           ("600000.XSHG",))
            self._set_mark_age("600000.XSHG", win_start, win_end,
                               f"{date.today().isoformat()}T00:01:00")
            counter.clear()
            self._provider()._ensure_range("600000.XSHG", start, end)
            self.assertEqual(counter, {}, msg=counter)

            # 隔日 → 水位过期，重新抓取
            yesterday = (date.today() - timedelta(days=1)).isoformat()
            self._set_mark_age("600000.XSHG", win_start, win_end,
                               f"{yesterday}T23:59:00")
            refetched = []

            def stale_em(self, obid, s, e):
                refetched.append(obid)
                return []

            counter.clear()
            with patch.object(DailyBarProvider, "_fetch_eastmoney", stale_em):
                self._provider()._ensure_range("600000.XSHG", start, end)
            self.assertEqual(refetched, ["600000.XSHG"])


class SourceOrderTestCase(_BaseCase):
    """源顺序按窗口宽度切换；东财熔断后剔除；腾讯行字段对齐。"""

    def test_narrow_window_prefers_tencent(self):
        today = date.today()
        names = [name for name, _ in self._provider()._sources(
            "000001.XSHE", today - timedelta(days=60), today + timedelta(days=10))]
        self.assertEqual(names, ["tencent", "eastmoney", "sina"])

    def test_wide_window_prefers_range_source(self):
        """腾讯单次上限 600 根：长历史窗口必须让范围查询源打头，否则老数据静默缺失。"""
        today = date.today()
        names = [name for name, _ in self._provider()._sources(
            "000001.XSHE", today - timedelta(days=2000), today)]
        self.assertEqual(names, ["eastmoney", "sina", "tencent"])

    def test_eastmoney_breaker_drops_source(self):
        provider = self._provider()
        provider._em_breaker_open = True
        today = date.today()
        narrow = [name for name, _ in provider._sources(
            "000001.XSHE", today - timedelta(days=60), today + timedelta(days=10))]
        wide = [name for name, _ in provider._sources(
            "000001.XSHE", today - timedelta(days=2000), today)]
        self.assertEqual(narrow, ["tencent", "sina"])
        self.assertEqual(wide, ["sina", "tencent"])

    def test_tencent_row_mapping_and_window_filter(self):
        """腾讯行由 free_quote 映射后交给 provider：这里钉住窗口过滤与 amount 口径。"""
        provider = self._provider()
        start, end = date(2026, 12, 1), date(2026, 12, 5)
        raw = [
            {"date": "2026-11-30", "open": 1.0, "high": 1.5, "low": 0.5,
             "close": 1.2, "volume": 10.0},        # 窗口外 → 剔除
            {"date": "2026-12-03", "open": 10.0, "high": 12.0, "low": 9.0,
             "close": 11.0, "volume": 1000.0},
        ]
        seen = {}

        def fake_fetch_tencent(market, code, s, e, adjust):
            seen.update(market=market, code=code, start=s, end=e, adjust=adjust)
            return raw

        with patch("app.market_data.free_quote.fetch_tencent",
                   fake_fetch_tencent):
            bars = provider._fetch_tencent("510300.XSHG", start, end)

        self.assertEqual(seen, {"market": "sh", "code": "510300",
                                "start": "2026-12-01", "end": "2026-12-05",
                                "adjust": "none"})
        self.assertEqual(len(bars), 1)
        self.assertEqual(bars[0]["date"], "2026-12-03")
        self.assertAlmostEqual(bars[0]["high"], 12.0)
        self.assertAlmostEqual(bars[0]["low"], 9.0)
        self.assertAlmostEqual(bars[0]["close"], 11.0)
        self.assertIsNone(bars[0]["amount"])

    def test_tencent_failure_falls_back(self):
        import app.paper.data_provider as dp

        calls = []

        def boom(self, obid, start, end):
            raise RuntimeError("tencent down")

        def em(self, obid, start, end):
            calls.append(obid)
            return _bars_from(start, end, obid)

        with patch.object(dp.DailyBarProvider, "_fetch_tencent", boom), \
                patch.object(dp.DailyBarProvider, "_fetch_eastmoney", em), \
                patch.object(dp.DailyBarProvider, "_fetch_sina",
                             lambda self, obid, start, end: []):
            bars = self._provider().get_bars(
                "000001.XSHE", date.today() - timedelta(days=10), date.today())
        self.assertTrue(bars)
        self.assertEqual(calls, ["000001.XSHE"])


class ReadOnlyPathTestCase(_BaseCase):
    """只读路径不得抢 BEGIN IMMEDIATE 写锁（否则补跑期间整页 500）。"""

    def test_service_reads_survive_open_write_transaction(self):
        from app.paper.db import paper_transaction
        from app.paper.service import PaperService

        self._seed_account()
        started = time.monotonic()
        with paper_transaction() as outer:
            outer.execute("UPDATE paper_accounts SET cash = cash WHERE id = ?",
                          (self.account_id,))
            # 写事务开着（外层持 RESERVED 写锁）时，读接口必须照常返回
            service = PaperService()
            self.assertTrue(any(a["id"] == self.account_id
                                for a in service.list_accounts()))
            self.assertIsNotNone(service.get_account(self.account_id))
            self.assertEqual(service.get_equity(self.account_id), [])
            self.assertEqual(service.get_runs(self.account_id), [])
            self.assertEqual(service.get_positions(self.account_id, enrich=True), [])
            self.assertIsNotNone(service.get_intraday(self.account_id))
        self.assertLess(time.monotonic() - started, 10,
                        "只读查询被写锁拖住（回归：读路径又走回写事务）")

    def test_provider_cache_read_survives_open_write_transaction(self):
        from app.paper.db import paper_transaction

        provider = self._provider()
        provider._save_bars("000001.XSHE", _bars_from(
            date.today() - timedelta(days=3), date.today(), "000001.XSHE"))
        with paper_transaction():
            bars = provider._load_cached_bars("000001.XSHE",
                                              date.today() - timedelta(days=5),
                                              date.today())
        self.assertTrue(bars)

    def test_paper_read_bootstraps_schema_on_empty_db(self):
        from app.paper.db import paper_read
        with paper_read() as db:
            rows = db.fetchall("SELECT id FROM paper_accounts")
        self.assertEqual(list(rows or []), [])

    def _seed_account(self):
        import uuid

        from app.paper.db import paper_transaction
        now = datetime.now().isoformat(timespec="seconds")
        self.account_id = uuid.uuid4().hex
        with paper_transaction() as db:
            db.replace_into(
                "paper_accounts",
                ["id", "name", "strategy_id", "initial_capital", "cash",
                 "commission_rate", "min_commission", "stamp_tax_rate",
                 "slippage_bp", "t_plus_one", "lot_size", "benchmark",
                 "price_mode", "start_date", "status", "created_at",
                 "updated_at"],
                (self.account_id, "只读测试", "s1", 100000.0, 100000.0,
                 0.0003, 5.0, 0.0, 0.0, 1, 100, "000300.XSHG", "close",
                 "2026-12-01", "running", now, now))


if __name__ == "__main__":
    unittest.main()
