# 计划 B：模拟实盘盘中执行（分时/分笔 runner + supervisor）

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 模拟实盘账户支持盘中执行：`execution_mode='minute'`（分时分钟 K 线）与 `'tick'`（快照轮询）账户由每账户常驻 runner 子进程在交易日 09:15–15:30 执行——虚拟时钟驱动策略调度（jq `run_daily` 注册时刻精确派发 / rqalpha 每 bar `handle_bar`）、订单按分钟收盘价或最新快照价经现有 `PaperBroker` 全套规则撮合、崩溃干跑重放恢复、supervisor 单实例拉起/心跳 respawn/兜底 kill，配套盘中状态与分时净值 API/前端。

**Architecture:**
- **数据层**（paper.sqlite3，双兼容 DDL）：新增 `paper_minute_cache`（当日+近 N 日分钟 K 线缓存，审计/恢复重放/分时曲线数据源）、`paper_runners`（每账户一行：pid/心跳/status/next_fire_at）、`paper_fired_schedules`（当日已执行调度集合，下单去重落库）、`paper_intraday_equity`（盘中净值点）。
- **行情层**：`paper/minute_provider.py` 复用 `/api/market-data/minute-kline` 同款上游（新浪主/东财备 + 熔断，`app/api/market_data_api.py:662-820`）；`paper/snapshot_provider.py` 新建东财 push2 ulist（主）/新浪 hq（备）批量快照（多代码合并单请求、限频退避、熔断、stale 回退）。仓库内**无**现成快照批量实现（已核实：全仓库无 push2 ulist / hq.sinajs 引用）。
- **执行层**：`paper/runner.py`（`python -m app.paper.runner --account <id>` 子进程）持策略内存态全天：A 股时段状态机（9:15 init/before_trading_start → 9:30 撮合开启 → 11:30 午休睡到 13:00 → 15:00 停撮合 → 15:00 后收盘估值落净值 → after_trading_end → 退出）；撮合复用 `paper/broker.py` 全套规则（佣金/印花税/滑点/T+1/整手/拒单），成交价来源经 `SimSession.price_resolver` 参数化注入（日线路径零回归）；崩溃恢复用 `paper_minute_cache` 干跑重放（抑制下单）重建 `g`/context。
- **调度层**：`paper/supervisor.py`——后端进程内 APScheduler interval job + 文件锁单实例（沿用 `app/__init__.py:84-119` catchup 的 flock 模式，防 gunicorn 2 worker 重复拉起）；交易日判定、09:10 拉起、心跳丢 3 拍 respawn、15:45 兜底 kill、paused/删除即时终止。
- **兼容层**：`batch/jq_compat.py` 增可选 feed（`attach_feed`）：盘中由 runner feed 供数（`'1m'` 分钟历史/日线历史/快照报价/订单接 PaperBroker/注册时刻派发），`_feed is None` 时全部走原 rqalpha 子进程日线路径（batch 零回归）；`paper/rqalpha_shim.py` 侧新增 `paper/intraday_session.py`（`IntradaySimSession(SimSession)`：`'1m'` history_bars、分钟 bar_dict、虚拟时钟 context.now）。
- **API/前端**：`GET /api/paper/accounts/<id>/intraday`、`POST .../runner/stop`；前端 minute/tick 选项解禁、列表盘中状态徽章、详情页分时净值曲线。

**Tech Stack:** Flask + APScheduler（已有依赖，`app/market_data/scheduler.py`）、urllib（无新依赖）、sqlite/mariadb 双兼容 DDL（`DatabaseConnection`，`?` 占位符、`replace_into`）、unittest（venv 无 pytest）、Vue3 + chart.js（详情页已有 Chart.js 净值图，`PaperAccountDetail.vue:202`）。

**Spec:** `docs/superpowers/specs/2026-12-15-unified-strategy-paper-intraday-design.md` §6（盘中 runner）、§7（数据对接）、§8（API/配置）、§9（前端盘中部分）、§10（测试）、§11 阶段 4/5/6。

**与计划 A 的依赖关系（已交付现实，本计划直接消费）:**
- `strategies` 登记表 + `sync_registry`（`app/batch/registry.py`）；`paper_accounts` 已有 `strategy_uuid/execution_mode/minute_interval/window_start/window_end/snapshot_interval_sec` 六列（`app/paper/db.py:43-47`（sqlite DDL）/`132-136`（mariadb DDL）已落库、**零消费**——本计划消费）。
- `app/paper/strategy_source.py`：`load_code_for_account`（batch 行物化 `jq_<ref>` 包装体）、`materialize_batch_wrapper`、`engine_for_account`（**死接口，尾项 15——本计划 T6 接线**）。
- `PAPER_TRADE_CRON` 每日 15:30 引擎（`app/paper/engine.py` + `app/market_data/scheduler.py:130-190`）与启动 catchup flock（`app/__init__.py:84-119`）——daily 模式零改动，本计划只把 daily 引擎查询过滤为 `execution_mode='daily'`（T10）。
- 前端加入模拟实盘弹窗已存在（`frontend/src/components/AddPaperModal.vue:26-31`，minute/tick `<option disabled>`——T11 解禁）。
- 计划 A 尾项 3/5/7/12 随本计划 T12 处理；尾项 15 随 T6 接线。

**环境命令约定:**
- 后端测试（**venv 无 pytest，用 unittest**）：`cd /Users/halo/workspace/legacy-app/backtest && .venv/bin/python -m unittest discover -s tests -p "<file>.py" -v`；全量 `-p "test_*.py"`。**测试模块间可顶层互 import（只在 discover 下工作）**。
- 基线已知 5 个既有失败（test_login_api 2 errors + test_backtest_strategies_api 3 failures）**永不修**；其余失败即回归。
- 前端构建校验：`cd /Users/halo/workspace/legacy-app/frontend && npm run build`
- 提交身份：`git -c user.name=bloom8262 -c user.email=bloom8262@users.noreply.github.com commit ...`（消息尾一行 `Co-Authored-By: Claude Code <noreply@anthropic.com>`）
- **禁止**：自动重启 Docker 容器；改 compose；动语料库源文件。本地 dev 服务为 gunicorn :54321（`gunicorn.py`，workers=2、无 preload——supervisor 必须防双 worker，见 T10）。

**不动的东西:** daily 模式 15:30 引擎结算语义、batch 日线回测全链路（jq_compat 无 feed 路径）、rqalpha 子进程重放（`jq_replay.replay_account`）、撮合规则本身（broker 只加 `dry_run` 开关与价格来源参数化）、语料库。

**全局设计决策（执行时不得偏离；争议记入 commit message）:**
1. **撮合窗口**：仅 09:30–11:30 / 13:00–15:00 撮合。9:15–9:30 集合竞价段**不派发任何调度函数**（只跑 init/before_trading_start），此窗口内到达的订单一律拒单（原因「集合竞价时段不撮合」）；注册时刻早于 9:30 的 jq 调度（如 `run_daily(fn,'9:25')`）当日跳过并记 WARNING 运行日志。
2. **收盘估值时刻**：15:00 后首个 tick 即用最后一根分钟 bar 收盘价估值落库（分钟收盘≈日线收盘），不空等 15:30 日线发布；`window_end='15:30'` 仅作 supervisor 兜底 kill 期限。基准 `benchmark_close` 尽力取当日日线（未发布则 NULL）。
3. **下单去重语义**：at-most-once——调度派发前先把 key 落库（`paper_fired_schedules`），崩溃在「落库后/派发前」窗口会丢一次调度（好过重复下单，spec「不重复下单」优先）。
4. **tick 模式 rqalpha 风格策略**：`handle_bar` 按 `PAPER_TICK_HANDLE_BAR_INTERVAL_SEC`（默认 60s）节流调用（bar 由最新快照合成）；jq 风格仍按注册时刻派发（±一个快照间隔）。
5. **tick 模式崩溃恢复不做分钟级干跑重放**（无分钟缓存数据源）：只恢复库内持仓/现金 + 重跑 initialize/before_trading_start + 跳过已执行调度，运行日志记 WARNING（spec §6.3 以 paper_minute_cache 为源，tick 无此源——已裁定为接受的限制）。
6. **runner 进程内建最小 Flask app context**：`load_strategy`/`_storage_dirs`/`materialize_batch_wrapper` 依赖 `current_app.config['BACKTEST_BASE_DIR']`（`app/backtest/services/runner.py:291-315` `_base_dir`/`_storage_dirs` 已核实），runner 子进程无 Flask——main 内建 `Flask('paper_runner')` 并 push context（测试 fixture 同款模式）。

---

## 文件结构

```
backtest/app/paper/db.py                    # 改：4 张新表 DDL（sqlite+mariadb）+ 索引
backtest/app/config.py                      # 改：7 个 PAPER_INTRADAY_* / PAPER_* 配置项
backtest/app/paper/minute_provider.py       # 新：分钟 K 线 provider（minute-kline 同源上游）
backtest/app/paper/snapshot_provider.py     # 新：批量快照 provider（东财 ulist/新浪 hq）
backtest/app/paper/broker.py                # 改：dry_run 开关（干跑重放抑制下单）
backtest/app/paper/rqalpha_shim.py          # 改：SimSession.price_resolver 参数化
backtest/app/paper/intraday_session.py      # 新：IntradaySimSession/IntradayBarDict
backtest/app/batch/jq_compat.py             # 改：attach_feed + 盘中数据/下单/派发（无 feed 路径零回归）
backtest/app/paper/strategy_source.py       # 改：load_runtime_source_for_account（jq 原文解析）
backtest/app/paper/runner.py                # 新：runner 主进程（状态机/心跳/撮合/落库/恢复）
backtest/app/paper/supervisor.py            # 新：进程内 supervisor（flock 单实例/拉起/respawn/kill）
backtest/app/paper/engine.py                # 改：run_daily_for_all_accounts 过滤 execution_mode='daily'
backtest/app/__init__.py                    # 改：create_app 挂 init_intraday_supervisor
backtest/app/paper/service.py               # 改：get_intraday/stop_runner + summary 增 runner 字段
backtest/app/api/paper_api.py               # 改：/intraday 与 /runner/stop 端点
backtest/app/batch/registry.py              # 改：sync_registry 快照化 O(M²)→O(M)（尾项 5）
backtest/app/backtest/services/runner.py    # 改：_base_dir 无 Flask 上下文 env 兜底（尾项 3）
backtest/app/api/strategies_api.py          # 改：workspace DELETE 同删 .meta.json（尾项 12）
backtest/tests/test_paper_intraday_schema.py    # 新
backtest/tests/test_paper_minute_provider.py    # 新
backtest/tests/test_paper_snapshot_provider.py  # 新
backtest/tests/test_paper_intraday_session.py   # 新
backtest/tests/test_jq_compat_intraday.py       # 新
backtest/tests/test_paper_runner.py             # 新（FakeClock/fake provider 骨架；T6-T9 的 runner/tick/恢复用例同文件追加）
backtest/tests/test_paper_supervisor.py         # 新
backtest/tests/test_paper_intraday_api.py       # 新
backtest/tests/test_plan_b_residuals.py         # 新（尾项 3/5/7/12 回归）
frontend/src/api/paper.js                   # 改：getIntraday/stopRunner
frontend/src/components/AddPaperModal.vue   # 改：minute/tick 解禁 + interval 字段
frontend/src/pages/PaperTrading.vue         # 改：执行频率徽章 + 盘中状态列
frontend/src/pages/PaperAccountDetail.vue   # 改：分时净值曲线 + runner 状态/停止按钮
docs/paper-trading.md                       # 改：盘中模式/新配置/新端点
```

---

### Task 1: 盘中四表 DDL + 配置项

**Files:**
- Modify: `backtest/app/paper/db.py`（`_PAPER_DDL_SQLITE` 25-112、`_PAPER_DDL_MARIADB` 114-197——两份建表脚本末尾追加；`init_paper_database` 每次全量执行 DDL，`CREATE TABLE IF NOT EXISTS` 天然幂等，**无需**单独 ALTER 迁移）
- Modify: `backtest/app/config.py:85`（`PAPER_CATCHUP_ON_STARTUP` 之后追加配置块）
- Test: `backtest/tests/test_paper_intraday_schema.py`

- [ ] **Step 1: 写失败测试**

`backtest/tests/test_paper_intraday_schema.py`（fixture 模式对齐 `tests/test_paper_unified_strategy.py:49-77`：tmp 目录 + 环境变量 + Flask context）：

```python
# -*- coding: utf-8 -*-
"""计划 B 盘中表结构与配置项：建表幂等 / 双写入读取 / 配置默认值。"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

from flask import Flask

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class PaperIntradaySchemaTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self._old_env = {k: os.environ.get(k) for k in
                         ("BACKTEST_BASE_DIR", "BACKTEST_PAPER_DB_PATH")}
        os.environ["BACKTEST_BASE_DIR"] = str(self.base)
        os.environ["BACKTEST_PAPER_DB_PATH"] = str(self.base / "paper.sqlite3")
        app = Flask(__name__)
        app.config.update(DB_TYPE="sqlite",
                          BACKTEST_BASE_DIR=str(self.base), TESTING=True)
        self.app_ctx = app.app_context()
        self.app_ctx.push()

    def tearDown(self):
        self.app_ctx.pop()
        for k, v in self._old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self.tmp.cleanup()

    def _open(self):
        from app.paper.db import paper_transaction
        return paper_transaction()

    def test_tables_created_and_idempotent(self):
        from app.paper.db import init_paper_database
        from app.database import get_db_connection
        with get_db_connection("paper") as db:
            init_paper_database(db)
            init_paper_database(db)   # 幂等
            tables = {r["name"] for r in db.fetchall(
                "SELECT name FROM sqlite_master WHERE type='table'")}
        for name in ("paper_minute_cache", "paper_runners",
                     "paper_fired_schedules", "paper_intraday_equity"):
            self.assertIn(name, tables)

    def test_minute_cache_write_read(self):
        with self._open() as db:
            db.replace_into(
                "paper_minute_cache",
                ["order_book_id", "trade_date", "minute_dt", "interval_min",
                 "open", "high", "low", "close", "volume", "amount",
                 "fetched_at"],
                ("600519.XSHG", "2026-12-15", "2026-12-15 10:30:00", 1,
                 10.0, 10.5, 9.9, 10.2, 1000.0, 10200.0,
                 "2026-12-15T10:31:00"))
            row = db.fetchone(
                "SELECT * FROM paper_minute_cache"
                " WHERE order_book_id=? AND minute_dt=?",
                ("600519.XSHG", "2026-12-15 10:30:00"))
        self.assertIsNotNone(row)
        self.assertEqual(row["close"], 10.2)
        self.assertEqual(row["interval_min"], 1)

    def test_runner_and_fired_tables_roundtrip(self):
        with self._open() as db:
            db.replace_into(
                "paper_runners",
                ["account_id", "trade_date", "pid", "status", "started_at",
                 "last_heartbeat", "next_fire_at", "message"],
                ("acct1", "2026-12-15", 4242, "running",
                 "2026-12-15T09:15:00", "2026-12-15T10:00:00",
                 "2026-12-15T14:55:00", None))
            db.execute(
                """INSERT INTO paper_fired_schedules
                   (account_id, trade_date, schedule_key, fired_at)
                   VALUES (?,?,?,?)""",
                ("acct1", "2026-12-15", "0:run_daily(buy, '14:55')",
                 "2026-12-15T14:55:00"))
            db.replace_into(
                "paper_intraday_equity",
                ["account_id", "trade_date", "minute_dt", "total_value",
                 "cash", "market_value"],
                ("acct1", "2026-12-15", "2026-12-15 10:31:00",
                 1000000.0, 900000.0, 100000.0))
            run = db.fetchone(
                "SELECT * FROM paper_runners WHERE account_id='acct1'")
            fired = db.fetchall(
                "SELECT * FROM paper_fired_schedules WHERE account_id='acct1'")
            eq = db.fetchone(
                "SELECT * FROM paper_intraday_equity WHERE account_id='acct1'")
        self.assertEqual(run["pid"], 4242)
        self.assertEqual(run["status"], "running")
        self.assertEqual(len(fired), 1)
        self.assertEqual(eq["total_value"], 1000000.0)


class PaperIntradayConfigTestCase(unittest.TestCase):
    def test_config_defaults(self):
        from app.config import CONFIG
        from app.config import CONFIG_ENV
        cfg = CONFIG[CONFIG_ENV]
        self.assertTrue(getattr(cfg, "PAPER_INTRADAY_ENABLED"))
        self.assertEqual(cfg.PAPER_INTRADAY_SUPERVISOR_INTERVAL, 60)
        self.assertEqual(cfg.PAPER_SNAPSHOT_INTERVAL_SEC, 5)
        self.assertEqual(cfg.PAPER_RUNNER_HEARTBEAT_TIMEOUT, 90)
        self.assertEqual(cfg.PAPER_CONSECUTIVE_ERROR_LIMIT, 20)
        self.assertEqual(cfg.PAPER_MINUTE_RETENTION_DAYS, 5)
        self.assertEqual(cfg.PAPER_TICK_HANDLE_BAR_INTERVAL_SEC, 60)


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd backtest && .venv/bin/python -m unittest discover -s tests -p "test_paper_intraday_schema.py" -v`
Expected: `sqlite3.OperationalError: no such table: paper_minute_cache`（及 config 属性缺失 `AttributeError`）

- [ ] **Step 3: DDL 追加（paper/db.py）**

`_PAPER_DDL_SQLITE` 末尾（`CREATE INDEX ... idx_paper_positions_acct` 之后、结尾 `"""` 之前）追加：

```sql
CREATE TABLE IF NOT EXISTS paper_minute_cache (
    order_book_id TEXT NOT NULL,
    trade_date TEXT NOT NULL,
    minute_dt TEXT NOT NULL,
    interval_min INTEGER NOT NULL DEFAULT 1,
    open REAL,
    high REAL,
    low REAL,
    close REAL,
    volume REAL,
    amount REAL,
    fetched_at TEXT NOT NULL,
    PRIMARY KEY (order_book_id, minute_dt, interval_min)
);
CREATE INDEX IF NOT EXISTS idx_paper_minute_cache_date
    ON paper_minute_cache (trade_date);
CREATE TABLE IF NOT EXISTS paper_runners (
    account_id TEXT PRIMARY KEY,
    trade_date TEXT NOT NULL,
    pid INTEGER,
    status TEXT NOT NULL DEFAULT 'starting',
    started_at TEXT NOT NULL,
    last_heartbeat TEXT,
    next_fire_at TEXT,
    message TEXT
);
CREATE TABLE IF NOT EXISTS paper_fired_schedules (
    account_id TEXT NOT NULL,
    trade_date TEXT NOT NULL,
    schedule_key TEXT NOT NULL,
    fired_at TEXT NOT NULL,
    PRIMARY KEY (account_id, trade_date, schedule_key)
);
CREATE INDEX IF NOT EXISTS idx_paper_fired_date
    ON paper_fired_schedules (account_id, trade_date);
CREATE TABLE IF NOT EXISTS paper_intraday_equity (
    account_id TEXT NOT NULL,
    trade_date TEXT NOT NULL,
    minute_dt TEXT NOT NULL,
    total_value REAL NOT NULL,
    cash REAL NOT NULL,
    market_value REAL NOT NULL,
    PRIMARY KEY (account_id, trade_date, minute_dt)
);
```

`_PAPER_DDL_MARIADB` 末尾（`paper_bar_cache` 表定义之后）追加对应方言版本：

```sql
CREATE TABLE IF NOT EXISTS paper_minute_cache (
    order_book_id VARCHAR(32) NOT NULL,
    trade_date VARCHAR(10) NOT NULL,
    minute_dt VARCHAR(32) NOT NULL,
    interval_min INT NOT NULL DEFAULT 1,
    open DOUBLE,
    high DOUBLE,
    low DOUBLE,
    close DOUBLE,
    volume DOUBLE,
    amount DOUBLE,
    fetched_at VARCHAR(32) NOT NULL,
    PRIMARY KEY (order_book_id, minute_dt, interval_min),
    INDEX idx_paper_minute_cache_date (trade_date)
);
CREATE TABLE IF NOT EXISTS paper_runners (
    account_id VARCHAR(64) PRIMARY KEY,
    trade_date VARCHAR(10) NOT NULL,
    pid INT,
    status VARCHAR(16) NOT NULL DEFAULT 'starting',
    started_at VARCHAR(32) NOT NULL,
    last_heartbeat VARCHAR(32),
    next_fire_at VARCHAR(32),
    message TEXT
);
CREATE TABLE IF NOT EXISTS paper_fired_schedules (
    account_id VARCHAR(64) NOT NULL,
    trade_date VARCHAR(10) NOT NULL,
    schedule_key VARCHAR(256) NOT NULL,
    fired_at VARCHAR(32) NOT NULL,
    PRIMARY KEY (account_id, trade_date, schedule_key),
    INDEX idx_paper_fired_date (account_id, trade_date)
);
CREATE TABLE IF NOT EXISTS paper_intraday_equity (
    account_id VARCHAR(64) NOT NULL,
    trade_date VARCHAR(10) NOT NULL,
    minute_dt VARCHAR(32) NOT NULL,
    total_value DOUBLE NOT NULL,
    cash DOUBLE NOT NULL,
    market_value DOUBLE NOT NULL,
    PRIMARY KEY (account_id, trade_date, minute_dt)
);
```

注意：mariadb DDL 走 `_split_statements` 按 `;` 切分逐条执行（`db.py:224-225`），上述脚本无内嵌分号，安全。

- [ ] **Step 4: 配置项（config.py）**

`app/config.py` 中 `PAPER_CATCHUP_ON_STARTUP = ...`（85 行）之后追加：

```python
    # ---- 盘中 runner（计划 B：minute/tick 执行模式）----
    # 盘中引擎总开关（supervisor 消费；False 时不拉起任何 runner）
    PAPER_INTRADAY_ENABLED = _bool_from_env("PAPER_INTRADAY_ENABLED", True)
    # supervisor 轮询间隔（秒）
    PAPER_INTRADAY_SUPERVISOR_INTERVAL = _int_from_env(
        "PAPER_INTRADAY_SUPERVISOR_INTERVAL", 60)
    # 分笔模式快照轮询间隔默认值（账户级 snapshot_interval_sec 的缺省来源）
    PAPER_SNAPSHOT_INTERVAL_SEC = _int_from_env("PAPER_SNAPSHOT_INTERVAL_SEC", 5)
    # runner 心跳超时（秒）；超过 → supervisor kill + respawn
    PAPER_RUNNER_HEARTBEAT_TIMEOUT = _int_from_env(
        "PAPER_RUNNER_HEARTBEAT_TIMEOUT", 90)
    # 策略连续错误 N 次 → 自动暂停账户（spec §6.5）
    PAPER_CONSECUTIVE_ERROR_LIMIT = _int_from_env(
        "PAPER_CONSECUTIVE_ERROR_LIMIT", 20)
    # paper_minute_cache / paper_intraday_equity 保留天数
    PAPER_MINUTE_RETENTION_DAYS = _int_from_env("PAPER_MINUTE_RETENTION_DAYS", 5)
    # tick 模式 rqalpha 风格 handle_bar 节流间隔（秒；jq 调度派发不受此限）
    PAPER_TICK_HANDLE_BAR_INTERVAL_SEC = _int_from_env(
        "PAPER_TICK_HANDLE_BAR_INTERVAL_SEC", 60)
```

先读 `app/config.py:1-30` 确认 `_bool_from_env/_int_from_env` 辅助函数名与用法（已核实存在，83-85 行同款调用）。

- [ ] **Step 5: 跑测试确认通过**

Run: `cd backtest && .venv/bin/python -m unittest discover -s tests -p "test_paper_intraday_schema.py" -v`
Expected: 4 tests PASS

- [ ] **Step 6: Commit**

```bash
git add backtest/app/paper/db.py backtest/app/config.py backtest/tests/test_paper_intraday_schema.py
git -c user.name=bloom8262 -c user.email=bloom8262@users.noreply.github.com commit -m "feat(paper): 盘中四表（minute_cache/runners/fired_schedules/intraday_equity）+ 配置项

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 2: 分钟 K 线 provider（minute_provider）

**Files:**
- Create: `backtest/app/paper/minute_provider.py`
- Test: `backtest/tests/test_paper_minute_provider.py`

上游与 `/api/market-data/minute-kline` 完全同源（`app/api/market_data_api.py:703-762` 已核实：新浪 `quotes.sina.cn/.../CN_MarketDataService.getKLineData?symbol=&scale=&ma=no&datalen=`，东财 `push2his.eastmoney.com/api/qt/stock/kline/get?...&klt={scale}&fqt=0&...&lmt=`，东财行格式 `datetime,open,close,high,low,volume,amount`）。代码映射复用 `app/paper/data_provider.py:58-85` 的 `to_sina_symbol/to_eastmoney_secid`。熔断/退避模式同构 `DailyBarProvider`（`data_provider.py:129-131, 271-285`）。

- [ ] **Step 1: 写失败测试**

`backtest/tests/test_paper_minute_provider.py`（HTTP 全 mock：monkeypatch 模块级 `_http_get_json`；真实网络验证单独 skipUnless）：

```python
# -*- coding: utf-8 -*-
"""分钟 K 线 provider：新浪主/东财备、熔断、落缓存、TTL、保留期清理。"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

from flask import Flask

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

_SINA_BARS = [
    {"day": "2026-12-15 10:29:00", "open": "10.0", "high": "10.1",
     "low": "9.9", "close": "10.05", "volume": "1000"},
    {"day": "2026-12-15 10:30:00", "open": "10.05", "high": "10.2",
     "low": "10.0", "close": "10.15", "volume": "1200"},
]
_EM_BARS = [
    "2026-12-15 10:29:00,10.0,10.05,10.1,9.9,1000,10050",
    "2026-12-15 10:30:00,10.05,10.15,10.2,10.0,1200,12180",
]


class MinuteProviderTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self._old_env = {k: os.environ.get(k) for k in
                         ("BACKTEST_BASE_DIR", "BACKTEST_PAPER_DB_PATH")}
        os.environ["BACKTEST_BASE_DIR"] = str(self.base)
        os.environ["BACKTEST_PAPER_DB_PATH"] = str(self.base / "paper.sqlite3")
        app = Flask(__name__)
        app.config.update(DB_TYPE="sqlite",
                          BACKTEST_BASE_DIR=str(self.base), TESTING=True)
        self.app_ctx = app.app_context()
        self.app_ctx.push()

    def tearDown(self):
        self.app_ctx.pop()
        for k, v in self._old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self.tmp.cleanup()

    def _provider(self, interval=1):
        from app.paper.minute_provider import MinuteBarProvider
        return MinuteBarProvider(interval_min=interval)

    def test_sina_primary_and_cache_persist(self):
        import app.paper.minute_provider as mp
        calls = []

        def fake_http(url, referer=""):
            calls.append(url)
            if "sina.cn" in url:
                return list(_SINA_BARS)
                # 注意：fetch 失败时才会走到 eastmoney
            raise AssertionError("eastmoney 不应被调用")

        mp._http_get_json = fake_http
        try:
            p = self._provider()
            bars = p.get_bars("600519.XSHG")
            self.assertEqual(len(bars), 2)
            self.assertEqual(bars[-1]["close"], 10.15)
            self.assertEqual(bars[-1]["datetime"], "2026-12-15 10:30:00")
            self.assertIn("scale=1", calls[0])
            # 落库：直接查缓存表
            from app.paper.db import paper_transaction
            with paper_transaction() as db:
                row = db.fetchone(
                    "SELECT * FROM paper_minute_cache"
                    " WHERE order_book_id='600519.XSHG'"
                    " AND minute_dt='2026-12-15 10:30:00'")
            self.assertEqual(row["close"], 10.15)
        finally:
            import importlib
            importlib.reload(mp)

    def test_eastmoney_fallback(self):
        import app.paper.minute_provider as mp

        def fake_http(url, referer=""):
            if "sina.cn" in url:
                raise OSError("sina down")
            return {"data": {"klines": list(_EM_BARS)}}

        mp._http_get_json = fake_http
        try:
            p = self._provider()
            bars = p.get_bars("600519.XSHG")
            self.assertEqual(len(bars), 2)
            self.assertAlmostEqual(bars[-1]["amount"], 12180.0)
        finally:
            import importlib
            importlib.reload(mp)

    def test_circuit_breaker_and_all_sources_fail(self):
        import app.paper.minute_provider as mp
        mp._http_get_json = lambda url, referer="": (_ for _ in ()).throw(
            OSError("net down"))
        try:
            p = self._provider()
            for _ in range(mp._CIRCUIT_BREAK_THRESHOLD):
                with self.assertRaises(RuntimeError):
                    p.get_bars("600519.XSHG")
            self.assertTrue(p._breaker_open)
            # 熔断打开后不再尝试网络（直接抛 RuntimeError，带 cached=False）
            with self.assertRaises(RuntimeError):
                p.get_bars("600519.XSHG")
        finally:
            import importlib
            importlib.reload(mp)

    def test_ttl_cache_avoids_refetch(self):
        import app.paper.minute_provider as mp
        count = {"n": 0}

        def fake_http(url, referer=""):
            count["n"] += 1
            return list(_SINA_BARS)

        mp._http_get_json = fake_http
        try:
            p = self._provider()
            p.get_bars("600519.XSHG")
            p.get_bars("600519.XSHG")   # TTL 内命中内存
            self.assertEqual(count["n"], 1)
        finally:
            import importlib
            importlib.reload(mp)

    def test_load_cached_and_purge(self):
        import app.paper.minute_provider as mp
        mp._http_get_json = lambda url, referer="": list(_SINA_BARS)
        try:
            p = self._provider()
            p.get_bars("600519.XSHG")
            cached = p.load_cached("2026-12-15", "2026-12-15 00:00:00",
                                   "2026-12-15 23:59:59")
            self.assertEqual(len(cached), 2)
            removed = p.purge(retention_days=0)   # purge 严格「早于今日」；fixture 固定 12-15，系统日期只会前进，恒可清
            self.assertGreaterEqual(removed, 2)
            self.assertEqual(p.load_cached("2026-12-15",
                                           "2026-12-15 00:00:00",
                                           "2026-12-15 23:59:59"), [])
        finally:
            import importlib
            importlib.reload(mp)


@unittest.skipUnless(os.environ.get("PAPER_LIVE_NET") == "1",
                     "真实网络验证需 PAPER_LIVE_NET=1（手动执行）")
class MinuteProviderLiveTestCase(unittest.TestCase):
    def test_live_sina_minute(self):
        from app.paper.minute_provider import MinuteBarProvider
        p = MinuteBarProvider()
        bars = p.get_bars("000300.XSHG")
        self.assertTrue(bars)


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd backtest && .venv/bin/python -m unittest discover -s tests -p "test_paper_minute_provider.py" -v`
Expected: `ModuleNotFoundError: No module named 'app.paper.minute_provider'`

- [ ] **Step 3: 实现 minute_provider.py**

```python
# -*- coding: utf-8 -*-
"""盘中分钟 K 线 provider（计划 B §7）。

与 GET /api/market-data/minute-kline 同款上游：新浪主（getKLineData，
scale=分钟周期）/ 东财备（push2his kline，klt=分钟周期）+ 连续失败熔断
（模式同构 DailyBarProvider，data_provider.py:129-131/271-285）。

与日线 provider 的差异：
- 数据粒度是分钟（minute_dt 'YYYY-MM-DD HH:MM:SS'），按 interval_min
  （账户 minute_interval，1/5/15）拉取；
- 抓取结果落 paper_minute_cache（当日 + 近 N 日，purge 清理）——审计、
  崩溃恢复重放、分时净值曲线的共同数据源；
- 进程内 TTL 短缓存（盘中数据滚动更新，30s 内不重复抓取）。

实例非线程安全（每 runner 进程单实例）；网络异常向上抛 RuntimeError，
退避重试由 runner 侧负责（本模块只管源选择与熔断）。
"""
from __future__ import annotations

import json
import logging
import threading
import time
import urllib.request
from datetime import datetime, timedelta

from app.paper.data_provider import (to_eastmoney_secid, to_sina_symbol)

logger = logging.getLogger(__name__)

_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"
_HTTP_TIMEOUT = 10.0
_CIRCUIT_BREAK_THRESHOLD = 5
_TTL_SECONDS = 30
_SINA_MAX_DATALEN = 1023

_SINA_URL = (
    "https://quotes.sina.cn/cn/api/json_v2.php/"
    "CN_MarketDataService.getKLineData"
    "?symbol={sina_symbol}&scale={scale}&ma=no&datalen={limit}")
_EM_URL = (
    "https://push2his.eastmoney.com/api/qt/stock/kline/get"
    "?secid={secid}&fields1=f1,f2,f3,f4,f5,f6"
    "&fields2=f51,f52,f53,f54,f55,f56,f57"
    "&klt={scale}&fqt=0&beg=0&end=20500101&lmt={limit}")


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _http_get_json(url: str, referer: str = ""):
    headers = {"User-Agent": _UA}
    if referer:
        headers["Referer"] = referer
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=_HTTP_TIMEOUT) as resp:
        return json.loads(resp.read().decode("utf-8"))


def normalize_minute_dt(value) -> str | None:
    """'2026-12-15 10:30:00' / '2026-12-15 10:30' / ISO-T 形态 → 规范串。

    无法解析返回 None（脏数据行跳过）。秒位缺失补 :00。
    """
    s = str(value).strip().replace("T", " ")
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(s[:len(fmt) + 2], fmt).strftime(
                "%Y-%m-%d %H:%M:%S")
        except ValueError:
            continue
    return None


def _to_float(value):
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return v if v == v else None    # NaN 过滤


class MinuteBarProvider:
    """分钟 K 线：get_bars（抓取+落缓存）/ load_cached（重放读缓存）/ purge。"""

    def __init__(self, interval_min: int = 1, limit: int = 500):
        if int(interval_min) not in (1, 5, 15):
            raise ValueError(f"interval_min 必须是 1/5/15，收到 {interval_min}")
        self.interval_min = int(interval_min)
        self.limit = max(60, min(int(limit), _SINA_MAX_DATALEN))
        self._mem: dict[str, tuple[float, list[dict]]] = {}   # obid -> (ts, bars)
        self._lock = threading.Lock()
        self._consecutive_failures = 0
        self._breaker_open = False

    # ---------- DB ----------

    def _tx(self):
        from app.paper.db import paper_transaction
        return paper_transaction()

    def _save_bars(self, obid: str, bars: list[dict]) -> None:
        if not bars:
            return
        fetched_at = _now_iso()
        with self._tx() as db:
            for bar in bars:
                db.replace_into(
                    "paper_minute_cache",
                    ["order_book_id", "trade_date", "minute_dt",
                     "interval_min", "open", "high", "low", "close",
                     "volume", "amount", "fetched_at"],
                    (obid, bar["datetime"][:10], bar["datetime"],
                     self.interval_min, bar.get("open"), bar.get("high"),
                     bar.get("low"), bar.get("close"), bar.get("volume"),
                     bar.get("amount"), fetched_at))

    def load_cached(self, trade_date: str, start_dt: str, end_dt: str,
                    order_book_id: str | None = None) -> list[dict]:
        """读缓存（崩溃恢复重放数据源；不发起网络）。

        order_book_id 可选过滤（T6 feed / T9 重放按标的取数）；返回形态
        不变（datetime/open/high/low/close/volume/amount）。
        """
        sql = ("""SELECT minute_dt, open, high, low, close, volume, amount
                  FROM paper_minute_cache
                  WHERE trade_date = ? AND interval_min = ?
                    AND minute_dt >= ? AND minute_dt <= ?""")
        params: list = [trade_date, self.interval_min, start_dt, end_dt]
        if order_book_id:
            sql += " AND order_book_id = ?"
            params.append(str(order_book_id))
        sql += " ORDER BY minute_dt"
        with self._tx() as db:
            rows = db.fetchall(sql, tuple(params))
        return [{"datetime": r["minute_dt"], "open": r["open"],
                 "high": r["high"], "low": r["low"], "close": r["close"],
                 "volume": r["volume"], "amount": r["amount"]}
                for r in rows or []]

    def purge(self, retention_days: int) -> int:
        """删除早于（今天 - retention_days）的缓存行；返回删除行数。"""
        cutoff = (datetime.now().date()
                  - timedelta(days=max(0, int(retention_days)))).isoformat()
        with self._tx() as db:
            rows = db.fetchall(
                "SELECT COUNT(*) AS n FROM paper_minute_cache"
                " WHERE trade_date < ?", (cutoff,))
            n = int(rows[0]["n"]) if rows else 0
            db.execute("DELETE FROM paper_minute_cache WHERE trade_date < ?",
                       (cutoff,))
            db.execute(
                "DELETE FROM paper_intraday_equity WHERE trade_date < ?",
                (cutoff,))
        return n

    # ---------- 网络 ----------

    def _fetch_sina(self, obid: str) -> list[dict]:
        url = _SINA_URL.format(sina_symbol=to_sina_symbol(obid),
                               scale=self.interval_min, limit=self.limit)
        payload = _http_get_json(url, referer="https://finance.sina.com.cn")
        if not isinstance(payload, list):
            raise ValueError(f"新浪返回异常数据: {str(payload)[:200]}")
        bars = []
        for item in payload or []:
            dt = normalize_minute_dt(item.get("day"))
            if not dt:
                continue
            close = _to_float(item.get("close"))
            if close is None or close <= 0:
                continue
            bars.append({
                "datetime": dt,
                "open": _to_float(item.get("open")),
                "high": _to_float(item.get("high")),
                "low": _to_float(item.get("low")),
                "close": close,
                "volume": _to_float(item.get("volume")) or 0.0,
                "amount": _to_float(item.get("amount")),
            })
        bars.sort(key=lambda b: b["datetime"])
        return bars

    def _fetch_eastmoney(self, obid: str) -> list[dict]:
        url = _EM_URL.format(secid=to_eastmoney_secid(obid),
                             scale=self.interval_min, limit=self.limit)
        payload = _http_get_json(url, referer="https://quote.eastmoney.com/")
        klines = ((payload or {}).get("data") or {}).get("klines") or []
        bars = []
        for line in klines:
            parts = str(line).split(",")
            if len(parts) < 7:
                continue
            dt = normalize_minute_dt(parts[0])
            close = _to_float(parts[2])
            if not dt or close is None or close <= 0:
                continue
            bars.append({
                "datetime": dt,
                "open": _to_float(parts[1]),
                "close": close,
                "high": _to_float(parts[3]),
                "low": _to_float(parts[4]),
                "volume": _to_float(parts[5]),
                "amount": _to_float(parts[6]),
            })
        bars.sort(key=lambda b: b["datetime"])
        return bars

    # ---------- 对外 ----------

    def get_bars(self, obid: str) -> list[dict]:
        """最新 limit 根分钟 bar（升序）。TTL 内存命中免抓取。

        双源全失败且无缓存 → RuntimeError（runner 记退避重试）；
        熔断打开后跳过东财（新浪单源）。
        """
        now = time.monotonic()
        cached = self._mem.get(obid)
        if cached and now - cached[0] < _TTL_SECONDS:
            return cached[1]
        with self._lock:
            errors = []
            sources = [("sina", lambda: self._fetch_sina(obid))]
            if not self._breaker_open:
                # 新浪主、东财备（append 保持 sina 在前；勿写 insert(0)）
                sources.append(("eastmoney",
                                lambda: self._fetch_eastmoney(obid)))
            for name, fetcher in sources:
                try:
                    bars = fetcher()
                    if name == "eastmoney":
                        self._consecutive_failures = 0
                    if bars:
                        self._save_bars(obid, bars)
                        self._mem[obid] = (now, bars)
                        return bars
                except Exception as exc:  # noqa: BLE001 — 备源降级
                    errors.append(f"{name}: {exc}")
                    if name == "eastmoney":
                        self._consecutive_failures += 1
                        if (self._consecutive_failures
                                >= _CIRCUIT_BREAK_THRESHOLD):
                            self._breaker_open = True
                            logger.warning(
                                "eastmoney minute kline unreachable after %d"
                                " failures; circuit breaker open",
                                self._consecutive_failures)
                    logger.warning("minute provider fetch %s [%s] failed: %s",
                                   obid, name, exc)
            raise RuntimeError(
                f"分钟行情源均不可用（{obid}）: {'; '.join(errors)}")
```

注意（执行期核实点）：新浪 getKLineData 分钟接口的 `day` 字段实际格式以现场为准（`normalize_minute_dt` 已兼容 `HH:MM` / `HH:MM:SS` / ISO-T 三形态）；若现场返回带 `+08:00` 等时区尾巴，在 `normalize_minute_dt` 截断处理并在 commit message 注明。

- [ ] **Step 4: 跑测试确认通过 + 相关回归**

Run: `cd backtest && .venv/bin/python -m unittest discover -s tests -p "test_paper_minute_provider.py" -v`
Expected: 5 PASS + 1 skipped（live）

- [ ] **Step 5: Commit**

```bash
git add backtest/app/paper/minute_provider.py backtest/tests/test_paper_minute_provider.py
git -c user.name=bloom8262 -c user.email=bloom8262@users.noreply.github.com commit -m "feat(paper): 分钟 K 线 provider（minute-kline 同源上游+熔断+paper_minute_cache）

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 3: 批量快照 provider（snapshot_provider）

**Files:**
- Create: `backtest/app/paper/snapshot_provider.py`
- Test: `backtest/tests/test_paper_snapshot_provider.py`

**仓库现状（已核实）：** 全仓库无东财 push2 ulist / 新浪 hq 批量快照实现——本模块全新建。上游选择：东财 `push2.eastmoney.com/api/qt/ulist.np/get`（主，JSON，多代码 `secids=1.600519,0.000001` 合并单请求）；新浪 `hq.sinajs.cn/list=sh600519,sz000001`（备，GBK 文本行解析）。**两个上游的字段序/编码须现场 live 验证**（测试里以固定样例 mock，解析代码对缺字段防御）。

- [ ] **Step 1: 写失败测试**

`backtest/tests/test_paper_snapshot_provider.py`：

```python
# -*- coding: utf-8 -*-
"""快照 provider：多代码合并请求、东财主/新浪备、限频退避、熔断、stale 回退。"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

