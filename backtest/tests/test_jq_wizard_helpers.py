# -*- coding: utf-8 -*-
"""kuanke.wizard 家族社区助手函数测试（best-effort 实现）。

语料考证结论（详见各实现 docstring）：
- financial_data_filter_xiaoyu：保留 字段 < 阈值（与 dayu「>」命名对仗，
  低PB/小市值策略用法自洽）；
- MA_judge_duotou：MA(短) > MA(长)；MACD_judge_jincha：DIF > DEA（状态）；
- situation_filter_dayu：字段 > 阈值（绝对值）；_ma 变体：字段 > MA(字段, n)；
- judge_security_max_proportion / max_buy_value_or_amount / order_style：
  向导式下单三件套（语义为 best-effort 推断，首次调用 WARNING）；
- portfolio_stoploss 家族 / index_stoploss_diefu：组合与指数级止损（推断语义）。
"""
import sys
import unittest
from datetime import date as _date, datetime as _datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.batch import jq_compat  # noqa: E402

NOW = _datetime(2026, 11, 4, 15, 0)


def _runtime(total_value=1_000_000.0, cash=500_000.0, starting=1_000_000.0,
             positions=None):
    rt = jq_compat.JQRuntime("pass")
    rt._context = SimpleNamespace(
        now=NOW,
        portfolio=SimpleNamespace(total_value=total_value, cash=cash,
                                  market_value=total_value - cash,
                                  positions=positions or {}),
        run_info=SimpleNamespace(stock_starting_cash=starting))
    return rt


def _history_df(closes, column="close"):
    return pd.DataFrame({column: pd.Series(closes, dtype="float64")})


class FinancialFilterXiaoyuTestCase(unittest.TestCase):
    def test_keeps_below_threshold(self):
        rt = _runtime()
        rt._fund_frame = lambda day_str, codes=None: pd.DataFrame({
            "code": ["600000", "000001", "600519"],
            "pe_ratio": [8.0, 15.0, 45.0]})
        # pe_ratio ∈ _JQ_PRICE_FIELDS → 会触发 _attach_valuation（bundle 行情），
        # 单测里 no-op 掉（pe_ratio 列本身已在 df 中）
        rt._attach_valuation = lambda df, day_str: df
        col = jq_compat._JQColumn("valuation", "pe_ratio")
        result = rt.financial_data_filter_xiaoyu(
            ["600000.XSHG", "000001.XSHE", "600519.XSHG"], col, 20)
        self.assertEqual(result, ["600000.XSHG", "000001.XSHE"])


class MAJudgeTestCase(unittest.TestCase):
    def _rt(self, closes):
        rt = _runtime()
        rt.attribute_history = lambda *a, **k: _history_df(closes)
        return rt

    def test_uptrend_duotou_true(self):
        rt = self._rt(list(range(1, 31)))  # 严格上升：MA5 > MA10
        self.assertTrue(rt.MA_judge_duotou("600000.XSHG", 5, 10))

    def test_downtrend_duotou_false(self):
        rt = self._rt(list(range(30, 0, -1)))
        self.assertFalse(rt.MA_judge_duotou("600000.XSHG", 5, 10))

    def test_nan_history_false(self):
        rt = self._rt([np.nan] * 30)
        self.assertFalse(rt.MA_judge_duotou("600000.XSHG", 5, 10))


class MACDJudgeTestCase(unittest.TestCase):
    def _rt(self, closes):
        rt = _runtime()
        rt.attribute_history = lambda *a, **k: _history_df(closes)
        return rt

    def test_uptrend_jincha_true(self):
        # 加速上升：DIF 持续走强 → 金叉状态（纯指数衰减序列是数学退化
        # 情形——DIF 末段回归 0 而 DEA 滞后其下，不用作测试序列）
        closes = [100.0 + 0.02 * i * i for i in range(120)]
        self.assertTrue(self._rt(closes).MACD_judge_jincha("600000.XSHG",
                                                           12, 26, 9))

    def test_downtrend_jincha_false(self):
        closes = [300.0 - 0.01 * i * i for i in range(100)]  # 加速下降
        self.assertFalse(self._rt(closes).MACD_judge_jincha("600000.XSHG",
                                                            12, 26, 9))

    def test_short_history_false(self):
        rt = self._rt([100.0] * 10)  # 历史不足 slow+signal
        self.assertFalse(rt.MACD_judge_jincha("600000.XSHG", 12, 26, 9))


