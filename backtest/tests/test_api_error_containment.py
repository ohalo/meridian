# -*- coding: utf-8 -*-
"""API 异常消息泄漏收口（500/未知异常路）。

原实现把 str(exc) 原文 f-string 进响应体——DB 错误/绝对路径/pymysql
细节外泄。收口后：响应只回通用 message（端点既有错误码结构不变），
细节走 logger.exception。4xx 的用户可操作提示（参数说明/冲突消息）
原样保留：paper 的 PaperServiceError→400、market_data/agent 的
RuntimeError 冲突→409、internal 的 BatchServiceError→409、fix 的
ValueError→400、agent 的 cwd 越界→400 固定文案（_CWD_DENIED_MSG，
T1 规矩不动）。

每端点触发一个必然抛错的输入路径（服务层打桩抛带泄漏特征的异常），
断言响应体不含异常类名/路径特征（sqlite/OperationalError/"/" 等）。

补批（审计项彻底关闭）：paper_api 其余 7 处孪生 500、internal_api
batch/stop 的 409 未知路、market_data_api 其余 18 处兜底 500 与
minute-kline 502 details（含新浪 fetcher 上游原文回显）一并收口。

再补批（打磨批 A/B）：vibe_api 8 处上游异常回显（7×str(exc) +
health f-string，统一 502 通用文案）与 batch service 源码不可读路
（BatchServiceError 消息不再带 OSError 原文的绝对路径）收口。
"""
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import jwt
import requests as _requests
from flask import Flask

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# 泄漏特征：驱动字样/异常类名/绝对路径——响应体出现任一即判泄漏
_LEAK_MARKERS = ("sqlite", "SQLite", "OperationalError", "Traceback",
                 "/private", "/Users", "/data", "/tmp", "/")


def _leaky_exc() -> OSError:
    """必然抛错路径用的「带泄漏特征」异常（模拟 DB/驱动错误原文）。

    用 OSError 而非 RuntimeError/ValueError：后两者在部分端点是保留的
    4xx 分支（冲突/校验消息原文回响应），走不到 500/未知异常收口路。
    """
    return OSError(
        "sqlite3.OperationalError: no such table: paper_positions"
        " in /private/var/lib/meridian/.local_storage/paper.sqlite3")


class _BoomSubmitTM:
    """TaskManager 打桩：submit_task 必抛带泄漏特征的异常。

    get_task_status 返回 failed 任务，供 retry_task 端点走到提交路。
    """

    db_config_dict = {}

    def get_task_status(self, task_id):
        return {"task_id": task_id, "status": "failed",
                "task_type": "incremental"}

    def submit_task(self, *args, **kwargs):
        raise _leaky_exc()


def _make_app(blueprint, **extra_config):
    app = Flask(__name__)
    app.config.update(SECRET_KEY="test-secret", TESTING=True, **extra_config)
    app.register_blueprint(blueprint)
    return app


def _auth_headers(app, is_admin=True):
    token = jwt.encode(
        {"user_id": 1, "is_admin": is_admin,
         "exp": datetime.now(timezone.utc) + timedelta(hours=1)},
        app.config["SECRET_KEY"], algorithm="HS256")
    return {"Authorization": token}


def _assert_generic(test, resp, expected_error):
    """断言：错误码结构不变 + error 为通用文案 + 响应体无泄漏特征。"""
    body = resp.get_json()
    test.assertEqual(body.get("error"), expected_error)
    dumped = json.dumps(body, ensure_ascii=False)
    for marker in _LEAK_MARKERS:
        test.assertNotIn(marker, dumped, f"响应体泄漏异常细节: {dumped}")
    test.assertNotRegex(dumped, r"\w+(Error|Exception)\b", dumped)


