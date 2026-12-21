/* global describe, it, expect */
// CompareDrawer mount spec（W1-2）：字段渲染 / 上限计数 / remove+clear emit /
// hint 呈现 / 空选不渲染。returnUnits 走真实实现（B1 语义要钉住：
// paper 百分点直显、batch/job 分数 ×100）。
import { mount } from '@vue/test-utils';
import CompareDrawer from '@/components/reports/CompareDrawer.vue';

function jobItem(over = {}) {
  return {
    report_key: 'job:j1', source: 'job', id: 'j1', name: '双均线',
    strategy_name: 'momentum-v2', status: 'FINISHED',
    metrics: { total_return: 0.25, sharpe: 1.5 },
    period: ['2026-01-01', '2026-06-30'],
    created_at: '2026-12-01T10:00:00',
    ...over
  };
}

function paperItem(over = {}) {
  return {
    report_key: 'paper:a1', source: 'paper', id: 'a1', name: '账户A',
    strategy_name: 's', status: 'running',
    metrics: { return_pct: -8.4 },
    period: ['2026-02-01', '2026-11-30'],
    created_at: '2026-11-02T09:30:00',
    ...over
  };
}

function mountDrawer(props = {}) {
  return mount(CompareDrawer, { props });
}

describe('CompareDrawer 渲染门', () => {
  it('空选 → 抽屉整体不渲染（v-if）', () => {
    const wrapper = mountDrawer({ selected: [] });
    expect(wrapper.find('aside.compare-drawer').exists()).toBe(false);
  });
});

describe('CompareDrawer 对比表字段渲染', () => {
  it('双列并排：名称/来源在列头，策略/状态/区间/收益/夏普/时间成行', () => {
    const wrapper = mountDrawer({ selected: [jobItem(), paperItem()] });
    const aside = wrapper.find('aside.compare-drawer');
    expect(aside.exists()).toBe(true);

    const text = wrapper.text();
    // 列头：名称 + 来源标签
    expect(text).toContain('双均线');
    expect(text).toContain('账户A');
    expect(text).toContain('工作台');
    expect(text).toContain('模拟盘');
    // 字段行标签全集
    for (const label of ['策略', '状态', '区间', '收益', '夏普', '创建时间']) {
      expect(text).toContain(label);
    }
    // 值：B1 语义——job 分数 ×100 → '+25.00%'；paper 百分点直显 → '-8.40%'
    expect(text).toContain('+25.00%');
    expect(text).toContain('-8.40%');
    expect(text).not.toContain('+500.00%'); // paper 误再 ×100 即 B1 事故
    expect(text).toContain('1.50'); // sharpe
    expect(text).toContain('momentum-v2'); // 策略列
    expect(text).toContain('完成'); // FINISHED → 完成
    expect(text).toContain('2026-01-01 — 2026-06-30'); // 区间
    expect(text).toContain('2026-12-01 10:00'); // shortTime
    // 计数徽头 n/3
    expect(text).toContain('2/3');
  });

  it('收益列涨跌语义类：正 = ret-pos，负 = ret-neg', () => {
    const wrapper = mountDrawer({ selected: [jobItem(), paperItem()] });
    const vals = wrapper.findAll('.cmp-val');
    const retCells = vals.filter((c) => c.classes().some((x) => x.startsWith('ret-')));
    expect(retCells.length).toBe(2);
    expect(retCells[0].classes()).toContain('ret-pos');
    expect(retCells[1].classes()).toContain('ret-neg');
  });

  it('hint 文案呈现（role=status）；空串不渲染', () => {
    const withHint = mountDrawer({ selected: [jobItem()], hint: '最多同时对比 3 条' });
    const hint = withHint.find('.compare-hint');
    expect(hint.exists()).toBe(true);
    expect(hint.text()).toBe('最多同时对比 3 条');
    expect(hint.attributes('role')).toBe('status');

    const noHint = mountDrawer({ selected: [jobItem()], hint: '' });
    expect(noHint.find('.compare-hint').exists()).toBe(false);
  });
});

describe('CompareDrawer 交互 emit', () => {
  it('列头 ✕ → emit remove(report_key)，逐列独立', async () => {
    const wrapper = mountDrawer({ selected: [jobItem(), paperItem()] });
    const removes = wrapper.findAll('.cmp-remove');
    expect(removes.length).toBe(2);
    await removes[1].trigger('click');
    expect(wrapper.emitted('remove')).toEqual([['paper:a1']]);
  });

  it('关闭钮 → emit clear', async () => {
    const wrapper = mountDrawer({ selected: [jobItem()] });
    await wrapper.find('.compare-close').trigger('click');
    expect(wrapper.emitted('clear')).toHaveLength(1);
  });
});