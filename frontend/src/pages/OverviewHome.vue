<template>
  <!-- W1-1 晨报头版：Z1 报头 → 头条数字带 → 主板块双栅 → 次级信息条。
       旧「KPI 卡堆 + 均质四区块」结构整体废弃；旧测试钩子类名
       （.ov-kpi-value/.ov-progress-fill/.ov-retry/.ov-date/#ov-block-*）保留。 -->
  <div class="overview-home">
    <header class="fp-mast">
      <div class="fp-mast-id">
        <p class="fp-eyebrow">Front Page · 今日头版</p>
        <h1 class="fp-title">概览</h1>
      </div>
      <span class="ov-date">{{ todayLabel }}</span>
    </header>

    <!-- 头条带：六格全部映射本页现有 fetch（账户/策略/报告/进度/活动时间），无假数据 -->
    <FrontPageBand :cells="bandCells" />

    <div class="fp-grid">
      <div class="fp-col">
        <!-- 头条板块：模拟盘（主栏头版故事） -->
        <section id="ov-block-accounts" class="fp-block">
          <div class="fp-block-head">
            <p class="fp-kicker">Paper Trading</p>
            <div class="fp-block-title-row">
              <h2 class="fp-block-title">模拟盘</h2>
              <router-link class="fp-block-link" to="/paper">进入实盘 ›</router-link>
            </div>
          </div>
          <div v-if="accounts.loading" class="ov-loading">载入中…</div>
          <div v-else-if="accounts.error" class="error-block">数据不可用 · <button type="button" class="ov-retry" @click="loadAccounts">重试</button></div>
          <ul v-else-if="accounts.items.length" class="fp-rows">
            <li v-for="acct in accounts.items.slice(0, 6)" :key="acct.id" class="fp-row">
              <router-link class="fp-row-link" :to="`/paper/${acct.id}`">
                <span class="fp-row-title" :title="acct.name">{{ acct.name }}</span>
                <span class="num fp-row-value">{{ formatMoney(acct.summary && acct.summary.total_value) }}</span>
                <span class="num fp-row-delta" :class="accountArrow(acct).sign">{{ accountArrow(acct).text }}</span>
              </router-link>
            </li>
          </ul>
          <div v-else class="empty-block">暂无模拟盘账户</div>
        </section>

        <!-- 次条板块：最新报告（主栏；行即快捷入口 → /reports/:source/:id） -->
        <section id="ov-block-reports" class="fp-block">
          <div class="fp-block-head">
            <p class="fp-kicker">Reports</p>
            <div class="fp-block-title-row">
              <h2 class="fp-block-title">最新报告</h2>
              <router-link class="fp-block-link" to="/reports">报告库 ›</router-link>
            </div>
          </div>
          <div v-if="reports.loading" class="ov-loading">载入中…</div>
          <div v-else-if="reports.error" class="error-block">数据不可用 · <button type="button" class="ov-retry" @click="loadReports">重试</button></div>
          <ul v-else-if="reports.items.length" class="fp-rows">
            <li v-for="item in reports.items" :key="item.report_key" class="fp-row">
              <router-link class="fp-row-link" :to="`/reports/${item.source}/${item.id}`">
                <span class="fp-row-title" :title="item.name || item.strategy_name || item.id">{{ item.name || item.strategy_name || item.id }}</span>
                <span class="fp-row-tag">{{ sourceLabel(item.source) }}</span>
                <span class="num fp-row-delta" :class="reportArrow(item).sign">{{ reportArrow(item).text }}</span>
                <span class="num fp-row-time">{{ shortTime(item.created_at) }}</span>
              </router-link>
            </li>
          </ul>
          <div v-else class="empty-block">暂无报告</div>
        </section>
      </div>

      <div class="fp-col">
        <!-- 侧栏上：批量任务（运营脉冲：大数字进度 + 细轨） -->
        <section id="ov-block-progress" class="fp-block">
          <div class="fp-block-head">
            <p class="fp-kicker">Batch Ops</p>
            <div class="fp-block-title-row">
              <h2 class="fp-block-title">批量任务</h2>
              <router-link class="fp-block-link" to="/batch">进入回测 ›</router-link>
            </div>
          </div>
          <div v-if="progress.loading && progress.data == null" class="ov-loading">载入中…</div>
          <div v-else-if="progress.error" class="error-block">数据不可用 · <button type="button" class="ov-retry" @click="loadProgress">重试</button></div>
          <div v-else>
            <p class="fp-progress-count">
              <span class="num fp-progress-done">{{ progressDone }}</span>
              <span class="num fp-progress-total"> / {{ progressTotal }}</span>
            </p>
            <div class="ov-progress-track">
              <div class="ov-progress-fill" :style="{ width: pct + '%' }"></div>
            </div>
            <p class="fp-progress-meta num" :title="`成 ${progressSucceeded} · 败 ${progressFailed}${progressCurrentName ? ` · 当前 ${progressCurrentName}` : ''}`">
              成 {{ progressSucceeded }} · 败 {{ progressFailed }}
              <span v-if="progressCurrentName"> · 当前 {{ progressCurrentName }}</span>
            </p>
          </div>
        </section>

        <!-- 侧栏下：Agent 任务（运营队列；行 → /agent） -->
        <section id="ov-block-tasks" class="fp-block">
          <div class="fp-block-head">
            <p class="fp-kicker">Agent Ops</p>
            <div class="fp-block-title-row">
              <h2 class="fp-block-title">Agent 任务</h2>
              <router-link class="fp-block-link" to="/agent">进入研究 ›</router-link>
            </div>
          </div>
          <div v-if="tasks.loading" class="ov-loading">载入中…</div>
          <div v-else-if="tasks.error" class="error-block">数据不可用 · <button type="button" class="ov-retry" @click="loadTasks">重试</button></div>
          <ul v-else-if="tasks.items.length" class="fp-rows">
            <li v-for="task in tasks.items" :key="task.task_id" class="fp-row">
              <router-link class="fp-row-link" to="/agent">
                <span class="fp-row-title" :title="task.prompt">{{ clipPrompt(task.prompt) }}</span>
                <span class="fp-row-status" :class="{ 'is-running': task.status === 'running' }">{{ taskStatusLabel(task.status) }}</span>
                <span class="num fp-row-time">{{ shortTime(task.created_at) }}</span>
              </router-link>
            </li>
          </ul>
          <div v-else class="empty-block">暂无 Agent 任务</div>
        </section>
      </div>
    </div>

    <!-- 次级信息条：批量态/任务态/最新活动（全部实数据；皆无数据时整体不渲染） -->
    <OverviewStatusBar :facts="statusFacts" :right="refreshHint" />
  </div>
