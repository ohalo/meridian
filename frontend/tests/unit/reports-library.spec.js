/* global describe, it, expect, vi, beforeEach, afterEach */
// ReportLibrary W1-2 重写规格 spec：本地过滤防抖叠加 / 表头排序 /
// 密度持久化 / 对比勾选 ≤3 / 行点击进详情 / 对比台联动。
// 请求竞态守卫（reqSeq）已由 ReportLibrary.spec.js 钉住，本文件不重复。
import { mount } from '@vue/test-utils';
import ReportLibrary from '@/pages/ReportLibrary.vue';
import CompareDrawer from '@/components/reports/CompareDrawer.vue';
import { fetchReportLibrary } from '@/api/report';

vi.mock('@/api/report', () => ({
  fetchReportLibrary: vi.fn()
}));

const ROUTER_LINK_STUB = {
  props: ['to'],
  template: '<a :href="typeof to === \'string\' ? to : to.path"><slot /></a>'
};

// 测试卫生：收集 mount 实例，afterEach 统一 unmount（防抖/hint 定时器
// 走 beforeUnmount 清理，不活到文件尾）
const wrappers = [];

function makeItem(name, over = {}) {
  return {
    report_key: `job:${name}`, source: 'job', id: name, name,
    strategy_name: `s-${name}`, status: 'FINISHED',
    metrics: { total_return: 0.1, sharpe: 1 },
    period: ['2026-01-01', '2026-06-30'],
    created_at: '2026-12-01T10:00:00',
    ...over
  };
}

async function flushPromises(times = 8) {
  for (let i = 0; i < times; i += 1) {
    await Promise.resolve();
  }
}

function mountPage(items = []) {
  fetchReportLibrary.mockResolvedValue({ items, total: items.length });
  const wrapper = mount(ReportLibrary, {
    global: {
      mocks: {
        $route: { query: {} },
        $router: {
          replace: vi.fn(() => Promise.resolve()),
          push: vi.fn(() => Promise.resolve())
        }
      },
      stubs: { 'router-link': ROUTER_LINK_STUB }
    }
  });
  wrappers.push(wrapper);
  return wrapper;
}

beforeEach(() => {
  vi.useFakeTimers();
  fetchReportLibrary.mockReset();
  window.localStorage.clear();
});

afterEach(() => {
  while (wrappers.length) wrappers.pop().unmount();
  vi.useRealTimers();
  window.localStorage.clear();
});

describe('检索条：200ms 本地过滤叠加在服务端结果上', () => {
  it('键入 200ms 即本地过滤生效，不发请求；300ms 服务端路径原样触发', async () => {
    const wrapper = mountPage([
      makeItem('Alpha'), makeItem('Beta'), makeItem('Gamma')
    ]);
    await flushPromises();
    expect(fetchReportLibrary).toHaveBeenCalledTimes(1); // 仅挂载首取

    await wrapper.find('.search-input').setValue('bet');
    await vi.advanceTimersByTimeAsync(199);
    expect(wrapper.vm.displayItems).toHaveLength(3); // 防抖未到：未过滤
    expect(fetchReportLibrary).toHaveBeenCalledTimes(1);

    await vi.advanceTimersByTimeAsync(1); // 累计 200ms：本地层生效
    expect(wrapper.vm.localQuery).toBe('bet');
    expect(wrapper.vm.displayItems.map((i) => i.name)).toEqual(['Beta']);
    expect(fetchReportLibrary).toHaveBeenCalledTimes(1); // 本地过滤零请求

    await vi.advanceTimersByTimeAsync(100); // 累计 300ms：服务端检索照发
    expect(fetchReportLibrary).toHaveBeenCalledTimes(2);
    expect(fetchReportLibrary.mock.calls[1][0]).toMatchObject({ q: 'bet', offset: 0 });
    // 叠加语义：服务端返回全量（mock 不过滤），本地层仍收敛到 Beta
    expect(wrapper.vm.displayItems.map((i) => i.name)).toEqual(['Beta']);
    expect(wrapper.vm.$router.replace).toHaveBeenCalled();
  });

  it('本地 haystack 宽于服务端 q：状态/来源标签可命中（大小写不敏感）', async () => {
    const wrapper = mountPage([
      makeItem('Alpha', { status: 'FINISHED' }),
      makeItem('Beta', { status: 'FINISHED' }),
      makeItem('Gamma', { status: 'FINISHED' })
    ]);
    await flushPromises();

    await wrapper.find('.search-input').setValue('finis');
    await vi.advanceTimersByTimeAsync(200);
    expect(wrapper.vm.displayItems).toHaveLength(3); // status 命中

    await wrapper.find('.search-input').setValue('工作台');
    await vi.advanceTimersByTimeAsync(200);
    expect(wrapper.vm.displayItems).toHaveLength(3); // sourceLabel(job)=工作台

    await wrapper.find('.search-input').setValue('');
    await vi.advanceTimersByTimeAsync(200);
    expect(wrapper.vm.displayItems).toHaveLength(3); // 清空即还原
  });

  it('回车立即提交：防抖等待作废，直发服务端检索', async () => {
    const wrapper = mountPage([makeItem('Alpha')]);
    await flushPromises();

    await wrapper.find('.search-input').setValue('delta');
    await wrapper.find('.search-input').trigger('keyup.enter');
    expect(wrapper.vm.localQuery).toBe('delta');
    expect(fetchReportLibrary).toHaveBeenCalledTimes(2);
    expect(fetchReportLibrary.mock.calls[1][0].q).toBe('delta');

    await vi.advanceTimersByTimeAsync(400); // 挂起的防抖已被作废
    expect(fetchReportLibrary).toHaveBeenCalledTimes(2);
  });
});

