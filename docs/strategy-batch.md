# 批量回测（聚宽策略语料库 → rqalpha）

把聚宽（JoinQuant）格式的策略批量接入平台回测：扫描语料库目录 → 静态分类 →
逐个生成 rqalpha job（子进程执行）→ 指标入库 → 前端「批量回测」页查看收益率等结果。

## 功能入口

- 前端：顶部导航「批量回测」（`/batch`），结果页可跳转现有回测详情页（`/backtests/<job_id>`）
- API：`/api/batch/*`
- 数据：`<BACKTEST_BASE_DIR>/batch.sqlite3`（`BACKTEST_BATCH_DB_PATH` 可覆盖）

## 工作原理

```
E:/BaiduNetdiskDownload/**（694 个 .py/.txt）
   │  POST /api/batch/scan（增量，按 sha256 跳过未变化文件）
   ▼
batch_strategies（清单：runnable / unsupported / needs_review / not_strategy）
   │  POST /api/batch/start（后台线程顺序执行）
   ▼
runs/<date>/<job_id>/（strategy.py 包装 + original_strategy.txt + config.yml）
   │  rqalpha 子进程（日线 1d，2026-01-01 ~ 2026-12-11）
   ▼
result.pkl → extract_result → batch_runs（收益率/回撤/夏普/超额/成交数…）
        └→ runs_index + status.json（现有任务体系兼容，详情页直接可用）
```

### 聚宽 → rqalpha 兼容层（`app/batch/jq_compat.py`）

策略代码零修改：包装文件加载原始 `.txt`（自动剥离文章头尾），注入假的
`jqdata` 模块，把聚宽 API 映射到 rqalpha：

- 生命周期：`initialize`→`init`；`run_daily/run_weekly/run_monthly`→日线近似
  （每交易日按 time 序执行；`'every_bar'` 视为最先）；`before_trading_start`/
  `handle_data`/`after_trading_end` 按日驱动
- 数据：`attribute_history`/`get_price`/`get_bars`→`history_bars`（仅日线；
  `df=False`→字段数组字典，`df=True`→DataFrame）；`get_current_data`→当日
  bar 适配；`get_trade_days`/`is_open`/`get_all_securities`/`get_stock_status`
  →rqalpha 日历与 instruments
- 交易：`order_*` 系列直通 rqalpha（`order_target`→`order_to`）；
  `context` 代理补 `current_dt`/`previous_date`；`portfolio.positions` 适配
  聚宽属性（`closeable_amount` 等，T+1 语义）
- 费用：`set_order_cost` 声明值映射——stock 类型静态注入 config
  （rqalpha 基准万八佣金/千五印花税按倍率换算）；**fund/ETF 类型运行时注册
  decider**（rqalpha 默认对 ETF 零费用，不映射会高估高换手 ETF 策略收益）
- `g`/`log`/`set_benchmark`/`set_option`/`set_slippage` 等按语义适配或记录

### 不支持（静态分类拦截，原因入库可查）

| 依赖 | 文件数（2026-12 扫描） | 原因 |
| --- | --- | --- |
| `get_fundamentals` 等基本面 | ~295 | 本地 bundle 无 rqdatac 数据 |
| `get_index_stocks` 等成分/行业 | ~214 | 同上 |
| `jqlib`（Alpha191 因子库） | ~128 | 因子库未提供 |
| 期货/期权 API | 少量 | 日线股票回测不支持 |
| sklearn/torch 等重型依赖 | ~35 | 归入 needs_review（人工复核） |

（有重叠；2026-12-14 分类总计：unsupported 414 / not_strategy 103 /
needs_review 35 / **runnable 142**。）

### 兼容层已覆盖的聚宽 API（持续扩充）

