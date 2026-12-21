import { describe, it, expect } from 'vitest';
import { mount } from '@vue/test-utils';
import ConsolePanel from '@/components/workbench/ConsolePanel.vue';

// jsdom 无布局：scrollHeight/clientHeight 以常量 mock，scrollTop 定义为可写普通值以便观察组件赋值
function mockScroll(el, { scrollHeight = 500, clientHeight = 200 } = {}) {
  Object.defineProperty(el, 'scrollHeight', { configurable: true, value: scrollHeight });
  Object.defineProperty(el, 'clientHeight', { configurable: true, value: clientHeight });
  Object.defineProperty(el, 'scrollTop', { configurable: true, value: 0, writable: true });
}

describe('ConsolePanel', () => {
  it('outputText 渲染进 pre.log', () => {
    const wrapper = mount(ConsolePanel, { props: { outputText: 'line1\nline2\n' } });
    const pre = wrapper.find('pre.log');
    expect(pre.exists()).toBe(true);
    expect(pre.element.textContent).toBe('line1\nline2\n');
  });

  it('两钮分别 emit fetch / clear', async () => {
    const wrapper = mount(ConsolePanel, { props: { lastRunId: 'run-1' } });
    const [fetchBtn, clearBtn] = wrapper.findAll('button.row-action');
    await fetchBtn.trigger('click');
    expect(wrapper.emitted('fetch')).toHaveLength(1);
    expect(wrapper.emitted('clear')).toBeUndefined();
    await clearBtn.trigger('click');
    expect(wrapper.emitted('clear')).toHaveLength(1);
  });

  it('拉取钮文案与 disabled 矩阵：无 lastRunId 或 loadingLog 均禁用', () => {
    const noRun = mount(ConsolePanel);
    const noRunBtn = noRun.find('button.row-action');
    expect(noRunBtn.text()).toContain('拉取日志');
    expect(noRunBtn.attributes('disabled')).toBeDefined();

    const ready = mount(ConsolePanel, { props: { lastRunId: 'run-1' } });
    expect(ready.find('button.row-action').attributes('disabled')).toBeUndefined();

    const loading = mount(ConsolePanel, { props: { lastRunId: 'run-1', loadingLog: true } });
    const loadingBtn = loading.find('button.row-action');
    expect(loadingBtn.text()).toContain('拉取中...');
    expect(loadingBtn.attributes('disabled')).toBeDefined();

    const noRunLoading = mount(ConsolePanel, { props: { loadingLog: true } });
    expect(noRunLoading.find('button.row-action').attributes('disabled')).toBeDefined();
  });

  it('自动跟随：新日志到达（变长）即滚到底，即使当前不在底部', async () => {
    const wrapper = mount(ConsolePanel, { props: { outputText: 'first\n' } });
    const el = wrapper.find('pre.log').element;
    mockScroll(el); // 500 - 0 - 200 = 300px 离底，非贴底；靠「变长」触发跟随
    await wrapper.setProps({ outputText: 'first\nsecond\n' });
    await wrapper.vm.$nextTick();
    expect(el.scrollTop).toBe(500);
  });

  it('自动跟随：贴近底部时的等长更新也滚到底（用户正在读尾部）', async () => {
    const wrapper = mount(ConsolePanel, { props: { outputText: 'aaa' } });
    const el = wrapper.find('pre.log').element;
    mockScroll(el);
    el.scrollTop = 290; // 500 - 290 - 200 = 10 < 40，贴底
    await wrapper.setProps({ outputText: 'bbb' }); // 等长，非变长
    await wrapper.vm.$nextTick();
    expect(el.scrollTop).toBe(500);
  });

  it("自动跟随：上滚阅读时非变长变更不强拉到底", async () => {
    const wrapper = mount(ConsolePanel, { props: { outputText: 'aaa\nbbb\nccc\n' } });
    const el = wrapper.find('pre.log').element;
    mockScroll(el);
    el.scrollTop = 0; // 用户上滚阅读
    await wrapper.setProps({ outputText: 'aaa\n' }); // 内容收缩，非变长
    await wrapper.vm.$nextTick();
    expect(el.scrollTop).toBe(0);
  });

  it("清空（置空）后不滚且不抛错", async () => {
    const wrapper = mount(ConsolePanel, { props: { outputText: 'lots of logs\n' } });
    const el = wrapper.find('pre.log').element;
    mockScroll(el);
    el.scrollTop = 0;
    await wrapper.setProps({ outputText: '' });
    await wrapper.vm.$nextTick();
    expect(el.scrollTop).toBe(0); // 未触发滚动赋值（否则会变为 500）
  });
});