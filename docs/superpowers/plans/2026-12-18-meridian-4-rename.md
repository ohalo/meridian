# 计划 4：改名「子午 Meridian」与运行时迁移 实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:subagent-driven-development。Steps use checkbox (`- [ ]`) syntax.
> **实现者红线**：禁 git 写；禁碰 Docker 容器（起停/重启/rebuild 一律禁止——AGENTS.md）；前端改动自查 `cd frontend && npx vitest run`，后端改动自查 `cd backtest && .venv/bin/python -m pytest tests -q`（无 pytest 则 `-m unittest discover tests`）；越界=FAIL。

**Goal:** 按规格 §7 三层替换（展示/工程/运行时）把 LegacyApp 全量改为「子午 Meridian」，交付幂等迁移脚本；**迁移执行窗口=用户单独确认后才动**（本计划只落码不执行任何容器/DB 操作）。

**Architecture:** 展示层=品牌文案+新圆标资产；工程层=package name/serve-dist/CI 确认；运行时层=DB/用户/密码默认值 `meridian*` + `~/.legacy-app→~/.meridian` 启动自动搬运（新模块 `app/home_paths.py`，config/runner 消费）+ MCP server 更名（契约原子批）。历史文档（CHANGELOG 历史段/旧 specs/plans/vibe 日志）保留原词=档案不改写。

**Tech Stack:** Vue3/vitest、Flask/pytest（基线 **873**，本批后 ≥877）、docker compose（只改文件不起停）、bash 迁移脚本。

**命名规范（规格 §2/§3/§5/§7 汇总）**：中文 UI=`子午`+`MERIDIAN`（报头全大写）；浏览器标题=`子午 Meridian · 量化研究台`（Title case）；文档品牌=子午 Meridian；代码/运行时=全小写 `meridian`；env **变量名**不动只换默认值。

## 裁决记档（协调者裁定，审查按此口径）

| 项 | 裁决 |
|---|---|
| **compose 项目名** | **不加 `name: meridian`**。项目名=checkout 目录名，现存生产栈=`legacy-app`（容器 `legacy-app-mariadb-1`、卷 `legacy-app_mariadb_data` 挂真实数据）；改名=另起空栈孤儿化旧卷。规格 L110「项目名/卷名注释」按字面执行=只写注释说明。容器/卷/网络名沿用至观察期。 |
| **LEGACY_APP_API_BASE / X-LegacyApp-Service-Token / child_env `LEGACY_APP_` 前缀** | **变量名/头名不改**（规格 §7.1「不动契约」）；只换值默认侧。记档：进程间契约改名零用户价值、涉 5+ 处原子面，验收后再议。 |
| MCP server 名 `legacy-app→meridian` | **改**。工具前缀 `mcp__meridian__*` 是 agent 会话可见面；repo 内契约链（mcp_server/stages/runner/前端剥离/测试 fixture）同批原子改；repo 外 `~/.vibe-trading/agent.json` 重注册=迁移脚本输出指引（用户手动）。 |
| 历史文档 | **不改写**：CHANGELOG 历史版本段、docs/superpowers/specs+plans 2026-12-15 旧档、vibe-trading-integration.md 日志。CHANGELOG 只在 Unreleased 新增条目 + Unreleased 内 `~/.legacy-app` 现状描述并轨 `~/.meridian`。 |
| `/home/app/legacy-app`、`~/workspace/legacy-app`、git remote、`import_crypto_to_maridb.py` 容器名/密码 | **D 类禁改**（宿主部署路径/用户工作区/NAS Gitea URL/现环境快照脚本）。 |
| `recorder_bootstrap.py` 注入横幅「LegacyApp 持仓 recorder」 | **不改**（「勿手改」注入面，存量策略文件已含旧横幅，改了新旧分裂）。 |
| `favicon.ico`（dev proxy 唯一引用）| **不改**（生产零暴露；无 .ico 制作工具链，SVG 塞 .ico 不可靠）。记档。 |
| `logo1.jpg/png`、`qr*.jpg` 孤儿资产 | **保留**（非本批职权，挂验收后清理清单）。README 截图 screen*.png=旧 UI，**大爆炸验收后统一重拍**（挂走查清单）。 |
| runner 系统提示词工具名 | 顺带修复既有缺陷：提示词现为单下划线 `mcp_legacy_app_*`（错形，真实前缀是双下划线）→ 统一 `mcp__meridian__*`。 |
| router route names/chunk 名 | **零改动**（R6 核实：22 name/11 chunk 无品牌词，`backtest`=领域词保留）。 |

## 基线与门禁

