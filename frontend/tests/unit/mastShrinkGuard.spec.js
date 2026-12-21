/* 报头两段收缩纪律守卫（承 layoutWidthGuard.spec.js 同型：jsdom 无排版引擎，
   本守卫只钉「修法未被删/未被覆盖」，像素级复测见本文件末尾的实测记录）。
   根因（用户实报 /#/batch/strategies/:id「这个样式跟其他页面不一样，看着很怪异」）：
   .page-mast 是横向 flex，左段身份块（eyebrow + 页题 + mono 规格行）按 max-content
   索取宽度，右段动作区没有 flex-shrink:0——实测主钮被挤到 65px 宽、折成两行（65x52），
   报头随之比全站高一档（144px vs 别页 102px）。
   同页另一处同源缺陷：返回眉 .doc-back 没写内边距，整行贴在卡片边框上，
   比报头每一行都偏左 16px（版心缩进正典只说了页根/卡片壳/滚动层，漏了报头之上的这一行）。
   家规（钉死，不得放宽）：
     S1 两条收缩纪律只能在 theme/global.css（左段 min-width:0 / 右段 flex-shrink:0）；
     S2 各页 scoped 的动作区规则不得声明非零 flex-shrink（覆盖正典＝把门重新打开）；
     S3 用 .doc-back 的页，其 scoped 必须给 .doc-back 水平内边距（值＝报头左内边距 var(--sp-3)），
        返回眉是报头的第一行，内缩必须与下面每一行同值。 */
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

/* S2：动作区规则里出现非零 flex-shrink → 违例 */
function shrinkOverrides(css) {
  const out = [];
  for (const cls of ['sec-actions', 'mast-actions']) {
    const re = new RegExp('\\.' + cls + '\\s*\\{([^}]*)\\}', 'g');
    for (const m of css.matchAll(re)) {
      for (const decl of m[1].split(';')) {
        const kv = decl.trim().match(/^flex-shrink\s*:\s*(.+)$/);
        if (kv && kv[1].trim() !== '0') out.push('.' + cls + ' { ' + kv[0] + ' }');
      }
    }
  }
  return out;
}

/* S3：模板里有 .doc-back 但 scoped 没给它水平内边距 → 违例 */
function backLinkViolations(source) {
  const css = styleBlock(source);
  if (!/class="[^"]*\bdoc-back\b/.test(source)) return [];
  const rule = css.match(/\.doc-back\s*\{([^}]*)\}/);
  if (!rule) return ['.doc-back 规则缺失（返回眉无内缩＝贴卡边框）'];
  const hasInset = /padding(?:-left)?\s*:[^;]*var\(--sp-3\)/.test(rule[1]);
  return hasInset ? [] : ['.doc-back 缺水平内边距（须 var(--sp-3)，与 .page-mast 左内边距同值）'];
}

describe('报头两段收缩纪律（左段可收缩 / 右段不收缩 / 返回眉内缩）', () => {
  const files = walk(SRC);

  it('S1 正典两条在 global.css（缺失即整站报头重新开挤）', () => {
    const css = read('theme/global.css');
    const idRule = css.match(/\.page-mast\s*>\s*:first-child\s*\{([^}]*)\}/);
    expect(idRule, '.page-mast > :first-child 收缩规则被删').toBeTruthy();
    expect(idRule[1]).toMatch(/min-width\s*:\s*0/);

    const actionsRule = css.match(/\.page-mast\s*>\s*\.sec-actions\s*,\s*\.page-mast\s*>\s*\.mast-actions\s*\{([^}]*)\}/);
    expect(actionsRule, '报头动作区 flex-shrink:0 正典被删').toBeTruthy();
    expect(actionsRule[1]).toMatch(/flex-shrink\s*:\s*0/);
  });

  it('S2 各页不得用非零 flex-shrink 覆盖正典', () => {
    const offenders = [];
    for (const p of files) {
      const bad = shrinkOverrides(styleBlock(fs.readFileSync(p, 'utf8')));
      if (bad.length) offenders.push(relOf(p) + ' → ' + bad.join(' | '));
    }
    expect(offenders, '动作区抢回收缩权：\n' + offenders.join('\n')).toEqual([]);
  });

  it('S3 返回眉 .doc-back 必须内缩到与报头每一行同值', () => {
    const users = files.filter((p) => /class="[^"]*\bdoc-back\b/.test(fs.readFileSync(p, 'utf8')));
    expect(users.length, '.doc-back 使用者为空——守卫失明前先确认类名仍在用').toBeGreaterThan(0);
    const offenders = [];
    for (const p of users) {
      const bad = backLinkViolations(fs.readFileSync(p, 'utf8'));
      if (bad.length) offenders.push(relOf(p) + ' → ' + bad.join(' | '));
    }
    expect(offenders, '返回眉未对齐版心：\n' + offenders.join('\n')).toEqual([]);
  });

  it('自检：造违例必须变红（非零 flex-shrink / 返回眉无内缩）', () => {
    expect(shrinkOverrides('.sec-actions { display: flex; flex-shrink: 2 }')).toEqual([
      '.sec-actions { flex-shrink: 2 }'
    ]);
    expect(shrinkOverrides('.mast-actions { flex-shrink: 0; gap: 8px }')).toEqual([]);
    expect(backLinkViolations('<template><a class="doc-back">x</a></template><style scoped>.doc-back { color: red }</style>'))
      .toEqual(['.doc-back 缺水平内边距（须 var(--sp-3)，与 .page-mast 左内边距同值）']);
    expect(backLinkViolations('<template><a class="doc-back">x</a></template><style scoped>.doc-back { padding: var(--sp-2) var(--sp-3) 0 }</style>'))
      .toEqual([]);
  });
});

/* 像素级实测记录（chrome headless 1440x950 与 1000x800，day/night 双主题，2026-12-21）：
   /#/batch/strategies/b7ca…69a9
     改前：.sec-actions .btn 65x52（折两行）/ .page-mast 高 144 / .doc-back 文本 x=17（其余行 x=33）
     改后：.sec-actions .btn 74x33（单行）/ .page-mast 高 124 / .doc-back 文本 x=33
   同批复测 /strategies /reports /paper /backtest/history /vibe /agent /market-data 6 页
   /batch：报头高与钮尺寸（含 1180、1000 两档窄屏）与改前逐字相同——正典两条对既有页零位移。 */
