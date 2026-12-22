# Meridian 全站页面重写工程（2026-12-19 · 总纲执行）

用户总纲：**所有页面推倒重来、做得更好**（见记忆 rebuild-not-restyle；样板定调流程作废，直接逐页重写）。每页动手前必答三问：本质场景→行业正典→比原版多给什么新能力。本文件是每页裁定的唯一权威。

## 全局规则（每页实现者通用红线）
1. **零改动**：API 调用、方法体逻辑、路由行为、请求参数；dialog/modal/toast 行为等价。
2. **script 白名单增改**：允许新增 data 键/computed/生命周期监听/本地过滤器/纯 UI toggle；交卷必附逐处白名单 diff。禁止改写既有方法。**追认条款（W1-2 审①判例）**：新增触发面（键盘 Enter/行点击等）允许存在，当且仅当逐字复用未改动的既有管线与既有路由目标（onSearchEnter→syncQuery+fetchList、openReport→与 HEAD router-link 同串的 push）；另起请求/新路由语义仍禁止。
3. **重写面**：模板结构、样式、信息层级、交互模型全部重立——与旧版肉眼可辨（旧版=卡片堆+文档头；新版=场景横幅条+主区按正典范式重组+状态带）。
4. 新组件放各页命名空间 `components/<域>/X.vue`（文件名本计划点名，防撞），**必配 mount spec**（`tests/unit/<小写连字符>.spec.js`）。可复用 Wave A `workbench/`（CommandBar 类条、StatusBar、ConsolePanel——日志/输出类场景一律复用 ConsolePanel）。
5. 全 token 零裸 hex；排印纪律（长文本 ellipsis+`:title`）与 Z 语法方言延续。
6. 新能力必须映射页面**已有数据/state**；实查后没有数据支撑的能力降级或砍掉并记档，禁止假数据。
7. 自查：`npx vitest run`（只增不减）+ `lint --no-fix`；禁 git 写、禁 build；只碰点名文件。
8b. **版心宽度正典（2026-12-19 真机实测抓获的全站缺陷，违者整页宽度随内容跳）**：页面根写 `max-width: var(--page-max); margin: 0 auto` 时，其宿主必须是块级或已显式撑满——**纵向 flex 容器 cross 轴上的 auto 外边距会让 flex item 放弃 `align-items: stretch`、退化成 `max-content` 宽**，版心宽度就此交给「当前内容有多宽」（实测：收起定宽表格整页 1568→576 并居中）。收口方式＝宿主 `.app-main > *` / `.page-body > *` 给 `width: 100%; min-width: 0`，封顶权留在页面根的 `--page-max`。新增纵向 flex 壳层承载版心时同此处理；守卫 `tests/unit/layoutWidthGuard.spec.js`。
8. 回报格式：DONE + ASCII 布局图 + 新能力清单（每条：能力→数据源→白名单改动）+ 白名单 diff 清单。

## Wave 1（六路并行，运营主战场）

### W1-1 概览 OverviewHome —— 场景：晨报头版（彭博终端首页/报纸头版）
正典：头条区大数字+板块栅格。新能力：①「今日头版」头条带：数据最新日期/运行账户数/近期任务与回测汇总（取页面现有 fetch，盘点后映射）；②板块卡 mono kicker+大数字+▲▼ 涨跌字重；③快捷入口区（最近策略/报告→现有路由 push）。结构：头条带→主板块双栅→次级信息条。文件：`pages/OverviewHome.vue`；组件 ns `components/overview/`（FrontPageBand.vue 等自定点名回报）。

### W1-2 报告库 ReportLibrary —— 场景：文献检索（Google Scholar）
新能力：①即时本地过滤（检索框防抖即时筛，替换现有回车检索语义但保留其 API 路径——原 fetch 保留，纯加 computed）；②本地排序切换（日期/收益/回撤，表头点击，computed）；③行勾选对比抽屉（≤3 行→底部对比表，行内已有字段）；④comfort/compact 密度切换（UI toggle）。文件：`pages/ReportLibrary.vue`；ns `components/reports/`（CompareDrawer.vue）。

### W1-3 批量回测 StrategyBatch —— 场景：任务舰队控制台（CI 队列）
新能力：①状态汇总带（成功/运行/失败/等待计数，列表本地 reduce，computed）；②「仅看失败」一键过滤（UI toggle+computed）；③运行中行脉冲状态点（CSS 动效）；④结果表指标列本地排序。文件：`pages/StrategyBatch.vue`；ns `components/batch/BatchStatusBand.vue`。