class PaperApiContainmentTest(unittest.TestCase):
    """paper_api：全部 500/未知异常路收口（run/positions/trades + 补批
    7 处孪生 500）；4xx crafted 消息（PaperServiceError→400/404）保留。"""

    def setUp(self):
        from app.api.paper_api import bp_paper
        self.app = _make_app(bp_paper)
        self.client = self.app.test_client()
        self.headers = _auth_headers(self.app)

    def _boom_service(self):
        import app.api.paper_api as paper_api

        class _BoomService:
            def get_account(self, account_id):
                return {"id": account_id}

            def list_accounts(self, *args, **kwargs):
                raise _leaky_exc()

            def create_account(self, *args, **kwargs):
                raise _leaky_exc()

            def delete_account(self, *args, **kwargs):
                raise _leaky_exc()

            def get_positions(self, *args, **kwargs):
                raise _leaky_exc()

            def get_trades(self, *args, **kwargs):
                raise _leaky_exc()

            def get_equity(self, *args, **kwargs):
                raise _leaky_exc()

            def get_runs(self, *args, **kwargs):
                raise _leaky_exc()

            def get_intraday(self, *args, **kwargs):
                raise _leaky_exc()

            def stop_runner(self, *args, **kwargs):
                raise _leaky_exc()

            def start_background_run(self, *args, **kwargs):
                raise _leaky_exc()

        return paper_api, _BoomService()

    def test_run_500_generic(self):
        paper_api, fake = self._boom_service()
        with patch.object(paper_api, "_service", return_value=fake), \
                patch.object(paper_api, "is_account_busy",
                             return_value=False), \
                patch.object(paper_api.logger, "exception") as logged:
            resp = self.client.post("/api/paper/accounts/a1/run", json={},
                                    headers=self.headers)
        self.assertEqual(resp.status_code, 500)
        _assert_generic(self, resp, "触发运行失败")
        logged.assert_called_once()   # 细节进日志（且不回响应）

    def test_positions_500_generic(self):
        paper_api, fake = self._boom_service()
        with patch.object(paper_api, "_service", return_value=fake), \
                patch.object(paper_api.logger, "exception") as logged:
            resp = self.client.get("/api/paper/accounts/a1/positions",
                                   headers=self.headers)
        self.assertEqual(resp.status_code, 500)
        _assert_generic(self, resp, "持仓查询失败")
        logged.assert_called_once()

    def test_trades_500_generic(self):
        paper_api, fake = self._boom_service()
        with patch.object(paper_api, "_service", return_value=fake), \
                patch.object(paper_api.logger, "exception") as logged:
            resp = self.client.get("/api/paper/accounts/a1/trades",
                                   headers=self.headers)
        self.assertEqual(resp.status_code, 500)
        _assert_generic(self, resp, "成交查询失败")
        logged.assert_called_once()

    # ---- 补批：其余 7 处孪生 500 ----

    def test_list_accounts_500_generic(self):
        paper_api, fake = self._boom_service()
        with patch.object(paper_api, "_service", return_value=fake), \
                patch.object(paper_api.logger, "exception") as logged:
            resp = self.client.get("/api/paper/accounts", headers=self.headers)
        self.assertEqual(resp.status_code, 500)
        _assert_generic(self, resp, "账户列表查询失败")
        logged.assert_called_once()

    def test_create_account_500_generic(self):
        paper_api, fake = self._boom_service()
        with patch.object(paper_api, "_service", return_value=fake), \
                patch.object(paper_api.logger, "exception") as logged:
            resp = self.client.post("/api/paper/accounts", json={},
                                    headers=self.headers)
        self.assertEqual(resp.status_code, 500)
        _assert_generic(self, resp, "账户创建失败")
        logged.assert_called_once()

    def test_delete_account_500_generic(self):
        paper_api, fake = self._boom_service()
        with patch.object(paper_api, "_service", return_value=fake), \
                patch.object(paper_api, "is_account_busy",
                             return_value=False), \
                patch.object(paper_api.logger, "exception") as logged:
            resp = self.client.delete("/api/paper/accounts/a1",
                                      headers=self.headers)
        self.assertEqual(resp.status_code, 500)
        _assert_generic(self, resp, "账户删除失败")
        logged.assert_called_once()

    def test_equity_500_generic(self):
        paper_api, fake = self._boom_service()
        with patch.object(paper_api, "_service", return_value=fake), \
                patch.object(paper_api.logger, "exception") as logged:
            resp = self.client.get("/api/paper/accounts/a1/equity",
                                   headers=self.headers)
        self.assertEqual(resp.status_code, 500)
        _assert_generic(self, resp, "净值查询失败")
        logged.assert_called_once()

    def test_runs_500_generic(self):
        paper_api, fake = self._boom_service()
        with patch.object(paper_api, "_service", return_value=fake), \
                patch.object(paper_api.logger, "exception") as logged:
            resp = self.client.get("/api/paper/accounts/a1/runs",
                                   headers=self.headers)
        self.assertEqual(resp.status_code, 500)
        _assert_generic(self, resp, "运行记录查询失败")
        logged.assert_called_once()

    def test_intraday_500_generic(self):
        paper_api, fake = self._boom_service()
        with patch.object(paper_api, "_service", return_value=fake), \
                patch.object(paper_api.logger, "exception") as logged:
            resp = self.client.get("/api/paper/accounts/a1/intraday",
                                   headers=self.headers)
        self.assertEqual(resp.status_code, 500)
        _assert_generic(self, resp, "盘中数据查询失败")
        logged.assert_called_once()

    def test_stop_runner_500_generic(self):
        paper_api, fake = self._boom_service()
        with patch.object(paper_api, "_service", return_value=fake), \
                patch.object(paper_api.logger, "exception") as logged:
            resp = self.client.post("/api/paper/accounts/a1/runner/stop",
                                    headers=self.headers)
        self.assertEqual(resp.status_code, 500)
        _assert_generic(self, resp, "停止请求失败")
        logged.assert_called_once()

    def test_stop_runner_not_found_404_preserved(self):
        # 404 = PaperServiceError crafted 消息（用户可操作）→ 不糊
        import app.api.paper_api as paper_api
        from app.paper.service import PaperServiceError

        class _NotFoundService:
            def stop_runner(self, account_id):
                raise PaperServiceError(f"账户不存在: {account_id}")

        with patch.object(paper_api, "_service",
                          return_value=_NotFoundService()):
            resp = self.client.post("/api/paper/accounts/a1/runner/stop",
                                    headers=self.headers)
        self.assertEqual(resp.status_code, 404)
        self.assertEqual(resp.get_json()["error"], "账户不存在: a1")


