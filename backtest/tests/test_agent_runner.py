# -*- coding: utf-8 -*-
"""agent runner 会话捕获/续跑/跨 worker 取消测试。

续跑机制：claude --resume <session_id> 恢复完整会话上下文——任务中止后
从中间节点接着做（不重复已完成步骤），节点时间线自然延续。
"""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.agent import runner  # noqa: E402


class _FakeProc:
    """伪 Popen：按脚本回放 stdout 行。"""

    def __init__(self, lines, returncode=0, pid=424242):
        self._lines = lines
        self.returncode = returncode
        self.pid = pid
        self.stdout = iter(lines)

    def wait(self, *a, **k):
        return self.returncode


class SessionCaptureTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old = os.environ.get("BACKTEST_BASE_DIR")
        os.environ["BACKTEST_BASE_DIR"] = str(Path(self._tmp.name))
        (Path(self._tmp.name) / "agent_tasks").mkdir(exist_ok=True)
        # _AGENT_HOME 重定向：_run_task → _mcp_config_path 会写
        # _AGENT_HOME/agent-mcp.json，不隔离即污染真实 ~/.meridian/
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

    def _meta(self, task_id):
        return json.loads(
            (runner._tasks_dir() / f"{task_id}.json").read_text())

    def test_session_id_and_pid_captured(self):
        lines = [
            json.dumps({"type": "system", "subtype": "init",
                        "session_id": "sess-abc", "model": "m1"}),
            json.dumps({"type": "result", "subtype": "success",
                        "result": "done"}),
        ]
        with patch.object(runner.subprocess, "Popen",
                          return_value=_FakeProc(lines, pid=999)):
            runner._run_task("t1", "prompt", "/tmp", "bypass", "",
                             {"ANTHROPIC_AUTH_TOKEN": "x"})
        meta = self._meta("t1")
        self.assertEqual(meta.get("session_id"), "sess-abc")
        self.assertEqual(meta.get("pid"), 999)
        self.assertEqual(meta.get("status"), "completed")


class _FakeThread:
    """同步执行的假 Thread（start() 即跑 target，便于断言命令捕获）。"""

    def __init__(self, target=None, args=(), **kwargs):
        self._target = target
        self._args = args

    def start(self):
        if self._target:
            self._target(*self._args)


class ContinueTaskTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old = os.environ.get("BACKTEST_BASE_DIR")
        os.environ["BACKTEST_BASE_DIR"] = str(Path(self._tmp.name))
        (Path(self._tmp.name) / "agent_tasks").mkdir(exist_ok=True)
        # 同 SessionCaptureTestCase：隔离 _mcp_config_path 的真实写入
        home_patcher = patch.object(runner, "_AGENT_HOME",
                                    Path(self._tmp.name) / "agent_home")
        home_patcher.start()
        self.addCleanup(home_patcher.stop)
        # 模拟项目根（hermetic）：continue_task 现在复校验 meta.cwd 须位于
        # 白名单根子树内——fixture 的 cwd 指向该 tempdir 而非 /tmp
        self._proj = Path(self._tmp.name) / "proj"
        self._proj.mkdir()
        self._write_meta("t2", {"status": "failed", "session_id": "sess-xyz",
                                "prompt": "原任务", "cwd": str(self._proj),
                                "task_id": "t2"})

    def _cfg(self):
        return {"ANTHROPIC_AUTH_TOKEN": "x",
                "AGENT_PROJECT_ROOT": str(self._proj)}

    def tearDown(self):
        if self._old is None:
            os.environ.pop("BACKTEST_BASE_DIR", None)
        else:
            os.environ["BACKTEST_BASE_DIR"] = self._old
        self._tmp.cleanup()

    def _write_meta(self, tid, meta):
        (runner._tasks_dir() / f"{tid}.json").write_text(
            json.dumps(meta, ensure_ascii=False), encoding="utf-8")

    def _meta(self, tid):
        return json.loads(
            (runner._tasks_dir() / f"{tid}.json").read_text())

    def test_continue_spawns_resume_with_session(self):
        captured = {}

        def fake_popen(cmd, **kw):
            captured["cmd"] = cmd
            return _FakeProc([json.dumps(
                {"type": "result", "subtype": "success", "result": "ok"})],
                pid=111)

        with patch.object(runner.subprocess, "Popen", side_effect=fake_popen), \
                patch.object(runner, "_agent_cfg",
                             return_value=self._cfg()), \
                patch.object(runner.threading, "Thread", _FakeThread):
            meta = runner.continue_task("t2", "接着做验证")
        cmd = captured["cmd"]
        self.assertIn("--resume", cmd)
        self.assertIn("sess-xyz", cmd)
        self.assertIn("接着做验证", cmd)
        self.assertEqual(meta["status"], "running")

    def test_continue_rejects_running_task(self):
        self._write_meta("t3", {"status": "running", "session_id": "s",
                                "task_id": "t3"})
        with self.assertRaises(RuntimeError):
            runner.continue_task("t3")

    def test_continue_requires_session_id(self):
        self._write_meta("t4", {"status": "failed", "task_id": "t4"})
        with self.assertRaises(RuntimeError):
            runner.continue_task("t4")

    def test_continue_default_prompt_mentions_resume(self):
        captured = {}

        def fake_popen(cmd, **kw):
            captured["cmd"] = cmd
            return _FakeProc([json.dumps(
                {"type": "result", "subtype": "success"})], pid=112)

        with patch.object(runner.subprocess, "Popen", side_effect=fake_popen), \
                patch.object(runner, "_agent_cfg",
                             return_value=self._cfg()), \
                patch.object(runner.threading, "Thread", _FakeThread):
            runner.continue_task("t2")
        self.assertIn("继续", " ".join(captured["cmd"]))


class CancelFallbackTestCase(unittest.TestCase):
    """跨 worker 取消：_PROCS 未命中时按 meta.pid 杀进程组。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old = os.environ.get("BACKTEST_BASE_DIR")
        os.environ["BACKTEST_BASE_DIR"] = str(Path(self._tmp.name))
        (Path(self._tmp.name) / "agent_tasks").mkdir(exist_ok=True)

    def tearDown(self):
        if self._old is None:
            os.environ.pop("BACKTEST_BASE_DIR", None)
        else:
            os.environ["BACKTEST_BASE_DIR"] = self._old
        self._tmp.cleanup()

    def test_cancel_via_meta_pid(self):
        proc = subprocess.Popen(["sleep", "30"], start_new_session=True)
        (runner._tasks_dir() / "t5.json").write_text(json.dumps(
            {"task_id": "t5", "status": "running", "pid": proc.pid}),
            encoding="utf-8")
        ok = runner.cancel_task("t5")
        self.assertTrue(ok)
        proc.wait(timeout=5)
        self.assertNotEqual(proc.returncode, 0)  # 被信号终止


if __name__ == "__main__":
    unittest.main()