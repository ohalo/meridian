<template>
  <div class="studio-tab">
    <div v-if="loading" class="tab-state">加载组合工作室数据…</div>
    <div v-else-if="error" class="tab-state error">⚠ 组合工作室加载失败：{{ error }}</div>
    <template v-else-if="data">
      <!-- 风险透视 -->
      <section class="fig-section">
        <div class="fig-title">
          <p class="fig-eyebrow">Studio 01</p>
          <h3>风险透视（Risk X-Ray）</h3>
          <p class="fig-note">{{ xrayNote || '末日持仓集中度 + mv 环比推收益的波动/回撤/尾部/分散画像' }}</p>
        </div>
        <div v-if="xrayDegraded" class="report-notice">⚠ {{ xrayWholeNote }}</div>
        <template v-else>
          <div v-if="degraded(concentration)" class="report-notice">⚠ 集中度：{{ concentration.note }}</div>
          <div v-else class="stat-grid">
            <div class="stat-cell"><p class="stat-label">HHI</p><p class="stat-value">{{ fixed(concentration.hhi, 4) }}</p></div>
            <div class="stat-cell"><p class="stat-label">有效持仓数</p><p class="stat-value">{{ fixed(concentration.effective_n, 1) }}</p></div>
            <div class="stat-cell"><p class="stat-label">Top1 权重</p><p class="stat-value">{{ pct(concentration.top1_weight, 1) }}</p></div>
            <div class="stat-cell"><p class="stat-label">Top3 权重</p><p class="stat-value">{{ pct(concentration.top3_weight, 1) }}</p></div>
          </div>
          <div v-if="degraded(volatility) || degraded(tail)" class="report-notice">
            ⚠ {{ degraded(volatility) ? `波动：${volatility.note}` : `尾部：${tail.note}` }}
          </div>
          <div v-else class="stat-grid">
            <div class="stat-cell"><p class="stat-label">日波动</p><p class="stat-value">{{ pct(volatility.daily_vol, 2) }}</p></div>
            <div class="stat-cell"><p class="stat-label">年化波动</p><p class="stat-value">{{ pct(volatility.annualized_vol, 1) }}</p></div>
            <div class="stat-cell"><p class="stat-label">VaR 95%</p><p class="stat-value neg-cell-text">{{ pct(tail.var_95, 2) }}</p></div>
            <div class="stat-cell"><p class="stat-label">CVaR 95%</p><p class="stat-value neg-cell-text">{{ pct(tail.cvar_95, 2) }}</p></div>
          </div>
          <div v-if="degraded(drawdown) || degraded(diversification)" class="report-notice">
            ⚠ {{ degraded(drawdown) ? `回撤：${drawdown.note}` : `分散比：${diversification.note}` }}
          </div>
          <div v-else class="stat-grid">
            <div class="stat-cell"><p class="stat-label">最大回撤</p><p class="stat-value neg-cell-text">{{ pct(drawdown.max, 1) }}</p>
              <p class="stat-sub">{{ drawdown.max_start }} → {{ drawdown.max_trough }}</p></div>
            <div class="stat-cell"><p class="stat-label">分散比</p><p class="stat-value">{{ fixed(diversification.diversification_ratio, 3) }}</p>
              <p class="stat-sub">Σ|w|·σᵢ / σₚ，&gt;1 表示组合分散生效</p></div>
            <div class="stat-cell"><p class="stat-label">回撤段数</p><p class="stat-value">{{ episodeTotal }}</p>
              <p class="stat-sub">{{ drawdown.episodes && drawdown.episodes.current ? '存在未恢复回撤段' : '全部恢复' }}</p></div>
          </div>
          <ul v-if="xrayNotes.length" class="note-list">
            <li v-for="(n, i) in xrayNotes" :key="i">{{ n }}</li>
          </ul>
        </template>
      </section>

      <!-- 相关性热力 -->
      <section class="fig-section">
        <div class="fig-title">
          <p class="fig-eyebrow">Studio 02</p>
          <h3>持仓日收益相关性热力图</h3>
          <p class="fig-note">成对 Pearson（各自取双方都有收益的观测日）；空窗=共同观测不足或恒价</p>
        </div>
        <div v-if="corrDegraded" class="report-notice">⚠ {{ corrNote }}</div>
        <template v-else>
          <p v-if="corr.truncated" class="fig-note">标的较多，热力图仅展示前 {{ corr.labels.length }} 个</p>
          <div ref="heatChart" class="fig-box fig-heat"></div>
          <p v-if="corr.raw.note" class="fig-note">注：{{ corr.raw.note }}</p>
          <p v-else-if="corr.raw.max_pair" class="fig-note">
            平均|相关| {{ fixed(corr.raw.avg_pairwise_abs, 3) }}；最强相关对
            {{ corr.raw.max_pair.symbols[0] }} × {{ corr.raw.max_pair.symbols[1] }}
            （{{ fixed(corr.raw.max_pair.corr, 3) }}）
          </p>
        </template>
      </section>

      <!-- 调仓笔记 -->
      <section class="fig-section">
        <div class="fig-title">
          <p class="fig-eyebrow">Studio 03</p>
          <h3>调仓笔记（目标 vs 实际逐日差异）</h3>
          <p class="fig-note">换手 = 0.5×Σ|实际−目标|</p>
        </div>
        <div v-if="rebalanceDegraded" class="report-notice">⚠ {{ rebalanceNote }}</div>
        <template v-else>
          <p v-if="rebalanceNote" class="report-notice">⚠ {{ rebalanceNote }}</p>
          <div v-if="summary" class="stat-grid">
            <div class="stat-cell"><p class="stat-label">显著调仓次数</p><p class="stat-value">{{ summary.target_change_count }}</p></div>
            <div class="stat-cell"><p class="stat-label">换手合计</p><p class="stat-value">{{ pct(summary.turnover_total, 2) }}</p></div>
            <div class="stat-cell"><p class="stat-label">日均换手</p><p class="stat-value">{{ pct(summary.turnover_mean, 3) }}</p></div>
            <div class="stat-cell"><p class="stat-label">最大单次换手</p><p class="stat-value">{{ pct(summary.turnover_max, 2) }}</p>
              <p class="stat-sub">{{ summary.largest_rebalance_date || '—' }}</p></div>
          </div>
          <div class="ledger-wrap">
            <table class="ledger">
              <thead>
                <tr><th>日期</th><th class="num-col">换手</th><th>新进</th><th>退出</th><th>最大漂移</th></tr>
              </thead>
              <tbody>
                <tr v-for="(r, i) in rebalances" :key="i">
                  <td class="mono">{{ r.date }}</td>
                  <td class="num-col mono">{{ pct(r.turnover, 3) }}</td>
                  <td class="mono">{{ joinSecs(r.entries) }}</td>
                  <td class="mono">{{ joinSecs(r.exits) }}</td>
                  <td class="mono">{{ r.max_drift && r.max_drift.security
                    ? `${r.max_drift.security} ${signedPct(r.max_drift.delta)}` : '—' }}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </template>
      </section>
    </template>
    <div v-else class="tab-state">暂无工作室数据</div>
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

