#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""子午 Meridian 策略工厂 v1

职责：参数化模板库（20 个策略族 × 参数网格）→ 生成高质量 RQAlpha 策略 →
语义去重（family+params+universe）+ 代码哈希去重 → 本地语法检查 →
通过 Meridian REST API 创建策略并跑编译检查 → 输出清单。

设计要点（踩过的坑，勿删）：
- history_bars 返回 numpy 结构化数组，必须用 .tolist() 转普通数组再 asarray，
  直接 np.asarray(cv, dtype=float) 在 numpy 2.x 下报 TypeError（旧 45 策略全废于此）。
- 所有数据/指标函数抽成模块级 helper，handle_bar 只做编排。
- 参数签名纳入去重，保证"策略不重复"；参数可单改，改完重新生成即可。
- 编译检查通过 ≠ 回测成功；运行期质量在回测流水线里兜底（本脚本只保语法/依赖）。

用法：
    python3 strategy_factory.py --dry-run                 # 只生成+本地语法检查
    python3 strategy_factory.py --count 50 --date 20261222
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import sys
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

BASE = "http://192.168.3.167:8088"
ROOT = Path(__file__).resolve().parent
MANIFEST = ROOT / "strategy_factory_manifest.json"

# ---------------------------------------------------------------------------
# 标的池（均已实测在 bundle 中存在）
# ---------------------------------------------------------------------------
ETF_SINGLE = ["510300.XSHG"]
ETF_MULTI = ["510300.XSHG", "510500.XSHG", "159915.XSHE", "588000.XSHG"]
ETF_GOLD = ["510300.XSHG", "518880.XSHG"]
STK_SINGLE = ["600519.XSHG"]
STK_MULTI = ["600519.XSHG", "000858.XSHE", "601318.XSHG", "600036.XSHG",
             "600900.XSHG", "601899.XSHG", "002594.XSHE", "600276.XSHG",
             "601012.XSHG", "300750.XSHE"]

# ---------------------------------------------------------------------------
# 公共 helper（模块级，handle_bar 只编排）
# ---------------------------------------------------------------------------
HELPERS = '''
import numpy as np

def _h(s, n, fields):
    """跨环境兼容取历史 bar：
    - rqalpha 回测：history_bars 返回结构化数组（带字段名）→ .tolist()
    - paper shim：返回 {field: array} 字典 → column_stack
    两种形态统一输出 (n, len(fields)) 的 float 数组，数据不足返回 None。
    """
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

def _ema(x, n):
    a = 2.0 / (n + 1)
    out = np.empty_like(x, dtype=float)
    out[0] = x[0]
    for i in range(1, len(x)):
        out[i] = a * x[i] + (1 - a) * out[i - 1]
    return out

def _rsi(c, n):
    d = np.diff(c)
    up = np.maximum(d, 0.0); dn = np.maximum(-d, 0.0)
    au = up[-n:].mean(); ad = dn[-n:].mean()
    if ad == 0:
        return 100.0
    return 100.0 - 100.0 / (1.0 + au / ad)
'''

# ---------------------------------------------------------------------------
# 策略族模板：每个 body 是 handle_bar 主体（4 空格缩进），引用注入的参数常量
# ---------------------------------------------------------------------------
T = {}

T["MA_CROSS"] = ('''    for s in UNIVERSE:
        a = _h(s, SLOW + 1, ["close"])
        if a is None: continue
        c = a[:, 0]
        fp, fn = c[-FAST-1:-1].mean(), c[-FAST:].mean()
        sp, sn = c[-SLOW-1:-1].mean(), c[-SLOW:].mean()
        q = context.portfolio.positions[s].quantity
        if q == 0 and fp <= sp and fn > sn:
            order_target_percent(s, FRAC)
        elif q > 0 and fp >= sp and fn <= sn:
            order_target_percent(s, 0.0)''', ETF_SINGLE, [
    {"FAST": 5, "SLOW": 20, "FRAC": 0.95},
    {"FAST": 10, "SLOW": 60, "FRAC": 0.95},
    {"FAST": 20, "SLOW": 120, "FRAC": 0.95},
])

