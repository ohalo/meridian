# -*- coding: utf-8 -*-
"""批量回测 REST API（controller 层）。

前缀 /api/batch，全部接口需要登录态（auth_required）。
业务逻辑在 app.batch.service / inventory / runner。
"""
from __future__ import annotations

import logging
import math
import re
from datetime import datetime

from flask import Blueprint, current_app, g, jsonify, request

from app.api.path_guard import OUTSIDE_ROOT_MESSAGE, resolve_within_allowed_roots
from app.auth import auth_required
from app.batch.service import (BatchService, BatchServiceError,
                               StrategyNotFoundError)

logger = logging.getLogger(__name__)

bp_batch = Blueprint("bp_batch", __name__, url_prefix="/api/batch")

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _parse_date_param(raw, field: str):
    """解析日期参数：空值（None/空串）→ None（沿用 BATCH_* 配置默认）；
    非空 → YYYY-MM-DD 严格校验（正则 + 日历合法性）。

    返回 (value, error_message)；error_message 非 None 时 API 层直接 400
    （不触达 service）。生效区间倒置（start>end）不在本层判断——其依赖
    配置默认回落，由 service 层对生效值同步校验（BatchServiceError→409）。
    """
    if raw is None:
        return None, None
    if not isinstance(raw, str):
        return None, f"{field} 必须是 YYYY-MM-DD 格式日期字符串"
    value = raw.strip()
    if not value:
        return None, None
    if not _DATE_RE.match(value):
        return None, f"{field} 必须是 YYYY-MM-DD 格式日期"
    try:
        datetime.strptime(value, "%Y-%m-%d")
    except ValueError:
        return None, f"{field} 不是合法日历日期: {value}"
    return value, None


def _parse_cash_param(raw):
    """解析资金参数：空值（None/空串）→ None（沿用 BATCH_CASH 配置默认）；
    非空 → 数值且 > 0（bool 不视为数值，拒绝）。

    返回 (value, error_message)；error_message 非 None 时 API 层直接 400。
    """
    if raw is None:
        return None, None
    if isinstance(raw, bool):
        return None, "cash 必须为正数"
    if isinstance(raw, (int, float)):
        value = float(raw)
    elif isinstance(raw, str):
        text = raw.strip()
        if not text:
            return None, None
        try:
            value = float(text)
        except ValueError:
            return None, "cash 必须为正数"
    else:
        return None, "cash 必须为正数"
    if not math.isfinite(value) or value <= 0:
        return None, "cash 必须为正数"
    return value, None


def _service() -> BatchService:
    return BatchService()


def _error(status: int, message: str, **extra):
    payload = {"ok": False, "error": message}
    payload.update(extra)
    return jsonify(payload), status


def _fail_500(exc, action: str, **log_kv):
    """统一 500 收口（与 market_data_api._fail_500 同款形状——本文件独立
    持有，api 模块不互相 import）：异常细节（栈/路径/SQL）只进日志，响应
    仅回通用文案。action 同时作日志主文案与响应 error 文案（消两侧漂移）；
    log_kv（run_id/strategy_id 等）仅附加进日志、绝不进响应。
    """
    if log_kv:
        logger.exception("%s: %s", action, log_kv, exc_info=exc)
    else:
        logger.exception("%s", action, exc_info=exc)
    return _error(500, action)


# ---------------------------------------------------------------------------
# 清单（语料库扫描/分类）
# ---------------------------------------------------------------------------

