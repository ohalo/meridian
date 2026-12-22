# -*- coding: utf-8 -*-
"""三源统一报告 payload 解析层（计划 C T4）。

resolve_report_payload(source, obj_id, db_config_dict=None) 把三种产物归一：
- batch：batch_runs 行 + run_dir/extracted.json（T2/T3 起含 positions 键）
- job  ：runs_index/locate_job_dir + job 目录 extracted.json / job_meta.json
- paper：paper_accounts / paper_equity / paper_trades / paper_positions_daily

统一契约（T5-T8 归因与 T9 报告 tab 消费）::

    {
      "metrics": dict,        # 数值指标摊平（键=指标名，值=数值）
      "equity": {"dates": [], "nav": [], "benchmark_nav": []},
      "trades": list,         # 成交行原样（键随源，前端 adapter pick 消费）
      "positions": list,      # 统一口径 {date, security, weight, market_value?}
      "target_positions": [], # 本期恒空（目标持仓为后续任务）
      "period": [start, end],
      "benchmark": str,       # 无基准 = ""
      "strategy_uuid": str | None,  # 统一策略登记表 id（T6 补登记键）：
                                    # batch=run 行 strategy_id 反查登记表
                                    # （语料登记优先、工作台 stem 兜底）；
                                    # job=job_meta.strategy_id → workspace_file；
                                    # paper=账户去规范化 uuid 存在性校验，空则
                                    # 工作台 stem 反查。查不到 → None（禁造）。
      "capabilities": {"positions": bool, "target_positions": False},
    }

口径核对（frontend/src/api/report.js adapter + components/RunReport.vue，
2026-12-17 逐行核对）：
- metrics 摊平 = adapter 现口径「typeof value === number」：job/paper 分别
  取 summary / 最新 paper_equity 行的数字条目；batch 为数字 summary 条目被
  batch_runs 行清洗数字列覆盖（行值优先，对齐前端 KPI 用行字段的现口径）。
- equity：batch/job 原样透传 extracted.equity 三列（rqalpha nav/benchmark_nav
  本身即单位净值口径）；paper —— nav=paper_equity.total_value 原值（adapter
  不做归一，KPI 直取最新行）；benchmark_nav=benchmark_close 归一到基期 1.0，
  公式复刻 RunReport.vue drawNav：除以首个有限非零值，None/非有限 → None。
- benchmark：batch = run 行 benchmark || summary.benchmark || ""（前端
  benchCode 同式）；job = summary.benchmark || job_meta.benchmark || ""；
  paper = paper_accounts.benchmark（可空列）或 ""。
- positions：batch = extracted.positions（[{date, security, market_value,
  weight}]）；job 恒 []（extractor 不产 positions）；paper =
  paper_positions_daily 行映射 {date←trade_date, security←order_book_id,
  weight, market_value←value}（daily 表无 market_value 列）。

降级：extracted.json 缺失/坏 JSON → 对应键降级（metrics 并入空、
equity/trades/positions 空），不抛；仅未知 source / 记录不存在抛
LookupError。paper 缺 paper_positions_daily 表（引入该表后未重启的旧库，
建表在 create_app 的 init_paper_database）→ 定向收敛 LookupError
（sqlite/mariadb 两方言判定见 _is_missing_table_error，非定向错误原样
重抛——审查裁决「不留裸 500」）。DB 访问走 get_db_connection，SQL 仅用
mariadb/sqlite 通用写法；db_config_dict 透传供无 Flask 上下文线程使用
（paper 模块既有模式），sqlite 部署无上下文且未显式传 config 时按 env
推导路径兜底，DB_TYPE 非 sqlite 则要求显式传入。
"""
from __future__ import annotations

import json
import logging
import math
import os
from pathlib import Path

logger = logging.getLogger(__name__)

VALID_SOURCES = ("batch", "job", "paper")


def resolve_report_payload(source: str, obj_id: str,
                           db_config_dict: dict | None = None) -> dict:
    """按 source 解析统一报告 payload。记录不存在/未知源 → LookupError。"""
    if source == "batch":
        return _resolve_batch(str(obj_id), db_config_dict)
    if source == "job":
        return _resolve_job(str(obj_id), db_config_dict)
    if source == "paper":
        return _resolve_paper(str(obj_id), db_config_dict)
    raise LookupError(f"未知报告源: {source}")


