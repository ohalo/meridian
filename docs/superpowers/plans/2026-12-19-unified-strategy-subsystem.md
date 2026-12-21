# 统一策略子系统规格（方案 A · 多引擎 · 流程一致）

> **For agentic workers:** 逐任务派发实现者（superpowers:subagent-driven-development）。锚点行号出自 2026-12-19 多引擎侦察报告，动手前须核 HEAD 实态。

**Goal:** 所有策略（原生 RQAlpha / 聚宽语料 / 未来 QMT）在 列表→编辑→编译→运行→报告 全生命周期走同一流程、同一入口；引擎是策略的属性与适配器键，不是散落的分支。

**Architecture:** 侦察裁定「重构面比想象小」——统一登记表（`registry.py:19-49`，engine+source+ref_type）、统一读取（`GET /api/strategies/<uuid>`，`strategies_api.py:232-246`）、跨引擎运行入口（`POST /api/batch/start {strategy_ids:[uuid]}`，`runner.py:102-138`）、三源报告（`report.js` 三 adapter + `sources.py:56`）、job 产物两链同构货币——**皆已存在**。本规格只做四件事：①把隐式引擎分支收敛为显式 **EngineAdapter 注册表**；②补四个统一写端点；③编辑器 uuid 化（消灭 404 静默回落模板的根因，`StrategyEditor.vue:414-417`）；④前端零引擎特判（能力元数据驱动）。

**红线（全任务通用）：** ①paper 物化镜像行（`jq_<hex>`）**禁可编辑**——用户改动会被 paper 重物化覆盖（`strategy_source.py:137-144`），镜像行维持列表折叠+不跳转；②`batch_runs`/`batch_state`/登记表/版本库 schema 零迁移；`_BATCH_LOCK` 互斥与在跑批次零感知；③`/api/internal` agent 修复链不动；④paper 执行链不动；⑤聚宽兼容层 `jq_compat.py`（5535 行自研 JQ→rqalpha 垫片）不动其语义。

---

## 0. EngineAdapter 注册表（新增 `backtest/app/strategies_engines.py`）

把现有两链隐式分支形式化为适配器协议（**包裹既有链，不重写执行**）：

```python
class EngineAdapter:                # 协议基类
    engine: str                     # 'rqalpha' | 'jq' | （未来 'qmt'）
    def resolve_code(self, row) -> str            # 生效源码（含 active_version 语义）
    def save_code(self, row, code, author) -> dict
    def compile_check(self, code, workdir) -> dict
    def submit_run(self, row, params) -> dict     # {'mode','job_id','report_path','progress_path'}
    def param_schema(self) -> list[dict]          # 前端运行参数表单元数据
    def capabilities(self, row) -> dict           # {'can_rename','can_cancel_run','can_delete','history_view','compile':True}

REGISTRY: dict[str, EngineAdapter] = {}           # register() 幂等注册
```

- **RqalphaWorkspaceAdapter**：resolve=`load_strategy`（`runner.py:712`）；save=`save_strategy`（`runner.py:678`）+ `detect_engine` 重算回写登记表；compile=现 worker（`runner.py:1571+`）；run=直通 `POST /api/backtest/run` 语义（可取消、freedom 参数全）；schema=start/end/cash/benchmark/frequency；capabilities：can_rename=True, can_cancel_run=True, history_view='/backtest/history'。
- **JqCorpusAdapter**：resolve=`resolve_source`/`_load_batch_source`（`registry.py:224-268`）；save=`versions.apply_strategy_fix(ref_id, code, author='user')`（`versions.py:55-105`，写新版本+激活，复用 AI 修复闭环，版本链 append-only 天然留痕）；compile=worker 注入 `JQ_LOCAL_DATA_DB` 不可行项按 P4 处理；run=`BatchService.start_batch(strategy_ids=[uuid])` 单策略子集（`service.py`，job 产物照写故回 job_id）；schema=start/end/cash（benchmark 从 features 自动，runner.py:449）；capabilities：can_rename=False（改名=语料文件名域，不在本期开放）, can_cancel_run=**False**（批量链无单任务取消——诚实呈现）, history_view='/batch/strategies/<ref_id>'。
- **QMT 扩展位（记档不实现）**：新引擎=一个 Adapter 类 + `register()` 一行；端点/前端禁止出现 `engine ==` 字面量分支，只许查 capabilities/schema/REGISTRY。

## 1. 统一端点（`strategies_api.py` 增，全走 REGISTRY 分发）

