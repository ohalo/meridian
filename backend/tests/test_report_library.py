# -*- coding: utf-8 -*-
"""计划 D T4：报告库列表页（app/report/aggregate.py + GET /api/reports）。

三源聚合 list_reports(params)：batch success/no_trade run（行指标列胶囊）+
job FINISHED（runs_index + extracted summary）+ paper running/paused 账户
（最新 equity 行 return_pct）→ 统一 schema（report_key/source/name/
strategy_name/status/metrics/period/created_at），created_at 倒序合并 +
source/q 过滤 + limit/offset 分页。

纯聚合层不 import flask（聚合测试全程无 app context，env 兜底连库——
test_report_sources 先例的无上下文强化版）；API 层 auth_required + 参数
校验（非法 source/非数字 limit → 400）+ 与段点共存回归。
"""
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt
from flask import Flask

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

ENV_KEYS = ("BACKTEST_BASE_DIR", "BACKTEST_PAPER_DB_PATH",
            "BACKTEST_BATCH_DB_PATH", "DB_TYPE")

# job summary 用 rqalpha 提取复数键 total_returns（聚合层归一 total_return）
_JOB_SUMMARY = {"total_returns": 0.35, "sharpe": 1.4,
                "start_date": "2026-02-01", "end_date": "2026-04-30"}


