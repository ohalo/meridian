/* Packages 重写 spec（W2-C，docs/superpowers/plans/
   2026-12-19-meridian-w2-marketdata-brief.md §2/§3）。
   钉：①真实契约灌数后报头/组头/栅格条目在场；②检索即时过滤 + 命中分段高亮（禁 v-html）；
   ③本地排序 A-Z/Z-A；④组折叠；⑤comfort/compact 密度切换；⑥updated_at 龄期徽
   （0 不着色 / >7d warn / >30d danger）；⑦API 串逐字未变（/api/packages/list、
   /api/packages/refresh）。axios 走 vi.mock——不依赖后端在跑。 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { mount, flushPromises } from '@vue/test-utils';
import Packages from '@/pages/MarketData/Packages.vue';
import axiosInstance from '@/utils/axios';

vi.mock('@/utils/axios', () => ({
  default: { get: vi.fn(), post: vi.fn(), delete: vi.fn(), put: vi.fn() }
}));

/* 契约形状：{ packages: [{ name, version }], updated_at }——只有这两个字段 */
const PKGS = [
  { name: 'rqalpha', version: '2.14.4' },
  { name: 'rqdatac', version: '2.7.1' },
  { name: 'pyarrow', version: '15.0.2' },
  { name: 'pytz', version: '2024.1' },
  { name: 'aliyun-log-python-sdk', version: '0.8.0' },
  { name: 'numpy', version: '1.26.4' },
  { name: 'pandas', version: '2.2.0' },
  { name: 'requests', version: '2.31.0' },
  { name: 'six', version: '1.16.0' },
  { name: 'python-dateutil', version: '2.9.0' },
  { name: 'flask-widget', version: '1.2.3' },
  { name: 'zzz-unknown', version: '0.1.0' }
];

function updatedAtAgo(days) {
  return new Date(Date.now() - days * 86400000 - 60000).toISOString();
}

const wrappers = [];

function mountPackages(updatedAt = updatedAtAgo(2)) {
  axiosInstance.get.mockResolvedValue({ data: { packages: PKGS, updated_at: updatedAt } });
  const wrapper = mount(Packages);
  wrappers.push(wrapper);
  return wrapper;
}