class SituationFilterDayuTestCase(unittest.TestCase):
    def _rt(self, closes, column="close"):
        rt = _runtime()
        rt.attribute_history = lambda *a, **k: _history_df(closes, column)
        return rt

    def test_close_above_threshold_true(self):
        rt = self._rt([11.0, 12.0])
        self.assertTrue(rt.situation_filter_dayu("600000.XSHG", "close", 10))

    def test_close_below_threshold_false(self):
        rt = self._rt([9.0, 8.0])
        self.assertFalse(rt.situation_filter_dayu("600000.XSHG", "close", 10))

    def test_ma_variant_volume_spike_true(self):
        rt = self._rt([100.0] * 19 + [300.0], column="volume")
        self.assertTrue(rt.situation_filter_dayu_ma("600000.XSHG",
                                                    "volume", 20))

    def test_ma_variant_flat_false(self):
        rt = self._rt([100.0] * 20, column="volume")
        self.assertFalse(rt.situation_filter_dayu_ma("600000.XSHG",
                                                     "volume", 20))


class OrderSizingTestCase(unittest.TestCase):
    def test_judge_max_proportion_caps_cash(self):
        rt = _runtime(total_value=1_000_000.0)
        # prop=0.2 → 上限 20 万
        self.assertEqual(
            rt.judge_security_max_proportion(None, "600000.XSHG",
                                             500_000, 0.2), 200_000.0)
        # prop=1 → 无实际约束
        self.assertEqual(
            rt.judge_security_max_proportion(None, "600000.XSHG",
                                             500_000, 1), 500_000.0)
        # prop=20（>1 按百分数）→ 20 万
        self.assertEqual(
            rt.judge_security_max_proportion(None, "600000.XSHG",
                                             500_000, 20), 200_000.0)

    def test_max_buy_value_or_amount_lots_and_caps(self):
        rt = _runtime()
        with patch.object(jq_compat, "_field_on",
                          lambda code, field, day: 10.0):
            # 预算 55000 → 5500 股（整手）
            self.assertEqual(
                rt.max_buy_value_or_amount("600000.XSHG", 55000,
                                           None, None), 5500)
            # 股数上限 3000
            self.assertEqual(
                rt.max_buy_value_or_amount("600000.XSHG", 55000,
                                           None, 3000), 3000)
            # 资金上限 25000 → 2500 股
            self.assertEqual(
                rt.max_buy_value_or_amount("600000.XSHG", 55000,
                                           25000, None), 2500)

    def test_max_buy_value_or_amount_no_price_zero(self):
        rt = _runtime()
        with patch.object(jq_compat, "_field_on", lambda *a: None):
            self.assertEqual(
                rt.max_buy_value_or_amount("600000.XSHG", 55000,
                                           None, None), 0)

    def test_order_style_by_amount_fixed_shares(self):
        rt = _runtime(cash=500_000.0)
        with patch.object(jq_compat, "_field_on",
                          lambda code, field, day: 20.0):
            result = rt.order_style(None, ["600000.XSHG", "600519.XSHG"],
                                    5, "by_amount", 1000)
        # 语料注释「每次买入固定股数」：value=1000 股 → cash = 1000×20
        self.assertEqual(result["600000.XSHG"], 20_000.0)
        self.assertEqual(result["600519.XSHG"], 20_000.0)

    def test_order_style_equal_split_fallback(self):
        rt = _runtime(cash=500_000.0)
        result = rt.order_style(None, ["a.XSHG", "b.XSHG", "c.XSHG"],
                                3, "by_cap_mean", 100)
        # 市值权重不可得 → 可用资金等分（best-effort + WARNING）
        for v in result.values():
            self.assertAlmostEqual(v, 500_000.0 / 3)

    def test_order_style_empty_list(self):
        rt = _runtime()
        self.assertEqual(rt.order_style(None, [], 5, "by_amount", 100), {})