vitest 基线 **179/21**；P4-A 后 =183/21（EF 计划 6 Task 5 两测并入本路）；P4-C 前端 fixture 并数不改 test 数。pytest 基线 **873**；P4-B +test_home_migration.py（+4）→ **877**；P4-C fixture 同改净零。全仓 grep 残留收口：`grep -rni "legacy-app" --include="*.vue" --include="*.js" frontend/src frontend/public | grep -v backtest` 仅剩 `LEGACY_APP_API_BASE`（契约记档项）。

## 文件分工（与计划 6 合波，10 路 file-disjoint）

| 路 | 文件 | Task |
|---|---|---|
| P4-A | `frontend/public/index.html`、`frontend/public/favicon.svg`、`frontend/src/assets/meridian-logo.svg`(新)、`frontend/src/assets/legacy-app-logo.svg`(删)、`frontend/src/components/ExperimentalFeatures.vue`(+spec，含计划 6 Task 5/M-7)、`frontend/serve-dist.js`、`frontend/package.json`、`frontend/package-lock.json`、`frontend/src/pages/MarketData/Vnpy.vue` | 1 |
| P4-B | `backtest/app/home_paths.py`(新)、`backtest/tests/test_home_migration.py`(新)、`backtest/app/__init__.py`、`backtest/app/config.py`、`backtest/app/database.py`、`backtest/docker-entrypoint.sh`、`backtest/scripts/migrate_sqlite_to_mariadb.py` | 2 |
| P4-C | `backtest/app/mcp_server.py`、`backtest/app/agent/stages.py`、`backtest/app/agent/runner.py`、`frontend/src/pages/AgentTasks.vue`(+spec 若有 fixture)、`backtest/tests/test_agent_stages.py`、`backtest/tests/test_strategies_api.py` | 3 |
| P4-D | `docker-compose.yml`、`.env.example`、`backtest/.env.wsgi.example`、`script/run_import_1min_to_mariadb.sh`、`script/import_1min_to_mariadb.py` | 4 |
| P4-E | `README.md`、`README_EN.md`、`INSTALL_GUIDE.md`、`AGENTS.md`、`NOTICE`、`backtest/README.md`、`CHANGELOG.md`、`backtest/db/init.sql`(注释) | 5 |
| P4-F | `scripts/migrate-to-meridian.sh`(新) | 6 |

---

### Task 1（P4-A）：前端展示层品牌

- [x] **Step 1** `frontend/public/index.html`：
`<title>量化回测平台</title>` → `<title>子午 Meridian · 量化研究台</title>`（规格 §3 L31 Title case）；
noscript `<strong>量化回测平台需要启用 JavaScript 才能正常运行，请在浏览器设置中开启。</strong>` → `<strong>子午 Meridian 需要启用 JavaScript 才能正常运行，请在浏览器设置中开启。</strong>`。

- [x] **Step 2 新圆标**（规格 §3：日/夜半圆对分，与主题开关 ◐ 同图形）覆盖 `frontend/public/favicon.svg` 全文：

```svg
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" fill="none">
  <circle cx="32" cy="32" r="24" stroke="#1D4F91" stroke-width="6"/>
  <path d="M32 8a24 24 0 0 1 0 48z" fill="#1D4F91"/>
</svg>
```

（accent #1D4F91 双底色通用；index.html 引用名不变。）

- [x] **Step 3** 新建 `frontend/src/assets/meridian-logo.svg`（currentColor 版，随 `.system-brand` ink 变色）：

```svg
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" fill="none">
  <circle cx="32" cy="32" r="24" stroke="currentColor" stroke-width="6"/>
  <path d="M32 8a24 24 0 0 1 0 48z" fill="currentColor"/>
</svg>
```

删除旧 `frontend/src/assets/legacy-app-logo.svg`（`rm`，协调者提交时并入）。

- [x] **Step 4** `ExperimentalFeatures.vue` 品牌块：`src="@/assets/legacy-app-logo.svg"` → `src="@/assets/meridian-logo.svg"`；`alt="LegacyApp logo"` → `alt="子午 Meridian logo"`；`<span class="system-name">LegacyApp</span>` → `<span class="system-name">子午 MERIDIAN</span>`；`.system-name` 死字族 `font-family: "Space Grotesk", "Avenir Next", "Segoe UI", sans-serif;` → `font-family: var(--font-display);`（index.html 从未加载 Space Grotesk——R5 死栈）。
**同文件继续执行计划 6 Task 5（M-7）**——以 `docs/superpowers/plans/2026-12-18-meridian-6-chart-polish.md` Task 5 为准（bundleFailed 旗标 + `.init-progress.error` + spec 两测）。

