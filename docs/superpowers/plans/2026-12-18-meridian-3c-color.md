# Meridian 计划 3C：色彩系统 v2（学术蓝金 + 红涨绿跌）实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在纯灰度令牌体系（计划 3 已收口）之上叠加设计语言 v2——学术蓝强调 + 铜金点缀 + 红涨绿跌 + 功能色全开（spec §12），令牌唯一来源纪律不变。

**Architecture:** 所有新色进 tokens.css 双主题支（对比度全实测），新增 `tokenContrast.spec.js` 把 WCAG 断言钉成回归门禁；chartTheme.js 工厂扩展彩色键并改系列/K 线语法；全站语义回灌按「强调黑→accent、功能位→up/down/danger/warn/gold」映射表逐文件点名（3C-3，待盘点回灌后补全）。

**Tech Stack:** Vue 3 Options API、CSS 自定义属性、ECharts 5 + Chart.js 4、vitest。

---

## 定稿色板（python 实算，全部过 WCAG AA；day 对 surface #FBFBF9 / surface-2 #F3F3F0，night 对 #0E0E0E / #161615）

| 令牌 | day | day 对比 | night | night 对比 |
|---|---|---|---|---|
| `--accent` | `#1D4F91` | 7.86 / 7.32 | `#85A9DE` | 8.02 / 7.53 |
| `--accent-hover` | `#163D70` | 白字 10.85 | `#A9C4E8` | 深字 10.8 |
| `--accent-soft`（选中底） | `#E7EEF7` | ink 16.16 / accent 字 6.97 | `#1C2A3F` | ink 12.33 / accent 字 6.01 |
| `--on-accent`（accent 底反白字） | `#FFFFFF` | 8.14 | `#0E0E0E` | 8.02 |
| `--gold` | `#8A6524` | 5.11 / 4.76 | `#D5B168` | 9.48 / 8.9 |
| `--up`（涨红） | `#B93A2B` | 5.47 / 5.1 | `#EF7B6B` | 7.09 / 6.65 |
| `--down`（跌绿） | `#1E7B4C` | 5.08 / 4.73 | `#4FB57F` | 7.58 / 7.11 |
| `--danger` | ≡ `--up` 同源（§12.4 记档） | — | ≡ `--up` | — |
| `--danger-hover`（危险钮 hover） | `#A03426` | 白字 6.97 | `#F3907F` | 深字 8.37 |
| `--warn`（琥珀） | `#8A5D00` | 5.56 / 5.18 | `#E3B341` | 9.92 / 9.3 |
| `--series-1..4` | `#1D4F91` `#9A742E` `#1F6F6B` `#55606E` | 7.86/4.13/5.72/6.17（≥3） | `#85A9DE` `#D5B168` `#5FB8B0` `#9AA7B4` | 8.02/9.48/8.25/7.87 |

**语义纪律（spec §12.4，全计划通用）**：成功徽章不上绿（绿专职跌，维持 400 ink-2+✓）；运行=accent；失败=danger+✕；等待=ink-3；图表系列避红绿；gold 只做文字/细线点缀，**不做徽章底**（ink 字于 gold 底仅 3.57，实测否决）。

## 文件结构

- Modify `frontend/src/theme/tokens.css`——新增上表 13 令牌 ×2 主题支
- Modify `frontend/src/theme/global.css`——`.up/.down` 换语义色、`::selection`→accent、`:focus-visible` 焦点环 `--canvas`→`--accent`（`--canvas` 令牌名保留，仍作 canvas 反白台用）
- Create `frontend/tests/unit/tokenContrast.spec.js`——解析 tokens.css 的 WCAG 回归门禁
- Modify `frontend/src/theme/chartTheme.js` + `frontend/tests/unit/chartTheme.spec.js`——工厂彩色化
- 3C-3 全站回灌文件清单——**待「v2 语义映射盘点」回灌后逐文件点名**（盘点回来前本计划不得执行 3C-3）

---

### Task 3C-1: tokens.css v2 令牌 + global 语法层 + 对比度回归门禁（TDD）

**Files:**
- Modify: `frontend/src/theme/tokens.css`
- Modify: `frontend/src/theme/global.css:53-75`
- Modify: `frontend/tests/unit/tokenGuard.spec.js`（LEGACY_NAMES 解禁四名，见 Step 3.5）
- Test: `frontend/tests/unit/tokenContrast.spec.js`（新建）

