# 计划 C：持仓落盘 + 归因/组合工作室/验证后端 + 报告页 tab 化

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** run 产物补齐每日持仓/目标权重，移植 vibe 的归因（OLS+Brinson）、组合工作室（risk x-ray + 调仓笔记）、验证（MC/bootstrap/walk-forward）为 legacy-app 原生服务，报告页升级为 tab 式完整报告。

**Architecture:** 落盘发生在执行侧（jq_compat 日终收集器 / rqalpha 策略 recorder 引导段 / paper 结算事务），统一进 `extracted.json` 的 `positions/target_positions`；计算侧新包 `app/report/`（纯函数，numpy/pandas），REST 层薄壳 `/api/reports/<source>/<id>/<section>`；前端 `RunReport.vue` 改 tab 容器，新 tab 组件按需拉各自端点，缺产物按 capability 降级隐藏。

**Tech Stack:** Python 3.10 + numpy/pandas、unittest（**venv 无 pytest**）、Flask Blueprint、Vue3 + echarts。

**Spec:** `docs/superpowers/specs/2026-12-15-vibe-report-library-design.md` §3–§6、§11–§12

**依赖:** 建议在计划 A 之后执行（batch runner 已有 engine 分支与 registry）；paper 部分独立可先行。

**移植源（vibe，只读参考，不引依赖）:**
- `/Users/halo/workspace/vibe-trading/agent/src/api/attribution_core.py`（OLS :337/:370，Brinson :622/:665/:751，滚动窗 60 :30）
- `/Users/halo/workspace/vibe-trading/agent/src/backtest/risk_xray.py:99 compute_risk_xray`
- `/Users/halo/workspace/vibe-trading/agent/src/backtest/rebalance_notes.py:34 compute_rebalance_notes`
- `/Users/halo/workspace/vibe-trading/agent/src/backtest/validation.py`（MC/bootstrap/walk-forward）
移植规则：抄算法与 section 结构，**输入改为本仓库 `extracted.json` payload 的 dict 结构**（不读 CSV 文件）；vibe 的 null+note 降级语义保留；不引入新第三方依赖。

**环境命令约定:**
- 测试：`cd /Users/halo/workspace/legacy-app/backtest && .venv/bin/python -m unittest discover -s tests -p "<file>.py" -v`；全量 `-p "test_*.py"`（**基线已知 5 个既有失败**：test_login_api×2、test_backtest_strategies_api×3，标准 = 不新增失败）
- 前端：`cd /Users/halo/workspace/legacy-app/frontend && npm run build`
- 提交：`git -c user.name=bloom8262 -c user.email=bloom8262@users.noreply.github.com commit`，尾行 `Co-Authored-By: Claude Code <noreply@anthropic.com>`

---

## 文件结构

```
backtest/app/report/__init__.py        # 新包
backtest/app/report/sources.py         # source+id → 统一 payload（batch/job/paper）
backtest/app/report/attribution.py     # OLS 回归 + cumulative + Brinson
backtest/app/report/industry.py        # 申万行业映射（jq_local_data + 进程缓存）
backtest/app/report/risk_xray.py
backtest/app/report/rebalance_notes.py
backtest/app/report/validation.py
backtest/app/api/report_api.py         # 新 blueprint /api/reports
backtest/app/batch/jq_compat.py        # 改：日终持仓收集器（intraday 派发循环处）
backtest/app/batch/recorder_bootstrap.py  # 新：engine=rqalpha 批跑的 handle_bar 包装引导段
backtest/app/batch/runner.py           # 改：run_one 收集 positions 并入 extracted.json
backtest/app/paper/db.py               # 改：paper_positions_daily 表
backtest/app/paper/engine.py           # 改：结算事务内写日持仓快照
backtest/app/api/report_api.py + app/__init__.py 注册
backtest/tests/test_report_sources.py / test_attribution.py / test_risk_xray.py
backtest/tests/test_rebalance_notes.py / test_validation.py / test_positions_dump.py
frontend/src/components/RunReport.vue  # 改：tab 容器
frontend/src/components/report/        # 新：PositionsTab/AttributionTab/StudioTab/ValidationTab/PerfTab.vue
frontend/src/lib/tearsheet.js          # 新：月度收益/胜率/年化分解（对齐 vibe tearsheet.ts）
frontend/src/api/report.js             # 改：section 拉取封装 + capability
```

