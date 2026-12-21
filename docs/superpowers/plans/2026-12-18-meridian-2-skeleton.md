# Meridian 计划 2 · 骨架重做（报头 + 六板块 + 概览头版 + 守卫 + ⌘K）实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 用报头顶栏（子午 MERIDIAN · 量化研究台）替代旧顶栏，六板块导航 + `/` 概览头版页 + `/setup/init` 初始化向导（含路由守卫）+ ⌘K 命令面板，既有业务页面与 URL 一律不动。

**Architecture:** 纯函数下沉到 `src/lib/`（导航映射、概览拼装、命令过滤、初始化守卫工厂），全部 TDD 先行；组件层新增 `MastHead.vue` / `CommandPalette.vue` / `pages/OverviewHome.vue`，App.vue 重写为「报头 + main」极简壳。旧页面配色变量经 `theme/legacy-vars.css` 过渡桥接映射到 Meridian 令牌（计划 3 整体删除）。

**Tech Stack:** Vue 3 选项式 API（无 Pinia）、vue-router 4 hash 模式、vitest + @vue/test-utils + jsdom、既有 axios 实例。

---

## 执行环境（每个 subagent 必读）

- **工作目录**：`/Users/halo/workspace/meridian-redesign-wt`（分支 `feat/meridian-redesign`，**不是** `/Users/halo/workspace/legacy-app`）。前端命令一律在 `frontend/` 下跑。
- **Git 身份**：commit 作者必须 `bloom8262 <bloom8262@users.noreply.github.com>`，commit message 结尾加 `Co-Authored-By: Claude Code <noreply@anthropic.com>`。先 `git config user.name` 核对，不对就 `git -c user.name=bloom8262 -c user.email=bloom8262@users.noreply.github.com commit ...`。
- **基线**：改前 `npx vitest run` 全绿（计划 1 收口时 81 例，**以实际计数为准**）。每个 commit 前 `npx vitest run` + `npm run lint` 必须全绿；任务 4、6 额外跑 `npm run build`。
- **部署红线（不得违反）**：本分支在计划 3 换肤完成前**禁止部署到任何生产环境**；不得重建/重启任何 Docker 容器。
- **禁改**：`src/theme/tokens.css` 的 8 个颜色令牌与 `--canvas` 命名（计划 1 锁定）；`public/index.html` 内联首帧脚本；后端一切代码。
- **测试文件 lint 约定（计划勘误，适用本计划全部 spec）**：`package.json` eslintConfig 未开测试 globals，裸 `describe/it/expect/vi` 会报 `no-undef`。每个新 spec 首行按仓库主流写法显式 import，例：`import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';`（与 useTheme.spec.js 同款）。计划正文示例代码省略了这行，落地时补上，断言内容一字不改。

## 已核实事实（写码前不必再探索，但改动点行号以实际文件为准）

- 路由表 `frontend/src/router/index.js`：hash 模式，懒加载 const 别名风格（:5-8），零守卫；`/` = name `system-init` → `components/ExperimentalFeatures.vue`（:91）；catch-all → `/`；其余路由全部保留不动。
- `ExperimentalFeatures.vue` 就绪判定：`GET /api/system/bundle-status` → `payload.status === 'ready'`，两处 `$router.replace({ name: 'market-data-overview' })`（:63、:145）；`tests/unit/ExperimentalFeatures.spec.js:45` 断言该跳转名。
- App.vue（451 行）：sticky 顶栏 8 硬链接（:83-132）+ 旧 `/backtest/*` 窄侧栏 + `:root` 旧变量块（:182-209，**本计划清除**，台账项）+ `ResearchNotebook` 以 `v-show="isResearchWorkbenchRoute"` 常驻保活、`router-view v-if="!isResearchWorkbenchRoute"`（:64-67，**必须保留该机制**）。
- 主题接口：`useTheme()` 返回 `{ theme, mode, cycle() }`（readonly refs；mode 值 `'auto'|'day'|'night'`，storage key `meridian.theme`）。`__resetThemeForTest()` 在 `@/theme/useTheme`。
- 收益唯一口径：`returnToPctPoints(value, source)`（`src/lib/returnUnits.js`，paper=百分点直显、batch/job=分数×100、缺值 null）。**概览页任何收益数字必须走它**，禁止再抄各页私有 formatPct。
- 概览页数据源（响应字段已核实）：
  - `listAccounts()`（`@/api/paper`）→ `{accounts:[{id,name,summary:{total_value,return_pct(百分点),running,last_run_status,latest_date}}]}`，后端已按 created_at 倒序
  - `getProgress()`（`@/api/batch`）→ `{progress:{total,completed,succeeded,failed,current_name,batch_running,status}}`
  - `fetchReportLibrary({limit})`（`@/api/report`）→ `{ok,items:[{report_key,source('batch'|'job'|'paper'),id,name,strategy_name,metrics{total_return|return_pct},created_at}],total}`，后端已 created_at 倒序
  - `listStrategies({limit})`（`@/api/strategies`）→ `{items:[{id,name,classification}],total}`
  - `listTasks(5)`（`@/api/agent`）→ `{tasks:[{task_id,prompt,status,created_at}]}`
- 全局样式类（`src/theme/global.css`，计划 1 已建）：`.num`（tabular-nums）、`.up/.down/.flat`（涨跌字重/灰阶）、`.empty-block`、`.error-block`。
- 弹层先例：`v-if` + 遮罩 `@click.self` 关闭、无 Teleport；顶栏 z-index 120，弹层 ≥1000。键盘先例：`CompletionPopup.vue` 的 ArrowUp/Down/Enter/Escape + selectedIndex。
- vitest：`frontend/vitest.config.mjs`（jsdom、globals、alias `@`→src、`tests/setup.js`）；组件测试先例 `tests/unit/ExperimentalFeatures.spec.js`（`global.mocks.$router`）。

## 文件结构

| 文件 | 动作 | 职责 |
|---|---|---|
| `frontend/src/lib/navSections.js` | 新建 | 六板块定义 + 路径→板块纯映射 |
| `frontend/src/lib/overview.js` | 新建 | 概览页拼装/格式化纯函数 |
| `frontend/src/pages/OverviewHome.vue` | 新建 | 概览头版（区块独立加载+降级） |
| `frontend/src/lib/initStatus.js` | 新建 | bundle-status 读取 + 就绪缓存 + 守卫工厂 |
| `frontend/src/router/index.js` | 修改 | `/`→概览、`/setup/init`、挂守卫 |
| `frontend/src/components/ExperimentalFeatures.vue` | 修改 | 就绪后跳概览 + markInitReady |
| `frontend/src/theme/legacy-vars.css` | 新建 | 旧页面变量过渡桥（计划 3 删除） |
| `frontend/src/main.js` | 修改 | 引入 legacy-vars.css |
| `frontend/src/components/MastHead.vue` | 新建 | 报头：品牌+六板块+⌘K 徽标+主题开关 |
| `frontend/src/App.vue` | 重写 | 壳：MastHead + main + 保活机制 + ⌘K 全局键 |
| `frontend/src/lib/commands.js` | 新建 | 命令面板条目构建/过滤纯函数 |
| `frontend/src/components/CommandPalette.vue` | 新建 | ⌘K 面板 |
| `frontend/tests/unit/*` | 新建/修改 | 对应 spec |

任务顺序即依赖顺序：1→2→3（路由切 `/`）→4（App/报头重写）→5（面板）→6（收口）。

---

### Task 1: 板块映射 `lib/navSections.js`

**Files:**
- Create: `frontend/src/lib/navSections.js`
- Test: `frontend/tests/unit/navSections.spec.js`

- [ ] **Step 1: 写失败测试**

```js
// frontend/tests/unit/navSections.spec.js
import { SECTIONS, activeSectionId } from '@/lib/navSections';

describe('navSections', () => {
  it('六板块固定顺序与路由锚点', () => {
    expect(SECTIONS.map(s => s.label)).toEqual(['概览', '策略', '回测', '实盘', '研究', '数据']);
    expect(SECTIONS.map(s => s.path)).toEqual(['/', '/strategies', '/batch', '/paper', '/research', '/market-data']);
  });

  it.each([
    ['/', 'overview'],
    ['/strategies', 'strategies'],
    ['/strategies/abc/edit', 'strategies'],
    ['/backtest/history', 'strategies'],
    ['/backtests/9527', 'strategies'],
    ['/batch', 'backtest'],
    ['/batch/strategies/3', 'backtest'],
    ['/reports', 'backtest'],
    ['/reports/batch/12', 'backtest'],
    ['/paper', 'paper'],
    ['/paper/7', 'paper'],
    ['/research', 'research'],
    ['/vibe', 'research'],
    ['/agent', 'research'],
    ['/market-data', 'data'],
    ['/market-data/packages', 'data'],
    ['/setup/init', 'data'],
  ])('%s → %s', (path, id) => {
    expect(activeSectionId(path)).toBe(id);
  });

  it('未知路径与空值 → null', () => {
    expect(activeSectionId('/nope')).toBeNull();
    expect(activeSectionId('')).toBeNull();
    expect(activeSectionId(null)).toBeNull();
  });

  it('板块内页签（spec §6.2）：回测/研究有多页，数据板块靠自带 tabs 不重复', () => {
    expect(SUB_SECTIONS.backtest.map(s => s.label)).toEqual(['批量回测', '报告库']);
    expect(SUB_SECTIONS.research.map(s => s.label)).toEqual(['研究工作台', 'AI 研究', 'AI 工程']);
    expect(SUB_SECTIONS.data).toBeUndefined();
    expect(SUB_SECTIONS.overview).toBeUndefined();
  });
});
```

