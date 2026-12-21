import { describe, it, expect } from 'vitest';
import { mount } from '@vue/test-utils';
import CommandBar from '@/components/workbench/CommandBar.vue';

const ROUTER_LINK_STUB = { props: ['to'], template: '<a :href="to"><slot /></a>' };

function mountBar(props = {}) {
  return mount(CommandBar, {
    props,
    global: { stubs: { 'router-link': ROUTER_LINK_STUB } }
  });
}

// 五钮固定 DOM 序：历史回测 / 修改策略名 / 编译调试 / 保存 / 运行回测
const buttons = (wrapper) => wrapper.findAll('.cmd-bar button');

describe('CommandBar', () => {
  it('strategyId 渲染进策略名并挂 title；空值兜底为 "-"', () => {
    const wrapper = mountBar({ strategyId: 'demo-ma-cross' });
    const name = wrapper.find('.cmd-name');
    expect(name.text()).toBe('demo-ma-cross');
    expect(name.attributes('title')).toBe('demo-ma-cross');

    const empty = mountBar();
    expect(empty.find('.cmd-name').text()).toBe('-');
  });

  it('displayName 优先于 strategyId；空 displayName 回退 strategyId', () => {
    const wrapper = mountBar({ strategyId: 'uuid-1', displayName: 'my_alpha' });
    const name = wrapper.find('.cmd-name');
    expect(name.text()).toBe('my_alpha');
    expect(name.attributes('title')).toBe('my_alpha');

    const fallback = mountBar({ strategyId: 'demo-ma-cross', displayName: '  ' });
    expect(fallback.find('.cmd-name').text()).toBe('demo-ma-cross');
  });

  it('返回链接走 backTo（默认 /strategies），eyebrow 文案逐字', () => {
    const wrapper = mountBar({ strategyId: 's1' });
    const back = wrapper.find('.cmd-back');
    expect(back.text()).toBe('‹ BACK · 返回');
    expect(back.attributes('href')).toBe('/strategies');

    const custom = mountBar({ strategyId: 's1', backTo: '/backtest/history' });
    expect(custom.find('.cmd-back').attributes('href')).toBe('/backtest/history');
  });

  it('dirty 徽条件出现/消失', async () => {
    const wrapper = mountBar({ strategyId: 's1' });
    expect(wrapper.find('.cmd-dirty').exists()).toBe(false);
    await wrapper.setProps({ dirty: true });
    expect(wrapper.find('.cmd-dirty').text()).toContain('未保存');
    await wrapper.setProps({ dirty: false });
    expect(wrapper.find('.cmd-dirty').exists()).toBe(false);
  });

  it('compileState 三态：""不渲染、ok/fail 各只渲染本片', async () => {
    const wrapper = mountBar({ strategyId: 's1' });
    expect(wrapper.find('.cmd-chip-ok').exists()).toBe(false);
    expect(wrapper.find('.cmd-chip-fail').exists()).toBe(false);

    await wrapper.setProps({ compileState: 'ok' });
    expect(wrapper.find('.cmd-chip-ok').text()).toBe('编译通过');
    expect(wrapper.find('.cmd-chip-fail').exists()).toBe(false);

    await wrapper.setProps({ compileState: 'fail' });
    expect(wrapper.find('.cmd-chip-fail').text()).toBe('编译失败');
    expect(wrapper.find('.cmd-chip-ok').exists()).toBe(false);
  });

  it('五钮各 emit 对应事件', async () => {
    const wrapper = mountBar({ strategyId: 's1' });
    const [history, rename, compile, save, run] = buttons(wrapper);
    expect(history.text()).toBe('历史回测');
    expect(rename.text()).toBe('修改策略名');
    expect(compile.text()).toBe('编译调试');
    expect(save.text()).toBe('保存');
    expect(run.text()).toBe('运行回测');

    await history.trigger('click');
    await rename.trigger('click');
    await compile.trigger('click');
    await save.trigger('click');
    await run.trigger('click');
    expect(wrapper.emitted('history')).toHaveLength(1);
    expect(wrapper.emitted('rename')).toHaveLength(1);
    expect(wrapper.emitted('compile')).toHaveLength(1);
    expect(wrapper.emitted('save')).toHaveLength(1);
    expect(wrapper.emitted('run')).toHaveLength(1);
  });

  it('禁用矩阵：忙碌态禁对应钮，空 strategyId 禁改名/编译/运行', async () => {
    const base = mountBar({ strategyId: 's1' });
    expect(buttons(base).map((b) => b.attributes('disabled'))).toEqual([undefined, undefined, undefined, undefined, undefined]);

    const renaming = mountBar({ strategyId: 's1', renaming: true });
    expect(buttons(renaming)[1].attributes('disabled')).toBeDefined();
    expect(buttons(renaming)[2].attributes('disabled')).toBeUndefined();

    const compiling = mountBar({ strategyId: 's1', compiling: true });
    expect(buttons(compiling)[2].attributes('disabled')).toBeDefined();
    expect(buttons(compiling)[1].attributes('disabled')).toBeUndefined();

    const saving = mountBar({ strategyId: 's1', saving: true });
    expect(buttons(saving)[3].attributes('disabled')).toBeDefined();
    expect(buttons(saving)[4].attributes('disabled')).toBeUndefined();

    const empty = mountBar();
    const [, rename, compile, , run] = buttons(empty);
    expect(rename.attributes('disabled')).toBeDefined();
    expect(compile.attributes('disabled')).toBeDefined();
    expect(run.attributes('disabled')).toBeDefined();
    // 历史回测查的是本策略的历史，空 strategyId 与改名/编译同禁（HEAD 逐字）；主组保存不依赖 strategyId
    expect(buttons(empty)[0].attributes('disabled')).toBeDefined();
    expect(buttons(empty)[3].attributes('disabled')).toBeUndefined();

    // dirty 徽不影响按钮禁用
    await base.setProps({ dirty: true });
    expect(buttons(base).map((b) => b.attributes('disabled'))).toEqual([undefined, undefined, undefined, undefined, undefined]);
  });

  it('三元文案：renaming/compiling/saving 切换进行中措辞', async () => {
    const wrapper = mountBar({ strategyId: 's1' });
    await wrapper.setProps({ renaming: true, compiling: true, saving: true });
    const [, rename, compile, save] = buttons(wrapper);
    expect(rename.text()).toBe('改名中...');
    expect(compile.text()).toBe('编译中...');
    expect(save.text()).toBe('保存中...');

    await wrapper.setProps({ renaming: false, compiling: false, saving: false });
    expect(buttons(wrapper)[1].text()).toBe('修改策略名');
    expect(buttons(wrapper)[2].text()).toBe('编译调试');
    expect(buttons(wrapper)[3].text()).toBe('保存');
  });

  // 统一策略子系统（T4）：engine 徽纯展示 + canRename 能力门控
  it('engine 徽：有值渲染文本、空值不渲染，且不影响五钮 DOM 序', async () => {
    const wrapper = mountBar({ strategyId: 's1' });
    expect(wrapper.find('.cmd-engine').exists()).toBe(false);

    await wrapper.setProps({ engine: 'jq' });
    const chip = wrapper.find('.cmd-engine');
    expect(chip.exists()).toBe(true);
    expect(chip.text()).toBe('jq');
    // 徽非按钮：五钮 DOM 序锁死（历史/改名/编译/保存/运行）
    expect(buttons(wrapper).map((b) => b.text())).toEqual(['历史回测', '修改策略名', '编译调试', '保存', '运行回测']);

    await wrapper.setProps({ engine: '' });
    expect(wrapper.find('.cmd-engine').exists()).toBe(false);
  });

  it('canRename=false 隐藏改名钮；默认 true 保持可见（stem 模式/旧后端零变化）', async () => {
    const wrapper = mountBar({ strategyId: 's1' });
    expect(buttons(wrapper)).toHaveLength(5);

    await wrapper.setProps({ canRename: false });
    expect(buttons(wrapper).map((b) => b.text())).toEqual(['历史回测', '编译调试', '保存', '运行回测']);
    expect(wrapper.find('.cmd-bar').text()).not.toContain('修改策略名');

    await wrapper.setProps({ canRename: true });
    expect(buttons(wrapper)).toHaveLength(5);
  });
});
