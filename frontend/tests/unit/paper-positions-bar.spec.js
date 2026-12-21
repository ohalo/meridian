import { describe, it, expect } from 'vitest';
import { mount } from '@vue/test-utils';
import PositionsBar from '@/components/paper/PositionsBar.vue';

// 持仓行构造器（getPositions 原样字段的最小子集）
const P = (id, quantity, latestClose) => ({
  order_book_id: id,
  quantity,
  latest_close: latestClose
});

function mountBar(props = {}) {
  return mount(PositionsBar, { props });
}

describe('PositionsBar 持仓占比条', () => {
  it('① 占比计算：市值 = latest_close × quantity，三段 60/30/10%', () => {
    const wrapper = mountBar({
      positions: [
        P('A.XSHG', 100, 60),   // 6000
        P('B.XSHG', 100, 30),   // 3000
        P('C.XSHG', 100, 10)    // 1000
      ]
    });
    const segs = wrapper.findAll('.bar-seg');
    expect(segs).toHaveLength(3);
    expect(segs[0].attributes('style')).toContain('width: 60%');
    expect(segs[1].attributes('style')).toContain('width: 30%');
    expect(segs[2].attributes('style')).toContain('width: 10%');
  });

  it('② 降序排段：最大市值居首（与入参顺序无关）', () => {
    const wrapper = mountBar({
      positions: [
        P('SMALL', 100, 10),    // 1000
        P('BIG', 100, 60),      // 6000
        P('MID', 100, 30)       // 3000
      ]
    });
    const titles = wrapper.findAll('.bar-seg').map((n) => n.attributes('title'));
    expect(titles[0]).toContain('BIG');
    expect(titles[1]).toContain('MID');
    expect(titles[2]).toContain('SMALL');
  });

  it('③ 段 :title = 名称 + 占比（一位小数）', () => {
    const wrapper = mountBar({
      positions: [P('A.XSHG', 100, 60), P('B.XSHG', 100, 30), P('C.XSHG', 100, 10)]
    });
    const titles = wrapper.findAll('.bar-seg').map((n) => n.attributes('title'));
    expect(titles).toEqual(['A.XSHG · 60.0%', 'B.XSHG · 30.0%', 'C.XSHG · 10.0%']);
  });

  it('④ 颜色走主题系列令牌：前段 series-1..N，主题变量内联（翻面即生效）', () => {
    const wrapper = mountBar({
      positions: [
        P('P1', 100, 60), P('P2', 100, 30), P('P3', 100, 20), P('P4', 100, 10)
      ]
    });
    const styles = wrapper.findAll('.bar-seg').map((n) => n.attributes('style'));
    expect(styles[0]).toContain('var(--series-1)');
    expect(styles[1]).toContain('var(--series-2)');
    expect(styles[2]).toContain('var(--series-3)');
    expect(styles[3]).toContain('var(--series-4)');
  });

  it('⑤ 超 4 段并入「其他」：第 5 起合并为 ink-3 单段', () => {
    // 总市值 14000：top4 = 6000/3000/2000/1200；其他 = 1000+800 = 1800 → 12.9%
    const wrapper = mountBar({
      positions: [
        P('P1', 100, 60), P('P2', 100, 30), P('P3', 100, 20), P('P4', 100, 12),
        P('P5', 100, 10), P('P6', 100, 8)
      ]
    });
    const segs = wrapper.findAll('.bar-seg');
    expect(segs).toHaveLength(5);
    const other = segs[4];
    expect(other.attributes('title')).toBe('其他 · 12.9%');
    expect(other.attributes('style')).toContain('var(--ink-3)');
    // 其他段宽度 = (1000+800)/14000 ≈ 12.857%（浮点安全断言；合计 ≈ 100%）
    const widths = segs.map((n) => parseFloat(n.attributes('style').match(/width:\s*([\d.]+)%/)[1]));
    expect(widths[4]).toBeCloseTo(12.857, 2);
    expect(widths.reduce((a, b) => a + b, 0)).toBeCloseTo(100, 6);
    // 前四段占比：42.9 / 21.4 / 14.3 / 8.6
    const legendPcts = wrapper.findAll('.legend-pct').map((n) => n.text());
    expect(legendPcts).toEqual(['42.9%', '21.4%', '14.3%', '8.6%', '12.9%']);
  });

  it('⑥ 图例行：段数一致，色块 + 名称 + 占比；名称 :title 兜截断', () => {
    const wrapper = mountBar({
      positions: [P('A.XSHG', 100, 60), P('B.XSHG', 100, 30), P('C.XSHG', 100, 10)]
    });
    const items = wrapper.findAll('.legend-item');
    expect(items).toHaveLength(3);
    expect(items[0].find('.legend-swatch').attributes('style')).toContain('var(--series-1)');
    expect(items[0].find('.legend-name').text()).toBe('A.XSHG');
    expect(items[0].find('.legend-name').attributes('title')).toBe('A.XSHG');
    expect(items[0].find('.legend-pct').text()).toBe('60.0%');
    expect(items[2].find('.legend-name').text()).toBe('C.XSHG');
    expect(items[2].find('.legend-pct').text()).toBe('10.0%');
  });

  it('⑦ latest_close 缺失/数量非正的持仓不入占比段（余者归一）', () => {
    const wrapper = mountBar({
      positions: [
        P('A', 100, 60),   // 6000 → 60%
        P('B', 100, null), // 无价 → 剔除
        P('C', 0, 30),     // 零数量 → 剔除
        P('D', 100, 40)    // 4000 → 40%
      ]
    });
    const segs = wrapper.findAll('.bar-seg');
    expect(segs).toHaveLength(2);
    expect(segs[0].attributes('title')).toBe('A · 60.0%');
    expect(segs[1].attributes('title')).toBe('D · 40.0%');
  });

  it('⑧ 降级态：空仓 → 持仓数/买卖笔数摘要条，无占比条', () => {
    const wrapper = mountBar({ positions: [], tradeCount: 42 });
    expect(wrapper.find('.bar-track').exists()).toBe(false);
    expect(wrapper.find('.bar-fallback').text()).toBe('持仓 0 · 买卖 42 笔');
  });

  it('⑨ 降级态：全部 latest_close 缺失 → 摘要条仍显持仓数', () => {
    const wrapper = mountBar({
      positions: [P('A', 100, null), P('B', 200, undefined)],
      tradeCount: 7
    });
    expect(wrapper.find('.bar-track').exists()).toBe(false);
    expect(wrapper.find('.bar-fallback').text()).toBe('持仓 2 · 买卖 7 笔');
  });

  it('⑩ 降级态：tradeCount 缺省显 —；零市值（价 0）同样落降级', () => {
    const noCount = mountBar({ positions: [P('A', 100, null)] });
    expect(noCount.find('.bar-fallback').text()).toBe('持仓 1 · 买卖 — 笔');

    const zeroPrice = mountBar({ positions: [P('A', 100, 0)], tradeCount: 3 });
    expect(zeroPrice.find('.bar-fallback').exists()).toBe(true);
    expect(zeroPrice.find('.bar-track').exists()).toBe(false);
  });

  it('⑪ 不改动入参顺序（组件内部派生，源数组保持原样）', () => {
    const positions = [P('SMALL', 100, 10), P('BIG', 100, 60)];
    const snapshot = positions.map((p) => p.order_book_id);
    mountBar({ positions });
    expect(positions.map((p) => p.order_book_id)).toEqual(snapshot);
  });
});