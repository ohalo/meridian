import { describe, it, expect } from 'vitest';
import { buildCommandItems, filterCommands } from '@/lib/commands';

const strategies = [
  { id: 's1', name: '双均线策略', classification: 'runnable' },
  { id: 's2', name: '轮动 v2', classification: 'needs_review' }
];
const reports = [
  { report_key: 'batch:9', source: 'batch', id: 9, name: '沪深300轮动', strategy_name: '轮动' },
  { report_key: 'paper:3', source: 'paper', id: 3, name: null, strategy_name: '模拟盘C' }
];

describe('buildCommandItems', () => {
  it('页面/策略/报告三组，路由目标正确', () => {
    const items = buildCommandItems({ strategies, reports });
    const pages = items.filter(i => i.group === '页面');
    expect(pages.length).toBe(8); // 6 板块 + 初始化向导 + 报告库
    expect(pages.find(p => p.label === '初始化向导').path).toBe('/setup/init');
    const strat = items.find(i => i.id === 'strategy:s1');
    expect(strat.path).toBe('/strategies/s1/edit');
    const rep = items.find(i => i.id === 'report:paper:3');
    expect(rep.path).toBe('/reports/paper/3');
    expect(rep.label).toBe('模拟盘C'); // name 缺失回落 strategy_name
  });
});

describe('filterCommands', () => {
  it('空串返回前 20 条', () => {
    const items = buildCommandItems({ strategies, reports });
    expect(filterCommands(items, '').length).toBeLessThanOrEqual(20);
    expect(filterCommands(items, '').length).toBeGreaterThan(0);
  });
  it('大小写不敏感子串匹配标签与路由', () => {
    const items = buildCommandItems({ strategies, reports });
    expect(filterCommands(items, '双均').map(i => i.label)).toContain('双均线策略');
    expect(filterCommands(items, 'SETUP').map(i => i.path)).toContain('/setup/init');
    expect(filterCommands(items, '模拟盘C').map(i => i.label)).toEqual(['模拟盘C']); // name 缺失回落 strategy_name 后可检索
    expect(filterCommands(items, 'zzzz不存在')).toHaveLength(0);
  });
  it('结果上限 20', () => {
    const many = Array.from({ length: 50 }, (_, i) => ({ id: `x${i}`, group: '策略', label: `策略${i}`, hint: 'h', path: `/${i}` }));
    expect(filterCommands(many, '策略')).toHaveLength(20);
  });
});