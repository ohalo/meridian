# -*- coding: utf-8 -*-
"""组合工作室风险透视（计划 C T7），纯函数。

移植源 vibe-trading agent/backtest/risk_xray.py:99 ``compute_risk_xray``。
关键取数差异：vibe 吃收盘价面板（pandas close 列 × 权重）；本仓库统一
payload 持仓行只有 ``{date, security, weight, market_value}``、无价格面板
→ 标的日收益由 market_value 环比推（r_t = mv_t/mv_{t-1}−1，与 T6 Brinson
``attribution._infer_market_value_returns`` 的 mv 环比链同族，持仓不变近似，
调仓日的成交现金流会摊进环比收益）。**缺 market_value → 波动/回撤/尾部/
分散/相关五个收益推导演段一律 null+note（``{"value": None, "note": …}``
降级段，brinson 先例同式）**；集中度段只吃权重、不受影响。

各段语义（vibe 钉点后落地）：

- concentration（vibe ``_concentration``:221 同式）：权重按 gross 归一
  （|w|/Σ|w|）→ hhi=Σshare²、effective_n=1/hhi（hhi≤0 → None）、
  top1/top3。权重向量取**末日持仓**——vibe 的输入本身是单快照权重
  （run 级由调用方喂一份 weights），多日输入取末日即其快照语义在本仓库
  的对应物；末日全零（回测结束清盘）→ 回退上一日 + note（vibe
  attribution_core :527 / T6 brinson 清盘回退先例同式）。
- 组合日收益：mv 环比推标的日收益，当日组合收益 = Σ w_s·r_s，权重取
  **当日** payload 权重（偏离 vibe 单快照：payload 本身是逐日序列；
  当日权重缺失/非有限的标的按 mv 份额回推，T6 ``_mv_end_weights``
  语义同式）；当日有标的推不出收益 → 按已知收益标的的权重和重新归一
  （vibe history-filter 幸存者 renormalize 同族），计数入 notes；全日
  无一可推 → 整日跳过并计数。
- volatility：样本 std（ddof=1）× √252（vibe ``_volatility`` annualize
  √ppy 同族，ppy 钉 252 = attribution.DEFAULT_BARS_PER_YEAR 同值）。
- drawdown：「净值/历史峰值−1」口径——与前端 RunReport.vue
  ``drawdownSeries``(RunReport.vue:312-320) 逐行一致：running peak、
  ``v/peak−1``、peak≤0 → null。净值路径 = 首观察日 1.0 起步 +
  (1+r) 复合（vibe ``_drawdown``:341 初始高水位 1.0 同族）。episodes：
  dd<0 的连续观测段（peak/trough/depth/recovery/观测数），恢复容差
  1e-12、按深度取最深 5 段（vibe risk_xray_drawdowns :12-13 同值）；
  财富 ≤0 → available=False + reason（vibe :54 非正财富守卫同式）。
- tail：CVaR95 = 组合日收益最差 5% 均值（历史模拟，离散实现取
  ceil(0.05n) 个最差观测、至少 1 个；样本 <20 天实际占比 >5% 时入
  notes），var_95 取该分位点收益。**与 vibe ``_tail_risk``:363 的偏离**：
  vibe 以损失域（正数）报 VaR/ES，本报日收益域（负数即亏损），与报告
  其他收益字段同域，量值同为分位/均值语义。
- diversification（vibe ``_diversification``:380 同式）：参与标的 gross
  归一后 Σ(|w|/Σ|w|)·σ_s / σ_p——vibe ``_validate_weights``:90-95 的
  long-only「先归一到和 1 再进全部计算」约定；payload 权重含现金可
  Σw<1，不归一入分子会被线性低估。**权重快照张力（审查裁决 a）**：
  vibe run 级权重来自目标持仓帧窗口均值（``average_invested_weights``
  :432），本仓库 target_positions 恒空、且 mv 环比收益链本身是实际持仓
  轨迹 → 取末日实际持仓 gross 归一（T6 末日语义同族）；调仓频繁 run
  该段偏末日快照风险而非全窗平均风险，待 T8+ 目标帧可用再评估切换。
  σ_p≤0 → null+note；可用标的 <2 → null+note。
- correlation：持仓标的日收益两两 Pearson，**每对各自取双方都有有限
  收益的观测日**（成对有限过滤同族）；任务钉定「<2 期 → 整段 null+
  note」；单标的恒价对 → 该对相关 None 且不拖累其他对（vibe
  ``_correlation``:403 flat holding 语义）。

全有限收口：出段一律过 ``attribution._json_finite``，
``json.dumps(..., allow_nan=False)`` 必过（T5 先例）。依赖仅 stdlib
（math），输入为普通 dict（容忍 None/非数值）。
"""
from __future__ import annotations

