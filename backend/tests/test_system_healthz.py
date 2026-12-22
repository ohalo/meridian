# -*- coding: utf-8 -*-
"""compose backend healthcheck 探针端点测试。"""

import unittest

from flask import Flask

from app.api.system_api import bp_system


class SystemHealthzTestCase(unittest.TestCase):
    """compose backend healthcheck 探针端点：必须零依赖、无鉴权可用。"""

    def setUp(self):
        app = Flask(__name__)
        app.config["TESTING"] = True
        app.register_blueprint(bp_system)
        self.client = app.test_client()

    def test_healthz_returns_ok_without_auth(self):
        resp = self.client.get("/api/system/healthz")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json(), {"status": "ok"})


if __name__ == "__main__":
    unittest.main()
