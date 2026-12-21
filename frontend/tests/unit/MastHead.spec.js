import { describe, it, expect, vi, afterEach } from 'vitest';
import { mount } from '@vue/test-utils';
import MastHead from '@/components/MastHead.vue';
import { __resetThemeForTest } from '@/theme/useTheme';

const ROUTER_LINK_STUB = { props: ['to'], template: '<a :href="to"><slot /></a>' };

function mountHead(path) {
  return mount(MastHead, {
    global: {
      stubs: { 'router-link': ROUTER_LINK_STUB },
      mocks: { $route: { path }, $router: { push: vi.fn() } }
    }
  });
}

describe('MastHead', () => {
  afterEach(() => { __resetThemeForTest(); localStorage.clear(); });

  it('品牌文案 + 六板块链接', () => {
    const wrapper = mountHead('/');
    const text = wrapper.text();
    expect(text).toContain('子午');
    expect(text).toContain('MERIDIAN');
    expect(text).toContain('量化研究台');
    const links = wrapper.findAll('.mast-link');
    expect(links).toHaveLength(6);
    expect(links.map(l => l.text())).toEqual(['概览', '策略', '回测', '实盘', '研究', '数据']);
  });

  it.each([
    ['/reports/batch/9', '回测'],
    ['/vibe', '研究'],
    ['/setup/init', '数据'],
    ['/backtest/history', '策略'],
  ])('%s 时高亮「%s」', (path, label) => {
    const wrapper = mountHead(path);
    const active = wrapper.findAll('.mast-link.is-active');
    expect(active).toHaveLength(1);
    expect(active.at(0).text()).toBe(label);
  });

  it('板块链接 aria-current：当前项 "page"，非当前项无该属性', () => {
    const wrapper = mountHead('/reports/batch/9');
    const links = wrapper.findAll('.mast-link');
    expect(links).toHaveLength(6);
    const current = links.filter((l) => l.attributes('aria-current') === 'page');
    expect(current).toHaveLength(1);
    expect(current.at(0).text()).toBe('回测');
    for (const l of links) {
      if (l.text() !== '回测') expect(l.attributes('aria-current')).toBeUndefined();
    }
  });

  it('子页签 aria-current：当前项 "true"，非当前项无该属性', () => {
    const wrapper = mountHead('/vibe');
    const subs = wrapper.findAll('.mast-sublink');
    expect(subs).toHaveLength(3);
    const current = subs.filter((s) => s.attributes('aria-current') === 'true');
    expect(current).toHaveLength(1);
    expect(current.at(0).text()).toBe('AI 研究');
    for (const s of subs) {
      if (s.text() !== 'AI 研究') expect(s.attributes('aria-current')).toBeUndefined();
    }
  });

  it('主题开关三态循环：点击写穿 localStorage', async () => {
    localStorage.setItem('meridian.theme', 'day');
    const wrapper = mountHead('/');
    const btn = wrapper.find('.theme-toggle');
    expect(btn.text()).toContain('白昼');
    await btn.trigger('click');
    expect(localStorage.getItem('meridian.theme')).toBe('night');
    expect(wrapper.find('.theme-toggle').text()).toContain('黑夜');
    await btn.trigger('click');
    expect(localStorage.getItem('meridian.theme')).toBe('auto');
    expect(wrapper.find('.theme-toggle').text()).toContain('自动');
  });

  it('板块内页签：研究板块渲染三页签且高亮当前页，单页板块无页签行', () => {
    const research = mountHead('/vibe');
    const subs = research.findAll('.mast-sublink');
    expect(subs).toHaveLength(3);
    expect(subs.map(s => s.text())).toEqual(['研究工作台', 'AI 研究', 'AI 工程']);
    expect(research.find('.mast-sublink.is-current').text()).toBe('AI 研究');
    const nested = mountHead('/batch/strategies/3');
    expect(nested.find('.mast-sublink.is-current').text()).toBe('批量回测');
    expect(mountHead('/strategies').find('.mast-sub').exists()).toBe(false);
    expect(mountHead('/market-data').find('.mast-sub').exists()).toBe(false);
  });

  it('未知路径渲染不崩：无 is-active、无页签行', () => {
    const wrapper = mountHead('/nope');
    expect(wrapper.findAll('.mast-link.is-active')).toHaveLength(0);
    expect(wrapper.find('.mast-sub').exists()).toBe(false);
  });

  it('/reports 渲染回测两页签且「报告库」is-current', () => {
    const wrapper = mountHead('/reports');
    expect(wrapper.findAll('.mast-sublink')).toHaveLength(2);
    expect(wrapper.find('.mast-sublink.is-current').text()).toBe('报告库');
  });

  it('⌘K 徽标 emit open-palette；品牌点击回概览', async () => {
    const wrapper = mountHead('/paper/3');
    await wrapper.find('.palette-chip').trigger('click');
    expect(wrapper.emitted('open-palette')).toHaveLength(1);
    await wrapper.find('.brand').trigger('click');
    // $router.push 由 mock 断言：品牌导航到 /
    expect(wrapper.vm.$router.push).toHaveBeenCalledWith('/');
  });
});

describe('MastHead 面板快捷键徽标平台感知', () => {
  // jsdom 的 navigator.platform 随宿主而变——注入确定值断言，afterEach 还原
  const originalPlatform = window.navigator.platform;
  function setPlatform(value) {
    Object.defineProperty(window.navigator, 'platform', { value, configurable: true });
  }
  afterEach(() => { setPlatform(originalPlatform); });

  it.each([
    ['MacIntel', '⌘K'],
    ['Win32', 'Ctrl K'],
  ])('platform=%s → 徽标文本 %s', (platform, label) => {
    setPlatform(platform);
    const wrapper = mountHead('/');
    expect(wrapper.find('.palette-chip').text()).toBe(label);
  });
});
