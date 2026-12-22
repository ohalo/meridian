#!/usr/bin/env bash
# 子午 Meridian 自动部署脚本（NAS 上由 deploy/cron.sh 每分钟触发，也可手工执行）
#
# 职责：取新提交 → 按改动范围最小化重建镜像 → 只重启受影响服务 → 健康检查 →
#       不健康自动回滚旧镜像（并把工作树一起退回，避免「新代码 + 旧镜像」错配）。
#
# 关键约定（改脚本前先读，完整说明见 docs/auto-deploy.md）：
# - 代码来源默认直接读同机 Gitea 的裸仓库（GITEA_BARE_REPO），因此 cron 侧
#   不需要任何 Gitea 凭据；裸仓库不可用时自动回落到 origin（HTTP，需凭据）。
# - 必须在仓库根目录执行 docker compose：compose 按「执行侧看到的路径」把 bind
#   挂载发给宿主 daemon，所以本脚本在宿主跑，不在容器里跑。
# - mariadb / db-init 永不在重建范围内：数据只在 named volume 里，不 down、不 -v。
# - NAS 本地未跟踪文件（.env、docker-compose.override.yml、deploy-logs/）
#   不受 git reset --hard 影响。
# - 跟踪文件若有本地改动，先 git stash store 存档再 reset，不丢改动。
set -uo pipefail

# NAS 本地部署配置（不进 git）：监听分支、健康超时等覆盖写这里
SCRIPT_DIR="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
[ -f "$SCRIPT_DIR/deploy.env" ] && . "$SCRIPT_DIR/deploy.env"

REPO_DIR="${REPO_DIR:-/vol1/@appshare/meridian}"
GIT_BRANCH="${GIT_BRANCH:-main}"
# 同机 Gitea 裸仓库（fnOS 应用中心默认路径）；置空或不可读 → 回落 origin
GITEA_BARE_REPO="${GITEA_BARE_REPO:-/vol1/@appdata/Gitea/data/gitea-repositories/admin123456/meridian.git}"
GIT_REMOTE="${GIT_REMOTE:-origin}"
LOG_DIR="${DEPLOY_LOG_DIR:-$REPO_DIR/deploy-logs}"
LOCK_FILE="${DEPLOY_LOCK:-/tmp/meridian-deploy.lock}"
HEALTH_TIMEOUT="${HEALTH_TIMEOUT:-300}"
FORCE="${DEPLOY_FORCE:-0}"
DRY_RUN="${DRY_RUN:-0}"
QUIET_NOOP="${QUIET_NOOP:-1}"
KEEP_ROLLBACKS="${KEEP_ROLLBACKS:-3}"
PAUSE_FILE="${DEPLOY_PAUSE_FILE:-$REPO_DIR/deploy-logs/PAUSE}"

BACKEND_SERVICES="backend jupyter"
FRONTEND_SERVICES="frontend"

log() { echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*"; }
die() { log "!! $*"; exit 1; }
ts() { date '+%Y%m%d-%H%M%S'; }

# 服务 → 声明镜像名：以 compose 现场为准（compose 已显式 image: meridian-<svc>），
# 绝不写死派生名——项目名/镜像名再变也不用改本脚本。
svc_image() {
  local s="$1" cid img
  cid="$(docker compose ps -q --all "$s" 2>/dev/null | head -1)"
  if [ -n "$cid" ]; then
    img="$(docker inspect -f '{{.Config.Image}}' "$cid" 2>/dev/null)"
    [ -n "$img" ] && { echo "$img"; return 0; }
  fi
  # 服务从未起过 → 回落 compose 默认命名（<project>-<service>）
  echo "meridian-$s"
}

# 服务 → 容器 ID（容器名随 compose 项目名变，别拼 <project>-<svc>-1）
svc_cid() { docker compose ps -q --all "$1" 2>/dev/null | head -1; }

mkdir -p "$LOG_DIR" || die "无法创建日志目录 $LOG_DIR"
# 暂停开关：touch deploy-logs/PAUSE 即停自动部署（DEPLOY_FORCE=1 可穿透）
if [ -f "$PAUSE_FILE" ] && [ "$FORCE" != "1" ]; then
  [ "$QUIET_NOOP" = "1" ] || log "检测到暂停开关 $PAUSE_FILE，跳过（rm 该文件恢复）"
  exit 0
fi
exec 9>"$LOCK_FILE" || die "无法打开锁文件 $LOCK_FILE"
# 并发触发排队串行（后来的那次届时看到的就是最新提交，自然合并）
if command -v flock >/dev/null 2>&1; then
  flock -w 7200 9 || die "等待部署锁超时（7200s）"
else
  log "警告：无 flock，不串行化并发部署"
fi

# git 的 dubious ownership 保护：目录属主与运行用户不同 → 需显式信任（写用户级
# ~/.gitconfig，幂等）。被信任的两个目录都只在本机 NAS 上、属主固定。
trust_dir() {
  local d="$1"
  [ -n "$d" ] || return 0
  git config --global --get-all safe.directory 2>/dev/null | grep -qxF "$d" \
    || git config --global --add safe.directory "$d" >/dev/null 2>&1 || true
}

cd "$REPO_DIR" || die "仓库目录不存在：$REPO_DIR"
trust_dir "$REPO_DIR"

# ---- 代码来源：同机裸仓库优先，HTTP origin 兜底 ----
trust_dir "$GITEA_BARE_REPO"
if [ -n "$GITEA_BARE_REPO" ] && git --git-dir="$GITEA_BARE_REPO" rev-parse --git-dir >/dev/null 2>&1; then
  GIT_SOURCE="$GITEA_BARE_REPO"
else
  GIT_SOURCE="$GIT_REMOTE"
fi

STAMP="$(ts)"
NEW_SHA="$(git ls-remote "$GIT_SOURCE" "refs/heads/$GIT_BRANCH" 2>/dev/null | awk '{print $1}')"
[ -n "$NEW_SHA" ] || die "无法从 $GIT_SOURCE 解析分支 $GIT_BRANCH"
OLD_SHA="$(git rev-parse HEAD)"
SHORT_NEW="$(git rev-parse --short "$NEW_SHA" 2>/dev/null || echo "${NEW_SHA:0:7}")"
SHORT_OLD="$(git rev-parse --short "$OLD_SHA")"

if [ "$NEW_SHA" = "$OLD_SHA" ] && [ "$FORCE" != "1" ]; then
  # 默认静默：cron 每分钟跑一次，无变化时不留日志噪音
  [ "$QUIET_NOOP" = "1" ] || log "无新提交且未强制，跳过（镜像与工作树保持现状）"
  exit 0
fi

log "===== 部署开始 $SHORT_OLD → $SHORT_NEW（来源 $GIT_SOURCE，branch $GIT_BRANCH，force $FORCE）====="
# 落到远端跟踪引用 refs/remotes/gitea/<branch>，便于下面用分支名附着 HEAD
# （否则 reset --hard <sha> 会把部署目录留在 detached HEAD，git status 很难读）
git fetch --quiet --force "$GIT_SOURCE" "+refs/heads/$GIT_BRANCH:refs/remotes/gitea/$GIT_BRANCH" \
  || die "git fetch 失败（$GIT_SOURCE $GIT_BRANCH）"
FETCHED_SHA="$(git rev-parse "refs/remotes/gitea/$GIT_BRANCH" 2>/dev/null)"
if [ -n "$FETCHED_SHA" ] && [ "$FETCHED_SHA" != "$NEW_SHA" ]; then
  log "推送期间分支又前进了 $SHORT_NEW → ${FETCHED_SHA:0:7}，按最新提交部署"
  NEW_SHA="$FETCHED_SHA"
  SHORT_NEW="$(git rev-parse --short "$NEW_SHA")"
fi

# ---- 改动范围判定（最小重建，遵循 AGENTS.md「Docker Compose Change Scope」）----
CHANGED="$(git diff --name-only "$OLD_SHA" "$NEW_SHA" 2>/dev/null)"
if [ -z "$CHANGED" ] && [ "$OLD_SHA" != "$NEW_SHA" ]; then
  CHANGED="$(git ls-tree -r --name-only "$NEW_SHA")"
  log "两提交无共同历史（强推/改写），按全量改动处理"
fi
SERVICES=""
DEPLOYER_CHANGED=0
while IFS= read -r f; do
  [ -n "$f" ] || continue
  case "$f" in
    # 先短路：文档与忽略规则对运行镜像零影响——嵌套在 backend/、frontend/ 里也
    # 不该触发重建（2026-12-22 删 backend/.gitignore 曾白重启 backend+jupyter）
    *.md|.gitignore|*/.gitignore|LICENSE|NOTICE) : ;;
    backend/*) SERVICES="$SERVICES $BACKEND_SERVICES" ;;
    frontend/*) SERVICES="$SERVICES $FRONTEND_SERVICES" ;;
    # compose 定义改动 = 两端运行期契约都变，三边都重建
    docker-compose.yml) SERVICES="$SERVICES $BACKEND_SERVICES $FRONTEND_SERVICES" ;;
    deploy/Dockerfile) DEPLOYER_CHANGED=1 ;;
    *) : ;;  # docs/**、deploy/*.sh、.env.example 等：无需重建
  esac
done <<< "$CHANGED"
SERVICES="$(tr ' ' '\n' <<<"$SERVICES" | awk 'NF && !seen[$0]++' | tr '\n' ' ')"
if [ -z "${SERVICES// /}" ]; then
  log "改动不涉及任何服务镜像（docs/脚本级）→ 只更新代码，不重建不重启"
fi
log "重建范围：${SERVICES:-（无）}"

if [ "$DRY_RUN" = "1" ]; then
  log "DRY_RUN=1 → 到此为止：不改工作树、不构建、不重启"
  exit 0
fi

# ---- 更新工作树 ----
if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
  REF="$(git stash create)"
  if [ -n "$REF" ]; then
    git stash store -m "auto-deploy 存档本地改动 $STAMP" "$REF" || true
    log "跟踪文件有本地改动，已存档：git stash list（${REF:0:8}）"
  fi
fi
# 目标提交里已有同名文件、而工作树里这份是未跟踪副本（典型：部署脚本先落在
# NAS 上、后来才入库）→ 先挪开，否则 checkout 会拒绝执行、部署直接失败
UNTRACKED="$(git status --porcelain -uall | sed -n 's/^?? //p')"
COLLIDE="$(comm -12 <(printf '%s\n' "$UNTRACKED" | sort) \
                  <(git ls-tree -r --name-only "$NEW_SHA" | sort) | sed '/^$/d')"
if [ -n "$COLLIDE" ]; then
  HOLD="$LOG_DIR/untracked-collide-$STAMP"
  while IFS= read -r f; do
    [ -n "$f" ] || continue
    mkdir -p "$HOLD/$(dirname "$f")"
    mv "$f" "$HOLD/$f" && log "未跟踪副本与目标提交同名，已挪开：$f → $HOLD/$f"
  done <<< "$COLLIDE"
fi

# -B：把本地分支移到目标提交并附着 HEAD（分支不存在则创建）
git checkout -q -B "$GIT_BRANCH" "$NEW_SHA" || die "git checkout -B $GIT_BRANCH 失败"
log "工作树已切到 $GIT_BRANCH @ $SHORT_NEW"

[ -z "${SERVICES// /}" ] && { log "===== 完成（无服务重启）====="; exit 0; }

# ---- 回滚锚点 ----
ROLLBACK_SET=""
ROLLBACK_IMGS=""
for s in $SERVICES; do
  img="$(svc_image "$s")"
  if docker image inspect "$img" >/dev/null 2>&1; then
    docker tag "$img" "$img:rollback-$STAMP" && ROLLBACK_SET="$ROLLBACK_SET $s"
    case " $ROLLBACK_IMGS " in *" $img "*) : ;; *) ROLLBACK_IMGS="$ROLLBACK_IMGS $img" ;; esac
  fi
done
log "回滚锚点：${ROLLBACK_IMGS:-（无旧镜像）} → rollback-$STAMP"

rollback() {
  log "!! 部署失败（$1），开始回滚"
  for s in $SERVICES; do
    cid="$(svc_cid "$s")"
    log "容器 $s 最近日志：$(docker logs --tail 8 ${cid:-/dev/null} 2>&1 | tr '\n' '|')"
  done
  for img in $ROLLBACK_IMGS; do
    docker tag "$img:rollback-$STAMP" "$img" || log "!! 回滚打 tag 失败：$img"
  done
  git checkout -q "$OLD_SHA" && log "工作树退回 $SHORT_OLD（detached，下次推送由 reset 自动归位）"
  docker compose up -d --no-deps $ROLLBACK_SET && log "已用旧镜像重启：$ROLLBACK_SET"
  log "!! 回滚结束。修好后重新推送即可前进；本次构建日志：$BUILD_LOG"
  exit 1
}

# ---- 构建 ----
BUILD_LOG="$LOG_DIR/build-$STAMP.log"
log "构建日志：$BUILD_LOG"
if ! docker compose build $SERVICES >"$BUILD_LOG" 2>&1; then
  log "!! 构建失败，尾部 30 行："
  tail -30 "$BUILD_LOG"
  rollback "构建失败"
fi
log "构建完成"

# ---- 启动（只碰本次范围内的服务）----
if ! docker compose up -d --no-deps $SERVICES >>"$BUILD_LOG" 2>&1; then
  log "!! docker compose up 失败，尾部 30 行："
  tail -30 "$BUILD_LOG"
  rollback "up 失败"
fi
log "容器已重建：$SERVICES"

# ---- 健康检查 ----
health_ok() {
  local s state
  for s in $SERVICES; do
    case "$s" in
      backend|jupyter)
        cid="$(svc_cid "$s")"
        state="$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' "${cid:-/dev/null}" 2>/dev/null)"
        [ "$state" = "healthy" ] || { log "   $s → ${state:-容器不存在}"; return 1; }
        ;;
      frontend)
        cid="$(svc_cid "$s")"
        [ "$(docker inspect -f '{{.State.Running}}' "${cid:-/dev/null}" 2>/dev/null)" = "true" ] || { log "   frontend 未运行"; return 1; }
        docker exec "$cid" wget -q -O /dev/null http://127.0.0.1/ || { log "   首页不可达"; return 1; }
        docker exec "$cid" wget -q -O /dev/null http://127.0.0.1/api/system/healthz || { log "   /api/system/healthz 不可达"; return 1; }
        ;;
    esac
  done
  return 0
}

log "健康检查（最多 ${HEALTH_TIMEOUT}s）…"
DEADLINE=$(( $(date +%s) + HEALTH_TIMEOUT ))
HEALTHY=0
while [ "$(date +%s)" -lt "$DEADLINE" ]; do
  if health_ok; then HEALTHY=1; break; fi
  sleep 10
done
[ "$HEALTHY" = "1" ] || rollback "健康检查超时 ${HEALTH_TIMEOUT}s"

# ---- 收尾 ----
for img in $ROLLBACK_IMGS; do
  docker images --format '{{.Repository}}:{{.Tag}}' | grep "^${img}:rollback-" | sort \
    | head -n "-$KEEP_ROLLBACKS" | while read -r old; do
      docker rmi "$old" >/dev/null 2>&1 && log "清理旧回滚镜像 $old"
    done
done
echo "$NEW_SHA" > "$LOG_DIR/.deployed_sha"
log "部署成功 → $SHORT_NEW（服务：$SERVICES）"
if [ "$DEPLOYER_CHANGED" = "1" ]; then
  log "提示：deploy/ 的镜像定义有改动，部署器自身需手工重建（详见 docs/auto-deploy.md）"
fi
log "===== 部署结束 ====="
