# -*- coding: utf-8 -*-
"""OHLCV 回源查询（计划 D T1）：run 区间×标的的日 K + 成交买卖点。

分层红线：``build_ohlcv`` 纯函数（测试用字面 fixture，不碰库）与
``fetch_daily_bars`` I/O（三级回源）分离；API 层测试对 fetch 打桩、
fetch 层测试对三个 ``_fetch_from_*`` 打桩。

三级回源「命中即停 + 逐级降级」（网络/缺表/缺文件都不 500）::

    ① paper_bar_cache（paper 库，jq_replay/paper 引擎落缓存，快）
    ② market_data 库 dbbardata（vnpy 日线表，symbol 双候选：原样 obid
       + plain_code 六位码归一，app/batch/jq_local_data.plain_code
       先例同 app/report/industry.py）
    ③ rqalpha bundle h5（复用 app/paper/jq_replay._bundle_bars 既有
       读取函数，勿重写；stocks/funds/indexes.h5 依序找）

任一级返回非空即停；异常/空结果吞掉落下一级；全 miss → 空列表
（端点出 {"bars": [], "marks": [], "note": "区间内无该标的行情"}，
HTTP 200——数据缺失不 fail 请求，报告系统降级语义同 T5-T8 先例）。

成交键名归一（两侧实况，2026-12-17 真 payload 核对）：
- paper：paper_trades 行 {trade_date, order_book_id, side小写, quantity,
  price}（app/paper/db.py DDL）；
- batch/job：extracted.json rqalpha 成交 {datetime "YYYY-MM-DD HH:MM:SS",
  order_book_id, side "BUY"/"SELL", last_price, last_quantity}。
pick 顺序对齐前端 adapter（frontend/src/api/report.js normalizeTrades）：
日期 datetime→trading_datetime→trade_date→…取日部分；价格
last_price→price→…；数量 last_quantity→quantity→…；side 统一小写
（rqalpha 大写与 paper 小写归一，marks 跨源一致）。

``build_ohlcv`` 出段过 ``attribution._json_finite``（NaN/Inf → None，
json.dumps(allow_nan=False) 必过，risk_xray 先例同式）；bars 按日期
升序去重（保留首条）；marks 为逐笔平铺数组——同日多笔成交 → 同日
多条目标签，**不合并**（渲染方自行按日期分组挂载）。
"""
from __future__ import annotations

import logging
from datetime import date, timedelta

from app.report.attribution import _json_finite

logger = logging.getLogger(__name__)

#: 全 miss / 无成交时的端点占位文案（任务钉定）
NO_DATA_NOTE = "区间内无该标的行情"

#: 成交日期键 pick 顺序（前端 report.js normalizeTrades 同序）
_TRADE_DATE_KEYS = ("datetime", "trading_datetime", "trade_date",
                    "trade_time", "created_at", "date", "time")
#: 成交标的键 pick 顺序（前端同序；rqalpha 的 symbol 键是中文名不用）
_TRADE_CODE_KEYS = ("order_book_id", "code", "security", "symbol_code")
#: 成交价/量 pick 顺序（前端同序）
_TRADE_PRICE_KEYS = ("last_price", "price", "trade_price", "exec_price")
_TRADE_QUANTITY_KEYS = ("last_quantity", "quantity", "volume", "amount")
#: dbbardata 日线 interval 候选写法（vnpy 习惯 'd'，宽收兼容）
_DAILY_INTERVALS = ("d", "1d", "D", "1D", "day", "daily")


# ---------------------------------------------------------------------------
# 纯函数：build_ohlcv + 成交键名归一小件
# ---------------------------------------------------------------------------

def _pick(trade: dict, keys: tuple):
    """按 pick 顺序取首个非空键值（前端 adapter pick 同式）。"""
    for key in keys:
        value = trade.get(key)
        if value is not None and value != "":
            return value
    return None


def _coerce_day(value) -> str | None:
    """日期值 → "YYYY-MM-DD"：带分隔符取 [:10]；紧凑 8 位数字串兜底
    （dbbardata datetime 可能整型/浮点形态）；解析不出 → None。"""
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    if len(text) >= 10 and text[4] == "-" and text[7] == "-":
        return text[:10]
    digits = "".join(ch for ch in text if ch.isdigit())
    if len(digits) >= 8:
        head = digits[:8]
        return f"{head[:4]}-{head[4:6]}-{head[6:]}"
    return None


