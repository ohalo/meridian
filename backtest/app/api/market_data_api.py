"""Market data management API endpoints."""
from flask import Blueprint, current_app, jsonify, request
from collections import OrderedDict
from pathlib import Path
import json
import logging
import os
import re
import sys
import threading
import time
import urllib.request
from datetime import datetime

from app.auth import auth_required
from app.database import get_db_connection, get_db_type
from app.market_data.task_manager import get_task_manager
from app.market_data.analyzer import analyze_bundle
from app.market_data.tasks import do_incremental_update, do_full_download
from app.market_data.utils import is_current_month_updated, get_market_data_db_path
from app.market_data import free_quote

bp_market_data = Blueprint('market_data', __name__, url_prefix='/api/market-data')

logger = logging.getLogger(__name__)


def _fail_500(exc, action, **log_kv):
    """统一 500 收口：异常细节（含栈）只进日志，响应仅回通用文案。

    action 同时用作日志主文案与响应 error 文案（消两侧漂移）；log_kv
    （如 task_id）仅附加进日志、绝不进响应。except 分支一行 return 即可。
    """
    if log_kv:
        logger.exception('%s: %s', action, log_kv, exc_info=exc)
    else:
        logger.exception('%s', action, exc_info=exc)
    return jsonify({'error': action}), 500


def _get_bundle_path():
    """Get bundle path."""
    return Path(os.environ.get('RQALPHA_BUNDLE_PATH', '/data/rqalpha/bundle'))


