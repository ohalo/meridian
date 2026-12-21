# -*- coding: utf-8 -*-
"""模拟实盘模块测试：broker 撮合规则 / rqalpha shim 注入 / engine 集成。

engine 集成测试用 monkeypatch 的假行情（合成日线），不依赖网络与真实数据集。
"""
import os
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

from flask import Flask

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class BrokerTestCase(unittest.TestCase):
    """撮合规则：费用 / T+1 / 整手 / 资金缩减 / 滑点 / 零股清仓。"""

    def _broker(self, cash=100000.0, **kw):
        from app.paper.broker import PaperBroker
        params = dict(
            account_id="acct1", trade_date="2026-01-05", cash=cash,
            commission_rate=0.0003, min_commission=5.0, stamp_tax_rate=0.0,
            slippage_bp=0.0, t_plus_one=True, lot_size=100,
        )
        params.update(kw)
        return PaperBroker(**params)

    def test_buy_fee_and_avg_price(self):
        b = self._broker(cash=10000.0)
        trade, reason = b.order_shares("510300.XSHG", 1000, 4.0)
        self.assertIsNone(reason)
        # amount=4000, fee=max(4000*0.0003,5)=5 → cash=10000-4005
        self.assertAlmostEqual(trade.fee, 5.0)
        self.assertAlmostEqual(b.cash, 5995.0)
        pos = b.positions["510300.XSHG"]
        self.assertEqual(pos.quantity, 1000)
        self.assertAlmostEqual(pos.avg_price, 4.0)
        # T+1：当日买入不可卖
        self.assertEqual(pos.available, 0)

    def test_t_plus_one_roll_and_sell(self):
        b = self._broker(cash=100000.0)
        b.order_shares("510300.XSHG", 1000, 4.0)
        trade, reason = b.order_shares("510300.XSHG", -1000, 4.1)
        self.assertIsNone(trade)
        self.assertIn("T+1", reason or "")
        b.roll_trading_day()
        trade, reason = b.order_shares("510300.XSHG", -1000, 4.1)
        self.assertIsNone(reason)
        self.assertEqual(trade.side, "sell")
        # 卖出费用 = max(4100*0.0003, 5) = 5（ETF 无印花税）
        self.assertAlmostEqual(trade.fee, 5.0)
        self.assertEqual(b.positions, {})

    def test_lot_rounding_and_cash_shrink(self):
        b = self._broker(cash=1000.0)
        # 1000 元 @ 4.0 → 理论 250 股 → 取整手 200 股（800 元 + fee 5 = 805 ≤ 1000）
        trade, reason = b.order_shares("510300.XSHG", 250, 4.0)
        self.assertIsNone(reason)
        self.assertEqual(trade.quantity, 200)
        # 资金不足自动缩减：100 元买不起一手（400+fee）
        b2 = self._broker(cash=100.0)
        trade, reason = b2.order_shares("510300.XSHG", 1000, 4.0)
        self.assertIsNone(trade)
        self.assertIn("资金不足", reason or "")

    def test_slippage(self):
        b = self._broker(slippage_bp=10.0)  # 0.1%
        trade, _ = b.order_shares("510300.XSHG", 1000, 4.0)
        self.assertAlmostEqual(trade.price, 4.004)
        b2 = self._broker(slippage_bp=10.0)
        b2.order_shares("510300.XSHG", 1000, 4.0)
        b2.roll_trading_day()
        trade, _ = b2.order_shares("510300.XSHG", -1000, 4.0)
        self.assertAlmostEqual(trade.price, 3.996)

    def test_stamp_tax_on_sell_only(self):
        b = self._broker(stamp_tax_rate=0.0005)
        b.order_shares("600519.XSHG", 100, 10.0)
        self.assertAlmostEqual(b.positions["600519.XSHG"].quantity, 100)
        b.roll_trading_day()
        trade, _ = b.order_shares("600519.XSHG", -100, 10.0)
        # 卖出：commission max(1000*0.0003,5)=5 + 印花税 1000*0.0005=0.5
        self.assertAlmostEqual(trade.fee, 5.5)

    def test_odd_lot_remaining_sold_whole(self):
        b = self._broker()
        b.order_shares("510300.XSHG", 250 // 100 * 100 + 0, 4.0)  # 200 股
        # 手动改持仓模拟零股（250 股），部分卖出 200 → 剩 50 < 1 手 → 全卖
        pos = b.positions["510300.XSHG"]
        pos.quantity = 250
        pos.available = 250
        b.cash = 0.0
        trade, reason = b.order_shares("510300.XSHG", -200, 4.0)
        self.assertIsNone(reason)
        self.assertEqual(trade.quantity, 250)
        self.assertEqual(b.positions, {})

    def test_order_target_value_zero_sells_all(self):
        b = self._broker()
        b.order_shares("510300.XSHG", 1000, 4.0)
        b.roll_trading_day()
        trade, reason = b.order_target_value("510300.XSHG", 0, 4.2)
        self.assertIsNone(reason)
        self.assertEqual(trade.quantity, 1000)
        # 已空仓再下单 → no-op（不算拒单）
        trade, reason = b.order_target_value("510300.XSHG", 0, 4.2)
        self.assertIsNone(trade)
        self.assertIsNone(reason)

    def test_order_target_percent_full(self):
        b = self._broker(cash=100000.0)
        trade, reason = b.order_target_percent("510300.XSHG", 1.0, 4.0)
        self.assertIsNone(reason)
        # total_value=100000 → 理论 25000 股；含费用缩减到 24900
        self.assertEqual(trade.quantity, 24900)
        self.assertLessEqual(b.cash, 100000.0)


class ShimTestCase(unittest.TestCase):
    """rqalpha.api shim：注入 / 恢复 / 策略最小可运行。"""

    def _session(self, trade_date="2026-01-05", price=4.0):
        from app.paper.broker import PaperBroker
        from app.paper.data_provider import DailyBarProvider
        from app.paper.rqalpha_shim import SimSession

        class _FakeProvider(DailyBarProvider):
            def __init__(self):
                super().__init__(db_config_dict={"db_type": "sqlite",
                                                 "sqlite_path": None})
            def get_bar(self, obid, day):
                return {"date": day.isoformat(), "open": price - 0.01,
                        "high": price + 0.02, "low": price - 0.02,
                        "close": price, "volume": 1e6, "amount": 4e6}
            def get_history_bars(self, obid, before, count, field="close"):
                return [price] * count

        broker = PaperBroker(account_id="a1", trade_date=trade_date, cash=100000.0)
        account = {"id": "a1", "strategy_id": "s1", "initial_capital": 100000.0}
        session = SimSession(account=account, broker=broker,
                             provider=_FakeProvider(), starting_cash=100000.0)
        return session

    def test_install_and_restore_sys_modules(self):
        import sys as _sys
        from app.paper.rqalpha_shim import rqalpha_shim_installed

        session = self._session()
        saved_before = _sys.modules.get("rqalpha.api")
        with rqalpha_shim_installed(session):
            import rqalpha.api  # noqa: F401  — 应拿到 shim
            self.assertTrue(hasattr(rqalpha.api, "order_target_percent"))
            self.assertEqual(rqalpha.api.__all__[0], "order_shares")
        if saved_before is None:
            self.assertNotIn("rqalpha.api", _sys.modules)
        else:
            self.assertIs(_sys.modules["rqalpha.api"], saved_before)

    def test_strategy_exec_with_shim(self):
        from app.paper.rqalpha_shim import rqalpha_shim_installed

        session = self._session()
        code = (
            "from rqalpha.api import *\n"
            "def init(context):\n"
            "    context.s1 = '510300.XSHG'\n"
            "def handle_bar(context, bar_dict):\n"
            "    bar = bar_dict[context.s1]\n"
            "    assert bar.close == 4.0\n"
            "    pos = get_position(context.s1)\n"
            "    if pos.quantity == 0:\n"
            "        order_target_percent(context.s1, 1.0)\n"
        )
        import types
        with rqalpha_shim_installed(session):
            module = types.ModuleType("paper_test_strategy")
            exec(compile(code, "<test>", "exec"), module.__dict__)
            module.init(session.context)
            module.handle_bar(session.context, session.bar_dict)
        self.assertEqual(len(session.broker.trades), 1)
        self.assertEqual(session.broker.trades[0].side, "buy")
        self.assertEqual(session.broker.positions["510300.XSHG"].quantity, 24900)

    def test_history_bars_numpy(self):
        import numpy as np
        from app.paper.rqalpha_shim import rqalpha_shim_installed
        session = self._session()
        with rqalpha_shim_installed(session):
            import rqalpha.api as api
            arr = api.history_bars("510300.XSHG", 5, "1d", "close")
            self.assertIsInstance(arr, np.ndarray)
            self.assertEqual(len(arr), 5)
            with self.assertRaises(NotImplementedError):
                api.history_bars("510300.XSHG", 5, "1m", "close")


# ---------------------------------------------------------------------------
# engine 集成测试：合成行情 + 合成策略，全流程落库
# ---------------------------------------------------------------------------

_TEST_STRATEGY_CODE = """\
from rqalpha.api import *

def init(context):
    context.s1 = '510300.XSHG'

def handle_bar(context, bar_dict):
    bar = bar_dict[context.s1]
    assert bar.close > 0
    pos = get_position(context.s1)
    day_num = context.now.day
    if day_num % 2 == 1 and pos.quantity == 0:
        order_target_percent(context.s1, 1.0)
    elif day_num % 2 == 0 and pos.quantity > 0:
        order_target_value(context.s1, 0)
"""

# 合成交易日：2026-01-05（周一）~ 2026-01-16（周五）
_TEST_TRADE_DATES = ["2026-01-05", "2026-01-06", "2026-01-07", "2026-01-08",
                     "2026-01-09", "2026-01-12", "2026-01-13", "2026-01-14",
                     "2026-01-15", "2026-01-16"]


def _synthetic_bars(obid: str, start: date, end: date) -> list[dict]:
    """为测试代码生成合成日线（510300 价格 4.0 起步逐日 +0.05；基准 3900 起步）。"""
    if obid not in ("510300.XSHG", "000300.XSHG"):
        return []
    base = 4.0 if obid == "510300.XSHG" else 3900.0
    step = 0.05 if obid == "510300.XSHG" else 10.0
    bars = []
    for i, day_str in enumerate(_TEST_TRADE_DATES):
        d = date.fromisoformat(day_str)
        if d < start or d > end:
            continue
        close = base + i * step
        bars.append({
            "date": day_str, "open": close - 0.01, "close": close,
            "high": close + 0.02, "low": close - 0.02,
            "volume": 1e6, "amount": close * 1e6,
        })
    return bars


class EngineIntegrationTestCase(unittest.TestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.base_dir = Path(self._tmpdir.name)
        # db.py 读环境变量；runner/service 读 Flask config——两处都要指向 tmp
        self._old_env = os.environ.get("BACKTEST_BASE_DIR")
        os.environ["BACKTEST_BASE_DIR"] = str(self.base_dir)

        app = Flask(__name__)
        app.config.update(
            BACKTEST_BASE_DIR=str(self.base_dir),
            DB_TYPE="sqlite",
            TESTING=True,
        )
        self.app = app
        self.app_ctx = app.app_context()
        self.app_ctx.push()

    def tearDown(self):
        self.app_ctx.pop()
        if self._old_env is None:
            os.environ.pop("BACKTEST_BASE_DIR", None)
        else:
            os.environ["BACKTEST_BASE_DIR"] = self._old_env
        self._tmpdir.cleanup()

    def _create_account(self, **overrides):
        from app.backtest.services.runner import save_strategy
        from app.paper.service import PaperService

        save_strategy("paper_test_buyhold", _TEST_STRATEGY_CODE)
        payload = {
            "name": "测试账户",
            "strategy_id": "paper_test_buyhold",
            "initial_capital": 100000,
            "start_date": "2026-01-05",
            "price_mode": "close",
            "commission_rate": 0.0003,
            "min_commission": 5,
            "stamp_tax_rate": 0,
            "slippage_bp": 0,
            "t_plus_one": True,
            "lot_size": 100,
            "benchmark": "000300.XSHG",
        }
        payload.update(overrides)
        return PaperService().create_account(payload)

    def _patched_fetchers(self):
        """同时 patch 腾讯/东财/新浪三个网络源 → 全程合成行情，零真实网络。

        腾讯/新浪 patch 成空结果（合法空应答，继续降级），合成日线由东财给。
        """
        def _fake_eastmoney(self, obid, start, end):
            return _synthetic_bars(obid, start, end)

        return (
            patch("app.paper.data_provider.DailyBarProvider._fetch_tencent",
                  lambda self, obid, start, end: []),
            patch("app.paper.data_provider.DailyBarProvider._fetch_eastmoney",
                  _fake_eastmoney),
            patch("app.paper.data_provider.DailyBarProvider._fetch_sina",
                  lambda self, obid, start, end: []),
        )

    def test_full_catchup_run(self):
        from app.paper.engine import PaperEngine
        from app.paper.service import PaperService

        account = self._create_account()
        account_id = account["id"]

        tencent, em, sina = self._patched_fetchers()
        with tencent, em, sina:
            engine = PaperEngine()
            result = engine.run_account(account_id, target_date="2026-01-16",
                                        mode="manual")

        self.assertEqual(result["status"], "success", msg=result.get("message"))
        self.assertGreaterEqual(result["trades"], 8)  # 5 买 + 5 卖（奇买偶卖）

        service = PaperService()
        acct = service.get_account(account_id)
        self.assertEqual(acct["last_trade_date"], "2026-01-16")
        self.assertEqual(service.get_positions(account_id), [])  # 末日卖出后空仓

        equity = service.get_equity(account_id)
        self.assertEqual([e["trade_date"] for e in equity], _TEST_TRADE_DATES)
        # 净值在 10 万附近波动（合成行情小幅上涨 + 费用损耗）
        for row in equity:
            self.assertGreater(row["total_value"], 90000)
            self.assertLess(row["total_value"], 110000)
        # 基准净值记录
        self.assertAlmostEqual(equity[0]["benchmark_close"], 3900.0)

        trades = service.get_trades(account_id, limit=100)
        self.assertEqual(len(trades), result["trades"])
        buys = [t for t in trades if t["side"] == "buy"]
        sells = [t for t in trades if t["side"] == "sell"]
        self.assertTrue(buys and sells)
        # 费用逐笔记录且 > 0（最低佣金 5 元生效）
        self.assertTrue(all(t["fee"] >= 5.0 for t in trades))

        runs = service.get_runs(account_id)
        self.assertEqual(runs[0]["status"], "success")

        # 现金 = 期末总资产（空仓）
        self.assertAlmostEqual(acct["cash"], equity[-1]["total_value"], places=2)

        # 计划 C：每日持仓快照落库——钉 engine→write_positions_daily 通路。
        # 策略奇日买满 / 偶日清仓：有持仓的 5 天应有快照行；空仓日
        # （含末日 2026-01-16）无行（无持仓日不写行语义一并钉住）。
        from app.database import get_db_connection
        with get_db_connection("paper") as db:
            snap_dates = [r["trade_date"] for r in db.fetchall(
                "SELECT DISTINCT trade_date FROM paper_positions_daily"
                " WHERE account_id = ? ORDER BY trade_date", (account_id,))]
            day_rows = db.fetchall(
                "SELECT * FROM paper_positions_daily WHERE account_id = ?"
                " AND trade_date = ?", (account_id, "2026-01-05"))
        self.assertEqual(snap_dates, ["2026-01-05", "2026-01-07", "2026-01-09",
                                      "2026-01-13", "2026-01-15"])
        self.assertEqual(len(day_rows), 1)
        day_equity = next(e for e in equity
                          if e["trade_date"] == "2026-01-05")
        # value = quantity × 估值价（= 当日 market_value，同 mark_to_market 口径）
        self.assertAlmostEqual(day_rows[0]["value"], day_equity["market_value"],
                               places=2)
        self.assertAlmostEqual(day_rows[0]["weight"],
                               day_rows[0]["value"] / day_equity["total_value"],
                               places=6)
        self.assertGreater(day_rows[0]["weight"], 0.9)  # 满仓，权重接近 1

    def test_rerun_same_day_is_skipped(self):
        from app.paper.engine import PaperEngine

        account = self._create_account()
        tencent, em, sina = self._patched_fetchers()
        with tencent, em, sina:
            engine = PaperEngine()
            first = engine.run_account(account["id"], target_date="2026-01-16",
                                       mode="manual")
            second = engine.run_account(account["id"], target_date="2026-01-16",
                                        mode="manual")
        self.assertEqual(first["status"], "success")
        self.assertEqual(second["status"], "skipped")

    def test_incremental_daily_run(self):
        """模拟逐日运行：先跑到 01-09，再单独跑 01-12（single 模式）。"""
        from app.paper.engine import PaperEngine
        from app.paper.service import PaperService

        account = self._create_account()
        account_id = account["id"]
        tencent, em, sina = self._patched_fetchers()

        with tencent, em, sina:
            engine = PaperEngine()
            engine.run_account(account_id, target_date="2026-01-09", mode="manual")
            acct_mid = PaperService().get_account(account_id)
            self.assertEqual(acct_mid["last_trade_date"], "2026-01-09")
            # 01-09（奇数日）买入持仓中
            positions_mid = PaperService().get_positions(account_id)
            self.assertEqual(len(positions_mid), 1)
            # T+1 交收验证：01-09 买入的持仓在库中 available=0（当日不可卖）
            self.assertEqual(positions_mid[0]["available"], 0)

            result2 = engine.run_account(account_id, target_date="2026-01-12",
                                         mode="manual")
        self.assertEqual(result2["status"], "success")
        acct = PaperService().get_account(account_id)
        self.assertEqual(acct["last_trade_date"], "2026-01-12")
        # 01-12 偶数日 → 卖出（01-09 买入经交收后可卖）
        self.assertEqual(PaperService().get_positions(account_id), [])

    def test_paused_account_skips_scheduled_run(self):
        from app.database import DatabaseConfig
        from app.paper.engine import PaperEngine, run_daily_for_all_accounts

        account = self._create_account(status="paused")
        config_dict = DatabaseConfig.from_flask_config("paper").to_dict()
        results = run_daily_for_all_accounts(config_dict, source="test")
        # 暂停账户不出现在每日调度结果中
        self.assertEqual([r for r in results if r["account_id"] == account["id"]], [])

        # 手动触发（allow_paused）仍可运行
        tencent, em, sina = self._patched_fetchers()
        with tencent, em, sina:
            engine = PaperEngine()
            result = engine.run_account(account["id"], target_date="2026-01-16",
                                        mode="manual", allow_paused=True)
        self.assertEqual(result["status"], "success")

    def test_missing_strategy_fails_run(self):
        from app.paper.engine import PaperEngine
        from app.paper.db import paper_transaction

        # 创建时策略必须存在；创建后把 strategy_id 改成不存在的，模拟策略被删
        account = self._create_account()
        with paper_transaction() as db:
            db.execute("UPDATE paper_accounts SET strategy_id = ? WHERE id = ?",
                       ("not_exists_strategy", account["id"]))

        tencent, em, sina = self._patched_fetchers()
        with tencent, em, sina:
            engine = PaperEngine()
            result = engine.run_account(account["id"], target_date="2026-01-16",
                                        mode="manual")
        self.assertEqual(result["status"], "failed")
        self.assertIn("策略不存在", result["message"])

    def test_summary_counts_never_run(self):
        """从未运行的账户：两个成交计数字段为 0，latest_date 为 None。"""
        from app.paper.service import PaperService

        account = self._create_account()
        summary = PaperService().get_account(account["id"])["summary"]
        self.assertEqual(summary["today_trade_count"], 0)
        self.assertEqual(summary["latest_trade_count"], 0)
        self.assertIsNone(summary["latest_date"])

    def test_summary_today_trade_count(self):
        """今天已有成交/净值：latest_date == 今天，两字段均等于当日成交笔数。"""
        import uuid
        from datetime import date as _date

        from app.paper.db import paper_transaction
        from app.paper.service import PaperService

        account = self._create_account()
        today = _date.today().isoformat()
        with paper_transaction() as db:
            db.execute(
                """INSERT INTO paper_trades
                   (id, account_id, trade_date, order_book_id, side, quantity,
                    price, amount, fee, created_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (uuid.uuid4().hex, account["id"], today, "510300.XSHG", "buy",
                 100, 4.0, 400.0, 5.0, f"{today}T15:30:00"))
            db.execute(
                """INSERT INTO paper_equity
                   (account_id, trade_date, cash, market_value, total_value,
                    return_pct, benchmark_close)
                   VALUES (?,?,?,?,?,?,?)""",
                (account["id"], today, 99000.0, 400.0, 99400.0, -0.6, 3900.0))

        summary = PaperService().get_account(account["id"])["summary"]
        self.assertEqual(summary["latest_date"], today)
        self.assertEqual(summary["today_trade_count"], 1)
        self.assertEqual(summary["latest_trade_count"], 1)

    def test_summary_counts_after_catchup_run(self):
        """补跑完成后：latest_trade_count=最后模拟日成交笔数；合成行情在过去 → 今日为 0。"""
        from app.paper.engine import PaperEngine
        from app.paper.service import PaperService

        account = self._create_account()
        account_id = account["id"]
        tencent, em, sina = self._patched_fetchers()
        with tencent, em, sina:
            engine = PaperEngine()
            result = engine.run_account(account_id, target_date="2026-01-16",
                                        mode="manual")
        self.assertEqual(result["status"], "success", msg=result.get("message"))

        service = PaperService()
        summary = service.get_account(account_id)["summary"]
        self.assertEqual(summary["latest_date"], "2026-01-16")
        trades = service.get_trades(account_id, limit=200)
        n_last_day = sum(1 for t in trades if t["trade_date"] == "2026-01-16")
        self.assertGreater(n_last_day, 0)  # 01-16 偶数日 → 卖出有成交
        self.assertEqual(summary["latest_trade_count"], n_last_day)
        # 合成行情日期（2026-01）均早于今天 → 今日成交为 0
        self.assertEqual(summary["today_trade_count"], 0)


class JQReplayBenchmarkGuardTestCase(unittest.TestCase):
    """replay_account 的 config 生成守卫（T2-I1）：benchmark 越界时
    generate_config 抛 ValueError——必须落 failed 的 paper_runs 记录并
    返回结果字典，不得让异常穿透调用线程（engine worker 会裸崩、该次
    run 无痕迹，违背「每次 run 必留痕」契约）。"""

    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.base_dir = Path(self._tmpdir.name)
        # paper db 路径解析读环境变量；replay_account 读 Flask config——都指 tmp
        self._old_env = {}
        for key, value in (("BACKTEST_BASE_DIR", str(self.base_dir)),
                           ("RQALPHA_BUNDLE_PATH",
                            str(self.base_dir / "bundle"))):
            self._old_env[key] = os.environ.get(key)
            os.environ[key] = value
        app = Flask(__name__)
        app.config.update(
            BACKTEST_BASE_DIR=str(self.base_dir),
            DB_TYPE="sqlite",
            TESTING=True,
        )
        self.app = app
        self.app_ctx = app.app_context()
        self.app_ctx.push()
        # replay_account 按 strategies/<strategy_id>.py 找包装体
        strategies = self.base_dir / "strategies"
        strategies.mkdir(parents=True, exist_ok=True)
        (strategies / "jq_bad_bench.py").write_text("# stub\n",
                                                    encoding="utf-8")

    def tearDown(self):
        self.app_ctx.pop()
        for key, value in self._old_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self._tmpdir.cleanup()

    def test_bad_benchmark_finishes_failed_without_raising(self):
        import sqlite3
        from app.paper.jq_replay import replay_account
        account = {
            "id": "acct1", "strategy_id": "jq_bad_bench",
            # 末尾换行：`$` 会放行、`\Z` 拦下（T2-M1 收口的直达用例）；
            # jq_replay 不 strip，原样进 generate_config
            "benchmark": "000300.XSHG\n",
            "start_date": "2026-01-01", "initial_capital": 100000,
        }
        # 显式 target_date：跳过 latest_bundle_trade_date（tmp 无 bundle）
        result = replay_account(None, account, target_date="2026-06-01")
        self.assertEqual(result["status"], "failed")
        self.assertIn("benchmark", result["message"])
        # 契约：每次 run 必留痕——paper_runs 有且仅有一条 failed 记录
        conn = sqlite3.connect(str(self.base_dir / "paper.sqlite3"))
        try:
            rows = conn.execute(
                "SELECT status, message FROM paper_runs "
                "WHERE account_id='acct1'").fetchall()
        finally:
            conn.close()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][0], "failed")
        self.assertIn("benchmark", rows[0][1])


if __name__ == "__main__":
    unittest.main()
