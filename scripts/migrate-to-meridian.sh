#!/usr/bin/env bash
# 子午 Meridian 改名迁移（计划 4，规格 §7）：历史库 → meridian 库。
# 源库名/旧家目录一律由调用方显式给出（OLD_DB / LEGACY_HOME）——本仓库不内置
# 历史项目名，迁移窗口外执行时按当且仅当现场实际值传参。
# 幂等：meridian 已存在且行数校验过 → 跳过导入；重复执行安全。
# 源库与旧家目录一律保留（观察期，规格 §11 禁删）。
# 用法：scripts/migrate-to-meridian.sh [--dry-run]
#   --dry-run：**真只读校验**——读语句照常打库取真值，只有写语句（建库/授权/导入/搬运）
#   才降级成计划打印。旧版的 dry-run 把读也 stub 成 echo，预检
#   `... | grep -q "$OLD_DB"` 命中的正是它自己打印的计划文本 → 永真，全程不碰库
#   却照样打 OK，不能当「迁移前已校验」的证据（2026-12-20 W13 收口）。
#   家规：只读通道 query_sql 拒写（首动词白名单 + 拒多语句）；写通道 exec_sql
#   在 DRY 下只打印 PLAN(未执行)。
#   连接方式：默认经 docker compose exec mariadb（root 口令取 MYSQL_ROOT_PASSWORD，
#   缺省 meridian_root_pass——注意现存卷首建时若用的旧默认，请显式导出）。
# 最小调用：OLD_DB=<旧库名> scripts/migrate-to-meridian.sh --dry-run
set -euo pipefail

DRY=0
case "${1:-}" in
  '') : ;;
  --dry-run) DRY=1 ;;
  *) echo "用法: $0 [--dry-run]（未知参数: $1）"; exit 2 ;;
esac
OLD_DB="${OLD_DB:?必须显式指定源库名：OLD_DB=<旧库名> $0（本脚本不内置历史项目名）}"
NEW_DB="${NEW_DB:-meridian}"
NEW_USER="${NEW_USER:-meridian_user}"; NEW_PASS="${NEW_PASS:-meridian_pass}"
ROOT_PASS="${MYSQL_ROOT_PASSWORD:-meridian_root_pass}"
COMPOSE="${COMPOSE:-docker compose}"
DUMP="/tmp/meridian-migrate-$$.sql"

# 容器不可达时旧版会在 grep 上「假通过」——先把可执行性钉死，别把环境问题伪装成校验结论
if ! command -v "${COMPOSE%% *}" >/dev/null 2>&1; then
  echo "FAIL: 找不到 '${COMPOSE%% *}'——本脚本经容器连库（COMPOSE 可覆写）；无 docker 的开发 shell 跑不了也不该跑"
  exit 1
fi

query_sql() { # $1=只读 SQL：真打库（DRY 亦然）；写动词/多语句一律拒收
  local sql verb
  sql="$1"
  verb=$(printf '%s' "$sql" | tr '\n\r\t' '   ' | sed -E 's/^[[:space:]]*//' | cut -d' ' -f1 | tr '[:lower:]' '[:upper:]')
  case "$verb" in
    SELECT|SHOW|DESCRIBE|DESC|EXPLAIN) : ;;
    *) echo "FAIL: query_sql 只读通道拒收 '$verb' 开头的语句（写语句请走 exec_sql）" >&2; return 1 ;;
  esac
  if printf '%s' "$sql" | grep -Eq ';[[:space:]]*[^[:space:];]'; then
    echo "FAIL: query_sql 只读通道拒收多语句（防夹带写语句）" >&2; return 1
  fi
  $COMPOSE exec -T mariadb mariadb -uroot -p"$ROOT_PASS" -N -B -e "$sql"
}

exec_sql() { # $1=写 SQL：DRY 只打印计划，绝不执行
  local flat
  flat=$(printf '%s' "$1" | tr '\n\r\t' '   ')
  if [[ $DRY -eq 1 ]]; then
    echo "PLAN(未执行): ${flat:0:200}"
    return 0
  fi
  $COMPOSE exec -T mariadb mariadb -uroot -p"$ROOT_PASS" -N -B -e "$1"
}

echo "== 0. 预检（只读，真打库）=="
if [[ -z "$(query_sql "SHOW DATABASES LIKE '$OLD_DB';")" ]]; then
  echo "FAIL: 源库 $OLD_DB 不存在（或 root 口令不对/容器不可达）"; exit 1
fi
TABLES_N=$(query_sql "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema='$OLD_DB';")
if [[ ! "$TABLES_N" =~ ^[0-9]+$ || "$TABLES_N" -eq 0 ]]; then
  echo "FAIL: 源库 $OLD_DB 表数=${TABLES_N}（空库或取数失败，无迁移对象）"; exit 1
fi
NEW_EXISTS=0
if [[ -n "$(query_sql "SHOW DATABASES LIKE '$NEW_DB';")" ]]; then NEW_EXISTS=1; fi
LOADED=0
if [[ $NEW_EXISTS -eq 1 ]]; then
  LOADED=$(query_sql "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema='$NEW_DB';")
  echo "  源库 $OLD_DB: ${TABLES_N} 表 | 目标 $NEW_DB: 已存在 ${LOADED}/${TABLES_N} 表"
  if [[ "$LOADED" != "0" && "$LOADED" != "$TABLES_N" ]]; then
    echo "WARN: $NEW_DB 已有 $LOADED/$TABLES_N 表——将重放 dump（CREATE TABLE IF NOT EXISTS 语义冲突时手工处置）"
  fi
