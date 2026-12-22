# -*- coding: utf-8 -*-
"""计划 C T4：三源统一报告 payload 解析层（app/report/sources.py）。

batch（batch_runs 行 + run_dir/extracted.json）/ workbench job（runs_index +
job 目录 extracted.json）/ paper（四表 + paper_positions_daily）归一为
{metrics, equity, trades, positions, target_positions, period, benchmark,
strategy_uuid, capabilities}。文件缺失/坏 JSON 降级不抛；记录不存在/未知源
LookupError。strategy_uuid = 统一策略登记表 uuid（T6 补登记键，查不到 →
None 禁造）。
"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

from flask import Flask

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def _resolve():
    from app.report.sources import resolve_report_payload
    return resolve_report_payload


_EXTRACTED_FULL = {
    "summary": {
        "strategy_name": "双均线",  # 字符串——摊平后必须不进 metrics
        "benchmark": "000905.XSHG",  # 字符串——同上（基准走顶层 benchmark）
        "benchmark_symbol": "中证500",
        "start_date": "2026-01-05",
        "end_date": "2026-03-31",
        "total_returns": 0.05,
        "annualized_returns": 0.31,
        "max_drawdown": -0.034,
        "sharpe": 1.21,
        "win_rate": 0.55,
        "avg_daily_turnover": 0.12,
    },
    "equity": {
        "dates": ["2026-01-05", "2026-01-06"],
        "nav": [1.0, 1.02],
        "returns": [0.0, 0.02],
        "benchmark_nav": [1.0, 0.99],
    },
    "trades": [{"date": "2026-01-05", "side": "buy",
                "order_book_id": "510300.XSHG", "price": 4.0,
                "quantity": 100}],
    "positions": [{"date": "2026-01-06", "security": "510300.XSHG",
                   "market_value": 408000.0, "weight": 0.4}],
}

# 工作台 job 形态：extractor 产物无 positions 键（extract_result 不写）
_JOB_EXTRACTED = {k: v for k, v in _EXTRACTED_FULL.items()
                  if k != "positions"}


class _Base(unittest.TestCase):
    """tmp base_dir + env/Flask ctx 精确存档恢复（T1/T2 先例红线）。"""

    ENV_KEYS = ("BACKTEST_BASE_DIR", "BACKTEST_PAPER_DB_PATH",
                "BACKTEST_BATCH_DB_PATH", "DB_TYPE")

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.base_dir = Path(self._tmp.name)
        self._old_env = {k: os.environ.get(k) for k in self.ENV_KEYS}
        os.environ["BACKTEST_BASE_DIR"] = str(self.base_dir)
        os.environ["BACKTEST_PAPER_DB_PATH"] = str(self.base_dir / "paper.sqlite3")
        os.environ["BACKTEST_BATCH_DB_PATH"] = str(self.base_dir / "batch.sqlite3")
        os.environ["DB_TYPE"] = "sqlite"
        self.app = Flask(__name__)
        self.app.config.update(DB_TYPE="sqlite",
                               BACKTEST_BASE_DIR=str(self.base_dir),
                               TESTING=True)
        self.app_ctx = self.app.app_context()
        self.app_ctx.push()

    def tearDown(self):
        self.app_ctx.pop()
        for k, v in self._old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self._tmp.cleanup()

    # ---------- batch ----------

    def _seed_registry(self, ref_id, ref_type="batch_strategy", *,
                       uuid=None, name=None):
        """登记表（strategies）种一行并返回 uuid。

        uuid 缺省 = upsert_registry 生成；显式给定 → 直插该行（paper
        去规范化 uuid 校验用例需要已知主键）。batch_transaction 幂等
        建表（含 init_registry）。
        """
        from app.batch.db import batch_transaction
        if uuid:
            with batch_transaction() as db:
                db.execute(
                    """INSERT OR REPLACE INTO strategies
                       (id, name, source, engine, ref_type, ref_id,
                        classification, created_at, updated_at)
                       VALUES (?,?,?,?,?,?,'runnable',?,?)""",
                    (uuid, name or ref_id, "test", "rqalpha", ref_type,
                     ref_id, "2026-12-19T00:00:00", "2026-12-19T00:00:00"))
            return uuid
        from app.batch.registry import upsert_registry
        with batch_transaction() as db:
            return upsert_registry(
                db, name=name or ref_id,
                source="scanned" if ref_type == "batch_strategy" else "created",
                engine="jq" if ref_type == "batch_strategy" else "rqalpha",
                ref_type=ref_type, ref_id=ref_id)

    def _seed_batch_run(self, run_id="run-1", *, run_dir=None,
                        extracted_mode="full", benchmark="000300.XSHG",
                        start_date="2026-01-01", end_date="2026-03-31",
                        strategy_id="s1"):
        """batch_runs 行 +（可选）run_dir/extracted.json。返回 run_dir。"""
        from app.batch.db import batch_transaction
        with batch_transaction():  # 幂等建表
            pass
        target_dir = self.base_dir / f"batch_job_{run_id}"
        if extracted_mode == "missing_dir":
            dir_value = None
        else:
            target_dir.mkdir(parents=True, exist_ok=True)
            dir_value = str(target_dir)
        if run_dir is not None:
            dir_value, target_dir = run_dir, Path(run_dir)
        if extracted_mode == "full":
            (target_dir / "extracted.json").write_text(
                json.dumps(_EXTRACTED_FULL, ensure_ascii=False),
                encoding="utf-8")
        elif extracted_mode == "broken":
            target_dir.mkdir(parents=True, exist_ok=True)
            (target_dir / "extracted.json").write_text("{oops", encoding="utf-8")
        metrics_cols = ["id", "strategy_id", "run_dir", "status",
                        "start_date", "end_date", "benchmark", "cash",
                        "total_return", "annual_return", "max_drawdown",
                        "sharpe", "win_rate", "trade_count", "run_seconds",
                        "started_at", "finished_at"]
        with batch_transaction() as db:
            db.replace_into(
                "batch_runs", metrics_cols,
                (run_id, strategy_id, dir_value, "success",
                 start_date, end_date, benchmark, 1000000.0,
                 0.0523, 0.31, -0.034, 1.25, 0.55, 12, 41.0,
                 "2026-12-17T00:00:00", "2026-12-17T00:01:00"))
        return target_dir

    # ---------- job ----------

    def _seed_job(self, job_id="jobrpt0001", *, extracted_mode="full",
                  meta_benchmark="000905.XSHG"):
        """runs/<date>/<job_id> + runs_index 索引 + job_meta.json +
        extracted.json（无 positions 键——工作台 extractor 原生形态）。"""
        from app.backtest.services.runner import (write_job_index,
                                                  write_job_meta,
                                                  write_status)
        job_dir = self.base_dir / "runs" / "2026-12-17" / job_id
        job_dir.mkdir(parents=True, exist_ok=True)
        write_job_index(job_id, job_dir)
        write_status(job_dir, "FINISHED")
        write_job_meta(job_dir, strategy_id="strat-1",
                       start_date="2026-02-01", end_date="2026-04-30",
                       cash=1000000, benchmark=meta_benchmark,
                       frequency="1d", code_sha256="deadbeef")
        if extracted_mode == "full":
            (job_dir / "extracted.json").write_text(
                json.dumps(_JOB_EXTRACTED, ensure_ascii=False),
                encoding="utf-8")
        elif extracted_mode == "broken":
            (job_dir / "extracted.json").write_text("[1,", encoding="utf-8")
        return job_dir

    # ---------- paper ----------

    def _seed_paper(self, account_id="acct-1", *, benchmark="000300.XSHG",
                    with_positions=True, with_trades=True, equity_rows=None,
                    strategy_id="strat-1", strategy_uuid=None):
        from app.paper.db import init_paper_database
        from app.database import get_db_connection
        rows = equity_rows if equity_rows is not None else [
            ("2026-12-10", 500000.0, 500000.0, 1000000.0, 0.0, 4000.0),
            ("2026-12-11", 400000.0, 650000.0, 1050000.0, 0.05, 4200.0),
            ("2026-12-12", 300000.0, 802500.0, 1102500.0, 0.1025, None),
        ]
        with get_db_connection("paper") as db:
            init_paper_database(db)
            db.execute(
                """INSERT INTO paper_accounts
                   (id, name, strategy_id, strategy_uuid, initial_capital,
                    cash, start_date, benchmark, status, created_at,
                    updated_at)
                   VALUES (?, '测试账户', ?, ?, 1000000, 300000,
                           '2026-12-10', ?, 'running',
                           '2026-12-10T09:00:00', '2026-12-12T15:30:00')""",
                (account_id, strategy_id, strategy_uuid, benchmark))
            for (td, cash, mv, tv, rp, bc) in rows:
                db.execute(
                    """INSERT INTO paper_equity
                       (account_id, trade_date, cash, market_value,
                        total_value, return_pct, benchmark_close)
                       VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    (account_id, td, cash, mv, tv, rp, bc))
            if with_trades:
                # 同日两笔、插入序（rowid 序）与 id 序相反：trades 输出
                # (trade_date, id) 有序性只能来自 ORDER BY（牙齿）
                db.execute(
                    """INSERT INTO paper_trades
                       (id, account_id, trade_date, order_book_id, side,
                        quantity, price, amount, fee, created_at)
                       VALUES ('t2', ?, '2026-12-11', '510500.XSHG', 'buy',
                               25000, 6.0, 150000, 4.5,
                               '2026-12-11T15:05:00')""", (account_id,))
                db.execute(
                    """INSERT INTO paper_trades
                       (id, account_id, trade_date, order_book_id, side,
                        quantity, price, amount, fee, created_at)
                       VALUES ('t1', ?, '2026-12-11', '510300.XSHG', 'buy',
                               100000, 3.5, 350000, 10.5,
                               '2026-12-11T15:00:00')""", (account_id,))
            if with_positions:
                # 插入序刻意乱序（跨日 + 同日内 order_book_id 均乱序）：
                # 输出有序性必须来自 ORDER BY 而非 rowid 巧合（牙齿）
                for row in [("2026-12-12", "510300.XSHG", 120000, 520000.0,
                             520000.0 / 1102500.0),
                            ("2026-12-11", "510500.XSHG", 25000, 150000.0,
                             150000.0 / 1050000.0),
                            ("2026-12-11", "510300.XSHG", 100000, 500000.0,
                             500000.0 / 1050000.0)]:
                    db.execute(
                        """INSERT INTO paper_positions_daily
                           (account_id, trade_date, order_book_id, quantity,
                            value, weight)
                           VALUES (?, ?, ?, ?, ?, ?)""",
                        (account_id,) + row)