class MarketDataApiContainmentTest(unittest.TestCase):
    """market_data_api：cron 配置 GET/PUT、vnpy cancel/import 的 500 路收口
    + 补批（其余 18 处兜底 500、minute-kline 502 details、新浪原文回显）。"""

    def setUp(self):
        from app.api.market_data_api import bp_market_data
        self.app = _make_app(bp_market_data)
        self.client = self.app.test_client()
        self.headers = _auth_headers(self.app)
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self._old_bundle = os.environ.get("RQALPHA_BUNDLE_PATH")
        os.environ["RQALPHA_BUNDLE_PATH"] = self._tmp.name

    def tearDown(self):
        if self._old_bundle is None:
            os.environ.pop("RQALPHA_BUNDLE_PATH", None)
        else:
            os.environ["RQALPHA_BUNDLE_PATH"] = self._old_bundle

    def test_cron_config_get_500_generic(self):
        import app.api.market_data_api as md
        with patch.object(md, "get_db_connection",
                          side_effect=_leaky_exc()), \
                patch.object(md.logger, "exception") as logged:
            resp = self.client.get("/api/market-data/cron/config",
                                   headers=self.headers)
        self.assertEqual(resp.status_code, 500)
        _assert_generic(self, resp, "读取定时任务配置失败")
        logged.assert_called_once()

    def test_cron_config_put_500_generic(self):
        import app.api.market_data_api as md
        body = {"enabled": True, "cron_expression": "0 4 1 * *",
                "task_type": "full"}
        with patch.object(md, "get_db_connection",
                          side_effect=_leaky_exc()), \
                patch.object(md.logger, "exception") as logged:
            resp = self.client.put("/api/market-data/cron/config", json=body,
                                   headers=self.headers)
        self.assertEqual(resp.status_code, 500)
        _assert_generic(self, resp, "更新定时任务配置失败")
        logged.assert_called_once()

    def test_vnpy_cancel_500_generic(self):
        import app.api.market_data_api as md
        with patch.object(md, "get_task_manager",
                          side_effect=_leaky_exc()), \
                patch.object(md.logger, "exception") as logged:
            resp = self.client.post("/api/market-data/vnpy/cancel/t1",
                                    headers=self.headers)
        self.assertEqual(resp.status_code, 500)
        _assert_generic(self, resp, "取消任务失败")
        logged.assert_called_once()

    def _seed_bundle_files(self):
        bundle = Path(self._tmp.name)
        (bundle / "futures.h5").write_bytes(b"x")
        (bundle / "instruments.pk").write_bytes(b"x")

    def test_vnpy_import_500_generic(self):
        import app.api.market_data_api as md
        self._seed_bundle_files()
        with patch.object(md, "get_task_manager",
                          side_effect=_leaky_exc()), \
                patch.object(md.logger, "exception") as logged:
            resp = self.client.post("/api/market-data/vnpy/import",
                                    headers=self.headers)
        self.assertEqual(resp.status_code, 500)
        _assert_generic(self, resp, "触发导入失败")
        logged.assert_called_once()

    def test_vnpy_import_conflict_409_preserved(self):
        # 409 = 用户可操作冲突（task_manager 的 crafted 消息）→ 不糊
        import app.api.market_data_api as md
        self._seed_bundle_files()

        class _BusyTM:
            def submit_task(self, *args, **kwargs):
                raise RuntimeError("已有任务正在运行，请等待完成后再试")

        with patch.object(md, "get_task_manager", return_value=_BusyTM()):
            resp = self.client.post("/api/market-data/vnpy/import",
                                    headers=self.headers)
        self.assertEqual(resp.status_code, 409)
        self.assertEqual(resp.get_json()["error"],
                         "已有任务正在运行，请等待完成后再试")

    # ---- 补批：其余 18 处兜底 500 + minute-kline 502 details ----

    def test_db_backed_endpoints_500_generic(self):
        # 走 get_db_connection 的 7 个端点（含 _ensure_market_data_schema 路）
        import app.api.market_data_api as md
        cases = [
            ("get", "/api/market-data/overview", "数据总览查询失败"),
            ("get", "/api/market-data/tasks/t1/logs", "查询任务日志失败"),
            ("delete", "/api/market-data/logs", "清空日志失败"),
            ("get", "/api/market-data/logs", "查询日志失败"),
            ("get", "/api/market-data/cron/logs", "查询 cron 日志失败"),
            ("get", "/api/market-data/cron/logs/1", "查询 cron 日志详情失败"),
            ("get", "/api/market-data/vnpy/stats", "查询期货统计失败"),
        ]
        for method, path, expected in cases:
            with self.subTest(path=path):
                with patch.object(md, "get_db_connection",
                                  side_effect=_leaky_exc()), \
                        patch.object(md.logger, "exception") as logged:
                    resp = getattr(self.client, method)(path,
                                                        headers=self.headers)
                self.assertEqual(resp.status_code, 500)
                _assert_generic(self, resp, expected)
                logged.assert_called_once()

    def test_task_manager_endpoints_500_generic(self):
        import app.api.market_data_api as md
        cases = [
            ("/api/market-data/tasks/running", "查询运行中任务失败"),
            ("/api/market-data/tasks/t1", "查询任务状态失败"),
            ("/api/market-data/vnpy/running-task", "查询导入任务失败"),
        ]
        for path, expected in cases:
            with self.subTest(path=path):
                with patch.object(md, "get_task_manager",
                                  side_effect=_leaky_exc()), \
                        patch.object(md.logger, "exception") as logged:
                    resp = self.client.get(path, headers=self.headers)
                self.assertEqual(resp.status_code, 500)
                _assert_generic(self, resp, expected)
                logged.assert_called_once()

    def test_submit_endpoints_500_generic(self):
        # submit_task 抛泄漏异常 → 兜底 500 收口（RuntimeError→409 保留路不受扰）
        import app.api.market_data_api as md
        cases = [
            ("/api/market-data/analyze", {"source": "manual"}, "触发分析失败"),
            ("/api/market-data/download/incremental", {"force": True},
             "触发增量更新失败"),
            ("/api/market-data/download/full", {"force": True},
             "触发全量下载失败"),
            ("/api/market-data/tasks/t1/retry", None, "重试任务失败"),
        ]
        for path, body, expected in cases:
            with self.subTest(path=path):
                with patch.object(md, "get_task_manager",
                                  return_value=_BoomSubmitTM()), \
                        patch.object(md.logger, "exception") as logged:
                    resp = self.client.post(path, json=body,
                                            headers=self.headers)
                self.assertEqual(resp.status_code, 500)
                _assert_generic(self, resp, expected)
                logged.assert_called_once()

    def test_etf_nav_status_500_generic(self):
        import app.api.market_data_api as md
        import app.market_data.services.etf_nav_service as ens
        with patch.object(ens.EtfNavService, "get_status",
                          side_effect=_leaky_exc()), \
                patch.object(md.logger, "exception") as logged:
            resp = self.client.get("/api/market-data/etf-nav/status",
                                   headers=self.headers)
        self.assertEqual(resp.status_code, 500)
        _assert_generic(self, resp, "查询 ETF 净值状态失败")
        logged.assert_called_once()

    def test_etf_submit_endpoints_500_generic(self):
        # start_update_nav/start_rebuild_candidates 内部走 task_manager
        import app.api.market_data_api as md
        import app.market_data.task_manager as tm_mod
        cases = [
            ("/api/market-data/etf-nav/update", "触发净值更新失败"),
            ("/api/market-data/etf-candidates/rebuild", "触发候选池重建失败"),
        ]
        for path, expected in cases:
            with self.subTest(path=path):
                with patch.object(tm_mod, "get_task_manager",
                                  return_value=_BoomSubmitTM()), \
                        patch.object(md.logger, "exception") as logged:
                    resp = self.client.post(path, json={},
                                            headers=self.headers)
                self.assertEqual(resp.status_code, 500)
                _assert_generic(self, resp, expected)
                logged.assert_called_once()

    def test_refresh_vnpy_stats_500_generic(self):
        import app.api.market_data_api as md
        with patch.object(md, "_refresh_vnpy_stats_to_db",
                          side_effect=_leaky_exc()), \
                patch.object(md.logger, "exception") as logged:
            resp = self.client.post("/api/market-data/vnpy/refresh-stats",
                                    headers=self.headers)
        self.assertEqual(resp.status_code, 500)
        _assert_generic(self, resp, "刷新统计失败")
        logged.assert_called_once()

    def test_refresh_vnpy_stats_conflict_409_preserved(self):
        # GET_LOCK 互斥冲突（crafted 消息）→ 409 原文保留（对齐其他提交端点）
        import app.api.market_data_api as md
        msg = "刷新统计正在进行中，请稍后重试"
        with patch.object(md, "_refresh_vnpy_stats_to_db",
                          side_effect=RuntimeError(msg)):
            resp = self.client.post("/api/market-data/vnpy/refresh-stats",
                                    headers=self.headers)
        self.assertEqual(resp.status_code, 409)
        self.assertEqual(resp.get_json()["error"], msg)

    def test_minute_kline_502_details_generic(self):
        # sina 网络级异常（泄漏特征）→ details 通用文案；
        # eastmoney 数据级 ValueError（crafted）→ 原文保留
        import app.api.market_data_api as md
        with patch.object(md, "_fetch_minute_kline_sina",
                          side_effect=_leaky_exc()), \
                patch.object(md, "_fetch_minute_kline_eastmoney",
                             side_effect=ValueError("东财未返回分钟数据")), \
                patch.object(md.logger, "exception") as logged:
            resp = self.client.get("/api/market-data/minute-kline"
                                   "?symbol=600999&scale=5",
                                   headers=self.headers)
        self.assertEqual(resp.status_code, 502)
        body = resp.get_json()
        self.assertEqual(body["error"], "分钟数据源均不可用")
        self.assertEqual(body["details"],
                         ["sina: 获取失败", "eastmoney: 东财未返回分钟数据"])
        dumped = json.dumps(body, ensure_ascii=False)
        for marker in _LEAK_MARKERS:
            self.assertNotIn(marker, dumped, f"响应体泄漏异常细节: {dumped}")
        # 仅收口路（sina 网络级异常）进日志；ValueError 保留路的原文
        # 本就回显在 details 里，用户可见，无需另记
        logged.assert_called_once()

    def test_sina_fetcher_error_no_raw_echo(self):
        # 上游非列表响应原文不得进异常消息（会经 502 details 回显）
        import app.api.market_data_api as md
        secret_payload = {"leak": "/private/var/lib/meridian/secret-token"}
        with patch.object(md, "_http_get_json", return_value=secret_payload):
            with self.assertRaises(ValueError) as cm:
                md._fetch_minute_kline_sina("sh600519", 5, 10)
        self.assertNotIn("/private", str(cm.exception))
        self.assertNotIn("secret-token", str(cm.exception))


