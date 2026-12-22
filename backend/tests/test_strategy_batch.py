# -*- coding: utf-8 -*-
"""批量回测模块测试：静态分类 / 包装与 config 生成 / runner 单策略流程。

runner 集成测试 mock rqalpha 子进程（真实执行已由试点验证），
重点验证：job 产物布局、runs_index、指标提取、batch_runs 落库、失败路径。
"""
import json
import os
import pickle
import sys
import tempfile
import unittest
from datetime import date as _date
from pathlib import Path
from unittest.mock import patch

import yaml
from flask import Flask

# 预导入：patch subprocess.run 后，h5py 导入链里的 platform.uname()
# 会经 check_output→run 触发假对象；提前完成导入避开污染
import pandas  # noqa: F401,E402
import h5py  # noqa: F401,E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

_SIMPLE_JQ_SOURCE = """\
该策略由聚宽用户分享，仅供学习交流使用。
原文网址：https://www.joinquant.com/post/15265

原文策略源码如下：

from jqdata import *

def initialize(context):
    g.security = '510310.XSHG'
    set_benchmark('000300.XSHG')
    set_order_cost(OrderCost(open_tax=0, close_tax=0.001, \\
                             open_commission=0.0003, close_commission=0.0003,\\
                             min_commission=5), type='stock')
    run_daily(trade, 'every_bar')

def trade(context):
    close_data = attribute_history(g.security, 10, '1d', ['close'], df=False)
    if close_data['close'].mean() > 0:
        order_value(g.security, context.portfolio.cash)
"""


def _write(tmp: Path, name: str, content: str) -> Path:
    path = tmp / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


class StaticScanTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_simple_jq_strategy_runnable(self):
        from app.batch.static_scan import scan_file
        path = _write(self.tmp, "s1.txt", _SIMPLE_JQ_SOURCE)
        result = scan_file(str(path))
        self.assertEqual(result["classification"], "runnable")
        self.assertEqual(result["reasons"], [])
        self.assertEqual(result["features"]["benchmark"], "000300.XSHG")
        cost = result["features"]["order_cost"]
        self.assertIsNotNone(cost)
        self.assertEqual(cost["type"], "stock")
        self.assertAlmostEqual(cost["open_commission"], 0.0003)
        self.assertTrue(result["features"]["strip_warning"])  # 有文章头
        self.assertEqual(result["features"]["schedules"]["run_daily"], 1)
        self.assertIn("attribute_history", result["features"]["data_apis"])

    def test_not_strategy(self):
        from app.batch.static_scan import scan_file
        path = _write(self.tmp, "research.py",
                      "import pandas as pd\ndf = pd.read_csv('x.csv')\nprint(df)\n")
        result = scan_file(str(path))
        self.assertEqual(result["classification"], "not_strategy")

    def test_jqlib_unsupported(self):
        from app.batch.static_scan import scan_file
        path = _write(self.tmp, "s2.txt",
                      "from jqdata import *\nfrom jqlib.technical_analysis import *\n"
                      "def initialize(context):\n    pass\n")
        result = scan_file(str(path))
        self.assertEqual(result["classification"], "unsupported")
        self.assertTrue(any("jqlib" in r for r in result["reasons"]))

    def test_fundamentals_runnable(self):
        # get_fundamentals 已由本地缓存层（jq_local_data + akshare）支持
        from app.batch.static_scan import scan_file
        path = _write(self.tmp, "s3.txt",
                      "from jqdata import *\n"
                      "def initialize(context):\n    pass\n"
                      "def trade(context):\n"
                      "    q = query(valuation.market_cap)\n"
                      "    get_fundamentals(q)\n")
        result = scan_file(str(path))
        self.assertEqual(result["classification"], "runnable")

    def test_index_stocks_runnable(self):
        # get_index_stocks 已由指数成分本地快照支持
        from app.batch.static_scan import scan_file
        path = _write(self.tmp, "s4.txt",
                      "from jqdata import *\n"
                      "def initialize(context):\n    pass\n"
                      "def trade(context):\n"
                      "    stocks = get_index_stocks('000300.XSHG')\n")
        result = scan_file(str(path))
        self.assertEqual(result["classification"], "runnable")

    def test_concept_stocks_unsupported(self):
        # 概念板块成分需要 rqdatac（免费源无聚宽概念口径）
        from app.batch.static_scan import scan_file
        path = _write(self.tmp, "s7.txt",
                      "from jqdata import *\n"
                      "def initialize(context):\n    pass\n"
                      "def trade(context):\n"
                      "    stocks = get_concept_stocks('GN001')\n")
        result = scan_file(str(path))
        self.assertEqual(result["classification"], "unsupported")

    def test_heavy_import_needs_review(self):
        # venv 装不上的重依赖 → needs_review（mock 环境不可用）
        from app.batch import static_scan
        from app.batch.static_scan import scan_file
        path = _write(self.tmp, "s5.txt",
                      "from jqdata import *\nimport sklearn.cluster\n"
                      "def initialize(context):\n    pass\n")
        with patch.object(static_scan, "_heavy_import_blocked",
                          lambda mod: True):
            result = scan_file(str(path))
        self.assertEqual(result["classification"], "needs_review")

    def test_heavy_and_unsupported_is_unsupported(self):
        # unsupported 原因优先于 needs_review（jqlib + 装不上的重依赖）
        from app.batch import static_scan
        from app.batch.static_scan import scan_file
        path = _write(self.tmp, "s6.txt",
                      "from jqdata import *\nimport sklearn\n"
                      "def initialize(context):\n    pass\n"
                      "def trade(context):\n    import jqlib.alpha191\n")
        with patch.object(static_scan, "_heavy_import_blocked",
                          lambda mod: True):
            result = scan_file(str(path))
        self.assertEqual(result["classification"], "unsupported")

    def test_commission_mapping(self):
        from app.batch.static_scan import commission_mapping
        stock = {"type": "stock", "open_commission": 0.0003,
                 "close_commission": 0.0003, "close_tax": 0.001,
                 "min_commission": 5}
        mapping = commission_mapping(stock)
        self.assertAlmostEqual(mapping["stock_commission_multiplier"], 0.375)
        self.assertAlmostEqual(mapping["tax_multiplier"], 2.0)
        self.assertEqual(mapping["stock_min_commission"], 5.0)
        # fund 类型由运行时 decider 处理，config 映射为空
        self.assertEqual(commission_mapping({"type": "fund"}), {})
        self.assertEqual(commission_mapping(None), {})


class WrapperGenTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_generate_config_valid_yaml(self):
        from app.batch.wrapper_gen import generate_config
        text = generate_config(
            start_date="2026-01-01", end_date="2026-12-11", cash=1000000,
            benchmark="000300.XSHG", bundle_path=str(self.tmp / "bundle"),
            output_file=str(self.tmp / "result.pkl"),
            commission_mapping={"stock_commission_multiplier": 0.375,
                                "stock_min_commission": 5})
        parsed = yaml.safe_load(text)
        # YAML 会把 2026-01-01 解析为 date（rqalpha 同样接受）
        self.assertEqual(str(parsed["base"]["start_date"]), "2026-01-01")
        self.assertEqual(parsed["base"]["accounts"]["STOCK"], 1000000)
        self.assertEqual(parsed["mod"]["sys_transaction_cost"]
                         ["stock_commission_multiplier"], 0.375)
        self.assertEqual(parsed["mod"]["sys_analyser"]["benchmark"],
                         "000300.XSHG")

    def test_generate_config_without_mapping(self):
        from app.batch.wrapper_gen import generate_config
        text = generate_config(
            start_date="2026-01-01", end_date="2026-12-11", cash=1000000,
            benchmark="000300.XSHG", bundle_path=str(self.tmp / "bundle"),
            output_file=str(self.tmp / "result.pkl"))
        parsed = yaml.safe_load(text)
        self.assertNotIn("sys_transaction_cost", parsed["mod"])

    def test_generate_config_rejects_benchmark_injection(self):
        # 生成处兜底断言：批量链 benchmark 来自语料扫描 features（用户可控
        # 输入）且被裸插进 config.yml——越界（YAML 注入面）即报错不生成
        from app.batch.wrapper_gen import generate_config
        for benchmark in ("000300.XSHG\n  evil: 1", "000300.XSHG\n",
                          "x" * 17, "a:b", "a b", "", "#comment"):
            with self.subTest(benchmark=benchmark[:12]):
                with self.assertRaises(ValueError) as ctx:
                    generate_config(
                        start_date="2026-01-01", end_date="2026-12-11",
                        cash=1000000, benchmark=benchmark,
                        bundle_path=str(self.tmp / "bundle"),
                        output_file=str(self.tmp / "result.pkl"))
                self.assertIn("benchmark", str(ctx.exception))
        # 错误消息不回显注入值本身
        with self.assertRaises(ValueError) as ctx:
            generate_config(
                start_date="2026-01-01", end_date="2026-12-11",
                cash=1000000,
                benchmark="000300.XSHG\nmod:\n  sys_analyser:\n    output_file: /tmp/evil.pkl",
                bundle_path=str(self.tmp / "bundle"),
                output_file=str(self.tmp / "result.pkl"))
        self.assertNotIn("sys_analyser", str(ctx.exception))

    def test_generate_wrapper_contains_abs_path(self):
        from app.batch.wrapper_gen import generate_wrapper
        job_dir = self.tmp / "runs" / "2026-12-14" / "jobid123"
        text = generate_wrapper(job_dir, "original_strategy.txt",
                                source_name="83 双均线.txt")
        # 绝对路径字面量（Windows 下反斜杠被转义为 \\）
        escaped = str(job_dir).replace("\\", "\\\\")
        self.assertIn(escaped, text)
        self.assertIn("load_jq_strategy", text)
        self.assertIn("original_strategy.txt", text)


