# vibe-trading × 子午 Meridian 集成设计

> 2026-12-15 设计定稿。决策：**统一使用 Claude Code 配置的大模型**（claude-cli provider，
> 不部署本地模型）/ 本地 Mac 原生部署（无 Docker，uv 路径）/ P0-P2 全量。

## 1. 定位与互补

| | vibe-trading (HKUDS, MIT, Python 3.11+) | meridian (Python 3.10 + rqalpha) |
|---|---|---|
| 角色 | **大脑**：LLM 多智能体研究（31 预设团队/Desk）、alpha 库基准（478 因子含 gtja191）、自然语言交互 | **A股底座**：rqalpha 引擎、聚宽语料批量回测（698 文件）、paper trading、指标入库 |
| 形态 | FastAPI :8899 + React 19 UI + CLI + 81 MCP 工具（server）+ external MCP client（`mcp_<server>_<tool>`） | Flask :54321 + Vue :8088 + Jupyter |
| A股数据 | 25 源回退链（tencent→eastmoney→baostock→akshare→tushare→`local:` CSV/Parquet/DuckDB）+ 29 中国市场工具（龙虎榜/北向/两融/公告/PIT/问财/EDB…） | rqalpha bundle + akshare 缓存 + 聚宽语料 + 美股库 |
| 扩展 | user-created skills、agent 生成回测代码（沙箱 `VIBE_TRADING_ALLOWED_RUN_ROOTS`；`VIBE_TRADING_BASH_POLICY=python-only` 下可跑 python → 能调 REST） | REST API（batch/paper/backtest/market_data） |

**硬约束**：Python 3.11+ vs 3.10（rqalpha）→ 必须进程隔离，禁止 in-process 合并。
**数据真源原则**：A股回测指标以 meridian 为准；vibe 自带数据源仅供 agent 研究参考。

## 2. 部署形态（本地 Mac，无 Docker）——已按实测落地

- **vibe-trading 0.1.20**：codeload tarball 获取源码（github git 协议被墙）→ `~/workspace/vibe-trading`（pinned checkout，frontend 已构建 dist）
  - venv：仓库内 `.venv`（uv + 清华镜像装 requirements-lock.txt；`~/.local/share/uv` 被安全钩子挡读写）
  - 启动：`~/workspace/vibe-trading/start-serve.sh`（`:8899` 单端口 UI+API；带 iframe 嵌入开关；必须 `-c "import api_server; serve_main(...)"` 形式——直接跑脚本/`-m` 都因模块名注册问题炸 register_runs_routes）
  - 状态目录：`~/.vibe-trading/`（.env / agent.json / sessions / runs）
  - `uv tool install` 的 pip 版仍在（~/.local/bin/vibe-trading），但 serve 从仓库源码跑（repo_root 才能找到 frontend/dist）
- **LLM（2026-12-15 最终决策）**：**统一使用 Claude Code 配置的大模型**——claude-cli provider（claude CLI v2.1.104 已就位）。vibe-trading 调 `claude -p` 自动继承 Claude Code 自身的模型/网关配置，无需单独配 key，与主会话同模型；上游文档工具调用可靠性最高档
  - 注意事项（上游文档）：该 provider 下 Base URL/temperature/MAX_RETRIES 不生效；TIMEOUT_SECONDS 自动 ≥600s/决策；`VIBE_TRADING_BASH_POLICY`/`CLAUDE_CLI_BASH_POLICY` 控制 bash 沙箱前缀
  - **Ollama 不部署**（brew 安装已中止、无残留；用户决策：统一 Claude Code 大模型，不做本地模型部署）
- **NAS/Docker 路径**（后续）：NAS 恢复后按上游 docker-compose.yml 加服务（127.0.0.1:8899 + 命名卷 + env_file），本设计的通道不变

## 3. 集成通道

### 通道 A：UI 入口（P0）
- 前端导航「AI 研究」→ vibe-trading Web UI（:5899 dev 或 :8899）；一期新窗口直连，二期 nginx/反代 + 鉴权桥
- SSE（`/sessions/{id}/events`）若走反代需 `proxy_buffering off`

