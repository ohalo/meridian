# StrategyEditor 推倒重写：Strategy Workbench（2026-12-19）

**背景**：用户 12-19 三连裁定——一/二轮「分区重排」仍属打补丁，要求**推倒重来、做得比原来更好**。本页从模板到结构重写；功能链路（API/流程）一条不丢，交互体验按 IDE 规格**增配**。前序样板计划 `2026-12-19-strategyeditor-sample.md` 的二轮为该页铺命令条/出血/状态栏基座，本计划以重写覆盖之。

**红线修订**（覆盖旧「script 零 diff」）：script 允许**白名单增改**——新增 data 键、computed、生命周期监听、成功路径赋值；**所有 API 调用、方法体逻辑、路由行为零改动**；三个弹窗/modal/toast 行为语义保持（模板可挪位重写，交互等价）。

---

## 架构（写作计划正典：小而专注的文件）

```
pages/StrategyEditor.vue            —— 装配层：数据/方法/流程（逻辑保持）+ 新工作台区
components/workbench/CommandBar.vue —— 新：命令条（纯展示，props in / emits out）
components/workbench/StatusBar.vue  —— 新：底部状态栏（纯展示）
components/workbench/ConsolePanel.vue —— 新：控制台内容区（日志+工具条+自动跟随）
tests/unit/workbench.spec.js        —— 新：三组件 mount 规格
```

ResizableSidePanel / PythonCodeEditor **组件文件零改动**（拖宽/折叠/高亮链路已验证，复用）。
> 修订（修复批，三审后备忘）：ResizableSidePanel 获一处预授权例外——仅样式层两处 padding 改 `var(--sp-*)` 令牌（零 script、零模板改动），不构成行为回归；PythonCodeEditor 仍零改动。

## 新增交互（“更好”的实质）

1. **dirty 感知**：`savedCode` 快照（加载成功与保存成功时赋值）；`dirty = strategyId && code !== savedCode`。命令条保存钮与状态栏显示 `● 未保存` / `已保存 HH:mm`（savedAt）。保存按钮不禁用（行为不回退）。
2. **⌘S / Ctrl+S**：mounted 注册 keydown（`event.metaKey||ctrlKey && key==='s'` → preventDefault → 走现 handleSave 入口，含 showSaveConfirm 流程；composing/repeat/altKey 守卫照 App.vue CommandPalette 先例；三审追加：弹窗态 showSaveConfirm/showRenameModal/showParam 早退，防叠加第二层保存流）。beforeUnmount 注销。路由切 id（loadStrategy 成功路径）时复位 savedAt/compileState——保存时间与编译片属上一策略，不得漂移。
3. **编译状态片**：`compileState: '' | 'ok' | 'fail'`，在现 handleCompile 的成功/失败路径各加一行赋值；命令条渲染 `编译通过/编译失败` mono 徽。
4. **控制台自动跟随**：ConsolePanel 内 watch outputText → nextTick scrollTop=scrollHeight（仅新增输出时跟随）。
5. **视口撑高**：flex 高度链（.app-main 已 flex column）+ :deep 打通编辑器；打不通记档退化。

## 组件接口（实现者照此，不得擅改）

**CommandBar** props：`strategyId:String, saving/renaming/compiling/dirty:Boolean, compileState:String('' | 'ok' | 'fail')`；emits：`history, rename, compile, save, run`；内置 `router-link :to="backTo"`（prop backTo 默认 '/strategies'，文案 `‹ BACK · 返回` 逐字）。按钮文案三元（改名中…/编译中…/保存中…）逐字沿用现页。布局：mono 返回链｜竖 hairline｜策略名 16px/600｜状态徽（编译片、dirty 点）｜margin-left:auto 动作组（静音三钮 + 保存 + btn-primary 运行回测）；下沿单条 2px var(--rule)；flex-wrap 兜底。

**StatusBar** props：`engine='Python', framework='RQAlpha', codeSizeText:String, lastRunId:String, loading/dirty:Boolean, savedAt:String('' 表示无)`。渲染：上沿 1px hairline，mono 10-11px ink-3，space-between；左 `引擎 {{engine}} · {{framework}} · {{codeSizeText}}` + loading span；右 dirty ? `● 未保存` : savedAt ? `已保存 {{savedAt}}` : 空 + `v-if=lastRunId` `RUN {{lastRunId}}`。

**ConsolePanel** props：`outputText:String, loadingLog:Boolean, lastRunId:String`；emits：`fetch, clear`；内部 `<pre ref=...>` 自动跟随。工具条两钮文案（拉取中…/清空）逐字。

三组件：scoped style、零裸 hex、全 token；mount spec 覆盖 props 渲染 + emits 触发 + dirty/compileState 条件分支 + ConsolePanel 自动跟随（jsdom 下 scrollTop 断言从简：调用后 scrollTop 被赋值即过，jsdom 恒 0 则 mock scrollHeight）。

## 页面重写要点（装配层）

- 模板全新：CommandBar → 全出血 `.workbench`（grid 1fr auto gap0，右栏 border-left 2px rule）→ StatusBar → 冻结弹窗区（三 dialog/modal + toast 语义等价重写，DOM 结构可换，类名可换，遮罩点击关闭/Enter 提交/Esc 行为保持）。
- `.editor-page` 负 margin 出血（壳层 sp-3 / ≤900 档 sp-2）；≤900px 分栏退化纵向堆叠、分栏线转横。
- script：现方法整体保留（load/save/rename/compile/run/log/collapse/panelWidth 等），仅按「新增交互」节白名单增改；实现者交卷必须附 **script 白名单 diff 清单**（逐处行号+理由），供审查比对。
- 行为回归清单（审查③逐条核）：加载→编辑→保存确认→保存成功刷新快照；改名后 masthead 标题与路由同步（若现逻辑含跳转则保持）；编译 toast 不丢；运行回测 modal 全链；历史跳转；面板折叠/拖宽；⌘S 与既有全局 ⌘K 互不干扰。

## 执行波次

- **Wave A（并行 3 路，即刻）**：A1 CommandBar+spec、A2 StatusBar+spec、A3 ConsolePanel+spec（新文件互不冲突；禁碰 pages/StrategyEditor.vue）
- **Wave B（A 齐 + 二轮实现者收工后）**：装配重写 StrategyEditor.vue（含白名单 script 增改）
- **审查（并行 3 路）**：①API/流程零改动 + 白名单 diff 核对；②视觉/排印正典（对齐 RunReport 语法+令牌）；③行为回归清单 + mount spec + vitest/lint/build
- 门禁：vitest（基线 183 只增不减）/ lint --no-fix / build（协调者统一）；commit 分两笔：组件+spec 一笔，页面重写一笔。

- [x] Wave A 三路 DONE（commit `b6bac39`）
- [x] Wave B 装配 DONE（附白名单 diff，204/24 绿）
- [ ] 三路审查 PASS（在跑）
- [ ] 门禁 + commit ×2（Wave B 笔待审后）
- [x] **用户走查 12-19：「这个页面没有问题」——标杆通过**；追加「它里面还有历史回测」→ BacktestHistory 改判活页重写（W1-7，见总工程计划）
