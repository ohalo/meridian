# -*- coding: utf-8 -*-
"""报告库三源聚合（计划 D T4）。

``list_reports(params)`` 纯聚合层——**不 import flask**：DB 连接走
sources._db_kwargs 三级解析（显式 config_dict → Flask ctx → env 兜底），
无上下文测试可直跑。三源口径：

- batch：``batch_runs`` status ∈ (success, no_trade) 按 run 行；名称沿用
  batch/service 双源 LEFT JOIN 回退链（COALESCE(语料名, 登记名,
  strategy_id)）；指标胶囊 = 行数字列 total_return/sharpe（行值优先，
  对齐 sources._resolve_batch 口径，不读 summary 不重算）；created_at =
  finished_at || started_at。
- job：runs_index 条目 status=FINISHED（索引 status 缺失/过期时 status.json
  兜底，list_strategy_jobs 同式）；**排除 job_id ∈ batch_runs 全集**
  （§5.0 存量双计 bug 修复：batch 链 run 的索引条目是文件侧影子，已由
  batch 源按 run 行计入——unified_runs.batch_run_job_ids 共用 helper）；
  策略名 = 统一登记表反查（ref_type=workspace_file, ref_id=strategy_id），
  无名回退 strategy_id/job_id；指标胶囊 = job 目录 extracted.json summary
  的 total_returns（复数键归一 total_return）/sharpe；created_at =
  index.created_at || job_meta.created_at。
- paper：``paper_accounts`` status ∈ (running, paused)；名称 = 账户名；
  指标胶囊 = 最新 paper_equity 行 return_pct；策略名 = 登记表反查
  （id=strategy_uuid），无名回退 strategy_uuid || strategy_id；
  created_at = 账户创建时间。

统一条目 schema::

    {report_key: f"{source}:{id}", source, id, name, strategy_name,
     status, metrics: dict(值可为 None), period: [start, end],
     benchmark, created_at}

三源各自读取后内存合并（数据量小），created_at 倒序（tie-break
report_key 倒序）→ source 过滤 → q 对 name/strategy_name 大小写不敏感
子串（LIKE %q% 等价、通配符不解释）→ limit/offset 分页。limit 钳制
1..MAX_LIMIT（缺省 DEFAULT_LIMIT），offset 负数钳 0；offset 超 total →
空 items、total 原值。未知 source → ([], 0)（API 层先拦 400）。单源库
表缺失（旧库该功能未启动）→ 该源空、其它源正常（sources.
_is_missing_table_error 定向收敛）；其它异常原样重抛（不吞真错误）。
出条目过 attribution._json_finite（值可 null，绝不 NaN/Inf 出段）。
"""
from __future__ import annotations

import logging
from pathlib import Path

from app.report.attribution import _json_finite
from app.report.sources import (_db_kwargs, _is_missing_table_error,
                                _load_json_dict, VALID_SOURCES)

logger = logging.getLogger(__name__)

#: limit 缺省/上限（API 层回显钳制值同用这两常量）
DEFAULT_LIMIT = 20
MAX_LIMIT = 100

#: batch 计入状态（failed/running 等不进报告库——报告语义只收有产物 run）
_BATCH_STATUSES = ("success", "no_trade")
#: paper 计入状态（app.paper.service._STATUSES 同值域）
_PAPER_STATUSES = ("running", "paused")
#: job 计入状态（工作台任务完成态）
_JOB_FINISHED = "FINISHED"

# batch/service.py _RUNS_JOIN_SQL / _RUN_NAME_SQL 同式：双源 LEFT JOIN
# （语料 batch_strategies + 工作台 strategies 登记）+ 名称回退链，
# workspace run 无语料行也可见。
_RUNS_JOIN_SQL = """
    FROM batch_runs r
    LEFT JOIN batch_strategies s ON s.id = r.strategy_id
    LEFT JOIN strategies ws ON ws.ref_type = 'workspace_file'
        AND ws.ref_id = r.strategy_id"""
_RUN_NAME_SQL = "COALESCE(s.name, ws.name, r.strategy_id)"


