# -*- coding: utf-8 -*-
"""/api/batch 安全加固测试：

1. scan/start 的 source_dir 路径收敛（与 strategies_api 共用
   app/api/path_guard 同一校验：项目根 + BATCH_SOURCE_DIR 允许根，
   realpath + commonpath）。越界 → 400 通用消息且不回显路径（含符号
   链接解析形态）；空值保持「服务端配置回落」语义不变。
2. 执行控制端点（run/rerun/start/stop）与 scan（语料扫描）admin 门槛：
   非 admin → 403 且零副作用（service 方法 assert_not_called，含 rerun
   的前置查库）。
3. 500 收口（审查补批）：13 个端点的未预期异常一律 500 JSON 通用文案
   （{"ok": False, "error": <通用文案>}），异常细节只进 logger.exception；
   crafted 4xx 保留路（BatchServiceError→400/409、StrategyNotFoundError
   →404、路径/日期/cash 校验→400）不在此表。

BatchService 一律 mock——零真实扫描、零子进程 spawn、零登记库写入。
"""
import json
import os
import tempfile
import unittest
from contextlib import ExitStack
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import jwt
from flask import Flask


class BatchApiTestCase(unittest.TestCase):
    """共用 fixture：tmp env 隔离 + Flask app + bp_batch + JWT auth 头。"""

    def setUp(self):
        # bp_batch 在 env 隔离之后再导入（对齐 test_batch_subset.py 先例）
        from app.api.batch_api import bp_batch
        self._tmp = tempfile.TemporaryDirectory()
        self.base_dir = Path(self._tmp.name)
        self._old_env = {}
        for key, value in (("BACKTEST_BASE_DIR", str(self.base_dir)),
                           ("BACKTEST_BATCH_DB_PATH",
                            str(self.base_dir / "batch.sqlite3"))):
            self._old_env[key] = os.environ.get(key)
            os.environ[key] = value
        app = Flask(__name__)
        app.config.update(
            DB_TYPE="sqlite",
            BACKTEST_BASE_DIR=str(self.base_dir),
            RQALPHA_BUNDLE_PATH=str(self.base_dir / "bundle"),
            SECRET_KEY="test-secret",
            # 允许根之一：指向临时目录（既有前端流程经该配置传语料目录）
            BATCH_SOURCE_DIR=str(self.base_dir / "corpus"),
            TESTING=True,
            # 本基座钉 403 admin 门槛语义：显式打开鉴权开关
            # （生产默认 AUTH_ENABLED=false 免登录）
            AUTH_ENABLED=True,
        )
        app.register_blueprint(bp_batch)
        self.app = app
        self.client = app.test_client()

    def tearDown(self):
        for key, value in self._old_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self._tmp.cleanup()

    def _headers(self, *, is_admin: bool = True) -> dict:
        token = jwt.encode(
            {"user_id": 1, "is_admin": is_admin,
             "exp": datetime.now(timezone.utc) + timedelta(hours=1)},
            self.app.config["SECRET_KEY"], algorithm="HS256")
        return {"Authorization": token}

    def _assert_no_path_echo(self, resp, *paths: str) -> None:
        body = resp.get_data(as_text=True)
        for path in paths:
            self.assertNotIn(path, body)
            # macOS /tmp、/etc 等符号链接解析形态也不得回显
            self.assertNotIn(os.path.realpath(path), body)

