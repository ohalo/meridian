# -*- coding: utf-8 -*-
"""统一运行史中心聚合层（规格 2026-12-19-unified-strategy-subsystem.md §5.0-5.1）。

``list_unified_runs(params)`` 纯聚合层——**不 import flask**（report/aggregate
先例）：DB 连接走 sources._db_kwargs 三级解析（显式 config_dict → Flask ctx →
env 兜底），无上下文测试可直跑。

两源内存合并（§5.1 裁定 = 后端合并，非前端双拉）：

- job：runs_index 全量扫描（list_strategy_jobs 同式校验：job_dir 绝对路径 +
  name==job_id + 目录存在、索引 status 缺失/过期时 status.json 兜底、
  created_at 回退链 index → job_meta → ctime），**排除 job_id ∈
  batch_runs.job_id 全集**（去重头号命题：batch 链 run 的索引条目是文件侧
  影子，弃文件侧取 DB 侧——batch_run_job_ids helper 与 aggregate._collect_job
  共用，报告库双计修复同源）。
- batch：batch_runs 双源 LEFT JOIN 行（batch/service._RUNS_JOIN_SQL 同式 +
  get_run 的 bs join 补 strategy_uuid/engine：语料登记优先、工作台兜底）。

strategy_id 三形解析（resolve_strategy_identity）：登记表 uuid（主键）∪
workspace stem（ref_type=workspace_file）∪ 语料 batch_strategy id
（ref_type=batch_strategy）→ {registry_uuid, name, engine, aliases}；别名经
list_strategy_aliases 并入两源匹配（改名旧 stem 的 run 不再分家）。解析不到
→ 空列表 + meta.strategy=null（不 404）。

排序 = created_at epoch 秒降序 + id tie-break（aggregate 裸字符串排序反面
先例禁用：同一时刻不同时区表示字符串不可比，仅 epoch 可比）。status 过滤在
合并归一后进行；分页 offset+limit（单人量级，键集分页留注不 implement）。

行契约（frontend/src/api/runs.js 头注逐字）::

    {source:'job'|'batch', id, job_id, strategy_id, strategy_uuid, name,
     engine, status(queued|running|success|failed|cancelled|no_trade),
     created_at(epoch 秒), run_seconds, metrics, report_path}

- status 归一：job FINISHED→success、QUEUED→queued、RUNNING→running、
  FAILED→failed、CANCELLED→cancelled；batch 原词即归一词（越词表值 → null）。
- created_at：job=index.created_at（回退链同 list_strategy_jobs）→ epoch；
  batch=started_at → epoch。
- run_seconds：batch=行数字列；job 无诚实耗时源 → null（禁造数）。
- metrics 四键 total_return/annual_return/max_drawdown/sharpe：batch=行数字列；
  job=extracted.json summary（rqalpha 源键归一 total_returns/annualized_returns
  ——batch/runner._extract_metrics 同款）；缺则 null（禁造数）。
- report_path：/reports/job/<job_id> | /reports/batch/<run_id>（batch 行用
  run id——报告面两路都通，选 run_dir 侧）。
- name/engine：batch=JOIN 回退链已带；job=登记表批量反查（一次 IN 查询禁
  N+1；身份模式下别名命中即同策略，直接回填登记表三元组）。

anchor 模式（``anchor=<source:id>``，job 侧 id=job_id、batch 侧 id=run_id）：
同过滤全序列（不分页）定位该 run，响应额外 {anchor_found, prev, next}——时间
向前语义：prev=更旧一次、next=更新一次；anchor_found 区分真边界与不在时间线：
命中（含头/尾边界）→ true，未命中（如索引已清理的旧 run）→ false 且 prev/
next 皆 null，不 404。非 anchor 请求无此键（零噪音）。

QMT 记档：统一端点按 **store** 聚合非按 engine——新引擎若产生新 store 加一路
collector（≤1 文件），既有 adapter 零改动。
"""
from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

