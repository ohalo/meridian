# -*- coding: utf-8 -*-
"""A3a：指数/行业成分快照的时点过滤测试。

get_index_stocks/get_industry_stocks 的本地数据源是「当前成分快照」；
回测历史日期直接使用时，未上市（如 001248 华润新能源 2026-07-02 上市）
或已退市股票会漏进股票池 → rqalpha is_active_instrument 拒绝 → 整个
run 崩溃。csindex 源 include_date 为 NULL，原有纳入日期过滤失效。
修复：按查询日（或 context.now）用 bundle 上市/退市日期过滤。
"""
import os
import sys
import tempfile
import unittest
from datetime import date as _date, datetime as _datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.batch import jq_compat  # noqa: E402
from app.batch import jq_local_data as jd  # noqa: E402

# 合成成分快照（include_date 全 NULL，模拟 csindex 源的泄漏路径）
_SNAP = "2026-12-15"
SNAPSHOT_ROWS = [
    ("000985", _SNAP, "600000", "浦发银行", None),    # 2005 上市 → 保留
    ("000985", _SNAP, "001248", "华润新能源", None),  # 2026-07-02 上市 → 排除
    ("000985", _SNAP, "600999", "某退市股", None),    # 2026-02-15 退市 → 排除
    ("000985", _SNAP, "999998", "bundle外股票", None),  # 不在 bundle → 排除
]

BUNDLE_DATES = {
    "600000.XSHG": (_date(2005, 1, 1), None),
    "001248.XSHE": (_date(2026, 7, 2), None),
    "600999.XSHG": (_date(2001, 1, 1), _date(2026, 2, 15)),
}


class IndexSnapshotPointInTimeTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._env = patch.dict(os.environ, {
            "JQ_LOCAL_DATA_DB": str(Path(self._tmp.name) / "jq.sqlite3")})
        self._env.start()
        self.conn = jd._connect()
        self.conn.executemany(
            "INSERT OR REPLACE INTO index_constituents"
            " (index_code, snapshot_date, code, name, include_date)"
            " VALUES (?,?,?,?,?)",
            SNAPSHOT_ROWS)
        self.conn.commit()
        rt = jq_compat.JQRuntime("pass")
        rt._context = SimpleNamespace(now=_datetime(2026, 3, 1, 15, 0))
        self.rt = rt

    def tearDown(self):
        self.conn.close()
        self._env.stop()
        self._tmp.cleanup()

    def _call(self, *args, **kwargs):
        with patch.object(jd, "ensure_index_snapshot", lambda *a, **k: None), \
                patch.object(jq_compat, "_bundle_instrument_dates",
                             lambda: BUNDLE_DATES):
            return self.rt.get_index_stocks(*args, **kwargs)

    def test_date_param_filters_unlisted_and_delisted(self):
        # 查询日 2026-03-01：只留已上市且未退市的 600000
        result = self._call("000985.XSHG", date="2026-03-01")
        self.assertEqual(result, ["600000.XSHG"])

    def test_no_date_uses_context_now(self):
        # 不带 date：用 context.now（回测当前日期）过滤
        result = self._call("000985.XSHG")
        self.assertEqual(result, ["600000.XSHG"])

    def test_date_before_listing_excludes_newly_listed(self):
        # 查询日早于 001248 上市日（即使带纳入日期也拦不住的路径）
        result = self._call("000985.XSHG", date="2026-01-05")
        self.assertNotIn("001248.XSHE", result)
        self.assertIn("600000.XSHG", result)

    def test_industry_stocks_delegates_same_filter(self):
        with patch.object(jd, "ensure_index_snapshot", lambda *a, **k: None), \
                patch.object(jq_compat, "_bundle_instrument_dates",
                             lambda: BUNDLE_DATES):
            result = self.rt.get_industry_stocks("000985", date="2026-03-01")
        self.assertEqual(result, ["600000.XSHG"])

    def test_all_filtered_out_raises_clear_error(self):
        # 快照全部被时点过滤 → 明确报错（而非静默空股票池）
        self.conn.execute("DELETE FROM index_constituents WHERE code='600000'")
        self.conn.commit()
        with self.assertRaises(RuntimeError):
            self._call("000985.XSHG", date="2026-03-01")


class GetIndexWeightsTestCase(unittest.TestCase):
    """get_index_weights：聚宽标准 API（DataFrame index=聚宽代码，列 weight）。

    中证系有官方权重；缺失权重回退等分（WARNING）。
    """

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._env = patch.dict(os.environ, {
            "JQ_LOCAL_DATA_DB": str(Path(self._tmp.name) / "jq.sqlite3")})
        self._env.start()
        conn = jd._connect()
        conn.executemany(
            "INSERT INTO index_constituents"
            " (index_code, snapshot_date, code, name, include_date, weight)"
            " VALUES (?,?,?,?,?,?)",
            [("000985", "2026-12-15", "600000", "浦发银行", None, 60.0),
             ("000985", "2026-12-15", "000001", "平安银行", None, None)])
        conn.commit()
        self.conn = conn
        rt = jq_compat.JQRuntime("pass")
        rt._context = SimpleNamespace(now=_datetime(2026, 3, 1, 15, 0))
        self.rt = rt
        self.bundle_dates = {
            "600000.XSHG": (_date(2005, 1, 1), None),
            "000001.XSHE": (_date(1991, 1, 1), None),
        }

    def tearDown(self):
        self.conn.close()
        self._env.stop()
        self._tmp.cleanup()

    def test_weights_frame_shape_and_fallback(self):
        with patch.object(jd, "ensure_index_snapshot", lambda *a, **k: None), \
                patch.object(jd, "ensure_index_weights",
                             lambda *a, **k: False), \
                patch.object(jq_compat, "_bundle_instrument_dates",
                             lambda: self.bundle_dates):
            df = self.rt.get_index_weights("000985.XSHG")
        self.assertEqual(sorted(df.index.tolist()),
                         ["000001.XSHE", "600000.XSHG"])
        self.assertIn("weight", df.columns)
        self.assertAlmostEqual(df.loc["600000.XSHG", "weight"], 60.0)
        # 000001 无官方权重 → 等分回退（2 只 → 0.5）
        self.assertAlmostEqual(df.loc["000001.XSHE", "weight"], 0.5)


if __name__ == "__main__":
    unittest.main()