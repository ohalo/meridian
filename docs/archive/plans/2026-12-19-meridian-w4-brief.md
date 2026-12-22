# W4 报告页增强 + 策略页双击 · 实现者唯一规格（2026-12-19）

实现者=Qwen4 worker（3 路并行），审核=Qwen3.8，协调者=主线程（vitest/eslint 门禁 + Edge 真机
截图走查 + commit）。「契约事实」均为主线程实测所得。禁新增/改名字段，禁假数据，禁造端点。

## 0. 全局红线（违一条即打回）

1. **API 零改动**：`src/api/*.js` 的函数与 URL 不动；页面里调用串、参数、请求体、响应消费字段
   逐字保留。协调者用脚本逐调用点与 HEAD 做全等比对。
2. **script 白名单**：只允许「新增」data 键 / computed / methods（纯 UI）/ watch。
   **禁止改写既有方法体、禁止删既有方法、禁止改既有 data 初值语义**。协调者用脚本
   逐方法体 brace-match 与 HEAD 逐字比对，并逐键核验 data 初值。
3. **路 D 冻结**：`components/RunReport.vue` 由协调者本人改，worker 一律**不得触碰**。
4. **禁 v-html**（新增呈现层）。既有 v-html 不动。
5. **禁假数据**：新能力用到的每个字段必须存在于 §1 实测契约。没有数据支撑的能力**砍掉并记档**。
6. **令牌**：零裸 hex 色、零裸 px 字号。令牌全集见 `src/theme/tokens.css`：
   accent / accent-hover / accent-soft / canvas / danger / danger-hover / down / font-body /
   font-display / fs-body / fs-hero / fs-lead / fs-meta / fs-title / gold / hairline / ink /
   ink-2 / ink-3 / mast-h / mast-tabs-h / modal-inset-y / on-accent / overlay / page-max /
   radius-ctl / rule / rule-w / series-1 / sp-1..sp-6 / surface / surface-2 / up / warn。
7. **排印正典**：禁新造 card/chip/沟槽栅格孤岛方框（border+radius+透底）；每页最多两处
   `--fs-title`；汇总数字用 `--fs-lead` 且 `font-variant-numeric: tabular-nums`；零值降静
   `--ink-3`；同一信息只呈现一次；可排序表头 `th scope=col`+`aria-sort`+内部真 `button`
   （th 不挂 @click）；折叠钮 `aria-expanded`+`aria-controls` 指向真 id，折叠体 `v-show` 保 DOM。

## 1. 实测契约与现状（2026-12-19 主线程实测）

- 报告页链路：`pages/UnifiedReport.vue`（503 行，取数 + 页头 + 邻居钮）→
  `components/RunReport.vue`（657 行，**tab 与全部呈现**，协调者独占写）。
- `RunReport` 的 tab 清单（`RunReport.vue:252` 起）：`charts 图表 / kline K线 / perf 绩效 /
  trades 交易`，`caps.positions` 真时追加 `positions 持仓`，再恒追加
  `attribution 归因 / studio 组合工作室 / validation 稳健性`。状态键 `activeTab`（初值 `'charts'`）。
- `report` 对象上**可直接纯前端取用**的字段（导出只准用这些，禁发新请求）：
  `kpis[]({label,value})`、`metrics[]({label,value})`、`metricsNote(string)`、
  `trades[]`、`positions[]`、`equity({dates[],nav[],benchmark_nav[]})`、
  `capabilities({})`、`source`、`id`、`error`、`notice`。
  ⚠ `trades[]` / `positions[]` 的**元素字段名未经主线程实测**——worker **必须先自己实测**
  （`curl -s http://127.0.0.1:54321/api/reports/job/4ca85b04600c42918b4c30aa8d06005d`
  或 `.../api/reports/batch/7688bd2603904b23b1564febdc925cb3`，也可读
  `components/report/KlineTab.vue` / `PositionsTab.vue` 里既有消费字段反推）。
  实测不到某字段就**不要导出它**，更不许猜一个键名。
- 全局样式入口：`src/main.js:4-5` 依次 import `./theme/tokens.css`、`./theme/global.css`。
  **main.js 由协调者改**（路 B worker 只写 `src/theme/print.css` 本体）。
