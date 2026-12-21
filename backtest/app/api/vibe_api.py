# -*- coding: utf-8 -*-
"""meridian → vibe-trading HTTP 桥（集成通道 C2）。

代理 vibe-trading API（FastAPI :8899）：会话创建 / 消息 / SSE 事件流 /
运行查询。前端据此实现批量回测「AI 分析」：失败上下文 → LLM agent →
诊断报告回显。

鉴权：
- meridian 侧：@auth_required（用户 JWT，与其余 API 一致）
- vibe 侧：`Authorization: Bearer ${VIBE_API_KEY}`（本机默认无鉴权可留空）

配置（Flask app.config / 环境变量）：
- VIBE_API_BASE  默认 http://127.0.0.1:8899
- VIBE_API_KEY   可选

依赖：requests（venv 已有）。SSE 用 iter_content 字节透传（保帧）。
"""
from __future__ import annotations

import json
import logging
import os
from datetime import datetime
from pathlib import Path

import requests as _requests
from flask import Blueprint, Response, current_app, jsonify, request, \
    stream_with_context

from app.auth import auth_required

bp_vibe = Blueprint("bp_vibe", __name__, url_prefix="/api/vibe")

logger = logging.getLogger(__name__)

_DEFAULT_BASE = "http://127.0.0.1:8899"
_TIMEOUT = (5, 30)          # (connect, read)；SSE 流单独放宽
_SSE_TIMEOUT = (5, None)    # 事件流长连接


def _base() -> str:
    return str(current_app.config.get("VIBE_API_BASE")
               or os.environ.get("VIBE_API_BASE") or _DEFAULT_BASE).rstrip("/")


def _headers() -> dict:
    key = str(current_app.config.get("VIBE_API_KEY")
              or os.environ.get("VIBE_API_KEY") or "").strip()
    h = {"Content-Type": "application/json"}
    if key:
        h["Authorization"] = f"Bearer {key}"
    return h


def _error(status: int, message: str):
    return jsonify({"error": {"message": message}}), status


def _fail_502(exc, action: str):
    """统一 502 收口：上游连接/请求细节（URL、异常原文、上游响应体）
    只进日志，响应仅回通用文案（action 同时作日志主文案与响应 message）。
    """
    logger.exception('%s', action, exc_info=exc)
    return _error(502, action)


@bp_vibe.route("/health", methods=["GET"])
@auth_required
def vibe_health():
    """vibe-trading 连通性探测（GET /runs 作探针）。"""
    try:
        r = _requests.get(f"{_base()}/runs", headers=_headers(),
                          timeout=_TIMEOUT)
        return jsonify({"ok": r.status_code < 500, "base": _base(),
                        "status": r.status_code})
    except _requests.RequestException as exc:
        return _fail_502(exc, 'vibe-trading 不可达')


@bp_vibe.route("/sessions", methods=["POST"])
@auth_required
def vibe_create_session():
    body = request.get_json(silent=True) or {}
    try:
        r = _requests.post(f"{_base()}/sessions", json=body,
                           headers=_headers(), timeout=_TIMEOUT)
        return jsonify({"ok": r.ok, "status": r.status_code,
                        "data": _safe_json(r)}), r.status_code
    except _requests.RequestException as exc:
        return _fail_502(exc, 'vibe 会话创建失败')


@bp_vibe.route("/sessions/<sid>/messages", methods=["POST"])
@auth_required
def vibe_send_message(sid: str):
    body = request.get_json(silent=True) or {}
    try:
        r = _requests.post(f"{_base()}/sessions/{sid}/messages", json=body,
                           headers=_headers(), timeout=_TIMEOUT)
        return jsonify({"ok": r.ok, "status": r.status_code,
                        "data": _safe_json(r)}), r.status_code
    except _requests.RequestException as exc:
        return _fail_502(exc, 'vibe 消息发送失败')


