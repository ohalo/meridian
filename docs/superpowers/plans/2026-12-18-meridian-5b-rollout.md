# 计划 5b：样板语法全板块铺开 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development. 六路并行实现者（互斥文件），协调者统一门禁+分批 commit。

**Goal:** 把已定调的样板五区语法（计划 5 正典）铺到全部板块页面，完成「跟原来不一样」的结构级重设计。

**Architecture:** 正典实体 = `frontend/src/pages/StrategiesIndex.vue`（定调版）+ `docs/superpowers/plans/2026-12-18-meridian-5-sample.md` 蓝图。两种页面语法：**列表语法**（Z1-Z5 五区全套）与**文档语法**（详情页：返回眉 + 大标题 + folio 元信息行 + 右浮动操作）。script/路由/接口全冻结，同计划 5 红线。

**Tech Stack:** Vue 2 SFC、scoped CSS、tokens.css v2。

---

## 正典语法转录（实现者唯一参照，禁自创变体）

从 `StrategiesIndex.vue` **逐字复制**所需块，类名不改：
- **Z1**：`.sec-mast/.sec-id/.sec-eyebrow/.sec-title/.sec-count/.folio/.sec-actions/.tool-row/.btn-quiet`
- **Z2**：`.filter-bar/.filter-select/.search-wrap/.filter-note`（页面无筛选器则省略整条）
- **Z3**：`.batch-bar/.batch-count/.batch-actions`（仅存在批量语义的页面）
- **Z4**：`.table-scroll/.table+colgroup/thead mono 大写/td hairline/.data-row hover+is-selected inset/.cell-name/.row-action(+.danger hover 保红)`
- **Z5**：`.pager/.pager-meta/.pager-split/.pager .btn 文字钮`（「期」量词）
- **文档语法（详情页）**：`.doc-back`（mono 大写 `‹ BACK · 返回` 链接，常态 ink-3→hover accent——收口裁决 R-5：与 mono 元信息族同调，双主题对比度实测过线；原「ink」措辞作废）+ `.doc-mast`（eyebrow 板块名 + `.doc-title` h2 + `.doc-meta` mono ink-3 行：id/日期/状态徽章）+ 右侧操作组（primary≤1 + btn-quiet 组）。Z1 的 2px rule 下沿保留。

**统一删除项**：各页旧 `.page-header/.title-section/.actions-section/.meta` 族、内联 `style="width"`、本页 `btn-mini`（弹窗内允许保留小钮）、th 内联宽度→colgroup。
**统一保留**：弹窗/toast/徽章/图表容器结构与 3C 色语法；OverviewHome（头版已独有设计）与所有 Layout/MastHead 骨架页**不动**。

## 红线（与计划 5 相同，违一条打回）

script 块字节级零改动（机械 diff 判据）；绑定逐字搬运；颜色零新增仅令牌；每路收口 `vitest 179±0 + lint`；**并行协议：禁 git 写、禁全量测试外的构建命令**（门禁由协调者统一跑，实现者可跑 `npx vitest run` 单命令自查）。

## 六路分片（文件互斥，同刻并行）

### 路① 策略余部
- `pages/StrategyEditor.vue`：文档语法（返回眉+策略名大标+mono 元信息：id/来源/引擎/分类徽章）；顶栏操作组右浮（primary=保存/运行视现有按钮），旧 header 清剿。代码编辑器区结构冻结。
- `pages/StrategyBatch.vue`：列表语法全套（已有 stat 瓦片行 → 并入 Z1 下方 `.stat-row`？——**不**：瓦片行保留现状 3C 语法，仅页头换 Z1、列表换 Z4（**收口修订 R-1**：pager 无落点——实态为 offset 式「加载更多」，套 Z5 文字钮语法即可；Z3 无行勾选语义跳过）。
- `pages/StrategyBatchDetail.vue`：文档语法 + 任务列表 Z4 语法。
- `pages/AgentTasks.vue`：文档语法 + 阶段节点区结构冻结（3C 已定色），输入区 focus 语法已正。

