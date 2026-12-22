# -*- coding: utf-8 -*-
"""OHLCV 回源：按 run 区间+标的返回日 K 与成交标记。"""
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import jwt
from flask import Flask

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class OhlcvTest(unittest.TestCase):
    def test_marks_attached_by_date(self):
        from app.report.ohlcv import build_ohlcv
        bars = [{"date": d, "open": 1, "high": 2, "low": 0.5, "close": 1.5,
                 "volume": 100} for d in ("2026-03-02", "2026-03-03", "2026-03-04")]
        trades = [{"trade_date": "2026-03-03", "side": "buy", "quantity": 100,
                   "price": 1.2, "order_book_id": "510300.XSHG"}]
        out = build_ohlcv(bars, trades)
        self.assertEqual(len(out["bars"]), 3)
        marks = {m["date"]: m for m in out["marks"]}
        self.assertEqual(marks["2026-03-03"]["side"], "buy")
        self.assertAlmostEqual(marks["2026-03-03"]["price"], 1.2)

    def test_no_bars_returns_empty_with_note(self):
        from app.report.ohlcv import build_ohlcv
        out = build_ohlcv([], [])
        self.assertEqual(out["bars"], [])
        self.assertIn("note", out)


class BuildOhlcvExtraTest(unittest.TestCase):
    """build_ohlcv 纯函数扩展口径（计划 D T1 设计红线逐条）。"""

    @staticmethod
    def _bars():
        return [{"date": d, "open": 1, "high": 2, "low": 0.5, "close": 1.5,
                 "volume": 100} for d in ("2026-03-02", "2026-03-03")]

    def test_same_day_multiple_trades_aggregate(self):
        # 同日多笔 → marks 逐笔平铺（同日两条目都在，不合并覆盖）
        from app.report.ohlcv import build_ohlcv
        trades = [
            {"trade_date": "2026-03-03", "side": "buy", "quantity": 100,
             "price": 1.2, "order_book_id": "510300.XSHG"},
            {"trade_date": "2026-03-03", "side": "sell", "quantity": 200,
             "price": 1.3, "order_book_id": "510300.XSHG"},
        ]
        out = build_ohlcv(self._bars(), trades)
        same_day = [m for m in out["marks"] if m["date"] == "2026-03-03"]
        self.assertEqual(len(same_day), 2)
        self.assertEqual({m["side"] for m in same_day}, {"buy", "sell"})

    def test_bars_sorted_ascending_and_deduped(self):
        # 乱序 → 升序；同日重复 → 去重（保留首条）
        from app.report.ohlcv import build_ohlcv
        bars = [
            {"date": "2026-03-04", "close": 1.6},
            {"date": "2026-03-02", "close": 1.5},
            {"date": "2026-03-04", "close": 9.9},
            {"date": "2026-03-03", "close": 1.55},
        ]
        out = build_ohlcv(bars, [])
        self.assertEqual([b["date"] for b in out["bars"]],
                         ["2026-03-02", "2026-03-03", "2026-03-04"])
        kept = [b for b in out["bars"] if b["date"] == "2026-03-04"]
        self.assertEqual(len(kept), 1)
        self.assertEqual(kept[0]["close"], 1.6)

    def test_rqalpha_trade_keys_normalized(self):
        # batch/job 侧成交键名（datetime/last_price/last_quantity/BUY）归一：
        # 日期取 [:10]、side 小写、price/quantity 走前端 pick 同序键位
        from app.report.ohlcv import build_ohlcv
        bars = self._bars()
        trades = [{"datetime": "2026-03-03 15:00:00",
                   "trading_datetime": "2026-03-03 15:00:00",
                   "order_book_id": "510300.XSHG", "side": "BUY",
                   "last_price": 4737.65, "last_quantity": 210}]
        out = build_ohlcv(bars, trades)
        self.assertEqual(len(out["marks"]), 1)
        mark = out["marks"][0]
        self.assertEqual(mark["date"], "2026-03-03")
        self.assertEqual(mark["side"], "buy")
        self.assertAlmostEqual(mark["price"], 4737.65)
        self.assertEqual(mark["quantity"], 210)
        self.assertEqual(mark["order_book_id"], "510300.XSHG")

    def test_nonfinite_values_become_none(self):
        # 出段过 _json_finite：NaN/Inf → None（json.dumps(allow_nan=False) 必过）
        from app.report.ohlcv import build_ohlcv
        bars = [{"date": "2026-03-02", "open": float("nan"), "close": 1.5,
                 "volume": float("inf")}]
        trades = [{"trade_date": "2026-03-02", "side": "buy",
                   "price": float("nan"), "quantity": 100,
                   "order_book_id": "510300.XSHG"}]
        out = build_ohlcv(bars, trades)
        blob = json.dumps(out, allow_nan=False)
        self.assertNotIn("NaN", blob)
        self.assertIsNone(out["bars"][0]["open"])
        self.assertIsNone(out["marks"][0]["price"])

    def test_first_trade_symbol_and_filter(self):
        # symbol 缺省取 trades 首个标的 + 按标的过滤（多标的成交不串 mark）
        from app.report.ohlcv import (filter_trades_by_symbol,
                                      first_trade_symbol)
        trades = [
            {"order_book_id": "510300.XSHG", "trade_date": "2026-03-03"},
            {"order_book_id": "510310.XSHG", "trade_date": "2026-03-04"},
        ]
        self.assertEqual(first_trade_symbol(trades), "510300.XSHG")
        self.assertEqual(first_trade_symbol([]), "")
        filtered = filter_trades_by_symbol(trades, "510310.XSHG")
        self.assertEqual(len(filtered), 1)
        self.assertEqual(filtered[0]["order_book_id"], "510310.XSHG")
        self.assertEqual(filter_trades_by_symbol(trades, ""), [])


