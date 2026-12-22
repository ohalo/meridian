# -*- coding: utf-8 -*-
"""统一策略管理 REST 层：/api/strategies（登记表）。

列表联查 batch_strategies（scanned 行的分类原因/特征）；CRUD 语义：
- created：删行同时删工作台文件；imported 同 created（文件在工作台库）
- scanned：仅删登记 + batch_strategies 置墓碑 registry_removed=1（sync 不
  复活；batch 行保留——回测历史靠 INNER JOIN 它）。语料源文件不动，
  force 重新扫描会再次收录。

错误契约与 batch_api.py 一致：_error(status, message) → {"ok": false, ...}。
登记/事务逻辑全部在 app.batch.registry / app.batch.db，本层只做编排。
"""
from __future__ import annotations

import json
import logging
from functools import wraps
from pathlib import Path

from flask import Blueprint, current_app, g, jsonify, request

from app.api.path_guard import OUTSIDE_ROOT_MESSAGE, resolve_within_allowed_roots
from app.auth import auth_required

_logger = logging.getLogger(__name__)

bp_strategies = Blueprint("strategies", __name__, url_prefix="/api/strategies")

# 列表过滤列白名单：列名拼接仅限这些固定列（值一律参数化，无注入面）
_FILTER_COLUMNS = ("source", "engine", "classification", "ref_type", "ref_id")

# 导入文件大小上限：对齐 inventory.py iter_candidate_files 的既有先例（5MB）
_IMPORT_MAX_BYTES = 5 * 1024 * 1024

# 导入源扩展名限定：允许根内 auth.sqlite3/.env.wsgi 等文件不得经 import
# 外泄——扩展名白名单（仅 .py，大小写不敏感）比逐名黑名单干净
_IMPORT_EXTENSION_MESSAGE = "仅支持导入 .py 策略文件"


def _error(status: int, message: str, **extra):
    payload = {"ok": False, "error": message}
    payload.update(extra)
    return jsonify(payload), status


