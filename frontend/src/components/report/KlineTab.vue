<template>
  <div class="kline-tab">
    <section class="fig-section">
      <div class="fig-title">
        <p class="fig-eyebrow">Kline 01</p>
        <h3>日 K 线 · 均线 · 成交买卖点</h3>
        <p class="fig-note">
          MA5/MA20/MA60 = 收盘价简单均线（前端本地计算，数据不足期段留空不连线）；
          ▼买 = 当日 low 下方、▲卖 = 当日 high 上方（同日同向多笔归一标记不互相遮蔽，逐笔明细见 tooltip）
        </p>
      </div>

      <div v-if="symbolOptions.length" class="toolbar">
        <label class="toolbar-label" for="kline-symbol-select">标的</label>
        <select id="kline-symbol-select" class="symbol-select"
                :value="selectValue" @change="onSymbolChange">
          <option v-for="s in symbolOptions" :key="s" :value="s">{{ s }}</option>
        </select>
        <span v-if="bars.length" class="fig-note">{{ bars.length }} 根日K · {{ markCount }} 笔成交</span>
      </div>

      <div v-if="loading" class="tab-state">加载行情…</div>
      <div v-else-if="error" class="tab-state error">⚠ K 线加载失败：{{ error }}</div>
      <template v-else-if="data">
        <p v-if="!hasBars" class="report-notice">⚠ {{ degradedNote }}</p>
        <div v-show="hasBars" ref="klineChart" class="fig-box fig-kline"></div>
        <p v-if="hasBars && unmountedMarks" class="fig-note">
          注：{{ unmountedMarks }} 笔成交日期不在行情区间内，未在 K 轴标记
        </p>
      </template>
      <div v-else class="tab-state">暂无行情数据</div>
    </section>
  </div>
</template>

<script>
import * as echarts from 'echarts';
import { fetchReportSection } from '@/api/report';
import { sma, groupMarksByDate } from '@/lib/klineMath';
import {
  readChartTokens, seriesLine, candleStyle, axisTokens, tooltipTokens,
  legendTokens, dataZoomTokens, onThemeFlip,
} from '@/theme/chartTheme';

const MA_WINDOWS = [5, 20, 60]; // 均线周期；线色走 seriesLine(t, 0/1/2) 四线型语法
const ZOOM_BARS = 60; // 默认视窗根数（超出部分收起，inside/slider 可拉开展开）

function numOrNull(v) {
  if (v == null || v === '') return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
}

