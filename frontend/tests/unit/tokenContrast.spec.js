import { describe, it, expect } from 'vitest';
import { readFileSync } from 'fs';
import path from 'path';

// 解析 tokens.css：抽 day 支（:root,html[data-theme='day']）与 night 支
// I-1 硬化（3C-1 质量审）：解析前剥除全部注释——封死「行尾注释内样式文本覆盖真值」
// 与「注释内 } 截断块」两条静默绕过路径（注释里的 #hex 字面量不再参与解析）。
const css = readFileSync(path.resolve(__dirname, '../../src/theme/tokens.css'), 'utf8')
  .replace(/\/\*[\s\S]*?\*\//g, '');
function block(marker) {
  const i = css.indexOf(marker);
  const start = css.indexOf('{', i) + 1;
  const end = css.indexOf('}', start);
  const out = {};
  css.slice(start, end).replace(/--([a-z0-9-]+):\s*([^;]+);/g, (_, k, v) => { out[k] = v.trim(); });
  return out;
}
const DAY = block("html[data-theme='day']");
const NIGHT = block("html[data-theme='night']");

function lum(hex) {
  const h = hex.replace('#', '');
  const ch = (i) => parseInt(h.slice(i, i + 2), 16) / 255;
  const f = (c) => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4);
  const [r, g, b] = [f(ch(0)), f(ch(2)), f(ch(4))];
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}
const cr = (a, b) => { const [l1, l2] = [lum(a), lum(b)].sort((x, y) => y - x); return (l1 + 0.05) / (l2 + 0.05); };

// M-2 硬化（3C-1 质量审）：参与对比度断言的令牌必须为 6 位 hex——
// 3 位缩写 / rgb() / 8 位 alpha hex 会被 lum() 静默错算，先断言格式再实算，报错带键名。
const HEX6 = /^#[0-9a-fA-F]{6}$/;
const assertHex6 = (T, name, k) => {
  expect(T[k], `${name} --${k} 须为 6 位 hex，实为 ${T[k]}`).toMatch(HEX6);
};

const TEXT_PAIRS = [ // [前景, 背景组, 说明] —— 文本级 ≥4.5
  ['accent', 'surface'], ['accent', 'surface-2'], ['gold', 'surface'], ['gold', 'surface-2'],
  ['up', 'surface'], ['up', 'surface-2'], ['down', 'surface'], ['down', 'surface-2'],
  ['warn', 'surface'], ['warn', 'surface-2'], ['danger', 'surface'], ['danger', 'surface-2'],
  ['ink', 'accent-soft'], ['accent', 'accent-soft'], ['warn', 'accent-soft'], ['on-accent', 'accent'], ['on-accent', 'accent-hover'],
  // 注：accent-soft 选中行内禁排 ink-3 文本（4.39 不过 AA，终审 M-1 记档）；down×accent-soft 日支恰 4.50 贴线
  ['on-accent', 'danger'], ['on-accent', 'danger-hover'],
  // 代码/日志正典（--canvas 实底 + --surface 反色字：.log-block / .extra-pre）
  // ——两主题为互逆对，钉住防任一侧被改成低对比
  ['surface', 'canvas'],
];
const GRAPH_PAIRS = ['series-1', 'series-2', 'series-3', 'series-4']; // 图形级 ≥3 对 surface

describe('tokens.css v2 对比度门禁（spec §12）', () => {
  [['day', DAY], ['night', NIGHT]].forEach(([name, T]) => {
    it(`${name}：文本级组合全部 ≥4.5`, () => {
      TEXT_PAIRS.forEach(([fg, bg]) => {
        assertHex6(T, name, fg);
        assertHex6(T, name, bg);
        expect(cr(T[fg], T[bg]), `${name} ${fg}/${bg}`).toBeGreaterThanOrEqual(4.5);
      });
    });
    it(`${name}：图表系列对 surface ≥3`, () => {
      GRAPH_PAIRS.forEach((k) => {
        assertHex6(T, name, k);
        expect(cr(T[k], T.surface), `${name} ${k}/surface`).toBeGreaterThanOrEqual(3);
      });
    });
  });
  it('danger 与 up 同源（§12.4）', () => {
    expect(DAY.danger).toBe(DAY.up);
    expect(NIGHT.danger).toBe(NIGHT.up);
  });
});
