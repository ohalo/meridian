<template>
  <div class="attribution-tab">
    <div v-if="loading" class="tab-state">加载归因数据…</div>
    <div v-else-if="error" class="tab-state error">⚠ 归因加载失败：{{ error }}</div>
    <template v-else-if="data">
      <!-- 回归卡 -->
      <section class="fig-section">
        <div class="fig-title">
          <p class="fig-eyebrow">Attr 01</p>
          <h3>因子回归（全样本 OLS，基准=策略对基准日收益）</h3>
          <p class="fig-note">日收益由净值差分推得；成对剔除非有限日</p>
        </div>
        <div v-if="factorDegraded" class="report-notice">⚠ {{ (data.factor && data.factor.note) || '因子回归不可用' }}</div>
        <template v-else>
          <div class="stat-grid">
            <div class="stat-cell"><p class="stat-label">Beta</p><p class="stat-value">{{ fixed(factor.beta, 3) }}</p></div>
            <div class="stat-cell"><p class="stat-label">Alpha（日）</p><p class="stat-value">{{ pct(factor.alpha, 3) }}</p></div>
            <div class="stat-cell"><p class="stat-label">Alpha（年化）</p><p class="stat-value">{{ pct(factor.alpha_annualized, 2) }}</p></div>
            <div class="stat-cell"><p class="stat-label">α t 统计量</p><p class="stat-value">{{ fixed(factor.alpha_t_stat, 2) }}</p></div>
            <div class="stat-cell"><p class="stat-label">R²</p><p class="stat-value">{{ fixed(factor.r_squared, 3) }}</p></div>
            <div class="stat-cell"><p class="stat-label">观测数</p><p class="stat-value">{{ factor.n_obs }}</p></div>
          </div>
          <div ref="rollingChart" class="fig-box fig-chart"></div>
        </template>
      </section>

      <!-- Brinson 三因子 -->
      <section class="fig-section">
        <div class="fig-title">
          <p class="fig-eyebrow">Attr 02</p>
          <h3>Brinson 行业归因（末日权重 × 全窗口收益，单期分解）</h3>
          <p class="fig-note">allocation=配置、selection=选股、interaction=交互；三因子可加</p>
        </div>
        <div v-if="brinsonDegraded" class="brinson-degraded">
          <div class="gray-bar">数据不可用</div>
          <p class="report-notice">⚠ {{ brinsonNote }}</p>
        </div>
        <template v-else>
          <div class="stat-grid">
            <div class="stat-cell"><p class="stat-label">组合收益</p><p class="stat-value" :class="signedCls(brinson.portfolio_return)">{{ pct(brinson.portfolio_return, 2) }}</p></div>
            <div class="stat-cell"><p class="stat-label">基准收益</p><p class="stat-value">{{ pct(brinson.benchmark_return, 2) }}</p></div>
            <div class="stat-cell"><p class="stat-label">超额收益</p><p class="stat-value" :class="signedCls(brinson.active_return)">{{ pct(brinson.active_return, 2) }}</p></div>
            <div class="stat-cell"><p class="stat-label">配置</p><p class="stat-value" :class="signedCls(brinson.allocation)">{{ pct(brinson.allocation, 2) }}</p></div>
            <div class="stat-cell"><p class="stat-label">选股</p><p class="stat-value" :class="signedCls(brinson.selection)">{{ pct(brinson.selection, 2) }}</p></div>
            <div class="stat-cell"><p class="stat-label">交互</p><p class="stat-value" :class="signedCls(brinson.interaction)">{{ pct(brinson.interaction, 2) }}</p></div>
          </div>
          <div ref="brinsonChart" class="fig-box fig-chart"></div>
          <ul v-if="brinson.notes && brinson.notes.length" class="note-list">
            <li v-for="(n, i) in brinson.notes" :key="i">{{ n }}</li>
          </ul>
        </template>
      </section>

      <!-- active 曲线 -->
      <section class="fig-section">
        <div class="fig-title">
          <p class="fig-eyebrow">Attr 03</p>
          <h3>主动收益曲线（策略财富 − 基准财富）</h3>
          <p class="fig-note">财富起点 1.0；(1+r) 链乘后取差</p>
        </div>
        <div v-if="cumulativeEmpty" class="report-notice">⚠ {{ (data.cumulative && data.cumulative.note) || '累计曲线不可用' }}</div>
        <div v-else ref="activeChart" class="fig-box fig-chart"></div>
      </section>
    </template>
    <div v-else class="tab-state">暂无归因数据</div>
  </div>