describe('表头点击排序（本地，默认序 = 服务端现状）', () => {
  function mountSortable() {
    return mountPage([
      makeItem('x', { metrics: { total_return: 0.3, sharpe: 3 }, created_at: '2026-12-03T10:00:00' }),
      makeItem('y', { metrics: {}, created_at: '2026-12-01T10:00:00' }), // 收益缺值
      makeItem('z', { metrics: { total_return: 0.1, sharpe: 2 }, created_at: '2026-12-02T10:00:00' })
    ]);
  }

  it('默认无排序 = 服务端原序；点收益列降序 → 再点升序，缺值恒沉底', async () => {
    const wrapper = mountSortable();
    await flushPromises();
    expect(wrapper.vm.sortKey).toBe('');
    expect(wrapper.vm.displayItems.map((i) => i.name)).toEqual(['x', 'y', 'z']);

    const retTh = wrapper.findAll('thead th')[6];
    expect(retTh.text()).toBe('收益');

    await retTh.trigger('click'); // 首跳降序
    expect(wrapper.vm.sortKey).toBe('ret');
    expect(wrapper.vm.sortDir).toBe('desc');
    expect(retTh.text()).toBe('收益 ▼');
    expect(wrapper.vm.displayItems.map((i) => i.name)).toEqual(['x', 'z', 'y']);

    await retTh.trigger('click'); // 再跳升序；null 仍沉底
    expect(wrapper.vm.sortDir).toBe('asc');
    expect(retTh.text()).toBe('收益 ▲');
    expect(wrapper.vm.displayItems.map((i) => i.name)).toEqual(['z', 'x', 'y']);
  });

  it('切换排序列：创建时间接管，指示符随列迁移', async () => {
    const wrapper = mountSortable();
    await flushPromises();

    await wrapper.findAll('thead th')[6].trigger('click'); // ret desc
    await wrapper.findAll('thead th')[8].trigger('click'); // created_at desc
    expect(wrapper.vm.sortKey).toBe('created_at');
    expect(wrapper.findAll('thead th')[6].text()).toBe('收益'); // 旧列指示收起
    expect(wrapper.findAll('thead th')[8].text()).toBe('创建时间 ▼');
    expect(wrapper.vm.displayItems.map((i) => i.name)).toEqual(['x', 'z', 'y']);
    expect(wrapper.find('.filter-note').text()).toContain('创建时间↓');
  });
});

describe('密度切换（comfort/compact，localStorage 持久化）', () => {
  it('默认 comfort；切紧凑 → class + 落盘；重载还原', async () => {
    const wrapper = mountPage([makeItem('Alpha')]);
    await flushPromises();
    expect(wrapper.vm.density).toBe('comfort');
    expect(wrapper.find('.library-page').classes()).not.toContain('density-compact');

    const buttons = wrapper.findAll('.density-toggle button');
    await buttons[1].trigger('click'); // 紧凑
    expect(wrapper.vm.density).toBe('compact');
    expect(wrapper.find('.library-page').classes()).toContain('density-compact');
    expect(window.localStorage.getItem('meridian.reports.density')).toBe('compact');

    await buttons[0].trigger('click'); // 回舒适
    expect(wrapper.vm.density).toBe('comfort');
    expect(window.localStorage.getItem('meridian.reports.density')).toBe('comfort');
  });

  it('挂载读取已存偏好：compact 直接生效', async () => {
    window.localStorage.setItem('meridian.reports.density', 'compact');
    const wrapper = mountPage([]);
    await flushPromises();
    expect(wrapper.vm.density).toBe('compact');
    expect(wrapper.find('.library-page').classes()).toContain('density-compact');
  });
});