- [ ] **Step 1: 写失败测试 tokenContrast.spec.js**

```js
import { describe, it, expect } from 'vitest';
import { readFileSync } from 'fs';
import path from 'path';

// 解析 tokens.css：抽 day 支（:root,html[data-theme='day']）与 night 支
const css = readFileSync(path.resolve(__dirname, '../../src/theme/tokens.css'), 'utf8');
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

const TEXT_PAIRS = [ // [前景, 背景组, 说明] —— 文本级 ≥4.5
  ['accent', 'surface'], ['accent', 'surface-2'], ['gold', 'surface'], ['gold', 'surface-2'],
  ['up', 'surface'], ['up', 'surface-2'], ['down', 'surface'], ['down', 'surface-2'],
  ['warn', 'surface'], ['warn', 'surface-2'], ['danger', 'surface'], ['danger', 'surface-2'],
  ['ink', 'accent-soft'], ['accent', 'accent-soft'], ['on-accent', 'accent'], ['on-accent', 'accent-hover'],
  ['on-accent', 'danger'], ['on-accent', 'danger-hover'],
];
const GRAPH_PAIRS = ['series-1', 'series-2', 'series-3', 'series-4']; // 图形级 ≥3 对 surface

describe('tokens.css v2 对比度门禁（spec §12）', () => {
  [['day', DAY], ['night', NIGHT]].forEach(([name, T]) => {
    it(`${name}：文本级组合全部 ≥4.5`, () => {
      TEXT_PAIRS.forEach(([fg, bg]) => {
        expect(cr(T[fg], T[bg]), `${name} ${fg}/${bg}`).toBeGreaterThanOrEqual(4.5);
      });
    });
    it(`${name}：图表系列对 surface ≥3`, () => {
      GRAPH_PAIRS.forEach((k) => {
        expect(cr(T[k], T.surface), `${name} ${k}/surface`).toBeGreaterThanOrEqual(3);
      });
    });
  });
  it('danger 与 up 同源（§12.4）', () => {
    expect(DAY.danger).toBe(DAY.up);
    expect(NIGHT.danger).toBe(NIGHT.up);
  });
});
```

- [ ] **Step 2: 跑测试确认红**

Run: `cd frontend && npx vitest run tests/unit/tokenContrast.spec.js`
Expected: FAIL（tokens.css 尚无 v2 键，`T[fg]` 为 undefined → lum NaN）

- [ ] **Step 3: tokens.css 增补（day 支 `--overlay` 行前插，night 支同构）**

day 支（`html[data-theme='day']` 与 `:root` 合支内）：

```css
  /* —— v2 色彩系统（spec §12，对比度注释为 day 支对 surface 实算） —— */
  --accent: #1D4F91;        /* 7.86 链接/选中/主按钮/页签 active/图表主线 */
  --accent-hover: #163D70;  /* 主按钮 hover；on-accent 白字 10.85 */
  --accent-soft: #E7EEF7;   /* 选中行/选中项底色；ink 字 16.16、accent 字 6.97 */
  --on-accent: #FFFFFF;     /* accent/accent-hover 底上的反白字 8.14 */
  --gold: #8A6524;          /* 5.11 关键数字/细点缀；禁作徽章底（ink 字 3.57） */
  --up: #B93A2B;            /* 5.47 涨（A 股红） */
  --down: #1E7B4C;          /* 5.08 跌（A 股绿） */
  --danger: #B93A2B;        /* 失败/危险，与 --up 同源（§12.4 记档取舍） */
  --danger-hover: #A03426;  /* 危险钮 hover（比 danger 深），白字 6.97 */
  --warn: #8A5D00;          /* 5.56 警示琥珀（表面-2 上 5.18） */
  --series-1: #1D4F91; --series-2: #9A742E; --series-3: #1F6F6B; --series-4: #55606E;
```

night 支：