测试文件首行 import 改为 `import { SECTIONS, SUB_SECTIONS, activeSectionId } from '@/lib/navSections';`。

注意：`/paper` 是 paper、`/paper-x` 不是（前缀必须整段匹配）；`/strategies` 与 `/strategies/...` 都归策略。

- [ ] **Step 2: 跑测试确认失败** — `cd frontend && npx vitest run tests/unit/navSections.spec.js`，预期 `Cannot find package '@/lib/navSections'` 或等价解析错误。

- [ ] **Step 3: 实现**

```js
// frontend/src/lib/navSections.js
/* 六板块导航（spec §6.2）：导航标签、路由锚点、路径→板块归属。纯数据零依赖。 */

export const SECTIONS = [
  { id: 'overview', label: '概览', path: '/' },
  { id: 'strategies', label: '策略', path: '/strategies' },
  { id: 'backtest', label: '回测', path: '/batch' },
  { id: 'paper', label: '实盘', path: '/paper' },
  { id: 'research', label: '研究', path: '/research' },
  { id: 'data', label: '数据', path: '/market-data' }
];

// 板块内页签（spec §6.2「三页保留，板块内标签切换」）：仅给报头一层渲染的多页板块；
// 数据板块的 MarketData/Layout.vue 自带 6 页签（计划 3 换肤），不在此重复。
export const SUB_SECTIONS = {
  backtest: [
    { id: 'batch', label: '批量回测', path: '/batch' },
    { id: 'reports', label: '报告库', path: '/reports' }
  ],
  research: [
    { id: 'workbench', label: '研究工作台', path: '/research' },
    { id: 'vibe', label: 'AI 研究', path: '/vibe' },
    { id: 'agent', label: 'AI 工程', path: '/agent' }
  ]
};

// 前缀表：以 '/' 结尾的前缀做 startsWith；否则要求整段相等或加 '/' 前缀。
// 旧 backtest 工作台路由（含 /backtests/:id redirect 入口）并入「策略」。
const PREFIX_MAP = [
  ['/strategies', 'strategies'],
  ['/backtest/', 'strategies'],
  ['/backtests/', 'strategies'],
  ['/batch', 'backtest'],
  ['/reports', 'backtest'],
  ['/paper', 'paper'],
  ['/research', 'research'],
  ['/vibe', 'research'],
  ['/agent', 'research'],
  ['/market-data', 'data'],
  ['/setup', 'data']
];

export function activeSectionId(path) {
  const p = String(path == null ? '' : path);
  if (p === '/') return 'overview';
  if (p === '') return null;
  for (const [prefix, id] of PREFIX_MAP) {
    if (prefix.endsWith('/')) {
      if (p.startsWith(prefix)) return id;
    } else if (p === prefix || p.startsWith(`${prefix}/`)) {
      return id;
    }
  }
  return null;
}
```

- [ ] **Step 4: 跑测试确认全绿**（含既有全量 `npx vitest run` 不破）。
- [ ] **Step 5: Commit** `feat(nav): 六板块导航常量与路径归属纯函数`

---

### Task 2: 概览拼装 `lib/overview.js` + 头版页 `OverviewHome.vue`

**Files:**
- Create: `frontend/src/lib/overview.js`
- Create: `frontend/src/pages/OverviewHome.vue`
- Test: `frontend/tests/unit/overview.spec.js`
- Test: `frontend/tests/unit/OverviewHome.spec.js`

- [ ] **Step 1: 写 lib 失败测试**

```js
// frontend/tests/unit/overview.spec.js
import {
  summarizeAccounts, accountReturnPctPoints, reportReturnPctPoints,
  formatPctPoints, formatMoney, shortTime, progressPercent
} from '@/lib/overview';

describe('summarizeAccounts', () => {
  it('空/非数组 → 全零', () => {
    expect(summarizeAccounts([])).toEqual({ count: 0, running: 0, totalValue: 0 });
    expect(summarizeAccounts(null)).toEqual({ count: 0, running: 0, totalValue: 0 });
  });
  it('求和 total_value、统计 running，缺 summary 的账户计入数量不计金额', () => {
    const acc = [
      { id: 1, summary: { total_value: 1000.5, running: true } },
      { id: 2, summary: { total_value: 500, running: false } },
      { id: 3 }
    ];
    expect(summarizeAccounts(acc)).toEqual({ count: 3, running: 1, totalValue: 1500.5 });
  });
  it('total_value 非数值按 0', () => {
    expect(summarizeAccounts([{ summary: { total_value: 'abc' } }]).totalValue).toBe(0);
  });
});

describe('收益单位分派（B1 红线）', () => {
  it('batch 报告 total_return 分数 ×100', () => {
    expect(reportReturnPctPoints({ source: 'batch', metrics: { total_return: 0.2706 } })).toBeCloseTo(27.06, 6);
  });
  it('paper 账户 summary.return_pct 百分点直显', () => {
    expect(accountReturnPctPoints({ summary: { return_pct: 27.06 } })).toBeCloseTo(27.06, 6);
  });
  it('缺 metrics/缺值 → null', () => {
    expect(reportReturnPctPoints({ source: 'job' })).toBeNull();
    expect(accountReturnPctPoints({})).toBeNull();
  });
});

describe('formatPctPoints', () => {
  it('正/负/零/null', () => {
    expect(formatPctPoints(2.5)).toEqual({ sign: 'up', text: '▲2.50%' });
    expect(formatPctPoints(-1.25)).toEqual({ sign: 'down', text: '▼1.25%' });
    expect(formatPctPoints(0)).toEqual({ sign: 'flat', text: '·0.00%' });
    expect(formatPctPoints(null)).toEqual({ sign: 'flat', text: '—' });
  });
});

describe('杂项格式化', () => {
  it('formatMoney：千分位，缺值 —', () => {
    expect(formatMoney(1234567.891)).toBe('1,234,567.89');
    expect(formatMoney(null)).toBe('—');
  });
  it('shortTime：ISO→MM-DD HH:mm，缺值 —', () => {
    expect(shortTime('2026-12-18T09:05:00')).toBe('12-18 09:05');
    expect(shortTime('')).toBe('—');
  });
  it('progressPercent：完成/总数取整夹紧，total 缺/0 → 0', () => {
    expect(progressPercent({ total: 8, completed: 3 })).toBe(38);
    expect(progressPercent({ total: 0, completed: 0 })).toBe(0);
    expect(progressPercent({ total: 4, completed: 9 })).toBe(100);
    expect(progressPercent(null)).toBe(0);
  });
});
```

- [ ] **Step 2: 确认失败** — `npx vitest run tests/unit/overview.spec.js`。
- [ ] **Step 3: 实现 lib**

```js
// frontend/src/lib/overview.js
/* 概览头版拼装纯函数（计划 2）。收益一律经 returnToPctPoints 分派（B1 事故红线），
 * 本文件是概览页唯一允许的数值出口；金额/时间格式沿用仓库既有先例
 * （PaperTrading.vue formatMoney、StrategyBatch.vue shortTime 同款行为）。 */
import { returnToPctPoints } from './returnUnits';

export function summarizeAccounts(accounts) {
  const list = Array.isArray(accounts) ? accounts : [];
  let totalValue = 0;
  let running = 0;
  for (const acct of list) {
    const s = acct && acct.summary;
    const value = Number(s && s.total_value);
    if (Number.isFinite(value)) totalValue += value;
    if (s && s.running === true) running += 1;
  }
  return { count: list.length, running, totalValue };
}

export function accountReturnPctPoints(acct) {
  const s = acct && acct.summary;
  return returnToPctPoints(s && s.return_pct, 'paper');
}

export function reportReturnPctPoints(item) {
  const source = item && item.source;
  const metrics = (item && item.metrics) || {};
  const raw = source === 'paper' ? metrics.return_pct : metrics.total_return;
  return returnToPctPoints(raw, source);
}

export function formatPctPoints(points) {
  if (points == null || !Number.isFinite(points)) return { sign: 'flat', text: '—' };
  if (points > 0) return { sign: 'up', text: `▲${points.toFixed(2)}%` };
  if (points < 0) return { sign: 'down', text: `▼${Math.abs(points).toFixed(2)}%` };
  return { sign: 'flat', text: '·0.00%' };
}

export function formatMoney(value) {
  const n = Number(value);
  if (!Number.isFinite(n)) return '—';
  return n.toLocaleString('zh-CN', { maximumFractionDigits: 2 });
}

export function shortTime(iso) {
  if (!iso) return '—';
  return String(iso).replace('T', ' ').slice(5, 16);
}

export function progressPercent(progress) {
  const total = Number(progress && progress.total);
  const completed = Number(progress && progress.completed);
  if (!Number.isFinite(total) || total <= 0) return 0;
  if (!Number.isFinite(completed) || completed <= 0) return 0;
  return Math.min(100, Math.round((completed / total) * 100));
}
```

- [ ] **Step 4: lib 测试全绿** — `npx vitest run tests/unit/overview.spec.js`。

- [ ] **Step 5: 写页面失败测试**

