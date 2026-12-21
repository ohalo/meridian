<template>
  <div class="config-page">
    <!-- 报头：正典 doc 语法（eyebrow → 大字 → mono 规格行） -->
    <header class="page-mast doc-mast">
      <div class="doc-id">
        <p class="sec-eyebrow">Market Data · 数据管理</p>
        <h2 class="doc-title">下载配置</h2>
        <p class="doc-submeta mono">
          <span class="spec-seg"><i>调度</i>{{ config.enabled ? '已启用' : '已停用' }}</span>
          <span class="spec-seg" v-if="config.updated_at"><i>更新于</i>{{ formatDate(config.updated_at) }}</span>
          <span class="spec-seg"><i>任务类型</i>{{ config.task_type || '-' }}</span>
        </p>
      </div>
    </header>

    <!-- 分区锚条：定时任务 / 手动下载 -->
    <nav class="anchor-bar mono" aria-label="页面分区">
      <a class="anchor-link" href="#mdb-cron-section">定时任务</a>
      <a class="anchor-link" href="#mdb-download-section">手动下载</a>
    </nav>

    <!-- hasRunningTask 状态带：脉冲点 + 状态词（色不独载） -->
    <div class="status-band" :class="hasRunningTask ? 'band-running' : 'band-idle'" role="status">
      <span class="band-dot" :class="hasRunningTask ? 'dot-running' : 'dot-idle'"></span>
      <span class="band-text">
        {{ hasRunningTask ? '有下载任务运行中——配置与触发已锁定' : '当前空闲——配置可编辑' }}
      </span>
    </div>

    <div class="page-body">
      <section class="section" id="mdb-cron-section">
        <div class="section-header">
          <h3>定时任务配置</h3>
          <span class="meta">数据来自RQAlpha，通常每月第一个交易日后才发布当月数据包</span>
        </div>
        <div class="section-body">
          <div v-if="configLoading" class="loading-state">加载配置中...</div>
          <div v-else>
            <div class="form-section">
              <label class="checkbox-label">
                <input type="checkbox" v-model="config.enabled" class="checkbox" :disabled="hasRunningTask" />
                <span>启用定时任务</span>
              </label>
            </div>

            <div class="form-section">
              <div class="form-row">
                <div class="form-field">
                  <label class="field-label" for="mdb-cron-input">Cron 表达式</label>
                  <input
                    id="mdb-cron-input"
                    v-model="config.cron_expression"
                    type="text"
                    placeholder="0 4 3 * *"
                    class="text-input"
                    :disabled="hasRunningTask"
                  />
                  <span class="hint-text">示例: 0 4 3 * * (每月3日凌晨4点，建议不早于每月3号)</span>
                  <!-- cron 人类读：常见 5 段形直译；不中回落原文并标「自定义」 -->
                  <p class="cron-read mono">
                    <i>人类读</i>{{ cronRead.text }}<span v-if="cronRead.custom" class="custom-mark">自定义</span>
                  </p>
                </div>
                <div class="form-field">
                  <span class="field-label">任务类型</span>
                  <div class="text-display">全量下载</div>
                </div>
              </div>
            </div>

            <div class="form-actions">
              <span v-if="isDirty" class="dirty-badge">未保存更改</span>
              <button @click="saveConfigGuard" class="btn btn-primary" :disabled="saving || hasRunningTask || !isDirty">
                {{ saving ? '保存中...' : '保存配置' }}
              </button>
            </div>
          </div>
        </div>
      </section>

      <section class="section" id="mdb-download-section">
        <div class="section-header">
          <h3>手动下载</h3>
          <span class="meta">如有需要可手动触发下载</span>
        </div>
        <div class="section-body">
          <button @click="triggerFull" :disabled="hasRunningTask" class="btn btn-primary">
            {{ hasRunningTask ? '下载中...' : '开始全量下载' }}
          </button>
        </div>
      </section>
    </div>

    <ConfirmDialog
      v-if="showConfirm"
      :message="confirmMessage"
      @confirm="handleConfirm"
      @cancel="showConfirm = false"
    />

    <SuccessDialog
      v-if="showSuccess"
      :message="successMessage"
      @close="showSuccess = false"
    />

    <TaskProgress v-if="currentTaskId" :task-id="currentTaskId" @task-complete="handleTaskComplete" />
  </div>
</template>

