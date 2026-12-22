# -*- coding: utf-8 -*-
"""统一策略子系统 · 统一写端点契约测试（T2 红灯批，规格先行）。

规格唯一权威：docs/archive/plans/2026-12-19-unified-strategy-subsystem.md
（§0 EngineAdapter 注册表 + §1 统一端点契约表）。

本文件为 T1（strategies_engines.py + /code /run 端点 + GET 详情 adapter 块）
按契约先写失败测试。当前 HEAD 上：
- POST /api/strategies/<uuid>/code、/run 未实现 → Flask 404（非 JSON）
- GET /api/strategies/<uuid> 无 adapter 块 → KeyError
全红是预期态（TDD 红灯）；T1 落地后本文件须全绿。

fixture 对齐 test_strategies_api.py：Flask() + bp_strategies + JWT auth +
BACKTEST_BASE_DIR / BACKTEST_BATCH_DB_PATH 环境变量隔离（batch.sqlite3 与
工作台目录全部落 tmp，绝不写仓库 .local_storage）。

旧端点回归锚（任务 #6，既有用例已覆盖、不重复造）：
- GET/POST /api/strategy-files/<stem>：
  tests/test_backtest_strategies_api.py::
  BacktestStrategiesApiTestCase::test_get_and_upsert_strategy_return_contract_shape
  （save+get 契约形态；delete/list 同文件覆盖）
- POST /api/runs 与 jobs 链：tests/test_backtest_jobs_api.py
  （test_run_* 系列）。规格红线「旧端点全部保留不动」由这两个文件的
  既有绿基线承载，本文件不重复断言。

契约口径备注（规格歧义处采信的读法，见 T2 回报）：
- /code 响应 `{version?/ok, engine_recheck?}`：ok 恒有；engine_recheck 仅
  在「改判发生」时强制断言（规格 P1 行备注「须回写登记表并回显」），
  未改判时不强制缺席；回显值只断言含新引擎名，不钉内部结构。
- /run 回执四键齐按「顶层键存在」断言；job_id/report_path/progress_path
  的「非空字符串」只在 workspace 链强制（job 目录同步创建、值确定）；
  jq 链走批量（start_batch 异步起 worker），只强制键存在 + cancellable=False
  + 分发参数（strategy_ids=[uuid] 单策略子集）。
- capabilities 断言 to_spec §0 明载项：can_rename / can_cancel_run /
  history_view（§5.4 收编切换后改钉精确值：统一运行史中心
  /backtest/history?strategy_id=<登记表 uuid>；镜像行例外维持
  /batch/strategies/<ref_id>）；can_delete/compile 不在本批断言面。
"""
import json
import os
import sqlite3
import tempfile
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import jwt
from flask import Flask

from app.api.strategies_api import bp_strategies
from app.batch.service import BatchService

RQALPHA_CODE = "from rqalpha.api import *\n\n\ndef init(context):\n    pass\n"
RQALPHA_CODE_V2 = (
    "from rqalpha.api import *\n\n\n"
    "def init(context):\n    context.run_before_open = buy\n"
)
JQ_CODE = "from jqdata import *\n\n\ndef initialize(context):\n    pass\n"
JQ_CODE_V2 = (
    "from jqdata import *\n\n\n"
    "def initialize(context):\n    set_benchmark('000300.XSHG')\n"
)
# paper 物化包装体形态（generate_wrapper 产物）：含 JQ_MARKER=load_jq_strategy
MIRROR_WRAPPER_CODE = (
    "# -*- coding: utf-8 -*-\n"
    '"""paper 物化包装体（jq_<ref_id>，重物化会覆盖用户改动）。"""\n'
    "\n"
    "\n"
    "def load_jq_strategy():\n"
    "    return None\n"
)


