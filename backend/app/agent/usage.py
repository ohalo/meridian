# -*- coding: utf-8 -*-
"""agent 任务 token/费用解析（Claude Code stream-json result 事件）。

`claude -p --output-format stream-json` 的收尾 result 事件携带
usage/total_cost_usd/num_turns/duration_ms/model——本模块从任务 jsonl
输出流里解析这些字段，供 runner 收尾入库（meta["usage"]）与 API 存量补采。

健壮性约定：坏行/非 dict 行跳过；多条 result 取最后一条（续跑场景，
事件追加到同一 jsonl）；usage 缺子键→该键 None；文件缺失/不可读→None
不抛（调用方可放心用于收尾路径）。
"""
from __future__ import annotations

import json

# usage 里只保留 4 个规范 token 键（真实事件还带 server_tool_use 等杂键，
# 入库保持扁平小字段）；缺键→None。
_USAGE_KEYS = ("input_tokens", "output_tokens",
               "cache_read_input_tokens", "cache_creation_input_tokens")
_RESULT_KEYS = ("total_cost_usd", "num_turns", "duration_ms", "model")


def parse_usage_from_jsonl(path) -> dict | None:
    """从 jsonl 输出流解析最后一条 result 事件的 token/费用。

    返回扁平 dict（4 个 token 键 + 4 个 result 键，缺→None）；
    无 result 事件 / 文件缺失 / 不可读 → None（不抛异常）。
    """
    last_result = None
    try:
        f = open(path, encoding="utf-8", errors="replace")  # noqa: SIM115
    except OSError:
        return None
    with f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                ev = json.loads(line)
            except ValueError:
                continue  # 坏行跳过
            if not isinstance(ev, dict) or ev.get("type") != "result":
                continue
            last_result = ev  # 多条 result 取最后
    if last_result is None:
        return None
    usage = last_result.get("usage")
    usage = usage if isinstance(usage, dict) else {}
    out = {k: usage.get(k) for k in _USAGE_KEYS}
    out.update({k: last_result.get(k) for k in _RESULT_KEYS})
    return out
