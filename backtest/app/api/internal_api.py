# -*- coding: utf-8 -*-
"""meridian 内部服务 API（vibe agent → meridian 写路径，C1 通道）。

供 meridian-mcp server（vibe agent 工具调用）与本地脚本使用；不对前端
暴露。鉴权：`X-Meridian-Service-Token` 头 == `.local_storage/
vibe_service_token`（首次调用自动生成，0600；config VIBE_SERVICE_TOKEN
优先）。写操作走 BatchService（Flask 侧编排，批次锁/状态机受保护）。
"""
from __future__ import annotations

import logging
import os
import secrets
from pathlib import Path

from flask import Blueprint, current_app, jsonify, request

from app.batch.service import BatchService, BatchServiceError

bp_internal = Blueprint("bp_internal", __name__, url_prefix="/api/internal")

logger = logging.getLogger(__name__)


def _base_dir() -> Path:
    return Path(current_app.config.get("BACKTEST_BASE_DIR")
                or os.environ.get("BACKTEST_BASE_DIR") or "")


def _token_path() -> Path:
    return _base_dir() / "vibe_service_token"


def _service_token() -> str:
    """config 优先；否则 token 文件（首次访问自动生成，0600）。"""
    cfg = str(current_app.config.get("VIBE_SERVICE_TOKEN") or "").strip()
    if cfg:
        return cfg
    p = _token_path()
    if p.exists():
        return p.read_text().strip()
    token = secrets.token_hex(16)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(token)
    try:
        os.chmod(p, 0o600)
    except OSError:
        pass
    return token


def _authorized() -> bool:
    sent = request.headers.get("X-Meridian-Service-Token", "")
    return bool(sent) and secrets.compare_digest(sent, _service_token())


def _error(status: int, message: str):
    return jsonify({"ok": False, "error": message}), status


def _guard():
    if not _authorized():
        return _error(401, "无效的内部服务 token（X-Meridian-Service-Token）")
    return None


@bp_internal.route("/batch/status", methods=["GET"])
def internal_batch_status():
    denied = _guard()
    if denied:
        return denied
    return jsonify({"ok": True, "summary": BatchService().summary()})


@bp_internal.route("/batch/start", methods=["POST"])
def internal_batch_start():
    denied = _guard()
    if denied:
        return denied
    data = request.get_json(silent=True) or {}
    only_failed = bool(data.get("only_failed", False))
    limit = data.get("limit")
    limit = int(limit) if limit not in (None, "", 0) else None
    max_workers = int(data.get("max_workers", 1))
    max_workers = max(1, min(max_workers, 8))
    try:
        result = BatchService().start_batch(only_failed=only_failed,
                                            limit=limit,
                                            max_workers=max_workers)
        return jsonify({"ok": True, **result})
    except BatchServiceError as exc:
        # 已知冲突/校验消息（用户可操作，如「已有批量回测在执行中」）→ 保留原文
        return _error(409, str(exc))
    except Exception:  # noqa: BLE001
        # 收口：未知异常细节（DB/路径/驱动）只进日志，不回响应
        logger.exception("启动批量回测失败")
        return _error(409, "启动批量回测失败")


@bp_internal.route("/batch/stop", methods=["POST"])
def internal_batch_stop():
    denied = _guard()
    if denied:
        return denied
    try:
        return jsonify({"ok": True, **BatchService().stop_batch()})
    except BatchServiceError as exc:
        # 已知冲突消息（用户可操作，如「当前没有执行中的批量回测」）→ 保留原文
        return _error(409, str(exc))
    except Exception:  # noqa: BLE001
        # 收口：未知异常细节（DB/路径/驱动）只进日志，不回响应
        logger.exception("停止批量回测失败")
        return _error(409, "停止批量回测失败")


@bp_internal.route("/strategies/<strategy_id>/run", methods=["POST"])
def internal_strategy_run(strategy_id: str):
    denied = _guard()
    if denied:
        return denied
    try:
        return jsonify({"ok": True,
                        **BatchService().rerun_strategy(strategy_id)})
    except BatchServiceError as exc:
        # 已知冲突/未找到消息（用户可操作）→ 保留原文
        return _error(409, str(exc))
    except Exception:  # noqa: BLE001
        logger.exception("重跑策略失败: %s", strategy_id)
        return _error(409, "重跑策略失败")


@bp_internal.route("/strategies/<strategy_id>/fix", methods=["POST"])
def internal_strategy_fix(strategy_id: str):
    """应用策略修复（AI 自修复闭环）：代码入版本库并激活 + 重扫特征。"""
    denied = _guard()
    if denied:
        return denied
    data = request.get_json(silent=True) or {}
    new_source = str(data.get("new_source") or "")
    if not new_source.strip():
        return _error(400, "new_source 必填")
    change_note = str(data.get("change_note") or "")
    author = str(data.get("author") or "agent")
    try:
        from app.batch.versions import apply_strategy_fix
        info = apply_strategy_fix(strategy_id, new_source, change_note,
                                  author)
        return jsonify({"ok": True, **info})
    except KeyError:
        return _error(404, f"策略不存在: {strategy_id}")
    except ValueError as exc:
        # 400 = 校验提示（用户可操作）→ 保留原文
        return _error(400, str(exc))
    except Exception:  # noqa: BLE001
        logger.exception("应用策略修复失败: %s", strategy_id)
        return _error(500, "应用修复失败")