| 端点 | 语义 | 备注 |
|---|---|---|
| `GET /api/strategies/<uuid>`（扩） | 现 code/engine 基础上增 `adapter` 块：`{engine, param_schema, capabilities}` | 编辑器一次拉全驱动 UI |
| `POST /api/strategies/<uuid>/code`（P1，新） | `{code}` → adapter.save_code；返回 `{version?/ok, engine_recheck?}` | workspace 分支保存后 `detect_engine` 若改判 engine（如加了 jq import）须回写登记表并回显 |
| `POST /api/strategies/<uuid>/compile`（P4，新） | `{code}` → adapter.compile_check | jq 引擎 worker：`jqdata` 从缺依赖名单剔除或注入兼容层可 import 路径（`runner.py` `_COMPILE_WORKER_SOURCE` 沙箱 `PYTHONPATH=""` 现状会把 jq 代码必报假依赖错） |
| `POST /api/strategies/<uuid>/run`（P3，新） | `adapter.submit_run` → 统一回执 `{job_id, report_path, progress_path, cancellable}` | jq 语料经 batch 链：**批量在跑时 409 原样透传**，前端 toast 明示「批量队列繁忙」；两链产物同构故 job 报告端点两链通用 |

旧端点（`/api/backtest/strategies/<stem>`、`/api/batch/*`、`/api/backtest/run`）**全部保留不动**——agent 链、批量页、快路径兼容。

## 2. 前端统一（编辑器 = 唯一策略工作台）

- **goView 统一**（`StrategiesIndex.vue:619-628`）：删除 `batch_strategy → batch-strategy-detail` 分支——所有非镜像行 → `/strategies/<registry_uuid>/edit`；镜像行（`^jq_[0-9a-f]{32}$`）维持不跳。路由参数从此 = 登记表 uuid（裸 stem 旧 URL 若命中登记表则 301→uuid 版）。
- **StrategyEditor uuid 模式**：load 改 `GET /api/strategies/:id`；**404/加载失败=显式错误态（重试+返回），禁静默回落 DEFAULT_TEMPLATE**；命令条显引擎徽（rqalpha/jq，元数据驱动）；改名钮 `v-if=capabilities.can_rename`。
- **运行参数弹窗**：字段由 `param_schema` 渲染（零引擎字面量）；run 回执驱动跳转——`report_path` 即目标（job/batch 报告两链统一为 `/reports/:source/:id` 现路由）。取消钮 `v-if=cancellable`。
- **历史回测钮**：目标 = `capabilities.history_view`（T 波过渡态：workspace→/backtest/history；语料→/batch/strategies/:ref_id。**§5 增补落地后统一切换**为 `/backtest/history?strategy_id=<uuid>`——见 §5.4，勿改两次闪断）。
- **报告侧收尾**（P4）：RunReport 代码 tab（`RunReport.vue:363-379`）改走 `GET /api/strategies/<uuid>`；`report.js` 三 adapter 的 links 统一指编辑页。

## 3. 实施波次（六路并行：B 域文件不可再拆已合并，前端按文件簇拆）

| 路 | 足迹 | 内容 |
|---|---|---|
| T1 后端 | `strategies_engines.py`(新)、`strategies_api.py`、`runner.py`(compile worker) | 注册表 + P1/P3/P4 四端点 + 既有测试全绿（HOME=$(mktemp -d) pytest）|
| T2 测试先行 | `tests/test_strategies_unified_api.py`(新) | 按本规格契约写失败测试（含 409 透传、author='user' 版本链、engine 重判回写、镜像行拒绝编辑）|
| T3 列表统一 | `StrategiesIndex.vue`、`router/index.js` | goView 去分叉 + uuid 路由 + 旧 stem URL 重定向 + spec |
| T4 编辑器 | `StrategyEditor.vue`、`api/strategies.js` | uuid 模式全量（load/save/compile/run 走统一端点、错误态、能力驱动钮、参数表单、历史钮目标）|
| T5 报告代码 tab | `RunReport.vue` | 代码 tab 统一端点 + 回落显式化 + spec |
| T6 报告 links | `api/report.js` | 三 adapter links 指编辑页（uuid 可得时）+ spec |

依赖：T2 先于 T1 交卷（TDD）；T3–T6 按本契约可与 T1 并行（契约即上表）；**gunicorn(:54321) 重启须先请示用户**。

## 4. 验收清单

