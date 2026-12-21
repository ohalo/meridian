# -*- coding: utf-8 -*-
"""rqalpha.api 兼容 shim：让现有 rqalpha 格式策略在模拟实盘中零修改运行。

原理：在 exec 策略代码前，把伪造的 `rqalpha` / `rqalpha.api` 模块注入
sys.modules（执行完后恢复原状）。策略文件里的 `from rqalpha.api import *`
因此拿到的是绑定到虚拟账户状态的本地实现，而非真实 rqalpha。

覆盖的 API 子集（现有策略实际使用 + 常用接口）：
  下单: order_shares / order_value / order_percent / order_target /
        order_target_value / order_target_percent
  查询: get_position / get_positions / history_bars('1d') / context / bar_dict
  其它: plot（no-op）/ update_universe（no-op，记录日志）

未覆盖的 rqalpha API（如 schedule、run_in_training、真实撮合回调等）
一旦被策略调用会因 NameError/AttributeError 失败——错误信息会出现在
运行日志（paper_runs.message）中，便于定位。

线程安全：sys.modules 注入是进程级操作，engine 在调用期间持有全局锁
（_SHIM_LOCK），同一时刻只允许一个账户运行策略代码。
"""
from __future__ import annotations

import logging
import sys
import threading
import types
from contextlib import contextmanager
from datetime import datetime, time as dtime

import numpy as np

logger = logging.getLogger(__name__)

# 进程级：保护 sys.modules 注入/恢复与策略执行互斥
_SHIM_LOCK = threading.RLock()

_SHIM_API_NAMES = (
    "order_shares", "order_value", "order_percent", "order_target",
    "order_target_value", "order_target_percent",
    "get_position", "get_positions", "history_bars",
    "plot", "update_universe",
)


# ---------------------------------------------------------------------------
# 对象 shim
# ---------------------------------------------------------------------------

class PositionShim:
    """对齐 rqalpha Position 的常用字段（只做多头）。"""

    def __init__(self, order_book_id: str, quantity: int = 0, available: int = 0,
                 avg_price: float = 0.0, last_price: float = 0.0,
                 prev_close: float = 0.0, closable: bool = True):
        self.order_book_id = order_book_id
        self.direction = "LONG"
        self.quantity = int(quantity)
        self.available = int(available)
        self.avg_price = float(avg_price)
        self.last_price = float(last_price or 0.0)
        self.prev_close = float(prev_close or 0.0)
        self.closable = bool(closable)
        self.today_closable = bool(closable)
        self.transaction_cost = 0.0

    @property
    def market_value(self) -> float:
        price = self.last_price if self.last_price > 0 else self.avg_price
        return self.quantity * price

    @property
    def equity(self) -> float:
        return self.market_value

    @property
    def pnl(self) -> float:
        price = self.last_price if self.last_price > 0 else self.avg_price
        return (price - self.avg_price) * self.quantity

    @property
    def trading_pnl(self) -> float:
        if self.prev_close > 0:
            return (self.last_price - self.prev_close) * self.quantity
        return self.pnl

    @property
    def position_pnl(self) -> float:
        return self.pnl

    def __repr__(self):
        return (f"Position({self.order_book_id}, qty={self.quantity}, "
                f"avg={self.avg_price:.4f})")


class PortfolioShim:
    def __init__(self, session: "SimSession"):
        self._session = session

    @property
    def cash(self) -> float:
        return self._session.broker.cash

    @property
    def total_value(self) -> float:
        return self._session.broker.total_value()

    @property
    def starting_cash(self) -> float:
        return self._session.starting_cash

    @property
    def positions_value(self) -> float:
        return self._session.broker.market_value()

    @property
    def positions(self) -> "PositionsDict":
        broker = self._session.broker
        prices = broker._prices
        out = {}
        for obid, pos in broker.positions.items():
            if pos.quantity <= 0:
                continue
            out[obid] = _make_position_shim(self._session, pos, prices)
        return PositionsDict(out, self._session)


class PositionsDict(dict):
    """rqalpha 兼容：访问未持有代码时返回 quantity=0 的 Position（demo 策略依赖）。"""

    def __init__(self, mapping: dict, session: "SimSession"):
        super().__init__(mapping)
        self._session = session

    def __missing__(self, key):
        return PositionShim(key, 0, 0, 0.0, 0.0, 0.0, True)