// 热力 label 字色择底（M-4：库默认黑字——night 深色格 1.21、day 对角线深蓝格 2.58 均不过）：
// inRange 两 stop 同 RGB 仅 alpha 异（accent@0.08 → accent），格有效色 = accent 按 α(v)
// 合成 surface；字色在 ink/surface 取对比度高者（WCAG 公式镜像 tokenContrast 门禁；
// surface 兼图表域 on-accent：day 7.86 / night 8.02——语法同源 tooltipTokens 反白台）
function srgbLin(c) {
  const v = c / 255;
  return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
}
function hexToRgb(hex) {
  const h = String(hex).replace('#', '');
  const f = h.length === 3 ? h.split('').map((c) => c + c).join('') : h;
  return [0, 2, 4].map((i) => parseInt(f.slice(i, i + 2), 16));
}
function relLum(rgb) {
  return 0.2126 * srgbLin(rgb[0]) + 0.7152 * srgbLin(rgb[1]) + 0.0722 * srgbLin(rgb[2]);
}
function contrast(l1, l2) {
  return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
}
// 返回 rich 档名：v∈[-1,1] 映射 α 与 visualMap min/max 同步；改 inRange 色阶须同步此函数
function heatLabelRich(t, v) {
  const a = 0.08 + 0.92 * ((Number(v) + 1) / 2);
  const acc = hexToRgb(t.accent);
  const sur = hexToRgb(t.surface);
  const cell = acc.map((c, k) => c * a + sur[k] * (1 - a));
  const L = relLum(cell);
  return contrast(L, relLum(hexToRgb(t.ink))) >= contrast(L, relLum(sur)) ? 'lblInk' : 'lblSurf';
}