class _SeedMixin:
    """tmp base_dir + env 精确存档恢复（test_report_sources._Base 先例）+
    三源种子（聚合测试不推 Flask ctx，种子走显式 config_dict）。"""

    def _env_setup(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.base_dir = Path(self._tmp.name)
        self._old_env = {k: os.environ.get(k) for k in ENV_KEYS}
        os.environ["BACKTEST_BASE_DIR"] = str(self.base_dir)
        os.environ["BACKTEST_PAPER_DB_PATH"] = str(self.base_dir / "paper.sqlite3")
        os.environ["BACKTEST_BATCH_DB_PATH"] = str(self.base_dir / "batch.sqlite3")
        os.environ["DB_TYPE"] = "sqlite"

    def _env_teardown(self):
        for k, v in self._old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self._tmp.cleanup()

    def _cfg(self, name="batch"):
        path = (self.base_dir / "batch.sqlite3" if name == "batch"
                else self.base_dir / "paper.sqlite3")
        return {"db_type": "sqlite", "sqlite_path": str(path)}

    # ---------- batch ----------

    def _seed_batch_run(self, run_id="run-lib-1", *, status="success",
                        total_return=0.2, sharpe=1.1,
                        # 跨日种子：started(12-14) 与 finished(12-16) 不同天——
                        # created_at 回退链若反转（started 优先）立刻可辨（审查顺手1）。
                        started_at="2026-12-14T23:30:00",
                        finished_at="2026-12-16T00:01:00",
                        strategy_id="s-dujuxian", with_strategy_row=True):
        """batch_runs 行（+ 可选 batch_strategies 语料行供名称 JOIN）。"""
        from app.batch.db import batch_transaction
        with batch_transaction(db_config_dict=self._cfg()):
            pass
        if with_strategy_row:
            with batch_transaction(db_config_dict=self._cfg()) as db:
                db.replace_into(
                    "batch_strategies",
                    ["id", "source_path", "folder", "name", "ext",
                     "classification", "scanned_at", "updated_at"],
                    (strategy_id, f"/tmp/corpus/{strategy_id}.py", "",
                     "双均线策略", "py", "runnable",
                     "2026-12-16T00:00:00", "2026-12-16T00:00:00"))
        cols = ["id", "strategy_id", "run_dir", "status",
                "start_date", "end_date", "benchmark",
                "total_return", "sharpe", "started_at", "finished_at"]
        with batch_transaction(db_config_dict=self._cfg()) as db:
            db.replace_into(
                "batch_runs", cols,
                (run_id, strategy_id, None, status,
                 "2026-01-01", "2026-03-31", "000300.XSHG",
                 total_return, sharpe, started_at, finished_at))

    # ---------- job ----------

    def _seed_job(self, job_id="joblib0001", *, status="FINISHED",
                  strategy_id="strat-ws-1",
                  start_date="2026-02-01", end_date="2026-04-30",
                  with_extracted=True, created_at="2026-12-15T08:00:00"):
        """runs/<date>/<job_id> + runs_index + job_meta +（可选）extracted；
        index created_at 显式钉定（排序断言不依赖墙钟）。"""
        from app.backtest.services.runner import (update_job_index,
                                                  write_job_index,
                                                  write_job_meta,
                                                  write_status)
        job_dir = self.base_dir / "runs" / "2026-12-15" / job_id
        job_dir.mkdir(parents=True, exist_ok=True)
        write_job_index(job_id, job_dir)
        write_status(job_dir, status)
        write_job_meta(job_dir, strategy_id=strategy_id,
                       start_date=start_date, end_date=end_date,
                       cash=1000000, benchmark="000905.XSHG",
                       frequency="1d", code_sha256="deadbeef")
        update_job_index(job_id, created_at=created_at)
        if with_extracted:
            (job_dir / "extracted.json").write_text(json.dumps(
                {"summary": _JOB_SUMMARY,
                 "equity": {"dates": [], "nav": [], "benchmark_nav": []},
                 "trades": []}, ensure_ascii=False), encoding="utf-8")
        return job_dir

    def _seed_registry(self, *, ref_type="workspace_file", ref_id="strat-ws-1",
                       registry_id=None, name="网格策略"):
        """strategies 统一登记表行（batch 库）。"""
        from app.batch.db import batch_transaction
        cols = ["id", "name", "source", "engine", "ref_type", "ref_id",
                "created_at", "updated_at"]
        with batch_transaction(db_config_dict=self._cfg()) as db:
            db.replace_into(
                "strategies", cols,
                (registry_id or f"reg-{ref_id}", name, "agent", "rqalpha",
                 ref_type, ref_id,
                 "2026-12-15T08:00:00", "2026-12-15T08:00:00"))

    # ---------- paper ----------

    def _seed_paper(self, account_id="acct-lib-1", *, name="测试账户",
                    status="running", strategy_uuid=None,
                    strategy_id="strat-p-1",
                    created_at="2026-12-14T09:00:00", equity_rows=None):
        """paper_accounts（+ 默认两行 equity，最新行 return_pct=0.02）。"""
        from app.database import get_db_connection
        from app.paper.db import init_paper_database
        rows = equity_rows if equity_rows is not None else [
            ("2026-12-14", 500000.0, 500000.0, 1000000.0, 0.0, None),
            ("2026-12-15", 400000.0, 620000.0, 1020000.0, 0.02, None),
        ]
        with get_db_connection(config_dict=self._cfg("paper")) as db:
            init_paper_database(db)
            db.execute(
                """INSERT INTO paper_accounts
                   (id, name, strategy_id, strategy_uuid, initial_capital,
                    cash, start_date, last_trade_date, status,
                    created_at, updated_at)
                   VALUES (?, ?, ?, ?, 1000000, 300000, ?, ?, ?, ?, ?)""",
                (account_id, name, strategy_id, strategy_uuid,
                 "2026-12-14", "2026-12-15", status, created_at,
                 created_at))
            for (td, cash, mv, tv, rp, bc) in rows:
                db.execute(
                    """INSERT INTO paper_equity
                       (account_id, trade_date, cash, market_value,
                        total_value, return_pct, benchmark_close)
                       VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    (account_id, td, cash, mv, tv, rp, bc))


def _list(params):
    from app.report.aggregate import list_reports
    return list_reports(params)


class ReportLibraryTest(_SeedMixin, unittest.TestCase):
    """标准三源种子：batch(12-16) > job(12-15) > paper(12-14)。"""

    def setUp(self):
        self._env_setup()
        self._seed_batch_run("run-lib-1")
        self._seed_job("joblib0001")
        self._seed_paper("acct-lib-1")

    def tearDown(self):
        self._env_teardown()

    def test_aggregate_sort_filter_paginate(self):
        # 造 1 batch run（success, total_return=0.2, sharpe=1.1）、
        # 1 完成 job、1 paper 账户（有 equity）→
        from app.report.aggregate import list_reports
        items, total = list_reports({"source": None, "q": None,
                                     "limit": 10, "offset": 0})
        self.assertEqual(total, 3)
        # created_at 倒序；source 过滤生效；q 匹配名称
        items2, _ = list_reports({"source": "batch", "q": None,
                                  "limit": 10, "offset": 0})
        self.assertEqual(len(items2), 1)
        # 统一 schema
        for key in ("report_key", "source", "name", "strategy_name",
                    "status", "metrics", "created_at"):
            self.assertIn(key, items[0])

    def test_created_at_desc_order(self):
        items, total = _list({"limit": 10, "offset": 0})
        self.assertEqual(total, 3)
        # batch created_at=finished(12-16) > job created(12-15) > paper created(12-14)
        self.assertEqual([i["source"] for i in items],
                         ["batch", "job", "paper"])
        dates = [i["created_at"] for i in items]
        self.assertEqual(dates, sorted(dates, reverse=True))

    def test_batch_created_at_takes_finished_side(self):
        # 顺手1：种子跨日（started 12-14T23:30 / finished 12-16T00:01）——
        # created_at 取 finished 侧；回退链反转（started 优先）时本用例与
        # test_created_at_desc_order（batch 会掉到 job 之后）同时变红。
        items, _ = _list({"limit": 10, "offset": 0})
        by = {i["report_key"]: i for i in items}
        self.assertEqual(by["batch:run-lib-1"]["created_at"],
                         "2026-12-16T00:01:00")

    def test_report_key_and_period(self):
        items, _ = _list({"limit": 10, "offset": 0})
        self.assertEqual({i["report_key"] for i in items},
                         {"batch:run-lib-1", "job:joblib0001",
                          "paper:acct-lib-1"})
        by = {i["report_key"]: i for i in items}
        self.assertEqual(by["batch:run-lib-1"]["period"],
                         ["2026-01-01", "2026-03-31"])
        self.assertEqual(by["job:joblib0001"]["period"],
                         ["2026-02-01", "2026-04-30"])
        self.assertEqual(by["paper:acct-lib-1"]["period"],
                         ["2026-12-14", "2026-12-15"])

    def test_metrics_capsules(self):
        items, _ = _list({"limit": 10, "offset": 0})
        by = {i["report_key"]: i for i in items}
        # batch = run 行指标列（行值优先口径，勿重算）
        self.assertAlmostEqual(by["batch:run-lib-1"]["metrics"]["total_return"], 0.2)
        self.assertAlmostEqual(by["batch:run-lib-1"]["metrics"]["sharpe"], 1.1)
        # job = summary 复数键 total_returns 归一 total_return
        self.assertAlmostEqual(by["job:joblib0001"]["metrics"]["total_return"], 0.35)
        self.assertAlmostEqual(by["job:joblib0001"]["metrics"]["sharpe"], 1.4)
        # paper = 最新 equity 行 return_pct（12-15 行 0.02，非 12-14 行 0.0）
        self.assertAlmostEqual(by["paper:acct-lib-1"]["metrics"]["return_pct"], 0.02)

    def test_source_filter_each(self):
        for source, key in (("batch", "batch:run-lib-1"),
                            ("job", "job:joblib0001"),
                            ("paper", "paper:acct-lib-1")):
            items, total = _list({"source": source, "limit": 10, "offset": 0})
            self.assertEqual(total, 1, source)
            self.assertEqual(items[0]["report_key"], key)

    def test_unknown_source_empty(self):
        items, total = _list({"source": "weird", "limit": 10, "offset": 0})
        self.assertEqual((items, total), ([], 0))

    def test_strategy_names_via_registry(self):
        # job → workspace_file 登记反查；paper → id=strategy_uuid 反查
        self._seed_registry(ref_type="workspace_file", ref_id="strat-ws-1",
                            name="网格策略")
        self._seed_registry(ref_type="workspace_file", ref_id="unused",
                            registry_id="reg-uuid-1", name="动量选股")
        self._seed_paper("acct-reg-1", strategy_uuid="reg-uuid-1")
        items, _ = _list({"limit": 10, "offset": 0})
        by = {i["report_key"]: i for i in items}
        self.assertEqual(by["job:joblib0001"]["strategy_name"], "网格策略")
        self.assertEqual(by["job:joblib0001"]["name"], "网格策略")
        self.assertEqual(by["paper:acct-reg-1"]["strategy_name"], "动量选股")
        # 无登记行 → paper 回退链 uuid → strategy_id（本账户 uuid 空）
        self.assertEqual(by["paper:acct-lib-1"]["strategy_name"], "strat-p-1")
        # job 无登记行 → 回退 strategy_id 本身，不造名
        self._seed_job("jobnoreg01", strategy_id="strat-x-9")
        items, _ = _list({"source": "job", "limit": 10, "offset": 0})
        by = {i["report_key"]: i for i in items}
        self.assertEqual(by["job:jobnoreg01"]["strategy_name"], "strat-x-9")
        self.assertEqual(by["job:jobnoreg01"]["name"], "strat-x-9")

    def test_q_matches_name_and_strategy(self):
        self._seed_registry(ref_type="workspace_file", ref_id="strat-ws-1",
                            name="网格策略")
        items, total = _list({"q": "双均线", "limit": 10, "offset": 0})
        self.assertEqual(total, 1)
        self.assertEqual(items[0]["source"], "batch")
        items, total = _list({"q": "网格", "limit": 10, "offset": 0})
        self.assertEqual(total, 1)
        self.assertEqual(items[0]["report_key"], "job:joblib0001")
        items, total = _list({"q": "测试账户", "limit": 10, "offset": 0})
        self.assertEqual(total, 1)
        self.assertEqual(items[0]["report_key"], "paper:acct-lib-1")
        items, total = _list({"q": "不存在关键词", "limit": 10, "offset": 0})
        self.assertEqual((items, total), ([], 0))

    def test_q_matches_paper_strategy_name_only(self):
        # paper 登记策略名参与 q（账户名不含关键词）——strategy_name
        # 独立于 name 的匹配牙齿（job 的 name 镜像策略名，测不出该缝）
        self._seed_registry(ref_type="workspace_file", ref_id="unused-q",
                            registry_id="reg-q-1", name="动量选股")
        self._seed_paper("acct-q-1", name="稳健实盘", strategy_uuid="reg-q-1")
        items, total = _list({"q": "动量", "limit": 10, "offset": 0})
        self.assertEqual(total, 1)
        self.assertEqual(items[0]["report_key"], "paper:acct-q-1")
        self.assertEqual(items[0]["name"], "稳健实盘")

    def test_q_empty_string_no_filter(self):
        items, total = _list({"q": "", "limit": 10, "offset": 0})
        self.assertEqual(total, 3)
        self.assertEqual(len(items), 3)

    def test_q_case_insensitive(self):
        self._seed_job("jobcase0001", strategy_id="Grid_Strategy")
        items, total = _list({"q": "grid_strategy", "limit": 10, "offset": 0})
        self.assertEqual(total, 1)
        self.assertEqual(items[0]["report_key"], "job:jobcase0001")

    def test_offset_beyond_total(self):
        items, total = _list({"limit": 10, "offset": 99})
        self.assertEqual(items, [])
        self.assertEqual(total, 3)

    def test_pagination_windows(self):
        page1, total = _list({"limit": 2, "offset": 0})
        page2, _ = _list({"limit": 2, "offset": 2})
        self.assertEqual(total, 3)
        self.assertEqual([i["report_key"] for i in page1],
                         ["batch:run-lib-1", "job:joblib0001"])
        self.assertEqual([i["report_key"] for i in page2],
                         ["paper:acct-lib-1"])

    def test_limit_clamped_to_max_100(self):
        from app.batch.db import batch_transaction
        cols = ["id", "strategy_id", "run_dir", "status",
                "start_date", "end_date", "benchmark",
                "total_return", "sharpe", "started_at", "finished_at"]
        with batch_transaction(db_config_dict=self._cfg()):
            pass
        with batch_transaction(db_config_dict=self._cfg()) as db:
            for i in range(120):
                db.replace_into(
                    "batch_runs", cols,
                    (f"run-many-{i:03d}", "s-x", None, "success",
                     "2026-01-01", "2026-03-31", "000300.XSHG",
                     0.1, 1.0, "2026-12-16T00:00:00", "2026-12-16T00:01:00"))
        items, total = _list({"limit": 500, "offset": 0})
        self.assertEqual(total, 123)  # 120 batch + job + paper
        self.assertEqual(len(items), 100)  # 钳制上限

    def test_limit_below_one_clamped(self):
        items, total = _list({"limit": 0, "offset": -5})
        self.assertEqual(total, 3)
        self.assertEqual(len(items), 1)

    def test_batch_failed_and_running_excluded(self):
        self._seed_batch_run("run-failed", status="failed",
                             total_return=None, sharpe=None)
        self._seed_batch_run("run-running", status="running")
        self._seed_batch_run("run-notrade", status="no_trade",
                             total_return=None, sharpe=None)
        items, total = _list({"limit": 10, "offset": 0})
        keys = {i["report_key"] for i in items}
        self.assertIn("batch:run-notrade", keys)  # no_trade 计入
        self.assertNotIn("batch:run-failed", keys)
        self.assertNotIn("batch:run-running", keys)
        self.assertEqual(total, 4)
        by = {i["report_key"]: i for i in items}
        # 指标列 NULL → metrics 值 None，不崩
        self.assertIsNone(by["batch:run-notrade"]["metrics"]["total_return"])

    def test_job_only_finished(self):
        self._seed_job("jobrunning1", status="RUNNING")
        self._seed_job("jobfailed01", status="FAILED")
        items, total = _list({"source": "job", "limit": 10, "offset": 0})
        self.assertEqual(total, 1)
        self.assertEqual(items[0]["report_key"], "job:joblib0001")
        self.assertEqual(items[0]["status"], "FINISHED")

    def test_paper_paused_included(self):
        self._seed_paper("acct-paused", name="暂停账户", status="paused",
                         equity_rows=[])
        items, total = _list({"source": "paper", "limit": 10, "offset": 0})
        self.assertEqual(total, 2)
        by = {i["report_key"]: i for i in items}
        self.assertEqual(by["paper:acct-paused"]["status"], "paused")
        # 无 equity 行 → return_pct None，不崩
        self.assertIsNone(by["paper:acct-paused"]["metrics"]["return_pct"])

    def test_job_missing_extracted_metrics_null(self):
        self._seed_job("jobnosum01", with_extracted=False)
        items, total = _list({"source": "job", "limit": 10, "offset": 0})
        self.assertEqual(total, 2)
        by = {i["report_key"]: i for i in items}
        metrics = by["job:jobnosum01"]["metrics"]
        self.assertIsNone(metrics["total_return"])
        self.assertIsNone(metrics["sharpe"])


class _DegradeBase(_SeedMixin, unittest.TestCase):
    """单源库未初始化（旧库/功能未启动）定向降级：该源空，其它源正常。"""

    def tearDown(self):
        self._env_teardown()


class ReportLibraryMissingPaperTest(_DegradeBase):
    def setUp(self):
        self._env_setup()
        self._seed_batch_run("run-lib-1")
        # paper 库文件不建、runs_index 不建

    def test_paper_tables_missing_degrade(self):
        items, total = _list({"limit": 10, "offset": 0})
        self.assertEqual(total, 1)
        self.assertEqual(items[0]["source"], "batch")


class ReportLibraryMissingBatchTest(_DegradeBase):
    """batch 库缺失下的名称链路。

    注意：种 strategy_uuid=None 的账户**不会**顺带初始化 batch 库——
    _seed_paper 的 init_paper_database 先于 INSERT 执行，迁移回填
    （_backfill_paper_strategy_uuid）此刻查无待回填行，直接返回不开
    batch 连接（2026-12-17 实证）。种预设 uuid 账户的真实目的：让
    _registry_ref 非空 → 名称反查真向 batch 库发查询，命中缺表降级路。
    """

    def setUp(self):
        self._env_setup()
        self._seed_paper("acct-uuid-1", strategy_uuid="reg-miss-1")

    def test_registry_lookup_missing_table_degrades(self):
        # refs 非空 → 反查真发出 → batch 库缺表 → 缺表降级 →
        # 名称回退链保持 strategy_uuid
        with self.assertLogs("app.report.aggregate", level="WARNING") as cm:
            items, total = _list({"limit": 10, "offset": 0})
        self.assertEqual(total, 1)
        self.assertEqual(items[0]["source"], "paper")
        self.assertEqual(items[0]["strategy_name"], "reg-miss-1")
        self.assertTrue(any("strategies 登记表缺失" in m for m in cm.output),
                        cm.output)

    def test_registry_ref_empty_keeps_strategy_id(self):
        # uuid=None 账户自身 ref 不入 refs → 名称回退链保持 strategy_id。
        # 机制澄清（2026-12-17 实证）：本场景并非「refs 全空不发查询」——
        # setUp 的预设 uuid 账户使 refs 非空，反查照发；batch 库文件不存在，
        # sqlite 连接建出**空库文件（无表）**→ 命中缺表 → 降级路（warning
        # 「strategies 登记表缺失」），并非「空 strategies 表 0 命中」。
        # 种子本身不初始化 batch 库（init 先于 INSERT，回填查无行）。
        self._seed_paper("acct-lib-1")
        items, total = _list({"limit": 10, "offset": 0})
        by = {i["report_key"]: i for i in items}
        self.assertEqual(total, 2)
        self.assertEqual(by["paper:acct-lib-1"]["strategy_name"], "strat-p-1")
        self.assertEqual(by["paper:acct-uuid-1"]["strategy_name"], "reg-miss-1")


class ReportLibraryApiTest(_SeedMixin, unittest.TestCase):
    """GET /api/reports：auth + 参数校验 + 与段点共存（test_report_ohlcv
    ._ApiTestBase 先例同式）。"""

    def setUp(self):
        self._env_setup()
        from app.api.report_api import bp_report
        self.app = Flask(__name__)
        self.app.config.update(
            SECRET_KEY="test-secret",
            TESTING=True,
            # 本基座钉"无 token → 401"语义：显式打开鉴权开关
            # （生产默认 AUTH_ENABLED=false 免登录）
            AUTH_ENABLED=True,
            DB_TYPE="sqlite",
            BACKTEST_BASE_DIR=str(self.base_dir),
        )
        self.app.register_blueprint(bp_report)
        self.client = self.app.test_client()
        self._seed_batch_run("run-lib-1")
        self._seed_paper("acct-lib-1")

    def tearDown(self):
        self._env_teardown()

    def _auth_headers(self) -> dict:
        token = jwt.encode(
            {"user_id": 1, "is_admin": True,
             "exp": datetime.now(timezone.utc) + timedelta(hours=1)},
            self.app.config["SECRET_KEY"], algorithm="HS256")
        return {"Authorization": token}

    def test_requires_auth(self):
        resp = self.client.get("/api/reports")
        self.assertEqual(resp.status_code, 401)
        self.assertEqual(resp.get_json()["error"]["code"], "UNAUTHORIZED")

    def test_list_contract(self):
        resp = self.client.get("/api/reports", headers=self._auth_headers())
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertTrue(data["ok"])
        self.assertEqual(set(data),
                         {"ok", "items", "total", "limit", "offset"})
        self.assertEqual(data["total"], 2)  # batch + paper
        self.assertEqual(data["limit"], 20)  # 缺省 DEFAULT_LIMIT
        self.assertEqual(data["offset"], 0)
        self.assertEqual(len(data["items"]), 2)
        for item in data["items"]:
            for key in ("report_key", "source", "name", "strategy_name",
                        "status", "metrics", "created_at"):
                self.assertIn(key, item)

    def test_source_and_q_params(self):
        resp = self.client.get("/api/reports?source=batch&q=双均线",
                               headers=self._auth_headers())
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertEqual(data["total"], 1)
        self.assertEqual(data["items"][0]["report_key"], "batch:run-lib-1")

    def test_invalid_source_400(self):
        resp = self.client.get("/api/reports?source=weird",
                               headers=self._auth_headers())
        self.assertEqual(resp.status_code, 400)
        self.assertFalse(resp.get_json()["ok"])

    def test_empty_source_means_all(self):
        resp = self.client.get("/api/reports?source=",
                               headers=self._auth_headers())
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json()["total"], 2)

    def test_bad_limit_and_offset_400(self):
        for qs in ("limit=abc", "offset=xyz"):
            resp = self.client.get(f"/api/reports?{qs}",
                                   headers=self._auth_headers())
            self.assertEqual(resp.status_code, 400, qs)
            self.assertFalse(resp.get_json()["ok"])

    def test_limit_clamped_echo(self):
        resp = self.client.get("/api/reports?limit=500&offset=-3",
                               headers=self._auth_headers())
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertEqual(data["limit"], 100)
        self.assertEqual(data["offset"], 0)

    def test_segment_endpoints_unaffected(self):
        # 共存回归：根路径列表路由不吞段点（attribution 200 / 未知源 404）
        resp = self.client.get("/api/reports/batch/run-lib-1/attribution",
                               headers=self._auth_headers())
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.get_json()["ok"])
        resp = self.client.get("/api/reports/weird/x/ohlcv",
                               headers=self._auth_headers())
        self.assertEqual(resp.status_code, 404)
        self.assertFalse(resp.get_json()["ok"])


if __name__ == "__main__":
    unittest.main()