---

### Task 1: paper 每日持仓快照（paper_positions_daily）

**Files:** Modify `backtest/app/paper/db.py`（两份 DDL + 迁移）、`backtest/app/paper/engine.py`（结算落库处）；Test `backtest/tests/test_positions_dump.py`

- [ ] **Step 1: 失败测试**

```python
# -*- coding: utf-8 -*-
"""持仓落盘：paper 每日快照 / jq 批跑 positions / rqalpha recorder。"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class PaperPositionsDailyTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["BACKTEST_BASE_DIR"] = self.tmp.name
        os.environ["BACKTEST_PAPER_DB_PATH"] = str(Path(self.tmp.name) / "paper.sqlite3")
        from app.database import get_db_connection
        self.ctx = get_db_connection("paper")
        self.db = self.ctx.__enter__()
        from app.paper.db import init_paper_database
        init_paper_database(self.db)

    def tearDown(self):
        self.ctx.__exit__(None, None, None)
        os.environ.pop("BACKTEST_BASE_DIR", None)
        os.environ.pop("BACKTEST_PAPER_DB_PATH", None)
        self.tmp.cleanup()

    def test_snapshot_writer(self):
        from app.paper.db import write_positions_daily
        self.db.execute(
            """INSERT INTO paper_positions
               (account_id, order_book_id, quantity, available, avg_price, updated_at)
               VALUES ('a1','510300.XSHG',1000,1000,3.5,'2026-12-15T15:30:00')""")
        write_positions_daily(self.db, account_id="a1", trade_date="2026-12-15",
                              total_value=7000.0)
        row = self.db.fetchone(
            "SELECT * FROM paper_positions_daily"
            " WHERE account_id='a1' AND trade_date='2026-12-15'")
        self.assertIsNotNone(row)
        self.assertAlmostEqual(row["weight"], 1000 * 3.5 / 7000.0, places=6)
        # 幂等：同日重写不产生第二行
        write_positions_daily(self.db, account_id="a1", trade_date="2026-12-15",
                              total_value=7000.0)
        count = self.db.fetchone(
            "SELECT COUNT(*) AS c FROM paper_positions_daily")["c"]
        self.assertEqual(count, 1)
```

- [ ] **Step 2: 跑失败** `... -p "test_positions_dump.py" -v` → FAIL（表/函数不存在）
- [ ] **Step 3: 实现** — `paper/db.py` 增 DDL（sqlite+mariadb）：

```sql
CREATE TABLE IF NOT EXISTS paper_positions_daily (
    account_id TEXT NOT NULL,
    trade_date TEXT NOT NULL,
    order_book_id TEXT NOT NULL,
    quantity INTEGER NOT NULL,
    value REAL NOT NULL,
    weight REAL NOT NULL,
    PRIMARY KEY (account_id, trade_date, order_book_id)
);
```

`write_positions_daily(db, *, account_id, trade_date, total_value)`：读 `paper_positions` 当前行 → `replace_into` 逐行写快照（weight=value/total_value，total_value<=0 时 weight=0；**注意快照语义**：在结算处调用时点是「收盘后持仓」= value 用 `quantity × 当日收盘价`，若当日 bar 价可得则优先 bar close，否则退 avg_price——实现时从 engine 结算处把收盘价 map 传入，函数签名增 `close_map: dict | None = None`）。

- [ ] **Step 4: engine 接线** — 先 `grep -n "paper_equity" backtest/app/paper/engine.py` 找到日终净值落库的同事务点，在同事务 `write_positions_daily(..., total_value=当日总资产, close_map=当日撮合用价格 map)`。

- [ ] **Step 5: 跑通 + paper 回归** `-p "test_positions_dump.py"`、`-p "test_paper_trading.py"`
- [ ] **Step 6: Commit** `feat(paper): 每日持仓快照落库 paper_positions_daily`

---

### Task 2: jq 批跑持仓收集（jq_compat → extracted.json）

