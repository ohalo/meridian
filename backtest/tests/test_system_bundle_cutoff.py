# -*- coding: utf-8 -*-
"""bundle 数据截止日：bundle_sync.get_local_coverage_end + /api/system/bundle-cutoff。

钉：①标记→截止日换算（发布月-1 的月末，含跨年 202701→2026-12-31）；
②无标记→None（优雅降级，不臆测）；③接口信封 ok/cutoff，计算抛错→
cutoff=null 不 500。零真实 bundle 目录：get_bundle_path patch 到 tmpdir。
"""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from flask import Flask

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.api.system_api import bp_system  # noqa: E402
from app.market_data import bundle_sync  # noqa: E402


class CoverageEndTests(unittest.TestCase):
    def _with_marker(self, value):
        import tempfile
        tmp = Path(tempfile.mkdtemp())
        if value is not None:
            (tmp / bundle_sync._MARKER_NAME).write_text(value, encoding="utf-8")
        return tmp

    def test_month_before_release_month(self):
        with patch.object(bundle_sync, "get_bundle_path", return_value=self._with_marker("202612")):
            self.assertEqual(bundle_sync.get_local_coverage_end(), "2026-11-30")

    def test_year_boundary(self):
        with patch.object(bundle_sync, "get_bundle_path", return_value=self._with_marker("202701")):
            self.assertEqual(bundle_sync.get_local_coverage_end(), "2026-12-31")

    def test_leap_year_february(self):
        with patch.object(bundle_sync, "get_bundle_path", return_value=self._with_marker("202403")):
            self.assertEqual(bundle_sync.get_local_coverage_end(), "2024-02-29")

    def test_no_marker_returns_none(self):
        with patch.object(bundle_sync, "get_bundle_path", return_value=self._with_marker(None)):
            self.assertIsNone(bundle_sync.get_local_coverage_end())

    def test_garbage_marker_returns_none(self):
        with patch.object(bundle_sync, "get_bundle_path", return_value=self._with_marker("abc")):
            self.assertIsNone(bundle_sync.get_local_coverage_end())


class EndpointTests(unittest.TestCase):
    def setUp(self):
        app = Flask(__name__)
        app.config["TESTING"] = True
        app.register_blueprint(bp_system)
        self.client = app.test_client()

    def test_cutoff_value(self):
        with patch.object(bundle_sync, "get_local_coverage_end", return_value="2026-11-30"):
            resp = self.client.get("/api/system/bundle-cutoff")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json(), {"ok": True, "cutoff": "2026-11-30"})

    def test_no_marker_null(self):
        with patch.object(bundle_sync, "get_local_coverage_end", return_value=None):
            resp = self.client.get("/api/system/bundle-cutoff")
        self.assertEqual(resp.get_json()["cutoff"], None)

    def test_computation_error_degrades_to_null(self):
        with patch.object(bundle_sync, "get_local_coverage_end", side_effect=RuntimeError("boom")):
            resp = self.client.get("/api/system/bundle-cutoff")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json(), {"ok": True, "cutoff": None})


if __name__ == "__main__":
    unittest.main()
