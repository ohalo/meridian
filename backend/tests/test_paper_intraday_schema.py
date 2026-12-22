# -*- coding: utf-8 -*-
"""计划 B 盘中表结构与配置项：建表幂等 / 双写入读取 / 配置默认值。"""
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path

from flask import Flask

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class PaperIntradaySchemaTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self._old_env = {k: os.environ.get(k) for k in
                         ("BACKTEST_BASE_DIR", "BACKTEST_PAPER_DB_PATH")}
        os.environ["BACKTEST_BASE_DIR"] = str(self.base)
        os.environ["BACKTEST_PAPER_DB_PATH"] = str(self.base / "paper.sqlite3")
        app = Flask(__name__)
        app.config.update(DB_TYPE="sqlite",
                          BACKTEST_BASE_DIR=str(self.base), TESTING=True)
        self.app_ctx = app.app_context()
        self.app_ctx.push()

    def tearDown(self):
        self.app_ctx.pop()
        for k, v in self._old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self.tmp.cleanup()

    def _open(self):
        from app.paper.db import paper_transaction
        return paper_transaction()

    def test_tables_created_and_idempotent(self):
        from app.paper.db import init_paper_database
        from app.database import get_db_connection
        with get_db_connection("paper") as db:
            init_paper_database(db)
            init_paper_database(db)   # 幂等
            tables = {r["name"] for r in db.fetchall(
                "SELECT name FROM sqlite_master WHERE type='table'")}
        for name in ("paper_minute_cache", "paper_runners",
                     "paper_fired_schedules", "paper_intraday_equity"):
            self.assertIn(name, tables)

    def test_minute_cache_write_read(self):
        with self._open() as db:
            db.replace_into(
                "paper_minute_cache",
                ["order_book_id", "trade_date", "minute_dt", "interval_min",
                 "open", "high", "low", "close", "volume", "amount",
                 "fetched_at"],
                ("600519.XSHG", "2026-12-15", "2026-12-15 10:30:00", 1,
                 10.0, 10.5, 9.9, 10.2, 1000.0, 10200.0,
                 "2026-12-15T10:31:00"))
            row = db.fetchone(
                "SELECT * FROM paper_minute_cache"
                " WHERE order_book_id=? AND minute_dt=?",
                ("600519.XSHG", "2026-12-15 10:30:00"))
        self.assertIsNotNone(row)
        self.assertEqual(row["close"], 10.2)
        self.assertEqual(row["interval_min"], 1)

    def test_runner_and_fired_tables_roundtrip(self):
        with self._open() as db:
            db.replace_into(
                "paper_runners",
                ["account_id", "trade_date", "pid", "status", "started_at",
                 "last_heartbeat", "next_fire_at", "message"],
                ("acct1", "2026-12-15", 4242, "running",
                 "2026-12-15T09:15:00", "2026-12-15T10:00:00",
                 "2026-12-15T14:55:00", None))
            db.execute(
                """INSERT INTO paper_fired_schedules
                   (account_id, trade_date, schedule_key, fired_at)
                   VALUES (?,?,?,?)""",
                ("acct1", "2026-12-15", "0:run_daily(buy, '14:55')",
                 "2026-12-15T14:55:00"))
            db.replace_into(
                "paper_intraday_equity",
                ["account_id", "trade_date", "minute_dt", "total_value",
                 "cash", "market_value"],
                ("acct1", "2026-12-15", "2026-12-15 10:31:00",
                 1000000.0, 900000.0, 100000.0))
            run = db.fetchone(
                "SELECT * FROM paper_runners WHERE account_id='acct1'")
            fired = db.fetchall(
                "SELECT * FROM paper_fired_schedules WHERE account_id='acct1'")
            eq = db.fetchone(
                "SELECT * FROM paper_intraday_equity WHERE account_id='acct1'")
        self.assertEqual(run["pid"], 4242)
        self.assertEqual(run["status"], "running")
        self.assertEqual(len(fired), 1)
        self.assertEqual(eq["total_value"], 1000000.0)


class PaperIntradayDDLParityTestCase(unittest.TestCase):
    """sqlite / mariadb DDL 名称集合对称钉（防未来单侧漂移）。"""

    def test_table_and_index_name_sets_symmetric(self):
        from app.paper.db import _PAPER_DDL_MARIADB, _PAPER_DDL_SQLITE

        sqlite_tables = set(re.findall(r"CREATE TABLE IF NOT EXISTS (\w+)",
                                       _PAPER_DDL_SQLITE))
        mariadb_tables = set(re.findall(r"CREATE TABLE IF NOT EXISTS (\w+)",
                                        _PAPER_DDL_MARIADB))
        # sqlite 侧为独立 CREATE INDEX 语句；mariadb 侧为表定义内联 INDEX
        sqlite_indexes = set(re.findall(r"CREATE INDEX IF NOT EXISTS (\w+)",
                                        _PAPER_DDL_SQLITE))
        mariadb_indexes = set(re.findall(r"INDEX (\w+) \(", _PAPER_DDL_MARIADB))

        self.assertEqual(sqlite_tables, mariadb_tables)
        self.assertEqual(sqlite_indexes, mariadb_indexes)
        # 计划 B 四张新表与其索引在两侧钉住
        for name in ("paper_minute_cache", "paper_runners",
                     "paper_fired_schedules", "paper_intraday_equity"):
            self.assertIn(name, sqlite_tables)
            self.assertIn(name, mariadb_tables)
        for name in ("idx_paper_minute_cache_date", "idx_paper_fired_date"):
            self.assertIn(name, sqlite_indexes)
            self.assertIn(name, mariadb_indexes)


class PaperIntradayConfigTestCase(unittest.TestCase):
    def test_config_defaults(self):
        from app.config import CONFIG
        from app.config import CONFIG_ENV
        cfg = CONFIG[CONFIG_ENV]
        # 安全红线：盘中总开关默认关（T10——常驻 gunicorn 不得自动拉起
        # 盘中 runner；显式 env PAPER_INTRADAY_ENABLED=true 开启）
        self.assertFalse(getattr(cfg, "PAPER_INTRADAY_ENABLED"))
        self.assertEqual(cfg.PAPER_INTRADAY_SUPERVISOR_INTERVAL, 60)
        self.assertEqual(cfg.PAPER_SNAPSHOT_INTERVAL_SEC, 5)
        self.assertEqual(cfg.PAPER_RUNNER_HEARTBEAT_TIMEOUT, 90)
        self.assertEqual(cfg.PAPER_CONSECUTIVE_ERROR_LIMIT, 20)
        self.assertEqual(cfg.PAPER_MINUTE_RETENTION_DAYS, 5)
        self.assertEqual(cfg.PAPER_TICK_HANDLE_BAR_INTERVAL_SEC, 60)


if __name__ == "__main__":
    unittest.main()