class BatchSourceTest(_Base):
    def test_full_payload(self):
        self._seed_batch_run("run-full", extracted_mode="full")
        payload = _resolve()("batch", "run-full")
        self.assertEqual(
            set(payload.keys()),
            {"metrics", "equity", "trades", "positions", "target_positions",
             "period", "benchmark", "strategy_uuid", "capabilities"})
        # T6 补登记键：未登记策略 → null（禁造）
        self.assertIsNone(payload["strategy_uuid"])
        # metrics：summary 数字摊平 + 行数字列；字符串不进；重叠键行值优先
        m = payload["metrics"]
        self.assertAlmostEqual(m["total_returns"], 0.05)
        self.assertAlmostEqual(m["annualized_returns"], 0.31)
        self.assertAlmostEqual(m["avg_daily_turnover"], 0.12)
        self.assertAlmostEqual(m["total_return"], 0.0523)  # 行专属列
        self.assertAlmostEqual(m["sharpe"], 1.25)  # 行清洗值覆盖 summary
        self.assertNotIn("strategy_name", m)
        self.assertNotIn("benchmark_symbol", m)
        self.assertNotIn("start_date", m)
        # equity：三列原样（returns 不入契约）
        self.assertEqual(payload["equity"], {
            "dates": ["2026-01-05", "2026-01-06"],
            "nav": [1.0, 1.02],
            "benchmark_nav": [1.0, 0.99]})
        self.assertEqual(payload["trades"], _EXTRACTED_FULL["trades"])
        self.assertEqual(payload["positions"], _EXTRACTED_FULL["positions"])
        self.assertEqual(payload["target_positions"], [])
        self.assertEqual(payload["period"], ["2026-01-01", "2026-03-31"])
        self.assertEqual(payload["benchmark"], "000300.XSHG")  # 行优先
        self.assertEqual(payload["capabilities"],
                         {"positions": True, "target_positions": False})

    def test_benchmark_falls_back_to_summary(self):
        self._seed_batch_run("run-bench", extracted_mode="full",
                             benchmark=None)
        payload = _resolve()("batch", "run-bench")
        self.assertEqual(payload["benchmark"], "000905.XSHG")  # summary 兜底

    def test_missing_extracted_degrades(self):
        # run_dir 存在但 extracted.json 缺失 → metrics 仅剩行数字，
        # equity/trades/positions 空，不抛
        self._seed_batch_run("run-nofile", extracted_mode="missing_file")
        payload = _resolve()("batch", "run-nofile")
        self.assertAlmostEqual(payload["metrics"]["total_return"], 0.0523)
        self.assertNotIn("avg_daily_turnover", payload["metrics"])
        self.assertEqual(payload["equity"],
                         {"dates": [], "nav": [], "benchmark_nav": []})
        self.assertEqual(payload["trades"], [])
        self.assertEqual(payload["positions"], [])
        self.assertEqual(payload["capabilities"]["positions"], False)
        self.assertEqual(payload["benchmark"], "000300.XSHG")
        self.assertEqual(payload["period"], ["2026-01-01", "2026-03-31"])

    def test_broken_extracted_degrades(self):
        self._seed_batch_run("run-broken", extracted_mode="broken")
        payload = _resolve()("batch", "run-broken")
        self.assertEqual(payload["equity"]["dates"], [])
        self.assertEqual(payload["positions"], [])
        self.assertEqual(payload["capabilities"]["positions"], False)

    def test_empty_run_dir_degrades(self):
        # run_dir 为空（历史脏行）→ 整体降级不抛
        self._seed_batch_run("run-nodir", extracted_mode="missing_dir")
        payload = _resolve()("batch", "run-nodir")
        self.assertEqual(payload["equity"]["nav"], [])
        self.assertEqual(payload["benchmark"], "000300.XSHG")

    def test_run_not_found_raises_lookup(self):
        self._seed_batch_run("run-exists", extracted_mode="missing_file")
        with self.assertRaises(LookupError):
            _resolve()("batch", "run-never-exists")

    def test_missing_batch_runs_table_raises_lookup(self):
        # 未初始化 batch 库缺主表：缺表是「记录不可解析」，不是未知 500。
        # 变异红线：删 _resolve_batch 的缺表收敛分支 → 本例得到 OperationalError 必红。
        config = {"db_type": "sqlite",
                  "sqlite_path": str(self.base_dir / "uninit-batch.sqlite3")}
        with self.assertRaisesRegex(LookupError, "batch 库未初始化"):
            _resolve()("batch", "run-x", config)

    # ---------- strategy_uuid（T6 补登记键） ----------

    def test_strategy_uuid_corpus_registry(self):
        # 语料 run（strategy_id=batch_strategies.id）→ batch_strategy 登记 uuid
        uid = self._seed_registry("s1", "batch_strategy")
        self._seed_batch_run("run-uuid-1")
        payload = _resolve()("batch", "run-uuid-1")
        self.assertEqual(payload["strategy_uuid"], uid)

    def test_strategy_uuid_workspace_fallback(self):
        # 工作台 run（strategy_id=stem）→ workspace_file 登记 uuid
        uid = self._seed_registry("ws_mom", "workspace_file")
        self._seed_batch_run("run-uuid-2", strategy_id="ws_mom")
        payload = _resolve()("batch", "run-uuid-2")
        self.assertEqual(payload["strategy_uuid"], uid)

    def test_strategy_uuid_corpus_precedence(self):
        # 病态同 ref_id 双登记 → 语料登记优先（_RUN_NAME_SQL 同序）
        uid_ws = self._seed_registry("dup", "workspace_file")
        uid_bs = self._seed_registry("dup", "batch_strategy")
        self.assertNotEqual(uid_ws, uid_bs)
        self._seed_batch_run("run-uuid-3", strategy_id="dup")
        payload = _resolve()("batch", "run-uuid-3")
        self.assertEqual(payload["strategy_uuid"], uid_bs)

    def test_orphan_run_strategy_uuid_null(self):
        # 孤儿 run：strategy_id 未登记（策略已删/未登记）→ null 禁造
        self._seed_batch_run("run-uuid-4")
        payload = _resolve()("batch", "run-uuid-4")
        self.assertIsNone(payload["strategy_uuid"])


