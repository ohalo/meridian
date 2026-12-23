# -*- coding: utf-8 -*-
"""盘中 supervisor（计划 B §6）：APScheduler interval job + flock 单实例。

- gunicorn workers=2 无 preload → 两进程调度器都会触发；flock 保证只有一个
  真正执行（startup catchup 同款，app/__init__.py:84-119）。
- APScheduler 回调无 Flask 上下文 → db config 在 init（Flask 上下文内）
  序列化（market_data/scheduler.py:172-190 同款模式）。
- 生命周期：拉起窗口 09:10–15:00；心跳超时（90s）→ SIGKILL + respawn
  （runner T9 干跑重放恢复状态）；15:30 仍 running → 标记 stopping；
  15:45 仍活着 → SIGKILL 兜底（spec §6 窗口语义）。
- exited/stopped/确定性 error 的「当天不 respawn」按 trade_date 界定：
  昨日残留行不阻塞今日拉起（计划原文缺日期界定——照抄会让功能在
  day-2 起被昨日行永久 hold，见 commit message 偏离注记）。
- 可测性：tick(now=, spawner=) 注入；_is_trading_day 可 patch；kill 走
  os.kill（测试 patch）。全部测试零网络零 spawn（Popen 只在
  _default_spawn，测试不触达）。
"""
from __future__ import annotations

import fcntl
import json
import logging
import os
import signal
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from app.child_env import scrub_child_env

logger = logging.getLogger(__name__)

LAUNCH_WINDOW_OPEN = (9, 10)      # 拉起窗口起点（runner 09:15 自进 observe-only）
LAUNCH_WINDOW_CLOSE = (15, 0)     # 此后不拉新 runner
GRACEFUL_STOP_AT = (15, 30)       # 仍 running/starting → 标记 stopping
FORCE_KILL_AT = (15, 45)          # 仍活着（含 stopping）→ SIGKILL 兜底
CALENDAR_BENCHMARK = "000300.XSHG"   # 交易日探测用指数（与账户 benchmark 无关）

_TRADING_DAY_TTL_SEC = 300        # 交易日探测结果 TTL（见 _is_trading_day）

_supervisor_db_config_dict: dict | None = None
_supervisor_batch_db_config_dict: dict | None = None
_supervisor_app = None
_supervisor_lock_path: Path | None = None
_trading_day_cache: dict = {}     # {date: (result: bool, monotonic_ts)}


def _cfg(name, default):
    from app.config import CONFIG, CONFIG_ENV
    cfg = CONFIG[CONFIG_ENV]            # CONFIG 是 dict，非属性袋
    value = getattr(cfg, name, default)
    return default if value is None else value


def _tx():
    from app.paper.db import paper_transaction
    return paper_transaction(db_config_dict=_supervisor_db_config_dict)


def _hhmm(minutes_tuple) -> int:
    return int(minutes_tuple[0]) * 60 + int(minutes_tuple[1])


def _parse_iso(value):
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value))
    except ValueError:
        return None


def _is_trading_day(now: datetime) -> bool:
    """交易日探测：DailyBarProvider 日历（固定指数基准）。

    探测失败/区间无数据 → False（保守：宁可不拉，不误拉——非交易日拉起
    runner 会因行情抓取失败连错熔断）。

    先读后改（计划 T10 Step 3 注记）已核对：get_trade_dates 带**实例级**
    缓存（data_provider.py `_trade_dates_cache`），但 supervisor 每拍新建
    provider → 实例缓存不跨拍存活，60s 每拍仍直连网络 → 按计划在
    本模块加 300s TTL 模块级缓存（按 date 键；探测失败同样入缓存，
    保守语义一致）。

    残余风险注记：盘中当日日线未发布时上游可能无当日 bar → 探测为
    False → 当日不拉起（保守侧）。集成时以真实上游验证盘中可见性；
    若不可见需换探测源（快照/分钟缓存存在性），不在本任务范围。
    """
    day = now.date()
    cached = _trading_day_cache.get(day)
    if cached is not None and \
            (time.monotonic() - cached[1]) <= _TRADING_DAY_TTL_SEC:
        return cached[0]
    result = False
    try:
        from app.paper.data_provider import DailyBarProvider
        provider = DailyBarProvider(_supervisor_db_config_dict)
        # 实码契约：get_trade_dates(benchmark, start: date, end: date)
        # （data_provider.py:337；engine.py:169 传 date 对象）——非 ISO 字符串
        dates = provider.get_trade_dates(CALENDAR_BENCHMARK, day, day)
        result = bool(dates)
    except Exception as exc:  # noqa: BLE001
        logger.warning("trading-day probe failed: %s", exc)
    _trading_day_cache[day] = (result, time.monotonic())
    return result


