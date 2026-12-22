import sqlite3
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import jwt
from flask import Flask

from app.api.login_api import bp_login
from app.database import DatabaseConnection


class LoginApiTestCase(unittest.TestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        app = Flask(__name__)
        app.config.update(
            LOCAL_AUTH_MOBILE="13800138000",
            LOCAL_AUTH_PASSWORD="pass123456",
            LOCAL_AUTH_USER_ID=7,
            LOCAL_AUTH_IS_ADMIN=True,
            JWT_EXPIRES_HOURS=2,
            SECRET_KEY="test-secret",
            TESTING=True,
            # 隔离 auth 数据库，避免落到共享的 /tmp/auth.sqlite3
            AUTH_DB_PATH=str(Path(self._tmpdir.name) / "auth.sqlite3"),
        )
        app.register_blueprint(bp_login)
        self.app = app
        self.client = app.test_client()

    def tearDown(self):
        self._tmpdir.cleanup()

    def test_login_success_returns_token_userid_and_is_admin(self):
        resp = self.client.post(
            "/api/login",
            data={"mobile": "13800138000", "password": "pass123456"},
        )
        self.assertEqual(resp.status_code, 200)
        payload = resp.get_json()
        self.assertIn("token", payload)
        self.assertEqual(payload["userid"], 7)
        self.assertTrue(payload["is_admin"])

        decoded = jwt.decode(payload["token"], "test-secret", algorithms=["HS256"])
        self.assertEqual(decoded["user_id"], 7)
        self.assertTrue(decoded["is_admin"])
        self.assertGreater(decoded["exp"], int(datetime.now(timezone.utc).timestamp()))

    def test_login_rejects_invalid_credentials(self):
        resp = self.client.post(
            "/api/login",
            data={"mobile": "13800138000", "password": "wrong"},
        )
        self.assertEqual(resp.status_code, 401)
        payload = resp.get_json()
        self.assertEqual(payload["error"]["code"], "UNAUTHORIZED")

    def test_login_requires_mobile_and_password(self):
        resp = self.client.post("/api/login", data={"mobile": "13800138000"})
        self.assertEqual(resp.status_code, 400)
        payload = resp.get_json()
        self.assertEqual(payload["error"]["code"], "INVALID_ARGUMENT")


class LoginWritePathIntegrityTestCase(unittest.TestCase):
    """T0 遗留：登录 DB 写路径「中途失败 → 无半成品行」不变量钉。

    审计澄清（T7 现场核实 app/api/login_api.py）：该写路径并无显式
    begin_transaction/rollback 分支——SQLite 连接 isolation_level=None
    （autocommit），_ensure_default_admin 的两笔写（①CREATE TABLE
    ②INSERT users）各自独立落库。因此钉子取终态不变量而非 rollback
    调用断言：②失败 → 请求 500、users 表零行、无前滚残留；以及
    LOCAL_AUTH_USER_ID 被占用时的自增回退分支不污染既有行。若日后
    把该路径改为事务包裹（batch/db.py::batch_transaction 同款模式），
    以下断言仍成立。基座与 LoginApiTestCase 同式：tempdir AUTH_DB_PATH。
    """

    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmpdir.name) / "auth.sqlite3"
        app = Flask(__name__)
        app.config.update(
            LOCAL_AUTH_MOBILE="13800138000",
            LOCAL_AUTH_PASSWORD="pass123456",
            LOCAL_AUTH_USER_ID=7,
            LOCAL_AUTH_IS_ADMIN=True,
            JWT_EXPIRES_HOURS=2,
            SECRET_KEY="test-secret",
            TESTING=True,
            AUTH_DB_PATH=str(self.db_path),
        )
        # TESTING=True 默认把未处理异常抛给测试客户端；显式关掉拿与生产
        # （gunicorn）一致的 500 响应。Flask 3.1 在 handle_exception 里
        # 按请求读取该配置（flask/app.py），setUp 后设置即生效。
        app.config["PROPAGATE_EXCEPTIONS"] = False
        app.register_blueprint(bp_login)
        self.app = app
        self.client = app.test_client()

    def tearDown(self):
        self._tmpdir.cleanup()

    def _users_rows(self):
        conn = sqlite3.connect(str(self.db_path))
        try:
            return conn.execute(
                "SELECT id, username FROM users ORDER BY id").fetchall()
        finally:
            conn.close()

    def test_insert_failure_leaves_no_partial_user_row(self):
        """② INSERT users 中途抛 IntegrityError → 500 且 users 表零行。"""
        real_execute = DatabaseConnection.execute

        def _boom_on_insert(self, query, params=()):
            if "INSERT INTO users" in query:
                raise sqlite3.IntegrityError(
                    "UNIQUE constraint failed: users.id (模拟中途写失败)")
            return real_execute(self, query, params)

        with patch.object(DatabaseConnection, "execute", _boom_on_insert):
            resp = self.client.post(
                "/api/login",
                data={"mobile": "13800138000", "password": "pass123456"},
            )
        self.assertEqual(resp.status_code, 500)
        # ① CREATE TABLE 已随 autocommit 落库（表在、幂等无害），
        # ② 失败 → 无半成品用户行残留。
        conn = sqlite3.connect(str(self.db_path))
        try:
            tables = [r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")]
        finally:
            conn.close()
        self.assertIn("users", tables)
        self.assertEqual(self._users_rows(), [])

    def test_desired_id_collision_falls_back_without_clobbering(self):
        """LOCAL_AUTH_USER_ID=7 被占用 → 跳过显式 id 插入、自增回退。

        既有行（id=7 other_user）不被覆盖/改写，新管理员拿自增 id=8，
        token 指向新行——「id 已被占用则回退自增」注释契约的行为钉。
        """
        conn = sqlite3.connect(str(self.db_path))
        conn.execute(
            """CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                is_admin INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            )""")
        conn.execute(
            "INSERT INTO users (id, username, password_hash, is_admin,"
            " created_at) VALUES (7, 'other_user', 'not-a-real-hash', 0,"
            " '2026-01-01 00:00:00')")
        conn.commit()
        conn.close()

        import app.api.login_api as login_api
        with patch.object(login_api.logger, "warning") as m_warn:
            resp = self.client.post(
                "/api/login",
                data={"mobile": "13800138000", "password": "pass123456"},
            )
        self.assertEqual(resp.status_code, 200)
        payload = resp.get_json()
        self.assertEqual(payload["userid"], 8)  # 自增回退：max(id)+1
        self.assertEqual(
            self._users_rows(),
            [(7, "other_user"), (8, "13800138000")],
        )
        # 回退必留 warning（id 契约失效的原因可排查——行为本身不变）
        m_warn.assert_called_once()
        self.assertIn("已被占用", m_warn.call_args.args[0])

    def test_invalid_desired_id_warns_and_falls_back(self):
        """LOCAL_AUTH_USER_ID 非法（非数值）→ warning + 自增回退。"""
        self.app.config["LOCAL_AUTH_USER_ID"] = "abc"
        import app.api.login_api as login_api
        with patch.object(login_api.logger, "warning") as m_warn:
            resp = self.client.post(
                "/api/login",
                data={"mobile": "13800138000", "password": "pass123456"},
            )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json()["userid"], 1)  # 空表自增
        m_warn.assert_called_once()
        self.assertIn("非法", m_warn.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
