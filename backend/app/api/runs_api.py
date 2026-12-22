# -*- coding: utf-8 -*-
"""回测运行（runs）HTTP 面——/api/runs/*。

一次回测运行 = 一个 run（历史名 job）：创建（异步拉起 rqalpha 子进程）、
状态/进度/日志/结果读取、取消、删除、运行史时间线聚合。策略代码文件本身
属另一域，见 strategy_files_api（/api/strategy-files/*）；统一工作台入口
（按引擎分发）见 strategies_api（/api/strategies/*）。

run 状态机（QUEUED→RUNNING→FINISHED|FAILED|CANCELLED）与落盘契约在
app/backtest/services/runner；本层只做参数校验 + 编排 + 响应整形。
"""

from __future__ import annotations

import hashlib
import json
import threading
from subprocess import TimeoutExpired
from pathlib import Path

from flask import Blueprint, current_app, g, jsonify, request

from app.api.rest_helpers import (
    decode_path_component,
    error_response,
    normalize_strategy_field,
    ok_response,
    parse_cash,
    parse_date_arg,
    parse_int_arg,
    register_json_error_handlers,
)
from app.auth import auth_required
from app.backtest.services.runner import (
    BENCHMARK_PATTERN,
    RQALPHA_CANCELLED_EXIT_CODE,
    StrategyRenameCycleError,
    build_config_yaml,
    build_run_fingerprint,
    bind_run_fingerprint,
    clear_cancel_request,
    delete_job,
    cleanup_old_runs,
    create_job_dir,
    find_reusable_job_id,
    is_cancel_requested,
    load_strategy,
    locate_job_dir,
    list_strategy_jobs,
    read_status,
    request_job_cancel,
    resolve_current_strategy_id,
    run_rqalpha,
    update_job_index,
    write_job_meta,
    write_status,
)
from app.backtest.services.extractor import extract_result
from app.report.sources import job_strategy_uuid


bp_runs = Blueprint("bp_runs", __name__, url_prefix="/api/runs")

@bp_runs.record_once
def _on_blueprint_registered(state):
    register_json_error_handlers(state.app)


def _allowed_frequencies() -> set[str]:
    configured = current_app.config.get("BACKTEST_ALLOWED_FREQUENCIES", ("1d",))
    if isinstance(configured, str):
        values = [configured]
    elif isinstance(configured, (list, tuple, set, frozenset)):
        values = [str(item) for item in configured]
    else:
        values = ["1d"]
    normalized = {item.strip() for item in values if item and item.strip()}
    return normalized or {"1d"}


def _validate_run_request(data: dict) -> dict:
    required_fields = ("strategy_id", "start_date", "end_date")
    missing = [field for field in required_fields if field not in data or data.get(field) in (None, "")]
    if missing:
        raise ValueError(f"missing fields: {', '.join(missing)}")

    strategy_id_raw = data.get("strategy_id")
    strategy_id = normalize_strategy_field(strategy_id_raw, field_name="strategy_id")

    start_date = parse_date_arg("start_date", data.get("start_date"))
    end_date = parse_date_arg("end_date", data.get("end_date"))
    if end_date < start_date:
        raise ValueError("end_date must be >= start_date")

    cash = parse_cash(data.get("cash", 100000))

    benchmark_raw = data.get("benchmark", "000300.XSHG")
    if not isinstance(benchmark_raw, str) or not benchmark_raw.strip():
        raise ValueError("benchmark must be a non-empty string")
    benchmark = benchmark_raw.strip()
    if not BENCHMARK_PATTERN.match(benchmark):
        raise ValueError("benchmark must match [0-9A-Za-z._-]{1,16}")

    frequency_raw = data.get("frequency", "1d")
    if not isinstance(frequency_raw, str) or not frequency_raw.strip():
        raise ValueError("frequency must be a non-empty string")
    frequency = frequency_raw.strip()
    allowed_frequencies = _allowed_frequencies()
    if frequency not in allowed_frequencies:
        allowed = ", ".join(sorted(allowed_frequencies))
        raise ValueError(f"frequency must be one of: {allowed}")

    return {
        "strategy_id": strategy_id,
        "start_date": start_date,
        "end_date": end_date,
        "cash": cash,
        "benchmark": benchmark,
        "frequency": frequency,
    }