- [x] 列表任意非镜像行点「查看」→ 编辑器可用；jq 语料策略：编辑→保存（版本链 +1，author=user）→编译通过（无假依赖错）→运行→报告 全程不断链（API 级：T1 smoke + 契约测试 916 OK；浏览器走查归用户）
- [x] 镜像行不可编辑不可运行（列表折叠不变）——403 双钉 + 列表折叠 spec
- [x] 全库前端 grep `engine ===`/`'jq'` 字面量分支：编辑器/列表/报告内为零（T4 grep 验证，仅注释/'string' 守卫）
- [x] 批量在跑时语料策略点运行 → 409 语义清晰呈现（_BATCH_LOCK 真锁替身钉 + 前端服务端 message 优先）
- [x] `/api/backtest/*` 与 `/api/batch/*` 旧端点回归全绿；基线只增不减（877→916、285→325，红线审逐字 diff 证旧链零改动）
- [x] QMT 扩展位演练记档：≤2 文件（适配器类+register 一行，strategies_engines.py docstring 记档）

**T 波收口（75aaca9+f3d8965）延迟台账**：①裸 stem 旧 URL 301→uuid 未做（stem 链仍可用，不炸不收敛）；②param_schema `hint` 无渲染、`required` 未前置校验（后端 400 兜底）；③batch 降级回执 progress_path 仅 toast 未轮询消费；④sources `_resolve_batch` 非表缺错误 500 vs job/paper 降级 null 不对称（可辩护：batch payload 本就依赖该库）；⑤CommandBar 显示名不随统一改名换显（宿主 prop 越界，name 已同步至页面状态）；⑥capabilities 越界键（mode/author/strategy_id/ref_id/can_delete/compile）供给无消费，记档不删。**判例**：跨缝契约必须有按线上真实形状的端到端用例——双方各自 mock 想象形状=没测（C1 教训）。

---

## 5. 增补：统一运行史中心（2026-12-19 用户点名：策略详情 ↔ 历史回测 ↔ 报告 应为一体）

**Goal:** 编辑→跑→看该策略全部历史→钻进某次报告 成为一条不断链。消除历史分裂：原生 run 在 `/backtest/history`（jobs API）、语料 run 在 `/batch/strategies/:id`（batch_runs），同一策略两页分家。

### 5.0 数据底座事实（侦察 @d189ffa 锚点，动手前重验）

- runs_index 目录**两链共用落点**（batch/runner.py:159-161 + wrapper_gen.py:177-197），但 batch 条目 strategy_label=`jq_batch/<name>` 带斜杠，jobs API（`/api/backtest/strategies/<id>/jobs`，runner.py:1243-1349，`_STRATEGY_ID_PATTERN` 不含斜杠 runner.py:27）永不可达——**/backtest/history 现状看不到任何 batch 链 run（含工作台策略经批量启动的）**。
- 报告互操作已通：`/reports/job/<batch_job_id>` 可直接渲染（同 extractor、job_meta 带 source 键）；batch_runs.job_id 自 run 开始即写入（runner.py:457-464），空 job_id 前提不成立。
- **存量 bug（本波顺手修）**：报告库 `/api/reports`（aggregate.py:72-105）`_collect_job` 不排除 job_id ∈ batch_runs 的索引条目——同一物理 run 今天以 `batch:<run_id>` 与 `job:<job_id>` **双计两条**。
- 排序：必须 epoch 解析排序（runner.py:1330/1347 正面先例），禁抄 aggregate.py:98-99 裸字符串排序（反面先例）。
- 身份/名称：`strategies` 登记表为单点真源（registry.py:20-31）；name+engine 批量回填先例 `aggregate._fill_registry_names`（aggregate.py:307+）；batch 行 name 双源 JOIN 先例 `_RUN_NAME_SQL`（batch/service.py:34-41）。

### 5.1 后端：统一聚合端点（裁定=后端合并，非前端双拉）

`GET /api/backtest/runs?strategy_id=&status=&limit=&offset=`（新，`backtest_api.py` 纯增，或独立小模块）：

