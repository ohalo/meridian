# RunReport 结构深化样板（分区重排档）实施计划

> **For agentic workers:** 单实现者执行；步骤 checkbox 跟踪。权威料全在本文，勿再外求。

**Goal:** 把 RunReport（全平台最高频深页）从「hero + 十 tab 平铺」重排为样板页 Z 语法的分区结构，作为全板块结构铺开的定调样板。
**Architecture:** Z1 档案报头（links 收入报头右侧静音组）→ Z2 头版指标带（KPI 自 dashboard tab 提升为页面常显）→ Z3 导航条（tab 条保留、语法对齐）→ Z4 主内容区（tab 内组件全部冻结）。
**Tech Stack:** Vue3 SFC（Options API）、既有令牌（tokens.css 唯一色源）、零新依赖。

**红线（违一条即 FAIL）：**
- `report` prop 数据形状零改动；绑定表达式逐字搬运（`report.kpis`/`k.color`/`report.hero.*`/`report.links`）。
- script 区改动**恰好 3 处**：`activeTab` 初值、`tabs` 数组 dashboard 项删除、`currentTab` 兜底值。其余 script 字节级零 diff。
- tab 内组件（KlineTab/PerfTab/PositionsTab/AttributionTab/StudioTab/ValidationTab）与 trades/metrics/code 面板模板**零改动**。
- 色值只走 `var(--*)` 令牌；禁裸 hex。

## Task 1: RunReport.vue 重排（单文件 `frontend/src/components/RunReport.vue`，676 行）

- [ ] **Step 1 — Z1：hero-links 收入报头顶行**。将模板 L13-16 的 `hero-links` div 整块删除，改为并入 `hero-top`（L5-8）内、run-badge 之后（绑定逐字搬运，div→span）：

```html
      <div class="hero-top">
        <span class="eyebrow">{{ report.hero.eyebrow || 'BACKTEST REPORT' }}</span>
        <span v-if="report.hero.runBadge" class="run-badge">{{ report.hero.runBadge }}</span>
        <span v-if="report.links && report.links.length" class="hero-links">
          <router-link v-for="(l, i) in report.links" :key="i" :to="l.to"
                       class="hero-link">{{ l.label }} →</router-link>
        </span>
      </div>
```

CSS：`.hero-top` 改 `display: flex; align-items: baseline; gap: 10px;`；`.hero-links` 改 `margin-left: auto; display: inline-flex; gap: 14px;`（原独立规则改写，不新增 hex）。

- [ ] **Step 2 — Z2：KPI 头版带**。在 error/notice 两行（L19-20）之后、tab-nav（L23）之前插入（绑定逐字搬自 dashboard 面板 L33-41）：

```html
    <!-- Z2 头版指标带（自「研究仪表盘」tab 提升为页面常显；绑定逐字搬运） -->
    <div v-if="report.kpis && report.kpis.length" class="kpi-band">
      <div v-for="k in report.kpis" :key="k.label" class="kpi-cell">
        <p class="kpi-label">{{ k.label }}</p>
        <p class="kpi-value" :style="{ color: k.color }">{{ k.value }}</p>
      </div>
    </div>
    <div v-else-if="!hasEquity && !report.trades.length" class="fig-empty">
      该运行暂无净值/成交数据（失败或未产出结果）
    </div>
```

- [ ] **Step 3 — 删 dashboard tab**。模板：整删 L31-42 的 dashboard `tab-panel` 块（含注释可留一句「仪表盘已升为页面 Z2 头版带」）。script 恰好三处：
  1. L222 `activeTab: 'dashboard',` → `activeTab: 'charts',`
  2. L261 删 `{ key: 'dashboard', label: '研究仪表盘' },` 一行
  3. L275 兜底 `: 'dashboard';` → `: 'charts';`

- [ ] **Step 4 — CSS**。把既有 `.kpi-grid` 规则整块替换为：

```css
.kpi-band {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(148px, 1fr));
  gap: 16px;
  padding: 14px 0 16px;
  border-top: 1px solid var(--rule);
  border-bottom: 2px solid var(--rule);
  margin-bottom: 16px;
}
.kpi-band .kpi-value { font-size: 22px; }
```

（`.kpi-cell/.kpi-label/.kpi-value` 原规则保留；若原 `.kpi-grid` 有其余子选择器一并核迁移，禁裸 hex。）

- [ ] **Step 5 — 自查**：`grep -n "dashboard" frontend/src/components/RunReport.vue` 仅剩注释；`npx vitest run` 全绿（若有 spec 点「研究仪表盘」tab——先 `grep -rn "研究仪表盘\|dashboard" frontend/tests` 核实，存在则仅迁选择器、行为断言冻结）；`npm run lint -- --no-fix` 零错；`npm run build` exit 0；`git diff` 仅 RunReport.vue 一个文件、script 区恰好 3 hunk。

## 协调者门禁与审查（实现者勿动）

- vitest 183/21、lint、build；全 diff 逐 hunk：绑定搬运逐字比对（`report.kpis`/`k.color`/`links` 三组）。
- 三路审查（单文件 <200 模板行不可六拆，理由记档）：①红线（script 3 hunk + 绑定逐字 + 组件冻结）②样板页 Z 语法符合度（对照 StrategiesIndex）③回归（tab 激活协议/惰性 init/`selectTab('kline')` 跳转路径 + 全测试）。
- 通过后单 commit；用户 8082 定调 → 通过则按同语法六路铺全板块（另立计划）。
