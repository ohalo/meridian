# -*- coding: utf-8 -*-
"""计划 C T5：归因回归段（app/report/attribution.py）+
GET /api/reports/<source>/<obj_id>/attribution 端点。

算法移植 vibe-trading agent/src/api/attribution_core.py（_attribution_ols
:337、滚动窗 60 :30）；端点认证对齐既有报告 serving 先例（batch_api
/runs/<run_id>/report 与 paper_api：@auth_required，401 UNAUTHORIZED）。
"""
import json
import math
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt
import numpy as np
from flask import Flask

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class FactorAttributionTest(unittest.TestCase):
    def test_ols_beta_alpha_exact(self):
        # 计划 fixture 的「基准日收益固定 0.001」是常数序列：带截距回归里
        # 回归元秩亏（sxx=0），beta 数学上不可识别——vibe 方差下限
        # （1e-16）对常数基准本就返回 None（该字面场景钉在
        # test_degrade_on_constant_benchmark）。本例保留计划意图：
        # y = 0.02 + 1.5x 精确线性、无噪声、R²=1、t_stat 有限，仅让
        # 基准带小幅变动使 beta 可识别、精确恢复成立。
        from app.report.attribution import factor_section
        bench = np.linspace(0.0005, 0.0015, 120)
        strat = 0.02 + 1.5 * bench
        out = factor_section(strat, bench, window=60)
        self.assertAlmostEqual(out["beta"], 1.5, places=6)
        self.assertAlmostEqual(out["alpha"], 0.02, places=6)
        self.assertGreater(out["r_squared"], 0.999)
        self.assertTrue(math.isfinite(out["alpha_t_stat"]))
        self.assertEqual(len(out["rolling"]), 120)      # 前 window-1 位为 None
        self.assertIsNone(out["rolling"][58])
        self.assertIsNotNone(out["rolling"][59])
        self.assertAlmostEqual(out["rolling"][59]["beta"], 1.5, places=6)
        self.assertEqual(out["n_obs"], 120)

    def test_degrade_on_constant_benchmark(self):
        # 计划原 fixture 字面输入（常数基准 0.001×120）：截距回归下 beta
        # 不可识别 → null+note 降级（vibe 方差守卫同式移植），不抛
        from app.report.attribution import factor_section
        out = factor_section(np.full(120, 0.001), np.full(120, 0.001),
                             window=60)
        self.assertIsNone(out["beta"])
        self.assertIn("note", out)

    def test_degrade_on_short_series(self):
        from app.report.attribution import factor_section
        out = factor_section([0.01], [0.01], window=60)
        self.assertIsNone(out["beta"])
        self.assertIn("note", out)

    def test_pairwise_finite_filter_and_json_legal(self):
        # vibe 同式：(策略,基准) 成对剔除非有限日；出段全有限 →
        # JSON 里 NaN/Infinity 非法（钉例：allow_nan=False 序列化必过）
        from app.report.attribution import cumulative_section, factor_section
        bench = np.linspace(0.001, 0.003, 80)
        strat = 0.02 + 1.5 * bench
        strat[5] = float("nan")
        strat[20] = float("nan")
        bench[9] = float("inf")
        out = factor_section(strat, bench, window=60)
        self.assertEqual(out["n_obs"], 77)   # 80 − 3 个被剔除的对齐日
        self.assertEqual(len(out["rolling"]), 77)
        self.assertIsNone(out["rolling"][58])
        self.assertIsNotNone(out["rolling"][76])
        json.dumps(out, allow_nan=False)
        json.dumps(cumulative_section(strat, bench), allow_nan=False)


