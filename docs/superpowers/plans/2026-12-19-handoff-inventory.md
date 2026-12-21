# 交接台账 · Meridian 重写工程剩余任务盘点（2026-12-19）

来源：接管前序会话（Claude Code）留下的计划文档与波次记档，逐条对账代码与真后端后重排。
本文件是「还剩什么没做」的唯一权威清单；实现细节以各波次规格书为准（本目录同级文件）。

## 1. 交付面现状（对账过，非记述）

- 工作树：`/Users/halo/workspace/meridian-redesign-wt`（`legacy-app` 的 linked worktree），分支 `feat/meridian-redesign`。
- 与 `main`：分支领先 138 笔，main 另有 3 笔（全是 PR#1/#2 合并壳，**内容早已在分支内，零文件差**）→ 合并无语义冲突。
- 远端 `origin/feat/meridian-redesign` 停在 `1ffb814`；`ce88e3c`（指标层重设计）与 W2 收口批**只落本地，未 push**。是否 push/开 PR/merge 由用户裁决，本工程一律不自动做。
- 前端 dev server：常驻会话 `http://127.0.0.1:8082/`（hash 路由必须带 `/#/`）；后端 `http://127.0.0.1:54321`。
- 门禁：`cd frontend && npx --no-install vitest run`（W2 收口后基线 **440 绿 / 46 文件**）、`npx --no-install eslint --no-fix src tests`（0 错）。
- **视觉可自查（此前判断已推翻）**：`npm ls -g` 里有全局 `playwright@1.59.1`，本机有 Edge（Chromium 159）。无需下载浏览器，直接 `chromium.launch({ executablePath: '/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge', headless: true })` 即可真渲染：量 `getBoundingClientRect()`、注入样式验证修法、`page.screenshot()` 出图后用 `view_image` 目检。脚本放仓库外（`/tmp/measure/`），勿污染 `package.json`。
  - 哨兵组合：`hScroll = documentElement.scrollWidth - clientWidth`（横向溢出）、`scrollbarW = innerWidth - clientWidth`（滚动条占宽）、逐路由页根宽对比、`page.on('pageerror')`。
  - 坑：`waitUntil:'networkidle'` 在带 AUTO·3s 轮询的页面永不 settle（每次白等 30s）——用 `domcontentloaded` + 显式 `waitForSelector` + 固定 `waitForTimeout`。`node x.js | tail` 会缓冲全部输出到进程结束，长任务别接 tail。

## 2. 未完成清单（按优先级）

### P0 · W2 数据板块六页整页重写 ✅ 已完成（2026-12-19 收口，见 w2-marketdata-brief §4）
状态：已收口——440 绿／eslint 0 错／API 与方法体逐字未动。规格与实测契约：`docs/superpowers/plans/2026-12-19-meridian-w2-marketdata-brief.md`。
- W2-A `MarketData/Layout.vue` + `Overview.vue`（数据可用性墙：品种覆盖表 + 文件清单排序/过滤 + freshness 龄期徽）
- W2-B `MarketData/Logs.vue` + `Config.vue`（日志控制台：级别 chips + 关键字分段高亮 + 相对龄期；cron 人类读 + dirty 标记）
- W2-C `MarketData/Packages.vue` + `EtfNav.vue`（包浏览器：前缀分组 + 即时检索 + 密度切换；净值完整率条 + YYYYMMDD 归一）
- W2-D `MarketData/Vnpy.vue`（管道健康页：stats 全 0＝空态即首屏 + 交易所分布表；canvas 图表主题联动三函数为红线）

### P0.5 · 版心宽度全站缺陷 ✅ 已修（2026-12-19 真机实测抓获）

