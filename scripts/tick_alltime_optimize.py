# -*- coding: utf-8 -*-
"""TICK-ALLTIME 策略信号优化：多方案参数化回放对比。

设计原则（严谨可比）：
- 所有方案共享同一份 minute_bars.db、同一标的池、同一费用/滑点模型；
- 只切换策略参数，收益差异可归因到参数本身；
- 基线方案 = 当前实盘策略参数，作为对照锚点。

可调参数（对应 tick_alltime_strategy.py 的常量）：
- min_hits    近 LOOK 日涨停次数门槛（基线 1）
- ma_n        站上 N 日均线过滤（None=不过滤；5/10）
- stop_loss   止损（基线 -0.04）
- take_profit 止盈（基线 0.08）
- min_ret     当前涨幅下限（基线 0.01）
- max_ret     当前涨幅上限（基线 0.185）
- max_hold    最多持有交易日（基线 5）
- topk        最多同时持仓（基线 3）
- frac        每只目标仓位（基线 0.30）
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
OUT = ROOT.parent / "reports" / "tick_alltime_optimize.json"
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

# 方案矩阵：基线 + 单因子 + 组合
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
    # 方向性验证：追涨 vs 低吸——验证"买入即高位"是否是亏损根因
    ("K_低吸0-2%", {"min_ret": 0.0, "max_ret": 0.02}),
    ("L_微涨0-4%", {"min_ret": 0.0, "max_ret": 0.04}),
    ("M_回调买-2到1%", {"min_ret": -0.02, "max_ret": 0.01}),
    ("N_低吸+趋势+风控", {"min_ret": 0.0, "max_ret": 0.03, "ma_n": 5,
                       "stop_loss": -0.05, "take_profit": 0.06}),
    ("O_低吸+止盈放宽", {"min_ret": 0.0, "max_ret": 0.03, "take_profit": 0.10,
                      "max_hold": 8}),
]

UNIVERSE_6 = [
    "002230", "688256", "300308", "300502", "601138", "688041", "000977", "603019",
    "300418", "601360", "300059", "002475", "688981", "002371", "603501", "603986",
    "300394", "300570", "603083", "002261", "300474", "688111", "002415", "000725",
    "300033", "600030", "601995", "600519", "300760", "002594", "601899", "300750",
    "601012", "002460", "300274", "600893", "002179", "300124", "002747", "000001",
    "601318", "600036",
]


def limit_thr(code6: str) -> float:
    return 0.195 if (code6.startswith("300") or code6.startswith("688")) else 0.095


def load_bars(conn):
    by = defaultdict(lambda: defaultdict(dict))
    for sym, dt, o, h, l, c, v in conn.execute(
        "SELECT symbol,datetime,open,high,low,close,volume FROM minute_bars "
        "WHERE scale=5 ORDER BY datetime"):
        d = datetime.strptime(dt, "%Y-%m-%d %H:%M:%S")
        by[sym][d.strftime("%Y-%m-%d")][d.strftime("%H:%M")] = {
            "open": float(o), "close": float(c)}
    return by


def daily_closes(by):
    out = {}
    for sym, days in by.items():
        out[sym] = sorted((d, bars[max(bars)]["close"]) for d, bars in days.items() if bars)
    return out


def hist_before(daily, sym, date, n):
    seq = [c for d, c in daily.get(sym, []) if d < date]
    return seq[-n:] if len(seq) >= n else None


def hits_limitup(code6, hist):
    h = np.asarray(hist, dtype=float)
    r = h[1:] / h[:-1] - 1.0
    return int((r >= limit_thr(code6)).sum())


def backtest(by, daily, universe, dates, p):
    cash = CAPITAL
    pos = defaultdict(int)
    cost = {}
    entry = {}
    buyday = {}
    navs = []
    trades = []
    max_nav = CAPITAL
    max_dd = 0.0

    for date in dates:
        times = sorted({t for s in universe for t in by[s].get(date, {})})
        for t in times:
            hh, mm = map(int, t.split(":"))
            cur_min = hh * 60 + mm
            if not (9 * 60 + 30 <= cur_min < 14 * 60 + 57):
                continue

            # 卖出：T+1 后止损/止盈/持有天数
            for s in list(pos.keys()):
                if pos[s] <= 0:
                    continue
                e = entry.get(s)
                if e is None or e == date:
                    continue
                last = by[s].get(date, {}).get(t, {}).get("close")
                c0 = cost.get(s)
                if not last or not c0:
                    continue
                pnl = last / c0 - 1.0
                held = (datetime.strptime(date, "%Y-%m-%d") -
                        datetime.strptime(e, "%Y-%m-%d")).days
                if pnl <= p["stop_loss"] or pnl >= p["take_profit"] or held >= p["max_hold"]:
                    shares = pos[s]
                    raw = last * (1 - SLIPPAGE)
                    amt = raw * shares
                    fee = max(amt * COMMISSION, MIN_COMMISSION) + amt * STAMP
                    cash += amt - fee
                    reason = ("stop" if pnl <= p["stop_loss"] else
                              "profit" if pnl >= p["take_profit"] else "hold")
                    trades.append({"date": date, "time": t, "side": "sell", "sym": s,
                                   "pnl": round(pnl * 100, 2), "reason": reason})
                    pos[s] = 0
                    for d in (cost, entry, buyday):
                        d.pop(s, None)

            # 买入
            slots = p["topk"] - sum(1 for v in pos.values() if v > 0)
            if slots <= 0:
                continue
            scored = []
            for s in universe:
                if pos.get(s, 0) > 0 or buyday.get(s) == date:
                    continue
                hist = hist_before(daily, s, date, LOOK)
                if not hist:
                    continue
                if hits_limitup(s, hist) < p["min_hits"]:
                    continue
                last = by[s].get(date, {}).get(t, {}).get("close")
                prev = hist[-1]
                if not last or not prev:
                    continue
                ret = last / prev - 1.0
                if ret < p["min_ret"] or ret > p["max_ret"]:
                    continue
                if ret >= limit_thr(s) * 0.98:  # STRICT 排除封板
                    continue
                if p["ma_n"]:
                    ma = hist_before(daily, s, date, p["ma_n"])
                    if not ma or last < float(np.mean(ma)):  # 未站上均线 → 过滤
                        continue
                scored.append((ret, s))
            scored.sort(reverse=True)
            for _, s in scored[:slots]:
                last = by[s].get(date, {}).get(t, {}).get("close")
                raw = last * (1 + SLIPPAGE)
                shares = int((cash * p["frac"]) / raw / LOT) * LOT
                if shares < LOT:
                    continue
                amt = raw * shares
                fee = max(amt * COMMISSION, MIN_COMMISSION)
                if amt + fee > cash:
                    shares -= LOT
                    if shares < LOT:
                        continue
                    amt = raw * shares
                    fee = max(amt * COMMISSION, MIN_COMMISSION)
                cash -= amt + fee
                pos[s] = shares
                cost[s] = raw
                entry[s] = date
                buyday[s] = date
                trades.append({"date": date, "time": t, "side": "buy", "sym": s})

        mv = 0.0
        for s, sh in pos.items():
            dbars = by[s].get(date, {})
            mv += (dbars[max(dbars)]["close"] if dbars else cost.get(s, 0)) * sh
        nav = cash + mv
        navs.append(nav)
        max_nav = max(max_nav, nav)
        max_dd = max(max_dd, (max_nav - nav) / max_nav)

    sells = [t for t in trades if t["side"] == "sell"]
    reasons = defaultdict(int)
    for t in sells:
        reasons[t["reason"]] += 1
    total_ret = navs[-1] / CAPITAL - 1 if navs else 0
    # 夏普（按日净值）
    sharpe = 0.0
    if len(navs) > 2:
        rets = np.diff(navs) / navs[:-1]
        sd = float(np.std(rets))
        if sd > 0:
            sharpe = float(np.mean(rets) / sd * np.sqrt(252))
    return {
        "total_return_pct": round(total_ret * 100, 2),
        "max_drawdown_pct": round(max_dd * 100, 2),
        "sharpe": round(sharpe, 2),
        "buy_count": sum(1 for t in trades if t["side"] == "buy"),
        "sell_count": len(sells),
        "win_rate_pct": round(sum(1 for t in sells if t["pnl"] > 0) / len(sells) * 100, 1) if sells else 0,
        "reasons": dict(reasons),
        "final_nav": round(navs[-1], 2) if navs else CAPITAL,
    }


def main():
    conn = sqlite3.connect(DB)
    by = load_bars(conn)
    daily = daily_closes(by)
    universe = [s for s in UNIVERSE_6 if s in by]
    dates = sorted({d for s in universe for d in by[s]})

    results = []
    for name, override in SCHEMES:
        p = dict(BASE)
        p.update(override)
        r = backtest(by, daily, universe, dates, p)
        r["scheme"] = name
        r["params"] = p
        results.append(r)
        print("%-18s 收益%7.2f%%  回撤%6.2f%%  夏普%5.2f  胜率%5.1f%%  "
              "买%2d/卖%2d  止损%d/止盈%d/持有%d" %
              (name, r["total_return_pct"], r["max_drawdown_pct"], r["sharpe"],
               r["win_rate_pct"], r["buy_count"], r["sell_count"],
               r["reasons"].get("stop", 0), r["reasons"].get("profit", 0),
               r["reasons"].get("hold", 0)))

    report = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "data_range": [dates[0], dates[-1]],
        "universe_size": len(universe),
        "note": "同数据同费用仅切参数；样本区间短，防过拟合，实盘前需更长样本验证",
        "results": results,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n报告:", OUT)


if __name__ == "__main__":
    main()