```css
  --accent: #85A9DE;        /* 8.02 */
  --accent-hover: #A9C4E8;  /* hover 提亮，on-accent 深字 10.8 */
  --accent-soft: #1C2A3F;   /* ink 字 12.33、accent 字 6.01 */
  --on-accent: #0E0E0E;     /* 8.02 */
  --gold: #D5B168;          /* 9.48 */
  --up: #EF7B6B;            /* 7.09 */
  --down: #4FB57F;          /* 7.58 */
  --danger: #EF7B6B;
  --danger-hover: #F3907F;  /* 危险钮 hover（比 danger 亮，夜规则同 accent-hover），深字 8.37 */
  --warn: #E3B341;          /* 9.92 */
  --series-1: #85A9DE; --series-2: #D5B168; --series-3: #5FB8B0; --series-4: #9AA7B4;
```

- [ ] **Step 3.5: tokenGuard LEGACY_NAMES 解禁（必须与本任务同 commit，否则守卫与色板对打）**

v2 令牌 `--accent / --accent-hover / --accent-soft / --danger` 与旧色板撞名——LEGACY_NAMES 是「禁现」黑名单，须把这四名解禁并记档（v2 值全部重新定稿实测，非旧值回潮）：

```js
// 勘误（计划 3C / spec §12）：--accent/--accent-hover/--accent-soft/--danger 作为 v2 令牌合法复活
// （值全部为 §12 重新实测色板，非桥旧值）；其余旧名（--bg/--text-*/--border*/--accent-softer/
// --success*/--warning*/--danger-soft/--shadow-*/--radius-*/--transition-*）维持永久禁现。
```

从 `LEGACY_NAMES` 数组删除这四个字符串，并在数组上方贴上注释。注意 v2 刻意用 `--warn`（非旧 `--warning`）、`--gold`、`--up/--down`、`--on-accent`、`--series-*` 等全新名，与黑名单零冲突。

- [ ] **Step 4: global.css 语法层换色（L53-75 区）**

```css
/* 涨跌语义 v2（spec §12.2：红涨绿跌；▲▼ 仍由模板文本负责，色+符号双通道） */
.up { font-weight: 700; color: var(--up); }
.down { color: var(--down); }
.flat { color: var(--ink-3); }

::selection { background: var(--accent); color: var(--on-accent); }

:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
```

注：`--canvas` 令牌**保留**（画布反白台等非焦点环语义），仅焦点环换 accent——用户钉的是令牌名，accent 属强调语义（§12.3）。

- [ ] **Step 5: 全量测试绿**

Run: `npx vitest run`　Expected: 172 passed / 21 files（原基线 +tokenContrast；以任务 10 落地后的实际基线为准，只增不减）

- [ ] **Step 6: Commit**

`feat(theme): v2 色板入 tokens——蓝金/红绿/琥珀/系列四色 + WCAG 回归门禁 + .up/.down/selection/焦点环换色`

---

### Task 3C-2: chartTheme 工厂 v2（系列彩色化 + K 线红绿 + 饼图系列色）

**Files:**
- Modify: `frontend/src/theme/chartTheme.js`
- Modify: `frontend/tests/unit/chartTheme.spec.js`
- Modify（消费点机械替换）: `frontend/src/pages/MarketData/Overview.vue`、`frontend/src/pages/MarketData/Vnpy.vue`（grayRamp→seriesCycle）、各图表页 `areaFill(t.ink` → `areaFill(t.s1`、KlineTab 买卖三角换 up/down（行号以盘点回灌为准，改动模式如下文）

- [ ] **Step 1: 改 chartTheme.spec.js（红）**——①②键表扩 11 键；③改系列断言；④改 K 线断言；⑤grayRamp 用例删除；新增 seriesCycle 用例：

