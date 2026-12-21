# 模拟实盘（Paper Trading）

把回测策略绑定到虚拟账户，每个交易日自动模拟交易：取当日行情 → 运行策略
`handle_bar` → 下单 → 按真实价格与费用规则撮合 → 记录持仓 / 净值 / 成交。
策略代码零修改（通过 rqalpha API shim 注入兼容实现）。

## 功能入口

- 前端：顶部导航「模拟实盘」（`/paper`），账户详情页 `/paper/:id`
- API：`/api/paper/*`（见下文）
- 数据：`<BACKTEST_BASE_DIR>/paper.sqlite3`（可用 `BACKTEST_PAPER_DB_PATH` 覆盖）

## 工作原理

```
paper_accounts ── 账户配置（策略/资金/费率/成交价模式/状态）
paper_positions ─ 当前持仓（quantity / available=T+1可卖 / avg_price）
paper_trades ──── 成交记录（逐笔费用）
paper_equity ──── 每日净值（现金/市值/总资产/收益率/基准收盘）
paper_runs ────── 运行日志（状态/成交数/策略 stdout/拒单原因）
paper_bar_cache ─ 日线行情缓存（东财/新浪，不复权）
paper_positions_daily ─ 每日持仓快照（归因/工作室消费，见下文）
```

每个交易日（默认 15:30 cron，`PAPER_TRADE_CRON` 可配）：

1. 计算待模拟区间 `(last_trade_date, 最新交易日]`（交易日历以基准指数
   000300.XSHG 的日线推断）
2. 恢复账户状态 → 注入 rqalpha shim → exec 策略 → `init` 一次
3. 逐日：T+1 交收 → `handle_bar(context, bar_dict)` → 订单按当日收盘价
   （或开盘价模式）撮合 → 单事务原子落库（成交/持仓/净值/现金）
4. 当日行情未发布或逢节假日 → 本次 run 记为 skipped，`last_trade_date`
   不动，下次运行自动补上（自愈）

新账户创建后默认立即后台「补跑」：从起始日期逐交易日模拟到最新行情，
恢复完整净值曲线。停机期间错过的交易日由启动补跑（`PAPER_CATCHUP_ON_STARTUP`）
或手动「立即运行」补齐。

## 每日持仓快照（paper_positions_daily）

每日收盘结算的持仓快照，统一报告的归因（Brinson）/组合工作室（风险透视）
段与持仓 tab 的数据源（消费侧见 `docs/unified-report.md`）。

- 表结构：`(account_id, trade_date, order_book_id)` 主键 +
  `quantity / value / weight`；`value = quantity × 当日收盘估值价`
  （close_map 缺价退 avg_price，与 mark_to_market 估值语义一致——
  `price_mode='open'` 账户也按估值口径计值，非撮合价）；
  `weight = value / total_value`（total_value ≤ 0 → 0）
- **写入时机**：daily 进程内结算路径（`engine._persist_day`）在重写
  `paper_positions` 之后的**同一事务**内写入（读当日终态；replace_into
  幂等，同日重写覆盖不产生重复行）；无持仓日不写任何行
- **写入路径限制**：仅 daily 进程内路径写——jq_replay（jq 格式策略账户，
  rqalpha 子进程重放）与盘中 runner（minute/tick，含 15:00 收盘结算）
  **不写**该表 → 这两类账户在统一报告中持仓相关段恒 null+note、持仓
  tab 隐藏
- **不回填历史**：建表（应用启动 `init_paper_database`，CREATE TABLE IF
  NOT EXISTS）之前的日期无行；老账户只能从启用日起逐日累积
- 账户删除时级联清理（`service.py` 与 paper_positions 同事务）

## 撮合规则

