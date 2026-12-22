# -*- coding: utf-8 -*-
"""模拟实盘数据库层。

SQLite（本地部署默认）/ MariaDB（Docker 部署）双兼容：
- 主键一律使用 TEXT id（uuid hex），避免 AUTOINCREMENT 方言差异
- SQL 占位符统一写 ?，由 DatabaseConnection._normalize_query 转换
- UPSERT 走 DatabaseConnection.upsert / replace_into

数据库文件默认 <BACKTEST_BASE_DIR>/paper.sqlite3，
可用环境变量 PAPER_DB_PATH 覆盖（与 backtest_meta.sqlite3 同模式）。
"""
from __future__ import annotations

import logging
import os
from contextlib import contextmanager
from pathlib import Path

from app.database import DatabaseConfig, get_db_connection

_logger = logging.getLogger(__name__)

_PAPER_DB_FILENAME = "paper.sqlite3"

_PAPER_DDL_SQLITE = """
CREATE TABLE IF NOT EXISTS paper_accounts (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    strategy_id TEXT NOT NULL,
    strategy_uuid TEXT,
    initial_capital REAL NOT NULL,
    cash REAL NOT NULL,
    start_date TEXT NOT NULL,
    last_trade_date TEXT,
    price_mode TEXT NOT NULL DEFAULT 'close',
    commission_rate REAL NOT NULL DEFAULT 0.0003,
    min_commission REAL NOT NULL DEFAULT 5.0,
    stamp_tax_rate REAL NOT NULL DEFAULT 0.0,
    slippage_bp REAL NOT NULL DEFAULT 0.0,
    t_plus_one INTEGER NOT NULL DEFAULT 1,
    lot_size INTEGER NOT NULL DEFAULT 100,
    benchmark TEXT,
    execution_mode TEXT NOT NULL DEFAULT 'daily',
    minute_interval INTEGER NOT NULL DEFAULT 1,
    window_start TEXT NOT NULL DEFAULT '09:15',
    window_end TEXT NOT NULL DEFAULT '15:30',
    snapshot_interval_sec INTEGER NOT NULL DEFAULT 5,
    status TEXT NOT NULL DEFAULT 'running',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS paper_positions (
    account_id TEXT NOT NULL,
    order_book_id TEXT NOT NULL,
    quantity INTEGER NOT NULL DEFAULT 0,
    available INTEGER NOT NULL DEFAULT 0,
    avg_price REAL NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (account_id, order_book_id)
);
CREATE TABLE IF NOT EXISTS paper_trades (
    id TEXT PRIMARY KEY,
    account_id TEXT NOT NULL,
    trade_date TEXT NOT NULL,
    order_book_id TEXT NOT NULL,
    side TEXT NOT NULL,
    quantity INTEGER NOT NULL,
    price REAL NOT NULL,
    amount REAL NOT NULL,
    fee REAL NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS paper_equity (
    account_id TEXT NOT NULL,
    trade_date TEXT NOT NULL,
    cash REAL NOT NULL,
    market_value REAL NOT NULL,
    total_value REAL NOT NULL,
    return_pct REAL NOT NULL,
    benchmark_close REAL,
    PRIMARY KEY (account_id, trade_date)
);
CREATE TABLE IF NOT EXISTS paper_runs (
    id TEXT PRIMARY KEY,
    account_id TEXT NOT NULL,
    run_date TEXT NOT NULL,
    mode TEXT NOT NULL,
    status TEXT NOT NULL,
    trades_count INTEGER NOT NULL DEFAULT 0,
    message TEXT,
    started_at TEXT NOT NULL,
    finished_at TEXT
);
CREATE TABLE IF NOT EXISTS paper_bar_cache (
    order_book_id TEXT NOT NULL,
    trade_date TEXT NOT NULL,
    open REAL,
    high REAL,
    low REAL,
    close REAL,
    volume REAL,
    amount REAL,
    fetched_at TEXT NOT NULL,
    PRIMARY KEY (order_book_id, trade_date)
);
CREATE TABLE IF NOT EXISTS paper_bar_fetch_mark (
    order_book_id TEXT PRIMARY KEY,
    win_start TEXT NOT NULL,
    win_end TEXT NOT NULL,
    source TEXT,
    fetched_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_paper_trades_acct_date
    ON paper_trades (account_id, trade_date);
CREATE INDEX IF NOT EXISTS idx_paper_runs_acct
    ON paper_runs (account_id, started_at);
CREATE INDEX IF NOT EXISTS idx_paper_positions_acct
    ON paper_positions (account_id);
CREATE TABLE IF NOT EXISTS paper_minute_cache (
    order_book_id TEXT NOT NULL,
    trade_date TEXT NOT NULL,
    minute_dt TEXT NOT NULL,
    interval_min INTEGER NOT NULL DEFAULT 1,
    open REAL,
    high REAL,
    low REAL,
    close REAL,
    volume REAL,
    amount REAL,
    fetched_at TEXT NOT NULL,
    PRIMARY KEY (order_book_id, minute_dt, interval_min)
);
CREATE INDEX IF NOT EXISTS idx_paper_minute_cache_date
    ON paper_minute_cache (trade_date);
CREATE TABLE IF NOT EXISTS paper_runners (
    account_id TEXT PRIMARY KEY,
    trade_date TEXT NOT NULL,
    pid INTEGER,
    status TEXT NOT NULL DEFAULT 'starting',
    started_at TEXT NOT NULL,
    last_heartbeat TEXT,
    next_fire_at TEXT,
    message TEXT
);
CREATE TABLE IF NOT EXISTS paper_fired_schedules (
    account_id TEXT NOT NULL,
    trade_date TEXT NOT NULL,
    schedule_key TEXT NOT NULL,
    fired_at TEXT NOT NULL,
    PRIMARY KEY (account_id, trade_date, schedule_key)
);
CREATE INDEX IF NOT EXISTS idx_paper_fired_date
    ON paper_fired_schedules (account_id, trade_date);
CREATE TABLE IF NOT EXISTS paper_intraday_equity (
    account_id TEXT NOT NULL,
    trade_date TEXT NOT NULL,
    minute_dt TEXT NOT NULL,
    total_value REAL NOT NULL,
    cash REAL NOT NULL,
    market_value REAL NOT NULL,
    PRIMARY KEY (account_id, trade_date, minute_dt)
);
CREATE TABLE IF NOT EXISTS paper_positions_daily (
    account_id TEXT NOT NULL,
    trade_date TEXT NOT NULL,
    order_book_id TEXT NOT NULL,
    quantity INTEGER NOT NULL,
    value REAL NOT NULL,
    weight REAL NOT NULL,
    PRIMARY KEY (account_id, trade_date, order_book_id)
);
"""

