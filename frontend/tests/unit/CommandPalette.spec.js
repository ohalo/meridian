import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { mount, flushPromises } from '@vue/test-utils';
import CommandPalette from '@/components/CommandPalette.vue';
import { listStrategies } from '@/api/strategies';
import { fetchReportLibrary } from '@/api/report';

vi.mock('@/api/strategies', () => ({ listStrategies: vi.fn() }));
vi.mock('@/api/report', () => ({ fetchReportLibrary: vi.fn() }));

function mountPalette() {
  const pushSpy = vi.fn();
  const wrapper = mount(CommandPalette, {
    props: { show: true },
    global: { mocks: { $router: { push: pushSpy } } }
  });
  return { wrapper, pushSpy };
}

describe('CommandPalette', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    listStrategies.mockResolvedValue({ total: 1, items: [{ id: 's1', name: '双均线策略', classification: 'runnable' }] });
    fetchReportLibrary.mockResolvedValue({ ok: true, total: 1, items: [{ report_key: 'batch:9', source: 'batch', id: 9, name: '沪深300轮动', strategy_name: '轮动' }] });
  });
  afterEach(() => { vi.useRealTimers(); });

  it('载入后渲染分组条目，Enter 跳选中项并 emit close', async () => {
    vi.useFakeTimers();
    const { wrapper, pushSpy } = mountPalette();
    await flushPromises();
    expect(wrapper.text()).toContain('页面');
    await wrapper.find('input').setValue('双均线');
    await vi.advanceTimersByTimeAsync(250);
    const rows = wrapper.findAll('.cp-item');
    expect(rows).toHaveLength(1);
    await wrapper.find('input').trigger('keydown', { key: 'Enter' });
    expect(pushSpy).toHaveBeenCalledWith('/strategies/s1/edit');
    expect(wrapper.emitted('close')).toHaveLength(1);
  });

  it('↑↓ 移动选中项，Escape 关闭', async () => {
    vi.useFakeTimers();
    const { wrapper, pushSpy } = mountPalette();
    await flushPromises();
    await wrapper.find('input').trigger('keydown', { key: 'ArrowDown' });
    await wrapper.find('input').trigger('keydown', { key: 'ArrowDown' });
    expect(wrapper.findAll('.cp-item')[2].classes()).toContain('is-selected');
    await wrapper.find('input').trigger('keydown', { key: 'ArrowUp' });
    await wrapper.find('input').trigger('keydown', { key: 'Enter' });
    expect(pushSpy).toHaveBeenCalledTimes(1);
    expect(wrapper.emitted('close')).toHaveLength(1);
    await wrapper.find('input').trigger('keydown', { key: 'Escape' });
    expect(wrapper.emitted('close')).toHaveLength(2);
  });

  it('单侧 API 失败：另一组照常渲染，无 loading 残留', async () => {
    listStrategies.mockRejectedValue(new Error('boom'));
    const { wrapper } = mountPalette();
    await flushPromises();
    expect(wrapper.text()).toContain('初始化向导'); // 页面组不依赖策略 API
    expect(wrapper.text()).toContain('沪深300轮动'); // 报告组照常
    expect(wrapper.text()).not.toContain('双均线策略'); // 失败组静默空
    expect(wrapper.find('.cp-status').exists()).toBe(false);
  });

  it('防抖：新 query 在 debounce 窗口内不生效', async () => {
    vi.useFakeTimers();
    const { wrapper } = mountPalette();
    await flushPromises();
    await wrapper.find('input').setValue('双均线');
    expect(wrapper.findAll('.cp-item')).toHaveLength(10); // 8 页面 + 1 策略 + 1 报告，尚未过滤
    await vi.advanceTimersByTimeAsync(250);
    expect(wrapper.findAll('.cp-item')).toHaveLength(1);
  });

  it('遮罩点击关闭；无匹配出空态', async () => {
    vi.useFakeTimers();
    const { wrapper } = mountPalette();
    await flushPromises();
    await wrapper.find('input').setValue('zzzz不存在');
    await vi.advanceTimersByTimeAsync(250);
    expect(wrapper.find('.empty-block').exists()).toBe(true);
    await wrapper.find('.cp-mask').trigger('click');
    expect(wrapper.emitted('close')).toBeTruthy();
  });

  it('hover 同步选中：mouseenter 某项后 Enter 跳该项路由（与键盘同一扁平序列）', async () => {
    vi.useFakeTimers();
    const { wrapper, pushSpy } = mountPalette();
    await flushPromises();
    const rows = wrapper.findAll('.cp-item');
    // 扁平序：页面 8 条（SECTIONS 6 + 补充 2）→ 策略 → 报告；rows[2] = 第三板块「回测」/batch
    await rows[2].trigger('mouseenter');
    expect(wrapper.findAll('.cp-item')[2].classes()).toContain('is-selected');
    await wrapper.find('input').trigger('keydown', { key: 'Enter' });
    expect(pushSpy).toHaveBeenCalledTimes(1);
    expect(pushSpy).toHaveBeenCalledWith('/batch');
    expect(wrapper.emitted('close')).toHaveLength(1);
  });

  it('Tab 锁面板：遮罩上的 keydown Tab 被 preventDefault', async () => {
    vi.useFakeTimers();
    const { wrapper } = mountPalette();
    await flushPromises();
    // VTU trigger 不回传事件对象——手动派发可取消事件，直接观测 defaultPrevented
    const event = new KeyboardEvent('keydown', { key: 'Tab', bubbles: true, cancelable: true });
    wrapper.find('.cp-mask').element.dispatchEvent(event);
    expect(event.defaultPrevented).toBe(true);
  });

  it('面板根为单一 dialog：role/aria-modal/aria-label 在遮罩上，无嵌套 dialog', async () => {
    const { wrapper } = mountPalette();
    await flushPromises();
    const mask = wrapper.find('.cp-mask');
    expect(mask.attributes('role')).toBe('dialog');
    expect(mask.attributes('aria-modal')).toBe('true');
    expect(mask.attributes('aria-label')).toBeTruthy();
    // 内层面板不得再挂第二个 role="dialog"（嵌套 dialog 会被读屏重复播报）
    expect(wrapper.find('.cp-panel').attributes('role')).toBeUndefined();
  });

  it('hint 展示层：英文分类/来源值中文化展示，检索面仍用原始值', async () => {
    vi.useFakeTimers();
    const { wrapper } = mountPalette();
    await flushPromises();
    // 策略行 hint：'策略 · runnable' → 展示 '策略 · 可运行'；报告行 'batch' → '批量'
    const stratHint = wrapper.findAll('.cp-item')
      .find((r) => r.text().includes('双均线策略')).find('.cp-hint').text();
    expect(stratHint).toBe('策略 · 可运行');
    const reportHint = wrapper.findAll('.cp-item')
      .find((r) => r.text().includes('沪深300轮动')).find('.cp-hint').text();
    expect(reportHint).toBe('报告 · 批量');
    // 页面组路由路径 hint 原样（数据事实）
    const pageHints = wrapper.findAll('.cp-item').slice(0, 8).map((r) => r.find('.cp-hint').text());
    expect(pageHints).toContain('/batch');
    expect(pageHints).toContain('/setup/init');
    // 检索面未动：英文原值命中，展示词不命中（filterCommands 匹配面 = label+原始 hint）
    await wrapper.find('input').setValue('runnable');
    await vi.advanceTimersByTimeAsync(250);
    expect(wrapper.text()).toContain('双均线策略');
    await wrapper.find('input').setValue('可运行');
    await vi.advanceTimersByTimeAsync(250);
    expect(wrapper.find('.empty-block').exists()).toBe(true);
  });
});
