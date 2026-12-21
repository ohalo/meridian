/* 页头正典守卫（W12，用户实报「#/batch 与其他页面样式不一致」「#/market-data/overview
   样式也不一样」的收口防回归）。
   根因不是某个值写错，而是同一套报头值被写成四套方言同名不同实（sec-/doc-/cmd-/
   archive-mast）：根级 display/justify/align/gap/padding/border-bottom 各页各写一遍，
   于是 cmd-mast 一处 align-items:center + padding:10px 就让 /batch 报头比全站矮一截，
   而 market-data 板块壳另有第三种形态（h2 页题 + 图标页签条）——同页两个 h2、两套页签条。
   家规（钉死，不得放宽）：
     R1 业务页报头根必须挂正典类 .page-mast（方言类保留用于内容样式与既有 spec 选择）；
     R2 正典六项（display/justify-content/align-items/gap/padding/border-bottom）只能由
        theme/global.css 的 .page-mast 决定，各页 scoped 的方言根规则不得再声明其中任何一项；
     R3 板块壳页签条用 .page-subnav，同样不得在 scoped 里重声明六项；
     R4 板块壳不得写页题 h2——页题唯一落点是子页自己的 .page-mast（双页头＝R4 违例）；
     R5 路由到的业务页若无报头，必须落在下方 EXEMPT 登记表里写明理由（逼一次显式判断）。
     R6 版心骨架层（页根类 / 卡片壳 .page-container / 板块壳滚动层 .page-body）不得声明
        水平内边距——水平缩进只此 .app-main 一处，否则同一条 2px 分割线在不同页起点不同
        （实测 /batch 曾比全站多缩 16px、/agent 多缩 22px，即用户报的「样式不一致」）。
   jsdom 无排版引擎，量不了高度——本守卫钉「正典归属关系不被改写」，像素级复测见
   docs/superpowers/plans/2026-12-20-meridian-w12-mast-canon-brief.md 的 Edge 实测段。 */
import { describe, it, expect } from 'vitest';
import fs from 'fs';
import path from 'path';

const SRC = path.resolve(__dirname, '../../src');
const read = (rel) => fs.readFileSync(path.join(SRC, rel), 'utf8');
const styleBlock = (txt) => (txt.match(/<style[\s\S]*?<\/style>/g) || []).join('\n');
const relOf = (p) => path.relative(SRC, p).split(path.sep).join('/');

function walk(dir, out = []) {
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
    const p = path.join(dir, e.name);
    if (e.isDirectory()) walk(p, out);
    else if (/\.vue$/.test(e.name)) out.push(p);
  }
  return out;
}

const CANON_PROPS = ['display', 'justify-content', 'align-items', 'gap', 'padding', 'border-bottom'];
const DIALECTS = ['sec-mast', 'doc-mast', 'cmd-mast', 'archive-mast'];
// 豁免：概览头版 .fp-mast 是杂志头版版面（另成一支，本就不该被页头正典拉平）
const FRONT_PAGE = 'fp-mast';

/* ① 声明了正典六项的「方言根规则」→ 违例清单（R2） */
function canonPropViolations(source) {
  const css = styleBlock(source);
  const out = [];
  const re = new RegExp('\\.(?:' + DIALECTS.join('|') + ')\\s*\\{([^}]*)\\}', 'g');
  for (const m of css.matchAll(re)) {
    const hit = CANON_PROPS.filter((p) => new RegExp('(?:^|[;{\\s])' + p + '\\s*:').test(m[1]));
    if (hit.length) out.push({ block: m[0].slice(0, 40), props: hit });
  }
  return out;
}

/* ② 带方言类却没带正典类的报头根 → 违例（R1） */
function missingCanonClass(source) {
  const out = [];
  for (const m of source.matchAll(/class="([^"]*)"/g)) {
    const cls = m[1].split(/\s+/);
    if (cls.some((c) => DIALECTS.includes(c)) && !cls.includes('page-mast')) {
      out.push(m[1]);
    }
  }
  return out;
}

/* ③ 正典类自身不得被 scoped 重新定义根级六项（防止有人把六项搬回页面里） */
function canonClassRedeclared(source) {
  const css = styleBlock(source);
  const out = [];
  for (const m of css.matchAll(/\.page-(?:mast|subnav)\s*\{([^}]*)\}/g)) {
    const hit = CANON_PROPS.filter((p) => new RegExp('(?:^|[;{\\s])' + p + '\\s*:').test(m[1]));
    if (hit.length) out.push(hit);
  }
  return out;
}