### 通道 B：数据桥（P1）
- 导出器（meridian 侧脚本）→ 共享目录 `~/workspace/meridian/shared/vibe-data/`：
  - `market.duckdb`（日线行情，复权口径标注）/ `batch_summary.duckdb`（batch_runs 指标摘要）/ `corpus.csv`（语料清单：id/name/classification/source_path）/ `README.md`（schema）
- vibe 侧：`local:` 前缀数据源直读；agent 可查行情/批量结果做研究
- 反向：agent 产出（策略提案/报告）写 `shared/vibe-data/proposals/` → meridian batch scan 可摄入

### 通道 C：工具化闭环（P2）
- **C1 vibe→meridian（agent 驱动回测）**：agent 生成 python（bash policy 允许）→ docker/host 网络调 meridian REST（`POST /api/batch/start`、`/api/batch/runs`、`/strategies/<id>/run`、paper API）。配套：内部服务 token（backend 新增 `VIBE_SERVICE_TOKEN` + `/api/internal/*` 校验）+ vibe skill/系统提示注入 API 用法
- **C2 meridian→vibe（AI 分析按钮）**：backend 新增 `app/api/vibe_api.py`（代理 vibe HTTP API：POST /sessions → messages → events/runs）；前端批量失败列表行加「AI 分析」→ 失败上下文喂 agent → 回显诊断报告
- **C3 meridian-mcp**：backend 新增 stdio MCP server（`app/mcp_server.py`：batch_start/batch_status/rerun_strategy/paper_*/market_data 工具）——注册为 vibe-trading external MCP（机制已确认存在：`mcp_<server>_<tool>` 命名；配置入口待从安装包源码定位），同时可供 Claude Desktop 等任意 MCP 客户端

## 4. 分期

| 期 | 内容 | 验收 |
|---|---|---|
| P0 | Ollama + vibe-trading 安装、provider 配置、serve 起服务、前端入口、冒烟 | Web/CLI 问 A股问题能答（数据源连通） |
| P1 | DuckDB 导出器 + 共享目录 + `local:` 源接入 + 语料清单 | agent 能读到 meridian 行情与批量结果 |
| P2 | 内部 token + C1 skill 注入 + C2 vibe_api 模块与「AI 分析」按钮 + C3 meridian-mcp | agent 能驱动批量回测并拿回指标；失败策略一键 AI 分析 |
| P3 | 定时 playbook（失败周报）、策略提案流水线、paper 联动 | 持续迭代 |

## 5. 安全边界

- 不接券商/实盘（trading_* 工具禁用；mandate gate 不开）
- 沙箱 run roots 限定 `shared/` 下；agent 可执行 python 但无宿主敏感目录
- backend 对 vibe 暴露面 = 内部 token 的受限端点（batch 启停/rerun、paper 读、行情读）
- API_AUTH_KEY（vibe 对外）与 OLLAMA 仅绑定 127.0.0.1
- LLM key/本地模型：Ollama 路径无外部 key 泄露面

## 6. 风险

1. ~~本地模型工具调用质量~~ → 统一 Claude Code 配置模型（工具调用最可靠档，不部署本地模型）
2. **Node 22.18 < 22.22**（vibe frontend engines）→ 验证软/硬约束；备选 CLI+API 先行
3. 上游迭代快 → pin 版本（uv tool 锁定），升级走 `vibe-trading update` 节奏自定
4. 双数据源价格不一致 → 真源原则已约束（回测指标以 meridian 为准）
5. 本地资源竞争（Ollama 19GB + 后端 + 批次并发）→ 模型档位与批次错峰

## 7. 实施记录