def list_reports(params: dict,
                 db_config_dict: dict | None = None) -> tuple[list[dict], int]:
    """三源聚合列表。返回 (page_items, total)——total 为过滤后总条数。

    params 键（全部可缺省）：source（batch/job/paper，空=全部，未知→空集）、
    q（名称子串，空串/None=不过滤）、limit（钳 1..MAX_LIMIT）、offset（钳 ≥0）。
    db_config_dict 透传供无 Flask 上下文线程使用（sources 同式）。
    """
    params = params if isinstance(params, dict) else {}
    source = params.get("source")
    source = str(source).strip() if source is not None else ""
    q = str(params.get("q") or "").strip()
    limit = _clamp_limit(params.get("limit"))
    offset = _clamp_offset(params.get("offset"))
    if source and source not in VALID_SOURCES:
        return [], 0

    items: list[dict] = []
    if not source or source == "batch":
        items.extend(_collect_batch(db_config_dict))
    if not source or source == "job":
        items.extend(_collect_job(db_config_dict))
    if not source or source == "paper":
        items.extend(_collect_paper(db_config_dict))
    _fill_registry_names(items, db_config_dict)

    items.sort(key=lambda i: (str(i.get("created_at") or ""),
                              str(i.get("report_key") or "")), reverse=True)
    if source:
        items = [i for i in items if i["source"] == source]
    if q:
        items = [i for i in items if _matches_q(i, q)]
    total = len(items)
    return _json_finite(items[offset:offset + limit]), total


def _clamp_limit(value) -> int:
    try:
        limit = int(value)
    except (TypeError, ValueError):
        limit = DEFAULT_LIMIT
    return max(1, min(limit, MAX_LIMIT))


def _clamp_offset(value) -> int:
    try:
        offset = int(value)
    except (TypeError, ValueError):
        offset = 0
    return max(0, offset)


def _matches_q(item: dict, q: str) -> bool:
    """q 对 name/strategy_name 大小写不敏感子串（LIKE %q% 等价语义）。"""
    needle = q.lower()
    for field in ("name", "strategy_name"):
        value = item.get(field)
        if isinstance(value, str) and needle in value.lower():
            return True
    return False


# ---------------------------------------------------------------------------
# batch：batch_runs 行（success/no_trade），名称双源 JOIN 回退链
# ---------------------------------------------------------------------------

def _collect_batch(db_config_dict: dict | None) -> list[dict]:
    from app.batch.db import get_batch_db_path
    from app.database import get_db_connection
    sql = f"""
        SELECT r.id, r.strategy_id, r.status, r.start_date, r.end_date,
               r.benchmark, r.total_return, r.sharpe,
               r.started_at, r.finished_at,
               {_RUN_NAME_SQL} AS name
        {_RUNS_JOIN_SQL}
        WHERE r.status IN (?, ?)
        ORDER BY r.finished_at DESC, r.id DESC"""
    try:
        with get_db_connection(
                **_db_kwargs(db_config_dict, "batch", get_batch_db_path)) as db:
            rows = db.fetchall(sql, _BATCH_STATUSES)
    except Exception as exc:  # noqa: BLE001 —— 定向收敛，未命中原样重抛
        if _is_missing_table_error(exc):
            logger.warning("batch 库未初始化（缺表），报告库 batch 源置空")
            return []
        raise
    items: list[dict] = []
    for row in rows or []:
        row = dict(row)
        run_id = str(row.get("id"))
        name = row.get("name") or run_id
        items.append({
            "report_key": f"batch:{run_id}",
            "source": "batch",
            "id": run_id,
            "name": name,
            "strategy_name": row.get("name") or row.get("strategy_id"),
            "status": row.get("status"),
            # 行数字列 = sources._resolve_batch 行值优先口径（勿重算）
            "metrics": {"total_return": row.get("total_return"),
                        "sharpe": row.get("sharpe")},
            "period": [row.get("start_date"), row.get("end_date")],
            "benchmark": row.get("benchmark"),
            "created_at": row.get("finished_at") or row.get("started_at"),
        })
    return items