def _kill_pid(pid):
    """SIGKILL 幂等清理（已死/无权限/非法 pid 均静默）。"""
    if not pid:
        return
    try:
        os.kill(int(pid), signal.SIGKILL)
    except (ProcessLookupError, PermissionError, ValueError, OSError):
        pass


def _set_status(account_id: str, status: str, message: str | None = None,
                pid: int | None = None, now: datetime | None = None):
    # 审查 Minor-5：单一时间源——tick 注入 now 优先（测试 FakeClock），
    # 缺省回落真实时钟（非 tick 的手动调用路径）
    moment = now or datetime.now()
    now_iso = moment.isoformat(timespec="seconds")
    with _tx() as db:
        row = db.fetchone(
            "SELECT account_id FROM paper_runners WHERE account_id = ?",
            (account_id,))
        if row is None:
            db.execute(
                """INSERT INTO paper_runners
                   (account_id, trade_date, pid, status, started_at,
                    last_heartbeat, next_fire_at, message)
                   VALUES (?,?,?,?,?,?,?,?)""",
                (account_id, moment.date().isoformat(), pid, status,
                 now_iso, now_iso, None, message))
        else:
            # 新拉起（starting + 新 pid）时刷新心跳基线，避免沿用上一轮的
            # started_at/last_heartbeat 造成「心跳冻结、supervisor 没跑」的
            # 假象；其余状态变更不刷新心跳，保证 90s 超时检测仍有效
            if status == "starting" and pid is not None:
                db.execute(
                    """UPDATE paper_runners
                       SET status = ?, message = ?, pid = ?,
                           started_at = ?, last_heartbeat = ?, next_fire_at = NULL
                       WHERE account_id = ?""",
                    (status, message, pid, now_iso, now_iso, account_id))
            else:
                db.execute(
                    """UPDATE paper_runners
                       SET status = ?, message = ?, pid = COALESCE(?, pid)
                       WHERE account_id = ?""",
                    (status, message, pid, account_id))


def _default_spawn(acct: dict) -> int:
    """subprocess 拉起：python -m app.paper.runner --account <id>。

    cwd = backtest 包根（app 可导入）；env 经 scrub_child_env 脱敏后继承
    os.environ（runner 进程内 exec 用户策略代码——DB 密码/网关 token 等
    机密键不透传；BACKTEST_* 路径保留，mariadb 权威连接参数走下方
    PAPER_RUNNER_DB_CONFIG 注入通道）；stdout/stderr 追加
    logs/paper_runner_<id>.log。
    测试红线：本函数只在生产路径触达（测试全部注入 spawner 替身）。
    """
    base = Path(__import__("app").__file__).resolve().parents[1]
    from app.paper.db import get_paper_db_path
    log_dir = get_paper_db_path().parent / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / f"paper_runner_{acct['id']}.log"
    env = scrub_child_env(os.environ)
    if _supervisor_db_config_dict:
        # mariadb（NAS 生产）权威连接参数：runner main() 解析此 env 构造
        # db_config_dict；sqlite 场景透传无害。缺此注入则 mariadb 下 runner
        # 只能拿 from_flask_config 默认值 localhost/root/空密码，必连不上。
        env["PAPER_RUNNER_DB_CONFIG"] = json.dumps(_supervisor_db_config_dict)
    batch_cfg = _supervisor_batch_db_config_dict
    if batch_cfg is None and _supervisor_db_config_dict and \
            _supervisor_db_config_dict.get("db_type") == "mariadb":
        # mariadb 下 paper 与 batch 登记表同库，兼容只注入了 paper 凭据的调用
        batch_cfg = _supervisor_db_config_dict
    if batch_cfg:
        # batch 登记表（strategy_source）独立连接参数：子进程 env 脱敏剔除
        # DB_*，不注入则 runner setup() 读不到策略登记行、永留 starting
        env["PAPER_RUNNER_BATCH_DB_CONFIG"] = json.dumps(batch_cfg)
    with open(log_path, "a", encoding="utf-8") as log_file:
        log_file.write(f"\n==== spawn {datetime.now().isoformat()} ====\n")
        log_file.flush()
        proc = subprocess.Popen(
            [sys.executable, "-m", "app.paper.runner",
             "--account", str(acct["id"])],
            cwd=str(base), stdout=log_file, stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL, start_new_session=True, env=env)
    logger.info("spawned paper runner account=%s pid=%s log=%s",
                acct["id"], proc.pid, log_path)
    return proc.pid


