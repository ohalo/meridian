# -*- coding: utf-8 -*-
"""统一策略登记表：建表 / 幂等同步 / 引擎判定 / 源码解析。"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class RegistryTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self._old_base = os.environ.get("BACKTEST_BASE_DIR")
        self._old_db_path = os.environ.get("BACKTEST_BATCH_DB_PATH")
        os.environ["BACKTEST_BASE_DIR"] = str(self.base)
        os.environ["BACKTEST_BATCH_DB_PATH"] = str(self.base / "batch.sqlite3")
        (self.base / "strategies").mkdir()
        # get_db_connection/_storage_dirs 依赖 current_app——
        # fixture 对齐 test_strategy_batch.py：推送 Flask app context
        from flask import Flask
        app = Flask(__name__)
        app.config.update(DB_TYPE="sqlite",
                          BACKTEST_BASE_DIR=str(self.base),
                          RQALPHA_BUNDLE_PATH=str(self.base / "bundle"),
                          TESTING=True)
        self.app_ctx = app.app_context()
        self.app_ctx.push()
        from app.database import get_db_connection
        self.conn_ctx = get_db_connection("batch")
        self.db = self.conn_ctx.__enter__()
        from app.batch.db import init_batch_database
        init_batch_database(self.db)

    def tearDown(self):
        self.conn_ctx.__exit__(None, None, None)
        self.app_ctx.pop()
        if self._old_base is None:
            os.environ.pop("BACKTEST_BASE_DIR", None)
        else:
            os.environ["BACKTEST_BASE_DIR"] = self._old_base
        if self._old_db_path is None:
            os.environ.pop("BACKTEST_BATCH_DB_PATH", None)
        else:
            os.environ["BACKTEST_BATCH_DB_PATH"] = self._old_db_path
        self.tmp.cleanup()

    def _sync(self):
        from app.batch.registry import sync_registry
        return sync_registry(self.db)

    def test_sync_registers_workspace_and_batch(self):
        # 工作台 rqalpha 策略
        (self.base / "strategies" / "demo_mom.py").write_text(
            "from rqalpha.api import *\ndef init(context): pass\n"
            "def handle_bar(context, bar_dict): pass\n", encoding="utf-8")
        # 工作台聚宽策略（含 load_jq_strategy 标记，走 is_jq_strategy_code 检测）
        (self.base / "strategies" / "jq-demo.py").write_text(
            "# generated wrapper\nload_jq_strategy\n"
            "def initialize(context): pass\n", encoding="utf-8")
        # 扫描库策略
        self.db.replace_into(
            "batch_strategies",
            ["id", "source_path", "folder", "name", "ext", "file_size",
             "classification", "reasons", "features", "scanned_at", "updated_at"],
            ("b1", "/corpus/a.py", "", "a", ".py", 10, "runnable", "[]", "{}",
             "2026-12-15T00:00:00", "2026-12-15T00:00:00"))
        stats = self._sync()
        self.assertEqual(stats["created"], 3)
        second = self._sync()
        self.assertEqual(second["created"], 0)                # 幂等
        self.assertEqual(second["updated"], 0)                 # 未变化不写 updated_at
        rows = {r["ref_id"]: r for r in
                self.db.fetchall("SELECT * FROM strategies")}
        self.assertEqual(rows["demo_mom"]["engine"], "rqalpha")
        self.assertEqual(rows["demo_mom"]["source"], "created")
        self.assertEqual(rows["jq-demo"]["engine"], "jq")
        self.assertEqual(rows["b1"]["source"], "scanned")
        self.assertEqual(rows["b1"]["ref_type"], "batch_strategy")
        self.assertEqual(rows["b1"]["classification"], "runnable")

    def test_classification_follow_batch_rescan(self):
        self.db.replace_into(
            "batch_strategies",
            ["id", "source_path", "folder", "name", "ext", "file_size",
             "classification", "reasons", "features", "scanned_at", "updated_at"],
            ("b2", "/corpus/b.py", "", "b", ".py", 10, "runnable", "[]", "{}",
             "2026-12-15T00:00:00", "2026-12-15T00:00:00"))
        self._sync()
        self.db.execute("UPDATE batch_strategies SET classification='unsupported'"
                        " WHERE id='b2'")
        self._sync()
        row = self.db.fetchone("SELECT classification FROM strategies"
                               " WHERE ref_id='b2'")
        self.assertEqual(row["classification"], "unsupported")

    def test_engine_detection(self):
        from app.batch.registry import detect_engine
        self.assertEqual(detect_engine("def initialize(context):\n    pass\n"), "jq")
        self.assertEqual(detect_engine("from jqdata import *\ndef initialize(c): pass\n"), "jq")
        self.assertEqual(
            detect_engine("from rqalpha.api import *\ndef init(c): pass\n"), "rqalpha")
        self.assertEqual(detect_engine("print(1)\n"), "rqalpha")   # 兜底
        self.assertEqual(
            detect_engine("x = load_jq_strategy('/a.py')"), "jq")  # 标记优先

    def test_get_by_id_and_resolve_source(self):
        from app.batch import registry
        # workspace_file：登记 → get_by_id → resolve_source 返回源码
        code = "from rqalpha.api import *\ndef init(context): pass\n"
        (self.base / "strategies" / "rs_ws.py").write_text(code, encoding="utf-8")
        self._sync()
        ws_id = self.db.fetchone(
            "SELECT id FROM strategies WHERE ref_id='rs_ws'")["id"]
        self.assertEqual(registry.get_by_id(self.db, ws_id)["ref_id"], "rs_ws")
        self.assertIsNone(registry.get_by_id(self.db, "no-such-id"))
        resolved = registry.resolve_source(self.db, ws_id)
        self.assertEqual(resolved["engine"], "rqalpha")
        self.assertEqual(resolved["code"], code)

        # batch_strategy：语料文件可读
        src = self.base / "corpus" / "rs.txt"
        src.parent.mkdir()
        src.write_text("from jqdata import *\ndef initialize(context): pass\n",
                       encoding="utf-8")
        self.db.replace_into(
            "batch_strategies",
            ["id", "source_path", "folder", "name", "ext", "file_size",
             "classification", "reasons", "features", "scanned_at", "updated_at"],
            ("rs_b", str(src), "corpus", "rs", ".txt", src.stat().st_size,
             "runnable", "[]", "{}", "2026-12-15T00:00:00", "2026-12-15T00:00:00"))
        self._sync()
        b_id = self.db.fetchone(
            "SELECT id FROM strategies WHERE ref_id='rs_b'")["id"]
        resolved = registry.resolve_source(self.db, b_id)
        self.assertEqual(resolved["engine"], "jq")
        self.assertIn("def initialize(context)", resolved["code"])

        # 源码文件缺失 → 统一 LookupError（工作台/语料两处转换点）
        (self.base / "strategies" / "rs_ws.py").unlink()
        with self.assertRaises(LookupError):
            registry.resolve_source(self.db, ws_id)
        self.db.execute(
            "UPDATE batch_strategies SET source_path=? WHERE id='rs_b'",
            (str(self.base / "gone.txt"),))
        with self.assertRaises(LookupError):
            registry.resolve_source(self.db, b_id)

    def test_scan_corpus_upserts_registry(self):
        corpus = self.base / "corpus"
        corpus.mkdir()
        (corpus / "s1.py").write_text(
            "from jqdata import *\ndef initialize(context): pass\n"
            "def handle_data(context, data): pass\n", encoding="utf-8")
        from app.batch.inventory import scan_corpus
        scan_corpus(str(corpus), db_config_dict=None)
        rows = self.db.fetchall(
            "SELECT * FROM strategies WHERE source='scanned'")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["ref_type"], "batch_strategy")
        self.assertEqual(rows[0]["engine"], "jq")
        batch_row = self.db.fetchone(
            "SELECT classification FROM batch_strategies")
        self.assertEqual(rows[0]["classification"], batch_row["classification"])
        # 重扫幂等：sha256 未变跳过入库，登记表无重复行
        stats2 = scan_corpus(str(corpus), db_config_dict=None)
        self.assertEqual(stats2["unchanged"], 1)
        self.assertEqual(stats2["new"], 0)
        self.assertEqual(len(self.db.fetchall(
            "SELECT id FROM strategies WHERE source='scanned'")), 1)
        self.assertEqual(len(self.db.fetchall(
            "SELECT id FROM batch_strategies")), 1)

    def test_registry_failure_does_not_break_scan(self):
        from unittest import mock
        corpus = self.base / "corpus"
        corpus.mkdir()
        (corpus / "s1.py").write_text(
            "from jqdata import *\ndef initialize(context): pass\n",
            encoding="utf-8")
        from app.batch import registry
        from app.batch.inventory import scan_corpus
        with mock.patch.object(registry, "upsert_from_batch_row",
                               side_effect=RuntimeError("boom")):
            with self.assertLogs("app.batch.inventory",
                                 level="WARNING") as cm:
                stats = scan_corpus(str(corpus), db_config_dict=None)
        self.assertEqual(stats["errors"], 0)
        self.assertEqual(stats["new"], 1)
        self.assertEqual(len(self.db.fetchall(
            "SELECT id FROM batch_strategies")), 1)
        self.assertTrue(any("registry upsert failed" in l for l in cm.output))

    # ---------- 终审 I-1：sync 不得覆写工作区行既有 classification ----------

    JQ_FILE = "from jqdata import *\ndef initialize(context): pass\n"

    def test_sync_preserves_workspace_classification(self):
        # import 端点按 static_scan 落定 classification（如 not_strategy/
        # unsupported）；sync 工作区分支对已存在行必须保留该值——默认
        # "runnable" 无条件覆写会让 validate_strategy_ids 放行不可运行策略
        (self.base / "strategies" / "imp_probe.py").write_text(
            self.JQ_FILE, encoding="utf-8")
        from app.batch.registry import upsert_registry
        sid = upsert_registry(self.db, name="imp_probe", source="imported",
                              engine="jq", ref_type="workspace_file",
                              ref_id="imp_probe",
                              classification="not_strategy")
        stats = self._sync()
        row = self.db.fetchone(
            "SELECT classification, source FROM strategies WHERE id = ?",
            (sid,))
        self.assertEqual(row["classification"], "not_strategy")
        self.assertEqual(row["source"], "imported")
        self.assertEqual(stats["updated"], 0)  # 全同 → updated_at 防抖不动

    def test_sync_updates_engine_but_keeps_classification(self):
        # 防矫枉过正：engine 变化仍要更新该行；classification 仍保留
        path = self.base / "strategies" / "flip.py"
        path.write_text("from rqalpha.api import *\n"
                        "def init(context): pass\n"
                        "def handle_bar(context, bar_dict): pass\n",
                        encoding="utf-8")
        self._sync()
        self.db.execute(
            "UPDATE strategies SET classification='unsupported'"
            " WHERE ref_type = 'workspace_file' AND ref_id = 'flip'")
        path.write_text("# jq wrapper\nload_jq_strategy\n"
                        "def initialize(context): pass\n", encoding="utf-8")
        stats = self._sync()
        row = self.db.fetchone(
            "SELECT engine, classification FROM strategies"
            " WHERE ref_type = 'workspace_file' AND ref_id = 'flip'")
        self.assertEqual(row["engine"], "jq")               # 变化照常更新
        self.assertEqual(row["classification"], "unsupported")  # 判定保留
        self.assertEqual(stats["updated"], 1)


if __name__ == "__main__":
    unittest.main()