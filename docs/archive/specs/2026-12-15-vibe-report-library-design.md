# 报告库 + 完整报告原生化（vibe-trading 报告体系移植）设计

日期：2026-12-15　状态：已与用户逐节确认定稿

## 1. 背景与目标

vibe-trading（本地 `~/workspace/vibe-trading`，:8899）的「回测报告库」
（`/reports` 列表 + `/runs/<id>` 完整报告）体验很好，用户要求在 legacy-app 内
**原生实现**同等能力，覆盖其全部板块：研究仪表盘、图表、绩效报告、交易、持仓、
归因分析、组合工作室、运行卡片、token 用量、代码。

legacy-app 已有统一报告雏形：`components/RunReport.vue`（vibe 风格单页，
净值/回撤/滚动夏普/日收益分布/交易/指标）+ `api/report.js` 三源 adapter
（job/batch/paper）+ `/reports/:source/:id`。本设计将其升级为 tab 式完整报告，
并补齐 vibe 的高级板块。

### 已确认的决策

| 决策点 | 结论 |
| --- | --- |
| 实现形态 | **全部 legacy-app 原生**，不 iframe vibe；交互形态照搬（tab + 缺数据降级） |
| B 类数据地基 | **做**：batch runner 落盘每日持仓/目标权重（历史 run 需重跑补数据） |
| 增强项 | 全选：token 用量（agent 任务解析）、蒙特卡洛验证、K 线+买卖点图、运行卡片 |
| token 用量归属 | 展示在 **agent 任务详情**（AgentTasks.vue），报告页不塞 token |
| 对比页（vibe /compare） | 本期不做 |

## 2. 现状关键事实（调研结论）

- vibe 报告无数据库：`GET /runs` 扫 run 目录产物拼装（`runs_routes.py`）；
  归因/组合工作室均为**请求时现算**纯函数（`attribution_core.py` 887 行、
  `risk_xray.py`、`rebalance_notes.py`），输入仅为 run 产物
  （equity/trades/positions/target_positions/ohlcv/config/metrics）。
- vibe 组合工作室 = risk_xray（HHI/有效 N/波动/回撤 episodes/尾部/相关性）+
  调仓笔记（目标→实际权重漂移、换手、执行证据）两个产物的可视化，**不是**
  调仓模拟器。
- vibe 归因 = 基准 OLS 回归（beta/alpha/t/R²、60 日滚动）+ Brinson
  三因子（allocation/selection/interaction；symbol|asset_class|invested_cash
  三模式）+ 累计曲线；行业映射在线解析 + 缓存。非 Barra 多因子。
- vibe token 统计是 LLM agent 会话产物（`llm_usage.json`）；legacy-app 的
  嵌入式 agent 任务 `~/.legacy-app/agent_tasks/<id>.jsonl` 已逐行落盘 Claude
  Code stream-json，`result` 事件本身带 usage/total_cost_usd，**只差解析入库**。
- legacy-app run 产物 `extracted.json` = summary/equity{dates,nav,returns,
  benchmark_nav}/trades——**无每日持仓、无目标权重、无 ohlcv**；
  paper 持仓仅当前快照无历史。rqalpha 侧行业数据可复用 jq_local_data（申万，
  本地 SQLite + akshare 回源）。
- agent 任务 meta 为文件制 JSON（非 DB），现无任何 token/cost 字段。

## 3. 数据地基：每日持仓落盘

- **batch runner**：每个交易日向 run 目录写
  `positions.csv`（date × symbol 实际市值权重宽表）与
  `target_positions.csv`（下单后目标权重）；
  - jq 包装策略：jq_compat 日终事件钩子收集（与日线派发同循环，零额外撮合）；
  - 原生 rqalpha 策略：rqalpha 事件监听（portfolio 更新后采集）；
  - `extractor.py` 扩展：`extracted.json` 新增 `positions` /
    `target_positions`（结构同 equity：列式 + 日期序列）。