_PAPER_DDL_MARIADB = """
CREATE TABLE IF NOT EXISTS paper_accounts (
    id VARCHAR(64) PRIMARY KEY,
    name VARCHAR(128) NOT NULL,
    strategy_id VARCHAR(128) NOT NULL,
    strategy_uuid VARCHAR(64),
    initial_capital DOUBLE NOT NULL,
    cash DOUBLE NOT NULL,
    start_date VARCHAR(10) NOT NULL,
    last_trade_date VARCHAR(10),
    price_mode VARCHAR(16) NOT NULL DEFAULT 'close',
    commission_rate DOUBLE NOT NULL DEFAULT 0.0003,
    min_commission DOUBLE NOT NULL DEFAULT 5.0,
    stamp_tax_rate DOUBLE NOT NULL DEFAULT 0.0,
    slippage_bp DOUBLE NOT NULL DEFAULT 0.0,
    t_plus_one INT NOT NULL DEFAULT 1,
    lot_size INT NOT NULL DEFAULT 100,
    benchmark VARCHAR(32),
    execution_mode VARCHAR(16) NOT NULL DEFAULT 'daily',
    minute_interval INT NOT NULL DEFAULT 1,
    window_start VARCHAR(8) NOT NULL DEFAULT '09:15',
    window_end VARCHAR(8) NOT NULL DEFAULT '15:30',
    snapshot_interval_sec INT NOT NULL DEFAULT 5,
    status VARCHAR(16) NOT NULL DEFAULT 'running',
    created_at VARCHAR(32) NOT NULL,
    updated_at VARCHAR(32) NOT NULL
);
CREATE TABLE IF NOT EXISTS paper_positions (
    account_id VARCHAR(64) NOT NULL,
    order_book_id VARCHAR(32) NOT NULL,
    quantity INT NOT NULL DEFAULT 0,
    available INT NOT NULL DEFAULT 0,
    avg_price DOUBLE NOT NULL DEFAULT 0,
    updated_at VARCHAR(32) NOT NULL,
    PRIMARY KEY (account_id, order_book_id),
    INDEX idx_paper_positions_acct (account_id)
);
CREATE TABLE IF NOT EXISTS paper_trades (
    id VARCHAR(64) PRIMARY KEY,
    account_id VARCHAR(64) NOT NULL,
    trade_date VARCHAR(10) NOT NULL,
    order_book_id VARCHAR(32) NOT NULL,
    side VARCHAR(8) NOT NULL,
    quantity INT NOT NULL,
    price DOUBLE NOT NULL,
    amount DOUBLE NOT NULL,
    fee DOUBLE NOT NULL DEFAULT 0,
    created_at VARCHAR(32) NOT NULL,
    INDEX idx_paper_trades_acct_date (account_id, trade_date)
);
CREATE TABLE IF NOT EXISTS paper_equity (
    account_id VARCHAR(64) NOT NULL,
    trade_date VARCHAR(10) NOT NULL,
    cash DOUBLE NOT NULL,
    market_value DOUBLE NOT NULL,
    total_value DOUBLE NOT NULL,
    return_pct DOUBLE NOT NULL,
    benchmark_close DOUBLE,
    PRIMARY KEY (account_id, trade_date)
);
CREATE TABLE IF NOT EXISTS paper_runs (
    id VARCHAR(64) PRIMARY KEY,
    account_id VARCHAR(64) NOT NULL,
    run_date VARCHAR(10) NOT NULL,
    mode VARCHAR(16) NOT NULL,
    status VARCHAR(16) NOT NULL,
    trades_count INT NOT NULL DEFAULT 0,
    message TEXT,
    started_at VARCHAR(32) NOT NULL,
    finished_at VARCHAR(32),
    INDEX idx_paper_runs_acct (account_id, started_at)
);
CREATE TABLE IF NOT EXISTS paper_bar_cache (
    order_book_id VARCHAR(32) NOT NULL,
    trade_date VARCHAR(10) NOT NULL,
    open DOUBLE,
    high DOUBLE,
    low DOUBLE,
    close DOUBLE,
    volume DOUBLE,
    amount DOUBLE,
    fetched_at VARCHAR(32) NOT NULL,
    PRIMARY KEY (order_book_id, trade_date)
);
CREATE TABLE IF NOT EXISTS paper_bar_fetch_mark (
    order_book_id VARCHAR(32) PRIMARY KEY,
    win_start VARCHAR(10) NOT NULL,
    win_end VARCHAR(10) NOT NULL,
    source VARCHAR(16),
    fetched_at VARCHAR(32) NOT NULL
);
CREATE TABLE IF NOT EXISTS paper_minute_cache (
    order_book_id VARCHAR(32) NOT NULL,
    trade_date VARCHAR(10) NOT NULL,
    minute_dt VARCHAR(32) NOT NULL,
    interval_min INT NOT NULL DEFAULT 1,
    open DOUBLE,
    high DOUBLE,
    low DOUBLE,
    close DOUBLE,
    volume DOUBLE,
    amount DOUBLE,
    fetched_at VARCHAR(32) NOT NULL,
    PRIMARY KEY (order_book_id, minute_dt, interval_min),
    INDEX idx_paper_minute_cache_date (trade_date)
);
CREATE TABLE IF NOT EXISTS paper_runners (
    account_id VARCHAR(64) PRIMARY KEY,
    trade_date VARCHAR(10) NOT NULL,
    pid INT,
    status VARCHAR(16) NOT NULL DEFAULT 'starting',
    started_at VARCHAR(32) NOT NULL,
    last_heartbeat VARCHAR(32),
    next_fire_at VARCHAR(32),
    message TEXT
);
CREATE TABLE IF NOT EXISTS paper_fired_schedules (
    account_id VARCHAR(64) NOT NULL,
    trade_date VARCHAR(10) NOT NULL,
    schedule_key VARCHAR(256) NOT NULL,
    fired_at VARCHAR(32) NOT NULL,
    PRIMARY KEY (account_id, trade_date, schedule_key),
    INDEX idx_paper_fired_date (account_id, trade_date)
);
CREATE TABLE IF NOT EXISTS paper_intraday_equity (
    account_id VARCHAR(64) NOT NULL,
    trade_date VARCHAR(10) NOT NULL,
    minute_dt VARCHAR(32) NOT NULL,
    total_value DOUBLE NOT NULL,
    cash DOUBLE NOT NULL,
    market_value DOUBLE NOT NULL,
    PRIMARY KEY (account_id, trade_date, minute_dt)
);
CREATE TABLE IF NOT EXISTS paper_positions_daily (
    account_id VARCHAR(64) NOT NULL,
    trade_date VARCHAR(10) NOT NULL,
    order_book_id VARCHAR(32) NOT NULL,
    quantity INT NOT NULL,
    value DOUBLE NOT NULL,
    weight DOUBLE NOT NULL,
    PRIMARY KEY (account_id, trade_date, order_book_id)
);
"""


