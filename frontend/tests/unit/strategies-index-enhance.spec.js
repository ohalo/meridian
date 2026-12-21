/* W3-B StrategiesIndex 增强批 spec（docs/superpowers/plans/2026-12-19-meridian-w3-brief.md §2 W3-B）。
   钉：①真契约灌数后报头/facet 带/目录组头在场，且 GET /api/strategies 调用串参数逐字未变
   （{limit:20, offset:0}，新能力零新增请求）；②总数口径诚实：窗口与全库分列、items.length
   不当总数；③engine/source/classification chip 即时本地过滤 + 计数 + 零值降静；④检索即时
   本地过滤 + 命中分段高亮（span 分段，禁 v-html）；⑤目录组折叠（aria-expanded/aria-controls
   不指空、折叠体 v-show 保 DOM）；⑥reasons 内联展开（非 tooltip-only）；⑦冻结行为回归
   （goView/handleRowClick 统一跳 strategy-edit，镜像行不跳）。api 走 vi.mock——不依赖后端。 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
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

vi.mock('@/api/batch', () => ({
  runStrategy: vi.fn()
}));

// 真契约形状（brief §1 实测 2026-12-19）：items 行 12 字段；total 711 而 items 只是截窗——
// 口径必须诚实：窗口数 ≠ 全库总数。folder 可为 null（归「(根目录)」）；reasons 可为空数组。
const U_ALPHA = 'a000000000000000000000000000001';
const U_BETA = 'b0000000000000000000000000000002';
const U_GAMMA = 'c0000000000000000000000000000003';
const U_DELTA = 'd0000000000000000000000000000004';
const U_EPS = 'e0000000000000000000000000000005';
const MIRROR_NAME = 'jq_0123456789abcdef0123456789abcdef';

function contractRow(overrides) {
  return {
    id: 'x',
    name: 'x',
    engine: 'jq',
    source: 'scanned',
    ref_type: 'batch_strategy',
    ref_id: '1',
    folder: 'jq_corpus',
    classification: 'runnable',
    reasons: [],
    source_path: '/srv/strategies/x.py',
    created_at: '2026-11-01T08:00:00Z',
    updated_at: '2026-12-14T08:00:00Z',
    ...overrides
  };
}

// 窗口 5 条（后端真实截窗形态）：jq×3 / rqalpha×2；根目录×2；needs_review×1（reasons 2）；
// unsupported×1（reasons 1）
const ROWS = [
  contractRow({ id: U_ALPHA, name: 'alpha_momentum', folder: 'jq_corpus/momentum', ref_id: '41' }),
  contractRow({
    id: U_BETA, name: 'beta_pairs', folder: 'jq_corpus/momentum', ref_id: '42',
    classification: 'needs_review', reasons: ['缺少复权数据', '回测窗口过短']
  }),
  contractRow({
    id: U_GAMMA, name: 'gamma_grid', engine: 'rqalpha', source: 'created',
    ref_type: 'workspace_file', ref_id: 'gamma_grid', folder: null
  }),
  contractRow({
    id: U_DELTA, name: 'delta_notebook', source: 'imported',
    ref_type: 'workspace_file', ref_id: 'delta_notebook', folder: null,
    classification: 'unsupported', reasons: ['检测到 UI 交互代码']
  }),
  contractRow({
    id: U_EPS, name: 'eps_factor_lab', engine: 'rqalpha', source: 'created',
    ref_type: 'workspace_file', ref_id: 'eps_factor_lab', folder: 'labs'
  })
];
const TOTAL = 711;

const wrappers = [];

function mountEnhance(rows = ROWS, total = TOTAL) {
  listStrategies.mockResolvedValue({ ok: true, total, items: rows.map((row) => ({ ...row })) });
  const push = vi.fn(() => Promise.resolve());
  const wrapper = mount(StrategiesIndex, {
    global: {
      mocks: {
        $router: { push }
      }
    }
  });
  wrappers.push(wrapper);
  return { wrapper, push };
}

function visibleRowNames(wrapper) {
  return wrapper.findAll('.data-row').map((tr) => tr.find('.cell-name').text());
}

function facetGroup(wrapper, label) {
  return wrapper.findAll('.facet-group')
    .find((g) => g.find('.facet-label').text() === label);
}

function facetChip(wrapper, groupLabel, chipLabel) {
  const group = facetGroup(wrapper, groupLabel);
  expect(group, `facet 组「${groupLabel}」不在场`).toBeTruthy();
  return group.findAll('button').find((b) => b.text().startsWith(chipLabel));
}

describe('StrategiesIndex W3-B 增强批（facet 过滤 / 目录分组 / 高亮 / reasons / 口径诚实）', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  afterEach(() => {
    wrappers.splice(0).forEach((w) => w.unmount());
  });

  it('真契约灌数后关键 DOM 在场；GET /api/strategies 调用串参数逐字未变', async () => {
    const { wrapper } = mountEnhance();
    await flushPromises();

    // 口径零改动锁：首页默认参数 {limit:20, offset:0}，新能力一律不新增请求/参数
    expect(listStrategies).toHaveBeenCalledTimes(1);
    expect(listStrategies).toHaveBeenCalledWith({ limit: 20, offset: 0 });

    // 报头在册数 = 全库 total（不是窗口条数）
    expect(wrapper.find('.sec-count .folio').text()).toBe('711');
    ROWS.forEach((row) => {
      expect(wrapper.text()).toContain(row.name);
    });

    // facet 带在场 + 窗口计数（初始 = 窗口出现数；词表与既有 select 同源）
    expect(facetChip(wrapper, 'engine', '聚宽').text()).toBe('聚宽 3');
    expect(facetChip(wrapper, 'engine', 'rqalpha').text()).toBe('rqalpha 2');
    expect(facetChip(wrapper, 'source', '新建').text()).toBe('新建 2');
    expect(facetChip(wrapper, 'source', '导入').text()).toBe('导入 1');
    expect(facetChip(wrapper, 'source', '扫描').text()).toBe('扫描 2');
    expect(facetChip(wrapper, 'classification', '可运行').text()).toBe('可运行 3');
    expect(facetChip(wrapper, 'classification', '待复核').text()).toBe('待复核 1');
    expect(facetChip(wrapper, 'classification', '不支持').text()).toBe('不支持 1');
    expect(facetChip(wrapper, 'classification', '非策略').text()).toBe('非策略 0');

    // 目录组头：根目录置顶，余按路径字典序；计数常驻
    const heads = wrapper.findAll('.folder-toggle');
    expect(heads.length).toBe(3);
    expect(heads[0].text()).toContain('(根目录)');
    expect(heads[0].text()).toContain('2');
    expect(heads[1].text()).toContain('jq_corpus/momentum');
    expect(heads[1].text()).toContain('2');
    expect(heads[2].text()).toContain('labs');
    expect(heads[2].text()).toContain('1');
  });

  it('总数口径诚实：窗口与全库分列呈现，items.length 不被当总数', async () => {
    const { wrapper } = mountEnhance();
    await flushPromises();

    const note = wrapper.find('.filter-note').text();
    expect(note).toContain('窗口 5 / 全库 711');
    // 未激活本地过滤时不得出现「命中」前缀（旧「命中 {{total}} 条」的假口径已退役）
    expect(note).not.toContain('命中');
    // 报头在册数与页码「共 N 条」都必须是全库 total，而非窗口 5
    expect(wrapper.find('.sec-count .folio').text()).toBe('711');
    expect(wrapper.find('.pager-meta').text()).toContain('共 711 条');
  });

  it('engine/source/classification chip 即时本地过滤 + 计数 + 零值降静（全程零新增请求）', async () => {
    const { wrapper } = mountEnhance();
    await flushPromises();

    const jqChip = facetChip(wrapper, 'engine', '聚宽');
    await jqChip.trigger('click');
    // DOM 序随目录分组：根目录组（delta）置顶，jq_corpus/momentum 组（alpha/beta）在后
    expect(visibleRowNames(wrapper)).toEqual(['delta_notebook', 'alpha_momentum', 'beta_pairs']);
    expect(jqChip.classes()).toContain('active');
    expect(listStrategies).toHaveBeenCalledTimes(1);

    // 再点同 chip = 取消选择，回全窗口
    await jqChip.trigger('click');
    expect(wrapper.findAll('.data-row').length).toBe(5);
    expect(jqChip.classes()).not.toContain('active');

    // 零值降静：jq 上下文下 source=created 计数 0 → quiet（ink-3 + 400 的类标记）
    await jqChip.trigger('click');
    const createdChip = facetChip(wrapper, 'source', '新建');
    expect(createdChip.text()).toBe('新建 0');
    expect(createdChip.classes()).toContain('quiet');

    // 交叉过滤无交集 → 命中空态与清除入口（不与「暂无登记策略」混同）
    await createdChip.trigger('click');
    expect(wrapper.findAll('.data-row').length).toBe(0);
    expect(wrapper.find('.hit-empty-row').exists()).toBe(true);
    const clearBtn = wrapper.findAll('button').find((b) => b.text() === '清除本地过滤');
    expect(clearBtn, '清除本地过滤钮不在场').toBeTruthy();
    await clearBtn.trigger('click');

    expect(wrapper.findAll('.data-row').length).toBe(5);
    expect(wrapper.find('.facet-btn.active').exists()).toBe(false);
    expect(wrapper.find('.hit-empty-row').exists()).toBe(false);
    // 全程 facet 过滤零请求：fetch 串始终只有初始一次
    expect(listStrategies).toHaveBeenCalledTimes(1);
    expect(listStrategies).toHaveBeenCalledWith({ limit: 20, offset: 0 });
  });

  it('检索框即时本地过滤 + 命中分段高亮（span 分段，禁 v-html）', async () => {
    const { wrapper } = mountEnhance();
    await flushPromises();

    await wrapper.find('.search-wrap input').setValue('momentum');

    // 即时收窄（不等 350ms 防抖的服务端换窗；本地层先行呈现）
    expect(visibleRowNames(wrapper)).toEqual(['alpha_momentum']);
    expect(wrapper.find('.cell-name').text()).toBe('alpha_momentum');
    const hits = wrapper.findAll('.cell-name .hit').map((el) => el.text());
    expect(hits).toEqual(['momentum']);
    // 高亮走分段 span，不得出现 v-html 注入面
    expect(wrapper.find('.cell-name').html()).not.toContain('<mark');
    expect(wrapper.find('.filter-note').text()).toContain('命中 1 ·');
    expect(listStrategies).toHaveBeenCalledTimes(1);
  });

  it('目录组头折叠/展开：aria-expanded + aria-controls 不指空，折叠体 v-show 保 DOM', async () => {
    const { wrapper } = mountEnhance();
    await flushPromises();

    const head = wrapper.findAll('.folder-toggle')
      .find((b) => b.text().includes('jq_corpus/momentum'));
    expect(head.attributes('aria-expanded')).toBe('true');
    const bodyId = head.attributes('aria-controls');
    expect(bodyId, '组头缺 aria-controls').toBeTruthy();
    expect(wrapper.find('#' + bodyId).exists(), 'aria-controls 指空').toBe(true);
    const trsBefore = wrapper.findAll('tbody tr').length;

    await head.trigger('click');
    expect(head.attributes('aria-expanded')).toBe('false');
    const body = wrapper.find('#' + bodyId);
    expect(String(body.attributes('style') || ''), '折叠体未 v-show 收起').toContain('display: none');
    // 折叠体保 DOM（v-show 非 v-if）：行数不变，钮不指空
    expect(wrapper.findAll('tbody tr').length).toBe(trsBefore);
    expect(wrapper.find('#' + bodyId).exists()).toBe(true);
    // 计数常驻
    expect(head.text()).toContain('2');

    await head.trigger('click');
    expect(head.attributes('aria-expanded')).toBe('true');
    expect(String(wrapper.find('#' + bodyId).attributes('style') || ''))
      .not.toContain('display: none');
  });

  it('reasons 非空行内联展开：真钮 + aria，展开体保 DOM，且不触发行跳转', async () => {
    const { wrapper, push } = mountEnhance();
    await flushPromises();

    const betaRow = wrapper.findAll('.data-row')
      .find((tr) => tr.text().includes('beta_pairs'));
    const toggle = betaRow.find('.reasons-toggle');
    expect(toggle.exists(), 'reasons 展开钮不在场').toBe(true);
    expect(toggle.text()).toContain('2');
    expect(toggle.attributes('aria-expanded')).toBe('false');
    const listId = toggle.attributes('aria-controls');
    expect(listId, '展开钮缺 aria-controls').toBeTruthy();
    const list = wrapper.find('#' + listId);
    expect(list.exists(), 'aria-controls 指空').toBe(true);
    expect(String(list.attributes('style') || '')).toContain('display: none');

    await toggle.trigger('click');
    expect(toggle.attributes('aria-expanded')).toBe('true');
    expect(list.text()).toContain('缺少复权数据');
    expect(list.text()).toContain('回测窗口过短');
    expect(String(list.attributes('style') || '')).not.toContain('display: none');
    // 展开钮不得冒泡触发行跳转
    expect(push).not.toHaveBeenCalled();

    // unsupported 行同构（reasons 计数 1）
    const deltaRow = wrapper.findAll('.data-row')
      .find((tr) => tr.text().includes('delta_notebook'));
    expect(deltaRow.find('.reasons-toggle').text()).toContain('1');

    // 无 reasons 的行不设展开钮（禁假入口）
    const alphaRow = wrapper.findAll('.data-row')
      .find((tr) => tr.text().includes('alpha_momentum'));
    expect(alphaRow.find('.reasons-toggle').exists()).toBe(false);
  });

  it('冻结行为回归：goView/handleRowClick 统一跳 strategy-edit（uuid），镜像行不跳', async () => {
    const { wrapper, push } = mountEnhance();
    await flushPromises();

    wrapper.vm.goView({ id: U_GAMMA, name: 'gamma_grid', ref_type: 'workspace_file', ref_id: 'gamma_grid' });
    expect(push).toHaveBeenCalledTimes(1);
    expect(push.mock.calls[0][0]).toEqual({
      name: 'strategy-edit',
      params: { id: U_GAMMA }
    });

    wrapper.vm.handleRowClick({ id: U_ALPHA, name: 'alpha_momentum', ref_type: 'batch_strategy', ref_id: '41' });
    expect(push).toHaveBeenCalledTimes(2);
    expect(push.mock.calls[1][0]).toEqual({
      name: 'strategy-edit',
      params: { id: U_ALPHA }
    });

    const mirrorRow = { id: 'f0000000000000000000000000000006', name: MIRROR_NAME, ref_type: 'workspace_file', ref_id: '99' };
    wrapper.vm.goView(mirrorRow);
    wrapper.vm.handleRowClick(mirrorRow);
    // 镜像行维持不跳（冻结锁）
    expect(push).toHaveBeenCalledTimes(2);
  });
});

/* ---- W4-C 收口（协调者，2026-12-19）----
   P1 原写「双击进编辑」，实测判定为**已完成项**：HEAD 的 handleRowClick 函数体就是
   goView(row) → router.push('strategy-edit')，单击行已直达编辑器（冻结
   StrategiesIndex.spec.js 与上方 ⑦ 已双重钉死）。加 dblclick 路径属冗余且有害：
   同一次手势的两次 click 会先跳走，dblclick 再在未挂载的行上触发第二次导航。
   真正的缺口是镜像行——goView 对镜像行早退，整行点击静默无反馈，用户既没跳转
   也没解释。故本批只钉「有解释」，不钉「能编辑」。 */