def _ensure_schema_for(db):
    """在已打开的连接上补建缺失表（按方言选 DDL，幂等）。

    后台任务会带自己的 db_config_dict（可能与 'market_data' 不是同一个库），
    所以补建必须针对实际要用的那个连接，否则会写进另一份库里。
    """
    from app.market_data.db_init import init_database, init_database_with_connection

    if db.config.db_type == 'mariadb':
        init_database_with_connection(db)
    elif db.config.sqlite_path:
        path = Path(db.config.sqlite_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        init_database(path)


def _ensure_market_data_schema():
    """Ensure market data tables exist before serving requests.

    App startup already tries to initialize the schema, but that path is wrapped
    in a broad exception handler. Re-run the idempotent init here so first-time
    requests do not fail on missing cache tables like vnpy_stats.
    """
    with get_db_connection('market_data') as db:
        _ensure_schema_for(db)


def _get_vnpy_table_name() -> str:
    """Return the vnpy source table name within the configured database.

    MariaDB connections already bind to DB_NAME, so vnpy source data, task
    metadata, and stats cache should all live in that same database. Accept
    only a simple table identifier here to avoid cross-schema drift.
    """
    table = (os.environ.get('DB_TABLE', 'dbbardata') or 'dbbardata').strip()
    if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', table):
        raise ValueError('DB_TABLE must be a simple table name in the configured database')
    return table


@bp_market_data.route('/overview', methods=['GET'])
@auth_required
def get_overview():
    """Get data overview."""
    try:
        with get_db_connection('market_data') as db:
            row = db.fetchone("SELECT * FROM market_data_stats WHERE id = 1")
            if not row:
                return jsonify({
                    'analyzed': False,
                    'message': '尚未分析数据，请先触发数据分析'
                }), 200
            files = db.fetchall("""
                SELECT file_name, file_path, file_size, modified_at
                FROM market_data_files
                ORDER BY file_name
            """)
        return jsonify({'analyzed': True, 'data': row, 'files': files}), 200

    except Exception as exc:
        return _fail_500(exc, '数据总览查询失败')


@bp_market_data.route('/analyze', methods=['POST'])
@auth_required
def trigger_analyze():
    """Trigger data analysis."""
    try:
        tm = get_task_manager()
        bundle_path = _get_bundle_path()

        source = 'manual'
        if request.json:
            source = request.json.get('source', 'manual')

        task_id = tm.submit_task(
            'analyze',
            analyze_bundle,
            task_args=(bundle_path, tm.db_config_dict),
            source=source
        )

        return jsonify({'task_id': task_id}), 202

    except RuntimeError as e:
        # 409 = 用户可操作冲突（如「已有任务正在运行」），保留原文
        return jsonify({'error': str(e)}), 409
    except Exception as exc:
        return _fail_500(exc, '触发分析失败')


@bp_market_data.route('/download/incremental', methods=['POST'])
@auth_required
def trigger_incremental():
    """Trigger incremental update."""
    bundle_path = _get_bundle_path()
    force = request.json.get('force', False) if request.json else False

    if not force and is_current_month_updated(bundle_path):
        return jsonify({
            'need_confirm': True,
            'message': '检测到当月已有更新，确定要再次更新吗？'
        }), 200

    try:
        tm = get_task_manager()
        task_id = tm.submit_task('incremental', do_incremental_update, source='manual')
        return jsonify({'task_id': task_id}), 202

    except RuntimeError as e:
        # 409 = 用户可操作冲突（如「已有任务正在运行」），保留原文
        return jsonify({'error': str(e)}), 409
    except Exception as exc:
        return _fail_500(exc, '触发增量更新失败')


@bp_market_data.route('/download/full', methods=['POST'])
@auth_required
def trigger_full():
    """Trigger full download."""
    from app.market_data.utils import get_bundle_update_status

    bundle_path = _get_bundle_path()
    force = request.json.get('force', False) if request.json else False

    if not force:
        needs_confirm, message = get_bundle_update_status(bundle_path)
        if needs_confirm and message:
            return jsonify({
                'need_confirm': True,
                'message': message
            }), 200

    try:
        tm = get_task_manager()
        task_id = tm.submit_task('full', do_full_download, source='manual')
        return jsonify({'task_id': task_id}), 202

    except RuntimeError as e:
        # 409 = 用户可操作冲突（如「已有任务正在运行」），保留原文
        return jsonify({'error': str(e)}), 409
    except Exception as exc:
        return _fail_500(exc, '触发全量下载失败')


@bp_market_data.route('/tasks/running', methods=['GET'])
@auth_required
def get_running_task():
    """Get currently running task."""
    try:
        tm = get_task_manager()
        task = tm.get_running_task()
        return jsonify({'task': task}), 200

    except Exception as exc:
        return _fail_500(exc, '查询运行中任务失败')


@bp_market_data.route('/tasks/<task_id>', methods=['GET'])
@auth_required
def get_task_status(task_id: str):
    """Get task status."""
    try:
        tm = get_task_manager()
        task = tm.get_task_status(task_id)

        if not task:
            return jsonify({'error': '任务不存在'}), 404

        return jsonify(task), 200

    except Exception as exc:
        return _fail_500(exc, '查询任务状态失败', task_id=task_id)


@bp_market_data.route('/tasks/<task_id>/retry', methods=['POST'])
@auth_required
def retry_task(task_id: str):
    """Retry failed task."""
    tm = get_task_manager()
    task = tm.get_task_status(task_id)

    if not task:
        return jsonify({'error': '任务不存在'}), 404

    if task['status'] != 'failed':
        return jsonify({'error': '只能重试失败的任务'}), 400

    task_type = task['task_type']
    try:
        if task_type == 'analyze':
            bundle_path = _get_bundle_path()
            new_task_id = tm.submit_task('analyze', analyze_bundle,
                                         task_args=(bundle_path, tm.db_config_dict),
                                         source='retry')
        elif task_type == 'incremental':
            new_task_id = tm.submit_task('incremental', do_incremental_update, source='retry')
        elif task_type == 'full':
            new_task_id = tm.submit_task('full', do_full_download, source='retry')
        else:
            return jsonify({'error': '未知任务类型'}), 400

        return jsonify({'task_id': new_task_id}), 202

    except RuntimeError as e:
        # 409 = 用户可操作冲突（如「已有任务正在运行」），保留原文
        return jsonify({'error': str(e)}), 409
    except Exception as exc:
        return _fail_500(exc, '重试任务失败', task_id=task_id)


@bp_market_data.route('/tasks/<task_id>/logs', methods=['GET'])
@auth_required
def get_task_logs(task_id: str):
    """Get logs for a specific task."""
    try:
        limit = request.args.get('limit', 100, type=int)
        with get_db_connection('market_data') as db:
            logs = db.fetchall(
                "SELECT * FROM market_data_task_logs WHERE task_id = ? "
                "ORDER BY timestamp ASC LIMIT ?",
                (task_id, limit)
            )
        return jsonify({'logs': logs}), 200
    except Exception as exc:
        return _fail_500(exc, '查询任务日志失败', task_id=task_id)


@bp_market_data.route('/cron/config', methods=['GET'])
@auth_required
def get_cron_config():
    """Get cron configuration."""
    try:
        with get_db_connection('market_data') as db:
            row = db.fetchone("SELECT * FROM market_data_cron_config WHERE id = 1")
            if not row:
                db.execute(
                    """INSERT INTO market_data_cron_config
                       (id, enabled, cron_expression, task_type, updated_at)
                       VALUES (1, 1, '0 4 1 * *', 'full', ?)""",
                    (datetime.utcnow().isoformat(),)
                )
                return jsonify({
                    'enabled': True,
                    'cron_expression': '0 4 1 * *',
                    'task_type': 'full'
                }), 200
        return jsonify(row), 200

    except Exception as exc:
        return _fail_500(exc, '读取定时任务配置失败')


@bp_market_data.route('/cron/config', methods=['PUT'])
@auth_required
def update_cron_config():
    """Update cron configuration."""
    data = request.json
    enabled = data.get('enabled', False)
    cron_expression = data.get('cron_expression', '0 2 1 * *')
    task_type = data.get('task_type', 'incremental')

    if task_type not in ('incremental', 'full', 'etf_nav'):
        return jsonify({'error': '无效的任务类型'}), 400

    try:
        from apscheduler.triggers.cron import CronTrigger
        try:
            CronTrigger.from_crontab(cron_expression)
        except Exception:
            return jsonify({'error': '无效的 cron 表达式'}), 400

        with get_db_connection('market_data') as db:
            db.replace_into(
                'market_data_cron_config',
                ['id', 'enabled', 'cron_expression', 'task_type', 'updated_at'],
                (1, 1 if enabled else 0, cron_expression, task_type, datetime.utcnow().isoformat())
            )

        from app.market_data.scheduler import update_cron_schedule
        if enabled:
            update_cron_schedule(cron_expression)
        else:
            update_cron_schedule(None)

        return jsonify({'message': '配置已更新'}), 200

    except Exception as exc:
        return _fail_500(exc, '更新定时任务配置失败')


@bp_market_data.route('/logs', methods=['DELETE'])
@auth_required
def clear_all_logs():
    """Clear all task logs and tasks."""
    try:
        with get_db_connection('market_data') as db:
            db.execute("DELETE FROM market_data_task_logs")
            db.execute("DELETE FROM market_data_tasks")
        return jsonify({'message': '日志已清空'}), 200

    except Exception as exc:
        return _fail_500(exc, '清空日志失败')


@bp_market_data.route('/logs', methods=['GET'])
@auth_required
def get_all_logs():
    """Get all task logs (including manual and cron tasks)."""
    limit = request.args.get('limit', 50, type=int)
    offset = request.args.get('offset', 0, type=int)

    try:
        with get_db_connection('market_data') as db:
            logs = db.fetchall("""
                SELECT
                    tl.log_id,
                    tl.task_id,
                    tl.timestamp,
                    tl.level,
                    tl.message,
                    t.task_type,
                    t.status as task_status,
                    t.source
                FROM market_data_task_logs tl
                LEFT JOIN market_data_tasks t ON tl.task_id = t.task_id
                ORDER BY tl.timestamp DESC
                LIMIT ? OFFSET ?
            """, (limit, offset))
            total_row = db.fetchone("SELECT COUNT(*) as count FROM market_data_task_logs")
            total = total_row['count'] if total_row else 0

        return jsonify({
            'logs': logs,
            'total': total,
            'limit': limit,
            'offset': offset
        }), 200

    except Exception as exc:
        return _fail_500(exc, '查询日志失败')


@bp_market_data.route('/cron/logs', methods=['GET'])
@auth_required
def get_cron_logs():
    """Get cron logs."""
    limit = request.args.get('limit', 50, type=int)
    offset = request.args.get('offset', 0, type=int)

    try:
        with get_db_connection('market_data') as db:
            logs = db.fetchall("""
                SELECT * FROM market_data_cron_logs
                ORDER BY trigger_time DESC
                LIMIT ? OFFSET ?
            """, (limit, offset))
            total_row = db.fetchone("SELECT COUNT(*) as count FROM market_data_cron_logs")
            total = total_row['count'] if total_row else 0

        return jsonify({
            'logs': logs,
            'total': total,
            'limit': limit,
            'offset': offset
        }), 200

    except Exception as exc:
        return _fail_500(exc, '查询 cron 日志失败')


@bp_market_data.route('/cron/logs/<int:log_id>', methods=['GET'])
@auth_required
def get_cron_log_detail(log_id: int):
    """Get cron log detail."""
    try:
        with get_db_connection('market_data') as db:
            row = db.fetchone(
                "SELECT * FROM market_data_cron_logs WHERE log_id = ?",
                (log_id,)
            )
            if not row:
                return jsonify({'error': '日志不存在'}), 404

            if row.get('task_id'):
                task_row = db.fetchone(
                    "SELECT * FROM market_data_tasks WHERE task_id = ?",
                    (row['task_id'],)
                )
                if task_row:
                    row['task'] = task_row

        return jsonify(row), 200

    except Exception as exc:
        return _fail_500(exc, '查询 cron 日志详情失败', log_id=log_id)


# ============================================================================
# VNPY Futures Data Management
# ============================================================================

def _refresh_vnpy_stats_to_db(config_dict=None):
    """Query dbbardata live stats and save to vnpy_stats cache table."""
    import json

    table = _get_vnpy_table_name()

    if config_dict is None:
        # 后台任务会带自己的 config；API 直接调用时取 market_data 库
        # （'default' 在 SQLite 模式下不是合法库名）
        from app.database import DatabaseConfig
        config_dict = DatabaseConfig.from_flask_config('market_data').to_dict()

    with get_db_connection(config_dict=config_dict) as db:
        _ensure_schema_for(db)
        lock_acquired = False
        try:
            if db.config.db_type == 'mariadb':
                row = db.fetchone("SELECT GET_LOCK(?, ?) AS got", ("vnpy_stats_refresh", 10))
                lock_acquired = bool(row and row.get("got") == 1)
                if not lock_acquired:
                    raise RuntimeError("刷新统计正在进行中，请稍后重试")

            # Single scan: get all stats + per-exchange breakdown in one query
            by_exchange = db.fetchall(
                f"SELECT exchange, COUNT(DISTINCT symbol) AS contracts, COUNT(*) AS `rows`, "
                f"MIN(datetime) AS min_dt, MAX(datetime) AS max_dt "
                f"FROM {table} GROUP BY exchange ORDER BY `rows` DESC"
            )

            total_rows = sum(r['rows'] for r in by_exchange)
            contract_count = sum(r['contracts'] for r in by_exchange)
            exchange_count = len(by_exchange)
            min_date = min((str(r['min_dt']) for r in by_exchange if r['min_dt']), default=None)
            max_date = max((str(r['max_dt']) for r in by_exchange if r['max_dt']), default=None)

            # Strip min_dt/max_dt from per-exchange results before caching
            by_exchange_out = [
                {'exchange': r['exchange'], 'contracts': r['contracts'], 'rows': r['rows']}
                for r in by_exchange
            ]

            # Write to vnpy_stats cache (id=1), safe for concurrent refreshes
            db.upsert(
                "vnpy_stats",
                ["id", "total_rows", "contract_count", "exchange_count", "min_date", "max_date", "by_exchange"],
                (1, total_rows, contract_count, exchange_count, min_date, max_date, json.dumps(by_exchange_out)),
                "id",
                ["total_rows", "contract_count", "exchange_count", "min_date", "max_date", "by_exchange"],
            )
        finally:
            if db.config.db_type == 'mariadb' and lock_acquired:
                db.execute("SELECT RELEASE_LOCK(?)", ("vnpy_stats_refresh",))

    return {
        'total_rows': total_rows,
        'contract_count': contract_count,
        'exchange_count': exchange_count,
        'min_date': min_date,
        'max_date': max_date,
        'by_exchange': by_exchange_out,
    }


@bp_market_data.route('/vnpy/stats', methods=['GET'])
@auth_required
def get_vnpy_stats():
    """Get dbbardata table statistics from cache."""
    import json
    try:
        _ensure_market_data_schema()
        with get_db_connection('market_data') as db:
            row = db.fetchone("SELECT * FROM vnpy_stats WHERE id = 1")

        if not row:
            return jsonify({
                'total_rows': 0,
                'contract_count': 0,
                'exchange_count': 0,
                'min_date': None,
                'max_date': None,
                'by_exchange': [],
                'updated_at': None,
            }), 200

        by_exchange = row.get('by_exchange')
        if isinstance(by_exchange, str):
            by_exchange = json.loads(by_exchange)

        return jsonify({
            'total_rows': row['total_rows'],
            'contract_count': row['contract_count'],
            'exchange_count': row['exchange_count'],
            'min_date': row['min_date'],
            'max_date': row['max_date'],
            'by_exchange': by_exchange or [],
            'updated_at': str(row['updated_at']) if row.get('updated_at') else None,
        }), 200

    except Exception as exc:
        return _fail_500(exc, '查询期货统计失败')


@bp_market_data.route('/vnpy/refresh-stats', methods=['POST'])
@auth_required
def refresh_vnpy_stats():
    """Manually refresh vnpy stats cache from live data."""
    try:
        result = _refresh_vnpy_stats_to_db()
        return jsonify(result), 200
    except RuntimeError as e:
        # 409 = 用户可操作冲突（GET_LOCK 互斥，如「刷新统计正在进行中，请稍后重试」），保留原文
        return jsonify({'error': str(e)}), 409
    except Exception as exc:
        return _fail_500(exc, '刷新统计失败')


@bp_market_data.route('/vnpy/running-task', methods=['GET'])
@auth_required
def get_vnpy_running_task():
    """Get currently running vnpy_import task, if any."""
    try:
        tm = get_task_manager()
        task = tm.get_running_task_by_type('vnpy_import')
        if task:
            return jsonify(task), 200
        return jsonify(None), 200
    except Exception as exc:
        return _fail_500(exc, '查询导入任务失败')


@bp_market_data.route('/vnpy/cancel/<task_id>', methods=['POST'])
@auth_required
def cancel_vnpy_task(task_id: str):
    """Cancel a running vnpy_import task."""
    try:
        tm = get_task_manager()
        ok = tm.cancel_task(task_id)
        if ok:
            return jsonify({'message': '任务已取消'}), 200
        return jsonify({'error': '无法取消该任务（可能已完成）'}), 400
    except Exception as exc:
        return _fail_500(exc, '取消任务失败', task_id=task_id)


@bp_market_data.route('/vnpy/import', methods=['POST'])
@auth_required
def trigger_vnpy_import():
    """Trigger futures data import from rqalpha bundle into MariaDB."""
    try:
        bundle_path = _get_bundle_path()
        h5_path = bundle_path / 'futures.h5'
        pk_path = bundle_path / 'instruments.pk'

        if not h5_path.exists():
            return jsonify({'error': f'futures.h5 不存在: {h5_path}'}), 400
        if not pk_path.exists():
            return jsonify({'error': f'instruments.pk 不存在: {pk_path}'}), 400

        tm = get_task_manager()
        task_id = tm.submit_task(
            'vnpy_import',
            _do_vnpy_import,
            (str(h5_path), str(pk_path)),
            source='manual',
        )
        return jsonify({'task_id': task_id}), 200

    except RuntimeError as e:
        # 409 = 用户可操作冲突（如「已有任务正在运行」），保留原文
        return jsonify({'error': str(e)}), 409
    except Exception as exc:
        return _fail_500(exc, '触发导入失败')


def _do_vnpy_import(task_id: str, h5_path: str, pk_path: str):
    """Run the import script as a subprocess, streaming logs to TaskManager."""
    import subprocess

    tm = get_task_manager()
    tm.update_progress(task_id, 0, '导入', '启动期货数据导入...')
    tm.log(task_id, 'INFO', f'h5={h5_path}, pk={pk_path}')

    script = str(Path(__file__).resolve().parent.parent.parent / 'scripts' / 'import_rqalpha_futures_to_mariadb.py')

    cmd = [
        sys.executable, script,
        '--h5', h5_path,
        '--pk', pk_path,
    ]

    # 9-step progress: Reading futures.h5 gets the largest share (15%→55%)
    step_progress = [
        ('Loading instruments.pk', 5),
        ('Loaded exchange map', 10),
        ('Reading futures.h5', 15),
        ('Parsed rows', 55),
        ('Truncating table', 65),
        ('Loading data into MariaDB', 75),
        ('Import finished', 85),
    ]

    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
    )

    current_pct = 0
    for line in proc.stdout:
        line = line.rstrip('\n')
        if not line:
            continue
        tm.log(task_id, 'INFO', line)

        for keyword, pct in step_progress:
            if keyword in line:
                current_pct = pct
                break

        tm.update_progress(task_id, current_pct, '导入', line)

    proc.wait()
    if proc.returncode != 0:
        raise RuntimeError(f'导入脚本退出码: {proc.returncode}')

    tm.update_progress(task_id, 90, '统计', '正在刷新统计数据...')
    tm.log(task_id, 'INFO', '导入完成，刷新统计缓存...')
    _refresh_vnpy_stats_to_db(config_dict=tm.db_config_dict)

    tm.update_progress(task_id, 100, '完成', '期货数据导入完成')