```js
// frontend/tests/unit/OverviewHome.spec.js
import { mount, flushPromises } from '@vue/test-utils';
import OverviewHome from '@/pages/OverviewHome.vue';
import { listAccounts } from '@/api/paper';
import { getProgress } from '@/api/batch';
import { fetchReportLibrary } from '@/api/report';
import { listStrategies } from '@/api/strategies';
import { listTasks } from '@/api/agent';

vi.mock('@/api/paper', () => ({ listAccounts: vi.fn() }));
vi.mock('@/api/batch', () => ({ getProgress: vi.fn() }));
vi.mock('@/api/report', () => ({ fetchReportLibrary: vi.fn() }));
vi.mock('@/api/strategies', () => ({ listStrategies: vi.fn() }));
vi.mock('@/api/agent', () => ({ listTasks: vi.fn() }));

const ROUTER_LINK_STUB = { props: ['to'], template: '<a :href="typeof to === \'string\' ? to : to.path"><slot /></a>' };

function okResponses() {
  listAccounts.mockResolvedValue({ accounts: [
    { id: 1, name: '测试账户A', summary: { total_value: 100000, return_pct: 3.2, running: true, last_run_status: 'success' } },
    { id: 2, name: '测试账户B', summary: { total_value: 50000, return_pct: -1.5, running: false, last_run_status: 'success' } }
  ] });
  getProgress.mockResolvedValue({ progress: { total: 10, completed: 4, succeeded: 3, failed: 1, current_name: '双均线v3', batch_running: true, status: 'running' } });
  fetchReportLibrary.mockResolvedValue({ ok: true, total: 42, items: [
    { report_key: 'batch:9', source: 'batch', id: 9, name: '沪深300轮动', strategy_name: '轮动', metrics: { total_return: 0.2706 }, created_at: '2026-12-18T08:00:00' }
  ] });
  listStrategies.mockResolvedValue({ total: 17, items: [] });
  listTasks.mockResolvedValue({ tasks: [
    { task_id: 't1', prompt: '排查因子库依赖', status: 'running', created_at: '2026-12-18T07:30:00' }
  ] });
}

function mountHome() {
  return mount(OverviewHome, {
    global: { stubs: { 'router-link': ROUTER_LINK_STUB } }
  });
}

describe('OverviewHome', () => {
  beforeEach(() => { vi.clearAllMocks(); okResponses(); });
  afterEach(() => { vi.useRealTimers(); });

  it('四个区块渲染真实数据与 ▲▼ 涨跌', async () => {
    const wrapper = mountHome();
    await flushPromises();
    const html = wrapper.html();
    expect(html).toContain('测试账户A');
    expect(html).toContain('▲3.20%');
    expect(html).toContain('▼1.50%');
    expect(html).toContain('沪深300轮动');
    expect(html).toContain('▲27.06%');
    expect(html).toContain('双均线v3');
    expect(html).toContain('排查因子库依赖');
    expect(html).toContain('40'); // 4/10 进度取整改为 40%
    expect(wrapper.find('.ov-progress-fill').attributes('style')).toContain('width: 40%');
  });

  it('单区块 API 失败只降级该区块：账户区出错误块，报告区照常', async () => {
    listAccounts.mockRejectedValue(new Error('boom'));
    const wrapper = mountHome();
    await flushPromises();
    expect(wrapper.find('#ov-block-accounts .error-block').exists()).toBe(true);
    expect(wrapper.find('#ov-block-reports').text()).toContain('沪深300轮动');
  });

  it('空数组渲染空态而非错误', async () => {
    listTasks.mockResolvedValue({ tasks: [] });
    const wrapper = mountHome();
    await flushPromises();
    expect(wrapper.find('#ov-block-tasks .error-block').exists()).toBe(false);
    expect(wrapper.find('#ov-block-tasks .empty-block').exists()).toBe(true);
  });

  it('batch_running 时 5s 轮询进度，停止后不再轮询', async () => {
    vi.useFakeTimers();
    const wrapper = mountHome();
    await flushPromises();
    expect(getProgress).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(5000);
    expect(getProgress).toHaveBeenCalledTimes(2);
    getProgress.mockResolvedValue({ progress: { total: 10, completed: 10, succeeded: 10, failed: 0, batch_running: false, status: 'done' } });
    await vi.advanceTimersByTimeAsync(5000);
    const callsAfterStop = getProgress.mock.calls.length;
    await vi.advanceTimersByTimeAsync(15000);
    expect(getProgress).toHaveBeenCalledTimes(callsAfterStop);
    wrapper.unmount();
  });
});
```

注：Step 1 的 `formatMoney` 断言与本页 KPI 展示金额格式一致即可；测试里 `expect(html).toContain('40')` 只是粗查，精确断言以 `.ov-progress-fill` 的 style 为准。

- [ ] **Step 6: 确认失败**（组件不存在）。
- [ ] **Step 7: 实现 OverviewHome.vue**

