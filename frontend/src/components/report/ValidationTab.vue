<template>
  <div class="validation-tab">
    <div v-if="loading" class="tab-state">加载验证统计（固定种子，可能需数秒）…</div>
    <div v-else-if="error" class="tab-state error">⚠ 验证统计加载失败：{{ error }}</div>
    <template v-else-if="data">
      <p v-if="notes.length" class="report-notice">⚠ {{ notes.join('；') }}</p>

      <!-- MC 分位带 -->
      <section class="fig-section">
        <div class="fig-title">
          <p class="fig-eyebrow">Valid 01</p>
          <h3>蒙特卡洛重排（区间条 = p5–p95 分位带，菱形 = 实际值）</h3>
          <p class="fig-note">日收益随机重排 {{ mcNSim }} 次；总收益对重排退化（Π(1+r) 与顺序无关），变异体现在回撤带</p>
        </div>
        <div v-if="mcDegraded" class="report-notice">⚠ {{ mcNote }}</div>
        <div v-else class="band-grid">
          <div class="band-block">
            <p class="band-label">总收益</p>
            <div ref="mcTrChart" class="fig-box fig-band"></div>
            <p class="band-cap">实际 {{ pct(mc.actual && mc.actual.total_return, 2) }}
              ｜ 实际值分位 {{ pctNum(mc.percentileOf && mc.percentileOf.total_return) }}</p>
          </div>
          <div class="band-block">
            <p class="band-label">最大回撤</p>
            <div ref="mcDdChart" class="fig-box fig-band"></div>
            <p class="band-cap">实际 {{ pct(mc.actual && mc.actual.max_drawdown, 2) }}
              ｜ 实际值分位 {{ pctNum(mc.percentileOf && mc.percentileOf.max_drawdown) }}</p>
          </div>
        </div>
      </section>

      <!-- bootstrap CI -->
      <section class="fig-section">
        <div class="fig-title">
          <p class="fig-eyebrow">Valid 02</p>
          <h3>Bootstrap 重采样置信区间</h3>
          <p class="fig-note">有放回重采样 {{ boot.n_bootstrap || '—' }} 次（与样本等长）</p>
        </div>
        <div v-if="bootDegraded" class="report-notice">⚠ {{ boot.note || 'bootstrap 不可用' }}</div>
        <div v-else class="metrics-wrap">
          <table class="metrics-table">
            <tbody>
              <tr><td class="metric-key">年化夏普（观测）</td><td class="metric-val mono">{{ fixed(boot.observed_sharpe, 3) }}</td></tr>
              <tr><td class="metric-key">夏普 {{ confText }} 置信区间</td>
                <td class="metric-val mono">[{{ fixed(boot.sharpe_ci && boot.sharpe_ci.lower, 3) }}, {{ fixed(boot.sharpe_ci && boot.sharpe_ci.upper, 3) }}]</td></tr>
              <tr><td class="metric-key">最大回撤（观测）</td><td class="metric-val mono">{{ pct(boot.observed_max_drawdown, 2) }}</td></tr>
              <tr><td class="metric-key">最大回撤 {{ confText }} 置信区间</td>
                <td class="metric-val mono">[{{ pct(boot.max_drawdown_ci && boot.max_drawdown_ci.lower, 2) }}, {{ pct(boot.max_drawdown_ci && boot.max_drawdown_ci.upper, 2) }}]</td></tr>
            </tbody>
          </table>
        </div>
        <p v-if="!bootDegraded && boot.note" class="fig-note">注：{{ boot.note }}</p>
      </section>

      <!-- walk-forward 分段 -->
      <section class="fig-section">
        <div class="fig-title">
          <p class="fig-eyebrow">Valid 03</p>
          <h3>Walk-Forward 分段稳健性</h3>
          <p class="fig-note">净值等分 {{ segments.length }} 段（边界日收益归后段）；固定种子 {{ data.seed }}</p>
        </div>
        <div v-if="segmentsDegraded" class="report-notice">⚠ {{ wfNote }}</div>
        <div v-else class="ledger-wrap">
          <table class="ledger">
            <thead>
              <tr>
                <th>段</th><th>区间</th>
                <th class="num-col">收益</th><th class="num-col">夏普</th>
                <th class="num-col">最大回撤</th><th class="num-col">交易日</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="seg in segments" :key="seg.segment">
                <td class="mono">{{ seg.segment }}</td>
                <td class="mono">{{ seg.start_date || '—' }} ~ {{ seg.end_date || '—' }}</td>
                <td class="num-col mono" :class="signedCls(seg.return)">{{ pct(seg.return, 2) }}</td>
                <td class="num-col mono">{{ seg.sharpe == null ? '—' : Number(seg.sharpe).toFixed(2) }}</td>
                <td class="num-col mono">{{ pct(seg.max_drawdown, 2) }}</td>
                <td class="num-col mono">{{ seg.return_observations }}</td>
              </tr>
            </tbody>
          </table>
          <ul v-if="segmentNotes.length" class="note-list">
            <li v-for="(n, i) in segmentNotes" :key="i">{{ n }}</li>
          </ul>
        </div>
      </section>
    </template>
    <div v-else class="tab-state">暂无验证数据</div>
  </div>
