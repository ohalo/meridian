import { describe, it, expect } from 'vitest';
import { mount } from '@vue/test-utils';
import BatchStatusBand from '@/components/batch/BatchStatusBand.vue';

function mountBand(runs = [], props = {}) {
  return mount(BatchStatusBand, { props: { runs, ...props } });
}

// 取样例：3 成功 / 2 失败 / 1 运行 / 2 排队 / 1 零成交 / 1 未知状态（只计入 total）
const sampleRuns = [
  { id: 'a', status: 'success' }, { id: 'b', status: 'success' }, { id: 'c', status: 'success' },
  { id: 'd', status: 'failed' }, { id: 'e', status: 'failed' },
  { id: 'f', status: 'running' },
  { id: 'g', status: 'pending' }, { id: 'h', status: 'pending' },
  { id: 'i', status: 'no_trade' },
  { id: 'j', status: 'weird_status' }
];

const cell = (wrapper, cls) => wrapper.find(`.band-cell.${cls}`);
const num = (wrapper, cls) => Number(cell(wrapper, cls).find('.cell-num').text().trim());

describe('BatchStatusBand', () => {
  it('本地 reduce 六格计数正确（未知状态只计入 total）；空列表全零', () => {
    const wrapper = mountBand(sampleRuns);
    expect(num(wrapper, 'cell-success')).toBe(3);
    expect(num(wrapper, 'cell-running')).toBe(1);
    expect(num(wrapper, 'cell-failed')).toBe(2);
    expect(num(wrapper, 'cell-pending')).toBe(2);
    expect(num(wrapper, 'cell-no_trade')).toBe(1);
    expect(num(wrapper, 'cell-total')).toBe(10);

    const empty = mountBand([]);
    for (const cls of ['success', 'running', 'failed', 'pending', 'no_trade', 'total']) {
      expect(num(empty, `cell-${cls}`), `cell-${cls} 应为 0`).toBe(0);
    }
  });

  it('kicker 标签与格 DOM 序固定：成功/执行中/失败/排队/零成交/已加载', () => {
    const wrapper = mountBand(sampleRuns);
    const cells = wrapper.findAll('.band-cell');
    expect(cells).toHaveLength(6);
    expect(cells.map((c) => c.find('.cell-kicker').text()))
      .toEqual(['成功', '执行中', '失败', '排队', '零成交', '已加载']);
  });

  it('失败格为唯一 button；点击 emit filter-failed；非失败格不 emit', async () => {
    const wrapper = mountBand(sampleRuns);
    const buttons = wrapper.findAll('button');
    expect(buttons).toHaveLength(1);
    expect(buttons[0].classes()).toContain('cell-failed');

    await buttons[0].trigger('click');
    expect(wrapper.emitted('filter-failed')).toHaveLength(1);
    await wrapper.find('.cell-failed').trigger('click');
    expect(wrapper.emitted('filter-failed')).toHaveLength(2);

    // 其余格为 div，点击不产生事件（联动入口唯一）
    await wrapper.find('.cell-success').trigger('click');
    await wrapper.find('.cell-total').trigger('click');
    expect(wrapper.emitted('filter-failed')).toHaveLength(2);
  });

  it('activeFailed 条件类：失败格 is-active 随 prop 加/减', async () => {
    const wrapper = mountBand(sampleRuns);
    expect(cell(wrapper, 'cell-failed').classes()).not.toContain('is-active');
    await wrapper.setProps({ activeFailed: true });
    expect(cell(wrapper, 'cell-failed').classes()).toContain('is-active');
    await wrapper.setProps({ activeFailed: false });
    expect(cell(wrapper, 'cell-failed').classes()).not.toContain('is-active');
  });

  it('运行格脉冲点条件渲染：running > 0 才出现，且随 runs 更新', async () => {
    const wrapper = mountBand(sampleRuns);
    expect(cell(wrapper, 'cell-running').find('.cell-pulse').exists()).toBe(true);

    const idle = mountBand([{ id: 'a', status: 'success' }]);
    expect(idle.find('.cell-pulse').exists()).toBe(false);

    await idle.setProps({ runs: [{ id: 'b', status: 'running' }] });
    expect(idle.find('.cell-running .cell-pulse').exists()).toBe(true);
    expect(num(idle, 'cell-running')).toBe(1);
  });

  it('条件样式钩子类：六格各挂 cell-<status> 类供语义色选取', () => {
    const wrapper = mountBand(sampleRuns);
    for (const cls of ['cell-success', 'cell-running', 'cell-failed', 'cell-pending', 'cell-no_trade', 'cell-total']) {
      expect(cell(wrapper, cls).exists()).toBe(true);
    }
    // 缺省 runs 兜底空数组不炸
    const bare = mount(BatchStatusBand);
    expect(num(bare, 'cell-total')).toBe(0);
  });
});