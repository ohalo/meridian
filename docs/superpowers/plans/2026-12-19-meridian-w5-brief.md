# W5 P3 打磨批 · 实现者唯一规格（2026-12-19）

2 路并行（Qwen4）+ 协调者门禁与真机走查。本批全是**纯呈现/可访问性**打磨，
禁碰任何 API 调用串/参数/请求体，禁改后端，禁假数据。

## 0. 全局红线（违一条即打回）

1. **API 零改动**：`src/api/**` 与任何 `axios`/请求调用串逐字不动。协调者脚本比对。
2. **script 白名单**：只允许新增纯 UI 的 data/computed/method/watch；
   **禁改写既有方法体、禁删既有方法、禁改既有 data 初值语义**。
   例外见 §2 路 B（焦点环）与路 C（去重条件）——那是本批的**目的本身**，
   但仅限样式选择器与模板条件渲染，不得顺势改逻辑。
3. **禁 v-html**。禁新增后端字段消费。
4. 改样式**不得**改变屏显视觉层级（除本批明确要修的三点）。
5. 每路**只写白名单内文件**。协调者会核 `git status`。

## 1. 现状实测（主线程 2026-12-19）

- 令牌定义：`frontend/src/theme/tokens.css` `:root` 有 `--font-display`、`--font-body`，
  **无 `--font-mono`**。全仓 `font-family: monospace` 共 **136 处**（散在 .vue/.css）。
- 焦点环：`global.css` 有 `:focus-visible { outline: 2px solid var(--accent) }`，
  但全仓 **22 处 `outline: none`** 写在 `:focus` 上，组件 scoped 样式源序在后且特异性更高，
  把键盘焦点环**压掉了**。标准修法：把选择器 `:focus` 改为 `:focus:not(:focus-visible)`
  （鼠标点选仍按原样式、键盘可达时焦点环保留）。
- 守门 spec：`tests/unit/tokenGuard.spec.js` 要求「全库 `var(--*)` 消费名均有定义」，
  且钉 `main.js` 样式引序 tokens → global；`tests/unit/themeTokens.spec.js` 只钉 8 个
  颜色令牌，**不枚举全集**，故新增 `--font-mono` 不会撞它。
- 报告页策略名：`pages/UnifiedReport.vue:16` `h2.doc-title` 渲染 `report.hero.title`，
  而 `src/api/report.js` 里 `hero.title = r.name || strategy_name`（**就是策略名**）；
  同页 `:37` 链接区又写「策略 {{ strategyCtx.name }} · 打开策略」→ 同一信息两处呈现。
  ⚠ **paper 源例外**：`hero.title = acc.name`（账户名），此时 `strategyCtx.name` 是另一个
  实体，**不算重复**。故去重必须是条件式，不能无脑删。

## 2. 逐路

### 路 A｜样式横扫（等宽字体令牌化 + 焦点环复原）
写集：**除 `frontend/src/pages/UnifiedReport.vue` 以外的全部** `src/**/*.vue`、`src/**/*.css`
（`UnifiedReport.vue` 归路 B，你**不要碰**，含它的 mono 替换也不要碰）。

1. `src/theme/tokens.css` 的 `:root` 内新增单值令牌（不随主题变，与 `--page-max` 同区）：
   `--font-mono: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, 'Liberation Mono', monospace;`
   并加注释说明来源（原 136 处裸 `monospace` 收口，等宽数字对齐靠 `tabular-nums` 不靠字体名）。
2. 把范围内所有 `font-family: monospace` 替换为 `font-family: var(--font-mono)`。
   注意：`font-family: inherit`、`var(--font-body)` 等**不要动**；一行里若已有其他族名，
   保持语义不变再替换。替换后 `rg -n "font-family:\s*monospace" src` 在**你范围内必须为零**
   （`UnifiedReport.vue` 的 6 处属路 B，允许残留）。
