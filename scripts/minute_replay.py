#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""分钟级精确时点回放引擎：14:30 买入 / 次日 09:30 开盘卖出。

与日线回测的本质区别：
  - 日线回测：run_daily(14:30) 只是虚拟时间，成交价固定收盘价 —— 时点是假的
  - 本引擎：读本地 5 分钟 bar，14:30 bar 的 open 买入、次日 09:30 bar 的 open
    卖出，都是真实分钟价 —— 时点是真的

数据：本地 minute_bar_store.py 的 SQLite 仓库（minute_bars.db）

严格的时点语义（无未来函数）：
  - 买入信号在 14:30 bar 形成，只用 <= 14:30 的数据
  - 成交价 = 14:30 bar 的 open（14:30:00 那一刻的价格）
  - 卖出信号在次日第一个 bar（09:35，代表 09:30-09:35）形成
  - 成交价 = 该 bar 的 open = 09:30 集合竞价后的开盘价
  - T+1：当日买入不可当日卖，次日 09:30 才能卖

用法：
  python3 minute_replay.py --run                       # 跑默认策略
  python3 minute_replay.py --grid                      # 参数网格，选TOP
  python3 minute_replay.py --run --topk 2 --min-ret 0.02 --strict
"""
from __future__ import annotations

import argparse
import json
import math
import sqlite3
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DB_PATH = ROOT / "minute_bars.db"

# 交易时段边界（5分钟 bar 时间戳）
BUY_TIME = "14:30:00"      # 买入 bar（open = 14:30 价格）
SELL_TIME = "09:35:00"     # 卖出 bar（open = 09:30 开盘价，A股第一根5分钟bar标09:35）

# 费用（与模拟盘一致）
COMMISSION_RATE = 0.0003    # 万三
MIN_COMMISSION = 5.0
STAMP_TAX_RATE = 0.0005     # 千五，仅卖出
LOT_SIZE = 100


def normalize_symbol(sym: str) -> str:
    return sym.strip().upper().split(".")[0]


def is_chi_next(sym6: str) -> bool:
    """创业板(300/301)/科创板(688) 涨跌幅 20%；其余 10%。"""
    return sym6.startswith("300") or sym6.startswith("301") or sym6.startswith("688")


@dataclass
class Params:
    topk: int = 2            # 每期持几只
    min_ret: float = 0.01    # 当日涨幅下限（14:30 时点）
    max_ret: float = 0.098   # 涨幅上限（默认排除涨停，主板9.8%）
    strict: bool = True      # True=排除当日已封涨停；False=允许追入
    slippage_bp: float = 5.0 # 滑点（基点），买卖各扣
    capital: float = 100000.0

    def name(self) -> str:
        return (f"MR-K{self.topk}-R{int(self.min_ret*1000)}-"
                f"{'S' if self.strict else 'A'}-SP{int(self.slippage_bp)}")


@dataclass
class Trade:
    date: str
    symbol: str
    side: str          # buy / sell
    price: float
    shares: int
    amount: float
    fee: float
    pnl: float = 0.0


@dataclass
class Result:
    params: Params
    dates: list[str] = field(default_factory=list)
    nav: list[float] = field(default_factory=list)
    trades: list[Trade] = field(default_factory=list)
    total_return: float = 0.0
    max_drawdown: float = 0.0
    sharpe: float = 0.0
    win_rate: float = 0.0
    trade_count: int = 0

    def to_dict(self) -> dict:
        return {
            "name": self.params.name(),
            "params": {
                "topk": self.params.topk, "min_ret": self.params.min_ret,
                "max_ret": self.params.max_ret, "strict": self.params.strict,
                "slippage_bp": self.params.slippage_bp,
            },
            "total_return": round(self.total_return, 6),
            "max_drawdown": round(self.max_drawdown, 6),
            "sharpe": round(self.sharpe, 4),
            "win_rate": round(self.win_rate, 4),
            "trade_count": self.trade_count,
            "nav_points": len(self.nav),
            "date_range": [self.dates[0], self.dates[-1]] if self.dates else [],
        }


class MinuteReplay:
    def __init__(self, conn: sqlite3.Connection, scale: int = 5):
        self.conn = conn
        self.scale = scale
        self._cache: dict[str, dict[str, dict[str, dict]]] = {}  # sym -> date -> time -> bar
        self._calendar: list[str] = []

    def load_symbol(self, sym: str) -> dict[str, dict[str, dict]]:
        code = normalize_symbol(sym)
        if code in self._cache:
            return self._cache[code]
        cur = self.conn.execute(
            "SELECT datetime,open,high,low,close,volume FROM minute_bars "
            "WHERE symbol=? AND scale=? ORDER BY datetime", (code, self.scale))
        by_date: dict[str, dict[str, dict]] = {}
        for dt, o, h, l, c, v in cur.fetchall():
            d, t = dt[:10], dt[11:19]
            by_date.setdefault(d, {})[t] = {"date": d, "time": t, "open": o,
                                            "high": h, "low": l, "close": c,
                                            "volume": v}
        self._cache[code] = by_date
        return by_date

    def build_calendar(self, universe: list[str]) -> list[str]:
        dates = set()
        for sym in universe:
            dates.update(self.load_symbol(sym).keys())
        self._calendar = sorted(dates)
        return self._calendar

    def bars_on(self, sym: str, date: str) -> dict[str, dict]:
        """返回某标的某日的 {time: bar}（只含该日）。"""
        return self.load_symbol(sym).get(date, {})

    def prev_close(self, sym: str, date: str) -> float | None:
        """前一交易日最后一根 bar 的收盘（作昨收，算当日涨幅）。"""
        code = normalize_symbol(sym)
        by_date = self.load_symbol(code)
        earlier = [d for d in by_date if d < date]
        if not earlier:
            return None
        daybars = by_date[max(earlier)]
        return daybars[max(daybars)]["close"]

    def run(self, universe: list[str], params: Params,
            dates: list[str] | None = None) -> Result:
        res = Result(params=params)
        calendar = dates or self._calendar
        cash = params.capital
        positions: dict[str, int] = {}  # sym -> shares
        cost_basis: dict[str, float] = {}
        max_nav = params.capital
        max_dd = 0.0

        for di, date in enumerate(calendar):
            # ---- 09:30 卖出昨日持仓（T+1：昨天买的今天才能卖）----
            for sym in list(positions.keys()):
                daybars = self.bars_on(sym, date)
                sell_bar = daybars.get(SELL_TIME)
                if not sell_bar:
                    # 停牌/无bar：顺延到该日有数据的第一根 bar 开盘卖
                    if not daybars:
                        continue
                    sell_bar = daybars[min(daybars)]
                shares = positions[sym]
                px = sell_bar["open"] * (1 - params.slippage_bp / 10000)
                amount = px * shares
                fee = amount * COMMISSION_RATE
                fee = max(fee, MIN_COMMISSION) + amount * STAMP_TAX_RATE
                cash += amount - fee
                pnl = (px - cost_basis.get(sym, px)) * shares - fee
                res.trades.append(Trade(date, sym, "sell", px, shares, amount, fee, pnl))
                cash = round(cash, 4)
                del positions[sym]
                cost_basis.pop(sym, None)

            # ---- 14:30 买入今日龙头（信号只用 <=14:30 数据）----
            candidates = []
            for sym in universe:
                daybars = self.bars_on(sym, date)
                buy_bar = daybars.get(BUY_TIME)
                if not buy_bar:
                    continue
                pc = self.prev_close(sym, date)
                if not pc or pc <= 0:
                    continue
                up = buy_bar["open"] / pc - 1
                # 板块涨停线：主板 10%，创业板/科创板 20%
                limit = 0.198 if is_chi_next(normalize_symbol(sym)) else 0.098
                # STRICT：排除当日已封涨停（在涨停线附近视为封板，买不进）
                if params.strict and up >= limit:
                    continue
                # max_ret 上限：按板块自适应，不能对创/科用 9.8% 误杀合法强势股
                upper = min(params.max_ret, limit - 0.002) if params.strict else limit
                if up < params.min_ret or up > upper:
                    continue
                candidates.append((up, sym, buy_bar["open"]))

            candidates.sort(reverse=True)
            picks = candidates[:params.topk]
            if picks and cash > 0:
                per = cash / len(picks)
                for up, sym, raw_px in picks:
                    px = raw_px * (1 + params.slippage_bp / 10000)
                    shares = int(per / px / LOT_SIZE) * LOT_SIZE
                    if shares < LOT_SIZE:
                        continue
                    amount = px * shares
                    fee = max(amount * COMMISSION_RATE, MIN_COMMISSION)
                    if amount + fee > cash:
                        shares -= LOT_SIZE
                        if shares < LOT_SIZE:
                            continue
                        amount = px * shares
                        fee = max(amount * COMMISSION_RATE, MIN_COMMISSION)
                    cash -= amount + fee
                    positions[sym] = shares
                    cost_basis[sym] = px
                    res.trades.append(Trade(date, sym, "buy", px, shares, amount, fee))

            # ---- 收盘估值（用当日最后一根 bar 收盘）----
            mv = 0.0
            for sym, shares in positions.items():
                daybars = self.bars_on(sym, date)
                if daybars:
                    mv += daybars[max(daybars)]["close"] * shares
                else:
                    mv += cost_basis.get(sym, 0) * shares
            nav = cash + mv
            res.dates.append(date)
            res.nav.append(nav)
            if nav > max_nav:
                max_nav = nav
            dd = (max_nav - nav) / max_nav
            if dd > max_dd:
                max_dd = dd

        # 强制平掉最后一天持仓（按最后一日收盘价）
        last_date = calendar[-1] if calendar else None
        if last_date and positions:
            for sym, shares in list(positions.items()):
                daybars = self.bars_on(sym, last_date)
                if daybars:
                    px = daybars[max(daybars)]["close"]
                    amount = px * shares
                    fee = max(amount * COMMISSION_RATE, MIN_COMMISSION) + amount * STAMP_TAX_RATE
                    cash += amount - fee
                    pnl = (px - cost_basis.get(sym, px)) * shares - fee
                    res.trades.append(Trade(last_date, sym, "sell_close", px, shares, amount, fee, pnl))
                    del positions[sym]
            if res.nav:
                res.nav[-1] = cash
                if res.nav[0] > 0:
                    max_nav = max(max_nav, max(res.nav))
                    max_dd = max(max_dd, (max_nav - cash) / max_nav)

        # 指标
        if res.nav and res.nav[0] > 0:
            res.total_return = res.nav[-1] / res.nav[0] - 1
        res.max_drawdown = max_dd
        if len(res.nav) > 2:
            rets = [res.nav[i] / res.nav[i-1] - 1 for i in range(1, len(res.nav))]
            mean = sum(rets) / len(rets)
            var = sum((r - mean) ** 2 for r in rets) / len(rets)
            if var > 0:
                res.sharpe = mean / math.sqrt(var) * math.sqrt(252)
        sells = [t for t in res.trades if t.side in ("sell", "sell_close")]
        res.trade_count = len(sells)
        if sells:
            res.win_rate = sum(1 for t in sells if t.pnl > 0) / len(sells)
        return res


def get_universe(conn: sqlite3.Connection, scale: int) -> list[str]:
    cur = conn.execute(
        "SELECT DISTINCT symbol FROM minute_bars WHERE scale=? ORDER BY symbol", (scale,))
    return [r[0] for r in cur.fetchall()]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", action="store_true", help="跑单策略")
    ap.add_argument("--grid", action="store_true", help="参数网格选优")
    ap.add_argument("--scale", type=int, default=5)
    ap.add_argument("--topk", type=int, default=2)
    ap.add_argument("--min-ret", type=float, default=0.01)
    ap.add_argument("--strict", action="store_true", default=True)
    ap.add_argument("--no-strict", action="store_true", help="允许追涨停")
    ap.add_argument("--slippage-bp", type=float, default=5.0)
    ap.add_argument("--capital", type=float, default=100000.0)
    ap.add_argument("--out", default=str(ROOT / "minute_replay_result.json"))
    args = ap.parse_args()

    conn = sqlite3.connect(DB_PATH)
    engine = MinuteReplay(conn, args.scale)
    universe = get_universe(conn, args.scale)
    if not universe:
        print("[错误] 本地分钟库为空，请先运行 minute_bar_store.py --sync --universe dragon")
        conn.close(); return 1
    calendar = engine.build_calendar(universe)
    print(f"[回放] 标的 {len(universe)} 只，交易日 {len(calendar)} 天 "
          f"({calendar[0]} ~ {calendar[-1]})")
    print(f"[回放] 时点: 14:30 买入(open) -> 次日 09:30 卖出(open)，T+1")

    results = []
    if args.grid:
        grid = []
        for topk in (1, 2, 3):
            for min_ret in (0.005, 0.01, 0.02, 0.03):
                for strict in (True, False):
                    grid.append(Params(topk, min_ret, strict=strict,
                                       slippage_bp=args.slippage_bp,
                                       capital=args.capital))
        for p in grid:
            results.append(engine.run(universe, p, calendar))
        results.sort(key=lambda r: r.total_return, reverse=True)
    else:
        p = Params(topk=args.topk, min_ret=args.min_ret,
                   strict=not args.no_strict, slippage_bp=args.slippage_bp,
                   capital=args.capital)
        results.append(engine.run(universe, p, calendar))

    print(f"\n{'策略':<28} {'收益':>9} {'回撤':>9} {'夏普':>7} {'胜率':>7} {'成交':>6}")
    print("-" * 72)
    for r in results[:15]:
        print(f"{r.params.name():<28} {r.total_return*100:>8.2f}% "
              f"{r.max_drawdown*100:>8.2f}% {r.sharpe:>7.2f} "
              f"{r.win_rate*100:>6.1f}% {r.trade_count:>6}")

    # 明细（第一个策略的成交）
    if results:
        r = results[0]
        print(f"\n[成交明细] {r.params.name()} 共 {len(r.trades)} 笔（前12笔）:")
        for t in r.trades[:12]:
            print(f"  {t.date} {t.symbol} {t.side:<10} px={t.price:>8.2f} "
                  f"shares={t.shares:>5} pnl={t.pnl:>9.2f}")

    out = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "universe_size": len(universe),
        "calendar": [calendar[0], calendar[-1]],
        "trading_days": len(calendar),
        "note": "14:30买入按5分钟bar的open成交，次日09:30卖出按当日首根bar的open成交；"
                "真实分钟价，非日线收盘近似。样本受限于本地分钟库覆盖区间。",
        "results": [r.to_dict() for r in results],
    }
    Path(args.out).write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n[结果] 已保存 {args.out}")
    conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