_EM_PAYLOAD = {"data": {"diff": [
    {"f2": 10.15, "f3": 1.2, "f6": 1.2e7, "f12": "600519", "f14": "贵州茅台"},
    {"f2": 5.05, "f3": -0.3, "f6": 3.0e6, "f12": "510300", "f14": "沪深300ETF"},
]}}
# 新浪 hq_str 格式：名称,今开,昨收,现价,最高,最低,...,成交量(股),成交额(元),日期,时间
_SINA_TEXT = (
    'var hq_str_sh600519="贵州茅台,1500.00,1502.00,1505.00,1510.00,'
    '1495.00,1504.99,1505.00,30000,4.5e+09,1504.99,100,1505.00,200,'
    '0,0,0,0,0,0,2026-12-15,14:59:59,00";\n'
    'var hq_str_sh510300="沪深300ETF,3.98,3.99,4.01,4.02,3.97,4.01,'
    '4.01,8000000,3.2e+07,4.01,9000,4.00,8000,0,0,0,0,0,0,'
    '2026-12-15,14:59:59,00";\n'
)


class SnapshotProviderTestCase(unittest.TestCase):
    def setUp(self):
        import app.paper.snapshot_provider as sp
        self.sp = sp
        sp._min_request_interval = 0.0   # 测试免限频等待

    def _provider(self):
        return self.sp.SnapshotProvider()

    def test_eastmoney_primary(self):
        calls = []

        def fake_json(url, referer=""):
            calls.append(url)
            return dict(_EM_PAYLOAD)

        self.sp._http_get_json = fake_json
        try:
            snaps = self._provider().get_snapshots(
                ["600519.XSHG", "510300.XSHG"])
            self.assertEqual(snaps["600519.XSHG"]["last_price"], 10.15)
            self.assertEqual(snaps["600519.XSHG"]["name"], "贵州茅台")
            self.assertEqual(snaps["510300.XSHG"]["last_price"], 5.05)
            self.assertFalse(snaps["600519.XSHG"]["stale"])
            self.assertEqual(len(calls), 1)   # 多代码合并单请求
            self.assertIn("secids=1.600519", calls[0])
            self.assertIn("0.510300", calls[0])
        finally:
            import importlib
            importlib.reload(self.sp)

    def test_sina_fallback_and_gbk_parse(self):
        def fake_json(url, referer=""):
            raise OSError("em down")

        def fake_text(url, referer=""):
            return _SINA_TEXT.encode("gbk")

        self.sp._http_get_json = fake_json
        self.sp._http_get_bytes = fake_text
        try:
            snaps = self._provider().get_snapshots(["600519", "510300"])
            self.assertAlmostEqual(snaps["600519.XSHG"]["last_price"],
                                   1505.00)
            self.assertEqual(snaps["600519.XSHG"]["preclose"], 1502.00)
            self.assertAlmostEqual(snaps["510300.XSHG"]["last_price"], 4.01)
        finally:
            import importlib
            importlib.reload(self.sp)

    def test_stale_fallback_on_total_failure(self):
        state = {"ok": True}

        def fake_json(url, referer=""):
            if state["ok"]:
                return dict(_EM_PAYLOAD)
            raise OSError("down")

        self.sp._http_get_json = fake_json
        # sina 备源同样掐死（不 patch 会打真实网络 → stale=False 假失败）
        self.sp._http_get_bytes = lambda url, referer="": (
            _ for _ in ()).throw(OSError("down"))
        try:
            p = self._provider()
            p.get_snapshots(["600519.XSHG"])
            state["ok"] = False
            snaps = p.get_snapshots(["600519.XSHG"])
            # 双源全失败但有上次成功值 → stale 回退（runner 决定拒撮合阈值）
            self.assertTrue(snaps["600519.XSHG"]["stale"])
            self.assertEqual(snaps["600519.XSHG"]["last_price"], 10.15)
        finally:
            import importlib
            importlib.reload(self.sp)

    def test_circuit_breaker(self):
        self.sp._http_get_json = lambda url, referer="": (_ for _ in ()
                                                          ).throw(OSError("x"))
        self.sp._http_get_bytes = lambda url, referer="": (_ for _ in ()
                                                           ).throw(OSError("x"))
        try:
            p = self._provider()
            for _ in range(self.sp._CIRCUIT_BREAK_THRESHOLD):
                with self.assertRaises(RuntimeError):
                    p.get_snapshots(["600519.XSHG"])
            self.assertTrue(p._breaker_open)
        finally:
            import importlib
            importlib.reload(self.sp)

    def test_batch_split_over_50(self):
        seen = []

        def fake_json(url, referer=""):
            seen.append(url)
            return {"data": {"diff": []}}

        self.sp._http_get_json = fake_json
        try:
            codes = [f"60{i:04d}.XSHG" for i in range(120)]
            with self.assertRaises(Exception):
                # diff 为空 → 全代码无报价 → RuntimeError（无 stale）
                self._provider().get_snapshots(codes)
            self.assertEqual(len(seen), 3)   # 120 代码 → 3 批（每批 <=50）
        finally:
            import importlib
            importlib.reload(self.sp)


@unittest.skipUnless(os.environ.get("PAPER_LIVE_NET") == "1",
                     "真实网络验证需 PAPER_LIVE_NET=1（手动执行）")
class SnapshotProviderLiveTestCase(unittest.TestCase):
    def test_live_eastmoney(self):
        from app.paper.snapshot_provider import SnapshotProvider
        snaps = SnapshotProvider().get_snapshots(["000300.XSHG", "510300.XSHG"])
        self.assertTrue(all(s.get("last_price") for s in snaps.values()))

    def test_live_sina(self):
        import app.paper.snapshot_provider as sp
        orig = sp._http_get_json
        sp._http_get_json = lambda url, referer="": (_ for _ in ()
                                                     ).throw(OSError("force sina"))
        try:
            snaps = sp.SnapshotProvider().get_snapshots(["510300"])
            self.assertTrue(snaps["510300.XSHG"]["last_price"])
        finally:
            sp._http_get_json = orig


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd backtest && .venv/bin/python -m unittest discover -s tests -p "test_paper_snapshot_provider.py" -v`
Expected: `ModuleNotFoundError: No module named 'app.paper.snapshot_provider'`

- [ ] **Step 3: 实现 snapshot_provider.py**

```python
# -*- coding: utf-8 -*-
"""level-1 批量快照 provider（计划 B §7：分笔模式数据源）。

上游：东财 push2 ulist（主，JSON）/ 新浪 hq.sinajs.cn（备，GBK 文本）。
多代码合并单请求（东财每批 <=50 个 secid；新浪 list= 逗号拼接）。

防护（模式同构 DailyBarProvider/MinuteBarProvider）：
- 限频：相邻网络请求最小间隔 _min_request_interval 秒（进程级）；
- 退避：连续失败后请求间隔指数增长（封顶 _MAX_BACKOFF）；
- 熔断：连续失败达阈值 → _breaker_open（跳过网络，只用 stale）；
- stale 回退：网络全失败但有上次成功快照 → 返回带 stale=True 与 age_sec，
  由 runner 决定拒撮合（spec §6.5：当日累计失败超阈值 → 本 bar 拒撮合）。

字段口径（现场 live 验证为准，解析对缺字段防御）：
- 东财 ulist fields：f2=最新价 f3=涨跌幅 f6=成交额 f12=代码 f14=名称
- 新浪 hq_str：名称,今开,昨收,现价,最高,最低,买一,卖一,成交量(股),
  成交额(元),...,日期,时间
"""
from __future__ import annotations

import json
import logging
import threading
import time
import urllib.request
from datetime import datetime

from app.paper.data_provider import to_eastmoney_secid, to_sina_symbol

logger = logging.getLogger(__name__)

_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"
_HTTP_TIMEOUT = 8.0
_CIRCUIT_BREAK_THRESHOLD = 5
_MAX_BACKOFF = 30.0
_min_request_interval = 1.0     # 模块级：测试可置 0

_EM_ULIST_URL = (
    "https://push2.eastmoney.com/api/qt/ulist.np/get"
    "?fltt=2&invt=2&secids={secids}"
    "&fields=f2,f3,f6,f12,f14")
_SINA_HQ_URL = "https://hq.sinajs.cn/list={symbols}"


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _http_get_json(url: str, referer: str = ""):
    headers = {"User-Agent": _UA}
    if referer:
        headers["Referer"] = referer
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=_HTTP_TIMEOUT) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _http_get_bytes(url: str, referer: str = "") -> bytes:
    headers = {"User-Agent": _UA, "Referer": referer}
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=_HTTP_TIMEOUT) as resp:
        return resp.read()


def _to_float(value):
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return v if v == v else None


class SnapshotProvider:
    """get_snapshots(codes) -> {obid: {'last_price','preclose','name',
    'volume','amount','ts','stale','age_sec'}}。"""

    def __init__(self, batch_size: int = 50):
        self.batch_size = max(1, min(int(batch_size), 80))
        self._lock = threading.Lock()
        self._last_request_ts = 0.0
        self._backoff = 0.0
        self._consecutive_failures = 0
        self._breaker_open = False
        self._last_good: dict[str, dict] = {}    # obid -> snapshot（含 ts）

    # ---------- 限频/退避 ----------

    def _throttle(self):
        wait = max(_min_request_interval, self._backoff)
        delta = time.monotonic() - self._last_request_ts
        if delta < wait:
            time.sleep(wait - delta)
        self._last_request_ts = time.monotonic()

    def _note_success(self):
        self._consecutive_failures = 0
        self._backoff = 0.0

    def _note_failure(self, errors: list[str]):
        self._consecutive_failures += 1
        self._backoff = min(_MAX_BACKOFF,
                            max(self._backoff, 1.0) * 2 if self._backoff else 2.0)
        if self._consecutive_failures >= _CIRCUIT_BREAK_THRESHOLD:
            self._breaker_open = True
            logger.warning("snapshot provider circuit breaker open after %d"
                           " consecutive failures", self._consecutive_failures)

    # ---------- 上游解析 ----------

    def _fetch_eastmoney(self, batch: list[str]) -> dict[str, dict]:
        secids = ",".join(to_eastmoney_secid(c) for c in batch)
        payload = _http_get_json(
            _EM_ULIST_URL.format(secids=secids),
            referer="https://quote.eastmoney.com/")
        diff = ((payload or {}).get("data") or {}).get("diff") or []
        by_code = {}
        for item in diff:
            code = str(item.get("f12") or "")
            if not code:
                continue
            by_code[code] = item
        out = {}
        for obid in batch:
            code = to_sina_symbol(obid)[2:]
            item = by_code.get(code)
            if not item:
                continue
            price = _to_float(item.get("f2"))
            if price is None or price <= 0:
                continue    # 停牌 f2='-'
            out[obid] = {
                "last_price": price,
                "preclose": None,
                "name": str(item.get("f14") or obid),
                "volume": None,
                "amount": _to_float(item.get("f6")),
            }
        return out

    def _fetch_sina(self, batch: list[str]) -> dict[str, dict]:
        symbols = ",".join(to_sina_symbol(c) for c in batch)
        raw = _http_get_bytes(_SINA_HQ_URL.format(symbols=symbols),
                              referer="https://finance.sina.com.cn")
        text = raw.decode("gbk", errors="replace")
        out = {}
        for line in text.splitlines():
            # 形态：var hq_str_sh600519="a,b,c,...";
            if "=" not in line or '"' not in line:
                continue
            symbol = line.split("hq_str_")[-1].split("=")[0].strip()
            body = line.split('"')[1] if '"' in line else ""
            parts = body.split(",")
            if len(parts) < 10 or not symbol:
                continue
            obid = symbol[2:] + (".XSHG" if symbol.startswith("sh")
                                 else ".XSHE")
            price = _to_float(parts[3])
            if price is None:
                continue
            out[obid] = {
                "last_price": price,
                "preclose": _to_float(parts[2]),
                "name": parts[0],
                "volume": _to_float(parts[8]),
                "amount": _to_float(parts[9]),
            }
        return out

    # ---------- 对外 ----------

    def get_snapshots(self, codes: list[str]) -> dict[str, dict]:
        codes = [str(c).strip() for c in (codes or []) if str(c).strip()]
        if not codes:
            return {}
        now_ts = time.monotonic()
        if self._breaker_open and self._last_good:
            return self._stale_view(codes, now_ts)
        if self._breaker_open:
            raise RuntimeError("快照源熔断中且无历史快照")

        errors = []
        fetched: dict[str, dict] = {}
        with self._lock:
            for i in range(0, len(codes), self.batch_size):
                batch = codes[i:i + self.batch_size]
                self._throttle()
                for name, fetcher in (("eastmoney", self._fetch_eastmoney),
                                      ("sina", self._fetch_sina)):
                    try:
                        got = fetcher(batch)
                        for obid, snap in got.items():
                            fetched[obid] = snap
                        break
                    except Exception as exc:  # noqa: BLE001 — 备源降级
                        errors.append(f"{name}[{batch[0]}..]: {exc}")
                        logger.warning("snapshot fetch %s failed: %s",
                                       name, exc)
                else:
                    continue
        missing = [c for c in codes if c not in fetched]
        if fetched:
            self._note_success()
            for obid, snap in fetched.items():
                snap = dict(snap)
                snap.update({"ts": _now_iso(), "stale": False, "age_sec": 0.0,
                             "_mono_ts": now_ts})
                self._last_good[obid] = snap
        if missing:
            if not fetched:
                self._note_failure(errors)
                if self._last_good:
                    return self._stale_view(missing, now_ts)
                raise RuntimeError(
                    f"快照源均不可用: {'; '.join(errors[:4])}")
            # 部分缺失（单代码无报价）→ 用 stale 值补缺并标记
            for obid in missing:
                if obid in self._last_good:
                    fetched[obid] = self._last_good[obid]
        return fetched

    def _stale_view(self, codes: list[str], now_ts: float) -> dict[str, dict]:
        out = {}
        for obid in codes:
            snap = self._last_good.get(obid)
            if not snap:
                continue
            item = {k: v for k, v in snap.items() if not k.startswith("_")}
            item["stale"] = True
            item["age_sec"] = round(now_ts - snap.get("_mono_ts", now_ts), 1)
            out[obid] = item
        return out
```

实现注意点（执行期核实）：
- 新浪 `hq_str` 字段序以现场 live 输出为准（测试样例按标准 level-1 格式假定：`[0]名称 [1]今开 [2]昨收 [3]现价 [8]成交量 [9]成交额`）；live 验证不符时按实际调整索引并在 commit message 记录。
- 东财 ulist `diff` 在部分版本为 dict（键为序号）而非 list——解析处 `or []` 后逐项 `item.get` 已按 list 假定；live 若为 dict 则改 `list(diff.values())`（一行改动，live 测试会暴露）。

- [ ] **Step 4: 跑测试确认通过 + 回归**

Run: `cd backtest && .venv/bin/python -m unittest discover -s tests -p "test_paper_snapshot_provider.py" -v`
Expected: 5 PASS + 2 skipped（live）

- [ ] **Step 5: Commit**

```bash
git add backtest/app/paper/snapshot_provider.py backtest/tests/test_paper_snapshot_provider.py
git -c user.name=bloom8262 -c user.email=bloom8262@users.noreply.github.com commit -m "feat(paper): level-1 批量快照 provider（东财 ulist/新浪 hq，限频退避熔断 stale 回退）

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 4: 撮合参数化（price_resolver / dry_run）+ IntradaySimSession

**Files:**
- Modify: `backtest/app/paper/rqalpha_shim.py`（`SimSession.__init__` 246-259——加 keyword-only `price_resolver=None`；`execution_price` 263-275——顶部插 resolver 分支；`BarShim` 138-160 / `LazyBarDict` 163-216 只读不改）
- Modify: `backtest/app/paper/broker.py`（`__init__` 76-95——加 `dry_run=False`；`_do_buy` 152-186 / `_do_sell` 188-227——校验后、状态变更前插干跑守卫；`order_shares/order_value/order_percent/order_target/order_target_value/order_target_percent` 232-283 不动）
- Create: `backtest/app/paper/intraday_session.py`（`IntradaySimSession` + `IntradayBarDict`）
- Test: `backtest/tests/test_paper_intraday_session.py`

设计核实结论（已实地读码修正，与计划初稿的差异以本节为准）：
- `PaperBroker` 关键字构造（broker.py:76-95）：`account_id/trade_date/cash/commission_rate/min_commission/stamp_tax_rate/slippage_bp/t_plus_one/lot_size/positions`；撮合原语 `_do_buy(obid, quantity, base_price)` / `_do_sell(...)` 返回 `(PaperTrade|None, reason|None)` 二元组，成交价来自 `base_price` 入参（滑点经 `_fill_price`）——**broker 价格来源已参数化，只缺「干跑」开关**。干跑语义：校验（数量/价格/T+1/资金整手递减）照常走，**状态变更（现金/持仓/trades）零发生**，但返回**合成 PaperTrade**（`PaperTrade.new(...)`，不进 `self.trades` 列表）——崩溃重放时策略侧 `order(...)` 返回值形态与实盘一致，g 状态重建保真。
- `SimSession.__init__` 实签名为 keyword-only `(account, broker, provider, starting_cash, price_mode="close")`（rqalpha_shim.py:247-259）；`execution_price(obid)`（263-275）现从 `provider.get_bar(obid, trade_date_obj)` 取日线 close/open——**盘中价来源**改为顶部插 `price_resolver` 分支（可调用 `(obid) -> float|None`，None 落回旧 provider 逻辑）；日线路径 resolver 恒 None，行为逐字节不变。
- `SimSession.history_bars(obid, bar_count, frequency, fields, skip_suspended=True, df=False)`（342-359）：单字段 str → `np.array`，字段 list → `{field: np.array}`；非 '1d' 抛 `NotImplementedError`——盘中 '1m' 由 `IntradaySimSession` 覆写（分钟缓存切片，**输出契约与日线一致**），shim 本体零改动。
- `LazyBarDict`（163-216）：`bar_dict[obid]` 无数据抛 `KeyError`（策略容错写法依赖）、`keys/values/items` 遍历 `broker.positions`、值为 `BarShim`（**属性访问** .open/.close/.datetime/.volume/.total_turnover/.prev_close）。jq 侧 `_JQBar`（jq_compat.py:1592-1626）对 bar 做 `getattr` 属性适配（price→close 映射）→ **盘中 bar_dict 值必须是 BarShim 形态对象，不能用裸 dict**。盘中版 `IntradayBarDict` 同契约，数据源换成 session 分钟缓存。

- [ ] **Step 1: 写失败测试**

`backtest/tests/test_paper_intraday_session.py`：

```python
# -*- coding: utf-8 -*-
"""盘中会话：price_resolver 参数化、dry_run 抑制成交、分钟历史、BarShim bar_dict。"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class _StubProvider:
    """SimSession 依赖的最小 provider（resolver 命中时不触网/不查库）。"""

    def __init__(self, bars=None, hist=None):
        self._bars = bars or {}
        self._hist = hist or {}

    def get_bar(self, obid, day):
        return self._bars.get(obid)

    def get_history_bars(self, obid, day, count, field):
        return list(self._hist.get(obid, []))


class PriceResolverTestCase(unittest.TestCase):
    def _session(self, price_resolver=None, bars=None):
        from app.paper.rqalpha_shim import SimSession
        return SimSession(account={"id": "acct1"},
                          broker=None, provider=_StubProvider(bars),
                          starting_cash=100000.0,
                          price_resolver=price_resolver)

    def test_resolver_overrides_provider(self):
        s = self._session(price_resolver=lambda o: 12.5,
                          bars={"600519.XSHG": {"close": 10.0}})
        self.assertEqual(s.execution_price("600519.XSHG"), 12.5)

    def test_resolver_none_falls_back_to_provider(self):
        s = self._session(price_resolver=lambda o: None,
                          bars={"600519.XSHG": {"close": 10.0}})
        self.assertEqual(s.execution_price("600519.XSHG"), 10.0)

    def test_no_resolver_keeps_old_behavior(self):
        # 日线路径：无 resolver → provider 日线收盘；无行情 → None（旧契约）
        s = self._session(bars={"600519.XSHG": {"close": 10.0}})
        self.assertEqual(s.execution_price("600519.XSHG"), 10.0)
        self.assertIsNone(s.execution_price("999999.XSHG"))


class BrokerDryRunTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        os.environ["BACKTEST_BASE_DIR"] = str(self.base)
        os.environ["BACKTEST_PAPER_DB_PATH"] = str(self.base / "paper.sqlite3")
        from flask import Flask
        app = Flask(__name__)
        app.config.update(DB_TYPE="sqlite",
                          BACKTEST_BASE_DIR=str(self.base), TESTING=True)
        self.ctx = app.app_context()
        self.ctx.push()

    def tearDown(self):
        self.ctx.pop()
        self.tmp.cleanup()

    def _broker(self, **kw):
        from app.paper.broker import PaperBroker
        kw.setdefault("account_id", "acct1")
        kw.setdefault("trade_date", "2026-12-15")
        kw.setdefault("cash", 100000.0)
        return PaperBroker(**kw)

    def test_dry_run_suppresses_fill_but_returns_synthetic_trade(self):
        broker = self._broker(dry_run=True)
        trade, reason = broker.order_shares("600519.XSHG", 100, 10.0)
        # 干跑：校验通过 → 返回合成成交（策略 g 重建保真），但零状态变更
        self.assertIsNone(reason)
        self.assertIsNotNone(trade)
        self.assertEqual(trade.side, "buy")
        self.assertEqual(trade.volume, 100)
        self.assertEqual(broker.cash, 100000.0)
        self.assertEqual(broker.trades, [])            # 不进成交列表（防重复落库）
        self.assertNotIn("600519.XSHG", broker.positions)

    def test_dry_run_still_rejects_invalid(self):
        broker = self._broker(dry_run=True)
        trade, reason = broker.order_shares("600519.XSHG", 100, None)
        self.assertIsNone(trade)
        self.assertIn("无有效价格", reason or "")       # 拒单路径与实盘一致

    def test_live_order_still_works(self):
        broker = self._broker()
        trade, reason = broker.order_shares("600519.XSHG", 100, 10.0)
        self.assertIsNone(reason)
        self.assertIsNotNone(trade)
        self.assertLess(broker.cash, 100000.0)          # 含佣金/滑点扣减
        self.assertEqual(broker.positions["600519.XSHG"].quantity, 100)
        self.assertEqual(len(broker.trades), 1)


class IntradaySessionTestCase(unittest.TestCase):
    def _session(self, provider=None):
        from app.paper.intraday_session import IntradaySimSession
        session = IntradaySimSession(
            account={"id": "acct1", "initial_capital": 100000.0},
            broker=None, provider=provider or _StubProvider(),
            starting_cash=100000.0, interval_min=1)
        session.price_resolver = session.latest_minute_close
        return session

    def test_minute_history_contract_matches_daily(self):
        s = self._session()
        s.set_minute_history("600519.XSHG", [
            {"datetime": "2026-12-15 09:31:00", "open": 10.0, "high": 10.2,
             "low": 9.9, "close": 10.1, "volume": 1000.0, "amount": 10100.0},
            {"datetime": "2026-12-15 09:32:00", "open": 10.1, "high": 10.3,
             "low": 10.05, "close": 10.25, "volume": 1200.0, "amount": 12300.0},
        ])
        s.set_current_minute("2026-12-15 09:32:00")
        out = s.history_bars("600519.XSHG", 2, "1m", "close")
        # 单字段 str → np.array（与日线 history_bars 输出契约一致）
        self.assertEqual(len(out), 2)
        self.assertAlmostEqual(float(out[-1]), 10.25)
        multi = s.history_bars("600519.XSHG", 2, "1m", ["close", "volume"])
        self.assertAlmostEqual(float(multi["close"][-1]), 10.25)

    def test_execution_price_latest_minute_close(self):
        s = self._session()
        s.set_minute_history("600519.XSHG", [
            {"datetime": "2026-12-15 09:31:00", "open": 10.0, "high": 10.2,
             "low": 9.9, "close": 10.1, "volume": 1000.0, "amount": 10100.0},
        ])
        # 分钟模式撮合价 = 最新分钟收盘（runner 注入 latest_minute_close）
        self.assertEqual(s.execution_price("600519.XSHG"), 10.1)
        self.assertIsNone(s.execution_price("999999.XSHG"))

    def test_intraday_bar_dict_shim_contract(self):
        # _JQBar/JQPortfolioProxy.positions_value 按属性访问 bar（BarShim 契约）
        s = self._session()
        s.set_minute_history("600519.XSHG", [
            {"datetime": "2026-12-15 09:31:00", "open": 10.0, "high": 10.2,
             "low": 9.9, "close": 10.1, "volume": 1000.0, "amount": 10100.0},
            {"datetime": "2026-12-15 09:32:00", "open": 10.1, "high": 10.3,
             "low": 10.05, "close": 10.25, "volume": 1200.0, "amount": 12300.0},
        ])
        s.set_current_minute("2026-12-15 09:32:00")
        bd = s.bar_dict                        # IntradayBarDict（惰性）
        bar = bd["600519.XSHG"]
        self.assertAlmostEqual(bar.close, 10.25)
        self.assertEqual(bar.datetime.hour, 9)
        self.assertEqual(bar.datetime.minute, 32)
        self.assertAlmostEqual(bar.prev_close, 10.1)   # 前一分钟收盘
        self.assertEqual(list(bd.keys()), ["600519.XSHG"])
        self.assertIn("600519.XSHG", bd)
        # 无分钟数据的代码 → KeyError（LazyBarDict 同款容错契约）
        with self.assertRaises(KeyError):
            bd["999999.XSHG"]

    def test_daily_history_still_routes_to_base(self):
        provider = _StubProvider(hist={"600519.XSHG": [10.0, 10.1]})
        s = self._session(provider=provider)
        out = s.history_bars("600519.XSHG", 2, "1d", "close")
        self.assertEqual(len(out), 2)
        self.assertAlmostEqual(float(out[-1]), 10.1)


if __name__ == "__main__":
    unittest.main()
```

注意：`_StubProvider` 供三个测试类共用（定义在文件顶部，`BrokerDryRunTestCase` 不用它但同文件可见）。`IntradaySimSession` 构造完全沿用 `SimSession` 的关键字契约（`account/broker/provider/starting_cash/price_mode` + 新增 `interval_min`），`broker=None` 仅在测试中出现（runner 实跑必传真 broker；`IntradayBarDict.tracked_symbols` 对 broker None 防御）。

- [ ] **Step 2: 跑测试确认失败**

Run: `cd backtest && .venv/bin/python -m unittest discover -s tests -p "test_paper_intraday_session.py" -v`
Expected: `TypeError: SimSession.__init__() got an unexpected keyword argument 'price_resolver'`（dry_run 同理）、`ModuleNotFoundError: app.paper.intraday_session`

- [ ] **Step 3: 实现**

**(a) `app/paper/rqalpha_shim.py` 两处小改（先读 246-275 行核对再改）：**

`SimSession.__init__`（247 行，keyword-only 签名）加参数与赋值——既有赋值逐行不动：

```python
    def __init__(self, *, account: dict, broker, provider,
                 starting_cash: float, price_mode: str = "close",
                 price_resolver=None):
        ...
        # ---- 计划 B：盘中撮合价来源（可调用 (obid)->float|None；None=旧行为） ----
        self.price_resolver = price_resolver
```

`execution_price`（263 行）在 `bar = self.provider.get_bar(...)` **之前**插入 resolver 分支，以下旧逻辑逐行不动：

```python
    def execution_price(self, obid: str) -> float | None:
        # ---- 计划 B：盘中价来源优先（分钟收盘/最新快照；None → 日线旧路径） ----
        if self.price_resolver is not None:
            try:
                value = float(self.price_resolver(str(obid)))
            except (TypeError, ValueError):
                value = None
            if value is not None and value > 0 and value == value:
                return value
        bar = self.provider.get_bar(obid, self.trade_date_obj)
        ...
```

**(b) `app/paper/broker.py` dry_run：**

`__init__`（76 行，keyword-only 签名）加参数并保存 `self.dry_run = bool(dry_run)`（默认 False）。`_do_buy`（152 行）在资金约束整手递减循环之后、`amount = quantity * fill` 之前插入；`_do_sell`（188 行）在零股清仓逻辑之后、`fill = self._fill_price(base_price, "sell")` 之前插入同款守卫：

```python
        if self.dry_run:
            # 干跑（崩溃恢复重放）：校验通过但零状态变更——返回合成成交
            # （不进 self.trades，防重复落库；策略侧 order() 返回值形态
            # 与实盘一致，g 状态重建保真）。现金/持仓/流水均不动。
            fill = self._fill_price(base_price, "buy")   # _do_sell 侧为 "sell"
            amount = quantity * fill
            fee = self._fee(amount, "buy")               # _do_sell 侧为 "sell"
            return (PaperTrade.new(self.account_id, self.trade_date, obid,
                                   "buy", quantity, fill, fee), None)
```

（`_do_sell` 版本 side 传 `"sell"`、数量用 `sell_qty`。校验失败路径——拒单 `_reject`——在守卫之前照常触发，干跑重放与实盘的拒单行为一致。`order_shares/order_value/...` 外层（232-283 行）不动：它们解包 `(trade, reason)` 二元组，干跑语义自然透传。）

**(c) `app/paper/intraday_session.py` 新建：**

