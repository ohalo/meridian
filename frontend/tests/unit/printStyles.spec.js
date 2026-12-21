import { describe, it, expect } from 'vitest';
import fs from 'fs';
import path from 'path';

const CSS_PATH = path.resolve(__dirname, '../../src/theme/print.css');
const TOKENS_PATH = path.resolve(__dirname, '../../src/theme/tokens.css');

// 取首个以 head 起始的块（@media print / @page），brace-match 提取其规则体；无则返回 null
function extractBlock(css, head) {
  const at = css.indexOf(head);
  if (at === -1) return null;
  const open = css.indexOf('{', at);
  if (open === -1) return null;
  let depth = 0;
  for (let i = open; i < css.length; i += 1) {
    const ch = css.charAt(i);
    if (ch === '{') depth += 1;
    else if (ch === '}') {
      depth -= 1;
      if (depth === 0) return css.slice(open + 1, i);
    }
  }
  return null;
}

// 从文本中摘除 head 起始的块（含其规则体），用于「除 @page/@media print 外无顶层规则」核验
function stripBlock(text, head) {
  const at = text.indexOf(head);
  if (at === -1) return text;
  const open = text.indexOf('{', at);
  let depth = 0;
  let end = -1;
  for (let i = open; i < text.length; i += 1) {
    const ch = text.charAt(i);
    if (ch === '{') depth += 1;
    else if (ch === '}') {
      depth -= 1;
      if (depth === 0) {
        end = i;
        break;
      }
    }
  }
  return text.slice(0, at) + text.slice(end + 1);
}

const css = fs.readFileSync(CSS_PATH, 'utf8');
// 解析前先剥注释：避免注释里的字样（如块名提及）被当作规则解析
const noComments = css.replace(/\/\*[\s\S]*?\*\//g, '');
const printBlock = extractBlock(noComments, '@media print');

describe('print.css 打印样式表（W4 路 B）', () => {
  it('文件存在且非空', () => {
    expect(css.length).toBeGreaterThan(0);
  });

  it('@media print 在场且唯一，@page 在场、页边距 14mm', () => {
    const heads = [...noComments.matchAll(/@media\s+([a-zA-Z-]+)/g)].map((m) => m.at(1));
    expect(heads).toEqual(['print']);
    expect(css).toContain('@page');
    expect(css).toMatch(/@page\s*\{[^}]*margin:\s*14mm/);
  });

  it('除 @page 与 @media print 块外无任何顶层规则（屏显零影响）', () => {
    const rest = stripBlock(stripBlock(noComments, '@media print'), '@page');
    expect(rest.trim()).toBe('');
  });

  it('令牌重赋值块在场：print 块内重赋值 surface/ink 族且只复用 tokens.css 既有名', () => {
    expect(printBlock).not.toBeNull();
    expect(printBlock).toMatch(/:root\s*,\s*html\[data-theme\]/);
    expect(printBlock).toMatch(/--surface:\s*white\s*;/);
    expect(printBlock).toMatch(/--ink:\s*black\s*;/);
    const tokens = fs.readFileSync(TOKENS_PATH, 'utf8');
    const decls = printBlock.match(/--[\w-]+\s*:/g) || [];
    expect(decls.length).toBeGreaterThanOrEqual(8);
    for (const decl of decls) {
      const name = decl.slice(0, decl.indexOf(':'));
      expect(tokens, `print.css 重赋值了 tokens.css 未定义的令牌：${name}`).toContain(`${name}:`);
    }
  });

  it('零裸 hex：全文不含 # 记号（颜色只走命名色关键字/令牌）', () => {
    expect(css).not.toContain('#');
    expect(css).not.toMatch(/#[0-9a-fA-F]{3,8}/);
  });

  it('全文不出现 screen 规则（连注释也不留屏显字样）', () => {
    expect(css.toLowerCase()).not.toContain('screen');
  });

  it('导航/操作噪音以真实类名隐藏于 print 块内', () => {
    expect(printBlock).not.toBeNull();
    for (const sel of ['.masthead', '.mast-tabs', '.sec-actions', '.export-row', '.tab-nav', '.copy-btn']) {
      expect(printBlock, `print.css 缺少 ${sel} 隐藏规则`).toContain(sel);
    }
    expect((printBlock.match(/display:\s*none/g) || []).length).toBeGreaterThanOrEqual(6);
  });

  it('表格去滚动裁剪、行不跨页断；标题与后继不分离', () => {
    expect(printBlock).toMatch(/max-height:\s*none/);
    expect(printBlock).toMatch(/overflow:\s*visible/);
    expect(printBlock).toMatch(/tr\s*\{\s*break-inside:\s*avoid/);
    expect(printBlock).toMatch(/break-after:\s*avoid/);
    for (const sel of ['.ledger-wrap', '.metrics-wrap', '.matrix-wrap', '.fig-title', '.extra-title']) {
      expect(printBlock, `print.css 缺少真实类名 ${sel}`).toContain(sel);
    }
  });

  it('加载态/错误态/空态可打印（不跨页断裂）', () => {
    for (const sel of ['.report-state', '.fig-empty', '.tab-state', '.empty-block', '.error-block']) {
      expect(printBlock, `print.css 缺少状态类 ${sel}`).toContain(sel);
    }
  });

  it('!important 尽量少且逐条注明理由', () => {
    const importantLines = css.split('\n').filter((l) => l.includes('!important'));
    expect(importantLines.length).toBeLessThanOrEqual(10);
    for (const line of importantLines) {
      expect(line, `!important 行未注明理由：${line}`).toContain('理由');
    }
  });
});
