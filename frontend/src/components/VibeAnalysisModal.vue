<template>
  <div class="va-overlay" @click.self="$emit('close')">
    <div class="va-panel">
      <div class="va-head">
        <div class="va-title">
          AI 诊断
          <span class="va-sub">{{ run.name }}</span>
        </div>
        <div class="va-head-right">
          <span v-if="turnStatus" class="va-status" :class="turnStatusClass">
            {{ statusLabel }}
          </span>
          <button class="va-close" @click="$emit('close')">✕</button>
        </div>
      </div>
      <div class="va-body" ref="body">
        <div v-if="error" class="va-error">⚠ {{ error }}</div>
        <div v-if="!items.length && !error" class="va-hint">
          正在把回测上下文交给 vibe-trading 智能体…
        </div>
        <div v-for="(it, i) in visibleItems" :key="i" class="va-item"
             :class="it.type">
          <div v-if="it.type === 'assistant' && it.content" class="va-md"
               v-html="renderMd(it.content)"></div>
          <div v-else-if="it.type && it.type.indexOf('tool') >= 0"
               class="va-tool">
            <span class="va-tool-name">{{ toolName(it) }}</span>
            <span class="va-tool-brief">{{ toolBrief(it) }}</span>
          </div>
          <div v-else-if="it.type === 'turn_end' && it.status !== 'completed'"
               class="va-error">
            终止状态：{{ it.status }}{{ it.error ? ' — ' + it.error : '' }}
          </div>
        </div>
      </div>
      <div class="va-foot">
        <span class="va-foot-hint">
          完整研究过程可在 vibe-trading 中查看
        </span>
        <a class="va-link" href="http://localhost:8899" target="_blank"
           rel="noopener noreferrer">打开 vibe-trading ↗</a>
        <button class="va-btn" @click="$emit('close')">关闭</button>
      </div>
    </div>
  </div>
</template>

<script>
import { marked } from 'marked';
import { sanitizeHtml, escapeHtml } from '@/utils/sanitize';
import { analyzeFailure, vibeThread } from '@/api/vibe';

// 项目 markdown 渲染惯例：软换行（breaks）+ GitHub 风格表格/删除线（gfm）
marked.setOptions({ breaks: true, gfm: true });

// AI 诊断 Modal（C2 通道）：把单条回测记录（含错误上下文）交给
// vibe-trading 智能体，轮询会话线程回显诊断过程与结论。
// agent 输出为 markdown（标题/表格/代码块），用 marked 渲染。
export default {
  name: 'VibeAnalysisModal',
  props: {
    run: { type: Object, required: true },
  },
  emits: ['close'],
  data() {
    return {
      sessionId: '',
      items: [],
      turnStatus: '',
      error: '',
      timer: null,
      started: false,
    };
  },
  computed: {
    visibleItems() {
      // 只渲染对用户有意义的条目（助手文本/工具调用/终止态）
      return this.items.filter((it) =>
        it.type === 'assistant' || it.type === 'turn_end'
        || String(it.type || '').indexOf('tool') >= 0);
    },
    statusLabel() {
      return { completed: '诊断完成', failed: '诊断失败',
               running: '诊断中…' }[this.turnStatus] || this.turnStatus;
    },
    turnStatusClass() {
      return this.turnStatus === 'completed' ? 'ok'
        : this.turnStatus === 'failed' ? 'bad' : 'run';
    },
  },
  mounted() {
    this.start();
  },
  beforeUnmount() {
    if (this.timer) clearInterval(this.timer);
  },
  methods: {
    renderMd(text) {
      const raw = String(text || '');
      try {
        // agent 输出为不可信内容——marked 产物必须过 sanitizeHtml 再 v-html
        return sanitizeHtml(marked.parse(raw));
      } catch (e) {
        // 解析失败退化为转义纯文本（不裸插 v-html）
        return escapeHtml(raw).replace(/\n/g, '<br>');
      }
    },
    async start() {
      if (this.started) return;
      this.started = true;
      try {
        const res = await analyzeFailure(this.run.id);
        if (!res.ok) throw new Error(res.error || '触发失败');
        this.sessionId = res.session_id;
        this.turnStatus = 'running';
        this.timer = setInterval(this.poll, 5000);
        this.poll();
      } catch (e) {
        this.error = this.extractErr(e);
      }
    },
    async poll() {
      if (!this.sessionId) return;
      try {
        const res = await vibeThread(this.sessionId);
        const data = res.data || {};
        this.items = data.items || [];
        const ends = this.items.filter((it) => it.type === 'turn_end');
        if (ends.length) {
          this.turnStatus = ends[ends.length - 1].status || '';
          if (this.timer) { clearInterval(this.timer); this.timer = null; }
        }
        this.$nextTick(() => {
          const el = this.$refs.body;
          if (el) el.scrollTop = el.scrollHeight;
        });
      } catch (e) {
        this.error = this.extractErr(e);
        if (this.timer) { clearInterval(this.timer); this.timer = null; }
      }
    },
    toolName(it) {
      return it.name || it.tool || it.type || '工具';
    },
    toolBrief(it) {
      const raw = it.content || it.result || it.args || '';
      const text = typeof raw === 'string' ? raw : JSON.stringify(raw);
      return text.length > 120 ? text.slice(0, 120) + '…' : text;
    },
    extractErr(e) {
      const d = e && e.response && e.response.data;
      return (d && d.error && (d.error.message || d.error))
        || (e && e.message) || String(e);
    },
  },
};
</script>