```python
# -*- coding: utf-8 -*-
"""盘中会话（计划 B）：SimSession 的盘中扩展，日线 SimSession 零改动。

- price_resolver（T4a）：execution_price 先问 resolver——runner 分钟模式注入
  session.latest_minute_close、tick 模式注入快照价函数。
- set_minute_history / history_bars(非'1d')：分钟 K 线历史与切片，输出契约
  与日线一致（单字段 np.array / 多字段 dict-of-array）。
- IntradayBarDict：LazyBarDict（rqalpha_shim.py:163）的分钟版——值仍是
  BarShim（_JQBar 属性适配 / JQPortfolioProxy.positions_value 依赖），
  KeyError 容错契约、keys=跟踪标的（持仓 ∪ 已缓存分钟行情的代码）。
"""
from __future__ import annotations

from datetime import datetime

import numpy as np

from app.paper.rqalpha_shim import BarShim, SimSession

_MINUTE_DT_FMT = "%Y-%m-%d %H:%M:%S"


def _f(value) -> float:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return float("nan")
    return v


class IntradayBarDict:
    """分钟版 bar_dict：bar_dict[obid] → BarShim（当前分钟 bar）。

    契约对齐 LazyBarDict：无数据抛 KeyError（策略 try/except 容错写法）；
    keys/values/items 遍历 tracked_symbols；prev_close = 前一分钟收盘。
    """

    def __init__(self, session: "IntradaySimSession"):
        self._session = session

    def _bar_for(self, obid: str) -> BarShim:
        session = self._session
        bars = session._minute_bars.get(str(obid)) or []
        if not bars:
            raise KeyError(f"{obid} 无分钟行情（未缓存或非交易日）")
        bar = None
        prev_close = 0.0
        if session.current_minute:
            prior = [b for b in bars if b["datetime"] <= session.current_minute]
            if not prior:
                raise KeyError(f"{obid} {session.current_minute} 前无分钟数据")
            bar = prior[-1]
            if len(prior) >= 2:
                prev_close = _f(prior[-2].get("close"))
        else:
            bar = bars[-1]
            if len(bars) >= 2:
                prev_close = _f(bars[-2].get("close"))
        if not bar.get("close") or _f(bar["close"]) != _f(bar["close"]):
            raise KeyError(f"{obid} 当前分钟无有效收盘价")
        dt = datetime.strptime(bar["datetime"], _MINUTE_DT_FMT)
        return BarShim(str(obid), bar, dt,
                       prev_close if prev_close == prev_close else 0.0)

    def __getitem__(self, obid: str) -> BarShim:
        return self._bar_for(str(obid))

    def __contains__(self, obid) -> bool:
        try:
            self._bar_for(str(obid))
            return True
        except Exception:
            return False

    def get(self, obid, default=None):
        try:
            return self._bar_for(str(obid))
        except Exception:
            return default

    def keys(self):
        return self._session.tracked_symbols()

    def values(self):
        return [self._bar_for(obid) for obid in self.keys()]

    def items(self):
        return [(obid, self._bar_for(obid)) for obid in self.keys()]

    def __iter__(self):
        return iter(self.keys())

    def __len__(self):
        return len(self._session.tracked_symbols())


class IntradaySimSession(SimSession):
    """盘中模拟会话：分钟历史 + 撮合价 resolver + 当前分钟虚拟时钟。"""

    def __init__(self, *, account: dict, broker, provider,
                 starting_cash: float, price_mode: str = "close",
                 interval_min: int = 1):
        super().__init__(account=account, broker=broker, provider=provider,
                         starting_cash=starting_cash, price_mode=price_mode)
        self.interval_min = int(interval_min)
        self._minute_bars: dict[str, list[dict]] = {}   # obid -> 升序分钟 bar
        self.current_minute: str | None = None          # 'YYYY-MM-DD HH:MM:SS'
        self.bar_dict = IntradayBarDict(self)

    # ---- 数据注入 ----

    def tracked_symbols(self) -> list[str]:
        """bar_dict 跟踪集：已缓存分钟行情的代码 ∪ 当前持仓。"""
        syms = list(self._minute_bars.keys())
        if self.broker is not None:
            for obid in self.broker.positions:
                if obid not in syms:
                    syms.append(obid)
        return syms

    def set_minute_history(self, obid: str, bars: list[dict]) -> None:
        self._minute_bars[str(obid)] = sorted(bars,
                                              key=lambda b: b["datetime"])

    def set_current_minute(self, minute_dt: str) -> None:
        self.current_minute = str(minute_dt)

    # ---- 撮合价：最新分钟收盘 ----

    def latest_minute_close(self, obid: str) -> float | None:
        bars = self._minute_bars.get(str(obid)) or []
        if not bars:
            return None
        value = _f(bars[-1].get("close"))
        return value if value > 0 and value == value else None

    # ---- 历史：非 '1d' 频率全部路由分钟缓存 ----

    def history_bars(self, obid, bar_count, frequency, fields,
                     skip_suspended=True, df=False):
        if str(frequency).lower() != "1d":
            # 盘中仅分钟粒度：'1m'/'5m'/'15m' 等一律按账户 interval_min
            # 的缓存分钟 bar 应答（策略侧频率参数仅作粒度示意）
            return self._minute_history(str(obid), int(bar_count), fields)
        return super().history_bars(obid, bar_count, frequency, fields,
                                    skip_suspended=skip_suspended, df=df)

    def _minute_history(self, obid: str, bar_count: int, fields):
        bars = self._minute_bars.get(obid) or []
        if self.current_minute:
            bars = [b for b in bars if b["datetime"] <= self.current_minute]
        bars = bars[-bar_count:]
        if isinstance(fields, str):
            field = str(fields)
            return np.array([_f(b.get(field)) for b in bars], dtype=float)
        return {str(f): np.array([_f(b.get(f)) for b in bars], dtype=float)
                for f in fields}
```

（`IntradayContextShim` **不在本任务建**：jq 路径的虚拟时钟由 `JQContextProxy._virtual_now`（jq_compat.py:1422-1426，既有机制）承担。rqalpha 风格的盘中 `context.now` 覆写由 **T6** 建（`ContextShim.now` → `session.current_minute`——tick 模式节流的 handle_bar 与 runner 测试策略需要真实分钟时刻；T4 自身不建无消费方的死代码，原判定保留。）

- [ ] **Step 4: 跑测试确认通过 + 回归**

Run: `cd backtest && .venv/bin/python -m unittest discover -s tests -p "test_paper_intraday_session.py" -v && .venv/bin/python -m unittest discover -s tests -p "test_paper_trading.py" -v`
Expected: 10 PASS；test_paper_trading 全 PASS（daily 路径零回归——`price_resolver` 默认 None、`dry_run` 默认 False，旧行为逐字节不变）

- [ ] **Step 5: Commit**

```bash
git add backtest/app/paper/rqalpha_shim.py backtest/app/paper/broker.py backtest/app/paper/intraday_session.py backtest/tests/test_paper_intraday_session.py
git -c user.name=bloom8262 -c user.email=bloom8262@users.noreply.github.com commit -m "feat(paper): SimSession.price_resolver 参数化 + broker dry_run + IntradaySimSession（分钟历史/分钟撮合价）

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 5: jq_compat 盘中 feed 协议（无 feed 路径零回归）

**Files:**
- Modify: `backtest/app/batch/jq_compat.py`（5093 行；改动点全部 `self._feed is not None` 门控——已实地核实的锚点：`JQRuntime.__init__` 1828-1862（实签名 `JQRuntime(source_text, source_name="strategy")`）、`_Schedule` 1764-1801（字段 kind/func/sort_key/weekday_py/monthday/trade_days_n/description，**无 key/time 属性**——去重键用 `description`）、`run_daily` 1870-1874（sort_key=`_parse_time_str(time)`=当日分钟数 hour*60+min）、`handle_bar` 日线派发环 4731-4793、`_ensure_initialized` 4684-4700、`exec_strategy` 4658-4672（**离线安全**：build_namespace 全部懒调用，构建期不触 `_rqapi`——已核实 3267/3478/2603/2374 等 `_rqapi` 调用点全在懒方法体内且多带 try/except 降级）、`_history` 2015-2096（契约 `({field: ndarray}, [bar_dates])`，unit 经 `_UNIT_MAP` 588 仅 '1d'）、`_dates_before` 2098 / `_calendar_window` 2106 / `_trading_days_between` 2211 / `get_trade_days` 2342（实签名 `(start_date=None, end_date=None, count=None)` 返回 date 对象 np 数组）/ `get_all_trade_days` 3258 / `_matches_trade_day_n` 1804-1820（**模块级函数**，参数含 runtime）、`get_stock_status` 2371-2379、`JQContextProxy` 1390-1448（`now` 1422-1426 走 `_virtual_now`；`previous_date` 1433-1438 走 `_rqapi.get_previous_trading_date`）、`JQPortfolioProxy` 1120-1236（**零改动**：全部从 `_runtime._context.portfolio` 读数——feed 模式给 `_context` 装 feed 支持的 portfolio 即全链复用）、`JQBarDict`/`_JQBar` 1592-1680（**属性访问**契约：bar 值必须是 BarShim 形态对象）、`get_current_data` ~2320、订单 passthrough 点（`_rqapi.order_to` 实码 3530/3604/4102/4362 + build_namespace 闭包 `_passthrough`/`_order_target`/`_order_fn` ~4343-4420——执行期以 `grep -n "_rqapi.order_" app/batch/jq_compat.py` 枚举为准，一处不漏）
- Test: `backtest/tests/test_jq_compat_intraday.py`

设计：`JQRuntime.attach_feed(feed)`——feed 是鸭子类型协议对象（runner 提供 `RunnerFeed`，T7），协议方法（**已按实码校准**）：
- `feed.trading_dates(start, end) -> list[str]`（'YYYY-MM-DD' 进、升序 list[str] 出；替代 `_rqapi.get_trading_dates` 的 6 个调用点）
- `feed.history_bars(obid, count, unit, end_dt=None, include_now=True) -> list[dict]`（unit '1d' → 日线 provider、其余 → 分钟缓存/抓取；bar dict 含 `datetime`/`date` + OHLCV + amount）
- `feed.quote(obid) -> dict|None`（最新快照：last_price/preclose/paused/stale + RunnerFeed 用当日分钟 bar 补 day_open/day_high/day_low）
- `feed.order(obid, volume, side)` / `feed.order_target(obid, target)` 等（**价格不经 order 通道**：委托 `SimSession.order_*`，撮合价由其 `price_resolver`（T4）给出——委托链与日线进程内路径完全一致；拒单返回 None 并已由 session 记 `broker.rejections`）
- `feed.portfolio() -> obj`（cash/total_value/starting_cash/positions——`JQPortfolioProxy` 经 `_context.portfolio` 消费，positions 值为 PaperPosition 形态）
- `feed.run_info() -> obj`（`stock_starting_cash`，供 `JQPortfolioProxy.inout_cash`）
- `feed.now() -> datetime`（虚拟时钟=runner 当前分钟）

jq 调度派发：runner 每轮把「当前时刻应触发的调度」交给 `runtime.dispatch_schedules_at(now_dt)`——`_schedules` 里 `sort_key == now.hour*60+now.minute` 且 `matches(now_dt, self)`（weekly/monthly 判定复用既有 `_matches_trade_day_n`/`_fired_months`）的调度被触发；`every_bar` 类（sort_key<0 或 description 含 `'every_bar'`，日线环 4755-4758 同款判定）每分钟触发。触发时 `_virtual_now = now_dt.replace(hour, minute 取注册时刻)`（日线环 4759-4761 同款虚拟时间语义），finally 复位。幂等守卫：同一 (date, minute) 重复调用返回 `[]`。

- [ ] **Step 1: 写失败测试**

`backtest/tests/test_jq_compat_intraday.py`（假 feed 骨架，T6/T7 runner 消费同一协议）：

```python
# -*- coding: utf-8 -*-
"""jq_compat 盘中 feed：数据路由、订单接 broker、注册时刻派发、日历。"""
import sys
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class _FakePosition:
    def __init__(self, obid, quantity, avg_price):
        self.order_book_id = obid
        self.quantity = quantity
        self.available = quantity
        self.avg_price = avg_price


class _FakePortfolio:
    def __init__(self):
        self.cash = 900000.0
        self.total_value = 1000000.0
        self.starting_cash = 1000000.0
        self.positions = {}


class _FakeRunInfo:
    stock_starting_cash = 1000000.0


class FakeFeed:
    """计划 B feed 协议的测试实现（runner 的 RunnerFeed 同构，见 T7）。"""

    def __init__(self):
        self.now_dt = datetime(2026, 12, 15, 9, 30, 0)
        self.orders = []
        self.quotes = {"600519.XSHG": {"last_price": 10.15, "preclose": 10.0,
                                       "paused": False, "stale": False}}
        self._portfolio = _FakePortfolio()
        self.daily_bars = {
            "600519.XSHG": [
                {"date": f"2026-12-{d:02d}", "open": 10.0, "high": 10.5,
                 "low": 9.5, "close": 10.0 + d * 0.01, "volume": 1e6,
                 "amount": 1e7} for d in range(10, 16)],
        }
        self.minute_bars = {
            "600519.XSHG": [
                {"datetime": f"2026-12-15 09:{m:02d}:00", "open": 10.0,
                 "high": 10.2, "low": 9.9, "close": 10.0 + m * 0.001,
                 "volume": 1000.0, "amount": 1e4} for m in range(30, 35)],
        }

    def now(self):
        return self.now_dt

    def trading_dates(self, start, end):
        return [f"2026-12-{d}" for d in range(10, 16)
                if str(start) <= f"2026-12-{d}" <= str(end)]

    def history_bars(self, obid, count, unit, end_dt=None, include_now=True):
        if str(unit).lower() != "1d":
            bars = self.minute_bars.get(obid, [])
            cutoff = str(end_dt) if end_dt else None
            if cutoff:
                bars = [b for b in bars if b["datetime"] <= cutoff]
        else:
            bars = self.daily_bars.get(obid, [])
            cutoff = str(end_dt) if end_dt else None
            if cutoff:
                bars = [b for b in bars if b["date"] <= cutoff[:10]]
        return bars[-int(count):]

    def quote(self, obid):
        return self.quotes.get(obid)

    def order(self, obid, volume, side="buy"):
        rec = {"obid": obid, "volume": int(volume), "side": side}
        self.orders.append(rec)
        return {"status": "filled", **rec}

    def order_target(self, obid, target):
        rec = {"obid": obid, "target": int(target), "side": "target"}
        self.orders.append(rec)
        return {"status": "filled", **rec}

    def portfolio(self):
        return self._portfolio

    def run_info(self):
        return _FakeRunInfo()


SOURCE = """
from jqdata import *

FIRED = []


def initialize(context):
    context.stock = '600519.XSHG'
    run_daily(buy, time='9:31')
    run_daily(check, time='9:32')


def buy(context):
    FIRED.append(('buy_now', str(context.now)))
    data = get_current_data()
    FIRED.append(('buy_price', data[context.stock].last_price))
    order(context.stock, 100)


def check(context):
    FIRED.append(('check_prev', str(context.previous_date)))
    days = get_trade_days(end_date=str(context.previous_date), count=3)
    FIRED.append(('check_days', len(days)))
"""


class JQIntradayFeedTestCase(unittest.TestCase):
    def _runtime(self, source=SOURCE, feed=None):
        from app.batch.jq_compat import JQRuntime, _FeedRawContext
        rt = JQRuntime(source, source_name="test_strategy")
        rt.exec_strategy()          # 离线安全：build_namespace 全部懒调用
        feed = feed if feed is not None else FakeFeed()
        rt.attach_feed(feed)
        rt.init(_FeedRawContext(rt))
        return rt, feed

    def test_before_trading_start_runs_initialize(self):
        rt, feed = self._runtime()
        rt.run_before_trading_start(datetime(2026, 12, 15, 9, 15, 0))
        self.assertEqual(rt._wrapped_context.stock, "600519.XSHG")
        entries = rt.schedule_entries()
        self.assertEqual(len(entries), 2)
        keys = sorted(e["key"] for e in entries)
        self.assertTrue(any("buy" in k for k in keys))
        self.assertTrue(any("check" in k for k in keys))

    def test_dispatch_at_registered_minute(self):
        rt, feed = self._runtime()
        rt.run_before_trading_start(datetime(2026, 12, 15, 9, 15, 0))
        fired = rt.dispatch_schedules_at(datetime(2026, 12, 15, 9, 31, 0))
        self.assertEqual(len(fired), 1)
        # 调度内 context.now = 注册时刻（_virtual_now 虚拟时间语义）
        self.assertIn(("buy_now", "2026-12-15 09:31:00"), rt._ns["FIRED"])
        # order → feed（撮合价走 session price_resolver，不经 order 通道）
        self.assertEqual(feed.orders, [{"obid": "600519.XSHG",
                                        "volume": 100, "side": "buy"}])
        # get_current_data → feed 报价
        self.assertIn(("buy_price", 10.15), rt._ns["FIRED"])
        # 幂等：同一分钟重复调用不再派发
        again = rt.dispatch_schedules_at(datetime(2026, 12, 15, 9, 31, 30))
        self.assertEqual(again, [])

    def test_check_schedule_feed_calendar(self):
        rt, feed = self._runtime()
        rt.run_before_trading_start(datetime(2026, 12, 15, 9, 15, 0))
        fired = rt.dispatch_schedules_at(datetime(2026, 12, 15, 9, 32, 0))
        self.assertEqual(len(fired), 1)
        fired_map = dict(rt._ns["FIRED"])
        # previous_date feed 分支：虚拟日前一交易日（2026-12-15 → 12-14）
        self.assertEqual(fired_map["check_prev"], "2026-12-14")
        self.assertEqual(fired_map["check_days"], 3)

    def test_history_feed_minute_and_daily(self):
        rt, feed = self._runtime()
        rt.run_before_trading_start(datetime(2026, 12, 15, 9, 15, 0))
        m = rt._history_feed("600519.XSHG", 3, "1m", end_dt=None)
        self.assertEqual(len(m), 3)
        self.assertEqual(m[-1]["datetime"], "2026-12-15 09:32:00")
        d = rt._history_feed("600519.XSHG", 3, "1d", end_dt="2026-12-15")
        self.assertEqual(len(d), 3)

    def test_trading_dates_via_feed(self):
        rt, feed = self._runtime()
        days = rt._trading_dates("2026-12-11", "2026-12-15")
        self.assertEqual(days, ["2026-12-11", "2026-12-12", "2026-12-13",
                                "2026-12-14", "2026-12-15"])

    def test_no_feed_keeps_batch_behavior(self):
        # 不 attach_feed：is_feed_mode False；盘中入口一律 AttributeError
        from app.batch.jq_compat import JQRuntime
        rt = JQRuntime(SOURCE, source_name="test_strategy")
        self.assertFalse(rt.is_feed_mode)
        with self.assertRaises(AttributeError):
            rt.dispatch_schedules_at(datetime(2026, 12, 15, 9, 31))

    def test_run_minute_handle_data(self):
        # handle_data 每分钟触发（聚宽分钟回测语义）；bar_dict 值 BarShim 契约
        source2 = SOURCE.replace(
            "def check(context):",
            "def handle_data(context, data):\n"
            "    FIRED.append(('bar_close', data['600519.XSHG'].close))\n\n"
            "def check(context):")
        from app.batch.jq_compat import JQRuntime, _FeedRawContext
        from app.paper.rqalpha_shim import BarShim
        rt = JQRuntime(source2, source_name="test_strategy2")
        rt.exec_strategy()
        feed = FakeFeed()
        rt.attach_feed(feed)
        rt.init(_FeedRawContext(rt))
        rt.run_before_trading_start(datetime(2026, 12, 15, 9, 15, 0))
        bar = BarShim("600519.XSHG",
                      {"open": 10.0, "high": 10.2, "low": 9.9,
                       "close": 10.15, "volume": 1000.0, "amount": 1e4},
                      datetime(2026, 12, 15, 9, 31, 0))
        rt.run_minute(datetime(2026, 12, 15, 9, 31, 0),
                      {"600519.XSHG": bar})
        self.assertIn(("bar_close", 10.15), rt._ns["FIRED"])


if __name__ == "__main__":
    unittest.main()
```

注意：`rt._ns["FIRED"]` 读的是 exec 后命名空间里的模块级列表（策略 append 的目标）；`_FeedRawContext` 是 Step 3 新增的 feed 模式 raw context（`JQContextProxy`/`JQPortfolioProxy` 的 `_ctx` 数据源），测试直接构造。`run_minute` 的 bar_dict 参数传普通 dict 即可（`JQBarDict` 只做 `bar_dict[key]` 读取 + `_JQBar` 属性包装）。

- [ ] **Step 2: 跑测试确认失败**

Run: `cd backtest && .venv/bin/python -m unittest discover -s tests -p "test_jq_compat_intraday.py" -v`
Expected: `AttributeError: 'JQRuntime' object has no attribute 'attach_feed'`

- [ ] **Step 3: 实现 jq_compat feed 扩展**

改动点共 8 组，全部 `self._feed` 门控（`_feed is None` 时逐字节走原路径）。锚点行号执行期先读核对：

**(a) `JQRuntime.__init__`（1828-1862）**：末尾（`self._virtual_now = None` 之后）加 `self._feed = None` 与 `self._last_dispatch_key = None`。新增方法（紧跟其后）：

```python
    # ---- 计划 B：盘中 feed（runner 注入；None=原日线路径零回归） ----

    def attach_feed(self, feed):
        self._feed = feed

    @property
    def is_feed_mode(self) -> bool:
        return self._feed is not None

    def _trading_dates(self, start, end):
        """交易日历统一入口：feed 模式走 feed，否则 _rqapi（原路径）。

        start/end 均为 'YYYY-MM-DD' 字符串；返回升序 'YYYY-MM-DD' list。
        """
        if self._feed is not None:
            return list(self._feed.trading_dates(str(start), str(end)))
        return list(_rqapi.get_trading_dates(str(start), str(end)))

    def _next_trading_date(self, date_str):
        """date_str 的下一交易日（'YYYY-MM-DD'；无则 None）。"""
        if self._feed is not None:
            end = (_to_date(date_str) + timedelta(days=10))
            days = self._trading_dates(date_str, _to_datetime_str(end))
            nxt = [d for d in days if _to_date(d) > _to_date(date_str)]
            return nxt[0] if nxt else None
        return _rqapi.get_next_trading_date(str(date_str))

    def _history_feed(self, obid, count, unit, end_dt=None,
                      include_now=True):
        """feed 历史入口：unit '1d' → 日线；其余（'1m' 等）→ 分钟。"""
        return list(self._feed.history_bars(
            str(obid), int(count), str(unit), end_dt=end_dt,
            include_now=bool(include_now)))
```

**(b) `_history`（2015-2096）feed 分支**——函数体最前（docstring 后、`frequency = _UNIT_MAP.get(...)` 前）插入；返回契约与日线一致 `({field: ndarray}, [bar_dates])`：

```python
        if self._feed is not None:
            try:
                _today_feed = _to_date(self._context.now)
            except Exception:  # noqa: BLE001
                _today_feed = None
            bars = self._history_feed(
                obid, count, unit,
                end_dt=_to_datetime_str(_today_feed) if _today_feed else None,
                include_now=include_now)
            field_list = _normalize_fields(fields)
            result = {}
            for f in dict.fromkeys(field_list):
                if f == "datetime":
                    continue        # datetime 走 bar_dates 通道（日线同款）
                if f == "avg":
                    result[f] = np.array([
                        (_feed_num(b.get("amount")) / _feed_num(b.get("volume"))
                         if _feed_num(b.get("volume")) > 0 else float("nan"))
                        for b in bars], dtype="float64")
                else:
                    result[f] = np.array([_feed_num(b.get(f)) for b in bars],
                                         dtype="float64")
            bar_dates = []
            for b in bars:
                raw = b.get("datetime") or b.get("date")
                try:
                    bar_dates.append(_to_date(raw))
                except Exception:  # noqa: BLE001 — 脏数据降级 None 占位
                    bar_dates.append(None)
            return result, bar_dates
```

模块级新增辅助（`_history` 上方）：

```python
def _feed_num(value) -> float:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return float("nan")
    return v
```

注：分钟 bar 的 `bar_dates` 元素是**当日 date**（`_to_date` 截断）——`attribute_history`/`get_bars` 等消费方只用长度与数组对齐（先读 2158-2230 调用方核实；若某消费方依赖 bar 级精确时刻，feed 分支改为返回 datetime 对象并在 commit message 记录差异——**先读后改**）。`skip_paused` 在 feed 分支忽略（分钟缓存无停牌标记；RunnerFeed 可在 quote 层以 volume==0 表达，语料抽查确认必要性——**现场确认**）。

**(c) 日历消费点 6 处换 `_trading_dates`**（每处都是单行替换 `_rqapi.get_trading_dates(X, Y)` → `self._trading_dates(X, Y)`）：`_dates_before`（2098-2104）、`_calendar_window`（2106-2115）、`_trading_days_between`（2211-2220）、`get_trade_days`（2342-2356）、`get_all_trade_days`（3258-3270，feed 分支 end 用 `_to_datetime_str(_to_date(self._context.now))` 替代硬编码 "2027-12-31"，其余逻辑不变）。`_matches_trade_day_n`（1804-1820，**模块级函数**）两处：`_rqapi.get_trading_dates(...)` → `runtime._trading_dates(...)`、`_rqapi.get_next_trading_date(...)` → `runtime._next_trading_date(...)`。

**(d) `get_stock_status`（2371-2379）feed 分支**（函数体最前）：

```python
        if self._feed is not None:
            quote = self._feed.quote(str(security)) or {}
            suspended = bool(quote.get("paused"))
            return {"suspended": suspended,
                    "status": "suspended" if suspended else "normal"}
```

**(e) `JQContextProxy.previous_date`（1433-1438）feed 分支**（`now` 1422-1426 不动——已走 `_virtual_now`）：

```python
    @property
    def previous_date(self):
        if self._rt._feed is not None:
            today = _to_date(self._ctx.now.date())
            span_start = _to_datetime_str(today - timedelta(days=30))
            days = self._rt._trading_dates(span_start,
                                           _to_datetime_str(today))
            prev = [d for d in days if _to_date(d) < today]
            return _to_date(prev[-1]) if prev else None
        try:
            prev = _rqapi.get_previous_trading_date(_to_datetime_str(self._ctx.now.date()))
            return _to_date(prev)
        except Exception:
            return None
```

**(f) feed raw context + current_data**（新类，放 `JQCurrentData`（1546-1590）之后）：

```python
class _FeedRawContext:
    """feed 模式 raw context：now/portfolio/run_info 全部由 feed 供给。

    JQContextProxy 属性读取委托 _ctx（1443-1444 __getattr__）；
    JQPortfolioProxy（1120-1236）从 _context.portfolio 读数——feed 接上后
    portfolio 代理链（positions/available_cash/returns/positions_value…）
    零改动全复用；positions_value 走 bar_dict[obid].close（IntradayBarDict
    BarShim 契约，T4）。
    """

    def __init__(self, runtime):
        object.__setattr__(self, "_rt", runtime)

    @property
    def now(self):
        return self._rt._feed.now()

    @property
    def portfolio(self):
        return self._rt._feed.portfolio()

    @property
    def run_info(self):
        return self._rt._feed.run_info()


class _FeedQuote:
    """get_current_data()[sec] feed 版：快照报价（对齐 _JQQuote 消费面）。

    day_open/day_high/day_low 由 RunnerFeed 用当日已缓存分钟 bar 首根/
    极值补齐（quote dict 可选键）；缺键给 None（语料若读这三字段崩溃 →
    现场补——**现场确认**）。
    """

    __slots__ = ("_obid", "_q")

    def __init__(self, obid: str, quote):
        object.__setattr__(self, "_obid", obid)
        object.__setattr__(self, "_q", quote or {})

    @property
    def last_price(self):
        v = self._q.get("last_price")
        try:
            return float(v) if v is not None else None
        except (TypeError, ValueError):
            return None

    @property
    def preclose(self):
        return self._q.get("preclose")

    @property
    def pre_close(self):
        return self._q.get("preclose")

    @property
    def paused(self):
        return bool(self._q.get("paused"))

    @property
    def is_st(self):
        return False

    @property
    def day_open(self):
        return self._q.get("day_open")

    @property
    def day_high(self):
        return self._q.get("day_high")

    @property
    def day_low(self):
        return self._q.get("day_low")

    def __repr__(self):
        return f"_FeedQuote({self._obid}, {self._q.get('last_price')})"


class JQFeedCurrentData:
    """get_current_data() feed 版：快照口径（分钟/tick），不做跨 bar 缓存
    （盘中报价滚动更新；provider 侧有 TTL 缓存，成本可控）。"""

    def __init__(self, feed, runtime):
        self._feed = feed
        self._runtime = runtime

    def _quote(self, sec):
        key = str(sec)
        return _FeedQuote(key, self._feed.quote(key))

    def __getitem__(self, sec):
        return self._quote(sec)

    def __contains__(self, sec):
        q = self._quote(sec)
        return q.last_price is not None

    def get(self, sec, default=None):
        q = self._quote(sec)
        return q if q.last_price is not None else default

    def keys(self):
        bd = getattr(self._runtime, "_bar_dict", None)
        return list(getattr(bd, "keys", lambda: [])())

    def __iter__(self):
        return iter(self.keys())

    def __len__(self):
        return len(self.keys())

    def items(self):
        return [(k, self._quote(k)) for k in self.keys()]

    def values(self):
        return [self._quote(k) for k in self.keys()]
```

`get_current_data`（~2320，先读函数体）最前插：

```python
        if self._feed is not None:
            return JQFeedCurrentData(self._feed, self)
```

**(g) 订单 passthrough feed 分支**——执行期先跑 `grep -n "_rqapi.order_" app/batch/jq_compat.py` 枚举全部触点（已核实：3530/3604/4102/4362 + build_namespace 闭包 `_passthrough`/`_order_target`/`_order_fn` ~4343-4420），**每处**函数体最前插同款分支（形态唯一，参数名以各触点实码为准）：

```python
        if self._feed is not None:
            # feed 模式：订单委托 RunnerFeed → SimSession.order_*（撮合价由
            # session price_resolver 给出，T4）；拒单 session 已记 rejections
            return self._feed.order(str(security), int(amount), "buy")
```

触点与 feed 方法对应表（逐一接线，语义对齐各触点现有的 rqalpha 调用）：
- `order(stock, volume)`（`_order_fn`，volume 负数=卖出）→ `feed.order(obid, abs(volume), "buy" if volume >= 0 else "sell")`
- `order_target(stock, amount)`（4362 `order_to`）→ `feed.order_target(obid, int(target))`
- `order_value/order_percent/order_target_value/order_target_percent` → feed 同名方法（RunnerFeed 委托 `session.order_value` 等，T7 实现）
- `order_to(sec, 0)` 清仓类（3530/3604）→ `feed.order_target(obid, 0)`
- 返回值：feed 方法返回 session 的 trade 对象或 None（拒单）——与各触点现有 `_wrap_order_result(...)` 包装语义对齐（先读 `_wrap_order_result` 形态，feed 分支返回值同样过它或直返，以调用方消费为准）。

**(h) 盘中生命周期/派发方法**（新增，放 `handle_bar`（4731-4793）之后；`_Schedule` 实码字段 kind/func/sort_key/description——去重键=`description`，`run_daily` 注册处**无需改动**）：

```python
    # ---- 计划 B：盘中生命周期入口（feed 模式专用；无 feed 调用即抛错） ----

    def _require_feed(self):
        if self._feed is None:
            raise AttributeError("盘中入口需要 attach_feed（runner 注入）")

    def run_before_trading_start(self, now_dt):
        """盘中 09:15：initialize（幂等，含 after_code_changed）+ before_trading_start。

        对齐日线环语义（4731-4766）：_ensure_initialized 在前、before 在后。
        """
        self._require_feed()
        self._virtual_now = now_dt
        try:
            self._ensure_initialized()
            before = self._ns.get("before_trading_start")
            if callable(before):
                before(self._wrapped_context)
        finally:
            self._virtual_now = None

    def run_minute(self, now_dt, bar_dict):
        """盘中单分钟心跳：handle_data 每分钟触发（聚宽分钟回测语义）。

        context.now 经 _FeedRawContext.now = feed.now()（runner 已把 feed
        当前分钟对齐到 now_dt）；bar_dict 值 BarShim 契约（_JQBar 包装）。
        """
        self._require_feed()
        handle_data = self._ns.get("handle_data")
        if callable(handle_data):
            handle_data(self._wrapped_context, JQBarDict(bar_dict))

    def run_after_trading_end(self, now_dt):
        self._require_feed()
        after = self._ns.get("after_trading_end")
        if callable(after):
            after(self._wrapped_context)

    def dispatch_schedules_at(self, now_dt):
        """触发「注册时刻 == 当前分钟」的调度，返回触发 description 清单。

        - daily：sort_key == now.hour*60+min（run_daily 1870-1874 同款
          _parse_time_str 口径）且 matches() 恒真；
        - weekly/monthly：sort_key 到点 + matches()（_fired_months 去重、
          _matches_trade_day_n 经 runtime._trading_dates feed 分支）；
        - every_bar（sort_key<0 或 description 含 'every_bar'，日线环
          4755-4758 同款判定）：每分钟触发；
        - 虚拟时间：触发时 _virtual_now = now_dt.replace(注册时分)（日线环
          4759-4761 同款），finally 复位；
        - 幂等守卫：同一 (date, hour*60+min) 重复调用返回 []（runner 分钟级
          驱动可能同分钟重入）。
        当日跨调度去重（崩溃恢复 at-most-once）由 runner 的
        paper_fired_schedules 负责——本方法只判「到点」。
        """
        self._require_feed()
        key = (now_dt.year, now_dt.month, now_dt.day,
               now_dt.hour * 60 + now_dt.minute)
        if self._last_dispatch_key == key:
            return []
        self._last_dispatch_key = key
        fired = []
        for sched in self._schedules:
            every_bar = (sched.sort_key is not None and sched.sort_key < 0) \
                or "'every_bar'" in (sched.description or "")
            if not every_bar and sched.sort_key != key[3]:
                continue
            if not every_bar and not sched.matches(now_dt, self):
                continue
            if every_bar:
                self._virtual_now = now_dt
            else:
                hour, minute = divmod(sched.sort_key, 60)
                self._virtual_now = now_dt.replace(hour=hour, minute=minute,
                                                   second=0, microsecond=0)
            try:
                sched.func(self._wrapped_context)
                fired.append(sched.description)
            finally:
                self._virtual_now = None
        return fired

    def schedule_entries(self):
        """全量注册调度 [{'key','sort_key','description'}]——runner 去重键来源。

        key = description（含函数名+注册时刻；同一函数同时刻重复注册会并
        键——分钟级去重下仍 at-most-once 一次派发，与聚宽重复注册语义偏差
        记入运行日志 WARNING，**现场确认**语料是否存在该写法）。
        """
        return [{"key": s.description, "sort_key": s.sort_key,
                 "description": s.description} for s in self._schedules]
```

**(i) `_UNIT_MAP`（588）加分钟键**：先读 588-600 确认值形态（`_UNIT_MAP.get(unit)` 产出喂给 `_rqapi.history_bars` 的 frequency 串）——feed 分支不经过 `_UNIT_MAP`（(b) 已绕开），但日线环外若有 `history()/get_bars()` 入口在 feed 分支前查 `_UNIT_MAP`（先读 2498 `history` 与 2179 `get_bars` 函数体确认调用链），则补 `'1m': '1m'` 使非日线 unit 不再撞 `NotImplementedError`。

- [ ] **Step 4: 跑测试确认通过 + 大回归（batch 日线零回归的关键证据）**

Run: `cd backtest && .venv/bin/python -m unittest discover -s tests -p "test_jq_compat_intraday.py" -v`
Expected: 7 PASS

Run: `cd backtest && .venv/bin/python -m unittest discover -s tests -p "test_batch*.py" -v`
Expected: 全部 PASS（基线 5 失败不含 test_batch*）——所有改动被 `_feed is None` 短路，日线行为逐字节不变

- [ ] **Step 5: Commit**

```bash
git add backtest/app/batch/jq_compat.py backtest/tests/test_jq_compat_intraday.py
git -c user.name=bloom8262 -c user.email=bloom8262@users.noreply.github.com commit -m "feat(jq_compat): 盘中 feed 协议（attach_feed：日历/历史/报价/订单/注册时刻派发；无 feed 路径零回归）

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 6: runner 主进程骨架（状态机/rqalpha 驱动/落库/心跳/错误熔断/尾项 15 接线）

**Files:**
- Create: `backtest/app/paper/runner.py`（`python -m app.paper.runner --account <id>`）
- Test: `backtest/tests/test_paper_runner.py`

**已核实的复用锚点**：broker 恢复构造（engine.py:196-224：positions 从 `paper_positions` 恢复 + `PaperBroker(account_id=..., trade_date=..., cash=..., commission_rate=..., min_commission=..., stamp_tax_rate=..., slippage_bp=..., t_plus_one=..., lot_size=..., positions=...)` + `roll_trading_day()` T+1 交收）；单事务落库形态（engine.py:310-364 `_persist_day`：trades `replace_into paper_trades` + positions 先删后插 + `paper_equity` 日行 + `UPDATE paper_accounts SET cash/last_trade_date`）；shim exec 形态（engine.py:250-262：`_SHIM_LOCK` + `rqalpha_shim_installed(session)` + `types.ModuleType` + `exec(compile(...))` + `getattr(module, "handle_bar")`，缺 handle_bar 抛 RuntimeError）；`DailyBarProvider(db_config_dict)`（engine.py:140）；`engine_for_account(account) -> 'jq'|'rqalpha'`（strategy_source.py:64-80，**尾项 15 接线点**——计划 A 遗留死接口，runner 用它路由驱动器）。

**表列口径（db.py:25-112 实码）**：`paper_trades(id, account_id, trade_date, order_book_id, side, quantity, price, amount, fee, created_at)`；`paper_positions(account_id, order_book_id, quantity, available, avg_price, updated_at)`；`paper_equity(account_id, trade_date, cash, market_value, total_value, return_pct, benchmark_close)`；`paper_accounts.cash/last_trade_date/updated_at`。`PaperTrade` 字段：id/account_id/trade_date/order_book_id/side/quantity/price/amount/fee（`PaperTrade.new(account_id, trade_date, obid, side, quantity, fill_price, fee)` 构造）。

- [ ] **Step 1: 写失败测试**

`backtest/tests/test_paper_runner.py`（FakeClock/fake provider 骨架——T7/T8/T9 复用同一套）：

