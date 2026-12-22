# -*- coding: utf-8 -*-
"""策略代码文件（strategy files）HTTP 面——/api/strategy-files/*。

磁盘上的策略 .py 文件及其重命名别名：列表/读取/保存/删除/改名/编译检查。
与统一工作台 strategies_api（/api/strategies/*，按引擎分发的登记策略）区分：
本面只认 rqalpha 策略目录里的文件本身，不涉及引擎与语料登记。

编译检查是「用户代码送子进程执行」的预演，admin 门槛与 save/run 同款；
响应体为编译结果原样（ok/stdout/stderr/diagnostics），不套统一信封。
"""

from __future__ import annotations

import time

from flask import Blueprint, current_app, g, jsonify, request

from app.api.rest_helpers import (
    decode_path_component,
    error_response,
    normalize_strategy_field,
    ok_response,
    parse_bool_arg,
    parse_int_arg,
    register_json_error_handlers,
)
from app.auth import auth_required
from app.backtest.services.runner import (
    StrategyReferencedError,
    StrategyRenameConflictError,
    StrategyRenameCycleError,
    compile_strategy_debug,
    delete_strategy_cascade,
    get_strategy_rename_map,
    delete_strategy,
    list_strategies,
    load_strategy_detail,
    load_strategy_metadata,
    load_strategy,
    rename_strategy,
    normalize_strategy_id,
    resolve_current_strategy_id,
    save_strategy,
    upsert_strategy_rename_mapping,
)


bp_strategy_files = Blueprint(
    "bp_strategy_files", __name__, url_prefix="/api/strategy-files"
)

@bp_strategy_files.record_once
def _on_blueprint_registered(state):
    register_json_error_handlers(state.app)


def _compile_timeout_seconds() -> int:
    raw_timeout = current_app.config.get("BACKTEST_COMPILE_TIMEOUT", 10)
    try:
        timeout = int(raw_timeout)
    except (TypeError, ValueError):
        timeout = 10
    return max(1, timeout)


def _compile_result_payload(
    *,
    ok: bool,
    stdout: str = "",
    stderr: str = "",
    diagnostics: list[dict] | None = None,
) -> dict:
    payload_diagnostics = diagnostics if isinstance(diagnostics, list) else []
    normalized: list[dict] = []
    for item in payload_diagnostics:
        if not isinstance(item, dict):
            continue
        try:
            line = max(0, int(item.get("line", 0)))
        except (TypeError, ValueError):
            line = 0
        try:
            column = max(0, int(item.get("column", 0)))
        except (TypeError, ValueError):
            column = 0
        normalized.append(
            {
                "line": line,
                "column": column,
                "level": str(item.get("level") or "error"),
                "message": str(item.get("message") or ""),
            }
        )
    normalized.sort(key=lambda item: (item["line"], item["column"], item["message"]))
    return {
        "ok": bool(ok),
        "stdout": str(stdout or ""),
        "stderr": str(stderr or ""),
        "diagnostics": normalized,
    }


def _compile_error_payload(message: str, *, line: int = 0, column: int = 0) -> dict:
    return _compile_result_payload(
        ok=False,
        stderr=message,
        diagnostics=[
            {
                "line": line,
                "column": column,
                "level": "error",
                "message": message,
            }
        ],
    )


def _compile_http_status(result: dict, result_kind: str) -> int:
    if bool(result.get("ok")):
        return 200
    if result_kind == "compile_error":
        return 422
    return 500


def _audit_compile_event(
    *,
    strategy_id: str,
    use_temporary_code: bool,
    status: int,
    result: dict | None = None,
    error_code: str | None = None,
    error_message: str | None = None,
    duration_ms: int | None = None,
) -> None:
    diagnostics_count = 0
    ok = None
    if isinstance(result, dict):
        diagnostics = result.get("diagnostics")
        diagnostics_count = len(diagnostics) if isinstance(diagnostics, list) else 0
        ok = bool(result.get("ok"))
    current_app.logger.info(
        "AUDIT strategy_compile user_id=%s is_admin=%s strategy_id=%s temporary_code=%s status=%s ok=%s diagnostics=%s duration_ms=%s error_code=%s error_message=%s",
        getattr(g, "user_id", None),
        getattr(g, "is_admin", None),
        strategy_id,
        use_temporary_code,
        status,
        ok,
        diagnostics_count,
        duration_ms,
        error_code,
        error_message,
    )


