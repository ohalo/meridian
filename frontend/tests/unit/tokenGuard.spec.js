import { describe, it, expect } from 'vitest';
import fs from 'fs';
import path from 'path';

const SRC = path.resolve(__dirname, '../../src');
function walk(dir, out = []) {
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
    const p = path.join(dir, e.name);
    if (e.isDirectory()) walk(p, out);
    else if (/\.(vue|js|css)$/.test(e.name)) out.push(p);
  }
  return out;
}
const files = walk(SRC);
const legacyBridge = path.join(SRC, 'theme/legacy-vars.css');

// 计划 3C / spec §12 裁决（勘误批十一 M3b）：accent 族三名与 danger 一名作为 v2 令牌合法复活
// （值全部为 §12 重新实测色板，非桥旧值回潮）；其余旧名族维持永久禁现。
// 本注释刻意不书任何旧名字面量——守卫 walk 现只扫 src/ 才安全，不留扫描面扩大的未来雷。
const LEGACY_NAMES = ['--bg', '--text-primary', '--text-secondary', '--text-tertiary',
  '--border', '--border-light', '--accent-softer',
  '--success', '--success-soft', '--warning', '--warning-soft', '--danger-soft',
  '--shadow-sm', '--shadow-md', '--shadow-lg', '--radius-sm', '--radius-md', '--radius-lg',
  '--transition-fast', '--transition-base', '--transition-slow'];

describe('令牌守门员（替代 themeBridge.spec）', () => {
  it('过渡桥文件已删除', () => {
    expect(fs.existsSync(legacyBridge)).toBe(false);
  });

  it('旧变量名全库禁现（定义与消费均不可）', () => {
    for (const f of files) {
      const text = fs.readFileSync(f, 'utf8');
      for (const name of LEGACY_NAMES) {
        expect(text, `${f} 仍引用旧变量 ${name}`).not.toContain(name);
      }
    }
  });

  it('全库 var(--*) 消费名均有定义：tokens.css 或消费文件自身', () => {
    const tokens = fs.readFileSync(path.join(SRC, 'theme/tokens.css'), 'utf8');
    const definedInTokens = new Set([...tokens.matchAll(/(--[\w-]+)\s*:/g)].map((m) => m[1]));
    const dangling = [];
    for (const f of files) {
      const text = fs.readFileSync(f, 'utf8');
      // 勘误批十：['\"]? 兼容 Vue 内联 style 引号键定义（'--x': v）——PythonCodeEditor --editor-min-height 实为定义非悬空
      const own = new Set([...text.matchAll(/(--[\w-]+)['"]?\s*:/g)].map((m) => m[1]));
      for (const m of text.matchAll(/var\(\s*(--[\w-]+)/g)) {
        if (!definedInTokens.has(m[1]) && !own.has(m[1])) dangling.push(`${f}: ${m[1]}`);
      }
    }
    expect(dangling).toEqual([]);
  });

  it('报头定高与字号/间距令牌不脱钩（任务 1 质量审 Important）', () => {
    const tokens = fs.readFileSync(path.join(SRC, 'theme/tokens.css'), 'utf8');
    const num = (name) => parseFloat(tokens.match(new RegExp(name + ':\\s*([\\d.]+)px'))[1]);
    const mastH = num('--mast-h');
    const natural = 2 * num('--sp-2') + num('--rule-w') + num('--fs-title') * 1.6;
    expect(mastH).toBeGreaterThanOrEqual(natural);
    // 勘误批十：页签行增量=fs-lead(14)×1.2≈17 + sp-1×2=8 → 下限 78.0；实测增量 25px（78.19−53.19 @Edge 1440×900）。
    // 旧式误用 fs-title(22)→下限 83.2 与令牌 80/实测 78.19 脱节——报头页签排版是正文级非标题级，公式应描述实际排版。
    expect(num('--mast-tabs-h')).toBeGreaterThanOrEqual(natural + num('--fs-lead') * 1.2 + num('--sp-1') * 2);
  });

  it('main.js 样式引序钉死：tokens → global，且不再引 legacy-vars（终审 M1）', () => {
    const main = fs.readFileSync(path.join(SRC, 'main.js'), 'utf8');
    const ti = main.indexOf("theme/tokens.css");
    const gi = main.indexOf("theme/global.css");
    expect(ti).toBeGreaterThan(-1);
    expect(gi).toBeGreaterThan(ti);
    expect(main).not.toContain('legacy-vars');
  });
});
