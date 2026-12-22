# Changelog

## [Unreleased]

### 2026-12-22 · 全天候分笔策略工厂与部署链路订正

- **全天候分笔策略**：新增 `scripts/tick_alltime_strategy.py`（jq `handle_data` 每分钟驱动，
  真实可成交时段 9:30–11:30 / 13:00–15:00 内任意分钟按信号买卖，状态机 + 目标仓位差分
  杜绝重复下单，T+1 由 broker 保证）。替换旧版锁死 14:30 买 / 次日 09:30 卖的
  `tick_tail_strategy.py`（保留留档）。策略经 API 部署为 `TICK-ALLTIME`（jq，编译通过），
  绑定 tick 模拟盘账户 `bee871d0…`（10 万 / 5 秒快照 / T+1 / running）。
- **参数优化（1 年样本）**：新增 `scripts/daily_bar_store.py` 同步 42 只 × 243 交易日日线
  （free-quote 腾讯源，分钟库受 1023 根上限无法补长历史）；`tick_alltime_optimize.py` /
  `tick_alltime_optimize_daily.py` 15 组参数对比 + 前后半段稳健性检验。22 日样本全负、
  1 年样本基线转正，选定 D 方案（止损 -5% / 止盈 +6%，回撤最低、夏普最高、前后半段双正），
  已落地实盘策略。`tick_alltime_replay.py` 为 5 分钟 bar 离线回放引擎。
- **部署链路文档订正**：README 新增「NAS 自动部署（GitHub → Gitea → NAS）」小节；
  `docs/auto-deploy.md` 修正过时架构——原文"本机双写 + 反对 Gitea mirror"与实际不符，
  改为 Gitea mirror + `mirror-sync` 实测流程，并记录 mirror-sync 异步时延需轮询 SHA、
  不动则重试的经验。提交 `3e68ae1` / `a3f1fd3` / `5a05bb2`，经 GitHub → Gitea 同步。
- **忽略规则**：`.gitignore` 新增 `.workbuddy/`（本地工作日志不进 git）。

- **目录命名收口**：`backtest/`→`backend/`（与 `frontend/` 对仗，它承载的是整个
  后端服务而非只有回测）、根 `script/` 并入 `scripts/`（此前两个名字只差一个 s）、
  `images/`→`docs/assets/`、`docs/superpowers/`→`docs/archive/`。compose 构建
  上下文、CI、`.gitignore`、`deploy/deploy.sh` 改动范围规则（`backend/*`）、
  文档与代码注释同批改；`app/backtest/`（领域包）、`BACKTEST_*`（配置契约，
  repo 外 vibe-trading MCP 也在用）本轮不改，见 README；`/api/backtest/*` 路由
  改名见下条。

- **路由改名：拆掉 `/api/backtest` 杂物抽屉**：这一个前缀下混着「策略代码文件」
  与「一次运行」两个域（`/api/backtest/strategies/<id>/jobs` 这种路径就是两个域
  交叉的产物），且与已改名的 `backend/` 目录撞词。按域拆成两个 blueprint，端点
  一一对应、零行为改动：

  | 旧 | 新 |
  | --- | --- |
  | `POST /api/backtest/run` | `POST /api/runs` |
  | `GET /api/backtest/runs` | `GET /api/runs` |
  | `GET /api/backtest/jobs/<id>{,/progress,/result,/log}` | `GET /api/runs/<id>{…}` |
  | `POST /api/backtest/jobs/<id>/cancel` | `POST /api/runs/<id>/cancel` |
  | `DELETE /api/backtest/jobs/<id>` | `DELETE /api/runs/<id>` |
  | `GET /api/backtest/strategies/<id>/jobs` | `GET /api/runs/strategy/<id>` |
  | `GET /api/backtest/strategies` | `GET /api/strategy-files` |
  | `GET\|POST\|DELETE /api/backtest/strategies/<id>` | `/api/strategy-files/<id>` |
  | `POST /api/backtest/strategies/<id>/rename` | `POST /api/strategy-files/<id>/rename` |
  | `POST /api/backtest/strategies/<id>/compile` | `POST /api/strategy-files/<id>/compile` |
  | `GET\|POST /api/backtest/strategy-renames` | `GET\|POST /api/strategy-files/rename-map` |

  代码同形收口：`app/api/backtest_api.py` 一拆为三——`rest_helpers.py`（响应
  信封/兜底错误处理/参数解析）、`runs_api.py`、`strategy_files_api.py`；前端
  `api/backtest.js` 对应拆为 `api/runs.js` 与 `api/strategyFiles.js`。**旧路由
  不保留别名**：前端旧缓存 JS 会继续打旧路由，部署后需硬刷（Cmd/Ctrl+Shift+R）。
  `app/backtest/` 包名与 `BACKTEST_*` 配置键不动（前者是领域包，后者是 repo 外
  MCP 在用的配置契约）。
