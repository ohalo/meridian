# -*- coding: utf-8 -*-
"""运行卡片（/api/reports/<source>/<id>/card，计划 D T2）。

build_run_card 纯函数（fixture 无 I/O）+ collect 组装层（DB/文件读取）
+ API 面三态（401 / LookupError→404 / 200 {"ok": true, "card": ...}）。
"""
import hashlib
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import jwt
from flask import Flask

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class RunCardTest(unittest.TestCase):
    def test_batch_card_fields(self):
        # batch_runs 行 + 登记表行（workspace 或 batch）+ strategy_versions 可用时：
        from app.report.run_card import build_run_card
        card = build_run_card(source="batch", run={
            "status": "success", "start_date": "2026-01-01",
            "end_date": "2026-12-11", "benchmark": "000300.XSHG",
            "cash": 1000000, "run_seconds": 3.2, "strategy_id": "s1",
            "error_message": None}, registry_row={
            "name": "mom", "engine": "jq", "source": "scanned",
            "ref_type": "batch_strategy", "ref_id": "s1"},
            source_sha256="ab" * 32, warnings=["get_concept 未支持（已记录）"])
        self.assertEqual(card["run"]["status"], "success")
        self.assertEqual(card["reproducibility"]["strategy_sha256"], "ab" * 32)
        self.assertEqual(card["warnings"], ["get_concept 未支持（已记录）"])


class RunCardGroupTest(unittest.TestCase):
    """分组契约：run 六键 / strategy 降级 / reproducibility note / artifacts。"""

    RUN = {"status": "success", "start_date": "2026-01-01",
           "end_date": "2026-12-11", "benchmark": "000300.XSHG",
           "cash": 1000000, "run_seconds": 3.2, "strategy_id": "s1",
           "error_message": None}
    REGISTRY = {"name": "mom", "engine": "jq", "source": "scanned",
                "ref_type": "batch_strategy", "ref_id": "s1"}

    def _card(self, **overrides):
        from app.report.run_card import build_run_card
        kwargs = {"source": "batch", "run": self.RUN,
                  "registry_row": self.REGISTRY,
                  "source_sha256": "cd" * 32, "warnings": []}
        kwargs.update(overrides)
        return build_run_card(**kwargs)

    def test_run_group_six_keys(self):
        run = self._card()["run"]
        self.assertEqual(run["source"], "batch")
        self.assertEqual(run["period"], ["2026-01-01", "2026-12-11"])
        self.assertEqual(run["benchmark"], "000300.XSHG")
        self.assertEqual(run["cash"], 1000000)
        self.assertEqual(run["run_seconds"], 3.2)

    def test_strategy_group_from_registry(self):
        strat = self._card()["strategy"]
        self.assertEqual(strat["name"], "mom")
        self.assertEqual(strat["engine"], "jq")
        self.assertEqual(strat["origin"], "scanned")
        self.assertNotIn("note", strat)

    def test_registry_missing_degrades_strategy_group(self):
        strat = self._card(registry_row=None)["strategy"]
        self.assertIsNone(strat["name"])
        self.assertIsNone(strat["engine"])
        self.assertIsNone(strat["origin"])
        self.assertIsInstance(strat.get("note"), str)
        self.assertTrue(strat["note"].strip())

    def test_sha_missing_adds_note_not_crash(self):
        repro = self._card(source_sha256=None)["reproducibility"]
        self.assertIsNone(repro["strategy_sha256"])
        self.assertIsInstance(repro.get("note"), str)
        self.assertTrue(repro["note"].strip())
        self.assertEqual(repro["bundle"], "月度包（见数据管理）")

    def test_artifacts_list_passthrough(self):
        card = self._card(artifacts=["equity", "summary", "trades"])
        self.assertEqual(card["artifacts"], ["equity", "summary", "trades"])
        self.assertEqual(self._card()["artifacts"], [])

    def test_paper_source_mapping(self):
        # paper：run 组由 paper_accounts/最新 equity 映射（collect 组装后传入）
        from app.report.run_card import build_run_card
        card = build_run_card(
            source="paper", run={
                "status": "running", "start_date": "2026-12-10",
                "end_date": "2026-12-12", "benchmark": "000300.XSHG",
                "cash": 300000.0, "run_seconds": None,
                "strategy_id": "u1", "error_message": None},
            registry_row=None, source_sha256=None, warnings=[])
        self.assertEqual(card["run"]["source"], "paper")
        self.assertEqual(card["run"]["status"], "running")
        self.assertEqual(card["run"]["period"], ["2026-12-10", "2026-12-12"])
        self.assertIsNone(card["run"]["run_seconds"])
        self.assertTrue(str(card["strategy"].get("note") or "").strip())

    def test_card_finite_no_nan_leak(self):
        card = self._card(run={**self.RUN, "run_seconds": float("nan"),
                               "cash": float("inf")})
        blob = json.dumps(card)
        self.assertNotIn("NaN", blob)
        self.assertNotIn("Infinity", blob)