- 两源内存合并（一源文件 glob 一源 DB，SQL JOIN 本不存在；aggregate.py 三源同式先例）：jobs 索引扫描（复用 list_strategy_jobs 内部，**排除 job_id ∈ batch_runs 全集**——去重头号命题，弃文件侧取 DB 侧）∪ batch_runs 双源 JOIN 行。
- `strategy_id` 参数**双形**：登记表 uuid 或 stem（registry 反查归一，改名别名经 list_strategy_aliases 一并匹配）。
- 排序=epoch 降序 + id tie-break；offset+limit 分页（单人量级，键集分页留注不 implement）。
- 行契约：`{source:'job'|'batch', id, job_id, strategy_id, strategy_uuid, name, engine, status(归一), created_at(epoch), run_seconds, metrics 摘要, report_path}`；report_path 按 source 拼 `/reports/job|batch/:id`。
- `anchor=<source:id>` 模式：回该 run 同策略时间线的 `{prev, next}`（报告页切换钮数据面）。
- 状态归一词表：`queued|running|success|failed|cancelled|no_trade`（FINISHED→success、QUEUED→queued、batch success 不细分 no_trade——文件侧无此粒度，诚实降级）。
- QMT 记档：统一端点按 **store** 聚合非按 engine——新引擎若产生新 store 加一路 collector（≤1 文件），既有 adapter 零改动。

### 5.2 前端：BacktestHistory 双模态（页面重立，消费统一端点）

- **档案模式**（无 `?strategy_id`）：全库统一时间线（**首次可见 batch 链全部 run**——修复盲区），source 徽（工作台/批量）、status 归一徽、策略名+引擎列（登记表回填）。
- **策略上下文模式**（`?strategy_id=`）：策略上下文条（名称+引擎徽+「回编辑」→/strategies/<uuid>/edit+「退出上下文」）；列表/汇总带限定该策略。旧「选批量策略→清空列表引导去批量页」短路（BacktestHistory.vue:793-795/1323-1331 区段）**删除**——统一后无此分叉。
- 行点击=右栏详情（W1-7 形态保留）；success 行→报告直达；`?job_id=` 定位语义保留。
- 前端从此只调统一端点（旧 per-strategy jobs 拉取+别名 200×500 全量循环退役为本页数据路径；旧端点本身不动）。

### 5.3 报告页：同策略运行切换 + 上下文归位

- UnifiedReport `.doc-mast .tool-row`（UnifiedReport.vue:13-23）加 ‹ › 邻居钮（数据=§5.1 anchor 模式）；`watch:$route`+reqSeq 现成（:76-86），push 换 id 即自动重载，零组件改造。
- masthead 加策略名+引擎徽，点击→编辑页（uuid 可得；T6 strategy_uuid 键已在）。

### 5.4 收编与切换

- 两适配器 `capabilities.history_view` 统一切 `/backtest/history?strategy_id=<uuid>`（与 H2 同波落地防闪断）；镜像行→`/batch/strategies/<ref_id>`（其 run 属语料身份）。
- StrategyBatchDetail：history 块（:94-160 表格）退役为「查看完整运行史」链接→上下文模式；源代码只读区保留至大爆炸验收。
- 报告库双计修复（aggregate `_collect_job` 排除 job_id ∈ batch_runs）随 H1 落地，共用去重 helper。

### 5.5 实施波次（H 波，T 波合提交后发；每池并发 ≤4）

| 路 | 足迹 | 内容 |
|---|---|---|
| H1 后端 | `backtest_api.py`(或 runs 新模块)、`report/aggregate.py`(去重)、tests | 统一端点+anchor 邻居+报告库双计修复（测试先行）|
| H2 历史中心 | `BacktestHistory.vue`、api 层新增 runs 调用 | 双模态重立 + spec |
| H3 报告切换 | `UnifiedReport.vue`、api 层 | ‹›钮+masthead 上下文 + spec |
| H4 收编 | `strategies_engines.py`(history_view 两行)、`StrategyBatchDetail.vue`、`StrategyEditor.vue`(goHistory 带 uuid) | 切换+history 块退役链接 + spec |

依赖：H1 先行钉行契约（H2/H3 按契约可与 H1 尾段并行）；H4 的 history_view 切换与 H2 同波提交。

### 5.6 验收增量

- [x] 语料策略「历史回测」钮 → 上下文模式列表含其全部 batch run，点 success 行直达报告，‹› 在同策略时间线内切换（三审②实调铁证修 HIGH-F1：邻居必传 strategy_id，无 uuid 不渲染钮；anchor_found 区分真边界/已归档）
- [x] 工作台策略经批量页启动的 run 出现在其运行史（去重键 job_id 弃文件侧取 DB 侧，实调证实）
- [x] 档案模式全库时间线含两源且同一 run 只有一条；报告库列表同步无双计（aggregate 双计存量 bug 随 H1 修，红→绿回归钉）
- [x] 任意路径：编辑→跑→历史→报告→回编辑 闭环无死链（API/测试级闭环；浏览器走查归用户，8082+gunicorn 重启后）

