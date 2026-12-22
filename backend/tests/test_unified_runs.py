# -*- coding: utf-8 -*-
"""统一运行史中心契约测试（H1，规格 2026-12-19-unified-strategy-subsystem.md §5.0-5.1）。

TDD 红灯批：GET /api/runs（app/backtest/unified_runs.py 聚合 +
runs_api.py 路由）与报告库双计修复（aggregate._collect_job 排除
job_id ∈ batch_runs）在本文件落地前全红是预期态。

契约权威：frontend/src/api/runs.js 头注（行契约逐字）：
    {source:'job'|'batch', id, job_id, strategy_id, strategy_uuid, name,
     engine, status(queued|running|success|failed|cancelled|no_trade),
     created_at(epoch 秒), run_seconds, metrics, report_path}

fixture 对齐 test_strategies_unified_api.py / test_backtest_jobs_api.py 惯例：
tmp BACKTEST_BASE_DIR + BACKTEST_BATCH_DB_PATH env 隔离 + JWT auth；
batch 库经 batch_transaction() 初始化（建表 + sync_registry 空转）。
"""
import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt
from flask import Flask

from app.api.runs_api import bp_runs
from app.api.strategy_files_api import bp_strategy_files

ENV_KEYS = ("BACKTEST_BASE_DIR", "BACKTEST_BATCH_DB_PATH",
            "BACKTEST_PAPER_DB_PATH", "DB_TYPE")

ROW_KEYS = {"source", "id", "job_id", "strategy_id", "strategy_uuid",
            "name", "engine", "status", "created_at", "run_seconds",
            "metrics", "report_path"}

# job summary 用 rqalpha 真实键（batch/runner._extract_metrics 同款源键）
_JOB_SUMMARY = {"total_returns": 0.35, "annualized_returns": 0.2,
                "max_drawdown": -0.1, "sharpe": 1.4}