class ScanWarningsTest(unittest.TestCase):
    """batch warnings 来源：batch_strategies.reasons/features JSON 解析。"""

    def test_reasons_json_list_parsed(self):
        from app.report.run_card import _scan_warnings
        out = _scan_warnings('["jqlib 因子库（Alpha191 等）不支持"]',
                             '{"strip_warning": false}')
        self.assertEqual(out, ["jqlib 因子库（Alpha191 等）不支持"])

    def test_strip_warning_feature_added(self):
        from app.report.run_card import _scan_warnings
        out = _scan_warnings("[]", '{"strip_warning": true}')
        self.assertTrue(any("文章头尾" in w for w in out))

    def test_broken_json_rows_skipped_not_crash(self):
        from app.report.run_card import _scan_warnings
        self.assertEqual(_scan_warnings("{oops", "[1,"), [])
        self.assertEqual(_scan_warnings(None, None), [])
        # 坏 reasons + 好 features → 只丢坏的一侧
        out = _scan_warnings("{oops", '{"strip_warning": true}')
        self.assertEqual(len(out), 1)


class Sha256FileTest(unittest.TestCase):
    def test_workspace_file_sha_matches_hashlib(self):
        from app.report.run_card import sha256_file
        with tempfile.TemporaryDirectory() as tmp:
            raw = b"def initialize(context):\n    pass\n"
            path = Path(tmp) / "foo.py"
            path.write_bytes(raw)
            self.assertEqual(sha256_file(path),
                             hashlib.sha256(raw).hexdigest())

    def test_missing_file_returns_none(self):
        from app.report.run_card import sha256_file
        self.assertIsNone(sha256_file(Path("/nonexistent/xyz.py")))


