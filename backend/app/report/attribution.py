# -*- coding: utf-8 -*-
"""计划 C T5：归因回归段（factor OLS + cumulative），纯函数。

算法与 section 结构移植 vibe-trading agent/src/api/attribution_core.py，
输入换成本仓库统一报告 payload 的日收益序列（T4 sources.py 契约：
equity 只有 dates/nav/benchmark_nav 三列，无 returns 键）：

- ``_attribution_ols``(:337) → ``_ols``：vibe 实为 math.fsum 闭式解（非
  lstsq），含截距：beta=Sxy/Sxx、alpha=ȳ−βx̄、R²=1−SSR/SST、截距
  t 统计量 = alpha/√(σ²(1/n+x̄²/Sxx))；基准方差下限 1e-16（常数序列
  beta 不可识别 → None）同式移植。
- 滚动窗 60(:30) → ``factor_section.rolling``：逐窗 OLS。与 vibe 两处
  契约差异（计划钉定）：rolling 输出全长列表（= 对齐天数），前
  window-1 位为 None（vibe 只从第 window 个点起、失败窗直接丢点）；
  rolling 点不内嵌 date（日期对齐归调用方/cumulative 段）。
- NaN 处理同式：(策略, 基准) 成对剔除任一侧非有限的日子（vibe
  ``_attribution_factor_section`` 的 aligned 过滤），cumulative 同。
- 全有限性：段出段前非有限 float 一律转 None（JSON 不允许
  NaN/Infinity）。
- 取数差异：vibe 读 run_dir 的 equity.csv，本模块只吃调用方推好的日
  收益；``returns_from_nav`` 提供 payload equity → 日收益的差分截取
  （r_t = v_t/v_{t-1} − 1，首日无前值跳过；benchmark_nav 已由 T4 服务端
  归一到基期 1.0，此处不再归一）。

- T6 Brinson 段：聚合语义与 vibe 同式——**单期**分解（vibe
  ``_attribution_brinson_section`` 只读 positions.csv 末日行权重（末行全零
  即回测结束清盘 → 回退一行，:527）+ 标的**全窗口 buy&hold 累计收益**
  （:622 symbol 模式/:665 asset_class 模式/:751 invested_cash 兜底），一次
  ``brinson_fachler``（quantlib attribution.py:209，权重和一致前置 1e-9）；
  无逐日截面聚合层——quantlib 的 Carino 多期链接（carino_link）未被
  attribution_core 的 payload 使用，不移植。可加性由单期恒等式严格成立。
  取数差异：vibe 读 OHLCV 产物算 buy&hold，本仓库 payload 只有持仓行
  market_value → 标的日收益由 mv 环比推、逐日复利成全窗口累计（持仓
  不变近似）；缺前值日用同行业当日收益代入并计数（任务钉定）。基准
  行业收益无外部源 → 取同标的组合行业收益近似（vibe symbol 模式
  :660 同式，selection/interaction 恒 0；内层支持 bench_returns 传入）。
  invested_cash 兜底不移植（mv 链+替代机制下行业收益恒可解）。

依赖仅 stdlib（math）+ numpy 由调用方输入容忍（list/ndarray 皆可，
元素逐个 float() 解析）；行业映射经 app/report/industry.py 懒加载。
"""
from __future__ import annotations

import logging
import math

logger = logging.getLogger(__name__)

#: 全样本因子回归最少有效观测（vibe _ATTRIBUTION_MIN_FACTOR_OBS 同值）。
_ATTRIBUTION_MIN_FACTOR_OBS = 10
#: 基准日收益方差低于此值视为常数序列（vibe
#: _ATTRIBUTION_BENCHMARK_VARIANCE_FLOOR 同值）。
_ATTRIBUTION_BENCHMARK_VARIANCE_FLOOR = 1e-16
#: 滚动 beta/alpha 默认窗长（vibe _ATTRIBUTION_ROLLING_WINDOW 同值）。
DEFAULT_ROLLING_WINDOW = 60
#: 未知频率时的年化折算因子（vibe 默认 252）。
DEFAULT_BARS_PER_YEAR = 252


