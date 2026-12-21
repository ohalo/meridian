# -*- coding: utf-8 -*-
"""jq_compat 盘中 feed：数据路由、订单接 broker、注册时刻派发、日历。"""
import sys
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class _FakePosition:
    def __init__(self, obid, quantity, avg_price):
        self.order_book_id = obid
        self.quantity = quantity
        self.available = quantity
        self.avg_price = avg_price


class _FakePortfolio:
    def __init__(self):
        self.cash = 900000.0
        self.total_value = 1000000.0
        self.starting_cash = 1000000.0
        self.positions = {}


class _FakeRunInfo:
    stock_starting_cash = 1000000.0


class FakeFeed:
    """计划 B feed 协议的测试实现（runner 的 RunnerFeed 同构，见 T7）。"""

    def __init__(self):
        self.now_dt = datetime(2026, 12, 15, 9, 30, 0)
        self.orders = []
        self.quotes = {"600519.XSHG": {"last_price": 10.15, "preclose": 10.0,
                                       "paused": False, "stale": False}}
        self._portfolio = _FakePortfolio()
        self.daily_bars = {
            "600519.XSHG": [
                {"date": f"2026-12-{d:02d}", "open": 10.0, "high": 10.5,
                 "low": 9.5, "close": 10.0 + d * 0.01, "volume": 1e6,
                 "amount": 1e7} for d in range(10, 16)],
        }
        self.minute_bars = {
            "600519.XSHG": [
                {"datetime": f"2026-12-15 09:{m:02d}:00", "open": 10.0,
                 "high": 10.2, "low": 9.9, "close": 10.0 + m * 0.001,
                 "volume": 1000.0, "amount": 1e4} for m in range(30, 35)],
        }

    def now(self):
        return self.now_dt

    def trading_dates(self, start, end):
        return [f"2026-12-{d}" for d in range(10, 16)
                if str(start) <= f"2026-12-{d}" <= str(end)]

    def history_bars(self, obid, count, unit, end_dt=None, include_now=True):
        if str(unit).lower() != "1d":
            bars = self.minute_bars.get(obid, [])
            cutoff = str(end_dt) if end_dt else None
            if cutoff:
                bars = [b for b in bars if b["datetime"] <= cutoff]
        else:
            bars = self.daily_bars.get(obid, [])
            cutoff = str(end_dt) if end_dt else None
            if cutoff:
                bars = [b for b in bars if b["date"] <= cutoff[:10]]
        return bars[-int(count):]

    def quote(self, obid):
        return self.quotes.get(obid)

    def order(self, obid, volume, side="buy"):
        rec = {"obid": obid, "volume": int(volume), "side": side}
        self.orders.append(rec)
        return {"status": "filled", **rec}

    def order_target(self, obid, target):
        rec = {"obid": obid, "target": int(target), "side": "target"}
        self.orders.append(rec)
        return {"status": "filled", **rec}

    def portfolio(self):
        return self._portfolio

    def run_info(self):
        return _FakeRunInfo()


SOURCE = """
from jqdata import *

FIRED = []


def initialize(context):
    context.stock = '600519.XSHG'
    run_daily(buy, time='9:31')
    run_daily(check, time='9:32')


def buy(context):
    FIRED.append(('buy_now', str(context.now)))
    data = get_current_data()
    FIRED.append(('buy_price', data[context.stock].last_price))
    order(context.stock, 100)


def check(context):
    FIRED.append(('check_prev', str(context.previous_date)))
    days = get_trade_days(end_date=str(context.previous_date), count=3)
    FIRED.append(('check_days', len(days)))
"""


