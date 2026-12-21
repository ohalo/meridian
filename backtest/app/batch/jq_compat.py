# -*- coding: utf-8 -*-
"""聚宽（JoinQuant）→ rqalpha 兼容运行时。

在 rqalpha 回测子进程内执行：包装生成的 strategy.py 调用
`load_jq_strategy(source_path)`，它把聚宽策略源码 exec 起来，并返回
rqalpha 协议的 init / handle_bar 闭包来驱动聚宽生命周期。

## 映射约定（日线回测近似）

| 聚宽 | 本运行时 |
| --- | --- |
| initialize(context) | init(context) 时调用一次 |
| before_trading_start(context) | 每个交易日调度函数之前调用 |
| run_daily(func, time='9:30') | 每交易日调用（聚宽日内序：before_open → every_bar → 定时 → close） |
| run_weekly(func, weekday=1, time) | 周一~周五匹配时调用（聚宽 weekday 1=周一） |
| run_monthly(func, monthday=1, time) | monthday=1 → 当月首个交易日；否则当月内 ≥ monthday 的首个交易日（无则跳过并记警告） |
| run_monthly_trade_days(func, n=-1) | n=1 → 首个交易日；n=-1 → 最后一个交易日；其余按当月第 n 个交易日 |
| handle_data(context, data) | 每交易日调度函数之后调用，data=bar_dict |
| after_trading_end(context) | 每日最后调用 |
| g / log | SimpleNamespace / print 日志 |
| set_benchmark / set_order_cost / set_slippage / set_option | 仅记录到 meta（回测配置由批量层静态提取注入 config） |
| attribute_history(sec, count, unit, fields, df) | history_bars；df=True→DataFrame（索引=个股真实 bar 日期：不含当天、skip_paused 时剔除停牌日），df=False→{field: ndarray}；仅支持 '1d' |
| get_price / get_bars | 同上（窗口按真实 bar 日期裁剪；get_bars 默认不含当天，include_now=True 含） |
| get_current_data() | bar_dict 快照适配（last_price=当日收盘近似） |
| get_trade_days / is_open | get_trading_dates / 日历判断 |
| get_all_securities | all_instruments 适配（尽力提供 index/name/start_date/end_date） |
| get_stock_status | is_suspended 适配 |
| order_* / get_position(s) / cancel_order | rqalpha 同名 API 直通 |
| context | 代理：补 current_dt / previous_date / benchmark；portfolio.positions 返回带 closeable_amount 等聚宽属性的适配对象 |
| get_index_stocks / get_fundamentals / jqlib.* / 期货·期权 API | **明确报错**（本地 bundle 无 rqdatac 数据；静态扫描已预分类拦截） |

## 已知近似（文档化）

- 日内时刻调度（9:34/11:15 等）退化为日线单 bar：所有当日调度函数按时间序依次执行，
  订单统一按当日收盘价撮合（rqalpha 日线语义）。
- 复权：rqalpha 日线 bar 的复权口径与聚宽 'pre'（前复权）可能存在差异，未做换算。
- attribute_history 的 DataFrame 索引日期按交易日历推断（skip_paused 时可能与
  实际有成交的日期有细微出入）。
"""
from __future__ import annotations

import math as _math_module
import os
import re
import sys
import types
from datetime import date as _date, datetime as _datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

# rqalpha 运行时 API（本模块只在 rqalpha 回测进程内被 import）
from rqalpha import api as _rqapi
from rqalpha.model.order import (MarketOrder as _RQMarketOrder,
                                 LimitOrder as _RQLimitOrder)

# ---------------------------------------------------------------------------
# 常量与工具
# ---------------------------------------------------------------------------

_JQ_DEFAULT_HISTORY_FIELDS = ("open", "close", "high", "low", "volume")
_FIELD_ALIASES = {
    "money": "total_turnover",
    "turnover": "total_turnover",
    # 聚宽语料常见中文/涨跌停字段名
    "成交量": "volume",
    "成交额": "total_turnover",
    "开盘": "open",
    "收盘": "close",
    "最高": "high",
    "最低": "low",
    "high_limit": "limit_up",
    "low_limit": "limit_down",
    "money": "total_turnover",
    "pre_close": "prev_close",
    "last": "close",
}

# rqalpha history_bars 合法字段（实测日线 bar 不含 limit_up/limit_down，
# 传入会触发 rqalpha "invalid fields"）
_RQ_HISTORY_FIELDS = {
    "datetime", "open", "close", "high", "low", "total_turnover", "volume",
}
# 需要直读 bundle h5 补充的字段（rqalpha history_bars 不提供；
# stocks.h5 结构化列里有 limit_up/limit_down，对应聚宽 high_limit/low_limit）
_BUNDLE_EXTRA_FIELDS = {"prev_close", "paused", "limit_up", "limit_down"}

# ---------------------------------------------------------------------------
# 聚宽 query() 查询对象：本地基本面缓存（jq_local_data）执行，语法与 rqdatac 对齐
# ---------------------------------------------------------------------------

class _JQCond:
    __slots__ = ("col", "op", "value")

    def __init__(self, col, op, value):
        self.col, self.op, self.value = col, op, value

    def __repr__(self):
        return f"{self.col} {self.op} {self.value!r}"


class _JQExpr:
    """查询表达式算术节点（列/常数 加减乘除），filter/order_by 中求值。"""
    __slots__ = ("op", "a", "b")

    def __init__(self, op, a, b):
        self.op, self.a, self.b = op, a, b

    def _c(self, op, value):
        return _JQCond(self, op, value)

    def label(self, name):
        return _JQLabeled(self, str(name))

    def __lt__(self, v): return self._c("<", v)
    def __le__(self, v): return self._c("<=", v)
    def __gt__(self, v): return self._c(">", v)
    def __ge__(self, v): return self._c(">=", v)
    def __eq__(self, v): return self._c("==", v)
    def __ne__(self, v): return self._c("!=", v)

    def __hash__(self):
        return id(self)

    def _a(self, op, other):
        return _JQExpr(op, self, other)

    def __add__(self, o): return self._a("+", o)
    def __radd__(self, o): return self._a("+", o)
    def __sub__(self, o): return self._a("-", o)
    def __rsub__(self, o): return _JQExpr("-", o, self)
    def __mul__(self, o): return self._a("*", o)
    def __rmul__(self, o): return self._a("*", o)
    def __truediv__(self, o): return self._a("/", o)
    def __rtruediv__(self, o): return _JQExpr("/", o, self)

    def asc(self):
        return _JQOrder(self, False)

    def desc(self):
        return _JQOrder(self, True)

    def __repr__(self):
        return f"({self.a} {self.op} {self.b})"


class _JQOrder:
    __slots__ = ("col", "desc")

    def __init__(self, col, desc):
        self.col, self.desc = col, desc


class _JQColumn:
    def __init__(self, table, name):
        self.table, self.name = table, name

    def _c(self, op, value):
        return _JQCond(self, op, value)

    def __lt__(self, v): return self._c("<", v)
    def __le__(self, v): return self._c("<=", v)
    def __gt__(self, v): return self._c(">", v)
    def __ge__(self, v): return self._c(">=", v)
    def __eq__(self, v): return self._c("==", v)
    def __ne__(self, v): return self._c("!=", v)

    def _a(self, op, other):
        return _JQExpr(op, self, other)

    def __add__(self, o): return self._a("+", o)
    def __radd__(self, o): return self._a("+", o)
    def __sub__(self, o): return self._a("-", o)
    def __rsub__(self, o): return _JQExpr("-", o, self)
    def __mul__(self, o): return self._a("*", o)
    def __rmul__(self, o): return self._a("*", o)
    def __truediv__(self, o): return self._a("/", o)
    def __rtruediv__(self, o): return _JQExpr("/", o, self)

    def __hash__(self):
        return hash((self.table, self.name))

    def in_(self, values):
        try:
            values = list(values)
        except TypeError:
            values = [values]
        return self._c("in", values)

    def like(self, pattern):
        return self._c("like", str(pattern))

    def between(self, lo, hi):
        return self._c("between", (lo, hi))

    def label(self, name):
        return _JQLabeled(self, str(name))

    def asc(self):
        return _JQOrder(self, False)

    def desc(self):
        return _JQOrder(self, True)

    def __repr__(self):
        return f"{self.table}.{self.name}"


class _JQLabeled:
    """聚宽 query 字段/表达式的 .label(name)：输出列改名。"""

    __slots__ = ("col", "label")

    def __init__(self, col, label):
        self.col = col
        self.label = label

    def __repr__(self):
        return f"{self.col}.label({self.label!r})"


class _JQTable:
    def __init__(self, name):
        self._name = name
        self._cols = {}

    def __getattr__(self, attr):
        if attr.startswith("_"):
            raise AttributeError(attr)
        col = self._cols.get(attr)
        if col is None:
            col = self._cols[attr] = _JQColumn(self._name, attr)
        return col

    def __repr__(self):
        return f"table({self._name})"


class _JQQuery:
    def __init__(self, *selects):
        self.selects = list(selects)
        self.conds = []
        self.orders = []
        self._limit = None
        self._offset = None

    def filter(self, *conds):
        self.conds.extend(c for c in conds if isinstance(c, _JQCond))
        return self

    def order_by(self, *items):
        for item in items:
            if isinstance(item, _JQOrder):
                self.orders.append(item)
            elif isinstance(item, _JQColumn):
                self.orders.append(_JQOrder(item, False))
        return self

    def limit(self, n):
        self._limit = int(n)
        return self

    def offset(self, n):
        self._offset = int(n)
        return self


valuation = _JQTable("valuation")
indicator = _JQTable("indicator")
income = _JQTable("income")
balance = _JQTable("balance")
cash_flow = _JQTable("cash_flow")
security = _JQTable("valuation")  # security 表字段并入 valuation

_JQ_TABLE_FIELDS = {
    "valuation": {"code", "day", "a_share_market_val", "circulating_market_cap",
                  "market_cap", "pe_ratio", "pe_ratio_lyr", "pb_ratio",
                  "ps_ratio", "pcf_ratio"},
    "indicator": {"code", "day", "eps", "eps_ttm", "roe", "roe_wtd", "bps",
                  "debt_to_assets", "net_profit_margin", "net_profit_rate",
                  "gross_profit_margin",
                  "inc_revenue_year_on_year", "inc_net_profit_year_on_year",
                  # 别名（见 _JQ_FUND_ALIASES）：归母净利同比(年化) / 营收年化同比
                  "inc_net_profit_to_shareholders_year_on_year",
                  "inc_net_profit_to_shareholders_annual",
                  "inc_revenue_annual",
                  "total_asset_turnover", "roa", "inc_return",
                  # 近似计算字段（见 _build_fund_frame）
                  "inc_net_profit_annual", "inc_total_revenue_year_on_year",
                  "operation_profit_to_total_revenue", "ocf_to_revenue",
                  "ocf_to_operating_profit", "ocf_to_net_profit"},
    "income": {"code", "day", "statDate", "total_operating_revenue",
               "operating_revenue", "total_profit", "net_profit",
               "operating_profit", "financial_expense"},
    "balance": {"code", "day", "statDate", "total_assets", "total_liabilities",
                "total_owner_equities", "cash_and_cash_equivalents",
                "accounts_receivable", "inventory",
                # 近似（全流通口径/权益=净资产）
                "net_assets", "total_share", "float_share"},
    "cash_flow": {"code", "day", "statDate", "net_operate_cash_flow",
                  "net_invest_cash_flow", "net_finance_cash_flow"},
}


def jd_plain(code):
    s = str(code).strip().lower()
    if s.startswith(("sh.", "sz.")):
        return s[3:9]
    return s.split(".")[0].zfill(6)


def jd_jqcode(code):
    p = jd_plain(code)
    return f"{p}.XSHG" if p[0] in "569" or p.startswith(("11", "204")) \
        else f"{p}.XSHE"


# ---- bundle 收盘价序列缓存（get_fundamentals 估值热路径）----
# 逐日 × 逐票调 rqalpha history_bars 会触发百万级 h5 读取；这里改为
# 每票一次性整段读入（raw 不复权 close，与聚宽市值/PE 口径一致），
# 进程内缓存，按日期二分查找。
_BUNDLE_H5_FILES: dict = {}
_CLOSE_SERIES: dict = {}


def _bundle_root() -> str:
    import os
    return os.environ.get("RQALPHA_BUNDLE_PATH") or os.path.expanduser(
        "~/.rqalpha/bundle")


# ---- bundle 上市/退市日期（成分快照时点过滤 & 非活跃标的降级）----
_INSTRUMENT_DATES: list = []
_INACTIVE_WARNED: set = set()


def _parse_bundle_date(value):
    """bundle 日期字段 '2026-07-02'/'0000-00-00'/None → date|None。"""
    if not value:
        return None
    s = str(value).strip()[:10]
    if s.startswith("0000"):
        return None
    try:
        return _datetime.strptime(s, "%Y-%m-%d").date()
    except ValueError:
        return None


def _bundle_instrument_dates() -> dict:
    """{order_book_id: (listed_date|None, de_listed_date|None)}。

    读 bundle instruments.pk（与 rqalpha 合约库同源）；失败返回空 dict
    （调用方退化为不过滤/不预检）。进程内缓存一次。
    """
    if _INSTRUMENT_DATES:
        return _INSTRUMENT_DATES[0]
    dates: dict = {}
    try:
        import pickle
        path = Path(_bundle_root()) / "instruments.pk"
        with path.open("rb") as f:
            for inst in pickle.load(f):
                obid = (inst.get("order_book_id")
                        if isinstance(inst, dict) else None)
                if not obid:
                    continue
                dates[str(obid)] = (
                    _parse_bundle_date(inst.get("listed_date")),
                    _parse_bundle_date(inst.get("de_listed_date")))
    except Exception:  # noqa: BLE001
        dates = {}
    _INSTRUMENT_DATES.append(dates)
    return dates