### W1-4 批次详情 StrategyBatchDetail —— 场景：单策略运行史（CI run history）
新能力：①运行时间线条（runs 数组→纯 CSS/SVG tick strip，悬停 :title）；②最佳/最差对比条（runs 指标极值两行摘要）；③失败行 error 内联展开（error_message 已有，toggle 行）。文件：`pages/StrategyBatchDetail.vue`；ns `components/batch/BatchRunTimeline.vue`。

### W1-5 模拟实盘 PaperTrading —— 场景：组合舰队监控
新能力：①组合聚合 KPI 带（账户列表本地聚合：总资产/今日盈亏合计/运行数，computed）；②今日盈亏排行 mini（本地排序 前3/后3）；③运行状态脉冲灯。文件：`pages/PaperTrading.vue`；ns `components/paper/FleetKpiBand.vue`。

### W1-6 账户详情 PaperAccountDetail —— 场景：单账户驾驶舱（券商客户端）
新能力：①持仓占比条（持仓市值字段→横向堆叠占比条，纯 CSS，悬停 :title）；②锚点快速导航（持仓/成交/日志 三锚 tab，纯 UI）；③成交/持仓表头本地排序（computed）。净值曲线：盘点现有 API 若无时序数据则砍并记档（不造假）。文件：`pages/PaperAccountDetail.vue`；ns `components/paper/PositionsBar.vue`。

## Wave 2（数据板块六页）
Layout.vue 归 W2-1 独占（其余禁碰）。W2-1 Overview=数据健康仪表盘（freshness 瓦+异常红点）；W2-2 Logs=日志控制台（级别 chips 过滤/关键字高亮/时间快选，ConsolePanel 复用评估）；W2-3 Config=设置表单（分区锚+dirty 标记）；W2-4 Packages=包管理（类别过滤/状态分组）；W2-5 Vnpy=接口状态页；W2-6 EtfNav=数据浏览器（检索+排序+最新值高亮）。

## Wave 3（深页与长尾）
UnifiedReport/RunReport（报告页增强：CSV 导出纯前端/锚点/打印样式——已定调结构不动骨架只增强）；ResearchNotebook（笔记检索/标签）；VibeResearch（会话侧栏）；AgentTasks（任务队列带+ConsolePanel 复用）；StrategiesIndex 增强批（双击进编辑/目录分组切换——5 区正典骨架已定调，只增强）；/setup/init 向导步条。

## Legacy 裁定（待用户点头，不投入重写）
`/backtest/strategy-editor` 与新架构功能重叠——建议大爆炸验收后直接删除路由，不花重写成本。
**`/backtest/history`（BacktestHistory.vue）改判 ACTIVE 重写（W1-7，用户 12-19：标杆页验收通过并点名「它里面还有历史回测」）**——策略编辑命令条「历史回测」的落点，是在用的活页。场景=CI 任务档案队列；新能力=状态汇总带（点 FAILED 联动过滤）/自动刷新 AUTO·3s 脉冲徽/任务行状态点脉冲+重排。注意其有既有测试锁（data-testid + 行为断言冻结）。

## 策略子系统专线（方案 A · 用户 12-19 裁定「整合多引擎，流程一致」）
统一策略抽象（engine/source 为属性）+ 列表→编辑→编译→运行→报告全生命周期各引擎同流程；聚宽语料策略与原生策略同权。**引擎注册制**：后端 `EngineAdapter`（代码兼容层/编译检查/执行提交/参数 schema/状态日志映射/报告整形）+ 注册表，初始注册 RQAlpha 与聚宽兼容两适配器；**扩展位记档：之后可能整合 QMT（迅投/miniQMT·xtquant，回测或实盘/行情）——新增引擎=写适配器+注册一行，禁改主流程**；前端引擎徽标/运行参数表单/报告差异全部由 engine 元数据驱动，零引擎特判。规格待多引擎侦察回报后定稿。

## 波次收口
每波：实现者 DONE→三路审查（红线白名单核对/结构质量/行为回归）→协调者门禁（vitest/lint/build）→一页一 commit。Wave 1 期间 StrategyEditor（标杆）由另一线收口。

- [x] W1 六路 DONE + 审查 + commit ×6（+W1-7 追加页，实际七页；2026-12-19 收口：21 审全回、修复批全落、commits 51962a0/0fa359b/772f257/efcf32c/cbb41e3/fcf7a66/6f95139，vitest 285/285）
- [x] W2 六路 DONE + 审查 + 修复批（2026-12-19 收口：4 路 Qwen4 并行实现 / Qwen3.8 结构审 / 协调者门禁；440 绿 46 文件、eslint 0 错、七页 API 与既有方法体逐字未动；记档见 2026-12-19-meridian-w2-marketdata-brief.md 末尾）
- [ ] W3 长尾
- [ ] 用户逐波走查
