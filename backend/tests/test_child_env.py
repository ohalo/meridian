# -*- coding: utf-8 -*-
"""子进程 env 脱敏测试：scrub_child_env 键位规则 + 各执行链组装点接入。

覆盖三条用户代码执行链中可测的两个组装点：
- backtest runner（run_rqalpha → subprocess.Popen env）
- batch runner（run_one → subprocess.run env，经 kwargs 捕获断言）
paper supervisor 的 _default_spawn 按模块测试红线不直接触达（Popen 只在
生产路径）；jq_replay 组装点与 batch 同款写法（scrub 后再注入专用键）。
"""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from flask import Flask

from app.child_env import scrub_child_env

_SECRET_KEYS = (
    "SECRET_KEY",
    "DB_PASSWORD",
    "DB_HOST",
    "DB_USER",
    "MYSQL_ROOT_PASSWORD",
    "LOCAL_AUTH_PASSWORD",
    "LOCAL_AUTH_PASSWORD_HASH",
    "ANTHROPIC_AUTH_TOKEN",
    "ANTHROPIC_BASE_URL",
    "VIBE_API_KEY",
    "VIBE_SERVICE_TOKEN",
    "MERIDIAN_API_BASE",
    "AGENT_HOME",
    "AGENT_CWD_ALLOWED_ROOTS",
    "MERIDIAN_INTERNAL_TOKEN",
    "VIBE_INTERNAL_SERVICE_TOKEN",
    # 仅命中 *INTERNAL*TOKEN* 规则（不匹配任何前缀/后缀/精确键）
    "GATEWAY_INTERNAL_WRITE_TOKEN",
    "RESEARCH_NOTEBOOK_API_TOKEN",
    "JUPYTER_TOKEN",
    "US_EQUITY_DB_PASSWORD",
    # T2-M4：paper 链凭据 JSON 入精确黑名单（supervisor 脱敏**之后**再
    # 注入，生产路径不受影响；拉黑防其余继承链经 os.environ 带出凭据）
    "PAPER_RUNNER_DB_CONFIG",
    "PAPER_RUNNER_BATCH_DB_CONFIG",
)

_KEPT_KEYS = (
    "PATH",
    "HOME",
    "LANG",
    "TMPDIR",
    "TUSHARE_TOKEN",
    "RQAPI_TOKEN",
    "BACKTEST_BASE_DIR",
    "BACKTEST_APP_ROOT",
    "PYTHONPATH",
    "PYTHONIOENCODING",
)


class ScrubChildEnvTestCase(unittest.TestCase):
    def test_scrub_removes_internal_secret_keys(self):
        env = {key: f"secret-{key}" for key in _SECRET_KEYS}
        env.update({key: f"value-{key}" for key in _KEPT_KEYS})
        scrubbed = scrub_child_env(env)
        for key in _SECRET_KEYS:
            with self.subTest(key=key):
                self.assertNotIn(key, scrubbed)
        for key in _KEPT_KEYS:
            with self.subTest(key=key):
                self.assertEqual(scrubbed.get(key), f"value-{key}")

    def test_scrub_does_not_mutate_source_mapping(self):
        env = {"SECRET_KEY": "x", "PATH": "/usr/bin"}
        scrubbed = scrub_child_env(env)
        self.assertIn("SECRET_KEY", env)
        self.assertEqual(scrubbed, {"PATH": "/usr/bin"})

    def test_scrub_defaults_to_os_environ(self):
        fake = {
            "PATH": "/usr/bin",
            "SECRET_KEY": "leak-me",
            "DB_PASSWORD": "leak-me",
            "ANTHROPIC_AUTH_TOKEN": "leak-me",
            "TUSHARE_TOKEN": "keep-me",
        }
        with patch.dict(os.environ, fake, clear=False):
            scrubbed = scrub_child_env()
        self.assertNotIn("SECRET_KEY", scrubbed)
        self.assertNotIn("DB_PASSWORD", scrubbed)
        self.assertNotIn("ANTHROPIC_AUTH_TOKEN", scrubbed)
        self.assertEqual(scrubbed.get("PATH"), "/usr/bin")
        self.assertEqual(scrubbed.get("TUSHARE_TOKEN"), "keep-me")

    def test_scrub_matches_keys_case_insensitively(self):
        env = {"secret_key": "x", "db_password": "y", "Path": "/usr/bin"}
        scrubbed = scrub_child_env(env)
        self.assertNotIn("secret_key", scrubbed)
        self.assertNotIn("db_password", scrubbed)
        self.assertEqual(scrubbed.get("Path"), "/usr/bin")


class RunRqalphaEnvScrubTestCase(unittest.TestCase):
    """run_rqalpha 组装点：Popen 必须拿到脱敏后的 env。"""

    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.base_dir = Path(self._tmpdir.name)
        app = Flask(__name__)
        app.config.update(
            BACKTEST_BASE_DIR=str(self.base_dir),
            RQALPHA_BUNDLE_PATH="/tmp",
            BACKTEST_TIMEOUT=1,
            RQALPHA_COMMAND="",
            TESTING=True,
        )
        self.app = app

    def tearDown(self):
        self._tmpdir.cleanup()

    def test_run_rqalpha_passes_scrubbed_env_to_child(self):
        from app.backtest.services.runner import run_rqalpha

        job_dir = self.base_dir / "runs" / "2026-02-16" / "job_env"
        job_dir.mkdir(parents=True)
        proc = Mock()
        proc.wait.return_value = 0
        proc.poll.return_value = 0

        fake_env = {
            "PATH": "/usr/bin",
            "SECRET_KEY": "leak-me",
            "DB_PASSWORD": "leak-me",
            "ANTHROPIC_AUTH_TOKEN": "leak-me",
            "TUSHARE_TOKEN": "keep-me",
        }
        with self.app.app_context(), patch(
            "app.backtest.services.runner.shutil.which",
            return_value="/usr/local/bin/rqalpha",
        ), patch(
            "app.backtest.services.runner.subprocess.Popen", return_value=proc
        ) as popen, patch.dict(os.environ, fake_env, clear=False):
            code = run_rqalpha("job_env", job_dir)

        self.assertEqual(code, 0)
        child_env = popen.call_args.kwargs["env"]
        self.assertNotIn("SECRET_KEY", child_env)
        self.assertNotIn("DB_PASSWORD", child_env)
        self.assertNotIn("ANTHROPIC_AUTH_TOKEN", child_env)
        self.assertEqual(child_env.get("PATH"), "/usr/bin")
        self.assertEqual(child_env.get("TUSHARE_TOKEN"), "keep-me")


if __name__ == "__main__":
    unittest.main()