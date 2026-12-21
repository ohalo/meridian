# -*- coding: utf-8 -*-
"""jq_local_data 本地数据层测试：申万指数成分（旧代码→2021 修订后继映射）。

申万 2021 行业分类修订把「采掘 801020」拆分为「煤炭 801950」+「石油石化
801960」，官网成分接口对 801020 返回空（akshare 解析抛 KeyError）。
兼容层需将旧代码映射到后继指数成分合并，而不是让整个策略失败。
"""
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.batch import jq_local_data as jd  # noqa: E402


def _sw_df(rows):
    """rows: [(code, name, include_date), ...] → 申万成分接口形态 DataFrame。"""
    return pd.DataFrame(
        [{"证券代码": c, "证券名称": n, "最新权重": 1.0, "计入日期": d}
         for c, n, d in rows])


def _fake_ak(sw_tables, dead_codes=()):
    """假 akshare：sw_tables={code: DataFrame}；dead_codes 模拟官网无数据的旧代码。"""
    mod = types.ModuleType("akshare")

    def index_component_sw(symbol="801001"):
        if symbol in dead_codes:
            # akshare 1.18.x 对空 results 的真实行为：列缺失 KeyError
            raise KeyError(
                "['证券代码', '证券名称', '最新权重', '计入日期'] not in index")
        return sw_tables[symbol]

    mod.index_component_sw = index_component_sw
    return mod


class IndexWeightsTestCase(unittest.TestCase):
    """中证系指数官方权重（index_stock_cons_weight_csindex）回填。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._env = patch.dict(os.environ, {
            "JQ_LOCAL_DATA_DB": str(Path(self._tmp.name) / "jq.sqlite3")})
        self._env.start()
        self.conn = jd._connect()

    def tearDown(self):
        self.conn.close()
        self._env.stop()
        self._tmp.cleanup()

    def _weights(self, index_code="000300"):
        rows = self.conn.execute(
            "SELECT code, weight FROM index_constituents WHERE index_code=?",
            (index_code,)).fetchall()
        return {r[0]: r[1] for r in rows}

    def test_csi_weights_backfilled(self):
        self.conn.executemany(
            "INSERT INTO index_constituents"
            " (index_code, snapshot_date, code, name, include_date)"
            " VALUES (?,?,?,?,?)",
            [("000300", "2026-12-15", "600000", "浦发银行", None),
             ("000300", "2026-12-15", "000001", "平安银行", None)])
        self.conn.commit()
        weight_df = pd.DataFrame({
            "成分券代码": ["600000", "000001", "600519"],  # 600519 不在成分内
            "成分券名称": ["浦发银行", "平安银行", "贵州茅台"],
            "权重": [1.2, 0.5, 3.0]})
        fake = _fake_ak({}, dead_codes=())
        fake.index_stock_cons_weight_csindex = lambda symbol: weight_df
        with patch.object(jd, "_ak", lambda: fake), patch("time.sleep"):
            ok = jd.ensure_index_weights(self.conn, "000300")
        self.assertTrue(ok)
        w = self._weights()
        self.assertAlmostEqual(w["600000"], 1.2)
        self.assertAlmostEqual(w["000001"], 0.5)

    def test_non_csi_source_skipped(self):
        # 399/801 系无免费官方权重源 → False 且不调 akshare
        fake = _fake_ak({}, dead_codes=())

        def _boom(symbol):
            raise AssertionError("must not call akshare for 399xxx")

        fake.index_stock_cons_weight_csindex = _boom
        with patch.object(jd, "_ak", lambda: fake), patch("time.sleep"):
            self.assertFalse(jd.ensure_index_weights(self.conn, "399101"))

    def test_cached_weights_skip_refetch(self):
        self.conn.executemany(
            "INSERT INTO index_constituents"
            " (index_code, snapshot_date, code, name, include_date, weight)"
            " VALUES (?,?,?,?,?,?)",
            [("000300", "2026-12-15", "600000", "浦发银行", None, 1.2)])
        self.conn.commit()
        fake = _fake_ak({}, dead_codes=())

        def _boom(symbol):
            raise AssertionError("cached weights must skip refetch")

        fake.index_stock_cons_weight_csindex = _boom
        with patch.object(jd, "_ak", lambda: fake), patch("time.sleep"):
            self.assertTrue(jd.ensure_index_weights(self.conn, "000300"))


class SwIndexSnapshotTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._env = patch.dict(os.environ, {
            "JQ_LOCAL_DATA_DB": str(Path(self._tmp.name) / "jq.sqlite3")})
        self._env.start()
        # 走 _connect()：建 schema + 尊重 JQ_LOCAL_DATA_DB 环境变量
        self.conn = jd._connect()

    def tearDown(self):
        self.conn.close()
        self._env.stop()
        self._tmp.cleanup()

    def _codes(self, index_code):
        rows = self.conn.execute(
            "SELECT code FROM index_constituents WHERE index_code=?",
            (index_code,)).fetchall()
        return {r[0] for r in rows}

    def test_sw_801020_maps_to_successor_indices(self):
        # 801020（采掘，2021 修订废止）→ 801950（煤炭）+ 801960（石油石化）成分合并
        coal = _sw_df([("601088", "中国神华", "2021-12-13"),
                       ("600188", "兖矿能源", "2021-12-13")])
        oil = _sw_df([("600028", "中国石化", "2021-12-13"),
                      ("601857", "中国石油", "2021-12-13")])
        fake = _fake_ak({"801950": coal, "801960": oil},
                        dead_codes=("801020",))
        with patch.object(jd, "_ak", lambda: fake), \
                patch("time.sleep"):
            jd.ensure_index_snapshot(self.conn, "801020")
        self.assertEqual(
            self._codes("801020"),
            {"601088", "600188", "600028", "601857"})

    def test_sw_801010_direct_fetch_unchanged(self):
        # 未废止的申万代码仍直接拉取，不受映射影响
        nong = _sw_df([("000876", "新希望", "2021-12-13")])
        fake = _fake_ak({"801010": nong})
        with patch.object(jd, "_ak", lambda: fake), \
                patch("time.sleep"):
            jd.ensure_index_snapshot(self.conn, "801010")
        self.assertEqual(self._codes("801010"), {"000876"})
        self.assertEqual(self._codes("801020"), set())

    def test_sw_dead_code_without_mapping_raises_clear_error(self):
        # 无映射的 dead code：报错信息要指明成分拉取失败（而非静默空列表）
        fake = _fake_ak({}, dead_codes=("801999",))
        with patch.object(jd, "_ak", lambda: fake), \
                patch("time.sleep"):
            with self.assertRaises(RuntimeError) as ctx:
                jd.ensure_index_snapshot(self.conn, "801999")
        self.assertIn("801999", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()