# -*- coding: utf-8 -*-
"""GET /api/system/bundle-status：就绪态零网络、总量探测不占请求线程。

钉住两件实测抓到的事（前端首航被拖 5s、离线/NAS 下端点可挂 2 分钟以上）：
① bundle 就绪后不再走任何总量解析/探测路径；
② 未就绪时探测在守护线程里跑，请求线程立即返回"总量未知"形态。
"""

import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from flask import Flask

from app.api import system_api
from app.api.system_api import bp_system


def _make_bundle(root: Path, name: str, *, ready: bool) -> Path:
    bundle = root / name
    bundle.mkdir(parents=True, exist_ok=True)
    if ready:
        for filename in system_api._BUNDLE_REQUIRED_FILES:
            (bundle / filename).write_bytes(b"x")
    return bundle


def _wait_until(predicate, timeout: float = 5.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return predicate()


class _FakeHeadResponse:
    def __init__(self, length):
        self.headers = {"Content-Length": str(length)}

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False


class BundleStatusTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self._env = mock.patch.dict(os.environ, {
            "RQALPHA_BUNDLE_STATUS_FILE": str(self.root / "bundle_status.json"),
            "RQALPHA_BUNDLE_URL": "http://bundle.invalid/rqbundle.tar.bz2",
            "RQALPHA_BUNDLE_TOTAL_BYTES": "",
        })
        self._env.start()
        self.addCleanup(self._env.stop)
        system_api.reset_bundle_meta_cache_for_test()
        self.addCleanup(system_api.reset_bundle_meta_cache_for_test)

    def _client_for(self, bundle_path: Path) -> Flask.test_client_class:
        app = Flask(__name__)
        app.config["TESTING"] = True
        app.config["RQALPHA_BUNDLE_PATH"] = str(bundle_path)
        app.register_blueprint(bp_system)
        return app.test_client()

    def test_ready_never_touches_total_bytes_chain(self):
        client = self._client_for(_make_bundle(self.root, "ready_bundle", ready=True))
        with mock.patch.object(system_api, "_bundle_total_bytes") as resolver, \
                mock.patch.object(system_api.urllib.request, "urlopen") as urlopen:
            resp = client.get("/api/system/bundle-status")
        payload = resp.get_json()
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(payload["status"], "ready")
        self.assertEqual(payload["progress"]["percent"], 100.0)
        self.assertNotIn("total_bytes", payload["progress"])
        resolver.assert_not_called()
        urlopen.assert_not_called()

    def test_unconfigured_bundle_path_degrades_without_500(self):
        app = Flask(__name__)
        app.config["TESTING"] = True
        app.register_blueprint(bp_system)
        resp = app.test_client().get("/api/system/bundle-status")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json()["status"], "not_configured")

    def test_downloading_does_not_wait_for_probe(self):
        client = self._client_for(_make_bundle(self.root, "dl_bundle", ready=False))
        gate = threading.Event()
        release = threading.Event()

        def slow_urlopen(*args, **kwargs):
            gate.set()
            release.wait(5)
            raise OSError("blackholed network")

        with mock.patch.object(system_api.urllib.request, "urlopen", side_effect=slow_urlopen):
            started = time.time()
            payload = client.get("/api/system/bundle-status").get_json()
            elapsed = time.time() - started
            self.assertTrue(gate.wait(5), "未发起后台总量探测")
            release.set()

        self.assertLess(elapsed, 1.0, f"请求线程被探测拖住 {elapsed:.2f}s")
        self.assertEqual(payload["status"], "downloading")
        self.assertNotIn("total_bytes", payload["progress"])

    def test_fresh_cache_serves_total_without_new_probe(self):
        system_api._BUNDLE_META_CACHE["total_bytes"] = 8192
        system_api._BUNDLE_META_CACHE["expires_at"] = time.time() + 60
        with mock.patch.object(system_api, "_start_bundle_total_bytes_probe") as starter:
            self.assertEqual(system_api._bundle_total_bytes_from_head(None), 8192)
        starter.assert_not_called()

    def test_probe_success_caches_total_and_url(self):
        url = "http://bundle.invalid/rqbundle_202612.tar.bz2"
        with mock.patch.object(
            system_api.urllib.request, "urlopen", return_value=_FakeHeadResponse(4096)
        ):
            system_api._start_bundle_total_bytes_probe([url])
            settled = _wait_until(lambda: system_api._BUNDLE_META_CACHE["total_bytes"] == 4096)
        self.assertTrue(settled, "后台探测结果未落缓存")
        self.assertEqual(system_api._BUNDLE_META_CACHE["url"], url)
        self.assertGreater(
            float(system_api._BUNDLE_META_CACHE["expires_at"]),
            time.time() + system_api._BUNDLE_META_TTL_SECONDS - 5,
        )
        self.assertFalse(system_api._BUNDLE_PROBE["running"])

    def test_probe_failure_caches_short_ttl_and_releases_flag(self):
        with mock.patch.object(system_api.urllib.request, "urlopen", side_effect=OSError("dns down")):
            system_api._start_bundle_total_bytes_probe(["http://a.invalid", "http://b.invalid"])
            settled = _wait_until(lambda: float(system_api._BUNDLE_META_CACHE["expires_at"]) > 0.0)
        self.assertTrue(settled, "探测失败未写缓存（会每轮重试打爆网络）")
        self.assertIsNone(system_api._BUNDLE_META_CACHE["total_bytes"])
        remaining = float(system_api._BUNDLE_META_CACHE["expires_at"]) - time.time()
        self.assertGreater(remaining, 0.0)
        self.assertLessEqual(remaining, system_api._BUNDLE_META_FAIL_TTL_SECONDS + 1)
        self.assertFalse(system_api._BUNDLE_PROBE["running"])

    def test_single_probe_in_flight(self):
        gate = threading.Event()
        release = threading.Event()

        def blocking_urlopen(*args, **kwargs):
            gate.set()
            release.wait(5)
            raise OSError("released")

        with mock.patch.object(system_api.urllib.request, "urlopen", side_effect=blocking_urlopen), \
                mock.patch.object(system_api.threading, "Thread", wraps=threading.Thread) as factory:
            system_api._start_bundle_total_bytes_probe(["http://a.invalid"])
            self.assertTrue(gate.wait(5), "探测线程未启动")
            system_api._start_bundle_total_bytes_probe(["http://a.invalid"])
            self.assertEqual(factory.call_count, 1, "在飞期又起了第二个探测线程")
            release.set()


if __name__ == "__main__":
    unittest.main()