**Files:** Modify `backtest/app/batch/jq_compat.py`（日终相位钩子）、`backtest/app/batch/runner.py`（run_one 提取 positions 并入 extracted.json）；Test `backtest/tests/test_positions_dump.py` 追加

- [ ] **Step 1: 失败测试** — 不跑真 rqalpha 子进程；直接对 jq_compat 运行时喂两日：

```python
class JqPositionsCollectTest(unittest.TestCase):
    def test_runtime_collects_daily_positions(self):
        # 用 jq_compat 的运行时驱动（参照 tests/test_strategy_batch.py 中
        # 直接调 runtime 的用例），策略 order_value 买入后：
        # runtime.position_rows() 返回 [{"date": "d1", "security": "510310.XSHG",
        #   "market_value": ..., "weight": ...}, ...] 且第二日调仓后产生新行
```

实现前先读：`jq_compat.py` 的运行时类（`JQRuntime`，约 1829 行）与日线派发/`after_trading_end` 相位（约 4700-4761 行）、`context.portfolio` 适配（positions 属性），确定钩入点。

- [ ] **Step 2: 跑失败**
- [ ] **Step 3: 实现** — `JQRuntime` 增 `_position_rows: list[dict]`；在每日收盘相位（handle_data/after_trading_end 之后）遍历持仓记录 `{date, security, market_value, weight}`（weight=market_value/total_value，现金不进表；当日无变化也记录，保证矩阵稠密可画堆叠图）；暴露 `position_rows()`。runner `run_one` 子进程结束后：包装体把 `position_rows()` 写 `run_dir/positions.json`（`[{date, security, market_value, weight}]`，无持仓写 `[]`；包装模板在 `wrapper_gen.py:17-52`，追加两行收尾调用即可）；runner 读 `positions.json` 合入 extracted payload `payload["positions"]`（文件缺失 → `[]`，不报错）。extractor 的 `extract_result` 不改（positions 由 runner 层 merge，保持 workbench job 路径零影响）。
- [ ] **Step 4: 跑通** 新用例 + `-p "test_strategy_batch.py"` 回归
- [ ] **Step 5: Commit** `feat(batch): jq 批跑日终持仓落盘 positions.json → extracted.positions`

---

### Task 3: 原生 rqalpha 批跑 recorder（recorder_bootstrap）

**Files:** Create `backtest/app/batch/recorder_bootstrap.py`；Modify `backtest/app/batch/wrapper_gen.py`（engine=rqalpha 直通模板尾部追加引导段）；Test 追加

- [ ] **Step 1: 失败测试**：

```python
class RecorderBootstrapTest(unittest.TestCase):
    def test_wrapper_captures_positions_per_bar(self):
        # 构造伪 rqalpha 环境：context.portfolio.positions = {"510300.XSHG":
        #   FakePosition(market_value=...)}、total_value；exec 原文策略 + 引导段，
        #   调两次 handle_bar（不同 context.now），断言 recorder_rows 两行、
        #   weight 正确；原策略 handle_bar 返回值/行为不受影响
```

- [ ] **Step 2: 跑失败**
- [ ] **Step 3: 实现** — `recorder_bootstrap.py` 提供 `BQ_RECORDER_SNIPPET`（字符串）：包装模块级 `handle_bar`（若存在且未被用户重名破坏），每次调用后把 `{date: context.now 日期, security, market_value, weight}` 追加到 `__bq_recorder_rows__` 并 `atexit` dump 到 `os.environ["BQ_POSITIONS_OUT"]`（runner 为该 env 指到 `run_dir/positions.json`；env 未设则静默跳过——**保证 workbench 直跑不受影响**）。wrapper_gen 对 engine=rqalpha 的 job：`strategy.py` = 原文 + `\n` + snippet；engine=jq 路径不变（Task 2 已覆盖）。
- [ ] **Step 4: 跑通 + `-p "test_strategy_batch.py"` 回归**
- [ ] **Step 5: Commit** `feat(batch): rqalpha 直跑策略持仓 recorder（env 门控，workbench 零影响）`

---

### Task 4: `app/report/` 包与统一 payload 解析

**Files:** Create `app/report/__init__.py`、`app/report/sources.py`；Test `backtest/tests/test_report_sources.py`

