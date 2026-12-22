# -*- coding: utf-8 -*-
"""批量回测按统一策略 id 子集启动 + run_one 双引擎分支测试。

fixture 对齐 test_strategy_batch.py（tmp 目录 + BACKTEST_BASE_DIR/
BACKTEST_BATCH_DB_PATH 隔离 + Flask app ctx + batch.sqlite3 建表）；
API 测试对齐 test_strategies_api.py（Flask + blueprint + JWT）。

另含审查修复回归钉：rerun 同步解析（工作台 409/未知 404）、三不沾
run_one 容错、stop 终态 stopped（串行/并行）、summary/list_runs 同秒
tie-break、strategy_ids 空列表拒绝与保序去重。

绝不真跑 rqalpha 子进程：选择路径测试 mock run_one；run_one 测试
mock subprocess.run。测试全部落 tmp，不写仓库 .local_storage。
"""
import json
import os
import pickle
import sys
import tempfile
import unittest
import uuid as _uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

import jwt
from flask import Flask

# 预导入：patch subprocess.run 后，h5py 导入链里的 platform.uname()
# 会经 check_output→run 触发假对象；提前完成导入避开污染
# （同 test_strategy_batch.py）
import pandas  # noqa: F401,E402
import h5py  # noqa: F401,E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# 工作台 rqalpha 策略：无 jq 标记（load_jq_strategy）、无 initialize/
# jqdata 导入 → detect_engine 判定 rqalpha
RQALPHA_CODE = (
    "from rqalpha.api import *\n"
    "\n"
    "\n"
    "def init(context):\n"
    "    pass\n"
    "\n"
    "\n"
    "def handle_bar(context, bar_dict):\n"
    "    pass\n"
)

JQ_CODE = """\
from jqdata import *

def initialize(context):
    g.security = '510310.XSHG'
    set_benchmark('000300.XSHG')

def trade(context):
    pass
"""

_RESULT_PAYLOAD = {
    "summary": {
        "total_returns": 0.0523, "annualized_returns": 0.31,
        "max_drawdown": 0.034, "sharpe": 1.21, "alpha": 0.02,
        "beta": 0.21, "volatility": 0.06,
        "benchmark_total_returns": -0.11,
        "excess_annual_returns": 0.4, "total_value": 1052300.0,
        "win_rate": 0.55, "turnover": 3.2},
    "trades": [{"date": "2026-01-05", "sid": "buy",
                "order_book_id": "510310.XSHG"}],
}


def _fake_subprocess_success(command, cwd=None, **kwargs):
    """假 rqalpha 子进程：写 result.pkl，返回码 0。"""
    job_dir = Path(cwd)
    with open(job_dir / "result.pkl", "wb") as f:
        pickle.dump(_RESULT_PAYLOAD, f)

    class _P:
        returncode = 0
    return _P()


