import { describe, it, expect } from 'vitest';
import { mount } from '@vue/test-utils';
import JobStatusBand from '@/components/backtest/JobStatusBand.vue';

function mountBand(runs = [], props = {}) {
  return mount(JobStatusBand, { props: { runs, ...props } });
}

// 取样例（统一行契约归一词表）：3 success / 2 failed / 1 running / 2 queued /
// 1 cancelled / 1 no_trade / 1 未知状态（不计入任何格）
const sampleRuns = [
  { job_id: 'a', status: 'success' }, { job_id: 'b', status: 'success' }, { job_id: 'c', status: 'success' },
  { job_id: 'd', status: 'failed' }, { job_id: 'e', status: 'failed' },
  { job_id: 'f', status: 'running' },
  { job_id: 'g', status: 'queued' }, { job_id: 'h', status: 'queued' },
  { job_id: 'i', status: 'cancelled' },
  { job_id: 'k', status: 'no_trade' },
  { job_id: 'j', status: 'weird_status' }
];

const cell = (wrapper, cls) => wrapper.find(`.band-cell.${cls}`);
const num = (wrapper, cls) => Number(cell(wrapper, cls).find('.cell-num').text().trim());

describe('JobStatusBand', () => {
  it('本地 reduce 六格计数正确（归一词表；未知状态不计入）；空列表全零', () => {
    const wrapper = mountBand(sampleRuns);
    expect(num(wrapper, 'cell-queued')).toBe(2);
    expect(num(wrapper, 'cell-running')).toBe(1);
    expect(num(wrapper, 'cell-success')).toBe(3);
    expect(num(wrapper, 'cell-failed')).toBe(2);
    expect(num(wrapper, 'cell-cancelled')).toBe(1);
    expect(num(wrapper, 'cell-no-trade')).toBe(1);

    const empty = mountBand([]);
    for (const cls of ['queued', 'running', 'success', 'failed', 'cancelled', 'no-trade']) {
      expect(num(empty, `cell-${cls}`), `cell-${cls} 应为 0`).toBe(0);
    }
  });

  it('kicker 标签与格 DOM 序固定：queued/running/success/failed/cancelled/no_trade', () => {
    const wrapper = mountBand(sampleRuns);
    const cells = wrapper.findAll('.band-cell');
    expect(cells).toHaveLength(6);
    expect(cells.map((c) => c.find('.cell-kicker').text()))
      .toEqual(['queued', 'running', 'success', 'failed', 'cancelled', 'no_trade']);
  });

  it('失败格为唯一 button；点击 emit toggle-failed；非失败格不 emit', async () => {
    const wrapper = mountBand(sampleRuns);
    const buttons = wrapper.findAll('button');
    expect(buttons).toHaveLength(1);
    expect(buttons[0].classes()).toContain('cell-failed');

    await buttons[0].trigger('click');
    expect(wrapper.emitted('toggle-failed')).toHaveLength(1);
    await wrapper.find('.cell-failed').trigger('click');
    expect(wrapper.emitted('toggle-failed')).toHaveLength(2);

    // 其余格为 div，点击不产生事件（联动入口唯一）
    await wrapper.find('.cell-running').trigger('click');
    await wrapper.find('.cell-success').trigger('click');
    expect(wrapper.emitted('toggle-failed')).toHaveLength(2);
  });

  it('statusFilter 条件类：仅 failed 值使失败格 is-active + aria-pressed=true（其余值/空不高亮）', async () => {
    const wrapper = mountBand(sampleRuns);
    expect(cell(wrapper, 'cell-failed').classes()).not.toContain('is-active');
    expect(wrapper.get('.cell-failed').attributes('aria-pressed')).toBe('false');
    await wrapper.setProps({ statusFilter: 'failed' });
    expect(cell(wrapper, 'cell-failed').classes()).toContain('is-active');
    expect(wrapper.get('.cell-failed').attributes('aria-pressed')).toBe('true');
    await wrapper.setProps({ statusFilter: 'running' });
    expect(cell(wrapper, 'cell-failed').classes()).not.toContain('is-active');
    await wrapper.setProps({ statusFilter: '' });
    expect(cell(wrapper, 'cell-failed').classes()).not.toContain('is-active');
  });

  it('运行格脉冲点条件渲染：running > 0 才出现，且随 runs 更新', async () => {
    const wrapper = mountBand(sampleRuns);
    expect(cell(wrapper, 'cell-running').find('.cell-pulse').exists()).toBe(true);

    const idle = mountBand([{ job_id: 'a', status: 'success' }]);
    expect(idle.find('.cell-pulse').exists()).toBe(false);

    await idle.setProps({ runs: [{ job_id: 'b', status: 'running' }] });
    expect(idle.find('.cell-running .cell-pulse').exists()).toBe(true);
    expect(num(idle, 'cell-running')).toBe(1);
  });

  it('条件样式钩子类：六格各挂 cell-<status> 类供语义色选取；已加载窗口披露 title 在场', () => {
    const wrapper = mountBand(sampleRuns);
    for (const cls of ['cell-queued', 'cell-running', 'cell-success', 'cell-failed', 'cell-cancelled', 'cell-no-trade']) {
      expect(cell(wrapper, cls).exists()).toBe(true);
    }
    // 已加载窗口披露（W1-7 正典继承）：计数范围 title 必须明示非全库分布
    expect(wrapper.find('.job-band').attributes('title')).toContain('已加载运行窗口');
    // 缺省 runs 兜底空数组不炸
    const bare = mount(JobStatusBand);
    expect(num(bare, 'cell-success')).toBe(0);
  });

  it('零值格挂 is-zero 降静、非零不挂（六格同重＝没有重点；failed 走 button 分支同样挂）', () => {
    const live = mountBand(sampleRuns);
    expect(cell(live, 'cell-cancelled').classes()).not.toContain('is-zero');
    expect(cell(live, 'cell-queued').classes()).not.toContain('is-zero');
    expect(live.find('.band-cell.cell-failed').classes()).not.toContain('is-zero');

    const empty = mountBand();
    expect(cell(empty, 'cell-queued').classes(), 'queued 零值未降静').toContain('is-zero');
    expect(cell(empty, 'cell-success').classes(), 'success 零值未降静').toContain('is-zero');
    expect(empty.find('.band-cell.cell-failed').classes(), 'failed 零值未降静').toContain('is-zero');
  });
});
