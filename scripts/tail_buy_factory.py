#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""子午 Meridian 尾盘买入 + 次日卖出策略工厂（rqalpha 日线近似）

战术语义：每日尾盘（14:30 后，日线用当日收盘数据近似）筛选龙头强势股买入，
次日开盘/盘中卖出。这是 A 股常见的「尾盘战法 / 隔日超短」。

实现边界（重要，勿删）：
- 系统批量回测为 rqalpha 日线撮合，成交价固定收盘价（实验证明指定 price 会挂单不成交）。
  因此「14:30 买入」「次日开盘卖出」在回测里用「当日收盘买、次日收盘卖」近似。
  策略的选股时点语义是尾盘（用当日完整 K 线判断），但成交价是收盘价。
- 真实分时价成交只在模拟盘 minute 模式（execution_mode='minute'）支持，属盘中实时，
  无法补跑历史；本工厂产出用于日线回测选优 + 日线模拟盘验证，口径一致。
- T+1 隔日：handle_bar 开头卖出全部昨日持仓，结尾买入新标的，1 日轮动。
- history_bars 跨环境兼容（rqalpha 结构化数组 / paper shim dict）。
- 双重去重 + 确定性抖动，保证每天 50 个不重复。

用法：
    python3 tail_buy_factory.py --dry-run --date 20261222 --count 50
    python3 tail_buy_factory.py --count 50 --date 20261222
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

BASE = "http://192.168.3.167:8088"
ROOT = Path(__file__).resolve().parent
MANIFEST = ROOT / "tail_buy_factory_manifest.json"

# 题材龙头池（探测确认 bundle 中全部有完整数据）
TAIL_POOL = [
    "002230.XSHE", "688256.XSHG", "300308.XSHE", "300502.XSHE", "601138.XSHG",
    "688041.XSHG", "000977.XSHE", "603019.XSHG", "300418.XSHE", "601360.XSHG",
    "300059.XSHE", "002475.XSHE", "688981.XSHG", "002371.XSHE", "603501.XSHG",
    "603986.XSHG", "300394.XSHE", "300570.XSHE", "603083.XSHG", "002261.XSHE",
    "300474.XSHE", "688111.XSHG", "002415.XSHE", "300033.XSHE", "300750.XSHE",
    "300274.XSHE", "300124.XSHE", "000725.XSHE",
]

HELPERS = '''
import numpy as np

def _h(s, n, fields):
    """跨环境兼容取历史 bar（rqalpha 结构化数组 / paper shim dict）。"""
    cv = history_bars(s, n, "1d", fields)
    if cv is None:
        return None
    if isinstance(cv, dict):
        cols = [np.asarray(cv[f], dtype=float) for f in fields]
        arr = np.column_stack(cols)
    else:
        arr = np.asarray(cv.tolist(), dtype=float).reshape(len(cv), -1)
    if len(arr) < n:
        return None
    return arr

def _limit_flags(s, c):
    """逐日涨停标记：主板 10%(阈0.095)，创业板300/科创688 20%(阈0.195)。"""
    lim = 0.195 if (s.startswith("300") or s.startswith("688")) else 0.095
    if len(c) < 2:
        return np.zeros(len(c), dtype=bool)
    r = c[1:] / c[:-1] - 1.0
    flags = np.zeros(len(c), dtype=bool)
    flags[1:] = r >= lim
    return flags

def _sell_all(context):
    """次日卖出全部持仓（T+1：均为昨日或更早买入，可卖）。"""
    for s in list(context.portfolio.positions.keys()):
        if context.portfolio.positions[s].quantity > 0:
            order_target_percent(s, 0.0)

def _buy_targets(context, scores, topk, frac):
    ranked = sorted(scores.items(), key=lambda kv: -kv[1])
    for s, _ in ranked[:topk]:
        order_target_percent(s, frac)
'''

# ---------------------------------------------------------------------------
# 策略族：(init_body, handle_body, universe, variants)
# ---------------------------------------------------------------------------
T = {}