class FetchDailyBarsTest(unittest.TestCase):
    """fetch_daily_bars 三级回源「命中即停 + 逐级降级」（I/O 全打桩）。"""

    def _call(self, cache=None, market=None, bundle=None,
              cache_raises=False, market_raises=False, bundle_raises=False):
        from app.report import ohlcv

        def _side(name, value, raises):
            def _impl(symbol, start, end):
                if raises:
                    raise RuntimeError(f"{name} down")
                return value
            return patch.object(ohlcv, name, side_effect=_impl)

        with _side("_fetch_from_paper_cache", cache, cache_raises) as m1, \
                _side("_fetch_from_market_data", market, market_raises) as m2, \
                _side("_fetch_from_bundle", bundle, bundle_raises) as m3:
            out = ohlcv.fetch_daily_bars("510300.XSHG", "2026-03-02",
                                         "2026-03-04")
        return out, m1, m2, m3

    def test_level1_hit_stops_chain(self):
        bars = [{"date": "2026-03-02", "close": 1.5}]
        out, m1, m2, m3 = self._call(cache=bars)
        self.assertEqual(out, bars)
        m1.assert_called_once()
        m2.assert_not_called()
        m3.assert_not_called()

    def test_level1_miss_falls_to_level2_hit(self):
        bars = [{"date": "2026-03-03", "close": 1.6}]
        out, m1, m2, m3 = self._call(cache=[], market=bars)
        self.assertEqual(out, bars)
        m1.assert_called_once()
        m2.assert_called_once()
        m3.assert_not_called()

    def test_level1_exception_degrades_to_level2(self):
        # 缺表/连接炸 → 吞掉降级，不 500
        bars = [{"date": "2026-03-03", "close": 1.6}]
        out, m1, m2, _ = self._call(cache_raises=True, market=bars)
        self.assertEqual(out, bars)
        m2.assert_called_once()

    def test_all_levels_miss_returns_empty(self):
        out, _, _, m3 = self._call(cache=[], market=[], bundle=[])
        self.assertEqual(out, [])
        m3.assert_called_once()

    def test_all_levels_raise_returns_empty(self):
        out, _, _, _ = self._call(cache_raises=True, market_raises=True,
                                  bundle_raises=True)
        self.assertEqual(out, [])

    def test_empty_symbol_short_circuits(self):
        from app.report import ohlcv
        with patch.object(ohlcv, "_fetch_from_paper_cache") as m1, \
                patch.object(ohlcv, "_fetch_from_market_data") as m2, \
                patch.object(ohlcv, "_fetch_from_bundle") as m3:
            out = ohlcv.fetch_daily_bars("", "2026-03-02", "2026-03-04")
        self.assertEqual(out, [])
        m1.assert_not_called()
        m2.assert_not_called()
        m3.assert_not_called()

    def test_meta_reports_hit_level(self):
        # 命中级别回传（审查 F-1 修②）：②级命中 → "market_data"；
        # 全 miss → ([], None)。「删某级」变异下级别断言必红。
        from app.report import ohlcv
        with patch.object(ohlcv, "_fetch_from_paper_cache", return_value=[]), \
                patch.object(ohlcv, "_fetch_from_market_data",
                             return_value=[{"date": "2026-03-03"}]):
            bars, level = ohlcv.fetch_daily_bars_with_meta(
                "510300.XSHG", "2026-03-02", "2026-03-04")
        self.assertEqual(level, "market_data")
        self.assertEqual(bars, [{"date": "2026-03-03"}])
        with patch.object(ohlcv, "_fetch_from_paper_cache", return_value=[]), \
                patch.object(ohlcv, "_fetch_from_market_data",
                             return_value=[]), \
                patch.object(ohlcv, "_fetch_from_bundle", return_value=[]):
            empty_bars, empty_level = ohlcv.fetch_daily_bars_with_meta(
                "510300.XSHG", "2026-03-02", "2026-03-04")
        self.assertEqual((empty_bars, empty_level), ([], None))

    def test_real_paper_cache_hit(self):
        # 真库打一发（审查 F-1 修①+②双管）：①级 get_db_connection
        # (db_name="paper") 经 DatabaseConfig.from_flask_config 触
        # current_app——无 Flask 上下文时 ①②级必然异常、③级 bundle 供数，
        # 裸调用「bars 非空」名实不符。故：push app context（DB_TYPE=
        # sqlite）+ BACKTEST_PAPER_DB_PATH 指真库，并用
        # fetch_daily_bars_with_meta 断言命中级别 == "paper_cache"
        # （「删①级」变异 → 级别落 "bundle"，本测必红）。
        # 库/缓存缺失时 skip（CI 无本地产物）。
        db_path = (Path(__file__).resolve().parents[1]
                   / ".local_storage" / "paper.sqlite3")
        if not db_path.exists():
            self.skipTest("本地 paper.sqlite3 不存在")
        import sqlite3
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        try:
            row = conn.execute(
                "SELECT order_book_id, MIN(trade_date), MAX(trade_date)"
                " FROM paper_bar_cache GROUP BY order_book_id"
                " ORDER BY COUNT(*) DESC LIMIT 1").fetchone()
        finally:
            conn.close()
        if row is None:
            self.skipTest("paper_bar_cache 无数据")
        obid, lo, hi = row
        from flask import Flask
        from app.report.ohlcv import fetch_daily_bars_with_meta
        app = Flask(__name__)
        app.config.update(DB_TYPE="sqlite")
        old_env = os.environ.get("BACKTEST_PAPER_DB_PATH")
        os.environ["BACKTEST_PAPER_DB_PATH"] = str(db_path)
        try:
            with app.app_context():
                bars, level = fetch_daily_bars_with_meta(obid, lo, hi)
        finally:
            if old_env is None:
                os.environ.pop("BACKTEST_PAPER_DB_PATH", None)
            else:
                os.environ["BACKTEST_PAPER_DB_PATH"] = old_env
        self.assertEqual(level, "paper_cache")
        self.assertTrue(bars, f"①级 paper_bar_cache 应命中 {obid}")
        self.assertTrue(all(b.get("close") is not None for b in bars))
        self.assertEqual([b["date"] for b in bars],
                         sorted(b["date"] for b in bars))

    def test_real_bundle_fallback_hit(self):
        # 真 bundle 打一发：①②级强制 miss（打桩返回 []），③级真读
        # ~/.rqalpha/bundle stocks.h5/indexes.h5——基准 000300.XSHG 应在，
        # 级别断言 "bundle"。bundle 不存在时 skip（无 h5 产物的机器）。
        root = Path(os.environ.get("RQALPHA_BUNDLE_PATH", "")
                    or (Path.home() / ".rqalpha" / "bundle"))
        if not (root / "indexes.h5").exists():
            self.skipTest("rqalpha bundle 不存在")
        from app.report import ohlcv
        with patch.object(ohlcv, "_fetch_from_paper_cache", return_value=[]), \
                patch.object(ohlcv, "_fetch_from_market_data",
                             return_value=[]):
            bars, level = ohlcv.fetch_daily_bars_with_meta(
                "000300.XSHG", "2024-01-02", "2024-01-31")
        self.assertEqual(level, "bundle")
        self.assertTrue(bars, "③级 bundle 应命中 000300.XSHG")
        self.assertTrue(all(b["date"].startswith("2024-01") for b in bars))


