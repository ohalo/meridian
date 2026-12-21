# -*- coding: utf-8 -*-
"""历史数据 API 的窗口/日期语义测试（attribute_history/get_bars/get_price）。

rqalpha 日线 history_bars 实测语义（2026-11 探针验证）：
- before_trading 阶段：数据止于 T-1；
- handle_bar/调度（ON_BAR）阶段：日线无视 include_now=False，**包含当天 bar**；
- skip_suspended=True：返回个股实际交易日（停牌日被剔除）。

聚宽语义（语料考证：`.dropna()` 惯用法、CAPM 策略 `.iloc[0,0]` NaN 守卫）：
- 窗口 = 固定日历交易日长度（attribute_history 不含当天）；
- 停牌/未上市日 **NaN 填充成行**，不删行——序列长度恒等于窗口长度。

shim 旧实现用市场日历做索引但数据是变长真实 bar → 停牌/次新股长度不匹配
崩溃；ON_BAR 阶段还整体错位一天（当天数据标成昨天，前视偏差）。
"""
import sys
import unittest
from datetime import date as _date, datetime as _datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.batch import jq_compat  # noqa: E402

TODAY = _date(2026, 11, 4)  # 周三


def _biz_days(end: _date, n: int):
    """以 end（含）结尾的 n 个工作日，升序。"""
    days = []
    d = end
    while len(days) < n:
        if d.weekday() < 5:
            days.append(d)
        d -= timedelta(days=1)
    return list(reversed(days))


CALENDAR = _biz_days(TODAY, 300)


def _ts(days):
    return [_datetime(d.year, d.month, d.day) for d in days]


class FakeRQ:
    """模拟 rqalpha.api 的 history_bars/get_trading_dates（ON_BAR 语义）。"""

    def __init__(self, suspended=(), listed_from=None):
        self.suspended = set(suspended)
        self.listed_from = listed_from

    def _bars(self, count):
        days = CALENDAR
        if self.listed_from is not None:
            days = [d for d in days if d >= self.listed_from]
        if self.suspended:
            days = [d for d in days if d not in self.suspended]
        return days[-int(count):]  # 日线数据止于「当天」（ON_BAR 实测行为）

    def history_bars(self, obid, count, frequency, fields,
                     skip_suspended=True, include_now=False):
        fields = [fields] if isinstance(fields, str) else list(fields)
        bars = self._bars(count)
        cols = {}
        for f in fields:
            if f == "datetime":
                # rqalpha 日线 bar datetime 实测形态：YYYYMMDD000000 int64
                cols[f] = np.array(
                    [d.year * 10**10 + d.month * 10**8 + d.day * 10**6
                     for d in bars], dtype="int64")
            elif f == "close":
                cols[f] = np.array([float(d.toordinal()) for d in bars],
                                   dtype="float64")
            elif f == "total_turnover":
                # 成交额 = ordinal×1000（配合 volume=100 → avg=ordinal×10）
                cols[f] = np.array([float(d.toordinal()) * 1000 for d in bars],
                                   dtype="float64")
            elif f == "volume":
                cols[f] = np.full(len(bars), 100.0)
            else:
                cols[f] = np.full(len(bars), np.nan)
        arr = np.empty(len(bars),
                       dtype=[(n, a.dtype) for n, a in cols.items()])
        for name, values in cols.items():
            arr[name] = values
        return arr

    def get_trading_dates(self, start, end):
        s, e = jq_compat._to_date(start), jq_compat._to_date(end)
        return [d for d in CALENDAR if s <= d <= e]


def _runtime(suspended=(), listed_from=None, now=None):
    rt = jq_compat.JQRuntime("pass")
    rt._context = SimpleNamespace(now=now or _datetime(2026, 11, 4, 15, 0))
    return rt


def _patched(fake):
    return (patch.object(jq_compat._rqapi, "history_bars", fake.history_bars),
            patch.object(jq_compat._rqapi, "get_trading_dates",
                         fake.get_trading_dates))


