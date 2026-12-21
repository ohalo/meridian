import { describe, it, expect } from 'vitest';
import fs from 'node:fs';
import path from 'node:path';

const css = fs.readFileSync(
  path.resolve(process.cwd(), 'src/theme/tokens.css'),
  'utf8'
);

const EXPECTED_TOKENS = ['--surface', '--surface-2', '--ink', '--ink-2', '--ink-3', '--hairline', '--rule', '--canvas'];

function blockFor(theme) {
  const m = css.match(new RegExp(`html\\[data-theme='${theme}'\\]\\s*\\{([\\s\\S]*?)\\}`));
  if (!m) throw new Error(`tokens.css 缺少 html[data-theme='${theme}'] 块`);
  const vars = {};
  for (const [, name, rawHex] of m[1].matchAll(/(--[\w-]+)\s*:\s*(#[0-9a-fA-F]{3,6})\s*(?:!important)?\s*;/g)) {
    const n = rawHex.slice(1);
    vars[name] = n.length === 3
      ? '#' + n.split('').map((c) => c + c).join('')
      : rawHex;
  }
  return vars;
}

function luminance(hex) {
  const n = hex.replace('#', '');
  const ch = [0, 2, 4].map((i) => {
    const c = parseInt(n.slice(i, i + 2), 16) / 255;
    return c <= 0.04045 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4);
  });
  return 0.2126 * ch[0] + 0.7152 * ch[1] + 0.0722 * ch[2];
}

function contrast(a, b) {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
}

for (const theme of ['day', 'night']) {
  describe(`tokens.css · ${theme} 对比度门（WCAG AA ≥ 4.5）`, () => {
    const v = blockFor(theme);
    const pairs = [
      ['--ink vs --surface', '--ink', '--surface', 4.5],
      ['--ink-2 vs --surface', '--ink-2', '--surface', 4.5],
      ['--ink-3 vs --surface', '--ink-3', '--surface', 4.5],
      ['--ink vs --surface-2', '--ink', '--surface-2', 4.5],
      ['--ink-2 vs --surface-2', '--ink-2', '--surface-2', 4.5],
      ['--ink-3 vs --surface-2', '--ink-3', '--surface-2', 4.5],
      ['--canvas vs --surface 代码块底', '--canvas', '--surface', 3],
      ['--rule vs --surface 主栏线', '--rule', '--surface', 3],
    ];
    for (const [label, fg, bg, min] of pairs) {
      it(label, () => {
        expect(v[fg], `缺少令牌 ${fg}`).toBeTruthy();
        expect(contrast(v[fg], v[bg]), `${fg}(${v[fg]}) on ${bg}(${v[bg]})`).toBeGreaterThanOrEqual(min);
      });
    }
  });
}

it('两主题零彩色（通道差 ≤12）', () => {
  for (const theme of ['day', 'night']) {
    const vars = blockFor(theme);
    for (const name of EXPECTED_TOKENS) {
      expect(vars[name], `${theme} 缺少/格式异常 ${name}`).toBeTruthy();
    }
    // 计划 3C-1（spec §12 优先级高于 §4 冲突条款）：「全站零彩色」体制守卫随纯灰度收口退役，
    // 收敛为结构灰阶令牌（EXPECTED 名单）守灰；accent 族/up-down/warn/gold/系列彩色令牌
    // 的合法性改由 tokenContrast.spec.js 对比度门禁治理。
    for (const name of EXPECTED_TOKENS) {
      const hex = vars[name];
      const n = hex.slice(1);
      const [r, g, b] = [0, 2, 4].map((i) => parseInt(n.slice(i, i + 2), 16));
      // 纸感暖灰允许 ≤12 通道差；真彩色（如 #16a34a 差 141）必被拦截
      expect(Math.max(r, g, b) - Math.min(r, g, b), `${theme} ${name} ${hex} 非灰阶`).toBeLessThanOrEqual(12);
    }
  }
});