</template>

<script>
import { listAccounts } from '@/api/paper';
import { getProgress } from '@/api/batch';
import { fetchReportLibrary } from '@/api/report';
import { listStrategies } from '@/api/strategies';
import { listTasks } from '@/api/agent';
import {
  summarizeAccounts, accountReturnPctPoints, reportReturnPctPoints,
  formatPctPoints, formatMoney, shortTime, progressPercent
} from '@/lib/overview';
import FrontPageBand from '@/components/overview/FrontPageBand.vue';
import OverviewStatusBar from '@/components/overview/OverviewStatusBar.vue';

const SOURCE_LABEL = { batch: '批量', job: '单次', paper: '模拟盘' };
const AGENT_STATUS_LABEL = {
  running: '执行中', completed: '已完成', failed: '失败',
  cancelled: '已取消', interrupted: '已中断'
};
const PROGRESS_POLL_MS = 5000;

export default {
  name: 'OverviewHome',
  components: { FrontPageBand, OverviewStatusBar },
  data() {
    return {
      accounts: { loading: true, error: false, items: [] },
      progress: { loading: true, error: false, data: null },
      reports: { loading: true, error: false, items: [], total: null },
      tasks: { loading: true, error: false, items: [] },
      strategyTotal: null,
      pollTimer: null,
      reqSeq: 0, // 乱序守卫序号（ReportLibrary.fetchList 同款）：仅守卫 loadProgress
      dayKey: new Date().toDateString() // 跨午夜巡检的日期锚（计划 2 台账 7）
    };
  },
  computed: {
    todayLabel() {
      // 依 dayKey 而非渲染时刻：页面挂过午夜时由 _dayTimer 推进 dayKey，标签随之刷新
      return new Date(this.dayKey).toLocaleDateString('zh-CN', {
        year: 'numeric', month: 'long', day: 'numeric', weekday: 'long'
      });
    },
    kpi() { return summarizeAccounts(this.accounts.items); },
    pct() { return progressPercent(this.progress.data); },
    progressDone() { return (this.progress.data && this.progress.data.completed) || 0; },
    progressTotal() { return (this.progress.data && this.progress.data.total) || 0; },
    progressSucceeded() { return (this.progress.data && this.progress.data.succeeded) || 0; },
    progressFailed() { return (this.progress.data && this.progress.data.failed) || 0; },
    progressCurrentName() { return (this.progress.data && this.progress.data.current_name) || ''; },

    /* —— W1-1 白名单新增（纯 computed 聚合/UI 派生，零方法/请求改动） —— */

    // 批量是否在跑（头条带附注 + 状态条 + 右段刷新提示共用）
    batchRunning() { return !!(this.progress.data && this.progress.data.batch_running === true); },
    // 最新活动 = 报告与 Agent 任务两源 created_at 最大值（ISO 字符串可字典序比较）；皆无 → null
    latestActivity() {
      let max = null;
      for (const item of this.reports.items) {
        const t = item && item.created_at;
        if (typeof t === 'string' && (max == null || t > max)) max = t;
      }
      for (const task of this.tasks.items) {
        const t = task && task.created_at;
        if (typeof t === 'string' && (max == null || t > max)) max = t;
      }
      return max;
    },
    latestActivityLabel() { return this.latestActivity ? shortTime(this.latestActivity) : '—'; },
    // 执行中 Agent 任务数（状态条事实段）
    runningTaskCount() { return this.tasks.items.filter((t) => t && t.status === 'running').length; },
    // 头条带六格：账户总市值/运行账户 ← listAccounts；策略/报告总数 ← 对应 total；
    // 最新活动 ← 两源时间极值；批量 ← getProgress。缺值一律 '—'，不拿 0 冒充。
    bandCells() {
      const acctPending = this.accounts.loading || this.accounts.error;
      const batchPending = this.progress.data == null;
      const batchNote = batchPending ? '' : [`${this.pct}%`, this.batchRunning ? '运行中' : ''].filter(Boolean).join(' · ');
      return [
        { kicker: 'Total Value', label: '模拟盘总市值', value: acctPending ? '—' : formatMoney(this.kpi.totalValue), note: '' },
        { kicker: 'Accounts', label: '运行中账户', value: acctPending ? '—' : `${this.kpi.running} / ${this.kpi.count}`, note: '' },
        { kicker: 'Strategies', label: '策略总数', value: this.strategyTotal == null ? '—' : String(this.strategyTotal), note: '' },
        { kicker: 'Reports', label: '报告总数', value: this.reports.error || this.reports.total == null ? '—' : String(this.reports.total), note: '' },
        { kicker: 'Latest', label: '最新活动', value: this.latestActivityLabel, note: '' },
        { kicker: 'Batch', label: '批量任务', value: batchPending ? '—' : `${this.progressDone} / ${this.progressTotal}`, note: batchNote }
      ];
    },
    // 状态条事实段：无数据支撑的段直接缺席（不渲染 '—' 占位，避免悬空信息）
    statusFacts() {
      const facts = [];
      if (this.progress.data != null) {
        facts.push(this.batchRunning ? '批量 运行中' : '批量 空闲');
      }
      if (!this.tasks.loading && !this.tasks.error) {
        facts.push(`执行中任务 ${this.runningTaskCount}`);
      }
      if (this.latestActivity) {
        facts.push(`最新活动 ${this.latestActivityLabel}`);
      }
      return facts;
    },
    // 右段刷新提示：仅在批量轮询确实在跑时出现（时长取自轮询常量，不硬编码）
    refreshHint() { return this.batchRunning ? `自动刷新 · ${PROGRESS_POLL_MS / 1000}s` : ''; }
  },
  created() {
    // 跨午夜巡检（计划 2 台账 7）：概览是常驻头版，挂过午夜日期标签须自动推进
    this._dayTimer = setInterval(() => {
      const now = new Date().toDateString();
      if (now !== this.dayKey) this.dayKey = now;
    }, 60_000);
  },
  mounted() {
    this.loadAccounts();
    this.loadProgress();
    this.loadReports();
    this.loadTasks();
    this.loadStrategyTotal();
  },
  beforeUnmount() {
    // 卸载即作废在途响应：迟到响应不得在组件销毁后重启轮询
    this.reqSeq += 1;
    this.stopPolling();
    clearInterval(this._dayTimer);
    this._dayTimer = null;
  },
  methods: {
    formatMoney,
    shortTime,
    sourceLabel(source) { return SOURCE_LABEL[source] || source || '—'; },
    taskStatusLabel(status) { return AGENT_STATUS_LABEL[status] || status || '—'; },
    clipPrompt(prompt) {
      const text = String(prompt || '').replace(/\s+/g, ' ').trim();
      return text.length > 40 ? `${text.slice(0, 40)}…` : text || '—';
    },
    accountArrow(acct) { return formatPctPoints(accountReturnPctPoints(acct)); },
    reportArrow(item) { return formatPctPoints(reportReturnPctPoints(item)); },
    async loadAccounts() {
      this.accounts = { ...this.accounts, loading: true };
      try {
        const res = await listAccounts();
        this.accounts = { loading: false, error: false, items: (res && res.accounts) || [] };
      } catch (err) {
        this.accounts = { loading: false, error: true, items: [] };
      }
    },
    async loadProgress() {
      // 乱序守卫（ReportLibrary.fetchList 同款）：轮询 tick 与慢响应重叠时
      // 旧请求可能后到——发放递增序号，响应与轮询启停副作用仅在仍属最新
      // 请求时生效，过期响应整包丢弃（含 start/stopPolling）。
      const seq = (this.reqSeq += 1);
      this.progress = { ...this.progress, loading: true };
      try {
        const res = await getProgress();
        if (seq !== this.reqSeq) return; // 已被更新请求取代：迟到响应整包丢弃
        const data = (res && res.progress) || {};
        this.progress = { loading: false, error: false, data };
        if (data.batch_running === true) this.startPolling();
        else this.stopPolling();
      } catch (err) {
        if (seq !== this.reqSeq) return; // 被取代请求的失败同样丢弃，不污染错误态
        this.progress = { loading: false, error: true, data: null };
        this.stopPolling();
      }
    },
    async loadReports() {
      this.reports = { ...this.reports, loading: true };
      try {
        const res = await fetchReportLibrary({ limit: 6 });
        this.reports = {
          loading: false, error: false,
          items: (res && res.items) || [], total: (res && res.total) || 0
        };
      } catch (err) {
        this.reports = { loading: false, error: true, items: [], total: null };
      }
    },
    async loadTasks() {
      this.tasks = { ...this.tasks, loading: true };
      try {
        const res = await listTasks(5);
        this.tasks = { loading: false, error: false, items: (res && res.tasks) || [] };
      } catch (err) {
        this.tasks = { loading: false, error: true, items: [] };
      }
    },
    async loadStrategyTotal() {
      try {
        const res = await listStrategies({ limit: 1 });
        // 缺 total = 缺值（模板 null→'—'），不得拿 0 冒充；0 本身是合法真值
        this.strategyTotal = res && res.total != null ? res.total : null;
      } catch (err) {
        this.strategyTotal = null;
      }
    },
    startPolling() {
      if (this.pollTimer) return;
      this.pollTimer = setInterval(() => { this.loadProgress(); }, PROGRESS_POLL_MS);
    },
    stopPolling() {
      if (this.pollTimer) { clearInterval(this.pollTimer); this.pollTimer = null; }
    }
  }
};
</script>

