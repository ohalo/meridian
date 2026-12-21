# -*- coding: utf-8 -*-
"""agent 模块安全加固测试。

覆盖五项：cwd 白名单（runner 层校验 + API 400 不回显路径）、bypass 仅
admin（非 admin 提交/续跑强制降级 acceptEdits）、任务超时（AGENT_TASK_
TIMEOUT_SEC → wait(timeout) → 杀进程组标 failed+timeout）、孤儿 running
回收（pid 死→interrupted；pid 活绝不动）、meta 并发写（_META_LOCK +
原子写不丢字段）。

红线：绝不在测试中写真实 ~/.meridian/ 或真实任务目录——meta 全部走
tempdir + BACKTEST_BASE_DIR 隔离；runner._AGENT_HOME 一并重定向（否则
_run_task → _mcp_config_path 会写真实 ~/.meridian/agent-mcp.json）。
claude 子进程一律伪 Popen/_FakeThread，绝不真拉起。
"""
import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.agent import runner  # noqa: E402

_RESULT_LINE = json.dumps(
    {"type": "result", "subtype": "success", "is_error": False,
     "duration_ms": 100, "num_turns": 1, "total_cost_usd": 0.001,
     "usage": {"input_tokens": 1, "output_tokens": 1,
               "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}})


class _FakeThread:
    """同步执行的假 Thread（start() 即跑 target，便于断言命令捕获）。"""

    def __init__(self, target=None, args=(), **kwargs):
        self._target = target
        self._args = args

    def start(self):
        if self._target:
            self._target(*self._args)


class _FakeProc:
    """伪 Popen：按脚本回放 stdout 行，登记 wait() 调用参数（timeout 断言）。"""

    def __init__(self, lines, returncode=0, pid=424242):
        self.returncode = returncode
        self.pid = pid
        self.stdout = iter(lines)
        self.wait_calls: list[dict] = []

    def wait(self, *args, **kwargs):
        self.wait_calls.append(dict(kwargs))
        return self.returncode


class _TimeoutProc(_FakeProc):
    """首次 wait() 抛 TimeoutExpired（模拟任务超时），后续 wait 正常返回。"""

    def wait(self, *args, **kwargs):
        self.wait_calls.append(dict(kwargs))
        if len(self.wait_calls) == 1:
            raise subprocess.TimeoutExpired(
                cmd="claude", timeout=kwargs.get("timeout"))
        return self.returncode


class _HangingProc:
    """进程活着但卡死不输出：stdout 产出若干行后永久阻塞（模拟 claude 卡死）。

    wait() 置阻塞位（模拟进程组被杀 → stdout EOF → reader 线程收尾）。
    """

    def __init__(self, lines, pid=424242):
        self.returncode = 0
        self.pid = pid
        self.wait_calls: list[dict] = []
        self._lines = list(lines)
        self._dead = threading.Event()

    @property
    def stdout(self):
        def _gen():
            yield from self._lines
            self._dead.wait()  # 永久阻塞（直到"被杀"）
        return _gen()

    def wait(self, *args, **kwargs):
        self.wait_calls.append(dict(kwargs))
        self._dead.set()  # 进程组已终止 → stdout EOF
        return self.returncode


class _IsoTmpTestCase(unittest.TestCase):
    """tempdir + BACKTEST_BASE_DIR + _AGENT_HOME 隔离（同 test_agent_usage）。

    另备模拟项目根 self._proj：_agent_cfg 打 patch 指向它，测试封闭。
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
        self._proj = Path(self._tmp.name) / "proj"
        self._proj.mkdir()

    def tearDown(self):
        if self._old is None:
            os.environ.pop("BACKTEST_BASE_DIR", None)
        else:
            os.environ["BACKTEST_BASE_DIR"] = self._old
        self._tmp.cleanup()

    def _cfg(self, **extra):
        cfg = {"ANTHROPIC_AUTH_TOKEN": "x",
               "AGENT_PROJECT_ROOT": str(self._proj)}
        cfg.update(extra)
        return cfg

    def _meta_path(self, tid):
        return runner._tasks_dir() / f"{tid}.json"

    def _meta(self, tid):
        return json.loads(self._meta_path(tid).read_text(encoding="utf-8"))

    def _write_meta(self, tid, meta):
        self._meta_path(tid).write_text(
            json.dumps(meta, ensure_ascii=False), encoding="utf-8")


class CwdWhitelistTestCase(_IsoTmpTestCase):
    """runner 层 cwd 白名单：项目根子树内放行（realpath），越界抛异常。"""

    def _submit(self, cwd, cfg_extra=None):
        """同步提交（_FakeThread + 伪 Popen）→ 返回 meta dict。"""
        with patch.object(runner, "_agent_cfg",
                          return_value=self._cfg(**(cfg_extra or {}))), \
                patch.object(runner, "_claude_bin", return_value="claude-x"), \
                patch.object(runner.threading, "Thread", _FakeThread), \
                patch.object(runner.subprocess, "Popen",
                             return_value=_FakeProc([], pid=4242)):
            return runner.submit_task("p", cwd=cwd)

    def test_outside_root_rejected(self):
        other = Path(self._tmp.name) / "other"
        other.mkdir()
        for bad in ("/", "/etc", str(other)):
            with self.subTest(cwd=bad):
                with patch.object(runner, "_agent_cfg",
                                  return_value=self._cfg()):
                    with self.assertRaises(runner.CwdNotAllowedError):
                        runner.submit_task("p", cwd=bad)

    def test_inside_root_accepted(self):
        sub = self._proj / "backtest" / "deep"
        sub.mkdir(parents=True)
        meta = self._submit(str(sub))
        # meta 落 realpath 解析后的目录（macOS /var → /private/var 两边一致）
        self.assertEqual(meta["cwd"], os.path.realpath(str(sub)))

    def test_project_root_itself_accepted(self):
        meta = self._submit(str(self._proj))
        self.assertEqual(meta["cwd"], os.path.realpath(str(self._proj)))

    def test_empty_cwd_defaults_to_project_root(self):
        meta = self._submit("")
        self.assertEqual(meta["cwd"], os.path.realpath(str(self._proj)))

    def test_symlink_escape_rejected(self):
        # 项目内软链指向外部：realpath 解析后必须拦截（前缀判断不可绕过）
        link = self._proj / "evil"
        link.symlink_to("/etc")
        with patch.object(runner, "_agent_cfg", return_value=self._cfg()):
            with self.assertRaises(runner.CwdNotAllowedError):
                runner.submit_task("p", cwd=str(link))

    def test_allowed_roots_env_extra_root(self):
        extra = Path(self._tmp.name) / "extra"
        (extra / "sub").mkdir(parents=True)
        # 未配置逃生口 → 越界拒绝
        with patch.object(runner, "_agent_cfg", return_value=self._cfg()):
            with self.assertRaises(runner.CwdNotAllowedError):
                runner.submit_task("p", cwd=str(extra / "sub"))
        # AGENT_CWD_ALLOWED_ROOTS 配置 → 放行
        meta = self._submit(str(extra / "sub"),
                            cfg_extra={"AGENT_CWD_ALLOWED_ROOTS": str(extra)})
        self.assertEqual(meta["cwd"], os.path.realpath(str(extra / "sub")))

    def test_allowed_roots_colon_separated(self):
        r1 = Path(self._tmp.name) / "r1"
        r2 = Path(self._tmp.name) / "r2"
        r1.mkdir()
        r2.mkdir()
        for target in (r1, r2):
            meta = self._submit(
                str(target),
                cfg_extra={"AGENT_CWD_ALLOWED_ROOTS": f"{r1}:{r2}"})
            self.assertEqual(meta["cwd"], os.path.realpath(str(target)))

    def test_continue_revalidates_stored_cwd(self):
        # 存量 meta 的 cwd 越界（白名单修复前遗留）→ 续跑同样拒绝
        self._write_meta("cv1", {"task_id": "cv1", "status": "failed",
                                 "session_id": "s1", "cwd": "/etc"})
        with patch.object(runner, "_agent_cfg", return_value=self._cfg()):
            with self.assertRaises(runner.CwdNotAllowedError):
                runner.continue_task("cv1")
        # 拒绝 = meta 未被改动、无线程/进程拉起
        self.assertEqual(self._meta("cv1")["status"], "failed")


class TaskTimeoutTestCase(_IsoTmpTestCase):
    """任务超时：wait(timeout=AGENT_TASK_TIMEOUT_SEC) → 杀进程组 → failed。"""

    def _run(self, tid, cfg, proc):
        with patch.object(runner, "_claude_bin", return_value="claude-x"), \
                patch.object(runner.subprocess, "Popen", return_value=proc), \
                patch.object(runner.os, "getpgid", return_value=4321), \
                patch.object(runner.os, "killpg") as killpg:
            runner._run_task(tid, "prompt", str(self._proj), "bypass", "", cfg)
        return killpg

    def test_timeout_marks_failed_and_kills_group(self):
        timeout_cfg = 0.5  # AGENT_TASK_TIMEOUT_SEC；边界由它导出，无魔法数
        proc = _TimeoutProc([_RESULT_LINE], pid=31337)
        killpg = self._run("to1", {"ANTHROPIC_AUTH_TOKEN": "x",
                                   "AGENT_TASK_TIMEOUT_SEC": str(timeout_cfg)},
                           proc)
        meta = self._meta("to1")
        self.assertEqual(meta["status"], "failed")
        self.assertIn("timeout", meta.get("error", "").lower())
        self.assertIn(str(timeout_cfg), meta.get("error", ""))
        # 收尾 wait 收到 deadline 剩余时间（≈配置超时，留 20% 读取耗时余量）；
        # 进程组被 SIGTERM
        self.assertLessEqual(proc.wait_calls[0].get("timeout"), timeout_cfg)
        self.assertGreater(proc.wait_calls[0].get("timeout"),
                           timeout_cfg * 0.8)
        self.assertTrue(killpg.called)
        self.assertEqual(killpg.call_args_list[0].args[1], signal.SIGTERM)
        self.assertIsNotNone(meta.get("finished_at"))

    def test_default_timeout_3600(self):
        proc = _TimeoutProc([], pid=31338)
        self._run("to2", {"ANTHROPIC_AUTH_TOKEN": "x"}, proc)
        # deadline 剩余时间 ≈ 3600（缺省值；扣读取耗时为零头）
        self.assertLessEqual(proc.wait_calls[0].get("timeout"), 3600)
        self.assertGreater(proc.wait_calls[0].get("timeout"), 3590)
        meta = self._meta("to2")
        self.assertEqual(meta["status"], "failed")
        self.assertIn("timeout", meta.get("error", "").lower())

    def test_invalid_timeout_falls_back_to_default(self):
        proc = _TimeoutProc([], pid=31339)
        self._run("to3", {"ANTHROPIC_AUTH_TOKEN": "x",
                          "AGENT_TASK_TIMEOUT_SEC": "abc"}, proc)
        self.assertLessEqual(proc.wait_calls[0].get("timeout"), 3600)
        self.assertGreater(proc.wait_calls[0].get("timeout"), 3590)

    def test_nonpositive_timeout_falls_back_to_default(self):
        proc = _TimeoutProc([], pid=31341)
        self._run("to5", {"ANTHROPIC_AUTH_TOKEN": "x",
                          "AGENT_TASK_TIMEOUT_SEC": "0"}, proc)
        self.assertLessEqual(proc.wait_calls[0].get("timeout"), 3600)
        self.assertGreater(proc.wait_calls[0].get("timeout"), 3590)

    def test_normal_exit_not_timeout_path(self):
        # 正常结束：不杀进程组、status=completed
        proc = _FakeProc([_RESULT_LINE], pid=31340)
        killpg = self._run("to4", {"ANTHROPIC_AUTH_TOKEN": "x"}, proc)
        self.assertFalse(killpg.called)
        meta = self._meta("to4")
        self.assertEqual(meta["status"], "completed")
        self.assertLessEqual(proc.wait_calls[0].get("timeout"), 3600)

    def test_hanging_stdout_killed_by_deadline(self):
        # 进程活着但卡死不输出：stdout 产出若干行后永久阻塞——deadline
        # 仍须有限时间内触发（旧实现读循环永久挂起的回归钉死）
        proc = _HangingProc(['{"type": "system", "subtype": "init"}\n'],
                            pid=31350)
        started = time.monotonic()
        killpg = self._run(
            "to6", {"ANTHROPIC_AUTH_TOKEN": "x",
                    "AGENT_TASK_TIMEOUT_SEC": "0.5"}, proc)
        elapsed = time.monotonic() - started
        meta = self._meta("to6")
        self.assertEqual(meta["status"], "failed")
        self.assertIn("timeout", meta.get("error", "").lower())
        # 有限时间兜底（不永久挂起）：deadline 0.5s + 假 wait 即回 ≈ 秒级
        self.assertLess(elapsed, 3)
        self.assertTrue(killpg.called)  # 进程组被杀
        # 宽限 wait 直接取 _KILL_GRACE_SEC（旧界 6 是宽松余量，钉死常量）
        self.assertEqual(proc.wait_calls[0].get("timeout"),
                         runner._KILL_GRACE_SEC)

    def test_kill_proc_group_escalates_to_sigkill(self):
        # 真实进程组忽略 SIGTERM（trap 生效后 touch ready 示意就位）：
        # 宽限耗尽后 SIGKILL 兜底必须真杀——killpg 命中整组（sh + sleep
        # 同组），无孤儿残留。ready 握手防「SIGTERM 抢在 trap 生效前到达」
        # 的竞态误负（子进程没来得及忽略就被杀，测不到升级路径）
        ready = Path(self._tmp.name) / "trap_ready"
        proc = subprocess.Popen(
            ["/bin/sh", "-c", f"trap '' TERM; touch '{ready}'; sleep 30"],
            start_new_session=True)
        try:
            deadline = time.monotonic() + 5
            while not ready.exists() and time.monotonic() < deadline:
                time.sleep(0.02)
            self.assertTrue(ready.exists(), "子进程 5s 内未就位 trap")
            with patch.object(runner, "_KILL_GRACE_SEC", 0.2):
                runner._kill_proc_group(proc)
            self.assertEqual(proc.wait(timeout=5), -signal.SIGKILL)
        finally:
            if proc.poll() is None:  # 断言失败路径的兜底清理
                try:
                    os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
                except (ProcessLookupError, OSError):
                    pass
                proc.wait(timeout=5)


class RecoverOrphanTestCase(_IsoTmpTestCase):
    """孤儿 running 回收：仅 pid 已死/无效标 interrupted；pid 活绝不动。"""

    def _dead_pid(self):
        """起真实短命进程并回收 → pid 必死（os.kill 抛 ProcessLookupError）。"""
        proc = subprocess.Popen(["sleep", "0.05"])
        proc.wait()
        return proc.pid

    def test_dead_pid_marked_interrupted(self):
        dead = self._dead_pid()
        self._write_meta("o1", {"task_id": "o1", "status": "running",
                                "pid": dead, "prompt": "p",
                                "session_id": "s"})
        recovered = runner.recover_orphan_tasks()
        self.assertIn("o1", recovered)
        meta = self._meta("o1")
        self.assertEqual(meta["status"], "interrupted")
        self.assertIn(str(dead), meta.get("error", ""))
        self.assertIsNotNone(meta.get("finished_at"))
        self.assertEqual(meta["prompt"], "p")  # 原字段保留
        self.assertEqual(meta["session_id"], "s")

    def test_missing_pid_marked_interrupted(self):
        # pid 未落盘（提交后、Popen 前崩溃）→ 同样按孤儿回收
        self._write_meta("o2", {"task_id": "o2", "status": "running",
                                "prompt": "p"})
        recovered = runner.recover_orphan_tasks()
        self.assertIn("o2", recovered)
        self.assertEqual(self._meta("o2")["status"], "interrupted")

    def test_alive_pid_untouched(self):
        # 红线：pid 仍存活（可能在另一 gunicorn worker 上跑）绝不动
        self._write_meta("o3", {"task_id": "o3", "status": "running",
                                "pid": os.getpid(), "prompt": "p"})
        recovered = runner.recover_orphan_tasks()
        self.assertNotIn("o3", recovered)
        meta = self._meta("o3")
        self.assertEqual(meta["status"], "running")
        self.assertNotIn("error", meta)

    def test_non_running_statuses_untouched(self):
        dead = self._dead_pid()
        for i, st in enumerate(("completed", "failed", "cancelled")):
            self._write_meta(f"o4{i}", {"task_id": f"o4{i}", "status": st,
                                        "pid": dead})
        self.assertEqual(runner.recover_orphan_tasks(), [])
        for i, st in enumerate(("completed", "failed", "cancelled")):
            self.assertEqual(self._meta(f"o4{i}")["status"], st)

    def test_corrupt_meta_skipped(self):
        (runner._tasks_dir() / "o5.json").write_text("{not json",
                                                     encoding="utf-8")
        (runner._tasks_dir() / "o6.json").write_text("[1, 2]",
                                                     encoding="utf-8")
        self._write_meta("o7", {"task_id": "o7", "status": "running",
                                "pid": os.getpid()})
        # 坏文件不拖垮回收，活 pid 任务不动
        self.assertEqual(runner.recover_orphan_tasks(), [])

    def test_idempotent(self):
        dead = self._dead_pid()
        self._write_meta("o8", {"task_id": "o8", "status": "running",
                                "pid": dead})
        self.assertEqual(runner.recover_orphan_tasks(), ["o8"])
        self.assertEqual(runner.recover_orphan_tasks(), [])  # 已 interrupted


class MetaWriteRaceTestCase(_IsoTmpTestCase):
    """meta 读-改-写并发：_META_LOCK + 原子写——字段不丢、JSON 永不半截。"""

    def test_concurrent_updates_lose_no_fields(self):
        self._write_meta("c1", {"task_id": "c1", "status": "running",
                                "event_count": 0})
        errors: list[BaseException] = []
        n_threads, n_rounds = 4, 50

        def worker(idx):
            try:
                for i in range(n_rounds):
                    runner._update_meta("c1", **{f"k{idx}_{i}": i})
                    runner._update_meta("c1", event_count=i)
            except BaseException as exc:  # noqa: BLE001
                errors.append(exc)

        threads = [threading.Thread(target=worker, args=(t,))
                   for t in range(n_threads)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=60)
        self.assertEqual(errors, [])
        meta = self._meta("c1")  # 仍是合法 JSON
        for idx in range(n_threads):
            for i in range(n_rounds):
                self.assertIn(f"k{idx}_{i}", meta)  # 无丢字段
        self.assertEqual(meta["task_id"], "c1")
        # 任务目录无临时文件残留
        leftovers = [p.name for p in runner._tasks_dir().iterdir()
                     if p.name.endswith(".tmp")]
        self.assertEqual(leftovers, [])
        # list_tasks 仍可正常读取
        self.assertEqual(len(runner.list_tasks()), 1)

    def test_update_meta_concurrent_with_backfill(self):
        # backfill_usage 回写与事件循环 _update_meta 并发：usage 与其他
        # 字段互不挤掉（无锁时读-改-写交错会丢 usage / 丢更新键）
        self._write_meta("c2", {"task_id": "c2", "status": "running"})
        (runner._tasks_dir() / "c2.jsonl").write_text(
            _RESULT_LINE + "\n", encoding="utf-8")
        errors: list[BaseException] = []

        def updater(idx):
            try:
                for i in range(30):
                    runner._update_meta("c2", **{f"u{idx}_{i}": i})
            except BaseException as exc:  # noqa: BLE001
                errors.append(exc)

        def backfiller():
            try:
                for _ in range(10):
                    runner.backfill_usage("c2")
            except BaseException as exc:  # noqa: BLE001
                errors.append(exc)

        threads = [threading.Thread(target=updater, args=(t,))
                   for t in range(3)]
        threads.append(threading.Thread(target=backfiller))
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=60)
        self.assertEqual(errors, [])
        meta = self._meta("c2")
        self.assertIn("usage", meta)  # backfill 回写未丢
        self.assertEqual(meta["usage"]["input_tokens"], 1)
        for idx in range(3):
            for i in range(30):
                self.assertIn(f"u{idx}_{i}", meta)


class AgentSecurityApiTestCase(unittest.TestCase):
    """API 层：cwd 越界 400（不回显路径）/ 界内 200 / bypass 仅 admin。"""

    def setUp(self):
        import jwt as pyjwt
        self._pyjwt = pyjwt
        self._tmp = tempfile.TemporaryDirectory()
        self._old = os.environ.get("BACKTEST_BASE_DIR")
        os.environ["BACKTEST_BASE_DIR"] = str(Path(self._tmp.name))
        (Path(self._tmp.name) / "agent_tasks").mkdir(exist_ok=True)
        home_patcher = patch.object(runner, "_AGENT_HOME",
                                    Path(self._tmp.name) / "agent_home")
        home_patcher.start()
        self.addCleanup(home_patcher.stop)
        self._proj = Path(self._tmp.name) / "proj"
        self._proj.mkdir()

        from flask import Flask
        from app.api.agent_api import bp_agent
        app = Flask(__name__)
        # 显式打开鉴权开关：本基座钉"非 admin token → bypass 降级"语义
        # （生产默认 AUTH_ENABLED=false 免登录=自动 admin）
        app.config.update(SECRET_KEY="test-secret", TESTING=True,
                          AUTH_ENABLED=True)
        app.register_blueprint(bp_agent)
        self.app = app
        self.client = app.test_client()

    def tearDown(self):
        if self._old is None:
            os.environ.pop("BACKTEST_BASE_DIR", None)
        else:
            os.environ["BACKTEST_BASE_DIR"] = self._old
        self._tmp.cleanup()

    def _headers(self, is_admin):
        token = self._pyjwt.encode(
            {"user_id": 1, "is_admin": is_admin,
             "exp": datetime.now(timezone.utc) + timedelta(hours=1)},
            self.app.config["SECRET_KEY"], algorithm="HS256")
        return {"Authorization": token}

    def _meta_path(self, tid):
        return runner._tasks_dir() / f"{tid}.json"

    def _write_meta(self, tid, meta):
        self._meta_path(tid).write_text(
            json.dumps(meta, ensure_ascii=False), encoding="utf-8")

    def _patches(self, captured):
        """_FakeThread 同步执行 + 伪 Popen 捕获命令（绝不真拉起 claude）。"""
        def fake_popen(cmd, **kw):
            captured["cmd"] = cmd
            return _FakeProc([_RESULT_LINE], pid=4242)

        cfg = {"ANTHROPIC_AUTH_TOKEN": "x",
               "AGENT_PROJECT_ROOT": str(self._proj)}
        return (patch.object(runner, "_agent_cfg", return_value=cfg),
                patch.object(runner, "_claude_bin", return_value="claude-x"),
                patch.object(runner.subprocess, "Popen",
                             side_effect=fake_popen),
                patch.object(runner.threading, "Thread", _FakeThread))

    def _post_submit(self, is_admin, body):
        captured = {}
        p1, p2, p3, p4 = self._patches(captured)
        with p1, p2, p3, p4:
            res = self.client.post("/api/agent/tasks", json=body,
                                   headers=self._headers(is_admin))
        return res, captured

    # ---- cwd 白名单（API 映射）----

    def test_submit_cwd_outside_400_no_path_echo(self):
        res, captured = self._post_submit(True, {"prompt": "p",
                                                 "cwd": "/etc"})
        self.assertEqual(res.status_code, 400)
        body = res.get_json()
        self.assertFalse(body["ok"])
        # 不回显 resolve 后的路径（防路径侦察），也不真起进程
        dumped = json.dumps(body, ensure_ascii=False)
        self.assertNotIn("/etc", dumped)
        self.assertNotIn("/private/etc", dumped)
        self.assertEqual(captured, {})

    def test_submit_cwd_inside_project_200(self):
        sub = self._proj / "backtest"
        sub.mkdir()
        res, captured = self._post_submit(
            True, {"prompt": "p", "cwd": str(sub)})
        self.assertEqual(res.status_code, 200)
        body = res.get_json()
        self.assertTrue(body["ok"])
        self.assertEqual(body["cwd"], os.path.realpath(str(sub)))
        self.assertIn("-p", captured["cmd"])

    # ---- bypass 仅 admin ----

    def test_non_admin_bypass_downgraded(self):
        res, captured = self._post_submit(
            False, {"prompt": "p", "cwd": str(self._proj),
                    "permission_mode": "bypass"})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.get_json()["permission_mode"], "acceptEdits")
        self.assertNotIn("--dangerously-skip-permissions", captured["cmd"])
        self.assertIn("--permission-mode", captured["cmd"])
        self.assertIn("acceptEdits", captured["cmd"])

    def test_non_admin_empty_mode_also_downgraded(self):
        # 空 mode → runner 缺省即 bypass；非 admin 必须同样降级
        res, captured = self._post_submit(
            False, {"prompt": "p", "cwd": str(self._proj)})
        self.assertEqual(res.get_json()["permission_mode"], "acceptEdits")
        self.assertNotIn("--dangerously-skip-permissions", captured["cmd"])

    def test_admin_bypass_unchanged(self):
        res, captured = self._post_submit(
            True, {"prompt": "p", "cwd": str(self._proj),
                   "permission_mode": "bypass"})
        self.assertEqual(res.get_json()["permission_mode"], "bypass")
        self.assertIn("--dangerously-skip-permissions", captured["cmd"])

    def test_admin_empty_mode_defaults_bypass(self):
        # admin 行为不变：空 mode → 配置缺省 bypass
        res, captured = self._post_submit(
            True, {"prompt": "p", "cwd": str(self._proj)})
        self.assertEqual(res.get_json()["permission_mode"], "bypass")
        self.assertIn("--dangerously-skip-permissions", captured["cmd"])

    def test_non_admin_continue_downgraded(self):
        # meta 存 bypass（admin 历史任务）：非 admin 续跑不得复用提权
        self._write_meta("ct1", {"task_id": "ct1", "status": "failed",
                                 "session_id": "sess-1",
                                 "cwd": str(self._proj),
                                 "permission_mode": "bypass"})
        captured = {}
        p1, p2, p3, p4 = self._patches(captured)
        with p1, p2, p3, p4:
            res = self.client.post("/api/agent/tasks/ct1/continue", json={},
                                   headers=self._headers(False))
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.get_json()["permission_mode"], "acceptEdits")
        self.assertNotIn("--dangerously-skip-permissions", captured["cmd"])
        # 降级模式落盘（记录如实反映实际执行权限）
        meta = json.loads(self._meta_path("ct1").read_text(encoding="utf-8"))
        self.assertEqual(meta["permission_mode"], "acceptEdits")

    def test_admin_continue_keeps_meta_mode(self):
        self._write_meta("ct2", {"task_id": "ct2", "status": "failed",
                                 "session_id": "sess-2",
                                 "cwd": str(self._proj),
                                 "permission_mode": "bypass"})
        captured = {}
        p1, p2, p3, p4 = self._patches(captured)
        with p1, p2, p3, p4:
            res = self.client.post("/api/agent/tasks/ct2/continue", json={},
                                   headers=self._headers(True))
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.get_json()["permission_mode"], "bypass")
        self.assertIn("--dangerously-skip-permissions", captured["cmd"])

    def test_continue_out_of_bounds_cwd_400(self):
        # 存量 meta 的 cwd 越界 → 续跑 400（与提交同款语义，admin 也不放行）
        outside = Path(self._tmp.name) / "outside"
        outside.mkdir()
        self._write_meta("ct3", {"task_id": "ct3", "status": "failed",
                                 "session_id": "sess-3",
                                 "cwd": str(outside)})
        captured = {}
        p1, p2, p3, p4 = self._patches(captured)
        with p1, p2, p3, p4:
            res = self.client.post("/api/agent/tasks/ct3/continue", json={},
                                   headers=self._headers(True))
        self.assertEqual(res.status_code, 400)
        body = res.get_json()
        self.assertFalse(body["ok"])
        # 不回显越界路径的任何形态（原样/realpath）
        dumped = json.dumps(body, ensure_ascii=False)
        self.assertNotIn(str(outside), dumped)
        self.assertNotIn(os.path.realpath(str(outside)), dumped)
        self.assertEqual(captured, {})  # 未拉起进程


if __name__ == "__main__":
    unittest.main()