def _run_job(app, job_id: str, job_dir: Path) -> None:
    with app.app_context():
        try:
            if is_cancel_requested(job_id):
                write_status(job_dir, "CANCELLED", "JOB_CANCELLED", "job cancelled by user")
                return

            write_status(job_dir, "RUNNING")
            return_code = run_rqalpha(job_id, job_dir)

            if return_code == RQALPHA_CANCELLED_EXIT_CODE or is_cancel_requested(job_id):
                write_status(job_dir, "CANCELLED", "JOB_CANCELLED", "job cancelled by user")
                return

            if return_code != 0:
                write_status(
                    job_dir,
                    "FAILED",
                    "RQALPHA_EXIT_NONZERO",
                    f"rqalpha exit code={return_code}; see run.log",
                )
                return

            result_pkl = job_dir / "result.pkl"
            if not result_pkl.exists():
                write_status(
                    job_dir,
                    "FAILED",
                    "RESULT_FILE_MISSING",
                    "result.pkl not found; check sys_analyser.output_file",
                )
                return

            extract_result(result_pkl, job_dir / "extracted.json")
            write_status(job_dir, "FINISHED")
        except TimeoutExpired:
            timeout = int(current_app.config.get("BACKTEST_TIMEOUT", 900))
            write_status(
                job_dir,
                "FAILED",
                "RQALPHA_TIMEOUT",
                f"rqalpha timeout after {timeout}s; see run.log",
            )
        except Exception as exc:
            write_status(
                job_dir,
                "FAILED",
                "INTERNAL_ERROR",
                f"{type(exc).__name__}: {exc}",
            )
        finally:
            clear_cancel_request(job_id)


@bp_runs.post("")
@auth_required
def api_run_backtest():
    # 与 compile/save 同门槛：run 直接拉起用户策略代码的子进程，非 admin 拒绝
    if not bool(getattr(g, "is_admin", False)):
        return error_response(403, "FORBIDDEN", "admin role required")
    data = request.get_json(silent=True) or {}
    try:
        normalized = _validate_run_request(data)
    except ValueError as exc:
        return error_response(400, "INVALID_ARGUMENT", str(exc))

    strategy_id = normalized["strategy_id"]
    start_date = normalized["start_date"]
    end_date = normalized["end_date"]
    cash = normalized["cash"]
    benchmark = normalized["benchmark"]
    frequency = normalized["frequency"]

    try:
        strategy_id = resolve_current_strategy_id(strategy_id)
        code = load_strategy(strategy_id)
    except ValueError as exc:
        return error_response(400, "INVALID_ARGUMENT", str(exc))
    except StrategyRenameCycleError as exc:
        return error_response(409, "CONFLICT", str(exc))
    except FileNotFoundError:
        return error_response(404, "NOT_FOUND", "strategy not found")
    code_sha256 = hashlib.sha256(code.encode("utf-8")).hexdigest()

    run_fingerprint = build_run_fingerprint(
        strategy_id=strategy_id,
        start_date=start_date,
        end_date=end_date,
        cash=cash,
        benchmark=benchmark,
        frequency=frequency,
        code=code,
    )
    idempotency_window_seconds = int(current_app.config.get("BACKTEST_IDEMPOTENCY_WINDOW_SECONDS", 30))
    reusable_job_id = find_reusable_job_id(run_fingerprint, idempotency_window_seconds)
    if reusable_job_id:
        return jsonify({"job_id": reusable_job_id})

    try:
        cleanup_old_runs()
    except Exception as exc:
        current_app.logger.warning("cleanup_old_runs failed: %s", exc)

    job_id, job_dir = create_job_dir()

    (job_dir / "strategy.py").write_text(code, encoding="utf-8")

    cfg = build_config_yaml(
        start_date=start_date,
        end_date=end_date,
        cash=cash,
        benchmark=benchmark,
        frequency=frequency,
        output_file=str((job_dir / "result.pkl").resolve()),
    )
    (job_dir / "config.yml").write_text(cfg, encoding="utf-8")
    status_payload = write_status(job_dir, "QUEUED")
    write_job_meta(
        job_dir,
        strategy_id=strategy_id,
        start_date=start_date,
        end_date=end_date,
        cash=cash,
        benchmark=benchmark,
        frequency=frequency,
        code_sha256=code_sha256,
    )
    update_job_index(
        job_id,
        strategy_id=strategy_id,
        status="QUEUED",
        created_at=status_payload.get("updated_at"),
        updated_at=status_payload.get("updated_at"),
        params={
            "start_date": start_date,
            "end_date": end_date,
            "cash": cash,
            "benchmark": benchmark,
            "frequency": frequency,
        },
        error=None,
    )
    bind_run_fingerprint(run_fingerprint, job_id)

    app = current_app._get_current_object()
    thread = threading.Thread(target=_run_job, args=(app, job_id, job_dir), daemon=True)
    thread.start()

    return jsonify({"job_id": job_id})


