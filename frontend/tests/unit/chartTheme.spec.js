import { describe, it, expect } from 'vitest';
import { readFileSync } from 'fs';
import path from 'path';
import {
  readChartTokens, areaFill, seriesLine, candleStyle, seriesCycle, applyChartJsDefaults,
  dataZoomTokens
} from '@/theme/chartTheme';

describe('readChartTokens', () => {
  it('① 注入 () => \'\' 时全量回退 FALLBACK 十五键', () => {
    const t = readChartTokens(() => '');
    expect(t).toEqual({
      surface: '#FBFBF9', surface2: '#F3F3F0', ink: '#111111', ink2: '#555550',
      ink3: '#6E6E68', hairline: '#E3E3E0', rule: '#111111',
      accent: '#1D4F91', gold: '#8A6524', up: '#B93A2B', down: '#1E7B4C',
      s1: '#1D4F91', s2: '#9A742E', s3: '#1F6F6B', s4: '#55606E',
    });
  });

  it('② 注入映射表时逐键取值', () => {
    const map = {
      '--surface': '#fafafa',
      '--surface-2': '#f0f0f0',
      '--ink': '#222222',
      '--ink-2': '#444444',
      '--ink-3': '#666666',
      '--hairline': '#cccccc',
      '--rule': '#111111',
      '--accent': '#123456',
      '--gold': '#234567',
      '--up': '#345678',
      '--down': '#456789',
      '--series-1': '#567890',
      '--series-2': '#678901',
      '--series-3': '#789012',
      '--series-4': '#890123'
    };
    const t = readChartTokens((name) => map[name]);
    expect(t.surface).toBe('#fafafa');
    expect(t.surface2).toBe('#f0f0f0');
    expect(t.ink).toBe('#222222');
    expect(t.ink2).toBe('#444444');
    expect(t.ink3).toBe('#666666');
    expect(t.hairline).toBe('#cccccc');
    expect(t.rule).toBe('#111111');
    expect(t.accent).toBe('#123456');
    expect(t.gold).toBe('#234567');
    expect(t.up).toBe('#345678');
    expect(t.down).toBe('#456789');
    expect(t.s1).toBe('#567890');
    expect(t.s2).toBe('#678901');
    expect(t.s3).toBe('#789012');
    expect(t.s4).toBe('#890123');
  });
});

describe('seriesLine 四线型语法', () => {
  it('③ 系列四色循环：s1 实粗 / s2 虚 / s3 点 / s4 细（避红绿防混涨跌）', () => {
    const t = readChartTokens(() => '');
    expect(seriesLine(t, 0)).toEqual({ color: t.s1, type: 'solid', width: 2 });
    expect(seriesLine(t, 1)).toEqual({ color: t.s2, type: 'dashed', width: 1.5 });
    expect(seriesLine(t, 2)).toEqual({ color: t.s3, type: 'dotted', width: 1.5 });
    expect(seriesLine(t, 3)).toEqual({ color: t.s4, type: 'solid', width: 1 });
    expect(seriesLine(t, 4)).toEqual(seriesLine(t, 0));
  });
});

describe('candleStyle K 线语法', () => {
  it('④ K 线 v2：涨空心（surface 底·涨红描边）/ 跌实心（跌绿体）', () => {
    const t = readChartTokens(() => '');
    expect(candleStyle(t)).toEqual({
      color: t.surface, borderColor: t.up, color0: t.down, borderColor0: t.down,
    });
  });
});

describe('seriesCycle 系列色循环', () => {
  it('⑧ seriesCycle 五色循环（饼图/多切片画布；勘误批一 I-1：第 5 色 ink-3，n≥6 才回绕）', () => {
    const t = readChartTokens(() => '');
    expect([0, 1, 2, 3, 4, 5].map((i) => seriesCycle(t, i)))
      .toEqual([t.s1, t.s2, t.s3, t.s4, t.ink3, t.s1]);
  });
});

describe('areaFill', () => {
  it('⑥ rgba(r, g, b, a) 空格分隔格式，hex→rgb 换算正确', () => {
    const t = readChartTokens(() => '');
    expect(areaFill(t.ink, 0.08)).toMatch(/^rgba\(17, 17, 17, 0\.08\)$/);
    expect(areaFill('#fff', 0.5)).toBe('rgba(255, 255, 255, 0.5)');
  });
});