</template>

<script>
import * as echarts from 'echarts';
import { fetchReportSection } from '@/api/report';
import {
  readChartTokens, areaFill, axisTokens, tooltipTokens, onThemeFlip,
} from '@/theme/chartTheme';

function isDegraded(x) {
  return !x || (typeof x === 'object' && x.value === null && x.note != null);
}

function numOrNull(v) {
  if (v == null || v === '') return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
}

export default {
  name: 'ValidationTab',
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
    notes() { return (this.data && Array.isArray(this.data.notes)) ? this.data.notes : []; },
    mc() {
      const m = this.data && this.data.monte_carlo;
      if (isDegraded(m)) return { degraded: true, note: (m && m.note) || '蒙特卡洛不可用' };
      const pct = m && m.percentiles || {};
      return {
        degraded: false,
        pTr: pct.total_return || {},
        pDd: pct.max_drawdown || {},
        actual: (m && m.actual) || {},
        percentileOf: (m && m.actual_percentile) || {},
        n: (m && m.n_simulations) || null,
      };
    },
    mcDegraded() { return this.mc.degraded; },
    mcNote() { return this.mc.note || ''; },
    mcNSim() { return this.mc.n != null ? this.mc.n : '—'; },
    boot() { return (this.data && this.data.bootstrap) || {}; },
    bootDegraded() { return isDegraded(this.boot); },
    confText() {
      const c = Number(this.boot.confidence);
      return Number.isFinite(c) ? `${(c * 100).toFixed(0)}%` : '95%';
    },
    wf() { return this.data && this.data.walk_forward; },
    segmentsDegraded() {
      // 成功形态是数组；降级形态 {value:null, note}（risk_xray._degraded 同形）
      return !Array.isArray(this.wf);
    },
    segments() { return Array.isArray(this.wf) ? this.wf : []; },
    wfNote() { return (this.wf && this.wf.note) || 'walk-forward 不可用'; },
    segmentNotes() {
      return this.segments.filter((s) => s && s.note).map((s) => `第 ${s.segment} 段：${s.note}`);
    },
  },
  created() {
    // 主题翻面重绘：双分位带作废重建；面板隐藏时 0 宽守卫跳过，
    // charts 已清空 → 下次 onTabActivate 走补 init 路径重建
    onThemeFlip(this, () => {
      this.disposeCharts();
      this.initBands();
    });
  },
  beforeUnmount() {
    this.disposeCharts();
  },
  methods: {
    fixed(v, d) { const n = numOrNull(v); return n == null ? '—' : n.toFixed(d); },
    pct(v, d) { const n = numOrNull(v); return n == null ? '—' : `${(n * 100).toFixed(d)}%`; },
    pctNum(v) {
      const n = numOrNull(v);
      return n == null ? '—' : `${(n * 100).toFixed(1)}%`;
    },
    signedCls(v) {
      const n = numOrNull(v);
      if (n == null || n === 0) return '';
      return n > 0 ? 'pos' : 'neg';
    },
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
          if (this.data && !Object.keys(this.charts).length) this.initBands();
          this.resize();
        });
        return;
      }
      if (this.pendingKey === key) return; // 同一 key 在途请求去重
      this.pendingKey = key;
      this.loading = true;
      this.error = '';
      try {
        const res = await fetchReportSection(this.source, this.id, 'validation');
        if (res && res.ok === false) {
          this.error = (res.error && (res.error.message || res.error)) || '验证接口返回失败';
          this.data = null;
        } else {
          this.data = res;
          this.loadedKey = key;
          this.disposeCharts();
          this.$nextTick(() => this.initBands());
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
    initBands() {
      if (this.mcDegraded) return;
      this.initBand('mcTrChart', 'mcTr', this.mc.pTr, this.mc.actual.total_return, true);
      this.initBand('mcDdChart', 'mcDd', this.mc.pDd, this.mc.actual.max_drawdown, false);
    },
    initBand(refName, chartKey, band, actual, isReturn) {
      const el = this.$refs[refName];
      if (!el || !el.clientWidth) return;
      const vals = [band.p5, band.p50, band.p95].map(numOrNull);
      if (vals.some((v) => v == null)) return;
      const [p5, p50, p95] = vals;
      const actualNum = numOrNull(actual);
      const fmt = (v) => (v == null ? '—' : `${(Number(v) * 100).toFixed(2)}%`);
      const t = readChartTokens();
      const ax = axisTokens(t);
      const chart = echarts.init(el);
      this.charts[chartKey] = chart;
      chart.setOption({
        grid: { left: 6, right: 16, top: 10, bottom: 20, containLabel: true },
        tooltip: {
          trigger: 'item',
          ...tooltipTokens(t),
          formatter: () => `p5 ${fmt(p5)}<br/>p50 ${fmt(p50)}<br/>p95 ${fmt(p95)}`
            + (actualNum == null ? '' : `<br/>实际 ${fmt(actualNum)}`),
        },
        xAxis: {
          type: 'value', scale: true, ...ax,
          axisLabel: { fontSize: 10, formatter: (v) => `${(v * 100).toFixed(isReturn ? 0 : 0)}%`, ...ax.axisLabel },
        },
        yAxis: {
          type: 'category', data: ['p5 – p95'], ...ax, axisTick: { show: false },
          axisLine: { show: false }, axisLabel: { fontSize: 10, ...ax.axisLabel },
        },
        series: [
          {
            name: '分位带', type: 'custom',
            renderItem: (params, api) => {
              const lo = api.value(0); const mid = api.value(1); const hi = api.value(2);
              const y = api.coord([lo, 0])[1];
              const xlo = api.coord([lo, 0])[0];
              const xhi = api.coord([hi, 0])[0];
              const xmid = api.coord([mid, 0])[0];
              const h = 18;
              return {
                type: 'group',
                children: [
                  { type: 'rect',
                    shape: { x: xlo, y: y - h / 2, width: Math.max(xhi - xlo, 1), height: h },
                    style: { fill: areaFill(t.s1, 0.12), stroke: t.s1, lineWidth: 1 } },
                  { type: 'line',
                    shape: { x1: xmid, y1: y - h / 2 - 3, x2: xmid, y2: y + h / 2 + 3 },
                    style: { stroke: t.ink2, lineWidth: 2 } },
                ],
              };
            },
            data: [[p5, p50, p95, 0]],
            encode: { x: [0, 1, 2], y: 3 },
          },
          {
            name: '实际值', type: 'scatter', symbol: 'diamond', symbolSize: 14,
            data: actualNum == null ? [] : [[actualNum, 0]],
            itemStyle: { color: t.s1 },
          },
        ],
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
.validation-tab { display: flex; flex-direction: column; gap: 30px; }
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
.band-grid { display: grid; grid-template-columns: 1fr; gap: 16px; }
@media (min-width: 900px) { .band-grid { grid-template-columns: 1fr 1fr; } }
.band-block { min-width: 0; }
.band-label { margin: 0 0 6px; font-size: 12px; font-weight: 600; color: var(--ink-2); }
.fig-box { border: 1px solid var(--hairline); background: var(--surface); }
.fig-band { height: 110px; }
.band-cap { margin: 6px 0 0; font-size: 11px; color: var(--ink-3); font-family: var(--font-mono); }
.metrics-wrap { overflow-x: auto; border: 1px solid var(--hairline); }
.metrics-table { width: 100%; border-collapse: collapse; font-size: 12px; }
.metrics-table td { border-bottom: 1px solid var(--hairline); padding: 7px 12px; }
.metrics-table tr:last-child td { border-bottom: none; }
.metric-key { width: 50%; background: var(--surface-2); color: var(--ink-2); font-family: var(--font-mono); }
.metric-val { text-align: right; font-variant-numeric: tabular-nums; color: var(--gold); }
.ledger-wrap { max-height: 440px; overflow: auto; border: 1px solid var(--hairline); }
.ledger { width: 100%; min-width: 640px; border-collapse: collapse; font-size: 12px; }
.ledger thead th {
  position: sticky; top: 0; background: var(--surface-2);
  color: var(--ink); text-align: left; padding: 8px 12px;
  font-weight: 600; border-bottom: 1px solid var(--hairline);
}
.ledger td { padding: 7px 12px; border-top: 1px solid var(--hairline);
  color: var(--ink); }
.ledger .num-col, .ledger th.num-col { text-align: right; }
/* 分段收益带符号涨跌语法 v2（红涨绿跌）：正 = 700 up 红，负 = down 绿 */
.ledger .pos { color: var(--up); font-weight: 700; }
.ledger .neg { color: var(--down); }
.mono { font-family: var(--font-mono); }
.note-list { margin: 10px 12px; padding-left: 18px; font-size: 12px; color: var(--ink-3); }
.note-list li { margin: 3px 0; }
</style>