class JQIntradayFeedTestCase(unittest.TestCase):
    def _runtime(self, source=SOURCE, feed=None):
        from app.batch.jq_compat import JQRuntime, _FeedRawContext
        rt = JQRuntime(source, source_name="test_strategy")
        rt.exec_strategy()          # 离线安全：build_namespace 全部懒调用
        feed = feed if feed is not None else FakeFeed()
        rt.attach_feed(feed)
        rt.init(_FeedRawContext(rt))
        return rt, feed

    def test_before_trading_start_runs_initialize(self):
        rt, feed = self._runtime()
        rt.run_before_trading_start(datetime(2026, 12, 15, 9, 15, 0))
        self.assertEqual(rt._wrapped_context.stock, "600519.XSHG")
        entries = rt.schedule_entries()
        self.assertEqual(len(entries), 2)
        keys = sorted(e["key"] for e in entries)
        self.assertTrue(any("buy" in k for k in keys))
        self.assertTrue(any("check" in k for k in keys))

    def test_dispatch_at_registered_minute(self):
        rt, feed = self._runtime()
        rt.run_before_trading_start(datetime(2026, 12, 15, 9, 15, 0))
        fired = rt.dispatch_schedules_at(datetime(2026, 12, 15, 9, 31, 0))
        self.assertEqual(len(fired), 1)
        # 调度内 context.now = 注册时刻（_virtual_now 虚拟时间语义）
        self.assertIn(("buy_now", "2026-12-15 09:31:00"), rt._ns["FIRED"])
        # order → feed（撮合价走 session price_resolver，不经 order 通道）
        self.assertEqual(feed.orders, [{"obid": "600519.XSHG",
                                        "volume": 100, "side": "buy"}])
        # get_current_data → feed 报价
        self.assertIn(("buy_price", 10.15), rt._ns["FIRED"])
        # 幂等：同一分钟重复调用不再派发
        again = rt.dispatch_schedules_at(datetime(2026, 12, 15, 9, 31, 30))
        self.assertEqual(again, [])

    def test_check_schedule_feed_calendar(self):
        rt, feed = self._runtime()
        rt.run_before_trading_start(datetime(2026, 12, 15, 9, 15, 0))
        fired = rt.dispatch_schedules_at(datetime(2026, 12, 15, 9, 32, 0))
        self.assertEqual(len(fired), 1)
        fired_map = dict(rt._ns["FIRED"])
        # previous_date feed 分支：虚拟日前一交易日（2026-12-15 → 12-14）
        self.assertEqual(fired_map["check_prev"], "2026-12-14")
        self.assertEqual(fired_map["check_days"], 3)

    def test_history_feed_minute_and_daily(self):
        rt, feed = self._runtime()
        rt.run_before_trading_start(datetime(2026, 12, 15, 9, 15, 0))
        m = rt._history_feed("600519.XSHG", 3, "1m", end_dt=None)
        self.assertEqual(len(m), 3)
        # FakeFeed 分钟 bar 09:30..09:34 共 5 根 → count=3 取末 3（尾切片）
        self.assertEqual(m[0]["datetime"], "2026-12-15 09:32:00")
        self.assertEqual(m[-1]["datetime"], "2026-12-15 09:34:00")
        d = rt._history_feed("600519.XSHG", 3, "1d", end_dt="2026-12-15")
        self.assertEqual(len(d), 3)

    def test_trading_dates_via_feed(self):
        rt, feed = self._runtime()
        days = rt._trading_dates("2026-12-11", "2026-12-15")
        self.assertEqual(days, ["2026-12-11", "2026-12-12", "2026-12-13",
                                "2026-12-14", "2026-12-15"])

    def test_no_feed_keeps_batch_behavior(self):
        # 不 attach_feed：is_feed_mode False；盘中入口一律 AttributeError
        from app.batch.jq_compat import JQRuntime
        rt = JQRuntime(SOURCE, source_name="test_strategy")
        self.assertFalse(rt.is_feed_mode)
        with self.assertRaises(AttributeError):
            rt.dispatch_schedules_at(datetime(2026, 12, 15, 9, 31))

    def test_run_minute_handle_data(self):
        # handle_data 每分钟触发（聚宽分钟回测语义）；bar_dict 值 BarShim 契约
        source2 = SOURCE.replace(
            "def check(context):",
            "def handle_data(context, data):\n"
            "    FIRED.append(('bar_close', data['600519.XSHG'].close))\n\n"
            "def check(context):")
        from app.batch.jq_compat import JQRuntime, _FeedRawContext
        from app.paper.rqalpha_shim import BarShim
        rt = JQRuntime(source2, source_name="test_strategy2")
        rt.exec_strategy()
        feed = FakeFeed()
        rt.attach_feed(feed)
        rt.init(_FeedRawContext(rt))
        rt.run_before_trading_start(datetime(2026, 12, 15, 9, 15, 0))
        bar = BarShim("600519.XSHG",
                      {"open": 10.0, "high": 10.2, "low": 9.9,
                       "close": 10.15, "volume": 1000.0, "amount": 1e4},
                      datetime(2026, 12, 15, 9, 31, 0))
        rt.run_minute(datetime(2026, 12, 15, 9, 31, 0),
                      {"600519.XSHG": bar})
        self.assertIn(("bar_close", 10.15), rt._ns["FIRED"])


if __name__ == "__main__":
    unittest.main()