- 全仓实测：`@media print` **零处**；CSV 工具**零处**（`src/utils/`、`src/lib/` 全无）。
  两处均为「从无到有」，不得顺手改屏显样式。
- `src/lib/navSections.js` 是**站段六板块导航**（概览/策略/回测/实盘/研究/数据），
  与「页内锚点」**无关**，不要拿它当页内锚点用。
- 后端 `http://127.0.0.1:54321` 在跑；前端 dev server `http://127.0.0.1:8082/`（hash 路由带 `/#/`）。
- 报告页 URL：`#/reports/job/4ca85b04600c42918b4c30aa8d06005d`、
  `#/reports/batch/7688bd2603904b23b1564febdc925cb3`。

## 2. 逐路裁定

### 路 A｜`src/lib/exportCsv.js`（新）＋ `tests/unit/export-csv.spec.js`（新）
纯前端 CSV 导出工具，**零依赖、零请求、零 DOM 假设**（下载函数需 jsdom 可测）。
**导出 API 契约必须逐字如下**（协调者按此签名并行接入 `RunReport.vue`，改签名即冲突）：

```js
// columns: [{ key: string, label: string, format?: (cell, row) => string }]
// rows: object[]  → 返回不含 BOM 的 CSV 文本（\r\n 行分隔，RFC4180 引号转义）
export function toCsv(columns, rows)
// 追加 UTF-8 BOM（Excel 识别中文必需），Blob + a[download] 触发下载并 revokeObjectURL
export function downloadCsv(filename, csv)
```

必须做到：
- 表头行取 `label`；数据行取 `key`，有 `format` 走 `format(cell, row)`。
- 引号转义：字段含 `"` `,` `\n` `\r` 时整字段加双引号，内部 `"` 翻倍。
- `null` / `undefined` → 空串（**不是** `"null"` / `"undefined"` / `"NaN"`）。
- 前导 `=` `+` `-` `@` 的字符串做 **CSV 注入防护**（前置单引号），这是安全项，必须有测试钉住。
- 数字不得被格式化成千分位（Excel 会把 `1,234` 拆两列）；`Number` 原样输出。
- 空 `rows` → 只出表头行（不抛错、不返回空串）。
- `downloadCsv` 文件名补 `.csv` 后缀（已有后缀不重复补）。
- **不得**在 lib 里 import 任何 vue / api 模块。

### 路 B｜`src/theme/print.css`（新）＋ `tests/unit/printStyles.spec.js`（新）
打印样式表，只在 `@media print` 内生效，**屏显一行不得受影响**。
- 先读 `src/theme/tokens.css` 与 `src/theme/global.css`，沿用既有变量名，**不新增变量**。
- 目标（选择器请以真实存在的类名为准，实测见 global.css / App.vue / RunReport.vue）：
  ①隐藏站段导航 `.app-nav`/`.mast-*` 页签条、`.sec-actions`（按钮/输入/邻居钮）、
  `.doc-meta` 里的运行时噪音；②正文改浅底深字（打印省墨且可读），
  用 `background:#fff`/`color:#111` 之外的做法——**用既有令牌名做覆盖**（如把
  `--ink`/`--canvas` 在 print 媒体里重赋值为浅底深字），保证组件零改动即整体反相；
  ③表格去横向滚动、`table` 不跨页断行（`tr{break-inside:avoid}`），
  标题与后继不分离（`h2,h3{break-after:avoid}`）；④`.report-state`、加载态、空态可打印；
  ⑤`@page { margin: 14mm }`。
- 禁 `!important` 堆砌（能靠媒体作用域解决就不要 important；确需则逐条注明理由）。
- spec 用 fs 读 `src/theme/print.css` 文本钉：`@media print` 在场、令牌重赋值块在场、
  零裸 hex（**#111 之类一律禁止**，必须走令牌）、`@page` 在场、且文件里不出现 `screen` 规则。

### 路 C｜`src/pages/StrategiesIndex.vue` ＋ `tests/unit/strategies-index-enhance.spec.js`
「双击进编辑」增强（P1 遗留）。现状：单击行 = `handleRowClick`（选中/取消选中），
行内已有「查看」钮 `goView(row)`。
- 先读既有 `handleRowClick` / `goView` / `isMirrorRow` / `isBuiltinRow` / 行内 `@click.stop`
  的单元格（选择框单元格、操作列都已 `.stop`）。