class BarShim:
    """对齐 rqalpha Bar 的常用字段（日线）。"""

    __slots__ = ("order_book_id", "datetime", "open", "high", "low", "close",
                 "volume", "total_turnover", "last_traded_price",
                 "limit_up", "limit_down", "prev_close")

    def __init__(self, order_book_id: str, bar: dict, dt: datetime, prev_close: float = 0.0):
        self.order_book_id = order_book_id
        self.datetime = dt
        self.open = bar.get("open")
        self.high = bar.get("high")
        self.low = bar.get("low")
        self.close = bar.get("close")
        self.volume = bar.get("volume")
        self.total_turnover = bar.get("amount")
        self.last_traded_price = self.close
        self.limit_up = None
        self.limit_down = None
        self.prev_close = prev_close

    def __repr__(self):
        return f"Bar({self.order_book_id}, {self.datetime}, close={self.close})"


class LazyBarDict:
    """按需取数：策略访问 bar_dict[obid] 时才拉取该代码当日 bar。

    无数据（停牌/非交易日）时抛 KeyError——与策略中
    `try: bar = bar_dict[obid] except Exception: continue` 的容错写法兼容。
    """

    def __init__(self, session: "SimSession"):
        self._session = session

    def _bar_for(self, obid: str) -> BarShim:
        session = self._session
        bar = session.provider.get_bar(obid, session.trade_date_obj)
        if not bar or not bar.get("close"):
            raise KeyError(f"{obid} 当日无行情（停牌或非交易日）: {session.trade_date}")
        prev_close = 0.0
        hist = session.provider.get_history_bars(obid, session.trade_date_obj, 1, "close")
        if hist:
            prev_close = float(hist[-1]) if hist[-1] == hist[-1] else 0.0
        dt = datetime.combine(session.trade_date_obj,
                              dtime(15, 0) if session.price_mode == "close" else dtime(9, 30))
        return BarShim(obid, bar, dt, prev_close)

    def __getitem__(self, obid: str) -> BarShim:
        return self._bar_for(str(obid))

    def __contains__(self, obid) -> bool:
        try:
            self._bar_for(str(obid))
            return True
        except Exception:
            return False

    def get(self, obid, default=None):
        try:
            return self._bar_for(str(obid))
        except Exception:
            return default

    def keys(self):
        return list(self._session.broker.positions.keys())

    def values(self):
        return [self._bar_for(obid) for obid in self.keys()]

    def items(self):
        return [(obid, self._bar_for(obid)) for obid in self.keys()]

    def __iter__(self):
        return iter(self.keys())

    def __len__(self):
        return len(self._session.broker.positions)


class ContextShim:
    def __init__(self, session: "SimSession"):
        self._session = session
        self.portfolio = PortfolioShim(session)

    @property
    def now(self) -> datetime:
        s = self._session
        hour, minute = (15, 0) if s.price_mode == "close" else (9, 30)
        return datetime.combine(s.trade_date_obj, dtime(hour, minute))

    def __repr__(self):
        return f"Context(now={self.now})"


def _make_position_shim(session: "SimSession", pos, prices: dict) -> PositionShim:
    last_price = float(prices.get(pos.order_book_id) or 0.0)
    closable = (not session.broker.t_plus_one) or pos.available > 0
    return PositionShim(
        pos.order_book_id, pos.quantity, pos.available, pos.avg_price,
        last_price=last_price, prev_close=0.0, closable=closable,
    )


# ---------------------------------------------------------------------------
# 模拟会话：绑定 broker / provider / 当日状态，产出 shim 模块
# ---------------------------------------------------------------------------