# ---------------------------------------------------------------------------
# 统一策略登记表 uuid 反查（T6 补登记键；batch/job/paper 三源共用）
# ---------------------------------------------------------------------------

def resolve_registry_uuid(db, *, ref_id: str | None = None,
                          ref_types: tuple[str, ...] = ("batch_strategy",
                                                        "workspace_file"),
                          uuid: str | None = None) -> str | None:
    """统一策略登记表（strategies）uuid 反查；查不到 → None（禁造）。

    两种输入形态（UNIQUE(ref_type, ref_id) 保证每键至多一行）：
    - ``uuid=``：按主键直查——paper 账户去规范化 strategy_uuid 的存在性
      校验（run_card._collect_paper 同式）；
    - ``ref_id=`` + ``ref_types``：按登记键反查。多 ref_type 同时命中
      （病态同 id）时取 ref_types 靠前者——与 BatchService._RUN_NAME_SQL
      语料优先同序。单条 SQL（IN + 全量取回 Python 侧定序），无 N+1。

    登记表缺失（未跑 init_registry 的旧库）→ None（降级不抛，
    _is_missing_table_error 两方言判定）；其它 DB 错误原样上抛，
    best-effort 语义由调用方 _batch_registry_lookup 收口。
    """
    if uuid:
        sql = "SELECT id FROM strategies WHERE id = ?"
        params: tuple = (str(uuid),)
    else:
        ref_id = str(ref_id or "").strip()
        if not ref_id or not ref_types:
            return None
        marks = ",".join("?" for _ in ref_types)
        sql = (f"SELECT ref_type, id FROM strategies"
               f" WHERE ref_id = ? AND ref_type IN ({marks})")
        params = (ref_id, *ref_types)
    try:
        rows = db.fetchall(sql, params)
    except Exception as exc:  # noqa: BLE001 —— 定向收敛，未命中原样重抛
        if _is_missing_table_error(exc):
            return None
        raise
    if uuid:
        return str(rows[0]["id"]) if rows else None
    for ref_type in ref_types:
        for row in rows:
            if row["ref_type"] == ref_type:
                return str(row["id"])
    return None


def _batch_registry_lookup(fetch, db_config_dict: dict | None):
    """开 batch 库执行 ``fetch(db)`` → uuid；登记表不可用一律 None。

    best-effort 补键纪律：登记表是报告 payload 的辅助源——库不可用
    （mariadb 无上下文 RuntimeError）/登记表缺失/未命中都收敛 None，
    绝不让辅助键异常击穿主 payload（job 解析原为零 DB 依赖，不因此
    引入新 500 面）。异常必留日志（logger.exception），不静默。
    """
    try:
        from app.batch.db import get_batch_db_path
        from app.database import get_db_connection
        with get_db_connection(
                **_db_kwargs(db_config_dict, "batch", get_batch_db_path)) as db:
            return fetch(db)
    except Exception:  # noqa: BLE001 —— best-effort：任何登记表异常降级 null
        logger.exception("strategy registry lookup failed（strategy_uuid 降级 null）")
        return None


def job_strategy_uuid(job_dir, db_config_dict: dict | None = None) -> str | None:
    """job 目录 → 登记表 uuid（job_meta.strategy_id → workspace_file 反查）。

    job_meta 缺失/无 strategy_id/未登记/登记表库不可用 → None（不抛）。
    backtest_api /jobs/<id>/result 与 sources._resolve_job 共用。
    """
    meta = _load_json_dict(Path(str(job_dir)) / "job_meta.json") or {}
    return _job_strategy_uuid(meta, db_config_dict)


def _job_strategy_uuid(meta: dict, db_config_dict: dict | None) -> str | None:
    strategy_id = str((meta or {}).get("strategy_id") or "").strip()
    if not strategy_id:
        return None
    return _batch_registry_lookup(
        lambda db: resolve_registry_uuid(db, ref_id=strategy_id,
                                         ref_types=("workspace_file",)),
        db_config_dict)


