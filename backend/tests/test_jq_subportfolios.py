# -*- coding: utf-8 -*-
"""聚宽 subportfolios 支持测试：context.subportfolios / portfolio.subportfolios。

实证根因：批量回测策略「3./10.一个简单而持续稳定的懒人超额收益策略」在
handle_bar 里调 `context.subportfolios[0].total_value`，JQContextProxy
透传 rqalpha StrategyContext（无此属性）→ AttributeError 杀死 run。

聚宽语义：context.subportfolios 是 SubPortfolio 列表；本平台批量回测为
单账户模式 → 列表含 1 个元素（即 portfolio 代理，提供
long_positions/short_positions/positions/total_value/cash 等）。
语料调用形态：
- context.subportfolios[0].total_value
- context.subportfolios[sf_id].positions_value / .cash
- context.subportfolios[sf_id].long_positions[stock]（含 .acc_avg_cost）
- len(context.subportfolios)
- context.portfolio.subportfolios[0]（同一缺口的 portfolio 链形态）
"""
import sys
import unittest
from datetime import datetime as _datetime
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.batch import jq_compat  # noqa: E402

NOW = _datetime(2026, 11, 4, 15, 0)


def _pos(obid="600000.XSHG", quantity=100, avg_price=12.5):
    return SimpleNamespace(
        order_book_id=obid, quantity=quantity, avg_price=avg_price,
        last_price=13.0, market_value=quantity * 13.0,
        closable=quantity, _old_quantity=quantity)


def _runtime(positions=None):
    rt = jq_compat.JQRuntime("pass")
    rt._context = SimpleNamespace(
        now=NOW,
        portfolio=SimpleNamespace(
            positions=positions or {},
            cash=74966.56,
            starting_cash=1000000.0,
            total_value=1074966.56),
        run_info=SimpleNamespace(
            start_date="2026-01-05", end_date="2026-12-04",
            stock_starting_cash=1000000.0))
    return rt


def _context(rt):
    return jq_compat.JQContextProxy(rt, rt._context)


class ContextSubportfoliosTestCase(unittest.TestCase):
    def test_is_list_with_single_element(self):
        # 单账户模式：列表含 1 个元素（聚宽 SubPortfolio 语义）
        ctx = _context(_runtime())
        subs = ctx.subportfolios
        self.assertIsInstance(subs, list)
        self.assertEqual(len(subs), 1)

    def test_total_value_passthrough(self):
        # 实证崩溃点：context.subportfolios[0].total_value
        ctx = _context(_runtime())
        self.assertEqual(ctx.subportfolios[0].total_value, 1074966.56)

    def test_cash_passthrough(self):
        ctx = _context(_runtime())
        self.assertEqual(ctx.subportfolios[0].cash, 74966.56)

    def test_positions_value(self):
        rt = _runtime(positions={"600000.XSHG": _pos(quantity=100)})
        rt._bar_dict = {"600000.XSHG": SimpleNamespace(close=13.0)}
        ctx = _context(rt)
        # positions_value = 100 * 当日收盘价 13.0
        self.assertEqual(ctx.subportfolios[0].positions_value, 1300.0)

    def test_long_positions_acc_avg_cost(self):
        # 语料形态：subportfolios[0].long_positions[sec].acc_avg_cost
        rt = _runtime(positions={"600000.XSHG": _pos(quantity=100,
                                                     avg_price=12.5)})
        ctx = _context(rt)
        pos = ctx.subportfolios[0].long_positions["600000.XSHG"]
        self.assertEqual(pos.acc_avg_cost, 12.5)

    def test_long_short_positions_split(self):
        rt = _runtime(positions={
            "600000.XSHG": _pos("600000.XSHG", quantity=100),
            "000001.XSHE": _pos("000001.XSHE", quantity=-50),
        })
        ctx = _context(rt)
        sub = ctx.subportfolios[0]
        self.assertIn("600000.XSHG", sub.long_positions)
        self.assertNotIn("000001.XSHE", sub.long_positions)
        self.assertIn("000001.XSHE", sub.short_positions)

    def test_positions_dict_includes_zero_position(self):
        # 聚宽语义：未持有代码下标访问返回零持仓（JQPositionsDict.__missing__）
        rt = _runtime(positions={"600000.XSHG": _pos()})
        ctx = _context(rt)
        zero = ctx.subportfolios[0].long_positions["999999.XSHG"]
        self.assertEqual(zero.quantity, 0)


class PortfolioSubportfoliosTestCase(unittest.TestCase):
    def test_portfolio_subportfolios_non_empty(self):
        # 语料 4 处 `context.portfolio.subportfolios[0]`：
        # 旧桩返回 [] → IndexError；单账户模式应返回 [portfolio 代理]
        rt = _runtime(positions={"600000.XSHG": _pos()})
        ctx = _context(rt)
        subs = ctx.portfolio.subportfolios
        self.assertEqual(len(subs), 1)
        self.assertEqual(subs[0].positions["600000.XSHG"].quantity, 100)

    def test_context_and_portfolio_subportfolios_consistent(self):
        # 两条链的 [0] 视图一致（同一账户）
        rt = _runtime(positions={"600000.XSHG": _pos(quantity=100)})
        ctx = _context(rt)
        self.assertEqual(
            ctx.subportfolios[0].positions["600000.XSHG"].quantity,
            ctx.portfolio.subportfolios[0].positions["600000.XSHG"].quantity)


if __name__ == "__main__":
    unittest.main()