# ---------------------------------------------------------------------------
# job：runs_index FINISHED 条目 + job_meta / extracted summary
# ---------------------------------------------------------------------------

def _collect_job(db_config_dict: dict | None) -> list[dict]:
    from app.backtest.services.runner import (VALID_JOB_STATUSES,
                                              _storage_dirs, read_status)
    # 去重 helper 与统一运行史端点共用（unified_runs.py，§5.1 头号命题）：
    # batch 链 run 的 runs_index 条目不在 job 源重复计入
    from app.backtest.unified_runs import batch_run_job_ids
    try:
        index_dir = _storage_dirs()["runs_index"]
    except ValueError:
        # 存储根未配置（_base_dir 部署错配）→ job 源置空不炸整页
        logger.warning("回测存储根目录未配置，报告库 job 源置空")
        return []
    batch_job_ids = batch_run_job_ids(db_config_dict)
    items: list[dict] = []
    for index_path in sorted(index_dir.glob("*.json")):
        payload = _load_json_dict(index_path)
        if not payload:
            continue
        job_id = str(payload.get("job_id") or index_path.stem)
        # 双计修复（§5.0 存量 bug）：job_id ∈ batch_runs = 该物理 run 已由
        # batch 源以 batch:<run_id> 计入——弃文件侧，同一 run 只出一条
        if job_id in batch_job_ids:
            continue
        job_dir_raw = payload.get("job_dir")
        job_dir = (Path(str(job_dir_raw))
                   if isinstance(job_dir_raw, str) and job_dir_raw.strip()
                   else None)
        status = payload.get("status")
        if status not in VALID_JOB_STATUSES:
            # 索引 status 缺失/过期 → status.json 兜底（list_strategy_jobs 同式）
            status = None
            if job_dir is not None and job_dir.is_dir():
                try:
                    status = read_status(job_dir).get("status")
                except (FileNotFoundError, OSError, ValueError):
                    pass
        if status != _JOB_FINISHED:
            continue
        meta = _load_json_dict(job_dir / "job_meta.json") if job_dir else None
        meta = meta if isinstance(meta, dict) else {}
        params_payload = payload.get("params")
        params = params_payload if isinstance(params_payload, dict) else {}
        strategy_id = payload.get("strategy_id") or meta.get("strategy_id")
        summary = {}
        if job_dir is not None:
            extracted = _load_json_dict(job_dir / "extracted.json")
            candidate = (extracted or {}).get("summary")
            if isinstance(candidate, dict):
                summary = candidate
        # rqalpha 提取键为复数 total_returns → 统一胶囊键 total_return
        total_return = summary.get("total_return")
        if total_return is None:
            total_return = summary.get("total_returns")
        items.append({
            "report_key": f"job:{job_id}",
            "source": "job",
            "id": job_id,
            "name": None,  # 登记表反查后回填（strategy_name || job_id）
            "strategy_name": strategy_id,  # 临时值，登记名优先回填
            "status": status,
            "metrics": {"total_return": total_return,
                        "sharpe": summary.get("sharpe")},
            "period": [params.get("start_date") or meta.get("start_date"),
                       params.get("end_date") or meta.get("end_date")],
            "benchmark": params.get("benchmark") or meta.get("benchmark"),
            "created_at": payload.get("created_at") or meta.get("created_at"),
            "_registry_kind": "workspace",
            "_registry_ref": strategy_id,
        })
    return items


# ---------------------------------------------------------------------------
# paper：running/paused 账户 + 最新 equity 行 return_pct
# ---------------------------------------------------------------------------

#: 单查询取各账户最新 equity 行（sqlite/mariadb 通用写法）
_PAPER_LATEST_EQUITY_SQL = """
    SELECT e.account_id, e.return_pct
    FROM paper_equity e
    JOIN (SELECT account_id, MAX(trade_date) AS md
          FROM paper_equity GROUP BY account_id) m
      ON m.account_id = e.account_id AND m.md = e.trade_date"""


