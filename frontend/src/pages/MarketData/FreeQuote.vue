<template>
  <div class="freequote-container">
  <div class="page-container">
    <header class="page-mast doc-mast">
      <div class="doc-id">
        <p class="sec-eyebrow">Market Data · 数据管理</p>
        <h2 class="doc-title">免费行情查询</h2>
        <p class="doc-meta">腾讯 → 新浪 → 东财 三级回退；补免费 bundle「上月末」与今日之间的缺口</p>
        <p class="doc-submeta mono">
          <span class="spec-seg"><i>数据源</i>{{ source || '—' }}</span>
          <span class="spec-seg"><i>Bar 数</i>{{ rows.length }}</span>
          <span v-if="changeText !== '—'" class="spec-seg"><i>区间涨跌</i>{{ changeText }}</span>
        </p>
      </div>
      <div class="sec-actions">
        <button type="button" class="btn btn-secondary" :disabled="!rows.length" @click="exportCsv">导出 CSV</button>
      </div>
    </header>

    <div class="page-body">
      <section class="section">
        <div class="section-header">
          <h3>查询条件</h3>
          <span class="meta">代码 + 日期区间；默认前复权</span>
        </div>
        <div class="section-body">
          <form class="query-form" @submit.prevent="runQuery">
            <label class="field field-symbol">
              <span class="field-label">代码</span>
              <input v-model.trim="form.symbol" class="text-input" placeholder="000001 或 sh000300" required>
            </label>
            <label class="field field-date">
              <span class="field-label">起</span>
              <input v-model="form.start" class="text-input" type="date" required>
            </label>
            <label class="field field-date">
              <span class="field-label">止</span>
              <input v-model="form.end" class="text-input" type="date" required>
            </label>
            <label class="field field-adjust">
              <span class="field-label">复权</span>
              <select v-model="form.adjust" class="text-input">
                <option value="qfq">前复权</option>
                <option value="none">不复权</option>
              </select>
            </label>
            <button type="submit" class="btn btn-primary" :disabled="loading">{{ loading ? '查询中…' : '查询' }}</button>
          </form>
          <p class="quote-notice">⚠ 免费源仅供行情查询与核对：复权因子 / 停牌 / 退市股口径与官方 bundle 不一致，结果不得直接用于回测。</p>
        </div>
      </section>

      <div v-if="error" class="inline-error">{{ error }}</div>

      <section v-if="rows.length" class="section">
        <div class="section-header">
          <h3>日线 {{ form.symbol }} · {{ form.start }} → {{ form.end }}</h3>
          <span class="db-state ok">{{ source }}</span>
        </div>
        <div class="section-body flush">
          <table class="quote-table">
            <thead>
              <tr>
                <th>日期</th>
                <th>开</th>
                <th>高</th>
                <th>低</th>
                <th>收</th>
                <th>成交量</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="r in rows" :key="r.date">
                <td class="mono">{{ r.date }}</td>
                <td class="mono">{{ r.open.toFixed(2) }}</td>
                <td class="mono">{{ r.high.toFixed(2) }}</td>
                <td class="mono">{{ r.low.toFixed(2) }}</td>
                <td class="mono" :class="closeClass(r)">{{ r.close.toFixed(2) }}</td>
                <td class="mono">{{ r.volume.toLocaleString('en-US') }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>
      <div v-else-if="loading" class="hint">查询中…</div>
      <div v-else-if="!loading && !error" class="empty-hint">
        <p>输入代码与日期区间后点「查询」。</p>
      </div>
    </div>
  </div>
  </div>
</template>

<script>
import axiosInstance from '@/utils/axios';

export default {
  name: 'MarketDataFreeQuote',
  data() {
    return {
      loading: false,
      error: '',
      source: '',
      rows: [],
      form: { symbol: '', start: '', end: '', adjust: 'qfq' }
    };
  },
  computed: {
    changeText() {
      if (this.rows.length < 2) return '—';
      const first = this.rows[0].close;
      const last = this.rows[this.rows.length - 1].close;
      if (!first) return '—';
      return `${((last / first - 1) * 100).toFixed(2)}%`;
    }
  },
  methods: {
    closeClass(row) {
      const idx = this.rows.indexOf(row);
      if (idx <= 0) return '';
      const prev = this.rows[idx - 1].close;
      if (row.close > prev) return 'up';
      if (row.close < prev) return 'down';
      return 'flat';
    },
    async runQuery() {
      this.loading = true;
      this.error = '';
      try {
        const resp = await axiosInstance.get('/api/market-data/free-quote', {
          params: { ...this.form }
        });
        this.source = resp.data.source || '';
        this.rows = resp.data.rows || [];
      } catch (e) {
        this.rows = [];
        this.source = '';
        const err = e.response && e.response.data && e.response.data.error;
        this.error = (err && err.message) || '查询失败，请稍后重试';
      } finally {
        this.loading = false;
      }
    },
    exportCsv() {
      const header = 'date,open,high,low,close,volume';
      const body = this.rows
        .map((r) => [r.date, r.open, r.high, r.low, r.close, r.volume].join(','))
        .join('\n');
      const blob = new Blob([header + '\n' + body], { type: 'text/csv;charset=utf-8' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `${this.form.symbol}_${this.form.start}_${this.form.end}.csv`;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
    }
  }
};
</script>

<style scoped>
/* 外层容器类：版心封顶 + 卡父层链路(flex:1/min-height:0)，与 etfnav-container 同构；
   卡壳七项归 global.css 的 .page-container，本页不重复声明 */
.freequote-container {
  display: flex;
  flex-direction: column;
  flex: 1;
  min-height: 0;
  gap: var(--sp-3);
  max-width: var(--page-max);
  margin: 0 auto;
  width: 100%;
}

/* 档案报头内容样式（正典转录自 etfnav 同族页；根级六项归 global.css .page-mast，
   本页 scoped 只留内容样式——此前缺这组声明导致 eyebrow 不大写、规格行斜体粘连） */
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

.page-body {
  padding: var(--sp-3);
  display: flex;
  flex-direction: column;
  gap: var(--sp-3);
}

/* 内容卡正典（与 etfnav/overview 同族）：灰头带 + body；flush 给表格全幅 */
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
.section-body.flush { padding: 0; }

.query-form {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  align-items: flex-end;
}

/* 字段宽度定死（同 StrategiesIndex .filter-select 130px 一支）：控件 width:100% 填满，
   表单行不再随内容伸缩 */
.field {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.field-symbol { width: 220px; }
.field-date { width: 150px; }
.field-adjust { width: 130px; }

/* 表单标签正典（Config .field-label / RunReport .toolbar-label 同谱）：12px ink-2 500。
   本页此前自造 mono 10px ink-3 紧距标签，是「这一页表单跟别页不是一套」的直接来源 */
.field-label {
  font-size: var(--fs-body);
  font-weight: 500;
  color: var(--ink-2);
}

/* 控件正典：填满字段 + 等宽字 + 33px 定高。原生 date/select 自然高 35/31，
   与 text 的 33 同排即参差，故钉 height 拉平（.btn 自然高本已 33） */
.text-input {
  width: 100%;
  height: 33px;
  border: 1px solid var(--hairline);
  background: var(--surface);
  color: var(--ink);
  border-radius: var(--radius-ctl);
  padding: 6px 8px;
  font-family: var(--font-mono);
  font-size: var(--fs-body);
  transition: border-color 0.15s ease;
}
.text-input:hover { border-color: var(--ink-3); }
.text-input:focus:not(:focus-visible) { outline: none; border-color: var(--accent); }
.text-input:disabled { opacity: 0.5; cursor: not-allowed; }

/* 按钮正典转录（hover/active/disabled 三态齐） */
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

/* 失败语法：700 danger + CSS ✕ 前缀（与 etfnav 同谱） */
.inline-error {
  border: 1px solid var(--hairline);
  color: var(--danger);
  font-weight: 700;
  padding: 8px 12px;
  border-radius: var(--radius-ctl);
  font-size: var(--fs-body);
}

.inline-error::before { content: '✕ '; }

.mono { font-family: var(--font-mono); }

/* 查询中：普通 hint（fs-body ink-3，无卡无金边，与 etfnav 同谱） */
.hint { margin: 0; font-size: var(--fs-body); color: var(--ink-3); line-height: 1.6; }

/* 免责条（报告页 .report-notice 同谱：surface-2 灰带 + hairline + ⚠ 在模板）——
   此前是 page-body 首行裸灰字，左缘落版心 34px 而卡内文字落 49px，看着像掉在卡外 */
.quote-notice {
  margin: var(--sp-3) 0 0;
  padding: 10px 12px;
  background: var(--surface-2);
  border: 1px solid var(--hairline);
  border-radius: var(--radius-ctl);
  color: var(--ink-2);
  font-size: var(--fs-body);
}

/* 强空态横幅：gold 左规线（与 etfnav 同谱） */
.empty-hint {
  border: 1px solid var(--hairline);
  border-left: var(--rule-w) solid var(--gold);
  padding: var(--sp-2) var(--sp-3);
}
.empty-hint p { margin: 0; font-size: var(--fs-lead); color: var(--ink-2); }

.db-state { font-size: var(--fs-meta); font-family: var(--font-mono); }
.db-state.ok { color: var(--ink-2); }

.quote-table {
  width: 100%;
  /* 六列定宽等分（全站表格 table-layout: fixed 一支）：auto 布局把日期列撑到 351px、
     其余 214px，数字基线间距忽宽忽窄，是本页最扎眼的「不像别页」 */
  table-layout: fixed;
  border-collapse: collapse;
}

.quote-table thead th {
  padding: var(--sp-2) 10px;
  border-bottom: 1px solid var(--hairline);
  font-family: var(--font-mono);
  font-size: var(--fs-meta);
  font-weight: 600;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  color: var(--ink-3);
  text-align: right;
  white-space: nowrap;
}

.quote-table thead th:first-child { text-align: left; }

.quote-table tbody td {
  padding: var(--sp-2) 10px;
  border-bottom: 1px solid var(--hairline);
  font-size: var(--fs-body);
  color: var(--ink);
  text-align: right;
  white-space: nowrap;
}

.quote-table tbody td:first-child { text-align: left; }

.quote-table tbody tr:last-child td { border-bottom: none; }

.quote-table td.up {
  color: var(--up);
}

.quote-table td.down {
  color: var(--down);
}
</style>