**H 波收口（c75eba1+bb6a235）三战果+台账**：三审=①红线 PASS/②契约 NEEDS_FIX(1 HIGH 实调抓获：邻居钮漏传 scope=「同策略」三处承诺落空，判例②「mock 形状必须与真端点对质」)/③UX PASS。新增延迟台账：a) 孤儿三连 `BatchRunTimeline.vue`+`batch-run-timeline.spec.js`+`api/batch.js getStrategyRuns`（H4 退役后全 src 零消费，大爆炸删）；b) `BacktestStrategyEditor` legacy 页仍活（deleteJob 经 strategyDeletion 级联消费），大爆炸裁决；c) batch 行 job_id=null 详情空卡非未就绪提示（脏库可达，留注）；d) `.filter-select:focus{outline:none}` 压焦点环系全仓家规（:focus:not(:focus-visible) 统一修法留打磨批）；e) spec vm.* 深断言两处记档不返工；f) 报告页 anchor 模式后端返全量 runs，前端仅取 prev/next——量级大时可加 near=1 裁剪（留优化）。

### 5.7 运行档案指标层重设计（2026-12-19 用户点名三问：收起后塌成手机版 / 框框不好看 / 性能分析都是什么）

**契约事实（真机实测非推断）**：`GET /api/backtest/jobs/:id/result` 的 summary = **64 键 / 50 个数值键**，余为串与数组（`start_date`、`benchmark`、`run_type`、`strategy_file`、形如 `STOCK:1e6,FUTURE:1e6` 的 `starting_cash` 串、`max_drawdown_duration` 四元数组）。数值键里 17 项带 `weekly_` 前缀、3 项带 `monthly_` 前缀；`profit_loss_rate`＝盈亏比、`benchmark_total_returns`＝累计基准收益、`STOCK`/`FUTURE`＝初始资金按市场拆分。单位契约同 `src/lib/returnUnits.js` 头注：**job/batch 皆分数**（实测 11 个 job summary + 30 条 batch 行 metrics 无例外），已 ×100 的 paper 源不进本页。

**裁定与正典**：

- 布局：`.content-grid.runs-collapsed` 收为单列——收起后不得留任何栅格列（原 44px 细轨被 `align-items:stretch` 拉成贯通整页的空白竖条 + 竖排文字，即「塌成手机版」真因）；折叠态＝整幅横带且继续报运行条数。
- 排印：`.metric-chip`／`.metric-chip-key`／`.metric-chip-value`／`.summary-card`／`.summary-grid`／`.summary-key`／`.summary-value`／`.performance-card`／`.performance-grid` **整族退役**。正典＝概览头版最多两大字（`--fs-title`）定主次 + 分组表「mono 短标签左／`tabular-nums` 值右／行 hairline 走行」+ 组标题 `2px solid var(--rule)`（与全站报头同谱）。方卡把每个数封成孤岛：既不能纵向对齐比较，也没有主次。
- 分组：`METRIC_GROUP_DEFS` 按审阅顺序出组（收益表现→风险→单位风险收益→相对基准→交易特征→周期口径→账户与资金→其他）；`frequency`／`account`／`other` 标 `secondary:true`＝**默认折叠、计数常驻**（50 项平铺＝没有重点）；词表外键按 `classifySummaryMetricGroup` 键形归组（周期看前缀、账户看键集），两条都不中才落「其他」。
- 口径单一来源：概览 `summaryCards` 的 label/percent/group/signed/money/digits 全取 `PERFORMANCE_METRIC_DEFS`，`SUMMARY_OVERVIEW_DEFS` 只声明「谁出场 + 谁当头版」（原两处各写一份，alpha 曾概览显 0.0123、性能 tab 显 1.23%）。
- 准入：summary 键的准入判据＝**值的可显示数值性**（`toNumberOrNull`），不是「标签能否翻成中文」——旧判据静默丢项且「共 N 项」跟着少报；非数值键与 NaN 一律不占位、不出 N/A 行。
- 量纲：百分换算一律经全站正典 `returnToPctPoints`，删本页按值猜量纲的 `abs(n)<=2` 试探（全站最后一处，`rg` 已 0 命中）；排印与着色共用 `toDisplayedNumber`+`displayEpsilon`，保证「显示的数」与「染的色」同号——显示成 0 的数不染色，`-0.00%` 归一为 `0.00%`。比率族（夏普／索提诺／卡玛／信息比率／超额夏普）一律不着色，避免「没颜色」被误读成「没跑赢」。
- 精度分流：`money:true` 走千分位两位小数（期末总资产／现金／份额／初始资金）；`digits:4` 固定位不去尾零（单位净值 1.0310——尾零是精度承诺）；其余比率去尾零。盈亏比与回撤持续天数须显式声明 percent：走启发式会被 `_rate`／`drawdown` 误判成 158.91% 与 28.00%。