def _paper_strategy_uuid(acct: dict, db_config_dict: dict | None) -> str | None:
    """paper 账户 → 登记表 uuid：去规范化 strategy_uuid 校验，空则 stem 兜底。

    - strategy_uuid 非空：按主键校验存在性（登记行已删 → None，不透传
      悬空 uuid——前端拿它调 /api/strategies/<uuid> 只会 404）；
    - strategy_uuid 空（旧账户，backfill 未及/未命中）：strategy_id
      （工作台 stem）按 workspace_file 反查——与 _backfill_paper_strategy_uuid
      迁移同式解析，非造数。
    """
    stored = str(acct.get("strategy_uuid") or "").strip()
    stem = str(acct.get("strategy_id") or "").strip()
    if stored:
        return _batch_registry_lookup(
            lambda db: stored if resolve_registry_uuid(db, uuid=stored) else None,
            db_config_dict)
    if not stem:
        return None
    return _batch_registry_lookup(
        lambda db: resolve_registry_uuid(db, ref_id=stem,
                                         ref_types=("workspace_file",)),
        db_config_dict)


# ---------------------------------------------------------------------------
# 通用小件
# ---------------------------------------------------------------------------

def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _numeric_entries(row: dict | None) -> dict:
    """数字条目摊平（前端 adapter typeof number 过滤同式）。"""
    return {k: v for k, v in (row or {}).items() if _is_number(v)}


def _empty_equity() -> dict:
    return {"dates": [], "nav": [], "benchmark_nav": []}


def _load_json_dict(path: Path) -> dict | None:
    """读 JSON 对象文件；缺失/坏 JSON/非 dict → None（降级信号）。"""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _equity_from_extracted(payload: dict | None) -> dict:
    eq = (payload or {}).get("equity")
    if not isinstance(eq, dict):
        return _empty_equity()
    return {"dates": eq.get("dates") or [],
            "nav": eq.get("nav") or [],
            "benchmark_nav": eq.get("benchmark_nav") or []}


def _list_or_empty(value) -> list:
    return value if isinstance(value, list) else []


def _capabilities(positions: list) -> dict:
    return {"positions": bool(positions), "target_positions": False}


def _db_kwargs(db_config_dict: dict | None, db_name: str,
               sqlite_path_getter) -> dict:
    """连接参数三级解析：显式 config_dict → Flask 上下文 db_name → env 兜底。

    env 兜底仅限 sqlite 部署（与 paper.db._backfill_paper_strategy_uuid 的
    无上下文分支同式）；mariadb 部署在无上下文处必须显式传 config_dict
    （paper_db_config_dict 模式），否则报错而非静默开错库。
    """
    if db_config_dict:
        return {"config_dict": db_config_dict}
    from flask import has_app_context
    if has_app_context():
        return {"db_name": db_name}
    db_type = str(os.environ.get("DB_TYPE", "sqlite") or "sqlite").strip().lower()
    if db_type != "sqlite":
        raise RuntimeError(
            f"无 Flask 上下文且 DB_TYPE={db_type}：需显式传 db_config_dict"
            "（DatabaseConfig.from_flask_config(...).to_dict() 序列化传递）")
    return {"config_dict": {"db_type": "sqlite",
                            "sqlite_path": str(sqlite_path_getter())}}


# ---------------------------------------------------------------------------
# batch：batch_runs 行 + run_dir/extracted.json
# ---------------------------------------------------------------------------