export default {
  name: 'StudioTab',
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
    xray() { return (this.data && this.data.risk_xray) || null; },
    xrayDegraded() { return !this.xray || isDegraded(this.xray); },
    xrayWholeNote() { return (this.xray && this.xray.note) || '风险透视不可用'; },
    concentration() { return (this.xray && this.xray.concentration) || {}; },
    volatility() { return (this.xray && this.xray.volatility) || {}; },
    drawdown() { return (this.xray && this.xray.drawdown) || {}; },
    tail() { return (this.xray && this.xray.tail) || {}; },
    diversification() { return (this.xray && this.xray.diversification) || {}; },
    correlation() { return (this.xray && this.xray.correlation) || {}; },
    xrayNotes() { return (this.xray && Array.isArray(this.xray.notes)) ? this.xray.notes : []; },
    episodeTotal() {
      const ep = this.drawdown.episodes;
      return ep && ep.total != null ? ep.total : '—';
    },
    corrDegraded() { return isDegraded(this.correlation) || !Array.isArray(this.correlation.securities); },
    corrNote() { return this.correlation.note || '相关性不可用'; },
    corr() {
      const c = this.correlation;
      const all = Array.isArray(c.securities) ? c.securities : [];
      const limit = 15;
      const labels = all.slice(0, limit);
      const truncated = all.length > limit;
      const data = [];
      for (let i = 0; i < labels.length; i += 1) {
        const row = (c.matrix && c.matrix[i]) || [];
        for (let j = 0; j < labels.length; j += 1) {
          data.push([j, i, row[j] == null ? null : Number(row[j])]);
        }
      }
      return { labels, data, truncated, note: c.note || '', raw: c };
    },
    rebalance() { return (this.data && this.data.rebalance_notes) || null; },
    rebalanceDegraded() { return !this.rebalance || this.rebalance.value == null; },
    rebalanceNote() { return (this.rebalance && this.rebalance.note) || ''; },
    rebalances() {
      const v = this.rebalance && this.rebalance.value;
      return (v && Array.isArray(v.rebalances)) ? v.rebalances : [];
    },
    summary() {
      const v = this.rebalance && this.rebalance.value;
      return (v && v.summary) || null;
    },
  },
  created() {
    // 主题翻面重绘：热图作废重建；面板隐藏时 0 宽守卫跳过，
    // charts 已清空 → 下次 onTabActivate 走补 init 路径重建
    onThemeFlip(this, () => {
      this.disposeCharts();
      this.initHeatmap();
    });
  },
  beforeUnmount() {
    this.disposeCharts();
  },
  methods: {
    degraded: isDegraded,
    fixed(v, d) { return Number.isFinite(Number(v)) ? Number(v).toFixed(d) : '—'; },
    pct(v, d) { return Number.isFinite(Number(v)) ? `${(Number(v) * 100).toFixed(d)}%` : '—'; },
    signedPct(v) {
      const n = Number(v);
      if (!Number.isFinite(n)) return '—';
      return `${n > 0 ? '+' : ''}${(n * 100).toFixed(2)}%`;
    },
    joinSecs(list) {
      if (!Array.isArray(list) || !list.length) return '—';
      const names = list.map((x) => x.security);
      const shown = names.slice(0, 3).join('、');
      return names.length > 3 ? `${shown} +${names.length - 3}` : shown;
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
          if (this.data && !Object.keys(this.charts).length) this.initHeatmap();
          this.resize();
        });
        return;
      }
      if (this.pendingKey === key) return; // 同一 key 在途请求去重
      this.pendingKey = key;
      this.loading = true;
      this.error = '';
      try {
        const res = await fetchReportSection(this.source, this.id, 'studio');
        if (res && res.ok === false) {
          this.error = (res.error && (res.error.message || res.error)) || '工作室接口返回失败';
          this.data = null;
        } else {
          this.data = res;
          this.loadedKey = key;
          this.disposeCharts();
          this.$nextTick(() => this.initHeatmap());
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
    initHeatmap() {
      const el = this.$refs.heatChart;
      if (!el || !el.clientWidth || this.corrDegraded) return;
      const { labels, data } = this.corr;
      if (!labels.length) return;
      const chart = echarts.init(el);
      this.charts.heat = chart;
      const t = readChartTokens();
      const ax = axisTokens(t);
      const short = (s) => (String(s).length > 9 ? `${String(s).slice(0, 8)}…` : String(s));
      chart.setOption({
        tooltip: {
          ...tooltipTokens(t),
          formatter: (p) => {
            const [j, i, v] = p.data;
            return `${labels[i]} × ${labels[j]}<br/>${v == null ? '—（共同观测不足）' : Number(v).toFixed(3)}`;
          },
        },
        grid: { left: 8, right: 90, top: 8, bottom: 8, containLabel: true },
        // 勘误批一 M-1：两轴 splitArea 显式关闭——矩阵格自身编码位置，条带纯装饰，
        // 且与 alpha-0.08 低端透底交叠斑驳（改前双轴 splitArea 条带系既有）
        xAxis: {
          type: 'category', data: labels.map(short),
          splitArea: { show: false },
          ...ax, axisLabel: { fontSize: 9, rotate: 45, ...ax.axisLabel },
        },
        yAxis: {
          type: 'category', data: labels.map(short),
          splitArea: { show: false },
          ...ax, axisLabel: { fontSize: 9, ...ax.axisLabel },
        },
        visualMap: {
          min: -1, max: 1, calculable: true, right: 4, top: 'center', itemHeight: 120,
          textStyle: { fontSize: 10, color: t.ink2 }, // T10 偏差 2：库默认色不留，令牌覆盖
          // 相关系数单向蓝标尺（裁决 #11：禁红绿 diverging——正相关≠涨）：淡蓝 → accent，负相关淡、正相关深
          inRange: { color: [areaFill(t.accent, 0.08), t.accent] },
        },
        series: [{
          type: 'heatmap', data,
          label: {
            show: labels.length <= 8, fontSize: 8,
            formatter: (p) => (p.data[2] == null
              ? ''
              : `{${heatLabelRich(t, p.data[2])}|${Number(p.data[2]).toFixed(2)}}`),
            // rich 双档 ink/surface——逐格按有效格色对比度择档，双主题可读
            rich: { lblInk: { color: t.ink }, lblSurf: { color: t.surface } },
          },
          itemStyle: { borderColor: t.surface, borderWidth: 1 },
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
.studio-tab { display: flex; flex-direction: column; gap: 30px; }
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
  border: 1px solid var(--hairline); border-radius: var(--radius-ctl); margin-bottom: 10px;
}
.stat-grid { display: grid; grid-template-columns: repeat(2, 1fr); gap: 10px; margin-bottom: 12px; }
@media (min-width: 768px) { .stat-grid { grid-template-columns: repeat(4, 1fr); } }
.stat-cell { border: 1px solid var(--hairline); background: var(--surface);
  border-radius: var(--radius-ctl); padding: 10px 12px; }
.stat-label { margin: 0; font-size: 11px; color: var(--ink-2); }
/* 报告大数字统一金（3C-3 协调者裁决；裁决 #15：CSS 上色不禁，禁的是 API color 字段） */
.stat-value { margin: 4px 0 0; font-family: var(--font-mono); font-size: 16px; font-weight: 600;
  font-variant-numeric: tabular-nums; color: var(--gold); }
/* 风险负值（VaR/CVaR/回撤）：跌语法 --down（3C-3 v2） */
.stat-value.neg-cell-text { color: var(--down); font-weight: 400; }
.stat-sub { margin: 3px 0 0; font-size: 10px; color: var(--ink-3); }
.note-list { margin: 10px 0 0; padding-left: 18px; font-size: 12px; color: var(--ink-3); }
.note-list li { margin: 3px 0; }
.fig-box { border: 1px solid var(--hairline); background: var(--surface); }
.fig-heat { height: 380px; }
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
.mono { font-family: var(--font-mono); }
</style>