class AgentApiContainmentTest(unittest.TestCase):
    """agent_api：提交/续跑的 500 路收口；400/409 语义保留（T1 规矩）。"""

    def setUp(self):
        import app.api.agent_api as agent_api
        self.agent_api = agent_api
        self.runner = agent_api.runner
        self.app = _make_app(agent_api.bp_agent)
        self.client = self.app.test_client()
        self.headers = _auth_headers(self.app)

    def test_submit_500_generic(self):
        with patch.object(self.runner, "submit_task",
                          side_effect=_leaky_exc()), \
                patch.object(self.agent_api.logger, "exception") as logged:
            resp = self.client.post("/api/agent/tasks",
                                    json={"prompt": "p"},
                                    headers=self.headers)
        self.assertEqual(resp.status_code, 500)
        _assert_generic(self, resp, "任务提交失败")
        logged.assert_called_once()

    def test_submit_conflict_409_preserved(self):
        # runner 层 crafted 冲突消息（并发上限）→ 409 原文保留
        msg = "并发已达上限（2）——等任务完成或取消后再试"
        with patch.object(self.runner, "submit_task",
                          side_effect=RuntimeError(msg)):
            resp = self.client.post("/api/agent/tasks",
                                    json={"prompt": "p"},
                                    headers=self.headers)
        self.assertEqual(resp.status_code, 409)
        self.assertEqual(resp.get_json()["error"], msg)

    def test_continue_500_generic(self):
        with patch.object(self.runner, "continue_task",
                          side_effect=_leaky_exc()), \
                patch.object(self.agent_api.logger, "exception") as logged:
            resp = self.client.post("/api/agent/tasks/t1/continue", json={},
                                    headers=self.headers)
        self.assertEqual(resp.status_code, 500)
        _assert_generic(self, resp, "续跑失败")
        logged.assert_called_once()