class JobSourceTest(_Base):
    def test_full_payload_no_positions(self):
        self._seed_job("jobfull01", extracted_mode="full")
        payload = _resolve()("job", "jobfull01")
        # 工作台 extractor 无 positions → 空 + capabilities False，不抛
        self.assertEqual(payload["positions"], [])
        self.assertEqual(payload["target_positions"], [])
        self.assertEqual(payload["capabilities"],
                         {"positions": False, "target_positions": False})
        m = payload["metrics"]
        self.assertAlmostEqual(m["sharpe"], 1.21)
        self.assertNotIn("strategy_name", m)
        self.assertNotIn("start_date", m)
        self.assertEqual(payload["equity"]["nav"], [1.0, 1.02])
        self.assertEqual(payload["trades"], _JOB_EXTRACTED["trades"])
        self.assertEqual(payload["period"], ["2026-01-05", "2026-03-31"])
        self.assertEqual(payload["benchmark"], "000905.XSHG")

    def test_period_falls_back_to_equity_dates(self):
        extracted = json.loads(json.dumps(_JOB_EXTRACTED))
        for k in ("start_date", "end_date"):
            extracted["summary"].pop(k)
        job_dir = self._seed_job("jobpf0001", extracted_mode="missing")
        (job_dir / "extracted.json").write_text(
            json.dumps(extracted, ensure_ascii=False), encoding="utf-8")
        payload = _resolve()("job", "jobpf0001")
        self.assertEqual(payload["period"], ["2026-01-05", "2026-01-06"])

    def test_missing_extracted_falls_back_to_meta(self):
        # extracted 缺失 → metrics={}、benchmark/period 走 job_meta.json
        self._seed_job("jobmeta1", extracted_mode="missing",
                       meta_benchmark="000300.XSHG")
        payload = _resolve()("job", "jobmeta1")
        self.assertEqual(payload["metrics"], {})
        self.assertEqual(payload["equity"],
                         {"dates": [], "nav": [], "benchmark_nav": []})
        self.assertEqual(payload["positions"], [])
        self.assertEqual(payload["benchmark"], "000300.XSHG")
        self.assertEqual(payload["period"], ["2026-02-01", "2026-04-30"])

    def test_broken_extracted_degrades(self):
        self._seed_job("jobbroken1", extracted_mode="broken")
        payload = _resolve()("job", "jobbroken1")
        self.assertEqual(payload["metrics"], {})
        self.assertEqual(payload["capabilities"]["positions"], False)

    def test_job_not_found_raises_lookup(self):
        self._seed_job("jobexists", extracted_mode="missing")
        with self.assertRaises(LookupError):
            _resolve()("job", "job-never-exists")
        # 非法字符 job_id：locate 拒绝 → 同样 LookupError
        with self.assertRaises(LookupError):
            _resolve()("job", "bad id!")

    # ---------- strategy_uuid（T6 补登记键） ----------

    def test_strategy_uuid_registered(self):
        # job_meta.strategy_id（=workspace stem）→ workspace_file 登记 uuid
        uid = self._seed_registry("strat-1", "workspace_file")
        self._seed_job("jobuuid01")
        payload = _resolve()("job", "jobuuid01")
        self.assertEqual(payload["strategy_uuid"], uid)

    def test_strategy_uuid_unregistered_null(self):
        # 未登记（策略已删/登记前旧 job）→ null 禁造
        self._seed_job("jobuuid02")
        payload = _resolve()("job", "jobuuid02")
        self.assertIsNone(payload["strategy_uuid"])

    def test_missing_base_dir_converges_lookup(self):
        # I-1：部署错配（BASE_DIR Flask config 与 env 双缺失）——
        # locate_job_dir 内部 _base_dir 抛 ValueError，解析层收敛为
        # LookupError（单一「取不到记录」契约）。env/ctx 精确还原。
        self.app_ctx.pop()
        old = os.environ.pop("BACKTEST_BASE_DIR", None)
        try:
            with self.assertRaises(LookupError):
                _resolve()("job", "jobwhatever")
        finally:
            if old is None:
                os.environ.pop("BACKTEST_BASE_DIR", None)
            else:
                os.environ["BACKTEST_BASE_DIR"] = old
            self.app_ctx.push()


