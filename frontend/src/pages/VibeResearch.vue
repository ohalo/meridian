<template>
  <div class="vibe-page">
    <div class="page-container">
      <header class="page-mast doc-mast">
        <div class="sec-id">
          <p class="sec-eyebrow">Research · 研究</p>
          <h2 class="doc-title">AI 研究</h2>
          <p class="doc-meta">vibe-trading · LLM 多智能体研究台 · {{ vibeBase }}</p>
        </div>
        <div class="sec-actions">
          <div class="tool-row">
            <input
              v-model="draftBase"
              class="text-input vibe-url-input"
              type="text"
              spellcheck="false"
              placeholder="http://localhost:8899"
              @keyup.enter="applyBase"
            />
            <button class="btn btn-secondary btn-quiet" type="button"
                    :disabled="!draftBase.trim()" @click="applyBase">应用地址</button>
            <button class="btn btn-secondary btn-quiet" type="button" @click="reload">刷新</button>
            <a class="btn btn-secondary btn-quiet" :href="vibeBase" target="_blank"
               rel="noopener noreferrer">新窗口</a>
          </div>
        </div>
      </header>
      <!-- W3-D 新增：生效状态条（地址/来源/iframe 载入态）。本页 data 仅
           vibeBase/draftBase/frameKey 三键、无任何会话数据——「会话侧栏」
           判砍（无数据支撑，禁造假）；此条只呈现已有 state 的可解释性。 -->
      <div class="vibe-statusbar" role="status">
        <span class="status-seg"><i>生效地址</i>{{ vibeBase }}</span>
        <span class="status-seg"><i>来源</i>{{ baseSource }}</span>
        <span class="status-seg" :title="frameStateHint"><i>iframe</i>{{ frameStateLabel }}</span>
        <span v-if="draftPending" class="status-seg pending">草稿未应用</span>
      </div>
      <!-- W3-D 新增：iframe 失败兜底呈现（X-Frame-Options 拒绝内嵌时引导新窗口） -->
      <div v-if="frameState === 'error'" class="vibe-frame-fallback" role="alert">
        iframe 载入失败——若目标站点以 X-Frame-Options 拒绝内嵌，请用「新窗口」打开。
      </div>
      <div class="vibe-frame-wrap">
        <iframe
          v-if="vibeBase"
          :key="frameKey"
          :src="vibeBase"
          class="vibe-frame"
          title="vibe-trading"
          referrerpolicy="no-referrer"
          @load="onFrameLoad"
          @error="onFrameError"
        ></iframe>
        <div v-else class="vibe-empty">
          未配置 vibe-trading 地址（默认 http://localhost:8899）
        </div>
      </div>
    </div>
  </div>
</template>

<script>
// vibe-trading 入口（集成通道 A）：iframe 嵌入 + 可配置地址。
// 地址优先级：localStorage（页面内改）> public/config.js 运行时配置
// （window.__APP_CONFIG__.VIBE_BASE_URL）> 构建时 VUE_APP_VIBE_BASE > 默认。
// 注：若 vibe UI 设置了 X-Frame-Options 导致 iframe 被拒，用「新窗口」兜底；
// 深度集成（原生聊天面板 + SSE）走 /api/vibe/* 代理（二期）。
const LS_KEY = 'vibe_base_url';

function resolveDefaultBase() {
  const runtime =
    typeof window !== 'undefined' &&
    window.__APP_CONFIG__ &&
    window.__APP_CONFIG__.VIBE_BASE_URL;
  const env = process.env.VUE_APP_VIBE_BASE || '';
  return String(runtime || env || 'http://localhost:8899').replace(/\/+$/, '');
}

// W3-D 新增（纯呈现）：地址来源标签解析——与 resolveDefaultBase 同一优先级链
function resolveBaseSource() {
  try {
    if (window.localStorage.getItem(LS_KEY)) return '页面覆写（localStorage）';
  } catch (e) { /* 隐私模式等场景忽略 */ }
  if (
    typeof window !== 'undefined' &&
    window.__APP_CONFIG__ &&
    window.__APP_CONFIG__.VIBE_BASE_URL
  ) {
    return '运行时配置（window.__APP_CONFIG__）';
  }
  if (process.env.VUE_APP_VIBE_BASE) return '构建环境变量（VUE_APP_VIBE_BASE）';
  return '内置默认';
}