**症状**：`/backtest/history` 点「收起」整页变窄、点「展开」变宽；`/reports/job` 宽窄不定。
**实测**（Edge 无头 · 1600x1000 · `scrollbarW=0` 已排除滚动条抖动）：历史页展开页根 1568px，收起后 **576px 且居中**，再展开回 1568；报告页三次加载测得 729 / 1568 两种宽。
**根因**：页面根普遍 `max-width: var(--page-max); margin: 0 auto`，而宿主 `App.vue .app-main`（及 MarketData `Layout.vue .page-body`）是 `display:flex; flex-direction:column`。**cross 轴上的 auto 外边距会让 flex item 放弃 `align-items: stretch`，退化成按 `max-content` 取宽**——于是版心宽度由「此刻加载进来的内容有多宽」决定：收起时间线＝980px 定宽表格撤场→内容固有宽只剩 576；报告页随异步数据先后到齐而跳。波及 18 个页面根（`rg -c 'max-width: var\(--page-max\)'`）。
**修法**：宿主容器显式撑满直接子项（`width: 100%; min-width: 0`），封顶权仍归页面根自己的 `--page-max`。两处收口：`src/App.vue` `.app-main > *`、`src/pages/MarketData/Layout.vue` `.page-body > *`（后者是深一层的同型缺陷，只在宽屏暴露：2560 视口下运行日志内层版心原本仅 734px）。
**验证**：16 条路由 × {1600, 2560} 全量——1600 档根宽齐一 1568 / 零横向溢出 / 零 JS 错；2560 档带 `--page-max` 的 10 页齐一 1600 居中；历史页 展开/收起/再展开 恒 1568；报告页三次恒 1568。防回归守卫 `frontend/tests/unit/layoutWidthGuard.spec.js`（jsdom 无排版引擎，量不了宽，只钉修法在位与「版心禁用内容驱动宽度」）。

### P1 · W3 长尾六项（4 项已完成，2 项待做）
✅ 已完成（2026-12-19 收口，详见 w3-brief §4）：
- `ResearchNotebook`：列表栏标题/描述检索 + status/session 徽 + 龄期徽；**标签体系判砍**
  （实测 `tags` 恒为空数组，无数据支撑 → 诚实显示「暂无标签」+ 来源说明，禁造假）。
- `AgentTasks`：状态汇总带（可点击过滤）+ 表头本地排序 + 阶段/usage 详情 + 耗时进位可读化；
  **复用 `workbench/ConsolePanel` 判否**（其 props 面向单次回测输出流，与本页事件时间线+阶段
  双栏不同形，强行复用要改其 props 契约，违红线1/2）。
- `StrategiesIndex` 增强批：目录分组 + engine/source/classification facet chips + 检索分段高亮
  （span 分段，无 v-html）+ reasons 内联展开 + 「窗口 100 / 全库 711」口径诚实。
- `/setup/init` 向导步条（三态步进；`bundle-status` 实测可 25s 不返，慢/挂时显示
  「等待响应 / 状态未知」，无假进行中、无提前就绪）。
- `VibeResearch`：**「会话侧栏」判砍**（data 仅 `vibeBase/draftBase/frameKey`，无会话数据）；
  改做生效状态条（地址/来源/载入态）+ 草稿未应用提示 + 载入态诚实化。

✅ 已完成（2026-12-19 W4 收口，详见 w3 同级文档 `2026-12-19-meridian-w4-brief.md` §6）：
- 报告页增强：新增 `src/lib/exportCsv.js`（零依赖纯前端，RFC4180 + BOM + 注入防护）与
  `RunReport` 导出条（净值序列 / 成交明细 / 持仓 / 完整指标，计数即真值、零值禁用且
  title 自证原因；成交**导出全量**而屏显台账只有最近 100 笔，差异写在 title 上）；
  新增 `src/theme/print.css`（`@media print` 内重赋令牌实现整体浅底深字，屏显零影响）
  + 报告页打印钮。页内锚点导航**判砍**（tab 已承担分段导航，再加＝重复信息）。
- **`StrategiesIndex` 双击进编辑改判为「已完成」**：HEAD 单击行即 `goView` → 跳
  `strategy-edit`。真缺口是镜像行点击静默无反馈，已改为走既有 toast 给解释。
- 门禁 513 例 / 55 文件全绿，eslint 0 错；Qwen3.8 审核 PASS（0 BLOCKER / 0 IMPORTANT）。

### P2 · 大爆炸验收窗口（需用户在场，不可自动执行）
- 用户逐波走查（W1 → W2 → W3），走查单：`2026-12-18-meridian-bigbang-acceptance.md`。
- `scripts/migrate-to-meridian.sh` 执行（幂等 / `--dry-run` / 逐表行数校验；旧库旧目录留观察期）——**执行窗口＝验收通过后用户点头**。
  两条执行期事实（2026-12-20 核实）：① 本机开发 shell 无 `docker`/`docker-compose`（colima/orbstack 亦无），
  脚本经 `docker compose exec mariadb` 连接，本地 SQLite 环境跑不了也不该跑；
  ② ~~`--dry-run` 是自证式永真~~ **已于 2026-12-20 W13 收口为真只读校验**
  （读写分通道 + 只读通道拒写 + 预检真值判定 + compose 缺失先 FAIL；
  `backtest/tests/test_migrate_to_meridian_script.py` 7 例用假 `docker` shim 钉住，见
  `2026-12-20-meridian-w13-brief.md` §1）。剩余窗口只剩「真容器上实际执行」。