<script>
import TaskProgress from '@/components/MarketData/TaskProgress.vue';
import ConfirmDialog from '@/components/MarketData/ConfirmDialog.vue';
import SuccessDialog from '@/components/MarketData/SuccessDialog.vue';
import axiosInstance from '@/utils/axios';

export default {
  name: 'MarketDataConfig',
  components: {
    TaskProgress,
    ConfirmDialog,
    SuccessDialog
  },
  data() {
    return {
      config: {
        enabled: true,
        cron_expression: '0 4 3 * *',
        task_type: 'full'
      },
      configLoading: true,
      saving: false,
      currentTaskId: null,
      showConfirm: false,
      confirmMessage: '',
      confirmType: null,
      hasRunningTask: false,
      showSuccess: false,
      successMessage: '',
      // —— W2-B 新增（纯 UI）：已保存快照（dirty 深比较基线） ——
      savedConfig: null
    };
  },
  computed: {
    // —— W2-B 新增（纯 UI）：dirty 标记（当前表单 vs 已保存快照深比较） ——
    isDirty() {
      if (!this.savedConfig) return false;
      return JSON.stringify(this.config) !== JSON.stringify(this.savedConfig);
    },
    // —— W2-B 新增（纯 UI）：cron 表达式人类读（覆盖 5 段常见形；不中回落原文并标自定义） ——
    cronRead() {
      const raw = String((this.config && this.config.cron_expression) || '').trim();
      const custom = { text: raw || '-', custom: true };
      const parts = raw.split(/\s+/);
      if (parts.length !== 5) return custom;
      const intOf = (s) => (/^\d+$/.test(s) ? parseInt(s, 10) : null);
      const DOW_NAMES = ['日', '一', '二', '三', '四', '五', '六'];
      const minute = intOf(parts[0]);
      const hour = intOf(parts[1]);
      if (minute === null || minute > 59 || hour === null || hour > 23) return custom;
      const hm = `${String(hour).padStart(2, '0')}:${String(minute).padStart(2, '0')}`;
      const dom = parts[2];
      const mon = parts[3];
      const dow = parts[4];
      const domV = intOf(dom);
      const monV = intOf(mon);
      let dowV = intOf(dow);
      if (dowV === 7) dowV = 0;
      if (dom === '*' && mon === '*' && dow === '*') {
        return { text: `每天 ${hm}`, custom: false };
      }
      if (domV !== null && domV >= 1 && domV <= 31 && mon === '*' && dow === '*') {
        return { text: `每月 ${domV} 日 ${hm}`, custom: false };
      }
      if (dom === '*' && mon === '*' && dowV !== null && dowV <= 6) {
        return { text: `每周${DOW_NAMES[dowV]} ${hm}`, custom: false };
      }
      if (domV !== null && domV >= 1 && domV <= 31 && monV !== null && monV >= 1 && monV <= 12 && dow === '*') {
        return { text: `每年 ${monV} 月 ${domV} 日 ${hm}`, custom: false };
      }
      return custom;
    }
  },
  watch: {
    // —— W2-B 新增：加载落定即拍快照（dirty 基线） ——
    configLoading(next) {
      if (!next) this.savedConfig = JSON.parse(JSON.stringify(this.config));
    }
  },
  mounted() {
    this.loadConfig();
    this.checkRunningTask();
  },
  methods: {
    async checkRunningTask() {
      try {
        const response = await axiosInstance.get('/api/market-data/tasks/running');
        const data = response.data;
        if (data.task && ['pending', 'running'].includes(data.task.status)) {
          this.currentTaskId = data.task.task_id;
          this.hasRunningTask = true;
        }
      } catch (err) {
        console.error('Failed to check running task:', err);
      }
    },
    async triggerFull() {
      try {
        const response = await axiosInstance.post('/api/market-data/download/full', { force: false });
        const data = response.data;

        if (data.need_confirm) {
          this.confirmMessage = data.message;
          this.confirmType = 'full';
          this.showConfirm = true;
        } else if (data.task_id) {
          this.currentTaskId = data.task_id;
          this.hasRunningTask = true;
        }
      } catch (err) {
        if (err.response && err.response.status === 409) {
          const data = (err.response && err.response.data) || {};
          alert(data.error || '已有任务正在运行');
        } else {
          alert('网络错误，请重试');
        }
      }
    },
    async handleConfirm() {
      this.showConfirm = false;

      try {
        const response = await axiosInstance.post('/api/market-data/download/full', { force: true });
        const data = response.data;
        if (data.task_id) {
          this.currentTaskId = data.task_id;
          this.hasRunningTask = true;
        }
      } catch (err) {
        alert('网络错误，请重试');
      }
    },
    handleTaskComplete(task) {
      this.currentTaskId = null;
      this.hasRunningTask = false;

      // Show result notification
      // （原此处 this.loadLogs() 是 e28a731 日志面板拆离独立页时的漏删
      // 残留——本组件已无日志面板/日志方法，任务成功即 TypeError。下载
      // 完成只需复位状态 + 提示框，本页无因下载而过期的数据要刷新。）
      if (task.status === 'success') {
        this.successMessage = '下载任务已完成';
        this.showSuccess = true;
      } else if (task.status === 'failed') {
        this.successMessage = '任务执行失败：' + (task.error || '未知错误');
        this.showSuccess = true;
      }
    },
    async loadConfig() {
      this.configLoading = true;
      try {
        const response = await axiosInstance.get('/api/market-data/cron/config');
        const data = response.data;
        // Convert enabled from integer to boolean
        this.config = {
          ...data,
          enabled: Boolean(data.enabled)
        };
      } catch (err) {
        console.error('Failed to load config:', err);
      } finally {
        this.configLoading = false;
      }
    },
    async saveConfig() {
      this.saving = true;

      try {
        await axiosInstance.put('/api/market-data/cron/config', this.config);
        alert('配置已保存');
      } catch (err) {
        if (err.response) {
          const data = err.response.data || {};
          alert(data.error || '保存失败');
        } else {
          alert('网络错误，请重试');
        }
      } finally {
        this.saving = false;
      }
    },
    formatDate(dateStr) {
      if (!dateStr) return '-';
      return new Date(dateStr).toLocaleString('zh-CN', { timeZone: 'Asia/Shanghai' });
    },
    // —— W2-B 新增（纯 UI 守卫）：clean 态不发起保存；落定后刷新快照基线 ——
    async saveConfigGuard() {
      if (!this.isDirty) return;
      await this.saveConfig();
      this.savedConfig = JSON.parse(JSON.stringify(this.config));
    }
  }
};
</script>

