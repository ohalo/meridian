# 子午 Meridian · 计划 3（换肤 + 图表单色化 + 删桥）实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把 38 个旧 SFC 全量换成编辑部灰度令牌配色（1,715 处硬编码色清零），建立 ECharts/Chart.js/手写 canvas 的令牌主题工厂（K 线空心涨/实心跌），删除过渡桥 legacy-vars.css 与 45 处 `.dark-mode` 死规则，并消化计划 2 执行台账全部 9 条。

**Architecture:** 令牌仍是唯一颜色源（tokens.css 扩 4 个非色/叠加令牌 + global.css 扩全局纪律条款）；逐文件换肤走统一「七步协议 + 映射字典」，不做模板重构；图表统一走新建 `src/theme/chartTheme.js` 工厂（getComputedStyle 读令牌 + 主题翻面订阅重绘）；收尾以全仓 grep 门禁（.vue 零硬编码色 / 零旧变量名 / 零 .dark-mode）+ tokenGuard.spec 静态守卫钉死。

**Tech Stack:** Vue 3（Options API，唯一例外 MastHead）、CSS 自定义属性、ECharts 5.6、Chart.js 4.5、vitest + @vue/test-utils + jsdom。

---

## 执行环境与红线（每个任务 brief 必须携带）

- 工作树：`/Users/halo/workspace/meridian-redesign-wt`，分支 `feat/meridian-redesign`（主树 `/Users/halo/workspace/legacy-app` 保持 main，勿动）。前端命令在 `frontend/` 下。
- Git：作者 `bloom8262 <bloom8262@users.noreply.github.com>`，commit 尾注 `Co-Authored-By: Claude Code <noreply@anthropic.com>`。
- 测试基线：`npx vitest run` **153 passed / 19 files** 起步，每 commit 全绿；`npm run lint` 零告警；spec 必须显式 `import { describe, it, expect, ... } from 'vitest';`（eslint 无 test globals）。
- `npx` 被权限拒时用 `./node_modules/.bin/vitest`。
- **部署红线不变**：本分支在计划 4 结束前禁部署生产；不启停任何 Docker 容器（AGENTS.md）。
- 浏览器人工冒烟归协调者，不归实现 subagent。

## 已核实事实（2026-12-18 三份独立盘点 + 协调者复核，写计划时点）

1. **42 个 .vue**：新版 4（App.vue 82 行、MastHead 152、CommandPalette 179、OverviewHome ~330）；**38 个旧文件含硬编码色 1,715 处**（style 块 1,652 + 模板/script 63）。裸色名 white/black 全库 0 处。
2. **过渡桥 legacy-vars.css（41 行）消费面极窄**：26 个变量仅 8 个被消费，全部在 `src/components/report/` 六 Tab，且全写成 `var(--旧名, #hex-fallback)`（fallback 色如 `#3676df/#111827/#9ca3af/#dfe2e7/#f5f7fa`——删桥后 fallback 会接管夜间，必须同批清）。其余 18 个（--bg/--success*/--warning*/--danger*/--shadow-*/--radius-md/lg/--transition-*/--accent-hover/--accent-soft）**全库零消费**。
3. **`.dark-mode` 死规则 45 处**：BacktestStrategyEditor 29（L1141-1233）、PythonCodeEditor 9（L502-540）、CompletionPopup 7（L199-246）。死因确证：全库无任何代码给 body 挂 `dark-mode` 类（现行机制是 engine.js 写 `html[data-theme]`）→ **整段删除，不迁移**。
4. **PythonCodeEditor 不是 CodeMirror**（package.json 无 codemirror 依赖，grep `CodeMirror` 0 命中）——自研 textarea 编辑器 + CompletionPopup 浮层。编辑器明暗 = 纯 CSS 令牌化。
5. **图表**：ECharts `import * as echarts from 'echarts'` 6 文件（RunReport:190、report/ 五 Tab 各一处 import）；Chart.js `import Chart from 'chart.js/auto'` 2 文件（BacktestHistory:283 renderChart L1644、PaperAccountDetail:219 renderChart L372 + renderIntradayChart L448）。**全库无 echarts.registerTheme、无 Chart.defaults 设置**。K 线唯一：KlineTab `initKline()` L201，candlestick L288-295（`color:'#FD1050', color0:'#00A854'` 红涨绿跌）。手写 canvas 饼图：`pages/MarketData/Overview.vue` drawPieChart L264（Material 五色 #1976d2/#388e3c/#f57c00/#7b1fa2/#d32f2f + 标签 #fff/#000）。PositionsTab option 零硬色（吃 echarts 默认调色板——工厂需兜住）。
6. **红线色各页不一**：净值线 BacktestHistory `#1f6feb`、PaperAccountDetail 日线 `#c62828`、盘中 `#1565c0`——统一为 `--ink` 主线 + `--ink-2` 基准线。
7. **main.js 引序**：L4 tokens.css → L5 global.css → L6 legacy-vars.css（本计划删）→ L7 useTheme；`ensureTheme()` 先于 createApp。index.html 防闪烁 IIFE 不动。
8. **global.css（89 行）不定义变量**，只提供 `.up/.down/.flat`、`.empty-block/.error-block` 工具类（消费方 OverviewHome/CommandPalette/BacktestHistory）。themeBridge.spec 两断言逐字见任务 10。
9. **100vh 硬编码 11 处 / 9 文件**：ResearchNotebook×2、ExperimentalFeatures×2、Packages、PaperTrading、StrategyBatch、VibeResearch、BacktestHistory、AddPaperModal、BatchRunLogModal（后两者是弹窗 max-height 类，不涉报头）+ App.vue 裸 `min-height:100vh`（保留）。
10. **旧变量名 pages/components 顶层零消费**（协调者独立 grep 复核，命中仅 report/ 六 Tab + theme/ 自身）。
11. **高频旧色 Top**（映射字典数据源）：#fff×131、#e0e0e0×107、#000×61、#1976d2×55、#666×49、#c62828×45、#fafafa×44、#6b7280×42、#dfe2e7×34、#999×33、#f5f5f5×32、#d0d0d0×31、#ffebee×30、#1565c0×29、#9ca3af×28、#b91c1c×26、#e2e8f0×25、#0f172a×25、#3676df×23、#2e7d32×23、#ef5350×20、#e5e7eb×20、#1f2937×19、#f8fafc×17、#111827×17、#e8f5e9×15、#475569×15、#90caf9×14、#e3f2fd×13、#d1d5db×13、#334155×13、#333×13、#f5f7fa×11、#ef6c00×11、#ef9a9a×10、#a5d6a7×10、#4c4d4f×10、#fff3e0×9、#f3f4f6×9、#eef1f4×9、#cbd5e1×9、#757575×9、#1d4ed8×9、#047857×9；rgba 系：遮罩 rgba(15,23,42,0.45)/rgba(0,0,0,0.5)/0.2/0.15、网格 rgba(226,232,240,0.9)、蓝/橙/红半透明线面系。

---

## 全局换肤纪律：七步协议 + 映射字典（所有换肤任务共用）

### 七步协议（对每个待换肤文件按序执行）

