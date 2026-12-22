# -*- coding: utf-8 -*-
"""免费行情日线取数：腾讯 → 新浪 → 东财 逐级回退。

背景：免费 rqalpha bundle 每月 1 号发布、数据只覆盖到上个月末（见
bundle_sync.py 规格说明），「今天」与「上月末」之间的缺口只能靠免费三方源
补。本模块定位是**行情查询/核对**：三方源的复权因子、停牌、退市股口径与
官方 bundle 不一致，不得直接喂回测（回测路径只认 data_bundle_path）。

- 腾讯 web.ifzq.gtimg.cn：股票+指数，前复权/不复权（fqkline）；
- 新浪 quotes.sina.cn：仅不复权（getKLineData 最近 N 根，再按日期窗过滤）；
- 东财 push2his.eastmoney.com：股票+指数，字段最全；线上观测时好时坏，
  回退序放最后。

纯 urllib 实现、零新增依赖；symbol 白名单校验（6 位代码 + 可选 sh/sz/bj
前缀）防 URL 拼接夹带。行序契约：腾讯/东财 kline 均为 [date, open, close,
high, low, volume, ...]，high/low 在 3/4 位——历史踩过 3/4 位接反的坑，
test_market_data_free_quote 钉死映射。
"""
import json
import re
import urllib.request

USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)"
SOURCES = ("tencent", "sina", "eastmoney")
ADJUSTMENTS = ("qfq", "none")
_SYMBOL_RE = re.compile(r"^(?:(sh|sz|bj))?(\d{6})$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class FreeQuoteError(RuntimeError):
    """全部免费源不可用（逐源错误已聚合进消息）。"""


def _validate(symbol, start, end, adjust):
    m = _SYMBOL_RE.match((symbol or "").strip())
    if not m:
        raise ValueError("symbol 须为 6 位代码或带 sh/sz/bj 前缀: %r" % (symbol,))
    market, code = m.group(1), m.group(2)
    if not market:
        market = "sh" if code.startswith("6") else ("sz" if code[0] in "03" else "bj")
    for d in (start, end):
        if not _DATE_RE.match(d or ""):
            raise ValueError("日期须为 YYYY-MM-DD: %r" % (d,))
    if start > end:
        raise ValueError("start_date 不得晚于 end_date")
    if adjust not in ADJUSTMENTS:
        raise ValueError("adjust 仅支持 qfq / none")
    return market, code


def _get_json(url, timeout=10):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _row(date, open_, high, low, close, volume):
    return {
        "date": date,
        "open": float(open_),
        "high": float(high),
        "low": float(low),
        "close": float(close),
        "volume": float(volume),
    }


def fetch_tencent(market, code, start, end, adjust):
    fq = "qfq" if adjust == "qfq" else ""
    url = (
        "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get"
        "?param=%s%s,day,%s,%s,600,%s" % (market, code, start, end, fq)
    )
    node = _get_json(url)["data"][market + code]
    rows = node.get("qfqday") or node.get("day") or []
    # 行形状 [date, open, close, high, low, volume, ...]
    return [_row(r[0], r[1], r[3], r[4], r[2], r[5]) for r in rows]


def fetch_sina(market, code, start, end):
    url = (
        "https://quotes.sina.cn/cn/api/json_v2.php/CN_MarketDataService.getKLineData"
        "?symbol=%s%s&scale=240&ma=no&datalen=600" % (market, code)
    )
    out = []
    for r in _get_json(url):
        if start <= r["day"] <= end:
            out.append(_row(r["day"], r["open"], r["high"], r["low"], r["close"], r["volume"]))
    return out


def fetch_eastmoney(market, code, start, end, adjust):
    secid = ("1." if market == "sh" else "0.") + code
    fqt = {"none": "0", "qfq": "1"}[adjust]
    url = (
        "https://push2his.eastmoney.com/api/qt/stock/kline/get"
        "?secid=%s&fields1=f1,f2,f3&fields2=f51,f52,f53,f54,f55,f56"
        "&klt=101&fqt=%s&beg=%s&end=%s"
        % (secid, fqt, start.replace("-", ""), end.replace("-", ""))
    )
    data = _get_json(url).get("data") or {}
    out = []
    for line in data.get("klines") or []:
        p = line.split(",")
        # kline 字段序 [date, open, close, high, low, volume]
        out.append(_row(p[0], p[1], p[3], p[4], p[2], p[5]))
    return out


def fetch_daily(symbol, start, end, adjust="qfq"):
    """按 SOURCES 顺序取日线；返回 {"source": 命中源, "rows": [...]（按日期升序）}。"""
    market, code = _validate(symbol, start, end, adjust)
    errors = []
    for name in SOURCES:
        try:
            if name == "tencent":
                rows = fetch_tencent(market, code, start, end, adjust)
            elif name == "sina":
                if adjust == "qfq":
                    errors.append("sina 无复权数据")
                    continue
                rows = fetch_sina(market, code, start, end)
            else:
                rows = fetch_eastmoney(market, code, start, end, adjust)
            if rows:
                rows.sort(key=lambda r: r["date"])
                return {"source": name, "rows": rows}
            errors.append("%s 空结果" % name)
        except Exception as exc:  # 上游源抖动是常态：记一笔换下一级
            errors.append("%s %s: %s" % (name, type(exc).__name__, str(exc)[:80]))
    raise FreeQuoteError("免费行情源全部不可用: " + " | ".join(errors))