class BatchApiPathContainmentTestCase(BatchApiTestCase):
    """source_dir 路径收敛：允许根（项目根 + BATCH_SOURCE_DIR）子树外
    一律 400 通用消息且不回显路径；空值保持配置回落语义。"""

    def test_scan_outside_roots_returns_400_without_echo(self):
        with patch("app.batch.service.BatchService.scan") as m_scan:
            for source_dir in ("/etc", str(Path.home()),
                               str(self.base_dir / "elsewhere")):
                with self.subTest(source_dir=source_dir):
                    resp = self.client.post(
                        "/api/batch/scan",
                        json={"source_dir": source_dir},
                        headers=self._headers())
                    self.assertEqual(resp.status_code, 400)
                    payload = resp.get_json()
                    self.assertFalse(payload["ok"])
                    self.assertEqual(payload["error"], "路径超出允许目录")
                    self._assert_no_path_echo(resp, source_dir)
        # 400 全部在 API 层拦截，不得触达 service
        m_scan.assert_not_called()

    def test_start_outside_roots_returns_400_without_echo(self):
        with patch("app.batch.service.BatchService.start_batch") as m_start:
            for source_dir in ("/etc", str(Path.home()),
                               str(self.base_dir / "elsewhere")):
                with self.subTest(source_dir=source_dir):
                    resp = self.client.post(
                        "/api/batch/start",
                        json={"source_dir": source_dir},
                        headers=self._headers())
                    self.assertEqual(resp.status_code, 400)
                    payload = resp.get_json()
                    self.assertFalse(payload["ok"])
                    self.assertEqual(payload["error"], "路径超出允许目录")
                    self._assert_no_path_echo(resp, source_dir)
        m_start.assert_not_called()

    def test_scan_within_batch_source_dir_passes_resolved_path(self):
        corpus = self.base_dir / "corpus"
        corpus.mkdir(parents=True, exist_ok=True)
        with patch("app.batch.service.BatchService.scan",
                   return_value={"new": 0}) as m_scan:
            resp = self.client.post(
                "/api/batch/scan",
                json={"source_dir": str(corpus)},
                headers=self._headers())
        self.assertEqual(resp.status_code, 200)
        payload = resp.get_json()
        self.assertTrue(payload["ok"])
        # service 收到 realpath 归一后的路径；响应回显原始输入（既有契约）
        self.assertEqual(m_scan.call_args.args[0],
                         os.path.realpath(str(corpus)))
        self.assertEqual(payload["source_dir"], str(corpus))

    def test_start_within_batch_source_dir_passes_resolved_path(self):
        corpus = self.base_dir / "corpus"
        corpus.mkdir(parents=True, exist_ok=True)
        with patch("app.batch.service.BatchService.start_batch",
                   return_value={"ok": True,
                                 "message": "批量回测已在后台启动"}) as m_start:
            resp = self.client.post(
                "/api/batch/start",
                json={"source_dir": str(corpus)},
                headers=self._headers())
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.get_json()["ok"])
        self.assertEqual(m_start.call_args.kwargs["source_dir"],
                         os.path.realpath(str(corpus)))

    def test_empty_source_dir_keeps_config_fallback(self):
        # 空值/缺省 = 未传：scan 用配置 BATCH_SOURCE_DIR 并回显之；
        # start 传 None（service 端配置回落）——既有语义不回归
        with patch("app.batch.service.BatchService.scan",
                   return_value={"new": 0}) as m_scan:
            resp = self.client.post("/api/batch/scan", json={},
                                    headers=self._headers())
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(m_scan.call_args.args[0],
                         str(self.base_dir / "corpus"))
        self.assertEqual(resp.get_json()["source_dir"],
                         str(self.base_dir / "corpus"))

        with patch("app.batch.service.BatchService.start_batch",
                   return_value={"ok": True,
                                 "message": "批量回测已在后台启动"}) as m_start:
            resp = self.client.post("/api/batch/start", json={},
                                    headers=self._headers())
        self.assertEqual(resp.status_code, 200)
        self.assertIsNone(m_start.call_args.kwargs["source_dir"])


class BatchApiAdminGateTestCase(BatchApiTestCase):
    """执行控制端点 admin 门槛：run/rerun/start/stop 均需 admin
    （403 + "admin role required"，与 runs_api/strategy_files_api 写端点同款）；
    门槛先于一切业务逻辑——零副作用以 service 方法未被触达为证。
    补批（打磨批 A/B）：scan（语料扫描 = 文件系统遍历 + 登记写入）
    同门槛收编。"""

    def test_execution_endpoints_non_admin_returns_403(self):
        calls = {
            "run": lambda h: self.client.post(
                "/api/batch/strategies/s1/run", headers=h),
            "rerun": lambda h: self.client.post(
                "/api/batch/runs/no-such-run/rerun", headers=h),
            "start": lambda h: self.client.post(
                "/api/batch/start", json={}, headers=h),
            "stop": lambda h: self.client.post(
                "/api/batch/stop", headers=h),
        }
        non_admin = self._headers(is_admin=False)
        # 零副作用：403 不得触达 service（尤其 rerun 不得先 get_run 查库）
        with patch("app.batch.service.BatchService.rerun_strategy") as m_rerun, \
                patch("app.batch.service.BatchService.get_run") as m_get_run, \
                patch("app.batch.service.BatchService.start_batch") as m_start, \
                patch("app.batch.service.BatchService.stop_batch") as m_stop:
            for label, call in calls.items():
                with self.subTest(endpoint=label):
                    resp = call(non_admin)
                    self.assertEqual(resp.status_code, 403)
                    payload = resp.get_json()
                    self.assertFalse(payload["ok"])
                    self.assertEqual(payload["error"],
                                     "admin role required")
        for mock in (m_rerun, m_get_run, m_start, m_stop):
            mock.assert_not_called()

    def test_scan_non_admin_returns_403(self):
        # scan 门槛先于路径收敛与扫描：403 直回，service.scan 零触达
        with patch("app.batch.service.BatchService.scan") as m_scan:
            resp = self.client.post(
                "/api/batch/scan", json={"source_dir": "/etc"},
                headers=self._headers(is_admin=False))
        self.assertEqual(resp.status_code, 403)
        payload = resp.get_json()
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["error"], "admin role required")
        m_scan.assert_not_called()


