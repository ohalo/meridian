# -*- coding: utf-8 -*-
"""快照 provider：多代码合并请求、东财主/新浪备、限频退避、熔断、stale 回退。"""
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

_EM_PAYLOAD = {"data": {"diff": [
    {"f2": 10.15, "f3": 1.2, "f6": 1.2e7, "f12": "600519", "f14": "贵州茅台"},
    {"f2": 5.05, "f3": -0.3, "f6": 3.0e6, "f12": "510300", "f14": "沪深300ETF"},
]}}
# 新浪 hq_str 格式：名称,今开,昨收,现价,最高,最低,...,成交量(股),成交额(元),日期,时间
_SINA_TEXT = (
    'var hq_str_sh600519="贵州茅台,1500.00,1502.00,1505.00,1510.00,'
    '1495.00,1504.99,1505.00,30000,4.5e+09,1504.99,100,1505.00,200,'
    '0,0,0,0,0,0,2026-12-15,14:59:59,00";\n'
    'var hq_str_sh510300="沪深300ETF,3.98,3.99,4.01,4.02,3.97,4.01,'
    '4.01,8000000,3.2e+07,4.01,9000,4.00,8000,0,0,0,0,0,0,'
    '2026-12-15,14:59:59,00";\n'
)


class SnapshotProviderTestCase(unittest.TestCase):
    def setUp(self):
        import app.paper.snapshot_provider as sp
        self.sp = sp
        sp._min_request_interval = 0.0   # 测试免限频等待
        # 退避封顶置零：熔断用例连败 5 次会指数退避 sleep ~30s；
        # 测试断言不涉及退避值本身，置零保持「测试免等待」意图。
        sp._MAX_BACKOFF = 0.0

    def _provider(self):
        return self.sp.SnapshotProvider()

    def test_eastmoney_primary(self):
        calls = []

        def fake_json(url, referer=""):
            calls.append(url)
            return dict(_EM_PAYLOAD)

        self.sp._http_get_json = fake_json
        # M-2: 主源序钉住——东财成功不得触备源；离线假红防护（误触即炸）
        self.sp._http_get_bytes = lambda url, referer="": (
            _ for _ in ()).throw(OSError("sina must not be called"))
        try:
            snaps = self._provider().get_snapshots(
                ["600519.XSHG", "510300.XSHG"])
            self.assertEqual(snaps["600519.XSHG"]["last_price"], 10.15)
            self.assertEqual(snaps["600519.XSHG"]["name"], "贵州茅台")
            self.assertEqual(snaps["510300.XSHG"]["last_price"], 5.05)
            self.assertFalse(snaps["600519.XSHG"]["stale"])
            # M-3: 新鲜快照不暴露内部单调钟键（与 stale 路径剥离对称）
            self.assertNotIn("_mono_ts", snaps["600519.XSHG"])
            self.assertEqual(len(calls), 1)   # 多代码合并单请求
            self.assertIn("secids=1.600519", calls[0])
            # 510300 为沪市 ETF → to_eastmoney_secid 映射 1.510300（计划原文
            # 误写 0.510300，与仓库 data_provider.to_eastmoney_secid 冲突）
            self.assertIn("1.510300", calls[0])
        finally:
            import importlib
            importlib.reload(self.sp)

    def test_sina_fallback_and_gbk_parse(self):
        def fake_json(url, referer=""):
            raise OSError("em down")

        def fake_text(url, referer=""):
            return _SINA_TEXT.encode("gbk")

        self.sp._http_get_json = fake_json
        self.sp._http_get_bytes = fake_text
        try:
            snaps = self._provider().get_snapshots(["600519", "510300"])
            self.assertAlmostEqual(snaps["600519.XSHG"]["last_price"],
                                   1505.00)
            self.assertEqual(snaps["600519.XSHG"]["preclose"], 1502.00)
            self.assertAlmostEqual(snaps["510300.XSHG"]["last_price"], 4.01)
        finally:
            import importlib
            importlib.reload(self.sp)

    def test_stale_fallback_on_total_failure(self):
        state = {"ok": True}

        def fake_json(url, referer=""):
            if state["ok"]:
                return dict(_EM_PAYLOAD)
            raise OSError("down")

        self.sp._http_get_json = fake_json
        # sina 备源同样掐死（不 patch 会打真实网络 → stale=False 假失败）
        self.sp._http_get_bytes = lambda url, referer="": (
            _ for _ in ()).throw(OSError("down"))
        try:
            p = self._provider()
            p.get_snapshots(["600519.XSHG"])
            state["ok"] = False
            snaps = p.get_snapshots(["600519.XSHG"])
            # 双源全失败但有上次成功值 → stale 回退（runner 决定拒撮合阈值）
            self.assertTrue(snaps["600519.XSHG"]["stale"])
            self.assertEqual(snaps["600519.XSHG"]["last_price"], 10.15)
        finally:
            import importlib
            importlib.reload(self.sp)

    def test_partial_missing_backfills_stale(self):
        # I-1: 部分缺失（东财只回一代码）→ 另一代码用 _last_good 补缺，
        # 必带 stale=True 标记与旧值（变异「直接引用不标记」必须红）。
        state = {"full": True}

        def fake_json(url, referer=""):
            if state["full"]:
                return dict(_EM_PAYLOAD)
            partial = dict(_EM_PAYLOAD["data"]["diff"][0])
            partial["f2"] = 10.50        # 600519 新鲜价与首次不同，钉住来源
            return {"data": {"diff": [partial]}}

        self.sp._http_get_json = fake_json
        self.sp._http_get_bytes = lambda url, referer="": (
            _ for _ in ()).throw(OSError("backup must not be called"))
        try:
            p = self._provider()
            p.get_snapshots(["600519.XSHG", "510300.XSHG"])
            state["full"] = False
            snaps = p.get_snapshots(["600519.XSHG", "510300.XSHG"])
            self.assertFalse(snaps["600519.XSHG"]["stale"])
            self.assertAlmostEqual(snaps["600519.XSHG"]["last_price"], 10.50)
            self.assertTrue(snaps["510300.XSHG"]["stale"])
            # 旧值 = 上次成功快照价 5.05（本次响应根本没有该代码）
            self.assertAlmostEqual(snaps["510300.XSHG"]["last_price"], 5.05)
        finally:
            import importlib
            importlib.reload(self.sp)

    def test_circuit_breaker(self):
        urls = []

        def fake_json(url, referer=""):
            urls.append(url)
            raise OSError("x")

        def fake_bytes(url, referer=""):
            urls.append(url)
            raise OSError("x")

        self.sp._http_get_json = fake_json
        self.sp._http_get_bytes = fake_bytes
        try:
            p = self._provider()
            for _ in range(self.sp._CIRCUIT_BREAK_THRESHOLD):
                with self.assertRaises(RuntimeError):
                    p.get_snapshots(["600519.XSHG"])
            self.assertTrue(p._breaker_open)
            # M-1: 熔断打开且无历史快照 → 直接 raise，零网络调用
            n = len(urls)
            with self.assertRaises(RuntimeError):
                p.get_snapshots(["600519.XSHG"])
            self.assertEqual(len(urls), n)
        finally:
            import importlib
            importlib.reload(self.sp)

    def test_breaker_open_stale_no_network(self):
        # M-1: 熔断打开但有上次成功快照 → 跳过网络直返 stale（URL 计数钉住）
        state = {"ok": True}
        urls = []

        def fake_json(url, referer=""):
            urls.append(url)
            if state["ok"]:
                return dict(_EM_PAYLOAD)
            raise OSError("down")

        def fake_bytes(url, referer=""):
            urls.append(url)
            raise OSError("down")

        self.sp._http_get_json = fake_json
        self.sp._http_get_bytes = fake_bytes
        try:
            p = self._provider()
            p.get_snapshots(["600519.XSHG"])   # 成功 → _last_good 有值
            # T3-M-5: age_sec 数值钉——_stale_view 按 _mono_ts 差值计算，
            # 回拨 5s（注入与断言间无网络等待，熔断路径 age ≈ 5s）
            p._last_good["600519.XSHG"]["_mono_ts"] = time.monotonic() - 5
            state["ok"] = False
            for _ in range(self.sp._CIRCUIT_BREAK_THRESHOLD):
                snaps = p.get_snapshots(["600519.XSHG"])
                # 双源失败但有历史值 → stale 回退（不抛，熔断计数累积）
                self.assertTrue(snaps["600519.XSHG"]["stale"])
            self.assertTrue(p._breaker_open)
            # 熔断打开 → 完全跳过网络：URL 计数不再增长
            n = len(urls)
            snaps = p.get_snapshots(["600519.XSHG"])
            self.assertEqual(len(urls), n)
            self.assertTrue(snaps["600519.XSHG"]["stale"])
            self.assertEqual(snaps["600519.XSHG"]["last_price"], 10.15)
            # T3-M-5: age_sec ≈ 5s（注入回拨 5s；4.5-5.5 容差窗）
            self.assertTrue(
                4.5 <= snaps["600519.XSHG"]["age_sec"] <= 5.5,
                f"age_sec={snaps['600519.XSHG']['age_sec']} 偏离注入回拨 5s")
        finally:
            import importlib
            importlib.reload(self.sp)

    def test_batch_split_over_50(self):
        seen = []

        def fake_json(url, referer=""):
            seen.append(url)
            return {"data": {"diff": []}}

        self.sp._http_get_json = fake_json
        # M-2: 备源离线假红防护（本用例东财恒成功返回空 diff，bytes 必不被触）
        self.sp._http_get_bytes = lambda url, referer="": (
            _ for _ in ()).throw(OSError("sina must not be called"))
        try:
            codes = [f"60{i:04d}.XSHG" for i in range(120)]
            with self.assertRaises(Exception):
                # diff 为空 → 全代码无报价 → RuntimeError（无 stale）
                self._provider().get_snapshots(codes)
            self.assertEqual(len(seen), 3)   # 120 代码 → 3 批（每批 <=50）
        finally:
            import importlib
            importlib.reload(self.sp)


@unittest.skipUnless(os.environ.get("PAPER_LIVE_NET") == "1",
                     "真实网络验证需 PAPER_LIVE_NET=1（手动执行）")
class SnapshotProviderLiveTestCase(unittest.TestCase):
    def test_live_eastmoney(self):
        from app.paper.snapshot_provider import SnapshotProvider
        snaps = SnapshotProvider().get_snapshots(["000300.XSHG", "510300.XSHG"])
        self.assertTrue(all(s.get("last_price") for s in snaps.values()))

    def test_live_sina(self):
        import app.paper.snapshot_provider as sp
        orig = sp._http_get_json
        sp._http_get_json = lambda url, referer="": (_ for _ in ()
                                                     ).throw(OSError("force sina"))
        try:
            snaps = sp.SnapshotProvider().get_snapshots(["510300"])
            self.assertTrue(snaps["510300.XSHG"]["last_price"])
        finally:
            sp._http_get_json = orig


if __name__ == "__main__":
    unittest.main()
