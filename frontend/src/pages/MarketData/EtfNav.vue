<template>
  <div class="etfnav-container">
    <div v-if="loading" class="loading-state">
      <p>加载中...</p>
    </div>

    <div v-else-if="error" class="error-state">
      <div class="inline-error">{{ error }}</div>
      <button @click="loadStatus" class="btn btn-secondary">重试</button>
    </div>

    <div v-else class="page-container">
      <header class="page-mast doc-mast">
        <div class="doc-id">
          <p class="sec-eyebrow">Market Data · 数据管理</p>
          <h2 class="doc-title">ETF 净值数据集</h2>
          <p class="doc-meta">ETF 折价轮动策略（etf_discount_rotation）的数据支撑</p>
          <p class="doc-submeta mono">
            <span class="spec-seg"><i>净值库</i>{{ nav.exists ? '在位' : '缺失' }}</span>
            <span class="spec-seg"><i>候选池</i>{{ cand.exists ? '在位' : '缺失' }}</span>
            <span v-if="latestNavDateText !== '—'" class="spec-seg"><i>最新净值</i>{{ latestNavDateText }}</span>
          </p>
        </div>
        <div class="sec-actions">
          <!-- busy 态脉冲徽：提交中 / 任务运行中 -->
          <span v-if="busy || currentTaskId" class="pulse-badge mono">
            <span class="pulse-dot"></span>{{ busy ? '正在提交任务...' : '净值任务运行中' }}
          </span>
        </div>
      </header>

      <div class="page-body">
        <div v-if="!nav.exists && !cand.exists" class="empty-hint">
          <p>数据集尚未构建，点击「增量更新净值」开始抓取。</p>
        </div>

        <!-- 库状态双栏：nav_db / candidates_db（编辑式规格行，非方卡堆叠） -->
        <div class="db-columns">
          <section class="db-pane">
            <div class="section-header">
              <h3>净值库 nav_db</h3>
              <span class="db-state" :class="nav.exists ? 'ok' : 'missing'">{{ nav.exists ? '在位' : '缺失' }}</span>
            </div>
            <div v-if="nav.exists" class="pane-body">
              <div class="spec-row">
                <span class="spec-label mono">净值行数</span>
                <span class="spec-value mono">{{ formatNumber(nav.rows) }}</span>
              </div>
              <div class="spec-row">
                <span class="spec-label mono">覆盖基金</span>
                <span class="spec-value mono">{{ formatNumber(nav.funds) }}</span>
              </div>
              <div class="spec-row">
                <span class="spec-label mono">无净值基金</span>
                <span class="spec-value mono">{{ formatNumber(nav.no_nav_funds) }}</span>
              </div>
              <div class="spec-row">
                <span class="spec-label mono">最新净值日</span>
                <span class="spec-value mono">
                  {{ latestNavDateText }}
                  <span v-if="latestNavAge" class="age" :class="latestNavAge.level">{{ latestNavAge.text }}</span>
                </span>
              </div>
              <div class="spec-row">
                <span class="spec-label mono">最后抓取</span>
                <span class="spec-value mono">{{ formatDateTime(nav.last_fetched_at) }}</span>
              </div>
              <div class="spec-row">
                <span class="spec-label mono">净值完整率</span>
                <span class="cov-wrap">
                  <span class="cov-track"><span class="cov-fill" :style="{ width: coverageWidth }"></span></span>
                  <span class="spec-value mono">{{ coverageText }}</span>
                </span>
              </div>
              <p class="coverage-detail mono">{{ coverageDetail }}</p>
              <p class="path-row mono" :title="navPath">{{ navPath || '(路径未知)' }}</p>
            </div>
            <div v-else class="missing-block">
              <p class="missing-conclusion">净值库尚未构建。</p>
              <p class="missing-action">建议动作：在下方操作带点击「增量更新净值」开始抓取（约 1-3 分钟）。</p>
            </div>
          </section>

          <section class="db-pane">
            <div class="section-header">
              <h3>候选池 candidates_db</h3>
              <span class="db-state" :class="cand.exists ? 'ok' : 'missing'">{{ cand.exists ? '在位' : '缺失' }}</span>
            </div>
            <div v-if="cand.exists" class="pane-body">
              <p class="path-row in-pane" :title="candPath">{{ candPath || '(路径未知)' }}</p>
            </div>
            <div v-else class="missing-block">
              <p class="missing-conclusion">候选池库未构建（缺库属常态，无需处理）。</p>
              <p class="missing-action">建议动作：bundle 数据更新后，在下方操作带点击「重建候选池」生成（约 1-2 分钟）。</p>
            </div>
          </section>
        </div>

        <section class="section">
          <div class="section-header">
            <h3>数据更新</h3>
            <span class="meta">触发后后台执行，进度由任务弹窗跟踪</span>
          </div>
          <div class="section-body">
            <div class="action-row">
              <button class="btn btn-primary" :disabled="busy" @click="triggerUpdate(false)">
                增量更新净值
              </button>
              <button class="btn btn-secondary" :disabled="busy" @click="triggerUpdate(true)">
                全量更新净值
              </button>
              <button class="btn btn-secondary" :disabled="busy" @click="triggerRebuild">
                重建候选池
              </button>
            </div>
            <p class="hint">
              增量更新：只抓「未抓取过」+「最近 14 个日历日内仍是候选」的基金（约 1-3 分钟）；
              全量更新：抓取 bundle 中全部 ETF（约 15-25 分钟）。
              重建候选池：扫描 bundle 成交额过滤（约 1-2 分钟），bundle 更新后建议重建。
            </p>
          </div>
        </section>

        <section class="section">
          <div class="section-header">
            <h3>说明</h3>
          </div>
          <div class="section-body">
            <ul class="notes-list">
              <li>净值来源：东方财富 pingzhongdata 接口（免费公开数据，单位净值 DWJZ）。</li>
              <li>候选池：rqalpha bundle 日线成交额，过滤区间 500万~2000万 元（与策略 MIN_MONEY/MAX_MONEY 一致）。</li>
              <li>数据文件：<code>{{ navPath }}</code>、<code>{{ candPath }}</code>，策略文件内硬编码了相同路径，迁移目录需同步修改。</li>
              <li>定时更新：可在「下载配置」页把定时任务类型设为 etf_nav（当前定时任务为全局唯一，切换后原 bundle 定时更新将停用）。</li>
            </ul>
          </div>
        </section>
      </div>
    </div>

    <TaskProgress v-if="currentTaskId" :task-id="currentTaskId" @task-complete="handleTaskComplete" />
  </div>