**验收**：388 绿（新增 5 条：概览分层与口径同源、不静默丢数、真契约灌键归组与折叠、百分恒 ×100、着色与显示值同号）；eslint `src tests` 0 错；产物核对 `js/route-backtest-legacy.js` 含新码且旧试探消失；真机 job `4ca85b04` 的 50 个数值键全部有名有组、零 `指标（raw_key）` 泄漏。

**台账**：a) 折叠展开态跨运行记忆——判为符合用户意图，不改（裁定留档）；b) 已闭：次要组折叠钮补 `aria-controls` 指向展开区 `id`（`.metric-group-body`），箭头 `aria-hidden`、状态仍由 `aria-expanded` 承载，用例钉「钮不得指空」；c) 已闭：`api/report.js hero.eyebrow` 死字段删（三 adapter + 契约注释 + `UnifiedReport.spec.js` 五处 fixture）——裁定**不消费**：其内容与档案头「来源徽 + Report · 回测报告」争信息，消费即违「去重优先」；d) 提交身份冲突留档：本 worktree git 身份 `bloom8262`（分支全部历史同此），`AGENTS.md` 钉 `halo26812 / halo26812@yeah.net`——本波按 `AGENTS.md` 落笔，若要并史：`git commit --amend --author="bloom8262 <bloom8262@users.noreply.github.com>" --no-edit`。

### 5.8 运行档案观感收口（2026-12-19 · 首次真机截图自查抓获四项）

**方法升级**：全站首次拿到真渲染证据链——全局 `playwright@1.59.1` + 本机 Edge（Chromium 159），
`chromium.launch({ executablePath })` 免下载浏览器；量 `getBoundingClientRect()`、注入样式预验修法、
`page.screenshot()` 出图后目检。此前「无 playwright 不能截图」的结论作废（已订正交接台账）。
截图把四条只有眼睛能看见的缺陷抓了出来，全部非推断：

- **状态汇总带的「框框」**（用户点名「框框里面的都不好看」）：`JobStatusBand` 原语法＝1px hairline 沟槽栅格
  （`border` + `radius` + `gap:1px` 透底），六个计数被六条沟槽封成六个格子，与全站 KPI 头版带
  （UnifiedReport 同源：纯留白分栏、无盒无沟槽）语法冲突。改留白分栏；**六格六个 `--fs-title` 大字**
  同时降档为 `--fs-lead`（六个重点＝没有重点，且与页题抢层级，正是「看不出重点」的根因之一）；
  新增 `is-zero` 降静钩子——零值走 ink-3 400，只有真有事发生的状态承重（`success 10` 自动浮为视觉主角）；
  失败格激活态由 `inset` 环改下沿 2px 实线（环即框，与去框裁定冲突）。
- **同一组四指标连着出现两次**：档案区行级摘要条（`detail-metrics-strip`）与「收益概览」头版同源。
  摘要条出场条件收口为 `rowMetricChips.length && !resultPanelVisible`（新 computed 与模板 v-if 链逐条件同源）——
  结果面板在场即让位；未就绪/加载/出错时仍在（此时它是唯一指标信号）。沿本文件既有判例「同值禁两处重复」。
- **「复制」被窄列压成竖排两行**（复/制）：`.row-action` 补 `white-space: nowrap; flex: none`——钮不参与压缩，
  先占位再由 mono id 承担截断。
- **「总收益」列每格重复列名且被截断**：该列按 `total_return` 排序、表头已名「总收益」，单元格却把四项指标
  全塞进 15% 列宽 → `总收益 3.10% · 年…` 既冗余又读不全。改为**排序列只摆它所排的那个值**（mono +
  `tabular-nums`，正负走 tone），四项全文留单元格 `:title` + 详情分组，信息零丢失。判例：
  **可排序列的单元格语义＝该列排序键本身**。

**验收**：445 绿 / 47 文件（新增 `is-zero` 与「未就绪时摘要条在场」「概览 pane 内指标不重复」三例）、
eslint 0 错、零裸 hex；截图复核确认收起/展开两态版心恒 1568、状态带去框、档案区无重复指标。
用例侧一并订正：原用例钉的正是那处重复（`detail-metrics-strip` 在结果面板在场时必须缺席）。
