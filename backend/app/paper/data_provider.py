# -*- coding: utf-8 -*-
"""模拟实盘行情数据源：日线 K 线（不复权）+ 持久缓存 + 交易日历。

数据源优先级：窄窗口腾讯 → 东财 → 新浪（腾讯与「免费行情数据查询」同源，
实盘最新缺口最稳）；宽窗口（长历史）东财打头——腾讯单次上限 600 根会截断。
与 market_data_api 的 minute-kline 同源思路，但这里是日线（klt=101 / scale=240）。

性能设计（模拟实盘按日逐票取 bar，必须摊薄 HTTP 成本）：
- 单日取数（get_bar）缓存未命中时，抓取 [day-60天, day+10天] 窗口并整体入缓存，
  后续 ~40 个交易日同代码的请求直接命中缓存（折价轮动策略每日查询全候选池，
  逐日逐票抓取会放大成每天数百次请求）；
- 持久缓存表 paper_bar_cache + 进程内字典缓存双层。

注意：
- 行情为**不复权**价格（fqt=0）。ETF 基本无除权除息问题；
  股票策略若遇分红除权，历史价格会有跳变（v1 已知近似，文档注明）。
- 交易日历通过基准指数（默认 000300.XSHG 沪深300）的日线日期集合推断：
  有 bar 的日期即交易日；基准数据不可用时退化为「周一~周五」并记录警告。
"""
from __future__ import annotations

import json
import logging
import re
import threading
import urllib.request
from datetime import date, datetime, timedelta

logger = logging.getLogger(__name__)

_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"
_HTTP_TIMEOUT = 15.0
_EM_KLINE_URL = (
    "https://push2his.eastmoney.com/api/qt/stock/kline/get"
    "?secid={secid}&fields1=f1,f2,f3,f4,f5,f6"
    "&fields2=f51,f52,f53,f54,f55,f56,f57"
    "&klt=101&fqt={fqt}&beg={beg}&end={end}"
)
_SINA_KLINE_URL = (
    "https://quotes.sina.cn/cn/api/json_v2.php/CN_MarketDataService.getKLineData"
    "?symbol={sina_symbol}&scale=240&ma=no&datalen={datalen}"
)
# 新浪 getKLineData 的 datalen 上限为 1023（更大值会返回 null）
_SINA_MAX_DATALEN = 1023
# 东财连续失败 N 次后熔断（本机网络对 push2his 不通时避免每次抓取都白等）
_EM_CIRCUIT_BREAK_THRESHOLD = 5

# get_bar 未命中时的窗口抓取范围（天）：向前 60 天补齐历史，向后 10 天摊薄未来请求
_WINDOW_BACK_DAYS = 60
_WINDOW_FWD_DAYS = 10
# 抓取水位（paper_bar_fetch_mark）新鲜度：窗口末端含今天/未来时，同一自然日
# 内每隔 _MARK_TTL_MINUTES 允许再抓一次（收盘后行情晚到要能补上）
_MARK_TTL_MINUTES = 30
# 腾讯 fqkline 单次上限 600 根：更宽的窗口改用范围查询源打头，避免老数据截断
# （800 日历日 ≈ 550 交易日，留足余量）
_TENCENT_MAX_SPAN_DAYS = 800

_BAR_FIELDS = ("open", "high", "low", "close", "volume", "amount")


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def to_sina_symbol(symbol: str) -> str:
    """rqalpha order_book_id / 6 位代码 → 新浪代码（sh510300 / sz000001）。

    与 market_data_api._to_sina_symbol 相同的启发式：
    5/6/9 开头 → SH；0/1/2/3 开头 → SZ；带 .XSHG/.XSHE 后缀优先按后缀。
    """
    s = str(symbol).strip().upper()
    if s.endswith(".XSHG"):
        code = s[:-5]
        if re.fullmatch(r"\d{6}", code):
            return "sh" + code
    if s.endswith(".XSHE"):
        code = s[:-5]
        if re.fullmatch(r"\d{6}", code):
            return "sz" + code
    if re.fullmatch(r"\d{6}", s):
        if s[0] in "569":
            return "sh" + s
        if s[0] in "0123":
            return "sz" + s
    raise ValueError(f"不支持的代码格式: {symbol}")


