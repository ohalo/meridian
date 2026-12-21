# 计划 D：K 线买卖点图 + 运行卡片 + agent token 用量 + 报告库列表页

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 补齐报告系统剩余四块——按 run 区间回源行情的 K 线+成交标记图、legacy-app 版运行卡片、agent 任务 token/费用统计、跨源「报告库」列表页。

**Architecture:** 全部挂在计划 C 建的 `/api/reports` blueprint 与 `app/report/` 包上；行情回源复用市场数据层既有查询；token 解析只动 `app/agent/runner.py` 收尾处 + 任务 meta JSON；列表页新端点 `GET /api/reports` 三源聚合。

**Tech Stack:** Flask + unittest（venv 无 pytest；基线 5 个既有失败，标准=不新增失败）、Vue3 + echarts。

**Spec:** `docs/superpowers/specs/2026-12-15-vibe-report-library-design.md` §7–§10

**依赖:** 计划 C 的 `report_api.py`/`app/report/` 包/前端 tab 容器。

**提交约定:** `git -c user.name=bloom8262 -c user.email=bloom8262@users.noreply.github.com commit` + 尾行 `Co-Authored-By: Claude Code <noreply@anthropic.com>`。

---

### Task 1: OHLCV 回源查询（`/api/reports/<source>/<id>/ohlcv`）

**Files:** Create `backtest/app/report/ohlcv.py`；Modify `backtest/app/api/report_api.py`；Test `backtest/tests/test_report_ohlcv.py`

- [ ] **Step 1: 失败测试**

```python
# -*- coding: utf-8 -*-
"""OHLCV 回源：按 run 区间+标的返回日 K 与成交标记。"""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class OhlcvTest(unittest.TestCase):
    def test_marks_attached_by_date(self):
        from app.report.ohlcv import build_ohlcv
        bars = [{"date": d, "open": 1, "high": 2, "low": 0.5, "close": 1.5,
                 "volume": 100} for d in ("2026-03-02", "2026-03-03", "2026-03-04")]
        trades = [{"trade_date": "2026-03-03", "side": "buy", "quantity": 100,
                   "price": 1.2, "order_book_id": "510300.XSHG"}]
        out = build_ohlcv(bars, trades)
        self.assertEqual(len(out["bars"]), 3)
        marks = {m["date"]: m for m in out["marks"]}
        self.assertEqual(marks["2026-03-03"]["side"], "buy")
        self.assertAlmostEqual(marks["2026-03-03"]["price"], 1.2)

    def test_no_bars_returns_empty_with_note(self):
        from app.report.ohlcv import build_ohlcv
        out = build_ohlcv([], [])
        self.assertEqual(out["bars"], [])
        self.assertIn("note", out)
```

- [ ] **Step 2: 跑失败**
- [ ] **Step 3: 实现** — `ohlcv.py`：`fetch_daily_bars(symbol, start, end)` 回源顺序：① `paper_bar_cache`（快）② 市场数据日线表（grep `app/market_data/db_init.py` 日线表名后用 SQL 查）③ rqalpha bundle（复用 `app/backtest/services/` 既有 bundle 读取函数，grep 确认）——命中即停；`build_ohlcv(bars, trades)` 纯函数挂 marks（同日期多笔→数组）。端点参数 `?symbol=` 缺省取 trades 首个标的；payload period 取 run 区间。symbol 无数据 → `{"bars": [], "marks": [], "note": "区间内无该标的行情"}`（HTTP 200）。
- [ ] **Step 4: 跑通 + Commit** `feat(report): K 线买卖点数据端点（多级回源）`

---

### Task 2: 运行卡片（`/api/reports/<source>/<id>/card`）

**Files:** Create `backtest/app/report/run_card.py`；`report_api.py` 挂端点；Test `backtest/tests/test_run_card.py`

- [ ] **Step 1: 失败测试**