def _resolve_batch(run_id: str, db_config_dict: dict | None) -> dict:
    from app.batch.db import get_batch_db_path
    from app.database import get_db_connection
    with get_db_connection(
            **_db_kwargs(db_config_dict, "batch", get_batch_db_path)) as db:
        try:
            row = db.fetchone("SELECT * FROM batch_runs WHERE id = ?", (run_id,))
        except Exception as exc:  # noqa: BLE001 —— 定向收敛，未命中原样重抛
            # 旧库/未初始化库缺主表时按「记录不可解析」处理，避免报告页出现
            # job/paper 没有的裸 500；非缺表错误仍交给 API 层作为真实 500。
            if _is_missing_table_error(exc):
                raise LookupError(
                    "batch 库未初始化（缺 batch_runs 表）") from exc
            raise
        if not row:
            raise LookupError(f"batch run 不存在: {run_id}")
        # T6 补登记键：run 行 strategy_id 反查登记表（同连接一次查询，
        # 语料登记优先/工作台 stem 兜底——batch_runs.strategy_id 双源语义
        # 与 BatchService._RUNS_JOIN_SQL 一致）
        strategy_uuid = resolve_registry_uuid(db, ref_id=row.get("strategy_id"))
    row = dict(row)
    run_dir = str(row.get("run_dir") or "").strip()
    extracted = _load_json_dict(Path(run_dir) / "extracted.json") if run_dir else None
    summary = (extracted or {}).get("summary")
    if not isinstance(summary, dict):
        summary = {}
    # 行清洗数字列覆盖 summary 同名键（前端 KPI 以行字段为准）
    metrics = {**_numeric_entries(summary), **_numeric_entries(row)}
    equity = _equity_from_extracted(extracted)
    trades = _list_or_empty((extracted or {}).get("trades"))
    positions = _list_or_empty((extracted or {}).get("positions"))
    benchmark = str(row.get("benchmark") or summary.get("benchmark") or "")
    start = row.get("start_date")
    end = row.get("end_date")
    if not start or not end:
        dates = equity["dates"]
        start = start or (dates[0] if dates else None)
        end = end or (dates[-1] if dates else None)
    return {"metrics": metrics, "equity": equity, "trades": trades,
            "positions": positions, "target_positions": [],
            "period": [start, end], "benchmark": benchmark,
            "strategy_uuid": strategy_uuid,
            "capabilities": _capabilities(positions)}


# ---------------------------------------------------------------------------
# job：runs_index + job 目录 extracted.json / job_meta.json
# ---------------------------------------------------------------------------

def _resolve_job(job_id: str, db_config_dict: dict | None = None) -> dict:
    # locate_job_dir：索引命中或日期桶扫描；非法 id/找不到 → None。
    # _storage_dirs 在无 Flask 上下文时按 BACKTEST_BASE_DIR env 兜底；
    # BASE_DIR 整体缺失/相对路径属部署错配（_base_dir 抛 ValueError），
    # 收敛为 LookupError（审查 I-1：解析层「取不到记录」单一契约）。
    from app.backtest.services.runner import locate_job_dir
    try:
        job_dir = locate_job_dir(job_id)
    except ValueError as exc:
        raise LookupError(
            f"回测 job 不可解析（存储根目录未配置）: {job_id}") from exc
    if job_dir is None:
        raise LookupError(f"回测 job 不存在: {job_id}")
    extracted = _load_json_dict(job_dir / "extracted.json")
    summary = (extracted or {}).get("summary")
    if not isinstance(summary, dict):
        summary = {}
    meta = _load_json_dict(job_dir / "job_meta.json") or {}
    metrics = _numeric_entries(summary)
    equity = _equity_from_extracted(extracted)
    trades = _list_or_empty((extracted or {}).get("trades"))
    # 工作台 extractor 不产 positions（恒 []）；未来若有产物自动生效
    positions = _list_or_empty((extracted or {}).get("positions"))
    benchmark = str(summary.get("benchmark") or meta.get("benchmark") or "")
    start = summary.get("start_date")
    end = summary.get("end_date")
    if not start or not end:
        dates = equity["dates"]
        start = start or (dates[0] if dates else None)
        end = end or (dates[-1] if dates else None)
    if not start or not end:
        start = start or meta.get("start_date")
        end = end or meta.get("end_date")
    # T6 补登记键：job_meta.strategy_id（=workspace stem）→ 登记表反查；
    # best-effort——登记表库不可用降级 None，不引入新 500 面
    strategy_uuid = _job_strategy_uuid(meta, db_config_dict)
    return {"metrics": metrics, "equity": equity, "trades": trades,
            "positions": positions, "target_positions": [],
            "period": [start, end], "benchmark": benchmark,
            "strategy_uuid": strategy_uuid,
            "capabilities": _capabilities(positions)}


# ---------------------------------------------------------------------------
# paper：四表 + paper_positions_daily
# ---------------------------------------------------------------------------

