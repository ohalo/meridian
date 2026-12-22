# W3 长尾四路重写 · 实现者唯一规格（2026-12-19）

实现者=Qwen4 worker（4 路并行），审核=Qwen3.8，协调者=主线程（vitest/eslint 门禁 + Edge 真机截图走查 + commit）。
「契约事实」均为主线程 2026-12-19 打真后端 `http://127.0.0.1:54321` 实测所得。禁新增/改名字段，禁假数据，禁造端点。

## 0. 全局红线（违一条即打回）

1. **API 零改动**：`api/*.js` 的函数与 URL 不动；页面里调用串、参数、请求体、响应消费字段逐字保留。
2. **script 白名单**：只允许「新增」data 键 / computed / methods（纯 UI：过滤、排序、分组、折叠、格式化、toggle）/ watch。
   **禁止改写既有方法体、禁止删既有方法、禁止改既有 data 初值语义**。协调者会用脚本逐方法体做 brace-match 与 HEAD 逐字比对。
3. dialog / modal / toast / 确认框行为等价；路由行为与跳转目标不变。
4. 全 token 零裸 hex、零裸 px 字号。令牌全集：
   accent accent-hover accent-soft canvas danger danger-hover down font-body font-display fs-body fs-hero fs-lead fs-meta fs-title gold hairline ink ink-2 ink-3 mast-h mast-tabs-h modal-inset-y on-accent overlay page-max radius-ctl rule rule-w series-1 sp-1..sp-6 surface surface-2 up warn（CSS 写 var(--x)）
5. **排印正典**（用户硬偏好，违反=打回）：
   - 禁卡片堆叠：把每个数封成孤岛的 card/chip/沟槽栅格（border + radius + gap 透底）**一律不得新造**。
   - 正典＝编辑式排版：mono 短标签左 / tabular-nums 值右 / 行 hairline 走行 / 组标题 2px solid var(--rule)。
   - **每页最多两处大字**（--fs-title；必要时 --fs-hero 仅一处）；汇总/次级数字用 --fs-lead 或 --fs-body。六个同尺寸大字＝没有重点。
   - 零值/无事发生的状态降静（ink-3 + 400），只有真有事发生的才承重。
   - 长文本单行 ellipsis + :title 全文；数字 tabular-nums；比率族不着涨跌色；显示为 0 不染涨跌色。
   - **同一信息只呈现一次**：概览与明细、表头与单元格不得重复同一标签（表头已名「总收益」，单元格就只摆值）。
   - 可排序表头正典：`th scope="col"` 承 `aria-sort`，内部真 `button` 承点击（键盘可达）；th 自身不挂 @click。
   - 折叠钮：真 button + `:aria-expanded` + `aria-controls`，折叠体用 v-show 保 DOM，id 与 aria-controls 同函数产出（钮不得指空）。
6. **版心宽度正典**：页面根 `max-width: var(--page-max); margin: 0 auto` 即可，宿主已撑满；**新增纵向 flex 壳层承载版心时必须给直接子项 `width: 100%; min-width: 0`**（否则 auto 外边距取消 stretch，宽度退化成 max-content）。壳层**不要挂 `flex: 1`**（会把卡面拉到视口高，内容短时呈大片空洞）。
7. 新能力必须映射本页已有 state 或下方实测契约字段。实查没有就**砍掉并记档**，不许假数据。
8. 只碰 §3 白名单文件。禁 git 写、禁 `npm i`、禁 build、禁碰 Docker/compose、禁改 `src/api/**`、`src/theme/**`、路由表。
9. 自查：`cd frontend && npx --no-install vitest run tests/unit/<你的 spec>`（只跑自己的；全量与 eslint 归协调者）。最多 3 轮修复。
10. 交卷格式：DONE + ASCII 布局图 + 新能力清单（能力→数据源字段→白名单改动位置）+ 白名单 diff 逐条 + 砍掉的能力与原因。

## 1. 实测契约（真后端，2026-12-19）

`GET /api/agent/tasks` → `{ ok, tasks: [ { task_id, status, prompt, model, cwd, permission_mode,
  created_at, finished_at, exit_code, event_count, usage } x6 ] }`
