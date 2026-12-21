/* global describe, it, expect, vi, beforeEach */
/* RunReport 数据导出 spec（W4-D，规格 2026-12-19-meridian-w4-brief §2 路 D）。
   钉：①导出条四个钮在场、计数为 report 上真实条数（零数据不造假行）；
   ②零数据的钮 disabled 且 title 自证原因（不静默禁用）；
   ③成交导出走**全量** report.trades，不是屏显 tradeRows 的最近 100 笔；
   ④>100 笔时 title 如实标注屏显窗口与导出全量的差异；
   ⑤持仓双形态各自选列（adapter 快照行 {code,name,quantity,avg_cost,market_value}
     vs sources.py 逐日行 {date,security,weight,market_value}）——导错形态＝整片空列；
   ⑥净值导出按日期对齐 nav/benchmark_nav；
   ⑦导出是纯前端：api 模块一次都不许被调用。
   echarts 与子 tab 组件全 stub（同 RunReport.spec.js 惯例）。 */
import { mount } from '@vue/test-utils';
import RunReport from '@/components/RunReport.vue';
import { toCsv, downloadCsv } from '@/lib/exportCsv';

vi.mock('@/lib/exportCsv', () => ({
  toCsv: vi.fn(() => 'CSV-MOCK'),
  downloadCsv: vi.fn(),
}));
vi.mock('@/api/strategies', () => ({ getStrategy: vi.fn() }));
vi.mock('echarts', () => ({
  init: vi.fn(() => ({ setOption: vi.fn(), dispose: vi.fn(), resize: vi.fn() })),
}));
/* 注意：vi.mock 会被提升到文件顶部，**不能**写在 forEach 回调里（回调运行时
   hoist 已执行完，n 未定义）。逐个显式声明。 */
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

/* VTU v2：findAll 直接返回 DOMWrapper 数组（无 .wrappers，那是 v1 的形状） */
const buttons = (w) => w.findAll('.export-btn');
const btnByLabel = (w, label) => buttons(w)
  .find((b) => b.text().indexOf(label) === 0);
const labels = (w) => buttons(w).map((b) => b.text());

beforeEach(() => {
  toCsv.mockClear();
  downloadCsv.mockClear();
});