- [ ] **Step 1: 失败测试** — 三种 source 各造最小产物（tmp 文件 + 表行）：

```python
    def test_batch_source_payload(self):
        # batch_runs 行 + run_dir/extracted.json（含 positions）→
        # resolve_report_payload("batch", run_id) →
        # {"metrics": {...}, "equity": {...}, "trades": [...],
        #  "positions": [...], "period": [start, end], "benchmark": str,
        #  "capabilities": {...}} —— positions 空则 capabilities.positions False
    def test_paper_source_payload(self):
        # paper 四表 + paper_positions_daily → 同上（positions 来自 daily 表）
    def test_job_source_payload(self):
        # 现有 job 的 extracted.json（无 positions）→ capabilities.positions False，
        # positions=[]，不抛错
```

- [ ] **Step 2: 跑失败**
- [ ] **Step 3: 实现 sources.py** — `resolve_report_payload(source, obj_id, db_config_dict=None) -> dict`：batch=`batch_runs` 行 + `run_dir/extracted.json`（复用 `report.js` 前端 adapter 的字段口径：metrics 摊平 summary、equity/trades 原样、positions=extracted.get("positions", [])）；job=jobs 索引 + job 目录 extracted.json；paper=paper 四表（equity 行转 dates/nav/benchmark_nav 列式；benchmark_nav=benchmark_close 归一）。target_positions 本期恒 `[]`（调仓笔记降级 note 输出）。未知 source/缺记录 → `LookupError`。
- [ ] **Step 4: 跑通**
- [ ] **Step 5: Commit** `feat(report): 三源统一报告 payload 解析层`

---

### Task 5: 归因——OLS 回归 + cumulative（先于持仓可用）

**Files:** Create `app/report/attribution.py`、`app/api/report_api.py`（本任务只挂 attribution 端点的 factor/cumulative 段）+ `app/__init__.py` 注册 `bp_report`；Test `backtest/tests/test_attribution.py`

- [ ] **Step 1: 失败测试**（合成序列精确断言）：

```python
import numpy as np

class FactorAttributionTest(unittest.TestCase):
    def test_ols_beta_alpha_exact(self):
        # 基准日收益固定 0.001×N 天；策略日收益 = 0.02 + 1.5×基准 + 0（无噪声）
        # → beta≈1.5、alpha≈0.02（places=6）、R²≈1.0、t_stat 有限
        from app.report.attribution import factor_section
        bench = np.full(120, 0.001)
        strat = 0.02 + 1.5 * bench
        out = factor_section(strat, bench, window=60)
        self.assertAlmostEqual(out["beta"], 1.5, places=6)
        self.assertAlmostEqual(out["alpha"], 0.02, places=6)
        self.assertGreater(out["r_squared"], 0.999)
        self.assertEqual(len(out["rolling"]), 120)      # 前 window-1 位为 None

    def test_cumulative_curves(self):
        from app.report.attribution import cumulative_section
        out = cumulative_section([0.01, -0.01], [0.005, 0.005])
        self.assertEqual(len(out["dates"]), 2)
        self.assertAlmostEqual(out["active"][-1],
                               1.01 * 0.99 - 1.005 * 1.005, places=9)

    def test_degrade_on_short_series(self):
        from app.report.attribution import factor_section
        out = factor_section([0.01], [0.01], window=60)
        self.assertIsNone(out["beta"])
        self.assertIn("note", out)
```

- [ ] **Step 2: 跑失败**
- [ ] **Step 3: 实现** — 移植 `attribution_core.py` 的 `_attribution_ols`（numpy lstsq 求 beta/alpha、残差标准误 → t、R²）与 60 日滚动（逐窗 OLS，不足置 None）、`cumulative_section`（(1+r).cumprod，active=strat−bench）；输入 np.array 日收益（由 payload equity.nav/returns 差分：`r_t = nav_t/nav_{t-1} − 1`，首行用 returns[0] 若存在）。API：`GET /api/reports/<source>/<id>/attribution` → `{"factor": …, "cumulative": …, "brinson": {"value": null, "note": "该 run 无每日持仓产物，重跑后可用"}}`。缺 equity 或长度 < window 时按 vibe 降级（null+note，HTTP 200）。
- [ ] **Step 4: 跑通**
- [ ] **Step 5: Commit** `feat(report): 归因回归段（OLS beta/alpha/滚动 + cumulative）`