def trade_symbol(trade: dict) -> str:
    """成交行标的代码（无则 ""）——symbol 缺省推导与过滤共用。"""
    value = _pick(trade, _TRADE_CODE_KEYS)
    return str(value).strip() if value is not None else ""


def first_trade_symbol(trades: list) -> str:
    """trades 首个带代码成交的标的；推不出 → ""（端点走无标的降级）。"""
    for trade in trades or []:
        if isinstance(trade, dict):
            symbol = trade_symbol(trade)
            if symbol:
                return symbol
    return ""


def filter_trades_by_symbol(trades: list, symbol: str) -> list:
    """按标的过滤成交（多标的账户单标的 K 线不串 mark）；symbol 空 → []。"""
    if not symbol:
        return []
    return [trade for trade in trades or []
            if isinstance(trade, dict) and trade_symbol(trade) == symbol]


def _trade_mark(trade: dict) -> dict | None:
    """成交行 → mark {date, order_book_id, side, price, quantity}；
    日期解析不出 → None（无法挂到 K 轴上）。"""
    day = _coerce_day(_pick(trade, _TRADE_DATE_KEYS))
    if not day:
        return None
    side = _pick(trade, ("side", "direction", "buy_sell"))
    return {
        "date": day,
        "order_book_id": trade_symbol(trade),
        "side": str(side).lower() if side is not None else None,
        "price": _pick(trade, _TRADE_PRICE_KEYS),
        "quantity": _pick(trade, _TRADE_QUANTITY_KEYS),
    }


def build_ohlcv(bars: list, trades: list) -> dict:
    """bars×trades → {"bars", "marks", "note"}（纯函数，无 I/O）。

    bars：按 date 升序、同日去重（保留首条）；marks：逐笔成交归一后
    按日期升序逐笔平铺（同日多笔 → 同日多条目标签，不合并）；
    bars 空 → 空+note。
    """
    seen: set[str] = set()
    out_bars: list[dict] = []
    for bar in bars or []:
        if not isinstance(bar, dict):
            continue
        day = _coerce_day(bar.get("date", bar.get("trade_date")))
        if not day or day in seen:
            continue
        seen.add(day)
        out_bars.append({
            "date": day,
            "open": bar.get("open"),
            "high": bar.get("high"),
            "low": bar.get("low"),
            "close": bar.get("close"),
            "volume": bar.get("volume"),
            "amount": bar.get("amount"),
        })
    out_bars.sort(key=lambda item: item["date"])
    marks: list[dict] = []
    for trade in trades or []:
        if not isinstance(trade, dict):
            continue
        mark = _trade_mark(trade)
        if mark:
            marks.append(mark)
    marks.sort(key=lambda item: item["date"])
    if not out_bars:
        return _json_finite({"bars": [], "marks": [], "note": NO_DATA_NOTE})
    return _json_finite({"bars": out_bars, "marks": marks, "note": None})


# ---------------------------------------------------------------------------
# I/O：fetch_daily_bars 三级回源（命中即停，逐级降级）
# ---------------------------------------------------------------------------

def _next_day(day: str) -> str | None:
    """"YYYY-MM-DD" → 次日（dbbardata datetime 带时刻，上界用开区间）。"""
    try:
        parsed = date.fromisoformat(str(day)[:10])
    except ValueError:
        return None
    return (parsed + timedelta(days=1)).isoformat()


def _fetch_from_paper_cache(symbol: str, start: str, end: str) -> list:
    """①级：paper 库 paper_bar_cache（paper 引擎/jq_replay 落的缓存）。"""
    from app.database import get_db_connection
    with get_db_connection(db_name="paper") as db:
        rows = db.fetchall(
            "SELECT trade_date, open, high, low, close, volume, amount"
            " FROM paper_bar_cache"
            " WHERE order_book_id = ? AND trade_date >= ? AND trade_date <= ?",
            (symbol, start, end))
    bars = []
    for row in rows or []:
        row = dict(row)
        if row.get("close") is None:  # 停牌/无效行不落库，防御同 data_provider
            continue
        bars.append({"date": row.get("trade_date"),
                     "open": row.get("open"), "high": row.get("high"),
                     "low": row.get("low"), "close": row.get("close"),
                     "volume": row.get("volume"), "amount": row.get("amount")})
    return bars


