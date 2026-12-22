# -*- coding: utf-8 -*-
"""agent 任务的流程节点计算（process stages，供 UI 展示）。

节点模型（单调前进不回退）：
  locate 定位失败 → analyze 分析根因 → implement 实施修复
  → verify 验证 → report 汇报

分类规则（事件 → 候选节点）：
- MCP 查询工具（mcp__meridian__*）→ locate
- Read/Grep/Glob / 普通 Bash 探索 → analyze
- Edit/Write/apply_strategy_fix → implement
- 测试类 Bash（unittest/pytest/test_*）/ trigger 类 MCP 工具 → verify
- result 事件 → report

单调规则：候选节点落后于当前节点时（如实施后的 list_runs 轮询），
事件计入当前节点、不拉回——UI 因此能稳定显示「走到哪了」。
"""
from __future__ import annotations

import json
import re

MAX_ITEMS_PER_STAGE = 30
MAX_NOTES_PER_STAGE = 6
MAX_CONCLUSIONS_PER_STAGE = 5

STAGE_DEFS = (
    ("locate", "定位失败", "找到受影响策略/运行，读取完整 traceback"),
    ("analyze", "分析根因", "读源码、还原错误链、确定修复方案"),
    ("implement", "实施修复", "修改代码 / 写入版本库"),
    ("verify", "验证", "跑测试 / 重跑策略回测"),
    ("report", "汇报", "汇总根因、修改与验证结果"),
)

_STAGE_ORDER = {k: i for i, (k, _l, _d) in enumerate(STAGE_DEFS)}

# 节点结论标记协议：agent 在每个节点收工时输出
#   【结论|定位失败】一句话结论
# 标记点名节点——即使出现位置与该节点工具调用顺序不符也挂到点名节点。
_CONCLUSION_RE = re.compile(
    r"【结论\|(定位失败|分析根因|实施修复|验证|汇报)】[ \t]*(.+)")
_STAGE_BY_LABEL = {label: key for key, label, _desc in STAGE_DEFS}

_MCP_PREFIX = "mcp__meridian__"

_LOCATE_TOOLS = frozenset({
    "get_run_log", "get_run", "list_runs", "list_strategies",
    "failure_clusters", "batch_status", "get_strategy_source",
    "get_strategy_version", "list_strategy_versions",
    "index_stocks", "query_market", "fundamentals_query", "paper_overview",
})
_IMPLEMENT_TOOLS = frozenset({
    "Edit", "Write", "NotebookEdit", "apply_strategy_fix"})
_VERIFY_TOOLS = frozenset({
    "trigger_rerun_strategy", "trigger_batch", "batch_stop"})
_ANALYZE_TOOLS = frozenset({"Read", "Grep", "Glob"})

# 测试运行识别（宽了会把「grep tests/」误判为验证——只认运行器形态）
_VERIFY_BASH_RE = re.compile(
    r"\bunittest\b|\bpytest\b|\btest_[A-Za-z0-9_]+\b"
    r"|npm\s+(?:run\s+)?test|yarn\s+test|pnpm\s+test", re.I)


def _bare_tool_name(name: str) -> str:
    n = str(name or "")
    return n[len(_MCP_PREFIX):] if n.startswith(_MCP_PREFIX) else n


def classify_event(ev: dict) -> str | None:
    """单事件 → 候选节点 key（None = 不推进节点，如纯文本思考）。"""
    t = ev.get("type")
    if t == "result":
        return "report"
    if t != "assistant":
        return None
    for c in (ev.get("message") or {}).get("content") or []:
        if not isinstance(c, dict) or c.get("type") != "tool_use":
            continue
        name = _bare_tool_name(c.get("name", ""))
        if name in _VERIFY_TOOLS:
            return "verify"
        if name in _IMPLEMENT_TOOLS:
            return "implement"
        if name in _LOCATE_TOOLS:
            return "locate"
        if name in _ANALYZE_TOOLS:
            return "analyze"
        if name == "Bash":
            cmd = str((c.get("input") or {}).get("command", ""))
            return "verify" if _VERIFY_BASH_RE.search(cmd) else "analyze"
    return None


