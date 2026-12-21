# -*- coding: utf-8 -*-
"""计划 A 残留项修复回归（计划 B T12）：
- 残留 5：sync_registry 每轮对 strategies 表只发 1 次 SELECT（快照化）
- 残留 3：_base_dir 无 Flask 上下文时 env 兜底（不再 RuntimeError）
- 残留 12：/api/strategies DELETE 同时清除 .meta.json
- 残留 7：delete_account 清理盘中表 + jq 镜像文件（共享策略不误删）
"""
import json
import os
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt
from flask import Flask


class ResidualsTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self._old_env = {}
        for key, value in (("BACKTEST_BASE_DIR", str(self.base)),
                           ("BACKTEST_BATCH_DB_PATH",
                            str(self.base / "batch.sqlite3")),
                           ("BACKTEST_PAPER_DB_PATH",
                            str(self.base / "paper.sqlite3"))):
            self._old_env[key] = os.environ.get(key)
            os.environ[key] = value
        app = Flask(__name__)
        app.config.update(DB_TYPE="sqlite",
                          BACKTEST_BASE_DIR=str(self.base),
                          BACKTEST_BATCH_DB_PATH=str(self.base / "batch.sqlite3"),
                          BACKTEST_PAPER_DB_PATH=str(self.base / "paper.sqlite3"),
                          SECRET_KEY="test-secret", TESTING=True)
        self.app = app
        self._ctx = app.app_context()
        self._ctx.push()
        from app.batch.db import init_batch_database
        from app.database import get_db_connection
        with get_db_connection("batch") as db:
            init_batch_database(db)
        from app.paper.db import init_paper_database
        with get_db_connection("paper") as db:
            init_paper_database(db)
        self.strategies_dir = self.base / "strategies"
        self.strategies_dir.mkdir(parents=True, exist_ok=True)

    def tearDown(self):
        self._ctx.pop()
        for key, value in self._old_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self.tmp.cleanup()

    def _query_batch(self, sql, params=()):
        """直读 batch.sqlite3（绕过 batch_transaction 出口 sync）。"""
        conn = sqlite3.connect(str(self.base / "batch.sqlite3"))
        conn.row_factory = sqlite3.Row
        try:
            return [dict(r) for r in conn.execute(sql, params)]
        finally:
            conn.close()

    # ---- 残留 5：sync_registry 快照化 ----

    def test_sync_registry_single_bulk_select(self):
        # 契约：sync_registry 对 strategies 表只做「一次全量快照 fetchall」。
        # 修复前：无快照（计数 0），逐行 _find_existing 是 fetchone（不计——
        # upsert_registry 内部同样走 fetchone，无法据此区分）；
        # 修复后：恰好 1 次 fetchall("... FROM strategies")。
        # 注意：sync 在 batch_transaction **入口**即触发（batch/db.py:222→183），
        # 语料文件必须写进 with 块内——否则入口 sync（非代理连接）先把 30 行
        # 建掉，显式 sync 得 created=0、计数断言失效。
        from app.batch.registry import sync_registry
        counts = {"n": 0}

        class CountingProxy:
            def __init__(self, inner):
                self._inner = inner

            def fetchall(self, sql, params=()):
                if "FROM strategies" in sql:
                    counts["n"] += 1
                return self._inner.fetchall(sql, params)

            def fetchone(self, sql, params=()):
                return self._inner.fetchone(sql, params)

            def execute(self, sql, params=()):
                return self._inner.execute(sql, params)

        from app.batch.db import batch_transaction
        with batch_transaction() as raw:
            for i in range(30):
                (self.strategies_dir / f"strat_{i:02d}.py").write_text(
                    "from rqalpha.api import *\n\n\n"
                    "def init(context):\n    pass\n", encoding="utf-8")
            proxy = CountingProxy(raw)
            stats = sync_registry(proxy)
        self.assertEqual(stats["created"], 30)
        self.assertEqual(counts["n"], 1)   # 一次快照（红：0 ≠ 1）

    def test_sync_registry_idempotent(self):
        from app.batch.registry import sync_registry
        from app.batch.db import batch_transaction
        with batch_transaction() as db:
            # 文件写进事务内：入口 sync 只见空表，显式 sync 才认领 created=1
            (self.strategies_dir / "s1.py").write_text(
                "from rqalpha.api import *\n\n\ndef init(context):\n    pass\n",
                encoding="utf-8")
            first = sync_registry(db)
        with batch_transaction() as db:
            second = sync_registry(db)
        self.assertEqual(first["created"], 1)
        self.assertEqual(second, {"created": 0, "updated": 0})

    # ---- 残留 3：_base_dir env 兜底 ----

    def test_base_dir_without_flask_context(self):
        # 残留 3：sync_registry 在 runner/supervisor 等无 Flask 上下文进程
        # 中调用时不得 RuntimeError——BACKTEST_BASE_DIR env 兜底
        self._ctx.pop()
        try:
            from app.backtest.services.runner import _base_dir
            self.assertEqual(_base_dir(), self.base)
        finally:
            self._ctx.push()

    # ---- 残留 12：workspace DELETE 清除 .meta.json ----

    def test_workspace_delete_removes_meta_json(self):
        from app.backtest.services.runner import save_strategy
        path = save_strategy("ws_meta_test",
                             "from rqalpha.api import *\n\n\n"
                             "def init(context):\n    pass\n")
        meta = path.with_suffix(".meta.json")
        self.assertTrue(path.exists())
        self.assertTrue(meta.exists())          # save_strategy 写 created_at meta
        from app.batch.registry import upsert_registry
        from app.batch.db import batch_transaction
        with batch_transaction() as db:
            row_id = upsert_registry(db, name="ws_meta_test", source="created",
                                     engine="rqalpha", ref_type="workspace_file",
                                     ref_id="ws_meta_test",
                                     classification="runnable")
        app = Flask(__name__)
        # BACKTEST_BASE_DIR 必给：api_delete → _strategy_path → _base_dir 直读
        # 该键，缺键 KeyError（_guard_500 吞成 500，断言 200 必红）
        app.config.update(SECRET_KEY="test-secret",
                          BACKTEST_BASE_DIR=str(self.base))
        from app.api.strategies_api import bp_strategies
        app.register_blueprint(bp_strategies)
        token = jwt.encode(
            {"user_id": 1, "is_admin": True,
             "exp": datetime.now(timezone.utc) + timedelta(hours=1)},
            "test-secret", algorithm="HS256")
        res = app.test_client().delete(f"/api/strategies/{row_id}",
                                       headers={"Authorization": token})
        self.assertEqual(res.status_code, 200)
        self.assertFalse(path.exists())
        self.assertFalse(meta.exists())         # 修复前：meta.json 残留

    # ---- 残留 7：delete_account 清理 ----

    def _paper_account(self, acct_id, strategy_id):
        from app.paper.db import paper_transaction
        now = datetime.now().isoformat(timespec="seconds")
        with paper_transaction() as db:
            db.replace_into(
                "paper_accounts",
                ["id", "name", "strategy_id", "initial_capital", "cash",
                 "start_date", "price_mode", "benchmark", "status",
                 "created_at", "updated_at"],
                (acct_id, "测试", strategy_id, 100000.0, 100000.0,
                 "2026-12-15", "close", "000300.XSHG", "running", now, now))

    def test_delete_account_cleans_intraday_tables_and_mirror(self):
        self._paper_account("acct1", "jq_ref1")
        from app.paper.db import paper_transaction
        now_iso = datetime.now().isoformat(timespec="seconds")
        with paper_transaction() as db:
            db.replace_into(
                "paper_intraday_equity",
                ["account_id", "trade_date", "minute_dt", "total_value",
                 "cash", "market_value"],
                ("acct1", "2026-12-15", "2026-12-15 09:31:00",
                 100000.0, 100000.0, 0.0))
            db.execute(
                "INSERT INTO paper_fired_schedules"
                " (account_id, trade_date, schedule_key, fired_at)"
                " VALUES (?,?,?,?)",
                ("acct1", "2026-12-15", "run_daily(buy, '9:31')", now_iso))
            db.replace_into(
                "paper_runners",
                ["account_id", "trade_date", "pid", "status", "started_at",
                 "last_heartbeat", "next_fire_at", "message"],
                ("acct1", "2026-12-15", 4242, "running", now_iso, now_iso,
                 None, None))
            # 计划 C：每日持仓快照行（Important-1 同款泄漏钉）
            db.replace_into(
                "paper_positions_daily",
                ["account_id", "trade_date", "order_book_id", "quantity",
                 "value", "weight"],
                ("acct1", "2026-12-15", "510300.XSHG", 1000, 3500.0, 0.035))
        # jq 镜像三件套
        (self.strategies_dir / "jq_ref1.py").write_text("# wrapper",
                                                        encoding="utf-8")
        (self.strategies_dir / "jq_ref1.meta.json").write_text("{}",
                                                               encoding="utf-8")
        jq_sources = self.strategies_dir / "jq_sources"
        jq_sources.mkdir(exist_ok=True)
        (jq_sources / "jq_ref1.txt").write_text("# 聚宽原文", encoding="utf-8")
        from app.paper.service import PaperService
        self.assertTrue(PaperService().delete_account("acct1"))
        with paper_transaction() as db:
            self.assertEqual(int(db.fetchone(
                "SELECT COUNT(*) AS n FROM paper_intraday_equity"
                " WHERE account_id = 'acct1'")["n"]), 0)
            self.assertEqual(int(db.fetchone(
                "SELECT COUNT(*) AS n FROM paper_fired_schedules"
                " WHERE account_id = 'acct1'")["n"]), 0)
            self.assertEqual(int(db.fetchone(
                "SELECT COUNT(*) AS n FROM paper_runners"
                " WHERE account_id = 'acct1'")["n"]), 0)
            self.assertEqual(int(db.fetchone(
                "SELECT COUNT(*) AS n FROM paper_positions_daily"
                " WHERE account_id = 'acct1'")["n"]), 0)
            self.assertEqual(int(db.fetchone(
                "SELECT COUNT(*) AS n FROM paper_accounts")["n"]), 0)
        self.assertFalse((self.strategies_dir / "jq_ref1.py").exists())
        self.assertFalse((self.strategies_dir / "jq_ref1.meta.json").exists())
        self.assertFalse((jq_sources / "jq_ref1.txt").exists())

    def test_delete_account_keeps_shared_mirror(self):
        # 两个账户共享 jq_ref1：删其一 → 镜像保留（另一账户还要重放）
        self._paper_account("acct1", "jq_ref1")
        self._paper_account("acct2", "jq_ref1")
        wrapper = self.strategies_dir / "jq_ref1.py"
        wrapper.write_text("# wrapper", encoding="utf-8")
        from app.paper.service import PaperService
        self.assertTrue(PaperService().delete_account("acct1"))
        self.assertTrue(wrapper.exists())
        # 删除最后一个引用者 → 镜像清除
        self.assertTrue(PaperService().delete_account("acct2"))
        self.assertFalse(wrapper.exists())


if __name__ == "__main__":
    unittest.main()
