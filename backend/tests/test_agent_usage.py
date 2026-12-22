# -*- coding: utf-8 -*-
"""agent 任务 token/费用解析入库测试。

覆盖：字面 fixture（原样）、多条 result 取最后、坏行/非 dict 行跳过、
usage 缺子键、文件缺失/不可读、runner 收尾采集（失败不影响状态落盘）、
存量补采回写（幂等、meta 始终合法 JSON）、API detail 有/无 usage 两态。

红线：绝不在测试中写真实 ~/.meridian/ 或真实任务目录——meta 回写全部走
tempdir + BACKTEST_BASE_DIR 环境变量隔离（runner._tasks_dir 读该 env）；
runner._AGENT_HOME 一并重定向到 tempdir（否则 _run_task → _mcp_config_path
会写真实 ~/.meridian/agent-mcp.json）。
"""
import json
import os
import stat
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.agent import runner  # noqa: E402
from app.agent import usage as usage_mod  # noqa: E402


class AgentUsageTest(unittest.TestCase):
    SAMPLE = {"type": "result", "subtype": "success", "is_error": False,
              "duration_ms": 15000, "num_turns": 3,
              "total_cost_usd": 0.0123,
              "usage": {"input_tokens": 1200, "output_tokens": 340,
                        "cache_read_input_tokens": 8000,
                        "cache_creation_input_tokens": 0},
              "model": "some-model"}

    def setUp(self):
        # fixture 方法体保持计划原文（NamedTemporaryFile(delete=False)
        # 不自动删）——拦截构造函数登记文件路径，tearDown 统一清理
        self._leaked = []
        real = tempfile.NamedTemporaryFile

        def factory(*a, **kw):
            f = real(*a, **kw)
            self._leaked.append(f.name)
            return f

        self._patcher = patch.object(tempfile, "NamedTemporaryFile", factory)
        self._patcher.start()
        self.addCleanup(self._patcher.stop)

    def tearDown(self):
        for p in self._leaked:
            try:
                os.unlink(p)
            except OSError:
                pass

    def test_parse_usage_from_jsonl(self):
        import json, tempfile
        from app.agent.usage import parse_usage_from_jsonl
        with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False) as f:
            f.write(json.dumps({"type": "system"}) + "\n")
            f.write(json.dumps(self.SAMPLE) + "\n")
            path = f.name
        usage = parse_usage_from_jsonl(path)
        self.assertEqual(usage["input_tokens"], 1200)
        self.assertEqual(usage["cache_read_input_tokens"], 8000)
        self.assertAlmostEqual(usage["total_cost_usd"], 0.0123)
        self.assertEqual(usage["num_turns"], 3)

    def test_parse_missing_result_returns_none(self):
        import tempfile
        from app.agent.usage import parse_usage_from_jsonl
        with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False) as f:
            f.write('{"type": "system"}\n')
            path = f.name
        self.assertIsNone(parse_usage_from_jsonl(path))


class _FakeProc:
    """伪 Popen：按脚本回放 stdout 行（与 test_agent_runner 同姿势）。"""

    def __init__(self, lines, returncode=0, pid=424242):
        self._lines = lines
        self.returncode = returncode
        self.pid = pid
        self.stdout = iter(lines)

    def wait(self, *a, **k):
        return self.returncode


class _ExplodingProc(_FakeProc):
    """wait() 抛异常——驱动 _run_task 的异常收尾路（M7）。"""

    def wait(self, *a, **k):
        raise RuntimeError("wait boom")


