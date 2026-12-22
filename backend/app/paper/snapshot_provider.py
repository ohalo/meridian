# -*- coding: utf-8 -*-
"""level-1 批量快照 provider（计划 B §7：分笔模式数据源）。

上游：东财 push2 ulist（主，JSON）/ 新浪 hq.sinajs.cn（备，GBK 文本）。
多代码合并单请求（东财每批 <=50 个 secid；新浪 list= 逗号拼接）。

防护（模式同构 DailyBarProvider/MinuteBarProvider）：
- 限频：相邻网络请求最小间隔 _min_request_interval 秒（进程级）；
- 退避：连续失败后请求间隔指数增长（封顶 _MAX_BACKOFF）；
- 熔断：连续失败达阈值 → _breaker_open（跳过网络，只用 stale）；
- stale 回退：网络全失败但有上次成功快照 → 返回带 stale=True 与 age_sec，
  由 runner 决定拒撮合（spec §6.5：当日累计失败超阈值 → 本 bar 拒撮合）。

字段口径（现场 live 验证为准，解析对缺字段防御）：
- 东财 ulist fields：f2=最新价 f3=涨跌幅 f6=成交额 f12=代码 f14=名称
- 新浪 hq_str：名称,今开,昨收,现价,最高,最低,买一,卖一,成交量(股),
  成交额(元),...,日期,时间
"""
from __future__ import annotations

import json
import logging
import threading
import time
import urllib.request
from datetime import datetime

from app.paper.data_provider import to_eastmoney_secid, to_sina_symbol

logger = logging.getLogger(__name__)

_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"
_HTTP_TIMEOUT = 8.0
_CIRCUIT_BREAK_THRESHOLD = 5
_MAX_BACKOFF = 30.0
_min_request_interval = 1.0     # 模块级：测试可置 0

_EM_ULIST_URL = (
    "https://push2.eastmoney.com/api/qt/ulist.np/get"
    "?fltt=2&invt=2&secids={secids}"
    "&fields=f2,f3,f6,f12,f14")
_SINA_HQ_URL = "https://hq.sinajs.cn/list={symbols}"


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _http_get_json(url: str, referer: str = ""):
    headers = {"User-Agent": _UA}
    if referer:
        headers["Referer"] = referer
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=_HTTP_TIMEOUT) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _http_get_bytes(url: str, referer: str = "") -> bytes:
    headers = {"User-Agent": _UA, "Referer": referer}
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=_HTTP_TIMEOUT) as resp:
        return resp.read()


def _to_float(value):
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return v if v == v else None