@bp_runs.get("")
@auth_required
def api_list_unified_runs():
    """统一运行史中心（规格 §5.1）：jobs 索引 ∪ batch_runs 两源内存合并时间线。

    聚合/去重/三形解析全部在 app/backtest/unified_runs.py（本层只解析参数
    + 编排）；行契约与 frontend/src/api/runs.js 头注逐字一致。响应
    {ok, runs, total, limit, offset}；strategy_id 提供时额外带 meta.strategy
    （解析不到 → null，不 404）；anchor=<source:id> 模式额外带
    anchor_found/prev/next（同过滤时间线邻居；anchor_found=false 区分
    「不在时间线」与真边界——此时 prev/next 皆 null，不 404）。
    """
    from app.backtest.unified_runs import list_unified_runs

    try:
        limit = parse_int_arg("limit", 50, min_value=1, max_value=500)
        offset = parse_int_arg("offset", 0, min_value=0)
        near = parse_int_arg("near", 0, min_value=0, max_value=100)
    except ValueError as exc:
        return error_response(400, "INVALID_ARGUMENT", str(exc))

    strategy_id = (request.args.get("strategy_id") or "").strip() or None
    status = request.args.get("status")
    anchor = (request.args.get("anchor") or "").strip() or None

    try:
        result = list_unified_runs(
            {
                "strategy_id": strategy_id,
                "status": status,
                "limit": limit,
                "offset": offset,
                "anchor": anchor,
                "near": near,
            }
        )
    except ValueError as exc:
        return error_response(400, "INVALID_ARGUMENT", str(exc))

    payload = {
        "ok": True,
        "runs": result["runs"],
        "total": result["total"],
        "limit": result["limit"],
        "offset": result["offset"],
    }
    if "meta" in result:
        payload["meta"] = result["meta"]
    if anchor is not None:
        payload["anchor_found"] = result.get("anchor_found")
        payload["prev"] = result.get("prev")
        payload["next"] = result.get("next")
    return jsonify(payload), 200


@bp_runs.get("/strategy/<strategy_id>")
@auth_required
def api_list_strategy_jobs(strategy_id: str):
    try:
        limit = parse_int_arg("limit", 100, min_value=1, max_value=1000)
        offset = parse_int_arg("offset", 0, min_value=0)
    except ValueError as exc:
        return error_response(400, "INVALID_ARGUMENT", str(exc))

    status_raw = request.args.get("status")
    status = status_raw.strip() if isinstance(status_raw, str) and status_raw.strip() else None

    try:
        canonical_strategy_id = resolve_current_strategy_id(decode_path_component(strategy_id))
        jobs, total = list_strategy_jobs(canonical_strategy_id, limit=limit, offset=offset, status=status)
    except ValueError as exc:
        return error_response(400, "INVALID_ARGUMENT", str(exc))
    except StrategyRenameCycleError as exc:
        return error_response(409, "CONFLICT", str(exc))

    data = {"strategy_id": canonical_strategy_id, "jobs": jobs, "total": total}
    payload = {"ok": True, "code": 200, "message": "ok", "data": data}
    # Backward compatibility for legacy history page: it reads payload.jobs/total.
    payload.update(data)
    return jsonify(payload), 200


@bp_runs.get("/<job_id>")
@auth_required
def api_job_status(job_id: str):
    job_dir = locate_job_dir(job_id)
    if job_dir is None:
        return error_response(404, "NOT_FOUND", "not found")
    try:
        status_payload = read_status(job_dir)
    except (FileNotFoundError, OSError, ValueError):
        return error_response(404, "STATUS_NOT_FOUND", "status not found")

    error = status_payload.get("error")
    return jsonify(
        {
            "job_id": job_id,
            "status": status_payload.get("status"),
            "error": error,
            "error_message": error.get("message") if error else None,
        }
    )