class CumulativeAttributionTest(unittest.TestCase):
    def test_cumulative_curves(self):
        from app.report.attribution import cumulative_section
        out = cumulative_section([0.01, -0.01], [0.005, 0.005])
        self.assertEqual(len(out["dates"]), 2)
        self.assertAlmostEqual(out["active"][-1],
                               1.01 * 0.99 - 1.005 * 1.005, places=9)
        self.assertAlmostEqual(out["strat"][-1], 1.01 * 0.99, places=9)
        self.assertAlmostEqual(out["bench"][-1], 1.005 * 1.005, places=9)

    def test_dates_passthrough(self):
        from app.report.attribution import cumulative_section
        out = cumulative_section([0.01, -0.01], [0.005, 0.005],
                                 dates=["2026-01-05", "2026-01-06"])
        self.assertEqual(out["dates"], ["2026-01-05", "2026-01-06"])

    def test_gap_days_pairwise_skipped(self):
        # 基准净值中段缺口（paper benchmark_nav None 行）：该日成对剔除，
        # 两侧照常复合
        from app.report.attribution import cumulative_section
        out = cumulative_section([0.01, 0.01, 0.01], [0.01, None, 0.01])
        self.assertEqual(len(out["active"]), 2)
        self.assertAlmostEqual(out["strat"][-1], 1.01 * 1.01, places=12)

    def test_empty_series_note(self):
        from app.report.attribution import cumulative_section
        out = cumulative_section([], [])
        self.assertEqual(out["dates"], [])
        self.assertIn("note", out)


class _ApiTestBase(unittest.TestCase):
    """tmp base_dir + batch sqlite + Flask app + env 精确存档恢复
    （test_report_sources._Base / test_backtest_jobs_api 先例）。"""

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
        restore = getattr(self, "_industry_restore", None)
        if restore is not None:
            from app.report import industry
            industry._MAP, industry._LOADED = restore
            self._industry_restore = None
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
        """batch_runs 行 +（extracted 非 None 时）run_dir/extracted.json。"""
        from app.batch.db import batch_transaction
        metrics_cols = ["id", "strategy_id", "run_dir", "status",
                        "start_date", "end_date", "benchmark", "cash",
                        "total_return", "annual_return", "max_drawdown",
                        "sharpe", "win_rate", "trade_count", "run_seconds",
                        "started_at", "finished_at"]
        run_dir = None
        if extracted is not None:
            run_dir = self.base_dir / f"batch_job_{run_id}"
            run_dir.mkdir(parents=True, exist_ok=True)
            (run_dir / "extracted.json").write_text(
                json.dumps(extracted, ensure_ascii=False), encoding="utf-8")
        with batch_transaction(db_config_dict=self._cfg()) as db:
            db.replace_into(
                "batch_runs", metrics_cols,
                (run_id, "s1", str(run_dir) if run_dir else None, "success",
                 "2026-01-01", "2026-06-30", "000300.XSHG", 1000000.0,
                 0.0523, 0.31, -0.034, 1.25, 0.55, 12, 41.0,
                 "2026-12-17T00:00:00", "2026-12-17T00:01:00"))

    @staticmethod
    def _equity_extracted(n=130, with_positions=False, positions_rows=None):
        """nav/benchmark_nav 由精确线性日收益复合：r_s = 0.0003 + 1.5×r_b
        → 端点差分回推后 beta≈1.5、alpha≈0.0003。"""
        bench_r = np.linspace(0.0002, 0.0008, n)
        strat_r = 0.0003 + 1.5 * bench_r
        extracted = {
            "summary": {"benchmark": "000300.XSHG"},
            "equity": {
                "dates": [f"2026-{i:03d}" for i in range(n)],
                "nav": list(np.cumprod(1.0 + strat_r)),
                "benchmark_nav": list(np.cumprod(1.0 + bench_r)),
            },
            "trades": [],
        }
        if positions_rows is not None:
            extracted["positions"] = positions_rows
        elif with_positions:
            extracted["positions"] = [{"date": "2026-0001",
                                       "security": "510300.XSHG",
                                       "market_value": 400000.0,
                                       "weight": 0.4}]
        return extracted

    def _stub_industry_cache(self, mapping: dict):
        """预置 industry 进程缓存（_LOADED=True → 不触发 _load_map 数据源，
        测试全程离线）；tearDown 统一经 _industry_restore 精确还原。"""
        from app.report import industry
        self._industry_restore = (dict(industry._MAP), industry._LOADED)
        industry._MAP = dict(mapping)
        industry._LOADED = True