describe('对比勾选（≤3 上限 + 对比台联动）', () => {
  async function mountFour() {
    const wrapper = mountPage([
      makeItem('a'), makeItem('b'), makeItem('c'), makeItem('d')
    ]);
    await flushPromises();
    return wrapper;
  }

  it('勾选 3 条 → 行标记 + 对比台浮出；第 4 条拒收（DOM 回拨 + 提示）', async () => {
    const wrapper = await mountFour();
    const boxes = wrapper.findAll('.row-checkbox');

    await boxes[0].setChecked(true);
    await boxes[1].setChecked(true);
    await boxes[2].setChecked(true);
    expect(wrapper.vm.selectedRows).toHaveLength(3);
    expect(wrapper.findAll('tr.data-row.is-selected')).toHaveLength(3);

    const drawer = wrapper.findComponent(CompareDrawer);
    expect(drawer.exists()).toBe(true);
    expect(drawer.props('selected')).toHaveLength(3);
    expect(drawer.text()).toContain('3/3');
    expect(wrapper.find('.drawer-spacer').exists()).toBe(true);

    await boxes[3].setChecked(true); // 超限
    expect(wrapper.vm.selectedRows).toHaveLength(3); // 拒收
    expect(boxes[3].element.checked).toBe(false); // DOM 勾选态回拨
    expect(wrapper.vm.compareHint).toContain('最多同时对比 3 条');
    expect(drawer.find('.compare-hint').text()).toContain('最多同时对比 3 条');

    await vi.advanceTimersByTimeAsync(2600); // 提示自动消退
    expect(wrapper.vm.compareHint).toBe('');
    expect(drawer.find('.compare-hint').exists()).toBe(false);
  });

  it('取消勾选即移出；对比台列头 ✕ emit remove；关闭钮清空收起', async () => {
    const wrapper = await mountFour();
    const boxes = wrapper.findAll('.row-checkbox');
    await boxes[0].setChecked(true);
    await boxes[1].setChecked(true);
    expect(wrapper.vm.selectedRows.map((i) => i.name)).toEqual(['a', 'b']);

    await boxes[0].setChecked(false); // 行内取消勾选即移出
    expect(wrapper.vm.selectedRows.map((i) => i.name)).toEqual(['b']);

    await boxes[0].setChecked(true); // 重新勾选 'a' → 两列，顺序 b、a
    const drawer = wrapper.findComponent(CompareDrawer);
    expect(drawer.findAll('.cmp-colhead')).toHaveLength(2);
    await drawer.findAll('.cmp-remove')[0].trigger('click'); // 移除首列 'b'
    expect(wrapper.vm.selectedRows.map((i) => i.name)).toEqual(['a']);

    await drawer.find('.compare-close').trigger('click');
    expect(wrapper.vm.selectedRows).toHaveLength(0);
    expect(wrapper.findComponent(CompareDrawer).find('aside.compare-drawer').exists()).toBe(false);
    expect(wrapper.find('.drawer-spacer').exists()).toBe(false);
  });
});

describe('行点击进详情（延续「打开完整报告」跳转语义）', () => {
  it('点行 → push /reports/{source}/{id}；勾选格与操作格点击不触发', async () => {
    const wrapper = mountPage([
      makeItem('Alpha', { source: 'batch', id: 'run-9', report_key: 'batch:run-9' })
    ]);
    await flushPromises();

    await wrapper.find('tr.data-row').trigger('click');
    expect(wrapper.vm.$router.push).toHaveBeenCalledWith('/reports/batch/run-9');

    await wrapper.find('td.row-select-cell').trigger('click');
    await wrapper.find('td.row-actions').trigger('click');
    expect(wrapper.vm.$router.push).toHaveBeenCalledTimes(1); // 仅行点击那次
  });
});