@bp_runs.get("/<job_id>/progress")
@auth_required
def api_job_progress(job_id: str):
    """Get detailed progress information for a running backtest job.

    Returns RQAlpha sys_progress output if available, or a fallback estimate
    based on job status.
    """
    job_dir = locate_job_dir(job_id)
    if job_dir is None:
        return error_response(404, "NOT_FOUND", "not found")

    try:
        status_payload = read_status(job_dir)
    except (FileNotFoundError, OSError, ValueError):
        return error_response(404, "STATUS_NOT_FOUND", "status not found")

    status = status_payload.get("status")

    # Try to read RQAlpha's sys_progress output
    progress_file = job_dir / "progress.json"
    if progress_file.exists():
        try:
            progress_data = json.loads(progress_file.read_text(encoding="utf-8"))
            # RQAlpha sys_progress provides detailed progress
            return jsonify({
                "job_id": job_id,
                "status": status,
                "progress": progress_data,
            })
        except (OSError, json.JSONDecodeError):
            pass  # Fall through to default progress

    # Fallback: estimate progress based on status
    default_progress = {
        "percentage": 0,
        "stage": "queued",
    }
    if status == "RUNNING":
        default_progress = {
            "percentage": 50,
            "stage": "backtesting",
        }
    elif status == "FINISHED":
        default_progress = {
            "percentage": 100,
            "stage": "finished",
        }
    elif status in ("FAILED", "CANCELLED"):
        default_progress = {
            "percentage": 100,
            "stage": status.lower(),
        }

    return jsonify({
        "job_id": job_id,
        "status": status,
        "progress": default_progress,
    })


def _normalize_result_payload(payload: dict) -> dict:
    if not isinstance(payload, dict):
        payload = {}
    summary = payload.get("summary")
    if not isinstance(summary, dict):
        summary = {}

    def _normalize_nav_series(value: object) -> list:
        if isinstance(value, list):
            return value
        if isinstance(value, dict):
            for key in ("benchmark_nav", "nav", "unit_net_value", "values", "curve"):
                nav_value = value.get(key)
                if isinstance(nav_value, list):
                    return nav_value
        return []

    equity = payload.get("equity")
    if not isinstance(equity, dict):
        equity = {}
    dates = equity.get("dates")
    nav = equity.get("nav")
    returns = equity.get("returns")
    benchmark_nav = _normalize_nav_series(equity.get("benchmark_nav"))
    if not benchmark_nav:
        for key in ("benchmark_nav", "benchmark_curve", "benchmark_equity", "benchmark_portfolio"):
            benchmark_nav = _normalize_nav_series(payload.get(key))
            if benchmark_nav:
                break
    normalized_equity = {
        "dates": dates if isinstance(dates, list) else [],
        "nav": nav if isinstance(nav, list) else [],
        "returns": returns if isinstance(returns, list) else [],
        "benchmark_nav": benchmark_nav,
    }
    trades = payload.get("trades")
    if not isinstance(trades, list):
        trades = []
    trade_columns = payload.get("trade_columns")
    if not isinstance(trade_columns, list):
        if trades and isinstance(trades[0], dict):
            trade_columns = [str(key) for key in trades[0].keys()]
        else:
            trade_columns = []
    raw_keys = payload.get("raw_keys")
    if not isinstance(raw_keys, list):
        raw_keys = sorted([str(key) for key in payload.keys()])
    return {
        "summary": summary,
        "equity": normalized_equity,
        "trades": trades,
        "trade_columns": trade_columns,
        "raw_keys": raw_keys,
    }


@bp_runs.get("/<job_id>/result")
@auth_required
def api_job_result(job_id: str):
    job_dir = locate_job_dir(job_id)
    if job_dir is None:
        return error_response(404, "NOT_FOUND", "not found")

    try:
        status_payload = read_status(job_dir)
    except (FileNotFoundError, OSError, ValueError):
        return error_response(404, "STATUS_NOT_FOUND", "status not found")

    status = status_payload.get("status")
    if status != "FINISHED":
        error = status_payload.get("error")
        return error_response(
            409,
            "RESULT_NOT_READY",
            "result not ready",
            status=status,
            detail=error.get("message") if error else None,
        )

    path = job_dir / "extracted.json"
    if not path.exists():
        return error_response(500, "RESULT_FILE_MISSING", "result file missing")

    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return error_response(500, "RESULT_PARSE_ERROR", "result file is invalid")

    normalized = _normalize_result_payload(payload)

    # T6 补登记键（只增不改既有键）：统一策略登记表 uuid——job_meta
    # .strategy_id（=workspace stem）→ workspace_file 反查；未登记/登记表
    # 库不可用 → null（best-effort，绝不因辅助键 500）
    normalized["strategy_uuid"] = job_strategy_uuid(job_dir)

    page_raw = request.args.get("page")
    page_size_raw = request.args.get("page_size")
    if page_raw is not None or page_size_raw is not None:
        try:
            page = parse_int_arg("page", 1, min_value=1)
            page_size = parse_int_arg("page_size", 100, min_value=1, max_value=1000)
        except ValueError as exc:
            return error_response(400, "INVALID_ARGUMENT", str(exc))
        trades = normalized["trades"]
        trades_total = len(trades)
        start = (page - 1) * page_size
        end = start + page_size
        normalized["trades"] = trades[start:end]
        normalized["trades_total"] = trades_total
        normalized["page"] = page
        normalized["page_size"] = page_size
    else:
        normalized["trades_total"] = len(normalized["trades"])

    return jsonify(normalized)