</template>

<script>
import * as echarts from 'echarts';
import { fetchReportSection } from '@/api/report';
import {
  readChartTokens, seriesLine, areaFill, axisTokens, tooltipTokens,
  legendTokens, onThemeFlip,
} from '@/theme/chartTheme';

function isDegraded(x) {
  return !!x && typeof x === 'object' && x.value === null && x.note != null;
}

export default {
  name: 'AttributionTab',
  props: {
    source: { type: String, required: true },
    id: { type: String, required: true },
    capabilities: { type: Object, default: () => ({}) },
  },
  data() {
    return { loading: false, error: '', data: null, loadedKey: '',
      pendingKey: '', charts: {} };
  },
  computed: {
    factor() { return (this.data && this.data.factor) || {}; },
    factorDegraded() {
      const f = this.factor;
      return !this.data || f.beta == null;
    },
    brinson() {
      const b = this.data && this.data.brinson;
      return !isDegraded(b) ? (b || {}) : {};
    },
    brinsonDegraded() {
      const b = this.data && this.data.brinson;
      return !this.data || isDegraded(b) || !Array.isArray(b.sectors);
    },
    brinsonNote() {
      const b = this.data && this.data.brinson;
      return (b && b.note) || 'Brinson 归因不可用';
    },
    cumulative() { return (this.data && this.data.cumulative) || {}; },
    cumulativeEmpty() {
      const c = this.cumulative;
      return !Array.isArray(c.dates) || !c.dates.length;
    },
  },
  created() {
    // 主题翻面重绘：三图全量作废重建；面板隐藏时 0 宽守卫跳过，
    // charts 已清空 → 下次 onTabActivate 走补 init 路径重建
    onThemeFlip(this, () => {
      this.disposeCharts();
      this.initCharts();
    });
  },
  beforeUnmount() {
    this.disposeCharts();
  },
  methods: {
    fixed(v, d) { return Number.isFinite(Number(v)) ? Number(v).toFixed(d) : '—'; },
    pct(v, d) { return Number.isFinite(Number(v)) ? `${(Number(v) * 100).toFixed(d)}%` : '—'; },
    signedCls(v) {
      const n = Number(v);
      if (!Number.isFinite(n) || n === 0) return '';
      return n > 0 ? 'pos' : 'neg';
    },
    // —— 父组件 tab 激活协议 ——
    onTabActivate() {
      this.ensureLoaded(false);
    },
    resize() {
      Object.values(this.charts).forEach((c) => { try { c.resize(); } catch (e) { /* ignore */ } });
    },
    async ensureLoaded(force) {
      const key = `${this.source}|${this.id}`;
      if (!force && this.loadedKey === key) {
        // 在途完成时面板可能隐藏、init 被 0 宽守卫整体跳过（charts 空）：
        // 本调用来自 onTabActivate（面板已可见），charts 空则补 init，否则 resize
        this.$nextTick(() => {
          if (this.data && !Object.keys(this.charts).length) this.initCharts();
          this.resize();
        });
        return;
      }
      if (this.pendingKey === key) return; // 同一 key 在途请求去重
      this.pendingKey = key;
      this.loading = true;
      this.error = '';
      try {
        const res = await fetchReportSection(this.source, this.id, 'attribution');
        if (res && res.ok === false) {
          this.error = (res.error && (res.error.message || res.error)) || '归因接口返回失败';
          this.data = null;
        } else {
          this.data = res;
          this.loadedKey = key;
          this.disposeCharts();
          this.$nextTick(() => this.initCharts());
        }
      } catch (e) {
        const d = e && e.response && e.response.data;
        this.error = (d && d.error && (d.error.message || d.error)) || (e && e.message) || '网络错误';
        this.data = null;
      } finally {
        this.pendingKey = '';
        this.loading = false;
      }
    },
    initCharts() {
      this.initRolling();
      this.initBrinson();
      this.initActive();
    },
    initRolling() {
      const el = this.$refs.rollingChart;
      if (!el || !el.clientWidth) return;
      const rolling = this.factor.rolling;
      if (!Array.isArray(rolling) || !rolling.length) return;
      const dates = Array.isArray(this.cumulative.dates)
        && this.cumulative.dates.length === rolling.length
        ? this.cumulative.dates : rolling.map((_, i) => String(i + 1));
      const t = readChartTokens();
      const ax = axisTokens(t);
      const lg = legendTokens(t);
      const beta = seriesLine(t, 0);
      const alpha = seriesLine(t, 1);
      const chart = echarts.init(el);
      this.charts.rolling = chart;
      chart.setOption({
        tooltip: { trigger: 'axis', ...tooltipTokens(t) },
        legend: { top: 0, right: 4, ...lg, textStyle: { fontSize: 11, ...lg.textStyle } },
        grid: { left: 18, right: 24, top: 32, bottom: 18, containLabel: true },
        xAxis: {
          type: 'category', data: dates, boundaryGap: false,
          ...ax, axisLabel: { fontSize: 10, ...ax.axisLabel },
        },
        yAxis: [
          { type: 'value', name: 'beta', nameTextStyle: { fontSize: 10 },
            ...ax, axisLabel: { fontSize: 10, ...ax.axisLabel } },
          { type: 'value', name: '年化α', nameTextStyle: { fontSize: 10 },
            ...ax, splitLine: { show: false },
            axisLabel: { fontSize: 10, formatter: (v) => `${(v * 100).toFixed(0)}%`, ...ax.axisLabel } },
        ],
        series: [
          { name: '滚动 Beta', type: 'line', showSymbol: false, connectNulls: false,
            data: rolling.map((p) => (p ? p.beta : null)),
            lineStyle: { color: beta.color, width: beta.width, type: beta.type },
            itemStyle: { color: beta.color } },
          { name: '滚动年化α', type: 'line', yAxisIndex: 1, showSymbol: false, connectNulls: false,
            data: rolling.map((p) => (p ? p.alpha_annualized : null)),
            lineStyle: { color: alpha.color, width: alpha.width, type: alpha.type },
            itemStyle: { color: alpha.color } },
        ],
      });
    },
    initBrinson() {
      const el = this.$refs.brinsonChart;
      if (!el || !el.clientWidth || this.brinsonDegraded) return;
      const sectors = this.brinson.sectors || [];
      if (!sectors.length) return;
      const t = readChartTokens();
      const ax = axisTokens(t);
      const lg = legendTokens(t);
      const chart = echarts.init(el);
      this.charts.brinson = chart;
      const names = sectors.map((s) => s.sector);
      const mk = (name, key, color) => ({
        name, type: 'bar', barMaxWidth: 14,
        data: sectors.map((s) => s[key]),
        itemStyle: { color },
      });
      chart.setOption({
        tooltip: {
          trigger: 'axis', axisPointer: { type: 'shadow' },
          ...tooltipTokens(t),
          valueFormatter: (v) => (Number.isFinite(Number(v)) ? `${(Number(v) * 100).toFixed(2)}%` : '—'),
        },
        legend: { top: 0, right: 4, ...lg, textStyle: { fontSize: 11, ...lg.textStyle } },
        grid: { left: 18, right: 18, top: 32, bottom: 18, containLabel: true },
        xAxis: {
          type: 'category', data: names, ...ax,
          axisLabel: { fontSize: 10, interval: 0, rotate: names.length > 6 ? 28 : 0, ...ax.axisLabel },
        },
        yAxis: {
          type: 'value', ...ax,
          axisLabel: { fontSize: 10, formatter: (v) => `${(v * 100).toFixed(1)}%`, ...ax.axisLabel },
        },
        series: [
          // 三并列柱取系列三色（s1/s2/s3）：归因分量非涨跌语义，用系列色避红绿防混（§12.4）
          mk('配置 allocation', 'allocation', t.s1),
          mk('选股 selection', 'selection', t.s2),
          mk('交互 interaction', 'interaction', t.s3),
        ],
      });
    },
    initActive() {
      const el = this.$refs.activeChart;
      if (!el || !el.clientWidth || this.cumulativeEmpty) return;
      const t = readChartTokens();
      const ax = axisTokens(t);
      const active = seriesLine(t, 2);
      const chart = echarts.init(el);
      this.charts.active = chart;
      chart.setOption({
        tooltip: { trigger: 'axis', ...tooltipTokens(t) },
        grid: { left: 18, right: 18, top: 16, bottom: 18, containLabel: true },
        xAxis: {
          type: 'category', data: this.cumulative.dates, boundaryGap: false,
          ...ax, axisLabel: { fontSize: 10, ...ax.axisLabel },
        },
        yAxis: {
          type: 'value', ...ax,
          axisLabel: { fontSize: 10, formatter: (v) => Number(v).toFixed(2), ...ax.axisLabel },
        },
        series: [{
          name: '主动收益', type: 'line', showSymbol: false, data: this.cumulative.active,
          lineStyle: { color: active.color, width: active.width, type: active.type },
          areaStyle: { color: areaFill(active.color, 0.08) },
          itemStyle: { color: active.color },
          markLine: { silent: true, symbol: 'none', label: { show: false },
            lineStyle: { color: t.hairline, type: 'dashed' }, data: [{ yAxis: 0 }] },
        }],
      });
    },
    disposeCharts() {
      Object.values(this.charts).forEach((c) => { try { c.dispose(); } catch (e) { /* ignore */ } });
      this.charts = {};
    },
  },
};
</script>