```python
# -*- coding: utf-8 -*-
"""runner 骨架：分钟模式全程驱动 / 状态机边界 / 落库 / 心跳 / 错误熔断 /
停止请求 / 盘前规则 / 尾项 15 引擎路由。HTTP 全离线（fake provider 注入）。"""
import json
import os
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest import mock

from flask import Flask

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

try:
    from app.paper.runner import FEATURE_JQ_DISPATCH   # T7 置 True
except ImportError:      # T6 red 阶段 runner 未实装
    FEATURE_JQ_DISPATCH = False


class ClockExhausted(Exception):
    pass


class FakeClock:
    """脚本时钟：sleep 精确推进；超过 end 抛 ClockExhausted（防死循环）。"""

    def __init__(self, start, end):
        self.t = start
        self.end = end

    def now(self):
        return self.t

    def sleep(self, seconds):
        self.t = self.t + timedelta(seconds=seconds)
        if self.t > self.end:
            raise ClockExhausted(f"fake clock exhausted at {self.t}")


class FakeMinuteProvider:
    """分钟行情替身：09:30-11:30 / 13:01-15:00 每分钟一根（收盘=10+i*0.01）。"""

    interval_min = 1

    def __init__(self, obids, trade_date):
        self._obids = list(obids)
        self._date = trade_date
        self._bars = {}
        i = 0
        for h, m0, m1 in ((9, 30, 60), (10, 0, 60), (11, 0, 30),
                          (13, 0, 60), (14, 0, 60)):
            for m in range(m0, m1):
                if h == 11 and m >= 30:
                    continue
                hh, mm = h, m
                if mm >= 60:
                    continue
                i += 1
                dt = f"{trade_date} {hh:02d}:{mm:02d}:00"
                for obid in self._obids:
                    self._bars.setdefault(obid, []).append({
                        "datetime": dt, "open": 10.0, "high": 10.5,
                        "low": 9.5, "close": round(10.0 + i * 0.01, 4),
                        "volume": 1000.0, "amount": 1e4})

    def get_bars(self, obid):
        return list(self._bars.get(obid, []))

    def load_cached(self, trade_date, start_dt, end_dt, order_book_id=None):
        # 签名对齐真实 MinuteBarProvider.load_cached（含 order_book_id 过滤）
        ids = [order_book_id] if order_book_id else list(self._obids)
        out = []
        for obid in ids:
            for b in self._bars.get(obid, []):
                if (b["datetime"][:10] == trade_date
                        and start_dt <= b["datetime"] <= end_dt):
                    out.append(b)
        return out

    def purge(self, retention_days):
        return 0


class FakeDailyProvider:
    """日线替身：单交易日；get_bar 收盘 10.0；历史 3 根。"""

    def __init__(self, trade_date):
        self._date = trade_date

    def get_trade_dates(self, benchmark, start, end):
        return [self._date] if str(start) <= self._date <= str(end) else []

    def latest_trade_date(self, benchmark, today):
        return self._date

    def get_bar(self, obid, day):
        if str(day) == self._date:
            return {"open": 10.0, "high": 10.5, "low": 9.5, "close": 10.0,
                    "volume": 1e6, "amount": 1e7}
        return None

    def get_history_bars(self, obid, day, count, field):
        return [10.0] * int(count)


# bar_dict 跟踪集 = 持仓 ∪ 已缓存分钟行情（daily LazyBarDict 同口径）——
# 策略下单不依赖 bar_dict 可见性，撮合价走 resolver（未跟踪标的按需抓取）
RQ_STRATEGY = """
def init(context):
    context.fired = False


def handle_bar(context, bar_dict):
    if context.fired:
        return
    order_shares('600519.XSHG', 100)
    context.fired = True
"""

RQ_BOOM_STRATEGY = """
def handle_bar(context, bar_dict):
    raise RuntimeError('boom')
"""

JQ_STRATEGY = """
from jqdata import *

FIRED = []


def initialize(context):
    context.stock = '600519.XSHG'
    run_daily(buy, time='9:31')


def buy(context):
    FIRED.append(str(context.now))
    order(context.stock, 100)
"""


class RunnerTestCase(unittest.TestCase):
    trade_date = "2026-12-15"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self._old_env = {k: os.environ.get(k) for k in
                         ("BACKTEST_BASE_DIR", "BACKTEST_PAPER_DB_PATH",
                          "BACKTEST_BATCH_DB_PATH")}
        os.environ["BACKTEST_BASE_DIR"] = str(self.base)
        os.environ["BACKTEST_PAPER_DB_PATH"] = str(self.base / "paper.sqlite3")
        os.environ["BACKTEST_BATCH_DB_PATH"] = str(self.base / "batch.sqlite3")
        app = Flask(__name__)
        app.config.update(DB_TYPE="sqlite",
                          BACKTEST_BASE_DIR=str(self.base),
                          BACKTEST_PAPER_DB_PATH=str(self.base / "paper.sqlite3"),
                          BACKTEST_BATCH_DB_PATH=str(self.base / "batch.sqlite3"),
                          TESTING=True)
        self.app_ctx = app.app_context()
        self.app_ctx.push()
        from app.paper.db import init_paper_database
        from app.database import get_db_connection
        with get_db_connection("paper") as db:
            init_paper_database(db)

    def tearDown(self):
        self.app_ctx.pop()
        for k, v in self._old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self.tmp.cleanup()

    def _make_account(self, **over):
        from app.paper.db import paper_transaction
        payload = {
            "id": "acct1", "name": "盘中测试", "strategy_id": "s1",
            "initial_capital": 100000.0, "cash": 100000.0,
            "start_date": self.trade_date, "price_mode": "close",
            "benchmark": "000300.XSHG", "execution_mode": "minute",
            "minute_interval": 1, "window_start": "09:15",
            "window_end": "15:30", "snapshot_interval_sec": 5,
            "status": "running",
        }
        payload.update(over)
        now = datetime.now().isoformat(timespec="seconds")
        with paper_transaction() as db:
            db.replace_into(
                "paper_accounts",
                ["id", "name", "strategy_id", "initial_capital", "cash",
                 "start_date", "price_mode", "benchmark", "execution_mode",
                 "minute_interval", "window_start", "window_end",
                 "snapshot_interval_sec", "status", "created_at",
                 "updated_at"],
                tuple(payload[k] for k in
                      ("id", "name", "strategy_id", "initial_capital",
                       "cash", "start_date", "price_mode", "benchmark",
                       "execution_mode", "minute_interval", "window_start",
                       "window_end", "snapshot_interval_sec", "status"))
                + (now, now))
        return payload

    def _runner(self, clock, code=RQ_STRATEGY, engine="rqalpha", **kw):
        from app.paper import runner as runner_mod
        rn = runner_mod.IntradayRunner(
            "acct1",
            clock=clock,
            minute_provider=FakeMinuteProvider(["600519.XSHG",
                                                "000300.XSHG"],
                                               self.trade_date),
            daily_provider=FakeDailyProvider(self.trade_date),
            **kw)
        patches = [
            mock.patch.object(runner_mod.strategy_source,
                              "load_code_for_account",
                              lambda account: code),
            mock.patch.object(runner_mod.strategy_source,
                              "engine_for_account", lambda account: engine),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        return rn

    # ---- rqalpha 风格：分钟模式全程 ----

    def test_minute_mode_full_day(self):
        self._make_account()
        clock = FakeClock(datetime(2026, 12, 15, 9, 10, 0),
                          datetime(2026, 12, 15, 15, 5, 0))
        rn = self._runner(clock)
        summary = rn.run()
        self.assertEqual(summary["status"], "exited")
        # 订单在 9:30 首个撮合分钟成交（resolver 按需抓取定价，不依赖
        # bar_dict 跟踪集；此后 _refresh_minute_bars 每分钟缓存刷新）
        from app.paper.db import paper_transaction
        with paper_transaction() as db:
            trades = db.fetchall(
                "SELECT * FROM paper_trades WHERE account_id='acct1'")
            positions = db.fetchall(
                "SELECT * FROM paper_positions WHERE account_id='acct1'")
            equity = db.fetchall(
                "SELECT * FROM paper_intraday_equity WHERE account_id='acct1'")
            day_row = db.fetchone(
                "SELECT * FROM paper_equity WHERE account_id='acct1'"
                " AND trade_date='2026-12-15'")
            acct = db.fetchone(
                "SELECT * FROM paper_accounts WHERE id='acct1'")
            run_row = db.fetchone(
                "SELECT * FROM paper_runners WHERE account_id='acct1'")
        self.assertEqual(len(trades), 1)
        self.assertEqual(trades[0]["order_book_id"], "600519.XSHG")
        self.assertEqual(trades[0]["quantity"], 100)
        self.assertEqual(positions[0]["quantity"], 100)
        self.assertGreater(len(equity), 100)          # 盘中净值点逐分钟
        self.assertIsNotNone(day_row)
        self.assertAlmostEqual(day_row["total_value"],
                               equity[-1]["total_value"], places=2)
        self.assertEqual(acct["last_trade_date"], self.trade_date)
        self.assertLess(acct["cash"], 100000.0)
        self.assertEqual(run_row["status"], "exited")
        self.assertIsNotNone(run_row["last_heartbeat"])

    @unittest.skipUnless(FEATURE_JQ_DISPATCH, "jq 派发在 T7 接线")
    def test_pre_open_observe_only(self):
        # 9:15-9:30 只跑 init/before_trading_start，不派发不撮合；
        # 启动时已过注册时刻的调度标记 missed（不迟到补发，决策 1/尾项注记）
        self._make_account()
        clock = FakeClock(datetime(2026, 12, 15, 10, 0, 0),
                          datetime(2026, 12, 15, 15, 5, 0))
        rn = self._runner(clock, code=JQ_STRATEGY, engine="jq")
        summary = rn.run()
        self.assertEqual(summary["status"], "exited")
        from app.paper.db import paper_transaction
        with paper_transaction() as db:
            trades = db.fetchall(
                "SELECT * FROM paper_trades WHERE account_id='acct1'")
            fired = db.fetchall(
                "SELECT * FROM paper_fired_schedules"
                " WHERE account_id='acct1' AND trade_date='2026-12-15'")
        # 10:00 启动：9:31 调度已过期 → 只记 missed，不成交
        self.assertEqual(trades, [])
        self.assertEqual(len(fired), 1)
        self.assertIn("buy", fired[0]["schedule_key"])

    # ---- jq 风格：注册时刻派发 + 去重 ----

    @unittest.skipUnless(FEATURE_JQ_DISPATCH, "jq 派发在 T7 接线")
    def test_jq_minute_dispatch_and_dedup(self):
        self._make_account()
        clock = FakeClock(datetime(2026, 12, 15, 9, 10, 0),
                          datetime(2026, 12, 15, 15, 5, 0))
        rn = self._runner(clock, code=JQ_STRATEGY, engine="jq")
        summary = rn.run()
        self.assertEqual(summary["status"], "exited")
        from app.paper.db import paper_transaction
        with paper_transaction() as db:
            trades = db.fetchall(
                "SELECT * FROM paper_trades WHERE account_id='acct1'")
            fired = db.fetchall(
                "SELECT * FROM paper_fired_schedules"
                " WHERE account_id='acct1' AND trade_date='2026-12-15'")
        self.assertEqual(len(trades), 1)               # 9:31 派发一次
        self.assertEqual(len(fired), 1)

    def test_jq_runtime_source_helper(self):
        # 尾项 15 配套：load_runtime_source_for_account 旧 id 回退分支
        # （batch 行分支在 T7 用 registry 补测）
        from app.paper import strategy_source
        with mock.patch("app.backtest.services.runner.load_strategy",
                        return_value="LEGACY_CODE"):
            name, text = strategy_source.load_runtime_source_for_account(
                {"strategy_uuid": "", "strategy_id": "s1"})
        self.assertEqual(name, "s1")
        self.assertEqual(text, "LEGACY_CODE")

    # ---- 错误熔断 ----

    def test_consecutive_errors_pause_account(self):
        self._make_account()
        clock = FakeClock(datetime(2026, 12, 15, 9, 10, 0),
                          datetime(2026, 12, 15, 15, 5, 0))
        rn = self._runner(clock, code=RQ_BOOM_STRATEGY, error_limit=3)
        summary = rn.run()
        self.assertEqual(summary["status"], "error")
        from app.paper.db import paper_transaction
        with paper_transaction() as db:
            acct = db.fetchone(
                "SELECT * FROM paper_accounts WHERE id='acct1'")
            run_row = db.fetchone(
                "SELECT * FROM paper_runners WHERE account_id='acct1'")
        self.assertEqual(acct["status"], "paused")     # spec §6.5 自动暂停
        self.assertEqual(run_row["status"], "error")
        self.assertIn("连续错误", run_row["message"] or "")

    # ---- 停止请求 ----

    def test_stop_request_exits_gracefully(self):
        self._make_account()
        clock = FakeClock(datetime(2026, 12, 15, 9, 10, 0),
                          datetime(2026, 12, 15, 15, 5, 0))
        rn = self._runner(clock)
        rn.setup()   # setup 会写入 runners 行（status=running）
        # setup 之后预置 stopping（supervisor 停止路径）→ _check_stop 感知
        from app.paper.db import paper_transaction
        with paper_transaction() as db:
            db.execute("UPDATE paper_runners SET status = 'stopping'"
                       " WHERE account_id = 'acct1'")
        self.assertTrue(rn._check_stop())
        # 账户被暂停 → 同样终止（spec §6：paused/deleted 即时终止）
        rn._stop_requested = False
        with paper_transaction() as db:
            db.execute("UPDATE paper_accounts SET status = 'paused'"
                       " WHERE id = 'acct1'")
        self.assertTrue(rn._check_stop())

    # ---- 引擎路由（尾项 15）----

    def test_engine_routing(self):
        self._make_account()
        clock = FakeClock(datetime(2026, 12, 15, 9, 10, 0),
                          datetime(2026, 12, 15, 15, 5, 0))
        rn = self._runner(clock, code=JQ_STRATEGY, engine="jq")
        rn.setup()
        self.assertEqual(rn.driver, "jq")
        self.assertTrue(hasattr(rn, "runtime"))
        rn2 = self._runner(clock, code=RQ_STRATEGY, engine="rqalpha")
        rn2.setup()
        self.assertEqual(rn2.driver, "rqalpha")

    # ---- 心跳单拍 ----

    def test_beat_once_writes_heartbeat(self):
        self._make_account()
        clock = FakeClock(datetime(2026, 12, 15, 9, 10, 0),
                          datetime(2026, 12, 15, 15, 5, 0))
        rn = self._runner(clock)
        rn.setup()
        rn._beat_once()
        from app.paper.db import paper_transaction
        with paper_transaction() as db:
            row = db.fetchone(
                "SELECT * FROM paper_runners WHERE account_id='acct1'")
        self.assertIsNotNone(row["last_heartbeat"])


if __name__ == "__main__":
    unittest.main()
```

注意（执行期）：
- `test_minute_mode_full_day` 里 `equity[-1]` 与 `paper_equity` 日行 total_value 一致性依赖「每 bar 单事务落库 + 15:00 结算再落一次」——结算行的 benchmark_close 尽力取（决策 2），断言只比 total_value。
- jq 路径的 `load_runtime_source_for_account`（strategy_source.py 新增，T7 实装）在 T6 测试里被 `engine_for_account` patch 间接绕过——**T6 实现 runner 时 jq 驱动分支先按 `load_runtime_source_for_account` 调用写死**（helper 在 T6 同任务实装最小版：workspace/旧 id 分支；batch 行分支 T7 补测）。
- `test_stop_request_exits_gracefully` 只测 `_check_stop` 单元行为（setup 覆盖 runners 行的时序问题用单元粒度绕开）；端到端停止路径在 T10 supervisor 测试覆盖。
- FakeMinuteProvider 的分钟序列构造（9:30-11:29 / 13:00-14:59）保证 runner 在 15:00 结算前至少有 bar；`load_cached` 签名与 T2 MinuteBarProvider 一致。

- [ ] **Step 2: 跑测试确认失败**

Run: `cd backtest && .venv/bin/python -m unittest discover -s tests -p "test_paper_runner.py" -v`
Expected: `ModuleNotFoundError: No module named 'app.paper.runner'`

- [ ] **Step 3: 实现 runner.py（完整）**

```python
# -*- coding: utf-8 -*-
"""盘中 runner 主进程（计划 B §6）：python -m app.paper.runner --account <id>。

每 minute/tick 账户一个常驻子进程：
- 虚拟时钟 + A 股时段状态机：window_start(09:15) 启动 observe-only
  （initialize/before_trading_start）→ 09:30 撮合开启 → 11:30 午休睡到
  13:00 → 15:00 停撮合 + 收盘估值（最后一根分钟收盘，决策 2）→
  after_trading_end → exited；window_end(15:30) 仅 supervisor 兜底期限。
- 两条独立时间线：数据抓取按间隔驱动（分钟 bar / 快照轮询），jq 调度按
  时刻驱动（注册时刻到点派发，paper_fired_schedules at-most-once，T7）。
- 撮合复用 PaperBroker 全套规则；成交价来源经 SimSession.price_resolver
  注入（T4：分钟收盘 / 最新快照价）。
- 每 bar 单事务落库（trades + positions + 账户 cash + paper_equity 日行 +
  paper_intraday_equity 净值点）——崩溃重启后库内状态即一致基线，
  supervisor 心跳丢失 respawn → 干跑重放恢复（T9）。
- 策略连续错误 PAPER_CONSECUTIVE_ERROR_LIMIT → 自动暂停账户（spec §6.5）。
- 无 Flask 上下文依赖：main 建最小 Flask app（load_strategy /
  strategy_source / materialize_batch_wrapper 依赖 current_app.config——
  app/backtest/services/runner.py:299-311 已核实）。
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import threading
import time
import types
from datetime import datetime, timedelta

from app.paper import strategy_source
from app.paper.rqalpha_shim import ContextShim as ContextShimBase

logger = logging.getLogger(__name__)

# T6 增量开发标记：jq 派发驱动在 T7 Step 3 实装后置 True（见「实现注意」4）
FEATURE_JQ_DISPATCH = False

# runner 生命周期状态（paper_runners.status）
RUNNER_STARTING = "starting"
RUNNER_RUNNING = "running"
RUNNER_STOPPING = "stopping"
RUNNER_STOPPED = "stopped"
RUNNER_ERROR = "error"
RUNNER_EXITED = "exited"

# 撮合窗口（决策 1：仅此时段撮合；9:15-9:30 observe-only）
MORNING_START = (9, 30)
MORNING_END = (11, 30)
AFTERNOON_START = (13, 0)
MATCH_END = (15, 0)
_LUNCH_SLEEP_CHUNK = 60          # 长睡分片秒数（停止请求感知粒度）


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


class RunnerError(Exception):
    """runner 级致命错误（账户不存在/模式不符/驱动异常）。"""


class ClockExhausted(Exception):
    """测试 FakeClock 越界保护（生产 RealClock 不抛）。"""


class RealClock:
    def now(self) -> datetime:
        return datetime.now()

    def sleep(self, seconds: float) -> None:
        if seconds > 0:
            time.sleep(seconds)


# ---------------------------------------------------------------------------
# feed 协议实现（T5 协议：runner 是 jq_compat 盘中模式的唯一 feed 供给方）
# ---------------------------------------------------------------------------

class _FeedPortfolio:
    """broker → JQPortfolioProxy 消费的 portfolio 形态。

    positions 值为 PaperPosition（quantity/available/avg_price/order_book_id）
    ——JQPositionsDict 适配链与日线进程内路径同款（JQPortfolioProxy 1120-1236
    零改动复用）。
    """

    def __init__(self, broker, starting_cash: float):
        self._broker = broker
        self._starting = float(starting_cash)

    @property
    def cash(self):
        return self._broker.cash

    @property
    def available_cash(self):
        # paper T+1：可卖数量在持仓侧（position.available），资金侧无冻结语义
        return self._broker.cash

    @property
    def positions_value(self):
        return self._broker.market_value()

    @property
    def total_value(self):
        return self._broker.total_value()

    @property
    def starting_cash(self):
        return self._starting

    @property
    def positions(self):
        return self._broker.positions


class _FeedRunInfo:
    def __init__(self, starting_cash: float):
        self.stock_starting_cash = float(starting_cash)


class RunnerFeed:
    """盘中 feed：数据（分钟/日线/快照）+ 订单（session）+ 组合（broker）。

    撮合价不经 order 通道：order_* 全部委托 SimSession.order_*（T4），
    价格由 session.price_resolver（runner 注入）给出——委托链与日线进程内
    路径（engine.py:250-262 exec 后的 rqalpha api shim）完全一致。
    """

    def __init__(self, runner: "IntradayRunner"):
        self._r = runner

    # ---- 时间 ----

    def now(self) -> datetime:
        return self._r.current_minute_dt or self._r.clock.now()

    # ---- 日历/历史 ----

    def trading_dates(self, start, end):
        return list(self._r.daily_provider.get_trade_dates(
            self._r.account.get("benchmark"), str(start), str(end)))

    def history_bars(self, obid, count, unit, end_dt=None, include_now=True):
        if str(unit).lower() == "1d":
            return self._daily_history(str(obid), int(count), end_dt)
        return self._minute_history(str(obid), int(count), end_dt)

    def _daily_history(self, obid, count, end_dt):
        provider = self._r.daily_provider
        today = self._r.trade_date
        end = str(end_dt)[:10] if end_dt else today
        # get_trade_dates 契约是 date 对象（data_provider.py:344 直接 start.isoformat()），勿传 str
        end_d = datetime.strptime(end, "%Y-%m-%d").date()
        dates = provider.get_trade_dates(
            self._r.account.get("benchmark"),
            end_d - timedelta(days=int(count * 2.2) + 30), end_d)
        out = []
        for d in dates[-int(count):]:
            bar = provider.get_bar(obid, datetime.strptime(d, "%Y-%m-%d").date())
            if bar:
                out.append({"date": d, **bar})
        return out

    def _minute_history(self, obid, count, end_dt):
        """分钟历史（feed 协议）：缓存优先（T2 load_cached 按 obid 过滤），
        缓存空 → get_bars 现场抓取（抓取即落库，T2 已含 _save_bars）。"""
        r = self._r
        if r.minute_provider is None:
            return []
        today = r.trade_date
        day_start = f"{today} 00:00:00"
        end_str = str(end_dt) if end_dt else ""
        # end_dt 为日线口径（YYYY-MM-DD，10 字符）→ 全天；否则视为分钟时刻
        if len(end_str) == 10:
            cutoff = f"{today} 23:59:59"
        elif end_str:
            cutoff = end_str
        else:
            cutoff = (r.current_minute_dt.strftime("%Y-%m-%d %H:%M:%S")
                      if r.current_minute_dt else f"{today} 23:59:59")
        bars = r.minute_provider.load_cached(today, day_start, cutoff,
                                             order_book_id=str(obid))
        if not bars:
            fetched = r.minute_provider.get_bars(str(obid))
            bars = [b for b in fetched if b["datetime"] <= cutoff]
        return bars[-int(count):]

    # ---- 报价 ----

    def quote(self, obid):
        return self._r._quote_for(str(obid))

    # ---- 订单（委托 session；拒单由 session 记 broker.rejections）----

    def order(self, obid, volume, side="buy"):
        session = self._r.session
        n = int(abs(volume))
        if side == "sell":
            return session.order_shares(str(obid), -n)
        return session.order_shares(str(obid), n)

    def order_target(self, obid, target):
        return self._r.session.order_target(str(obid), int(target))

    def order_value(self, obid, value):
        return self._r.session.order_value(str(obid), float(value))

    def order_percent(self, obid, percent):
        return self._r.session.order_percent(str(obid), float(percent))

    def order_target_value(self, obid, target_value):
        return self._r.session.order_target_value(str(obid), float(target_value))

    def order_target_percent(self, obid, percent):
        return self._r.session.order_target_percent(str(obid), float(percent))

    # ---- 组合 ----

    def portfolio(self):
        return _FeedPortfolio(self._r.broker,
                              float(self._r.account["initial_capital"]))

    def run_info(self):
        return _FeedRunInfo(float(self._r.account["initial_capital"]))


# ---------------------------------------------------------------------------
# 盘中 context（rqalpha 风格驱动：context.now = 当前分钟）
# ---------------------------------------------------------------------------

class IntradayContextShim(ContextShimBase):
    """ContextShim（rqalpha_shim.py:218-231）的盘中覆写：now = current_minute。"""

    @property
    def now(self) -> datetime:
        s = self._session
        minute = getattr(s, "current_minute", None)
        if minute:
            try:
                return datetime.strptime(minute, "%Y-%m-%d %H:%M:%S")
            except ValueError:
                pass
        return super().now


# ---------------------------------------------------------------------------
# runner 主体
# ---------------------------------------------------------------------------

class IntradayRunner:
    def __init__(self, account_id: str, db_config_dict: dict | None = None,
                 clock=None, minute_provider=None, snapshot_provider=None,
                 daily_provider=None, error_limit: int | None = None):
        self.account_id = str(account_id)
        self.db_config_dict = db_config_dict
        self.clock = clock or RealClock()
        self._minute_provider = minute_provider
        self._snapshot_provider = snapshot_provider
        self._daily_provider = daily_provider
        self._error_limit = int(error_limit) if error_limit else None
        self.consecutive_errors = 0
        self.current_minute_dt: datetime | None = None
        self._last_minute: datetime | None = None
        self._stop_requested = False
        self._fired: set[str] = set()
        self._latest_snapshots: dict[str, dict] = {}
        self.driver: str | None = None
        self.status = RUNNER_STARTING
        self.started_at = _now_iso()
        self._hb_thread: threading.Thread | None = None
        self._hb_stop = threading.Event()

    # ---- 基础设施 ----

    def _tx(self):
        from app.paper.db import paper_transaction
        return paper_transaction(db_config_dict=self.db_config_dict)

    def _cfg(self, name, default):
        from app.config import CONFIG, CONFIG_ENV
        cfg = CONFIG[CONFIG_ENV]          # CONFIG 是 dict，非属性袋
        value = getattr(cfg, name, default)
        return default if value is None else value

    def _parse_hhmm(self, value, default):
        try:
            h, m = str(value or default).split(":")
            return int(h), int(m)
        except (ValueError, AttributeError):
            h, m = str(default).split(":")
            return int(h), int(m)

    # ---- 启动 ----

    def setup(self):
        from app.paper.broker import PaperBroker, PaperPosition
        from app.paper.data_provider import DailyBarProvider
        from app.paper.intraday_session import IntradaySimSession

        with self._tx() as db:
            row = db.fetchone(
                "SELECT * FROM paper_accounts WHERE id = ?", (self.account_id,))
        if not row:
            raise RunnerError(f"账户不存在: {self.account_id}")
        self.account = dict(row)
        mode = self.account["execution_mode"]
        if mode not in ("minute", "tick"):
            raise RunnerError(
                f"账户 {self.account_id} 非盘中模式: {mode}")
        if self.account["status"] != "running":
            raise RunnerError(
                f"账户 {self.account_id} 非 running（{self.account['status']}），"
                "supervisor 不应拉起")
        now = self.clock.now()
        self.trade_date = now.date().isoformat()
        self.mode = mode
        self.window_start = self._parse_hhmm(
            self.account.get("window_start"), "09:15")
        self.snapshot_interval = max(1, int(
            self.account.get("snapshot_interval_sec")
            or self._cfg("PAPER_SNAPSHOT_INTERVAL_SEC", 5)))

        # 持仓恢复 + T+1 交收（engine.py:196-224 同款语义）
        positions = {}
        with self._tx() as db:
            rows = db.fetchall(
                "SELECT * FROM paper_positions"
                " WHERE account_id = ? AND quantity > 0", (self.account_id,))
        for r in rows or []:
            positions[r["order_book_id"]] = PaperPosition(
                order_book_id=r["order_book_id"],
                quantity=int(r["quantity"]),
                available=int(r["available"]),
                avg_price=float(r["avg_price"]),
            )
        self.broker = PaperBroker(
            account_id=self.account_id,
            trade_date=self.trade_date,
            cash=float(self.account["cash"]),
            commission_rate=float(self.account["commission_rate"]),
            min_commission=float(self.account["min_commission"]),
            stamp_tax_rate=float(self.account.get("stamp_tax_rate") or 0.0),
            slippage_bp=float(self.account.get("slippage_bp") or 0.0),
            t_plus_one=bool(self.account.get("t_plus_one", 1)),
            lot_size=int(self.account.get("lot_size") or 100),
            positions=positions,
        )
        self.broker.roll_trading_day()

        # provider（测试注入 fake；生产按模式建真 provider）
        self.daily_provider = self._daily_provider or DailyBarProvider(
            self.db_config_dict)
        if mode == "minute":
            from app.paper.minute_provider import MinuteBarProvider
            self.minute_provider = self._minute_provider or MinuteBarProvider(
                interval_min=int(self.account.get("minute_interval") or 1))
        else:
            from app.paper.snapshot_provider import SnapshotProvider
            self.snapshot_provider = (self._snapshot_provider
                                      or SnapshotProvider())
            self.minute_provider = None

        # session + 撮合价 resolver（T4 参数化点）
        self.session = IntradaySimSession(
            account=self.account, broker=self.broker,
            provider=self.daily_provider,
            starting_cash=float(self.account["initial_capital"]),
            price_mode=self.account.get("price_mode") or "close",
            interval_min=int(self.account.get("minute_interval") or 1))
        self.session.price_resolver = self._resolve_price
        self.session.context = IntradayContextShim(self.session)
        self.feed = RunnerFeed(self)

        # 策略源码 + 引擎路由（尾项 15：engine_for_account 接线）
        self.engine = strategy_source.engine_for_account(self.account)
        if self.engine == "jq":
            self.driver = "jq"
            source_name, raw_text = \
                strategy_source.load_runtime_source_for_account(self.account)
            from app.batch.jq_compat import JQRuntime, _FeedRawContext
            self.runtime = JQRuntime(raw_text, source_name=source_name)
            self.runtime.exec_strategy()
            self.runtime.attach_feed(self.feed)
            self.runtime.init(_FeedRawContext(self.runtime))
        else:
            self.driver = "rqalpha"
            self.strategy_code = strategy_source.load_code_for_account(
                self.account)
            self._rq_module = self._exec_rqalpha_strategy()

        # 已执行调度集合（去重基线，T7 填充；T6 空表也走同一路径）
        self._load_fired()

        # runners 行（starting → running）
        with self._tx() as db:
            db.replace_into(
                "paper_runners",
                ["account_id", "trade_date", "pid", "status", "started_at",
                 "last_heartbeat", "next_fire_at", "message"],
                (self.account_id, self.trade_date, os.getpid(),
                 RUNNER_RUNNING, self.started_at, None, None, None))
        logger.info("paper runner started: account=%s mode=%s driver=%s",
                    self.account_id, self.mode, self.driver)

    def _exec_rqalpha_strategy(self):
        """engine.py:250-262 同款：_SHIM_LOCK + shim 注入 + exec 模块。"""
        from app.paper.rqalpha_shim import _SHIM_LOCK, rqalpha_shim_installed
        with _SHIM_LOCK:
            with rqalpha_shim_installed(self.session):
                module = types.ModuleType(f"paper_strategy_{self.account_id}")
                module.__dict__["__file__"] = \
                    f"<paper-intraday:{self.account_id}>"
                exec(compile(self.strategy_code,
                             f"<paper-intraday:{self.account_id}>", "exec"),
                     module.__dict__)
                handle_bar = getattr(module, "handle_bar", None)
                if not callable(handle_bar):
                    raise RunnerError("rqalpha 风格策略缺少 handle_bar(context, bar_dict)")
        return module

    def _resolve_price(self, obid: str):
        """撮合价来源：minute=最新分钟收盘；tick=最新快照（stale 拒撮合）。

        分钟模式对未跟踪标的**按需抓取**（daily 路径 provider.get_bar
        按需定价的同款语义——平账户首单不依赖 bar_dict 跟踪集）：
        get_bars 抓取即落库（T2 已含 _save_bars）+ 注入 session 分钟历史，
        后续分钟走 _refresh_minute_bars 缓存刷新。
        """
        if self.mode == "minute":
            price = self.session.latest_minute_close(obid)
            if price is not None:
                return price
            try:
                bars = self.minute_provider.get_bars(str(obid))
            except Exception as exc:  # noqa: BLE001 — 抓取失败拒撮合
                logger.warning("paper runner %s: on-demand minute fetch "
                               "failed %s: %s", self.account_id, obid, exc)
                return None
            if not bars:
                return None
            self.session.set_minute_history(str(obid), bars)
            return self.session.latest_minute_close(obid)
        snap = self._latest_snapshots.get(str(obid))
        if not snap:
            return None
        if snap.get("stale"):
            # 决策：快照全链路失败（stale）时拒撮合——宁缺毋错（spec §6.5）。
            # 返回 None 后 _price_or_reject（rqalpha_shim.py:278-285）会记
            # 通用拒单 (obid, reason)，此处只留 WARNING 不重复 append。
            logger.warning("paper runner %s: snapshot stale, "
                           "reject matching %s", self.account_id, obid)
            return None
        return snap.get("last_price")

    def _quote_for(self, obid: str):
        """get_current_data 数据源：minute=分钟 bar 合成；tick=快照。"""
        if self.mode == "tick":
            snap = dict(self._latest_snapshots.get(obid) or {})
            if not snap:
                return None
            snap.setdefault("paused", snap.get("last_price") is None)
            return snap
        bars = self.session._minute_bars.get(str(obid)) or []
        if not bars:
            return None
        first, last = bars[0], bars[-1]
        day_open = first.get("open")
        day_high = max((b.get("high") or 0.0) for b in bars) or None
        day_low = min((b.get("low") or b["high"]) for b in bars) or None
        return {"last_price": last.get("close"), "preclose": None,
                "paused": not (last.get("volume") or 0) > 0, "stale": False,
                "day_open": day_open, "day_high": day_high, "day_low": day_low}

    # ---- 心跳 ----

    def _beat_once(self):
        timeout = int(self._cfg("PAPER_RUNNER_HEARTBEAT_TIMEOUT", 90))
        next_fire = None
        if self._last_minute is not None:
            next_fire = (self._last_minute + timedelta(minutes=1)) \
                .strftime("%Y-%m-%d %H:%M:%S")
        with self._tx() as db:
            db.execute(
                "UPDATE paper_runners SET last_heartbeat = ?, next_fire_at = ?"
                " WHERE account_id = ?",
                (_now_iso(), next_fire, self.account_id))

    def _start_heartbeat(self):
        timeout = int(self._cfg("PAPER_RUNNER_HEARTBEAT_TIMEOUT", 90))
        interval = max(5, timeout // 3)

        def loop():
            while not self._hb_stop.wait(interval):
                try:
                    self._beat_once()
                except Exception as exc:  # noqa: BLE001 — 心跳失败不致命
                    logger.warning("paper runner heartbeat failed: %s", exc)

        self._hb_thread = threading.Thread(
            target=loop, daemon=True, name=f"paper-hb-{self.account_id}")
        self._hb_thread.start()

    def _stop_heartbeat(self):
        self._hb_stop.set()
        if self._hb_thread is not None:
            self._hb_thread.join(timeout=2)

    # ---- 停止/暂停感知 ----

    def _check_stop(self) -> bool:
        """supervisor 停止请求（runners.status='stopping'）或账户被暂停/删除。"""
        if self._stop_requested:
            return True
        try:
            with self._tx() as db:
                row = db.fetchone(
                    "SELECT status FROM paper_runners WHERE account_id = ?",
                    (self.account_id,))
                acct = db.fetchone(
                    "SELECT status FROM paper_accounts WHERE id = ?",
                    (self.account_id,))
        except Exception:  # noqa: BLE001 — DB 抖动不误杀 runner
            return False
        if row is None:
            return True                      # runners 行被清 → 外部干预
        if row["status"] == RUNNER_STOPPING:
            self._stop_requested = True
            return True
        if acct is None or acct["status"] != "running":
            self._stop_requested = True      # 暂停/删除即时终止（spec §6）
            return True
        return False

    # ---- 调度去重（T7 完整语义；T6 提供骨架与持久化）----

    def _load_fired(self):
        with self._tx() as db:
            rows = db.fetchall(
                "SELECT schedule_key FROM paper_fired_schedules"
                " WHERE account_id = ? AND trade_date = ?",
                (self.account_id, self.trade_date))
        self._fired = {str(r["schedule_key"]) for r in rows or []}

    def _mark_fired(self, keys):
        new = [k for k in keys if k not in self._fired]
        if not new:
            return False
        now = _now_iso()
        with self._tx() as db:
            for key in new:
                db.execute(
                    """INSERT INTO paper_fired_schedules
                       (account_id, trade_date, schedule_key, fired_at)
                       VALUES (?,?,?,?)""",
                    (self.account_id, self.trade_date, key, now))
        self._fired.update(new)
        return True

    # ---- 分钟处理 ----

    def _refresh_minute_bars(self, minute_str: str):
        for obid in list(self.session.tracked_symbols()):
            try:
                bars = self.minute_provider.get_bars(obid)
            except Exception as exc:  # noqa: BLE001 — 单标的失败不致命
                logger.warning("minute bars refresh failed %s: %s", obid, exc)
                continue
            if bars:
                self.session.set_minute_history(obid, bars)
        if self.minute_provider is not None:
            self.minute_provider.purge(
                int(self._cfg("PAPER_MINUTE_RETENTION_DAYS", 5)))

    def _refresh_snapshots(self):
        codes = list(self.session.tracked_symbols())
        if not codes:
            self._latest_snapshots = {}
            return
        try:
            self._latest_snapshots = self.snapshot_provider.get_snapshots(codes)
        except Exception as exc:  # noqa: BLE001
            logger.warning("snapshot refresh failed: %s", exc)
            # 全失败且无历史 → 保留上一轮（provider 内部已有 stale 语义）

    def _update_prices(self):
        prices = {}
        for obid in list(self.broker.positions.keys()):
            if self.mode == "minute":
                price = self.session.latest_minute_close(obid)
            else:
                snap = self._latest_snapshots.get(obid) or {}
                price = snap.get("last_price") if not snap.get("stale") else None
            if price:
                prices[obid] = float(price)
        self.broker.set_prices(prices)

    def _process_minute(self, minute_dt: datetime):
        """单分钟处理：取数 → 估值价 → 驱动策略 → 单事务落库。

        策略异常不杀 runner（计错误数，熔断见 _on_error）；落库无条件执行
        （崩溃一致性：库内状态永远 ≥ 已成功处理的 bar 序列）。
        """
        minute_str = minute_dt.strftime("%Y-%m-%d %H:%M:%S")
        self.current_minute_dt = minute_dt
        self.session.set_current_minute(minute_str)
        if self.mode == "minute":
            self._refresh_minute_bars(minute_str)
        else:
            self._refresh_snapshots()
        self._update_prices()
        try:
            self._drive_strategy(minute_dt)
            self.consecutive_errors = 0
        except Exception as exc:  # noqa: BLE001 — 策略错误隔离（spec §6.5）
            self._on_error(minute_dt, exc)
        finally:
            self._persist_minute(minute_str)
            self._last_minute = minute_dt

    def _drive_strategy(self, minute_dt: datetime):
        if self.driver == "jq":
            self._dispatch_jq(minute_dt)
            self.runtime.run_minute(minute_dt, self.session.bar_dict)
        else:
            from app.paper.rqalpha_shim import _SHIM_LOCK
            handle_bar = getattr(self._rq_module, "handle_bar", None)
            if callable(handle_bar):
                with _SHIM_LOCK:
                    handle_bar(self.session.context, self.session.bar_dict)

    def _dispatch_jq(self, minute_dt: datetime):
        """注册时刻派发（完整去重语义在 T7；T6 骨架：到期集合 → 先落库后派发）。"""
        raise NotImplementedError("jq 派发在 T7 接线")  # T7 Step 3 替换

    def _on_error(self, minute_dt: datetime, exc: Exception):
        self.consecutive_errors += 1
        limit = int(self._cfg("PAPER_CONSECUTIVE_ERROR_LIMIT", 20))
        effective = self._error_limit or limit
        logger.exception("paper runner strategy error: account=%s minute=%s"
                         " (%d/%d)", self.account_id, minute_dt,
                         self.consecutive_errors, effective)
        if self.consecutive_errors >= effective:
            raise RunnerPause(
                f"策略连续错误 {self.consecutive_errors} 次（阈值 {effective}），"
                f"账户自动暂停: {exc}")

    def _persist_minute(self, minute_str: str, *, settle: bool = False):
        """单事务落库（engine.py:310-364 _persist_day 同款形态 + 盘中净值点）。"""
        from app.paper.db import paper_transaction
        with self._tx() as db:
            for trade in self.broker.trades:
                db.replace_into(
                    "paper_trades",
                    ["id", "account_id", "trade_date", "order_book_id", "side",
                     "quantity", "price", "amount", "fee", "created_at"],
                    (trade.id, trade.account_id, trade.trade_date,
                     trade.order_book_id, trade.side, trade.quantity,
                     trade.price, trade.amount, trade.fee, _now_iso()))
            db.execute("DELETE FROM paper_positions WHERE account_id = ?",
                       (self.account_id,))
            now = _now_iso()
            for pos in self.broker.positions.values():
                if pos.quantity <= 0:
                    continue
                db.replace_into(
                    "paper_positions",
                    ["account_id", "order_book_id", "quantity", "available",
                     "avg_price", "updated_at"],
                    (self.account_id, pos.order_book_id, pos.quantity,
                     pos.available, pos.avg_price, now))
            snapshot = self.broker.snapshot()
            initial = float(self.account["initial_capital"])
            return_pct = ((snapshot["total_value"] - initial) / initial * 100.0
                          if initial else 0.0)
            bench_close = None
            if settle:
                bench_close = self._benchmark_close()
            db.replace_into(
                "paper_equity",
                ["account_id", "trade_date", "cash", "market_value",
                 "total_value", "return_pct", "benchmark_close"],
                (self.account_id, self.trade_date, snapshot["cash"],
                 snapshot["market_value"], snapshot["total_value"],
                 return_pct, bench_close))
            db.replace_into(
                "paper_intraday_equity",
                ["account_id", "trade_date", "minute_dt", "total_value",
                 "cash", "market_value"],
                (self.account_id, self.trade_date, minute_str,
                 snapshot["total_value"], snapshot["cash"],
                 snapshot["market_value"]))
            db.execute(
                """UPDATE paper_accounts
                   SET cash = ?, last_trade_date = ?, updated_at = ?
                   WHERE id = ?""",
                (self.broker.cash, self.trade_date, now, self.account_id))
            self.broker.trades = []       # 已落库，防重复（engine 同款）

    def _benchmark_close(self):
        """结算基准收盘：尽力取当日日线（未发布 → None，决策 2）。"""
        try:
            benchmark = self.account.get("benchmark")
            day = datetime.strptime(self.trade_date, "%Y-%m-%d").date()
            bar = self.daily_provider.get_bar(benchmark, day)
            if bar and bar.get("close"):
                return float(bar["close"])
        except Exception:  # noqa: BLE001
            pass
        return None

    # ---- 收盘结算 / 收尾 ----

    def _settle(self):
        last = self._last_minute or self.clock.now().replace(second=0,
                                                             microsecond=0)
        minute_str = last.strftime("%Y-%m-%d %H:%M:%S")
        self.current_minute_dt = last
        self.session.set_current_minute(minute_str)
        self._update_prices()
        self._persist_minute(minute_str, settle=True)

    def _after_trading_end(self):
        try:
            if self.driver == "jq":
                self.runtime.run_after_trading_end(self.clock.now())
            else:
                after = getattr(self._rq_module, "after_trading_end", None)
                if callable(after):
                    from app.paper.rqalpha_shim import _SHIM_LOCK
                    with _SHIM_LOCK:
                        after(self.session.context)
        except Exception:  # noqa: BLE001 — 收尾钩子错误不翻成败
            logger.exception("paper runner after_trading_end failed: %s",
                             self.account_id)

    def _finish(self, status: str, message: str | None = None) -> dict:
        with self._tx() as db:
            db.replace_into(
                "paper_runners",
                ["account_id", "trade_date", "pid", "status", "started_at",
                 "last_heartbeat", "next_fire_at", "message"],
                (self.account_id, self.trade_date, os.getpid(), status,
                 self.started_at, _now_iso(), None, message))
        return {"account_id": self.account_id, "status": status,
                "trades": self._trades_count(), "message": message}

    def _trades_count(self) -> int:
        with self._tx() as db:
            row = db.fetchone(
                "SELECT COUNT(*) AS n FROM paper_trades"
                " WHERE account_id = ? AND trade_date = ?",
                (self.account_id, self.trade_date))
        return int(row["n"]) if row else 0

    # ---- 主循环 ----

    def run(self) -> dict:
        self.setup()
        self._start_heartbeat()
        try:
            return self._run_loop()
        except RunnerPause as exc:
            self._pause_account(str(exc))
            return self._finish(RUNNER_ERROR, str(exc))
        except Exception as exc:  # noqa: BLE001 — 兜底：状态必落库
            logger.exception("paper runner fatal: account=%s", self.account_id)
            return self._finish(RUNNER_ERROR, f"runner 致命错误: {exc}")
        finally:
            self._stop_heartbeat()

    def _run_loop(self) -> dict:
        now = self.clock.now()
        ws_h, ws_m = self.window_start
        # 早于 window_start 启动（supervisor 09:10 拉起）：等到 09:15
        start_dt = now.replace(hour=ws_h, minute=ws_m, second=0, microsecond=0)
        while self.clock.now() < start_dt:
            if self._check_stop():
                return self._finish(RUNNER_STOPPED, "收到停止请求（盘前）")
            self.clock.sleep(min(60, max(
                1, (start_dt - self.clock.now()).total_seconds())))
        # observe-only：initialize/before_trading_start（决策 1：不派发不撮合）
        self._enter_pre(start_dt)
        while True:
            if self._check_stop():
                return self._finish(RUNNER_STOPPED, "收到停止请求")
            now = self.clock.now().replace(second=0, microsecond=0)
            mh, mm = MORNING_START
            eh, em = MORNING_END
            ah, am = AFTERNOON_START
            fh, fm = MATCH_END
            morning_start = now.replace(hour=mh, minute=mm, second=0,
                                        microsecond=0)
            morning_end = now.replace(hour=eh, minute=em, second=0,
                                      microsecond=0)
            afternoon_start = now.replace(hour=ah, minute=am, second=0,
                                          microsecond=0)
            match_end = now.replace(hour=fh, minute=fm, second=0,
                                    microsecond=0)
            if now >= match_end:
                self._settle()
                self._after_trading_end()
                return self._finish(RUNNER_EXITED)
            if morning_end <= now < afternoon_start:
                # 午休：睡到 13:00（60s 分片，停止请求感知）
                wait = (afternoon_start - self.clock.now()).total_seconds()
                self.clock.sleep(min(_LUNCH_SLEEP_CHUNK, max(1, wait)))
                continue
            if now < morning_start:
                wait = (morning_start - self.clock.now()).total_seconds()
                self.clock.sleep(min(_LUNCH_SLEEP_CHUNK, max(1, wait)))
                continue
            # 撮合窗口内：处理当前分钟（未处理过），然后睡到下一分钟界
            if self._last_minute is None or self._last_minute < now:
                try:
                    self._process_minute(now)
                except (ClockExhausted, RunnerPause):
                    raise
                except Exception:  # noqa: BLE001 — _process_minute 已内捕；
                    # 此处兜住取数/落库层异常（计错误熔断同路径）
                    self._on_error(now, Exception("minute processing failed"))
            wait = (now + timedelta(minutes=1)
                    - self.clock.now()).total_seconds()
            if wait > 0:
                self.clock.sleep(min(_LUNCH_SLEEP_CHUNK, wait))
            else:
                self.clock.sleep(1)   # 处理超时越界：1s 推进防原地死循环

    def _enter_pre(self, start_dt: datetime):
        """09:15 observe-only：jq=run_before_trading_start；rqalpha=init。"""
        try:
            if self.driver == "jq":
                self.runtime.run_before_trading_start(start_dt)
            else:
                init_fn = getattr(self._rq_module, "init", None)
                if callable(init_fn):
                    from app.paper.rqalpha_shim import _SHIM_LOCK
                    with _SHIM_LOCK:
                        init_fn(self.session.context)
            self._beat_once()
        except Exception as exc:  # noqa: BLE001 — 盘前钩子错误同样熔断计数
            self.consecutive_errors += 1
            logger.exception("paper runner pre-open hook failed: account=%s",
                             self.account_id)
            if self.consecutive_errors >= int(
                    self._error_limit
                    or self._cfg("PAPER_CONSECUTIVE_ERROR_LIMIT", 20)):
                raise RunnerPause(f"盘前钩子连续错误: {exc}")

    def _pause_account(self, message: str):
        with self._tx() as db:
            db.execute(
                "UPDATE paper_accounts SET status = 'paused', updated_at = ?"
                " WHERE id = ?", (_now_iso(), self.account_id))
        logger.warning("paper runner auto-paused account=%s: %s",
                       self.account_id, message)


class RunnerPause(Exception):
    """错误熔断触发：账户自动暂停 + runner error 退出。"""


# ---------------------------------------------------------------------------
# 入口
# ---------------------------------------------------------------------------

def build_runner_app():
    """runner 子进程的最小 Flask app（current_app.config 依赖见模块 docstring）。

    键名已对实名核实：DB 凭据键是 DB_HOST/DB_PORT/DB_USER/DB_PASSWORD/DB_NAME
    （database.py:67-71 直读这五个，**不存在 MYSQL_*** 键）；CONFIG 是
    dict{env: Config}，直接下标（getattr(CONFIG, env) 必 AttributeError）。
    mariadb 权威连接参数 = supervisor 注入的 PAPER_RUNNER_DB_CONFIG env
    （main() 解析后构造 db_config_dict），Flask config 键仅供同进程消费兜底。
    """
    from flask import Flask
    from app.config import CONFIG, CONFIG_ENV
    cfg = CONFIG[CONFIG_ENV]
    app = Flask("paper_runner")
    for key in ("DB_TYPE", "DB_HOST", "DB_PORT", "DB_USER", "DB_PASSWORD",
                "DB_NAME", "BACKTEST_BASE_DIR", "BACKTEST_BATCH_DB_PATH",
                "BACKTEST_PAPER_DB_PATH", "RQALPHA_BUNDLE_PATH"):
        value = getattr(cfg, key, None)
        if value is not None:
            app.config[key] = value
    # 环境变量兜底（supervisor spawn 时注入；wsgi _load_env_file 已载入 os.environ）
    for env_key in ("BACKTEST_BASE_DIR", "BACKTEST_PAPER_DB_PATH",
                    "BACKTEST_BATCH_DB_PATH", "DB_TYPE", "DB_HOST", "DB_PORT",
                    "DB_USER", "DB_PASSWORD", "DB_NAME"):
        if os.environ.get(env_key):
            app.config[env_key] = os.environ[env_key]
    app.config["TESTING"] = True
    return app


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m app.paper.runner",
        description="模拟实盘盘中 runner（minute/tick 账户）")
    parser.add_argument("--account", required=True, help="paper_accounts.id")
    args = parser.parse_args(argv)
    app = build_runner_app()
    with app.app_context():
        logging.basicConfig(
            level=logging.INFO,
            format="%(asctime)s %(levelname)s %(name)s %(message)s")
        db_config = None
        raw = os.environ.get("PAPER_RUNNER_DB_CONFIG")
        if raw:
            db_config = json.loads(raw)
        runner = IntradayRunner(args.account, db_config_dict=db_config)
        summary = runner.run()
        print(json.dumps(summary, ensure_ascii=False))
        return 0 if summary["status"] in (RUNNER_EXITED, RUNNER_STOPPED) else 1


if __name__ == "__main__":
    import sys
    sys.exit(main())
```