1. `grep -inE '#[0-9a-fA-F]{3,8}|rgba?\(|hsl\(' <文件>` 列出全部命中；对照**映射字典**逐条分类替换；字典外的色按「角色判定程序」处理（见下）。
2. **删阴影**：所有 `box-shadow: …` 删除（§4.2 无阴影）；阴影表达的悬浮感改 `border: 1px solid var(--hairline)`（已有边框则什么都不加）。
3. **圆角**：所有 `border-radius: 8px|12px|16px` 等 → `var(--radius-ctl)`（=2px，任务 1 定义）；圆形（头像/圆点 `50%`）保留。
4. **状态语法**（§4.2，替代红绿橙徽章）：运行/主操作 = `font-weight:700; color: var(--ink)`；完成 = `400 var(--ink-2)`；失败 = `700 var(--ink)` 且文案前缀 `✕ `；等待/暂停 = `400 var(--ink-3)`；无数据 = `—`。徽章底色（success-soft/warning-soft/danger-soft 类浅底）一律删底，只留文字语法。彩色「重要/危险」按钮 → 主按钮语法（`--ink` 底反白）。
5. **容器宽屏化**（台账 9）：页面级根容器加 `max-width: var(--page-max); margin: 0 auto;`；例外（全宽工作台，不加）：StrategyEditor、BacktestStrategyEditor、ResearchNotebook、VibeResearch、MarketData/Layout。原有固定小 `max-width`（如 420px 弹窗、模态框）保留——那是控件宽度不是页面宽度；页面正文容器（原先 1080/1220 之类）→ var(--page-max)。
6. **100vh**：`calc(100vh - <旧报头px>)` → `calc(100vh - var(--mast-h))`，页面所在板块有子页签行（回测/研究板块的页面：BacktestHistory、StrategyBatch、ResearchNotebook、VibeResearch、AgentTasks 视其页内 tab 而定）→ `var(--mast-tabs-h)`。弹窗类 `calc(100vh - 48px)` → `calc(100vh - var(--sp-6))`。
7. **排版骨架**：页面 h1/页题 → `font-family: var(--font-display); font-size: var(--fs-title); font-weight: 700`；表格数字列/金额 → `font-variant-numeric: tabular-nums`（沿用各文件已有 `.num` 类名习惯，没有就加）；次级说明 → `var(--fs-meta)` + `var(--ink-3)`（v3 定夺：字号子句作废，次级说明仅换灰阶不改字号，见已知偏差 11）。**模板逻辑与数据流一律不动**（spec §6.3）。

### 角色判定程序（字典外新色）

按声明位置分类：`background*/border-color/outline/color/box-shadow/fill/stroke` → 分别映射到 surface 系 / hairline 系（强线→rule）/ ink 系（按该元素在页面的层级：主文字→ink，次级→ink-2，元信息→ink-3）。半透明彩色（线面/高亮底）→ 按语义：数据系列走任务 8 的 `seriesLine/grayRamp`；装饰性底 → `var(--surface-2)`；遮罩 → `var(--overlay)`。

### 映射字典（精确对照表，直接查表替换）

| 旧值 | 新值 |
|---|---|
| #fff / #ffffff（页面/卡片底） | `var(--surface)`；（深色底/主按钮底上的文字）`var(--surface)` |
| #fafafa #f8fafc #f5f5f5 #f3f4f6 #eef1f4 #f5f7fa（区块底/hover 底） | `var(--surface-2)` |
| #e8f5e9 #e3f2fd #ffebee #fff3e0 #eaf2ff 等彩色浅底 | `var(--surface-2)`（语义底删除后统一） |
| #000 #111827 #1f2937 #0f172a #334155 #333 #1a1a1a #4c4d4f #1d4ed8(文字) | `var(--ink)` |
| #666 #6b7280 #757575 #475569 #94a3b8 | `var(--ink-2)` |
| #999 #9ca3af #8f98a6 #888（元信息/占位） | `var(--ink-3)` |
| #e0e0e0 #dfe2e7 #d0d0d0 #e2e8f0 #e5e7eb #d1d5db #cbd5e1 #c9ced6（边框/网格） | `var(--hairline)` |
| #2d2d2d #1f1f1f #262626（旧暗色残骸） | `var(--surface-2)`（文字位）/ `var(--hairline)`（线位），死规则整删 |
| 蓝系 #1976d2 #1f6feb #3676df #1565c0 #1d4ed8 #3b82f6 #2563eb #90caf9（链接/主操作/焦点/选中） | `var(--ink)`；选中态底 = `var(--surface-2)` + `border-color: var(--ink)`；链接 = `var(--ink)` + `text-decoration: underline`（hover 去 underline 改粗 700） |
| 红/绿/橙语义 #c62828 #b91c1c #ef4444 #ef5350 #d32f2f / #2e7d32 #388e3c #047857 #10b981 / #ef6c00 #f59e0b #ff8a3d | 状态按第 4 步语法；图表数据走任务 8 工厂；纯装饰→`var(--ink-2)` |
| 遮罩 rgba(0,0,0,.4~.6) rgba(15,23,42,.45~.5) | `var(--overlay)` |
| 半透明线面 rgba(蓝/红/橙,0.06~0.25) | 数据系列→工厂 `areaFill()`；装饰→`var(--surface-2)` |
| rgba(255,255,255,x)（夜底白字/浮层） | `var(--surface)` 或 `var(--surface-2)` 按层级 |
| transition: all .15s/.2s/.3s | 保留属性级过渡（color/border/transform），时长统一 `0.15s ease`；`all` 改具体属性 |
| #111 #111111 #EDEDEA #E3E3E0 #0E0E0E #161615 #262626 #555550 #B3B3AE #75756F #8E8E88 #FBFBF9 #F3F3F0 | 已是令牌同族值——同样换成对应 `var(--…)` 引用，不留字面量 |

### 每批验收（实现者自跑 + 审查者复跑）

- `grep -ciE '#[0-9a-fA-F]{3,8}|rgba?\(|hsl\(' <本批 style 面文件>` → **0**（script 内图表色在任务 8/9 清零，本批只验 style 块所在整文件除 script 图表段外为 0——逐文件在任务表里点名）。
- `npx vitest run` 全绿 + `npm run lint` 零告警（每 commit）。
- 每批结束协调者浏览器目检该批路由双主题（不归实现者）。

---

## 任务 1：令牌扩容 + 全局纪律层 + 报头定高 + aria-current（台账 2/3/9 + §8）

**Files:**
- Modify: `frontend/src/theme/tokens.css`
- Modify: `frontend/src/theme/global.css`
- Modify: `frontend/src/components/MastHead.vue`
- Modify: `frontend/tests/unit/MastHead.spec.js`

- [ ] **Step 1（TDD 红）**：`MastHead.spec.js` 追加断言：六板块链接当前项有 `aria-current="page"`，非当前项无该属性；子页签当前项有 `aria-current="true"`。跑 `./node_modules/.bin/vitest run tests/unit/MastHead.spec.js` 确认新用例红。
- [ ] **Step 2**：tokens.css 追加（day/night 双块内加 `--overlay`，:root 非色块加布局令牌；`themeTokens.spec` 的对比度门只扫文字/底色对，新增项不触碰，若其「零彩色」断言扫全令牌则 `--overlay` 用中性灰 rgba(17,17,17,0.45)/rgba(0,0,0,0.6) 通道差 0 过关）：

```css
/* :root 追加（布局/圆角，单值） */
  --page-max: 1600px;
  --mast-h: 52px;
  --mast-tabs-h: 80px;
  --radius-ctl: 2px;
/* html[data-theme='day'] 追加 */
  --overlay: rgba(17, 17, 17, 0.45);
/* html[data-theme='night'] 追加 */
  --overlay: rgba(0, 0, 0, 0.6);
```

- [ ] **Step 3**：global.css 追加（不定义旧名、只加纪律条款）：