class SnapshotProvider:
    """get_snapshots(codes) -> {obid: {'last_price','preclose','name',
    'volume','amount','ts','stale','age_sec'}}。"""

    def __init__(self, batch_size: int = 50):
        self.batch_size = max(1, min(int(batch_size), 80))
        self._lock = threading.Lock()
        self._last_request_ts = 0.0
        self._backoff = 0.0
        self._consecutive_failures = 0
        self._breaker_open = False
        self._last_good: dict[str, dict] = {}    # obid -> snapshot（含 ts）

    # ---------- 限频/退避 ----------

    def _throttle(self):
        wait = max(_min_request_interval, self._backoff)
        delta = time.monotonic() - self._last_request_ts
        if delta < wait:
            time.sleep(wait - delta)
        self._last_request_ts = time.monotonic()

    def _note_success(self):
        self._consecutive_failures = 0
        self._backoff = 0.0

    def _note_failure(self, errors: list[str]):
        self._consecutive_failures += 1
        self._backoff = min(_MAX_BACKOFF,
                            max(self._backoff, 1.0) * 2 if self._backoff else 2.0)
        if self._consecutive_failures >= _CIRCUIT_BREAK_THRESHOLD:
            self._breaker_open = True
            logger.warning("snapshot provider circuit breaker open after %d"
                           " consecutive failures", self._consecutive_failures)

    # ---------- 上游解析 ----------

    def _fetch_eastmoney(self, batch: list[str]) -> dict[str, dict]:
        secids = ",".join(to_eastmoney_secid(c) for c in batch)
        payload = _http_get_json(
            _EM_ULIST_URL.format(secids=secids),
            referer="https://quote.eastmoney.com/")
        diff = ((payload or {}).get("data") or {}).get("diff") or []
        by_code = {}
        for item in diff:
            code = str(item.get("f12") or "")
            if not code:
                continue
            by_code[code] = item
        out = {}
        for obid in batch:
            code = to_sina_symbol(obid)[2:]
            item = by_code.get(code)
            if not item:
                continue
            price = _to_float(item.get("f2"))
            if price is None or price <= 0:
                continue    # 停牌 f2='-'
            out[obid] = {
                "last_price": price,
                "preclose": None,
                "name": str(item.get("f14") or obid),
                "volume": None,
                "amount": _to_float(item.get("f6")),
            }
        return out

    def _fetch_sina(self, batch: list[str]) -> dict[str, dict]:
        symbols = ",".join(to_sina_symbol(c) for c in batch)
        raw = _http_get_bytes(_SINA_HQ_URL.format(symbols=symbols),
                              referer="https://finance.sina.com.cn")
        text = raw.decode("gbk", errors="replace")
        out = {}
        for line in text.splitlines():
            # 形态：var hq_str_sh600519="a,b,c,...";
            if "=" not in line or '"' not in line:
                continue
            symbol = line.split("hq_str_")[-1].split("=")[0].strip()
            body = line.split('"')[1] if '"' in line else ""
            parts = body.split(",")
            if len(parts) < 10 or not symbol:
                continue
            obid = symbol[2:] + (".XSHG" if symbol.startswith("sh")
                                 else ".XSHE")
            price = _to_float(parts[3])
            if price is None:
                continue
            out[obid] = {
                "last_price": price,
                "preclose": _to_float(parts[2]),
                "name": parts[0],
                "volume": _to_float(parts[8]),
                "amount": _to_float(parts[9]),
            }
        return out

    # ---------- 对外 ----------

    def get_snapshots(self, codes: list[str]) -> dict[str, dict]:
        codes = [str(c).strip() for c in (codes or []) if str(c).strip()]
        if not codes:
            return {}
        now_ts = time.monotonic()
        if self._breaker_open and self._last_good:
            return self._stale_view(codes, now_ts)
        if self._breaker_open:
            raise RuntimeError("快照源熔断中且无历史快照")

        errors = []
        fetched: dict[str, dict] = {}
        with self._lock:
            for i in range(0, len(codes), self.batch_size):
                batch = codes[i:i + self.batch_size]
                self._throttle()
                for name, fetcher in (("eastmoney", self._fetch_eastmoney),
                                      ("sina", self._fetch_sina)):
                    try:
                        got = fetcher(batch)
                        for obid, snap in got.items():
                            fetched[obid] = snap
                        break
                    except Exception as exc:  # noqa: BLE001 — 备源降级
                        errors.append(f"{name}[{batch[0]}..]: {exc}")
                        logger.warning("snapshot fetch %s failed: %s",
                                       name, exc)
                else:
                    continue
        missing = [c for c in codes if c not in fetched]
        if fetched:
            self._note_success()
            for obid, snap in list(fetched.items()):
                # 补 ts/stale/age_sec 后同时回写 fetched 与 _last_good
                # （计划原文只把富化副本存 _last_good，返回值缺 stale 键）
                snap = dict(snap)
                snap.update({"ts": _now_iso(), "stale": False, "age_sec": 0.0,
                             "_mono_ts": now_ts})
                self._last_good[obid] = dict(snap)
                # M-3: 返回值不暴露内部单调钟键（与 _stale_view 剥离 _ 前缀对称）
                snap.pop("_mono_ts", None)
                fetched[obid] = snap
        if missing:
            if not fetched:
                self._note_failure(errors)
                if self._last_good:
                    return self._stale_view(missing, now_ts)
                raise RuntimeError(
                    f"快照源均不可用: {'; '.join(errors[:4])}")
            # 部分缺失（单代码无报价）→ 用 stale 值补缺并标记
            # （复用 _stale_view：带 stale=True/age_sec， runner 据此拒撮合）
            fetched.update(self._stale_view(missing, now_ts))
        return fetched

    def _stale_view(self, codes: list[str], now_ts: float) -> dict[str, dict]:
        out = {}
        for obid in codes:
            snap = self._last_good.get(obid)
            if not snap:
                continue
            item = {k: v for k, v in snap.items() if not k.startswith("_")}
            item["stale"] = True
            item["age_sec"] = round(now_ts - snap.get("_mono_ts", now_ts), 1)
            out[obid] = item
        return out
