# -*- coding: utf-8 -*-
"""free_quote 免费行情取数模块 + /api/market-data/free-quote 接口。

钉：①symbol/日期白名单校验（防 URL 拼接夹带）；②腾讯/东财 kline 行序
[date, open, close, high, low, volume] 的 high/low 映射（3/4 位接反是历史
真实坑）；③回退序：首源抛错→次源、qfq 跳过新浪；④全源失败聚合消息；
⑤接口 400/502/200 信封。零真实网络：源函数/urlopen 全部 patch。
"""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from flask import Flask

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.api.market_data_api import bp_market_data  # noqa: E402
from app.market_data import free_quote  # noqa: E402

TX_PAYLOAD = {
    "data": {
        "sz000001": {
            "qfqday": [
                ["2026-12-01", "12.16", "12.16", "12.25", "12.06", "1153772"],
                ["2026-12-02", "12.11", "12.11", "12.16", "12.04", "1216819"],
            ]
        }
    }
}
EM_PAYLOAD = {
    "data": {
        "klines": ["2026-12-01,12.16,12.16,12.25,12.06,1153772,0.5"]
    }
}


class ValidateTests(unittest.TestCase):
    def test_symbol_garbage_rejected(self):
        for bad in ("", "1;DROP", "00001", "sh000001x", "00000 1"):
            with self.assertRaises(ValueError):
                free_quote.fetch_daily(bad, "2026-12-01", "2026-12-18")

    def test_market_inference(self):
        self.assertEqual(free_quote._validate("600519", "2026-12-01", "2026-12-18", "qfq"), ("sh", "600519"))
        self.assertEqual(free_quote._validate("000001", "2026-12-01", "2026-12-18", "qfq"), ("sz", "000001"))
        self.assertEqual(free_quote._validate("sh000300", "2026-12-01", "2026-12-18", "qfq"), ("sh", "000300"))

    def test_date_and_adjust_rejected(self):
        with self.assertRaises(ValueError):
            free_quote.fetch_daily("000001", "2026/12/01", "2026-12-18")
        with self.assertRaises(ValueError):
            free_quote.fetch_daily("000001", "2026-12-18", "2026-12-01")
        with self.assertRaises(ValueError):
            free_quote.fetch_daily("000001", "2026-12-01", "2026-12-18", "hfq")


class MappingTests(unittest.TestCase):
    def test_tencent_high_low_mapping(self):
        with patch.object(free_quote, "_get_json", return_value=TX_PAYLOAD):
            rows = free_quote.fetch_tencent("sz", "000001", "2026-12-01", "2026-12-02", "qfq")
        self.assertEqual(rows[0]["open"], 12.16)
        self.assertEqual(rows[0]["high"], 12.25)
        self.assertEqual(rows[0]["low"], 12.06)
        self.assertEqual(rows[0]["close"], 12.16)
        self.assertEqual(rows[0]["volume"], 1153772.0)

    def test_eastmoney_high_low_mapping(self):
        with patch.object(free_quote, "_get_json", return_value=EM_PAYLOAD):
            rows = free_quote.fetch_eastmoney("sz", "000001", "2026-12-01", "2026-12-01", "qfq")
        self.assertEqual(rows[0]["high"], 12.25)
        self.assertEqual(rows[0]["low"], 12.06)
        self.assertEqual(rows[0]["close"], 12.16)


class FallbackTests(unittest.TestCase):
    def test_first_source_failure_falls_through(self):
        with patch.object(free_quote, "fetch_tencent", side_effect=RuntimeError("tx down")), \
             patch.object(free_quote, "fetch_sina", side_effect=RuntimeError("sina down")), \
             patch.object(free_quote, "fetch_eastmoney", return_value=EM_PAYLOAD["data"]["klines"] and [
                 {"date": "2026-12-01", "open": 1.0, "high": 2.0, "low": 0.5, "close": 1.5, "volume": 10.0}]):
            out = free_quote.fetch_daily("000001", "2026-12-01", "2026-12-18", "none")
        self.assertEqual(out["source"], "eastmoney")

    def test_qfq_skips_sina(self):
        calls = []
        with patch.object(free_quote, "fetch_tencent", side_effect=RuntimeError("tx down")), \
             patch.object(free_quote, "fetch_sina", side_effect=lambda *a, **k: calls.append("sina") or []), \
             patch.object(free_quote, "fetch_eastmoney", return_value=[
                 {"date": "2026-12-01", "open": 1.0, "high": 2.0, "low": 0.5, "close": 1.5, "volume": 10.0}]):
            free_quote.fetch_daily("000001", "2026-12-01", "2026-12-18", "qfq")
        self.assertEqual(calls, [])  # qfq 不该问新浪（无复权数据）

    def test_all_sources_fail_aggregates(self):
        with patch.object(free_quote, "fetch_tencent", side_effect=RuntimeError("tx")), \
             patch.object(free_quote, "fetch_sina", return_value=[]), \
             patch.object(free_quote, "fetch_eastmoney", side_effect=RuntimeError("em")):
            with self.assertRaises(free_quote.FreeQuoteError) as ctx:
                free_quote.fetch_daily("000001", "2026-12-01", "2026-12-18", "none")
        self.assertIn("tencent", str(ctx.exception))
        self.assertIn("eastmoney", str(ctx.exception))


class EndpointTests(unittest.TestCase):
    def setUp(self):
        app = Flask(__name__)
        app.config["TESTING"] = True
        app.register_blueprint(bp_market_data)
        self.client = app.test_client()

    def test_invalid_symbol_400(self):
        resp = self.client.get("/api/market-data/free-quote?symbol=bad&start=2026-12-01&end=2026-12-18")
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.get_json()["error"]["code"], "INVALID_ARGUMENT")

    def test_all_fail_502_envelope(self):
        with patch.object(free_quote, "fetch_daily", side_effect=free_quote.FreeQuoteError("boom")):
            resp = self.client.get("/api/market-data/free-quote?symbol=000001&start=2026-12-01&end=2026-12-18")
        self.assertEqual(resp.status_code, 502)
        self.assertEqual(resp.get_json()["error"]["code"], "UPSTREAM_UNAVAILABLE")

    def test_ok_200_shape(self):
        rows = [{"date": "2026-12-01", "open": 1.0, "high": 2.0, "low": 0.5, "close": 1.5, "volume": 10.0}]
        with patch.object(free_quote, "fetch_daily", return_value={"source": "tencent", "rows": rows}):
            resp = self.client.get("/api/market-data/free-quote?symbol=000001&start=2026-12-01&end=2026-12-18&adjust=qfq")
        self.assertEqual(resp.status_code, 200)
        body = resp.get_json()
        self.assertTrue(body["ok"])
        self.assertEqual(body["source"], "tencent")
        self.assertEqual(body["rows"], rows)


if __name__ == "__main__":
    unittest.main()
