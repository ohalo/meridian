/* W3-D VibeResearch 呈现层 spec
   （docs/superpowers/plans/2026-12-19-meridian-w3-brief.md §2 W3-D/§3）。
   本页零 API 调用（data 仅 vibeBase/draftBase/frameKey 三键，无 @/api/* 消费者，
   「会话侧栏」因无数据支撑已判砍）——规格第 9 条的 vi.mock/@toHaveBeenCalledWith
   条款在此页 N/A，改为钉：①生效地址与来源（localStorage 覆写 vs 内置默认）可解释性；
   ②应用地址链（归一/落盘/换框）行为等价；③草稿未应用提示；④iframe 载入/失败
   兜底呈现与既有属性（src/title/referrerpolicy）逐字未变。 */
import { describe, it, expect, beforeEach, afterEach } from 'vitest';
import { mount } from '@vue/test-utils';
import VibeResearch from '@/pages/VibeResearch.vue';

const LS_KEY = 'vibe_base_url';
let wrapper;

const statusText = () => wrapper.find('.vibe-statusbar').text();

describe('VibeResearch 呈现层级（W3-D：地址来源可解释 + iframe 兜底状态）', () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  afterEach(() => {
    if (wrapper) {
      wrapper.unmount();
      wrapper = null;
    }
  });

  it('无覆写时：生效地址=内置默认，来源标「内置默认」，iframe 属性逐字未变', () => {
    wrapper = mount(VibeResearch);

    expect(wrapper.vm.vibeBase).toBe('http://localhost:8899');
    expect(statusText()).toContain('http://localhost:8899');
    expect(statusText()).toContain('内置默认');

    const frame = wrapper.find('iframe');
    expect(frame.attributes('src')).toBe('http://localhost:8899');
    expect(frame.attributes('title')).toBe('vibe-trading');
    expect(frame.attributes('referrerpolicy')).toBe('no-referrer');
  });

  it('localStorage 覆写在场：生效地址取覆写值，来源标「页面覆写」', () => {
    window.localStorage.setItem(LS_KEY, 'http://localhost:9000');
    wrapper = mount(VibeResearch);

    expect(wrapper.vm.vibeBase).toBe('http://localhost:9000');
    expect(statusText()).toContain('http://localhost:9000');
    expect(statusText()).toContain('页面覆写');
  });

  it('应用地址链行为等价：尾斜杠归一 → 换框 → 落盘 → 来源翻为「页面覆写」', async () => {
    wrapper = mount(VibeResearch);
    const keyBefore = wrapper.vm.frameKey;

    await wrapper.find('input.vibe-url-input').setValue('http://example.com:8899/');
    const applyBtn = wrapper.findAll('button').find((b) => b.text() === '应用地址');
    expect(applyBtn, '应用地址钮不在场').toBeTruthy();
    await applyBtn.trigger('click');

    expect(wrapper.vm.vibeBase).toBe('http://example.com:8899');
    expect(window.localStorage.getItem(LS_KEY)).toBe('http://example.com:8899');
    expect(wrapper.vm.frameKey).not.toBe(keyBefore);
    expect(wrapper.find('iframe').attributes('src')).toBe('http://example.com:8899');
    expect(statusText()).toContain('页面覆写');
  });

  it('草稿与生效地址不一致时诚实提示「草稿未应用」，应用后消失', async () => {
    wrapper = mount(VibeResearch);

    await wrapper.find('input.vibe-url-input').setValue('http://other:8899');
    expect(statusText()).toContain('草稿未应用');

    const applyBtn = wrapper.findAll('button').find((b) => b.text() === '应用地址');
    await applyBtn.trigger('click');
    expect(statusText()).not.toContain('草稿未应用');
  });

  it('iframe 载入态诚实：load→「无载入错误」（不谎称已载入）；error→兜底引导「新窗口」；换框重置', async () => {
    wrapper = mount(VibeResearch);
    const frame = wrapper.find('iframe');

    expect(wrapper.vm.frameState).toBe('loading');
    expect(wrapper.find('.vibe-frame-fallback').exists()).toBe(false);

    await frame.trigger('load');
    expect(wrapper.vm.frameState).toBe('loaded');
    /* 浏览器对 X-Frame-Options 拒绝内嵌通常仍触发 load，故不得声称「已载入」 */
    const loadedText = statusText();
    expect(loadedText).toContain('无载入错误');
    expect(loadedText).not.toContain('已载入');
    expect(wrapper.find('.status-seg[title]').attributes('title')).toContain('X-Frame-Options');

    await frame.trigger('error');
    expect(wrapper.vm.frameState).toBe('error');
    expect(wrapper.find('.vibe-frame-fallback').text()).toContain('新窗口');

    // 换框（刷新）即重置载入态，防旧 frame 状态残留
    const reloadBtn = wrapper.findAll('button').find((b) => b.text() === '刷新');
    await reloadBtn.trigger('click');
    expect(wrapper.vm.frameState).toBe('loading');
    expect(wrapper.find('.vibe-frame-fallback').exists()).toBe(false);
  });
});
