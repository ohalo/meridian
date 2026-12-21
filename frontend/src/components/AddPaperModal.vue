<template>
  <div v-if="show" class="modal-mask" @click.self="handleClose">
    <div class="modal-panel">
      <div class="modal-header">
        <h3>加入模拟实盘</h3>
        <button class="modal-close" @click="handleClose">×</button>
      </div>
      <div class="modal-body">
        <div v-if="errorMsg" class="inline-error">{{ errorMsg }}</div>
        <div class="strategy-banner">
          策略：<strong class="strategy-name">{{ strategyName }}</strong>
          <span class="engine-chip">{{ engineLabel }}</span>
        </div>
        <div class="form-grid">
          <label class="form-item">
            <span class="form-label">账户名称 *</span>
            <input v-model.trim="form.name" class="text-input" type="text"
                   placeholder="如：ETF折价轮动-模拟">
          </label>
          <label class="form-item">
            <span class="form-label">初始资金（元）</span>
            <input v-model="form.initial_capital" class="text-input" type="number"
                   min="1000" step="1000">
          </label>
          <label class="form-item">
            <span class="form-label">执行频率</span>
            <select v-model="form.execution_mode" class="text-input">
              <option value="daily">每日收盘后（默认）</option>
              <option value="minute">分钟级（盘中引擎 · 分钟 K 线）</option>
              <option value="tick">Tick 级（盘中引擎 · 快照轮询）</option>
            </select>
          </label>
          <label v-if="form.execution_mode === 'minute'" class="form-item">
            <span class="form-label">分钟 K 线间隔</span>
            <select v-model="form.minute_interval" class="text-input">
              <option :value="1">1 分钟</option>
              <option :value="5">5 分钟</option>
              <option :value="15">15 分钟</option>
            </select>
          </label>
          <label v-if="form.execution_mode === 'tick'" class="form-item">
            <span class="form-label">快照间隔（秒，最小 3）</span>
            <input v-model="form.snapshot_interval_sec" class="text-input"
                   type="number" min="3" step="1">
          </label>
          <label class="form-item">
            <span class="form-label">成交价模式</span>
            <select v-model="form.price_mode" class="text-input">
              <option value="close">当日收盘价（与日线回测一致）</option>
              <option value="open">当日开盘价（接近实盘开盘撮合）</option>
            </select>
          </label>
          <label class="form-item">
            <span class="form-label">佣金费率</span>
            <input v-model="form.commission_rate" class="text-input" type="number"
                   step="0.0001" min="0">
          </label>
          <label class="form-item">
            <span class="form-label">印花税率（卖出，ETF=0）</span>
            <input v-model="form.stamp_tax_rate" class="text-input" type="number"
                   step="0.0001" min="0">
          </label>
          <label class="form-item">
            <span class="form-label">滑点（bp，1bp=0.01%）</span>
            <input v-model="form.slippage_bp" class="text-input" type="number"
                   step="1" min="0">
          </label>
          <label class="form-item">
            <span class="form-label">起始日期</span>
            <input v-model="form.start_date" class="text-input" type="date">
          </label>
          <label class="form-check">
            <input v-model="form.t_plus_one" type="checkbox"> T+1（当日买入次日可卖）
          </label>
        </div>
        <p class="form-hint">
          创建后将从起始日期逐交易日模拟到最新行情。每日模式：每个工作日 15:30 自动运行当日模拟。
          分钟/Tick 模式：由盘中 runner 在 09:15–15:00 窗口执行（supervisor 自动拉起，
          心跳 90s 超时自愈，15:30 优雅退出、15:45 兜底清理）。
        </p>
      </div>
      <div class="modal-footer">
        <button class="btn btn-secondary" @click="handleClose">取消</button>
        <button class="btn btn-primary" :disabled="creating" @click="handleSubmit">
          {{ creating ? '创建中...' : '创建账户' }}
        </button>
      </div>
    </div>
  </div>
</template>

<script>
import { createAccount } from '@/api/paper';

