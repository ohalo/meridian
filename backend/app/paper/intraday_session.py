# -*- coding: utf-8 -*-
"""盘中会话（计划 B）：SimSession 的盘中扩展，日线 SimSession 零改动。

- price_resolver（T4a）：execution_price 先问 resolver——runner 分钟模式注入
  session.latest_minute_close、tick 模式注入快照价函数。
- set_minute_history / history_bars(非'1d')：分钟 K 线历史与切片，输出契约
  与日线一致（单字段 np.array / 多字段 dict-of-array）。
- IntradayBarDict：LazyBarDict（rqalpha_shim.py:163）的分钟版——值仍是
  BarShim（_JQBar 属性适配 / JQPortfolioProxy.positions_value 依赖），
  KeyError 容错契约、keys=跟踪标的（持仓 ∪ 已缓存分钟行情的代码）。
"""
from __future__ import annotations

from datetime import datetime

import numpy as np

from app.paper.rqalpha_shim import BarShim, SimSession

_MINUTE_DT_FMT = "%Y-%m-%d %H:%M:%S"


def _f(value) -> float:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return float("nan")
    return v


class IntradayBarDict:
    """分钟版 bar_dict：bar_dict[obid] → BarShim（当前分钟 bar）。

    契约对齐 LazyBarDict：无数据抛 KeyError（策略 try/except 容错写法）；
    keys/values/items 遍历 tracked_symbols；prev_close = 前一分钟收盘。
    """

    def __init__(self, session: "IntradaySimSession"):
        self._session = session

    def _bar_for(self, obid: str) -> BarShim:
        session = self._session
        bars = session._minute_bars.get(str(obid)) or []
        if not bars:
            raise KeyError(f"{obid} 无分钟行情（未缓存或非交易日）")
        bar = None
        prev_close = 0.0
        if session.current_minute:
            prior = [b for b in bars if b["datetime"] <= session.current_minute]
            if not prior:
                raise KeyError(f"{obid} {session.current_minute} 前无分钟数据")
            bar = prior[-1]
            if len(prior) >= 2:
                prev_close = _f(prior[-2].get("close"))
        else:
            bar = bars[-1]
            if len(bars) >= 2:
                prev_close = _f(bars[-2].get("close"))
        if not bar.get("close") or _f(bar["close"]) != _f(bar["close"]):
            raise KeyError(f"{obid} 当前分钟无有效收盘价")
        dt = datetime.strptime(bar["datetime"], _MINUTE_DT_FMT)
        return BarShim(str(obid), bar, dt,
                       prev_close if prev_close == prev_close else 0.0)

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
        return self._session.tracked_symbols()

    def values(self):
        return [self._bar_for(obid) for obid in self.keys()]

    def items(self):
        return [(obid, self._bar_for(obid)) for obid in self.keys()]

    def __iter__(self):
        return iter(self.keys())

    def __len__(self):
        return len(self._session.tracked_symbols())


class IntradaySimSession(SimSession):
    """盘中模拟会话：分钟历史 + 撮合价 resolver + 当前分钟虚拟时钟。"""

    def __init__(self, *, account: dict, broker, provider,
                 starting_cash: float, price_mode: str = "close",
                 interval_min: int = 1):
        super().__init__(account=account, broker=broker, provider=provider,
                         starting_cash=starting_cash, price_mode=price_mode)
        self.interval_min = int(interval_min)
        self._minute_bars: dict[str, list[dict]] = {}   # obid -> 升序分钟 bar
        self.current_minute: str | None = None          # 'YYYY-MM-DD HH:MM:SS'
        self.bar_dict = IntradayBarDict(self)

    # ---- 数据注入 ----

    def tracked_symbols(self) -> list[str]:
        """bar_dict 跟踪集：已缓存分钟行情的代码 ∪ 当前持仓。"""
        syms = list(self._minute_bars.keys())
        if self.broker is not None:
            for obid in self.broker.positions:
                if obid not in syms:
                    syms.append(obid)
        return syms

    def set_minute_history(self, obid: str, bars: list[dict]) -> None:
        self._minute_bars[str(obid)] = sorted(bars,
                                              key=lambda b: b["datetime"])

    def set_current_minute(self, minute_dt: str) -> None:
        self.current_minute = str(minute_dt)

    # ---- 撮合价：最新分钟收盘 ----

    def latest_minute_close(self, obid: str) -> float | None:
        bars = self._minute_bars.get(str(obid)) or []
        if not bars:
            return None
        value = _f(bars[-1].get("close"))
        return value if value > 0 and value == value else None

    # ---- 历史：非 '1d' 频率全部路由分钟缓存 ----

    def history_bars(self, obid, bar_count, frequency, fields,
                     skip_suspended=True, df=False):
        if str(frequency).lower() != "1d":
            # 盘中仅分钟粒度：'1m'/'5m'/'15m' 等一律按账户 interval_min
            # 的缓存分钟 bar 应答（策略侧频率参数仅作粒度示意）
            return self._minute_history(str(obid), int(bar_count), fields)
        return super().history_bars(obid, bar_count, frequency, fields,
                                    skip_suspended=skip_suspended, df=df)

    def _minute_history(self, obid: str, bar_count: int, fields):
        bars = self._minute_bars.get(obid) or []
        if self.current_minute:
            bars = [b for b in bars if b["datetime"] <= self.current_minute]
        bars = bars[-bar_count:]
        if isinstance(fields, str):
            field = str(fields)
            return np.array([_f(b.get(field)) for b in bars], dtype=float)
        return {str(f): np.array([_f(b.get(f)) for b in bars], dtype=float)
                for f in fields}