class AttributeHistoryTestCase(unittest.TestCase):
    def _run(self, rt, count, **fake_kwargs):
        fake = FakeRQ(**fake_kwargs)
        p1, p2 = _patched(fake)
        with p1, p2:
            return rt.attribute_history("000001.XSHG", count, "1d",
                                        ["close"])

    def test_full_history_window_excludes_today(self):
        # 完整历史：窗口 = 止于 T-1 的最近 5 个交易日，值与日期一一对应
        rt = _runtime()
        df = self._run(rt, 5)
        window = CALENDAR[-6:-1]
        self.assertEqual(list(df.index), _ts(window))
        self.assertEqual(df["close"].tolist(),
                         [float(d.toordinal()) for d in window])

    def test_suspended_stock_pads_nan_row(self):
        # 10-30 停牌：固定窗口 5 行，停牌日 NaN 填充（不删行、不错位）
        suspended_day = _date(2026, 10, 30)
        rt = _runtime()
        df = self._run(rt, 5, suspended=(suspended_day,))
        window = CALENDAR[-6:-1]  # [10-28, 10-29, 10-30, 11-02, 11-03]
        self.assertEqual(list(df.index), _ts(window))
        closes = df["close"].tolist()
        self.assertTrue(np.isnan(closes[2]), "停牌日应为 NaN 行")
        self.assertEqual(
            [closes[i] for i in (0, 1, 3, 4)],
            [float(window[i].toordinal()) for i in (0, 1, 3, 4)])

    def test_recently_listed_pads_nan_front(self):
        # 次新股（仅 4 个交易日历史）请求 count=5：NaN 补满窗口，不崩溃。
        # CAPM 策略的 `.iloc[0,0]` NaN 守卫依赖此语义把次新股滤出股票池
        listed_from = _date(2026, 10, 30)
        rt = _runtime()
        df = self._run(rt, 5, listed_from=listed_from)
        window = CALENDAR[-6:-1]
        self.assertEqual(len(df), 5)
        self.assertEqual(list(df.index), _ts(window))
        closes = df["close"].tolist()
        self.assertTrue(np.isnan(closes[0]) and np.isnan(closes[1]),
                        "未上市日应为 NaN 行")
        self.assertEqual(closes[2:],
                         [float(window[i].toordinal()) for i in (2, 3, 4)])


class GetBarsTestCase(unittest.TestCase):
    def test_include_now_true_includes_today(self):
        # 守卫：include_now=True 时窗口含当天、与实际 bar 对齐
        rt = _runtime()
        fake = FakeRQ()
        p1, p2 = _patched(fake)
        with p1, p2:
            df = rt.get_bars("000001.XSHG", 5, "1d", ["close"],
                             include_now=True, df=True)
        window = CALENDAR[-5:]
        self.assertEqual(list(df.index), _ts(window))
        self.assertEqual(df["close"].tolist(),
                         [float(d.toordinal()) for d in window])

    def test_include_now_false_excludes_today(self):
        # 聚宽 get_bars 默认 include_now=False：窗口止于 T-1
        rt = _runtime()
        fake = FakeRQ()
        p1, p2 = _patched(fake)
        with p1, p2:
            df = rt.get_bars("000001.XSHG", 5, "1d", ["close"], df=True)
        window = CALENDAR[-6:-1]
        self.assertEqual(list(df.index), _ts(window))
        self.assertEqual(df["close"].tolist(),
                         [float(d.toordinal()) for d in window])

    def test_list_security_raises_actionable_error(self):
        # 聚宽 get_bars 仅单标的；语料误传股票池列表（45.诚意之作 run
        # 45d91e93：~5000 只列表直达 rqalpha → 180KB「invalid
        # order_book_id ... got [...]」）。守卫转为可行动的单行报错，
        # 指向 get_price 多标的路径。
        rt = _runtime()
        with self.assertRaises(NotImplementedError) as ctx:
            rt.get_bars(["600000.XSHG", "000001.XSHE"], 5, "1d",
                        ["close"], df=True)
        msg = str(ctx.exception)
        self.assertIn("get_price", msg)
        self.assertNotIn("600000.XSHG", msg)  # 不整表回显（防日志爆炸）


class HistoryJQSignatureTestCase(unittest.TestCase):
    """history() 聚宽真实签名的关键字别名。

    语料普查：security_list= 320 处 / field= 302 处（主写法），
    security= 24 / fields= 96（别名）。旧实现只认 fields/security——
    field=/security_list= 被 **kwargs 吞掉 → 空面板 → 策略 .loc[code]
    KeyError（实证：策略「66.基于动量和反转效应的沪深300成分股策略」
    run a31e1347，错误 CustomException: '000001.XSHE'）。
    """

    def _hist(self, captured=None, **kwargs):
        rt = _runtime()

        def fake_ah(sec, count, unit, fields, skip_paused, df, fq):
            if captured is not None:
                captured["args"] = (sec, count, unit, fields, skip_paused, df)
            return {"close": np.array([1.0, 2.0])}

        rt.attribute_history = fake_ah
        with patch.object(jq_compat._rqapi, "get_trading_dates",
                          lambda s, e: CALENDAR[-60:]):
            return rt.history(**kwargs)

    def test_field_and_security_list_keywords(self):
        captured = {}
        df = self._hist(captured=captured, count=30, unit="5d",
                        field="close", security_list=["600000.XSHG"],
                        df=True)
        self.assertEqual(captured["args"][0], "600000.XSHG")
        self.assertEqual(captured["args"][2], "5d")
        self.assertEqual(captured["args"][3], "close")
        self.assertIn("600000.XSHG", list(df.columns))

    def test_legacy_fields_security_keywords_still_work(self):
        df = self._hist(count=5, fields="close",
                        security=["600000.XSHG"], df=True)
        self.assertIn("600000.XSHG", list(df.columns))

    def test_history_include_now_kwarg_accepted(self):
        # include_now=True 不再被 kwargs 静默吞掉（日线近似忽略 + WARNING）
        df = self._hist(count=5, field="close",
                        security_list=["600000.XSHG"],
                        include_now=True, df=True)
        self.assertIn("600000.XSHG", list(df.columns))