def _guard_500(func):
    """全端点统一 catch-all（I-2）：漏出的异常一律转 {"ok": false} JSON。

    具体错误码（400/404/201）仍由端点内正常返回，不经本层；兜底触发面包括
    import TOCTOU/权限错、save_strategy 盘满 OSError、损坏 reasons、sqlite
    锁超时等——无兜底时全是 HTML 500，违背 JSON 契约。
    收口：异常原文（路径/表名/驱动细节）只进日志，响应仅回通用文案。
    """
    @wraps(func)
    def wrapper(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except Exception as exc:  # noqa: BLE001
            _logger.exception('strategies 端点未捕获异常: %s',
                              func.__name__, exc_info=exc)
            return _error(500, '服务器内部错误')
    return wrapper


def _tx():
    from app.batch.db import batch_transaction
    return batch_transaction()


# ---- import/scan 的路径收敛校验在 app/api/path_guard.py（与 batch_api
# 共用同一份 allowed-roots 规则：项目根 + BATCH_SOURCE_DIR，realpath +
# commonpath；越界 400 通用消息不回显解析路径）。----


@bp_strategies.route("", methods=["GET"])
@auth_required
@_guard_500
def api_list():
    filters = {}
    for col in _FILTER_COLUMNS:
        val = (request.args.get(col) or "").strip()
        if val:
            filters[col] = val
    q = (request.args.get("q") or "").strip().lower()
    # 目录过滤走语料侧 b.folder（不是 _FILTER_COLUMNS 的 s.* 等值列）：语义与
    # app/batch/inventory.py list_strategies 逐字一致——前缀 LIKE + % 转义。
    # 空串视同未过滤（语料根目录行的 folder 本就是 ""，真过滤反而筛不到它）；
    # b.folder 为 NULL 的 workspace_file 行 LIKE 得 NULL，天然不命中。
    folder = (request.args.get("folder") or "").strip()
    # 下限 0：负 LIMIT 在 sqlite 是「无上限」、在 mariadb 是语法错误
    limit = max(0, min(request.args.get("limit", 100, type=int), 500))
    offset = max(request.args.get("offset", 0, type=int), 0)

    where, params = [], []
    for col, val in filters.items():
        where.append(f"s.{col} = ?")
        params.append(val)
    if q:
        where.append("LOWER(s.name) LIKE ?")
        params.append(f"%{q}%")
    if folder:
        where.append("b.folder LIKE ?")
        params.append(folder.replace("%", r"\%") + "%")
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    # count 与 rows 共用唯一一份 FROM+WHERE。folder 谓词落在 join 进来的
    # b.folder 上：count 沿用裸 `FROM strategies s` 会 no such column（500），
    # 而为过编译把该谓词从 count 里摘掉则 total/items 口径分裂（分页假多）。
    # LEFT JOIN 按 b.id（主键）匹配，一对一无行放大，total 语义不变。
    from_clause = ("FROM strategies s"
                   " LEFT JOIN batch_strategies b ON b.id = s.ref_id"
                   " AND s.ref_type = 'batch_strategy'")

    with _tx() as db:
        total = db.fetchone(
            f"SELECT COUNT(*) AS c {from_clause}{clause}",
            tuple(params))["c"]
        rows = db.fetchall(
            f"""SELECT s.*, b.source_path, b.reasons, b.folder
                {from_clause} {clause} ORDER BY s.updated_at DESC, s.id
                LIMIT ? OFFSET ?""",
            tuple(params) + (limit, offset))
        # 目录 facet：镜像 inventory.get_folders() 口径——全语料 GROUP BY，
        # 不受本次任何过滤影响（前端下拉计数用，标签口径由前端写清）。
        folder_rows = db.fetchall(
            """SELECT folder, COUNT(*) AS n FROM batch_strategies
               GROUP BY folder ORDER BY folder""")
    items = []
    for row in rows or []:
        item = dict(row)
        try:
            item["reasons"] = json.loads(item.get("reasons") or "[]")
        except (TypeError, ValueError):  # 损坏 JSON 不阻塞列表（M-6）
            item["reasons"] = []
        items.append(item)
    return jsonify({
        "ok": True, "items": items, "total": total,
        "folders": [{"folder": row["folder"], "n": int(row["n"])}
                    for row in folder_rows or []],
    })


@bp_strategies.route("", methods=["POST"])
@auth_required
@_guard_500
def api_create():
    # 写端点 admin 门槛（与 runs_api/strategy_files_api 写端点同款）：创建即
    # 写入可执行策略代码（工作台落盘 + 登记）
    if not bool(getattr(g, "is_admin", False)):
        return _error(403, "admin role required")
    data = request.get_json(silent=True) or {}
    name = str(data.get("name") or "").strip()
    code = str(data.get("code") or "")
    if not name or not code.strip():
        return _error(400, "name 与 code 为必填项")
    from app.backtest.services.runner import save_strategy
    from app.batch.registry import upsert_registry, get_by_id, detect_engine
    try:
        save_strategy(name, code)
    except ValueError as exc:
        return _error(400, f"策略 id 非法: {exc}")
    # 引擎判定用内存文本（M-2）：免回读磁盘，且规避 load_strategy 对内置 id
    # （如 "demo"）的短路遮蔽——用户自写代码不应被判成内置策略的引擎
    with _tx() as db:
        sid = upsert_registry(db, name=name, source="created",
                              engine=detect_engine(code),
                              ref_type="workspace_file", ref_id=name)
        row = get_by_id(db, sid)
    return jsonify({"ok": True, "strategy": row}), 201


@bp_strategies.route("/import", methods=["POST"])
@auth_required
@_guard_500
def api_import():
    # 写端点 admin 门槛：import 读取服务器文件并落盘为可执行策略代码
    if not bool(getattr(g, "is_admin", False)):
        return _error(403, "admin role required")
    data = request.get_json(silent=True) or {}
    src = str(data.get("path") or "").strip()
    if not src:
        return _error(400, f"文件不存在: {src}")
    # 路径收敛：先 containment 再 is_file——越界路径连存在性都不探测
    resolved = resolve_within_allowed_roots(src)
    if resolved is None:
        return _error(400, OUTSIDE_ROOT_MESSAGE)
    # 扩展名限定（.py，大小写不敏感）：先于 is_file——非 .py 连存在性都
    # 不探测；根内 auth.sqlite3/.env.wsgi 等一律 400 通用消息（不回显路径）
    if Path(resolved).suffix.lower() != ".py":
        return _error(400, _IMPORT_EXTENSION_MESSAGE)
    if not Path(resolved).is_file():
        return _error(400, f"文件不存在: {src}")
    # 大小上限（M-1，对齐 inventory.iter_candidate_files 先例）；stat 失败
    # （TOCTOU/权限）由 _guard_500 兜底转 500 JSON
    if Path(resolved).stat().st_size > _IMPORT_MAX_BYTES:
        return _error(400, f"文件超过 {_IMPORT_MAX_BYTES // (1024 * 1024)}MB 上限")
    from app.batch.static_scan import scan_file
    scan = scan_file(resolved)
    from app.batch.jq_compat import read_source_text
    code = read_source_text(resolved)
    stem = Path(resolved).stem
    from app.backtest.services.runner import save_strategy
    from app.batch.registry import upsert_registry, get_by_id, detect_engine
    # 先登记（source="imported"）再落盘文件：batch_transaction 开启时的
    # sync_registry 会把工作台 .py 按 source="created" 登记，而 registry 语义
    # 是「source 首次入库后不再改写」——若先落盘，imported 来源会被 sync
    # 抢占而永远写不上。save_strategy 抛 ValueError 时事务回滚，无登记残留。
    try:
        with _tx() as db:
            save_strategy(stem, code)
            sid = upsert_registry(db, name=stem, source="imported",
                                  engine=detect_engine(code),
                                  ref_type="workspace_file", ref_id=stem,
                                  classification=scan["classification"])
            row = get_by_id(db, sid)
    except ValueError as exc:
        return _error(400, f"策略名非法: {exc}")
    return jsonify({"ok": True, "strategy": row,
                    "classification": scan["classification"],
                    "reasons": scan["reasons"]}), 201


@bp_strategies.route("/scan", methods=["POST"])
@auth_required
@_guard_500
def api_scan():
    # 写端点 admin 门槛：scan 是写库路径（扫描结果入登记表）
    if not bool(getattr(g, "is_admin", False)):
        return _error(403, "admin role required")
    data = request.get_json(silent=True) or {}
    source_dir_input = str(data.get("source_dir") or "").strip()
    if source_dir_input:
        # 路径收敛：显式输入必须落在允许根子树内（通用消息，不回显解析路径）
        resolved = resolve_within_allowed_roots(source_dir_input)
        if resolved is None:
            return _error(400, OUTSIDE_ROOT_MESSAGE)
        scan_dir = resolved
    else:
        # 未显式输入 → 服务端配置回落（可信来源，不做 containment）
        scan_dir = str(current_app.config.get("BATCH_SOURCE_DIR") or "")
    from app.batch.service import BatchService, BatchServiceError
    try:
        stats = BatchService().scan(scan_dir,
                                    force=bool(data.get("force", False)))
    except FileNotFoundError as exc:
        return _error(400, str(exc))
    except BatchServiceError as exc:
        return _error(400, str(exc))
    return jsonify({"ok": True,
                    "source_dir": source_dir_input or scan_dir,
                    "stats": stats})


@bp_strategies.route("/<strategy_id>", methods=["GET"])
@auth_required
@_guard_500
def api_detail(strategy_id: str):
    from app.batch.registry import get_by_id, resolve_source
    with _tx() as db:
        row = get_by_id(db, strategy_id)
        if not row:
            return _error(404, f"策略不存在: {strategy_id}")
        try:
            resolved = resolve_source(db, strategy_id)
        except LookupError as exc:
            return _error(404, str(exc))
    row["code"] = resolved["code"]
    # 统一子系统 §1：adapter 块 {engine, param_schema, capabilities}——编辑器
    # 一次拉全驱动 UI（只增键，既有键零动）。engine 未注册（脏数据/未来
    # 引擎半成品值）→ None，前端按缺失降级，不裸 500。
    from app.strategies_engines import adapter_block, adapter_for
    adapter = adapter_for(row)
    row["adapter"] = adapter_block(adapter, row) if adapter else None
    return jsonify({"ok": True, "strategy": row})


# ---------------------------------------------------------------------------
# 统一写端点（统一策略子系统规格 §1：code / compile / run）——全走
# app.strategies_engines REGISTRY 分发，本层零 engine 字面量分支。
# 既有端点（/api/runs/*、/api/strategy-files/*、/api/batch/*、
# 本文件既有路由）全部保留不动。
# ---------------------------------------------------------------------------

# 镜像行拦截消息（规格红线①：用户改动会被 paper 重物化覆盖）
_MIRROR_ROW_MESSAGE = ("paper 物化镜像行不支持编辑/运行"
                       "（改动会被 paper 重物化覆盖）")


def _load_row(strategy_id: str):
    """登记表行（只读单查）；不存在返回 None。"""
    from app.batch.registry import get_by_id
    with _tx() as db:
        return get_by_id(db, strategy_id)


def _adapter_or_error(row: dict):
    """(adapter, None) 或 (None, error_response)——engine 未注册显式 500，
    绝不静默挑一个引擎执行。"""
    from app.strategies_engines import adapter_for
    adapter = adapter_for(row)
    if adapter is None:
        return None, _error(500, f"引擎未注册: {row.get('engine')}")
    return adapter, None


@bp_strategies.route("/<strategy_id>/code", methods=["POST"])
@auth_required
@_guard_500
def api_save_code(strategy_id: str):
    """统一保存端点（P1）：adapter.save_code 分发。

    响应：workspace 分支 {ok, engine_recheck:{engine, changed}}（保存后
    detect_engine 改判须回写登记表并回显，回写逻辑在适配器内）；语料分支
    {ok, version, author, ...}（versions.apply_strategy_fix，author='user'，
    版本链 +1）。镜像行 403（红线①）。
    """
    # 写端点 admin 门槛（与 create/import/backtest save 同款）：保存即写入
    # 可执行策略代码
    if not bool(getattr(g, "is_admin", False)):
        return _error(403, "admin role required")
    data = request.get_json(silent=True) or {}
    code = data.get("code")
    if not isinstance(code, str) or not code.strip():
        return _error(400, "code 为必填字符串")
    row = _load_row(strategy_id)
    if not row:
        return _error(404, f"策略不存在: {strategy_id}")
    from app.strategies_engines import is_paper_mirror_row
    if is_paper_mirror_row(row):
        return _error(403, _MIRROR_ROW_MESSAGE)
    adapter, err = _adapter_or_error(row)
    if err is not None:
        return err
    try:
        result = adapter.save_code(row, code, author="user")
    except KeyError:
        # 语料分支：batch_strategies 行在登记后消失（手删库等）→ 404
        return _error(404, f"策略不存在: {strategy_id}")
    except ValueError as exc:
        return _error(400, str(exc))
    payload = {"ok": True}
    payload.update(result or {})
    return jsonify(payload)


@bp_strategies.route("/<strategy_id>/compile", methods=["POST"])
@auth_required
@_guard_500
def api_compile_strategy_unified(strategy_id: str):
    """统一编译端点（P4）：adapter.compile_check 分发。

    请求 {code?}：缺省/空串 → 编译生效源码（active_version 语义）；
    响应**顶层平铺** {ok, stdout, stderr, diagnostics}（三审 C1，与旧
    端点 _compile_result_payload 同构）——ok = 编译判定本身，编译失败是
    检查结果而非端点错误，恒 200（错误契约只用于请求级失败
    400/403/404/500）。旧嵌套形状 {ok:true, compile:{ok:false}} 曾令
    前端恒报成功（顶层 ok 与判定脱钩），禁止回退。
    jq 引擎经适配器剔除 jqdata 假依赖（沙箱 PYTHONPATH="" 现状必报假
    错，见 strategies_engines 记档）。镜像行不拦（compile 只读不写，
    物化包装体语法检查无害）——红线①只禁编辑/运行。
    """
    # 写端点 admin 门槛：compile 拉起子进程执行解析用户代码（与旧
    # /api/strategy-files/<id>/compile 同信任级）
    if not bool(getattr(g, "is_admin", False)):
        return _error(403, "admin role required")
    data = request.get_json(silent=True) or {}
    code = data.get("code")
    if code is not None and not isinstance(code, str):
        return _error(400, "code 必须为字符串")
    from app.batch.registry import get_by_id, resolve_source
    with _tx() as db:
        row = get_by_id(db, strategy_id)
        if not row:
            return _error(404, f"策略不存在: {strategy_id}")
        if not (isinstance(code, str) and code.strip()):
            try:
                code = resolve_source(db, strategy_id)["code"]
            except LookupError as exc:
                return _error(404, str(exc))
    # 沙箱子进程在事务外跑（不持 DB 锁）
    adapter, err = _adapter_or_error(row)
    if err is not None:
        return err
    result = adapter.compile_check(code, workdir=None) or {}
    diagnostics = result.get("diagnostics")
    # C1：顶层平铺（与旧端点 _compile_result_payload 同构）——顶层 ok 即
    # 编译判定本身，前端只看一层
    return jsonify({
        "ok": bool(result.get("ok")),
        "stdout": str(result.get("stdout") or ""),
        "stderr": str(result.get("stderr") or ""),
        "diagnostics": diagnostics if isinstance(diagnostics, list) else [],
    })


@bp_strategies.route("/<strategy_id>/run", methods=["POST"])
@auth_required
@_guard_500
def api_run_strategy_unified(strategy_id: str):
    """统一运行端点（P3）：adapter.submit_run → 统一回执
    {mode, job_id, report_path, progress_path, cancellable}。

    请求 {start_date?, end_date?, cash?, benchmark?, frequency?}（各链
    校验语义原样透传：job 链缺 start/end → 400；batch 链互斥/校验拒绝 →
    409「批量队列繁忙」语义）。两链产物同构，job 报告端点/统一报告页通用。
    镜像行 403（红线①：不可运行）。
    """
    # 写端点 admin 门槛：run 直接拉起用户策略代码的子进程（与旧
    # /api/runs、/api/batch/* 执行类端点同款）
    if not bool(getattr(g, "is_admin", False)):
        return _error(403, "admin role required")
    data = request.get_json(silent=True) or {}
    row = _load_row(strategy_id)
    if not row:
        return _error(404, f"策略不存在: {strategy_id}")
    from app.strategies_engines import (RUN_PARAM_KEYS, RunSubmitError,
                                        is_paper_mirror_row)
    if is_paper_mirror_row(row):
        return _error(403, _MIRROR_ROW_MESSAGE)
    adapter, err = _adapter_or_error(row)
    if err is not None:
        return err
    params = {key: data[key] for key in RUN_PARAM_KEYS
              if data.get(key) not in (None, "")}
    try:
        receipt = adapter.submit_run(row, params)
    except RunSubmitError as exc:
        # 链内错误语义原状态码透传（400/404/409/...）
        return _error(exc.status, exc.message)
    payload = {"ok": True}
    payload.update(receipt or {})
    return jsonify(payload)


@bp_strategies.route("/<strategy_id>/rename", methods=["POST"])
@auth_required
@_guard_500
def api_rename_strategy_unified(strategy_id: str):
    """统一改名端点（三审 I2）：adapter.rename 分发——workspace 行走既有
    runner.rename_strategy 底层（文件改名 + backtest_meta 别名映射，旧
    stem 端点仍可解析），登记表行跟随（uuid 不变，前端持有稳定 id）。

    请求 {name}；jq 语料行（capabilities.can_rename=False，改名=语料文件
    名域）与 paper 镜像行（红线①：会被重物化覆盖）→ 403。目标名冲突 /
    别名环 → 409；名字非法 → 400。
    """
    # 写端点 admin 门槛（与 code/compile/run 同款）：改名即移动可执行文件
    if not bool(getattr(g, "is_admin", False)):
        return _error(403, "admin role required")
    data = request.get_json(silent=True) or {}
    name = str(data.get("name") or "").strip()
    if not name:
        return _error(400, "name 为必填字符串")
    row = _load_row(strategy_id)
    if not row:
        return _error(404, f"策略不存在: {strategy_id}")
    from app.strategies_engines import is_paper_mirror_row
    if is_paper_mirror_row(row):
        return _error(403, _MIRROR_ROW_MESSAGE)
    adapter, err = _adapter_or_error(row)
    if err is not None:
        return err
    caps = adapter.capabilities(row) or {}
    if not caps.get("can_rename"):
        return _error(403, "该引擎的策略不支持改名")
    from app.backtest.services.runner import (
        StrategyRenameConflictError, StrategyRenameCycleError)
    try:
        result = adapter.rename(row, name)
    except (StrategyRenameConflictError, StrategyRenameCycleError) as exc:
        return _error(409, str(exc))
    except FileNotFoundError:
        return _error(404, f"策略不存在: {strategy_id}")
    except ValueError as exc:
        return _error(400, str(exc))
    payload = {"ok": True}
    payload.update(result or {})
    return jsonify(payload)


@bp_strategies.route("/<strategy_id>", methods=["DELETE"])
@auth_required
@_guard_500
def api_delete(strategy_id: str):
    # 写端点 admin 门槛：删除会移除工作台策略文件/置登记墓碑
    if not bool(getattr(g, "is_admin", False)):
        return _error(403, "admin role required")
    from app.batch.registry import get_by_id
    with _tx() as db:
        row = get_by_id(db, strategy_id)
        if not row:
            return _error(404, f"策略不存在: {strategy_id}")
        db.execute("DELETE FROM strategies WHERE id = ?", (strategy_id,))
        if row["ref_type"] == "workspace_file":
            from app.backtest.services.runner import (
                _strategy_meta_path, _strategy_path)
            path = _strategy_path(row["ref_id"])
            try:
                path.unlink(missing_ok=True)
                # 残留 12：.meta.json（created_at 元数据）此前遗留——同删
                _strategy_meta_path(path).unlink(missing_ok=True)
            except (OSError, ValueError) as exc:
                # 不静默吞（M-3）：登记行已删而文件残留时，下轮 sync_registry
                # 会按工作台文件重新登记（复活）——留痕便于排查
                _logger.warning(
                    "strategy file unlink failed (id=%s ref_id=%s): %s",
                    strategy_id, row["ref_id"], exc)
        elif row["ref_type"] == "batch_strategy":
            # 墓碑：sync_registry 跳过 registry_removed=1 的行（不复活）。
            # batch_strategies 行保留——list_runs/list_latest 靠 INNER JOIN
            # 它取回测历史，连带删除会抹掉全部历史。扫描器 REPLACE 重插
            # 该行时列重置回 0 → force 重扫自然重新收录。
            db.execute(
                "UPDATE batch_strategies SET registry_removed = 1"
                " WHERE id = ?",
                (row["ref_id"],))
    # ②M1 paper 悬空 uuid：登记行已删，同步清 paper_accounts 对它的引用
    # （best-effort——paper 库不可用不阻断删除主流程，仅记日志；账户回落
    # 旧 strategy_id 工作台语义。放在 batch 事务提交后：删除失败时不动
    # paper 引用）
    try:
        from app.paper.db import paper_transaction
        with paper_transaction() as pdb:
            pdb.execute(
                "UPDATE paper_accounts SET strategy_uuid = NULL"
                " WHERE strategy_uuid = ?", (strategy_id,))
    except Exception as exc:  # noqa: BLE001
        _logger.warning(
            "paper_accounts.strategy_uuid cleanup failed (id=%s): %s",
            strategy_id, exc)
    return jsonify({"ok": True,
                    "note": "仅解除登记（force 重新扫描会再次收录）"
                    if row["ref_type"] == "batch_strategy" else ""})
