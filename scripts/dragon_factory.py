#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""子午 Meridian 龙头追涨 + T+1 隔日超短策略工厂

与 strategy_factory.py（中长线技术族）完全独立，避免污染主流水线去重清单。

设计原则（重要，勿删）：
- 系统为日线 + 收盘价撮合，无 tick / 涨停价 API（paper shim 的 limit_up=None）。
  因此「追龙头」实现为「尾盘追涨」：收盘时按强度选最强标的，尾盘买入，次日尾盘卖出。
- T+1 天然隔日：handle_bar 开头卖出全部昨日持仓，结尾买入新龙头，1 日轮动。
- history_bars 跨环境兼容：rqalpha 返回结构化数组(.tolist())，paper shim 返回 dict。
- 两种口径：MIN_RET 门槛 + 可选涨停排除（STRICT 参数），便于识别回测虚高。
- 双重去重（参数签名 + 代码哈希）+ 确定性抖动，保证每天可生成不重复策略。

用法：
    python3 dragon_factory.py --dry-run --date 20261222 --count 50
    python3 dragon_factory.py --count 50 --date 20261222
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
MANIFEST = ROOT / "dragon_factory_manifest.json"

# ---------------------------------------------------------------------------
# 标的池（均经探测确认 bundle 中有完整 60 日 bar）
# AI_POOL：AI/科技题材龙头，弹性大，适合追涨
# WIDE_POOL：全题材，含新能源/券商/医药，分散用
# ---------------------------------------------------------------------------
AI_POOL = [
    "002230.XSHE", "688256.XSHG", "300308.XSHE", "300502.XSHE", "601138.XSHG",
    "688041.XSHG", "000977.XSHE", "603019.XSHG", "300418.XSHE", "601360.XSHG",
    "300059.XSHE", "002475.XSHE", "688981.XSHG", "002371.XSHE", "603501.XSHG",
    "603986.XSHG", "300394.XSHE", "300570.XSHE", "603083.XSHG", "002261.XSHE",
    "300474.XSHE", "688111.XSHG", "002415.XSHE", "300033.XSHE", "300750.XSHE",
    "300274.XSHE", "300124.XSHE", "000725.XSHE",
]
WIDE_POOL = AI_POOL + [
    "600519.XSHG", "300760.XSHE", "002594.XSHE", "601899.XSHG", "601012.XSHG",
    "002460.XSHE", "600893.XSHG", "002179.XSHE", "002747.XSHE", "000001.XSHE",
    "601318.XSHG", "600036.XSHG", "600030.XSHG", "601995.XSHG",
]

# ---------------------------------------------------------------------------
# 公共 helper（模块级，handle_bar 只编排）
# ---------------------------------------------------------------------------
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
    """逐日涨停标记：主板 10%(用9.5%阈值)，创业板300/科创688 20%(用19.5%)。"""
    lim = 0.195 if (s.startswith("300") or s.startswith("688")) else 0.095
    if len(c) < 2:
        return np.zeros(len(c), dtype=bool)
    r = c[1:] / c[:-1] - 1.0
    flags = np.zeros(len(c), dtype=bool)
    flags[1:] = r >= lim
    return flags

def _sell_all(context):
    """卖出全部持仓（T+1：均可卖，因为都是昨日或更早买入）。"""
    for s in list(context.portfolio.positions.keys()):
        if context.portfolio.positions[s].quantity > 0:
            order_target_percent(s, 0.0)

def _buy_targets(context, scores, topk, frac):
    """按分数降序取 TOPK 买入。"""
    ranked = sorted(scores.items(), key=lambda kv: -kv[1])
    for s, _ in ranked[:topk]:
        order_target_percent(s, frac)
