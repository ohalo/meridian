/* EtfNav 重写 spec（W2-C，docs/superpowers/plans/
   2026-12-19-meridian-w2-marketdata-brief.md §2/§3）。
   钉：①真实契约灌数后双栏/规格行在场；②净值完整率条＝(funds-no_nav_funds)/funds
   ＋纯 CSS 宽度；③latest_nav_date 20261215→2026-12-15 + 龄期徽；④千分位
   tabular-nums；⑤路径 mono 截断 + :title；⑥缺库态＝强空态（结论 + 建议动作）；
   ⑦busy/任务态脉冲徽；⑧API 串逐字未变（status/update/rebuild）。
   axios 走 vi.mock——不依赖后端在跑。 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { mount, flushPromises } from '@vue/test-utils';
import EtfNav from '@/pages/MarketData/EtfNav.vue';
import axiosInstance from '@/utils/axios';

vi.mock('@/utils/axios', () => ({
  default: { get: vi.fn(), post: vi.fn(), delete: vi.fn(), put: vi.fn() }
}));

/* 契约形状（2026-12-19 实测）：nav_db 七字段；candidates_db 仅 exists/path */
const STATUS = {
  ok: true,
  nav_db: {
    exists: true,
    path: '/data/meridian/etf_nav.db',
    rows: 1651334,
    funds: 1853,
    no_nav_funds: 93,
    latest_nav_date: '20261215',
    last_fetched_at: '2026-12-15T16:05:00'
  },
  candidates_db: { exists: false, path: '' }
};

const wrappers = [];

function mountEtfNav(status = STATUS) {
  axiosInstance.get.mockResolvedValue({ data: status });
  const wrapper = mount(EtfNav, {
    global: { stubs: { TaskProgress: true } }
  });
  wrappers.push(wrapper);
  return wrapper;
}

function buttonByText(wrapper, text) {
  return wrapper.findAll('button').find((b) => b.text().includes(text));
}

describe('EtfNav 重写（W2-C：两库状态浏览器 + 更新触发）', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    axiosInstance.post.mockResolvedValue({ data: { task_id: 'task-9' } });
  });

  afterEach(() => {
    wrappers.splice(0).forEach((w) => w.unmount());
  });

  it('契约灌数后关键 DOM 在场，且 GET status 串逐字未变', async () => {
    const wrapper = mountEtfNav();
    await flushPromises();

    expect(axiosInstance.get).toHaveBeenCalledWith('/api/market-data/etf-nav/status');
    expect(wrapper.find('.doc-title').text()).toBe('ETF 净值数据集');
    expect(wrapper.findAll('.db-pane').length).toBe(2);
    expect(wrapper.text()).toContain('净值库 nav_db');
    expect(wrapper.text()).toContain('候选池 candidates_db');
  });

  it('rows/funds/no_nav_funds 千分位呈现（tabular-nums 由 CSS 承载）', async () => {
    const wrapper = mountEtfNav();
    await flushPromises();

    expect(wrapper.text()).toContain('1,651,334');
    expect(wrapper.text()).toContain('1,853');
    expect(wrapper.text()).toContain('93');
  });

  it('净值完整率条＝(funds-no_nav_funds)/funds，纯 CSS 宽度绑定', async () => {
    const wrapper = mountEtfNav();
    await flushPromises();

    expect(wrapper.text()).toContain('94.98%');
    expect(wrapper.text()).toContain('1,760 / 1,853');

    const fill = wrapper.find('.cov-fill');
    expect(fill.exists()).toBe(true);
    expect(fill.attributes('style')).toContain('94.98%');
  });

  it('latest_nav_date 20261215 → 2026-12-15 + 龄期徽', async () => {
    const wrapper = mountEtfNav();
    await flushPromises();

    expect(wrapper.text()).toContain('2026-12-15');

    const base = new Date(2026, 11, 15);
    const days = Math.floor((Date.now() - base.getTime()) / 86400000);
    const expected = days <= 0 ? '今日' : `${days} 天前`;
    const age = wrapper.find('.age');
    expect(age.exists()).toBe(true);
    expect(age.text()).toBe(expected);
  });

  it('路径 mono 截断 + :title 全文', async () => {
    const wrapper = mountEtfNav();
    await flushPromises();

    const pathRow = wrapper.find('.path-row');
    expect(pathRow.attributes('title')).toBe('/data/meridian/etf_nav.db');
    expect(pathRow.text()).toContain('/data/meridian/etf_nav.db');
  });

  it('candidates_db exists:false ＝强空态（一句结论 + 建议动作），非灰底感叹号', async () => {
    const wrapper = mountEtfNav();
    await flushPromises();

    const candPane = wrapper.findAll('.db-pane').find((p) => p.text().includes('候选池'));
    expect(candPane.text()).toContain('候选池库未构建');
    expect(candPane.text()).toContain('建议动作');
    expect(candPane.text()).toContain('重建候选池');
    expect(candPane.find('.db-state').text()).toBe('缺失');
  });

  it('双库皆缺：顶部强空态横幅保留（结论 + 动作引导）', async () => {
    const wrapper = mountEtfNav({
      ok: true,
      nav_db: { exists: false, path: '' },
      candidates_db: { exists: false, path: '' }
    });
    await flushPromises();

    expect(wrapper.find('.empty-hint').text()).toContain('数据集尚未构建');
    const navPane = wrapper.findAll('.db-pane').find((p) => p.text().includes('nav_db'));
    expect(navPane.text()).toContain('净值库尚未构建');
    expect(navPane.text()).toContain('增量更新净值');
  });

  it('操作带三钮 API 串与请求体逐字未变；触发后脉冲徽在场', async () => {
    const wrapper = mountEtfNav();
    await flushPromises();

    await buttonByText(wrapper, '增量更新净值').trigger('click');
    await flushPromises();
    expect(axiosInstance.post).toHaveBeenCalledWith('/api/market-data/etf-nav/update', { full: false });

    await buttonByText(wrapper, '全量更新净值').trigger('click');
    await flushPromises();
    expect(axiosInstance.post).toHaveBeenCalledWith('/api/market-data/etf-nav/update', { full: true });

    await buttonByText(wrapper, '重建候选池').trigger('click');
    await flushPromises();
    expect(axiosInstance.post).toHaveBeenCalledWith('/api/market-data/etf-candidates/rebuild', {});

    /* task_id 落位 → 脉冲徽（任务运行中）；TaskProgress  props/事件签名未变 */
    expect(wrapper.find('.pulse-badge').text()).toContain('净值任务运行中');
  });
});
