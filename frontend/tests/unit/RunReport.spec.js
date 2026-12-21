/* global describe, it, expect, vi, beforeEach */
// RunReport.vue 代码 tab 统一端点 spec（规格 2026-12-19-unified-strategy-subsystem
// §2 报告侧收尾 / T5）。取码契约：report.strategyUuid 存在 → GET /api/strategies/<uuid>
// （api/strategies.getStrategy，jq 语料报告由此首次可见代码）；uuid 缺失 → no_uuid
// 显式提示（禁静默空 tab，不发请求）；取码失败 → error 态显式报错。tab 门控：
// job 源常开；batch 源 uuid 可得才开（现状 batch payload 无 uuid → 隐藏，T6 补键自动开）。
// echarts/子 tab 组件全 stub——本 spec 只钉代码 tab，不碰图表与 section 端点。
import { mount } from '@vue/test-utils';
import RunReport from '@/components/RunReport.vue';
import { getStrategy } from '@/api/strategies';

vi.mock('@/api/strategies', () => ({ getStrategy: vi.fn() }));
vi.mock('echarts', () => ({
  init: vi.fn(() => ({
    setOption: vi.fn(), dispose: vi.fn(), resize: vi.fn(),
  })),
}));
vi.mock('@/components/report/PerfTab.vue', () => ({
  default: { name: 'PerfTab', render: () => null },
}));
vi.mock('@/components/report/KlineTab.vue', () => ({
  default: { name: 'KlineTab', render: () => null },
}));
vi.mock('@/components/report/PositionsTab.vue', () => ({
  default: { name: 'PositionsTab', render: () => null },
}));
vi.mock('@/components/report/AttributionTab.vue', () => ({
  default: { name: 'AttributionTab', render: () => null },
}));
vi.mock('@/components/report/StudioTab.vue', () => ({
  default: { name: 'StudioTab', render: () => null },
}));
vi.mock('@/components/report/ValidationTab.vue', () => ({
  default: { name: 'ValidationTab', render: () => null },
}));

// report.js 契约最小 payload（缺省 job 源；各用例按源覆写）
const baseReport = (over = {}) => ({
  source: 'job', id: 'j1', status: 'FINISHED', statusText: '完成',
  hero: { eyebrow: 'BACKTEST REPORT', runBadge: '', title: '测试报告', chips: [] },
  links: [], error: null, notice: null, kpis: [],
  equity: { dates: [], nav: [], benchmark_nav: [] },
  trades: [], positions: null,
  capabilities: { positions: false, target_positions: false },
  metrics: [], metricsNote: '',
  ...over,
});

const mountReport = (report) => mount(RunReport, {
  props: { report },
  global: { stubs: { 'router-link': { template: '<a><slot /></a>' } } },
});

const tabKeys = (w) => w.vm.tabs.map((t) => t.key);

// selectTab→$nextTick→ensureCode→await 链需要多轮微任务冲刷（同
// BacktestHistory.spec.js flushPromises 惯例）
async function flushPromises(times = 8) {
  for (let i = 0; i < times; i += 1) {
    await Promise.resolve();
  }
}

beforeEach(() => {
  vi.resetAllMocks();
});

describe('RunReport 代码 tab 门控（tabs computed）', () => {
  it('job 源常开代码 tab（uuid 缺失也开——tab 内显式提示）', () => {
    const w = mountReport(baseReport({ source: 'job', strategyUuid: null }));
    expect(tabKeys(w)).toContain('code');
  });

  it('batch 源 + 登记表 uuid → 代码 tab 出现（T6 补键后的目标态）', () => {
    const w = mountReport(baseReport({ source: 'batch', strategyUuid: 'u-b1' }));
    expect(tabKeys(w)).toContain('code');
  });

  it('batch 源无 uuid（未登记回落：strategy_uuid=null）→ 代码 tab 隐藏', () => {
    const w = mountReport(baseReport({ source: 'batch', strategyUuid: null }));
    expect(tabKeys(w)).not.toContain('code');
  });

  it('paper 源不出代码 tab（本期范围外：仅 job/batch）', () => {
    const w = mountReport(baseReport({ source: 'paper', strategyUuid: 'u-p1' }));
    expect(tabKeys(w)).not.toContain('code');
  });
});

