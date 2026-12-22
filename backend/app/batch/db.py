# -*- coding: utf-8 -*-
"""批量回测数据库层（batch.sqlite3，位于 BACKTEST_BASE_DIR 下）。

双兼容（sqlite/mariadb）：主键 TEXT id、占位符 ?（由 DatabaseConnection 转换）、
INSERT OR REPLACE 走 replace_into。环境变量 BACKTEST_BATCH_DB_PATH 可覆盖路径。

表：
- batch_strategies: 语料库清单（每个策略文件一条：分类/原因/特征）
- batch_runs:       回测执行结果（指标 + job_id 关联现有回测任务体系）
- batch_state:      批量任务进度（单行 kv）
"""
from __future__ import annotations

import logging
import os
from contextlib import contextmanager
from pathlib import Path

from app.database import DatabaseConfig, get_db_connection

_logger = logging.getLogger(__name__)

_BATCH_DB_FILENAME = "batch.sqlite3"

_BATCH_DDL_SQLITE = """
CREATE TABLE IF NOT EXISTS batch_strategies (
    id TEXT PRIMARY KEY,
    source_path TEXT NOT NULL UNIQUE,
    folder TEXT NOT NULL,
    name TEXT NOT NULL,
    ext TEXT NOT NULL,
    file_size INTEGER NOT NULL DEFAULT 0,
    classification TEXT NOT NULL,
    reasons TEXT NOT NULL DEFAULT '[]',
    features TEXT NOT NULL DEFAULT '{}',
    scanned_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    registry_removed INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS batch_runs (
    id TEXT PRIMARY KEY,
    strategy_id TEXT NOT NULL,
    job_id TEXT,
    run_dir TEXT,
    batch_tag TEXT,
    status TEXT NOT NULL,
    start_date TEXT,
    end_date TEXT,
    benchmark TEXT,
    cash REAL,
    total_return REAL,
    annual_return REAL,
    max_drawdown REAL,
    sharpe REAL,
    alpha REAL,
    beta REAL,
    volatility REAL,
    benchmark_return REAL,
    excess_return REAL,
    excess_annual_return REAL,
    total_value REAL,
    win_rate REAL,
    turnover REAL,
    trade_count INTEGER,
    error_message TEXT,
    run_seconds REAL,
    started_at TEXT,
    finished_at TEXT
);
CREATE TABLE IF NOT EXISTS batch_state (
    state_key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_batch_runs_status
    ON batch_runs (status);
CREATE INDEX IF NOT EXISTS idx_batch_runs_strategy
    ON batch_runs (strategy_id);
CREATE INDEX IF NOT EXISTS idx_batch_strategies_class
    ON batch_strategies (classification);
CREATE TABLE IF NOT EXISTS strategy_versions (
    id TEXT PRIMARY KEY,
    strategy_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    source_path TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    author TEXT NOT NULL DEFAULT 'agent',
    change_note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    UNIQUE (strategy_id, version)
);
"""

_BATCH_DDL_MARIADB = """
CREATE TABLE IF NOT EXISTS batch_strategies (
    id VARCHAR(64) PRIMARY KEY,
    source_path VARCHAR(512) NOT NULL UNIQUE,
    folder VARCHAR(256) NOT NULL,
    name VARCHAR(256) NOT NULL,
    ext VARCHAR(16) NOT NULL,
    file_size BIGINT NOT NULL DEFAULT 0,
    classification VARCHAR(32) NOT NULL,
    reasons TEXT NOT NULL,
    features TEXT NOT NULL,
    scanned_at VARCHAR(32) NOT NULL,
    updated_at VARCHAR(32) NOT NULL,
    registry_removed TINYINT NOT NULL DEFAULT 0,
    INDEX idx_batch_strategies_class (classification)
);
CREATE TABLE IF NOT EXISTS batch_runs (
    id VARCHAR(64) PRIMARY KEY,
    strategy_id VARCHAR(64) NOT NULL,
    job_id VARCHAR(64),
    run_dir VARCHAR(512),
    batch_tag VARCHAR(64),
    status VARCHAR(16) NOT NULL,
    start_date VARCHAR(10),
    end_date VARCHAR(10),
    benchmark VARCHAR(32),
    cash DOUBLE,
    total_return DOUBLE,
    annual_return DOUBLE,
    max_drawdown DOUBLE,
    sharpe DOUBLE,
    alpha DOUBLE,
    beta DOUBLE,
    volatility DOUBLE,
    benchmark_return DOUBLE,
    excess_return DOUBLE,
    excess_annual_return DOUBLE,
    total_value DOUBLE,
    win_rate DOUBLE,
    turnover DOUBLE,
    trade_count INT,
    error_message TEXT,
    run_seconds DOUBLE,
    started_at VARCHAR(32),
    finished_at VARCHAR(32),
    INDEX idx_batch_runs_status (status),
    INDEX idx_batch_runs_strategy (strategy_id)
);
CREATE TABLE IF NOT EXISTS batch_state (
    state_key VARCHAR(64) PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at VARCHAR(32) NOT NULL
);
CREATE TABLE IF NOT EXISTS strategy_versions (
    id VARCHAR(64) PRIMARY KEY,
    strategy_id VARCHAR(64) NOT NULL,
    version INT NOT NULL,
    source_path VARCHAR(512) NOT NULL,
    sha256 VARCHAR(64) NOT NULL,
    author VARCHAR(32) NOT NULL DEFAULT 'agent',
    change_note TEXT,
    created_at VARCHAR(32) NOT NULL,
    UNIQUE KEY uk_sv_strategy_version (strategy_id, version)
);
"""