```js
  it('① 注入 () => \'\' 时全量回退 FALLBACK 十五键', () => {
    const t = readChartTokens(() => '');
    expect(t).toEqual({
      surface: '#FBFBF9', surface2: '#F3F3F0', ink: '#111111', ink2: '#555550',
      ink3: '#6E6E68', hairline: '#E3E3E0', rule: '#111111',
      accent: '#1D4F91', gold: '#8A6524', up: '#B93A2B', down: '#1E7B4C',
      s1: '#1D4F91', s2: '#9A742E', s3: '#1F6F6B', s4: '#55606E',
    });
  });
  it('③ 系列四色循环：s1 实粗 / s2 虚 / s3 点 / s4 细（避红绿防混涨跌）', () => {
    const t = readChartTokens(() => '');
    expect(seriesLine(t, 0)).toEqual({ color: t.s1, type: 'solid', width: 2 });
    expect(seriesLine(t, 1)).toEqual({ color: t.s2, type: 'dashed', width: 1.5 });
    expect(seriesLine(t, 2)).toEqual({ color: t.s3, type: 'dotted', width: 1.5 });
    expect(seriesLine(t, 3)).toEqual({ color: t.s4, type: 'solid', width: 1 });
    expect(seriesLine(t, 4)).toEqual(seriesLine(t, 0));
  });
  it('④ K 线 v2：涨空心（surface 底·涨红描边）/ 跌实心（跌绿体）', () => {
    const t = readChartTokens(() => '');
    expect(candleStyle(t)).toEqual({
      color: t.surface, borderColor: t.up, color0: t.down, borderColor0: t.down,
    });
  });
  it('⑧ seriesCycle 四色循环（饼图/多切片画布）', () => {
    const t = readChartTokens(() => '');
    expect([0, 1, 2, 3, 4].map((i) => seriesCycle(t, i)))
      .toEqual([t.s1, t.s2, t.s3, t.s4, t.s1]);
  });
```

（②注入映射表用例同步补 8 个 v2 键；⑥⑦不动。⑤删除——grayRamp 随本任务退役，两饼图改 seriesCycle 后无消费方。）

Run: `npx vitest run tests/unit/chartTheme.spec.js`　Expected: FAIL

- [ ] **Step 2: chartTheme.js 实现**——FALLBACK/NAMES 各扩 8 键（值/映射见 Step 1 与 tokens.css）；`seriesLine` 与 `candleStyle` 按 Step 1 断言重写；删除 `grayRamp` 及其注释；新增：

```js
// v2 系列色循环（spec §12.4：蓝/铜金/深青/板岩，避红绿防与涨跌混淆）
export function seriesCycle(t, index) {
  return [t.s1, t.s2, t.s3, t.s4][index % 4];
}
```

`axisTokens`/`tooltipTokens`/`legendTokens`/`applyChartJsDefaults` **不动**（轴/网格/tooltip 反白台属结构灰阶非强调色，勘误批九结论沿用）。

- [ ] **Step 3: 消费点回灌（模式固定，逐文件实读定位）**

1. Overview.vue / Vnpy.vue `drawPieChart`：`grayRamp(t, n)` → `Array.from({ length: n }, (_, i) => seriesCycle(t, i))`；import 同步。
2. 全仓 grep `areaFill(t.ink` 与 `areaFill(t\.ink` → 首参改 `t.s1`（面积填充跟随主线色）。
3. KlineTab 买卖三角：买=实心 `t.up`（▼ 语义=进场看涨，红），卖=空心 `t.down` 描边（▲ 出场看跌，绿）；边距/朝向沿用勘误批九之二结论不变。
4. RunReport Brinson 并列柱 `[t.ink, t.ink2, t.ink3]` → `[t.s1, t.s2, t.s3]`（归因分量非涨跌语义，用系列色）。
5. 其余 ECharts 页逐行按 3C-3 盘点 B5 表执行：PositionsTab 堆叠调色板 `[t.s1,t.s2,t.s3,t.s4]`；StudioTab 热力 visualMap `inRange:[areaFill(t.accent,0.08), t.accent]`（单向蓝标尺，**禁红绿 diverging**——正相关≠涨），并补 `visualMap.textStyle:{color:t.ink2}` 与 `splitArea.areaStyle:{color:[t.surface,t.surface2]}` 令牌覆盖（T10 偏差 2 裁决：库默认色不留）；ValidationTab 分位带 `areaFill(t.s1,.12)`+stroke `t.s1`、实际值 diamond `t.s1`；RunReport 日收益柱 正=`t.up` 实心/负=空心 `t.surface` 底 `t.down` 描边；RunReport/AttributionTab 回撤线+面积=`t.down`（回撤=下跌语义，A 股绿，裁决#10）；BacktestHistory/PaperAccountDetail 主曲线与面积=`t.s1`/`areaFill(t.s1,…)`；AttributionTab beta=t.s1；KlineTab MA5/20/60=seriesLine(t,0/1/2) 随工厂自动上色。
6. **模板过时图注（打磨⑨移交）**：grep 六报告文件 template 中色词（橙|绿|蓝|红|黄）图注，按 v2 实色改写（如 KlineTab:9 图注现为「▼买 ▲卖」无色词则不动；「橙色面积/绿线」类残注改为「蓝色面积/绿线（回撤）」等实况描述）。仅改注释/图注文本，逻辑零触碰。