</template>

<script>
import TaskProgress from '@/components/MarketData/TaskProgress.vue';
import axiosInstance from '@/utils/axios';

export default {
  name: 'MarketDataEtfNav',
  components: {
    TaskProgress
  },
  data() {
    return {
      loading: false,
      error: null,
      nav: {},
      cand: {},
      navPath: '',
      candPath: '',
      busy: false,
      currentTaskId: null
    };
  },
  computed: {
    // 净值完整率＝(funds - no_nav_funds) / funds（比率族，不着涨跌色）
    coverage() {
      const funds = Number(this.nav.funds);
      if (!Number.isFinite(funds) || funds <= 0) return null;
      const noNav = Number(this.nav.no_nav_funds);
      const missing = Number.isFinite(noNav) ? noNav : 0;
      return Math.max(0, Math.min(100, ((funds - missing) / funds) * 100));
    },
    coverageText() {
      return this.coverage === null ? '—' : `${this.coverage.toFixed(2)}%`;
    },
    coverageWidth() {
      return this.coverage === null ? '0%' : `${this.coverage.toFixed(2)}%`;
    },
    coverageDetail() {
      if (this.coverage === null) return '—';
      const funds = Number(this.nav.funds);
      const noNav = Number(this.nav.no_nav_funds);
      const missing = Number.isFinite(noNav) ? noNav : 0;
      return `${this.formatNumber(funds - missing)} / ${this.formatNumber(funds)}（有净值 / 覆盖）`;
    },
    // latest_nav_date 紧凑 YYYYMMDD → YYYY-MM-DD
    latestNavDateText() {
      return this.formatCompactDate(this.nav.latest_nav_date);
    },
    // 净值龄期徽：0 不着色，>7d warn，>30d danger
    latestNavAge() {
      const raw = this.nav.latest_nav_date;
      if (!raw) return null;
      const s = String(raw);
      let date;
      if (/^\d{8}$/.test(s)) {
        date = new Date(Number(s.slice(0, 4)), Number(s.slice(4, 6)) - 1, Number(s.slice(6, 8)));
      } else {
        date = new Date(s);
      }
      if (Number.isNaN(date.getTime())) return null;
      const days = Math.floor((Date.now() - date.getTime()) / 86400000);
      if (days <= 0) return { text: '今日', level: '' };
      return { text: `${days} 天前`, level: days > 30 ? 'danger' : days > 7 ? 'warn' : '' };
    }
  },
  mounted() {
    this.loadStatus();
  },
  methods: {
    async loadStatus() {
      this.loading = true;
      this.error = null;
      try {
        const response = await axiosInstance.get('/api/market-data/etf-nav/status');
        const result = response.data;
        this.nav = result.nav_db || {};
        this.cand = result.candidates_db || {};
        this.navPath = this.nav.path || '';
        this.candPath = this.cand.path || '';
      } catch (err) {
        this.error = err.response ? '加载状态失败' : '网络错误，请重试';
      } finally {
        this.loading = false;
      }
    },
    async submitTask(url, body) {
      this.busy = true;
      try {
        const response = await axiosInstance.post(url, body || {});
        this.currentTaskId = response.data.task_id;
      } catch (err) {
        if (err.response && err.response.status === 409) {
          alert('已有任务正在运行，请等待完成');
        } else if (err.response) {
          const data = err.response.data || {};
          alert(data.error || '触发任务失败');
        } else {
          alert('网络错误，请重试');
        }
      } finally {
        this.busy = false;
      }
    },
    triggerUpdate(full) {
      return this.submitTask('/api/market-data/etf-nav/update', { full: !!full });
    },
    triggerRebuild() {
      return this.submitTask('/api/market-data/etf-candidates/rebuild', {});
    },
    handleTaskComplete(task) {
      this.currentTaskId = null;
      if (task.status === 'success') {
        this.loadStatus();
      }
    },
    formatNumber(v) {
      if (v === undefined || v === null) return '—';
      return Number(v).toLocaleString('zh-CN');
    },
    formatDateTime(v) {
      if (!v) return '—';
      try {
        const d = new Date(v);
        return d.toLocaleString('zh-CN', { hour12: false });
      } catch (e) {
        return v;
      }
    },
    formatCompactDate(v) {
      const s = String(v || '');
      if (/^\d{8}$/.test(s)) {
        return `${s.slice(0, 4)}-${s.slice(4, 6)}-${s.slice(6, 8)}`;
      }
      return s || '—';
    }
  }
};
</script>

