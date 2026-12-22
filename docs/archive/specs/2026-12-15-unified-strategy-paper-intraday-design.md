# 统一策略管理 + 盘中模拟实盘 设计（P1+P2+P3 合并）

日期：2026-12-15　状态：已与用户逐节确认定稿

## 1. 背景与目标

当前系统里「策略管理（工作台 .py 文件）」「批量回测（batch.sqlite3 扫描清单）」
「模拟实盘（paper.sqlite3 账户）」三者割裂：两套策略标识互不相通、批量回测只能
全量跑、模拟实盘只能手工创建且只支持每日 15:30 日线撮合。

目标形态：

1. **策略管理 = 策略唯一入口**：新建 / 导入 / 本地扫描收录全部收口到统一列表。
2. **批量回测从策略列表勾选发起**（支持任意子集），批量页保留执行状态/结果查看。
3. **一键加入模拟实盘**：入口在策略管理列表和批量回测结果行；策略进入模拟实盘
   列表后每个交易日自动执行。
4. **盘中执行**：模拟实盘账户可选执行频率——按日（现状）、分时（分钟 K 线）、
   分笔（快照轮询），执行窗口 09:15–15:30；具体何时下单由策略自身调度逻辑
   （如聚宽 `run_daily(fn,'14:55')`）决定，平台负责在对应时刻喂相应频率行情。

### 已确认的决策

| 决策点 | 结论 |
| --- | --- |
| 范围拆分 | 不做阶段性拆分，P1（统一+入口）+ P2（分时）+ P3（分笔）合并一份设计 |
| 批量回测频率 | **保持日线不变**；分钟/tick 只用于模拟实盘盘中 |
| 分笔数据口径 | **level-1 快照轮询（3~5 秒）当 tick**；免费源无真 tick 流，逐笔成交不做 |
| 执行窗口语义 | 按真实 A 股时段：9:15 引擎启动（盘前+集合竞价只观测），撮合仅在 9:30–11:30 / 13:00–15:00，午休暂停，15:00–15:30 收盘估值 + 当日净值落库 |
| 策略存储 | **A1 统一登记表**：只存"户口"不搬代码 |
| 盘中引擎 | **B2 每账户常驻 runner 子进程**，持策略内存态全天；崩溃恢复用干跑重放 |

### 明确不做（YAGNI）

- 分钟/tick 级回测（回测保持日线）。
- 股票/ETF 分钟线全历史入库（仅当日盘中缓存）。
- 逐笔成交流、真 tick 推送（免费源不可得）。
- "每笔行情回调一次策略"：分笔模式下策略逻辑仍只在自身调度时刻执行，
  tick 快照只作为**撮合价格源**。

## 2. 现状关键事实（调研结论）

- 工作台策略：`<BACKTEST_BASE_DIR>/strategies/*.py` 文件，id=文件名 stem
  （`app/backtest/services/runner.py`）；策略管理页勾选目前只用于批量删除。
- 扫描策略：`batch.sqlite3` 表 `batch_strategies`（uuid id + source_path 唯一键，
  `active_version` 指向 `strategy_versions` AI 修复版本）；`POST /api/batch/start`
  只支持"全部 runnable / only_failed / limit"，不支持勾选子集
  （`app/batch/runner.py` 自动取全量 runnable）。
- 模拟实盘：`paper_accounts` 强绑工作台策略（`app/paper/service.py` 校验）；
  引擎纯日线（15:30 cron，`PAPER_TRADE_CRON`），成交价只有 close/open；
  行情东财/新浪日线（`paper/data_provider.py` + `paper_bar_cache`）；
  聚宽风格策略已有 `paper/jq_replay.py` 子进程重放通道（日线）。
- 分钟数据：已有按需查询接口 `GET /api/market-data/minute-kline`
  （新浪主/东财备，scale 1/5/15/30/60，股票/ETF），不入库。
- 模拟实盘入口：策略管理页/批量页对 paper 零引用，无任何 API/按钮。

## 3. 统一策略登记表（新事实源）

### 3.1 表结构（落在 `batch.sqlite3`，与 `strategy_versions` 同库）