# F1 尾盘涨幅追龙：尾盘选当日涨幅最强、放量、未封板的龙头
T["TAIL_CHASE"] = ("    pass", '''    _sell_all(context)
    scores = {}
    for s in UNIVERSE:
        a = _h(s, LOOK + 1, ["close", "volume"])
        if a is None: continue
        c, v = a[:, 0], a[:, 1]
        ret = c[-1] / c[-2] - 1.0
        if ret < MIN_RET: continue
        if STRICT and _limit_flags(s, c)[-1]: continue
        vr = v[-1] / (v[-LOOK:-1].mean() + 1e-9)
        if vr < VMUL: continue
        scores[s] = ret * min(vr, 5.0)
    _buy_targets(context, scores, TOPK, FRAC)''', TAIL_POOL, [
    {"LOOK": 5, "MIN_RET": 0.02, "VMUL": 1.2, "TOPK": 1, "FRAC": 0.95, "STRICT": True},
    {"LOOK": 10, "MIN_RET": 0.03, "VMUL": 1.5, "TOPK": 2, "FRAC": 0.47, "STRICT": True},
    {"LOOK": 20, "MIN_RET": 0.02, "VMUL": 1.3, "TOPK": 1, "FRAC": 0.95, "STRICT": False},
])

# F2 尾盘涨停接力：近N日有涨停、尾盘续强未封板
T["TAIL_RELAY"] = ("    pass", '''    _sell_all(context)
    scores = {}
    for s in UNIVERSE:
        a = _h(s, LOOK + 1, ["close", "volume"])
        if a is None: continue
        c, v = a[:, 0], a[:, 1]
        flags = _limit_flags(s, c)
        hits = int(flags[-LOOK:].sum())
        ret = c[-1] / c[-2] - 1.0
        if hits < 1 or ret < MIN_RET: continue
        if STRICT and flags[-1]: continue
        scores[s] = hits + ret
    _buy_targets(context, scores, TOPK, FRAC)''', TAIL_POOL, [
    {"LOOK": 5, "MIN_RET": 0.02, "TOPK": 1, "FRAC": 0.95, "STRICT": True},
    {"LOOK": 10, "MIN_RET": 0.03, "TOPK": 2, "FRAC": 0.47, "STRICT": True},
    {"LOOK": 20, "MIN_RET": 0.02, "TOPK": 1, "FRAC": 0.95, "STRICT": False},
])

# F3 尾盘动量共振：尾盘收阳 + 中期动量强 + 收盘接近当日高点
T["TAIL_MOM"] = ("    pass", '''    _sell_all(context)
    scores = {}
    for s in UNIVERSE:
        a = _h(s, LOOK + 1, ["close", "high", "low"])
        if a is None: continue
        c, hi, lo = a[:, 0], a[:, 1], a[:, 2]
        ret = c[-1] / c[-2] - 1.0
        if ret <= 0: continue
        if STRICT and _limit_flags(s, c)[-1]: continue
        mom = c[-1] / c[-LOOK-1] - 1.0
        rng = hi[-1] - lo[-1]
        pos = (c[-1] - lo[-1]) / rng if rng > 0 else 0.5
        if pos < CLOSE_POS: continue
        scores[s] = mom * pos
    _buy_targets(context, scores, TOPK, FRAC)''', TAIL_POOL, [
    {"LOOK": 5, "CLOSE_POS": 0.6, "TOPK": 1, "FRAC": 0.95, "STRICT": True},
    {"LOOK": 10, "CLOSE_POS": 0.7, "TOPK": 2, "FRAC": 0.47, "STRICT": True},
    {"LOOK": 20, "CLOSE_POS": 0.5, "TOPK": 1, "FRAC": 0.95, "STRICT": False},
])

# F4 尾盘新高突破：尾盘创N日新高 + 放量
T["TAIL_NEWHI"] = ("    pass", '''    _sell_all(context)
    scores = {}
    for s in UNIVERSE:
        a = _h(s, N + 1, ["close", "volume"])
        if a is None: continue
        c, v = a[:, 0], a[:, 1]
        hh = c[-N-1:-1].max()
        if c[-1] <= hh: continue
        vr = v[-1] / (v[-N-1:-1].mean() + 1e-9)
        if vr < VMUL: continue
        if STRICT and _limit_flags(s, c)[-1]: continue
        scores[s] = (c[-1] / hh - 1.0) * min(vr, 5.0)
    _buy_targets(context, scores, TOPK, FRAC)''', TAIL_POOL, [
    {"N": 20, "VMUL": 1.5, "TOPK": 1, "FRAC": 0.95, "STRICT": True},
    {"N": 60, "VMUL": 2.0, "TOPK": 2, "FRAC": 0.47, "STRICT": True},
    {"N": 20, "VMUL": 2.0, "TOPK": 1, "FRAC": 0.95, "STRICT": False},
])

