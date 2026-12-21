# W14 /batch「策略清单」退役（裁决 C）· 规格与记档（2026-12-20）

用户复报：`http://127.0.0.1:8082/#/batch` **「这个怎么有两个列表」**。
裁决：**C** —— `/batch` 只留「发起 + 进度 + 结果」，策略清单整块退役，清册唯一主人＝「策略管理」。

## 1. 复报现场（Edge 实测，非推测）

`.app-main` 里两条同级 `.fleet-section` 表格，谁都不像谁的附属：

| 段落 | kicker | 数据源 | 规模 | 行内动作 |
|---|---|---|---|---|
| ① | `Backtest Runs · 回测结果` | `listRuns()`（`@/api/batch`） | 服务端 total **1602**，窗口 50 | 详情 / 日志 / 重跑 / AI 诊断 / 加模拟 |
| ② | `Strategy Inventory · 策略清单` | `listStrategies()`（`@/api/batch`） | 语料 **694** 行（分页 100/页） | 详情 / 回测 |

②的四个维度（分类徽、原因内联、目录、检索）与行内「回测」，`/strategies` 早已各自具备：
分类徽 + reasons 内联展开 + 目录分组折叠（W3-B）、行内「回测」= `handleRunSingle` → `runStrategy(row.ref_id)`、
扫描收录入口也在该页。**同义能力两处主人**，用户每次都要猜哪张是真的——这正是「为什么有两个列表」的根因。

另一处口径撞车（同屏）：页头「在册 **694**」= `summary.inventory` 分类求和（语料在册策略数），
状态汇总带末格「在册 **50**」= **已加载窗口行数**（`BatchStatusBand` 自认）。同一个词两个口径。

## 2. 退役 / 承接映射（能力零丢失）

| 原 `/batch` 清单段能力 | 承接落点 |
|---|---|
| 分类徽 + 原因内联 | `/strategies`（W3-B 已有，含 facet 带与目录分组） |
| 行内「回测」单策略 | `/strategies` 行内「回测」（`runStrategy(row.ref_id)`） |
| 扫描收录 | `/strategies`「扫描收录」按钮（本轮前已在） |
| 目录维度筛选 | **本轮补齐**：`GET /api/strategies` 新增 `folder` + `folders` facet（§3） |
| 页头三个分类计数 | `/batch` 页头计数改**深链** → `/strategies?classification=…` |
| 清单入口本身 | runs 段 kicker 右侧「在册策略清册 · 分类复核 →」 |
| runs 目录筛选 | 保留：`folders` facet 来自 `@/api/batch`（`{limit:1}` 只取 facet） |

删除的死代码：`inventory/invListTotal/invOffset/invFilters/loadingInv` 状态、`fetchInventory` /
`loadMoreInv` / `handleRunSingle` / `classLabel` 方法、`runStrategy`（`@/api/batch`）导入、
`.col-class/.col-reasons/.class-badge*/.reasons-cell/.features` 样式与截断例外。

**顺带抓获的运行时地雷**：轮询收尾仍写 `await this.fetchInventory(true)`（方法已删）——批次跑完
那一刻必 `TypeError`。jsdom 挂载测不到 5s 定时器分支，故守卫 G6 钉源码级「退役方法名不再出现」。

## 3. 后端契约补齐：`GET /api/strategies` 的 `folder` + `folders`

统一登记表端点原先只认 `source/engine/classification/ref_type/ref_id/q/limit/offset`——**没有目录维度**，
`/strategies` 想承接目录筛选必须后端开口（目录只在 `batch_strategies.folder`，靠 LEFT JOIN 带进来）。

- 语义唯一权威 = `app/batch/inventory.py:145 list_strategies`：前缀 `LIKE` + `%` 转义，逐字对齐
  （回归用「与 `list_strategies(folder=…)` 命中集等值」承载，不在测试里复制 SQL）。
- **count 与 rows 必须共用同一份 `FROM + WHERE`**：count 沿用裸 `FROM strategies s` 会
  `no such column: b.folder`（500）；为过编译把 folder 谓词从 count 摘掉 → `total` 涨成全量的假多
  （尾页空白）。`b.id` 是主键，LEFT JOIN 一对一无行放大，未带 folder 时 total 与改动前逐字等值。
- `b.folder` 为 NULL 的 `workspace_file` 行 `LIKE` 得 NULL → 天然不命中（与语料侧同口径）。
- 新响应键 `folders: [{folder, n}]`：镜像 `inventory.get_folders()`——全语料 `GROUP BY`，
  **不受本次任何过滤影响**（下拉计数用）。刻意不调 `get_folders()` 本体（它另开一条连接的
  `batch_transaction`，与外层事务并存有锁风险），复用同一 SQL 文本并在注释指回 inventory。
- 新增 `UnifiedListFolderFilterTestCase` 5 例（前缀命中/total 等值/limit 解耦、folder×classification、
  目录不存在、`cor%25us` 字面转义 + 对照组、无 folder 基线 + facet 形状/排序/求和/不受过滤影响）。
  变异自证：count 摘掉 join → 5 例红（500）；count 摘掉 folder 谓词 → 4 例红（`AssertionError: 6 != 3`）。