# =========================
# 分时（分钟级）K 线接口
# =========================
# 数据源为免费公开行情接口（新浪主源 + 东财备源），按需实时获取，
# 与 rqalpha bundle（月度日线快照）相互独立。仅覆盖 A 股股票/ETF/指数，
# 不支持期货（期货分钟数据需另接数据源）。

_MINUTE_SCALES = (1, 5, 15, 30, 60)
_MINUTE_CACHE_TTL_SECONDS = 60
_MINUTE_CACHE_MAX_BARS = 1023
#: LRU 容量上限：键为 (symbol, scale, limit) 组合，无上限时长驻 worker
#: 内存缓涨；超限逐出最久未用（TTL 语义不变，仍 60s）。
_MINUTE_CACHE_MAX_ENTRIES = 128
#: (sina_symbol, scale, limit) -> (ts, source, bars)；OrderedDict 尾部 = 最近使用。
#: get/move_to_end/popitem 是复合操作非原子，Flask 多线程下需加锁
#: （GIL 只保单个 dict 操作的原子性，挡不住「读-改-写」交错）。
_minute_kline_cache: "OrderedDict[tuple, tuple]" = OrderedDict()
_minute_cache_lock = threading.Lock()


def _minute_cache_get(key, now):
    """LRU 读：命中返回 (ts, source, bars) 并提升为最近使用；过期/缺失 → None。"""
    with _minute_cache_lock:
        entry = _minute_kline_cache.get(key)
        if entry is None:
            return None
        if now - entry[0] >= _MINUTE_CACHE_TTL_SECONDS:
            _minute_kline_cache.pop(key, None)  # 过期 → miss，顺带清掉
            return None
        _minute_kline_cache.move_to_end(key)
        return entry


