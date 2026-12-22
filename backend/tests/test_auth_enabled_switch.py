#coding: utf8
"""AUTH_ENABLED 鉴权开关 + SECRET_KEY 自动生成/持久化（T4b）钉板。

产品决策：Meridian 是单人本地系统，默认 AUTH_ENABLED=false ——
所有 auth_required 端点自动以本地管理员放行，安全边界 = 127.0.0.1 绑定；
AUTH_ENABLED=true 时恢复现有 JWT 鉴权行为。

SECRET_KEY 为空时自动生成并持久化到 ~/.meridian/secret_key
（SECRET_KEY_FILE 可覆盖）：gunicorn workers=2 两个 worker 必须复用
同一密钥，否则 A 签发的 JWT 在 B 上验签失败。
"""

import os
import stat
import tempfile
import threading
import unittest
from pathlib import Path

from flask import Flask, g, jsonify

from app.api.research_api import bp_research
from app.auth import auth_required, generate_auth_token
from app.config import ensure_app_secret_key, resolve_secret_key


def _make_probe_app(**extra_config) -> Flask:
    app = Flask(__name__)
    app.config.update(
        SECRET_KEY="test-secret",
        TESTING=True,
        **extra_config,
    )

    @app.get("/probe")
    @auth_required
    def probe():
        return jsonify({"user_id": g.user_id, "is_admin": g.is_admin})

    return app


class AuthSwitchDefaultOffTestCase(unittest.TestCase):
    """默认（无 AUTH_ENABLED 配置/env）：无 token 也以本地管理员放行。"""

    def test_no_token_passes_as_local_admin(self):
        app = _make_probe_app()
        client = app.test_client()
        resp = client.get("/probe")
        self.assertEqual(resp.status_code, 200)
        payload = resp.get_json()
        self.assertEqual(payload["user_id"], 1)
        self.assertTrue(payload["is_admin"])

    def test_local_admin_identity_from_config(self):
        app = _make_probe_app(LOCAL_AUTH_USER_ID=42, LOCAL_AUTH_IS_ADMIN=False)
        resp = app.test_client().get("/probe")
        self.assertEqual(resp.status_code, 200)
        payload = resp.get_json()
        self.assertEqual(payload["user_id"], 42)
        self.assertFalse(payload["is_admin"])

    def test_auth_enabled_false_explicit_still_passes(self):
        app = _make_probe_app(AUTH_ENABLED=False)
        resp = app.test_client().get("/probe")
        self.assertEqual(resp.status_code, 200)


class AuthSwitchEnabledTestCase(unittest.TestCase):
    """AUTH_ENABLED=true：恢复现有 JWT 鉴权行为（缺 token 401 / 合法 200）。"""

    def test_no_token_returns_401_unauthorized_shape(self):
        app = _make_probe_app(AUTH_ENABLED=True)
        resp = app.test_client().get("/probe")
        self.assertEqual(resp.status_code, 401)
        payload = resp.get_json()
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["error"]["code"], "UNAUTHORIZED")

    def test_valid_token_passes_with_token_identity(self):
        app = _make_probe_app(AUTH_ENABLED=True)
        with app.app_context():
            token = generate_auth_token(user_id=7, is_admin=False)
        resp = app.test_client().get("/probe", headers={"Authorization": token})
        self.assertEqual(resp.status_code, 200)
        payload = resp.get_json()
        self.assertEqual(payload["user_id"], 7)
        self.assertFalse(payload["is_admin"])

    def test_research_endpoints_share_single_auth_shape(self):
        """research_api 鉴权去重后错误体统一为 auth.py 的 UNAUTHORIZED 形状。"""
        with tempfile.TemporaryDirectory() as tmpdir:
            app = Flask(__name__)
            app.config.update(
                BACKTEST_BASE_DIR=tmpdir,
                SECRET_KEY="test-secret",
                TESTING=True,
                AUTH_ENABLED=True,
            )
            app.register_blueprint(bp_research)
            resp = app.test_client().get("/api/research/items")
            self.assertEqual(resp.status_code, 401)
            payload = resp.get_json()
            self.assertFalse(payload["ok"])
            self.assertEqual(payload["error"]["code"], "UNAUTHORIZED")

    def test_login_endpoint_unaffected_by_switch(self):
        """AUTH_ENABLED=true 不影响 /api/login 端点本身（登录入口不经
        auth_required——它是取 token 的入口）。显式钉：开关打开时合法
        凭据仍 200 + token + admin 身份。"""
        from app.api.login_api import bp_login
        with tempfile.TemporaryDirectory() as tmpdir:
            app = Flask(__name__)
            app.config.update(
                LOCAL_AUTH_MOBILE="13800138000",
                LOCAL_AUTH_PASSWORD="pass123456",
                LOCAL_AUTH_IS_ADMIN=True,
                JWT_EXPIRES_HOURS=2,
                SECRET_KEY="test-secret",
                TESTING=True,
                AUTH_ENABLED=True,
                # 隔离 auth 库（同 test_login_api 基座）
                AUTH_DB_PATH=str(Path(tmpdir) / "auth.sqlite3"),
            )
            app.register_blueprint(bp_login)
            resp = app.test_client().post(
                "/api/login",
                data={"mobile": "13800138000", "password": "pass123456"},
            )
            self.assertEqual(resp.status_code, 200)
            payload = resp.get_json()
            self.assertIn("token", payload)
            self.assertTrue(payload["is_admin"])