class UnifiedStrategiesApiTestCase(unittest.TestCase):
    """基座：fixture 与 test_strategies_api.py 同构（环境隔离 + JWT + 直读）。"""

    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.base_dir = Path(self._tmpdir.name)
        self.db_path = self.base_dir / "batch.sqlite3"
        # batch 库路径走环境变量（get_batch_db_path），工作台目录走 app config
        self._old_env = {}
        for key, value in (("BACKTEST_BASE_DIR", str(self.base_dir)),
                           ("BACKTEST_BATCH_DB_PATH", str(self.db_path))):
            self._old_env[key] = os.environ.get(key)
            os.environ[key] = value

        app = Flask(__name__)
        app.config.update(
            DB_TYPE="sqlite",
            BACKTEST_BASE_DIR=str(self.base_dir),
            RQALPHA_BUNDLE_PATH="/tmp",
            SECRET_KEY="test-secret",
            BATCH_SOURCE_DIR=str(self.base_dir),
            TESTING=True,
            AUTH_ENABLED=True,
        )
        app.register_blueprint(bp_strategies)
        self.app = app
        self.client = app.test_client()
        # 先开一次事务初始化库表（含 sync_registry 空转）：后续所有直读
        # 断言（strategy_versions/batch_runs 空表等）不依赖请求先发生
        from app.batch.db import batch_transaction
        with self.app.app_context(), batch_transaction():
            pass

    def tearDown(self):
        for key, value in self._old_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self._tmpdir.cleanup()

    def _auth_headers(self, *, is_admin: bool = True) -> dict:
        token = jwt.encode(
            {"user_id": 1, "is_admin": is_admin,
             "exp": datetime.now(timezone.utc) + timedelta(hours=1)},
            self.app.config["SECRET_KEY"], algorithm="HS256")
        return {"Authorization": token}

    def _query(self, sql, params=()):
        """直读 batch.sqlite3——绕过 batch_transaction 的 sync_registry。"""
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        try:
            return [dict(r) for r in conn.execute(sql, params)]
        finally:
            conn.close()

    def _create_workspace(self, name: str, code: str) -> str:
        """经既有 create 端点造 workspace_file 登记行（文件落工作台）。"""
        resp = self.client.post("/api/strategies",
                                json={"name": name, "code": code},
                                headers=self._auth_headers())
        self.assertEqual(resp.status_code, 201)
        return resp.get_json()["strategy"]["id"]

    def _seed_batch_row(self, batch_id: str, name: str,
                        code: str) -> tuple[str, str, Path]:
        """造语料 batch_strategies 行 + 登记表行。

        返回 (batch_id, 登记表 uuid, 语料源文件路径)。
        """
        corpus = self.base_dir / "corpus"
        corpus.mkdir(exist_ok=True)
        src = corpus / f"{name}.py"
        src.write_text(code, encoding="utf-8")
        from app.batch.db import batch_transaction
        from app.batch.registry import upsert_from_batch_row
        with self.app.app_context(), batch_transaction() as db:
            db.replace_into(
                "batch_strategies",
                ["id", "source_path", "folder", "name", "ext", "file_size",
                 "classification", "reasons", "features", "scanned_at",
                 "updated_at"],
                (batch_id, str(src), "corpus", name, ".py",
                 src.stat().st_size, "runnable", "[]", "{}",
                 "2026-12-15T00:00:00", "2026-12-15T00:00:00"))
            upsert_from_batch_row(db, batch_id)
            sid = db.fetchone(
                "SELECT id FROM strategies WHERE ref_type = 'batch_strategy'"
                " AND ref_id = ?", (batch_id,))["id"]
        return batch_id, sid, src

    def _seed_mirror_row(self) -> tuple[str, str, Path]:
        """造 paper 物化镜像行：strategies/jq_<32hex>.py 包装体 → sync 登记。

        返回 (登记表 uuid, ref_id, 包装体文件路径)。
        """
        ref_id = f"jq_{uuid.uuid4().hex}"
        strategies_dir = self.base_dir / "strategies"
        strategies_dir.mkdir(parents=True, exist_ok=True)
        path = strategies_dir / f"{ref_id}.py"
        path.write_text(MIRROR_WRAPPER_CODE, encoding="utf-8")
        from app.batch.db import batch_transaction
        with self.app.app_context(), batch_transaction():
            pass  # sync_registry 收录包装体为 workspace_file 行
        rows = self._query(
            "SELECT id, ref_type FROM strategies WHERE ref_id = ?", (ref_id,))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["ref_type"], "workspace_file")
        return rows[0]["id"], ref_id, path

    def _engine_of(self, sid: str) -> str:
        rows = self._query("SELECT engine FROM strategies WHERE id = ?", (sid,))
        self.assertEqual(len(rows), 1)
        return rows[0]["engine"]


class UnifiedSaveCodeWorkspaceTestCase(UnifiedStrategiesApiTestCase):
    """契约 §1 P1：workspace_file 行 POST /code = adapter.save_code 直通。"""

    def test_save_code_updates_file_and_readback(self):
        sid = self._create_workspace("ws_save_probe", RQALPHA_CODE)
        resp = self.client.post(f"/api/strategies/{sid}/code",
                                json={"code": RQALPHA_CODE_V2},
                                headers=self._auth_headers())
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.get_json()["ok"])
        # 落盘：工作台文件即新码（save_strategy 语义）
        self.assertEqual(
            (self.base_dir / "strategies" / "ws_save_probe.py").read_text(
                encoding="utf-8"),
            RQALPHA_CODE_V2)
        # 回读：GET 详情返回新码（resolve=load_strategy 语义）
        resp = self.client.get(f"/api/strategies/{sid}",
                               headers=self._auth_headers())
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json()["strategy"]["code"], RQALPHA_CODE_V2)

    def test_save_code_engine_recheck_writes_registry(self):
        # 改判回写：rqalpha 码保存为含 jqdata import 的码 → 登记表 engine 变 jq
        sid = self._create_workspace("ws_recheck_probe", RQALPHA_CODE)
        self.assertEqual(self._engine_of(sid), "rqalpha")
        resp = self.client.post(f"/api/strategies/{sid}/code",
                                json={"code": JQ_CODE},
                                headers=self._auth_headers())
        self.assertEqual(resp.status_code, 200)
        payload = resp.get_json()
        self.assertTrue(payload["ok"])
        # 登记表 engine 已回写 jq（detect_engine 重算；注意 sync_registry 事后
        # 也会按文件改判——端点特有的「同步回写+回显」由下一断言承载）
        self.assertEqual(self._engine_of(sid), "jq")
        # 回显：改判发生时必须回 engine_recheck（规格 P1 行备注「须回写登记表
        # 并回显」）；值只断言含新引擎名，不钉内部结构
        self.assertIn("engine_recheck", payload)
        self.assertIn("jq", json.dumps(payload["engine_recheck"],
                                       ensure_ascii=False))


