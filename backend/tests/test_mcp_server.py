# -*- coding: utf-8 -*-
"""meridian-mcp server 测试：符号归一化（vibe agent 用 .SH/.SZ 后缀）。"""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import mcp_server  # noqa: E402


class NormalizeSymbolTestCase(unittest.TestCase):
    def test_sh_sz_suffixes_mapped_to_bundle_format(self):
        # vibe-trading agent 惯例：600519.SH / 000001.SZ → bundle order_book_id
        self.assertEqual(mcp_server._normalize_symbol("600519.SH"),
                         "600519.XSHG")
        self.assertEqual(mcp_server._normalize_symbol("000001.SZ"),
                         "000001.XSHE")

    def test_plain_and_prefixed_forms(self):
        self.assertEqual(mcp_server._normalize_symbol("600519"),
                         "600519.XSHG")
        self.assertEqual(mcp_server._normalize_symbol("sh600519"),
                         "600519.XSHG")
        self.assertEqual(mcp_server._normalize_symbol("000001"),
                         "000001.XSHE")

    def test_bundle_format_passthrough(self):
        self.assertEqual(mcp_server._normalize_symbol("600519.XSHG"),
                         "600519.XSHG")
        self.assertEqual(mcp_server._normalize_symbol("000300.XSHG"),
                         "000300.XSHG")


class FailureClustersTestCase(unittest.TestCase):
    """失败聚类（_cluster_key 归一化 + 临时库端到端）。"""

    def test_cluster_key_normalization(self):
        self.assertEqual(
            mcp_server._cluster_key(
                "x\nrqalpha.utils.exception.CustomException: got 001248.XSHE"),
            "got CODE")
        self.assertEqual(
            mcp_server._cluster_key(
                "CustomException: get_fundamentals 字段 'roe_x' 本地无对应"),
            "get_fundamentals 字段 'X' 本地无对应")
        self.assertEqual(
            mcp_server._cluster_key(
                "CustomException: Length of values (106) does not match "
                "length of index (121)"),
            "Length mismatch")

    def test_tool_clusters_on_temp_db(self):
        import sqlite3
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "batch.sqlite3"
            conn = sqlite3.connect(db)
            conn.executescript("""
                CREATE TABLE batch_strategies (id TEXT, name TEXT,
                    source_path TEXT, folder TEXT, classification TEXT);
                CREATE TABLE batch_runs (id TEXT, strategy_id TEXT,
                    status TEXT, batch_tag TEXT, error_message TEXT,
                    started_at TEXT);
                INSERT INTO batch_strategies VALUES
                    ('s1', '策略A', '/tmp/a.py', 'f', 'runnable'),
                    ('s2', '策略B', '/tmp/b.py', 'f', 'runnable'),
                    ('s3', '策略C', '/tmp/c.py', 'f', 'runnable');
                INSERT INTO batch_runs VALUES
                    ('r1', 's1', 'failed', 'b1',
                     'CustomException: got 001248.XSHE', '2026-12-15T01:00'),
                    ('r2', 's1', 'failed', 'b1',
                     'CustomException: got 603402.XSHG', '2026-12-15T02:00'),
                    ('r3', 's2', 'failed', 'b1',
                     'CustomException: got 000001.XSHE', '2026-12-15T01:00'),
                    ('r4', 's3', 'success', 'b1', '', '2026-12-15T03:00');
            """)
            conn.commit()
            conn.close()
            with patch.object(mcp_server, "_BATCH_DB", db):
                out = mcp_server.tool_failure_clusters()
        # 语义：每策略取最新 run，最新为 failed 才计入（s3 最新 success → 排除；
        # s1 取 r2）
        self.assertEqual(out["failed_strategies"], 2)
        top = out["clusters"][0]
        self.assertEqual(top["error"], "got CODE")
        self.assertEqual(top["count"], 2)


