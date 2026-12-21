# -*- coding: utf-8 -*-
"""计划 C T3：engine=rqalpha 原生批跑持仓 recorder 引导段。

批跑直通策略（engine=rqalpha，不经 jq_compat 包装）本身无持仓产物：
wrapper_gen.generate_strategy_py 把 BQ_RECORDER_SNIPPET 追加到直通
strategy.py 尾部——包装模块级 handle_bar，每次调用后把
context.portfolio.positions 快照进 __bq_recorder_rows__，atexit 按 env
BQ_POSITIONS_OUT 写 JSON。批跑 runner 注入该 env 指 job_dir/positions.json
——与 T2 jq 路径「atexit 写执行期 cwd（=job_dir）」同落点，
runner._merge_positions_into_extracted 零改动通吃两条路径。

红线与语义：
- env 未设 → dump 静默跳过（workbench/直跑零影响；workbench 的
  strategy.py 本就不含本段——snippet 只随批跑直通注入）
- 原 handle_bar 返回值透传，其异常原样传播；collect/dump 自身异常一律
  吞掉（recorder 永不改变策略行为与退出码）
- 无 handle_bar（仅 init 型）/ handle_bar 非 callable（用户重名破坏）→
  原样放行
- 稠密语义同 T2：每次 handle_bar 调用记行（批跑 config 频率 1d → 一日
  一次）；零市值残留条目（rqalpha 清仓后保留）跳过，与 T1/T2 对齐
- 行口径 {date, security, market_value, weight}，weight=market_value/
  total_value（total_value<=0 → 0）

只用 stdlib（os/json/atexit）——本段在 rqalpha 子进程内 exec，不得
依赖 app 包可导入。
"""
from __future__ import annotations

BQ_RECORDER_SNIPPET = '''
# ==== Meridian 持仓 recorder（批跑自动注入，勿手改）====
import atexit as _bq_atexit
import json as _bq_json
import os as _bq_os

__bq_recorder_rows__ = []


def _bq_recorder_collect(context):
    portfolio = getattr(context, "portfolio", None)
    positions = getattr(portfolio, "positions", None)
    if not positions:
        return
    try:
        total_value = float(getattr(portfolio, "total_value", 0.0) or 0.0)
    except (TypeError, ValueError):
        total_value = 0.0
    now = getattr(context, "now", None)
    date = now.date().isoformat() if hasattr(now, "date") else str(now)[:10]
    for security, position in list(positions.items()):
        try:
            market_value = float(getattr(position, "market_value", 0.0) or 0.0)
        except (TypeError, ValueError):
            continue
        if market_value <= 0:  # 零仓残留（rqalpha 清仓后保留条目）跳过
            continue
        weight = market_value / total_value if total_value > 0 else 0
        __bq_recorder_rows__.append({
            "date": date,
            "security": str(security),
            "market_value": market_value,
            "weight": weight,
        })


def _bq_recorder_dump():
    out_path = _bq_os.environ.get("BQ_POSITIONS_OUT")
    if not out_path:
        return  # env 门控：未设 → 静默（批跑外零影响），绝不回退 cwd
    try:
        with open(out_path, "w", encoding="utf-8") as _f:
            _bq_json.dump(__bq_recorder_rows__, _f, ensure_ascii=False)
    except Exception:  # noqa: BLE001  写失败不得影响退出码
        pass


_bq_orig_handle_bar = globals().get("handle_bar")
if callable(_bq_orig_handle_bar):
    def _bq_handle_bar(context, *args, **kwargs):
        result = _bq_orig_handle_bar(context, *args, **kwargs)
        try:
            _bq_recorder_collect(context)
        except Exception:  # noqa: BLE001  recorder 故障不触碰策略
            pass
        return result

    globals()["handle_bar"] = _bq_handle_bar

_bq_atexit.register(_bq_recorder_dump)
# ==== Meridian 持仓 recorder end ====
'''