<style scoped>
.config-page {
  display: flex; flex-direction: column;
  gap: var(--sp-3);
  max-width: var(--page-max);
  margin: 0 auto;
}

/* 报头：正典 doc 语法转录（页内无计数/页头操作，actions 省略） */
/* .doc-mast 根级六项（display/justify/align/gap/padding/border-bottom）已交还 theme/global.css 的 .page-mast 正典 */
.sec-eyebrow {
  margin: 0; font-family: var(--font-mono); font-size: var(--fs-meta); letter-spacing: 0.18em;
  text-transform: uppercase; color: var(--ink-3);
}
.doc-title { margin: 2px 0 0; font-size: var(--fs-title); font-weight: 700; color: var(--ink); }
.doc-submeta {
  margin: 6px 0 0; display: flex; flex-wrap: wrap;
  font-size: var(--fs-body); color: var(--ink-2);
  font-variant-numeric: tabular-nums;
}
.spec-seg {
  max-width: 380px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
  padding-right: 12px;
}
.spec-seg + .spec-seg::before { content: '· '; color: var(--ink-3); }
.spec-seg i { font-style: normal; margin-right: 4px; color: var(--ink-3); }

/* 分区锚条：mono 短标签，hover 走 accent 语法 */
.anchor-bar {
  display: flex; gap: var(--sp-4);
  font-size: var(--fs-meta); letter-spacing: 0.08em;
  padding: 0 2px;
}
.anchor-link {
  color: var(--ink-3); text-decoration: none;
  border-bottom: 1px solid transparent; padding-bottom: 2px;
}
.anchor-link:hover { color: var(--accent); border-bottom-color: var(--accent); }

/* hasRunningTask 状态带：脉冲点 + 状态词（语法同全站 dot-pulse 正典） */
.status-band {
  display: flex; align-items: center; gap: var(--sp-2);
  padding: 8px 12px;
  border: 1px solid var(--hairline); border-radius: var(--radius-ctl);
  background: var(--surface);
  font-size: var(--fs-body);
}
.band-dot { flex: 0 0 auto; width: 8px; height: 8px; border-radius: 50%; background: var(--ink-3); }
.dot-running { background: var(--accent); animation: dot-pulse 1.4s ease-in-out infinite; }
.band-running { color: var(--accent); font-weight: 600; }
.band-idle .band-text { color: var(--ink-2); }