class ReadOnlyToolsTestCase(unittest.TestCase):
    """get_strategy_source / fundamentals_query / paper_overview（临时库）。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_get_strategy_source(self):
        import sqlite3
        src = self.tmp / "s1.py"
        src.write_text("def initialize(context):\n    pass\n", encoding="utf-8")
        db = self.tmp / "batch.sqlite3"
        conn = sqlite3.connect(db)
        conn.execute("CREATE TABLE batch_strategies (id TEXT, name TEXT,"
                     " source_path TEXT, folder TEXT, classification TEXT)")
        conn.execute("INSERT INTO batch_strategies VALUES"
                     " ('s1', '策略A', ?, 'f', 'runnable')", (str(src),))
        conn.commit()
        conn.close()
        with patch.object(mcp_server, "_BATCH_DB", db):
            out = mcp_server.tool_get_strategy_source("s1")
        self.assertIn("def initialize", out["source"])
        self.assertFalse(out["truncated"])

    def test_fundamentals_query(self):
        import sqlite3
        db = self.tmp / "jq_data.sqlite3"
        conn = sqlite3.connect(db)
        conn.execute("""CREATE TABLE fundamentals_q (
            code TEXT, report_date TEXT, announce_date TEXT, eps REAL,
            revenue REAL, revenue_yoy REAL, net_profit REAL,
            net_profit_yoy REAL, bps REAL, roe REAL,
            gross_profit_margin REAL, debt_to_assets REAL)""")
        conn.executemany("INSERT INTO fundamentals_q VALUES"
                         " (?,?,?,?,?,?,?,?,?,?,?,?)",
                         [("600000", "2025-09-30", "2025-10-31", 1.0, 100.0,
                           5.0, 20.0, 8.0, 9.0, 25.0, 30.0, 0.4),
                          ("000001", "2025-09-30", "2025-10-31", 2.0, 50.0,
                           3.0, 10.0, 2.0, 8.0, 12.0, 20.0, 0.9)])
        conn.commit()
        conn.close()
        with patch.object(mcp_server, "_BASE_DIR", self.tmp):
            out = mcp_server.tool_fundamentals_query(order_by="roe")
        self.assertEqual(out["report_date"], "2025-09-30")
        self.assertEqual(out["rows"][0]["code"], "600000")  # roe 25 > 12
        with patch.object(mcp_server, "_BASE_DIR", self.tmp):
            bad = mcp_server.tool_fundamentals_query(order_by="'; DROP--")
        self.assertIn("error", bad)

    def test_paper_overview(self):
        import sqlite3
        db = self.tmp / "paper.sqlite3"
        conn = sqlite3.connect(db)
        conn.executescript("""
            CREATE TABLE paper_accounts (id TEXT, name TEXT, status TEXT,
                initial_capital REAL, cash REAL, last_trade_date TEXT);
            CREATE TABLE paper_positions (account_id TEXT,
                order_book_id TEXT, quantity INTEGER, available INTEGER,
                avg_price REAL, updated_at TEXT);
            CREATE TABLE paper_equity (account_id TEXT, trade_date TEXT,
                cash REAL, market_value REAL, total_value REAL,
                return_pct REAL, benchmark_close REAL);
            CREATE TABLE paper_runs (id TEXT, account_id TEXT, run_date TEXT,
                mode TEXT, status TEXT, trades_count INTEGER, message TEXT,
                started_at TEXT, finished_at TEXT);
            INSERT INTO paper_accounts VALUES
                ('a1', '账户1', 'active', 1000000, 800000, '2026-12-14');
            INSERT INTO paper_positions VALUES
                ('a1', '600000.XSHG', 1000, 1000, 9.5, '2026-12-14');
            INSERT INTO paper_equity VALUES
                ('a1', '2026-12-14', 800000, 9500, 809500, 0.95, 0.0);
            INSERT INTO paper_runs VALUES
                ('r1', 'a1', '2026-12-14', 'daily', 'success', 2, '', '', '');
        """)
        conn.commit()
        conn.close()
        with patch.object(mcp_server, "_BASE_DIR", self.tmp):
            out = mcp_server.tool_paper_overview()
        acc = out["accounts"][0]
        self.assertEqual(acc["position_count"], 1)
        self.assertAlmostEqual(acc["latest_total_value"], 809500)
        self.assertEqual(acc["last_run_status"], "success")


class GetRunLogTestCase(unittest.TestCase):
    """run.log 尾部读取（诊断工具链：error_message 只是截断摘要）。"""

    def test_run_log_tail(self):
        import sqlite3
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            run_dir = tmp / "run1"
            run_dir.mkdir()
            (run_dir / "run.log").write_text(
                "x" * 30000 + "KeyError: '000001.XSHE'", encoding="utf-8")
            db = tmp / "batch.sqlite3"
            conn = sqlite3.connect(db)
            conn.execute("CREATE TABLE batch_runs"
                         " (id TEXT, run_dir TEXT, status TEXT)")
            conn.execute("INSERT INTO batch_runs VALUES ('r1', ?, 'failed')",
                         (str(run_dir),))
            conn.commit()
            conn.close()
            with patch.object(mcp_server, "_BATCH_DB", db):
                out = mcp_server.tool_get_run_log("r1", tail_chars=1000)
        self.assertTrue(out["truncated"])
        self.assertIn("KeyError: '000001.XSHE'", out["log_tail"])

    def test_missing_run(self):
        import sqlite3
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "batch.sqlite3"
            conn = sqlite3.connect(db)
            conn.execute("CREATE TABLE batch_runs (id TEXT, run_dir TEXT,"
                         " status TEXT)")
            conn.commit()
            conn.close()
            with patch.object(mcp_server, "_BATCH_DB", db):
                out = mcp_server.tool_get_run_log("nope")
        self.assertIn("error", out)


if __name__ == "__main__":
    unittest.main()