# -*- coding: utf-8 -*-
"""supervisor：拉起窗口 / 心跳 respawn / 收盘兜底 / flock / 交易日 /
daily 引擎 execution_mode 过滤。全部离线（spawner/kill/日历注入）。

安全红线：任何用例不得真 spawn runner 子进程（spawner 注入替身 +
os.kill patch + 日历 patch）；PAPER_INTRADAY_ENABLED 默认关（config.py），
setUp 显式开启——_cfg 运行时读全局 CONFIG（APScheduler 回调无 Flask
上下文，与 runner._cfg 同款）。
"""
import fcntl
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

from flask import Flask

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

REF = datetime(2026, 12, 15, 10, 0, 0)     # 固定参考时刻（心跳基线一致）


class SupervisorTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self._old_env = {k: os.environ.get(k) for k in
                         ("BACKTEST_BASE_DIR", "BACKTEST_PAPER_DB_PATH")}
        os.environ["BACKTEST_BASE_DIR"] = str(self.base)
        os.environ["BACKTEST_PAPER_DB_PATH"] = str(self.base / "paper.sqlite3")
        app = Flask(__name__)
        app.config.update(DB_TYPE="sqlite",
                          BACKTEST_BASE_DIR=str(self.base),
                          BACKTEST_PAPER_DB_PATH=str(self.base / "paper.sqlite3"),
                          TESTING=True)
        self.app_ctx = app.app_context()
        self.app_ctx.push()
        from app.database import DatabaseConfig, get_db_connection
        from app.paper.db import init_paper_database
        with get_db_connection("paper") as db:
            init_paper_database(db)
        self.config_dict = DatabaseConfig.from_flask_config("paper").to_dict()
        # 安全红线：盘中总开关默认关（config.py），测试显式开启；
        # tearDown 恢复原值（类属性 shadow，不影响其它模块）
        from app.config import CONFIG, CONFIG_ENV
        self._cfg_env = CONFIG[CONFIG_ENV]
        self._saved_enabled = self._cfg_env.PAPER_INTRADAY_ENABLED
        self._cfg_env.PAPER_INTRADAY_ENABLED = True
        import app.paper.supervisor as supervisor
        self.sup = supervisor
        self._saved = (supervisor._supervisor_db_config_dict,
                       supervisor._supervisor_lock_path)
        supervisor._supervisor_db_config_dict = self.config_dict
        supervisor._supervisor_lock_path = self.base / "paper_intraday.lock"
        self.spawned = []
        self.killed = []

    def tearDown(self):
        (self.sup._supervisor_db_config_dict,
         self.sup._supervisor_lock_path) = self._saved
        self._cfg_env.PAPER_INTRADAY_ENABLED = self._saved_enabled
        self.app_ctx.pop()
        for k, v in self._old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self.tmp.cleanup()

    # ---- 注入替身 ----

    def spawner(self, acct):
        self.spawned.append(acct["id"])
        return 4242

    def killer(self, pid, sig=None):
        # 计划偏离注记：os.kill(pid, sig) 传两参——计划原文单参 killer 使
        # side_effect 抛 TypeError 被 tick 兜底吞掉（killed 恒空，3 用例
        # 假失败）；实现 _kill_pid 不变，替身签名补齐第二参
        self.killed.append(pid)

    def tick(self, now=None, trading_day=True, spawner=None):
        now = now or REF
        with mock.patch.object(self.sup, "_is_trading_day",
                               return_value=trading_day), \
             mock.patch.object(self.sup.os, "kill", side_effect=self.killer):
            return self.sup.intraday_supervisor_tick(
                now=now, spawner=spawner or self.spawner)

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

    def _runner_row(self, acct_id="acct1", status="running", pid=None,
                    heartbeat=None, message=None, trade_date="2026-12-15"):
        from app.paper.db import paper_transaction
        iso = (heartbeat or REF).isoformat(timespec="seconds")
        with paper_transaction() as db:
            db.replace_into(
                "paper_runners",
                ["account_id", "trade_date", "pid", "status", "started_at",
                 "last_heartbeat", "next_fire_at", "message"],
                (acct_id, trade_date, pid, status, iso, iso, None,
                 message))

    def _row(self, acct_id="acct1"):
        from app.paper.db import paper_transaction
        with paper_transaction() as db:
            return db.fetchone(
                "SELECT * FROM paper_runners WHERE account_id = ?",
                (acct_id,))

    # ---- 用例 ----

    def test_spawn_in_launch_window(self):
        self._account()
        result = self.tick()
        self.assertEqual(self.spawned, ["acct1"])
        row = self._row()
        self.assertEqual(row["status"], "starting")
        self.assertEqual(row["pid"], 4242)
        self.assertIn("results", result)

    def test_no_spawn_outside_window(self):
        self._account()
        self.tick(now=datetime(2026, 12, 15, 15, 10, 0))
        self.assertEqual(self.spawned, [])       # 15:00 后不拉新 runner

    def test_exited_and_deterministic_error_held(self):
        self._account()
        self._runner_row(status="exited")
        self.tick()
        self.assertEqual(self.spawned, [])       # 当日正常收尾不重拉
        self._runner_row(status="error", message="策略不存在: s1")
        self.tick()
        self.assertEqual(self.spawned, [])       # 确定性错误 hold（防崩溃循环）

    def test_heartbeat_timeout_respawn(self):
        self._account()
        stale = REF - timedelta(seconds=120)
        self._runner_row(status="running", pid=4321, heartbeat=stale)
        self.tick()
        self.assertEqual(self.killed, [4321])    # 旧进程 SIGKILL
        self.assertEqual(self.spawned, ["acct1"])
        self.assertEqual(self._row()["status"], "starting")

    def test_heartbeat_error_row_respawned(self):
        # 心跳超时标记的 error 行（消息含「心跳超时」）→ 允许 respawn
        self._account()
        stale = REF - timedelta(seconds=120)
        self._runner_row(status="error", pid=4321, heartbeat=stale,
                         message="心跳超时（90s），待 respawn")
        self.tick()
        self.assertEqual(self.spawned, ["acct1"])

    def test_heartbeat_timeout_error_mark_persisted(self):
        # 审查 Minor-1a：心跳超时降级 error 标记持久钉——stale 心跳 +
        # 拉起窗外（15:20）→ 旧 pid 被杀 + 行停留 error 且消息含「心跳超时」
        # （降级标记可观察；此类 error 次一交易日仍具 respawn 资格）
        self._account()
        stale = REF - timedelta(seconds=120)
        self._runner_row(status="running", pid=4321, heartbeat=stale)
        self.tick(now=datetime(2026, 12, 15, 15, 20, 0))
        self.assertEqual(self.killed, [4321])
        self.assertEqual(self.spawned, [])          # 15:00 后不拉新
        row = self._row()
        self.assertEqual(row["status"], "error")
        self.assertIn("心跳超时", row["message"])

    def test_heartbeat_timeout_spawn_failed_message_and_hold(self):
        # 审查 Minor-1b：stale 心跳 + spawner 抛错 → 行 error 消息保留
        # 「心跳超时」降级标记（与 spawn failed 合成——诊断可见为何触发
        # respawn）；次拍按 spawn-failed 标记 hold（spawn 失败 = 确定性
        # 错误 → 防崩溃循环，计划生命周期语义）
        self._account()
        stale = REF - timedelta(seconds=120)
        self._runner_row(status="running", pid=4321, heartbeat=stale)
        attempts = []

        def failing_spawner(acct):
            attempts.append(acct["id"])
            raise RuntimeError("Popen exploded")

        self.tick(spawner=failing_spawner)
        row = self._row()
        self.assertEqual(row["status"], "error")
        self.assertIn("心跳超时", row["message"])     # 降级标记保留（合成）
        self.assertIn("spawn failed", row["message"])
        self.assertEqual(attempts, ["acct1"])
        self.tick(spawner=failing_spawner)           # 次拍：确定性错误 hold
        self.assertEqual(attempts, ["acct1"])        # 不再重试 respawn

    def test_alive_heartbeat_no_action(self):
        self._account()
        self._runner_row(status="running", pid=4321, heartbeat=REF)
        self.tick()
        self.assertEqual(self.spawned, [])
        self.assertEqual(self.killed, [])

    def test_graceful_stop_then_force_kill(self):
        self._account()
        self._runner_row(status="running", pid=4321, heartbeat=REF)
        self.tick(now=datetime(2026, 12, 15, 15, 35, 0))
        self.assertEqual(self._row()["status"], "stopping")   # 15:30 优雅退出
        self.assertEqual(self.killed, [])
        self.assertEqual(self.spawned, [])
        self.tick(now=datetime(2026, 12, 15, 15, 50, 0))
        self.assertEqual(self.killed, [4321])                 # 15:45 SIGKILL
        self.assertEqual(self._row()["status"], "error")

    def test_stopping_with_stale_heartbeat_killed(self):
        # 停止请求已下但进程无响应（心跳超时）→ SIGKILL + stopped
        self._account()
        stale = REF - timedelta(seconds=120)
        self._runner_row(status="stopping", pid=4321, heartbeat=stale)
        self.tick()
        self.assertEqual(self.killed, [4321])
        self.assertEqual(self._row()["status"], "stopped")
        self.assertEqual(self.spawned, [])

    def test_paused_account_not_listed(self):
        self._account(status="paused")
        self.tick()
        self.assertEqual(self.spawned, [])

    def test_non_trading_day_skips(self):
        self._account()
        result = self.tick(trading_day=False)
        self.assertEqual(result["skipped"], "not-trading-day")
        self.assertEqual(self.spawned, [])

    def test_non_trading_day_reaps_stale_rows(self):
        # 审查 Minor-2：非交易日清理钉——昨日 running 残留行 → pid 被杀 +
        # 行标记 stopped（计划生命周期：非交易日不拉起且清理残留）
        self._account()
        self._runner_row(status="running", pid=4321,
                         heartbeat=REF - timedelta(days=1),
                         trade_date="2026-12-14")
        result = self.tick(trading_day=False)
        self.assertEqual(result["skipped"], "not-trading-day")
        self.assertEqual(self.killed, [4321])
        row = self._row()
        self.assertEqual(row["status"], "stopped")
        self.assertIn("非交易日", row["message"])

    def test_disabled_skips(self):
        self._account()
        with mock.patch.object(self.sup, "_cfg",
                               side_effect=lambda name, default:
                                   False if name == "PAPER_INTRADAY_ENABLED"
                                   else default):
            result = self.sup.intraday_supervisor_tick(
                now=REF, spawner=self.spawner)
        self.assertEqual(result["skipped"], "disabled")
        self.assertEqual(self.spawned, [])

    def test_disabled_gate_leaves_no_trace(self):
        # 审查 Minor-4：启动门证据补强——flag-off tick 全 no-op：lock 文件
        # 不建（flock 未尝试）、交易日探测不触达、行未动（不读库）、不 spawn
        self._account()
        self._runner_row(status="running", pid=4321, heartbeat=REF)
        lock = self.base / "paper_intraday.lock"
        self.assertFalse(lock.exists())
        with mock.patch.object(self.sup, "_cfg",
                               side_effect=lambda name, default:
                                   False if name == "PAPER_INTRADAY_ENABLED"
                                   else default), \
             mock.patch.object(self.sup, "_is_trading_day") as probe:
            result = self.sup.intraday_supervisor_tick(
                now=REF, spawner=self.spawner)
        self.assertEqual(result["skipped"], "disabled")
        self.assertFalse(lock.exists())        # flock 未尝试 → 无副作用文件
        probe.assert_not_called()              # 交易日探测未触达
        row = self._row()
        self.assertEqual(row["status"], "running")   # 行未动
        self.assertEqual(row["pid"], 4321)
        self.assertEqual(self.spawned, [])

    def test_init_skips_job_registration_under_testing(self):
        # 审查 Important-1 钉：TESTING 下 create_app 接点（init_intraday_supervisor）
        # 不注册后台 job——get_scheduler() 是已启动单例，注册后 job 存活整个
        # 测试会话并每 60s tick：与用例临时 DB/flock/真实网络探测竞争，reap
        # 路径更会触真实 os.kill（测试不得真杀活进程红线）。
        # 注记：本钉走 create_app 所调的同一 init_intraday_supervisor（仓库
        # 无测试调 create_app——直接调会触发 market_data/catchup 全量副作用）；
        # 探针不触 get_scheduler()（避免启动单例），只查模块级引用。
        from app.market_data import scheduler as sched_mod

        def _remove_job():
            sched = sched_mod._scheduler
            if sched is not None:
                try:
                    sched.remove_job("paper_intraday_supervisor")
                except Exception:  # noqa: BLE001
                    pass
        self.addCleanup(_remove_job)
        self.sup.init_intraday_supervisor()    # 当前 app ctx TESTING=True → 门跳过
        sched = sched_mod._scheduler
        job = (sched.get_job("paper_intraday_supervisor")
               if sched is not None else None)
        self.assertIsNone(job)                 # 门生效：job 未注册

    def test_flock_single_instance(self):
        # gunicorn workers=2：另一进程持锁 → 本进程 tick 跳过（flock 语义；
        # 同进程双 fd 模拟——flock 按 open file description 互斥）
        self._account()
        handle = open(self.base / "paper_intraday.lock", "a+")
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            result = self.tick()
            self.assertEqual(result["skipped"], "lock-busy")
            self.assertEqual(self.spawned, [])
        finally:
            handle.close()

    def test_previous_day_rows_do_not_hold_today(self):
        # 跨日：昨日残留 exited/stopped/确定性 error 行不阻塞今日拉起
        # （「当天不 respawn」语义按 trade_date 界定——计划原文缺日期
        # 界定，隔日会被昨日行永久 hold，功能 day-2 起冻结）
        self._account()
        for status, message in (("exited", None), ("stopped", None),
                                ("error", "策略不存在: s1")):
            self._runner_row(status=status, message=message,
                             trade_date="2026-12-14")
            self.spawned.clear()
            self.tick()
            self.assertEqual(self.spawned, ["acct1"],
                             f"昨日 {status} 行不应 hold 今日拉起")

    def test_run_daily_filter_excludes_intraday(self):
        # daily 引擎只跑 execution_mode='daily'（engine.py 过滤）
        # 计划偏离注记：acct_daily 真实 run_account 会走到
        # latest_trade_date 行情探测（网络）——patch DailyBarProvider 使
        # 其离线确定性失败（仍进 daily 路径；failed 记录证明未被过滤），
        # 保持全案零网络
        self._account("acct_minute", mode="minute")
        self._account("acct_daily", mode="daily")
        from app.paper import engine as engine_mod
        from app.paper.engine import run_daily_for_all_accounts
        with mock.patch.object(engine_mod, "DailyBarProvider") as prov:
            prov.return_value.latest_trade_date.side_effect = RuntimeError(
                "offline test: 行情探测禁用")
            results = run_daily_for_all_accounts(self.config_dict,
                                                 source="test")
        ids = {r["account_id"] for r in results}
        self.assertNotIn("acct_minute", ids)
        # daily 账户仍走 daily 引擎（离线确定性失败 → failed 记录）
        self.assertIn("acct_daily", ids)


if __name__ == "__main__":
    unittest.main()