- **忽略规则集中**：删除 `backend/.gitignore`（工具生成的模板，含 Java/Maven/视频等无关条目且与根重复），
  有效规则并入根 `.gitignore`（新增 `*.pem`/`*.key`/`*.crt`、`*.db`/`*.log`、`.env.*` + `!.env.*.example`
  放行模板、`node_modules/` 等通用项），今后忽略策略只看根目录一处。

- **改名「子午 Meridian」**：展示层（浏览器标题/引导页/圆标/favicon）、工程层（frontend
  package name、serve-dist）、运行时层（DB/用户/密码默认值 `meridian*`、
  家目录 `~/.meridian`、MCP server 名 `meridian`）三层替换；历史安装用
  `scripts/migrate-to-meridian.sh` 迁移（幂等/--dry-run/逐表行数校验，源库名经
  `OLD_DB` 显式传入，源库与旧家目录保留观察期）。进程间契约同批更名：
  `MERIDIAN_API_BASE`、`X-Meridian-Service-Token`（backend 与 jupyter 同批重建重启，
  无跨版本窗口）；子进程 env 脱敏前缀随之改为 `MERIDIAN_`；镜像名显式
  `meridian-backend`/`meridian-jupyter`。compose 项目名仍取 checkout 目录名
  （卷名带项目前缀，改项目名前须先搬卷数据）。

### 🎉 Major Features

#### 批量回测（聚宽策略语料库 → rqalpha）
- **新增模块** `backend/app/batch/`：扫描聚宽策略目录（.py/.txt）→ 静态分类（可回测/不支持/待复核/非策略）→ 逐个 rqalpha 子进程回测 → 指标入库
- **聚宽兼容层** `jq_compat.py`：策略零修改运行——initialize/run_daily/run_weekly/run_monthly/handle_data 生命周期映射，attribute_history/get_price/get_current_data/get_trade_days/get_all_securities 等数据 API 适配，order_* 直通，context/portfolio.positions 聚宽属性适配（closeable_amount、T+1）
- **费用映射**：set_order_cost 声明值换算——stock 走 config 倍率（rqalpha 基准万八/千五），fund/ETF 运行时注册 decider（修复 rqalpha 默认 ETF 零费用导致高换手策略收益虚高）
- **批量编排**：顺序执行、sha256 增量扫描、可续跑（跳过已成功）、单策略重跑、连续失败熔断、进度实时入库
- **任务体系兼容**：job 产物与现有回测同布局（runs/<date>/<job_id> + runs_index + status.json），结果详情页 `/backtests/<job_id>` 直接可用
- **前端**：顶部导航「批量回测」（`/batch`）——汇总卡片、批量进度条、回测结果列表（总收益/年化/回撤/夏普/基准/超额/成交数，红涨绿跌）、策略清单（分类+不支持原因）、扫描/启动对话框、5s 轮询
- **REST API**：`/api/batch/*`（15 个端点）
- **测试**：`tests/test_strategy_batch.py` 19 个用例；E2E 验证（694 文件扫描 100s；双均线策略真实回测 +1.36% vs 基准 -11.14%）
- **文档**：`docs/strategy-batch.md`

#### 模拟实盘（Paper Trading）
- **新增模块** `backend/app/paper/`：虚拟账户绑定 rqalpha 格式策略，每个交易日自动模拟（行情 → handle_bar → 撮合 → 落库），策略代码零修改（rqalpha.api shim 注入）
- **撮合规则**：当日收盘/开盘价成交、佣金（万3最低5元）、印花税（ETF=0）、滑点（bp）、T+1 交收、整手取整、资金不足自动缩减、停牌拒单
- **补跑机制**：新账户从起始日期逐交易日恢复净值曲线；停机错过的日子由启动补跑/手动运行自愈
- **每日调度**：工作日 15:30 cron（`PAPER_TRADE_CRON` 可配），与行情 cron 共用 APScheduler 单例互不干扰
- **行情源**：新浪日线主源 + 东财备源（不复权），窗口抓取摊薄 + paper_bar_cache 持久缓存 + 东财熔断
- **前端**：顶部导航「模拟实盘」（`/paper` 账户列表 + 创建对话框；`/paper/:id` 详情：净值曲线 vs 基准归一化、持仓、成交、运行日志）
- **REST API**：`/api/paper/*`（账户 CRUD、pause/resume/run、positions/trades/equity/runs）
- **列表成交可见性**：账户列表新增「当日成交」「最近模拟日成交」两列（当日有交易蓝色徽章高亮），支持按当日成交排序与「只看今日有交易」筛选；行内 ▸ 展开懒加载最近模拟日成交明细（复用 trades API，含加载/失败重试/无成交状态）
- **测试**：`tests/test_paper_trading.py` 20 个用例（撮合规则/shim 注入/引擎集成/summary 成交计数全过）
- **文档**：`docs/paper-trading.md`

### 🔐 安全加固与鉴权模型（审计收口分支）