class _Base(unittest.TestCase):
    """tmp base_dir + batch/paper sqlite + env 精确存档恢复
    （test_report_sources._Base / test_validation._ApiTestBase 先例）。"""

    ENV_KEYS = ("BACKTEST_BASE_DIR", "BACKTEST_PAPER_DB_PATH",
                "BACKTEST_BATCH_DB_PATH", "DB_TYPE")

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.base_dir = Path(self._tmp.name)
        self._old_env = {k: os.environ.get(k) for k in self.ENV_KEYS}
        os.environ["BACKTEST_BASE_DIR"] = str(self.base_dir)
        os.environ["BACKTEST_PAPER_DB_PATH"] = str(self.base_dir / "paper.sqlite3")
        os.environ["BACKTEST_BATCH_DB_PATH"] = str(self.base_dir / "batch.sqlite3")
        os.environ["DB_TYPE"] = "sqlite"
        self.app = Flask(__name__)
        self.app.config.update(DB_TYPE="sqlite",
                               BACKTEST_BASE_DIR=str(self.base_dir),
                               TESTING=True)
        self.app_ctx = self.app.app_context()
        self.app_ctx.push()

    def tearDown(self):
        self.app_ctx.pop()
        for k, v in self._old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self._tmp.cleanup()

    def _cfg(self) -> dict:
        return {"db_type": "sqlite",
                "sqlite_path": str(self.base_dir / "batch.sqlite3")}

    def _seed_batch_strategy(self, strategy_id="s1", *, name="mom",
                             reasons=None, features=None,
                             source_path=None, active_version=0):
        from app.batch.db import batch_transaction
        from app.batch.registry import upsert_registry
        src = source_path or str(self.base_dir / f"{strategy_id}.txt")
        Path(src).write_text("def initialize(context):\n    pass\n",
                             encoding="utf-8")
        with batch_transaction(db_config_dict=self._cfg()) as db:
            db.execute(
                """INSERT OR REPLACE INTO batch_strategies
                   (id, source_path, folder, name, ext, classification,
                    reasons, features, scanned_at, updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (strategy_id, src, "corpus", name, ".py", "runnable",
                 json.dumps(reasons if reasons is not None else [],
                            ensure_ascii=False),
                 json.dumps(features if features is not None else {},
                            ensure_ascii=False),
                 "2026-12-17T00:00:00", "2026-12-17T00:00:00"))
            db.execute("UPDATE batch_strategies SET active_version = ?"
                       " WHERE id = ?", (active_version, strategy_id))
            upsert_registry(db, name=name, source="scanned", engine="jq",
                            ref_type="batch_strategy", ref_id=strategy_id)

    def _seed_batch_run(self, run_id="run-1", *, strategy_id="s1",
                        run_dir=None, extracted=None, status="success",
                        error_message=None):
        from app.batch.db import batch_transaction
        metrics_cols = ["id", "strategy_id", "run_dir", "status",
                        "start_date", "end_date", "benchmark", "cash",
                        "run_seconds", "started_at", "finished_at",
                        "error_message"]
        with batch_transaction(db_config_dict=self._cfg()) as db:
            db.replace_into(
                "batch_runs", metrics_cols,
                (run_id, strategy_id, str(run_dir) if run_dir else None,
                 status, "2026-01-01", "2026-06-30", "000300.XSHG",
                 1000000.0, 3.2, "2026-12-17T00:00:00",
                 "2026-12-17T00:01:00", error_message))
        if extracted is not None:
            run_dir.mkdir(parents=True, exist_ok=True)
            (run_dir / "extracted.json").write_text(
                json.dumps(extracted, ensure_ascii=False), encoding="utf-8")

    def _seed_version(self, strategy_id="s1", version=1):
        """版本行 sha256 故意 ≠ 文件字节 sha——牙齿：「命中取行」语义
        （行值优先），文件现算回退路径不得覆盖行值。"""
        from app.batch.db import batch_transaction
        vpath = self.base_dir / f"{strategy_id}_v{version}.py"
        vpath.write_bytes(b"# fixed version\n")
        sha = "ef" * 32
        with batch_transaction(db_config_dict=self._cfg()) as db:
            db.execute(
                """INSERT OR REPLACE INTO strategy_versions
                   (id, strategy_id, version, source_path, sha256, author,
                    change_note, created_at)
                   VALUES (?,?,?,?,?,?,?,?)""",
                (f"v{strategy_id}{version}", strategy_id, version, str(vpath),
                 sha, "agent", "fix", "2026-12-17T00:00:00"))
            db.execute("UPDATE batch_strategies SET active_version = ?"
                       " WHERE id = ?", (version, strategy_id))
        return sha


class CollectBatchTest(_Base):
    def test_missing_run_raises_lookup(self):
        from app.report.run_card import collect_card_input
        with self.assertRaises(LookupError):
            collect_card_input("batch", "run-ghost", db_config_dict=self._cfg())

    def test_full_card_assembly(self):
        from app.report.run_card import build_card
        self._seed_batch_strategy("s1",
                                  reasons=["分钟级数据请求（批量回测为日线频率，无分钟历史数据）"],
                                  features={"strip_warning": True})
        run_dir = self.base_dir / "batch_job_run-1"
        self._seed_batch_run("run-1", run_dir=run_dir,
                             extracted={"summary": {"benchmark": "000300.XSHG"},
                                        "equity": {"dates": [], "nav": []},
                                        "trades": []})
        card = build_card("batch", "run-1", db_config_dict=self._cfg())
        self.assertEqual(card["run"]["status"], "success")
        self.assertEqual(card["strategy"]["name"], "mom")
        self.assertEqual(card["strategy"]["origin"], "scanned")
        # sha：无版本命中 → 语料源文件现算
        expect = hashlib.sha256(
            Path(self.base_dir / "s1.txt").read_bytes()).hexdigest()
        self.assertEqual(card["reproducibility"]["strategy_sha256"], expect)
        self.assertTrue(any("分钟级" in w for w in card["warnings"]))
        self.assertTrue(any("文章头尾" in w for w in card["warnings"]))
        self.assertIn("equity", card["artifacts"])

    def test_version_row_sha_wins(self):
        from app.report.run_card import build_card
        self._seed_batch_strategy("s1")
        self._seed_batch_run("run-1")
        sha = self._seed_version("s1")
        card = build_card("batch", "run-1", db_config_dict=self._cfg())
        self.assertEqual(card["reproducibility"]["strategy_sha256"], sha)

    def test_missing_versions_table_falls_back_to_source_file(self):
        # 审查修批牙齿：active_version>0 且 strategy_versions 表缺失（旧库
        # 未重启）——effective_source_path 裸 fetchone 抛 OperationalError
        # （非 OSError 子类）→ 定向收敛到语料原文件现算，不出异常不 500。
        # 变异红线：删 _is_missing_table_error 收敛分支 → 本例必红。
        import sqlite3
        from app.report.run_card import _strategy_sha256

        class _BrokenVersionsDb:
            def fetchone(self, sql, params):
                if "strategy_versions" in sql:
                    raise sqlite3.OperationalError(
                        "no such table: strategy_versions")
                return None

        raw = b"def initialize(context):\n    pass\n"
        src = self.base_dir / "s1_corpus.txt"
        src.write_bytes(raw)
        sha = _strategy_sha256(
            _BrokenVersionsDb(),
            {"ref_type": "batch_strategy", "ref_id": "s1"},
            {"id": "s1", "source_path": str(src), "active_version": 1})
        self.assertEqual(sha, hashlib.sha256(raw).hexdigest())

    def test_failed_run_traceback_truncated_to_first_line(self):
        # 审查修批：多行 traceback → warnings 仅首行 + 「…」（完整文本
        # 留在 batch_runs.error_message / 日志）
        from app.report.run_card import build_card
        self._seed_batch_strategy("s1")
        self._seed_batch_run(
            "run-failed", status="failed",
            error_message="rqalpha run failed\nTraceback (most recent call last):\n  File x.py")
        card = build_card("batch", "run-failed", db_config_dict=self._cfg())
        fails = [w for w in card["warnings"] if w.startswith("运行失败：")]
        self.assertEqual(len(fails), 1)
        self.assertEqual(fails[0], "运行失败：rqalpha run failed…")
        self.assertNotIn("\n", fails[0])

    def test_first_line_helper_rules(self):
        from app.report.run_card import _first_line
        self.assertEqual(_first_line("a\nb\nc"), "a…")
        self.assertEqual(_first_line("single"), "single")
        self.assertEqual(_first_line(None), "")
        self.assertEqual(_first_line(""), "")

    def test_first_line_length_cap(self):
        # 审查修批：单行摘要长度上限（恰上限原样不动；超限截断 + 「…」；
        # 多行长首行同样受上限约束）。变异红线：删上限分支 → 超限例必红。
        from app.report.run_card import _FIRST_LINE_MAX_CHARS, _first_line
        self.assertEqual(_FIRST_LINE_MAX_CHARS, 200)  # 钉住契约值
        cap = _FIRST_LINE_MAX_CHARS
        self.assertEqual(_first_line("x" * cap), "x" * cap)
        self.assertEqual(_first_line("x" * (cap + 1)), "x" * cap + "…")
        self.assertEqual(_first_line("short"), "short")
        self.assertEqual(_first_line("y" * (cap + 50) + "\nmore"),
                         "y" * cap + "…")

    def test_registry_missing_degrades(self):
        # batch_strategies 有行但登记表行被删（墓碑）→ strategy 组降级不崩
        from app.report.run_card import build_card
        from app.batch.db import batch_transaction
        self._seed_batch_strategy("s1")
        self._seed_batch_run("run-1")
        with batch_transaction(db_config_dict=self._cfg()) as db:
            db.execute("DELETE FROM strategies WHERE ref_id = ?", ("s1",))
        card = build_card("batch", "run-1", db_config_dict=self._cfg())
        self.assertTrue(str(card["strategy"].get("note") or "").strip())
        self.assertIsNone(card["reproducibility"]["strategy_sha256"])
        self.assertTrue(str(card["reproducibility"].get("note") or "").strip())


class CollectPaperTest(_Base):
    def _seed_account(self, account_id="acct-1", *, price_mode="close",
                      strategy_uuid=None):
        from app.database import get_db_connection
        from app.paper.db import init_paper_database
        with get_db_connection("paper") as db:
            init_paper_database(db)
            db.execute(
                """INSERT INTO paper_accounts
                   (id, name, strategy_id, strategy_uuid, initial_capital,
                    cash, start_date, last_trade_date, price_mode, benchmark,
                    status, created_at, updated_at)
                   VALUES (?, '测试账户', 'strat-1', ?, 1000000, 300000,
                           '2026-12-10', '2026-12-12', ?, '000300.XSHG',
                           'running', '2026-12-10T09:00:00',
                           '2026-12-12T15:30:00')""",
                (account_id, strategy_uuid, price_mode))
            db.execute(
                """INSERT INTO paper_equity
                   (account_id, trade_date, cash, market_value, total_value,
                    return_pct, benchmark_close)
                   VALUES (?, '2026-12-12', 300000, 802500, 1102500, 0.1025, 4200)""",
                (account_id,))

    def test_missing_account_raises_lookup(self):
        from app.report.run_card import collect_card_input
        with self.assertRaises(LookupError):
            collect_card_input("paper", "acct-ghost")

    def test_run_fields_and_price_mode_warning(self):
        from app.report.run_card import build_card
        self._seed_account(price_mode="open")
        card = build_card("paper", "acct-1")
        self.assertEqual(card["run"]["status"], "running")
        self.assertEqual(card["run"]["period"], ["2026-12-10", "2026-12-12"])
        self.assertEqual(card["run"]["cash"], 300000.0)
        self.assertIsNone(card["run"]["run_seconds"])
        self.assertTrue(any("开盘价" in w for w in card["warnings"]))

    def test_close_mode_warning_wording(self):
        from app.report.run_card import build_card
        self._seed_account("acct-close")
        card = build_card("paper", "acct-close")
        self.assertTrue(any("收盘价" in w for w in card["warnings"]))

    def test_workspace_strategy_sha_computed(self):
        # strategy_uuid 命中 workspace_file 登记 → 文件现算 sha
        from app.report.run_card import build_card
        from app.batch.db import batch_transaction
        from app.batch.registry import upsert_registry
        raw = b"def initialize(context):\n    pass\n"
        (self.base_dir / "strategies").mkdir(parents=True, exist_ok=True)
        (self.base_dir / "strategies" / "mom.py").write_bytes(raw)
        with batch_transaction(db_config_dict=self._cfg()) as db:
            upsert_registry(db, name="mom", source="created", engine="jq",
                            ref_type="workspace_file", ref_id="mom")
        self._seed_account("acct-ws", strategy_uuid="u-ws")
        # strategy_uuid 即登记表 id——上面 upsert 生成的 id 未知，改按 ref 查
        with batch_transaction(db_config_dict=self._cfg()) as db:
            row = db.fetchone(
                "SELECT id FROM strategies WHERE ref_id = ?", ("mom",))
            acct_uuid = row["id"]
        from app.database import get_db_connection
        with get_db_connection("paper") as db:
            db.execute("UPDATE paper_accounts SET strategy_uuid = ?"
                       " WHERE id = ?", (acct_uuid, "acct-ws"))
        card = build_card("paper", "acct-ws")
        self.assertEqual(card["reproducibility"]["strategy_sha256"],
                         hashlib.sha256(raw).hexdigest())
        self.assertEqual(card["strategy"]["name"], "mom")


class CollectJobTest(_Base):
    def _seed_job(self, job_id="jobrc0001", *, code_sha256="deadbeef"):
        from app.backtest.services.runner import (write_job_index,
                                                  write_job_meta,
                                                  write_status)
        job_dir = self.base_dir / "runs" / "2026-12-17" / job_id
        job_dir.mkdir(parents=True, exist_ok=True)
        write_job_index(job_id, job_dir)
        write_status(job_dir, "FINISHED")
        write_job_meta(job_dir, strategy_id="mom", start_date="2026-02-01",
                       end_date="2026-04-30", cash=1000000,
                       benchmark="000905.XSHG", frequency="1d",
                       code_sha256=code_sha256)
        (job_dir / "extracted.json").write_text(
            json.dumps({"summary": {}, "equity": {"dates": [], "nav": []},
                        "trades": []}), encoding="utf-8")
        return job_dir

    def test_missing_job_raises_lookup(self):
        from app.report.run_card import collect_card_input
        with self.assertRaises(LookupError):
            collect_card_input("job", "job-ghost")

    def test_meta_sha_reused_and_run_mapped(self):
        from app.report.run_card import build_card
        self._seed_job(code_sha256="ab" * 32)
        card = build_card("job", "jobrc0001")
        self.assertEqual(card["reproducibility"]["strategy_sha256"], "ab" * 32)
        self.assertEqual(card["run"]["status"], "FINISHED")
        self.assertEqual(card["run"]["period"], ["2026-02-01", "2026-04-30"])
        self.assertIsNone(card["run"]["run_seconds"])

    def test_empty_meta_sha_falls_back_to_workspace_file(self):
        from app.report.run_card import build_card
        raw = b"def initialize(context):\n    pass\n"
        (self.base_dir / "strategies").mkdir(parents=True, exist_ok=True)
        (self.base_dir / "strategies" / "mom.py").write_bytes(raw)
        self._seed_job("jobrc0002", code_sha256="")
        card = build_card("job", "jobrc0002")
        self.assertEqual(card["reproducibility"]["strategy_sha256"],
                         hashlib.sha256(raw).hexdigest())

    def test_unknown_source_raises_lookup(self):
        from app.report.run_card import collect_card_input
        with self.assertRaises(LookupError):
            collect_card_input("weird", "x")

    def test_failed_job_dict_error_takes_message(self):
        # 审查修批：status.json error 为结构化 dict（write_status 写
        # {code, message}）→ warning 取 message 键，repr 不进卡片。
        # 变异红线：回退链反转/不取 message（str(error) 直用）→ 必红。
        from app.backtest.services.runner import write_status
        from app.report.run_card import build_card
        job_dir = self._seed_job("jobrcfail1")
        write_status(job_dir, "FAILED", error_code="RUNTIME_ERROR",
                     error_message="rqalpha run failed: no bundle")
        card = build_card("job", "jobrcfail1")
        fails = [w for w in card["warnings"] if w.startswith("运行失败：")]
        self.assertEqual(len(fails), 1)
        self.assertEqual(fails[0], "运行失败：rqalpha run failed: no bundle")
        self.assertNotIn("{", fails[0])
        self.assertNotIn("'", fails[0])

    def test_failed_job_dict_error_without_message_falls_back(self):
        # error dict 无 message 键（或缺 message）→ 回退现有 str 行为
        # （整 dict repr 进 warning），截断仍走 _first_line。
        from app.report.run_card import build_card
        job_dir = self._seed_job("jobrcfail2")
        (job_dir / "status.json").write_text(json.dumps(
            {"status": "FAILED", "error": {"code": "X"},
             "updated_at": "2026-12-17T00:00:00"}), encoding="utf-8")
        card = build_card("job", "jobrcfail2")
        fails = [w for w in card["warnings"] if w.startswith("运行失败：")]
        self.assertEqual(len(fails), 1)
        self.assertEqual(fails[0], "运行失败：{'code': 'X'}")

    def test_failed_job_dict_error_empty_message_falls_back(self):
        # 空串 message = falsy → 与缺键同式回退整 dict repr（终审 N1：
        # 钉住回退边界）。变异红线：条件改 `is None` / `is not None`
        # 形态（丢 truthiness 短路）→ 空串不再回退，本例必红。
        from app.report.run_card import build_card
        job_dir = self._seed_job("jobrcfail3")
        (job_dir / "status.json").write_text(json.dumps(
            {"status": "FAILED",
             "error": {"code": "X", "message": ""},
             "updated_at": "2026-12-17T00:00:00"}), encoding="utf-8")
        card = build_card("job", "jobrcfail3")
        fails = [w for w in card["warnings"] if w.startswith("运行失败：")]
        self.assertEqual(len(fails), 1)
        self.assertEqual(fails[0], "运行失败：{'code': 'X', 'message': ''}")


class _ApiBase(unittest.TestCase):
    """Flask + bp_report + jwt（test_validation._ApiTestBase 先例）。"""

    ENV_KEYS = ("BACKTEST_BASE_DIR", "BACKTEST_PAPER_DB_PATH",
                "BACKTEST_BATCH_DB_PATH", "DB_TYPE")

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.base_dir = Path(self._tmp.name)
        self._old_env = {k: os.environ.get(k) for k in self.ENV_KEYS}
        os.environ["BACKTEST_BASE_DIR"] = str(self.base_dir)
        os.environ["BACKTEST_PAPER_DB_PATH"] = str(self.base_dir / "paper.sqlite3")
        os.environ["BACKTEST_BATCH_DB_PATH"] = str(self.base_dir / "batch.sqlite3")
        os.environ["DB_TYPE"] = "sqlite"
        from app.api.report_api import bp_report
        self.app = Flask(__name__)
        self.app.config.update(
            SECRET_KEY="test-secret", TESTING=True, DB_TYPE="sqlite",
            BACKTEST_BASE_DIR=str(self.base_dir),
            # 本基座钉"无 token → 401"语义：显式打开鉴权开关
            # （生产默认 AUTH_ENABLED=false 免登录）
            AUTH_ENABLED=True)
        self.app.register_blueprint(bp_report)
        self.client = self.app.test_client()

    def tearDown(self):
        for k, v in self._old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self._tmp.cleanup()

    def _auth_headers(self) -> dict:
        token = jwt.encode(
            {"user_id": 1, "is_admin": True,
             "exp": datetime.now(timezone.utc) + timedelta(hours=1)},
            self.app.config["SECRET_KEY"], algorithm="HS256")
        return {"Authorization": token}

    def _cfg(self) -> dict:
        return {"db_type": "sqlite",
                "sqlite_path": str(self.base_dir / "batch.sqlite3")}


class RunCardApiTest(_ApiBase):
    URL = "/api/reports/batch/{}/card"

    def test_requires_auth(self):
        resp = self.client.get(self.URL.format("run-1"))
        self.assertEqual(resp.status_code, 401)
        self.assertEqual(resp.get_json()["error"]["code"], "UNAUTHORIZED")

    def test_unknown_run_404(self):
        resp = self.client.get(self.URL.format("run-ghost"),
                               headers=self._auth_headers())
        self.assertEqual(resp.status_code, 404)
        self.assertFalse(resp.get_json()["ok"])

    def test_unknown_source_404(self):
        resp = self.client.get("/api/reports/weird/x/card",
                               headers=self._auth_headers())
        self.assertEqual(resp.status_code, 404)
        self.assertFalse(resp.get_json()["ok"])

    def test_200_card_contract(self):
        from app.batch.db import batch_transaction
        from app.batch.registry import upsert_registry
        src = self.base_dir / "s1.txt"
        src.write_text("def initialize(context):\n    pass\n", encoding="utf-8")
        with batch_transaction(db_config_dict=self._cfg()) as db:
            db.execute(
                """INSERT OR REPLACE INTO batch_strategies
                   (id, source_path, folder, name, ext, classification,
                    reasons, features, scanned_at, updated_at)
                   VALUES ('s1', ?, 'corpus', 'mom', '.py', 'runnable',
                           '["分钟级数据请求（批量回测为日线频率，无分钟历史数据）"]',
                           '{}', '2026-12-17T00:00:00', '2026-12-17T00:00:00')""",
                (str(src),))
            upsert_registry(db, name="mom", source="scanned", engine="jq",
                            ref_type="batch_strategy", ref_id="s1")
            db.replace_into(
                "batch_runs",
                ["id", "strategy_id", "run_dir", "status", "start_date",
                 "end_date", "benchmark", "cash", "run_seconds"],
                ("run-1", "s1", None, "success", "2026-01-01", "2026-12-11",
                 "000300.XSHG", 1000000.0, 3.2))
        resp = self.client.get(self.URL.format("run-1"),
                               headers=self._auth_headers())
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertTrue(data["ok"])
        card = data["card"]
        self.assertEqual(card["run"]["status"], "success")
        self.assertEqual(card["strategy"]["name"], "mom")
        self.assertEqual(len(card["reproducibility"]["strategy_sha256"]), 64)
        self.assertEqual(data["source"], "batch")
        self.assertEqual(data["id"], "run-1")
        self.assertNotIn(b"NaN", resp.data)
        self.assertNotIn(b"Infinity", resp.data)


if __name__ == "__main__":
    unittest.main()
