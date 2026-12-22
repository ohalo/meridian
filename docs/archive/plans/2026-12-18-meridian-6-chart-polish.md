# 计划 6：图表与零散打磨批 实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:subagent-driven-development。Steps use checkbox (`- [ ]`) syntax.
> **实现者红线**：禁 git 写（commit/add/stash 一律禁止，协调者统一提交）；自查只跑 `cd frontend && npx vitest run`；改动越界=FAIL；「让我再检查一下…」中途断流=缺料信号，立即向协调者要料而非自行考古。

**Goal:** 收口 3C 终审移交的 5 个静默漂移项（M-2/M-4/M-5/M-6/M-7）+ fig-eyebrow 语义并轨，图表/引导页在大爆炸验收前全部接上令牌纪律。

**Architecture:** 图表域样式全部经 `frontend/src/theme/chartTheme.js` 工厂（axisTokens/tooltipTokens/legendTokens 同源语法），组件只 spread；新增 `dataZoomTokens` 同构入列。M-2 同步门禁把 chartTheme.js FALLBACK 钉死为 tokens.css day 支的镜像，杜绝未来单边漂移。

**Tech Stack:** Vue3 + ECharts 5.6.0 + vitest；色值纪律=v2 令牌（danger/ink/surface/accent/ink-2/ink-3/hairline）。

**基线**：HEAD `e709321`；vitest **179/21** → 本批后 **183/21**（chartTheme.spec +2：⑨⑩；EF spec +2；不新增 spec 文件）。M-7（ExperimentalFeatures）落点与计划 4 品牌块同文件，**并入计划 4 任务 P4-A 执行**，料在本文件 Task 4。

## 裁决记档（协调者裁定，审查按此口径）

| 项 | 裁决 |
|---|---|
| chartTheme.js gold 死通道 | **保留预留**。FALLBACK 是 tokens.css day 支 15 键镜像，Task 1 的 ⑩ 门禁使其漂移可见；摘 gold 反而破坏镜像对称。不动。 |
| MastHead `:has()` 回退 + Windows 滚动条 TODO | **接受现态**：`:has()` 渐进增强是刻意设计；Windows 项本机不可测，挂大爆炸浏览器目检清单。不动。 |
| StrategiesIndex `.col-check: 3.5rem` | **明确不改**：root 16px 下与 56px 等值，rem gutter 语义成立；动正典 colgroup 风险>收益。 |
| RunReport `.fig-eyebrow` 常态 ink | **改**：eyebrow 正典=`ink-3`（sec-eyebrow 同源语法），7 文件并轨（Task 1/2/3/4 分摊）。 |
| PositionsTab 修复形态 | **调色板扩五 `[s1,s2,s3,s4,ink3]`**（inline ≡ seriesCycle 序）而非 map 调用——最小 diff、零变量依赖；n>5 回绕记档（chartTheme.js L58 既有口径）。`chartSeriesAt` 系台账虚名，API 实名 `seriesCycle`。 |
| dataZoom 增键方案（accent-soft） | **否决**（R3 论证：实色盖死窗内数据阴影 + 动 NAMES/FALLBACK/spec 三处）；`areaFill(t.accent, 0.15)` 零增键。 |
| dataZoom moveHandleIcon grip `#fff` | **库残项记档**：SliderZoomView 源码硬编码，option 不可覆盖；白压 ink3 双主题对比均足。 |
| 热力 label 交叉点 ~4.1–4.5 | **记档固有下限**（R2 实算）：双色调色板极限，不加 textBorder 增强。 |

## 文件分工（并行波，file-disjoint）

| 路 | 文件 | Task |
|---|---|---|
| P6-A | `frontend/src/theme/chartTheme.js`、`frontend/tests/unit/chartTheme.spec.js`、`frontend/src/components/report/KlineTab.vue` | 1 |
| P6-B | `frontend/src/components/report/StudioTab.vue` | 2 |
| P6-C | `frontend/src/components/report/PositionsTab.vue` | 3 |
| P6-E | `frontend/src/components/RunReport.vue`、`report/PerfTab.vue`、`report/AttributionTab.vue`、`report/ValidationTab.vue` | 4 |
| （M-7→计划 4） | `ExperimentalFeatures.vue` + spec | 4→计划 4 P4-A |

---

### Task 1（P6-A）：chartTheme dataZoomTokens + M-2 同步门禁 + KlineTab 接线

**Files:** `frontend/src/theme/chartTheme.js`、`frontend/tests/unit/chartTheme.spec.js`、`frontend/src/components/report/KlineTab.vue`