def get_paper_db_path() -> Path:
    """Resolve the paper trading SQLite path (BACKTEST_PAPER_DB_PATH or default)."""
    configured = str(os.environ.get("BACKTEST_PAPER_DB_PATH", "") or "").strip()
    if configured:
        path = Path(configured).expanduser()
        if not path.is_absolute():
            base = Path(str(os.environ.get("BACKTEST_BASE_DIR", "") or "/tmp"))
            path = (base / path).resolve()
        return path
    base = Path(str(os.environ.get("BACKTEST_BASE_DIR", "") or "/tmp"))
    return base / _PAPER_DB_FILENAME


def init_paper_database(db) -> None:
    """Create paper trading tables if they do not exist (idempotent)."""
    if db.config.db_type == "mariadb":
        for statement in _split_statements(_PAPER_DDL_MARIADB):
            db.execute(statement)
    else:
        for statement in _split_statements(_PAPER_DDL_SQLITE):
            db.execute(statement)
    _migrate_paper_database(db)


def _split_statements(script: str) -> list[str]:
    return [s.strip() for s in script.split(";") if s.strip()]


# 统一策略 id + 执行模式列（paper_accounts）。迁移与建表 DDL 保持一致。
_ACCOUNTS_NEW_COLUMNS_MARIADB = (
    ("strategy_uuid", "VARCHAR(64) NULL"),
    ("execution_mode", "VARCHAR(16) NOT NULL DEFAULT 'daily'"),
    ("minute_interval", "INT NOT NULL DEFAULT 1"),
    ("window_start", "VARCHAR(8) NOT NULL DEFAULT '09:15'"),
    ("window_end", "VARCHAR(8) NOT NULL DEFAULT '15:30'"),
    ("snapshot_interval_sec", "INT NOT NULL DEFAULT 5"),
)
_ACCOUNTS_NEW_COLUMNS_SQLITE = (
    ("strategy_uuid", "TEXT"),
    ("execution_mode", "TEXT NOT NULL DEFAULT 'daily'"),
    ("minute_interval", "INTEGER NOT NULL DEFAULT 1"),
    ("window_start", "TEXT NOT NULL DEFAULT '09:15'"),
    ("window_end", "TEXT NOT NULL DEFAULT '15:30'"),
    ("snapshot_interval_sec", "INTEGER NOT NULL DEFAULT 5"),
)