class SecretKeyAutoGenerationTestCase(unittest.TestCase):
    """SECRET_KEY 为空 → 自动生成 + 落盘持久化（跨进程/worker 复用）。"""

    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()

    def tearDown(self):
        self._tmpdir.cleanup()

    def _key_file(self, name: str = "secret_key") -> Path:
        return Path(self._tmpdir.name) / name

    def test_empty_secret_key_generates_and_persists_file_0600(self):
        app = Flask(__name__)
        app.config.update(
            SECRET_KEY="",
            SECRET_KEY_FILE=str(self._key_file()),
            TESTING=True,
        )
        ensure_app_secret_key(app)
        key = app.config["SECRET_KEY"]
        self.assertTrue(key)
        path = self._key_file()
        self.assertTrue(path.is_file())
        mode = stat.S_IMODE(path.stat().st_mode)
        self.assertEqual(mode, 0o600)

    def test_existing_key_file_is_reused_not_overwritten(self):
        path = self._key_file()
        path.write_text("pre-existing-key", encoding="utf-8")
        app = Flask(__name__)
        app.config.update(SECRET_KEY="", SECRET_KEY_FILE=str(path), TESTING=True)
        ensure_app_secret_key(app)
        self.assertEqual(app.config["SECRET_KEY"], "pre-existing-key")
        self.assertEqual(path.read_text(encoding="utf-8"), "pre-existing-key")

    def test_non_empty_secret_key_is_left_untouched(self):
        path = self._key_file()
        app = Flask(__name__)
        app.config.update(SECRET_KEY="explicit-key", SECRET_KEY_FILE=str(path),
                          TESTING=True)
        ensure_app_secret_key(app)
        self.assertEqual(app.config["SECRET_KEY"], "explicit-key")
        self.assertFalse(path.exists())

    def test_two_app_inits_reuse_same_key(self):
        """模拟 gunicorn workers=2：两次初始化必须收敛到同一密钥。"""
        secret_key_file = str(self._key_file())
        keys = []
        for _ in range(2):
            app = Flask(__name__)
            app.config.update(SECRET_KEY="", SECRET_KEY_FILE=secret_key_file,
                              TESTING=True)
            ensure_app_secret_key(app)
            keys.append(app.config["SECRET_KEY"])
        self.assertEqual(keys[0], keys[1])
        self.assertTrue(keys[0])

    def test_concurrent_first_creation_converges(self):
        """并发首建（文件不存在时多线程同时生成）→ 全部收敛到落盘值。"""
        secret_key_file = str(self._key_file())
        results = []
        barrier = threading.Barrier(8)

        def worker():
            barrier.wait()
            results.append(
                resolve_secret_key(secret_key_file=secret_key_file))

        threads = [threading.Thread(target=worker) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(len(set(results)), 1)
        self.assertEqual(
            results[0], self._key_file().read_text(encoding="utf-8").strip())

    def test_parent_dir_created_with_0700(self):
        nested = Path(self._tmpdir.name) / "sub" / "secret_key"
        key = resolve_secret_key(secret_key_file=str(nested))
        self.assertTrue(key)
        self.assertEqual(stat.S_IMODE(nested.parent.stat().st_mode), 0o700)

    def test_secret_key_file_env_override(self):
        """SECRET_KEY_FILE env 覆盖默认 ~/.meridian/secret_key 路径。"""
        override = str(self._key_file("env_override_key"))
        os.environ["SECRET_KEY_FILE"] = override
        try:
            key = resolve_secret_key()
            self.assertTrue(key)
            self.assertEqual(
                Path(override).read_text(encoding="utf-8").strip(), key)
        finally:
            os.environ.pop("SECRET_KEY_FILE", None)

    def test_non_utf8_key_file_falls_back_with_warning(self):
        """密钥文件含非 UTF-8 字节 → 不抛（UnicodeDecodeError 是 ValueError），
        回退非空内存密钥并 warning——损坏文件不得把 create_app 启动打崩。"""
        path = self._key_file()
        path.write_bytes(b"\xff\xfe\x00binary")
        warnings = []
        key = resolve_secret_key(secret_key_file=str(path),
                                 warn=warnings.append)
        self.assertTrue(key)
        self.assertEqual(len(warnings), 1)
        self.assertIn("SECRET_KEY", warnings[0])

    def test_unwritable_home_falls_back_to_in_memory_key_with_warning(self):
        """HOME 不可写 → 不崩，回退进程内随机密钥并 warning。"""
        ro_home = Path(self._tmpdir.name) / "ro_home"
        ro_home.mkdir()
        os.chmod(ro_home, 0o500)  # r-x：不可写
        old_home = os.environ.get("HOME")
        os.environ["HOME"] = str(ro_home)
        warnings = []
        try:
            key = resolve_secret_key(warn=warnings.append)
        finally:
            if old_home is None:
                os.environ.pop("HOME", None)
            else:
                os.environ["HOME"] = old_home
            os.chmod(ro_home, 0o700)
        self.assertTrue(key)
        self.assertGreaterEqual(len(key), 32)
        self.assertEqual(len(warnings), 1)
        self.assertIn("SECRET_KEY", warnings[0])


if __name__ == "__main__":
    unittest.main()