class _FakeMarketDb:
    """②级假连接：记录 (sql, params) 调用，返回造 row（审查 F-2）。"""

    def __init__(self, rows):
        self.rows = rows
        self.calls: list[tuple[str, tuple]] = []

    def fetchall(self, sql, params):
        self.calls.append((sql, tuple(params)))
        return self.rows


class FetchFromMarketDataTest(unittest.TestCase):
    """②级 _fetch_from_market_data stub 测试（审查 F-2：原函数体零覆盖，
    interval 候选收窄变异全绿）。SQL 参数与 row→bar 映射逐字钉死——
    「interval 候选收窄」「symbol 候选去半」类变异必红。"""

    ROWS = [
        {"datetime": "2026-03-03 15:00:00", "open_price": 1.0,
         "high_price": 2.0, "low_price": 0.5, "close_price": 1.5,
         "volume": 100.0, "turnover": 150.0},
        {"datetime": "20260304", "open_price": 1.1, "high_price": 2.1,
         "low_price": 0.6, "close_price": 1.6, "volume": 200.0,
         "turnover": 320.0},
        # close 缺失行剔除（停牌/无效行同 data_provider 口径）
        {"datetime": "2026-03-05 15:00:00", "open_price": 1.2,
         "high_price": 2.2, "low_price": 0.7, "close_price": None,
         "volume": 300.0, "turnover": 400.0},
    ]
    #: interval 候选集字面量（测试侧独立实现，不 import 模块常量——
    #: 模块侧收窄/删项 → 参数断言必红）
    INTERVALS = ("d", "1d", "D", "1D", "day", "daily")

    def _call(self, symbol, start="2026-03-02", end="2026-03-04",
              rows=None):
        from contextlib import contextmanager
        from app.report.ohlcv import _fetch_from_market_data
        fake = _FakeMarketDb(self.ROWS if rows is None else rows)
        recorded: dict = {}

        @contextmanager
        def _fake_conn(**kwargs):
            recorded.update(kwargs)
            yield fake

        with patch("app.database.get_db_connection", _fake_conn):
            bars = _fetch_from_market_data(symbol, start, end)
        return bars, fake, recorded

    def test_sql_params_and_row_mapping(self):
        bars, fake, recorded = self._call("510300.XSHG")
        self.assertEqual(recorded, {"db_name": "market_data"})
        sql, params = fake.calls[0]
        self.assertIn("dbbardata", sql)
        # symbol 双候选：原样 obid + plain_code 六位码（industry.py 先例）
        self.assertIn("symbol IN (?,?)", sql)
        # interval 列名反引号引用（MariaDB 默认 sql_mode 双引号=字符串
        # 字面量 → 条件恒假②级恒 miss；SQLite 亦接受反引号）
        self.assertIn('`interval` IN (?,?,?,?,?,?)', sql)
        self.assertNotIn('"interval"', sql)
        # interval 候选集逐字钉死 + datetime 上界 = end 次日（开区间）
        self.assertEqual(
            params,
            ("510300.XSHG", "510300") + self.INTERVALS
            + ("2026-03-02", "2026-03-05"))
        # row→bar 映射：时刻串取日、紧凑 8 位兜底、turnover→amount、
        # close None 行剔除
        self.assertEqual(bars, [
            {"date": "2026-03-03", "open": 1.0, "high": 2.0, "low": 0.5,
             "close": 1.5, "volume": 100.0, "amount": 150.0},
            {"date": "2026-03-04", "open": 1.1, "high": 2.1, "low": 0.6,
             "close": 1.6, "volume": 200.0, "amount": 320.0},
        ])

    def test_plain_symbol_single_candidate(self):
        # 已是六位码 → plain_code 同值去重 → 单候选单占位
        bars, fake, _ = self._call("600519")
        sql, params = fake.calls[0]
        self.assertIn("symbol IN (?)", sql)
        self.assertNotIn("symbol IN (?,?)", sql)
        self.assertEqual(params,
                         ("600519",) + self.INTERVALS
                         + ("2026-03-02", "2026-03-05"))
        self.assertEqual(len(bars), 2)

    def test_invalid_end_returns_empty_without_db(self):
        # end 解析不出 → 不开库直接 []（防御分支，db 调用记录须为空）
        bars, fake, _ = self._call("510300.XSHG", end="not-a-date")
        self.assertEqual(bars, [])
        self.assertEqual(fake.calls, [])


