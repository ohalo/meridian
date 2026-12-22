# -*- coding: utf-8 -*-
"""paper 账户统一策略 id 测试：登记表 id 建账户 / 旧 payload 兼容 /
源码解析 / 执行模式校验 / 迁移回填。

Fixture 综合 test_paper_trading（tmp + Flask app context）与
test_strategy_registry（BACKTEST_BATCH_DB_PATH 指 tmp）两种模式：
登记表数据（batch.sqlite3）与 paper 库（paper.sqlite3）都落 tmp，
不写仓库 .local_storage；不启动 APScheduler、不触发 cron。
"""
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

from flask import Flask

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

_JQ_CODE = "from jqdata import *\ndef initialize(context): pass\n"
_RQ_CODE = "from rqalpha.api import *\ndef init(context): pass\n"

# 旧版 paper_accounts DDL（统一 id 之前）：无 strategy_uuid / 执行模式列
_OLD_ACCOUNTS_DDL_SQLITE = """
CREATE TABLE IF NOT EXISTS paper_accounts (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    strategy_id TEXT NOT NULL,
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
    status TEXT NOT NULL DEFAULT 'running',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""


class PaperUnifiedStrategyTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self._old_env = {k: os.environ.get(k) for k in
                         ("BACKTEST_BASE_DIR", "BACKTEST_BATCH_DB_PATH",
                          "BACKTEST_PAPER_DB_PATH")}
        os.environ["BACKTEST_BASE_DIR"] = str(self.base)
        os.environ["BACKTEST_BATCH_DB_PATH"] = str(self.base / "batch.sqlite3")
        os.environ["BACKTEST_PAPER_DB_PATH"] = str(self.base / "paper.sqlite3")
        (self.base / "strategies").mkdir()

        # get_db_connection / _storage_dirs 依赖 current_app——推送 Flask context
        app = Flask(__name__)
        app.config.update(DB_TYPE="sqlite",
                          BACKTEST_BASE_DIR=str(self.base),
                          RQALPHA_BUNDLE_PATH=str(self.base / "bundle"),
                          TESTING=True)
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

    # ---------- fixture 帮助 ----------

    def _register_workspace(self, stem: str, code: str = _RQ_CODE) -> str:
        """写工作台策略文件 + 登记入册，返回统一 id。"""
        from app.backtest.services.runner import save_strategy
        save_strategy(stem, code)
        from app.batch.db import batch_transaction
        from app.batch.registry import detect_engine, upsert_registry
        with batch_transaction() as db:
            return upsert_registry(db, name=stem, source="created",
                                   engine=detect_engine(code),
                                   ref_type="workspace_file", ref_id=stem)

    def _make_scanned(self, row_id: str,
                      classification: str = "runnable") -> str:
        """造 batch_strategies 行（语料文件）+ 登记入册，返回统一 id。"""
        from app.batch.db import batch_transaction
        from app.batch.registry import upsert_registry
        src = self.base / "corpus" / f"{row_id}.py"
        src.parent.mkdir(parents=True, exist_ok=True)
        src.write_text(_JQ_CODE, encoding="utf-8")
        with batch_transaction() as db:
            db.replace_into(
                "batch_strategies",
                ["id", "source_path", "folder", "name", "ext", "file_size",
                 "classification", "reasons", "features", "scanned_at",
                 "updated_at"],
                (row_id, str(src), "corpus", row_id, ".py", src.stat().st_size,
                 classification, "[]", "{}", "2026-12-15T00:00:00",
                 "2026-12-15T00:00:00"))
            return upsert_registry(db, name=row_id, source="scanned",
                                   engine="jq", ref_type="batch_strategy",
                                   ref_id=row_id,
                                   classification=classification)

    # ---------- 用例 ----------

    def test_create_with_strategy_uuid_batch(self):
        from app.paper.service import PaperService, PaperServiceError
        uid = self._make_scanned("bs1")
        account = PaperService().create_account({
            "name": "扫描策略账户",
            "strategy_uuid": uid,
            "initial_capital": 100000,
            "start_date": "2026-01-05",
        })
        self.assertEqual(account["strategy_uuid"], uid)
        # batch_strategy → strategy_id 回填为物化包装 stem jq_<ref_id>
        # （replay_account 按 strategies/<strategy_id>.py 查找包装体）
        self.assertEqual(account["strategy_id"], "jq_bs1")
        # 执行模式列默认值（本计划只写入不消费）
        self.assertEqual(account["execution_mode"], "daily")
        self.assertEqual(account["minute_interval"], 1)
        self.assertEqual(account["window_start"], "09:15")
        self.assertEqual(account["window_end"], "15:30")
        self.assertEqual(account["snapshot_interval_sec"], 5)

        # 创建即物化：包装体（含 JQ_MARKER）+ jq_sources txt 与语料一致
        from app.paper.jq_replay import is_jq_strategy_code
        wrapper_path = self.base / "strategies" / "jq_bs1.py"
        txt_path = self.base / "strategies" / "jq_sources" / "jq_bs1.txt"
        self.assertTrue(wrapper_path.is_file())
        self.assertTrue(
            is_jq_strategy_code(wrapper_path.read_text(encoding="utf-8")))
        self.assertEqual(txt_path.read_text(encoding="utf-8"), _JQ_CODE)

        # 不存在的统一 id → 拒绝
        with self.assertRaises(PaperServiceError):
            PaperService().create_account({
                "name": "x", "strategy_uuid": "no-such-uuid",
                "initial_capital": 100000, "start_date": "2026-01-05"})

    def test_create_rejects_unreadable_source(self):
        """batch 策略源文件不可读 → 物化 fail-fast（PaperServiceError）。"""
        from app.paper.service import PaperService, PaperServiceError
        uid = self._make_scanned("bs_gone")
        (self.base / "corpus" / "bs_gone.py").unlink()
        with self.assertRaises(PaperServiceError):
            PaperService().create_account({
                "name": "x", "strategy_uuid": uid,
                "initial_capital": 100000, "start_date": "2026-01-05"})
        # 无残留：fail-fast 发生在物化写盘之前
        self.assertFalse((self.base / "strategies" / "jq_bs_gone.py").exists())
        self.assertFalse(
            (self.base / "strategies" / "jq_sources" / "jq_bs_gone.txt").exists())

    def test_rematerialize_when_wrapper_missing(self):
        """txt 在、包装体被删 → load 重物化（幂等比对要求两文件齐全）。"""
        from app.paper import strategy_source
        from app.paper.jq_replay import is_jq_strategy_code
        from app.paper.service import PaperService
        uid = self._make_scanned("bs_wrap")
        PaperService().create_account({
            "name": "x", "strategy_uuid": uid,
            "initial_capital": 100000, "start_date": "2026-01-05"})
        wrapper_path = self.base / "strategies" / "jq_bs_wrap.py"
        txt_path = self.base / "strategies" / "jq_sources" / "jq_bs_wrap.txt"
        self.assertTrue(wrapper_path.is_file())
        wrapper_path.unlink()  # 模拟包装体被误删

        code = strategy_source.load_code_for_account({"strategy_uuid": uid})
        self.assertTrue(wrapper_path.is_file())  # 已重物化
        self.assertTrue(is_jq_strategy_code(code))
        self.assertEqual(txt_path.read_text(encoding="utf-8"), _JQ_CODE)

    def test_create_legacy_strategy_id_still_works(self):
        from app.paper.service import PaperService, PaperServiceError
        # 已登记的工作台策略 → strategy_uuid 自动补上
        uid = self._register_workspace("legacy_ws")
        account = PaperService().create_account({
            "name": "旧账户", "strategy_id": "legacy_ws",
            "initial_capital": 100000, "start_date": "2026-01-05"})
        self.assertEqual(account["strategy_id"], "legacy_ws")
        self.assertEqual(account["strategy_uuid"], uid)

        # workspace_file uuid 建账户 → strategy_id 回填 stem
        # （resolve_source 完成存在性校验 + 取 ref_id，别盲插）
        acct_ws = PaperService().create_account({
            "name": "workspace 账户", "strategy_uuid": uid,
            "initial_capital": 100000, "start_date": "2026-01-05"})
        self.assertEqual(acct_ws["strategy_id"], "legacy_ws")
        self.assertEqual(acct_ws["strategy_uuid"], uid)

        # 内置策略（无工作台文件、永不入册）→ uuid 保持 None，创建仍成功
        account2 = PaperService().create_account({
            "name": "内置账户", "strategy_id": "demo",
            "initial_capital": 100000, "start_date": "2026-01-05"})
        self.assertIsNone(account2["strategy_uuid"])

        # 两者都不填 → 拒绝
        with self.assertRaises(PaperServiceError):
            PaperService().create_account({
                "name": "x", "initial_capital": 100000,
                "start_date": "2026-01-05"})

    def test_create_rejects_unrunnable_batch(self):
        from app.paper.service import PaperService, PaperServiceError
        uid = self._make_scanned("bs_bad", classification="unsupported")
        with self.assertRaises(PaperServiceError):
            PaperService().create_account({
                "name": "x", "strategy_uuid": uid,
                "initial_capital": 100000, "start_date": "2026-01-05"})

    def test_strategy_source_resolution(self):
        from app.paper import strategy_source

        # workspace 账户 → 工作台文件内容
        ws_code = _RQ_CODE + "# ws marker\n"
        ws_uid = self._register_workspace("src_ws", code=ws_code)
        acct_ws = {"strategy_uuid": ws_uid, "strategy_id": "src_ws"}
        self.assertEqual(strategy_source.load_code_for_account(acct_ws), ws_code)
        self.assertEqual(strategy_source.engine_for_account(acct_ws), "rqalpha")

        # batch 账户（active_version=0）→ 物化包装体（含 JQ_MARKER），
        # engine 内容分流据此走 jq_replay；txt 与语料一致
        from app.paper.jq_replay import is_jq_strategy_code
        b_uid = self._make_scanned("src_b")
        acct_b = {"strategy_uuid": b_uid, "strategy_id": "jq_src_b"}
        txt_path = self.base / "strategies" / "jq_sources" / "jq_src_b.txt"
        wrapper_path = self.base / "strategies" / "jq_src_b.py"
        code = strategy_source.load_code_for_account(acct_b)
        self.assertTrue(is_jq_strategy_code(code))
        self.assertIn("load_jq_strategy", code)
        self.assertEqual(txt_path.read_text(encoding="utf-8"), _JQ_CODE)
        self.assertEqual(strategy_source.engine_for_account(acct_b), "jq")

        # 语料文件变更 → 再 load：txt 跟踪更新（仍 active_version=0）
        new_corpus = _JQ_CODE + "# corpus edit\n"
        (self.base / "corpus" / "src_b.py").write_text(new_corpus,
                                                       encoding="utf-8")
        strategy_source.load_code_for_account(acct_b)
        self.assertEqual(txt_path.read_text(encoding="utf-8"), new_corpus)

        # active_version>0 → 生效版本文件优先于语料
        from app.batch.db import batch_transaction
        ver_file = self.base / "versions" / "v2.py"
        ver_file.parent.mkdir()
        ver_file.write_text("# version 2 code\n", encoding="utf-8")
        with batch_transaction() as db:
            db.execute("UPDATE batch_strategies SET active_version = 2"
                       " WHERE id = 'src_b'")
            db.replace_into(
                "strategy_versions",
                ["id", "strategy_id", "version", "source_path", "sha256",
                 "author", "change_note", "created_at"],
                ("v2", "src_b", 2, str(ver_file), "x" * 64, "agent", "",
                 "2026-12-15T00:00:00"))
        code_v2 = strategy_source.load_code_for_account(acct_b)
        self.assertEqual(txt_path.read_text(encoding="utf-8"),
                         "# version 2 code\n")
        self.assertTrue(is_jq_strategy_code(code_v2))

        # 幂等：源未变再 load → txt/包装体都不重写（mtime 不变）
        txt_mtime = txt_path.stat().st_mtime_ns
        wrapper_mtime = wrapper_path.stat().st_mtime_ns
        strategy_source.load_code_for_account(acct_b)
        self.assertEqual(txt_path.stat().st_mtime_ns, txt_mtime)
        self.assertEqual(wrapper_path.stat().st_mtime_ns, wrapper_mtime)

        # 无 uuid → 旧语义（load_strategy 读工作台文件）
        acct_legacy = {"strategy_id": "src_ws"}
        self.assertEqual(strategy_source.load_code_for_account(acct_legacy),
                         ws_code)
        self.assertEqual(strategy_source.engine_for_account(acct_legacy),
                         "rqalpha")

    def test_create_rejects_bad_mode(self):
        from app.paper.service import PaperService, PaperServiceError
        uid = self._make_scanned("bs_mode")
        base_payload = {"name": "m", "strategy_uuid": uid,
                        "initial_capital": 100000, "start_date": "2026-01-05"}
        for bad in ({"execution_mode": "hourly"},
                    {"minute_interval": 7},
                    {"window_start": "25:00"},
                    {"window_end": "99:99"},
                    {"snapshot_interval_sec": "abc"}):
            with self.assertRaises(PaperServiceError, msg=str(bad)):
                PaperService().create_account({**base_payload, **bad})

        # 合法分钟级参数 → 落库
        account = PaperService().create_account({
            **base_payload,
            "execution_mode": "minute", "minute_interval": 5,
            "window_start": "09:30", "window_end": "14:55",
            "snapshot_interval_sec": 10})
        self.assertEqual(account["execution_mode"], "minute")
        self.assertEqual(account["minute_interval"], 5)
        self.assertEqual(account["window_start"], "09:30")
        self.assertEqual(account["window_end"], "14:55")
        self.assertEqual(account["snapshot_interval_sec"], 10)

        # snapshot_interval_sec 下限 3 秒
        account2 = PaperService().create_account({
            **base_payload, "snapshot_interval_sec": 1})
        self.assertEqual(account2["snapshot_interval_sec"], 3)

    def test_create_rejects_bad_benchmark(self):
        """benchmark 白名单（与 config.yml 注入面同源，T2-I1）——建户即拒，
        不留到重放期才炸线程。入口先 strip，故用例取 strip 后仍越界的值。"""
        from app.paper.service import PaperService, PaperServiceError
        uid = self._make_scanned("bs_bench")
        base_payload = {"name": "m", "strategy_uuid": uid,
                        "initial_capital": 100000, "start_date": "2026-01-05"}
        for bad in ("000300:XSHG", "a" * 17, "a b", "#comment",
                    "000300\n.XSHG"):   # 内嵌换行（strip 去不掉）
            with self.assertRaises(PaperServiceError, msg=str(bad)):
                PaperService().create_account(
                    {**base_payload, "benchmark": bad})
        # 合法值落库；缺省 → None（重放期回落 DEFAULT_BENCHMARK）
        account = PaperService().create_account(
            {**base_payload, "benchmark": "000905.XSHG"})
        self.assertEqual(account["benchmark"], "000905.XSHG")
        account2 = PaperService().create_account(base_payload)
        self.assertIsNone(account2["benchmark"])

    def test_migration_backfills_uuid(self):
        uid = self._register_workspace("mig_ws")
        # 造旧 schema paper 库 + 一条无 uuid 的旧账户行
        paper_path = self.base / "paper.sqlite3"
        conn = sqlite3.connect(str(paper_path))
        conn.executescript(_OLD_ACCOUNTS_DDL_SQLITE)
        conn.execute(
            """INSERT INTO paper_accounts
               (id, name, strategy_id, initial_capital, cash, start_date,
                price_mode, commission_rate, min_commission, stamp_tax_rate,
                slippage_bp, t_plus_one, lot_size, benchmark, status,
                created_at, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            ("acct_old", "旧账户", "mig_ws", 100000.0, 100000.0,
             "2026-01-05", "close", 0.0003, 5.0, 0.0, 0.0, 1, 100,
             "000300.XSHG", "running", "2026-12-01T00:00:00",
             "2026-12-01T00:00:00"))
        conn.commit()
        conn.close()

        # 触发 init → 迁移：补列 + 按 workspace_file 映射回填 uuid
        from app.paper.db import paper_transaction
        with paper_transaction() as db:
            row = db.fetchone(
                "SELECT * FROM paper_accounts WHERE id = 'acct_old'")
            uuid_after = row["strategy_uuid"]
            mode_after = row["execution_mode"]
            interval_after = row["minute_interval"]
            ws_after = row["window_start"]
            we_after = row["window_end"]
            snap_after = row["snapshot_interval_sec"]
        self.assertEqual(uuid_after, uid)
        # 新列默认值
        self.assertEqual(mode_after, "daily")
        self.assertEqual(interval_after, 1)
        self.assertEqual(ws_after, "09:15")
        self.assertEqual(we_after, "15:30")
        self.assertEqual(snap_after, 5)

        # 幂等：重复迁移不报错、uuid 不变
        with paper_transaction() as db:
            row2 = db.fetchone(
                "SELECT * FROM paper_accounts WHERE id = 'acct_old'")
            uuid_after2 = row2["strategy_uuid"]
        self.assertEqual(uuid_after2, uid)


if __name__ == "__main__":
    unittest.main()