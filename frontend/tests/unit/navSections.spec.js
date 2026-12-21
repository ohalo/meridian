import { describe, it, expect } from 'vitest';
import { SECTIONS, SUB_SECTIONS, activeSectionId } from '@/lib/navSections';

describe('navSections', () => {
  it('六板块固定顺序与路由锚点', () => {
    expect(SECTIONS.map(s => s.label)).toEqual(['概览', '策略', '回测', '实盘', '研究', '数据']);
    expect(SECTIONS.map(s => s.path)).toEqual(['/', '/strategies', '/batch', '/paper', '/research', '/market-data']);
  });

  it.each([
    ['/', 'overview'],
    ['/strategies', 'strategies'],
    ['/strategies/abc/edit', 'strategies'],
    ['/backtest/history', 'strategies'],
    ['/backtests/9527', 'strategies'],
    ['/batch', 'backtest'],
    ['/batch/strategies/3', 'backtest'],
    ['/reports', 'backtest'],
    ['/reports/batch/12', 'backtest'],
    ['/paper', 'paper'],
    ['/paper/7', 'paper'],
    ['/research', 'research'],
    ['/vibe', 'research'],
    ['/agent', 'research'],
    ['/market-data', 'data'],
    ['/market-data/packages', 'data'],
    ['/setup/init', 'data'],
  ])('%s → %s', (path, id) => {
    expect(activeSectionId(path)).toBe(id);
  });

  it('未知路径与空值 → null', () => {
    expect(activeSectionId('/nope')).toBeNull();
    expect(activeSectionId('/paper-x')).toBeNull();
    expect(activeSectionId('')).toBeNull();
    expect(activeSectionId(null)).toBeNull();
  });

  it('板块内页签（spec §6.2）：回测/研究有多页，数据板块靠自带 tabs 不重复', () => {
    expect(SUB_SECTIONS.backtest.map(s => s.label)).toEqual(['批量回测', '报告库']);
    expect(SUB_SECTIONS.research.map(s => s.label)).toEqual(['研究工作台', 'AI 研究', 'AI 工程']);
    expect(SUB_SECTIONS.data).toBeUndefined();
    expect(SUB_SECTIONS.overview).toBeUndefined();
  });
});