def _minute_cache_put(key, ts, source, bars):
    """LRU 写：插入/覆盖并提升为最近使用；超容量逐出最旧；顺带清过期键。"""
    with _minute_cache_lock:
        _minute_kline_cache[key] = (ts, source, bars)
        _minute_kline_cache.move_to_end(key)
        while len(_minute_kline_cache) > _MINUTE_CACHE_MAX_ENTRIES:
            _minute_kline_cache.popitem(last=False)
        for stale in [k for k, (t, _s, _b) in _minute_kline_cache.items()
                      if ts - t >= _MINUTE_CACHE_TTL_SECONDS]:
            _minute_kline_cache.pop(stale, None)


def _to_sina_symbol(symbol: str) -> str:
    """Normalize a symbol to Sina style: sh600519 / sz000001 / sh000300.

    Accepts rqalpha order_book_id (600519.XSHG / 000001.XSHE / 000300.XSHG)
    or a bare 6-digit code (heuristic: 5/6/9 -> SH, 0/1/2/3 -> SZ).
    """
    s = symbol.strip().upper()
    if s.endswith('.XSHG'):
        code = s[:-5]
        if re.fullmatch(r'\d{6}', code):
            return 'sh' + code
    if s.endswith('.XSHE'):
        code = s[:-5]
        if re.fullmatch(r'\d{6}', code):
            return 'sz' + code
    if re.fullmatch(r'\d{6}', s):
        if s[0] in '569':
            return 'sh' + s
        if s[0] in '0123':
            return 'sz' + s
    raise ValueError(
        '不支持的代码格式：请使用 6 位代码（如 600519）或带交易所后缀的 '
        'rqalpha 代码（如 600519.XSHG / 000001.XSHE / 000300.XSHG）'
    )