- [x] **Step 5** `serve-dist.js`：注释 `* LegacyApp 前端本地部署服务器（无 Docker）` → `* 子午 Meridian 前端本地部署服务器（无 Docker）`；``console.log(`LegacyApp 前端已启动: http://${shown}:${PORT}`);`` → ``console.log(`子午 Meridian 前端已启动: http://${shown}:${PORT}`);``。

- [x] **Step 6** `frontend/package.json` `"name": "legacy-app",` → `"name": "meridian",`；`frontend/package-lock.json` L2 与 L8 两处 `"name": "legacy-app"` → `"meridian"`（手改与 lockfile 结构一致，不跑 npm install）。

- [x] **Step 7** `frontend/src/pages/MarketData/Vnpy.vue` 文案 `legacy-app.dbbardata` → `meridian.dbbardata`（随 DB 默认值裁定；仅用户可见文案）。

- [x] **Step 8 自查**：`npx vitest run` =183/21 全绿；`npm run build` 不必跑（协调者门禁）。

### Task 2（P4-B）：运行时默认值 + `~/.meridian` 自动搬运

- [x] **Step 1 写失败测试** 新建 `backtest/tests/test_home_migration.py`：

```python
"""计划 4：~/.legacy-app → ~/.meridian 一次性搬运（幂等）单测。"""
import unittest
from pathlib import Path

from app.home_paths import ensure_agent_home


class EnsureAgentHomeTests(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.root = Path(tempfile.mkdtemp())

    def test_legacy_moved_to_new(self):
        (self.root / ".legacy-app").mkdir()
        (self.root / ".legacy-app" / "secret_key").write_text("k")
        got = ensure_agent_home(self.root)
        self.assertEqual(got, self.root / ".meridian")
        self.assertFalse((self.root / ".legacy-app").exists())
        self.assertEqual((self.root / ".meridian" / "secret_key").read_text(), "k")

    def test_idempotent_second_call(self):
        (self.root / ".legacy-app").mkdir()
        ensure_agent_home(self.root)
        got = ensure_agent_home(self.root)  # 第二次：新目录在、旧不在 → 原样返回
        self.assertEqual(got, self.root / ".meridian")

    def test_both_exist_no_touch(self):
        (self.root / ".legacy-app").mkdir()
        (self.root / ".legacy-app" / "x").write_text("old")
        (self.root / ".meridian").mkdir()
        (self.root / ".meridian" / "y").write_text("new")
        got = ensure_agent_home(self.root)
        self.assertEqual(got, self.root / ".meridian")
        self.assertTrue((self.root / ".legacy-app" / "x").exists())  # 观察期不删旧

    def test_neither_exists(self):
        self.assertIsNone(ensure_agent_home(self.root))


if __name__ == "__main__":
    unittest.main()
```

- [x] **Step 2 跑测确认失败**：`cd backtest && .venv/bin/python -m pytest tests/test_home_migration.py -q` → ModuleNotFoundError: app.home_paths。

- [x] **Step 3 实现** 新建 `backtest/app/home_paths.py`：

```python
"""agent home 迁移助手（计划 4 改名，规格 §7.1）：~/.legacy-app → ~/.meridian。

后端启动调用 ensure_agent_home()：旧目录在且新目录不在 → 搬运一次（幂等，重复
启动零副作用）；两侧都在 → 各留各的（旧目录=观察期资产，规格 §11 禁删）；
任何异常吞掉返回 None——迁移问题绝不阻断启动，由调用方按需 warning。
"""
import shutil
from pathlib import Path
from typing import Optional


def ensure_agent_home(home_root: Optional[Path] = None) -> Optional[Path]:
    root = home_root or Path.home()
    legacy = root / ".legacy-app"
    new = root / ".meridian"
    try:
        if legacy.is_dir() and not new.exists():
            shutil.move(str(legacy), str(new))
        return new if new.is_dir() else None
    except OSError:
        return None
```

- [x] **Step 4 接线**：
  a) `backtest/app/__init__.py` create_app 内、SECRET_KEY 解析（L30 注释「持久化到 ~/.legacy-app/secret_key」所在段）之前加：

```python
    from app.home_paths import ensure_agent_home
    ensure_agent_home()  # 改名迁移一次性搬运（幂等；规格 §7.1）
```

