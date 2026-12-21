<template>
  <div class="overlay" @click.self="handleClose">
    <div class="modal">
      <div class="modal-header">
        <div class="title">
          <h3>回测参数</h3>
          <span class="sub">确认参数后将创建回测任务并跳转结果页。</span>
        </div>
        <button class="icon-btn" type="button" @click="handleClose">×</button>
      </div>

      <div class="modal-body">
        <div class="grid">
          <div class="field">
            <label>开始日期</label>
            <input v-model="form.start_date" class="text-input" type="date">
          </div>
          <div class="field">
            <label>结束日期</label>
            <input v-model="form.end_date" class="text-input" type="date">
          </div>

          <div class="field">
            <label>初始资金</label>
            <input v-model="form.cash" class="text-input" type="number" min="0" step="1000" placeholder="例如：1000000">
          </div>

          <div class="field">
            <label>基准</label>
            <input v-model.trim="form.benchmark" class="text-input" type="text" placeholder="例如：000300.XSHG">
          </div>

          <div class="field">
            <label>频率</label>
            <select v-model="form.frequency" class="text-input">
              <option value="1d">日频（1d）</option>
              <option value="1m">分钟（1m）</option>
            </select>
          </div>
        </div>

        <div v-if="cutoff" class="cutoff-note mono">
          <p>免费 bundle 数据截止 {{ cutoff }}（每月 1 号发布、覆盖到上月末）</p>
          <p v-if="cutoffExceeded" class="cutoff-warn">
            结束日期超出截止：rqalpha 会裁剪到实际数据范围；整段越界任务将失败
          </p>
        </div>

        <div v-if="warning" class="warning-box">
          {{ warning }}
        </div>
      </div>

      <div class="modal-footer">
        <button class="btn btn-secondary" type="button" @click="handleClose">取消</button>
        <button class="btn btn-primary" type="button" :disabled="submitting" @click="handleConfirm">
          {{ submitting ? '提交中...' : '开始回测' }}
        </button>
      </div>
    </div>
  </div>
</template>

<script>
import axiosInstance from '@/utils/axios';

function formatDate(date) {
  const yyyy = date.getFullYear();
  const mm = String(date.getMonth() + 1).padStart(2, '0');
  const dd = String(date.getDate()).padStart(2, '0');
  return `${yyyy}-${mm}-${dd}`;
}

export default {
  name: 'BacktestParamModal',
  props: {
    submitting: {
      type: Boolean,
      default: false
    },
    defaultParams: {
      type: Object,
      default: () => ({})
    }
  },
  emits: ['close', 'confirm'],
  data() {
    const today = new Date();
    const start = new Date(today);
    start.setMonth(start.getMonth() - 3);
    const defaults = {
      start_date: formatDate(start),
      end_date: formatDate(today),
      cash: 1000000,
      benchmark: '000300.XSHG',
      frequency: '1d'
    };

    return {
      form: {
        ...defaults,
        ...(this.defaultParams || {})
      },
      warning: '',
      cutoff: null
    };
  },
  computed: {
    // YYYY-MM-DD 字典序即时间序;结束日越过数据截止日才告警
    cutoffExceeded() {
      return Boolean(this.cutoff && this.form.end_date && this.form.end_date > this.cutoff);
    }
  },
  mounted() {
    // 提示为可选信息:拉取失败/无标记静默降级,不阻塞弹窗
    axiosInstance
      .get('/api/system/bundle-cutoff', { timeout: 5000 })
      .then((res) => {
        this.cutoff = (res.data && res.data.cutoff) || null;
      })
      .catch(() => {
        this.cutoff = null;
      });
  },
  methods: {
    handleClose() {
      this.$emit('close');
    },
    normalizeAndValidate() {
      const start = String(this.form.start_date || '').trim();
      const end = String(this.form.end_date || '').trim();
      const cash = Number(this.form.cash);
      const benchmark = String(this.form.benchmark || '').trim();
      const frequency = String(this.form.frequency || '').trim();

      if (!start || !end) {
        return { ok: false, message: '请填写开始/结束日期' };
      }
      if (start > end) {
        return { ok: false, message: '开始日期不能晚于结束日期' };
      }
      if (!Number.isFinite(cash) || cash <= 0) {
        return { ok: false, message: '初始资金需为正数' };
      }
      if (!frequency) {
        return { ok: false, message: '请选择频率' };
      }

      return {
        ok: true,
        params: {
          start_date: start,
          end_date: end,
          cash,
          benchmark,
          frequency
        }
      };
    },
    handleConfirm() {
      const validated = this.normalizeAndValidate();
      if (!validated.ok) {
        this.warning = validated.message;
        return;
      }
      this.warning = '';
      this.$emit('confirm', validated.params);
    }
  }
};
</script>

<style scoped>
.overlay {
  position: fixed;
  inset: 0;
  background: var(--overlay);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 16px;
  z-index: 9998;
}

.modal {
  width: 100%;
  max-width: 720px;
  background: var(--surface);
  border-radius: var(--radius-ctl);
  overflow: hidden;
  border: 1px solid var(--hairline);
}

.modal-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  padding: 12px 16px;
  background: var(--surface-2);
  border-bottom: 1px solid var(--hairline);
}

.title h3 {
  margin: 0;
  font-size: 14px;
  font-weight: 600;
  color: var(--ink);
}

.sub {
  display: inline-block;
  margin-top: 4px;
  font-size: 12px;
  color: var(--ink-2);
}

.icon-btn {
  width: 24px;
  height: 24px;
  border-radius: var(--radius-ctl);
  border: 1px solid var(--hairline);
  background: var(--surface);
  cursor: pointer;
  font-size: 18px;
  line-height: 1;
  color: var(--ink-2);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 0;
}

.icon-btn:hover {
  background: var(--surface-2);
  border-color: var(--ink-3);
}

.modal-body {
  padding: 14px 16px;
}

.grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
}

.field {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.field label {
  font-size: 12px;
  color: var(--ink-2);
  font-weight: 500;
}

.text-input {
  border: 1px solid var(--hairline);
  border-radius: var(--radius-ctl);
  padding: 6px 8px;
  font-size: 12px;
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

/* 警示框 → warn 琥珀（裁决 #8：撤 ✕ 失败符号，改 ⚠ 警示前缀） */
.warning-box {
  margin-top: 12px;
  border: 1px solid var(--warn);
  border-radius: var(--radius-ctl);
  padding: 10px 12px;
  color: var(--warn);
  font-size: 12px;
  font-weight: 700;
}

.warning-box::before { content: '⚠ '; }

.modal-footer {
  display: flex;
  gap: 8px;
  justify-content: flex-end;
  padding: 12px 16px;
  border-top: 1px solid var(--hairline);
  background: var(--surface-2);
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
  transition: border-color 0.15s ease, background 0.15s ease;
}

.btn:hover:not(:disabled) {
  border-color: var(--ink-3);
  background: var(--surface-2);
}

.btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.btn-primary {
  background: var(--accent);
  border-color: var(--accent);
  color: var(--on-accent);
}

.btn-primary:hover:not(:disabled) {
  background: var(--accent-hover);
  border-color: var(--accent-hover);
}

.btn-secondary {
  background: var(--surface);
}

.cutoff-note {
  margin-top: 10px;
  font-size: 12px;
  color: var(--ink-3);
}

.cutoff-warn {
  margin-top: 4px;
  color: var(--danger);
  font-weight: 700;
}
</style>