@bp_vibe.route("/sessions/<sid>/events", methods=["GET"])
@auth_required
def vibe_events(sid: str):
    """SSE 事件流代理（字节透传保帧；前端 EventSource 接这里）。"""
    try:
        resp = _requests.get(f"{_base()}/sessions/{sid}/events",
                             headers=_headers(), stream=True,
                             timeout=_SSE_TIMEOUT)
    except _requests.RequestException as exc:
        return _fail_502(exc, 'vibe 事件流连接失败')

    def gen():
        try:
            for chunk in resp.iter_content(chunk_size=4096):
                if chunk:
                    yield chunk
        finally:
            resp.close()

    return Response(stream_with_context(gen()), mimetype="text/event-stream",
                    headers={"Cache-Control": "no-cache",
                             "X-Accel-Buffering": "no"})


@bp_vibe.route("/runs", methods=["GET"])
@auth_required
def vibe_runs():
    params = request.args.to_dict()
    try:
        r = _requests.get(f"{_base()}/runs", params=params,
                          headers=_headers(), timeout=_TIMEOUT)
        return jsonify({"ok": r.ok, "status": r.status_code,
                        "data": _safe_json(r)}), r.status_code
    except _requests.RequestException as exc:
        return _fail_502(exc, 'vibe 运行列表查询失败')


@bp_vibe.route("/runs/<rid>", methods=["GET"])
@auth_required
def vibe_run(rid: str):
    try:
        r = _requests.get(f"{_base()}/runs/{rid}", headers=_headers(),
                          timeout=_TIMEOUT)
        return jsonify({"ok": r.ok, "status": r.status_code,
                        "data": _safe_json(r)}), r.status_code
    except _requests.RequestException as exc:
        return _fail_502(exc, 'vibe 运行详情查询失败')


@bp_vibe.route("/sessions/<sid>/thread", methods=["GET"])
@auth_required
def vibe_thread(sid: str):
    """会话线程（轮询分析进度用；SSE 的轻量替代）。"""
    try:
        r = _requests.get(f"{_base()}/sessions/{sid}/thread",
                          headers=_headers(), timeout=_TIMEOUT)
        return jsonify({"ok": r.ok, "status": r.status_code,
                        "data": _safe_json(r)}), r.status_code
    except _requests.RequestException as exc:
        return _fail_502(exc, 'vibe 会话线程查询失败')


# ---------------------------------------------------------------------------
# 分析登记（run_id → vibe 会话；批量页「AI 诊断」徽章用）
# ---------------------------------------------------------------------------

def _analyses_path() -> Path:
    base = current_app.config.get("BACKTEST_BASE_DIR") \
        or os.environ.get("BACKTEST_BASE_DIR") or ""
    return Path(base) / "vibe_analyses.json"


def _load_analyses() -> dict:
    try:
        return json.loads(_analyses_path().read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {}


def _save_analyses(data: dict) -> None:
    p = _analyses_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1),
                   encoding="utf-8")
    tmp.replace(p)


@bp_vibe.route("/analyses", methods=["GET"])
@auth_required
def vibe_analyses():
    return jsonify({"ok": True, "analyses": _load_analyses()})


def _safe_json(r):
    try:
        return r.json()
    except ValueError:
        return {"raw": r.text[:2000]}


# ---------------------------------------------------------------------------
# 「AI 分析」：批量回测失败 → agent 诊断（C2 核心场景）
# ---------------------------------------------------------------------------

_ANALYZE_PROMPT = """你在诊断一个 A股量化回测平台的批量回测记录。

## 回测上下文
- 策略名称：{name}
- 语料目录：{folder}
- 回测批次：{batch_tag}（区间 {start_date} ~ {end_date}，基准 {benchmark}）
- 状态：{status}，运行时长 {run_seconds}s，成交 {trade_count} 笔
{metrics_line}
- 错误信息（截断）：
{error_head}

## 平台背景（诊断时请考虑）
- 引擎：rqalpha 日线回测 + 聚宽(JoinQuant) API 兼容层（jq_compat）
- 数据：免费源（akshare/tencent 系）——基本面字段有限（无研发费用/现金流
  小计等 rqdatac 专业字段）；指数/行业成分为当前快照（历史回测有幸存者
  偏差）；申万行业 2021 修订（采掘 801020 已拆分为煤炭 801950+石油石化
  801960）
- 兼容层对停牌/次新股按聚宽语义做 NaN 固定窗口填充；社区助手函数为
  best-effort 实现（语义推断处有 WARNING）

## 请输出
1. 失败根因分类（数据限制 / 兼容层缺口 / 策略自身问题 / 平台 bug 嫌疑）
2. 若可修复：给出具体修复方向（改哪个环节、怎么改）
3. 若不可修复：说明是否属于免费数据源的硬限制，以及该策略的研究价值
4. 一句话结论（可回测 / 需改造 / 放弃）
"""