| 规则 | 默认值 | 说明 |
| --- | --- | --- |
| 成交价 | 当日收盘价 | `price_mode='open'` 时为当日开盘价（接近原 QMT 策略 09:30 开盘撮合） |
| 佣金 | 万 3，最低 5 元 | 买卖双向，账户级可配 |
| 印花税 | 0 | 仅卖出；股票策略建议 0.0005（ETF 为 0） |
| 滑点 | 0 bp | 买入价上浮 / 卖出价下调，账户级可配 |
| T+1 | 开启 | 当日买入次日可卖（`available` 字段，每日交收） |
| 整手 | 100 股 | 买入向下取整；资金不足自动缩减到可负担最大整手 |
| 停牌/无行情 | 拒单 | 当日无 bar 的标的不下单，原因记录在运行日志 |

不模拟：涨跌停、集合竞价、分红除权（行情为不复权价格，ETF 基本无影响；
股票策略长期持有需注意除权跳变）。

## 策略兼容性

策略文件与回测完全相同（`from rqalpha.api import *` + `init` + `handle_bar`）。
shim 覆盖的 API：

- 下单：`order_shares` / `order_value` / `order_percent` / `order_target` /
  `order_target_value` / `order_target_percent`
- 查询：`get_position` / `get_positions` / `history_bars`（仅 `1d`）/
  `context.now` / `context.portfolio`（cash / total_value / positions）/
  `bar_dict[obid]`（open/high/low/close/volume/total_turnover）
- 其它：`plot`（no-op）/ `update_universe`（no-op）

语义差异（相对 rqalpha 回测）：

- `init` 在每次 run 开始时调用一次（补跑模式下 context 跨日保持，与回测一致；
  每日定时运行为单日 run，`init` 每天重新执行——策略应保证 `init` 幂等）
- 调用未覆盖的 rqalpha API 会报错并记录在运行日志中

数据依赖：策略内通过 `BACKTEST_APP_ROOT` import 平台 service 层取数的方式
（如 `EtfNavService`）在模拟实盘中同样可用（进程内直接调用）。ETF 折价轮动
策略需要候选池/净值数据集覆盖模拟区间（数据管理 → ETF数据 页重建）。