@bp_strategy_files.get("")
@auth_required
def api_list_strategies():
    try:
        limit = parse_int_arg("limit", 100, min_value=1, max_value=500)
        offset = parse_int_arg("offset", 0, min_value=0)
    except ValueError as exc:
        return error_response(400, "INVALID_ARGUMENT", str(exc))

    q = request.args.get("q")
    try:
        strategies, total = list_strategies(q=q, limit=limit, offset=offset)
    except ValueError as exc:
        return error_response(400, "INVALID_ARGUMENT", str(exc))

    return ok_response({"strategies": strategies, "total": total})


@bp_strategy_files.get("/<strategy_id>")
@auth_required
def api_get_strategy(strategy_id: str):
    try:
        canonical_strategy_id = resolve_current_strategy_id(decode_path_component(strategy_id))
        payload = load_strategy_detail(canonical_strategy_id)
    except ValueError as exc:
        return error_response(400, "INVALID_ARGUMENT", str(exc))
    except StrategyRenameCycleError as exc:
        return error_response(409, "CONFLICT", str(exc))
    except FileNotFoundError:
        return error_response(404, "NOT_FOUND", "strategy not found")
    return ok_response(payload)


@bp_strategy_files.post("/<strategy_id>")
@auth_required
def api_save_strategy(strategy_id: str):
    # 与 compile 同门槛：保存的是将被子进程执行的策略代码，非 admin 拒绝
    if not bool(getattr(g, "is_admin", False)):
        return error_response(403, "FORBIDDEN", "admin role required")
    data = request.get_json(silent=True) or {}
    code = data.get("code", "")
    if not isinstance(code, str) or not code.strip():
        return error_response(400, "INVALID_ARGUMENT", "code is empty")
    try:
        canonical_strategy_id = resolve_current_strategy_id(decode_path_component(strategy_id))
        save_strategy(canonical_strategy_id, code)
        metadata = load_strategy_metadata(canonical_strategy_id)
    except ValueError as exc:
        return error_response(400, "INVALID_ARGUMENT", str(exc))
    except StrategyRenameCycleError as exc:
        return error_response(409, "CONFLICT", str(exc))
    return ok_response(metadata)


@bp_strategy_files.delete("/<strategy_id>")
@auth_required
def api_delete_strategy(strategy_id: str):
    # 删除策略代码（含 cascade 联删 job/重命名映射）——与 save 同门槛
    if not bool(getattr(g, "is_admin", False)):
        return error_response(403, "FORBIDDEN", "admin role required")
    try:
        cascade = parse_bool_arg("cascade", default=False)
    except ValueError as exc:
        return error_response(400, "INVALID_ARGUMENT", str(exc))

    updated_by = str(getattr(g, "user_id", "")) or None
    try:
        canonical_strategy_id = resolve_current_strategy_id(decode_path_component(strategy_id))
        if cascade:
            canonical_strategy_id, deleted_jobs = delete_strategy_cascade(
                canonical_strategy_id,
                updated_by=updated_by,
            )
            return ok_response(
                {
                    "strategy_id": canonical_strategy_id,
                    "deleted_jobs": deleted_jobs,
                },
                message="deleted",
            )
        delete_strategy(canonical_strategy_id)
    except ValueError as exc:
        return error_response(400, "INVALID_ARGUMENT", str(exc))
    except StrategyRenameCycleError as exc:
        return error_response(409, "CONFLICT", str(exc))
    except FileNotFoundError:
        return error_response(404, "NOT_FOUND", "strategy not found")
    except StrategyReferencedError as exc:
        return error_response(
            409,
            "CONFLICT",
            "strategy is referenced by existing jobs",
            data={"strategy_id": exc.strategy_id, "job_ids": exc.job_ids},
        )

    return ok_response({"strategy_id": canonical_strategy_id, "deleted": True}, message="deleted")