- **paper**：每日结算事务内同步写 `paper_positions_daily`
  （account_id/date/symbol/weight/quantity/value）；未来盘中 runner（见
  `2026-12-15-unified-strategy-paper-intraday-design.md`）可加分钟级快照，
  本期只日线。
- **降级规则**：无持仓产物的历史 run → 持仓/Brinson/组合工作室 tab 隐藏
  （带「重跑此 run 以获得持仓分析」提示，对齐 vibe null+note）；重点 run 用
  现有 rerun 补数据。

## 4. 归因分析（后端请求时现算）

新纯函数模块 `app/report/attribution.py`（移植 vibe attribution_core，仅依赖
numpy/pandas），API `GET /api/reports/<source>/<id>/attribution`：

- **factor**：策略日收益 vs 基准 OLS——beta/alpha/t 统计/R²、60 日滚动
  beta/alpha；基准取 equity 自带 benchmark_nav（paper 用基准指数收盘推断）。
- **brinson**：依赖 §3 持仓 + 行业映射（`app/report/industry.py`：
  jq_local_data 申万成分 + 进程内缓存）；三因子分解满足可加性
  （allocation+selection+interaction = 超额收益，作为单测不变量）。
- **cumulative**：组合 vs 基准 vs active 累计曲线。
- 各 section 独立降级：缺输入置 null + note，整体不 500。

## 5. 组合工作室（移植 risk_xray + rebalance_notes）

`app/report/risk_xray.py` + `app/report/rebalance_notes.py`（纯 pandas）：

- Risk X-ray：平均持仓篮子 HHI 集中度、有效持仓数、年化波动、最大回撤与
  episodes、尾部风险（CVaR）、相关性矩阵热力。
- 调仓笔记：逐调仓日目标→实际权重漂移、换手率、成交执行证据
  （目标 vs 实际差异 + 拒单原因关联）。
- API `GET /api/reports/<source>/<id>/studio`；无持仓产物 → null + note。

## 6. 验证（Monte Carlo / bootstrap / walk-forward）

`app/report/validation.py`：输入净值序列即可（batch/job/paper 三源通吃）——
MC 随机重排路径分位带、bootstrap 夏普/回撤置信区间、walk-forward 分段稳健性；
**固定随机种子保证可复现**。API `.../validation`。

## 7. 图表：K 线 + 买卖点

- `GET /api/reports/<source>/<id>/ohlcv?symbol=`：按 run 区间回源行情
  （MariaDB 行情库 / rqalpha bundle / paper_bar_cache，按数据可用性回退），
  返回日 K + 该 symbol 的成交标记（价格/数量/方向/日期）。
- 图表 tab：echarts K 线 + 前端本地算均线（MA5/20/60）+ 买卖点三角标记；
  持仓/交易 tab 点标的即跳转。

## 8. 运行卡片（legacy-app 版）

`GET /api/reports/<source>/<id>/card` 组装现有元信息：

```
run 概要（来源/策略名/引擎风格/状态/耗时） · 数据区间/基准/初始资金/费率
· 可复现性：策略源码 sha256（strategy_versions / 工作台文件哈希）
· 运行时警告：jq_compat 记录的未覆盖 API、日线近似项、拒单摘要
· 产物清单（extracted.json 键 + 大小）
```

（vibe 的 model provenance/prompt 字段属 LLM 运行时，legacy-app 版不硬造。）

## 9. token 用量（agent 任务侧）

- `app/agent/runner.py`：任务收尾解析 stream-json `result` 事件
  （input/output/cache_read/cache_creation tokens、total_cost_usd、model、
  duration）→ 写入任务 meta JSON（幂等，重启后可补解析存量任务）。
- `GET /api/agent/tasks/<id>` 返回 usage 字段；`AgentTasks.vue` 详情加
  token/费用面板（含模型名、耗时）。
- 报告页无 token tab；vibe 会话用量仍在 vibe UI 查看。

## 10. 报告库列表页

- 后端 `GET /api/reports`：三源聚合（batch_runs / 工作台 jobs / paper 账户），
  统一 schema `{report_key, source, name, strategy_name, status, period,
  metrics{total_return, sharpe, ...}, created_at}`，统一分页 + source/status/q
  过滤 + 时间排序。