<style scoped>
/* W1-1 晨报头版：报头(2px 正典下沿) → 头条带(FrontPageBand) → 双栅 → 状态条。
   颜色全走 v2 令牌零裸 hex；旧统一 card 壳废弃，块间以 hairline 分隔。 */
.overview-home {
  width: 100%;
  max-width: var(--page-max);
  margin: 0 auto;
  display: flex;
  flex-direction: column;
}

/* Z1 报头 · 头版语：eyebrow → 大标（正典逐字），日期线居右 */
.fp-mast {
  display: flex; justify-content: space-between; align-items: flex-end;
  gap: var(--sp-4);
  padding-bottom: var(--sp-2);
  border-bottom: var(--rule-w) solid var(--rule);
}
.fp-eyebrow {
  margin: 0; font-family: var(--font-mono); font-size: var(--fs-meta);
  letter-spacing: 0.18em; text-transform: uppercase; color: var(--ink-3);
}
.fp-title {
  font-family: var(--font-display);
  font-size: var(--fs-title);
  font-weight: 700;
  margin: 2px 0 0;
  color: var(--ink);
}
/* 日期线（旧 .ov-date 钩子类保留）：mono 方言 */
.ov-date {
  font-family: var(--font-mono); font-size: var(--fs-meta); color: var(--ink-3);
  white-space: nowrap;
}