describe('applyChartJsDefaults', () => {
  it('⑦ 写入 stub defaults 的 color/borderColor 与 legend/tooltip', () => {
    const t = readChartTokens(() => '');
    const stubChart = {
      defaults: {
        plugins: {
          legend: { labels: {} },
          tooltip: {}
        }
      }
    };
    applyChartJsDefaults(t, stubChart);
    expect(stubChart.defaults.color).toBe(t.ink2);
    expect(stubChart.defaults.borderColor).toBe(t.hairline);
    expect(stubChart.defaults.plugins.legend.labels.color).toBe(t.ink2);
    expect(stubChart.defaults.plugins.tooltip.backgroundColor).toBe(t.ink);
    expect(stubChart.defaults.plugins.tooltip.titleColor).toBe(t.surface);
    expect(stubChart.defaults.plugins.tooltip.bodyColor).toBe(t.surface);
    expect(stubChart.defaults.plugins.tooltip.borderColor).toBe(t.ink);
  });
});

describe('dataZoomTokens M-5 slider 令牌化', () => {
  it('⑨ 框/影/字走 hairline·accent·ink2，手柄空心 surface 面', () => {
    const t = readChartTokens(() => '');
    const dz = dataZoomTokens(t);
    expect(dz.borderColor).toBe(t.hairline);
    expect(dz.backgroundColor).toBe('transparent');
    expect(dz.fillerColor).toBe(areaFill(t.accent, 0.15));
    expect(dz.dataBackground.lineStyle.color).toBe(t.hairline);
    expect(dz.selectedDataBackground.lineStyle.color).toBe(t.accent);
    expect(dz.handleStyle).toEqual({ color: t.surface, borderColor: t.ink3 });
    expect(dz.moveHandleStyle).toEqual({ color: t.ink3, opacity: 0.85 });
    expect(dz.textStyle).toEqual({ color: t.ink2 });
    expect(dz.brushStyle.color).toBe(areaFill(t.accent, 0.15));
    expect(dz.emphasis.handleStyle.borderColor).toBe(t.accent);
    expect(dz.emphasis.moveHandleStyle.color).toBe(t.accent);
  });
});

// M-2（计划 6）：FALLBACK ≡ tokens.css day 支硬门禁。FALLBACK 是 jsdom 兜底的
// 非权威镜像，此前靠人工对齐；此断言封死单边漂移（改任一侧必须两侧同改）。
// night 支不在范围：FALLBACK 语义即 day 兜底。解析风格镜像 tokenContrast.spec.js
//（剥注释 + indexOf 切块，I-1 硬化：注释里的 #hex 字面量不参与解析）。
describe('FALLBACK≡tokens.css day 支（M-2 同步门禁）', () => {
  const css = readFileSync(path.resolve(__dirname, '../../src/theme/tokens.css'), 'utf8')
    .replace(/\/\*[\s\S]*?\*\//g, '');
  const dayStart = css.indexOf('{', css.indexOf("html[data-theme='day']")) + 1;
  const DAY = {};
  css.slice(dayStart, css.indexOf('}', dayStart))
    .replace(/--([a-z0-9-]+):\s*([^;]+);/g, (_, k, v) => { DAY[k] = v.trim().toLowerCase(); });
  const KEY_TO_PROP = {
    surface: 'surface', surface2: 'surface-2', ink: 'ink', ink2: 'ink-2',
    ink3: 'ink-3', hairline: 'hairline', rule: 'rule', accent: 'accent',
    gold: 'gold', up: 'up', down: 'down', s1: 'series-1', s2: 'series-2',
    s3: 'series-3', s4: 'series-4',
  };
  it('⑩ FALLBACK 十五键逐值 ≡ tokens.css day 支（漂移数组须为空）', () => {
    const t = readChartTokens(() => '');
    const drift = [];
    Object.keys(KEY_TO_PROP).forEach((key) => {
      const prop = KEY_TO_PROP[key];
      expect(DAY[prop], `tokens.css day 支缺 --${prop}`).toBeTruthy();
      if (String(t[key]).toLowerCase() !== DAY[prop]) {
        drift.push(`${key}: FALLBACK=${t[key]} tokens.css=${DAY[prop]}`);
      }
    });
    expect(drift, 'FALLBACK 与 tokens.css day 支漂移：' + drift.join('; ')).toEqual([]);
  });
});