class ReportAttributionApiTest(_ApiTestBase):
    def test_requires_auth(self):
        # 认证先例：batch_api /runs/<id>/report、paper_api 全量 @auth_required
        resp = self.client.get("/api/reports/batch/run-1/attribution")
        self.assertEqual(resp.status_code, 401)
        self.assertEqual(resp.get_json()["error"]["code"], "UNAUTHORIZED")

    def test_unknown_run_404(self):
        self._seed_batch_run("run-exists")
        resp = self.client.get("/api/reports/batch/run-ghost/attribution",
                               headers=self._auth_headers())
        self.assertEqual(resp.status_code, 404)
        self.assertFalse(resp.get_json()["ok"])

    def test_unknown_source_404(self):
        resp = self.client.get("/api/reports/weird/x/attribution",
                               headers=self._auth_headers())
        self.assertEqual(resp.status_code, 404)
        self.assertFalse(resp.get_json()["ok"])

    def test_missing_equity_200_null_note(self):
        # 无 extracted.json → equity 空 → 各段 null+note，HTTP 仍 200
        self._seed_batch_run("run-nofile", extracted=None)
        resp = self.client.get("/api/reports/batch/run-nofile/attribution",
                               headers=self._auth_headers())
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertTrue(data["ok"])
        self.assertIsNone(data["factor"]["beta"])
        self.assertIn("note", data["factor"])
        self.assertEqual(data["cumulative"]["dates"], [])
        self.assertIn("note", data["cumulative"])
        self.assertIsNone(data["brinson"]["value"])
        self.assertEqual(data["brinson"]["note"],
                         "该 run 无每日持仓产物，重跑后可用")
        # 序列化层钉例：响应 JSON 无 NaN/Infinity 字面量
        self.assertNotIn(b"NaN", resp.data)
        self.assertNotIn(b"Infinity", resp.data)

    def test_full_run_factor_and_cumulative(self):
        self._seed_batch_run(
            "run-full", extracted=self._equity_extracted(130))
        resp = self.client.get("/api/reports/batch/run-full/attribution",
                               headers=self._auth_headers())
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        factor = data["factor"]
        self.assertAlmostEqual(factor["beta"], 1.5, places=6)
        self.assertAlmostEqual(factor["alpha"], 0.0003, places=6)
        self.assertGreater(factor["r_squared"], 0.999)
        self.assertEqual(factor["n_obs"], 129)   # 首行无 prev 跳过
        self.assertEqual(len(factor["rolling"]), 129)
        self.assertIsNone(factor["rolling"][58])
        self.assertIsNotNone(factor["rolling"][59])
        cum = data["cumulative"]
        self.assertEqual(len(cum["dates"]), 129)
        self.assertEqual(cum["dates"][0], "2026-001")
        self.assertEqual(cum["dates"][-1], "2026-129")
        self.assertNotIn("note", factor)
        self.assertNotIn("note", cum)
        self.assertIsNone(data["brinson"]["value"])
        self.assertEqual(data["brinson"]["note"],
                         "该 run 无每日持仓产物，重跑后可用")
        self.assertNotIn(b"NaN", resp.data)

    def test_positions_capability_brinson_single_day_degrades(self):
        # T6 接线：capabilities.positions True → 真算 Brinson；但存量
        # 单日持仓行推不出收益（mv 环比需 ≥2 个交易日）→ null+note 降级。
        # 该降级在行业映射之前触发 → 无需打桩、不触数据源。
        self._seed_batch_run(
            "run-pos", extracted=self._equity_extracted(130,
                                                        with_positions=True))
        resp = self.client.get("/api/reports/batch/run-pos/attribution",
                               headers=self._auth_headers())
        self.assertEqual(resp.status_code, 200)
        brinson = resp.get_json()["brinson"]
        self.assertIsNone(brinson["value"])
        self.assertEqual(brinson["note"], "持仓权重不足以推收益")

    def test_positions_capability_brinson_computed(self):
        # T6 接线：多日持仓 → 行业映射（打桩：预置 industry 进程缓存，
        # 离线）+ mv 环比推收益 → 三因子 + 逐行业明细；基准无外部行业
        # 收益源 → 同标的近似（selection/interaction 恒 0，vibe
        # symbol-mode 同式），可加性在 API 舍入容差内钉住。
        rows = [
            {"date": "2026-0001", "security": "600000.XSHG",
             "market_value": 100000.0, "weight": 0.5},
            {"date": "2026-0001", "security": "300750.XSHE",
             "market_value": 100000.0, "weight": 0.5},
            {"date": "2026-0002", "security": "600000.XSHG",
             "market_value": 101000.0, "weight": 0.505},
            {"date": "2026-0002", "security": "300750.XSHE",
             "market_value": 99000.0, "weight": 0.495},
            {"date": "2026-0003", "security": "600000.XSHG",
             "market_value": 102010.0, "weight": 0.51},
            {"date": "2026-0003", "security": "300750.XSHE",
             "market_value": 98010.0, "weight": 0.49},
        ]
        self._seed_batch_run(
            "run-bridge", extracted=self._equity_extracted(
                130, positions_rows=rows))
        self._stub_industry_cache({"600000": "金融", "300750": "医药"})
        resp = self.client.get("/api/reports/batch/run-bridge/attribution",
                               headers=self._auth_headers())
        self.assertEqual(resp.status_code, 200)
        brinson = resp.get_json()["brinson"]
        self.assertNotIn("value", brinson)
        self.assertEqual(brinson["mode"], "asset_class")
        self.assertEqual(brinson["benchmark_mode"], "auto_equal_weight")
        self.assertEqual(sorted(s["sector"] for s in brinson["sectors"]),
                         ["医药", "金融"])
        self.assertEqual(brinson["substituted_missing_previous"], 0)
        # 600000: +2.01%、300750: −1.99%；末日权重 0.51/0.49
        self.assertAlmostEqual(brinson["portfolio_return"],
                               0.51 * 0.0201 + 0.49 * (-0.0199), places=9)
        self.assertAlmostEqual(brinson["benchmark_return"],
                               (0.0201 + (-0.0199)) / 2.0, places=9)
        # _round_values 6 位舍入 → 可加性残差 < 1e-5
        self.assertAlmostEqual(
            brinson["allocation"] + brinson["selection"]
            + brinson["interaction"],
            brinson["portfolio_return"] - brinson["benchmark_return"],
            places=5)
        self.assertAlmostEqual(brinson["selection"], 0.0, places=9)
        self.assertAlmostEqual(brinson["interaction"], 0.0, places=9)
        self.assertNotIn(b"NaN", resp.data)
        self.assertNotIn(b"Infinity", resp.data)