并把该注释 `~/.legacy-app/secret_key` → `~/.meridian/secret_key`。
  b) `backtest/app/config.py` `_secret_key_default_path()`：docstring 与 return 的 `.legacy-app` → `.meridian`；`DB_NAME = _str_from_env("DB_NAME", "legacy-app")` → `"meridian"`；L140 注释 `~/.legacy-app/secret_key` → `~/.meridian/secret_key`。
  c) `backtest/app/database.py` `config.database = current_app.config.get('DB_NAME', 'legacy-app')` → `'meridian'`。
  d) `backtest/docker-entrypoint.sh` L289–291 默认值：`${DB_NAME:-legacy-app}` → `${DB_NAME:-meridian}`、`${DB_USER:-legacy-app_user}` → `${DB_USER:-meridian_user}`、`${DB_PASSWORD:-legacy-app_pass}` → `${DB_PASSWORD:-meridian_pass}`。
  e) `backtest/scripts/migrate_sqlite_to_mariadb.py`：`default=os.environ.get("DB_NAME", "legacy-app")` → `"meridian"`；help `(default: $DB_NAME or legacy-app)` → `or meridian`；`description="Migrate LegacyApp SQLite data to MariaDB."` → `"Migrate Meridian SQLite data to MariaDB."`；`print("LegacyApp SQLite → MariaDB Migration")` → `print("Meridian SQLite → MariaDB Migration")`。docstring 用法示例里 `--user legacy-app_user` → `--user meridian_user`；`docker exec legacy-app-backend-1` 保留（D：现容器名）。

- [x] **Step 5 自查**：`pytest tests/test_home_migration.py -q` 4 绿；全量 `pytest tests -q` ≥877 全绿（config 默认值变化不许破任何既有用例——873 基线全走 env/显式配置）。

### Task 3（P4-C）：MCP/agent 契约原子批

**同批强制原子**：server 名、前缀、剥离 regex、提示词、fixture 任一滞后=工具失联。`LEGACY_APP_API_BASE` 环境变量与 `X-LegacyApp-Service-Token` 头**不改**（裁决）。

- [x] `backtest/app/mcp_server.py`：`_SERVER_INFO = {"name": "legacy-app", …}` → `"meridian"`；`_log` 前缀 `[legacy-app-mcp]` → `[meridian-mcp]`。其余 docstring/描述 C 类不强制。
- [x] `backtest/app/agent/stages.py`：`_MCP_PREFIX = "mcp__legacy_app__"` → `"mcp__meridian__"`。
- [x] `backtest/app/agent/runner.py`：
  - L39 `_AGENT_HOME = Path.home() / ".legacy-app"` → `Path.home() / ".meridian"`；
  - L58 `你是 legacy-app 项目的工程 agent` → `你是「子午 Meridian」项目的工程 agent`；
  - L61 `legacy-app 单仓库` → `meridian 单仓库（目录名以 cwd 实际为准）`；
  - L70–73 四个工具名 `mcp_legacy_app_*` → `mcp__meridian__*`（顺带修复单下划线错形，真实前缀双下划线）；
  - L79 `回测指标以 legacy-app 为准` → `回测指标以 meridian 后端为准`；
  - L101/L214 docstring `~/.legacy-app/agent.env`、`legacy-app-mcp` → `.meridian`、`meridian-mcp`；L5/L8 注释同改；
  - L220 `cfg = {"mcpServers": {"legacy-app": {` → `{"meridian": {`；
  - L314/L398 报错文案 `~/.legacy-app/agent.env` → `~/.meridian/agent.env`。
- [x] `frontend/src/pages/AgentTasks.vue`：placeholder `调 legacy-app MCP 工具` → `调 meridian MCP 工具`；`shortTool` `replace(/^mcp__legacy_app__/, '')` → `/^mcp__meridian__/`。
- [x] `backtest/tests/test_agent_stages.py`：`grep -n "mcp__legacy_app__" ` 全部（约 13 处 fixture）→ `mcp__meridian__`。
- [x] `backtest/tests/test_strategies_api.py` L473：`Path.home() / ".legacy-app" / "agent.env"` → `.meridian`。
- [x] `grep -rn "mcp__legacy-app\|mcp_legacy-app" backtest/tests frontend/tests frontend/src` 与 `grep -n "legacy-app" frontend/tests/unit/AgentTasks.spec.js`：命中者同批改（fixture 语义不变只换名）。**勿改** `test_api_error_containment.py`/`test_batch_api_containment.py` 假路径素材与 docstring C 类；`test_child_env.py` 的 `LEGACY_APP_*` env fixture **保留**（契约名未改）。
- [x] 自查：`cd backtest && .venv/bin/python -m pytest tests -q` 873+4 全绿；`cd frontend && npx vitest run` 全绿。

### Task 4（P4-D）：compose/env 默认值