import math

from app.report.attribution import _finite_float, _json_finite

#: 年化折算因子（attribution.DEFAULT_BARS_PER_YEAR / vibe 252 同值）
PERIODS_PER_YEAR = 252
#: 波动/尾部段最少组合收益观测数（std 无偏与最差 5% 的最低要求）
_MIN_VOL_OBS = 2
#: 相关段最少收益观测期数（任务钉定 <2 期 → null+note）
_MIN_CORR_OBS = 2
#: 回撤 episodes 展示上限 / 恢复容差（vibe risk_xray_drawdowns :12-13 同值）
_EPISODE_LIMIT = 5
_RECOVERY_RTOL = 1e-12
#: 权重和归一除零守卫（当日已知收益标的权重和低于此值 → 整日跳过）
_WEIGHT_SUM_EPS = 1e-12

_NOTE_NO_POSITIONS = "无可用持仓权重，风险透视各段跳过"
_NOTE_NO_MV = ("持仓行无 market_value，无法经 mv 环比推标的日收益，"
               "本段不可用（与 T6 Brinson mv 环比同族限制）")
_NOTE_FEW_OBS = "组合收益观测不足（mv 环比需至少 2 个交易日持仓行）"


def _degraded(note: str) -> dict:
    """降级段（与 brinson ``_brinson_degraded`` 同形：value=None+单数 note）。"""
    return {"value": None, "note": note}


def _std(values: list[float]) -> float | None:
    """样本标准差（ddof=1，vibe pandas std 同口径）；n<2 → None。"""
    n = len(values)
    if n < 2:
        return None
    mean = math.fsum(values) / n
    var = math.fsum((v - mean) ** 2 for v in values) / (n - 1)
    return math.sqrt(var)


def _group_by_date(rows_by_date) -> dict[str, dict]:
    """容错：None/非 dict 值剔除，日期统一 str。"""
    out: dict[str, dict] = {}
    for date, per_sec in (rows_by_date or {}).items():
        if not isinstance(per_sec, dict):
            continue
        day: dict[str, object] = {}
        for security, value in per_sec.items():
            name = str(security).strip()
            if name:
                day[name] = value
        if day:
            out[str(date)] = day
    return out


def _effective_day_weights(date: str, weights_day: dict,
                           mv_day: dict) -> dict[str, float]:
    """单日有效权重：weight 有限 → 用之；缺失/非有限 → mv 份额回推
    （T6 ``_mv_end_weights`` 语义同式）；两者皆无 → 0 权不入。"""
    securities = sorted(set(weights_day) | set(mv_day))
    resolved: dict[str, float] = {}
    mv_totals = 0.0
    for security in securities:
        mv = _finite_float(mv_day.get(security))
        if mv is not None and mv > 0.0:
            mv_totals += mv
    for security in securities:
        weight = _finite_float(weights_day.get(security))
        if weight is None:
            mv = _finite_float(mv_day.get(security))
            weight = (mv / mv_totals
                      if mv is not None and mv > 0.0 and mv_totals > 0.0
                      else 0.0)
        resolved[security] = weight
    return resolved


