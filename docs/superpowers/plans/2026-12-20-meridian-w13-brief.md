# W13 迁移脚本真只读校验 + 统一删除历史级联选项 · 规格与记档（2026-12-20）

接手上一会话（`01a28c87…` → `01a28e7b…`）挂着的两项，均为用户已点头（「按顺序执行，都改」）
但被打断的活。本批不动后端接口、不执行迁移、不删 legacy 路由、不 push/PR/merge、
不重启任何容器与用户的本地后端进程。

## 1. `scripts/migrate-to-meridian.sh --dry-run` 从「自证式永真」改成真只读校验

### 缺陷（旧实现）

`run_sql()` 在 DRY 分支里 **echo 计划文本**、根本不碰库，而预检是：

```bash
run_sql "SHOW DATABASES LIKE '$OLD_DB';" | grep -q "$OLD_DB" || { echo "FAIL: 源库不存在"; exit 1; }
```

grep 命中的正是自己刚 echo 出来的那句计划文本 → **预检永真**；表数 / 行数比对同理全是字符串
自比，脚本最后照样打 `OK: meridian 迁移完成`。它只能打印计划，却长得像「迁移前已校验」，
是最坏的一类假证据。容器不可达时也一样假通过。

### 收口

- 读写分通道：`query_sql`（只读，**DRY 也真打库**）与 `exec_sql`（写语句，DRY 只打印
  `PLAN(未执行)`）。只读通道自带两道拒写闸：首动词白名单
  （`SELECT|SHOW|DESCRIBE|DESC|EXPLAIN`）+ 拒多语句（防 `SELECT 1; DROP …` 夹带）。
- 预检改真值判定：源库不存在 → FAIL；源库表数非正整数 → FAIL（空库无迁移对象）；
  目标库存在性/表数一并实测并如实打印。
- 逐表行数为真值：目标库不存在时打印「基线 t: old=N（未导入，暂无对照）」，
  不再拿 echo 字符串假装相等；DRY 期的目标库漂移只 WARN（尚未导入，不是错误），
  执行期漂移仍 FAIL。
- 可执行性前置：`command -v "${COMPOSE%% *}"` 不中就 FAIL 退出——环境问题不得伪装成校验结论
  （本机开发 shell 无 docker，正是这条最先撞上）。
- 参数收紧：未知参数 exit 2（旧版 `[[ "$1" == --dry-run ]]` 把 `--dryrun` 静默当正式执行）。
- 收尾文案分叉：DRY → `OK(只读校验通过): …写操作一条未执行`；执行 → 原有 `OK: meridian 迁移完成`。
- `~/.legacy-app → ~/.meridian`：DRY 除打印计划外，另打印两目录的**实测存在态**。

### 回归 `backtest/tests/test_migrate_to_meridian_script.py`（7 例）

无真 mariadb，用假 `docker` shim 顶掉容器通道：按 fixture 回答只读查询，并把收到的每条
argv 记日志（`COMPOSE` 可覆写，顺带演「二进制不存在」）。

- dry-run 取到的是 fixture 真值（`源库 legacy-app: 3 表`、`基线 t2: old=20`），且日志里
  只出现 `SELECT/SHOW`，无 `mariadb-dump`/`RESTORE`/`CREATE DATABASE`，HOME 目录零搬运；
- **源库不存在必须 FAIL**（旧实现在这里必假通过——本例即变异检验）；
- 源库空表 FAIL；目标库已存在且行数漂移 → 只 WARN 且零写语句；
- 执行态：建库授权与 restore 必须出现，dump 库名改写生效（`USE \`meridian\``、旧
  `CREATE DATABASE \`legacy-app\`` 已剥），HOME 目录完成改名；
- compose 二进制缺失 → exit 1 且打 `FAIL: 找不到`；未知参数 → exit 2。

踩坑记档：bash 在 UTF-8 下把全角括号算进变量名（`$DUMP（` → `unbound variable`），
变量紧邻 CJK 标点一律写 `${VAR}`。

## 2. 统一删除确认框加「同时清理历史运行产物」显式选项（默认关）

### 背景（P2 裁决①）

`DELETE /api/strategies/<uuid>` 只摘登记表行 + 工作台源码文件/`.meta.json`，
**从不**清理历史 legacy 回测任务与产物；该能力此前**只有 legacy 入口**
（`/backtest/strategy-editor` 的 `deleteStrategyCascade`，契约已由 `strategy-deletion.spec.js`
12 例钉住）。要在删除 `/backtest/strategy-editor` 前不丢能力，只有两条路：① 落到统一删除流程；
② 后端承担级联。本批走 ①（前端可逆、不动后端）。

### 实现

- `frontend/src/utils/strategyDeletion.js`：抽出 `resolveTargetIds`（改名别名展开，
  `[0]` 恒为真身），新增导出 `purgeStrategyRuns(strategyId)`——只做「按真身+别名展开后
  逐条清 job」，不删策略本身；`deleteStrategyCascade` 改为复用同一展开，
  请求序列逐字不变（12 例守卫仍绿）。