- 实测 status 见 `completed`；`usage` 是嵌套 dict（含 input/cache 等 token 计数）；`exit_code` 可为 0。
- 配套端点（api/agent.js）：`getTask` / `getTaskStages` / `submitTask` / `cancelTask` / `continueTask`。

`GET /api/strategies` → `{ ok, total: 711, items: [ { id, name, engine, source, ref_type, ref_id,
  folder, classification, reasons, source_path, created_at, updated_at } x100 ] }`
- 实测：`engine` 见 `jq`；`classification` 见 `runnable`；`source` 见 `created`；`folder`/`source_path` **可为 null**；
  `reasons` 可为空数组；**total 711 而 items 只 100**（后端截窗——分页/口径必须诚实，禁把 items.length 当总数）。

`GET /api/research/items` → `{ items: [ { id, title, description, tags(数组，实测空), status(实测 ACTIVE),
  kernel(实测 python3), notebook_path, session_status(实测 null), created_at, updated_at } x1 ] }`
- 配套（api/research.js）：`listResearches/getResearch/createResearch/updateResearch/deleteResearch`
  与 `createNotebookSession/getNotebookSession/refreshNotebookSession/stopNotebookSession`。

`GET /api/system/bundle-status` → **实测 25s 无响应（HTTP=000）**。`lib/initStatus.js` 的守卫是 fail-open
（不可达放行），所以页面仍可用。**结论：init 页任何「进度」展示都必须能在该端点慢/挂时优雅呈现，禁假设它秒回。**

## 2. 逐路裁定与能力分诊（先诚实，再动手）

### W3-A `pages/AgentTasks.vue`｜数据最厚，做足
本质场景：agent 任务舰队控制台（CI 队列 + 日志）。结构：报头 → 状态汇总带（`status` 本地 reduce，
零值降静，异常态可点联动过滤）→ 任务表（task_id mono / status / model / prompt 截断+:title /
created_at 龄期 / 耗时由 created_at~finished_at 算 / exit_code / event_count；表头本地排序）→ 选中任务详情
（`getTaskStages` 阶段 + `usage` 令牌计数分组表）。日志类区域复用 `components/workbench/ConsolePanel.vue`
（props：outputText/loadingLog/lastRunId，emits fetch/clear）——判定不复用则记档原因。
新能力全部须落在 tasks 行字段与 getTask/getTaskStages 上；实查无字段的能力砍掉记档。

### W3-B `pages/StrategiesIndex.vue`｜711 项的检索面（增强批，5 区正典骨架不动）
本质场景：跨引擎策略库检索（711 条，后端只回 100 条窗口）。新能力：
①`folder` 目录分组切换（null 归「(根目录)」，组头计数 + 可折叠）；②`engine` / `source` / `classification`
维度 chip 即时过滤 + 各自计数（本地 computed，**不改原 fetch 参数**）；③检索框即时本地过滤 + 命中分段高亮
（**禁 v-html**）；④`reasons` 非空（不可运行）行的原因内联展开，禁 tooltip-only；
⑤「共 N 条」口径诚实：`total` 与 `items.length` 分列呈现（如「窗口 100 / 全库 711」），禁把窗口数当总数。
既有 5 区正典骨架与 `tests/unit/StrategiesIndex.spec.js`（5 例）是冻结锁，必须继续全绿。

### W3-C `pages/ResearchNotebook.vue`｜**Jupyter iframe 生命周期冻结**
本页含 iframe 引导/恢复的脆弱逻辑（`frameNonce`、`iframeReadyTimer`、`isBootstrapping`、
`iframePathRecoveryTried`、bootstrap 轮询等）——**这些状态与相关方法体一行都不许动，也不许改其调用时机**，
只允许在其之外新增呈现层。允许做的：①研究列表侧栏的**标题/描述检索**（`title`/`description` 本地过滤）；
②**标签面**：`tags` 是数组（实测为空）——空态必须诚实呈现「暂无标签」并给出标签来源说明，
**禁编造标签、禁假计数**；③`status` / `session_status`（实测 null）状态徽与「会话未启动」空态；
④`updated_at` 龄期徽。本页**没有 mount spec**：须新增 `tests/unit/research-notebook.spec.js`，
但**只覆盖新增呈现层**，不得断言 iframe 引导时序（那属冻结区）。