## REST API

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/paper/accounts` | 账户列表（含概览：总资产/收益/持仓数/最近运行） |
| POST | `/api/paper/accounts` | 创建账户（payload 见下，`auto_run` 默认 true，立即后台补跑） |
| GET/DELETE | `/api/paper/accounts/<id>` | 详情 / 删除（级联清理） |
| POST | `/api/paper/accounts/<id>/pause` \| `/resume` | 暂停 / 恢复 |
| POST | `/api/paper/accounts/<id>/run` | 手动触发（后台执行，body 可传 `date`） |
| GET | `/api/paper/accounts/<id>/positions` | 当前持仓（附缓存最近收盘价） |
| GET | `/api/paper/accounts/<id>/trades` | 成交记录（分页） |
| GET | `/api/paper/accounts/<id>/equity` | 净值曲线 |
| GET | `/api/paper/accounts/<id>/runs` | 运行日志（含策略输出） |

创建账户 payload 示例：

```json
{
  "name": "ETF折价轮动-实盘模拟",
  "strategy_id": "etf_discount_rotation",
  "initial_capital": 1000000,
  "start_date": "2026-11-24",
  "price_mode": "close",
  "commission_rate": 0.0003,
  "min_commission": 5,
  "stamp_tax_rate": 0,
  "slippage_bp": 0,
  "t_plus_one": true,
  "lot_size": 100,
  "benchmark": "000300.XSHG",
  "auto_run": true
}
```

策略定位与执行模式字段：

| 字段 | 说明 |
| --- | --- |
| `strategy_uuid` | 统一策略登记表 id（`/api/strategies` 颁发），与旧 `strategy_id` 二选一、优先生效。扫描收录（corpus）策略创建账户时自动物化 jq 包装体（`strategies/jq_<ref_id>.py`，复用批量回测的包装生成）并按 **jq_replay** 路径逐日重放——聚宽格式策略因此可直接加入模拟实盘 |
| `execution_mode` | `daily` / `minute` / `tick`，默认 `daily`。minute/tick 由盘中 runner 执行：supervisor（60s 轮询、flock 单实例）在拉起窗口 09:10–15:00 内自动拉起 `python -m app.paper.runner --account <id>` 子进程，09:15–09:30 observe-only、09:30–11:30 / 13:00–15:00 撮合、15:00 收盘结算、15:30 优雅退出、15:45 兜底清理；心跳 90s 超时自动 respawn（分钟模式干跑重放恢复状态） |
| `minute_interval` | 分钟 K 线间隔（1/5/15，其余值拒），minute 模式生效 |
| `window_start` / `window_end` | 盘中执行窗口 `HH:MM`，默认 `09:15` / `15:30` |
| `snapshot_interval_sec` | 盘中快照间隔（秒），默认 5（最小钳位 3 秒），tick 模式生效 |

## 配置项（.env.wsgi）

| 变量 | 默认 | 说明 |
| --- | --- | --- |
| `PAPER_TRADE_CRON` | `30 15 * * 1-5` | 每日模拟 cron（工作日 15:30，收盘后行情已更新） |
| `PAPER_CATCHUP_ON_STARTUP` | `true` | 启动时后台补跑错过的交易日 |
| `BACKTEST_PAPER_DB_PATH` | `<BACKTEST_BASE_DIR>/paper.sqlite3` | 数据库路径 |
| `PAPER_INTRADAY_ENABLED` | `false` | 盘中引擎总开关（false 时 supervisor 不拉起任何 runner）。默认关是安全红线——常驻 gunicorn 开发机不得自动拉起盘中 runner，需要时显式 env `true` 开启 |
| `PAPER_INTRADAY_SUPERVISOR_INTERVAL` | `60` | supervisor 轮询间隔（秒） |
| `PAPER_RUNNER_HEARTBEAT_TIMEOUT` | `90` | runner 心跳超时（秒），超时 kill + respawn |
| `PAPER_CONSECUTIVE_ERROR_LIMIT` | `20` | 策略连续错误 N 次自动暂停账户 |
| `PAPER_MINUTE_RETENTION_DAYS` | `5` | 分钟缓存/盘中净值保留天数 |
| `PAPER_TICK_HANDLE_BAR_INTERVAL_SEC` | `60` | tick 模式 rqalpha handle_bar 节流间隔（秒） |

Docker 部署侧：以上 PAPER_* 键已由 docker-compose.yml 透传入 backend
容器（默认值与本表一致），在仓库根 `.env` 设置即生效；
`PAPER_INTRADAY_ENABLED` 默认关的安全红线两侧相同。

## 行情数据源

日线（不复权）：新浪主源（`quotes.sina.cn` getKLineData，scale=240，
最多 1023 根 ≈ 4 年）→ 东装备源（`push2his.eastmoney.com`，范围查询不限
历史）。东财连续失败 5 次后本实例熔断（部分网络环境下东财不可达）。
抓取按窗口摊薄：单日缓存未命中时抓取 [前60天, 后10天] 整体入缓存。

## 代码结构

```
backtest/app/paper/
├── db.py            # 建表 / 事务 / 路径
├── data_provider.py # 日线行情 + 缓存 + 交易日历
├── broker.py        # 虚拟撮合（费用/T+1/整手/滑点）
├── rqalpha_shim.py  # rqalpha.api 兼容注入
├── engine.py        # 每日模拟引擎（补跑/单日/落库）
└── service.py       # 账户 CRUD 与查询
backtest/app/api/paper_api.py   # REST 层
backtest/tests/test_paper_trading.py  # 16 个单元/集成测试
```

调度接入：`market_data/scheduler.py` 的 `init_paper_scheduler()`（与行情
cron 共用 APScheduler 单例，任务 id `paper_daily`，互不清除）。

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