### 路② 回测中枢（单页重路）
- `components/BacktestHistory.vue`：页头→Z1（eyebrow=Backtests · 回测档案）；筛选/搜索行→Z2；任务列表→Z4（列合并同样板：策略名+参数摘要双行、状态徽章列、收益 up/down、操作 row-action 文字链接：查看/日志/删除）；分页→Z5；**弹窗族（ParamModal/详情 dialog/Nav）结构全冻结**，仅随全局语法。

### 路③ 报告层
- `pages/ReportLibrary.vue`：列表语法全套（Z1-Z5）。
- `pages/UnifiedReport.vue`：文档语法（报告头：eyebrow=Report · 回测报告 + 策略名大标 + mono 运行元信息行；hero-link/页签结构冻结）。
- `components/RunReport.vue`：**仅 hero/kpi 区**换 `.doc-meta/.folio` 语法（KPI 金数字保留），图表/tab/表体结构冻结。

### 路④ 模拟实盘
- `pages/PaperTrading.vue`：列表语法全套 + Z3（若存在批量语义，无则跳；**收口修订 R-2**：script 无分页绑定，Z5 无落点）。
- `pages/PaperAccountDetail.vue`：文档语法 + 明细表 Z4 + 净值图容器冻结。

### 路⑤ 数据板块
- `pages/MarketData/Overview.vue`、`Vnpy.vue`：文档语法头部 + 区块 `.sec-eyebrow` 化（面板头 h3→eyebrow+title 两级）；canvas 图容器冻结。
- `pages/MarketData/Config.vue`、`Packages.vue`、`EtfNav.vue`、`Logs.vue`：Z1+（Z2 若有搜索）+Z4+Z5（**收口修订 R-3**：Config 全页无 table（表单区冻结）、EtfNav 无表、三包均无分页绑定→相应 Z 项无落点，条件省略合法）；Logs 行区冻结色语法仅套表格结构；Config 表单区结构冻结。

### 路⑥ 研究板块
- `pages/ResearchNotebook.vue`：文档语法头部（笔记本名+mono 元信息）；~~笔记列表 Z4~~（**收口修订 R-4**：笔记列表在 JupyterLab iframe 内部=冻结区，Z4 无落点，路段措辞按实况作废）；编辑器/iframe 区冻结。
- `pages/VibeResearch.vue`：文档语法头部；对话/iframe 区冻结。

## 任务结构（每路相同模板）

- [x] Step 1：读正典（`StrategiesIndex.vue` 相关类块 + 本档对应路段落）+ 读本页 template，列出绑定清单（script 依赖的每个 ref/class 钩子）——**先列后拆，防拆断隐式契约**（样板审③教训：ref/indeterminate/@click.stop 链）。
- [x] Step 2：template 重排（绑定逐字搬运；失配即 BLOCKED 上报，不猜）。
- [x] Step 3：style 正典块复制 + 旧死类清剿。
- [x] Step 4：自查三件套：`npx vitest run`（全库共用工作树，结果应 179/21 ±0）+ 本页色零/内联宽度 grep + script 块 git diff 空验证；报告 DONE+落点+偏差。
- [x] （协调者）六路齐后：lint+build 总门禁 → 按路六 commit → 六路审查并行（红线/规格/交互/语义/CSS/渲染，样板审班底）。

## 收口

六路+审查闭环后：全分支终审（3C-4 同规格）→ 用户浏览器全站双主题走查 → 计划 4（改名）。**部署红线不变：大爆炸验收前分支禁上生产。**

---

## 5b 收口台账（2026-12-18）

**执行**：六路互斥并行实现者全 DONE（绑定保全 155/155、44/44、47/47、策略路 20+13+14+4、研究路 9+13；18 文件 script 区 SHA-256 全同）。六 commit `089201a(①)/68a42c3(②)/4b26bb4(③)/b506638(④)/8e7b840(⑤)/55c0f2b(⑥)`；修复批 `07f9ac1`。门禁 ×2 全绿：vitest 179（21 files）、lint 零错、build exit 0、色零/gold 无底无框/ink 底零/LEGACY 零。