```
strategies
├── id            TEXT PK   # uuid
├── name          TEXT      # 展示名（可改，不影响存储位置）
├── source        TEXT      # created | imported | scanned
├── engine        TEXT      # rqalpha | jq（静态扫描判定）
├── ref_type      TEXT      # workspace_file | batch_strategy
├── ref_id        TEXT      # 工作台文件名 stem / batch_strategies.id
├── classification TEXT     # runnable | needs_review | unsupported | not_strategy
├── created_at / updated_at
└── UNIQUE(ref_type, ref_id)
```

- **只存户口不搬代码**：工作台策略文件、语料库源文件、AI 修复版本全部原地。
- 迁移脚本（幂等，应用启动时执行）：
  - `strategies/` 目录现有 .py → source=created, engine=rqalpha（含 jq 标记
    文件判 jq）；
  - `batch_strategies` 全量行 → source=scanned（含不可运行的，列表用状态过滤）；
  - `paper_accounts.strategy_id`（旧=文件名 stem）经映射切到统一 id；
    `batch_runs` 增加 `strategy_uuid` 列并回填。
- 「导入」新能力：`POST /api/strategies/import`（上传 .py/.txt 或指定服务器路径）
  → 复用 `static_scan` 判引擎风格与可运行性 → 落到工作台文件库并登记
  source=imported。
- 扫描收录（`/api/batch/scan`）改为同步 upsert 登记表；语料库更新机制不变。
- 删除语义：删除登记表行 = 解除管理；workspace_file 源文件一并删除，
  scanned 只删登记不动语料库源文件（下次扫描会重新收录，前端文案说明）。