@keyframes dot-pulse {
  0%, 100% { opacity: 1; }
  50% { opacity: 0.15; }
}
@media (prefers-reduced-motion: reduce) {
  .dot-running { animation: none; }
}

.page-body {
  display: flex; flex-direction: column; gap: 14px;
}

.section {
  border: 1px solid var(--hairline); border-radius: var(--radius-ctl);
  background: var(--surface);
  scroll-margin-top: var(--sp-3);
}
.section-header {
  display: flex; align-items: baseline; gap: 10px; flex-wrap: wrap;
  padding: 10px 14px;
  border-bottom: 1px solid var(--hairline);
  background: var(--surface-2);
}
.section-header h3 { margin: 0; font-size: var(--fs-lead); font-weight: 600; color: var(--ink); }
.meta { font-size: var(--fs-meta); color: var(--ink-2); }
.section-body { padding: var(--sp-3); }

.loading-state { padding: 20px; text-align: center; color: var(--ink-2); font-size: var(--fs-body); }

.form-section { margin-bottom: 20px; }
.form-section:last-child { margin-bottom: 0; }

.checkbox-label {
  display: flex; align-items: center; gap: 8px;
  cursor: pointer; color: var(--ink); font-size: var(--fs-body);
}
.checkbox { width: 16px; height: 16px; cursor: pointer; accent-color: var(--accent); }

.form-row { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }
.form-field { display: flex; flex-direction: column; gap: 6px; }

.field-label { font-size: var(--fs-body); color: var(--ink-2); font-weight: 500; }

.text-input {
  width: 100%;
  border: 1px solid var(--hairline);
  border-radius: var(--radius-ctl);
  padding: 6px 8px;
  font-size: var(--fs-body);
  color: var(--ink);
  background: var(--surface);
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  transition: border-color 0.15s ease;
}
.text-input:hover { border-color: var(--ink-3); }
.text-input:focus:not(:focus-visible) { outline: none; border-color: var(--accent); }
.text-input:disabled { opacity: 0.5; cursor: not-allowed; }

.hint-text { font-size: var(--fs-meta); color: var(--ink-3); }

/* cron 人类读：mono 规格行（编辑式，非卡片） */
.cron-read {
  margin: 2px 0 0;
  font-size: var(--fs-body); color: var(--ink-2);
  font-variant-numeric: tabular-nums;
}
.cron-read i { font-style: normal; color: var(--ink-3); margin-right: 6px; }
.custom-mark { margin-left: 6px; font-size: var(--fs-meta); color: var(--warn); font-weight: 600; }

.text-display {
  padding: 6px 8px;
  font-size: var(--fs-body);
  color: var(--ink-2);
  background: var(--surface-2);
  border: 1px solid var(--hairline);
  border-radius: var(--radius-ctl);
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
}

.form-actions {
  padding-top: 16px;
  border-top: 1px solid var(--hairline);
  display: flex; justify-content: flex-end; align-items: center; gap: var(--sp-3);
}

/* dirty 徽：warn 文字徽（非方卡族） */
.dirty-badge { font-size: var(--fs-meta); color: var(--warn); font-weight: 600; letter-spacing: 0.04em; }
.dirty-badge::before { content: '● '; }

.btn {
  border: 1px solid var(--hairline);
  background: var(--surface);
  color: var(--ink);
  padding: 6px 12px;
  border-radius: var(--radius-ctl);
  cursor: pointer;
  font-size: var(--fs-body);
  font-weight: 500;
  transition: background-color 0.15s ease, border-color 0.15s ease, color 0.15s ease;
}
.btn:hover:not(:disabled) { border-color: var(--ink-3); background: var(--surface-2); }
.btn:active:not(:disabled) { background: var(--surface-2); }
.btn:disabled { opacity: 0.5; cursor: not-allowed; }

.btn-primary { background: var(--accent); color: var(--on-accent); border-color: var(--accent); }
.btn-primary:hover:not(:disabled) { background: var(--accent-hover); border-color: var(--accent-hover); }
</style>
