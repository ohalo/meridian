# -*- coding: utf-8 -*-
"""尾盘打板分笔策略（jq 格式 + run_daily 精确派发，供 tick 模拟盘）。

时点语义（真分笔模拟）：
- 14:30  尾盘选股买入：近 LOOK 日出现过涨停、今日续涨但未封板的题材龙头；
          按 tick 快照最新价撮合（execution_mode=tick）。
- 09:30  次日开盘卖出全部持仓（T+1 由 broker 保证隔日可卖）。

为什么用 jq 格式：rqalpha 的 handle_bar 在 tick 模式下每分钟调用一次，
会导致「先全卖再全买」反复触发；jq 的 run_daily(time=...) 是定时精确派发，
14:30 只买一次、次日 9:30 只卖一次，才是真正的尾盘战法。

来源：dragon/tail 工厂的 42 只题材龙头池（bundle 已验证有数据）。
"""
import numpy as np

# 42 只题材龙头池（AI/科技/新能源/券商等，bundle 中均有完整数据）
UNIVERSE = [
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

LOOK = 12          # 回看窗口：近 12 日内出现过涨停
MIN_RET = 0.01     # 今日最低涨幅 1%
STRICT = True      # 排除当日已封涨停（避免涨停板买不进的虚高）
TOPK = 2           # 每日最多买 2 只
FRAC = 0.45        # 每只目标仓位 45%


def _is_limit_up(code, close):
    """主板 10%(阈0.095)，创业板300/科创688 20%(阈0.195)。"""
    lim = 0.195 if (code.startswith("300") or code.startswith("688")) else 0.095
    r = close[1:] / close[:-1] - 1.0
    return np.concatenate([[False], r >= lim])


def initialize(context):
    set_option("use_real_price", False)
    run_daily(buy_at_1430, time="14:30")
    run_daily(sell_at_open, time="09:30")


def buy_at_1430(context):
    """尾盘：选龙头强势股，按 tick 快照价买入。"""
    scores = {}
    for s in UNIVERSE:
        try:
            df = attribute_history(s, LOOK + 1, "1d", ["close"])
        except Exception:
            continue
        if df is None or len(df) < LOOK + 1:
            continue
        close = np.asarray(df["close"], dtype=float)
        flags = _is_limit_up(s, close)
        hits = int(flags[-LOOK:].sum())
        ret = close[-1] / close[-2] - 1.0
        if hits < 1 or ret < MIN_RET:
            continue
        if STRICT and flags[-1]:
            continue
        scores[s] = hits + ret
    ranked = sorted(scores.items(), key=lambda kv: -kv[1])
    for s, _ in ranked[:TOPK]:
        order_target_percent(s, FRAC)


def sell_at_open(context):
    """次日开盘：卖出全部持仓（T+1 broker 保证隔日可卖）。"""
    for s in UNIVERSE:
        order_target_percent(s, 0.0)
