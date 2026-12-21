<template>
  <div class="modal-mask" @click.self="$emit('close')">
    <div class="modal-panel">
      <div class="modal-header">
        <div class="header-title">
          <h3>运行日志</h3>
          <span v-if="run && run.name" class="run-name" :title="run.name">{{ run.name }}</span>
          <span v-if="run" class="status-badge" :class="run.status">{{ statusLabel }}</span>
        </div>
        <div class="header-actions">
          <label class="auto-label">
            <input type="checkbox" v-model="autoRefresh"> 自动刷新
          </label>
          <button class="btn btn-mini" :disabled="loading" @click="fetchLog()">
            {{ loading ? '加载中...' : '刷新' }}
          </button>
          <button class="modal-close" @click="$emit('close')">×</button>
        </div>
      </div>

      <div v-if="error" class="inline-error">{{ error }}</div>

      <div v-if="run && run.status === 'failed' && run.error_message" class="error-box">
        <strong>错误摘要：</strong>
        <pre>{{ run.error_message }}</pre>
      </div>

      <div class="log-meta">
        <span v-if="meta.truncated">（仅显示尾部 {{ Math.round(meta.size / 1024) }}KB 中的最后 512KB）</span>
        <span v-else-if="meta.exists">共 {{ formatSize(meta.size) }}</span>
        <span v-if="meta.log_path" class="log-path" :title="meta.log_path">{{ meta.log_path }}</span>
        <span v-if="!meta.exists && !error">日志文件不存在（任务可能未真正启动）</span>
      </div>

      <pre ref="logPre" class="log-content">{{ content || (loading ? '加载中…' : '') }}</pre>
    </div>
  </div>
</template>

<script>
import { getRunLog } from '@/api/batch';

export default {
  name: 'BatchRunLogModal',
  props: {
    run: { type: Object, required: true }
  },
  emits: ['close'],
  data() {
    return {
      loading: false,
      error: '',
      content: '',
      meta: {},
      autoRefresh: true,
      pollTimer: null
    };
  },
  computed: {
    statusLabel() {
      return { success: '成功', failed: '失败', running: '执行中', pending: '排队', no_trade: '零成交' }[this.run.status] || this.run.status;
    }
  },
  mounted() {
    this.fetchLog();
    this.syncPolling();
  },
  watch: {
    autoRefresh() {
      this.syncPolling();
    },
    'run.status'(val, old) {
      if (val !== old) this.syncPolling();
      if (val !== 'running') this.fetchLog();
    }
  },
  beforeUnmount() {
    this.stopPolling();
  },
  methods: {
    async fetchLog(silent = false) {
      if (!silent) this.loading = true;
      this.error = '';
      try {
        const res = await getRunLog(this.run.id);
        this.content = res.content || '';
        this.meta = res;
        this.$nextTick(() => this.scrollToBottom());
      } catch (e) {
        const data = e && e.response && e.response.data;
        this.error = (data && data.error) || (e && e.message) || '日志加载失败';
      } finally {
        this.loading = false;
      }
    },
    scrollToBottom() {
      const pre = this.$refs.logPre;
      if (pre) pre.scrollTop = pre.scrollHeight;
    },
    syncPolling() {
      this.stopPolling();
      if (!this.autoRefresh) return;
      if (this.run.status !== 'running') return;
      this.pollTimer = setInterval(() => {
        this.fetchLog(true);
      }, 3000);
    },
    stopPolling() {
      if (this.pollTimer) {
        clearInterval(this.pollTimer);
        this.pollTimer = null;
      }
    },
    formatSize(bytes) {
      if (!bytes) return '0 B';
      if (bytes < 1024) return `${bytes} B`;
      if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
      return `${(bytes / 1024 / 1024).toFixed(2)} MB`;
    }
  }
};
</script>

<style scoped>
.modal-mask {
  position: fixed;
  inset: 0;
  background: var(--overlay);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 1000;
}

.modal-panel {
  background: var(--surface);
  border: 1px solid var(--hairline);
  border-radius: var(--radius-ctl);
  width: 900px;
  max-width: calc(100vw - var(--sp-6));
  height: 80vh;
  max-height: calc(100vh - var(--modal-inset-y));
  display: flex;
  flex-direction: column;
}

.modal-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 12px 16px;
  border-bottom: 1px solid var(--hairline);
  flex-shrink: 0;
}

.header-title {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.header-title h3 { margin: 0; font-size: 14px; font-weight: 600; flex-shrink: 0; }

.run-name {
  font-size: 12px;
  color: var(--ink-2);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.header-actions { display: flex; align-items: center; gap: 10px; flex-shrink: 0; }

.auto-label {
  display: flex;
  align-items: center;
  gap: 4px;
  font-size: 11px;
  color: var(--ink-2);
  cursor: pointer;
}

.modal-close {
  border: none;
  background: none;
  font-size: 20px;
  cursor: pointer;
  color: var(--ink-2);
  line-height: 1;
}

.inline-error {
  margin: 10px 16px 0;
  border: 1px solid var(--hairline);
  color: var(--danger);
  font-weight: 700;
  padding: 8px 12px;
  border-radius: var(--radius-ctl);
  font-size: 12px;
  flex-shrink: 0;
}

.inline-error::before { content: '✕ '; }

.error-box {
  margin: 10px 16px 0;
  border: 1px solid var(--hairline);
  border-radius: var(--radius-ctl);
  padding: 8px 12px;
  font-size: 11px;
  color: var(--ink-2);
  flex-shrink: 0;
  max-height: 160px;
  overflow: auto;
}

.error-box pre {
  margin: 4px 0 0;
  white-space: pre-wrap;
  word-break: break-all;
  font-family: Consolas, 'Courier New', monospace;
  font-size: 11px;
}

.log-meta {
  padding: 6px 16px;
  font-size: 11px;
  color: var(--ink-3);
  display: flex;
  gap: 10px;
  align-items: baseline;
  flex-shrink: 0;
}

.log-path {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--ink-3);
}

.log-content {
  flex: 1;
  margin: 0 16px 16px;
  padding: 12px;
  background: var(--canvas);
  color: var(--surface);
  border-radius: var(--radius-ctl);
  overflow: auto;
  font-family: Consolas, 'Courier New', monospace;
  font-size: 12px;
  line-height: 1.5;
  white-space: pre-wrap;
  word-break: break-all;
  min-height: 0;
}

.status-badge {
  display: inline-block;
  padding: 1px 8px;
  border-radius: var(--radius-ctl);
  font-size: 11px;
  flex-shrink: 0;
}

.status-badge.success { color: var(--ink-2); }
.status-badge.failed { color: var(--danger); font-weight: 700; }
.status-badge.failed::before { content: '✕ '; }
.status-badge.running { color: var(--accent); font-weight: 700; }
.status-badge.pending { color: var(--ink-3); }
.status-badge.no_trade { color: var(--ink-3); }

.btn-mini {
  padding: 3px 8px;
  font-size: 11px;
  border: 1px solid var(--hairline);
  border-radius: var(--radius-ctl);
  background: var(--surface);
  cursor: pointer;
}

.btn-mini:disabled { opacity: 0.5; cursor: not-allowed; }
</style>