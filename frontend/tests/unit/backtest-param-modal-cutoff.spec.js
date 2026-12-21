/* BacktestParamModal 数据截止提示 spec。
   钉：①挂载即拉 /api/system/bundle-cutoff；②有 cutoff 落提示行；
   ③end_date 越过 cutoff 落告警（YYYY-MM-DD 字典序）；④未越界只提示不告警；
   ⑤接口失败/无标记静默降级（零提示、不崩）。axios 走 vi.mock。 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { mount, flushPromises } from '@vue/test-utils';
import BacktestParamModal from '@/components/BacktestParamModal.vue';
import axiosInstance from '@/utils/axios';

vi.mock('@/utils/axios', () => ({
  default: { get: vi.fn(), post: vi.fn(), delete: vi.fn(), put: vi.fn() }
}));

const wrappers = [];

function mountModal() {
  const wrapper = mount(BacktestParamModal);
  wrappers.push(wrapper);
  return wrapper;
}

describe('BacktestParamModal 数据截止提示', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  afterEach(() => {
    wrappers.forEach((w) => w.unmount());
    wrappers.length = 0;
  });

  it('挂载拉 cutoff;有值落提示行,默认区间未越界不告警', async () => {
    axiosInstance.get.mockResolvedValue({ data: { ok: true, cutoff: '2026-11-30' } });
    const wrapper = mountModal();
    await flushPromises();
    expect(axiosInstance.get).toHaveBeenCalledWith('/api/system/bundle-cutoff', { timeout: 5000 });
    expect(wrapper.find('.cutoff-note').text()).toContain('2026-11-30');
    // 默认止日=今天,已越过 11-30 截止 → 告警在场;改回截止日内消失
    expect(wrapper.find('.cutoff-warn').exists()).toBe(true);
    await wrapper.setData({ form: { ...wrapper.vm.form, end_date: '2026-11-30' } });
    expect(wrapper.find('.cutoff-warn').exists()).toBe(false);
  });

  it('结束日越过 cutoff 落告警;改回截止日内告警消失', async () => {
    axiosInstance.get.mockResolvedValue({ data: { ok: true, cutoff: '2026-11-30' } });
    const wrapper = mountModal();
    await flushPromises();
    await wrapper.setData({ form: { ...wrapper.vm.form, end_date: '2026-12-31' } });
    expect(wrapper.find('.cutoff-warn').text()).toContain('结束日期超出截止');
    await wrapper.setData({ form: { ...wrapper.vm.form, end_date: '2026-10-01' } });
    expect(wrapper.find('.cutoff-warn').exists()).toBe(false);
  });

  it('接口失败静默降级:零提示不崩', async () => {
    axiosInstance.get.mockRejectedValue(new Error('net down'));
    const wrapper = mountModal();
    await flushPromises();
    expect(wrapper.find('.cutoff-note').exists()).toBe(false);
    expect(wrapper.vm.cutoff).toBeNull();
  });

  it('cutoff=null(无版本标记)不落提示行', async () => {
    axiosInstance.get.mockResolvedValue({ data: { ok: true, cutoff: null } });
    const wrapper = mountModal();
    await flushPromises();
    expect(wrapper.find('.cutoff-note').exists()).toBe(false);
  });
});