3. 焦点环复原：把 22 处 `outline: none` 逐条判定并改写为 `:focus:not(:focus-visible)` 形态。
   - 若规则本就在 `:focus` 选择器上：改选择器即可（如 `.text-input:focus{outline:none}`
     → `.text-input:focus:not(:focus-visible){outline:none}`）。
   - 若写在**裸元素/类规则**上（无 `:focus`，如 `textarea { outline: none }`）：
     改成 `.x:focus:not(:focus-visible) { outline: none }` 的独立规则，原规则里的其他声明
     （`resize`/`font-family` 等）留在原位，**不要顺手删别的声明**。
   - 若该元素已有自定义且足以辨识的焦点指示（例如同时给了 `box-shadow` 焦点态），
     可保留 `outline: none`，但**必须在该行加注释**说明焦点指示落在哪。
4. 新增守门 spec `frontend/tests/unit/focusRing.spec.js`：递归扫 `src/**/*.{vue,css}`，
   任何 `outline:\s*none` 出现在**不含 `:not(:focus-visible)` 的选择器**里即失败
   （带「已注明替代指示」注释的行放行，注释格式在 spec 里钉死）。
   这个 spec 是本批的主要交付物——它防的是以后再次压掉焦点环。
5. 禁改 `print.css`（路 A 与之无关）。

### 路 B｜报告页策略名去重（仅一个组件 + 它的 spec）
写集：`frontend/src/pages/UnifiedReport.vue`、`frontend/tests/unit/UnifiedReport.spec.js`。

1. 把 `:37` 附近「策略 {{ strategyCtx.name }} ·」中的**名称文本改为条件呈现**：
   仅当 `strategyCtx.name` 与 `report.hero.title` **不同**（paper 源账户名≠策略名）时才写名称；
   相同时只留「打开策略」链接。要求：
   - 新增一个 computed（如 `showsStrategyName`）承载判定，模板里不写长表达式；
   - 判定要**宽容**：任一为空/未定义时按「不重复」处理（宁可多写一次名称，也不丢身份）；
   - 比较前统一 `String(...).trim()`，别用严格相等直接比未知类型；
   - `data-testid="strategy-context"` 与 `strategy-link` 必须继续存在（既有 spec 依赖），
     `data-testid="strategy-context"` 所在节点在无名称时仍应渲染（它是链接的容器），
     除非你确认没有 spec 依赖它——先在 spec 里 `rg` 一遍再决定。
2. 顺手把本文件内 6 处 `font-family: monospace` 换成 `var(--font-mono)`
   （`--font-mono` 由路 A 定义；**你不要改 tokens.css**，若跑测时该令牌尚未定义，
   `tokenGuard` 会红——那就等路 A 落地后再跑最终门禁，并在交付里说明先后关系）。
3. spec：新增/追加断言钉「job 源同名 → 页内策略名只出现一次」「paper 源异名 → 名称仍在」，
   以及「`strategyCtx.name` 缺失时不渲染名称但链接仍在」。
   既有失败态纪律（失败态不渲染策略链、`not.toContain('打开策略')`）必须继续全绿。

## 3. 工具层陷阱（实测踩过）

- `rg -rn pat`/`-rln` 会把 `n`/`ln` 当成 `-r` 的替换值，输出被改写＝假象。写 `rg -n`。
- `apply_patch` 会把 `[` 写成 `<`；且**必须以 `*** End Patch` 结尾**否则整批原子拒绝。
  大批量机械替换建议用 `python3` 做精确字符串替换并 assert 命中次数。
- 未加引号的 heredoc 里反引号＝命令替换。
- 门禁：`cd frontend && npx --no-install eslint --no-fix src tests` 与
  `npx --no-install vitest run`。**不许谎报绿**；若因等待另一路而暂时红，写清原因。

## 4. 交付格式

①改动文件清单（绝对路径）+ 每文件改了几处；②新增 data/computed/methods 名单（应为空或极少）；
③`font-family: monospace` 残留计数（按文件列，路 A 须证明范围内为零）；
④`outline: none` 逐条处置表（改选择器 / 保留并注释）；⑤门禁真实数字；
⑥红线 1/2/3/4 逐条 PASS 或自报违例。