```css
/* ===== 计划 3 全局纪律层 ===== */
button { border-radius: var(--radius-ctl); }
input, select, textarea { border-radius: var(--radius-ctl); }
:focus-visible { outline: 2px solid var(--canvas); outline-offset: 2px; }
```

（若 global.css 已有 reset 按钮条款则并入，勿重复选择器打架。）
- [ ] **Step 4**：MastHead.vue：`.mast` 加 `height: var(--mast-h); box-sizing: border-box;`（先读现有 `.mast` 规则再并，确保行内容不溢出：若实测溢出把 tokens 里 `--mast-h` 调为实测值，两主题各量一次）；板块链接 `:aria-current="isActive(section) ? 'page' : undefined"`，子页签 `:aria-current="isCurrent(sub) ? 'true' : undefined"`（以现有 active/current 判定方法为准，不新增判定逻辑）。
- [ ] **Step 5**：全绿跑 `npx vitest run` + `npm run lint` + `npm run build`；`npx vitest run tests/unit/themeTokens.spec.js` 确认对比度门未被新增令牌扰动。
- [ ] **Step 6 Commit**：`feat(theme): 令牌扩容(page-max/mast-h/overlay/radius-ctl) + 全局纪律层 + 报头定高与aria-current`。

## 任务 2：计划 2 台账杂项批（API 归位、⌘K 增强、OverviewHome 残留）（台账 5/6/7）

**Files:**
- Create: `frontend/src/api/system.js`
- Modify: `frontend/src/lib/initStatus.js`（改为从 api/system re-export，保持 `initStatus.spec` 绿）
- Modify: `frontend/src/components/ExperimentalFeatures.vue`（本地 isBundleReady 删除、改用共享实现）
- Modify: `frontend/src/components/CommandPalette.vue` + `frontend/tests/unit/CommandPalette.spec.js`
- Modify: `frontend/src/components/MastHead.vue` + `frontend/tests/unit/MastHead.spec.js`
- Modify: `frontend/src/pages/OverviewHome.vue` + `frontend/tests/unit/OverviewHome.spec.js`

- [ ] **Step 1**：读 `src/api/batch.js` 头部，照其 `API_BASE_URL` 引入惯例建 `src/api/system.js`：把 `lib/initStatus.js` 里 `fetchBundleStatus`（GET `${API_BASE_URL}/api/system/bundle-status`，timeout 5000）与 `isBundleReady` **原样搬入**（行为零改动）；`initStatus.js` 改 `export { fetchBundleStatus, isBundleReady } from '@/api/system';` + `__resetInitStatusForTest`/`markInitReady`/`createInitGuard` 留在原地。跑 `npx vitest run tests/unit/initStatus.spec.js tests/unit/ExperimentalFeatures.spec.js` 全绿。
- [ ] **Step 2**：ExperimentalFeatures.vue 删本地 `isBundleReady`（约 :100），`import { isBundleReady } from '@/api/system';`，其余轮询逻辑不动；全绿。
- [ ] **Step 3（TDD 红→绿）**：⌘K 平台感知。MastHead.spec 新增：`navigator.platform` 为 Mac 值时 `.palette-chip` 文本 `⌘K`，为 `Win32` 时 `Ctrl K`（`Object.defineProperty(window.navigator, 'platform', { value: 'MacIntel', configurable: true })` 注入）。MastHead computed：

```js
modKeyLabel() {
  const p = (typeof navigator !== 'undefined' && navigator.platform) || '';
  return /Mac|iPhone|iPad|iPod/.test(p) ? '⌘K' : 'Ctrl K';
}
```

- [ ] **Step 4**：面板 a11y + hover 同步。CommandPalette.vue：根遮罩 `<div class="cp-mask" @click.self="…" @keydown.tab.prevent>`（Tab 锁面板内——面板唯一焦点是输入框，preventDefault 即等效 trap）+ `role="dialog" aria-modal="true"`；列表项 `@mouseenter="selectedIndex = i"`（i 为该扁平化序号，与现有键盘序号同一序列）。CommandPalette.spec 新增两用例：mouseenter 后回车跳该项；Tab keydown `defaultPrevented === true`。hint 展示层：先 `grep -n "hint" src/lib/commands.js src/components/CommandPalette.vue` 盘点现状——若 hint 全是路由路径（数据事实）则本步记录「无中文化对象」跳过；若含英文词（如 'init'）则在 CommandPalette 加 `hintDisplay(item)` 展示映射（`{ init: '初始化向导' }` + 路径原样），**`filterCommands` 匹配面（label+hint）一字不动**，commands.spec 保绿。
- [ ] **Step 5**：OverviewHome：先 `grep -inE '#[0-9a-f]{3,8}|rgba?\(|hsl\(' src/pages/OverviewHome.vue` 清掉盘点记在案的 style 面残余硬编码色（1 处，`color-mix` 合法写法不算），使新版四文件维持色零纪录。随后两残留（台账 7）：①`strategyTotal` 语义——成功响应缺 total 时置 `null`（模板已有 null→'—'），新增用例：mock 返回 `{ items: [] }`（无 total）→ 显示 `—`；②todayLabel 跨午夜——data 增 `dayKey`，created 起 `this._dayTimer = setInterval(...)` 每 60s 比对 `new Date().toDateString()`，变化则刷新 `dayKey`；`todayLabel` 改为依 `dayKey` 的 computed；`beforeUnmount` 清 timer。用例：`vi.useFakeTimers({ now: new Date('2026-12-18T23:59:10') })` 挂载 → `vi.advanceTimersByTime(60_000)` → 标签含 `12月19`（用现有标签格式的断言写法）。
- [ ] **Step 6**：全量门禁（vitest/lint/build）+ Commit：`fix(plan2-ledger): API归位api/system + ⌘K平台感知/a11y/hover + OverviewHome 残留清零`。

---

## 任务 3：换肤批一——策略/回测 9 文件（spec §10-5；style 面清零，script 图表色留给任务 8）

**Files（按序逐文件跑七步协议）：**
- `frontend/src/pages/StrategiesIndex.vue`（1653 行，123 色；页容器 460/720px 弹窗宽保留，正文容器→page-max）
- `frontend/src/pages/StrategyEditor.vue`（1107，87 色；全宽工作台，不加 page-max；dialog 宽 980px 保留）
- `frontend/src/pages/StrategyBatch.vue`（928，100 色；1×calc(100vh)→var(--mast-tabs-h)（回测板块有子页签）；page-max）
- `frontend/src/pages/StrategyBatchDetail.vue`（587，84 色；page-max）
- `frontend/src/components/BacktestHistory.vue`（2307，75 色 + **script 4 处图表色本轮不动**（L1644 renderChart 的 #1f6feb/#f59e0b 系——任务 8 清）；**其唯一 calc(100vh) 是 `.performance-grid: calc(100vh - 400px)`，非报头派生——不转换**（勘误：原「→var(--mast-tabs-h)」与盘点事实冲突，实现侧判断正确）；max-width 240px 为列宽保留，媒体查询断点 760/1180 保留；页面根容器 `.history-page` 按协议第 5 步加 page-max）
- `frontend/src/pages/ReportLibrary.vue`（486，55 色；320px 为控件宽保留；page-max）
- `frontend/src/pages/UnifiedReport.vue`（148，18 色；正文 1220px→var(--page-max)）
- `frontend/src/components/BacktestParamModal.vue`（309，34 色；弹窗遮罩→var(--overlay)，圆角→var(--radius-ctl)，删阴影）
- `frontend/src/components/BatchRunLogModal.vue`（282，34 色；遮罩→overlay；`calc(100vw - 48px)`/`calc(100vh…)`→`calc(100vh - var(--sp-6))` 系）

