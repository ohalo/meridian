import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock, patch

import jwt
from flask import Flask

from app.api.backtest_api import bp_backtest
from app.backtest.services.runner import (
    save_strategy,
    update_job_index,
    write_job_index,
    write_job_meta,
    write_status,
)


class BacktestJobsApiTestCase(unittest.TestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.base_dir = Path(self._tmpdir.name)
        # T6：/result 补登记键会读 batch 登记表库——env 钉到 tmp 隔离
        # （否则 get_batch_db_path 回落 /tmp 真库，测试结果随宿主漂移）
        self._old_env = {
            "BACKTEST_BATCH_DB_PATH": os.environ.get("BACKTEST_BATCH_DB_PATH"),
        }
        os.environ["BACKTEST_BATCH_DB_PATH"] = str(
            self.base_dir / "batch.sqlite3")

        app = Flask(__name__)
        app.config.update(
            BACKTEST_BASE_DIR=str(self.base_dir),
            RQALPHA_BUNDLE_PATH="/tmp",
            BACKTEST_TIMEOUT=1,
            BACKTEST_KEEP_DAYS=30,
            BACKTEST_IDEMPOTENCY_WINDOW_SECONDS=60,
            SECRET_KEY="test-secret",
            TESTING=True,
            # 本基座钉"无 token → 401"语义：显式打开鉴权开关
            # （生产默认 AUTH_ENABLED=false 免登录）
            AUTH_ENABLED=True,
        )
        app.register_blueprint(bp_backtest)
        self.app = app
        self.client = app.test_client()

    def tearDown(self):
        for key, value in self._old_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self._tmpdir.cleanup()

    def _auth_headers(self, is_admin: bool = True) -> dict:
        token = jwt.encode(
            {
                "user_id": 1,
                "is_admin": is_admin,
                "exp": datetime.now(timezone.utc) + timedelta(hours=1),
            },
            self.app.config["SECRET_KEY"],
            algorithm="HS256",
        )
        return {"Authorization": token}

    def _create_job_dir(self, job_id: str) -> Path:
        job_dir = self.base_dir / "runs" / "2026-02-16" / job_id
        job_dir.mkdir(parents=True, exist_ok=True)
        with self.app.app_context():
            write_job_index(job_id, job_dir)
        return job_dir

    def _save_strategy(self, strategy_id: str, code: str) -> None:
        with self.app.app_context():
            save_strategy(strategy_id, code)

    def _seed_strategy_job(
        self,
        *,
        job_id: str,
        strategy_id: str,
        status: str,
        created_at: str,
        updated_at: str,
        error: dict | None = None,
    ) -> Path:
        job_dir = self._create_job_dir(job_id)
        write_status(
            job_dir,
            status,
            error.get("code") if error else None,
            error.get("message") if error else None,
        )
        with self.app.app_context():
            write_job_meta(
                job_dir,
                strategy_id=strategy_id,
                start_date="2020-01-01",
                end_date="2020-12-31",
                cash=100000,
                benchmark="000300.XSHG",
                frequency="1d",
                code_sha256=f"{strategy_id}-{job_id}",
            )
            update_job_index(
                job_id,
                strategy_id=strategy_id,
                status=status,
                created_at=created_at,
                updated_at=updated_at,
                params={
                    "start_date": "2020-01-01",
                    "end_date": "2020-12-31",
                    "cash": 100000,
                    "benchmark": "000300.XSHG",
                    "frequency": "1d",
                },
                error=error,
            )
        return job_dir

    @staticmethod
    def _valid_run_body(strategy_id: str = "demo") -> dict:
        return {
            "strategy_id": strategy_id,
            "start_date": "2020-01-01",
            "end_date": "2020-12-31",
            "cash": 100000,
            "benchmark": "000300.XSHG",
            "frequency": "1d",
        }

    def test_backtest_routes_require_auth(self):
        resp = self.client.get("/api/backtest/strategies")
        self.assertEqual(resp.status_code, 401)
        payload = resp.get_json()
        self.assertEqual(payload["error"]["code"], "UNAUTHORIZED")

    def test_job_status_returns_structured_error(self):
        job_dir = self._create_job_dir("job_status_err")
        write_status(job_dir, "FAILED", "RQALPHA_TIMEOUT", "rqalpha timeout")

        resp = self.client.get("/api/backtest/jobs/job_status_err", headers=self._auth_headers())
        self.assertEqual(resp.status_code, 200)
        payload = resp.get_json()
        self.assertEqual(payload["status"], "FAILED")
        self.assertEqual(payload["error"]["code"], "RQALPHA_TIMEOUT")
        self.assertEqual(payload["error"]["message"], "rqalpha timeout")
        self.assertEqual(payload["error_message"], "rqalpha timeout")

    def test_job_result_not_ready_returns_409(self):
        job_dir = self._create_job_dir("job_not_ready")
        write_status(job_dir, "RUNNING")

        resp = self.client.get(
            "/api/backtest/jobs/job_not_ready/result",
            headers=self._auth_headers(),
        )
        self.assertEqual(resp.status_code, 409)
        payload = resp.get_json()
        self.assertEqual(payload["error"]["code"], "RESULT_NOT_READY")
        self.assertEqual(payload["status"], "RUNNING")

    def test_job_result_returns_normalized_empty_structure(self):
        job_dir = self._create_job_dir("job_empty_result")
        write_status(job_dir, "FINISHED")
        (job_dir / "extracted.json").write_text("{}", encoding="utf-8")

        resp = self.client.get(
            "/api/backtest/jobs/job_empty_result/result",
            headers=self._auth_headers(),
        )
        self.assertEqual(resp.status_code, 200)
        payload = resp.get_json()
        self.assertEqual(payload["summary"], {})
        self.assertEqual(
            payload["equity"],
            {"dates": [], "nav": [], "returns": [], "benchmark_nav": []},
        )
        self.assertEqual(payload["trades"], [])
        self.assertEqual(payload["trade_columns"], [])
        self.assertEqual(payload["trades_total"], 0)
        self.assertIsInstance(payload["raw_keys"], list)

    def test_job_result_trades_pagination(self):
        job_dir = self._create_job_dir("job_result_page")
        write_status(job_dir, "FINISHED")
        payload = {
            "summary": {"a": 1},
            "equity": {"dates": ["2026-01-01"], "nav": [1.0], "returns": [0.0]},
            "trades": [{"id": 1}, {"id": 2}, {"id": 3}],
            "raw_keys": ["summary", "equity", "trades"],
        }
        (job_dir / "extracted.json").write_text(json.dumps(payload), encoding="utf-8")

        resp = self.client.get(
            "/api/backtest/jobs/job_result_page/result?page=2&page_size=2",
            headers=self._auth_headers(),
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertEqual(data["trades_total"], 3)
        self.assertEqual(data["page"], 2)
        self.assertEqual(data["page_size"], 2)
        self.assertEqual(data["trades"], [{"id": 3}])
        self.assertEqual(data["trade_columns"], ["id"])
        self.assertEqual(data["equity"]["benchmark_nav"], [])

    def test_job_result_exposes_equity_benchmark_nav(self):
        job_dir = self._create_job_dir("job_result_benchmark_nav")
        write_status(job_dir, "FINISHED")
        payload = {
            "summary": {"a": 1},
            "equity": {
                "dates": ["2026-01-01", "2026-01-02"],
                "nav": [1.0, 1.01],
                "returns": [0.0, 0.01],
                "benchmark_nav": [1.0, 1.005],
            },
            "trades": [],
            "raw_keys": ["summary", "equity", "trades"],
        }
        (job_dir / "extracted.json").write_text(json.dumps(payload), encoding="utf-8")

        resp = self.client.get(
            "/api/backtest/jobs/job_result_benchmark_nav/result",
            headers=self._auth_headers(),
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertEqual(data["equity"]["dates"], ["2026-01-01", "2026-01-02"])
        self.assertEqual(data["equity"]["nav"], [1.0, 1.01])
        self.assertEqual(data["equity"]["benchmark_nav"], [1.0, 1.005])

    def test_job_result_legacy_benchmark_curve_fallback(self):
        job_dir = self._create_job_dir("job_result_legacy_benchmark")
        write_status(job_dir, "FINISHED")
        payload = {
            "summary": {"benchmark_total_returns": 0.1},
            "equity": {"dates": ["2026-01-01"], "nav": [1.0], "returns": [0.0]},
            "benchmark_curve": [1.0],
            "trades": [],
            "raw_keys": ["summary", "equity", "benchmark_curve", "trades"],
        }
        (job_dir / "extracted.json").write_text(json.dumps(payload), encoding="utf-8")

        resp = self.client.get(
            "/api/backtest/jobs/job_result_legacy_benchmark/result",
            headers=self._auth_headers(),
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertEqual(data["equity"]["benchmark_nav"], [1.0])

    # ---------- strategy_uuid（T6 补登记键：job_meta → 登记表反查） ----------

    def _seed_registry(self, ref_id: str) -> str:
        with self.app.app_context():
            from app.batch.db import batch_transaction
            from app.batch.registry import upsert_registry
            with batch_transaction() as db:
                return upsert_registry(
                    db, name=ref_id, source="created", engine="rqalpha",
                    ref_type="workspace_file", ref_id=ref_id)

    def _finished_job(self, job_id: str, *, strategy_id: str | None) -> Path:
        job_dir = self._create_job_dir(job_id)
        write_status(job_dir, "FINISHED")
        (job_dir / "extracted.json").write_text("{}", encoding="utf-8")
        if strategy_id is not None:
            with self.app.app_context():
                write_job_meta(
                    job_dir, strategy_id=strategy_id,
                    start_date="2026-01-01", end_date="2026-03-31",
                    cash=100000, benchmark="000300.XSHG", frequency="1d",
                    code_sha256="abc123")
        return job_dir

    def test_job_result_strategy_uuid_registered(self):
        uid = self._seed_registry("demo")
        self._finished_job("job_uuid_ok", strategy_id="demo")
        resp = self.client.get(
            "/api/backtest/jobs/job_uuid_ok/result",
            headers=self._auth_headers(),
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        # 只增键契约：既有键不受影响 + strategy_uuid = 登记表 uuid
        self.assertEqual(data["strategy_uuid"], uid)
        self.assertEqual(data["summary"], {})
        self.assertEqual(data["trades_total"], 0)

    def test_job_result_strategy_uuid_unregistered_null(self):
        # job_meta 有 strategy_id 但登记表无行（未登记/已解除登记）→ null 禁造
        self._finished_job("job_uuid_none", strategy_id="demo")
        resp = self.client.get(
            "/api/backtest/jobs/job_uuid_none/result",
            headers=self._auth_headers(),
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIsNone(resp.get_json()["strategy_uuid"])

    def test_job_result_strategy_uuid_no_meta_null(self):
        # 无 job_meta（历史 job）→ null，端点不因此 500
        self._finished_job("job_uuid_meta", strategy_id=None)
        resp = self.client.get(
            "/api/backtest/jobs/job_uuid_meta/result",
            headers=self._auth_headers(),
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIsNone(resp.get_json()["strategy_uuid"])

    def test_job_log_incremental_offset_and_tail(self):
        job_dir = self._create_job_dir("job_log_inc")
        (job_dir / "run.log").write_text("line1\nline2\nline3\n", encoding="utf-8")

        resp_offset = self.client.get(
            "/api/backtest/jobs/job_log_inc/log?offset=6",
            headers=self._auth_headers(),
        )
        self.assertEqual(resp_offset.status_code, 200)
        payload_offset = resp_offset.get_json()
        self.assertEqual(payload_offset["content"], "line2\nline3\n")
        self.assertEqual(payload_offset["offset"], 6)
        self.assertEqual(payload_offset["next_offset"], len("line1\nline2\nline3\n"))

        resp_tail = self.client.get(
            "/api/backtest/jobs/job_log_inc/log?tail=6",
            headers=self._auth_headers(),
        )
        self.assertEqual(resp_tail.status_code, 200)
        payload_tail = resp_tail.get_json()
        self.assertEqual(payload_tail["content"], "line3\n")

    def test_job_log_invalid_query_returns_400(self):
        job_dir = self._create_job_dir("job_log_bad")
        (job_dir / "run.log").write_text("line\n", encoding="utf-8")

        cases = [
            "/api/backtest/jobs/job_log_bad/log?offset=-1",
            "/api/backtest/jobs/job_log_bad/log?tail=0",
            "/api/backtest/jobs/job_log_bad/log?offset=1&tail=2",
        ]
        for url in cases:
            with self.subTest(url=url):
                resp = self.client.get(url, headers=self._auth_headers())
                self.assertEqual(resp.status_code, 400)
                payload = resp.get_json()
                self.assertEqual(payload["error"]["code"], "INVALID_ARGUMENT")

    def test_run_idempotency_reuses_job_id_within_window(self):
        self._save_strategy("demo", "def init(context):\n    pass\n")
        body = self._valid_run_body("demo")
        with patch("app.api.backtest_api.threading.Thread") as thread_cls:
            thread_instance = Mock()
            thread_cls.return_value = thread_instance

            first = self.client.post("/api/backtest/run", json=body, headers=self._auth_headers())
            second = self.client.post("/api/backtest/run", json=body, headers=self._auth_headers())

            self.assertEqual(first.status_code, 200)
            self.assertEqual(second.status_code, 200)
            first_job_id = first.get_json()["job_id"]
            second_job_id = second.get_json()["job_id"]
            self.assertEqual(first_job_id, second_job_id)
            self.assertEqual(thread_cls.call_count, 1)
            self.assertEqual(thread_instance.start.call_count, 1)

    def test_run_accepts_cjk_and_mixed_strategy_id(self):
        strategy_id = "ETF_轮动-2026"
        self._save_strategy(strategy_id, "def init(context):\n    pass\n")
        body = self._valid_run_body(strategy_id)
        with patch("app.api.backtest_api.threading.Thread") as thread_cls:
            thread_instance = Mock()
            thread_cls.return_value = thread_instance
            resp = self.client.post("/api/backtest/run", json=body, headers=self._auth_headers())
        self.assertEqual(resp.status_code, 200)
        self.assertIn("job_id", resp.get_json())
        self.assertEqual(thread_cls.call_count, 1)
        self.assertEqual(thread_instance.start.call_count, 1)

    def test_run_accepts_legacy_strategy_id_with_dot(self):
        strategy_id = "alpha.v1"
        self._save_strategy(strategy_id, "def init(context):\n    pass\n")
        body = self._valid_run_body(strategy_id)
        with patch("app.api.backtest_api.threading.Thread") as thread_cls:
            thread_instance = Mock()
            thread_cls.return_value = thread_instance
            resp = self.client.post("/api/backtest/run", json=body, headers=self._auth_headers())
        self.assertEqual(resp.status_code, 200)
        self.assertIn("job_id", resp.get_json())

    def test_run_rejects_strategy_id_with_invalid_characters(self):
        invalid_ids = ["策略 A", "策略/一", "策略@1"]
        for strategy_id in invalid_ids:
            with self.subTest(strategy_id=strategy_id):
                body = self._valid_run_body(strategy_id)
                resp = self.client.post("/api/backtest/run", json=body, headers=self._auth_headers())
                self.assertEqual(resp.status_code, 400)
                payload = resp.get_json()
                self.assertEqual(payload["error"]["code"], "INVALID_ARGUMENT")
                self.assertEqual(payload["error"]["message"], "strategy_id contains invalid characters")

    def test_run_rejects_invalid_frequency(self):
        self._save_strategy("demo", "def init(context):\n    pass\n")
        body = self._valid_run_body("demo")
        body["frequency"] = "2d"

        resp = self.client.post("/api/backtest/run", json=body, headers=self._auth_headers())
        self.assertEqual(resp.status_code, 400)
        payload = resp.get_json()
        self.assertEqual(payload["error"]["code"], "INVALID_ARGUMENT")
        self.assertIn("frequency", payload["error"]["message"])

    def test_run_rejects_benchmark_yaml_injection(self):
        # benchmark 被 f-string 裸插进 config.yml——含换行/空格/冒号/超长的
        # 值可注入任意 YAML 键（如篡改 sys_analyser.output_file），白名单拒绝
        self._save_strategy("demo", "def init(context):\n    pass\n")
        injection_cases = [
            "000300.XSHG\nmod:\n  sys_analyser:\n    output_file: /tmp/evil.pkl",
            "000300.XSHG evil.pkl",
            "000300:XSHG",
            "000300#XSHG",
            "a" * 17,
        ]
        for benchmark in injection_cases:
            with self.subTest(benchmark=benchmark.splitlines()[0]):
                body = self._valid_run_body("demo")
                body["benchmark"] = benchmark
                resp = self.client.post(
                    "/api/backtest/run", json=body, headers=self._auth_headers())
                self.assertEqual(resp.status_code, 400)
                payload = resp.get_json()
                self.assertEqual(payload["error"]["code"], "INVALID_ARGUMENT")
                self.assertIn("benchmark", payload["error"]["message"])
                # 不回显注入值本身
                self.assertNotIn(benchmark, payload["error"]["message"])

    def test_run_accepts_benchmark_whitespace_and_valid_codes(self):
        # 合法指数代码（含首尾空白容差）通过白名单
        self._save_strategy("demo", "def init(context):\n    pass\n")
        for benchmark in ("000300.XSHG", " 000905.XSHG ", "IXIC", "a-b.c_d"):
            with self.subTest(benchmark=benchmark):
                body = self._valid_run_body("demo")
                body["benchmark"] = benchmark
                with patch("app.api.backtest_api.threading.Thread") as thread_cls:
                    thread_cls.return_value = Mock()
                    resp = self.client.post(
                        "/api/backtest/run", json=body,
                        headers=self._auth_headers())
                self.assertEqual(resp.status_code, 200)
                self.assertIn("job_id", resp.get_json())

    def test_run_rejects_end_date_earlier_than_start_date(self):
        self._save_strategy("demo", "def init(context):\n    pass\n")
        body = self._valid_run_body("demo")
        body["start_date"] = "2020-12-31"
        body["end_date"] = "2020-01-01"

        resp = self.client.post("/api/backtest/run", json=body, headers=self._auth_headers())
        self.assertEqual(resp.status_code, 400)
        payload = resp.get_json()
        self.assertEqual(payload["error"]["code"], "INVALID_ARGUMENT")
        self.assertIn("end_date must be >=", payload["error"]["message"])

    def test_run_rejects_non_positive_cash(self):
        self._save_strategy("demo", "def init(context):\n    pass\n")
        body = self._valid_run_body("demo")
        body["cash"] = 0

        resp = self.client.post("/api/backtest/run", json=body, headers=self._auth_headers())
        self.assertEqual(resp.status_code, 400)
        payload = resp.get_json()
        self.assertEqual(payload["error"]["code"], "INVALID_ARGUMENT")
        self.assertEqual(payload["error"]["message"], "cash must be > 0")

    def test_run_returns_404_for_missing_strategy(self):
        body = self._valid_run_body("no_such_strategy")

        resp = self.client.post("/api/backtest/run", json=body, headers=self._auth_headers())
        self.assertEqual(resp.status_code, 404)
        payload = resp.get_json()
        self.assertEqual(payload["error"]["code"], "NOT_FOUND")
        self.assertEqual(payload["error"]["message"], "strategy not found")

    def test_strategy_jobs_list_returns_only_target_strategy_with_pagination(self):
        self._seed_strategy_job(
            job_id="job_alpha_old",
            strategy_id="alpha",
            status="FINISHED",
            created_at="2026-02-14T09:00:00+08:00",
            updated_at="2026-02-14T10:00:00+08:00",
        )
        self._seed_strategy_job(
            job_id="job_beta",
            strategy_id="beta",
            status="FAILED",
            created_at="2026-02-15T09:00:00+08:00",
            updated_at="2026-02-15T10:00:00+08:00",
            error={"code": "RQALPHA_EXIT_NONZERO", "message": "rqalpha exit code=1; see run.log"},
        )
        self._seed_strategy_job(
            job_id="job_alpha_new",
            strategy_id="alpha",
            status="RUNNING",
            created_at="2026-02-16T09:00:00+08:00",
            updated_at="2026-02-16T10:00:00+08:00",
        )

        resp_page_1 = self.client.get(
            "/api/backtest/strategies/alpha/jobs?limit=1&offset=0",
            headers=self._auth_headers(),
        )
        self.assertEqual(resp_page_1.status_code, 200)
        payload_page_1 = resp_page_1.get_json()["data"]
        self.assertEqual(payload_page_1["strategy_id"], "alpha")
        self.assertEqual(payload_page_1["total"], 2)
        self.assertEqual([item["job_id"] for item in payload_page_1["jobs"]], ["job_alpha_new"])
        self.assertEqual(payload_page_1["jobs"][0]["status"], "RUNNING")
        self.assertEqual(payload_page_1["jobs"][0]["params"]["benchmark"], "000300.XSHG")

        resp_page_2 = self.client.get(
            "/api/backtest/strategies/alpha/jobs?limit=1&offset=1",
            headers=self._auth_headers(),
        )
        self.assertEqual(resp_page_2.status_code, 200)
        payload_page_2 = resp_page_2.get_json()["data"]
        self.assertEqual([item["job_id"] for item in payload_page_2["jobs"]], ["job_alpha_old"])
        self.assertEqual(payload_page_2["jobs"][0]["status"], "FINISHED")

    def test_strategy_jobs_list_supports_status_filter(self):
        self._seed_strategy_job(
            job_id="job_alpha_ok",
            strategy_id="alpha",
            status="FINISHED",
            created_at="2026-02-16T08:00:00+08:00",
            updated_at="2026-02-16T08:10:00+08:00",
        )
        self._seed_strategy_job(
            job_id="job_alpha_failed",
            strategy_id="alpha",
            status="FAILED",
            created_at="2026-02-16T09:00:00+08:00",
            updated_at="2026-02-16T09:10:00+08:00",
            error={"code": "RQALPHA_TIMEOUT", "message": "rqalpha timeout"},
        )

        resp = self.client.get(
            "/api/backtest/strategies/alpha/jobs?status=FAILED",
            headers=self._auth_headers(),
        )
        self.assertEqual(resp.status_code, 200)
        payload = resp.get_json()["data"]
        self.assertEqual(payload["total"], 1)
        self.assertEqual(payload["jobs"][0]["job_id"], "job_alpha_failed")
        self.assertEqual(payload["jobs"][0]["error"]["code"], "RQALPHA_TIMEOUT")

    def test_strategy_jobs_list_exposes_legacy_top_level_fields(self):
        self._seed_strategy_job(
            job_id="job_alpha_legacy",
            strategy_id="alpha",
            status="FINISHED",
            created_at="2026-02-16T08:00:00+08:00",
            updated_at="2026-02-16T08:10:00+08:00",
        )

        resp = self.client.get(
            "/api/backtest/strategies/alpha/jobs?limit=10&offset=0",
            headers=self._auth_headers(),
        )
        self.assertEqual(resp.status_code, 200)

        payload = resp.get_json()
        self.assertIn("data", payload)
        self.assertEqual(payload["strategy_id"], payload["data"]["strategy_id"])
        self.assertEqual(payload["total"], payload["data"]["total"])
        self.assertEqual(payload["jobs"], payload["data"]["jobs"])
        self.assertEqual(payload["jobs"][0]["job_id"], "job_alpha_legacy")

    def test_strategy_jobs_list_falls_back_to_job_meta_when_index_missing_strategy_id(self):
        job_dir = self._create_job_dir("job_meta_only")
        write_status(job_dir, "FINISHED")
        with self.app.app_context():
            write_job_meta(
                job_dir,
                strategy_id="meta_demo",
                start_date="2021-01-01",
                end_date="2021-12-31",
                cash=200000,
                benchmark="000905.XSHG",
                frequency="1d",
                code_sha256="abc123",
            )
            update_job_index(
                "job_meta_only",
                status="FINISHED",
                created_at="2026-02-16T10:00:00+08:00",
                updated_at="2026-02-16T10:10:00+08:00",
                error=None,
            )

        resp = self.client.get(
            "/api/backtest/strategies/meta_demo/jobs",
            headers=self._auth_headers(),
        )
        self.assertEqual(resp.status_code, 200)
        payload = resp.get_json()["data"]
        self.assertEqual(payload["total"], 1)
        self.assertEqual(payload["jobs"][0]["job_id"], "job_meta_only")
        self.assertEqual(payload["jobs"][0]["params"]["benchmark"], "000905.XSHG")

    def test_strategy_jobs_list_invalid_status_returns_400(self):
        resp = self.client.get(
            "/api/backtest/strategies/alpha/jobs?status=UNKNOWN",
            headers=self._auth_headers(),
        )
        self.assertEqual(resp.status_code, 400)
        payload = resp.get_json()
        self.assertEqual(payload["error"]["code"], "INVALID_ARGUMENT")
        self.assertIn("status must be one of", payload["error"]["message"])

    def test_strategy_jobs_list_merges_legacy_alias_ids_after_rename_mapping(self):
        self._seed_strategy_job(
            job_id="job_demo_legacy",
            strategy_id="demo",
            status="FINISHED",
            created_at="2026-02-16T08:00:00+08:00",
            updated_at="2026-02-16T08:10:00+08:00",
        )
        self._seed_strategy_job(
            job_id="job_alpha_current",
            strategy_id="alpha",
            status="RUNNING",
            created_at="2026-02-16T09:00:00+08:00",
            updated_at="2026-02-16T09:10:00+08:00",
        )

        map_resp = self.client.post(
            "/api/backtest/strategy-renames",
            json={"from_id": "demo", "to_id": "alpha"},
            headers=self._auth_headers(),
        )
        self.assertEqual(map_resp.status_code, 200)

        resp = self.client.get(
            "/api/backtest/strategies/alpha/jobs",
            headers=self._auth_headers(),
        )
        self.assertEqual(resp.status_code, 200)
        payload = resp.get_json()["data"]
        self.assertEqual(payload["strategy_id"], "alpha")
        self.assertEqual(payload["total"], 2)
        self.assertEqual({item["job_id"] for item in payload["jobs"]}, {"job_demo_legacy", "job_alpha_current"})
        self.assertTrue(all(item["strategy_id"] == "alpha" for item in payload["jobs"]))

    def test_strategy_jobs_list_limit_gt_1000_returns_400(self):
        resp = self.client.get(
            "/api/backtest/strategies/alpha/jobs?limit=1001",
            headers=self._auth_headers(),
        )
        self.assertEqual(resp.status_code, 400)
        payload = resp.get_json()
        self.assertEqual(payload["error"]["code"], "INVALID_ARGUMENT")
        self.assertIn("limit must be <= 1000", payload["error"]["message"])

    def test_delete_job_success_and_repeat_returns_404(self):
        job_dir = self._create_job_dir("job_delete_demo")
        write_status(job_dir, "FAILED", "RQALPHA_TIMEOUT", "rqalpha timeout")

        first = self.client.delete(
            "/api/backtest/jobs/job_delete_demo",
            headers=self._auth_headers(),
        )
        self.assertEqual(first.status_code, 200)
        first_payload = first.get_json()
        self.assertTrue(first_payload["ok"])
        self.assertEqual(first_payload["data"]["job_id"], "job_delete_demo")
        self.assertEqual(first_payload["data"]["deleted"], True)

        second = self.client.delete(
            "/api/backtest/jobs/job_delete_demo",
            headers=self._auth_headers(),
        )
        self.assertEqual(second.status_code, 404)
        second_payload = second.get_json()
        self.assertEqual(second_payload["error"]["code"], "NOT_FOUND")

    def test_delete_job_non_admin_returns_403_and_keeps_job(self):
        """DELETE /jobs/<id> 挂 admin 门槛（与 DELETE /strategies 同款）：
        AUTH_ENABLED=true 基座下非 admin JWT → 403，任务目录不被删除。"""
        job_dir = self._create_job_dir("job_delete_nonadmin")
        write_status(job_dir, "FAILED", "RQALPHA_TIMEOUT", "rqalpha timeout")

        resp = self.client.delete(
            "/api/backtest/jobs/job_delete_nonadmin",
            headers=self._auth_headers(is_admin=False),
        )
        self.assertEqual(resp.status_code, 403)
        payload = resp.get_json()
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["error"]["code"], "FORBIDDEN")
        # 门槛在删除动作之前：任务目录原样保留
        self.assertTrue(job_dir.exists())

    # ---- 三审 I3：POST /api/backtest/jobs/<job_id>/cancel——复用
    # runner.request_job_cancel（worker 轮询 is_cancel_requested 终止任务）。
    # 方法直接挂本类：子类继承会让 unittest 重跑父类全部用例（计数虚增）。

    def test_cancel_unknown_job_returns_404(self):
        # job 不存在（jobs_index/job 目录皆无）→ 404（与相邻 GET/DELETE
        # /jobs/<id> 的 NOT_FOUND 契约一致）
        resp = self.client.post(
            "/api/backtest/jobs/no_such_job/cancel",
            headers=self._auth_headers(),
        )
        self.assertEqual(resp.status_code, 404)
        payload = resp.get_json()
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["error"]["code"], "NOT_FOUND")

    def test_cancel_existing_job_marks_cancel_flag(self):
        from app.backtest.services.runner import (
            clear_cancel_request,
            is_cancel_requested,
        )
        job_id = "job_cancel_demo"
        job_dir = self._create_job_dir(job_id)
        write_status(job_dir, "QUEUED")
        try:
            resp = self.client.post(
                f"/api/backtest/jobs/{job_id}/cancel",
                headers=self._auth_headers(),
            )
            self.assertEqual(resp.status_code, 200)
            payload = resp.get_json()
            self.assertTrue(payload["ok"])
            self.assertEqual(payload["data"]["job_id"], job_id)
            # 取消旗标落盘证据：worker 轮询判据转真（QUEUED job 起跑时即
            # 被 _run_job 判定取消；RUNNING 中则已收到 SIGTERM）
            self.assertTrue(is_cancel_requested(job_id))
        finally:
            # 进程内旗标是模块全局——清理防污染同进程其它用例
            clear_cancel_request(job_id)

    def test_cancel_non_admin_returns_403(self):
        # 与 DELETE /jobs/<id> 同门槛：取消是破坏性操作，非 admin 拒绝
        # 且不落取消旗标
        from app.backtest.services.runner import is_cancel_requested
        job_id = "job_cancel_nonadmin"
        self._create_job_dir(job_id)
        resp = self.client.post(
            f"/api/backtest/jobs/{job_id}/cancel",
            headers=self._auth_headers(is_admin=False),
        )
        self.assertEqual(resp.status_code, 403)
        payload = resp.get_json()
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["error"]["code"], "FORBIDDEN")
        self.assertFalse(is_cancel_requested(job_id))


if __name__ == "__main__":
    unittest.main()