```vue
<!-- frontend/src/pages/OverviewHome.vue -->
<template>
  <div class="overview-home">
    <div class="ov-headline">
      <h1 class="ov-h1">概览</h1>
      <span class="ov-date">{{ todayLabel }}</span>
    </div>

    <section class="ov-kpis">
      <div class="ov-kpi">
        <span class="ov-kpi-label">模拟盘总市值</span>
        <span class="ov-kpi-value num">{{ accounts.error ? '—' : formatMoney(kpi.totalValue) }}</span>
      </div>
      <div class="ov-kpi">
        <span class="ov-kpi-label">运行中账户</span>
        <span class="ov-kpi-value num">{{ accounts.error ? '—' : kpi.running + ' / ' + kpi.count }}</span>
      </div>
      <div class="ov-kpi">
        <span class="ov-kpi-label">策略总数</span>
        <span class="ov-kpi-value num">{{ strategyTotal == null ? '—' : strategyTotal }}</span>
      </div>
      <div class="ov-kpi">
        <span class="ov-kpi-label">报告总数</span>
        <span class="ov-kpi-value num">{{ reports.error || reports.total == null ? '—' : reports.total }}</span>
      </div>
    </section>

    <section id="ov-block-accounts" class="ov-block">
      <div class="ov-block-head">
        <h2 class="ov-block-title">模拟盘</h2>
        <router-link class="ov-block-link" to="/paper">进入实盘 ›</router-link>
      </div>
      <div v-if="accounts.loading" class="ov-loading">载入中…</div>
      <div v-else-if="accounts.error" class="error-block">数据不可用 · <button type="button" class="ov-retry" @click="loadAccounts">重试</button></div>
      <ul v-else-if="accounts.items.length" class="ov-rows">
        <li v-for="acct in accounts.items.slice(0, 6)" :key="acct.id" class="ov-row">
          <router-link class="ov-row-link" :to="`/paper/${acct.id}`">
            <span class="ov-row-title">{{ acct.name }}</span>
            <span class="num ov-row-sub">{{ formatMoney(acct.summary && acct.summary.total_value) }}</span>
            <span class="num" :class="accountArrow(acct).sign">{{ accountArrow(acct).text }}</span>
          </router-link>
        </li>
      </ul>
      <div v-else class="empty-block">暂无模拟盘账户</div>
    </section>

    <section id="ov-block-progress" class="ov-block">
      <div class="ov-block-head">
        <h2 class="ov-block-title">批量任务</h2>
        <router-link class="ov-block-link" to="/batch">进入回测 ›</router-link>
      </div>
      <div v-if="progress.loading" class="ov-loading">载入中…</div>
      <div v-else-if="progress.error" class="error-block">数据不可用 · <button type="button" class="ov-retry" @click="loadProgress">重试</button></div>
      <div v-else>
        <div class="ov-progress-track">
          <div class="ov-progress-fill" :style="{ width: pct + '%' }"></div>
        </div>
        <p class="ov-row-sub num">
          {{ progressDone }} / {{ progressTotal }}
          <span> · 成 {{ progressSucceeded }} 败 {{ progressFailed }}</span>
          <span v-if="progressCurrentName"> · 当前 {{ progressCurrentName }}</span>
        </p>
      </div>
    </section>

    <section id="ov-block-reports" class="ov-block">
      <div class="ov-block-head">
        <h2 class="ov-block-title">最新报告</h2>
        <router-link class="ov-block-link" to="/reports">报告库 ›</router-link>
      </div>
      <div v-if="reports.loading" class="ov-loading">载入中…</div>
      <div v-else-if="reports.error" class="error-block">数据不可用 · <button type="button" class="ov-retry" @click="loadReports">重试</button></div>
      <ul v-else-if="reports.items.length" class="ov-rows">
        <li v-for="item in reports.items" :key="item.report_key" class="ov-row">
          <router-link class="ov-row-link" :to="`/reports/${item.source}/${item.id}`">
            <span class="ov-row-title">{{ item.name || item.strategy_name || item.id }}</span>
            <span class="ov-row-sub">{{ sourceLabel(item.source) }}</span>
            <span class="num" :class="reportArrow(item).sign">{{ reportArrow(item).text }}</span>
            <span class="num ov-row-sub">{{ shortTime(item.created_at) }}</span>
          </router-link>
        </li>
      </ul>
      <div v-else class="empty-block">暂无报告</div>
    </section>

    <section id="ov-block-tasks" class="ov-block">
      <div class="ov-block-head">
        <h2 class="ov-block-title">Agent 任务</h2>
        <router-link class="ov-block-link" to="/agent">进入研究 ›</router-link>
      </div>
      <div v-if="tasks.loading" class="ov-loading">载入中…</div>
      <div v-else-if="tasks.error" class="error-block">数据不可用 · <button type="button" class="ov-retry" @click="loadTasks">重试</button></div>
      <ul v-else-if="tasks.items.length" class="ov-rows">
        <li v-for="task in tasks.items" :key="task.task_id" class="ov-row">
          <router-link class="ov-row-link" to="/agent">
            <span class="ov-row-title">{{ clipPrompt(task.prompt) }}</span>
            <span class="ov-row-sub">{{ taskStatusLabel(task.status) }}</span>
            <span class="num ov-row-sub">{{ shortTime(task.created_at) }}</span>
          </router-link>
        </li>
      </ul>
      <div v-else class="empty-block">暂无 Agent 任务</div>
    </section>
  </div>
</template>

<script>
import { listAccounts } from '@/api/paper';
import { getProgress } from '@/api/batch';
import { fetchReportLibrary } from '@/api/report';
import { listStrategies } from '@/api/strategies';
import { listTasks } from '@/api/agent';
import {
  summarizeAccounts, accountReturnPctPoints, reportReturnPctPoints,
  formatPctPoints, formatMoney, shortTime, progressPercent
} from '@/lib/overview';

const SOURCE_LABEL = { batch: '批量', job: '单次', paper: '模拟盘' };
const AGENT_STATUS_LABEL = {
  running: '执行中', completed: '已完成', failed: '失败',
  cancelled: '已取消', interrupted: '已中断'
};
const PROGRESS_POLL_MS = 5000;

export default {
  name: 'OverviewHome',
  data() {
    return {
      accounts: { loading: true, error: false, items: [] },
      progress: { loading: true, error: false, data: null },
      reports: { loading: true, error: false, items: [], total: null },
      tasks: { loading: true, error: false, items: [] },
      strategyTotal: null,
      pollTimer: null
    };
  },
  computed: {
    todayLabel() {
      return new Date().toLocaleDateString('zh-CN', {
        year: 'numeric', month: 'long', day: 'numeric', weekday: 'long'
      });
    },
    kpi() { return summarizeAccounts(this.accounts.items); },
    pct() { return progressPercent(this.progress.data); },
    progressDone() { return (this.progress.data && this.progress.data.completed) || 0; },
    progressTotal() { return (this.progress.data && this.progress.data.total) || 0; },
    progressSucceeded() { return (this.progress.data && this.progress.data.succeeded) || 0; },
    progressFailed() { return (this.progress.data && this.progress.data.failed) || 0; },
    progressCurrentName() { return (this.progress.data && this.progress.data.current_name) || ''; }
  },
  mounted() {
    this.loadAccounts();
    this.loadProgress();
    this.loadReports();
    this.loadTasks();
    this.loadStrategyTotal();
  },
  beforeUnmount() { this.stopPolling(); },
  methods: {
    formatMoney,
    shortTime,
    sourceLabel(source) { return SOURCE_LABEL[source] || source || '—'; },
    taskStatusLabel(status) { return AGENT_STATUS_LABEL[status] || status || '—'; },
    clipPrompt(prompt) {
      const text = String(prompt || '').replace(/\s+/g, ' ').trim();
      return text.length > 40 ? `${text.slice(0, 40)}…` : text || '—';
    },
    accountArrow(acct) { return formatPctPoints(accountReturnPctPoints(acct)); },
    reportArrow(item) { return formatPctPoints(reportReturnPctPoints(item)); },
    async loadAccounts() {
      this.accounts = { ...this.accounts, loading: true };
      try {
        const res = await listAccounts();
        this.accounts = { loading: false, error: false, items: (res && res.accounts) || [] };
      } catch (err) {
        this.accounts = { loading: false, error: true, items: [] };
      }
    },
    async loadProgress() {
      this.progress = { ...this.progress, loading: true };
      try {
        const res = await getProgress();
        const data = (res && res.progress) || {};
        this.progress = { loading: false, error: false, data };
        if (data.batch_running === true) this.startPolling();
        else this.stopPolling();
      } catch (err) {
        this.progress = { loading: false, error: true, data: null };
        this.stopPolling();
      }
    },
    async loadReports() {
      this.reports = { ...this.reports, loading: true };
      try {
        const res = await fetchReportLibrary({ limit: 6 });
        this.reports = {
          loading: false, error: false,
          items: (res && res.items) || [], total: (res && res.total) || 0
        };
      } catch (err) {
        this.reports = { loading: false, error: true, items: [], total: null };
      }
    },
    async loadTasks() {
      this.tasks = { ...this.tasks, loading: true };
      try {
        const res = await listTasks(5);
        this.tasks = { loading: false, error: false, items: (res && res.tasks) || [] };
      } catch (err) {
        this.tasks = { loading: false, error: true, items: [] };
      }
    },
    async loadStrategyTotal() {
      try {
        const res = await listStrategies({ limit: 1 });
        this.strategyTotal = (res && res.total) || 0;
      } catch (err) {
        this.strategyTotal = null;
      }
    },
    startPolling() {
      if (this.pollTimer) return;
      this.pollTimer = setInterval(() => { this.loadProgress(); }, PROGRESS_POLL_MS);
    },
    stopPolling() {
      if (this.pollTimer) { clearInterval(this.pollTimer); this.pollTimer = null; }
    }
  }
};
</script>

<style>
.overview-home {
  max-width: 1080px;
  display: flex;
  flex-direction: column;
  gap: var(--sp-4);
}
.ov-headline {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  border-bottom: var(--rule-w) solid var(--rule);
  padding-bottom: var(--sp-2);
}
.ov-h1 {
  font-family: var(--font-display);
  font-size: var(--fs-title);
  font-weight: 700;
  margin: 0;
  color: var(--ink);
}
.ov-date { font-size: var(--fs-meta); color: var(--ink-3); }
.ov-kpis {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(160px, 1fr));
  gap: 1px;
  background: var(--hairline);
  border: 1px solid var(--hairline);
}
.ov-kpi {
  background: var(--surface);
  padding: var(--sp-3);
  display: flex;
  flex-direction: column;
  gap: var(--sp-1);
}
.ov-kpi-label { font-size: var(--fs-meta); color: var(--ink-3); letter-spacing: 1px; }
.ov-kpi-value { font-size: var(--fs-title); font-weight: 700; color: var(--ink); }
.ov-block { border-top: 1px solid var(--hairline); padding-top: var(--sp-3); }
.ov-block-head { display: flex; align-items: baseline; justify-content: space-between; margin-bottom: var(--sp-2); }
.ov-block-title {
  font-family: var(--font-display);
  font-size: var(--fs-lead);
  font-weight: 700;
  margin: 0;
  color: var(--ink);
}
.ov-block-link { font-size: var(--fs-meta); color: var(--ink-2); text-decoration: none; }
.ov-block-link:hover { color: var(--ink); }
.ov-loading { font-size: var(--fs-body); color: var(--ink-3); }
.ov-retry {
  border: 1px solid var(--hairline);
  background: var(--surface);
  color: var(--ink);
  font-size: var(--fs-meta);
  padding: 2px 8px;
  cursor: pointer;
}
.ov-rows { list-style: none; margin: 0; padding: 0; }
.ov-row { border-bottom: 1px solid var(--hairline); }
.ov-row:last-child { border-bottom: 0; }
.ov-row-link {
  display: flex;
  align-items: baseline;
  gap: var(--sp-3);
  padding: var(--sp-2) 0;
  text-decoration: none;
  color: var(--ink);
  font-size: var(--fs-body);
}
.ov-row-link:hover .ov-row-title { text-decoration: underline; }
.ov-row-title { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.ov-row-sub { color: var(--ink-3); font-size: var(--fs-meta); }
.ov-progress-track { height: 6px; border: 1px solid var(--hairline); background: var(--surface-2); }
.ov-progress-fill { height: 100%; background: var(--rule); }
</style>
```

- [ ] **Step 8: 页面测试全绿** — `npx vitest run tests/unit/OverviewHome.spec.js`，再全量 `npx vitest run` + `npm run lint`。
- [ ] **Step 9: Commit** `feat(overview): 概览头版页（区块独立加载+降级，收益统一走 returnToPctPoints）`

注：本任务后 `/` 仍指向旧初始化页，OverviewHome 尚未挂载到路由——属预期，Task 3 接线。

---

### Task 3: 初始化守卫 `lib/initStatus.js` + 路由接线（`/`→概览、`/setup/init`）

**Files:**
- Create: `frontend/src/lib/initStatus.js`
- Modify: `frontend/src/router/index.js`
- Modify: `frontend/src/components/ExperimentalFeatures.vue`（两处 replace 目标）
- Modify: `frontend/tests/unit/ExperimentalFeatures.spec.js`（跳转名断言）
- Test: `frontend/tests/unit/initStatus.spec.js`

- [ ] **Step 1: 写守卫失败测试**

