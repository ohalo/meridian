# Meridian 重设计 · 计划 1/4：设计系统地基 实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 建立「子午 Meridian」黑白双主题的设计令牌层与主题引擎（时钟自动 + 三态手动开关 + 防闪烁首帧脚本），旧布局原样保留、全站在两套主题下正常工作。

**Architecture:** 零依赖纯函数主题引擎（`src/theme/engine.js`）负责一切决策逻辑并先行 TDD；CSS 令牌（`tokens.css`）是全站唯一颜色来源；`global.css` 提供 reset 与共用语义类（`.up/.down/.flat`、`.empty-block/.error-block`）；`index.html` 内联首帧脚本在 Vue 挂载前写好 `data-theme` 杜绝闪色。后续计划（骨架、换肤、改名迁移）只消费本层 API 与令牌。

**Tech Stack:** Vue 3（webpack/vue-cli 构建）、vitest + jsdom（既有配置：globals、`tests/setup.js`、alias `@→src`）、原生 CSS 变量。无新依赖。

**本计划是大爆炸总工程（`feat/meridian-redesign` 分支，一次性切换）的第一段。** 计划 2（骨架六板块+概览+⌘K）、计划 3（39 个 SFC 换肤+图表单色化）、计划 4（改名+运行时迁移）在前一份完成后再写，以便吸收前一段的真实结果。

**规格来源：** `docs/superpowers/specs/2026-12-18-meridian-redesign-design.md` §4 §5 §6.3(CDN) §8 §9。

**Global Constraints:**
- 纯灰阶：全站零彩色；任何步骤不得引入彩色值
- 所有命令的工作目录：worktree `/Users/halo/workspace/meridian-redesign-wt/frontend`（主树保持 main 不受扰动）
- 每个 commit 结尾附 `Co-Authored-By: Claude Code <noreply@anthropic.com>`；Git 作者 `bloom8262 <bloom8262@users.noreply.github.com>`
- 不重启/重建任何 Docker 容器（AGENTS.md）；不动后端代码
- 时钟规则固定：`06:00 ≤ t < 18:00` → day；localStorage 键 `meridian.theme`，值域 `auto|day|night`，默认 `auto`，损坏静默回退 `auto`
- 昼夜主题翻面为**瞬时**（印刷隐喻，不做渐变过渡）
- **部署约束（计划 1 审查定档）**：本分支合入后、计划 3 全站换肤完成前**不得部署生产**——旧 SFC 存在 `background: var(--surface, #fff)` 配深字色的组合（如报告页 `.stat-cell`），夜窗口（auto→night）会深底深字不可读；过渡期若必须部署，先把 `meridian.theme` 钉死 `day`
- 台账：App.vue `:root` 的 `--surface: #ffffff` 与 tokens.css 同名，当前因特异性（`html[data-theme]` 0,1,1 > `:root` 0,1,0）恒由 tokens 胜出、无实害；计划 2/3 清理旧 `:root` 变量时必须移除 App.vue 侧定义

---

## 文件地图（本计划创建/修改的全部内容）

| 文件 | 动作 | 职责 |
|---|---|---|
| `src/theme/engine.js` | 新建 | 主题决策纯函数 + 控制器（时钟、三态、翻面广播）。零框架依赖 |
| `src/theme/useTheme.js` | 新建 | 单例控制器 + Vue ref 包装（供计划 2 的 ☀/☾ 按钮、计划 3 的图表订阅） |
| `src/theme/tokens.css` | 新建 | 昼/夜双套设计令牌（色、字族、字号阶、间距阶）。全站唯一颜色来源 |
| `src/theme/global.css` | 新建 | reset、body 基线、`--`令牌消费类（`.up/.down/.flat`、`.empty-block/.error-block`、焦点环、选中色） |
| `src/main.js` | 修改 | 导入两个 CSS、`ensureTheme()` 于挂载前 |
| `public/index.html` | 修改 | 删 Tailwind CDN（L9–10）；加防闪烁内联首帧脚本 |
| `tests/unit/themeEngine.spec.js` | 新建 | engine 纯函数 + 控制器测试 |
| `tests/unit/themeTokens.spec.js` | 新建 | 令牌对比度门（解析 tokens.css，WCAG AA ≥4.5:1） |
| `tests/unit/useTheme.spec.js` | 新建 | 单例 composable 行为测试 |

