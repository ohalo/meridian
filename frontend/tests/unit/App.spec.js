import { describe, it, expect, afterEach } from 'vitest';
import { mount, flushPromises } from '@vue/test-utils';
import App from '@/App.vue';

// 三个子组件全部 stub 成简单 div：App 全局键逻辑不依赖它们的真实行为。
const MastHeadStub = { name: 'MastHead', template: '<div class="masthead-stub" />' };
const CommandPaletteStub = { name: 'CommandPalette', template: '<div class="palette-stub" />' };
const ResearchNotebookStub = { name: 'ResearchNotebook', template: '<div class="notebook-stub" />' };

function mountApp() {
  return mount(App, {
    attachTo: document.body,
    global: {
      stubs: {
        MastHead: MastHeadStub,
        CommandPalette: CommandPaletteStub,
        ResearchNotebook: ResearchNotebookStub,
        'router-view': { template: '<div class="router-view-stub" />' }
      },
      mocks: { $route: { path: '/' } }
    }
  });
}

// dispatch 到 document（App 的监听就在 document 级），cancelable 才能断言 preventDefault。
function pressPaletteKey(init = {}) {
  const event = new KeyboardEvent('keydown', {
    key: 'k',
    metaKey: true,
    bubbles: true,
    cancelable: true,
    ...init
  });
  document.dispatchEvent(event);
  return event;
}

function focusableButton() {
  const btn = document.createElement('button');
  btn.type = 'button';
  document.body.appendChild(btn);
  btn.focus();
  return btn;
}

describe('App 全局键（⌘K 命令面板）', () => {
  let wrapper;
  // 统一在 afterEach 拆：某用例断言中途失败也不能把 document 监听泄漏给下一条。
  afterEach(() => {
    if (wrapper) { wrapper.unmount(); wrapper = null; }
    document.body.innerHTML = '';
  });

  it('⌘K 打开面板', async () => {
    wrapper = mountApp();
    pressPaletteKey();
    await flushPromises();
    expect(wrapper.vm.paletteOpen).toBe(true);
    expect(wrapper.find('.palette-stub').exists()).toBe(true);
  });

  it('repeat / altKey / IME 组合期都不误触', async () => {
    wrapper = mountApp();
    pressPaletteKey({ repeat: true });
    pressPaletteKey({ altKey: true });
    pressPaletteKey({ isComposing: true }); // 中文输入法候选期
    await flushPromises();
    expect(wrapper.vm.paletteOpen).toBe(false);
  });

  it('已开时再按 ⌘K 关闭，且经 closePalette 还原焦点', async () => {
    wrapper = mountApp();
    const btn = focusableButton();
    pressPaletteKey();
    await flushPromises();
    expect(wrapper.vm.paletteOpen).toBe(true);
    pressPaletteKey();
    expect(wrapper.vm.paletteOpen).toBe(false);
    await flushPromises(); // closePalette 的焦点还原在 nextTick
    expect(document.activeElement).toBe(btn);
  });

  it('MastHead emit open-palette 也开面板并记录焦点（徽标路径与 ⌘K 同走 openPalette）', async () => {
    wrapper = mountApp();
    const btn = focusableButton();
    wrapper.findComponent(MastHeadStub).vm.$emit('open-palette');
    await flushPromises();
    expect(wrapper.vm.paletteOpen).toBe(true);
    expect(wrapper.vm.lastFocused).toBe(btn);
  });

  it('unmount 后监听拆净：再 dispatch 不再 preventDefault、状态不变', async () => {
    wrapper = mountApp();
    const before = pressPaletteKey();
    expect(before.defaultPrevented).toBe(true);
    wrapper.unmount();
    wrapper = null;
    const after = pressPaletteKey();
    expect(after.defaultPrevented).toBe(false);
  });
});