def _bundle_field_series(code_jq: str, field: str = "close"):
    """返回 (dates int32 升序 YYYYMMDD, values float64)；无数据返回 None。

    field 为 bundle 结构化列名（close/prev_close/open/limit_up/...）。
    """
    key = (code_jq, field)
    if key in _CLOSE_SERIES:
        return _CLOSE_SERIES[key]
    import os
    try:
        import h5py
    except Exception:  # noqa: BLE001
        _CLOSE_SERIES[key] = None
        return None
    root = _bundle_root()
    result = None
    for fname in ("stocks.h5", "funds.h5", "indexes.h5"):
        path = os.path.join(root, fname)
        if not os.path.exists(path):
            continue
        try:
            fh = _BUNDLE_H5_FILES.get(fname)
            if fh is None:
                fh = _BUNDLE_H5_FILES[fname] = h5py.File(path, "r")
            if code_jq not in fh:
                continue
            dset = fh[code_jq]
            dt_arr = dset[:, "datetime"]
            if field not in dset.dtype.names:
                continue
            vals = np.asarray(dset[field], dtype="float64")
        except Exception:  # noqa: BLE001
            continue
        if not len(dt_arr):
            continue
        dates = (np.asarray(dt_arr) // 1_000_000).astype("int32")
        order = np.argsort(dates, kind="stable")
        if not np.array_equal(order, np.arange(len(dates))):
            dates, vals = dates[order], vals[order]
        result = (dates, vals)
        break
    _CLOSE_SERIES[key] = result
    return result


def _close_series(code_jq: str):
    return _bundle_field_series(code_jq, "close")


def _bundle_field_at(code, field: str, dates):
    """dates（date 对象列表）对齐的 bundle 字段数组；缺失 NaN。"""
    import numpy as _np
    out = _np.full(len(dates), _np.nan)
    if not dates:
        return out
    if field == "paused":
        # 聚宽 get_price(fields=['paused'])：停牌标记来自 suspended_days
        return _np.array([_paused_on(code, d) for d in dates], dtype=bool)
    s = _bundle_field_series(jd_jqcode(code), field)
    if s is None:
        alt = jd_jqcode(code)
        alt = f"{jd_plain(code)}.XSHE" if alt.endswith(
            ".XSHG") else f"{jd_plain(code)}.XSHG"
        s = _bundle_field_series(alt, field)
    if s is None:
        return out
    sdates, svals = s
    targets = _np.array([int(d.year) * 10000 + d.month * 100 + d.day
                         for d in dates], dtype="int32")
    idx = _np.searchsorted(sdates, targets)
    idx = _np.clip(idx, 0, len(sdates) - 1)
    ok = sdates[idx] == targets
    out[ok] = svals[idx[ok]]
    return out


_BUNDLE_FIRST_DATE: list = []


def _bundle_first_date():
    """bundle 交易日历首日（date 对象）；失败返回 None。"""
    if _BUNDLE_FIRST_DATE:
        return _BUNDLE_FIRST_DATE[0]
    try:
        import os
        p = os.path.join(_bundle_root(), "trading_dates.npy")
        arr = np.load(p).astype("int64")
        v = int(arr.min()) if len(arr) else 0
        if v > 99999999:
            v //= 1_000_000
        first = _date(v // 10000, v // 100 % 100, v % 100) if v else None
    except Exception:  # noqa: BLE001
        first = None
    _BUNDLE_FIRST_DATE.append(first)
    return first


_SUSPENDED_CACHE: dict = {}


def _paused_on(code, day) -> bool:
    """当日是否停牌（bundle suspended_days.h5）。"""
    key = jd_jqcode(code)
    days = _SUSPENDED_CACHE.get(key)
    if days is None:
        days = set()
        try:
            import os
            import h5py
            p = os.path.join(_bundle_root(), "suspended_days.h5")
            if os.path.exists(p):
                fh = _BUNDLE_H5_FILES.get("__susp__")
                if fh is None:
                    fh = _BUNDLE_H5_FILES["__susp__"] = h5py.File(p, "r")
                if key in fh:
                    days = {int(v) for v in fh[key][:]}
        except Exception:  # noqa: BLE001
            pass
        _SUSPENDED_CACHE[key] = days
    if not days:
        return False
    return day.year * 10000 + day.month * 100 + day.day in days


def _field_on(code_plain_or_jq, field, day_str):
    """该日（或之前最近交易日）bundle 字段值；无数据/非正值 None。"""
    s = _bundle_field_series(jd_jqcode(code_plain_or_jq), field)
    if s is None:
        alt = jd_jqcode(code_plain_or_jq)
        alt = f"{jd_plain(code_plain_or_jq)}.XSHE" if alt.endswith(
            ".XSHG") else f"{jd_plain(code_plain_or_jq)}.XSHG"
        s = _bundle_field_series(alt, field)
    if s is None:
        return None
    d = str(day_str).replace("-", "")[:8]
    if len(d) != 8 or not d.isdigit():
        return None
    dates, values = s
    i = int(np.searchsorted(dates, np.int32(int(d)), side="right")) - 1
    if i < 0:
        return None
    v = float(values[i])
    return v if v > 0 else None


def _close_on(code_plain_or_jq, day_str):
    """该日（或之前最近交易日）收盘价；无数据 None。"""
    return _field_on(code_plain_or_jq, "close", day_str)

# JQ 字段 → 本地帧列名（None=同名）；价格依赖字段单独集合
_JQ_FUND_ALIASES = {
    "pe_ratio_lyr": "pe_ratio_last_year",
    "pe_ratio_last_year": "pe_ratio_last_year",
    "roe_wtd": "roe", "net_profit_rate": "net_profit_margin",
    "inc_net_profit_annual": "inc_net_profit_annual",
    # 聚宽 balance.total_liability（单数）= 本地 total_liabilities
    "total_liability": "total_liabilities",
    # 聚宽 indicator.inc_total_revenue_year_on_year = 营业总收入同比
    "inc_total_revenue_year_on_year": "inc_revenue_year_on_year",
    # 聚宽 indicator.inc_net_profit_to_shareholders_year_on_year（归母净利润
    # 同比）= 东财 yjbb「净利润-同比增长」（归母口径）→ inc_net_profit_
    # year_on_year（实证：35.精选价值 run 826d493b「不支持字段」）
    "inc_net_profit_to_shareholders_year_on_year":
        "inc_net_profit_year_on_year",
    # 聚宽 indicator.inc_net_profit_to_shareholders_annual（归母净利润
    # 年化同比）：沿 inc_net_profit_annual 先例用报告期同比近似
    # （实证：82.实盘模拟的小盘股 rerun 212f87a7「不支持字段」）
    "inc_net_profit_to_shareholders_annual": "inc_net_profit_year_on_year",
    # 聚宽 indicator.inc_revenue_annual（营收年化同比）：本地用报告期营收
    # 同比近似（沿 inc_net_profit_annual 先例，见 _build_fund_frame；
    # 实证：82.实盘模拟的小盘股 run 62eefec1「不支持字段」）
    "inc_revenue_annual": "inc_revenue_year_on_year",
    # 聚宽 balance.net_assets（净资产）= 股东权益
    "net_assets": "total_owner_equities",
}
_JQ_PRICE_FIELDS = {
    "pe_ratio", "pe_ratio_last_year", "pb_ratio", "ps_ratio", "pcf_ratio",
    "market_cap", "a_share_market_val", "circulating_market_cap",
    # 依赖当日行情/股本的近似字段（_attach_valuation 提供）
    "turnover_ratio", "capitalization", "circulating_cap",
    "total_share", "float_share",
}
# 本地免费数据无对应 → 用到即报错（避免 NaN 静默扭曲选股）
# 已提供：roa/inc_return（TTM 近似）、gross_profit_margin（销售毛利率）、
# financial_expense/operating_profit/total_profit（利润表摘要）、
# turnover_ratio/capitalization/total_share/float_share（成交量+股本近似）、
# net_assets（=股东权益）、inc_total_revenue_year_on_year（=营收同比）、
# inc_net_profit_to_shareholders_year_on_year（=净利同比）、
# inc_revenue_annual（≈营收同比）
_JQ_MISSING_FIELDS = {
    "current_ratio", "quick_ratio",
    "fixed_assets", "dividend_ratio",
    # 研发支出：东财批量摘要接口无此列（仅逐股 F10 利润表有）
    "development_expenditure",
    # 流动资产/负债合计：东财资负摘要（stock_zcfz_em）无此明细列。
    # 此前 SELECT 路径静默 None 占位 → 策略 dropna 后股票池清空、
    # 全期 0 成交（no_trade 假象；实证：35.精选价值 rerun 8ff12a40）。
    # 显式报错符合本集合「避免 NaN 静默扭曲选股」的设计。
    "total_current_assets", "total_current_liability",
}

# macro.run_query 本地支持的月度宏观表（jq_local_data.ensure_macro_month，
# 统计局官方口径）。其余聚宽宏观表/子字段本地免费数据无源 → 用到即显式报错，
# 避免 NaN 静默扭曲择时信号。
_JQ_MACRO_TABLES = {
    "MAC_MANUFACTURING_PMI": ("pmi",),
    "MAC_NONMANUFACTURING_PMI": ("pmi",),
    "MAC_MONEY_SUPPLY_MONTH": ("m2",),
}

_UNIT_MAP = {
    "1d": "1d", "1D": "1d", "day": "1d", "daily": "1d",
    "5d": "1w",  # 聚宽 5 日≈周线（日历周近似）
    "1w": "1w", "1W": "1w", "week": "1w", "weekly": "1w",
    "1M": "1M", "month": "1M", "monthly": "1M",
}

_UNSUPPORTED_APIS = {
    "get_index_stocks": "指数成分数据（需要 rqdatac，本地 bundle 不支持）",
    "get_fundamentals": "基本面数据（需要 rqdatac，本地 bundle 不支持）",
    "get_industry": "行业数据（需要 rqdatac）",
    "get_concept": "概念板块数据（需要 rqdatac）",
    "get_sz50_stocks": "上证50成分（需要 rqdatac）",
    "get_csi500_stocks": "中证500成分（需要 rqdatac）",
    "get_margin_stocks": "融资融券标的（需要 rqdatac）",
    "get_money_flow": "资金流数据（需要 rqdatac）",
}


def _to_date(value) -> _date:
    if isinstance(value, _datetime):
        return value.date()
    if isinstance(value, _date):
        return value
    text = str(value).strip()
    # 聚宽日期入参常见三种格式：'2026-01-31' / '20260131' / '2026/01/31'
    candidates = (text[:10], text)
    for fmt in ("%Y-%m-%d", "%Y%m%d", "%Y/%m/%d"):
        for cand in candidates:
            try:
                return _datetime.strptime(cand, fmt).date()
            except ValueError:
                continue
    raise ValueError(f"无法解析日期: {value!r}")


def _to_datetime_str(value) -> str:
    return _to_date(value).strftime("%Y-%m-%d")


def _bar_date(value) -> _date:
    """rqalpha bar datetime int（YYYYMMDDHHMMSS，日线时间位全零）→ date。"""
    s = str(int(value))
    if len(s) < 8:
        raise ValueError(f"无法解析 bar datetime: {value!r}")
    return _date(int(s[:4]), int(s[4:6]), int(s[6:8]))


def _parse_time_str(time_str: str):
    """'9:30'/'09:30'/'every_bar'/'before_open'/'open'/'close' → 排序键（分钟）。

    聚宽日线内顺序：before_open（开盘集合竞价前）→ every_bar（日线 bar）
    → '9:30' 等定时调度 → close。every_bar 虚拟时间仍呈现 9:31（首个可交易
    分钟，执行处按 description 识别）。
    """
    text = str(time_str or "9:30").strip().lower()
    if text in ("before_open", "pre_open", "before_auction",
                "before_open_auction"):
        return 9 * 60 + 15
    if text in ("every_bar", "every_bar()"):
        return 9 * 60 + 29
    if text in ("open", "auction", "morning"):
        return 9 * 60 + 30
    if text in ("close", "after_close", "afternoon_close"):
        return 15 * 60
    try:
        hour, minute = text.split(":")[:2]
        return int(hour) * 60 + int(minute)
    except (ValueError, AttributeError):
        return 0


def _normalize_fields(fields):
    if fields is None:
        return list(_JQ_DEFAULT_HISTORY_FIELDS)
    if isinstance(fields, str):
        fields = [fields]
    return [_FIELD_ALIASES.get(str(f), str(f)) for f in fields]


def strip_preamble(text: str) -> str:
    """剥离策略 .txt 文件里代码之外的文章头尾（compile 探测）。

    聚宽下载文件常见格式：文章说明 → "原文策略源码如下：" → 代码 →（可能有）尾部说明。
    策略：从首个"像代码"的行开始探测 compile；失败时从尾部逐行回退（限 80 行内），
    仍失败则全量回退。返回纯代码文本。
    """
    lines = text.splitlines()
    # 1) 找到首个像代码的行
    start = 0
    code_prefixes = ("import ", "from ", "def ", "class ", "#", "@", "g.", "log.")
    for idx, line in enumerate(lines):
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith(code_prefixes) or stripped.startswith("if ") \
                or stripped.startswith("for ") or stripped.startswith("while "):
            start = idx
            break
    else:
        return text

    def _try_compile(segment_lines):
        segment = "\n".join(segment_lines)
        try:
            compile(segment, "<jq_probe>", "exec")
            return True
        except (SyntaxError, ValueError):
            return False

    # 2) 整段探测
    if _try_compile(lines[start:]):
        return "\n".join(lines[start:])

    # 3) 尾部回退：仅当被裁掉的部分「不像代码」（文章尾部说明）时才接受裁剪。
    #    若裁掉区域含代码特征行（def/class/import/return 等），说明源码中段有
    #    真语法错误（如混入全角字符）——静默裁剪会丢代码、制造莫名其妙的
    #    NameError；此时保留全文让 rqalpha 报出真实 SyntaxError。
    code_line_prefixes = ("def ", "class ", "import ", "from ", "return ",
                          "if ", "for ", "while ", "else", "elif", "@", "g.",
                          "log.", "print(", "run_")

    def _cut_region_is_prose(segment_lines):
        for line in segment_lines:
            stripped = line.strip()
            if not stripped:
                continue
            if stripped.startswith(code_line_prefixes):
                return False
        return True

    for limit in (80, len(lines)):
        end = len(lines)
        floor = max(start, len(lines) - limit)
        while end > floor:
            end -= 1
            if _try_compile(lines[start:end]):
                if _cut_region_is_prose(lines[end:]):
                    return "\n".join(lines[start:end])
                # 裁掉的是代码 → 拒绝裁剪，落到兜底
                break
    # 4) 兜底：返回去头部文本（让 rqalpha 报真实语法错）
    return "\n".join(lines[start:])


def read_source_text(path: str) -> str:
    """读取策略源文件（utf-8 → gbk 容错）。"""
    with open(path, "rb") as handle:
        raw = handle.read()
    for encoding in ("utf-8", "utf-8-sig", "gbk"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


# ---------------------------------------------------------------------------
# 聚宽对象适配
# ---------------------------------------------------------------------------

class _JQG:
    """聚宽全局对象 g。

    语料库常见写法 `if g.last_update_month == context.current_dt.month:` 在
    首轮读取未赋值属性——聚宽环境下不会中断回测，这里读取未设置属性返回 None
    保持同样的宽松语义（下划线开头的特殊属性仍正常抛错，避免干扰 pickle 等）。
    """

    def __getattr__(self, attr):
        if attr.startswith("__"):
            raise AttributeError(attr)
        return None

    def __repr__(self):
        return f"g{tuple(self.__dict__)}"


class _JQLog:
    """聚宽 log 对象 → print（进入 rqalpha run.log，批量层可捕获）。

    语料库中 log.set_level('order', 'error') 出现 500+ 次——set_level
    为最常见的聚宽 API 之一，这里 no-op 兼容（级别控制不影响回测结果）。
    """

    def __init__(self):
        self.levels = {}

    def _emit(self, level: str, *args):
        # 聚宽 log 惯例 %-风格插值（log.info("x=%s", v)）；插值失败退化为拼接
        if len(args) >= 2 and isinstance(args[0], str):
            try:
                text = args[0] % args[1:]
            except (TypeError, ValueError):
                text = " ".join(str(a) for a in args)
        else:
            text = " ".join(str(a) for a in args)
        print(f"[JQ-{level}] {text}", flush=True)

    def set_level(self, module=None, level=None, **kwargs):
        """log.set_level('order', 'error') 等——no-op，仅记录。"""
        if module is not None:
            self.levels[str(module)] = str(level)

    def info(self, *args, **kwargs):
        self._emit("INFO", *args)

    def warn(self, *args, **kwargs):
        self._emit("WARN", *args)

    def warning(self, *args, **kwargs):
        self._emit("WARN", *args)

    def error(self, *args, **kwargs):
        self._emit("ERROR", *args)

    def debug(self, *args, **kwargs):
        self._emit("DEBUG", *args)

    def critical(self, *args, **kwargs):
        self._emit("ERROR", *args)

    def log(self, level, *args, **kwargs):
        self._emit(str(level).upper(), *args)


class _SecurityInfo:
    """聚宽 get_security_info 返回对象适配。"""

    def __init__(self, instrument, obid: str):
        self.order_book_id = obid
        self.code = obid
        self.display_name = str(getattr(instrument, "symbol", None) or obid)
        self.name = str(getattr(instrument, "full_name", None)
                        or getattr(instrument, "symbol", None) or obid)
        listed = getattr(instrument, "listed_date", None)
        delisted = getattr(instrument, "de_listed_date", None)
        self.start_date = _to_date(listed) if listed is not None else None
        self.end_date = _to_date(delisted) if delisted is not None else None
        inst_type = (getattr(instrument, "type", None)
                     or getattr(instrument, "instrument_type", None)
                     or getattr(instrument, "asset_type", None))
        self.type = str(inst_type) if inst_type is not None else ""

    def __repr__(self):
        return f"SecurityInfo({self.order_book_id}, {self.name})"


class MarketOrderStyle(_RQMarketOrder):
    """聚宽 MarketOrderStyle（可选保护价）——日线回测按市价撮合近似。

    保护价语义依赖分时行情，日线批量回测与聚宽日线回测同样忽略之；
    必须继承 rqalpha MarketOrder 具体类——order_value 等入口的类型校验
    只认 (MarketOrder, LimitOrder, ...) 具体类而非 OrderStyle 基类。
    """

    def __init__(self, limit_price=None, **kwargs):
        super().__init__()


class LimitOrderStyle(_RQLimitOrder):
    """聚宽 LimitOrderStyle(price) → rqalpha LimitOrder（日线限价撮合）。"""

    def __init__(self, price=None, **kwargs):
        super().__init__(0.0 if price is None else price)


class OrderCost:
    """聚宽 OrderCost 容器（仅记录，撮合费用由 config 静态注入）。"""

    def __init__(self, open_tax=0.0, close_tax=0.0, open_commission=0.0,
                 close_commission=0.0, close_today_commission=0.0,
                 min_commission=0.0, **extra):
        self.open_tax = open_tax
        self.close_tax = close_tax
        self.open_commission = open_commission
        self.close_commission = close_commission
        self.close_today_commission = close_today_commission
        self.min_commission = min_commission
        self.extra = extra

    def __repr__(self):
        return (f"OrderCost(open_tax={self.open_tax}, close_tax={self.close_tax}, "
                f"open_commission={self.open_commission}, "
                f"close_commission={self.close_commission}, "
                f"min_commission={self.min_commission})")


class FixedSlippage:
    def __init__(self, value=0.0, **kwargs):
        self.value = value

    def __repr__(self):
        return f"FixedSlippage({self.value})"


class PriceRelatedSlippage:
    def __init__(self, value=0.0, **kwargs):
        self.value = value

    def __repr__(self):
        return f"PriceRelatedSlippage({self.value})"


class VolMatchSlippage:
    def __init__(self, *args, **kwargs):
        pass

    def __repr__(self):
        return "VolMatchSlippage()"


class PerTrade:
    """聚宽逐笔费用模型（set_commission 参数，语料 ~56 处）。

    v1 仅容器化记录（meta.commission），不做逐笔费用精细映射——
    费用仍以 set_order_cost 声明值（config/decider）或 rqalpha 默认为准。
    """

    def __init__(self, buy_cost=0.0, sell_cost=0.0, buy_type=None,
                 sell_type=None, min_cost=5.0, **extra):
        self.buy_cost = buy_cost
        self.sell_cost = sell_cost
        self.buy_type = buy_type
        self.sell_type = sell_type
        self.min_cost = min_cost
        self.extra = extra

    def __repr__(self):
        return (f"PerTrade(buy_cost={self.buy_cost}, sell_cost={self.sell_cost}, "
                f"min_cost={self.min_cost})")


class SubPortfolioConfig:
    """聚宽子账户配置（set_subportfolios 参数，语料 ~50 处）。

    v1 单账户回测：仅容器化记录，不实际分账。
    """

    def __init__(self, type="parent", cash=None, commissions=None,
                 slippage=None, positions=None, **extra):
        self.type = type
        self.cash = cash
        self.commissions = commissions
        self.slippage = slippage
        self.positions = positions
        self.extra = extra

    def __repr__(self):
        return f"SubPortfolioConfig(type={self.type!r}, cash={self.cash})"


class JQPositionAdapter:
    """rqalpha Position → 聚宽 Position 属性适配（只做多）。"""

    def __init__(self, position, runtime=None):
        self._pos = position
        self._rt = runtime

    @property
    def security(self):
        return self._pos.order_book_id

    @property
    def order_book_id(self):
        return self._pos.order_book_id

    @property
    def quantity(self):
        return self._pos.quantity

    @property
    def long_amount(self):
        return self._pos.quantity

    @property
    def amount(self):
        return self._pos.quantity

    def _closeable(self):
        """聚宽可卖数量（T+1：昨日存量为准；再扣除未成交卖单）。"""
        old_qty = getattr(self._pos, "_old_quantity", None)
        closable = getattr(self._pos, "closable", self._pos.quantity)
        if old_qty is None:
            return closable
        try:
            return max(0, min(int(old_qty), int(closable)))
        except (TypeError, ValueError):
            return closable

    @property
    def closeable_amount(self):
        return self._closeable()

    @property
    def sellable_amount(self):
        """聚宽可卖数量——与 closeable_amount 同语义（T+1 卖出闸门）。"""
        return self._closeable()

    @property
    def avg_cost(self):
        return getattr(self._pos, "avg_price", 0.0)

    @property
    def acc_avg_cost(self):
        """聚宽累计持仓成本——本地以当前持仓成本 avg_cost 别名实现。

        聚宽口径含已实现盈亏摊薄（部分卖出后与 avg_cost 分化）；语料用法
        以「清仓再建仓」为主（两者等价），作 boughtcost 阈值语义一致。
        """
        return self.avg_cost

    @property
    def init_time(self):
        """聚宽建仓时间（datetime）。runtime 每根 bar 结束后对新建仓盖章；
        当根 bar 内新建仓尚未盖章 → 以当前时刻兜底（自愈合，日级回测下
        时刻差异可忽略）。零持仓/无 runtime 返回 None。"""
        if self._rt is None:
            return None
        try:
            if not (self.quantity or 0):
                return None
        except Exception:  # noqa: BLE001
            return None
        times = self._rt._pos_init_times
        t = times.get(self.security)
        if t is None:
            t = self._rt._context.now
            times[self.security] = t
        return t

    @property
    def transact_time(self):
        """聚宽最近交易时间（datetime）：最近一次持仓数量变动的成交时刻。

        runtime 每 bar 结束按数量差分盖章（_stamp_positions）；零持仓/
        无 runtime 返回 None。实证：策略「82回报社区」用它当 get_price 的
        end_date——旧桩返回 None 会连锁触发下游误导报错。
        """
        if self._rt is None:
            return None
        try:
            if not (self.quantity or 0):
                return None
        except Exception:  # noqa: BLE001
            return None
        return self._rt._pos_last_trade.get(self.security)

    # 聚宽 Position 属性名 → rqalpha Position 属性名
    _ALIASES = {
        "price": "last_price",       # 聚宽 positions[x].price（最新价）
        "value": "market_value",     # 聚宽 positions[x].value（市值）
        "average_cost": "avg_price",
        # 聚宽 positions[x].last_sale_price（最新成交价，CAPM 类策略用）
        "last_sale_price": "last_price",
        # 聚宽 total_amount=该标的总持仓——策略常用 `positions[x].total_amount == 0`
        # 判断未持有；缺失/None 会让买入逻辑被静默跳过（零成交假成功的根因之一）
        "total_amount": "quantity",
    }

    def __getattr__(self, name):
        mapped = self._ALIASES.get(name)
        if mapped is not None:
            try:
                return getattr(self._pos, mapped)
            except AttributeError:
                pass
        # 其余属性透传 rqalpha Position（avg_price/market_value/pnl...）
        return getattr(self._pos, name)

    def __repr__(self):
        return f"JQPosition({self.security}, qty={self.quantity})"


class JQPositionsDict(dict):
    """聚宽 portfolio.positions：值适配 + 缺失代码返回零持仓（聚宽语义）。"""

    def __init__(self, raw_positions, runtime=None):
        super().__init__()
        self._raw = raw_positions or {}
        self._runtime = runtime
        for obid, pos in self._raw.items():
            self[obid] = JQPositionAdapter(pos, runtime)

    def __missing__(self, key):
        return JQPositionAdapter(_ZeroPosition(key), self._runtime)

    def items(self):
        return dict.items(self)

    def keys(self):
        return dict.keys(self)

    def values(self):
        return dict.values(self)

    def get(self, key, default=None):
        return dict.get(self, key, default) or default

    def has_key(self, key):
        # py2 遗留写法（聚宽老语料常见 positions.has_key）；dict 子类可安全补，
        # 裸 dict 则无解（CPython 内置类型不可 monkeypatch）
        return key in self


class _ZeroPosition:
    """缺失持仓的零值适配（聚宽对未持有代码返回空 Position）。"""

    # 数值型属性给 0.0（避免策略对 None 做算术）；其余给 None
    _NUMERIC = frozenset({
        "price", "value", "market_value", "avg_price", "average_cost",
        "last_price", "prev_close", "equity", "pnl", "transaction_cost",
        "total_amount", "amount", "long_amount", "closeable_amount",
    })

    def __init__(self, obid):
        self.order_book_id = obid
        self.quantity = 0
        self.amount = 0
        self.total_amount = 0
        self.long_amount = 0
        self.closeable_amount = 0
        self.avg_price = 0.0
        self.market_value = 0.0
        self.closable = 0
        self._old_quantity = 0

    def __getattr__(self, name):
        if name in self._NUMERIC:
            return 0.0
        return None


class JQPortfolioProxy:
    """rqalpha portfolio → 聚宽 portfolio 属性适配。

    语料高频缺失属性：available_cash（428 处）、positions_value（52 处）、
    subportfolios（8 处）——在此补齐。
    """

    def __init__(self, runtime):
        self._runtime = runtime

    @property
    def positions(self):
        real = getattr(self._runtime._context, "portfolio", None)
        if real is None:
            return JQPositionsDict({}, self._runtime)
        return JQPositionsDict(getattr(real, "positions", {}),
                               self._runtime)

    @property
    def available_cash(self):
        """聚宽可用资金 ≈ rqalpha cash（日线撮合下二者一致）。"""
        real = getattr(self._runtime._context, "portfolio", None)
        return getattr(real, "cash", 0.0)

    @property
    def inout_cash(self):
        """聚宽净入金：无出入金的全新回测 = 初始资金。

        语料用法：total_value/inout_cash*100（累计收益指数）、
        total_value - inout_cash（累计盈亏）。
        """
        try:
            return float(
                self._runtime._context.run_info.stock_starting_cash)
        except Exception:  # noqa: BLE001
            return 0.0

    def _raw_positions(self):
        real = getattr(self._runtime._context, "portfolio", None)
        return getattr(real, "positions", {}) if real is not None else {}

    @property
    def long_positions(self):
        return JQPositionsDict(
            {k: v for k, v in self._raw_positions().items()
             if (getattr(v, "quantity", 0) or 0) > 0}, self._runtime)

    @property
    def short_positions(self):
        return JQPositionsDict(
            {k: v for k, v in self._raw_positions().items()
             if (getattr(v, "quantity", 0) or 0) < 0}, self._runtime)

    @property
    def long_cost(self):
        return sum((getattr(v, "avg_price", 0) or 0)
                   * (getattr(v, "quantity", 0) or 0)
                   for v in self._raw_positions().values()
                   if (getattr(v, "quantity", 0) or 0) > 0)

    @property
    def short_cost(self):
        return sum((getattr(v, "avg_price", 0) or 0)
                   * abs(getattr(v, "quantity", 0) or 0)
                   for v in self._raw_positions().values()
                   if (getattr(v, "quantity", 0) or 0) < 0)

    @property
    def positions_value(self):
        """持仓市值合计（逐标的取当日 bar 收盘价，缺失回退成本价）。"""
        real = getattr(self._runtime._context, "portfolio", None)
        if real is None:
            return 0.0
        total = 0.0
        bar_dict = self._runtime._bar_dict
        for obid, pos in (getattr(real, "positions", {}) or {}).items():
            qty = getattr(pos, "quantity", 0) or 0
            if qty <= 0:
                continue
            price = None
            if bar_dict is not None:
                try:
                    price = bar_dict[obid].close
                except Exception:
                    price = None
            if price is None:
                price = getattr(pos, "avg_price", 0.0) or 0.0
            total += qty * price
        return total

    @property
    def returns(self):
        """聚宽 portfolio.returns：累计收益率（total_value/starting_cash - 1）。"""
        real = getattr(self._runtime._context, "portfolio", None)
        if real is None:
            return 0.0
        total = getattr(real, "total_value", None)
        start = getattr(real, "starting_cash", None) or 0
        try:
            if total is None or not start:
                return 0.0
            return float(total) / float(start) - 1.0
        except (TypeError, ValueError, ZeroDivisionError):
            return 0.0

    @property
    def subportfolios(self):
        """聚宽子账户列表：单账户回测 = [自身]（语料 4 处
        `context.portfolio.subportfolios[0]`，空列表会 IndexError）。"""
        return [self]

    def __getattr__(self, name):
        real = getattr(self._runtime._context, "portfolio", None)
        if real is None:
            raise AttributeError(name)
        return getattr(real, name)


class _JQRunParams:
    """聚宽 context.run_params：回测窗口与运行模式。

    type：批量回测 'back_test'；模拟重放后端注入 BQ_JQ_MODE=sim_trade
    → 'sim_trade'（语料常见 `run_params.type != 'sim_trade'` 区分场景）。
    """

    def __init__(self, ctx):
        self._ctx = ctx

    @property
    def start_date(self):
        return _to_date(self._ctx.run_info.start_date)

    @property
    def end_date(self):
        return _to_date(self._ctx.run_info.end_date)

    @property
    def frequency(self):
        return "1d"

    @property
    def type(self):
        mode = os.environ.get("BQ_JQ_MODE", "").strip().lower()
        return ("sim_trade"
                if mode in ("sim_trade", "paper", "simulate") else "back_test")

    @property
    def universe(self):
        try:
            return set(self._ctx.universe or ())
        except Exception:  # noqa: BLE001
            return set()


def _inout_cash_fn(*args, **kwargs):
    # 聚宽同限制：inout_cash 仅模拟盘/实盘可用；批量回测无法注入资金，
    # 显式报错优于静默 no-op 扭曲收益曲线
    raise NotImplementedError(
        "inout_cash 仅模拟盘/实盘账户支持（聚宽同款限制），批量回测不能注入资金")


# 聚宽研究环境社区助手函数：本地无可靠实现（语义无法从语料考证），
# 预置显式报错——import * 能取到名字，调用给明确信息（优于 NameError，
# 更优于猜测语义静默扭曲交易逻辑）
_KUANKE_UNAVAILABLE = ()  # 原 10 个名称已全部 best-effort 实现（见下）

# kuanke.wizard 家族社区助手单一来源清单：exports dict 注入 +
# kuanke.user_space_api 模块属性注入共用（裸名在策略命名空间预置）。
# 2026-12-15 新增 best-effort 实现：语义考证与各函数 docstring 一致，
# 推断语义者首次调用打 WARNING（run.log 可见，不静默扭曲）。
_KUANKE_EXPORTS = (
    "get_industry_stocks", "financial_data_filter_dayu",
    "financial_data_filter_qujian", "ipo_days_dayu",
    "security_stoploss", "security_stopprofit",
    "financial_data_filter_xiaoyu", "MA_judge_duotou", "MACD_judge_jincha",
    "situation_filter_dayu", "situation_filter_dayu_ma",
    "order_style", "judge_security_max_proportion",
    "max_buy_value_or_amount",
    "portfolio_stoploss", "portfolio_max_stoploss", "portfolio_stopprofit",
    "index_stoploss_diefu", "get_index_weights",
    # 2026-12-15 语料普查第二批（家族镜像/扩展，语义考证见各 docstring）
    "MACD_judge_sicha", "MA_judge_jincha", "MA_judge_sicha",
    "MA_judge_kongtou", "situation_filter_xiaoyu_ma", "n_day_chg_dayu",
    "ipo_days_qujian", "MA_VOLUME_judge_sicha", "ATR_judge_xiaoyu",
    "index_stoploss_sicha", "sell_by_amount_or_percent_or_none",
    "get_circulating_market_cap",
    # 2026-12-15 第三批（全量裸名扫描 + 语境考证）
    "MACD_judge_duotou", "n_day_chg_xiaoyu", "BBands_lowerband_judge_dayu",
    "get_sort_dataframe", "get_industries", "get_valuation",
)

# 无本地数据源的 API：显式报错桩（优于 NameError，run.log 自解释）
_UNAVAILABLE_APIS = {
    "get_ticks": "tick 级数据（日线批量回测仅提供日线）",
    "get_current_tick": "tick 级数据（日线批量回测仅提供日线）",
    "money_flow_dayu": "net_pct_main 等资金流字段（需 rqdatac，本地免费源无）",
    "money_flow_xiaoyu": "net_pct_main 等资金流字段（需 rqdatac，本地免费源无）",
    "get_concept_stocks": "概念板块成分（需 rqdatac，本地免费源无）",
    "unsubscribe_all": "实时订阅/退订 API（日线批量回测不支持）",
}

# 聚宽 get_industries('sw_l1')：申万 2021 修订现行 31 个一级行业
# （固定快照——免费源无历史行业口径；废止旧代码如采掘 801020 不含）
_SW_L1_INDUSTRIES = (
    ("801010", "农林牧渔"), ("801030", "基础化工"), ("801040", "钢铁"),
    ("801050", "有色金属"), ("801080", "电子"), ("801110", "家用电器"),
    ("801120", "食品饮料"), ("801130", "纺织服饰"), ("801140", "轻工制造"),
    ("801150", "医药生物"), ("801160", "公用事业"), ("801170", "交通运输"),
    ("801180", "房地产"), ("801200", "商贸零售"), ("801210", "社会服务"),
    ("801230", "综合"), ("801710", "建筑材料"), ("801720", "建筑装饰"),
    ("801730", "电力设备"), ("801740", "国防军工"), ("801750", "计算机"),
    ("801760", "传媒"), ("801770", "通信"), ("801780", "银行"),
    ("801790", "非银金融"), ("801880", "汽车"), ("801890", "机械设备"),
    ("801950", "煤炭"), ("801960", "石油石化"), ("801970", "环保"),
    ("801980", "美容护理"),
)


def _unavailable_api(name, reason):
    """无源 API 显式报错桩工厂。"""
    def _raise(*args, **kwargs):
        raise NotImplementedError(f"{name}: {reason}")
    return _raise


def _nan_amount_guard(name, args, kwargs):
    """下单金额参数为 NaN/inf → True（调用方跳单并 WARNING）。

    上游 NaN（停牌 NaN 填充/无效 alpha 进入仓位计算）会让 rqalpha 内部
    int(Decimal(NaN)) 崩溃杀死整个 run；跳单好于全局中止（WARNING 可见）。
    """
    for a in args[1:]:
        if isinstance(a, float) and (_math_module.isnan(a)
                                     or _math_module.isinf(a)):
            return True
    for k in ("amount", "value", "cash_amount", "percent", "money"):
        v = kwargs.get(k)
        if isinstance(v, float) and (_math_module.isnan(v)
                                     or _math_module.isinf(v)):
            return True
    return False


_PY2_ITERITEMS_RE = re.compile(r"\.iteritems\(\)")
_PY2_HAS_KEY_RE = re.compile(
    r"([A-Za-z_]\w*(?:\.[A-Za-z_]\w*|\[[^\[\]]+\])?)"
    r"\.has_key\(\s*([^()]+?)\s*\)")


def _fix_py2_dict_calls(text):
    """py2 遗留 dict 调用 → py3 等价；返回 (新文本, 是否有改动)。

    老语料（py2 时代聚宽文章）用 dict.iteritems()/has_key()——在现行
    py3 平台（含现行聚宽）本就报错；转换恢复语料意图，交易逻辑不变：
    - .iteritems() → .items()
    - expr.has_key(k) → (k in expr)
    """
    out = _PY2_ITERITEMS_RE.sub(".items()", text)
    out = _PY2_HAS_KEY_RE.sub(r"(\2 in \1)", out)
    return out, out != text


def _kuanke_unavailable(name):
    def _fn(*args, **kwargs):
        raise NotImplementedError(
            f"{name}: 聚宽研究环境社区助手函数，本地无实现"
            "（语义无法从语料考证，拒绝猜测以免静默扭曲交易逻辑）")
    return _fn


class JQContextProxy:
    """rqalpha context → 聚宽 context 适配（补 current_dt/previous_date 等）。

    now/current_dt 支持「虚拟时间」：调度函数执行期间呈现其注册时刻
    （run_daily(fn, '9:30') → 当天 9:30），使聚宽常见的盘中时间闸门
    （`if hour == 9 and minute == 30`）在日线近似下也能正确放行。
    """

    def __init__(self, runtime, context):
        object.__setattr__(self, "_rt", runtime)
        object.__setattr__(self, "_ctx", context)

    @property
    def portfolio(self):
        return JQPortfolioProxy(self._rt)

    @property
    def subportfolios(self):
        """聚宽 context.subportfolios：SubPortfolio 列表。

        批量回测为单账户模式 → 含 1 个元素（portfolio 代理，提供
        long_positions/short_positions/positions/total_value/cash 等）。
        实证：策略「懒人超额收益」在 handle_bar 调
        context.subportfolios[0].total_value，透传 StrategyContext 崩溃。
        """
        return [self.portfolio]

    @property
    def run_params(self):
        return _JQRunParams(self._ctx)

    @property
    def now(self):
        virtual = getattr(self._rt, "_virtual_now", None)
        if virtual is not None:
            return virtual
        return self._ctx.now

    @property
    def current_dt(self):
        return self.now

    @property
    def previous_date(self):
        if self._rt._feed is not None:
            today = _to_date(self._ctx.now.date())
            span_start = _to_datetime_str(today - timedelta(days=30))
            days = self._rt._trading_dates(span_start,
                                           _to_datetime_str(today))
            prev = [d for d in days if _to_date(d) < today]
            return _to_date(prev[-1]) if prev else None
        try:
            prev = _rqapi.get_previous_trading_date(_to_datetime_str(self._ctx.now.date()))
            return _to_date(prev)
        except Exception:
            return None

    @property
    def benchmark(self):
        return self._rt.meta.get("benchmark")

    def __getattr__(self, name):
        return getattr(object.__getattribute__(self, "_ctx"), name)

    def __setattr__(self, name, value):
        object.__setattr__(self, name, value)

    def __repr__(self):
        return f"JQContext(now={self._ctx.now})"


class _JQQuote:
    """get_current_data()[sec] 的报价适配（日线近似：当日 bar）。

    停牌/退市无当日 bar 时回退 bundle 最近收盘价（聚宽返回的是昨收口径，
    策略常见 `low_limit < day_open < high_limit` 比较，None 会直接崩）。
    """

    def __init__(self, bar=None, obid="", runtime=None):
        self._bar = bar
        self._rt = runtime
        self._sec = obid
        self.security_name = obid
        self.name = getattr(bar, "order_book_id", obid) if bar else obid

    def _fallback_close(self):
        if self._rt is None:
            return None
        try:
            return _close_on(self._sec,
                             _to_date(self._rt._context.now).isoformat())
        except Exception:  # noqa: BLE001
            return None

    @property
    def code(self):
        """聚宽报价 .code = 证券代码（语料用于退市过滤列表推导）。"""
        return self._sec

    @property
    def paused(self):
        if self._rt is None:
            return False
        try:
            return _paused_on(self._sec, _to_date(self._rt._context.now))
        except Exception:  # noqa: BLE001
            return False

    is_st = False

    @property
    def last_price(self):
        v = getattr(self._bar, "close", None) if self._bar else None
        return v if v is not None else self._fallback_close()

    @property
    def day_open(self):
        v = getattr(self._bar, "open", None) if self._bar else None
        return v if v is not None else self.last_price

    @property
    def day_high(self):
        v = getattr(self._bar, "high", None) if self._bar else None
        return v if v is not None else self.last_price

    @property
    def day_low(self):
        v = getattr(self._bar, "low", None) if self._bar else None
        return v if v is not None else self.last_price

    @property
    def year_low(self):
        return self.day_low

    @property
    def high_limit(self):
        v = getattr(self._bar, "limit_up", None) if self._bar else None
        if v is not None:
            return v
        base = self.last_price
        return round(base * 1.1, 2) if base else None

    @property
    def low_limit(self):
        v = getattr(self._bar, "limit_down", None) if self._bar else None
        if v is not None:
            return v
        base = self.last_price
        return round(base * 0.9, 2) if base else None

    @property
    def preclose(self):
        v = getattr(self._bar, "prev_close", None) if self._bar else None
        return v if v is not None else self.last_price

    @property
    def volume(self):
        return getattr(self._bar, "volume", None) if self._bar else None

    def __getattr__(self, name):
        raise AttributeError(f"聚宽报价对象不支持属性 {name}（v1 日线近似）")


class JQCurrentData:
    """get_current_data()：按代码惰性取当日 bar。"""

    def __init__(self, runtime):
        self._runtime = runtime
        self._cache = {}

    def _quote(self, sec):
        key = str(sec)
        if key in self._cache:
            return self._cache[key]
        bar = None
        bar_dict = self._runtime._bar_dict
        if bar_dict is not None:
            try:
                bar = bar_dict[key]
            except Exception:
                bar = None
        quote = _JQQuote(bar, key, self._runtime)
        self._cache[key] = quote
        return quote

    def __getitem__(self, sec):
        return self._quote(sec)

    def __contains__(self, sec):
        quote = self._quote(sec)
        return quote.last_price is not None

    def get(self, sec, default=None):
        quote = self._quote(sec)
        return quote if quote.last_price is not None else default

    def keys(self):
        return list(getattr(self._runtime._bar_dict, "keys", lambda: [])())

    def __iter__(self):
        return iter(self.keys())

    def __len__(self):
        return len(self.keys())

    def items(self):
        return [(k, self._quote(k)) for k in self.keys()]

    def values(self):
        return [self._quote(k) for k in self.keys()]


class _FeedRawContext:
    """feed 模式 raw context：now/portfolio/run_info 全部由 feed 供给。

    JQContextProxy 属性读取委托 _ctx（1443-1444 __getattr__）；
    JQPortfolioProxy（1120-1236）从 _context.portfolio 读数——feed 接上后
    portfolio 代理链（positions/available_cash/returns/positions_value…）
    零改动全复用；positions_value 走 bar_dict[obid].close（IntradayBarDict
    BarShim 契约，T4）。
    """

    def __init__(self, runtime):
        object.__setattr__(self, "_rt", runtime)

    @property
    def now(self):
        return self._rt._feed.now()

    @property
    def portfolio(self):
        return self._rt._feed.portfolio()

    @property
    def run_info(self):
        return self._rt._feed.run_info()


class _FeedQuote:
    """get_current_data()[sec] feed 版：快照报价（对齐 _JQQuote 消费面）。

    day_open/day_high/day_low 由 RunnerFeed 用当日已缓存分钟 bar 首根/
    极值补齐（quote dict 可选键）；缺键给 None（语料若读这三字段崩溃 →
    现场补——**现场确认**）。
    """

    __slots__ = ("_obid", "_q")

    def __init__(self, obid: str, quote):
        object.__setattr__(self, "_obid", obid)
        object.__setattr__(self, "_q", quote or {})

    @property
    def last_price(self):
        v = self._q.get("last_price")
        try:
            return float(v) if v is not None else None
        except (TypeError, ValueError):
            return None

    @property
    def preclose(self):
        return self._q.get("preclose")

    @property
    def pre_close(self):
        return self._q.get("preclose")

    @property
    def paused(self):
        return bool(self._q.get("paused"))

    @property
    def is_st(self):
        return False

    @property
    def day_open(self):
        return self._q.get("day_open")

    @property
    def day_high(self):
        return self._q.get("day_high")

    @property
    def day_low(self):
        return self._q.get("day_low")

    def __repr__(self):
        return f"_FeedQuote({self._obid}, {self._q.get('last_price')})"


class JQFeedCurrentData:
    """get_current_data() feed 版：快照口径（分钟/tick），不做跨 bar 缓存
    （盘中报价滚动更新；provider 侧有 TTL 缓存，成本可控）。"""

    def __init__(self, feed, runtime):
        self._feed = feed
        self._runtime = runtime

    def _quote(self, sec):
        key = str(sec)
        return _FeedQuote(key, self._feed.quote(key))

    def __getitem__(self, sec):
        return self._quote(sec)

    def __contains__(self, sec):
        q = self._quote(sec)
        return q.last_price is not None

    def get(self, sec, default=None):
        q = self._quote(sec)
        return q if q.last_price is not None else default

    def keys(self):
        bd = getattr(self._runtime, "_bar_dict", None)
        return list(getattr(bd, "keys", lambda: [])())

    def __iter__(self):
        return iter(self.keys())

    def __len__(self):
        return len(self.keys())

    def items(self):
        return [(k, self._quote(k)) for k in self.keys()]

    def values(self):
        return [self._quote(k) for k in self.keys()]


class _JQBar:
    """rqalpha Bar → 聚宽 BarObject 属性适配。

    聚宽 data[sec] 提供 .price（最新价≈日线收盘）等属性，rqalpha Bar 没有；
    语料中 `data[stock].price` 是常见写法。其余属性透传 rqalpha Bar。
    """

    __slots__ = ("_bar",)

    _JQ_ATTR_MAP = {
        "price": "close",
        "day_open": "open",
        "day_high": "high",
        "day_low": "low",
        "last_etf_price": "close",
    }
    _JQ_CONST_ATTRS = {"is_st": False, "paused": False, "pre_close": None,
                       "factor": None, "security_name": ""}

    def __init__(self, bar):
        object.__setattr__(self, "_bar", bar)

    def __getattr__(self, name):
        mapped = self._JQ_ATTR_MAP.get(name)
        if mapped is not None:
            return getattr(object.__getattribute__(self, "_bar"), mapped)
        if name in self._JQ_CONST_ATTRS:
            return self._JQ_CONST_ATTRS[name]
        return getattr(object.__getattribute__(self, "_bar"), name)

    def __repr__(self):
        return repr(object.__getattribute__(self, "_bar"))


class JQBarDict:
    """handle_data(context, data) 的 data 参数：聚宽风格包装。"""

    def __init__(self, bar_dict):
        self._bar_dict = bar_dict

    def __getitem__(self, key):
        return _JQBar(self._bar_dict[key])

    def __contains__(self, key):
        try:
            self._bar_dict[key]
            return True
        except Exception:
            return False

    def get(self, key, default=None):
        try:
            return _JQBar(self._bar_dict[key])
        except Exception:
            return default

    def keys(self):
        return self._bar_dict.keys()

    def values(self):
        return [_JQBar(b) for b in self._bar_dict.values()]

    def items(self):
        return [(k, _JQBar(b)) for k, b in self._bar_dict.items()]

    def __iter__(self):
        return iter(self._bar_dict)

    def __len__(self):
        try:
            return len(self._bar_dict)
        except TypeError:
            return len(list(self._bar_dict.keys()))

    def __repr__(self):
        return f"JQBarDict({len(self)} symbols)"


class OrderStatus:
    """聚宽 OrderStatus 枚举适配（适配后 order.status 返回同值字符串）。

    语料中 OrderStatus.held 出现 146 次（=已成交/持有语义）；filled/done
    为同义别名（同值 'held'，两种写法都能命中比较）。
    rqalpha 状态映射：FILLED→held、PENDING_NEW/ACTIVE→open、CANCELLED→canceled。
    """

    open = "open"
    held = "held"
    filled = "held"          # held 别名
    done = "held"            # held 别名
    partial_filled = "partial_filled"
    canceled = "canceled"
    rejected = "rejected"


_RQ_ORDER_STATUS_MAP = {
    "PENDING_NEW": "open",
    "ACTIVE": "open",
    "FILLED": "held",
    "REJECTED": "rejected",
    "PENDING_CANCEL": "open",
    "CANCELLED": "canceled",
}


class _OrderAdapter:
    """rqalpha Order → 聚宽 Order 属性适配。

    聚宽策略常见模式：
      `if order.status == OrderStatus.held and order.filled == order.amount:`
    rqalpha Order 无 filled/amount/status(聚宽语义) 属性，需适配：
      filled→filled_quantity、amount→quantity、status→聚宽状态字符串。
    """

    __slots__ = ("_order",)

    def __init__(self, order):
        object.__setattr__(self, "_order", order)

    @property
    def filled(self):
        try:
            return int(getattr(object.__getattribute__(self, "_order"),
                               "filled_quantity", 0) or 0)
        except (TypeError, ValueError):
            return 0

    @property
    def amount(self):
        return getattr(object.__getattribute__(self, "_order"), "quantity", 0)

    @property
    def status(self):
        raw = getattr(object.__getattribute__(self, "_order"), "status", None)
        name = str(getattr(raw, "name", None) or getattr(raw, "value", None)
                   or raw or "")
        return _RQ_ORDER_STATUS_MAP.get(name.upper(), name.lower())

    @property
    def security(self):
        # 聚宽 Order.security == rqalpha order_book_id
        return getattr(object.__getattribute__(self, "_order"),
                       "order_book_id", "")

    @property
    def is_buy(self):
        side = getattr(object.__getattribute__(self, "_order"), "side", None)
        name = str(getattr(side, "name", None) or side or "")
        return "BUY" in name.upper()

    @property
    def avg_cost(self):
        """聚宽 Order.avg_cost——该笔订单成交均价。

        rqalpha Order.avg_price 同语义（fill() 按成交量加权累积；未成交
        初始 0 → 返回 0，不虚构成交价）。实证：95.冲天炮迭代 run
        55579b9f「'Order' object has no attribute 'avg_cost'」——
        order_value 返回值取 avg_cost 打「买入价」日志。
        """
        return getattr(object.__getattribute__(self, "_order"),
                       "avg_price", 0.0)

    def __getattr__(self, name):
        return getattr(object.__getattribute__(self, "_order"), name)

    def __repr__(self):
        return repr(object.__getattribute__(self, "_order"))


class _Schedule:
    """run_daily/run_weekly/run_monthly 注册项。"""

    def __init__(self, kind, func, sort_key, weekday_py=None, monthday=None,
                 trade_days_n=None, description=""):
        self.kind = kind
        self.func = func
        self.sort_key = sort_key
        self.weekday_py = weekday_py      # 周度：python weekday()（周一=0）
        self.monthday = monthday          # 月度：日历日（1=首个交易日）
        self.trade_days_n = trade_days_n  # 月度第 n 个交易日（负数从尾部）
        self.description = description
        self._fired_months = set()

    def matches(self, now, runtime):
        if self.kind == "daily":
            return True
        if self.kind == "weekly":
            return now.weekday() == self.weekday_py
        if self.kind == "monthly":
            month_key = (now.year, now.month)
            if month_key in self._fired_months:
                return False
            fire = False
            if self.monthday is not None:
                if self.monthday == 1:
                    # 当月首次到访 = 首个交易日
                    fire = True
                elif now.day >= self.monthday:
                    # 聚宽语义近似：monthday 非交易日/不存在时，
                    # 取当月内 ≥ monthday 的首个交易日（fired_months 去重）
                    fire = True
            if self.trade_days_n is not None:
                fire = fire or _matches_trade_day_n(now, self.trade_days_n, runtime)
            if fire:
                self._fired_months.add(month_key)
            return fire
        return False


def _matches_trade_day_n(now, n, runtime):
    """判断 now 是否为当月第 n 个交易日（n<0 从尾部数）。"""
    try:
        month_start = now.replace(day=1)
        days = runtime._trading_dates(_to_datetime_str(month_start),
                                      _to_datetime_str(now))
        if not days:
            return False
        day_list = [_to_date(d) for d in days]
        if n > 0:
            return len(day_list) == n
        if n < 0:
            # 最后一个交易日：下一个交易日不在本月
            nxt = runtime._next_trading_date(_to_datetime_str(now))
            return _to_date(nxt).month != now.month
        return False
    except Exception:
        return False


def _feed_num(value) -> float:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return float("nan")
    return v


# ---------------------------------------------------------------------------
# 运行时主体
# ---------------------------------------------------------------------------

class JQRuntime:
    def __init__(self, source_text: str, source_name: str = "strategy"):
        self.source_text = source_text
        self.source_name = source_name
        self.g = _JQG()
        self.log = _JQLog()
        self.meta = {
            "benchmark": None,
            "order_cost": None,
            "slippage": None,
            "options": [],
            "schedules": [],
        }
        self._ns = {}
        self._schedules = []
        self._context = None
        self._bar_dict = None
        self._wrapped_context = None
        self._current_data = None
        self._day_key = None
        self._universe: list[str] = []
        self._records: list[dict] = []
        self._initialized = False
        # 当日委托记录（order_id → _OrderAdapter），每日开盘清空（聚宽 get_orders 语义）
        self._orders: dict = {}
        # Position init_time 盖章：obid → 建仓时间（每根 bar 结束后更新）
        self._pos_init_times: dict = {}
        # transact_time 盖章：obid → 最近一次持仓数量变动的成交时刻
        self._pos_last_trade: dict = {}
        # 上一 bar 的持仓数量快照（差分检测用）
        self._pos_qty_snapshot: dict = {}
        # 计划 C T2：日终持仓快照行 {date, security, market_value, weight}
        # （handle_bar 收盘相位追加；position_rows() 读出 → 包装收尾写
        # run_dir/positions.json → runner 合入 extracted.positions）
        self._position_rows: list[dict] = []
        # portfolio_max_stoploss 峰值跟踪（每根 bar 结束后更新总资产峰值）
        self._portfolio_peak: float = 0.0
        # 调度函数执行期间的虚拟当前时间（注册时刻）；None = 呈现真实 context.now
        self._virtual_now = None
        # 计划 B：盘中 feed（runner 经 attach_feed 注入；None = 原日线路径零回归）
        self._feed = None
        # dispatch_schedules_at 幂等守卫键：(year, month, day, hour*60+minute)
        self._last_dispatch_key = None

    # ---- 计划 B：盘中 feed（runner 注入；None=原日线路径零回归） ----

    def attach_feed(self, feed):
        self._feed = feed

    @property
    def is_feed_mode(self) -> bool:
        return self._feed is not None

    def _trading_dates(self, start, end):
        """交易日历统一入口：feed 模式走 feed，否则 _rqapi（原路径）。

        start/end 均为 'YYYY-MM-DD' 字符串；返回升序 'YYYY-MM-DD' list。
        """
        if self._feed is not None:
            return list(self._feed.trading_dates(str(start), str(end)))
        return list(_rqapi.get_trading_dates(str(start), str(end)))

    def _next_trading_date(self, date_str):
        """date_str 的下一交易日（'YYYY-MM-DD'；无则 None）。"""
        if self._feed is not None:
            end = (_to_date(date_str) + timedelta(days=10))
            days = self._trading_dates(date_str, _to_datetime_str(end))
            nxt = [d for d in days if _to_date(d) > _to_date(date_str)]
            return nxt[0] if nxt else None
        return _rqapi.get_next_trading_date(str(date_str))

    def _history_feed(self, obid, count, unit, end_dt=None,
                      include_now=True):
        """feed 历史入口：unit '1d' → 日线；其余（'1m' 等）→ 分钟。"""
        return list(self._feed.history_bars(
            str(obid), int(count), str(unit), end_dt=end_dt,
            include_now=bool(include_now)))

    # ---- 调度注册 ----

    def _add_schedule(self, sched: _Schedule):
        self._schedules.append(sched)
        self.meta["schedules"].append(sched.description)

    def run_daily(self, func, time="9:30", **kwargs):
        key = _parse_time_str(time)
        self._add_schedule(_Schedule("daily", func, key,
                                     description=f"run_daily({getattr(func, '__name__', func)}, {time!r})"))

    def unschedule_all(self):
        """聚宽 unschedule_all()：清空全部 run_daily/run_weekly/run_monthly。"""
        self._schedules = []

    def run_weekly(self, func, weekday=1, time="9:30", **kwargs):
        jq_weekday = int(weekday)
        # 聚宽约定 1=周一..7=周日；兼容 0=周一 的写法（0-6 直接当 python weekday）
        py_weekday = jq_weekday - 1 if 1 <= jq_weekday <= 7 else max(0, min(6, jq_weekday))
        self._add_schedule(_Schedule("weekly", func, _parse_time_str(time),
                                     weekday_py=py_weekday,
                                     description=f"run_weekly({getattr(func, '__name__', func)}, weekday={weekday}, {time!r})"))

    def run_monthly(self, func, monthday=1, time="9:30", **kwargs):
        self._add_schedule(_Schedule("monthly", func, _parse_time_str(time),
                                     monthday=int(monthday),
                                     description=f"run_monthly({getattr(func, '__name__', func)}, monthday={monthday}, {time!r})"))

    def run_monthly_trade_days(self, func, n=-1, time="9:30", **kwargs):
        self._add_schedule(_Schedule("monthly", func, _parse_time_str(time),
                                     trade_days_n=int(n),
                                     description=f"run_monthly_trade_days({getattr(func, '__name__', func)}, n={n}, {time!r})"))

    # ---- set_* 记录 ----

    def set_benchmark(self, code):
        self.meta["benchmark"] = str(code)

    def set_option(self, key, value=None, **kwargs):
        self.meta["options"].append({str(key): value})

    # rqalpha StockTransactionCostDecider 的内置基准费率（映射聚宽声明值用）
    _RQ_DEFAULT_STOCK_COMMISSION = 0.0008   # 万八
    _RQ_DEFAULT_TAX = 0.0005                # 当前印花税基准（千五，pit_tax=False）

    def set_order_cost(self, cost, type="stock", **kwargs):
        info = {"type": str(type)}
        if isinstance(cost, OrderCost):
            info.update({
                "open_tax": cost.open_tax, "close_tax": cost.close_tax,
                "open_commission": cost.open_commission,
                "close_commission": cost.close_commission,
                "close_today_commission": cost.close_today_commission,
                "min_commission": cost.min_commission,
            })
            # 运行时费用映射：
            # - type='stock'：批量层静态注入 config（stock_commission_multiplier 等）
            # - type='fund'（ETF 等）：rqalpha mod 对 PUBLIC_FUND 不设 decider（默认零费用），
            #   这里注册 StockTransactionCostDecider 按聚宽声明费率撮合，避免高换手
            #   ETF 策略收益被严重高估
            if str(type).lower() in ("fund", "etf", "public_fund"):
                self._register_fund_decider(info)
        else:
            info["raw"] = repr(cost)
        self.meta["order_cost"] = info

    def _register_fund_decider(self, info):
        try:
            from rqalpha.environment import Environment
            from rqalpha.const import INSTRUMENT_TYPE
            from rqalpha.mod.rqalpha_mod_sys_transaction_cost.deciders import (
                StockTransactionCostDecider,
            )
            env = Environment.get_instance()
            commission = float(info.get("open_commission")
                               or info.get("close_commission") or 0.0)
            multiplier = commission / self._RQ_DEFAULT_STOCK_COMMISSION
            tax = float(info.get("close_tax") or 0.0)
            tax_multiplier = tax / self._RQ_DEFAULT_TAX if tax else 0.0
            min_commission = float(info.get("min_commission") or 0.0)
            decider = StockTransactionCostDecider(
                multiplier, min_commission, tax_multiplier, False, env.event_bus)
            env.set_transaction_cost_decider(INSTRUMENT_TYPE.PUBLIC_FUND, decider)
            self.meta["fund_decider_registered"] = True
        except Exception as exc:  # noqa: BLE001 — 注册失败退回 rqalpha 默认（零费用）
            self.meta["fund_decider_registered"] = False
            self.log.warn(f"基金费用 decider 注册失败（将使用 rqalpha 默认零费用）: {exc!r}")

    def set_slippage(self, model=None, **kwargs):
        # 兼容 set_slippage(FixedSlippage(x)) 与 set_slippage(type='fund', ...)
        # 等调用形态；v1 仅记录声明（撮合滑点由 config/decider 决定）
        self.meta["slippage"] = repr(model) if model is not None else repr(kwargs)

    def set_redeem_latency(self, *args, **kwargs):
        # 聚宽基金申赎延迟 API：v1 单账户日线回测 no-op（仅记录）
        self.meta["redeem_latency"] = repr((args, kwargs))

    def set_universe(self, securities):
        # 日线回测中 bar_dict 可按任意代码取数，无需向 rqalpha 订阅；
        # 记录股票池供 history() 等 universe 语义的 API 使用
        if securities is None:
            self._universe = []
        elif isinstance(securities, (list, tuple, set)):
            self._universe = [str(s) for s in securities]
        else:
            self._universe = [str(securities)]

    def update_universe(self, *securities):
        merged = list(self._universe or [])
        for sec in securities:
            if isinstance(sec, (list, tuple, set)):
                merged.extend(str(s) for s in sec)
            else:
                merged.append(str(sec))
        # 去重保序
        self._universe = list(dict.fromkeys(merged))

    def set_subportfolios(self, *args, **kwargs):
        # 聚宽子账户 API：v1 单账户回测，no-op（首次调用提示一次）
        if not self.meta.get("_subportfolios_warned"):
            self.meta["_subportfolios_warned"] = True
            self.log.warn("set_subportfolios 不支持（批量回测为单账户模式），已忽略")

    def set_commission(self, *args, **kwargs):
        # 较新版聚宽 API（PerTrade 逐笔费用）：v1 仅记录声明值，
        # 费用仍以 set_order_cost 映射或 rqalpha 默认为准
        declared = [repr(a) for a in args if isinstance(a, PerTrade)]
        self.meta["commission"] = {
            "per_trade": declared,
            "kwargs": {k: repr(v) for k, v in kwargs.items()},
        }
        self.meta["_set_commission_called"] = True

    def normalize_code(self, code, **kwargs):
        """聚宽 normalize_code：代码格式归一（'510300' → '510300.XSHG'）。"""
        s = str(code).strip().upper()
        if re.fullmatch(r"\d{6}\.(XSHG|XSHE)", s):
            return s
        if re.fullmatch(r"\d{6}", s):
            # 启发式：5/6/9 开头 → 上交所，其余 → 深交所（与平台其他模块一致）
            return s + (".XSHG" if s[0] in "569" else ".XSHE")
        return s

    def set_fixed_slippage(self, *args, **kwargs):
        pass

    def set_default_research_book(self, *args, **kwargs):
        pass

    # ---- 数据 API ----

    def _history(self, obid, count, unit, fields, include_now, skip_paused):
        """取历史 bar → ({field: ndarray}, [真实 bar 日期])。

        附带请求 datetime 字段拿个股真实 bar 日期：rqalpha 日线
        history_bars 在 skip_suspended 时返回实际交易日（剔除停牌日、窗口
        前移），ON_BAR 阶段又无视 include_now 包含当天 bar——用市场日历
        做索引会整体错位一天，停牌/次新场景直接长度不匹配崩溃。
        include_now=False 时多取一根（count+1），由调用方裁掉当天后取
        末尾 count 根。
        """
        if self._feed is not None:
            try:
                _today_feed = _to_date(self._context.now)
            except Exception:  # noqa: BLE001
                _today_feed = None
            bars = self._history_feed(
                obid, count, unit,
                end_dt=_to_datetime_str(_today_feed) if _today_feed else None,
                include_now=include_now)
            field_list = _normalize_fields(fields)
            result = {}
            for f in dict.fromkeys(field_list):
                if f == "datetime":
                    continue        # datetime 走 bar_dates 通道（日线同款）
                if f == "avg":
                    result[f] = np.array([
                        (_feed_num(b.get("amount")) / _feed_num(b.get("volume"))
                         if _feed_num(b.get("volume")) > 0 else float("nan"))
                        for b in bars], dtype="float64")
                else:
                    result[f] = np.array([_feed_num(b.get(f)) for b in bars],
                                         dtype="float64")
            bar_dates = []
            for b in bars:
                raw = b.get("datetime") or b.get("date")
                try:
                    bar_dates.append(_to_date(raw))
                except Exception:  # noqa: BLE001 — 脏数据降级 None 占位
                    bar_dates.append(None)
            return result, bar_dates
        frequency = _UNIT_MAP.get(str(unit))
        if frequency is None:
            raise NotImplementedError(
                f"模拟批量回测为日线频率，不支持 unit={unit!r}（仅 '1d'）")
        field_list = _normalize_fields(fields)
        # rqalpha 只支持白名单字段；prev_close 等由调用方经 bundle 补齐
        rq_fields = [f for f in field_list if f in _RQ_HISTORY_FIELDS]
        synthetic_close = not rq_fields
        # 'avg'（成交均价=成交额/成交量）非 rqalpha 字段：请求时加取辅助列合成
        want_avg = "avg" in field_list
        aux = ([f for f in ("total_turnover", "volume") if f not in rq_fields]
               if want_avg else [])
        # 未上市/已退市标的：rqalpha is_active_instrument 会直接 raise（基本面
        # 查询/指数快照漏进这类标的时整个 run 崩掉）→ 预检降级为空 bar，
        # 调用方按固定窗口 NaN 填充（聚宽语义），策略侧 NaN 守卫可滤除
        try:
            _today = _to_date(self._context.now)
        except Exception:  # noqa: BLE001
            _today = None
        inst_dates = _bundle_instrument_dates()
        if _today is not None and inst_dates:
            key = str(obid)
            info = inst_dates.get(key) or inst_dates.get(jd_jqcode(obid))
            if info is not None:
                listed, delisted = info
                if (listed is not None and listed > _today) or \
                        (delisted is not None and delisted < _today):
                    if key not in _INACTIVE_WARNED:
                        _INACTIVE_WARNED.add(key)
                        self.log.warning(
                            "%s 在当前回测日 %s 尚未上市或已退市（listed=%s "
                            "delisted=%s），历史数据降级为空（NaN 窗口）",
                            key, _today, listed, delisted)
                    result = {f: np.empty(0, dtype="float64")
                              for f in dict.fromkeys(
                                  (rq_fields or ["close"])
                                  + (["avg"] if want_avg else []))}
                    if synthetic_close and "close" not in field_list:
                        result.pop("close", None)
                    return result, []
        want = list(dict.fromkeys(
            (rq_fields or ["close"]) + aux + ["datetime"]))
        fetch_n = int(count) + (0 if include_now else 1)
        data = _rqapi.history_bars(str(obid), fetch_n, frequency, want,
                                   skip_suspended=bool(skip_paused),
                                   include_now=bool(include_now))
        # rqalpha history_bars：多字段 → recarray/dict
        if isinstance(data, np.ndarray) and data.dtype.names:
            result = {name: np.asarray(data[name]) for name in data.dtype.names}
        elif isinstance(data, dict):
            result = {k: np.asarray(v) for k, v in data.items()}
        else:
            raise RuntimeError(f"无法解析 history_bars 返回: {type(data)}")
        bar_dates = []
        raw_dates = result.pop("datetime", None)
        if raw_dates is not None:
            bar_dates = [_bar_date(int(v)) for v in raw_dates]
        if want_avg:
            tt, vol = result.get("total_turnover"), result.get("volume")
            if tt is not None and vol is not None and len(tt):
                vol = np.asarray(vol, dtype="float64")
                with np.errstate(divide="ignore", invalid="ignore"):
                    result["avg"] = np.divide(
                        np.asarray(tt, dtype="float64"), vol,
                        out=np.full(len(tt), np.nan, dtype="float64"),
                        where=vol > 0)
            # 辅助列仅合成为 avg 用，不泄漏进结果（用户显式请求的除外）
            for f in aux:
                result.pop(f, None)
        if synthetic_close and "close" not in field_list:
            result.pop("close", None)
        return result, bar_dates

    def _dates_before(self, count, today):
        """today（不含）之前最近 count 个交易日（升序 date）。"""
        span = timedelta(days=int(count * 2.2) + 30)
        days = self._trading_dates(_to_datetime_str(today - span),
                                   _to_datetime_str(today))
        result = [_to_date(d) for d in days if _to_date(d) < today]
        return result[-count:]

    def _calendar_window(self, count, end, include_end=False):
        """以 end 结尾的最近 count 个交易日（升序 date；include_end=False 不含 end 当日）。"""
        span = timedelta(days=int(count * 2.2) + 30)
        days = self._trading_dates(_to_datetime_str(end - span),
                                   _to_datetime_str(end))
        result = [_to_date(d) for d in days]
        if not include_end:
            result = [d for d in result if d < end]
        return result[-int(count):]

    @staticmethod
    def _align_window(data, bar_dates, window):
        """真实 bar 重索引到日历窗口：缺失日（停牌/未上市）NaN 填充成行。

        聚宽 attribute_history/get_price/get_bars 语义：窗口长度固定（count
        行），停牌/上市前日期补 NaN 而非删行——语料的 `.dropna()` 惯用法与
        CAPM 类策略 `.iloc[0,0]` NaN 守卫都依赖此语义；变长返回会导致
        长度不匹配崩溃或跨序列回归维度错位。
        """
        if not window:
            return data, []
        pos = {d: i for i, d in enumerate(bar_dates)}
        n = len(window)
        out = {}
        for f, v in data.items():
            arr = np.full(n, np.nan, dtype="float64")
            for i, d in enumerate(window):
                j = pos.get(d)
                if j is not None:
                    arr[i] = v[j]
            out[f] = arr
        return out, list(window)

    def _finish_history_fields(self, security, data, fields, dates):
        """追加 bundle-only 字段（prev_close 等）并把列名还原为请求写法。"""
        if fields is None or isinstance(fields, str):
            requested = [str(fields)] if fields is not None else []
        else:
            requested = [str(f) for f in fields]
        norm = _normalize_fields(fields)
        for f in norm:
            if f in _BUNDLE_EXTRA_FIELDS:
                data[f] = _bundle_field_at(security, f, dates)
        # 还原别名：high_limit←limit_up、money←total_turnover、pre_close←prev_close
        back = {}
        for orig, canon in zip(requested, norm):
            if orig != canon:
                back[canon] = orig
        if back:
            data = {back.get(k, k): v for k, v in data.items()}
        return data

    def attribute_history(self, security, count, unit="1d", fields=None,
                          skip_paused=True, df=True, fq="pre", **kwargs):
        today = _to_date(self._context.now)
        # 聚宽语义：窗口 = 当天之前最近 count 个交易日（不含当天）；
        # 停牌/未上市日 NaN 填充成行（固定窗口长度，见 _align_window）
        window = self._dates_before(int(count), today)
        data, bar_dates = self._history(security, count, unit, fields, False,
                                        skip_paused)
        # rqalpha 日线 ON_BAR 阶段无视 include_now 仍带当天 bar → 裁掉
        while bar_dates and bar_dates[-1] >= today:
            bar_dates.pop()
            data = {f: v[:-1] for f, v in data.items()}
        data, dates = self._align_window(data, bar_dates, window)
        data = self._finish_history_fields(security, data, fields, dates)
        field_list = list(data.keys())
        if df:
            index = pd.DatetimeIndex([pd.Timestamp(d) for d in dates]) \
                if dates else None
            return pd.DataFrame(data, index=index, columns=field_list)
        return data

    def get_bars(self, security, count, unit="1d", fields=None,
                 include_now=False, df=True, fq="pre", **kwargs):
        if isinstance(security, (list, tuple)):
            # 聚宽 get_bars 同款单标的签名；语料误传股票池列表直达 rqalpha
            # 会炸 180KB「invalid order_book_id ... got [...]」（实证：45.诚意
            # 之作 run 45d91e93）。转为可行动单行报错（不回显代码列表，防日志爆炸）
            raise NotImplementedError(
                f"get_bars 仅支持单标的（聚宽同款签名），收到 "
                f"{type(security).__name__}（{len(security)} 只）——"
                "多标的日线请用 get_price(codes, panel=False) 或逐标的循环 get_bars")
        today = _to_date(self._context.now)
        # 聚宽 get_bars 默认 include_now=False：窗口止于 T-1；True 含当天。
        # 停牌/未上市日 NaN 填充（固定窗口长度，同 attribute_history）
        window = self._calendar_window(int(count), today,
                                       include_end=bool(include_now))
        data, bar_dates = self._history(security, count, unit, fields,
                                        include_now, True)
        if not include_now:
            while bar_dates and bar_dates[-1] >= today:
                bar_dates.pop()
                data = {f: v[:-1] for f, v in data.items()}
        data, dates = self._align_window(data, bar_dates, window)
        # bundle-only 字段补齐 + 聚宽字段名还原（与 attribute_history 一致；
        # 此前缺失导致 get_bars(fields=['high_limit'/'money']) 静默丢列）
        data = self._finish_history_fields(security, data, fields, dates)
        field_list = list(data.keys())
        if df:
            index = pd.DatetimeIndex([pd.Timestamp(d) for d in dates]) \
                if dates else None
            return pd.DataFrame(data, index=index, columns=field_list)
        return data

    def _trading_days_between(self, start, end):
        days = self._trading_dates(_to_datetime_str(start),
                                   _to_datetime_str(end))
        return [_to_date(d) for d in days]

    def get_price(self, security, start_date=None, end_date=None,
                  frequency="daily", fields=None, skip_paused=False,
                  fq="pre", panel=True, count=None, **kwargs):
        unit = _UNIT_MAP.get(str(frequency))
        if unit is None:
            if self._feed is not None:
                # feed 模式：非日线 unit 原样透传（_history feed 分支路由分钟
                # 缓存/抓取；get_price 是日线环外唯一预检 _UNIT_MAP 的入口，
                # 不动 _UNIT_MAP 本身以保持无 feed 路径报错逐字节不变）
                unit = str(frequency)
            else:
                raise NotImplementedError(
                    f"批量回测为日线频率，不支持 frequency={frequency!r}（仅 daily/1d）")
        if isinstance(security, (list, tuple)):
            if not security:
                # 空列表（策略运行时筛选结果为空）→ 带字段列的空面板
                # （panel['close'] / df.empty / groupby('code') 等访问不抛错）
                requested = ([str(fields)] if isinstance(fields, str)
                             else [str(f) for f in (fields or ["close"])])
                cols = (["time", "code"] + requested if panel is False
                        else requested)
                return pd.DataFrame(columns=cols)
            return self._get_price_panel(
                [str(s) for s in security], end_date=end_date, count=count,
                frequency=frequency, fields=fields, skip_paused=skip_paused,
                fq=fq, start_date=start_date, panel=panel)
        today = _to_date(self._context.now)
        if end_date is None and start_date is None and count is not None:
            # 聚宽默认：end_date=当天——仅传 count 视为从当天回看 count 根。
            # （注意：end_date 显式为 None 也走这里——下方报错消息指向参数
            # 校验，但实证常见根因是调用方传入的日期变量为 None，如
            # position.transact_time 桩值；诊断时先看上游取值链）
            end_date = today
        if end_date is not None:
            end = _to_date(end_date)
            if count is None:
                count = len(self._trading_days_between(start_date or end, end))
            count = int(count)
            window_end = min(end, today)
            # 取数规模：数据止于当天，需覆盖窗口 + 窗口后交易日
            after = self._trading_days_between(
                window_end + timedelta(days=1), today) if window_end < today else []
            total = count + len(after)
            # 窗口 = 止于 window_end 的最近 count 个日历交易日；停牌/未上市日
            # NaN 填充（聚宽固定窗口语义，替代脆弱的 k 计数算术）
            window = self._calendar_window(count, window_end, include_end=True)
            data, bar_dates = self._history(security, total, unit, fields,
                                            True, skip_paused)
            data, dates = self._align_window(data, bar_dates, window)
        elif start_date is not None:
            start = _to_date(start_date)
            first = _bundle_first_date()
            if first and start < first:
                start = first  # 早于 bundle 起始日 → 夹紧（2005 等历史起点常见）
            window_end = today  # elif 分支：end_date 必为 None
            window = self._trading_days_between(start, window_end)
            if not window:
                return pd.DataFrame()
            after = self._trading_days_between(
                window_end + timedelta(days=1), today)
            data, bar_dates = self._history(security, len(window) + len(after),
                                            unit, fields, True, skip_paused)
            # [start, window_end] 全量日历窗口，停牌/未上市日 NaN 填充
            data, dates = self._align_window(data, bar_dates, window)
        else:
            raise ValueError("get_price 需要 end_date+count 或 start_date 参数")

        data = self._finish_history_fields(security, data, fields, dates)
        field_list = list(data.keys())
        index = pd.DatetimeIndex([pd.Timestamp(d) for d in dates]) if dates else None
        return pd.DataFrame(data, index=index, columns=field_list)

    def _get_price_panel(self, securities, end_date=None, count=None,
                         frequency="daily", fields=None, skip_paused=False,
                         fq="pre", start_date=None, panel=True, **kwargs):
        """get_price 多标的 → 面板 DataFrame（columns=MultiIndex(field, security)，
        支持 panel['close'][sec] / panel[('close', sec)] 访问）。

        panel=False（语料库 160+ 处）→ 聚宽长表格式：
        列 [time, code, *fields]，供 groupby('code') / pivot 使用。
        """
        frames = {}
        for sec in securities:
            try:
                df = self.get_price(sec, end_date=end_date, count=count,
                                    frequency=frequency, fields=fields,
                                    skip_paused=skip_paused, fq=fq,
                                    start_date=start_date)
            except Exception:
                df = None  # 单标的失败（停牌等）跳过
            if df is not None and len(df):
                frames[sec] = df
        if not frames:
            raise NotImplementedError(
                f"get_price 多标的面板构建失败：{securities[:5]} 均无数据")
        if panel is False:
            longs = []
            for sec, df in frames.items():
                flat = df.reset_index()
                flat.columns = ["time"] + list(flat.columns[1:])
                flat.insert(1, "code", sec)
                longs.append(flat)
            return pd.concat(longs, ignore_index=True)
        panel_df = pd.concat(frames, axis=1)
        # concat 列索引为 (security, field) → 重排为 (field, security)
        panel_df.columns = pd.MultiIndex.from_arrays(
            [[c[1] for c in panel_df.columns], [c[0] for c in panel_df.columns]],
            names=["field", "security"])
        return panel_df.sort_index()

    def get_current_data(self, security_list=None):
        if self._feed is not None:
            return JQFeedCurrentData(self._feed, self)
        # 旧版聚宽支持 get_current_data(security_list)：只返回给定标的的报价 dict
        if self._current_data is None or self._day_key != _to_date(self._context.now):
            self._current_data = JQCurrentData(self)
        current = self._current_data
        if security_list is None:
            return current
        keys = ([security_list] if isinstance(security_list, str)
                else list(security_list))
        return {str(k): current._quote(k) for k in keys}

    def get_orders(self, security=None, **kwargs):
        """聚宽 get_orders()：当日全部委托 {order_id: Order}；带代码参数返回该标的列表。"""
        if security is None:
            return dict(self._orders)
        codes = {str(security), jd_jqcode(security), jd_plain(security)}
        return [o for o in self._orders.values()
                if getattr(o, "security", None) in codes]

    def get_order(self, order_id, **kwargs):
        return self._orders.get(str(order_id))

    def get_trade_days(self, start_date=None, end_date=None, count=None, **kwargs):
        """聚宽 get_trade_days：返回 DatetimeIndex（数组语义，见 get_all_trade_days）。"""
        today = _to_date(self._context.now)
        end = _to_date(end_date) if end_date is not None else today
        if start_date is not None:
            start = _to_date(start_date)
        elif count is not None:
            start = end - timedelta(days=int(count * 2.2) + 30)
        else:
            start = end - timedelta(days=365)
        days = self._trading_dates(_to_datetime_str(start),
                                   _to_datetime_str(end))
        if count is not None:
            days = days[-int(count):]
        # 聚宽返回 datetime.date 对象数组（语料常见 date.strftime(d) 用法，
        # datetime64 数组会导致 descriptor 错误）
        return np.array([_to_date(d) for d in days], dtype=object)

    def is_open(self, time=None, **kwargs):
        if time is None:
            day = _to_date(self._context.now)
        else:
            day = _to_date(time)
        days = self._trading_days_between(day, day)
        return bool(days)

    def is_trading_day(self, time=None, **kwargs):
        return self.is_open(time)

    def get_stock_status(self, security, fields="suspended", start_date=None,
                         end_date=None, count=None, **kwargs):
        if self._feed is not None:
            quote = self._feed.quote(str(security)) or {}
            suspended = bool(quote.get("paused"))
            return {"suspended": suspended,
                    "status": "suspended" if suspended else "normal"}
        try:
            suspended = bool(_rqapi.is_suspended(str(security),
                                                 _to_datetime_str(self._context.now.date())))
        except Exception:
            suspended = False
        return {"suspended": suspended, "status": "suspended" if suspended else "normal"}

    def get_all_securities(self, types=None, date=None, **kwargs):
        # rqalpha 合约类型代码：CS(股票)/ETF/LOF/INDX(指数)/Future
        # （注意不是 FUND/INDEX——曾致 get_all_securities(['etf']) 恒空）
        type_map = {"stock": "CS", "etf": "ETF", "index": "INDX",
                    "lof": "LOF", "futures": "Future", "future": "Future"}
        if isinstance(types, str):
            types = [types]
        wanted = []
        for t in (types or ["stock"]):
            if str(t).lower() == "fund":
                # 聚宽 fund = ETF + LOF（场内基金）；只映 LOF 会漏掉 ETF 轮动
                for code in ("ETF", "LOF"):
                    if code not in wanted:
                        wanted.append(code)
                continue
            code = type_map.get(str(t).lower(), str(t).upper())
            if code not in wanted:
                wanted.append(code)
        rows = []

        def _field(inst, *names):
            # 本 rqalpha 版本 all_instruments 返回 DataFrame（迭代出列名！），
            # 旧版返回对象列表——两种形态都要能取字段
            for n in names:
                if isinstance(inst, dict):
                    v = inst.get(n)
                elif hasattr(inst, "get") and not hasattr(inst, n):
                    try:
                        v = inst.get(n)
                    except Exception:
                        v = None
                else:
                    v = getattr(inst, n, None)
                if v not in (None, ""):
                    return v
            return None

        for t in wanted:
            try:
                instruments = _rqapi.all_instruments(type=t)
            except Exception:
                continue
            if instruments is None:
                continue
            if isinstance(instruments, pd.DataFrame):
                instruments = instruments.to_dict("records")
            for inst in instruments:
                obid = _field(inst, "order_book_id", "symbol")
                if not obid:
                    continue
                listed = _field(inst, "listed_date")
                delisted = _field(inst, "de_listed_date")
                rows.append({
                    "code": str(obid),
                    "display_name": str(_field(inst, "symbol") or obid),
                    "name": str(_field(inst, "full_name", "symbol") or obid),
                    # 聚宽语义：上市/退市日为 datetime.date 对象——语料大量
                    # `context.current_dt - start_date < timedelta` 日期运算，
                    # 字符串化会让 date 运算与日期比较直接炸 ufunc
                    "start_date": _to_date(listed) if listed is not None else None,
                    "end_date": _to_date(delisted) if delisted is not None else None,
                    "type": t,
                })
        if date is not None and rows:
            # 聚宽语义：date 时点已上市且未退市的证券
            qd = _to_date(date)
            rows = [r for r in rows
                    if r["start_date"] is not None and r["start_date"] <= qd
                    and (r["end_date"] is None or r["end_date"] >= qd)]
        if not rows:
            return pd.DataFrame(columns=["code", "display_name", "name",
                                         "start_date", "end_date", "type"])
        # 聚宽语义：index=证券代码（code/display_name/name/type 本就是 str，
        # .str 访问器可用；日期列保持 date 对象供日期运算）
        df = pd.DataFrame(rows)
        df.index = df["code"]
        return df

    def get_extras(self, security, fields, start_date=None, end_date=None,
                   count=None, df=None, **kwargs):
        # 兼容聚宽两种调用形态：get_extras('is_st', codes) 与 get_extras(codes, 'is_st')
        field, codes = None, []
        for arg in (security, fields):
            items = arg if isinstance(arg, (list, tuple, set)) else ([arg] if arg else [])
            for item in items:
                s = str(item)
                if s == "is_st" and field is None:
                    field = s
                else:
                    codes.append(s)
        if field is None:
            if codes and str(fields) not in ("None", "") and not isinstance(fields, (list, tuple, set)):
                raise NotImplementedError(
                    f"get_extras 仅支持 is_st（收到 {fields!r}；日线近似不提供其它扩展字段）")
            field = "is_st"
        elif str(security) == field and not codes and not isinstance(fields, (list, tuple, set)):
            codes = [str(fields)] if fields else []
        today = _to_date(self._context.now)
        dates = self._dates_before(int(count or 1), today) or [today]
        per_code = {}
        for code in (codes or [""]):
            values = []
            for _d in dates:
                try:
                    values.append(bool(_rqapi.is_st_stock(
                        code, _to_datetime_str(_d))))
                except Exception:
                    # 非股票标的（基金/指数/错误入参）：视为非 ST，宽松放行
                    values.append(False)
            per_code[code] = values
        if not codes:
            return per_code[""]
        if df:
            return pd.DataFrame(per_code)
        if len(codes) == 1:
            return per_code[codes[0]]
        return per_code

    def history(self, count, unit="1d", fields=None, security=None,
                skip_paused=True, df=True, fq="pre", panel=True,
                field=None, security_list=None, include_now=False,
                **kwargs):
        """聚宽 history()：按股票池批量取历史。

        签名兼容（语料普查：field= 302 处 / security_list= 320 处为主写法，
        fields= 96 / security= 24 为别名）——两套命名都收；旧实现只认
        fields/security，field=/security_list= 被 kwargs 吞掉 → 空面板 →
        策略 .loc[code] KeyError（实证 run a31e1347）。
        兼容语料库常见调用 `history(n, '1d', 'close', [stock], df=False)`
        ——第 4 位置参数为证券列表（覆盖 universe）。
        include_now：日线批量回测忽略（聚宽语义本就默认不含当天；首次 WARNING）。

        返回：
        - df=False + fields 为字符串 → {security: ndarray}
        - df=False + fields 为列表   → {security: {field: ndarray}}
        - df=True → 面板 DataFrame（index=交易日，columns=MultiIndex(field, security)）
        """
        if fields is None:
            fields = field
        if security is None:
            security = security_list
        if include_now:
            self._warn_once(
                "history_include_now",
                "history(include_now=True) 在日线批量回测中被忽略"
                "（聚宽 attribute_history 语义本就不含当天）")
        if isinstance(security, bool):
            # 聚宽签名第 4 位置参数是 skip_paused——按该语义处理
            skip_paused = security
            security = list(self._universe or [])
        if security is None:
            security = list(self._universe or [])
        if isinstance(security, str):
            security = [security]
        security = [str(s) for s in (security or [])]
        single_field = isinstance(fields, str)
        requested = ([str(fields)] if single_field else
                     [str(f) for f in (fields or ["close"])])
        if not security:
            # 聚宽行为：未设置股票池时 history() 返回空数据（不抛异常）
            self.log.warn("history(): 无证券列表且未设置股票池"
                          "（set_universe/update_universe），返回空数据")
            return pd.DataFrame(columns=requested) if df else {}
        per_sec: dict[str, dict] = {}
        for sec in security:
            try:
                # 传原始请求字段名：attribute_history 内部做别名/扩展字段还原，
                # 面板列名才能保持 high_limit/money/pre_close 等聚宽写法
                data = self.attribute_history(sec, count, unit, fields,
                                              skip_paused, False, fq)
            except Exception:
                continue  # 单标的失败（停牌等）跳过
            if data:
                per_sec[sec] = data
        if not per_sec:
            raise NotImplementedError(
                f"history() 取数失败：股票池 {security[:5]} 均无行情数据")

        names = list(next(iter(per_sec.values())).keys()) or requested
        if not df:
            if single_field:
                key = names[0] if names else "close"
                return {sec: data.get(key) for sec, data in per_sec.items()}
            return dict(per_sec)

        # df=True：面板 DataFrame（MultiIndex 列 (field, security)）
        today = _to_date(self._context.now)
        dates = self._dates_before(int(count), today)
        series_list = []
        for sec, data in per_sec.items():
            for field in names:
                arr = np.asarray(data.get(field))
                if arr is None or len(arr) == 0:
                    continue
                series_list.append((field, sec, arr))
        if not series_list or not dates:
            raise NotImplementedError("history() 面板构建失败（无对齐数据）")
        min_len = min(len(dates), min(len(arr) for _, _, arr in series_list))
        index = pd.DatetimeIndex([pd.Timestamp(d) for d in dates[-min_len:]])
        if single_field:
            # 聚宽：fields 为单个字符串时列即证券代码（语料库普遍按
            # history(1, '1d', 'close', stocks).iloc[-1] 取 Series 再读 index）
            cols = list(dict.fromkeys(sec for _, sec, _ in series_list))
            for sec in security:
                if sec not in cols:
                    cols.append(sec)  # 停牌/无数据：整列 NaN，保留列名
            data_map = {s: arr[-min_len:] for _, s, arr in series_list}
            for sec in cols:
                data_map.setdefault(sec, np.full(min_len, np.nan))
            return pd.DataFrame(data_map, index=index,
                                columns=pd.Index(cols, name="security"))
        cols = pd.MultiIndex.from_tuples(
            [(f, s) for f, s, _ in series_list], names=["field", "security"])
        data_map = {
            (f, s): arr[-min_len:] for f, s, arr in series_list
        }
        return pd.DataFrame(data_map, index=index, columns=cols)

    def get_security_info(self, security, date=None, **kwargs):
        """聚宽 get_security_info(code)：证券上市信息适配。"""
        obid = str(security)
        inst = None
        try:
            inst = _rqapi.instruments(obid)
        except Exception:
            inst = None
        if inst is None:
            raise ValueError(f"无法获取证券信息: {obid}")
        return _SecurityInfo(inst, obid)

    def record(self, *args, **kwargs):
        """聚宽 record()：记录指标变量（批量回测仅收集+日志，不出图）。"""
        entry = {}
        for name, value in kwargs.items():
            entry[name] = value
        for value in args:
            entry.setdefault(f"arg{len(entry)}", value)
        if entry:
            self._records.append(entry)
            if len(self._records) > 5000:
                self._records = self._records[-2500:]

    # ---- 基本面（本地缓存 jq_local_data，懒加载 akshare）----

    def _fund_frame(self, day_str, codes=None):
        """构建 day 时点已披露基本面的 DataFrame（列名=聚宽字段名）。

        可见披露行只随 (year-2 截止日, 披露截止日跨过) 变化，因此全市场帧
        按 (截止日, 可见行数) 进程内缓存；代码过滤在缓存帧上切片。
        """
        import pandas as _pd
        from app.batch import jq_local_data as jd
        day = _to_date(day_str)
        try:
            jd.ensure_quarters(jd.quarter_ends_upto(day))
        except Exception as exc:  # noqa: BLE001
            self.log.warning("基本面季度拉取失败（用已有缓存）: %s", exc)
        year_cutoff = f"{int(day_str[:4]) - 2}-01-01"
        conn = jd._connect()
        try:
            nrows = conn.execute(
                "SELECT COUNT(*) FROM fundamentals_q"
                " WHERE announce_date <= ? AND report_date >= ?",
                (day_str, year_cutoff)).fetchone()[0]
            rows = None
        finally:
            conn.close()
        cached = getattr(self, "_fund_full_frame", None)
        if cached is not None and cached[0] == year_cutoff and cached[1] == nrows:
            df_full = cached[2]
        else:
            conn = jd._connect()
            try:
                rows = jd.fundamentals_rows(conn, day_str, None)
            finally:
                conn.close()
            df_full = self._build_fund_frame(day_str, rows)
            self._fund_full_frame = (year_cutoff, nrows, df_full)
        if codes:
            if df_full.empty:
                return df_full.copy()
            return df_full[df_full["code"].isin(codes)].copy()
        return df_full.copy()

    def _build_fund_frame(self, day_str, rows):
        """由披露行构建全市场基本面帧（TTM/股本等）。"""
        import pandas as _pd
        by = {}
        for row in rows:
            by.setdefault(row["code"], []).append(row)
        recs = []
        for code, lst in by.items():
            lst.sort(key=lambda r: r["report_date"])
            latest = lst[-1]

            def _ttm(field, _lst=lst, _latest=latest):
                cur = _latest.get(field)
                q = _latest["report_date"]
                if q[5:7] == "12":
                    return cur
                prev_annual = next(
                    (r.get(field) for r in reversed(_lst[:-1])
                     if r["report_date"][5:7] == "12"), None)
                prev_same = next(
                    (r.get(field) for r in _lst[:-1]
                     if r["report_date"][5:] == q[5:]), None)
                if cur is None or prev_annual is None or prev_same is None:
                    return cur
                return cur + prev_annual - prev_same

            shares = None
            if latest.get("equity") and latest.get("bps"):
                shares = latest["equity"] / latest["bps"]
            elif latest.get("eps") and latest.get("net_profit"):
                shares = latest["net_profit"] / latest["eps"]
            np_ttm = _ttm("net_profit")
            rev_ttm = _ttm("revenue")
            op_ttm = _ttm("operating_profit")
            ocf_ttm = _ttm("net_operate_cash_flow")
            prev_annual_eps = next(
                (r.get("eps") for r in reversed(lst[:-1])
                 if r["report_date"][5:7] == "12"), None)
            recs.append({
                "code": code, "day": day_str,
                "statDate": latest["report_date"],
                "eps": latest.get("eps"),
                "eps_ttm": _ttm("eps"),
                "eps_last_year": prev_annual_eps,
                "roe": latest.get("roe"),
                "bps": latest.get("bps"),
                "debt_to_assets": latest.get("debt_to_assets"),
                "inc_revenue_year_on_year": latest.get("revenue_yoy"),
                "inc_net_profit_year_on_year": latest.get("net_profit_yoy"),
                "net_profit_margin": (np_ttm / rev_ttm * 100
                                      if np_ttm is not None and rev_ttm else None),
                "gross_profit_margin": latest.get("gross_profit_margin"),
                "total_asset_turnover": (rev_ttm / latest["total_assets"]
                                         if rev_ttm and latest.get("total_assets") else None),
                # roa / inc_return：聚宽口径=净利润/总资产×100，本地用 TTM 净利润近似
                "roa": (np_ttm / latest["total_assets"] * 100
                        if np_ttm is not None and latest.get("total_assets") else None),
                "inc_return": (np_ttm / latest["total_assets"] * 100
                               if np_ttm is not None
                               and latest.get("total_assets") else None),
                # inc_net_profit_annual：聚宽=净利润年化同比，本地用报告期同比近似
                "inc_net_profit_annual": latest.get("net_profit_yoy"),
                # 利润表摘要（东财 stock_lrb_em，单位元，报告期累计）
                "operating_profit": latest.get("operating_profit"),
                "financial_expense": latest.get("financial_expense"),
                # 聚宽 indicator 比率族（TTM 口径 ×100 百分比）
                "operation_profit_to_total_revenue": (
                    op_ttm / rev_ttm * 100
                    if op_ttm is not None and rev_ttm else None),
                "ocf_to_revenue": (ocf_ttm / rev_ttm * 100
                                   if ocf_ttm is not None and rev_ttm else None),
                "ocf_to_operating_profit": (
                    ocf_ttm / op_ttm * 100
                    if ocf_ttm is not None and op_ttm else None),
                "ocf_to_net_profit": (ocf_ttm / np_ttm * 100
                                      if ocf_ttm is not None and np_ttm else None),
                "total_operating_revenue": rev_ttm,
                "operating_revenue": rev_ttm,
                "net_profit": np_ttm,
                # 利润总额：利润表摘要有真实值；缺失期退回净利润近似
                "total_profit": (latest.get("total_profit")
                                 if latest.get("total_profit") is not None
                                 else np_ttm),
                "total_assets": latest.get("total_assets"),
                "total_liabilities": latest.get("total_liabilities"),
                "total_owner_equities": latest.get("equity"),
                "cash_and_cash_equivalents": latest.get("cash_and_cash_equivalents"),
                "accounts_receivable": latest.get("accounts_receivable"),
                "inventory": latest.get("inventory"),
                "net_operate_cash_flow": latest.get("net_operate_cash_flow"),
                "net_operate_cash_flow_ttm": _ttm("net_operate_cash_flow"),
                "net_invest_cash_flow": latest.get("net_invest_cash_flow"),
                "net_finance_cash_flow": latest.get("net_finance_cash_flow"),
                "_shares": shares,
            })
        frame = _pd.DataFrame(recs, columns=None if recs else
                              ["code", "day", "statDate"])
        # None 混入会让数值列变 object，策略里 `df.a > df.b` 直接触发
        # ufunc 'greater_equal' 报错；构建期统一转 float
        for col in frame.columns:
            if col in ("code", "day", "statDate") or frame[col].dtype != object:
                continue
            sample = frame[col].dropna()
            if len(sample) and not isinstance(sample.iloc[0], str):
                frame[col] = _pd.to_numeric(frame[col], errors="coerce")
        return frame

    def _closes_map(self, codes, day_str):
        """code → day_str 收盘（或之前最近交易日）；bundle 直读序列缓存。"""
        m = {}
        for c in codes:
            try:
                m[c] = _close_on(c, day_str)
            except Exception:  # noqa: BLE001
                m[c] = None
        return m

    def _attach_valuation(self, df, day_str):
        import numpy as _np
        import pandas as _pd
        closes = self._closes_map(df["code"].tolist(), day_str)
        close = df["code"].map(closes).astype(float)
        shares = df["_shares"]
        df["market_cap"] = close * shares / 1e4          # 万元（聚宽口径）
        df["a_share_market_val"] = df["market_cap"]
        df["circulating_market_cap"] = df["market_cap"]  # 近似：全流通口径
        # 股本近似（聚宽口径：万股）：equity/bps 推总股本，全流通近似流通股本
        df["capitalization"] = shares / 1e4
        df["circulating_cap"] = shares / 1e4
        df["total_share"] = shares / 1e4
        df["float_share"] = shares / 1e4  # 近似：全流通口径
        # 换手率% = 当日成交量/总股本×100（近似：全流通口径）
        vols = [_field_on(c, "volume", day_str) for c in df["code"]]
        vol = _pd.to_numeric(_pd.Series(vols, index=df.index), errors="coerce")
        with _np.errstate(divide="ignore", invalid="ignore"):
            df["turnover_ratio"] = _np.where(
                shares.notna() & (shares > 0) & vol.notna(),
                vol / shares * 100, _np.nan)
        eps_ttm = df["eps_ttm"].astype(float)
        df["pe_ratio"] = _np.where(eps_ttm > 0, close / eps_ttm, _np.nan)
        eps_ly = df["eps_last_year"].astype(float)
        df["pe_ratio_last_year"] = _np.where(eps_ly > 0, close / eps_ly, _np.nan)
        bps = df["bps"].astype(float)
        df["pb_ratio"] = _np.where(bps > 0, close / bps, _np.nan)
        rev_ttm = df["total_operating_revenue"].astype(float)
        with _np.errstate(divide="ignore", invalid="ignore"):
            df["ps_ratio"] = _np.where(
                (rev_ttm > 0) & shares.notna(),
                close * shares / rev_ttm, _np.nan)
            ocf = df["net_operate_cash_flow_ttm"].astype(float)
            df["pcf_ratio"] = _np.where(
                (ocf > 0) & shares.notna(), close * shares / ocf, _np.nan)
        return df

    @staticmethod
    def _fund_col_name(col):
        if col in _JQ_FUND_ALIASES:
            return _JQ_FUND_ALIASES[col]
        return col

    @staticmethod
    def _fund_col_or_raise(col):
        name = JQRuntime._fund_col_name(col)
        if name in _JQ_MISSING_FIELDS:
            raise NotImplementedError(
                f"get_fundamentals 字段 {col!r} 本地免费数据无对应"
                "（rqdatac 专业字段）")
        return name

    @staticmethod
    def _expr_cols(node, acc=None):
        """收集查询表达式里引用到的列（filter/order_by 字段收集用）。"""
        if acc is None:
            acc = []
        if isinstance(node, _JQColumn):
            acc.append(node)
        elif isinstance(node, _JQExpr):
            JQRuntime._expr_cols(node.a, acc)
            JQRuntime._expr_cols(node.b, acc)
        return acc

    def _expr_series(self, df, node):
        """求值列表达式（列间 +-*/），返回 Series 或原始标量。"""
        import numpy as _np
        import pandas as _pd
        if isinstance(node, _JQColumn):
            name = self._fund_col_or_raise(node.name)
            if name not in df.columns:
                raise NotImplementedError(
                    f"get_fundamentals 不支持字段 {node.table}.{node.name}")
            if name == "code":
                return df[name]
            return _pd.to_numeric(df[name], errors="coerce")
        if isinstance(node, _JQExpr):
            a = self._expr_series(df, node.a)
            b = self._expr_series(df, node.b)
            try:
                if node.op == "+":
                    return a + b
                if node.op == "-":
                    return a - b
                if node.op == "*":
                    return a * b
                return a / b
            except (ZeroDivisionError, TypeError):
                return _np.nan
        return node

    def _fund_apply_cond(self, df, cond):
        import numpy as _np
        import pandas as _pd
        name = (self._fund_col_or_raise(cond.col.name)
                if isinstance(cond.col, _JQColumn) else None)
        if name == "code" and not isinstance(cond.value, (_JQExpr, _JQColumn)):
            if cond.op == "in":
                wanted = {jd_plain(v) for v in cond.value}
                return df["code"].isin(wanted)
            one = jd_plain(cond.value)
            if cond.op == "==":
                return df["code"] == one
            return df["code"] != one
        if name is not None and name not in df.columns:
            if cond.op == "!=" and df.empty:
                return df.index == df.index
            raise NotImplementedError(
                f"get_fundamentals 不支持字段 {cond.col.table}.{cond.col.name}")
        op = cond.op
        series = (self._expr_series(df, cond.col) if name is None
                  or name == "code" else _pd.to_numeric(df[name], errors="coerce"))
        val = (self._expr_series(df, cond.value)
               if isinstance(cond.value, (_JQExpr, _JQColumn)) else cond.value)
        if val is None:
            # 策略变量未赋值即入过滤（聚宽同款会炸）——给明确信息而非
            # float(None)/None<int 的晦涩 TypeError
            if op == "==":
                return series.isna()
            if op == "!=":
                return series.notna()
            raise NotImplementedError(
                f"get_fundamentals 过滤值为 None（操作符 {op!r}）："
                "策略参与比较的变量未赋值")
        if op == "<":
            return series < val
        if op == "<=":
            return series <= val
        if op == ">":
            return series > val
        if op == ">=":
            return series >= val
        if op == "==":
            return series == val
        if op == "!=":
            if isinstance(val, _pd.Series):
                return series != val
            return ~_np.isclose(series.fillna(-1e30), float(val)) & series.notna()
        if op == "between":
            return series.between(val[0], val[1])
        if op == "in":
            return series.isin(list(val))
        if op == "like":
            pat = str(val).replace("%", ".*")
            col = name if name in df.columns else series
            return col.astype(str).str.fullmatch(pat)
        raise NotImplementedError(f"get_fundamentals 过滤操作符 {op!r} 不支持")

    def get_fundamentals(self, query_object, date=None, statDate=None, **kwargs):
        import pandas as _pd
        from app.batch import jq_local_data as jd
        if not isinstance(query_object, _JQQuery):
            raise NotImplementedError(
                "get_fundamentals 需要 query(...) 查询对象")
        q = query_object
        day_str = _to_datetime_str(_to_date(
            date if date is not None else self._context.now))[:10]
        codes = None
        for cond in q.conds:
            if not isinstance(cond.col, _JQColumn) or cond.col.name != "code":
                continue
            if cond.op == "in":
                codes = {jd_plain(v) for v in cond.value}
            elif cond.op == "==" and codes is None:
                codes = {jd_plain(cond.value)}
        fixed = None
        if statDate is not None and str(statDate).strip():
            s = str(statDate).strip().lower().replace("-", "").replace("_", "")
            if len(s) == 4:
                fixed = f"{s}-12-31"
            elif len(s) == 6 and s[4:] in ("03", "06", "09", "12"):
                dd = {"03": "31", "06": "30", "09": "30", "12": "31"}[s[4:]]
                fixed = f"{s[:4]}-{s[4:]}-{dd}"
            elif len(s) == 8:
                fixed = f"{s[:4]}-{s[4:6]}-{s[6:]}"
            else:
                mq = re.fullmatch(r"(20\d{2})q([1-4])", s)
                if mq:  # 聚宽 '2024q4'/'2024Q4' 季度写法
                    q_end = {"1": "03-31", "2": "06-30",
                             "3": "09-30", "4": "12-31"}[mq.group(2)]
                    fixed = f"{mq.group(1)}-{q_end}"
                else:
                    raise NotImplementedError(
                        f"statDate={statDate!r} 格式不支持")
        df = self._fund_frame(day_str, codes)
        if fixed and not df.empty:
            df = df[df["statDate"] == fixed]
        used = set()
        # 聚宽语义：结果只含 query(...) 显式选择的字段——filter/order_by
        # 引用的字段参与过滤/排序但不进输出列（多列会炸 df.columns=[...] 赋值）；
        # 输出列名 = query 里的写法（pe_ratio_lyr/roe_wtd 等别名还原）
        pairs = []  # (输出列名, 内部帧列名)
        computed = []  # (.label() 的表达式选择，过滤/排序后求值)
        for sel in q.selects:
            if isinstance(sel, _JQTable):
                for f in sorted(_JQ_TABLE_FIELDS.get(sel._name, set())):
                    fc = self._fund_col_name(f)
                    used.add(fc)
                    if (f, fc) not in pairs:
                        pairs.append((f, fc))
            elif isinstance(sel, _JQLabeled):
                inner = sel.col
                if isinstance(inner, _JQColumn):
                    name = self._fund_col_or_raise(inner.name)
                    used.add(name)
                    if (sel.label, name) not in pairs:
                        pairs.append((sel.label, name))
                elif isinstance(inner, _JQExpr):
                    computed.append((sel.label, inner))
                    if (sel.label, sel.label) not in pairs:
                        pairs.append((sel.label, sel.label))
                    for c in self._expr_cols(inner):
                        used.add(self._fund_col_or_raise(c.name))
                else:
                    raise NotImplementedError(
                        f"get_fundamentals 不支持 .label() 目标 "
                        f"{type(inner).__name__}")
            elif isinstance(sel, _JQExpr):
                # 聚宽允许不带 .label() 的表达式列——按选择序自动命名
                # （策略通常随后 df.columns=[...] 按位置重命名）
                auto = f"expr_{len(computed)}"
                computed.append((auto, sel))
                if (auto, auto) not in pairs:
                    pairs.append((auto, auto))
                for c in self._expr_cols(sel):
                    used.add(self._fund_col_or_raise(c.name))
            elif isinstance(sel, _JQColumn):
                name = self._fund_col_or_raise(sel.name)
                used.add(name)
                if (sel.name, name) not in pairs:
                    pairs.append((sel.name, name))
            elif isinstance(sel, str):
                name = self._fund_col_or_raise(sel)
                used.add(name)
                if (sel, name) not in pairs:
                    pairs.append((sel, name))
        for node in list(q.conds) + list(q.orders):
            leaf = getattr(node, "col", node)
            for col in self._expr_cols(leaf):
                used.add(self._fund_col_or_raise(col.name))
            if isinstance(node, _JQCond):
                for col in self._expr_cols(node.value):
                    used.add(self._fund_col_or_raise(col.name))
        if used & _JQ_PRICE_FIELDS and not df.empty:
            if "market_cap" not in df.columns:
                df = self._attach_valuation(df, day_str)
        out = df
        for cond in q.conds:
            out = out[self._fund_apply_cond(out, cond)]
        if q.orders and not out.empty:
            import pandas as _pd
            keys, asc = {}, []
            for i, order in enumerate(q.orders):
                if isinstance(order.col, _JQExpr):
                    s = self._expr_series(out, order.col)
                    if not isinstance(s, _pd.Series):
                        continue
                    key = f"__jq_ord{i}"
                    out = out.assign(**{key: s})
                else:
                    name = self._fund_col_or_raise(order.col.name)
                    if name not in out.columns:
                        continue
                    key = name
                keys[key] = None
                asc.append(not order.desc)
            if keys:
                out = out.sort_values(list(keys), ascending=asc,
                                      na_position="last")
                tmp = [k for k in keys if k.startswith("__jq_ord")]
                if tmp:
                    out = out[[c for c in out.columns if c not in tmp]]
        if q._offset:
            out = out.iloc[int(q._offset):]
        if q._limit is not None:
            out = out.iloc[: int(q._limit)]
        # 表达式选择（.label() 或自动命名）：过滤/排序完成后求值（行对齐）
        for label, expr in computed:
            if label not in out.columns:
                out[label] = self._expr_series(out, expr)
        if not q.selects:
            pairs = [("code", "code")]
        ordered = []
        for _on, fc in pairs:
            if fc not in ordered:
                ordered.append(fc)
        missing = [c for c in ordered if c not in out.columns
                   and c not in ("day", "statDate")]
        for c in missing:
            out = out.assign(**{c: None})
        out = out[[c for c in ordered if c in out.columns]].copy()
        # 列名还原为 query 写法（同帧列多写法时逐列复制）
        final, cols_out = [], []
        for on, fc in pairs:
            if on not in out.columns and fc in out.columns:
                out[on] = out[fc]
            if on in out.columns and on not in cols_out:
                cols_out.append(on)
        out = out[cols_out].copy()
        if "code" in out.columns and not out.empty:
            out["code"] = out["code"].map(lambda c: jd.jq_code(c))
        if "day" in out.columns:
            out["day"] = day_str
        out = out.reset_index(drop=True)
        import pandas as _pd_out
        for col in out.columns:
            if col in ("code", "day", "statDate") or out[col].dtype != object:
                continue
            sample = out[col].dropna()
            if len(sample) and not isinstance(sample.iloc[0], str):
                out[col] = _pd_out.to_numeric(out[col], errors="coerce")
        return out

    def macro_run_query(self, query_object):
        """macro.run_query：月度宏观序列（支持范围见 _JQ_MACRO_TABLES）。"""
        import pandas as _pd
        from app.batch import jq_local_data as jd
        if not isinstance(query_object, _JQQuery):
            raise NotImplementedError("macro.run_query 需要 query(...) 查询对象")
        q = query_object
        used, selected = [], []

        def _use(table, field):
            if table not in _JQ_MACRO_TABLES:
                raise NotImplementedError(
                    f"macro 宏观表 {table} 本地无数据源"
                    f"（支持: {'/'.join(sorted(_JQ_MACRO_TABLES))}）")
            if field != "stat_month" and field not in _JQ_MACRO_TABLES[table]:
                raise NotImplementedError(
                    f"macro.{table}.{field} 本地免费数据无对应"
                    f"（可用: stat_month/{'/'.join(_JQ_MACRO_TABLES[table])}）")
            if (table, field) not in used:
                used.append((table, field))

        for sel in q.selects:
            if isinstance(sel, _JQTable):
                _use(sel._name, "stat_month")
                if (sel._name, "stat_month") not in selected:
                    selected.append((sel._name, "stat_month"))
                for fld in _JQ_MACRO_TABLES[sel._name]:
                    _use(sel._name, fld)
                    if (sel._name, fld) not in selected:
                        selected.append((sel._name, fld))
            elif isinstance(sel, _JQColumn):
                _use(sel.table, sel.name)
                if (sel.table, sel.name) not in selected:
                    selected.append((sel.table, sel.name))
            else:
                raise NotImplementedError(
                    f"macro.run_query 不支持 query 参数 {type(sel).__name__}")
        if not selected:
            raise NotImplementedError(
                "macro.run_query 需要 query(...) 至少选择一个字段")
        for cond in q.conds:
            if isinstance(cond.col, _JQColumn):
                _use(cond.col.table, cond.col.name)
        for order in q.orders:
            if isinstance(order.col, _JQColumn):
                _use(order.col.table, order.col.name)
        names = {f"{t}.{f}" for t, f in used if f != "stat_month"}
        try:
            jd.ensure_macro_month()
        except Exception as exc:  # noqa: BLE001
            self.log.warning("月度宏观序列拉取失败（用已有缓存）: %s", exc)
        conn = jd._connect()
        try:
            data = jd.macro_month_rows(conn, names)
        finally:
            conn.close()
        months = sorted({m for s in data.values() for m in s})
        frame = _pd.DataFrame({"stat_month": months})
        for table, field in used:
            if field == "stat_month":
                continue
            frame[field] = frame["stat_month"].map(
                data.get(f"{table}.{field}", {}))

        def _mask(df, cond):
            col = cond.col
            name = col.name if isinstance(col, _JQColumn) else None
            if name is None or name not in df.columns:
                raise NotImplementedError(
                    f"macro.run_query 不支持过滤字段 "
                    f"{getattr(col, 'name', col)!r}")
            op = cond.op
            if name == "stat_month":
                # 月粒度字典序比较；'2024-01'/'2024-01-01'/datetime 都归一到 YYYY-MM
                s = df[name].astype(str).str[:7]
                v = str(cond.value)[:7]
                if op == "in":
                    return s.isin({str(x)[:7] for x in cond.value})
                if op == "between":
                    return s.between(str(cond.value[0])[:7],
                                     str(cond.value[1])[:7])
            else:
                s = df[name].astype(float)
                v = cond.value
                if op == "in":
                    return s.isin([float(x) for x in v])
                if op == "between":
                    return s.between(float(v[0]), float(v[1]))
            if op == "<":
                return s < v
            if op == "<=":
                return s <= v
            if op == ">":
                return s > v
            if op == ">=":
                return s >= v
            if op == "==":
                return s == v
            if op == "!=":
                return s != v
            raise NotImplementedError(
                f"macro.run_query 过滤操作符 {op!r} 不支持")

        out = frame
        for cond in q.conds:
            out = out[_mask(out, cond)]
        for order in reversed(q.orders):  # 依次单键排序，先 order_by 者优先级高
            name = order.col.name if isinstance(order.col, _JQColumn) else None
            if name not in out.columns:
                continue
            out = out.sort_values(name, ascending=not order.desc,
                                  na_position="last")
        if q._offset:
            out = out.iloc[int(q._offset):]
        if q._limit is not None:
            out = out.iloc[: int(q._limit)]
        out = out[[f for _t, f in selected]].reset_index(drop=True)
        for c in out.columns:  # 整列缺失时 map 出 object dtype
            if c != "stat_month" and out[c].dtype == object:
                out[c] = _pd.to_numeric(out[c], errors="coerce")
        return out

    def get_fundamentals_continuously(self, query_object, end_date=None,
                                      count=5, panel=False, **kwargs):
        import pandas as _pd
        end = _to_date(end_date if end_date is not None else self._context.now)
        days = self._dates_before(int(count), end + timedelta(days=1)) or [end]
        frames = []
        for d in days:
            f = self.get_fundamentals(query_object, date=d)
            if not f.empty:
                f = f.copy()
                f.insert(0, "day", d.isoformat())
                frames.append(f)
        if not frames:
            return _pd.DataFrame()
        return _pd.concat(frames, ignore_index=True)

    def send_message(self, *args, **kwargs):
        # 聚宽模拟盘/实盘消息推送 API：批量回测场景 no-op
        pass

    def read_file(self, path, *args, **kwargs):
        """聚宽 read_file：读文件内容。相对路径基于 job 目录
        （rqalpha 子进程 cwd = job 目录，原始策略文件就在其中）。"""
        p = Path(str(path))
        if not p.is_absolute():
            p = Path.cwd() / p
        if not p.exists():
            raise FileNotFoundError(
                f"read_file: 文件不存在 {p}（相对路径基于回测 job 目录；"
                "聚宽研究环境附属文件未随语料提供）")
        return p.read_text(encoding="utf-8", errors="replace")

    def write_file(self, path, content, append=False, **kwargs):
        """聚宽 write_file：写文本到回测 job 目录（相对路径基于 cwd）。"""
        p = Path(str(path))
        if not p.is_absolute():
            p = Path.cwd() / p
        p.parent.mkdir(parents=True, exist_ok=True)
        mode = "a" if append else "w"
        with open(p, mode, encoding="utf-8") as f:
            f.write(str(content))

    def get_all_trade_days(self, *args, **kwargs):
        """聚宽 get_all_trade_days()：全部交易日（日历）。

        返回 object dtype 的 datetime.date 数组——聚宽原生语义是 date 对象：
        `.size`/`[i]`/`np.diff`（date-date=timedelta）/与 date 直接比较都成立。
        datetime64 数组会让 `date <= values[i]` 抛
        "'int' and 'datetime.date' not supported"（numpy 对 date 的怪报错）。
        """
        try:
            if self._feed is not None:
                # feed 模式：日历止于当前虚拟日（runner 供数无 2027 远期）
                end = _to_datetime_str(_to_date(self._context.now))
            else:
                end = "2027-12-31"
            days = self._trading_dates("2005-01-01", end)
            return np.asarray([_to_date(d) for d in days], dtype=object)
        except Exception:
            return np.asarray([], dtype=object)

    def enable_profile(self, *args, **kwargs):
        """聚宽性能分析开关：批量回测 no-op。"""
        pass

    def get_trades(self, *args, **kwargs):
        """聚宽 get_trades()：返回 dict（聚宽语义：{代码: 成交记录}，
        策略常见 trades.values() 迭代）。批量回测未接入成交明细 → 空 dict。"""
        if not self.meta.get("_get_trades_warned"):
            self.meta["_get_trades_warned"] = True
            self.log.warn("get_trades() 返回空 dict（批量回测未接入成交明细查询）")
        return {}

    def _realtime_unsupported(self, api_name):
        def _raise(*args, **kwargs):
            raise NotImplementedError(
                f"{api_name}: 实时/融资融券 API 在日线批量回测中不支持")
        return _raise

    def query(self, *args, **kwargs):
        # 聚宽语义：过滤条件可直接写进 query(...)（如 query(code, pe, pe > 0)），
        # 条件进 conds 参与过滤、不作为 select 列——静默丢弃会扭曲选股结果
        conds = [a for a in args if isinstance(a, _JQCond)]
        q = _JQQuery(*[a for a in args if not isinstance(a, _JQCond)])
        if conds:
            q.filter(*conds)
        return q

    def subscribe(self, *args, **kwargs):
        raise NotImplementedError(
            "subscribe: 实时订阅 API 在日线批量回测中不支持"
            "（handle_bar/run_daily 已覆盖日线级调度）")

    def marginsec_open(self, *args, **kwargs):
        raise NotImplementedError("marginsec_open: 融资融券交易不支持（日线普通账户回测）")

    def marginsec_close(self, *args, **kwargs):
        raise NotImplementedError("marginsec_close: 融资融券交易不支持（日线普通账户回测）")

    def purchase(self, *args, **kwargs):
        raise NotImplementedError("purchase: 场外基金申购不支持（日线场内回测）")

    def redeem(self, *args, **kwargs):
        raise NotImplementedError("redeem: 场外基金赎回不支持（日线场内回测）")

    def get_index_stocks(self, index_code, date=None, **kwargs):
        from app.batch import jq_local_data as jd
        base = jd_plain(index_code).upper()
        if str(index_code).strip().upper().startswith("H30"):
            base = str(index_code).strip().upper().split(".")[0]
        conn = jd._connect()
        try:
            jd.ensure_index_snapshot(conn, base)
            if date is not None:
                # 有「纳入日期」的源（深交所系）按查询时点过滤：
                # 排除查询日之后才纳入的新股（减轻次新股炸 linregress/均线类）；
                # 无纳入日期的源（中证系）保持全量
                qd = str(date)[:10]
                rows = conn.execute(
                    "SELECT code FROM index_constituents WHERE index_code=?"
                    " AND (include_date IS NULL OR include_date = ''"
                    "      OR include_date <= ?)", (base, qd)).fetchall()
            else:
                rows = conn.execute(
                    "SELECT code FROM index_constituents WHERE index_code=?",
                    (base,)).fetchall()
        finally:
            conn.close()
        if not rows:
            raise RuntimeError(f"指数 {index_code!r} 无成分股数据")
        # 时点过滤：快照是「当前成分」，用于历史日期时未上市/已退市股票会
        # 漏进股票池（csindex 源 include_date=NULL，纳入日期过滤失效）→
        # rqalpha is_active_instrument 拒绝、整个 run 崩掉。按查询日（缺省
        # 用当前回测日）的上市/退市日期过滤。
        ref = None
        if date is not None:
            ref = _to_date(date)
        elif self._context is not None:
            try:
                ref = _to_date(self._context.now)
            except Exception:  # noqa: BLE001
                ref = None
        inst_dates = _bundle_instrument_dates()
        if inst_dates and ref is not None:
            kept, dropped = [], []
            for r in rows:
                obid = jd_jqcode(r[0])
                info = inst_dates.get(obid)
                listed, delisted = info if info else (None, None)
                if info is not None and (listed is None or listed <= ref) \
                        and (delisted is None or delisted >= ref):
                    kept.append(r)
                else:
                    dropped.append(obid)
            total_snapshot = len(rows)
            rows = kept
            if dropped:
                self.log.warning(
                    "get_index_stocks(%s): 时点过滤排除 %d 只（查询日 %s，"
                    "未上市/已退市/不在 bundle）: %s%s", index_code,
                    len(dropped), ref, ", ".join(dropped[:8]),
                    "…" if len(dropped) > 8 else "")
            if not rows:
                raise RuntimeError(
                    f"指数 {index_code!r} 在查询日 {ref} 无已上市成分"
                    f"（快照 {total_snapshot} 只均被时点过滤排除）")
        if date is not None:
            self.log.warning(
                "get_index_stocks(%s): 免费源仅当前成分快照，date 仅按纳入日期"
                "粗过滤（历史回测仍存在幸存者偏差）", index_code)
        return [jd_jqcode(r[0]) for r in rows]

    def get_industry_stocks(self, industry_code, date=None, **kwargs):
        """聚宽 get_industry_stocks(行业代码, date)：行业成分股列表。

        本地 = index_constituents 快照（申万 801 系走 index_component_sw，
        其余指数走对应免费源）；date 按纳入日期粗过滤（历史仍有幸存者偏差）。
        """
        return self.get_index_stocks(industry_code, date=date)

    def get_index_weights(self, index_code, date=None, **kwargs):
        """聚宽 get_index_weights(index_code, date=None)：指数成分权重。

        返回 DataFrame：index=聚宽证券代码、列 weight（语料用法
        `.weight[s]` / `sort_values(by='weight')` / 遍历 `.index`）。
        免费源限制：当前快照（无历史权重，get_index_stocks 已 WARNING）；
        中证系官方权重（index_stock_cons_weight_csindex），申万/深交所系
        或权重缺失 → 等权回退（WARNING，按权重选 top-N 属近似）。
        """
        from app.batch import jq_local_data as jd
        codes = self.get_index_stocks(index_code, date=date)
        base = jd_plain(index_code)
        conn = jd._connect()
        try:
            jd.ensure_index_weights(conn, base)
            wrows = conn.execute(
                "SELECT code, weight FROM index_constituents"
                " WHERE index_code=? AND weight IS NOT NULL",
                (base,)).fetchall()
        finally:
            conn.close()
        weights = {r[0]: float(r[1]) for r in wrows if r[1] is not None}
        n = len(codes)
        values, missing = [], 0
        for c in codes:
            w = weights.get(jd_plain(c))
            if w is None:
                missing += 1
                w = (1.0 / n) if n else 0.0
            values.append(w)
        if missing:
            self._warn_once(
                "index_weights_equal",
                "get_index_weights(%s): %d/%d 只无官方权重（免费源仅中证系"
                "覆盖），等权回退——按权重选 top-N 属近似", index_code,
                missing, n)
        return pd.DataFrame({"weight": values},
                            index=[str(c) for c in codes])

    def _fund_field_filter(self, fn_name, security_list, column, keep_mask):
        """基本面字段过滤公共管线：返回 保留行 code 的聚宽代码列表。"""
        import pandas as _pd
        if not isinstance(column, _JQColumn):
            raise NotImplementedError(
                f"{fn_name} 第二参须为查询字段（如 indicator.roe）")
        name = self._fund_col_or_raise(column.name)
        day_str = _to_datetime_str(_to_date(self._context.now))[:10]
        codes = {jd_plain(s) for s in (security_list or [])}
        df = self._fund_frame(day_str, codes or None)
        if df.empty:
            return []
        if name in _JQ_PRICE_FIELDS and "market_cap" not in df.columns:
            df = self._attach_valuation(df, day_str)
        if name not in df.columns:
            raise NotImplementedError(
                f"{fn_name}: {column.table}.{column.name} 本地无数据")
        s = _pd.to_numeric(df[name], errors="coerce")
        keep = df.loc[keep_mask(s), "code"]
        return [jd_jqcode(c) for c in keep.tolist()]

    def financial_data_filter_dayu(self, security_list, column, threshold,
                                   **kwargs):
        """financial_data_filter_dayu(股票池, 字段, 阈值)：保留 字段 > 阈值。

        语料用法自洽（inc_net_profit>0、gpm>10/20、net_operate_cash_flow>0）。
        """
        return self._fund_field_filter(
            "financial_data_filter_dayu", security_list, column,
            lambda s: s > float(threshold))

    def financial_data_filter_qujian(self, security_list, column, bounds,
                                     **kwargs):
        """financial_data_filter_qujian(股票池, 字段, (下界, 上界))：区间过滤。

        语料用法自洽（roe (3,40)、pb_ratio (0,2)）。
        """
        lo, hi = float(bounds[0]), float(bounds[1])
        return self._fund_field_filter(
            "financial_data_filter_qujian", security_list, column,
            lambda s: (s >= lo) & (s <= hi))

    def _listed_date(self, security):
        """标的上市日（all_instruments 一次性建缓存）。"""
        cache = getattr(self, "_listed_cache", None)
        if cache is None:
            cache = self._listed_cache = {}
            try:
                inst = _rqapi.all_instruments()
                if isinstance(inst, pd.DataFrame):
                    for r in inst.to_dict("records"):
                        oid = r.get("order_book_id") or r.get("symbol")
                        listed = r.get("listed_date")
                        if oid:
                            cache[str(oid)] = (_to_date(listed)
                                               if listed is not None else None)
            except Exception:  # noqa: BLE001
                pass
        return cache.get(str(security))

    def ipo_days_dayu(self, context, security, min_days, **kwargs):
        """ipo_days_dayu(context, security, n)：是否已上市满 n 天（滤次新）。"""
        listed = self._listed_date(security)
        if listed is None:
            return False
        today = _to_date(self._context.now)
        return (today - listed).days >= int(min_days)

    def _exit_monitor(self, context, threshold, direction, securities):
        """聚宽 kuanke 止损/止盈监控：逐票按成本价比较现价，触发即清仓。

        日线近似：现价取当日 bar 收盘（与撮合价一致）；T+1 可卖量约束遵守。
        """
        pos = context.portfolio.positions
        day_str = _to_datetime_str(_to_date(self._context.now))[:10]
        targets = list(securities) if securities else list(pos.keys())
        for sec in targets:
            try:
                p = pos[sec]
            except Exception:  # noqa: BLE001
                continue
            if not p.closeable_amount or p.closeable_amount <= 0:
                continue
            try:
                cost = float(p.avg_cost or 0.0)
            except (TypeError, ValueError):
                continue
            if cost <= 0:
                continue
            price = _field_on(sec, "close", day_str)
            if not price:
                continue
            ret = price / cost - 1.0
            hit = (ret <= -threshold) if direction == "loss" \
                else (ret >= threshold)
            if not hit:
                continue
            self.log.info("触发止损/止盈(%s) %s: 成本%.3f 现价%.3f 收益%.2f%%",
                          "loss" if direction == "loss" else "profit",
                          sec, cost, price, ret * 100)
            if self._feed is not None:
                # feed 模式：清仓委托 RunnerFeed → SimSession.order_target
                res = self._feed.order_target(str(sec), 0)
            else:
                res = _rqapi.order_to(str(sec), 0)
            if res is not None:
                ad = _OrderAdapter(res)
                oid = getattr(ad, "order_id", None)
                self._orders[str(oid) if oid is not None else id(ad)] = ad

    def security_stoploss(self, context, loss=None, securities=None, **kwargs):
        """聚宽 kuanke security_stoploss(context, loss=0.05[, 股票列表])。"""
        if loss is None:
            loss = kwargs.get("loss", 0.05)
        if securities is None:
            securities = kwargs.get("securities")
        self._exit_monitor(context, abs(float(loss)), "loss", securities)

    def security_stopprofit(self, context, profit=None, securities=None,
                            **kwargs):
        """聚宽 kuanke security_stopprofit(context, profit=0.2[, 股票列表])。"""
        if profit is None:
            profit = kwargs.get("profit", 0.2)
        if securities is None:
            securities = kwargs.get("securities")
        self._exit_monitor(context, abs(float(profit)), "profit", securities)

    # ---- kuanke.wizard 家族社区助手（best-effort 实现）----
    # 语料考证见各 docstring；语义为推断的函数首次调用打 WARNING
    #（拒绝静默扭曲：信息进 run.log，用户可见）。

    def _warn_once(self, key, msg, *args):
        warned = self.meta.setdefault("_wizard_warned", set())
        if key not in warned:
            warned.add(key)
            self.log.warning(msg, *args)

    def _portfolio_total(self) -> float:
        """组合总资产（rqalpha portfolio.total_value；缺失时 cash+市值）。"""
        real = getattr(self._context, "portfolio", None)
        if real is None:
            return 0.0
        total = getattr(real, "total_value", None)
        if total is None:
            total = ((getattr(real, "cash", 0.0) or 0.0)
                     + (getattr(real, "market_value", 0.0) or 0.0))
        try:
            return float(total or 0.0)
        except (TypeError, ValueError):
            return 0.0

    def _portfolio_base(self) -> float:
        """组合基准（初始资金 = 聚宽 inout_cash 口径）。"""
        try:
            return float(self._context.run_info.stock_starting_cash)
        except Exception:  # noqa: BLE001
            return 0.0

    def _register_order(self, res):
        """rqalpha 下单结果 → _orders 登记（聚宽 get_orders 语义）。"""
        if res is None:
            return None
        ad = _OrderAdapter(res)
        oid = getattr(ad, "order_id", None)
        self._orders[str(oid) if oid is not None else id(ad)] = ad
        return ad

    def _feed_order(self, name, args, kwargs):
        """feed 模式订单派发：jq 订单 API 名 → feed 方法（T7 RunnerFeed →
        SimSession.order_*；撮合价由 session price_resolver 给出，不经订单
        通道）。拒单返回 None（session 已记 broker.rejections）。

        - order/order_shares(sec, ±amount)：负数=卖出 → feed.order(abs)；
        - order_to(sec, target) → feed.order_target；
        - order_value/order_percent/order_target_value/order_target_percent
          → feed 同名方法；
        - order_lots(sec, ±lots)：SimSession 无同名方法，按 1 手=100 股换算
          股数 → feed.order（计划对应表未列此 API，偏差记入 commit message）。
        """
        feed = self._feed
        if len(args) < 2:
            raise ValueError(
                f"{name}: feed 模式订单需要位置参数 (security, 数量/金额/比例)")
        security = str(args[0])
        amount = args[1]
        if name == "order_to":
            return feed.order_target(security, int(amount))
        if name in ("order_value", "order_percent",
                    "order_target_value", "order_target_percent"):
            return getattr(feed, name)(security, float(amount))
        if name == "order_lots":
            lots = int(amount)
            # A 股语境假设：1 手=100 股（本仓库语料均为 A 股策略；ETF/
            # 可转债等每手股数不同的品种不在支持面内——现场遇到再扩展）
            return feed.order(security, abs(lots) * 100,
                              "buy" if lots >= 0 else "sell")
        # order_shares / order（jq order(sec, ±amount)，负数=卖出）
        shares = int(amount)
        return feed.order(security, abs(shares),
                          "buy" if shares >= 0 else "sell")

    def _liquidate(self, context, targets):
        """清仓目标持仓（T+1 可卖约束，同 _exit_monitor）。targets 空=全部。"""
        pos = (getattr(getattr(context, "portfolio", None),
                       "positions", None) or {})
        for sec in (list(targets) if targets else list(pos.keys())):
            try:
                p = pos[sec]
            except Exception:  # noqa: BLE001
                continue
            if not getattr(p, "closeable_amount", 0):
                continue
            if self._feed is not None:
                self._register_order(self._feed.order_target(str(sec), 0))
            else:
                self._register_order(_rqapi.order_to(str(sec), 0))

    def financial_data_filter_xiaoyu(self, security_list, column, threshold,
                                     **kwargs):
        """financial_data_filter_xiaoyu(股票池, 字段, 阈值)：保留 字段 < 阈值。

        与 financial_data_filter_dayu（保留 >）命名对仗（小雨=小于）。语料
        证据：低PB策略 pb_ratio 0.85、次新小盘 circulating_market_cap
        100/500、大盘股策略 pe_ratio 300（估值上限）——均与「<阈值」自洽。
        """
        return self._fund_field_filter(
            "financial_data_filter_xiaoyu", security_list, column,
            lambda s: s < float(threshold))

    def _ma_state(self, security, n1, n2, field="close", above=True):
        """MA(n1) vs MA(n2) 状态判定；历史不足/NaN → False（保守不触发）。

        语料 (5,10)/(8,89) 参数序 = 「短窗、长窗」；SMA 口径。
        """
        s = self._history_last_field(security, field, max(int(n1), int(n2)))
        if s is None:
            return False
        n1, n2 = int(n1), int(n2)
        ma_short = s.iloc[-n1:].mean()
        ma_long = s.iloc[-n2:].mean()
        if pd.isna(ma_short) or pd.isna(ma_long):
            return False
        return bool(ma_short > ma_long) if above else bool(ma_short < ma_long)

    def MA_judge_duotou(self, security, short_n, long_n, **kwargs):
        """MA_judge_duotou(security, 短窗, 长窗)：短均线 > 长均线（多头）。"""
        return self._ma_state(security, short_n, long_n, "close", above=True)

    def MA_judge_jincha(self, security, short_n, long_n, **kwargs):
        """MA_judge_jincha(security, 短窗, 长窗)：金叉状态 MA(短) > MA(长)。

        best-effort：与 MA_judge_duotou 同为「多头排列状态」口径（语料用法
        完全一致，如 (5,10) 过滤式）；「当日发生上穿事件」的读法会让过滤日
        几乎恒空，不采。事件语义差异见家族 WARNING。
        """
        self._warn_once(
            "ma_judge_state",
            "MA/MACD judge 家族为 best-effort「状态」口径（当前多头/空头/金叉"
            "状态），非「当日穿越事件」——与聚宽社区原文可能存在语义差异")
        return self._ma_state(security, short_n, long_n, "close", above=True)

    def MA_judge_sicha(self, security, short_n, long_n, **kwargs):
        """MA_judge_sicha(security, 短窗, 长窗)：死叉状态 MA(短) < MA(长)。"""
        return self._ma_state(security, short_n, long_n, "close", above=False)

    def MA_judge_kongtou(self, security, short_n, long_n, **kwargs):
        """MA_judge_kongtou(security, 短窗, 长窗)：空头排列 MA(短) < MA(长)。

        与 MA_judge_sicha 同为空头状态口径（家族命名冗余，best-effort 对齐）。
        """
        return self._ma_state(security, short_n, long_n, "close", above=False)

    def MA_VOLUME_judge_sicha(self, security, short_n, long_n, **kwargs):
        """MA_VOLUME_judge_sicha(security, 短窗, 长窗)：量均线死叉（缩量）。

        MA_judge_sicha 镜像（field=volume）：卖出过滤语料中语义自洽。
        """
        return self._ma_state(security, short_n, long_n, field="volume",
                              above=False)

    def _macd_dif_dea(self, security, fast, slow, signal):
        """MACD 标准口径：返回 (DIF 末值, DEA 末值)；历史不足/全 NaN → nan。"""
        fast, slow, signal = int(fast), int(slow), int(signal)
        need = slow + signal + 60  # EMA 收敛缓冲
        df = self.attribute_history(security, need, "1d", ["close"])
        if df is None or len(df) < slow + signal:
            return float("nan"), float("nan")
        close = pd.to_numeric(df["close"], errors="coerce")
        if close.isna().all():
            return float("nan"), float("nan")
        close = close.ffill()
        ema_f = close.ewm(span=fast, adjust=False).mean()
        ema_s = close.ewm(span=slow, adjust=False).mean()
        dif = ema_f - ema_s
        dea = dif.ewm(span=signal, adjust=False).mean()
        return float(dif.iloc[-1]), float(dea.iloc[-1])

    def MACD_judge_jincha(self, security, fast=12, slow=26, signal=9,
                          **kwargs):
        """MACD_judge_jincha(security, fast, slow, signal)：金叉状态 DIF > DEA。

        best-effort：语料为过滤式列表推导（[s for s in list if ...]），判
        「当前处于金叉状态」而非「当日发生金叉事件」（事件口径在过滤日几乎
        恒不成立）。EMA 标准口径（adjust=False）；停牌 NaN 前值填充。
        """
        self._warn_once(
            "macd_judge_state",
            "MACD judge 家族为 best-effort「状态」口径（DIF vs DEA），非"
            "「当日穿越事件」——与聚宽社区原文可能存在语义差异")
        d, e = self._macd_dif_dea(security, fast, slow, signal)
        if pd.isna(d) or pd.isna(e):
            return False
        return bool(d > e)

    def MACD_judge_sicha(self, security, fast=12, slow=26, signal=9,
                         **kwargs):
        """MACD_judge_sicha(security, fast, slow, signal)：死叉状态 DIF < DEA。

        MACD_judge_jincha 镜像（状态口径，best-effort）。
        """
        d, e = self._macd_dif_dea(security, fast, slow, signal)
        if pd.isna(d) or pd.isna(e):
            return False
        return bool(d < e)

    def _history_last_field(self, security, field, count=1):
        """attribute_history 取单字段序列（列名归一化；失败 None）。"""
        norm = _normalize_fields(field)
        col = norm[0] if isinstance(norm, list) and norm else str(field)
        df = self.attribute_history(security, count, "1d", [field])
        if df is None or df.empty or col not in df.columns:
            return None
        return pd.to_numeric(df[col], errors="coerce")

    def situation_filter_dayu(self, security, field, threshold, **kwargs):
        """situation_filter_dayu(security, 字段, 阈值)：最新 bar 字段 > 阈值。

        语料用法 ('high',12)/('close',10) = 低价股排除过滤；`_ma` 变体的
        存在反证 plain 版非均线比较（绝对阈值）。取最近已完成 bar
        （attribute_history 不含当天）。
        """
        s = self._history_last_field(security, field, 1)
        if s is None:
            return False
        last = s.iloc[-1]
        if pd.isna(last):
            return False
        return bool(float(last) > float(threshold))

    def situation_filter_dayu_ma(self, security, field, n, **kwargs):
        """situation_filter_dayu_ma(security, 字段, n)：字段 > MA(字段, n)。

        best-effort：语料 ('volume', 20) = 放量判定；最近 bar 字段值 vs
        最近 n 根均值（含当前 bar）。
        """
        s = self._history_last_field(security, field, max(1, int(n)))
        if s is None:
            return False
        last = s.iloc[-1]
        ma = s.mean()
        if pd.isna(last) or pd.isna(ma):
            return False
        return bool(float(last) > float(ma))

    def judge_security_max_proportion(self, context, security, cash,
                                      max_proportion, **kwargs):
        """judge_security_max_proportion(context, 股票, 资金, 上限比例)。

        best-effort：单票资金上限 = 总资产 × 比例（比例 >1 按百分数解读，
        语料 g.security_max_proportion=1 → 100% 无实际约束）→ min(cash, 上限)。
        """
        try:
            cash = float(cash)
        except (TypeError, ValueError):
            return cash
        try:
            p = float(max_proportion)
        except (TypeError, ValueError):
            return cash
        if p <= 0:
            return cash
        total = self._portfolio_total()
        if total <= 0:
            return cash
        frac = p / 100.0 if p > 1 else p
        return min(cash, total * frac)

    def max_buy_value_or_amount(self, security, buy_value, max_buy_value=None,
                                max_buy_amount=None, **kwargs):
        """max_buy_value_or_amount(股票, 资金预算, 资金上限, 股数上限) → 股数。

        best-effort：股数 = floor(预算/现价/100)×100（整手）；max_buy_amount
        给股数上限、max_buy_value 给资金上限（都取 min）。无现价 → 0。
        """
        try:
            budget = float(buy_value)
        except (TypeError, ValueError):
            return 0
        day_str = _to_datetime_str(_to_date(self._context.now))[:10]
        try:
            price = float(_field_on(security, "close", day_str) or 0.0)
        except (TypeError, ValueError):
            price = 0.0
        if price <= 0 or budget <= 0:
            return 0
        shares = int(budget / price // 100) * 100
        if max_buy_amount not in (None, ""):
            try:
                shares = min(shares, int(float(max_buy_amount) // 100) * 100)
            except (TypeError, ValueError):
                pass
        if max_buy_value not in (None, ""):
            try:
                mv = float(max_buy_value)
                if mv > 0:
                    shares = min(shares, int(mv / price // 100) * 100)
            except (TypeError, ValueError):
                pass
        return max(shares, 0)

    def _style_weights(self, styles, lists, day_str):
        """cap 系 order_style 的市值权重 {plain_code: cap}；不可得 None。"""
        try:
            codes = {jd_plain(s) for s in lists}
            df = self._fund_frame(day_str, codes)
            if df is None or df.empty:
                return None
            col = ("circulating_market_cap"
                   if styles == "by_circulating_market_cap_percent"
                   else "market_cap")
            if col not in df.columns:
                df = self._attach_valuation(df, day_str)
            if col not in df.columns:
                return None
            w = pd.to_numeric(df[col], errors="coerce")
            weights = {str(c): float(v) for c, v in zip(df["code"], w)
                       if pd.notna(v) and float(v) > 0}
            return weights or None
        except Exception:  # noqa: BLE001
            return None

    def order_style(self, context, buy_lists, max_num, style_str,
                    style_value, **kwargs):
        """order_style(context, 股票列表, 最多持有数, 风格, 值) → {股票: 资金}。

        best-effort（社区原文未见，语义为推断，首次调用 WARNING）：
        - by_amount：语料注释「每次买入固定股数」→ value=每股固定股数，
          资金 = value × 现价（下游 max_buy_value_or_amount 还原股数）；
        - by_cap_mean / by_market_cap_percent / by_circulating_market_cap_percent：
          可用资金 × value%（value∈(0,100]）按市值/流通市值权重分配；市值
          不可得 → 等分回退；
        - 未知风格：等分回退。
        """
        self._warn_once(
            "order_style",
            "order_style 为 best-effort 实现（社区原文未见）：by_amount=固定"
            "股数×现价；其余风格按可用资金 value%% 市值权重/等分分配", )
        lists = [str(s) for s in (buy_lists or [])]
        if not lists:
            return {}
        day_str = _to_datetime_str(_to_date(self._context.now))[:10]
        styles = str(style_str or "").strip().lower()
        if styles == "by_amount":
            try:
                shares = float(style_value)
            except (TypeError, ValueError):
                shares = 0.0
            out = {}
            for s in lists:
                try:
                    price = float(_field_on(s, "close", day_str) or 0.0)
                except (TypeError, ValueError):
                    price = 0.0
                out[s] = shares * price if price > 0 and shares > 0 else 0.0
            return out
        real = getattr(self._context, "portfolio", None)
        try:
            available = float(getattr(real, "cash", 0.0) or 0.0)
        except (TypeError, ValueError):
            available = 0.0
        pct = 1.0
        try:
            v = float(style_value)
            if 0 < v <= 100:
                pct = v / 100.0
        except (TypeError, ValueError):
            pass
        budget = available * pct
        if styles in ("by_market_cap_percent",
                      "by_circulating_market_cap_percent", "by_cap_mean"):
            weights = self._style_weights(styles, lists, day_str)
            if weights:
                tot = sum(weights.values())
                if tot > 0:
                    return {s: budget * weights.get(jd_plain(s), 0.0) / tot
                            for s in lists}
        per = budget / len(lists)
        return {s: per for s in lists}

    def portfolio_stoploss(self, context, ratio, sell_list=None, **kwargs):
        """portfolio_stoploss(context, 亏损比例, [卖出列表])：清仓触发。

        best-effort：组合累计收益（总资产 vs 初始资金）≤ -ratio → 清仓
        sell_list（空=全部持仓；T+1 可卖约束）。
        """
        self._warn_once(
            "portfolio_stoploss",
            "portfolio_stoploss 为 best-effort 实现：总资产相对初始资金亏损 "
            "≥ ratio 触发清仓（峰值口径见 portfolio_max_stoploss）")
        total = self._portfolio_total()
        base = self._portfolio_base()
        if base > 0 and total <= base * (1.0 - abs(float(ratio))):
            self._liquidate(context, sell_list)

    def portfolio_max_stoploss(self, context, ratio, sell_list=None,
                               **kwargs):
        """portfolio_max_stoploss(context, 回撤比例, [卖出列表])：清仓触发。

        best-effort：组合自历史峰值回撤 ≥ ratio → 清仓。峰值由 runtime 每
        bar 跟踪（handle_bar 末尾更新）。
        """
        self._warn_once(
            "portfolio_max_stoploss",
            "portfolio_max_stoploss 为 best-effort 实现：组合自峰值回撤 "
            "≥ ratio 触发清仓")
        total = self._portfolio_total()
        peak = max(float(getattr(self, "_portfolio_peak", 0.0) or 0.0), total)
        self._portfolio_peak = peak
        if peak > 0 and (peak - total) / peak >= abs(float(ratio)):
            self._liquidate(context, sell_list)

    def portfolio_stopprofit(self, context, ratio, sell_list=None, **kwargs):
        """portfolio_stopprofit(context, 盈利比例, [卖出列表])：止盈清仓。

        best-effort：组合累计收益（总资产 vs 初始资金）≥ +ratio → 清仓。
        """
        self._warn_once(
            "portfolio_stopprofit",
            "portfolio_stopprofit 为 best-effort 实现：总资产相对初始资金"
            "盈利 ≥ ratio 触发清仓")
        total = self._portfolio_total()
        base = self._portfolio_base()
        if base > 0 and total >= base * (1.0 + abs(float(ratio))):
            self._liquidate(context, sell_list)

    def index_stoploss_diefu(self, context, drop_pct, window_days,
                             sell_list=None, index_code="000300.XSHG",
                             **kwargs):
        """index_stoploss_diefu(context, 跌幅%, 回看天数, [卖出列表], 指数)。

        best-effort（语料 (2,1,…,'000300.XSHG')/(2,2,…)）：指数在回看天数
        内跌幅 ≥ drop_pct% → 清仓 sell_list。
        """
        self._warn_once(
            "index_stoploss_diefu",
            "index_stoploss_diefu 为 best-effort 实现：指数 window_days 日内"
            "跌幅 ≥ drop_pct% 触发清仓")
        w = max(1, int(window_days))
        df = self.attribute_history(index_code, w + 1, "1d", ["close"])
        if df is None or len(df) < 2:
            return
        first, last = df["close"].iloc[0], df["close"].iloc[-1]
        try:
            first, last = float(first), float(last)
        except (TypeError, ValueError):
            return
        if first <= 0 or np.isnan(first) or np.isnan(last):
            return
        if last / first - 1.0 <= -abs(float(drop_pct)) / 100.0:
            self._liquidate(context, sell_list)

    def index_stoploss_sicha(self, context, n, sell_list=None,
                             index_code="000300.XSHG", **kwargs):
        """index_stoploss_sicha(context, n, [卖出列表], 指数)：清仓触发。

        best-effort（语料 (context, 60, list, '000300.XSHG')）：指数收盘
        跌破 MA(n)（空头状态）→ 清仓 sell_list。家族「状态」口径一致。
        """
        self._warn_once(
            "index_stoploss_sicha",
            "index_stoploss_sicha 为 best-effort 实现：指数收盘 < MA(n) "
            "（空头状态）触发清仓")
        n = max(1, int(n))
        df = self.attribute_history(index_code, n, "1d", ["close"])
        if df is None or len(df) < n:
            return
        s = pd.to_numeric(df["close"], errors="coerce")
        ma, last = s.mean(), s.iloc[-1]
        if pd.isna(ma) or pd.isna(last):
            return
        if float(last) < float(ma):
            self._liquidate(context, sell_list)

    def situation_filter_xiaoyu_ma(self, security, field, n, **kwargs):
        """situation_filter_xiaoyu_ma(security, 字段, n)：字段 < MA(字段, n)。

        situation_filter_dayu_ma 镜像（小雨=小于）；语料 ('volume', 20)
        缩量判定。
        """
        s = self._history_last_field(security, field, max(1, int(n)))
        if s is None:
            return False
        last = s.iloc[-1]
        ma = s.mean()
        if pd.isna(last) or pd.isna(ma):
            return False
        return bool(float(last) < float(ma))

    def n_day_chg_dayu(self, security, n, chg, **kwargs):
        """n_day_chg_dayu(security, n, 涨跌幅)：n 日涨幅 > chg（比率）。

        语料用法 (5,0.05)/(20,0.1)/(5,0.5) 与「比率（0.05=5%）」读法自洽；
        历史不足/NaN → False。
        """
        n = int(n)
        s = self._history_last_field(security, "close", n + 1)
        if s is None or len(s) < n + 1:
            return False
        base, last = s.iloc[-(n + 1)], s.iloc[-1]
        if pd.isna(base) or pd.isna(last) or float(base) <= 0:
            return False
        return bool(float(last) / float(base) - 1.0 > float(chg))

    def ipo_days_qujian(self, context, security, bounds, **kwargs):
        """ipo_days_qujian(context, security, (下界, 上界))：上市天数区间。

        financial_data_filter_qujian 区间语义镜像（滤次新/超老）；上市天数
        口径同 ipo_days_dayu。
        """
        lo, hi = float(bounds[0]), float(bounds[1])
        listed = self._listed_date(security)
        if listed is None:
            return False
        days = (_to_date(self._context.now) - listed).days
        return bool(lo <= days <= hi)

    def ATR_judge_xiaoyu(self, security, threshold, n=14, **kwargs):
        """ATR_judge_xiaoyu(security, threshold, n)：波动率过滤。

        best-effort：语料仅 (security, 0.5, 14) 一种形态——0.5 按绝对价格/
        百分数/比率量纲皆存疑；采「比率」读法 ATR(n)/close < threshold
        （≈恒真的宽松过滤，作者可能当占位用），首次调用 WARNING 明示。
        TR = max(high-low, |high-prev_close|, |low-prev_close|)，ATR = TR
        的 n 日简单均值。
        """
        self._warn_once(
            "atr_judge",
            "ATR_judge_xiaoyu 为 best-effort 实现：threshold 按 ATR(n)/close "
            "比率口径解读（< threshold 判定）")
        n = max(1, int(n))
        df = self.attribute_history(security, n + 1, "1d",
                                    ["high", "low", "close"])
        if df is None or len(df) < 2:
            return False
        high = pd.to_numeric(df["high"], errors="coerce")
        low = pd.to_numeric(df["low"], errors="coerce")
        close = pd.to_numeric(df["close"], errors="coerce")
        prev_close = close.shift(1)
        tr = pd.concat([(high - low),
                        (high - prev_close).abs(),
                        (low - prev_close).abs()], axis=1).max(axis=1)
        atr = tr.iloc[-n:].mean()
        last_close = close.iloc[-1]
        if pd.isna(atr) or pd.isna(last_close) or float(last_close) <= 0:
            return False
        return bool(float(atr) / float(last_close) < float(threshold))

    def sell_by_amount_or_percent_or_none(self, context, stock,
                                          sell_amount=None, sell_percent=None,
                                          sell_list=None, **kwargs):
        """sell_by_amount_or_percent_or_none(context, stock, 股数, 比例, [列表])。

        best-effort：语料中 amount/percent 几乎恒为 None（38/38 处）→
        「or_none」分支 = 全部卖出（若为「不卖」则向导式卖出逻辑失效，
        不采）。amount>0 卖固定股数；percent>0 卖可卖量之百分之
        （>1 按百分数值、≤1 按小数）；sell_list 提供时仅在册股票执行。
        """
        self._warn_once(
            "sell_by_amount",
            "sell_by_amount_or_percent_or_none 为 best-effort 实现："
            "amount/percent 均空 → 全部卖出；amount 卖固定股数；"
            "percent 卖比例（>1 按百分数）")
        if sell_list is not None:
            try:
                if str(stock) not in {str(s) for s in sell_list}:
                    return
            except TypeError:
                pass
        pos = (getattr(getattr(context, "portfolio", None),
                       "positions", None) or {})
        try:
            p = pos[stock]
        except Exception:  # noqa: BLE001
            return
        closeable = int(getattr(p, "closeable_amount", 0) or 0)
        if closeable <= 0:
            return
        target = 0  # 默认（or_none）：全部卖出
        amount_mode = False
        try:
            if sell_amount not in (None, "") and float(sell_amount) > 0:
                target = closeable - min(int(float(sell_amount)), closeable)
                amount_mode = True
        except (TypeError, ValueError):
            pass
        if not amount_mode:
            try:
                if sell_percent not in (None, "") and float(sell_percent) > 0:
                    pv = float(sell_percent)
                    frac = pv / 100.0 if pv > 1 else pv
                    target = closeable - int(closeable * frac)
            except (TypeError, ValueError):
                pass
        if self._feed is not None:
            self._register_order(self._feed.order_target(str(stock), target))
        else:
            self._register_order(_rqapi.order_to(str(stock), target))

    def MACD_judge_duotou(self, security, fast=12, slow=26, signal=9,
                          **kwargs):
        """MACD_judge_duotou(security, fast, slow, signal)：多头状态。

        best-effort：家族命名冗余先例（MA_judge_jincha ≡ MA_judge_duotou
        同为状态口径）→ 与 MACD_judge_jincha 对齐（DIF > DEA）。
        """
        return self.MACD_judge_jincha(security, fast, slow, signal)

    def n_day_chg_xiaoyu(self, security, n, chg, **kwargs):
        """n_day_chg_xiaoyu(security, n, 涨跌幅)：n 日涨幅 < chg（比率）。

        n_day_chg_dayu 镜像（小雨=小于）；历史不足/NaN → False。
        """
        n = int(n)
        s = self._history_last_field(security, "close", n + 1)
        if s is None or len(s) < n + 1:
            return False
        base, last = s.iloc[-(n + 1)], s.iloc[-1]
        if pd.isna(base) or pd.isna(last) or float(base) <= 0:
            return False
        return bool(float(last) / float(base) - 1.0 < float(chg))

    def BBands_lowerband_judge_dayu(self, security, n=6, _b=5, k=2,
                                    _b2=2, **kwargs):
        """BBands_lowerband_judge_dayu(security, n, _, k, _)：收盘 > 布林下轨。

        best-effort：语料仅 (security, 6, 5, 2, 2) 一种形态、参数含义无从
        考证——取 n=第1参、k=第3参（下轨 = MA(n) - k×样本std(n)），其余忽略；
        首次调用 WARNING 明示解读。
        """
        self._warn_once(
            "bbands",
            "BBands_lowerband_judge_dayu 为 best-effort：下轨=MA(n)-k×std(n)"
            "（n=第1参、k=第3参），收盘>下轨判 True")
        n = max(1, int(n))
        s = self._history_last_field(security, "close", n)
        if s is None or len(s) < n:
            return False
        window = s.iloc[-n:]
        ma, sd = window.mean(), window.std()
        last = s.iloc[-1]
        if pd.isna(ma) or pd.isna(sd) or pd.isna(last):
            return False
        return bool(float(last) > float(ma) - float(k) * float(sd))

    def get_industries(self, industry_type="sw_l1", date=None, **kwargs):
        """聚宽 get_industries('sw_l1', date)：申万一级行业列表。

        返回 DataFrame：index=行业代码、列 industry_name（语料用法
        `.index.tolist()` / iterrows 按行业取成分股）。免费源限制：现行
        2021 修订口径（固定快照），date 忽略（WARNING）。
        """
        if str(industry_type).strip().lower() not in ("sw_l1", "sw_l", "l1"):
            raise NotImplementedError(
                f"get_industries 仅支持 'sw_l1'（收到 {industry_type!r}）")
        if date is not None:
            self._warn_once(
                "industries_snapshot",
                "get_industries: 免费源仅现行 2021 修订行业口径，date 参数"
                "被忽略（历史回测存在幸存者偏差）")
        return pd.DataFrame(
            {"industry_name": [n for _, n in _SW_L1_INDUSTRIES]},
            index=[c for c, _ in _SW_L1_INDUSTRIES])

    def get_sort_dataframe(self, security_list, column, spec=("desc", 1),
                           **kwargs):
        """get_sort_dataframe(股票列表, 查询字段, (方向, 权重)) → 因子秩列。

        best-effort（向导模板因子排序，语料 input_dict={indicator.roa:
        ('desc',1)}）：返回各股票字段值的秩（pd.Series，index=股票代码）——
        'desc' → 值大秩号大（多因子 score 求和后降序 = 优者在前），'asc'
        反之；权重为乘数；无数据股票秩 0（降序沉底）。字段值来自本地基本
        面缓存（与 get_fundamentals 同口径）。首次调用 WARNING。
        """
        self._warn_once(
            "sort_dataframe",
            "get_sort_dataframe 为 best-effort：因子值→秩列"
            "（desc=值大秩号大），spec 权重为乘数")
        order = str((spec or ("desc",))[0]).lower()
        weight = 1.0
        try:
            weight = float(spec[1]) if len(spec) > 1 else 1.0
        except (TypeError, ValueError, IndexError):
            pass
        codes = [str(s) for s in (security_list or [])]
        if not codes:
            return pd.Series(dtype="float64")
        name = self._fund_col_or_raise(getattr(column, "name", column))
        day_str = _to_datetime_str(_to_date(self._context.now))[:10]
        df = self._fund_frame(day_str, {jd_plain(c) for c in codes})
        if df is None or df.empty or name not in df.columns:
            return pd.Series(0.0, index=codes)
        vals = pd.to_numeric(
            df.set_index(df["code"].map(jd_jqcode))[name], errors="coerce")
        # 'desc' → 值大秩号大（score 降序 = 优者在前）→ pandas rank 升序编号
        ranked = vals.reindex(codes).rank(ascending=(order == "desc"))
        return ranked.fillna(0.0) * weight

    def get_valuation(self, security, start_date=None, end_date=None,
                      fields=None, **kwargs):
        """聚宽 get_valuation(security, start_date, end_date, fields)。

        返回 DataFrame（RangeIndex=交易日序、列=请求字段——语料用法
        `df['market_cap'][0]` 位置取首行，故不用日期索引）；免费数据口径
        与 get_fundamentals valuation 字段一致（_attach_valuation：
        market_cap 万元、turnover_ratio 成交量近似）。
        """
        day_now = _to_date(self._context.now)
        end = _to_date(end_date) if end_date is not None else day_now
        start = _to_date(start_date) if start_date is not None else end
        dates = self._trading_days_between(start, min(end, day_now))
        requested = ([fields] if isinstance(fields, str)
                     else [str(f) for f in (fields or ["market_cap"])])
        if not dates:
            return pd.DataFrame(columns=requested)
        code_plain = jd_plain(security)
        rows = []
        for d in dates:
            day_str = _to_datetime_str(d)
            try:
                df = self._fund_frame(day_str, {code_plain})
            except Exception:  # noqa: BLE001
                df = None
            if df is None or df.empty:
                rows.append({c: np.nan for c in requested})
                continue
            if any(c not in df.columns for c in requested):
                try:
                    df = self._attach_valuation(df, day_str)
                except Exception:  # noqa: BLE001
                    pass
            row = {}
            for c in requested:
                row[c] = (pd.to_numeric(df[c], errors="coerce").iloc[0]
                          if c in df.columns else np.nan)
            rows.append(row)
        return pd.DataFrame(rows, columns=requested)

    def _make_cdl_judge(self, cdl_name):
        """CDL<形态>_judge(股票)：talib K线形态判定（末根 bar 信号>0）。

        best-effort：kuanke.wizard 社区库包装 talib 形态函数；本地直接委托
        talib（venv 已装）。停牌 NaN 行剔除后计算；talib 无此形态 → 明确报错。
        """
        runtime = self

        def _judge(security, *args, **kwargs):
            import talib as _talib
            fn = getattr(_talib, cdl_name, None)
            if fn is None:
                raise NotImplementedError(
                    f"{cdl_name}_judge: talib 无此形态函数 {cdl_name}")
            df = runtime.attribute_history(security, 10, "1d",
                                           ["open", "high", "low", "close"])
            if df is None or len(df) < 3:
                return False
            d = df[["open", "high", "low", "close"]].apply(
                pd.to_numeric, errors="coerce").dropna()
            if len(d) < 3:
                return False
            res = fn(d["open"].values, d["high"].values,
                     d["low"].values, d["close"].values)
            return bool(np.asarray(res)[-1] > 0)

        return _judge

    def get_circulating_market_cap(self, context_or_stock, stock=None,
                                   **kwargs):
        """get_circulating_market_cap(股票[, context]) → 流通市值。

        兼容两种调用形态（语料 (context, s) 与 (stock)）；数据源 = 本地
        基本面缓存（最近已披露期）× 当日收盘价近似（与 get_fundamentals
        valuation.circulating_market_cap 同口径）。无数据 → None。
        """
        target = stock if stock is not None else context_or_stock
        if target is None:
            return None
        day_str = _to_datetime_str(_to_date(self._context.now))[:10]
        try:
            df = self._fund_frame(day_str, {jd_plain(target)})
            if df is None or df.empty:
                return None
            col = "circulating_market_cap"
            if col not in df.columns:
                df = self._attach_valuation(df, day_str)
            if col not in df.columns:
                return None
            v = pd.to_numeric(df[col], errors="coerce").iloc[0]
            return None if pd.isna(v) else float(v)
        except Exception:  # noqa: BLE001
            return None

    def get_sz50_stocks(self, date=None, **kwargs):
        return self.get_index_stocks("000016", date=date)

    def get_hs300_stocks(self, date=None, **kwargs):
        return self.get_index_stocks("000300", date=date)

    def get_csi500_stocks(self, date=None, **kwargs):
        return self.get_index_stocks("000905", date=date)

    def get_industry(self, security=None, date=None, **kwargs):
        from app.batch import jq_local_data as jd
        cache = getattr(self, "_industry_cache", None)
        if cache is None:
            conn = jd._connect()
            try:
                jd.ensure_industry(conn)
                rows = conn.execute(
                    "SELECT code, name, industry_name FROM industry").fetchall()
            finally:
                conn.close()
            cache = self._industry_cache = {
                r[0]: {"industry_code": r[2], "industry_name": r[2],
                       "name": r[1]} for r in rows}
        if security is None:
            return {jd_jqcode(c): v for c, v in cache.items()} \
                if cache else {}
        if isinstance(security, (list, tuple)):
            return {jd_jqcode(s): cache.get(jd_plain(s),
                                            {"industry_code": "",
                                             "industry_name": ""})
                    for s in security}
        return cache.get(jd_plain(security),
                         {"industry_code": "", "industry_name": ""})

    def _unsupported(self, name):
        def _raise(*args, **kwargs):
            raise NotImplementedError(f"{name}: {_UNSUPPORTED_APIS.get(name, '本地 bundle 不支持')}")
        return _raise

    # ---- 生命周期驱动 ----

    def build_namespace(self):
        """构造 jqdata 假模块 + 策略 exec 命名空间。"""
        jqdata = types.ModuleType("jqdata")
        jqdata.__doc__ = "聚宽 API 兼容层（批量回测 shim）"

        def _passthrough(name):
            """rqalpha.api 直通；缺失时延迟报错（不炸命名空间构建）。"""
            fn = getattr(_rqapi, name, None)
            if fn is not None:
                return fn

            def _missing(*args, **kwargs):
                raise NotImplementedError(
                    f"{name}() 在 rqalpha.api 中不存在，兼容层未映射")
            return _missing

        def _order_target(security, amount, *args, **kwargs):
            """聚宽 order_target（目标股数）→ rqalpha order_to。"""
            if _nan_amount_guard("order_target", (security, amount), {}):
                self._warn_once(
                    "order_nan:order_target",
                    "order_target 收到 NaN/inf 目标股数——已跳过该笔委托"
                    "（上游数据异常）")
                return None
            if self._feed is not None:
                # feed 模式：委托 RunnerFeed → SimSession.order_target
                # （撮合价由 session price_resolver 给出，T4）；NaN 守卫在前
                return _wrap_order_result(
                    self._feed.order_target(str(security), int(amount)))
            return _wrap_order_result(_rqapi.order_to(str(security), int(amount)))

        def _wrap_order_result(result):
            """rqalpha 下单返回值 → 聚宽风格（None / Order / [Order] 适配）。

            同时登记到 runtime._orders，供聚宽 get_orders()/get_order() 取当日委托。
            """
            if result is None:
                return None
            adapters = ([_OrderAdapter(o) for o in result]
                        if isinstance(result, (list, tuple))
                        else [_OrderAdapter(result)])
            for ad in adapters:
                oid = getattr(ad, "order_id", None)
                self._orders[str(oid) if oid is not None else id(ad)] = ad
            return adapters if isinstance(result, (list, tuple)) else adapters[0]

        def _order_fn(name):
            fn = getattr(_rqapi, name, None)
            if fn is None:
                def _missing(*args, **kwargs):
                    raise NotImplementedError(f"{name}() 在 rqalpha.api 中不存在")
                return _missing

            def wrapper(*args, **kwargs):
                if _nan_amount_guard(name, args, kwargs):
                    self._warn_once(
                        f"order_nan:{name}",
                        "%s 收到 NaN/inf 金额——已跳过该笔委托（上游数据异常："
                        "停牌 NaN 填充/无效 alpha 进入仓位计算）", name)
                    return None
                if self._feed is not None:
                    # feed 模式：订单委托 RunnerFeed → SimSession.order_*
                    # （撮合价由 session price_resolver 给出，T4）；拒单
                    # session 已记 broker.rejections，返回 None
                    return _wrap_order_result(
                        self._feed_order(name, args, kwargs))
                return _wrap_order_result(fn(*args, **kwargs))
            return wrapper

        # 聚宽 `from jqdata import *` 同时导出 numpy 命名空间
        # （裸调用 mean/isnan/sqrt 等在语料中约 76 处；np 别名亦为聚宽惯例）
        numpy_names = [n for n in getattr(np, "__all__", [])
                       if not n.startswith("_")]
        for name in numpy_names:
            try:
                setattr(jqdata, name, getattr(np, name))
            except AttributeError:
                pass
        numpy_names.append("np")
        jqdata.np = np
        # 语料中亦有裸用 pd./datetime./math./timedelta 的策略
        # （依赖聚宽 jqdata 命名空间惯例）
        jqdata.pd = pd
        numpy_names.append("pd")
        import datetime as _datetime_module
        jqdata.datetime = _datetime_module
        numpy_names.append("datetime")
        jqdata.math = _math_module
        numpy_names.append("math")
        jqdata.timedelta = timedelta
        numpy_names.append("timedelta")
        jqdata.date = _date
        numpy_names.append("date")

        # urllib2 兼容桩（Python2 风格 import 的老旧策略，urlopen 语义一致）
        if "urllib2" not in sys.modules:
            import urllib.error as _urlerr
            import urllib.request as _urlreq
            urllib2_stub = types.ModuleType("urllib2")
            urllib2_stub.urlopen = _urlreq.urlopen
            urllib2_stub.Request = _urlreq.Request
            urllib2_stub.URLError = _urlerr.URLError
            urllib2_stub.HTTPError = _urlerr.HTTPError
            sys.modules["urllib2"] = urllib2_stub

        # pandas 2.x 严格比较补丁：`DatetimeIndex/Series <op> datetime.date`
        # 在聚宽所依赖的旧版 pandas 上合法，2.x 抛
        # "Invalid comparison between dtype=datetime64[ns] and date"。
        # 仅在回测子进程内 monkeypatch（date → Timestamp 后重试原比较）。
        try:
            import datetime as _dt_mod
            import pandas.core.arrays.datetimelike as _dtm_mod

            def _cmp_with_date(left, other, op):
                if (isinstance(other, _dt_mod.date)
                        and not isinstance(other, _dt_mod.datetime)):
                    try:
                        return op(left, pd.Timestamp(other))
                    except Exception:
                        pass
                from pandas.core.ops.invalid import invalid_comparison as _orig
                return _orig(left, other, op)

            _dtm_mod.invalid_comparison = _cmp_with_date
        except Exception:
            pass

        # 旧版 pandas API 垫片（rolling_mean 等在 pandas 2.x 已移除；
        # 仅在回测子进程内 monkeypatch，不影响平台进程）。
        # 类方法与模块级函数双挂载（语料中存在 pd.rolling_mean(df, w) 调用）。
        for _old_name, _agg in (("rolling_mean", "mean"), ("rolling_max", "max"),
                                ("rolling_min", "min"), ("rolling_std", "std")):
            if not hasattr(pd.DataFrame, _old_name):
                def _make_rolling(_old=_old_name, _agg=_agg):
                    def _rolling(self, window, **kwargs):
                        roll_kwargs = {k: v for k, v in kwargs.items()
                                       if k in ("min_periods", "center",
                                                "win_type", "axis")}
                        return getattr(self.rolling(window, **roll_kwargs), _agg)()
                    return _rolling
                _fn = _make_rolling()
                setattr(pd.DataFrame, _old_name, _fn)
                if not hasattr(pd, _old_name):
                    setattr(pd, _old_name, _fn)

        # JQ 专业数据模块桩（finance/option/bond/macro/econ）：
        # `from jqdata import finance` 不炸 ImportError，属性使用时给明确错误
        def _make_module_getattr(mod_name):
            def _mod_getattr(attr):
                raise NotImplementedError(
                    f"jqdata.{mod_name}.{attr}: 专业数据模块需要 rqdatac"
                    "（本地 bundle 不支持）")
            return _mod_getattr

        for mod_name in ("finance", "option", "bond", "econ"):
            stub_mod = types.ModuleType(f"jqdata.{mod_name}")
            stub_mod.__getattr__ = _make_module_getattr(mod_name)
            setattr(jqdata, mod_name, stub_mod)
            sys.modules.setdefault(f"jqdata.{mod_name}", stub_mod)

        # macro：本地月度宏观表（_JQ_MACRO_TABLES），其余属性显式报错
        class _MacroModule(types.ModuleType):
            def __getattr__(self, attr):
                if attr.startswith("__"):
                    raise AttributeError(attr)
                raise NotImplementedError(
                    f"jqdata.macro.{attr}: 本地免费数据无对应宏观表"
                    f"（支持: {'/'.join(sorted(_JQ_MACRO_TABLES))}）")

        macro_mod = _MacroModule("jqdata.macro")
        macro_mod.run_query = self.macro_run_query
        for _macro_table in _JQ_MACRO_TABLES:
            setattr(macro_mod, _macro_table, _JQTable(_macro_table))
        setattr(jqdata, "macro", macro_mod)
        sys.modules["jqdata.macro"] = macro_mod

        exports = {
            # 对象
            "g": self.g,
            "log": self.log,
            "macro": macro_mod,
            "OrderCost": OrderCost,
            "MarketOrderStyle": MarketOrderStyle,
            "LimitOrderStyle": LimitOrderStyle,
            "OrderStatus": OrderStatus,
            "FixedSlippage": FixedSlippage,
            "PriceRelatedSlippage": PriceRelatedSlippage,
            "VolMatchSlippage": VolMatchSlippage,
            "PerTrade": PerTrade,
            "SubPortfolioConfig": SubPortfolioConfig,
            # 配置/调度
            "set_benchmark": self.set_benchmark,
            "set_option": self.set_option,
            "set_order_cost": self.set_order_cost,
            "set_slippage": self.set_slippage,
            "set_universe": self.set_universe,
            "set_subportfolios": self.set_subportfolios,
            "set_commission": self.set_commission,
            "run_daily": self.run_daily,
            "unschedule_all": self.unschedule_all,
            "run_weekly": self.run_weekly,
            "run_monthly": self.run_monthly,
            "run_monthly_trade_days": self.run_monthly_trade_days,
            # 数据
            "attribute_history": self.attribute_history,
            "get_bars": self.get_bars,
            "get_price": self.get_price,
            "get_current_data": self.get_current_data,
            "get_trade_days": self.get_trade_days,
            "inout_cash": _inout_cash_fn,
            # kuanke.wizard 家族社区助手：见下方 _KUANKE_EXPORTS 循环注入
            "is_open": self.is_open,
            "is_trading_day": self.is_trading_day,
            "get_stock_status": self.get_stock_status,
            "get_all_securities": self.get_all_securities,
            "get_security_info": self.get_security_info,
            "normalize_code": self.normalize_code,
            "get_extras": self.get_extras,
            "history": self.history,
            "record": self.record,
            "send_message": self.send_message,
            "get_all_trade_days": self.get_all_trade_days,
            "enable_profile": self.enable_profile,
            "get_trades": self.get_trades,
            "read_file": self.read_file,
            "write_file": self.write_file,
            "set_redeem_latency": self.set_redeem_latency,
            "subscribe": self.subscribe,
            "marginsec_open": self.marginsec_open,
            "marginsec_close": self.marginsec_close,
            "purchase": self.purchase,
            "redeem": self.redeem,
            "query": self.query,
            "get_fundamentals": self.get_fundamentals,
            "get_fundamentals_continuously": self.get_fundamentals_continuously,
            "get_index_stocks": self.get_index_stocks,
            "get_sz50_stocks": self.get_sz50_stocks,
            "get_hs300_stocks": self.get_hs300_stocks,
            "get_csi500_stocks": self.get_csi500_stocks,
            "get_industry": self.get_industry,
            # 基本面表对象（query(valuation.code, ...) 用）
            "valuation": valuation,
            "indicator": indicator,
            "income": income,
            "balance": balance,
            "cash_flow": cash_flow,
            # 交易（rqalpha 直通 + Order 适配；order_target 用 order_to 映射；
            # 聚宽 order(id, ±amount) ≈ rqalpha order_shares 的带符号数量）
            "order": _order_fn("order_shares"),
            "order_shares": _order_fn("order_shares"),
            "order_value": _order_fn("order_value"),
            "get_orders": self.get_orders,
            "get_order": self.get_order,
            "order_percent": _order_fn("order_percent"),
            "order_target": _order_target,
            "order_target_value": _order_fn("order_target_value"),
            "order_target_percent": _order_fn("order_target_percent"),
            "order_to": _order_fn("order_to"),
            "order_lots": _order_fn("order_lots"),
            "get_position": _passthrough("get_position"),
            "get_positions": _passthrough("get_positions"),
            "get_open_orders": _passthrough("get_open_orders"),
            "cancel_order": _passthrough("cancel_order"),
            "update_universe": self.update_universe,
        }
        # kuanke.wizard 家族社区助手（裸名导出；语义见各方法 docstring）
        for _name in _KUANKE_EXPORTS:
            exports[_name] = getattr(self, _name)
        for name, value in exports.items():
            setattr(jqdata, name, value)
        # 无本地实现的社区助手：裸名导出显式报错桩（优于 NameError）
        for _un in _KUANKE_UNAVAILABLE:
            exports[_un] = _kuanke_unavailable(_un)
            setattr(jqdata, _un, exports[_un])
        # 无本地数据源的 API（tick/资金流/概念板块）：显式报错桩
        # （必须同时 setattr 到模块——`from jqdata import *` 对 __all__
        # 逐名 getattr，缺属性直接 AttributeError）
        for _name, _reason in _UNAVAILABLE_APIS.items():
            exports[_name] = _unavailable_api(_name, _reason)
            setattr(jqdata, _name, exports[_name])
        # kuanke.wizard K线形态判定家族：talib 委托（语料普查出的变体名）
        for _cdl in ("CDL2CROWS", "CDL3BLACKCROWS", "CDLDARKCLOUDCOVER"):
            exports[f"{_cdl}_judge"] = self._make_cdl_judge(_cdl)
            setattr(jqdata, f"{_cdl}_judge", exports[f"{_cdl}_judge"])

        jqdata.__all__ = list(exports.keys()) + numpy_names

        # jqlib 桩：import 不报错，调用/属性访问给明确错误
        jqlib = types.ModuleType("jqlib")
        jqlib.__path__ = []
        ta = types.ModuleType("jqlib.technical_analysis")

        def _ta_missing(name):
            raise NotImplementedError(
                f"jqlib.technical_analysis.{name} 未提供（v1 不支持 Alpha191 因子库；"
                "该策略应在批量清单中被分类为 unsupported）")

        ta.__getattr__ = _ta_missing  # type: ignore[attr-defined]
        ta.__all__ = []
        jqlib.technical_analysis = ta

        sys.modules.setdefault("jqdata", jqdata)
        sys.modules.setdefault("jqlib", jqlib)
        sys.modules.setdefault("jqlib.technical_analysis", ta)
        # 若真实 jqdata 已存在（不应发生）以 shim 为准
        sys.modules["jqdata"] = jqdata

        # kuanke.user_space_api 助手函数注入 runtime 绑定实现
        # （import * 扫 __dict__、显式 import 走属性，两条路径都覆盖）
        us_mod = sys.modules.get("kuanke.user_space_api")
        if us_mod is not None:
            for _helper in _KUANKE_EXPORTS:
                setattr(us_mod, _helper, getattr(self, _helper))

        ns = dict(exports)  # 预置：策略未 import 也能用到常用名
        # numpy 裸函数名预置；np/pd/datetime/math/timedelta/date/time 是别名
        # 模块——曾误用 getattr(np, name, None) 把它们置成 None 毒化命名空间
        # （语料大量策略不写 import datetime 直接用 datetime.datetime(...)）
        import time as _time_mod
        _alias_mods = {"np": np, "pd": pd, "datetime": _datetime_module,
                       "math": _math_module, "timedelta": timedelta,
                       "date": _date, "time": _time_mod}
        for name in numpy_names:
            if name in _alias_mods:
                ns.setdefault(name, _alias_mods[name])
            elif hasattr(np, name):
                ns.setdefault(name, getattr(np, name))
        for _pre, _mod in _alias_mods.items():
            ns.setdefault(_pre, _mod)
        return jqdata, ns

    def exec_strategy(self):
        _install_pandas_legacy()
        _install_compat_modules(self.source_text)
        jqdata, ns = self.build_namespace()
        fixed, py2_changed = _fix_py2_dict_calls(strip_preamble(
            self.source_text))
        if py2_changed:
            self.log.warning(
                "py2 遗留调用已转换：dict.iteritems()→items() / "
                "has_key(k)→(k in dict)（交易逻辑不变）")
        code = compile(fixed, self.source_name, "exec")
        exec(code, ns)
        self._ns = ns
        return ns

    def init(self, context):
        self._context = context
        self._wrapped_context = JQContextProxy(self, context)
        self._current_data = None
        self._day_key = None
        # 注意：不在此处调用用户的 initialize()——rqalpha 的 init 阶段禁止
        # history_bars 等数据 API，而大量聚宽策略在 initialize 里做数据准备。
        # 延迟到首个 handle_bar 开始时执行（_ensure_initialized），日线模式下
        # 语义等价：initialize 仍在所有调度函数/handle_data 之前、且在
        # before_trading_start 之前运行。

    def _ensure_initialized(self):
        """首个 bar 相位时执行用户 initialize()（幂等）。"""
        if self._initialized:
            return
        self._initialized = True
        ns = self._ns
        initialize = ns.get("initialize")
        if callable(initialize):
            initialize(self._wrapped_context)
        else:
            self.log.warn("策略未定义 initialize()，跳过初始化")
        # 聚宽 after_code_changed 钩子：回测启动时（代码变更后）执行一次，
        # 部分策略把 g 的初始化写在这里（缺失会导致 g.xxx 恒为 None）
        after_changed = ns.get("after_code_changed")
        if callable(after_changed):
            after_changed(self._wrapped_context)
        # 调度按时间排序（every_bar 最先）——run_daily 等注册发生在 initialize 内
        self._schedules.sort(key=lambda s: s.sort_key)

    def _stamp_positions(self, raw_positions, now):
        """init_time/transact_time 盖章：新建仓记建仓时刻；数量变动更新
        成交时刻（transact_time）；清仓移除（重新建仓重盖章）。"""
        times = self._pos_init_times
        alive = set()
        qty_snap = {}
        for obid, pos in (raw_positions or {}).items():
            key = str(obid)
            try:
                qty = int(getattr(pos, "quantity", 0) or 0)
            except (TypeError, ValueError):
                qty = 0
            qty_snap[key] = qty
            if qty > 0:
                alive.add(key)
                times.setdefault(key, now)
                prev = self._pos_qty_snapshot.get(key)
                if prev is None or prev != qty:
                    self._pos_last_trade[key] = now
            else:
                times.pop(key, None)
                self._pos_last_trade.pop(key, None)
        for key in [k for k in times if k not in alive]:
            times.pop(key, None)
        for key in [k for k in self._pos_last_trade if k not in alive]:
            self._pos_last_trade.pop(key, None)
        self._pos_qty_snapshot = qty_snap

    def handle_bar(self, context, bar_dict):
        self._context = context
        self._bar_dict = bar_dict
        self._ensure_initialized()
        ns = self._ns
        now = context.now
        day_key = _to_date(now)
        new_day = self._day_key != day_key
        self._day_key = day_key
        self._current_data = None if new_day else self._current_data
        if new_day:
            # 聚宽 get_orders 语义：仅当日委托
            self._orders = {}

        wrapped = self._wrapped_context or JQContextProxy(self, context)
        self._wrapped_context = wrapped

        # 异常传播（与聚宽一致：调度/hook 抛错则回测失败）——
        # 批量筛选场景下"静默零成交的假成功"比显式失败更有害
        if new_day:
            before = ns.get("before_trading_start")
            if callable(before):
                before(wrapped)

        for sched in self._schedules:
            if not sched.matches(now, self):
                continue
            # 虚拟时间：调度函数呈现其注册时刻（聚宽分钟回测里 run_daily(fn,'9:30')
            # 在 9:30 触发；日线近似下策略内部的 hour/minute 闸门需要它才能放行）
            if sched.sort_key < 0 or "'every_bar'" in (sched.description or ""):
                hour, minute = 9, 31  # every_bar → 首个可交易分钟
            else:
                hour, minute = divmod(sched.sort_key, 60)
            self._virtual_now = now.replace(hour=hour, minute=minute,
                                            second=0, microsecond=0)
            try:
                sched.func(wrapped)
            finally:
                self._virtual_now = None

        handle_data = ns.get("handle_data")
        if callable(handle_data):
            handle_data(wrapped, JQBarDict(bar_dict))

        if new_day:
            after = ns.get("after_trading_end")
            if callable(after):
                after(wrapped)
            # 计划 C T2：日终持仓快照——全部下单与 after_trading_end 均已
            # 执行，此处的持仓即当日收盘终态（日线模式每次 handle_bar =
            # 一整天，new_day 守卫与 after_trading_end 同为每日一发）；
            # 前置不变量：批跑 config 恒 frequency: 1d（wrapper_gen.
            # generate_config 唯一生成源），handle_bar 恰每日一根——若未来
            # 引入分钟频，本快照须迁移到日收盘专用相位；
            # 快照失败仅告警不中断（宁缺持仓，不可丢整个 run 的结果）
            try:
                self._snapshot_positions(now)
            except Exception as exc:  # noqa: BLE001
                self._warn_once("position_snapshot_fail",
                                "日终持仓快照失败（不影响回测继续）: %r", exc)

        # init_time 盖章（新建仓记当前 bar 时刻；清仓移除）——策略侧
        # position.init_time 读取发生在其后各 bar，盖章均已就位
        try:
            self._stamp_positions(
                getattr(context.portfolio, "positions", None) or {}, now)
        except Exception:  # noqa: BLE001
            pass
        # portfolio_max_stoploss 峰值跟踪
        try:
            total = self._portfolio_total()
            if total > self._portfolio_peak:
                self._portfolio_peak = total
        except Exception:  # noqa: BLE001
            pass

    # ---- 计划 C T2：日终持仓快照（batch 日线路径） ----

    def _snapshot_positions(self, now_dt):
        """当日收盘持仓入表：有仓位的标的逐行追加到 _position_rows。

        行 schema 对齐 paper 侧 paper_positions_daily（计划 C T1）：
        {date, security, market_value, weight}。
        - weight = market_value / 组合总值（现金不进表、计入分母）；
        - quantity ≤ 0 不算持仓（rqalpha 清仓后的零数量残留条目不进表）；
        - 总值 ≤ 0 → weight 全 0（与 T1 写入口径一致）；
        - market_value 缺失回退「当日 bar 收盘 → 成本价」（与
          JQPortfolioProxy.positions_value 同款回退链）；
        - 当日无持仓 → 不写行（对齐 T1「无持仓日不写行」——「稠密」指
          每个持仓日都有行，含当日零委托的纯持有日）。
        """
        real = getattr(self._context, "portfolio", None)
        positions = getattr(real, "positions", None) or {}
        total = self._portfolio_total()
        day = _to_datetime_str(now_dt)
        bar_dict = self._bar_dict
        rows = []
        for obid, pos in positions.items():
            try:
                qty = float(getattr(pos, "quantity", 0) or 0)
            except (TypeError, ValueError):
                qty = 0.0
            if qty <= 0:
                continue
            mv = getattr(pos, "market_value", None)
            if mv is None:
                price = None
                if bar_dict is not None:
                    try:
                        price = bar_dict[obid].close
                    except Exception:  # noqa: BLE001
                        price = None
                if price is None:
                    price = getattr(pos, "avg_price", 0.0) or 0.0
                mv = qty * float(price or 0.0)
            try:
                mv = float(mv)
            except (TypeError, ValueError):
                mv = 0.0
            rows.append({"date": day, "security": str(obid),
                         "market_value": mv,
                         "weight": (mv / total) if total > 0 else 0.0})
        self._position_rows.extend(rows)

    def position_rows(self) -> list[dict]:
        """日终持仓快照行（逐行浅拷贝，调用方不得改内部状态）。

        [{date, security, market_value, weight}, ...]；无持仓 = 空列表。
        """
        return [dict(row) for row in self._position_rows]

    # ---- 计划 B：盘中生命周期入口（feed 模式专用；无 feed 调用即抛错） ----

    def _require_feed(self):
        if self._feed is None:
            raise AttributeError("盘中入口需要 attach_feed（runner 注入）")

    def run_before_trading_start(self, now_dt):
        """盘中 09:15：initialize（幂等，含 after_code_changed）+ before_trading_start。

        对齐日线环语义（4731-4766）：_ensure_initialized 在前、before 在后。
        """
        self._require_feed()
        self._virtual_now = now_dt
        try:
            self._ensure_initialized()
            before = self._ns.get("before_trading_start")
            if callable(before):
                before(self._wrapped_context)
        finally:
            self._virtual_now = None

    def run_minute(self, now_dt, bar_dict):
        """盘中单分钟心跳：handle_data 每分钟触发（聚宽分钟回测语义）。

        context.now 经 _FeedRawContext.now = feed.now()（runner 已把 feed
        当前分钟对齐到 now_dt）；bar_dict 值 BarShim 契约（_JQBar 包装）。
        """
        self._require_feed()
        # 与日线环 handle_bar 同款登记当前 bar_dict——JQFeedCurrentData.keys()
        # 与 JQPortfolioProxy.positions_value 均消费 _runtime._bar_dict
        self._bar_dict = bar_dict
        handle_data = self._ns.get("handle_data")
        if callable(handle_data):
            handle_data(self._wrapped_context, JQBarDict(bar_dict))

    def run_after_trading_end(self, now_dt):
        self._require_feed()
        after = self._ns.get("after_trading_end")
        if callable(after):
            after(self._wrapped_context)

    def dispatch_schedules_at(self, now_dt):
        """触发「注册时刻 == 当前分钟」的调度，返回触发 description 清单。

        - daily：sort_key == now.hour*60+min（run_daily 1870-1874 同款
          _parse_time_str 口径）且 matches() 恒真；
        - weekly/monthly：sort_key 到点 + matches()（_fired_months 去重、
          _matches_trade_day_n 经 runtime._trading_dates feed 分支）；
        - every_bar（sort_key<0 或 description 含 'every_bar'，日线环
          4755-4758 同款判定）：每分钟触发；
        - 虚拟时间：触发时 _virtual_now = now_dt.replace(注册时分)（日线环
          4759-4761 同款），finally 复位；
        - 幂等守卫：同一 (date, hour*60+min) 重复调用返回 []（runner 分钟级
          驱动可能同分钟重入）。
        当日跨调度去重（崩溃恢复 at-most-once）由 runner 的
        paper_fired_schedules 负责——本方法只判「到点」。
        """
        self._require_feed()
        key = (now_dt.year, now_dt.month, now_dt.day,
               now_dt.hour * 60 + now_dt.minute)
        if self._last_dispatch_key == key:
            return []
        self._last_dispatch_key = key
        fired = []
        for sched in self._schedules:
            every_bar = (sched.sort_key is not None and sched.sort_key < 0) \
                or "'every_bar'" in (sched.description or "")
            if not every_bar and sched.sort_key != key[3]:
                continue
            if not every_bar and not sched.matches(now_dt, self):
                continue
            if every_bar:
                self._virtual_now = now_dt
            else:
                hour, minute = divmod(sched.sort_key, 60)
                self._virtual_now = now_dt.replace(hour=hour, minute=minute,
                                                   second=0, microsecond=0)
            try:
                sched.func(self._wrapped_context)
                fired.append(sched.description)
            finally:
                self._virtual_now = None
        return fired

    def schedule_entries(self):
        """全量注册调度 [{'key','sort_key','description'}]——runner 去重键来源。

        key = description（含函数名+注册时刻；同一函数同时刻重复注册会并
        键——分钟级去重下仍 at-most-once 一次派发，与聚宽重复注册语义偏差
        记入运行日志 WARNING，**现场确认**语料是否存在该写法）。
        """
        return [{"key": s.description, "sort_key": s.sort_key,
                 "description": s.description} for s in self._schedules]


# ---------------------------------------------------------------------------
# 入口
# ---------------------------------------------------------------------------

def _install_pandas_legacy():
    """补齐聚宽老 pandas 环境（≈0.19）遗留 API。

    仅在真正执行策略源码时调用（rqalpha 子进程内）——jq_compat 也会被
    服务进程 import（is_jq_strategy_code 等），模块级打补丁会污染服务端。
    """
    if getattr(pd.DataFrame, "_jq_legacy_installed", False):
        return
    pd.DataFrame._jq_legacy_installed = True

    # pd.Panel（pandas 2.x 已移除；老聚宽模板家族依赖）：注入明确报错构造器
    # ——策略拿到可解释的 NotImplementedError，而非 AttributeError。完整
    # Panel shim（.loc/.iloc 3D 语义 + concat/transpose 包装）轴序错一位即
    # 静默错结果，暂不实现（见修复方案报告）。
    if not hasattr(pd, "Panel"):
        class _PanelRemoved:
            def __init__(self, *args, **kwargs):
                raise NotImplementedError(
                    "pd.Panel: 老 pandas 3D 面板 API（pandas 2.x 已移除；"
                    "老聚宽策略模板依赖），本地兼容层暂未提供 Panel shim")
        pd.Panel = _PanelRemoved

    if not hasattr(pd.DataFrame, "sort"):
        pd.DataFrame.sort = pd.DataFrame.sort_values
    if not hasattr(pd.Series, "sort"):
        pd.Series.sort = pd.Series.sort_values
    if not hasattr(pd.Series, "iteritems"):
        pd.Series.iteritems = pd.Series.items
    if not hasattr(pd.DataFrame, "iteritems"):
        def _df_iteritems(self):
            return iter((col, self[col]) for col in self.columns)
        pd.DataFrame.iteritems = _df_iteritems
    if not hasattr(pd.DataFrame, "append"):
        def _df_append(self, to_append, ignore_index=False,
                       verify_integrity=False):
            items = to_append if isinstance(to_append, (list, tuple)) \
                else [to_append]
            frames = [self]
            for it in items:
                if it is None:
                    continue
                if isinstance(it, dict):
                    # 老语义：dict 作为一行，要求 ignore_index=True
                    if not ignore_index:
                        raise ValueError(
                            "When appending a dict, ignore_index must be True")
                    it = pd.Series(it)
                if isinstance(it, pd.Series) and ignore_index:
                    it = it.to_frame().T
                frames.append(it)
            out = pd.concat(frames, ignore_index=ignore_index)
            # 老 pandas 对空帧 append 会推断 dtype；不推断则全数值 object 列
            # 让下游 .values.round() 等炸 ufunc（int/float 才转，混合内容不动）
            for col in out.columns:
                if out[col].dtype != object:
                    continue
                sample = out[col].dropna()
                if not len(sample):
                    continue
                if all(isinstance(v, (int, float)) and not isinstance(v, bool)
                       or isinstance(v, (np.integer, np.floating))
                       for v in sample.tolist()):
                    out[col] = pd.to_numeric(out[col], errors="coerce")
            return out
        pd.DataFrame.append = _df_append
    if not hasattr(pd.Series, "append"):
        def _s_append(self, to_append, ignore_index=False,
                      verify_integrity=False):
            others = to_append if isinstance(to_append, (list, tuple)) \
                else [to_append]
            others = [o for o in others if o is not None]
            if not others:
                return self
            return pd.concat([self] + others)
        pd.Series.append = _s_append

    if not hasattr(pd.DataFrame, "ix"):
        class _JQLegacyIx:
            """老 .ix 语义：先按标签，找不到再按位置。"""

            def __init__(self, obj):
                self._obj = obj

            def __getitem__(self, key):
                try:
                    return self._obj.loc[key]
                except (KeyError, IndexError):
                    return self._obj.iloc[key]

        pd.DataFrame.ix = property(lambda self: _JQLegacyIx(self))
        pd.Series.ix = property(lambda self: _JQLegacyIx(self))

    _orig_sort_index = pd.DataFrame.sort_index

    def _sort_index(self, *args, **kwargs):
        # 老 pandas：df.sort_index(by='col') 实为按列排序
        by = kwargs.pop("by", None)
        if by is not None:
            kwargs.pop("axis", None)
            return self.sort_values(by=by, **kwargs)
        return _orig_sort_index(self, *args, **kwargs)

    pd.DataFrame.sort_index = _sort_index


def _install_compat_modules(source_text: str = ""):
    """按需注册聚宽语料的依赖桩模块（只在策略子进程内调用）。

    全部是可视化/历史遗留 import，不参与策略计算；sklearn/statsmodels
    按源码文本条件加载，不给不用它们的回测加开销。
    """
    import sys
    import types as _types

    if "kuanke" in source_text and "kuanke" not in sys.modules:
        state = {"warned": False}

        def _wizard_noop(*args, **kwargs):
            if not state["warned"]:
                state["warned"] = True
                print("[JQ-WARN] kuanke.wizard 可视化函数（show/visualize）"
                      "为 no-op：批量回测不出图，不影响交易逻辑")

        kuanke = _types.ModuleType("kuanke")
        kuanke.__path__ = []
        wizard = _types.ModuleType("kuanke.wizard")
        for name in ("show", "visualize", "plot"):
            setattr(wizard, name, _wizard_noop)
        wizard.__all__ = ["show", "visualize", "plot"]

        def _wizard_getattr(name):
            if name.startswith("__"):
                raise AttributeError(name)
            return _wizard_noop

        wizard.__getattr__ = _wizard_getattr
        user_space = _types.ModuleType("kuanke.user_space_api")

        def _user_space_getattr(name):
            # 指数权重/止损监控等聚宽研究环境扩展函数：本地免费数据无源，
            # 显式报错（返回 None 会静默扭曲策略逻辑）
            if name.startswith("__"):
                raise AttributeError(name)
            raise NotImplementedError(
                f"kuanke.user_space_api.{name}: 本地免费环境不提供"
                "（聚宽研究环境扩展函数，如指数成分权重/止损监控）")

        user_space.__getattr__ = _user_space_getattr
        for _un in _KUANKE_UNAVAILABLE:
            setattr(user_space, _un, _kuanke_unavailable(_un))
        kuanke.wizard = wizard
        kuanke.user_space_api = user_space
        sys.modules["kuanke"] = kuanke
        sys.modules["kuanke.wizard"] = wizard
        sys.modules["kuanke.user_space_api"] = user_space

    if "pandas.stats" in source_text and "pandas.stats.api" not in sys.modules:
        # RSRS 等策略的遗留 import（实际计算多用 statsmodels）；
        # ols 按 pandas 0.x 签名用 statsmodels 兜底实现
        try:
            import numpy as _np
            import pandas as _pd
            import statsmodels.api as _sm
            stats_mod = _types.ModuleType("pandas.stats")
            api_mod = _types.ModuleType("pandas.stats.api")

            class _LegacyOLSResult:
                """老 pandas.stats.api.ols 返回值：.beta（系数，按自变量名
                访问，RSRS 语料 `res.beta.x`）等；其余属性委托 statsmodels。"""

                def __init__(self, res):
                    self._res = res
                    self.params = res.params
                    self.beta = res.params

                def __getattr__(self, name):
                    return getattr(self._res, name)

            def _ols(y=None, x=None, data=None, intercept=True, **kwargs):
                if data is not None:
                    if isinstance(y, str):
                        y = data[y]
                    if x is not None and not hasattr(x, "shape"):
                        x = data[list(x)] if isinstance(x, (list, tuple)) \
                            else data[x]
                # 老 API 语义：系数按参数名（'x'）索引，而非原 Series 列名
                xdf = _pd.DataFrame({"x": _np.asarray(x, dtype=float).ravel()})
                yarr = _np.asarray(y, dtype=float).ravel()
                if intercept:
                    xdf = _sm.add_constant(xdf)
                return _LegacyOLSResult(_sm.OLS(yarr, xdf).fit())

            api_mod.ols = _ols
            stats_mod.api = api_mod
            sys.modules["pandas.stats"] = stats_mod
            sys.modules["pandas.stats.api"] = api_mod
        except ImportError:
            pass

    if "Imputer" in source_text:
        try:
            import numpy as _np
            import sklearn.preprocessing as _skp
            if not hasattr(_skp, "Imputer"):
                from sklearn.impute import SimpleImputer as _SimpleImputer

                class _Imputer(_SimpleImputer):
                    """老 sklearn Imputer → SimpleImputer（axis/copy 旧参数忽略）。"""

                    def __init__(self, missing_values=_np.nan, strategy="mean",
                                 **kwargs):
                        for legacy in ("axis", "copy", "verbose",
                                       "random_state", "shuffle"):
                            kwargs.pop(legacy, None)
                        if kwargs:
                            raise TypeError(f"Imputer 不支持参数 {list(kwargs)}")
                        if (isinstance(missing_values, str)
                                and missing_values.lower() == "nan"):
                            missing_values = _np.nan
                        super().__init__(missing_values=missing_values,
                                         strategy=strategy)

                    def fit_transform(self, X, y=None):
                        arr = _np.asarray(X, dtype=float)
                        flat = arr.ndim == 1
                        if flat:
                            arr = arr.reshape(-1, 1)
                        out = super().fit_transform(arr)
                        return out.ravel() if flat else out

                _skp.Imputer = _Imputer
        except ImportError:
            pass

    if "sklearn" in source_text:
        # 老 sklearn（≤0.18，聚宽当年环境）predict 接受 1D 数组（视作单样本）；
        # 新版强制 2D——给常用估计器补 1D reshape(1,-1) 兼容
        try:
            import importlib as _imp_mod
            import numpy as _np1
            _pred_mods = ("sklearn.linear_model", "sklearn.svm",
                          "sklearn.ensemble", "sklearn.tree",
                          "sklearn.neighbors", "sklearn.naive_bayes",
                          "sklearn.discriminant_analysis")
            _pred_names = (
                "LinearRegression", "Ridge", "Lasso", "ElasticNet",
                "LogisticRegression", "SVR", "NuSVR", "SVC", "NuSVC",
                "OneClassSVM", "RandomForestClassifier",
                "RandomForestRegressor", "ExtraTreesClassifier",
                "ExtraTreesRegressor", "GradientBoostingClassifier",
                "GradientBoostingRegressor", "DecisionTreeClassifier",
                "DecisionTreeRegressor", "KNeighborsClassifier",
                "KNeighborsRegressor", "GaussianNB")

            def _mk_predict_1d(_orig):
                def predict(self, X, *a, **k):
                    if not hasattr(X, "ndim"):
                        X = _np1.asarray(X)
                    if (getattr(X, "ndim", None) == 1
                            and not hasattr(X, "columns")):
                        X = X.reshape(1, -1)
                    return _orig(self, X, *a, **k)
                return predict

            for _mn in _pred_mods:
                try:
                    _m = _imp_mod.import_module(_mn)
                except ImportError:
                    continue
                for _cn in _pred_names:
                    _cls = getattr(_m, _cn, None)
                    if _cls is None or getattr(_cls, "_bq_predict_1d", False):
                        continue
                    _cls.predict = _mk_predict_1d(_cls.predict)
                    _cls._bq_predict_1d = True
        except Exception:  # noqa: BLE001
            pass


def load_jq_strategy(source_path: str) -> dict:
    """加载聚宽策略源文件，返回 rqalpha 协议入口。

    Returns:
        {'init': callable(context), 'handle_bar': callable(context, bar_dict),
         'meta': dict(benchmark/order_cost/slippage/options/schedules)}
    """
    text = read_source_text(source_path)
    runtime = JQRuntime(text, source_name=str(source_path))
    runtime.exec_strategy()
    return {
        "init": runtime.init,
        "handle_bar": runtime.handle_bar,
        "meta": runtime.meta,
        "runtime": runtime,
    }