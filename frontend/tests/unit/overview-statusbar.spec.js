import { describe, it, expect } from 'vitest';
import { mount } from '@vue/test-utils';
import OverviewStatusBar from '@/components/overview/OverviewStatusBar.vue';

describe('OverviewStatusBar', () => {
  it('facts 以「 · 」连接为左段，右段按 right 注入', () => {
    const wrapper = mount(OverviewStatusBar, {
      props: { facts: ['批量 运行中', '执行中任务 1', '最新活动 12-18 08:00'], right: '自动刷新 · 5s' }
    });
    expect(wrapper.find('.osb-left').text()).toBe('批量 运行中 · 执行中任务 1 · 最新活动 12-18 08:00');
    expect(wrapper.find('.osb-right').text()).toBe('自动刷新 · 5s');
  });

  it('单条 facts 不出现悬空分隔符', () => {
    const wrapper = mount(OverviewStatusBar, { props: { facts: ['批量 空闲'] } });
    expect(wrapper.find('.osb-left').text()).toBe('批量 空闲');
    expect(wrapper.find('.osb-left').text()).not.toContain(' · ');
  });

  it('right 为空串：右段不渲染（条件分支）', () => {
    const wrapper = mount(OverviewStatusBar, { props: { facts: ['批量 空闲'], right: '' } });
    expect(wrapper.find('.osb-left').exists()).toBe(true);
    expect(wrapper.find('.osb-right').exists()).toBe(false);
  });

  it('facts 与 right 皆空：状态条整体不渲染', () => {
    const wrapper = mount(OverviewStatusBar);
    expect(wrapper.find('.ov-statusbar').exists()).toBe(false);
  });

  it('两段均携带 :title（mono 小字截断时可悬停看全）', () => {
    const wrapper = mount(OverviewStatusBar, {
      props: { facts: ['批量 运行中'], right: '自动刷新 · 5s' }
    });
    expect(wrapper.find('.osb-left').attributes('title')).toBe('批量 运行中');
    expect(wrapper.find('.osb-right').attributes('title')).toBe('自动刷新 · 5s');
  });

  it('facts 混入非数组（容错）：按空处理不崩溃', () => {
    const wrapper = mount(OverviewStatusBar, { props: { facts: null, right: '' } });
    expect(wrapper.find('.ov-statusbar').exists()).toBe(false);
  });
});