已验证的前置事实（无需再查）：vitest 配置 `frontend/vitest.config.mjs`（jsdom + globals + setupFiles）可用；`@vue/test-utils`、`jsdom` 已在 devDependencies；现有 6 个 spec 在 `tests/unit/`；`src/` 内无裸 Tailwind 工具类（`BacktestParamModal.vue` 的 `.grid` 由其自身 scoped 样式 L217 定义），删 CDN 安全。

---

### Task 1: 主题引擎纯函数（engine.js 上半）

**Files:**
- Create: `src/theme/engine.js`
- Test: `tests/unit/themeEngine.spec.js`

- [ ] **Step 1.1: 写失败的纯函数测试**

创建 `tests/unit/themeEngine.spec.js`：

```js
import { describe, it, expect } from 'vitest';
import {
  STORAGE_KEY, AUTO, DAY, NIGHT,
  readMode, themeAt, nextMode, applyTheme,
} from '@/theme/engine';

const at = (h) => new Date(2026, 11, 18, h, 0, 0);

describe('readMode', () => {
  it('默认 auto', () => {
    expect(readMode({ getItem: () => null })).toBe(AUTO);
  });
  it('接受三个合法值', () => {
    for (const v of [AUTO, DAY, NIGHT]) {
      expect(readMode({ getItem: () => v })).toBe(v);
    }
  });
  it('损坏值回退 auto', () => {
    expect(readMode({ getItem: () => '{oops' })).toBe(AUTO);
  });
  it('storage 抛异常回退 auto', () => {
    expect(readMode({ getItem: () => { throw new Error('denied'); } })).toBe(AUTO);
  });
});

describe('themeAt 时钟边界', () => {
  it('05:59 夜 / 06:00 昼 / 17:59 昼 / 18:00 夜', () => {
    expect(themeAt(at(5), AUTO)).toBe('night');
    expect(themeAt(at(6), AUTO)).toBe('day');
    expect(themeAt(at(17), AUTO)).toBe('day');
    expect(themeAt(at(18), AUTO)).toBe('night');
  });
  it('钉死 day 时无视时钟', () => {
    expect(themeAt(at(23), DAY)).toBe('day');
  });
  it('钉死 night 时无视时钟', () => {
    expect(themeAt(at(12), NIGHT)).toBe('night');
  });
});

describe('nextMode 三态循环', () => {
  it('auto → day → night → auto', () => {
    expect(nextMode(AUTO)).toBe(DAY);
    expect(nextMode(DAY)).toBe(NIGHT);
    expect(nextMode(NIGHT)).toBe(AUTO);
  });
});

describe('applyTheme', () => {
  it('写 data-theme 与 color-scheme', () => {
    const doc = { documentElement: { style: {} }, };
    doc.documentElement.setAttribute = function (k, v) { this[k] = v; };
    applyTheme('night', doc);
    expect(doc.documentElement['data-theme']).toBe('night');
    expect(doc.documentElement.style.colorScheme).toBe('dark');
    applyTheme('day', doc);
    expect(doc.documentElement.style.colorScheme).toBe('light');
  });
});

describe('常量', () => {
  it('存储键固定', () => {
    expect(STORAGE_KEY).toBe('meridian.theme');
  });
});
```

- [ ] **Step 1.2: 跑测试确认失败**

Run: `npx vitest run tests/unit/themeEngine.spec.js`
Expected: FAIL — `Failed to resolve import "@/theme/engine"`

- [ ] **Step 1.3: 实现纯函数**

创建 `src/theme/engine.js`（本任务只写纯函数段，Task 2 在文件末尾追加控制器）：

```js
export const STORAGE_KEY = 'meridian.theme';
export const AUTO = 'auto';
export const DAY = 'day';
export const NIGHT = 'night';
const VALID_MODES = [AUTO, DAY, NIGHT];

export function readMode(storage) {
  try {
    const value = storage.getItem(STORAGE_KEY);
    return VALID_MODES.includes(value) ? value : AUTO;
  } catch (e) {
    return AUTO;
  }
}

export function themeAt(date, mode) {
  if (mode === DAY) return 'day';
  if (mode === NIGHT) return 'night';
  const hour = date.getHours();
  return hour >= 6 && hour < 18 ? 'day' : 'night';
}

export function nextMode(mode) {
  if (mode === AUTO) return DAY;
  if (mode === DAY) return NIGHT;
  return AUTO;
}

export function applyTheme(theme, doc) {
  const root = doc.documentElement;
  root.setAttribute('data-theme', theme);
  root.style.colorScheme = theme === 'day' ? 'light' : 'dark';
}
```

