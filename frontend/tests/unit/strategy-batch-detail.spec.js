/* StrategyBatchDetail 收编切换 spec（H4，docs/superpowers/plans/
   2026-12-19-unified-strategy-subsystem.md §5.4）。
   钉：① history 块退役为「查看完整运行史 →」链接，href = 统一运行史中心
   上下文模式 /backtest/history?strategy_id=<route.params.id>（语料 batch id，
   统一端点多形解析覆盖）；② 运行史表格/时间线不再渲染、runs 拉取 API 已从
   batch 导出层退役；③ 保留区回归：页头（策略名/分类徽）+ 源代码
   只读区 + 页头运行触发钮。全部 API 走 vi.mock——不依赖后端在跑。 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { mount, flushPromises } from '@vue/test-utils';
import StrategyBatchDetail from '@/pages/StrategyBatchDetail.vue';
import {
  getStrategyDetail, getStrategySource, runStrategy
} from '@/api/batch';

vi.mock('@/api/batch', () => ({
  getStrategyDetail: vi.fn(),
  getStrategySource: vi.fn(),
  runStrategy: vi.fn(),
  rerunRun: vi.fn()
}));

// 语料 batch id = batch_strategies.id（uuid4().hex，registry.py 同构）
const BATCH_ID = 'f0e1d2c3b4a5968778695a4b3c2d1e0f';
const ROUTER_LINK_STUB = { props: ['to'], template: '<a :href="to"><slot /></a>' };

const STRATEGY = {
  id: BATCH_ID,
  name: 'dual_thrust_jq',
  source_path: '/corpus/dual_thrust_jq.py',
  folder: 'corpus',
  classification: 'runnable',
  file_size: 2048,
  reasons: [],
  features: { benchmark: '000300.XSHG', code_lines: 42 }
};

const wrappers = [];

function mountDetail(id = BATCH_ID) {
  const wrapper = mount(StrategyBatchDetail, {
    global: {
      stubs: { 'router-link': ROUTER_LINK_STUB },
      mocks: {
        $route: { params: { id } },
        $router: { push: vi.fn(() => Promise.resolve()) }
      }
    }
  });
  wrappers.push(wrapper);
  return wrapper;
}

function linkByText(wrapper, text) {
  return wrapper.findAll('a').find((a) => a.text().includes(text));
}

describe('StrategyBatchDetail 收编切换（§5.4 history 块退役为链接）', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    getStrategyDetail.mockResolvedValue({ ok: true, strategy: STRATEGY });
    getStrategySource.mockResolvedValue({
      ok: true,
      content: 'def initialize(context):\n    set_benchmark("000300.XSHG")\n',
      line_count: 2, file_size: 64, truncated: false,
      source_path: STRATEGY.source_path
    });
    runStrategy.mockResolvedValue({ ok: true });
  });

  afterEach(() => {
    wrappers.splice(0).forEach((w) => w.unmount());
  });

  it('「查看完整运行史 →」链接 → 统一运行史中心上下文模式（strategy_id=route batch id）', async () => {
    const wrapper = mountDetail();
    await flushPromises();

    const link = linkByText(wrapper, '查看完整运行史');
    expect(link, 'history 退役链接不在场').toBeTruthy();
    expect(link.text()).toContain('查看完整运行史');
    expect(link.attributes('href'))
      .toBe(`/backtest/history?strategy_id=${BATCH_ID}`);
  });

  it('运行史表格/时间线不再渲染；runs 拉取 API 已从 batch 导出层退役', async () => {
    const wrapper = mountDetail();
    await flushPromises();

    // 运行历史表格退役（.table=旧运行史表；.code-table 为源码表不在此列）
    expect(wrapper.find('.table').exists()).toBe(false);
    expect(wrapper.text()).not.toContain('重跑');
    expect(wrapper.text()).not.toContain('运行时间线');
    // 旧 runs 驱动件同退役（API 导出已删除，本页不再具备该请求入口）
  });

  it('保留区回归：页头（策略名/分类徽/运行触发钮）+ 源代码只读区在场', async () => {
    const wrapper = mountDetail();
    await flushPromises();

    // 页头
    expect(wrapper.find('.doc-title').text()).toBe(STRATEGY.name);
    expect(wrapper.find('.class-badge').exists()).toBe(true);
    expect(wrapper.find('.doc-submeta').exists()).toBe(true);
    const runBtn = wrapper.findAll('button').find((b) => b.text().includes('回测'));
    expect(runBtn, '页头运行触发钮应保留').toBeTruthy();

    // 源代码只读区（只读呈现，非编辑器）
    expect(wrapper.find('.source-disclosure').exists()).toBe(true);
    expect(wrapper.find('.code-table').exists()).toBe(true);
    expect(wrapper.text()).toContain('set_benchmark');
  });
});
