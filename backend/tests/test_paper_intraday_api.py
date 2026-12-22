# -*- coding: utf-8 -*-
"""盘中 API（计划 B §8）：GET /accounts/<id>/intraday +
POST /accounts/<id>/runner/stop + summary runner 字段。

fixture 对齐 test_strategies_api.py（Flask() + blueprint 注册 + JWT）；
paper 库经 BACKTEST_PAPER_DB_PATH/BACKTEST_BASE_DIR 环境变量隔离（tmp），
绝不写仓库 .local_storage。app context 全局 push（paper_transaction()
的 get_db_connection(db_name='paper') 需要 Flask 上下文解析 DB_TYPE）。
"""
import os
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import jwt
from flask import Flask

from app.api.paper_api import bp_paper


class IntradayApiTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.today = date.today().isoformat()
        self._old_env = {}
        for key, value in (("BACKTEST_BASE_DIR", str(self.base)),
                           ("BACKTEST_PAPER_DB_PATH",
                            str(self.base / "paper.sqlite3"))):
            self._old_env[key] = os.environ.get(key)
            os.environ[key] = value
        app = Flask(__name__)
        app.config.update(DB_TYPE="sqlite",
                          BACKTEST_BASE_DIR=str(self.base),
                          BACKTEST_PAPER_DB_PATH=str(self.base / "paper.sqlite3"),
                          SECRET_KEY="test-secret", TESTING=True,
                          # 本基座钉"无 token → 401"语义：显式打开鉴权开关
                          # （生产默认 AUTH_ENABLED=false 免登录）
                          AUTH_ENABLED=True)
        app.register_blueprint(bp_paper)
        self.app = app
        self.client = app.test_client()
        self.app_ctx = app.app_context()
        self.app_ctx.push()
        from app.database import get_db_connection
        from app.paper.db import init_paper_database
        with get_db_connection("paper") as db:
            init_paper_database(db)

    def tearDown(self):
        self.app_ctx.pop()
        for key, value in self._old_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self.tmp.cleanup()

    def _auth_headers(self) -> dict:
        token = jwt.encode(
            {"user_id": 1, "is_admin": True,
             "exp": datetime.now(timezone.utc) + timedelta(hours=1)},
            self.app.config["SECRET_KEY"], algorithm="HS256")
        return {"Authorization": token}

    # ---- 数据准备 ----

    def _account(self, acct_id="acct1", mode="minute", status="running"):
        from app.paper.db import paper_transaction
        now = datetime.now().isoformat(timespec="seconds")
        with paper_transaction() as db:
            db.replace_into(
                "paper_accounts",
                ["id", "name", "strategy_id", "initial_capital", "cash",
                 "start_date", "price_mode", "benchmark", "execution_mode",
                 "minute_interval", "status", "created_at", "updated_at"],
                (acct_id, "测试", "s1", 100000.0, 100000.0, "2026-12-15",
                 "close", "000300.XSHG", mode, 1, status, now, now))

    def _runner_row(self, acct_id="acct1", status="running",
                    heartbeat=None, trade_date="2026-12-15", pid=4242):
        from app.paper.db import paper_transaction
        iso = (heartbeat or datetime.now()).isoformat(timespec="seconds")
        with paper_transaction() as db:
            db.replace_into(
                "paper_runners",
                ["account_id", "trade_date", "pid", "status", "started_at",
                 "last_heartbeat", "next_fire_at", "message"],
                (acct_id, trade_date, pid, status, iso, iso, None, None))

    def _point(self, acct_id, minute_dt, total_value, trade_date=None):
        from app.paper.db import paper_transaction
        with paper_transaction() as db:
            db.replace_into(
                "paper_intraday_equity",
                ["account_id", "trade_date", "minute_dt", "total_value",
                 "cash", "market_value"],
                (acct_id, trade_date or minute_dt[:10], minute_dt,
                 total_value, total_value, 0.0))

    # ---- 用例 ----

    def test_intraday_shape(self):
        self._account()
        self._runner_row()
        self._point("acct1", f"{self.today} 09:31:00", 100000.0)
        self._point("acct1", f"{self.today} 09:30:00", 100100.0)
        res = self.client.get("/api/paper/accounts/acct1/intraday",
                              headers=self._auth_headers())
        self.assertEqual(res.status_code, 200)
        body = res.get_json()
        self.assertTrue(body["ok"])
        intraday = body["intraday"]
        self.assertEqual(intraday["execution"]["execution_mode"], "minute")
        self.assertEqual(intraday["runner"]["status"], "running")
        self.assertEqual(intraday["runner"]["pid"], 4242)
        # points 按 minute_dt 升序（前端直接作曲线横轴）
        self.assertEqual([p["minute_dt"] for p in intraday["points"]],
                         [f"{self.today} 09:30:00", f"{self.today} 09:31:00"])

    def test_intraday_404(self):
        res = self.client.get("/api/paper/accounts/nope/intraday",
                              headers=self._auth_headers())
        self.assertEqual(res.status_code, 404)
        self.assertFalse(res.get_json()["ok"])

    def test_intraday_daily_account_empty(self):
        # daily 账户：接口可用、points/runner 空（前端按 execution_mode 分流）
        self._account(mode="daily")
        res = self.client.get("/api/paper/accounts/acct1/intraday",
                              headers=self._auth_headers())
        self.assertEqual(res.status_code, 200)
        body = res.get_json()
        self.assertEqual(body["intraday"]["points"], [])
        self.assertIsNone(body["intraday"]["runner"])
        self.assertEqual(body["intraday"]["execution"]["execution_mode"],
                         "daily")

    def test_stop_runner_marks_stopping(self):
        self._account()
        self._runner_row(status="running")
        res = self.client.post("/api/paper/accounts/acct1/runner/stop",
                               headers=self._auth_headers())
        self.assertEqual(res.status_code, 200)
        body = res.get_json()
        self.assertTrue(body["ok"])
        self.assertTrue(body["stoppable"])
        self.assertEqual(body["runner_status"], "stopping")
        # runner _check_stop 契约：runners.status='stopping' → ≤60s 优雅退出
        from app.paper.db import paper_transaction
        with paper_transaction() as db:
            row = db.fetchone(
                "SELECT status FROM paper_runners WHERE account_id='acct1'")
        self.assertEqual(row["status"], "stopping")

    def test_stop_runner_without_row_404(self):
        self._account()
        res = self.client.post("/api/paper/accounts/acct1/runner/stop",
                               headers=self._auth_headers())
        self.assertEqual(res.status_code, 404)
        self.assertFalse(res.get_json()["ok"])

    def test_stop_runner_not_stoppable(self):
        self._account()
        self._runner_row(status="exited")
        res = self.client.post("/api/paper/accounts/acct1/runner/stop",
                               headers=self._auth_headers())
        self.assertEqual(res.status_code, 200)
        body = res.get_json()
        self.assertFalse(body["stoppable"])
        self.assertEqual(body["runner_status"], "exited")

    def test_summary_includes_runner_status(self):
        self._account()
        self._runner_row(status="running")
        res = self.client.get("/api/paper/accounts/acct1",
                              headers=self._auth_headers())
        self.assertEqual(res.status_code, 200)
        summary = res.get_json()["account"]["summary"]
        self.assertEqual(summary["runner_status"], "running")
        self.assertIsNotNone(summary["runner_heartbeat"])

    def test_summary_daily_account_runner_none(self):
        self._account(mode="daily")
        res = self.client.get("/api/paper/accounts/acct1",
                              headers=self._auth_headers())
        summary = res.get_json()["account"]["summary"]
        self.assertIsNone(summary["runner_status"])

    def test_unauthenticated_401(self):
        res = self.client.get("/api/paper/accounts/acct1/intraday")
        self.assertEqual(res.status_code, 401)

    # ---- 跨账户隔离（诱饵账户钉）----

    def test_intraday_points_scoped_with_decoy(self):
        # 诱饵账户 acct2：同日交错点位（999999/999998 不得出现在 acct1 响应）
        self._account(acct_id="acct1")
        self._account(acct_id="acct2")
        self._runner_row(acct_id="acct2")
        self._point("acct2", f"{self.today} 09:30:00", 999999.0)
        self._point("acct2", f"{self.today} 09:31:00", 999998.0)
        self._point("acct1", f"{self.today} 09:30:00", 100100.0)
        self._point("acct1", f"{self.today} 09:31:00", 100200.0)
        res = self.client.get("/api/paper/accounts/acct1/intraday",
                              headers=self._auth_headers())
        self.assertEqual(res.status_code, 200)
        intraday = res.get_json()["intraday"]
        self.assertEqual([p["minute_dt"] for p in intraday["points"]],
                         [f"{self.today} 09:30:00", f"{self.today} 09:31:00"])
        self.assertEqual([p["total_value"] for p in intraday["points"]],
                         [100100.0, 100200.0])

    def test_intraday_runner_scoped_with_decoy(self):
        # 诱饵 runner 行先落库（rowid 更小）：runner 查询丢 WHERE 会错拿它
        self._account(acct_id="acct1")
        self._account(acct_id="acct2")
        self._point("acct2", f"{self.today} 09:30:00", 999999.0)
        self._runner_row(acct_id="acct2", status="exited", pid=9999)
        self._runner_row(acct_id="acct1", status="running", pid=4242)
        self._point("acct1", f"{self.today} 09:30:00", 100100.0)
        res = self.client.get("/api/paper/accounts/acct1/intraday",
                              headers=self._auth_headers())
        self.assertEqual(res.status_code, 200)
        runner = res.get_json()["intraday"]["runner"]
        self.assertEqual(runner["account_id"], "acct1")
        self.assertEqual(runner["pid"], 4242)
        self.assertEqual(runner["status"], "running")

    # ---- 串日隔离（终审 I-1）----

    def test_intraday_excludes_previous_days(self):
        # 表保留近 5 天（purge 只在分钟模式 runner 内触发）——无 trade_date
        # 过滤时，今日点数 < limit 必然混入前日点位（第 2 个交易日早晨场景）
        self._account()
        self._runner_row()
        yesterday = (date.today() - timedelta(days=1)).isoformat()
        # 前一日 3 点（total_value 888k 档可辨识）
        self._point("acct1", f"{yesterday} 14:55:00", 888001.0)
        self._point("acct1", f"{yesterday} 14:56:00", 888002.0)
        self._point("acct1", f"{yesterday} 14:57:00", 888003.0)
        # 当日 2 点（默认 limit=320 > 2——正是终审指出的混入条件场景）
        self._point("acct1", f"{self.today} 09:30:00", 100100.0)
        self._point("acct1", f"{self.today} 09:31:00", 100200.0)
        res = self.client.get("/api/paper/accounts/acct1/intraday",
                              headers=self._auth_headers())
        self.assertEqual(res.status_code, 200)
        points = res.get_json()["intraday"]["points"]
        # 只回当日点（升序）；前日 888k 档不得出现
        self.assertEqual([p["minute_dt"] for p in points],
                         [f"{self.today} 09:30:00", f"{self.today} 09:31:00"])
        self.assertEqual([p["total_value"] for p in points],
                         [100100.0, 100200.0])

    # ---- limit 钳位边界 ----

    def test_intraday_limit_clamped_low(self):
        # limit=0 → 钳位 1：只回最新一个点（ORDER BY minute_dt DESC 取首）
        self._account()
        self._point("acct1", f"{self.today} 09:30:00", 100100.0)
        self._point("acct1", f"{self.today} 09:31:00", 100200.0)
        res = self.client.get("/api/paper/accounts/acct1/intraday?limit=0",
                              headers=self._auth_headers())
        self.assertEqual(res.status_code, 200)
        points = res.get_json()["intraday"]["points"]
        self.assertEqual(len(points), 1)
        self.assertEqual(points[0]["minute_dt"], f"{self.today} 09:31:00")

    def test_intraday_limit_clamped_high(self):
        # limit=99999 → 钳位 1440（全天分钟点上限）：1441 点只回最新 1440
        self._account()
        from app.paper.db import paper_transaction
        with paper_transaction() as db:
            for i in range(1441):
                db.replace_into(
                    "paper_intraday_equity",
                    ["account_id", "trade_date", "minute_dt", "total_value",
                     "cash", "market_value"],
                    ("acct1", self.today,
                     f"{self.today} {i // 60:02d}:{i % 60:02d}:00",
                     100000.0 + i, 100000.0 + i, 0.0))
        res = self.client.get("/api/paper/accounts/acct1/intraday?limit=99999",
                              headers=self._auth_headers())
        self.assertEqual(res.status_code, 200)
        points = res.get_json()["intraday"]["points"]
        self.assertEqual(len(points), 1440)
        # 最旧一点（00:00）被钳位丢弃，升序首点为 00:01
        self.assertEqual(points[0]["minute_dt"], f"{self.today} 00:01:00")

    # ---- stop 鉴权 ----

    def test_stop_runner_unauthenticated_401(self):
        self._account()
        self._runner_row(status="running")
        res = self.client.post("/api/paper/accounts/acct1/runner/stop")
        self.assertEqual(res.status_code, 401)
        # 401 早于业务写：runners 行不得被置 stopping
        from app.paper.db import paper_transaction
        with paper_transaction() as db:
            row = db.fetchone(
                "SELECT status FROM paper_runners WHERE account_id='acct1'")
        self.assertEqual(row["status"], "running")


if __name__ == "__main__":
    unittest.main()
