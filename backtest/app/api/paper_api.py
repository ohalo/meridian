# -*- coding: utf-8 -*-
"""模拟实盘 REST API（controller 层）。

前缀 /api/paper，全部接口需要登录态（auth_required）。
业务逻辑在 app.paper.service（service 层）与 app.paper.engine（引擎）。
"""
from __future__ import annotations

import logging

from flask import Blueprint, jsonify, request

from app.auth import auth_required
from app.paper.engine import PaperAccountBusy, PaperAccountNotFound, is_account_busy
from app.paper.service import PaperService, PaperServiceError

bp_paper = Blueprint("bp_paper", __name__, url_prefix="/api/paper")

logger = logging.getLogger(__name__)


def _service() -> PaperService:
    return PaperService()


def _error(status: int, message: str, **extra):
    payload = {"ok": False, "error": message}
    payload.update(extra)
    return jsonify(payload), status


# ---------------------------------------------------------------------------
# 账户
# ---------------------------------------------------------------------------

@bp_paper.route('/accounts', methods=['GET'])
@auth_required
def api_list_accounts():
    try:
        accounts = _service().list_accounts()
        return jsonify({'ok': True, 'accounts': accounts})
    except Exception:  # noqa: BLE001
        # 收口：异常细节（DB/路径/驱动）只进日志，不回响应
        logger.exception("账户列表查询失败")
        return _error(500, "账户列表查询失败")


@bp_paper.route('/accounts', methods=['POST'])
@auth_required
def api_create_account():
    data = request.get_json(silent=True) or {}
    try:
        account = _service().create_account(data)
    except PaperServiceError as exc:
        return _error(400, str(exc))
    except Exception:  # noqa: BLE001
        logger.exception("账户创建失败")
        return _error(500, "账户创建失败")

    # 默认创建后立即后台补跑（start_date → 最新交易日）
    auto_run = data.get('auto_run', True)
    if auto_run and account.get('status') == 'running':
        _service().start_background_run(account['id'], mode='manual')
        account['summary'] = {**(account.get('summary') or {}), 'running': True}
    return jsonify({'ok': True, 'account': account}), 201


@bp_paper.route('/accounts/<account_id>', methods=['GET'])
@auth_required
def api_get_account(account_id: str):
    account = _service().get_account(account_id)
    if not account:
        return _error(404, f"账户不存在: {account_id}")
    return jsonify({'ok': True, 'account': account})


@bp_paper.route('/accounts/<account_id>', methods=['DELETE'])
@auth_required
def api_delete_account(account_id: str):
    if is_account_busy(account_id):
        return _error(409, "账户正在模拟运行中，请先等待完成")
    try:
        deleted = _service().delete_account(account_id)
    except Exception:  # noqa: BLE001
        logger.exception("账户删除失败: %s", account_id)
        return _error(500, "账户删除失败")
    if not deleted:
        return _error(404, f"账户不存在: {account_id}")
    return jsonify({'ok': True, 'deleted': account_id})


@bp_paper.route('/accounts/<account_id>/pause', methods=['POST'])
@auth_required
def api_pause_account(account_id: str):
    try:
        account = _service().set_status(account_id, 'paused')
    except PaperServiceError as exc:
        return _error(400, str(exc))
    except PaperAccountNotFound:
        return _error(404, f"账户不存在: {account_id}")
    if not account:
        return _error(404, f"账户不存在: {account_id}")
    return jsonify({'ok': True, 'account': account})


@bp_paper.route('/accounts/<account_id>/resume', methods=['POST'])
@auth_required
def api_resume_account(account_id: str):
    try:
        account = _service().set_status(account_id, 'running')
    except PaperServiceError as exc:
        return _error(400, str(exc))
    except PaperAccountNotFound:
        return _error(404, f"账户不存在: {account_id}")
    if not account:
        return _error(404, f"账户不存在: {account_id}")
    return jsonify({'ok': True, 'account': account})