describe('RunReport 代码 tab 取码（ensureCode）', () => {
  it('uuid 可得 → 走统一端点 GET /api/strategies/<uuid>，源码渲染（selectTab 激活链）', async () => {
    getStrategy.mockResolvedValue({
      ok: true, strategy: { id: 'u-b1', code: 'def initialize(context): pass' },
    });
    const w = mountReport(baseReport({ source: 'batch', strategyUuid: 'u-b1' }));
    w.vm.selectTab('code');
    await w.vm.$nextTick();
    await flushPromises();
    expect(getStrategy).toHaveBeenCalledWith('u-b1');
    expect(w.vm.codeState).toBe('done');
    expect(w.vm.codeText).toBe('def initialize(context): pass');
    expect(w.text()).toContain('def initialize(context): pass');
  });

  it('uuid 不可得 → no_uuid 显式提示（禁静默空 tab），不发请求', async () => {
    const w = mountReport(baseReport({ source: 'job', strategyUuid: null }));
    await w.vm.ensureCode();
    expect(getStrategy).not.toHaveBeenCalled();
    expect(w.vm.codeState).toBe('no_uuid');
    expect(w.text()).toContain('strategy_uuid');
  });

  it('旧 strategyId 残留位不再触发工作台取码（裸 stem 路径退役 → no_uuid）', async () => {
    const w = mountReport(baseReport({
      source: 'job', strategyId: 's1', strategyUuid: null,
    }));
    await w.vm.ensureCode();
    expect(getStrategy).not.toHaveBeenCalled();
    expect(w.vm.codeState).toBe('no_uuid');
  });

  it('统一端点失败 → error 态显式报错（服务端 error 文案透传）', async () => {
    getStrategy.mockRejectedValue({
      response: { data: { ok: false, error: '策略不存在: u-x' } },
    });
    const w = mountReport(baseReport({ source: 'job', strategyUuid: 'u-x' }));
    await w.vm.ensureCode();
    expect(w.vm.codeState).toBe('error');
    expect(w.vm.codeError).toBe('策略不存在: u-x');
    expect(w.text()).toContain('策略不存在: u-x');
  });

  it('端点回包无 code → empty 态（关联策略无源码产物）', async () => {
    getStrategy.mockResolvedValue({ ok: true, strategy: { id: 'u-e1' } });
    const w = mountReport(baseReport({ source: 'job', strategyUuid: 'u-e1' }));
    await w.vm.ensureCode();
    expect(w.vm.codeState).toBe('empty');
  });
});

// ---- T4 契约：档案头去重——身份字段退役出报告组件 ----
// 运行身份信息只在页面主档头（UnifiedReport）出现一次；RunReport 作为档案
// 主体不得再渲染 hero（ eyebrow/runBadge/title/chips 的旧呈现位）。
describe('RunReport 档案去重——hero 退役与主体不受累（T4 契约）', () => {
  it('.report-hero / .hero-title 不再渲染（身份信息已上移页面主档头）', () => {
    const w = mountReport(baseReport({
      hero: { eyebrow: 'BACKTEST REPORT', runBadge: 'JOB JOB-1', title: '测试报告', chips: ['日频'] },
    }));
    expect(w.find('.report-hero').exists()).toBe(false);
    expect(w.find('.hero-title').exists()).toBe(false);
  });

  it('去重后 KPI 带与 tab 导航照常渲染，tab 切换仍工作', async () => {
    const w = mountReport(baseReport({
      kpis: [{ label: '总收益', value: '12.00%', color: 'var(--accent)' }],
    }));
    expect(w.find('.kpi-band').exists()).toBe(true);
    expect(w.find('.kpi-band .kpi-value').text()).toBe('12.00%');
    expect(w.find('.tab-nav').exists()).toBe(true);

    // 主体功能不因 hero 退役受累：点「交易」tab → activeTab 推进+active 类落位
    const tradesBtn = w.findAll('.tab-btn').find((b) => b.text() === '交易');
    await tradesBtn.trigger('click');
    expect(w.vm.currentTab).toBe('trades');
    expect(w.findAll('.tab-btn').find((b) => b.text() === '交易').classes())
      .toContain('active');
  });
});
