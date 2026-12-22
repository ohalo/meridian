# 设计：48 条策略生成 → 两段回测 → Top10 模拟盘

日期：2026-12-22
状态：已与用户确认（排名标准=收益为主+回撤门槛；标的=ETF+个股混合；两段回测；48 条含参数变体）
执行目标实例：http://192.168.3.167:8088（NAS，Flask 后端 AUTH_ENABLED=false）

## 背景与目标

用户已清空线上策略库（`/api/strategy-files`、`/api/runs` 均为 0）。需要：
逐条生成候选策略 → 在系统内回测 → 选出收益率最高的前 10 条 → 逐条开模拟实盘账户。

## 关键事实（已验证）

- 策略 = RQAlpha 源码（`init(context)` + `handle_bar(context, bar_dict)`，`from rqalpha.api import *`）
- 创建：`POST /api/strategies {"name","code"}`（统一注册表，返回 uuid）；`POST /api/strategies/<id>/compile` 为编译闸门
- 回测：`POST /api/runs {strategy_id,start_date,end_date,cash,benchmark,frequency:"1d"}` → `job_id`；
  轮询 `GET /api/runs/<job_id>`，结果 `GET /api/runs/<job_id>/result`（`summary.total_returns` 为小数收益率，
  另有 `annualized_returns/max_drawdown/sharpe/win_rate`）；900s 超时；同参数 30s 幂等窗口
- 模拟盘：`POST /api/paper/accounts`（strategy_uuid，auto_run 自动补跑；APScheduler cron 工作日 15:30；
  价格源腾讯/东财/新浪不复权日线；T+1、整手、佣金/印花税可配）
- 数据：RQAlpha 免费 bundle 日线，截至 **2026-11-30**；股票 5542、基金 2792、期货 11206；
  模拟盘价格源支持股票/ETF，**不支持期货**；回测频率仅 1d
- 约束（AGENTS.md）：不重建/重启 Docker 容器；Git 提交身份 `bloom8262`

## 方案决策

- **执行方式 A（选定）**：本地驱动脚本循环调用 `/api/runs`（并发 2），自带台账与重试；
  备胎 B：内置 `/api/batch`（jq 语料场景接线，runnable 校验有不确定性，A 受阻时切换）；C 本地回测排除
- 备选排名标准（用户已选"收益为主+回撤门槛"）

## 策略生成（48 = 24 族 × 2 参数变体）

- ETF 组 24 条（12 族）：双均线择时(510300)、宽基动量轮动(510300/510500/159915/588000)、
  趋势+货币ETF防御(510300 vs 511880，200d/60d)、行业动量轮动(512880/512010/516160)、
  布林波段(510050)、MACD 择时(510500)、RSI 均值回归(510300)、网格(510300)、
  唐奇安突破(510050)、ATR 追踪止损(159915)、黄金/股票相对强弱(518880 vs 510300)、低波动防御(510300 vs 511010/511880)
- 个股组 24 条（12 族），蓝筹池 10 只：600519/000858/601318/600036/600900/601899/002594/600276/601012/300750；
  族：截面动量轮动、双均线、RSI 超卖反弹、布林下轨、量能突破、海龟、ATR 追踪、均值回归、
  新高动量、低波动选股、趋势+固定止损、量价齐升
- 命名：`S<族号>-<组>_<族>_<变体>`（如 `S07-ETF_RSI2_510300`）
- 代码规约：取数前检查 `history_bars` 长度（新上市标的如 588000 需 2020-10 后才有数据）；
  只做多、不杠杆；每族 2 个变体只差参数
- 入库前逐条过 `/compile`，编译失败按 diagnostics 修复（每族最多重试 2 次）

## 两段回测与排名

1. 主回测（样本内）：2019-01-01 ~ 2024-12-31，cash=100000，benchmark=000300.XSHG，freq=1d
2. 样本内过滤：FINISHED ∧ max_drawdown≤0.35 ∧ 成交笔数≥10 → 按 `total_returns` 取前 24
3. 样本外复测：2025-01-01 ~ 2026-11-30（bundle 截止），过滤 max_drawdown≤0.35 ∧ 成交≥5
4. Top10：按**样本外** `total_returns` 排序；同族最多 3 条，不足顺延
5. 排名表含：样本内/样本外收益率、年化、回撤、Sharpe、胜率、成交笔数

## 模拟实盘（10 账户）

`POST /api/paper/accounts`：每账户 10 万，`start_date=2026-12-01`（auto_run 补跑），
execution_mode=daily、price_mode=close、commission_rate=0.0003、min_commission=5、
stamp_tax_rate=0、t_plus_one=true、lot_size=100、benchmark=000300.XSHG、auto_run=true；
账户名 `纸面-<策略名>`。

## 错误处理

- 编译失败 → diagnostics 修码重传；回测失败 → `GET /runs/<id>/log?tail` 分类：代码 bug 修一次重试；
  数据缺失 → 该标的换替代代码；单策略≤2 次重试，仍败标记 failed 不阻塞
- API 连续 3 次不可达 → 中止、报告，绝不动 NAS 容器
- 幂等窗口：重跑同参数间隔 >30s

## 验证与产出

- 抽查 1 条策略：equity 曲线末值与 `total_returns` 单位一致性
- 手动 `POST /accounts/<id>/run` 触发 1 个模拟账户验证成交与取价，再交 cron
- 台账：`ops/strategy-sweep/ledger.json`（策略→uuid→job→指标）+ `results.csv` + 最终排名表
- 汇报：聊天内 Top10 表 + 模拟盘账户清单

## 范围外

- 不修改后端/前端代码，不改 compose/env，不重启容器；不做参数寻优（仅固定 2 变体/族）；
  不接入真实券商