- [ ] **Step 1.4: 跑测试确认通过**

Run: `npx vitest run tests/unit/themeEngine.spec.js`
Expected: PASS（13 tests）

- [ ] **Step 1.5: 提交**

```bash
git add src/theme/engine.js tests/unit/themeEngine.spec.js
git commit -m "feat(theme): 主题决策纯函数（时钟 6-18 白昼、三态模式、存储回退）

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 2: 主题控制器（engine.js 下半：定时器/翻面广播）

**Files:**
- Modify: `src/theme/engine.js`（文件末尾追加）
- Test: `tests/unit/themeEngine.spec.js`（末尾追加）

- [ ] **Step 2.1: 追加失败的控制器测试**

在 `tests/unit/themeEngine.spec.js` 末尾追加（并在文件头 import 行加上 `createThemeController`）：

```js
import { createThemeController } from '@/theme/engine';

function fakeStorage(initial) {
  const map = { ...(initial || {}) };
  return {
    getItem: (k) => (k in map ? map[k] : null),
    setItem: (k, v) => { map[k] = String(v); },
    map,
  };
}

function fakeDoc() {
  const listeners = {};
  const el = {
    style: {},
    attrs: {},
    setAttribute(k, v) { this.attrs[k] = v; },
  };
  return {
    documentElement: el,
    addEventListener: (ev, fn) => { (listeners[ev] = listeners[ev] || []).push(fn); },
    removeEventListener: (ev, fn) => { listeners[ev] = (listeners[ev] || []).filter((f) => f !== fn); },
    fire: (ev) => (listeners[ev] || []).forEach((f) => f()),
    el,
  };
}

