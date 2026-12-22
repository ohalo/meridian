# W12 页头正典收口 · 规格与实测（2026-12-20）

用户实报两页「跟其他页面样式不一致」：`/#/batch`、`/#/market-data/overview`。
追下去不是这两页各自写坏，而是**全站页头与版心从来没有正典**。本批只做前端可逆改动
（CSS + 模板类名 + 守卫测试 + 记档）：不动后端、不动路由表、不执行迁移脚本、
不 push/PR/merge、不重启任何容器与用户的本地后端进程。

## 1. 两层根因（各自独立，缺一个都解释不了现象）

### 层一 · 页头 mast 四套方言「同值不同名」，板块壳另有第三种形态

`theme/global.css` 里 mast/eyebrow 规则 **0 条**——每个页面在 scoped 里自写一套（5～23 条）。
四套方言的根级值其实一致（`flex/space-between/flex-end/gap:24/padding:8 16 16/border-bottom:2px rule`），
差的是**名字**和**个别人抄歪**：

- `sec-mast`（策略管理、报告库、舰队总览）、`doc-mast`（12 页，事实正典，已有 `eyebrow.spec.js` 看着）；
- `cmd-mast`（`/batch`）：抄成 `align-items:center` + `padding:10px 16px` + `gap:16px`
  → 报头比全站矮一截、按钮垂直居中而非压底对齐；
- `archive-mast`（`/backtest/history`）：同值另一套名；
- `MarketData/Layout.vue`（板块壳）：自写 `h2「数据管理」` + 图标页签条 `.mast-tabs`，
  与报头 `MastHead .mast-sub`（`navSections.SUB_SECTIONS` 驱动的文本次级导航）并存
  → 同页两个 h2、两套页签条，看上去像两页嵌套。

### 层二 · 水平缩进各页自加一遍（本轮实测才浮出）

页头类收编后复测，两页仍不齐。逐层量 `getBoundingClientRect().x` 发现：
`.app-main` 已给 16px 缩进，但**页根/卡片壳/板块壳滚动层又各自加了一遍**——
同一条 2px 分割线在不同页起点不同，这正是肉眼认定的「不一致」：

| 页面 | 页头 x（改前） | 元凶 |
| --- | --- | --- |
| 策略管理 / 报告库 / 舰队总览 / 运行史中心 | 17 | 正典（只有 `.app-main` 16px + 卡片壳 1px 边框） |
| `/batch`、`/batch/strategies/:id` | 33 | `.batch-page`/`.batch-detail-page { padding: 16px }` |
| `/paper/:id` | 33 | `.paper-detail-page { padding: 16px }` |
| `/agent` | 38 | `.agent-page { padding: 18px 22px }` |
| `/market-data/*` 子页 | 33～34 | 板块壳 `.page-body { padding: var(--sp-3) }`（页签条在 17、子页报头在 34，自身就不齐） |

## 2. 正典与收编

### `frontend/src/theme/global.css`（唯一事实源）

- `.page-mast`：`flex / space-between / flex-end / gap:var(--sp-4) / padding:var(--sp-2) var(--sp-3) var(--sp-3) / border-bottom:var(--rule-w) solid var(--rule)`；
- `.page-subnav`：板块次级页签条（报头 `.mast-sub` 的页内同谱形态），同 2px rule 下沿、同内边距节奏；
- 版心缩进正典成文：**水平缩进只此 `.app-main` 一处**，页根类 / 卡片壳 `.page-container` /
  板块壳滚动层 `.page-body` 一律不得自加水平内边距（纵向节奏不受限）。

### 页面侧（18 个 `.vue`）

- 页面报头根同时挂 `page-mast` + 原方言类（方言类保留，只服务本页内容样式与既有 spec 选择器）；
- 各页 scoped 里的方言根规则交还正典六项（`display/justify-content/align-items/gap/padding/border-bottom`），
  只留本页特有内容（`AgentTasks` 保留 `margin-bottom`，doc 系保留 `background: var(--surface)`）；
- `MarketData/Layout.vue`：删掉重复页题 `h2「数据管理」`（页题唯一落点＝子页自己的 `.page-mast`），
  壳层容器由自写 `.page-header` 改挂正典 `.page-subnav`，并删掉壳层 `.page-body` 的 16px 内边距；
  `mast-tabs` 系类名与 `--mast-tabs-h` 令牌原样保留（`tokenGuard.spec.js` 仍在钉）；