class SimSession:
    def __init__(self, *, account: dict, broker, provider,
                 starting_cash: float, price_mode: str = "close",
                 price_resolver=None):
        self.account = account
        self.account_id = account["id"]
        self.broker = broker
        self.provider = provider
        self.starting_cash = float(starting_cash)
        self.price_mode = price_mode
        # ---- 计划 B：盘中撮合价来源（可调用 (obid)->float|None；None=旧行为） ----
        self.price_resolver = price_resolver
        # 计划 B 偏离注记：broker=None 仅在测试构造中出现（真实路径必传 broker），
        # None 时 trade_date/trade_date_obj 置 None、撮合价走 resolver；
        # broker 非 None 时以下行为与原实现逐行一致。
        self.trade_date = broker.trade_date if broker is not None else None  # 'YYYY-MM-DD'
        self.trade_date_obj = (_parse_trade_date(self.trade_date)
                               if self.trade_date else None)
        self.context = ContextShim(self)
        self.bar_dict = LazyBarDict(self)
        self.notes: list[str] = []                   # plot/update_universe 等记录

    # ---- 当日执行价（close 或 open 模式）----

    def execution_price(self, obid: str) -> float | None:
        # ---- 计划 B：盘中价来源优先（分钟收盘/最新快照；None → 日线旧路径） ----
        if self.price_resolver is not None:
            try:
                value = float(self.price_resolver(str(obid)))
            except (TypeError, ValueError):
                value = None
            if value is not None and value > 0 and value == value:
                return value
        bar = self.provider.get_bar(obid, self.trade_date_obj)
        if not bar:
            return None
        price = bar.get("close") if self.price_mode == "close" else bar.get("open")
        if price is None:
            price = bar.get("close")
        try:
            value = float(price)
        except (TypeError, ValueError):
            return None
        return value if value > 0 and value == value else None

    # ---- rqalpha.api 兼容函数（绑定到本会话）----

    def _price_or_reject(self, obid: str):
        price = self.execution_price(obid)
        if price is None:
            reason = "无有效价格（停牌或无行情）"
            self.broker.rejections.append((obid, reason))
            logger.info("paper order rejected %s %s: %s", self.account_id, obid, reason)
        return price

    def order_shares(self, obid, amount):
        price = self._price_or_reject(str(obid))
        if price is None:
            return None
        trade, _ = self.broker.order_shares(str(obid), int(amount), price)
        return trade

    def order_value(self, obid, value):
        price = self._price_or_reject(str(obid))
        if price is None:
            return None
        trade, _ = self.broker.order_value(str(obid), float(value), price)
        return trade

    def order_percent(self, obid, percent):
        price = self._price_or_reject(str(obid))
        if price is None:
            return None
        trade, _ = self.broker.order_percent(str(obid), float(percent), price)
        return trade

    def order_target(self, obid, amount):
        price = self._price_or_reject(str(obid))
        if price is None:
            return None
        trade, _ = self.broker.order_target(str(obid), int(amount), price)
        return trade

    def order_target_value(self, obid, target_value):
        price = self._price_or_reject(str(obid))
        if price is None:
            return None
        trade, _ = self.broker.order_target_value(str(obid), float(target_value), price)
        return trade

    def order_target_percent(self, obid, percent):
        price = self._price_or_reject(str(obid))
        if price is None:
            return None
        trade, _ = self.broker.order_target_percent(str(obid), float(percent), price)
        return trade

    def get_position(self, obid):
        pos = self.broker.positions.get(str(obid))
        if not pos:
            return PositionShim(str(obid), 0, 0, 0.0, 0.0, 0.0, True)
        return _make_position_shim(self, pos, self.broker._prices)

    def get_positions(self):
        out = []
        for obid, pos in self.broker.positions.items():
            if pos.quantity <= 0:
                continue
            out.append(_make_position_shim(self, pos, self.broker._prices))
        return out

    def history_bars(self, obid, bar_count, frequency, fields,
                     skip_suspended=True, df=False):
        if str(frequency) != "1d":
            raise NotImplementedError(
                f"模拟实盘 v1 仅支持日线（frequency='1d'），收到: {frequency}")
        obid = str(obid)
        if isinstance(fields, str):
            return np.array(
                self.provider.get_history_bars(obid, self.trade_date_obj,
                                               int(bar_count), fields),
                dtype=float,
            )
        field_list = [str(f) for f in fields]
        return {
            f: np.array(self.provider.get_history_bars(
                obid, self.trade_date_obj, int(bar_count), f), dtype=float)
            for f in field_list
        }

    def plot(self, *args, **kwargs):
        if args:
            self.notes.append(f"plot({args[0]!r})")

    def update_universe(self, *symbols):
        self.notes.append(f"update_universe({len(symbols)} symbols) — 模拟实盘忽略")


def _parse_trade_date(value: str):
    return datetime.strptime(str(value)[:10], "%Y-%m-%d").date()


# ---------------------------------------------------------------------------
# sys.modules 注入 / 恢复
# ---------------------------------------------------------------------------

@contextmanager
def rqalpha_shim_installed(session: SimSession):
    """把 session 绑定的伪造 rqalpha/rqalpha.api 注入 sys.modules。

    调用方必须持有 _SHIM_LOCK（进程级互斥）。退出时恢复原有模块
    （原本不存在则删除），避免污染进程内其它 rqalpha 使用方。
    """
    saved = {name: sys.modules.get(name) for name in ("rqalpha", "rqalpha.api")}

    rq_mod = types.ModuleType("rqalpha")
    rq_mod.__path__ = []  # 标记为包
    api_mod = types.ModuleType("rqalpha.api")
    api_mod.__all__ = list(_SHIM_API_NAMES)

    for name in _SHIM_API_NAMES:
        setattr(api_mod, name, getattr(session, name))
    rq_mod.api = api_mod

    sys.modules["rqalpha"] = rq_mod
    sys.modules["rqalpha.api"] = api_mod
    try:
        yield api_mod
    finally:
        for name, module in saved.items():
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module