def _reap_stale_rows(accounts_runners: dict, now: datetime):
    """非交易日清理：昨日残留 running/starting/stopping 行 → stopped。"""
    today = now.date().isoformat()
    for acct_id, row in accounts_runners.items():
        if not row:
            continue
        if row.get("trade_date") != today and \
                row.get("status") in ("running", "starting", "stopping"):
            _kill_pid(row.get("pid"))
            _set_status(acct_id, "stopped", "非交易日清理残留 runner 行",
                        now=now)


def _supervisor_tick_inner(now: datetime, spawner) -> dict:
    timeout = int(_cfg("PAPER_RUNNER_HEARTBEAT_TIMEOUT", 90))
    minute_of_day = now.hour * 60 + now.minute
    launch_open = _hhmm(LAUNCH_WINDOW_OPEN)
    launch_close = _hhmm(LAUNCH_WINDOW_CLOSE)
    graceful_at = _hhmm(GRACEFUL_STOP_AT)
    force_at = _hhmm(FORCE_KILL_AT)
    today_iso = now.date().isoformat()

    with _tx() as db:
        accounts = [dict(a) for a in db.fetchall(
            "SELECT * FROM paper_accounts WHERE status = 'running'"
            " AND execution_mode IN ('minute', 'tick') ORDER BY created_at")
            or []]
        runners = {}
        for acct in accounts:
            row = db.fetchone(
                "SELECT * FROM paper_runners WHERE account_id = ?",
                (acct["id"],))
            runners[acct["id"]] = dict(row) if row else None

    if not _is_trading_day(now):
        _reap_stale_rows(runners, now)
        return {"skipped": "not-trading-day", "accounts": len(accounts)}

    results = []
    for acct in accounts:
        acct_id = acct["id"]
        row = runners.get(acct_id) or {}
        status = row.get("status")
        pid = row.get("pid")
        demoted_hb = False   # 本拍是否经历心跳超时降级（Minor-1 合成消息用）

        # 1) 收盘兜底：15:45 仍活着（含 stopping）→ SIGKILL；15:30 → stopping
        if minute_of_day >= force_at and \
                status in ("running", "starting", "stopping"):
            _kill_pid(pid)
            _set_status(acct_id, "error", "收盘兜底清理（15:45 SIGKILL）",
                        now=now)
            results.append((acct_id, "force-killed"))
            continue
        if minute_of_day >= graceful_at and status in ("running", "starting"):
            _set_status(acct_id, "stopping", "收盘优雅退出（15:30）", now=now)
            results.append((acct_id, "stopping"))
            continue

        # 2) 心跳存活检查（running/starting/stopping 三态）
        if status in ("running", "starting", "stopping"):
            hb = _parse_iso(row.get("last_heartbeat")) \
                or _parse_iso(row.get("started_at"))
            if hb and (now - hb).total_seconds() <= timeout:
                results.append((acct_id,
                                "stopping" if status == "stopping" else "alive"))
                continue
            _kill_pid(pid)
            if status == "stopping":
                # 停止请求已下但进程无响应 → 兑现停止
                _set_status(acct_id, "stopped",
                            "停止请求兑现（进程无响应，SIGKILL）", now=now)
                results.append((acct_id, "stopped-killed"))
                continue
            demoted_hb = True
            _set_status(acct_id, "error",
                        f"心跳超时（{timeout}s），待 respawn", now=now)
            # fall through 到拉起（心跳超时 error 允许 respawn）

        # 3) 拉起/hold 判定（「当天不重拉」按 trade_date 界定——
        #    昨日残留行不阻塞今日；计划原文缺此界定，见模块 docstring）
        if status in ("exited", "stopped") \
                and row.get("trade_date") == today_iso:
            results.append((acct_id, status))       # 当日不重拉
            continue
        message = row.get("message") or ""
        if status == "error" and row.get("trade_date") == today_iso \
                and ("spawn failed" in message
                     or "心跳超时" not in message):
            # 确定性错误 hold（防崩溃循环）——纯「心跳超时」error 仍允许
            # respawn；spawn failed（含心跳超时降级后的合成消息）则 hold
            results.append((acct_id, "error-held"))
            continue
        if not (launch_open <= minute_of_day < launch_close):
            results.append((acct_id, "outside-launch-window"))
            continue
        try:
            new_pid = spawner(acct)
            _set_status(acct_id, "starting", f"spawned pid={new_pid}",
                        pid=new_pid, now=now)
            results.append((acct_id, f"spawned:{new_pid}"))
        except Exception as exc:  # noqa: BLE001 — 单账户拉起失败不影响其它
            logger.exception("spawn failed for %s", acct_id)
            # 审查 Minor-1：心跳超时降级后 spawn 失败 → 保留降级标记
            # （诊断可见触发源；hold 判定按 spawn failed 标记兜住）
            msg = f"spawn failed: {exc}"
            if demoted_hb:
                msg = f"心跳超时（{timeout}s）降级后 {msg}"
            _set_status(acct_id, "error", msg, now=now)
            results.append((acct_id, "spawn-failed"))
    return {"accounts": len(accounts), "results": results}