def _http_get_json(url: str, timeout: float = 10.0):
    req = urllib.request.Request(url, headers={
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)',
        'Referer': 'https://finance.sina.com.cn',
    })
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode('utf-8'))


def _fetch_minute_kline_sina(sina_symbol: str, scale: int, limit: int) -> list:
    url = (
        'https://quotes.sina.cn/cn/api/json_v2.php/CN_MarketDataService.getKLineData'
        f'?symbol={sina_symbol}&scale={scale}&ma=no&datalen={limit}'
    )
    data = _http_get_json(url)
    if not isinstance(data, list):
        # 上游响应原文不进异常消息（会经 502 details 回显给客户端）
        raise ValueError('新浪返回数据格式异常（非列表）')
    bars = []
    for item in data:
        try:
            bars.append({
                'datetime': item.get('day'),
                'open': float(item.get('open') or 0),
                'high': float(item.get('high') or 0),
                'low': float(item.get('low') or 0),
                'close': float(item.get('close') or 0),
                'volume': float(item.get('volume') or 0),
                'amount': float(item.get('amount') or 0),
            })
        except (TypeError, ValueError):
            continue
    if not bars:
        raise ValueError('新浪未返回分钟数据')
    return bars


def _fetch_minute_kline_eastmoney(sina_symbol: str, scale: int, limit: int) -> list:
    market = '1' if sina_symbol.startswith('sh') else '0'
    code = sina_symbol[2:]
    url = (
        'https://push2his.eastmoney.com/api/qt/stock/kline/get'
        f'?secid={market}.{code}&klt={scale}&fqt=0&beg=0&end=20500101&lmt={limit}'
        '&fields1=f1,f2,f3,f4,f5,f6'
        '&fields2=f51,f52,f53,f54,f55,f56,f57'
    )
    payload = _http_get_json(url)
    data = (payload or {}).get('data') or {}
    klines = data.get('klines') or []
    bars = []
    for line in klines:
        # 格式: datetime,open,close,high,low,volume,amount
        parts = str(line).split(',')
        if len(parts) < 7:
            continue
        try:
            bars.append({
                'datetime': parts[0],
                'open': float(parts[1]),
                'close': float(parts[2]),
                'high': float(parts[3]),
                'low': float(parts[4]),
                'volume': float(parts[5]),
                'amount': float(parts[6]),
            })
        except (TypeError, ValueError):
            continue
    if not bars:
        raise ValueError('东财未返回分钟数据')
    return bars