class UnifiedSaveCodeBatchTestCase(UnifiedStrategiesApiTestCase):
    """契约 §1 P1 + §0 JqCorpusAdapter：batch 行保存 = 版本链 + 激活。"""

    def test_save_code_receipt_http_contract(self):
        """③M-7：语料 /code 成功回执 HTTP 层契约——version/author 键值 +
        strategy_id/ref_id 键存在（此前只在库层断言，回执形状零钉）。"""
        batch_id, sid, _src = self._seed_batch_row("b-rec-1", "rec_probe",
                                                   JQ_CODE)
        resp = self.client.post(f"/api/strategies/{sid}/code",
                                json={"code": JQ_CODE_V2},
                                headers=self._auth_headers())
        self.assertEqual(resp.status_code, 200)
        payload = resp.get_json()
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["version"], 1)
        self.assertEqual(payload["author"], "user")
        self.assertEqual(payload["strategy_id"], sid)
        self.assertEqual(payload["ref_id"], batch_id)

    def test_save_code_creates_user_version_and_activates(self):
        batch_id, sid, src = self._seed_batch_row("b-ver-1", "ver_probe",
                                                  JQ_CODE)
        # 前提：无版本、active_version=0（生效=语料原文）
        self.assertEqual(
            self._query("SELECT active_version FROM batch_strategies"
                        " WHERE id = ?", (batch_id,))[0]["active_version"], 0)

        resp = self.client.post(f"/api/strategies/{sid}/code",
                                json={"code": JQ_CODE_V2},
                                headers=self._auth_headers())
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.get_json()["ok"])

        # 版本链：strategy_versions 新行且 author='user'（复用 AI 修复闭环
        # apply_strategy_fix，但作者口径必须是 user——默认 'agent' 即错）
        versions = self._query(
            "SELECT version, author FROM strategy_versions"
            " WHERE strategy_id = ?", (batch_id,))
        self.assertEqual(len(versions), 1)
        self.assertEqual(versions[0]["version"], 1)
        self.assertEqual(versions[0]["author"], "user")
        # active_version 前进到新版本
        self.assertEqual(
            self._query("SELECT active_version FROM batch_strategies"
                        " WHERE id = ?", (batch_id,))[0]["active_version"], 1)
        # resolve 回读 = 新码（active_version>0 → 版本文件生效）
        resp = self.client.get(f"/api/strategies/{sid}",
                               headers=self._auth_headers())
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json()["strategy"]["code"], JQ_CODE_V2)
        # 红线：语料源文件只读不动（版本库另存，原文零写入）
        self.assertEqual(src.read_text(encoding="utf-8"), JQ_CODE)


class UnifiedMirrorRowGuardTestCase(UnifiedStrategiesApiTestCase):
    """红线①：paper 物化镜像行（jq_<32hex>）禁编辑禁运行——403。

    用户改动会被 paper 重物化覆盖（strategy_source.materialize_batch_wrapper
    幂等比对后重写），统一端点必须在分发前拒绝。
    """

    def test_mirror_row_save_code_403(self):
        sid, ref_id, path = self._seed_mirror_row()
        before = path.read_text(encoding="utf-8")
        resp = self.client.post(f"/api/strategies/{sid}/code",
                                json={"code": JQ_CODE_V2},
                                headers=self._auth_headers())
        self.assertEqual(resp.status_code, 403)
        self.assertFalse(resp.get_json()["ok"])
        # 零副作用：包装体文件原样、无版本行产生
        self.assertEqual(path.read_text(encoding="utf-8"), before)
        self.assertEqual(self._query("SELECT * FROM strategy_versions"), [])

    def test_mirror_row_run_403(self):
        sid, ref_id, path = self._seed_mirror_row()
        before = path.read_text(encoding="utf-8")
        resp = self.client.post(f"/api/strategies/{sid}/run", json={},
                               headers=self._auth_headers())
        self.assertEqual(resp.status_code, 403)
        self.assertFalse(resp.get_json()["ok"])
        # 零副作用：不起任何运行（batch_runs 零行）、文件原样
        self.assertEqual(self._query("SELECT * FROM batch_runs"), [])
        self.assertEqual(path.read_text(encoding="utf-8"), before)