```python
class RunCardTest(unittest.TestCase):
    def test_batch_card_fields(self):
        # batch_runs 行 + 登记表行（workspace 或 batch）+ strategy_versions 可用时：
        from app.report.run_card import build_run_card
        card = build_run_card(source="batch", run={
            "status": "success", "start_date": "2026-01-01",
            "end_date": "2026-12-11", "benchmark": "000300.XSHG",
            "cash": 1000000, "run_seconds": 3.2, "strategy_id": "s1",
            "error_message": None}, registry_row={
            "name": "mom", "engine": "jq", "source": "scanned",
            "ref_type": "batch_strategy", "ref_id": "s1"},
            source_sha256="ab" * 32, warnings=["get_concept 未支持（已记录）"])
        self.assertEqual(card["run"]["status"], "success")
        self.assertEqual(card["reproducibility"]["strategy_sha256"], "ab" * 32)
        self.assertEqual(card["warnings"], ["get_concept 未支持（已记录）"])
```

- [ ] **Step 2: 跑失败**
- [ ] **Step 3: 实现** — `build_run_card(source, run, registry_row, source_sha256, warnings)`：分组 `{run:{source,status,period,benchmark,cash,run_seconds}, strategy:{name,engine,origin}, reproducibility:{strategy_sha256, bundle:"月度包（见数据管理）"}, warnings:[], artifacts:[键名列表]}`。warnings 来源：batch=features/reasons JSON + features 的未支持 API 记录（grep batch_strategies.features 现有键）；paper=price_mode 近似项固定文案；sha256：strategy_versions 命中取行，workspace 文件现算 `hashlib.sha256`。
- [ ] **Step 4: 跑通 + Commit** `feat(report): legacy-app 版运行卡片端点`

---

### Task 3: agent 任务 token/费用解析入库

**Files:** Modify `backtest/app/agent/runner.py`（任务收尾处，meta 写入前，约 218-229/354-358 行区域）；Modify `backtest/app/api/agent_api.py`（detail 返回 usage）；Create `backtest/app/agent/usage.py`；Test `backtest/tests/test_agent_usage.py`

- [ ] **Step 1: 失败测试** — 样本 stream-json 行（从现有 `~/.legacy-app/agent_tasks/*.jsonl` 脱敏摘一行 result 事件构造，或按 Claude Code stream-json 格式手写）：

```python
class AgentUsageTest(unittest.TestCase):
    SAMPLE = {"type": "result", "subtype": "success", "is_error": False,
              "duration_ms": 15000, "num_turns": 3,
              "total_cost_usd": 0.0123,
              "usage": {"input_tokens": 1200, "output_tokens": 340,
                        "cache_read_input_tokens": 8000,
                        "cache_creation_input_tokens": 0},
              "model": "some-model"}

    def test_parse_usage_from_jsonl(self):
        import json, tempfile
        from app.agent.usage import parse_usage_from_jsonl
        with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False) as f:
            f.write(json.dumps({"type": "system"}) + "\n")
            f.write(json.dumps(self.SAMPLE) + "\n")
            path = f.name
        usage = parse_usage_from_jsonl(path)
        self.assertEqual(usage["input_tokens"], 1200)
        self.assertEqual(usage["cache_read_input_tokens"], 8000)
        self.assertAlmostEqual(usage["total_cost_usd"], 0.0123)
        self.assertEqual(usage["num_turns"], 3)

    def test_parse_missing_result_returns_none(self):
        import tempfile
        from app.agent.usage import parse_usage_from_jsonl
        with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False) as f:
            f.write('{"type": "system"}\n')
            path = f.name
        self.assertIsNone(parse_usage_from_jsonl(path))
```

- [ ] **Step 2: 跑失败**
- [ ] **Step 3: 实现** — `usage.py`：`parse_usage_from_jsonl(path)` 逐行 json 解析（坏行跳过），取最后一条 `type=="result"` 的 usage/total_cost_usd/num_turns/duration_ms/model，返回扁平 dict 或 None。`runner.py` 任务收尾（写 meta 前）调用，结果写 `meta["usage"]`（None 则不写字段），**幂等**：重复收尾覆盖同值。`agent_api.py` 详情响应透传 `usage`。另加一次性补解析：API 详情读取时 meta 无 usage 且 jsonl 存在 → 现算并回写 meta（几十行，天然覆盖存量任务）。
- [ ] **Step 4: 前端** — `frontend/src/pages/AgentTasks.vue` 详情区加「Token/费用」小节（输入/输出/缓存读/费用/轮次/耗时，无 usage 显示「未采集」）；`npm run build` 通过。
- [ ] **Step 5: 跑通 + Commit** `feat(agent): 任务 token/费用统计（result 事件解析，存量补采）`