#: status 归一词表（frontend/src/api/runs.js 头注契约逐字）
RUN_STATUSES = ("queued", "running", "success", "failed", "cancelled",
                "no_trade")

#: job 状态（VALID_JOB_STATUSES 大写）→ 归一词
_JOB_STATUS_MAP = {
    "QUEUED": "queued",
    "RUNNING": "running",
    "FINISHED": "success",
    "FAILED": "failed",
    "CANCELLED": "cancelled",
}

#: limit 缺省/上限（任务钉死 ≤500 缺省 50）
_DEFAULT_LIMIT = 50
_MAX_LIMIT = 500
_MAX_ANCHOR_NEAR = 100

# batch_runs 双源 LEFT JOIN（batch/service._RUNS_JOIN_SQL 同式 + get_run 的
# bs join 补登记表 uuid/engine）：名称回退链 语料名 → 工作台登记名 →
# strategy_id；uuid/engine 语料登记优先、工作台兜底。UNIQUE(ref_type, ref_id)
# 保证至多各命中一行，不放大行数。
_RUNS_JOIN_SQL = """
    FROM batch_runs r
    LEFT JOIN batch_strategies s ON s.id = r.strategy_id
    LEFT JOIN strategies ws ON ws.ref_type = 'workspace_file'
        AND ws.ref_id = r.strategy_id
    LEFT JOIN strategies bs ON bs.ref_type = 'batch_strategy'
        AND bs.ref_id = r.strategy_id"""
_RUN_NAME_SQL = "COALESCE(s.name, ws.name, r.strategy_id)"
_RUN_UUID_SQL = "COALESCE(bs.id, ws.id)"
_RUN_ENGINE_SQL = "COALESCE(bs.engine, ws.engine)"

_BATCH_RUNS_SQL = f"""
    SELECT r.id, r.strategy_id, r.job_id, r.status, r.started_at,
           r.total_return, r.annual_return, r.max_drawdown, r.sharpe,
           r.run_seconds,
           {_RUN_NAME_SQL} AS name,
           {_RUN_UUID_SQL} AS strategy_uuid,
           {_RUN_ENGINE_SQL} AS engine
    {_RUNS_JOIN_SQL}"""


def _batch_db(db_config_dict: dict | None):
    """batch 库连接（sources._db_kwargs 三级解析，aggregate 同款）。"""
    from app.batch.db import get_batch_db_path
    from app.database import get_db_connection
    from app.report.sources import _db_kwargs
    return get_db_connection(
        **_db_kwargs(db_config_dict, "batch", get_batch_db_path))


# ---------------------------------------------------------------------------
# 去重 helper（统一端点与报告库共用——§5.1 头号正确性命题）
# ---------------------------------------------------------------------------

def batch_run_job_ids(db_config_dict: dict | None = None) -> set[str]:
    """batch_runs.job_id 全集（一次性查出，禁 N+1）。

    语义：runs_index 条目 job_id ∈ 本集合 = batch 链 run 的文件侧影子——
    统一运行史与报告库均弃文件侧取 DB 侧。batch_runs.job_id 自 run 开始即
    写入（batch/runner.run_one），空值行不参与去重。

    batch 库未初始化（缺表，旧库该功能未启动）→ 空集降级（调用方保持既有
    行为：不去重不炸页）；其它错误原样重抛（aggregate 定向收敛纪律）。
    """
    from app.report.sources import _is_missing_table_error
    try:
        with _batch_db(db_config_dict) as db:
            rows = db.fetchall(
                "SELECT job_id FROM batch_runs"
                " WHERE job_id IS NOT NULL AND job_id != ''")
    except Exception as exc:  # noqa: BLE001 —— 定向收敛，未命中原样重抛
        if _is_missing_table_error(exc):
            logger.warning("batch 库未初始化（缺表），去重集空降级")
            return set()
        raise
    return {str(r["job_id"]) for r in rows or []
            if str(r.get("job_id") or "").strip()}