class UnifiedRunReceiptTestCase(UnifiedStrategiesApiTestCase):
    """契约 §1 P3：POST /run 统一回执 {job_id, report_path, progress_path,
    cancellable}；jq 行走批量链且互斥 409 原样透传。"""

    def test_run_workspace_rqalpha_receipt_four_keys(self):
        sid = self._create_workspace("run_probe_ws", RQALPHA_CODE)
        params = {"start_date": "2026-01-01", "end_date": "2026-06-30",
                  "cash": 1000000, "benchmark": "000300.XSHG",
                  "frequency": "1d"}
        # rqalpha 不在测试环境：打桩 runs_api 的 Thread 挡真实 job 线程
        # （先例：test_backtest_jobs_api.py::test_run_idempotency_*）
        with patch("app.api.runs_api.threading.Thread"):
            resp = self.client.post(f"/api/strategies/{sid}/run",
                                    json=params,
                                    headers=self._auth_headers())
        self.assertEqual(resp.status_code, 200)
        payload = resp.get_json()
        for key in ("job_id", "report_path", "progress_path", "cancellable"):
            self.assertIn(key, payload)
        # workspace 链可取消（契约 §0 RqalphaWorkspaceAdapter）
        self.assertIs(payload["cancellable"], True)
        # job 目录同步创建 → 三值均为非空字符串（前端跳转/轮询依赖）
        for key in ("job_id", "report_path", "progress_path"):
            self.assertIsInstance(payload[key], str)
            self.assertTrue(payload[key].strip())

    def test_run_jq_dispatches_single_strategy_subset(self):
        batch_id, sid, _src = self._seed_batch_row("b-run-1", "run_probe_jq",
                                                   JQ_CODE)
        # jq 语料 run = BatchService.start_batch(strategy_ids=[uuid]) 单策略
        # 子集（契约 §0 JqCorpusAdapter）；打桩挡真实 worker（异步链不可测）
        with patch.object(BatchService, "start_batch") as mock_start:
            mock_start.return_value = {"ok": True,
                                       "message": "批量回测已在后台启动"}
            resp = self.client.post(f"/api/strategies/{sid}/run", json={},
                                    headers=self._auth_headers())
        self.assertEqual(resp.status_code, 200)
        payload = resp.get_json()
        for key in ("job_id", "report_path", "progress_path", "cancellable"):
            self.assertIn(key, payload)
        # 批量链无单任务取消——诚实呈现（契约 §0）
        self.assertIs(payload["cancellable"], False)
        # 分发契约：恰好一次、且以统一 id 单元素子集分发
        mock_start.assert_called_once()
        self.assertEqual(mock_start.call_args.kwargs.get("strategy_ids"),
                         [sid])
        # 降级路钉（②I1）：打桩无 worker → batch_runs 行必不落库 → 限时等待
        # 超时 → 回执降级 null，前端回落轮询 /api/batch/progress 定位 run
        self.assertIsNone(payload["job_id"])
        self.assertIsNone(payload["report_path"])
        self.assertEqual(payload["progress_path"], "/api/batch/progress")

    def test_run_jq_receipt_success_fills_job_and_report(self):
        """成功路钉（③I-1，此前零覆盖）：start_batch 副作用把 batch_runs 行
        （带 job_id）先落库时，回执必须填充 job_id/report_path——
        report_path == /reports/batch/<run_id>（前端直达统一报告页）。"""
        batch_id, sid, _src = self._seed_batch_row("b-run-3", "run_probe_ok",
                                                   JQ_CODE)
        run_id = "run_row_ok_1"
        job_id = "job_row_ok_1"

        def _fake_start_batch(**_kwargs):
            # 模拟批量 worker 的 run_one 首步：run 行落库（started_at 现在时，
            # >= 适配器 t0 快照，同 ISO 秒精度字符串可比）
            conn = sqlite3.connect(str(self.db_path))
            try:
                conn.execute(
                    "INSERT INTO batch_runs (id, strategy_id, job_id,"
                    " run_dir, status, started_at) VALUES (?,?,?,?,?,?)",
                    (run_id, batch_id, job_id, "/tmp/batch_run_probe",
                     "running",
                     datetime.now().isoformat(timespec="seconds")))
                conn.commit()
            finally:
                conn.close()
            return {"ok": True, "message": "批量回测已在后台启动"}

        with patch.object(BatchService, "start_batch",
                          side_effect=_fake_start_batch):
            resp = self.client.post(f"/api/strategies/{sid}/run", json={},
                                    headers=self._auth_headers())
        self.assertEqual(resp.status_code, 200)
        payload = resp.get_json()
        self.assertEqual(payload["mode"], "batch")
        self.assertEqual(payload["job_id"], job_id)
        self.assertEqual(payload["report_path"], f"/reports/batch/{run_id}")
        self.assertEqual(payload["progress_path"], "/api/batch/progress")
        self.assertIs(payload["cancellable"], False)

    def test_run_jq_batch_mutex_held_returns_409(self):
        batch_id, sid, _src = self._seed_batch_row("b-run-2", "run_probe_busy",
                                                   JQ_CODE)
        # 真实互斥替身：占住 _BATCH_LOCK → is_batch_running()=True。
        # 红线②「_BATCH_LOCK 互斥与在跑批次零感知」：新端点不查内部状态，
        # 由批量链自身拒绝 → 409 原样透传（前端 toast「批量队列繁忙」）
        from app.batch.runner import _BATCH_LOCK
        self.assertTrue(_BATCH_LOCK.acquire(blocking=False))
        try:
            resp = self.client.post(f"/api/strategies/{sid}/run", json={},
                                    headers=self._auth_headers())
        finally:
            _BATCH_LOCK.release()
        self.assertEqual(resp.status_code, 409)
        payload = resp.get_json()
        self.assertFalse(payload["ok"])
        self.assertTrue(str(payload.get("error") or "").strip())