- legacy 路由删除裁决：`/backtest/strategy-editor`。**耦合方向已核实并钉契约**
  （2026-12-20 W10）：`src/utils/strategyDeletion.js` 只被 legacy 编辑页 import，
  即「删除策略时一并清理历史运行」这条能力目前**只有 legacy 入口**；统一侧
  `DELETE /api/strategies/<uuid>` 只摘登记表 + 工作台文件/meta，**不级联历史运行**。
  契约现由 `frontend/tests/unit/strategy-deletion.spec.js` 12 例钉住（别名展开、
  limit 200 翻页 / 10 个一批、列表 404 视为无历史、单任务 404 幂等、405/501 可读报错、
  409 重清一次重试、500 轮触顶报错、三种响应形状归一、ID 为空零请求），
  并做过变异检验（撤掉去重即变红）。删除该路由前二选一：
  ① **已完成（2026-12-20 W13）**：统一删除确认框加「同时清理历史运行产物」显式选项
  （默认 OFF，勾选才清；用 `ref_id` 而非登记表 uuid；先清后删；清理失败则该行不删），
  util 抽出 `purgeStrategyRuns` 复用同一套清理逻辑，`strategy-deletion.spec.js` 12 例仍绿，
  新增 `strategy-delete-purge-option.spec.js` 7 例——见 `2026-12-20-meridian-w13-brief.md` §2；
  ② 后端 `DELETE /api/strategies/<uuid>` 承担级联（唯一事实源，需后端 + 测试）：有了 ① 后
  不再是删路由的前置，但若要「删除只有一条实现路径」可另开一批。
  破坏性范围扩张必须每次显式表态：选项默认不勾、无 ref_id 的行不提供该选项。
- 分支合并/push/PR：等用户裁决。

### P3 · 已记档的延迟项（非阻塞，按批打磨）
- T 波：⑥capabilities 越界键（mode/author/strategy_id/ref_id/can_delete/compile）供给无消费，旧裁定只记档不删。
- H 波：a) 孤儿三连（2026-12-19 W9 已清）；b) legacy 编辑页仍活（见 P2）；e) spec `vm.*` 深断言两处记档不返工。
- §5.7 指标层：a) 折叠展开态跨运行记忆——裁定符合意图，不改；d) 提交身份冲突——用户已把 `AGENTS.md` 改为 `halo26812 / halo26812@yeah.net`，`ce88e3c` 按此落笔，与分支旧历史 `bloom8262` 不同源（如需并史：`git commit --amend --author=...`）。
- 子系统扩展位：QMT（迅投 miniQMT / xtquant）整合＝写 `EngineAdapter` + 注册一行，禁改主流程（规格 §QMT 预留，未开工）。
- 响应式：视口 < ~1560px 时 8 列定宽表格内横滚（已 `overflow-x` 降级）；`.detail-nav-item` 6px/10px 内边距系光学微调。
- 冷启动空白窗口：首航等待期 `<router-view>` 无路由可渲染 → 整页空白。W10 只消掉「迟到回写
  拽页」，等待本身仍在（后端修好实践毫秒级；后端整体不可达最坏 axios 5s）。候选修法两条
  （守卫更短决策预算 / 守卫不阻塞改异步 replace 到 `/setup/init`）各有代价，见 W10 brief §4。
- 混合态诚实性：bundle 目录未就绪但 `bundle_status.json` 写着 `ready` 时端点仍报 `ready`
  （状态文件被无条件信任）。W10 实测捕获，未动。
- 既有测试隔离缺陷：`test_jq_wizard_helpers.test_order_style_equal_split_fallback` 走真实数据层
  并发起外网连接且无超时保护，出口被黑洞时整个 `unittest discover` 卡死。**非本分支引入**
  （纯净 HEAD 新建 worktree 同一用例同样卡，`lsof` 见 `SYN_SENT`）。修法要在数据层加超时/离线
  开关，改运行期行为，等用户裁决。**与验收单「`HOME=$(mktemp -d)` 强制」互斥**：
  临时 HOME 无本地 bundle，该用例必然外连；本机以真实 HOME 跑通且事后核实家目录未被改动。