/* 主板块双栅：主栏 2fr（模拟盘/最新报告）+ 侧栏 1fr（批量/Agent）；
   ≤900px 退化为单列（头版读法：先故事后运营） */
.fp-grid {
  display: grid;
  grid-template-columns: minmax(0, 2fr) minmax(0, 1fr);
  gap: var(--sp-4) var(--sp-5);
  align-items: start;
  padding-top: var(--sp-4);
}
.fp-col { min-width: 0; display: flex; flex-direction: column; gap: var(--sp-4); }

/* 块间 hairline 分隔（非卡壳）：同栏相邻块之间画线，首块不画 */
.fp-col > .fp-block + .fp-block {
  border-top: 1px solid var(--hairline);
  padding-top: var(--sp-3);
}

/* 块头：mono kicker（正典 10px/.18em/uppercase/ink-3）→ 块名 + 入口链接 */
.fp-block-head { margin-bottom: var(--sp-2); }
.fp-kicker {
  margin: 0; font-family: var(--font-mono); font-size: var(--fs-meta);
  letter-spacing: 0.18em; text-transform: uppercase; color: var(--ink-3);
}
.fp-block-title-row {
  display: flex; align-items: baseline; justify-content: space-between;
  gap: var(--sp-3); margin-top: 2px;
}
.fp-block-title {
  font-family: var(--font-display);
  font-size: var(--fs-lead);
  font-weight: 700;
  margin: 0;
  color: var(--ink);
}
.fp-block-link {
  font-size: var(--fs-meta); color: var(--ink-2); text-decoration: none;
  white-space: nowrap;
}
.fp-block-link:hover { color: var(--accent); }

