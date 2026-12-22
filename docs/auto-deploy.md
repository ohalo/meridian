# 子午 Meridian 自动部署（GitHub → Gitea → NAS）

**唯一提交入口 = GitHub `https://github.com/ohalo/meridian`**；NAS 上的 Gitea
（`http://<NAS>:8418/admin123456/meridian`）是它的镜像兼部署源，运行实例在同机
`/vol1/@appshare/meridian`（`docker compose` 项目）。本仓库自带一套「推送即部署」
的脚本：**推到 `main` → NAS 自动拉取、按改动范围重建镜像、只重启受影响服务、
健康检查不过自动回滚**。

## 〇、代码源与同步方向

```
本机 git push origin main
   ├─▶ GitHub  ohalo/meridian          （权威源，git@github.com:… SSH）
   └─▶ Gitea   admin123456/meridian    （部署源，http://<NAS>:8418/…）
                   ▲
                   └── 每小时兜底对账：deploy/sync-github.sh（GitHub → Gitea 快进）
```

一次 `git push` 写两个目标，靠的是 `origin` 的多推送 URL：

```bash
git remote set-url  origin https://github.com/ohalo/meridian.git        # fetch
git remote set-url --add --push origin git@github.com:ohalo/meridian.git
git remote set-url --add --push origin http://<NAS>:8418/admin123456/meridian.git
```

**为什么不让 Gitea 直接做 GitHub 的拉取镜像**：NAS→GitHub 的 git 通道不稳定——
同一台机器实测 `curl https://github.com/...` 0.5s 返回 200，而 `git clone`
常在连接 443 阶段 133s 超时（`git ls-remote` 时通时不通）。把部署链路挂在
「NAS 去拉 GitHub」上，等于让上线时间随网络抖动；Gitea 侧建镜像仓库时也实测
`RPC failed; curl 16 Error in the HTTP2 framing layer` 迁移失败。因此：

- 主链路：本机双写，推完 Gitea 立刻有新提交，部署延迟仍 ≤60s；
- 兜底：`deploy/sync-github.sh` 每小时从 GitHub **只快进**地追平 Gitea
  （非快进/不可达即放弃并记日志，绝不 force、绝不回退已部署的代码）。

## 一、形态与取舍

```
git push (main)  →  Gitea 裸仓库（本机双写 / 每小时 sync-github.sh 兜底）  →  NAS crontab（每分钟）→ deploy/cron.sh → deploy/deploy.sh
                                                              ├─ git fetch/reset
                                                              ├─ docker compose build <改动范围>
                                                              ├─ docker compose up -d --no-deps <改动范围>
                                                              └─ 健康检查（不过 → 回滚旧镜像 + 工作树退回）
```

### 改动范围 → 动作（`deploy.sh` 的判定口径）

| 改动路径 | 动作 |
|------|------|
| `backend/**`（豁免项除外） | 重建并重启 `backend` + `jupyter` |
| `frontend/**`（豁免项除外） | 重建并重启 `frontend` |
| `docker-compose.yml` | 三个服务全重建 |
| `*.md` / `.gitignore` / `LICENSE` / `NOTICE`（任意层级） | 只更新代码，不重建不重启 |
| `docs/**`、`deploy/*.sh`、`.env.example` 等 | 只更新代码，不重建不重启 |

豁免只看**文件类型**不看目录：改 `backend/README.md`、删 `backend/.gitignore` 都不该
让线上白重启一次（2026-12-22 踩过）；而 `backend/requirements.txt`、
`frontend/package-lock.json`、`*/Dockerfile`、`backend/docker-entrypoint.sh` 这类
真正影响镜像的仍照常触发（`*.txt` 特意**不在**豁免名单里，就是为了 requirements）。

选「宿主 cron 轮询」而不是 Gitea webhook/Gitea Actions，是这台机器的现实约束（都实测过）：

- **拉不到新镜像**：NAS 到 Docker Hub 不通（`docker pull docker:28` 超时），
  webhook 监听器/Automation 需要的 `docker:*`、`act_runner` 基础镜像都装不上；
  apt/pip/npm 走的是国内镜像，可达。