def intraday_supervisor_tick(now: datetime | None = None,
                             spawner=None) -> dict:
    """supervisor 一拍（APScheduler interval job；测试注入 now/spawner）。"""
    if not _cfg("PAPER_INTRADAY_ENABLED", False):
        # 安全红线：总开关默认关——显式 env 开启后才可能拉起盘中进程
        return {"skipped": "disabled"}
    if _supervisor_db_config_dict is None:
        logger.error("supervisor db config missing; skipping tick")
        return {"skipped": "no-config"}
    # flock 单实例（gunicorn workers=2 双调度器；catchup 同款模式）
    lock_handle = None
    try:
        lock_path = _supervisor_lock_path
        if lock_path is None:
            from app.paper.db import get_paper_db_path
            lock_path = get_paper_db_path().parent / "paper_intraday.lock"
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        lock_handle = open(lock_path, "a+")
        fcntl.flock(lock_handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except (ImportError, OSError):
        if lock_handle is not None:
            lock_handle.close()
        return {"skipped": "lock-busy"}     # 其他 worker 正在执行
    try:
        return _supervisor_tick_inner(now or datetime.now(),
                                      spawner or _default_spawn)
    except Exception:  # noqa: BLE001 — 调度 job 兜底：异常不传播
        logger.exception("intraday supervisor tick failed")
        return {"error": True}
    finally:
        lock_handle.close()


def init_intraday_supervisor():
    """create_app 时注册 supervisor interval job（需 Flask 上下文）。

    init_paper_scheduler（market_data/scheduler.py:172-190）同款模式：
    db config 序列化 + app 对象引用；interval = PAPER_INTRADAY_SUPERVISOR_INTERVAL。
    总开关默认关：job 注册但 tick 首行即 disabled 跳过（零副作用），
    env PAPER_INTRADAY_ENABLED=true 显式开启后才生效。
    """
    global _supervisor_db_config_dict, _supervisor_batch_db_config_dict
    global _supervisor_app, _supervisor_lock_path
    from flask import current_app
    from app.database import DatabaseConfig
    from app.market_data.scheduler import get_scheduler

    # 审查 Important-1：TESTING 下不注册 job——get_scheduler() 是已启动
    # 单例，注册后 job 存活整个测试会话并每 60s tick：用例临时翻开
    # PAPER_INTRADAY_ENABLED 时会与临时库/临时锁文件竞争 flock、拉起
    # 真实 runner（网络探测），reap 路径更可触真实 os.kill（测试红线：
    # 不得真杀活进程）。生产 gunicorn TESTING=False，不受影响。
    try:
        if current_app.config.get("TESTING"):
            logger.info("intraday supervisor job not registered (TESTING)")
            return
    except RuntimeError:
        pass    # 无 app ctx——保持原行为（后续赋值照旧）

    _supervisor_db_config_dict = \
        DatabaseConfig.from_flask_config("paper").to_dict()
    _supervisor_batch_db_config_dict = \
        DatabaseConfig.from_flask_config("batch").to_dict()
    try:
        _supervisor_app = current_app._get_current_object()
    except RuntimeError:
        _supervisor_app = None
    from app.paper.db import get_paper_db_path
    paper_path = get_paper_db_path()
    paper_path.parent.mkdir(parents=True, exist_ok=True)
    _supervisor_lock_path = paper_path.parent / "paper_intraday.lock"

    interval = max(10, int(_cfg("PAPER_INTRADAY_SUPERVISOR_INTERVAL", 60)))
    scheduler = get_scheduler()
    try:
        scheduler.remove_job("paper_intraday_supervisor")
    except Exception:  # noqa: BLE001 — 未注册过 job 时 remove 抛错
        pass
    scheduler.add_job(intraday_supervisor_tick, trigger="interval",
                      seconds=interval, id="paper_intraday_supervisor",
                      replace_existing=True)
    logger.info("intraday supervisor scheduled every %ss (enabled=%s)",
                interval, _cfg("PAPER_INTRADAY_ENABLED", False))
