# -*- coding: utf-8 -*-
"""嵌入式 Claude Code agent API（/api/agent/*）。

任务式接口：POST 提交 prompt → 后台 claude -p 执行（stream-json 事件落盘）
→ GET 轮询事件/状态 → 可取消。全部 @auth_required（用户 JWT）。
"""
from __future__ import annotations

import logging

from flask import Blueprint, g, jsonify, request

from app.agent import runner
from app.auth import auth_required

bp_agent = Blueprint("bp_agent", __name__, url_prefix="/api/agent")

logger = logging.getLogger(__name__)

# bypass（--dangerously-skip-permissions）仅限 admin；非 admin 的空/bypass
# 请求一律降级 acceptEdits（runner 的次一级：文件编辑免审批，命令执行等
# 仍走权限校验——headless 下未获审批的工具默认拒绝，无提权路径）。
_DOWNGRADE_MODE = "acceptEdits"

# cwd 越界统一消息（提交/续跑共用）：不回显 resolve 后的路径，防路径侦察
_CWD_DENIED_MSG = ("cwd 越界：仅允许项目目录"
                   "（或 AGENT_CWD_ALLOWED_ROOTS 配置的附加根）")


def _error(status: int, message: str):
    return jsonify({"ok": False, "error": message}), status


def _is_admin() -> bool:
    """admin 判定（auth_required 解 JWT 后写 g.is_admin）。"""
    return bool(getattr(g, "is_admin", False))


def _effective_permission_mode(requested: object) -> str:
    """提交/续跑的最终 permission_mode：非 admin 的 bypass 被强制降级。"""
    mode = str(requested or "")
    if not _is_admin() and mode in ("", "bypass"):
        return _DOWNGRADE_MODE
    return mode


@bp_agent.route("/tasks", methods=["POST"])
@auth_required
def agent_submit_task():
    data = request.get_json(silent=True) or {}
    try:
        meta = runner.submit_task(
            str(data.get("prompt") or ""),
            cwd=str(data.get("cwd") or ""),
            permission_mode=_effective_permission_mode(
                data.get("permission_mode")),
            system_prompt_extra=str(data.get("extra_prompt") or ""))
        return jsonify({"ok": True, **meta})
    except runner.CwdNotAllowedError:
        return _error(400, _CWD_DENIED_MSG)
    except (ValueError, RuntimeError) as exc:
        # 409 = runner 层的用户可操作提示（并发上限/凭据缺失等），保留原文
        return _error(409, str(exc))
    except Exception:  # noqa: BLE001
        # 收口：未知异常细节只进日志，不回响应
        logger.exception("agent 任务提交失败")
        return _error(500, "任务提交失败")


@bp_agent.route("/tasks", methods=["GET"])
@auth_required
def agent_list_tasks():
    limit = request.args.get("limit", 50, type=int)
    return jsonify({"ok": True,
                    "tasks": runner.list_tasks(limit=max(1, min(limit, 200)))})


@bp_agent.route("/tasks/<task_id>", methods=["GET"])
@auth_required
def agent_get_task(task_id: str):
    after = request.args.get("after", 0, type=int)
    task = runner.get_task(task_id, after=max(0, after))
    if task is None:
        return _error(404, f"任务不存在: {task_id}")
    usage = task.get("usage")
    if usage is None:
        # 一次性存量补采：jsonl 有 result 而 meta 未采 → 现算回写（幂等）
        usage = runner.backfill_usage(task_id)
    return jsonify({"ok": True, **task, "usage": usage})


@bp_agent.route("/tasks/<task_id>/cancel", methods=["POST"])
@auth_required
def agent_cancel_task(task_id: str):
    if runner.cancel_task(task_id):
        return jsonify({"ok": True, "cancelled": True})
    return _error(409, "任务不在运行中（或已结束）")


@bp_agent.route("/tasks/<task_id>/continue", methods=["POST"])
@auth_required
def agent_continue_task(task_id: str):
    """续跑已中止的任务（claude --resume 恢复会话上下文，从中间节点接着做）。"""
    data = request.get_json(silent=True) or {}
    try:
        # 非 admin 续跑同样降级：防止经 --resume 复用 meta 里的 bypass 提权
        meta = runner.continue_task(
            task_id, str(data.get("prompt") or ""),
            permission_mode=_effective_permission_mode(
                data.get("permission_mode")))
        return jsonify({"ok": True, **meta})
    except KeyError:
        return _error(404, f"任务不存在: {task_id}")
    except runner.CwdNotAllowedError:
        # 存量 meta 的 cwd 越界（修复前遗留/逃生口收窄）→ 拒绝续跑
        return _error(400, _CWD_DENIED_MSG)
    except (ValueError, RuntimeError) as exc:
        # 409 = runner 层的用户可操作提示（仍在运行/无会话记录等），保留原文
        return _error(409, str(exc))
    except Exception:  # noqa: BLE001
        logger.exception("agent 任务续跑失败: %s", task_id)
        return _error(500, "续跑失败")


@bp_agent.route("/tasks/<task_id>/stages", methods=["GET"])
@auth_required
def agent_task_stages(task_id: str):
    """流程节点时间线（定位→分析→实施→验证→汇报，单调状态机）。"""
    task = runner.get_task(task_id)
    if task is None:
        return _error(404, f"任务不存在: {task_id}")
    from app.agent import stages as stages_mod
    return jsonify({"ok": True,
                    **stages_mod.compute_stages(task.get("events") or [])})
