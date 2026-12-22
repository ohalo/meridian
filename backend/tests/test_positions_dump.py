# -*- coding: utf-8 -*-
"""持仓落盘：paper 每日快照 / jq 批跑 positions / rqalpha recorder。"""
import json
import os
import pickle
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from flask import Flask

# 预导入：patch subprocess.run 后，h5py 导入链里的 platform.uname()
# 会经 check_output→run 触发假对象；提前完成导入避开污染
# （同 test_strategy_batch.py）
import pandas  # noqa: F401,E402
import h5py  # noqa: F401,E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class PaperPositionsDailyTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        # env 精确存档恢复（红线：不泄漏覆写毒化后续测试）
        self._old_env = {k: os.environ.get(k) for k in
                         ("BACKTEST_BASE_DIR", "BACKTEST_PAPER_DB_PATH")}
        os.environ["BACKTEST_BASE_DIR"] = self.tmp.name
        os.environ["BACKTEST_PAPER_DB_PATH"] = str(Path(self.tmp.name) / "paper.sqlite3")
        app = Flask(__name__)
        app.config.update(DB_TYPE="sqlite",
                          BACKTEST_BASE_DIR=self.tmp.name, TESTING=True)
        self.app_ctx = app.app_context()
        self.app_ctx.push()
        from app.database import get_db_connection
        self.ctx = get_db_connection("paper")
        self.db = self.ctx.__enter__()
        from app.paper.db import init_paper_database
        init_paper_database(self.db)

    def tearDown(self):
        self.ctx.__exit__(None, None, None)
        self.app_ctx.pop()
        for k, v in self._old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self.tmp.cleanup()

    def _insert_position(self, account_id, order_book_id, quantity, avg_price):
        self.db.execute(
            """INSERT INTO paper_positions
               (account_id, order_book_id, quantity, available, avg_price, updated_at)
               VALUES (?, ?, ?, ?, ?, '2026-12-15T15:30:00')""",
            (account_id, order_book_id, quantity, quantity, avg_price))

    def test_snapshot_writer(self):
        from app.paper.db import write_positions_daily
        self._insert_position("a1", "510300.XSHG", 1000, 3.5)
        write_positions_daily(self.db, account_id="a1", trade_date="2026-12-15",
                              total_value=7000.0)
        row = self.db.fetchone(
            "SELECT * FROM paper_positions_daily"
            " WHERE account_id='a1' AND trade_date='2026-12-15'")
        self.assertIsNotNone(row)
        self.assertAlmostEqual(row["weight"], 1000 * 3.5 / 7000.0, places=6)
        # 幂等：同日重写不产生第二行
        write_positions_daily(self.db, account_id="a1", trade_date="2026-12-15",
                              total_value=7000.0)
        count = self.db.fetchone(
            "SELECT COUNT(*) AS c FROM paper_positions_daily")["c"]
        self.assertEqual(count, 1)

    def test_close_map_and_zero_total(self):
        from app.paper.db import write_positions_daily
        self._insert_position("a2", "510300.XSHG", 1000, 3.5)
        self._insert_position("a2", "510500.XSHG", 200, 6.0)
        written = write_positions_daily(
            self.db, account_id="a2", trade_date="2026-12-15",
            total_value=5000.0, close_map={"510300.XSHG": 4.0})
        self.assertEqual(written, 2)
        row = self.db.fetchone(
            "SELECT * FROM paper_positions_daily"
            " WHERE account_id='a2' AND order_book_id='510300.XSHG'")
        self.assertAlmostEqual(row["value"], 4000.0, places=6)  # 收盘价优先
        self.assertAlmostEqual(row["weight"], 4000.0 / 5000.0, places=6)
        row2 = self.db.fetchone(
            "SELECT * FROM paper_positions_daily"
            " WHERE account_id='a2' AND order_book_id='510500.XSHG'")
        self.assertAlmostEqual(row2["value"], 1200.0, places=6)  # 缺价回退 avg_price
        # total_value <= 0 → weight 全 0；close_map=None → 退 avg_price
        write_positions_daily(self.db, account_id="a2", trade_date="2026-12-16",
                              total_value=0.0, close_map=None)
        row3 = self.db.fetchone(
            "SELECT * FROM paper_positions_daily"
            " WHERE account_id='a2' AND trade_date='2026-12-16'"
            " AND order_book_id='510300.XSHG'")
        self.assertAlmostEqual(row3["value"], 3500.0, places=6)
        self.assertAlmostEqual(row3["weight"], 0.0, places=6)

    def test_cross_account_isolation(self):
        from app.paper.db import write_positions_daily
        self._insert_position("a4", "510300.XSHG", 100, 2.0)
        self._insert_position("a5", "510300.XSHG", 500, 3.0)
        # 先写 a5 诱饵，再写 a4 同日快照
        write_positions_daily(self.db, account_id="a5", trade_date="2026-12-15",
                              total_value=1500.0)
        write_positions_daily(self.db, account_id="a4", trade_date="2026-12-15",
                              total_value=1000.0)
        # a4 快照只含自身持仓（不被 a5 污染）
        rows4 = self.db.fetchall(
            "SELECT * FROM paper_positions_daily WHERE account_id='a4'")
        self.assertEqual(len(rows4), 1)
        self.assertAlmostEqual(rows4[0]["value"], 200.0, places=6)
        self.assertAlmostEqual(rows4[0]["weight"], 200.0 / 1000.0, places=6)
        # a4 重写不触碰 a5 诱饵行
        row5 = self.db.fetchone(
            "SELECT * FROM paper_positions_daily"
            " WHERE account_id='a5' AND trade_date='2026-12-15'")
        self.assertIsNotNone(row5)
        self.assertAlmostEqual(row5["value"], 1500.0, places=6)
        self.assertAlmostEqual(row5["weight"], 1.0, places=6)
        # 两账户合计仅 2 行，无跨账户串写
        total = self.db.fetchone(
            "SELECT COUNT(*) AS c FROM paper_positions_daily")["c"]
        self.assertEqual(total, 2)

    def test_no_positions_writes_nothing(self):
        from app.paper.db import write_positions_daily
        written = write_positions_daily(self.db, account_id="a3",
                                        trade_date="2026-12-15",
                                        total_value=1000.0)
        self.assertEqual(written, 0)
        row = self.db.fetchone(
            "SELECT COUNT(*) AS c FROM paper_positions_daily"
            " WHERE account_id='a3'")
        self.assertEqual(row["c"], 0)