**实现注意：**
1. `load_runtime_source_for_account` 最小版在 **T6 同任务实装**（strategy_source.py，workspace/旧 id 分支；batch 行分支 T7 补全+补测）：

```python
def load_runtime_source_for_account(account: dict) -> tuple[str, str]:
    """盘中驱动运行时源码 → (source_name, source_text)。

    与 load_code_for_account 的差别：batch 登记行不物化聚宽包装体，
    直接取**聚宽原始源码**（_batch_active_source）——jq_compat.JQRuntime
    吃原始源码；workspace 行/旧 strategy_id 与 load_code_for_account 同。
    """
    strategy_uuid = str(account.get("strategy_uuid") or "").strip()
    if strategy_uuid:
        from app.database import get_db_connection
        from app.batch.registry import get_by_id, init_registry, resolve_source
        try:
            with get_db_connection(db_name="batch") as db:
                init_registry(db)
                row = get_by_id(db, strategy_uuid)
                if row is None:
                    raise LookupError(f"策略不存在: {strategy_uuid}")
                if row["ref_type"] == "batch_strategy":
                    _, text = _batch_active_source(db, str(row["ref_id"]))
                    return batch_wrapper_stem(row), text
                return strategy_uuid, resolve_source(db, strategy_uuid)["code"]
        except Exception as exc:
            if type(exc).__name__ == "OperationalError":
                raise LookupError(
                    f"登记表读取失败: {strategy_uuid}: {exc}") from exc
            raise
    legacy_id = account.get("strategy_id") or "strategy"
    return str(legacy_id), load_code_for_account(account)
```

2. `_dispatch_jq` 在 T6 抛 `NotImplementedError`；`FEATURE_JQ_DISPATCH = False`（runner.py 顶部）。**T7 Step 3 替换 `_dispatch_jq` 实装并翻转标记为 True**——TDD 序列内合法的增量开发标记。T6 提交时 `test_pre_open_observe_only` / `test_jq_minute_dispatch_and_dedup` 为 skip，其余 6 个 PASS。
3. `paper_runners` 的 `started_at` 用 runner 进程启动时刻（非账户行）；`_finish` 用 `replace_into` 全列覆写——心跳线程可能并发 UPDATE 同一行，sqlite 写锁串行化无脏写（mariadb 同理行锁）。
4. T6 commit 含 `strategy_source.py`（`load_runtime_source_for_account` 最小版）与 `minute_provider.py`（T2 `load_cached` 的 `order_book_id` 可选参增量）两文件小改动。

- [ ] **Step 4: 跑测试确认通过**

Run: `cd backtest && .venv/bin/python -m unittest discover -s tests -p "test_paper_runner.py" -v`
Expected: 8 tests：6 PASS + 2 skip（jq 派发路径，T7 接线后全 PASS）

- [ ] **Step 5: 回归（daily 路径零改动证据）**

Run: `cd backtest && .venv/bin/python -m unittest discover -s tests -p "test_paper_trading.py" -v && .venv/bin/python -m unittest discover -s tests -p "test_paper_unified_strategy.py" -v`
Expected: 全 PASS（runner.py 是新文件，未触碰 engine/service——`run_daily_for_all_accounts` 的 execution_mode 过滤在 T10）

- [ ] **Step 6: Commit**

```bash
git add backtest/app/paper/runner.py backtest/app/paper/strategy_source.py backtest/app/paper/minute_provider.py backtest/tests/test_paper_runner.py
git -c user.name=bloom8262 -c user.email=bloom8262@users.noreply.github.com commit -m "feat(paper): 盘中 runner 主进程骨架（时段状态机/rqalpha 驱动/单事务落库/心跳/错误熔断/尾项15 engine_for_account 接线）

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 7: jq 分钟驱动接线（注册时刻派发 + at-most-once 去重 + missed 标记）

**Files:**
- Modify: `backtest/app/paper/runner.py`（`FEATURE_JQ_DISPATCH` 翻转、`_dispatch_jq` 实装、`_preload_missed` 新增、`_run_loop` 挂钩、`__init__` 加 `_replay_mode`）
- Test: `backtest/tests/test_paper_runner.py`（去装饰器 + 新增 5 用例）

**设计（去重口径，决策 3 at-most-once）：**
- due 集合：`runtime.schedule_entries()`（T5，key=description）中非 every_bar 且 `sort_key == 当前分钟` 的条目 + 全部 every_bar 条目（key 加分钟后缀 `f"{key}@{YYYY-MM-DD HH:MM}"`，逐分钟独立）。
- **分钟级调和**：任一 key 已在 fired 集合（DB+内存）→ 整分钟跳过派发，未-fire 兄弟键调和补记 + WARNING——宁丢一次不双下单（决策 3）。
- 正常路径：**先 `_mark_fired`（DB INSERT 在派发前**——INSERT 后崩溃 → T9 重放跳过该分钟）再 `runtime.dispatch_schedules_at`（T5 同分钟幂等守卫防重入）。
- **missed 预载**：live 首个撮合分钟 `_preload_missed`——`sort_key < 当前分钟` 且未-fire 的非 every_bar 调度调和记录 + WARNING，不迟到补发（决策 1；9:30 前注册的调度天然涵盖：首撮合分钟 cutoff=570）。重放模式（T9 `_replay_mode=True`）不写 DB——库内只留真实 live 派发记录。
- 依赖锚点（T5 已交付，实码见计划 T5 Step 3）：`dispatch_schedules_at` 幂等守卫 `_last_dispatch_key`（返回已触发 description 清单）、`schedule_entries()` 返回 `{'key','sort_key','description'}`。

- [ ] **Step 1: 写失败测试（test_paper_runner.py）**

1a. **摘除 T6 的两个 skip 装饰器**：`test_pre_open_observe_only` 与 `test_jq_minute_dispatch_and_dedup` 上的 `@unittest.skipUnless(FEATURE_JQ_DISPATCH, "jq 派发在 T7 接线")` 行删除（flag T7 Step 3 翻 True 后两测试转绿）。

1b. 模块级新增两个策略源（紧跟 `JQ_STRATEGY` 之后）：

```python
JQ_EARLY_STRATEGY = """
from jqdata import *

FIRED = []


def initialize(context):
    context.stock = '600519.XSHG'
    run_daily(early, time='9:25')
    run_daily(buy, time='9:31')


def early(context):
    FIRED.append('early')
    order(context.stock, 100)


def buy(context):
    FIRED.append('buy')
    order(context.stock, 100)
"""

JQ_TWICE_STRATEGY = """
from jqdata import *

FIRED = []


def initialize(context):
    context.stock = '600519.XSHG'
    run_daily(buy, time='9:31')
    run_daily(sell_later, time='9:31')


def buy(context):
    FIRED.append('buy')
    order(context.stock, 100)


def sell_later(context):
    FIRED.append('sell_later')
"""
```

1c. `RunnerTestCase` 内新增 5 个用例（追加在 `test_beat_once_writes_heartbeat` 之后）：

```python
    # ---- T7：missed 预载 / at-most-once 去重 / 派发幂等 ----

    def test_preopen_schedule_skipped(self):
        # 9:30 前注册的调度（9:25）missed 调和记录、不迟到补发（决策 1）；
        # 9:31 调度正常触发
        self._make_account()
        clock = FakeClock(datetime(2026, 12, 15, 9, 10, 0),
                          datetime(2026, 12, 15, 15, 5, 0))
        rn = self._runner(clock, code=JQ_EARLY_STRATEGY, engine="jq")
        summary = rn.run()
        self.assertEqual(summary["status"], "exited")
        self.assertEqual(rn.runtime._ns["FIRED"], ["buy"])
        from app.paper.db import paper_transaction
        with paper_transaction() as db:
            trades = db.fetchall(
                "SELECT * FROM paper_trades WHERE account_id='acct1'")
            fired = db.fetchall(
                "SELECT schedule_key FROM paper_fired_schedules"
                " WHERE account_id='acct1' AND trade_date='2026-12-15'")
        keys = {r["schedule_key"] for r in fired}
        self.assertEqual(len(trades), 1)
        self.assertIn("run_daily(early, '9:25')", keys)   # missed 调和记录
        self.assertIn("run_daily(buy, '9:31')", keys)

    def test_crash_dedup_skips_fired_minute(self):
        # 崩溃前已调和记录 buy@9:31 → 重启后整分钟跳过：sell_later@9:31
        # 调和补记 missed，两者都不再触发（at-most-once，决策 3）
        self._make_account()
        from app.paper.db import paper_transaction
        now = datetime.now().isoformat(timespec="seconds")
        with paper_transaction() as db:
            db.execute(
                "INSERT INTO paper_fired_schedules"
                " (account_id, trade_date, schedule_key, fired_at)"
                " VALUES (?,?,?,?)",
                ("acct1", "2026-12-15", "run_daily(buy, '9:31')", now))
        clock = FakeClock(datetime(2026, 12, 15, 9, 10, 0),
                          datetime(2026, 12, 15, 15, 5, 0))
        rn = self._runner(clock, code=JQ_TWICE_STRATEGY, engine="jq")
        summary = rn.run()
        self.assertEqual(summary["status"], "exited")
        with paper_transaction() as db:
            trades = db.fetchall(
                "SELECT * FROM paper_trades WHERE account_id='acct1'")
            fired = db.fetchall(
                "SELECT schedule_key FROM paper_fired_schedules"
                " WHERE account_id='acct1' AND trade_date='2026-12-15'")
        self.assertEqual(trades, [])
        keys = {r["schedule_key"] for r in fired}
        self.assertEqual(len(keys), 2)   # buy（预置）+ sell_later（调和补记）
        self.assertEqual(rn.runtime._ns["FIRED"], [])

    def test_dispatch_idempotent_within_minute(self):
        # 同分钟重入：DB 去重（_fired）+ T5 runtime 幂等守卫双保险
        self._make_account()
        clock = FakeClock(datetime(2026, 12, 15, 9, 10, 0),
                          datetime(2026, 12, 15, 15, 5, 0))
        rn = self._runner(clock, code=JQ_STRATEGY, engine="jq")
        rn.setup()
        first = rn._dispatch_jq(datetime(2026, 12, 15, 9, 31, 0))
        second = rn._dispatch_jq(datetime(2026, 12, 15, 9, 31, 30))
        self.assertEqual(first, ["run_daily(buy, '9:31')"])
        self.assertEqual(second, [])
        self.assertEqual(len(rn.broker.trades), 1)

    # ---- T7：load_runtime_source_for_account batch/workspace 分支 ----

    def test_runtime_source_batch_row_returns_raw(self):
        # batch 登记行 → 聚宽**原始源码**（非物化包装体）——JQRuntime 直接
        # 吃原文；name = batch_wrapper_stem 口径
        from contextlib import contextmanager
        from app.paper import strategy_source

        @contextmanager
        def fake_conn(db_name=None):
            yield object()

        row = {"id": "u1", "ref_type": "batch_strategy", "ref_id": "r1",
               "engine": "jq", "name": "jq 策略"}
        with mock.patch("app.database.get_db_connection", fake_conn), \
             mock.patch("app.batch.registry.init_registry",
                        lambda db: None), \
             mock.patch("app.batch.registry.get_by_id", return_value=row), \
             mock.patch.object(strategy_source, "_batch_active_source",
                               return_value=(Path("/tmp/x.py"),
                                             "RAW_JQ_TEXT")):
            name, text = strategy_source.load_runtime_source_for_account(
                {"strategy_uuid": "u1", "strategy_id": "jq_r1"})
        self.assertEqual(text, "RAW_JQ_TEXT")
        self.assertEqual(name, "jq_r1")

    def test_runtime_source_workspace_row(self):
        # workspace 行 → resolve_source 原文；name = strategy_uuid
        from contextlib import contextmanager
        from app.paper import strategy_source

        @contextmanager
        def fake_conn(db_name=None):
            yield object()

        row = {"id": "u2", "ref_type": "workspace_file", "ref_id": "f2",
               "engine": "jq", "name": "工作台 jq"}
        with mock.patch("app.database.get_db_connection", fake_conn), \
             mock.patch("app.batch.registry.init_registry",
                        lambda db: None), \
             mock.patch("app.batch.registry.get_by_id", return_value=row), \
             mock.patch("app.batch.registry.resolve_source",
                        return_value={"code": "WS_JQ_CODE"}):
            name, text = strategy_source.load_runtime_source_for_account(
                {"strategy_uuid": "u2"})
        self.assertEqual(text, "WS_JQ_CODE")
        self.assertEqual(name, "u2")
```

注：后两个用例（strategy_source helper 分支）预期**立即绿**——helper 已随 T6 实装（T6 实现注意 1 的完整代码含 batch/workspace 分支）；其作用是钉死 T7 视角的行为契约防回归。T7 的 red 来自前 3 个派发用例 + 2 个摘除装饰器的 jq 用例。

- [ ] **Step 2: 跑测试确认失败**

Run: `cd backtest && .venv/bin/python -m unittest discover -s tests -p "test_paper_runner.py" -v`
Expected: 13 tests——`NotImplementedError: jq 派发在 T7 接线`（5 个 jq 派发用例红：test_pre_open_observe_only / test_jq_minute_dispatch_and_dedup / test_preopen_schedule_skipped / test_crash_dedup_skips_fired_minute / test_dispatch_idempotent_within_minute）+ 8 PASS（strategy_source 两分支用例绿）

- [ ] **Step 3: 实装（runner.py 四处改动）**

3a. 模块顶部翻转标记：

```python
# jq 派发驱动已接线（T7）：runner jq 驱动经 _dispatch_jq 派发注册时刻调度
FEATURE_JQ_DISPATCH = True
```

3b. `__init__` 加恢复标志（锚点：`self._latest_snapshots: dict[str, dict] = {}` 行之后）：

```python
        self._replay_mode = False     # T9 干跑重放期间置 True：只查 fired 不写 DB
```

3c. `_dispatch_jq` 桩替换为实装（返回触发清单，供测试/日志）：

```python
    def _dispatch_jq(self, minute_dt: datetime) -> list[str]:
        """jq 注册时刻派发 + runner 侧 at-most-once 去重（决策 3）。

        返回本次触发的 description 清单（跳过/无到期 → []）。
        """
        if not FEATURE_JQ_DISPATCH:
            return []
        entries = self.runtime.schedule_entries()
        minute_of_day = minute_dt.hour * 60 + minute_dt.minute
        due_keys: list[str] = []
        for e in entries:
            desc = e["description"] or ""
            is_every = (e["sort_key"] is not None and e["sort_key"] < 0) \
                or "'every_bar'" in desc
            if is_every:
                # every_bar 逐分钟独立键（崩溃重放按分钟跳过语义一致）
                due_keys.append(f"{e['key']}@{minute_dt:%Y-%m-%d %H:%M}")
            elif e["sort_key"] == minute_of_day:
                due_keys.append(e["key"])
        if not due_keys:
            return []
        already = [k for k in due_keys if k in self._fired]
        if already:
            # 分钟级调和：任一 key 已 fire → 整分钟跳过（避免双发）；
            # 未-fire 兄弟键补记 missed——宁丢一次不双下单
            missing = [k for k in due_keys if k not in self._fired]
            if missing and not self._replay_mode:
                self._mark_fired(missing)
            logger.warning(
                "paper runner %s minute %s dispatch skipped"
                " (already fired: %s)", self.account_id, minute_dt, already)
            return []
        if not self._replay_mode:
            # DB INSERT 在派发前：崩溃后重放跳过该分钟（at-most-once）
            self._mark_fired(due_keys)
        fired = self.runtime.dispatch_schedules_at(minute_dt)
        if fired:
            logger.info("paper runner %s dispatched at %s: %s",
                        self.account_id, minute_dt, fired)
        return fired or []

    def _preload_missed(self, first_minute: datetime):
        """live 首个撮合分钟：已过期调度标记 missed（不迟到补发——决策 1）。

        口径：非 every_bar 且 sort_key < 当前分钟角分 且未-fire → 调和记录
        + WARNING（9:30 前注册的调度天然涵盖：首撮合分钟 cutoff=570）。
        every_bar 无 missed 概念（逐分钟触发）。重放模式不写 DB。
        """
        cutoff = first_minute.hour * 60 + first_minute.minute
        missed = []
        for e in self.runtime.schedule_entries():
            desc = e["description"] or ""
            if e["sort_key"] is None or e["sort_key"] < 0 \
                    or "'every_bar'" in desc:
                continue
            if e["sort_key"] < cutoff and e["key"] not in self._fired:
                missed.append(e["key"])
        if missed:
            if not self._replay_mode:
                self._mark_fired(missed)
            logger.warning(
                "paper runner %s skipped %d missed schedule(s) before %s: %s",
                self.account_id, len(missed), first_minute, missed)
```

3d. `_run_loop` 挂钩（锚点：`# 撮合窗口内：处理当前分钟` 注释之前插入）：

```python
            if self._last_minute is None and self.driver == "jq":
                self._preload_missed(now)   # 迟到启动/respawn：过期调度不补发
```

（`now` 此处已是 `replace(second=0, microsecond=0)` 截断分钟；`_last_minute` 在首个 `_process_minute` 的 finally 置位 → 预载只跑一次。重放路径（T9）自会置 `_last_minute`，live 循环不再触发预载。）

- [ ] **Step 4: 跑测试确认通过**

Run: `cd backtest && .venv/bin/python -m unittest discover -s tests -p "test_paper_runner.py" -v`
Expected: 13 tests 全 PASS（含摘除装饰器的 2 个 T6 jq 用例）

- [ ] **Step 5: 回归**

Run: `cd backtest && .venv/bin/python -m unittest discover -s tests -p "test_jq_compat_intraday.py" -v && .venv/bin/python -m unittest discover -s tests -p "test_paper_trading.py" -v`
Expected: 全 PASS（jq_compat 本任务零改动；engine daily 路径零触碰）

- [ ] **Step 6: Commit**

```bash
git add backtest/app/paper/runner.py backtest/tests/test_paper_runner.py
git -c user.name=bloom8262 -c user.email=bloom8262@users.noreply.github.com commit -m "feat(paper): jq 盘中派发接线（注册时刻 at-most-once 去重/分钟级调和/missed 预载不补发）

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 8: tick 模式（快照轮询时间线 + 节流驱动 + 合成分钟 bar）

**Files:**
- Modify: `backtest/app/paper/runner.py`（`__init__` 3 属性、`_run_loop` tick 分支、`_tick_loop`/`_process_tick`/`_synthetic_bars` 新增、`_resolve_price` tick 分支按需抓取、`_refresh_snapshots` 平账户保留）
- Test: `backtest/tests/test_paper_runner.py`（`FakeSnapshotProvider` + 2 个 tick 策略 + 4 用例）

**设计（决策 4/5 的 runner 侧落点）：**
- tick 时间线 = 快照轮询（`snapshot_interval_sec`，默认 5s）：每 interval 一次 `_refresh_snapshots` → 估值价 → 驱动策略；撮合窗口外（盘前/午休）60s 分片睡到边界（停止请求感知一致，且整分对齐保证节流畅合）。
- jq：`_dispatch_jq(当前分钟)` 每 tick 调用（T5 幂等守卫防同分钟重入）；`handle_data` 每分钟一次（`_last_handle_minute` 门）——**注册时刻派发、handle_data 按分钟**，与聚宽分钟回测语义一致。
- rqalpha：`handle_bar` 按 `PAPER_TICK_HANDLE_BAR_INTERVAL_SEC`（默认 60s）节流（决策 4）——5 秒快照轮询不得刷策略。
- bar_dict 数据源：`_synthetic_bars` 把快照合成单根「分钟 bar」（open=high=low=close=最新价）注入 `session._minute_bars` → `IntradayBarDict`/`BarShim`/`_JQBar` 链零改动；high/low 非真实日内极值（已知局限，Self-Review 现场确认清单登记）。
- 平账户按需快照：`_resolve_price` tick 分支对 `_latest_snapshots` 未命中代码单次 `get_snapshots([obid])` 抓取（与分钟模式按需抓取同款语义）；`_refresh_snapshots` 平账户**保留**既有快照（不清空，防按需条目每 tick 被抹）。
- 落库每分钟一次（`_last_persist_minute` 门，PK=minute_dt）——DB 负载与分钟模式相同（240 点/日）；`_last_minute` 同步置位（结算/心跳/预载门复用）。

- [ ] **Step 1: 写失败测试（test_paper_runner.py）**

1a. 模块级新增（紧跟 `FakeDailyProvider` 之后）：

```python
class FakeSnapshotProvider:
    """快照行情替身：固定价；stale 开关模拟全链路失败（T3 契约形态）。"""

    def __init__(self, prices, stale=False):
        self.prices = dict(prices)
        self.stale = stale
        self.calls = 0

    def get_snapshots(self, codes):
        self.calls += 1
        out = {}
        for c in codes:
            price = self.prices.get(c)
            if price is None:
                continue
            out[c] = {"last_price": price, "preclose": None, "name": c,
                      "volume": 1000.0, "amount": price * 1000.0,
                      "ts": "2026-12-15T09:30:00",
                      "stale": self.stale, "age_sec": 0.0}
        return out
```

1b. 模块级新增两个 tick 策略（紧跟 `RQ_BOOM_STRATEGY` 之后）：

```python
RQ_TICK_BUY_STRATEGY = """
def init(context):
    context.fired = False


def handle_bar(context, bar_dict):
    if context.fired:
        return
    order_shares('600519.XSHG', 100)
    context.fired = True
"""

