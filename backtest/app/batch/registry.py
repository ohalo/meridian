# -*- coding: utf-8 -*-
"""统一策略登记表（表落 batch.sqlite3，与 strategy_versions 同库）。

只存「户口」不搬代码：
- ref_type=workspace_file：工作台策略，ref_id=文件名 stem，代码在 strategies/*.py
- ref_type=batch_strategy：扫描收录，ref_id=batch_strategies.id，代码在语料库
  （active_version>0 时生效版本为 strategy_versions 行文件）

同步幂等：init_batch_database 每次调用 sync_registry；扫描器每行入库后调
upsert_from_batch_row。引擎判定 detect_engine（jq 标记/initialize → jq）。
"""
from __future__ import annotations

import uuid as _uuid
from datetime import datetime

from app.batch.jq_compat import read_source_text

_REGISTRY_DDL_SQLITE = """
CREATE TABLE IF NOT EXISTS strategies (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    source TEXT NOT NULL,
    engine TEXT NOT NULL,
    ref_type TEXT NOT NULL,
    ref_id TEXT NOT NULL,
    classification TEXT NOT NULL DEFAULT 'runnable',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (ref_type, ref_id)
);
CREATE INDEX IF NOT EXISTS idx_strategies_source ON strategies (source);
"""

_REGISTRY_DDL_MARIADB = """
CREATE TABLE IF NOT EXISTS strategies (
    id VARCHAR(64) PRIMARY KEY,
    name VARCHAR(256) NOT NULL,
    source VARCHAR(16) NOT NULL,
    engine VARCHAR(16) NOT NULL,
    ref_type VARCHAR(24) NOT NULL,
    ref_id VARCHAR(128) NOT NULL,
    classification VARCHAR(32) NOT NULL DEFAULT 'runnable',
    created_at VARCHAR(32) NOT NULL,
    updated_at VARCHAR(32) NOT NULL,
    UNIQUE KEY uk_strategies_ref (ref_type, ref_id),
    INDEX idx_strategies_source (source)
);
"""


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def init_registry(db) -> None:
    script = (_REGISTRY_DDL_MARIADB if db.config.db_type == "mariadb"
              else _REGISTRY_DDL_SQLITE)
    for statement in script.split(";"):
        statement = statement.strip()
        if statement:
            db.execute(statement)


def _find_existing(db, ref_type: str, ref_id: str) -> dict | None:
    """按 (ref_type, ref_id) 查既有行；不存在返回 None。"""
    return db.fetchone(
        "SELECT id, name, source, engine, classification FROM strategies"
        " WHERE ref_type = ? AND ref_id = ?",
        (ref_type, ref_id))


def _row_changed(row: dict, *, name: str, engine: str,
                 classification: str) -> bool:
    """只比较 UPDATE 实际会写的字段（name/engine/classification）。

    source 是「入册来源」，首次入库后不再改写（后续 api_import 会写
    source="imported"，同步不得以 "created" 覆盖它，也不应因 source 不同
    触发空 UPDATE——否则 updated_at 每次同步都抖动）；ref_type/ref_id 是
    查找键，恒等。
    """
    return (row["name"] != name or row["engine"] != engine
            or row["classification"] != classification)


def detect_engine(code: str) -> str:
    """jq 风格判定优先复用 paper.jq_replay 的标记检测。

    注意：scanned（batch_strategies）来源统一登记 engine="jq"——
    该判定假设语料库以聚宽策略原文为主。
    """
    try:
        from app.paper.jq_replay import is_jq_strategy_code
        if is_jq_strategy_code(code):
            return "jq"
    except ImportError:  # 导入链失败退化为文本启发
        pass
    if "def initialize(" in code or "from jqdata import" in code:
        return "jq"
    return "rqalpha"