else
  echo "  源库 $OLD_DB: ${TABLES_N} 表 | 目标 $NEW_DB: 不存在（执行阶段创建）"
fi

echo "== 1. 导出 $OLD_DB =="
if [[ $DRY -eq 1 ]]; then
  echo "PLAN(未执行): mariadb-dump $OLD_DB -> ${DUMP}（--single-transaction --routines --events，改写库名）"
else
  $COMPOSE exec -T mariadb mariadb-dump -uroot -p"$ROOT_PASS" \
    --single-transaction --routines --events --databases "$OLD_DB" \
    | sed "s/\`$OLD_DB\`/\`$NEW_DB\`/g; s/CREATE DATABASE.*$OLD_DB.*//; s/USE \`$OLD_DB\`/USE \`$NEW_DB\`/" > "$DUMP"
  [[ -s "$DUMP" ]] || { echo "FAIL: dump 为空"; exit 1; }
  echo "dump: $(wc -l < "$DUMP") 行 -> $DUMP"
fi

echo "== 2. 建库建用户并导入（幂等；DRY 仅打印写语句）=="
exec_sql "CREATE DATABASE IF NOT EXISTS \`$NEW_DB\` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE USER IF NOT EXISTS '$NEW_USER'@'%' IDENTIFIED BY '$NEW_PASS';
CREATE USER IF NOT EXISTS '$NEW_USER'@'localhost' IDENTIFIED BY '$NEW_PASS';
GRANT ALL PRIVILEGES ON \`$NEW_DB\`.* TO '$NEW_USER'@'%';
GRANT ALL PRIVILEGES ON \`$NEW_DB\`.* TO '$NEW_USER'@'localhost'; FLUSH PRIVILEGES;"
if [[ $DRY -eq 0 ]]; then
  $COMPOSE exec -T mariadb mariadb -uroot -p"$ROOT_PASS" "$NEW_DB" < "$DUMP"
else
  echo "PLAN(未执行): restore $DUMP -> $NEW_DB"
fi

echo "== 3. 逐表行数比对（只读真值；目标库不存在时只出源库基线）=="
DRIFT=0
while read -r t; do
  [[ -z "$t" ]] && continue
  a=$(query_sql "SELECT COUNT(*) FROM \`$OLD_DB\`.\`$t\`;")
  if [[ $NEW_EXISTS -eq 1 ]]; then
    b=$(query_sql "SELECT COUNT(*) FROM \`$NEW_DB\`.\`$t\`;")
    [[ "$a" == "$b" ]] || { echo "  DRIFT $t: old=$a new=$b"; DRIFT=1; }
  else
    echo "  基线 $t: old=${a}（$NEW_DB 未导入，暂无对照）"
  fi
done < <(query_sql "SELECT table_name FROM information_schema.tables WHERE table_schema='$OLD_DB' ORDER BY table_name;")
if [[ $DRY -eq 1 ]]; then
  [[ $DRIFT -eq 0 ]] || echo "WARN: 目标库已存在且与源库行数漂移——执行阶段会重放 dump，请先确认取舍"
elif [[ $DRIFT -eq 1 ]]; then
  echo "FAIL: 导入后行数漂移，见上"; exit 1
fi

echo "== 4. 旧家目录 -> ~/.meridian（LEGACY_HOME 显式给出才搬；仅在新目录不存在时改名）=="
if [[ -n "${LEGACY_HOME:-}" && -d "$LEGACY_HOME" && ! -e "$HOME/.meridian" ]]; then
  if [[ $DRY -eq 1 ]]; then echo "PLAN(未执行): mv $LEGACY_HOME ~/.meridian"
  else mv "$LEGACY_HOME" "$HOME/.meridian"; fi
elif [[ $DRY -eq 1 ]]; then
  echo "  实测状态：LEGACY_HOME=${LEGACY_HOME:-<未设置>} $( [[ -n "${LEGACY_HOME:-}" && -d "$LEGACY_HOME" ]] && echo 存在 || echo 缺失/未设 )，~/.meridian $( [[ -e "$HOME/.meridian" ]] && echo 存在 || echo 缺失 )——执行阶段将跳过搬运"
else
  echo "  跳过（未设 LEGACY_HOME、旧目录缺或新目录已存在——观察期语义，保留不合并）"
fi

echo "== 5. 收尾提示 =="
cat <<'TAIL'
后续手动步骤（本脚本不代做）：
  1. .env 覆写：DB_NAME=meridian DB_USER=meridian_user DB_PASSWORD=… MYSQL_* 同步；
  2. 重启 backend 加载新默认（先确认无批次在跑；AGENTS.md：需用户确认）；
  3. vibe-trading 重注册：~/.vibe-trading/agent.json 内 MCP server 名与 command
     路径改指 meridian（工具前缀现为 mcp__meridian__*）；
  4. 回滚=改回 env（旧库/旧目录始终保留）；观察期后由用户手动清理。
TAIL
if [[ $DRY -eq 0 ]]; then
  rm -f "$DUMP"
  echo "OK: meridian 迁移完成（旧库 $OLD_DB 保留观察期）"
else
  echo "OK(只读校验通过): 预检/表数/行数均为真值，写操作一条未执行——去掉 --dry-run 才真迁移"
fi
