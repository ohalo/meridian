import { describe, it, expect } from 'vitest';
import { mount } from '@vue/test-utils';
import StatusBar from '@/components/workbench/StatusBar.vue';

function mountBar(props = {}) {
  return mount(StatusBar, { props });
}

describe('StatusBar 工作台底部状态栏', () => {
  it('默认值：引擎 Python · RQAlpha，无代码量/加载段，右段为空', () => {
    const wrapper = mountBar();
    expect(wrapper.find('.sb-left').text()).toBe('引擎 Python · RQAlpha');
    expect(wrapper.find('.sb-right').text()).toBe('');
  });

  it('① engine/framework/codeSizeText 三值渲染', () => {
    const wrapper = mountBar({
      engine: 'PyEngine',
      framework: 'Backtrader',
      codeSizeText: '3.2k lines'
    });
    expect(wrapper.find('.sb-left').text()).toBe('引擎 PyEngine · Backtrader · 3.2k lines');
  });

  it('② codeSizeText 为空时左段无悬空 ·', () => {
    const wrapper = mountBar({ codeSizeText: '', loading: false });
    const text = wrapper.find('.sb-left').text();
    expect(text).toBe('引擎 Python · RQAlpha');
    expect(text.endsWith('·')).toBe(false);
  });

  it('③ loading 段条件：默认隐藏，true 时追加 · 加载中', () => {
    expect(mountBar().find('.sb-left').text()).not.toContain('加载中');
    const wrapper = mountBar({ loading: true });
    expect(wrapper.find('.sb-left').text()).toBe('引擎 Python · RQAlpha · 加载中');
  });

  it('④ dirty 优先于 savedAt：只显 ● 未保存，不显已保存', () => {
    const wrapper = mountBar({ dirty: true, savedAt: '09:30' });
    expect(wrapper.find('.sb-right').text()).toBe('● 未保存');
  });

  it('⑤ 非 dirty 且 savedAt 非空时渲染已保存时间', () => {
    const wrapper = mountBar({ dirty: false, savedAt: '14:05' });
    expect(wrapper.find('.sb-right').text()).toBe('已保存 14:05');
  });

  it('⑥ lastRunId 段条件 + 分隔符不悬空', () => {
    // 无 lastRunId：右段不渲染 RUN 段
    expect(mountBar({ lastRunId: '' }).find('.sb-right').text()).toBe('');

    // 仅 lastRunId：无前文，无前置 ·
    expect(mountBar({ lastRunId: 'r-20261219-01' }).find('.sb-right').text())
      .toBe('RUN r-20261219-01');

    // dirty 前文：● 未保存 · RUN …
    expect(mountBar({ dirty: true, lastRunId: 'r-20261219-01' }).find('.sb-right').text())
      .toBe('● 未保存 · RUN r-20261219-01');

    // savedAt 前文：已保存 … · RUN …
    expect(mountBar({ savedAt: '09:30', lastRunId: 'r-20261219-01' }).find('.sb-right').text())
      .toBe('已保存 09:30 · RUN r-20261219-01');
  });
});