def upsert_registry(db, *, name: str, source: str, engine: str, ref_type: str,
                    ref_id: str, classification: str = "runnable") -> str:
    """按 (ref_type, ref_id) upsert，返回统一 id。

    既有行只刷新 name/engine/classification/updated_at；字段全同时跳过
    写入（避免 updated_at 写放大）。并发首次插入竞态由 UNIQUE 约束兜底，
    冲突时返回既有 id。
    """
    existing = _find_existing(db, ref_type, ref_id)
    if existing:
        if not _row_changed(existing, name=name, engine=engine,
                            classification=classification):
            return existing["id"]
        db.execute(
            "UPDATE strategies SET name=?, engine=?, classification=?,"
            " updated_at=? WHERE id=?",
            (name, engine, classification, _now_iso(), existing["id"]))
        return existing["id"]
    new_id = _uuid.uuid4().hex
    now = _now_iso()
    try:
        db.execute(
            """INSERT INTO strategies (id, name, source, engine, ref_type, ref_id,
                                       classification, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (new_id, name, source, engine, ref_type, ref_id, classification, now, now))
    except Exception as exc:
        # 多 worker 并发首次插入竞态：UNIQUE(ref_type, ref_id) 冲突。
        # sqlite3 与 pymysql 的 IntegrityError 类不同（mariadb 驱动可能未安装），
        # 按类名判断；非唯一性冲突原样抛出。
        if type(exc).__name__ != "IntegrityError":
            raise
        raced = db.fetchone(
            "SELECT id FROM strategies WHERE ref_type = ? AND ref_id = ?",
            (ref_type, ref_id))
        if raced is None:  # 理论不可达（冲突即说明对方已插入）；防御性抛出
            raise
        return raced["id"]
    return new_id


def sync_registry(db) -> dict:
    """幂等全量同步：工作台 .py 文件 + batch_strategies 全部行。返回统计。

    仅字段实际变化的行计入 updated；未变化行跳过写入、不计数。
    墓碑行（batch_strategies.registry_removed=1，/api/strategies 解除登记
    时置位）跳过——不登记、不复活；扫描器 REPLACE 重插该行时列重置回 0，
    随 upsert_from_batch_row 自然重新收录。
    """
    from app.backtest.services.runner import _storage_dirs
    stats = {"created": 0, "updated": 0}
    # 残留 5（O(M²)→O(M)）：既有登记行一次快照。UNIQUE(ref_type, ref_id)
    # 保证每键至多一行，且本轮 sync 每键只访问一次 → 快照不因 upsert 失真。
    existing_map = {
        (r["ref_type"], r["ref_id"]): dict(r)
        for r in db.fetchall(
            "SELECT id, ref_type, ref_id, name, source, engine, classification"
            " FROM strategies")
    }
    strategies_dir = _storage_dirs()["strategies"]
    for path in sorted(strategies_dir.glob("*.py")):
        try:
            code = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        engine = detect_engine(code)
        existing = existing_map.get(("workspace_file", path.stem))
        # 已存在行保留既有 classification（与 source 保护同构）：import 端点
        # 按 static_scan 落定的判定（not_strategy/unsupported 等）不得被
        # 默认 "runnable" 覆写——否则 validate_strategy_ids 从此放行不可
        # 运行策略；新文件仍默认 runnable，import 端点显式重算不受影响
        classification = (existing["classification"] if existing
                          else "runnable")
        upsert_registry(db, name=path.stem, source="created",
                        engine=engine, ref_type="workspace_file",
                        ref_id=path.stem, classification=classification)
        if existing is None:
            stats["created"] += 1
        elif _row_changed(existing, name=path.stem, engine=engine,
                          classification=classification):
            stats["updated"] += 1
    for row in db.fetchall(
            "SELECT id, name, classification FROM batch_strategies"
            " WHERE registry_removed = 0"):
        existing = existing_map.get(("batch_strategy", row["id"]))
        upsert_registry(db, name=row["name"], source="scanned", engine="jq",
                        ref_type="batch_strategy", ref_id=row["id"],
                        classification=row["classification"])
        if existing is None:
            stats["created"] += 1
        elif _row_changed(existing, name=row["name"], engine="jq",
                          classification=row["classification"]):
            stats["updated"] += 1
    # 自愈清扫（I-1 竞态）：sync 先 SELECT 非墓碑 batch 行、再逐行 upsert，
    # 期间并发 /api/strategies DELETE 可提交（置墓碑 + 删登记行），sync 轮到
    # 该行时登记行已没 → INSERT 复活，终态「墓碑=1 但登记行存在」。返回前
    # 按终态清扫该不一致态（子查询在 batch_strategies，不触 MariaDB 同表
    # DELETE...SELECT 限制）。
    db.execute(
        "DELETE FROM strategies WHERE ref_type = 'batch_strategy'"
        " AND ref_id IN (SELECT id FROM batch_strategies"
        " WHERE registry_removed = 1)")
    return stats


def upsert_from_batch_row(db, batch_row_id: str) -> None:
    """扫描器单行入库后增量登记（scan_corpus 内调用）。"""
    row = db.fetchone(
        "SELECT id, name, classification FROM batch_strategies WHERE id = ?",
        (batch_row_id,))
    if row:
        upsert_registry(db, name=row["name"], source="scanned", engine="jq",
                        ref_type="batch_strategy", ref_id=row["id"],
                        classification=row["classification"])


def get_by_id(db, strategy_uuid: str) -> dict | None:
    row = db.fetchone("SELECT * FROM strategies WHERE id = ?", (strategy_uuid,))
    return dict(row) if row else None


def resolve_source(db, strategy_uuid: str) -> dict:
    """统一 id → {row, engine, code}。不存在或源码不可用抛 LookupError。"""
    row = get_by_id(db, strategy_uuid)
    if not row:
        raise LookupError(f"策略不存在: {strategy_uuid}")
    if row["ref_type"] == "workspace_file":
        from app.backtest.services.runner import load_strategy
        try:
            code = load_strategy(row["ref_id"])
        except (OSError, ValueError) as exc:
            # FileNotFoundError 是 OSError 子类；_validate_strategy_id 抛
            # ValueError；契约统一为 LookupError，不泄漏底层异常。
            raise LookupError(
                f"工作台策略源码不可用: {row['ref_id']}: {exc}"
            ) from exc
    else:
        code = _load_batch_source(db, row["ref_id"])
    return {"row": row, "engine": row["engine"], "code": code}


def _load_batch_source(db, batch_strategy_id: str) -> str:
    """batch 策略生效源码：active_version>0 读版本文件，否则读语料原文件。"""
    row = db.fetchone(
        "SELECT source_path, active_version FROM batch_strategies WHERE id = ?",
        (batch_strategy_id,))
    if not row:
        raise LookupError(f"扫描策略不存在: {batch_strategy_id}")
    version = int(row["active_version"] or 0)
    if version > 0:
        ver = db.fetchone(
            "SELECT source_path FROM strategy_versions"
            " WHERE strategy_id = ? AND version = ?", (batch_strategy_id, version))
        if ver:
            try:
                return read_source_text(ver["source_path"])
            except OSError as exc:
                raise LookupError(
                    f"版本源码不可用: {ver['source_path']}: {exc}"
                ) from exc
    try:
        return read_source_text(row["source_path"])
    except OSError as exc:
        raise LookupError(
            f"扫描策略源码不可用: {row['source_path']}: {exc}"
        ) from exc