def _end_weights(weights_by_date: dict, mv_by_date: dict, notes: list):
    """末日有效权重 + 清盘回退（vibe :527 / T6 先例同式）。"""
    dates = sorted(set(weights_by_date) | set(mv_by_date))
    if not dates:
        return None, None
    day = dates[-1]
    weights = _effective_day_weights(day, weights_by_date.get(day, {}),
                                     mv_by_date.get(day, {}))
    if (not any(w != 0.0 for w in weights.values())
            and len(dates) >= 2):
        day = dates[-2]
        weights = _effective_day_weights(day, weights_by_date.get(day, {}),
                                         mv_by_date.get(day, {}))
        notes.append(f"末日持仓全零（回测结束清盘），"
                     f"权重与集中度改用 {day} 持仓行")
    return day, weights


def _concentration(weights: dict[str, float]) -> dict:
    """vibe ``_concentration``:221 同式：gross 归一 → hhi/effective_n/top。"""
    gross = [abs(w) for w in weights.values()]
    total = math.fsum(gross)
    if total > 0.0:
        gross = [g / total for g in gross]
    hhi = math.fsum(g * g for g in gross)
    order = sorted(gross, reverse=True)
    return {
        "hhi": hhi,
        "effective_n": (1.0 / hhi) if hhi > 0.0 else None,
        "top1_weight": order[0] if order else None,
        "top3_weight": math.fsum(order[:3]) if order else None,
    }


def _return_series(weights_by_date: dict, mv_by_date: dict,
                   notes: list) -> tuple[list, list, dict, int, int]:
    """mv 环比链 → 组合日收益序列。

    返回 ``(port_returns, obs_dates, security_returns{sec:{date:r}},
    renormalized_days, skipped_days)``；无 mv 链（不足 2 日有正 mv）→
    空序列（调用方按缺市值降级）。
    """
    dates = sorted(set(weights_by_date) | set(mv_by_date))
    mv: dict[str, dict[str, float]] = {}
    for date in dates:
        for security, value in mv_by_date.get(date, {}).items():
            parsed = _finite_float(value)
            if parsed is not None and parsed > 0.0:
                mv.setdefault(security, {})[date] = parsed
    if not mv or len(dates) < 2:
        return [], [], {}, 0, 0

    port_returns: list[float] = []
    obs_dates: list[str] = []
    security_returns: dict[str, dict[str, float]] = {}
    renormalized_days = 0
    skipped_days = 0
    for i in range(1, len(dates)):
        prev_date, date = dates[i - 1], dates[i]
        day_weights = _effective_day_weights(
            date, weights_by_date.get(date, {}), mv_by_date.get(date, {}))
        known: dict[str, float] = {}
        for security, series in mv.items():
            prev = series.get(prev_date)
            cur = series.get(date)
            if prev and cur is not None:
                r = cur / prev - 1.0
                if math.isfinite(r):
                    known[security] = r
                    security_returns.setdefault(security, {})[date] = r
        held = [s for s, w in day_weights.items() if w != 0.0]
        usable = [s for s in held if s in known]
        weight_sum = math.fsum(day_weights[s] for s in usable)
        if not usable or abs(weight_sum) <= _WEIGHT_SUM_EPS:
            skipped_days += 1
            continue
        if len(usable) < len(held):
            renormalized_days += 1
        port_returns.append(
            math.fsum(day_weights[s] * known[s] for s in usable) / weight_sum)
        obs_dates.append(date)
    if renormalized_days:
        notes.append(f"{renormalized_days} 个观测日有持仓缺当日 mv 环比收益，"
                     "组合收益按已知收益持仓的权重和重新归一")
    if skipped_days:
        notes.append(f"{skipped_days} 个观测日持仓全部推不出收益，整日跳过")
    return port_returns, obs_dates, security_returns, renormalized_days, \
        skipped_days


def _volatility_section(port_returns: list) -> dict:
    if len(port_returns) < _MIN_VOL_OBS:
        return _degraded(f"波动段跳过：{_NOTE_FEW_OBS}")
    vol = _std(port_returns)
    if vol is None:
        return _degraded(f"波动段跳过：{_NOTE_FEW_OBS}")
    return {"daily_vol": vol,
            "annualized_vol": vol * math.sqrt(float(PERIODS_PER_YEAR))}


