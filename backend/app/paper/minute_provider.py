# -*- coding: utf-8 -*-
"""盘中分钟 K 线 provider（计划 B §7）。

与 GET /api/market-data/minute-kline 同款上游：新浪主（getKLineData，
scale=分钟周期）/ 东财备（push2his kline，klt=分钟周期）+ 连续失败熔断
（模式同构 DailyBarProvider，data_provider.py:129-131/271-285）。

与日线 provider 的差异：
- 数据粒度是分钟（minute_dt 'YYYY-MM-DD HH:MM:SS'），按 interval_min
  （账户 minute_interval，1/5/15）拉取；
- 抓取结果落 paper_minute_cache（当日 + 近 N 日，purge 清理）——审计、
  崩溃恢复重放、分时净值曲线的共同数据源；
- 进程内 TTL 短缓存（盘中数据滚动更新，30s 内不重复抓取）。

实例非线程安全（每 runner 进程单实例）；网络异常向上抛 RuntimeError，
退避重试由 runner 侧负责（本模块只管源选择与熔断）。
"""
from __future__ import annotations

import json
import logging
import threading
import time
import urllib.request
from datetime import datetime, timedelta

from app.paper.data_provider import (to_eastmoney_secid, to_sina_symbol)

logger = logging.getLogger(__name__)

_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"
_HTTP_TIMEOUT = 10.0
_CIRCUIT_BREAK_THRESHOLD = 5
_TTL_SECONDS = 30
_SINA_MAX_DATALEN = 1023

_SINA_URL = (
    "https://quotes.sina.cn/cn/api/json_v2.php/"
    "CN_MarketDataService.getKLineData"
    "?symbol={sina_symbol}&scale={scale}&ma=no&datalen={limit}")
_EM_URL = (
    "https://push2his.eastmoney.com/api/qt/stock/kline/get"
    "?secid={secid}&fields1=f1,f2,f3,f4,f5,f6"
    "&fields2=f51,f52,f53,f54,f55,f56,f57"
    "&klt={scale}&fqt=0&beg=0&end=20500101&lmt={limit}")


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _http_get_json(url: str, referer: str = ""):
    headers = {"User-Agent": _UA}
    if referer:
        headers["Referer"] = referer
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=_HTTP_TIMEOUT) as resp:
        return json.loads(resp.read().decode("utf-8"))


def normalize_minute_dt(value) -> str | None:
    """'2026-12-15 10:30:00' / '2026-12-15 10:30' / ISO-T 形态 → 规范串。

    无法解析返回 None（脏数据行跳过）。秒位缺失补 :00。
    """
    s = str(value).strip().replace("T", " ")
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(s[:len(fmt) + 2], fmt).strftime(
                "%Y-%m-%d %H:%M:%S")
        except ValueError:
            continue
    return None


def _to_float(value):
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return v if v == v else None    # NaN 过滤