<style scoped>
.attribution-tab { display: flex; flex-direction: column; gap: 30px; }
.tab-state { padding: 30px; text-align: center; font-size: 13px; color: var(--ink-2); }
/* 失败态：700 danger（错误族统一）；⚠ 模板已有，不叠加 CSS ✕ */
.tab-state.error { color: var(--danger); font-weight: 700; }
.fig-section { min-width: 0; }
.fig-title { border-left: 4px solid var(--accent); padding-left: 12px; margin-bottom: 12px; }
.fig-eyebrow {
  margin: 0; font-family: var(--font-mono); font-size: 10px; letter-spacing: 0.18em;
  text-transform: uppercase; color: var(--ink-3);
}
.fig-title h3 { margin: 2px 0 0; font-size: 14px; font-weight: 600; color: var(--ink); }
.fig-note { margin: 4px 0 0; font-size: 12px; color: var(--ink-3); }
/* 降级提示：浅彩底删除（⚠ 模板已有），文字走 ink-2 */
.report-notice {
  padding: 10px 12px; background: var(--surface-2); color: var(--ink-2); font-size: 12px;
  border: 1px solid var(--hairline); border-radius: var(--radius-ctl);
}
.stat-grid { display: grid; grid-template-columns: repeat(2, 1fr); gap: 10px; margin-bottom: 14px; }
@media (min-width: 768px) { .stat-grid { grid-template-columns: repeat(6, 1fr); } }
.stat-cell { border: 1px solid var(--hairline); background: var(--surface);
  border-radius: var(--radius-ctl); padding: 10px 12px; }
.stat-label { margin: 0; font-size: 11px; color: var(--ink-2); }
.stat-value { margin: 4px 0 0; font-family: var(--font-mono); font-size: 16px; font-weight: 600;
  font-variant-numeric: tabular-nums; color: var(--gold); }
/* 带符号值涨跌语法 v2（global .up/.down 同源）：正 = 700 up 红，负 = 常规 down 绿 */
.stat-value.pos { color: var(--up); font-weight: 700; }
.stat-value.neg { color: var(--down); font-weight: 400; }
.fig-box { border: 1px solid var(--hairline); background: var(--surface); }
.fig-chart { height: 280px; }
.brinson-degraded .gray-bar {
  height: 120px; display: flex; align-items: center; justify-content: center;
  background: var(--surface-2); color: var(--ink-3);
  border: 1px dashed var(--hairline); border-radius: var(--radius-ctl);
  font-size: 12px; letter-spacing: 0.1em; margin-bottom: 10px;
}
.note-list { margin: 10px 0 0; padding-left: 18px; font-size: 12px; color: var(--ink-3); }
.note-list li { margin: 3px 0; }
</style>
