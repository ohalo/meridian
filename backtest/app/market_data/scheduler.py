"""Scheduler for cron jobs."""
import errno
import fcntl

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from pathlib import Path
from datetime import datetime
import logging

from app.database import DatabaseConfig, get_db_connection

logger = logging.getLogger(__name__)

_scheduler = None


# =========================
# cron 跨进程互斥（flock）
# =========================
# gunicorn workers=2（无 preload）→ 每个 worker 的 create_app 各注册一份
# APScheduler，同一 cron 在两个进程各触发一次。进程内互斥（如
# TaskManager._has_running_task）挡不住另一个 worker：15:30 paper_daily
# 会对同一账户重复模拟/重复落库，market_data_cron 会重复拉起 rqalpha
# 子进程。统一用非阻塞 flock 收口——锁竞争（拿不到锁 = 其他进程正在
# 执行）logger.info 跳过；其余锁获取失败（目录权限变更/磁盘满等基础
# 设施故障）logger.warning 带堆栈，两者都跳过本次执行、不崩调度器
# （区分二者以免把基础设施故障误标成"锁被占"引偏排障）。范式同
# startup catchup（app/__init__.py）与盘中 supervisor tick
# （app/paper/supervisor.py）。
#
# 豁免说明：同一调度器上第三个 job paper_intraday_supervisor 注册在
# app/paper/supervisor.py，其 intraday_supervisor_tick 内部已自带 flock
# （paper_intraday.lock），无需在此重复包一层。

def _cron_lock_dir() -> Path:
    """cron 互斥锁的统一运行时目录。

    与既有锁文件同约定（paper_catchup.lock / paper_intraday.lock：paper
    库文件同目录，BACKTEST_BASE_DIR 侧）；env 解析、不依赖 Flask 上下文
    （APScheduler 后台线程可调）。测试可 patch 本函数重定向。
    """
    from app.paper.db import get_paper_db_path
    return get_paper_db_path().parent