@bp_market_data.route('/minute-kline', methods=['GET'])
@auth_required
def get_minute_kline():
    """分时（分钟级）K 线查询。

    GET /api/market-data/minute-kline?symbol=600519&scale=5&limit=500

    - symbol: 6 位代码或 rqalpha 代码（600519 / 600519.XSHG / 000001.XSHE / 000300.XSHG）
    - scale:  分钟周期，1/5/15/30/60（默认 5）
    - limit:  返回条数上限，1-1023（默认 500）
    """
    symbol = (request.args.get('symbol') or '').strip()
    if not symbol:
        return jsonify({'error': 'symbol 为必填参数'}), 400

    try:
        scale = int(request.args.get('scale', 5))
        limit = int(request.args.get('limit', 500))
    except ValueError:
        return jsonify({'error': 'scale/limit 必须为整数'}), 400

    if scale not in _MINUTE_SCALES:
        return jsonify({'error': f'scale 必须是 {list(_MINUTE_SCALES)} 之一'}), 400
    limit = max(1, min(limit, _MINUTE_CACHE_MAX_BARS))

    try:
        sina_symbol = _to_sina_symbol(symbol)
    except ValueError as exc:
        return jsonify({'error': str(exc)}), 400

    cache_key = (sina_symbol, scale, limit)
    now = time.time()
    cached = _minute_cache_get(cache_key, now)
    if cached:
        _, source, bars = cached
        return jsonify({
            'ok': True, 'symbol': symbol, 'sina_symbol': sina_symbol,
            'scale': scale, 'limit': limit, 'source': source,
            'cached': True, 'bars': bars,
        })

    errors = []
    for source_name, fetcher in (('sina', _fetch_minute_kline_sina),
                                 ('eastmoney', _fetch_minute_kline_eastmoney)):
        try:
            bars = fetcher(sina_symbol, scale, limit)
            _minute_cache_put(cache_key, now, source_name, bars)
            return jsonify({
                'ok': True, 'symbol': symbol, 'sina_symbol': sina_symbol,
                'scale': scale, 'limit': limit, 'source': source_name,
                'cached': False, 'bars': bars,
            })
        except ValueError as exc:
            # 数据级校验消息（fetcher 自产、无内部细节，如「东财未返回分钟数据」）→ 保留原文
            errors.append(f'{source_name}: {exc}')
        except Exception:
            # 收口：网络/解析/未知异常原文（URL、上游响应片段、路径）只进日志
            logger.exception('分钟数据源 %s 获取失败: symbol=%s scale=%s',
                             source_name, sina_symbol, scale)
            errors.append(f'{source_name}: 获取失败')

    return jsonify({'error': '分钟数据源均不可用', 'details': errors}), 502