@bp_vibe.route("/analyze-failure", methods=["POST"])
@auth_required
def vibe_analyze_failure():
    """把批量回测失败记录喂给 vibe agent，返回会话 id（前端轮询 events）。"""
    body = request.get_json(silent=True) or {}
    run_id = str(body.get("run_id") or "").strip()
    if not run_id:
        return _error(400, "run_id 必填")

    import sqlite3
    from pathlib import Path
    base_dir = Path(current_app.config.get("BACKTEST_BASE_DIR")
                    or os.environ.get("BACKTEST_BASE_DIR") or "")
    db_path = base_dir / "batch.sqlite3"
    if not db_path.exists():
        # 收口：绝对路径细节只进日志，响应仅回通用文案（500 = 服务端
        # 前置缺失，状态码语义保持不变）
        logger.error("batch 库不存在: %s", db_path)
        return _error(500, "批量数据库不存在")
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute(
            "SELECT r.*, s.name, s.folder FROM batch_runs r"
            " LEFT JOIN batch_strategies s ON s.id = r.strategy_id"
            " WHERE r.id = ?", (run_id,)).fetchone()
    finally:
        conn.close()
    if row is None:
        return _error(404, f"run 不存在: {run_id}")

    prompt = _ANALYZE_PROMPT.format(
        name=row["name"] or row["strategy_id"],
        folder=row["folder"] or "?",
        batch_tag=row["batch_tag"] or "-",
        start_date=row["start_date"] or "-",
        end_date=row["end_date"] or "-",
        benchmark=row["benchmark"] or "-",
        status=row["status"],
        run_seconds=row["run_seconds"] or "-",
        trade_count=row["trade_count"] if row["trade_count"] is not None else "-",
        metrics_line=(
            f"- 指标：总收益 {row['total_return']}，年化 {row['annual_return']}，"
            f"最大回撤 {row['max_drawdown']}，夏普 {row['sharpe']}"
            if row["total_return"] is not None else ""),
        error_head=(row["error_message"] or "（无）")[-2500:])

    try:
        r = _requests.post(f"{_base()}/sessions", json={},
                           headers=_headers(), timeout=_TIMEOUT)
        sess = _safe_json(r)
        # 契约（2026-12-15 实测）：POST /sessions → {"session_id": ...}；
        # POST /sessions/{id}/messages → {"content": ...}（422 校验确认）
        session_id = sess.get("session_id") if r.ok else None
        if not session_id:
            # 收口：上游状态码/响应体透传细节只进日志，响应仅回通用
            # 文案（502 语义不变）
            logger.error("vibe 会话创建失败: status=%s body=%s",
                         r.status_code, sess)
            return _error(502, "vibe 会话创建失败")
        r2 = _requests.post(
            f"{_base()}/sessions/{session_id}/messages",
            json={"content": prompt},
            headers=_headers(), timeout=_TIMEOUT)
        # 登记 run → 会话映射（批量页「AI 诊断」徽章/复查入口）
        reg = _load_analyses()
        reg[run_id] = {
            "session_id": session_id,
            "name": row["name"] or row["strategy_id"],
            "status": row["status"],
            "created_at": datetime.now().isoformat(timespec="seconds"),
        }
        _save_analyses(reg)
        return jsonify({"ok": r2.ok, "session_id": session_id,
                        "run_id": run_id,
                        "prompt_chars": len(prompt),
                        "vibe_status": r2.status_code,
                        "data": _safe_json(r2)})
    except _requests.RequestException as exc:
        return _fail_502(exc, 'vibe 分析请求失败')