@bp_strategy_files.post("/<from_id>/rename")
@auth_required
def api_rename_strategy(from_id: str):
    # rename 可携带 code 覆盖（改写策略代码）——与 save/run/compile 同门槛
    if not bool(getattr(g, "is_admin", False)):
        return error_response(403, "FORBIDDEN", "admin role required")
    data = request.get_json(silent=True)
    if data is None:
        data = {}
    if not isinstance(data, dict):
        return error_response(400, "INVALID_ARGUMENT", "request body must be a JSON object")

    if "to_id" not in data:
        return error_response(400, "INVALID_ARGUMENT", "to_id is required")
    to_id_raw = data.get("to_id")
    if not isinstance(to_id_raw, str):
        return error_response(400, "INVALID_ARGUMENT", "to_id must be a string")

    code_override = None
    if "code" in data:
        if not isinstance(data.get("code"), str):
            return error_response(400, "INVALID_ARGUMENT", "code must be a string")
        code_override = data.get("code")

    updated_by = str(getattr(g, "user_id", "")) or None
    try:
        normalized_from_id = normalize_strategy_field(decode_path_component(from_id), field_name="from_id")
        normalized_to_id = normalize_strategy_field(to_id_raw, field_name="to_id")
        result = rename_strategy(normalized_from_id, normalized_to_id, code=code_override, updated_by=updated_by)
    except ValueError as exc:
        return error_response(422, "UNPROCESSABLE_ENTITY", str(exc))
    except FileNotFoundError:
        return error_response(404, "NOT_FOUND", "strategy not found")
    except StrategyRenameConflictError as exc:
        return error_response(409, "CONFLICT", str(exc))
    except StrategyRenameCycleError as exc:
        return error_response(409, "CONFLICT", str(exc))

    return ok_response(
        {
            "from_id": result["from_id"],
            "to_id": result["to_id"],
            "deleted_old": bool(result["deleted_old"]),
            "warning": result.get("warning", ""),
        }
    )


@bp_strategy_files.post("/<strategy_id>/compile")
@auth_required
def api_compile_strategy(strategy_id: str):
    start_time = time.monotonic()
    decoded_strategy_id = decode_path_component(strategy_id)
    try:
        strategy_id = normalize_strategy_id(decoded_strategy_id)
        strategy_id = resolve_current_strategy_id(strategy_id)
    except ValueError as exc:
        result = _compile_error_payload(str(exc))
        _audit_compile_event(
            strategy_id=decoded_strategy_id,
            use_temporary_code=False,
            status=400,
            result=result,
            error_code="INVALID_ARGUMENT",
            error_message=str(exc),
            duration_ms=int((time.monotonic() - start_time) * 1000),
        )
        return jsonify(result), 400
    except StrategyRenameCycleError as exc:
        result = _compile_error_payload(str(exc))
        _audit_compile_event(
            strategy_id=strategy_id,
            use_temporary_code=False,
            status=409,
            result=result,
            error_code="CONFLICT",
            error_message=str(exc),
            duration_ms=int((time.monotonic() - start_time) * 1000),
        )
        return jsonify(result), 409

    if not bool(getattr(g, "is_admin", False)):
        result = _compile_error_payload("admin role required")
        _audit_compile_event(
            strategy_id=strategy_id,
            use_temporary_code=False,
            status=403,
            result=result,
            error_code="FORBIDDEN",
            error_message="admin role required",
            duration_ms=int((time.monotonic() - start_time) * 1000),
        )
        return jsonify(result), 403

    data = request.get_json(silent=True)
    if data is None:
        data = {}
    if not isinstance(data, dict):
        message = "request body must be a JSON object"
        result = _compile_error_payload(message)
        _audit_compile_event(
            strategy_id=strategy_id,
            use_temporary_code=False,
            status=400,
            result=result,
            error_code="INVALID_ARGUMENT",
            error_message=message,
            duration_ms=int((time.monotonic() - start_time) * 1000),
        )
        return jsonify(result), 400

    code_in_body = data.get("code")
    if code_in_body is not None and not isinstance(code_in_body, str):
        message = "code must be a string"
        result = _compile_error_payload(message)
        _audit_compile_event(
            strategy_id=strategy_id,
            use_temporary_code=False,
            status=400,
            result=result,
            error_code="INVALID_ARGUMENT",
            error_message=message,
            duration_ms=int((time.monotonic() - start_time) * 1000),
        )
        return jsonify(result), 400

    use_temporary_code = isinstance(code_in_body, str) and bool(code_in_body.strip())
    try:
        if use_temporary_code:
            code = code_in_body
        else:
            code = load_strategy(strategy_id)
    except ValueError as exc:
        result = _compile_error_payload(str(exc))
        _audit_compile_event(
            strategy_id=strategy_id,
            use_temporary_code=use_temporary_code,
            status=400,
            result=result,
            error_code="INVALID_ARGUMENT",
            error_message=str(exc),
            duration_ms=int((time.monotonic() - start_time) * 1000),
        )
        return jsonify(result), 400
    except FileNotFoundError:
        message = "strategy code not found"
        result = _compile_error_payload(message)
        _audit_compile_event(
            strategy_id=strategy_id,
            use_temporary_code=use_temporary_code,
            status=400,
            result=result,
            error_code="INVALID_ARGUMENT",
            error_message=message,
            duration_ms=int((time.monotonic() - start_time) * 1000),
        )
        return jsonify(result), 400

    timeout_seconds = _compile_timeout_seconds()
    result, result_kind = compile_strategy_debug(code, timeout_seconds=timeout_seconds)
    result = _compile_result_payload(
        ok=bool(result.get("ok")),
        stdout=str(result.get("stdout") or ""),
        stderr=str(result.get("stderr") or ""),
        diagnostics=result.get("diagnostics") if isinstance(result.get("diagnostics"), list) else [],
    )
    http_status = _compile_http_status(result, result_kind)
    _audit_compile_event(
        strategy_id=strategy_id,
        use_temporary_code=use_temporary_code,
        status=http_status,
        result=result,
        duration_ms=int((time.monotonic() - start_time) * 1000),
    )
    return jsonify(result), http_status