**注意**：spec 现有用例编号 ①②③④⑧⑥⑦（⑧ 已被 seriesCycle 占用）——新增用 **⑨⑩**，勿沿用侦察稿的 ⑧。

- [x] **Step 1 写失败测试**：`chartTheme.spec.js` import 行补 `dataZoomTokens`（文件顶部 `import { readChartTokens, areaFill, seriesLine, candleStyle, seriesCycle, applyChartJsDefaults } from '@/theme/chartTheme';` → 加入 `dataZoomTokens`），文件末尾追加：

```js
describe('dataZoomTokens M-5 slider 令牌化', () => {
  it('⑨ 框/影/字走 hairline·accent·ink2，手柄空心 surface 面', () => {
    const t = readChartTokens(() => '');
    const dz = dataZoomTokens(t);
    expect(dz.borderColor).toBe(t.hairline);
    expect(dz.backgroundColor).toBe('transparent');
    expect(dz.fillerColor).toBe(areaFill(t.accent, 0.15));
    expect(dz.dataBackground.lineStyle.color).toBe(t.hairline);
    expect(dz.selectedDataBackground.lineStyle.color).toBe(t.accent);
    expect(dz.handleStyle).toEqual({ color: t.surface, borderColor: t.ink3 });
    expect(dz.moveHandleStyle).toEqual({ color: t.ink3, opacity: 0.7 });
    expect(dz.textStyle).toEqual({ color: t.ink2 });
    expect(dz.brushStyle.color).toBe(areaFill(t.accent, 0.15));
    expect(dz.emphasis.handleStyle.borderColor).toBe(t.accent);
    expect(dz.emphasis.moveHandleStyle.color).toBe(t.accent);
  });
});

// M-2（计划 6）：FALLBACK ≡ tokens.css day 支硬门禁。FALLBACK 是 jsdom 兜底的
// 非权威镜像，此前靠人工对齐；此断言封死单边漂移（改任一侧必须两侧同改）。
// night 支不在范围：FALLBACK 语义即 day 兜底。解析风格镜像 tokenContrast.spec.js
//（剥注释 + indexOf 切块，I-1 硬化：注释里的 #hex 字面量不参与解析）。
describe('FALLBACK≡tokens.css day 支（M-2 同步门禁）', () => {
  const css = readFileSync(path.resolve(__dirname, '../../src/theme/tokens.css'), 'utf8')
    .replace(/\/\*[\s\S]*?\*\//g, '');
  const dayStart = css.indexOf('{', css.indexOf("html[data-theme='day']")) + 1;
  const DAY = {};
  css.slice(dayStart, css.indexOf('}', dayStart))
    .replace(/--([a-z0-9-]+):\s*([^;]+);/g, (_, k, v) => { DAY[k] = v.trim().toLowerCase(); });
  const KEY_TO_PROP = {
    surface: 'surface', surface2: 'surface-2', ink: 'ink', ink2: 'ink-2',
    ink3: 'ink-3', hairline: 'hairline', rule: 'rule', accent: 'accent',
    gold: 'gold', up: 'up', down: 'down', s1: 'series-1', s2: 'series-2',
    s3: 'series-3', s4: 'series-4',
  };
  it('⑩ FALLBACK 十五键逐值 ≡ tokens.css day 支（漂移数组须为空）', () => {
    const t = readChartTokens(() => '');
    const drift = [];
    Object.keys(KEY_TO_PROP).forEach((key) => {
      const prop = KEY_TO_PROP[key];
      expect(DAY[prop], `tokens.css day 支缺 --${prop}`).toBeTruthy();
      if (String(t[key]).toLowerCase() !== DAY[prop]) {
        drift.push(`${key}: FALLBACK=${t[key]} tokens.css=${DAY[prop]}`);
      }
    });
    expect(drift, 'FALLBACK 与 tokens.css day 支漂移：' + drift.join('; ')).toEqual([]);
  });
});
```

文件顶部另需 `import { readFileSync } from 'fs'; import path from 'path';`（镜像 tokenContrast.spec.js L2-3）。

- [x] **Step 2 跑测确认失败**：`npx vitest run tests/unit/chartTheme.spec.js` → ⑨ FAIL（dataZoomTokens is not a function）；⑩ 此时应 PASS（现值零漂移=基线绿）。

- [x] **Step 3 实现工厂**：`chartTheme.js` 在 `legendTokens`（`return { textStyle… };}` 之后）与 `applyChartJsDefaults` 之间插入：

