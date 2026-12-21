# W7 P3 零星打磨批 · 规格与收口（2026-12-19）

无人值守可做的三件 P3 前端打磨（2 路 Qwen4 worker + Qwen3.8 审核 + 协调者门禁/真机）。
禁碰后端、禁改 API 串、禁假数据。P3 清单里剩下的 T 波其余项与 H 波 f 属后端/跨端契约，本批不做。

## 1. 本批三件事

- **H 波 c**：`components/BacktestHistory.vue` 详情面板缺一个诚实态——批量源行 status 已是终态
  （success/no_trade）但 `job_id` 为空（脏库可达）时，`fetchDetailResult` 的 `!jobId` 早退
  （**正确行为，未动**）+ 模板链前三条件全假 → 掉进 `v-else` 的 `.detail-layout`，
  `detailResult` 恒 null → **渲染一张什么都没有的空卡**。
- **T 波 ②**：`pages/StrategyEditor.vue` 统一运行参数弹窗的 `normalizeParamSchema`
  丢弃后端 `param_schema` 既有的 `hint` 与 `required` 两键。
- **文案**：`pages/MarketData/Vnpy.vue` 空态挂一个英文 kicker「No data」，与全中文界面不一致。

## 2. 契约实测（真后端，2026-12-19，逐字）

`GET /api/strategies/<uuid>` → `strategy.adapter.param_schema`（**用 `name` 键，不是 `key`**）：

- rqalpha（`46c3b2dfeffa427c8cdffca1e3ec84d8`）：`start_date`/`end_date`
  `{type:'date', required:true}`（**无 hint**）；`cash` `{number, default:100000}`；
  `benchmark` `{string, default:"000300.XSHG"}`；`frequency` `{string, default:"1d", options:["1d"]}`。
- jq：三字段 `required:false` 且各带 `hint`——
  「空 = 沿用系统配置默认」×2、「空 = 沿用系统配置默认（1000000）」。

两引擎正好一个用 `required`、一个用 `hint`，是这条渲染器缺口的天然双面测试样本。

## 3. 逐路改动

### 路 A｜H 波 c 诚实态
- 模板链在 `result-not-ready` 之后、`v-else` 之前插入 `v-else-if="!selectedRun.job_id"`，
  渲染 `div.empty-block[data-testid=result-no-job]`，文案讲清
  是什么（没有关联的工作台任务标识）/为什么（结果明细无法加载）/影响什么（档案区与行级指标不受影响）。
- **同步 `resultPanelVisible` 加 `&& !!run.job_id`**——该 computed 自带注释要求与模板链
  逐条件同源；漏改会让行级指标摘要条让位给这张空卡（本仓红线，审核者 A 项逐条对质过）。
- 新态另起 testid，不复用 `result-not-ready`：终态不是「未就绪」，文案不能串门。

### 路 B｜T 波 ② hint + required
- `normalizeParamSchema` 透传两键：`hint`（String 化 trim，缺省 `''`，**原样透传后端串，前端零自造文案**）、
  `required`（仅严格 `true` 或字符串 `'true'` 为真，`0`/`'false'` 一律 false）。
- 模板：`required` → label 内 `*`（`title="必填"`）+ 控件 `aria-required="true"`；
  `hint` → 控件下方 `.param-hint`（`v-if` 才渲染，禁空 `<p>`），控件 `aria-describedby`
  指向 `unified-param-hint-<key>`；**无 hint 时该属性整体不挂**，不留悬空引用。
- `confirmUnifiedRun` 前置必填拦截：`field.required && text === ''` → 写
  `参数「<label>」为必填` 并 return。
  **必须排在 number 的 `text === '' → continue` 之前**，否则 required 的 number 字段永远漏网
  （用例专门钉了 required number 留空也被拦）。
- 协调者补判：worker 只给了 `title`，读屏不可靠 → 追加 `aria-required`（本仓首个用法，HTML 标准通道）。
- 样式只用既有令牌：`--danger`（必填标记）、`--ink-3` + `--fs-body` + `--sp-1`，零裸 hex/px。
- **本模块红线：零引擎字面量**——渲染器不得出现 rqalpha/jq 判断、不得按字段名硬编码必填（审核者 D 项 grep 核实）。