```js
// frontend/tests/unit/initStatus.spec.js
import { createInitGuard, isBundleReady, isInitKnownReady, markInitReady, __resetInitStatusForTest } from '@/lib/initStatus';
import router from '@/router';

describe('isBundleReady', () => {
  it('仅 status === ready 为真', () => {
    expect(isBundleReady({ status: 'ready' })).toBe(true);
    expect(isBundleReady({ status: 'downloading' })).toBe(false);
    expect(isBundleReady(null)).toBe(false);
  });
});

describe('initGuard（仅拦 /）', () => {
  beforeEach(() => __resetInitStatusForTest());

  it('未初始化访问概览 → 跳 /setup/init（system-init）', async () => {
    const fetchStatus = vi.fn().mockResolvedValue({ status: 'downloading' });
    const guard = createInitGuard({ fetchStatus });
    expect(await guard({ name: 'overview-home' })).toEqual({ name: 'system-init' });
    expect(fetchStatus).toHaveBeenCalledTimes(1);
  });

  it('已就绪 → 放行且缓存，第二次不再请求', async () => {
    const fetchStatus = vi.fn().mockResolvedValue({ status: 'ready' });
    const guard = createInitGuard({ fetchStatus });
    expect(await guard({ name: 'overview-home' })).toBe(true);
    expect(await guard({ name: 'overview-home' })).toBe(true);
    expect(fetchStatus).toHaveBeenCalledTimes(1);
    expect(isInitKnownReady()).toBe(true);
  });

  it('接口不可达 → 放行概览（避免死锁，概览各区块自带错误块）', async () => {
    const guard = createInitGuard({ fetchStatus: vi.fn().mockRejectedValue(new Error('net down')) });
    expect(await guard({ name: 'overview-home' })).toBe(true);
  });

  it('非概览路由不检查', async () => {
    const fetchStatus = vi.fn();
    const guard = createInitGuard({ fetchStatus });
    expect(await guard({ name: 'paper' })).toBe(true);
    expect(fetchStatus).not.toHaveBeenCalled();
  });

  it('markInitReady 后守卫直通', async () => {
    markInitReady();
    const fetchStatus = vi.fn();
    const guard = createInitGuard({ fetchStatus });
    expect(await guard({ name: 'overview-home' })).toBe(true);
    expect(fetchStatus).not.toHaveBeenCalled();
  });
});

describe('路由表接线', () => {
  it('/ = overview-home，/setup/init = system-init，旧 URL 不动', () => {
    expect(router.resolve('/').name).toBe('overview-home');
    expect(router.resolve('/setup/init').name).toBe('system-init');
    expect(router.resolve('/strategies').name).toBe('strategies');
    expect(router.resolve('/reports/batch/9').name).toBe('unified-report');
    expect(router.resolve('/market-data/packages').name).toBe('market-data-packages');
    expect(router.resolve('/totally-unknown').name).toBe('overview-home'); // catch-all 仍指 /
  });
});
```

（**Task 3 执行勘误**：vue-router 4.6.4 `resolve()` 不跟随 redirect 且 catch-all 无名，原断言不可满足；实现落地为断言匹配记录 `redirect === '/'`，语义等价更强，已经规格审实测认定。）

- [ ] **Step 2: 确认失败**（`Cannot find module '@/lib/initStatus'`）。
- [ ] **Step 3: 实现 initStatus**

```js
// frontend/src/lib/initStatus.js
/* 初始化状态（沿用计划 1 前的唯一就绪源 GET /api/system/bundle-status）。
 * 后端无独立「init 完成」持久标志（已核实），就绪 = bundle status==='ready'。
 * 模块级缓存在页面刷新后自然重置（重新探一次，成本 1 个 GET）。 */
import axiosInstance from '@/utils/axios';
import { API_BASE_URL } from '@/config/api';

let knownReady = null;

export async function fetchBundleStatus() {
  const res = await axiosInstance.get(`${API_BASE_URL}/api/system/bundle-status`, { timeout: 5000 });
  return res.data;
}

export function isBundleReady(payload) {
  return Boolean(payload) && payload.status === 'ready';
}

export function isInitKnownReady() { return knownReady === true; }
export function markInitReady() { knownReady = true; }
export function __resetInitStatusForTest() { knownReady = null; }

export function createInitGuard({ fetchStatus = fetchBundleStatus, isReady = isBundleReady } = {}) {
  return async function initGuard(to) {
    if (to.name !== 'overview-home' || knownReady === true) return true;
    let payload;
    try {
      payload = await fetchStatus();
    } catch (err) {
      return true;
    }
    if (isReady(payload)) {
      knownReady = true;
      return true;
    }
    return { name: 'system-init' };
  };
}
```

- [ ] **Step 4: 路由改造**。`router/index.js` 三处：
  1. 懒加载别名区（:5-8 现有 `SystemInit` 别名旁）加：`const OverviewHome = () => import('@/pages/OverviewHome.vue');`（沿用文件现有别名风格；若文件是行内箭头函数式 import 则同式）。
  2. 路由表：原 `/` 条目（name `system-init`）替换为两条：

```js
{ path: '/', name: 'overview-home', component: OverviewHome },
{ path: '/setup/init', name: 'system-init', component: SystemInit },
```

  3. `export default router` 前加：

```js
import { createInitGuard } from '@/lib/initStatus';
// 未初始化只拦 /（概览）；其余路由放行，避免后端故障时全站锁死
router.beforeEach(createInitGuard());
```

（import 移到文件顶部 import 区。）

- [ ] **Step 5: ExperimentalFeatures 跳转改概览**：`:63` 与 `:145` 两处 `await this.$router.replace({ name: 'market-data-overview' });` 均改为：

```js
markInitReady();
await this.$router.replace({ name: 'overview-home' });
```

顶部 import 区加 `import { markInitReady } from '@/lib/initStatus';`。

- [ ] **Step 6: 同步既有 spec**：`tests/unit/ExperimentalFeatures.spec.js:45` 断言改为 `expect(replaceSpy).toHaveBeenCalledWith({ name: 'overview-home' });`。

- [ ] **Step 7: 全量绿** — `npx vitest run`（新 initStatus.spec + 改后 ExperimentalFeatures.spec + 全库不破）+ `npm run lint`。
- [ ] **Step 8: Commit** `feat(router): / 切概览头版，初始化迁 /setup/init + bundle-status 守卫（不可达放行）`

---

### Task 4: 变量桥 `legacy-vars.css` + `MastHead.vue` + App.vue 重写

**Files:**
- Create: `frontend/src/theme/legacy-vars.css`
- Modify: `frontend/src/main.js`
- Create: `frontend/src/components/MastHead.vue`
- Modify: `frontend/src/App.vue`（整文件重写）
- Test: `frontend/tests/unit/MastHead.spec.js`

- [ ] **Step 1: 写 MastHead 失败测试**

```js
// frontend/tests/unit/MastHead.spec.js
import { mount } from '@vue/test-utils';
import MastHead from '@/components/MastHead.vue';
import { __resetThemeForTest } from '@/theme/useTheme';

const ROUTER_LINK_STUB = { props: ['to'], template: '<a :href="to"><slot /></a>' };

function mountHead(path) {
  return mount(MastHead, {
    global: {
      stubs: { 'router-link': ROUTER_LINK_STUB },
      mocks: { $route: { path }, $router: { push: vi.fn() } }
    }
  });
}

describe('MastHead', () => {
  afterEach(() => { __resetThemeForTest(); localStorage.clear(); });

  it('品牌文案 + 六板块链接', () => {
    const wrapper = mountHead('/');
    const text = wrapper.text();
    expect(text).toContain('子午');
    expect(text).toContain('MERIDIAN');
    expect(text).toContain('量化研究台');
    const links = wrapper.findAll('.mast-link');
    expect(links).toHaveLength(6);
    expect(links.map(l => l.text())).toEqual(['概览', '策略', '回测', '实盘', '研究', '数据']);
  });

  it.each([
    ['/reports/batch/9', '回测'],
    ['/vibe', '研究'],
    ['/setup/init', '数据'],
    ['/backtest/history', '策略'],
  ])('%s 时高亮「%s」', (path, label) => {
    const wrapper = mountHead(path);
    const active = wrapper.findAll('.mast-link.is-active');
    expect(active).toHaveLength(1);
    expect(active.at(0).text()).toBe(label);
  });

  it('主题开关三态循环：点击写穿 localStorage', async () => {
    localStorage.setItem('meridian.theme', 'day');
    const wrapper = mountHead('/');
    const btn = wrapper.find('.theme-toggle');
    expect(btn.text()).toContain('白昼');
    await btn.trigger('click');
    expect(localStorage.getItem('meridian.theme')).toBe('night');
    expect(wrapper.find('.theme-toggle').text()).toContain('黑夜');
    await btn.trigger('click');
    expect(localStorage.getItem('meridian.theme')).toBe('auto');
    expect(wrapper.find('.theme-toggle').text()).toContain('自动');
  });

  it('板块内页签：研究板块渲染三页签且高亮当前页，单页板块无页签行', () => {
    const research = mountHead('/vibe');
    const subs = research.findAll('.mast-sublink');
    expect(subs).toHaveLength(3);
    expect(subs.map(s => s.text())).toEqual(['研究工作台', 'AI 研究', 'AI 工程']);
    expect(research.find('.mast-sublink.is-current').text()).toBe('AI 研究');
    const nested = mountHead('/batch/strategies/3');
    expect(nested.find('.mast-sublink.is-current').text()).toBe('批量回测');
    expect(mountHead('/strategies').find('.mast-sub').exists()).toBe(false);
    expect(mountHead('/market-data').find('.mast-sub').exists()).toBe(false);
  });

  it('⌘K 徽标 emit open-palette；品牌点击回概览', async () => {
    const wrapper = mountHead('/paper/3');
    await wrapper.find('.palette-chip').trigger('click');
    expect(wrapper.emitted('open-palette')).toHaveLength(1);
    await wrapper.find('.brand').trigger('click');
    // $router.push 由 mock 断言：品牌导航到 /
    expect(wrapper.vm.$router.push).toHaveBeenCalledWith('/');
  });
});
```

- [ ] **Step 2: 确认失败**。
- [ ] **Step 3: 实现 MastHead.vue**

