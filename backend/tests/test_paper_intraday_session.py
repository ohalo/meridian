# -*- coding: utf-8 -*-
"""盘中会话：price_resolver 参数化、dry_run 抑制成交、分钟历史、BarShim bar_dict。"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class _StubProvider:
    """SimSession 依赖的最小 provider（resolver 命中时不触网/不查库）。"""

    def __init__(self, bars=None, hist=None):
        self._bars = bars or {}
        self._hist = hist or {}

    def get_bar(self, obid, day):
        return self._bars.get(obid)

    def get_history_bars(self, obid, day, count, field):
        return list(self._hist.get(obid, []))


class PriceResolverTestCase(unittest.TestCase):
    def _session(self, price_resolver=None, bars=None):
        from app.paper.rqalpha_shim import SimSession
        return SimSession(account={"id": "acct1"},
                          broker=None, provider=_StubProvider(bars),
                          starting_cash=100000.0,
                          price_resolver=price_resolver)

    def test_resolver_overrides_provider(self):
        s = self._session(price_resolver=lambda o: 12.5,
                          bars={"600519.XSHG": {"close": 10.0}})
        self.assertEqual(s.execution_price("600519.XSHG"), 12.5)

    def test_resolver_none_falls_back_to_provider(self):
        s = self._session(price_resolver=lambda o: None,
                          bars={"600519.XSHG": {"close": 10.0}})
        self.assertEqual(s.execution_price("600519.XSHG"), 10.0)

    def test_resolver_nan_or_zero_falls_back_to_provider(self):
        # T4 审查补钉：resolver 给出无效价（nan / 0.0）→ 落回日线 provider
        # （execution_price 守卫 value > 0 and value == value 的 nan/零价防线）
        s = self._session(price_resolver=lambda o: float("nan"),
                          bars={"600519.XSHG": {"close": 10.0}})
        self.assertEqual(s.execution_price("600519.XSHG"), 10.0)
        s2 = self._session(price_resolver=lambda o: 0.0,
                           bars={"600519.XSHG": {"close": 10.0}})
        self.assertEqual(s2.execution_price("600519.XSHG"), 10.0)

    def test_no_resolver_keeps_old_behavior(self):
        # 日线路径：无 resolver → provider 日线收盘；无行情 → None（旧契约）
        s = self._session(bars={"600519.XSHG": {"close": 10.0}})
        self.assertEqual(s.execution_price("600519.XSHG"), 10.0)
        self.assertIsNone(s.execution_price("999999.XSHG"))


class BrokerDryRunTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        # 计划偏离注记：计划原文未保存/恢复环境变量——BACKTEST_PAPER_DB_PATH
        # 指向被清理的临时目录会让同进程后续模块（test_paper_trading 等）的
        # 日线缓存失效、触发真实网络抓取重试而挂起全量套件。按
        # test_paper_minute_provider.py 既有模式补齐 save/restore。
        self._old_env = {k: os.environ.get(k) for k in
                         ("BACKTEST_BASE_DIR", "BACKTEST_PAPER_DB_PATH")}
        os.environ["BACKTEST_BASE_DIR"] = str(self.base)
        os.environ["BACKTEST_PAPER_DB_PATH"] = str(self.base / "paper.sqlite3")
        from flask import Flask
        app = Flask(__name__)
        app.config.update(DB_TYPE="sqlite",
                          BACKTEST_BASE_DIR=str(self.base), TESTING=True)
        self.ctx = app.app_context()
        self.ctx.push()

    def tearDown(self):
        self.ctx.pop()
        for k, v in self._old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self.tmp.cleanup()

    def _broker(self, **kw):
        from app.paper.broker import PaperBroker
        kw.setdefault("account_id", "acct1")
        kw.setdefault("trade_date", "2026-12-15")
        kw.setdefault("cash", 100000.0)
        return PaperBroker(**kw)

    def test_dry_run_suppresses_fill_but_returns_synthetic_trade(self):
        broker = self._broker(dry_run=True)
        trade, reason = broker.order_shares("600519.XSHG", 100, 10.0)
        # 干跑：校验通过 → 返回合成成交（策略 g 重建保真），但零状态变更
        self.assertIsNone(reason)
        self.assertIsNotNone(trade)
        self.assertEqual(trade.side, "buy")
        self.assertEqual(trade.quantity, 100)   # 计划原文误写 trade.volume（PaperTrade 字段为 quantity）
        self.assertEqual(broker.cash, 100000.0)
        self.assertEqual(broker.trades, [])            # 不进成交列表（防重复落库）
        self.assertNotIn("600519.XSHG", broker.positions)

    def test_dry_run_still_rejects_invalid(self):
        broker = self._broker(dry_run=True)
        trade, reason = broker.order_shares("600519.XSHG", 100, None)
        self.assertIsNone(trade)
        self.assertIn("无有效价格", reason or "")       # 拒单路径与实盘一致

    def test_dry_run_sell_synthetic_trade_no_state_change(self):
        # T4 审查补钉：干跑**卖出**合成成交——校验通过返回 synthetic trade
        # （g 重建保真），现金/持仓/流水零变更；删 _do_sell 干跑守卫则红
        from app.paper.broker import PaperPosition
        broker = self._broker(dry_run=True)
        broker.positions["600519.XSHG"] = PaperPosition(
            order_book_id="600519.XSHG", quantity=300, available=300,
            avg_price=10.0)
        trade, reason = broker.order_shares("600519.XSHG", -100, 10.0)
        self.assertIsNone(reason)
        self.assertIsNotNone(trade)
        self.assertEqual(trade.side, "sell")
        self.assertEqual(trade.quantity, 100)
        self.assertEqual(broker.cash, 100000.0)               # 现金不动
        self.assertEqual(broker.trades, [])                   # 不进成交列表
        pos = broker.positions["600519.XSHG"]
        self.assertEqual((pos.quantity, pos.available), (300, 300))  # 持仓不动

    def test_dry_run_rejects_insufficient_funds_after_lot_loop(self):
        # T4 审查补钉：干跑资金不足拒单——100 股 × 100.0 = 10000+费 > 现金
        # 1000 → 整手递减至零 → 拒「可用资金不足」；钉住干跑守卫位于资金
        # 约束**之后**（守卫前移会对超资金订单返回合成成交，此例转红）
        broker = self._broker(dry_run=True, cash=1000.0)
        trade, reason = broker.order_shares("600519.XSHG", 100, 100.0)
        self.assertIsNone(trade)
        self.assertIn("可用资金不足", reason or "")
        self.assertEqual(broker.cash, 1000.0)

    def test_live_order_still_works(self):
        broker = self._broker()
        trade, reason = broker.order_shares("600519.XSHG", 100, 10.0)
        self.assertIsNone(reason)
        self.assertIsNotNone(trade)
        self.assertLess(broker.cash, 100000.0)          # 含佣金/滑点扣减
        self.assertEqual(broker.positions["600519.XSHG"].quantity, 100)
        self.assertEqual(len(broker.trades), 1)


class IntradaySessionTestCase(unittest.TestCase):
    def _session(self, provider=None):
        from app.paper.intraday_session import IntradaySimSession
        session = IntradaySimSession(
            account={"id": "acct1", "initial_capital": 100000.0},
            broker=None, provider=provider or _StubProvider(),
            starting_cash=100000.0, interval_min=1)
        session.price_resolver = session.latest_minute_close
        return session

    def test_minute_history_contract_matches_daily(self):
        s = self._session()
        s.set_minute_history("600519.XSHG", [
            {"datetime": "2026-12-15 09:31:00", "open": 10.0, "high": 10.2,
             "low": 9.9, "close": 10.1, "volume": 1000.0, "amount": 10100.0},
            {"datetime": "2026-12-15 09:32:00", "open": 10.1, "high": 10.3,
             "low": 10.05, "close": 10.25, "volume": 1200.0, "amount": 12300.0},
        ])
        s.set_current_minute("2026-12-15 09:32:00")
        out = s.history_bars("600519.XSHG", 2, "1m", "close")
        # 单字段 str → np.array（与日线 history_bars 输出契约一致）
        self.assertEqual(len(out), 2)
        self.assertAlmostEqual(float(out[-1]), 10.25)
        multi = s.history_bars("600519.XSHG", 2, "1m", ["close", "volume"])
        self.assertAlmostEqual(float(multi["close"][-1]), 10.25)

    def test_execution_price_latest_minute_close(self):
        s = self._session()
        s.set_minute_history("600519.XSHG", [
            {"datetime": "2026-12-15 09:31:00", "open": 10.0, "high": 10.2,
             "low": 9.9, "close": 10.1, "volume": 1000.0, "amount": 10100.0},
        ])
        # 分钟模式撮合价 = 最新分钟收盘（runner 注入 latest_minute_close）
        self.assertEqual(s.execution_price("600519.XSHG"), 10.1)
        self.assertIsNone(s.execution_price("999999.XSHG"))

    def test_intraday_bar_dict_shim_contract(self):
        # _JQBar/JQPortfolioProxy.positions_value 按属性访问 bar（BarShim 契约）
        s = self._session()
        s.set_minute_history("600519.XSHG", [
            {"datetime": "2026-12-15 09:31:00", "open": 10.0, "high": 10.2,
             "low": 9.9, "close": 10.1, "volume": 1000.0, "amount": 10100.0},
            {"datetime": "2026-12-15 09:32:00", "open": 10.1, "high": 10.3,
             "low": 10.05, "close": 10.25, "volume": 1200.0, "amount": 12300.0},
        ])
        s.set_current_minute("2026-12-15 09:32:00")
        bd = s.bar_dict                        # IntradayBarDict（惰性）
        bar = bd["600519.XSHG"]
        self.assertAlmostEqual(bar.close, 10.25)
        self.assertEqual(bar.datetime.hour, 9)
        self.assertEqual(bar.datetime.minute, 32)
        self.assertAlmostEqual(bar.prev_close, 10.1)   # 前一分钟收盘
        self.assertEqual(list(bd.keys()), ["600519.XSHG"])
        self.assertIn("600519.XSHG", bd)
        # 无分钟数据的代码 → KeyError（LazyBarDict 同款容错契约）
        with self.assertRaises(KeyError):
            bd["999999.XSHG"]

    def test_daily_history_still_routes_to_base(self):
        provider = _StubProvider(hist={"600519.XSHG": [10.0, 10.1]})
        s = self._session(provider=provider)
        out = s.history_bars("600519.XSHG", 2, "1d", "close")
        self.assertEqual(len(out), 2)
        self.assertAlmostEqual(float(out[-1]), 10.1)


if __name__ == "__main__":
    unittest.main()