- [ ] **Step 1**：按序逐文件七步协议。既有 spec（`BacktestHistory.spec.js`）任何时刻保绿——它不涉颜色，红了即逻辑被动了，回滚重做。
- [ ] **Step 2**：批次验收：对 9 文件跑 `grep -cE '#[0-9a-fA-F]{3,8}|rgba?\(|hsl\(' <文件>`，除 `BacktestHistory.vue` script 图表段（L1600-1750 区间，剩余命中须全部位于该区间内）外全部为 0。`.dark-mode` 本批应为 0（本批文件无）。
- [ ] **Step 3**：全量门禁 + Commit：`style(batch1): 策略/回测 9 文件编辑部换肤——style 面硬编码色清零`。

## 任务 4：换肤批二——实盘/研究 7 文件（spec §10-6）

**Files：**
- `frontend/src/pages/PaperTrading.vue`（1060，85 色；**唯一 calc(100vh-80px) 在 `.modal-panel` 弹窗纵边距，非报头派生——保留裸值**（勘误：原「→var(--mast-h)」系盘点归类错误，同 BacktestHistory 先例，任务 10 统一收口）；page-max）
- `frontend/src/pages/PaperAccountDetail.vue`（917，61 色 + **script 15 处图表色留给任务 8**；page-max）
- `frontend/src/pages/AgentTasks.vue`（714，120 色；420px 控件宽保留；page-max；任务状态徽章按第 4 步语法：运行 700 ink / 完成 400 ink-2 / 失败 700 ink+「✕ 」前缀（改模板文案拼接 `{{ statusLabel(task) }}`→`failed ? '✕ ' + s : s` 的最小改动））
- `frontend/src/pages/ResearchNotebook.vue`（712，30 色（11 hex+19 rgb）；2×calc(100vh)→var(--mast-tabs-h)；全宽工作台不加 page-max；iframe 容器底色→var(--surface)）
- `frontend/src/pages/VibeResearch.vue`（174，13 色；1×calc(100vh)→var(--mast-tabs-h)；全宽）
- `frontend/src/components/AddPaperModal.vue`（370，32 色；遮罩→overlay；`calc(100vw - 48px)` 弹窗系→sp-6 式）
- `frontend/src/components/VibeAnalysisModal.vue`（304，40 色；遮罩→overlay；84vh 保留）

- [ ] **Step 1**：七步协议逐文件。
- [ ] **Step 2**：验收 grep：除 PaperAccountDetail script 图表段（L360-520 区间，剩余命中全在区间内）外全 0。
- [ ] **Step 3**：门禁 + Commit：`style(batch2): 实盘/研究 7 文件编辑部换肤`。

## 任务 5：换肤批三——数据/系统 12 文件（spec §10-7 之数据/系统面）

**Files：**
- `frontend/src/pages/MarketData/Layout.vue`（172，11 色；板块壳自带 tabs，全宽不加 page-max；子导航高亮~~蓝→ink+下划线语法~~ 勘误批三：实为白底灰框非蓝；选中语法 = `--surface` 底从页头浮出 + `border-color: var(--ink)` + 700 ink，盒式页签**不加下划线**（下划线语法只归文字链，与 MastHead 区分））
- `frontend/src/pages/MarketData/Overview.vue`（702，54 色 + **script 7 处 canvas 饼图色留给任务 8**；450/650px 为区块宽保留）
- `frontend/src/pages/MarketData/Config.vue`（377，29 色）
- `frontend/src/pages/MarketData/EtfNav.vue`（356，24 色）
- `frontend/src/pages/MarketData/Logs.vue`（394，41 色）
- `frontend/src/pages/MarketData/Packages.vue`（303，28 色；~~1×calc(100vh)→var(--mast-h)~~ 勘误批三：`calc(100vh - 250px)` 是报头+板块壳页头+面板页头+留白的复合内容预算，非纯报头偏移，保留裸值+注释——批一 BacktestHistory 400px 同判例）
- `frontend/src/pages/MarketData/Vnpy.vue`（646，43 色 + ~~script 9 处色：非图表——内联样式/文字色本轮清~~ 勘误批三：实读该 9 处（L295 六色系列 + L324/L335 #fff + L355 #333）**全部在 renderChart/drawPieChart canvas 饼图内**，与 Overview 豁免同构，整体留任务 8）
- `frontend/src/components/MarketData/ConfirmDialog.vue`（117，21 色）
- `frontend/src/components/MarketData/SuccessDialog.vue`（116，20 色；~~「成功」绿→状态语法 700 ink +「✓ 」前缀文案~~ 勘误批三：组件为**状态无关**通用弹窗（成功/失败文案均经它，无绿、无状态类），纯令牌换肤，**不得**加固定 ✓ 前缀防错标）
- `frontend/src/components/MarketData/TaskProgress.vue`（258，30 色；进度条填充蓝→`var(--ink)`，轨道 `var(--hairline)`）
- `frontend/src/components/ExperimentalFeatures.vue`（272，12 色；2×calc(100vh)→var(--mast-h)；page-max；**注意任务 2 已改其 import——基于最新代码换肤**）
- `frontend/src/components/ResizableSidePanel.vue`（172，10 色；拖拽条→var(--hairline)，hover→var(--ink)）

MarketData 各页 page-max 按页面正文容器处理（Layout 全宽、其余子页 page-max）。

- [ ] **Step 1**：七步协议逐文件。
- [ ] **Step 2**：验收 grep：除 Overview script 饼图段（L235-315）与 Vnpy 饼图段（L279-361，勘误批三补入）外全 0，剩余命中必须全在两区间内。
- [ ] **Step 3**：门禁 + Commit：`style(batch3): 数据/系统 12 文件编辑部换肤`。

## 任务 6：换肤批四——report 六 Tab + RunReport（桥消费面 + 报告色域，任务 10 删桥的前置）

**Files：**
- `frontend/src/components/report/PerfTab.vue`（189，28 色 + 桥 var×8 名）
- `frontend/src/components/report/PositionsTab.vue`（285，20 色 + 桥）
- `frontend/src/components/report/KlineTab.vue`（349，16 色 style + **script 9 处图表色留给任务 9** + 桥）
- `frontend/src/components/report/AttributionTab.vue`（296，21 色 + script 6 留任务 9 + 桥）
- `frontend/src/components/report/StudioTab.vue`（310，24 色 + script 4 留任务 9 + 桥）
- `frontend/src/components/report/ValidationTab.vue`（328，27 色 + script 4 留任务 9 + 桥）
- `frontend/src/components/RunReport.vue`（621，62 色 + script 5 留任务 9）

- [ ] **Step 1（本批特有）**：style 块内所有 `var(--旧名, #fallback)` 整体替换为对应令牌（`var(--accent, #3676df)`→`var(--ink)`、`var(--border*, …)`→`var(--hairline)`、`var(--text-primary/secondary/tertiary, …)`→`var(--ink/--ink-2/--ink-3)`、`var(--accent-softer, #f5f7fa)`→`var(--surface-2)`、`var(--radius-sm, …)`→`var(--radius-ctl)`）——**fallback hex 一并消灭**，替换后本批文件不得再含 `--accent|--border|--text-` 字样（`grep -cE 'var\(--(accent|border|text-)' <本批文件>` = 0）。
- [ ] **Step 2**：其余按七步协议；RunReport 报告头版式向编辑部靠（标题 display 字体、指标数字 tabular-nums）。
- [ ] **Step 3**：验收 grep：script 图表段豁免清单——KlineTab L201-340、AttributionTab L175-260、StudioTab L231-270、ValidationTab L213-260、RunReport L377-455、PositionsTab 无（其 option 零硬色）；区间外命中为 0。顶部常量窗见任务 9 Step 0。
- [ ] **Step 4**：门禁 + Commit：`style(batch4): report 六Tab+RunReport 换肤——过渡桥消费面清零`。