describe('createThemeController', () => {
  it('初始即应用主题', () => {
    const doc = fakeDoc();
    const c = createThemeController({
      storage: fakeStorage({ 'meridian.theme': NIGHT }),
      doc,
      now: () => new Date(2026, 11, 18, 12, 0, 0),
    });
    expect(doc.el.attrs['data-theme']).toBe('night');
    expect(c.theme()).toBe('night');
    c.destroy();
  });

  it('跨夜自动翻面并广播', () => {
    vi.useFakeTimers();
    const doc = fakeDoc();
    let fakeNow = new Date(2026, 11, 18, 17, 59, 30);
    const seen = [];
    const c = createThemeController({
      storage: fakeStorage(),
      doc,
      now: () => fakeNow,
      intervalMs: 60000,
    });
    c.onChange((t) => seen.push(t));
    expect(c.theme()).toBe('day');
    fakeNow = new Date(2026, 11, 18, 18, 0, 30);
    vi.advanceTimersByTime(61000);
    expect(c.theme()).toBe('night');
    expect(doc.el.attrs['data-theme']).toBe('night');
    expect(seen).toEqual(['night']);
    c.destroy();
    vi.useRealTimers();
  });

  it('visibilitychange 立即复查', () => {
    const doc = fakeDoc();
    let fakeNow = new Date(2026, 11, 18, 12, 0, 0);
    const c = createThemeController({ storage: fakeStorage(), doc, now: () => fakeNow });
    fakeNow = new Date(2026, 11, 18, 22, 0, 0);
    doc.fire('visibilitychange');
    expect(c.theme()).toBe('night');
    c.destroy();
  });

  it('cycle 轮换存储值且钉死模式压过时钟', () => {
    const storage = fakeStorage();
    const doc = fakeDoc();
    const c = createThemeController({
      storage,
      doc,
      now: () => new Date(2026, 11, 18, 12, 0, 0),
    });
    expect(c.cycle()).toBe(DAY);
    expect(c.cycle()).toBe(NIGHT);
    expect(c.theme()).toBe('night');
    expect(c.cycle()).toBe(AUTO);
    expect(c.theme()).toBe('day');
    c.destroy();
  });

  it('cycle 后时钟不再驱动翻面', () => {
    vi.useFakeTimers();
    const storage = fakeStorage({ 'meridian.theme': DAY });
    const doc = fakeDoc();
    let fakeNow = new Date(2026, 11, 18, 23, 0, 0);
    const c = createThemeController({ storage, doc, now: () => fakeNow });
    fakeNow = new Date(2026, 11, 19, 3, 0, 0);
    vi.advanceTimersByTime(121000);
    expect(c.theme()).toBe('day');
    c.destroy();
    vi.useRealTimers();
  });

  it('destroy 后不再响应定时器', () => {
    vi.useFakeTimers();
    const doc = fakeDoc();
    let fakeNow = new Date(2026, 11, 18, 17, 59, 30);
    const c = createThemeController({ storage: fakeStorage(), doc, now: () => fakeNow });
    c.destroy();
    fakeNow = new Date(2026, 11, 18, 19, 0, 0);
    vi.advanceTimersByTime(121000);
    expect(doc.el.attrs['data-theme']).toBe('day');
    vi.useRealTimers();
  });
});
```

（测试文件顶部已有 `import { describe, it, expect } from 'vitest'`，改为 `import { describe, it, expect, vi } from 'vitest';`）

- [ ] **Step 2.2: 跑测试确认失败**

Run: `npx vitest run tests/unit/themeEngine.spec.js`
Expected: FAIL — `createThemeController is not a function`（或导入报错）

- [ ] **Step 2.3: 实现控制器**

在 `src/theme/engine.js` 末尾追加：

```js
export function createThemeController(options = {}) {
  const storage = options.storage || window.localStorage;
  const doc = options.doc || document;
  const now = options.now || (() => new Date());
  const intervalMs = options.intervalMs || 60000;
  const listeners = new Set();
  let current = themeAt(now(), readMode(storage));
  applyTheme(current, doc);

  const tick = () => {
    const next = themeAt(now(), readMode(storage));
    if (next !== current) {
      current = next;
      applyTheme(current, doc);
      listeners.forEach((fn) => fn(current));
    }
  };

  const timer = setInterval(tick, intervalMs);
  const onVisibility = () => tick();
  doc.addEventListener('visibilitychange', onVisibility);

  const persist = (mode) => {
    try {
      storage.setItem(STORAGE_KEY, mode);
    } catch (e) { /* 存储不可用：本次会话内生效即可 */ }
  };

  return {
    theme: () => current,
    mode: () => readMode(storage),
    setMode(mode) {
      persist(mode);
      tick();
    },
    cycle() {
      const next = nextMode(readMode(storage));
      persist(next);
      tick();
      return next;
    },
    onChange(fn) {
      listeners.add(fn);
      return () => listeners.delete(fn);
    },
    destroy() {
      clearInterval(timer);
      doc.removeEventListener('visibilitychange', onVisibility);
      listeners.clear();
    },
  };
}
```

- [ ] **Step 2.4: 跑测试确认通过**

Run: `npx vitest run tests/unit/themeEngine.spec.js`
Expected: PASS（约 21 tests）

- [ ] **Step 2.5: 提交**

```bash
git add src/theme/engine.js tests/unit/themeEngine.spec.js
git commit -m "feat(theme): 主题控制器（60s 时钟复查、visibilitychange 即查、三态轮换、翻面广播）

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 3: 设计令牌 + 对比度门

**Files:**
- Create: `src/theme/tokens.css`
- Test: `tests/unit/themeTokens.spec.js`

- [ ] **Step 3.1: 写失败的对比度门测试**

创建 `tests/unit/themeTokens.spec.js`：