def _drawdown_section(port_returns: list, obs_dates: list,
                      first_date: str | None) -> dict:
    if not port_returns or first_date is None:
        return _degraded("回撤段跳过：无组合净值路径（需至少 1 期组合日收益）")
    # 净值路径：首观察日 1.0 起步（RunReport.vue drawdownSeries:312-320
    # 「净值/历史峰值−1」作用对象；vibe :341 初始高水位同族）
    path: list[tuple[str, float]] = [(first_date, 1.0)]
    wealth = 1.0
    for date, r in zip(obs_dates, port_returns):
        wealth *= 1.0 + r
        path.append((date, wealth))

    peak = float("-inf")
    peak_date = None
    dd_values: list[float] = []
    snapped: list[tuple[str, float]] = []
    for date, value in path:
        if math.isclose(value, peak, rel_tol=_RECOVERY_RTOL, abs_tol=0.0):
            value = peak
        if value > peak:
            peak, peak_date = value, date
        snapped.append((date, value))
        # RunReport.vue 口径 peak≤0 → null；本实现净值路径含起点 1.0 →
        # peak≥1.0，else 分支不可达，0.0 仅防御兜底（审查笔误修正注记）
        dd_values.append(value / peak - 1.0 if peak > 0.0 else 0.0)

    trough_i = min(range(len(dd_values)), key=lambda i: dd_values[i])
    max_dd = dd_values[trough_i]
    pre_max_i = max(range(trough_i + 1), key=lambda i: snapped[i][1])

    episodes = _drawdown_episodes(snapped, port_returns)
    return {"max": max_dd,
            "max_start": snapped[pre_max_i][0],
            "max_trough": snapped[trough_i][0],
            "episodes": episodes}


def _drawdown_episodes(path: list[tuple[str, float]],
                       port_returns: list) -> dict:
    """净值/历史峰值−1 口径的回撤段列表（vibe describe_drawdown_episodes
    的 stdlib 简化实现：连续 dd<0 观测段 + 恢复点）。"""
    result: dict = {"available": True, "reason": None,
                    "basis": "nav_over_peak", "duration_unit": "observations",
                    "recovery_rtol": _RECOVERY_RTOL, "total": 0,
                    "limit": _EPISODE_LIMIT, "items": [], "current": None}
    if any(value <= 0.0 for _, value in path):
        result.update(available=False, reason="non_positive_wealth",
                      total=None)
        return result

    items: list[dict] = []
    peak_value = float("-inf")
    peak_date = None
    peak_index = 0
    ongoing: dict | None = None
    for i, (date, value) in enumerate(path):
        if value >= peak_value:
            if ongoing is not None:
                done = _finalize_episode(ongoing, i, date)
                items.append(done)
                ongoing = None
            peak_value, peak_date, peak_index = value, date, i
            continue
        if ongoing is None:
            ongoing = {"peak": peak_date, "peak_value": peak_value,
                       "peak_index": peak_index, "trough": date,
                       "trough_value": value}
        elif value < ongoing["trough_value"]:
            ongoing["trough"] = date
            ongoing["trough_value"] = value
    if ongoing is not None:
        last = _finalize_episode(ongoing, len(path) - 1, None)
        items.append(last)
        result["current"] = last
    result["total"] = len(items)
    result["items"] = sorted(items, key=lambda e: e["depth"])[:_EPISODE_LIMIT]
    return result


def _finalize_episode(ongoing: dict, end_index: int,
                      recovery: str | None) -> dict:
    depth = (ongoing["trough_value"] / ongoing["peak_value"] - 1.0
             if ongoing["peak_value"] > 0.0 else None)
    return {"peak": ongoing["peak"], "trough": ongoing["trough"],
            "recovery": recovery, "depth": depth,
            "duration_bars": end_index - ongoing["peak_index"]}


def _tail_section(port_returns: list) -> dict:
    if len(port_returns) < _MIN_VOL_OBS:
        return _degraded(f"尾部段跳过：{_NOTE_FEW_OBS}")
    ordered = sorted(port_returns)
    n = len(ordered)
    k = max(1, math.ceil(0.05 * n))
    cvar = math.fsum(ordered[:k]) / k
    var_95 = ordered[k - 1] if k <= n else None
    return {"var_95": var_95, "cvar_95": cvar,
            "tail_observations": k, "total_observations": n,
            "method": "historical simulation (non-parametric)"}