<style scoped>
.etfnav-container {
  display: flex;
  flex-direction: column;
  flex: 1;
  min-height: 0;
  gap: var(--sp-3);
  max-width: var(--page-max);
  margin: 0 auto;
  width: 100%;
}

.loading-state,
.error-state { padding: var(--sp-4); text-align: center; color: var(--ink-2); }
.loading-state { font-size: var(--fs-body); }

/* 失败语法：700 danger + CSS ✕ 前缀（模板无符号，防双符号检查已过） */
.inline-error {
  border: 1px solid var(--hairline);
  color: var(--danger);
  font-weight: 700;
  padding: 8px 12px;
  border-radius: var(--radius-ctl);
  margin-bottom: 12px;
  font-size: var(--fs-body);
}

.inline-error::before { content: '✕ '; }


/* 档案报头（正典转录）：eyebrow→大字→副题行 + mono 规格行 */
/* .doc-mast 根级六项（display/justify/align/gap/padding/border-bottom）已交还 theme/global.css 的 .page-mast 正典 */
.sec-eyebrow {
  margin: 0; font-family: var(--font-mono); font-size: var(--fs-meta); letter-spacing: 0.18em;
  text-transform: uppercase; color: var(--ink-3);
}
.doc-title { margin: 2px 0 0; font-size: var(--fs-title); font-weight: 700; color: var(--ink); }
.doc-meta { margin: 4px 0 0; font-size: var(--fs-body); color: var(--ink-2); }
.doc-submeta { margin: 6px 0 0; display: flex; flex-wrap: wrap; font-size: var(--fs-meta); color: var(--ink-2); }
.spec-seg { max-width: 380px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; padding-right: 12px; }
.spec-seg + .spec-seg::before { content: '· '; color: var(--ink-3); }
.spec-seg i { font-style: normal; margin-right: 4px; color: var(--ink-3); }

.sec-actions { display: flex; flex-direction: column; align-items: flex-end; gap: var(--sp-2); }

/* busy 态脉冲徽（纯 CSS 动画，无裸 hex） */
.pulse-badge { display: inline-flex; align-items: center; gap: 6px; font-size: var(--fs-meta); color: var(--accent); }
.pulse-dot {
  width: 8px; height: 8px; border-radius: 50%;
  background: var(--accent); animation: etfnav-pulse 1.2s ease-in-out infinite;
}
@keyframes etfnav-pulse {
  0%, 100% { opacity: 1; }
  50% { opacity: 0.25; }
}

.page-body {
  padding: var(--sp-3);
  display: flex;
  flex-direction: column;
  gap: var(--sp-3);
}

