import { describe, it, expect } from 'vitest';
import fs from 'fs';
import path from 'path';

// W5 焦点环守门（spec §2 路 A 第 4 条，2026-12-19）：
// 防的是以后有人再写 `.foo:focus { outline: none }` 把 global.css 的
// :focus-visible 键盘焦点环压掉。判定规则：
//   src/**/*.{vue,css} 中任何 outline: none，除非所在规则选择器含
//   :not(:focus-visible)，或该行带「已注明替代指示」注释，否则违规。
// 豁免注释格式（钉死，不得放宽）：
//   与 outline: none 同行书写  /* focus-indicator: <焦点指示落在哪> */
// 合规改写形态：选择器改 :focus:not(:focus-visible)，或裸规则摘出后
//   另立 `.x:focus:not(:focus-visible) { outline: none; }` 独立规则。

const SRC = path.resolve(__dirname, '../../src');
const FOCUS_INDICATOR_MARK = /\/\* focus-indicator: [^*]+\*\//;
const HAS_OUTLINE_NONE = /outline\s*:\s*none\b/;

function walk(dir, out = []) {
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
    const p = path.join(dir, e.name);
    if (e.isDirectory()) walk(p, out);
    else if (/\.(vue|css)$/.test(e.name)) out.push(p);
  }
  return out;
}

// 剥注释但保留行号（注释内非换行符置空），避免注释里的 outline:none 字面量误报
function stripComments(text) {
  return text.replace(/\/\*[\s\S]*?\*\//g, (m) => m.replace(/[^\n]/g, ''));
}

// 核心判定：对一段源码文本返回违规描述数组（空数组 = 合规）
function findViolations(raw) {
  const violations = [];
  const exemptLines = new Set();
  raw.split('\n').forEach((line, i) => {
    if (HAS_OUTLINE_NONE.test(line) && FOCUS_INDICATOR_MARK.test(line)) exemptLines.add(i + 1);
  });
  const text = stripComments(raw);
  const re = /outline\s*:\s*none\b/g;
  let m;
  while ((m = re.exec(text)) !== null) {
    const ln = text.slice(0, m.index).split('\n').length;
    if (exemptLines.has(ln)) continue;
    const brace = text.lastIndexOf('{', m.index);
    if (brace === -1) {
      violations.push('line ' + ln + ': outline:none 无选择器上下文');
      continue;
    }
    const boundary = Math.max(text.lastIndexOf('}', brace), text.lastIndexOf(';', brace));
    const selector = text.slice(boundary + 1, brace).trim().replace(/\s+/g, ' ');
    if (!selector.includes(':not(:focus-visible)')) {
      violations.push('line ' + ln + ': 选择器 "' + selector + '" 压掉焦点环');
    }
  }
  return violations;
}

describe('焦点环守门 focusRing', () => {
  it('全库扫描：outline:none 不得出现在不含 :not(:focus-visible) 的选择器里', () => {
    const files = walk(SRC);
    expect(files.length).toBeGreaterThan(0);
    const violations = [];
    for (const f of files) {
      const raw = fs.readFileSync(f, 'utf8');
      for (const v of findViolations(raw)) {
        violations.push(path.relative(process.cwd(), f) + ' → ' + v);
      }
    }
    expect(violations).toEqual([]);
  });

  it('自检：典型违例必须判红（本守卫存在的目的）', () => {
    // 守卫要防的确切形态
    expect(findViolations('.foo:focus { outline: none; }')).not.toHaveLength(0);
    expect(findViolations('.foo:focus{outline:none}')).not.toHaveLength(0);
    // 裸元素/类规则上的 outline:none（无焦点态选择器）
    expect(findViolations('textarea {\n  resize: vertical;\n  outline: none;\n}')).not.toHaveLength(0);
    // 多声明混排也算违例
    expect(findViolations('.bar:focus { border-color: red; outline: none; }')).not.toHaveLength(0);
  });

  it('自检：合规形态必须放行（防止守卫变成永红）', () => {
    // 标准修法：选择器加 :not(:focus-visible)（单行/多行）
    expect(findViolations('.foo:focus:not(:focus-visible) { outline: none; }')).toHaveLength(0);
    expect(findViolations(
      '.foo:focus:not(:focus-visible) {\n  outline: none;\n  border-color: red;\n}'
    )).toHaveLength(0);
    // 裸规则摘出后另立独立规则
    expect(findViolations(
      '.foo {\n  resize: vertical;\n}\n.foo:focus:not(:focus-visible) { outline: none; }'
    )).toHaveLength(0);
    // 同行豁免注释（已有自定义焦点指示时）
    expect(findViolations(
      '  outline: none; /* focus-indicator: .wrap:focus-within { border-color: red } */'
    )).toHaveLength(0);
    // 注释里的 outline:none 字面量不算
    expect(findViolations('/* legacy: outline:none 已迁移 */\n.foo { color: red; }')).toHaveLength(0);
  });
});
