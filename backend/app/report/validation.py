# -*- coding: utf-8 -*-
"""计划 C T8：验证统计（MC / bootstrap / walk-forward，固定种子可复现），纯函数。

移植源 vibe-trading agent/backtest/validation.py（``monte_carlo_test``:34、
``bootstrap_sharpe_ci``:152、``walk_forward_analysis``:248）。关键取数差异：
vibe 吃 TradeRecord 逐笔 PnL + pandas equity 面板，本仓库统一 payload 只有
``equity.nav``（已归一净值）、无成交级 PnL → 三件套统一改由 **nav 环比日
收益** 驱动（r_t = nav_t/nav_{t−1}−1，``attribution.returns_from_nav`` 同
式）；RNG 一律 ``np.random.default_rng(seed)`` **局部实例**（vibe :72/:212
同式；绝不触碰 ``np.random.seed``/``random.seed`` 全局态——全局污染是经典
bug，测试钉「两次同参逐值相等、异 seed 不等、全局 MT19937 状态不动」），
默认 seed=20261215（计划钉定）。

口径钉定（vibe 无对应处或本实现偏离 vibe 的点，全部有测试钉死）：

- 年化因子 252（``attribution.DEFAULT_BARS_PER_YEAR`` /
  ``risk_xray.PERIODS_PER_YEAR`` 同值）；夏普 = mean/std×√252。
- 夏普标准差用样本标准差 ddof=1（``risk_xray._std`` 同口径；**偏离 vibe
  ``_sharpe``:238 的 np.std ddof=0**——本库内一致性优先）。std 退化（≤
  ``_DEGENERATE_DISPERSION_ATOL``=1e-12，vibe metrics.py:21 同值——恒收益
  路径浮点 std ~1e-16 而非精确 0，无哨兵会产出 ~1e14 假夏普，实测
  1.2e14）→ 夏普
  None（**偏离 vibe 的 0.0 哨兵返回值**：退化夏普不用 0 冒充，段内
  null+note）。
- 分位数：numpy ``np.percentile`` 默认线性插值（type 7）；MC 取
  p5/p50/p95，bootstrap 取 2.5/97.5（95% CI）。
- 回撤：「净值/历史峰值−1」的最小值（``risk_xray._drawdown_section`` 同口
  径，峰值含路径起点）；模拟/重采样路径以 1.0 起步，实际值直接跑在 nav
  水平上（该口径对缩放不变，两侧可比）。
- monte_carlo（默认 1000 次）：日收益**随机重排**（rng.permutation）构路
  径 → 总收益与最大回撤分布。**总收益退化是重排 MC 的数学性质**：
  Π(1+r) 与顺序无关 → 实际与模拟总收益一律按
  ``expm1(math.fsum(log1p(r_i)))`` 计算（fsum 精确求和后单次舍入，重排
  前后逐位相等）→ 总收益 p5=p50=p95=实际、实际值分位精确 =1.0，波动只
  体现在路径依赖的最大回撤分布上（「其实没重排」变异由回撤带非退化钉住）。
  实际值分位 = 模拟值 ≤ 实际值的比例。
- bootstrap（默认 2000 次）：日收益**有放回重采样**（rng.choice
  replace=True，与样本等长）构路径 → 夏普与最大回撤 95% CI + 观测值。
  计划原文「年化回撤」本口径定为**全观测期最大回撤**（重采样路径与观测
  等长，不做年化缩放；年化系数只作用于夏普）——偏离申报进 T8 汇报。
- walk_forward（默认 5 段，vibe ``n_windows`` 默认同值）：nav 索引等分，
  base=len//segments、余量并入末段 → 段界连续、不重叠、并集覆盖全部 nav
  点；第 2 段起以**前一日 nav 为锚**计入边界收益（vibe
  ``walk_forward_analysis``:302-308「边界收益归后段」同语义）→ 各段收益
  观测数合计恰为 len(nav)−1。段字段 ``{segment, start_date, end_date,
  return, sharpe, max_drawdown, return_observations[, note]}``。
- 降级：nav 有效点 <30、含非有限/非正值、或任一日收益经浮点舍入恰为
  −1.0（相邻比值 <~1e-16，如 1.0→1e-300：正有限 nav 也能踩中，
  ``log1p(-1)`` 域外）→ 三段一律 ``{"value": None, "note": …}``
  （``risk_xray._degraded`` 同形；walk_forward 成功形态是 list、降级形态
  同为 null+note dict）。r=−1 校验放在 returns 构造处（``_total_return``
  绝不抛——模块承诺「数据问题不抛」，审查 T8 修批）。单段数学退化（恒
  收益 std=0 / 比值溢出致 std 非有限）→ 仅 bootstrap 段 null+note、
  walk_forward 段内 sharpe None+note，MC 段不依赖方差照算。
- 全有限收口：出段过 ``attribution._json_finite``（vibe ``_json_safe``:530
  同族），``json.dumps(..., allow_nan=False)`` 必过——极端量级路径（如
  0.5→1e308 使比值上溢 inf → MC 分位带出 inf/NaN）由该收口钉 None，
  字节级有限有专测（删守卫变异必红，审查 T8 牙齿缺口）。

依赖 stdlib + numpy（default_rng/permutation/percentile，计划钉定
``np.random.default_rng``）；输入为普通 list，元素逐个 float() 解析。
"""
from __future__ import annotations

