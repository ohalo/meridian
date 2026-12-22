#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""分钟战法每日总控：增量同步分钟库 -> 精确时点回放 -> 选优输出。

接入每日自动化，实现：
  1) 每天增量同步龙头池分钟数据到本地 SQLite（有则跳过、缺则补，历史自然累积）
  2) 用真实 5 分钟 bar 回放「14:30 买 / 次日 09:30 开盘卖」
  3) 参数网格选优，输出当日 TOP 策略与成交活性

用法：
  python3 minute_daily.py                    # 增量同步 + 回放选优
  python3 minute_daily.py --full-resync      # 全量重建分钟库（谨慎，偶尔用）
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PY = sys.executable
REPORT = ROOT / "minute_daily_report.json"
DB_PATH = ROOT / "minute_bars.db"


def run(script: str, args: list[str]) -> tuple[int, str]:
    cmd = [PY, str(ROOT / script), *args]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)
    out = (p.stdout or "") + (p.stderr or "")
    print(out[-3000:])
    return p.returncode, out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--full-resync", action="store_true", help="全量重建分钟库")
    args = ap.parse_args()

    stages = []
    mode = "full" if args.full_resync else "incremental"

    # 1. 增量同步
    rc, out = run("minute_bar_store.py", [
        "--sync", "--universe", "dragon", "--scale", "5", "--mode", mode])
    stages.append({"stage": "sync", "ok": rc == 0, "mode": mode,
                   "tail": out[-600:]})

    # 2. 回放选优
    rc2, out2 = run("minute_replay.py", ["--grid", "--slippage-bp", "5"])
    stages.append({"stage": "replay", "ok": rc2 == 0, "tail": out2[-1500:]})

    # 3. 汇总报告
    conn = sqlite3.connect(DB_PATH)
    total_bars = conn.execute("SELECT COUNT(*) FROM minute_bars").fetchone()[0]
    cur = conn.execute(
        "SELECT scale, COUNT(DISTINCT symbol), MIN(datetime), MAX(datetime) "
        "FROM minute_bars GROUP BY scale")
    coverage = [{"scale": r[0], "symbols": r[1], "first": r[2], "last": r[3]}
                for r in cur.fetchall()]
    conn.close()

    result_file = ROOT / "minute_replay_result.json"
    replay = {}
    if result_file.exists():
        replay = json.loads(result_file.read_text(encoding="utf-8"))
    top = replay.get("results", [])[:5]

    report = {
        "date": datetime.now().strftime("%Y%m%d"),
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "stages": stages,
        "warehouse": {"total_bars": total_bars, "coverage": coverage},
        "top5": top,
        "note": replay.get("note", ""),
        "all_ok": all(s["ok"] for s in stages),
    }
    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"\n[分钟战法] 完成，报告: {REPORT}")
    print(f"[分钟战法] 仓库 {total_bars} bar，覆盖 {len(coverage)} 种周期")
    if top:
        print(f"[分钟战法] TOP1: {top[0]['name']} 收益 {top[0]['total_return']*100:.2f}% "
              f"回撤 {top[0]['max_drawdown']*100:.2f}%")
    return 0 if report["all_ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