`initialize`/`handle_data`/`before_trading_start`/`after_trading_end`、
`run_daily`（含 `'every_bar'`）/`run_weekly`/`run_monthly`/
`run_monthly_trade_days`、`g`/`log`（含 `set_level`——语料 500+ 处）/
`record`/`send_message`、`set_benchmark`/`set_option`/`set_order_cost`
（stock→config 倍率映射，fund/ETF→运行时 decider）/`set_slippage`/
`set_commission`（记录）/`set_subportfolios`（记录）/`set_universe`/
`update_universe`、`attribute_history`/`get_bars`/`get_price`/`history`
（含第 4 位置参数证券列表写法）/`get_current_data`（`data[sec].price` 等
聚宽 BarObject 属性适配）/`get_trade_days`/`is_open`/`get_all_securities`
（index=代码，全列字符串）/`get_security_info`/`normalize_code`/
`get_stock_status`/`get_extras(is_st)`、`order_*` 全系（`order_target`→
`order_to`）、`get_position(s)`/`get_open_orders`/`cancel_order`、
numpy 命名空间导出（裸 `mean`/`isnan`/`np.` 等）、`urllib2` 兼容桩、
`PerTrade`/`SubPortfolioConfig`/`OrderCost`/滑点模型类。

### 已知近似

- 日内时刻调度（9:34/11:15 等）退化为日线单 bar，订单按当日收盘价撮合
- `run_monthly` monthday 非交易日时取当月内 ≥ monthday 的首个交易日
- `get_price` 多标的 panel 模式不支持（v1 单标的）
- 行情为 rqalpha bundle 前复权口径（与聚宽 fq='pre' 基本一致）
- bundle 数据止于最新月度包（202612 包 → 数据到 2026-11-30）

### 每日持仓产物（positions.json → extracted.positions）

run 目录下的 `positions.json`（行口径 `{date, security, market_value,
weight}`，weight=market_value/total_value，零持仓残留跳过——jq 路径数量
≤0 / recorder 路径市值≤0），两条产出路径同落 job_dir：

- **jq 包装策略**（jq_compat）：runtime 每 bar 收盘相位追加持仓快照行，
  包装收尾 atexit 写执行期 cwd（子进程 cwd=job_dir）的 `positions.json`
- **rqalpha 直跑策略**（engine=rqalpha）：runner 注入 `BQ_POSITIONS_OUT`
  env 指 `job_dir/positions.json`，recorder 引导段（`recorder_bootstrap`，
  批跑直通 strategy.py 尾部自动注入）包装 handle_bar 快照
  `context.portfolio.positions`，atexit 写出；env 未设则静默跳过——
  工作台/直跑路径零影响，recorder 自身异常一律吞掉（永不改变策略行为
  与退出码）

run 成功后 runner `_merge_positions_into_extracted` 把 positions.json 合入
`extracted.json` 的 `positions` 键（文件缺失/损坏 → `[]`，不报错；
extractor 本身不改，工作台 job 路径不经此 merge）。

**存量 run 无持仓**：该产物启用前的历史 run 没有 positions——统一报告的
Brinson 归因/风险透视段对其恒 null+note「重跑后可用」；需要持仓时重跑该
run（`POST /api/batch/runs/<id>/rerun`）即可补上。消费侧见
`docs/unified-report.md`。