@bp_paper.route('/accounts/<account_id>/run', methods=['POST'])
@auth_required
def api_run_account(account_id: str):
    """手动触发模拟（后台线程执行，立即返回；进度轮询 /runs 或账户详情）。"""
    data = request.get_json(silent=True) or {}
    target_date = (data.get('date') or '').strip() or None
    mode = (data.get('mode') or 'manual').strip()

    service = _service()
    account = service.get_account(account_id)
    if not account:
        return _error(404, f"账户不存在: {account_id}")
    if is_account_busy(account_id):
        return _error(409, "账户已有模拟任务在运行，请稍后再试")
    try:
        service.start_background_run(account_id, target_date=target_date, mode=mode)
    except Exception:  # noqa: BLE001
        # 收口：异常细节（DB/路径/驱动）只进日志，不回响应
        logger.exception("触发模拟运行失败: %s", account_id)
        return _error(500, "触发运行失败")
    return jsonify({'ok': True, 'account_id': account_id,
                    'message': '模拟任务已在后台启动'})


# ---------------------------------------------------------------------------
# 账户数据查询
# ---------------------------------------------------------------------------

@bp_paper.route('/accounts/<account_id>/positions', methods=['GET'])
@auth_required
def api_account_positions(account_id: str):
    enrich = (request.args.get('enrich', '1') or '1').strip().lower() not in ('0', 'false', 'no')
    try:
        positions = _service().get_positions(account_id, enrich=enrich)
        return jsonify({'ok': True, 'positions': positions})
    except Exception:  # noqa: BLE001
        logger.exception("持仓查询失败: %s", account_id)
        return _error(500, "持仓查询失败")


@bp_paper.route('/accounts/<account_id>/trades', methods=['GET'])
@auth_required
def api_account_trades(account_id: str):
    limit = request.args.get('limit', 100, type=int)
    offset = request.args.get('offset', 0, type=int)
    start_date = request.args.get('start') or None
    end_date = request.args.get('end') or None
    try:
        service = _service()
        trades = service.get_trades(account_id, limit=limit, offset=offset,
                                    start_date=start_date, end_date=end_date)
        total = service.count_trades(account_id)
        return jsonify({'ok': True, 'trades': trades, 'total': total,
                        'limit': limit, 'offset': offset})
    except Exception:  # noqa: BLE001
        logger.exception("成交查询失败: %s", account_id)
        return _error(500, "成交查询失败")


@bp_paper.route('/accounts/<account_id>/equity', methods=['GET'])
@auth_required
def api_account_equity(account_id: str):
    start_date = request.args.get('start') or None
    end_date = request.args.get('end') or None
    try:
        rows = _service().get_equity(account_id, start_date=start_date,
                                     end_date=end_date)
        return jsonify({'ok': True, 'equity': rows})
    except Exception:  # noqa: BLE001
        logger.exception("净值查询失败: %s", account_id)
        return _error(500, "净值查询失败")


@bp_paper.route('/accounts/<account_id>/runs', methods=['GET'])
@auth_required
def api_account_runs(account_id: str):
    limit = request.args.get('limit', 20, type=int)
    try:
        runs = _service().get_runs(account_id, limit=limit)
        return jsonify({'ok': True, 'runs': runs})
    except Exception:  # noqa: BLE001
        logger.exception("运行记录查询失败: %s", account_id)
        return _error(500, "运行记录查询失败")


@bp_paper.route('/accounts/<account_id>/intraday', methods=['GET'])
@auth_required
def api_account_intraday(account_id: str):
    limit = request.args.get('limit', 320, type=int)
    try:
        intraday = _service().get_intraday(account_id, limit=limit)
    except Exception:  # noqa: BLE001
        logger.exception("盘中数据查询失败: %s", account_id)
        return _error(500, "盘中数据查询失败")
    if intraday is None:
        return _error(404, f"账户不存在: {account_id}")
    return jsonify({'ok': True, 'intraday': intraday})


@bp_paper.route('/accounts/<account_id>/runner/stop', methods=['POST'])
@auth_required
def api_stop_runner(account_id: str):
    try:
        result = _service().stop_runner(account_id)
    except PaperServiceError as exc:
        # 404 = 用户可操作（账户不存在）→ 保留原文
        return _error(404, str(exc))
    except Exception:  # noqa: BLE001
        logger.exception("停止请求失败: %s", account_id)
        return _error(500, "停止请求失败")
    return jsonify({'ok': True, **result})