```js
import { describe, it, expect } from 'vitest';
import fs from 'node:fs';
import path from 'node:path';

const css = fs.readFileSync(
  path.resolve(process.cwd(), 'src/theme/tokens.css'),
  'utf8'
);

function blockFor(theme) {
  const m = css.match(new RegExp(`html\\[data-theme='${theme}'\\]\\s*\\{([\\s\\S]*?)\\}`));
  if (!m) throw new Error(`tokens.css 缺少 html[data-theme='${theme}'] 块`);
  const vars = {};
  for (const [, name, value] of m[1].matchAll(/(--[\w-]+)\s*:\s*(#[0-9a-fA-F]{6})\s*;/g)) {
    vars[name] = value;
  }
  return vars;
}

function luminance(hex) {
  const n = hex.replace('#', '');
  const ch = [0, 2, 4].map((i) => {
    const c = parseInt(n.slice(i, i + 2), 16) / 255;
    return c <= 0.04045 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4);
  });
  return 0.2126 * ch[0] + 0.7152 * ch[1] + 0.0722 * ch[2];
}

function contrast(a, b) {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
}

for (const theme of ['day', 'night']) {
  describe(`tokens.css · ${theme} 对比度门（WCAG AA ≥ 4.5）`, () => {
    const v = blockFor(theme);
    const pairs = [
      ['--ink vs --surface', '--ink', '--surface'],
      ['--ink-2 vs --surface', '--ink-2', '--surface'],
      ['--ink-3 vs --surface', '--ink-3', '--surface'],
      ['--ink vs --surface-2', '--ink', '--surface-2'],
      ['--ink-2 vs --surface-2', '--ink-2', '--surface-2'],
      ['--ink-3 vs --surface-2', '--ink-3', '--surface-2'],
    ];
    for (const [label, fg, bg] of pairs) {
      it(label, () => {
        expect(v[fg], `缺少令牌 ${fg}`).toBeTruthy();
        expect(contrast(v[fg], v[bg]), `${fg}(${v[fg]}) on ${bg}(${v[bg]})`).toBeGreaterThanOrEqual(4.5);
      });
    }
  });
}

it('两主题零彩色（全部灰阶：R=G=B±1）', () => {
  for (const theme of ['day', 'night']) {
    for (const [name, hex] of Object.entries(blockFor(theme))) {
      const n = hex.slice(1);
      const [r, g, b] = [0, 2, 4].map((i) => parseInt(n.slice(i, i + 2), 16));
      // 纸感暖灰允许 ≤12 通道差；真彩色（如 #16a34a 差 141）必被拦截
      expect(Math.max(r, g, b) - Math.min(r, g, b), `${theme} ${name} ${hex} 非灰阶`).toBeLessThanOrEqual(12);
    }
  }
});
```

- [ ] **Step 3.2: 跑测试确认失败**

Run: `npx vitest run tests/unit/themeTokens.spec.js`
Expected: FAIL — 文件不存在 / `tokens.css 缺少…`

- [ ] **Step 3.3: 创建 tokens.css**

创建 `src/theme/tokens.css`（对比值已预演算全部 ≥4.5；注意昼夜 `--ink-3` 昼夜取不同值）：

```css
/* 子午 Meridian · 设计令牌 —— 全站唯一颜色来源（spec §4.1） */

:root {
  --font-display: Georgia, 'Songti SC', 'STSong', 'SimSun', serif;
  --font-body: -apple-system, BlinkMacSystemFont, 'PingFang SC', 'Helvetica Neue', 'Microsoft YaHei', sans-serif;
  --fs-meta: 10px;
  --fs-body: 12px;
  --fs-lead: 14px;
  --fs-title: 22px;
  --fs-hero: 52px;
  --sp-1: 4px;
  --sp-2: 8px;
  --sp-3: 16px;
  --sp-4: 24px;
  --sp-5: 32px;
  --rule-w: 2px;
}

/* 无 JS / 首帧前兜底 = 白昼 */
:root,
html[data-theme='day'] {
  --surface: #FBFBF9;
  --surface-2: #F3F3F0;
  --ink: #111111;
  --ink-2: #555550;
  --ink-3: #6E6E68;
  --hairline: #E3E3E0;
  --rule: #111111;
  --canvas: #111111;
}

html[data-theme='night'] {
  --surface: #0E0E0E;
  --surface-2: #161615;
  --ink: #EDEDEA;
  --ink-2: #B3B3AE;
  --ink-3: #8E8E88;
  --hairline: #262626;
  --rule: #EDEDEA;
  --canvas: #EDEDEA;
}
```

注：spec 初稿昼夜 `--ink-3` 统一 `#75756F`，对 `--surface-2` 实测约 4.1–4.2 <4.5，本计划改为昼 `#6E6E68` / 夜 `#8E8E88` 使 6 组配对全过。

