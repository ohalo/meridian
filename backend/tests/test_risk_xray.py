# -*- coding: utf-8 -*-
"""计划 C T7：组合风险透视（app/report/risk_xray.py）+
GET /api/reports/<source>/<obj_id>/studio 端点。

移植源 vibe-trading agent/backtest/risk_xray.py:99 compute_risk_xray（吃
收盘价面板）；本仓库版无价格面板 → 标的日收益由持仓 market_value 环比推
（与 T6 Brinson mv 环比同族，attribution._infer_market_value_returns），
无 market_value → 收益推导演段（波动/回撤/尾部/分散/相关）一律 null+note。
端点认证/404/段降级对齐 report_api attribution 先例（test_attribution）。
"""
import json
import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_attribution import _ApiTestBase  # noqa: E402  复用 tmp+env 还原基座


class RiskXrayTest(unittest.TestCase):
    def test_hhi_and_effective_n(self):
        # 计划给定 fixture：两标的等权 → HHI=0.5、有效 N=2；单标的 100%
        # → HHI=1、N=1
        from app.report.risk_xray import compute_risk_xray
        out = compute_risk_xray({"d1": {"A": 0.5, "B": 0.5}})
        self.assertAlmostEqual(out["concentration"]["hhi"], 0.5)
        self.assertAlmostEqual(out["concentration"]["effective_n"], 2.0)
        out2 = compute_risk_xray({"d1": {"A": 1.0}})
        self.assertAlmostEqual(out2["concentration"]["hhi"], 1.0)

    def test_concentration_uses_end_of_period_weights(self):
        # vibe 输入本身是单快照权重（compute_risk_xray 只收一份 weights）；
        # 多日输入 → 取末日持仓（T6 Brinson 末日语义同族）
        from app.report.risk_xray import compute_risk_xray
        out = compute_risk_xray({"d1": {"A": 1.0}, "d2": {"A": 0.5, "B": 0.5}})
        self.assertAlmostEqual(out["concentration"]["hhi"], 0.5)
        self.assertEqual(out["inputs"]["weights_date"], "d2")

    def test_concentration_gross_normalized_top_weights(self):
        # vibe _concentration:221 同式：gross（abs/Σabs）归一 + top1/top3
        from app.report.risk_xray import compute_risk_xray
        out = compute_risk_xray({"d1": {"A": 0.6, "B": 0.3, "C": 0.05,
                                        "D": 0.05}})
        conc = out["concentration"]
        self.assertAlmostEqual(conc["hhi"], 0.36 + 0.09 + 0.0025 + 0.0025)
        self.assertAlmostEqual(conc["top1_weight"], 0.6)
        self.assertAlmostEqual(conc["top3_weight"], 0.95)

    def test_liquidation_end_row_stepback(self):
        # 末日全零（回测结束清盘）→ 回退上一日 + note（vibe :527 /
        # T6 brinson 清盘回退先例同式）
        from app.report.risk_xray import compute_risk_xray
        out = compute_risk_xray({"d1": {"A": 0.5, "B": 0.5},
                                 "d2": {"A": 0.0, "B": 0.0}})
        self.assertAlmostEqual(out["concentration"]["hhi"], 0.5)
        self.assertEqual(out["inputs"]["weights_date"], "d1")
        self.assertTrue(any("清盘" in n for n in out["notes"]))

    def test_no_market_value_sections_null_with_note(self):
        # 任务钉定「缺市值 → 相关段 null+note」：无 mv 时全部收益推导演段
        # 降级，集中度段不受影响（权重够用）
        from app.report.risk_xray import compute_risk_xray
        out = compute_risk_xray({"d1": {"A": 0.5, "B": 0.5},
                                 "d2": {"A": 0.5, "B": 0.5}})
        for key in ("volatility", "drawdown", "tail", "diversification",
                    "correlation"):
            self.assertIsNone(out[key]["value"], key)
            self.assertIn("market_value", out[key]["note"])
        self.assertAlmostEqual(out["concentration"]["hhi"], 0.5)
        json.dumps(out, allow_nan=False)

    def test_volatility_tail_drawdown_from_market_value(self):
        # mv 环比推日收益（同 T6 同族）：A ±2% 交替、B 持平 → 组合 ±1%
        # 波动段 std(ddof=1)×√252；CVaR95=最差 5% 均值（n=2 → 最差 1 个）；
        # 回撤「净值/历史峰值−1」口径（RunReport.vue drawdownSeries:312-320）
        from app.report.risk_xray import compute_risk_xray
        out = compute_risk_xray(
            {"d1": {"A": 0.5, "B": 0.5}, "d2": {"A": 0.5, "B": 0.5},
             "d3": {"A": 0.5, "B": 0.5}},
            {"d1": {"A": 100.0, "B": 100.0},
             "d2": {"A": 102.0, "B": 100.0},
             "d3": {"A": 99.96, "B": 100.0}})
        vol = out["volatility"]
        self.assertNotIn("value", vol)
        self.assertAlmostEqual(vol["daily_vol"], 0.01 * math.sqrt(2.0),
                               places=12)
        self.assertAlmostEqual(vol["annualized_vol"],
                               0.01 * math.sqrt(2.0) * math.sqrt(252.0),
                               places=10)
        tail = out["tail"]
        self.assertAlmostEqual(tail["cvar_95"], -0.01, places=12)
        dd = out["drawdown"]
        self.assertNotIn("value", dd)
        # 净值路径 1 → 1.01 → 1.01×0.99
        self.assertAlmostEqual(dd["max"], 1.01 * 0.99 / 1.01 - 1.0, places=12)
        self.assertEqual(dd["max_start"], "d2")
        self.assertEqual(dd["max_trough"], "d3")
        episodes = dd["episodes"]
        self.assertTrue(episodes["available"])
        self.assertEqual(episodes["total"], 1)
        self.assertEqual(episodes["basis"], "nav_over_peak")
        self.assertIsNotNone(episodes["current"])   # 末日仍在回撤中
        self.assertAlmostEqual(episodes["current"]["depth"], 0.99 - 1.0,
                               places=12)
        json.dumps(out, allow_nan=False)

    def test_correlation_matrix_and_degrade_below_two_periods(self):
        from app.report.risk_xray import compute_risk_xray
        # 完美负相关对：corr 矩阵 [-1]，avg_pairwise_abs=1、max_pair 命中
        out = compute_risk_xray(
            {"d1": {"C": 0.5, "D": 0.5}, "d2": {"C": 0.5, "D": 0.5},
             "d3": {"C": 0.5, "D": 0.5}},
            {"d1": {"C": 100.0, "D": 100.0},
             "d2": {"C": 102.0, "D": 98.0},
             "d3": {"C": 99.96, "D": 99.96}})
        corr = out["correlation"]
        self.assertNotIn("value", corr)
        self.assertEqual(corr["securities"], ["C", "D"])
        self.assertAlmostEqual(corr["matrix"][0][1], -1.0, places=9)
        self.assertAlmostEqual(corr["avg_pairwise_abs"], 1.0, places=9)
        self.assertEqual(corr["max_pair"]["symbols"], ["C", "D"])
        self.assertAlmostEqual(corr["max_pair"]["corr"], -1.0, places=9)
        # 任务钉定：<2 期收益观测 → 相关段 null+note（2 个交易日仅 1 期环比）
        out2 = compute_risk_xray(
            {"d1": {"C": 0.5, "D": 0.5}, "d2": {"C": 0.5, "D": 0.5}},
            {"d1": {"C": 100.0, "D": 100.0}, "d2": {"C": 102.0, "D": 98.0}})
        self.assertIsNone(out2["correlation"]["value"])
        self.assertIn("至少 2 期", out2["correlation"]["note"])
        json.dumps(out, allow_nan=False)
        json.dumps(out2, allow_nan=False)

    def test_diversification_ratio(self):
        # vibe _diversification 同式：Σ|w|·σ_s / σ_p；A ±2%、B 持平 → 1.0
        from app.report.risk_xray import compute_risk_xray
        out = compute_risk_xray(
            {"d1": {"A": 0.5, "B": 0.5}, "d2": {"A": 0.5, "B": 0.5},
             "d3": {"A": 0.5, "B": 0.5}},
            {"d1": {"A": 100.0, "B": 100.0},
             "d2": {"A": 102.0, "B": 100.0},
             "d3": {"A": 99.96, "B": 100.0}})
        self.assertNotIn("value", out["diversification"])
        self.assertAlmostEqual(out["diversification"]["diversification_ratio"],
                               1.0, places=9)

    def test_nonfinite_inputs_never_emit_nonfinite(self):
        # 非有限 weight/mv → 过滤/回推，出段 JSON 合法（T5 收口同式）
        from app.report.risk_xray import compute_risk_xray
        out = compute_risk_xray(
            {"d1": {"A": 0.5, "B": float("nan"), "C": None},
             "d2": {"A": 0.5, "B": 0.5, "C": 0.0},
             "d3": {"A": 0.5, "B": 0.5, "C": 0.0}},
            {"d1": {"A": 100.0, "B": 100.0, "C": float("inf")},
             "d2": {"A": 102.0, "B": None, "C": 10.0},
             "d3": {"A": 99.96, "B": 100.0, "C": 10.0}})
        json.dumps(out, allow_nan=False)
        self.assertNotIn("value", out["concentration"])
        # B 首日无 mv → weight 字段也非有限 → 按 mv 份额回推（首日缺 mv
        # 按 0 权）；C 仅 mv 无 weight → mv 份额回推。均不入崩溃路径
        self.assertAlmostEqual(out["concentration"]["hhi"], 0.5, places=9)

    def test_partial_investment_diversification_normalized(self):
        # 审查阻塞项牙齿（Σw=0.6 部分投资，payload 契约权重含现金）：
        # 分散比分子必须 gross 归一（vibe _validate_weights:90-95 long-only
        # 先归一约定）。手算：A ±2%（σ=0.02√2）、B 平（σ=0），组合 ±1%
        # （σ=0.01√2）→ DR = 0.5×0.02√2/0.01√2 = 1.0；不归一变异
        # = 0.3×0.02√2/0.01√2 = 0.6（线性低估 40%，必红）。
        # 集中度归一不变：gross 份额 .5/.5 → HHI 仍 0.5。
        from app.report.risk_xray import compute_risk_xray
        weights = {"d1": {"A": 0.3, "B": 0.3}, "d2": {"A": 0.3, "B": 0.3},
                   "d3": {"A": 0.3, "B": 0.3}}
        mvs = {"d1": {"A": 100.0, "B": 100.0},
               "d2": {"A": 102.0, "B": 100.0},
               "d3": {"A": 99.96, "B": 100.0}}
        out = compute_risk_xray(weights, mvs)
        self.assertAlmostEqual(out["concentration"]["hhi"], 0.5, places=12)
        self.assertAlmostEqual(
            out["diversification"]["diversification_ratio"], 1.0, places=9)
        json.dumps(out, allow_nan=False)

    def test_cvar95_tail_count_is_ceil_of_five_percent(self):
        # 牙齿（ceil→floor 变异必红）：21 期 → k=ceil(0.05×21)=2，
        # CVaR95 = 最差 2 期均值 (−0.03−0.01)/2 = −0.02；floor → k=1 →
        # tail_observations=1、cvar=−0.03 两处同时红
        from app.report.risk_xray import compute_risk_xray
        returns = [0.01] * 19 + [-0.01, -0.03]
        weights, mvs, value = {}, {}, 100.0
        for i, r in enumerate([0.0] + returns):   # 首日为 mv 基期，无收益
            day = "d{:02d}".format(i + 1)
            value *= 1.0 + r
            weights[day] = {"A": 1.0}
            mvs[day] = {"A": value}
        out = compute_risk_xray(weights, mvs)
        tail = out["tail"]
        self.assertEqual(tail["total_observations"], 21)
        self.assertEqual(tail["tail_observations"], 2)
        self.assertAlmostEqual(tail["cvar_95"], -0.02, places=10)
        self.assertAlmostEqual(tail["var_95"], -0.01, places=10)
        json.dumps(out, allow_nan=False)

    def test_partial_return_day_renormalization(self):
        # 牙齿（删/改 renormalize 变异必红）：C 于 d2 新建仓（无前值 mv →
        # 当日无收益）→ d2 组合收益按已知收益标的（A,B）权重和归一：
        # 0.3×0.02/0.6 = +0.01；d3 A,B,C 全知 → 0.3×(−0.02)/0.9 = −1/150；
        # std(ddof=1) 手算 = √2/120。变异改除全体 held 权重和（0.9）→
        # 两日对称 ±1/150 → vol = √2/150 ≈ 0.00943 红；删计数/删分支 →
        # note 断言红。
        from app.report.risk_xray import compute_risk_xray
        weights = {"d1": {"A": 0.4, "B": 0.4},
                   "d2": {"A": 0.3, "B": 0.3, "C": 0.3},
                   "d3": {"A": 0.3, "B": 0.3, "C": 0.3}}
        mvs = {"d1": {"A": 100.0, "B": 100.0},
               "d2": {"A": 102.0, "B": 100.0, "C": 100.0},
               "d3": {"A": 99.96, "B": 100.0, "C": 100.0}}
        out = compute_risk_xray(weights, mvs)
        self.assertAlmostEqual(out["volatility"]["daily_vol"],
                               math.sqrt(2.0) / 120.0, places=12)
        self.assertTrue(any(n.startswith("1 个观测日") and "重新归一" in n
                            for n in out["notes"]), out["notes"])
        json.dumps(out, allow_nan=False)

    def test_empty_and_none_input_degrade(self):
        from app.report.risk_xray import compute_risk_xray
        for src in ({}, None):
            out = compute_risk_xray(src)
            self.assertIsNone(out["concentration"]["value"])
            self.assertIn("note", out["concentration"])
            json.dumps(out, allow_nan=False)


