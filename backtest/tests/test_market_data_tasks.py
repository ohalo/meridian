# -*- coding: utf-8 -*-
"""do_incremental_update 失败路：ERROR 日志恰记一次 + 异常原样上抛。

tasks.py 原有连续两个一模一样的 except Exception 块（第二个不可达死
代码，已删）。本测钉失败语义：任一环节抛错 → tm.log('ERROR',
'增量更新失败: ...') 恰好一次，且异常向上传播（task_manager 据此标
failed）。零真实子进程/零真实库。

覆盖边界（market_data 面，T7 说明——只钉如实钉住的，不虚写承诺）：
- CI 内钉住：本文件（tasks 失败路日志/上抛语义）、test_minute_kline_cache
  （分钟K线缓存 LRU 逐出/TTL/多线程安全）、test_api_error_containment
  （market_data_api 各兜底 500 与 minute-kline 502 details 不回显上游
  异常原文）。
- 离线不可钉：akshare/新浪等远端数据源端点的数据正确性（数值、字段
  口径、交易日历一致性）只能生产环境对真实源验证，本分支零测试覆盖。
"""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class _FakeTM:
    def __init__(self):
        self.logs = []
        self.db_config_dict = {}

    def log(self, task_id, level, message):
        self.logs.append((level, message))

    def update_progress(self, *args, **kwargs):
        pass

    def submit_task(self, *args, **kwargs):
        # 自动触发分析环节抛错 → 走 except 路
        raise RuntimeError("analyze boom")


class _FakeProc:
    """伪 Popen：update-bundle 立即成功、无输出。"""

    returncode = 0

    def __init__(self):
        self.stdout = iter([])

    def wait(self):
        return self.returncode


class IncrementalUpdateErrorTest(unittest.TestCase):
    def test_error_logged_once_and_reraised(self):
        import app.market_data.tasks as tasks_mod

        tm = _FakeTM()
        with patch("app.market_data.task_manager.get_task_manager",
                   return_value=tm), \
                patch("app.market_data.analyzer.analyze_bundle"), \
                patch.object(tasks_mod.subprocess, "Popen",
                             return_value=_FakeProc()):
            with self.assertRaises(RuntimeError):
                tasks_mod.do_incremental_update("t1")
        errors = [m for lvl, m in tm.logs if lvl == "ERROR"]
        self.assertEqual(len(errors), 1)   # 死代码删除后仍恰一次（原第二块不可达）
        self.assertIn("增量更新失败", errors[0])
        self.assertIn("analyze boom", errors[0])


if __name__ == "__main__":
    unittest.main()