class UnifiedDetailAdapterTestCase(UnifiedStrategiesApiTestCase):
    """契约 §1 GET 扩展：详情在 code/engine 之上增 adapter 块
    {engine, param_schema, capabilities}——编辑器一次拉全驱动 UI。"""

    def test_detail_adapter_block_workspace_rqalpha(self):
        sid = self._create_workspace("adapter_probe_ws", RQALPHA_CODE)
        resp = self.client.get(f"/api/strategies/{sid}",
                               headers=self._auth_headers())
        self.assertEqual(resp.status_code, 200)
        strategy = resp.get_json()["strategy"]
        # 旧字段不回归（现 code/engine 基础上的「扩」）
        self.assertIn("code", strategy)
        self.assertEqual(strategy["engine"], "rqalpha")
        adapter = strategy.get("adapter")
        self.assertIsInstance(adapter, dict)
        for key in ("engine", "param_schema", "capabilities"):
            self.assertIn(key, adapter)
        self.assertEqual(adapter["engine"], "rqalpha")
        caps = adapter["capabilities"]
        # 契约 §0 RqalphaWorkspaceAdapter：可改名、可取消、历史视图
        self.assertIs(caps.get("can_rename"), True)
        self.assertIs(caps.get("can_cancel_run"), True)
        # §5.4 收编切换：history_view = 统一运行史中心上下文模式（登记表 uuid
        # 随行携带；改名稳定——uuid 不随 stem 改名漂移）
        self.assertEqual(caps.get("history_view"),
                         f"/backtest/history?strategy_id={sid}")
        # param_schema=前端运行参数表单元数据：非空 dict 列表
        schema = adapter["param_schema"]
        self.assertIsInstance(schema, list)
        self.assertTrue(schema)
        for field in schema:
            self.assertIsInstance(field, dict)

    def test_detail_adapter_block_jq_can_rename_false(self):
        batch_id, sid, _src = self._seed_batch_row("b-adp-1", "adapter_probe_jq",
                                                   JQ_CODE)
        resp = self.client.get(f"/api/strategies/{sid}",
                               headers=self._auth_headers())
        self.assertEqual(resp.status_code, 200)
        adapter = resp.get_json()["strategy"].get("adapter")
        self.assertIsInstance(adapter, dict)
        for key in ("engine", "param_schema", "capabilities"):
            self.assertIn(key, adapter)
        self.assertEqual(adapter["engine"], "jq")
        caps = adapter["capabilities"]
        # 契约 §0 JqCorpusAdapter：改名=语料文件名域，本期不开放
        self.assertIs(caps.get("can_rename"), False)
        self.assertIs(caps.get("can_cancel_run"), False)
        # §5.4 收编切换：语料行运行史亦入统一运行史中心（batch 链 run 由
        # H1 统一端点聚合——strategy_id 双形归一覆盖登记表 uuid）
        self.assertEqual(caps.get("history_view"),
                         f"/backtest/history?strategy_id={sid}")
        schema = adapter["param_schema"]
        self.assertIsInstance(schema, list)
        self.assertTrue(schema)
        for field in schema:
            self.assertIsInstance(field, dict)

    def test_detail_adapter_block_mirror_history_view_kept(self):
        """§5.4 镜像行例外：paper 物化镜像的 run 属语料身份——history_view
        维持旧视图 /batch/strategies/<ref_id>，不切统一运行史中心。"""
        sid, ref_id, _path = self._seed_mirror_row()
        resp = self.client.get(f"/api/strategies/{sid}",
                               headers=self._auth_headers())
        self.assertEqual(resp.status_code, 200)
        adapter = resp.get_json()["strategy"].get("adapter")
        self.assertIsInstance(adapter, dict)
        caps = adapter["capabilities"]
        self.assertEqual(caps.get("history_view"),
                         f"/batch/strategies/{ref_id}")
        # 例外钉：镜像行不得混入统一形态（防 is_paper_mirror_row 判定回退）
        self.assertNotIn("/backtest/history", str(caps.get("history_view")))


class UnifiedCompileContractTestCase(UnifiedStrategiesApiTestCase):
    """三审 ③I-2 + C1：compile 端点契约补盲——jqdata 剔除 / 语法错顶层
    ok=false / 缺省 code 用生效源码（active_version 语义）。

    C1 口径：响应**顶层平铺** {ok, stdout, stderr, diagnostics}（与旧端点
    _compile_result_payload 同构）；ok = 编译判定本身，编译失败是检查结果
    而非端点错误（恒 200）。
    """

    def test_compile_jq_corpus_exempts_jqdata(self):
        # a) jq 语料行编译含 `from jqdata import *` 的代码 → 200 顶层
        # ok=true 且 stdout 含 exempted 提示（jqdata 假依赖剔除生效——
        # 沙箱 PYTHONPATH="" 下不剔除必报假依赖错）
        batch_id, sid, _src = self._seed_batch_row("b-cmp-1", "cmp_probe_jq",
                                                   JQ_CODE)
        resp = self.client.post(f"/api/strategies/{sid}/compile",
                                json={"code": JQ_CODE},
                                headers=self._auth_headers())
        self.assertEqual(resp.status_code, 200)
        payload = resp.get_json()
        self.assertTrue(payload["ok"])
        self.assertIn("exempted", payload["stdout"])

    def test_compile_syntax_error_top_level_ok_false(self):
        # b) 语法错代码 → 200 顶层 ok=false 且 stderr/diagnostics 至少一
        # 非空——C1 的钉子：旧嵌套形状 {ok:true, compile:{ok:false}} 会令
        # 前端恒报成功，本断言直接钉平铺后的顶层判定。
        sid = self._create_workspace("ws_cmp_syntax", RQALPHA_CODE)
        resp = self.client.post(f"/api/strategies/{sid}/compile",
                                json={"code": "def broken(:\n    pass\n"},
                                headers=self._auth_headers())
        self.assertEqual(resp.status_code, 200)
        payload = resp.get_json()
        self.assertFalse(payload["ok"])
        self.assertTrue(str(payload.get("stderr") or "").strip()
                        or payload.get("diagnostics"))

    def test_compile_without_code_uses_active_version(self):
        # c) body 缺 code → 编译生效源码（active_version 语义）：语料行经
        # /code 改过版本后，缺省编译必须打在新版本上而非语料原文。
        batch_id, sid, _src = self._seed_batch_row("b-cmp-2", "cmp_probe_ver",
                                                   JQ_CODE)
        # 先经 /code 把生效版本改成语法错代码（save 不校验语法，版本链 +1
        # 并激活）——原文 JQ_CODE 合法，两条路径判定相反可判别
        resp = self.client.post(f"/api/strategies/{sid}/code",
                                json={"code": "def broken(:\n"},
                                headers=self._auth_headers())
        self.assertEqual(resp.status_code, 200)
        # 缺省 code → 编译生效版本（语法错）→ 顶层 ok=false
        resp = self.client.post(f"/api/strategies/{sid}/compile", json={},
                                headers=self._auth_headers())
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(resp.get_json()["ok"])
        # 显式 code 优先于生效版本（合法码 → ok=true）
        resp = self.client.post(f"/api/strategies/{sid}/compile",
                                json={"code": JQ_CODE_V2},
                                headers=self._auth_headers())
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.get_json()["ok"])


