# -*- coding: utf-8 -*-
"""agent home（~/.meridian）解析单测：在=返回路径，不在/异常=返回 None 不抛。"""
import tempfile
import unittest
from pathlib import Path

from app.home_paths import ensure_agent_home


class EnsureAgentHomeTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())

    def test_returns_home_when_present(self):
        (self.root / ".meridian").mkdir()
        (self.root / ".meridian" / "secret_key").write_text("k")
        got = ensure_agent_home(self.root)
        self.assertEqual(got, self.root / ".meridian")
        self.assertEqual((got / "secret_key").read_text(), "k")

    def test_idempotent(self):
        (self.root / ".meridian").mkdir()
        self.assertEqual(ensure_agent_home(self.root), self.root / ".meridian")
        self.assertEqual(ensure_agent_home(self.root), self.root / ".meridian")

    def test_missing_home_returns_none(self):
        self.assertIsNone(ensure_agent_home(self.root))

    def test_home_is_a_file_returns_none(self):
        (self.root / ".meridian").write_text("not a dir")
        self.assertIsNone(ensure_agent_home(self.root))


if __name__ == "__main__":
    unittest.main()