class StopLossFamilyTestCase(unittest.TestCase):
    def setUp(self):
        self.orders = []
        self._patch = patch.object(
            jq_compat._rqapi, "order_to",
            lambda sec, amount: self.orders.append((str(sec), amount))
            or SimpleNamespace(order_id="o1"))
        self._patch.start()

    def tearDown(self):
        self._patch.stop()

    def _pos(self, closeable=100):
        return SimpleNamespace(closeable_amount=closeable)

    def test_portfolio_stoploss_triggers_on_loss(self):
        # 总资产 75 万 ≤ 初始 100 万 × (1-0.2) → 清仓
        rt = _runtime(total_value=750_000.0, cash=0.0,
                      positions={"600000.XSHG": self._pos()})
        context = SimpleNamespace(portfolio=SimpleNamespace(
            total_value=750_000.0,
            positions={"600000.XSHG": self._pos()}))
        rt.portfolio_stoploss(context, 0.2, ["600000.XSHG"])
        self.assertEqual(self.orders, [("600000.XSHG", 0)])

    def test_portfolio_stoploss_no_trigger(self):
        rt = _runtime(total_value=900_000.0)
        context = SimpleNamespace(portfolio=SimpleNamespace(
            total_value=900_000.0, positions={}))
        rt.portfolio_stoploss(context, 0.2, ["600000.XSHG"])
        self.assertEqual(self.orders, [])

    def test_portfolio_stoploss_skips_uncloseable(self):
        # T+1：当日买入不可卖 → 不下单
        rt = _runtime(total_value=700_000.0)
        context = SimpleNamespace(portfolio=SimpleNamespace(
            total_value=700_000.0,
            positions={"600000.XSHG": self._pos(closeable=0)}))
        rt.portfolio_stoploss(context, 0.2, ["600000.XSHG"])
        self.assertEqual(self.orders, [])

    def test_portfolio_max_stoploss_uses_peak(self):
        rt = _runtime(total_value=750_000.0)
        rt._portfolio_peak = 1_000_000.0  # 峰值回撤 25% ≥ 20%
        context = SimpleNamespace(portfolio=SimpleNamespace(
            total_value=750_000.0,
            positions={"600000.XSHG": self._pos()}))
        rt.portfolio_max_stoploss(context, 0.2, ["600000.XSHG"])
        self.assertEqual(self.orders, [("600000.XSHG", 0)])

    def test_portfolio_stopprofit_triggers(self):
        rt = _runtime(total_value=1_250_000.0)
        context = SimpleNamespace(portfolio=SimpleNamespace(
            total_value=1_250_000.0,
            positions={"600000.XSHG": self._pos()}))
        rt.portfolio_stopprofit(context, 0.2, ["600000.XSHG"])
        self.assertEqual(self.orders, [("600000.XSHG", 0)])

    def test_index_stoploss_diefu_triggers_on_drop(self):
        # 指数 1 日内 -3% ≤ -2% → 清仓
        rt = _runtime()
        rt.attribute_history = lambda *a, **k: _history_df([100.0, 97.0])
        context = SimpleNamespace(portfolio=SimpleNamespace(
            positions={"600000.XSHG": self._pos()}))
        rt.index_stoploss_diefu(context, 2, 1, ["600000.XSHG"],
                                "000300.XSHG")
        self.assertEqual(self.orders, [("600000.XSHG", 0)])

    def test_index_stoploss_diefu_no_trigger(self):
        rt = _runtime()
        rt.attribute_history = lambda *a, **k: _history_df([100.0, 99.0])
        context = SimpleNamespace(portfolio=SimpleNamespace(positions={}))
        rt.index_stoploss_diefu(context, 2, 1, ["600000.XSHG"],
                                "000300.XSHG")
        self.assertEqual(self.orders, [])