def _collect_paper(db_config_dict: dict | None) -> list[dict]:
    from app.database import get_db_connection
    from app.paper.db import get_paper_db_path
    sql = """
        SELECT id, name, strategy_id, strategy_uuid, status,
               start_date, last_trade_date, benchmark, created_at
        FROM paper_accounts
        WHERE status IN (?, ?)
        ORDER BY created_at DESC, id DESC"""
    try:
        with get_db_connection(
                **_db_kwargs(db_config_dict, "paper", get_paper_db_path)) as db:
            rows = db.fetchall(sql, _PAPER_STATUSES)
            latest = {str(r["account_id"]): r.get("return_pct")
                      for r in db.fetchall(_PAPER_LATEST_EQUITY_SQL) or []}
    except Exception as exc:  # noqa: BLE001 —— 定向收敛，未命中原样重抛
        if _is_missing_table_error(exc):
            logger.warning("paper 库未初始化（缺表），报告库 paper 源置空")
            return []
        raise
    items: list[dict] = []
    for row in rows or []:
        row = dict(row)
        account_id = str(row.get("id"))
        items.append({
            "report_key": f"paper:{account_id}",
            "source": "paper",
            "id": account_id,
            "name": row.get("name") or account_id,
            # 临时值（登记名优先回填）：uuid → strategy_id 回退
            "strategy_name": row.get("strategy_uuid") or row.get("strategy_id"),
            "status": row.get("status"),
            "metrics": {"return_pct": latest.get(account_id)},
            "period": [row.get("start_date"), row.get("last_trade_date")],
            "benchmark": row.get("benchmark"),
            "created_at": row.get("created_at"),
            "_registry_kind": "uuid",
            "_registry_ref": row.get("strategy_uuid"),
        })
    return items


# ---------------------------------------------------------------------------
# 策略名登记反查（batch 库 strategies 表；job=workspace ref / paper=uuid）
# ---------------------------------------------------------------------------

def _fill_registry_names(items: list[dict],
                         db_config_dict: dict | None) -> None:
    """登记表名回填 strategy_name（命中才覆盖），job 顺带回填 name。

    单连接双查询（workspace_file ref_id IN / id IN）；表缺失（旧库）→
    空 map 降级（名称回退链保持临时值）；内部 _registry_* 键弹出不出参。
    """
    refs = {"workspace": set(), "uuid": set()}
    for item in items:
        kind = item.get("_registry_kind")
        ref = item.get("_registry_ref")
        if kind in refs and ref:
            refs[kind].add(str(ref))
    by_kind = {"workspace": {}, "uuid": {}}
    if refs["workspace"] or refs["uuid"]:
        from app.batch.db import get_batch_db_path
        from app.database import get_db_connection
        try:
            with get_db_connection(
                    **_db_kwargs(db_config_dict, "batch",
                                 get_batch_db_path)) as db:
                if refs["workspace"]:
                    ids = sorted(refs["workspace"])
                    marks = ",".join("?" for _ in ids)
                    for row in db.fetchall(
                            "SELECT ref_id, name FROM strategies"
                            " WHERE ref_type = 'workspace_file'"
                            f" AND ref_id IN ({marks})", tuple(ids)):
                        by_kind["workspace"][str(row["ref_id"])] = row["name"]
                if refs["uuid"]:
                    uuids = sorted(refs["uuid"])
                    marks = ",".join("?" for _ in uuids)
                    for row in db.fetchall(
                            "SELECT id, name FROM strategies"
                            f" WHERE id IN ({marks})", tuple(uuids)):
                        by_kind["uuid"][str(row["id"])] = row["name"]
        except Exception as exc:  # noqa: BLE001 —— 定向收敛，未命中原样重抛
            if _is_missing_table_error(exc):
                logger.warning("strategies 登记表缺失，策略名反查降级")
            else:
                raise
    for item in items:
        kind = item.pop("_registry_kind", None)
        ref = item.pop("_registry_ref", None)
        if kind in by_kind and ref:
            name = by_kind[kind].get(str(ref))
            if name:
                item["strategy_name"] = name
        if item["source"] == "job" and not item.get("name"):
            item["name"] = item.get("strategy_name") or item["id"]