def _fetch_from_market_data(symbol: str, start: str, end: str) -> list:
    """②级：market_data 库 dbbardata（vnpy 日线表）。

    symbol 双候选：原样 obid（510300.XSHG）+ plain_code 六位码（510300）
    ——vnpy 侧 symbol 形态不受本仓库控制，两形态都试；datetime 字符串
    范围比较（"YYYY-MM-DD HH:MM:SS" 形态命中；紧凑整型形态自然 miss
    落③级，不报错）。
    """
    from app.database import get_db_connection
    from app.batch.jq_local_data import plain_code
    candidates: list[str] = []
    for candidate in (str(symbol).strip(), plain_code(str(symbol))):
        if candidate and candidate not in candidates:
            candidates.append(candidate)
    end_exclusive = _next_day(end)
    if not end_exclusive:
        return []
    symbol_marks = ",".join("?" for _ in candidates)
    interval_marks = ",".join("?" for _ in _DAILY_INTERVALS)
    with get_db_connection(db_name="market_data") as db:
        rows = db.fetchall(
            "SELECT datetime, open_price, high_price, low_price,"
            " close_price, volume, turnover FROM dbbardata"
            f" WHERE symbol IN ({symbol_marks})"
            # 反引号 = MySQL/MariaDB 标识符引用（双引号在默认 sql_mode 下是
            # 字符串字面量 → 条件恒假、②级恒 miss 静默降级③级）；SQLite
            # 实测同样接受反引号（3.51.0 探针），两端通用。
            f" AND `interval` IN ({interval_marks})"
            " AND datetime >= ? AND datetime < ?",
            tuple(candidates) + _DAILY_INTERVALS + (start, end_exclusive))
    bars = []
    for row in rows or []:
        row = dict(row)
        day = _coerce_day(row.get("datetime"))
        if not day or row.get("close_price") is None:
            continue
        bars.append({"date": day,
                     "open": row.get("open_price"),
                     "high": row.get("high_price"),
                     "low": row.get("low_price"),
                     "close": row.get("close_price"),
                     "volume": row.get("volume"),
                     "amount": row.get("turnover")})
    return bars


def _fetch_from_bundle(symbol: str, start: str, end: str) -> list:
    """③级：rqalpha bundle h5（复用 jq_replay._bundle_bars，勿重写；
    该函数内部已吞缺文件/h5 读取异常并返回 []）。"""
    from app.paper.jq_replay import _bundle_bars
    return _bundle_bars(symbol, start, end)


def fetch_daily_bars_with_meta(symbol: str, start: str,
                               end: str) -> tuple[list, str | None]:
    """三级回源，返回 (bars, 命中级别名)；全 miss → ([], None)。

    级别名 "paper_cache" / "market_data" / "bundle"——测试对真实回源
    断言「命中的是哪一级」用：①级 DB 访问需 Flask 上下文（无上下文
    时 ①② 静默降级到③），只断言 bars 非空会名实不符（审查 F-1）。
    级别表在函数内构造（调用时解析模块全局——测试 patch _fetch_from_*
    桩才能生效）。
    """
    symbol = str(symbol or "").strip()
    if not symbol or not start or not end:
        return [], None
    start_text, end_text = str(start), str(end)
    levels = (("paper_cache", _fetch_from_paper_cache),
              ("market_data", _fetch_from_market_data),
              ("bundle", _fetch_from_bundle))
    for name, level in levels:
        try:
            bars = level(symbol, start_text, end_text)
        except Exception:  # noqa: BLE001 —— 逐级降级契约：回源失败不 500
            logger.debug("OHLCV 回源 %s 级异常，降级下一级 symbol=%s",
                         name, symbol, exc_info=True)
            continue
        if bars:
            logger.debug("OHLCV 回源命中 %s 级 symbol=%s bars=%d",
                         name, symbol, len(bars))
            return bars, name
    return [], None


def fetch_daily_bars(symbol: str, start: str, end: str) -> list:
    """三级回源取 [start, end] 日线；命中即停，全 miss → []。

    每级异常（缺表/连接/缺文件/依赖缺失）吞掉降级下一级——回源失败
    不是请求失败；返回 bar 字段 {date, open, high, low, close, volume,
    amount?}（amount 可能为 None）。命中级别断言走
    fetch_daily_bars_with_meta（端点契约保持 bars-only）。
    """
    bars, _level = fetch_daily_bars_with_meta(symbol, start, end)
    return bars