```js
// M-5：dataZoom-slider 令牌化——库默认浅蓝灰族（#d2dbee/#8fb0f7/#fff/#ACB8D1/#6E7079）
// 夜主题下浮于暗 surface（textStyle 夜对比仅 3.91）。同源语法：家具线→hairline（同
// axisTokens）、选中窗/高亮→accent、功能标签→ink2（勘误批九轴刻度先例）、手柄面→
// surface（空心语法同 candleStyle 涨空心）。filler/brush 走 areaFill 半透明——须透出
// 下方 selectedDataBackground 阴影，勿用实色 accent-soft（裁决：零增键）。
// 库残项记档：moveHandleIcon grip fill 在 SliderZoomView 硬编码 '#fff'，option 不可
// 覆盖——白压 ink3 拖拽条双主题对比均足，接受。
export function dataZoomTokens(t) {
  return {
    borderColor: t.hairline,
    backgroundColor: 'transparent',
    fillerColor: areaFill(t.accent, 0.15),
    dataBackground: {
      lineStyle: { color: t.hairline, width: 0.5 },
      areaStyle: { color: t.hairline, opacity: 0.2 },
    },
    selectedDataBackground: {
      lineStyle: { color: t.accent, width: 0.5 },
      areaStyle: { color: t.accent, opacity: 0.2 },
    },
    handleStyle: { color: t.surface, borderColor: t.ink3 },
    moveHandleStyle: { color: t.ink3, opacity: 0.7 },
    textStyle: { color: t.ink2 },
    brushStyle: { color: areaFill(t.accent, 0.15) },
    emphasis: {
      handleStyle: { borderColor: t.accent },
      moveHandleStyle: { color: t.accent },
    },
  };
}
```

- [x] **Step 4 KlineTab 接线**：`KlineTab.vue`——
  a) chartTheme import 行加 `dataZoomTokens`（现 import 含 `readChartTokens, seriesLine, candleStyle, axisTokens, tooltipTokens, legendTokens, onThemeFlip`）。
  b) `initKline()` 内 `const lg = legendTokens(t);` 后加 `const dz = dataZoomTokens(t);`。
  c) dataZoom 段（现约 L294–297）整块替换——**inside 条目不 spread**（无视觉面）：

```js
        dataZoom: [
          { type: 'inside', start: zoomStart, end: 100 },
          { type: 'slider', start: zoomStart, end: 100, height: 16, bottom: 2, ...dz },
        ],
```

  d) CSS `.fig-eyebrow` 块内 `color: var(--ink);` → `color: var(--ink-3);`（块锚：`margin: 0; font-family: monospace; font-size: 10px; letter-spacing: 0.18em;` 所在块）。

- [x] **Step 5 自查**：`npx vitest run` → 181/21 全绿（+⑨⑩）；⑩ 必须绿（FALLBACK≡day 现值即基线）。

### Task 2（P6-B）：StudioTab 热力 label 逐格择底（M-4）

**Files:** `frontend/src/components/report/StudioTab.vue`（全仓唯一热力图，无 spec 牵连）

- [x] **Step 1** 在 script 顶部（`isDegraded` 定义之后、组件导出之前）插入：

```js
// 热力 label 字色择底（M-4：库默认黑字——night 深色格 1.21、day 对角线深蓝格 2.58 均不过）：
// inRange 两 stop 同 RGB 仅 alpha 异（accent@0.08 → accent），格有效色 = accent 按 α(v)
// 合成 surface；字色在 ink/surface 取对比度高者（WCAG 公式镜像 tokenContrast 门禁；
// surface 兼图表域 on-accent：day 7.86 / night 8.02——语法同源 tooltipTokens 反白台）
function srgbLin(c) {
  const v = c / 255;
  return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
}
function hexToRgb(hex) {
  const h = String(hex).replace('#', '');
  const f = h.length === 3 ? h.split('').map((c) => c + c).join('') : h;
  return [0, 2, 4].map((i) => parseInt(f.slice(i, i + 2), 16));
}
function relLum(rgb) {
  return 0.2126 * srgbLin(rgb[0]) + 0.7152 * srgbLin(rgb[1]) + 0.0722 * srgbLin(rgb[2]);
}
function contrast(l1, l2) {
  return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
}
// 返回 rich 档名：v∈[-1,1] 映射 α 与 visualMap min/max 同步；改 inRange 色阶须同步此函数
function heatLabelRich(t, v) {
  const a = 0.08 + 0.92 * ((Number(v) + 1) / 2);
  const acc = hexToRgb(t.accent);
  const sur = hexToRgb(t.surface);
  const cell = acc.map((c, k) => c * a + sur[k] * (1 - a));
  const L = relLum(cell);
  return contrast(L, relLum(hexToRgb(t.ink))) >= contrast(L, relLum(sur)) ? 'lblInk' : 'lblSurf';
}
```

- [x] **Step 2** `initHeatmap()` 内 series label（原 L281–282）替换：

```js
          label: {
            show: labels.length <= 8, fontSize: 8,
            formatter: (p) => (p.data[2] == null
              ? ''
              : `{${heatLabelRich(t, p.data[2])}|${Number(p.data[2]).toFixed(2)}}`),
            // rich 双档 ink/surface——逐格按有效格色对比度择档，双主题可读
            rich: { lblInk: { color: t.ink }, lblSurf: { color: t.surface } },
          },
```

不动 data 形状 `[j,i,v]`、tooltip formatter、visualMap。翻面链 `onThemeFlip→dispose→initHeatmap` 既有，新色自动随翻面。
- [x] **Step 3** CSS `.fig-eyebrow` 内 `color: var(--ink);` → `var(--ink-3)`（锚同 Task 1d）。
- [x] **Step 4 自查**：`npx vitest run` 全绿（179 基线不新增）。

### Task 3（P6-C）：PositionsTab 调色板扩五（M-6）+ fig-eyebrow

**Files:** `frontend/src/components/report/PositionsTab.vue`

- [x] **Step 1** 定位 `initTrend()`（或构建多系列折线的 setOption 处）调色板行（现约 L245）：

```js
        // 默认调色板盲区：显式 v2 系列四色调色板（s1→s4，seriesCycle 序，裁决 #14），不吃 ECharts 默认彩色
        color: [t.s1, t.s2, t.s3, t.s4],
```

替换为（inline ≡ seriesCycle 五色序；裁决：不引 seriesCycle，零变量依赖）：

```js
        // 默认调色板盲区：显式 v2 系列五色调色板（≡seriesCycle 序 s1→s4+ink3，M-6：
        // 四色环 11 系列 s1×3 撞色；五色后 s1×3/s2×2/s3×2/s4×2/ink3×2，n>5 回绕记档
        // 同 chartTheme.js L58 口径），不吃 ECharts 默认彩色
        color: [t.s1, t.s2, t.s3, t.s4, t.ink3],
```

- [x] **Step 2** CSS `.fig-eyebrow` 内 `color: var(--ink);` → `var(--ink-3)`。
- [x] **Step 3 自查**：`npx vitest run` 全绿；`grep -n "s1, t.s2, t.s3, t.s4]"` 本文件零命中。

### Task 4（P6-E）：fig-eyebrow 并轨 ink-3 ×4

**Files:** `RunReport.vue`、`report/PerfTab.vue`、`report/AttributionTab.vue`、`report/ValidationTab.vue`

- [x] 各文件 `.fig-eyebrow {` 块内 `text-transform: uppercase; color: var(--ink);` → `text-transform: uppercase; color: var(--ink-3);`。锚定块首行 `margin: 0; font-family: monospace; font-size: 10px; letter-spacing: 0.18em;`，**勿碰紧随的 `.fig-title h3`（其 ink 正确）**。
- [x] 自查：`npx vitest run` 全绿；`grep -rn "fig-eyebrow" -A3 frontend/src | grep "color: var(--ink)"` 零命中（含他路已改的 3 文件，若他路未完则只查本路 4 文件）。

### Task 5（M-7 → 由计划 4 P4-A 实现者执行，本节为权威料）

**Files:** `frontend/src/components/ExperimentalFeatures.vue`、`frontend/tests/unit/ExperimentalFeatures.spec.js`

- [x] **Step 1 写失败测试**（追加到 spec describe 内，镜像现有 `mountInit`/`flushPromises`/`vi.useFakeTimers` 模式）：

```js
  it('bundle status=failed：进度行挂 .error（danger+✕ 纪律）且停轮询', async () => {
    axiosInstance.get.mockResolvedValue({ data: { status: 'failed', message: '网络中断' } });
    const wrapper = mountInit(replaceSpy);
    await flushPromises();
    const el = wrapper.find('.init-progress');
    expect(el.classes()).toContain('error');
    expect(el.text()).toContain('网络中断');
    expect(replaceSpy).not.toHaveBeenCalled();
    wrapper.unmount();
  });

  it('轮询连续 3 次异常：error 文案取代 muted 假 idle（fake-idle 修复）', async () => {
    vi.useFakeTimers();
    axiosInstance.get.mockRejectedValue(new Error('timeout'));
    const wrapper = mountInit(replaceSpy);
    await flushPromises();                      // #0 checkBundleAndEnter 失败→轮询；#1 失败(1)
    await vi.advanceTimersByTimeAsync(1000);    // #2 失败(2)
    await flushPromises();
    await vi.advanceTimersByTimeAsync(1000);    // #3 失败(3)→停轮询+error 文案
    await flushPromises();
    const el = wrapper.find('.init-progress');
    expect(wrapper.vm.bundlePollFailures).toBe(3);
    expect(el.classes()).toContain('error');
    expect(el.text()).toContain('获取失败');
    expect(vi.getTimerCount()).toBe(0);
    wrapper.unmount();
  });
```