/* 版心骨架层登记表：页根类（模板首元素的第一个 class）+ 卡片壳 .page-container
   + 板块壳滚动层 .page-body（MarketData 壳专有）。这三层的内边距会把页头分割线、
   内容左边缘整体推移，页页不同＝用户眼里「这一页跟别的不一样」的直接来源。 */
function insetOwners(source) {
  const tpl = source.slice(source.indexOf('<template>'), source.indexOf('<script'));
  const firstTag = tpl.match(/<template>[\s\S]*?<(?:\w[\w-]*)((?:\s+[^>]*?)?)>/);
  const owners = [];
  if (firstTag) {
    const cls = firstTag[1].match(/(?:^|\s)class="([^"]+)"/);
    if (cls) owners.push(cls[1].trim().split(/\s+/)[0]);
  }
  if (/class="[^"]*\bpage-container\b/.test(tpl)) owners.push('page-container');
  if (/class="[^"]*\bpage-body\b/.test(tpl) && /class="[^"]*\bpage-subnav\b/.test(tpl)) owners.push('page-body');
  return owners;
}

/* ④ 版心骨架层声明水平内边距 → 违例清单（R6：水平缩进只此 .app-main 一处；
      padding-top/bottom 属页内纵向节奏，不在判定域） */
function insetPaddingViolations(source) {
  const css = styleBlock(source);
  const out = [];
  for (const sel of insetOwners(source)) {
    const re = new RegExp('\\.' + sel + '\\s*\\{([^}]*)\\}', 'g');
    for (const m of css.matchAll(re)) {
      const hit = m[1]
        .split(';')
        .map((decl) => decl.trim())
        .filter((decl) => /^padding(?!-(?:top|bottom|block))[a-z-]*\s*:/.test(decl) && !/:\s*0(px)?\s*$/.test(decl));
      if (hit.length) out.push(sel + ' { ' + hit.join('; ') + ' }');
    }
  }
  return out;
}

/* ⑤ 页签条自带底色带 / 把骨架搬回 scoped → 违例（R7） */
function subnavStripViolations(source) {
  const tpl = source.slice(source.indexOf('<template>'), source.indexOf('<script'));
  const strip = tpl.match(/class="([^"]*\bpage-subnav\b[^"]*)"/);
  if (!strip) {
    return [];
  }
  const css = styleBlock(source);
  const out = [];
  for (const cls of strip[1].split(/\s+/).filter((c) => c && c !== 'page-subnav')) {
    const re = new RegExp('\\.' + cls + '\\s*(?::[a-z-]+)?\\s*\\{([^}]*)\\}', 'g');
    for (const m of css.matchAll(re)) {
      const hit = m[1]
        .split(';')
        .map((d) => d.trim())
        .filter((d) => /^(?:background|background-color|padding|border-bottom)\s*:/.test(d)
          && !/:\s*(?:transparent|0(px)?)\s*$/.test(d));
      if (hit.length) out.push('.' + cls + ' { ' + hit.join('; ') + ' }');
    }
  }
  return out;
}