# ---------------------------------------------------------------------------
# strategy_id 三形解析
# ---------------------------------------------------------------------------

def resolve_strategy_identity(strategy_id: str,
                              db_config_dict: dict | None = None) -> dict | None:
    """三形解析：登记表 uuid ∪ workspace stem ∪ 语料 batch_strategy id。

    返回 {registry_uuid, name, engine, aliases}；解析不到 / 登记表不可用 →
    None（API 层：空列表 + meta.strategy=null，不 404）。

    aliases 供两源匹配并入：workspace 行 = 改名别名集
    （list_strategy_aliases，含旧 stem——batch_transaction 无 Flask 上下文
    时 backtest_meta 不可解析则降级 {ref_id}）；语料行 = {ref_id}（语料 id
    无改名域）。输入形一并并入（防御登记表 ref_id 与改名链脱节）。
    """
    from app.report.sources import _is_missing_table_error
    sid = str(strategy_id or "").strip()
    if not sid:
        return None
    row = None
    try:
        with _batch_db(db_config_dict) as db:
            row = db.fetchone("SELECT id, name, engine, ref_type, ref_id"
                              " FROM strategies WHERE id = ?", (sid,))
            if not row:
                row = db.fetchone("SELECT id, name, engine, ref_type, ref_id"
                                  " FROM strategies"
                                  " WHERE ref_type = 'workspace_file'"
                                  " AND ref_id = ?", (sid,))
            if not row:
                row = db.fetchone("SELECT id, name, engine, ref_type, ref_id"
                                  " FROM strategies"
                                  " WHERE ref_type = 'batch_strategy'"
                                  " AND ref_id = ?", (sid,))
    except Exception as exc:  # noqa: BLE001 —— 定向收敛，未命中原样重抛
        if _is_missing_table_error(exc):
            logger.warning("strategies 登记表缺失，策略身份解析降级 null")
            return None
        raise
    if not row:
        return None
    row = dict(row)
    aliases = {sid, str(row["ref_id"])}
    if row["ref_type"] == "workspace_file":
        try:
            from app.backtest.services.runner import list_strategy_aliases
            _canonical, alias_set = list_strategy_aliases(str(row["ref_id"]))
            aliases |= set(alias_set)
        except Exception:  # noqa: BLE001 —— 别名是增强键，不击穿主解析
            logger.warning("改名别名解析失败，降级仅 ref_id", exc_info=True)
    return {"registry_uuid": str(row["id"]),
            "name": row["name"],
            "engine": row["engine"],
            "aliases": aliases}


# ---------------------------------------------------------------------------
# 两源采集
# ---------------------------------------------------------------------------