# F5 尾盘买入+持有N日（带止损止盈）：不是纯隔日，让利润奔跑
T["TAIL_HOLD"] = ('''    context.tail_day = 0
    context.tail_entry = {}''', '''    context.tail_day += 1
    for s in list(context.portfolio.positions.keys()):
        pos = context.portfolio.positions[s]
        if pos.quantity <= 0 or s not in context.tail_entry: continue
        a = _h(s, 2, ["close"])
        if a is None: continue
        c = a[:, 0]
        chg = c[-1] / pos.avg_price - 1.0
        held = context.tail_day - context.tail_entry[s]
        if chg <= -STOP or chg >= TAKE or held >= HOLD:
            order_target_percent(s, 0.0)
            context.tail_entry.pop(s, None)
    scores = {}
    for s in UNIVERSE:
        a = _h(s, LOOK + 1, ["close", "volume"])
        if a is None: continue
        c, v = a[:, 0], a[:, 1]
        ret = c[-1] / c[-2] - 1.0
        if ret < MIN_RET: continue
        if STRICT and _limit_flags(s, c)[-1]: continue
        vr = v[-1] / (v[-LOOK:-1].mean() + 1e-9)
        if vr < VMUL: continue
        scores[s] = ret * min(vr, 5.0)
    ranked = sorted(scores.items(), key=lambda kv: -kv[1])
    for s, _ in ranked[:TOPK]:
        if context.portfolio.positions[s].quantity > 0: continue
        order_target_percent(s, FRAC)
        context.tail_entry[s] = context.tail_day''', TAIL_POOL, [
    {"LOOK": 10, "MIN_RET": 0.02, "VMUL": 1.3, "TOPK": 1, "FRAC": 0.95,
     "STOP": 0.05, "TAKE": 0.12, "HOLD": 3, "STRICT": True},
    {"LOOK": 20, "MIN_RET": 0.03, "VMUL": 1.5, "TOPK": 1, "FRAC": 0.95,
     "STOP": 0.07, "TAKE": 0.20, "HOLD": 5, "STRICT": True},
    {"LOOK": 5, "MIN_RET": 0.02, "VMUL": 1.2, "TOPK": 2, "FRAC": 0.47,
     "STOP": 0.04, "TAKE": 0.10, "HOLD": 2, "STRICT": False},
])


def wrap(family, universe, params, init_body, body, tag):
    assigns = "\n".join(f"{k} = {v!r}" for k, v in sorted(params.items()))
    return f'''# {tag} | family={family} | 尾盘买入次日卖出策略工厂自动生成
from rqalpha.api import *
{HELPERS}
UNIVERSE = {universe!r}
{assigns}

def init(context):
{init_body}

def handle_bar(context, bar_dict):
{body}
'''


def param_sig(family, universe, params):
    return json.dumps({"f": family, "u": universe, "p": params},
                      sort_keys=True, ensure_ascii=False)


def code_hash(code):
    import hashlib
    return hashlib.sha256(code.encode("utf-8")).hexdigest()


def api_post(path, payload):
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(BASE + path, data=data,
                                 headers={"Content-Type": "application/json"},
                                 method="POST")
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:300]
        raise RuntimeError(f"POST {path} -> HTTP {exc.code}: {detail}")


def load_manifest():
    if MANIFEST.exists():
        return json.loads(MANIFEST.read_text(encoding="utf-8"))
    return {"signatures": [], "hashes": [], "generated": []}


def save_manifest(m):
    MANIFEST.write_text(json.dumps(m, ensure_ascii=False, indent=2),
                        encoding="utf-8")