✅ 已清（2026-12-19 W5 打磨批，详见 `2026-12-19-meridian-w5-brief.md` §5）：
- H 波 d 焦点环：22 处 `outline: none` 全部改为 `:focus:not(:focus-visible)` 或注明替代指示，
  新增全仓守门 `tests/unit/focusRing.spec.js`（含「造违例必须变红」自证）；
  Edge 真机键盘 Tab 走焦 **69/69 落点均有可见指示**。
- `.mono` 字体令牌化：`tokens.css` 新增 `--font-mono`，全仓 136 处裸 `monospace` 归零。
- 报告页策略名重复：`showsStrategyName` 条件去重（三源 `strategyCtx.name` 皆派生自
  `hero.title`，同名即重复；paper 写的是账户名且已是页 h2，故不给例外），
  连带改了那条钉住重复形态的既有断言；失败态「不挂死链」纪律原样全绿。

✅ 已完成（2026-12-19 W9 P3 残留收口，规格与记档见 `2026-12-19-meridian-w9-brief.md`）：
- T 波 ①：裸 stem 编辑器 URL 命中统一登记表时 replace 到登记表 uuid；未命中继续旧 stem 链，
  避免把兼容入口打成 404。
- T 波 ④：`sources._resolve_batch` 缺 `batch_runs` 表收敛为 `LookupError`，报告 REST 层给 404，
  不再让旧库缺表泄漏裸 500；非缺表真实 DB 错误仍上抛。
- T 波 ⑤：命令条新增 `displayName`，统一改名后显示名随宿主状态即时更新，uuid 模式不再只显 uuid。
- H 波 f：anchor 模式新增 `near=1` 窗口裁剪，报告页邻居请求只拉 prev/next 附近行；
  不传 `near` 保持旧全量时间线兼容。
- 孤儿三连：删除 `BatchRunTimeline.vue`、`batch-run-timeline.spec.js`、`api/batch.js getStrategyRuns`，
  批量详情页测试同步退役该 API。
- 门禁：前端 **535 例 / 56 文件全绿**、lint 0 错；后端 **949 tests OK**（skipped=4）。

✅ 已完成（2026-12-19 W8 P3 批量跟踪条，规格与收口见 `2026-12-19-meridian-w8-brief.md`）：
- T 波 ③：统一编辑器在 batch 降级回执出现 `progress_path` 后开始跟踪全站批量队列；
  3s 轮询既有 `getProgress()`，首包即时，结束/不可查/手动停/20 分钟上限均显式收口；
  进度条只随实时运行态出现，「· 本策略」仅 `current_strategy_id` 与提交 id 相等才附。
- 协调者复核后又收掉两处噪音：跟踪条从三段纵堆压成一条（162px → 114px），
  并摘掉与命令条重复的「历史回测」按钮，只留「停止跟踪」。
- 门禁基线推进到 **540 例 / 57 文件全绿**，`npm run lint` 0 错；
  真机 24 项 PASS，覆盖轮询推进、停跑转已结束、端点不可用、手动停止与正常 job 链回归，零真实回测。

✅ 已完成（2026-12-19 W7 P3 零星打磨批，规格与收口见 `2026-12-19-meridian-w7-brief.md`）：
- H 波 c：`BacktestHistory` 详情面板补「终态但 job_id 为空」诚实态（另起 testid，不串「结果未就绪」文案），
  空卡消失；`resultPanelVisible` 同步收口，行级指标摘要条不再让位给空卡。
- T 波 ②：统一运行参数弹窗不再丢后端契约——`hint` 原样渲染（jq 三框不再靠猜）、
  `required` 带 `*` + `aria-required` 并**前置拦截**（rqalpha 空日期不再白跑一次 400）；
  必填校验排在 number 空值 `continue` 之前，零引擎字面量。
- 文案：`MarketData/Vnpy.vue` 空态英文 kicker「No data」→ 经审核者指出「4 行内三遍未导入」，
  改判为摘掉 kicker，并钉测试防空态长回同义小标。
