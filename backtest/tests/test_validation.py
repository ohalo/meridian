# -*- coding: utf-8 -*-
"""计划 C T8：验证统计（app/report/validation.py）+
GET /api/reports/<source>/<obj_id>/validation 端点。

移植 vibe-trading agent/backtest/validation.py（monte_carlo_test:34 /
bootstrap_sharpe_ci:152 / walk_forward_analysis:248）；本仓库吃统一
payload equity.nav（无 TradeRecord PnL）→ 三件套改 nav 环比日收益驱动，
RNG 一律 np.random.default_rng(seed) 局部实例（全局污染防线有专测）。
口径（分位数线性插值、年化 252、回撤「净值/历史峰值−1」= risk_xray
同式、重排 MC 总收益退化）钉在 validation.py 模块 docstring，测试逐条
钉死。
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


def _fixture_nav():
    """计划字面 fixture：5 日收益循环 ×40 → nav 201 点。"""
    nav = [1.0]
    for r in [0.001, -0.002, 0.003, 0.0005, -0.001] * 40:
        nav.append(nav[-1] * (1 + r))
    return nav


def _max_drawdown(levels):
    """「净值/历史峰值−1」最小值（risk_xray._drawdown_section 同口径），
    测试侧独立实现作交叉验证。"""
    peak = float("-inf")
    worst = 0.0
    for value in levels:
        peak = max(peak, value)
        worst = min(worst, value / peak - 1.0)
    return worst


class ValidationTest(unittest.TestCase):
    """计划字面 fixture（Step 1，原样必须通过）。"""

    def test_deterministic_with_seed(self):
        from app.report.validation import run_validation
        nav = [1.0]
        for r in [0.001, -0.002, 0.003, 0.0005, -0.001] * 40:
            nav.append(nav[-1] * (1 + r))
        a = run_validation(nav, seed=42)
        b = run_validation(nav, seed=42)
        self.assertEqual(a["monte_carlo"]["percentiles"],
                         b["monte_carlo"]["percentiles"])
        self.assertEqual(a["bootstrap"]["sharpe_ci"], b["bootstrap"]["sharpe_ci"])

    def test_walk_forward_segments(self):
        from app.report.validation import run_validation
        nav = [1.001 ** i for i in range(121)]
        out = run_validation(nav, seed=1, segments=3)
        self.assertEqual(len(out["walk_forward"]), 3)
        self.assertTrue(all("sharpe" in s for s in out["walk_forward"]))


class ValidationSeedTest(unittest.TestCase):
    def test_different_seed_changes_output(self):
        # 固定种子牙齿：异 seed 输出必不等（同 seed 等由计划 fixture 钉）
        from app.report.validation import run_validation
        nav = _fixture_nav()
        a = run_validation(nav, seed=42)
        b = run_validation(nav, seed=7)
        self.assertNotEqual(a["bootstrap"]["sharpe_ci"],
                            b["bootstrap"]["sharpe_ci"])
        self.assertNotEqual(
            a["monte_carlo"]["percentiles"]["max_drawdown"],
            b["monte_carlo"]["percentiles"]["max_drawdown"])

    def test_global_random_state_untouched(self):
        # 经典 bug 防线：实现若用 np.random.seed / 全局 np.random → 全局
        # MT19937 状态被推进 → 本例红
        from app.report.validation import run_validation
        np.random.seed(12345)
        state_before = np.random.get_state()
        run_validation(_fixture_nav(), seed=99)
        state_after = np.random.get_state()
        self.assertEqual(state_after[1].tolist(), state_before[1].tolist())
        self.assertEqual(state_after[2], state_before[2])


class ValidationMonteCarloTest(unittest.TestCase):
    def test_permutation_properties(self):
        # 重排 MC 的真实数学性质：总收益 Π(1+r) 与顺序无关 → 分布退化
        # （p5=p50=p95=实际、实际值分位=1.0）；波动只体现在路径依赖的
        # 最大回撤分布（p5<p95 —— 「没真重排」变异的牙齿）。
        from app.report.validation import run_validation
        nav = _fixture_nav()
        out = run_validation(nav, seed=42)["monte_carlo"]
        self.assertEqual(out["n_simulations"], 1000)
        tr = out["percentiles"]["total_return"]
        self.assertAlmostEqual(tr["p5"], out["actual"]["total_return"],
                               places=12)
        self.assertEqual(tr["p5"], tr["p50"])
        self.assertEqual(tr["p50"], tr["p95"])
        self.assertEqual(out["actual_percentile"]["total_return"], 1.0)
        dd = out["percentiles"]["max_drawdown"]
        self.assertLess(dd["p5"], dd["p95"])          # 重排必然产生回撤展布
        self.assertLessEqual(dd["p5"], dd["p50"])
        self.assertLessEqual(dd["p50"], dd["p95"])
        # 实际回撤可落在带外（原序恰逢超浅回撤是合法观测），只钉值域
        self.assertLessEqual(-1.0, dd["p5"])
        self.assertLessEqual(dd["p95"], 0.0)

    def test_total_return_and_drawdown_definitions(self):
        # 实际值口径交叉验证：总收益 = nav[-1]/nav[0]−1；回撤 =
        # 「净值/历史峰值−1」最小值（risk_xray 同式，峰值含起点）
        from app.report.validation import run_validation
        nav = _fixture_nav()
        out = run_validation(nav, seed=42)["monte_carlo"]
        self.assertAlmostEqual(out["actual"]["total_return"],
                               nav[-1] / nav[0] - 1.0, places=9)
        self.assertAlmostEqual(out["actual"]["max_drawdown"],
                               _max_drawdown(nav), places=9)


class ValidationBootstrapTest(unittest.TestCase):
    def test_ci_shape_and_ordering(self):
        from app.report.validation import run_validation
        out = run_validation(_fixture_nav(), seed=42)["bootstrap"]
        self.assertEqual(out["n_bootstrap"], 2000)
        self.assertEqual(out["confidence"], 0.95)
        ci = out["sharpe_ci"]
        self.assertLess(ci["lower"], ci["upper"])
        self.assertLessEqual(ci["lower"], out["observed_sharpe"])
        self.assertLessEqual(out["observed_sharpe"], ci["upper"])
        dd_ci = out["max_drawdown_ci"]
        self.assertLessEqual(dd_ci["lower"], dd_ci["upper"])
        json.dumps(out, allow_nan=False)

    def test_sharpe_annualization_252(self):
        # 观测夏普 = mean/std(ddof=1)×√252（risk_xray._std 同口径，
        # 偏离 vibe ddof=0 —— 口径钉 docstring）
        from app.report.validation import run_validation
        nav = _fixture_nav()
        returns = [nav[i] / nav[i - 1] - 1.0 for i in range(1, len(nav))]
        mean = math.fsum(returns) / len(returns)
        std = math.sqrt(math.fsum((r - mean) ** 2
                                  for r in returns) / (len(returns) - 1))
        expected = mean / std * math.sqrt(252.0)
        out = run_validation(nav, seed=42)["bootstrap"]
        self.assertAlmostEqual(out["observed_sharpe"], expected, places=9)


class ValidationZeroStdTest(unittest.TestCase):
    def test_constant_returns_degrade_not_nan(self):
        # std=0（计划 fixture 1.001**i！夏普分母为 0）→ bootstrap 段
        # null+note、walk_forward 各段 sharpe None+note，不崩不 NaN
        from app.report.validation import run_validation
        nav = [1.001 ** i for i in range(121)]
        out = run_validation(nav, seed=1, segments=3)
        boot = out["bootstrap"]
        self.assertIsNone(boot["value"])
        self.assertIn("note", boot)
        for seg in out["walk_forward"]:
            self.assertIsNone(seg["sharpe"])
            self.assertIn("note", seg)
        # MC 段不依赖方差 → 仍可用（重排路径全部相同 → 回撤分布退化合法）
        self.assertIn("percentiles", out["monte_carlo"])
        text = json.dumps(out, allow_nan=False)
        self.assertNotIn("NaN", text)
        self.assertNotIn("Infinity", text)


class ValidationWalkForwardTest(unittest.TestCase):
    def test_segments_cover_all_returns(self):
        # 段界连续、不重叠、并集覆盖：收益观测数（后段含边界日，vibe
        # includes_boundary_returns 同式）合计 = len(nav)−1，且各段收益
        # 链乘 = 全区间总收益
        from app.report.validation import run_validation
        nav = _fixture_nav()
        out = run_validation(nav, seed=42, segments=3)
        segs = out["walk_forward"]
        self.assertEqual([s["segment"] for s in segs], [1, 2, 3])
        self.assertEqual(sum(s["return_observations"] for s in segs),
                         len(nav) - 1)
        chain = 1.0
        for s in segs:
            chain *= 1.0 + s["return"]
        self.assertAlmostEqual(chain - 1.0, nav[-1] / nav[0] - 1.0,
                               places=9)
        self.assertTrue(all(math.isfinite(s["return"]) for s in segs))
        self.assertTrue(all(s["max_drawdown"] <= 0.0 for s in segs))

    def test_dates_passthrough(self):
        from app.report.validation import run_validation
        nav = _fixture_nav()
        dates = [f"d{i:03d}" for i in range(len(nav))]
        segs = run_validation(nav, seed=42, segments=3, dates=dates)["walk_forward"]
        self.assertEqual(segs[0]["start_date"], "d000")
        self.assertEqual(segs[-1]["end_date"], f"d{len(nav) - 1:03d}")


class ValidationDegradeTest(unittest.TestCase):
    def _assert_all_null_note(self, out):
        self.assertIsNone(out["monte_carlo"]["value"])
        self.assertIn("note", out["monte_carlo"])
        self.assertIsNone(out["bootstrap"]["value"])
        self.assertIn("note", out["bootstrap"])
        self.assertIsNone(out["walk_forward"]["value"])
        self.assertIn("note", out["walk_forward"])

    def test_nav_29_degrades_all_sections(self):
        # 计划钉定：nav 长度 < 30 → 各段 null+note
        from app.report.validation import run_validation
        nav = [1.001 ** i for i in range(29)]
        self.assertEqual(len(nav), 29)
        self._assert_all_null_note(run_validation(nav, seed=42))

    def test_nav_30_boundary_computed(self):
        # <30 边界的另一侧：恰好 30 → 三段正常计算
        from app.report.validation import run_validation
        nav = [1.0]
        for r in [0.001, -0.002, 0.003] * 10:
            nav.append(nav[-1] * (1 + r))
        nav = nav[:30]
        out = run_validation(nav, seed=42)
        self.assertIn("percentiles", out["monte_carlo"])
        self.assertIn("sharpe_ci", out["bootstrap"])
        self.assertEqual(len(out["walk_forward"]), 5)   # 默认 5 段（vibe 同值）

    def test_nonfinite_and_nonpositive_nav_degrade(self):
        from app.report.validation import run_validation
        nav = _fixture_nav()
        bad = list(nav)
        bad[10] = float("nan")
        self._assert_all_null_note(run_validation(bad, seed=42))
        bad0 = list(nav)
        bad0[5] = 0.0
        self._assert_all_null_note(run_validation(bad0, seed=42))
        self._assert_all_null_note(run_validation([], seed=42))

    def test_rounded_minus_one_return_degrades(self):
        # 审查 T8 实证：连续正有限 nav 若相邻比值 <~1e-16（如 1.0→1e-300），
        # 日收益 r 浮点舍入恰为 -1.0 → math.log1p(-1) 域外抛 ValueError。
        # 模块承诺「数据问题不抛」→ 构造 returns 时校验，三段 null+note
        from app.report.validation import run_validation
        nav = [1.0] + [1e-300] * 35
        out = run_validation(nav, seed=42)
        self._assert_all_null_note(out)
        self.assertTrue(any("-100%" in n for n in out["notes"]))
        text = json.dumps(out, allow_nan=False)
        self.assertNotIn("NaN", text)
        self.assertNotIn("Infinity", text)

    def test_extreme_magnitude_nav_byte_finite(self):
        # 审查 T8 牙齿缺口：极端量级 nav（0.5→1e308 平台，相邻比值上溢
        # inf）使 MC 分位数带产生 inf/NaN → 出段必被 _json_finite 收口。
        # 牙齿：删 _json_finite 变异后 json.dumps(allow_nan=False) 直接
        # 抛 Out of range（审查实证，此前该防线零覆盖）
        from app.report.validation import run_validation
        nav = [0.5] + [1e308] * 40
        out = run_validation(nav, seed=42)
        text = json.dumps(out, allow_nan=False)      # 必过
        self.assertNotIn("NaN", text)
        self.assertNotIn("Infinity", text)
        self.assertIn("percentiles", out["monte_carlo"])
        # 比值 inf → 组合收益 std 非有限 → 夏普不可识别 → bootstrap 降级
        self.assertIsNone(out["bootstrap"]["value"])

    def test_default_seed_and_output_finite(self):
        # 默认 seed=20261215（计划钉定）；输出字节级 JSON 合法
        from app.report.validation import DEFAULT_SEED, run_validation
        self.assertEqual(DEFAULT_SEED, 20261215)
        out = run_validation(_fixture_nav())
        self.assertEqual(out["seed"], 20261215)
        text = json.dumps(out, allow_nan=False)
        self.assertNotIn("NaN", text)
        self.assertNotIn("Infinity", text)


class _ApiTestBase(unittest.TestCase):
    """tmp base_dir + batch sqlite + Flask app + env 精确存档恢复
    （test_attribution._ApiTestBase / test_report_sources._Base 先例）。"""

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
    def _equity_extracted(n=130):
        bench_r = np.linspace(0.0002, 0.0008, n)
        strat_r = 0.0003 + 1.5 * bench_r
        return {
            "summary": {"benchmark": "000300.XSHG"},
            "equity": {
                "dates": [f"2026-{i:03d}" for i in range(n)],
                "nav": list(np.cumprod(1.0 + strat_r)),
                "benchmark_nav": list(np.cumprod(1.0 + bench_r)),
            },
            "trades": [],
        }


class ReportValidationApiTest(_ApiTestBase):
    URL = "/api/reports/batch/{}/validation"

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
        resp = self.client.get("/api/reports/weird/x/validation",
                               headers=self._auth_headers())
        self.assertEqual(resp.status_code, 404)
        self.assertFalse(resp.get_json()["ok"])

    def test_missing_equity_200_null_note(self):
        # 无 extracted.json → nav 空（<30）→ 各段 null+note，HTTP 恒 200
        self._seed_batch_run("run-nofile", extracted=None)
        resp = self.client.get(self.URL.format("run-nofile"),
                               headers=self._auth_headers())
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertTrue(data["ok"])
        self.assertIsNone(data["monte_carlo"]["value"])
        self.assertIn("note", data["monte_carlo"])
        self.assertIsNone(data["bootstrap"]["value"])
        self.assertIn("note", data["bootstrap"])
        self.assertIsNone(data["walk_forward"]["value"])
        self.assertIn("note", data["walk_forward"])
        self.assertNotIn(b"NaN", resp.data)
        self.assertNotIn(b"Infinity", resp.data)

    def test_full_run_sections(self):
        self._seed_batch_run("run-full",
                             extracted=self._equity_extracted(130))
        resp = self.client.get(self.URL.format("run-full"),
                               headers=self._auth_headers())
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertEqual(data["seed"], 20261215)          # 默认种子回显
        mc = data["monte_carlo"]
        self.assertEqual(mc["n_simulations"], 1000)
        self.assertEqual(sorted(mc["percentiles"]),
                         ["max_drawdown", "total_return"])
        self.assertEqual(sorted(mc["percentiles"]["total_return"]),
                         ["p5", "p50", "p95"])
        boot = data["bootstrap"]
        self.assertEqual(sorted(boot["sharpe_ci"]), ["lower", "upper"])
        self.assertEqual(boot["n_bootstrap"], 2000)
        self.assertEqual(len(data["walk_forward"]), 5)    # 默认 5 段
        self.assertTrue(all("sharpe" in s for s in data["walk_forward"]))
        self.assertEqual(data["walk_forward"][0]["start_date"], "2026-000")
        self.assertNotIn(b"NaN", resp.data)
        self.assertNotIn(b"Infinity", resp.data)

    def test_seed_query_param(self):
        self._seed_batch_run("run-seed",
                             extracted=self._equity_extracted(130))
        headers = self._auth_headers()
        a = self.client.get(self.URL.format("run-seed") + "?seed=42",
                            headers=headers)
        b = self.client.get(self.URL.format("run-seed") + "?seed=42",
                            headers=headers)
        c = self.client.get(self.URL.format("run-seed") + "?seed=7",
                            headers=headers)
        self.assertEqual(a.status_code, 200)
        self.assertEqual(a.get_json()["seed"], 42)
        self.assertEqual(a.get_json()["monte_carlo"], b.get_json()["monte_carlo"])
        self.assertNotEqual(a.get_json()["bootstrap"]["sharpe_ci"],
                            c.get_json()["bootstrap"]["sharpe_ci"])

    def test_invalid_seed_400(self):
        self._seed_batch_run("run-badseed",
                             extracted=self._equity_extracted(130))
        headers = self._auth_headers()
        for bad in ("abc", "-1", "1.5", ""):
            resp = self.client.get(
                self.URL.format("run-badseed") + f"?seed={bad}",
                headers=headers)
            self.assertEqual(resp.status_code, 400, msg=f"seed={bad!r}")
            self.assertFalse(resp.get_json()["ok"])


if __name__ == "__main__":
    unittest.main()