class UnifiedWriteEndpointsAuthzTestCase(UnifiedStrategiesApiTestCase):
    """三审 ③M-6：三个写端点 code/compile/run 非 admin → 403。"""

    def test_non_admin_write_endpoints_403(self):
        sid = self._create_workspace("ws_authz_probe", RQALPHA_CODE)
        headers = self._auth_headers(is_admin=False)
        for path, body in (
                (f"/api/strategies/{sid}/code", {"code": RQALPHA_CODE_V2}),
                (f"/api/strategies/{sid}/compile", {}),
                (f"/api/strategies/{sid}/run", {})):
            resp = self.client.post(path, json=body, headers=headers)
            self.assertEqual(resp.status_code, 403, path)
            payload = resp.get_json()
            self.assertFalse(payload["ok"])
            self.assertEqual(payload.get("error"), "admin role required")


class UnifiedRenameTestCase(UnifiedStrategiesApiTestCase):
    """三审 I2：POST /api/strategies/<uuid>/rename——workspace 行走既有
    runner.rename_strategy 底层（文件改名 + backtest_meta 别名映射，旧 stem
    可解析），登记表行跟随（uuid 不变）；jq 语料行（capabilities
    .can_rename=False）与 paper 镜像行 → 403。"""

    def setUp(self):
        super().setUp()
        # 旧 stem 别名端点回归锚需要运行/文件两面（其余类不注册，最小影响面）
        from app.api.runs_api import bp_runs
        from app.api.strategy_files_api import bp_strategy_files
        self.app.register_blueprint(bp_runs)
        self.app.register_blueprint(bp_strategy_files)

    def test_rename_workspace_row_success(self):
        sid = self._create_workspace("rename_probe_old", RQALPHA_CODE)
        resp = self.client.post(f"/api/strategies/{sid}/rename",
                                json={"name": "rename_probe_new"},
                                headers=self._auth_headers())
        self.assertEqual(resp.status_code, 200)
        payload = resp.get_json()
        self.assertTrue(payload["ok"])
        # 磁盘：新名落位、旧 stem 移除、代码原样
        new_path = self.base_dir / "strategies" / "rename_probe_new.py"
        old_path = self.base_dir / "strategies" / "rename_probe_old.py"
        self.assertTrue(new_path.is_file())
        self.assertFalse(old_path.exists())
        self.assertEqual(new_path.read_text(encoding="utf-8"), RQALPHA_CODE)
        # GET 详情：uuid 不变、新名生效、代码可读
        resp = self.client.get(f"/api/strategies/{sid}",
                               headers=self._auth_headers())
        self.assertEqual(resp.status_code, 200)
        strategy = resp.get_json()["strategy"]
        self.assertEqual(strategy["id"], sid)
        self.assertEqual(strategy["name"], "rename_probe_new")
        self.assertEqual(strategy["code"], RQALPHA_CODE)
        # 登记表：恰一行且跟随新名（无 sync 复制造成的重复行）
        rows = self._query(
            "SELECT id, name, ref_id FROM strategies"
            " WHERE ref_type = 'workspace_file'")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["id"], sid)
        self.assertEqual(rows[0]["name"], "rename_probe_new")
        self.assertEqual(rows[0]["ref_id"], "rename_probe_new")
        # 旧 stem 端点（旧视图）经别名映射可读新名代码（记录键 id=新 stem）
        resp = self.client.get("/api/strategy-files/rename_probe_old",
                               headers=self._auth_headers())
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()["data"]
        self.assertEqual(data["id"], "rename_probe_new")
        self.assertEqual(data["code"], RQALPHA_CODE)

    def test_rename_jq_corpus_row_403(self):
        # jq 语料行：改名 = 语料文件名域，本期不开放（capabilities
        # .can_rename=False → 端点 403），零副作用
        batch_id, sid, src = self._seed_batch_row("b-rn-1", "rn_probe_jq",
                                                  JQ_CODE)
        resp = self.client.post(f"/api/strategies/{sid}/rename",
                                json={"name": "rn_probe_jq_new"},
                                headers=self._auth_headers())
        self.assertEqual(resp.status_code, 403)
        self.assertFalse(resp.get_json()["ok"])
        self.assertTrue(src.is_file())

    def test_rename_mirror_row_403(self):
        # 镜像行（红线①）：改名同样会被 paper 重物化覆盖 → 403
        sid, ref_id, path = self._seed_mirror_row()
        resp = self.client.post(f"/api/strategies/{sid}/rename",
                                json={"name": "mirror_renamed"},
                                headers=self._auth_headers())
        self.assertEqual(resp.status_code, 403)
        self.assertFalse(resp.get_json()["ok"])
        self.assertTrue(path.is_file())


