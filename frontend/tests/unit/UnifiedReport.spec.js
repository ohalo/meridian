/* UnifiedReport 报告页 spec（H3，规格 2026-12-19-unified-strategy-subsystem §5.3
   「同策略运行切换 + 上下文归位」）。后端 H1 并行实现中——api/runs.getRunNeighbors
   按 runs.js 头注契约（anchor=`<source>:<id>` → 响应携带 {prev,next}，行含
   report_path/status/created_at(epoch 秒)/name）vi.mock 开发。
   锁定面：邻居钮渲染/禁用边界、push(report_path) 载荷、anchor 拼装格式、
   scope 第二参 {strategy_id}（HIGH-F1：不传=全库时间线跨策略噪声，禁）、
   source 门（F4：仅 job|batch，paper 恒 400 禁挂死钮）、anchor_found 三态
   （FX2-BE：false=不在时间线/缺键宽容/true=真边界）、
   报告失败态不渲染（不挂死链）、策略链 uuid 有无两路、切换回顶、reqSeq 竞态、
   策略名条件去重（W5 路 B：job/batch 同名→链接区只留链，paper 源与名称缺失→
   名称保留/链接仍在）。
   路由用真 vue-router（memory history）——钉「push 换 id 即自动重载」的现成
   watch:$route 链路；RunReport/全部 API 走 stub/mock，不碰图表与后端。 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { mount, flushPromises } from '@vue/test-utils';
import { createRouter, createMemoryHistory } from 'vue-router';
import UnifiedReport from '@/pages/UnifiedReport.vue';
import { fetchReport } from '@/api/report';
import { getRunNeighbors } from '@/api/runs';

vi.mock('@/api/report', () => ({
  fetchReport: vi.fn(),
  // 与真实 BACK_LINKS 同形（组件 backLink computed 消费）
  BACK_LINKS: {
    batch: { to: '/batch', label: '← 批量回测' },
    job: { to: '/backtest/history', label: '← 回测历史' },
    paper: { to: '/paper', label: '← 模拟实盘' },
  },
}));
vi.mock('@/api/backtest', () => ({ getLog: vi.fn() }));
vi.mock('@/api/runs', () => ({ getRunNeighbors: vi.fn() }));

function deferred() {
  let resolve;
  let reject;
  const promise = new Promise((res, rej) => { resolve = res; reject = rej; });
  return { promise, resolve, reject };
}

// report.js 三源整形后契约最小 payload（strategyUuid=统一登记表 uuid，null=未登记回落）
const reportFixture = (over = {}) => ({
  source: 'batch', id: 'r1', status: 'success', statusText: '成功',
  hero: { runBadge: 'RUN R1', title: '双均线 v2', chips: [] },
  links: [], error: null, notice: null, kpis: [],
  equity: { dates: [], nav: [], benchmark_nav: [] },
  trades: [], positions: null,
  capabilities: { positions: false, target_positions: false },
  metrics: [], metricsNote: '',
  strategyUuid: 'u-1',
  ...over,
});

// runs 行契约（§5.1）：created_at 为 epoch 秒
const neighborRow = (over = {}) => ({
  source: 'batch', id: 'r0', name: '双均线 v2', status: 'success',
  created_at: 1766000000, report_path: '/reports/batch/r0',
  ...over,
});

const wrappers = [];

// 剪贴板桩（T4 档案头契约）：jsdom 无 navigator.clipboard 且 isSecureContext
// 为 undefined——不桩安全上下文，组件复制路径会落 execCommand 兜底，
// 「剪贴板被以完整运行 ID 调用」的契约面就钉不住
let clipboardWrite;
function stubClipboard() {
  clipboardWrite = vi.fn();
  Object.defineProperty(window, 'isSecureContext', { value: true, configurable: true });
  Object.defineProperty(navigator, 'clipboard', {
    value: { writeText: clipboardWrite },
    configurable: true,
  });
}
function unstubClipboard() {
  delete window.isSecureContext;
  delete navigator.clipboard;
}

async function mountReportPage(path = '/reports/batch/r1') {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/reports/:source/:id', component: UnifiedReport },
      // 链接目标（返回眉/策略编辑链）兜底 stub——消 router-link 解析告警，
      // 本 spec 只断言 href 不导航进目标页
      { path: '/:pathMatch(.*)*', component: { render: () => null } },
    ],
  });
  await router.push(path);
  await router.isReady();
  const w = mount(UnifiedReport, {
    global: { plugins: [router], stubs: { RunReport: true } },
  });
  wrappers.push(w);
  return { w, router };
}

const btn = (w, side) => w.find(`[data-testid="neighbor-${side}"]`);

let originalScrollTo;

beforeEach(() => {
  vi.resetAllMocks();
  originalScrollTo = window.scrollTo;
  window.scrollTo = vi.fn();
  stubClipboard();
  fetchReport.mockResolvedValue(reportFixture());
  getRunNeighbors.mockResolvedValue({ prev: null, next: neighborRow() });
});

afterEach(() => {
  window.scrollTo = originalScrollTo;
  unstubClipboard();
  wrappers.splice(0).forEach((w) => w.unmount());
});

describe('UnifiedReport ‹› 邻居钮——渲染与禁用边界（§5.3）', () => {
  it('报告加载成功且邻居齐备 → ‹› 双钮渲染且可点', async () => {
    getRunNeighbors.mockResolvedValue({ prev: neighborRow({ id: 'r0' }), next: neighborRow({ id: 'r2', report_path: '/reports/batch/r2' }) });
    const { w } = await mountReportPage();
    await flushPromises();
    expect(btn(w, 'prev').exists()).toBe(true);
    expect(btn(w, 'next').exists()).toBe(true);
    expect(btn(w, 'prev').element.disabled).toBe(false);
    expect(btn(w, 'next').element.disabled).toBe(false);
  });

  it('anchor 拼装格式=`${source}:${reportId}` + scope 第二参 {strategy_id}（batch / job 两源同式）', async () => {
    await mountReportPage('/reports/batch/r1');
    await flushPromises();
    // HIGH-F1：邻居必须带策略 scope——不传 strategy_id 后端回全库时间线（跨策略噪声）
    expect(getRunNeighbors).toHaveBeenCalledWith('batch:r1', { strategy_id: 'u-1' });

    await mountReportPage('/reports/job/j7');
    await flushPromises();
    expect(getRunNeighbors).toHaveBeenLastCalledWith('job:j7', { strategy_id: 'u-1' });
  });

  it('prev=null（时间线首条边界）→ ‹ 禁用+title 说明，next 不受累', async () => {
    getRunNeighbors.mockResolvedValue({ prev: null, next: neighborRow({ id: 'r2', report_path: '/reports/batch/r2' }) });
    const { w } = await mountReportPage();
    await flushPromises();
    expect(btn(w, 'prev').element.disabled).toBe(true);
    expect(btn(w, 'prev').attributes('title')).toContain('没有更早');
    expect(btn(w, 'next').element.disabled).toBe(false);
  });

  it('next=null（时间线末条边界）→ › 禁用+title 说明', async () => {
    getRunNeighbors.mockResolvedValue({ prev: neighborRow(), next: null });
    const { w } = await mountReportPage();
    await flushPromises();
    expect(btn(w, 'next').element.disabled).toBe(true);
    expect(btn(w, 'next').attributes('title')).toContain('没有更晚');
  });

  it('钮 title 带邻居摘要四件套：方向+时间+状态+名称（超长截断）', async () => {
    getRunNeighbors.mockResolvedValue({
      prev: neighborRow({ name: 'x'.repeat(40), created_at: 1766000000, status: 'success' }),
      next: null,
    });
    const { w } = await mountReportPage();
    await flushPromises();
    const t = btn(w, 'prev').attributes('title');
    expect(t).toContain('上一次运行');
    expect(t).toMatch(/\d{4}-\d{2}-\d{2} \d{2}:\d{2}/); // epoch 秒 → 本地时间
    expect(t).toContain('success');
    expect(t).toContain(`${'x'.repeat(24)}…`); // 名称截断至 24 字符
  });

  it('邻居在途 → 钮已渲染但禁用（title=加载中），报告主体先行', async () => {
    const d = deferred();
    getRunNeighbors.mockImplementation(() => d.promise);
    const { w } = await mountReportPage();
    await flushPromises();
    expect(btn(w, 'prev').exists()).toBe(true);
    expect(w.find('.doc-title').text()).toBe('双均线 v2');
    expect(btn(w, 'prev').element.disabled).toBe(true);
    expect(btn(w, 'prev').attributes('title')).toContain('加载');
    d.resolve({ prev: null, next: null });
  });

  it('报告刷新在途（旧报告仍在场）→ ‹› 禁用', async () => {
    const { w } = await mountReportPage();
    await flushPromises();
    const d = deferred();
    fetchReport.mockImplementation(() => d.promise);
    await w.find('[data-testid="btn-refresh"]').trigger('click');
    await flushPromises();
    expect(btn(w, 'prev').element.disabled).toBe(true);
    expect(btn(w, 'next').element.disabled).toBe(true);
    d.resolve(reportFixture());
  });

  it('邻居拉取失败 → 钮禁用+title 说明，报告主体不受累（错误态不越界）', async () => {
    getRunNeighbors.mockRejectedValue(new Error('boom'));
    const { w } = await mountReportPage();
    await flushPromises();
    expect(w.find('.doc-title').text()).toBe('双均线 v2');
    expect(w.vm.error).toBe('');
    expect(btn(w, 'prev').element.disabled).toBe(true);
    expect(btn(w, 'next').element.disabled).toBe(true);
    expect(btn(w, 'prev').attributes('title')).toContain('加载失败');
  });
});

describe('UnifiedReport 邻居切换——push(report_path) 即切换（e2e）', () => {
  it('点 › → 以邻居行 report_path 跳转，新报告按新 anchor 重载', async () => {
    getRunNeighbors.mockResolvedValue({
      prev: null,
      next: neighborRow({ id: 'r2', report_path: '/reports/batch/r2' }),
    });
    fetchReport.mockImplementation((source, id) => Promise.resolve(reportFixture({ source, id })));
    const { w, router } = await mountReportPage();
    await flushPromises();

    await btn(w, 'next').trigger('click');
    await flushPromises();

    expect(router.currentRoute.value.path).toBe('/reports/batch/r2');
    expect(fetchReport).toHaveBeenLastCalledWith('batch', 'r2');
    expect(getRunNeighbors).toHaveBeenLastCalledWith('batch:r2', { strategy_id: 'u-1' });
    expect(w.vm.report.id).toBe('r2');
  });

  it('切换后滚动回顶（window.scrollTo(0,0)）', async () => {
    getRunNeighbors.mockResolvedValue({
      prev: null,
      next: neighborRow({ id: 'r2', report_path: '/reports/batch/r2' }),
    });
    const { w } = await mountReportPage();
    await flushPromises();
    await btn(w, 'next').trigger('click');
    await flushPromises();
    expect(window.scrollTo).toHaveBeenCalledWith(0, 0);
  });

  it('reqSeq 竞态守卫：被取代报告的迟到邻居响应被丢弃', async () => {
    const dN2 = deferred();
    getRunNeighbors.mockImplementation((anchor) => {
      if (anchor === 'batch:r1') return Promise.resolve({ prev: null, next: neighborRow({ id: 'n1' }) });
      if (anchor === 'batch:r2') return dN2.promise; // r2 的邻居请求悬挂
      return Promise.resolve({ prev: neighborRow({ id: 'n3' }), next: neighborRow({ id: 'n3' }) });
    });
    fetchReport.mockImplementation((source, id) => Promise.resolve(reportFixture({ source, id })));
    const { w, router } = await mountReportPage();
    await flushPromises();
    expect(w.vm.neighbors.next.id).toBe('n1');

    await router.push('/reports/batch/r2');
    await flushPromises(); // r2 报告就位，邻居悬挂中
    await router.push('/reports/batch/r3');
    await flushPromises(); // r3 报告+邻居（n3）就位
    expect(w.vm.report.id).toBe('r3');

    dN2.resolve({ prev: neighborRow({ id: 'stale' }), next: neighborRow({ id: 'stale' }) });
    await flushPromises();
    // 迟到的 r2 邻居不得覆盖 r3 的邻居（seq!==reqSeq 丢弃）
    expect(w.vm.neighbors.next.id).toBe('n3');
  });
});

describe('UnifiedReport 失败态渲染纪律（不挂死链）', () => {
  it('报告加载失败 → 邻居钮与策略链一律不渲染，不发邻居请求', async () => {
    fetchReport.mockRejectedValue(new Error('报告加载失败，请稍后重试'));
    const { w } = await mountReportPage();
    await flushPromises();
    expect(btn(w, 'prev').exists()).toBe(false);
    expect(btn(w, 'next').exists()).toBe(false);
    expect(w.text()).not.toContain('打开策略');
    expect(getRunNeighbors).not.toHaveBeenCalled();
    expect(w.find('.report-state.error').exists()).toBe(true);
  });
});

describe('UnifiedReport masthead 策略上下文——uuid 有无两路（§5.3）', () => {
  it('strategyUuid 可得 → strategy-context 容器+「打开策略」链 → /strategies/<uuid>/edit（W5：与 hero.title 同名不重复名称）', async () => {
    fetchReport.mockResolvedValue(reportFixture({
      strategyUuid: 'u-9',
      hero: { runBadge: 'RUN R1', title: '双均线 v2', chips: [] },
    }));
    const { w } = await mountReportPage();
    await flushPromises();
    expect(w.find('[data-testid="strategy-context"]').exists()).toBe(true);
    // W5 条件去重：batch 源 hero.title 即策略名，doc-title 已承载 → 链接区不再写名称
    expect(w.find('[data-testid="strategy-context"]').text()).not.toContain('双均线 v2');
    expect(w.find('[data-testid="strategy-link"]').attributes('href')).toBe('/strategies/u-9/edit');
  });

  it('strategyUuid=null（未登记回落）→ 策略段不渲染（禁空链）', async () => {
    fetchReport.mockResolvedValue(reportFixture({ strategyUuid: null }));
    const { w } = await mountReportPage();
    await flushPromises();
    expect(w.find('[data-testid="strategy-context"]').exists()).toBe(false);
    expect(w.text()).not.toContain('打开策略');
    expect(w.find('a[href*="/strategies/"]').exists()).toBe(false);
    // 基础 meta 行（runBadge/ID/状态徽）不受累
    expect(w.find('.doc-meta').text()).toContain('RUN R1');
  });
});

// ---- W5 路 B：策略名条件去重。hero.title 已承载策略身份时链接区禁同名再写；
// paper 源 hero.title=账户名（与策略身份异实体）→ 名称必留；判定宽容：任一
// 侧缺失按「不重复」处理。去重是条件式，删名称即丢身份的分支必须钉死。 ----
describe('UnifiedReport 策略名条件去重（W5 路 B）', () => {
  it('job 源同名（hero.title=策略名）→ 策略名页内只出现一次：doc-title 承载，strategy-context 只留链', async () => {
    fetchReport.mockResolvedValue(reportFixture({ source: 'job' }));
    const { w } = await mountReportPage('/reports/job/j7');
    await flushPromises();
    expect(w.find('.doc-title').text()).toBe('双均线 v2');
    const ctx = w.find('[data-testid="strategy-context"]');
    expect(ctx.exists()).toBe(true); // 容器是链之家，去重不删容器
    expect(ctx.text()).not.toContain('双均线 v2');
    expect(ctx.text()).toContain('打开策略');
    // 全页渲染文本计数=1：同名信息只呈现一次（邻居 name 只进 title 属性不计）
    expect(w.text().split('双均线 v2').length - 1).toBe(1);
  });

  it('batch 源同名 → 同 job 纪律：链接区文本恰为「打开策略」，链 href 不受累', async () => {
    const { w } = await mountReportPage('/reports/batch/r1');
    await flushPromises();
    const ctx = w.find('[data-testid="strategy-context"]');
    expect(ctx.exists()).toBe(true);
    expect(ctx.text().trim()).toBe('打开策略');
    expect(w.find('[data-testid="strategy-link"]').attributes('href')).toBe('/strategies/u-1/edit');
  });

  it('paper 源同样去重：hero.title 是账户名且已是页 h2，重写既重复又把账户称作策略', async () => {
    fetchReport.mockResolvedValue(reportFixture({
      source: 'paper',
      hero: { runBadge: 'ACCOUNT PJ1', title: '稳健一号', chips: [] },
    }));
    const { w } = await mountReportPage('/reports/paper/pj1');
    await flushPromises();
    expect(w.find('.doc-title').text()).toBe('稳健一号'); // 身份由标题唯一承载
    const ctx = w.find('[data-testid="strategy-context"]');
    expect(ctx.exists()).toBe(true);
    expect(ctx.text().trim()).toBe('打开策略');
    expect(w.text().split('稳健一号').length - 1).toBe(1);
  });

  it('hero.title 缺失 → 无可写名称则不渲染名称文本，但「打开策略」链仍在', async () => {
    fetchReport.mockResolvedValue(reportFixture({
      hero: { runBadge: 'RUN R1', title: '', chips: [] },
    }));
    const { w } = await mountReportPage();
    await flushPromises();
    const ctx = w.find('[data-testid="strategy-context"]');
    expect(ctx.exists()).toBe(true);
    expect(ctx.text().trim()).toBe('打开策略');
    expect(w.find('[data-testid="strategy-link"]').attributes('href')).toBe('/strategies/u-1/edit');
  });

  it('showsStrategyName 纯判定：同名/异名/任一侧缺失/paper 源全覆盖（computed 单测）', () => {
    const shows = UnifiedReport.computed.showsStrategyName;
    const call = (ctxName, title, source = 'batch') => shows.call({
      strategyCtx: ctxName === null ? null : { name: ctxName, to: '/strategies/u-1/edit' },
      report: title === undefined ? null : { hero: { title } },
      source,
    });
    expect(call('双均线 v2', '双均线 v2')).toBe(false); // job/batch 同名 → 去重
    expect(call('双均线 v2', '  双均线 v2  ')).toBe(false); // trim 后比较仍同名
    expect(call('稳健一号', '进取二号')).toBe(true); // 异名 → 不重复 → 写
    expect(call('稳健一号', '')).toBe(true); // hero.title 缺失 → 宽容按不重复
    expect(call('稳健一号', undefined)).toBe(true); // hero/report 整体缺失 → 宽容
    expect(call('', '进取二号')).toBe(false); // 无名称 → 名称文本不渲染（链在门之外）
    expect(call(null, '进取二号')).toBe(false); // strategyCtx 缺失 → 不渲染
    // paper 不再开例外：strategyCtx.name 派生自 hero.title，同名即重复（且那串是账户名）
    expect(call('稳健一号', '稳健一号', 'paper')).toBe(false);
    // 若日后 report.js 透出真正的策略名（与标题异名），三源都会自动把名称写回来
    expect(call('双均线 v3', '稳健一号', 'paper')).toBe(true);
  });
});

describe('UnifiedReport ‹› 钮组渲染门——scope 与 source（HIGH-F1/F4）', () => {
  it('strategyUuid=null → ‹› 钮组整体不渲染，不发无 scope 邻居请求（诚实：不冒充同策略）', async () => {
    fetchReport.mockResolvedValue(reportFixture({ strategyUuid: null }));
    const { w } = await mountReportPage();
    await flushPromises();
    expect(btn(w, 'prev').exists()).toBe(false);
    expect(btn(w, 'next').exists()).toBe(false);
    expect(getRunNeighbors).not.toHaveBeenCalled();
    // 报告主体不受累
    expect(w.find('.doc-title').text()).toBe('双均线 v2');
  });

  it('strategyUuid=空串 → 同 null 纪律（不渲染不发请求）', async () => {
    fetchReport.mockResolvedValue(reportFixture({ strategyUuid: '' }));
    const { w } = await mountReportPage();
    await flushPromises();
    expect(btn(w, 'prev').exists()).toBe(false);
    expect(btn(w, 'next').exists()).toBe(false);
    expect(getRunNeighbors).not.toHaveBeenCalled();
  });

  it('source=paper → ‹› 钮组不渲染、不发邻居请求（anchor 端点仅收 job|batch，paper 恒失败禁挂死钮）', async () => {
    const { w } = await mountReportPage('/reports/paper/pj1');
    await flushPromises();
    expect(w.find('.doc-title').exists()).toBe(true); // 报告主体照常
    expect(btn(w, 'prev').exists()).toBe(false);
    expect(btn(w, 'next').exists()).toBe(false);
    expect(getRunNeighbors).not.toHaveBeenCalled();
  });
});

describe('UnifiedReport anchor_found 三态（FX2-BE 契约消费）', () => {
  it('anchor_found=false → 双钮禁用 + title「该运行不在当前时间线（可能已归档）」', async () => {
    getRunNeighbors.mockResolvedValue({ anchor_found: false, prev: null, next: null });
    const { w } = await mountReportPage();
    await flushPromises();
    expect(btn(w, 'prev').exists()).toBe(true);
    expect(btn(w, 'next').exists()).toBe(true);
    expect(btn(w, 'prev').element.disabled).toBe(true);
    expect(btn(w, 'next').element.disabled).toBe(true);
    expect(btn(w, 'prev').attributes('title')).toContain('该运行不在当前时间线');
    expect(btn(w, 'prev').attributes('title')).toContain('可能已归档');
    expect(btn(w, 'next').attributes('title')).toContain('该运行不在当前时间线');
  });

  it('anchor_found 缺键（undefined 宽容旧后端，防先后序）→ 按现边界逻辑', async () => {
    getRunNeighbors.mockResolvedValue({ prev: null, next: neighborRow({ id: 'r2' }) });
    const { w } = await mountReportPage();
    await flushPromises();
    expect(btn(w, 'prev').element.disabled).toBe(true);
    expect(btn(w, 'prev').attributes('title')).toContain('没有更早');
    expect(btn(w, 'next').element.disabled).toBe(false);
  });

  it('anchor_found=true → 真边界文案如常（边界 null 是「首/末条」非「已归档」）', async () => {
    getRunNeighbors.mockResolvedValue({
      anchor_found: true, prev: neighborRow(), next: null,
    });
    const { w } = await mountReportPage();
    await flushPromises();
    expect(btn(w, 'prev').element.disabled).toBe(false);
    expect(btn(w, 'next').element.disabled).toBe(true);
    expect(btn(w, 'next').attributes('title')).toContain('没有更晚');
    expect(w.text()).not.toContain('可能已归档');
  });
});

// ---- T4 契约：运行档案（Run Dossier）主档头——三页共用信息模型 ----
// 身份字段只在页面主档头出现一次：source 徽 / 状态徽 / 策略链 / 运行 ID+复制 /
// chips / 上下文链接。缺失值不造假（uuid/id 空 → 对应元素整体不渲染）。
describe('UnifiedReport 档案头——source 徽与运行 ID 复制（T4 契约）', () => {
  it('source 徽文案随 source：job→工作台 / batch→批量回测 / paper→模拟实盘', async () => {
    fetchReport.mockResolvedValue(reportFixture({ source: 'job' }));
    const j = await mountReportPage('/reports/job/j7');
    await flushPromises();
    expect(j.w.find('[data-testid="source-badge"]').exists()).toBe(true);
    expect(j.w.find('[data-testid="source-badge"]').text()).toContain('工作台');

    const b = await mountReportPage('/reports/batch/r1');
    await flushPromises();
    expect(b.w.find('[data-testid="source-badge"]').text()).toContain('批量回测');

    fetchReport.mockResolvedValue(reportFixture({ source: 'paper' }));
    const p = await mountReportPage('/reports/paper/pj1');
    await flushPromises();
    expect(p.w.find('[data-testid="source-badge"]').text()).toContain('模拟实盘');
  });

  it('copy-run-id 钮在场 → 点击 → 剪贴板被以报告完整 ID 调用', async () => {
    const { w } = await mountReportPage();
    await flushPromises();
    const copyBtn = w.find('[data-testid="copy-run-id"]');
    expect(copyBtn.exists()).toBe(true);
    await copyBtn.trigger('click');
    await flushPromises();
    // 完整运行 ID = report.id（禁截断/禁占位——复制的就是档案头呈现的 ID）
    expect(clipboardWrite).toHaveBeenCalledWith('r1');
  });
});

describe('UnifiedReport 档案头——同策略运行史上下文链（T4 契约）', () => {
  it('strategyUuid 可得 + source=job|batch → history 链 href=/backtest/history?strategy_id=<uuid>', async () => {
    const b = await mountReportPage('/reports/batch/r1');
    await flushPromises();
    expect(b.w.find('[data-testid="strategy-history-link"]').attributes('href'))
      .toBe('/backtest/history?strategy_id=u-1');

    fetchReport.mockResolvedValue(reportFixture({ source: 'job' }));
    const j = await mountReportPage('/reports/job/j7');
    await flushPromises();
    expect(j.w.find('[data-testid="strategy-history-link"]').attributes('href'))
      .toBe('/backtest/history?strategy_id=u-1');
  });

  it('strategyUuid=null / 空串 → history 链不渲染（缺 uuid 禁空链）', async () => {
    fetchReport.mockResolvedValue(reportFixture({ strategyUuid: null }));
    const a = await mountReportPage();
    await flushPromises();
    expect(a.w.find('[data-testid="strategy-history-link"]').exists()).toBe(false);

    fetchReport.mockResolvedValue(reportFixture({ strategyUuid: '' }));
    const c = await mountReportPage();
    await flushPromises();
    expect(c.w.find('[data-testid="strategy-history-link"]').exists()).toBe(false);
  });

  it('source=paper → uuid 可得也不渲染 history 链（paper 不支持 anchor 时间线）', async () => {
    fetchReport.mockResolvedValue(reportFixture({ source: 'paper' }));
    const { w } = await mountReportPage('/reports/paper/pj1');
    await flushPromises();
    expect(w.find('[data-testid="strategy-history-link"]').exists()).toBe(false);
  });
});

describe('UnifiedReport 档案头——chips 与链接去重（T4 契约）', () => {
  it('hero.chips 非空 → .doc-meta-chip 数量与内容一一对应', async () => {
    const chips = ['日频', '000300.SS', 'rqalpha'];
    fetchReport.mockResolvedValue(reportFixture({
      hero: { runBadge: 'RUN R1', title: '双均线 v2', chips },
    }));
    const { w } = await mountReportPage();
    await flushPromises();
    const rendered = w.findAll('.doc-meta-chip');
    expect(rendered).toHaveLength(chips.length);
    chips.forEach((c, i) => expect(rendered[i].text()).toContain(c));
  });

  it('策略编辑链全页恰好 1 个：.dossier-links 内指向同一编辑页的链过滤后计数=1', async () => {
    // 去重优先于新增：来源徽/策略名/运行 ID 等字段禁在两个位置重复出现，
    // 编辑链若同时挂档头与上下文区会被此钉拦截
    fetchReport.mockResolvedValue(reportFixture({
      strategyUuid: 'u-9',
      hero: { runBadge: 'RUN R1', title: '双均线 v2', chips: [] },
    }));
    const { w } = await mountReportPage();
    await flushPromises();
    expect(w.find('.dossier-links').exists()).toBe(true);
    // fixture 必须真的带上 report.js 会给的「策略编辑」链，否则 extraLinks
    // 过滤分支根本不执行，断言恒真（mock 掩盖缺陷）
    fetchReport.mockResolvedValue(reportFixture({
      strategyUuid: 'u-9',
      hero: { runBadge: 'RUN R1', title: '双均线 v2', chips: [] },
      links: [{ label: '策略编辑', to: '/strategies/u-9/edit' }],
    }));
    const { w: w2 } = await mountReportPage();
    await flushPromises();
    // 全页计数（不限 .dossier-links）：两处各挂一条也能拦住
    const editLinks = w2.findAll('a')
      .filter((a) => (a.attributes('href') || '').includes('/strategies/u-9/edit'));
    expect(editLinks).toHaveLength(1);
  });

  it('uuid 缺失（未登记回落）时不给裸 stem 回落链挂编辑入口（禁死链）', async () => {
    // report.js 在 uuid 缺失时会回落成 /strategies/<strategy_id>/edit，
    // 而 strategy_id 可为工作台 stem / 语料 id，不是登记表主键 → 必须整类剔除
    fetchReport.mockResolvedValue(reportFixture({
      strategyUuid: null,
      links: [
        { label: '策略编辑', to: '/strategies/legacy-stem/edit' },
        { label: '批次详情', to: '/batch/strategies/legacy-stem' },
      ],
    }));
    const { w } = await mountReportPage();
    await flushPromises();
    const hrefs = w.findAll('a').map((a) => a.attributes('href') || '');
    expect(hrefs.some((h) => /^\/strategies\/[^/]+\/edit$/.test(h))).toBe(false);
    expect(w.find('[data-testid="strategy-history-link"]').exists()).toBe(false);
  });
});