def _decode_log_bytes(data: bytes) -> str:
    """Decode rqalpha run.log bytes, tolerating non-UTF-8 encodings.

    On Windows the rqalpha subprocess may write logs in the locale encoding
    (GBK for zh-CN) instead of UTF-8, so fall back to GBK before resorting to
    replacement characters.
    """
    for encoding in ("utf-8", "gbk"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _read_log_slice(log_path: Path, *, offset: int | None, tail: int | None) -> tuple[str, int, int, int]:
    size = log_path.stat().st_size
    start = 0
    if offset is not None:
        start = max(0, min(offset, size))
    elif tail is not None:
        start = max(size - tail, 0)

    with log_path.open("rb") as f:
        f.seek(start)
        data = f.read()
    text = _decode_log_bytes(data)
    next_offset = start + len(data)
    return text, start, next_offset, size


@bp_runs.get("/<job_id>/log")
@auth_required
def api_job_log(job_id: str):
    job_dir = locate_job_dir(job_id)
    if job_dir is None:
        return error_response(404, "NOT_FOUND", "not found")

    log_path = job_dir / "run.log"
    if not log_path.exists():
        return error_response(404, "LOG_NOT_FOUND", "log not found")

    offset = request.args.get("offset")
    tail = request.args.get("tail")
    if offset is not None and tail is not None:
        return error_response(400, "INVALID_ARGUMENT", "offset and tail cannot be used together")

    if offset is None and tail is None:
        text = _decode_log_bytes(log_path.read_bytes())
        return current_app.response_class(text, mimetype="text/plain")

    try:
        offset_value = parse_int_arg("offset", 0, min_value=0) if offset is not None else None
        tail_value = parse_int_arg("tail", 0, min_value=1, max_value=1024 * 1024) if tail is not None else None
    except ValueError as exc:
        return error_response(400, "INVALID_ARGUMENT", str(exc))

    content, start, next_offset, size = _read_log_slice(log_path, offset=offset_value, tail=tail_value)
    return jsonify(
        {
            "job_id": job_id,
            "content": content,
            "offset": start,
            "next_offset": next_offset,
            "size": size,
        }
    )


@bp_runs.post("/<job_id>/cancel")
@auth_required
def api_cancel_job(job_id: str):
    """取消回测任务（三审 I3）：复用 runner.request_job_cancel——取消旗标
    落库（进程内集合），worker 轮询 is_cancel_requested 终止任务：QUEUED
    job 起跑前即被判取消，RUNNING 中的 rqalpha 子进程收 SIGTERM。

    job 不存在（jobs_index/job 目录皆无）→ 404（与相邻 GET/DELETE
    `/<job_id>` 契约一致）；admin 门槛与 DELETE `/<job_id>` 同款。
    """
    if not bool(getattr(g, "is_admin", False)):
        return error_response(403, "FORBIDDEN", "admin role required")
    if locate_job_dir(job_id) is None:
        return error_response(404, "NOT_FOUND", "job not found")
    request_job_cancel(job_id)
    return ok_response({"job_id": job_id, "cancel_requested": True},
                       message="cancel requested")


@bp_runs.delete("/<job_id>")
@auth_required
def api_delete_job(job_id: str):
    # 删除任务目录（含产物/日志）——与删除策略同门槛，非 admin 拒绝
    if not bool(getattr(g, "is_admin", False)):
        return error_response(403, "FORBIDDEN", "admin role required")
    try:
        deleted = delete_job(job_id)
    except ValueError as exc:
        return error_response(400, "INVALID_ARGUMENT", str(exc))

    if not deleted:
        return error_response(404, "NOT_FOUND", "job not found")

    return ok_response({"job_id": job_id, "deleted": True}, message="deleted")
