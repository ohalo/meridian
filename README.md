# 子午 Meridian · 量化研究台

简体中文 | [English](README_EN.md)

**完全本地化的量化研究平台**：策略编写、RQAlpha 回测与批量回测、报告档案、模拟实盘、研究工作台、行情数据管理，全部本地运行、不依赖第三方平台，兼顾隐私与可定制性。

前端 Vue 3、后端 Flask + RQAlpha，内置 Jupyter Lab 研究工作台；Docker Compose 一键部署（MariaDB + 后端 + Jupyter + nginx 前端）。默认免登录，前端仅绑定 `127.0.0.1`。

## 系统截图

![概览头版](docs/assets/screen0.png?v=3)
![策略管理](docs/assets/screen1.png?v=3)
![报告库](docs/assets/screen2.png?v=3)
![数据概览](docs/assets/screen3.png?v=3)

## 信息架构：六板块

| 板块 | 内容 |
|------|------|
| 概览 | 头版：模拟盘总资产、策略/报告计数、最新活动、批量任务与 Agent 任务动态 |
| 策略 | 策略登记（uuid 登记表）：目录分组 + 来源/可运行性 facet + 检索；IDE 工作台在线编辑、编译、运行 |
| 回测 | 批量回测（聚宽策略语料 → rqalpha）+ 报告库（单次/批量/模拟实盘三源聚合） |
| 实盘 | 模拟实盘：虚拟账户绑定策略，每个交易日收盘自动模拟；净值/持仓/成交/日志 |
| 研究 | 研究工作台（Jupyter Lab）/ AI 研究（vibe-trading 集成）/ AI 工程（内嵌 Agent 任务台） |
| 数据 | 数据概览、下载配置、Python 包管理、VnPy 期货、ETF 数据、免费行情、运行日志 |

## 功能亮点

### 策略工作台

- 在线编辑 + 编译 + 运行；运行参数弹窗由 `adapter.param_schema` 驱动渲染，必填标记与 hint 齐全。
- 数据截止提示：弹窗展示免费 bundle 数据截止日，结束日越界落红色告警（rqalpha 裁剪越界区间，整段越界任务失败）。
- 统一策略子系统（32 位 uuid 登记表）与 stem 旧策略双兼容；批量降级回执带队列进度跟踪条。

### 批量回测与报告

- 扫描聚宽策略语料（.py/.txt）→ 静态分类（可回测/不支持/待复核）→ 逐策略 rqalpha 子进程回测；增量扫描、可续跑、连续失败熔断。
- 聚宽兼容层 `jq_compat`：聚宽策略零修改运行（生命周期/数据 API/下单与 T+1 属性适配）。
- 报告库三源聚合，统一报告页（指标、净值曲线、持仓、成交）；纯前端 CSV 导出与打印样式表。

### 模拟实盘

- 工作日 15:30 cron 自动模拟（`PAPER_TRADE_CRON` 可配）；停机错过的交易日由启动补跑自愈。
- 撮合规则：收盘/开盘价成交、佣金/印花税/滑点、T+1 交收、整手取整、资金不足自动缩减、停牌拒单。
- 盘中 runner 默认关闭（`PAPER_INTRADAY_ENABLED=false`），按需显式开启。

### 行情数据

- RQAlpha 免费 bundle：每月 1 号发布上月包、覆盖到上月末；首次启动自动下载（约 1G），此后每月 cron 更新（`RQALPHA_BUNDLE_CRON`，`off` 关闭）。
- 免费行情页：腾讯 → 新浪 → 东财 三级回退查日线；口径与 bundle 不同，**仅用于看行情/核对，不用于回测**。
- 美股日线（Yahoo 增量导入）、期货（rqalpha bundle → MariaDB，供 VnPy CTA 回测）、分钟级导入脚本：`backend/import_us_equity_to_mariadb.py`、`scripts/`。

### AI 集成

- AI 研究：vibe-trading 集成通道（研究列表栏 + 分析弹窗）。
- AI 工程：内嵌 Agent 任务舰队控制台（状态汇总、阶段用量、耗时）。
- 后端内置 MCP server，Agent 可回环查询回测/批量状态。

## Docker 部署

### 前置

- Docker + Compose 插件：`sudo curl -fsSL https://get.docker.com | sh`。
- 至少 5G 硬盘空间（首次 bundle 下载约 1G，解压与回测产物另计）。
- 首次启动后台异步下载 bundle，完成前回测不可用（初始化页与数据板块可见进度）。

### 启动

```bash
cp .env.example .env
# 必填：设置 JUPYTER_TOKEN（openssl rand -hex 16 生成）
docker compose up --build -d
```

- 前端：`http://localhost:8088`（默认仅绑定 `127.0.0.1`）。
- 后端 API 与 Jupyter 经 nginx 同源反代（`/api`、`/jupyter`），无需单独访问端口。

### 安全边界

- 默认无登录（`AUTH_ENABLED=false`）：谁能连上端口即全权操作（含远程执行策略代码），因此默认只绑本机回环。
- 开放局域网/公网的方法与风险见 [INSTALL_GUIDE.md](INSTALL_GUIDE.md)「安全边界」；`AUTH_ENABLED=true` 时前端整体 401（仅 API 可用），见同节警示。
- Jupyter 强制 `JUPYTER_TOKEN`，为空时 compose 拒绝启动。