<style scoped>
.va-overlay {
  position: fixed;
  inset: 0;
  background: var(--overlay);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 1000;
}
.va-panel {
  width: min(860px, 92vw);
  /* 弹窗高度非报头派生：84vh 保留 */
  max-height: 84vh;
  background: var(--surface);
  border: 1px solid var(--hairline);
  border-radius: var(--radius-ctl);
  display: flex;
  flex-direction: column;
}
.va-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 12px 16px;
  border-bottom: 1px solid var(--hairline);
}
.va-title { font-weight: 600; color: var(--ink); }
.va-sub { font-weight: 400; color: var(--ink-2); font-size: 13px; margin-left: 8px; }
.va-head-right { display: flex; align-items: center; gap: 10px; }
/* 状态徽章：删底留字，走状态语法（完成 400 ink-2 禁绿 / 失败 700 danger+✕ / 诊断中 700 accent） */
.va-status { font-size: 12px; padding: 2px 8px; border-radius: var(--radius-ctl); }
.va-status.ok { color: var(--ink-2); }
.va-status.bad { color: var(--danger); font-weight: 700; }
.va-status.bad::before { content: '✕ '; }
.va-status.run { color: var(--accent); font-weight: 700; }
.va-close {
  border: none; background: none; font-size: 16px;
  cursor: pointer; color: var(--ink-2);
}
.va-body {
  flex: 1;
  overflow-y: auto;
  padding: 14px 16px;
  min-height: 240px;
}
.va-hint { color: var(--ink-2); font-size: 13px; }
/* 错误行 = 700 danger（错误族统一，同 toast.error/inline-error）；符号 ⚠ 由模板提供，不叠加 CSS ✕（避免「✕ ⚠」双符号） */
.va-error { color: var(--danger); font-weight: 700; font-size: 13px; margin: 6px 0; }
.va-item { margin-bottom: 10px; }
.va-md {
  font-size: 13.5px;
  line-height: 1.65;
  color: var(--ink);
  background: var(--surface-2);
  border: 1px solid var(--hairline);
  border-radius: var(--radius-ctl);
  padding: 10px 14px;
  word-break: break-word;
}
.va-md :deep(h1), .va-md :deep(h2),
.va-md :deep(h3), .va-md :deep(h4) {
  margin: 12px 0 6px;
  font-weight: 600;
  color: var(--ink);
}
.va-md :deep(h1) { font-size: 16px; }
.va-md :deep(h2) { font-size: 15px; }
.va-md :deep(h3) { font-size: 14px; }
.va-md :deep(h4) { font-size: 13.5px; }
.va-md :deep(p) { margin: 6px 0; }
.va-md :deep(table) {
  border-collapse: collapse;
  margin: 8px 0;
  width: 100%;
  font-size: 12.5px;
}
.va-md :deep(th), .va-md :deep(td) {
  border: 1px solid var(--hairline);
  padding: 4px 8px;
  text-align: left;
}
.va-md :deep(th) { background: var(--hairline); }
.va-md :deep(code) {
  background: var(--hairline);
  border-radius: var(--radius-ctl);
  padding: 1px 5px;
  font-size: 12.5px;
}
.va-md :deep(pre) {
  background: var(--canvas);
  color: var(--surface);
  border-radius: var(--radius-ctl);
  padding: 10px 12px;
  overflow-x: auto;
  margin: 8px 0;
}
.va-md :deep(pre code) {
  background: none;
  color: inherit;
  padding: 0;
}
.va-md :deep(blockquote) {
  border-left: 3px solid var(--hairline);
  margin: 6px 0;
  padding: 2px 10px;
  color: var(--ink-2);
}
.va-md :deep(ul), .va-md :deep(ol) {
  padding-left: 20px;
  margin: 6px 0;
}
.va-md :deep(hr) {
  border: none;
  border-top: 1px solid var(--hairline);
  margin: 10px 0;
}
.va-tool {
  font-size: 12px;
  color: var(--ink-2);
  border-left: 3px solid var(--hairline);
  padding: 2px 0 2px 10px;
}
.va-tool-name { font-weight: 600; color: var(--ink-2); margin-right: 6px; }
.va-tool-brief { word-break: break-all; }
.va-foot {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 10px 16px;
  border-top: 1px solid var(--hairline);
}
.va-foot-hint { flex: 1; color: var(--ink-3); font-size: 12px; }
/* 链接语法：accent + 下划线；hover 去线改粗 */
.va-link { font-size: 13px; color: var(--accent); text-decoration: underline; }
.va-link:hover { text-decoration: none; font-weight: 700; }
.va-btn {
  padding: 6px 14px; font-size: 13px; border: 1px solid var(--hairline);
  border-radius: var(--radius-ctl); background: var(--surface); cursor: pointer; color: var(--ink);
}
.va-btn:hover { background: var(--surface-2); }
</style>
