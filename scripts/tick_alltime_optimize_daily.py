# -*- coding: utf-8 -*-
"""TICK-ALLTIME 信号优化 · 日线长样本版（1年/243交易日）。

与 tick_alltime_optimize.py 完全相同的参数矩阵和信号逻辑，仅数据源改为
daily_bars（42只×243日），用于摆脱"22日样本过短"的过拟合质疑。

口径差异（如实标注）：
- 撮合价用当日 open（近似盘中买入），卖出用当日 open；分钟时点机制另由
  minute_replay 验证，此处只做"信号参数"的相对优劣对比。
- 数据源 free_quote 腾讯 qfq，口径与官方 bundle 略有差异，仅作相对对比。
- T+1：当日买、次日才可卖。
"""
from __future__ import annotations

import json
import sqlite3
from collections import defaultdict
from datetime import datetime
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent
DB = ROOT / "minute_bars.db"
OUT = ROOT.parent / "reports" / "tick_alltime_optimize_daily.json"
COMMISSION = 0.0003
MIN_COMMISSION = 5.0
STAMP = 0.0005
SLIPPAGE = 5e-4
CAPITAL = 100000.0
LOT = 100
LOOK = 12

BASE = {
    "min_hits": 1, "ma_n": None, "stop_loss": -0.04, "take_profit": 0.08,
    "min_ret": 0.01, "max_ret": 0.185, "max_hold": 5, "topk": 3, "frac": 0.30,
}
SCHEMES = [
    ("A_基线", {}),
    ("B_涨停≥2次", {"min_hits": 2}),
    ("C_站上5日线", {"ma_n": 5}),
    ("D_止损-5%止盈6%", {"stop_loss": -0.05, "take_profit": 0.06}),
    ("E_涨幅≥2%", {"min_ret": 0.02}),
    ("F_质量+趋势", {"min_hits": 2, "ma_n": 5}),
    ("G_质量+趋势+风控", {"min_hits": 2, "ma_n": 5, "stop_loss": -0.05, "take_profit": 0.06}),
    ("H_全收紧", {"min_hits": 2, "ma_n": 5, "stop_loss": -0.05, "take_profit": 0.06,
                  "min_ret": 0.02, "max_hold": 4}),
    ("I_趋势+风控", {"ma_n": 5, "stop_loss": -0.05, "take_profit": 0.06, "max_hold": 4}),
    ("J_宽止损趋势", {"ma_n": 10, "stop_loss": -0.06, "take_profit": 0.06, "min_hits": 2}),
    ("K_低吸0-2%", {"min_ret": 0.0, "max_ret": 0.02}),
    ("L_微涨0-4%", {"min_ret": 0.0, "max_ret": 0.04}),
    ("M_回调买-2到1%", {"min_ret": -0.02, "max_ret": 0.01}),
    ("N_低吸+趋势+风控", {"min_ret": 0.0, "max_ret": 0.03, "ma_n": 5,
                       "stop_loss": -0.05, "take_profit": 0.06}),
    ("O_低吸+止盈放宽", {"min_ret": 0.0, "max_ret": 0.03, "take_profit": 0.10,
                      "max_hold": 8}),
]


def limit_thr(code):
    return 0.195 if (code.startswith("300") or code.startswith("688")) else 0.095


def load_daily(conn):
    by = defaultdict(dict)
    for sym, dt, o, h, l, c, v in conn.execute(
        "SELECT symbol,date,open,high,low,close,volume FROM daily_bars ORDER BY date"):
        by[sym][dt] = {"open": float(o), "high": float(h), "low": float(l),
                       "close": float(c), "volume": float(v)}
    return by