class FamilyMirrorWaveTestCase(unittest.TestCase):
    """家族镜像/扩展函数（语料普查 2026-12-15 新增实现）。"""

    def _rt(self, closes, column="close"):
        rt = _runtime()
        rt.attribute_history = lambda *a, **k: _history_df(closes, column)
        return rt

    def test_macd_sicha_is_jincha_mirror(self):
        down = [300.0 - 0.01 * i * i for i in range(100)]   # 加速下降
        up = [100.0 + 0.02 * i * i for i in range(120)]     # 加速上升
        rt_d = self._rt(down)
        rt_u = self._rt(up)
        self.assertTrue(rt_d.MACD_judge_sicha("600000.XSHG", 12, 26, 9))
        self.assertFalse(rt_d.MACD_judge_jincha("600000.XSHG", 12, 26, 9))
        self.assertTrue(rt_u.MACD_judge_jincha("600000.XSHG", 12, 26, 9))
        self.assertFalse(rt_u.MACD_judge_sicha("600000.XSHG", 12, 26, 9))

    def test_ma_judge_family_states(self):
        up = list(range(1, 31))
        dn = list(range(30, 0, -1))
        self.assertTrue(self._rt(up).MA_judge_jincha("600000.XSHG", 5, 10))
        self.assertFalse(self._rt(up).MA_judge_sicha("600000.XSHG", 5, 10))
        self.assertTrue(self._rt(dn).MA_judge_sicha("600000.XSHG", 5, 10))
        self.assertTrue(self._rt(dn).MA_judge_kongtou("600000.XSHG", 5, 10))
        self.assertFalse(self._rt(up).MA_judge_kongtou("600000.XSHG", 5, 10))

    def test_ma_volume_judge_sicha(self):
        # 量均线死叉：MA(vol,5) < MA(vol,10)（缩量）
        rt = self._rt([300.0 - i for i in range(30)], column="volume")
        self.assertTrue(rt.MA_VOLUME_judge_sicha("600000.XSHG", 5, 10))

    def test_situation_filter_xiaoyu_ma(self):
        # 镜像 dayu_ma：字段 < MA(字段, n)
        rt = self._rt([100.0] * 19 + [30.0], column="volume")
        self.assertTrue(rt.situation_filter_xiaoyu_ma("600000.XSHG",
                                                      "volume", 20))
        rt2 = self._rt([100.0] * 19 + [300.0], column="volume")
        self.assertFalse(rt2.situation_filter_xiaoyu_ma("600000.XSHG",
                                                        "volume", 20))

    def test_n_day_chg_dayu(self):
        # n 日涨幅（比率）> 阈值
        rt = self._rt([100.0, 103.0, 106.0])
        self.assertTrue(rt.n_day_chg_dayu("600000.XSHG", 2, 0.05))   # +6%
        self.assertFalse(rt.n_day_chg_dayu("600000.XSHG", 2, 0.07))
        self.assertFalse(rt.n_day_chg_dayu("600000.XSHG", 99, 0.0))  # 历史不足

    def test_ipo_days_qujian(self):
        from datetime import timedelta
        rt = _runtime()
        listed = _datetime(2026, 11, 4).date() - timedelta(days=100)
        rt._listed_date = lambda s: listed
        self.assertTrue(rt.ipo_days_qujian(None, "600000.XSHG", (20, 300)))
        self.assertFalse(rt.ipo_days_qujian(None, "600000.XSHG", (150, 300)))
        self.assertFalse(rt.ipo_days_qujian(None, "600000.XSHG", (20, 50)))

    def test_atr_judge_xiaoyu_ratio_reading(self):
        # ATR(n)/close < threshold（比率读法）：波动极小 → True
        rt = _runtime()
        n = 14
        closes = [50.0] * (n + 2)
        rt.attribute_history = lambda *a, **k: pd.DataFrame({
            "high": [c + 0.01 for c in closes],
            "low": [c - 0.01 for c in closes],
            "close": closes})
        self.assertTrue(rt.ATR_judge_xiaoyu("600000.XSHG", 0.5, n))
        # 阈值极小 → False
        self.assertFalse(rt.ATR_judge_xiaoyu("600000.XSHG", 1e-9, n))

    def test_index_stoploss_sicha_triggers_below_ma(self):
        orders = []
        with patch.object(jq_compat._rqapi, "order_to",
                          lambda sec, amount: orders.append((sec, amount))):
            rt = _runtime()
            # 指数 60 根：前 59 根 100，最后一根 90 → close < MA60 → 触发
            closes = [100.0] * 59 + [90.0]
            rt.attribute_history = lambda *a, **k: _history_df(closes)
            context = SimpleNamespace(portfolio=SimpleNamespace(
                positions={"600000.XSHG": SimpleNamespace(closeable_amount=100)}))
            rt.index_stoploss_sicha(context, 60, ["600000.XSHG"],
                                    "000300.XSHG")
            self.assertEqual(orders, [("600000.XSHG", 0)])
            # 指数在均线上方 → 不触发
            orders.clear()
            rt.attribute_history = lambda *a, **k: _history_df([90.0] * 59 + [100.0])
            rt.index_stoploss_sicha(context, 60, ["600000.XSHG"],
                                    "000300.XSHG")
            self.assertEqual(orders, [])