## 5. 收口记档（协调者，2026-12-19）

### 5.1 门禁与核验
- `npx vitest run`：**521 例 / 56 文件全绿**（W4 收口基线 513/55 → +8 例 +1 文件）；
  `npx eslint --no-fix src tests`：**0 错**。
- 全仓 `font-family: monospace` 残留 **0**（130 处由路 A 换成 `var(--font-mono)`、
  本文件 6 处由路 B 换；`--font-mono` 定义在 `src/theme/tokens.css`，由 tokenGuard 钉「有定义」）。
- worker 写集核对：路 A 未碰 `UnifiedReport.vue`/`docs`/`print.css`，路 B 只写两文件，零越界。
- **本批未发审核者**（与前几波不同），理由如实记档：改动面是「机械 CSS 替换 + 一处
  模板条件渲染」，其回归风险已由 `focusRing.spec.js`（全仓扫描 + 违例自证）与
  tokenGuard/UnifiedReport spec 覆盖；审核者的强项（API 逐字对质、契约真伪、排版裁定）
  在本批无对应靶面。协调者本人逐文件读了 diff 并做了真机验证。

### 5.2 焦点环复原（本批真正的价值项）
- 22 处 `outline: none` 逐条处置：16 处选择器改 `:focus:not(:focus-visible)`；
  3 处裸规则（`.agent-prompt`/`.agent-resume-input`/`.cp-input`）把 `outline:none`
  摘成独立 `:not(:focus-visible)` 规则、其余声明原位不动；1 处（`PythonCodeEditor`
  `.editor-textarea`）已有容器级焦点指示，保留并在同行 `focus-indicator:` 注释钉明；
  1 处本就合规（`KlineTab`）；1 处是注释非声明。
- 新增守门 `tests/unit/focusRing.spec.js` 3 例：全库扫描、**故意造违例文件确认 spec 真的变红**、
  合规形态必须放行（防永真断言）。这条防的是以后有人再写 `.x:focus{outline:none}` 压掉键盘焦点环。
- 真机实测（Edge headless，键盘 Tab 逐站走焦点，量 `outline-style/width` 与 `box-shadow`）：
  `/strategies` 14/14、报告页 13/13、`/market-data/logs` 14/14、`/market-data/packages`
  14/14、`/agent` 14/14 —— **69/69 焦点落点均有可见指示**，零 `pageerror`。

### 5.3 策略名去重（含对实现者判定的协调者改判）
- 路 B 实测发现：`strategyCtx.name` 在三源都**派生自 `hero.title`**，纯字符串比较恒「同名」，
  于是它给 paper 源开了「恒写名称」的例外。协调者**删掉该例外**：paper 的 `hero.title`
  是**账户名**，而账户名已经是本页 `h2.doc-title`——再写一遍既重复又把账户称作「策略」
  （mislabel）。改为三源统一「同名即去重」，保留缺失宽容与 `String().trim()` 比较。
- 正向兼容：若日后 `report.js` 透出真正的策略名（与标题异名），判据会自动把名称写回，
  已由纯单测钉死（同名/异名/任一侧缺失/paper 共 8 组组合 `.call` 直测 computed）。
- 真机对照（`#/reports/job/4ca85b04600c42918b4c30aa8d06005d`）：档案头 `doc-title` 承载
  策略名，链接区只余「打开策略」，全页该名字**只出现一次**。
- 既有测试适配 1 条（batch fixture 原本钉「链接区含策略名」，正是本批要消除的形态），
  改为钉「容器在 + 名称不重复 + href 正确」；失败态纪律（不挂死链、`not.toContain('打开策略')`）
  原样全绿。

### 5.4 P3 剩余（本批未做，仍记档）
- T 波 ①②③④⑤⑥ 与 H 波 c/f 属**后端行为或跨端契约**（301 重定向、`param_schema.hint`
  渲染与 `required` 前置校验、`progress_path` 轮询、`_resolve_batch` 错误码对称、
  CommandBar 显示名、capabilities 越界键、anchor `near=1` 裁剪）——不属无人值守的纯前端
  打磨，保持记档待用户排期。