'''

# ---------------------------------------------------------------------------
# 策略族模板
# 每个族 = (init_body, handle_body, universe, variants)
# 1 日轮动族：开头 _sell_all，结尾买入（隔日超短）
# ---------------------------------------------------------------------------
T = {}

# F1 涨幅追龙：当日涨幅最强 + 中期动量加成
T["CHASE"] = ("    pass", '''    _sell_all(context)
    scores = {}
    for s in UNIVERSE:
        a = _h(s, LOOK + 1, ["close", "volume"])
        if a is None: continue
        c, v = a[:, 0], a[:, 1]
        ret = c[-1] / c[-2] - 1.0
        if ret < MIN_RET: continue
        if STRICT and _limit_flags(s, c)[-1]: continue
        mom = c[-1] / c[-LOOK-1] - 1.0
        scores[s] = ret + 0.3 * mom
    _buy_targets(context, scores, TOPK, FRAC)''', AI_POOL, [
    {"LOOK": 5, "MIN_RET": 0.03, "TOPK": 1, "FRAC": 0.95, "STRICT": True},
    {"LOOK": 10, "MIN_RET": 0.05, "TOPK": 1, "FRAC": 0.95, "STRICT": True},
    {"LOOK": 20, "MIN_RET": 0.03, "TOPK": 2, "FRAC": 0.47, "STRICT": True},
    {"LOOK": 10, "MIN_RET": 0.03, "TOPK": 1, "FRAC": 0.95, "STRICT": False},
])

# F2 涨停接力：近期出现涨停且今日续强
T["LIMITUP"] = ("    pass", '''    _sell_all(context)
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
        v_expand = v[-1] / (v[-LOOK:-1].mean() + 1e-9)
        scores[s] = hits + ret + 0.1 * min(v_expand, 5.0)
    _buy_targets(context, scores, TOPK, FRAC)''', AI_POOL, [
    {"LOOK": 5, "MIN_RET": 0.02, "TOPK": 1, "FRAC": 0.95, "STRICT": True},
    {"LOOK": 10, "MIN_RET": 0.03, "TOPK": 2, "FRAC": 0.47, "STRICT": True},
    {"LOOK": 20, "MIN_RET": 0.02, "TOPK": 1, "FRAC": 0.95, "STRICT": False},
])

# F3 新高放量突破：创 N 日新高 + 量能放大
T["NEW_HIGH"] = ("    pass", '''    _sell_all(context)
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
    _buy_targets(context, scores, TOPK, FRAC)''', WIDE_POOL, [
    {"N": 20, "VMUL": 1.5, "TOPK": 1, "FRAC": 0.95, "STRICT": True},
    {"N": 60, "VMUL": 2.0, "TOPK": 2, "FRAC": 0.47, "STRICT": True},
    {"N": 20, "VMUL": 2.0, "TOPK": 1, "FRAC": 0.95, "STRICT": False},
])

# F4 强势动量隔日：N 日动量最强 + 今日收阳
T["MOM_T1"] = ("    pass", '''    _sell_all(context)
    scores = {}
    for s in UNIVERSE:
        a = _h(s, N + 1, ["close"])
        if a is None: continue
        c = a[:, 0]
        ret = c[-1] / c[-2] - 1.0
        if ret <= 0: continue
        if STRICT and _limit_flags(s, c)[-1]: continue
        mom = c[-1] / c[-N-1] - 1.0
        scores[s] = mom
    _buy_targets(context, scores, TOPK, FRAC)''', AI_POOL, [
    {"N": 5, "TOPK": 1, "FRAC": 0.95, "STRICT": True},
    {"N": 10, "TOPK": 2, "FRAC": 0.47, "STRICT": True},
    {"N": 20, "TOPK": 1, "FRAC": 0.95, "STRICT": False},
])

# F5 放量追涨：放量 + 涨幅双确认
T["VOL_SURGE"] = ("    pass", '''    _sell_all(context)
    scores = {}
    for s in UNIVERSE:
        a = _h(s, N + 1, ["close", "volume"])
        if a is None: continue
        c, v = a[:, 0], a[:, 1]
        ret = c[-1] / c[-2] - 1.0
        if ret < MIN_RET: continue
        if STRICT and _limit_flags(s, c)[-1]: continue
        vr = v[-1] / (v[-N-1:-1].mean() + 1e-9)
        if vr < VMUL: continue
        scores[s] = ret * min(vr, 6.0)
    _buy_targets(context, scores, TOPK, FRAC)''', AI_POOL, [
    {"N": 10, "MIN_RET": 0.02, "VMUL": 1.5, "TOPK": 1, "FRAC": 0.95, "STRICT": True},
    {"N": 20, "MIN_RET": 0.03, "VMUL": 2.0, "TOPK": 2, "FRAC": 0.47, "STRICT": True},
    {"N": 10, "MIN_RET": 0.02, "VMUL": 1.5, "TOPK": 1, "FRAC": 0.95, "STRICT": False},
])

# F6 龙头趋势持有：最多 HOLD 日，带止损/止盈（非严格隔日，让利润奔跑）
T["DRAGON_TREND"] = ('''    context.drag_day = 0
    context.drag_entry = {}''', '''    context.drag_day += 1
    for s in list(context.portfolio.positions.keys()):
        pos = context.portfolio.positions[s]
        if pos.quantity <= 0 or s not in context.drag_entry: continue
        a = _h(s, 2, ["close"])
        if a is None: continue
        c = a[:, 0]
        chg = c[-1] / pos.avg_price - 1.0
        held = context.drag_day - context.drag_entry[s]
        if chg <= -STOP or chg >= TAKE or held >= HOLD:
            order_target_percent(s, 0.0)
            context.drag_entry.pop(s, None)
    scores = {}
    for s in UNIVERSE:
        a = _h(s, LOOK + 1, ["close", "volume"])
        if a is None: continue
        c, v = a[:, 0], a[:, 1]
        ret = c[-1] / c[-2] - 1.0
        if ret < MIN_RET: continue
        if STRICT and _limit_flags(s, c)[-1]: continue
        mom = c[-1] / c[-LOOK-1] - 1.0
        scores[s] = ret + 0.3 * mom
    ranked = sorted(scores.items(), key=lambda kv: -kv[1])
    for s, _ in ranked[:TOPK]:
        if context.portfolio.positions[s].quantity > 0: continue
        order_target_percent(s, FRAC)
        context.drag_entry[s] = context.drag_day''', AI_POOL, [
    {"LOOK": 10, "MIN_RET": 0.03, "TOPK": 1, "FRAC": 0.95,
     "STOP": 0.05, "TAKE": 0.12, "HOLD": 3, "STRICT": True},
    {"LOOK": 20, "MIN_RET": 0.05, "TOPK": 1, "FRAC": 0.95,
     "STOP": 0.07, "TAKE": 0.20, "HOLD": 5, "STRICT": True},
    {"LOOK": 5, "MIN_RET": 0.02, "TOPK": 2, "FRAC": 0.47,
     "STOP": 0.04, "TAKE": 0.10, "HOLD": 3, "STRICT": False},
])


def wrap(family: str, universe: list, params: dict,
         init_body: str, body: str, tag: str) -> str:
    assigns = "\n".join(f"{k} = {v!r}" for k, v in sorted(params.items()))
    return f'''# {tag} | family={family} | 龙头追涨T+1策略工厂自动生成
