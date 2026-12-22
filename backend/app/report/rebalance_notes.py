# -*- coding: utf-8 -*-
"""调仓笔记（计划 C T7），纯函数。

移植源 vibe-trading agent/backtest/rebalance_notes.py:34
``compute_rebalance_notes``。vibe 语义：目标持仓 DataFrame（日期×标的）
**逐日环比**，换手 = 0.5×Σ|Δ权重|，>ε 记一次调仓（entries/exits/
top_moves）；执行侧证据（``compute_rebalance_execution_evidence`` 的
rebalance_executed_* 三键）来自引擎 fill 记录。

本仓库版对齐统一 payload 行契约（``{date, security, weight}``，T4
sources.py），语义换为**「目标 vs 实际」逐日差异**：target_positions 本期
恒空（引擎升级后可用），届时端点用实际持仓行喂 ``actual_rows``。
**vibe 的 fill 级执行证据段本期以「实际≠目标」差异行代替**（差异本身就是
目标未达成的证据），``EVIDENCE_SUBSTITUTE_NOTE`` 常量供端点注记。逐行结构
（date/turnover/entries/exits/top_moves）与 vibe 同式；``top_n``/``epsilon``
缺省同 vibe（5/1e-6）。与 vibe 两处有意差异（照抄语义后的适配）：

- 输出为**逐日列表**（任务钉定 ``out[0]["turnover"]`` 索引形状），vibe 的
  dict 外壳（rebalances+summary）由 ``summarize_rebalance_notes`` 补齐
  summary 侧（target_change_count/turnover_total/mean/max/
  largest_rebalance_date 同式，target_change_count = 换手>ε 的日数）。
- 每个对齐日都出行（漂移证据序列），不再按 >ε 过滤整行；ε 只过滤
  entries/exits/top_moves 明细与 summary 计数（漂移天天有、过滤应看明细）。

权重解析：非有限/缺失 → 0.0（vibe ``fillna(0.0)`` 同式）。并列同幅动按
标的出现顺序取先到者（vibe ``sorted`` 稳定排序同式）。出段过
``attribution._json_finite``，``json.dumps(allow_nan=False)`` 必过。
依赖仅 stdlib（math）。
"""
from __future__ import annotations

import math

from app.report.attribution import _finite_float, _json_finite

#: 逐日保留的最大动量条目数（vibe top_n 同值缺省）
DEFAULT_TOP_N = 5
#: 换手/动量明细的「无变化」阈值（vibe epsilon 同值缺省）
DEFAULT_EPSILON = 1e-6
#: 执行证据段替代注记（任务钉定：vibe rebalance_executed_* 待引擎接入）
EVIDENCE_SUBSTITUTE_NOTE = ("执行证据段本期以「实际≠目标」权重差异行代替"
                            "（fill 级证据待引擎接入）")


def _weights_by_date(rows) -> dict[str, dict[str, float]]:
    """行 {date, security, weight} → {日期: {标的: 权重}}；非有限权重→0。"""
    out: dict[str, dict[str, float]] = {}
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        date = row.get("date")
        security = str(row.get("security") or "").strip()
        if date is None or not security:
            continue
        weight = _finite_float(row.get("weight"))
        out.setdefault(str(date), {})[security] = (
            weight if weight is not None else 0.0)
    return out


def compute_rebalance_notes(target_rows, actual_rows, *,
                            top_n: int = DEFAULT_TOP_N,
                            epsilon: float = DEFAULT_EPSILON) -> list[dict]:
    """目标行 × 实际行按日对齐 → 逐日漂移笔记列表（vibe 行结构同式）。

    每个「目标与实际都有」的日期出一条（按日期升序）：
    ``{date, turnover=0.5×Σ|实际−目标|, entries（目标 0→实际新进）,
    exits（实际退出）, top_moves（|Δ| 降序、from=目标 to=实际）,
    max_drift（|Δ| 最大标的与幅度，并列取先出现者）}``。
    输入皆按 vibe 语义把非有限/缺失权重视作 0；无对齐日 → ``[]``。
    """
    targets = _weights_by_date(target_rows)
    actuals = _weights_by_date(actual_rows)
    common_dates = sorted(set(targets) & set(actuals))

    notes: list[dict] = []
    for date in common_dates:
        target_day = targets[date]
        actual_day = actuals[date]
        securities = list(dict.fromkeys(
            list(target_day) + [s for s in actual_day if s not in target_day]))
        deltas = []
        for security in securities:
            delta = actual_day.get(security, 0.0) - target_day.get(security, 0.0)
            deltas.append((security, target_day.get(security, 0.0),
                           actual_day.get(security, 0.0), delta))
        turnover = 0.5 * math.fsum(abs(d[3]) for d in deltas)
        entries = [{"security": s, "weight": a}
                   for s, t, a, _ in deltas
                   if abs(t) <= epsilon and abs(a) > epsilon]
        exits = [{"security": s, "weight": t}
                 for s, t, a, _ in deltas
                 if abs(a) <= epsilon and abs(t) > epsilon]
        moves = sorted(
            ({"security": s, "from": t, "to": a, "delta": d}
             for s, t, a, d in deltas if abs(d) > epsilon),
            key=lambda move: -abs(move["delta"]))   # 稳定排序（vibe 同式）
        max_drift = ({"security": moves[0]["security"],
                      "delta": moves[0]["delta"]}
                     if moves else {"security": None, "delta": 0.0})
        notes.append({"date": date, "turnover": turnover,
                      "entries": entries, "exits": exits,
                      "top_moves": moves[:max(int(top_n or 0), 0)],
                      "max_drift": max_drift})
    return _json_finite(notes)


def summarize_rebalance_notes(notes: list[dict], *,
                              epsilon: float = DEFAULT_EPSILON) -> dict:
    """vibe summary 同式聚合（target_change_count + turnover 总/均/最大）。

    **口径差异（审查 f 项）**：vibe 的 rebalances 已滤掉 ≤ε 行，其
    turnover_total/mean/max 天然只覆盖 >ε 日；本实现逐日证据序列含
    ≤ε 漂移行，三个 turnover 聚合量覆盖**全体对齐日**（漂移证据完整
    保留），仅 target_change_count 与 vibe 同径（>ε 计数）。是否把
    三聚合量收敛到 >ε 日，待 T8+ 真实目标数据接入后统一评估。
    """
    turnovers = [n["turnover"] for n in notes or []
                 if isinstance(n, dict) and n.get("turnover") is not None]
    changed = [n for n in (notes or [])
               if isinstance(n, dict) and (n.get("turnover") or 0.0) > epsilon]
    largest = (max(changed, key=lambda n: n["turnover"])["date"]
               if changed else None)
    return _json_finite({
        "target_change_count": len(changed),
        "turnover_total": math.fsum(turnovers),
        "turnover_mean": (math.fsum(turnovers) / len(turnovers)
                          if turnovers else 0.0),
        "turnover_max": max(turnovers) if turnovers else 0.0,
        "largest_rebalance_date": largest,
    })