class PaperSourceTest(_Base):
    def test_full_payload(self):
        self._seed_paper("acct-full")
        payload = _resolve()("paper", "acct-full")
        eq = payload["equity"]
        self.assertEqual(eq["dates"],
                         ["2026-12-10", "2026-12-11", "2026-12-12"])
        # nav：total_value 原值透传（前端 adapter 现口径不做归一）
        self.assertEqual(eq["nav"], [1000000.0, 1050000.0, 1102500.0])
        # benchmark_nav：benchmark_close 归一到基期 1.0（基期=首个非零有限
        # 值 4000.0；None 保持 None——RunReport.vue drawNav 同式）
        self.assertEqual(len(eq["benchmark_nav"]), 3)
        self.assertAlmostEqual(eq["benchmark_nav"][0], 1.0)
        self.assertAlmostEqual(eq["benchmark_nav"][1], 1.05)
        self.assertIsNone(eq["benchmark_nav"][2])
        # positions：daily 行 → {date, security, weight, market_value(=value)}
        # 全序断言：fixture 乱序插入，有序输出只能来自 ORDER BY（牙齿）
        pos = payload["positions"]
        self.assertEqual([(p["date"], p["security"]) for p in pos],
                         [("2026-12-11", "510300.XSHG"),
                          ("2026-12-11", "510500.XSHG"),
                          ("2026-12-12", "510300.XSHG")])
        self.assertAlmostEqual(pos[0]["market_value"], 500000.0)
        self.assertAlmostEqual(pos[0]["weight"], 500000.0 / 1050000.0)
        self.assertEqual(set(pos[0].keys()),
                         {"date", "security", "weight", "market_value"})
        self.assertEqual(payload["target_positions"], [])
        # trades：行原样 + 同日 (trade_date, id) 升序（插入序 t2→t1 反序）
        self.assertEqual([(x["id"], x["order_book_id"])
                          for x in payload["trades"]],
                         [("t1", "510300.XSHG"), ("t2", "510500.XSHG")])
        self.assertEqual(payload["period"], ["2026-12-10", "2026-12-12"])
        self.assertEqual(payload["benchmark"], "000300.XSHG")
        # metrics：最新 equity 行数字摊平（None/字符串不进）
        m = payload["metrics"]
        self.assertAlmostEqual(m["total_value"], 1102500.0)
        self.assertAlmostEqual(m["return_pct"], 0.1025)
        self.assertNotIn("benchmark_close", m)
        self.assertNotIn("trade_date", m)
        self.assertEqual(payload["capabilities"],
                         {"positions": True, "target_positions": False})

    def test_no_positions_daily(self):
        self._seed_paper("acct-nopos", with_positions=False)
        payload = _resolve()("paper", "acct-nopos")
        self.assertEqual(payload["positions"], [])
        self.assertEqual(payload["capabilities"]["positions"], False)

    def test_no_trades_no_positions(self):
        self._seed_paper("acct-sparse", with_positions=False,
                         with_trades=False)
        payload = _resolve()("paper", "acct-sparse")
        self.assertEqual(payload["trades"], [])
        self.assertEqual(payload["period"], ["2026-12-10", "2026-12-12"])

    def test_empty_equity_degrades(self):
        # 新账户零净值行：空 equity 不抛，period 退账户 start_date
        self._seed_paper("acct-empty", equity_rows=[])
        payload = _resolve()("paper", "acct-empty")
        self.assertEqual(payload["equity"],
                         {"dates": [], "nav": [], "benchmark_nav": []})
        self.assertEqual(payload["metrics"], {})
        self.assertEqual(payload["period"], ["2026-12-10", None])

    def test_benchmark_none_empty_string(self):
        self._seed_paper("acct-nobench", benchmark=None)
        payload = _resolve()("paper", "acct-nobench")
        self.assertEqual(payload["benchmark"], "")

    def test_benchmark_base_skips_leading_gaps(self):
        # 账户中途设基准：前导 None/0.0 不得成为基期（取首个有限非零值）。
        # 变异「去前导守卫/取首元素」在本例必红（None→TypeError、0→除零）。
        self._seed_paper("acct-lgap", with_positions=False, with_trades=False,
                         equity_rows=[
                             ("2026-12-10", 900000.0, 0.0, 900000.0, 0.0, None),
                             ("2026-12-11", 900000.0, 0.0, 900000.0, 0.0, 0.0),
                             ("2026-12-12", 900000.0, 0.0, 900000.0, 0.0, 4200.0),
                             ("2026-12-15", 900000.0, 0.0, 900000.0, 0.0, 2100.0),
                         ])
        payload = _resolve()("paper", "acct-lgap")
        bn = payload["equity"]["benchmark_nav"]
        self.assertIsNone(bn[0])
        self.assertEqual(bn[1], 0.0)  # 0 是有限值，0/base 保留为 0
        self.assertAlmostEqual(bn[2], 1.0)  # 基期 = 4200（非首元素）
        self.assertAlmostEqual(bn[3], 0.5)

    def test_account_not_found_raises_lookup(self):
        self._seed_paper("acct-exists")
        with self.assertRaises(LookupError):
            _resolve()("paper", "acct-never-exists")

    def test_missing_positions_daily_table_raises_lookup(self):
        # 引入 paper_positions_daily 后未重启的旧库（建表在 create_app 的
        # init_paper_database）：DROP 表模拟 → 收敛 LookupError（I-1 单一
        # 契约 → HTTP 404），绝不裸抛 sqlite3.OperationalError（审查：
        # 不留裸 500）
        import sqlite3
        from app.database import get_db_connection
        self._seed_paper("acct-notable")
        with get_db_connection("paper") as db:
            db.execute("DROP TABLE paper_positions_daily")
        with self.assertRaises(LookupError) as ctx:
            _resolve()("paper", "acct-notable")
        self.assertIn("paper_positions_daily", str(ctx.exception))
        self.assertIn("建表", str(ctx.exception))
        # 因果链钉：原始方言错误保留在 __cause__（诊断不丢）
        self.assertIsInstance(ctx.exception.__cause__,
                              sqlite3.OperationalError)

    def test_other_operational_error_reraised(self):
        # 定向收敛牙齿：表在但列缺（no such column，非 no such table）→
        # 不收敛 LookupError、原样重抛（防「裸捕宽类」变异体）
        from app.database import get_db_connection
        self._seed_paper("acct-badcol")
        with get_db_connection("paper") as db:
            db.execute("DROP TABLE paper_positions_daily")
            db.execute(
                "CREATE TABLE paper_positions_daily (trade_date TEXT)")
        with self.assertRaises(Exception) as ctx:
            _resolve()("paper", "acct-badcol")
        self.assertNotIsInstance(ctx.exception, LookupError)
        self.assertIn("no such column", str(ctx.exception))

    # ---------- strategy_uuid（T6 补登记键） ----------

    def test_strategy_uuid_validated(self):
        # 去规范化 uuid 在登记表 → 原值透传
        uid = self._seed_registry("strat-1", "workspace_file",
                                  uuid="fixed-uuid-1")
        self._seed_paper("acct-uuid", strategy_uuid=uid)
        payload = _resolve()("paper", "acct-uuid")
        self.assertEqual(payload["strategy_uuid"], "fixed-uuid-1")

    def test_strategy_uuid_dangling_null(self):
        # 登记行已删（悬空 uuid）→ null，不透传（前端调统一端点只会 404）
        self._seed_paper("acct-dangle", strategy_uuid="gone-uuid")
        payload = _resolve()("paper", "acct-dangle")
        self.assertIsNone(payload["strategy_uuid"])

    def test_strategy_uuid_stem_fallback(self):
        # 旧账户空 uuid（backfill 未及）→ strategy_id stem 按 workspace_file
        # 反查（_backfill_paper_strategy_uuid 同式解析，非造数）
        self._seed_paper("acct-stem", strategy_uuid=None)
        uid = self._seed_registry("strat-1", "workspace_file")
        payload = _resolve()("paper", "acct-stem")
        self.assertEqual(payload["strategy_uuid"], uid)

    def test_strategy_uuid_no_strategy_null(self):
        # 空 uuid + 空 strategy_id → null（不查库不造数）
        self._seed_paper("acct-nos", strategy_id="", strategy_uuid=None)
        payload = _resolve()("paper", "acct-nos")
        self.assertIsNone(payload["strategy_uuid"])


