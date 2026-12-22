# -*- coding: utf-8 -*-
"""虚拟撮合引擎（Paper Broker）。

规则（对齐 A 股实物市场 + rqalpha 日线回测语义）：
- 买入数量向下取整到整手（默认 100 股）；卖出按股数精确（清仓时允许零股）
- T+1：当日买入的数量次日才可卖（available 字段，由 engine 每日 roll）
- 佣金：max(成交额 * commission_rate, min_commission)，买卖双向
- 印花税：仅卖出，成交额 * stamp_tax_rate（ETF 为 0，股票默认 0.0005）
- 滑点：买入成交价 = 价格 * (1 + slippage_bp/10000)，卖出反向
- 资金不足时自动缩减到可负担的最大整手数（含费用预留）
- avg_price 为纯价格均值（不含费用）；费用逐笔记录在 trades，
  账户层面盈亏通过现金自然体现

所有方法返回 (trade|None, reject_reason|None)，engine 负责落库。
"""
from __future__ import annotations

import math
import uuid
from dataclasses import dataclass, field


@dataclass
class PaperPosition:
    order_book_id: str
    quantity: int = 0
    available: int = 0        # T+1 可卖数量
    avg_price: float = 0.0

    @property
    def market_value(self) -> float:
        return self.quantity * self._last_price

    _last_price: float = field(default=0.0, repr=False)

    def to_row(self, account_id: str, updated_at: str) -> dict:
        return {
            "account_id": account_id,
            "order_book_id": self.order_book_id,
            "quantity": self.quantity,
            "available": self.available,
            "avg_price": self.avg_price,
            "updated_at": updated_at,
        }


@dataclass
class PaperTrade:
    id: str
    account_id: str
    trade_date: str
    order_book_id: str
    side: str            # buy | sell
    quantity: int
    price: float         # 含滑点的成交价
    amount: float        # quantity * price
    fee: float

    @classmethod
    def new(cls, account_id: str, trade_date: str, obid: str,
            side: str, quantity: int, price: float, fee: float) -> "PaperTrade":
        return cls(
            id=uuid.uuid4().hex,
            account_id=account_id,
            trade_date=trade_date,
            order_book_id=obid,
            side=side,
            quantity=quantity,
            price=price,
            amount=quantity * price,
            fee=fee,
        )