class _BatchEnvMixin:
    """tmp 隔离 + Flask app ctx + batch 库建表（对齐 test_strategy_batch）。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.base_dir = Path(self._tmp.name)
        self._old_env = {}
        for key, value in (("BACKTEST_BASE_DIR", str(self.base_dir)),
                           ("BACKTEST_BATCH_DB_PATH",
                            str(self.base_dir / "batch.sqlite3"))):
            self._old_env[key] = os.environ.get(key)
            os.environ[key] = value
        app = Flask(__name__)
        app.config.update(DB_TYPE="sqlite",
                          BACKTEST_BASE_DIR=str(self.base_dir),
                          RQALPHA_BUNDLE_PATH=str(self.base_dir / "bundle"),
                          SECRET_KEY="test-secret",
                          TESTING=True)
        self.app = app
        self.app_ctx = app.app_context()
        self.app_ctx.push()
        # batch_transaction 内部 init_batch_database 幂等建表（含登记表）
        from app.batch.db import batch_transaction
        with batch_transaction():
            pass

    def tearDown(self):
        self.app_ctx.pop()
        for key, value in self._old_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self._tmp.cleanup()

    # ---------- 造数 ----------

    def _add_batch_strategy(self, sid, *, classification="runnable",
                            name=None):
        """插入一条 batch_strategies 语料行（jq 源码）。"""
        from app.batch.db import batch_transaction
        source = self.base_dir / "corpus" / f"{sid}.txt"
        source.parent.mkdir(parents=True, exist_ok=True)
        source.write_text(JQ_CODE, encoding="utf-8")
        with batch_transaction() as db:
            db.replace_into(
                "batch_strategies",
                ["id", "source_path", "folder", "name", "ext", "file_size",
                 "classification", "reasons", "features", "scanned_at",
                 "updated_at"],
                (sid, str(source), "corpus", name or sid, ".txt",
                 source.stat().st_size, classification, "[]",
                 json.dumps({"benchmark": "000300.XSHG", "order_cost": None}),
                 "2026-12-15T00:00:00", "2026-12-15T00:00:00"))

    def _add_workspace_strategy(self, stem, code):
        """写一个工作台策略文件（strategies/<stem>.py）。"""
        path = self.base_dir / "strategies" / f"{stem}.py"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(code, encoding="utf-8")
        return path

    def _registry_uuid(self, ref_id, ref_type="batch_strategy"):
        """sync_registry 登记（幂等）后返回统一 id。"""
        from app.batch.db import batch_transaction
        from app.batch.registry import sync_registry
        with batch_transaction() as db:
            sync_registry(db)
            row = db.fetchone(
                "SELECT id FROM strategies WHERE ref_type = ? AND ref_id = ?",
                (ref_type, ref_id))
        self.assertIsNotNone(row, f"登记行缺失: {ref_type}/{ref_id}")
        return row["id"]

    def _mark_run(self, strategy_id, *, status, started_at):
        """直接写 batch_runs 记录（构造选择模式的既有运行历史）。"""
        from app.batch.db import batch_transaction
        with batch_transaction() as db:
            db.replace_into(
                "batch_runs",
                ["id", "strategy_id", "status", "started_at"],
                (_uuid.uuid4().hex, strategy_id, status, started_at))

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


class BatchSubsetSelectTestCase(_BatchEnvMixin, unittest.TestCase):
    """strategy_ids 子集选择：保序 + 校验错误。"""

    def test_select_by_strategy_ids(self):
        for sid in ("b1", "b2", "b3"):
            self._add_batch_strategy(sid)
        u1 = self._registry_uuid("b1")
        self._registry_uuid("b2")
        u3 = self._registry_uuid("b3")

        runner = self._runner()
        mock_run_one = MagicMock(return_value={"status": "success"})
        with patch.object(runner, "run_one", mock_run_one):
            result = runner.run_batch(strategy_ids=[u1, u3])

        self.assertEqual(result["total"], 2)
        self.assertEqual(result["succeeded"], 2)
        received = [c.args[0] for c in mock_run_one.call_args_list]
        # 恰好收到勾选的 2 个，且保持入参顺序
        self.assertEqual([s["id"] for s in received], ["b1", "b3"])
        self.assertEqual([s["registry_id"] for s in received], [u1, u3])
        for s in received:
            # batch_strategy → jq 引擎，仍是语料行 dict（走包装体路径）
            self.assertEqual(s["engine"], "jq")
            self.assertIn("source_path", s)

    def test_select_by_strategy_ids_missing_uuid(self):
        self._add_batch_strategy("b1")
        runner = self._runner()
        with self.assertRaises(ValueError) as ctx:
            runner.run_batch(strategy_ids=["deadbeef"])
        self.assertIn("策略不存在", str(ctx.exception))

    def test_select_by_strategy_ids_not_runnable(self):
        self._add_batch_strategy("b2", classification="unsupported")
        u_bad = self._registry_uuid("b2")
        runner = self._runner()
        with self.assertRaises(ValueError) as ctx:
            runner.run_batch(strategy_ids=[u_bad])
        self.assertIn("不可运行", str(ctx.exception))

    def test_select_by_strategy_ids_batch_row_missing(self):
        # 登记行存在但语料行被删 → ValueError（同步策略缺失: <ref_id>）
        self._add_batch_strategy("b1")
        u1 = self._registry_uuid("b1")
        from app.batch.db import batch_transaction
        with batch_transaction() as db:
            db.execute("DELETE FROM batch_strategies WHERE id = ?", ("b1",))
        runner = self._runner()
        with self.assertRaises(ValueError) as ctx:
            runner.run_batch(strategy_ids=[u1])
        self.assertIn("扫描策略缺失", str(ctx.exception))


class WorkspaceRqalphaTestCase(_BatchEnvMixin, unittest.TestCase):
    """工作台 rqalpha 策略经登记表进入批量子集。"""

    def test_workspace_rqalpha_strategy_via_registry(self):
        self._add_workspace_strategy("ws_mom", RQALPHA_CODE)
        uuid_ws = self._registry_uuid("ws_mom", ref_type="workspace_file")

        runner = self._runner()
        mock_run_one = MagicMock(return_value={"status": "success"})
        with patch.object(runner, "run_one", mock_run_one):
            result = runner.run_batch(strategy_ids=[uuid_ws])

        self.assertEqual(result["total"], 1)
        self.assertEqual(mock_run_one.call_count, 1)
        s = mock_run_one.call_args.args[0]
        self.assertEqual(s["engine"], "rqalpha")
        self.assertEqual(s["source_text"], RQALPHA_CODE)
        self.assertEqual(s["id"], "ws_mom")
        self.assertEqual(s["name"], "ws_mom")
        self.assertEqual(s["features"], {})
        self.assertEqual(s["registry_id"], uuid_ws)
        # 工作台策略没有语料行字段（不走 effective_source_path）
        self.assertNotIn("source_path", s)


class RunOneEngineBranchTestCase(_BatchEnvMixin, unittest.TestCase):
    """run_one 双引擎分支：rqalpha 源码直写 vs jq 包装体。"""

    def test_run_one_rqalpha_writes_source_with_recorder(self):
        runner = self._runner()
        captured = {}

        def _fake(command, cwd=None, **kwargs):
            job_dir = Path(cwd)
            captured["strategy_py"] = (job_dir / "strategy.py") \
                .read_text(encoding="utf-8")
            captured["original_copied"] = \
                (job_dir / "original_strategy.txt").exists()
            captured["config_yml"] = (job_dir / "config.yml") \
                .read_text(encoding="utf-8")
            return _fake_subprocess_success(command, cwd=cwd)

        strategy = {"id": "ws_mom", "name": "ws_mom", "engine": "rqalpha",
                    "source_text": RQALPHA_CODE, "features": {},
                    "registry_id": _uuid.uuid4().hex}
        with patch("subprocess.run", side_effect=_fake):
            outcome = runner.run_one(strategy, batch_tag="t-rq")

        self.assertEqual(outcome["status"], "success")
        # strategy.py = 原始源码 + recorder 引导段（计划 C T3；原文完整
        # 保留、无 jq 包装体、无 original 副本；持仓落盘 env 门控）
        self.assertTrue(captured["strategy_py"].startswith(RQALPHA_CODE))
        self.assertIn("__bq_recorder_rows__", captured["strategy_py"])
        self.assertNotIn("load_jq_strategy", captured["strategy_py"])
        self.assertFalse(captured["original_copied"])
        # config.yml / job 登记 / 指标提取全部复用
        self.assertIn("sys_analyser", captured["config_yml"])
        index_path = self.base_dir / "runs_index" / f"{outcome['job_id']}.json"
        self.assertTrue(index_path.exists())
        from app.batch.db import batch_transaction
        with batch_transaction() as db:
            row = db.fetchone(
                "SELECT * FROM batch_runs WHERE id = ?",
                (outcome["run_id"],))
        self.assertIsNotNone(row)
        self.assertEqual(row["status"], "success")
        self.assertAlmostEqual(row["total_return"], 0.0523)

    def test_run_one_jq_still_wraps(self):
        # engine=jq → 现有包装体路径零改动（strategy.py 含 load_jq_strategy）
        self._add_batch_strategy("jq1")
        from app.batch.db import batch_transaction
        with batch_transaction() as db:
            row = dict(db.fetchone(
                "SELECT * FROM batch_strategies WHERE id = ?", ("jq1",)))
        row["engine"] = "jq"
        runner = self._runner()
        captured = {}

        def _fake(command, cwd=None, **kwargs):
            job_dir = Path(cwd)
            captured["strategy_py"] = (job_dir / "strategy.py") \
                .read_text(encoding="utf-8")
            captured["original_copied"] = \
                (job_dir / "original_strategy.txt").exists()
            return _fake_subprocess_success(command, cwd=cwd)

        with patch("subprocess.run", side_effect=_fake):
            outcome = runner.run_one(row, batch_tag="t-jq")
        self.assertEqual(outcome["status"], "success")
        self.assertIn("load_jq_strategy", captured["strategy_py"])
        self.assertIn("original_strategy.txt", captured["strategy_py"])
        # T3 引导段只随 engine=rqalpha 直通注入，jq 包装路径零改动
        self.assertNotIn("__bq_recorder_rows__", captured["strategy_py"])
        self.assertTrue(captured["original_copied"])

    def test_run_one_legacy_row_without_engine_still_jq(self):
        # 旧调用方（rerun 等）传入无 engine 键的语料行 → 仍走 jq 包装路径
        self._add_batch_strategy("jq2")
        from app.batch.db import batch_transaction
        with batch_transaction() as db:
            row = dict(db.fetchone(
                "SELECT * FROM batch_strategies WHERE id = ?", ("jq2",)))
        self.assertNotIn("engine", row)
        runner = self._runner()
        captured = {}

        def _fake(command, cwd=None, **kwargs):
            job_dir = Path(cwd)
            captured["strategy_py"] = (job_dir / "strategy.py") \
                .read_text(encoding="utf-8")
            return _fake_subprocess_success(command, cwd=cwd)

        with patch("subprocess.run", side_effect=_fake):
            outcome = runner.run_one(row, batch_tag="t-jq2")
        self.assertEqual(outcome["status"], "success")
        self.assertIn("load_jq_strategy", captured["strategy_py"])


class BatchStartApiTestCase(_BatchEnvMixin, unittest.TestCase):
    """/api/batch/start 的 strategy_ids 解析、400/409 与透传。"""

    def setUp(self):
        super().setUp()
        from app.api.batch_api import bp_batch
        self.app.register_blueprint(bp_batch)
        self.client = self.app.test_client()

    def _headers(self):
        token = jwt.encode(
            {"user_id": 1, "is_admin": True,
             "exp": datetime.now(timezone.utc) + timedelta(hours=1)},
            self.app.config["SECRET_KEY"], algorithm="HS256")
        return {"Authorization": token}

    def test_api_start_with_strategy_ids_passthrough(self):
        with patch("app.batch.service.BatchService.start_batch",
                   return_value={"ok": True,
                                 "message": "批量回测已在后台启动"}) as m:
            resp = self.client.post("/api/batch/start",
                                    json={"strategy_ids": ["u1", "u2"]},
                                    headers=self._headers())
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.get_json()["ok"])
        # service 收到透传的 strategy_ids
        self.assertEqual(m.call_args.kwargs["strategy_ids"], ["u1", "u2"])
        self.assertFalse(m.call_args.kwargs["only_failed"])

    def test_api_start_strategy_ids_validation_400(self):
        bad_payloads = [
            {"strategy_ids": "abc"},          # 非数组
            {"strategy_ids": ["a", ""]},      # 空串元素
            {"strategy_ids": ["a", 123]},     # 非字符串元素
            {"strategy_ids": ["u1"], "only_failed": True},   # 二选一冲突
            {"strategy_ids": []},             # 空子集无意义（防误触全量）
        ]
        with patch("app.batch.service.BatchService.start_batch") as m:
            for payload in bad_payloads:
                resp = self.client.post("/api/batch/start", json=payload,
                                        headers=self._headers())
                self.assertEqual(resp.status_code, 400, payload)
                self.assertFalse(resp.get_json()["ok"])
        # 400 全部在 API 层拦截，不得触达 service
        m.assert_not_called()

    def test_api_start_strategy_ids_dedup_preserves_order(self):
        # M-5：strip + 保序去重（dict.fromkeys 首现顺序），重复勾选只执行一次
        with patch("app.batch.service.BatchService.start_batch",
                   return_value={"ok": True,
                                 "message": "批量回测已在后台启动"}) as m:
            resp = self.client.post("/api/batch/start",
                                    json={"strategy_ids": ["u1 ", "u2", "u1"]},
                                    headers=self._headers())
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(m.call_args.kwargs["strategy_ids"], ["u1", "u2"])

    def test_api_start_invalid_uuid_sync_409(self):
        # 非法 uuid → 同步 409（BatchServiceError 路径，不等后台 worker）
        resp = self.client.post("/api/batch/start",
                                json={"strategy_ids": ["deadbeef"]},
                                headers=self._headers())
        self.assertEqual(resp.status_code, 409)
        self.assertIn("策略不存在", resp.get_json()["error"])

        # 不可运行策略 → 同步 409
        self._add_batch_strategy("b2", classification="unsupported")
        u_bad = self._registry_uuid("b2")
        resp = self.client.post("/api/batch/start",
                                json={"strategy_ids": [u_bad]},
                                headers=self._headers())
        self.assertEqual(resp.status_code, 409)
        self.assertIn("不可运行", resp.get_json()["error"])

    def test_api_start_valid_uuid_then_spawn_worker(self):
        # 合法 uuid → 同步校验通过，照常拉起后台线程
        self._add_batch_strategy("b1")
        u1 = self._registry_uuid("b1")
        with patch("threading.Thread") as mock_thread:
            resp = self.client.post("/api/batch/start",
                                    json={"strategy_ids": [u1]},
                                    headers=self._headers())
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.get_json()["ok"])
        mock_thread.assert_called_once()


class FullAndOnlyFailedUnchangedTestCase(_BatchEnvMixin, unittest.TestCase):
    """不传 strategy_ids 时全量/only_failed 行为与现状一致（零改动）。"""

    def test_full_and_only_failed_unchanged(self):
        for sid in ("b1", "b2", "b3"):
            self._add_batch_strategy(sid)
        runner = self._runner()

        # 全量模式：3 个全选（无 success 记录），仍是语料行 dict
        selected = runner._select_strategies(only_failed=False, limit=None)
        self.assertEqual([s["id"] for s in selected], ["b1", "b2", "b3"])
        for s in selected:
            self.assertIn("source_path", s)
            self.assertNotIn("registry_id", s)
            self.assertNotIn("engine", s)

        # b2 标记 success → 全量模式排除（现状语义：挑未成功的续跑）
        self._mark_run("b2", status="success", started_at="2026-12-15T01:00:00")
        selected = runner._select_strategies(only_failed=False, limit=None)
        self.assertEqual([s["id"] for s in selected], ["b1", "b3"])

        # b1/b3 最新 run 为 failed → only_failed 模式选中
        self._mark_run("b1", status="failed", started_at="2026-12-15T02:00:00")
        self._mark_run("b3", status="failed", started_at="2026-12-15T02:00:00")
        selected = runner._select_strategies(only_failed=True, limit=None)
        self.assertEqual([s["id"] for s in selected], ["b1", "b3"])

        # run_batch 不传 strategy_ids → 与现状一致（mock run_one 收到非 success 集）
        mock_run_one = MagicMock(return_value={"status": "success"})
        with patch.object(runner, "run_one", mock_run_one):
            result = runner.run_batch()
        self.assertEqual(result["total"], 2)
        self.assertEqual([c.args[0]["id"] for c in mock_run_one.call_args_list],
                         ["b1", "b3"])


class ServiceJoinVisibilityTestCase(_BatchEnvMixin, unittest.TestCase):
    """运行查询不再对工作台策略 run 隐形（LEFT JOIN 双源 + COALESCE 名称）。

    主流程冒烟：created（工作台）策略经 strategy_ids 跑完 → batch_runs
    落行 → list_runs/get_run/summary 均可见；语料策略行为回归不变。
    """

    def _run_one_real(self, runner, strategy):
        """真 run_one + mock 子进程：batch_runs 真实落行。"""
        with patch("subprocess.run", side_effect=_fake_subprocess_success):
            return runner.run_one(strategy, batch_tag="t-vis")

    def _batch_row(self, sid):
        from app.batch.db import batch_transaction
        with batch_transaction() as db:
            return dict(db.fetchone(
                "SELECT * FROM batch_strategies WHERE id = ?", (sid,)))

    def test_workspace_run_visible_in_list_and_get(self):
        self._add_workspace_strategy("ws_mom", RQALPHA_CODE)
        uuid_ws = self._registry_uuid("ws_mom", ref_type="workspace_file")
        runner = self._runner()

        # 主流程：按统一 id 提交 → 真跑（mock 子进程）→ batch_runs 落行
        with patch("subprocess.run", side_effect=_fake_subprocess_success):
            result = runner.run_batch(strategy_ids=[uuid_ws])
        self.assertEqual(result["total"], 1)
        self.assertEqual(result["succeeded"], 1)

        from app.batch.service import BatchService
        service = BatchService()
        rows, total = service.list_runs()
        # count 与 items 一致（JOIN 结构同源）
        self.assertEqual(total, 1)
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["strategy_id"], "ws_mom")
        # 名称回退链：s.name NULL → ws.name（登记名）
        self.assertEqual(row["name"], "ws_mom")
        # 语料字段保持 s.* 原样（工作台行为 NULL）
        self.assertIsNone(row["folder"])
        self.assertIsNone(row["classification"])
        self.assertIsNone(row["source_path"])

        run = service.get_run(row["id"])
        self.assertIsNotNone(run)
        self.assertEqual(run["name"], "ws_mom")
        self.assertIsNone(run["folder"])

    def test_corpus_run_fields_unchanged(self):
        # 语料策略回归：join 字段仍带出 folder/classification/source_path
        self._add_batch_strategy("b1")
        runner = self._runner()
        outcome = self._run_one_real(runner, self._batch_row("b1"))
        self.assertEqual(outcome["status"], "success")

        from app.batch.service import BatchService
        rows, total = BatchService().list_runs()
        self.assertEqual(total, 1)
        r = rows[0]
        self.assertEqual(r["name"], "b1")
        self.assertEqual(r["folder"], "corpus")
        self.assertEqual(r["classification"], "runnable")
        self.assertTrue(r["source_path"])

    def test_q_search_and_folder_filter(self):
        self._add_workspace_strategy("ws_alpha", RQALPHA_CODE)
        self._add_batch_strategy("b1")
        uuid_ws = self._registry_uuid("ws_alpha", ref_type="workspace_file")
        runner = self._runner()
        with patch("subprocess.run", side_effect=_fake_subprocess_success):
            runner.run_batch(strategy_ids=[uuid_ws])
            self._run_one_real(runner, self._batch_row("b1"))

        from app.batch.service import BatchService
        service = BatchService()
        # q 搜索命中工作台策略名（COALESCE 回退链）
        rows, total = service.list_runs(q="ws_alpha")
        self.assertEqual(total, 1)
        self.assertEqual([r["strategy_id"] for r in rows], ["ws_alpha"])
        # q 搜索同样命中语料名
        rows, total = service.list_runs(q="b1")
        self.assertEqual(total, 1)
        self.assertEqual([r["strategy_id"] for r in rows], ["b1"])
        # folder 过滤只命中语料行，不误含工作台行（s.folder NULL 被排除）
        rows, total = service.list_runs(folder="corpus")
        self.assertEqual(total, 1)
        self.assertEqual([r["strategy_id"] for r in rows], ["b1"])

    def test_summary_latest_not_invisible_for_workspace(self):
        self._add_workspace_strategy("ws_mom", RQALPHA_CODE)
        uuid_ws = self._registry_uuid("ws_mom", ref_type="workspace_file")
        runner = self._runner()
        with patch("subprocess.run", side_effect=_fake_subprocess_success):
            runner.run_batch(strategy_ids=[uuid_ws])

        from app.batch.service import BatchService
        summary = BatchService().summary()
        # 最新 run 汇总统计口径包含工作台 run（不再隐形）
        self.assertEqual(summary["latest_status_counts"]["success"], 1)
        self.assertEqual(summary["return_stats"]["count"], 1)
        # top10 名称回退链可用
        self.assertEqual([t["name"] for t in summary["top10"]], ["ws_mom"])

    def test_get_run_carries_registry_uuid(self):
        # T6 补登记键：get_run（报告详情侧）携带登记表 uuid——语料登记
        # 优先、工作台 stem 兜底、孤儿 run → None（同 SQL 双 LEFT JOIN，
        # COALESCE 与 _RUN_NAME_SQL 同序）
        self._add_batch_strategy("b1")
        uid_bs = self._registry_uuid("b1")
        self._add_workspace_strategy("ws_mom", RQALPHA_CODE)
        uid_ws = self._registry_uuid("ws_mom", ref_type="workspace_file")
        from app.batch.db import batch_transaction
        from app.batch.service import BatchService
        service = BatchService()
        for sid, expect in (("b1", uid_bs), ("ws_mom", uid_ws),
                            ("ghost", None)):
            run_id = _uuid.uuid4().hex
            with batch_transaction() as db:
                db.replace_into(
                    "batch_runs",
                    ["id", "strategy_id", "status", "started_at"],
                    (run_id, sid, "success", "2026-12-19T10:00:00"))
            run = service.get_run(run_id)
            self.assertEqual(run["strategy_uuid"], expect, f"strategy_id={sid}")


class RunReportStrategyUuidApiTestCase(_BatchEnvMixin, unittest.TestCase):
    """T6 补登记键端点钉：GET /api/batch/runs/<id>/report 响应 run
    .strategy_uuid = 登记表 uuid（查不到 → null）。"""

    def setUp(self):
        super().setUp()
        from app.api.batch_api import bp_batch
        self.app.register_blueprint(bp_batch)
        self.client = self.app.test_client()

    def _headers(self):
        token = jwt.encode(
            {"user_id": 1, "is_admin": True,
             "exp": datetime.now(timezone.utc) + timedelta(hours=1)},
            self.app.config["SECRET_KEY"], algorithm="HS256")
        return {"Authorization": token}

    def _seed_run(self, strategy_id):
        from app.batch.db import batch_transaction
        run_id = _uuid.uuid4().hex
        with batch_transaction() as db:
            db.replace_into(
                "batch_runs",
                ["id", "strategy_id", "status", "started_at"],
                (run_id, strategy_id, "success", "2026-12-19T10:00:00"))
        return run_id

    def test_run_report_carries_strategy_uuid(self):
        self._add_batch_strategy("b1")
        uid = self._registry_uuid("b1")
        run_id = self._seed_run("b1")
        resp = self.client.get(f"/api/batch/runs/{run_id}/report",
                               headers=self._headers())
        self.assertEqual(resp.status_code, 200)
        body = resp.get_json()
        self.assertTrue(body["ok"])
        # 只增键契约：run.strategy_uuid 新增，既有键（ok/run/summary/...）不动
        self.assertEqual(body["run"]["strategy_uuid"], uid)
        for key in ("run", "summary", "equity", "trades", "trade_columns"):
            self.assertIn(key, body)

    def test_orphan_run_report_strategy_uuid_null(self):
        run_id = self._seed_run("ghost")
        resp = self.client.get(f"/api/batch/runs/{run_id}/report",
                               headers=self._headers())
        self.assertEqual(resp.status_code, 200)
        body = resp.get_json()
        self.assertTrue(body["ok"])
        self.assertIsNone(body["run"]["strategy_uuid"])


class JqWorkspaceEdgeCaseTestCase(_BatchEnvMixin, unittest.TestCase):
    """workspace_file + engine=jq 边缘：包装体镜像直通 / 裸 jq 校验期拒绝。

    T4 物化出的 jq_<hex>.py 镜像会被 sync_registry 登记成
    workspace_file + engine=jq（含 load_jq_strategy 标记）——T6 页面勾选
    镜像行即踩此路径；裸聚宽工作台代码则无法被批量直接执行。
    """

    def _make_mirror(self, stem=None):
        """构造 T4 式 jq 包装体镜像：strategies/jq_<hex>.py，包装体以绝对
        路径引用 tmp 语料 job 目录里的 original_strategy.txt。"""
        from app.batch.wrapper_gen import generate_wrapper
        stem = stem or f"jq_{_uuid.uuid4().hex[:8]}"
        orig_job = self.base_dir / "runs" / "2026-12-15" / "mirrorjob"
        orig_job.mkdir(parents=True, exist_ok=True)
        (orig_job / "original_strategy.txt").write_text(JQ_CODE,
                                                        encoding="utf-8")
        wrapper_text = generate_wrapper(orig_job, "original_strategy.txt",
                                        source_name="b1.txt")
        self._add_workspace_strategy(stem, wrapper_text)
        return stem, wrapper_text

    def test_jq_wrapper_mirror_subset_run_passthrough(self):
        stem, wrapper_text = self._make_mirror()
        uuid_mirror = self._registry_uuid(stem, ref_type="workspace_file")

        # 镜像登记形态确认：workspace_file + engine=jq（detect_engine 标记命中）
        from app.batch.db import batch_transaction
        with batch_transaction() as db:
            reg = db.fetchone("SELECT engine, ref_type FROM strategies"
                              " WHERE id = ?", (uuid_mirror,))
        self.assertEqual(reg["engine"], "jq")
        self.assertEqual(reg["ref_type"], "workspace_file")

        runner = self._runner()
        captured = {}

        def _fake(command, cwd=None, **kwargs):
            job_dir = Path(cwd)
            captured["strategy_py"] = (job_dir / "strategy.py") \
                .read_text(encoding="utf-8")
            captured["original_copied"] = \
                (job_dir / "original_strategy.txt").exists()
            return _fake_subprocess_success(command, cwd=cwd)

        with patch("subprocess.run", side_effect=_fake):
            result = runner.run_batch(strategy_ids=[uuid_mirror])

        self.assertEqual(result["total"], 1)
        self.assertEqual(result["succeeded"], 1)
        # 直通：job strategy.py == 镜像包装文本原样（绝对路径引用原文 txt，
        # 不重新包装、不复制 original 副本）
        self.assertEqual(captured["strategy_py"], wrapper_text)
        self.assertIn("load_jq_strategy", captured["strategy_py"])
        # T3 引导段只认 engine=rqalpha：jq 镜像（engine=jq 也直通）不得被
        # 二次包装（T2 模板自带 atexit，双写会竞写同一 positions.json）
        self.assertNotIn("__bq_recorder_rows__", captured["strategy_py"])
        self.assertFalse(captured["original_copied"])
        # run 成功记录落 batch_runs
        with batch_transaction() as db:
            rows = db.fetchall("SELECT * FROM batch_runs")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["status"], "success")
        self.assertAlmostEqual(rows[0]["total_return"], 0.0523)

    def test_bare_jq_workspace_strategy_rejected(self):
        # 裸聚宽工作台代码（无包装标记）：校验期拒绝，不落进 worker
        self._add_workspace_strategy("bare_jq", JQ_CODE)
        uuid_bare = self._registry_uuid("bare_jq", ref_type="workspace_file")

        from app.batch.service import BatchService, BatchServiceError
        with self.assertRaises(BatchServiceError) as ctx:
            BatchService().start_batch(strategy_ids=[uuid_bare])
        self.assertIn("导入包装", str(ctx.exception))

        # runner 选择入口同语义拒绝（ValueError，整批不启动）
        runner = self._runner()
        with self.assertRaises(ValueError) as ctx:
            runner.run_batch(strategy_ids=[uuid_bare])
        self.assertIn("导入包装", str(ctx.exception))
        # 拒绝后不留运行记录/running 状态
        from app.batch.db import batch_transaction
        with batch_transaction() as db:
            self.assertEqual(db.fetchone(
                "SELECT COUNT(*) AS n FROM batch_runs")["n"], 0)
        state = runner._read_state()
        self.assertNotEqual(state.get("status"), "running")


class BatchStateResilienceTestCase(_BatchEnvMixin, unittest.TestCase):
    """意外异常不留 running 僵尸：状态收尾 + 锁可再获取。"""

    def test_unexpected_exception_finalizes_state(self):
        self._add_batch_strategy("b1")
        runner = self._runner()

        def _boom(*args, **kwargs):
            raise RuntimeError("unexpected crash")

        # run_one 外泄意外异常 → 整批中断，但状态收尾为 failed 且异常上抛
        with patch.object(runner, "run_one", side_effect=_boom):
            with self.assertRaises(RuntimeError):
                runner.run_batch(batch_tag="t-boom")

        state = runner._read_state()
        self.assertEqual(state.get("status"), "failed")
        self.assertIn("unexpected crash", state.get("stop_reason") or "")
        # M-8：failed 收尾分支同步清 current_strategy_id（对齐 idle 路径）
        self.assertIsNone(state.get("current_strategy_id"))

        # 锁已释放：后续批量照常启动（mock 成功跑完 → 终态 idle）
        mock_ok = MagicMock(return_value={"status": "success"})
        with patch.object(runner, "run_one", mock_ok):
            result = runner.run_batch(batch_tag="t-after")
        self.assertEqual(result["total"], 1)
        self.assertEqual(runner._read_state().get("status"), "idle")


class RunOneSourceMissingResilienceTestCase(_BatchEnvMixin, unittest.TestCase):
    """M-1：run_one「三不沾」（无 corpus 路径、无包装体源码）不再在落库前
    抛出中断整批——直调落 failed run 行；混入批量后后续策略继续跑完
    （与 direct_source 分支 source_text 同源检查语义对称）。
    """

    def _ghost(self):
        return {"id": "ghost", "name": "ghost", "engine": "jq",
                "features": {}}

    def test_run_one_source_missing_records_failed_row(self):
        runner = self._runner()
        outcome = runner.run_one(self._ghost(), batch_tag="t-ghost")
        self.assertEqual(outcome["status"], "failed")
        self.assertIn("缺少可执行源码", outcome.get("error") or "")
        from app.batch.db import batch_transaction
        with batch_transaction() as db:
            row = db.fetchone(
                "SELECT * FROM batch_runs WHERE id = ?",
                (outcome["run_id"],))
        self.assertIsNotNone(row)
        self.assertEqual(row["status"], "failed")
        self.assertIn("缺少可执行源码", row["error_message"] or "")

    def test_batch_continues_after_source_missing(self):
        self._add_batch_strategy("b1")
        from app.batch.db import batch_transaction
        with batch_transaction() as db:
            good = dict(db.fetchone(
                "SELECT * FROM batch_strategies WHERE id = ?", ("b1",)))
        good["engine"] = "jq"
        runner = self._runner()
        # 选择期校验拦不住直接构造的三不沾形态 → 注入批量验证批内容错
        with patch.object(runner, "_select_strategies",
                          return_value=[self._ghost(), good]):
            with patch("subprocess.run", side_effect=_fake_subprocess_success):
                result = runner.run_batch(batch_tag="t-ghost-batch")
        self.assertEqual(result["total"], 2)
        self.assertEqual(result["failed"], 1)
        self.assertEqual(result["succeeded"], 1)
        self.assertEqual(runner._read_state().get("status"), "idle")
        with batch_transaction() as db:
            rows = {r["strategy_id"]: dict(r)
                    for r in db.fetchall("SELECT * FROM batch_runs")}
        self.assertEqual(set(rows), {"ghost", "b1"})
        self.assertEqual(rows["ghost"]["status"], "failed")
        self.assertIn("缺少可执行源码", rows["ghost"]["error_message"] or "")
        self.assertEqual(rows["b1"]["status"], "success")


class StopFinalizationTestCase(_BatchEnvMixin, unittest.TestCase):
    """M-3：用户停止后终态为 stopped（串行/并行语义对齐），不再落 idle。

    附带 M-8 钉：stopped 终态分支同步清 current_strategy_id。
    """

    def _stop_after_call(self, call_index):
        """假 run_one：第 call_index+1 次调用时置停止事件，全部返回 success。"""
        from app.batch.runner import request_stop
        calls = []

        def _fake(strategy, batch_tag=None, **kwargs):
            # **kwargs：_run_batch_inner 现透传 start_date/end_date/cash
            # 覆盖参数（None = 沿用构造快照），停止测试不关心其值
            calls.append(strategy["id"])
            if len(calls) - 1 == call_index:
                request_stop()
            return {"status": "success"}
        return _fake

    def test_serial_stop_mid_batch_finalizes_stopped(self):
        for sid in ("b1", "b2", "b3"):
            self._add_batch_strategy(sid)
        runner = self._runner()
        from app.batch.runner import _STOP_EVENT
        try:
            # 第 1 个成功后置停 → 串行路径循环头检出，终态 stopped
            with patch.object(runner, "run_one", self._stop_after_call(0)):
                result = runner.run_batch(max_workers=1,
                                          batch_tag="t-stop-serial")
        finally:
            _STOP_EVENT.clear()
        self.assertEqual(result["total"], 3)
        self.assertEqual(result["succeeded"], 1)
        state = runner._read_state()
        self.assertEqual(state.get("status"), "stopped")
        self.assertEqual(state.get("stop_reason"), "用户手动停止")
        self.assertIsNone(state.get("current_name"))
        self.assertIsNone(state.get("current_strategy_id"))

    def test_serial_stop_on_last_task_finalizes_stopped(self):
        # 停止事件在最后一个任务执行中置位 → 循环自然结束，收尾按停止
        # 事件补 stopped（不再落 idle）
        for sid in ("b1", "b2"):
            self._add_batch_strategy(sid)
        runner = self._runner()
        from app.batch.runner import _STOP_EVENT
        try:
            with patch.object(runner, "run_one", self._stop_after_call(1)):
                result = runner.run_batch(max_workers=1,
                                          batch_tag="t-stop-serial-last")
        finally:
            _STOP_EVENT.clear()
        self.assertEqual(result["succeeded"], 2)
        state = runner._read_state()
        self.assertEqual(state.get("status"), "stopped")
        self.assertEqual(state.get("stop_reason"), "用户手动停止")
        self.assertIsNone(state.get("current_strategy_id"))

    def test_parallel_stop_finalizes_stopped(self):
        for sid in ("b1", "b2", "b3"):
            self._add_batch_strategy(sid)
        runner = self._runner()
        from app.batch.runner import _STOP_EVENT
        try:
            # 第 3 次 run_one 调用（必为最后一个任务的调用，置停前提交段
            # 检不到停止）→ 3 任务全部执行，收尾时 status 仍 running
            # 且停止事件已置位 → 应补 stopped。
            # 注：_run_one_task 跑在 ThreadPoolExecutor 子线程（无 Flask app
            # context），期间 db.py 会打出 "strategy registry sync failed"
            # traceback——并行路径既有噪音（db.py 内吞掉、不阻塞批量），
            # 与本用例断言无关
            with patch.object(runner, "run_one", self._stop_after_call(2)):
                result = runner.run_batch(max_workers=2,
                                          batch_tag="t-stop-par")
        finally:
            _STOP_EVENT.clear()
        self.assertEqual(result["succeeded"], 3)
        state = runner._read_state()
        self.assertEqual(state.get("status"), "stopped")
        self.assertEqual(state.get("stop_reason"), "用户手动停止")
        self.assertIsNone(state.get("current_strategy_id"))


class SummaryTieBreakTestCase(_BatchEnvMixin, unittest.TestCase):
    """M-2：同策略同秒并列行——summary 只取最新一行（id DESC tie-break），
    list_runs 排序补 id DESC；count/rows 共用 JOIN 结构不破坏。
    """

    SAME_SECOND = "2026-12-15T10:00:00"

    def _add_run(self, run_id, strategy_id, *, status, total_return=None):
        from app.batch.db import batch_transaction
        with batch_transaction() as db:
            db.replace_into(
                "batch_runs",
                ["id", "strategy_id", "status", "started_at", "total_return"],
                (run_id, strategy_id, status, self.SAME_SECOND, total_return))

    def test_summary_same_second_success_failed_counts_latest_only(self):
        self._add_batch_strategy("dup")
        # 同秒两行：先插 aaa...（success，收益 0.99），后插 fff...（failed）
        # → id DESC tie-break 取 fff 为唯一「最新」
        self._add_run("aaa0000001", "dup", status="success",
                      total_return=0.99)
        self._add_run("fff0000002", "dup", status="failed")

        from app.batch.service import BatchService
        summary = BatchService().summary()
        # MAX(started_at) JOIN 会双计（success=1 且 failed=1）；tie-break
        # 后只剩 failed=1，top10 不双入
        counts = summary["latest_status_counts"]
        self.assertEqual(counts["success"], 0)
        self.assertEqual(counts["failed"], 1)
        self.assertEqual(summary["return_stats"]["count"], 0)
        self.assertEqual(summary["top10"], [])

    def test_summary_same_second_two_successes_top10_single_entry(self):
        self._add_batch_strategy("dup")
        self._add_run("aaa0000001", "dup", status="success",
                      total_return=0.99)
        self._add_run("fff0000002", "dup", status="success",
                      total_return=0.05)

        from app.batch.service import BatchService
        summary = BatchService().summary()
        self.assertEqual(summary["latest_status_counts"]["success"], 1)
        self.assertEqual(summary["return_stats"]["count"], 1)
        self.assertAlmostEqual(summary["return_stats"]["avg"], 0.05)
        # top10 不双入：只有最新一行（0.05）参与排行
        self.assertEqual(len(summary["top10"]), 1)
        self.assertEqual(summary["top10"][0]["strategy_id"], "dup")
        self.assertAlmostEqual(summary["top10"][0]["total_return"], 0.05)

    def test_list_runs_same_second_ordered_by_id_desc(self):
        self._add_batch_strategy("dup")
        self._add_run("aaa0000001", "dup", status="success",
                      total_return=0.99)
        self._add_run("fff0000002", "dup", status="failed")

        from app.batch.service import BatchService
        rows, total = BatchService().list_runs()
        # count/rows 结构一致（共用 JOIN+clause 未破坏）
        self.assertEqual(total, 2)
        self.assertEqual([r["id"] for r in rows],
                         ["fff0000002", "aaa0000001"])


class EmptyStrategyIdsRejectedTestCase(_BatchEnvMixin, unittest.TestCase):
    """M-4：strategy_ids 空列表在 service/runner 两层显式拒绝，
    不静默回落全量执行。
    """

    def test_service_start_batch_empty_ids_raises(self):
        self._add_batch_strategy("b1")
        from app.batch.service import BatchService, BatchServiceError
        with patch("threading.Thread") as mock_thread:
            with self.assertRaises(BatchServiceError) as ctx:
                BatchService().start_batch(strategy_ids=[])
        self.assertIn("空列表", str(ctx.exception))
        # 未拉起任何 worker，也不落全量执行
        mock_thread.assert_not_called()
        from app.batch.db import batch_transaction
        with batch_transaction() as db:
            self.assertEqual(
                db.fetchone("SELECT COUNT(*) AS n FROM batch_runs")["n"], 0)
        runner = self._runner()
        self.assertNotEqual(runner._read_state().get("status"), "running")

    def test_runner_run_batch_empty_ids_raises(self):
        self._add_batch_strategy("b1")
        runner = self._runner()
        with self.assertRaises(ValueError) as ctx:
            runner.run_batch(strategy_ids=[])
        self.assertIn("空列表", str(ctx.exception))
        # 不落任何运行记录（未回落全量跑 b1）
        from app.batch.db import batch_transaction
        with batch_transaction() as db:
            self.assertEqual(
                db.fetchone("SELECT COUNT(*) AS n FROM batch_runs")["n"], 0)


class RerunWorkspaceStrategyTestCase(_BatchEnvMixin, unittest.TestCase):
    """I-1：工作台策略单策略重跑同步拒绝（409），不再先 ok:true 后在
    worker 内静默空转；两源皆无的策略 → 404；语料策略照常 200。
    """

    def setUp(self):
        super().setUp()
        from app.api.batch_api import bp_batch
        self.app.register_blueprint(bp_batch)
        self.client = self.app.test_client()

    def _headers(self):
        token = jwt.encode(
            {"user_id": 1, "is_admin": True,
             "exp": datetime.now(timezone.utc) + timedelta(hours=1)},
            self.app.config["SECRET_KEY"], algorithm="HS256")
        return {"Authorization": token}

    def test_workspace_strategy_rerun_returns_409(self):
        self._add_workspace_strategy("ws_mom", RQALPHA_CODE)
        self._registry_uuid("ws_mom", ref_type="workspace_file")
        with patch("threading.Thread") as mock_thread:
            resp = self.client.post("/api/batch/strategies/ws_mom/run",
                                    headers=self._headers())
        self.assertEqual(resp.status_code, 409)
        body = resp.get_json()
        # 回归钉：响应不得含 ok:true（不得先成功后静默空转）
        self.assertFalse(body["ok"])
        self.assertIn("工作台策略暂不支持单策略重跑", body["error"])
        mock_thread.assert_not_called()

    def test_run_based_rerun_of_workspace_run_returns_409(self):
        # run 维度重跑端点同语义：工作台策略的 run → 409
        self._add_workspace_strategy("ws_mom", RQALPHA_CODE)
        self._registry_uuid("ws_mom", ref_type="workspace_file")
        run_id = _uuid.uuid4().hex
        from app.batch.db import batch_transaction
        with batch_transaction() as db:
            db.replace_into(
                "batch_runs",
                ["id", "strategy_id", "status", "started_at"],
                (run_id, "ws_mom", "success", "2026-12-15T10:00:00"))
        with patch("threading.Thread") as mock_thread:
            resp = self.client.post(f"/api/batch/runs/{run_id}/rerun",
                                    headers=self._headers())
        self.assertEqual(resp.status_code, 409)
        self.assertFalse(resp.get_json()["ok"])
        mock_thread.assert_not_called()

    def test_unknown_strategy_rerun_returns_404(self):
        with patch("threading.Thread") as mock_thread:
            resp = self.client.post("/api/batch/strategies/no-such-id/run",
                                    headers=self._headers())
        self.assertEqual(resp.status_code, 404)
        body = resp.get_json()
        self.assertFalse(body["ok"])
        self.assertIn("策略不存在", body["error"])
        mock_thread.assert_not_called()

    def test_corpus_strategy_rerun_still_returns_ok(self):
        # 语料策略回归钉：照常同步触发（worker 拉起，mock 不真跑）
        self._add_batch_strategy("b1")
        with patch("threading.Thread") as mock_thread:
            resp = self.client.post("/api/batch/strategies/b1/run",
                                    headers=self._headers())
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.get_json()["ok"])
        mock_thread.assert_called_once()


if __name__ == "__main__":
    unittest.main()