describe('StrategiesIndex 行点击语义（W4-C）', () => {
  it('非镜像行单击即跳 strategy-edit（编辑=唯一工作台，无需双击）', async () => {
    const { wrapper, push } = mountEnhance();
    await flushPromises();
    await wrapper.find('.data-row').trigger('click');
    expect(push).toHaveBeenCalledTimes(1);
    const arg = push.mock.calls[0][0];
    // 目录分组会重排行序，故钉「跳编辑页 + id 属于在册行」而非钉某一条具体 id
    expect(arg.name).toBe('strategy-edit');
    expect(ROWS.some((r) => r.id === arg.params.id)).toBe(true);
  });

  it('镜像行单击不跳转，但必须给出可解释提示（HEAD 在此静默 return）', async () => {
    const { wrapper, push } = mountEnhance();
    await flushPromises();
    wrapper.vm.handleRowClick({ id: 'f6', name: MIRROR_NAME, ref_type: 'workspace_file', ref_id: '99' });
    await flushPromises();
    expect(push).not.toHaveBeenCalled();
    const toast = wrapper.find('.toast');
    expect(toast.exists()).toBe(true);
    expect(toast.text()).toContain('无源码可编辑');
    expect(toast.classes()).toContain('error');
  });

  it('镜像行提示走既有 toast 通道：不新增 data 键，且定时器仍由既有 beforeUnmount 收口', async () => {
    const { wrapper } = mountEnhance();
    await flushPromises();
    wrapper.vm.handleRowClick({ id: 'f7', name: MIRROR_NAME });
    await flushPromises();
    expect(wrapper.vm.showToast).toBe(true);
    expect(wrapper.vm.toastType).toBe('error');
    // 复用既有 showMessage 通道＝复用既有 toastTimer 清理（beforeUnmount 未改），
    // 本批零新增 data 键
    expect(Object.keys(wrapper.vm.$data)).not.toContain('rowClickGuard');
    wrapper.unmount();
  });
});