class BrinsonTest(unittest.TestCase):
    """T6：brinson_section（外层）+ brinson_from_rows（内层纯函数）。

    外层快路（行已带 industry+return → 直通内层，不触映射/推算）用计划
    给定 fixture 钉；mv 环比推算、清盘回退、替代计数由外层用例各自钉。
    """

    def test_three_factor_additivity(self):
        # 计划给定 fixture（硬不变量）：三因子之和 == 组合收益 − 基准收益
        from app.report.attribution import brinson_section
        rows = [
            {"date": "d1", "security": "A", "industry": "金融", "weight": 0.5,
             "return": 0.02},
            {"date": "d1", "security": "B", "industry": "金融", "weight": 0.2,
             "return": 0.01},
            {"date": "d1", "security": "C", "industry": "医药", "weight": 0.3,
             "return": -0.01},
        ]   # 基准权重 {金融:0.5, 医药:0.5}；基准行业收益由同基准标的算
        out = brinson_section(rows, bench_weights={"金融": 0.5, "医药": 0.5})
        total_excess = out["portfolio_return"] - out["benchmark_return"]
        self.assertAlmostEqual(
            out["allocation"] + out["selection"] + out["interaction"],
            total_excess, places=9)

    def test_outer_success_shape_no_value_key(self):
        # 成功段契约：不带占位 "value" 键（降级段才有）
        from app.report.attribution import brinson_section
        rows = [
            {"date": "d1", "security": "A", "industry": "金融", "weight": 0.6,
             "return": 0.02},
            {"date": "d1", "security": "B", "industry": "医药", "weight": 0.4,
             "return": 0.01},
        ]
        out = brinson_section(rows, bench_weights={"金融": 0.5, "医药": 0.5})
        self.assertNotIn("value", out)
        self.assertIn("sectors", out)

    def test_inner_pure_rows_selection_nonzero(self):
        # 内层直接钉：吃「已映射已推收益」行 + 外部基准行业收益
        from app.report.attribution import brinson_from_rows
        rows = [
            {"date": "d1", "security": "A", "industry": "金融", "weight": 0.6,
             "return": 0.02},
            {"date": "d1", "security": "B", "industry": "医药", "weight": 0.4,
             "return": 0.01},
        ]
        out = brinson_from_rows(
            rows, bench_weights={"金融": 0.5, "医药": 0.5},
            bench_returns={"金融": 0.01, "医药": 0.02})
        self.assertAlmostEqual(out["portfolio_return"], 0.016, places=12)
        self.assertAlmostEqual(out["benchmark_return"], 0.015, places=12)
        self.assertAlmostEqual(out["allocation"], -0.001, places=12)
        self.assertAlmostEqual(out["selection"], 0.0, places=12)
        self.assertAlmostEqual(out["interaction"], 0.002, places=12)
        self.assertAlmostEqual(
            out["allocation"] + out["selection"] + out["interaction"],
            out["active_return"], places=12)
        self.assertEqual(out["mode"], "asset_class")
        self.assertEqual(out["benchmark_mode"], "explicit")
        json.dumps(out, allow_nan=False)

    def test_inner_auto_equal_weight_benchmark(self):
        # 基准缺省：组合行业等权（vibe auto_equal_weight 同式）；基准
        # 行业收益无外部源 → 同标的近似（vibe symbol-mode）→ sel/inter 恒 0
        from app.report.attribution import brinson_from_rows
        rows = [
            {"date": "d1", "security": "A", "industry": "金融", "weight": 0.7,
             "return": 0.02},
            {"date": "d1", "security": "B", "industry": "医药", "weight": 0.3,
             "return": -0.01},
        ]
        out = brinson_from_rows(rows)
        self.assertEqual(out["benchmark_mode"], "auto_equal_weight")
        self.assertAlmostEqual(out["benchmark_return"], 0.005, places=12)
        self.assertAlmostEqual(out["selection"], 0.0, places=12)
        self.assertAlmostEqual(out["interaction"], 0.0, places=12)
        self.assertAlmostEqual(
            out["allocation"] + out["selection"] + out["interaction"],
            out["active_return"], places=12)

    def test_inner_cash_residual_sector(self):
        # 权重和 <1 → 残余现金入 Cash 行业（收益 0，vibe 同式）
        from app.report.attribution import brinson_from_rows
        rows = [
            {"date": "d1", "security": "A", "industry": "金融", "weight": 0.4,
             "return": 0.05},
        ]
        out = brinson_from_rows(rows)
        sectors = {s["sector"]: s for s in out["sectors"]}
        self.assertIn("Cash", sectors)
        self.assertAlmostEqual(sectors["Cash"]["portfolio_weight"], 0.6,
                               places=12)
        self.assertAlmostEqual(out["portfolio_return"], 0.4 * 0.05, places=12)
        self.assertAlmostEqual(
            out["allocation"] + out["selection"] + out["interaction"],
            out["active_return"], places=9)

    def test_inner_degrade_leverage(self):
        # 权重和 >1（做空/杠杆）→ 三因子恒等式不成立 → null+note
        from app.report.attribution import brinson_from_rows
        rows = [
            {"date": "d1", "security": "A", "industry": "金融", "weight": 0.6,
             "return": 0.02},
            {"date": "d1", "security": "B", "industry": "医药", "weight": 0.6,
             "return": 0.01},
        ]
        out = brinson_from_rows(rows)
        self.assertIsNone(out["value"])
        self.assertIn("超过 1", out["note"])

    def test_inner_degrade_no_usable_rows(self):
        from app.report.attribution import brinson_from_rows
        self.assertIsNone(brinson_from_rows([])["value"])
        out = brinson_from_rows(
            [{"date": "d1", "security": "A", "industry": "金融",
              "weight": 0.5}])          # 无 return → 行不可用
        self.assertIsNone(out["value"])
        self.assertIn("note", out)

    def test_outer_infers_returns_from_market_value(self):
        # 外层推算：r_t = mv_t/mv_{t-1}−1 逐日复利 → 全窗口累计收益；
        # 行业经 industry_map 注入（离线）
        from app.report.attribution import brinson_section
        rows = [
            {"date": "2026-01-05", "security": "600000.XSHG", "weight": 0.5,
             "market_value": 100000.0},
            {"date": "2026-01-05", "security": "300750.XSHE", "weight": 0.5,
             "market_value": 100000.0},
            {"date": "2026-01-06", "security": "600000.XSHG", "weight": 0.51,
             "market_value": 102000.0},
            {"date": "2026-01-06", "security": "300750.XSHE", "weight": 0.49,
             "market_value": 99000.0},
        ]
        out = brinson_section(rows,
                              industry_map={"600000.XSHG": "金融",
                                            "300750.XSHE": "医药"})
        self.assertNotIn("value", out)
        self.assertAlmostEqual(out["portfolio_return"],
                               0.51 * 0.02 + 0.49 * (-0.01), places=12)
        self.assertAlmostEqual(out["benchmark_return"], 0.005, places=12)
        self.assertAlmostEqual(
            out["allocation"] + out["selection"] + out["interaction"],
            out["active_return"], places=9)
        self.assertEqual(out["substituted_missing_previous"], 0)

    def test_outer_substitutes_missing_previous_value(self):
        # 缺前值（第 2 日首次建仓）→ 当日用同行业已知收益（末日权重加权）
        # 代入，计数进 substituted_missing_previous + notes
        from app.report.attribution import brinson_section
        rows = [
            {"date": "d1", "security": "A", "industry": "金融", "weight": 1.0,
             "market_value": 100.0},
            {"date": "d2", "security": "A", "industry": "金融", "weight": 0.5,
             "market_value": 102.0},
            {"date": "d2", "security": "B", "industry": "金融", "weight": 0.5,
             "market_value": 100.0},      # 无前值 → 替代为 A 当日 +2%
        ]
        out = brinson_section(rows)
        self.assertEqual(out["substituted_missing_previous"], 1)
        self.assertTrue(any("替代" in n for n in out["notes"]))
        self.assertAlmostEqual(
            out["allocation"] + out["selection"] + out["interaction"],
            out["active_return"], places=9)

    def test_outer_liquidation_row_stepback(self):
        # 末日全零（回测结束清盘，vibe 同式）→ 回退上一日持仓行 + note
        from app.report.attribution import brinson_section
        rows = [
            {"date": "d1", "security": "A", "industry": "金融", "weight": 0.5,
             "market_value": 100.0},
            {"date": "d1", "security": "B", "industry": "医药", "weight": 0.5,
             "market_value": 100.0},
            {"date": "d2", "security": "A", "industry": "金融", "weight": 0.5,
             "market_value": 102.0},
            {"date": "d2", "security": "B", "industry": "医药", "weight": 0.5,
             "market_value": 99.0},
            {"date": "d3", "security": "A", "industry": "金融", "weight": 0.0,
             "market_value": 0.0},
            {"date": "d3", "security": "B", "industry": "医药", "weight": 0.0,
             "market_value": 0.0},
        ]
        out = brinson_section(rows)
        self.assertNotIn("value", out)
        self.assertTrue(any("清盘" in n for n in out["notes"]))
        weights = {s["sector"]: s["portfolio_weight"] for s in out["sectors"]}
        self.assertAlmostEqual(weights["金融"], 0.5, places=12)
        # d3 清盘日不入收益链（mv≤0 视作未持仓）→ 累计收益仍 ±2%/−1%
        returns = {s["sector"]: s["portfolio_return"] for s in out["sectors"]}
        self.assertAlmostEqual(returns["金融"], 0.02, places=12)
        self.assertAlmostEqual(returns["医药"], -0.01, places=12)

    def test_outer_degrade_without_market_value(self):
        # 全序列无 market_value（且行不带收益）→ 推不出收益 → null+note
        from app.report.attribution import brinson_section
        rows = [
            {"date": "d1", "security": "A", "industry": "金融", "weight": 0.5},
            {"date": "d2", "security": "A", "industry": "金融", "weight": 0.5},
        ]
        out = brinson_section(rows)
        self.assertIsNone(out["value"])
        self.assertEqual(out["note"], "持仓权重不足以推收益")

    def test_outer_degrade_single_day(self):
        # 单日持仓窗口：环比无从起算 → null+note（降级先于行业映射）
        from app.report.attribution import brinson_section
        out = brinson_section(
            [{"date": "d1", "security": "A", "weight": 0.5,
              "market_value": 100.0}])
        self.assertIsNone(out["value"])
        self.assertEqual(out["note"], "持仓权重不足以推收益")

    def test_outer_symbol_mode_skips_industry(self):
        # vibe symbol-mode：每标自成一行业，不触行业映射
        from app.report.attribution import brinson_section
        rows = [
            {"date": "2026-01-05", "security": "A", "weight": 0.5,
             "market_value": 100.0},
            {"date": "2026-01-05", "security": "B", "weight": 0.5,
             "market_value": 100.0},
            {"date": "2026-01-06", "security": "A", "weight": 0.51,
             "market_value": 102.0},
            {"date": "2026-01-06", "security": "B", "weight": 0.49,
             "market_value": 99.0},
        ]
        out = brinson_section(rows, mode="symbol")
        self.assertNotIn("value", out)
        self.assertEqual(out["mode"], "symbol")
        self.assertEqual(sorted(s["sector"] for s in out["sectors"]),
                         ["A", "B"])