/* 路由 → 页组件登记表（从 router 源码解析，新增页面自动进入判定域） */
const ROUTER = read('router/index.js');
const COMPONENT_OF = {};
for (const m of ROUTER.matchAll(/const\s+(\w+)\s*=\s*\(\)\s*=>\s*import\([\s\S]*?'([^']+)'\s*\)/g)) {
  COMPONENT_OF[m[1]] = m[2].replace(/^@\//, '');
}
const ROUTED_PAGES = [...new Set(
  [...ROUTER.matchAll(/component:\s*(\w+)/g)]
    .map((m) => COMPONENT_OF[m[1]])
    .filter(Boolean)
)];

/* 无 .page-mast 的路由页豁免登记表（每项必须写理由，新增页面无报头会在此失败） */
const EXEMPT = {
  'pages/OverviewHome.vue': '概览头版：杂志头版版面（.fp-mast 自成一支），不是业务页报头',
  'components/ExperimentalFeatures.vue': '/setup/init 首启向导（brand + bundle 进度），非业务页',
  'pages/StrategyEditor.vue': 'IDE 工作台：报头位由 workbench/CommandBar 承接（命令条语法）',
  'components/BacktestStrategyEditor.vue': 'legacy 路由 /backtest/strategy-editor，程序文档裁决为待删路由，不付重写成本',
  'pages/MarketData/Layout.vue': '板块壳页：以 .page-subnav 页签条承责，页题落在子页自己的 .page-mast'
};

describe('页头正典（.page-mast / .page-subnav 全站唯一骨架）', () => {
  const files = walk(SRC);

  it('路由登记表可用：路由页数量与组件解析一致（守卫自身不失明）', () => {
    expect(ROUTED_PAGES.length).toBeGreaterThanOrEqual(20);
    for (const rel of ROUTED_PAGES) {
      expect(fs.existsSync(path.join(SRC, rel)), '路由指向不存在的组件：' + rel).toBe(true);
    }
  });

  it('R1 业务页报头根必须同时挂 .page-mast 正典类', () => {
    const offenders = [];
    for (const p of files) {
      const bad = missingCanonClass(fs.readFileSync(p, 'utf8'));
      if (bad.length) offenders.push(relOf(p) + ' → ' + bad.join(' | '));
    }
    expect(offenders, '方言报头未挂正典类：\n' + offenders.join('\n')).toEqual([]);
  });

  it('R2 方言根规则不得重声明正典六项（六项归 global.css）', () => {
    const offenders = [];
    for (const p of files) {
      const bad = canonPropViolations(fs.readFileSync(p, 'utf8'));
      if (bad.length) offenders.push(relOf(p) + ' → ' + bad.map((b) => b.props.join('/')).join(' | '));
    }
    expect(offenders, '页面 scoped 抢回正典六项：\n' + offenders.join('\n')).toEqual([]);
  });

  it('R3 板块壳页签条走 .page-subnav 且不在 scoped 内重声明骨架', () => {
    const layout = read('pages/MarketData/Layout.vue');
    expect(layout).toMatch(/class="page-subnav"/);
    expect(layout).toMatch(/nav\s+class="mast-tabs"/);
    expect(canonClassRedeclared(layout), '.page-subnav 骨架被搬回 Layout.vue scoped').toEqual([]);
  });

  it('R4 板块壳不得写页题（双 h2 缺陷防回归）', () => {
    const layout = read('pages/MarketData/Layout.vue');
    const tpl = layout.slice(0, layout.indexOf('<script'));
    expect(/<h2/.test(tpl), 'MarketData 壳页重新出现 h2：页题须留在子页 .page-mast').toBe(false);
    expect(layout).not.toMatch(/\.title-section/);
  });

  it('正典本体在 global.css 且六项齐备（值只此一处）', () => {
    const css = read('theme/global.css');
    const mast = css.match(/\.page-mast\s*\{([^}]*)\}/);
    expect(mast, '.page-mast 正典块被删').toBeTruthy();
    for (const p of CANON_PROPS) {
      expect(mast[1], '.page-mast 缺 ' + p).toMatch(new RegExp(p + '\\s*:'));
    }
    const sub = css.match(/\.page-subnav\s*\{([^}]*)\}/);
    expect(sub, '.page-subnav 正典块被删').toBeTruthy();
    for (const p of ['display', 'align-items', 'padding', 'border-bottom']) {
      expect(sub[1], '.page-subnav 缺 ' + p).toMatch(new RegExp(p + '\\s*:'));
    }
  });

  it('R5 每个路由页要么有 .page-mast，要么在 EXEMPT 里写明理由', () => {
    const missing = [];
    for (const rel of ROUTED_PAGES) {
      if (EXEMPT[rel]) continue;
      if (!/class="page-mast/.test(read(rel))) missing.push(rel);
    }
    expect(missing, '路由页缺报头且未登记豁免：\n' + missing.join('\n')).toEqual([]);
  });

  it('EXEMPT 登记表不得腐烂：每项仍是路由页且理由非空', () => {
    for (const [rel, why] of Object.entries(EXEMPT)) {
      expect(ROUTED_PAGES, '豁免项已不在路由表内，请删除登记：' + rel).toContain(rel);
      expect(why.length, '豁免必须写理由：' + rel).toBeGreaterThan(8);
    }
  });

  it('R6 版心骨架层（页根/.page-container/板块壳 .page-body）不得声明内边距', () => {
    const offenders = [];
    for (const rel of ROUTED_PAGES) {
      const src = read(rel);
      const bad = insetPaddingViolations(src);
      if (bad.length) offenders.push(rel + ' → ' + bad.join(' | '));
    }
    expect(offenders, '路由页版心骨架层自加水平内边距（缩进只此 .app-main 一处）：\n' + offenders.join('\n')).toEqual([]);
  });

  it('R7 页签条不得自带灰底带或重声明骨架（正典＝透明条 + 2px rule + mono 标签）', () => {
    const offenders = [];
    for (const p of files) {
      const bad = subnavStripViolations(fs.readFileSync(p, 'utf8'));
      if (bad.length) offenders.push(relOf(p) + ' → ' + bad.join(' | '));
    }
    expect(offenders, '页签条抢回骨架/自带底色带：\n' + offenders.join('\n')).toEqual([]);

    // 页内内容页签（报告页视图切换）也已上正典——它曾是第三套页签条（灰底带 + 非 mono 标签）
    const rr = read('components/RunReport.vue');
    expect(rr).toMatch(/class="page-subnav tab-nav"/);
    expect(rr).toMatch(/class="subnav-tab tab-btn"/);
    // 标签排印正典只在 global.css 一处
    const css = read('theme/global.css');
    expect(css).toMatch(/\.subnav-tab\s*\{[^}]*font-family:\s*var\(--font-mono\)/);
    expect(css).toMatch(/\.subnav-tab\.active::after/);
  });

  /* ── 自检：造违例必须变红（防守卫失明，先例 focusRing/eyebrow/layoutWidthGuard）── */
  it('自检：方言根抢回 align-items、报头漏挂正典类，必须被抓出', () => {
    const badDialect = '<style scoped>\n.doc-mast {\n  align-items: center;\n  padding: 10px;\n}\n</style>';
    const badClass = '<template><header class="sec-mast"><h2 /></header></template>';
    const goodClass = '<template><header class="page-mast sec-mast"><h2 /></header></template>';
    expect(canonPropViolations(badDialect).map((v) => v.props).flat())
      .toEqual(expect.arrayContaining(['align-items', 'padding']));
    expect(missingCanonClass(badClass)).toEqual(['sec-mast']);
    expect(missingCanonClass(goodClass)).toEqual([]);
    expect(canonClassRedeclared('<style>.page-mast { gap: 4px; }</style>')).toEqual([['gap']]);
  });

  it('自检：页根加 padding、卡片壳加 padding、板块壳 .page-body 加 padding，必须被抓出', () => {
    const badRoot = `<template><div class="foo-page"><div class="page-body"><i /></div></div></template>
      <style scoped>.foo-page { padding: 18px 22px; max-width: 1600px; }</style>`;
    const badShell = `<template><div class="foo-page"><div class="page-container"><i /></div></div></template>
      <style scoped>.foo-page { padding: 0; }\n.page-container { padding: 16px; }</style>`;
    const good = `<template><div class="foo-page"><div class="page-container"><i /></div></div></template>
      <style scoped>.foo-page { max-width: 1600px; margin: 0 auto; }\n.page-container { border: 1px solid; }</style>`;
    expect(insetPaddingViolations(badRoot)).toEqual(['foo-page { padding: 18px 22px }']);
    expect(insetPaddingViolations(badShell)).toEqual(['page-container { padding: 16px }']);
    expect(insetPaddingViolations(good)).toEqual([]);
    // 板块壳（同时挂 .page-subnav 与 .page-body）的滚动层同样在判定域内
    const badSectionBody = `<template><div class="sec-page"><div class="page-subnav" /><div class="page-body"><i /></div></div></template>
      <style scoped>.page-body { padding: var(--sp-3); overflow: auto; }</style>`;
    expect(insetPaddingViolations(badSectionBody)).toEqual(['page-body { padding: var(--sp-3) }']);
  });

  it('自检：概览头版 .fp-mast 不参与 R2 判定（否则豁免形同虚设）', () => {
    const frontPage = `<style scoped>\n.${FRONT_PAGE} {\n  display: grid;\n  gap: 12px;\n}\n</style>`;
    expect(canonPropViolations(frontPage)).toEqual([]);
  });

  it('自检：页签条自带灰底带、或把骨架内边距搬回 scoped，必须被抓出', () => {
    const bad = `<template><nav class="page-subnav tab-nav"><i /></nav></template>
      <style scoped>.tab-nav { padding: 0 22px; background: var(--surface-2); border-bottom: 1px solid var(--hairline); }</style>`;
    expect(subnavStripViolations(bad)).toEqual([
      '.tab-nav { padding: 0 22px; background: var(--surface-2); border-bottom: 1px solid var(--hairline) }'
    ]);
    const good = `<template><nav class="page-subnav tab-nav"><i /></nav></template>
      <style scoped>.tab-btn { cursor: pointer; }</style>`;
    expect(subnavStripViolations(good)).toEqual([]);
  });
});