- **默认免登录**：新增 `AUTH_ENABLED` 鉴权总开关（默认 `false` = 所有鉴权
  端点自动以本地管理员放行，安全边界 = 仅绑定 `127.0.0.1`）；置 `true`
  恢复 JWT 登录鉴权。前端同步移除登录页/token 注入/路由守卫——注意当前
  前端已无登录机制，置 `true` 后 Web UI 整体 401 不可用、仅 curl/API 可用
  （恢复前端登录另行排期，详见 INSTALL_GUIDE.md「安全边界」）
- **SECRET_KEY 自动生成**：留空时 create_app 自动生成并持久化到
  `~/.meridian/secret_key`（0600、flock 串行化首建、损坏文件回退进程内
  密钥 + warning），gunicorn 多 worker 复用同一密钥
- **安全收口族**：策略写/执行端点（save/run/compile/rename + 工作台
  create/import/scan/delete + batch run/rerun/start/stop）统一 admin 门槛；
  import/scan/batch 路径收敛至允许目录子树；rqalpha 子进程 env 脱敏（内部
  机密键不透传用户策略代码）；benchmark 白名单防 YAML 注入；v-html XSS 收口
  至 DOMPurify 统一出口；API 异常原文回显改通用文案；部署边界收紧（前端/
  后端/Jupyter 仅绑 127.0.0.1，JUPYTER_TOKEN compose 强制必填）
- **死代码清剿**：删除 21 个零引用前端组件/页面、旧登录机制残留
  App.vue.back、LearningArticleDetail 死码链与孤儿 API 端点表、根级试验脚本
- **CI 落地**：最小 GitHub Actions workflow——后端单测 + 前端单测/lint

### 🔧 部署配置（收尾批）

- **compose 环境变量透传补全**：backend 服务新增透传 PAPER_* 全套
  （交易 cron / 启动补跑 / 盘中开关 / supervisor 心跳 / 保留天数等，默认值
  与 `app/config.py` 逐字一致）、`SECRET_KEY_FILE`、`VIBE_SERVICE_TOKEN`、
  `BATCH_SOURCE_DIR`（容器内留空为预期——代码默认是宿主 Windows 路径，
  留空 = 不追加该允许根）；`.env.example` 同步全部新键并注明留空语义。
  此前 Docker 用户在 `.env` 设这些键到不了容器
- **安全模型文档**：README/README_EN「安全边界」补记容器间同信任域残余
  风险（jupyter kernel 可经内网无鉴权访问 backend API，已评估接受）
- Dockerfile vnpy 子包/mplfinance 版本钉版未落地：本地 venv（生产等价物）
  不含这些镜像专属包，无本地钉版依据（vnpy_ctp 亦无 direct_url 可读）；
  待下次镜像构建时以镜像内实测版本钉版

## [v0.4.0] - 2026-02-28

### 🎉 Major Features

#### Data Management UI Overhaul
- **New Navigation Structure**: Added 4 tabs with icons - Data Overview, Download Config, Python Packages, Runtime Logs
- **Integrated Download Controls**: Moved manual download into Download Config page with clear scheduling info
- **Independent Logs Page**: Separated runtime logs into dedicated tab with pagination (10 items per page)
- **Python Package Management**: New page for managing Python packages in the environment

#### Enhanced Download Experience
- **Three-Phase Progress**: Download tasks now show 3 distinct phases (Download → Extract → Copy) instead of 2
- **Modal Progress Dialog**: Task progress displayed in flat, rectangular modal dialogs
- **Phase-Specific UI**: Download tasks show stage info; Analysis tasks show progress only
- **No More Freezing**: Added phase 3 "Copy files" at 98% to prevent UI freeze between extract and completion

#### Improved Logging System
- **Simplified Logs**: Only key events logged (task start, phase transitions, completion, errors)
- **Correct Source Attribution**: Auto-triggered analysis now correctly shows "auto" instead of "manual"
- **Pagination Support**: Runtime logs support page navigation with clear page indicators
- **Removed Verbose Output**: No more file counts, data counts, or line-by-line progress logs

### 🐛 Bug Fixes
- Fixed concurrent task conflict when download auto-triggers analysis
- Fixed "task already running" error after download completion
- Fixed first-time analysis showing incorrect "manual" source
- Resolved task progress UI issues with proper modal styling

### 🎨 UI/UX Improvements
- Unified all dialog styles to flat rectangular design (border-radius: 0)
- Added icons to all data management navigation tabs
- Compact layout with inline description text
- Disabled form inputs during task execution to prevent conflicts
- Success/completion notifications via proper dialogs instead of alerts

### 🔧 Technical Improvements
- Backend now accepts `source` parameter in analyze endpoint
- Task manager allows auto tasks to bypass running task check
- Optimized log recording to reduce database writes
- Better progress monitoring with phase-specific updates

### 📝 Documentation
- Updated README with latest screenshots
- Synced English README with Chinese version

### 🗂️ File Changes
- **Added**: `frontend/src/pages/MarketData/Logs.vue` - New logs page
- **Added**: `frontend/src/components/MarketData/SuccessDialog.vue` - Success notification dialog
- **Modified**: 15+ files across backend and frontend for feature improvements
- **Removed**: Standalone manual download page (integrated into config)

---

## Previous Versions

See git history for earlier releases.