def _with_cron_lock(job_id: str, func):
    """给 cron 任务入口包一层非阻塞 flock（跨进程互斥）。

    锁文件 ``<运行时目录>/<job_id>.lock``；锁竞争（BlockingIOError/
    EAGAIN/EWOULDBLOCK，即其他进程持锁）→ logger.info 跳过；其余锁
    获取失败（权限/磁盘满/导入失败等基础设施错误）→ logger.warning
    带堆栈。两者都返回 None（不抛错、不崩调度器）；拿到锁 → 执行
    func，finally 释放。body 异常照常向上传播（APScheduler 兜底记录），
    锁仍释放。
    """
    def _locked(*args, **kwargs):
        lock_handle = None
        try:
            lock_dir = _cron_lock_dir()
            lock_dir.mkdir(parents=True, exist_ok=True)
            lock_handle = open(lock_dir / f"{job_id}.lock", "a+")
            fcntl.flock(lock_handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except (ImportError, OSError) as exc:
            if lock_handle is not None:
                lock_handle.close()
            # 仅锁竞争按「其他进程正在执行」info 跳过；基础设施故障
            # warning 带堆栈（同样返回 None，避免误导排障方向）
            contention = (isinstance(exc, BlockingIOError)
                          or (isinstance(exc, OSError) and exc.errno
                              in (errno.EWOULDBLOCK, errno.EAGAIN)))
            if contention:
                logger.info("cron %s 跳过（其他进程正在执行）", job_id)
            else:
                logger.warning("cron %s 锁获取失败（基础设施错误），跳过本次执行",
                               job_id, exc_info=True)
            return None
        try:
            return func(*args, **kwargs)
        finally:
            lock_handle.close()

    _locked._cron_locked_job = job_id
    _locked.__name__ = getattr(func, "__name__", job_id)
    _locked.__doc__ = getattr(func, "__doc__", None)
    return _locked

# Serialized DB config stored at init_scheduler() time (Flask context).
# APScheduler callbacks run in background threads without Flask context,
# so this dict is used to reconnect without current_app.
# init_scheduler() is called exactly once during app startup (create_app).
_db_config_dict: dict = None


def get_scheduler():
    """Get scheduler singleton."""
    global _scheduler
    if _scheduler is None:
        _scheduler = BackgroundScheduler(daemon=True)
        _scheduler.start()
        logger.info('APScheduler started')
    return _scheduler


def load_cron_config() -> dict:
    """Load cron configuration from database."""
    with get_db_connection(config_dict=_db_config_dict) as db:
        return db.fetchone("SELECT * FROM market_data_cron_config WHERE id = 1")


def cron_job_handler():
    """Cron job handler."""
    from app.market_data.task_manager import get_task_manager
    from app.market_data.tasks import do_full_download, do_incremental_update

    config = load_cron_config()

    if not config or not config['enabled']:
        logger.info('Cron job disabled, skipping')
        _log_cron_run(None, 'skipped', '定时任务未启用')
        return

    tm = get_task_manager()

    # Check for running tasks (mutex)
    if tm._has_running_task():
        logger.warning('Task already running, skipping cron job')
        _log_cron_run(None, 'skipped', '已有任务正在运行')
        return

    # Submit task based on config
    task_type = config['task_type']
    try:
        if task_type == 'full':
            task_id = tm.submit_task('full', do_full_download, source='cron')
        elif task_type == 'incremental':
            task_id = tm.submit_task('incremental', do_incremental_update, source='cron')
        elif task_type == 'etf_nav':
            from app.market_data.services.etf_nav_service import EtfNavService
            task_id = tm.submit_task('etf_nav', EtfNavService.update_nav_task,
                                     task_args=(False, 14), source='cron')
        else:
            raise ValueError(f'Unknown task type: {task_type}')

        logger.info(f'Cron job submitted task: {task_id}')
        _log_cron_run(task_id, 'success', f'已提交任务: {task_id}')

    except Exception as e:
        logger.error(f'Cron job failed: {str(e)}')
        _log_cron_run(None, 'failed', str(e))


def _log_cron_run(task_id, status: str, message: str):
    """Log cron run."""
    with get_db_connection(config_dict=_db_config_dict) as db:
        db.execute(
            """INSERT INTO market_data_cron_logs
               (task_id, trigger_time, status, message)
               VALUES (?, ?, ?, ?)""",
            (task_id, datetime.utcnow().isoformat(), status, message)
        )


def update_cron_schedule(cron_expression: str):
    """Update cron schedule."""
    scheduler = get_scheduler()

    # Remove only the market-data job (keep paper_daily and other jobs intact)
    try:
        scheduler.remove_job('market_data_cron')
    except Exception:
        pass

    # Add new job
    # flock 跨进程互斥：handler 里的 TaskManager._has_running_task 是
    # 进程内锁，两个 worker 各有一份 TaskManager——不包锁会双份提交
    # rqalpha 下载/更新子进程并双写任务表。
    if cron_expression:
        trigger = CronTrigger.from_crontab(cron_expression)
        scheduler.add_job(
            _with_cron_lock('market_data_cron', cron_job_handler),
            trigger=trigger,
            id='market_data_cron',
            replace_existing=True
        )
        logger.info(f'Cron schedule updated: {cron_expression}')


# =========================
# 模拟实盘（Paper Trading）每日任务
# =========================

# Serialized paper DB config + app object stored at init_paper_scheduler()
# time, so the APScheduler callback can run without a Flask request context
# (same pattern as _db_config_dict above). The app object is pushed as an
# app context inside the job: engine → runner.load_strategy reads
# current_app.config['BACKTEST_BASE_DIR'].
_paper_db_config_dict: dict = None
_paper_app = None


def get_paper_db_config_dict():
    """Serialized paper DB config for background threads (None before init)."""
    return _paper_db_config_dict


def paper_cron_job_handler():
    """Run the daily paper-trading simulation for all running accounts."""
    from app.paper.engine import run_daily_for_all_accounts

    if _paper_db_config_dict is None:
        logger.error('Paper DB config missing; skipping paper cron job')
        return

    try:
        if _paper_app is not None:
            with _paper_app.app_context():
                results = run_daily_for_all_accounts(_paper_db_config_dict,
                                                     source='cron')
        else:
            results = run_daily_for_all_accounts(_paper_db_config_dict,
                                                 source='cron')
        summary = ', '.join(
            f"{r.get('account_id', '?')[:8]}:{r.get('status')}" for r in results
        ) or '无运行中的账户'
        logger.info(f'Paper cron job finished: {summary}')
    except Exception as e:
        logger.error(f'Paper cron job failed: {str(e)}')


def update_paper_schedule(cron_expression: str):
    """Register/replace the paper_daily cron job (idempotent)."""
    scheduler = get_scheduler()
    try:
        scheduler.remove_job('paper_daily')
    except Exception:
        pass
    if cron_expression:
        trigger = CronTrigger.from_crontab(cron_expression)
        # flock 跨进程互斥：两个 worker 的调度器都在 15:30 触发时，
        # run_daily_for_all_accounts 会对同一账户重复模拟/重复落库。
        scheduler.add_job(
            _with_cron_lock('paper_daily', paper_cron_job_handler),
            trigger=trigger,
            id='paper_daily',
            replace_existing=True
        )
        logger.info(f'Paper cron schedule updated: {cron_expression}')


def init_paper_scheduler():
    """Initialize the paper-trading cron on app startup (Flask context required)."""
    global _paper_db_config_dict, _paper_app
    from flask import current_app
    from app.database import DatabaseConfig

    _paper_db_config_dict = DatabaseConfig.from_flask_config('paper').to_dict()
    try:
        _paper_app = current_app._get_current_object()
    except RuntimeError:
        _paper_app = None

    cron_expression = str(current_app.config.get('PAPER_TRADE_CRON', '') or '').strip()
    if cron_expression:
        try:
            update_paper_schedule(cron_expression)
            logger.info(f'Paper cron schedule loaded: {cron_expression}')
        except Exception:
            logger.exception(f'Invalid PAPER_TRADE_CRON: {cron_expression!r}')


def init_scheduler():
    """Initialize scheduler on app startup.

    Must be called once within a Flask application context (e.g., from create_app).
    Stores the DB connection config so that APScheduler background threads can
    connect without a Flask context.
    """
    global _db_config_dict

    config = DatabaseConfig.from_flask_config('market_data')
    _db_config_dict = config.to_dict()

    cron_config = load_cron_config()

    if cron_config and cron_config['enabled'] and cron_config['cron_expression']:
        update_cron_schedule(cron_config['cron_expression'])
        logger.info(f'Cron schedule loaded: {cron_config["cron_expression"]}')
