<template>
  <div class="positions-tab">
    <section class="fig-section">
      <div class="fig-title">
        <p class="fig-eyebrow">Figure 04</p>
        <h3>持仓权重堆叠面积（Top10 + 尾部合计）</h3>
        <p class="fig-note">{{ dailyMode ? (byIndustry ? '逐日权重按行业聚合' : '逐日权重按标的聚合') : '需逐日持仓权重序列' }}</p>
      </div>
      <div v-if="!rows.length" class="fig-empty">该报告源暂无持仓数据（batch/job 存量产物未含每日持仓）</div>
      <template v-else>
        <div v-if="!dailyMode" class="report-notice">
          ⚠ 当前数据源仅提供最新持仓快照，无每日权重历史序列，堆叠面积图待持仓历史接入后自动展示
        </div>
        <div v-show="dailyMode" ref="areaChart" class="fig-box fig-area"></div>
      </template>
    </section>

    <section v-if="rows.length" class="fig-section">
      <div class="fig-title">
        <p class="fig-eyebrow">Figure 04b</p>
        <h3>{{ latestDate ? `${latestDate} 持仓` : '当前持仓' }}</h3>
        <p class="fig-note">共 {{ tableRows.length }} 只持仓</p>
      </div>
      <div class="ledger-wrap">
        <table class="ledger">
          <thead>
            <tr v-if="payloadMode">
              <th>代码</th>
              <th class="num-col">权重</th><th class="num-col">市值</th>
            </tr>
            <tr v-else>
              <th>代码</th><th>名称</th>
              <th class="num-col">数量</th><th class="num-col">成本价</th>
              <th class="num-col">市值</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(p, i) in tableRows" :key="i">
              <template v-if="payloadMode">
                <td class="mono">
                  <button v-if="p.security" type="button" class="sym-link" title="查看该标的 K 线"
                          @click="$emit('symbol-click', p.security)">{{ p.security }}</button>
                  <template v-else>—</template>
                </td>
                <td class="num-col mono">{{ p.weight == null ? '—' : (p.weight * 100).toFixed(2) + '%' }}</td>
                <td class="num-col mono">{{ fmt(p.market_value, 2) }}</td>
              </template>
              <template v-else>
                <td class="mono">
                  <button v-if="p.code" type="button" class="sym-link" title="查看该标的 K 线"
                          @click="$emit('symbol-click', p.code)">{{ p.code }}</button>
                  <template v-else>—</template>
                </td>
                <td>{{ p.name || '—' }}</td>
                <td class="num-col mono">{{ fmt(p.quantity, 0) }}</td>
                <td class="num-col mono">{{ fmt(p.avg_cost, 4) }}</td>
                <td class="num-col mono">{{ fmt(p.market_value, 2) }}</td>
              </template>
            </tr>
          </tbody>
        </table>
      </div>
    </section>
  </div>
</template>

<script>
import * as echarts from 'echarts';
import {
  readChartTokens, axisTokens, tooltipTokens, legendTokens, onThemeFlip,
} from '@/theme/chartTheme';

function num(v) {
  if (v == null || v === '') return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
}

// 统一 payload 行（sources.py 契约 {date, security, weight, market_value}）
// 与 adapter 快照行（{code,name,quantity,avg_cost,market_value}）双形态识别。
function isPayloadRow(r) {
  return !!r && typeof r === 'object' && r.security != null && r.security !== '';
}