def _is_missing_table_error(exc: BaseException) -> bool:
    """「表不存在」错误的两方言定向判定（审查红线：勿裸捕宽类）。

    调用方只包 paper_positions_daily 单表查询，故命中任一方言即该表缺失：
    - sqlite：``sqlite3.OperationalError`` 且消息含 ``no such table``
    - mariadb：PyMySQL ``ProgrammingError`` 且 errno 1146（表不存在）
    pymysql 仅 mariadb 部署需要——import 失败说明只能是 sqlite 部署，
    直接 False（不吞其它异常类型）。
    """
    import sqlite3
    if isinstance(exc, sqlite3.OperationalError):
        return "no such table" in str(exc)
    try:
        import pymysql.err
    except ImportError:
        return False
    args = getattr(exc, "args", ())
    return (isinstance(exc, pymysql.err.ProgrammingError)
            and bool(args) and args[0] == 1146)


def _resolve_paper(account_id: str, db_config_dict: dict | None) -> dict:
    from app.database import get_db_connection
    from app.paper.db import get_paper_db_path
    with get_db_connection(
            **_db_kwargs(db_config_dict, "paper", get_paper_db_path)) as db:
        acct = db.fetchone(
            "SELECT * FROM paper_accounts WHERE id = ?", (account_id,))
        if not acct:
            raise LookupError(f"paper 账户不存在: {account_id}")
        equity_rows = db.fetchall(
            "SELECT * FROM paper_equity WHERE account_id = ?"
            " ORDER BY trade_date", (account_id,))
        trade_rows = db.fetchall(
            "SELECT * FROM paper_trades WHERE account_id = ?"
            " ORDER BY trade_date, id", (account_id,))
        try:
            position_rows = db.fetchall(
                "SELECT * FROM paper_positions_daily WHERE account_id = ?"
                " ORDER BY trade_date, order_book_id", (account_id,))
        except Exception as exc:  # noqa: BLE001 —— 定向收敛，未命中原样重抛
            # 引入 paper_positions_daily 后未重启的旧 paper 库（建表发生在
            # create_app 的 init_paper_database）：收敛为 LookupError（I-1
            # 单一契约）→ HTTP 404，不留裸 500。
            if _is_missing_table_error(exc):
                raise LookupError(
                    "paper 持仓表未初始化（缺 paper_positions_daily，"
                    "重启 app 自动建表）") from exc
            raise
    dates = [r["trade_date"] for r in equity_rows]
    nav = [r["total_value"] for r in equity_rows]
    benchmark_nav = _normalize_to_base(
        [r.get("benchmark_close") for r in equity_rows])
    positions = [{"date": r["trade_date"],
                  "security": r["order_book_id"],
                  "weight": r["weight"],
                  "market_value": r["value"]}
                 for r in position_rows]
    if dates:
        period = [dates[0], dates[-1]]
    else:
        period = [acct.get("start_date") or None, None]
    # T6 补登记键：账户去规范化 strategy_uuid 校验（悬空 → None）；旧账户
    # 空 uuid 走工作台 stem 反查（_backfill_paper_strategy_uuid 同式）。
    # best-effort：batch 登记表库不可用降级 None，不 fail 主 payload。
    strategy_uuid = _paper_strategy_uuid(acct, db_config_dict)
    return {"metrics": _numeric_entries(
                equity_rows[-1] if equity_rows else None),
            "equity": {"dates": dates, "nav": nav,
                       "benchmark_nav": benchmark_nav},
            "trades": [dict(r) for r in trade_rows],
            "positions": positions,
            "target_positions": [],
            "period": period,
            "benchmark": str(acct.get("benchmark") or ""),
            "strategy_uuid": strategy_uuid,
            "capabilities": _capabilities(positions)}


def _normalize_to_base(values: list) -> list:
    """归一到基期 1.0——RunReport.vue drawNav 同式：基期 = 首个有限非零值，
    无基期时按 1.0 透传；None/非有限值 → None。"""
    base = 1.0
    for value in values:
        if _is_number(value) and math.isfinite(value) and value != 0:
            base = float(value)
            break
    return [(value / base)
            if _is_number(value) and math.isfinite(value) else None
            for value in values]