```vue
<!-- frontend/src/components/MastHead.vue -->
<template>
  <header class="masthead">
    <button class="brand" type="button" @click="$router.push('/')">
      <span class="brand-cn">子午</span>
      <span class="brand-en">MERIDIAN</span>
      <span class="brand-sub">量化研究台</span>
    </button>

    <nav class="mast-nav" aria-label="板块导航">
      <router-link
        v-for="section in sections"
        :key="section.id"
        :to="section.path"
        class="mast-link"
        :class="{ 'is-active': section.id === activeId }"
      >{{ section.label }}</router-link>
    </nav>

    <div v-if="subLinks.length" class="mast-sub">
      <router-link
        v-for="sub in subLinks"
        :key="sub.id"
        :to="sub.path"
        class="mast-sublink"
        :class="{ 'is-current': isSubCurrent(sub.path) }"
      >{{ sub.label }}</router-link>
    </div>

    <div class="mast-tools">
      <button class="tool-chip palette-chip" type="button" aria-label="打开命令面板" @click="$emit('open-palette')">⌘K</button>
      <button class="tool-chip theme-toggle" type="button" :aria-label="`主题模式：${modeLabel}，点击循环切换`" @click="cycleTheme()">
        <span class="theme-glyph" aria-hidden="true">{{ modeGlyph }}</span>
        <span>{{ modeLabel }}</span>
      </button>
    </div>
  </header>
</template>

<script>
import { SECTIONS, SUB_SECTIONS, activeSectionId } from '@/lib/navSections';
import { useTheme } from '@/theme/useTheme';

export default {
  name: 'MastHead',
  emits: ['open-palette'],
  setup() {
    const { mode, cycle } = useTheme();
    return { sections: SECTIONS, mode, cycleTheme: cycle };
  },
  computed: {
    activeId() { return activeSectionId(this.$route.path); },
    subLinks() { return SUB_SECTIONS[this.activeId] || []; },
    modeGlyph() {
      if (this.mode === 'day') return '☀';
      if (this.mode === 'night') return '☾';
      return '◐';
    },
    modeLabel() {
      if (this.mode === 'day') return '白昼';
      if (this.mode === 'night') return '黑夜';
      return '自动';
    }
  },
  methods: {
    isSubCurrent(path) {
      const current = String(this.$route.path || '');
      return current === path || current.startsWith(`${path}/`);
    }
  }
};
</script>

<style>
.masthead {
  position: sticky;
  top: 0;
  z-index: 120;
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  column-gap: var(--sp-4);
  row-gap: var(--sp-1);
  padding: var(--sp-2) var(--sp-3);
  background: var(--surface);
  border-bottom: var(--rule-w) solid var(--rule);
}
.mast-sub {
  flex: 0 0 100%;
  order: 3;
  display: flex;
  gap: var(--sp-3);
  border-top: 1px solid var(--hairline);
  padding-top: var(--sp-1);
}
.mast-sublink {
  font-size: var(--fs-meta);
  color: var(--ink-3);
  text-decoration: none;
}
.mast-sublink:hover { color: var(--ink); }
.mast-sublink.is-current { color: var(--ink); font-weight: 700; }
.brand {
  border: 0;
  background: transparent;
  cursor: pointer;
  padding: 0;
  display: inline-flex;
  align-items: baseline;
  gap: var(--sp-2);
  color: var(--ink);
}
.brand-cn { font-family: var(--font-display); font-size: var(--fs-title); font-weight: 700; letter-spacing: 2px; }
.brand-en { font-size: var(--fs-meta); font-weight: 700; letter-spacing: 3px; color: var(--ink-2); }
.brand-sub { font-size: var(--fs-meta); color: var(--ink-3); }
.mast-nav { flex: 1; display: flex; align-items: baseline; gap: var(--sp-3); overflow-x: auto; }
.mast-link {
  position: relative;
  white-space: nowrap;
  text-decoration: none;
  font-size: var(--fs-body);
  color: var(--ink-2);
  padding: var(--sp-1) 0;
}
.mast-link:hover { color: var(--ink); }
.mast-link.is-active { color: var(--ink); font-weight: 700; }
.mast-link.is-active::after {
  content: '';
  position: absolute;
  left: 0;
  right: 0;
  bottom: -3px;
  height: var(--rule-w);
  background: var(--rule);
}
.mast-tools { display: inline-flex; align-items: center; gap: var(--sp-2); }
.tool-chip {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  border: 1px solid var(--hairline);
  background: var(--surface);
  color: var(--ink-2);
  font-size: var(--fs-meta);
  padding: 3px 8px;
  cursor: pointer;
}
.tool-chip:hover { color: var(--ink); border-color: var(--ink-3); }
.theme-glyph { font-size: var(--fs-body); line-height: 1; }
@media (max-width: 900px) {
  .brand-sub, .brand-en { display: none; }
  .masthead { gap: var(--sp-3); }
}
</style>
```

（mode 是 readonly ref，经 setup 返回后模板自动解包；点击 `cycleTheme()` → `useTheme().cycle()` → 引擎写穿 localStorage 并广播。）

- [ ] **Step 4: MastHead 测试全绿** — `npx vitest run tests/unit/MastHead.spec.js`。

- [ ] **Step 5: 变量桥 legacy-vars.css**（台账项收口：旧页依赖 `--accent/--text-*` 等变量名，直接从 App.vue `:root` 删除会全站裸奔；本桥把可语义映射的先接到 Meridian 令牌上使旧页在黑夜下也可读，彩色 accent 保留到计划 3 换肤时连桥一起删）

```css
/* frontend/src/theme/legacy-vars.css
 * 过渡变量桥（计划 1 台账项，计划 3 换肤后整体删除本文件与 main.js 引用）。
 * 旧页面仍引用旧变量名；可语义对应灰阶令牌的先接令牌，保证两主题可读。
 * 禁止在此定义 --surface/--surface-2/--ink 系/--hairline/--rule/--canvas
 * （那是 tokens.css 的专属领地，themeTokens.spec 守着的）。
 * Task 4 执行勘误：原写 "--ink*/..." 的 */ 会提前终止 CSS 注释炸 postcss build，已改措辞。
 * --accent 系彩色是过渡期唯一豁免，随计划 3 消灭。 */
:root {
  --bg: var(--surface-2);
  --text-primary: var(--ink);
  --text-secondary: var(--ink-2);
  --text-tertiary: var(--ink-3);
  --border: var(--hairline);
  --border-light: var(--hairline);
  --success: #10b981;
  --success-soft: #d1fae5;
  --warning: #f59e0b;
  --warning-soft: #fef3c7;
  --danger: #ef4444;
  --danger-soft: #fee2e2;
  --shadow-sm: 0 1px 3px rgba(15, 23, 42, 0.08);
  --shadow-md: 0 4px 12px rgba(15, 23, 42, 0.1);
  --shadow-lg: 0 10px 30px rgba(15, 23, 42, 0.12);
  --radius-sm: 8px;
  --radius-md: 12px;
  --radius-lg: 16px;
  --transition-fast: 0.15s cubic-bezier(0.4, 0, 0.2, 1);
  --transition-base: 0.2s cubic-bezier(0.4, 0, 0.2, 1);
  --transition-slow: 0.3s cubic-bezier(0.4, 0, 0.2, 1);
}
html[data-theme='day'] {
  --accent: #1f6feb;
  --accent-hover: #1a5cd7;
  --accent-soft: #eaf2ff;
  --accent-softer: #f4f8ff;
}
html[data-theme='night'] {
  --accent: #91b8ff;
  --accent-hover: #b4ccff;
  --accent-soft: #1c2a44;
  --accent-softer: #141d30;
}
```

`main.js` 在 `import './theme/global.css';` 之后加一行 `import './theme/legacy-vars.css';`（保持 tokens → global → legacy 顺序）。

- [ ] **Step 6: 重写 App.vue**（整文件替换；`:root` 旧变量块、顶栏样式、侧栏样式全部移除——ledger 完成项；`*`/`html/body/#app`/body 背景由计划 1 global.css 承担，若 global.css 缺 `html, body, #app` 的 margin/min-height reset 则把该段并入 global.css 而不是留在 App.vue）

```vue
<!-- frontend/src/App.vue -->
<template>
  <div class="app-shell">
    <MastHead @open-palette="paletteOpen = true" />
    <main class="app-main">
      <ResearchNotebook v-show="isResearchWorkbenchRoute" />
      <router-view v-if="!isResearchWorkbenchRoute" />
    </main>
  </div>
</template>

<script>
import MastHead from '@/components/MastHead.vue';
import ResearchNotebook from '@/pages/ResearchNotebook.vue';

export default {
  name: 'App',
  components: { MastHead, ResearchNotebook },
  data() {
    return { paletteOpen: false };
  },
  computed: {
    isResearchWorkbenchRoute() {
      return String(this.$route.path || '') === '/research';
    }
  }
};
</script>

<style>
.app-shell {
  min-height: 100vh;
  display: flex;
  flex-direction: column;
}
.app-main {
  flex: 1;
  min-width: 0;
  padding: var(--sp-3);
  display: flex;
  flex-direction: column;
}
@media (max-width: 900px) {
  .app-main { padding: var(--sp-2); }
}
</style>
```

⚠ 必须保留的既有机制：`ResearchNotebook` 常驻保活（v-show + router-view v-if）。旧侧栏承载的 `/backtest/*` 页面失去侧栏属预期（其入口 redirect 已并入「策略」板块，页面本身照常渲染）。

- [ ] **Step 7: 全量绿 + 构建** — `npx vitest run` && `npm run lint` && `npm run build`。人工快速确认：`grep -rn "top-nav\|sidebar-link" frontend/src/App.vue` 无残留；`grep -rn "legacy-app-logo" frontend/src/App.vue` 无残留（报头改纯排版品牌，logo 图片资产留到计划 4 统一处理）。
- [ ] **Step 8: Commit** `feat(shell): 报头 MastHead 取代旧顶栏/侧栏，:root 旧变量迁入 legacy-vars 过渡桥`

---

### Task 5: ⌘K 命令面板 `lib/commands.js` + `CommandPalette.vue` + 全局快捷键