RQ_TICK_COUNT_STRATEGY = """
CALLS = []


def handle_bar(context, bar_dict):
    CALLS.append(str(context.now))
"""
```

1c. `RunnerTestCase` 内新增 helper + 4 用例（追加在 T7 用例之后）：

```python
    # ---- T8：tick 模式 ----

    def _tick_runner(self, clock, code=RQ_TICK_BUY_STRATEGY,
                     engine="rqalpha", prices=None, stale=False):
        provider = FakeSnapshotProvider(
            prices or {"600519.XSHG": 12.34, "000300.XSHG": 4000.0},
            stale=stale)
        rn = self._runner(clock, code=code, engine=engine,
                          snapshot_provider=provider)
        return rn, provider

    def test_tick_mode_full_day(self):
        self._make_account(execution_mode="tick", snapshot_interval_sec=5)
        clock = FakeClock(datetime(2026, 12, 15, 9, 10, 0),
                          datetime(2026, 12, 15, 15, 5, 0))
        rn, provider = self._tick_runner(clock)
        summary = rn.run()
        self.assertEqual(summary["status"], "exited")
        # 5s 轮询：持仓建立后每 tick 一次快照刷新（撮合窗口 ~2880 tick）
        self.assertGreater(provider.calls, 1000)
        from app.paper.db import paper_transaction
        with paper_transaction() as db:
            trades = db.fetchall(
                "SELECT * FROM paper_trades WHERE account_id='acct1'")
            equity = db.fetchall(
                "SELECT * FROM paper_intraday_equity WHERE account_id='acct1'")
            run_row = db.fetchone(
                "SELECT * FROM paper_runners WHERE account_id='acct1'")
        self.assertEqual(len(trades), 1)
        self.assertAlmostEqual(trades[0]["price"], 12.34, places=2)
        # 净值点每分钟一条（9:30-11:29 + 13:00-14:59 = 240），
        # 结算覆写 14:59 同 PK 行
        self.assertEqual(len(equity), 240)
        self.assertEqual(run_row["status"], "exited")

    def test_tick_handle_bar_throttled_per_interval(self):
        # 决策 4：handle_bar 每 PAPER_TICK_HANDLE_BAR_INTERVAL_SEC(60s) 一次。
        # 单元级直调 _process_tick（不依赖全天驱动的 FakeClock 对齐——
        # 全天路径下 60s 节流与每分钟一次驱动不可区分，此测钉死节流语义）
        self._make_account(execution_mode="tick", snapshot_interval_sec=5)
        clock = FakeClock(datetime(2026, 12, 15, 9, 10, 0),
                          datetime(2026, 12, 15, 15, 5, 0))
        rn, _ = self._tick_runner(clock, code=RQ_TICK_COUNT_STRATEGY)
        rn.setup()
        rn._process_tick(datetime(2026, 12, 15, 9, 30, 0),
                         datetime(2026, 12, 15, 9, 30, 0))
        rn._process_tick(datetime(2026, 12, 15, 9, 30, 5),
                         datetime(2026, 12, 15, 9, 30, 0))
        self.assertEqual(len(rn._rq_module.CALLS), 1)   # 5s < 60s → 节流
        rn._process_tick(datetime(2026, 12, 15, 9, 31, 0),
                         datetime(2026, 12, 15, 9, 31, 0))
        self.assertEqual(len(rn._rq_module.CALLS), 2)   # 恰 60s → 触发
        self.assertEqual(rn._rq_module.CALLS[0], "2026-12-15 09:30:00")

    def test_tick_stale_snapshots_reject_matching(self):
        # stale（全链路失败）→ 拒撮合（宁缺毋错）；零成交但 runner 正常收尾
        self._make_account(execution_mode="tick", snapshot_interval_sec=5)
        clock = FakeClock(datetime(2026, 12, 15, 9, 10, 0),
                          datetime(2026, 12, 15, 15, 5, 0))
        rn, provider = self._tick_runner(clock, stale=True)
        summary = rn.run()
        self.assertEqual(summary["status"], "exited")
        self.assertGreater(provider.calls, 0)
        from app.paper.db import paper_transaction
        with paper_transaction() as db:
            trades = db.fetchall(
                "SELECT * FROM paper_trades WHERE account_id='acct1'")
            acct = db.fetchone(
                "SELECT * FROM paper_accounts WHERE id='acct1'")
        self.assertEqual(trades, [])
        self.assertAlmostEqual(acct["cash"], 100000.0, places=2)

    def test_tick_jq_dispatches_at_registered_minute(self):
        # jq tick：注册时刻（9:31）到点派发一次；虚拟时间 = 注册时分
        self._make_account(execution_mode="tick", snapshot_interval_sec=5)
        clock = FakeClock(datetime(2026, 12, 15, 9, 10, 0),
                          datetime(2026, 12, 15, 15, 5, 0))
        rn, _ = self._tick_runner(clock, code=JQ_STRATEGY, engine="jq")
        summary = rn.run()
        self.assertEqual(summary["status"], "exited")
        self.assertEqual(rn.runtime._ns["FIRED"], ["2026-12-15 09:31:00"])
        from app.paper.db import paper_transaction
        with paper_transaction() as db:
            trades = db.fetchall(
                "SELECT * FROM paper_trades WHERE account_id='acct1'")
            fired = db.fetchall(
                "SELECT schedule_key FROM paper_fired_schedules"
                " WHERE account_id='acct1' AND trade_date='2026-12-15'")
        self.assertEqual(len(trades), 1)
        self.assertAlmostEqual(trades[0]["price"], 12.34, places=2)
        self.assertEqual(len(fired), 1)
```

对齐前提（`test_tick_mode_full_day` 的 equity==240 与快照轮询计数依赖，执行期勿改 FakeClock 起点/interval）：9:10:00 起 → 盘前 60s 分片整分对齐 9:15:00 → 窗口外分片睡到整分边界 → 撮合 tick 恰在 :00/:05/...，每撮合分钟首 tick 落库一次。

- [ ] **Step 2: 跑测试确认失败**

Run: `cd backtest && .venv/bin/python -m unittest discover -s tests -p "test_paper_runner.py" -v`
Expected: 17 tests——4 个 tick 用例 FAIL（tick 账户误走 `_run_loop` 分钟路径：`_process_tick` 不存在 → AttributeError；full_day 路径零成交 + provider.calls==0）+ 13 PASS

- [ ] **Step 3: 实装（runner.py）**

3a. `__init__` 加 3 属性（锚点：T7 的 `self._replay_mode = False` 行之后）：

```python
        self._last_handle_minute = None      # tick：jq handle_data 每分钟门
        self._last_handle_bar_dt = None      # tick：rqalpha handle_bar 节流基线
        self._last_persist_minute = None     # tick：落库每分钟门
```

3b. `_run_loop` tick 分支（锚点：`self._enter_pre(start_dt)` 行之后插入）：

```python
        self._enter_pre(start_dt)
        if self.mode == "tick":
            return self._tick_loop()
        while True:
```

3c. 新增 `_tick_loop` / `_process_tick` / `_synthetic_bars`（锚点：`_settle` 方法之前）：

```python
    # ---- tick 模式时间线（快照轮询驱动）----

    def _tick_loop(self) -> dict:
        """tick 主循环：撮合窗口内每 snapshot_interval 一次 _process_tick；
        窗口外 60s 分片睡到边界（停止请求感知一致、整分对齐）。"""
        interval = self.snapshot_interval
        while True:
            if self._check_stop():
                return self._finish(RUNNER_STOPPED, "收到停止请求")
            now = self.clock.now()
            mh, mm = MORNING_START
            eh, em = MORNING_END
            ah, am = AFTERNOON_START
            fh, fm = MATCH_END
            base = now.replace(second=0, microsecond=0)
            morning_start = base.replace(hour=mh, minute=mm)
            morning_end = base.replace(hour=eh, minute=em)
            afternoon_start = base.replace(hour=ah, minute=am)
            match_end = base.replace(hour=fh, minute=fm)
            if now >= match_end:
                self._settle()
                self._after_trading_end()
                return self._finish(RUNNER_EXITED)
            in_window = (morning_start <= now < morning_end) or \
                (afternoon_start <= now < match_end)
            if not in_window:
                candidates = [b for b in (morning_start, afternoon_start,
                                          match_end) if b > now]
                target = min(candidates) if candidates else match_end
                wait = (target - self.clock.now()).total_seconds()
                self.clock.sleep(min(_LUNCH_SLEEP_CHUNK, max(1, wait)))
                continue
            minute = now.replace(second=0, microsecond=0)
            if self._last_minute is None and self.driver == "jq":
                self._preload_missed(minute)
            try:
                self._process_tick(now, minute)
            except (ClockExhausted, RunnerPause):
                raise
            except Exception:  # noqa: BLE001 — 取数/落库层异常兜底
                self._on_error(minute, Exception("tick processing failed"))
            self.clock.sleep(interval)

    def _process_tick(self, now: datetime, minute: datetime):
        """单 tick：快照轮询 → 合成 bar → 估值价 → （节流）驱动 → 每分钟落库。

        落库门 `_last_persist_minute`：每撮合分钟一次（PK=minute_dt），DB
        负载与分钟模式一致；`_last_minute` 同步置位（结算/心跳/预载门复用）。
        """
        minute_str = minute.strftime("%Y-%m-%d %H:%M:%S")
        self.current_minute_dt = minute
        self.session.set_current_minute(minute_str)
        self._refresh_snapshots()
        self._synthetic_bars(minute_str)
        self._update_prices()
        try:
            if self.driver == "jq":
                self._dispatch_jq(minute)      # 注册时刻派发（T5 幂等守卫）
                if self._last_handle_minute != minute:
                    self._last_handle_minute = minute
                    self.runtime.run_minute(now, self.session.bar_dict)
            else:
                throttle = int(self._cfg("PAPER_TICK_HANDLE_BAR_INTERVAL_SEC",
                                         60))
                if self._last_handle_bar_dt is None or \
                        (now - self._last_handle_bar_dt).total_seconds() \
                        >= throttle:
                    self._last_handle_bar_dt = now
                    handle_bar = getattr(self._rq_module, "handle_bar", None)
                    if callable(handle_bar):
                        from app.paper.rqalpha_shim import _SHIM_LOCK
                        with _SHIM_LOCK:
                            handle_bar(self.session.context,
                                       self.session.bar_dict)
            self.consecutive_errors = 0
        except Exception as exc:  # noqa: BLE001 — 策略错误隔离（spec §6.5）
            self._on_error(minute, exc)
        finally:
            self._last_minute = minute
            if self._last_persist_minute != minute:
                self._last_persist_minute = minute
                self._persist_minute(minute_str)

    def _synthetic_bars(self, minute_str: str):
        """tick bar_dict 数据源：快照合成单根「分钟 bar」（OHLC=最新价）。

        IntradayBarDict/BarShim/_JQBar 链零改动；high/low 非真实日内极值
        （已知局限，Self-Review 现场确认清单登记）。stale/无价标的不注入。
        """
        for obid, snap in list(self._latest_snapshots.items()):
            if snap.get("stale"):
                continue
            try:
                price = float(snap.get("last_price"))
            except (TypeError, ValueError):
                continue
            if price <= 0:
                continue
            self.session._minute_bars[str(obid)] = [{
                "datetime": minute_str, "open": price, "high": price,
                "low": price, "close": price,
                "volume": snap.get("volume") or 0.0,
                "amount": snap.get("amount") or 0.0,
            }]
```

3d. `_resolve_price` tick 分支替换（锚点：`snap = self._latest_snapshots.get(str(obid))` 起）：

```python
        snap = self._latest_snapshots.get(str(obid))
        if snap is None:
            # 平账户/新代码按需单次抓取（与分钟模式按需抓取同款语义）；
            # 结果并入 _latest_snapshots（下轮 _refresh_snapshots 跟踪集
            # 已含该代码——tracked_symbols = 分钟缓存 ∪ 持仓）
            try:
                got = self.snapshot_provider.get_snapshots([str(obid)])
            except Exception as exc:  # noqa: BLE001 — 抓取失败拒撮合
                logger.warning("paper runner %s: on-demand snapshot failed"
                               " %s: %s", self.account_id, obid, exc)
                return None
            self._latest_snapshots.update(got)
            snap = self._latest_snapshots.get(str(obid))
        if not snap:
            return None
        if snap.get("stale"):
            # 决策：快照全链路失败（stale）时拒撮合——宁缺毋错（spec §6.5）。
            # 返回 None 后 _price_or_reject（rqalpha_shim.py:278-285）会记
            # 通用拒单 (obid, reason)，此处只留 WARNING 不重复 append。
            logger.warning("paper runner %s: snapshot stale, "
                           "reject matching %s", self.account_id, obid)
            return None
        return snap.get("last_price")
```

3e. `_refresh_snapshots` 平账户保留（锚点：`if not codes:` 分支替换）：

```python
        codes = list(self.session.tracked_symbols())
        if not codes:
            return   # 平账户：保留既有快照（按需单标的项目不逐 tick 清空）
```

- [ ] **Step 4: 跑测试确认通过**

Run: `cd backtest && .venv/bin/python -m unittest discover -s tests -p "test_paper_runner.py" -v`
Expected: 17 tests 全 PASS

- [ ] **Step 5: 回归**

Run: `cd backtest && .venv/bin/python -m unittest discover -s tests -p "test_paper_trading.py" -v && .venv/bin/python -m unittest discover -s tests -p "test_paper_unified_strategy.py" -v`
Expected: 全 PASS（daily 路径零触碰；minute 模式行为不变——tick 分支全部在 `mode == "tick"` 路径内）

- [ ] **Step 6: Commit**

```bash
git add backtest/app/paper/runner.py backtest/tests/test_paper_runner.py
git -c user.name=bloom8262 -c user.email=bloom8262@users.noreply.github.com commit -m "feat(paper): tick 模式盘中时间线（快照轮询驱动/handle_bar 60s 节流/合成分钟 bar/stale 拒撮合/按需快照）

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 9: 崩溃恢复（分钟干跑重放 / tick 状态恢复）

**Files:**
- Modify: `backtest/app/paper/runner.py`（`__init__` 加 `_pre_done`、`run()` 挂 `_replay`、`_enter_pre` 幂等守卫、`_replay`/`_replay_needed` 新增、`_process_minute(replay=)`、`_refresh_minute_bars(replay=)`、`_resolve_price` 重放缓存分支）
- Test: `backtest/tests/test_paper_runner.py`（JQ_REPLAY_STRATEGY + 3 用例）

**设计（决策 5 + spec §6 崩溃恢复）：**
- **触发判据**：`paper_intraday_equity` 存在当日行（崩溃前已落库盘中净值）→ 需要恢复。新的一天/首启无当日行 → 不重放。supervisor 心跳超时 respawn 的新进程天然命中此判据（T10）。
- **分钟模式**：`window_start(09:15) → now-1m` 逐分钟干跑重放。数据源 `paper_minute_cache`（T2 `load_cached`，**零网络**）。语义四层：
  1. `broker.dry_run=True`（T4b）：校验/拒单路径照常、返回合成 PaperTrade，cash/positions **零变更**——broker 状态以 DB 为准（setup 已从 `paper_positions`/`paper_accounts.cash` 恢复）；重放只重建**策略内存态**（g/context/模块级变量）；
  2. `_persist_minute` 跳过（replay 参数）——DB 保留崩溃前记录即一致基线；
  3. fired 集合防重发：已派发分钟整分钟跳过（T7 分钟级调和），未-fire 分钟干跑派发（**不写 DB**——库内只留真实 live 记录，`_replay_mode` 门）；
  4. 盘前钩子先走且幂等：`_enter_pre` 加 `_pre_done` 守卫，重放与 live 共享一次 initialize/before_trading_start。
- **tick 模式**：无分钟缓存源 → 仅状态恢复 + 重新 init + WARNING（决策 5，不重放）。

- [ ] **Step 1: 写失败测试（test_paper_runner.py）**

1a. 模块级新增策略（紧跟 `JQ_TWICE_STRATEGY` 之后）：

```python
JQ_REPLAY_STRATEGY = """
from jqdata import *

FIRED = []


def initialize(context):
    context.stock = '600519.XSHG'
    run_daily(buy, time='9:31')
    run_daily(probe, time='9:45')


def buy(context):
    FIRED.append('buy')
    order(context.stock, 100)


def probe(context):
    FIRED.append('probe')
"""
```

1b. `RunnerTestCase` 内新增 3 用例（追加在 T8 用例之后）：

```python
    # ---- T9：崩溃恢复 ----

    def test_replay_needed_flag(self):
        self._make_account()
        clock = FakeClock(datetime(2026, 12, 15, 9, 10, 0),
                          datetime(2026, 12, 15, 15, 5, 0))
        rn = self._runner(clock)
        rn.setup()
        self.assertFalse(rn._replay_needed())     # 无当日净值行 → 不重放
        from app.paper.db import paper_transaction
        with paper_transaction() as db:
            db.replace_into(
                "paper_intraday_equity",
                ["account_id", "trade_date", "minute_dt", "total_value",
                 "cash", "market_value"],
                ("acct1", "2026-12-15", "2026-12-15 09:31:00",
                 100000.0, 100000.0, 0.0))
        self.assertTrue(rn._replay_needed())

    def test_minute_replay_dry_run(self):
        # 崩溃恢复：当日净值行存在 → 9:15→now-1m 干跑重放。
        # 预置 fired（9:31 buy 崩溃前已 live 派发）→ 重放整分钟跳过不重发；
        # 9:45 probe 未-fire → 重放干跑派发（策略内存态重建、不写库、零成交）
        self._make_account()
        from app.paper.db import paper_transaction
        now_iso = datetime.now().isoformat(timespec="seconds")
        with paper_transaction() as db:
            db.execute(
                "INSERT INTO paper_fired_schedules"
                " (account_id, trade_date, schedule_key, fired_at)"
                " VALUES (?,?,?,?)",
                ("acct1", "2026-12-15", "run_daily(buy, '9:31')", now_iso))
            db.replace_into(
                "paper_intraday_equity",
                ["account_id", "trade_date", "minute_dt", "total_value",
                 "cash", "market_value"],
                ("acct1", "2026-12-15", "2026-12-15 09:31:00",
                 100000.0, 100000.0, 0.0))
        clock = FakeClock(datetime(2026, 12, 15, 9, 50, 0),
                          datetime(2026, 12, 15, 15, 5, 0))
        rn = self._runner(clock, code=JQ_REPLAY_STRATEGY, engine="jq")
        summary = rn.run()
        self.assertEqual(summary["status"], "exited")
        # 重放重建策略内存态：9:45 probe 干跑派发；9:31 buy 未重发
        self.assertEqual(rn.runtime._ns["FIRED"], ["probe"])
        with paper_transaction() as db:
            trades = db.fetchall(
                "SELECT * FROM paper_trades WHERE account_id='acct1'")
            positions = db.fetchall(
                "SELECT * FROM paper_positions WHERE account_id='acct1'")
            fired = db.fetchall(
                "SELECT schedule_key FROM paper_fired_schedules"
                " WHERE account_id='acct1' AND trade_date='2026-12-15'")
        self.assertEqual(trades, [])              # 干跑零成交零写库
        self.assertEqual(positions, [])
        self.assertEqual(len(fired), 1)           # 重放不写 fired（库内只留 live 记录）

    def test_tick_no_replay_warns(self):
        # 决策 5：tick 模式不重放——仅状态恢复 + 重新 init + WARNING
        self._make_account(execution_mode="tick", snapshot_interval_sec=5)
        from app.paper.db import paper_transaction
        with paper_transaction() as db:
            db.replace_into(
                "paper_intraday_equity",
                ["account_id", "trade_date", "minute_dt", "total_value",
                 "cash", "market_value"],
                ("acct1", "2026-12-15", "2026-12-15 09:30:00",
                 100000.0, 100000.0, 0.0))
        clock = FakeClock(datetime(2026, 12, 15, 9, 50, 0),
                          datetime(2026, 12, 15, 15, 5, 0))
        from app.paper import runner as runner_mod
        with mock.patch.object(runner_mod.logger, "warning") as warn:
            rn, _ = self._tick_runner(clock)
            summary = rn.run()
        self.assertEqual(summary["status"], "exited")
        joined = " ".join(str(c) for c in warn.call_args_list)
        self.assertIn("tick", joined)
        self.assertIn("重放", joined)
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd backtest && .venv/bin/python -m unittest discover -s tests -p "test_paper_runner.py" -v`
Expected: 20 tests——3 个 T9 用例 FAIL（test_replay_needed_flag：`AttributeError: 'IntradayRunner' object has no attribute '_replay_needed'`；test_minute_replay_dry_run：无重放 → probe@9:45 被 missed 调和跳过不派发，`FIRED == ['probe']` 断言失败；test_tick_no_replay_warns：无告警调用，断言失败）+ 17 PASS

- [ ] **Step 3: 实装（runner.py 六处改动）**

3a. `__init__` 加守卫标志（锚点：T8 的 `self._last_persist_minute = None` 行之后）：

```python
        self._pre_done = False          # 盘前钩子幂等（重放与 live 共享一次）
```

3b. `run()` 挂重放（锚点：`self._start_heartbeat()` 之后）：

```python
    def run(self) -> dict:
        self.setup()
        self._start_heartbeat()
        try:
            self._replay()              # 崩溃恢复（T9，决策 5）
            return self._run_loop()
```

3c. `_enter_pre` 幂等守卫（整方法替换，T6 版本 → 下述版本；守卫首行 + `_pre_done` 置位，钩子调用体/错误处理不变）：

```python
    def _enter_pre(self, start_dt: datetime):
        """09:15 observe-only：jq=run_before_trading_start；rqalpha=init。

        幂等（_pre_done）：重放路径已先行调用时，live 循环跳过——
        initialize/before_trading_start 当日只跑一次（聚宽/rqalpha 语义）。
        """
        if self._pre_done:
            return
        try:
            if self.driver == "jq":
                self.runtime.run_before_trading_start(start_dt)
            else:
                init_fn = getattr(self._rq_module, "init", None)
                if callable(init_fn):
                    from app.paper.rqalpha_shim import _SHIM_LOCK
                    with _SHIM_LOCK:
                        init_fn(self.session.context)
            self._beat_once()
            self._pre_done = True
        except Exception as exc:  # noqa: BLE001 — 盘前钩子错误同样熔断计数
            self.consecutive_errors += 1
            logger.exception("paper runner pre-open hook failed: account=%s",
                             self.account_id)
            if self.consecutive_errors >= int(
                    self._error_limit
                    or self._cfg("PAPER_CONSECUTIVE_ERROR_LIMIT", 20)):
                raise RunnerPause(f"盘前钩子连续错误: {exc}")
```

3d. 新增 `_replay_needed` / `_replay`（锚点：`_settle` 方法之前）：

```python
    # ---- 崩溃恢复（T9）----

    def _replay_needed(self) -> bool:
        """当日已有盘中净值行 → 本进程是崩溃/停止后的恢复启动。"""
        with self._tx() as db:
            row = db.fetchone(
                "SELECT COUNT(*) AS n FROM paper_intraday_equity"
                " WHERE account_id = ? AND trade_date = ?",
                (self.account_id, self.trade_date))
        return bool(row and int(row["n"]) > 0)

    def _replay(self):
        """干跑重放（决策 5）：分钟模式 window_start → now-1m；tick 仅告警。

        数据源 paper_minute_cache（load_cached，零网络）；broker.dry_run
        抑制成交但保留校验/拒单/合成返回；不写 DB（fired/净值/持仓——
        崩溃前记录即一致基线）；fired 集合防重发（T7 分钟级调和语义）。
        """
        now = self.clock.now().replace(second=0, microsecond=0)
        if not self._replay_needed():
            return
        if self.mode != "minute":
            logger.warning(
                "paper runner %s: tick 模式不支持分钟重放，仅状态恢复"
                " + 重新 init（决策 5）", self.account_id)
            return
        ws_h, ws_m = self.window_start
        start = now.replace(hour=ws_h, minute=ws_m)
        logger.warning("paper runner %s: 检测到当日盘中状态，干跑重放 %s → %s",
                       self.account_id, start, now)
        self._replay_mode = True
        self.broker.dry_run = True
        try:
            self._enter_pre(start)       # 盘前钩子（幂等，live 循环跳过）
            morning_lo = MORNING_START[0] * 60 + MORNING_START[1]
            morning_hi = MORNING_END[0] * 60 + MORNING_END[1]
            afternoon_lo = AFTERNOON_START[0] * 60 + AFTERNOON_START[1]
            match_hi = MATCH_END[0] * 60 + MATCH_END[1]
            m = start
            while m < now:
                hod = m.hour * 60 + m.minute
                in_window = (morning_lo <= hod < morning_hi) or \
                    (afternoon_lo <= hod < match_hi)
                if in_window:
                    try:
                        self._process_minute(m, replay=True)
                    except (ClockExhausted, RunnerPause):
                        raise
                    except Exception:  # noqa: BLE001 — 重放层异常兜底
                        self._on_error(m, Exception("replay minute failed"))
                m += timedelta(minutes=1)
        finally:
            self.broker.dry_run = False
            self._replay_mode = False
```

3e. `_process_minute` / `_refresh_minute_bars` 加 replay 参数：

```python
    def _process_minute(self, minute_dt: datetime, replay: bool = False):
        """单分钟处理：取数 → 估值价 → 驱动策略 → 单事务落库。

        策略异常不杀 runner（计错误数，熔断见 _on_error）；落库无条件执行
        （崩溃一致性：库内状态永远 ≥ 已成功处理的 bar 序列）。
        replay=True（T9 重放）：缓存取数（零网络）、跳过落库。
        """
        minute_str = minute_dt.strftime("%Y-%m-%d %H:%M:%S")
        self.current_minute_dt = minute_dt
        self.session.set_current_minute(minute_str)
        if self.mode == "minute":
            self._refresh_minute_bars(minute_str, replay=replay)
        else:
            self._refresh_snapshots()
        self._update_prices()
        try:
            self._drive_strategy(minute_dt)
            self.consecutive_errors = 0
        except Exception as exc:  # noqa: BLE001 — 策略错误隔离（spec §6.5）
            self._on_error(minute_dt, exc)
        finally:
            self._last_minute = minute_dt
            if not replay:
                self._persist_minute(minute_str)

    def _refresh_minute_bars(self, minute_str: str, *,
                             replay: bool = False):
        for obid in list(self.session.tracked_symbols()):
            if replay:
                # 重放零网络：仅缓存切片（至重放分钟）
                try:
                    bars = self.minute_provider.load_cached(
                        self.trade_date, f"{self.trade_date} 00:00:00",
                        minute_str, order_book_id=obid)
                except Exception as exc:  # noqa: BLE001
                    logger.warning("replay cache read failed %s: %s",
                                   obid, exc)
                    continue
            else:
                try:
                    bars = self.minute_provider.get_bars(obid)
                except Exception as exc:  # noqa: BLE001 — 单标的失败不致命
                    logger.warning("minute bars refresh failed %s: %s",
                                   obid, exc)
                    continue
            if bars:
                self.session.set_minute_history(obid, bars)
        if not replay and self.minute_provider is not None:
            self.minute_provider.purge(
                int(self._cfg("PAPER_MINUTE_RETENTION_DAYS", 5)))
```

3f. `_resolve_price` 分钟分支插入重放缓存回退（锚点：`if price is not None: return price` 之后、网络 `get_bars` try 之前）：

```python
            if self._replay_mode:
                # 重放零网络：仅缓存切片；未命中 → 拒撮合（重放尽力而为）
                try:
                    bars = self.minute_provider.load_cached(
                        self.trade_date, f"{self.trade_date} 00:00:00",
                        self.session.current_minute
                        or f"{self.trade_date} 23:59:59",
                        order_book_id=str(obid))
                except Exception:  # noqa: BLE001
                    bars = []
                if not bars:
                    return None
                self.session.set_minute_history(str(obid), bars)
                return self.session.latest_minute_close(obid)
```

- [ ] **Step 4: 跑测试确认通过**

Run: `cd backtest && .venv/bin/python -m unittest discover -s tests -p "test_paper_runner.py" -v`
Expected: 20 tests 全 PASS

- [ ] **Step 5: Commit**

```bash
git add backtest/app/paper/runner.py backtest/tests/test_paper_runner.py
git -c user.name=bloom8262 -c user.email=bloom8262@users.noreply.github.com commit -m "feat(paper): 崩溃恢复——分钟模式干跑重放（dry_run/零网络/不写库/fired 防重发）+ tick 仅状态恢复

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 10: supervisor（flock 单实例 + 拉起/respawn/兜底清理）+ daily 引擎过滤 + 启动接线

**Files:**
- Create: `backtest/app/paper/supervisor.py`
- Modify: `backtest/app/paper/engine.py`（`run_daily_for_all_accounts` 查询加 `execution_mode='daily'` 过滤——实码锚点 engine.py:434-436）
- Modify: `backtest/app/__init__.py`（`init_paper_scheduler()` 调用之后挂 `init_intraday_supervisor()`——实码锚点 app/__init__.py:71-72）
- Test: `backtest/tests/test_paper_supervisor.py`

**已核实锚点**：catchup flock 模式（app/__init__.py:84-119：`paper_path.parent / "paper_catchup.lock"` + `fcntl.flock(LOCK_EX|LOCK_NB)` + OSError 即跳过）；后台线程 db config 序列化模式（market_data/scheduler.py:120-190：`init_paper_scheduler` 存 `DatabaseConfig.from_flask_config('paper').to_dict()` + `_paper_app._get_current_object()`，APScheduler 回调无 Flask 上下文）；`get_paper_db_path()` 纯环境变量解析（db.py:200-212，无 Flask 依赖——锁/日志路径可直接算）；`DatabaseConfig.from_flask_config/to_dict`（database.py:30/75）；engine 查询原文（engine.py:434-436）；`paper_runners` 表 T1 已建。

**生命周期语义（spec §6 窗口）**：
- 拉起窗口 09:10–15:00（runner 自会在 09:15 进 observe-only）；`exited`（当日正常收尾）/`stopped`（人工停止）当天不respawn；确定性 `error`（消息非「心跳超时」）当天 hold 不自动 respawn（防崩溃循环）。
- 心跳存活（≤ PAPER_RUNNER_HEARTBEAT_TIMEOUT=90s）→ 不动作；超时 → SIGKILL 旧 pid → 标记后 respawn（T9 重放恢复状态）。
- 15:30 仍 running/starting → 标记 `stopping`（runner ≤60s 内优雅退出）；15:45 仍活着（含 stopping）→ SIGKILL 兜底 + `error`。
- 非交易日：不拉起；昨日残留 running/stopping 行清理为 stopped（pid 尽力 kill）。交易日探测失败 → 保守跳过（宁可不拉不误拉）。
- `PAPER_INTRADAY_ENABLED=False` → tick 直接跳过（总开关）。

- [ ] **Step 1: 写失败测试**

`backtest/tests/test_paper_supervisor.py`（完整）：

```python
# -*- coding: utf-8 -*-
"""supervisor：拉起窗口 / 心跳 respawn / 收盘兜底 / flock / 交易日 /
daily 引擎 execution_mode 过滤。全部离线（spawner/kill/日历注入）。"""
import fcntl
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

from flask import Flask

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

REF = datetime(2026, 12, 15, 10, 0, 0)     # 固定参考时刻（心跳基线一致）


class SupervisorTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self._old_env = {k: os.environ.get(k) for k in
                         ("BACKTEST_BASE_DIR", "BACKTEST_PAPER_DB_PATH")}
        os.environ["BACKTEST_BASE_DIR"] = str(self.base)
        os.environ["BACKTEST_PAPER_DB_PATH"] = str(self.base / "paper.sqlite3")
        app = Flask(__name__)
        app.config.update(DB_TYPE="sqlite",
                          BACKTEST_BASE_DIR=str(self.base),
                          BACKTEST_PAPER_DB_PATH=str(self.base / "paper.sqlite3"),
                          TESTING=True)
        self.app_ctx = app.app_context()
        self.app_ctx.push()
        from app.database import DatabaseConfig, get_db_connection
        from app.paper.db import init_paper_database
        with get_db_connection("paper") as db:
            init_paper_database(db)
        self.config_dict = DatabaseConfig.from_flask_config("paper").to_dict()
        import app.paper.supervisor as supervisor
        self.sup = supervisor
        self._saved = (supervisor._supervisor_db_config_dict,
                       supervisor._supervisor_lock_path)
        supervisor._supervisor_db_config_dict = self.config_dict
        supervisor._supervisor_lock_path = self.base / "paper_intraday.lock"
        self.spawned = []
        self.killed = []

    def tearDown(self):
        (self.sup._supervisor_db_config_dict,
         self.sup._supervisor_lock_path) = self._saved
        self.app_ctx.pop()
        for k, v in self._old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self.tmp.cleanup()

    # ---- 注入替身 ----

    def spawner(self, acct):
        self.spawned.append(acct["id"])
        return 4242

    def killer(self, pid):
        self.killed.append(pid)

    def tick(self, now=None, trading_day=True):
        now = now or REF
        with mock.patch.object(self.sup, "_is_trading_day",
                               return_value=trading_day), \
             mock.patch.object(self.sup.os, "kill", side_effect=self.killer):
            return self.sup.intraday_supervisor_tick(now=now,
                                                     spawner=self.spawner)

    # ---- 数据准备 ----

    def _account(self, acct_id="acct1", mode="minute", status="running"):
        from app.paper.db import paper_transaction
        now = datetime.now().isoformat(timespec="seconds")
        with paper_transaction() as db:
            db.replace_into(
                "paper_accounts",
                ["id", "name", "strategy_id", "initial_capital", "cash",
                 "start_date", "price_mode", "benchmark", "execution_mode",
                 "minute_interval", "status", "created_at", "updated_at"],
                (acct_id, "测试", "s1", 100000.0, 100000.0, "2026-12-15",
                 "close", "000300.XSHG", mode, 1, status, now, now))

    def _runner_row(self, acct_id="acct1", status="running", pid=None,
                    heartbeat=None, message=None):
        from app.paper.db import paper_transaction
        iso = (heartbeat or REF).isoformat(timespec="seconds")
        with paper_transaction() as db:
            db.replace_into(
                "paper_runners",
                ["account_id", "trade_date", "pid", "status", "started_at",
                 "last_heartbeat", "next_fire_at", "message"],
                (acct_id, "2026-12-15", pid, status, iso, iso, None,
                 message))

    def _row(self, acct_id="acct1"):
        from app.paper.db import paper_transaction
        with paper_transaction() as db:
            return db.fetchone(
                "SELECT * FROM paper_runners WHERE account_id = ?",
                (acct_id,))

    # ---- 用例 ----

    def test_spawn_in_launch_window(self):
        self._account()
        result = self.tick()
        self.assertEqual(self.spawned, ["acct1"])
        row = self._row()
        self.assertEqual(row["status"], "starting")
        self.assertEqual(row["pid"], 4242)
        self.assertIn("results", result)

    def test_no_spawn_outside_window(self):
        self._account()
        self.tick(now=datetime(2026, 12, 15, 15, 10, 0))
        self.assertEqual(self.spawned, [])       # 15:00 后不拉新 runner

    def test_exited_and_deterministic_error_held(self):
        self._account()
        self._runner_row(status="exited")
        self.tick()
        self.assertEqual(self.spawned, [])       # 当日正常收尾不重拉
        self._runner_row(status="error", message="策略不存在: s1")
        self.tick()
        self.assertEqual(self.spawned, [])       # 确定性错误 hold（防崩溃循环）

    def test_heartbeat_timeout_respawn(self):
        self._account()
        stale = REF - timedelta(seconds=120)
        self._runner_row(status="running", pid=4321, heartbeat=stale)
        self.tick()
        self.assertEqual(self.killed, [4321])    # 旧进程 SIGKILL
        self.assertEqual(self.spawned, ["acct1"])
        self.assertEqual(self._row()["status"], "starting")

    def test_heartbeat_error_row_respawned(self):
        # 心跳超时标记的 error 行（消息含「心跳超时」）→ 允许 respawn
        self._account()
        stale = REF - timedelta(seconds=120)
        self._runner_row(status="error", pid=4321, heartbeat=stale,
                         message="心跳超时（90s），待 respawn")
        self.tick()
        self.assertEqual(self.spawned, ["acct1"])

    def test_alive_heartbeat_no_action(self):
        self._account()
        self._runner_row(status="running", pid=4321, heartbeat=REF)
        self.tick()
        self.assertEqual(self.spawned, [])
        self.assertEqual(self.killed, [])

    def test_graceful_stop_then_force_kill(self):
        self._account()
        self._runner_row(status="running", pid=4321, heartbeat=REF)
        self.tick(now=datetime(2026, 12, 15, 15, 35, 0))
        self.assertEqual(self._row()["status"], "stopping")   # 15:30 优雅退出
        self.assertEqual(self.killed, [])
        self.assertEqual(self.spawned, [])
        self.tick(now=datetime(2026, 12, 15, 15, 50, 0))
        self.assertEqual(self.killed, [4321])                 # 15:45 SIGKILL
        self.assertEqual(self._row()["status"], "error")

    def test_stopping_with_stale_heartbeat_killed(self):
        # 停止请求已下但进程无响应（心跳超时）→ SIGKILL + stopped
        self._account()
        stale = REF - timedelta(seconds=120)
        self._runner_row(status="stopping", pid=4321, heartbeat=stale)
        self.tick()
        self.assertEqual(self.killed, [4321])
        self.assertEqual(self._row()["status"], "stopped")
        self.assertEqual(self.spawned, [])

    def test_paused_account_not_listed(self):
        self._account(status="paused")
        self.tick()
        self.assertEqual(self.spawned, [])

    def test_non_trading_day_skips(self):
        self._account()
        result = self.tick(trading_day=False)
        self.assertEqual(result["skipped"], "not-trading-day")
        self.assertEqual(self.spawned, [])

    def test_disabled_skips(self):
        self._account()
        with mock.patch.object(self.sup, "_cfg",
                               side_effect=lambda name, default:
                                   False if name == "PAPER_INTRADAY_ENABLED"
                                   else default):
            result = self.sup.intraday_supervisor_tick(
                now=REF, spawner=self.spawner)
        self.assertEqual(result["skipped"], "disabled")
        self.assertEqual(self.spawned, [])

    def test_flock_single_instance(self):
        # gunicorn workers=2：另一进程持锁 → 本进程 tick 跳过（flock 语义）
        self._account()
        handle = open(self.base / "paper_intraday.lock", "a+")
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            result = self.tick()
            self.assertEqual(result["skipped"], "lock-busy")
            self.assertEqual(self.spawned, [])
        finally:
            handle.close()

    def test_run_daily_filter_excludes_intraday(self):
        # daily 引擎只跑 execution_mode='daily'（engine.py:434-436 过滤）
        self._account("acct_minute", mode="minute")
        self._account("acct_daily", mode="daily")
        from app.paper.engine import run_daily_for_all_accounts
        results = run_daily_for_all_accounts(self.config_dict, source="test")
        ids = {r["account_id"] for r in results}
        self.assertNotIn("acct_minute", ids)
        # daily 账户仍走 daily 引擎（策略 s1 不存在 → failed，零网络）
        self.assertIn("acct_daily", ids)