# ---------------------------------------------------------------------------
# 计划 C T2：jq 批跑（engine=jq / jq_compat 日线环）日终持仓快照
#   handle_bar 收盘相位 → JQRuntime._position_rows → 包装收尾写
#   run_dir/positions.json → runner 合入 extracted.json payload["positions"]
# 红线：不跑真 rqalpha 子进程——runtime 直接驱动 + 假 _rqapi 撮合、
# runner 用 mock subprocess.run（对齐 test_batch_subset 实践）。
# ---------------------------------------------------------------------------

_JQ_TWO_DAY_SOURCE = """\
from jqdata import *

def initialize(context):
    g.sec1 = '510310.XSHG'
    g.sec2 = '510500.XSHG'

def handle_data(context, data):
    d = str(context.now.date())
    if d == '2026-01-05':
        order_value(g.sec1, context.portfolio.cash)
    elif d == '2026-01-06':
        order_target(g.sec1, 0)
        order_value(g.sec2, context.portfolio.cash)
    # 2026-01-07：不下任何单（纯持有日，稠密语义仍须有行）
"""

_JQ_FLAT_SOURCE = """\
from jqdata import *

def initialize(context):
    g.sec = '510310.XSHG'

def handle_data(context, data):
    pass
"""

_PRICES = {"510310.XSHG": 4.0, "510500.XSHG": 6.0}