class PanelRemovedErrorTestCase(unittest.TestCase):
    """pd.Panel（pandas 2.x 已移除）：注入明确报错构造器——策略拿到可解释
    的 NotImplementedError，而非 AttributeError 'no attribute Panel'。"""

    def test_panel_raises_clear_error(self):
        jq_compat._install_pandas_legacy()
        with self.assertRaises(NotImplementedError) as ctx:
            pd.Panel({"a": None})
        self.assertIn("Panel", str(ctx.exception))


class AvgFieldTestCase(unittest.TestCase):
    """'avg'（成交均价）非 rqalpha 字段：= total_turnover/volume 合成。

    旧实现把非白名单字段静默丢弃 → 策略 df['avg'] KeyError（语料实证：
    CAPM 前置策略 d3f55093）。
    """

    def test_avg_synthesized_aux_columns_not_leaked(self):
        rt = _runtime()
        fake = FakeRQ()
        p1, p2 = _patched(fake)
        with p1, p2:
            df = rt.attribute_history("000001.XSHG", 5, "1d",
                                      ["avg", "close"])
        window = CALENDAR[-6:-1]
        self.assertEqual(sorted(df.columns), ["avg", "close"])
        self.assertEqual(
            df["avg"].tolist(),
            [float(d.toordinal()) * 10 for d in window])  # tt/vol
        self.assertEqual(
            df["close"].tolist(), [float(d.toordinal()) for d in window])

    def test_avg_only_request(self):
        rt = _runtime()
        fake = FakeRQ()
        p1, p2 = _patched(fake)
        with p1, p2:
            df = rt.attribute_history("000001.XSHG", 5, "1d", ["avg"])
        self.assertEqual(list(df.columns), ["avg"])
        self.assertEqual(
            df["avg"].tolist(),
            [float(d.toordinal()) * 10 for d in CALENDAR[-6:-1]])


class GetBarsFinishFieldsTestCase(unittest.TestCase):
    """get_bars 缺 _finish_history_fields：bundle 字段（high_limit 等）与
    别名还原（money←total_turnover）在 get_bars 路径静默缺失。"""

    def test_alias_and_bundle_fields_restored(self):
        rt = _runtime()
        fake = FakeRQ()
        p1, p2 = _patched(fake)
        with p1, p2, patch.object(
                jq_compat, "_bundle_field_at",
                lambda code, field, dates: np.array([11.0] * len(dates))):
            df = rt.get_bars("000001.XSHG", 5, "1d",
                             ["high_limit", "money"], df=True)
        self.assertEqual(sorted(df.columns), ["high_limit", "money"])
        self.assertTrue((df["high_limit"] == 11.0).all())


