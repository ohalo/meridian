# -*- coding: utf-8 -*-
"""策略版本库测试（AI 自修复闭环的持久层）。

设计：修复代码写入 .local_storage/strategy_versions/<id>/vN.py，
batch_strategies.active_version 指向生效版本；语料原始文件只读不动。
版本行含 author/change_note/sha256/created_at——「什么时候的代码」可查。
"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

_SIMPLE_JQ_SOURCE = """\
from jqdata import *

def initialize(context):
    g.security = '510310.XSHG'
    set_benchmark('000300.XSHG')

def handle_data(context, data):
    order_value(g.security, 10000)
"""

_FIXED_SOURCE = """\
from jqdata import *

def initialize(context):
    g.security = '510300.XSHG'
    set_benchmark('000985.XSHG')

def handle_data(context, data):
    order_value(g.security, 10000)
"""


class StrategyVersionsTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.base_dir = Path(self._tmp.name)
        self._old_env = os.environ.get("BACKTEST_BASE_DIR")
        os.environ["BACKTEST_BASE_DIR"] = str(self.base_dir)

        from flask import Flask
        app = Flask(__name__)
        app.config.update(DB_TYPE="sqlite",
                          BACKTEST_BASE_DIR=str(self.base_dir),
                          RQALPHA_BUNDLE_PATH=str(self.base_dir / "bundle"),
                          TESTING=True)
        self.app_ctx = app.app_context()
        self.app_ctx.push()

        from app.batch.db import batch_transaction, init_batch_database
        from app.database import get_db_connection
        with get_db_connection("batch") as db:
            init_batch_database(db)

        self.strategy_id = "test_strategy_v1"
        source = self.base_dir / "src" / "测试策略.txt"
        source.parent.mkdir(parents=True, exist_ok=True)
        source.write_text(_SIMPLE_JQ_SOURCE, encoding="utf-8")
        with batch_transaction() as db:
            db.replace_into(
                "batch_strategies",
                ["id", "source_path", "folder", "name", "ext", "file_size",
                 "classification", "reasons", "features", "scanned_at",
                 "updated_at"],
                (self.strategy_id, str(source), "src", "测试策略", ".txt",
                 source.stat().st_size, "runnable", "[]",
                 json.dumps({"benchmark": "000300.XSHG", "order_cost": None}),
                 "2026-12-15T00:00:00", "2026-12-15T00:00:00"))
        self.source = source

    def tearDown(self):
        self.app_ctx.pop()
        if self._old_env is None:
            os.environ.pop("BACKTEST_BASE_DIR", None)
        else:
            os.environ["BACKTEST_BASE_DIR"] = self._old_env

    def _row(self):
        from app.batch.db import batch_transaction
        with batch_transaction() as db:
            row = db.fetchone(
                "SELECT * FROM batch_strategies WHERE id=?",
                (self.strategy_id,))
        return dict(row) if row else None

    def test_apply_fix_creates_version_file_and_activates(self):
        from app.batch import versions
        info = versions.apply_strategy_fix(self.strategy_id, _FIXED_SOURCE,
                                           "修复：标的换成 510300")
        self.assertEqual(info["version"], 1)
        vpath = Path(info["source_path"])
        self.assertTrue(vpath.exists())
        self.assertEqual(vpath.read_text(encoding="utf-8"), _FIXED_SOURCE)
        self.assertIn("strategy_versions", str(vpath))
        row = self._row()
        self.assertEqual(int(row["active_version"]), 1)
        # 语料原始文件只读不动
        self.assertEqual(self.source.read_text(encoding="utf-8"),
                         _SIMPLE_JQ_SOURCE)
        self.assertEqual(row["source_path"], str(self.source))

    def test_second_fix_increments_version(self):
        from app.batch import versions
        versions.apply_strategy_fix(self.strategy_id, _FIXED_SOURCE, "v1")
        info2 = versions.apply_strategy_fix(self.strategy_id,
                                            _SIMPLE_JQ_SOURCE, "v2 回退")
        self.assertEqual(info2["version"], 2)
        self.assertEqual(int(self._row()["active_version"]), 2)

    def test_effective_source_resolution(self):
        from app.batch import versions
        from app.batch.db import batch_transaction
        row0 = self._row()
        with batch_transaction() as db:
            self.assertEqual(versions.effective_source_path(db, row0),
                             self.source)
        versions.apply_strategy_fix(self.strategy_id, _FIXED_SOURCE, "v1")
        row1 = self._row()
        with batch_transaction() as db:
            eff = versions.effective_source_path(db, row1)
        self.assertNotEqual(eff, self.source)
        self.assertTrue(eff.exists())

    def test_list_and_get_version_history(self):
        from app.batch import versions
        versions.apply_strategy_fix(self.strategy_id, _FIXED_SOURCE,
                                    "第一次修复")
        versions.apply_strategy_fix(self.strategy_id, _SIMPLE_JQ_SOURCE,
                                    "回退原版")
        hist = versions.list_versions(self.strategy_id)
        self.assertEqual([h["version"] for h in hist], [1, 2])
        self.assertEqual(hist[0]["change_note"], "第一次修复")
        self.assertTrue(hist[0]["created_at"])
        self.assertEqual(hist[0]["author"], "agent")
        src2 = versions.get_version_source(self.strategy_id, 2)
        self.assertEqual(src2, _SIMPLE_JQ_SOURCE)

    def test_features_refreshed_from_fixed_source(self):
        from app.batch import versions
        versions.apply_strategy_fix(self.strategy_id, _FIXED_SOURCE, "改基准")
        feats = json.loads(self._row()["features"])
        self.assertEqual(feats.get("benchmark"), "000985.XSHG")

    def test_apply_fix_unknown_strategy_raises(self):
        from app.batch import versions
        with self.assertRaises(KeyError):
            versions.apply_strategy_fix("no_such_id", _FIXED_SOURCE, "x")


if __name__ == "__main__":
    unittest.main()