- [ ] **Step 4: 全量绿 + Commit**

`feat(charts): 图表工厂 v2——系列四色/K 线红绿空心实心/饼图系列色/买卖三角上色`

---

### Task 3C-3: 全站语义回灌（六批，逐文件点名）

**前置**：3C-1/3C-2 已落地。**行号 = 2026-12-18 语义盘点实读，执行时以选择器实读定位为准（允许漂移）；仅改 `<style>` 块，模板/脚本零触碰（图注例外已列 3C-2 Step 3.6）。**

#### 3C-3.0 歧义裁决表（协调者拍板，全批通用；编号=盘点歧义清单）

| # | 争点 | 裁决 |
|---|---|---|
| 1 | btn-danger 归属 | **danger 红底**（on-accent 字，hover `--danger-hover`）；`.btn-danger-text` 文字=danger，hover 填充 danger。primary=accent 不变 |
| 2 | cp-mask `color-mix(ink 24%)` | 改 `var(--overlay)`（令牌纪律） |
| 3 | 浮层边框双语法 | 颜色统一 `--rule`（宽度各留现值：cp-panel rule-w、completion-popup 1px） |
| 4 | 报头粗线 | 留 `--rule`（结构线，编辑部身份线） |
| 5 | fig-title 竖条 ×7 + AgentTasks stage-conclusion | → `--accent`（章节强调） |
| 6 | StrategiesIndex `.new-row` 左边线 | → `--accent`（新建进行态） |
| 7 | PythonCodeEditor 语法色 | keyword=`--accent`（700 保留）、string=`--gold`；builtin/number 留灰（判例：低频角色不夺版面） |
| 8 | BacktestParamModal `.warning-box` 穿失败衣 | color/border→`--warn`，`::before '✕ '`→`'⚠ '` |
| 9/16 | `.stat-value.ok` ink 700 | **维持**（成功无专职彩色=记档；✓ 符号与字重承载） |
| 10 | 面积填充 | 净值/资产线 `areaFill(t.s1,…)`；分位带 `areaFill(t.s1,.12)`；**回撤线+面积=`t.down`**（下跌语义，A 股绿） |
| 11 | 相关热力 | 单向蓝标尺 `[areaFill(t.accent,0.08), t.accent]`，禁红绿 |
| 12 | 饼图 | seriesCycle（3C-2 已落） |
| 13 | K 线印刷传统 | **废止**，改红涨绿跌空心实心（spec §12.2，3C-2 已落，注释同步改写） |
| 14 | PositionsTab 堆叠 | 调色板 `[t.s1,t.s2,t.s3,t.s4]`（seriesCycle 序） |
| 15 | KPI 判例「数据层不带色」 | 重解读：禁的是 API color 字段，不禁 CSS——`.kpi-value` 等 CSS 上色 `--gold`，模板死绑定不碰 |
| 17 | 买卖徽章/三角 | **买=--up 红 / 卖=--down 绿**（A 股买红卖绿，与 K 线三角同源）：RunReport `.side-tag.buy/.sell`、PaperTrading/PaperAccountDetail `.side-badge.buy/.sell`、KlineTab 三角（3C-2 已落） |
| 18 | tooltip 底 | 留 ink 反白台（三处同构判例） |
| 19 | 进度条双语法 | 统一 `--accent` 填充：TaskProgress `.progress-bar-fill`、StrategyBatch `.progress-fill`、OverviewHome `.ov-progress-fill` |
| 20 | 桥双定义 | 任务 10 先删桥（执行顺序钉死：3C 晚于 T10） |
| 21 | `.eyebrow`/`.fig-eyebrow`/`.brand` | 留灰阶（排版角色非交互强调） |
| 22 | StrategyEditor `.id-chip` | 留 ink 底（非按钮身份芯片） |
| B6 | `--canvas` 焦点环 | 不拆令牌：`:focus-visible` 已在 3C-1 直引 `--accent`；`--canvas` 保留专职代码块底 |

**等待族定夺**：pending/queued/waiting/needs_review→needs_review 用 `--warn`，其余（cancelled/skipped/paused/no_trade/queued 计时态）留 `ink-3`——「等待≠警示」，纯排队保持中性灰。成功族全部留 400 ink-2（§12.4 禁绿）。

#### 3C-3 通用执行协议（每批执行）

1. 逐条实读 文件:行 确认选择器与声明现状；失配（漂移/已变）记偏差报告，不猜。
2. 按下列映射改 `<style>`：`A1-A6→accent 族`、`B1→up/down`、`B2✕ 族→danger`、`B2 running→accent`、`B2 等待→warn/ink-3 按上表`、`B3 KPI→gold`、`B5 图表→3C-2/裁决`。
3. 批末自查 grep：`grep -n 'var(--ink)' <批内文件> | grep -iE 'hover|active|focus|selected|current|link|btn|badge|running'` 应仅剩正文类命中；色零 grep CLEAN；`npx vitest run` 全绿；lint 零。
4. Commit：`feat(color-v2): <批次名>——accent/danger/up/down/warn/gold 语义回灌`。

#### 批 α 骨架（MastHead/CommandPalette/CompletionPopup/ResizableSidePanel/OverviewHome）

- MastHead：:116/:141 hover color→accent；:117 `.is-current`、:142 `.is-active` color→accent（700 留）；:150 `.mast-link.is-active::after` background→accent；:164 `.tool-chip:hover` color→accent（border ink-3 留）；:96 报头线留 rule。
- CommandPalette：:211 `.cp-item.is-selected` inset 侧条→accent（底 surface-2 留，:210）；:164 mask→`var(--overlay)`；:176 框→`--rule`。
- CompletionPopup：:173 `.completion-item.is-selected` 底 surface-2→**accent-soft**；:150 框色→`--rule`（1px 留）。
- ResizableSidePanel：:172 `.splitter:hover::after` background→accent。
- OverviewHome：:334 `.ov-row-link`→accent；:315 `.ov-block-link:hover`→accent；:341 `.ov-progress-fill`→accent；:304 `.ov-kpi-value`→gold；B1 sign 类随 global。

#### 批 β 策略板块（StrategiesIndex/StrategyEditor/StrategyBatch/StrategyBatchDetail/BacktestStrategyEditor/AddPaperModal/PythonCodeEditor/AgentTasks）

- StrategiesIndex：:785 链接、:1120 `.meta.selected`、:1195 checkbox accent-color、:1216 选中行底→accent-soft、:1110/:1437 focus→accent、:1336 primary→accent、:1348 danger→danger、:1283 needs_review→warn、:1287 unsupported 及 :1140/:1149/:1227/:1232/:1400/:1411 ✕ 族→danger、:1442 new-row 线→accent、:1341/:1353 hover→accent-hover/danger-hover。
- StrategyEditor：:860 primary、:884 danger、:1009 focus、:1039/:1050 toast.error ✕ 族。
- StrategyBatch：:785 名称链接、:731 tab active、:753 focus、:882 primary、:886 danger、:840 ret-pos/neg→up/down、:808 success 留、:809/:831/:854/:861/:865-66 ✕→danger、:812/:833 needs_review→warn、:689 ok 留 ink、:691 warn→`--warn`、:711 progress-fill→accent。
- StrategyBatchDetail：:390 back-link、:590 primary、:554-556 ret/drawdown→up/down/down、:523/:545/:563/:570/:574 ✕→danger、:525 needs_review→warn、:547 running→accent。
- BacktestStrategyEditor：:909 primary、:934 danger、:876 focus、:1045 row-active 底→accent-soft、:1050 字 accent、:1091 success-toast.error ✕→danger；:1073 success-toast 本体留。
- AddPaperModal：:361 primary、:330 focus、:335/:343 inline-error ✕→danger；**:217 裸 `calc(100vh - 80px)` → `calc(100vh - var(--modal-inset-y))`**（T10 偏差 1 裁决跟进；PaperTrading:897 按 plan3 L166 保留裸值，不动）。
- PythonCodeEditor：:409 focus-within→accent；语法色 keyword→accent、string→gold（:491-507 区）。
- AgentTasks：:543 primary、:554 danger-mini→danger、:501/:725 focus、:683 stage outline→accent、:675 current stage-dot→accent、:536/:581/:728/:731/:508 ✕→danger、:535 completed 留、:534/:712 running→accent、:688 竖条→accent。