export default {
  name: 'PositionsTab',
  // 点代码列 → 父组件（RunReport）切 K线 tab 并选中该标的
  emits: ['symbol-click'],
  props: {
    // 唯一入参（计划 C 终审清理：source/id/capabilities 声明未用已删——
    // 父组件 RunReport 仅经 ref 调 onTabActivate，无反射读 props）。
    // adapter 透传：paper=最新持仓快照；未来端点给逐日 payload 行亦直接消费
    positions: { type: Array, default: null },
  },
  data() {
    return { chart: null };
  },
  computed: {
    rows() {
      return (this.positions || []).filter((r) => r && typeof r === 'object');
    },
    payloadMode() {
      return this.rows.length > 0 && this.rows.every(isPayloadRow);
    },
    // 逐日序列：payload 行且 weight/mv 至少一项可解析出权重
    dailySeries() {
      if (!this.payloadMode) return { dates: [], perDate: new Map() };
      const byDate = new Map();
      for (const r of this.rows) {
        if (r.date == null) continue;
        const day = String(r.date);
        if (!byDate.has(day)) byDate.set(day, []);
        byDate.get(day).push(r);
      }
      const dates = [...byDate.keys()].sort();
      const perDate = new Map();
      for (const day of dates) {
        const dayRows = byDate.get(day);
        let totalMv = 0;
        for (const r of dayRows) {
          const mv = num(r.market_value);
          if (mv != null && mv > 0) totalMv += mv;
        }
        const weights = new Map();
        for (const r of dayRows) {
          const sec = String(r.security || '').trim();
          if (!sec) continue;
          let w = num(r.weight);
          if (w == null) {
            const mv = num(r.market_value);
            w = mv != null && mv > 0 && totalMv > 0 ? mv / totalMv : 0;
          }
          weights.set(sec, {
            weight: w,
            market_value: num(r.market_value),
            industry: String(r.industry || '').trim(),
          });
        }
        perDate.set(day, weights);
      }
      return { dates, perDate };
    },
    dailyMode() {
      return this.dailySeries.dates.length >= 2;
    },
    byIndustry() {
      return this.rows.some((r) => String(r.industry || '').trim() !== '');
    },
    latestDate() {
      if (this.dailyMode) return this.dailySeries.dates[this.dailySeries.dates.length - 1];
      return null;
    },
    tableRows() {
      if (this.payloadMode && this.dailySeries.dates.length) {
        const day = this.dailySeries.dates[this.dailySeries.dates.length - 1];
        const weights = this.dailySeries.perDate.get(day) || new Map();
        return [...weights.entries()]
          .map(([sec, v]) => ({ security: sec, weight: v.weight, market_value: v.market_value }))
          .sort((a, b) => (b.weight || 0) - (a.weight || 0));
      }
      return this.rows;
    },
  },
  watch: {
    positions() {
      // 数据变化：作废已建图。面板正可见（同 id 刷新停留本 tab）→ 立即重建；
      // 隐藏中 → clientWidth=0，留待下一次 onTabActivate 惰性重建
      this.disposeChart();
      this.$nextTick(() => {
        const el = this.$refs.areaChart;
        if (el && el.clientWidth) this.initChart();
      });
    },
  },
  created() {
    // 主题翻面重绘：先作废旧图再以当前令牌重建；面板隐藏时 0 宽守卫跳过，
    // chart 已置空 → 下次 onTabActivate 走补 init 路径重建
    onThemeFlip(this, () => {
      this.disposeChart();
      this.initChart();
    });
  },
  beforeUnmount() {
    this.disposeChart();
  },
  methods: {
    fmt(v, digits) {
      const n = num(v);
      return n == null ? '—' : n.toFixed(digits == null ? 2 : digits);
    },
    // —— 父组件 tab 激活协议（RunReport.selectTab 调用）——
    onTabActivate() {
      if (!this.dailyMode) return;
      if (!this.chart) {
        this.$nextTick(() => this.initChart());
      } else {
        this.resize();
      }
    },
    resize() {
      if (this.chart) { try { this.chart.resize(); } catch (e) { /* ignore */ } }
    },
    initChart() {
      const el = this.$refs.areaChart;
      if (!el || !el.clientWidth) return; // 隐藏容器 0 宽：跳过，待再激活
      if (this.chart) { this.disposeChart(); }
      const chart = echarts.init(el);
      this.chart = chart;
      const { dates, perDate } = this.dailySeries;
      // 组聚合：行业优先（未知行业→「未分类」），否则按标的；末日权重和排序
      // 取 Top10，其余并入保留名「尾部合计」。两个名字均与真实组名不撞，
      // 图例保证无同名 series（历史 bug：未知行业与截断组都叫「其他」，
      // 该组进 Top10 时双计且图例重名）
      const AGG_NAME = '尾部合计';
      const groupOf = (sec, v) => (this.byIndustry ? (v.industry || '未分类') : sec);
      const lastDay = dates[dates.length - 1];
      const groupTotals = new Map();
      for (const [sec, v] of (perDate.get(lastDay) || new Map())) {
        const g = groupOf(sec, v);
        groupTotals.set(g, (groupTotals.get(g) || 0) + Math.abs(v.weight || 0));
      }
      const sorted = [...groupTotals.entries()].sort((a, b) => b[1] - a[1]);
      const top = sorted.slice(0, 10).map(([g]) => g);
      const topSet = new Set(top);
      const hasAgg = sorted.length > 10;
      const seriesNames = hasAgg ? [...top, AGG_NAME] : top;
      const series = seriesNames.map((name) => ({
        name, type: 'line', stack: 'w', showSymbol: false,
        areaStyle: { opacity: 0.55 },
        lineStyle: { width: 1 },
        data: dates.map((d) => {
          let acc = 0;
          for (const [sec, v] of (perDate.get(d) || new Map())) {
            const g = groupOf(sec, v);
            if (name === AGG_NAME ? !topSet.has(g) : g === name) acc += v.weight || 0;
          }
          return Number(acc.toFixed(6));
        }),
      }));
      const t = readChartTokens();
      const ax = axisTokens(t);
      const lg = legendTokens(t);
      chart.setOption({
        // 默认调色板盲区：显式 v2 系列五色调色板（≡seriesCycle 序 s1→s4+ink3，M-6：
        // 四色环 11 系列 s1×3 撞色；五色后 s1×3/s2×2/s3×2/s4×2/ink3×2，n>5 回绕记档
        // 同 chartTheme.js L58 口径），不吃 ECharts 默认彩色
        color: [t.s1, t.s2, t.s3, t.s4, t.ink3],
        tooltip: {
          trigger: 'axis',
          ...tooltipTokens(t),
          valueFormatter: (v) => (Number.isFinite(Number(v)) ? `${(Number(v) * 100).toFixed(2)}%` : '—'),
        },
        legend: {
          top: 0, right: 4, type: 'scroll', ...lg,
          textStyle: { fontSize: 11, ...lg.textStyle },
        },
        grid: { left: 18, right: 22, top: 34, bottom: 18, containLabel: true },
        xAxis: {
          type: 'category', data: dates, boundaryGap: false,
          ...ax, axisLabel: { fontSize: 10, ...ax.axisLabel },
        },
        yAxis: {
          type: 'value', ...ax,
          axisLabel: { fontSize: 10, formatter: (v) => `${(v * 100).toFixed(0)}%`, ...ax.axisLabel },
        },
        series,
      });
    },
    disposeChart() {
      if (this.chart) { try { this.chart.dispose(); } catch (e) { /* ignore */ } }
      this.chart = null;
    },
  },
};
</script>

