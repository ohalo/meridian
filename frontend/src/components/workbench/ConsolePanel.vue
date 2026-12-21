<template>
  <div class="console-panel">
    <div class="output-toolbar">
      <button class="row-action" type="button" :disabled="!lastRunId || loadingLog" @click="$emit('fetch')">
        {{ loadingLog ? '拉取中...' : '拉取日志' }}
      </button>
      <button class="row-action" type="button" @click="$emit('clear')">清空</button>
    </div>
    <pre ref="logEl" class="log">{{ outputText }}</pre>
  </div>
</template>

<script>
export default {
  name: 'ConsolePanel',
  props: {
    outputText: {
      type: String,
      default: ''
    },
    loadingLog: {
      type: Boolean,
      default: false
    },
    lastRunId: {
      type: String,
      default: ''
    }
  },
  emits: ['fetch', 'clear'],
  watch: {
    // 自动跟随策略（IDE 式简单启发）：贴近底部（阈值 40px）或内容有增长才滚到底；置空（clear 后）不滚，不监听 scroll 事件
    outputText(next, prev) {
      const grew = next.length > prev.length;
      this.$nextTick(() => {
        const el = this.$refs.logEl;
        if (!el || !next) return; // 置空后不滚
        if (grew || el.scrollHeight - el.scrollTop - el.clientHeight < 40) {
          el.scrollTop = el.scrollHeight;
        }
      });
    }
  }
};
</script>

<style scoped>
.console-panel {
  display: flex;
  flex-direction: column;
  min-height: 0;
}

.output-toolbar {
  display: flex;
  gap: var(--sp-2);
  margin-bottom: var(--sp-2);
}

/* 操作文字链接（正典 Z4 转录）：常态 ink 600、hover accent */
.row-action {
  border: none;
  background: none;
  padding: 2px 4px;
  cursor: pointer;
  font: inherit;
  font-weight: 600;
  color: var(--ink);
  border-bottom: 1px solid var(--hairline);
}

.row-action:hover:not(:disabled) {
  color: var(--accent);
  border-bottom-color: var(--accent);
}

.row-action:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

.log {
  margin: 0;
  flex: 1;
  min-height: 0;
  overflow: auto;
  white-space: pre-wrap;
  word-break: break-word;
  font-family: var(--font-mono);
  font-size: var(--fs-body);
  line-height: 1.5;
  background: var(--canvas);
  color: var(--surface);
  border-radius: var(--radius-ctl);
  padding: var(--sp-2) var(--sp-3);
}
</style>