def jitter_params(family, base, seed):
    import random
    rng = random.Random(seed)
    cycle = {"LOOK", "N", "HOLD"}
    counts = {"TOPK"}
    fracs = {"MIN_RET", "FRAC", "STOP", "TAKE", "CLOSE_POS"}
    mults = {"VMUL"}
    p = {}
    for k, v in base.items():
        if isinstance(v, bool) or isinstance(v, str):
            p[k] = v
        elif isinstance(v, int):
            if k in cycle:
                p[k] = max(2, v + rng.randint(-max(1, v // 4), max(1, v // 4)))
            elif k in counts:
                p[k] = max(1, min(3, v + rng.randint(-1, 1)))
            else:
                p[k] = v
        elif isinstance(v, float):
            if k in fracs:
                p[k] = round(min(0.99, max(0.005, v * (1 + rng.uniform(-0.2, 0.2)))), 4)
            elif k in mults:
                p[k] = round(max(0.5, v * (1 + rng.uniform(-0.2, 0.2))), 3)
            else:
                p[k] = v
        else:
            p[k] = v
    if "STOP" in p and "TAKE" in p and p["TAKE"] <= p["STOP"]:
        p["TAKE"] = round(p["STOP"] * 2 + 0.02, 3)
    if "HOLD" in p:
        p["HOLD"] = max(1, min(8, p["HOLD"]))
    if "TOPK" in p and "FRAC" in p:
        p["FRAC"] = min(p["FRAC"], round(0.95 / p["TOPK"], 4))
    return p


def build_candidates(manifest, date_tag, count=50):
    sigs = set(manifest["signatures"])
    hashes = set(manifest["hashes"])
    out = []
    seen_names = set()

    def add(family, universe, params, init_body, body, idx):
        sig = param_sig(family, universe, params)
        code = wrap(family, universe, params, init_body, body,
                    f"T{date_tag}-{family}-{idx}")
        ch = code_hash(code)
        if sig in sigs or ch in hashes:
            return False
        sigs.add(sig); hashes.add(ch)
        name = f"T{date_tag}-{family}-{idx}"
        while name in seen_names:
            idx += 1
            name = f"T{date_tag}-{family}-{idx}"
        seen_names.add(name)
        out.append({"name": name, "family": family, "params": params,
                    "universe": universe, "code": code,
                    "sig": sig, "hash": ch, "compiled": False})
        return True

    for family, (init_body, body, universe, variants) in T.items():
        for i, params in enumerate(variants, 1):
            add(family, universe, params, init_body, body, i)

    if len(out) < count:
        seed_base = int(date_tag)
        attempt = 0
        while len(out) < count and attempt < 5000:
            for family, (init_body, body, universe, variants) in T.items():
                if len(out) >= count:
                    break
                base = variants[attempt % len(variants)]
                seed = seed_base * 100000 + (hash(family) % 10000) * 100 + attempt
                params = jitter_params(family, base, seed)
                add(family, universe, params, init_body, body, 100 + attempt)
            attempt += 1
    return out


def local_syntax_ok(code):
    import ast
    try:
        ast.parse(code)
        return True, ""
    except SyntaxError as exc:
        return False, f"line {exc.lineno}: {exc.msg}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--count", type=int, default=50)
    ap.add_argument("--date", default=datetime.now().strftime("%Y%m%d"))
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    manifest = load_manifest()
    cands = build_candidates(manifest, args.date, args.count)
    print(f"[tail] 候选策略总数(去重后, 目标{args.count}): {len(cands)}")

    ok = []
    for c in cands:
        good, err = local_syntax_ok(c["code"])
        if not good:
            print(f"[tail] 本地语法失败 {c['name']}: {err}")
            continue
        ok.append(c)
    print(f"[tail] 本地语法通过: {len(ok)}")

    if args.dry_run:
        for c in ok[:args.count]:
            print(f"  {c['name']:38s} {c['family']:14s} "
                  f"{json.dumps(c['params'], ensure_ascii=False)}")
        return 0

    created = []
    for c in ok:
        if len(created) >= args.count:
            break
        try:
            resp = api_post("/api/strategies",
                            {"name": c["name"], "code": c["code"]})
            sid = resp.get("strategy", {}).get("id", "")
            if not sid:
                print(f"[tail] 创建失败 {c['name']}: {resp}")
                continue
            comp = api_post(f"/api/strategies/{sid}/compile", {})
            if not comp.get("ok"):
                print(f"[tail] 编译失败 {c['name']}: {comp.get('diagnostics')}")
                try:
                    urllib.request.urlopen(
                        urllib.request.Request(BASE + f"/api/strategies/{sid}",
                                               method="DELETE"), timeout=20).read()
                except Exception:
                    pass
                continue
            c["id"] = sid
            c["compiled"] = True
            created.append(c)
            print(f"[tail] OK {c['name']} -> {sid}")
        except Exception as exc:  # noqa: BLE001
            print(f"[tail] 异常 {c['name']}: {exc}")

    manifest["signatures"].extend(c["sig"] for c in created)
    manifest["hashes"].extend(c["hash"] for c in created)
    manifest["generated"].extend(
        {k: c[k] for k in ("name", "id", "family", "params", "universe", "hash")}
        for c in created)
    save_manifest(manifest)

    out = ROOT / f"tail_{args.date}.json"
    out.write_text(json.dumps(created, ensure_ascii=False, indent=2),
                   encoding="utf-8")
    print(f"[tail] 完成: 创建并编译通过 {len(created)} 个策略")
    print(f"[tail] 清单: {out}")
    if len(created) < args.count:
        print(f"[tail] 警告: 候选不足，仅 {len(created)}/{args.count}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
