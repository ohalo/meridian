# -*- coding: utf-8 -*-
"""agent 任务流程节点（stages）计算测试。

节点模型：定位失败 → 分析根因 → 实施修复 → 验证 → 汇报（单调前进不回退）。
分类规则：MCP 查询工具→定位；Read/Grep/Glob/普通 Bash→分析；Edit/Write/
apply_strategy_fix→实施；测试类 Bash / trigger 类工具→验证；result→汇报。
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.agent import stages  # noqa: E402


def _tool(name, **inp):
    return {"type": "assistant", "message": {"content": [
        {"type": "tool_use", "name": name, "input": inp}]}}


def _text(t):
    return {"type": "assistant", "message": {"content": [
        {"type": "text", "text": t}]}}


def _bash(cmd):
    return _tool("Bash", command=cmd)


def _result():
    return {"type": "result", "subtype": "success", "result": "done"}


class ComputeStagesTestCase(unittest.TestCase):
    def test_full_pipeline_advances_monotonically(self):
        events = [
            _tool("mcp__meridian__get_run_log", run_id="r1"),
            _tool("mcp__meridian__list_runs", status="failed"),
            _text("先看 traceback"),
            _tool("Read", file_path="/x/jq_compat.py"),
            _tool("Grep", pattern="subportfolios"),
            _tool("Edit", file_path="/x/jq_compat.py"),
            _bash(".venv/bin/python -m unittest discover tests"),
            _tool("mcp__meridian__trigger_rerun_strategy",
                  strategy_id="s1"),
            _tool("mcp__meridian__list_runs", strategy_id="s1"),
            _result(),
        ]
        out = stages.compute_stages(events)
        self.assertEqual(out["current"], "report")
        by_key = {s["key"]: s for s in out["stages"]}
        for k in ("locate", "analyze", "implement", "verify", "report"):
            self.assertEqual(by_key[k]["status"], "done" if k != "report"
                             else "current", k)
        self.assertGreaterEqual(by_key["locate"]["count"], 2)
        self.assertEqual(by_key["implement"]["count"], 1)

    def test_stage_never_regresses(self):
        # 实施之后的查询类工具（轮询 list_runs）不得把节点拉回定位
        events = [
            _tool("mcp__meridian__get_run_log", run_id="r1"),
            _tool("Read", file_path="/x.py"),
            _tool("Edit", file_path="/x.py"),
            _tool("mcp__meridian__list_runs", strategy_id="s1"),
            _tool("mcp__meridian__get_run", run_id="r2"),
        ]
        out = stages.compute_stages(events)
        self.assertEqual(out["current"], "implement")
        by_key = {s["key"]: s for s in out["stages"]}
        self.assertEqual(by_key["verify"]["status"], "pending")
        # list_runs/get_run 仍计入 verify 的轮询语义？——不：单调规则下归
        # 当前节点（implement）计数，verify 保持 pending
        self.assertEqual(by_key["implement"]["count"], 3)

    def test_query_only_task_ends_at_analyze(self):
        events = [
            _tool("mcp__meridian__batch_status"),
            _tool("mcp__meridian__failure_clusters"),
            _result(),
        ]
        out = stages.compute_stages(events)
        self.assertEqual(out["current"], "report")
        by_key = {s["key"]: s for s in out["stages"]}
        self.assertEqual(by_key["implement"]["count"], 0)
        # 查询型任务经过实施节点但零事件 → skipped（不是 done/pending）
        self.assertEqual(by_key["implement"]["status"], "skipped")
        self.assertEqual(by_key["verify"]["status"], "skipped")

    def test_items_capped_and_brief(self):
        events = [_tool("Read", file_path="/very/long/path/" + "x" * 300)] \
            * 40
        out = stages.compute_stages(events)
        by_key = {s["key"]: s for s in out["stages"]}
        self.assertEqual(by_key["analyze"]["count"], 40)
        self.assertLessEqual(len(by_key["analyze"]["items"]),
                             stages.MAX_ITEMS_PER_STAGE)
        for it in by_key["analyze"]["items"]:
            self.assertTrue(len(it["brief"]) <= 130)

    def test_empty_events(self):
        out = stages.compute_stages([])
        self.assertEqual(out["current"], "locate")
        self.assertEqual(len(out["stages"]), len(stages.STAGE_DEFS))
        self.assertTrue(all(s["status"] == "pending" for s in out["stages"]))

    def test_unrelated_bash_counts_as_analyze(self):
        events = [
            _bash("git diff --stat"),
            _bash("ps aux | grep claude"),
        ]
        out = stages.compute_stages(events)
        self.assertEqual(out["current"], "analyze")

    def test_conclusion_marker_attaches_to_named_stage(self):
        events = [
            _tool("mcp__meridian__get_run_log", run_id="r1"),
            _text("【结论|定位失败】发现 2 个策略因 subportfolios 缺属性失败"),
            _tool("Read", file_path="/x/jq_compat.py"),
            _text("【结论|分析根因】JQContextProxy 缺 subportfolios 属性，方案=单账户=[portfolio]"),
            _tool("Edit", file_path="/x/jq_compat.py"),
            _text("【结论|实施修复】jq_compat.py 增加 subportfolios 属性"),
            _bash(".venv/bin/python -m unittest discover tests"),
            _text("【结论|验证】248 测试通过，两策略重跑 success"),
            _result(),
        ]
        out = stages.compute_stages(events)
        by_key = {s["key"]: s for s in out["stages"]}
        self.assertEqual(by_key["locate"]["conclusions"],
                         ["发现 2 个策略因 subportfolios 缺属性失败"])
        self.assertIn("方案=单账户", by_key["analyze"]["conclusions"][0])
        self.assertIn("success", by_key["verify"]["conclusions"][0])

    def test_plain_text_attributed_to_current_stage_notes(self):
        events = [
            _tool("mcp__meridian__get_run_log", run_id="r1"),
            _text("先确认工具可用性，读一下 mcp_server 源码"),
            _tool("Read", file_path="/x.py"),
            _text("需要看 JQContextProxy 的透传逻辑"),
        ]
        out = stages.compute_stages(events)
        by_key = {s["key"]: s for s in out["stages"]}
        self.assertIn("先确认工具可用性", by_key["locate"]["notes"][0])
        self.assertIn("JQContextProxy", by_key["analyze"]["notes"][0])

    def test_marker_for_later_stage_attaches_regardless_of_position(self):
        # 标记点名「验证」——即使出现在 verify 工具之前也挂到 verify
        events = [
            _text("【结论|验证】提前写好的验证结论"),
            _tool("mcp__meridian__get_run_log", run_id="r1"),
        ]
        out = stages.compute_stages(events)
        by_key = {s["key"]: s for s in out["stages"]}
        self.assertEqual(by_key["verify"]["conclusions"],
                         ["提前写好的验证结论"])
        self.assertEqual(by_key["locate"]["conclusions"], [])

    def test_notes_capped(self):
        events = [_text(f"过程记录 {i}") for i in range(20)]
        out = stages.compute_stages(events)
        by_key = {s["key"]: s for s in out["stages"]}
        self.assertLessEqual(len(by_key["locate"]["notes"]),
                             stages.MAX_NOTES_PER_STAGE)

    def test_result_text_becomes_report_conclusion_fallback(self):
        # 模型不输出标记协议时，result 文本兜底为汇报节点结论
        events = [
            _tool("mcp__meridian__batch_status"),
            {"type": "result", "subtype": "success",
             "result": "批次 20261215151942 已结束：84 策略，成功 2 失败 78"},
        ]
        out = stages.compute_stages(events)
        by_key = {s["key"]: s for s in out["stages"]}
        self.assertEqual(by_key["report"]["conclusions"],
                         ["批次 20261215151942 已结束：84 策略，成功 2 失败 78"])

    def test_marker_takes_priority_over_result_text(self):
        events = [
            _text("【结论|汇报】标记协议的最终结论"),
            {"type": "result", "subtype": "success", "result": "原始结果文本"},
        ]
        out = stages.compute_stages(events)
        by_key = {s["key"]: s for s in out["stages"]}
        self.assertEqual(by_key["report"]["conclusions"],
                         ["标记协议的最终结论"])


if __name__ == "__main__":
    unittest.main()