def backtest(by, dates, universe, p):
    cash = CAPITAL
    pos = defaultdict(int)
    cost = {}
    entry = {}
    navs = []
    sells = []
    buy_n = 0
    max_nav = CAPITAL
    max_dd = 0.0

    # 预取每标的的有序日线序列，便于按索引取历史
    seq = {s: sorted(by[s]) for s in universe}

    def prev_closes(s, date, n):
        ds = [d for d in seq[s] if d < date]
        if len(ds) < n:
            return None
        return [by[s][d]["close"] for d in ds[-n:]]

    daily_idx = {d: i for i, d in enumerate(dates)}

    for date in dates:
        # 1) 卖出昨仓（T+1）：用当日 open
        for s in list(pos.keys()):
            if pos[s] <= 0:
                continue
            e = entry.get(s)
            if e is None or e == date or date not in by[s]:
                continue
            bar = by[s][date]
            last = bar["open"]
            c0 = cost.get(s)
            if not last or not c0:
                continue
            pnl = last / c0 - 1.0
            held = (datetime.strptime(date, "%Y-%m-%d") -
                    datetime.strptime(e, "%Y-%m-%d")).days
            if pnl <= p["stop_loss"] or pnl >= p["take_profit"] or held >= p["max_hold"]:
                sh = pos[s]
                raw = last * (1 - SLIPPAGE)
                amt = raw * sh
                fee = max(amt * COMMISSION, MIN_COMMISSION) + amt * STAMP
                cash += amt - fee
                reason = ("stop" if pnl <= p["stop_loss"] else
                          "profit" if pnl >= p["take_profit"] else "hold")
                sells.append((pnl, reason))
                pos[s] = 0
                cost.pop(s, None); entry.pop(s, None)

        # 2) 买入：用当日 open 作撮合价；信号只用 <= 当日 open 可得信息
        slots = p["topk"] - sum(1 for v in pos.values() if v > 0)
        if slots > 0:
            scored = []
            for s in universe:
                if pos.get(s, 0) > 0 or date not in by[s]:
                    continue
                hist = prev_closes(s, date, LOOK)
                if not hist:
                    continue
                arr = np.asarray(hist, dtype=float)
                hits = int((arr[1:] / arr[:-1] - 1 >= limit_thr(s)).sum())
                if hits < p["min_hits"]:
                    continue
                last = by[s][date]["open"]
                prev = arr[-1]
                if not last or not prev:
                    continue
                ret = last / prev - 1.0
                if ret < p["min_ret"] or ret > p["max_ret"]:
                    continue
                if ret >= limit_thr(s) * 0.98:
                    continue
                if p["ma_n"]:
                    ma = prev_closes(s, date, p["ma_n"])
                    if not ma or last < float(np.mean(ma)):
                        continue
                scored.append((ret, s))
            scored.sort(reverse=True)
            for _, s in scored[:slots]:
                raw = by[s][date]["open"] * (1 + SLIPPAGE)
                sh = int((cash * p["frac"]) / raw / LOT) * LOT
                if sh < LOT:
                    continue
                amt = raw * sh
                fee = max(amt * COMMISSION, MIN_COMMISSION)
                if amt + fee > cash:
                    sh -= LOT
                    if sh < LOT:
                        continue
                    amt = raw * sh
                    fee = max(amt * COMMISSION, MIN_COMMISSION)
                cash -= amt + fee
                pos[s] = sh
                cost[s] = raw
                entry[s] = date
                buy_n += 1

        # 3) 收盘估值
        mv = sum(by[s][date]["close"] * sh for s, sh in pos.items() if date in by[s])
        nav = cash + mv
        navs.append(nav)
        max_nav = max(max_nav, nav)
        max_dd = max(max_dd, (max_nav - nav) / max_nav)

    total_ret = navs[-1] / CAPITAL - 1 if navs else 0
    sharpe = 0.0
    if len(navs) > 2:
        rets = np.diff(navs) / navs[:-1]
        sd = float(np.std(rets))
        if sd > 0:
            sharpe = float(np.mean(rets) / sd * np.sqrt(252))
    reasons = defaultdict(int)
    for pnl, r in sells:
        reasons[r] += 1
    return {
        "total_return_pct": round(total_ret * 100, 2),
        "max_drawdown_pct": round(max_dd * 100, 2),
        "sharpe": round(sharpe, 2),
        "buy_count": buy_n,
        "sell_count": len(sells),
        "win_rate_pct": round(sum(1 for pnl, _ in sells if pnl > 0) / len(sells) * 100, 1) if sells else 0,
        "reasons": dict(reasons),
        "final_nav": round(navs[-1], 2) if navs else CAPITAL,
    }


def main():
    conn = sqlite3.connect(DB)
    by = load_daily(conn)
    universe = sorted(by.keys())
    dates = sorted({d for s in universe for d in by[s]})
    print(f"数据: {len(universe)}标的 / {len(dates)}交易日 / {dates[0]}~{dates[-1]}\n")
    results = []
    for name, override in SCHEMES:
        p = dict(BASE); p.update(override)
        r = backtest(by, dates, universe, p)
        r["scheme"] = name; r["params"] = p
        results.append(r)
        print("%-18s 收益%8.2f%% 回撤%6.2f%% 夏普%6.2f 胜率%5.1f%% 买%3d/卖%3d 止损%d/止盈%d/持有%d" % (
            name, r["total_return_pct"], r["max_drawdown_pct"], r["sharpe"],
            r["win_rate_pct"], r["buy_count"], r["sell_count"],
            r["reasons"].get("stop", 0), r["reasons"].get("profit", 0), r["reasons"].get("hold", 0)))
    report = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "data_range": [dates[0], dates[-1]],
        "trading_days": len(dates),
        "universe_size": len(universe),
        "note": "日线长样本(1年)同数据同费用仅切参数；撮合价=当日open；free_quote腾讯qfq仅作相对对比",
        "results": results,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n报告:", OUT)


if __name__ == "__main__":
    main()