- **不想再开一个高权限容器**：webhook 监听器要挂 `/var/run/docker.sock`
  （等价宿主 root）+ 一个常驻端口，收益只是把 ≤60s 延迟压成秒级。
- **cron 已验证可用**：NAS 上当前用户的 crontab 正常工作，宿主自带
  `git`/`docker`/`docker compose`，脚本直接在宿主跑，路径语义与手工部署完全一致
  （容器内跑 compose 还得把仓库目录挂载成同名路径，否则 bind 挂载会指错）。

**不需要 Gitea 凭据**：`deploy.sh` 默认直接读同机 Gitea 的裸仓库
（`GITEA_BARE_REPO`，fnOS 路径 `/vol1/@appdata/Gitea/data/gitea-repositories/<owner>/<repo>.git`，
全局可读），拿不到才回落 `GIT_REMOTE`（默认 `origin`，HTTP 私有仓库需要在部署用户下
配凭据）。推上去的提交与裸仓库内容一致，所以「推了就等于部署源」。
读别人属主的仓库会撞上 git 的 dubious ownership 保护，`deploy.sh` 会自动把这两个路径
写进部署用户的 `~/.gitconfig`（`safe.directory`，幂等）。

结论：**代价是推送后最多 60 秒生效**，换来零新组件、零新端口、零密钥、重启自动恢复。
需要立刻生效时用第二节的「手工触发」。

## 二、日常使用

| 动作 | 做法 |
|------|------|
| 部署 | 正常 `git push origin main`（同时写 GitHub 与 Gitea），≤60s 后生效，看 `deploy-logs/cron.log` |
| Gitea 落后 GitHub | 等每小时 `sync-github.sh` 自动追平，或手工 `bash deploy/sync-github.sh`；日志 `deploy-logs/sync-github.log` |
| 立刻部署 | NAS 上 `bash /vol1/@appshare/meridian/deploy/deploy.sh`（前台执行，全量输出） |
| 无新提交也强制重建重启 | `DEPLOY_FORCE=1 bash .../deploy/deploy.sh` |
| 只看会做什么 | `DRY_RUN=1 bash .../deploy/deploy.sh`（只打印范围，不改工作树/不构建） |
| 看部署历史 | `tail -50 /vol1/@appshare/meridian/deploy-logs/cron.log` |
| 看某次构建日志 | `ls -t /vol1/@appshare/meridian/deploy-logs/build-*.log \| head` |
| 暂停 / 恢复自动部署 | `touch\|rm /vol1/@appshare/meridian/deploy-logs/PAUSE`（cron 静默跳过，`DEPLOY_FORCE=1` 可穿透） |

一次性安装（新机器/重装后，NAS 上执行）：

```bash
cd /vol1/@appshare/meridian && git pull --ff-only
( crontab -l 2>/dev/null | grep -v -e 'meridian/deploy/cron.sh' -e 'meridian/deploy/sync-github.sh'; \
  echo "* * * * * /vol1/@appshare/meridian/deploy/cron.sh >/dev/null 2>&1"; \
  echo "5 * * * * /vol1/@appshare/meridian/deploy/sync-github.sh >/dev/null 2>&1" ) | crontab -
crontab -l | tail -3   # 确认已写入
```

可选环境变量（写进 `deploy/deploy.env`，不进 git；模板 `deploy/deploy.env.example`）：

| 变量 | 默认 | 说明 |
|------|------|------|
| `GIT_BRANCH` | `main` | 监听分支；在 feature 分支上验收时改这里，验收完合进 `main` 再改回 |
| `GITEA_BARE_REPO` | fnOS Gitea 裸仓库路径 | 代码来源；置空 = 只用 `GIT_REMOTE` |
| `GIT_REMOTE` | `origin` | 裸仓库不可读时的回落来源 |
| `HEALTH_TIMEOUT` | `300` | 健康检查等待秒数，超时即回滚 |
| `KEEP_ROLLBACKS` | `3` | 每个服务保留的回滚镜像数 |
| `DEPLOY_FORCE` / `DRY_RUN` | `0` | 强制部署 / 只看范围不执行 |