// 策略管理 / 批量结果共用的「加入模拟实盘」弹窗：
// 提交 POST /api/paper/accounts（payload 含 strategy_uuid=统一登记表 id）。
export default {
  name: 'AddPaperModal',
  props: {
    show: {
      type: Boolean,
      default: false
    },
    // 登记表行：{ id, name, engine, classification }
    strategy: {
      type: Object,
      default: () => ({})
    }
  },
  emits: ['close', 'created'],
  data() {
    return {
      creating: false,
      errorMsg: '',
      form: this.buildForm()
    };
  },
  watch: {
    show(visible) {
      if (visible) {
        this.errorMsg = '';
        this.form = this.buildForm();
      }
    }
  },
  computed: {
    strategyName() {
      return (this.strategy && this.strategy.name) || (this.strategy && this.strategy.id) || '—';
    },
    engineLabel() {
      const engine = this.strategy && this.strategy.engine;
      if (engine === 'jq') return '聚宽';
      if (engine === 'rqalpha') return 'rqalpha';
      return engine || '—';
    }
  },
  methods: {
    buildForm() {
      const name = (this.strategy && this.strategy.name) || '';
      return {
        name: name ? `${name}-模拟` : '',
        initial_capital: 1000000,
        execution_mode: 'daily',
        minute_interval: 1,
        snapshot_interval_sec: 5,
        price_mode: 'close',
        commission_rate: 0.0003,
        stamp_tax_rate: 0,
        slippage_bp: 0,
        t_plus_one: true,
        // 本地时区拼日期：toISOString 是 UTC，UTC+8 的 00:00–08:00 会给「昨天」
        start_date: this.localToday()
      };
    },
    localToday() {
      const d = new Date();
      const pad = (n) => String(n).padStart(2, '0');
      return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
    },
    handleClose() {
      if (this.creating) {
        return;
      }
      this.$emit('close');
    },
    async handleSubmit() {
      if (!this.form.name) {
        this.errorMsg = '账户名称为必填项';
        return;
      }
      if (!this.strategy || !this.strategy.id) {
        this.errorMsg = '策略信息缺失，无法创建账户';
        return;
      }
      this.creating = true;
      this.errorMsg = '';
      try {
        const res = await createAccount({
          ...this.form,
          // 提交前显式数字化（number input 的 v-model 是字符串）
          snapshot_interval_sec: Number(this.form.snapshot_interval_sec),
          strategy_uuid: this.strategy.id,
          benchmark: '000300.XSHG'
        });
        this.$emit('created', (res && res.account) || null);
      } catch (e) {
        const data = e && e.response && e.response.data;
        this.errorMsg = (data && (data.error || data.message))
          || (e && e.message)
          || '账户创建失败';
      } finally {
        this.creating = false;
      }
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
  width: 640px;
  max-width: calc(100vw - var(--sp-6));
  /* 弹窗纵边距走 --modal-inset-y 令牌（3C 裁决#1 跟进，T10 偏差 1 收口） */
  max-height: calc(100vh - var(--modal-inset-y));
  display: flex;
  flex-direction: column;
}

.modal-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 14px 20px;
  border-bottom: 1px solid var(--hairline);
}

.modal-header h3 {
  margin: 0;
  font-size: 15px;
  font-weight: 600;
}

.modal-close {
  border: none;
  background: none;
  font-size: 20px;
  cursor: pointer;
  color: var(--ink-2);
  line-height: 1;
}

.modal-body {
  padding: 16px 20px;
  overflow: auto;
}

.modal-footer {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  padding: 12px 20px;
  border-top: 1px solid var(--hairline);
}

.strategy-banner {
  display: flex;
  align-items: center;
  gap: 8px;
  background: var(--surface-2);
  border: 1px solid var(--hairline);
  border-radius: var(--radius-ctl);
  padding: 8px 12px;
  margin-bottom: 12px;
  font-size: 12px;
  color: var(--ink);
}

.strategy-name {
  font-weight: 600;
  color: var(--ink);
  word-break: break-all;
}

.engine-chip {
  background: var(--surface-2);
  color: var(--ink-2);
  border: 1px solid var(--hairline);
  border-radius: var(--radius-ctl);
  padding: 1px 8px;
  font-size: 11px;
  flex-shrink: 0;
}

.form-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 12px 16px;
}

.form-item {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.form-label {
  font-size: 12px;
  color: var(--ink-2);
}

.form-check {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  color: var(--ink);
}

.form-hint {
  margin: 14px 0 0;
  font-size: 11px;
  color: var(--ink-3);
  line-height: 1.6;
}

.text-input {
  border: 1px solid var(--hairline);
  border-radius: var(--radius-ctl);
  padding: 6px 8px;
  font-size: 12px;
  color: var(--ink);
  background: var(--surface);
}

.text-input:focus:not(:focus-visible) {
  outline: none;
  border-color: var(--accent);
}

.inline-error {
  border: 1px solid var(--hairline);
  color: var(--danger);
  font-weight: 700;
  padding: 8px 12px;
  border-radius: var(--radius-ctl);
  margin-bottom: 12px;
  font-size: 12px;
}

.inline-error::before { content: '✕ '; }

.btn {
  border: 1px solid var(--hairline);
  border-radius: var(--radius-ctl);
  padding: 6px 12px;
  font-size: 12px;
  cursor: pointer;
  background: var(--surface);
  color: var(--ink);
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

.btn-secondary:hover:not(:disabled) {
  border-color: var(--ink-3);
  background: var(--surface-2);
}
</style>
