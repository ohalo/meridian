# -*- coding: utf-8 -*-
"""TICK-ALLTIME 全天候策略的离线回放验证（收盘后可用）。

目的：用本地 minute_bars.db 的 5 分钟 bar 驱动 tick_alltime_strategy.py
的真实参数，验证「全天任意时点可买卖」逻辑是否成立、信号是否合理。

重要近似（如实标注）：
- 实盘是每分钟 handle_data + 5 秒快照价；离线只有 5 分钟 bar，故每个
  5 分钟时点驱动一次 handle_data，撮合价取该 bar 的 close（≈该时点快照最新价）。
- attribute_history 在实盘只返回截至昨日的历史日线；离线用「截至前一日
  最后一根 bar 的 close」聚合成日线，当前涨幅用当日实时 bar 的 close。
- 这是逻辑验证，不是成交链路验证（链路须开盘实测）。

输出：reports/tick_alltime_replay.json + 终端摘要（买/卖时点分布、收益、回撤）。
"""
from __future__ import annotations

import json
import sqlite3
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent
DB = ROOT / "minute_bars.db"
OUT = ROOT.parent / "reports" / "tick_alltime_replay.json"
sys.path.insert(0, str(ROOT))
import tick_alltime_strategy as S  # noqa: E402  复用策略真实参数

COMMISSION = 0.0003
MIN_COMMISSION = 5.0
STAMP = 0.0005
SLIPPAGE = 5e-4
CAPITAL = 100000.0
LOT = 100


def load_bars(conn, scale=5):
    """sym -> {date: {hhmm: bar}}；bar 含 open/high/low/close/volume。"""
    by = defaultdict(lambda: defaultdict(dict))
    for sym, dt, o, h, l, c, v in conn.execute(
        "SELECT symbol,datetime,open,high,low,close,volume FROM minute_bars "
        "WHERE scale=? ORDER BY datetime", (scale,)):
        d = datetime.strptime(dt, "%Y-%m-%d %H:%M:%S")
        by[sym][d.strftime("%Y-%m-%d")][d.strftime("%H:%M")] = {
            "open": float(o), "high": float(h), "low": float(l),
            "close": float(c), "volume": float(v)}
    return by


def build_daily_closes(by):
    """sym -> [(date, close)]，每日最后一根 bar 的 close 作为日线收盘。"""
    out = {}
    for sym, days in by.items():
        seq = [(d, bars[max(bars)]["close"]) for d, bars in days.items() if bars]
        out[sym] = sorted(seq)
    return out


def daily_up_to(daily, sym, date, n):
    """截至 date 之前（不含当日）的最近 n 根日线 close。"""
    seq = [c for d, c in daily.get(sym, []) if d < date]
    return seq[-n:] if len(seq) >= n else None


def is_limit_up(code, close):
    lim = 0.195 if (code.startswith("300") or code.startswith("688")) else 0.095
    r = np.asarray(close[1:]) / np.asarray(close[:-1]) - 1.0
    return bool((r >= lim).any())


