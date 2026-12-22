#!/bin/sh
# 子午 Meridian：GitHub → Gitea 兜底收敛（NAS crontab 每小时一次；失败静默，不影响部署）
#
# 为什么不是「Gitea 拉取镜像」：NAS→GitHub 的 git 通道不稳定（同一台机器实测
# curl 0.5s 可达，git 拉取常 133s 连不上 443）。把部署链路挂在「NAS 去拉 GitHub」
# 上 = 部署随网络抖动延迟。主链路因此是本地 `git push` 一次双写 GitHub + Gitea
# （见 docs/auto-deploy.md「代码源与同步方向」），本脚本只兜底对账：万一某次只
# 推到了 GitHub，这里把 Gitea 追平，随后 deploy/cron.sh 正常部署。
#
# 安全边界：只允许快进（fetch 不加 `+`，非快进即失败退出）；不 --force、不删分支、
# 不碰 Gitea 数据库；GitHub 不可达则超时退出，Gitea 保持原样。
set -eu

GITHUB_URL="${GITHUB_URL:-https://github.com/ohalo/meridian.git}"
GIT_BRANCH="${GIT_BRANCH:-main}"
BARE="${GITEA_BARE_REPO:-/vol1/@appdata/Gitea/data/gitea-repositories/admin123456/meridian.git}"
REPO_DIR="${REPO_DIR:-/vol1/@appshare/meridian}"
FETCH_TIMEOUT="${FETCH_TIMEOUT:-90}"
LOG="$REPO_DIR/deploy-logs/sync-github.log"
PATH=/usr/local/bin:/usr/bin:/bin:/usr/local/sbin:/usr/sbin:/sbin
TZ=Asia/Shanghai
export PATH TZ GIT_TERMINAL_PROMPT=0

mkdir -p "$REPO_DIR/deploy-logs"
log() { echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*" >>"$LOG"; }
short() { printf '%.7s' "$1"; }

[ -d "$BARE" ] || { log "FAIL 裸仓库不存在：$BARE"; exit 0; }

before="$(git --git-dir="$BARE" rev-parse --quiet --verify "$GIT_BRANCH" 2>/dev/null || echo none)"
if ! timeout "$FETCH_TIMEOUT" git --git-dir="$BARE" fetch --quiet --prune \
     "$GITHUB_URL" "refs/heads/$GIT_BRANCH:refs/heads/$GIT_BRANCH" >>"$LOG" 2>&1; then
  log "跳过：GitHub 不可达 / 超时 / 非快进——Gitea 保持现状（主链路仍以本地双写为准）"
  exit 0
fi
after="$(git --git-dir="$BARE" rev-parse --quiet --verify "$GIT_BRANCH" 2>/dev/null || echo none)"
if [ "$before" != "$after" ]; then
  log "已收敛：$(short "$before") → $(short "$after")（下一步 deploy/cron.sh 完成部署）"
fi
exit 0