### 路 C｜Vnpy 空态文案（含对审核者意见的采纳）
- 先把英文 kicker「No data」改成「等待导入」，审核者随即抓出真问题：
  上方 header meta 已写「未导入」、下句结论已写「尚未导入」，**同一件事在 4 行内说三遍**——
  与 W6 eyebrow 去重同判例。改判为**摘掉 kicker**，让结论句直接领读（版式实测未塌：
  空态块 202px、结论句 14px=`--fs-lead`、三步行仍在）。
- 钉住：`market-data-vnpy.spec.js` 断言 `.empty-body` 内不得再出现 `.sec-eyebrow`，
  且空态文案不含英文裸标签。该断言经「把 kicker 加回去必须变红」自证非永真。
- `tests/unit/eyebrow.spec.js` 注释同步（它拿 Vnpy 的卡内标签举例说明守门判定域）。

## 4. 审核者（Qwen3.8，只读沙箱）结论

**PASS-WITH-FIXES，0 BLOCKER**。A–I 九项逐条 PASS。采纳两条：
- IMPORTANT：工作树里有一处未在送审 diff 内的改动（`eyebrow.spec.js` 注释）——送审面要等于改动面，
  已并入本批提交与描述。
- MINOR：Vnpy 三重同义反复 + 新文案无测试钉 → 见 §3 路 C。
它同时报告「只读沙箱跑不了 vitest（EPERM 写缓存）」——**审核者的静态审不能替代协调者门禁**，
全量测试必须协调者本人跑。

## 5. 门禁与真机（本批终态）

- `npx vitest run`：**532/532 通过，57 文件全绿**（526 → +6：路 A +1、路 B +5）；`npm run lint` 0 错。
- **零删除硬核对**：逐文件比对 HEAD 与现在的 `it('...')` 标题集合，无任何既有用例被删/改名。
- ⚠ **worker 自述数字不可信**：路 B 报告「+6 用例」，实测 `it(` 计数 23→28 只加了 5 例。
  总数按 526+6 反推会一直差 1——凡数字对不上就查到底，别接受「大概是算错了」。
- 真机（Edge headless，脚本 `/tmp/w6/w7verify.js`，24 项全 PASS）：
  - rqalpha 弹窗：仅开始/结束日期带 `*` 与 `aria-required=true`，非必填无残留；无 hint 不渲染 hint、
    不留悬空 `aria-describedby`；留空点「开始回测」→ 警告「参数「开始日期」为必填」、
    **`/run` POST 数 = 0**（没拦住就会真起回测）、弹窗不关。
  - jq 弹窗：三条 hint 与后端串**逐字同**（含全角括号那条），无 `*`，`aria-describedby` 指向真实存在的 id。
  - H 波 c：真库已无 `job_id` 为空的行，故用 `page.route` **拦响应注入脏行**（不改库），
    并先断言「注入确实生效」防恒真——诚实态出现、`.detail-layout` 消失、
    未误用「结果未就绪」、摘要条在场（总收益 3.10%／年化 18.67%／最大回撤 2.44%／夏普 1.7828）。
  - 正常成功行回归：仍走结果面板（4 个页签 + 有数字），摘要条让位，零 pageerror。
- 全程**未提交任何真实回测**（校验「放行」路径靠单测，真机只验拦截与呈现）。

## 6. 明确不做
- T 波 ①③④⑤⑥、H 波 f：后端行为或跨端契约（301 重定向、`progress_path` 轮询、
  `_resolve_batch` 错误码对称、CommandBar 显示名、capabilities 越界键、anchor `near=1`）。
- Vnpy 卡内其他 `sec-eyebrow` 用法（指标名「总行数」「覆盖区间」、图题「Distribution · 数据量分布」）
  属卡内微标签，不是页头 kicker，不参与 eyebrow 家规——保留。
