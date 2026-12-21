#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""免费行情日线查询 CLI：复用 backtest/app/market_data/free_quote.py。

腾讯 → 新浪 → 东财 逐级回退。定位：行情查询/核对——免费三方源的复权因子、
停牌、退市股口径与官方 rqalpha bundle 不一致，结果不得直接喂回测（回测只认
data_bundle_path；免费 bundle 每月 1 号发布、只覆盖到上月末，见
app/market_data/bundle_sync.py）。

用法（须用 backtest 虚拟环境的 python，模块零新增依赖但走项目代码树）：
  backtest/.venv/bin/python scripts/free_quote_query.py 000001 2026-12-01 2026-12-18
  backtest/.venv/bin/python scripts/free_quote_query.py sh000300 2026-12-01 2026-12-18 --adjust none --csv out.csv
"""
import argparse
import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backtest"))

from app.market_data.free_quote import FreeQuoteError, fetch_daily  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description="免费行情日线查询（腾讯→新浪→东财 回退）")
    ap.add_argument("symbol", help="6 位代码或带 sh/sz/bj 前缀，如 000001 / sh000300")
    ap.add_argument("start", help="起始日 YYYY-MM-DD")
    ap.add_argument("end", help="结束日 YYYY-MM-DD")
    ap.add_argument("--adjust", choices=("qfq", "none"), default="qfq", help="复权口径（默认前复权）")
    ap.add_argument("--csv", help="导出 CSV 路径")
    a = ap.parse_args()

    try:
        result = fetch_daily(a.symbol, a.start, a.end, a.adjust)
    except ValueError as exc:
        ap.error(str(exc))
        return 2
    except FreeQuoteError as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1

    rows = result["rows"]
    print(f"源={result['source']}  {a.symbol}  {a.start}→{a.end}  adjust={a.adjust}  {len(rows)} bars")
    print(f"{'日期':<12}{'开':>9}{'高':>9}{'低':>9}{'收':>9}{'成交量':>14}")
    for r in rows:
        print(f"{r['date']:<12}{r['open']:>9.2f}{r['high']:>9.2f}{r['low']:>9.2f}"
              f"{r['close']:>9.2f}{r['volume']:>14,.0f}")
    if len(rows) >= 2:
        chg = (rows[-1]["close"] / rows[0]["close"] - 1) * 100
        print(f"区间: 首收 {rows[0]['close']:.2f} → 末收 {rows[-1]['close']:.2f}  涨跌 {chg:+.2f}%")
    if a.csv:
        with open(a.csv, "w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["date", "open", "high", "low", "close", "volume"])
            for r in rows:
                w.writerow([r["date"], r["open"], r["high"], r["low"], r["close"], r["volume"]])
        print(f"CSV -> {a.csv}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