- 门禁基线推进到 **532 例 / 57 文件全绿**，`npm run lint` 0 错；审核者 PASS-WITH-FIXES（0 BLOCKER）；
  真机 24 项 PASS，含「留空提交 `/run` POST 数 = 0」与「拦响应注入脏行（先断注入生效）」。

✅ 已完成（2026-12-19 W6 补批，详见 `2026-12-19-meridian-w5-brief.md` §6）：
- 打印态语义色「保色相加深」：`print.css` 原来只重赋 surface/ink 族，**语义色一支没动**，
  夜主题浅调语义色落白纸只剩对比度 1.6~2.7，红涨绿跌在打印件里看不见；现 day/night
  统一收敛到 midnightblue/firebrick/darkgreen/saddlebrown/sienna，打印结果与屏显主题无关。
- 反色材料徽标（模拟实盘徽、已完成阶段圆点）打印态变实心黑块 → 改描边空心，
  靠**特异性**取胜而非提升优先级；`series-1..4` 系 canvas 绘制，打印期追不进位图，记档不可达。
- `AgentTasks` 页头 kicker 与本页 h2 逐字同 → 归位「Research · 研究」（全库 9 处 eyebrow
  恰好两段的家规），并新增 `tests/unit/eyebrow.spec.js` 守门（判定域只含 `doc-mast`）。
  `/agent` 同名可见元素 3 → 2，余下是侧栏导航项，属导航呈现不再压。
- 门禁基线推进到 **526 例 / 57 文件全绿**，`npm run lint` 0 错。

✅ 已完成（2026-12-20 W10 首航守卫迟到回写 + bundle-status 远程探测挂起，规格与实测见 `2026-12-20-meridian-w10-brief.md`）：
- P2 页面冒烟唯一红项（`#/research` 掉回 `#/`）结案：**与 research 页无关**。真凶是首航被
  初始化守卫挂住期间 router 尚未监听（vue-router 4 在 `markAsReady()` 内才 `setupListeners`），
  用户换页整批丢失且不置 `pendingLocation` → 「被取代即取消」失效 → 守卫 5s 后迟到返回
  仍把地址栏写回 `/`。落在哪一页只取决于超时时钟撞上哪一步。
- 修法①：`createInitGuard` 注入 `getCurrentLocation`（router 传 `router.options.history.location`），
  等待结束后按 `live===to` / `live===入口位置` 两态放行，其余作废本次导航；fail-open 分支同判。
  未注入位置源时行为与旧实现逐字一致。
- 修法②：`GET /api/system/bundle-status` 就绪态不再解析 `total_bytes`（进度条恒 100），
  未就绪时远程 HEAD 探测下沉守护线程 + 同进程单飞；失败缓存 TTL 由 10 分钟改 60 秒。
  旧实现在离线/NAS 下会串行探 12 个 URL 且 `urlopen(timeout=5)` 管不住连接：
  实测 curl 30s 未返、独立复现脚本 14 分钟未结束被人工中止；下载期 1s 轮询会成批占死 worker。
- 红/绿自证 + 冒烟：把 `bundle-status` 挂住 20s 连续换页——摘掉注入 `FAIL 停在 #/`、
  装回注入 `ALL PASS`；整页冒烟 8/8 全绿（首屏 12~150ms，稳定期零回拽，零 JS 错）。
- 门禁推进：前端 **542 例 / 56 文件全绿**、`npm run lint` 0 错；后端 **955 例绿 / 1 例环境阻塞**
  （= 基线 949 + 新增 7；阻塞项见下方 P3）。新增 `backtest/tests/test_system_bundle_status.py` 7 例。
- 同批续做（P2 legacy 解耦）：为 `deleteStrategyCascade` 补 `strategy-deletion.spec.js` 12 例
  并做变异检验，把「只有 legacy 入口才有历史运行级联清理」这一缺口钉成可迁移规格；
  门禁推进到 **554 例 / 57 文件全绿**、lint 0 错。

✅ 已完成（2026-12-20 W12 页头正典收口，规格与实测见 `2026-12-20-meridian-w12-mast-canon-brief.md`）：
- 用户实报 `/#/batch`、`/#/market-data/overview`「跟别页不一样」结案：**不是单页写坏**，是全站
  从来没有页头正典——`global.css` 里 mast 规则 0 条，四套方言（`sec-`/`doc-`/`cmd-`/`archive-mast`）
  同值不同名，`cmd-mast` 抄歪一处 `align-items:center + padding:10px` 就让 `/batch` 矮一截；
  数据板块壳又自写 `h2` + 图标页签条，与报头 `.mast-sub` 并存 → 同页两个 h2、两套页签条。
