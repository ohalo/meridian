# 运行态改名收口 runbook（子午 Meridian）

仓库与镜像层的品牌/命名已统一为 `meridian`。仍可能残留旧命名的只有**部署现场**
的四类运行态资产，本 runbook 逐类给出安全切换与回滚。旧命名一律用 `<OLD>` 占位，
执行时按现场实际值代入——仓库里不保留历史项目名。

> ⚠️ 全程需要停写窗口并重启容器：先确认无批量回测/盘中 runner 在跑，且已获得
> 运维方明确许可（AGENTS.md：不得擅自重启容器）。

## 0. 预检与备份

```bash
cd <部署目录>                       # 例：/vol1/@appshare/<OLD>
docker compose ps --format '{{.Name}} {{.Status}}'
docker volume ls | grep "^local *<OLD>_"
docker images | grep -E "meridian-|<OLD>-"
tar --exclude=.git -czf ~/meridian-src-$(date +%Y%m%d-%H%M%S).tgz .
cp -a .env ~/meridian-env-$(date +%Y%m%d-%H%M%S).bak
```

数据库侧基线（迁移后逐表比对的真值来源）：`scripts/migrate-to-meridian.sh --dry-run`。

## 1. 数据库/用户改名（低风险，可独立执行）

```bash
OLD_DB=<OLD> LEGACY_HOME=$HOME/.<OLD> scripts/migrate-to-meridian.sh --dry-run   # 只读校验
OLD_DB=<OLD> LEGACY_HOME=$HOME/.<OLD> scripts/migrate-to-meridian.sh            # 建库+导入+行数校验
```

- 脚本幂等，**源库与旧家目录只保留不删**（观察期资产）。
- 再改 `.env`：`DB_NAME/DB_USER/DB_PASSWORD` 与 `MYSQL_DATABASE/MYSQL_USER/MYSQL_PASSWORD`
  → `meridian*`；重启 backend（`docker compose up -d --no-deps backend`）。
- 回滚：`.env` 改回原值并重启 backend——源库始终在。

## 2. compose 项目名 + 卷改名（最高风险：卷名带项目前缀）

compose 项目名 = checkout 目录名，卷名 = `<项目名>_<卷>`。**先改目录名而不搬卷数据
= 新栈挂空卷，数据看着像丢了**。顺序必须是「停栈 → 建同名新卷 → 整卷拷贝 → 换目录」：

```bash
docker compose down                         # 必须停，InnoDB 不允许热拷
for v in mariadb_data backtest_data notebooks rqalpha_bundle; do
  docker volume create meridian_$v
  docker run --rm --network none \
    -v <OLD>_$v:/from:ro -v meridian_$v:/to \
    meridian-backend sh -c 'cp -a /from/. /to/'
done
cd / && mv /vol1/@appshare/<OLD> /vol1/@appshare/meridian
cd /vol1/@appshare/meridian && docker compose up -d
```

- 校验：`docker compose ps` 全 healthy；登录/自选/模拟实盘/研报列表都有数据；
  `docker volume ls` 里旧卷仍在（观察期）。
- 回滚：`docker compose down` → 目录改回 `<OLD>` → `docker compose up -d`（旧卷未动）。

## 3. 代码源与部署链路改名

```bash
# Gitea：Web 仓库设置 → 常规 → 重命名为 meridian（旧路径 301 跳转）
# 本地：
git remote set-url origin <gitea>/meridian.git
# NAS：deploy/deploy.env 增改
REPO_DIR=/vol1/@appshare/meridian
GITEA_BARE_REPO=/vol1/@appdata/Gitea/data/gitea-repositories/<user>/meridian.git
# crontab 行改指新路径（保留每分钟一次）
crontab -l | sed 's#/@appshare/<OLD>/#/@appshare/meridian/#' | crontab -
```

改名后手工跑一次 `deploy/deploy.sh`，确认 `deploy-logs/cron.log` 无 `FAIL`。

## 4. 观察期后清理（人工执行，勿自动）

确认新栈稳定 ≥2 周后，逐项手工删：旧卷（`docker volume rm <OLD>_*`）、旧库、
旧家目录、旧镜像 tag（`docker image prune`/按 tag 删）。删前再打一次全量备份。
