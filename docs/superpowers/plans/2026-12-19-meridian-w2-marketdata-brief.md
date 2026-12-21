# W2 数据板块六页重写 · 实现者唯一规格（2026-12-19）

实现者=Qwen4 worker（4 路并行），审核=Qwen3.8，协调者=主线程（vitest/lint 门禁 + commit）。
本页所有「契约事实」均为主线程 2026-12-19 打真后端 http://127.0.0.1:54321 实测所得，不是推断。
实现者禁止新增/修改任何字段名，禁止假数据，禁止造端点。

## 0. 全局红线（违一条即打回）

1. **API 零改动**：axiosInstance 的 get/post/delete/put 的 URL、参数、请求体、响应消费字段逐字保留。URL 串一个字符都不许动。
2. **script 白名单**：只允许「新增」data 键 / computed / methods（纯 UI：过滤、排序、折叠、toggle、格式化）/ watch / 生命周期监听。**禁止改写既有方法体、禁止删既有方法、禁止改既有 data 初值语义**。交卷必附逐处白名单 diff。
3. dialog / modal / toast / 确认框 / TaskProgress 行为等价，组件 props 与事件不改签名。
4. 全 token 零裸 hex、零裸 px 字号。可用令牌（唯一清单）：
   accent accent-hover accent-soft canvas danger danger-hover down font-body font-display fs-body fs-hero fs-lead fs-meta fs-title gold hairline ink ink-2 ink-3 mast-h mast-tabs-h modal-inset-y on-accent overlay page-max radius-ctl rule rule-w series-1 sp-1..sp-6 surface surface-2 up warn（CSS 里写作 var(--x)）
5. **排印正典（用户硬偏好，见 unified-strategy-subsystem §5.7）**：
   - 禁卡片堆叠。方卡族（把每个数封成孤岛的 card/chip）**一律不得新造**。
   - 正典＝编辑式排版：mono 短标签左 / font-variant-numeric: tabular-nums 值右 / 行 hairline 走行 / 组标题 2px solid var(--rule)。
   - 一页最多两处大字（--fs-title，必要时 --fs-hero 一处）定主次；其余 --fs-body / --fs-meta。
   - 长文本单行截断 ellipsis + :title 全文（mono 规格行按段截断）。
   - 数字必须 tabular-nums；百分比/金额量纲不得靠「值大小猜」，按本页声明的固定口径。
   - 比率族不着涨跌色；显示为 0 的值不着色。