class ReportStudioApiTest(_ApiTestBase):
    """/studio 端点：认证/404/两段独立降级（brinson 兜底先例同式）。"""

    def _studio(self, run_id):
        return self.client.get(f"/api/reports/batch/{run_id}/studio",
                               headers=self._auth_headers())

    def _mv_positions(self):
        # A：+2%、−2% 交替；B 持平 → 组合日收益 +1%、−1%（末日等权）
        return [
            {"date": "2026-0001", "security": "600000.XSHG",
             "market_value": 100000.0, "weight": 0.5},
            {"date": "2026-0001", "security": "300750.XSHE",
             "market_value": 100000.0, "weight": 0.5},
            {"date": "2026-0002", "security": "600000.XSHG",
             "market_value": 102000.0, "weight": 0.5},
            {"date": "2026-0002", "security": "300750.XSHE",
             "market_value": 100000.0, "weight": 0.5},
            {"date": "2026-0003", "security": "600000.XSHG",
             "market_value": 99960.0, "weight": 0.5},
            {"date": "2026-0003", "security": "300750.XSHE",
             "market_value": 100000.0, "weight": 0.5},
        ]

    def test_requires_auth(self):
        resp = self.client.get("/api/reports/batch/run-1/studio")
        self.assertEqual(resp.status_code, 401)
        self.assertEqual(resp.get_json()["error"]["code"], "UNAUTHORIZED")

    def test_unknown_run_404(self):
        self._seed_batch_run("run-exists")
        resp = self.client.get("/api/reports/batch/run-ghost/studio",
                               headers=self._auth_headers())
        self.assertEqual(resp.status_code, 404)
        self.assertFalse(resp.get_json()["ok"])

    def test_unknown_source_404(self):
        resp = self.client.get("/api/reports/weird/x/studio",
                               headers=self._auth_headers())
        self.assertEqual(resp.status_code, 404)
        self.assertFalse(resp.get_json()["ok"])

    def test_no_positions_both_sections_null_note(self):
        # 无持仓产物 → 两段各 null+note，HTTP 仍 200；target 恒空 →
        # 调仓笔记钉计划文案
        self._seed_batch_run("run-nofile", extracted=None)
        resp = self._studio("run-nofile")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertTrue(data["ok"])
        self.assertIsNone(data["risk_xray"]["value"])
        self.assertEqual(data["risk_xray"]["note"],
                         "该 run 无每日持仓产物，重跑后可用")
        self.assertIsNone(data["rebalance_notes"]["value"])
        self.assertEqual(data["rebalance_notes"]["note"],
                         "目标权重即将随引擎升级可用")
        self.assertNotIn(b"NaN", resp.data)
        self.assertNotIn(b"Infinity", resp.data)

    def test_positions_risk_xray_computed(self):
        # capabilities.positions True → risk_xray 真算；target 本期恒空 →
        # rebalance_notes 维持 null+计划文案
        self._seed_batch_run("run-xray",
                             extracted=self._equity_extracted(
                                 5, positions_rows=self._mv_positions()))
        resp = self._studio("run-xray")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        rx = data["risk_xray"]
        self.assertNotIn("value", rx)
        self.assertAlmostEqual(rx["concentration"]["hhi"], 0.5, places=6)
        self.assertEqual(rx["inputs"]["return_observations"], 2)
        self.assertAlmostEqual(rx["tail"]["cvar_95"], -0.01, places=9)
        self.assertIsNone(data["rebalance_notes"]["value"])
        self.assertEqual(data["rebalance_notes"]["note"],
                         "目标权重即将随引擎升级可用")
        self.assertNotIn(b"NaN", resp.data)
        self.assertNotIn(b"Infinity", resp.data)


if __name__ == "__main__":
    unittest.main()
