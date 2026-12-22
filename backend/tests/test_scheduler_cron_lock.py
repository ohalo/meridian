# -*- coding: utf-8 -*-
"""scheduler cron 入口的跨进程互斥（flock）。

gunicorn workers=2（无 preload）→ 每个 worker 的 create_app 各注册一份
APScheduler，同一 cron 在两个进程各触发一次：paper_daily 15:30 对同一
账户重复模拟/重复落库；market_data_cron 的 TaskManager._has_running_task
是进程内锁，挡不住另一个 worker（双份 rqalpha 子进程）。_with_cron_lock
给注册的全部 cron 入口包非阻塞 flock：拿不到锁 = 其他进程正在执行 →
logger.info 跳过（不报错）。豁免：paper_intraday_supervisor 注册在
app/paper/supervisor.py，tick 内部已自带 flock（paper_intraday.lock）。

钉子：锁被占时任务体不执行 / 释放后可执行 / body 执行期间锁仍被持有 /
body 异常仍释放锁 / 基础设施故障（权限拒绝）走 warning 不误标为锁被占 /
两个注册路径的 job func 都带锁包装标记。
注册测试用假 scheduler——不触 get_scheduler() 已启动单例（同
test_paper_supervisor 的约定：单例存活整个测试会话）。
"""
import fcntl
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.market_data import scheduler as sched_mod  # noqa: E402


class CronLockWrapperTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.lock_dir = Path(self._tmp.name)
        patcher = patch.object(sched_mod, "_cron_lock_dir",
                               return_value=self.lock_dir)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _lock_path(self, job_id):
        return self.lock_dir / f"{job_id}.lock"

    def _hold_lock(self, job_id):
        """占住锁文件（模拟另一 worker 持锁）；返回打开的 fd，close 即释放。"""
        fd = open(self._lock_path(job_id), "a+")
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return fd

    def test_lock_busy_body_not_executed(self):
        # 锁被占：任务体不执行、也不报错（返回 None 跳过）
        calls = []
        wrapped = sched_mod._with_cron_lock("paper_daily",
                                            lambda: calls.append(1))
        fd = self._hold_lock("paper_daily")
        try:
            with patch.object(sched_mod.logger, "info") as m_info, \
                    patch.object(sched_mod.logger, "warning") as m_warn:
                self.assertIsNone(wrapped())
        finally:
            fd.close()
        self.assertEqual(calls, [])
        # 竞争 ≠ 故障：info 恰一次（跳过日志）、warning 必不调——
        # warning 专属权限拒绝等基础设施错误（误标会误导排障方向）
        m_info.assert_called_once()
        m_warn.assert_not_called()

    def test_executes_after_lock_released(self):
        calls = []
        wrapped = sched_mod._with_cron_lock("paper_daily",
                                            lambda: calls.append(1))
        fd = self._hold_lock("paper_daily")
        wrapped()          # 锁被占 → 跳过
        fd.close()         # 释放
        wrapped()          # 拿得到锁 → 执行
        self.assertEqual(calls, [1])

    def test_lock_held_during_body_and_released_after(self):
        # body 执行期间锁仍被持有（二次获取必失败）；结束后锁可再获取
        states = []

        def body():
            fd2 = open(self._lock_path("job1"), "a+")
            try:
                fcntl.flock(fd2, fcntl.LOCK_EX | fcntl.LOCK_NB)
                states.append("acquired")
            except OSError:
                states.append("busy")
            finally:
                fd2.close()

        sched_mod._with_cron_lock("job1", body)()
        self.assertEqual(states, ["busy"])
        fd3 = self._hold_lock("job1")   # body 结束后锁必须已释放
        fd3.close()

    def test_body_exception_still_releases_lock(self):
        def boom():
            raise RuntimeError("body failed")
        with self.assertRaises(RuntimeError):
            sched_mod._with_cron_lock("job2", boom)()
        fd = self._hold_lock("job2")    # finally 已释放锁
        fd.close()

    def test_args_and_result_passed_through(self):
        seen = []

        def body(a, b=None):
            seen.append((a, b))
            return "ret"

        wrapped = sched_mod._with_cron_lock("job3", body)
        self.assertEqual(wrapped("x", b="y"), "ret")
        self.assertEqual(seen, [("x", "y")])

    def test_infra_error_warns_not_mislabeled_as_contention(self):
        # 基础设施故障（锁文件 open 被权限拒绝）→ warning 带堆栈 + 返回
        # None 跳过；不得误标为「其他进程正在执行」（info），任务体不执行
        calls = []
        wrapped = sched_mod._with_cron_lock("job4", lambda: calls.append(1))
        with patch("builtins.open",
                   side_effect=PermissionError(13, "Permission denied")), \
                patch.object(sched_mod.logger, "warning") as warned, \
                patch.object(sched_mod.logger, "info") as info:
            self.assertIsNone(wrapped())
        warned.assert_called_once()
        self.assertTrue(warned.call_args.kwargs.get("exc_info"))
        info.assert_not_called()
        self.assertEqual(calls, [])


class _FakeScheduler:
    """假 APScheduler：只记录 add_job（不启动后台线程）。"""

    def __init__(self):
        self.jobs = {}

    def remove_job(self, job_id):
        self.jobs.pop(job_id, None)

    def add_job(self, func, trigger=None, id=None, replace_existing=True):
        self.jobs[id] = func


class CronRegistrationWrappedTest(unittest.TestCase):
    """update_*_schedule 注册路径：job func 必须带 flock 包装标记。"""

    def test_both_cron_jobs_registered_wrapped(self):
        fake = _FakeScheduler()
        with patch.object(sched_mod, "get_scheduler", return_value=fake):
            sched_mod.update_paper_schedule("30 15 * * 1-5")
            sched_mod.update_cron_schedule("0 4 1 * *")
        self.assertEqual(set(fake.jobs), {"paper_daily", "market_data_cron"})
        self.assertEqual(fake.jobs["paper_daily"]._cron_locked_job,
                         "paper_daily")
        self.assertEqual(fake.jobs["market_data_cron"]._cron_locked_job,
                         "market_data_cron")
        # 包装后的入口跑起来仍受锁保护（锁目录重定向到 tmp，不写真实库目录）
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(sched_mod, "_paper_db_config_dict", None):
            with patch.object(sched_mod, "_cron_lock_dir",
                              return_value=Path(tmp)):
                # paper_daily 包装体：_paper_db_config_dict 钉为 None →
                # handler 记 error 后返回（不触库）；能跑到那一步即说明
                # 包装层放行且未抛错
                self.assertIsNone(fake.jobs["paper_daily"]())


if __name__ == "__main__":
    unittest.main()