describe('RunReport 数据导出（W4-D）', () => {
  it('四个导出钮在场，计数即 report 上的真实条数', () => {
    const w = mountReport(baseReport({
      equity: { dates: ['2026-12-01', '2026-12-02', '2026-12-03'], nav: [1, 1.02, 0.98], benchmark_nav: [1, 1.01, 1.0] },
      trades: [
        { datetime: '2026-12-01 09:31:00', code: '000001.XSHE', name: '平安银行', side: 'buy', effect: 'open', price: 10.5, quantity: 100 },
        { datetime: '2026-12-02 14:55:00', code: '000001.XSHE', name: '平安银行', side: 'sell', effect: 'close', price: 11.2, quantity: 100 },
      ],
      metrics: [{ label: '总收益', value: '3.1%' }],
    }));
    expect(labels(w)).toEqual([
      '净值序列3', '成交明细2', '持仓0', '完整指标1',
    ]);
  });

  it('零数据的钮 disabled，且 title 说明原因（不静默禁用）', () => {
    const w = mountReport(baseReport());
    const empty = btnByLabel(w, '持仓');
    expect(empty.attributes('disabled')).toBeDefined();
    expect(empty.attributes('title')).toContain('无持仓快照');
    const eq = btnByLabel(w, '净值序列');
    expect(eq.attributes('disabled')).toBeDefined();
    expect(eq.attributes('title')).toContain('无净值序列');
  });

  it('成交导出用全量 trades（不是屏显的最近 100 笔），文件名带 source 与 id', async () => {
    const many = [];
    for (let i = 0; i < 105; i += 1) {
      many.push({
        datetime: `2026-12-01 09:${String(i % 60).padStart(2, '0')}:00`,
        code: `C${i}`, name: `名称${i}`, side: 'buy', effect: 'open',
        price: 10 + i, quantity: 100 + i,
      });
    }
    const w = mountReport(baseReport({ trades: many }));
    const btn = btnByLabel(w, '成交明细');
    expect(btn.text()).toBe('成交明细105');
    // 屏显窗口与导出全量的差异必须写在 title 上
    expect(btn.attributes('title')).toContain('导出全部 105 笔');
    expect(btn.attributes('title')).toContain('表格只显示最近 100 笔');

    await btn.trigger('click');
    expect(toCsv).toHaveBeenCalledTimes(1);
    const cols = toCsv.mock.calls[0][0];
    expect(cols.map((c) => c.key)).toEqual(
      ['datetime', 'code', 'name', 'side', 'effect', 'price', 'quantity'],
    );
    const rows = toCsv.mock.calls[0][1];
    expect(rows.length).toBe(105);
    expect(downloadCsv).toHaveBeenCalledWith('report-job-j1-trades', 'CSV-MOCK');
  });

  it('持仓快照行导 code/name/quantity/avg_cost/market_value 五列', async () => {
    const w = mountReport(baseReport({
      positions: [{ code: '600000.XSHG', name: '浦发银行', quantity: 200, avg_cost: 8.125, market_value: 1700.5 }],
      capabilities: { positions: true, target_positions: false },
    }));
    await btnByLabel(w, '持仓').trigger('click');
    const cols = toCsv.mock.calls[0][0];
    expect(cols.map((c) => c.key)).toEqual(
      ['code', 'name', 'quantity', 'avg_cost', 'market_value'],
    );
    expect(downloadCsv).toHaveBeenCalledWith('report-job-j1-positions', 'CSV-MOCK');
  });

  it('持仓逐日行（sources.py 形态）改导 date/security/weight/market_value', async () => {
    const w = mountReport(baseReport({
      positions: [
        { date: '2026-12-01', security: '600000.XSHG', weight: 0.4, market_value: 1700.5 },
        { date: '2026-12-01', security: '000001.XSHE', weight: 0.6, market_value: 2550.0 },
      ],
      capabilities: { positions: true, target_positions: false },
    }));
    expect(w.vm.positionsAreDaily).toBe(true);
    await btnByLabel(w, '持仓').trigger('click');
    const cols = toCsv.mock.calls[0][0];
    expect(cols.map((c) => c.key)).toEqual(
      ['date', 'security', 'weight', 'market_value'],
    );
    expect(toCsv.mock.calls[0][1].length).toBe(2);
  });

  it('混合形态不得误判为逐日（一条缺 security 即退回快照列）', () => {
    const w = mountReport(baseReport({
      positions: [
        { security: '600000.XSHG', weight: 0.4, market_value: 1 },
        { code: '000001.XSHE', quantity: 1, market_value: 2 },
      ],
      capabilities: { positions: true, target_positions: false },
    }));
    expect(w.vm.positionsAreDaily).toBe(false);
  });

  it('净值导出按日期对齐 nav 与 benchmark_nav，缺位不造假 0', async () => {
    const w = mountReport(baseReport({
      equity: { dates: ['d1', 'd2', 'd3'], nav: [1, 1.05], benchmark_nav: [] },
    }));
    await btnByLabel(w, '净值序列').trigger('click');
    expect(toCsv.mock.calls[0][0].map((c) => c.key)).toEqual(
      ['date', 'nav', 'benchmark_nav'],
    );
    const rows = toCsv.mock.calls[0][1];
    expect(rows.length).toBe(3);
    expect(rows[1].nav).toBe(1.05);
    // 缺位保持 undefined（工具层转空串），组件不得填 0 冒充有值
    expect(rows[2].nav).toBeUndefined();
    expect(rows[0].benchmark_nav).toBeUndefined();
  });

  it('指标导出值为屏显口径，title 已如实标注非原始数值', async () => {
    const w = mountReport(baseReport({
      metrics: [{ label: '总收益', value: '3.1%' }, { label: '夏普', value: '—' }],
    }));
    const btn = btnByLabel(w, '完整指标');
    expect(btn.attributes('title')).toContain('屏显口径');
    await btn.trigger('click');
    expect(toCsv.mock.calls[0][0].map((c) => c.label)).toEqual(['指标', '值（屏显口径）']);
  });

  it('导出零请求：api 模块一次都不被调用', async () => {
    const { getStrategy } = await import('@/api/strategies');
    const w = mountReport(baseReport({
      equity: { dates: ['d1'], nav: [1], benchmark_nav: [1] },
      trades: [{ datetime: 't', code: 'c', name: 'n', side: 'buy', effect: 'open', price: 1, quantity: 1 }],
    }));
    getStrategy.mockClear();
    await btnByLabel(w, '净值序列').trigger('click');
    await btnByLabel(w, '成交明细').trigger('click');
    expect(getStrategy).not.toHaveBeenCalled();
  });
});