@bp_batch.route('/scan', methods=['POST'])
@auth_required
def api_scan_corpus():
    # 语料扫描做文件系统遍历 + 登记写入（force 覆盖分类）——与
    # run/start/stop 同门槛（对齐 T2 口径：仅 admin）
    if not bool(getattr(g, "is_admin", False)):
        return _error(403, "admin role required")
    data = request.get_json(silent=True) or {}
    source_dir_input = str(data.get('source_dir') or '').strip()
    if source_dir_input:
        # 路径收敛（与 strategies_api 同一校验，app/api/path_guard）：
        # 显式输入必须落在允许根（项目根 + BATCH_SOURCE_DIR）子树内；
        # 越界 400 通用消息，不回显解析路径
        resolved = resolve_within_allowed_roots(source_dir_input)
        if resolved is None:
            return _error(400, OUTSIDE_ROOT_MESSAGE)
        source_dir = resolved
    else:
        # 未显式输入 → 服务端配置回落（可信来源，不做 containment）
        source_dir = str(current_app.config.get('BATCH_SOURCE_DIR') or '')
    force = bool(data.get('force', False))
    try:
        stats = _service().scan(source_dir, force=force)
        # 响应契约不变：有输入回显原始输入，无输入回显生效的配置目录
        return jsonify({'ok': True,
                        'source_dir': source_dir_input or source_dir,
                        'stats': stats})
    except FileNotFoundError as exc:
        return _error(400, str(exc))
    except BatchServiceError as exc:
        return _error(400, str(exc))
    except Exception as exc:  # noqa: BLE001
        return _fail_500(exc, "扫描失败")


@bp_batch.route('/strategies', methods=['GET'])
@auth_required
def api_list_strategies():
    limit = request.args.get('limit', 100, type=int)
    offset = request.args.get('offset', 0, type=int)
    classification = request.args.get('classification') or None
    folder = request.args.get('folder') or None
    q = request.args.get('q') or None
    try:
        rows, total = _service().list_strategies(
            classification=classification, folder=folder, q=q,
            limit=limit, offset=offset)
        folders = _service().folders()
        return jsonify({'ok': True, 'strategies': rows, 'total': total,
                        'folders': folders})
    except Exception as exc:  # noqa: BLE001
        return _fail_500(exc, "清单查询失败")


@bp_batch.route('/runs/<run_id>/report', methods=['GET'])
@auth_required
def api_run_report(run_id: str):
    """批量运行回测报告（dashboard 数据）：指标行 + extracted.json
    （净值/基准净值/成交明细/summary）。"""
    import json as _json
    from pathlib import Path
    try:
        run = _service().get_run(run_id)
        if not run:
            return _error(404, f"记录不存在: {run_id}")
        summary: dict = {}
        equity = {"dates": [], "nav": [], "benchmark_nav": []}
        trades: list = []
        trade_columns: list = []
        run_dir = run.get("run_dir") or ""
        if run_dir:
            p = Path(run_dir) / "extracted.json"
            if p.exists():
                data = _json.loads(p.read_text(encoding="utf-8"))
                summary = data.get("summary") or {}
                eq = data.get("equity") or {}
                equity = {
                    "dates": eq.get("dates") or [],
                    "nav": eq.get("nav") or [],
                    "benchmark_nav": eq.get("benchmark_nav") or [],
                }
                trades = data.get("trades") or []
                trade_columns = data.get("trade_columns") or []
        return jsonify({"ok": True, "run": run, "summary": summary,
                        "equity": equity, "trades": trades,
                        "trade_columns": trade_columns})
    except Exception as exc:  # noqa: BLE001
        return _fail_500(exc, "报告查询失败", run_id=run_id)


@bp_batch.route('/runs/<run_id>/log', methods=['GET'])
@auth_required
def api_run_log(run_id: str):
    """运行日志（run.log 尾部；执行中可重复调用看实时输出）。"""
    max_bytes = request.args.get('max_bytes', 512 * 1024, type=int)
    max_bytes = max(4096, min(int(max_bytes or 512 * 1024), 5 * 1024 * 1024))
    try:
        log = _service().get_run_log(run_id, max_bytes=max_bytes)
    except Exception as exc:  # noqa: BLE001
        return _fail_500(exc, "日志读取失败", run_id=run_id)
    if not log:
        return _error(404, f"记录不存在: {run_id}")
    return jsonify({'ok': True, **log})


@bp_batch.route('/strategies/<strategy_id>', methods=['GET'])
@auth_required
def api_get_strategy(strategy_id: str):
    strategy = _service().get_strategy(strategy_id)
    if not strategy:
        return _error(404, f"策略不存在: {strategy_id}")
    return jsonify({'ok': True, 'strategy': strategy})