export default {
  name: 'VibeResearch',
  data() {
    let stored = '';
    try {
      stored = window.localStorage.getItem(LS_KEY) || '';
    } catch (e) { /* 隐私模式等场景忽略 */ }
    const base = stored || resolveDefaultBase();
    return {
      vibeBase: base,
      draftBase: base,
      frameKey: Date.now(),
      frameState: 'loading',
      // W3-D 新增 data 键：地址来源标签（localStorage 覆写 > 运行时配置 >
      // 构建 env > 内置默认）。localStorage 非响应式，故以 data 承载、
      // applyBase 落盘后同步刷新。
      baseSource: resolveBaseSource(),
    };
  },
  computed: {
    // 草稿与生效地址不一致时诚实提示「未应用」（applyBase 同款归一口径）
    draftPending() {
      const next = this.draftBase.trim().replace(/\/+$/, '');
      return Boolean(next) && next !== this.vibeBase;
    },
    frameStateLabel() {
      // 「无载入错误」而非「已载入」：浏览器对 X-Frame-Options 拒绝内嵌的 iframe
      // 通常仍触发 load 而非 error，故 load 只能证明「未报载入错误」，不能证明可见
      return { loading: '载入中', loaded: '无载入错误', error: '载入失败' }[this.frameState] || this.frameState;
    },
    frameStateHint() {
      const map = {
        loading: '正在载入内嵌页面',
        loaded: 'iframe 未报载入错误。若画面空白，多为目标站点以 X-Frame-Options '
          + '拒绝内嵌——请用右上「新窗口」打开',
        error: 'iframe 报载入错误——请用右上「新窗口」打开'
      };
      return map[this.frameState] || '';
    },
  },
  watch: {
    // 换框（应用地址/刷新）即重置载入态，防旧 frame 的状态残留
    frameKey() {
      this.frameState = 'loading';
    },
    vibeBase() {
      this.frameState = 'loading';
      // W3-D：生效地址变化（applyBase 已同步落盘 localStorage）后重解析来源，
      // 既有方法体零改动——来源刷新走本 watch，不碰 applyBase。
      this.baseSource = resolveBaseSource();
    },
  },
  methods: {
    applyBase() {
      const next = this.draftBase.trim().replace(/\/+$/, '');
      if (!next) return;
      this.vibeBase = next;
      this.frameKey = Date.now();
      try {
        window.localStorage.setItem(LS_KEY, next);
      } catch (e) { /* ignore */ }
    },
    reload() {
      this.frameKey = Date.now();
    },
    onFrameLoad() {
      this.frameState = 'loaded';
    },
    onFrameError() {
      this.frameState = 'error';
    },
  },
};
</script>

<style scoped>
.vibe-page {
  display: flex;
  flex-direction: column;
  /* 打磨批（偏差 7 批二遗留）：再减 32px = .app-main padding(sp-3×2)，消页面溢出滚动残量 */
  height: calc(100vh - var(--mast-tabs-h) - 32px);
  background: var(--surface-2);
}
/* 文档语法报头：eyebrow→大标→mono 元信息行（Z1 2px rule 下沿保留） */
.doc-mast {
  background: var(--surface);
}
.sec-eyebrow {
  margin: 0; font-family: var(--font-mono); font-size: 10px; letter-spacing: 0.18em;
  text-transform: uppercase; color: var(--ink-3);
}
.doc-title { margin: 2px 0 0; font-size: var(--fs-title); font-weight: 700; color: var(--ink); }
.doc-meta { margin: 4px 0 0; font-family: var(--font-mono); font-size: 11px; color: var(--ink-3); }
.sec-actions { display: flex; flex-direction: column; align-items: flex-end; gap: var(--sp-2); }
/* tool-row 容纳输入框+按钮混排：垂直居中（正典按钮排的 stretch 语义不变） */
.tool-row { display: flex; align-items: center; gap: var(--sp-1); }

.text-input {
  width: 100%;
  border: 1px solid var(--hairline);
  border-radius: var(--radius-ctl);
  padding: 6px 8px;
  font-size: 12px;
  color: var(--ink);
  background: var(--surface);
  transition: border-color 0.15s ease;
}

.text-input:hover {
  border-color: var(--ink-3);
}

.text-input:focus:not(:focus-visible) {
  outline: none;
  border-color: var(--accent);
}

/* URL 地址输入：正典 text-input 基语法 + 定宽（替换旧 vibe-url-input 自绘边框） */
.vibe-url-input { width: 260px; }

.btn {
  border: 1px solid var(--hairline);
  background: var(--surface);
  color: var(--ink);
  padding: 6px 12px;
  border-radius: var(--radius-ctl);
  cursor: pointer;
  font-size: 12px;
  font-weight: 500;
  transition: background-color 0.15s ease, border-color 0.15s ease, color 0.15s ease;
}

.btn:hover:not(:disabled) {
  border-color: var(--ink-3);
  background: var(--surface-2);
}

.btn:active:not(:disabled) {
  background: var(--surface-2);
}

.btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.btn-secondary {
  background: var(--surface);
}

/* 次操作降档：透明底+hairline，hover 走 accent 语法（与 .btn-secondary 基语法一致，仅默认更静） */
.btn-quiet { background: transparent; border-color: var(--hairline); }
.btn-quiet:hover:not(:disabled) { border-color: var(--accent); color: var(--accent); }

/* 操作组内链接形态（新窗口）：无下划线，形态继承 .btn */
a.btn {
  text-decoration: none;
  display: inline-block;
}
.vibe-frame-wrap {
  flex: 1;
  min-height: 0;
}
/* W3-D 生效状态条：编辑式 mono 行（短标签左/值右），长值单行 ellipsis */
.vibe-statusbar {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: var(--sp-3);
  padding: var(--sp-1) var(--sp-3);
  border-bottom: 1px solid var(--hairline);
  background: var(--surface);
  font-family: var(--font-mono);
  font-size: var(--fs-meta);
  color: var(--ink-2);
}
.status-seg {
  max-width: 420px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.status-seg i {
  font-style: normal;
  letter-spacing: 0.12em;
  color: var(--ink-3);
  margin-right: var(--sp-1);
}
.status-seg.pending { color: var(--warn); font-weight: 600; }
/* iframe 失败兜底提示（danger 纪律；新窗口为既有兜底动作，不造新跳转） */
.vibe-frame-fallback {
  padding: var(--sp-2) var(--sp-3);
  border-bottom: 1px solid var(--hairline);
  background: var(--surface);
  color: var(--danger);
  font-size: var(--fs-body);
}
.vibe-frame {
  width: 100%;
  height: 100%;
  border: 0;
  display: block;
  background: var(--surface);
}
.vibe-empty {
  display: flex;
  align-items: center;
  justify-content: center;
  height: 100%;
  color: var(--ink-2);
  font-size: 14px;
}
</style>
