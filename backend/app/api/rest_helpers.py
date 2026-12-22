# -*- coding: utf-8 -*-
"""HTTP 面公共件：响应信封、兜底错误处理、请求参数解析（各 blueprint 共用）。

响应信封两种口径按端点契约刻意并存（改动会破坏既有消费方）：
- ok/code/message/data 统一信封：error_response / ok_response
- 历史遗留裸 JSON（run 状态、编译结果等）：端点内直接 jsonify

register_json_error_handlers 由各 blueprint 的 record_once 挂载：HTTPException
与未捕获异常一律转 JSON（同 code/message 口径），避免 HTML 错误页打穿前端
fetch 解析。挂载标记落 app.extensions，多 blueprint 注册不重复挂。
"""

from __future__ import annotations

from datetime import datetime
from urllib.parse import unquote

from flask import current_app, jsonify, request
from werkzeug.exceptions import HTTPException

from app.backtest.services.runner import normalize_strategy_id


_DEFAULT_ERROR_CODES = {
    400: "INVALID_ARGUMENT",
    401: "UNAUTHORIZED",
    403: "FORBIDDEN",
    405: "METHOD_NOT_ALLOWED",
    422: "UNPROCESSABLE_ENTITY",
    404: "NOT_FOUND",
    409: "CONFLICT",
    500: "INTERNAL_ERROR",
}


_DEFAULT_ERROR_MESSAGES = {
    400: "bad request",
    401: "unauthorized",
    403: "forbidden",
    405: "method not allowed",
    422: "unprocessable entity",
    404: "not found",
    409: "conflict",
    500: "internal server error",
}


_DATE_FMT = "%Y-%m-%d"


def error_response(http_status: int, code: str, message: str, **extra):
    payload = {"ok": False, "error": {"code": code, "message": message}}
    payload.update(extra)
    return jsonify(payload), http_status


def ok_response(data: dict | list | None = None, *, message: str = "ok", code: int = 200, http_status: int = 200):
    payload: dict[str, object] = {"ok": True, "code": code, "message": message}
    if data is not None:
        payload["data"] = data
    return jsonify(payload), http_status


def _json_http_error_handler(error):
    status = int(getattr(error, "code", 500) or 500)
    code = _DEFAULT_ERROR_CODES.get(status, "INTERNAL_ERROR")
    message = _DEFAULT_ERROR_MESSAGES.get(status, "internal server error")

    if isinstance(error, HTTPException) and status == 400:
        description = error.description
        if isinstance(description, str) and description.strip():
            message = description

    if status == 500:
        original = getattr(error, "original_exception", None)
        if original is not None:
            current_app.logger.exception("internal server error: %s", original)

    return error_response(status, code, message)


def _json_unexpected_error_handler(error):
    if isinstance(error, HTTPException):
        return error
    current_app.logger.exception("internal server error: %s", error)
    return error_response(500, "INTERNAL_ERROR", "internal server error")


def register_json_error_handlers(app):
    if app.extensions.get("api_json_errors_registered"):
        return
    app.extensions["api_json_errors_registered"] = True

    for status in (400, 401, 403, 404, 405, 409, 422, 500):
        app.register_error_handler(status, _json_http_error_handler)
    app.register_error_handler(Exception, _json_unexpected_error_handler)


def parse_bool_arg(name: str, default: bool = False) -> bool:
    raw = request.args.get(name)
    if raw is None or raw == "":
        return default
    normalized = str(raw).strip().lower()
    if normalized in {"1", "true", "yes", "y", "on"}:
        return True
    if normalized in {"0", "false", "no", "n", "off"}:
        return False
    raise ValueError(f"{name} must be a boolean")


def parse_int_arg(name: str, default: int, *, min_value: int, max_value: int | None = None) -> int:
    raw = request.args.get(name)
    if raw is None or raw == "":
        return default
    try:
        value = int(raw)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be an integer")

    if value < min_value:
        if min_value == 0:
            raise ValueError(f"{name} must be >= 0")
        raise ValueError(f"{name} must be >= {min_value}")
    if max_value is not None and value > max_value:
        raise ValueError(f"{name} must be <= {max_value}")
    return value


def parse_date_arg(field_name: str, value: object) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{field_name} must be in YYYY-MM-DD format")
    normalized = value.strip()
    try:
        parsed = datetime.strptime(normalized, _DATE_FMT).date()
    except ValueError as exc:
        raise ValueError(f"{field_name} must be in YYYY-MM-DD format") from exc
    return parsed.isoformat()


def parse_cash(value: object) -> int | float:
    if isinstance(value, bool):
        raise ValueError("cash must be a number")
    try:
        cash_value = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError("cash must be a number") from exc
    if cash_value <= 0:
        raise ValueError("cash must be > 0")
    if cash_value.is_integer():
        return int(cash_value)
    return cash_value


def decode_path_component(value: str) -> str:
    return unquote(value)


def normalize_strategy_field(value: object, *, field_name: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{field_name} must be a string")
    try:
        return normalize_strategy_id(value)
    except ValueError as exc:
        message = str(exc)
        if message.startswith("strategy_id"):
            message = f"{field_name}{message[len('strategy_id'):]}"
        raise ValueError(message) from exc