## 任务 7：编辑器三组件——45 处 `.dark-mode` 死规则删除 + 令牌化（spec §6.3）

**Files：**
- `frontend/src/components/PythonCodeEditor.vue`（541，27 色，`.dark-mode` 9 处 L502-540）
- `frontend/src/components/CompletionPopup.vue`（247，20 色，7 处 L199-246）
- `frontend/src/components/BacktestStrategyEditor.vue`（1235，93 色，29 处 L1141-1233）

- [ ] **Step 1**：三文件内 `body.dark-mode …` 整段规则**删除**（先 `grep -n 'dark-mode'` 记录行数入 commit message，不迁移）。
- [ ] **Step 2**：编辑器令牌化（自研 textarea 编辑器，纯 CSS）：编辑区底 `var(--surface)`、字 `var(--ink)`（`font-family: ui-monospace, SFMono-Regular, Menlo, monospace`）、行号槽 `var(--surface-2)` + `var(--ink-3)`、边框 `var(--hairline)`、focus `var(--ink)`；CompletionPopup 浮层 `var(--surface)` + `1px solid var(--ink)`、选中行 `var(--surface-2)`。**行号高亮/语法色**：若现实现有语法着色，按角色并入 ink/ink-2/ink-3 三色（关键字 700 ink、注释 ink-3、其余 ink）；若纯 textarea 无着色则跳过。
- [ ] **Step 3**：BacktestStrategyEditor 按七步协议（全宽工作台不加 page-max）。
- [ ] **Step 4**：验收：`grep -rn 'dark-mode' frontend/src/` → **全仓 0 命中**（此后全仓永久为 0）；三文件 grep 色=0。
- [ ] **Step 5**：门禁 + Commit：`style(editors): 编辑器三组件令牌化——45 处 dark-mode 死规则删除`。

---

## 任务 8：图表令牌工厂 chartTheme.js + Chart.js 两页 + 手写 canvas 饼图（spec §4.3/§5 翻面重绘）

**Files:**
- Create: `frontend/src/theme/chartTheme.js`
- Test: `frontend/tests/unit/chartTheme.spec.js`
- Modify: `frontend/src/components/BacktestHistory.vue`（renderChart L1644 script 面）
- Modify: `frontend/src/pages/PaperAccountDetail.vue`（两 renderChart）
- Modify: `frontend/src/pages/MarketData/Overview.vue`（renderChart/drawPieChart L235-315）
- Modify: `frontend/src/pages/MarketData/Vnpy.vue`（renderChart/drawPieChart L279-361，六色系列数组 + #fff/#333 标签——Overview 饼图配方 1:1 套用；勘误批三补入）

- [ ] **Step 1（TDD）**：先写 `chartTheme.spec.js`（显式 import vitest globals）。jsdom 不解析 CSS 自定义属性（getPropertyValue('--ink') 返回 ''），故工厂签名必须 `readChartTokens(read?)` 可注入读取器。用例：①注入 `() => ''` → 全量回退 FALLBACK 七键；②注入映射表 → 逐键取值；③`seriesLine(t, 0..4)` 返回 4 线型循环且 [0]=solid/ink、[1]=dashed；④`candleStyle(t)` = {color:surface, borderColor:ink, color0:ink, borderColor0:ink}（空心涨/实心跌，spec §4.3 钉死）；⑤`grayRamp(t,1)=[ink]`、`grayRamp(t,3)` 首=hairline 尾=ink 且中间为中灰（十六进制合法 `/^#[0-9a-f]{6}$/i`）；⑥`areaFill(t.ink, .08)` = `/^rgba\(17, 17, 17, 0\.08\)$/`（实现带空格分隔，断言以实现为准；hex→rgb 换算正确）；⑦`applyChartJsDefaults(t, stubChart)` 写 defaults.color/borderColor。跑至红。
- [ ] **Step 2**：实现 `chartTheme.js`（完整代码）：

```js
// 图表令牌工厂：从 tokens.css 读取当前主题色，供 ECharts/Chart.js/canvas 共用。
// jsdom/SSR 读不到自定义属性时逐键回退 FALLBACK（值与 tokens.css day 支同，仅兜底非双主题源）。
import { useTheme } from './useTheme';

const FALLBACK = {
  surface: '#FBFBF9', surface2: '#F3F3F0', ink: '#111111', ink2: '#555550',
  ink3: '#6E6E68', hairline: '#E3E3E0', rule: '#111111', // 勘误批八：ink3 原写 #75756F 系计划笔误，tokens.css day --ink-3 实为 #6E6E68，FALLBACK 必须与 day 支同值否则注释说谎
};
const NAMES = {
  surface: '--surface', surface2: '--surface-2', ink: '--ink', ink2: '--ink-2',
  ink3: '--ink-3', hairline: '--hairline', rule: '--rule',
};

export function readChartTokens(read) {
  const src = read || ((name) =>
    getComputedStyle(document.documentElement).getPropertyValue(name).trim());
  const out = {};
  Object.keys(NAMES).forEach((key) => { out[key] = src(NAMES[key]) || FALLBACK[key]; });
  return out;
}

function hexToRgb(hex) {
  const h = hex.replace('#', '');
  const full = h.length === 3 ? h.split('').map((c) => c + c).join('') : h;
  return [parseInt(full.slice(0, 2), 16), parseInt(full.slice(2, 4), 16), parseInt(full.slice(4, 6), 16)];
}

export function areaFill(hex, alpha) {
  const [r, g, b] = hexToRgb(hex);
  return `rgba(${r}, ${g}, ${b}, ${alpha})`;
}

// 灰阶插值（浅→深），供手写 canvas 多切片区分（唯一允许的字面量色生成处）
export function grayRamp(t, count) {
  if (count <= 1) return [t.ink];
  const from = hexToRgb(t.hairline);
  const to = hexToRgb(t.ink);
  const out = [];
  for (let i = 0; i < count; i += 1) {
    const k = i / (count - 1);
    const ch = (j) => Math.round(from[j] + (to[j] - from[j]) * k).toString(16).padStart(2, '0');
    out.push(`#${ch(0)}${ch(1)}${ch(2)}`);
  }
  return out;
}

// 多序列折线四线型语法（spec §4.3）：实粗 ink / 虚 ink-2 / 点 ink-2 / 细 ink-3
export function seriesLine(t, index) {
  const styles = [
    { color: t.ink, type: 'solid', width: 2 },
    { color: t.ink2, type: 'dashed', width: 1.5 },
    { color: t.ink2, type: 'dotted', width: 1.5 },
    { color: t.ink3, type: 'solid', width: 1 },
  ];
  return styles[index % styles.length];
}

// K 线：阳线空心（surface 底 ink 描边）/ 阴线实心 ink（印刷传统）
export function candleStyle(t) {
  return { color: t.surface, borderColor: t.ink, color0: t.ink, borderColor0: t.ink };
}

export function axisTokens(t) {
  return {
    axisLine: { lineStyle: { color: t.hairline } },
    axisTick: { lineStyle: { color: t.hairline } },
    axisLabel: { color: t.ink2 }, // 勘误批九：ink3→ink2——轴刻度是功能性数据标签非页面元信息，且与 Chart.js defaults.color=ink2 跨库统一
    splitLine: { lineStyle: { color: t.hairline } },
  };
}

