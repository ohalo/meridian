#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""历史分钟 K 线本地仓库（SQLite）。

解决「每次都拉接口」的问题：数据落本地库，按需增量/全量同步。

数据源：Meridian 系统 API /api/market-data/minute-kline
  - 该接口服务端有缓存 + 新浪/东财双源，比本机直连稳定
  - 单次上限 1023 根（约 22 个交易日的 5 分钟 bar）

同步模式：
  - full（全量）：删除该 symbol+scale 旧数据后整段重写，用于修正/回填
  - incremental（增量）：只写库中缺失的 bar（datetime 不存在即插入），
    天然幂等，重复运行不会重复写；API 每次返回最近 1023 根，
    与库内数据取并集即可逐步累积出更长历史

用法：
  python3 minute_bar_store.py --sync --symbols 600519,000858 --scale 5
  python3 minute_bar_store.py --sync --universe dragon --scale 5     # 龙头池
  python3 minute_bar_store.py --sync --universe dragon --mode full   # 全量重建
  python3 minute_bar_store.py --stats                                 # 查看库存
  python3 minute_bar_store.py --dump 600519 --scale 5 --out /tmp/x.csv
"""
from __future__ import annotations

import argparse
import csv
import json
import sqlite3
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DB_PATH = ROOT / "minute_bars.db"
API_BASE = "http://192.168.3.167:8088"
DEFAULT_SCALE = 5
DEFAULT_LIMIT = 1023
VALID_SCALES = (1, 5, 15, 30, 60)

# 龙头题材池（与 dragon_factory.js 的 CAND 同源，42 只）
DRAGON_UNIVERSE = [
    "002230.XSHE", "688256.XSHG", "300308.XSHE", "300502.XSHE", "601138.XSHG",
    "688041.XSHG", "000977.XSHE", "603019.XSHG", "300418.XSHE", "601360.XSHG",
    "300059.XSHE", "002475.XSHE", "688981.XSHG", "002371.XSHE", "603501.XSHG",
    "603986.XSHG", "300394.XSHE", "300570.XSHE", "603083.XSHG", "002261.XSHE",
    "300474.XSHE", "688111.XSHG", "002415.XSHE", "000725.XSHE", "300033.XSHE",
    "600030.XSHG", "601995.XSHG", "600519.XSHG", "300760.XSHE", "002594.XSHE",
    "601899.XSHG", "300750.XSHE", "601012.XSHG", "002460.XSHE", "300274.XSHE",
    "600893.XSHG", "002179.XSHE", "300124.XSHE", "002747.XSHE", "000001.XSHE",
    "601318.XSHG", "600036.XSHG",
]


def normalize_symbol(sym: str) -> str:
    """把 rqalpha 代码转成 6 位纯数字（API 两种都收，统一存 6 位主键）。"""
    s = sym.strip().upper()
    if "." in s:
        s = s.split(".")[0]
    return s


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS minute_bars (
        symbol   TEXT NOT NULL,
        scale    INTEGER NOT NULL,
        datetime TEXT NOT NULL,
        open     REAL NOT NULL,
        high     REAL NOT NULL,
        low      REAL NOT NULL,
        close    REAL NOT NULL,
        volume   REAL NOT NULL DEFAULT 0,
        amount   REAL NOT NULL DEFAULT 0,
        PRIMARY KEY (symbol, scale, datetime)
    );
    CREATE INDEX IF NOT EXISTS idx_mb_sym_scale_dt
        ON minute_bars(symbol, scale, datetime);
    CREATE TABLE IF NOT EXISTS sync_state (
        symbol      TEXT NOT NULL,
        scale       INTEGER NOT NULL,
        mode        TEXT NOT NULL,
        bars_fetched INTEGER NOT NULL DEFAULT 0,
        bars_new     INTEGER NOT NULL DEFAULT 0,
        first_dt     TEXT,
        last_dt      TEXT,
        source       TEXT,
        synced_at    TEXT NOT NULL,
        PRIMARY KEY (symbol, scale)
    );
    """)
    conn.commit()