class UnifiedDeletePaperUuidCleanupTestCase(UnifiedStrategiesApiTestCase):
    """三审 ②M1：strategies DELETE 删登记行时清 paper_accounts 悬空
    strategy_uuid 引用（best-effort，不阻断删除主流程）。"""

    def _query_paper(self, sql, params=()):
        conn = sqlite3.connect(str(self.base_dir / "paper.sqlite3"))
        conn.row_factory = sqlite3.Row
        try:
            return [dict(r) for r in conn.execute(sql, params)]
        finally:
            conn.close()

    def test_delete_strategy_clears_paper_account_uuid(self):
        sid = self._create_workspace("ws_paper_link", RQALPHA_CODE)
        # 预置 paper 账户行引用该策略（strategy_uuid = 登记表 uuid）
        from app.paper.db import paper_transaction
        with self.app.app_context(), paper_transaction() as pdb:
            pdb.execute(
                "INSERT INTO paper_accounts (id, name, strategy_id,"
                " strategy_uuid, initial_capital, cash, start_date,"
                " created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
                ("acct-paper-1", "probe", "ws_paper_link", sid,
                 1000000.0, 1000000.0, "2026-01-01",
                 "2026-01-01T00:00:00", "2026-01-01T00:00:00"))
        self.assertEqual(
            self._query_paper("SELECT strategy_uuid FROM paper_accounts"
                              " WHERE id = ?", ("acct-paper-1",))[0]
            ["strategy_uuid"], sid)

        resp = self.client.delete(f"/api/strategies/{sid}",
                                  headers=self._auth_headers())
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.get_json()["ok"])
        # 悬空引用已清（且不被 paper 迁移回填复活——登记表行已删）
        self.assertIsNone(
            self._query_paper("SELECT strategy_uuid FROM paper_accounts"
                              " WHERE id = ?", ("acct-paper-1",))[0]
            ["strategy_uuid"])


