<template>
  <div class="progress-overlay">
    <div class="progress-modal">
      <div class="modal-header">
        <h3>任务进度</h3>
        <span :class="'status-tag status-' + task.status">{{ statusLabel }}</span>
      </div>
      <div class="modal-body">
        <div v-if="task.status" class="progress-info">
          <template v-if="isDownloadTask">
            <span class="info-label">阶段（总共三个阶段）:</span>
            <span class="info-value">{{ stageLabel }}</span>
          </template>
          <span class="info-label">进度:</span>
          <span class="info-value">{{ task.progress }}%</span>
        </div>
        <div class="progress-bar-wrapper">
          <div class="progress-bar-fill" :style="{ width: task.progress + '%' }"></div>
        </div>
        <p class="progress-message">{{ task.message }}</p>
        <div v-if="cancelable && !isTerminal" class="modal-footer">
          <button @click="$emit('cancel')" class="btn btn-danger">取消任务</button>
        </div>
      </div>
    </div>
  </div>
</template>

<script>
import axiosInstance from '@/utils/axios';

export default {
  name: 'TaskProgress',
  props: {
    taskId: {
      type: String,
      required: true
    },
    cancelable: {
      type: Boolean,
      default: false
    }
  },
  data() {
    return {
      task: {
        progress: 0,
        stage: '',
        status: '',
        message: '',
        task_type: ''
      },
      pollInterval: null
    };
  },
  computed: {
    isDownloadTask() {
      return this.task.task_type === 'full' || this.task.task_type === 'incremental';
    },
    isTerminal() {
      return ['success', 'failed', 'cancelled'].includes(this.task.status);
    },
    stageLabel() {
      const stages = {
        download: '下载',
        unzip: '解压',
        analyze: '分析',
        '一、下载': '一、下载',
        '二、解压': '二、解压',
        '三、复制': '三、复制',
        '准备': '准备',
        '完成': '完成'
      };
      return stages[this.task.stage] || this.task.stage;
    },
    statusLabel() {
      const statuses = {
        pending: '等待中',
        running: '运行中',
        success: '成功',
        failed: '失败',
        cancelled: '已取消'
      };
      return statuses[this.task.status] || this.task.status;
    }
  },
  mounted() {
    this.startPolling();
  },
  beforeUnmount() {
    this.stopPolling();
  },
  methods: {
    async fetchTaskStatus() {
      try {
        const response = await axiosInstance.get(`/api/market-data/tasks/${this.taskId}`);
        this.task = response.data;

        if (['success', 'failed', 'cancelled'].includes(this.task.status)) {
          this.stopPolling();
          this.$emit('task-complete', this.task);
        }
      } catch (error) {
        console.error('Failed to fetch task status:', error);
      }
    },
    startPolling() {
      this.fetchTaskStatus();
      this.pollInterval = setInterval(this.fetchTaskStatus, 1000);
    },
    stopPolling() {
      if (this.pollInterval) {
        clearInterval(this.pollInterval);
        this.pollInterval = null;
      }
    }
  }
};
</script>

<style scoped>
.progress-overlay {
  position: fixed;
  top: 0;
  left: 0;
  right: 0;
  bottom: 0;
  background: var(--overlay);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 1000;
}

.progress-modal {
  background: var(--surface);
  border: 1px solid var(--hairline);
  border-radius: var(--radius-ctl);
  width: 90%;
  max-width: 500px;
}

.modal-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 12px 16px;
  border-bottom: 1px solid var(--hairline);
  background: var(--surface-2);
}

.modal-header h3 {
  margin: 0;
  font-size: 14px;
  font-weight: 600;
  color: var(--ink);
}

.modal-body {
  padding: 16px;
}

/* 状态徽章：删底删框留字，走状态语法 v2（模板无符号，✕ 经 CSS 前缀） */
.status-tag {
  display: inline-block;
  padding: 2px 6px;
  font-size: 11px;
  font-weight: 600;
}

/* 等待 = 400 ink-3（显式 400，防继承基类 600——批一 finished/cancelled/queued 同构） */
.status-pending {
  color: var(--ink-3);
  font-weight: 400;
}

/* 运行 = 700 accent */
.status-running {
  color: var(--accent);
  font-weight: 700;
}

/* 成功（完成）= 400 ink-2（显式 400，防继承基类 600） */
.status-success {
  color: var(--ink-2);
  font-weight: 400;
}

/* 失败 = 700 danger + ✕ 前缀（批一同构） */
.status-failed {
  color: var(--danger);
  font-weight: 700;
}

.status-failed::before { content: '✕ '; }

/* 已取消 = 400 ink-3（批一 cancelled 同判例；显式 400 防继承基类 600） */
.status-cancelled {
  color: var(--ink-3);
  font-weight: 400;
}

.progress-info {
  display: grid;
  grid-template-columns: auto 1fr;
  gap: 8px;
  margin-bottom: 12px;
  font-size: 12px;
}

.info-label {
  color: var(--ink-2);
}

.info-value {
  color: var(--ink);
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
}

.progress-bar-wrapper {
  height: 4px;
  background: var(--hairline);
  margin-bottom: 12px;
  overflow: hidden;
}

.progress-bar-fill {
  height: 100%;
  background: var(--accent);
  transition: width 0.3s ease;
}

.progress-message {
  margin: 0;
  font-size: 12px;
  color: var(--ink-2);
}

.modal-footer {
  margin-top: 16px;
  padding-top: 12px;
  border-top: 1px solid var(--hairline);
  text-align: right;
}

.btn {
  border: 1px solid var(--hairline);
  background: var(--surface);
  color: var(--ink);
  padding: 6px 12px;
  border-radius: var(--radius-ctl);
  cursor: pointer;
  font-size: 12px;
  font-weight: 500;
}

/* 危险操作按钮 → danger 红底反白（裁决 #1：hover 用 --danger-hover） */
.btn-danger {
  background: var(--danger);
  color: var(--on-accent);
  border-color: var(--danger);
}

.btn-danger:hover {
  background: var(--danger-hover);
  border-color: var(--danger-hover);
}
</style>