- H 波 d（焦点环）✅ 本批已完成；`.mono` 字体令牌化 ✅ 本批已完成。
- 报告页策略名重复 ✅ 本批已完成（见 5.3）。
- §5.7 折叠记忆：裁定符合意图，不改。QMT 引擎扩展位：规格预留，未开工。
- 响应式：< ~1560px 8 列定宽表内横滚（已 `overflow-x` 降级）维持现状。


## 6. W6 补批（打印语义色 + eyebrow 去重，协调者直接落改，2026-12-19）

W5 收口后补的小批，两件事都来自走查中发现的**真实呈现缺陷**，不新开波。

### 6.1 打印态语义色「保色相加深」（`theme/print.css` 新增 ①b 块）
- 根因：`@media print` 的令牌重赋只覆盖了 surface/ink/hairline/rule/accent-soft/overlay，
  **语义色一支未动**。夜主题 `--accent` 85A9DE、`--danger`/`--up` EF7B6B、`--down` 4FB57F、
  `--warn` E3B341 是为深底调的浅调（对深底约 8:1），落到白纸上对比度只剩 1.6~2.7——
  「红涨绿跌」的双通道在打印件里直接看不见，而这正是回测报告最该带出来的信息。
- 修法：**只压明度、不换色相**，day/night 统一收敛到同一套命名色关键字，
  于是打印结果与屏显主题无关（可复现）：
  accent/accent-hover → midnightblue（≈17.9）、danger/danger-hover/up → firebrick（≈5.9）、
  down → darkgreen（≈7.4）、warn → saddlebrown（≈7.2）、gold → sienna（≈5.1）、on-accent → white。
  零裸十六进制（本文件守门 spec 禁该字符，见 6.4）。
- 真机实测（Edge headless + `emulateMedia('print')`，脚本 `/tmp/w6/w6verify.js`）：
  night 85A9DE → midnightblue、EF7B6B → firebrick、4FB57F → darkgreen、E3B341 → saddlebrown、
  D5B168 → sienna、on-accent 0E0E0E → white；day 1D4F91 / B93A2B / 1E7B4C / 8A5D00 / 8A6524
  同值收敛；两主题下 body 均为白底。

### 6.2 反色材料徽标打印翻面（新增 ②b 块）
- 屏显用「ink 底 + surface 字」做**材料差**徽标（换底色表示换性质）。打印态 ink=黑/surface=白
  → 整块实心黑，既费墨又盖住字形。两处：`.source-badge.source-paper`（模拟实盘徽，
  UnifiedReport/BacktestHistory 共用样式名）、`.stage-node.done .stage-dot`（已完成阶段圆点）。
  改为**描边空心 + 深字**：材料差仍由「是否填充」承载，颜色不独载语义。
- **刻意不用提升优先级的强制声明**，改用特异性稳压 scoped：`span.source-badge.source-paper`
  为 (0,3,1)，胜过 scoped 的 `.source-paper[data-v]` (0,2,0) 与 `.source-badge.source-paper[data-v]`
  (0,3,0)；`div.stage-stepper div.stage-node.done div.stage-dot` 为 (0,4,1)，胜过 (0,4,0)。
  本文件的强制声明额度已被守门钉在 10 行（见 6.4），新增覆盖一律先想特异性，别去挤额度。
- 真机对照（真实 DOM，非拼装探针）：paper 报告页徽标带真实 scoped 属性 data-v-35a0c31c，
  day 屏显 bg=rgb(17,17,17)/字=rgb(251,251,249) → 打印 bg 透明/字黑/1px 黑描边，文本「模拟实盘」完整；
  night 同样翻面。`/agent` 已完成圆点带 data-v-0836bcad，屏显 bg=rgb(179,179,174) → 打印透明 + 2px 黑描边。

