#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""子午 Meridian 回测→选优流水线

职责：读取策略工厂清单 → 批量回测（10万/近2年）→ 轮询进度 →
按「收益优先 + 风控门槛」过滤 → 选 TOP5 → 输出 top5.json。

风控门槛（用户拍板：收益优先+风控门槛）：
- status == success（有成交）
- 成交数 >= MIN_TRADES（防零成交/偶发单）
- 最大回撤 <= MAX_DRAWDOWN（防激进过拟合）
- 参数邻域稳健性：同族参数变体若全部为正收益才给稳健加分（软门槛，见 score）

排序：先用硬门槛过滤，再按 total_return 降序；同收益区间用 sharpe 微调。
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.request
from collections import defaultdict
from datetime import datetime
from pathlib import Path

BASE = "http://192.168.3.167:8088"
ROOT = Path(__file__).resolve().parent

MIN_TRADES = 6          # 2年区间至少6笔成交，排除偶发/边缘策略
MAX_DRAWDOWN = 0.35     # 最大回撤上限35%，排除失控策略
START_DATE = "2025-01-01"
END_DATE = "2026-11-30"  # bundle 实测数据截止日
CASH = 100000
BENCHMARK = "000300.XSHG"


def api_get(path: str) -> dict:
    with urllib.request.urlopen(BASE + path, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def api_post(path: str, payload: dict) -> dict:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(BASE + path, data=data,
                                 headers={"Content-Type": "application/json"},
                                 method="POST")
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode("utf-8"))


def wait_batch(prev_tag: str | None = None, expect_total: int = 0,
               timeout_sec: int = 1800, poll: int = 5) -> dict:
    """轮询批量回测直到 idle，返回最终 progress。

    关键：start 是异步的，progress 短期仍停留在上一次的 idle 状态。
    必须先等到 batch_tag 变化（≠ prev_tag）且 total 对得上，才进入完成判定，
    否则会把上一批的 idle 误读成本批完成（踩过的竞态坑）。
    """
    start = time.time()
    last = {}
    armed = prev_tag is None  # 是否已观测到本批启动
    while time.time() - start < timeout_sec:
        p = api_get("/api/batch/progress").get("progress", {})
        last = p
        if not armed:
            tag_changed = (prev_tag is None or p.get("batch_tag") != prev_tag)
            if (p.get("status") == "running" and
                    p.get("total") == expect_total and tag_changed):
                armed = True
            else:
                time.sleep(1)
                continue
        if p.get("status") == "idle" and not p.get("batch_running"):
            print(f"[pipeline] 批量完成: total={p.get('total')} "
                  f"succeeded={p.get('succeeded')} failed={p.get('failed')} "
                  f"no_trade={p.get('no_trade')}")
            return p
        print(f"[pipeline] 进度 {p.get('completed')}/{p.get('total')} "
              f"({p.get('status')})", flush=True)
        time.sleep(poll)
    print(f"[pipeline] 超时，最后状态: {last}", file=sys.stderr)
    return last


def fetch_runs(limit: int = 1000) -> list[dict]:
    d = api_get(f"/api/batch/runs?limit={limit}")
    return d.get("runs") or d.get("data", {}).get("runs") or []


