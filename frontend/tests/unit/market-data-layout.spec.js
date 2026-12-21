/* MarketData Layout mast-tabs 重立 spec（W2-A 路 A，规格
   docs/superpowers/plans/2026-12-19-meridian-w2-marketdata-brief.md §2 W2-A）。
   钉：① 七个页签按 tabs 数组顺序渲染，href 与 path 逐字一致、iconPath 落 svg；
   ② 活跃页签 aria-current="page" + is-active（唯一），其余无 aria-current；
   ③ tabs 数组内容零改动（id/label/path 序列钉死）；④ router-view 保留；
   ⑤ Layout 自身零 API 调用（axios get/post/delete/put 均不触发）。
   全部走 vi.mock axios——不依赖后端在跑。 */
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { mount, flushPromises } from '@vue/test-utils';
import MarketDataLayout from '@/pages/MarketData/Layout.vue';
import axiosInstance from '@/utils/axios';

vi.mock('@/utils/axios', () => ({
  default: { get: vi.fn(), post: vi.fn(), delete: vi.fn(), put: vi.fn() }
}));

const ROUTER_LINK_STUB = { props: ['to'], template: '<a :href="to"><slot /></a>' };

// tabs 数组契约序列（规格 §2 W2-A：内容/path/iconPath 零改动）
const TAB_IDS = ['overview', 'config', 'packages', 'vnpy', 'etfnav', 'freequote', 'logs'];
const TAB_LABELS = ['数据全景', '下载配置', 'Python包管理', 'VNPY管理', 'ETF数据', '免费行情', '运行日志'];
const TAB_PATHS = [
  '/market-data/overview',
  '/market-data/config',
  '/market-data/packages',
  '/market-data/vnpy',
  '/market-data/etf-nav',
  '/market-data/free-quote',
  '/market-data/logs'
];

const wrappers = [];

function mountLayout(routePath = '/market-data/overview') {
  const wrapper = mount(MarketDataLayout, {
    global: {
      stubs: { 'router-link': ROUTER_LINK_STUB, 'router-view': true },
      mocks: { $route: { path: routePath } }
    }
  });
  wrappers.push(wrapper);
  return wrapper;
}

describe('MarketDataLayout mast-tabs 重立（W2-A）', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('七个页签按序渲染，href/label 与 tabs 契约逐字一致', () => {
    const wrapper = mountLayout();
    const links = wrapper.findAll('nav.mast-tabs a');
    expect(links).toHaveLength(7);
    expect(links.map((l) => l.attributes('href'))).toEqual(TAB_PATHS);
    expect(links.map((l) => l.text().trim())).toEqual(TAB_LABELS);
  });

  it('iconPath 零改动落入 svg path（每页签一条）', () => {
    const wrapper = mountLayout();
    const tabs = wrapper.vm.tabs;
    expect(tabs.map((t) => t.id)).toEqual(TAB_IDS);
    const paths = wrapper.findAll('nav.mast-tabs svg path');
    expect(paths).toHaveLength(7);
    paths.forEach((p, i) => {
      expect(p.attributes('d')).toBe(tabs[i].iconPath);
    });
  });

  it('活跃页签唯一 aria-current="page" + is-active，随路由移动', () => {
    const wrapper = mountLayout('/market-data/vnpy');
    const links = wrapper.findAll('nav.mast-tabs a');
    const active = links.filter((l) => l.attributes('aria-current') === 'page');
    expect(active).toHaveLength(1);
    expect(active[0].attributes('href')).toBe('/market-data/vnpy');
    expect(active[0].classes()).toContain('is-active');
    // 非活跃页签不得带 aria-current
    const others = links.filter((l) => l.attributes('href') !== '/market-data/vnpy');
    others.forEach((l) => {
      expect(l.attributes('aria-current')).toBeUndefined();
      expect(l.classes()).not.toContain('is-active');
    });
  });

  it('overview 路由下活跃页签为数据全景', () => {
    const wrapper = mountLayout('/market-data/overview');
    const active = wrapper.findAll('nav.mast-tabs a')
      .filter((l) => l.attributes('aria-current') === 'page');
    expect(active).toHaveLength(1);
    expect(active[0].attributes('href')).toBe('/market-data/overview');
  });

  it('router-view 保留（子页承载位不变）', () => {
    const wrapper = mountLayout();
    expect(wrapper.find('.page-body router-view-stub').exists()).toBe(true);
  });

  it('Layout 自身零 API 调用（get/post/delete/put 均不触发）', async () => {
    mountLayout();
    await flushPromises();
    expect(axiosInstance.get).not.toHaveBeenCalled();
    expect(axiosInstance.post).not.toHaveBeenCalled();
    expect(axiosInstance.delete).not.toHaveBeenCalled();
    expect(axiosInstance.put).not.toHaveBeenCalled();
  });
});