- 要求：在行的**非交互区**双击 → 等价「查看」（走既有 `goView`，不新增路由、不改 API）。
- 必须解决与单击的抢事件：双击必然先派发两次 `click`。做法自选，但要诚实：
  例如 `handleRowClick` 延后到 `dblclick` 竞争窗口之外再落地（`setTimeout` + `beforeUnmount`
  清理），或双击时把单击造成的选中态**回滚**到双击前。**禁止**直接删掉单击选中能力。
- 镜像行 `isMirrorRow(row)` 无源码可编 → 双击**不得**进编辑，按既有语义处理并给可解释提示。
- 新增 data 键只允许放定时器/竞态句柄这类纯 UI 态；既有键初值一字不动。
- 键盘可达不得退化：行内既有 `button` 语义保持；若给行加可操作提示，用 `title`，
  不要把 `tr` 改成 `role=button`（表格语义会坏）。
- 既有 `tests/unit/StrategiesIndex.spec.js`（5 例）与 W3 的 `strategies-index-enhance.spec.js`
  **必须继续全绿**；新断言只追加到 enhance spec，**不要改前者**。

## 3. 文件白名单（3 路写集互不相交）

- A：`frontend/src/lib/exportCsv.js`、`frontend/tests/unit/export-csv.spec.js`
- B：`frontend/src/theme/print.css`、`frontend/tests/unit/printStyles.spec.js`
- C：`frontend/src/pages/StrategiesIndex.vue`、`frontend/tests/unit/strategies-index-enhance.spec.js`

协调者独占（worker 禁触）：`components/RunReport.vue`、`pages/UnifiedReport.vue`、
`src/main.js`、`src/theme/tokens.css`、`src/theme/global.css`、`src/api/**`、
`tests/unit/StrategiesIndex.spec.js`、以及本规格文件。

## 4. 工具层陷阱（务必读，全是实测踩过）

- **`rg -rn pat` / `-rln` 会把 `n`/`ln` 当成 `-r` 的替换值**，输出被改写＝假象不是文件坏了。写 `rg -n`。
- **`apply_patch` 会把 `[` 写成 `<`**（`identifier[`、`const [`、`([` 高发）→ 每次打补丁后
  `grep` 复核；能用 `indexOf/filter/slice/join/.at(i)` 就别用下标。
- **`apply_patch` 必须以 `*** End Patch` 结尾**，否则整批原子拒绝（一个补丁都不落）。
- hunk 必须行号升序。
- 未加引号的 heredoc 里反引号＝命令替换，会炸文档/提示词。
- 测试环境是 **jsdom**：无排版引擎（宽度量不了）；`isVisible()` 不反映 `v-show`。
  `URL.createObjectURL` / `a.click()` 需自行 stub。
- 门禁自查命令（写完必须跑，贴出真实数字）：
  `cd frontend && npx --no-install eslint --no-fix src tests` 与
  `npx --no-install vitest run`。**不许谎报绿**。

## 5. 交付格式

最后一条消息给出：①改动文件清单（绝对路径）；②新增 data/computed/methods 名单；
③§1 里 `trades[]`/`positions[]` 的**实测字段名**与你实际导出列的取舍理由；
④门禁真实数字；⑤自检：红线 1/2/4/5/6/7 逐条 PASS 或自报违例。

## 6. 收口记档（协调者，2026-12-19）

### 6.1 门禁与核验
- `npx vitest run`：**513 例 / 55 文件全绿**（W3 收口基线 478/52 → +35 例 +3 文件）；
  `npx eslint --no-fix src tests`：**0 错**。
- 红线2 机器核验（逐方法体 brace-match + 逐键 data 初值）：RunReport 仅**新增**
  `positionsAreDaily / exportSets / exportDataset`，UnifiedReport 仅新增 `printReport`，
  其余文件既有成员零改写；六个页面/组件 data 初值**逐字未变**。
