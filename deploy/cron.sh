#!/bin/sh
# 子午 Meridian 自动部署 cron 入口（NAS 宿主上以普通用户运行，无需 root/新镜像）
#
# 安装（NAS 上执行一次，见 docs/auto-deploy.md）：
#   ( crontab -l 2>/dev/null; \
#     echo "* * * * * /vol1/@appshare/meridian/deploy/cron.sh >/dev/null 2>&1" ) | crontab -
#
# 每分钟一次：fetch → 有新提交才重建/重启（deploy.sh 内部判定 + 加锁 + 回滚）。
# 无新提交时静默退出，不留日志。
set -eu

REPO_DIR="${REPO_DIR:-/vol1/@appshare/meridian}"
LOG_DIR="$REPO_DIR/deploy-logs"
LOG="$LOG_DIR/cron.log"
PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
TZ=Asia/Shanghai
export PATH TZ

mkdir -p "$LOG_DIR"
# 日志自轮转：超过 2MB 只保留最近 512KB
if [ -f "$LOG" ] && [ "$(wc -c <"$LOG")" -gt 2097152 ]; then
  tail -c 524288 "$LOG" >"$LOG.tmp" && mv "$LOG.tmp" "$LOG"
fi

"$REPO_DIR/deploy/deploy.sh" >>"$LOG" 2>&1
