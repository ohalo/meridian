#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""每日总控：生成50策略 → 批量回测 → 选TOP5 → 模拟盘 → 验证 → 报告

这是 WorkBuddy 每日自动化调用的单一入口。串起四段流水线，任何一段
失败都记录到当日报告并继续/中止（见 FAIL_FAST），便于次日追溯。

用法：
    python3 scripts/daily_orchestrator.py                 # 用今天日期
    python3 scripts/daily_orchestrator.py --date 20261223 # 指定日期
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PY = sys.executable
REPORT = ROOT / "orchestrator_report.json"


def run(script: str, extra: list[str]) -> tuple[int, str]:
    cmd = [PY, str(ROOT / script)] + extra
    print(f"\n{'='*60}\n[orchestrator] 执行: {' '.join(cmd)}\n{'='*60}", flush=True)
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=3600)
    out = proc.stdout + ("\n[stderr]\n" + proc.stderr if proc.stderr else "")
    print(out[-4000:], flush=True)
    return proc.returncode, out


def save_report(report: dict) -> None:
    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2),
                      encoding="utf-8")


def run_classic(date: str, stages: list) -> bool:
    """中长线链：生成50策略 → 批量回测选优 → 模拟盘验证。"""
    rc, out = run("strategy_factory.py", ["--count", "50", "--date", date])
    stages.append({"stage": "generate", "rc": rc, "ok": rc == 0, "tail": out[-500:]})
    if rc != 0:
        print("[orchestrator] 中长线策略生成失败，中止该链", file=sys.stderr)
        return False

    rc, out = run("pipeline_select.py", ["--date", date])
    stages.append({"stage": "select", "rc": rc, "ok": rc == 0, "tail": out[-500:]})
    if rc != 0:
        print("[orchestrator] 中长线选优失败，中止该链", file=sys.stderr)
        return False

    rc, out = run("paper_deploy_verify.py", ["--date", date])
    stages.append({"stage": "paper_verify", "rc": rc, "ok": rc == 0, "tail": out[-500:]})
    return True


def run_dragon(date: str, stages: list) -> bool:
    """龙头追涨T+1链：生成50策略 → 批量回测选优 → 模拟盘验证。

    批量回测是全局队列，必须与中长线链严格串行（本函数在 run_classic 之后调用）。
    """
    rc, out = run("dragon_factory.py", ["--count", "50", "--date", date])
    stages.append({"stage": "dragon_generate", "rc": rc, "ok": rc == 0, "tail": out[-500:]})
    if rc != 0:
        print("[orchestrator] 龙头策略生成失败，中止该链", file=sys.stderr)
        return False

    rc, out = run("pipeline_select.py", ["--date", date,
                                         "--manifest", f"scripts/dragon_{date}.json",
                                         "--out-prefix", "dragon_top5"])
    stages.append({"stage": "dragon_select", "rc": rc, "ok": rc == 0, "tail": out[-500:]})
    if rc != 0:
        print("[orchestrator] 龙头选优失败，中止该链", file=sys.stderr)
        return False

    rc, out = run("paper_deploy_verify.py", ["--date", date,
                                             "--top-file", f"scripts/dragon_top5_{date}.json",
                                             "--out-prefix", "dragon_verify",
                                             "--name-prefix", "DRAGON"])
    stages.append({"stage": "dragon_paper_verify", "rc": rc, "ok": rc == 0, "tail": out[-500:]})
    return True


def run_tail(date: str, stages: list) -> bool:
    """尾盘买入+次日卖出链（rqalpha 日线近似，延续龙头强势选股）。

    批量回测全局队列，必须排在 dragon 链之后严格串行。
    """
    rc, out = run("tail_buy_factory.py", ["--count", "50", "--date", date])
    stages.append({"stage": "tail_generate", "rc": rc, "ok": rc == 0, "tail": out[-500:]})
    if rc != 0:
        print("[orchestrator] 尾盘策略生成失败，中止该链", file=sys.stderr)
        return False

    rc, out = run("pipeline_select.py", ["--date", date,
                                         "--manifest", f"scripts/tail_{date}.json",
                                         "--out-prefix", "tail_top5"])
    stages.append({"stage": "tail_select", "rc": rc, "ok": rc == 0, "tail": out[-500:]})
    if rc != 0:
        print("[orchestrator] 尾盘选优失败，中止该链", file=sys.stderr)
        return False

    rc, out = run("paper_deploy_verify.py", ["--date", date,
                                             "--top-file", f"scripts/tail_top5_{date}.json",
                                             "--out-prefix", "tail_verify",
                                             "--name-prefix", "TAIL"])
    stages.append({"stage": "tail_paper_verify", "rc": rc, "ok": rc == 0, "tail": out[-500:]})
    return True


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=datetime.now().strftime("%Y%m%d"))
    ap.add_argument("--classic-only", action="store_true", help="只跑中长线链")
    ap.add_argument("--dragon-only", action="store_true", help="只跑龙头追涨T+1链")
    ap.add_argument("--tail-only", action="store_true", help="只跑尾盘买入次日卖出链")
    args = ap.parse_args()
    date = args.date

    stages = []
    report = {"date": date, "stages": stages}

    # 三条链严格串行（批量回测是全局队列，不能并发）
    # 未指定任何 --*-only 时跑全部三条；指定某个 only 则只跑该链
    only = args.classic_only or args.dragon_only or args.tail_only
    if not only or args.classic_only:
        report["classic_ok"] = run_classic(date, stages)
        report["top5_file"] = f"scripts/top5_{date}.json"
        report["verify_file"] = f"scripts/verify_{date}.json"

    if not only or args.dragon_only:
        report["dragon_ok"] = run_dragon(date, stages)
        report["dragon_top5_file"] = f"scripts/dragon_top5_{date}.json"
        report["dragon_verify_file"] = f"scripts/dragon_verify_{date}.json"

    if not only or args.tail_only:
        report["tail_ok"] = run_tail(date, stages)
        report["tail_top5_file"] = f"scripts/tail_top5_{date}.json"
        report["tail_verify_file"] = f"scripts/tail_verify_{date}.json"

    report["generated_at"] = datetime.now().isoformat()
    save_report(report)
    print(f"\n[orchestrator] 完成，报告: {REPORT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