# =========================
# ETF 净值数据集管理（ETF 折价轮动策略 etf_discount_rotation 的数据支撑）
# =========================
# controller 层：只做 HTTP 参数解析与响应；业务逻辑与数据访问在
# app.market_data.services.etf_nav_service.EtfNavService（service 层）。
# 策略侧不经过 HTTP，直接 import 该服务取数（见策略文件 docstring）。


@bp_market_data.route('/etf-nav/status', methods=['GET'])
@auth_required
def get_etf_nav_status():
    """ETF 净值 / 候选池数据集状态。"""
    from app.market_data.services.etf_nav_service import EtfNavService
    try:
        return jsonify({'ok': True, **EtfNavService.get_status()})
    except Exception as exc:
        return _fail_500(exc, '查询 ETF 净值状态失败')


@bp_market_data.route('/etf-nav/update', methods=['POST'])
@auth_required
def trigger_etf_nav_update():
    """触发 ETF 净值更新任务。

    body: {"full": false, "recent_days": 14}
      full=true  抓取 bundle 中全部 ETF（约 15-25 分钟）
      full=false 只抓未抓取过的 + 最近 recent_days 个日历日内仍是候选的基金
    """
    from app.market_data.services.etf_nav_service import EtfNavService
    data = request.get_json(silent=True) or {}
    full = bool(data.get('full', False))
    try:
        recent_days = int(data.get('recent_days', 14))
    except (TypeError, ValueError):
        return jsonify({'error': 'recent_days 必须为整数'}), 400
    recent_days = max(1, min(recent_days, 365))
    try:
        task_id = EtfNavService.start_update_nav(full=full, recent_days=recent_days)
        return jsonify({'task_id': task_id}), 202
    except RuntimeError as e:
        # 409 = 用户可操作冲突（如「已有任务正在运行」），保留原文
        return jsonify({'error': str(e)}), 409
    except Exception as exc:
        return _fail_500(exc, '触发净值更新失败')


