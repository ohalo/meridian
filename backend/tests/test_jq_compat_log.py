# -*- coding: utf-8 -*-
"""_JQLog 格式化测试：聚宽 log 惯例是 %-风格（log.info("x=%s", v)），
_emit 必须做参数插值，否则批量 run.log 里满屏裸 %s + 追加参数，不可读。"""
import io
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.batch.jq_compat import _JQLog  # noqa: E402


class JQLogFormatTestCase(unittest.TestCase):
    def _emit(self, *args):
        buf = io.StringIO()
        with redirect_stdout(buf):
            _JQLog().info(*args)
        return buf.getvalue().strip()

    def test_percent_style_args_interpolated(self):
        line = self._emit("get_index_stocks(%s): 排除 %d 只", "000985", 3)
        self.assertIn("get_index_stocks(000985): 排除 3 只", line)
        self.assertNotIn("%s", line)

    def test_plain_message_unchanged(self):
        line = self._emit("纯文本消息")
        self.assertEqual(line, "[JQ-INFO] 纯文本消息")

    def test_bad_format_falls_back_to_join(self):
        # 插值失败（参数个数不足）时退化为拼接，不抛异常炸掉策略
        line = self._emit("数值 %s 和 %s", "a")
        self.assertIn("数值 %s 和 %s a", line)


if __name__ == "__main__":
    unittest.main()