class ParseUsageRobustnessTestCase(unittest.TestCase):
    """解析健壮性：取最后 result、坏行跳过、缺子键、文件缺失/不可读。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._files = []

    def tearDown(self):
        for p in self._files:
            try:
                os.chmod(p, stat.S_IRUSR | stat.S_IWUSR)
                os.unlink(p)
            except OSError:
                pass
        self._tmp.cleanup()

    def _jsonl(self, lines):
        f = tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False,
                                        dir=self._tmp.name, encoding="utf-8")
        with f:
            for line in lines:
                f.write(line if line.endswith("\n") else line + "\n")
        self._files.append(f.name)
        return f.name

    def test_multiple_result_takes_last(self):
        first = {"type": "result", "subtype": "success", "num_turns": 1,
                 "total_cost_usd": 0.01, "duration_ms": 100,
                 "usage": {"input_tokens": 10, "output_tokens": 2,
                           "cache_read_input_tokens": 3,
                           "cache_creation_input_tokens": 4}}
        second = {"type": "result", "subtype": "success", "num_turns": 7,
                  "total_cost_usd": 0.99, "duration_ms": 8000,
                  "model": "m-last",
                  "usage": {"input_tokens": 111, "output_tokens": 222,
                            "cache_read_input_tokens": 333,
                            "cache_creation_input_tokens": 444}}
        path = self._jsonl([json.dumps(first), json.dumps(second)])
        usage = usage_mod.parse_usage_from_jsonl(path)
        self.assertEqual(usage["input_tokens"], 111)
        self.assertEqual(usage["output_tokens"], 222)
        self.assertEqual(usage["cache_read_input_tokens"], 333)
        self.assertEqual(usage["cache_creation_input_tokens"], 444)
        self.assertAlmostEqual(usage["total_cost_usd"], 0.99)
        self.assertEqual(usage["num_turns"], 7)
        self.assertEqual(usage["duration_ms"], 8000)
        self.assertEqual(usage["model"], "m-last")

    def test_bad_and_non_dict_lines_skipped(self):
        good = json.dumps({"type": "result", "subtype": "success",
                           "num_turns": 2, "total_cost_usd": 0.5,
                           "duration_ms": 1000,
                           "usage": {"input_tokens": 1, "output_tokens": 2,
                                     "cache_read_input_tokens": 3,
                                     "cache_creation_input_tokens": 4}})
        path = self._jsonl([
            "",                          # 空行
            "{not json",                 # 坏行
            "[1, 2, 3]",                 # 非 dict 行
            '"just a string"',           # 非 dict 行
            "null",                      # 非 dict 行
            good,
            "trailing broken {",         # result 之后的坏行不影响
        ])
        usage = usage_mod.parse_usage_from_jsonl(path)
        self.assertEqual(usage["input_tokens"], 1)
        self.assertEqual(usage["num_turns"], 2)

    def test_missing_usage_subkeys_are_none(self):
        # usage 整个缺失 → 4 个 token 键为 None，其余字段照采
        path = self._jsonl([json.dumps(
            {"type": "result", "subtype": "success", "num_turns": 1,
             "total_cost_usd": 0.25, "duration_ms": 500})])
        usage = usage_mod.parse_usage_from_jsonl(path)
        self.assertIsNone(usage["input_tokens"])
        self.assertIsNone(usage["output_tokens"])
        self.assertIsNone(usage["cache_read_input_tokens"])
        self.assertIsNone(usage["cache_creation_input_tokens"])
        self.assertAlmostEqual(usage["total_cost_usd"], 0.25)
        # usage 部分缺失 → 缺的键 None
        path2 = self._jsonl([json.dumps(
            {"type": "result", "usage": {"input_tokens": 9}})])
        usage2 = usage_mod.parse_usage_from_jsonl(path2)
        self.assertEqual(usage2["input_tokens"], 9)
        self.assertIsNone(usage2["output_tokens"])
        self.assertIsNone(usage2["cache_read_input_tokens"])

    def test_missing_file_returns_none(self):
        self.assertIsNone(usage_mod.parse_usage_from_jsonl(
            os.path.join(self._tmp.name, "no-such.jsonl")))

    def test_unreadable_file_returns_none(self):
        path = self._jsonl(['{"type": "result", "num_turns": 1}'])
        os.chmod(path, 0)
        try:
            self.assertIsNone(usage_mod.parse_usage_from_jsonl(path))
        finally:
            os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)

    def test_extra_usage_subkeys_dropped(self):
        # 真实 result 的 usage 带 server_tool_use 等杂键——只保留 4 个规范键
        path = self._jsonl([json.dumps(
            {"type": "result", "num_turns": 1,
             "usage": {"input_tokens": 5, "output_tokens": 6,
                       "cache_read_input_tokens": 7,
                       "cache_creation_input_tokens": 8,
                       "server_tool_use": {"web_search_requests": 0},
                       "service_tier": "standard"}})])
        usage = usage_mod.parse_usage_from_jsonl(path)
        self.assertEqual(usage["input_tokens"], 5)
        self.assertNotIn("server_tool_use", usage)
        self.assertNotIn("service_tier", usage)


class _TempTasksDirTestCase(unittest.TestCase):
    """tempdir + BACKTEST_BASE_DIR 隔离（不碰真实 ~/.meridian/.local_storage）。

    _AGENT_HOME 一并重定向到 tempdir：_run_task → _mcp_config_path 会写
    _AGENT_HOME/agent-mcp.json，不隔离即污染真实 ~/.meridian/。
    """

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old = os.environ.get("BACKTEST_BASE_DIR")
        os.environ["BACKTEST_BASE_DIR"] = str(Path(self._tmp.name))
        (Path(self._tmp.name) / "agent_tasks").mkdir(exist_ok=True)
        home_patcher = patch.object(runner, "_AGENT_HOME",
                                    Path(self._tmp.name) / "agent_home")
        home_patcher.start()
        self.addCleanup(home_patcher.stop)

    def tearDown(self):
        if self._old is None:
            os.environ.pop("BACKTEST_BASE_DIR", None)
        else:
            os.environ["BACKTEST_BASE_DIR"] = self._old
        self._tmp.cleanup()

    def _meta_path(self, tid):
        return runner._tasks_dir() / f"{tid}.json"

    def _meta(self, tid):
        return json.loads(self._meta_path(tid).read_text(encoding="utf-8"))

    def _write_meta(self, tid, meta):
        self._meta_path(tid).write_text(
            json.dumps(meta, ensure_ascii=False), encoding="utf-8")

    def _write_jsonl(self, tid, lines):
        (runner._tasks_dir() / f"{tid}.jsonl").write_text(
            "\n".join(lines) + "\n", encoding="utf-8")


class RunnerUsageCaptureTestCase(_TempTasksDirTestCase):
    """runner 收尾采集：写 meta["usage"]；解析异常不影响状态落盘；幂等。"""

    RESULT_LINE = json.dumps(
        {"type": "result", "subtype": "success", "is_error": False,
         "duration_ms": 15000, "num_turns": 3, "total_cost_usd": 0.0123,
         "usage": {"input_tokens": 1200, "output_tokens": 340,
                   "cache_read_input_tokens": 8000,
                   "cache_creation_input_tokens": 0}})

    def _run(self, tid, lines, pid=555):
        with patch.object(runner.subprocess, "Popen",
                          return_value=_FakeProc(lines, pid=pid)):
            runner._run_task(tid, "prompt", "/tmp", "bypass", "",
                             {"ANTHROPIC_AUTH_TOKEN": "x"})

    def test_finalize_writes_usage_to_meta(self):
        self._run("u1", [json.dumps({"type": "system", "subtype": "init",
                                     "session_id": "s1"}),
                         self.RESULT_LINE])
        meta = self._meta("u1")
        self.assertEqual(meta["status"], "completed")
        usage = meta.get("usage")
        self.assertIsNotNone(usage)
        self.assertEqual(usage["input_tokens"], 1200)
        self.assertEqual(usage["cache_read_input_tokens"], 8000)
        self.assertAlmostEqual(usage["total_cost_usd"], 0.0123)
        self.assertEqual(usage["num_turns"], 3)

    def test_finalize_without_result_event_omits_usage_key(self):
        self._run("u2", [json.dumps({"type": "system", "subtype": "init",
                                     "session_id": "s2"})])
        meta = self._meta("u2")
        self.assertEqual(meta["status"], "completed")
        self.assertNotIn("usage", meta)

    def test_exception_finalize_path_still_collects_usage(self):
        # 异常收尾路：wait() 抛 → 外层 except 采集 jsonl（result 已落盘）
        with patch.object(runner.subprocess, "Popen",
                          return_value=_ExplodingProc([self.RESULT_LINE],
                                                      pid=777)):
            runner._run_task("u5", "prompt", "/tmp", "bypass", "",
                             {"ANTHROPIC_AUTH_TOKEN": "x"})
        meta = self._meta("u5")
        self.assertEqual(meta["status"], "failed")  # 状态照常落盘
        self.assertIn("RuntimeError", meta.get("error", ""))
        usage = meta.get("usage")
        self.assertIsNotNone(usage)  # 异常路采集生效
        self.assertEqual(usage["input_tokens"], 1200)
        self.assertEqual(usage["num_turns"], 3)

    def test_usage_parse_failure_does_not_break_status(self):
        with patch.object(usage_mod, "parse_usage_from_jsonl",
                          side_effect=RuntimeError("boom")):
            self._run("u3", [self.RESULT_LINE])
        meta = self._meta("u3")
        self.assertEqual(meta["status"], "completed")  # 状态照常落盘
        self.assertEqual(meta["exit_code"], 0)
        self.assertNotIn("usage", meta)

    def test_repeated_finalize_idempotent(self):
        self._run("u4", [self.RESULT_LINE])
        first = self._meta("u4").get("usage")
        self._run("u4", [self.RESULT_LINE])  # 重复收尾（同 jsonl 覆写）
        second = self._meta("u4").get("usage")
        self.assertEqual(first, second)
        # meta 始终是合法 JSON
        json.loads(self._meta_path("u4").read_text(encoding="utf-8"))


class BackfillUsageTestCase(_TempTasksDirTestCase):
    """存量补采：meta 无 usage 且 jsonl 存在 → 现算回写；幂等。"""

    def test_backfill_writes_usage_when_missing(self):
        self._write_meta("b1", {"task_id": "b1", "status": "completed"})
        self._write_jsonl("b1", [RunnerUsageCaptureTestCase.RESULT_LINE])
        usage = runner.backfill_usage("b1")
        self.assertIsNotNone(usage)
        self.assertEqual(usage["input_tokens"], 1200)
        meta = self._meta("b1")  # 回写后仍是合法 JSON
        self.assertEqual(meta["usage"]["input_tokens"], 1200)
        self.assertEqual(meta["status"], "completed")  # 原字段保留

    def test_backfill_idempotent_and_keeps_existing(self):
        self._write_meta("b2", {"task_id": "b2", "status": "completed"})
        self._write_jsonl("b2", [RunnerUsageCaptureTestCase.RESULT_LINE])
        first = runner.backfill_usage("b2")
        second = runner.backfill_usage("b2")
        self.assertEqual(first, second)
        meta = self._meta("b2")
        json.loads(self._meta_path("b2").read_text(encoding="utf-8"))
        # meta 已有 usage → 不重解析（写个哨兵值验证不被 jsonl 覆盖）
        self._write_meta("b2", {"task_id": "b2", "status": "completed",
                                "usage": {"input_tokens": 42}})
        got = runner.backfill_usage("b2")
        self.assertEqual(got["input_tokens"], 42)
        self.assertEqual(self._meta("b2")["usage"]["input_tokens"], 42)

    def test_backfill_no_jsonl_returns_none_meta_untouched(self):
        self._write_meta("b3", {"task_id": "b3", "status": "failed"})
        self.assertIsNone(runner.backfill_usage("b3"))
        self.assertNotIn("usage", self._meta("b3"))

    def test_backfill_jsonl_without_result_returns_none(self):
        self._write_meta("b4", {"task_id": "b4", "status": "completed"})
        self._write_jsonl("b4", ['{"type": "system"}'])
        self.assertIsNone(runner.backfill_usage("b4"))
        self.assertNotIn("usage", self._meta("b4"))

    def test_backfill_missing_task_returns_none(self):
        self.assertIsNone(runner.backfill_usage("no-such-task"))


class AgentUsageApiTestCase(unittest.TestCase):
    """API detail：usage 透传（无→null）+ 读取时一次性补采。"""

    def setUp(self):
        import jwt as pyjwt
        self._pyjwt = pyjwt
        self._tmp = tempfile.TemporaryDirectory()
        self._old = os.environ.get("BACKTEST_BASE_DIR")
        os.environ["BACKTEST_BASE_DIR"] = str(Path(self._tmp.name))
        (Path(self._tmp.name) / "agent_tasks").mkdir(exist_ok=True)

        from flask import Flask
        from app.api.agent_api import bp_agent
        app = Flask(__name__)
        app.config.update(SECRET_KEY="test-secret", TESTING=True)
        app.register_blueprint(bp_agent)
        self.app = app
        self.client = app.test_client()

    def tearDown(self):
        if self._old is None:
            os.environ.pop("BACKTEST_BASE_DIR", None)
        else:
            os.environ["BACKTEST_BASE_DIR"] = self._old
        self._tmp.cleanup()

    def _headers(self):
        token = self._pyjwt.encode(
            {"user_id": 1, "is_admin": True,
             "exp": datetime.now(timezone.utc) + timedelta(hours=1)},
            self.app.config["SECRET_KEY"], algorithm="HS256")
        return {"Authorization": token}

    def _meta_path(self, tid):
        return runner._tasks_dir() / f"{tid}.json"

    def _write_meta(self, tid, meta):
        self._meta_path(tid).write_text(
            json.dumps(meta, ensure_ascii=False), encoding="utf-8")

    def test_detail_returns_usage_when_collected(self):
        self._write_meta("a1", {"task_id": "a1", "status": "completed",
                                "usage": {"input_tokens": 1200,
                                          "total_cost_usd": 0.0123}})
        res = self.client.get("/api/agent/tasks/a1", headers=self._headers())
        self.assertEqual(res.status_code, 200)
        body = res.get_json()
        self.assertTrue(body["ok"])
        self.assertEqual(body["usage"]["input_tokens"], 1200)

    def test_detail_backfills_missing_usage(self):
        self._write_meta("a2", {"task_id": "a2", "status": "completed"})
        (runner._tasks_dir() / "a2.jsonl").write_text(
            RunnerUsageCaptureTestCase.RESULT_LINE + "\n", encoding="utf-8")
        res = self.client.get("/api/agent/tasks/a2", headers=self._headers())
        body = res.get_json()
        self.assertEqual(body["usage"]["input_tokens"], 1200)
        # 已回写 meta（合法 JSON + usage 落盘）
        meta = json.loads(self._meta_path("a2").read_text(encoding="utf-8"))
        self.assertEqual(meta["usage"]["num_turns"], 3)
        # 二次读取等值（幂等）
        res2 = self.client.get("/api/agent/tasks/a2", headers=self._headers())
        self.assertEqual(res2.get_json()["usage"], body["usage"])

    def test_detail_usage_null_when_unavailable(self):
        self._write_meta("a3", {"task_id": "a3", "status": "running"})
        res = self.client.get("/api/agent/tasks/a3", headers=self._headers())
        body = res.get_json()
        self.assertIn("usage", body)
        self.assertIsNone(body["usage"])

    def test_detail_404_unknown_task(self):
        res = self.client.get("/api/agent/tasks/nope", headers=self._headers())
        self.assertEqual(res.status_code, 404)


if __name__ == "__main__":
    unittest.main()