T["EMA_CROSS"] = ('''    for s in UNIVERSE:
        a = _h(s, SLOW + 10, ["close"])
        if a is None: continue
        c = a[:, 0]
        ef, es = _ema(c, FAST), _ema(c, SLOW)
        q = context.portfolio.positions[s].quantity
        if q == 0 and ef[-2] <= es[-2] and ef[-1] > es[-1]:
            order_target_percent(s, FRAC)
        elif q > 0 and ef[-2] >= es[-2] and ef[-1] <= es[-1]:
            order_target_percent(s, 0.0)''', ETF_SINGLE, [
    {"FAST": 5, "SLOW": 20, "FRAC": 0.95},
    {"FAST": 12, "SLOW": 26, "FRAC": 0.95},
    {"FAST": 20, "SLOW": 60, "FRAC": 0.95},
])

T["MOM_ROT"] = ('''    scores = {}
    for s in UNIVERSE:
        a = _h(s, LOOK + 1, ["close"])
        if a is None: continue
        c = a[:, 0]
        scores[s] = c[-1] / c[-LOOK-1] - 1.0
    ranked = sorted(scores.items(), key=lambda kv: -kv[1])
    targets = [s for s, _ in ranked[:TOPK]]
    for s in list(context.portfolio.positions.keys()):
        if s not in targets and context.portfolio.positions[s].quantity > 0:
            order_target_percent(s, 0.0)
    if targets:
        w = 1.0 / len(targets)
        for s in targets:
            order_target_percent(s, w)''', ETF_MULTI, [
    {"LOOK": 10, "TOPK": 2},
    {"LOOK": 20, "TOPK": 2},
    {"LOOK": 60, "TOPK": 2},
])

T["MACD"] = ('''    for s in UNIVERSE:
        a = _h(s, SLOW + SIG + 20, ["close"])
        if a is None: continue
        c = a[:, 0]
        dif = _ema(c, FAST) - _ema(c, SLOW)
        dea = _ema(dif, SIG)
        q = context.portfolio.positions[s].quantity
        if q == 0 and dif[-2] <= dea[-2] and dif[-1] > dea[-1]:
            order_target_percent(s, FRAC)
        elif q > 0 and dif[-2] >= dea[-2] and dif[-1] <= dea[-1]:
            order_target_percent(s, 0.0)''', ETF_SINGLE, [
    {"FAST": 12, "SLOW": 26, "SIG": 9, "FRAC": 0.95},
    {"FAST": 5, "SLOW": 35, "SIG": 5, "FRAC": 0.95},
    {"FAST": 8, "SLOW": 21, "SIG": 5, "FRAC": 0.95},
])

T["RSI"] = ('''    for s in UNIVERSE:
        a = _h(s, N + 1, ["close"])
        if a is None: continue
        r = _rsi(a[:, 0], N)
        q = context.portfolio.positions[s].quantity
        if q == 0 and r < LOW:
            order_target_percent(s, FRAC)
        elif q > 0 and r > HIGH:
            order_target_percent(s, 0.0)''', STK_SINGLE, [
    {"N": 3, "LOW": 30, "HIGH": 70, "FRAC": 0.095},
    {"N": 6, "LOW": 25, "HIGH": 75, "FRAC": 0.095},
    {"N": 14, "LOW": 30, "HIGH": 70, "FRAC": 0.095},
])

T["BOLL"] = ('''    for s in UNIVERSE:
        a = _h(s, N, ["close"])
        if a is None: continue
        c = a[:, 0]
        mid = c[-N:].mean(); sd = c[-N:].std()
        dn = mid - K * sd
        q = context.portfolio.positions[s].quantity
        if q == 0 and c[-1] < dn:
            order_target_percent(s, FRAC)
        elif q > 0 and c[-1] > mid:
            order_target_percent(s, 0.0)''', ETF_SINGLE, [
    {"N": 20, "K": 2.0, "FRAC": 0.95},
    {"N": 60, "K": 2.5, "FRAC": 0.95},
    {"N": 20, "K": 2.5, "FRAC": 0.95},
])

T["DONCH"] = ('''    for s in UNIVERSE:
        a = _h(s, ENTRY, ["close"])
        if a is None: continue
        c = a[:, 0]
        q = context.portfolio.positions[s].quantity
        if q == 0 and c[-1] >= c[-ENTRY:-1].max():
            order_target_percent(s, FRAC)
        elif q > 0:
            b = _h(s, EXIT, ["close"])
            if b is not None and b[:, 0][-1] <= b[:, 0][-EXIT:-1].min():
                order_target_percent(s, 0.0)''', STK_SINGLE, [
    {"ENTRY": 20, "EXIT": 10, "FRAC": 0.095},
    {"ENTRY": 55, "EXIT": 20, "FRAC": 0.095},
    {"ENTRY": 10, "EXIT": 5, "FRAC": 0.095},
])