### W3-D 两个小页（`components/ExperimentalFeatures.vue` + `pages/VibeResearch.vue`）
- `ExperimentalFeatures.vue`：**文件名名不副实，真身是 `name: 'SystemInit'` 的系统初始化页**（路由 `/setup/init`）。
  本次只做呈现：向导步条（bundle 检查 → 下载 → 就绪 三态步进）+ 进度文案层级。
  因 `bundle-status` 实测可 25s 不返：**必须保证慢/挂时页面不空转、不误报成功**，步条不得停在「假进行中」。
- `VibeResearch.vue`：data 仅 `vibeBase` / `draftBase` / `frameKey` 三键，**无任何会话数据**——
  原计划「会话侧栏」**判为无数据支撑，砍掉并记档**（禁假数据）。允许做的：URL 输入与生效状态的呈现层级、
  iframe 载入/失败兜底（新窗口）状态呈现、localStorage 覆写与默认值的可解释性（当前用的地址、来源是覆写还是默认）。

## 3. 文件白名单（4 路写集互不相交）

- A：`frontend/src/pages/AgentTasks.vue`、`frontend/tests/unit/agent-tasks.spec.js`
- B：`frontend/src/pages/StrategiesIndex.vue`、`frontend/tests/unit/strategies-index-enhance.spec.js`（新文件，勿改既有 StrategiesIndex.spec.js）
- C：`frontend/src/pages/ResearchNotebook.vue`、`frontend/tests/unit/research-notebook.spec.js`
- D：`frontend/src/components/ExperimentalFeatures.vue`、`frontend/src/pages/VibeResearch.vue`、
      `frontend/tests/unit/system-init-steps.spec.js`、`frontend/tests/unit/vibe-research.spec.js`

新增子组件只放对应命名空间（`components/agent/`、`components/strategies/`、`components/research/`），
文件名带本页前缀防撞，各自配 mount spec（spec 名一并算入白名单）。

Spec 要求：mount spec；`vi.mock` 对应 `@/api/*` 模块（**不依赖后端在跑**）；至少钉
①真契约灌数后关键 DOM 在场；②新能力行为（过滤/排序/分组/计数/龄期）；③API 调用串与参数逐字未变
（`toHaveBeenCalledWith`）；④「总数口径」与「零值降静」两处若涉及必须钉住。写法仿
`frontend/tests/unit/market-data-packages.spec.js`。

## 4. 收口记档（协调者，2026-12-19）

### 4.1 门禁
- `npx vitest run`：**478 例 / 52 文件全绿**（W3 前基线 446/47 → +32 例 +5 文件，零回归）。
- `npx eslint --no-fix src tests`：**0 错**（W3 唯一残留是 `research-notebook.spec.js`
  导入了未使用的 `createResearch`，已删）。

### 4.2 红线2 机器核验（`/tmp/measure/redline2.py`、`/tmp/measure/datakeys.py`）
- 逐方法体 brace-match 与 HEAD 比对：5 个文件的既有成员**零改写、零删除**；新增成员
  A 15 / B 19 / C 4 / D 8（watch 同名项计入 D）。
- `data` 初值逐字核验：HEAD 键 17/37/14/3/5 全部保留且初值**逐字相同**，只追加纯 UI 键
  （A `statusFilter/sortKey/sortDir`；B `chipFilters/collapsedFolders/expandedReasons`；
  C `researchQuery/researchList/researchListLoading/researchListError`；D `frameState/baseSource`）。
- 两度「假阳性」记档以免重蹈：①`keywordTimer: null` 与 `pendingScannedOnly` 被 diff 判为删除，
  实为对象末位成员补逗号（键仍在 `StrategiesIndex.vue:522`）；②脚本把字符下标当行号用
  致 `data` 键提取恒为 0——**核验脚本自身也要被测**，别信第一版输出。