def get_batch_db_path() -> Path:
    configured = str(os.environ.get("BACKTEST_BATCH_DB_PATH", "") or "").strip()
    if configured:
        path = Path(configured).expanduser()
        if not path.is_absolute():
            base = Path(str(os.environ.get("BACKTEST_BASE_DIR", "") or "/tmp"))
            path = (base / path).resolve()
        return path
    base = Path(str(os.environ.get("BACKTEST_BASE_DIR", "") or "/tmp"))
    return base / _BATCH_DB_FILENAME


def init_batch_database(db) -> None:
    script = _BATCH_DDL_MARIADB if db.config.db_type == "mariadb" else _BATCH_DDL_SQLITE
    for statement in script.split(";"):
        statement = statement.strip()
        if statement:
            db.execute(statement)
    _migrate_batch_database(db)
    from app.batch.registry import init_registry, sync_registry
    init_registry(db)
    try:
        sync_registry(db)
    except Exception:  # noqa: BLE001  # 同步失败不阻塞批量功能启动
        _logger.exception("strategy registry sync failed")


def _migrate_batch_database(db) -> None:
    """轻量迁移（幂等）：batch_strategies 增列。

    - active_version：策略版本库。AI 自修复闭环（2026-12-15）：修复代码入
      strategy_versions，active_version 指向生效版本（0=语料原始文件）。
    - registry_removed：统一登记墓碑。/api/strategies 删除 scanned 登记时置 1，
      sync_registry 跳过该列=1 的行（不复活）；扫描器 REPLACE 重插会把列重置
      回 0（force 重扫自然重新收录）。batch_strategies 行本身保留——
      list_runs/list_latest 靠 INNER JOIN 它取回测历史。
    """
    if db.config.db_type == "mariadb":
        db.execute("ALTER TABLE batch_strategies "
                   "ADD COLUMN IF NOT EXISTS active_version "
                   "INT NOT NULL DEFAULT 0")
        db.execute("ALTER TABLE batch_strategies "
                   "ADD COLUMN IF NOT EXISTS registry_removed "
                   "TINYINT NOT NULL DEFAULT 0")
        return
    try:
        db.execute("ALTER TABLE batch_strategies "
                   "ADD COLUMN active_version INTEGER NOT NULL DEFAULT 0")
    except Exception:  # noqa: BLE001  # 列已存在（重复迁移）
        pass
    try:
        db.execute("ALTER TABLE batch_strategies "
                   "ADD COLUMN registry_removed INTEGER NOT NULL DEFAULT 0")
    except Exception:  # noqa: BLE001  # 列已存在（重复迁移）
        pass


@contextmanager
def batch_transaction(db_config_dict: dict | None = None, db_name: str = "batch"):
    kwargs = {"config_dict": db_config_dict} if db_config_dict else {"db_name": db_name}
    with get_db_connection(**kwargs) as db:
        init_batch_database(db)
        if db.config.db_type == "sqlite":
            db.execute("PRAGMA journal_mode = WAL")
        db.begin_transaction()
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise