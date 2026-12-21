/* 版心宽度守卫（2026-12-19 真机实测抓获的全站缺陷防回归）。
   根因：页面根普遍写 `max-width: var(--page-max); margin: 0 auto`，而其宿主
   .app-main / MarketData .page-body 是纵向 flex——cross 轴上的 auto 外边距会使
   flex item 放弃 align-items: stretch，退化成按 max-content 取宽。后果实测：
   /backtest/history 收起运行时间线（980px 定宽表撤场）整页由 1568px 塌成 576px
   并居中；/reports/job 三次加载在 729 与 1568 之间跳（宽度取决于「当前内容有多宽」）。
   修法＝宿主容器显式撑满子项，封顶权交回页面根自己的 --page-max。
   注意：jsdom 无排版引擎，宽度只能在真浏览器里量——本守卫只钉「修法未被删」，
   行为级验证见 docs/superpowers/plans/2026-12-19-handoff-inventory.md §5 的 Edge 实测流程。 */
import { describe, it, expect } from 'vitest';
import fs from 'fs';
import path from 'path';

const SRC = path.resolve(__dirname, '../../src');
const read = (rel) => fs.readFileSync(path.join(SRC, rel), 'utf8');
const styleBlock = (txt) => (txt.match(/<style[\s\S]*?<\/style>/g) || []).join('\n');
const ruleBody = (css, selector) => {
  const at = css.indexOf(selector + ' {');
  if (at < 0) return null;
  const end = css.indexOf('}', at);
  return end < 0 ? null : css.slice(at, end);
};

describe('版心宽度正典（flex cross 轴 auto 外边距陷阱）', () => {
  it('App .app-main 必须显式撑满直接子项（纵向 flex 里 auto 边距会取消 stretch）', () => {
    const css = styleBlock(read('App.vue'));
    const rule = ruleBody(css, '.app-main > *');
    expect(rule, '.app-main > * 规则被删——整页宽度将退回内容驱动').toBeTruthy();
    expect(rule).toMatch(/width:\s*100%/);
    expect(rule).toMatch(/min-width:\s*0/);
  });

  it('MarketData .page-body 同样撑满内层页根（宽屏第二层同型缺陷）', () => {
    const css = styleBlock(read('pages/MarketData/Layout.vue'));
    expect(css).toMatch(/\.page-body\s*\{[^}]*flex-direction:\s*column/);
    const rule = ruleBody(css, '.page-body > *');
    expect(rule, '.page-body > * 规则被删——2560 视口下内层版心会塌成内容宽').toBeTruthy();
    expect(rule).toMatch(/width:\s*100%/);
  });

  it('版心规则不得改用内容驱动宽度（fit-content/max-content 会让宽度随内容跳）', () => {
    const offenders = [];
    const walk = (dir) => {
      for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
        const p = path.join(dir, e.name);
        if (e.isDirectory()) walk(p);
        else if (/\.vue$/.test(e.name)) {
          const blocks = (read(path.relative(SRC, p)).match(/\.[^{}]*\{[^}]*\}/g) || []);
          blocks.forEach((b) => {
            if (!/max-width:\s*var\(--page-max\)/.test(b)) return;
            if (/width:\s*(fit-content|max-content|min-content)/.test(b)) offenders.push(path.relative(SRC, p));
          });
        }
      }
    };
    walk(SRC);
    expect(offenders, '版心用了内容驱动宽度：' + offenders.join(', ')).toEqual([]);
  });

  /* 全幅例外必须显式登记（2026-12-19 实测：2560 视口下只有这两页页根铺满视口，
     其余一律 --page-max 居中 1600）。这两页是 iframe 工作台——内嵌第三方 UI，
     收窄到 1600 反而把可用宽度让给空白，故有意全幅，不算违反版心正典。
     StrategyEditor 是待删 legacy 编辑页（见 P2 孤儿清理），临挂例外直至删除。
     新增页面若不封顶，此例会失败——逼一次显式判断，而不是让宽度静默漂移。 */
  it('不封顶页根必须落在例外登记表内（防新版心静默全幅）', () => {
    const FULL_BLEED = [
      'pages/ResearchNotebook.vue',
      'pages/VibeResearch.vue',
      'pages/StrategyEditor.vue'
    ];
    const PAGES = path.join(SRC, 'pages');
    const unbounded = [];
    const walk = (dir) => {
      for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
        const p = path.join(dir, e.name);
        if (e.isDirectory()) walk(p);
        else if (/\.vue$/.test(e.name) && !/--page-max/.test(fs.readFileSync(p, 'utf8'))) {
          unbounded.push(path.relative(SRC, p).split(path.sep).join('/'));
        }
      }
    };
    walk(PAGES);
    expect(unbounded.sort(), '未登记的全幅页面根：' + unbounded.join(', ')).toEqual(FULL_BLEED.slice().sort());
  });
});
