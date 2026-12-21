/* /strategies 目录筛选 + 深链承接 spec（裁决 C 的承接侧，
   docs/superpowers/plans/2026-12-20-meridian-w14-batch-inventory-retirement.md）。
   背景：/batch 的策略清单退役后，「按目录筛」与「按可运行性复核」的唯一主人是本页。
   原本页只有 source/classification 两个服务端 select——目录维度留在语料侧接口
   （app/batch/inventory.py），跨不动统一登记表；后端已把 folder 前缀过滤 + folders
   facet 搬到 GET /api/strategies（见 backtest/tests/test_strategies_unified_api.py）。
   钉：
     H1 无深链时请求串逐字 {limit:20, offset:0}（零新增请求参数，老口径不破）；
     H2 目录下拉来自服务端 folders facet，带计数；根目录行（folder 空串）不给选项
        ——后端 folder 沿用 `if folder:` 真值语义，空串＝不过滤，给了就是点了没反应的假筛子；
     H3 深链 ?classification=/?source=/?folder=/?q= 灌进筛选并直达服务端参数（可分享链接）；
     H4 白名单外的脏值一律忽略（宁可不筛选，也不能把乱码塞进服务端参数）；
     H5 手选目录 → 回到第 1 页并按 folder 前缀重查；切回「全部目录」→ 不带 folder 参数；
     H6 同路由只换 query（地址栏改深链/书签）不重新挂载 → 仍按新 URL 重灌并重查，
        query 里没有的维度复位为「全部」（否则页头计数深链点了没反应）；
     H7 深链带 q 只发一次请求：q 已随首请求带上，keyword 防抖不得补发第二条同样的。
   全部 API 走 vi.mock——不依赖后端在跑。 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { reactive } from 'vue';
import { mount, flushPromises } from '@vue/test-utils';
import StrategiesIndex from '@/pages/StrategiesIndex.vue';
import { listStrategies } from '@/api/strategies';

vi.mock('@/api/strategies', () => ({
  listStrategies: vi.fn(),
  createStrategy: vi.fn(),
  importStrategy: vi.fn(),
  scanStrategies: vi.fn(),
  deleteStrategy: vi.fn(),
  startBatch: vi.fn()
}));
vi.mock('@/api/batch', () => ({ runStrategy: vi.fn() }));

const ROWS = [
  {
    id: 'a00000000000000000000000000000001',
    name: 'alpha_momentum',
    engine: 'jq',
    source: 'scanned',
    ref_type: 'batch_strategy',
    ref_id: '41',
    folder: 'jq_corpus/momentum',
    classification: 'needs_review',
    reasons: ['缺少复权数据'],
    source_path: '/srv/strategies/alpha.py',
    created_at: '2026-11-01T08:00:00Z',
    updated_at: '2026-12-14T08:00:00Z'
  }
];
const FOLDERS = [
  { folder: '', n: 3 },
  { folder: 'jq_corpus', n: 640 },
  { folder: 'labs', n: 51 }
];

const wrappers = [];

function mountIndex(query = {}) {
  listStrategies.mockResolvedValue({ ok: true, total: 694, items: ROWS.slice(), folders: FOLDERS });
  const route = reactive({ query });
  const wrapper = mount(StrategiesIndex, {
    global: {
      mocks: {
        $route: route,
        $router: { push: vi.fn(() => Promise.resolve()) }
      }
    }
  });
  wrappers.push(wrapper);
  wrapper.vm.$testRoute = route; // H6 用：换 query 而不重新挂载
  return wrapper;
}

const settle = (ms = 500) => new Promise((resolve) => { setTimeout(resolve, ms); });

function folderSelect(wrapper) {
  const found = wrapper.findAll('select').find(
    (node) => node.element.options.length
      && node.element.options[0].text === '全部目录'
  );
  expect(found, '目录筛选 select 不在场').toBeTruthy();
  return found;
}

function optionLabels(select) {
  return Array.from(select.element.options).map((opt) => opt.textContent.trim());
}

describe('/strategies 目录筛选与深链承接（裁决 C 承接侧）', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  afterEach(() => {
    wrappers.splice(0).forEach((w) => w.unmount());
  });

  it('H1 无深链：请求串逐字 {limit:20, offset:0}，目录 facet 不额外发请求', async () => {
    mountIndex();
    await flushPromises();
    expect(listStrategies).toHaveBeenCalledTimes(1);
    expect(listStrategies).toHaveBeenCalledWith({ limit: 20, offset: 0 });
  });

  it('H2 目录下拉吃服务端 facet 带计数；根目录行不给选项', async () => {
    const wrapper = await mountIndex();
    await flushPromises();
    const select = folderSelect(wrapper);
    expect(optionLabels(select)).toEqual(['全部目录', 'jq_corpus（640）', 'labs（51）']);
    expect(wrapper.vm.filters.folder).toBe('');
  });

  it('H3 深链 classification/folder/q 直达服务端参数，并回填控件', async () => {
    const wrapper = await mountIndex({
      classification: 'needs_review', folder: 'jq_corpus', q: 'alpha'
    });
    await flushPromises();
    expect(listStrategies).toHaveBeenCalledWith({
      limit: 20, offset: 0, classification: 'needs_review', folder: 'jq_corpus', q: 'alpha'
    });
    expect(wrapper.vm.filters).toEqual({ source: '', classification: 'needs_review', folder: 'jq_corpus' });
    expect(wrapper.vm.keyword).toBe('alpha');
    const selects = wrapper.findAll('select');
    expect(selects[1].element.value).toBe('needs_review');
    expect(folderSelect(wrapper).element.value).toBe('jq_corpus');
  });

  it('H4 白名单外的脏值忽略：不进控件也不进请求串', async () => {
    const wrapper = await mountIndex({ classification: 'DROP TABLE', source: 'root' });
    await flushPromises();
    expect(wrapper.vm.filters).toEqual({ source: '', classification: '', folder: '' });
    expect(listStrategies).toHaveBeenCalledWith({ limit: 20, offset: 0 });
  });

  it('H5 手选目录回第 1 页并按前缀重查；切回全部目录不带 folder', async () => {
    const wrapper = await mountIndex();
    await flushPromises();
    wrapper.vm.currentPage = 3;
    const select = folderSelect(wrapper);
    await select.setValue('labs');
    await flushPromises();
    expect(listStrategies).toHaveBeenLastCalledWith({ limit: 20, offset: 0, folder: 'labs' });
    expect(wrapper.vm.currentPage).toBe(1);
    await select.setValue('');
    await flushPromises();
    expect(listStrategies).toHaveBeenLastCalledWith({ limit: 20, offset: 0 });
  });

  it('H6 同路由换 query 不重新挂载：按新 URL 重灌，缺项维度复位', async () => {
    const wrapper = await mountIndex({ classification: 'needs_review', folder: 'labs' });
    await flushPromises();
    expect(listStrategies).toHaveBeenLastCalledWith({
      limit: 20, offset: 0, classification: 'needs_review', folder: 'labs'
    });
    wrapper.vm.$testRoute.query = { source: 'created' };
    await flushPromises();
    expect(wrapper.vm.filters).toEqual({ source: 'created', classification: '', folder: '' });
    expect(wrapper.vm.currentPage).toBe(1);
    expect(listStrategies).toHaveBeenLastCalledWith({ limit: 20, offset: 0, source: 'created' });
    const selects = wrapper.findAll('select');
    expect(selects[0].element.value).toBe('created');
    expect(selects[1].element.value).toBe('');
    expect(folderSelect(wrapper).element.value).toBe('');
  });

  it('H7 深链带 q 只发一条请求（防抖不补发重复请求）', async () => {
    const wrapper = await mountIndex({ q: 'alpha' });
    await flushPromises();
    expect(listStrategies).toHaveBeenCalledTimes(1);
    expect(listStrategies).toHaveBeenCalledWith({ limit: 20, offset: 0, q: 'alpha' });
    await settle(500); // keyword 防抖窗口 350ms：真补发了就会在这里多出一条
    expect(listStrategies).toHaveBeenCalledTimes(1);
    // 抑制只针对深链灌入这一次；用户手打仍要走防抖
    wrapper.vm.keyword = 'beta';
    await settle(500);
    expect(listStrategies).toHaveBeenLastCalledWith({ limit: 20, offset: 0, q: 'beta' });
  });
});