def _diversification_section(security_returns: dict,
                             end_weights: dict | None,
                             port_returns: list) -> dict:
    """分散比（vibe ``_diversification``:380 同式）：gross 归一参与标的
    权重 × 各自日波动，除以组合日波动。**权重快照张力（审查裁决 a）**：
    此处末日持仓 vs vibe run 级的目标持仓帧窗口均值
    （``average_invested_weights``:432）——target 帧本期恒空、收益链亦为
    实际持仓轨迹，故取末日实际持仓 gross 归一；调仓频繁 run 偏末日
    快照风险，T8+ 目标帧可用后再评估。分子不归一会随 Σw<1（payload
    权重含现金）线性低估（vibe ``_validate_weights``:90-95 先归一约定）。
    """
    if not end_weights or not any(w != 0.0 for w in end_weights.values()):
        return _degraded("分散段跳过：无可用末日权重")
    asset_vols: dict[str, float] = {}
    for security, series in security_returns.items():
        vol = _std(sorted(series.values()))
        if vol is not None and math.isfinite(vol):
            asset_vols[security] = vol
    if len(asset_vols) < 2:
        return _degraded("分散段跳过：可用收益序列的持仓标的不足 2 个")
    port_vol = _std(port_returns)
    if port_vol is None or port_vol <= 0.0 or not math.isfinite(port_vol):
        return _degraded("分散段跳过：组合方差为零")
    # vibe 约定（模块口径 :10-12 + ``_validate_weights``:90-95）：long-only
    # 权重先归一到和 1 再进全部计算。本仓库 payload 权重 = mv/total_value
    # （含现金、Σw 可 <1），不归一直接入分子 → DR 被线性低估（审查阻塞项，
    # Σw=0.6 例低估 40%）→ 按参与标的 gross 归一，与集中度同款；无收益
    # 序列的末日持仓不入分母（vibe history-filter 幸存者 renormalize 同族）
    included_total = math.fsum(
        abs(end_weights.get(security, 0.0)) for security in asset_vols)
    if included_total <= 0.0:
        return _degraded("分散段跳过：参与标的的权重和为零")
    numerator = math.fsum(
        abs(end_weights.get(security, 0.0)) / included_total * vol
        for security, vol in asset_vols.items())
    return {"diversification_ratio": numerator / port_vol}


def _pearson(xs: list[float], ys: list[float]) -> float | None:
    n = len(xs)
    if n < 2:
        return None
    mean_x = math.fsum(xs) / n
    mean_y = math.fsum(ys) / n
    sxx = math.fsum((x - mean_x) ** 2 for x in xs)
    syy = math.fsum((y - mean_y) ** 2 for y in ys)
    if sxx <= 0.0 or syy <= 0.0:
        return None
    sxy = math.fsum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys))
    corr = sxy / math.sqrt(sxx * syy)
    return corr if math.isfinite(corr) else None


def _correlation_section(security_returns: dict, total_obs: int) -> dict:
    if total_obs < _MIN_CORR_OBS:
        return _degraded(f"相关段跳过：{_NOTE_FEW_OBS}（任务口径：至少 2 期）")
    securities = sorted(security_returns)
    if len(securities) < 2:
        return _degraded("相关段跳过：持仓标的不足 2 个")
    matrix: list[list] = []
    pair_values: list[tuple[str, str, float]] = []
    for i, sec_i in enumerate(securities):
        row = []
        for j, sec_j in enumerate(securities):
            if i == j:
                row.append(1.0)
                continue
            shared = sorted(set(security_returns[sec_i])
                            & set(security_returns[sec_j]))
            if len(shared) < _MIN_CORR_OBS:
                row.append(None)
                continue
            corr = _pearson([security_returns[sec_i][d] for d in shared],
                            [security_returns[sec_j][d] for d in shared])
            row.append(corr)
            if corr is not None and j > i:
                pair_values.append((sec_i, sec_j, corr))
        matrix.append(row)
    avg = (math.fsum(abs(c) for _, _, c in pair_values) / len(pair_values)
           if pair_values else None)
    max_pair = None
    if pair_values:
        sec_i, sec_j, corr = max(pair_values, key=lambda p: abs(p[2]))
        max_pair = {"symbols": [sec_i, sec_j], "corr": corr}
    out: dict = {"securities": securities, "matrix": matrix,
                 "avg_pairwise_abs": avg, "max_pair": max_pair}
    if not pair_values:
        out["note"] = ("存在收益观测但无可识别相关对（标的恒价或共同观测日"
                       "不足 2 期，vibe flat-holding 语义）")
    return out