T["ATR_CH"] = ('''    for s in UNIVERSE:
        a = _h(s, N + 1, ["close", "high", "low"])
        if a is None: continue
        c, hi, lo = a[:, 0], a[:, 1], a[:, 2]
        tr = np.maximum(hi - lo, np.maximum(np.abs(hi - c), np.abs(lo - c)))
        atr = tr[-N:].mean(); mid = c[-N:].mean()
        q = context.portfolio.positions[s].quantity
        if q == 0 and c[-1] > mid + K * atr:
            order_target_percent(s, FRAC)
        elif q > 0 and c[-1] < mid - K * atr:
            order_target_percent(s, 0.0)''', STK_SINGLE, [
    {"N": 20, "K": 2.0, "FRAC": 0.095},
    {"N": 60, "K": 3.0, "FRAC": 0.095},
    {"N": 20, "K": 3.0, "FRAC": 0.095},
])

T["MEAN_REV"] = ('''    for s in UNIVERSE:
        a = _h(s, N, ["close"])
        if a is None: continue
        c = a[:, 0]
        mid = c[-N:].mean(); sd = c[-N:].std()
        z = (c[-1] - mid) / sd if sd > 0 else 0.0
        q = context.portfolio.positions[s].quantity
        if q == 0 and z < -K:
            order_target_percent(s, FRAC)
        elif q > 0 and z > 0:
            order_target_percent(s, 0.0)''', STK_SINGLE, [
    {"N": 5, "K": 1.5, "FRAC": 0.095},
    {"N": 20, "K": 2.0, "FRAC": 0.095},
    {"N": 10, "K": 1.8, "FRAC": 0.095},
])

T["BREAK_VOL"] = ('''    for s in UNIVERSE:
        a = _h(s, N + 1, ["close", "volume"])
        if a is None: continue
        c, v = a[:, 0], a[:, 1]
        q = context.portfolio.positions[s].quantity
        if q == 0 and c[-1] >= c[-N-1:-1].max() and v[-1] > v[-N-1:-1].mean() * VMUL:
            order_target_percent(s, FRAC)
        elif q > 0 and c[-1] < c[-EXIT:].mean():
            order_target_percent(s, 0.0)''', STK_MULTI, [
    {"N": 20, "VMUL": 1.5, "EXIT": 10, "FRAC": 0.095},
    {"N": 60, "VMUL": 2.0, "EXIT": 20, "FRAC": 0.095},
    {"N": 20, "VMUL": 2.0, "EXIT": 5, "FRAC": 0.095},
])

T["TRAIL_STOP"] = ('''    for s in UNIVERSE:
        a = _h(s, LOOK + 1, ["close"])
        if a is None: continue
        c = a[:, 0]
        q = context.portfolio.positions[s].quantity
        if q == 0:
            if c[-1] > c[-LOOK-1:-1].mean() * (1 + TRIG):
                order_target_percent(s, FRAC)
        else:
            cost = context.portfolio.positions[s].avg_price
            if c[-1] < cost * (1 - STOP) or c[-1] < c[-EXIT:].mean():
                order_target_percent(s, 0.0)''', STK_SINGLE, [
    {"LOOK": 20, "TRIG": 0.02, "STOP": 0.08, "EXIT": 10, "FRAC": 0.095},
    {"LOOK": 60, "TRIG": 0.03, "STOP": 0.15, "EXIT": 20, "FRAC": 0.095},
    {"LOOK": 20, "TRIG": 0.01, "STOP": 0.12, "EXIT": 5, "FRAC": 0.095},
])

T["LOW_VOL"] = ('''    scores = {}
    for s in UNIVERSE:
        a = _h(s, N + 1, ["close"])
        if a is None: continue
        c = a[:, 0]
        ret = c[1:] / c[:-1] - 1.0
        scores[s] = ret[-N:].std()
    ranked = sorted(scores.items(), key=lambda kv: kv[1])
    targets = [s for s, _ in ranked[:TOPK]]
    for s in list(context.portfolio.positions.keys()):
        if s not in targets and context.portfolio.positions[s].quantity > 0:
            order_target_percent(s, 0.0)
    if targets:
        w = 1.0 / len(targets)
        for s in targets:
            order_target_percent(s, w)''', ETF_MULTI, [
    {"N": 20, "TOPK": 2},
    {"N": 60, "TOPK": 2},
    {"N": 20, "TOPK": 3},
])

