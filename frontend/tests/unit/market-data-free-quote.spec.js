/* 免费行情查询页 spec。
   钉：①查询请求 URL/params 逐字（/api/market-data/free-quote + symbol/start/end/adjust）；
   ②回包 rows 落表格 + 源徽 + 区间涨跌；③错误信封 message 落 inline-error 且清空表格；
   ④CSV 导出文件名/内容形状（jsdom 无 createObjectURL，桩掉）；⑤空态与按钮禁用。
   axios 走 vi.mock——不依赖后端在跑。 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { mount, flushPromises } from '@vue/test-utils';
import FreeQuote from '@/pages/MarketData/FreeQuote.vue';
import axiosInstance from '@/utils/axios';

vi.mock('@/utils/axios', () => ({
  default: { get: vi.fn(), post: vi.fn(), delete: vi.fn(), put: vi.fn() }
}));

const ROWS = [
  { date: '2026-12-01', open: 12.16, high: 12.25, low: 12.06, close: 12.16, volume: 1153772 },
  { date: '2026-12-02', open: 12.11, high: 12.16, low: 12.04, close: 12.11, volume: 1216819 }
];

const wrappers = [];

function mountPage() {
  const wrapper = mount(FreeQuote);
  wrappers.push(wrapper);
  return wrapper;
}

async function fillAndSubmit(wrapper, { symbol = '000001', start = '2026-12-01', end = '2026-12-18' } = {}) {
  const inputs = wrapper.findAll('input');
  await inputs[0].setValue(symbol);
  await inputs[1].setValue(start);
  await inputs[2].setValue(end);
  await wrapper.find('form').trigger('submit.prevent');
  await flushPromises();
}

describe('MarketData FreeQuote 免费行情查询', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  afterEach(() => {
    wrappers.forEach((w) => w.unmount());
    wrappers.length = 0;
  });

  it('空态：空提示在场、CSV 按钮禁用、零 API 调用', () => {
    const wrapper = mountPage();
    expect(wrapper.findAll('.empty-hint').map((e) => e.text()).join('|')).toContain('输入代码与日期区间');
    const csvBtn = wrapper.findAll('button').find((b) => b.text().includes('导出 CSV'));
    expect(csvBtn.attributes('disabled')).toBeDefined();
    expect(axiosInstance.get).not.toHaveBeenCalled();
  });

  it('查询请求 URL 与 params 逐字', async () => {
    axiosInstance.get.mockResolvedValue({ data: { ok: true, source: 'tencent', rows: ROWS } });
    const wrapper = mountPage();
    await fillAndSubmit(wrapper);
    expect(axiosInstance.get).toHaveBeenCalledTimes(1);
    const [url, cfg] = axiosInstance.get.mock.calls[0];
    expect(url).toBe('/api/market-data/free-quote');
    expect(cfg.params).toEqual({ symbol: '000001', start: '2026-12-01', end: '2026-12-18', adjust: 'qfq' });
  });

  it('回包落表格 + 源徽 + 区间涨跌 + 复权选择透传', async () => {
    axiosInstance.get.mockResolvedValue({ data: { ok: true, source: 'sina', rows: ROWS } });
    const wrapper = mountPage();
    await wrapper.find('select').setValue('none');
    await fillAndSubmit(wrapper);
    expect(axiosInstance.get.mock.calls[0][1].params.adjust).toBe('none');
    const rows = wrapper.findAll('.quote-table tbody tr');
    expect(rows).toHaveLength(2);
    expect(rows[0].text()).toContain('2026-12-01');
    expect(rows[0].text()).toContain('12.25');
    expect(wrapper.find('.db-state.ok').text()).toBe('sina');
    // 区间涨跌 = (12.11/12.16-1)*100 = -0.41%
    expect(wrapper.findAll('.spec-seg').map((s) => s.text()).join('|')).toContain('-0.41%');
  });

  it('错误信封 message 落 inline-error 并清空表格', async () => {
    axiosInstance.get.mockRejectedValue({
      response: { data: { error: { code: 'UPSTREAM_UNAVAILABLE', message: '免费行情源全部不可用，请稍后重试或换代码/日期' } } }
    });
    const wrapper = mountPage();
    await fillAndSubmit(wrapper);
    expect(wrapper.find('.inline-error').text()).toContain('免费行情源全部不可用');
    expect(wrapper.findAll('.quote-table tbody tr')).toHaveLength(0);
  });

  it('CSV 导出：文件名与内容形状（createObjectURL 桩）', async () => {
    axiosInstance.get.mockResolvedValue({ data: { ok: true, source: 'tencent', rows: ROWS } });
    const wrapper = mountPage();
    await fillAndSubmit(wrapper);
    const created = vi.fn(() => 'blob:stub');
    const revoked = vi.fn();
    const origCreate = URL.createObjectURL;
    const origRevoke = URL.revokeObjectURL;
    URL.createObjectURL = created;
    URL.revokeObjectURL = revoked;
    const clickSpy = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
    let blobText = '';
    const origBlob = global.Blob;
    global.Blob = class extends origBlob {
      constructor(parts, opts) {
        super(parts, opts);
        blobText = parts.join('');
      }
    };
    const csvBtn = wrapper.findAll('button').find((b) => b.text().includes('导出 CSV'));
    expect(csvBtn.attributes('disabled')).toBeUndefined();
    await csvBtn.trigger('click');
    expect(created).toHaveBeenCalledTimes(1);
    expect(revoked).toHaveBeenCalledTimes(1);
    expect(blobText.split('\n')[0]).toBe('date,open,high,low,close,volume');
    expect(blobText.split('\n')).toHaveLength(3);
    URL.createObjectURL = origCreate;
    URL.revokeObjectURL = origRevoke;
    global.Blob = origBlob;
    clickSpy.mockRestore();
  });
});
