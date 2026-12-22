# -*- coding: utf-8 -*-
"""日线历史仓库（SQLite），供长样本策略优化回放使用。

数据源：Meridian 系统 API /api/market-data/free-quote（腾讯→新浪→东财回退）
  - 实测可拉 1 年日线（243 交易日），每只约 0.2s，42 只全可用
  - 注意：free_quote 模块声明「三方源复权口径与官方 bundle 不一致，不得喂回测」
    → 本仓库仅用于**策略信号参数的相对对比**（同数据同口径），不作为实盘收益依据

存储：minute_bars.db 新增 daily_bars 表，主键 (symbol, date)，幂等。
"""
from __future__ import annotations

import json
import sqlite3
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DB = ROOT / "minute_bars.db"
API = "http://192.168.3.167:8088"
START = "2025-12-22"
END = "2026-12-22"

UNIVERSE_6 = [
    "002230", "688256", "300308", "300502", "601138", "688041", "000977", "603019",
    "300418", "601360", "300059", "002475", "688981", "002371", "603501", "603986",
    "300394", "300570", "603083", "002261", "300474", "688111", "002415", "000725",
    "300033", "600030", "601995", "600519", "300760", "002594", "601899", "300750",
    "601012", "002460", "300274", "600893", "002179", "300124", "002747", "000001",
    "601318", "600036",
]


def init(conn):
    conn.execute("""
    CREATE TABLE IF NOT EXISTS daily_bars (
        symbol TEXT NOT NULL,
        date   TEXT NOT NULL,
        open   REAL NOT NULL,
        high   REAL NOT NULL,
        low    REAL NOT NULL,
        close  REAL NOT NULL,
        volume REAL NOT NULL DEFAULT 0,
        PRIMARY KEY (symbol, date)
    )""")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_daily_sym_date ON daily_bars(symbol,date)")
    conn.commit()


def fetch(code):
    url = f"{API}/api/market-data/free-quote?symbol={code}&start={START}&end={END}&adjust=qfq"
    with urllib.request.urlopen(url, timeout=40) as r:
        d = json.loads(r.read().decode())
    if not d.get("ok"):
        raise RuntimeError(str(d.get("error") or d)[:120])
    return d.get("rows") or [], d.get("source")


def main():
    conn = sqlite3.connect(DB, timeout=30)
    init(conn)
    ok = 0
    total = 0
    for i, code in enumerate(UNIVERSE_6, 1):
        try:
            rows, src = fetch(code)
            if not rows:
                print(f"  [{i}/{len(UNIVERSE_6)}] {code}: 无数据"); continue
            data = [(code, r["date"], float(r["open"]), float(r["high"]),
                     float(r["low"]), float(r["close"]), float(r.get("volume") or 0))
                    for r in rows]
            before = conn.execute("SELECT COUNT(*) FROM daily_bars WHERE symbol=?", (code,)).fetchone()[0]
            conn.executemany("INSERT OR REPLACE INTO daily_bars (symbol,date,open,high,low,close,volume) VALUES (?,?,?,?,?,?,?)", data)
            conn.commit()
            after = conn.execute("SELECT COUNT(*) FROM daily_bars WHERE symbol=?", (code,)).fetchone()[0]
            ok += 1; total += len(data)
            print(f"  [{i}/{len(UNIVERSE_6)}] {code}: {len(data)}行 新增{after-before} {data[0][1]}~{data[-1][1]} 源={src}")
        except Exception as e:
            print(f"  [{i}/{len(UNIVERSE_6)}] {code}: 失败 {str(e)[:100]}")
        time.sleep(0.05)
    cur = conn.execute("SELECT COUNT(*),COUNT(DISTINCT symbol),MIN(date),MAX(date) FROM daily_bars").fetchone()
    print(f"\n[完成] 成功 {ok}/{len(UNIVERSE_6)}，本轮写入 {total} 行")
    print(f"[仓库] daily_bars 共 {cur[0]} 行 / {cur[1]} 标的 / {cur[2]}~{cur[3]}")
    conn.close()


if __name__ == "__main__":
    main()