class InternalApiContainmentTest(unittest.TestCase):
    """internal_api：batch start/rerun 的 409 未知路收口 + fix 的 500 收口；
    BatchServiceError/ValueError crafted 消息保留。"""

    TOKEN = "test-service-token"

    def setUp(self):
        from app.api.internal_api import bp_internal
        self.app = _make_app(bp_internal, VIBE_SERVICE_TOKEN=self.TOKEN)
        self.client = self.app.test_client()
        self.headers = {"X-Meridian-Service-Token": self.TOKEN}

    def _patch_service(self, exc):
        import app.api.internal_api as internal_api

        class _BoomBatch:
            def start_batch(self, **kwargs):
                raise exc

            def stop_batch(self, **kwargs):
                raise exc

            def rerun_strategy(self, strategy_id):
                raise exc

        return internal_api, patch.object(internal_api, "BatchService",
                                          return_value=_BoomBatch())

    def test_batch_start_unknown_409_generic(self):
        internal_api, patcher = self._patch_service(_leaky_exc())
        with patcher, patch.object(internal_api.logger, "exception") as logged:
            resp = self.client.post("/api/internal/batch/start", json={},
                                    headers=self.headers)
        self.assertEqual(resp.status_code, 409)
        _assert_generic(self, resp, "启动批量回测失败")
        logged.assert_called_once()

    def test_batch_start_conflict_409_preserved(self):
        from app.batch.service import BatchServiceError
        internal_api, patcher = self._patch_service(
            BatchServiceError("已有批量回测在执行中"))
        with patcher:
            resp = self.client.post("/api/internal/batch/start", json={},
                                    headers=self.headers)
        self.assertEqual(resp.status_code, 409)
        self.assertEqual(resp.get_json()["error"], "已有批量回测在执行中")

    def test_strategy_rerun_unknown_409_generic(self):
        internal_api, patcher = self._patch_service(_leaky_exc())
        with patcher, patch.object(internal_api.logger, "exception") as logged:
            resp = self.client.post("/api/internal/strategies/s1/run",
                                    headers=self.headers)
        self.assertEqual(resp.status_code, 409)
        _assert_generic(self, resp, "重跑策略失败")
        logged.assert_called_once()

    def test_strategy_rerun_conflict_409_preserved(self):
        from app.batch.service import BatchServiceError
        internal_api, patcher = self._patch_service(
            BatchServiceError("批量回测执行中，请等待完成或先停止"))
        with patcher:
            resp = self.client.post("/api/internal/strategies/s1/run",
                                    headers=self.headers)
        self.assertEqual(resp.status_code, 409)
        self.assertEqual(resp.get_json()["error"],
                         "批量回测执行中，请等待完成或先停止")

    def test_batch_stop_unknown_409_generic(self):
        # 补批：未知异常不再借 409 文案外泄细节 → 通用文案 + logger.exception
        internal_api, patcher = self._patch_service(_leaky_exc())
        with patcher, patch.object(internal_api.logger, "exception") as logged:
            resp = self.client.post("/api/internal/batch/stop",
                                    headers=self.headers)
        self.assertEqual(resp.status_code, 409)
        _assert_generic(self, resp, "停止批量回测失败")
        logged.assert_called_once()

    def test_batch_stop_conflict_409_preserved(self):
        # stop_batch 的 BatchServiceError（如「当前没有执行中的批量回测」）→ 保留
        from app.batch.service import BatchServiceError
        internal_api, patcher = self._patch_service(
            BatchServiceError("当前没有执行中的批量回测"))
        with patcher:
            resp = self.client.post("/api/internal/batch/stop",
                                    headers=self.headers)
        self.assertEqual(resp.status_code, 409)
        self.assertEqual(resp.get_json()["error"], "当前没有执行中的批量回测")

    def test_strategy_fix_500_generic(self):
        import app.api.internal_api as internal_api
        with patch("app.batch.versions.apply_strategy_fix",
                   side_effect=_leaky_exc()), \
                patch.object(internal_api.logger, "exception") as logged:
            resp = self.client.post("/api/internal/strategies/s1/fix",
                                    json={"new_source": "code"},
                                    headers=self.headers)
        self.assertEqual(resp.status_code, 500)
        _assert_generic(self, resp, "应用修复失败")
        logged.assert_called_once()

    def test_strategy_fix_validation_400_preserved(self):
        # 400 = 校验提示（用户可操作）→ 原文保留
        with patch("app.batch.versions.apply_strategy_fix",
                   side_effect=ValueError("new_source 不能为空")):
            resp = self.client.post("/api/internal/strategies/s1/fix",
                                    json={"new_source": "code"},
                                    headers=self.headers)
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.get_json()["error"], "new_source 不能为空")