6. 新能力必须映射**本页已有 state 或下方实测契约里的字段**。实查没有就砍掉并记档，不许假数据。
7. 参照样板（必读，照此排印气质）：frontend/src/pages/StrategyBatchDetail.vue（doc-back / doc-mast / sec-eyebrow / doc-title / doc-meta / doc-submeta / sec-actions / section / section-header / spec-seg / mono / page-container / page-body）。令牌源：frontend/src/theme/tokens.css。
8. 只碰 §3 白名单点名的文件。**禁 git 写操作、禁 npm i、禁 build、禁碰 Docker/compose、禁改 src/api/**、禁改 src/theme/**、禁改路由**。
9. 自查（最多 3 轮修复）：cd frontend && npx --no-install vitest run tests/unit/<你的 spec>。**只跑自己那一个 spec 文件**，禁止全量（4 路并行会互相拖慢）。禁止跑 eslint（协调者统一跑）。
10. 交卷格式＝DONE + ASCII 布局图 + 新能力清单（每条：能力→数据源字段→白名单改动位置）+ 白名单 diff 逐条 + 砍掉的能力与原因。

## 1. 实测契约（真后端响应，2026-12-19）

GET /api/market-data/overview
  analyzed: bool
  data: { analyzed_at, last_modified, bundle_path, total_files, total_size_bytes, stock_count, index_count, futures_count, fund_count, bond_count, id }
  files: [ { file_name, file_path, file_size, modified_at } x14 ]
  实测：stock 5542 / index 7219 / futures 11206 / fund 2792 / bond 0；total_files 14；total_size_bytes 3601421122；files[0] dividends.h5 6740008

GET /api/market-data/logs?limit&offset
  logs: [ { log_id, level, message, source, task_id, task_status, task_type, timestamp } ]
  total, limit, offset
  level 取 INFO|WARNING|ERROR；task_status 取 success|failed|running；task_type 例 analyze；source 例 auto。实测 total 47

GET /api/market-data/cron/config
  { cron_expression: "0 4 1 * *", enabled: 1, id: 1, task_type: "full", updated_at }
  注意 enabled 是 **int 0/1**（不是 bool）

GET /api/packages/list
  { packages: [ { name, version } x166 ], updated_at }   // 只有这两个字段，无 description/homepage

GET /api/market-data/vnpy/stats
  { contract_count, exchange_count, min_date, max_date, total_rows, updated_at,
    by_exchange: [ { exchange, contracts, rows, min_dt, max_dt } ] }
  实测当前**全 0 / 空数组**（未导入）——这就是默认视图，空态必须设计得像成品，不许塌。
  by_exchange 元素形状取自 backtest/app/api/market_data_api.py 的 GROUP BY 查询，后端已按 rows DESC 排序。

GET /api/market-data/etf-nav/status
  { ok, nav_db: { exists, path, rows, funds, no_nav_funds, latest_nav_date, last_fetched_at },
    candidates_db: { exists, path } }
  实测：nav_db rows 1651334 / funds 1853 / no_nav_funds 93 / latest_nav_date "20261215"（**紧凑 YYYYMMDD 串**）；candidates_db exists:false（缺库＝常态，必须好看）

## 2. 逐页三问裁定与任务

### W2-A（Layout.vue + Overview.vue）｜Layout 归本页独占
- 本质场景：运维「数据可用性墙」。正典：监控大盘 headboard + 覆盖度报表。
- Layout：tab 导航重立为与全站报头同谱的 mast-tabs 风（mono 标签 + 2px 活跃下划 + aria-current="page"）。tabs 数组内容/path/iconPath/router-view 零改动。
- Overview 结构：①doc-mast 报头（eyebrow + 标题 + doc-submeta mono 规格行：bundle 路径 / 分析时刻 / 数据最后更新）；②头条带＝总大小人类读 + 文件数 + 品种数（最多两处大字）；③**品种覆盖分组表**（5 行 hairline：mono 标签左 / tabular-nums 值右 + 占比条＝count / max(count)）；④**文件清单表**（列 file_name / size 人类读 / modified_at；表头本地排序（三列可排，升降 toggle）+ 即时关键字过滤 + 底部合计行本地 reduce）。
- 新能力：freshness 龄期徽（analyzed_at / last_modified 距今天数，>7d 用 --warn、>30d 用 --danger）；占比条纯 CSS；total_size_bytes 人类读（B/KB/MB/GB 一位小数）。

### W2-B（Logs.vue + Config.vue）
- Logs 本质场景：CI 日志控制台（Kibana 精简）。结构：操作带（刷新/清空/分页）→ 级别 chips 汇总带 → 日志表（时间戳 mono + 相对龄期 / level 徽 / task_type+task_status mono / message 截断+:title）。
  - 新能力：①级别 chips（INFO/WARNING/ERROR）**当前页本地过滤** + 各自计数（computed，不动原 fetch 参数）；②task_status 汇总（success/failed/running 计数）；③关键字高亮：把 message 按命中切成段数组渲染 mark 标签，**禁 v-html**（防 XSS 面）；④时间戳相对龄期（「3 分钟前」）+ 绝对值 :title；⑤分页条重立（mono 页码 + 总条数常驻）。
  - ConsolePanel 复用评估：其入参是 outputText 串，本页是结构化行数组——判定不复用则记档（不为复用而拼串丢结构）。
- Config 本质场景：调度设置表单。新能力：①**cron 表达式人类读**（纯本地 computed：0 4 1 * * → 「每月 1 日 04:00」，覆盖 5 段常见形，不中则回落原文并标「自定义」）；②**dirty 标记**（当前表单 vs 已保存快照深比较 → 「未保存更改」徽 + 保存钮 disabled）；③分区锚条（下载 / 定时任务）；④hasRunningTask 状态带。enabled 是 int 0/1，写回口径不许变。

### W2-C（Packages.vue + EtfNav.vue）
- Packages 本质场景：pip list 浏览器。新能力：①检索即时过滤（复用 searchKeyword，纯加 computed，原 fetch 保留）+ 命中片段高亮（分段渲染，禁 v-html）；②**类别分组**（按名称首段启发前缀聚类，如 rq/py/aliyun/numpy/pandas，组头计数 + 可折叠，词表外落「其他」）；③按 name/version 本地排序 + A-Z/Z-A 快切；④多列自适应栅格（166 项 auto-fill minmax）+ comfort/compact 密度 toggle；⑤updated_at 龄期徽。
- EtfNav 本质场景：两库状态浏览器 + 更新触发。结构：库状态双栏（nav_db / candidates_db）→ 指标表 → 操作带。
  - 新能力：①**净值完整率条**＝(funds - no_nav_funds) / funds（实测 1760/1853＝94.98%）；②latest_nav_date 20261215 → 2026-12-15 格式化 + 龄期徽；③rows/funds/no_nav_funds 千分位 tabular-nums；④路径 mono 截断 + :title；⑤exists:false 的缺库态＝强空态设计（一句结论 + 建议动作），不是灰底感叹号；⑥busy 态脉冲徽。

### W2-D（Vnpy.vue）
- 本质场景：接口管道健康页。当前 stats 全 0——**空态即首屏**，须像成品。
- 结构：①doc-mast 报头；②头条带＝合约数/交易所数/总行数/覆盖区间（min_date~max_date，两处大字封顶）；③**交易所分布表**（by_exchange → exchange / contracts / rows 千分位 / 区间 / 占比条＝rows 除以 sum(rows)；表头本地排序）；④导入日志条（logs 数组，mono 行，task_status 着色语法同全站）；⑤操作带（导入/刷新统计/取消，busy 互斥）。
- **图表红线**：现有 canvas 图表的 readChartTokens / seriesCycle / onThemeFlip 主题联动必须保留（可改形态，不可丢 token 读取与翻主题重绘）。若判定删图表，须在交卷里单独记档并说明数据不丢。

## 3. 文件白名单（4 路写集互不相交）

- A：frontend/src/pages/MarketData/Layout.vue、frontend/src/pages/MarketData/Overview.vue、frontend/tests/unit/market-data-layout.spec.js、frontend/tests/unit/market-data-overview.spec.js
- B：frontend/src/pages/MarketData/Logs.vue、frontend/src/pages/MarketData/Config.vue、frontend/tests/unit/market-data-logs.spec.js、frontend/tests/unit/market-data-config.spec.js
- C：frontend/src/pages/MarketData/Packages.vue、frontend/src/pages/MarketData/EtfNav.vue、frontend/tests/unit/market-data-packages.spec.js、frontend/tests/unit/market-data-etfnav.spec.js
- D：frontend/src/pages/MarketData/Vnpy.vue、frontend/tests/unit/market-data-vnpy.spec.js

新增子组件（若需要）只放 frontend/src/components/MarketData/，文件名须带本页前缀防撞（如 MdbCoverageBars.vue、MdlLevelChips.vue、MdpPkgGroups.vue、MdvExchangeTable.vue），并各自配 mount spec（spec 名同小写连字符，也算入白名单）。

Spec 要求：mount spec，vi.mock 掉 axios（这些页直接 import axiosInstance from '@/utils/axios'，mock 该模块 default 导出的 get/post/delete/put 为 vi.fn()），**不依赖后端在跑**。每个 spec 至少钉：①真实契约灌数后关键 DOM 存在；②新能力（过滤/排序/分组/格式化）行为；③API 调用串与参数逐字未变（toHaveBeenCalledWith）。写法仿 frontend/tests/unit/strategy-batch-detail.spec.js（ROUTER_LINK_STUB 可抄）。

## 4. W2 波次收口（2026-12-19）

**流程**：4 路 Qwen4-35B-A3B 并行实现（写集互不相交）→ Qwen3.8-Flash 只读结构审 → 协调者门禁与修复批。
**门禁**：vitest 440 绿 / 46 文件（基线 388/39，净增 52 例 7 文件，零回归）；eslint `src tests` 0 错；dev server 产物 `js/route-market-data.js` 已含新码，退役方卡类 `stat-item`/`packages-panel`/`logs-panel`/`config-panel` 清零。

**机器化红线核验（脚本对质 HEAD，非目测）**：

- 红线1 API：`git diff` 无任何含 `axiosInstance`／`/api/` 的增删行——七页请求方法、URL、params、body 逐字未变。
- 红线2 白名单：既有 `data` 键与函数定义**零删除**（净增方法 50、data 键 11）；逐方法体做 brace-match 逐字比对＝全部 IDENTICAL（`data()` 因新增键必然变化，属白名单）。
- 红线4 令牌：七页零裸 hex、零裸 px 字号；`font-size: 11/12/13/14px` 全量令牌化。
- 红线5 排印：每页 `--fs-title` 用量 1-2 处、`--fs-hero` 0；数值格 `tabular-nums`；长文本 ellipsis + `:title`；比率族（净值完整率／占比条）不着涨跌色。
- 红线6 契约：把六个真端点实拉为 payload，机器比对页面引用的每个点号字段——无一处杜撰（`need_confirm` 系 HEAD 既有、来自 POST `download/full`，非本波新增）。

**审核者判定与修复批（3 IMPORTANT 全落）**：

- `Logs.vue` 日志表五个 `th` 缺 `scope="col"` → 补齐，用例钉首末列 scope。
- `Vnpy.vue` 交易所分布表 `th` 缺 scope，且可排序 `th` 挂 `@click` **键盘不可达**（审核者只报 scope，协调者复核实为更重的可达性缺陷）→ 收全站排序表头正典：`th` 承 `scope` + `aria-sort`，内部真 `button.th-sort` 承点击，`th` 不再挂 `@click` 免双触发；新增 `exchangeAriaSort` 出三态。
- `Packages.vue` 组头 `button` 缺 `aria-expanded`、折叠体 `v-if` 令 `aria-controls` 指空 → 补 `:aria-expanded`，折叠体改 `v-show` 保 DOM，`id` 与 `aria-controls` 由同一函数 `groupBodyId(key)` 产出永不脱钩（沿 §5.7 台账 b「钮不得指空」判例）；用例钉「折叠态节点仍在且 `display:none`」。
- MINOR：`Overview.vue` 模板撤饼图但 `renderChart`/`drawPieChart` 按红线2 不得删 → 就地记档保留原因（五类构成已由覆盖表 + 占比条承载，饼图信息完全重复），清理窗口＝大爆炸验收，与孤儿三连同批裁决。

**新能力落地面（全部映射真契约字段，零假数据）**：Overview 品种覆盖表 + 占比条 + 文件表三列排序/即时过滤/合计行 + `formatSizeHuman` + freshness 龄期徽；Logs 级别 chips 当前页过滤 + `task_status` 汇总 + `mark` 分段高亮（禁 `v-html`）+ 相对龄期；Packages 前缀族分组折叠 + 命中分段高亮 + 密度切换 + 多列自适应栅格；EtfNav 净值完整率条（实测 1760/1853）+ `20261215` 归一 + 缺库强空态；Config cron 人类读 + dirty 快照徽与保存钮禁用；Vnpy 交易所分布表排序 + 占比条 + 空态即首屏（canvas 主题联动三函数在链，用例钉）。

**遗留（非阻塞，已记档）**：`Layout.vue` 的 `fs-title` 用于页题属导航层；七页各自内联 `.mono` `font-family`（令牌清单无 mono 令牌，系工程既有惯例，统一令牌留打磨批）；`Overview` 死图表代码见上；`Config.saveConfigGuard` 在 PUT 失败路径亦刷新 dirty 基线（`saveConfig` 方法体禁改，成功/失败状态迁移外部不可区分，失败仍有 alert 兜底）。

## 5. W2 截图走查订正（2026-12-19 · 真机出图后追加）

W2 收口时只跑了 vitest/lint，**没看过一眼真实渲染**。补做截图走查（Edge 无头），订正两条只有眼睛能看见的缺陷：

- **Packages 分组把 166 个包切成几十个单条分区**（BLOCKER 级观感）：`groupKeyOf` 的 `solo` 名单让 numpy/pandas/click/attrs/certifi/idna/jinja2/matplotlib… 各带一个同名独苗组，满屏「attrs 1 / certifi 1 / click 1」单条节，比平铺更碎。修法＝只有成员数 >= 2 的**真前缀族**才立组（实测数据下 `py` 21 独存），孤包一律并入「其他」；`groupKeyOf` 语义保持不动（用例锁未动），只在展示层收口。判例：**分组只用来凸显集群，孤项不成组**。新增用例钉「除其他外每组 >= 2 名」。
- 已核查无缺陷：Overview（覆盖表占比条 + 文件清单 + 18 天前龄期徽）、Vnpy（stats 全 0 的「空态即首屏」成立——一句结论点名 `meridian.dbbardata` + 01/02/03 行动指引，非灰底感叹号）。
- 记档不改（ Minor，留打磨批）：MarketData 六页外壳 `.market-data-page` 随视口拉高，内容短时下方留大片空卡面；解法属壳层高度策略（`flex` 成长与 `page-body` 归属），牵动六页统一改，宜与 W3 一并与 Layout 层裁决。

### 5b. MarketData 壳层高度订正（同轮）

实测六页外壳高 914px（=视口），内容分别 628 / 630 / 91px——成因是 `Layout.vue` 的
`.market-data-page` 与 `.page-container` 各挂 `flex: 1`（全站唯此一处在纵向 flex 里拉高卡片，
其余页面根一律随内容取高）。后果：载入态与空态下方留大片空卡面，ETF 页载入期呈
「900px 空洞里漂着一行 加载中…」。修法＝撤这两处 `flex: 1`，卡面回归随内容取高，
与全站其余页一致（长表中 166 项的包管理页仍由页面自然增高、整页滚，与 ReportLibrary/历史页同构）。
顺带澄清：ETF 页 2.6s 截图停在「加载中…」并非缺陷——`/api/market-data/etf-nav/status`
实响应较慢（净值库 165 万行统计），6s 时 DOM 完整、状态徽与指标全在场。