/* 库状态双栏 */
.db-columns {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(320px, 1fr));
  gap: var(--sp-3);
}
.db-pane {
  border: 1px solid var(--hairline);
  border-radius: var(--radius-ctl);
  display: flex;
  flex-direction: column;
  min-width: 0;
}
.pane-body { padding-bottom: var(--sp-2); }

/* 编辑式规格行：mono 短标签左 / tabular-nums 值右 / hairline 走行 */
.spec-row {
  display: flex; align-items: baseline; justify-content: space-between;
  gap: var(--sp-2); padding: var(--sp-2) 14px;
  border-bottom: 1px solid var(--hairline);
}
.spec-label { font-size: var(--fs-meta); letter-spacing: 0.08em; color: var(--ink-3); }
.spec-value {
  font-size: var(--fs-body); color: var(--ink); text-align: right;
  font-variant-numeric: tabular-nums; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.age { margin-left: var(--sp-1); font-size: var(--fs-meta); color: var(--ink-3); }
.age.warn { color: var(--warn); font-weight: 700; }
.age.danger { color: var(--danger); font-weight: 700; }

/* 净值完整率条：纯 CSS（比率族不着涨跌色，走 accent） */
.cov-wrap { display: inline-flex; align-items: center; gap: var(--sp-2); }
.cov-track {
  width: 120px; height: 6px; display: inline-block;
  background: var(--surface-2); border: 1px solid var(--hairline);
  border-radius: var(--radius-ctl); overflow: hidden;
}
.cov-fill { display: block; height: 100%; background: var(--accent); }
.coverage-detail {
  margin: var(--sp-2) 14px 0; font-size: var(--fs-meta);
  color: var(--ink-3); font-variant-numeric: tabular-nums;
}

/* 路径 mono 截断 + :title 全文 */
.path-row {
  margin: var(--sp-2) 14px 0; font-size: var(--fs-meta); color: var(--ink-3);
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.path-row.in-pane { margin-bottom: var(--sp-2); }

/* 缺库态＝强空态（一句结论 + 建议动作），非灰底感叹号 */
.missing-block {
  padding: var(--sp-3) 14px;
  display: flex; flex-direction: column; gap: var(--sp-1);
  border-left: var(--rule-w) solid var(--gold);
  margin: var(--sp-3) 14px;
}
.missing-conclusion { margin: 0; font-size: var(--fs-lead); font-weight: 600; color: var(--ink); }
.missing-action { margin: 0; font-size: var(--fs-body); color: var(--ink-2); line-height: 1.6; }

.db-state { font-size: var(--fs-meta); font-family: var(--font-mono); }
.db-state.ok { color: var(--ink-2); }
.db-state.missing { color: var(--warn); font-weight: 700; }

.section { border: 1px solid var(--hairline); border-radius: var(--radius-ctl); }

.section-header {
  display: flex;
  align-items: baseline;
  gap: 10px;
  padding: 10px 14px;
  border-bottom: 1px solid var(--hairline);
  background: var(--surface-2);
}

.section-header h3 { margin: 0; font-size: var(--fs-lead); font-weight: 600; color: var(--ink); }

.meta { font-size: var(--fs-meta); color: var(--ink-2); }

.section-body { padding: var(--sp-3) 14px; }

.action-row {
  display: flex;
  gap: 10px;
  flex-wrap: wrap;
}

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

.btn-primary {
  background: var(--accent);
  color: var(--on-accent);
  border-color: var(--accent);
}

.btn-primary:hover:not(:disabled) {
  background: var(--accent-hover);
  border-color: var(--accent-hover);
}

.btn-secondary {
  background: var(--surface);
}

.hint {
  margin: 10px 0 0;
  font-size: var(--fs-body);
  color: var(--ink-3);
  line-height: 1.6;
}

.notes-list {
  margin: 0;
  padding-left: 18px;
  font-size: var(--fs-body);
  color: var(--ink-2);
  line-height: 1.8;
}

.notes-list code {
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  font-size: var(--fs-meta);
  background: var(--surface-2);
  padding: 1px 4px;
  border-radius: var(--radius-ctl);
  word-break: break-all;
}

/* 双库皆缺：强空态横幅（结论 + 动作引导），gold 左规线 */
.empty-hint {
  border: 1px solid var(--hairline);
  border-left: var(--rule-w) solid var(--gold);
  padding: var(--sp-2) var(--sp-3);
}
.empty-hint p { margin: 0; font-size: var(--fs-lead); color: var(--ink-2); }

.mono { font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace; }
</style>