**Files:**
- Create: `frontend/src/lib/commands.js`
- Create: `frontend/src/components/CommandPalette.vue`
- Modify: `frontend/src/App.vue`
- Test: `frontend/tests/unit/commands.spec.js`
- Test: `frontend/tests/unit/CommandPalette.spec.js`

- [ ] **Step 1: 写 commands 纯函数失败测试**

```js
// frontend/tests/unit/commands.spec.js
import { buildCommandItems, filterCommands } from '@/lib/commands';

const strategies = [
  { id: 's1', name: '双均线策略', classification: 'runnable' },
  { id: 's2', name: '轮动 v2', classification: 'needs_review' }
];
const reports = [
  { report_key: 'batch:9', source: 'batch', id: 9, name: '沪深300轮动', strategy_name: '轮动' },
  { report_key: 'paper:3', source: 'paper', id: 3, name: null, strategy_name: '模拟盘C' }
];

describe('buildCommandItems', () => {
  it('页面/策略/报告三组，路由目标正确', () => {
    const items = buildCommandItems({ strategies, reports });
    const pages = items.filter(i => i.group === '页面');
    expect(pages.length).toBeGreaterThanOrEqual(8); // 6 板块 + 初始化向导 + 报告库
    expect(pages.find(p => p.label === '初始化向导').path).toBe('/setup/init');
    const strat = items.find(i => i.id === 'strategy:s1');
    expect(strat.path).toBe('/strategies/s1/edit');
    const rep = items.find(i => i.id === 'report:paper:3');
    expect(rep.path).toBe('/reports/paper/3');
    expect(rep.label).toBe('模拟盘C'); // name 缺失回落 strategy_name
  });
});

describe('filterCommands', () => {
  it('空串返回前 20 条', () => {
    const items = buildCommandItems({ strategies, reports });
    expect(filterCommands(items, '').length).toBeLessThanOrEqual(20);
    expect(filterCommands(items, '').length).toBeGreaterThan(0);
  });
  it('大小写不敏感子串匹配标签与路由', () => {
    const items = buildCommandItems({ strategies, reports });
    expect(filterCommands(items, '双均').map(i => i.label)).toContain('双均线策略');
    expect(filterCommands(items, 'SETUP').map(i => i.path)).toContain('/setup/init');
    expect(filterCommands(items, '模拟盘C').map(i => i.label)).toEqual(['模拟盘C']); // name 缺失回落 strategy_name 后可检索
    expect(filterCommands(items, 'zzzz不存在')).toHaveLength(0);
  });
  it('结果上限 20', () => {
    const many = Array.from({ length: 50 }, (_, i) => ({ id: `x${i}`, group: '策略', label: `策略${i}`, hint: 'h', path: `/${i}` }));
    expect(filterCommands(many, '策略')).toHaveLength(20);
  });
});
```

- [ ] **Step 2: 确认失败**。
- [ ] **Step 3: 实现 commands.js**

```js
// frontend/src/lib/commands.js
/* ⌘K 命令源拼装与过滤（纯函数）。页面组来自六板块 + 两个补充入口；
 * 策略/报告来自既有列表 API 的一次性快照（调用方负责拉取与缓存）。 */
import { SECTIONS } from './navSections';

const EXTRA_PAGES = [
  { id: 'page:/reports', group: '页面', label: '报告库', hint: '/reports', path: '/reports' },
  { id: 'page:/setup/init', group: '页面', label: '初始化向导', hint: '/setup/init', path: '/setup/init' }
];

const RESULT_LIMIT = 20;

export function buildCommandItems({ strategies = [], reports = [] } = {}) {
  const pages = SECTIONS.map(s => ({
    id: `page:${s.path}`, group: '页面', label: s.label, hint: s.path, path: s.path
  })).concat(EXTRA_PAGES);
  const strategyItems = strategies.map(s => ({
    id: `strategy:${s.id}`, group: '策略', label: s.name || s.id,
    hint: `策略 · ${s.classification || '未知'}`, path: `/strategies/${s.id}/edit`
  }));
  const reportItems = reports.map(r => ({
    id: `report:${r.report_key}`, group: '报告',
    label: r.name || r.strategy_name || String(r.id),
    hint: `报告 · ${r.source}`, path: `/reports/${r.source}/${r.id}`
  }));
  return pages.concat(strategyItems, reportItems);
}

export function filterCommands(items, query) {
  const list = Array.isArray(items) ? items : [];
  const q = String(query == null ? '' : query).trim().toLowerCase();
  const matched = q
    ? list.filter(i => `${i.label} ${i.hint}`.toLowerCase().includes(q))
    : list;
  return matched.slice(0, RESULT_LIMIT);
}
```

跳转目标核对步：实施时打开 `pages/StrategiesIndex.vue` 找行点击的目标路由，若不是 `/strategies/:id/edit` 则以其为准并同步 commands.spec 断言（报告组 `Reports/:source/:id` 已核实 = `unified-report`）。

- [ ] **Step 4: commands 测试全绿**。
- [ ] **Step 5: 写面板组件失败测试**

```js
// frontend/tests/unit/CommandPalette.spec.js
import { mount, flushPromises } from '@vue/test-utils';
import CommandPalette from '@/components/CommandPalette.vue';
import { listStrategies } from '@/api/strategies';
import { fetchReportLibrary } from '@/api/report';

vi.mock('@/api/strategies', () => ({ listStrategies: vi.fn() }));
vi.mock('@/api/report', () => ({ fetchReportLibrary: vi.fn() }));

function mountPalette() {
  const pushSpy = vi.fn();
  const wrapper = mount(CommandPalette, {
    props: { show: true },
    global: { mocks: { $router: { push: pushSpy } } }
  });
  return { wrapper, pushSpy };
}

describe('CommandPalette', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    listStrategies.mockResolvedValue({ total: 1, items: [{ id: 's1', name: '双均线策略', classification: 'runnable' }] });
    fetchReportLibrary.mockResolvedValue({ ok: true, total: 1, items: [{ report_key: 'batch:9', source: 'batch', id: 9, name: '沪深300轮动', strategy_name: '轮动' }] });
  });

  it('载入后渲染分组条目，Enter 跳选中项并 emit close', async () => {
    vi.useFakeTimers();
    const { wrapper, pushSpy } = mountPalette();
    await flushPromises();
    expect(wrapper.text()).toContain('页面');
    await wrapper.find('input').setValue('双均线');
    await vi.advanceTimersByTimeAsync(250);
    const rows = wrapper.findAll('.cp-item');
    expect(rows).toHaveLength(1);
    await wrapper.find('input').trigger('keydown', { key: 'Enter' });
    expect(pushSpy).toHaveBeenCalledWith('/strategies/s1/edit');
    expect(wrapper.emitted('close')).toHaveLength(1);
  });

  it('↑↓ 移动选中项，Escape 关闭', async () => {
    vi.useFakeTimers();
    const { wrapper, pushSpy } = mountPalette();
    await flushPromises();
    await wrapper.find('input').trigger('keydown', { key: 'ArrowDown' });
    await wrapper.find('input').trigger('keydown', { key: 'ArrowDown' });
    expect(wrapper.findAll('.cp-item')[2].classes()).toContain('is-selected');
    await wrapper.find('input').trigger('keydown', { key: 'ArrowUp' });
    await wrapper.find('input').trigger('keydown', { key: 'Enter' });
    expect(pushSpy).toHaveBeenCalledTimes(1);
    expect(wrapper.emitted('close')).toHaveLength(1);
    await wrapper.find('input').trigger('keydown', { key: 'Escape' });
    expect(wrapper.emitted('close')).toHaveLength(2);
  });

  it('遮罩点击关闭；无匹配出空态', async () => {
    vi.useFakeTimers();
    const { wrapper } = mountPalette();
    await flushPromises();
    await wrapper.find('input').setValue('zzzz不存在');
    await vi.advanceTimersByTimeAsync(250);
    expect(wrapper.find('.empty-block').exists()).toBe(true);
    await wrapper.find('.cp-mask').trigger('click');
    expect(wrapper.emitted('close')).toBeTruthy();
  });
});
```

（↑↓ 语义：selectedIndex 初始 0，两次 ArrowDown → 2；Enter 打开 filtered[selectedIndex] 后 close。）

- [ ] **Step 6: 确认失败**。
- [ ] **Step 7: 实现 CommandPalette.vue**