- [x] `docker-compose.yml`：
  - mariadb env：`legacy-app_root_pass`→`meridian_root_pass`（L5 与 backend L87 嵌套回落两处）、`${MYSQL_DATABASE:-legacy-app}`→`meridian`、`MYSQL_USER:-legacy-app_user`→`meridian_user`、`MYSQL_PASSWORD:-legacy-app_pass`→`meridian_pass`；
  - backend L80–82 与 jupyter L162–164 的 `DB_NAME/DB_USER/DB_PASSWORD` 默认同款 `meridian*`；`US_EQUITY_DB_PASSWORD` 回落链中 `legacy-app_root_pass`→`meridian_root_pass`；
  - L194 `image: legacy-app-frontend` → `image: meridian-frontend`（纯 build tag，无数据）；
  - `services:` 之前加项目名裁决注释：

```yaml
# 项目名=checkout 目录名（compose 规范；刻意不加顶层 name: meridian）——现存生产栈
# 项目名 legacy-app 的卷 mariadb_data 挂真实数据，改项目名=另起空栈孤儿化旧卷（计划 4
# 裁决）。容器/卷名沿用至大爆炸验收后观察期；品牌统一在 DB/默认值/展示层落地。
```

  - L102 `LEGACY_APP_API_BASE` 上方注释补一行：`# 变量名沿用历史契约（计划 4 裁决：进程间契约不改名，只换默认值面）`。
  - L49/52/9 注释 `~/.legacy-app`、`legacy-app` 字样 → `~/.meridian`/`meridian`。
- [x] `.env.example`：L1 标题 `# LegacyApp Docker Compose 环境变量示例` → `# 子午 Meridian Docker Compose 环境变量示例`；L18/22 `~/.legacy-app/secret_key`→`~/.meridian/…`；L107–114 `DB_NAME=legacy-app`/`legacy-app_user`/`legacy-app_pass`/`legacy-app_root_pass` 全换 `meridian*`；L70 LEGACY_APP_API_BASE 示例保留（契约名）。
- [x] `backtest/.env.wsgi.example` L25 注释路径 → `~/.meridian/secret_key`。
- [x] `script/run_import_1min_to_mariadb.sh`：L29–31 DB 默认 `legacy-app*`→`meridian*`；L7–10 容器/网络名（legacy-app-backend-1 等）**保留**（现环境事实）。
- [x] `script/import_1min_to_mariadb.py` L33 `os.getenv("DB_NAME", "legacy-app")` → `"meridian"`。
- [x] `backtest/scripts/import_crypto_to_maridb.py` **不改**（D：现环境快照，改了与实际失联）。
- [x] 自查：`docker compose config >/dev/null` exit 0（渲染校验，不起容器）。

### Task 5（P4-E）：文档收口

替换规则（机械可复核）：品牌词 `LegacyApp`→`子午 Meridian`（标题/正文）、路径 `~/.legacy-app`→`~/.meridian`、库/用户默认口径 `legacy-app*`→`meridian*`（仅「当前做法」描述）；**历史段落禁改**（CHANGELOG 历史版本段、vibe 日志、旧 specs/plans 不碰）。

- [x] `README.md`：L1 → `# 子午 Meridian · 量化研究台`（tagline「量化回测平台」废止）；L89 `~/.legacy-app/secret_key`→`~/.meridian/secret_key`；新增小节（部署相关章节后）：

```md
## 仓库改名指引（切换到子午 Meridian 后由用户手动执行）
1. GitHub/Gitea 网页端 Settings → Rename repository → `meridian`；
2. 本地：`git remote set-url origin <新 URL>`；
3. 工作目录改名（可选）：`mv ~/workspace/legacy-app ~/workspace/meridian`——注意
   compose 项目名=目录名，改名后 `up` 会另起新栈，须在观察期处置完旧卷再切。
```

- [x] `README_EN.md`：L1 → `# Meridian · Quantitative Research Desk`；L103 路径同步。
- [x] `INSTALL_GUIDE.md`：L1 → `# 子午 Meridian 安装和启动指南`；L37/66/122 路径与「访问 LegacyApp 平台」→ 子午 Meridian；L14 `cd legacy-app` **保留**+括注 `（目录以实际 clone 名为准）`；L231 官方文档 URL **保留**（仓库改名是切换后手动动作，README 有指引）。
- [x] `AGENTS.md` L1 → `# 子午 Meridian Agent Notes`（其余规约条文不动）。
- [x] `NOTICE` L1 `LegacyApp` → `子午 Meridian`（L2 版权行不动）。
- [x] `backtest/README.md` L1 → `# 子午 Meridian Backend`；`/home/app/legacy-app` 路径 D 保留。
- [x] `backtest/db/init.sql` L1/L2 头注释品牌 → Meridian。
- [x] `docs/agent-tasks.md` L29 现状路径 `~/.legacy-app/agent.env` → `~/.meridian/agent.env`（现状文档非历史日志）；`docs/jupyter.md` **不碰**（宿主部署路径 D 类为主体，systemd Description 词随验收）；`.github/workflows/ci.yml` **确认零改动**（R6 核实：873 基线注释无品牌词）。
- [x] `CHANGELOG.md` Unreleased 段首新增：