T["GOLD_DEF"] = ('''    risk = False
    a = _h(UNIVERSE[0], N + 1, ["close"])
    if a is not None:
        c = a[:, 0]
        risk = c[-1] < c[-N:].mean()
    target = GOLD if risk else EQUITY
    for s in list(context.portfolio.positions.keys()):
        if s != target and context.portfolio.positions[s].quantity > 0:
            order_target_percent(s, 0.0)
    order_target_percent(target, 1.0)''', ETF_GOLD, [
    {"N": 20, "GOLD": "518880.XSHG", "EQUITY": "510300.XSHG"},
    {"N": 40, "GOLD": "518880.XSHG", "EQUITY": "510300.XSHG"},
    {"N": 60, "GOLD": "518880.XSHG", "EQUITY": "510300.XSHG"},
])

T["DUAL_MOM"] = ('''    for s in UNIVERSE:
        a = _h(s, LONG + 1, ["close"])
        if a is None: continue
        c = a[:, 0]
        rl = c[-1] / c[-LONG-1] - 1.0
        rs = c[-1] / c[-SHORT-1] - 1.0
        q = context.portfolio.positions[s].quantity
        if q == 0 and rl > 0 and rs > 0:
            order_target_percent(s, FRAC)
        elif q > 0 and (rl < 0 or rs < 0):
            order_target_percent(s, 0.0)''', STK_MULTI, [
    {"LONG": 60, "SHORT": 20, "FRAC": 0.095},
    {"LONG": 120, "SHORT": 40, "FRAC": 0.095},
    {"LONG": 20, "SHORT": 5, "FRAC": 0.095},
])

T["KDJ"] = ('''    for s in UNIVERSE:
        a = _h(s, N, ["close", "high", "low"])
        if a is None: continue
        c, hi, lo = a[:, 0], a[:, 1], a[:, 2]
        ln = lo[-N:].min(); hn = hi[-N:].max()
        rsv = (c[-1] - ln) / (hn - ln) if hn > ln else 0.5
        q = context.portfolio.positions[s].quantity
        if q == 0 and rsv < LOW:
            order_target_percent(s, FRAC)
        elif q > 0 and rsv > HIGH:
            order_target_percent(s, 0.0)''', STK_SINGLE, [
    {"N": 9, "LOW": 0.2, "HIGH": 0.8, "FRAC": 0.095},
    {"N": 14, "LOW": 0.2, "HIGH": 0.8, "FRAC": 0.095},
    {"N": 20, "LOW": 0.15, "HIGH": 0.85, "FRAC": 0.095},
])

T["CCI"] = ('''    for s in UNIVERSE:
        a = _h(s, N, ["close", "high", "low"])
        if a is None: continue
        c, hi, lo = a[:, 0], a[:, 1], a[:, 2]
        tp = (hi + lo + c) / 3.0
        ma = tp[-N:].mean(); md = np.abs(tp[-N:] - ma).mean()
        cci = (tp[-1] - ma) / (0.015 * md) if md > 0 else 0.0
        q = context.portfolio.positions[s].quantity
        if q == 0 and cci < -LEVEL:
            order_target_percent(s, FRAC)
        elif q > 0 and cci > LEVEL:
            order_target_percent(s, 0.0)''', STK_SINGLE, [
    {"N": 14, "LEVEL": 100, "FRAC": 0.095},
    {"N": 20, "LEVEL": 200, "FRAC": 0.095},
    {"N": 30, "LEVEL": 100, "FRAC": 0.095},
])

T["MA_SLOPE"] = ('''    for s in UNIVERSE:
        a = _h(s, 2 * N + 1, ["close", "volume"])
        if a is None: continue
        c, v = a[:, 0], a[:, 1]
        slope = c[-N:].mean() / c[-2*N:-N].mean() - 1.0
        q = context.portfolio.positions[s].quantity
        if q == 0 and slope > TH and v[-1] > v[-N:].mean():
            order_target_percent(s, FRAC)
        elif q > 0 and slope < 0:
            order_target_percent(s, 0.0)''', ETF_SINGLE, [
    {"N": 10, "TH": 0.02, "FRAC": 0.95},
    {"N": 20, "TH": 0.05, "FRAC": 0.95},
    {"N": 40, "TH": 0.03, "FRAC": 0.95},
])

