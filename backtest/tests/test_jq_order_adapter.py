# -*- coding: utf-8 -*-
"""聚宽 Order 对象属性补齐测试：avg_cost（成交均价）。

语料考证：
- 95.冲天炮最高板策略迭代（run 55579b9f）：`result = order_value(...)`
  后 `result.avg_cost` 打「买入价」日志 → 崩
  `'Order' object has no attribute 'avg_cost'`（rqalpha Order 无此属性，
  _OrderAdapter.__getattr__ 透传后 AttributeError）。
- 语义：聚宽 Order.avg_cost = 该笔订单成交均价 → rqalpha Order.avg_price
  同语义（Order.fill() 按成交量加权累积成交均价，未成交初始为 0）。
- 对照：20.冲天炮（同系列前作）不用 order.avg_cost → 此前已通过，
  仅迭代版撞此缺口。
"""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.batch import jq_compat  # noqa: E402


class OrderAvgCostTestCase(unittest.TestCase):
    def test_avg_cost_maps_to_rqalpha_avg_price(self):
        # 95.冲天炮迭代写法：order_value 返回值取 avg_cost 当买入价
        ad = jq_compat._OrderAdapter(SimpleNamespace(avg_price=12.34))
        self.assertEqual(ad.avg_cost, 12.34)

    def test_avg_cost_unfilled_or_missing_returns_zero(self):
        # 未成交订单 avg_price 初始 0 → 0.0；raw 对象缺列（mock）→
        # getattr 兜底 0.0——均不虚构成交价（%.2f 格式化安全）
        self.assertEqual(
            jq_compat._OrderAdapter(SimpleNamespace(avg_price=0.0)).avg_cost,
            0.0)
        self.assertEqual(
            jq_compat._OrderAdapter(SimpleNamespace()).avg_cost, 0.0)

    def test_existing_adapter_attrs_unaffected(self):
        # 回归守卫：既有属性适配不受 avg_cost 新增影响
        fake = SimpleNamespace(
            filled_quantity=500, quantity=500,
            status=SimpleNamespace(name="FILLED"),
            order_book_id="600000.XSHG", side=SimpleNamespace(name="BUY"),
            avg_price=10.0)
        ad = jq_compat._OrderAdapter(fake)
        self.assertEqual(ad.filled, 500)
        self.assertEqual(ad.amount, 500)
        self.assertEqual(ad.status, "held")
        self.assertEqual(ad.security, "600000.XSHG")
        self.assertTrue(ad.is_buy)


if __name__ == "__main__":
    unittest.main()