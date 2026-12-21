<template>
  <div class="perf-tab">
    <section class="fig-section">
      <div class="fig-title">
        <p class="fig-eyebrow">Tearsheet 01</p>
        <h3>月度收益矩阵</h3>
        <p class="fig-note">月末/上月末−1 逐月链式复利（与后端净值口径一致）；YTD=当年链乘</p>
      </div>
      <div v-if="!monthly.available" class="fig-empty">净值数据不足，无法计算月度收益</div>
      <div v-else class="matrix-wrap">
        <table class="matrix">
          <thead>
            <tr>
              <th>年份</th>
              <th v-for="m in 12" :key="m" class="num-col">{{ m }}月</th>
              <th class="num-col ytd-col">YTD</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in monthly.years" :key="row.year">
              <td class="mono year-col">{{ row.year }}</td>
              <td v-for="(v, i) in row.months" :key="i" class="num-col mono"
                  :class="cellClass(v)">{{ v == null ? '·' : pct(v) }}</td>
              <td class="num-col mono ytd-col" :class="cellClass(row.ytd)">{{ row.ytd == null ? '—' : pct(row.ytd) }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <section class="fig-section">
      <div class="fig-title">
        <p class="fig-eyebrow">Tearsheet 02</p>
        <h3>胜率</h3>
        <p class="fig-note">日胜率=正收益日占比；周胜率=连续 5 交易日链乘&gt;0 的组占比（末尾不足 5 日成组计入）</p>
      </div>
      <div class="win-grid">
        <div class="win-cell">
          <p class="win-label">日胜率</p>
          <p class="win-value">{{ winRateText(wins.daily.rate) }}</p>
          <p class="win-sub">{{ wins.wins }}/{{ wins.count }} 个交易日</p>
        </div>
        <div class="win-cell">
          <p class="win-label">周胜率</p>
          <p class="win-value">{{ winRateText(wins.weekly.rate) }}</p>
          <p class="win-sub">{{ wins.weekly.wins }}/{{ wins.weekly.count }} 个周组</p>
        </div>
        <div class="win-cell">
          <p class="win-label">有效日收益样本</p>
          <p class="win-value">{{ wins.daily.count }}</p>
          <p class="win-sub">净值为空/非正的日剔除</p>
        </div>
      </div>
    </section>

    <section class="fig-section">
      <div class="fig-title">
        <p class="fig-eyebrow">Tearsheet 03</p>
        <h3>逐年分解</h3>
        <p class="fig-note">自然年段：收益=年末/上年末−1（首年=年末/首日−1）；回撤峰值自年初锚点重置；夏普年化 √252</p>
      </div>
      <div v-if="!annual.length" class="fig-empty">净值数据不足，无法做逐年分解</div>
      <div v-else class="ledger-wrap">
        <table class="ledger">
          <thead>
            <tr>
              <th>年份</th><th>区间</th>
              <th class="num-col">收益</th><th class="num-col">最大回撤</th>
              <th class="num-col">夏普</th><th class="num-col">交易日</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in annual" :key="row.year">
              <td class="mono">{{ row.year }}</td>
              <td class="mono">{{ row.start_date || '—' }} ~ {{ row.end_date || '—' }}</td>
              <td class="num-col mono" :class="signedClass(row.return)">{{ row.return == null ? '—' : pct(row.return) }}</td>
              <td class="num-col mono neg-cell">{{ row.max_drawdown == null ? '—' : pct(row.max_drawdown) }}</td>
              <td class="num-col mono">{{ row.sharpe == null ? '—' : row.sharpe.toFixed(2) }}</td>
              <td class="num-col mono">{{ row.observations }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>
  </div>
</template>

<script>
import { monthlyReturns, winRates, annualBreakdown } from '@/lib/tearsheet';

export default {
  name: 'PerfTab',
  props: {
    source: { type: String, required: true },
    id: { type: String, required: true },
    capabilities: { type: Object, default: () => ({}) },
    equity: { type: Object, default: () => ({ dates: [], nav: [] }) },
  },
  computed: {
    navReturns() {
      const nav = (this.equity && this.equity.nav ? this.equity.nav : []).map(Number);
      const out = [];
      for (let i = 1; i < nav.length; i += 1) {
        const prev = nav[i - 1];
        out.push(Number.isFinite(nav[i]) && Number.isFinite(prev) && prev > 0
          ? nav[i] / prev - 1 : null);
      }
      return out;
    },
    monthly() {
      return monthlyReturns(this.equity && this.equity.dates, this.equity && this.equity.nav);
    },
    wins() {
      return winRates(this.navReturns);
    },
    annual() {
      return annualBreakdown(this.equity && this.equity.dates, this.equity && this.equity.nav);
    },
  },
  methods: {
    pct(v) {
      return `${(v * 100).toFixed(1)}%`;
    },
    cellClass(v) {
      if (v == null || !Number.isFinite(v)) return '';
      return v > 0 ? 'pos-cell' : (v < 0 ? 'neg-cell' : '');
    },
    signedClass(v) {
      return this.cellClass(v);
    },
    winRateText(rate) {
      return rate == null ? '—' : `${(rate * 100).toFixed(1)}%`;
    },
  },
};
</script>

<style scoped>
.perf-tab { display: flex; flex-direction: column; gap: 30px; }
.fig-section { min-width: 0; }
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
.matrix-wrap { overflow-x: auto; border: 1px solid var(--hairline); }
.matrix { width: 100%; min-width: 860px; border-collapse: collapse; font-size: 12px; }
.matrix thead th {
  position: sticky; top: 0; background: var(--surface-2);
  color: var(--ink); text-align: left; padding: 8px 8px;
  font-weight: 600; border-bottom: 1px solid var(--hairline); white-space: nowrap;
}
.matrix td { padding: 7px 8px; border-top: 1px solid var(--hairline);
  color: var(--ink); white-space: nowrap; }
.matrix .num-col { text-align: right; }
.matrix .year-col { font-weight: 600; }
.matrix .ytd-col { background: var(--surface-2); font-weight: 600; }
/* 涨跌语法 v2（global .up/.down 同源，红涨绿跌）：正 = 700 up 红，负 = down 绿 */
.pos-cell { color: var(--up); font-weight: 700; }
.neg-cell { color: var(--down); }
/* 打磨①：涨跌语法提特异性——td.pos-cell(0,2,1) 胜 .matrix .ytd-col 列强调(0,2,0) 的 600 */
.matrix td.pos-cell { font-weight: 700; }
.win-grid { display: grid; grid-template-columns: repeat(1, 1fr); gap: 10px; }
@media (min-width: 640px) { .win-grid { grid-template-columns: repeat(3, 1fr); } }
.win-cell {
  border: 1px solid var(--hairline); background: var(--surface);
  border-radius: var(--radius-ctl); padding: 14px 16px;
}
.win-label { margin: 0; font-size: 11px; color: var(--ink-2); }
.win-value {
  margin: 6px 0 0; font-family: var(--font-mono); font-size: 22px; font-weight: 600;
  font-variant-numeric: tabular-nums; color: var(--gold);
}
.win-sub { margin: 4px 0 0; font-size: 11px; color: var(--ink-3); }
.ledger-wrap { max-height: 420px; overflow: auto; border: 1px solid var(--hairline); }
.ledger { width: 100%; min-width: 620px; border-collapse: collapse; font-size: 12px; }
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