## 4. 前端改动

- `/batch`：清单段整块退役；kicker 右侧交接链接；页头 可回测/不支持/待复核 三计数改 `router-link`
  带 `?classification=`；空态文案指回「策略管理」（原文案还让人点已退役的页内「扫描语料库」）。
- `/strategies`：新增目录 select（服务端 facet，带计数）；`filters.folder` 进请求；
  `res.folders` 灌 facet；mounted 走 `reloadFromRoute()` 承接 `?source/classification/folder/q`；
  白名单（source×3、classification×4）外的脏值忽略，`folder` 自由文本。
- **根目录不给选项**：后端 `if folder:` 真值语义下 `folder=""` ＝不过滤，而语料根目录行的 folder
  本就是空串——给「(根目录)」只会渲染一个点了没反应的假筛子（实测真库 facet 无空 folder 项）。
- 状态汇总带末格 **在册 → 已加载**（带 title 说明随「加载更多」增长），消除同屏双口径。

## 5. 深链的两个真问题（第一版实测当场抓获）

1. **同路由只换 query 不重新挂载**：已在 `/strategies` 时改地址栏深链 / 书签跳转，`mounted` 不再跑
   → 页头计数深链「点了没反应」。修法：`watch '$route.query'` → `reloadFromRoute()`，
   **URL 是深链的唯一真相**：query 里没有的维度复位为「全部」，脏值同样复位。
2. **防抖补发重复请求**：`?q=` 灌进 `keyword` 会触发 350ms 防抖，再发一条一模一样的请求。
   修法：`routeHydrating` 一次性抑制位（只吞深链这一次灌入，用户手打照旧走防抖）。

## 6. 门禁与实测

- 前端：`npx --no-install vitest run` **588 例 / 61 文件全绿**（W13 基线 575/59 + `/batch` 退役守卫 6 例
  + `/strategies` 目录/深链 7 例），`npm run lint` 0 错；
  `strategies-index-enhance.spec.js` 钉的「默认请求串逐字 `{limit:20, offset:0}`」仍绿（新能力零新增请求参数）。
- 后端：`test_strategies_unified_api`（21 旧 + 5 新 = 26）、`test_strategy_registry` 8、
  `test_strategies_api` 23、`test_strategy_batch` 19 全绿。逐模块硬超时 runner：61 模块 **910 例**，
  唯一异常仍是已知 landmine `test_jq_wizard_helpers`（真实外网 connect），逐例拆分 `OK=57 / BAD=0 / 跳过 1`；
  合计 **967 绿 / 1 环境阻塞**（W13 基线 962+1 → 本批 +5）。
- Edge 真渲染（`/tmp/w13/c_verify*.js`，1600×1000）：`/#/batch` 只剩 **1** 个 section / **1** 张表、
  kicker 交接链接与三个页头深链在场（`#/strategies?classification=unsupported` 等）；
  `/#/strategies?classification=needs_review&folder=2022年度精选策略` → 请求串
  `?limit=20&offset=0&classification=needs_review&folder=…`、两个 select 回填、窗口 3 / 全库 3；
  脏 query（`classification=不存在`）→ 请求退回 `{limit:20, offset:0}`；夜题下 `/batch` 目检无破版；
  全程 `pageerror` 零。
  - 注：浏览器里的 facet 由探针注入响应桩（`folders` 需后端重启才生效，见 §7），
    「select 发不带 folder / 发 folder」与「facet 渲染」两侧都已各自钉死（vitest H2/H5 + 后端 5 例）。

## 7. 仍未做（留给用户裁决）

- **后端 facet 要生效需重启 gunicorn**（master `34862`，`workers=2`、无 `reload`，cwd 已是本工作树）：
  `kill -HUP 34862` 会回收 worker——**正在跑批会中断**，故本轮不动，等用户点头。
  在此之前 `/strategies` 目录 select 只显示「全部目录」（前端对缺 facet 是安全降级，不报错）。
- `/batch` runs 目录筛选里的「(根目录)」选项 value 是空串＝选了不过滤（同一个 `if folder:` 语义），
  本轮只处理了 `/strategies` 的新控件，旧控件这条 no-op 未动。
- `folder` 前缀 `LIKE` 两侧都没有 `ESCAPE '\'`：sqlite 下 `\` 是字面量、MariaDB 下才是转义符，
  「目录名本身含 %」这种极端目录在两库结果不同。要修真转义必须 inventory 与本端点**同时**加 `ESCAPE`。
- `folders` facet 每请求做一次无索引全表 `GROUP BY batch_strategies`（口径要求全量）。真成瓶颈再加短 TTL 缓存。
- 其余遗留照旧：`/research` 空态无页头、`/vibe` `/agent` 无卡片壳、迁移脚本实际执行窗口、
  legacy `/backtest/strategy-editor` 路由删除、push / PR / 合并与逐波走查（用户自持）。