def _migrate_paper_database(db) -> None:
    """轻量迁移（幂等）：paper_accounts 增统一策略 id 与执行模式列。

    - strategy_uuid：统一策略登记表 id（batch.sqlite3 strategies.id）；
      NULL = 旧账户（沿用 strategy_id 工作台语义）。
    - execution_mode / minute_interval / window_start / window_end /
      snapshot_interval_sec：未来盘中执行引擎预留（本计划只写入不消费）。
    迁移末尾为旧账户行回填 strategy_uuid（workspace_file 映射）。
    """
    if db.config.db_type == "mariadb":
        for column, ddl in _ACCOUNTS_NEW_COLUMNS_MARIADB:
            db.execute(f"ALTER TABLE paper_accounts "
                       f"ADD COLUMN IF NOT EXISTS {column} {ddl}")
    else:
        for column, ddl in _ACCOUNTS_NEW_COLUMNS_SQLITE:
            try:
                db.execute(f"ALTER TABLE paper_accounts "
                           f"ADD COLUMN {column} {ddl}")
            except Exception:  # noqa: BLE001  # 列已存在（重复迁移）
                pass
    _backfill_paper_strategy_uuid(db)


def _backfill_paper_strategy_uuid(db) -> None:
    """旧账户行 strategy_uuid 回填：strategies WHERE ref_type=
    'workspace_file' AND ref_id=strategy_id 映射。失败不阻塞主流程。

    无待回填行时直接返回（不开 batch 连接）；batch 库读取优先走 Flask
    上下文（db_name='batch'），后台线程退化为环境变量推导的 sqlite 路径
    （mariadb 部署的后台线程无 Flask 上下文时跳过回填，下次请求线程再补）。
    """
    try:
        rows = db.fetchall(
            "SELECT id, strategy_id FROM paper_accounts"
            " WHERE (strategy_uuid IS NULL OR strategy_uuid = '')"
            " AND strategy_id IS NOT NULL AND strategy_id != ''")
        if not rows:
            return
        from flask import has_app_context
        from app.database import get_db_connection
        if has_app_context():
            batch_ctx = get_db_connection(db_name="batch")
        elif db.config.db_type == "mariadb":
            # mariadb 连接参数无法由环境变量推导——跳过回填
            # （下次请求线程事务再补），不开游离 sqlite 连接
            return
        else:
            from app.batch.db import get_batch_db_path
            batch_ctx = get_db_connection(config_dict={
                "db_type": "sqlite",
                "sqlite_path": str(get_batch_db_path()),
            })
        with batch_ctx as bdb:
            from app.batch.registry import init_registry
            init_registry(bdb)
            for row in rows:
                found = bdb.fetchone(
                    "SELECT id FROM strategies"
                    " WHERE ref_type = 'workspace_file' AND ref_id = ?",
                    (row["strategy_id"],))
                if found:
                    db.execute(
                        "UPDATE paper_accounts SET strategy_uuid = ?"
                        " WHERE id = ?", (found["id"], row["id"]))
    except Exception:  # noqa: BLE001  # 回填失败不阻塞迁移
        _logger.exception("paper_accounts.strategy_uuid backfill failed")