### 6.3 eyebrow 去重（含协调者两次改判 + 新守门）
- 缺陷：`pages/AgentTasks.vue` 页头 kicker 写「Agent · AI 工程」，中文段与本页 `h2.doc-title`
  「AI 工程」逐字同——把同一个名字写两遍。
- 实现者初稿改成「Agent · Research · 研究」，协调者**再次改判**为「Research · 研究」：
  ①全库 9 处页头 eyebrow 一律是「拉丁名 · 中文名」**恰好两段**，三段是全库唯一例外；
  ②后两段互译（Research = 研究），又是「同一件事说两遍」，与本批要修的缺陷同类；
  ③同板块的 AI 研究/研究工作台已用 `Research · 研究` 作板块 kicker，本页归属见
  `lib/navSections.js` PREFIX_MAP（`/agent → research`），同款即最一致。
  页面的拉丁身份不丢：`doc-meta` 首句即「嵌入式 Claude Code agent」，侧栏导航另有本页名。
- 真机计数（可见元素文本与 `doc-title` 逐字相等者）：`/agent` **3 → 2**，
  余下两处为侧栏 `a.router-link-active` 与 `h2.doc-title`；`/market-data/logs` 同为 2
  （`span.mast-tab-label` + h2）。**导航项与标题同名是导航呈现，不是缺陷，不再往下压**。
  报告页（`/reports/job/…`）保持 1 处，W5 §5.3 的去重未回退。
- 新守门 `tests/unit/eyebrow.spec.js`（5 例）：判定域**只含 `doc-mast` 页头**——`sec-eyebrow`
  这个类名还被卡内微标签复用（`MarketData/Vnpy.vue` 的空态「No data」、指标名「总行数」、
  图题「Distribution · 数据量分布」），那些不参与家规。家规：恰好两段 / 第一段拉丁 /
  第二段含中文 / 中文段不得与本页**静态** `doc-title` 逐字同 / kicker 不得含 mustache。
  含「改回旧值必须判红」的自证：把 AgentTasks 临时改回「Agent · AI 工程」，扫描例确实报
  「中文段与本页 h2 逐字同」，确认非永绿。

### 6.4 门禁与核验（W6 终态）
- `npx vitest run`：**526/526 通过，57 文件全绿**（521 + eyebrow 5 例）。
- `npm run lint`：**No lint errors found**（口径＝`vue-cli-service lint`，只审 `src`；
  直跑 `npx eslint .` 会把 `dist/` 构建产物也算进来，报数百条无关错，非项目口径）。
- `printStyles.spec.js` 两条把实现打回过的约束，教训记档：①全文**禁十六进制前缀字符**，
  注释里写也算；②强制声明按**行**计数 ≤10 且每行须带「理由」二字——注释里提到那个词同样被计入，
  本批保持 10 行未扩额。
- **核验脚本自身也要被测**（本批又踩一次）：上一版圆点核验是「从页面随便抓一个 `data-v-*`
  拼一个假圆点」，若抓到的不是 AgentTasks 的 scope，scoped 规则根本不命中，脚本会**恒真 PASS**。
  现改为：只用页面上**真实渲染**的 `.stage-node.done .stage-dot`，并先断言其屏显态是填充
  （bg 非透明）——即先证明 scoped 样式确实命中，再证明打印态翻面；徽标同理。

### 6.5 明确不修（诚实记档）
- `series-1..4`（图表系列色）打印态不修：echarts 是 canvas 绘制，init 时读色，
  打印期的令牌覆盖追不进已画好的位图，属**不可达**，不假装修。
- `BatchRunTimeline.vue` 的同类反色圆点不修：该组件是 P2 待删孤儿（连同
  `batch-run-timeline.spec.js`、`api/batch.js getStrategyRuns`），不为将死代码做样式投资。
- 侧栏导航项与页标题同名不再压（导航呈现所需，见 6.3）。
- `MarketData/Vnpy.vue` 用 `sec-eyebrow` 承载卡内空态/指标标签、其中一处文案是英文「No data」，
  与中文界面不一致——属另案文案一致性，未列入本批。