def api_fetch_minute(symbol: str, scale: int, limit: int,
                     retries: int = 3) -> tuple[list[dict], str]:
    """从系统 API 拉分钟 K 线，返回 (bars, source)。失败重试。"""
    qs = urllib.parse.urlencode({"symbol": symbol, "scale": scale, "limit": limit})
    url = f"{API_BASE}/api/market-data/minute-kline?{qs}"
    last_err = ""
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "meridian-minute-store/1.0"})
            with urllib.request.urlopen(req, timeout=25) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            bars = data.get("bars") or []
            if not bars:
                raise ValueError("API 返回空 bars")
            return bars, data.get("source") or "unknown"
        except Exception as exc:  # noqa: BLE001
            last_err = str(exc)[:120]
            time.sleep(1 + attempt)
    raise RuntimeError(f"拉取 {symbol} scale={scale} 失败: {last_err}")


def sync_one(conn: sqlite3.Connection, symbol: str, scale: int,
             mode: str, limit: int) -> dict:
    code = normalize_symbol(symbol)
    bars, source = api_fetch_minute(code, scale, limit)

    # 规范化 + 去重（同一 datetime 保留最后一条）
    rows: dict[str, tuple] = {}
    for b in bars:
        dt = str(b.get("datetime") or "")[:19]
        if not dt:
            continue
        try:
            rows[dt] = (
                code, scale, dt,
                float(b.get("open") or 0), float(b.get("high") or 0),
                float(b.get("low") or 0), float(b.get("close") or 0),
                float(b.get("volume") or 0), float(b.get("amount") or 0),
            )
        except (TypeError, ValueError):
            continue

    if not rows:
        return {"symbol": code, "error": "无有效 bar"}

    dts = sorted(rows)
    if mode == "full":
        conn.execute("DELETE FROM minute_bars WHERE symbol=? AND scale=?", (code, scale))
        new_count = len(rows)
    else:  # incremental：INSERT OR IGNORE，库中已有则跳过
        before = conn.execute(
            "SELECT COUNT(*) FROM minute_bars WHERE symbol=? AND scale=?",
            (code, scale)).fetchone()[0]
        conn.executemany(
            "INSERT OR IGNORE INTO minute_bars "
            "(symbol,scale,datetime,open,high,low,close,volume,amount) "
            "VALUES (?,?,?,?,?,?,?,?,?)", rows.values())
        after = conn.execute(
            "SELECT COUNT(*) FROM minute_bars WHERE symbol=? AND scale=?",
            (code, scale)).fetchone()[0]
        new_count = after - before

    conn.execute(
        "INSERT OR REPLACE INTO sync_state "
        "(symbol,scale,mode,bars_fetched,bars_new,first_dt,last_dt,source,synced_at) "
        "VALUES (?,?,?,?,?,?,?,?,?)",
        (code, scale, mode, len(rows), new_count, dts[0], dts[-1], source,
         datetime.now().isoformat(timespec="seconds")))
    conn.commit()
    return {"symbol": code, "scale": scale, "mode": mode,
            "fetched": len(rows), "new": new_count,
            "first": dts[0], "last": dts[-1], "source": source}


def load_bars(conn: sqlite3.Connection, symbol: str, scale: int,
              start: str | None = None, end: str | None = None) -> list[dict]:
    """从本地库读分钟 bar（回放引擎用）。"""
    code = normalize_symbol(symbol)
    sql = ("SELECT datetime,open,high,low,close,volume,amount "
           "FROM minute_bars WHERE symbol=? AND scale=?")
    args: list = [code, scale]
    if start:
        sql += " AND datetime>=?"; args.append(start)
    if end:
        sql += " AND datetime<=?"; args.append(end)
    sql += " ORDER BY datetime"
    cur = conn.execute(sql, args)
    return [{"datetime": r[0], "open": r[1], "high": r[2], "low": r[3],
             "close": r[4], "volume": r[5], "amount": r[6]} for r in cur.fetchall()]