def _scan_job_entries(db_config_dict: dict | None = None) -> list[dict]:
    """runs_index 全量扫描（list_strategy_jobs 同式校验）+ 批链去重排除。

    校验链与 list_strategy_jobs 同式：job_dir 绝对路径 + name==job_id +
    目录存在；索引 status 缺失/过期 → status.json 兜底；created_at 回退链
    index → job_meta → ctime。损坏条目（坏 JSON/悬空目录/非法 status）跳过
    ——索引是缓存，目录是事实。batch 链条目（strategy_label 带斜杠）经
    job_id ∈ batch_runs 去重排除；未去重成的（如 batch 库后毁）照实保留为
    job 行（strategy_id 原词呈现，不伪装）。

    返回原始条目（未做身份过滤/status 归一/分页）：
    {job_id, job_dir, strategy_id, status, created_at, params}
    """
    from pathlib import Path

    from app.backtest.services.runner import (VALID_JOB_STATUSES,
                                              _storage_dirs,
                                              _timestamp_to_utc_iso8601,
                                              read_status)
    from app.report.sources import _load_json_dict
    try:
        index_dir = _storage_dirs()["runs_index"]
    except ValueError:
        # 存储根未配置（_base_dir 部署错配）→ job 源置空不炸整页（aggregate 同款）
        logger.warning("回测存储根目录未配置，统一运行史 job 源置空")
        return []
    batch_job_ids = batch_run_job_ids(db_config_dict)
    entries: list[dict] = []
    for index_path in sorted(index_dir.glob("*.json")):
        payload = _load_json_dict(index_path)
        if not payload:
            continue
        job_id = str(payload.get("job_id") or index_path.stem)
        job_dir_raw = payload.get("job_dir")
        if not isinstance(job_dir_raw, str) or not job_dir_raw.strip():
            continue
        job_dir = Path(job_dir_raw).expanduser()
        if (not job_dir.is_absolute() or job_dir.name != job_id
                or not job_dir.is_dir()):
            continue
        # 去重头号命题：job_id ∈ batch_runs → 弃文件侧取 DB 侧
        if job_id in batch_job_ids:
            continue
        status = payload.get("status")
        if status not in VALID_JOB_STATUSES:
            try:
                status = read_status(job_dir).get("status")
            except (FileNotFoundError, OSError, ValueError):
                status = None
        if status not in VALID_JOB_STATUSES:
            continue
        meta = _load_json_dict(job_dir / "job_meta.json") or {}
        strategy_value = payload.get("strategy_id") or meta.get("strategy_id")
        strategy_id = (str(strategy_value)
                       if isinstance(strategy_value, str)
                       and strategy_value.strip() else None)
        created_at = payload.get("created_at")
        if not isinstance(created_at, str) or not created_at.strip():
            created_at = meta.get("created_at")
        if not isinstance(created_at, str) or not created_at.strip():
            try:
                created_at = _timestamp_to_utc_iso8601(job_dir.stat().st_ctime)
            except OSError:
                created_at = None
        params_payload = payload.get("params")
        entries.append({
            "job_id": job_id,
            "job_dir": job_dir,
            "strategy_id": strategy_id,
            "status": status,
            "created_at": created_at,
            "params": params_payload if isinstance(params_payload, dict) else {},
        })
    return entries


def _fetch_batch_rows(db_config_dict: dict | None = None) -> list[dict]:
    """batch_runs 全行（双源 JOIN 带 name/strategy_uuid/engine）。

    batch 库缺表 → 空（job 源照常，aggregate 单源库缺失纪律）；其它错误
    原样重抛。排序/过滤/分页统一在内存合并层做（epoch 排序需要跨源可比）。
    """
    from app.report.sources import _is_missing_table_error
    try:
        with _batch_db(db_config_dict) as db:
            rows = db.fetchall(_BATCH_RUNS_SQL)
    except Exception as exc:  # noqa: BLE001 —— 定向收敛，未命中原样重抛
        if _is_missing_table_error(exc):
            logger.warning("batch 库未初始化（缺表），统一运行史 batch 源置空")
            return []
        raise
    return [dict(r) for r in rows or []]


# ---------------------------------------------------------------------------
# 行构造与出段收口
# ---------------------------------------------------------------------------

def _num(value) -> float | None:
    """数值归一：数字/数字串 → float；其余（含 bool/None）→ None（禁造数）。"""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value)
        except ValueError:
            return None
    return None


def _epoch_seconds(value) -> float | None:
    """ISO8601 字符串 → epoch 秒（runner._iso8601_to_timestamp 同式）；不可解析 → None。"""
    from app.backtest.services.runner import _iso8601_to_timestamp
    if not isinstance(value, str) or not value.strip():
        return None
    return _iso8601_to_timestamp(value)


def _summary_metrics(summary: dict) -> dict:
    """extracted summary → 四键摘要。

    rqalpha 源键归一（total_returns→total_return、annualized_returns→
    annual_return——batch/runner._extract_metrics 同款源键）；缺则 null。
    """
    total = summary.get("total_return")
    if total is None:
        total = summary.get("total_returns")
    annual = summary.get("annual_return")
    if annual is None:
        annual = summary.get("annualized_returns")
    return {"total_return": _num(total),
            "annual_return": _num(annual),
            "max_drawdown": _num(summary.get("max_drawdown")),
            "sharpe": _num(summary.get("sharpe"))}