class IndustryMappingTest(unittest.TestCase):
    """T6：app/report/industry.map_industries。打桩方式=替换模块级
    _load_map（数据源缝），进程缓存 _MAP/_LOADED 存档还原。"""

    def setUp(self):
        from app.report import industry
        self.mod = industry
        self._old = (dict(industry._MAP), industry._LOADED,
                     industry._load_map)
        industry._MAP = {}
        industry._LOADED = False

    def tearDown(self):
        m, loaded, loader = self._old
        self.mod._MAP = m
        self.mod._LOADED = loaded
        self.mod._load_map = loader

    def test_symbol_forms_and_cache(self):
        calls = []

        def loader():
            calls.append(1)
            return {"600000": "银行", "300750": "医药生物"}

        self.mod._load_map = loader
        out = self.mod.map_industries(["600000.XSHG", "sh.600000", "600000",
                                       "510300.XSHG", "999999"])
        self.assertEqual(out["600000.XSHG"], "银行")     # 聚宽后缀
        self.assertEqual(out["sh.600000"], "银行")        # 交易所前缀
        self.assertEqual(out["600000"], "银行")           # 裸 6 位码
        self.assertEqual(out["510300.XSHG"], "其他")      # 未命中
        self.assertEqual(out["999999"], "其他")
        self.assertEqual(len(calls), 1)
        out2 = self.mod.map_industries(["300750.XSHE"])
        self.assertEqual(out2["300750.XSHE"], "医药生物")
        self.assertEqual(len(calls), 1)                   # 进程缓存，不再加载

    def test_loader_failure_degrades_without_poisoning_cache(self):
        def boom():
            raise RuntimeError("数据源不可达")

        self.mod._load_map = boom
        out = self.mod.map_industries(["600000.XSHG"])
        self.assertEqual(out, {"600000.XSHG": "其他"})
        self.assertFalse(self.mod._LOADED)   # 失败不固化：下次调用重试
        self.mod._load_map = lambda: {"600000": "银行"}
        self.assertEqual(self.mod.map_industries(["600000.XSHG"])["600000.XSHG"],
                         "银行")