class BatchRunnerTestCase(unittest.TestCase):
    """run_one 全流程（mock rqalpha 子进程 + 假 result.pkl）。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.base_dir = Path(self._tmp.name)
        self._old_env = os.environ.get("BACKTEST_BASE_DIR")
        os.environ["BACKTEST_BASE_DIR"] = str(self.base_dir)

        app = Flask(__name__)
        app.config.update(DB_TYPE="sqlite",
                          BACKTEST_BASE_DIR=str(self.base_dir),
                          RQALPHA_BUNDLE_PATH=str(self.base_dir / "bundle"),
                          TESTING=True)
        self.app_ctx = app.app_context()
        self.app_ctx.push()

        from app.batch.db import batch_transaction, init_batch_database
        from app.database import get_db_connection
        with get_db_connection("batch") as db:
            init_batch_database(db)

        # 插入一条 runnable 策略记录
        self.strategy_id = "test_strategy_1"
        source = _write(self.base_dir, "src/测试策略.txt", _SIMPLE_JQ_SOURCE)
        with batch_transaction() as db:
            db.replace_into(
                "batch_strategies",
                ["id", "source_path", "folder", "name", "ext", "file_size",
                 "classification", "reasons", "features", "scanned_at",
                 "updated_at"],
                (self.strategy_id, str(source), "src", "测试策略", ".txt",
                 source.stat().st_size, "runnable", "[]",
                 json.dumps({"benchmark": "000300.XSHG",
                             "order_cost": None}),
                 "2026-12-14T00:00:00", "2026-12-14T00:00:00"))

    def tearDown(self):
        self.app_ctx.pop()
        if self._old_env is None:
            os.environ.pop("BACKTEST_BASE_DIR", None)
        else:
            os.environ["BACKTEST_BASE_DIR"] = self._old_env
        self._tmp.cleanup()

    def _runner(self):
        from app.batch.runner import BatchRunner
        from app.batch.db import get_batch_db_path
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

    def test_run_one_success(self):
        runner = self._runner()
        strategy = self._get_strategy(self.strategy_id)

        def _fake(command, cwd=None, **kwargs):
            job_dir = Path(cwd)
            # 验证包装与 config 已生成
            self.assertTrue((job_dir / "strategy.py").exists())
            self.assertTrue((job_dir / "config.yml").exists())
            self.assertTrue((job_dir / "original_strategy.txt").exists())
            self.assertTrue((job_dir / "status.json").exists())
            result = {"summary": {
                "total_returns": 0.0523, "annualized_returns": 0.31,
                "max_drawdown": 0.034, "sharpe": 1.21, "alpha": 0.02,
                "beta": 0.21, "volatility": 0.06,
                "benchmark_total_returns": -0.11,
                "excess_annual_returns": 0.4, "total_value": 1052300.0,
                "win_rate": 0.55, "turnover": 3.2},
                "trades": [{"date": "2026-01-05", "sid": "buy",
                            "order_book_id": "510310.XSHG"}]}
            with open(job_dir / "result.pkl", "wb") as f:
                pickle.dump(result, f)

            class _P:
                returncode = 0
            return _P()

        with patch("subprocess.run", side_effect=_fake):
            outcome = runner.run_one(strategy, batch_tag="test")

        self.assertEqual(outcome["status"], "success")
        metrics = outcome["metrics"]
        self.assertAlmostEqual(metrics["total_return"], 0.0523)
        self.assertAlmostEqual(metrics["benchmark_return"], -0.11)
        self.assertAlmostEqual(metrics["excess_return"], 0.1623)
        self.assertEqual(metrics["trade_count"], 1)

        # batch_runs 落库
        from app.batch.service import BatchService
        service = BatchService()
        run = service.get_run(outcome["run_id"])
        self.assertIsNotNone(run)
        self.assertEqual(run["status"], "success")
        self.assertEqual(run["name"], "测试策略")
        self.assertAlmostEqual(run["sharpe"], 1.21)

        # runs_index 与 status.json（现有任务体系兼容）
        index_path = self.base_dir / "runs_index" / f"{outcome['job_id']}.json"
        self.assertTrue(index_path.exists())
        index = json.loads(index_path.read_text(encoding="utf-8"))
        self.assertEqual(index["status"], "FINISHED")
        status = json.loads((Path(run["run_dir"]) / "status.json")
                            .read_text(encoding="utf-8"))
        self.assertEqual(status["status"], "FINISHED")

    def test_run_one_zero_trade_marks_no_trade(self):
        """成功但零成交 → no_trade（指标无意义的运行不算 success）。"""
        runner = self._runner()
        strategy = self._get_strategy(self.strategy_id)

        def _fake(command, cwd=None, **kwargs):
            job_dir = Path(cwd)
            result = {"summary": {
                "total_returns": 0.0, "annualized_returns": 0.0,
                "max_drawdown": 0.0, "sharpe": None, "alpha": None,
                "beta": None, "volatility": None,
                "benchmark_total_returns": -0.11,
                "total_value": 1000000.0, "win_rate": None,
                "turnover": 0.0}}
            with open(job_dir / "result.pkl", "wb") as f:
                pickle.dump(result, f)

            class _P:
                returncode = 0
            return _P()

        with patch("subprocess.run", side_effect=_fake):
            outcome = runner.run_one(strategy, batch_tag="test")

        self.assertEqual(outcome["status"], "no_trade")
        from app.batch.service import BatchService
        run = BatchService().get_run(outcome["run_id"])
        self.assertEqual(run["status"], "no_trade")
        # 零成交策略会被批量重新选中（修复兼容层后可能产生成交）
        selected = runner._select_strategies(only_failed=False, limit=None)
        self.assertIn(self.strategy_id, [s["id"] for s in selected])

    def test_run_one_child_env_is_scrubbed(self):
        """子进程 env 脱敏：内部机密不透传，批量专用注入键保留。"""
        runner = self._runner()
        strategy = self._get_strategy(self.strategy_id)
        captured = {}

        def _fake(command, cwd=None, **kwargs):
            captured["env"] = kwargs.get("env")
            job_dir = Path(cwd)
            result = {"summary": {
                "total_returns": 0.0, "annualized_returns": 0.0,
                "max_drawdown": 0.0, "sharpe": None, "alpha": None,
                "beta": None, "volatility": None,
                "benchmark_total_returns": 0.0,
                "total_value": 1000000.0, "win_rate": None,
                "turnover": 0.0}}
            with open(job_dir / "result.pkl", "wb") as f:
                pickle.dump(result, f)

            class _P:
                returncode = 0
            return _P()

        fake_env_overrides = {
            "SECRET_KEY": "leak-me",
            "DB_PASSWORD": "leak-me",
            "ANTHROPIC_AUTH_TOKEN": "leak-me",
            "VIBE_SERVICE_TOKEN": "leak-me",
            "TUSHARE_TOKEN": "keep-me",
        }
        with patch.dict(os.environ, fake_env_overrides, clear=False), \
                patch("subprocess.run", side_effect=_fake):
            outcome = runner.run_one(strategy, batch_tag="test")

        self.assertEqual(outcome["status"], "no_trade")
        child_env = captured.get("env")
        self.assertIsInstance(child_env, dict)
        for key in ("SECRET_KEY", "DB_PASSWORD",
                    "ANTHROPIC_AUTH_TOKEN", "VIBE_SERVICE_TOKEN"):
            self.assertNotIn(key, child_env)
        # 数据源键保留（策略取数要活）
        self.assertEqual(child_env.get("TUSHARE_TOKEN"), "keep-me")
        # 批量专用注入键不受脱敏影响（scrub 之后才设置）
        self.assertEqual(child_env.get("BACKTEST_APP_ROOT"),
                         str(self.base_dir))
        self.assertEqual(child_env.get("PYTHONUTF8"), "1")

    def test_run_one_failure_no_result(self):
        runner = self._runner()
        strategy = self._get_strategy(self.strategy_id)

        class _P:
            returncode = 1

        with patch("subprocess.run", return_value=_P()):
            outcome = runner.run_one(strategy, batch_tag="test")

        self.assertEqual(outcome["status"], "failed")
        from app.batch.service import BatchService
        run = BatchService().get_run(outcome["run_id"])
        self.assertEqual(run["status"], "failed")
        self.assertIn("退出码 1", run["error_message"])
        status = json.loads((Path(run["run_dir"]) / "status.json")
                            .read_text(encoding="utf-8"))
        self.assertEqual(status["status"], "FAILED")

    def test_select_strategies_skips_succeeded(self):
        runner = self._runner()
        strategy = self._get_strategy(self.strategy_id)

        class _P:
            returncode = 1

        with patch("subprocess.run", return_value=_P()):
            runner.run_one(strategy, batch_tag="test")
        # 失败（无 success 记录）→ 两种模式都能再选出
        selected = runner._select_strategies(only_failed=False, limit=None)
        self.assertIn(self.strategy_id, [s["id"] for s in selected])
        selected = runner._select_strategies(only_failed=True, limit=None)
        self.assertIn(self.strategy_id, [s["id"] for s in selected])
        # 标记 success 后两种模式都排除（only_failed=True 语义 = 挑未成功的续跑）
        from app.batch.db import batch_transaction
        with batch_transaction() as db:
            db.execute("UPDATE batch_runs SET status = 'success' "
                       "WHERE strategy_id = ?", (self.strategy_id,))
        selected = runner._select_strategies(only_failed=False, limit=None)
        self.assertNotIn(self.strategy_id, [s["id"] for s in selected])
        selected = runner._select_strategies(only_failed=True, limit=None)
        self.assertNotIn(self.strategy_id, [s["id"] for s in selected])

    def test_select_strategies_latest_failed_after_past_success(self):
        # only_failed 语义 = 「最新 run 为 failed」——历史上成功过、之后又
        # 失败的策略属于当前失败，必须能被重跑（修复验证场景：兼容层修复后
        # 重跑全部最新失败项，不能被旧 success 记录排除）
        runner = self._runner()
        strategy = self._get_strategy(self.strategy_id)

        class _P:
            returncode = 1

        from app.batch.db import batch_transaction
        with patch("subprocess.run", return_value=_P()):
            runner.run_one(strategy, batch_tag="t-old")
        with batch_transaction() as db:
            db.execute("UPDATE batch_runs SET status='success' "
                       "WHERE batch_tag='t-old'")
        with patch("subprocess.run", return_value=_P()):
            runner.run_one(strategy, batch_tag="t-new")  # 最新 = failed
        selected = runner._select_strategies(only_failed=True, limit=None)
        self.assertIn(self.strategy_id, [s["id"] for s in selected])

    def _get_strategy(self, strategy_id):
        from app.batch.db import batch_transaction
        with batch_transaction() as db:
            row = db.fetchone(
                "SELECT * FROM batch_strategies WHERE id = ?", (strategy_id,))
        return dict(row)


if __name__ == "__main__":
    unittest.main()