/* 卡片壳正典守卫（W15，承 W12 页头正典同型）。
   根因与 W12 一样：同一套卡片壳值被 10 个页面各抄一遍且分裂成 3 种形状
   （Vnpy 少 flex:1+min-height:0、MarketData 壳少 flex:1），于是卡高由
   「内容有多少」决定——/market-data/vnpy 卡高实测仅 438px（视口 1000），
   矮一截即「这一页跟别页长得不一样」。正典落 theme/global.css 后，
   本守卫钉住三件事：正典七项唯一归属（C1）、各页 scoped 不得再声明
   .page-container（C2）、卡片父层链路（C3/C4）——链路断一环，正典的
   flex:1 就无定高父级可撑，等于没统一。jsdom 无排版引擎，量不了高，
   像素级复测见 docs/superpowers/plans/2026-12-20-meridian-w15-brief.md。 */
import { describe, it, expect } from 'vitest';
import fs from 'fs';
import path from 'path';

const SRC = path.resolve(__dirname, '../../src');
const read = (rel) => fs.readFileSync(path.join(SRC, rel), 'utf8');
const relOf = (p) => path.relative(SRC, p).split(path.sep).join('/');
const styleBlock = (txt) => (txt.match(/<style[\s\S]*?<\/style>/g) || []).join('\n');
const templateBlock = (txt) => {
  // 贪婪取到最后一个 </template>：模板内有嵌套 <template v-if> 时非贪婪会截断
  const m = txt.match(/<template>([\s\S]*)<\/template>/);
  return m ? m[1] : '';
};

function walk(dir, out = []) {
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
    const p = path.join(dir, e.name);
    if (e.isDirectory()) walk(p, out);
    else if (/\.vue$/.test(e.name)) out.push(p);
  }
  return out;
}

const CANON = {
  background: 'var(--surface)',
  border: '1px solid var(--hairline)',
  'border-radius': 'var(--radius-ctl)',
  display: 'flex',
  'flex-direction': 'column',
  flex: '1',
  'min-height': '0',
};

/* C1：global.css 中 .page-container 恰有一份且七项逐字齐全 */
function canonBlock(css) {
  return [...css.matchAll(/\.page-container\s*\{([^}]*)\}/g)].map((m) => m[1]);
}

/* C2：.vue 的 style 块里再声明 .page-container → 违例清单（应为空） */
function localCanonRedeclared(source) {
  return [...styleBlock(source).matchAll(/\.page-container\s*\{[^}]*\}/g)].map((m) => m[0].slice(0, 40));
}

/* 首元素 class 列表（模板第一个开标签） */
function rootClasses(source) {
  const m = templateBlock(source).match(/<(\w[\w-]*)([^>]*?)\/?>/);
  if (!m) return [];
  const cls = m[2].match(/(?:^|\s)class="([^"]+)"/);
  return cls ? cls[1].trim().split(/\s+/) : [];
}

/* 某类名在 style 块里的声明体（取第一份） */
function declOf(source, clsName) {
  const m = styleBlock(source).match(new RegExp('\\.' + clsName + '\\s*\\{([^}]*)\\}'));
  return m ? m[1] : null;
}

function hasDecl(body, prop, value) {
  if (!body) return false;
  return new RegExp('(?:^|[;{\\s])' + prop.replace('-', '\\-') + '\\s*:\\s*' + value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).test(body);
}

/* C3：使用 .page-container 的页面，其父层（首元素类）须 flex:1 + min-height:0；
   首元素本身就是卡时（/agent 根即卡）链路由正典块承接，跳过 */