def write_positions_daily(db, *, account_id: str, trade_date: str,
                          total_value: float,
                          close_map: dict[str, float] | None = None) -> int:
    """把 paper_positions 当前持仓快照进 paper_positions_daily（当日逐标的）。

    - value = quantity × 估值价：close_map 有该标的收盘价则用之，否则退
      avg_price（与 broker.mark_to_market 估值语义一致）。
    - weight = value / total_value；total_value <= 0 时 weight = 0。
    - 幂等：replace_into + 主键 (account_id, trade_date, order_book_id)，
      同日重写覆盖不产生重复行。
    - 无持仓日不写任何行（持仓矩阵稠密化由消费侧处理）。

    调用方须在重写 paper_positions 之后的同一事务内调用（读己方未提交写）。
    返回写入行数。
    """
    rows = db.fetchall(
        "SELECT order_book_id, quantity, avg_price FROM paper_positions"
        " WHERE account_id = ? AND quantity > 0",
        (account_id,))
    tv = float(total_value or 0.0)
    prices = close_map or {}
    written = 0
    for row in rows or []:
        obid = row["order_book_id"]
        qty = int(row["quantity"])
        close = prices.get(obid)
        price = float(close) if close else float(row["avg_price"])
        value = qty * price
        weight = value / tv if tv > 0 else 0.0
        db.replace_into(
            "paper_positions_daily",
            ["account_id", "trade_date", "order_book_id",
             "quantity", "value", "weight"],
            (account_id, trade_date, obid, qty, value, weight),
        )
        written += 1
    return written