import math

import numpy as np

from app.report.attribution import _finite_float, _json_finite

#: 默认随机种子（计划钉定）
DEFAULT_SEED = 20261215
#: walk_forward 默认段数（vibe n_windows 默认同值）
DEFAULT_SEGMENTS = 5
#: MC 默认模拟次数（计划钉定）
DEFAULT_MC_SIMULATIONS = 1000
#: bootstrap 默认重采样次数（计划钉定）
DEFAULT_BOOTSTRAP_SAMPLES = 2000
#: 年化折算因子（attribution/risk_xray 同值）
PERIODS_PER_YEAR = 252
#: 三件套最少净值点数（计划钉定 <30 → 各段 null+note）
_MIN_NAV_POINTS = 30
#: bootstrap 置信水平
_CONFIDENCE = 0.95
#: 退化离散度绝对容差（vibe metrics.py:21 同值）：std ≤ 此值视作「夏普
#: 分母为零」——浮点上恒收益路径的 std ~1e-16 而非精确 0（1.001**i
#: fixture），无此哨兵会产出 ~1e14 的假夏普（该 fixture 实测 1.2e14；
#: vibe :735-738 注释同义）
_DEGENERATE_DISPERSION_ATOL = 1e-12


def _degraded(note: str) -> dict:
    """降级段（risk_xray._degraded 同形：value=None+单数 note）。"""
    return {"value": None, "note": note}


def _sharpe(returns: list[float]) -> float | None:
    """年化夏普：mean/std(ddof=1)×√252（口径见模块 docstring）。

    观测 <2 期、std 退化（≤ ``_DEGENERATE_DISPERSION_ATOL``，vibe 哨兵
    同式——恒收益路径浮点 std ~1e-16 而非精确 0）、std 非有限 → None
    （退化不用 0 冒充）。
    """
    n = len(returns)
    if n < 2:
        return None
    mean = math.fsum(returns) / n
    std = math.sqrt(math.fsum((r - mean) ** 2 for r in returns) / (n - 1))
    if std <= _DEGENERATE_DISPERSION_ATOL or not math.isfinite(std):
        return None
    return mean / std * math.sqrt(float(PERIODS_PER_YEAR))


def _max_drawdown(levels: list[float]) -> float:
    """「净值/历史峰值−1」最小值（risk_xray._drawdown_section 同口径，
    峰值含起点 → 结果 ∈ [−1, 0]）。"""
    peak = float("-inf")
    worst = 0.0
    for value in levels:
        if value > peak:
            peak = value
        dd = value / peak - 1.0
        if dd < worst:
            worst = dd
    return worst


def _path_from_returns(arr: np.ndarray) -> np.ndarray:
    """日收益 → 以 1.0 起步的净值路径（含起点）。"""
    path = np.empty(len(arr) + 1)
    path[0] = 1.0
    np.cumprod(1.0 + arr, out=path[1:])
    return path


def _total_return(returns) -> float:
    """Π(1+r)−1 经 ``expm1(fsum(log1p))`` 计算：fsum 精确求和后单次舍入
    → 与元素顺序无关（逐位相等），这是重排 MC 总收益退化精确成立的关键
    （朴素累乘的浮点舍入依赖顺序，退化会在 ulp 位破洞）。"""
    return math.expm1(math.fsum(math.log1p(r) for r in returns))


def _percentile_band(values: np.ndarray, qs: list[float],
                     keys: list[str]) -> dict:
    pctl = np.percentile(values, qs)
    return {k: float(p) for k, p in zip(keys, pctl)}


def _monte_carlo_section(nav: list[float], returns: list[float], rng,
                         n_simulations: int) -> dict:
    """日收益随机重排 n 次 → 总收益/最大回撤 p5/p50/p95 带 + 实际值分位。"""
    arr = np.asarray(returns, dtype=float)
    total_actual = _total_return(returns)
    actual_dd = _max_drawdown(nav)
    tr_sims = np.empty(n_simulations)
    dd_sims = np.empty(n_simulations)
    for i in range(n_simulations):
        shuffled = rng.permutation(arr)
        tr_sims[i] = _total_return(shuffled)
        path = _path_from_returns(shuffled)
        peak = np.maximum.accumulate(path)
        with np.errstate(divide="ignore", invalid="ignore"):
            # 极端量级（比值 inf）→ inf/inf 出 NaN 属预期，出段 _json_finite
            # 收口（审查 T8 极端量级专测）；此处只压 numpy 告警噪声
            dd_sims[i] = float(np.min(path / peak - 1.0))
    return {
        "n_simulations": n_simulations,
        "percentiles": {
            "total_return": _percentile_band(
                tr_sims, [5, 50, 95], ["p5", "p50", "p95"]),
            "max_drawdown": _percentile_band(
                dd_sims, [5, 50, 95], ["p5", "p50", "p95"]),
        },
        "actual": {"total_return": total_actual,
                   "max_drawdown": actual_dd},
        "actual_percentile": {
            "total_return": float(np.mean(tr_sims <= total_actual)),
            "max_drawdown": float(np.mean(dd_sims <= actual_dd)),
        },
    }


def _bootstrap_section(returns: list[float], nav: list[float], rng,
                       n_bootstrap: int) -> dict:
    """有放回重采样 n 次（与样本等长）→ 夏普/最大回撤 95% CI + 观测值。"""
    observed_sharpe = _sharpe(returns)
    if observed_sharpe is None:
        return _degraded("日收益离散度退化（零方差）或溢出后不可计算"
                         "（std≤0/非有限），夏普无定义，bootstrap 跳过")
    arr = np.asarray(returns, dtype=float)
    sharpes: list[float] = []
    dds = np.empty(n_bootstrap)
    skipped = 0
    for i in range(n_bootstrap):
        sample = rng.choice(arr, size=len(arr), replace=True)
        sharpe = _sharpe(sample.tolist())
        if sharpe is None:      # 极端：全样本抽中同一元素（恒收益样本）
            skipped += 1
        else:
            sharpes.append(sharpe)
        path = _path_from_returns(sample)
        peak = np.maximum.accumulate(path)
        with np.errstate(divide="ignore", invalid="ignore"):
            dds[i] = float(np.min(path / peak - 1.0))
    if not sharpes:
        return _degraded("bootstrap 跳过：全部重采样样本方差为零")
    qs = [(1 - _CONFIDENCE) / 2 * 100, (1 + _CONFIDENCE) / 2 * 100]
    out = {
        "observed_sharpe": observed_sharpe,
        "observed_max_drawdown": _max_drawdown(nav),
        "sharpe_ci": _percentile_band(np.asarray(sharpes), qs,
                                      ["lower", "upper"]),
        "max_drawdown_ci": _percentile_band(dds, qs, ["lower", "upper"]),
        "confidence": _CONFIDENCE,
        "n_bootstrap": n_bootstrap,
    }
    if skipped:
        out["note"] = f"{skipped} 次重采样样本恒定（std=0），未入夏普分位统计"
    return out


def _walk_forward_section(nav: list[float], segments: int, dates,
                          notes: list) -> list[dict]:
    """净值等分 N 段各算收益/夏普/回撤（口径见模块 docstring）。"""
    n = len(nav)
    if segments > n - 1:
        segments = max(n - 1, 1)
        notes.append(f"walk_forward 段数收敛为 {segments}（净值点不足）")
    base = n // segments
    out: list[dict] = []
    for i in range(segments):
        start = i * base
        end = n if i == segments - 1 else start + base   # 余量并入末段
        # 第 2 段起锚定前一日净值：边界日收益归后段（vibe :302-308 同语义）
        levels = nav[start:end] if i == 0 else nav[start - 1:end]
        seg_returns = [levels[j] / levels[j - 1] - 1.0
                       for j in range(1, len(levels))]
        sharpe = _sharpe(seg_returns)
        seg = {
            "segment": i + 1,
            "start_date": str(dates[start]) if dates is not None else None,
            "end_date": str(dates[end - 1]) if dates is not None else None,
            "return": levels[-1] / levels[0] - 1.0,
            "sharpe": sharpe,
            "max_drawdown": _max_drawdown(levels),
            "return_observations": len(seg_returns),
        }
        if sharpe is None:
            seg["note"] = ("段内日收益离散度退化（零方差）或溢出后不可计算"
                           "（std≤0/非有限），夏普无定义"
                           if len(seg_returns) >= 2
                           else "段内收益观测不足 2 期，夏普无定义")
        out.append(seg)
    return out


