# W15 卡片壳正典化（`.page-container` 上收 global.css）· 规格与记档（2026-12-20）

接 W12 页头正典同型：同一套卡片壳值被 10 个页面各抄一遍且分裂成 3 种形状，
另有 `/vibe` `/agent` 无卡片壳、`/research` 空态无报头。基线量测先行
（Edge 无头 · 1600×1000 · `domcontentloaded` + 固定等待；脚本放 `/tmp/w15`，
不进仓；上一轮会话在此处中断——dev server 已停、基线全空，本轮重起后重测）。

## 1. 基线实测（重测后）

| 路由 | 卡 `l/w` | 卡 `t/h/b` | `flex-grow` | `hasMast` |
|---|---|---|---|---|
| `/strategies` | 16 / 1568 | 70 / 1457 / 1527 | 1 | 是 |
| `/batch` | 16 / 1568 | 96 / 2692 / 2788 | 1 | 是 |
| `/reports` | 16 / 1568 | 96 / 1218 / 1314 | 1 | 是 |
| `/paper` | 16 / 1568 | 70 / 914 / 984 | 1 | 是 |
| `/market-data/packages` | 16 / 1568 | 70 / 1624 / 1694 | **0** | 是 |
| `/market-data/etf-nav` | 16 / 1568 | 70 / 868 / 938 | **0** | 是 |
| `/market-data/vnpy` | 16 / 1568 | 70 / **438** / 508 | **0** | 是 |
| `/market-data/overview` | 16 / 1568 | 70 / 1156 / 1226 | **0** | 是 |
| `/vibe` | 无卡 | — | — | 是 |
| `/agent` | 无卡 | — | — | 是 |
| `/research` | 无卡（surface-2 壳） | — | — | **否**（仅会话态有报头） |

抄本分裂：8 份含 `flex: 1` + `min-height: 0`，`Vnpy.vue` 两项皆缺、
`MarketData/Layout.vue` 缺 `flex: 1`。卡高由内容定高——`/vnpy` 卡高仅
438px（视口 1000），矮一截即「这一页跟别页长得不一样」。

## 2. 修法

- **正典上收**：`theme/global.css` 新增 `.page-container`（多数形状七项逐字），
  10 个 `.vue` 的本地声明全部删除。行为保持靠实测钉（§3 前六行像素级不变）。
- **补链路**：正典 `flex: 1` 须有定高父级才生效。查实除 `MarketData/Layout`
  （`.market-data-page` 缺 `flex: 1`）、`Vnpy`（`.vnpy-container` 缺两项）、
  `EtfNav`（`.etfnav-container` 缺两项）外，其余卡父层根已是 `flex: 1 +
  min-height: 0`（与 `Packages.vue` 先例一致）——补这三处，不动无卡子页
  （Overview/Logs/Config 不用 `.page-container`，不在本波）。
- **`/vibe`**：模板子节点整段包进 `<div class="page-container">`（内层
  `.vibe-frame-wrap` 的 `flex: 1` 随卡撑满）；`.vibe-page` 显式 `height`
  仍是定高父级，链路成立。**`/agent`**：根 `<div class="agent-page">` 直接
  加 `page-container` 类（`max-width/margin` 保留）。**`/research`**：
  两个 `.state-shell`（启动中 / 无会话）各补一份与会话态同款报头
  （eyebrow `Research · 研究` + `研究工作台`，无会话态元信息取
  `stateMessage`）；`.state-shell` 改纵向 flex + 横向内边距归零（报头贴
  卡面左/右/上沿），卡片居中改由 `.state-shell > .state-card { margin: auto }`
  承接，窄屏断点同步。

## 3. 复测（同口径）

- 前六页（strategies/batch/reports/paper）卡 `l/t/w/h/b` 与基线**逐值相同**，
  证明正典抽取零行为漂移；零横滚、零 `pageerror`。
- 数据板块四页 `flex-grow` 0 → 1；`/vnpy` 卡 438 → **914**（`b=984`，与
  `/paper` 同到底沿），`/etf-nav` 868 → 914；packages/overview 内容高于
  视口，高度不变但 `grow` 已正典。
- `/vibe`、`/agent` 现有卡 `l=16 w=1568 h=888 b=984`；`/research` 空态
  `hasMast` 否 → 是（截图：报头在上、状态卡居中）。

## 4. 守卫与门禁

- 新增 `frontend/tests/unit/pageContainer.spec.js`（5 例）：C1 正典恰一份
  且七项逐字；C2 各页 scoped 不得再声明 `.page-container`；C3 全部使用点
  父层链路完整（显式 `height` 亦认定高父级）；C4 vibe/agent/research
  三处落地；自检造违例（本地重声明 / 父层断链 / 根即卡 / height 父级）
  必须变红。
- 门禁：前端 **593 例 / 62 文件全绿**（基线 588 + 5）、`npm run lint` 0 错。
  后端零改动（纯前端 CSS/模板）。