if __name__ == "__main__":
    unittest.main()
```

注：`test_run_daily_filter_excludes_intraday` 中 `acct_daily` 的 failed 记录证明它进了 daily 路径；`test_heartbeat_error_row_respawned` 与 `test_exited_and_deterministic_error_held` 共同钉死「心跳超时 error 可 respawn / 确定性 error hold」的区分。

- [ ] **Step 2: 跑测试确认失败**

Run: `cd backtest && .venv/bin/python -m unittest discover -s tests -p "test_paper_supervisor.py" -v`
Expected: `ModuleNotFoundError: No module named 'app.paper.supervisor'`（13 tests 收集失败）

- [ ] **Step 3: 实现 supervisor.py（完整）**

```python
# -*- coding: utf-8 -*-
"""盘中 supervisor（计划 B §6）：APScheduler interval job + flock 单实例。

- gunicorn workers=2 无 preload → 两进程调度器都会触发；flock 保证只有一个
  真正执行（startup catchup 同款，app/__init__.py:84-119）。
- APScheduler 回调无 Flask 上下文 → db config 在 init（Flask 上下文内）
  序列化（market_data/scheduler.py:120-190 同款模式）。
- 生命周期：拉起窗口 09:10–15:00；心跳超时（90s）→ SIGKILL + respawn
  （runner T9 干跑重放恢复状态）；15:30 仍 running → 标记 stopping；
  15:45 仍活着 → SIGKILL 兜底（spec §6 窗口语义）。
- 可测性：tick(now=, spawner=) 注入；_is_trading_day 可 patch；kill 走
  os.kill（测试 patch）。
"""
from __future__ import annotations

import fcntl
import json
import logging
import os
import signal
import subprocess
import sys
import threading
from datetime import datetime, timedelta
from pathlib import Path

logger = logging.getLogger(__name__)

LAUNCH_WINDOW_OPEN = (9, 10)      # 拉起窗口起点（runner 09:15 自进 observe-only）
LAUNCH_WINDOW_CLOSE = (15, 0)     # 此后不拉新 runner
GRACEFUL_STOP_AT = (15, 30)       # 仍 running/starting → 标记 stopping
FORCE_KILL_AT = (15, 45)          # 仍活着（含 stopping）→ SIGKILL 兜底
CALENDAR_BENCHMARK = "000300.XSHG"   # 交易日探测用指数（与账户 benchmark 无关）

_supervisor_db_config_dict: dict | None = None
_supervisor_app = None
_supervisor_lock_path: Path | None = None


def _cfg(name, default):
    from app.config import CONFIG, CONFIG_ENV
    cfg = CONFIG[CONFIG_ENV]            # CONFIG 是 dict，非属性袋
    value = getattr(cfg, name, default)
    return default if value is None else value


def _tx():
    from app.paper.db import paper_transaction
    return paper_transaction(db_config_dict=_supervisor_db_config_dict)


def _hhmm(minutes_tuple) -> int:
    return int(minutes_tuple[0]) * 60 + int(minutes_tuple[1])


def _parse_iso(value):
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value))
    except ValueError:
        return None


def _is_trading_day(now: datetime) -> bool:
    """交易日探测：DailyBarProvider 日历（固定指数基准）。

    探测失败 → False（保守：宁可不拉，不误拉——非交易日拉起 runner 会
    因行情抓取失败连错熔断）。**先读后改**：核对 data_provider.py:337
    get_trade_dates 是否带本地缓存；若 60s 每拍直连网络，则在本模块加
    300s TTL 模块级缓存（按 (date) 键）。
    """
    try:
        from app.paper.data_provider import DailyBarProvider
        provider = DailyBarProvider(_supervisor_db_config_dict)
        # 实码契约：get_trade_dates(benchmark, start: date, end: date)
        # （data_provider.py:337；engine.py:169 传 date 对象）——非 ISO 字符串
        day = now.date()
        dates = provider.get_trade_dates(CALENDAR_BENCHMARK, day, day)
        return bool(dates)
    except Exception as exc:  # noqa: BLE001
        logger.warning("trading-day probe failed: %s", exc)
        return False


def _kill_pid(pid):
    """SIGKILL 幂等清理（已死/无权限/非法 pid 均静默）。"""
    if not pid:
        return
    try:
        os.kill(int(pid), signal.SIGKILL)
    except (ProcessLookupError, PermissionError, ValueError, OSError):
        pass


def _set_status(account_id: str, status: str, message: str | None = None,
                pid: int | None = None):
    now_iso = datetime.now().isoformat(timespec="seconds")
    with _tx() as db:
        row = db.fetchone(
            "SELECT account_id FROM paper_runners WHERE account_id = ?",
            (account_id,))
        if row is None:
            db.execute(
                """INSERT INTO paper_runners
                   (account_id, trade_date, pid, status, started_at,
                    last_heartbeat, next_fire_at, message)
                   VALUES (?,?,?,?,?,?,?,?)""",
                (account_id, datetime.now().date().isoformat(), pid, status,
                 now_iso, now_iso, None, message))
        else:
            db.execute(
                """UPDATE paper_runners
                   SET status = ?, message = ?, pid = COALESCE(?, pid)
                   WHERE account_id = ?""",
                (status, message, pid, account_id))


def _default_spawn(acct: dict) -> int:
    """subprocess 拉起：python -m app.paper.runner --account <id>。

    cwd = backtest 包根（app 可导入）；env 继承 os.environ（BACKTEST_*
    路径/DB 配置由 runner build_runner_app 从 CONFIG+env 读取——与 web
    进程同源）；stdout/stderr 追加 logs/paper_runner_<id>.log。
    """
    base = Path(__import__("app").__file__).resolve().parents[1]
    from app.paper.db import get_paper_db_path
    log_dir = get_paper_db_path().parent / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / f"paper_runner_{acct['id']}.log"
    env = os.environ.copy()
    if _supervisor_db_config_dict:
        # mariadb（NAS 生产）权威连接参数：runner main() 解析此 env 构造
        # db_config_dict；sqlite 场景透传无害。缺此注入则 mariadb 下 runner
        # 只能拿 from_flask_config 默认值 localhost/root/空密码，必连不上。
        env["PAPER_RUNNER_DB_CONFIG"] = json.dumps(_supervisor_db_config_dict)
    with open(log_path, "a", encoding="utf-8") as log_file:
        log_file.write(f"\n==== spawn {datetime.now().isoformat()} ====\n")
        log_file.flush()
        proc = subprocess.Popen(
            [sys.executable, "-m", "app.paper.runner",
             "--account", str(acct["id"])],
            cwd=str(base), stdout=log_file, stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL, start_new_session=True, env=env)
    logger.info("spawned paper runner account=%s pid=%s log=%s",
                acct["id"], proc.pid, log_path)
    return proc.pid


def _reap_stale_rows(accounts_runners: dict):
    """非交易日清理：昨日残留 running/starting/stopping 行 → stopped。"""
    today = datetime.now().date().isoformat()
    for acct_id, row in accounts_runners.items():
        if not row:
            continue
        if row.get("trade_date") != today and \
                row.get("status") in ("running", "starting", "stopping"):
            _kill_pid(row.get("pid"))
            _set_status(acct_id, "stopped", "非交易日清理残留 runner 行")


def _supervisor_tick_inner(now: datetime, spawner) -> dict:
    timeout = int(_cfg("PAPER_RUNNER_HEARTBEAT_TIMEOUT", 90))
    minute_of_day = now.hour * 60 + now.minute
    launch_open = _hhmm(LAUNCH_WINDOW_OPEN)
    launch_close = _hhmm(LAUNCH_WINDOW_CLOSE)
    graceful_at = _hhmm(GRACEFUL_STOP_AT)
    force_at = _hhmm(FORCE_KILL_AT)

    with _tx() as db:
        accounts = [dict(a) for a in db.fetchall(
            "SELECT * FROM paper_accounts WHERE status = 'running'"
            " AND execution_mode IN ('minute', 'tick') ORDER BY created_at")
            or []]
        runners = {}
        for acct in accounts:
            row = db.fetchone(
                "SELECT * FROM paper_runners WHERE account_id = ?",
                (acct["id"],))
            runners[acct["id"]] = dict(row) if row else None

    if not _is_trading_day(now):
        _reap_stale_rows(runners)
        return {"skipped": "not-trading-day", "accounts": len(accounts)}

    results = []
    for acct in accounts:
        acct_id = acct["id"]
        row = runners.get(acct_id) or {}
        status = row.get("status")
        pid = row.get("pid")

        # 1) 收盘兜底：15:45 仍活着（含 stopping）→ SIGKILL；15:30 → stopping
        if minute_of_day >= force_at and \
                status in ("running", "starting", "stopping"):
            _kill_pid(pid)
            _set_status(acct_id, "error", "收盘兜底清理（15:45 SIGKILL）")
            results.append((acct_id, "force-killed"))
            continue
        if minute_of_day >= graceful_at and status in ("running", "starting"):
            _set_status(acct_id, "stopping", "收盘优雅退出（15:30）")
            results.append((acct_id, "stopping"))
            continue

        # 2) 心跳存活检查（running/starting/stopping 三态）
        if status in ("running", "starting", "stopping"):
            hb = _parse_iso(row.get("last_heartbeat")) \
                or _parse_iso(row.get("started_at"))
            if hb and (now - hb).total_seconds() <= timeout:
                results.append((acct_id,
                                "stopping" if status == "stopping" else "alive"))
                continue
            _kill_pid(pid)
            if status == "stopping":
                # 停止请求已下但进程无响应 → 兑现停止
                _set_status(acct_id, "stopped",
                            "停止请求兑现（进程无响应，SIGKILL）")
                results.append((acct_id, "stopped-killed"))
                continue
            _set_status(acct_id, "error",
                        f"心跳超时（{timeout}s），待 respawn")
            # fall through 到拉起（心跳超时 error 允许 respawn）

        # 3) 拉起/hold 判定
        if status in ("exited", "stopped"):
            results.append((acct_id, status))       # 当日不重拉
            continue
        if status == "error" and "心跳超时" not in (row.get("message") or ""):
            results.append((acct_id, "error-held"))  # 确定性错误 hold（防崩溃循环）
            continue
        if not (launch_open <= minute_of_day < launch_close):
            results.append((acct_id, "outside-launch-window"))
            continue
        try:
            new_pid = spawner(acct)
            _set_status(acct_id, "starting", f"spawned pid={new_pid}",
                        pid=new_pid)
            results.append((acct_id, f"spawned:{new_pid}"))
        except Exception as exc:  # noqa: BLE001 — 单账户拉起失败不影响其它
            logger.exception("spawn failed for %s", acct_id)
            _set_status(acct_id, "error", f"spawn failed: {exc}")
            results.append((acct_id, "spawn-failed"))
    return {"accounts": len(accounts), "results": results}