class InactiveInstrumentTestCase(unittest.TestCase):
    """A3b：未上市/已退市标的预检降级——rqalpha is_active_instrument 会直接
    raise，基本面/指数快照泄漏这类标的进股票池时策略整 run 崩掉。降级为
    空 bar → 调用方 NaN 补满固定窗口（聚宽语义），策略侧 NaN 守卫可滤除。"""

    def _runtime(self):
        rt = jq_compat.JQRuntime("pass")
        rt._context = SimpleNamespace(now=_datetime(2026, 3, 1, 15, 0))
        return rt

    def _dates(self, start, end):
        return [d for d in CALENDAR if start <= d <= end]

    def test_unlisted_stock_returns_nan_window(self):
        # 001248 上市于 2026-07-02 > now(2026-03-01) → 不调 rqalpha，全 NaN 窗口
        rt = self._runtime()
        dates_map = {"001248.XSHE": (_date(2026, 7, 2), None)}
        with patch.object(jq_compat, "_bundle_instrument_dates",
                          lambda: dates_map), \
                patch.object(jq_compat._rqapi, "history_bars",
                             side_effect=AssertionError(
                                 "inactive instrument must not call rqalpha")), \
                patch.object(jq_compat._rqapi, "get_trading_dates",
                             lambda s, e: self._dates(
                                 jq_compat._to_date(s), jq_compat._to_date(e))):
            df = rt.attribute_history("001248.XSHE", 5, "1d", ["close"])
        self.assertEqual(len(df), 5)
        self.assertTrue(df["close"].isna().all())

    def test_delisted_stock_returns_nan_window(self):
        # 已退市（退市日 < now）同样降级
        rt = self._runtime()
        dates_map = {"600999.XSHG": (_date(2001, 1, 1), _date(2026, 2, 15))}
        with patch.object(jq_compat, "_bundle_instrument_dates",
                          lambda: dates_map), \
                patch.object(jq_compat._rqapi, "history_bars",
                             side_effect=AssertionError(
                                 "delisted instrument must not call rqalpha")), \
                patch.object(jq_compat._rqapi, "get_trading_dates",
                             lambda s, e: self._dates(
                                 jq_compat._to_date(s), jq_compat._to_date(e))):
            df = rt.attribute_history("600999.XSHG", 5, "1d", ["close"])
        self.assertEqual(len(df), 5)
        self.assertTrue(df["close"].isna().all())

    def test_active_stock_normal_path_unchanged(self):
        # 守卫：活跃标的（上市早、未退市）不受预检影响，走正常 rqalpha 路径
        rt = self._runtime()
        dates_map = {"000001.XSHG": (_date(1991, 1, 1), None)}
        fake = FakeRQ()
        p1, p2 = _patched(fake)
        with patch.object(jq_compat, "_bundle_instrument_dates",
                          lambda: dates_map), p1, p2:
            rt._context = SimpleNamespace(now=_datetime(2026, 11, 4, 15, 0))
            df = rt.attribute_history("000001.XSHG", 5, "1d", ["close"])
        window = CALENDAR[-6:-1]
        self.assertEqual(df["close"].tolist(),
                         [float(d.toordinal()) for d in window])


class GetPriceWindowTestCase(unittest.TestCase):
    def test_end_date_window_pads_nan(self):
        # end_date=11-03 + count=3，11-02 停牌：窗口 [10-30, 11-02, 11-03]，
        # 停牌日 NaN 行（固定窗口长度）
        suspended_day = _date(2026, 11, 2)
        rt = _runtime()
        fake = FakeRQ(suspended=(suspended_day,))
        p1, p2 = _patched(fake)
        with p1, p2:
            df = rt.get_price("000001.XSHG", end_date="2026-11-03", count=3,
                              fields=["close"], skip_paused=True)
        window = [d for d in CALENDAR if d <= _date(2026, 11, 3)][-3:]
        # [10-30, 11-02, 11-03]
        self.assertEqual(list(df.index), _ts(window))
        closes = df["close"].tolist()
        self.assertTrue(np.isnan(closes[1]), "停牌日应为 NaN 行")
        self.assertEqual(closes[0], float(window[0].toordinal()))
        self.assertEqual(closes[2], float(window[2].toordinal()))

    def test_start_date_window_full_range(self):
        # start_date 窗口：[start, today] 全量日历日，停牌日 NaN 行
        suspended_day = _date(2026, 11, 2)
        rt = _runtime()
        fake = FakeRQ(suspended=(suspended_day,))
        p1, p2 = _patched(fake)
        with p1, p2:
            df = rt.get_price("000001.XSHG", start_date="2026-10-29",
                              end_date=None, fields=["close"],
                              skip_paused=True)
        window = [d for d in CALENDAR
                  if _date(2026, 10, 29) <= d <= TODAY]
        # [10-29, 10-30, 11-02, 11-03, 11-04]
        self.assertEqual(list(df.index), _ts(window))
        closes = df["close"].tolist()
        self.assertTrue(np.isnan(closes[2]), "停牌日应为 NaN 行")
        self.assertEqual(len(df), 5)


if __name__ == "__main__":
    unittest.main()

class GetPriceCountOnlyTestCase(unittest.TestCase):
    """get_price 仅传 count（无日期）：聚宽默认 end_date=当天。"""

    def test_count_only_defaults_end_to_today(self):
        rt = _runtime()
        fake = FakeRQ()
        p1, p2 = _patched(fake)
        with p1, p2:
            df = rt.get_price("000001.XSHG", count=3, fields=["close"])
        window = CALENDAR[-3:]  # 止于当天（11-04）
        self.assertEqual(list(df.index), _ts(window))