- 2026-12-15：设计定稿；Ollama（brew）与 vibe-trading-ai[ashare]（uv, py3.12）安装中；批次 only_failed 重跑并行进行
- 2026-12-15：provider 最终决策——**统一 Claude Code 配置的大模型**；Ollama 安装中止（无残留）。实施中修正：claude-cli provider 实测不可用（Claude Code 为宿主托管，独立 `claude -p` 无登录态）→ 改**直连用户网关**（192.168.3.168:8000，OpenAI 协议 `/v1`）+ 模型 `Qwen4-35B-A3B-oQ4e-mtp`（与 Claude Code 同网关同模型，达成「统一」语义）
- 2026-12-15：**P0 完成（端到端冒烟通过）**——vibe-trading 0.1.20 仓库 checkout（codeload 获取，github git 协议被墙）+ 前端生产包构建 + 仓库内 venv（清华镜像）；serve :8899 单端口（UI+API）；**meridian-mcp 注册进 `~/.vibe-trading/agent.json`（mcp_servers 块）并实测生效**——agent 自主调用 `mcp__meridian__batch_status` 返回真实批次数据；`_normalize_symbol` 修 .SH/.SZ→.XSHG/.XSHE（agent 用交易软件后缀惯例）；agent 优雅降级能力验证（MCP 行情未命中时自动切自带 tencent 源）
- 2026-12-15：**iframe 嵌入打通**——security.py 本地补丁（`VIBE_TRADING_ALLOW_FRAME_EMBED` 开关，默认上游 DENY 不变）+ `VIBE_TRADING_CSP_REPORT_ONLY=1`，`start-serve.sh` 启动脚本固化；前端「AI 研究」入口（nav + /vibe + VibeResearch.vue）就绪
- 2026-12-15：**C1/C2 激活（gunicorn 已重启，用户确认）**——`/api/vibe/*`（health 实测 ok）+ `/api/internal/*`（token 鉴权实测 401/200 正确）；**C2 E2E 验证通过**：批量页「AI 诊断」链路（analyze-failure → vibe 会话 → thread 轮询）对真实失败策略「03 机器学习多因子」15s 给出正确诊断（数据限制分类）；MCP 工具集扩至 **13 个**（新增研究工具 get_strategy_source / failure_clusters / fundamentals_query / paper_overview + 写工具 trigger_batch / trigger_rerun_strategy / batch_stop，全部真实库冒烟通过）
- 2026-12-15：**only_failed 选择语义修复**——旧语义「曾失败且从未成功」漏掉「曾成功后又失败」的策略（129 个最新失败只选中 116）；新语义 =「最新 run 为 failed」（TDD：test_select_strategies_latest_failed_after_past_success）。补充批次 `20261215151942` 用新语义重跑全部 84 个最新失败（含漏网 13 个）
- 2026-12-15：方向确认（用户）——**vibe 为主界面，meridian 为 A股引擎服务**；后续：单策略自定义参数回测（run_single_backtest，需从 backtest_api 抽服务函数）、vibe 研究产物反向桥（低优）
- 2026-12-15：**AI 自修复闭环建成并实测**（用户提出「诊断→改代码→自验证→覆盖/纠系统问题→版本历史」）：
  - 版本库：`strategy_versions` 表 + `batch_strategies.active_version`（迁移幂等）；`app/batch/versions.py`（apply/list/get/effective_source）；修复代码入 `.local_storage/strategy_versions/<id>/vN.py`，语料原始文件只读不动；应用修复时 static_scan 重扫刷新分类/特征
  - 写路径：`POST /api/internal/strategies/<id>/fix`（token）→ MCP `apply_strategy_fix`；runner run_one 读生效源码（版本>0 → 版本文件）
  - MCP 工具 17 个（新增 apply_strategy_fix / list_strategy_versions / get_strategy_version / get_run_log）；skill 文档写入闭环流程
  - 实测：策略 66 apply→v1 入库→重跑→**success**；边界：平台代码（jq_compat）人在环（agent 出提案、人 review 走 git）
  - 残余失败终谱（补充批次 84：2 成功/78 失败/4 无成交后最新仍失败 77）：~31 硬限制（read_file 附件 6、fundamentals 专业字段 12、Panel 3、inout_cash 3、minute/tick 7、money_flow 2、marginsec 1、macro 2、gta/jy 2）+ ~15 可修簇（'CODE' KeyError 族 4、subportfolios 属性 2、NaN stats 2、形状个案 5、超时 2）+ ~10 待个案