class SellByAmountTestCase(unittest.TestCase):
    """sell_by_amount_or_percent_or_none：语料中 amount/percent 几乎恒为
    None → 「or_none」分支 = 全部卖出。"""

    def _context(self, closeable=100):
        return SimpleNamespace(portfolio=SimpleNamespace(positions={
            "600000.XSHG": SimpleNamespace(closeable_amount=closeable)}))

    def test_none_none_sells_all(self):
        orders = []
        with patch.object(jq_compat._rqapi, "order_to",
                          lambda sec, amount: orders.append((sec, amount))):
            rt = _runtime()
            rt.sell_by_amount_or_percent_or_none(
                self._context(100), "600000.XSHG", None, None,
                ["600000.XSHG"])
        self.assertEqual(orders, [("600000.XSHG", 0)])

    def test_amount_sells_fixed_shares(self):
        orders = []
        with patch.object(jq_compat._rqapi, "order_to",
                          lambda sec, amount: orders.append((sec, amount))):
            rt = _runtime()
            rt.sell_by_amount_or_percent_or_none(
                self._context(100), "600000.XSHG", 30, None,
                ["600000.XSHG"])
        self.assertEqual(orders, [("600000.XSHG", 70)])

    def test_percent_sells_fraction(self):
        orders = []
        with patch.object(jq_compat._rqapi, "order_to",
                          lambda sec, amount: orders.append((sec, amount))):
            rt = _runtime()
            rt.sell_by_amount_or_percent_or_none(
                self._context(100), "600000.XSHG", None, 0.5,
                ["600000.XSHG"])
        self.assertEqual(orders, [("600000.XSHG", 50)])

    def test_stock_not_in_sell_list_skipped(self):
        orders = []
        with patch.object(jq_compat._rqapi, "order_to",
                          lambda sec, amount: orders.append((sec, amount))):
            rt = _runtime()
            rt.sell_by_amount_or_percent_or_none(
                self._context(100), "600000.XSHG", None, None,
                ["600519.XSHG"])
        self.assertEqual(orders, [])

    def test_uncloseable_skipped(self):
        orders = []
        with patch.object(jq_compat._rqapi, "order_to",
                          lambda sec, amount: orders.append((sec, amount))):
            rt = _runtime()
            rt.sell_by_amount_or_percent_or_none(
                self._context(0), "600000.XSHG", None, None,
                ["600000.XSHG"])
        self.assertEqual(orders, [])


class GetCirculatingMarketCapTestCase(unittest.TestCase):
    def test_returns_valuation_field(self):
        rt = _runtime()
        rt._fund_frame = lambda day_str, codes=None: pd.DataFrame(
            {"code": ["600000"], "circulating_market_cap": [1234.5]})
        # 两种调用形态（带/不带 context）都要支持
        self.assertEqual(rt.get_circulating_market_cap("600000.XSHG"), 1234.5)
        self.assertEqual(
            rt.get_circulating_market_cap(object(), "600000.XSHG"), 1234.5)

    def test_missing_data_returns_none(self):
        rt = _runtime()
        rt._fund_frame = lambda day_str, codes=None: pd.DataFrame()
        self.assertIsNone(rt.get_circulating_market_cap("600000.XSHG"))


class UnavailableApiStubTestCase(unittest.TestCase):
    """tick/资金流/概念板块 API：显式报错桩（优于 NameError）。"""

    def test_stub_raises_with_name_and_reason(self):
        stub = jq_compat._unavailable_api(
            "get_ticks", "tick 级数据（日线批量回测仅提供日线）")
        with self.assertRaises(NotImplementedError) as ctx:
            stub("600000.XSHG", 5)
        self.assertIn("get_ticks", str(ctx.exception))
        self.assertIn("tick", str(ctx.exception))