- 第二层根因是收编页头后复测才浮出的：**水平缩进各页自加了一遍**（`.batch-page`/`.batch-detail-page`/
  `.paper-detail-page` 16px、`.agent-page` 22px、板块壳 `.page-body` 16px），`.app-main` 已给 16px，
  于是同一条 2px 分割线在别页起于 17px、在 `/batch` 起于 33px、在 `/agent` 起于 38px。
- 正典落 `theme/global.css`：`.page-mast`（六项唯一事实源）+ `.page-subnav`（板块次级页签条同谱）+
  「水平缩进只此 `.app-main` 一处」成文；18 个 `.vue` 交还六项、板块壳双页头与二次缩进清剿。
- 新增守卫 `tests/unit/pageMast.spec.js`（R1~R6 + 2 例造违例自证），路由页登记表自动扩判定域；
  显式豁免只登记概览头版 `.fp-mast` 与 `/setup/init` 两条并附理由。
- 决策记档：数据板块 6 页签**不**并入 `navSections.SUB_SECTIONS`（反转 W2-A 裁决 + 丢图标 + 连改 4 spec），
  改由壳层页签条借用 `.page-subnav` 骨架。
- 门禁推进：前端 **566 例 / 58 文件全绿**、lint 0 错；后端零改动。

✅ 已完成（2026-12-20 W13 迁移脚本真只读校验 + 统一删除历史级联选项，规格见 `2026-12-20-meridian-w13-brief.md`）：
- `scripts/migrate-to-meridian.sh --dry-run` 不再是「打印计划却长得像校验」：读写分通道
  （`query_sql` 只读真打库 / `exec_sql` DRY 只打印 `PLAN(未执行)`），只读通道两道拒写闸
  （首动词白名单 + 拒多语句），预检/表数/行数为真值，compose 二进制缺失先 FAIL，
  未知参数 exit 2，收尾文案分叉。新增 `backtest/tests/test_migrate_to_meridian_script.py` 7 例
  （假 `docker` shim + argv 日志：dry-run 只准出现 SELECT/SHOW 且 HOME 零搬运；
  「源库不存在必须 FAIL」即对旧永真实现的变异检验；执行态须见建库授权 + restore + 库名改写）。
- 统一删除确认框（`StrategiesIndex`）加「同时清理历史运行产物」**默认 OFF** 显式选项：
  勾选才 `purgeStrategyRuns(row.ref_id)` → 再 `deleteStrategy(row.uuid)`；清理失败该行不删（不留半态）；
  行缺 `ref_id` 不提供选项；勾选态开框/关框/跑完三处复位；成功文案并入清理数（零值说「无可清理」）。
  新增 `tests/unit/strategy-delete-purge-option.spec.js` 7 例（含「先清后删」调用序断言）。
- 复报追加（同批）：报告详情页 `/#/reports/:source/:id` 也收进正典——页内内容页签条曾是
  **第三形态**（灰底带 + 非 mono 标签 + 1px hairline），页内缩进 30px 比全站多一整档；
  现改挂 `.page-subnav` + 新标签正典 `.subnav-tab`（mono + 2px 活跃下划），`.page-subnav`
  的 `justify-content` 转 `flex-start`（两端分置归 `.page-mast`），缩进 30px → `--sp-3`；
  守卫加 **R7**（页签条不得自带底色带/抢回骨架）+ 1 例自检。见 W13 brief §3。
- 门禁：前端 **575 例 / 59 文件全绿**、lint 0 错；后端 **962 例绿 / 1 例环境阻塞**
  （基线 955 + 新增 7；逐模块硬超时口径，整跑假死于已知真实外网 landmine，见 W13 brief §3）。
- 记档踩坑：bash 在 UTF-8 下把全角括号算进变量名（`$DUMP（` → unbound variable），变量紧邻 CJK 标点须写 `${VAR}`。