.ov-loading { font-size: var(--fs-body); color: var(--ink-3); }
.ov-retry {
  border: 1px solid var(--hairline);
  background: var(--surface);
  color: var(--ink);
  font-size: var(--fs-meta);
  padding: 2px 8px;
  cursor: pointer;
}

/* 排印列表行：hairline 行分隔，标题单行截断 + :title，数字右锚 tabular */
.fp-rows { list-style: none; margin: 0; padding: 0; }
.fp-row + .fp-row { border-top: 1px solid var(--hairline); }
.fp-row-link {
  display: flex; align-items: baseline; gap: var(--sp-3);
  padding: var(--sp-2) 0;
  text-decoration: none; color: var(--ink);
}
.fp-row-link:hover .fp-row-title { color: var(--accent); text-decoration: underline; }
.fp-row-title {
  flex: 1; min-width: 0;
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
  font-size: var(--fs-body);
}
.fp-row-value { color: var(--ink-2); font-size: var(--fs-meta); white-space: nowrap; }
/* ▲▼ 涨跌：色+符号+字重三通道（.up/.down/.flat 为全局语义类） */
.fp-row-delta {
  min-width: 64px; text-align: right;
  font-size: var(--fs-body); white-space: nowrap;
}
.fp-row-tag {
  font-family: var(--font-mono); font-size: var(--fs-meta); color: var(--ink-3);
  border: 1px solid var(--hairline);
  padding: 0 4px;
  white-space: nowrap;
}
.fp-row-time { color: var(--ink-3); font-size: var(--fs-meta); white-space: nowrap; }
.fp-row-status { font-size: var(--fs-meta); color: var(--ink-3); white-space: nowrap; }
.fp-row-status.is-running { color: var(--accent); font-weight: 700; }

/* 批量任务块：大数字进度（folio 谱系 gold）+ 细轨 + meta 行 */
.fp-progress-count { margin: 0 0 var(--sp-2); line-height: 1.2; }
.fp-progress-done {
  font-family: var(--font-mono); font-size: var(--fs-title); font-weight: 700;
  color: var(--gold);
}
.fp-progress-total { font-family: var(--font-mono); font-size: var(--fs-lead); color: var(--ink-3); }
.ov-progress-track { height: 4px; background: var(--surface-2); }
.ov-progress-fill { height: 100%; background: var(--accent); }
.fp-progress-meta {
  margin: var(--sp-2) 0 0;
  font-size: var(--fs-meta); color: var(--ink-3);
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}

/* 状态条与双栅的间距（组件自带 hairline 上沿） */
.overview-home > .ov-statusbar { margin-top: var(--sp-4); }

/* ≤900px：双栅退化单列；报头日期换行至题下 */
@media (max-width: 900px) {
  .fp-grid { grid-template-columns: 1fr; gap: var(--sp-4); }
  .fp-mast { flex-wrap: wrap; gap: var(--sp-1) var(--sp-4); }
}
</style>