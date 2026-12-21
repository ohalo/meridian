import { describe, it, expect } from 'vitest';
import { mount } from '@vue/test-utils';
import FrontPageBand from '@/components/overview/FrontPageBand.vue';

const CELLS = [
  { kicker: 'Total Value', label: '模拟盘总市值', value: '150,000', note: '' },
  { kicker: 'Accounts', label: '运行中账户', value: '1 / 2', note: '40% · 运行中' },
  { kicker: 'Batch', label: '批量任务', value: '4 / 10', note: '' }
];

describe('FrontPageBand', () => {
  it('渲染全部格子且保持传入顺序（kicker/value/label 三段齐备）', () => {
    const wrapper = mount(FrontPageBand, { props: { cells: CELLS } });
    const cells = wrapper.findAll('.fp-cell');
    expect(cells).toHaveLength(3);
    expect(cells[0].find('.fp-cell-kicker').text()).toBe('Total Value');
    expect(cells[0].find('.fp-cell-value').text()).toBe('150,000');
    expect(cells[0].find('.fp-cell-label').text()).toBe('模拟盘总市值');
    expect(cells[2].find('.fp-cell-value').text()).toBe('4 / 10');
  });

  it('cells 为空数组：整条带不渲染（v-if 分支）', () => {
    const wrapper = mount(FrontPageBand, { props: { cells: [] } });
    expect(wrapper.find('.fp-band').exists()).toBe(false);
  });

  it('默认 props（缺省 cells）不崩溃且无输出', () => {
    const wrapper = mount(FrontPageBand);
    expect(wrapper.find('.fp-band').exists()).toBe(false);
  });

  it('note 条件渲染：有 note 才出附注段，且携带 :title', () => {
    const wrapper = mount(FrontPageBand, { props: { cells: CELLS } });
    const notes = wrapper.findAll('.fp-cell-note');
    expect(notes).toHaveLength(1); // 仅第 2 格带 note
    expect(notes[0].text()).toBe('40% · 运行中');
    expect(notes[0].attributes('title')).toBe('40% · 运行中');
  });

  it('大数字格携带 :title（长金额截断时可悬停看全值）', () => {
    const wrapper = mount(FrontPageBand, { props: { cells: CELLS } });
    const values = wrapper.findAll('.fp-cell-value');
    expect(values[0].attributes('title')).toBe('150,000');
    // 测试钩子类名（旧 OverviewHome.spec 依赖）保留在大数字格上
    expect(values[0].classes()).toContain('ov-kpi-value');
  });
});