#### 批 γ 回测板块（BacktestHistory/BacktestParamModal/TaskProgress/ReportLibrary/UnifiedReport + report/ 组件文字徽章层）

- BacktestHistory：:1978 btn-danger→danger、:1805 focus、:1988 secondary hover→accent、:1925 running→accent、:1934/:2234 ✕→danger、:1929 finished 留 ink-2、:1942 cancelled/queued 留 ink-3、:2070 detail-nav active border/字→accent（底 accent-soft）、:2116 summary-value 留。
- BacktestParamModal：:296 primary、:249 focus、:257-262 warning-box→warn+⚠（裁决#8）。
- TaskProgress：:259 btn-danger→danger、:178 running→accent、:190 ✕→danger、:184 success 留、:172/:198 pending/cancelled 留 ink-3、:227 progress-fill→accent。
- ReportLibrary：:367 tab active→accent（600→700 已批打磨处理，勿重复）、:384 focus、:446 ret→up/down、:439/:465/:472 ✕→danger、:438 留、:441 running→accent。
- UnifiedReport：:125 back-link→accent、:133/:143 ✕→danger、:132 留、:135 running→accent。
- report/ 组件文字层：PerfTab :165 pos/neg-cell→up/down（.matrix td.pos-cell 特异性已打磨）、:141 竖条→accent、:172 win-value→gold；AttributionTab :328 stat pos/neg→up/down、:308 竖条→accent；ValidationTab :336 ledger pos/neg→up/down、:300 竖条→accent、:324 metric-val→gold；StudioTab :317 neg-cell-text→down、:297 竖条→accent；PositionsTab :277 竖条→accent、:307 sym-link hover→accent（静态 dashed ink-3 留）；RunReport :582 hero-link→accent、:604 tab hover、:605 tab active→accent、:624 竖条→accent、:619 kpi-value→gold、:675 metric-val→gold、:661-662 side-tag buy→up/sell→down、:664 sym-link hover→accent；VibeAnalysisModal 层入批 ζ。

#### 批 δ 模拟实盘（PaperTrading/PaperAccountDetail）

- PaperTrading：:738 link→accent、:847 primary、:869 danger-text→danger、:996 focus、:817 sortable hover→accent、:799 ret→up/down、:1064-1072 side-badge buy→up/sell→down、:668/:676/:690/:694/:1034/:1038 ✕→danger、:764/:796 running→accent、:769/:795 paused/skipped 留 ink-3、:793 success 底留。
- PaperAccountDetail：:644/:887 链接→accent、:926 primary、:931 focus、:802 ret→up/down、:791-799 side-badge→up/down、:874 run-dot success 留、:877 running→accent、:821/:828/:841/:845 ✕→danger、:694 stat-value→gold。

#### 批 ε 数据板块（MarketData/*）

- Config：:371 primary、:322 focus、:280 checkbox accent-color→accent。
- Overview(MD)：:722 primary、:727 hover、:446/:454 ✕→danger、:420 spinner→accent、:508 stat-value→gold。
- Vnpy：:650 primary、:662 btn-danger→danger、:443/:451 ✕→danger、:511 stat-value→gold（:662 死规则 .btn-danger 已由任务 10 删除则跳）。
- Logs：:314 btn-danger→danger、:271 level-warning→warn、:267 info 留。
- EtfNav：:316 primary、:331 hover→accent、:205/:210 ✕→danger、:269 stat-value→gold。
- Packages：:198 focus、:219/:227 ✕→danger。
- Layout：:151 hover、:156 router-link-active border/字→accent（底 surface 留）。
- ConfirmDialog/SuccessDialog：:104/:109、:109/:114 primary→accent（SuccessDialog 本体无色不上绿）。

#### 批 ζ 研究板块（ResearchNotebook/VibeResearch/VibeAnalysisModal）

- ResearchNotebook：:615 state-action→accent、:667/:671 toast ✕→danger、:555 spinner→accent。
- VibeResearch：:135 focus→accent。
- VibeAnalysisModal：:303 va-link→accent、:191 ok 留、:192 bad ✕→danger、:194 run→accent。

