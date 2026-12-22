# -*- coding: utf-8 -*-
"""聚宽 Position 属性补齐测试：sellable_amount / acc_avg_cost / init_time。

语料考证：
- sellable_amount：T+1 可卖数量（`>0`/`==0` 做卖出闸门），与 closeable_amount
  同语义（CAPM 策略实跑 2026-01-19 在此崩溃）；
- init_time：建仓时间 datetime（`.date()` 取买入日期、
  `(current_dt - init_time).days` 算持仓天数、transform_date(...,'str')）；
- acc_avg_cost：累计持仓成本（作 boughtcost 阈值）——本地以 avg_cost 别名
  实现（「清仓再建仓」模式下两者等价；已实现盈亏摊薄差异见 docstring）。
"""
import sys
import unittest
from datetime import datetime as _datetime
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.batch import jq_compat  # noqa: E402

NOW = _datetime(2026, 11, 4, 15, 0)


def _pos(obid="600000.XSHG", quantity=100, avg_price=12.5, old=None,
         closable=None):
    return SimpleNamespace(
        order_book_id=obid, quantity=quantity, avg_price=avg_price,
        last_price=13.0, market_value=quantity * 13.0,
        _old_quantity=old,
        closable=closable if closable is not None else quantity)


def _runtime(positions=None):
    rt = jq_compat.JQRuntime("pass")
    rt._context = SimpleNamespace(
        now=NOW, portfolio=SimpleNamespace(positions=positions or {}))
    return rt


class SellableAmountTestCase(unittest.TestCase):
    def test_sellable_amount_matches_closeable_t1(self):
        # T+1：昨日存量 60 → 可卖 60（与 closeable_amount 一致）
        ad = jq_compat.JQPositionAdapter(_pos(quantity=100, old=60))
        self.assertEqual(ad.sellable_amount, 60)
        self.assertEqual(ad.sellable_amount, ad.closeable_amount)

    def test_sellable_amount_full_when_no_restriction(self):
        ad = jq_compat.JQPositionAdapter(_pos(quantity=100, old=None))
        self.assertEqual(ad.sellable_amount, 100)


class AccAvgCostTestCase(unittest.TestCase):
    def test_acc_avg_cost_aliases_avg_cost(self):
        ad = jq_compat.JQPositionAdapter(_pos(avg_price=12.5))
        self.assertEqual(ad.acc_avg_cost, 12.5)
        self.assertEqual(ad.acc_avg_cost, ad.avg_cost)

    def test_last_sale_price_alias(self):
        # CAPM 策略 positions[x].last_sale_price = 最新成交价 → last_price
        ad = jq_compat.JQPositionAdapter(_pos())  # _pos 固定 last_price=13.0
        self.assertEqual(ad.last_sale_price, 13.0)


class InitTimeTestCase(unittest.TestCase):
    def test_init_time_from_stamp_dict(self):
        rt = _runtime()
        rt._pos_init_times["600000.XSHG"] = _datetime(2026, 10, 20, 15, 0)
        ad = jq_compat.JQPositionAdapter(_pos(), rt)
        self.assertEqual(ad.init_time, _datetime(2026, 10, 20, 15, 0))

    def test_init_time_fallback_stamps_now(self):
        # 当根 bar 内新建仓尚未盖章 → 以当前时刻为建仓时间（自愈合）
        rt = _runtime()
        ad = jq_compat.JQPositionAdapter(_pos(), rt)
        self.assertEqual(ad.init_time, NOW)
        self.assertEqual(rt._pos_init_times["600000.XSHG"], NOW)

    def test_init_time_zero_position_none(self):
        rt = _runtime()
        ad = jq_compat.JQPositionAdapter(
            jq_compat._ZeroPosition("600000.XSHG"), rt)
        self.assertIsNone(ad.init_time)

    def test_init_time_without_runtime_stays_none(self):
        # 无 runtime  wiring（旧构造方式）不炸，保持 None
        ad = jq_compat.JQPositionAdapter(_pos())
        self.assertIsNone(ad.init_time)

    def test_stamp_positions_stamps_new_and_clears_closed(self):
        rt = _runtime()
        rt._stamp_positions(
            {"600000.XSHG": _pos("600000.XSHG", quantity=100),
             "000001.XSHE": _pos("000001.XSHE", quantity=0)}, NOW)
        self.assertEqual(rt._pos_init_times.get("600000.XSHG"), NOW)
        self.assertNotIn("000001.XSHE", rt._pos_init_times)
        # 清仓 → 移除盖章（重新建仓会重新盖章）
        rt._stamp_positions(
            {"600000.XSHG": _pos("600000.XSHG", quantity=0)}, NOW)
        self.assertNotIn("600000.XSHG", rt._pos_init_times)

    def test_positions_dict_wires_runtime(self):
        # JQPortfolioProxy.positions → 适配器带 runtime → init_time 可用
        rt = _runtime(positions={"600000.XSHG": _pos()})
        proxy = jq_compat.JQPortfolioProxy(rt)
        ad = proxy.positions["600000.XSHG"]
        self.assertEqual(ad.init_time, NOW)


if __name__ == "__main__":
    unittest.main()

class TransactTimeTestCase(unittest.TestCase):
    """transact_time（最近交易时间）：runtime 每 bar 结束按数量差分盖章。

    实证根因：策略「82回报社区」用 position.transact_time 当 get_price 的
    end_date——旧桩返回 None → get_price(end_date=None) 落入报错分支，
    错误消息还指向参数校验（误导诊断）。
    """

    def test_stamped_on_quantity_change(self):
        rt = _runtime()
        now1 = _datetime(2026, 11, 4, 15, 0)
        rt._stamp_positions({"600000.XSHG": _pos(quantity=100)}, now1)
        ad = jq_compat.JQPositionAdapter(_pos(quantity=100), rt)
        self.assertEqual(ad.transact_time, now1)
        # 下一根 bar 数量未变 → 时间不变
        now2 = _datetime(2026, 11, 5, 15, 0)
        rt._stamp_positions({"600000.XSHG": _pos(quantity=100)}, now2)
        self.assertEqual(ad.transact_time, now1)
        # 加仓（数量变化）→ 更新
        rt._stamp_positions({"600000.XSHG": _pos(quantity=200)}, now2)
        self.assertEqual(ad.transact_time, now2)

    def test_zero_position_returns_none(self):
        rt = _runtime()
        now = _datetime(2026, 11, 4, 15, 0)
        rt._stamp_positions({"600000.XSHG": _pos(quantity=0)}, now)
        ad = jq_compat.JQPositionAdapter(_pos(quantity=0), rt)
        self.assertIsNone(ad.transact_time)

    def test_no_runtime_returns_none(self):
        ad = jq_compat.JQPositionAdapter(_pos())
        self.assertIsNone(ad.transact_time)