### 数据持久化

| Volume | 挂载路径 | 内容 |
|--------|----------|------|
| `mariadb_data` | `/var/lib/mysql` | 用户、市场任务、回测元数据等 |
| `backtest_data` | `/data/backtest` | 回测结果、策略文件、日志 |
| `rqalpha_bundle` | `/data/rqalpha/bundle` | RQAlpha 行情数据包 |
| `notebooks` | `/data/notebooks` | Jupyter Notebook |

`build` / `up -d` / `down` 均安全（volume 保留）；`down -v` 删除 volume，数据永久丢失。

## NAS 自动部署（GitHub → Gitea → NAS）

NAS 上的运行实例（`http://<NAS>:8088`）走「GitHub 权威源 → Gitea 镜像 → NAS cron 自动部署」。完整机制、重建范围与回滚见 [docs/auto-deploy.md](docs/auto-deploy.md)，关键操作如下。

### 提交与同步（实测流程）

```bash
# 身份：halo26812 / halo26812@yeah.net（仓库已配置）
git add <files> && git commit -m "..."
# 推 GitHub：origin 的 HTTPS 无凭据，须走 SSH
git push git@github.com:ohalo/meridian.git main
# 触发 Gitea 从 GitHub 拉取（Gitea 为 mirror 仓库，Basic Auth）
curl -X POST -u '<gitea-user>:<pwd>' \
  http://<NAS>:8418/api/v1/repos/admin123456/meridian/mirror-sync
# 核验追平：轮询至返回 SHA == 本地 HEAD
curl -u '<gitea-user>:<pwd>' \
  http://<NAS>:8418/api/v1/repos/admin123456/meridian/branches/main
```

### 关键约定

- NAS cron 每分钟跑 `deploy/deploy.sh`：改 `scripts/**` 只更新代码、不重建不重启容器；改 `backend/**` 才重建 `backend` + `jupyter`；`mariadb` 永不重建（遵守 `AGENTS.md` 最小范围）。
- 本地 `origin/main` 引用可能过期——判断 GitHub 真实状态用 `git ls-remote origin refs/heads/main`，别信本地引用。
- HTTPS push 报 `could not read Username` / `terminal prompts disabled` 时改用 SSH；`mirror-sync` 返回 200 只是异步受理，必须轮询 `branches/main` 的 SHA 确认追平。
- `reports/**`、`*.db`、`.workbuddy/` 已忽略，不进仓库；策略脚本通过 API 存进系统即生效，本地源码提交仅为留档。

## 本地开发

- 后端（`backend/`）：Flask + rqalpha，默认端口 54321；`DB_TYPE=sqlite` 轻量起（Docker 默认 mariadb）。API 文档见 `backend/README.md`；测试 `python -m unittest discover -s tests`（989 例）。
- 前端（`frontend/`）：Vue 3 + vue-cli 构建 + vitest 单测；`npm run serve` / `build` / `lint` / `test:unit`（605 例）。API 基址构建时 `VUE_APP_API_BASE` 或运行时 `public/config.js`。
- 历史安装迁移（旧库名/旧家目录）：`scripts/migrate-to-meridian.sh`（幂等、`--dry-run`、逐表行数校验；源库名由 `OLD_DB` 显式给出，见 CHANGELOG）。
- 部署现场改名收口（DB/卷/项目名/Gitea 仓库）：`docs/naming-cutover.md`（含停写窗口与回滚点）。

## 仓库结构

```
backend/            Flask 后端（app/api、app/batch、app/paper、app/agent、app/market_data、app/report）+ RQAlpha + tests
frontend/           Vue 3 前端（pages/components/lib + tests/unit vitest）
scripts/            数据导入与运维脚本（美股/期货/分钟级导入、改名迁移、免费行情查询）
deploy/             NAS 自动部署（cron.sh / deploy.sh / sync-github.sh）
docs/               专项文档（批量回测/模拟实盘/报告/数据管理/Jupyter/AI 集成/部署）+ archive 研发档案
docker-compose.yml  mariadb + db-init + backend + jupyter + frontend（nginx）
```

## 文档索引

- [INSTALL_GUIDE.md](INSTALL_GUIDE.md) 安装部署与安全边界
- [backend/README.md](backend/README.md) 后端 API
- [docs/strategy-batch.md](docs/strategy-batch.md) 批量回测
- [docs/unified-report.md](docs/unified-report.md) 统一报告
- [docs/paper-trading.md](docs/paper-trading.md) 模拟实盘
- [docs/market-data-management.md](docs/market-data-management.md) 行情数据管理
- [docs/us-equity-data.md](docs/us-equity-data.md) 美股日线数据
- [docs/jupyter.md](docs/jupyter.md) Jupyter 集成
- [docs/vibe-trading-integration.md](docs/vibe-trading-integration.md) AI 研究集成
- [docs/agent-tasks.md](docs/agent-tasks.md) AI 工程任务台
- [docs/nginx.md](docs/nginx.md) 反代参考
- [CHANGELOG.md](CHANGELOG.md) 版本变更

## License

Apache-2.0，见 `LICENSE`。