class _FakeBatchPosition:
    def __init__(self, obid):
        self.order_book_id = obid
        self.quantity = 0
        self.avg_price = _PRICES[obid]
        self.market_value = 0.0


class _FakeBatchPortfolio:
    def __init__(self, cash=1000000.0):
        self.cash = cash
        self.total_value = cash
        self.starting_cash = cash
        self.positions = {}


class _FakeFillEnv:
    """模拟 rqalpha 日线收盘撮合：order_value/order_to 就地更新假组合。

    订单通道在 jq_compat._rqapi 处截断（见测试 setUp）；清仓后保留
    零数量残留条目（rqalpha 行为），用于钉快照的零仓跳过。
    """

    def __init__(self, portfolio):
        self.p = portfolio

    def order_value(self, security, value, *args, **kwargs):
        sec = str(security)
        price = _PRICES[sec]
        qty = int(min(float(value), self.p.cash) // price)
        if qty <= 0:
            return None
        pos = self.p.positions.setdefault(sec, _FakeBatchPosition(sec))
        pos.quantity += qty
        pos.avg_price = price
        self.p.cash -= qty * price
        self._recompute()
        return None

    def order_to(self, security, target, *args, **kwargs):
        sec = str(security)
        pos = self.p.positions.get(sec)
        if pos is None:
            return None
        delta = int(target) - pos.quantity
        self.p.cash -= delta * _PRICES[sec]
        pos.quantity += delta  # 清仓不删条目（rqalpha 保留零仓残留）
        self._recompute()
        return None

    def _recompute(self):
        mv = 0.0
        for sec, pos in self.p.positions.items():
            pos.market_value = pos.quantity * _PRICES[sec]
            mv += pos.market_value
        self.p.total_value = self.p.cash + mv


class JQRuntimePositionSnapshotTest(unittest.TestCase):
    """日线环 handle_bar 日终快照行（batch 模式，假 _rqapi 撮合）。"""

    def setUp(self):
        from app.batch import jq_compat
        self.jq_compat = jq_compat
        self.portfolio = _FakeBatchPortfolio()
        fill = _FakeFillEnv(self.portfolio)
        # build_namespace 以 getattr(_rqapi, name) 捕获订单入口（exec_strategy
        # 时求值），fake 命名空间须在 exec_strategy 之前挂上；测试内其余
        # _rqapi 消费点（日历/昨交易日）在本策略路径不触达
        self._patcher = patch.object(
            jq_compat, "_rqapi",
            SimpleNamespace(order_value=fill.order_value,
                            order_to=fill.order_to))
        self._patcher.start()

    def tearDown(self):
        self._patcher.stop()

    def _runtime(self, source):
        rt = self.jq_compat.JQRuntime(source, source_name="snapshot_test")
        rt.exec_strategy()
        # 单一 context 跨日复用（rqalpha 语义：同实例、now 内部推进——
        # handle_bar 会缓存 _wrapped_context，逐日新建会令代理停留在旧 now）
        self.ctx = SimpleNamespace(
            now=datetime(2026, 1, 5, 15, 0, 0),
            portfolio=self.portfolio,
            run_info=SimpleNamespace(stock_starting_cash=1000000.0))
        return rt

    def _bar(self, rt, year, month, day):
        self.ctx.now = datetime(year, month, day, 15, 0, 0)
        rt.handle_bar(self.ctx, {})

    def test_two_day_rebalance_rows(self):
        rt = self._runtime(_JQ_TWO_DAY_SOURCE)
        self._bar(rt, 2026, 1, 5)
        rows = rt.position_rows()
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(set(row.keys()),
                         {"date", "security", "market_value", "weight"})
        self.assertEqual(row["date"], "2026-01-05")
        self.assertEqual(row["security"], "510310.XSHG")
        self.assertAlmostEqual(row["market_value"], 1000000.0, places=2)
        self.assertAlmostEqual(row["weight"], 1.0, places=6)
        # 第二日调仓：510310 清仓（零数量残留行不进表），510500 新行
        self._bar(rt, 2026, 1, 6)
        rows = rt.position_rows()
        self.assertEqual(len(rows), 2)
        day2 = rows[-1]
        self.assertEqual(day2["date"], "2026-01-06")
        self.assertEqual(day2["security"], "510500.XSHG")
        self.assertAlmostEqual(day2["market_value"], 999996.0, places=2)
        self.assertAlmostEqual(day2["weight"], 999996.0 / 1000000.0,
                               places=6)

    def test_holding_day_without_trades_still_recorded(self):
        # 稠密语义：持仓日即使零委托也记行（堆叠图不断档）
        rt = self._runtime(_JQ_TWO_DAY_SOURCE)
        self._bar(rt, 2026, 1, 5)
        self._bar(rt, 2026, 1, 6)
        self._bar(rt, 2026, 1, 7)
        rows = rt.position_rows()
        dates = sorted({r["date"] for r in rows})
        self.assertEqual(dates, ["2026-01-05", "2026-01-06", "2026-01-07"])
        day3 = [r for r in rows if r["date"] == "2026-01-07"]
        self.assertEqual([r["security"] for r in day3], ["510500.XSHG"])

    def test_flat_days_produce_no_rows(self):
        # 与 T1 paper 侧「无持仓日不写行」对齐：空仓日无任何行
        rt = self._runtime(_JQ_FLAT_SOURCE)
        self._bar(rt, 2026, 1, 5)
        self._bar(rt, 2026, 1, 6)
        self.assertEqual(rt.position_rows(), [])


class WrapperPositionsDumpTest(unittest.TestCase):
    """包装模板收尾：position_rows() → 本 run job 目录 positions.json。"""

    _FAKE_ROWS = [{"date": "2026-01-05", "security": "510310.XSHG",
                   "market_value": 1000000.0, "weight": 1.0}]

    def test_wrapper_template_dumps_positions_json(self):
        from app.batch.wrapper_gen import generate_wrapper
        with tempfile.TemporaryDirectory() as tmp:
            text = generate_wrapper(Path(tmp), "original_strategy.txt",
                                    source_name="83 双均线.txt")
        self.assertIn("position_rows", text)
        # 落点必须是 cwd（执行期 job 目录）而非烘焙 _job_dir——镜像包装
        # （jq_replay 生成、direct_source 直通执行）的 _job_dir 是共享源目录
        self.assertIn('os.path.join(os.getcwd(), "positions.json")', text)
        # 收尾语义 = atexit 注册（非 exec 末尾直调：异常路径须也能落盘）
        self.assertIn("atexit.register(_dump_positions)", text)
        compile(text, "strategy.py", "exec")  # 模板插值不得破坏语法

    def test_wrapper_exec_dumps_to_cwd_via_atexit(self):
        """exec 生成码 + 假 _ns：行为牙齿（变异 _job_dir / 末尾直调 → 红）。

        job_dir（生成时烘焙）≠ cwd（执行期目录）——写错落点即红；捕获
        atexit.register 回调而非真退场，再调用验证落盘内容与位置。
        """
        import atexit
        from app.batch import jq_compat
        from app.batch.wrapper_gen import generate_wrapper
        with tempfile.TemporaryDirectory() as tmp:
            job_dir = Path(tmp) / "baked_job"   # 烘焙路径（模拟镜像的共享源目录）
            run_dir = Path(tmp) / "live_job"    # 执行期 cwd（本 run job 目录）
            job_dir.mkdir()
            run_dir.mkdir()
            text = generate_wrapper(job_dir, "original_strategy.txt",
                                    source_name="镜像策略.py")
            fake_ns = {"init": lambda *a: None, "handle_bar": lambda *a: None,
                       "runtime": SimpleNamespace(
                           position_rows=lambda: [dict(r)
                                                  for r in self._FAKE_ROWS])}
            captured = []
            self.addCleanup(os.chdir, os.getcwd())
            os.chdir(run_dir)
            with patch.object(jq_compat, "load_jq_strategy",
                              lambda path: fake_ns), \
                    patch("atexit.register", side_effect=captured.append):
                exec(compile(text, "strategy.py", "exec"),
                     {"__name__": "wrapper_exec_test"})
                self.assertEqual(len(captured), 1,
                                 "收尾必须经 atexit.register 注册")
                captured[0]()
            written = run_dir / "positions.json"
            self.assertTrue(written.exists(),
                            "positions.json 必须落在执行期 cwd（job 目录）")
            self.assertEqual(json.loads(written.read_text(encoding="utf-8")),
                             self._FAKE_ROWS)
            # 越界钉：烘焙 _job_dir 下不得出现文件（镜像共享目录零污染）
            self.assertFalse((job_dir / "positions.json").exists())


_RUNNER_RESULT_PAYLOAD = {
    "summary": {
        "total_returns": 0.0523, "annualized_returns": 0.31,
        "max_drawdown": 0.034, "sharpe": 1.21, "alpha": 0.02,
        "beta": 0.21, "volatility": 0.06,
        "benchmark_total_returns": -0.11,
        "total_value": 1052300.0, "win_rate": 0.55, "turnover": 3.2},
    "trades": [{"date": "2026-01-05", "sid": "buy",
                "order_book_id": "510310.XSHG"}],
}

_JQ_CORPUS_MIN = ("from jqdata import *\n\n"
                  "def initialize(context):\n    pass\n")


class RunnerMergePositionsTest(unittest.TestCase):
    """run_one 合入 positions.json → extracted.json payload["positions"]。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.base_dir = Path(self._tmp.name)
        # env 精确存档恢复（红线：不泄漏覆写毒化后续测试）
        self._old_env = {k: os.environ.get(k) for k in
                         ("BACKTEST_BASE_DIR", "BACKTEST_BATCH_DB_PATH")}
        os.environ["BACKTEST_BASE_DIR"] = str(self.base_dir)
        os.environ["BACKTEST_BATCH_DB_PATH"] = \
            str(self.base_dir / "batch.sqlite3")
        app = Flask(__name__)
        app.config.update(DB_TYPE="sqlite",
                          BACKTEST_BASE_DIR=str(self.base_dir),
                          RQALPHA_BUNDLE_PATH=str(self.base_dir / "bundle"),
                          TESTING=True)
        self.app_ctx = app.app_context()
        self.app_ctx.push()
        from app.batch.db import batch_transaction
        with batch_transaction():  # 幂等建表
            pass
        source = self.base_dir / "corpus" / "s1.txt"
        source.parent.mkdir(parents=True, exist_ok=True)
        source.write_text(_JQ_CORPUS_MIN, encoding="utf-8")
        with batch_transaction() as db:
            db.replace_into(
                "batch_strategies",
                ["id", "source_path", "folder", "name", "ext", "file_size",
                 "classification", "reasons", "features", "scanned_at",
                 "updated_at"],
                ("s1", str(source), "corpus", "s1", ".txt",
                 source.stat().st_size, "runnable", "[]",
                 json.dumps({"benchmark": "000300.XSHG",
                             "order_cost": None}),
                 "2026-12-17T00:00:00", "2026-12-17T00:00:00"))

    def tearDown(self):
        self.app_ctx.pop()
        for k, v in self._old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self._tmp.cleanup()

    def _runner(self):
        from app.batch.runner import BatchRunner
        from app.database import DatabaseConfig
        return BatchRunner(
            db_config_dict=DatabaseConfig.from_flask_config("batch").to_dict(),
            base_dir=str(self.base_dir),
            bundle_path=str(self.base_dir / "bundle"),
            app_root=str(self.base_dir),
            start_date="2026-01-01", end_date="2026-02-27",
            cash=1000000, timeout_seconds=60,
            rqalpha_command=["fake-python", "-m", "rqalpha"],
        )

    def _strategy_row(self):
        from app.batch.db import batch_transaction
        with batch_transaction() as db:
            row = db.fetchone(
                "SELECT * FROM batch_strategies WHERE id = ?", ("s1",))
        return dict(row)

    def _run_with_fake_subprocess(self, positions):
        """mock rqalpha 子进程（写 result.pkl，可选写 positions.json）。"""
        def _fake(command, cwd=None, **kwargs):
            job_dir = Path(cwd)
            with open(job_dir / "result.pkl", "wb") as f:
                pickle.dump(_RUNNER_RESULT_PAYLOAD, f)
            if positions is not None:
                (job_dir / "positions.json").write_text(
                    json.dumps(positions, ensure_ascii=False),
                    encoding="utf-8")

            class _P:
                returncode = 0
            return _P()

        with patch("subprocess.run", side_effect=_fake):
            outcome = self._runner().run_one(self._strategy_row(),
                                             batch_tag="t-positions")
        self.assertEqual(outcome["status"], "success")
        from app.batch.db import batch_transaction
        with batch_transaction() as db:
            run = db.fetchone(
                "SELECT run_dir FROM batch_runs WHERE id = ?",
                (outcome["run_id"],))
        extracted_path = Path(run["run_dir"]) / "extracted.json"
        self.assertTrue(extracted_path.exists())
        return json.loads(extracted_path.read_text(encoding="utf-8"))

    def test_rqalpha_direct_env_injection_and_merge(self):
        """engine=rqalpha 直通端到端：strategy.py 含引导段 + env
        BQ_POSITIONS_OUT 指 job_dir/positions.json（与 T2 jq 路径 cwd 语义
        同落点）→ _merge_positions_into_extracted 零改动通吃。"""
        rows = [{"date": "2026-01-05", "security": "510300.XSHG",
                 "market_value": 400000.0, "weight": 0.4}]
        captured = {}

        def _fake(command, cwd=None, **kwargs):
            env = kwargs.get("env") or {}
            captured["out_path"] = env.get("BQ_POSITIONS_OUT")
            # 模拟引导段 atexit：按 env 指定路径写 JSON
            Path(captured["out_path"]).write_text(
                json.dumps(rows, ensure_ascii=False), encoding="utf-8")
            with open(Path(cwd) / "result.pkl", "wb") as f:
                pickle.dump(_RUNNER_RESULT_PAYLOAD, f)

            class _P:
                returncode = 0
            return _P()

        strategy = {"id": "w-rqa", "name": "w-rqa", "engine": "rqalpha",
                    "source_text": "def init(context):\n    pass\n",
                    "features": {}}
        with patch("subprocess.run", side_effect=_fake):
            outcome = self._runner().run_one(strategy, batch_tag="t-rqa-env")
        self.assertEqual(outcome["status"], "success")
        from app.batch.db import batch_transaction
        with batch_transaction() as db:
            run = db.fetchone("SELECT run_dir FROM batch_runs WHERE id = ?",
                              (outcome["run_id"],))
        job_dir = Path(run["run_dir"])
        self.assertEqual(captured["out_path"],
                         str(job_dir / "positions.json"))
        # 直通 strategy.py 追加了引导段（原文保留、handle_bar 被包装）
        strategy_text = (job_dir / "strategy.py").read_text(encoding="utf-8")
        self.assertIn("__bq_recorder_rows__", strategy_text)
        self.assertIn("def init(context):", strategy_text)
        # merge 通吃：helper 不改，rqalpha 路径持仓照常入 extracted
        extracted = json.loads(
            (job_dir / "extracted.json").read_text(encoding="utf-8"))
        self.assertEqual(extracted["positions"], rows)

    def test_positions_merged_into_extracted(self):
        rows = [{"date": "2026-01-05", "security": "510310.XSHG",
                 "market_value": 500000.0, "weight": 0.5}]
        extracted = self._run_with_fake_subprocess(rows)
        self.assertEqual(extracted["positions"], rows)
        # 既有字段不受影响（extractor 产物零回归）
        self.assertIn("summary", extracted)
        self.assertIn("trades", extracted)

    def test_missing_positions_json_merges_empty(self):
        # 文件缺失（旧 run / 超时 SIGKILL / 非 jq 引擎）→ []，不报错
        extracted = self._run_with_fake_subprocess(None)
        self.assertEqual(extracted["positions"], [])


# ---------------------------------------------------------------------------
# 计划 C T3：engine=rqalpha 原生批跑持仓 recorder
#   直通 strategy.py = 原文 + recorder_bootstrap 引导段：包装模块级
#   handle_bar，每次调用后把 context.portfolio.positions 快照进
#   __bq_recorder_rows__，atexit 按 env BQ_POSITIONS_OUT 写 JSON（批跑
#   runner 注入 job_dir/positions.json，与 T2 jq 路径 cwd 同落点 → merge
#   零改动通吃）。红线：workbench 直跑零影响（snippet 只随批跑直通注入，
#   且 dump 由 env 门控）。不跑真 rqalpha——假 user context 直接 exec。
# ---------------------------------------------------------------------------

_RQ_DIRECT_SOURCE = """\
calls = []


def init(context):
    pass


def handle_bar(context, bar_dict):
    calls.append(str(context.now.date()))
    return "tick"
"""

_RQ_NO_HANDLE_BAR_SOURCE = """\
def init(context):
    pass
"""

_RQ_BROKEN_HANDLE_BAR_SOURCE = """\
handle_bar = 42
"""


class _FakeRecorderPosition:
    def __init__(self, market_value):
        self.market_value = market_value


class RecorderBootstrapTest(unittest.TestCase):
    """引导段 exec 行为：逐 bar 记录、env 门控 dump、原函数零影响。"""

    def _exec_direct(self, source=_RQ_DIRECT_SOURCE):
        """exec wrapper_gen 生成的直通 strategy.py，返回 (ns, atexit 回调)。"""
        from app.batch.wrapper_gen import generate_strategy_py
        text = generate_strategy_py(source, engine="rqalpha")
        captured = []
        ns = {"__name__": "recorder_bootstrap_exec_test"}
        with patch("atexit.register", side_effect=captured.append):
            exec(compile(text, "strategy.py", "exec"), ns)
        self.assertEqual(len(captured), 1, "引导段必须经 atexit.register 注册")
        return ns, captured[0]

    @staticmethod
    def _context(day, positions, total_value):
        return SimpleNamespace(
            now=datetime(2026, 1, day, 15, 0, 0),
            portfolio=SimpleNamespace(positions=positions,
                                      total_value=total_value))

    def test_generate_strategy_py_appends_only_for_rqalpha(self):
        from app.batch.wrapper_gen import generate_strategy_py
        # jq 直通（镜像包装体）零改动——T2 模板自带 atexit，不得二次包装
        self.assertEqual(generate_strategy_py(_RQ_DIRECT_SOURCE, engine="jq"),
                         _RQ_DIRECT_SOURCE)
        text = generate_strategy_py(_RQ_DIRECT_SOURCE, engine="rqalpha")
        self.assertTrue(text.startswith(_RQ_DIRECT_SOURCE))
        self.assertIn("__bq_recorder_rows__", text)
        compile(text, "strategy.py", "exec")  # 拼接不得破坏语法

    def test_wrapper_captures_positions_per_bar(self):
        ns, _dump = self._exec_direct()
        ctx1 = self._context(
            5, {"510300.XSHG": _FakeRecorderPosition(400000.0),
                "510500.XSHG": _FakeRecorderPosition(600000.0)}, 1000000.0)
        rv1 = ns["handle_bar"](ctx1, {})
        ctx2 = self._context(
            6, {"510300.XSHG": _FakeRecorderPosition(500000.0)}, 1000000.0)
        rv2 = ns["handle_bar"](ctx2, {})
        # 原策略返回值透传、函数体行为不受影响
        self.assertEqual([rv1, rv2], ["tick", "tick"])
        self.assertEqual(ns["calls"], ["2026-01-05", "2026-01-06"])
        rows = ns["__bq_recorder_rows__"]
        self.assertEqual(len(rows), 3)  # 稠密：日 1 两行、日 2 一行
        self.assertEqual(set(rows[0].keys()),
                         {"date", "security", "market_value", "weight"})
        self.assertEqual([r["date"] for r in rows],
                         ["2026-01-05", "2026-01-05", "2026-01-06"])
        self.assertEqual([r["security"] for r in rows],
                         ["510300.XSHG", "510500.XSHG", "510300.XSHG"])
        self.assertAlmostEqual(rows[0]["market_value"], 400000.0, places=2)
        self.assertAlmostEqual(rows[0]["weight"], 0.4, places=6)
        self.assertAlmostEqual(rows[1]["weight"], 0.6, places=6)
        self.assertAlmostEqual(rows[2]["weight"], 0.5, places=6)

    def test_zero_market_value_skipped_and_zero_total_weight(self):
        # 与 T2 对齐：清仓零仓残留条目不进表；total_value<=0 → weight 0
        ns, _dump = self._exec_direct()
        ctx = self._context(
            5, {"A.XSHG": _FakeRecorderPosition(0.0),
                "B.XSHG": _FakeRecorderPosition(300000.0)}, 0.0)
        ns["handle_bar"](ctx, {})
        rows = ns["__bq_recorder_rows__"]
        self.assertEqual([r["security"] for r in rows], ["B.XSHG"])
        self.assertEqual(rows[0]["weight"], 0)

    def test_no_handle_bar_is_silent(self):
        # 仅 init 型策略：不注入、无行、dump 不炸
        ns, dump = self._exec_direct(_RQ_NO_HANDLE_BAR_SOURCE)
        self.assertNotIn("handle_bar", ns)
        self.assertEqual(ns["__bq_recorder_rows__"], [])
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "positions.json"
            with patch.dict(os.environ, {"BQ_POSITIONS_OUT": str(out)}):
                dump()
            self.assertEqual(json.loads(out.read_text(encoding="utf-8")), [])

    def test_non_callable_handle_bar_passes_through(self):
        # 用户重名破坏（handle_bar 非 callable）：原样放行不炸
        ns, _dump = self._exec_direct(_RQ_BROKEN_HANDLE_BAR_SOURCE)
        self.assertEqual(ns["handle_bar"], 42)
        self.assertEqual(ns["__bq_recorder_rows__"], [])

    def test_env_unset_atexit_dump_silent(self):
        # env 未设 → 不写不炸（cwd 亦零污染：落点只认 env，绝不回退 cwd）
        ns, dump = self._exec_direct()
        ctx = self._context(5, {"510300.XSHG": _FakeRecorderPosition(1000.0)},
                            2000.0)
        ns["handle_bar"](ctx, {})
        with tempfile.TemporaryDirectory() as tmp:
            self.addCleanup(os.chdir, os.getcwd())
            os.chdir(tmp)
            with patch.dict(os.environ):  # 精确存档恢复
                os.environ.pop("BQ_POSITIONS_OUT", None)
                dump()
            self.assertFalse((Path(tmp) / "positions.json").exists())

    def test_env_set_dumps_rows_to_path(self):
        ns, dump = self._exec_direct()
        ctx = self._context(5, {"510300.XSHG": _FakeRecorderPosition(400000.0)},
                            1000000.0)
        ns["handle_bar"](ctx, {})
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "positions.json"
            with patch.dict(os.environ, {"BQ_POSITIONS_OUT": str(out)}):
                dump()
            self.assertEqual(json.loads(out.read_text(encoding="utf-8")),
                             ns["__bq_recorder_rows__"])


if __name__ == "__main__":
    unittest.main()