class OrderNanGuardTestCase(unittest.TestCase):
    """NaN/inf 下单金额守卫：CAPM 类策略 NaN alpha → order_value(NaN) →
    rqalpha 内部 int(Decimal(NaN)) 崩溃杀死整个 run。"""

    def test_nan_detected(self):
        nan = float("nan")
        self.assertTrue(jq_compat._nan_amount_guard(
            "order_value", ("600000.XSHG", nan), {}))
        self.assertTrue(jq_compat._nan_amount_guard(
            "order_target", ("600000.XSHG", float("inf")), {}))
        self.assertTrue(jq_compat._nan_amount_guard(
            "order_value", ("600000.XSHG",), {"value": nan}))

    def test_normal_amounts_pass(self):
        self.assertFalse(jq_compat._nan_amount_guard(
            "order_value", ("600000.XSHG", 50000.0), {}))
        self.assertFalse(jq_compat._nan_amount_guard(
            "order", ("600000.XSHG", 100), {}))


class Py2DictCallsTestCase(unittest.TestCase):
    """py2 遗留 dict 调用转换（老语料 dict.iteritems()/has_key() 在 py3
    平台（含现行聚宽）本就报错——转换恢复语料意图，交易逻辑不变）。"""

    def test_iteritems_rewritten(self):
        out, changed = jq_compat._fix_py2_dict_calls(
            "sorted(d.iteritems(), key=k)")
        self.assertEqual(out, "sorted(d.items(), key=k)")
        self.assertTrue(changed)

    def test_has_key_rewritten(self):
        out, changed = jq_compat._fix_py2_dict_calls(
            "if not g.weight.has_key(stock):")
        self.assertEqual(out, "if not (stock in g.weight):")
        self.assertTrue(changed)

    def test_clean_source_untouched(self):
        src = "d = {'a': 1}\nfor k, v in d.items():\n    pass\n"
        out, changed = jq_compat._fix_py2_dict_calls(src)
        self.assertEqual(out, src)
        self.assertFalse(changed)

    def test_rewritten_source_compiles(self):
        src = ("g = {}\n"
               "def f(d, stock):\n"
               "    if not d.has_key(stock):\n"
               "        return sorted(g.iteritems())\n")
        out, _ = jq_compat._fix_py2_dict_calls(src)
        compile(out, "<t>", "exec")