- `frontend/src/pages/StrategiesIndex.vue`：删除/解除登记确认框加
  `.dialog-purge` 复选框，**默认 OFF**；勾上才在 `confirmDelete` 内
  先 `purgeStrategyRuns(row.ref_id)` 再 `deleteStrategy(row.id)`。
  - 用 `ref_id` 不用登记表 uuid：统一运行链就是按 `strategy_id = ref_id` 落 job
    （`app/strategies_engines.py` 的 `body = {"strategy_id": row["ref_id"]}`）；
  - 任一行清理失败 → 该行**不进删除**（避免「策略没了、历史还在」的半态），
    错误文案前缀 `历史运行清理/删除中断：`；
  - 提供条件：每行都能解析出 `ref_id` 才显示该选项（解析不出就不给「勾了但没清」的假承诺）；
  - 勾选态三处复位：开框、关框、跑完，避免下次误清；
  - 成功文案并入清理数：`清理历史运行 N 个` / `历史运行无可清理`（零值口径诚实）。
- 回归 `frontend/tests/unit/strategy-delete-purge-option.spec.js`（7 例）：默认 OFF 且零历史请求、
  勾后用 `ref_id` 且严格「先清后删」（按调用序断言）、批量逐行各自 `ref_id`、零值文案、
  清理失败不调统一删除端点、缺 `ref_id` 不提供选项、勾选态不残留。
- 真机复核（Edge 无头 1600x1000）：确认框内选项在场、默认未勾、day/night 正常，点取消即关，
  **未执行任何真实删除**。

## 3. 报告页（`/#/reports/:source/:id`）也上正典（用户复报）

同一条家规往下扫，报告详情页还有两处「另一套语言」：

- **页内内容页签条是第三形态**：`RunReport .tab-nav` 自带 `background: var(--surface-2)`
  灰底带 + `1px hairline` 下沿 + 13px 非 mono 标签 + 2px 透明下划线自拼；
  全站只承认「透明条 + 2px rule + mono 标签」（报头 `.mast-sub`、板块 `.page-subnav`）。
- **页内水平缩进 30px**：`.tab-panel` `padding: 22px 30px 30px`、`.export-row` `8px 30px`、
  `.kpi-band` `14px 14px 16px` + `.kpi-cell` 16px（=30px）——页头在 16px、内容在 47px，
  比全站页内缩进多一整档。

收口：

- `theme/global.css` 增补**标签正典** `.subnav-tab`（mono + 2px 活跃下划 + 透明底，
  激活态 `.is-active`/`.active` 两支都认），页签条本体继续用 `.page-subnav`；
  `.page-subnav` 的 `justify-content` 由 `space-between` 改 `flex-start`——
  两端分置是 `.page-mast`（页题 + 动作区）的职责，8 枚内容页签被拉到整幅宽会看着像另一套导航
  （板块壳只挂一个子节点，两种取值同形，实测无变化）。
- `RunReport.vue`：页签条改挂 `page-subnav tab-nav` + `subnav-tab tab-btn`，scoped 只留
  `<button>` 元素复位；缩进三处 30px → `var(--sp-3)`（`.kpi-band` 带体归零，缩进交还 `.kpi-cell` 16px）。
- 守卫新增 **R7**：凡挂 `.page-subnav` 的元素，其同挂类在 scoped 里不得再声明
  `background/padding/border-bottom`（灰底带即违例）；并钉报告页已用正典类、
  标签排印正典只存在于 `global.css`。1 例自检：造灰底带 + 抢回内边距必须变红。
- 真机实测（Edge 无头 1600x1000，day/night）：页头 x=16、页签条 x=17（卡片 1px 边框）、
  条内边距 `8px 16px`、下沿 `2px var(--rule)`、标签 `ui-monospace 12px`、活跃下划 `2px accent`、
  内容 x=17 内边距 16px；数据板块页签条渲染逐像素未变。

## 4. 门禁

- 前端：`npx --no-install vitest run` **575 例 / 59 文件全绿**
  （W12 后 566/58 + 删除级联 7 例 + 页签条正典守卫 2 例），`npm run lint` 0 错；
  `strategy-deletion.spec.js` 12 例仍绿（重构未改契约），
  `RunReport.spec.js`/`UnifiedReport.spec.js`/`printStyles.spec.js` 44 例仍绿（未动行为与打印选择器）。
- 后端：**962 例绿 / 1 例环境阻塞**（总 963 = W10 基线 955 绿 + 本批新增 7）。
  跑法沿用 W10 的逐模块硬超时口径（`python -m unittest discover` 整跑会撞上已知 landmine
  `test_jq_wizard_helpers.test_order_style_equal_split_fallback` 的真实外网 connect，
  `SYN_SENT` 无返回 → 整跑假死）：逐模块 runner 计 905 例（61 模块）全绿、
  仅该模块 TIMEOUT，再对该模块逐用例拆分跑 `OK=57 / BAD=0 / 跳过 1`。
  新增 `backtest/tests/test_migrate_to_meridian_script.py` 7 例全绿。

## 5. 仍未做（留给用户裁决）

- 迁移脚本的**实际执行**窗口（需真容器 + 用户点头）；legacy `/backtest/strategy-editor` 路由删除；
- 后端承担级联（裁决②）不再需要，但如果希望「删除」语义只有一条实现路径，可另开一批；
- push / PR / 合并与逐波走查：用户自持。