- [ ] **Step 3.4: 跑测试确认通过**

Run: `npx vitest run tests/unit/themeTokens.spec.js`
Expected: PASS（13 tests）

- [ ] **Step 3.5: 提交**

```bash
git add src/theme/tokens.css tests/unit/themeTokens.spec.js
git commit -m "feat(theme): 昼夜设计令牌 + WCAG AA 对比度门与零彩色守卫

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 4: global.css + useTheme + main.js 接线

**Files:**
- Create: `src/theme/global.css`
- Create: `src/theme/useTheme.js`
- Modify: `src/main.js`（全文替换，现仅 7 行）
- Test: `tests/unit/useTheme.spec.js`

- [ ] **Step 4.1: 写失败的 useTheme 测试**

创建 `tests/unit/useTheme.spec.js`：

```js
import { describe, it, expect, beforeEach } from 'vitest';
import { useTheme, __resetThemeForTest } from '@/theme/useTheme';

describe('useTheme 单例', () => {
  beforeEach(() => {
    localStorage.clear();
    __resetThemeForTest();
  });

  it('auto 模式按当前时钟出主题，且写入 html data-theme', () => {
    const { theme } = useTheme();
    const hour = new Date().getHours();
    const expected = hour >= 6 && hour < 18 ? 'day' : 'night';
    expect(theme.value).toBe(expected);
    expect(document.documentElement.getAttribute('data-theme')).toBe(expected);
  });

  it('钉死 night 后 data-theme 即翻面，再 cycle 回 auto', () => {
    const { theme, mode, cycle } = useTheme();
    cycle(); // auto → day
    cycle(); // day → night
    expect(theme.value).toBe('night');
    expect(document.documentElement.getAttribute('data-theme')).toBe('night');
    expect(mode.value).toBe('night');
    cycle(); // night → auto
    expect(mode.value).toBe('auto');
  });

  it('两次 useTheme 共享同一状态', () => {
    const a = useTheme();
    const b = useTheme();
    a.cycle();
    expect(b.mode.value).toBe('day');
  });
});
```

- [ ] **Step 4.2: 跑测试确认失败**

Run: `npx vitest run tests/unit/useTheme.spec.js`
Expected: FAIL — 模块不存在

- [ ] **Step 4.3: 实现 useTheme.js**

创建 `src/theme/useTheme.js`：

```js
import { ref, readonly } from 'vue';
import { createThemeController, readMode, AUTO } from './engine';

let controller = null;
const theme = ref('day');
const mode = ref(AUTO);

export function ensureTheme() {
  if (controller) return;
  controller = createThemeController();
  theme.value = controller.theme();
  mode.value = controller.mode();
  controller.onChange((t) => {
    theme.value = t;
  });
}

export function useTheme() {
  ensureTheme();
  return {
    theme: readonly(theme),
    mode: readonly(mode),
    cycle() {
      mode.value = controller.cycle();
      theme.value = controller.theme();
    },
  };
}

export function __resetThemeForTest() {
  if (controller) controller.destroy();
  controller = null;
  theme.value = 'day';
  mode.value = AUTO;
}
```

- [ ] **Step 4.4: 跑测试确认通过**

Run: `npx vitest run tests/unit/useTheme.spec.js`
Expected: PASS（3 tests）

- [ ] **Step 4.5: 创建 global.css**

创建 `src/theme/global.css`：

```css
/* 子午 Meridian · 全局基线（依赖 tokens.css 先行加载） */
*,
*::before,
*::after {
  box-sizing: border-box;
}

html,
body {
  margin: 0;
  padding: 0;
}

body {
  background: var(--surface);
  color: var(--ink);
  font-family: var(--font-body);
  font-size: var(--fs-lead);
  line-height: 1.6;
  -webkit-font-smoothing: antialiased;
}

h1,
h2,
h3 {
  font-family: var(--font-display);
  color: var(--ink);
  font-weight: 700;
}

a {
  color: inherit;
}

button,
input,
select,
textarea {
  font: inherit;
  color: inherit;
}

.num,
table td {
  font-variant-numeric: tabular-nums;
}