### 3.2 统一 API

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/strategies` | 统一列表（source/engine/classification/q 过滤，分页） |
| POST | `/api/strategies` | 新建（模板） |
| POST | `/api/strategies/import` | 导入（文件或服务器路径） |
| GET/DELETE | `/api/strategies/<id>` | 详情（源码按 ref 解析）/ 删除 |
| POST | `/api/strategies/scan` | 触发扫描收录（原 batch scan 语义，代理） |

`app/paper/service.py`、`app/batch/*` 对外按统一 id 解析
（id → ref → 引擎风格 → 执行器），旧路由保留但内部转发。

## 4. 策略管理页（唯一入口，前端）

- 列表列：名称 / 来源 / 引擎 / 可运行性 / 最近更新 / 操作（查看、编辑、
  单策略回测、**加入模拟实盘**、删除）。非 runnable 行可看源码但无回测/模拟按钮。
- 勾选任意子集（仅 runnable 可勾）→「批量回测」弹窗（日期区间、初始资金，
  默认取 `BATCH_START_DATE/END_DATE/BATCH_CASH`）→
  `POST /api/batch/start {strategy_ids: [...], date_range, cash}`。
  batch runner 改为按提交 id 列表顺序执行（rqalpha 子进程串行不变）；
  原"全量/only_failed"入口在批量页保留。
- 页头动作：新建、导入（文件上传/路径）、扫描收录、刷新。
  原批量页「扫描语料库」弹窗搬到策略管理页。
- 批量回测页保留现有能力（进度/结果/日志/重跑/停止/Vibe 分析），
  结果行新增「加入模拟实盘」。

## 5. 加入模拟实盘

- 入口：策略管理列表行、批量回测结果行 →「加入模拟实盘」弹窗：
  预填策略/初始资金 100 万/费率默认/基准 000300.XSHG；
  新字段 = **执行频率（按日 | 分时 1m/5m/15m | 分笔-快照轮询）** +
  执行窗口（默认 09:15–15:30）。
- 提交 `POST /api/paper/accounts`（扩展字段）→ 策略立即进入模拟实盘列表。
  账户制不变：一个策略可开多个不同配置账户。
- `paper_accounts` 新列：`strategy_uuid`（统一 id；迁移回填，旧 `strategy_id`
  保留为只读兼容列）、
  `execution_mode`('daily'|'minute'|'tick')、`minute_interval`(1|5|15)、
  `window_start`('09:15')、`window_end`('15:30')、`snapshot_interval_sec`(默认 5)。
- **daily 模式 = 现有 15:30 收盘引擎，零改动**；minute/tick 走第 6 节通道。
- 引擎风格解析：统一 id → engine → rqalpha 走 shim 引擎、jq 走 jq_compat 运行时。

## 6. 盘中常驻 runner（B2）

### 6.1 进程模型与生命周期

- 每个 `execution_mode≠daily` 且 `status=running` 的账户，交易日 09:10 由
  supervisor 拉起 runner 子进程（`python -m app.paper.runner --account <id>`），
  15:30 收盘估值后自行退出；15:45 supervisor 兜底 kill 残留。
- **supervisor**：后端进程内 APScheduler 循环 + **文件锁单实例**（沿用启动
  catchup 锁模式，防 gunicorn 多 worker 重复拉起）。runner 每 30s 向
  `paper_runners` 表写心跳；丢 3 拍 → kill + respawn。
- `paper_runners`：account_id / pid / started_at / last_heartbeat / status /
  next_fire_at（前端盘中状态与"下次触发时刻"数据源）。
- runner 是 backend 的子进程，不新增 Docker 容器（compose 最小改动）。
- 非交易日不拉起；账户 paused/删除 → supervisor 即时终止其 runner。

### 6.2 日内生命周期

```
09:15  init（幂等）+ before_trading_start；集合竞价行情只观测不下单
09:30  连续竞价开始：撮合开启
11:30  午休：睡到 13:00（调度器按交易日历/时段表，非轮询空转）
13:00  下午盘
15:00  收盘：停止撮合
15:00–15:30 收盘估值 → 当日净值落库（接现有结算路径）→ after_trading_end → 退出
```

- **分时模式**：按 `minute_interval` 拉持仓+候选池分钟 K 线 → 组 bar 喂策略；
  jq 策略按 `run_daily/run_weekly/...` 注册时刻精确派发（虚拟时钟对齐真实
  分钟），rqalpha 风格策略每根分钟 bar 调 `handle_bar`（策略自身保证幂等）；
  订单按**分钟收盘价**撮合。
- **调度与拉数据是两条独立时间线**：策略调度派发是时刻驱动（runner 睡到下一个
  注册时刻，精度到分钟，与 `minute_interval` 无关——interval=5m 时
  `run_daily(fn,'14:55')` 仍在 14:55 整触发，所需分钟数据按需即拉）；
  行情拉取是间隔驱动。
- **分笔模式**：`snapshot_interval_sec`（默认 5s）批量快照轮询
  （东财 push2 ulist / 新浪 hq，多代码合并单请求，限频退避）；
  撮合用**最新快照价**；策略调度派发仍按注册时刻（±一个快照间隔内触发）。
- 撮合复用 `broker.py` 全套规则（佣金/印花税/滑点/T+1/整手/拒单记录），
  仅成交价来源从日线收盘改为快照/分钟收盘；T+1 交收、单事务原子落库不变。
- **下单去重**：当日「已执行调度集合」（调度名+日期）runner 内存 + 落库，
  重启恢复后不重放已执行调度、不重复下单。

### 6.3 崩溃恢复（B2 的关键补丁）

respawn 的 runner：从库恢复持仓/现金/订单 + 已执行调度集合 → 用当日已缓存
分钟数据**干跑重放**（完整执行策略代码但**抑制下单**）快进到当前时刻，重建
`g`/context 内存态，然后进入正常盘中循环。干跑重放以 `paper_minute_cache`
为数据源，秒级完成。

### 6.4 兼容层扩展

- jq_compat：`attribute_history/get_price/get_bars/history` 增加分钟频率
  （`frequency='1m'` 等）支持，盘中由 runner 内 feed 供数（分钟缓存 +
  实时快照合成）；`get_current_data` 盘中返回最新快照价；`context.now`
  为虚拟时钟真实分钟。日线派发逻辑（batch 用）不动，新增分钟驱动模式由
  runner 选择。
- rqalpha shim：`history_bars` 支持 `'1m'`（读 `paper_minute_cache`）；
  `bar_dict` 由分钟 bar/快照构建。未覆盖 API 照旧报错进运行日志。

### 6.5 错误处理

- 策略运行抛错：记运行日志、跳过当前 bar/调度，**不杀 runner**；
  连续 N=20 次 → 自动暂停账户（对齐 batch 熔断思路），列表标红。
- 行情拉取失败：指数退避重试；当日累计失败超阈值 → 本 bar 拒撮合（持仓
  按前值估值），运行日志记录。
- 撮合/落库异常：单事务回滚，本 bar 跳过，不产生半状态。

## 7. 数据对接

- **分钟线 provider**（`paper/minute_provider.py`）：复用 `minute-kline`
  同款上游（新浪主/东财备 + 熔断），盘中按需拉取并落 `paper_minute_cache`
  （symbol/datetime OHLCV，当日与近 N 日保留）——供审计、崩溃恢复重放、
  分时净值曲线。不做全历史分钟库。
- **快照 provider**（`paper/snapshot_provider.py`）：多代码合并请求，
  限频退避，上游连续失败熔断（沿用日线 data_provider 成熟模式）。
- 交易日历：沿用基准指数日线推断。

## 8. API 汇总（新增/扩展）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/api/batch/start` | **扩展**：`strategy_ids` 子集启动 |
| POST | `/api/paper/accounts` | **扩展**：统一 strategy id + execution_mode/window 字段 |
| GET | `/api/paper/accounts/<id>/intraday` | 当日分时净值曲线 + 盘中状态（新增） |
| POST | `/api/paper/accounts/<id>/runner/stop` | 手动终止当日 runner（新增） |
| `/api/strategies/*` | 见 §3.2 | 统一策略 CRUD/导入/扫描 |

配置（.env.wsgi）：`PAPER_INTRADAY_ENABLED`（总开关，默认 true）、
`PAPER_SNAPSHOT_INTERVAL_SEC=5`、`PAPER_RUNNER_HEARTBEAT_TIMEOUT=90`、
`PAPER_CONSECUTIVE_ERROR_LIMIT=20`。

## 9. 前端改动清单

- `StrategiesIndex.vue` → 统一策略管理（来源/引擎/可运行性列、勾选、批量回测
  弹窗、加入模拟实盘弹窗、新建/导入/扫描收录）。
- `StrategyBatch.vue` / `StrategyBatchDetail.vue`：结果行「加入模拟实盘」。
- `PaperTrading.vue`：列表增执行频率徽章、盘中状态（运行中/空闲/异常/
  下次触发）、创建表单支持从策略管理跳转预填。
- `PaperAccountDetail.vue`：当日分时净值曲线；运行日志复用。
- 新前端 API 封装 `api/strategies.js`。

## 10. 测试策略

- 登记表迁移幂等（重复启动不产生重复行；旧引用映射正确）。
- 批量子集启动：只跑提交 id 列表；与全量/only_failed 兼容。
- 加入模拟实盘 API：daily/minute/tick 三种模式创建、按引擎风格解析执行器。
- runner 调度（注入 fake feed + 虚拟时钟）：竞价不下单、连续竞价撮合、
  午休暂停、尾盘估值、`run_daily` 时刻精确派发。
- 快照撮合、分钟收盘撮合；下单去重（重启后不重单）；
  崩溃干跑恢复（恢复持仓与内存态、抑制重放期下单）。
- 熔断：连续策略错误 N 次自动暂停；行情源故障退避与拒撮合。
- 回归：daily 账户走原 15:30 引擎不受影响；batch 日线批量回测不受影响。

## 11. 交付顺序（一份 spec 内 6 个可独立合入阶段）

1. `strategies` 登记表 + 迁移脚本 + 统一 `/api/strategies`（旧路由内部转发）。
2. 策略管理页改造 + `batch/start` 子集启动。
3. 加入模拟实盘入口（前端弹窗 + paper API 扩展，仅 daily 模式先行）。
4. 分钟/快照 provider + 缓存表。
5. runner + supervisor + 盘中撮合 + 崩溃恢复（minute → tick）。
6. 前端盘中状态/分时曲线 + 测试收尾。

每阶段独立可验证；阶段 1–3 完成后主链路（统一入口→批量→模拟实盘按日）
即可用，阶段 5 是盘中能力的原子交付。