def _job_row(entry: dict, identity: dict | None) -> dict:
    status = _JOB_STATUS_MAP.get(entry["status"])
    if identity is not None:
        # 身份模式：别名命中即同策略——直接回填登记表三元组
        # （改名旧 stem 的历史行也拿到当前 name/engine/uuid）
        strategy_uuid = identity["registry_uuid"]
        name = identity["name"]
        engine = identity["engine"]
    else:
        strategy_uuid = None  # 档案模式：出段时一次 IN 查询回填（禁 N+1）
        name = entry["strategy_id"] or entry["job_id"]
        engine = None
    return {
        "source": "job",
        "id": entry["job_id"],
        "job_id": entry["job_id"],
        "strategy_id": entry["strategy_id"],
        "strategy_uuid": strategy_uuid,
        "name": name,
        "engine": engine,
        "status": status,
        "created_at": _epoch_seconds(entry["created_at"]),
        # job 侧无诚实耗时源（status.json 无 elapsed 字段）→ null 禁造数
        "run_seconds": None,
        # metrics 出段收口才读 extracted.json（只为出段行读，见 _finalize_rows）
        "metrics": None,
        "report_path": f"/reports/job/{entry['job_id']}",
        "_job_dir": entry["job_dir"],
    }


def _batch_row(row: dict) -> dict:
    run_id = str(row["id"])
    raw_status = row.get("status")
    # batch 原词即归一词；越词表值（未来引擎半成品态）→ null 不越契约
    status = raw_status if raw_status in RUN_STATUSES else None
    strategy_id = row.get("strategy_id")
    return {
        "source": "batch",
        "id": run_id,
        "job_id": (str(row["job_id"]) if row.get("job_id") else None),
        "strategy_id": strategy_id,
        "strategy_uuid": (str(row["strategy_uuid"])
                          if row.get("strategy_uuid") else None),
        "name": row.get("name") or strategy_id or run_id,
        "engine": row.get("engine") or None,
        "status": status,
        "created_at": _epoch_seconds(row.get("started_at")),
        "run_seconds": _num(row.get("run_seconds")),
        "metrics": {"total_return": _num(row.get("total_return")),
                    "annual_return": _num(row.get("annual_return")),
                    "max_drawdown": _num(row.get("max_drawdown")),
                    "sharpe": _num(row.get("sharpe"))},
        "report_path": f"/reports/batch/{run_id}",
    }


def _finalize_rows(rows: list[dict],
                   db_config_dict: dict | None = None) -> list[dict]:
    """出段行收口：job metrics 回填 + 档案模式登记表 IN 回填 + 内部键弹出。

    metrics/name/engine 不参与排序过滤——只为出段行（分页窗口/anchor 时间线）
    读 extracted.json 与登记表（一次 IN 查询禁 N+1；身份模式行已带三元组
    不进查询集）。出段过 attribution._json_finite（NaN/Inf → null，aggregate
    同款纪律）。
    """
    from app.report.attribution import _json_finite
    from app.report.sources import _is_missing_table_error, _load_json_dict

    pending_stems = sorted({r["strategy_id"] for r in rows
                            if r["source"] == "job"
                            and r["strategy_uuid"] is None and r["strategy_id"]})
    registry: dict[str, dict] = {}
    if pending_stems:
        marks = ",".join("?" for _ in pending_stems)
        try:
            with _batch_db(db_config_dict) as db:
                for reg in db.fetchall(
                        "SELECT id, ref_id, name, engine FROM strategies"
                        " WHERE ref_type = 'workspace_file'"
                        f" AND ref_id IN ({marks})", tuple(pending_stems)):
                    registry[str(reg["ref_id"])] = dict(reg)
        except Exception as exc:  # noqa: BLE001 —— 定向收敛，未命中原样重抛
            if not _is_missing_table_error(exc):
                raise
            logger.warning("strategies 登记表缺失，运行史名称/引擎回填降级")

    for row in rows:
        if row["source"] == "job":
            job_dir = row.pop("_job_dir", None)
            summary = {}
            if job_dir is not None:
                extracted = _load_json_dict(job_dir / "extracted.json") or {}
                candidate = extracted.get("summary")
                if isinstance(candidate, dict):
                    summary = candidate
            row["metrics"] = _summary_metrics(summary)
            reg = registry.get(row["strategy_id"] or "")
            if reg and row["strategy_uuid"] is None:
                row["strategy_uuid"] = str(reg["id"])
                if reg.get("name"):
                    row["name"] = reg["name"]
                row["engine"] = reg.get("engine") or None
        else:
            row.pop("_job_dir", None)
    return [_json_finite(r) for r in rows]