class MinuteBarProvider:
    """分钟 K 线：get_bars（抓取+落缓存）/ load_cached（重放读缓存）/ purge。"""

    def __init__(self, interval_min: int = 1, limit: int = 500):
        if int(interval_min) not in (1, 5, 15):
            raise ValueError(f"interval_min 必须是 1/5/15，收到 {interval_min}")
        self.interval_min = int(interval_min)
        self.limit = max(60, min(int(limit), _SINA_MAX_DATALEN))
        self._mem: dict[str, tuple[float, list[dict]]] = {}   # obid -> (ts, bars)
        self._lock = threading.Lock()
        self._consecutive_failures = 0
        self._breaker_open = False

    # ---------- DB ----------

    def _tx(self):
        from app.paper.db import paper_transaction
        return paper_transaction()

    def _save_bars(self, obid: str, bars: list[dict]) -> None:
        if not bars:
            return
        fetched_at = _now_iso()
        with self._tx() as db:
            for bar in bars:
                db.replace_into(
                    "paper_minute_cache",
                    ["order_book_id", "trade_date", "minute_dt",
                     "interval_min", "open", "high", "low", "close",
                     "volume", "amount", "fetched_at"],
                    (obid, bar["datetime"][:10], bar["datetime"],
                     self.interval_min, bar.get("open"), bar.get("high"),
                     bar.get("low"), bar.get("close"), bar.get("volume"),
                     bar.get("amount"), fetched_at))

    def load_cached(self, trade_date: str, start_dt: str, end_dt: str,
                    order_book_id: str | None = None) -> list[dict]:
        """读缓存（崩溃恢复重放数据源；不发起网络）。

        order_book_id 可选过滤（T6 feed / T9 重放按标的取数）；返回形态
        不变（datetime/open/high/low/close/volume/amount）。
        """
        sql = ("""SELECT minute_dt, open, high, low, close, volume, amount
                  FROM paper_minute_cache
                  WHERE trade_date = ? AND interval_min = ?
                    AND minute_dt >= ? AND minute_dt <= ?""")
        params: list = [trade_date, self.interval_min, start_dt, end_dt]
        if order_book_id:
            sql += " AND order_book_id = ?"
            params.append(str(order_book_id))
        sql += " ORDER BY minute_dt"
        with self._tx() as db:
            rows = db.fetchall(sql, tuple(params))
        return [{"datetime": r["minute_dt"], "open": r["open"],
                 "high": r["high"], "low": r["low"], "close": r["close"],
                 "volume": r["volume"], "amount": r["amount"]}
                for r in rows or []]

    def purge(self, retention_days: int) -> int:
        """删除早于（今天 - retention_days）的缓存行；返回删除行数。"""
        cutoff = (datetime.now().date()
                  - timedelta(days=max(0, int(retention_days)))).isoformat()
        with self._tx() as db:
            rows = db.fetchall(
                "SELECT COUNT(*) AS n FROM paper_minute_cache"
                " WHERE trade_date < ?", (cutoff,))
            n = int(rows[0]["n"]) if rows else 0
            db.execute("DELETE FROM paper_minute_cache WHERE trade_date < ?",
                       (cutoff,))
            db.execute(
                "DELETE FROM paper_intraday_equity WHERE trade_date < ?",
                (cutoff,))
        return n

    # ---------- 网络 ----------

    def _fetch_sina(self, obid: str) -> list[dict]:
        url = _SINA_URL.format(sina_symbol=to_sina_symbol(obid),
                               scale=self.interval_min, limit=self.limit)
        payload = _http_get_json(url, referer="https://finance.sina.com.cn")
        if not isinstance(payload, list):
            raise ValueError(f"新浪返回异常数据: {str(payload)[:200]}")
        bars = []
        for item in payload or []:
            dt = normalize_minute_dt(item.get("day"))
            if not dt:
                continue
            close = _to_float(item.get("close"))
            if close is None or close <= 0:
                continue
            bars.append({
                "datetime": dt,
                "open": _to_float(item.get("open")),
                "high": _to_float(item.get("high")),
                "low": _to_float(item.get("low")),
                "close": close,
                "volume": _to_float(item.get("volume")) or 0.0,
                "amount": _to_float(item.get("amount")),
            })
        bars.sort(key=lambda b: b["datetime"])
        return bars

    def _fetch_eastmoney(self, obid: str) -> list[dict]:
        url = _EM_URL.format(secid=to_eastmoney_secid(obid),
                             scale=self.interval_min, limit=self.limit)
        payload = _http_get_json(url, referer="https://quote.eastmoney.com/")
        klines = ((payload or {}).get("data") or {}).get("klines") or []
        bars = []
        for line in klines:
            parts = str(line).split(",")
            if len(parts) < 7:
                continue
            dt = normalize_minute_dt(parts[0])
            close = _to_float(parts[2])
            if not dt or close is None or close <= 0:
                continue
            bars.append({
                "datetime": dt,
                "open": _to_float(parts[1]),
                "close": close,
                "high": _to_float(parts[3]),
                "low": _to_float(parts[4]),
                "volume": _to_float(parts[5]),
                "amount": _to_float(parts[6]),
            })
        bars.sort(key=lambda b: b["datetime"])
        return bars

    # ---------- 对外 ----------

    def get_bars(self, obid: str) -> list[dict]:
        """最新 limit 根分钟 bar（升序）。TTL 内存命中免抓取。

        双源全失败且无缓存 → RuntimeError（runner 记退避重试）；
        熔断打开后跳过东财（新浪单源）。
        """
        now = time.monotonic()
        cached = self._mem.get(obid)
        if cached and now - cached[0] < _TTL_SECONDS:
            return cached[1]
        with self._lock:
            errors = []
            sources = [("sina", lambda: self._fetch_sina(obid))]
            if not self._breaker_open:
                # 新浪主、东财备（append 保持 sina 在前；勿写 insert(0)）
                sources.append(("eastmoney",
                                lambda: self._fetch_eastmoney(obid)))
            for name, fetcher in sources:
                try:
                    bars = fetcher()
                    if name == "eastmoney":
                        self._consecutive_failures = 0
                    if bars:
                        self._save_bars(obid, bars)
                        self._mem[obid] = (now, bars)
                        return bars
                except Exception as exc:  # noqa: BLE001 — 备源降级
                    errors.append(f"{name}: {exc}")
                    if name == "eastmoney":
                        self._consecutive_failures += 1
                        if (self._consecutive_failures
                                >= _CIRCUIT_BREAK_THRESHOLD):
                            self._breaker_open = True
                            logger.warning(
                                "eastmoney minute kline unreachable after %d"
                                " failures; circuit breaker open",
                                self._consecutive_failures)
                    logger.warning("minute provider fetch %s [%s] failed: %s",
                                   obid, name, exc)
            raise RuntimeError(
                f"分钟行情源均不可用（{obid}）: {'; '.join(errors)}")