- API 调用点全等比对：仅 ResearchNotebook 多出 `await listResearches()`（api 层既有函数、
  默认无参、GET `/api/research/items`、`src/api/research.js` 未改），属规格内消费既有端点。

### 4.3 审核者裁定（Qwen3.8-Flash-Next，只读）
总判 **PASS**：BLOCKER 0 / IMPORTANT 0 / MINOR 3。逐条独立复核了红线 1/2/3（路 C iframe 冻结）
/排印正典/假数据/SystemInit 慢挂/令牌与安全，全部实文件对质。审核者另自行纠正两处潜在误报
（HEAD 既有 `11px`、HEAD 既有 `detail.attempt|error|stages`），并指出新 filter-note 实际**修好了**
HEAD 的口径 bug（`git show HEAD` 的「命中 total 条」把总数当命中）。

### 4.4 修复批（审核 3 MINOR + 协调者自查 2 项）
1. `AgentTasks.vue` 耗时进位可读化：新增 `fmtElapsedCompact`（ms→s→m s→h m→d h），
   `taskElapsed` 改走它。真机对照：`3778m 47s` → `2d 14h`、`3817m 16s` → `2d 15h`。
   既有 `fmtDuration` 一字未动，仍供 usage 明细（跨小时明细保留 m/s 精度是有意分工）。
2. `AgentTasks.vue` 状态过滤提示去重：`命中 N / M 项` 删除——N 即状态带该格计数、
   M 即页头「项在册」，同一信息只呈现一次；spec 改钉「提示行不含『命中』+ 该格计数为真值」。
3. `VibeResearch.vue` 载入态诚实：`已载入` → `无载入错误`，并加 `frameStateHint` 到 `:title`。
   根因：浏览器对 X-Frame-Options 拒绝内嵌的 iframe 通常仍触发 `load` 而非 `error`，
   原 `@load` 文案会在页面明明空白时谎称「已载入」；`新窗口` 兜底链接本就常驻页头。
4. `layoutWidthGuard.spec.js` 新增「全幅例外登记表」：实测全站仅 3 页页根不封顶
   （ResearchNotebook / VibeResearch 是 iframe 工作台有意全幅，StrategyEditor 是待删 legacy），
   2560 视口下实测 2528 vs 其余页 1600 居中。登记表逼后续新增页显式表态，防宽度静默漂移。
5. `research-notebook.spec.js` 未使用导入清理（见 4.1）。

### 4.5 真机走查（Edge headless，`/tmp/measure/w3shoot.js`，5 页 × {1600,2560}）
- 横向溢出 **0**，`pageerror` **0**。
- 1600 视口：5 页页根齐一 **1568**（x=16）。2560 视口：agent/strategies/setup-init
  **1600 居中**（x=480），research/vibe **2528 全幅**（登记表内例外）。
- 孤岛方框（border+radius+实底且 >120×40）：agent `agent-table-wrap`、strategies `page-container`、
  research `state-card`（bootstrap 态）、setup-init `init-card`（首屏引导）——全为 HEAD 既有，
  本轮新增面（状态带 / facet chips / 目录组头 / 研究列表栏）实测**零新造方框**。
- `/setup/init` 慢接口路径实测诚实：步条显示「01 bundle 检查 · 等待响应」+「等待状态接口首次响应」，
  **无假进行中、无提前就绪**（`bundle-status` 实测可 25s 不返）。

### 4.6 砍掉与延迟（诚实记档）
- VibeResearch「会话侧栏」：data 仅 `vibeBase/draftBase/frameKey`，无任何会话数据 → **砍**，禁造假。
- AgentTasks 未复用 `components/workbench/ConsolePanel.vue`：该组件面向单次回测输出流
  （props `outputText/loadingLog/lastRunId`），与本页「事件时间线 + 阶段」双栏结构不同形，
  强行复用要改其 props 契约（违红线1/2）→ **不复用**，记档。
- `.mono` 的 `font-family: monospace` 仍未令牌化（本轮未扩令牌）→ 留打磨批。