```vue
<!-- frontend/src/components/CommandPalette.vue -->
<template>
  <div v-if="show" class="cp-mask" @click.self="$emit('close')">
    <div class="cp-panel" role="dialog" aria-label="命令面板">
      <input
        ref="searchInput"
        v-model="query"
        class="cp-input"
        type="text"
        placeholder="检索页面 / 策略 / 报告…"
        aria-label="命令检索"
        @keydown="onKeydown"
      >
      <div v-if="loading" class="cp-status">载入中…</div>
      <div v-else-if="!filtered.length" class="empty-block cp-status">无匹配</div>
      <div v-else class="cp-list">
        <template v-for="group in grouped" :key="group.name">
          <div class="cp-group">{{ group.name }}</div>
          <button
            v-for="item in group.items"
            :key="item.id"
            type="button"
            class="cp-item"
            :class="{ 'is-selected': item.id === selectedId }"
            @click="open(item)"
          >
            <span class="cp-label">{{ item.label }}</span>
            <span class="cp-hint">{{ item.hint }}</span>
          </button>
        </template>
      </div>
    </div>
  </div>
</template>

<script>
import { buildCommandItems, filterCommands } from '@/lib/commands';
import { listStrategies } from '@/api/strategies';
import { fetchReportLibrary } from '@/api/report';

const GROUP_ORDER = ['页面', '策略', '报告'];
const DEBOUNCE_MS = 200;
const SNAPSHOT_LIMIT = 50;

export default {
  name: 'CommandPalette',
  props: { show: { type: Boolean, required: true } },
  emits: ['close'],
  data() {
    return { query: '', items: [], loading: true, selectedIndex: 0, debouncedQuery: '', timer: null };
  },
  computed: {
    filtered() { return filterCommands(this.items, this.debouncedQuery); },
    grouped() {
      const buckets = GROUP_ORDER.map(name => ({ name, items: [] }));
      for (const item of this.filtered) {
        const bucket = buckets.find(b => b.name === item.group);
        if (bucket) bucket.items.push(item);
      }
      return buckets.filter(b => b.items.length);
    },
    selectedId() {
      const item = this.filtered[this.selectedIndex];
      return item ? item.id : null;
    }
  },
  watch: {
    show(visible) {
      if (visible) {
        this.$nextTick(() => this.$refs.searchInput && this.$refs.searchInput.focus());
        this.load();
      }
    },
    query(value) {
      if (this.timer) clearTimeout(this.timer);
      this.timer = setTimeout(() => {
        this.debouncedQuery = value;
        this.selectedIndex = 0;
      }, DEBOUNCE_MS);
    }
  },
  mounted() {
    this.$nextTick(() => this.$refs.searchInput && this.$refs.searchInput.focus());
    this.load();
  },
  beforeUnmount() { if (this.timer) clearTimeout(this.timer); },
  methods: {
    async load() {
      this.loading = true;
      const [strat, reps] = await Promise.allSettled([
        listStrategies({ limit: SNAPSHOT_LIMIT }),
        fetchReportLibrary({ limit: SNAPSHOT_LIMIT })
      ]);
      this.items = buildCommandItems({
        strategies: strat.status === 'fulfilled' && strat.value ? strat.value.items || [] : [],
        reports: reps.status === 'fulfilled' && reps.value ? reps.value.items || [] : []
      });
      this.loading = false;
    },
    onKeydown(event) {
      if (event.key === 'ArrowDown') {
        event.preventDefault();
        this.selectedIndex = Math.min(this.selectedIndex + 1, this.filtered.length - 1);
      } else if (event.key === 'ArrowUp') {
        event.preventDefault();
        this.selectedIndex = Math.max(this.selectedIndex - 1, 0);
      } else if (event.key === 'Enter') {
        event.preventDefault();
        const item = this.filtered[this.selectedIndex];
        if (item) this.open(item);
      } else if (event.key === 'Escape') {
        event.preventDefault();
        this.$emit('close');
      }
    },
    open(item) {
      this.$router.push(item.path);
      this.$emit('close');
    }
  }
};
</script>

<style>
.cp-mask {
  position: fixed;
  inset: 0;
  z-index: 1000;
  background: color-mix(in srgb, var(--ink) 24%, transparent);
  display: flex;
  justify-content: center;
  align-items: flex-start;
  padding-top: 12vh;
}
.cp-panel {
  width: min(560px, 92vw);
  max-height: 60vh;
  display: flex;
  flex-direction: column;
  background: var(--surface);
  border: var(--rule-w) solid var(--rule);
}
.cp-input {
  border: 0;
  border-bottom: 1px solid var(--hairline);
  background: var(--surface);
  color: var(--ink);
  font-size: var(--fs-lead);
  font-family: var(--font-body);
  padding: var(--sp-3);
  outline: none;
}
.cp-status { padding: var(--sp-3); font-size: var(--fs-body); color: var(--ink-3); }
.cp-list { overflow-y: auto; padding: var(--sp-2) 0; }
.cp-group {
  padding: var(--sp-1) var(--sp-3);
  font-size: var(--fs-meta);
  letter-spacing: 2px;
  color: var(--ink-3);
}
.cp-item {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: var(--sp-3);
  width: 100%;
  border: 0;
  background: transparent;
  color: var(--ink);
  font-size: var(--fs-body);
  text-align: left;
  padding: var(--sp-2) var(--sp-3);
  cursor: pointer;
}
.cp-item:hover, .cp-item.is-selected { background: var(--surface-2); }
.cp-item.is-selected { box-shadow: inset var(--rule-w) 0 0 var(--rule); font-weight: 700; }
.cp-label { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.cp-hint { font-size: var(--fs-meta); color: var(--ink-3); flex: 0 0 auto; }
</style>
```

（`color-mix` 若担心构建期兼容性可退化为双主题写死：day `rgba(17,17,17,.24)` / night `rgba(237,237,234,.24)` 用 `html[data-theme=...] .cp-mask` 两条规则——由质量审查者按 browserslist 决断，两种皆可。）

- [ ] **Step 8: 面板测试全绿**。
- [ ] **Step 9: App.vue 接线全局 ⌘K**：script 部分改为——

```js
import MastHead from '@/components/MastHead.vue';
import CommandPalette from '@/components/CommandPalette.vue';
import ResearchNotebook from '@/pages/ResearchNotebook.vue';

export default {
  name: 'App',
  components: { MastHead, CommandPalette, ResearchNotebook },
  data() { return { paletteOpen: false }; },
  computed: {
    isResearchWorkbenchRoute() { return String(this.$route.path || '') === '/research'; }
  },
  mounted() { document.addEventListener('keydown', this.onGlobalKeydown); },
  beforeUnmount() { document.removeEventListener('keydown', this.onGlobalKeydown); },
  methods: {
    onGlobalKeydown(event) {
      if ((event.metaKey || event.ctrlKey) && String(event.key).toLowerCase() === 'k') {
        event.preventDefault();
        this.paletteOpen = !this.paletteOpen;
      }
    }
  }
};
```

template 的 `</main>` 之后加：`<CommandPalette v-if="paletteOpen" :show="true" @close="paletteOpen = false" />`。

- [ ] **Step 10: 全量绿 + lint** — `npx vitest run` && `npm run lint`。
- [ ] **Step 11: Commit** `feat(palette): ⌘K 命令面板（页面/策略/报告，↑↓↵Esc 全键盘）`

---

### Task 6: 收口——全量门禁 + 浏览器冒烟 + 台账

**Files:**
- Modify: `docs/superpowers/plans/2026-12-18-meridian-1-foundation.md`（台账追加）

- [ ] **Step 1: 全量门禁** — `cd frontend && npx vitest run`（全绿，报告实际例数）&& `npm run lint` && `npm run build`。构建产物抽查：`grep -c "meridian.theme" dist/index.html` = 1；`grep -c "tailwindcss" dist/index.html` = 0。
- [ ] **Step 2: 浏览器冒烟（需人工，逐条回报）**：
  1. `npm run serve` 后访问 `/#/` → 概览头版：报头「子午 MERIDIAN · 量化研究台」、六板块链接、四个 KPI、四区块有数据或错误块（后端未起时全部「数据不可用」但不白屏）
  2. 点「回测」→ `/batch` 正常渲染，导航「回测」高亮；旧地址 `/#/backtest/history` 仍可开且高亮「策略」
  3. `/setup/init`：后端活着（bundle ready）时自动跳回 `/`
  4. ⌘K（macOS ⌘ / Win Ctrl）开面板，输入「双均」过滤，↑↓↵ 可跳转，Esc 关
  5. ☀/☾ 开关点击三态循环，夜题下新组件（报头/概览/面板）全灰阶无彩色；旧页面出现少量蓝色 accent 属**预期**（legacy 桥）
  6. `/research` 页面切走再切回，notebook 状态保留（保活未被重写破坏）
- [ ] **Step 3: 台账追加**到 `docs/superpowers/plans/2026-12-18-meridian-1-foundation.md` 末尾「## 计划 2 执行台账」：① legacy-vars.css 为过渡彩色豁免，计划 3 必删（含 main.js 引用与 night accent 色值）；② 部署红线不变（换肤前禁部署）；③ MastHead 报头暂用纯排版品牌，logo 资产与 index.html `<title>` 留计划 4。
- [ ] **Step 4: Commit** `docs(plan2): 执行台账 + 过渡桥遗留项记档`

---

## 验收对照（spec §6 / §9）

- §6.1 报头（品牌+六板块+⌘K 徽标+☀/☾）→ Task 4/5 ✅
- §6.2 板块↔路由映射、`/` 概览、守卫、`/setup/init` 迁移、既有 URL 不动 → Task 1/3 ✅
- §6.2 「三页保留，板块内标签切换」→ Task 1 `SUB_SECTIONS` + Task 4 报头页签行 ✅（回测/研究两层；数据板块沿用 Layout 自带 tabs）
- §6.2 ⌘K 静态页+策略+报告、防抖过滤、↑↓↵Esc → Task 5 ✅
- §8 概览区块独立降级「数据不可用 · 重试」 → Task 2 ✅
- §9 新增 vitest：路由守卫 / ⌘K 过滤 / 概览拼装与局部失败 → Task 2/3/5 ✅
- 台账：App.vue `:root` 冲突清理 → Task 4 ✅（经 legacy-vars 过渡）
- §6.3「App.vue 全局 style 拆出」→ App.vue 只剩壳样式，reset 归 global.css，桥归 legacy-vars.css ✅

**偏差记档（主动为之，验收时可翻案）**：spec §6.2 头版列了「今日/本年涨跌」，需逐账户拉 equity 序列（N+1 请求，首页不宜）→ v1 以「策略总数/报告总数」占 KPI 位，账户级涨跌以每行累计 ▲▼ 呈现；若用户验收要求今日/本年，走计划 3 补后端聚合再上。