@bp_batch.route('/strategies/<strategy_id>/source', methods=['GET'])
@auth_required
def api_get_strategy_source(strategy_id: str):
    try:
        source = _service().get_strategy_source(strategy_id)
    except BatchServiceError as exc:
        return _error(400, str(exc))
    except Exception as exc:  # noqa: BLE001
        return _fail_500(exc, "源码读取失败", strategy_id=strategy_id)
    if not source:
        return _error(404, f"策略不存在: {strategy_id}")
    return jsonify({'ok': True, **source})


@bp_batch.route('/strategies/<strategy_id>/runs', methods=['GET'])
@auth_required
def api_get_strategy_runs(strategy_id: str):
    limit = request.args.get('limit', 20, type=int)
    try:
        runs = _service().get_strategy_runs(strategy_id, limit=limit)
        return jsonify({'ok': True, 'runs': runs})
    except Exception as exc:  # noqa: BLE001
        return _fail_500(exc, "运行历史查询失败", strategy_id=strategy_id)


@bp_batch.route('/summary', methods=['GET'])
@auth_required
def api_summary():
    try:
        return jsonify({'ok': True, **_service().summary()})
    except Exception as exc:  # noqa: BLE001
        return _fail_500(exc, "汇总查询失败")


# ---------------------------------------------------------------------------
# 执行结果列表（回测收益率等）
# ---------------------------------------------------------------------------

@bp_batch.route('/runs', methods=['GET'])
@auth_required
def api_list_runs():
    limit = request.args.get('limit', 50, type=int)
    offset = request.args.get('offset', 0, type=int)
    status = request.args.get('status') or None
    folder = request.args.get('folder') or None
    q = request.args.get('q') or None
    try:
        rows, total = _service().list_runs(status=status, q=q, folder=folder,
                                           limit=limit, offset=offset)
        return jsonify({'ok': True, 'runs': rows, 'total': total,
                        'limit': limit, 'offset': offset})
    except Exception as exc:  # noqa: BLE001
        return _fail_500(exc, "回测结果查询失败")


@bp_batch.route('/runs/<run_id>', methods=['GET'])
@auth_required
def api_get_run(run_id: str):
    row = _service().get_run(run_id)
    if not row:
        return _error(404, f"记录不存在: {run_id}")
    return jsonify({'ok': True, 'run': row})


@bp_batch.route('/strategies/<strategy_id>/run', methods=['POST'])
@auth_required
def api_run_strategy(strategy_id: str):
    """单个策略立即回测（后台执行）。"""
    # 执行已登记策略代码（后台子进程）——与 runs_api/strategy_files_api 写端点同门槛
    if not bool(getattr(g, "is_admin", False)):
        return _error(403, "admin role required")
    try:
        result = _service().rerun_strategy(strategy_id)
        return jsonify({'ok': True, **result})
    except StrategyNotFoundError as exc:
        return _error(404, str(exc))
    except BatchServiceError as exc:
        return _error(409, str(exc))
    except Exception as exc:  # noqa: BLE001
        return _fail_500(exc, "触发回测失败", strategy_id=strategy_id)


@bp_batch.route('/runs/<run_id>/rerun', methods=['POST'])
@auth_required
def api_rerun(run_id: str):
    # 重跑即再次执行策略代码——同门槛，且先于 get_run 查库（零副作用）
    if not bool(getattr(g, "is_admin", False)):
        return _error(403, "admin role required")
    row = _service().get_run(run_id)
    if not row:
        return _error(404, f"记录不存在: {run_id}")
    try:
        result = _service().rerun_strategy(row['strategy_id'])
        return jsonify({'ok': True, **result})
    except StrategyNotFoundError as exc:
        return _error(404, str(exc))
    except BatchServiceError as exc:
        return _error(409, str(exc))
    except Exception as exc:  # noqa: BLE001
        return _fail_500(exc, "触发重跑失败", run_id=run_id)


# ---------------------------------------------------------------------------
# 批量执行控制
# ---------------------------------------------------------------------------