# ---------------------------------------------------------------------------
# 参数解析
# ---------------------------------------------------------------------------

def _parse_status_filter(raw) -> set[str] | None:
    """status 参数 → 归一词集合（多值逗号分隔、大小写不敏感）；空 → None。"""
    if raw is None:
        return None
    if isinstance(raw, (list, tuple)):
        tokens = [str(t) for t in raw]
    else:
        tokens = str(raw).split(",")
    tokens = [t.strip().lower() for t in tokens if str(t).strip()]
    if not tokens:
        return None
    invalid = sorted({t for t in tokens if t not in RUN_STATUSES})
    if invalid:
        allowed = ", ".join(RUN_STATUSES)
        raise ValueError(f"status must be one of: {allowed}")
    return set(tokens)


def _parse_anchor(raw) -> tuple[str, str] | None:
    """anchor=<source:id> → (source, id)；source 仅收 job|batch；畸形 → ValueError。"""
    text = str(raw or "").strip()
    if not text:
        return None
    source, separator, run_id = text.partition(":")
    source = source.strip()
    run_id = run_id.strip()
    if not separator or source not in ("job", "batch") or not run_id:
        raise ValueError("anchor must be '<job|batch>:<id>'")
    return source, run_id


# ---------------------------------------------------------------------------
# 聚合入口
# ---------------------------------------------------------------------------