from rqalpha.api import *
{HELPERS}
UNIVERSE = {universe!r}
{assigns}

def init(context):
{init_body}

def handle_bar(context, bar_dict):
{body}
'''


def param_sig(family: str, universe: list, params: dict) -> str:
    return json.dumps({"f": family, "u": universe, "p": params},
                      sort_keys=True, ensure_ascii=False)


def code_hash(code: str) -> str:
    import hashlib
    return hashlib.sha256(code.encode("utf-8")).hexdigest()


def api_post(path: str, payload: dict) -> dict:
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


def api_get(path: str) -> dict:
    with urllib.request.urlopen(BASE + path, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def load_manifest() -> dict:
    if MANIFEST.exists():
        return json.loads(MANIFEST.read_text(encoding="utf-8"))
    return {"signatures": [], "hashes": [], "generated": []}


def save_manifest(m: dict) -> None:
    MANIFEST.write_text(json.dumps(m, ensure_ascii=False, indent=2),
                        encoding="utf-8")


def jitter_params(family: str, base: dict, seed: int) -> dict:
    """确定性扰动，保持语义合法。"""
    import random
    rng = random.Random(seed)
    cycle = {"LOOK", "N", "HOLD"}
    counts = {"TOPK"}
    fracs = {"MIN_RET", "FRAC", "STOP", "TAKE"}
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
    # 约束
    if "STOP" in p and "TAKE" in p and p["TAKE"] <= p["STOP"]:
        p["TAKE"] = round(p["STOP"] * 2 + 0.02, 3)
    if "HOLD" in p:
        p["HOLD"] = max(1, min(8, p["HOLD"]))
    if "TOPK" in p and "FRAC" in p:
        # 保证总仓位不超过 ~0.95
        p["FRAC"] = min(p["FRAC"], round(0.95 / p["TOPK"], 4))
    return p


def build_candidates(manifest: dict, date_tag: str, count: int = 50) -> list[dict]:
    sigs = set(manifest["signatures"])
    hashes = set(manifest["hashes"])
    out = []
    seen_names = set()

    def add(family, universe, params, init_body, body, idx):
        sig = param_sig(family, universe, params)
        code = wrap(family, universe, params, init_body, body,
                    f"D{date_tag}-{family}-{idx}")
        ch = code_hash(code)
        if sig in sigs or ch in hashes:
            return False
        sigs.add(sig); hashes.add(ch)
        name = f"D{date_tag}-{family}-{idx}"
        while name in seen_names:
            idx += 1
            name = f"D{date_tag}-{family}-{idx}"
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


def local_syntax_ok(code: str) -> tuple[bool, str]:
    import ast
    try:
        ast.parse(code)
        return True, ""
    except SyntaxError as exc:
        return False, f"line {exc.lineno}: {exc.msg}"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--count", type=int, default=50)
    ap.add_argument("--date", default=datetime.now().strftime("%Y%m%d"))
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    manifest = load_manifest()
    cands = build_candidates(manifest, args.date, args.count)
    print(f"[dragon] 候选策略总数(去重后, 目标{args.count}): {len(cands)}")

    ok = []
    for c in cands:
        good, err = local_syntax_ok(c["code"])
        if not good:
            print(f"[dragon] 本地语法失败 {c['name']}: {err}")
            continue
        ok.append(c)
    print(f"[dragon] 本地语法通过: {len(ok)}")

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
                print(f"[dragon] 创建失败 {c['name']}: {resp}")
                continue
            comp = api_post(f"/api/strategies/{sid}/compile", {})
            if not comp.get("ok"):
                print(f"[dragon] 编译失败 {c['name']}: {comp.get('diagnostics')}")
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
            print(f"[dragon] OK {c['name']} -> {sid}")
        except Exception as exc:  # noqa: BLE001
            print(f"[dragon] 异常 {c['name']}: {exc}")

    manifest["signatures"].extend(c["sig"] for c in created)
    manifest["hashes"].extend(c["hash"] for c in created)
    manifest["generated"].extend(
        {k: c[k] for k in ("name", "id", "family", "params", "universe", "hash")}
        for c in created)
    save_manifest(manifest)

    out = ROOT / f"dragon_{args.date}.json"
    out.write_text(json.dumps(created, ensure_ascii=False, indent=2),
                   encoding="utf-8")
    print(f"[dragon] 完成: 创建并编译通过 {len(created)} 个策略")
    print(f"[dragon] 清单: {out}")
    if len(created) < args.count:
        print(f"[dragon] 警告: 候选不足，仅 {len(created)}/{args.count}",
              file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