@bp_batch.route('/start', methods=['POST'])
@auth_required
def api_start_batch():
    # 批量执行策略代码——与 save/run 同门槛（先于参数校验）
    if not bool(getattr(g, "is_admin", False)):
        return _error(403, "admin role required")
    data = request.get_json(silent=True) or {}
    only_failed = bool(data.get('only_failed', False))
    limit = data.get('limit')
    limit = int(limit) if limit not in (None, '', 0) else None
    # 路径收敛（与 scan/strategies_api 同一校验）：显式输入必须落在允许根
    # 子树内；空值 = 未传（None，service 端沿用 BATCH_SOURCE_DIR 配置回落）
    source_dir_input = str(data.get('source_dir') or '').strip()
    source_dir = None
    if source_dir_input:
        resolved = resolve_within_allowed_roots(source_dir_input)
        if resolved is None:
            return _error(400, OUTSIDE_ROOT_MESSAGE)
        source_dir = resolved
    max_workers = int(data.get('max_workers', 1))
    max_workers = max(1, min(max_workers, 8))  # 限制 1-8 并发
    # strategy_ids（统一策略登记表 uuid 子集）：与 only_failed 二选一；
    # 必须是非空字符串数组（空数组也拒绝——防止误触全量批量）
    strategy_ids = data.get('strategy_ids')
    if strategy_ids is not None:
        if only_failed:
            return _error(400, "strategy_ids 与 only_failed 二选一")
        if (not isinstance(strategy_ids, list) or not strategy_ids
                or any(not isinstance(x, str) or not x.strip()
                       for x in strategy_ids)):
            return _error(400, "strategy_ids 必须是非空字符串数组")
        # 保序去重（dict.fromkeys 保留首现顺序）：重复勾选只执行一次
        strategy_ids = list(dict.fromkeys(x.strip() for x in strategy_ids))
    # start_date/end_date/cash 显式覆盖（前端批量回测弹窗）：非空时优先于
    # BATCH_START_DATE/BATCH_END_DATE/BATCH_CASH 配置默认，空值 = None =
    # 沿用配置。格式/范围在本层拦截（400）；生效区间倒置（start>end，含与
    # 配置默认混合）由 service 层同步拒绝（BatchServiceError → 409）。
    start_date, date_err = _parse_date_param(data.get('start_date'),
                                             'start_date')
    if date_err:
        return _error(400, date_err)
    end_date, date_err = _parse_date_param(data.get('end_date'), 'end_date')
    if date_err:
        return _error(400, date_err)
    cash, cash_err = _parse_cash_param(data.get('cash'))
    if cash_err:
        return _error(400, cash_err)
    try:
        result = _service().start_batch(only_failed=only_failed, limit=limit,
                                        source_dir=source_dir,
                                        max_workers=max_workers,
                                        strategy_ids=strategy_ids,
                                        start_date=start_date,
                                        end_date=end_date,
                                        cash=cash)
        return jsonify({'ok': True, **result})
    except BatchServiceError as exc:
        return _error(409, str(exc))
    except Exception as exc:  # noqa: BLE001
        return _fail_500(exc, "启动批量回测失败")


@bp_batch.route('/stop', methods=['POST'])
@auth_required
def api_stop_batch():
    # 停止执行中的批量——与执行类端点同信任级
    if not bool(getattr(g, "is_admin", False)):
        return _error(403, "admin role required")
    try:
        return jsonify({'ok': True, **_service().stop_batch()})
    except BatchServiceError as exc:
        return _error(409, str(exc))
    except Exception as exc:  # noqa: BLE001
        # 补口：stop 原无通用 500 路——未预期异常会穿透为 Flask 默认
        # HTML 500（无 JSON 契约、错误页可能带环境细节），同款收编
        return _fail_500(exc, "批量停止失败")


@bp_batch.route('/progress', methods=['GET'])
@auth_required
def api_progress():
    try:
        return jsonify({'ok': True, 'progress': _service().progress()})
    except Exception as exc:  # noqa: BLE001
        return _fail_500(exc, "进度查询失败")