- 二次缩进清剿：`StrategyBatch` / `StrategyBatchDetail` / `PaperAccountDetail` / `AgentTasks`
  页根 `padding` 删除，`MarketData/Layout` 壳层 `.page-body` `padding` 删除。

### 决策记档（两条显式取舍）

- **不把数据板块 6 页签并入 `lib/navSections.js` 的 `SUB_SECTIONS`**：那会反转 W2-A 的既有裁决
  （`navSections.spec.js` 明确断言 `SUB_SECTIONS.data` 为 undefined）、丢掉页签图标，
  并连带改 4 个 spec。改为「壳层页签条借用正典 `.page-subnav` 的骨架」，视觉同谱、结构不动。
- **概览头版 `.fp-mast` 与 `/setup/init` 向导不并入正典**：前者是杂志头版版面（另成一支），
  后者不是业务页；两者进守卫豁免/判定域排除表并写明理由。

## 3. 守卫 `frontend/tests/unit/pageMast.spec.js`（12 例）

静态源码扫描（jsdom 无排版引擎，量不了高度；像素级证据见下方 Edge 实测）：

- **R1** 方言报头根必须同时挂正典类 `.page-mast`；
- **R2** 方言根规则不得重声明正典六项（六项只属 `global.css`）；
- **R3** 板块壳页签条走 `.page-subnav`，骨架不得搬回 scoped；
- **R4** 板块壳不得写页题 h2（双页头缺陷防回归），`.title-section` 不得复活；
- **R5** 每个路由页要么有 `.page-mast`，要么在 `EXEMPT` 登记表里写明理由（新增页面自动进判定域；
  登记表自身也验「不腐烂」：项必须仍在路由表内且理由非空）；
- **R6** 版心骨架层（页根类 / `.page-container` / 板块壳 `.page-body`）不得声明水平内边距；
- **自检 2 例**：造违例必须变红（抢回 `align-items`、漏挂正典类、页根/卡片壳/板块壳加 padding），
  并验 `.fp-mast` 确实不在 R2 判定域内（否则豁免形同虚设）——先例 `focusRing.spec.js`/`eyebrow.spec.js`。

## 4. Edge 无头实测（1600x1000，day + night 双主题）

| 页面 | 正典类 | 页头内边距 | 下沿 | 页头 x（后） | 页内 h2 数 |
| --- | --- | --- | --- | --- | --- |
| `/strategies` | `page-mast sec-mast` | `8px 16px 16px` | `2px solid #111`/`#EDEDEA` | 17 | 1 |
| `/reports` | `page-mast sec-mast` | 同 | 同 | 17 | 1 |
| `/paper` | `page-mast sec-mast` | 同 | 同 | 17 | 1 |
| `/paper/:id` | `page-mast doc-mast` | 同 | 同 | 17（改前 33） | 1 |
| `/batch` | `page-mast cmd-mast` | 同 | 同 | 17（改前 33） | 1 |
| `/backtest/history` | `page-mast archive-mast` | 同 | 同 | 17 | 1 |
| `/market-data/*` 6 页 | `page-mast doc-mast` | 同 | 同 | 17～18（改前 33～34） | 1（改前 2） |
| `/vibe`、`/agent` | `page-mast doc-mast` | 同 | 同 | 16（`/agent` 改前 38） | 1 |

- `.page-subnav`（数据板块）实测 `padding: 8px 16px` + `2px` 下沿，与子页报头同一条竖线，双页头消失；
- 高度仍按场景内容自然不同（`/batch` 命令条 79px、doc 系 99～104px、sec 系 112px）：
  正典钉骨架六项与缩进，不钉内容高度——这是显式取舍，不是漏网。

## 5. 门禁

- `npx --no-install vitest run`：**566 例 / 58 文件全绿**（基线 554 例 / 57 文件 + 守卫 12 例）；
- `npm run lint`：**0 错**；
- 后端零改动，未跑后端套件。

## 6. 未做（留给后续波次）

- `/#/research` 未选中研究时是「左列表栏 + 空工作区」形态，页内无 `.page-mast`
  （报头在 `v-else` 的会话态里）；属工作台空态设计，非骨架漂移，本批不动。
- `/vibe`、`/agent` 报头下无卡片壳（`.page-container`）——x 差 1px，属「有卡面 / 裸底」两种版面族，
  正典只负责报头骨架与缩进；若要统一卡面，是一次独立的版面裁决。
- `theme/global.css` 里 `.error-block` 定义了两次（第二块对所有错误块强制 `font-weight:700`），
  本批只记档未动。
