# StrategyEditor 分区重排样板计划（2026-12-19）

**背景**：用户走查 `/#/strategies/:id/edit` 判「样式内容还是和原来一样」——该页 5b 波只刷了 doc-mast 头层，主体（卡壳 + 代码卡头 + 双行灰按钮排）未动。按 RunReport 样板正典（Z 语法）做分区重排，力度=分区重排，接口/逻辑/绑定零改动红线不变。

**目标文件**：`frontend/src/pages/StrategyEditor.vue`（template 1-139 / script 141-652 / style 654-1005）。

---

## 设计裁定（协调者已定，实现者照做）

### Z1 档案报头重排
- `doc-title` 从泛称「策略编辑」升格为策略名：`{{ strategyId || '-' }}`（同名插值自 doc-meta 上移；eyebrow `Strategy · 策略编辑` 保留页面语义职责）。
- `doc-meta` 删掉 `mono strategyId` 段（已在标题），保留 `· 引擎 Python · RQAlpha · {{ codeSizeText }}` 与 `<span v-if="loading"> · 加载中</span>` 逐字。
- 动作区 `.sec-actions` 双行 `tool-row` → 单行 flex（align-items: baseline; gap 同 RunReport hero-top; flex-wrap: wrap 兜底）：
  - 次级静音组（btn-quiet ×3：历史回测 / 修改策略名 / 编译调试）在左，
  - 主组（保存 btn-secondary + 运行回测 btn-primary btn-run）在右，两组间可用一条竖 hairline 或间距分组。
  - 所有按钮的 `:disabled`、插值文案（`renaming ? … : …` 等）、`@click` **逐字不动**。
- 头下沿正典：单条 2px `var(--rule)`（现状已是，勿叠加第二条）。

### Z2 —— 不加
本页无 KPI 数据源，禁止为凑带造空壳；`codeSizeText` 已在 mast meta。

### 内容区重排
- 删 `.card-header` 整块（`代码` 标题 + `codeSizeText` + `加载中...` 三信息均与 mast 重复；script 无该块引用）。
- 左列去壳：删 `.card` 三件套外观（border/radius/background），让编辑器直接承接 mast 下沿；若 `PythonCodeEditor` 自身无视觉边框，保留最薄一层 hairline 承托（实现者实查组件后定夺，回报结论）。
- 右栏 `ResizableSidePanel`：全仓仅本页使用 → 允许**仅样式**微调（标题条排版向 eyebrow 小字正典靠拢；run-chip 对齐）；**props/emits/slots/模板结构零改动**。
- `.output-toolbar` 两个 row-action 保持；面板内容区留白向 token（--sp-*）靠拢，禁裸 hex。

### 冻结区
- script 区 141-652 全段零 diff。
- 模板冻结：`BacktestParamModal`、保存确认 dialog、改名 dialog、toast（80-137 行）。
- `PythonCodeEditor` 组件文件不动（`BacktestStrategyEditor.vue` 共用）。
- `doc-back` 返回眉不动。

## 门禁
- `npx vitest run` → 183/21；`npm run lint -- --no-fix` → 零错；**禁 npm run build**（协调者统一跑）。
- 禁一切 git 写。diff 仅允许：`pages/StrategyEditor.vue` +（如动）`components/ResizableSidePanel.vue` 的纯 style 段。

## 审查
交卷后三路并行：①红线 diff 审查（script 零 diff、绑定逐字、冻结区未碰）；②Z 语法结构质量；③响应式与交互回归（1280/1024/768 视口、面板折叠、dialog/toast 不受影响）。

- [x] 实现者交卷（DONE + diff 摘要）——一轮：报头升格+去壳+按钮归组
- [ ] 三路审查 PASS（对一轮态；发现并入二轮收口）
- [ ] **二轮（用户 12-19 追加裁定：「跟原来的不一样，尤其布局和样式」）——范式改：档案文档 → 代码工作台**：
  - **A 命令条**取代 doc-mast 大文档头：单窄条（约 40px，padding 10px 16px，下沿单条 2px var(--rule)）＝ `doc-back`（to/@click 逐字，降为 mono 小字）＋竖 hairline＋策略名（16px/600，弃 22px doc-title 规格）＋eyebrow 徽（mono 10 uppercase）；右侧动作=静音文字组（历史回测/改名/编译）＋保存＋运行回测，绑定逐字
  - **B 全出血工作区**：`.editor-page` 负 margin 抵销 app-main 的 sp-3（900px 媒体档为 sp-2）；`.content` gap→0，`.right` 以 border-left 2px var(--rule) 硬分栏；编辑器左缘贴屏
  - **C 底部状态栏**：doc-meta 整行信息迁移为页尾 mono 10px 条（上沿 1px hairline）：左 `引擎 Python · RQALPHA · {{ codeSizeText }}`，右 `RUN {{ lastRunId }}`（v-if 照抄面板 chip 条件）＋ `<span v-if="loading">` 逐字；命令条内不再留 meta
  - **D 视口撑高尽力**：`:deep` 推 `.python-editor/.editor-main/.editor-stack` 高度链（flex 链 `.editor-page→.content`）；撑不通不强求，退化自然生长并记档
  - 响应式：≤900px 至少保证无重叠可用（分栏退化方案实现者定，记档即可）
  - 红线不变：script 零 diff、dialog/modal/toast 冻结、PythonCodeEditor/ResizableSidePanel 组件文件仍禁改（深选择器放行）
- [ ] 二轮交卷 + 复审（对累计 diff）
- [ ] 协调者门禁（vitest/lint/build）+ commit
- [ ] 用户走查定调