class MissingTableErrorPredicateTest(unittest.TestCase):
    """_is_missing_table_error 两方言定向判定 + 非定向牙齿。

    mariadb 端到端不可测：单测环境无 mariadb 实例（本地/CI 部署均
    sqlite，盘中/批跑测试同样只起 sqlite），故直接构造 PyMySQL 异常
    对象覆盖 1146 分支——判定函数与连接层解耦，无需真库。
    """

    def test_sqlite_no_such_table_matched(self):
        import sqlite3
        from app.report.sources import _is_missing_table_error
        self.assertTrue(_is_missing_table_error(
            sqlite3.OperationalError("no such table: paper_positions_daily")))

    def test_mariadb_1146_matched(self):
        import pymysql.err
        from app.report.sources import _is_missing_table_error
        exc = pymysql.err.ProgrammingError(
            1146, "Table 'meridian.paper_positions_daily' doesn't exist")
        self.assertTrue(_is_missing_table_error(exc))

    def test_non_targeted_errors_not_matched(self):
        import sqlite3
        import pymysql.err
        from app.report.sources import _is_missing_table_error
        # sqlite 其它 OperationalError（列缺/IO）不命中
        self.assertFalse(_is_missing_table_error(
            sqlite3.OperationalError("no such column: account_id")))
        self.assertFalse(_is_missing_table_error(
            sqlite3.OperationalError("disk I/O error")))
        # mariadb 其它 errno 不命中
        self.assertFalse(_is_missing_table_error(pymysql.err.ProgrammingError(
            1054, "Unknown column 'x' in 'where clause'")))
        # 任意非 DB 异常不命中
        self.assertFalse(_is_missing_table_error(ValueError("boom")))


class CrossSourceTest(_Base):
    def test_unknown_source_raises_lookup(self):
        with self.assertRaises(LookupError):
            _resolve()("weird", "whatever")

    def test_db_config_dict_without_flask_ctx(self):
        # 无 Flask 上下文线程可用：config_dict 透传 + env 推导兜底两路
        self._seed_batch_run("run-thread", extracted_mode="full")
        self.app_ctx.pop()
        try:
            cfg = {"db_type": "sqlite",
                   "sqlite_path": str(self.base_dir / "batch.sqlite3")}
            payload = _resolve()("batch", "run-thread", db_config_dict=cfg)
            self.assertEqual(payload["period"], ["2026-01-01", "2026-03-31"])
            self.assertEqual(payload["positions"],
                             _EXTRACTED_FULL["positions"])
            # 无 ctx 且无 config_dict：sqlite 部署按 env 路径兜底
            payload2 = _resolve()("batch", "run-thread")
            self.assertAlmostEqual(payload2["metrics"]["total_return"], 0.0523)
        finally:
            self.app_ctx.push()


if __name__ == "__main__":
    unittest.main()
