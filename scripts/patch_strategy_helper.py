#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""批量替换已生成策略的 _h helper 为跨环境兼容版。

背景：初版 _h 只处理 rqalpha 回测的结构化数组，未兼容 paper shim 的
{field: array} 字典返回，导致模拟盘几乎不下单（回测 +25% / 模拟 -2.9%）。
本脚本只替换 _h 函数体，不动参数与信号逻辑，保持策略身份/去重签名不变。

用法：python3 patch_strategy_helper.py --date 20261222
"""
from __future__ import annotations

import argparse
import json
import re
import urllib.request
from pathlib import Path

BASE = "http://192.168.3.167:8088"
ROOT = Path(__file__).resolve().parent

NEW_H = '''def _h(s, n, fields):
    """跨环境兼容取历史 bar：rqalpha 结构化数组 / paper shim 字典。"""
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
    return arr'''

# 匹配从 def _h 到下一个 def 之前的整段
H_PATTERN = re.compile(r"def _h\(s, n, fields\):.*?(?=\ndef _ema)", re.DOTALL)


def api_post(path: str, payload: dict) -> dict:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(BASE + path, data=data,
                                 headers={"Content-Type": "application/json"},
                                 method="POST")
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def api_get(path: str) -> dict:
    with urllib.request.urlopen(BASE + path, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default="20261222")
    args = ap.parse_args()

    manifest = ROOT / f"generated_{args.date}.json"
    items = json.loads(manifest.read_text(encoding="utf-8"))
    patched = 0
    skipped = 0
    for it in items:
        sid = it["id"]
        detail = api_get(f"/api/strategies/{sid}")
        code = detail.get("strategy", {}).get("code", "")
        new_code, n = H_PATTERN.subn(NEW_H, code)
        if n == 0:
            print(f"[patch] 未找到 _h: {it['name']}")
            skipped += 1
            continue
        resp = api_post(f"/api/strategies/{sid}/code", {"code": new_code})
        if not resp.get("ok"):
            print(f"[patch] 保存失败 {it['name']}: {resp}")
            skipped += 1
            continue
        patched += 1
        print(f"[patch] OK {it['name']}")
    print(f"[patch] 完成: 更新 {patched} / 跳过 {skipped}")
    return 0 if skipped == 0 else 2


if __name__ == "__main__":
    raise SystemExit(main())