class _ApiTestBase(unittest.TestCase):
    """tmp base_dir + batch sqlite + Flask app + env 精确存档恢复
    （test_validation._ApiTestBase / test_attribution 先例同式）。"""

    ENV_KEYS = ("BACKTEST_BASE_DIR", "BACKTEST_BATCH_DB_PATH", "DB_TYPE")

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.base_dir = Path(self._tmp.name)
        self._old_env = {k: os.environ.get(k) for k in self.ENV_KEYS}
        os.environ["BACKTEST_BASE_DIR"] = str(self.base_dir)
        os.environ["BACKTEST_BATCH_DB_PATH"] = str(self.base_dir / "batch.sqlite3")
        os.environ["DB_TYPE"] = "sqlite"
        from app.api.report_api import bp_report
        self.app = Flask(__name__)
        self.app.config.update(
            SECRET_KEY="test-secret",
            TESTING=True,
            # 本基座钉"无 token → 401"语义：显式打开鉴权开关
            # （生产默认 AUTH_ENABLED=false 免登录）
            AUTH_ENABLED=True,
            DB_TYPE="sqlite",
            BACKTEST_BASE_DIR=str(self.base_dir),
        )
        self.app.register_blueprint(bp_report)
        self.client = self.app.test_client()

    def tearDown(self):
        for k, v in self._old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self._tmp.cleanup()

    def _auth_headers(self) -> dict:
        token = jwt.encode(
            {"user_id": 1, "is_admin": True,
             "exp": datetime.now(timezone.utc) + timedelta(hours=1)},
            self.app.config["SECRET_KEY"], algorithm="HS256")
        return {"Authorization": token}

    def _cfg(self) -> dict:
        return {"db_type": "sqlite",
                "sqlite_path": str(self.base_dir / "batch.sqlite3")}

    def _seed_batch_run(self, run_id="run-1", *, extracted=None):
        from app.batch.db import batch_transaction
        cols = ["id", "strategy_id", "run_dir", "status",
                "start_date", "end_date", "benchmark"]
        run_dir = None
        if extracted is not None:
            run_dir = self.base_dir / f"batch_job_{run_id}"
            run_dir.mkdir(parents=True, exist_ok=True)
            (run_dir / "extracted.json").write_text(
                json.dumps(extracted, ensure_ascii=False), encoding="utf-8")
        with batch_transaction(db_config_dict=self._cfg()) as db:
            db.replace_into(
                "batch_runs", cols,
                (run_id, "s1", str(run_dir) if run_dir else None, "success",
                 "2026-03-02", "2026-03-04", "000300.XSHG"))

    @staticmethod
    def _extracted_with_trades():
        # batch 侧成交键名实况（rqalpha extracted.json：datetime/BUY/
        # last_price/last_quantity），双标的验证 symbol 过滤
        return {
            "summary": {"benchmark": "000300.XSHG"},
            "equity": {"dates": [], "nav": [], "benchmark_nav": []},
            "trades": [
                {"datetime": "2026-03-03 15:00:00",
                 "order_book_id": "510300.XSHG", "side": "BUY",
                 "last_price": 3.95, "last_quantity": 25400},
                {"datetime": "2026-03-04 15:00:00",
                 "order_book_id": "510310.XSHG", "side": "SELL",
                 "last_price": 3.6, "last_quantity": 10000},
            ],
        }


