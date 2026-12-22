# -*- coding: utf-8 -*-
"""计划 C T7：调仓笔记（app/report/rebalance_notes.py）。

移植源 vibe-trading agent/backtest/rebalance_notes.py:34
compute_rebalance_notes（目标持仓 DataFrame 逐日环比）；本仓库版对齐
统一 payload 行契约 {date, security, weight}，且本期目标持仓缺失 →
「目标 vs 实际」逐日差异即执行证据替代品（vibe
compute_rebalance_execution_evidence 的 fills 证据段待引擎接入）。
行结构（date/turnover/entries/exits/top_moves）与 vibe 同式。
"""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class RebalanceNotesTest(unittest.TestCase):
    def test_drift_and_turnover(self):
        # 计划给定 fixture：target {A:0.6,B:0.4}，actual {A:0.5,B:0.5} →
        # 换手=Σ|Δ|/2=0.1、最大漂移标的 A（-0.1）
        from app.report.rebalance_notes import compute_rebalance_notes
        out = compute_rebalance_notes(
            [{"date": "d1", "security": "A", "weight": 0.6},
             {"date": "d1", "security": "B", "weight": 0.4}],
            [{"date": "d1", "security": "A", "weight": 0.5},
             {"date": "d1", "security": "B", "weight": 0.5}])
        self.assertAlmostEqual(out[0]["turnover"], 0.1)
        self.assertEqual(out[0]["date"], "d1")
        # 并列同幅时按标的出现顺序取先到者（vibe 稳定排序同式）
        self.assertEqual(out[0]["max_drift"]["security"], "A")
        self.assertAlmostEqual(out[0]["max_drift"]["delta"], -0.1, places=12)

    def test_multi_date_alignment_and_order(self):
        # 只对「目标与实际都有」的日期出笔记，按日期升序
        from app.report.rebalance_notes import compute_rebalance_notes
        out = compute_rebalance_notes(
            [{"date": "d2", "security": "A", "weight": 0.5},
             {"date": "d1", "security": "A", "weight": 0.5},
             {"date": "d3", "security": "A", "weight": 0.5}],   # 实际缺 d3
            [{"date": "d1", "security": "A", "weight": 0.5},
             {"date": "d2", "security": "A", "weight": 0.6}])
        self.assertEqual([n["date"] for n in out], ["d1", "d2"])
        self.assertAlmostEqual(out[0]["turnover"], 0.0)
        self.assertAlmostEqual(out[1]["turnover"], 0.05)

    def test_entries_exits_and_max_drift(self):
        # vibe 同式：entries=实际新进（目标 0 → 实际 >ε）、exits=实际退出；
        # 最大漂移取 |Δ| 最大者
        from app.report.rebalance_notes import compute_rebalance_notes
        out = compute_rebalance_notes(
            [{"date": "d1", "security": "A", "weight": 0.5},
             {"date": "d1", "security": "B", "weight": 0.5}],
            [{"date": "d1", "security": "A", "weight": 0.8},
             {"date": "d1", "security": "C", "weight": 0.2}])
        note = out[0]
        # Δ = A +0.3、B −0.5、C +0.2 → 换手 Σ|Δ|/2 = 0.5
        self.assertAlmostEqual(note["turnover"], 0.5)
        self.assertEqual([e["security"] for e in note["entries"]], ["C"])
        self.assertEqual([e["security"] for e in note["exits"]], ["B"])
        self.assertEqual(note["max_drift"]["security"], "B")
        self.assertAlmostEqual(note["max_drift"]["delta"], -0.5, places=12)
        moves = {m["security"]: m for m in note["top_moves"]}
        self.assertAlmostEqual(moves["A"]["from"], 0.5, places=12)
        self.assertAlmostEqual(moves["A"]["to"], 0.8, places=12)

    def test_top_moves_sorted_desc_and_capped(self):
        # vibe 同式：|Δ| 降序、top_n 截断
        from app.report.rebalance_notes import compute_rebalance_notes
        target = [{"date": "d1", "security": s, "weight": w} for s, w in
                  (("A", 0.3), ("B", 0.3), ("C", 0.4))]
        actual = [{"date": "d1", "security": s, "weight": w} for s, w in
                  (("A", 0.0), ("B", 0.1), ("C", 0.3))]   # Δ −0.3/−0.2/−0.1
        out = compute_rebalance_notes(target, actual, top_n=2)
        self.assertEqual([m["security"] for m in out[0]["top_moves"]],
                         ["A", "B"])
        self.assertEqual(out[0]["max_drift"]["security"], "A")

    def test_nonfinite_and_missing_weights_treated_zero(self):
        # vibe 同式：NaN 视作 0；非有限/缺失 weight 同样按 0 参与对齐
        from app.report.rebalance_notes import compute_rebalance_notes
        out = compute_rebalance_notes(
            [{"date": "d1", "security": "A", "weight": float("nan")},
             {"date": "d1", "security": "B", "weight": 1.0}],
            [{"date": "d1", "security": "A", "weight": "x"},
             {"date": "d1", "security": "B"}])
        # A：NaN→0、"x"→0 → Δ0；B：1.0→缺失按 0 → exits 命中、换手 0.5
        self.assertEqual(len(out), 1)
        self.assertAlmostEqual(out[0]["turnover"], 0.5)
        self.assertEqual([e["security"] for e in out[0]["exits"]], ["B"])
        self.assertEqual(out[0]["max_drift"]["security"], "B")

    def test_empty_and_no_overlap(self):
        from app.report.rebalance_notes import compute_rebalance_notes
        self.assertEqual(compute_rebalance_notes([], []), [])
        self.assertEqual(compute_rebalance_notes(
            [{"date": "d1", "security": "A", "weight": 1.0}],
            [{"date": "d2", "security": "A", "weight": 1.0}]), [])
        self.assertEqual(compute_rebalance_notes(None, None), [])

    def test_epsilon_filters_zero_drift(self):
        # ε 以下不入 drift 明细（vibe epsilon=1e-6 同值缺省）
        from app.report.rebalance_notes import compute_rebalance_notes
        out = compute_rebalance_notes(
            [{"date": "d1", "security": "A", "weight": 0.5},
             {"date": "d1", "security": "B", "weight": 0.5}],
            [{"date": "d1", "security": "A", "weight": 0.5000001},
             {"date": "d1", "security": "B", "weight": 0.4999999}])
        self.assertEqual(out[0]["top_moves"], [])
        self.assertIsNone(out[0]["max_drift"]["security"])

    def test_summary_vibe_shape_and_json_legal(self):
        # vibe summary 同式：target_change_count（换手>ε 的日数）+
        # turnover 总/均/最大 + 最大调仓日
        from app.report.rebalance_notes import (compute_rebalance_notes,
                                                summarize_rebalance_notes)
        rows_t = [{"date": "d1", "security": "A", "weight": 0.5},
                  {"date": "d1", "security": "B", "weight": 0.5},
                  {"date": "d2", "security": "A", "weight": 0.5},
                  {"date": "d2", "security": "B", "weight": 0.5}]
        rows_a = [{"date": "d1", "security": "A", "weight": 0.6},
                  {"date": "d1", "security": "B", "weight": 0.4},   # 0.1
                  {"date": "d2", "security": "A", "weight": 0.3},
                  {"date": "d2", "security": "B", "weight": 0.7}]   # 0.2
        notes = compute_rebalance_notes(rows_t, rows_a)
        summary = summarize_rebalance_notes(notes)
        self.assertEqual(summary["target_change_count"], 2)
        self.assertAlmostEqual(summary["turnover_total"], 0.3, places=12)
        self.assertAlmostEqual(summary["turnover_mean"], 0.15, places=12)
        self.assertAlmostEqual(summary["turnover_max"], 0.2, places=12)
        self.assertEqual(summary["largest_rebalance_date"], "d2")
        json.dumps(notes, allow_nan=False)
        json.dumps(summary, allow_nan=False)


if __name__ == "__main__":
    unittest.main()
