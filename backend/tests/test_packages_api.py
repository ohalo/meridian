# -*- coding: utf-8 -*-
"""packages_api.refresh_packages_cache 解释器口径钉。

回归：曾用裸 'pip' 按 PATH 解析，本地 gunicorn 从 pyenv/homebrew shell
拉起时页面显示的是系统 Python 的包（Flask/rqalpha 皆缺），与后端 venv
脱节。必须走 sys.executable -m pip。DB 通道用假连接记录写入，不碰真库。
"""
import json
import sys
import unittest
from contextlib import contextmanager
from unittest.mock import patch

from app.api import packages_api


class _FakeDB:
    def __init__(self, sink):
        self._sink = sink

    def begin_transaction(self):
        pass

    def execute(self, sql, params=()):
        self._sink.append(('execute', sql, params))

    def executemany(self, sql, rows):
        self._sink.append(('executemany', sql, list(rows)))

    def commit(self):
        pass


class RefreshPackagesCacheTestCase(unittest.TestCase):
    def _run(self, stdout, returncode=0):
        sink = []

        @contextmanager
        def fake_get_db_connection(db_name):
            self.assertEqual(db_name, 'market_data')
            yield _FakeDB(sink)

        captured = {}

        def fake_run(argv, **kwargs):
            captured['argv'] = argv
            return type('Completed', (), {'returncode': returncode, 'stdout': stdout})()

        with patch.object(packages_api.subprocess, 'run', side_effect=fake_run), \
             patch.object(packages_api, 'get_db_connection', side_effect=fake_get_db_connection):
            ok = packages_api.refresh_packages_cache()
        return ok, captured, sink

    def test_uses_current_interpreter_pip_not_path_pip(self):
        ok, captured, sink = self._run(json.dumps(
            [{'name': 'Flask', 'version': '3.1.2'}]))
        self.assertTrue(ok)
        self.assertEqual(captured['argv'][0], sys.executable)
        self.assertEqual(captured['argv'][1:4], ['-m', 'pip', 'list'])
        self.assertIn('--format=json', captured['argv'])
        inserted = [r for r in sink if r[0] == 'executemany']
        self.assertEqual(len(inserted), 1)
        self.assertEqual(inserted[0][2][0][:2], ('Flask', '3.1.2'))

    def test_pip_failure_returns_false_without_touching_db(self):
        ok, captured, sink = self._run('', returncode=1)
        self.assertFalse(ok)
        self.assertEqual(sink, [])


if __name__ == '__main__':
    unittest.main()