✅ 已完成（2026-12-20 W14 `/batch` 策略清单退役·裁决 C，规格见 `2026-12-20-meridian-w14-batch-inventory-retirement.md`）：
- 用户复报「`/#/batch` 怎么有两个列表」——现场是两条同级 `.fleet-section`：`Backtest Runs`（服务端 1602 行）
  与 `Strategy Inventory`（语料 694 行），后者的分类/原因/目录/行内「回测」与「策略管理」**逐字同义**。
  裁决 C：`/batch` 只留「发起 + 进度 + 结果」，清单整块退役，**在册策略清册唯一主人＝策略管理**。
- 承接映射（能力零丢失）：行内「回测」/扫描收录/分类原因目录 → 策略管理（早已有）；页头三个分类计数改
  **深链** `→ /strategies?classification=…`；清单入口 → runs 段 kicker 右侧「在册策略清册 · 分类复核 →」；
  runs 目录筛选保留（facet 仍取 `@/api/batch` 的 `{limit:1}`）。
- 后端契约补齐（目录维度只能落在 `batch_strategies.folder`）：`GET /api/strategies` 新增 `folder`
  （前缀 LIKE + `%` 转义，逐字对齐 `app/batch/inventory.py`）与 `folders: [{folder, n}]` facet
  （全语料 `GROUP BY`，不受过滤影响）。**count 与 rows 共用同一份 `FROM+WHERE`**——count 漏 join 直接 500，
  摘掉谓词则 `total` 假多。新增 `UnifiedListFolderFilterTestCase` 5 例 + 两次变异自证。
- 前端 `/strategies` 承接目录 select（facet 带计数、根目录行**不给选项**：`folder=""` 后端语义是不过滤）
  + 深链 `?source/classification/folder/q` 白名单灌入；实测抓出并修掉两个真问题：
  ①同路由只换 query 不重新挂载 → 深链「点了没反应」，改 `watch '$route.query'` 且 URL 为唯一真相（缺项复位）；
  ②`?q=` 灌 keyword 被 350ms 防抖补发一条重复请求 → `routeHydrating` 一次性抑制。
- 顺带抓获两处口径/运行时地雷：轮询收尾残留 `await this.fetchInventory(true)`（方法已删，批次跑完即 `TypeError`，
  jsdom 测不到 5s 定时器分支 → 守卫 G6 钉源码）；状态汇总带末格「在册 50」与页头「在册 694」同词两口径 → 改「已加载」（既有 kicker 序断言随之外翻＝守卫）。
- 守卫：`tests/unit/batch-inventory-retirement.spec.js` 6 例（G1~G6）+ `tests/unit/strategies-index-deep-link.spec.js`
  7 例（H1~H7，H1 复钉默认请求串逐字 `{limit:20, offset:0}`）。
- 门禁：前端 **588 例 / 61 文件全绿**、lint 0 错；后端 **967 绿 / 1 环境阻塞**（逐模块硬超时口径，基线 962+1 → +5）。
- **新增遗留（用户裁决）**：`folders` facet 要真生效需 `kill -HUP 34862` 重启 gunicorn worker（**在跑批会中断**，
  本轮不擅自做）；在此之前 `/strategies` 目录 select 只显「全部目录」（安全降级）。
  另：`/batch` runs 目录筛选里「(根目录)」选项 value 为空串＝选了不过滤（旧控件 no-op 未动）；
  `folder` 前缀 LIKE 两侧均无 `ESCAPE '\'`，sqlite 与 MariaDB 对「目录名含 %」处理分叉。


✅ 已完成（2026-12-20 W15 卡片壳正典化，规格见 `2026-12-20-meridian-w15-brief.md`）：
- `.page-container` 在 10 页各抄一遍分裂成 3 种形状（Vnpy 缺 `flex:1/min-height:0`、
  MarketData 壳缺 `flex:1`，`/vnpy` 卡高实测仅 438px）——正典上收 `theme/global.css`
  （多数七项），10 处本地声明删除；补三处断链父层（`.market-data-page`/`.vnpy-container`/
  `.etfnav-container` 的 `flex:1 + min-height:0`），其余卡父层本已齐备。
- `/vibe` 子节点包入 `.page-container`、`/agent` 根直接挂卡类、`/research` 两个空态
  分支各补报头（`.state-shell` 纵向 flex + 卡片 `margin:auto` 居中，报头贴卡面沿）。
- 守卫 `tests/unit/pageContainer.spec.js` 5 例（C1~C4 + 自检）；门禁前端 **593 例 /
  62 文件全绿**、lint 0 错；复测前六页卡尺寸与基线逐值相同、`/vnpy` 438 → 914
  撑满视口、零横滚零报错。上一轮会话在基线量测处中断（dev server 已停、基线全空），
  本轮重起 dev server 重测基线后完成。