---

### Task 4: 报告库列表页（`GET /api/reports` + 前端 `/reports`）

**Files:** Create `backtest/app/report/aggregate.py`；`report_api.py` 挂 `GET ""`；Create `frontend/src/pages/ReportLibrary.vue`；Modify `frontend/src/router/index.js`（`/reports` 列表路由，置于 `/reports/:source/:id` **之前**）、`frontend/src/App.vue`（导航「报告库」）；Test `backtest/tests/test_report_library.py`

- [ ] **Step 1: 失败测试**

```python
class ReportLibraryTest(unittest.TestCase):
    def test_aggregate_sort_filter_paginate(self):
        # 造 1 batch run（success, total_return=0.2, sharpe=1.1）、
        # 1 完成 job、1 paper 账户（有 equity）→
        from app.report.aggregate import list_reports
        items, total = list_reports({"source": None, "q": None,
                                     "limit": 10, "offset": 0})
        self.assertEqual(total, 3)
        # created_at 倒序；source 过滤生效；q 匹配名称
        items2, _ = list_reports({"source": "batch", "q": None,
                                  "limit": 10, "offset": 0})
        self.assertEqual(len(items2), 1)
        # 统一 schema
        for key in ("report_key", "source", "name", "strategy_name",
                    "status", "metrics", "created_at"):
            self.assertIn(key, items[0])
```

- [ ] **Step 2: 跑失败**
- [ ] **Step 3: 后端实现** — `aggregate.py`：batch=有 success/no_trade run 的 batch_runs（按 run 行，含指标胶囊 total_return/sharpe）；job=现有 jobs 索引中完成态（grep `runs_index` 读取函数复用）；paper=running/paused 账户（metrics=最新 equity 行 return_pct）；`report_key=f"{source}:{id}"`；三源各自 created_at 合并排序后统一分页（数据量小，内存合并即可）；q 对 name/strategy 名 LIKE。
- [ ] **Step 4: 前端** — `ReportLibrary.vue`：vibe 风格列表（状态徽章、策略名、区间、收益/夏普胶囊、「打开完整报告」→ `/reports/:source/:id`），source 过滤 tab + 搜索框 + 分页（复用 StrategyBatch.vue 的列表样式类）。`/reports` 路由 + 顶部导航「报告库」。
- [ ] **Step 5: 构建 + 冒烟** `npm run build`；打开 /reports 三源都在、翻页、跳详情。
- [ ] **Step 6: Commit** `feat(web): 报告库列表页（三源聚合 + 统一分页）`

---

### Task 5: 收尾回归 + 文档

- [ ] **Step 1:** 后端全量 unittest（不新增失败）；`npm run build`。
- [ ] **Step 2:** 文档：`docs/unified-report.md`（计划 C 建的）补 ohlcv/card 端点与报告库页；`docs/agent-tasks.md` 不存在则跳过、存在则补 usage 字段。
- [ ] **Step 3:** Commit `docs: 报告库/K线/卡片/token 文档`

---

## Self-Review 结论

- Spec 覆盖：§7 K 线=T1；§8 卡片=T2；§9 token=T3；§10 列表页=T4。对比页/分钟持仓等「不做」清单未纳入。
- 一致性：端点全部挂计划 C 的 `bp_report`（url_prefix `/api/reports`，注意 `GET ""` 与段点子路径并存）；`list_reports` schema 与前端胶囊字段一致（`metrics.total_return`/`metrics.sharpe`/paper 用 `metrics.return_pct`，前端按 source 分支取键）。
- 留白（执行先 grep）：market_data 日线表名（T1）、bundle 读取函数（T1）、jobs 索引读取函数（T4）、AgentTasks.vue 详情 DOM 结构（T3）。