/* 涨跌语义（spec §4.2：全站唯一语法，▲▼ 由模板文本负责） */
.up {
  font-weight: 700;
  color: var(--ink);
}

.down {
  color: var(--ink-2);
}

.flat {
  color: var(--ink-3);
}

::selection {
  background: var(--ink);
  color: var(--surface);
}

:focus-visible {
  outline: 2px solid var(--canvas);
  outline-offset: 2px;
}

/* 空态/错误占位（spec §8 统一样式） */
.empty-block,
.error-block {
  border: 1px solid var(--hairline);
  color: var(--ink-2);
  background: var(--surface);
  padding: var(--sp-3);
  font-size: var(--fs-body);
}

.error-block {
  font-weight: 700;
  color: var(--ink);
}
```

- [ ] **Step 4.6: 接线 main.js（全文替换为）**

```js
import { createApp } from 'vue';
import App from './App.vue';
import router from './router';
import './theme/tokens.css';
import './theme/global.css';
import { ensureTheme } from './theme/useTheme';

ensureTheme();

const app = createApp(App);
app.use(router);
app.mount('#app');
```

- [ ] **Step 4.7: 全量单测回归**

Run: `npx vitest run`
Expected: 全部 spec（既有 6 + 新增 3）PASS

- [ ] **Step 4.8: 提交**

```bash
git add src/theme/global.css src/theme/useTheme.js src/main.js tests/unit/useTheme.spec.js
git commit -m "feat(theme): global.css 基线、useTheme 单例、main.js 接线双主题令牌

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 5: index.html 防闪烁首帧脚本 + 移除 Tailwind CDN

**Files:**
- Modify: `public/index.html`（L8 标题保持到计划 4 再改；删 L9–10；head 内加内联脚本）

- [ ] **Step 5.1: 修改 index.html**

删除这两行（原 L9–10）：

```html
    <!-- Tailwind CSS via CDN，用于ETF驾驶舱等卡片布局 -->
    <script src="https://cdn.tailwindcss.com"></script>
```

在 `<link rel="icon" ...>` 与 `<title>` 之间插入（必须在 `config.js` 与 Vue bundle 之前）：

```html
    <script>
      /* 防闪烁：Vue 挂载前按「存储模式+时钟」写好首帧主题（与 src/theme/engine.js 规则一致） */
      (function () {
        var mode = 'auto';
        try {
          var v = window.localStorage.getItem('meridian.theme');
          if (v === 'day' || v === 'night' || v === 'auto') mode = v;
        } catch (e) { /* 存储不可用：按 auto 处理 */ }
        var hour = new Date().getHours();
        var theme = mode === 'day' ? 'day' : mode === 'night' ? 'night' : (hour >= 6 && hour < 18 ? 'day' : 'night');
        document.documentElement.setAttribute('data-theme', theme);
        document.documentElement.style.colorScheme = theme === 'day' ? 'light' : 'dark';
      })();
    </script>
```

- [ ] **Step 5.2: 构建并验证产物**

Run: `npm run build`
Expected: 构建成功

Run: `grep -c "tailwindcss" dist/index.html || true`
Expected: `0`

Run: `grep -c "meridian.theme" dist/index.html`
Expected: `1`

- [ ] **Step 5.3: 全量单测回归**

Run: `npx vitest run`
Expected: 全部 PASS

- [ ] **Step 5.4: 提交**

```bash
git add public/index.html
git commit -m "feat(theme): 防闪烁首帧主题脚本；移除未使用的 Tailwind CDN

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 6: 浏览器人工冒烟（双主题 + 开关语义）

**Files:** 无代码改动（发现问题回到对应 Task 修复后重跑）

- [ ] **Step 6.1: 起 dev server**

Run: `npm run serve`（后台），浏览器开 http://localhost:8080 （端口以输出为准）

- [ ] **Step 6.2: 冒烟清单（控制台无报错）**

1. 白昼下整页渲染正常（此刻 06–18 点应见纸白底、无闪烁；其余时段应墨黑底）
2. 控制台执行 `localStorage.setItem('meridian.theme','night')` 后刷新 → 墨黑底且首帧即黑（无白闪）
3. 手动改系统时钟到 23:00（模式为 auto 时）等 1 分钟或切走再切回标签页 → 页面自动翻面
4. `localStorage.setItem('meridian.theme','坏值')` 刷新 → 按 auto 正常运行
5. `npm run lint` 无新增 error

- [ ] **Step 6.3: 收尾提交（仅当冒烟产生修复时）**

```bash
git add -A
git commit -m "fix(theme): 冒烟修复

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