class ReportOhlcvApiTest(_ApiTestBase):
    URL = "/api/reports/batch/{}/ohlcv"

    def test_requires_auth(self):
        resp = self.client.get(self.URL.format("run-1"))
        self.assertEqual(resp.status_code, 401)
        self.assertEqual(resp.get_json()["error"]["code"], "UNAUTHORIZED")

    def test_unknown_run_404(self):
        self._seed_batch_run("run-exists")
        resp = self.client.get(self.URL.format("run-ghost"),
                               headers=self._auth_headers())
        self.assertEqual(resp.status_code, 404)
        self.assertFalse(resp.get_json()["ok"])

    def test_unknown_source_404(self):
        resp = self.client.get("/api/reports/weird/x/ohlcv",
                               headers=self._auth_headers())
        self.assertEqual(resp.status_code, 404)
        self.assertFalse(resp.get_json()["ok"])

    def test_no_trades_200_note(self):
        # 无成交 → symbol 缺省推不出 → 空+note，HTTP 200
        self._seed_batch_run("run-empty", extracted={
            "summary": {}, "equity": {"dates": [], "nav": [],
                                      "benchmark_nav": []}, "trades": []})
        resp = self.client.get(self.URL.format("run-empty"),
                               headers=self._auth_headers())
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["bars"], [])
        self.assertEqual(data["marks"], [])
        self.assertTrue(data["note"])  # 降级文案非空（无标的推不出 symbol）

    def test_all_miss_200_empty_with_note(self):
        # 三级回源全 miss → {"bars": [], "marks": [], "note": ...}，200
        self._seed_batch_run("run-miss",
                             extracted=self._extracted_with_trades())
        with patch("app.api.report_api.fetch_daily_bars", return_value=[]):
            resp = self.client.get(self.URL.format("run-miss"),
                                   headers=self._auth_headers())
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertEqual(data["bars"], [])
        self.assertEqual(data["marks"], [])
        self.assertEqual(data["note"], "区间内无该标的行情")

    def test_full_response_marks_and_symbol_default(self):
        # symbol 缺省 = trades 首个标的（510300.XSHG）；marks 只挂该标的
        # 成交（510310 的 SELL 不串进来）；rqalpha 键名归一后出 mark
        self._seed_batch_run("run-full",
                             extracted=self._extracted_with_trades())
        bars = [{"date": d, "open": 3.9, "high": 4.0, "low": 3.8,
                 "close": 3.95, "volume": 10**8}
                for d in ("2026-03-02", "2026-03-03", "2026-03-04")]
        with patch("app.api.report_api.fetch_daily_bars",
                   return_value=bars) as fetch:
            resp = self.client.get(self.URL.format("run-full"),
                                   headers=self._auth_headers())
        self.assertEqual(resp.status_code, 200)
        fetch.assert_called_once_with("510300.XSHG", "2026-03-02",
                                      "2026-03-04")
        data = resp.get_json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["symbol"], "510300.XSHG")
        self.assertEqual(len(data["bars"]), 3)
        self.assertEqual(len(data["marks"]), 1)
        mark = data["marks"][0]
        self.assertEqual(mark["date"], "2026-03-03")
        self.assertEqual(mark["side"], "buy")
        self.assertAlmostEqual(mark["price"], 3.95)
        self.assertNotIn(b"NaN", resp.data)
        self.assertNotIn(b"Infinity", resp.data)

    def test_explicit_symbol_query_param(self):
        # ?symbol= 显式指定 → 回源与 marks 过滤都用它
        self._seed_batch_run("run-sym",
                             extracted=self._extracted_with_trades())
        bars = [{"date": "2026-03-04", "close": 3.6, "volume": 1}]
        with patch("app.api.report_api.fetch_daily_bars",
                   return_value=bars) as fetch:
            resp = self.client.get(self.URL.format("run-sym")
                                   + "?symbol=510310.XSHG",
                                   headers=self._auth_headers())
        self.assertEqual(resp.status_code, 200)
        fetch.assert_called_once_with("510310.XSHG", "2026-03-02",
                                      "2026-03-04")
        data = resp.get_json()
        self.assertEqual(data["symbol"], "510310.XSHG")
        self.assertEqual(len(data["marks"]), 1)
        self.assertEqual(data["marks"][0]["side"], "sell")