## REST API

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/api/batch/scan` | 扫描语料库（`source_dir`，缺省 `BATCH_SOURCE_DIR`） |
| GET | `/api/batch/strategies` | 清单（classification/folder/q 过滤，分页） |
| GET | `/api/batch/summary` | 汇总（分类计数/最新执行状态/收益分布/TOP10） |
| GET | `/api/batch/runs` | 回测结果列表（指标+状态过滤，分页） |
| GET | `/api/batch/runs/<id>` | 单条结果 |
| POST | `/api/batch/runs/<id>/rerun` | 重跑单条 |
| POST | `/api/batch/strategies/<id>/run` | 单个策略立即回测（后台） |
| POST | `/api/batch/start` | 启动批量（参数见下表：`only_failed`/`limit`/`source_dir`/`strategy_ids`/日期资金覆盖） |
| POST | `/api/batch/stop` | 停止（当前策略完成后暂停） |
| GET | `/api/batch/progress` | 批量进度（batch_state） |

### POST /api/batch/start 参数

| 参数 | 说明 |
| --- | --- |
| `strategy_ids` | 统一策略登记表 id 数组（`/api/strategies` 颁发的 uuid）：只跑该子集，**按入参顺序**执行（重复 id 去重）；与 `only_failed` 互斥、空数组拒绝；非法/不可运行/裸 jq 工作台 id 在同步前置校验即报 409（不拉后台线程、不落 batch_runs） |
| `start_date` / `end_date` | 回测区间 `YYYY-MM-DD`：非空时覆盖 `BATCH_START_DATE`/`BATCH_END_DATE`，缺省回落配置；格式或日历非法 → 400；生效区间倒置（含显式 start > 配置 end 的混合情形）→ 409 |
| `cash` | 初始资金：必须为正的有限数值（接受数字字符串，`nan`/`inf` 拒），否则 400；缺省回落 `BATCH_CASH` 配置 |

### 扫描收录迁移说明（统一策略登记表）

- 扫描收录入口统一到 `POST /api/strategies/scan`：收录的文件自动登记为
  `strategies` 表 `source=scanned` 行（统一 uuid），前端「策略管理」页以
  登记表为唯一数据源；`/api/batch/scan` 保留兼容
- `DELETE /api/strategies/<id>` 对 scanned 行仅解除登记：置
  `registry_removed=1` 墓碑、不动语料源文件；增量扫描跳过未变化文件
  **不会**让其回归，`force` 重扫（重置该行）后重新收录
- 批量回测 `strategy_ids`、模拟实盘 `strategy_uuid` 等消费方均按登记表
  uuid 引用策略

## 配置项（.env.wsgi / 环境变量）

| 变量 | 默认 | 说明 |
| --- | --- | --- |
| `BATCH_SOURCE_DIR` | `E:/BaiduNetdiskDownload` | 语料库目录 |
| `BATCH_START_DATE` | `2026-01-01` | 回测起始日 |
| `BATCH_END_DATE` | `2026-12-11` | 回测结束日（实际受 bundle 数据截止限制） |
| `BATCH_CASH` | `1000000` | 初始资金 |
| `BATCH_RUN_TIMEOUT` | `900` | 单策略超时（秒） |

## 执行特性

- 顺序执行（rqalpha 子进程各自加载 bundle，并行会成倍吃内存）；bundle
  预热后单策略约 2~5 秒，冷启动约 1~2 分钟
- 可续跑：只挑「无 success 记录」的 runnable 策略；失败/零成交可单独重跑
- **状态语义**：`success`（有成交）/ `no_trade`（零成交——指标全 0/NaN，
  橙色徽章标注，不计入收益统计，下轮自动重跑）/ `failed` / `running`
- 连续 40 个失败自动暂停（防 shim 级故障空烧）；进度实时写 `batch_state`
- job 产物与现有回测任务同布局，`/backtests/<job_id>` 详情页直接可用
  （零成交任务详情页有黄色提示框说明）
- 运行日志：结果行「日志」按钮 → run.log 尾部 512KB（执行中可自动刷新实时看）

### 兼容层关键适配（迭代沉淀）

- **延迟 initialize**：rqalpha init 阶段禁数据 API，聚宽策略常在 initialize
  取数——改到首个 bar 相位执行（日线语义等价）
- **虚拟时间**：调度函数执行时 `context.now` 呈现其注册时刻（'9:30'/'open'/
  'every_bar'→9:31），聚宽盘中时间闸门（`hour==9 and minute==30`）才能放行
- **positions/Order 适配**：closeable_amount/total_amount/price/value/amount
  别名；零持仓数值属性回退 0.0；Order.filled→filled_quantity、
  Order.status→聚宽语义（OrderStatus.held=已成交）
- **get_all_securities 类型码**：rqalpha 用 CS/ETF/INDX/LOF/Future
- **pandas 2.x 兼容**：DatetimeIndex 与 date 比较补丁、rolling_mean 等
  旧 API 垫片（仅回测子进程内生效）
- **get_trade_days** 返回 numpy datetime64 数组（.size 等聚宽数组语义）

## 代码结构

```
backtest/app/batch/
├── db.py            # batch.sqlite3 建表/事务
├── static_scan.py   # 源码分类 + benchmark/费用静态提取
├── jq_compat.py     # 聚宽 API → rqalpha 兼容运行时（子进程内）
├── wrapper_gen.py   # strategy.py 包装 + config.yml + job 元数据
├── inventory.py     # 语料库扫描入库（sha256 增量）
├── runner.py        # 批量编排（顺序/续跑/进度/熔断）
└── service.py       # 查询与后台触发
backtest/app/api/batch_api.py       # REST 层
backtest/tests/test_strategy_batch.py  # 14 个测试
```