class JsonFiniteExtremesTest(unittest.TestCase):
    """T5 结转 M-1 补牙：_json_finite/_ols 极端直测（该防线此前零覆盖，
    上轮审查实证无牙齿）。"""

    def test_json_finite_recurses_all_containers(self):
        from app.report.attribution import _json_finite
        src = {"a": float("inf"),
               "b": [float("nan"), {"c": -1e400}, (1e400, 0.5)],
               "s": "x", "i": 3, "n": None, "ok": 1.5}
        out = _json_finite(src)
        self.assertIsNone(out["a"])
        self.assertIsNone(out["b"][0])
        self.assertIsNone(out["b"][1]["c"])
        self.assertIsInstance(out["b"][2], list)     # tuple → list
        self.assertIsNone(out["b"][2][0])
        self.assertEqual(out["b"][2][1], 0.5)
        self.assertEqual(out["s"], "x")
        self.assertEqual(out["i"], 3)
        self.assertIsNone(out["n"])
        self.assertEqual(out["ok"], 1.5)
        json.dumps(out, allow_nan=False)

    def test_ols_inf_input_nonfinite_output_finitized(self):
        # 含 inf 入参（全正 inf：闭式解出段 alpha/beta 为 nan）→ 直接
        # dumps 必炸（牙齿）→ _json_finite 钉转 None
        from app.report.attribution import _json_finite, _ols
        x = [0.01, -0.01, 0.02] * 5
        y = [float("inf")] * 15
        fit = _ols(x, y)
        self.assertIsNotNone(fit)
        self.assertTrue(any(isinstance(v, float) and not math.isfinite(v)
                            for v in fit.values()))
        with self.assertRaises(ValueError):
            json.dumps(fit, allow_nan=False)
        clean = _json_finite(fit)
        self.assertIsNone(clean["alpha"])
        self.assertIsNone(clean["beta"])
        json.dumps(clean, allow_nan=False)

    def test_ols_mixed_inf_raises_but_section_filters_first(self):
        # 已知边缘：异号 inf 混入 → math.fsum 直接 ValueError（不产
        # 非有限值）。该路径被 factor_section 上游成对剔除封住：同样
        # 含 inf 的入参走段函数不抛、出段 JSON 合法。
        from app.report.attribution import _ols, factor_section
        x = [0.01, -0.01, 0.02] * 5
        y = [0.01, -0.01, float("inf")] * 5
        with self.assertRaises(ValueError):
            _ols(x, y)
        out = factor_section(y, x, window=10)   # inf 日成对剔除后 10 点回归
        self.assertIsNotNone(out["beta"])
        json.dumps(out, allow_nan=False)


if __name__ == "__main__":
    unittest.main()
