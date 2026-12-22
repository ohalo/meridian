# -*- coding: utf-8 -*-
"""聚宽 get_current_data 报价对象属性测试。"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.batch import jq_compat  # noqa: E402


class QuoteCodeAttributeTestCase(unittest.TestCase):
    def test_code_returns_security_id(self):
        # 语料用法：[curr_data[stock].code for stock in ...]（排除退市股过滤）
        rt = jq_compat.JQRuntime("pass")
        q = jq_compat._JQQuote(bar=None, obid="600000.XSHG", runtime=rt)
        self.assertEqual(q.code, "600000.XSHG")


if __name__ == "__main__":
    unittest.main()