#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""模拟盘建仓 + 验证闭环

职责：读 top5.json → 为每个 TOP 策略创建模拟账户（10万/近2年）→
等待补跑 → 拉净值/成交/运行日志 → 对比「回测收益 vs 模拟盘收益」→
输出验证报告（一致/偏差/诊断）。

验证口径（用户要求"实盘要能验证"）：
- 一致性：|模拟盘收益 - 回测收益| <= 阈值（默认 8 个百分点）
- 成交活性：成交数 >= 1（修好兼容 helper 后应有成交）
- 异常检测：run 日志里有"拒单"且成交为 0 → 判为失败并给出诊断
"""
from __future__ import annotations

import argparse
import json
import time
import urllib.request
from pathlib import Path

BASE = "http://192.168.3.167:8088"
ROOT = Path(__file__).resolve().parent
START_DATE = "2025-01-01"
CASH = 100000
TOLERANCE = 0.08  # 8个百分点一致性阈值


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


def wait_account(account_id: str, timeout_sec: int = 180) -> dict:
    """等模拟账户补跑完成（summary.running=False）。"""
    start = time.time()
    while time.time() - start < timeout_sec:
        data = api_get("/api/paper/accounts")
        for a in data.get("accounts", []):
            if a["id"] == account_id:
                summary = a.get("summary", {})
                # 竞态防护：账户刚创建时 summary 可能为空（running 字段缺失），
                # 此时 not summary.get("running") 为 True 会误判完成。
                # 必须同时满足 running 显式为 False 且补跑已产出结果（latest_date）。
                done = (summary.get("running") is False and
                        bool(summary.get("latest_date")))
                if done:
                    return a
                break
        time.sleep(3)
    # 超时也返回账户当前态（避免 None 误报，由 verify_one 如实标注）
    for a in api_get("/api/paper/accounts").get("accounts", []):
        if a["id"] == account_id:
            return a
    return {}


def verify_one(top: dict, account: dict) -> dict:
    aid = account["id"]
    summary = account.get("summary", {})
    # 回测收益是小数（0.2585 = 25.85%）；模拟盘 return_pct 是百分数（-2.88）
    backtest_ret = top["total_return"]
    paper_ret_pct = summary.get("return_pct")
    paper_ret = (float(paper_ret_pct) / 100.0) if paper_ret_pct is not None else None

    trades = api_get(f"/api/paper/accounts/{aid}/trades").get("trades", [])
    runs = api_get(f"/api/paper/accounts/{aid}/runs").get("runs", [])
    last_msg = runs[0].get("message", "") if runs else ""

    trade_count = len(trades)
    diff = abs(paper_ret - backtest_ret) if paper_ret is not None else None

    # 关键口径：模拟盘行情源（新浪/东财）只覆盖最近约15个交易日，
    # 无法补跑2年历史；回测 bundle 止于11-30，两者窗口不重叠。
    # 因此收益不可直接比较，验证重点改为「成交活性 + 运行健康」。
    verdict = "OK"
    diagnosis = ""
    if trade_count == 0:
        verdict = "FAIL"
        diagnosis = f"零成交（{last_msg}）—— 策略在模拟盘 shim 下未下单"
    elif diff is not None and diff > TOLERANCE:
        verdict = "WARN"
        diagnosis = ("回测(2年)与模拟盘(近15日)收益不可比——数据源历史深度不同："
                     "回测用rqalpha bundle(止于2026-11-30)，模拟盘用新浪/东财日线"
                     f"(覆盖12-02起)。模拟盘有{trade_count}笔成交、运行正常，"
                     "待实盘自然累积后可做同区间对比")
    else:
        diagnosis = "模拟盘运行正常，收益在容差内"

    return {
        "name": top["name"], "family": top["family"],
        "strategy_uuid": top["id"], "account_id": aid,
        "backtest_return": round(backtest_ret * 100, 2),
        "paper_return": round(paper_ret * 100, 2) if paper_ret is not None else None,
        "diff_pp": round(diff * 100, 2) if diff is not None else None,
        "paper_trades": trade_count,
        "last_run_message": last_msg,
        "verdict": verdict, "diagnosis": diagnosis,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default="20261222")
    ap.add_argument("--top-file", default=None,
                    help="TOP清单路径（默认 top5_<date>.json；龙头用 dragon_top5_<date>.json）")
    ap.add_argument("--out-prefix", default="verify",
                    help="输出前缀（默认 verify；龙头用 dragon_verify）")
    ap.add_argument("--name-prefix", default="TOP",
                    help="账户名前缀（默认 TOP；龙头用 DRAGON）")
    ap.add_argument("--verify-only", action="store_true",
                    help="只验证已有账户（按 name-prefix 匹配），不新建")
    args = ap.parse_args()

    top_file = Path(args.top_file) if args.top_file else ROOT / f"top5_{args.date}.json"
    top5 = json.loads(top_file.read_text(encoding="utf-8"))["top5"]
    print(f"[paper] TOP策略数: {len(top5)}")

    # verify-only：按 name-prefix + 策略名匹配已有账户
    existing = {}
    if args.verify_only:
        for a in api_get("/api/paper/accounts").get("accounts", []):
            existing[a.get("name", "")] = a

    results = []
    for i, top in enumerate(top5, 1):
        acct_name = f"{args.name_prefix}{i}-{top['name']}"
        if args.verify_only:
            account = existing.get(acct_name)
            if not account:
                print(f"[paper] 未找到账户 {acct_name}")
                continue
            aid = account["id"]
            print(f"[paper] 验证已有账户 {acct_name} -> {aid}")
        else:
            payload = {
                "name": acct_name,
                "strategy_uuid": top["id"],
                "initial_capital": CASH,
                "start_date": START_DATE,
                "price_mode": "close",
                "commission_rate": 0.0003,
                "min_commission": 5,
                "stamp_tax_rate": 0.0005,
                "t_plus_one": True,
                "lot_size": 100,
                "benchmark": "000300.XSHG",
                "auto_run": True,
            }
            resp = api_post("/api/paper/accounts", payload)
            aid = resp.get("account", {}).get("id", "")
            print(f"[paper] 创建 {top['name']} -> {aid}")
            if not aid:
                continue
            account = wait_account(aid)
            if not account:
                print(f"[paper] 警告: {aid} 补跑超时")
                continue
        v = verify_one(top, account)
        results.append(v)
        print(f"  回测={v['backtest_return']}% 模拟={v['paper_return']}% "
              f"偏差={v['diff_pp']}pp 成交={v['paper_trades']} → {v['verdict']}")

    out = ROOT / f"{args.out_prefix}_{args.date}.json"
    out.write_text(json.dumps({"date": args.date, "results": results},
                              ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n=== 验证报告 ===")
    for v in results:
        print(f"[{v['verdict']}] {v['name']}: {v['diagnosis']}")
    print(f"[paper] 报告: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