## 三、重建范围规则

`deploy/deploy.sh` 按 `git diff --name-only 旧提交..新提交` 的最小路径判定，
遵循 `AGENTS.md`「Docker Compose Change Scope」——**无关服务一律不碰**：

| 改动路径 | 重建并重启 |
|---------|-----------|
| `backend/**`（含 `requirements.txt`、`Dockerfile`） | `backend` + `jupyter` |
| `frontend/**` | `frontend` |
| `docker-compose.yml` | `backend` + `jupyter` + `frontend` |
| `deploy/deploy.sh`、`docs/**`、`.env.example` 等 | 只更新代码，不重建不重启 |
| `mariadb` / `db-init` | **永不在范围内**：数据只在 named volume 里，脚本不 `down`、不 `-v` |

## 四、失败处理与回滚

1. **构建失败** → 直接结束，容器不动（线上仍是旧版），构建日志尾部 30 行进 cron.log。
2. **构建成功但健康检查超时**（默认 300s，`HEALTH_TIMEOUT` 可调）→
   - 把 `meridian-<svc>:rollback-<时间戳>` 重新打回 `:latest` 并 `up -d --no-deps`；
   - 工作树 `git checkout` 回旧提交，避免「新代码 + 旧镜像」的错配假象；
   - cron.log 里留有各服务最近 8 行容器日志。
   - 健康判定：`backend`/`jupyter` 容器 healthcheck 为 `healthy`；`frontend` 容器
     在跑 + 容器内 `wget` 打通 `/` 与 `/api/system/healthz`（顺带验证 nginx→backend 链路）。
3. **回滚后怎么继续**：修好再 push 即可，下一次 cron 自然前进；
   工作树此时处于 detached HEAD，`deploy.sh` 的 `git reset --hard` 会自动回到分支。
4. **NAS 上被手工改过的跟踪文件**：`deploy.sh` 先 `git stash store` 存档再
   `git reset --hard`，`git stash list` 里能找回，不会被静默吞掉。
5. **并发/重叠触发**：`flock` 串行化，后来的触发排队，届时 git 已是最新提交，自然合并。

## 五、NAS 本地文件（不进 git，部署永不覆盖）

| 文件 | 作用 |
|------|------|
| `.env` | 端口、`JUPYTER_TOKEN`（新版强制非空）、`AUTH_ENABLED` 等 |
| `docker-compose.override.yml` | NAS 专属：盘中 runner、聚宽语料只读挂载、`0.0.0.0:8088` 端口发布 |
| `deploy-logs/` | cron.log + 每次构建日志（已在 `.gitignore`） |
| `build*.log` | 历史手工构建日志 |

## 六、安全边界（部署改不了，但必须知道）

- 平台默认**免登录**（`AUTH_ENABLED=false`，新版前端已无登录页），NAS 上
  `docker-compose.override.yml` 把前端发布在 `0.0.0.0:8088` =
  **本网段任意设备可全权操作，含执行任意策略代码**。仅限可信内网，
  公网/反代暴露绝对禁止（细节见 `INSTALL_GUIDE.md`「安全边界」与 `docs/nginx.md`）。
- 自动部署等于「**谁能 push 到 `main`，谁就能在 NAS 上以该用户身份跑代码**」。
  Gitea 上请保持仓库私有、机器人 token 不外流；一旦仓库转公开或多用户协作，
  必须先加签名校验/审批环节再谈自动化。

## 七、验证一次完整链路

```bash
# NAS：手动跑一次（首次会真部署，务必先看第三节范围是否符合预期）
DRY_RUN=1 bash /vol1/@appshare/meridian/deploy/deploy.sh
bash /vol1/@appshare/meridian/deploy/deploy.sh
docker compose -f /vol1/@appshare/meridian/docker-compose.yml ps
curl -sS http://127.0.0.1:8088/api/system/healthz
```
