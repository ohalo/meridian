import { describe, it, expect } from 'vitest';
import fs from 'fs';
import path from 'path';

// W6 eyebrow 去重守门（2026-12-19）：页头 eyebrow 是标题上方的小字 kicker，最容易被写成
// 「把标题再说一遍」。家规（钉死，不得放宽）：
//   R1 恰好两段，以间隔号「·」分隔，两段去空格后皆非空；
//   R2 第一段是拉丁名（含 ASCII 字母、不含中日韩字）；
//   R3 第二段是中文名（须含中日韩字）；
//   R4 第二段不得与本页 h2.doc-title 的**静态**文本逐字同（{{ }} 动态标题跳过）；
//   R5 eyebrow 文本必须静态：含 mustache 即违例（动态名该进 doc-title，不该进 kicker）。
// 违例来源实例：AgentTasks.vue 原写「Agent · AI 工程」，中文段与本页 h2「AI 工程」逐字同；
// 中途改判稿写「Agent · Research · 研究」，三段且后两段互译，同属把一件事说两遍。

const PAGES = path.resolve(__dirname, '../../src/pages');
const EYEBROW_RE = /<p class="sec-eyebrow"[^>]*>([^<]*)<\/p>/g;
const TITLE_RE = /<h2[^>]*class="doc-title"[^>]*>([^<]*)<\/h2>/g;
const CJK = /[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]/;
const LATIN = /[A-Za-z]/;
const DYNAMIC = /\{\{/;

function walk(dir, out = []) {
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
    const p = path.join(dir, e.name);
    if (e.isDirectory()) walk(p, out);
    else if (/\.vue$/.test(e.name)) out.push(p);
  }
  return out;
}

const trimSeg = (s) => String(s == null ? '' : s).replace(/\s+/g, ' ').trim();
const isDynamic = (s) => DYNAMIC.test(String(s || ''));

// 核心判定：给定 eyebrow 文本与本页静态标题（无则传 ''），返回违规描述数组（空 = 合规）
function checkEyebrow(rawEyebrow, staticTitle) {
  const violations = [];
  const eb = trimSeg(rawEyebrow);
  if (!eb) return ['eyebrow 为空'];
  if (isDynamic(eb)) return ['eyebrow 含 mustache，kicker 必须是静态名：' + eb];
  const segs = eb.split('·').map(trimSeg);
  if (segs.length !== 2) {
    violations.push('须恰好两段（实得 ' + segs.length + ' 段）：' + eb);
    return violations;
  }
  const [latin, cjk] = segs;
  if (!latin || !cjk) violations.push('存在空段：' + eb);
  if (!LATIN.test(latin) || CJK.test(latin)) violations.push('第一段须是拉丁名（实得 "' + latin + '"）');
  if (!CJK.test(cjk)) violations.push('第二段须是中文名（实得 "' + cjk + '"）');
  const title = trimSeg(staticTitle);
  if (title && !isDynamic(title) && cjk === title) {
    violations.push('中文段与本页 h2 逐字同（"' + cjk + '"），等于把标题说两遍');
  }
  return violations;
}

// 只扫「页头」里的 eyebrow。sec-eyebrow 这个类名还被卡内微标签复用（MarketData/Vnpy.vue 的
// 指标名「总行数」「覆盖区间」、图题「Distribution · 数据量分布」），那些不是页头 kicker、
// 也不该套家规（卡内标签本就允许纯中文单词）；判定域 = <header class="...doc-mast...">
// 到其闭合标签之间。下面自检里的 "No data" 只是随手取的占位串，与任何源文件文案无关。
const MAST_RE = /<header[^>]*class="[^"]*\bdoc-mast\b[^"]*"[\s\S]*?<\/header>/g;

function mastBlocks(source) {
  return [...source.matchAll(MAST_RE)].map((m) => m[0]);
}

// 从页头块里抽出 (eyebrow, 静态标题) 对；标题动态时以 '' 参与判定（R4 自动跳过）
function pairsIn(source) {
  const out = [];
  for (const block of mastBlocks(source)) {
    const titles = [...block.matchAll(TITLE_RE)].map((m) => m[1]);
    const staticTitle = titles.find((t) => !isDynamic(t)) || '';
    for (const m of block.matchAll(EYEBROW_RE)) {
      out.push({ eyebrow: m[1], staticTitle, dynamicTitlePresent: titles.some(isDynamic) });
    }
  }
  return out;
}

describe('页头 eyebrow 去重守门', () => {
  it('全库扫描：src/pages 下每个 eyebrow 都符合家规', () => {
    const files = walk(PAGES);
    expect(files.length).toBeGreaterThan(0);
    const violations = [];
    let withEyebrow = 0;
    for (const f of files) {
      const pairs = pairsIn(fs.readFileSync(f, 'utf8'));
      // 有页头却无 eyebrow = 该页漏写 kicker（同样是要防的漂移，但只记数不判红，
      // 因为部分页面刻意用 doc-mast 承载别的结构；漏写数由下面的下限间接兜住）
      if (pairs.length) withEyebrow += 1;
      for (const { eyebrow, staticTitle } of pairs) {
        for (const v of checkEyebrow(eyebrow, staticTitle)) {
          violations.push(path.relative(process.cwd(), f) + ' → ' + v);
        }
      }
    }
    // 覆盖数下限：防止「删掉 eyebrow 来让守门变绿」这种反向修法
    expect(withEyebrow).toBeGreaterThanOrEqual(9);
    expect(violations).toEqual([]);
  });

  it('自检：典型违例必须判红（本守卫存在的目的）', () => {
    // 中文段与本页标题逐字同——W6 要修的确切缺陷
    expect(checkEyebrow('Agent · AI 工程', 'AI 工程')).not.toHaveLength(0);
    // 三段式（改判稿的形态）
    expect(checkEyebrow('Agent · Research · 研究', 'AI 工程')).not.toHaveLength(0);
    // 单段、空段
    expect(checkEyebrow('Agent', 'AI 工程')).not.toHaveLength(0);
    expect(checkEyebrow('Agent · ', 'AI 工程')).not.toHaveLength(0);
    expect(checkEyebrow('', 'AI 工程')).not.toHaveLength(0);
    // 两段顺序写反（中文在前）
    expect(checkEyebrow('研究 · Research', 'AI 工程')).not.toHaveLength(0);
    // 全中文两段（丢了拉丁名）
    expect(checkEyebrow('研究 · 工作台', 'AI 工程')).not.toHaveLength(0);
    // 动态 eyebrow
    expect(checkEyebrow('Agent · {{ sectionLabel }}', 'AI 工程')).not.toHaveLength(0);
  });

  it('自检：合规形态必须放行（防止守卫变成永红）', () => {
    // 家规标准形态
    expect(checkEyebrow('Research · 研究', 'AI 工程')).toHaveLength(0);
    expect(checkEyebrow('Report · 回测报告', '')).toHaveLength(0);
    expect(checkEyebrow('Batch Strategy · 运行史', '贵州茅台双均线')).toHaveLength(0);
    // 多一个空格仍合规（判定按去空白后比较）
    expect(checkEyebrow('Research  ·  研究', 'AI 工程')).toHaveLength(0);
    // 动态标题跳过 R4（无法静态比对，但家规其余条款仍生效）
    expect(checkEyebrow('Research · 研究', '')).toHaveLength(0);
    expect(checkEyebrow('Paper · 模拟实盘账户', '')).toHaveLength(0);
  });

  it('自检：判定域只含页头——卡内同名 class 不参与，页头内一律参与', () => {
    // 卡内微标签复用 sec-eyebrow，不得被当成页头 kicker 判红
    const cardOnly = '<div class="chart-side"><p class="sec-eyebrow">No data</p>'
      + '<p class="sec-eyebrow">总行数</p></div>';
    expect(pairsIn(cardOnly)).toHaveLength(0);
    // 但写进 doc-mast 里的必须被抓到（防止换层结构绕开守门）
    const mast = '<header class="doc-mast"><p class="sec-eyebrow">No data</p></header>';
    expect(pairsIn(mast)).toHaveLength(1);
    expect(checkEyebrow(pairsIn(mast)[0].eyebrow, '')).not.toHaveLength(0);
  });

  it('自检：pairsIn 真能抽出真实页头的 eyebrow 与标题', () => {
    const src = '<header class="doc-mast"><p class="sec-eyebrow">Research · 研究</p>\n'
      + '<h2 class="doc-title">AI 工程</h2></header>';
    expect(pairsIn(src)).toEqual([{ eyebrow: 'Research · 研究', staticTitle: 'AI 工程', dynamicTitlePresent: false }]);
    // 标题为 mustache 时不得被当作静态标题拿去比对
    const dyn = '<header class="doc-mast"><p class="sec-eyebrow">Paper · 模拟实盘账户</p><h2 class="doc-title">{{ account.name }}</h2></header>';
    expect(pairsIn(dyn)).toEqual([{ eyebrow: 'Paper · 模拟实盘账户', staticTitle: '', dynamicTitlePresent: true }]);
  });
});