class PaperBroker:
    def __init__(self, *, account_id: str, trade_date: str,
                 cash: float,
                 commission_rate: float = 0.0003,
                 min_commission: float = 5.0,
                 stamp_tax_rate: float = 0.0,
                 slippage_bp: float = 0.0,
                 t_plus_one: bool = True,
                 lot_size: int = 100,
                 positions: dict[str, PaperPosition] | None = None,
                 dry_run: bool = False):
        self.account_id = account_id
        self.trade_date = trade_date
        self.cash = float(cash)
        self.commission_rate = float(commission_rate)
        self.min_commission = float(min_commission)
        self.stamp_tax_rate = float(stamp_tax_rate)
        self.slippage_bp = float(slippage_bp)
        self.t_plus_one = bool(t_plus_one)
        self.lot_size = max(1, int(lot_size or 100))
        self.positions: dict[str, PaperPosition] = positions or {}
        self.trades: list[PaperTrade] = []
        self.rejections: list[tuple[str, str]] = []   # (obid, reason)
        self._prices: dict[str, float] = {}           # 当日估值价（mark_to_market 用）
        self.dry_run = bool(dry_run)                  # 计划 B：干跑重放（抑制状态变更）

    # ---------- 基础 ----------

    def get_position(self, obid: str) -> PaperPosition:
        return self.positions.setdefault(obid, PaperPosition(order_book_id=obid))

    def position_quantity(self, obid: str) -> int:
        pos = self.positions.get(obid)
        return pos.quantity if pos else 0

    def _fee(self, amount: float, side: str) -> float:
        commission = max(amount * self.commission_rate, self.min_commission)
        if side == "sell":
            commission += amount * self.stamp_tax_rate
        # 金额为 0 时不应产生费用
        return commission if amount > 0 else 0.0

    def _fill_price(self, base_price: float, side: str) -> float:
        slip = self.slippage_bp / 10000.0
        if side == "buy":
            return base_price * (1.0 + slip)
        return base_price * (1.0 - slip)

    def _reject(self, obid: str, reason: str):
        self.rejections.append((obid, reason))
        return None, reason

    def roll_trading_day(self) -> None:
        """T+1 交收：新交易日开始时，可卖数量 = 持仓数量。"""
        for pos in self.positions.values():
            pos.available = pos.quantity

    def set_prices(self, prices: dict[str, float]) -> None:
        self._prices = dict(prices or {})

    def market_value(self) -> float:
        total = 0.0
        for pos in self.positions.values():
            price = self._prices.get(pos.order_book_id, pos.avg_price)
            total += pos.quantity * price
        return total

    def total_value(self) -> float:
        return self.cash + self.market_value()

    def snapshot(self) -> dict:
        return {
            "cash": round(self.cash, 2),
            "market_value": round(self.market_value(), 2),
            "total_value": round(self.total_value(), 2),
        }

    # ---------- 撮合原语 ----------

    def _do_buy(self, obid: str, quantity: int, base_price: float) -> tuple[PaperTrade | None, str | None]:
        if quantity <= 0:
            return self._reject(obid, "买入数量 <= 0")
        if base_price is None or not (base_price > 0) or base_price != base_price:
            return self._reject(obid, "无有效价格（停牌或无行情）")
        quantity = (quantity // self.lot_size) * self.lot_size
        if quantity <= 0:
            return self._reject(obid, f"数量不足一手（{self.lot_size} 股）")

        # 资金约束：含费用预留，超限时按整手递减
        fill = self._fill_price(base_price, "buy")
        while quantity > 0:
            amount = quantity * fill
            fee = self._fee(amount, "buy")
            if amount + fee <= self.cash + 1e-6:
                break
            quantity -= self.lot_size
        if quantity <= 0:
            return self._reject(obid, "可用资金不足")

        if self.dry_run:
            # 干跑（崩溃恢复重放）：校验通过但零状态变更——返回合成成交
            # （不进 self.trades，防重复落库；策略侧 order() 返回值形态
            # 与实盘一致，g 状态重建保真）。现金/持仓/流水均不动。
            fill = self._fill_price(base_price, "buy")
            amount = quantity * fill
            fee = self._fee(amount, "buy")
            return (PaperTrade.new(self.account_id, self.trade_date, obid,
                                   "buy", quantity, fill, fee), None)

        amount = quantity * fill
        fee = self._fee(amount, "buy")
        self.cash -= amount + fee

        pos = self.get_position(obid)
        new_qty = pos.quantity + quantity
        pos.avg_price = (pos.avg_price * pos.quantity + fill * quantity) / new_qty
        pos.quantity = new_qty
        if not self.t_plus_one:
            pos.available = new_qty
        # T+1：当日买入部分次日才转入 available（roll_trading_day 处理）

        trade = PaperTrade.new(self.account_id, self.trade_date, obid, "buy", quantity, fill, fee)
        self.trades.append(trade)
        return trade, None

    def _do_sell(self, obid: str, quantity: int, base_price: float) -> tuple[PaperTrade | None, str | None]:
        if quantity <= 0:
            return self._reject(obid, "卖出数量 <= 0")
        if base_price is None or not (base_price > 0) or base_price != base_price:
            return self._reject(obid, "无有效价格（停牌或无行情）")
        pos = self.positions.get(obid)
        if not pos or pos.quantity <= 0:
            return self._reject(obid, "无持仓")
        sell_qty = min(int(quantity), pos.quantity)
        if self.t_plus_one:
            if pos.available <= 0:
                return self._reject(obid, "T+1：当日买入不可卖")
            sell_qty = min(sell_qty, pos.available)
            if sell_qty <= 0:
                return self._reject(obid, "T+1：无可卖数量")
        # 清仓时允许零股；部分卖出保持股数精确（A 股规则：剩余零股需一次性卖出，
        # 简化处理——按比例卖出后若剩余 < lot_size 则一次性清仓）
        remaining = pos.quantity - sell_qty
        if 0 < remaining < self.lot_size:
            sell_qty = pos.quantity
            remaining = 0

        if self.dry_run:
            # 干跑（崩溃恢复重放）：校验通过但零状态变更——返回合成成交
            # （不进 self.trades，防重复落库）。现金/持仓/流水均不动。
            fill = self._fill_price(base_price, "sell")
            amount = sell_qty * fill
            fee = self._fee(amount, "sell")
            return (PaperTrade.new(self.account_id, self.trade_date, obid,
                                   "sell", sell_qty, fill, fee), None)

        fill = self._fill_price(base_price, "sell")
        amount = sell_qty * fill
        fee = self._fee(amount, "sell")
        self.cash += amount - fee

        pos.quantity -= sell_qty
        if self.t_plus_one:
            pos.available -= sell_qty
        else:
            pos.available = pos.quantity
        if pos.quantity <= 0:
            pos.quantity = 0
            pos.available = 0
            pos.avg_price = 0.0
            self.positions.pop(obid, None)

        trade = PaperTrade.new(self.account_id, self.trade_date, obid, "sell", sell_qty, fill, fee)
        self.trades.append(trade)
        return trade, None

    # ---------- rqalpha 兼容下单接口 ----------

    def order_shares(self, obid: str, amount: int, base_price: float):
        """amount > 0 买入 / < 0 卖出（股数）。"""
        if amount >= 0:
            return self._do_buy(obid, int(amount), base_price)
        return self._do_sell(obid, -int(amount), base_price)

    def order_value(self, obid: str, value: float, base_price: float):
        """按金额买入（不含卖出现有持仓语义；rqalpha 中负 value 为卖出）。"""
        if value >= 0:
            if not (base_price and base_price > 0):
                return self._reject(obid, "无有效价格")
            qty = math.floor(value / base_price / self.lot_size) * self.lot_size
            return self._do_buy(obid, qty, base_price)
        return self._do_sell(obid, math.floor(-value / base_price / self.lot_size) * self.lot_size, base_price)

    def order_percent(self, obid: str, percent: float, base_price: float):
        """按总资产百分比买入（增量 = 目标市值 - 当前该标的市值）。"""
        total = self.total_value()
        target = total * percent
        pos = self.positions.get(obid)
        current = pos.quantity * base_price if pos and base_price else 0.0
        delta = target - current
        return self.order_value(obid, delta, base_price)

    def order_target_value(self, obid: str, target_value: float, base_price: float):
        """目标市值（0 = 清仓）。"""
        pos = self.positions.get(obid)
        current = pos.quantity * base_price if pos and base_price else 0.0
        delta = target_value - current
        if target_value <= 0:
            sell_qty = pos.quantity if pos else 0
            if sell_qty <= 0:
                return None, None  # 已经空仓，无需下单（不算拒绝）
            return self._do_sell(obid, sell_qty, base_price)
        return self.order_value(obid, delta, base_price)

    def order_target_percent(self, obid: str, percent: float, base_price: float):
        """目标仓位百分比（0 = 清仓）。"""
        total = self.total_value()
        return self.order_target_value(obid, total * percent, base_price)

    def order_target(self, obid: str, amount: int, base_price: float):
        """目标持仓股数（正=多头，0=清仓，负数不支持——v1 只做多）。"""
        pos = self.positions.get(obid)
        current = pos.quantity if pos else 0
        delta = int(amount) - current
        if amount <= 0:
            if current <= 0:
                return None, None
            return self._do_sell(obid, current, base_price)
        if delta > 0:
            return self._do_buy(obid, delta, base_price)
        return self._do_sell(obid, -delta, base_price)