@bp_strategy_files.get("/rename-map")
@auth_required
def api_get_strategy_renames():
    try:
        rename_map = get_strategy_rename_map()
    except StrategyRenameCycleError as exc:
        return error_response(409, "CONFLICT", str(exc))
    return ok_response({"map": rename_map})


@bp_strategy_files.post("/rename-map")
@auth_required
def api_upsert_strategy_renames():
    # 别名映射影响 job 列表别名解析的审计一致性——与 rename 同门槛
    if not bool(getattr(g, "is_admin", False)):
        return error_response(403, "FORBIDDEN", "admin role required")
    data = request.get_json(silent=True)
    if data is None:
        data = {}
    if not isinstance(data, dict):
        return error_response(400, "INVALID_ARGUMENT", "request body must be a JSON object")

    from_id_raw = data.get("from_id")
    to_id_raw = data.get("to_id")
    if from_id_raw is None:
        return error_response(400, "INVALID_ARGUMENT", "from_id is required")
    if to_id_raw is None:
        return error_response(400, "INVALID_ARGUMENT", "to_id is required")
    if not isinstance(from_id_raw, str):
        return error_response(400, "INVALID_ARGUMENT", "from_id must be a string")
    if not isinstance(to_id_raw, str):
        return error_response(400, "INVALID_ARGUMENT", "to_id must be a string")

    updated_by = str(getattr(g, "user_id", "")) or None
    try:
        normalized_from_id = normalize_strategy_field(from_id_raw, field_name="from_id")
        normalized_to_id = normalize_strategy_field(to_id_raw, field_name="to_id")
        rename_map = upsert_strategy_rename_mapping(normalized_from_id, normalized_to_id, updated_by=updated_by)
    except ValueError as exc:
        return error_response(422, "UNPROCESSABLE_ENTITY", str(exc))
    except StrategyRenameConflictError as exc:
        return error_response(409, "CONFLICT", str(exc))
    except StrategyRenameCycleError as exc:
        return error_response(409, "CONFLICT", str(exc))

    return ok_response({"map": rename_map})
