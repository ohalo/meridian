/* 裁决 C：/batch「策略清单」整表退役 spec
   （docs/superpowers/plans/2026-12-20-meridian-w14-batch-inventory-retirement.md）。
   背景（用户实报「#/batch 这个怎么有两个列表」）：本页曾有两条同级 fleet-section——
   Backtest Runs · 回测结果（1602 行）与 Strategy Inventory · 策略清单（694 行语料），
   后者的分类/原因/目录/单策略回测与「策略管理」逐字同义。同义能力两处主人＝用户每次
   都要猜哪张是真的。裁决 C：本页只留「发起 + 进度 + 结果」，清册唯一主人＝策略管理。
   钉：
     G1 本页只剩一条 fleet-section，清册 DOM/状态位/方法零残留（半迁移即红）；
     G2 listStrategies(@/api/batch) 只为目录 facet 被调一次且参数逐字 (limit:1)——
        不再拉清单分页（拉清单必然带 offset/classification/q 等分页过滤参数）；
     G3 页头 可回测/不支持/待复核 三个计数变深链，目标 query 逐字；在册/收益统计不链接；
     G4 清册交接链接在场且指向 /strategies；runs 目录筛选仍吃 folders facet；
     G5 空态文案指回「策略管理」，不再提已退役的页内「扫描语料库」入口；
     G6 源码级：退役方法名不得再出现在本页（轮询收尾曾残留 fetchInventory 调用，
        批次跑完即 TypeError——jsdom 挂载测不到那条 5s 定时器分支，只能钉文本）。
   全部 API 走 vi.mock——不依赖后端在跑。 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { mount, flushPromises } from '@vue/test-utils';
import fs from 'fs';
import path from 'path';
import StrategyBatch from '@/pages/StrategyBatch.vue';
import { listStrategies, listRuns, getSummary, getProgress } from '@/api/batch';

vi.mock('@/api/batch', () => ({
  listStrategies: vi.fn(),
  listRuns: vi.fn(),
  getSummary: vi.fn(),
  getProgress: vi.fn(),
  startBatch: vi.fn(),
  stopBatch: vi.fn(),
  rerunRun: vi.fn(),
  getRunLog: vi.fn()
}));
vi.mock('@/api/strategies', () => ({ listStrategies: vi.fn() }));

const ROUTER_LINK_STUB = { props: ['to'], template: '<a :href="to"><slot /></a>' };
const PAGE_SOURCE = fs.readFileSync(
  path.resolve(__dirname, '../../src/pages/StrategyBatch.vue'), 'utf8'
);

const RUN = {
  id: 'run0000000000000000000000000001',
  strategy_id: 'f0e1d2c3b4a5968778695a4b3c2d1e0f',
  strategy_name: 'alpha_momentum',
  folder: 'jq_corpus/momentum',
  status: 'success',
  total_return: 0.18,
  annual_return: 0.21,
  max_drawdown: -0.07,
  sharpe: 1.62,
  trade_count: 88,
  run_seconds: 41,
  created_at: '2026-12-18T09:12:00'
};

const SUMMARY = {
  ok: true,
  inventory: { runnable: 600, unsupported: 20, needs_review: 50, not_strategy: 24 },
  return_stats: { avg: 0.1234, positive_ratio: 0.6 }
};
const FOLDERS = {
  ok: true,
  folders: [{ folder: 'jq_corpus', n: 694 }, { folder: 'labs', n: 8 }]
};

const wrappers = [];

function mountBatch(runs = [RUN]) {
  getSummary.mockResolvedValue({ ...SUMMARY });
  listStrategies.mockResolvedValue({ ...FOLDERS });
  listRuns.mockResolvedValue({ ok: true, total: 1602, runs: runs.map((r) => ({ ...r })) });
  getProgress.mockResolvedValue({ ok: true, progress: {} });
  const wrapper = mount(StrategyBatch, {
    global: {
      stubs: { 'router-link': ROUTER_LINK_STUB },
      mocks: { $route: { query: {} }, $router: { push: vi.fn(() => Promise.resolve()) } }
    }
  });
  wrappers.push(wrapper);
  return wrapper;
}

// 组件包装器才有 props()（DOM 包装器没有）——深链目标要按 to prop 逐字比，
// 不能只看渲染出来的 href（stub 的 href 对对象 to 只会是 [object Object]）。
function linkByClass(wrapper, cls) {
  return wrapper.findAllComponents(ROUTER_LINK_STUB)
    .filter((node) => node.classes().includes(cls));
}

describe('/batch 策略清单退役（裁决 C：清册唯一主人＝策略管理）', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  afterEach(() => {
    wrappers.splice(0).forEach((w) => w.unmount());
  });

  it('G1 只剩一条 fleet-section，清册 DOM 与状态位零残留', async () => {
    const wrapper = await mountBatch();
    await flushPromises();
    expect(wrapper.findAll('.fleet-section')).toHaveLength(1);
    const text = wrapper.text();
    expect(text).not.toContain('Strategy Inventory');
    expect(text).not.toContain('策略清单');
    // 半迁移残留：清册专属状态位/方法不得还在
    ['inventory', 'invListTotal', 'invOffset', 'invFilters', 'loadingInv'].forEach((key) => {
      expect(wrapper.vm[key], key).toBeUndefined();
    });
    ['fetchInventory', 'loadMoreInv', 'handleRunSingle', 'classLabel'].forEach((key) => {
      expect(wrapper.vm[key], key).toBeUndefined();
    });
    // 页头在册总数仍在（吃 summary.inventory，与退役的清单表无关）
    expect(wrapper.find('.mast-id').text()).toContain('694');
  });

  it('G2 batch.listStrategies 只为目录 facet 调一次（limit:1），不再拉清单分页', async () => {
    await mountBatch();
    await flushPromises();
    expect(listStrategies).toHaveBeenCalledTimes(1);
    expect(listStrategies).toHaveBeenCalledWith({ limit: 1 });
    expect(listRuns).toHaveBeenCalledTimes(1);
  });

  it('G3 页头三个计数是深链且 query 逐字；在册/收益统计保持非链接', async () => {
    const wrapper = await mountBatch();
    await flushPromises();
    const counts = linkByClass(wrapper, 'mast-count-link');
    expect(counts).toHaveLength(3);
    expect(counts.map((node) => node.props('to'))).toEqual([
      { path: '/strategies', query: { classification: 'runnable' } },
      { path: '/strategies', query: { classification: 'unsupported' } },
      { path: '/strategies', query: { classification: 'needs_review' } }
    ]);
    expect(counts.map((node) => node.text())).toEqual(['可回测 600', '不支持 20', '待复核 50']);
    expect(wrapper.find('.mast-id').text()).toContain('平均收益 +12.34%');
  });

  it('G4 清册交接链接指向 /strategies；runs 目录筛选吃 folders facet', async () => {
    const wrapper = await mountBatch();
    await flushPromises();
    const handoff = linkByClass(wrapper, 'kicker-link');
    expect(handoff).toHaveLength(1);
    expect(handoff[0].props('to')).toBe('/strategies');
    expect(handoff[0].text()).toContain('在册策略清册');

    const folderSelect = wrapper.findAll('select').find(
      (node) => node.element.options.length > 1
        && node.element.options[0].text === '全部目录'
    );
    expect(folderSelect, 'runs 目录筛选 select 不在场').toBeTruthy();
    expect(folderSelect.element.options[1].textContent.trim()).toBe('jq_corpus（694）');
    await folderSelect.setValue('jq_corpus');
    expect(listRuns).toHaveBeenLastCalledWith(
      expect.objectContaining({ folder: 'jq_corpus' })
    );
  });

  it('G5 空态文案指回策略管理，不再提已退役的页内扫描入口', async () => {
    const wrapper = await mountBatch([]);
    await flushPromises();
    listRuns.mockResolvedValue({ ok: true, total: 0, runs: [] });
    await wrapper.vm.fetchRuns(true);
    const text = wrapper.text();
    expect(text).toContain('在册策略的分类与原因清册见「策略管理」');
    expect(text).not.toContain('扫描语料库');
  });

  it('G6 源码级：退役方法名不再出现在本页（轮询收尾残留调用即运行时炸）', () => {
    ['fetchInventory', 'loadMoreInv', 'handleRunSingle', 'classLabel'].forEach((name) => {
      expect(PAGE_SOURCE, name).not.toContain(name);
    });
    expect(PAGE_SOURCE).not.toContain('Strategy Inventory');
  });
});