def intraday_supervisor_tick(now: datetime | None = None,
                             spawner=None) -> dict:
    """supervisor 一拍（APScheduler interval job；测试注入 now/spawner）。"""
    if not _cfg("PAPER_INTRADAY_ENABLED", True):
        return {"skipped": "disabled"}
    if _supervisor_db_config_dict is None:
        logger.error("supervisor db config missing; skipping tick")
        return {"skipped": "no-config"}
    # flock 单实例（gunicorn workers=2 双调度器；catchup 同款模式）
    lock_handle = None
    try:
        lock_path = _supervisor_lock_path
        if lock_path is None:
            from app.paper.db import get_paper_db_path
            lock_path = get_paper_db_path().parent / "paper_intraday.lock"
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        lock_handle = open(lock_path, "a+")
        fcntl.flock(lock_handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except (ImportError, OSError):
        if lock_handle is not None:
            lock_handle.close()
        return {"skipped": "lock-busy"}     # 其他 worker 正在执行
    try:
        return _supervisor_tick_inner(now or datetime.now(),
                                      spawner or _default_spawn)
    except Exception:  # noqa: BLE001 — 调度 job 兜底：异常不传播
        logger.exception("intraday supervisor tick failed")
        return {"error": True}
    finally:
        lock_handle.close()


def init_intraday_supervisor():
    """create_app 时注册 supervisor interval job（需 Flask 上下文）。

    init_paper_scheduler（market_data/scheduler.py:172-190）同款模式：
    db config 序列化 + app 对象引用；interval = PAPER_INTRADAY_SUPERVISOR_INTERVAL。
    """
    global _supervisor_db_config_dict, _supervisor_app, _supervisor_lock_path
    from flask import current_app
    from app.database import DatabaseConfig
    from app.market_data.scheduler import get_scheduler

    _supervisor_db_config_dict = \
        DatabaseConfig.from_flask_config("paper").to_dict()
    try:
        _supervisor_app = current_app._get_current_object()
    except RuntimeError:
        _supervisor_app = None
    from app.paper.db import get_paper_db_path
    paper_path = get_paper_db_path()
    paper_path.parent.mkdir(parents=True, exist_ok=True)
    _supervisor_lock_path = paper_path.parent / "paper_intraday.lock"

    interval = max(10, int(_cfg("PAPER_INTRADAY_SUPERVISOR_INTERVAL", 60)))
    scheduler = get_scheduler()
    try:
        scheduler.remove_job("paper_intraday_supervisor")
    except Exception:  # noqa: BLE001 — 未注册过 job 时 remove 抛错
        pass
    scheduler.add_job(intraday_supervisor_tick, trigger="interval",
                      seconds=interval, id="paper_intraday_supervisor",
                      replace_existing=True)
    logger.info("intraday supervisor scheduled every %ss (enabled=%s)",
                interval, _cfg("PAPER_INTRADAY_ENABLED", True))
```

3e. engine.py 过滤（锚点 engine.py:434-436，单处替换）：

```python
        rows = db.fetchall(
            "SELECT id FROM paper_accounts WHERE status = 'running'"
            " AND execution_mode = 'daily' ORDER BY created_at")
```

（`execution_mode` 列 NOT NULL DEFAULT 'daily'（db.py:43 建表/迁移路径已核实）——存量行全部 'daily'，过滤不可能漏掉旧账户。）

3f. app/__init__.py 接线（锚点：`init_paper_scheduler()` 行之后插入）：

```python
            init_paper_scheduler()
            # ---- 盘中 supervisor（计划 B：minute/tick 账户常驻 runner）----
            # APScheduler interval job + flock 单实例（gunicorn workers=2
            # 双进程调度器都触发，文件锁保证只有一个真正执行）
            try:
                from app.paper.supervisor import init_intraday_supervisor
                init_intraday_supervisor()
            except Exception:
                app.logger.exception("intraday supervisor init failed")
```

- [ ] **Step 4: 跑测试确认通过 + 回归**

Run: `cd backtest && .venv/bin/python -m unittest discover -s tests -p "test_paper_supervisor.py" -v`
Expected: 13 PASS

Run: `cd backtest && .venv/bin/python -m unittest discover -s tests -p "test_paper_trading.py" -v`
Expected: 全 PASS（基线 5 失败不含 test_paper_trading；daily 账户行为不变——过滤只排除 minute/tick 新账户）

- [ ] **Step 5: Commit**

```bash
git add backtest/app/paper/supervisor.py backtest/app/paper/engine.py backtest/app/__init__.py backtest/tests/test_paper_supervisor.py
git -c user.name=bloom8262 -c user.email=bloom8262@users.noreply.github.com commit -m "feat(paper): 盘中 supervisor（flock 单实例/09:10-15:00 拉起/心跳超时 respawn/15:30 优雅/15:45 兜底）+ daily 引擎 execution_mode 过滤 + 启动接线

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 11: 盘中 API + 前端（intraday 查询 / runner 停止 / 解锁执行模式）

**Files:**
- Modify: `backtest/app/paper/service.py`（`get_intraday`/`stop_runner` 新增——锚点 `get_runs` 之后 297 行；`_account_summary` 加 runner 字段——锚点 299-363）
- Modify: `backtest/app/api/paper_api.py`（两条路由——文件尾 187 行 `api_account_runs` 之后追加；现有模式：`_service()`/`_error(status, msg)`/`auth_required`/try-except-500）
- Modify: `frontend/src/api/paper.js`（文件尾追加 `getIntraday`/`stopRunner`）
- Modify: `frontend/src/components/AddPaperModal.vue`（27-31 行解锁 minute/tick option + 条件字段 + 63-66 行 hint 文案）
- Modify: `frontend/src/pages/PaperTrading.vue`（70 行状态徽章旁加模式 chip + 方法/CSS）
- Modify: `frontend/src/pages/PaperAccountDetail.vue`（盘中净值 section + 停止 runner 按钮 + 60s 轮询）
- Test: `backtest/tests/test_paper_intraday_api.py`

**已核实锚点**：`_STATUSES = ("running", "paused")`（service.py:21——账户级无 stopping；停止请求信号走 `paper_runners.status='stopping'`，与 runner `_check_stop`（本计划 T6 实装，读 runners 行 status + 账户 status）契约一致）；`get_runs`（service.py:291-297）与 `_account_summary`（299-363，`with self._tx() as db:` 单事务多查询模式）；paper_api.py 路由模式（15-25 行 blueprint/`_service`/`_error`；167-187 行 equity/runs 路由）；auth 失败 401（app/auth.py:23-24）；API 测试 fixture 模式（test_strategies_api.py:27-66：Flask() + blueprint 注册 + JWT `_auth_headers`，SECRET_KEY="test-secret"，裸 token 头）；`paper_transaction()` 每次自动 `init_paper_database`（db.py:316-327——测试 helper 无需显式建表）；`paper_accounts` 全列 NOT NULL DEFAULT（db.py:25-58——subset replace_into 种子安全）。

- [ ] **Step 1: 写失败测试（test_paper_intraday_api.py，完整）**

```python
# -*- coding: utf-8 -*-
"""盘中 API（计划 B §8）：GET /accounts/<id>/intraday +
POST /accounts/<id>/runner/stop + summary runner 字段。

fixture 对齐 test_strategies_api.py（Flask() + blueprint 注册 + JWT）；
paper 库经 BACKTEST_PAPER_DB_PATH/BACKTEST_BASE_DIR 环境变量隔离（tmp），
绝不写仓库 .local_storage。
"""
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt
from flask import Flask

from app.api.paper_api import bp_paper


class IntradayApiTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self._old_env = {}
        for key, value in (("BACKTEST_BASE_DIR", str(self.base)),
                           ("BACKTEST_PAPER_DB_PATH",
                            str(self.base / "paper.sqlite3"))):
            self._old_env[key] = os.environ.get(key)
            os.environ[key] = value
        app = Flask(__name__)
        app.config.update(DB_TYPE="sqlite",
                          BACKTEST_BASE_DIR=str(self.base),
                          BACKTEST_PAPER_DB_PATH=str(self.base / "paper.sqlite3"),
                          SECRET_KEY="test-secret", TESTING=True)
        app.register_blueprint(bp_paper)
        self.app = app
        self.client = app.test_client()
        from app.database import get_db_connection
        from app.paper.db import init_paper_database
        with self.app.app_context(), get_db_connection("paper") as db:
            init_paper_database(db)

    def tearDown(self):
        for key, value in self._old_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self.tmp.cleanup()

    def _auth_headers(self) -> dict:
        token = jwt.encode(
            {"user_id": 1, "is_admin": True,
             "exp": datetime.now(timezone.utc) + timedelta(hours=1)},
            self.app.config["SECRET_KEY"], algorithm="HS256")
        return {"Authorization": token}

    # ---- 数据准备 ----

    def _account(self, acct_id="acct1", mode="minute", status="running"):
        from app.paper.db import paper_transaction
        now = datetime.now().isoformat(timespec="seconds")
        with paper_transaction() as db:
            db.replace_into(
                "paper_accounts",
                ["id", "name", "strategy_id", "initial_capital", "cash",
                 "start_date", "price_mode", "benchmark", "execution_mode",
                 "minute_interval", "status", "created_at", "updated_at"],
                (acct_id, "测试", "s1", 100000.0, 100000.0, "2026-12-15",
                 "close", "000300.XSHG", mode, 1, status, now, now))

    def _runner_row(self, acct_id="acct1", status="running",
                    heartbeat=None, trade_date="2026-12-15"):
        from app.paper.db import paper_transaction
        iso = (heartbeat or datetime.now()).isoformat(timespec="seconds")
        with paper_transaction() as db:
            db.replace_into(
                "paper_runners",
                ["account_id", "trade_date", "pid", "status", "started_at",
                 "last_heartbeat", "next_fire_at", "message"],
                (acct_id, trade_date, 4242, status, iso, iso, None, None))

    def _point(self, acct_id, minute_dt, total_value):
        from app.paper.db import paper_transaction
        with paper_transaction() as db:
            db.replace_into(
                "paper_intraday_equity",
                ["account_id", "trade_date", "minute_dt", "total_value",
                 "cash", "market_value"],
                (acct_id, "2026-12-15", minute_dt, total_value,
                 total_value, 0.0))

    # ---- 用例 ----

    def test_intraday_shape(self):
        self._account()
        self._runner_row()
        self._point("acct1", "2026-12-15 09:31:00", 100000.0)
        self._point("acct1", "2026-12-15 09:30:00", 100100.0)
        res = self.client.get("/api/paper/accounts/acct1/intraday",
                              headers=self._auth_headers())
        self.assertEqual(res.status_code, 200)
        body = res.get_json()
        self.assertTrue(body["ok"])
        intraday = body["intraday"]
        self.assertEqual(intraday["execution"]["execution_mode"], "minute")
        self.assertEqual(intraday["runner"]["status"], "running")
        self.assertEqual(intraday["runner"]["pid"], 4242)
        # points 按 minute_dt 升序（前端直接作曲线横轴）
        self.assertEqual([p["minute_dt"] for p in intraday["points"]],
                         ["2026-12-15 09:30:00", "2026-12-15 09:31:00"])

    def test_intraday_404(self):
        res = self.client.get("/api/paper/accounts/nope/intraday",
                              headers=self._auth_headers())
        self.assertEqual(res.status_code, 404)
        self.assertFalse(res.get_json()["ok"])

    def test_intraday_daily_account_empty(self):
        # daily 账户：接口可用、points/runner 空（前端按 execution_mode 分流）
        self._account(mode="daily")
        res = self.client.get("/api/paper/accounts/acct1/intraday",
                              headers=self._auth_headers())
        self.assertEqual(res.status_code, 200)
        body = res.get_json()
        self.assertEqual(body["intraday"]["points"], [])
        self.assertIsNone(body["intraday"]["runner"])
        self.assertEqual(body["intraday"]["execution"]["execution_mode"],
                         "daily")

    def test_stop_runner_marks_stopping(self):
        self._account()
        self._runner_row(status="running")
        res = self.client.post("/api/paper/accounts/acct1/runner/stop",
                               headers=self._auth_headers())
        self.assertEqual(res.status_code, 200)
        body = res.get_json()
        self.assertTrue(body["ok"])
        self.assertTrue(body["stoppable"])
        self.assertEqual(body["runner_status"], "stopping")
        # runner _check_stop 契约：runners.status='stopping' → ≤60s 优雅退出
        from app.paper.db import paper_transaction
        with paper_transaction() as db:
            row = db.fetchone(
                "SELECT status FROM paper_runners WHERE account_id='acct1'")
        self.assertEqual(row["status"], "stopping")

    def test_stop_runner_without_row_404(self):
        self._account()
        res = self.client.post("/api/paper/accounts/acct1/runner/stop",
                               headers=self._auth_headers())
        self.assertEqual(res.status_code, 404)
        self.assertFalse(res.get_json()["ok"])

    def test_stop_runner_not_stoppable(self):
        self._account()
        self._runner_row(status="exited")
        res = self.client.post("/api/paper/accounts/acct1/runner/stop",
                               headers=self._auth_headers())
        self.assertEqual(res.status_code, 200)
        body = res.get_json()
        self.assertFalse(body["stoppable"])
        self.assertEqual(body["runner_status"], "exited")

    def test_summary_includes_runner_status(self):
        self._account()
        self._runner_row(status="running")
        res = self.client.get("/api/paper/accounts/acct1",
                              headers=self._auth_headers())
        self.assertEqual(res.status_code, 200)
        summary = res.get_json()["account"]["summary"]
        self.assertEqual(summary["runner_status"], "running")
        self.assertIsNotNone(summary["runner_heartbeat"])

    def test_summary_daily_account_runner_none(self):
        self._account(mode="daily")
        res = self.client.get("/api/paper/accounts/acct1",
                              headers=self._auth_headers())
        summary = res.get_json()["account"]["summary"]
        self.assertIsNone(summary["runner_status"])

    def test_unauthenticated_401(self):
        res = self.client.get("/api/paper/accounts/acct1/intraday")
        self.assertEqual(res.status_code, 401)


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd backtest && .venv/bin/python -m unittest discover -s tests -p "test_paper_intraday_api.py" -v`
Expected: 9 tests——7 FAIL（intraday/runner-stop 路由不存在 → Flask 默认 404 而非 200；summary 无 runner_status 字段 → KeyError/None 断言失败）+ 2 PASS（test_intraday_404、test_unauthenticated_401 恰好因路由缺失/鉴权先行而通过——它们钉契约不贡献红）

- [ ] **Step 3: service.py 实装**

3a. `get_intraday` / `stop_runner`（锚点：`get_runs` 方法结尾 297 行之后、`_account_summary` 之前插入）：

```python
    # ---------- 盘中 runner（计划 B） ----------

    def get_intraday(self, account_id: str, limit: int = 320) -> dict | None:
        """盘中视图：账户执行配置 + runner 状态 + 盘中净值点（升序）。

        账户不存在返回 None（API 层转 404）。points 上限钳位 1440
        （全天分钟点上限），默认 320（≈最近半个交易日的 5 分钟粒度或
        5 分钟级账户全天）。
        """
        limit = max(1, min(int(limit or 320), 1440))
        with self._tx() as db:
            acct = db.fetchone(
                """SELECT execution_mode, minute_interval, window_start,
                          window_end, snapshot_interval_sec
                   FROM paper_accounts WHERE id = ?""", (account_id,))
            if not acct:
                return None
            acct = dict(acct)
            runner = db.fetchone(
                "SELECT * FROM paper_runners WHERE account_id = ?",
                (account_id,))
            points = db.fetchall(
                """SELECT minute_dt, total_value, cash, market_value
                   FROM paper_intraday_equity
                   WHERE account_id = ? ORDER BY minute_dt DESC LIMIT ?""",
                (account_id, limit))
        return {
            "account_id": account_id,
            "execution": acct,
            "runner": dict(runner) if runner else None,
            "points": [dict(p) for p in reversed(points or [])],
        }

    def stop_runner(self, account_id: str) -> dict:
        """请求盘中 runner 优雅退出（runners.status → 'stopping'）。

        runner 循环内 _check_stop ≤60s 感知后优雅退出（settle +
        after_trading_end）；进程无响应（心跳超时）由 supervisor SIGKILL
        兜底（T10）。无 runner 记录 → PaperServiceError（API 层转 404）。
        """
        with self._tx() as db:
            row = db.fetchone(
                "SELECT status FROM paper_runners WHERE account_id = ?",
                (account_id,))
            if row is None:
                raise PaperServiceError(f"账户无 runner 记录: {account_id}")
            if row["status"] not in ("running", "starting"):
                return {"account_id": account_id,
                        "runner_status": row["status"], "stoppable": False}
            db.execute(
                """UPDATE paper_runners SET status = 'stopping',
                   message = '手动停止请求（API）' WHERE account_id = ?""",
                (account_id,))
        return {"account_id": account_id, "runner_status": "stopping",
                "stoppable": True}
```

3b. `_account_summary` runner 字段（三处小改，锚点 299-363）：

```python
        # summary 初始化 dict（302-317 行）末尾追加两个键：
            "runner_status": None,
            "runner_heartbeat": None,
        # with 块内（329-332 行 run 查询之后）追加：
            runner = db.fetchone(
                """SELECT status, last_heartbeat FROM paper_runners
                   WHERE account_id = ?""", (account_id,))
        # return summary 之前（362 行 running 赋值逻辑之后）追加：
        if runner:
            summary["runner_status"] = runner["status"]
            summary["runner_heartbeat"] = runner["last_heartbeat"]
```

（daily 账户无 runners 行 → runner_status 恒 None，列表页零影响。）

- [ ] **Step 4: paper_api.py 路由（文件尾 187 行后追加）**

```python

@bp_paper.route('/accounts/<account_id>/intraday', methods=['GET'])
@auth_required
def api_account_intraday(account_id: str):
    limit = request.args.get('limit', 320, type=int)
    try:
        intraday = _service().get_intraday(account_id, limit=limit)
    except Exception as exc:  # noqa: BLE001
        return _error(500, f"盘中数据查询失败: {exc}")
    if intraday is None:
        return _error(404, f"账户不存在: {account_id}")
    return jsonify({'ok': True, 'intraday': intraday})


@bp_paper.route('/accounts/<account_id>/runner/stop', methods=['POST'])
@auth_required
def api_stop_runner(account_id: str):
    try:
        result = _service().stop_runner(account_id)
    except PaperServiceError as exc:
        return _error(404, str(exc))
    except Exception as exc:  # noqa: BLE001
        return _error(500, f"停止请求失败: {exc}")
    return jsonify({'ok': True, **result})
```

- [ ] **Step 5: 跑后端测试确认通过**

Run: `cd backtest && .venv/bin/python -m unittest discover -s tests -p "test_paper_intraday_api.py" -v`
Expected: 9 PASS

Run: `cd backtest && .venv/bin/python -m unittest discover -s tests -p "test_paper_trading.py" -v`
Expected: 全 PASS（_account_summary 只加键不改旧键——前端/报告适配层零回归）

- [ ] **Step 6: 前端实装**

6a. `frontend/src/api/paper.js`（文件尾 69 行 `getRuns` 之后追加）：

```javascript
export function getIntraday(id, params = {}) {
  return axiosInstance
    .get(`${PAPER_PREFIX}/accounts/${encodeURIComponent(id)}/intraday`, { params })
    .then((res) => res.data);
}

export function stopRunner(id) {
  return axiosInstance
    .post(`${PAPER_PREFIX}/accounts/${encodeURIComponent(id)}/runner/stop`)
    .then((res) => res.data);
}
```

6b. `frontend/src/components/AddPaperModal.vue`——27-31 行 select 解锁 + 32 行 `</label>` 后插入条件字段：

```html
          <label class="form-item">
            <span class="form-label">执行频率</span>
            <select v-model="form.execution_mode" class="text-input">
              <option value="daily">每日收盘后（默认）</option>
              <option value="minute">分钟级（盘中引擎 · 分钟 K 线）</option>
              <option value="tick">Tick 级（盘中引擎 · 快照轮询）</option>
            </select>
          </label>
          <label v-if="form.execution_mode === 'minute'" class="form-item">
            <span class="form-label">分钟 K 线间隔</span>
            <select v-model="form.minute_interval" class="text-input">
              <option :value="1">1 分钟</option>
              <option :value="5">5 分钟</option>
              <option :value="15">15 分钟</option>
            </select>
          </label>
          <label v-if="form.execution_mode === 'tick'" class="form-item">
            <span class="form-label">快照间隔（秒，最小 3）</span>
            <input v-model="form.snapshot_interval_sec" class="text-input"
                   type="number" min="3" step="1">
          </label>
```

6c. 同文件 `buildForm()`（124-138 行）返回对象追加两个键（daily 账户也携带——service 端 `_parse_minute_interval`/`_parse_snapshot_interval`（service.py:439/453，Plan A 已实装）按 execution_mode 忽略，零副作用）：

```javascript
        execution_mode: 'daily',
        minute_interval: 1,
        snapshot_interval_sec: 5,
```

6d. 同文件 63-66 行 hint 文案替换：

```html
        <p class="form-hint">
          创建后将从起始日期逐交易日模拟到最新行情。每日模式：每个工作日 15:30 自动运行当日模拟。
          分钟/Tick 模式：由盘中 runner 在 09:15–15:00 窗口执行（supervisor 自动拉起，
          心跳 90s 超时自愈，15:30 优雅退出、15:45 兜底清理）。
        </p>
```

6e. `frontend/src/pages/PaperTrading.vue`——70 行状态徽章单元格追加模式 chip：

```html
                  <td>
                    <span class="status-badge" :class="acct.status">{{ statusLabel(acct) }}</span>
                    <span v-if="acct.execution_mode && acct.execution_mode !== 'daily'"
                          class="mode-chip" :title="runnerTitle(acct)">
                      {{ modeLabel(acct) }}
                    </span>
                  </td>
```

methods（`statusLabel` 516-519 行之后追加）：

```javascript
    modeLabel(acct) {
      return acct.execution_mode === 'minute' ? '分钟' : 'Tick';
    },
    runnerTitle(acct) {
      const rs = acct.summary && acct.summary.runner_status;
      if (!rs) return '盘中模式（runner 未启动——拉起窗口 09:10–15:00）';
      const hb = acct.summary.runner_heartbeat || '';
      return `runner: ${rs}${hb ? ` · 心跳 ${hb}` : ''}`;
    },
```

style（`.status-badge.paused` 块 750-754 行之后追加）：

```css
.mode-chip {
  display: inline-block;
  margin-left: 4px;
  padding: 1px 8px;
  border-radius: 10px;
  font-size: 11px;
  background: #ede7f6;
  color: #5e35b1;
  border: 1px solid #b39ddb;
}
```

6f. `frontend/src/pages/PaperAccountDetail.vue`——六处改动：

(i) import（203-206 行）追加两个函数：

```javascript
import {
  getAccount, getPositions, getTrades, getEquity, getRuns,
  runAccount, pauseAccount, resumeAccount,
  getIntraday, stopRunner
} from '@/api/paper';
```

(ii) data（226-230 行 `equityRows: []` 附近）追加：

```javascript
      intraday: null,
      intradayChart: null,
      intradayPollTimer: null,
```

(iii) computed（`accountId` 234-236 行之后）追加：

```javascript
    canStopRunner() {
      const rs = this.summary && this.summary.runner_status;
      return !!(this.account && this.account.execution_mode !== 'daily'
                && (rs === 'running' || rs === 'starting'));
    }
```

(iv) beforeUnmount（241-248 行）追加清理：

```javascript
    this.stopIntradayPolling();
    if (this.intradayChart) {
      this.intradayChart.destroy();
      this.intradayChart = null;
    }
```

(v) fetchAll（279 行 `this.runs = runRes.runs || [];` 之后）追加一行：

```javascript
        this.loadIntraday();
```

(vi) methods——`renderChart`（404 行结尾）之后、`syncPolling`（406 行）之前插入盘中方法组；模板 actions-section（31 行恢复按钮之后）与净值 section（88 行 `</div>` 之后）各插一段：

```javascript
    // ---- 盘中（计划 B：minute/tick）----
    async loadIntraday() {
      try {
        const res = await getIntraday(this.accountId);
        this.intraday = res.intraday || null;
        this.$nextTick(() => this.renderIntradayChart());
        this.syncIntradayPolling();
      } catch (e) {
        this.intraday = null;      // 盘中数据可选：失败不打断主页面
      }
    },
    renderIntradayChart() {
      const ctx = this.$refs.intradayChart;
      const rows = (this.intraday && this.intraday.points) || [];
      if (!ctx || !rows.length) return;
      if (this.intradayChart) {
        this.intradayChart.destroy();
        this.intradayChart = null;
      }
      const labels = rows.map((r) => String(r.minute_dt).slice(11, 16));
      this.intradayChart = new Chart(ctx, {
        type: 'line',
        data: {
          labels,
          datasets: [{
            label: '总资产（盘中）',
            data: rows.map((r) => r.total_value),
            borderColor: '#1565c0',
            backgroundColor: 'rgba(21, 101, 192, 0.08)',
            borderWidth: 2,
            pointRadius: 0,
            pointHoverRadius: 3,
            tension: 0.2,
            fill: true
          }]
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          animation: false,
          interaction: { mode: 'index', intersect: false },
          plugins: { legend: { display: true, labels: { color: '#0f172a' } } },
          scales: {
            x: {
              type: 'category',
              ticks: { autoSkip: true, maxTicksLimit: 12, color: '#334155' },
              grid: { color: 'rgba(226, 232, 240, 0.9)' }
            },
            y: {
              ticks: { color: '#334155', padding: 8 },
              grid: { color: 'rgba(226, 232, 240, 0.9)' }
            }
          }
        }
      });
    },
    syncIntradayPolling() {
      const rs = this.summary && this.summary.runner_status;
      const intradayMode = this.account && this.account.execution_mode !== 'daily';
      if (intradayMode && (rs === 'running' || rs === 'starting')) {
        this.startIntradayPolling();
      } else {
        this.stopIntradayPolling();
      }
    },
    startIntradayPolling() {
      if (this.intradayPollTimer) return;
      this.intradayPollTimer = setInterval(() => this.loadIntraday(), 60000);
    },
    stopIntradayPolling() {
      if (this.intradayPollTimer) {
        clearInterval(this.intradayPollTimer);
        this.intradayPollTimer = null;
      }
    },
    async handleStopRunner() {
      this.busy = true;
      try {
        await stopRunner(this.accountId);
        this.showToast('已发送停止请求：runner 将在 60 秒内优雅退出', 'ok');
        await this.fetchAll(false);
      } catch (e) {
        this.showToast(this.extractError(e, '停止 runner 失败'), 'error');
      } finally {
        this.busy = false;
      }
    },
```

模板（actions-section，31 行「恢复」按钮 `</button>` 之后插入）：

```html
          <button v-if="canStopRunner" class="btn btn-secondary" :disabled="busy"
                  @click="handleStopRunner">停止 Runner</button>
```

模板（净值曲线 section 88 行 `</div>` 之后、持仓 section 90 行之前插入）：

```html
        <!-- 盘中净值（minute/tick 账户；points 为空不渲染——daily 账户零影响） -->
        <div v-if="intraday && intraday.points.length" class="section">
          <div class="section-header">
            <h3>盘中净值曲线</h3>
            <span class="meta">
              {{ intraday.runner && intraday.runner.trade_date || '—' }} ·
              {{ intraday.points.length }} 个净值点 · runner
              {{ intraday.runner ? intraday.runner.status : '未启动' }}
            </span>
          </div>
          <div class="chart-wrap">
            <canvas ref="intradayChart"></canvas>
          </div>
        </div>
```

（daily 账户 `loadIntraday` 仍会调用（接口恒返回 execution 配置）——`points=[]` 时 section 条件为假，零渲染零图表。）

- [ ] **Step 7: 前端构建验证**

Run: `cd frontend && npm run build 2>&1 | tail -5`
Expected: 构建成功（无模板/语法错误）。若仓库无 build script，先读 package.json 确认实际命令（`npm run` 列出）——**先读后改**。

- [ ] **Step 8: Commit**

```bash
git add backtest/app/paper/service.py backtest/app/api/paper_api.py backtest/tests/test_paper_intraday_api.py frontend/src/api/paper.js frontend/src/components/AddPaperModal.vue frontend/src/pages/PaperTrading.vue frontend/src/pages/PaperAccountDetail.vue
git -c user.name=bloom8262 -c user.email=bloom8262@users.noreply.github.com commit -m "feat(paper): 盘中 API（intraday 净值/runner 状态查询 + 停止请求）+ 前端解锁 minute/tick（创建表单/列表徽章/详情盘中曲线与停止按钮）

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 12: 计划 A 残留项（5/3/7/12）+ 收尾回归

**Files:**
- Modify: `backtest/app/batch/registry.py`（残留 5：`sync_registry` 逐行 `_find_existing` 全表 SELECT → 一次快照，锚点 144-197；`_find_existing` 本体 65-70 保留——他处仍在用）
- Modify: `backtest/app/backtest/services/runner.py`（残留 3：`_base_dir` 无 Flask 上下文 RuntimeError → env 兜底，锚点 291-296；`import os` 已在 7 行）
- Modify: `backtest/app/api/strategies_api.py`（残留 12：`api_delete` workspace 分支只删 .py 遗留 .meta.json，锚点 216-225）
- Modify: `backtest/app/paper/service.py`（残留 7：`delete_account` 缺盘中表清理 + jq 镜像文件清理，锚点 199-209）
- Modify: `docs/paper-trading.md`（114-117 行「B 计划预留」表行解锁 + 盘中 runner 章节）
- Test: `backtest/tests/test_plan_b_residuals.py`

**已核实锚点**：`_find_existing(db, ref_type, ref_id)` SELECT id/name/source/engine/classification（registry.py:65-70）；`sync_registry` 两循环各逐行调它（registry.py:161/179）；`_base_dir()` 用 `current_app.config["BACKTEST_BASE_DIR"]`（runner.py:291-296——无 ctx 即 RuntimeError，这就是残留 3 的根因）；`_storage_dirs()`（runner.py:299-315，键为 base/strategies/runs/runs_index/dedupe_index——**无 jq 键**，jq_sources 子目录经 jq_replay 侧常量拼）；`_strategy_meta_path(path)=path.with_suffix(".meta.json")`（runner.py:608-609）、meta 清理先例 `_delete_strategy_meta`（638-641）；`api_delete` workspace 分支 `_strategy_path(row["ref_id"]).unlink(missing_ok=True)`（strategies_api.py:216-225）；jq 镜像三件套 = `strategies/jq_<ref>.py`（save_strategy 包装体）+ `strategies/jq_<ref>.meta.json` + `strategies/jq_sources/jq_<ref>.txt`（jq_replay.py:34/67-74，JQ_SOURCES_SUBDIR）；账户 `strategy_id = batch_wrapper_stem(reg) = "jq_" + ref_id`（service.py:81-87）；`BATCH_WRAPPER_PREFIX = "jq_"`（strategy_source.py:20）；docs 表行 114-117 现文案「B 计划预留」。

- [ ] **Step 1: 写失败测试（test_plan_b_residuals.py，完整）**

```python
# -*- coding: utf-8 -*-
"""计划 A 残留项修复回归（计划 B T12）：
- 残留 5：sync_registry 每轮对 strategies 表只发 1 次 SELECT（快照化）
- 残留 3：_base_dir 无 Flask 上下文时 env 兜底（不再 RuntimeError）
- 残留 12：/api/strategies DELETE 同时清除 .meta.json
- 残留 7：delete_account 清理盘中表 + jq 镜像文件（共享策略不误删）
"""
import json
import os
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt
from flask import Flask


class ResidualsTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self._old_env = {}
        for key, value in (("BACKTEST_BASE_DIR", str(self.base)),
                           ("BACKTEST_BATCH_DB_PATH",
                            str(self.base / "batch.sqlite3")),
                           ("BACKTEST_PAPER_DB_PATH",
                            str(self.base / "paper.sqlite3"))):
            self._old_env[key] = os.environ.get(key)
            os.environ[key] = value
        app = Flask(__name__)
        app.config.update(DB_TYPE="sqlite",
                          BACKTEST_BASE_DIR=str(self.base),
                          BACKTEST_BATCH_DB_PATH=str(self.base / "batch.sqlite3"),
                          BACKTEST_PAPER_DB_PATH=str(self.base / "paper.sqlite3"),
                          SECRET_KEY="test-secret", TESTING=True)
        self.app = app
        self._ctx = app.app_context()
        self._ctx.push()
        from app.batch.db import init_batch_database
        from app.database import get_db_connection
        with get_db_connection("batch") as db:
            init_batch_database(db)
        from app.paper.db import init_paper_database
        with get_db_connection("paper") as db:
            init_paper_database(db)
        self.strategies_dir = self.base / "strategies"
        self.strategies_dir.mkdir(parents=True, exist_ok=True)

    def tearDown(self):
        self._ctx.pop()
        for key, value in self._old_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self.tmp.cleanup()

    def _query_batch(self, sql, params=()):
        """直读 batch.sqlite3（绕过 batch_transaction 出口 sync）。"""
        conn = sqlite3.connect(str(self.base / "batch.sqlite3"))
        conn.row_factory = sqlite3.Row
        try:
            return [dict(r) for r in conn.execute(sql, params)]
        finally:
            conn.close()

    # ---- 残留 5：sync_registry 快照化 ----

    def test_sync_registry_single_bulk_select(self):
        # 契约：sync_registry 对 strategies 表只做「一次全量快照 fetchall」。
        # 修复前：无快照（计数 0），逐行 _find_existing 是 fetchone（不计——
        # upsert_registry 内部同样走 fetchone，无法据此区分）；
        # 修复后：恰好 1 次 fetchall("... FROM strategies")。
        # 注意：sync 在 batch_transaction **入口**即触发（batch/db.py:222→183），
        # 语料文件必须写进 with 块内——否则入口 sync（非代理连接）先把 30 行
        # 建掉，显式 sync 得 created=0、计数断言失效。
        from app.batch.registry import sync_registry
        counts = {"n": 0}

        class CountingProxy:
            def __init__(self, inner):
                self._inner = inner

            def fetchall(self, sql, params=()):
                if "FROM strategies" in sql:
                    counts["n"] += 1
                return self._inner.fetchall(sql, params)

            def fetchone(self, sql, params=()):
                return self._inner.fetchone(sql, params)

            def execute(self, sql, params=()):
                return self._inner.execute(sql, params)

        from app.batch.db import batch_transaction
        with batch_transaction() as raw:
            for i in range(30):
                (self.strategies_dir / f"strat_{i:02d}.py").write_text(
                    "from rqalpha.api import *\n\n\n"
                    "def init(context):\n    pass\n", encoding="utf-8")
            proxy = CountingProxy(raw)
            stats = sync_registry(proxy)
        self.assertEqual(stats["created"], 30)
        self.assertEqual(counts["n"], 1)   # 一次快照（红：0 ≠ 1）

    def test_sync_registry_idempotent(self):
        from app.batch.registry import sync_registry
        from app.batch.db import batch_transaction
        with batch_transaction() as db:
            # 文件写进事务内：入口 sync 只见空表，显式 sync 才认领 created=1
            (self.strategies_dir / "s1.py").write_text(
                "from rqalpha.api import *\n\n\ndef init(context):\n    pass\n",
                encoding="utf-8")
            first = sync_registry(db)
        with batch_transaction() as db:
            second = sync_registry(db)
        self.assertEqual(first["created"], 1)
        self.assertEqual(second, {"created": 0, "updated": 0})

    # ---- 残留 3：_base_dir env 兜底 ----

    def test_base_dir_without_flask_context(self):
        # 残留 3：sync_registry 在 runner/supervisor 等无 Flask 上下文进程
        # 中调用时不得 RuntimeError——BACKTEST_BASE_DIR env 兜底
        self._ctx.pop()
        try:
            from app.backtest.services.runner import _base_dir
            self.assertEqual(_base_dir(), self.base)
        finally:
            self._ctx.push()

    # ---- 残留 12：workspace DELETE 清除 .meta.json ----

    def test_workspace_delete_removes_meta_json(self):
        from app.backtest.services.runner import save_strategy
        path = save_strategy("ws_meta_test",
                             "from rqalpha.api import *\n\n\n"
                             "def init(context):\n    pass\n")
        meta = path.with_suffix(".meta.json")
        self.assertTrue(path.exists())
        self.assertTrue(meta.exists())          # save_strategy 写 created_at meta
        from app.batch.registry import upsert_registry
        from app.batch.db import batch_transaction
        with batch_transaction() as db:
            row_id = upsert_registry(db, name="ws_meta_test", source="created",
                                     engine="rqalpha", ref_type="workspace_file",
                                     ref_id="ws_meta_test",
                                     classification="runnable")
        app = Flask(__name__)
        # BACKTEST_BASE_DIR 必给：api_delete → _strategy_path → _base_dir 直读
        # 该键，缺键 KeyError（_guard_500 吞成 500，断言 200 必红）
        app.config.update(SECRET_KEY="test-secret",
                          BACKTEST_BASE_DIR=str(self.base))
        from app.api.strategies_api import bp_strategies
        app.register_blueprint(bp_strategies)
        token = jwt.encode(
            {"user_id": 1, "is_admin": True,
             "exp": datetime.now(timezone.utc) + timedelta(hours=1)},
            "test-secret", algorithm="HS256")
        res = app.test_client().delete(f"/api/strategies/{row_id}",
                                       headers={"Authorization": token})
        self.assertEqual(res.status_code, 200)
        self.assertFalse(path.exists())
        self.assertFalse(meta.exists())         # 修复前：meta.json 残留

    # ---- 残留 7：delete_account 清理 ----

    def _paper_account(self, acct_id, strategy_id):
        from app.paper.db import paper_transaction
        now = datetime.now().isoformat(timespec="seconds")
        with paper_transaction() as db:
            db.replace_into(
                "paper_accounts",
                ["id", "name", "strategy_id", "initial_capital", "cash",
                 "start_date", "price_mode", "benchmark", "status",
                 "created_at", "updated_at"],
                (acct_id, "测试", strategy_id, 100000.0, 100000.0,
                 "2026-12-15", "close", "000300.XSHG", "running", now, now))

    def test_delete_account_cleans_intraday_tables_and_mirror(self):
        self._paper_account("acct1", "jq_ref1")
        from app.paper.db import paper_transaction
        now_iso = datetime.now().isoformat(timespec="seconds")
        with paper_transaction() as db:
            db.replace_into(
                "paper_intraday_equity",
                ["account_id", "trade_date", "minute_dt", "total_value",
                 "cash", "market_value"],
                ("acct1", "2026-12-15", "2026-12-15 09:31:00",
                 100000.0, 100000.0, 0.0))
            db.execute(
                "INSERT INTO paper_fired_schedules"
                " (account_id, trade_date, schedule_key, fired_at)"
                " VALUES (?,?,?,?)",
                ("acct1", "2026-12-15", "run_daily(buy, '9:31')", now_iso))
            db.replace_into(
                "paper_runners",
                ["account_id", "trade_date", "pid", "status", "started_at",
                 "last_heartbeat", "next_fire_at", "message"],
                ("acct1", "2026-12-15", 4242, "running", now_iso, now_iso,
                 None, None))
        # jq 镜像三件套
        (self.strategies_dir / "jq_ref1.py").write_text("# wrapper",
                                                        encoding="utf-8")
        (self.strategies_dir / "jq_ref1.meta.json").write_text("{}",
                                                               encoding="utf-8")
        jq_sources = self.strategies_dir / "jq_sources"
        jq_sources.mkdir(exist_ok=True)
        (jq_sources / "jq_ref1.txt").write_text("# 聚宽原文", encoding="utf-8")
        from app.paper.service import PaperService
        self.assertTrue(PaperService().delete_account("acct1"))
        with paper_transaction() as db:
            self.assertEqual(int(db.fetchone(
                "SELECT COUNT(*) AS n FROM paper_intraday_equity"
                " WHERE account_id = 'acct1'")["n"]), 0)
            self.assertEqual(int(db.fetchone(
                "SELECT COUNT(*) AS n FROM paper_fired_schedules"
                " WHERE account_id = 'acct1'")["n"]), 0)
            self.assertEqual(int(db.fetchone(
                "SELECT COUNT(*) AS n FROM paper_runners"
                " WHERE account_id = 'acct1'")["n"]), 0)
            self.assertEqual(int(db.fetchone(
                "SELECT COUNT(*) AS n FROM paper_accounts")["n"]), 0)
        self.assertFalse((self.strategies_dir / "jq_ref1.py").exists())
        self.assertFalse((self.strategies_dir / "jq_ref1.meta.json").exists())
        self.assertFalse((jq_sources / "jq_ref1.txt").exists())

    def test_delete_account_keeps_shared_mirror(self):
        # 两个账户共享 jq_ref1：删其一 → 镜像保留（另一账户还要重放）
        self._paper_account("acct1", "jq_ref1")
        self._paper_account("acct2", "jq_ref1")
        wrapper = self.strategies_dir / "jq_ref1.py"
        wrapper.write_text("# wrapper", encoding="utf-8")
        from app.paper.service import PaperService
        self.assertTrue(PaperService().delete_account("acct1"))
        self.assertTrue(wrapper.exists())
        # 删除最后一个引用者 → 镜像清除
        self.assertTrue(PaperService().delete_account("acct2"))
        self.assertFalse(wrapper.exists())


if __name__ == "__main__":
    unittest.main()
```

注：`batch_transaction` 出口自动 `sync_registry`（test_strategies_api.py:74 注释已核实）——`test_sync_registry_idempotent` 的第二次显式 sync 在出口 sync 之前完成，计数不受影响；`test_sync_registry_single_bulk_select` 的计数只统计 with 块内显式 sync 的 fetchall。

- [ ] **Step 2: 跑测试确认失败**

Run: `cd backtest && .venv/bin/python -m unittest discover -s tests -p "test_plan_b_residuals.py" -v`
Expected: 6 tests——**6 FAIL**（bulk 快照计数 0≠1；无 ctx RuntimeError；meta.json 残留；delete_account 后盘中表/镜像残留；最后引用者删除后镜像仍在；idempotent 也红——红码下红阶段 sync 语义与断言不符）（勘误两次后的定论，T12 复核 `fd1d9b7` 副本实测：红阶段为 **4 FAIL + 1 ERROR + 1 OK**——idempotent 用例对旧逐行代码本就成立，属语义保持钉非修复检测器；「6 FAIL」与更早「5 FAIL+1 PASS」均系注记时点偏差）

- [ ] **Step 3: registry.py 快照化（残留 5）**

`sync_registry`（144-197 行）两处 `_find_existing` 调用替换 + 头部快照（docstring 之后插入）：

```python
    from app.backtest.services.runner import _storage_dirs
    stats = {"created": 0, "updated": 0}
    # 残留 5（O(M²)→O(M)）：既有登记行一次快照。UNIQUE(ref_type, ref_id)
    # 保证每键至多一行，且本轮 sync 每键只访问一次 → 快照不因 upsert 失真。
    existing_map = {
        (r["ref_type"], r["ref_id"]): dict(r)
        for r in db.fetchall(
            "SELECT id, ref_type, ref_id, name, source, engine, classification"
            " FROM strategies")
    }
    strategies_dir = _storage_dirs()["strategies"]
```

工作台循环内（原 161 行）：

```python
        existing = existing_map.get(("workspace_file", path.stem))
```

batch 循环内（原 179 行）：

```python
        existing = existing_map.get(("batch_strategy", row["id"]))
```

`_find_existing`（65-70 行）保留不动——`upsert_registry` 竞态路径（135-137 行）等仍用它。

- [ ] **Step 4: runner.py env 兜底（残留 3）**

`_base_dir()`（291-296 行）整函数替换：

```python
def _base_dir() -> Path:
    # 残留 3：无 Flask 上下文（runner/supervisor 子进程、脚本、测试）或有
    # context 但缺键（如精简测试 app）都不应炸——config.get + env 兜底两级，
    # 与 batch/db.py get_batch_db_path 的 BACKTEST_BASE_DIR 解析同源。
    # 注意 config[...] 直取在缺键时 KeyError 漏出（比 RuntimeError 更隐蔽），
    # 必须 .get。sync_registry 因此可在任何进程安全调用。
    configured = None
    try:
        configured = current_app.config.get("BACKTEST_BASE_DIR")
    except RuntimeError:
        pass
    if not str(configured or "").strip():
        configured = os.environ.get("BACKTEST_BASE_DIR", "")
    if not str(configured).strip():
        raise ValueError(
            "BACKTEST_BASE_DIR 未配置（Flask config 与环境变量均缺失）"
        ) from None
    base = Path(configured).expanduser()
    if not base.is_absolute():
        raise ValueError("BACKTEST_BASE_DIR must be an absolute path")
    base.mkdir(parents=True, exist_ok=True)
    return base
```

- [ ] **Step 5: strategies_api.py meta 清理（残留 12）**

`api_delete` workspace 分支（216-225 行）替换：

```python
        if row["ref_type"] == "workspace_file":
            from app.backtest.services.runner import (
                _strategy_meta_path, _strategy_path)
            path = _strategy_path(row["ref_id"])
            try:
                path.unlink(missing_ok=True)
                # 残留 12：.meta.json（created_at 元数据）此前遗留——同删
                _strategy_meta_path(path).unlink(missing_ok=True)
            except (OSError, ValueError) as exc:
                # 不静默吞（M-3）：登记行已删而文件残留时，下轮 sync_registry
                # 会按工作台文件重新登记（复活）——留痕便于排查
                _logger.warning(
                    "strategy file unlink failed (id=%s ref_id=%s): %s",
                    strategy_id, row["ref_id"], exc)
```

- [ ] **Step 6: service.py delete_account 清理（残留 7 + 盘中表）**

`delete_account`（199-209 行）整方法替换 + 新增 `_cleanup_jq_mirror`：

```python
    def delete_account(self, account_id: str) -> bool:
        with self._tx() as db:
            acct = db.fetchone(
                "SELECT strategy_id FROM paper_accounts WHERE id = ?",
                (account_id,))
            if not acct:
                return False
            strategy_id = acct["strategy_id"]
            # 计划 B：盘中三表清理（intraday_equity/fired/runners——
            # 计划 A 版本只清旧四表，盘中表残留）
            for table in ("paper_positions", "paper_trades", "paper_equity",
                          "paper_runs", "paper_intraday_equity",
                          "paper_fired_schedules", "paper_runners"):
                db.execute(f"DELETE FROM {table} WHERE account_id = ?",
                           (account_id,))
            db.execute("DELETE FROM paper_accounts WHERE id = ?",
                       (account_id,))
        self._cleanup_jq_mirror(account_id, strategy_id)
        return True

    def _cleanup_jq_mirror(self, account_id: str, strategy_id) -> None:
        """残留 7：账户删除后清理 jq_<ref_id> 镜像三件套
        （strategies/jq_<ref>.py + .meta.json + jq_sources/jq_<ref>.txt）。

        条件清理：仍有其它账户引用同一 strategy_id → 不删（镜像共享，
        误删会断掉对方重放）。strategies 登记表行不动（目录语义，与
        其它功能共享；即便误删也会被下轮 sync_registry 按 batch 行重建）。
        清理失败只 WARNING（账户已删是主事实，镜像残留可人工/再删清理）。
        """
        from app.paper.strategy_source import BATCH_WRAPPER_PREFIX
        if not strategy_id or not str(strategy_id).startswith(
                BATCH_WRAPPER_PREFIX):
            return
        with self._tx() as db:
            others = db.fetchone(
                "SELECT COUNT(*) AS n FROM paper_accounts"
                " WHERE strategy_id = ? AND id != ?",
                (strategy_id, account_id))
            if others and int(others["n"] or 0) > 0:
                return
        try:
            from app.backtest.services.runner import (
                _strategy_meta_path, _strategy_path, _storage_dirs)
            stem = str(strategy_id)
            wrapper = _strategy_path(stem)
            wrapper.unlink(missing_ok=True)
            _strategy_meta_path(wrapper).unlink(missing_ok=True)
            (jq_txt := (_storage_dirs()["base"] / "strategies"
                        / "jq_sources" / f"{stem}.txt")).unlink(
                missing_ok=True)
        except (OSError, ValueError) as exc:
            logger.warning("jq mirror cleanup failed (account=%s, strategy=%s): %s",
                           account_id, strategy_id, exc)
```

（`jq_txt := ...` 海象表达式如与仓库风格不符，改为两行赋值——语义不变。）

- [ ] **Step 7: 跑测试确认通过**

Run: `cd backtest && .venv/bin/python -m unittest discover -s tests -p "test_plan_b_residuals.py" -v`
Expected: 6 PASS

Run: `cd backtest && .venv/bin/python -m unittest discover -s tests -p "test_batch_subset.py" -v && .venv/bin/python -m unittest discover -s tests -p "test_strategy_batch.py" -v && .venv/bin/python -m unittest discover -s tests -p "test_strategies_api.py" -v`
Expected: 全 PASS（registry 快照化/`_base_dir` 兜底/meta 清理对既有行为的回归——`_find_existing` 保留保证竞态路径不变）

- [ ] **Step 8: docs/paper-trading.md 更新**

先读 `docs/paper-trading.md`（重点 110-125 行字段表与配置项表），114-117 行四行替换为：

```markdown
| `execution_mode` | `daily` / `minute` / `tick`，默认 `daily`。minute/tick 由盘中 runner 执行：supervisor（60s 轮询、flock 单实例）在拉起窗口 09:10–15:00 内自动拉起 `python -m app.paper.runner --account <id>` 子进程，09:15–09:30 observe-only、09:30–11:30 / 13:00–15:00 撮合、15:00 收盘结算、15:30 优雅退出、15:45 兜底清理；心跳 90s 超时自动 respawn（分钟模式干跑重放恢复状态） |
| `minute_interval` | 分钟 K 线间隔（1/5/15，其余值拒），minute 模式生效 |
| `window_start` / `window_end` | 盘中执行窗口 `HH:MM`，默认 `09:15` / `15:30` |
| `snapshot_interval_sec` | 盘中快照间隔（秒），默认 5（最小钳位 3 秒），tick 模式生效 |
```

配置项表追加（`BACKTEST_PAPER_DB_PATH` 行之后）：

```markdown
| `PAPER_INTRADAY_ENABLED` | `true` | 盘中引擎总开关（false 时 supervisor 不拉起任何 runner） |
| `PAPER_INTRADAY_SUPERVISOR_INTERVAL` | `60` | supervisor 轮询间隔（秒） |
| `PAPER_RUNNER_HEARTBEAT_TIMEOUT` | `90` | runner 心跳超时（秒），超时 kill + respawn |
| `PAPER_CONSECUTIVE_ERROR_LIMIT` | `20` | 策略连续错误 N 次自动暂停账户 |
| `PAPER_MINUTE_RETENTION_DAYS` | `5` | 分钟缓存/盘中净值保留天数 |
| `PAPER_TICK_HANDLE_BAR_INTERVAL_SEC` | `60` | tick 模式 rqalpha handle_bar 节流间隔（秒） |
```

文末追加章节（完整文案）：

```markdown
## 盘中 runner（计划 B）

### 数据与状态（paper.sqlite3）

- `paper_minute_cache`：分钟 K 线缓存（order_book_id/minute_dt/interval_min 主键），runner 取数与崩溃重放的数据源，保留 `PAPER_MINUTE_RETENTION_DAYS` 天。
- `paper_runners`：每账户一行（pid/status/last_heartbeat/message），runner 心跳与 supervisor 生命周期状态（starting/running/stopping/exited/stopped/error）。
- `paper_fired_schedules`：当日已派发调度集合（account_id/trade_date/schedule_key），下单去重落库（至多一次语义）。
- `paper_intraday_equity`：盘中净值点（account_id/trade_date/minute_dt），详情页盘中曲线数据源。

### API

- `GET /api/paper/accounts/<id>/intraday`：执行配置 + runner 状态 + 盘中净值点（升序，limit 默认 320）。
- `POST /api/paper/accounts/<id>/runner/stop`：请求 runner 优雅退出（runners.status → stopping，runner ≤60s 感知；无 runner 记录 404）。
- `GET /api/paper/accounts` 的 `summary` 含 `runner_status` / `runner_heartbeat`（daily 账户恒 null）。

### 冒烟清单（部署后人工，PAPER_LIVE_NET=1 手动跑）

1. 创建 minute 账户（jq 策略）→ 交易日 09:10 后 supervisor 日志出现 spawn；`paper_runners` 行 status=starting→running。
2. 09:30 后 `paper_intraday_equity` 出现分钟净值点；详情页盘中曲线渲染。
3. 盘中 `POST .../runner/stop` → runner 日志 settle + after_trading_end → runners.status=exited。
4. kill -9 runner 进程 → ≤90s supervisor 心跳超时 respawn → 干跑重放（日志「检测到当日盘中状态」）→ 状态恢复、fired 不重发。
5. 15:00 后不再撮合；15:30 stopping；15:45 兜底（残留行 error/收盘兜底清理）。
6. 非交易日：supervisor 日志 not-trading-day；昨日残留行清理为 stopped。
7. daily 账户零回归：15:30 cron 照常、列表页/详情页与计划 A 行为一致。
```

- [ ] **Step 9: 全量回归（对照基线）**

Run: `cd backtest && .venv/bin/python -m unittest discover -s tests -v 2>&1 | tail -15`
Expected: 失败集合 == 基线 5 项（test_login_api 2 errors + test_backtest_strategies_api 3 failures），无新增失败。任何超出基线的失败必须在本任务内修复后才可提交。

零回归三件套（必须单独跑一遍确认）：
- daily 引擎：`-p "test_paper_trading.py"` + `-p "test_paper_unified_strategy.py"` 全 PASS
- 批量：`-p "test_batch_subset.py"` + `-p "test_strategy_batch.py"` 全 PASS
- 计划 B 全套：`-p "test_paper_intraday_schema.py"` / `-p "test_paper_minute_provider.py"` / `-p "test_paper_snapshot_provider.py"` / `-p "test_paper_intraday_session.py"` / `-p "test_jq_compat_intraday.py"` / `-p "test_paper_runner.py"` / `-p "test_paper_supervisor.py"` / `-p "test_paper_intraday_api.py"` / `-p "test_plan_b_residuals.py"` 全 PASS

- [ ] **Step 10: Commit**

```bash
git add backtest/app/batch/registry.py backtest/app/backtest/services/runner.py backtest/app/api/strategies_api.py backtest/app/paper/service.py backtest/tests/test_plan_b_residuals.py docs/paper-trading.md
git -c user.name=bloom8262 -c user.email=bloom8262@users.noreply.github.com commit -m "fix: 计划 A 残留项（sync_registry 快照化/O(M)、_base_dir 无 Flask env 兜底、delete_account 盘中表+jq 镜像清理、workspace DELETE 清 meta.json）+ 文档解锁 B 计划字段

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

## Self-Review（自查记录）

### 1. spec §6–§10 ↔ 任务映射

| spec 章节 | 覆盖任务 | 说明 |
| --- | --- | --- |
| §6 盘中 runner | T2/T3/T4/T5/T6/T7/T8/T9/T10 | 数据源（T2 分钟/T3 快照）、执行价源参数化 + dry_run（T4）、jq feed 协议（T5）、runner 骨架/rqalpha 路径/虚拟时钟/A 股会话状态机/心跳（T6）、jq 派发 + 双层去重（T7）、tick 模式 + handle_bar 节流（T8）、崩溃恢复干跑重放（T9）、supervisor 生命周期窗口/flock/respawn/兜底（T10） |
| §7 数据集成 | T1/T2/T3/T5 | paper_minute_cache DDL（T1）、双源分钟缓存（T2）、快照轮询 + 熔断（T3）、jq_compat 分钟扩展（T5） |
| §8 API | T11 | GET intraday + POST runner/stop + summary runner 字段（9 用例） |
| §9 前端 | T11 | AddPaperModal 解锁 + 条件字段、PaperTrading 徽章、PaperAccountDetail 盘中曲线 + 停止按钮 + 60s 轮询 |
| §10 测试 | T1–T12 各 Step | unittest 全覆盖；HTTP 全 mock；tmp 目录 env 隔离；live 网络用例仅 skipUnless（PAPER_LIVE_NET）手动冒烟 |

### 2. 全局决策 ↔ 落点

| 决策 | 落点 |
| --- | --- |
| 1. 9:15–9:30 observe-only，不派发不撮合 | T6 `_run_loop` pre-open 分支 + T7 `_preload_missed`（9:30 前登记调度跳过 + WARNING） |
| 2. 15:00 首 tick 结算（最后分钟收盘价估值，benchmark 尽力而为可 NULL） | T6 `_settle`/`_after_trading_end` |
| 3. 至多一次去重：DB INSERT 先于派发；分钟级调和（任一键已 fire → 整分钟跳过 + 缺失兄弟键调和补记） | T7 `_dispatch_jq`/`_load_fired`/`_mark_fired` |
| 4. tick 模式 handle_bar 节流 PAPER_TICK_HANDLE_BAR_INTERVAL_SEC=60 | T8 `_process_tick` |
| 5. tick 恢复 = 状态恢复 + 重新 init + WARNING，不重放 | T9 `_replay` tick 分支 |
| 6. runner 最小 Flask('paper_runner') + app_context | T6 `build_runner_app` |

### 3. 占位符扫描

- 全文无 TBD/TODO/「类似 task N」/空代码块。编辑既有方法的指令均给出完整替换后方法体（T9 3c `_enter_pre`、T12 Step 3-6 均为整段完整代码）。
- 「先读后改」共 4 处（build_runner_app config 属性名、T2/T3 live 字段语义、T10 get_trade_dates 缓存、T11 npm build 命令），全部为执行期一次性核对项而非代码缺口，逐一列于下节。

### 4. 命名一致性

- `execution_mode ∈ {daily, minute, tick}`（service.py:22 `_EXECUTION_MODES` 实名）贯穿 T1/T6/T8/T10/T11。
- 表名统一：`paper_minute_cache` / `paper_runners` / `paper_fired_schedules` / `paper_intraday_equity`（T1 DDL 为唯一来源，后续任务只引用）。
- 状态枚举双层：账户级 `running/paused`（service.py:21 `_STATUSES`，计划 B 不扩）；runner 级 `starting/running/stopping/exited/stopped/error`（T6 常量 + T9/T10/T11 一致消费）。停止请求信号只走 `paper_runners.status='stopping'`（T6 `_check_stop` ↔ T11 `stop_runner` ↔ T10 优雅退出三方契约一致）。
- runner 入口统一 `python -m app.paper.runner --account <id>`（T6 `main` ↔ T10 `_default_spawn` ↔ docs 冒烟清单）。
- 配置项名统一走 T1 Step 4 清单（PAPER_INTRADAY_ENABLED 等 7 项），T6/T8/T9/T10 的 `_cfg` 键名逐一核对无漂移。

### 5. 先读后改 / 现场确认清单（离线不可核实项）

| # | 项 | 位置 | 核对动作 |
| --- | --- | --- | --- |
| 1 | ~~runner 子进程 Flask config 属性名~~ **已核实关闭**（审查必修 1） | T6 `build_runner_app` 实名=DB_TYPE/DB_HOST/DB_PORT/DB_USER/DB_PASSWORD/DB_NAME/BACKTEST_BASE_DIR/…；CONFIG 为 dict 直接下标；mariadb 凭据经 supervisor 注入 PAPER_RUNNER_DB_CONFIG | 无需再核 |
| 2 | eastmoney ulist 返回 list-vs-dict 差异 + sina hq_str 字段序（GBK） | T2/T3 解析层 | mock 测试钉契约；`PAPER_LIVE_NET=1` 手动冒烟核对真实字段 |
| 3 | sina 分钟线 day 字段格式 / 盘前取数行为 | T2 MinuteBarProvider | 同上；盘前空返回按「无行情」处理已入契约 |
| 4 | jq feed 的 `_JQBar`/`bar_dates` 分钟粒度兼容、run_daily 重复注册键冲突、skip_paused 语义 | T5 | 以 test_jq_compat_* 既有用例 + T5 新用例钉死；异常路径现场核 |
| 5 | `_FeedQuote` tick 模式 day_open/high/low 可用性 | T6 | 快照无当日开高低 → 返回 None（已入契约），现场核对 jq 策略实际消费 |
| 6 | settle 时 benchmark 日线可得性 | T6 `_benchmark_close` | 尽力而为 NULL 可入（决策 2），现场核对 bundle 边界日 |
| 7 | `get_trade_dates` 缓存行为（data_provider.py:337 附近） | T10 `_is_trading_day` | 若每拍直连网络 → 加 300s TTL 模块级缓存（已给方案） |
| 8 | mariadb DDL 方言分支实证 | T1 `_PAPER_DDL_MARIADB` | 本地仅 sqlite 实证；mariadb 首启看 init 日志（Plan A 同款延后策略） |
| 9 | rqalpha bundle / jq_replay 进程内 import 冒烟 | T6/T9 | 测试用 FakeProvider/FakeClock 全离线；真 bundle 行为 `PAPER_LIVE_NET=1` 冒烟 |
| 10 | gunicorn 双 worker flock 实效 | T10 | 单测以双 fd 同进程模拟（test_flock_single_instance）；部署后看两 worker 日志只有一个执行 |
| 11 | frontend npm build 命令名 | T11 Step 7 | 先读 package.json scripts |

### 6. T2 审查尾项（不阻塞，T12 或就近小批处理）

- **T2-Minor-1**：`test_paper_minute_provider.py` 熔断「打开后跳过备源」无断言——变异（breaker 置位仍试 eastmoney）全绿。补 fake_http 调用计数断言：breaker 打开后的请求序列不含东财 URL。
- **T2-Minor-2**：`3c277cc` 新增两文件（`minute_provider.py`/`test_paper_minute_provider.py`）缺尾换行，后续触碰时顺手补。
- **T2-裁定（审查者）**：老 mariadb 库缺 `idx_paper_positions_acct` **不做一次性迁移**——与 `PRIMARY KEY (account_id, order_book_id)` 最左前缀完全冗余，查询走 PK 前缀零性能差；本行即记录，关闭。

**T4 审查尾项（approve，Minor 留 T6 顺带补）**

- **T4-Minor-1**：`test_paper_intraday_session.py` 三个覆盖缺口（计划自带测试固有盲区，变异存活）：① 干跑**卖出**合成成交无测试（删 `_do_sell` 守卫存活）；② 买守卫**位置**未钉（提前到整手递减/资金约束前仍全绿，资金不足干跑会错误成交）；③ resolver 返回 NaN/0 落回 provider 未钉（删 `value>0 and value==value` 存活）。补法：`test_dry_run_sell_synthetic`、`test_dry_run_rejects_insufficient_cash`（trade is None + reason 含「可用资金不足」）、resolver `nan`/`0.0` 回退一例。
- **T4-Minor-3（信息）**：`IntradaySimSession.history_bars` 用 `.lower()` 判 `'1d'` 而基类精确匹配，传 `'1D'` 落 super 抛 NotImplementedError——计划原文如此，T6 接线时酌情对齐。

### 7. 基线对照声明

已知失败 5 项（test_login_api 2 errors + test_backtest_strategies_api 3 failures）自始不修、不计入任何任务的 Expected；T12 Step 9 全量回归的通过判据是「失败集合 == 基线 5 项」。

---

*计划 B 完——12 任务，按序独立可合并；每任务自带红→绿→提交。*