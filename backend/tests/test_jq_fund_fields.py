# -*- coding: utf-8 -*-
"""get_fundamentals 字段别名解析测试（语料实证字段）。

批量 20261215151942 失败聚类「get_fundamentals 不支持字段 X」实证：
- indicator.inc_net_profit_to_shareholders_year_on_year
  （35.精选价值策略 run 826d493b）：归母净利润同比。本地 akshare 缓存
  （stock_yjbb_em「净利润-同比增长」= 归母口径）无独立列 →
  别名映射到 inc_net_profit_year_on_year。
- indicator.inc_revenue_annual（82.实盘模拟的小盘股策略 run 62eefec1）：
  营收年化同比。本地用报告期营收同比近似（沿 inc_net_profit_annual
  先例，见 _build_fund_frame 注释）。
- cash_flow.subtotal_operate_cash_inflow（16.大市值价值投资等 ×3）：
  本地 xjll 缓存只有三项净额、无流入小计 → 无源 by design 报错，
  不在本测试范围。
"""
import sys
import unittest
from datetime import datetime as _datetime
from pathlib import Path
from types import SimpleNamespace

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.batch import jq_compat  # noqa: E402

NOW = _datetime(2026, 11, 4, 15, 0)


def _runtime():
    rt = jq_compat.JQRuntime("pass")
    rt._context = SimpleNamespace(now=NOW)
    return rt


def _frame():
    """合成基本面帧：只含别名目标列（其余整表字段会被 None 占位，无害）。"""
    return pd.DataFrame({
        "code": ["600000", "000001", "600519"],
        "statDate": ["2026-09-30"] * 3,
        "inc_net_profit_year_on_year": [10.0, 20.0, 30.0],
        "inc_revenue_year_on_year": [5.0, 8.0, 12.0],
    })


class FundFieldAliasTestCase(unittest.TestCase):
    def _rt(self):
        rt = _runtime()
        rt._fund_frame = lambda day_str, codes=None: _frame()
        return rt

    def test_shareholders_yoy_select_and_cond(self):
        # 35.精选价值写法：select 列 + 比较条件都走别名 → 不炸「不支持字段」，
        # 输出列名保持 query 里的聚宽写法，值来自真实帧列
        rt = self._rt()
        q = rt.query(
            jq_compat.valuation.code,
            jq_compat.indicator.inc_net_profit_to_shareholders_year_on_year,
        ).filter(jq_compat.indicator
                 .inc_net_profit_to_shareholders_year_on_year > 15)
        df = rt.get_fundamentals(q, date="2026-11-04")
        self.assertIn("inc_net_profit_to_shareholders_year_on_year",
                      df.columns)
        self.assertEqual(df["code"].tolist(), ["000001.XSHE", "600519.XSHG"])
        self.assertEqual(
            df["inc_net_profit_to_shareholders_year_on_year"].tolist(),
            [20.0, 30.0])

    def test_revenue_annual_cond(self):
        # 82.实盘模拟的小盘股写法：indicator.inc_revenue_annual 参与过滤，
        # 别名 → inc_revenue_year_on_year（>6 保留 000001/600519）
        rt = self._rt()
        q = rt.query(jq_compat.valuation.code).filter(
            jq_compat.indicator.inc_revenue_annual > 6)
        df = rt.get_fundamentals(q, date="2026-11-04")
        self.assertEqual(df["code"].tolist(), ["000001.XSHE", "600519.XSHG"])

    def test_whole_table_indicator_select_includes_alias_fields(self):
        # query(indicator) 整表选择：新别名进 _JQ_TABLE_FIELDS 且解析到
        # 真实帧列（而非 None 占位——None 会静默扭曲下游选股）
        rt = self._rt()
        df = rt.get_fundamentals(
            rt.query(jq_compat.indicator), date="2026-11-04")
        for name in ("inc_net_profit_to_shareholders_year_on_year",
                     "inc_revenue_annual"):
            self.assertIn(name, df.columns)
        self.assertEqual(
            df["inc_net_profit_to_shareholders_year_on_year"].tolist(),
            [10.0, 20.0, 30.0])
        self.assertEqual(
            df["inc_revenue_annual"].tolist(), [5.0, 8.0, 12.0])

    def test_shareholders_annual_alias(self):
        # 82.实盘模拟的小盘股第二个撞点：inc_net_profit_to_shareholders_annual
        # （归母净利年化同比）→ 沿 inc_net_profit_annual 先例别名到净利同比
        rt = self._rt()
        q = rt.query(jq_compat.valuation.code).filter(
            jq_compat.indicator.inc_net_profit_to_shareholders_annual > 15)
        df = rt.get_fundamentals(q, date="2026-11-04")
        self.assertEqual(df["code"].tolist(), ["000001.XSHE", "600519.XSHG"])

    def test_current_assets_explicitly_missing(self):
        # 流动资产/负债合计本地无源：显式报错而非 SELECT 静默 None 占位
        # （None → 策略 dropna 清空股票池 → no_trade 假象）
        rt = self._rt()
        q = rt.query(jq_compat.balance.total_current_assets,
                     jq_compat.valuation.code)
        with self.assertRaises(NotImplementedError) as ctx:
            rt.get_fundamentals(q, date="2026-11-04")
        self.assertIn("本地免费数据无对应", str(ctx.exception))
        self.assertIn("total_current_assets", str(ctx.exception))

    def test_unknown_field_still_raises(self):
        # 回归守卫：别名修复不影响「不支持字段」显式报错（防 NaN 静默）
        rt = self._rt()
        q = rt.query(jq_compat.valuation.code).filter(
            jq_compat.indicator.totally_made_up_field > 1)
        with self.assertRaises(NotImplementedError) as ctx:
            rt.get_fundamentals(q, date="2026-11-04")
        self.assertIn("不支持字段", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()