def compute_risk_xray(weights_by_date, mv_by_date=None) -> dict:
    """组合风险透视：weights_by_date={日期: {标的: 权重}}，
    可选 mv_by_date={日期: {标的: 市值}}。

    返回 ``{inputs, concentration, volatility, drawdown{max, episodes},
    tail{cvar_95}, diversification, correlation, notes}``；各段独立降级
    （``{"value": None, "note": …}``），一段缺料不拖其余；出段过
    ``_json_finite``，``json.dumps(allow_nan=False)`` 必过。

    权重快照张力（审查裁决 a）：vibe 的 weights 输入是单快照，run 级由
    调用方喂目标持仓帧窗口均值（``average_invested_weights``:432）；
    本仓库 target_positions 恒空 → 集中度/分散化取**末日实际持仓**
    gross 归一（T6 Brinson 末日语义同族），非全窗平均风险画像。
    """
    weights_by_date = _group_by_date(weights_by_date)
    mv_by_date = _group_by_date(mv_by_date)
    notes: list[str] = []
    dates = sorted(set(weights_by_date) | set(mv_by_date))

    end_date, end_weights = _end_weights(weights_by_date, mv_by_date, notes)
    if not end_weights or not any(w != 0.0 for w in end_weights.values()):
        concentration = _degraded(
            _NOTE_NO_POSITIONS if not dates else "末日持仓权重全为零且无可回退行")
    else:
        concentration = _concentration(end_weights)

    has_mv = any((_finite_float(v) or 0.0) > 0.0
                 for day in mv_by_date.values() for v in day.values())
    if not has_mv:
        note = _NOTE_NO_MV
        return _json_finite({
            "inputs": {"weights_date": end_date,
                       "symbols": sorted(end_weights) if end_weights else [],
                       "return_observations": 0,
                       "first_date": dates[0] if dates else None,
                       "last_date": dates[-1] if dates else None},
            "concentration": concentration,
            "volatility": _degraded(note),
            "drawdown": _degraded(note),
            "tail": _degraded(note),
            "diversification": _degraded(note),
            "correlation": _degraded(note),
            "notes": notes or [_NOTE_NO_MV],
        })

    port_returns, obs_dates, security_returns, _, _ = _return_series(
        weights_by_date, mv_by_date, notes)
    volatility = _volatility_section(port_returns)
    drawdown = _drawdown_section(port_returns, obs_dates,
                                 dates[0] if dates else None)
    tail = _tail_section(port_returns)
    diversification = _diversification_section(security_returns, end_weights,
                                               port_returns)
    correlation = _correlation_section(security_returns, len(port_returns))
    if 2 <= len(port_returns) < 20:
        notes.append(f"样本仅 {len(port_returns)} 期，CVaR95 按最差 1 期均值实现"
                     "（高于名义 5% 占比）")
    return _json_finite({
        "inputs": {"weights_date": end_date,
                   "symbols": sorted(end_weights) if end_weights else [],
                   "return_observations": len(port_returns),
                   "first_date": dates[0] if dates else None,
                   "last_date": dates[-1] if dates else None},
        "concentration": concentration,
        "volatility": volatility,
        "drawdown": drawdown,
        "tail": tail,
        "diversification": diversification,
        "correlation": correlation,
        "notes": notes,
    })