## 交接给计划 2 的接口承诺

- `useTheme()` → `{ theme, mode, cycle }`（计划 2 的报头 ☀/☾ 按钮直接消费；图表在计划 3 用 `ensureTheme` 同文件可加 `onChange` 导出）
- 全部令牌名与值见 `src/theme/tokens.css`；共用类 `.up/.down/.flat/.empty-block/.error-block` 见 `src/theme/global.css`
- `<html data-theme>` 由 index.html 首帧脚本 + 引擎双保

---

## 计划 2 执行台账

> 计划 2（报头/六板块/概览头版/守卫/⌘K）历轮审查沉淀的「记台账/移交计划 3」残留，逐条供计划 3 消化。代码类扫尾已在计划 2 收口批完成（openPalette 焦点捕获收口、IME 守卫、App 全局键测试）。

1. **`theme/legacy-vars.css` = 过渡彩色豁免**（accent 系 day/night 色值）：计划 3 换肤后连同 `main.js` 引用、`tests/unit/themeBridge.spec.js` 一并删除。过渡期注意（终审 M1）：`themeBridge.spec` 未机械钉住 `main.js` 的 tokens→global→legacy 引入顺序（顺序敏感仅靠注释），过渡期若动 `main.js` 需人工守序。 —— ✅ 计划 3 任务 10 消化
2. **旧页硬编码高度与新报头失配**：实测 grep 命中 ResearchNotebook.vue:505,677、VibeResearch.vue:93 的 `calc(100vh - *)`，StrategyBatch.vue:897 为 `max-height: calc(100vh - 80px)`；`/reports` 经 grep 无此模式（终审 M2 勘正）。`/research` `/vibe` `/batch` 列入冒烟目检项，计划 3 换肤时根治（统一走布局变量），以届时 grep 实测为准。 —— ✅ 计划 3 任务 1-7 各自 100vh 步消化
3. **aria-current 缺口**：嵌套路由板块链接、页签 `is-current` 均未输出 `aria-current`——计划 3 a11y 批补。 —— ✅ 计划 3 任务 1 消化
4. **MastHead 是全仓唯一 `setup()` 组件**（因消费 useTheme readonly ref 所致），与其余 Options API 组件风格不一致——记档，计划 3 如有统一化契机再议。 —— 不改(记档)
5. **API 归位**：`fetchBundleStatus`/`isBundleReady` 应归 `src/api/system.js`；`ExperimentalFeatures` 内的本地 `isBundleReady` 去重。 —— ✅ 计划 3 任务 2 消化
6. **⌘K 面板增强批**（全局 a11y 批一起做）：徽标平台感知（Windows/Linux 显示 Ctrl+K）、hint 展示层中文化（hint 兼做检索面——只动展示、别动匹配逻辑）、hover 同步 selectedIndex、面板 focus trap/inert。 —— ✅ 计划 3 任务 2 消化
7. **OverviewHome 低优先**：`todayLabel` 跨午夜陈旧（页面不刷新则日期不更新）；`strategyTotal || 0` 仅在「成功响应缺 total 字段」时塌缩为 0（API 失败路径已置 null 显「—」，终审 M3 勘正），仍属真零/缺省混同的低优先项。 —— ✅ 计划 3 任务 2 消化
8. **部署红线不变**：计划 3 换肤完成前本分支禁部署生产；过渡期若必须部署，先钉 `localStorage['meridian.theme'] = 'day'` 规避夜间闪烁面。 —— 红线延续计划 4
9. **宽屏适配统一原则**（用户 2026-12-18 冒烟反馈，2K 笔记本 + 4K 显示器）：页面容器一律居中流式，禁定宽窄容器贴左。头版已改 `max-width:1600px + margin:0 auto`、区块 ≥1200px 双列（72c9603）；计划 3 换肤每个页面时按此原则处理其定宽/居中问题。 —— ✅ 计划 3 任务 3-7 协议第 5 步消化