---

### Task 6: 行业映射 + Brinson 行业归因

**Files:** Create `app/report/industry.py`；Modify `app/report/attribution.py`（brinson_section + 端点接线）；Test `backtest/tests/test_attribution.py` 追加

- [ ] **Step 1: 失败测试**（可加性是硬不变量）：

```python
class BrinsonTest(unittest.TestCase):
    def test_three_factor_additivity(self):
        # 2 行业 3 标的 fixture：持仓权重/基准权重/日收益全部给定常数
        from app.report.attribution import brinson_section
        rows = [
            {"date": "d1", "security": "A", "industry": "金融", "weight": 0.5,
             "return": 0.02},
            {"date": "d1", "security": "B", "industry": "金融", "weight": 0.2,
             "return": 0.01},
            {"date": "d1", "security": "C", "industry": "医药", "weight": 0.3,
             "return": -0.01},
        ]   # 基准权重 {金融:0.5, 医药:0.5}；基准行业收益由同基准标的算
        out = brinson_section(rows, bench_weights={"金融": 0.5, "医药": 0.5})
        total_excess = out["portfolio_return"] - out["benchmark_return"]
        self.assertAlmostEqual(
            out["allocation"] + out["selection"] + out["interaction"],
            total_excess, places=9)
```

- [ ] **Step 2: 跑失败**
- [ ] **Step 3: 实现** — `industry.py`：`map_industries(symbols: list[str]) -> dict[str, str]`，先读 `jq_local_data` 现有申万成分/行业函数（grep 其模块内 industry/申万相关函数名后复用），进程内 dict 缓存，未命中标 "其他"。`brinson_section(position_rows, bench_weights=None, mode="asset_class")`：标的日收益由持仓行的 market_value 环比推（缺前值→当日基准行业收益代入）；基准默认等权（`auto_equal_weight`）或传入；经典 Brinson-Fachler：`alloc=Σ(w_i−w_bi)(r_bi−r_b)`、`sel=Σ w_bi(r_i−r_bi)`、`inter=Σ(w_i−w_bi)(r_i−r_bi)`（权重/收益均行业聚合）。持仓行先经 industry 映射聚合。**标的收益推不出时降级** `{"value": null, "note": "持仓权重不足以推收益"}`。端点 payload.capabilities.positions False → 直接 null+note。
- [ ] **Step 4: 跑通**
- [ ] **Step 5: Commit** `feat(report): Brinson 行业归因（申万映射 + 三因子可加）`

---

### Task 7: 组合工作室（risk_xray + rebalance_notes）

**Files:** Create `app/report/risk_xray.py`、`app/report/rebalance_notes.py`；`report_api.py` 挂 `/studio`；Test `backtest/tests/test_risk_xray.py`、`test_rebalance_notes.py`

- [ ] **Step 1: 失败测试**：

```python
class RiskXrayTest(unittest.TestCase):
    def test_hhi_and_effective_n(self):
        # 两标的等权 → HHI=0.5、有效 N=2；单标的 100% → HHI=1、N=1
        from app.report.risk_xray import compute_risk_xray
        out = compute_risk_xray({"d1": {"A": 0.5, "B": 0.5}})
        self.assertAlmostEqual(out["concentration"]["hhi"], 0.5)
        self.assertAlmostEqual(out["concentration"]["effective_n"], 2.0)
        out2 = compute_risk_xray({"d1": {"A": 1.0}})
        self.assertAlmostEqual(out2["concentration"]["hhi"], 1.0)

class RebalanceNotesTest(unittest.TestCase):
    def test_drift_and_turnover(self):
        # target {A:0.6,B:0.4}，actual {A:0.5,B:0.5} →
        # 换手=Σ|Δ|/2=0.1、最大漂移标的 A（-0.1）
        from app.report.rebalance_notes import compute_rebalance_notes
        out = compute_rebalance_notes(
            [{"date": "d1", "security": "A", "weight": 0.6},
             {"date": "d1", "security": "B", "weight": 0.4}],
            [{"date": "d1", "security": "A", "weight": 0.5},
             {"date": "d1", "security": "B", "weight": 0.5}])
        self.assertAlmostEqual(out[0]["turnover"], 0.1)
```