export function tooltipTokens(t) {
  // 勘误批九：统一反白台语法（ink 底 surface 字）≡ Chart.js defaults tooltip ≡ canvas console——tooltip 是瞬时浮层非台面板
  return {
    backgroundColor: t.ink, borderColor: t.ink, borderWidth: 1,
    textStyle: { color: t.surface },
  };
}

export function legendTokens(t) {
  return { textStyle: { color: t.ink2 }, inactiveColor: t.hairline };
}

export function applyChartJsDefaults(t, Chart) {
  Chart.defaults.color = t.ink2;
  Chart.defaults.borderColor = t.hairline;
  if (Chart.defaults.plugins) {
    if (Chart.defaults.plugins.legend && Chart.defaults.plugins.legend.labels) {
      Chart.defaults.plugins.legend.labels.color = t.ink2;
    }
    if (Chart.defaults.plugins.tooltip) {
      Chart.defaults.plugins.tooltip.backgroundColor = t.ink;
      Chart.defaults.plugins.tooltip.titleColor = t.surface;
      Chart.defaults.plugins.tooltip.bodyColor = t.surface;
      Chart.defaults.plugins.tooltip.borderColor = t.ink;
    }
  }
}

// 主题翻面订阅：在组件 created 里调，theme 变化即回调（重绘）。随组件销毁。
export function onThemeFlip(vm, handler) {
  const { theme } = useTheme();
  vm.$watch(() => theme.value, handler);
}
```

- [ ] **Step 3**：Chart.js 两页接线。`BacktestHistory.vue` renderChart：`applyChartJsDefaults(readChartTokens(), Chart)` 于 new Chart 前；策略线 `borderColor: t.ink, backgroundColor: areaFill(t.ink, 0.08)`，基准线 `seriesLine(t, 1)` 语法（dashed ink-2，基准无填充）；created 里 `onThemeFlip(this, () => this.renderChart())`（沿用其现有 chart 实例销毁/复用逻辑，先 dispose 再 new）。`PaperAccountDetail.vue` 两 render 同理：总资产线 `t.ink` 实粗 + `areaFill(t.ink,.08)`，基准 `seriesLine(t,1)` 无填充；legend/ticks/grid 手设色删除（已进 defaults）。script 面 `grep -c '#[0-9a-f]' ` 两页 → 0。Overview 饼图：`drawPieChart` 内 Material 五色 → `const ramp = grayRamp(t, slices.length)`，切片描边 `t.surface` 2px（相邻区分），标签字 `t.surface`（在深 slice 上）——为简单与对比度：标签一律画在切片外侧引导线 + `t.ink`；图例文字 `t.ink`（原 #000）；created 订阅翻面重画（沿用其既有 renderChart 调度）。
- [ ] **Step 4**：门禁 + Commit：`feat(charts): 图表令牌工厂——Chart.js 两页 + canvas 饼图令牌化（翻面重绘）`。

## 任务 9：ECharts 六文件接线——K 线空心实心、四线型、翻面重绘（spec §4.3）

**Files：** `KlineTab.vue`、`RunReport.vue`、`AttributionTab.vue`、`PositionsTab.vue`、`StudioTab.vue`、`ValidationTab.vue`（均在 `frontend/src/components/report/` 除 RunReport 在 components 顶层）+ `frontend/src/api/report.js`（勘误批四补入：L14-18 五色常量 BLUE/DEEP_BLUE/GREEN/ORANGE/SLATE 经 `buildKpis` 塞进 KPI 数据、RunReport 模板 L36 内联 `:style="{ color: k.color }"` 渲染——全计划此前盲区，不改则 KPI 行计划 3 完成后仍带彩色）

- [ ] **Step 0（勘误批四补）**：`api/report.js` 五色常量删除——`buildKpis` 不再产 `color` 字段（KPI 数值色交 RunReport style 走 `.up/.down`/ink 语法，模板 `:style` 绑定的值变 `undefined` 即自然失效，**模板不动**），或保守做法：`color` 值改为 `readChartTokens()` 的 ink/ink-2 系。二选一，前者为默认。另本任务各文件 script **顶部的模块级色常量**（KlineTab L42-46、AttributionTab L73-76、ValidationTab L97-99、RunReport L199-202，批四豁免行段未覆及）同属 Step 1「删除色常量」对象。

- [ ] **Step 1**：每文件统一模式：import `{ readChartTokens, seriesLine, axisTokens, tooltipTokens, legendTokens, onThemeFlip }`（KlineTab 另加 `candleStyle, areaFill`）；option 里颜色字段全部改由工厂取（删除模块级 BLUE/ORANGE/GREEN/SLATE/BUY_COLOR/SELL_COLOR 等色常量）；各组件 created `onThemeFlip(this, rerender)`——重绘 = 现有 init 函数重跑（若实例存在先 `dispose()` 或 `setOption(全量, true)`）。
- [ ] **Step 2（KlineTab 重点）**：candlestick `itemStyle = candleStyle(t)`（空心涨/实心跌）；MA5/20/60 三条线 = `seriesLine(t, 0/1/2)`；买卖点：买 `{ symbol:'triangle', symbolSize:8, itemStyle:{ color:t.ink, borderColor:t.ink } }`，卖 `{ symbol:'triangle', symbolRotate:180, itemStyle:{ color:t.surface, borderColor:t.ink, borderWidth:1.5 } }`（▲实心买/▼空心卖，灰度唯一语法；**勘误批九之二**：冻结模板图注 KlineTab L9 钉死「▼买=low 下方、▲卖=high 上方」与上述朝向相反——模板不动，实际落法=**实心 ink ▼买 / surface 底 ink 描边 ▲卖**，空心/实心语义不变；symbolSize 双侧 8；areaFill 不入 KlineTab import 防 unused-lint）；轴/tooltip/legend 走 axisTokens/tooltipTokens/legendTokens。原「BUY/SELL 与 RunReport .side-tag 同色」注释随旧色一并删除。
- [ ] **Step 3**：RunReport：nav 图主/基准 = seriesLine(0/1)；risk 图 ORANGE 面积 → `areaStyle:{ color: areaFill(t.ink, 0.08) }` 主线 ink；return 柱 `itemStyle:{ color: v>=0 ? t.ink : t.surface, borderColor: t.ink, borderWidth: 1 }`（正=实心 ink、负=空心描边——K 线同族语法）；`.side-tag` 买/卖标签按状态语法（买 700 ink、卖 400 ink-2，无底色）——**勘误批四：此子项已由批四 `aa68922` 在 style 面完成，本任务只验证不回炉**。
- [ ] **Step 4**：AttributionTab 三线 = seriesLine(0/1/2)、零轴 markLine `color: t.hairline`；PositionsTab 默认调色板盲区：显式 `option.color = [t.ink, t.ink2, t.ink3, t.hairline]`；StudioTab visualMap `inRange:{ color: [t.surface, t.ink] }`（浅→深单色标尺）、格子描边 `t.surface`；ValidationTab band fill `areaFill(t.ink, 0.12)`、stroke `t.ink`、中位线 `t.ink2`、散点 `t.ink`。
- [ ] **Step 5**：验收：六文件 `grep -ciE '#[0-9a-f]{3,8}|rgba?\(|hsl\(' ` = **0**（本计划首次要求 script 面也清零的文件集），**`api/report.js` 同清零（勘误批四）**；至此全 src `.vue` grep 色应为 0（`grep -rcE` 汇总）。新增 `chartTheme` 订阅不破坏任何现有 spec（六 Tab 无 spec——不新建组件级图表 spec，jsdom 无 canvas 渲染价值低；工厂纯函数已由任务 8 spec 钉住）。
- [ ] **Step 6**：门禁 + Commit：`feat(charts): ECharts 六文件接令牌工厂——K线空心涨实心跌、四线型、翻面重绘`。

## 任务 10：删桥收口——legacy-vars.css 删除 + tokenGuard.spec + 全仓门禁（台账 1/8 + spec §6.3）

**Files:**
- Delete: `frontend/src/theme/legacy-vars.css`
- Modify: `frontend/src/main.js`（删 `import './theme/legacy-vars.css';` 行）
- Delete: `frontend/tests/unit/themeBridge.spec.js`
- Create: `frontend/tests/unit/tokenGuard.spec.js`

- [ ] **Step 1（先守卫后删桥，TDD）**：写 `tokenGuard.spec.js`。**此刻桥还在：断言①（桥已删）红为预期红灯；②⑤亦结构性红灯**（②红=桥文件自身定义旧名、⑤红=main.js 仍引桥——均随 Step 2 自然转绿，非漏网，勘误批十实跑证实）；**实质性删前检查=③④，删前必须绿**——若红说明前面批次有漏网，先回去修，不得为凑绿改守卫。代码（勘误批十已修订两处：③自身定义式识别引号键、④页签行公式按实测排版）：

```js
import { describe, it, expect } from 'vitest';
import fs from 'fs';
import path from 'path';