class UnifiedListFolderFilterTestCase(UnifiedStrategiesApiTestCase):
    """列表 folder 目录前缀过滤 + folders facet（/batch 清单退役后的能力搬迁）。

    语义唯一权威是 app/batch/inventory.py：list_strategies 的 folder 过滤
    （前缀 LIKE + % 转义）与 get_folders()（全语料 GROUP BY，不受过滤影响）。
    逐字一致性用「与 list_strategies 命中集等值」承载，测试不复制 SQL。
    """

    def _seed_corpus(self, batch_id: str, name: str, folder: str,
                     classification: str = "runnable") -> str:
        """造指定 folder/classification 的语料行 + 登记行，返回登记表 uuid。"""
        from app.batch.db import batch_transaction
        from app.batch.registry import upsert_from_batch_row
        src = self.base_dir / "corpus" / folder / f"{name}.py"
        src.parent.mkdir(parents=True, exist_ok=True)
        src.write_text(JQ_CODE, encoding="utf-8")
        with self.app.app_context(), batch_transaction() as db:
            db.replace_into(
                "batch_strategies",
                ["id", "source_path", "folder", "name", "ext", "file_size",
                 "classification", "reasons", "features", "scanned_at",
                 "updated_at"],
                (batch_id, str(src), folder, name, ".py",
                 src.stat().st_size, classification, "[]", "{}",
                 "2026-12-15T00:00:00", "2026-12-15T00:00:00"))
            upsert_from_batch_row(db, batch_id)
            row = db.fetchone(
                "SELECT id FROM strategies WHERE ref_type = 'batch_strategy'"
                " AND ref_id = ?", (batch_id,))
        return row["id"]

    def _list(self, query: str = "") -> dict:
        resp = self.client.get(f"/api/strategies{query}",
                               headers=self._auth_headers())
        self.assertEqual(resp.status_code, 200)
        payload = resp.get_json()
        self.assertTrue(payload["ok"])
        return payload

    def _corpus_names(self, folder: str | None) -> list[str]:
        """语料侧权威命中（inventory.list_strategies），name 升序供逐字比对。"""
        from app.batch.inventory import list_strategies
        with self.app.app_context():
            rows, _total = list_strategies(folder=folder, limit=1000)
        return sorted(row["name"] for row in rows)

    def test_folder_prefix_filter_total_matches_items(self):
        """核心回归：folder 过滤下 count 必须与 rows 共用 LEFT JOIN。

        漏 join → count 里 b.folder 直接 no such column（_guard_500 吞成 500）；
        把谓词从 count 摘掉 → total 涨成全量（假多，分页尾页空白）。
        """
        for name in ("a1", "a2", "a3"):
            self._seed_corpus(f"b-{name}", name, "corpus/alpha")
        self._seed_corpus("b-b1", "b1", "corpus/beta")
        self._seed_corpus("b-t1", "t1", "top")
        ws_id = self._create_workspace("ws_folder_probe", RQALPHA_CODE)

        payload = self._list("?folder=corpus/alpha")
        self.assertEqual(sorted(i["name"] for i in payload["items"]),
                         ["a1", "a2", "a3"])
        self.assertEqual(payload["total"], 3)
        self.assertEqual(payload["total"], len(payload["items"]))
        # b.folder 为 NULL 的 workspace_file 行不算命中（LIKE NULL 不命中）
        self.assertNotIn(ws_id, [i["id"] for i in payload["items"]])
        # total 是命中总数，与页长解耦（limit 截断 items，不动 total）
        paged = self._list("?folder=corpus/alpha&limit=2")
        self.assertEqual(paged["total"], 3)
        self.assertEqual(len(paged["items"]), 2)
        # 前缀 LIKE：顶层 "corpus" 罩住 corpus/*，但不碰同级 "top"
        self.assertEqual(self._corpus_names("corpus"),
                         ["a1", "a2", "a3", "b1"])
        self.assertEqual(self._list("?folder=corpus")["total"], 4)

    def test_folder_and_classification_combined(self):
        self._seed_corpus("b-c1", "c1", "corpus/jq")
        self._seed_corpus("b-c2", "c2", "corpus/jq",
                          classification="not_strategy")
        self._seed_corpus("b-c3", "c3", "corpus/other",
                          classification="not_strategy")
        # 工作台行 runnable 且 b.folder 为 NULL：只被 classification 罩住
        self._create_workspace("ws_folder_cls", RQALPHA_CODE)

        payload = self._list("?folder=corpus/jq&classification=runnable")
        self.assertEqual([i["name"] for i in payload["items"]], ["c1"])
        self.assertEqual(payload["total"], 1)
        # 单条件各自命中更多 → 两条件确实同时生效（非后者覆盖前者）
        self.assertEqual(self._list("?folder=corpus/jq")["total"], 2)
        self.assertEqual(self._list("?classification=runnable")["total"], 2)
        self.assertEqual(
            self._list("?classification=not_strategy")["total"], 2)
        # 与语料侧同口径（语料侧无 classification×folder 之外的差异）
        self.assertEqual(self._corpus_names("corpus/jq"), ["c1", "c2"])

    def test_unknown_folder_returns_empty_not_error(self):
        self._seed_corpus("b-u1", "u1", "corpus/only")
        self._create_workspace("ws_folder_missing", RQALPHA_CODE)
        payload = self._list("?folder=corpus/nope")
        self.assertEqual(payload["items"], [])
        self.assertEqual(payload["total"], 0)
        self.assertEqual(self._corpus_names("corpus/nope"), [])
        # facet 与过滤解耦：目录不存在时 folders 照旧给全量
        self.assertEqual(payload["folders"],
                         [{"folder": "corpus/only", "n": 1}])

    def test_folder_percent_is_literal_not_wildcard(self):
        for name in ("p1", "p2"):
            self._seed_corpus(f"b-{name}", name, "corpus")
        self._seed_corpus("b-p3", "p3", "corpus/deep")
        # cor%us 若被当前缀通配 → 命中 corpus + corpus/deep 共 3 行；
        # 转义（对齐 inventory 的 replace("%", r"\%")）后一行不命中。
        # 注：不造字面含 % 的目录名——两侧 SQL 均无 ESCAPE 子句，sqlite 下
        # '\' 不是转义符（MariaDB 下才是），该分叉不在本测试钉死面内。
        payload = self._list("?folder=cor%25us")
        self.assertEqual(payload["items"], [])
        self.assertEqual(payload["total"], 0)
        self.assertEqual(self._corpus_names("cor%us"), [])
        # 对照组：同前缀去掉 % 照常命中（证明上面的空来自转义、非过滤失效）
        self.assertEqual(self._list("?folder=corpus")["total"], 3)
        self.assertEqual(self._corpus_names("corpus"), ["p1", "p2", "p3"])

    def test_no_folder_keeps_baseline_and_folders_facet(self):
        self._seed_corpus("b-f1", "f1", "corpus/a")
        self._seed_corpus("b-f2", "f2", "corpus/a",
                          classification="not_strategy")
        self._seed_corpus("b-f3", "f3", "corpus/b")
        self._seed_corpus("b-f4", "f4", "")  # 语料根目录行 folder 即空串
        self._create_workspace("ws_folder_facet", RQALPHA_CODE)

        baseline = self._list()
        # 改动前口径：total 含 workspace_file 行（4 语料 + 1 工作台）
        self.assertEqual(baseline["total"], 5)
        self.assertEqual(len(baseline["items"]), 5)
        facet = baseline["folders"]
        # 镜像 get_folders()：全语料分组、按 folder 排序、n = 该目录行数
        self.assertEqual(facet, [{"folder": "", "n": 1},
                                 {"folder": "corpus/a", "n": 2},
                                 {"folder": "corpus/b", "n": 1}])
        self.assertEqual([f["folder"] for f in facet],
                         sorted(f["folder"] for f in facet))
        corpus_rows = self._query("SELECT folder FROM batch_strategies")
        self.assertEqual(sum(f["n"] for f in facet), len(corpus_rows))
        # 全量口径：不受本次任何过滤影响（前端下拉计数据此，标签由前端写清）
        for query in ("?classification=runnable", "?folder=corpus/a",
                      "?q=f1", "?source=created", "?engine=rqalpha",
                      "?limit=1", "?limit=1&offset=1"):
            self.assertEqual(self._list(query)["folders"], facet, query)
        # 空 folder 视同未过滤（inventory 的 `if folder:` 真值语义：语料根目录
        # 行的 folder 本就是 ""，改成真过滤反而永远筛不到它）
        self.assertEqual(self._list("?folder=")["total"], 5)


if __name__ == "__main__":
    unittest.main()