- [x] **Step 2 跑测确认失败**（classes 不含 error；第二段 v-else muted 假 idle）。
- [x] **Step 3 script**：data 中 `bundlePollFailures: 0,` 后加 `bundleFailed: false,`；`startBundlePolling()` 内 `this.bundlePollFailures = 0;` 后加 `this.bundleFailed = false;`；failed 分支（L111–115）改：

```js
        if (payload.status === 'failed') {
          this.bundleProgressText = payload.message || '行情数据下载失败，请检查网络后重试。';
          this.bundleFailed = true;
          this.stopBundlePolling();
          return;
        }
```

catch 分支（L148–151）改：

```js
        if (this.bundlePollFailures >= 3) {
          this.stopBundlePolling();
          this.bundleProgressText = '下载进度获取失败，请检查后端服务后刷新重试。';
          this.bundleFailed = true;
        }
```

- [x] **Step 4 template**：`<p v-if="bundleProgressText" class="init-progress">` → `<p v-if="bundleProgressText" class="init-progress" :class="{ error: bundleFailed }">`。
- [x] **Step 5 CSS**：`.init-progress.muted` 块后加：

```css
/* M-7 错误族纪律（正典=StrategyBatchDetail .inline-error）：danger + ✕ 前缀 */
.init-progress.error { color: var(--danger); font-weight: 700; }
.init-progress.error::before { content: '✕ '; }
```

- [x] **Step 6 自查**：`npx vitest run` 全绿（EF spec +2）。

## 收口门禁（协调者执行）

- [x] `npx vitest run` = **183/21**（chartTheme +2、EF +2）；lint、`npm run build` exit 0。
- [x] ⑩ 同步门禁绿=零漂移基线成立；本波禁改 tokens.css 与 FALLBACK 任一侧（若改必双侧）。
- [x] 全 diff 逐 hunk 审查：script 区改动仅限本计划列举 hunk；`seriesCycle`/`seriesLine` 既有行为零变化。
- [ ] 大爆炸前统一动作（人工，非实现者）：用户全站双主题走查四项裁定 + 浏览器双主题目检（Kline slider 手柄/热力 label 对角线/Positions 11 系列/初始化页失败态断网演练）。

## 执行收口台账（2026-12-18，协调者记）

**执行**：P6-A/B/C/E 四路实现者全 DONE（commits `be077c1`/`a7dce23`/`012d97b`/`52c99f9`）；六路审查矩阵 6/6 PASS（红线/规格/MCP 原子性/色值语义复算/CSS 级联+品牌回归）。

**修复批（终审补丁，记档）**：
- `moveHandleStyle.opacity 0.7 → 0.85` + ⑨ 断言同步——审④复算：day 下 ink3 混入 surface 后有效对比度 2.79 < 3:1（家具级最低线），0.85 混合后达标。
- EF F-1：`<img>` 圆标 → **模板内联 `<svg>`**（currentColor 在 `<img>` 隔离文档中继承不到宿主 CSS，实测纯黑；即便硬编码 day 品牌蓝，夜底对比度也只 2.39——唯一正解是内联使 currentColor 跟随 `.system-brand{color:var(--ink)}`）；零引用 `meridian-logo.svg` 资产删除（覆盖计划 4 P4-A Step 3 的「新建资产」方案）；EF EOF 补换行。

**裁决重申**：gold 保留（热力端点）；col-check 不改；调色板扩五 ≡ seriesCycle；dataZoom 零增键（⑩ 零漂移门禁成立）；grip #fff=ECharts 库残项不入 tokens。

**遗留台账**：
- `role="status"` 挂 init-title 兄弟节点、init-progress 失败态不被 SR 播报=既有结构，本波不动；
- 目检四项 + 既有四项裁定 = 用户走查包（同一条目，大爆炸前统一动作）；
- runner 提示词品牌名无测试锁（记档，随计划 4 台账）。

**门禁复测（修复批后）**：vitest 183/21 ✅；lint `--no-fix` 零错 ✅；build exit 0 ✅；backend 877 OK（skipped=5，隔离 HOME 环境差异，见计划 4 台账测试卫生节）。