- 2026-12-15：history() 聚宽签名修复（field=/security_list= 关键字被吞 → 空面板 KeyError；语料普查 320/302 处主写法）——策略 66 实证恢复（真实调仓+涨停拒单行为）
- 2026-12-15：**回测详情三源统一**（工作台/批量/模拟实盘各自为政 → 统一报告体系）——共享组件 `components/RunReport.vue`（vibe dashboard：Hero+6KPI+净值/回撤夏普/日收益三图+持仓/成交台账+全指标表）+ 统一契约 `api/report.js fetchReport(source,id)`（batch=/api/batch/runs/<id>/report；job=/api/backtest/jobs/<id>{,/result}（rqalpha summary 复数键 total_returns/annualized_returns，trades 数组）；paper=/api/paper/accounts/<id>{,/equity,/positions,/trades}（equity 行 trade_date/total_value/benchmark_close，positions 用 avg_price、市值=latest_close×quantity 计算））+ 统一页 `pages/UnifiedReport.vue`（/reports/:source/:id，job 源带日志/源码折叠）。旧路由重定向：/backtests/:runId→/reports/job/:runId（name 'backtest-result' 保留兼容 StrategyEditor push）、/batch/runs/:runId→/reports/batch/:runId。入口整合：StrategyBatch/StrategyBatchDetail 详情→/reports/batch/<run.id>；PaperAccountDetail 新增「绩效报告」→/reports/paper/<id>；Hero 交叉链接：batch→策略详情与版本历史、paper→账户管理、job→策略编辑。BatchRunReport.vue 已删（被取代）；BacktestResult.vue 亦已在 T6 死代码清理中删除（bfc1ac2，零引用）。
- 2026-12-15：**批量回测详情页 = vibe dashboard 复刻**（用户诉求：把 vibe /runs/<id>?view=dashboard 的体验搬进 meridian，替换旧详情）——`GET /api/batch/runs/<id>/report`（batch_runs 指标行 + runner 已抽取的 extracted.json：equity.dates/nav/benchmark_nav + trades + summary）；前端 `BatchRunReport.vue`（/batch/runs/:runId，echarts）：Hero 头部（策略名/日期/基准/引擎/批次/RUN 徽标）+ 6 KPI（总收益/年化/Sharpe/回撤/胜率/笔数）+ Figure01 净值曲线（归一化 x 倍数，策略蓝实线+基准灰虚线）+ Figure02 回撤面积+滚动20日夏普（双轴）+ Figure03 日收益分布柱状 + Figure04 成交台账（时间/代码/名称/方向/开平/价格/数量/成本——meridian 成交无逐笔 pnl，以成本列替代）+ Figure05 完整指标表。回撤/滚动夏普/日收益前端计算（extracted.json returns 为空）。StrategyBatch 详情链接改指新页（所有状态可见，失败运行显示错误横幅）。
- 2026-12-15：**嵌入式 Claude Code 工程 agent 上线**（用户诉求：「像你一样的 agent，能解决问题/写代码/重启/回测/输出列表」）——`app/agent/runner.py` + `/api/agent/tasks`（提交/列表/详情/取消）：无头 `claude -p`（网关模型 Qwen4-35B，凭据 `~/.meridian/agent.env` 0600 不入 repo）+ `--mcp-config` 注册 meridian-mcp（17 工具）+ `--append-system-prompt` 项目知识注入 + bypass 权限（安全网：cwd 限定仓库根 + git 可追溯 + jsonl 全程审计）+ 并发上限 2。冒烟实证：MCP `status: connected`；首任务在 MCP 缺失时自主读源码手搓 JSON-RPC 完成任务（agent 自愈行为符合预期）。修复：runner `_mcp_config_path` parents[1]→parents[2]（app/agent/ 层级差一）
- 2026-12-15：已交付（冒烟通过）——`app/mcp_server.py`（6 只读工具，stdio JSON-RPC）、`scripts/export_vibe_data.py`（首跑 68814 行 → shared/vibe-data/）、`app/api/vibe_api.py`（C2 代理+AI 分析端点，消息体契约待装后核对）、`shared/vibe-data/meridian-api-skill.md`（agent skill 文档）；.gitignore += shared/