```md
- **改名「子午 Meridian」**：展示层（浏览器标题/引导页/圆标/favicon）、工程层（frontend
  package name、serve-dist）、运行时层（DB/用户/密码默认值 `meridian*`、
  `~/.legacy-app`→`~/.meridian` 启动自动搬运、MCP server 更名 `meridian`）三层替换；
  迁移脚本 `scripts/migrate-to-meridian.sh`（幂等/--dry-run/逐表行数校验；旧库旧目录
  保留观察期）。`LEGACY_APP_API_BASE`、`X-LegacyApp-Service-Token` 等进程间契约名沿用
  （只换默认值，计划 4 裁决）；compose 项目名沿用目录名现状（旧卷连续性）。
```

Unreleased 段内既有「`~/.legacy-app/secret_key`（0600…）」现状描述 → `~/.meridian/secret_key`（括注 `原 ~/.legacy-app，启动自动搬运`）；历史版本段禁改。
- [x] 自查：`grep -rn "LegacyApp" README.md README_EN.md INSTALL_GUIDE.md AGENTS.md NOTICE backtest/README.md` 仅剩允许残留（无）；CHANGELOG 历史段 `git diff` 零触碰。

### Task 6（P4-F）：迁移脚本 `scripts/migrate-to-meridian.sh`（新文件）

**规格 §7.2**：幂等、`--dry-run`、逐表行数校验、旧库不删。脚本**只写不执行**——执行窗口单独向用户确认（AGENTS.md）。全文：