describe('Packages 重写（W2-C：pip list 浏览器）', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    axiosInstance.post.mockResolvedValue({ data: { ok: true } });
  });

  afterEach(() => {
    wrappers.splice(0).forEach((w) => w.unmount());
  });

  it('契约灌数后关键 DOM 在场，且 GET /api/packages/list 逐字未变', async () => {
    const wrapper = mountPackages();
    await flushPromises();

    expect(axiosInstance.get).toHaveBeenCalledWith('/api/packages/list');
    expect(wrapper.find('.doc-title').text()).toBe('已安装的 Python 包');
    expect(wrapper.find('.folio').text()).toBe('12');

    /* 组头：rq 族计数 2；词表外落「其他」 */
    const headers = wrapper.findAll('.group-header');
    const rqHeader = headers.find((h) => h.text().includes('rq'));
    expect(rqHeader, 'rq 组头不在场').toBeTruthy();
    expect(rqHeader.text()).toContain('2');
    const otherHeader = headers.find((h) => h.text().includes('其他'));
    expect(otherHeader, '「其他」组不在场').toBeTruthy();
    expect(headers[headers.length - 1].text()).toContain('其他');

    /* 栅格条目：mono 名 + 版本 */
    expect(wrapper.text()).toContain('rqalpha');
    expect(wrapper.text()).toContain('2.14.4');
    expect(wrapper.findAll('.pkg-item').length).toBe(12);
  });

  it('检索即时过滤 + 命中片段分段高亮（无 v-html）', async () => {
    const wrapper = mountPackages();
    await flushPromises();

    await wrapper.find('input[type="text"]').setValue('rq');

    expect(wrapper.text()).toContain('rqalpha');
    expect(wrapper.text()).toContain('rqdatac');
    expect(wrapper.text()).not.toContain('numpy');
    expect(wrapper.find('.filter-note').text()).toContain('命中 2 条');

    const hits = wrapper.findAll('.hit').map((el) => el.text());
    expect(hits.length).toBeGreaterThanOrEqual(2);
    expect(hits.every((t) => t.toLowerCase() === 'rq')).toBe(true);
    /* 高亮走分段 span，不得出现 v-html 注入面 */
    expect(wrapper.find('.pkg-name').html()).not.toContain('<mark');
  });

  it('本地排序 A-Z/Z-A 快切（首组首条目随方向翻转）', async () => {
    const wrapper = mountPackages();
    await flushPromises();

    /* 默认 A-Z：py 族（计数 2，字母序先于 rq）首条目 pyarrow */
    expect(wrapper.find('.pkg-item .pkg-name').text()).toBe('pyarrow');

    const dirBtn = wrapper.findAll('button').find((b) => b.text() === 'A-Z');
    expect(dirBtn, 'A-Z/Z-A 快切钮不在场').toBeTruthy();
    await dirBtn.trigger('click');

    expect(wrapper.find('.pkg-item .pkg-name').text()).toBe('pytz');
    expect(wrapper.findAll('button').find((b) => b.text() === 'Z-A')).toBeTruthy();
  });

  it('组头点击折叠/展开（计数常驻；折叠体保 DOM，aria-controls 永不指空）', async () => {
    const wrapper = mountPackages();
    await flushPromises();

    // v-show 收＝inline display:none（jsdom 下 isVisible 不反映 v-show，直接钉 style）
    const hiddenAttr = (w) => String(w.attributes('style') || '').replace(/\s/g, '');
    const visibleGrids = () => wrapper.findAll('.pkg-grid').filter((g) => !hiddenAttr(g).includes('display:none')).length;
    const gridsBefore = visibleGrids();
    const gridsAll = wrapper.findAll('.pkg-grid').length;
    const rqHeader = wrapper.findAll('.group-header').find((h) => h.text().includes('rq'));
    expect(rqHeader.attributes('aria-expanded'), '组头缺 aria-expanded').toBe('true');
    const bodyId = rqHeader.attributes('aria-controls');
    expect(bodyId, '组头缺 aria-controls').toBeTruthy();
    expect(wrapper.find('#' + bodyId).exists(), 'aria-controls 指空').toBe(true);

    await rqHeader.trigger('click');

    expect(wrapper.findAll('.pkg-grid').length, '折叠体被 v-if 拆走（aria-controls 将指空）').toBe(gridsAll);
    expect(visibleGrids()).toBe(gridsBefore - 1);
    expect(rqHeader.attributes('aria-expanded')).toBe('false');
    expect(rqHeader.text()).toContain('2');

    await rqHeader.trigger('click');
    expect(visibleGrids()).toBe(gridsBefore);
    expect(rqHeader.attributes('aria-expanded')).toBe('true');
  });

  it('comfort/compact 密度 toggle 切换栅格类', async () => {
    const wrapper = mountPackages();
    await flushPromises();

    expect(wrapper.find('.pkg-grid').classes()).toContain('comfort');
    const densityBtn = wrapper.findAll('button').find((b) => b.text() === '标准');
    expect(densityBtn, '密度 toggle 不在场').toBeTruthy();
    await densityBtn.trigger('click');

    expect(wrapper.find('.pkg-grid').classes()).toContain('compact');
    expect(wrapper.find('.pkg-grid').classes()).not.toContain('comfort');
  });

  it('updated_at 龄期徽：近龄不着色，>7d warn，>30d danger', async () => {
    const fresh = mountPackages(updatedAtAgo(2));
    await flushPromises();
    expect(fresh.find('.age').text()).toContain('2 天前');
    expect(fresh.find('.age').classes()).not.toContain('warn');
    expect(fresh.find('.age').classes()).not.toContain('danger');

    const week = mountPackages(updatedAtAgo(10));
    await flushPromises();
    expect(week.find('.age').classes()).toContain('warn');

    const month = mountPackages(updatedAtAgo(40));
    await flushPromises();
    expect(month.find('.age').classes()).toContain('danger');
  });

  it('刷新链：POST /api/packages/refresh 后重拉列表（串逐字未变）', async () => {
    const wrapper = mountPackages();
    await flushPromises();
    expect(axiosInstance.get).toHaveBeenCalledTimes(1);

    const refreshBtn = wrapper.findAll('button').find((b) => b.text().includes('刷新'));
    expect(refreshBtn, '刷新钮不在场').toBeTruthy();
    await refreshBtn.trigger('click');
    await flushPromises();

    expect(axiosInstance.post).toHaveBeenCalledWith('/api/packages/refresh');
    expect(axiosInstance.get).toHaveBeenCalledTimes(2);
  });

  it('分组只立真成族：除「其他」外每组 >= 2 名，禁 solo 名单把 166 项切成单条分区', async () => {
    const wrapper = mountPackages();
    await flushPromises();

    const headers = wrapper.findAll('.group-header');
    expect(headers.length, '组头缺失').toBeGreaterThan(1);
    headers.forEach((h) => {
      const text = h.text();
      const count = Number((text.match(/(\d+)\s*$/) || [])[1]);
      if (text.includes('其他')) {
        expect(count).toBeGreaterThan(0);
        return;
      }
      expect(count, `组「${text}」不足 2 名仍立组`).toBeGreaterThanOrEqual(2);
    });
    // 孤包（numpy/pandas/python-dateutil 属 solo 名单）必须落进「其他」而非自成一族
    const otherHeader = headers[headers.length - 1];
    expect(otherHeader.text()).toContain('其他');
    expect(otherHeader.text().match(/(\d+)\s*$/)[1]).toBe('8');
  });
});