function chainViolations(source) {
  const roots = rootClasses(source);
  if (!roots.length || roots.includes('page-container')) return [];
  const outer = roots[0];
  const body = declOf(source, outer);
  // 显式 height 亦为定高父级（/vibe 的 .vibe-page 即此形态），链路不靠 flex:1 也成立
  if (body && /(?:^|[;{\s])height\s*:/.test(body)) return [];
  const missing = [];
  if (!hasDecl(body, 'flex', '1')) missing.push(outer + ' 缺 flex: 1');
  if (!hasDecl(body, 'min-height', '0')) missing.push(outer + ' 缺 min-height: 0');
  return missing;
}

describe('卡片壳正典（.page-container 全站唯一骨架）', () => {
  const files = walk(SRC);

  it('C1 global.css 中 .page-container 恰有一份且七项逐字齐全', () => {
    const blocks = canonBlock(read('theme/global.css'));
    expect(blocks.length, '.page-container 正典应恰有一份').toBe(1);
    for (const [prop, value] of Object.entries(CANON)) {
      expect(blocks[0], '.page-container 缺 ' + prop + ': ' + value)
        .toMatch(new RegExp(prop.replace('-', '\\-') + '\\s*:\\s*' + value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')));
    }
  });

  it('C2 各页 scoped 不得再声明 .page-container', () => {
    const offenders = [];
    for (const p of files) {
      const bad = localCanonRedeclared(fs.readFileSync(p, 'utf8'));
      if (bad.length) offenders.push(relOf(p) + ' → ' + bad.join(' | '));
    }
    expect(offenders, '卡片壳正典被抄回页面（删本地声明，改用 global.css）：\n' + offenders.join('\n')).toEqual([]);
  });

  it('C3 全部 .vue 的 .page-container 模板使用点非空且父层链路完整', () => {
    const users = [];
    const offenders = [];
    for (const p of files) {
      const src = fs.readFileSync(p, 'utf8');
      if (!/class="[^"]*\bpage-container\b/.test(templateBlock(src))) continue;
      users.push(relOf(p));
      const bad = chainViolations(src);
      if (bad.length) offenders.push(relOf(p) + ' → ' + bad.join(' | '));
    }
    expect(users.length, '守卫失明：全站应有卡片壳使用点').toBeGreaterThanOrEqual(10);
    expect(offenders, '卡父层缺 flex:1/min-height:0，卡片 flex:1 无定高父级可撑：\n' + offenders.join('\n')).toEqual([]);
  });

  it('C4 /vibe 与 /agent 已挂卡片壳、/research 两个空态分支各有报头', () => {
    expect(templateBlock(read('pages/VibeResearch.vue'))).toMatch(/class="page-container"/);
    expect(templateBlock(read('pages/AgentTasks.vue'))).toMatch(/class="agent-page page-container"/);
    const research = templateBlock(read('pages/ResearchNotebook.vue'));
    const shells = [...research.matchAll(/class="state-shell"/g)].length;
    expect(shells, 'research 空态分支应为 2 个').toBe(2);
    const masts = [...research.matchAll(/class="page-mast doc-mast"/g)].length;
    expect(masts, 'research 三态（启动中/无会话/会话）都须有报头').toBe(3);
  });

  /* ── 自检：造违例必须变红（防守卫失明，先例 pageMast.spec.js）── */
  it('自检：本地重声明正典、父层断链，必须被抓出', () => {
    const local = '<style scoped>\n.page-container {\n  background: var(--surface);\n  display: flex;\n}\n</style>';
    expect(localCanonRedeclared(local)).toHaveLength(1);
    expect(localCanonRedeclared('<style scoped>\n.foo { display: flex; }\n</style>')).toEqual([]);

    const brokenChain = `<template><div class="foo-page"><div class="page-container"><i /></div></div></template>
      <style scoped>.foo-page { display: flex; flex-direction: column; max-width: 1600px; }</style>`;
    expect(chainViolations(brokenChain)).toEqual(['foo-page 缺 flex: 1', 'foo-page 缺 min-height: 0']);
    const goodChain = `<template><div class="foo-page"><div class="page-container"><i /></div></div></template>
      <style scoped>.foo-page { display: flex; flex-direction: column; flex: 1; min-height: 0; }</style>`;
    expect(chainViolations(goodChain)).toEqual([]);
    const selfCard = `<template><div class="foo-page page-container"><i /></div></template>
      <style scoped>.foo-page { max-width: 1600px; }</style>`;
    expect(chainViolations(selfCard)).toEqual([]);
    const heightParent = `<template><div class="foo-page"><div class="page-container"><i /></div></div></template>
      <style scoped>.foo-page { display: flex; flex-direction: column; height: calc(100vh - 32px); }</style>`;
    expect(chainViolations(heightParent)).toEqual([]);
  });
});