```bash
#!/usr/bin/env bash
# 子午 Meridian 改名迁移（计划 4，规格 §7）：legacy-app 库 → meridian 库。
# 幂等：meridian 已存在且行数校验过 → 跳过导入；重复执行安全。
# 旧库 legacy-app 与 ~/.legacy-app 一律保留（观察期，规格 §11 禁删）。
# 用法：scripts/migrate-to-meridian.sh [--dry-run]
#   连接方式：默认经 docker compose exec mariadb（root 口令取 MYSQL_ROOT_PASSWORD，
#   缺省 meridian_root_pass——注意现存卷首建时若用的旧默认，请显式导出）。
set -euo pipefail

DRY=0; [[ "${1:-}" == "--dry-run" ]] && DRY=1
OLD_DB="${OLD_DB:-legacy-app}"; NEW_DB="${NEW_DB:-meridian}"
NEW_USER="${NEW_USER:-meridian_user}"; NEW_PASS="${NEW_PASS:-meridian_pass}"
ROOT_PASS="${MYSQL_ROOT_PASSWORD:-meridian_root_pass}"
COMPOSE="${COMPOSE:-docker compose}"
DUMP="/tmp/meridian-migrate-$$.sql"

run_sql() { # $1=SQL；经容器 root
  if [[ $DRY -eq 1 ]]; then echo "DRY SQL: $1" | head -c 200; echo; return 0; fi
  $COMPOSE exec -T mariadb mariadb -uroot -p"$ROOT_PASS" -N -B -e "$1"
}

echo "== 0. 预检 =="
run_sql "SHOW DATABASES LIKE '$OLD_DB';" | grep -q "$OLD_DB" \
  || { echo "FAIL: 源库 $OLD_DB 不存在（或 root 口令不对）"; exit 1; }

echo "== 1. 导出 $OLD_DB =="
if [[ $DRY -eq 1 ]]; then echo "DRY: mysqldump $OLD_DB -> $DUMP"
else
  $COMPOSE exec -T mariadb mariadb-dump -uroot -p"$ROOT_PASS" \
    --single-transaction --routines --events --databases "$OLD_DB" \
    | sed "s/\`$OLD_DB\`/\`$NEW_DB\`/g; s/CREATE DATABASE.*$OLD_DB.*//; s/USE \`$OLD_DB\`/USE \`$NEW_DB\`/" > "$DUMP"
  [[ -s "$DUMP" ]] || { echo "FAIL: dump 为空"; exit 1; }
  echo "dump: $(wc -l < "$DUMP") 行 -> $DUMP"
fi

echo "== 2. 建库建用户并导入（幂等：已存在同名库则先报行数比对结论再决定）=="
run_sql "CREATE DATABASE IF NOT EXISTS \`$NEW_DB\` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE USER IF NOT EXISTS '$NEW_USER'@'%' IDENTIFIED BY '$NEW_PASS';
CREATE USER IF NOT EXISTS '$NEW_USER'@'localhost' IDENTIFIED BY '$NEW_PASS';
GRANT ALL PRIVILEGES ON \`$NEW_DB\`.* TO '$NEW_USER'@'%';
GRANT ALL PRIVILEGES ON \`$NEW_DB\`.* TO '$NEW_USER'@'localhost'; FLUSH PRIVILEGES;"
TABLES_N=$(run_sql "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema='$OLD_DB';")
LOADED=$(run_sql "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema='$NEW_DB';")
if [[ $DRY -eq 0 && "$LOADED" != "0" && "$LOADED" != "$TABLES_N" ]]; then
  echo "WARN: $NEW_DB 已有 $LOADED/$TABLES_N 表——将重放 dump（CREATE TABLE IF NOT EXISTS 语义冲突时手工处置）"
fi
if [[ $DRY -eq 0 ]]; then
  $COMPOSE exec -T mariadb mariadb -uroot -p"$ROOT_PASS" "$NEW_DB" < "$DUMP"
else echo "DRY: restore $DUMP -> $NEW_DB"; fi

echo "== 3. 逐表行数比对 =="
DRIFT=0
while read -r t; do
  [[ -z "$t" ]] && continue
  a=$(run_sql "SELECT COUNT(*) FROM \`$OLD_DB\`.\`$t\`;")
  b=$(run_sql "SELECT COUNT(*) FROM \`$NEW_DB\`.\`$t\`;")
  [[ "$a" == "$b" ]] || { echo "  DRIFT $t: old=$a new=$b"; DRIFT=1; }
done < <(run_sql "SELECT table_name FROM information_schema.tables WHERE table_schema='$OLD_DB' ORDER BY table_name;")
[[ $DRY -eq 1 || $DRIFT -eq 0 ]] || { echo "FAIL: 行数漂移，见上"; exit 1; }

echo "== 4. ~/.legacy-app -> ~/.meridian（幂等搬运，旧目录仅在新目录不存在时改名）=="
if [[ -d "$HOME/.legacy-app" && ! -e "$HOME/.meridian" ]]; then
  [[ $DRY -eq 1 ]] && echo "DRY: mv ~/.legacy-app ~/.meridian" || mv "$HOME/.legacy-app" "$HOME/.meridian"
else echo "  跳过（旧目录缺或新目录已存在——观察期语义，保留不合并）"; fi

echo "== 5. 收尾提示 =="
cat <<'EOF'
后续手动步骤（本脚本不代做）：
  1. .env 覆写：DB_NAME=meridian DB_USER=meridian_user DB_PASSWORD=… MYSQL_* 同步；
  2. 重启 backend 加载新默认（先确认无批次在跑；AGENTS.md：需用户确认）；
  3. vibe-trading 重注册：~/.vibe-trading/agent.json 内 MCP 名 legacy-app→meridian
     （工具前缀现为 mcp__meridian__*）；
  4. 回滚=改回 env（旧库/旧目录始终保留）；观察期后由用户手动清理。
EOF
[[ $DRY -eq 0 ]] && rm -f "$DUMP"
echo "OK: meridian 迁移完成（旧库 $OLD_DB 保留观察期）"
```

- [x] `chmod +x scripts/migrate-to-meridian.sh`；自查 `bash -n scripts/migrate-to-meridian.sh` 语法零错。**不执行任何容器命令**（--dry-run 也留待执行窗口，本机若 mariadb 未起会预检 FAIL，属预期）。

## 执行窗口（大爆炸验收后、用户确认才动——本波禁）

1. 用户点头 → `--dry-run` 演练 → 正式迁移 → backend 重启（AGENTS.md 确认制）→ 冒烟；
2. NAS 侧迁移不在本波（规格 §7.2 L117，NAS 失联复用同脚本）；
3. 部署红线不变：验收前分支禁上生产。

## 收口门禁（协调者执行）

- [x] vitest 183/21、pytest 877、lint、build exit 0。
- [x] 残留 grep：前端 `grep -rni legacy-app frontend/src frontend/public` 仅 `LEGACY_APP_API_BASE` 相关 0 命中（前端无该 env 消费）；后端 `grep -rn "mcp__legacy-app\|mcp_legacy-app" backtest frontend` 0；`grep -rn '"legacy-app"' backtest/app` 仅剩 mcp_server.py `_API_BASE` 默认 URL 与 child_env 前缀（契约记档项）。
- [x] D 类零触碰核对：`git diff` 不得含 git remote、`/home/app/legacy-app`、`~/workspace/legacy-app`、import_crypto、历史 specs/plans、CHANGELOG 历史段。