- [ ] **Step 2: 跑失败**
- [ ] **Step 3: 实现** — 从 vibe 对应函数移植：`compute_risk_xray(positions_by_date) -> {concentration(hhi, effective_n), volatility, drawdown{max, episodes}, tail{cvar_95}, diversification, correlation}`——输入只有权重×价格时：组合日收益由权重加权持仓日收益推（同 Task 6 推法），波动=std×√252、回撤 episodes 用 RunReport.vue 已有的「净值/历史峰值−1」口径、CVaR95=最差 5% 均值、相关性=持仓日收益两两相关矩阵（<2 期 → null+note）。`compute_rebalance_notes(target_rows, actual_rows)` 按日对齐权重向量 → 漂移/换手（vibe 的执行证据段本期以「实际持仓≠目标」差异行代替，注明）。`/api/reports/<source>/<id>/studio`：target_positions 为空（本期）→ `{"risk_xray": <算得出的部分>, "rebalance_notes": {"value": null, "note": "目标权重即将随引擎升级可用"}}`。
- [ ] **Step 4: 跑通**
- [ ] **Step 5: Commit** `feat(report): 组合工作室后端（risk x-ray + 调仓笔记）`

---

### Task 8: 验证（MC / bootstrap / walk-forward，固定种子）

**Files:** Create `app/report/validation.py`；`report_api.py` 挂 `/validation`；Test `backtest/tests/test_validation.py`

- [ ] **Step 1: 失败测试**：

```python
class ValidationTest(unittest.TestCase):
    def test_deterministic_with_seed(self):
        from app.report.validation import run_validation
        nav = [1.0]
        for r in [0.001, -0.002, 0.003, 0.0005, -0.001] * 40:
            nav.append(nav[-1] * (1 + r))
        a = run_validation(nav, seed=42)
        b = run_validation(nav, seed=42)
        self.assertEqual(a["monte_carlo"]["percentiles"],
                         b["monte_carlo"]["percentiles"])
        self.assertEqual(a["bootstrap"]["sharpe_ci"], b["bootstrap"]["sharpe_ci"])

    def test_walk_forward_segments(self):
        from app.report.validation import run_validation
        nav = [1.001 ** i for i in range(121)]
        out = run_validation(nav, seed=1, segments=3)
        self.assertEqual(len(out["walk_forward"]), 3)
        self.assertTrue(all("sharpe" in s for s in out["walk_forward"]))
```

- [ ] **Step 2: 跑失败**
- [ ] **Step 3: 实现** — 从 vibe `validation.py` 移植三件套，**显式 `np.random.default_rng(seed)`**（默认 seed=20261215）：MC=日收益随机重排 1000 次路径 → 总收益/最大回撤的 p5/p50/p95 带 + 实际值分位；bootstrap=有放回重采样日收益 2000 次 → 夏普与年化回撤 95% CI；walk_forward=净值等分 N 段各算夏普/收益。nav 长度 < 30 → 各段 null+note。
- [ ] **Step 4: 跑通**
- [ ] **Step 5: Commit** `feat(report): 验证统计（MC/bootstrap/walk-forward，固定种子可复现）`

---

### Task 9: 前端——RunReport tab 化 + 新 tab 组件 + tearsheet

**Files:** Modify `frontend/src/components/RunReport.vue`、`frontend/src/api/report.js`；Create `frontend/src/components/report/{PerfTab,PositionsTab,AttributionTab,StudioTab,ValidationTab}.vue`、`frontend/src/lib/tearsheet.js`

- [ ] **Step 1: api/report.js 扩展**：

```javascript
export function fetchReportSection(source, id, section) {
  return axiosInstance
    .get(`/api/reports/${source}/${encodeURIComponent(id)}/${section}`)
    .then((res) => res.data);
}
```

`fetchReport` 返回值补 `capabilities`（来自 Task 4 payload，三 adapter 透传）。