**故障模式与教训（入库规约）**：
1. 实现者两轮断流于「查蓝图 doc CSS」——根因=简报缺 `.doc-*` 权威 CSS（正典列表页无此块）。**教训：新语法件 dispatch 必须内联逐字料块；「现在让我检查…」式收尾=缺料信号，协调者内联料解锁。**
2. 测试锁选择器迁移先例确立：**spec 只改选择器字符串、行为断言逐字冻结**（BacktestHistory.spec.js:144）。
3. **btn-quiet 层叠序为硬规**：`.btn < .btn-secondary < .btn-quiet` 源序，倒置=同特异性静默失效（6 页中招，审查⑤全量点名）。转录正典块必须连源码顺序一起抄。
4. `data-row` = 行可点语义：无 `@click` 的行不挂（审查②×③互证反向裁决，摘 5 页 7 处）。
5. colgroup 声明加和必须 ≤100%（auto 布局会归一化掩盖意图错误）。

**裁决台账**：doc-meta 统一 11px（三路 10/12px 并轨）；doc-back 文案「‹ BACK · 返回」+ 常态 ink-3→hover accent（R-5，计划文本已修）；UnifiedReport doc-back 不叠 BACK 骨架（BACK_LINKS.label 冻结自带←）；AgentTasks 任务表 Z4 追认；ResearchNotebook Z4 无落点（R-4 作废）；jobs-panel 折叠钮 btn-mini=冻结区 chrome 豁免（审查① I1→豁免后 PASS）；EtfNav `.actions-section` 正文撞名记档；PAD doc-meta line-height:1.7 有意保留（长元信息折行）；StrategyEditor `goBack()` 死代码记档（script 冻结红线在先）；disabled-danger 0.45 记档（WCAG 禁用控件豁免，收紧方向=换 ink-3 而非提 opacity）。

**审查矩阵**：①红线 机械五项全过、I1 豁免→PASS；②规格 PASS（R-1~R-5 已回填纸面）；③交互 PASS（四大教训点全保住）；④语义双主题 PASS（对比度脚本精算全过线，涨跌语法零触碰）；⑤CSS 工程 初判 FAIL（quiet 序×6、colgroup 108%）→F1-F8 修复→**复审 PASS**；⑥渲染回归 PASS（compiler-sfc 18/18；I-1 ellipsis、I-2 死 sticky 已修）。

**留给用户全站走查裁定**：①报告页策略名双呈（UnifiedReport doc-title vs RunReport 冻结 hero-title，删任一需动冻结区或裁语法）；②StrategyEditor 原「左侧编辑代码…」引导语随旧页头清剿消失；③宽表表头不 sticky（正典 Z4 无 sticky，页面随滚）；④无点击表行 hover 高亮已随 data-row 摘除（如需扫描辅助需另行设计非 pointer 行高亮）。**③④例外补录（终审 I-A）**：③④为正典口径；Packages 内滚面板（sticky 表头+行 hover，实际生效）与 PaperAccountDetail 360px 成交明细（sticky 钉头）两处为**既有功能例外带码注保留**，走查时属预期非缺陷。

**全分支终审（3C-4 同规格）@014af0b：READY TO MERGE**——全仓不变量 a-g 全过（色零/id-chip 零残留/gold 全文字/LEGACY 零/btn-quiet 源序 15 文件全正/danger 特异性全对/14 表 colgroup 全 ≤100%）、doc 族十页一致、正典保真抽查过、门禁复跑绿、零代码缺陷。**终审裁决记档（I-B）**：App 高度链（App.vue min-height:100vh 弹性链致页内 `.table-scroll` 垂直内滚永不生效，死 sticky 根因）→ **接受现态**（页面级垂直滚动全站同构、横滚正常），修根因须动 App 骨架超出 5b「骨架不动」红线，移交打磨批。**图表批移交（I-C）**：3C M-2/M-4/M-5/M-6/M-7 无承接计划 → 已立 `2026-12-18-meridian-6-chart-polish.md` 交接台账，排期待用户定（计划 4 前后均可，**大爆炸验收前必须闭环**）。