@contextmanager
def paper_transaction(db_config_dict: dict | None = None, db_name: str = "paper"):
    """Yield an open DatabaseConnection for paper tables inside a transaction.

    Mirrors runner._rename_db_transaction: schema is ensured on first use,
    SQLite gets WAL + BEGIN IMMEDIATE, commit on success / rollback on error.

    Pass db_config_dict for background threads without Flask context
    (same pattern as market_data scheduler).
    """
    kwargs = {"config_dict": db_config_dict} if db_config_dict else {"db_name": db_name}
    with get_db_connection(**kwargs) as db:
        init_paper_database(db)
        if db.config.db_type == "sqlite":
            db.execute("PRAGMA foreign_keys = ON")
            db.execute("PRAGMA journal_mode = WAL")
        db.begin_transaction()
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise


def _ensure_paper_schema_light(db) -> None:
    """只读路径的建表保障：表已存在时不跑 DDL。

    init_paper_database 全是 DDL，在只读连接里逐条执行会白拿写锁；
    探一次 paper_accounts 即可（首次建库/空库才走全量 DDL）。
    """
    try:
        db.fetchone("SELECT 1 FROM paper_accounts LIMIT 1")
        return
    except Exception:  # noqa: BLE001 — 表不存在（含 mariadb 方言报错）
        init_paper_database(db)


@contextmanager
def paper_read(db_config_dict: dict | None = None, db_name: str = "paper"):
    """只读连接（不开事务）——查询专用。

    为什么不用 paper_transaction：BEGIN IMMEDIATE 是**写**锁，而模拟实盘
    的写事务里夹着行情网络抓取（engine._persist_day 取基准收盘价、provider
    缓存回写），多账户并发补跑时前端轮询 /api/paper/accounts 会排队等到
    busy_timeout 超时，整页 500（database is locked）。SQLite WAL 下普通
    读连接读最近已提交快照，与写者互不阻塞。

    写后立读同一连接语义（读未提交写）的场景请勿用本函数——本服务所有
    写路径都在提交后重新查询，无此依赖。
    """
    kwargs = {"config_dict": db_config_dict} if db_config_dict else {"db_name": db_name}
    with get_db_connection(**kwargs) as db:
        if db.config.db_type == "sqlite":
            # 已是 WAL 时该 PRAGMA 为 no-op（不改模式不抢排他锁）
            db.execute("PRAGMA journal_mode = WAL")
        _ensure_paper_schema_light(db)
        yield db


def paper_db_config_dict() -> dict:
    """Serialize the paper DB config for cross-thread use (needs Flask context)."""
    return DatabaseConfig.from_flask_config("paper").to_dict()