- [ ] **Step 2: RunReport.vue 改 tab 容器** — 保留 Hero/KPI/`report-body` 现有 Figure 01–03 与交易/指标段作为 **「研究仪表盘」与「图表」「交易」tab 的内容**（原 DOM 移入 `<el-tabs>` 同风格自绘 tab：`nav > button.tab-btn`，样式沿用现有 CSS 变量，不引组件库）；tab 列表按 capability 过滤：仪表盘(常开) / 图表(常开) / 绩效(常开) / 交易(常开) / 持仓(capabilities.positions) / 归因(常开，内部各段自降级) / 组合工作室(常开，内部降级) / 验证(有 equity 即开) / 代码(job 源折叠区搬 tab；paper 无 → 隐藏)。「持仓」「归因」「组合工作室」「验证」分别挂新组件，props：`source/id/capabilities`，组件内 `fetchReportSection` 自取数据 + loading/error 态 + null+note 灰字降级样式（复用 `.report-notice`）。
- [ ] **Step 3: tearsheet.js**（前端纯函数 + PerfTab 消费）：`monthlyReturns(dates, nav)`（按年月复利聚合矩阵，含 YTD 列）、`winRates(dailyReturns)`（日/周胜率）、`annualBreakdown(dates, nav)`（逐年收益/回撤/夏普）。**测试**：`frontend` 无测试基建——把三函数写成无框架依赖纯函数，`node --input-type=module` 手跑内置用例（`tearsheet.js` 尾注释里给 node 验证命令与期望值），构建通过 + 手动核对 2024-01→2024-03 fixture 月度值。
- [ ] **Step 4: PositionsTab** — 持仓权重堆叠面积图（echarts stack，按行业或标的 top10+其他）+ 最新日持仓表（symbol/权重/市值）；AttributionTab — 回归卡（beta/alpha/R²/滚动双线 echarts）+ Brinson 三因子条形（null 灰条+note）+ active 曲线；StudioTab — HHI/有效N/波动/尾部指标卡 + 相关性热力 + 调仓表（null 降级）；ValidationTab — MC 分位带（echarts 区间条）+ bootstrap CI 表 + walk-forward 分段表。
- [ ] **Step 5: 构建校验** `cd frontend && npm run build` 通过；本地打开一个 batch run 与 paper 账户的 `/reports/...` 页逐 tab 冒烟（存量三源旧内容不回归）。
- [ ] **Step 6: Commit** `feat(web): 报告页 tab 化——持仓/归因/组合工作室/验证/绩效 tearsheet`

---

### Task 10: 全量回归 + 文档

- [ ] **Step 1:** `cd backtest && .venv/bin/python -m unittest discover -s tests -p "test_*.py" -q` → 除 5 个既有失败外全绿。
- [ ] **Step 2:** 对一个近期成功 batch run 与一个 paper 账户调 `GET /api/reports/<source>/<id>/{attribution,studio,validation}` 冒烟（jq 存量 run 无 positions → brinson/studio 正确 null+note；validation 出结果）。
- [ ] **Step 3:** 更新 `docs/strategy-batch.md`（positions.json 产物、重跑补持仓提示）与 `docs/paper-trading.md`（paper_positions_daily）；新建 `docs/unified-report.md`（端点表 + capability 矩阵）。
- [ ] **Step 4:** Commit `docs: 报告系统端点与产物文档`

---

## Self-Review 结论

- Spec 覆盖：§3 落盘=T1-3（workbench job 不落持仓，capability 降级——与 spec「无产物隐藏」一致）；§4 归因=T5-6；§5 工作室=T7；§6 验证=T8；§11 tab 化=T9；§12 形态=T4-8。K 线图/运行卡片/token/列表页 = 计划 D。
- 类型一致性：持仓行统一 dict `{date, security, weight, market_value?}`；brinson/risk_xray/rebalance_notes 输入同构；端点降级统一 `{"value": null, "note": str}` 或段落级 null+note，HTTP 恒 200。
- 已知留白（执行时先 grep 确认，均给方法）：jq_compat 日终相位精确钩入点（T2）、`paper/engine.py` 结算事务点（T1 Step 4 grep）、jq_local_data 行业函数名（T6）、RunReport.vue 段号搬移（T9 按现文件 DOM 为准）。