@bp_market_data.route('/etf-candidates/rebuild', methods=['POST'])
@auth_required
def trigger_etf_candidates_rebuild():
    """触发候选池重建任务（扫描 bundle funds.h5 成交额过滤，全量替换）。

    body: {"min_money": 5000000, "max_money": 20000000}
    过滤区间必须与策略 etf_discount_rotation 的 MIN_MONEY/MAX_MONEY 一致。
    """
    from app.market_data.services.etf_nav_service import EtfNavService
    data = request.get_json(silent=True) or {}
    try:
        min_money = float(data.get('min_money', 5e6))
        max_money = float(data.get('max_money', 2e7))
    except (TypeError, ValueError):
        return jsonify({'error': 'min_money/max_money 必须为数字'}), 400
    if min_money <= 0 or max_money <= min_money:
        return jsonify({'error': '需满足 0 < min_money < max_money'}), 400
    try:
        task_id = EtfNavService.start_rebuild_candidates(min_money=min_money, max_money=max_money)
        return jsonify({'task_id': task_id}), 202
    except RuntimeError as e:
        # 409 = 用户可操作冲突（如「已有任务正在运行」），保留原文
        return jsonify({'error': str(e)}), 409
    except Exception as exc:
        return _fail_500(exc, '触发候选池重建失败')


@bp_market_data.route('/free-quote', methods=['GET'])
@auth_required
def free_quote_query():
    """免费行情日线查询（腾讯→新浪→东财 逐级回退）。

    定位：行情查询/核对——三方源复权/停牌/退市口径与官方 bundle 不一致，
    结果不得喂回测（见 free_quote.py 模块说明）。
    """
    symbol = request.args.get("symbol", "")
    start = request.args.get("start", "")
    end = request.args.get("end", "")
    adjust = request.args.get("adjust", "") or "qfq"
    try:
        result = free_quote.fetch_daily(symbol, start, end, adjust)
    except ValueError as exc:
        return jsonify({"ok": False, "error": {"code": "INVALID_ARGUMENT", "message": str(exc)}}), 400
    except free_quote.FreeQuoteError as exc:
        logger.warning("free quote sources unavailable: %s", exc)
        return jsonify({
            "ok": False,
            "error": {"code": "UPSTREAM_UNAVAILABLE", "message": "免费行情源全部不可用，请稍后重试或换代码/日期"},
        }), 502
    except Exception:
        logger.exception("free quote query failed")
        return jsonify({"ok": False, "error": {"code": "INTERNAL_ERROR", "message": "免费行情查询失败"}}), 500
    return jsonify({
        "ok": True,
        "source": result["source"],
        "symbol": symbol,
        "start": start,
        "end": end,
        "adjust": adjust,
        "rows": result["rows"],
    }), 200
