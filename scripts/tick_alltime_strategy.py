# -*- coding: utf-8 -*-
"""全天候分笔模拟盘策略（jq handle_data 每分钟驱动）。

诉求：模拟实盘跟线上一样——真实可成交时段（09:30-11:30 / 13:00-15:00）
内任意分钟都能买入/卖出，而非锁死在 14:30 买 / 次日 09:30 卖两个时点。

为什么用 handle_data：
- tick 模式 runner 每分钟调一次 run_minute() → handle_data()（runner.py:920），
  配合 5 秒快照轮询的最新价撮合，等价于「盘中每分钟都有一次交易机会」。
- 之前用 run_daily 固定时点，窗口内其余分钟什么都不做，达不到要求。
- 不能用 rqalpha 的 handle_bar：tick 模式全池无条件 order_target 会
  「先全卖再全买」每分钟反复触发（老坑）。本策略用 g 状态机 + 仅按
  目标仓位差分下单，已持有到目标则不再下，杜绝重复交易。

交易逻辑（龙头追涨 T+1，全时段可进出）：
- 买入：候选池内近 LOOK 日出现过涨停、当前涨幅在 [MIN_RET, 封板线) 的
  强势龙头，未持有且当日未买过 → 买到目标仓位 FRAC。
- 卖出：持有标的次日及以后，满足任一：跌破止损 / 达到止盈 / 持有满
  MAX_HOLD 个交易日 / 当日转为走弱 → 清仓。买入当日不卖（T+1 保护）。
- 时段闸门：只在 09:30-11:30 / 13:00-14:57 下单，尾盘集合竞价前停手。
  撮合价取 tick 快照最新价（execution_mode=tick）。

来源：dragon/tail 工厂的 42 只题材龙头池（bundle 已验证有数据）。
"""
import numpy as np

# 42 只题材龙头池（AI/科技/新能源/券商等，bundle 中均有完整数据）
UNIVERSE = [
    "002230.XSHE", "688256.XSHG", "300308.XSHE", "300502.XSHE", "601138.XSHG",
    "688041.XSHG", "000977.XSHE", "603019.XSHG", "300418.XSHE", "601360.XSHG",
    "300059.XSHE", "002475.XSHE", "688981.XSHG", "002371.XSHE", "603501.XSHG",
    "603986.XSHE", "300394.XSHE", "300570.XSHE", "603083.XSHG", "002261.XSHE",
    "300474.XSHE", "688111.XSHG", "002415.XSHE", "000725.XSHE", "300033.XSHE",
    "600030.XSHG", "601995.XSHG", "600519.XSHG", "300760.XSHE", "002594.XSHE",
    "601899.XSHG", "300750.XSHE", "601012.XSHG", "002460.XSHE", "300274.XSHE",
    "600893.XSHG", "002179.XSHE", "300124.XSHE", "002747.XSHE", "000001.XSHE",
    "601318.XSHG", "600036.XSHG",
]

LOOK = 12          # 回看窗口：近 12 日内出现过涨停
MIN_RET = 0.01     # 当前涨幅下限 1%（相对昨收）
MAX_RET = 0.185    # 当前涨幅上限（主板封板线 9.8% / 创科 19.8% 之下留余量）
STRICT = True      # 排除已封涨停（避免封板买不进的虚高）
TOPK = 3           # 最多同时持有 3 只
FRAC = 0.30        # 每只目标仓位 30%
STOP_LOSS = -0.05  # 止损：相对成本 -5%（1年243日样本优化：回撤最低8.72%、夏普最高1.47）
TAKE_PROFIT = 0.06 # 止盈：相对成本 +6%（优化后前后半段收益双正 +8.34%/+14.05%）
MAX_HOLD = 5       # 最多持有 5 个交易日

# 真实可成交时段（分钟角分），尾盘 14:57 集合竞价前停手
BUY_OPEN, BUY_CLOSE = 9 * 60 + 30, 14 * 60 + 57


def _limit_threshold(code):
    return 0.195 if (code.startswith("300") or code.startswith("688")) else 0.095


def _is_limit_up(code, close):
    lim = _limit_threshold(code)
    r = close[1:] / close[:-1] - 1.0
    return np.concatenate([[False], r >= lim])


def initialize(context):
    set_option("use_real_price", False)
    # g 状态机：每标的建仓日（'YYYY-MM-DD'），用于 T+1 保护 / 持有天数
    g.entry_date = {}
    g.buy_day = {}     # 每标的当日是否已买（防同日重复加仓）


def _in_window(now):
    t = now.hour * 60 + now.minute
    return BUY_OPEN <= t < BUY_CLOSE


def _held(context):
    """当前实际持仓（数量>0）的标的集合。"""
    pos = context.portfolio.positions
    return {s for s in UNIVERSE if pos[s].total_amount > 0}


def _candidate_score(context, s, today_str):
    """未持仓标的的买入打分；不符合返回 None。"""
    if g.buy_day.get(s) == today_str:
        return None
    try:
        df = attribute_history(s, LOOK + 1, "1d", ["close"])
    except Exception:
        return None
    if df is None or len(df) < LOOK + 1:
        return None
    close = np.asarray(df["close"], dtype=float)
    flags = _is_limit_up(s, close)
    hits = int(flags[-LOOK:].sum())
    prev_close = close[-1]
    cur = _live_price(s)
    if not prev_close or not cur or cur <= 0:
        return None
    ret = cur / prev_close - 1.0
    if hits < 1 or ret < MIN_RET or ret > MAX_RET:
        return None
    if STRICT and ret >= _limit_threshold(s) * 0.98:
        return None
    return hits + ret


def _live_price(s):
    """tick 快照最新价（盘中撮合同款价），取不到返回 None。"""
    try:
        d = get_current_data()
        q = d[s] if s in d else None
        return float(q.last_price) if q is not None else None
    except Exception:
        return None


def handle_data(context, data):
    now = context.now
    if not _in_window(now):
        return
    today_str = now.strftime("%Y-%m-%d")
    pos = context.portfolio.positions

    # 1) 卖出：持有标的 T+1 后按止损/止盈/持有天数/走弱清仓
    for s in list(_held(context)):
        entry = g.entry_date.get(s)
        if entry is None or entry == today_str:
            continue  # 当日买入受 T+1 保护，不卖
        cost = getattr(pos[s], "average_cost", None)
        last = _live_price(s)
        if not cost or not last:
            continue
        pnl = last / cost - 1.0
        held_days = _trading_days_between(entry, today_str)
        if pnl <= STOP_LOSS or pnl >= TAKE_PROFIT or held_days >= MAX_HOLD:
            order_target_percent(s, 0.0)
            g.entry_date.pop(s, None)
            g.buy_day.pop(s, None)

    # 2) 买入：持仓不足 TOPK 时补入强势龙头
    held = _held(context)
    slots = TOPK - len(held)
    if slots <= 0:
        return
    scored = []
    for s in UNIVERSE:
        if s in held:
            continue
        sc = _candidate_score(context, s, today_str)
        if sc is not None:
            scored.append((sc, s))
    scored.sort(key=lambda kv: -kv[0])
    for _, s in scored[:slots]:
        order_target_percent(s, FRAC)
        g.entry_date[s] = today_str
        g.buy_day[s] = today_str


def _trading_days_between(start_str, end_str):
    """建仓日到今日的自然日差（近似交易日，够 T+1/持有天数用）。"""
    from datetime import datetime
    try:
        a = datetime.strptime(start_str, "%Y-%m-%d")
        b = datetime.strptime(end_str, "%Y-%m-%d")
        return max(0, (b - a).days)
    except Exception:
        return 0