export default {
  name: 'KlineTab',
  props: {
    source: { type: String, required: true },
    id: { type: String, required: true },
    capabilities: { type: Object, default: () => ({}) },
    // 标的下拉选项来源：报告 payload trades 去重标的（ohlcv 响应仅回带
    // 当前 symbol 一个值，无法枚举全标的——选项从 trades 推导，响应回带
    // symbol 并入兜底）；缺省选中 trades 首标的（= 后端 first_trade_symbol
    // 缺省语义，selectedSymbol 空时不带参、由后端解析）
    trades: { type: Array, default: null },
    // RunReport 点标的跳转（交易/持仓表）传入的外选标的；非空即覆盖本地选择
    symbol: { type: String, default: '' },
  },
  data() {
    return {
      loading: false, error: '', data: null,
      loadedKey: '', pendingKey: '', // 取数去重键 = source|id|symbol
      reqSeq: 0, // 乱序守卫序号：快速连切标的时仅最新一次请求允许提交
      selectedSymbol: '', // '' = 跟随缺省（trades 首标的）
      chart: null,
    };
  },
  computed: {
    symbolOptions() {
      const seen = new Set();
      const out = [];
      const push = (v) => {
        const s = String(v == null ? '' : v).trim();
        if (s && !seen.has(s)) { seen.add(s); out.push(s); }
      };
      for (const t of this.trades || []) push(t && t.code); // 首现序（trades 已归一 .code）
      push(this.symbol); // 外选标的（跳转来的持仓/成交代码，trades 缺失时亦可看）
      push(this.selectedSymbol);
      push(this.data && this.data.symbol); // 响应回带（缺省解析结果）
      return out;
    },
    // 下拉显示值：本地选择 > 响应回带 symbol（缺省解析结果）> 首选项
    // （selectedSymbol 空 = 跟随后端缺省「trades 首标的」，显示同序首项）
    selectValue() {
      return this.selectedSymbol
        || String((this.data && this.data.symbol) || '')
        || this.symbolOptions[0] || '';
    },
    bars() {
      return (this.data && Array.isArray(this.data.bars)) ? this.data.bars : [];
    },
    hasBars() { return this.bars.length > 0; },
    markCount() {
      return (this.data && Array.isArray(this.data.marks)) ? this.data.marks.length : 0;
    },
    degradedNote() {
      if (this.hasBars) return '';
      return (this.data && this.data.note) || '该标的暂无行情数据';
    },
    marksByDate() { return groupMarksByDate(this.data && this.data.marks); },
    unmountedMarks() {
      // 成交日期不在 bars 日期集（区间外）→ 无法挂 K 轴类目，计数透出
      const dateSet = new Set(this.bars.map((b) => String(b.date || '').slice(0, 10)));
      let n = 0;
      for (const m of (this.data && this.data.marks) || []) {
        if (!m || m.date == null) continue;
        if (!dateSet.has(String(m.date).slice(0, 10))) n += 1;
      }
      return n;
    },
  },
  watch: {
    symbol(v) {
      // 外部跳转选标的：变化才重取（同值重复点击由 onTabActivate 兜底）
      const next = String(v || '').trim();
      if (next === this.selectedSymbol) return;
      this.selectedSymbol = next;
      this.ensureLoaded(true);
    },
  },
  created() {
    // 主题翻面重绘：先作废旧图再以当前令牌重建；面板隐藏时 0 宽守卫跳过，
    // chart 已置空 → 下次 onTabActivate 走补 init 路径重建
    onThemeFlip(this, () => {
      this.disposeChart();
      this.initKline();
    });
  },
  beforeUnmount() {
    this.disposeChart();
  },
  methods: {
    onSymbolChange(e) {
      const next = String((e && e.target && e.target.value) || '');
      if (next === this.selectedSymbol) return;
      this.selectedSymbol = next;
      this.ensureLoaded(true);
    },
    // —— 父组件 tab 激活协议（RunReport.selectTab 调用，ValidationTab 同款）——
    onTabActivate() {
      this.ensureLoaded(false);
    },
    resize() {
      if (this.chart) { try { this.chart.resize(); } catch (e) { /* ignore */ } }
    },
    async ensureLoaded(force) {
      const key = `${this.source}|${this.id}|${this.selectedSymbol}`;
      if (!force && this.loadedKey === key) {
        // 已缓存：在途/隐藏期间完成的取数可能因 0 宽守卫未建图（charts 空），
        // 本调用来自 onTabActivate（面板已可见）——空则补 init，否则 resize
        this.$nextTick(() => {
          if (this.hasBars && !this.chart) this.initKline();
          this.resize();
        });
        return;
      }
      if (this.pendingKey === key) return; // 同 key 在途请求去重
      this.pendingKey = key;
      // 乱序守卫：快速连切标的时新请求会覆写 pendingKey，旧请求失控在途——
      // 其响应后到若直接提交会闪旧标的图，其 finally 还会误清新请求的
      // pendingKey/loading。发放递增序号，响应/收尾仅在仍属最新请求时生效。
      const seq = (this.reqSeq += 1);
      this.loading = true;
      this.error = '';
      try {
        const params = {};
        if (this.selectedSymbol) params.symbol = this.selectedSymbol;
        const res = await fetchReportSection(this.source, this.id, 'ohlcv', params);
        if (seq !== this.reqSeq) return; // 已被更新请求取代：迟到响应整包丢弃
        if (res && res.ok === false) {
          this.error = (res.error && (res.error.message || res.error)) || 'ohlcv 接口返回失败';
          this.data = null;
          this.loadedKey = ''; // 失败不作缓存：下次激活重试（缓存路径假定 data 非空）
        } else {
          this.data = res || {};
          this.loadedKey = key;
          this.disposeChart(); // 数据变化：作废旧图，可见时下一 tick 重建
          this.$nextTick(() => this.initKline());
        }
      } catch (e) {
        if (seq !== this.reqSeq) return; // 被取代请求的失败同样丢弃，不污染错误态
        const d = e && e.response && e.response.data;
        this.error = (d && d.error && (d.error.message || d.error)) || (e && e.message) || '网络错误';
        this.data = null;
        this.loadedKey = ''; // 同上：失败不作缓存
      } finally {
        // 仅当前请求收尾：被取代的旧请求不得误清新请求的在途标记
        if (seq === this.reqSeq) {
          if (this.pendingKey === key) this.pendingKey = '';
          this.loading = false;
        }
      }
    },
    initKline() {
      const el = this.$refs.klineChart;
      if (!el || !el.clientWidth) return; // 隐藏容器 0 宽守卫：跳过，待再激活
      if (!this.hasBars) return;
      this.disposeChart();
      const chart = echarts.init(el);
      this.chart = chart;

      const dates = this.bars.map((b) => String(b.date || '').slice(0, 10));
      const candles = this.bars.map((b) => [
        numOrNull(b.open), numOrNull(b.close), numOrNull(b.low), numOrNull(b.high),
      ]);
      const closes = this.bars.map((b) => numOrNull(b.close));
      const barOfDay = new Map();
      this.bars.forEach((b, i) => barOfDay.set(dates[i], b));

      // 买卖点：marks 按日分组 → 每日每向一枚标记（同日同向多笔归一，
      // 不互相遮蔽；逐笔明细进 tooltip）。buy ▼ 挂 low 下方、sell ▲ 挂
      // high 上方，偏移量随当日振幅自适应（平振幅日按价位 0.4% 兜底）。
      const buyPoints = [];
      const sellPoints = [];
      for (const [day, list] of this.marksByDate) {
        const bar = barOfDay.get(day);
        if (!bar) continue; // 区间外成交不挂轴（unmountedMarks 计数透出）
        const low = numOrNull(bar.low);
        const high = numOrNull(bar.high);
        if (low == null || high == null) continue;
        const pad = Math.max((high - low) * 0.2, Math.abs(low) * 0.004);
        const sides = { buy: false, sell: false };
        for (const m of list) {
          const side = String((m && m.side) || '').toLowerCase();
          if (side === 'buy') sides.buy = true;
          else if (side === 'sell') sides.sell = true;
        }
        if (sides.buy) buyPoints.push([day, low - pad]);
        if (sides.sell) sellPoints.push([day, high + pad]);
      }

      const t = readChartTokens();
      const ax = axisTokens(t);
      const lg = legendTokens(t);
      const dz = dataZoomTokens(t);
      const maSeries = MA_WINDOWS.map((window, i) => {
        const line = seriesLine(t, i);
        return {
          name: `MA${window}`, type: 'line', showSymbol: false, connectNulls: false,
          data: sma(closes, window),
          lineStyle: { width: line.width, color: line.color, type: line.type },
          itemStyle: { color: line.color },
        };
      });

      const zoomStart = dates.length > ZOOM_BARS
        ? Math.max(0, (1 - ZOOM_BARS / dates.length) * 100) : 0;

      chart.setOption({
        tooltip: {
          trigger: 'axis',
          axisPointer: { type: 'cross' },
          ...tooltipTokens(t),
          formatter: (params) => {
            const list = Array.isArray(params) ? params : [params];
            const k = list.find((p) => p.seriesType === 'candlestick') || list[0];
            if (!k || k.dataIndex == null) return '';
            const bar = this.bars[k.dataIndex];
            if (!bar) return '';
            const day = String(bar.date || '').slice(0, 10);
            const lines = [
              `<b>${day}</b>`,
              `开 ${this.fmtPrice(bar.open)}&ensp;&ensp;高 ${this.fmtPrice(bar.high)}`,
              `低 ${this.fmtPrice(bar.low)}&ensp;&ensp;收 ${this.fmtPrice(bar.close)}`,
              `量 ${this.fmtVolume(bar.volume)}`,
            ];
            const dayMarks = this.marksByDate.get(day) || [];
            if (dayMarks.length) {
              lines.push('—— 当日成交 ——');
              for (const m of dayMarks) {
                const side = String((m && m.side) || '').toLowerCase();
                const label = side === 'buy' ? '买' : (side === 'sell' ? '卖' : (m.side || '?'));
                lines.push(`${label} ${this.fmtPrice(m.price)} × ${this.fmtVolume(m.quantity)}`);
              }
            }
            return lines.join('<br/>');
          },
        },
        legend: { top: 0, right: 4, ...lg, textStyle: { fontSize: 11, ...lg.textStyle } },
        grid: { left: 18, right: 22, top: 30, bottom: 34, containLabel: true },
        xAxis: {
          type: 'category', data: dates, boundaryGap: true,
          ...ax, axisLabel: { fontSize: 10, ...ax.axisLabel },
        },
        yAxis: { type: 'value', scale: true, ...ax, axisLabel: { fontSize: 10, ...ax.axisLabel } },
        dataZoom: [
          { type: 'inside', start: zoomStart, end: 100 },
          { type: 'slider', start: zoomStart, end: 100, height: 16, bottom: 2, ...dz },
        ],
        series: [
          {
            name: 'K线', type: 'candlestick', data: candles,
            itemStyle: candleStyle(t), // v2：涨空心（surface 底·涨红描边）/ 跌实心（跌绿体，§12.2）
          },
          ...maSeries,
          // ▲▼ v2 语法（裁决 #17，A 股买红卖绿）：买=实心涨红 ▼（挂 low 下方）、
          // 卖=空心跌绿描边 ▲（挂 high 上方），朝向沿用既有版式（模板图注「▼买=当日 low 下方、▲卖=当日 high 上方」）
          {
            name: '买', type: 'scatter', symbol: 'triangle', symbolRotate: 180,
            symbolSize: 8, data: buyPoints,
            itemStyle: { color: t.up, borderColor: t.up }, z: 10,
          },
          {
            name: '卖', type: 'scatter', symbol: 'triangle',
            symbolSize: 8, data: sellPoints,
            itemStyle: { color: t.surface, borderColor: t.down, borderWidth: 1.5 }, z: 10,
          },
        ],
      });
    },
    fmtPrice(v) {
      const n = numOrNull(v);
      return n == null ? '—' : n.toFixed(4);
    },
    fmtVolume(v) {
      const n = numOrNull(v);
      return n == null ? '—' : Math.round(n).toLocaleString('en-US');
    },
    disposeChart() {
      if (this.chart) { try { this.chart.dispose(); } catch (e) { /* ignore */ } }
      this.chart = null;
    },
  },
};
</script>

<style scoped>
.kline-tab { display: flex; flex-direction: column; gap: 14px; }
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
.toolbar { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.toolbar-label { font-size: 12px; color: var(--ink-2); }
.symbol-select {
  appearance: none; border: 1px solid var(--hairline); border-radius: var(--radius-ctl);
  background: var(--surface); color: var(--ink);
  font-family: var(--font-mono); font-size: 12px; padding: 5px 10px; cursor: pointer;
}
.symbol-select:focus:not(:focus-visible) { outline: none; border-color: var(--accent); }
.fig-box { border: 1px solid var(--hairline); background: var(--surface); }
.fig-kline { height: 420px; }
</style>