def main():
    conn = sqlite3.connect(DB)
    by = load_bars(conn)
    daily = build_daily_closes(by)
    universe = [s for s in S.UNIVERSE if s.split(".")[0] in by]
    all_dates = sorted({d for sym in by for d in by[sym]})

    cash = CAPITAL
    pos = defaultdict(int)      # sym6 -> shares
    cost = {}
    entry_date = {}
    buy_day = {}
    nav_curve = []
    trades = []

    def px_of(sym6, date, t):
        return by[sym6].get(date, {}).get(t, {}).get("close")

    def norm(s):
        return s.split(".")[0]

    max_nav = CAPITAL
    max_dd = 0.0

    for date in all_dates:
        times = sorted({t for sym in universe for t in by[norm(sym)].get(date, {})})
        for t in times:
            hh, mm = map(int, t.split(":"))
            cur = hh * 60 + mm
            if not (S.BUY_OPEN <= cur < S.BUY_CLOSE):
                continue

            # ---- 1) 卖出：T+1 后按止损/止盈/持有天数清仓 ----
            for sym in list(pos.keys()):
                if pos[sym] <= 0:
                    continue
                entry = entry_date.get(sym)
                if entry is None or entry == date:
                    continue
                last = px_of(sym, date, t)
                c0 = cost.get(sym)
                if not last or not c0:
                    continue
                pnl = last / c0 - 1.0
                held = (datetime.strptime(date, "%Y-%m-%d") -
                        datetime.strptime(entry, "%Y-%m-%d")).days
                if pnl <= S.STOP_LOSS or pnl >= S.TAKE_PROFIT or held >= S.MAX_HOLD:
                    shares = pos[sym]
                    raw = last * (1 - SLIPPAGE)
                    amount = raw * shares
                    fee = max(amount * COMMISSION, MIN_COMMISSION) + amount * STAMP
                    cash += amount - fee
                    trades.append({"date": date, "time": t, "side": "sell",
                                   "sym": sym, "px": round(raw, 3), "shares": shares,
                                   "pnl_pct": round(pnl * 100, 2), "reason":
                                   "stop_loss" if pnl <= S.STOP_LOSS else
                                   ("take_profit" if pnl >= S.TAKE_PROFIT else "max_hold")})
                    pos[sym] = 0
                    cost.pop(sym, None)
                    entry_date.pop(sym, None)
                    buy_day.pop(sym, None)

            # ---- 2) 买入：持仓不足 TOPK 时补强势龙头 ----
            held_n = sum(1 for v in pos.values() if v > 0)
            slots = S.TOPK - held_n
            if slots <= 0:
                continue
            scored = []
            for sym in universe:
                s6 = norm(sym)
                if pos.get(s6, 0) > 0 or buy_day.get(s6) == date:
                    continue
                hist = daily_up_to(daily, s6, date, S.LOOK)
                if not hist or not is_limit_up(s6, hist):
                    continue
                last = px_of(s6, date, t)
                prev = hist[-1]
                if not last or not prev:
                    continue
                ret = last / prev - 1.0
                if ret < S.MIN_RET or ret > S.MAX_RET:
                    continue
                if S.STRICT and ret >= S._limit_threshold(s6) * 0.98:
                    continue
                scored.append((ret, s6))
            scored.sort(reverse=True)
            for _, s6 in scored[:slots]:
                target_cash = cash * S.FRAC
                last = px_of(s6, date, t)
                raw = last * (1 + SLIPPAGE)
                shares = int(target_cash / raw / LOT) * LOT
                if shares < LOT:
                    continue
                amount = raw * shares
                fee = max(amount * COMMISSION, MIN_COMMISSION)
                if amount + fee > cash:
                    shares -= LOT
                    if shares < LOT:
                        continue
                    amount = raw * shares
                    fee = max(amount * COMMISSION, MIN_COMMISSION)
                cash -= amount + fee
                pos[s6] = shares
                cost[s6] = raw
                entry_date[s6] = date
                buy_day[s6] = date
                trades.append({"date": date, "time": t, "side": "buy",
                               "sym": s6, "px": round(raw, 3), "shares": shares})

        # ---- 收盘估值 ----
        mv = 0.0
        for sym, shares in pos.items():
            dbars = by[sym].get(date, {})
            mv += (dbars[max(dbars)]["close"] if dbars else cost.get(sym, 0)) * shares
        nav = cash + mv
        nav_curve.append({"date": date, "nav": round(nav, 2)})
        max_nav = max(max_nav, nav)
        max_dd = max(max_dd, (max_nav - nav) / max_nav)

    # 指标
    total_ret = nav_curve[-1]["nav"] / CAPITAL - 1 if nav_curve else 0
    sells = [t for t in trades if t["side"] == "sell"]
    buy_times = Counter(t["time"] for t in trades if t["side"] == "buy")
    sell_times = Counter(t["time"] for t in trades if t["side"] == "sell")
    reasons = Counter(t["reason"] for t in sells)

    report = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "note": "离线逻辑验证：5分钟bar驱动handle_data，撮合价=bar close；非成交链路验证",
        "data_range": [all_dates[0], all_dates[-1]],
        "universe_size": len(universe),
        "params": {"LOOK": S.LOOK, "TOPK": S.TOPK, "FRAC": S.FRAC,
                   "STOP_LOSS": S.STOP_LOSS, "TAKE_PROFIT": S.TAKE_PROFIT,
                   "MAX_HOLD": S.MAX_HOLD, "window": [S.BUY_OPEN, S.BUY_CLOSE]},
        "capital": CAPITAL,
        "final_nav": nav_curve[-1]["nav"] if nav_curve else CAPITAL,
        "total_return_pct": round(total_ret * 100, 2),
        "max_drawdown_pct": round(max_dd * 100, 2),
        "buy_count": sum(1 for t in trades if t["side"] == "buy"),
        "sell_count": len(sells),
        "win_rate_pct": round(sum(1 for t in sells if t["pnl_pct"] > 0) / len(sells) * 100, 2) if sells else 0,
        "sell_reasons": dict(reasons),
        "buy_time_dist": dict(sorted(buy_times.items())),
        "sell_time_dist": dict(sorted(sell_times.items())),
        "trades": trades,
        "nav_curve": nav_curve,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print("=== TICK-ALLTIME 离线回放结果 ===")
    print("数据区间: %s ~ %s | 标的池: %d 只 | 决策时点: 每5分钟(9:30-14:57)" %
          (all_dates[0], all_dates[-1], len(universe)))
    print("期末净值: %.2f | 总收益: %.2f%% | 最大回撤: %.2f%%" %
          (report["final_nav"], report["total_return_pct"], report["max_drawdown_pct"]))
    print("买入 %d 笔 / 卖出 %d 笔 | 胜率 %.1f%% | 卖出原因: %s" %
          (report["buy_count"], report["sell_count"], report["win_rate_pct"], dict(reasons)))
    print("买入时点分布(证明全天可交易):", dict(sorted(buy_times.items())))
    print("卖出时点分布:", dict(sorted(sell_times.items())))
    print("报告: %s" % OUT)


if __name__ == "__main__":
    main()