# ---------------------------------------------------------------------------
# 小件
# ---------------------------------------------------------------------------

def _finite_float(value) -> float | None:
    """解析为有限 float；None/非数值/NaN/Inf → None（vibe 同式）。"""
    try:
        parsed = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return parsed if math.isfinite(parsed) else None


def _json_finite(value):
    """递归把非有限 float 转 None（出段前的 JSON 合法性收口）。"""
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, dict):
        return {k: _json_finite(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_finite(v) for v in value]
    return value


def _align_pairs(strat_returns, bench_returns) -> list[tuple[float, float]]:
    """成对剔除非有限日（vibe aligned 过滤同式），保持时序。"""
    aligned = []
    for s, b in zip(strat_returns, bench_returns):
        sf, bf = _finite_float(s), _finite_float(b)
        if sf is not None and bf is not None:
            aligned.append((sf, bf))
    return aligned


def _ols(x_values: list[float], y_values: list[float]) -> dict | None:
    """带截距 OLS（vibe ``_attribution_ols`` 同式闭式解）。

    返回 ``{"alpha", "beta", "r_squared", "alpha_t_stat"}``；回归元方差
    低于下限（常数基准）→ None。
    """
    n = len(x_values)
    if n < 2 or n != len(y_values):
        return None
    mean_x = math.fsum(x_values) / n
    mean_y = math.fsum(y_values) / n
    sxx = math.fsum((x - mean_x) ** 2 for x in x_values)
    if sxx / n < _ATTRIBUTION_BENCHMARK_VARIANCE_FLOOR:
        return None
    sxy = math.fsum((x - mean_x) * (y - mean_y)
                    for x, y in zip(x_values, y_values))
    beta = sxy / sxx
    alpha = mean_y - beta * mean_x
    ssr = math.fsum((y - alpha - beta * x) ** 2
                    for x, y in zip(x_values, y_values))
    sst = math.fsum((y - mean_y) ** 2 for y in y_values)
    if sst <= 0.0:
        r_squared = 1.0 if ssr <= 0.0 else 0.0
    else:
        r_squared = max(0.0, min(1.0, 1.0 - ssr / sst))
    alpha_t_stat = 0.0
    if n > 2:
        sigma_squared = ssr / (n - 2)
        variance_alpha = sigma_squared * (1.0 / n + mean_x * mean_x / sxx)
        if variance_alpha > 0.0:
            alpha_t_stat = alpha / math.sqrt(variance_alpha)
    return {"alpha": alpha, "beta": beta, "r_squared": r_squared,
            "alpha_t_stat": alpha_t_stat}


# ---------------------------------------------------------------------------
# factor 段
# ---------------------------------------------------------------------------

def _degraded_factor(note: str, n_obs: int = 0,
                     window: int = DEFAULT_ROLLING_WINDOW) -> dict:
    return {"beta": None, "alpha": None, "alpha_annualized": None,
            "alpha_t_stat": None, "r_squared": None, "n_obs": n_obs,
            "rolling_window": window, "rolling": None, "note": note}


def factor_section(strat_returns, bench_returns,
                   window: int = DEFAULT_ROLLING_WINDOW,
                   bars_per_year: float = DEFAULT_BARS_PER_YEAR) -> dict:
    """因子段：全样本 OLS（beta/alpha/R²/截距 t）+ 全长滚动回归序列。

    输入日收益（list/ndarray 皆可）；成对剔除非有限日后：无对齐点、
    观测不足 ``_ATTRIBUTION_MIN_FACTOR_OBS``、基准近常数（方差下限）
    三类场景 → 各值 null + ``note``（不抛，vibe 独立降级语义）。

    ``rolling`` 与对齐序列等长：前 window-1 位为 None，其余为逐窗回归
    （退化窗为 None）。点值 {beta, alpha, alpha_annualized,
    alpha_t_stat, r_squared}。
    """
    window = max(int(window or 0), 1)
    aligned = _align_pairs(strat_returns, bench_returns)
    n = len(aligned)
    if not aligned:
        return _degraded_factor("因子归因跳过：收益序列为空或无非有限对齐点",
                                window=window)
    if n < _ATTRIBUTION_MIN_FACTOR_OBS:
        return _degraded_factor(
            f"因子归因跳过：有效观测仅 {n} 天"
            f"（至少 {_ATTRIBUTION_MIN_FACTOR_OBS} 天）",
            n_obs=n, window=window)

    x_values = [b for _, b in aligned]
    y_values = [s for s, _ in aligned]
    fit = _ols(x_values, y_values)
    if fit is None:
        return _degraded_factor(
            "因子归因跳过：基准收益序列近似常数（方差低于下限），"
            "beta 不可识别",
            n_obs=n, window=window)

    rolling: list = []
    for i in range(n):
        if i + 1 < window:
            rolling.append(None)
            continue
        window_slice = aligned[i + 1 - window:i + 1]
        window_fit = _ols([b for _, b in window_slice],
                          [s for s, _ in window_slice])
        if window_fit is None:
            rolling.append(None)
            continue
        rolling.append({
            "beta": window_fit["beta"],
            "alpha": window_fit["alpha"],
            "alpha_annualized": window_fit["alpha"] * bars_per_year,
            "alpha_t_stat": window_fit["alpha_t_stat"],
            "r_squared": window_fit["r_squared"],
        })

    return _json_finite({
        "beta": fit["beta"],
        "alpha": fit["alpha"],
        "alpha_annualized": fit["alpha"] * bars_per_year,
        "alpha_t_stat": fit["alpha_t_stat"],
        "r_squared": fit["r_squared"],
        "n_obs": n,
        "rolling_window": window,
        "rolling": rolling,
    })


# ---------------------------------------------------------------------------
# cumulative 段
# ---------------------------------------------------------------------------

def cumulative_section(strat_returns, bench_returns, dates=None) -> dict:
    """累计财富曲线：(1+r).cumprod；active = strat_wealth − bench_wealth。

    成对剔除非有限日（与 factor 段同口径）；``dates`` 缺省时以原始索引
    字符串占位。无可用点 → 空数组 + ``note``。
    ``strat``/``bench`` 为财富比值（起点 1.0，非「累计收益 −1」口径，
    与计划 active=strat_cum−bench_cum 公式一致）。
    """
    pairs = []
    for idx, (s, b) in enumerate(zip(strat_returns, bench_returns)):
        sf, bf = _finite_float(s), _finite_float(b)
        if sf is None or bf is None:
            continue
        d = (str(dates[idx]) if dates is not None and idx < len(dates)
             else str(idx))
        pairs.append((d, sf, bf))

    out: dict = {"dates": [], "strat": [], "bench": [], "active": []}
    if not pairs:
        out["note"] = "累计曲线跳过：无可用收益对齐点"
        return out
    strat_wealth = 1.0
    bench_wealth = 1.0
    for d, s, b in pairs:
        strat_wealth *= 1.0 + s
        bench_wealth *= 1.0 + b
        out["dates"].append(d)
        out["strat"].append(strat_wealth)
        out["bench"].append(bench_wealth)
        out["active"].append(strat_wealth - bench_wealth)
    return _json_finite(out)


# ---------------------------------------------------------------------------
# payload equity → 日收益
# ---------------------------------------------------------------------------

def returns_from_nav(nav, benchmark_nav,
                     dates=None) -> tuple[list[float], list[float], list[str]]:
    """T4 payload equity 三列 → 对齐日收益（无 returns 键，差分推）。

    r_t = v_t / v_{t-1} − 1，t 从 1 起（首日无前值跳过）；一日保留需
    nav 与 benchmark_nav 双双「前值有限>0、现值有限」，strat/bench 成
    对齐截取。benchmark_nav 已服务端归一（T4），不再处理。返回
    ``(strat_returns, bench_returns, aligned_dates)``；dates 缺失/不足
    时 aligned_dates 以索引字符串占位。
    """
    has_dates = dates is not None and len(dates) > 0
    n = min(len(nav), len(benchmark_nav))
    if has_dates:
        n = min(n, len(dates))
    strat_returns: list[float] = []
    bench_returns: list[float] = []
    out_dates: list[str] = []
    for t in range(1, n):
        prev_nav, cur_nav = _finite_float(nav[t - 1]), _finite_float(nav[t])
        prev_bench = _finite_float(benchmark_nav[t - 1])
        cur_bench = _finite_float(benchmark_nav[t])
        if prev_nav is None or cur_nav is None:
            continue
        if prev_bench is None or cur_bench is None:
            continue
        if prev_nav <= 0.0 or prev_bench <= 0.0:
            continue
        strat_returns.append(cur_nav / prev_nav - 1.0)
        bench_returns.append(cur_bench / prev_bench - 1.0)
        out_dates.append(str(dates[t]) if has_dates else str(t))
    return strat_returns, bench_returns, out_dates


# ---------------------------------------------------------------------------
# Brinson 行业归因（T6）
# ---------------------------------------------------------------------------

#: Brinson 两侧权重和一致容差（vibe quantlib DEFAULT_WEIGHT_SUM_TOLERANCE
#: 同值；超出即三因子恒等式不成立 → 段降级为 null+note）。
_BRINSON_WEIGHT_SUM_TOLERANCE = 1e-9
#: 残余现金入 Cash 行业的阈值（vibe _ATTRIBUTION_CASH_WEIGHT_TOLERANCE
#: 同值：权重和 < 1−tol 补 Cash 行业、收益 0）。
_ATTRIBUTION_CASH_WEIGHT_TOLERANCE = 1e-6
#: 现金行业名（vibe 同值）。
CASH_SECTOR = "Cash"
#: 推不出收益时的降级文案（计划钉定，端点契约同源）。
_BRINSON_NOTE_INSUFFICIENT = "持仓权重不足以推收益"


def _brinson_degraded(note: str) -> dict:
    """降级段（与端点占位段同形：value=None + 单数 note）。"""
    return {"value": None, "note": note}


def _brinson_fachler(portfolio_weights: dict, benchmark_weights: dict,
                     portfolio_returns: dict, benchmark_returns: dict) -> dict:
    """单期 Brinson-Fachler（vibe quantlib ``brinson_fachler``:209 同式移植）。

    ``alloc=Σ(w_i−w_bi)(r_bi−r_b)``、``sel=Σ w_bi(r_i−r_bi)``、
    ``inter=Σ(w_i−w_bi)(r_i−r_bi)``，``r_b=Σw_bi·r_bi``（math.fsum 求和，
    可加性由恒等式严格成立）。前置校验同 vibe，违规抛 ValueError：
    无行业、权重/收益非有限、两侧权重和之差超 1e-9、非零权重侧缺该侧
    收益；某侧权重为 0 的行业收益用另一侧代入（未持有行业的超额全部
    计入 allocation，vibe 语义）。返回合计 + 分行业明细（含每行业
    total）。
    """
    ordered = list(portfolio_weights)
    ordered.extend(s for s in benchmark_weights if s not in portfolio_weights)
    if not ordered:
        raise ValueError("Brinson 归因至少需要一个行业")
    for side, weights_map in (("持仓", portfolio_weights),
                              ("基准", benchmark_weights)):
        for sector, weight in weights_map.items():
            if not math.isfinite(weight):
                raise ValueError(f"行业 {sector!r} 的{side}权重非有限：{weight!r}")
    total_p = math.fsum(portfolio_weights.values())
    total_b = math.fsum(benchmark_weights.values())
    if abs(total_p - total_b) > _BRINSON_WEIGHT_SUM_TOLERANCE:
        raise ValueError(
            "Brinson 三因子恒等式要求持仓与基准权重和一致，"
            f"实得 {total_p!r} 与 {total_b!r}"
            f"（差 {total_p - total_b!r} 超 "
            f"{_BRINSON_WEIGHT_SUM_TOLERANCE!r}）")
    resolved = []
    for sector in ordered:
        w_p = float(portfolio_weights.get(sector, 0.0))
        w_b = float(benchmark_weights.get(sector, 0.0))
        r_p = portfolio_returns.get(sector)
        r_b = benchmark_returns.get(sector)
        if r_p is None:
            if w_p != 0.0:
                raise ValueError(
                    f"行业 {sector!r} 持仓权重 {w_p!r} 但缺持仓收益")
            if r_b is None:
                raise ValueError(f"行业 {sector!r} 持仓与基准收益均缺失")
            r_p = r_b
        if r_b is None:
            if w_b != 0.0:
                raise ValueError(
                    f"行业 {sector!r} 基准权重 {w_b!r} 但缺基准收益")
            r_b = r_p
        for side, value in (("持仓", r_p), ("基准", r_b)):
            if not math.isfinite(value):
                raise ValueError(
                    f"行业 {sector!r} 的{side}收益非有限：{value!r}")
        resolved.append((sector, w_p, w_b, float(r_p), float(r_b)))
    rp = math.fsum(w * r for _, w, _, r, _ in resolved)
    rb = math.fsum(w * r for _, _, w, _, r in resolved)
    sectors = []
    for sector, w_p, w_b, r_p, r_b in resolved:
        active_weight = w_p - w_b
        allocation = active_weight * (r_b - rb)
        selection = w_b * (r_p - r_b)
        interaction = active_weight * (r_p - r_b)
        sectors.append({
            "sector": sector,
            "portfolio_weight": w_p,
            "benchmark_weight": w_b,
            "portfolio_return": r_p,
            "benchmark_return": r_b,
            "allocation": allocation,
            "selection": selection,
            "interaction": interaction,
            "total": allocation + selection + interaction,
        })
    return {
        "portfolio_return": rp,
        "benchmark_return": rb,
        "active_return": rp - rb,
        "allocation": math.fsum(s["allocation"] for s in sectors),
        "selection": math.fsum(s["selection"] for s in sectors),
        "interaction": math.fsum(s["interaction"] for s in sectors),
        "sectors": sectors,
    }


def brinson_from_rows(rows, bench_weights=None, bench_returns=None,
                      mode="asset_class") -> dict:
    """Brinson 内层纯函数：行须为「已映射、已推收益」的
    ``{industry, weight, return}``（外层 ``brinson_section`` 负责凑齐）。

    行业聚合（vibe asset_class :665 同式）：``w_i=Σw``、
    ``r_i=Σw·r/Σw``；基准行业收益缺省取同标的组合行业收益（vibe
    symbol 模式 :649-661 同式：两侧共用同一收益 → selection/interaction
    恒 0，超额全部计入 allocation；显式传 ``bench_returns`` 则真实分解）。
    基准权重：``bench_weights`` 缺省 → 组合行业等权
    （``benchmark_mode="auto_equal_weight"``，vibe 同式）。现金处理同
    vibe（:651）：持仓权重和 < 1−1e-6 补 Cash 行业收益 0；**对 vibe 的
    偏离**——传入的基准权重和不足 1 时同样补 Cash（vibe 基准侧恒构造
    为和 1），保证两侧权重和一致、可加性成立。任一侧权重和 > 1+1e-6
    （做空/杠杆）→ 恒等式不成立 → 降级。基准独有、无任何收益数据的
    行业按收益 0 代入并注记。

    成功 → 段 dict（含 ``mode``/``benchmark_mode``/``sectors``/``notes``，
    已过 ``_json_finite``）；失败 → ``{"value": None, "note": …}``。
    """
    notes: list[str] = []
    weights: dict[str, float] = {}
    weighted_returns: dict[str, float] = {}
    skipped_no_return = 0
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        industry_name = str(row.get("industry") or "").strip()
        weight = _finite_float(row.get("weight"))
        ret = _finite_float(row.get("return"))
        if not industry_name or weight is None:
            continue
        if ret is None:
            skipped_no_return += 1
            continue
        weights[industry_name] = weights.get(industry_name, 0.0) + weight
        weighted_returns[industry_name] = (
            weighted_returns.get(industry_name, 0.0) + weight * ret)
    if skipped_no_return:
        notes.append(f"{skipped_no_return} 行缺有效收益，未入 Brinson 聚合")
    if not weights:
        return _brinson_degraded(
            "Brinson 归因跳过：无可用持仓行（行业/权重/收益缺失）")
    if not any(w != 0.0 for w in weights.values()):
        return _brinson_degraded("Brinson 归因跳过：持仓权重全部为零")
    portfolio_returns = {i: weighted_returns[i] / w
                         for i, w in weights.items() if w != 0.0}

    if bench_weights is None:
        benchmark_weights_map = {s: 1.0 / len(weights) for s in weights}
        benchmark_mode = "auto_equal_weight"
    else:
        benchmark_weights_map = {}
        for key, value in bench_weights.items():
            parsed = _finite_float(value)
            industry_name = str(key).strip()
            if parsed is None or not industry_name or parsed == 0.0:
                continue
            benchmark_weights_map[industry_name] = (
                benchmark_weights_map.get(industry_name, 0.0) + parsed)
        benchmark_mode = "explicit"

    if bench_returns is None:
        benchmark_returns_map = dict(portfolio_returns)
        notes.append("基准行业收益取同标的组合行业收益近似（无外部基准行业"
                     "收益源），selection/interaction 恒为 0")
    else:
        benchmark_returns_map = {}
        for key, value in bench_returns.items():
            parsed = _finite_float(value)
            industry_name = str(key).strip()
            if parsed is None or not industry_name:
                continue
            benchmark_returns_map[industry_name] = parsed
    for sector in benchmark_weights_map:
        if (sector not in benchmark_returns_map
                and sector not in portfolio_returns):
            benchmark_returns_map[sector] = 0.0
            notes.append(f"基准行业 {sector} 无成分收益数据，收益按 0 代入")

    total_p = math.fsum(weights.values())
    total_b = math.fsum(benchmark_weights_map.values())
    if (total_p > 1.0 + _ATTRIBUTION_CASH_WEIGHT_TOLERANCE
            or total_b > 1.0 + _ATTRIBUTION_CASH_WEIGHT_TOLERANCE):
        return _brinson_degraded(
            f"Brinson 归因跳过：持仓/基准权重和 {total_p:.6f}/{total_b:.6f} "
            "超过 1（存在做空/杠杆），三因子恒等式不成立")
    if 1.0 - total_p > _ATTRIBUTION_CASH_WEIGHT_TOLERANCE:
        weights[CASH_SECTOR] = 1.0 - total_p
        portfolio_returns[CASH_SECTOR] = 0.0
        notes.append(f"持仓残余现金权重 {1.0 - total_p:.6f} 计入 Cash 行业"
                     "（收益 0）")
    if 1.0 - total_b > _ATTRIBUTION_CASH_WEIGHT_TOLERANCE:
        benchmark_weights_map[CASH_SECTOR] = 1.0 - total_b
        benchmark_returns_map.setdefault(CASH_SECTOR, 0.0)
        notes.append(f"基准残余权重 {1.0 - total_b:.6f} 计入 Cash 行业（收益 0）")

    try:
        section = _brinson_fachler(weights, benchmark_weights_map,
                                   portfolio_returns, benchmark_returns_map)
    except ValueError as exc:
        return _brinson_degraded(f"Brinson 归因跳过：{exc}")
    section["mode"] = mode
    section["benchmark_mode"] = benchmark_mode
    section["notes"] = notes
    return _json_finite(section)


def _mv_end_weights(work: list, day: str) -> dict:
    """某日持仓权重：weight 字段优先，缺失按 mv/当日 mv 合计回推。"""
    per_sec: dict[str, float] = {}
    for row in work:
        security = str(row.get("security") or "").strip()
        if not security or str(row.get("date")) != day:
            continue
        per_sec[security] = _finite_float(row.get("weight"))
    total_mv = 0.0
    for security in per_sec:
        mv_value = _finite_float(next(
            (r.get("market_value") for r in work
             if str(r.get("security") or "").strip() == security
             and str(r.get("date")) == day), None))
        if mv_value is not None and mv_value > 0.0:
            total_mv += mv_value
    for security, weight in list(per_sec.items()):
        if weight is None:
            mv_value = _finite_float(next(
                (r.get("market_value") for r in work
                 if str(r.get("security") or "").strip() == security
                 and str(r.get("date")) == day), None))
            per_sec[security] = (mv_value / total_mv
                                 if mv_value and total_mv > 0.0 else 0.0)
    return per_sec


def _infer_market_value_returns(work: list):
    """外层推算：mv 环比链 → 全窗口累计收益 + 末日持仓（vibe :527 末日
    语义 + 清盘回退）。

    返回 ``(末日行[{industry, security, weight, return}], 替代计数, notes)``；
    推不出（无正 mv、末日无有效权重）→ None。缺前值日用同行业当日
    已知收益（末日权重加权）代入，同行业无已知收益按 0，计数返回。
    """
    notes: list[str] = []
    dates = sorted({str(r["date"]) for r in work
                    if r.get("date") is not None
                    and (_finite_float(r.get("market_value")) is not None
                         or _finite_float(r.get("weight")) is not None)})
    if len(dates) < 2:
        return None
    mv: dict[str, dict[str, float]] = {}
    sec_industry: dict[str, str] = {}
    for row in work:
        security = str(row.get("security") or "").strip()
        if not security or row.get("date") is None:
            continue
        industry_name = str(row.get("industry") or "").strip()
        if industry_name:
            sec_industry[security] = industry_name
        mv_value = _finite_float(row.get("market_value"))
        if mv_value is not None and mv_value > 0.0:
            mv.setdefault(security, {})[str(row["date"])] = mv_value
    if not mv:
        return None

    end_weights = _mv_end_weights(work, dates[-1])
    if (end_weights and not any(w != 0.0 for w in end_weights.values())
            and len(dates) >= 2):
        # vibe 同式：末行全零（回测结束清盘）→ 回退上一行，只回退一次
        end_weights = _mv_end_weights(work, dates[-2])
        notes.append(f"Brinson 使用回测结束清盘行之前的持仓行（{dates[-2]}）")
    if not end_weights or not any(w != 0.0 for w in end_weights.values()):
        return None

    known: dict[tuple[str, int], float] = {}
    for security, series in mv.items():
        for day, value in series.items():
            i = dates.index(day)
            if i == 0:
                continue
            prev = series.get(dates[i - 1])
            if prev:
                known[(security, i)] = value / prev - 1.0
    substituted = 0
    for i in range(1, len(dates)):
        day = dates[i]
        sector_known: dict[str, list] = {}
        for (security2, i2), ret in known.items():
            if i2 == i:
                sector_known.setdefault(
                    sec_industry.get(security2) or "其他", []).append(
                        (security2, ret))
        for security, series in mv.items():
            if day not in series or (security, i) in known:
                continue
            # 到此处必为缺前值（有 mv_{t-1} 则已入 known）
            peers = sector_known.get(sec_industry.get(security) or "其他", [])
            numerator = math.fsum(end_weights.get(s, 0.0) * r
                                  for s, r in peers if end_weights.get(s))
            denominator = math.fsum(end_weights.get(s, 0.0)
                                    for s, _ in peers if end_weights.get(s))
            known[(security, i)] = (numerator / denominator
                                    if denominator > 0.0 else 0.0)
            substituted += 1

    cumulative: dict[str, float] = {}
    for security, series in mv.items():
        wealth = 1.0
        for i in range(1, len(dates)):
            if dates[i] not in series:
                continue
            ret = known.get((security, i))
            wealth *= 1.0 + (ret if ret is not None else 0.0)
        cumulative[security] = wealth - 1.0
    missing_evidence = [s for s in end_weights if s not in cumulative
                        and end_weights[s] != 0.0]
    if missing_evidence:
        notes.append(f"{len(missing_evidence)} 个末日持仓标的无 market_value "
                     "轨迹，收益按 0 代入")

    synth = []
    for security, weight in end_weights.items():
        if weight == 0.0:
            continue
        synth.append({"date": dates[-1], "security": security,
                      "industry": sec_industry.get(security) or "其他",
                      "weight": weight,
                      "return": cumulative.get(security, 0.0)})
    if substituted:
        notes.append(f"{substituted} 个标的日缺前值 market_value，"
                     "收益以同行业当日收益替代（同行业无已知收益按 0）")
    notes.append("Brinson 使用末日权重 + market_value 环比累计收益"
                 "（持仓不变 buy&hold 近似，vibe 单期语义同式）")
    return synth, substituted, notes


def brinson_section(position_rows, bench_weights=None, mode="asset_class",
                    industry_map=None) -> dict:
    """Brinson 外层：统一 payload positions（``{date, security, weight,
    market_value}``）→ 行业映射 → mv 环比推收益 → 交内层纯函数。

    多日聚合语义与 vibe 一致（见模块 docstring T6 段）：单期分解，行业
    权重取窗口末日持仓行（全零清盘 → 回退一行 + note），标的收益为
    全窗口 mv 环比累计；三因子可加性由单期恒等式严格成立。

    - 行已带有限 ``return`` → 直通内层（不推 mv；行业仍按行内/
      ``industry_map``/映射表补齐）。
    - ``mode="symbol"``（vibe symbol 模式）：每标的自成一行业（行业名即
      标的代码），不触行业映射。
    - 行业缺失且未给 ``industry_map`` → ``app.report.industry.map_industries``
      （进程缓存；其数据源异常内部降级「其他」；import 失败也兜底「其他」）。
      ``industry_map`` 为 {原 security: 行业名}，给了则以其为准（不再映射）。
    - 推不出收益（单日窗口、全序列无正 market_value 等）→
      ``{"value": None, "note": "持仓权重不足以推收益"}``。
    - 成功段附 ``substituted_missing_previous``（缺前值替代计数）+ notes。
    """
    rows = [r for r in (position_rows or []) if isinstance(r, dict)]
    if not rows:
        return _brinson_degraded(_BRINSON_NOTE_INSUFFICIENT)
    work = [dict(r) for r in rows]
    for row in work:
        row["security"] = str(row.get("security") or "").strip()

    has_explicit_returns = all(
        _finite_float(r.get("return")) is not None for r in work)
    if not has_explicit_returns:
        usable_days = {str(r["date"]) for r in work
                       if r.get("date") is not None
                       and (_finite_float(r.get("market_value")) is not None
                            or _finite_float(r.get("weight")) is not None)}
        if len(usable_days) < 2 and not any(
                _finite_float(r.get("return")) is not None for r in work):
            return _brinson_degraded(_BRINSON_NOTE_INSUFFICIENT)

    if mode == "symbol":
        for row in work:
            row["industry"] = row["security"]
    else:
        need = sorted({r["security"] for r in work
                       if r["security"] and not str(r.get("industry") or "").strip()})
        mapping: dict = {}
        if industry_map is not None:
            mapping = {str(k): v for k, v in industry_map.items()}
        elif need:
            try:
                from app.report.industry import map_industries
                mapping = map_industries(need)
            except Exception as exc:  # noqa: BLE001
                logger.warning("行业映射不可用，本段行业按「其他」兜底：%s", exc)
        for row in work:
            if not str(row.get("industry") or "").strip():
                row["industry"] = (
                    str(mapping.get(row["security"]) or "").strip() or "其他")

    extra_notes: list[str] = []
    substituted = 0
    if has_explicit_returns:
        inner_rows = work
    else:
        inferred = _infer_market_value_returns(work)
        if inferred is None:
            return _brinson_degraded(_BRINSON_NOTE_INSUFFICIENT)
        inner_rows, substituted, extra_notes = inferred

    section = brinson_from_rows(inner_rows, bench_weights=bench_weights,
                                mode=mode)
    if "value" in section:          # 降级段直接透传
        return section
    section["substituted_missing_previous"] = substituted
    if extra_notes:
        section["notes"].extend(extra_notes)
    return _json_finite(section)