class Wave2FamilyTestCase(unittest.TestCase):
    """语料普查第二批实现：MACD_judge_duotou / n_day_chg_xiaoyu /
    BBands / get_industries / get_sort_dataframe / get_valuation / CDL talib。"""

    def _rt_hist(self, closes, column="close"):
        rt = _runtime()
        rt.attribute_history = lambda *a, **k: _history_df(closes, column)
        return rt

    def test_macd_judge_duotou_matches_jincha_state(self):
        up = [100.0 + 0.02 * i * i for i in range(120)]
        self.assertTrue(self._rt_hist(up).MACD_judge_duotou("600000.XSHG",
                                                            12, 26, 26))
        down = [300.0 - 0.01 * i * i for i in range(100)]
        self.assertFalse(self._rt_hist(down).MACD_judge_duotou("600000.XSHG",
                                                               12, 26, 26))

    def test_n_day_chg_xiaoyu_mirror(self):
        rt = self._rt_hist([100.0, 103.0, 106.0])  # 2 日 +6%
        self.assertTrue(rt.n_day_chg_xiaoyu("600000.XSHG", 2, 0.07))
        self.assertFalse(rt.n_day_chg_xiaoyu("600000.XSHG", 2, 0.05))

    def test_bbands_lowerband_dayu(self):
        # 温和上升 → 收盘高于下轨（MA6-2σ）
        up = [100.0 + i for i in range(30)]
        self.assertTrue(self._rt_hist(up)
                        .BBands_lowerband_judge_dayu("600000.XSHG", 6, 5, 2, 2))
        # 横盘后深跌破 → 收盘低于下轨
        crash = [100.0] * 10 + [10.0]
        self.assertFalse(self._rt_hist(crash)
                         .BBands_lowerband_judge_dayu("600000.XSHG", 6, 5, 2, 2))

    def test_get_industries_sw_l1_snapshot(self):
        rt = _runtime()
        df = rt.get_industries("sw_l1", date="2026-03-01")
        codes = df.index.tolist()
        self.assertEqual(len(codes), 31)          # 2021 修订现行一级行业
        self.assertIn("801950", codes)            # 煤炭（新代码）
        self.assertNotIn("801020", codes)         # 采掘（已废止）
        self.assertIn("industry_name", df.columns)

    def test_get_industries_unsupported_type(self):
        rt = _runtime()
        with self.assertRaises(NotImplementedError):
            rt.get_industries("sw_l2")

    def test_get_sort_dataframe_rank_column(self):
        rt = _runtime()
        rt._fund_frame = lambda day_str, codes=None: pd.DataFrame({
            "code": ["600000", "000001", "600519"],
            "roe": [25.0, 12.0, 3.0]})
        col = jq_compat._JQColumn("indicator", "roe")
        b = rt.get_sort_dataframe(
            ["600000.XSHG", "000001.XSHE", "600519.XSHG"], col, ("desc", 1))
        # desc：值大 → 秩号大（score 降序 = 优者在前）
        self.assertEqual(b.loc["600000.XSHG"], 3.0)
        self.assertEqual(b.loc["000001.XSHE"], 2.0)
        self.assertEqual(b.loc["600519.XSHG"], 1.0)

    def test_get_sort_dataframe_missing_data_zero(self):
        rt = _runtime()
        rt._fund_frame = lambda day_str, codes=None: pd.DataFrame(
            {"code": ["600000"], "roe": [25.0]})
        col = jq_compat._JQColumn("indicator", "roe")
        b = rt.get_sort_dataframe(["600000.XSHG", "999999.XSHG"], col,
                                  ("desc", 1))
        self.assertEqual(b.loc["999999.XSHG"], 0.0)  # 无数据 → 0（降序沉底）

    def test_get_valuation_single_day_range(self):
        rt = _runtime()
        rt._fund_frame = lambda day_str, codes=None: pd.DataFrame({
            "code": ["600000"], "market_cap": [500.0],
            "circulating_market_cap": [400.0], "turnover_ratio": [1.5]})
        with patch.object(jq_compat._rqapi, "get_trading_dates",
                          lambda s, e: [jq_compat._to_date(x) for x in
                                        (_date(2026, 3, 2), _date(2026, 3, 3))
                                        if jq_compat._to_date(s) <= x
                                        <= jq_compat._to_date(e)]):
            df = rt.get_valuation(
                "600000.XSHG", start_date="2026-03-02", end_date="2026-03-03",
                fields=["market_cap", "turnover_ratio"])
        self.assertEqual(len(df), 2)              # 两个交易日两行
        self.assertEqual(list(df.columns), ["market_cap", "turnover_ratio"])
        # 语料用法：df['market_cap'][0] 位置取首行
        self.assertAlmostEqual(df["market_cap"][0], 500.0)

    def test_cdl_judge_via_talib(self):
        rt = _runtime()
        rt.attribute_history = lambda *a, **k: pd.DataFrame({
            "open": [10.0] * 10, "high": [10.2] * 10,
            "low": [9.8] * 10, "close": [10.0] * 10})
        judge = rt._make_cdl_judge("CDL3BLACKCROWS")
        self.assertFalse(judge("600000.XSHG"))    # 横盘无形态
        rt2 = _runtime()
        rt2.attribute_history = lambda *a, **k: pd.DataFrame()
        self.assertFalse(rt2._make_cdl_judge("CDL3BLACKCROWS")("600000.XSHG"))

    def test_cdl_judge_unknown_pattern_raises(self):
        rt = _runtime()
        with self.assertRaises(NotImplementedError):
            rt._make_cdl_judge("CDL_NONEXISTENT")("600000.XSHG")


class WizardWiringTestCase(unittest.TestCase):
    def test_all_exports_are_runtime_methods(self):
        # _KUANKE_EXPORTS 单一来源清单：每项都必须是 JQRuntime 方法
        for name in jq_compat._KUANKE_EXPORTS:
            self.assertTrue(
                callable(getattr(jq_compat.JQRuntime, name, None)),
                f"JQRuntime 缺少 {name}")

    def test_unavailable_tuple_emptied(self):
        # 原 10 个「拒绝猜测」桩名称已全部 best-effort 实现 → 清空（机制保留）
        self.assertEqual(jq_compat._KUANKE_UNAVAILABLE, ())


if __name__ == "__main__":
    unittest.main()