## 执行收口台账（2026-12-18，协调者记）

**执行**：P4-A..F 六路实现者全 DONE（commits `8889055`/`2e06097`/`9037254`/`9118c2d`/`b52b0ce`/`f4e83e9`）；六路审查矩阵 6/6 PASS——含 MCP 链 104/104 零断链（server 名/前缀/注册文件/提示词四处同步）、router 22 names/11 chunks 零改动、DB_NAME 影响表、race 分析、D 类零触碰。

**修复批（终审补丁）**：
- EF 品牌圆标内联化（F-1，详见计划 6 台账）+ 零引用 `meridian-logo.svg` 删除——**覆盖 P4-A Step 3**「新建 currentColor 资产」方案：`<img>` 路径下 currentColor 必失效，内联模板是唯一正解；
- runner 提示词「Git 身份 bloom8262」→「以 AGENTS.md 现文为准」（审⑥：主仓 AGENTS.md 规则为 halo26812，硬编码 merge 后必发冲突/错导）；
- `home_paths` 捕获 `(OSError, shutil.Error)`——`shutil.move` 跨设备/目标竞争抛 `shutil.Error`，原 `except OSError` 漏捕会炸穿「迁移问题绝不阻断启动」承诺。

**注释卫生批（收口加赛，审⑥「6 处陈旧品牌注释」扩展为全量）**：`mcp_server.py`（docstring+LLM 可见工具描述 10 处）、`internal_api.py`、`vibe_api.py`、`agent/__init__.py`、`run_card.py`、`config.py:205`、`child_env.py:19` 与 `path_guard.py:5` 的 `~/.legacy-app/agent.env` → `~/.meridian/`、`recorder_bootstrap.py` 注入标记 LegacyApp→Meridian（注入为逐 run 无条件追加、语料零依赖——审⑥确认改名安全）、四个测试文件红线注释/品牌 docstring。收口后 `grep -rni legacy-app backtest/app backtest/tests` 残留恰 = 契约名（`LEGACY_APP_API_BASE`/`X-LegacyApp-Service-Token`/`LEGACY_APP_` 前缀/`LEGACY_APP_INTERNAL_TOKEN`）∪ 迁移语义（home_paths/test_home_migration）∪ D 类假素材（`/home/app/legacy-app`、`/private/var/lib/legacy-app`、假库名）——零杂项。

**裁决重申**：compose 不加 `name:`（项目名=目录名，旧卷 `legacy-app_mariadb_data` 连续性）；契约名不改只换默认值；MCP server=`meridian`（`mcp__meridian__*` 双下划线，顺带修 runner 提示词单下划线错形）；D 类零触碰；db-init 两处默认值补位=计划枚举遗漏的正确补位。

**测试卫生（审② INFO，强制纪律）**：`create_app → ensure_agent_home()` 在真实 HOME 下会**真的搬运**用户 `~/.legacy-app → ~/.meridian`——本机跑后端 suite 必须 `HOME=$(mktemp -d)`。收口当日核查：`~/.legacy-app` 完好、`~/.meridian` 未生成=历次跑未误触发。隔离 HOME 副作用：`test_real_paper_cache_hit` 找 `~/.local_storage/paper.sqlite3` 落空 → skipped 4→5，环境差异非回归。

**遗留台账（迁移窗口/手动步）**：
- `scripts/migrate-to-meridian.sh` 落库未执行（dry-run 亦未跑）=执行窗口职责，用户确认后 dry-run→正式→backend 重启（AGENTS.md 确认制）→冒烟；
- 存量 `.env` 的 `DB_NAME=legacy-app` 等覆写=迁移窗口收口（脚本不碰 .env 是设计）；
- vibe `~/.vibe-trading/agent.json` MCP server 重注册（legacy-app→meridian）=手动步；
- GitHub 仓库改名 + README 截图重拍=验收后手动（指引小节已入九文档）；
- `~/.legacy-app → ~/.meridian` 测试搬运红线记入验收文档；NAS 侧复用同脚本、不在本波；
- 提示词品牌名无测试锁（记档）；历史 specs/plans/CHANGELOG 历史段禁改写（D 类，审查确认零触碰）。

**门禁复测（修复批+卫生批后）**：vitest 183/21 ✅ / lint ✅ / build ✅ / backend 877 OK（skipped=5，见测试卫生节）；契约 grep `mcp__legacy-app|mcp_legacy-app` 恒零。