def list_unified_runs(params: dict,
                      db_config_dict: dict | None = None) -> dict:
    """统一运行史聚合。返回 {runs, total, limit, offset[, meta][, prev/next]}。

    params 键（全部可缺省）：strategy_id（三形，见 resolve_strategy_identity）、
    status（归一词，多值逗号）、limit（钳 1..500 缺省 50）、offset（钳 ≥0）、
    anchor（"<source:id>"，邻居模式）。db_config_dict 透传供无 Flask 上下文
    线程使用（aggregate 同款）。

    两源内存合并 → epoch 降序 + id tie-break → status 过滤 → 分页。
    strategy_id 提供时结果必带 meta（解析不到 → strategy=null，不 404）；
    anchor 模式 runs=全序列（不分页）+ anchor_found/prev/next（时间向前：
    prev=更旧、next=更新；anchor_found=false 区分「不在时间线」与真边界，
    此时 prev/next 皆 null）。``near>0`` 仅裁剪 runs 为 anchor 前后窗口，
    ``total`` 仍为完整时间线计数。
    """
    params = params if isinstance(params, dict) else {}
    strategy_id = str(params.get("strategy_id") or "").strip()
    status_filter = _parse_status_filter(params.get("status"))
    try:
        limit = int(params.get("limit", _DEFAULT_LIMIT))
    except (TypeError, ValueError):
        limit = _DEFAULT_LIMIT
    limit = max(1, min(limit, _MAX_LIMIT))
    try:
        offset = int(params.get("offset", 0))
    except (TypeError, ValueError):
        offset = 0
    offset = max(0, offset)
    anchor = _parse_anchor(params.get("anchor"))
    try:
        near = int(params.get("near", 0) or 0)
    except (TypeError, ValueError):
        near = 0
    near = max(0, min(near, _MAX_ANCHOR_NEAR))

    identity = (resolve_strategy_identity(strategy_id, db_config_dict)
                if strategy_id else None)
    if strategy_id and identity is None:
        # 解析不到 → 空列表 + meta.strategy=null（不 404，§5.1 任务钉死）：
        # 两源都不扫（扫了也无法归属该策略）
        result = {"runs": [], "total": 0, "limit": limit, "offset": offset,
                  "meta": {"strategy": None}}
        if anchor is not None:
            # 空时间线 → anchor 必然不在其中（非真边界，防 UI 谎报首条）
            result["anchor_found"] = False
            result["prev"] = None
            result["next"] = None
        return result

    rows = [_batch_row(r) for r in _fetch_batch_rows(db_config_dict)]
    entries = _scan_job_entries(db_config_dict)
    if identity is not None:
        # 两源匹配集：batch 侧按 strategy_id 原词（语料 id / 工作台 stem，
        # 含改名旧 stem）；job 侧按别名集（runs_index 存的是执行期 stem）
        match_ids = set(identity["aliases"]) | {identity["registry_uuid"]}
        rows = [r for r in rows if str(r["strategy_id"]) in match_ids]
        entries = [e for e in entries if e["strategy_id"] in identity["aliases"]]
        # 命中行皆属该策略——batch 行同步回填登记表三元组（登记表为名单点
        # 真源：改名旧 stem 的历史行也拿到当前 name/engine/uuid）
        for r in rows:
            r["strategy_uuid"] = identity["registry_uuid"]
            r["name"] = identity["name"]
            r["engine"] = identity["engine"]
    rows.extend(_job_row(e, identity) for e in entries)

    if status_filter is not None:
        rows = [r for r in rows if r["status"] in status_filter]

    # epoch 降序 + id tie-break（无时间戳行沉底再按 id）——禁裸字符串排序：
    # 同一时刻不同时区表示（+08:00 vs Z）字符串不可比，仅 epoch 可比
    rows.sort(key=lambda r: (r["created_at"] is not None,
                             r["created_at"] if r["created_at"] is not None
                             else 0.0,
                             str(r["id"])),
              reverse=True)
    total = len(rows)

    result: dict = {"limit": limit, "offset": offset, "total": total}
    if anchor is not None:
        source, run_id = anchor
        timeline = _finalize_rows(rows, db_config_dict)
        index = next((i for i, r in enumerate(timeline)
                      if r["source"] == source and r["id"] == run_id), None)
        if near > 0 and index is not None:
            result["runs"] = timeline[max(0, index - near):index + near + 1]
        elif near > 0:
            result["runs"] = []
        else:
            result["runs"] = timeline
        result["anchor_found"] = index is not None
        # 时间向前语义：列表新→旧——prev=更旧一次（i+1）、next=更新一次（i-1）；
        # 真边界（头/尾命中）侧邻居 null；不在时间线（anchor_found=false）
        # 两侧皆 null——两态由 anchor_found 区分（审②F3：防 UI 把已清理
        # 索引的旧 run 谎报「已是首条」）
        result["prev"] = (timeline[index + 1]
                          if index is not None and index + 1 < len(timeline)
                          else None)
        result["next"] = (timeline[index - 1]
                          if index is not None and index > 0 else None)
    else:
        result["runs"] = _finalize_rows(rows[offset:offset + limit],
                                        db_config_dict)

    if strategy_id:
        result["meta"] = {
            "strategy": ({"id": identity["registry_uuid"],
                          "name": identity["name"],
                          "engine": identity["engine"]}
                         if identity else None),
        }
    return result