## 3. 环境与纪律（接手必读）

- **禁**擅自重启 Docker/容器；compose 改动只重建重启 `backend` + `jupyter`（`docker compose build backend jupyter && docker compose up -d --no-deps backend jupyter`）。
- 提交身份按 `AGENTS.md`：`halo26812 / halo26812@yeah.net`。
- 不擅自 push、不建分支、不 merge PR。
- 每波收口：实现 DONE → 三路审查（红线白名单核对 / 结构质量 / 行为回归）→ 协调者门禁（vitest + lint）→ 一页一 commit。

## 4. 工具层陷阱（本轮实测复现，接手先看）

- **bash：`$VAR` 紧跟中文字符会坏**——bash 把 CJK 的 UTF-8 首字节吞进变量名，产出孤立 continuation byte，`codex exec` 报 `input is not valid UTF-8 (invalid byte at offset N)`。对策：一律写 `${VAR}`，并在发射前用 python `bytes.decode('utf-8')` 校验提示词文件。
- **`exec_command` 返回即杀子进程组**：`nohup ... &` 派生的 worker 会随调用结束一起死（日志无 `tokens used`、无报错、零文件改动＝典型症状）。对策：长任务必须在**常驻 exec 会话里前台跑**（`yield_time_ms` 到期后按 session id 轮询）。
- 主线程 `apply_patch` 会把 `[` 写成 `<`（`identifier[`、`const [`、`([` 形态高发）→ 每次打补丁后 `grep`/`od` 复核；能用 `indexOf/filter/slice/join` 就别用下标。
- `apply_patch` 的 hunk 必须按行号升序，否则整块原子失败。
- **`apply_patch` 必须以 `*** End Patch` 结尾**（本轮连踩两次）：heredoc 里写完 hunk 直接收到
  定界符会整批拒绝（`invalid patch: The last line of the patch must be '*** End Patch'`），
  且失败是原子的——一个补丁都没落。写补丁模板时把 End Patch 和 Begin Patch 一起想好。
- **核验脚本自己也要被测**：红线2 的 brace-match 首版把字符下标当行号用，`data` 键提取恒为 0，
  于是五个文件全报「PASS」——一个永真断言比没有断言更危险。看到「全绿且零样本」必须起疑，
  先打印样本数再信结论。
- `sed` 表达式易吃上下文；`perl -CSD` 改中文引号会产出 UTF-8 乱码。**不要用 perl 改中文**。
- **worker 自述数字必须复核**：W7 路 B 报告「新增 6 例」，实测 `it(` 计数只加 5 例，
  按报告反推总数会长期差 1 而查不出。用 `grep -c "it('"` 或 `--reporter=verbose` 数，别听转述。
- **只读沙箱的审核者跑不了 vitest**（EPERM 写配置缓存）：它的结论是纯静态审。
  协调者必须自己跑全量门禁，且在送审时把**工作树全部改动**（含顺手的注释改动）纳入 diff，
  否则送审面 ≠ 改动面，审核者会漏审。
- **`npx eslint .` 不是项目口径**：仓里有 `frontend/dist/` 构建产物，直跑会报数百条无关错
  （`'e' is defined but never used` 之类全来自压缩产物）。项目口径是 `npm run lint`
  （`vue-cli-service lint`，只审 `src`）。看到「几百条错」先疑扫描域，别去改无关文件。
- **真机探针必须落在真实渲染的元素上**：打印翻面核验的上一版从页面随便抓一个 `data-v-*`
  拼假元素——scoped 规则要求元素自带**本组件**的 scope id，抓错就恒不命中，脚本**恒真 PASS**。
  现写法：取页面真实 `.stage-node.done .stage-dot` / `span.source-badge.source-paper`，
  并先断言其屏显态是填充（背景非透明）——先证明 scoped 命中，再证明打印翻面才有效。
- 子代理模型：`spawn_agent` 只接受 `gpt-*`；本地 Qwen 走 `codex exec --skip-git-repo-check --sandbox workspace-write --config approval_policy=never -m Qwen4-35B-A3B-oQ4e-mtp`（实现）/ `-m Qwen3.8-Flash-Next-UD-Q4_K_XL`（审核）。