- 唯一既有方法体改写＝`StrategiesIndex.handleRowClick`，**协调者本人有意为之**（见 6.3），
  非 worker 漂移；`src/api/**` 零改动。
- worker 写集核对：三路各自只写了白名单内文件，`git status` 无越界产物。

### 6.2 审核者裁定（Qwen3.8-Flash-Next，只读）
总判 **PASS**：BLOCKER 0 / IMPORTANT 0 / MINOR 3。逐条核了 API 零改动、script 白名单、
导出正确性与诚实性（列键是否全在 `src/api/report.js` 归一契约内）、exportCsv 八项安全/
正确性是否**真的被测试钉住**、print.css 屏显零影响与 `--canvas` 白字白底风险、令牌与排印、
打印语义一致性。审核者明确拒跑并拒报门禁数字（只读沙箱），绿由协调者本机自证。

### 6.3 修复批与改判（含对实现者有利的事实纠正）
1. **改判：P1「StrategiesIndex 双击进编辑」是已完成项，不是待做项。** 实测 HEAD 的
   `handleRowClick` 函数体即 `goView(row)` → `router.push('strategy-edit')`，单击行已直达
   编辑器（冻结 spec 双重钉死）。W4 路 C 原样实现了 `@dblclick` 路径，协调者**整体打回**
   （`git checkout`）：同一次手势的两次 click 会先跳走，`dblclick` 再在未挂载的行上触发
   第二次导航——冗余且有害。路 C worker 自己上报了「规格 §2 现状与 HEAD 实测不符」，
   是它发现了我写错的前提，这点记档表扬。
2. **真缺口改修**：镜像行（聚宽模拟实盘快照）原在 `goView` 早退，整行点击**静默无反馈**
   ——用户既没跳转也没解释。改为走既有 `showMessage(..., 'error')` 通道说明原因，
   零新增 data 键、复用既有 `toastTimer` 清理，非镜像行 push 行为一字未变。
3. `print.css` **不**展开非激活页签（协调者裁定，与实现无关）：图表按 tab 惰性 init，
   未激活页签的容器从未 init，强行展开等于印一堆空图表框，比只印当前视图更误导。
   打印钮 title 因此如实写「仅当前页签；全量数据请用导出 CSV」。
4. **注入防护数值豁免**（审核 MINOR）：`-3.1%` 这类负收益显示串原会被一刀切加前导单引号，
   Excel 里露出可见的 `'`，把最该看的收益列弄脏。改为整串形如
   「符号 + 数字(可千分位/小数) + 可选 % ‰ x 倍」时免防护；`-1+1`、`+cmd|calc`、`@SUM(A1)`
   仍照旧防护。并钉「免防护」与「含逗号仍整体加引号」两条规则并存。

### 6.4 真机走查（Edge headless，`/tmp/w4/w4shoot.js`）
- 报告页 job 实例：导出条实测 `净值序列 45 / 成交明细 1 / 持仓 0[disabled] / 完整指标 50`
  ——计数即真值，零值钮自动禁用且 title 自证原因；横向溢出 0，`pageerror` 0。
- 打印态（`emulateMedia({media:'print'})`）：`body` 实测白底黑字、`.tab-nav` 与
  `.masthead` 与 `.export-row` 全 `display:none`、`.tab-panel` 可见数 **1/9**
  （与「仅当前页签」文案一致）；成交台账与完整指标全量落纸不裁切。
- 报告页 batch 实例本次未渲染出 tab（该 run 为错误/告知态）——属既有取数结果，非本轮引入。

### 6.5 砍项与延迟（诚实记档）
- 页内锚点导航：**砍**。`src/lib/navSections.js` 是站段六板块导航，与页内锚点无关；
  报告页已有 9 个 tab 承担分段导航，再加一列页内锚点属同一信息二次呈现，违排印正典。
- 打印「完整报告（全页签）」：见 6.3 第 3 条，因 echarts 惰性 init 而**不做**。
- `kpis` 未做独立导出：KPI 带是 `metrics` 的子集且同为屏显口径，单独导出＝重复信息。
- 打印态徽标（`.source-paper` 等以 `--ink`/`--surface-2` 作背景者）会印成实心黑框，
  可读但费墨 → 留打磨批（审核 MINOR）。