const SRC = path.resolve(__dirname, '../../src');
function walk(dir, out = []) {
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
    const p = path.join(dir, e.name);
    if (e.isDirectory()) walk(p, out);
    else if (/\.(vue|js|css)$/.test(e.name)) out.push(p);
  }
  return out;
}
const files = walk(SRC);
const legacyBridge = path.join(SRC, 'theme/legacy-vars.css');

const LEGACY_NAMES = ['--bg', '--text-primary', '--text-secondary', '--text-tertiary',
  '--border', '--border-light', '--accent', '--accent-hover', '--accent-soft', '--accent-softer',
  '--success', '--success-soft', '--warning', '--warning-soft', '--danger', '--danger-soft',
  '--shadow-sm', '--shadow-md', '--shadow-lg', '--radius-sm', '--radius-md', '--radius-lg',
  '--transition-fast', '--transition-base', '--transition-slow'];

describe('令牌守门员（替代 themeBridge.spec）', () => {
  it('过渡桥文件已删除', () => {
    expect(fs.existsSync(legacyBridge)).toBe(false);
  });

  it('旧变量名全库禁现（定义与消费均不可）', () => {
    for (const f of files) {
      const text = fs.readFileSync(f, 'utf8');
      for (const name of LEGACY_NAMES) {
        expect(text, `${f} 仍引用旧变量 ${name}`).not.toContain(name);
      }
    }
  });

  it('全库 var(--*) 消费名均有定义：tokens.css 或消费文件自身', () => {
    const tokens = fs.readFileSync(path.join(SRC, 'theme/tokens.css'), 'utf8');
    const definedInTokens = new Set([...tokens.matchAll(/(--[\w-]+)\s*:/g)].map((m) => m[1]));
    const dangling = [];
    for (const f of files) {
      const text = fs.readFileSync(f, 'utf8');
      // 勘误批十：['\"]? 兼容 Vue 内联 style 引号键定义（'--x': v）——PythonCodeEditor --editor-min-height 实为定义非悬空
      const own = new Set([...text.matchAll(/(--[\w-]+)['"]?\s*:/g)].map((m) => m[1]));
      for (const m of text.matchAll(/var\(\s*(--[\w-]+)/g)) {
        if (!definedInTokens.has(m[1]) && !own.has(m[1])) dangling.push(`${f}: ${m[1]}`);
      }
    }
    expect(dangling).toEqual([]);
  });

  it('报头定高与字号/间距令牌不脱钩（任务 1 质量审 Important）', () => {
    const tokens = fs.readFileSync(path.join(SRC, 'theme/tokens.css'), 'utf8');
    const num = (name) => parseFloat(tokens.match(new RegExp(name + ':\\s*([\\d.]+)px'))[1]);
    const mastH = num('--mast-h');
    const natural = 2 * num('--sp-2') + num('--rule-w') + num('--fs-title') * 1.6;
    expect(mastH).toBeGreaterThanOrEqual(natural);
    // 勘误批十：页签行增量=fs-lead(14)×1.2≈17 + sp-1×2=8 → 下限 78.0；实测增量 25px（78.19−53.19 @Edge 1440×900）。
    // 旧式误用 fs-title(22)→下限 83.2 与令牌 80/实测 78.19 脱节——报头页签排版是正文级非标题级，公式应描述实际排版。
    expect(num('--mast-tabs-h')).toBeGreaterThanOrEqual(natural + num('--fs-lead') * 1.2 + num('--sp-1') * 2);
  });

  it('main.js 样式引序钉死：tokens → global，且不再引 legacy-vars（终审 M1）', () => {
    const main = fs.readFileSync(path.join(SRC, 'main.js'), 'utf8');
    const ti = main.indexOf("theme/tokens.css");
    const gi = main.indexOf("theme/global.css");
    expect(ti).toBeGreaterThan(-1);
    expect(gi).toBeGreaterThan(ti);
    expect(main).not.toContain('legacy-vars');
  });
});
```

- [ ] **Step 2**：删 `legacy-vars.css`、删 `main.js` L6 import、`git rm frontend/tests/unit/themeBridge.spec.js`。跑 `npx vitest run tests/unit/tokenGuard.spec.js` **五断言全绿**（此刻任务 6 已保证桥零消费，旧名零残留）。
- [ ] **Step 3**：**全仓终审门禁**：①`npx vitest run` 全绿（预期 ≥157：基线 153 + chartTheme 7 + tokenGuard 4 − themeBridge 2 + 各任务净增）；②`npm run lint`；③`npm run build`；④色零门禁 `grep -rcE '#[0-9a-fA-F]{3,8}|rgba?\(|hsl\(' src --include='*.vue' --include='*.js' | grep -v ':0' || echo CLEAN` → CLEAN（勘误批四：扩 `*.js`——堵 `api/report.js` 式数据层色盲区；豁免 = `src/theme/tokens.css` 不在扫描面、`src/theme/chartTheme.js` 的 FALLBACK/grayRamp 为工厂合法字面量处（已知偏差 3 同源），grep 结果中 theme/ 目录命中白名单放行，其余一律视为违规）；⑤`grep -rn 'dark-mode' src/` 0 命中；⑥`grep -rn 'legacy-vars' src/` 0 命中；⑦dist 抽查 `meridian.theme`=1。
- [ ] **Step 4**：台账收口：plan1 文档「计划 2 执行台账」每条尾部追加 `—— ✅ 计划 3 任务 N 消化`（1→任务10、2→任务1-7 各自 100vh 步、3→任务1、4→不改(记档)、5→任务2、6→任务2、7→任务2、8→红线延续计划 4、9→任务 3-7 协议第 5 步）。Commit：`feat(bridge): 过渡桥删除 + tokenGuard 令牌守门员——计划 3 收口`。

---

## 验收对照（spec 条款 ↔ 任务）

| 条款 | 要求 | 任务 |
|---|---|---|
| §4.2 | 无阴影/无渐变/2px 圆角/主按钮反白/状态无彩色徽章 | 协议 2/3/4 步，任务 3-7 逐文件 |
| §4.3 | 双库令牌工厂、翻面重绘、K 线空心涨实心跌、四线型、空数据发丝框 | 任务 8/9（空态：`.empty-block` 已全局，图表空数据复用之） |
| §6.3 | 硬编码色→令牌、.dark-mode 三组件删、不动模板逻辑 | 任务 3-7（色零门禁 ④） |
| §8 | 错误/空态统一 global.css | 已有 .error-block/.empty-block 全局类；换肤中发现私有实现并入（协议 7 步附带） |
| §9 | 对比度 ≥4.5 不受扰动 | themeTokens.spec 每 commit 保绿（新令牌中性） |
| 台账 1-9 | 计划 2 移交清单 | 任务 1/2/3-7/10 逐条（见任务 10 Step 4 对照） |
| 台账 9 | 宽屏 page-max | 协议第 5 步 + 每批验收随文件 |

## 已知偏差与决策记档（实现者不得自行扩大范围）

1. 旧 SFC 实数 **38**（spec 写 39，盘点 42 总数 − 4 新版 + App 计法差一）——按实测文件清单执行。
2. KlineTab 旧注释「买卖点与 RunReport .side-tag 同色」随彩色语法作废，改 ▲▼ 灰度语法。
3. `grayRamp` 是工厂内唯一合法的字面量色生成处（canvas 多切片区分所需，输入仍是令牌），色零门禁 grep 已扩至 `*.js`（勘误批四），但 `src/theme/` 目录（tokens.css 定义面 + chartTheme.js FALLBACK/grayRamp）为白名单豁免。
4. PositionsTab 靠 `option.color` 显式灰阶序列解决「默认调色板盲区」。
5. MastHead `--mast-h` 值以任务 1 Step 4 实测为准（计划给 52px 起）。
6. 各任务只动 `<style>` 与点名 script 段；模板逻辑/数据流/接口零改动（spec §6.3 红线）。
7. （批一质量审记档，任务 10 收口）**--mast-tabs-h 语义错绑**：StrategyBatch.vue:914 弹窗纵边距借 80px 令牌化（计划原文点名），与 BatchRunLogModal.vue:142 裸 80px 两写法并存；报高令牌重算时会静默分叉。收口选项：两处统一 `--modal-inset-y: 80px` 新令牌或统一裸 80px+注释。**tokens.css:16 sp-6 注释**「100vw/vh」应删 vh 侧（无消费）。
8. （批一审记档）**链接 underline 极性**：字典=静态有线 hover 去线，OverviewHome（计划 2 收口件）=hover 才出线——语境不同（头版行 vs 正文链接）不强求统一，批四/五遇到时按字典极性执行。
9. （批一审记档）死类备案：模板数据驱动输出已删样式的类名（source-chip、source/engine/classification 变体族）——铁律下不可避免，允许动模板的重构批再清。
10. （批四质量审记档，任务 10 打磨清单·汇总）**任务 10 顺手修**：①PerfTab `.matrix .ytd-col`(0,2,0,600) 压过 `.pos-cell` 700——提特异性或列强调让位（PerfTab.vue:163）；②sticky th 字色跨批分裂（批四 th=ink-2 vs 前批多页 ink）——统一一档或本条即记档定案；③页内 tab active 字重分裂（RunReport:554/Layout:159=700 正典 vs ReportLibrary:368/StrategyBatch:733=600）——统一 700；④`.side-tag` 死声明 `font-weight:600` + `text-transform:uppercase`（RunReport:611，中文值大写无效）；⑤KlineTab:349 `:focus{outline:none}` 压 `:focus-visible` 环——改 `:focus:not(:focus-visible)` 根治；⑥任务 6 Step 3 验收行补「顶部常量窗见任务 9 Step 0」交叉引用（文档句）；⑦CompletionPopup `.is-selected .item-name` 补 `font-weight:700` 对齐 CommandPalette 选中语法（键盘路径唯一线索是 Δ1.07 底差，CompletionPopup.vue:174）；⑧偏差 10② th 分裂补第三变体：任务 7 文件 th=ink-3（字典直译合规），统一时三档一并吞；⑨**模板文字过时件**（任务 9 记档）：RunReport L61「橙色面积=回撤…绿线=滚动夏普」、L70「绿=正收益日，橙=负收益日」色词已随换肤作废——色零/铁律批不允许动 template，任务 10 若放行「纯文案去色词」微例外则两处同修，否则并入用户验收演示口径说明；另 StudioTab heatmap `splitArea`/visualMap 标签、AttributionTab 轴名走 ECharts 库默认色（base 即无 color 字段，既有夜间对比度缺口），T10 定夺是否补 axisTokens 覆盖；⑩**Brinson 并列柱灰阶判定追认**（任务 9 规格审）：AttributionTab 三并列柱用 `[ink,ink2,ink3]` 而非 seriesLine(0/1/2)——后者色=[ink,ink2,ink2] 相邻同色且线型对柱面无意义，角色判定程序内合规（代码注释 AttributionTab.vue:242-244 同步在案）。批二遗留（+32px 滚动残量、StrategyBatch:914 误绑、sp-6 注释）见偏差 7 原文。**编辑器选区扁平化**（keyword 失 700/comment 失色——透明 textarea+opaque 选区底固有，架构既有非换肤回归）记已知偏差 12 不修。
11. （批三规格审记档，任务 10 定夺）**fs-meta 全仓口径**：协议第 7 步「次级说明 → var(--fs-meta)」在批一/二/三实际换肤中零应用（次级文字保持既有 11-12px 字号仅换灰阶）——字号重排属排版重构超出换肤授权；批四若遵字典执行则口径进一步分裂；任务 10 收口时要么补全局统一、要么在协议文本删该子句，二选一，不许留「协议要求但全仓未执行」悬案。
12. （任务 7 质量审记档，**不修**）编辑器选区扁平化：透明 textarea + opaque `::selection` 底覆盖 highlight-layer，选区内关键字失 700、注释失色/斜体——自研 overlay 编辑器架构固有属性（base 即如此），换肤不背也不修，选区文字对比 16.99/15.44 可读性达标。

---

## 勘误批十一（任务 10 质量审记档 M1-M6，全 Accept 不返工）

- **M1**：tokenGuard `num()` 缺键抛 TypeError 而非指名断言——门禁照样红，诊断体验可接受，不修。
- **M2**：守卫③为文本启发式——注释/死代码里的 `--x: v` 样式文本可被认作定义（假阴=浏览器静默降级，可接受）；`setProperty('--x',v)` 式定义不识别（全 src 现零处，无现实误报）。
- **M3（3C 必读）**：a) LEGACY_NAMES 为子串匹配，假想 `--bg-x` 类未来名会被误伤——响亮红灯方向，可接受；3C 新名逐一推演零碰撞。b) 3C Step 3.5 贴进 tokenGuard 的注释**含旧名原文即隐患**（现仅因 walk 只扫 src/ 而安全）——已裁决定夺：3C 落地时该注释**禁贴旧名字面量**，改措辞「其余旧名族维持永久禁现」。
- **M4**：`-32px` 三处在 ≤900px 频段（.app-main padding 实为 sp-2×2=16）过减 16px——留缝不溢出，安全方向，记档不修。
- **M5**：PerfTab 负值 YTD 格仍 600（打磨①有意只提 pos-cell）；如需对称补 `.matrix td.neg-cell{font-weight:400}` 同特异性算术，留待结构批。
- **M6**：RunReport `.side-tag` 空值回退破折号 600→400——非 BUY/SELL 回退态视觉微差，非全死声明但删之合理的记档。