def print_stats(conn: sqlite3.Connection) -> None:
    total = conn.execute("SELECT COUNT(*) FROM minute_bars").fetchone()[0]
    print(f"[仓库] {DB_PATH}")
    print(f"[仓库] 总 bar 数: {total}")
    cur = conn.execute("""
        SELECT scale, COUNT(DISTINCT symbol) AS syms, COUNT(*) AS bars,
               MIN(datetime), MAX(datetime)
        FROM minute_bars GROUP BY scale ORDER BY scale
    """)
    for scale, syms, bars, first, last in cur.fetchall():
        print(f"  scale={scale:2d}: {syms} 标的 / {bars} bar / {first} ~ {last}")
    cur = conn.execute("""
        SELECT symbol, COUNT(*) n, MIN(datetime), MAX(datetime)
        FROM minute_bars WHERE scale=5 GROUP BY symbol ORDER BY n DESC LIMIT 5
    """)
    rows = cur.fetchall()
    if rows:
        print("  scale=5 库存前5:")
        for sym, n, first, last in rows:
            print(f"    {sym}: {n} bar / {first[:10]} ~ {last[:10]}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sync", action="store_true", help="执行同步")
    ap.add_argument("--symbols", help="逗号分隔的代码，如 600519,000858")
    ap.add_argument("--universe", choices=["dragon"], help="使用内置标的池")
    ap.add_argument("--scale", type=int, default=DEFAULT_SCALE, choices=VALID_SCALES)
    ap.add_argument("--limit", type=int, default=DEFAULT_LIMIT)
    ap.add_argument("--mode", choices=["incremental", "full"], default="incremental",
                    help="incremental=增量补缺(默认)；full=全量重建")
    ap.add_argument("--stats", action="store_true", help="查看仓库统计")
    ap.add_argument("--dump", help="导出某标的 bar 到 CSV")
    ap.add_argument("--out", default="/tmp/minute_dump.csv")
    args = ap.parse_args()

    conn = connect()
    init_db(conn)

    if args.stats:
        print_stats(conn)
        conn.close()
        return 0

    if args.dump:
        bars = load_bars(conn, args.dump, args.scale)
        with open(args.out, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=["datetime", "open", "high", "low",
                                              "close", "volume", "amount"])
            w.writeheader(); w.writerows(bars)
        print(f"[导出] {args.dump} scale={args.scale}: {len(bars)} bar -> {args.out}")
        conn.close()
        return 0

    if args.sync:
        symbols: list[str] = []
        if args.universe == "dragon":
            symbols = list(DRAGON_UNIVERSE)
        elif args.symbols:
            symbols = [s.strip() for s in args.symbols.split(",") if s.strip()]
        else:
            ap.error("同步需指定 --symbols 或 --universe")

        print(f"[同步] {len(symbols)} 标的 scale={args.scale} mode={args.mode} "
              f"limit={args.limit}")
        ok = 0
        total_new = 0
        for i, sym in enumerate(symbols, 1):
            try:
                r = sync_one(conn, sym, args.scale, args.mode, args.limit)
                if "error" in r:
                    print(f"  [{i}/{len(symbols)}] {sym}: {r['error']}")
                else:
                    ok += 1; total_new += r["new"]
                    print(f"  [{i}/{len(symbols)}] {r['symbol']}: 拉回 {r['fetched']} "
                          f"新增 {r['new']} 范围 {r['first'][:10]}~{r['last'][:10]} "
                          f"源={r['source']}")
            except Exception as exc:  # noqa: BLE001
                print(f"  [{i}/{len(symbols)}] {sym}: 失败 {str(exc)[:80]}")
        print(f"[同步完成] 成功 {ok}/{len(symbols)}，新增 bar {total_new}")
        print_stats(conn)
        conn.close()
        return 0 if ok > 0 else 1

    ap.print_help()
    conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