def to_eastmoney_secid(symbol: str) -> str:
    """rqalpha order_book_id / 6 位代码 → 东财 secid（1.510300 沪 / 0.000001 深）。"""
    sina = to_sina_symbol(symbol)
    market = "1" if sina.startswith("sh") else "0"
    return f"{market}.{sina[2:]}"


def _http_get_json(url: str, referer: str = ""):
    headers = {"User-Agent": _UA}
    if referer:
        headers["Referer"] = referer
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=_HTTP_TIMEOUT) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _parse_date(value: str) -> date:
    return datetime.strptime(str(value)[:10], "%Y-%m-%d").date()


def _fmt_date(d: date) -> str:
    return d.isoformat()


def _bar_row_to_dict(row: dict) -> dict | None:
    """缓存行 → bar dict；close 缺失视为无效（停牌行不落库，不会出现在缓存）。"""
    if row.get("close") is None:
        return None
    bar = {"date": row["trade_date"]}
    for field in _BAR_FIELDS:
        bar[field] = row.get(field)
    return bar


class DailyBarProvider:
    """日线行情提供器。

    db_config_dict: DatabaseConfig.to_dict() 序列化结果（paper 库），
    为 None 时要求在 Flask 上下文内使用（db_name='paper'）。
    实例非线程安全（每账户运行各自创建）；跨账户并发由 engine 控制。
    """

    def __init__(self, db_config_dict: dict | None = None):
        self._db_config_dict = db_config_dict
        # 进程内缓存：{(obid, date_str): bar dict | None}；None 表示已确认无数据
        self._mem_cache: dict[tuple[str, str], dict | None] = {}
        self._trade_dates_cache: dict[tuple[str, str, str], list[str]] = {}
        self._fetch_lock = threading.Lock()
        # 东财熔断计数（连续异常达到阈值后本实例内跳过东财）
        self._em_consecutive_failures = 0
        self._em_breaker_open = False

    # ---------- DB 帮助 ----------

    def _tx(self):
        from app.paper.db import paper_transaction
        return paper_transaction(db_config_dict=self._db_config_dict)

    def _read(self):
        """只读连接：缓存命中查询走它，不抢 BEGIN IMMEDIATE 写锁。

        按日模拟里 get_bar 每标的一问都要查一次缓存，若读也开写事务，
        多账户并发跑时这些查询会互相排队并把前端接口一起拖挂。
        """
        from app.paper.db import paper_read
        return paper_read(db_config_dict=self._db_config_dict)

    def _load_cached_bars(self, obid: str, start: date, end: date) -> dict[str, dict]:
        """从缓存表读取 [start, end] 区间的 bar，返回 {date_str: bar}。"""
        out: dict[str, dict] = {}
        with self._read() as db:
            rows = db.fetchall(
                """SELECT trade_date, open, high, low, close, volume, amount
                   FROM paper_bar_cache
                   WHERE order_book_id = ? AND trade_date >= ? AND trade_date <= ?""",
                (obid, _fmt_date(start), _fmt_date(end)),
            )
        for row in rows or []:
            bar = _bar_row_to_dict(row)
            if bar:
                out[bar["date"]] = bar
        return out

    def _save_bars(self, obid: str, bars: list[dict]) -> None:
        if not bars:
            return
        fetched_at = _now_iso()
        with self._tx() as db:
            for bar in bars:
                db.replace_into(
                    "paper_bar_cache",
                    ["order_book_id", "trade_date", "open", "high", "low",
                     "close", "volume", "amount", "fetched_at"],
                    (obid, bar["date"], bar.get("open"), bar.get("high"),
                     bar.get("low"), bar.get("close"), bar.get("volume"),
                     bar.get("amount"), fetched_at),
                )
        for bar in bars:
            self._mem_cache[(obid, bar["date"])] = bar

    # ---------- 网络抓取 ----------

    def _fetch_tencent(self, obid: str, start: date, end: date) -> list[dict]:
        """腾讯日线（不复权）——与「免费行情数据查询」同源，线上最稳的一档。

        复用 market_data.free_quote 的取数实现（同一套 URL/字段序约定，
        含高低价位映射的坑），本方法只做代码格式转换 + 窗口过滤 + 字段对齐。
        腾讯无成交额字段：amount=None（与新浪同口径，落缓存后不参与计算）。
        """
        from app.market_data.free_quote import fetch_tencent

        symbol = to_sina_symbol(obid)          # sh510300 / sz000001
        rows = fetch_tencent(symbol[:2], symbol[2:],
                             start.isoformat(), end.isoformat(), "none")
        bars = []
        for row in rows or []:
            day = str(row.get("date", ""))[:10]
            if not day or day < _fmt_date(start) or day > _fmt_date(end):
                continue
            bars.append({
                "date": day,
                "open": row["open"],
                "close": row["close"],
                "high": row["high"],
                "low": row["low"],
                "volume": row["volume"],
                "amount": None,
            })
        bars.sort(key=lambda b: b["date"])
        return bars

    def _fetch_eastmoney(self, obid: str, start: date, end: date) -> list[dict]:
        secid = to_eastmoney_secid(obid)
        url = _EM_KLINE_URL.format(
            secid=secid, fqt=0,
            beg=start.strftime("%Y%m%d"), end=end.strftime("%Y%m%d"),
        )
        payload = _http_get_json(url, referer="https://quote.eastmoney.com/")
        data = payload.get("data") or {}
        klines = data.get("klines") or []
        bars = []
        for line in klines:
            parts = str(line).split(",")
            if len(parts) < 7:
                continue
            try:
                bars.append({
                    "date": parts[0][:10],
                    "open": float(parts[1]),
                    "close": float(parts[2]),
                    "high": float(parts[3]),
                    "low": float(parts[4]),
                    "volume": float(parts[5]),
                    "amount": float(parts[6]),
                })
            except (TypeError, ValueError):
                continue
        bars.sort(key=lambda b: b["date"])
        return bars

    def _fetch_sina(self, obid: str, start: date, end: date) -> list[dict]:
        sina_symbol = to_sina_symbol(obid)
        url = _SINA_KLINE_URL.format(sina_symbol=sina_symbol, datalen=_SINA_MAX_DATALEN)
        payload = _http_get_json(url, referer="https://finance.sina.com.cn")
        if not isinstance(payload, list):
            # API 拒绝（如 datalen 超限返回 null）→ 按异常处理，不能当合法空结果
            raise ValueError(f"新浪返回异常数据: {str(payload)[:200]}")
        bars = []
        for item in payload or []:
            try:
                day = str(item.get("day", ""))[:10]
                if not day:
                    continue
                d = _parse_date(day)
                if d < start or d > end:
                    continue
                bars.append({
                    "date": day,
                    "open": float(item["open"]),
                    "close": float(item["close"]),
                    "high": float(item["high"]),
                    "low": float(item["low"]),
                    "volume": float(item.get("volume") or 0),
                    "amount": None,  # 新浪日线接口无成交额
                })
            except (TypeError, ValueError, KeyError):
                continue
        bars.sort(key=lambda b: b["date"])
        return bars

    # ---------- 核心：确保区间数据在缓存中 ----------

    # ---------- 抓取水位（paper_bar_fetch_mark）----------

    def _mark_covers(self, obid: str, fetch_start: date, fetch_end: date) -> bool:
        """上次成功抓取的窗口是否包住本次窗口、且水位仍新鲜。

        没有水位判定时的死循环：get_bar 固定抓 [day-60, day+10]，末端落在
        周末/节假日/未来日期时缓存里永远没有 end_key 那根 bar，于是每个模拟日、
        每个标的都要重跑一遍全窗口网络抓取（10 账户并发补跑直接把行情源打穿、
        把 paper 库锁满）。

        新鲜度两档：
        - 纯历史窗口（末端 < 今天）：当日内视为完整；
        - 末端含今天/未来：额外要求水位距今 < _MARK_TTL_MINUTES——当日行情
          收盘后才发布，不能一次抓取锁死一整天。
        """
        with self._read() as db:
            row = db.fetchone(
                "SELECT win_start, win_end, fetched_at FROM paper_bar_fetch_mark"
                " WHERE order_book_id = ?", (obid,))
        if not row:
            return False
        today = _fmt_date(date.today())
        if str(row["win_start"]) > _fmt_date(fetch_start):
            return False
        if str(row["win_end"]) < _fmt_date(fetch_end):
            return False
        fetched_at = str(row["fetched_at"] or "")
        if fetched_at[:10] != today:
            return False
        if _fmt_date(fetch_end) < today:
            return True
        try:
            age = datetime.now() - datetime.fromisoformat(fetched_at)
        except ValueError:
            return False
        return age < timedelta(minutes=_MARK_TTL_MINUTES)

    def _mark_fetched(self, obid: str, fetch_start: date, fetch_end: date,
                      source: str) -> None:
        with self._tx() as db:
            db.replace_into(
                "paper_bar_fetch_mark",
                ["order_book_id", "win_start", "win_end", "source", "fetched_at"],
                (obid, _fmt_date(fetch_start), _fmt_date(fetch_end),
                 source, _now_iso()),
            )

    def _sources(self, obid: str, start: date,
                 end: date) -> list[tuple[str, object]]:
        """抓取源顺序：窄窗口腾讯 → 东财 → 新浪；宽窗口东财 → 新浪 → 腾讯。

        腾讯与「免费行情数据查询」同源，实盘最新缺口靠它最稳；但 fqkline
        单次上限 600 根，窗口过宽（get_history_bars 取长历史）时会只回最近
        一段、老数据静默缺失 → 宽窗口让范围查询的东财打头。
        东财连续失败达阈值后本实例内熔断（本机网络对 push2his 常不通）。
        """
        order = ["tencent", "eastmoney", "sina"]
        if (end - start).days > _TENCENT_MAX_SPAN_DAYS:
            order = ["eastmoney", "sina", "tencent"]
        if self._em_breaker_open:
            order = [name for name in order if name != "eastmoney"]
        fetchers = {
            "tencent": self._fetch_tencent,
            "eastmoney": self._fetch_eastmoney,
            "sina": self._fetch_sina,
        }
        return [(name, (lambda fn=fetchers[name]: fn(obid, start, end)))
                for name in order]

    def _ensure_range(self, obid: str, fetch_start: date, fetch_end: date) -> dict[str, dict]:
        """确保 [fetch_start, fetch_end] 的 bar 尽量完整地在缓存中，返回缓存区间数据。

        完整性判定：缓存已覆盖 fetch_end 当日，或抓取水位（_mark_covers）
        覆盖本窗口且新鲜 → 视为完整；否则走网络抓取整个窗口并回写缓存。
        窗口末端无数据（非交易日/当日行情未发布/停牌）时允许空返回，
        由调用方语义决定（get_bar 会记入进程内 None 缓存避免重复抓取）。
        """
        cached = self._load_cached_bars(obid, fetch_start, fetch_end)
        end_key = _fmt_date(fetch_end)
        # ISO 日期字符串可直接字典序比较
        if end_key in cached or (cached and max(cached) >= end_key):
            return cached
        if self._mark_covers(obid, fetch_start, fetch_end):
            return cached

        with self._fetch_lock:
            errors = []
            saw_success = False   # 至少一个源正常应答（哪怕区间无数据）
            sources = self._sources(obid, fetch_start, fetch_end)
            for name, fetcher in sources:
                try:
                    fetched = fetcher()
                    saw_success = True
                    if name == "eastmoney":
                        self._em_consecutive_failures = 0
                    # 源正常应答就记水位（区间无数据也是合法结论：停牌/未来
                    # 日期，不该每次都重试网络）——写缓存之前记，抓取本身
                    # 不持 paper 写事务
                    self._mark_fetched(obid, fetch_start, fetch_end, name)
                    if fetched:
                        self._save_bars(obid, fetched)
                        merged = dict(cached)
                        for b in fetched:
                            merged[b["date"]] = b
                        return merged
                    # 源正常应答但区间无数据（停牌/未来日期/代码不存在）：合法空结果
                except Exception as exc:  # noqa: BLE001 — 备源降级
                    errors.append(f"{name}: {exc}")
                    if name == "eastmoney":
                        self._em_consecutive_failures += 1
                        if self._em_consecutive_failures >= _EM_CIRCUIT_BREAK_THRESHOLD:
                            self._em_breaker_open = True
                            logger.warning(
                                "eastmoney unreachable after %d consecutive failures; "
                                "circuit breaker open, using tencent/sina only",
                                self._em_consecutive_failures)
                    logger.warning("paper provider fetch %s [%s..%s] failed: %s",
                                   obid, fetch_start, fetch_end, exc)
            if not saw_success and not cached:
                # 所有源都网络异常且无缓存 → 显式失败（让 run 记录可见错误）
                raise RuntimeError(f"行情源均不可用（{obid}）: {'; '.join(errors)}")
        return self._load_cached_bars(obid, fetch_start, fetch_end)

    # ---------- 对外接口 ----------

    def get_bars(self, obid: str, start: date, end: date) -> list[dict]:
        """区间日线（升序，仅返回 [start, end] 内的 bar）。"""
        if start > end:
            return []
        cached = self._ensure_range(obid, start, end)
        return [cached[d] for d in sorted(cached)
                if start <= _parse_date(d) <= end]

    def get_bar(self, obid: str, day: date) -> dict | None:
        """单日 bar；无数据（停牌/非交易日/未收盘）返回 None。

        缓存未命中时按窗口抓取（前后各扩展若干天），摊薄补跑/每日轮询成本。
        """
        key = (obid, _fmt_date(day))
        if key in self._mem_cache:
            return self._mem_cache[key]
        # 单日请求：DB 缓存里已有该日 → 直接返回（不抓窗口）
        single = self._load_cached_bars(obid, day, day)
        bar = single.get(_fmt_date(day))
        if bar:
            self._mem_cache[key] = bar
            return bar
        # 未命中 → 窗口抓取摊薄成本；网络源全部异常时 RuntimeError 向上抛
        # （engine 记为 run 失败），合法空结果（停牌等）返回 None。
        window = self._ensure_range(
            obid, day - timedelta(days=_WINDOW_BACK_DAYS),
            day + timedelta(days=_WINDOW_FWD_DAYS),
        )
        bar = window.get(_fmt_date(day))
        self._mem_cache[key] = bar
        return bar

    def get_history_bars(self, obid: str, before: date, count: int,
                         field: str = "close") -> list[float]:
        """rqalpha history_bars 语义：取 before（不含）之前最近 count 根日线。

        返回 field 对应的浮点序列（升序，旧→新）；数据不足时返回实际可得部分。
        """
        # 日线 ≈ 每年 244 个交易日；预留 3 倍日历余量抓取
        span = timedelta(days=int(count * 3 * 365 / 244) + 45)
        bars = self.get_bars(obid, before - span, before - timedelta(days=1))
        values = []
        for bar in bars[-count:]:
            value = bar.get(field)
            values.append(float(value) if value is not None else float("nan"))
        return values

    def get_trade_dates(self, benchmark: str, start: date, end: date) -> list[str]:
        """交易日历：基准指数在区间内有日线的日期集合（升序）。

        数据源全部不可用时抛 RuntimeError（engine 记为 run 失败）——
        不退化为「周一~周五」猜测：节假日会被模拟成无行情交易日，
        产生垃圾净值记录，不如显式失败等待下次重试（自愈）。
        """
        key = (benchmark, _fmt_date(start), _fmt_date(end))
        if key in self._trade_dates_cache:
            return self._trade_dates_cache[key]
        bars = self.get_bars(benchmark, start, end)
        dates = [b["date"] for b in bars]
        self._trade_dates_cache[key] = dates
        return dates

    def latest_trade_date(self, benchmark: str, on_or_before: date) -> str | None:
        """<= on_or_before 的最近交易日（基准指数口径）；无数据返回 None。"""
        bars = self.get_bars(benchmark, on_or_before - timedelta(days=20), on_or_before)
        if not bars:
            return None
        return bars[-1]["date"]