T["VOL_TARGET"] = ('''    for s in UNIVERSE:
        a = _h(s, N + 1, ["close"])
        if a is None: continue
        c = a[:, 0]
        ret = c[1:] / c[:-1] - 1.0
        vol = ret[-N:].std()
        w = min(MAXW, TARGET / vol) if vol > 0 else MAXW
        q = context.portfolio.positions[s].quantity
        if q == 0 and c[-1] > c[-N:].mean():
            order_target_percent(s, w)
        elif q > 0 and c[-1] < c[-N:].mean():
            order_target_percent(s, 0.0)''', ETF_MULTI, [
    {"N": 20, "TARGET": 0.15, "MAXW": 0.8},
    {"N": 60, "TARGET": 0.25, "MAXW": 0.8},
    {"N": 40, "TARGET": 0.20, "MAXW": 0.9},
])


def wrap(family: str, universe: list, params: dict, body: str, tag: str) -> str:
    assigns = "\n".join(f"{k} = {v!r}" for k, v in sorted(params.items()))
    return f'''# {tag} | family={family} | 策略工厂自动生成
from rqalpha.api import *
{HELPERS}
UNIVERSE = {universe!r}
{assigns}

def init(context):
    pass

def handle_bar(context, bar_dict):
{body}
'''


def param_sig(family: str, universe: list, params: dict) -> str:
    return json.dumps({"f": family, "u": universe, "p": params},
                      sort_keys=True, ensure_ascii=False)