<style scoped>
.positions-tab { display: flex; flex-direction: column; gap: 30px; }
.fig-title { border-left: 4px solid var(--accent); padding-left: 12px; margin-bottom: 12px; }
.fig-eyebrow {
  margin: 0; font-family: var(--font-mono); font-size: 10px; letter-spacing: 0.18em;
  text-transform: uppercase; color: var(--ink-3);
}
.fig-title h3 { margin: 2px 0 0; font-size: 14px; font-weight: 600; color: var(--ink); }
.fig-note { margin: 4px 0 0; font-size: 12px; color: var(--ink-3); }
.fig-empty {
  border: 1px dashed var(--hairline); padding: 24px; text-align: center;
  font-size: 12px; color: var(--ink-3);
}
/* 降级提示：浅彩底删除（⚠ 模板已有），文字走 ink-2 */
.report-notice {
  padding: 10px 12px; background: var(--surface-2); color: var(--ink-2); font-size: 12px;
  border: 1px solid var(--hairline); border-radius: var(--radius-ctl);
}
.fig-box { border: 1px solid var(--hairline); background: var(--surface); }
.fig-area { height: 300px; }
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
/* 标的链接按钮：虚线随 ink-3，hover 加深 accent + 加粗（边框宽度不变防行高跳动） */
.sym-link {
  appearance: none; background: none; border: none; padding: 0;
  font: inherit; color: inherit; cursor: pointer;
  border-bottom: 1px dashed var(--ink-3);
}
.sym-link:hover { color: var(--accent); font-weight: 700; border-bottom-color: var(--accent); }
</style>
