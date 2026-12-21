import { describe, it, expect } from 'vitest';
import {
  summarizeAccounts, accountReturnPctPoints, reportReturnPctPoints,
  formatPctPoints, formatMoney, shortTime, progressPercent
} from '@/lib/overview';

describe('summarizeAccounts', () => {
  it('空/非数组 → 全零', () => {
    expect(summarizeAccounts([])).toEqual({ count: 0, running: 0, totalValue: 0 });
    expect(summarizeAccounts(null)).toEqual({ count: 0, running: 0, totalValue: 0 });
  });
  it('求和 total_value、统计 running，缺 summary 的账户计入数量不计金额', () => {
    const acc = [
      { id: 1, summary: { total_value: 1000.5, running: true } },
      { id: 2, summary: { total_value: 500, running: false } },
      { id: 3 }
    ];
    expect(summarizeAccounts(acc)).toEqual({ count: 3, running: 1, totalValue: 1500.5 });
  });
  it('total_value 非数值按 0', () => {
    expect(summarizeAccounts([{ summary: { total_value: 'abc' } }]).totalValue).toBe(0);
  });
});

describe('收益单位分派（B1 红线）', () => {
  it('batch 报告 total_return 分数 ×100', () => {
    expect(reportReturnPctPoints({ source: 'batch', metrics: { total_return: 0.2706 } })).toBeCloseTo(27.06, 6);
  });
  it('paper 账户 summary.return_pct 百分点直显', () => {
    expect(accountReturnPctPoints({ summary: { return_pct: 27.06 } })).toBeCloseTo(27.06, 6);
  });
  it('缺 metrics/缺值 → null', () => {
    expect(reportReturnPctPoints({ source: 'job' })).toBeNull();
    expect(accountReturnPctPoints({})).toBeNull();
  });
});

describe('formatPctPoints', () => {
  it('正/负/零/null', () => {
    expect(formatPctPoints(2.5)).toEqual({ sign: 'up', text: '▲2.50%' });
    expect(formatPctPoints(-1.25)).toEqual({ sign: 'down', text: '▼1.25%' });
    expect(formatPctPoints(0)).toEqual({ sign: 'flat', text: '·0.00%' });
    expect(formatPctPoints(null)).toEqual({ sign: 'flat', text: '—' });
  });
});

describe('杂项格式化', () => {
  it('formatMoney：千分位，缺值 —', () => {
    expect(formatMoney(1234567.891)).toBe('1,234,567.89');
    expect(formatMoney(null)).toBe('—');
  });
  it('shortTime：ISO→MM-DD HH:mm，缺值 —', () => {
    expect(shortTime('2026-12-18T09:05:00')).toBe('12-18 09:05');
    expect(shortTime('')).toBe('—');
  });
  it('progressPercent：完成/总数取整夹紧，total 缺/0 → 0', () => {
    expect(progressPercent({ total: 8, completed: 3 })).toBe(38);
    expect(progressPercent({ total: 0, completed: 0 })).toBe(0);
    expect(progressPercent({ total: 4, completed: 9 })).toBe(100);
    expect(progressPercent(null)).toBe(0);
  });
});