def code_hash(code: str) -> str:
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
    """基于基础参数做确定性扰动，生成同族新变体（保证每天有足够不重复候选）。

    扰动规则（保持语义合法）：
    - 周期类整数（FAST/SLOW/N/LOOK/ENTRY/EXIT/LONG/SHORT/TH周期等）: ±25%，最小 2
    - 仓位类小数（FRAC/LOW/HIGH/TRIG/STOP/TH/TARGET/MAXW）: ±15%，钳制到合理区间
    - 倍数类（K/VMUL/LEVEL）: ±20%
    - 字符串（GOLD/EQUITY）: 原样保留
    约束：FAST<SLOW, SHORT<LONG, ENTRY>EXIT, LOOK>EXIT, LOW<HIGH。
    """
    import random
    rng = random.Random(seed)
    cycle_keys = {"FAST", "SLOW", "N", "LOOK", "ENTRY", "EXIT", "LONG", "SHORT"}
    frac_keys = {"FRAC", "LOW", "HIGH", "TRIG", "STOP", "TH", "TARGET", "MAXW"}
    mult_keys = {"K", "VMUL", "LEVEL"}
    p = {}
    for k, v in base.items():
        if isinstance(v, bool) or isinstance(v, str):
            p[k] = v
        elif isinstance(v, int):
            if k in cycle_keys:
                delta = rng.randint(-max(1, v // 4), max(1, v // 4))
                p[k] = max(2, v + delta)
            else:
                p[k] = v
        elif isinstance(v, float):
            if k in frac_keys:
                factor = 1 + rng.uniform(-0.15, 0.15)
                p[k] = round(min(0.99, max(0.01, v * factor)), 4)
            elif k in mult_keys:
                factor = 1 + rng.uniform(-0.20, 0.20)
                p[k] = round(max(0.1, v * factor), 3)
            else:
                p[k] = v
        else:
            p[k] = v
    # 约束钳制
    if "FAST" in p and "SLOW" in p and p["FAST"] >= p["SLOW"]:
        p["SLOW"] = p["FAST"] + rng.randint(5, 40)
    if "SHORT" in p and "LONG" in p and p["SHORT"] >= p["LONG"]:
        p["LONG"] = p["SHORT"] + rng.randint(10, 60)
    if "ENTRY" in p and "EXIT" in p and p["ENTRY"] <= p["EXIT"]:
        p["ENTRY"] = p["EXIT"] + rng.randint(5, 30)
    if "LOOK" in p and "EXIT" in p and p["LOOK"] <= p["EXIT"]:
        p["LOOK"] = p["EXIT"] + rng.randint(5, 40)
    if "LOW" in p and "HIGH" in p and p["LOW"] >= p["HIGH"]:
        p["HIGH"] = min(0.99, p["LOW"] + 0.2)
    return p


def build_candidates(manifest: dict, date_tag: str, count: int = 50) -> list[dict]:
    sigs = set(manifest["signatures"])
    hashes = set(manifest["hashes"])
    out = []
    seen_names = set()

    def add(family, universe, params, body, idx):
        sig = param_sig(family, universe, params)
        code = wrap(family, universe, params, body, f"{date_tag}-{family}-{idx}")
        ch = code_hash(code)
        if sig in sigs or ch in hashes:
            return False
        sigs.add(sig); hashes.add(ch)
        name = f"G{date_tag}-{family}-{idx}"
        while name in seen_names:
            idx += 1
            name = f"G{date_tag}-{family}-{idx}"
        seen_names.add(name)
        out.append({"name": name, "family": family, "params": params,
                    "universe": universe, "code": code,
                    "sig": sig, "hash": ch, "compiled": False})
        return True

    # 第一轮：固定参数变体
    for family, (body, universe, variants) in T.items():
        for i, params in enumerate(variants, 1):
            add(family, universe, params, body, i)

    # 第二轮：若不足 count，用确定性扰动补足（种子=日期+族+attempt）
    if len(out) < count:
        seed_base = int(date_tag)
        attempt = 0
        while len(out) < count and attempt < 5000:
            for family, (body, universe, variants) in T.items():
                if len(out) >= count:
                    break
                base = variants[attempt % len(variants)]
                seed = seed_base * 100000 + hash(family) % 10000 * 100 + attempt
                params = jitter_params(family, base, seed)
                add(family, universe, params, body, 100 + attempt)
            attempt += 1
    return out


def local_syntax_ok(code: str) -> tuple[bool, str]:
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
    print(f"[factory] 候选策略总数(去重后, 目标{args.count}): {len(cands)}")

    ok_cands = []
    for c in cands:
        good, err = local_syntax_ok(c["code"])
        if not good:
            print(f"[factory] 本地语法失败 {c['name']}: {err}")
            continue
        ok_cands.append(c)
    print(f"[factory] 本地语法通过: {len(ok_cands)}")

    if args.dry_run:
        for c in ok_cands[: args.count]:
            print(f"  {c['name']:34s} {c['family']:12s} "
                  f"params={json.dumps(c['params'], ensure_ascii=False)}")
        return 0

    created = []
    for c in ok_cands:
        if len(created) >= args.count:
            break
        try:
            resp = api_post("/api/strategies",
                            {"name": c["name"], "code": c["code"]})
            sid = resp.get("strategy", {}).get("id", "")
            if not sid:
                print(f"[factory] 创建失败 {c['name']}: {resp}")
                continue
            comp = api_post(f"/api/strategies/{sid}/compile", {})
            if not comp.get("ok"):
                print(f"[factory] 编译失败 {c['name']}: "
                      f"{comp.get('diagnostics')}")
                # 编译失败不留脏策略
                try:
                    urllib.request.urlopen(
                        urllib.request.Request(
                            BASE + f"/api/strategies/{sid}", method="DELETE"),
                        timeout=20).read()
                except Exception:
                    pass
                continue
            c["id"] = sid
            c["compiled"] = True
            created.append(c)
            print(f"[factory] OK {c['name']} -> {sid}")
        except Exception as exc:  # noqa: BLE001
            print(f"[factory] 异常 {c['name']}: {exc}")

    manifest["signatures"].extend(c["sig"] for c in created)
    manifest["hashes"].extend(c["hash"] for c in created)
    manifest["generated"].extend(
        {k: c[k] for k in ("name", "id", "family", "params", "universe", "hash")}
        for c in created)
    save_manifest(manifest)

    out = ROOT / f"generated_{args.date}.json"
    out.write_text(json.dumps(created, ensure_ascii=False, indent=2),
                   encoding="utf-8")
    print(f"[factory] 完成: 创建并编译通过 {len(created)} 个策略")
    print(f"[factory] 清单: {out}")
    if len(created) < args.count:
        print(f"[factory] 警告: 候选不足，仅 {len(created)}/{args.count}",
              file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