#### 3C-3 收口确认

六批后全仓复核：`grep -rn 'background: var(--ink)' src --include='*.vue'` 仅剩 .id-chip 类记档位；`grep -rnE 'color: var\(--ink\)' src` 命中全数属正文/标题/eyebrow/记档位；success 族零绿；gold 零作底。输出复核清单入报告。

---

### Task 3C-4: 终局门禁 + 任务 9 质量复审并入

- [ ] 色零 grep 复跑（`--include='*.vue' --include='*.js'`，theme/ 白名单=tokens.css + chartTheme.js FALLBACK 行）
- [ ] tokenGuard + tokenContrast 全绿
- [ ] 双主题人工冒烟（浏览器：day/night 各过一遍六板块代表页 + K 线红绿 + ⌘K 选中蓝底）
- [ ] 任务 9（ECharts 六文件）质量复审在本任务一并做（其灰度假设已被 3C 覆盖失效，spec §12 收口条款）

---

## 3C 勘误批一（3C-2 质量审 I-1/M-1/M-3 裁决，承接地=批 α Step 0）

- **I-1 → seriesCycle 扩五色循环**：现实饼图切片数=5（Overview 资产五类过滤后≤5；Vnpy 五交易所 GROUP BY），四色环 n=5 末首同色并坨。seriesCycle 改 `[t.s1,t.s2,t.s3,t.s4,t.ink3][index % 5]`（第 5 色=既有 ink-3 令牌，day 4.95/night 5.86 对 surface ≥3 ✓，避红绿纪律保持；n≥6 才回绕，引导线兜底记档）；chartTheme.spec ⑧ 同步改五色断言。
- **M-1 → StudioTab 热力 splitArea:false**（两轴）：矩阵格自身编码位置，条带纯装饰且与 alpha-0.08 低端透底交叠斑驳；改前双轴 splitArea 系既有，本批显式关闭并注释。
- **M-3 → 尾换行与笔误**：chartTheme.js / chartTheme.spec.js 补 EOF 换行；tokenContrast.spec.js:6「样式样」→「样式」。

## 3C 终审台账（3C-4 终审+快审，修复=ce72973；M 系移交计划 5）

**已修**：I-1 BatchRunLogModal 整文件盘点漏出（inline-error/failed→danger、running→accent）；I-2 `.stat-value.bad`→danger；I-3 AgentTasks `.agent-result-line.bad`→danger（批自查词表缺 bad 教训入档：**语义 grep 词表须含 bad/error/neg**）；I-4 AttributionTab 主动收益面积随主线 s3；M-1 门禁补 warn×accent-soft + 「accent-soft 行内禁 ink-3 文本」注释记档；M-3 themeTokens canvas 标签修正。另组1：KlineTab 竖条/select 焦点/error-hint；横向审：ret-* 复合选择器钉死、零成交 warn→muted（3C 唯一模板 class 改动）、五色循环注释回灌、CP 注释收敛。**I-1(横向审) 驳回记档**：report.js 色常量系任务 9 前旧态，HEAD 无色字段，gold 实渲正常。

**移交计划 5**：
- **M-2** chartTheme FALLBACK ↔ tokens.css day 支无同步门禁——chartTheme.spec 宜加「FALLBACK ≡ tokens 日支解析值」断言（色板再调时防静默漂移）。
- **M-4** StudioTab 热力数值标签库默认黑（night 低端格 1.24 近不可见）——顺序色阶通用标签色需设计裁决（计划 5 图表批）。
- **M-5** KlineTab dataZoom slider 库默认色（#fff/#ACB8D1/#6E7079，night 3.91）——同上图表批令牌化。
- **M-6** PositionsTab 堆叠面积 ≤11 系列 vs 四色板（裁决 #14）——计划 5 评估升 seriesCycle 五色或收紧 Top-N。
- **M-7** ExperimentalFeatures 下载失败消息素文本未入错误族——计划 5 定夺。
- **遗留观察**：down×accent-soft 日支 4.50 贴线；PositionsTab 4 色调色板与 PositionsTab:244「四色调色板」注释同构非 stale。

**3C 收口判定**：终审四 Important 修毕+复验绿（179/21、lint、构建），**计划 3C 收口**；双主题浏览器目检归用户（可并大爆炸验收）。