class UnifiedRunsApiTestCase(unittest.TestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.base_dir = Path(self._tmpdir.name)
        self._old_env = {k: os.environ.get(k) for k in ENV_KEYS}
        os.environ["BACKTEST_BASE_DIR"] = str(self.base_dir)
        os.environ["BACKTEST_BATCH_DB_PATH"] = str(self.base_dir / "batch.sqlite3")
        os.environ["BACKTEST_PAPER_DB_PATH"] = str(self.base_dir / "paper.sqlite3")
        os.environ["DB_TYPE"] = "sqlite"

        app = Flask(__name__)
        app.config.update(
            DB_TYPE="sqlite",
            BACKTEST_BASE_DIR=str(self.base_dir),
            RQALPHA_BUNDLE_PATH="/tmp",
            SECRET_KEY="test-secret",
            TESTING=True,
            AUTH_ENABLED=True,
        )
        app.register_blueprint(bp_runs)
        app.register_blueprint(bp_strategy_files)
        self.app = app
        self.client = app.test_client()
        # 先开一次事务初始化 batch 库表（含 strategies 登记表）
        from app.batch.db import batch_transaction
        with self.app.app_context(), batch_transaction():
            pass

    def tearDown(self):
        for k, v in self._old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self._tmpdir.cleanup()

    # ---------- seeds ----------

    def _auth_headers(self) -> dict:
        token = jwt.encode(
            {"user_id": 1, "is_admin": True,
             "exp": datetime.now(timezone.utc) + timedelta(hours=1)},
            self.app.config["SECRET_KEY"], algorithm="HS256")
        return {"Authorization": token}

    def _seed_job(self, job_id, *, strategy_id, status="FINISHED",
                  created_at="2026-03-01T10:00:00+08:00",
                  summary=None, run_date="2026-03-01"):
        """runs_index 条目 + job 目录（test_report_library._seed_job 同款）。"""
        from app.backtest.services.runner import (
            update_job_index, write_job_index, write_job_meta, write_status)
        job_dir = self.base_dir / "runs" / run_date / job_id
        job_dir.mkdir(parents=True, exist_ok=True)
        write_job_index(job_id, job_dir)
        write_status(job_dir, status)
        write_job_meta(job_dir, strategy_id=strategy_id,
                       start_date="2026-01-01", end_date="2026-02-28",
                       cash=100000, benchmark="000300.XSHG",
                       frequency="1d", code_sha256="deadbeef")
        update_job_index(job_id, strategy_id=strategy_id, status=status,
                         created_at=created_at, updated_at=created_at,
                         params={"start_date": "2026-01-01",
                                 "end_date": "2026-02-28"},
                         error=None)
        if summary is not None:
            (job_dir / "extracted.json").write_text(json.dumps(
                {"summary": summary,
                 "equity": {"dates": [], "nav": [], "benchmark_nav": []},
                 "trades": []}, ensure_ascii=False), encoding="utf-8")
        return job_dir

    def _batch_cfg(self):
        return {"db_type": "sqlite",
                "sqlite_path": str(self.base_dir / "batch.sqlite3")}

    def _seed_batch_run(self, run_id, *, strategy_id, job_id=None,
                        status="success",
                        started_at="2026-03-01T09:00:00+08:00",
                        finished_at=None, run_seconds=None,
                        total_return=None, annual_return=None,
                        max_drawdown=None, sharpe=None, run_dir=None,
                        corpus_id=None, corpus_name=None):
        """batch_runs 行（+ 可选 batch_strategies 语料行供名称 JOIN）。"""
        from app.batch.db import batch_transaction
        with batch_transaction(db_config_dict=self._batch_cfg()) as db:
            if corpus_id:
                db.replace_into(
                    "batch_strategies",
                    ["id", "source_path", "folder", "name", "ext",
                     "classification", "scanned_at", "updated_at"],
                    (corpus_id, f"/tmp/corpus/{corpus_id}.py", "",
                     corpus_name or run_id, "py", "runnable",
                     "2026-03-01T00:00:00", "2026-03-01T00:00:00"))
            db.replace_into(
                "batch_runs",
                ["id", "strategy_id", "job_id", "run_dir", "status",
                 "started_at", "finished_at", "total_return",
                 "annual_return", "max_drawdown", "sharpe", "run_seconds",
                 "benchmark", "start_date", "end_date"],
                (run_id, strategy_id, job_id,
                 str(run_dir) if run_dir else None, status,
                 started_at, finished_at, total_return, annual_return,
                 max_drawdown, sharpe, run_seconds,
                 "000300.XSHG", "2026-01-01", "2026-02-28"))

    def _seed_registry(self, *, ref_type, ref_id, name, engine,
                       registry_id=None):
        """strategies 登记表行（test_report_library._seed_registry 同款）。"""
        from app.batch.db import batch_transaction
        cols = ["id", "name", "source", "engine", "ref_type", "ref_id",
                "created_at", "updated_at"]
        with batch_transaction(db_config_dict=self._batch_cfg()) as db:
            db.replace_into(
                "strategies", cols,
                (registry_id or f"reg-{ref_id}", name, "agent", engine,
                 ref_type, ref_id,
                 "2026-03-01T00:00:00", "2026-03-01T00:00:00"))

    def _seed_batch_chain_job(self, job_id, *, label, status="FINISHED",
                              created_at="2026-03-01T10:00:00+08:00",
                              run_date="2026-03-01", summary=None):
        """batch 链 job 产物（wrapper_gen 三件套——strategy_label 带斜杠
        不经 runner 校验，与 batch/runner.run_one 落盘形态一致）。"""
        from app.batch.wrapper_gen import (write_job_artifacts,
                                           write_runs_index, write_status)
        job_dir = self.base_dir / "runs" / run_date / job_id
        job_dir.mkdir(parents=True, exist_ok=True)
        write_job_artifacts(job_dir, job_id=job_id, strategy_label=label,
                            start_date="2026-01-01", end_date="2026-02-28",
                            cash=100000, benchmark="000300.XSHG")
        write_status(job_dir, status)
        write_runs_index(self.base_dir / "runs_index", job_dir,
                         job_id=job_id, strategy_label=label, status=status,
                         error=None,
                         params={"start_date": "2026-01-01",
                                 "end_date": "2026-02-28",
                                 "cash": 100000, "benchmark": "000300.XSHG",
                                 "frequency": "1d",
                                 "_created_at": created_at})
        if summary is not None:
            (job_dir / "extracted.json").write_text(json.dumps(
                {"summary": summary,
                 "equity": {"dates": [], "nav": [], "benchmark_nav": []},
                 "trades": []}, ensure_ascii=False), encoding="utf-8")
        return job_dir

    def _list(self, **params):
        return self.client.get("/api/runs",
                               query_string=params,
                               headers=self._auth_headers())

    # ---------- 合并与排序 ----------

    def test_two_sources_merge_sorted_by_epoch_desc(self):
        self._seed_job("job_a", strategy_id="alpha",
                       created_at="2026-03-01T10:00:00+08:00")   # 02:00Z
        self._seed_job("job_c", strategy_id="alpha",
                       created_at="2026-03-01T08:00:00+08:00")   # 00:00Z
        self._seed_batch_run("run_b", strategy_id="beta",
                             started_at="2026-03-01T09:00:00+08:00")  # 01:00Z
        self._seed_batch_run("run_d", strategy_id="beta",
                             started_at="2026-03-01T07:00:00+08:00")  # 23:00Z(前日)
        resp = self._list()
        self.assertEqual(resp.status_code, 200)
        payload = resp.get_json()
        self.assertTrue(payload["ok"])
        # 交错排序：job_a(02Z) > run_b(01Z) > job_c(00Z) > run_d(前日23Z)
        self.assertEqual([r["id"] for r in payload["runs"]],
                         ["job_a", "run_b", "job_c", "run_d"])
        self.assertEqual({r["source"] for r in payload["runs"]},
                         {"job", "batch"})
        self.assertEqual(payload["total"], 4)

    def test_epoch_sort_beats_lexicographic_string_sort(self):
        # 反面先例警示（aggregate.py 裸字符串排序）："...T09:00:00+08:00"
        # 字面大于 "...T01:30:00Z"，但 epoch 上 01:30Z 更新——必须按 epoch。
        self._seed_job("job_offset", strategy_id="alpha",
                       created_at="2026-03-01T09:30:00+08:00")   # 01:30Z
        self._seed_job("job_zulu", strategy_id="alpha",
                       created_at="2026-03-01T02:00:00Z")        # 02:00Z 更新
        resp = self._list()
        payload = resp.get_json()
        self.assertEqual([r["id"] for r in payload["runs"]],
                         ["job_zulu", "job_offset"])
        # created_at 为 epoch 秒（float）
        self.assertAlmostEqual(payload["runs"][0]["created_at"],
                               datetime(2026, 3, 1, 2, 0,
                                        tzinfo=timezone.utc).timestamp())

    def test_same_epoch_id_tiebreak_desc(self):
        self._seed_job("job_aaa", strategy_id="alpha",
                       created_at="2026-03-01T10:00:00+08:00")
        self._seed_job("job_bbb", strategy_id="alpha",
                       created_at="2026-03-01T10:00:00+08:00")
        resp = self._list()
        payload = resp.get_json()
        self.assertEqual([r["id"] for r in payload["runs"]],
                         ["job_bbb", "job_aaa"])

    # ---------- 去重（头号正确性命题） ----------

    def test_dedup_batch_run_discards_file_side_entry(self):
        # batch 链 run：batch_runs 行（job_id 自 run 开始即写入）与
        # runs_index 条目（strategy_label=jq_batch/<name> 带斜杠）同指一个
        # 物理 run——只出一条 batch 行（DB 侧），文件侧条目被弃。
        job_dir = self._seed_batch_chain_job(
            "jobdupe01", label="jq_batch/双均线策略",
            created_at="2026-03-01T10:00:00+08:00", summary=_JOB_SUMMARY)
        self._seed_batch_run("run_dupe1", strategy_id="corpus-1",
                             job_id="jobdupe01", run_dir=job_dir,
                             started_at="2026-03-01T09:00:00+08:00")
        resp = self._list()
        payload = resp.get_json()
        self.assertEqual(payload["total"], 1)
        row = payload["runs"][0]
        self.assertEqual(row["source"], "batch")
        self.assertEqual(row["id"], "run_dupe1")
        self.assertEqual(row["job_id"], "jobdupe01")
        self.assertNotIn("jobdupe01", [r["id"] for r in payload["runs"]
                                       if r["source"] == "job"])

    def test_dedup_keeps_pure_job_entry(self):
        # job_id ∉ batch_runs 的条目照常保留为 job 行
        self._seed_job("jobpure1", strategy_id="alpha",
                       created_at="2026-03-01T10:00:00+08:00")
        self._seed_batch_run("run_x", strategy_id="beta",
                             job_id="job_other",
                             started_at="2026-03-01T09:00:00+08:00")
        resp = self._list()
        payload = resp.get_json()
        self.assertEqual(payload["total"], 2)
        sources = {r["id"]: r["source"] for r in payload["runs"]}
        self.assertEqual(sources, {"jobpure1": "job", "run_x": "batch"})

    # ---------- 行契约 ----------

    def test_row_contract_keys(self):
        self._seed_job("job_contract", strategy_id="alpha")
        self._seed_batch_run("run_contract", strategy_id="beta")
        resp = self._list()
        payload = resp.get_json()
        for row in payload["runs"]:
            self.assertEqual(set(row.keys()), ROW_KEYS)
        self.assertTrue({"ok", "runs", "total", "limit", "offset"}
                        <= set(payload.keys()))

    def test_report_path_and_run_seconds(self):
        self._seed_job("job_rp", strategy_id="alpha")
        self._seed_batch_run("run_rp", strategy_id="beta", run_seconds=12.5)
        resp = self._list()
        rows = {r["id"]: r for r in resp.get_json()["runs"]}
        self.assertEqual(rows["job_rp"]["report_path"], "/reports/job/job_rp")
        self.assertEqual(rows["run_rp"]["report_path"], "/reports/batch/run_rp")
        self.assertEqual(rows["run_rp"]["run_seconds"], 12.5)
        # job 侧无诚实耗时源 → null（禁造数）
        self.assertIsNone(rows["job_rp"]["run_seconds"])

    def test_metrics_job_extracted_and_batch_columns(self):
        self._seed_job("job_met", strategy_id="alpha", summary=_JOB_SUMMARY)
        self._seed_job("job_met_bare", strategy_id="alpha")
        self._seed_batch_run("run_met", strategy_id="beta",
                             total_return=0.2, annual_return=0.15,
                             max_drawdown=-0.05, sharpe=1.1)
        resp = self._list()
        rows = {r["id"]: r for r in resp.get_json()["runs"]}
        # job：rqalpha 源键归一（total_returns→total_return、
        # annualized_returns→annual_return；batch/runner._extract_metrics 同款）
        self.assertEqual(rows["job_met"]["metrics"],
                         {"total_return": 0.35, "annual_return": 0.2,
                          "max_drawdown": -0.1, "sharpe": 1.4})
        # 无 extracted → 四键全 null（禁造数）
        self.assertEqual(rows["job_met_bare"]["metrics"],
                         {"total_return": None, "annual_return": None,
                          "max_drawdown": None, "sharpe": None})
        self.assertEqual(rows["run_met"]["metrics"],
                         {"total_return": 0.2, "annual_return": 0.15,
                          "max_drawdown": -0.05, "sharpe": 1.1})

    # ---------- status 归一 ----------

    def test_status_normalization(self):
        for job_id, raw, expected in (
                ("job_q", "QUEUED", "queued"),
                ("job_r", "RUNNING", "running"),
                ("job_f", "FINISHED", "success"),
                ("job_x", "FAILED", "failed"),
                ("job_c", "CANCELLED", "cancelled")):
            self._seed_job(job_id, strategy_id="alpha", status=raw)
        self._seed_batch_run("run_nt", strategy_id="beta", status="no_trade")
        self._seed_batch_run("run_ok", strategy_id="beta", status="success")
        resp = self._list()
        rows = {r["id"]: r["status"] for r in resp.get_json()["runs"]}
        self.assertEqual(rows, {"job_q": "queued", "job_r": "running",
                                "job_f": "success", "job_x": "failed",
                                "job_c": "cancelled", "run_nt": "no_trade",
                                "run_ok": "success"})

    def test_status_filter_multi_value(self):
        self._seed_job("job_ok", strategy_id="alpha", status="FINISHED")
        self._seed_job("job_bad", strategy_id="alpha", status="FAILED")
        self._seed_job("job_run", strategy_id="alpha", status="RUNNING")
        resp = self._list(status="success,failed")
        payload = resp.get_json()
        self.assertEqual(payload["total"], 2)
        self.assertEqual({r["id"] for r in payload["runs"]},
                         {"job_ok", "job_bad"})

    def test_status_filter_invalid_returns_400(self):
        resp = self._list(status="bogus")
        self.assertEqual(resp.status_code, 400)
        self.assertFalse(resp.get_json()["ok"])

    # ---------- strategy_id 三形解析 ----------

    def test_resolve_by_registry_uuid(self):
        self._seed_registry(ref_type="workspace_file", ref_id="mystat",
                            name="我的策略", engine="rqalpha",
                            registry_id="reg-ws-1")
        self._seed_job("job_ws", strategy_id="mystat")
        self._seed_batch_run("run_ws", strategy_id="mystat")
        self._seed_job("job_other", strategy_id="other")
        resp = self._list(strategy_id="reg-ws-1")
        payload = resp.get_json()
        self.assertEqual(payload["total"], 2)
        self.assertEqual({r["id"] for r in payload["runs"]},
                         {"job_ws", "run_ws"})
        self.assertEqual(payload["meta"]["strategy"],
                         {"id": "reg-ws-1", "name": "我的策略",
                          "engine": "rqalpha"})

    def test_resolve_by_workspace_stem(self):
        self._seed_registry(ref_type="workspace_file", ref_id="mystat",
                            name="我的策略", engine="rqalpha",
                            registry_id="reg-ws-1")
        self._seed_job("job_ws", strategy_id="mystat")
        self._seed_batch_run("run_ws", strategy_id="mystat")
        resp = self._list(strategy_id="mystat")
        payload = resp.get_json()
        self.assertEqual({r["id"] for r in payload["runs"]},
                         {"job_ws", "run_ws"})
        self.assertEqual(payload["meta"]["strategy"]["id"], "reg-ws-1")

    def test_resolve_by_corpus_batch_strategy_id(self):
        self._seed_registry(ref_type="batch_strategy", ref_id="cid0001",
                            name="语料策略", engine="jq",
                            registry_id="reg-c-1")
        self._seed_batch_run("run_corpus", strategy_id="cid0001",
                             corpus_id=None)
        resp = self._list(strategy_id="cid0001")
        payload = resp.get_json()
        self.assertEqual(payload["total"], 1)
        row = payload["runs"][0]
        self.assertEqual(row["source"], "batch")
        self.assertEqual(row["strategy_uuid"], "reg-c-1")
        self.assertEqual(row["engine"], "jq")
        self.assertEqual(payload["meta"]["strategy"],
                         {"id": "reg-c-1", "name": "语料策略",
                          "engine": "jq"})

    def test_resolve_unresolvable_returns_empty_with_meta_null(self):
        self._seed_job("job_ws", strategy_id="mystat")
        resp = self._list(strategy_id="nosuch")
        self.assertEqual(resp.status_code, 200)
        payload = resp.get_json()
        self.assertEqual(payload["runs"], [])
        self.assertEqual(payload["total"], 0)
        self.assertIsNone(payload["meta"]["strategy"])

    def test_alias_matching_after_rename(self):
        # 工作台策略 oldname→newname 改名：登记表 ref_id=newname；
        # 旧 run（job 索引 + batch 行）仍持旧 stem——别名集并齐两侧。
        self._seed_registry(ref_type="workspace_file", ref_id="newname",
                            name="新名字", engine="rqalpha",
                            registry_id="reg-ws-new")
        map_resp = self.client.post(
            "/api/strategy-files/rename-map",
            json={"from_id": "oldname", "to_id": "newname"},
            headers=self._auth_headers())
        self.assertEqual(map_resp.status_code, 200)
        self._seed_job("job_old", strategy_id="oldname",
                       created_at="2026-03-01T10:00:00+08:00")
        self._seed_batch_run("run_old", strategy_id="oldname",
                             started_at="2026-03-01T09:00:00+08:00")
        resp = self._list(strategy_id="newname")
        payload = resp.get_json()
        self.assertEqual(payload["total"], 2)
        self.assertEqual({r["id"] for r in payload["runs"]},
                         {"job_old", "run_old"})
        # 身份模式回填：旧 stem 行也拿到登记表名/引擎/uuid
        for row in payload["runs"]:
            self.assertEqual(row["name"], "新名字")
            self.assertEqual(row["engine"], "rqalpha")
            self.assertEqual(row["strategy_uuid"], "reg-ws-new")

    # ---------- name/engine 回填（档案模式 IN 查询） ----------

    def test_archive_mode_registry_name_backfill(self):
        self._seed_registry(ref_type="workspace_file", ref_id="alpha",
                            name="登记名", engine="rqalpha",
                            registry_id="reg-a")
        self._seed_job("job_reg", strategy_id="alpha")
        self._seed_job("job_unreg", strategy_id="ghost")
        resp = self._list()
        rows = {r["id"]: r for r in resp.get_json()["runs"]}
        self.assertEqual(rows["job_reg"]["name"], "登记名")
        self.assertEqual(rows["job_reg"]["strategy_uuid"], "reg-a")
        # 未登记 → name 回退 stem、uuid/engine null（禁造数）
        self.assertEqual(rows["job_unreg"]["name"], "ghost")
        self.assertIsNone(rows["job_unreg"]["strategy_uuid"])
        self.assertIsNone(rows["job_unreg"]["engine"])

    def test_batch_row_name_join_fallback_chain(self):
        # 语料行：batch_strategies.name；无语料行：回退 strategy_id
        self._seed_batch_run("run_named", strategy_id="cid0002",
                             corpus_id="cid0002", corpus_name="语料二号")
        self._seed_batch_run("run_bare", strategy_id="cid0003")
        resp = self._list()
        rows = {r["id"]: r for r in resp.get_json()["runs"]}
        self.assertEqual(rows["run_named"]["name"], "语料二号")
        self.assertEqual(rows["run_bare"]["name"], "cid0003")

    # ---------- 分页 ----------

    def test_pagination_total_and_windows(self):
        for i in range(3):
            self._seed_job(f"job_p{i}", strategy_id="alpha",
                           created_at=f"2026-03-0{i + 1}T10:00:00+08:00")
        resp = self._list(limit=2, offset=0)
        payload = resp.get_json()
        self.assertEqual(payload["total"], 3)
        self.assertEqual(len(payload["runs"]), 2)
        self.assertEqual([r["id"] for r in payload["runs"]],
                         ["job_p2", "job_p1"])
        resp = self._list(limit=2, offset=2)
        payload = resp.get_json()
        self.assertEqual(payload["total"], 3)
        self.assertEqual([r["id"] for r in payload["runs"]], ["job_p0"])
        resp = self._list(limit=2, offset=99)
        payload = resp.get_json()
        self.assertEqual(payload["total"], 3)
        self.assertEqual(payload["runs"], [])
        # 缺省 limit=50
        resp = self._list()
        self.assertEqual(resp.get_json()["limit"], 50)

    def test_limit_over_500_returns_400(self):
        resp = self._list(limit=501)
        self.assertEqual(resp.status_code, 400)
        self.assertFalse(resp.get_json()["ok"])

    # ---------- anchor 邻居 ----------

    def _seed_timeline(self):
        # 同策略三 run：旧→新 job_t0 < job_t1 < job_t2
        self._seed_registry(ref_type="workspace_file", ref_id="alpha",
                            name="阿尔法", engine="rqalpha",
                            registry_id="reg-alpha")
        self._seed_job("job_t0", strategy_id="alpha",
                       created_at="2026-03-01T08:00:00+08:00")
        self._seed_job("job_t1", strategy_id="alpha",
                       created_at="2026-03-02T08:00:00+08:00")
        self._seed_job("job_t2", strategy_id="alpha",
                       created_at="2026-03-03T08:00:00+08:00")

    def test_anchor_neighbors_middle_head_tail(self):
        self._seed_timeline()
        # 中段：prev=更旧 t0，next=更新 t2（时间向前/向后语义）
        resp = self._list(strategy_id="alpha", anchor="job:job_t1")
        payload = resp.get_json()
        self.assertEqual(payload["prev"]["id"], "job_t0")
        self.assertEqual(payload["next"]["id"], "job_t2")
        # 头部（最新）：无更新 → next null
        resp = self._list(strategy_id="alpha", anchor="job:job_t2")
        payload = resp.get_json()
        self.assertEqual(payload["prev"]["id"], "job_t1")
        self.assertIsNone(payload["next"])
        # 尾部（最旧）：无更旧 → prev null
        resp = self._list(strategy_id="alpha", anchor="job:job_t0")
        payload = resp.get_json()
        self.assertIsNone(payload["prev"])
        self.assertEqual(payload["next"]["id"], "job_t1")
        # anchor 模式不分页：runs=全序列
        resp = self._list(strategy_id="alpha", anchor="job:job_t1")
        self.assertEqual(len(resp.get_json()["runs"]), 3)

    def test_anchor_near_windows_runs_without_changing_total(self):
        self._seed_timeline()
        resp = self._list(strategy_id="alpha", anchor="job:job_t1", near=1)
        payload = resp.get_json()
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(payload["ok"])
        # 时间线新→旧；near=1 返回 [next, anchor, prev]
        self.assertEqual([r["id"] for r in payload["runs"]],
                         ["job_t2", "job_t1", "job_t0"])
        self.assertEqual(payload["total"], 3)
        self.assertIs(payload["anchor_found"], True)
        self.assertEqual(payload["prev"]["id"], "job_t0")
        self.assertEqual(payload["next"]["id"], "job_t2")

        # 边界窗口只取存在的一侧；total 仍是完整时间线计数。
        payload = self._list(strategy_id="alpha", anchor="job:job_t2", near=1).get_json()
        self.assertEqual([r["id"] for r in payload["runs"]], ["job_t2", "job_t1"])
        self.assertEqual(payload["total"], 3)

        # anchor 不在时间线且 near=1：不拉全量，found=false。
        payload = self._list(strategy_id="alpha", anchor="job:ghost", near=1).get_json()
        self.assertEqual(payload["runs"], [])
        self.assertIs(payload["anchor_found"], False)

    def test_anchor_batch_source_and_missing(self):
        # strategy_id 解析是硬前提（解析不到 → 空列表）：beta 须有登记行
        self._seed_registry(ref_type="workspace_file", ref_id="beta",
                            name="贝塔", engine="rqalpha",
                            registry_id="reg-beta")
        self._seed_batch_run("run_a1", strategy_id="beta",
                             started_at="2026-03-01T08:00:00+08:00")
        self._seed_batch_run("run_a2", strategy_id="beta",
                             started_at="2026-03-02T08:00:00+08:00")
        resp = self._list(strategy_id="beta", anchor="batch:run_a1")
        payload = resp.get_json()
        self.assertEqual(payload["prev"], None)
        self.assertEqual(payload["next"]["id"], "run_a2")
        # anchor 不存在 → anchor_found false + prev/next 皆 null，不 404
        resp = self._list(strategy_id="beta", anchor="job:nope")
        self.assertEqual(resp.status_code, 200)
        payload = resp.get_json()
        self.assertIs(payload["anchor_found"], False)
        self.assertIsNone(payload["prev"])
        self.assertIsNone(payload["next"])

    def test_anchor_without_strategy_global_timeline(self):
        self._seed_job("job_g1", strategy_id="alpha",
                       created_at="2026-03-01T08:00:00+08:00")
        self._seed_batch_run("run_g2", strategy_id="beta",
                             started_at="2026-03-02T08:00:00+08:00")
        resp = self._list(anchor="job:job_g1")
        payload = resp.get_json()
        # 全局时间线（新→旧）：run_g2 > job_g1 → job_g1 是尾部
        self.assertIsNone(payload["prev"])
        self.assertEqual(payload["next"]["id"], "run_g2")
        self.assertNotIn("meta", payload)

    def test_anchor_malformed_returns_400(self):
        resp = self._list(anchor="nocolon")
        self.assertEqual(resp.status_code, 400)
        resp = self._list(anchor="paper:job_g1")
        self.assertEqual(resp.status_code, 400)

    def test_anchor_found_true_on_hit(self):
        # 审②F3：真边界（头/尾）≠ 不在时间线——命中即 anchor_found=true，
        # 边界侧邻居 null 是"真边界"而非"已归档"语义
        self._seed_timeline()
        resp = self._list(strategy_id="alpha", anchor="job:job_t1")
        payload = resp.get_json()
        self.assertIs(payload["anchor_found"], True)
        self.assertEqual(payload["prev"]["id"], "job_t0")
        self.assertEqual(payload["next"]["id"], "job_t2")
        # 头部（最新）：next null 但 anchor_found 仍 true（真边界）
        resp = self._list(strategy_id="alpha", anchor="job:job_t2")
        payload = resp.get_json()
        self.assertIs(payload["anchor_found"], True)
        self.assertIsNone(payload["next"])

    def test_anchor_found_false_when_anchor_missing(self):
        # 审②F3：anchor 不在时间线（如索引已清理的旧 run）→ anchor_found
        # false + prev/next 皆 null——与真边界区分，报告页据此不再谎报
        # 「已是首条」
        self._seed_timeline()
        resp = self._list(strategy_id="alpha", anchor="job:ghost")
        self.assertEqual(resp.status_code, 200)
        payload = resp.get_json()
        self.assertIs(payload["anchor_found"], False)
        self.assertIsNone(payload["prev"])
        self.assertIsNone(payload["next"])
        # 策略解析失败 → 空时间线，anchor 必然不在其中：anchor_found=false
        resp = self._list(strategy_id="nosuch", anchor="job:whatever")
        payload = resp.get_json()
        self.assertIs(payload["anchor_found"], False)
        self.assertIsNone(payload["prev"])
        self.assertIsNone(payload["next"])

    def test_no_anchor_found_key_without_anchor_param(self):
        # 防越界：非 anchor 请求零新增键（不加噪音）
        self._seed_job("job_nf", strategy_id="alpha")
        resp = self._list(strategy_id="alpha")
        payload = resp.get_json()
        self.assertNotIn("anchor_found", payload)
        self.assertNotIn("prev", payload)
        self.assertNotIn("next", payload)

    # ---------- 降级 ----------

    def test_missing_batch_db_degrades_job_source_only(self):
        # batch 库未初始化（缺表）：batch 源置空 + 登记表解析降级，
        # job 源照常（aggregate 单源库缺失纪律同款），不 500 不 404。
        os.environ["BACKTEST_BATCH_DB_PATH"] = str(
            self.base_dir / "uninit.sqlite3")
        self._seed_job("job_ws", strategy_id="mystat")
        resp = self._list()
        self.assertEqual(resp.status_code, 200)
        payload = resp.get_json()
        self.assertEqual(payload["total"], 1)
        self.assertEqual(payload["runs"][0]["source"], "job")
        # strategy_id 形：登记表解析降级 → 空列表 + meta null
        resp = self._list(strategy_id="mystat")
        self.assertEqual(resp.status_code, 200)
        payload = resp.get_json()
        self.assertEqual(payload["runs"], [])
        self.assertIsNone(payload["meta"]["strategy"])

    def test_requires_auth(self):
        resp = self.client.get("/api/runs")
        self.assertEqual(resp.status_code, 401)


class ReportLibraryDedupTestCase(unittest.TestCase):
    """报告库存量双计 bug 回归（§5.0）：同一物理 run 今天以
    batch:<run_id> 与 job:<job_id> 双计两条——_collect_job 须排除
    job_id ∈ batch_runs 全集（与统一端点共用 batch_run_job_ids helper）。
    """

    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.base_dir = Path(self._tmpdir.name)
        self._old_env = {k: os.environ.get(k) for k in ENV_KEYS}
        os.environ["BACKTEST_BASE_DIR"] = str(self.base_dir)
        os.environ["BACKTEST_BATCH_DB_PATH"] = str(self.base_dir / "batch.sqlite3")
        os.environ["BACKTEST_PAPER_DB_PATH"] = str(self.base_dir / "paper.sqlite3")
        os.environ["DB_TYPE"] = "sqlite"

    def tearDown(self):
        for k, v in self._old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self._tmpdir.cleanup()

    def _seed_batch_run_with_job(self, run_id, job_id, *, strategy_id):
        from app.batch.db import batch_transaction
        cfg = {"db_type": "sqlite",
               "sqlite_path": str(self.base_dir / "batch.sqlite3")}
        with batch_transaction(db_config_dict=cfg):
            pass
        with batch_transaction(db_config_dict=cfg) as db:
            db.replace_into(
                "batch_runs",
                ["id", "strategy_id", "job_id", "run_dir", "status",
                 "started_at", "finished_at", "total_return", "sharpe"],
                (run_id, strategy_id, job_id, None, "success",
                 "2026-12-14T23:30:00", "2026-12-16T00:01:00", 0.2, 1.1))

    def _seed_finished_job(self, job_id, *, strategy_id):
        from app.backtest.services.runner import (
            update_job_index, write_job_index, write_job_meta, write_status)
        job_dir = self.base_dir / "runs" / "2026-12-15" / job_id
        job_dir.mkdir(parents=True, exist_ok=True)
        write_job_index(job_id, job_dir)
        write_status(job_dir, "FINISHED")
        write_job_meta(job_dir, strategy_id=strategy_id,
                       start_date="2026-02-01", end_date="2026-04-30",
                       cash=1000000, benchmark="000905.XSHG",
                       frequency="1d", code_sha256="deadbeef")
        update_job_index(job_id, created_at="2026-12-15T08:00:00")
        (job_dir / "extracted.json").write_text(json.dumps(
            {"summary": {"total_returns": 0.35, "sharpe": 1.4},
             "equity": {"dates": [], "nav": [], "benchmark_nav": []},
             "trades": []}, ensure_ascii=False), encoding="utf-8")

    def test_batch_run_not_double_counted_in_report_library(self):
        self._seed_batch_run_with_job("run-dupe-1", "jobdupe-lib",
                                      strategy_id="s-dujuxian")
        # batch 链 job 影子条目（job_id 命中 batch_runs）——runner 校验过
        # 不了斜杠 label，此处 strategy_id 形态不影响去重判定（只看 job_id）
        self._seed_finished_job("jobdupe-lib", strategy_id="s-dujuxian")
        # 对照组：纯 job（不在 batch_runs）照常入报告库
        self._seed_finished_job("job-pure-lib", strategy_id="s-pure")
        from app.report.aggregate import list_reports
        items, total = list_reports({"limit": 50, "offset": 0})
        keys = [i["report_key"] for i in items]
        self.assertIn("batch:run-dupe-1", keys)
        # 双计修复：job 源不再重复计入 batch 链 run
        self.assertNotIn("job:jobdupe-lib", keys)
        self.assertIn("job:job-pure-lib", keys)
        self.assertEqual(total, 2)


if __name__ == "__main__":
    unittest.main()