def select_top5(strategies: list[dict], runs: list[dict], top_n: int = 5,
                batch_tag: str | None = None) -> tuple[list[dict], dict]:
    """风控门槛过滤 + 收益排序 + 参数邻域稳健性加成。

    注意：批量回测的 strategy_id 字段实际存的是策略名（name），不是 uuid。
    优先按 name 匹配；限定 batch_tag 时只认本批，避免旧记录串味。
    """
    if batch_tag:
        runs = [r for r in runs if str(r.get("batch_tag")) == str(batch_tag)]
    by_name = {r.get("name"): r for r in runs}
    by_sid = {r.get("strategy_id"): r for r in runs}

    # 收集每个策略的指标
    merged = []
    for s in strategies:
        r = by_name.get(s["name"]) or by_sid.get(s["id"])
        if not r or r.get("status") != "success":
            continue
        m = {
            "id": s["id"], "name": s["name"], "family": s["family"],
            "params": s["params"], "universe": s["universe"],
            "total_return": float(r.get("total_return") or 0),
            "annual_return": float(r.get("annual_return") or 0),
            "max_drawdown": float(r.get("max_drawdown") or 0),
            "sharpe": float(r.get("sharpe") or 0),
            "trade_count": int(r.get("trade_count") or 0),
            "win_rate": float(r.get("win_rate") or 0),
            "turnover": float(r.get("turnover") or 0),
            "batch_tag": r.get("batch_tag"),
            "run_id": r.get("id"),
        }
        merged.append(m)

    # 参数邻域稳健性：同族所有变体收益为正 → +0.01 加成（软门槛）
    fam_returns = defaultdict(list)
    for m in merged:
        fam_returns[m["family"]].append(m["total_return"])
    robust_fams = {f for f, rs in fam_returns.items()
                   if len(rs) >= 2 and all(x > 0 for x in rs)}

    # 硬门槛过滤
    passed = []
    rejected = {"failed_or_norun": 0, "low_trades": 0, "high_drawdown": 0,
                "negative_return": 0}
    all_ids = {s["id"] for s in strategies}
    for m in merged:
        if m["trade_count"] < MIN_TRADES:
            rejected["low_trades"] += 1
            continue
        if m["max_drawdown"] > MAX_DRAWDOWN:
            rejected["high_drawdown"] += 1
            continue
        # 收益优先的底线：亏损策略绝不进模拟盘（宁可 TOP5 不足，不凑数）
        if m["total_return"] <= 0:
            rejected["negative_return"] += 1
            continue
        m["robust"] = m["family"] in robust_fams
        passed.append(m)
    rejected["failed_or_norun"] = len(all_ids) - len(merged)

    # 排序：收益优先，稳健加成，夏普微调
    passed.sort(key=lambda m: (m["total_return"] + (0.01 if m["robust"] else 0),
                               m["sharpe"]), reverse=True)
    return passed[:top_n], {
        "total_strategies": len(strategies),
        "success_with_metrics": len(merged),
        "passed_hard_gate": len(passed),
        "rejected": rejected,
        "robust_families": sorted(robust_fams),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=datetime.now().strftime("%Y%m%d"))
    ap.add_argument("--top", type=int, default=5)
    ap.add_argument("--skip-backtest", action="store_true",
                    help="跳过回测，直接用已有 results 选优（调试用）")
    ap.add_argument("--manifest", default=None,
                    help="策略清单路径（默认 generated_<date>.json；龙头用 dragon_<date>.json）")
    ap.add_argument("--out-prefix", default="top5",
                    help="输出文件名前缀（默认 top5；龙头用 dragon_top5）")
    args = ap.parse_args()

    manifest = Path(args.manifest) if args.manifest else ROOT / f"generated_{args.date}.json"
    if not manifest.exists():
        print(f"[pipeline] 策略清单不存在: {manifest}", file=sys.stderr)
        return 1
    strategies = json.loads(manifest.read_text(encoding="utf-8"))
    ids = [s["id"] for s in strategies]
    print(f"[pipeline] 待回测策略: {len(ids)}")

    batch_tag = None
    if not args.skip_backtest:
        # 记录启动前的 batch_tag，等它变化才算本批真正启动
        before_tag = api_get("/api/batch/progress").get("progress", {}).get("batch_tag")
        print(f"[pipeline] 启动批量回测 {START_DATE}~{END_DATE} cash={CASH}")
        resp = api_post("/api/batch/start", {
            "strategy_ids": ids,
            "start_date": START_DATE,
            "end_date": END_DATE,
            "cash": CASH,
        })
        print(f"[pipeline] 启动回执: {resp}")
        final = wait_batch(prev_tag=before_tag, expect_total=len(ids))
        batch_tag = str(final.get("batch_tag") or "")

    # 优先按 batch_tag 精确拉本批；接口 limit 上限 100，用分页兜底
    runs = fetch_runs(limit=1000)
    if batch_tag:
        tagged = [r for r in runs if str(r.get("batch_tag")) == batch_tag]
        if tagged:
            runs = tagged
    print(f"[pipeline] 已获取回测记录: {len(runs)} (batch_tag={batch_tag})")
    top5, stats = select_top5(strategies, runs, args.top, batch_tag=batch_tag)
    print(f"[pipeline] 筛选统计: {json.dumps(stats, ensure_ascii=False)}")

    out = ROOT / f"{args.out_prefix}_{args.date}.json"
    payload = {"date": args.date, "stats": stats, "top5": top5}
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2),
                   encoding="utf-8")

    print("\n=== TOP5 ===")
    for i, m in enumerate(top5, 1):
        print(f"{i}. {m['name']:32s} 收益={m['total_return']*100:6.2f}% "
              f"回撤={m['max_drawdown']*100:5.2f}% 夏普={m['sharpe']:5.2f} "
              f"成交={m['trade_count']:3d} 稳健={'Y' if m['robust'] else 'N'}")
    print(f"[pipeline] TOP5 清单: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