class MarketDataLevelSqlTest(unittest.TestCase):
    """②级回源 dbbardata SQL 的标识符引用（MariaDB 双引号恒假回归）。

    MariaDB 默认 sql_mode 下双引号是字符串字面量不是标识符——旧写法
    ``"interval" IN (...)`` 条件恒假 → ②级 market_data 永远空、静默降级
    ③级 bundle（NAS 生产正是 MariaDB，K线回源的隐性断供）。改为反引号
    `` `interval` ``（MySQL/MariaDB 标识符引用）；SQLite 实测同样接受
    反引号（3.51.0 探针：SELECT `interval` 正常返回行），两端通用。
    """

    def test_sql_uses_backtick_interval(self):
        # 钉生成的 SQL：反引号 `interval`，不再出现双引号形态
        import app.database as database_mod
        from app.report import ohlcv

        captured = {}

        class _FakeDb:
            def fetchall(self, sql, params=None):
                captured["sql"] = sql
                return []

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        with patch.object(database_mod, "get_db_connection",
                          return_value=_FakeDb()):
            ohlcv._fetch_from_market_data("510300.XSHG",
                                          "2026-03-02", "2026-03-04")
        sql = captured["sql"]
        self.assertIn("`interval`", sql)
        self.assertNotIn('"interval"', sql)

    def test_market_data_level_end_to_end_sqlite(self):
        # SQLite 端到端：反引号 `interval` 可执行，②级真命中 dbbardata。
        # （旧双引号写法在 SQLite 下也「能跑」——SQLite 把双引号当标识符；
        # MariaDB 恒假的回归钉子是上面的 test_sql_uses_backtick_interval，
        # 本测保的是「改反引号后 SQLite 端不回归」。）
        import sqlite3

        from app.market_data.db_init import init_database
        from app.report.ohlcv import fetch_daily_bars_with_meta

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        db_file = base / "market_data.sqlite3"
        init_database(db_file)
        conn = sqlite3.connect(str(db_file))
        conn.execute(
            "INSERT INTO dbbardata (symbol, exchange, datetime, \"interval\","
            " volume, turnover, open_interest, open_price, high_price,"
            " low_price, close_price)"
            " VALUES ('510300.XSHG', 'XSHG', '2026-03-03 15:00:00', 'd',"
            " 100, 200, 0, 1.5, 1.6, 1.4, 1.55)")
        conn.commit()
        conn.close()

        app = Flask(__name__)
        app.config.update(DB_TYPE="sqlite",
                          BACKTEST_BASE_DIR=str(base),
                          MARKET_DATA_DB_PATH=str(db_file))
        with app.app_context():
            # ①级 paper 库无 paper_bar_cache 表（tmp 空库）→ 异常降级②级
            bars, level = fetch_daily_bars_with_meta("510300.XSHG",
                                                     "2026-03-02",
                                                     "2026-03-04")
        self.assertEqual(level, "market_data")
        self.assertEqual(len(bars), 1)
        self.assertEqual(bars[0]["date"], "2026-03-03")
        self.assertAlmostEqual(bars[0]["close"], 1.55)
        self.assertAlmostEqual(bars[0]["amount"], 200)


if __name__ == "__main__":
    unittest.main()