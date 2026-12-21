import { describe, it, expect } from 'vitest';
import { mount } from '@vue/test-utils';
import FleetKpiBand from '@/components/paper/FleetKpiBand.vue';

// 账户行工厂：字段形状对齐 service._account_summary（status/initial_capital 行级 + summary 概览）
function acct(over = {}) {
  return {
    id: over.id || 'a1',
    name: over.name || '账户',
    status: over.status !== undefined ? over.status : 'running',
    initial_capital: over.initial_capital !== undefined ? over.initial_capital : 1000000,
    summary: over.summary !== undefined ? over.summary : {
      total_value: 1000000,
      position_count: 0,
      today_trade_count: 0
    }
  };
}

const mountBand = (accounts) => mount(FleetKpiBand, { props: { accounts } });
const cells = (w) => w.findAll('.fleet-cell');
const valueOf = (w, i) => cells(w)[i].find('.fleet-value');

// 六格固定 DOM 序：账户数 / 运行中 / 已暂停 / 总资产 / 持仓 / 累计盈亏
describe('FleetKpiBand', () => {
  it('聚合正确性：计数与金额求和逐格对账（涨跌 ▲ 档）', () => {
    const w = mountBand([
      acct({ id: 'a1', status: 'running', initial_capital: 1000000, summary: { total_value: 1100000, position_count: 3 } }),
      acct({ id: 'a2', status: 'running', initial_capital: 1000000, summary: { total_value: 900000, position_count: 1 } }),
      acct({ id: 'a3', status: 'paused', initial_capital: 1000000, summary: { total_value: 1250000.5, position_count: 0 } })
    ]);
    expect(valueOf(w, 0).text()).toBe('3');            // 账户数
    expect(valueOf(w, 1).text()).toBe('2');            // 运行中
    expect(valueOf(w, 2).text()).toBe('1');            // 已暂停
    expect(valueOf(w, 3).text()).toBe('3,250,000.5');  // 总资产 = Σ total_value
    expect(valueOf(w, 4).text()).toBe('4');            // 持仓 = Σ position_count
    // 累计盈亏 = 10万 + (−10万) + 25万 = +25万 → ▲ + up 色档
    expect(valueOf(w, 5).text()).toBe('▲250,000.5');
    expect(valueOf(w, 5).classes()).toContain('pnl-up');
  });

  it('涨跌三分支：负=▼down（绝对值不带负号）/ 零=·flat / 无净值=—flat', () => {
    const neg = mountBand([
      acct({ status: 'paused', initial_capital: 1000000, summary: { total_value: 900000, position_count: 0 } })
    ]);
    expect(valueOf(neg, 5).text()).toBe('▼100,000');
    expect(valueOf(neg, 5).classes()).toContain('pnl-down');

    const zero = mountBand([
      acct({ status: 'running', initial_capital: 500000, summary: { total_value: 500000, position_count: 0 } })
    ]);
    expect(valueOf(zero, 5).text()).toBe('·0');
    expect(valueOf(zero, 5).classes()).toContain('pnl-flat');

    // 有账户但全无净值记录：总资产/盈亏均 '—'（缺值不假显 0）
    const noEquity = mountBand([
      acct({ status: 'running', summary: { total_value: null, position_count: 2 } })
    ]);
    expect(valueOf(noEquity, 3).text()).toBe('—');
    expect(valueOf(noEquity, 5).text()).toBe('—');
    expect(valueOf(noEquity, 5).classes()).toContain('pnl-flat');
    expect(valueOf(noEquity, 4).text()).toBe('2'); // 持仓计数与净值无关，照常聚合
  });

  it('运行脉冲灯条件出现：运行数 > 0 有点，全暂停无点', () => {
    const withRunning = mountBand([
      acct({ id: 'a1', status: 'running' }),
      acct({ id: 'a2', status: 'paused' })
    ]);
    expect(withRunning.find('.pulse-dot').exists()).toBe(true);

    const allPaused = mountBand([
      acct({ id: 'a1', status: 'paused' }),
      acct({ id: 'a2', status: 'paused' })
    ]);
    expect(allPaused.find('.pulse-dot').exists()).toBe(false);
  });

  it('缺项守卫：无 summary 行照常计数；total_value 有值行参与求和、null 行剔除；缺初始资金行不入盈亏', () => {
    const w = mountBand([
      acct({ id: 'a1', status: 'running', summary: null }),                // 无 summary（缺值守卫）
      acct({ id: 'a2', status: 'running', initial_capital: 1000000, summary: { total_value: 1200000, position_count: 5 } }),
      acct({ id: 'a3', status: 'paused', initial_capital: null, summary: { total_value: 800000, position_count: 1 } })
    ]);
    expect(valueOf(w, 0).text()).toBe('3');
    expect(valueOf(w, 1).text()).toBe('2');
    expect(valueOf(w, 2).text()).toBe('1');
    expect(valueOf(w, 3).text()).toBe('2,000,000');   // 1.2M + 0.8M（无 summary 行无净值不贡献）
    expect(valueOf(w, 4).text()).toBe('6');           // 5 + 1
    // 盈亏只聚有初始资金且总净值者：a2 +20万；a3 缺初始资金剔除
    expect(valueOf(w, 5).text()).toBe('▲200,000');
    expect(valueOf(w, 5).classes()).toContain('pnl-up');
  });

  it('无数据降级：空数组 / 未传 prop / 非数组一律整带不渲染', () => {
    expect(mountBand([]).find('.fleet-band').exists()).toBe(false);
    expect(mount(FleetKpiBand).find('.fleet-band').exists()).toBe(false);
    const bad = mount(FleetKpiBand, { props: { accounts: null } });
    expect(bad.find('.fleet-band').exists()).toBe(false);
  });

  it('响应式：accounts 更新后六格随动（列表刷新场景）', async () => {
    const w = mountBand([acct({ id: 'a1', status: 'running', summary: { total_value: 1100000, position_count: 1 } })]);
    expect(valueOf(w, 0).text()).toBe('1');
    await w.setProps({
      accounts: [
        acct({ id: 'a1', status: 'paused', summary: { total_value: 1100000, position_count: 1 } }),
        acct({ id: 'a2', status: 'running', initial_capital: 200000, summary: { total_value: 300000, position_count: 2 } })
      ]
    });
    expect(valueOf(w, 0).text()).toBe('2');
    expect(valueOf(w, 1).text()).toBe('1');
    expect(valueOf(w, 2).text()).toBe('1');
    expect(valueOf(w, 3).text()).toBe('1,400,000');
    expect(valueOf(w, 4).text()).toBe('3');
    expect(valueOf(w, 5).text()).toBe('▲200,000'); // (1.1M−1M) + (0.3M−0.2M)
  });
});