- 前端新导航「报告库」（`/reports`，vibe 风格列表：指标胶囊、状态徽章、
  「打开完整报告」→ `/reports/:source/:id`）。

## 11. 前端：完整报告 tab 化

`RunReport.vue` 重构为 tab 容器（保留 Hero/KPI 头部）；tab 可见性由 adapter
capability 标志驱动：

| tab | batch | job | paper |
| --- | --- | --- | --- |
| 研究仪表盘（KPI+月度热力图+年度收益+分布） | ✅ | ✅ | ✅ |
| 图表（净值/K线买卖点） | ✅ | ✅ | ✅(K线限持仓集) |
| 绩效报告（tearsheet：月度收益、胜率、盈亏比、年化分解） | ✅ | ✅ | ✅ |
| 交易（筛选/导出 CSV） | ✅ | ✅ | ✅ |
| 持仓（时间序列权重堆叠 + 最新持仓） | 新 run ✅ | 新 run ✅ | ✅(§3 起) |
| 归因分析（回归 + Brinson + 累计） | ✅/Brinson 需持仓 | 同 | 同 |
| 组合工作室 | 新 run ✅ | 新 run ✅ | 同 |
| 运行卡片 | ✅ | ✅ | ✅ |
| 验证（MC/bootstrap/WF） | ✅ | ✅ | ✅ |
| 代码（策略源码 + 版本历史） | ✅ | ✅ | ✅ |

 tearsheet 计算移植为前端 utils（`lib/tearsheet.js`，对齐 vibe tearsheet.ts）。

## 12. 后端形态

```
backtest/app/report/
├── attribution.py     # 回归 + Brinson + cumulative（纯函数）
├── industry.py        # 申万行业映射（jq_local_data + 缓存）
├── risk_xray.py
├── rebalance_notes.py
├── validation.py      # MC/bootstrap/walk-forward（固定种子）
└── aggregate.py       # /api/reports 三源聚合
backtest/app/api/report_api.py    # REST 层（薄）
```

计算与 API 分离，全部可单测；`extractor.py`/runner 落盘为唯一数据新增面。

## 13. 测试策略

- 持仓落盘：jq 策略 / 原生 rqalpha / paper 三条路径产物结构与撮合一致；
  权重列和 ≈ 1（现金腿单独验证）。
- Brinson 可加性：三因子之和 = 超额收益（构造 3 标的 2 行业 fixture）。
- 回归归因对已知合成序列的 beta/alpha 正确性；验证模块固定种子输出确定。
- agent usage 解析：样本 stream-json（含 cache/reasoning 字段）→ meta 正确；
  存量任务补解析幂等。
- 列表聚合：三源分页/过滤/排序；空源不报错。
- tab 降级：缺持仓产物时 Brinson/studio/持仓 tab 隐藏且页面不报错。
- 回归：现有三源报告页、批量重跑、paper 每日结算不受影响。

## 14. 交付顺序（一份 spec 内 5 个可独立合入阶段）

1. **持仓落盘**（runner 两路径 + paper_positions_daily + extractor 扩展）。
2. **归因后端**：回归（立即可用）→ Brinson（依赖 1）→ studio → validation。
3. **报告页 tab 化** + 仪表盘补强 + tearsheet + 持仓 tab。
4. **图表 tab（K 线+买卖点）+ 运行卡片 + agent token 面板**。
5. **报告库列表页**（聚合端点 + 前端）。

阶段 2 完成后回归归因对全部存量 run 即可用（不依赖重跑）。

## 15. 明确不做（YAGNI）

- 报告对比页（vibe /compare）。
- Barra/多因子风险模型归因（vibe 亦无）。
- 组合工作室的调仓模拟/权重编辑（vibe 该 tab 本就是可视化）。
- 分钟级持仓落盘（等盘中引擎 spec 落地后再议）。
- 历史 run 自动重跑补数据（提供手动重跑入口即可）。