# 泄漏特征（与 test_api_error_containment.py 同一口径）：驱动字样/异常
# 类名/绝对路径——响应体出现任一即判泄漏
_LEAK_MARKERS = ("sqlite", "SQLite", "OperationalError", "Traceback",
                 "/private", "/Users", "/data", "/tmp", "/")


class BatchApi500ContainmentTestCase(BatchApiTestCase):
    """500 收口表驱动钉（审查补批）：未预期异常（带泄漏特征：绝对路径/
    异常类名/SQL 字样）→ 一律 500 + 通用文案 + logger.exception 恰一次；
    响应体经精确等值 + 泄漏特征双重断言。stop 原无通用 500 路（未预期
    异常穿透为 Flask 默认 HTML 500）——本批同款补口后入表。"""

    @staticmethod
    def _leaky() -> OSError:
        # 带泄漏特征的异常原文（模拟 DB/路径错误经 f-string 回显的旧形态）
        return OSError(
            "sqlite3.OperationalError: no such table: batch_runs "
            "(/private/var/lib/meridian/batch.sqlite3)")

    def test_unexpected_exception_500_generic_table(self):
        import app.api.batch_api as batch_api
        from app.batch.service import BatchService
        leaky = self._leaky()
        cases = [
            # (期望通用文案, method, url, 请求 kwargs, service 补丁表)
            # 补丁值 = 异常实例 → side_effect；其余 → return_value
            ("扫描失败", "post", "/api/batch/scan", {"json": {}},
             {"scan": leaky}),
            ("清单查询失败", "get", "/api/batch/strategies", {},
             {"list_strategies": leaky}),
            ("报告查询失败", "get", "/api/batch/runs/r1/report", {},
             {"get_run": leaky}),
            ("日志读取失败", "get", "/api/batch/runs/r1/log", {},
             {"get_run_log": leaky}),
            ("源码读取失败", "get", "/api/batch/strategies/s1/source", {},
             {"get_strategy_source": leaky}),
            ("运行历史查询失败", "get", "/api/batch/strategies/s1/runs", {},
             {"get_strategy_runs": leaky}),
            ("汇总查询失败", "get", "/api/batch/summary", {},
             {"summary": leaky}),
            ("回测结果查询失败", "get", "/api/batch/runs", {},
             {"list_runs": leaky}),
            ("触发回测失败", "post", "/api/batch/strategies/s1/run", {},
             {"rerun_strategy": leaky}),
            # rerun 前置 get_run 须返回行（否则 404 先回）——仅
            # rerun_strategy 触雷
            ("触发重跑失败", "post", "/api/batch/runs/r1/rerun", {},
             {"get_run": {"strategy_id": "s1"}, "rerun_strategy": leaky}),
            ("启动批量回测失败", "post", "/api/batch/start", {"json": {}},
             {"start_batch": leaky}),
            ("批量停止失败", "post", "/api/batch/stop", {},
             {"stop_batch": leaky}),
            ("进度查询失败", "get", "/api/batch/progress", {},
             {"progress": leaky}),
        ]
        for expected, method, url, kwargs, service_patches in cases:
            with self.subTest(endpoint=url):
                with ExitStack() as stack:
                    logged = stack.enter_context(
                        patch.object(batch_api.logger, "exception"))
                    for name, val in service_patches.items():
                        if isinstance(val, BaseException):
                            stack.enter_context(patch.object(
                                BatchService, name, side_effect=val))
                        else:
                            stack.enter_context(patch.object(
                                BatchService, name, return_value=val))
                    resp = getattr(self.client, method)(
                        url, headers=self._headers(), **kwargs)
                self.assertEqual(resp.status_code, 500)
                payload = resp.get_json()
                self.assertFalse(payload["ok"])
                self.assertEqual(payload["error"], expected)
                dumped = json.dumps(payload, ensure_ascii=False)
                for marker in _LEAK_MARKERS:
                    self.assertNotIn(
                        marker, dumped, f"响应体泄漏异常细节: {dumped}")
                self.assertNotRegex(dumped, r"\w+(Error|Exception)\b", dumped)
                logged.assert_called_once()


if __name__ == "__main__":
    unittest.main()