def _brief(input_obj) -> str:
    try:
        s = json.dumps(input_obj or {}, ensure_ascii=False)
    except (TypeError, ValueError):
        s = str(input_obj)
    return s[:120] + ("…" if len(s) > 120 else "")


def compute_stages(events: list) -> dict:
    """事件流 → 节点时间线（单调状态机 + 每节点任务清单）。

    返回 {"current": key, "stages": [{key,label,desc,status,count,
    first_at,last_at,items:[{tool,brief,at}]}]}。
    status：早于当前=done；当前且有事件=current；其余=pending。
    """
    idx = 0  # 当前节点索引（起点 locate）
    counts = [0] * len(STAGE_DEFS)
    items: list[list[dict]] = [[] for _ in STAGE_DEFS]
    first_at: list[str] = [None] * len(STAGE_DEFS)
    last_at: list[str] = [None] * len(STAGE_DEFS)
    conclusions: list[list[str]] = [[] for _ in STAGE_DEFS]
    notes: list[list[str]] = [[] for _ in STAGE_DEFS]
    result_text = ""  # result 事件文本 → 汇报节点结论兜底（模型不配合
    # 输出标记协议时仍有真结论可看）

    for ev in events or []:
        if not isinstance(ev, dict):
            continue
        if ev.get("type") == "result" and not result_text:
            result_text = str(ev.get("result") or "").strip()
        cand = classify_event(ev)
        if cand is not None:
            ci = _STAGE_ORDER[cand]
            if ci > idx:
                idx = ci
            at = str(ev.get("timestamp") or ev.get("ts") or "")
            counts[idx] += 1
            if first_at[idx] is None:
                first_at[idx] = at
            last_at[idx] = at
        # 文本/结论归组（独立于节点推进：普通文本挂当前节点，
        # 标记结论挂点名节点）
        if ev.get("type") == "assistant":
            for c in (ev.get("message") or {}).get("content") or []:
                if not isinstance(c, dict):
                    continue
                if c.get("type") == "tool_use":
                    items[idx].append({
                        "tool": str(c.get("name", "")),
                        "brief": _brief(c.get("input")),
                        "at": str(ev.get("timestamp") or ev.get("ts") or ""),
                    })
                elif c.get("type") == "text":
                    txt = str(c.get("text") or "").strip()
                    if not txt:
                        continue
                    m = _CONCLUSION_RE.search(txt)
                    if m:
                        key = _STAGE_BY_LABEL[m.group(1)]
                        conclusions[_STAGE_ORDER[key]].append(
                            m.group(2).strip()[:500])
                    else:
                        notes[idx].append(txt[:200])

    stages_out = []
    for i, (key, label, desc) in enumerate(STAGE_DEFS):
        if i < idx:
            # 经过但有事件=done；经过但零事件=skipped（查询型任务跳过
            # 实施/验证节点——不能显示成已完成）
            status = "done" if counts[i] > 0 else "skipped"
        elif i == idx and counts[i] > 0:
            status = "current"
        else:
            status = "pending"
        stage_conclusions = conclusions[i][-MAX_CONCLUSIONS_PER_STAGE:]
        if (not stage_conclusions and result_text
                and key == "report" and counts[i] > 0):
            # 兜底：最终 result 文本即汇报结论
            stage_conclusions = [result_text[:300]]
        stages_out.append({
            "key": key, "label": label, "desc": desc, "status": status,
            "count": counts[i], "first_at": first_at[i],
            "last_at": last_at[i],
            "items": items[i][-MAX_ITEMS_PER_STAGE:],
            "conclusions": stage_conclusions,
            "notes": notes[i][-MAX_NOTES_PER_STAGE:],
        })
    return {"current": STAGE_DEFS[idx][0], "stages": stages_out}