class VibeApiContainmentTest(unittest.TestCase):
    """vibe_api：上游 RequestException 原文（URL/连接细节）不进响应——
    8 处异常回显统一 502 通用文案 + logger.exception；crafted 4xx
    （run_id 必填 → 400）保留。审查补批：含内部细节的 crafted 回显两处
    （batch 库缺失绝对路径 → 500、会话创建失败上游透传 → 502）也已
    通用化 + 细节进日志。"""

    def setUp(self):
        from app.api.vibe_api import bp_vibe
        self.app = _make_app(bp_vibe)
        self.client = self.app.test_client()
        self.headers = _auth_headers(self.app)

    def _assert_502_generic(self, resp, expected_message):
        # vibe 的错误结构是 {"error": {"message": ...}}（与其余 API 不同）
        self.assertEqual(resp.status_code, 502)
        dumped = json.dumps(resp.get_json(), ensure_ascii=False)
        self.assertIn(expected_message, dumped)
        for marker in _LEAK_MARKERS:
            self.assertNotIn(marker, dumped, f"响应体泄漏异常细节: {dumped}")
        self.assertNotRegex(dumped, r"\w+(Error|Exception)\b", dumped)

    def test_health_502_generic(self):
        import app.api.vibe_api as va
        leaky = _requests.RequestException(
            "HTTPConnectionPool(host='vibe.internal', port=8899): "
            "Max retries exceeded /private/var/lib/vibe detail")
        with patch.object(va._requests, "get", side_effect=leaky), \
                patch.object(va.logger, "exception") as logged:
            resp = self.client.get("/api/vibe/health", headers=self.headers)
        self._assert_502_generic(resp, "vibe-trading 不可达")
        logged.assert_called_once()

    def test_proxy_endpoints_502_generic(self):
        """6 处代理端点：上游连接异常一律 502 通用文案，原文只进日志。"""
        import app.api.vibe_api as va
        cases = [
            ("post", "/api/vibe/sessions", {"json": {}}, "vibe 会话创建失败"),
            ("post", "/api/vibe/sessions/s1/messages", {"json": {}},
             "vibe 消息发送失败"),
            ("get", "/api/vibe/sessions/s1/events", {}, "vibe 事件流连接失败"),
            ("get", "/api/vibe/runs", {}, "vibe 运行列表查询失败"),
            ("get", "/api/vibe/runs/r1", {}, "vibe 运行详情查询失败"),
            ("get", "/api/vibe/sessions/s1/thread", {},
             "vibe 会话线程查询失败"),
        ]
        for method, url, kwargs, expected in cases:
            with self.subTest(endpoint=url):
                leaky = _requests.RequestException(
                    f"connection refused to http://127.0.0.1:8899{url} "
                    "sqlite3.OperationalError detail")
                with patch.object(va._requests, method, side_effect=leaky), \
                        patch.object(va.logger, "exception") as logged:
                    resp = getattr(self.client, method)(
                        url, headers=self.headers, **kwargs)
                self._assert_502_generic(resp, expected)
                logged.assert_called_once()

    def test_analyze_failure_502_generic(self):
        # analyze-failure 走到 vibe 会话创建（:300 站点）：上游异常收口
        import app.api.vibe_api as va
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        base = Path(self._tmp.name)
        conn = sqlite3.connect(str(base / "batch.sqlite3"))
        conn.execute(
            "CREATE TABLE batch_runs (id TEXT, strategy_id TEXT, "
            "batch_tag TEXT, start_date TEXT, end_date TEXT, benchmark TEXT, "
            "status TEXT, run_seconds INTEGER, trade_count INTEGER, "
            "total_return REAL, annual_return REAL, max_drawdown REAL, "
            "sharpe REAL, error_message TEXT)")
        conn.execute(
            "CREATE TABLE batch_strategies (id TEXT, name TEXT, folder TEXT)")
        conn.execute("INSERT INTO batch_runs (id, strategy_id, status) "
                     "VALUES ('r1', 's1', 'failed')")
        conn.execute("INSERT INTO batch_strategies (id, name, folder) "
                     "VALUES ('s1', 'demo', 'corpus')")
        conn.commit()
        conn.close()
        self.app.config["BACKTEST_BASE_DIR"] = str(base)
        leaky = _requests.RequestException(
            "HTTPConnectionPool(host='vibe.internal', port=8899): "
            "read timeout /private/vibe detail")
        with patch.object(va._requests, "post", side_effect=leaky), \
                patch.object(va.logger, "exception") as logged:
            resp = self.client.post("/api/vibe/analyze-failure",
                                    json={"run_id": "r1"},
                                    headers=self.headers)
        self._assert_502_generic(resp, "vibe 分析请求失败")
        logged.assert_called_once()

    def test_analyze_failure_requires_run_id_400_preserved(self):
        # 400 = 校验提示（用户可操作）→ 原文保留
        resp = self.client.post("/api/vibe/analyze-failure", json={},
                                headers=self.headers)
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.get_json()["error"]["message"], "run_id 必填")

    def test_analyze_failure_missing_db_500_generic(self):
        # batch 库缺失（审查补批）：绝对路径细节只进日志，响应通用文案
        # （500 = 服务端前置缺失，状态码语义不变）
        import app.api.vibe_api as va
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        # 空目录 → batch.sqlite3 不存在，直接走缺失分支
        self.app.config["BACKTEST_BASE_DIR"] = self._tmp.name
        with patch.object(va.logger, "error") as logged:
            resp = self.client.post("/api/vibe/analyze-failure",
                                    json={"run_id": "r1"},
                                    headers=self.headers)
        self.assertEqual(resp.status_code, 500)
        dumped = json.dumps(resp.get_json(), ensure_ascii=False)
        self.assertIn("批量数据库不存在", dumped)
        for marker in _LEAK_MARKERS:
            self.assertNotIn(marker, dumped, f"响应体泄漏路径细节: {dumped}")
        self.assertNotRegex(dumped, r"\w+(Error|Exception)\b", dumped)
        logged.assert_called_once()

    def test_analyze_failure_session_without_id_502_generic(self):
        # 上游 200 但无 session_id（审查补批）：上游状态码/响应体透传
        # 细节只进日志，响应 502 通用文案
        import app.api.vibe_api as va

        class _Resp:
            status_code = 200
            ok = True
            text = "sqlite3.OperationalError at /private/upstream"

            def json(self):
                return {"detail": "sqlite3.OperationalError /private/x"}

        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        base = Path(self._tmp.name)
        conn = sqlite3.connect(str(base / "batch.sqlite3"))
        conn.execute(
            "CREATE TABLE batch_runs (id TEXT, strategy_id TEXT, "
            "batch_tag TEXT, start_date TEXT, end_date TEXT, benchmark TEXT, "
            "status TEXT, run_seconds INTEGER, trade_count INTEGER, "
            "total_return REAL, annual_return REAL, max_drawdown REAL, "
            "sharpe REAL, error_message TEXT)")
        conn.execute(
            "CREATE TABLE batch_strategies (id TEXT, name TEXT, folder TEXT)")
        conn.execute("INSERT INTO batch_runs (id, strategy_id, status) "
                     "VALUES ('r1', 's1', 'failed')")
        conn.commit()
        conn.close()
        self.app.config["BACKTEST_BASE_DIR"] = str(base)
        with patch.object(va._requests, "post", return_value=_Resp()), \
                patch.object(va.logger, "error") as logged:
            resp = self.client.post("/api/vibe/analyze-failure",
                                    json={"run_id": "r1"},
                                    headers=self.headers)
        self._assert_502_generic(resp, "vibe 会话创建失败")
        logged.assert_called_once()


class BatchSourceReadContainmentTest(unittest.TestCase):
    """batch service 源码读取失败：BatchServiceError 消息不带 OSError
    原文的绝对路径（该消息经 batch_api 400 响应回显）——路径/errno 细节
    只进日志。"""

    def test_unreadable_source_message_generic(self):
        from app.batch.service import BatchService, BatchServiceError
        with patch("app.batch.inventory.get_strategy_by_id",
                   return_value={"source_path":
                                 "/private/var/lib/meridian/ghost.py"}), \
                patch("app.batch.service.logger.exception") as logged:
            with self.assertRaises(BatchServiceError) as cm:
                BatchService().get_strategy_source("s1")
        message = str(cm.exception)
        self.assertEqual(message, "源码文件不可读或不存在")
        for marker in _LEAK_MARKERS:
            self.assertNotIn(marker, message, f"消息泄漏路径细节: {message}")
        logged.assert_called_once()


if __name__ == "__main__":
    unittest.main()