def run_validation(nav, seed: int = DEFAULT_SEED,
                   segments: int = DEFAULT_SEGMENTS, dates=None,
                   mc_simulations: int = DEFAULT_MC_SIMULATIONS,
                   bootstrap_samples: int = DEFAULT_BOOTSTRAP_SAMPLES) -> dict:
    """统一报告 nav → 验证三件套（固定种子可复现）。

    参数：``nav`` 净值序列（payload equity.nav，已归一）；``seed`` 非负
    int（非法抛 ValueError——程序错误，不是数据降级）；``segments``
    walk_forward 段数（≥1）；``dates`` 与 nav 等长则回显进段界，否则忽略
    （长度不符入 notes）。``nav`` 点数 <30 或含非有限/非正值 → 三段一律
    null+note（不抛）。输出经 ``_json_finite``，JSON 字节级合法。
    """
    if isinstance(seed, bool) or not isinstance(seed, int) or seed < 0:
        raise ValueError(f"seed 必须是非负整数，得到 {seed!r}")
    if isinstance(segments, bool) or not isinstance(segments, int) \
            or segments < 1:
        raise ValueError(f"segments 必须是 ≥1 的整数，得到 {segments!r}")
    if isinstance(mc_simulations, bool) or not isinstance(mc_simulations, int) \
            or mc_simulations < 1:
        raise ValueError(f"mc_simulations 必须是 ≥1 的整数，得到 {mc_simulations!r}")
    if isinstance(bootstrap_samples, bool) \
            or not isinstance(bootstrap_samples, int) or bootstrap_samples < 1:
        raise ValueError(f"bootstrap_samples 必须是 ≥1 的整数，"
                         f"得到 {bootstrap_samples!r}")

    notes: list[str] = []
    nav_values: list[float] = []
    invalid = 0
    for value in nav or []:
        parsed = _finite_float(value)
        if parsed is None or parsed <= 0.0:
            invalid += 1
        else:
            nav_values.append(parsed)
    if not nav_values or len(nav_values) < _MIN_NAV_POINTS:
        note = (f"净值有效点仅 {len(nav_values)} 个"
                f"（< {_MIN_NAV_POINTS}），验证三件套跳过")
        return _json_finite({
            "seed": seed, "periods_per_year": PERIODS_PER_YEAR,
            "nav_observations": 0,
            "monte_carlo": _degraded(note),
            "bootstrap": _degraded(note),
            "walk_forward": _degraded(note),
            "notes": [note],
        })
    if invalid:
        note = (f"净值含 {invalid} 个非有限或非正值点，无法构成连续路径，"
                "验证三件套跳过")
        return _json_finite({
            "seed": seed, "periods_per_year": PERIODS_PER_YEAR,
            "nav_observations": 0,
            "monte_carlo": _degraded(note),
            "bootstrap": _degraded(note),
            "walk_forward": _degraded(note),
            "notes": [note],
        })

    use_dates = None
    if dates is not None:
        if len(dates) == len(nav_values):
            use_dates = list(dates)
        else:
            notes.append(f"dates 长度 {len(dates)} 与净值点数 "
                         f"{len(nav_values)} 不符，段界日期不回显")
    returns = [nav_values[i] / nav_values[i - 1] - 1.0
               for i in range(1, len(nav_values))]
    if any(r <= -1.0 for r in returns):
        # 正有限 nav 相邻比值 <~1e-16 时 r 舍入恰为 -1.0（审查 T8 实证
        # 1.0→1e-300）：log1p 域外、财富塌缩，MC/总收益不可算 → 整段降级
        # （模块承诺「数据问题不抛」，_total_return 因此永不抛）
        note = ("净值相邻点比值经浮点舍入触达日收益 -100%（r=-1，"
                "log1p 域外且财富已塌缩），验证三件套跳过")
        return _json_finite({
            "seed": seed, "periods_per_year": PERIODS_PER_YEAR,
            "nav_observations": 0,
            "monte_carlo": _degraded(note),
            "bootstrap": _degraded(note),
            "walk_forward": _degraded(note),
            "notes": [note],
        })

    rng = np.random.default_rng(seed)   # 局部实例，绝不触碰全局 np.random
    return _json_finite({
        "seed": seed,
        "periods_per_year": PERIODS_PER_YEAR,
        "nav_observations": len(returns),
        "monte_carlo": _monte_carlo_section(nav_values, returns, rng,
                                            mc_simulations),
        "bootstrap": _bootstrap_section(returns, nav_values, rng,
                                        bootstrap_samples),
        "walk_forward": _walk_forward_section(nav_values, segments,
                                              use_dates, notes),
        "notes": notes,
    })
