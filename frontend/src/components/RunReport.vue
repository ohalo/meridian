<template>
  <article class="report-card">
    <div v-if="report.error" class="report-error">❌ {{ report.error }}</div>
    <div v-else-if="report.notice" class="report-notice">⚠ {{ report.notice }}</div>

    <!-- Z2 头版指标带（自「研究仪表盘」tab 提升为页面常显；绑定逐字搬运） -->
    <div v-if="report.kpis && report.kpis.length" class="kpi-band">
      <div v-for="k in report.kpis" :key="k.label" class="kpi-cell">
        <p class="kpi-label">{{ k.label }}</p>
        <p class="kpi-value" :style="{ color: k.color }">{{ k.value }}</p>
      </div>
    </div>
    <div v-else-if="!hasEquity && !report.trades.length" class="fig-empty">
      该运行暂无净值/成交数据（失败或未产出结果）
    </div>

    <!-- 页内内容页签条：走全站正典（global.css .page-subnav + .subnav-tab）——
         透明条 + 2px rule + mono 标签；旧版自绘灰底带是第三种页签条形态，已废 -->
    <nav class="page-subnav tab-nav">
      <button v-for="t in tabs" :key="t.key" type="button" class="subnav-tab tab-btn"
              :class="{ active: t.key === currentTab }" @click="selectTab(t.key)">
        {{ t.label }}
      </button>
    </nav>

    <!-- 数据导出（W4-D）：纯前端、零请求，只导归一后 report 上实存的字段。
         屏显台账是「最近 100 笔倒序」，导出给全量——差异如实写在钮的 title 上，
         不让人以为拿到的是屏显那 100 笔。值为屏显口径的（指标）也照实标注。 -->
    <div class="export-row">
      <span class="export-label">导出 CSV</span>
      <button v-for="ds in exportSets" :key="ds.kind" type="button" class="export-btn"
              :disabled="!ds.count" :title="ds.hint" @click="exportDataset(ds.kind)">
        {{ ds.label }}<span class="export-count" :class="{ zero: !ds.count }">{{ ds.count }}</span>
      </button>
    </div>

    <div class="tab-body">
      <!-- 研究仪表盘已升为页面 Z2 头版带 -->

      <!-- 图表：Figure 01–03（echarts 惰性初始化——面板 display:none 时容器
           0×0，init 会产出空画布；故仅在本 tab 首次激活时 init，再次激活
           只 resize；数据变化 dispose 后等下一次激活重建） -->
      <div v-show="currentTab === 'charts'" class="tab-panel">
        <section v-if="hasEquity" class="fig-section">
          <div class="fig-title">
            <p class="fig-eyebrow">Figure 01</p>
            <h3>净值曲线（策略 vs 基准）</h3>
            <p class="fig-note">起点归一化为 1.00x<template v-if="hasBenchmark">；虚线为基准</template></p>
          </div>
          <div ref="navChart" class="fig-box fig-nav"></div>
        </section>

        <section v-if="hasEquity" class="fig-section">
          <div class="fig-title">
            <p class="fig-eyebrow">Figure 02</p>
            <h3>回撤与滚动夏普（20 日）</h3>
            <p class="fig-note">绿色面积=回撤（净值/历史峰值-1）；铜金虚线=滚动 20 日年化夏普</p>
          </div>
          <div ref="riskChart" class="fig-box fig-risk"></div>
        </section>

        <section v-if="hasEquity" class="fig-section">
          <div class="fig-title">
            <p class="fig-eyebrow">Figure 03</p>
            <h3>日收益分布</h3>
            <p class="fig-note">由净值序列差分计算；红=正收益日，绿=负收益日</p>
          </div>
          <div ref="retChart" class="fig-box fig-ret"></div>
        </section>

        <div v-if="!hasEquity" class="fig-empty">该运行暂无净值曲线数据（失败或未产出结果）</div>
      </div>

      <!-- K线（常开：无 trades/无行情由组件内部降级为空+note；ohlcv 分节
           端点惰性取数，同 section tab 激活协议） -->
      <div v-show="currentTab === 'kline'" class="tab-panel">
        <KlineTab ref="klineTab" :source="report.source" :id="String(report.id)"
                  :capabilities="caps" :trades="report.trades"
                  :symbol="klineSymbol" />
      </div>

      <!-- 绩效 tearsheet -->
      <div v-show="currentTab === 'perf'" class="tab-panel">
        <PerfTab ref="perfTab" :source="report.source" :id="String(report.id)"
                 :capabilities="caps" :equity="equity" />
      </div>

      <!-- 交易：成交台账 + 完整指标 -->
      <div v-show="currentTab === 'trades'" class="tab-panel">
        <section class="fig-section">
          <div class="fig-title">
            <p class="fig-eyebrow">Figure 04</p>
            <h3>成交台账（最近 100 笔倒序）</h3>
            <p class="fig-note">共 {{ report.trades.length }} 笔成交</p>
          </div>
          <div v-if="!report.trades.length" class="fig-empty">无成交记录</div>
          <div v-else class="ledger-wrap">
            <table class="ledger">
              <thead>
                <tr>
                  <th>时间</th><th>代码</th><th>名称</th><th>方向</th><th>开平</th>
                  <th class="num-col">价格</th><th class="num-col">数量</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="(t, i) in tradeRows" :key="i">
                  <td class="mono">{{ t.datetime || '—' }}</td>
                  <td class="mono">
                    <button v-if="t.code" type="button" class="sym-link" title="查看该标的 K 线"
                            @click="openKlineFor(t.code)">{{ t.code }}</button>
                    <template v-else>—</template>
                  </td>
                  <td>{{ t.name || '—' }}</td>
                  <td><span class="side-tag" :class="sideClass(t.side)">{{ t.side || '—' }}</span></td>
                  <td>{{ t.effect || '—' }}</td>
                  <td class="num-col mono">{{ fmt(t.price, 4) }}</td>
                  <td class="num-col mono">{{ fmt(t.quantity, 0) }}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </section>

        <section v-if="report.metrics && report.metrics.length" class="fig-section">
          <div class="fig-title">
            <p class="fig-eyebrow">Figure 05</p>
            <h3>完整指标</h3>
            <p class="fig-note">{{ report.metricsNote || '引擎产出（rqalpha + 本地数据口径）' }}</p>
          </div>
          <div class="metrics-wrap">
            <table class="metrics-table">
              <tbody>
                <tr v-for="m in report.metrics" :key="m.label">
                  <td class="metric-key">{{ m.label }}</td>
                  <td class="metric-val mono">{{ m.value }}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </section>
      </div>

      <!-- 持仓（capabilities.positions） -->
      <div v-show="currentTab === 'positions'" class="tab-panel">
        <PositionsTab ref="positionsTab" :positions="report.positions"
                      @symbol-click="openKlineFor" />
      </div>

      <!-- 归因（常开，内部各段自降级） -->
      <div v-show="currentTab === 'attribution'" class="tab-panel">
        <AttributionTab ref="attributionTab" :source="report.source" :id="String(report.id)"
                        :capabilities="caps" />
      </div>

      <!-- 组合工作室（常开，内部降级） -->
      <div v-show="currentTab === 'studio'" class="tab-panel">
        <StudioTab ref="studioTab" :source="report.source" :id="String(report.id)"
                   :capabilities="caps" />
      </div>

      <!-- 验证（有 equity 即开） -->
      <div v-show="currentTab === 'validation'" class="tab-panel">
        <ValidationTab ref="validationTab" :source="report.source" :id="String(report.id)"
                       :capabilities="caps" />
      </div>

      <!-- 代码（job 源常开；batch 源在登记表 uuid 可得时开——§2 报告侧收尾：
           取码统一走 GET /api/strategies/<uuid>，jq 语料报告由此首次可见代码。
           uuid 不可得/取码失败 → 显式提示，禁静默空 tab） -->
      <div v-show="currentTab === 'code'" class="tab-panel">
        <section class="fig-section">
          <div class="fig-title">
            <p class="fig-eyebrow">Code</p>
            <h3>策略源码</h3>
            <p class="fig-note">报告关联策略的当前源码（懒加载，统一登记表端点）</p>
          </div>
          <div v-if="codeState === 'loading'" class="tab-state">源码加载中…</div>
          <div v-else-if="codeState === 'error'" class="tab-state error">⚠ {{ codeError }}</div>
          <div v-else-if="codeState === 'no_uuid'" class="fig-empty">
            该报告未携带登记表策略标识（strategy_uuid），无法经统一端点获取源码
          </div>
          <div v-else-if="codeState === 'empty'" class="fig-empty">该报告关联策略无源码产物</div>
          <pre v-else class="code-pre">{{ codeText }}</pre>
        </section>
      </div>
    </div>
  </article>
</template>

<script>
import * as echarts from 'echarts';
// 统一登记表端点（规格 §2 报告侧收尾）：代码 tab 取码走 GET /api/strategies/<uuid>
// （旧工作台端点 /api/backtest/strategies/<stem> 退役——jq 语料报告由此首次可见代码）
import { getStrategy } from '@/api/strategies';
import { toCsv, downloadCsv } from '@/lib/exportCsv';
import PerfTab from '@/components/report/PerfTab.vue';
import KlineTab from '@/components/report/KlineTab.vue';
import PositionsTab from '@/components/report/PositionsTab.vue';
import AttributionTab from '@/components/report/AttributionTab.vue';
import StudioTab from '@/components/report/StudioTab.vue';
import ValidationTab from '@/components/report/ValidationTab.vue';
import {
  readChartTokens, seriesLine, areaFill, axisTokens, tooltipTokens,
  legendTokens, onThemeFlip,
} from '@/theme/chartTheme';

const CHILD_REF_MAP = {
  perf: 'perfTab',
  kline: 'klineTab',
  positions: 'positionsTab',
  attribution: 'attributionTab',
  studio: 'studioTab',
  validation: 'validationTab',
};

export default {
  name: 'RunReport',
  components: {
    PerfTab, KlineTab, PositionsTab, AttributionTab, StudioTab, ValidationTab,
  },
  props: {
    report: { type: Object, required: true },
  },
  data() {
    return {
      activeTab: 'charts',
      activated: {}, // tab 首次激活登记（图表/取数惰性触发）
      charts: {},
      klineSymbol: '', // 点标的跳转选中的 K 线标的（'' = 跟随缺省首标的）
      codeState: 'idle', // idle|loading|done|error|empty|no_uuid（no_uuid=报告未带登记表 uuid，显式提示）
      codeText: '',
      codeError: '',
    };
  },
  computed: {
    // 持仓双形态判定（与 PositionsTab 同式）：sources.py 逐日行带 security，
    // adapter 快照行带 code/quantity/avg_cost。导出列必须随形态切换，
    // 否则逐日行会导出一整片空列（工具层对未知键降级空串，看着像坏掉）。
    positionsAreDaily() {
      const rows = (this.report && this.report.positions) || [];
      if (!rows.length) return false;
      return rows.every((r) => !!r && typeof r === 'object' && r.security != null && r.security !== '');
    },
    // 可导集合（纯 UI：只读 report 既有字段，计数为真值，零数据不造假行）
    exportSets() {
      const r = this.report || {};
      const trades = r.trades || [];
      const metrics = r.metrics || [];
      const positions = r.positions || [];
      const eq = this.equity;
      const dates = Array.isArray(eq.dates) ? eq.dates : [];
      return [
        {
          kind: 'equity',
          label: '净值序列',
          count: dates.length,
          hint: dates.length
            ? '按日期导出策略净值与基准净值（原始数值，不做格式化）'
            : '本次运行无净值序列',
        },
        {
          kind: 'trades',
          label: '成交明细',
          count: trades.length,
          hint: trades.length > 100
            ? `导出全部 ${trades.length} 笔（表格只显示最近 100 笔）`
            : (trades.length ? '导出全部成交记录' : '本次运行无成交'),
        },
        {
          kind: 'positions',
          label: '持仓',
          count: positions.length,
          hint: positions.length
            ? '导出期末持仓（数量/成本/市值为原始数值）'
            : '本次运行无持仓快照',
        },
        {
          kind: 'metrics',
          label: '完整指标',
          count: metrics.length,
          hint: metrics.length
            ? '导出「指标名, 值」两列；值为屏显口径（含 % 与 —），非原始数值'
            : '本次运行无指标',
        },
      ];
    },
    equity() {
      return this.report.equity || { dates: [], nav: [], benchmark_nav: [] };
    },
    hasEquity() {
      return Array.isArray(this.equity.nav) && this.equity.nav.length > 1;
    },
    hasNav() {
      return Array.isArray(this.equity.nav) && this.equity.nav.length > 0;
    },
    hasBenchmark() {
      return Array.isArray(this.equity.benchmark_nav)
        && this.equity.benchmark_nav.some((v) => Number.isFinite(Number(v)) && Number(v) !== 0);
    },
    tradeRows() {
      return (this.report.trades || []).slice(-100).reverse();
    },
    caps() {
      const c = this.report.capabilities;
      if (c && typeof c === 'object') {
        return { positions: !!c.positions, target_positions: !!c.target_positions };
      }
      // 旧 payload 无 capabilities 键：按可见持仓同式推导
      return {
        positions: !!(this.report.positions && this.report.positions.length),
        target_positions: false,
      };
    },
    tabs() {
      const list = [
        { key: 'charts', label: '图表' },
        { key: 'kline', label: 'K线' },
        { key: 'perf', label: '绩效' },
        { key: 'trades', label: '交易' },
      ];
      if (this.caps.positions) list.push({ key: 'positions', label: '持仓' });
      list.push({ key: 'attribution', label: '归因' });
      list.push({ key: 'studio', label: '组合工作室' });
      if (this.hasNav) list.push({ key: 'validation', label: '验证' });
      // 代码 tab：job 源常开（uuid 缺失时 tab 内显式提示）；batch 源在登记表
      // uuid 可得时开（现状 batch payload 无 uuid → 隐藏，T6 后端补键自动开）
      if (this.report.source === 'job'
        || (this.report.source === 'batch' && this.report.strategyUuid)) {
        list.push({ key: 'code', label: '代码' });
      }
      return list;
    },
    currentTab() {
      return this.tabs.some((t) => t.key === this.activeTab) ? this.activeTab : 'charts';
    },
  },
  watch: {
    'report.equity': {
      deep: false,
      handler() {
        // 净值刷新：图表 dispose；若正停留在图表 tab 则立即重建，
        // 否则保持惰性、等下一次激活（0 尺寸容器不可 init）
        this.disposeCharts();
        const active = this.currentTab === 'charts';
        this.activated.charts = false;
        if (active) {
          this.$nextTick(() => {
            this.activated.charts = true;
            this.initCharts();
          });
        }
      },
    },
    'report.source'() { this.resetTabs(); },
    'report.id'() { this.resetTabs(); },
  },
  created() {
    // 主题翻面重绘：三图作废。图表 tab 隐藏时容器 0 宽不可 init——
    // 置 activated.charts=false 交还 selectTab 首访路径，下次激活重建
    //（与 report.equity watcher 同款惰性协议）
    onThemeFlip(this, () => {
      this.disposeCharts();
      this.activated.charts = false;
      if (this.currentTab === 'charts') {
        this.$nextTick(() => {
          this.activated.charts = true;
          this.initCharts();
        });
      }
    });
  },
  mounted() {
    window.addEventListener('resize', this.resizeAll);
    this.$nextTick(() => this.selectTab(this.currentTab));
  },
  beforeUnmount() {
    window.removeEventListener('resize', this.resizeAll);
    this.disposeCharts();
  },
  methods: {
    // 数据集导出（纯前端）：列定义只准用 src/api/report.js 契约里实存的键
    exportDataset(kind) {
      const r = this.report;
      if (!r) return;
      const base = `report-${r.source || 'run'}-${r.id == null ? 'na' : String(r.id)}`;
      if (kind === 'equity') {
        const eq = this.equity;
        const dates = Array.isArray(eq.dates) ? eq.dates : [];
        const nav = Array.isArray(eq.nav) ? eq.nav : [];
        const bench = Array.isArray(eq.benchmark_nav) ? eq.benchmark_nav : [];
        const rows = dates.map((d, i) => ({
          date: d,
          nav: nav[i],
          benchmark_nav: bench[i],
        }));
        downloadCsv(`${base}-equity`, toCsv([
          { key: 'date', label: '日期' },
          { key: 'nav', label: '策略净值' },
          { key: 'benchmark_nav', label: '基准净值' },
        ], rows));
        return;
      }
      if (kind === 'trades') {
        downloadCsv(`${base}-trades`, toCsv([
          { key: 'datetime', label: '时间' },
          { key: 'code', label: '代码' },
          { key: 'name', label: '名称' },
          { key: 'side', label: '方向' },
          { key: 'effect', label: '开平' },
          { key: 'price', label: '价格' },
          { key: 'quantity', label: '数量' },
        ], r.trades || []));
        return;
      }
      if (kind === 'positions') {
        // 逐日目标持仓（{date,security,weight,market_value}）与快照持仓
        // （{code,name,quantity,avg_cost,market_value}）各自导各自的列
        if (this.positionsAreDaily) {
          downloadCsv(`${base}-positions`, toCsv([
            { key: 'date', label: '日期' },
            { key: 'security', label: '标的' },
            { key: 'weight', label: '权重（小数）' },
            { key: 'market_value', label: '市值' },
          ], r.positions || []));
        } else {
          downloadCsv(`${base}-positions`, toCsv([
            { key: 'code', label: '代码' },
            { key: 'name', label: '名称' },
            { key: 'quantity', label: '数量' },
            { key: 'avg_cost', label: '成本价' },
            { key: 'market_value', label: '市值' },
          ], r.positions || []));
        }
        return;
      }
      if (kind === 'metrics') {
        downloadCsv(`${base}-metrics`, toCsv([
          { key: 'label', label: '指标' },
          { key: 'value', label: '值（屏显口径）' },
        ], r.metrics || []));
      }
    },
    fmt(v, digits) {
      const n = Number(v);
      return Number.isFinite(n) ? n.toFixed(digits == null ? 2 : digits) : '—';
    },
    sideClass(side) {
      const s = String(side || '').toUpperCase();
      if (s === 'BUY') return 'buy';
      if (s === 'SELL') return 'sell';
      return '';
    },
    // 点标的跳转（spec §7）：交易/持仓表点代码 → 切 K线 tab 并选中该标的
    openKlineFor(code) {
      const sym = String(code == null ? '' : code).trim();
      if (!sym) return;
      this.klineSymbol = sym;
      this.selectTab('kline');
    },
    selectTab(key) {
      this.activeTab = key;
      this.$nextTick(() => {
        const first = !this.activated[key];
        this.activated[key] = true;
        if (key === 'charts') {
          if (first) this.initCharts();
          else this.resizeCharts();
        }
        if (key === 'code') this.ensureCode();
        const child = this.$refs[CHILD_REF_MAP[key]];
        // 子组件激活协议：首访自取数（section tab）/惰性建图（持仓）；
        // 复访仅 resize（隐藏期间 0 尺寸、后台完成取数的兜底重排）
        if (child && child.onTabActivate) child.onTabActivate();
      });
    },
    resetTabs() {
      this.disposeCharts();
      this.activated = {};
      this.klineSymbol = '';
      this.codeState = 'idle';
      this.codeText = '';
      this.codeError = '';
      this.$nextTick(() => this.selectTab(this.currentTab));
    },
    async ensureCode() {
      if (this.codeState !== 'idle') return;
      // 统一端点（§2 报告侧收尾）：登记表 uuid → GET /api/strategies/<uuid>。
      // 旧路径（report.strategyId 裸 stem 走工作台端点）退役：job 状态端点现状
      // 本就不回 strategy_id（该路径线上不可达），jq 语料经 uuid 首次可见代码。
      const uuid = this.report.strategyUuid;
      if (!uuid) {
        // uuid 不可得 → 显式提示，禁静默空 tab。记档：batch run 行 / job result
        // 顶层的 strategy_uuid 由 T6 后端补键（详见 api/report.js 头部实查注）
        // ——补键落地前两者均落此分支，落地即自动改走统一端点。
        this.codeState = 'no_uuid';
        return;
      }
      this.codeState = 'loading';
      try {
        const res = await getStrategy(uuid);
        const st = (res && (res.strategy || res)) || {};
        this.codeText = st.code || st.content || st.source || '';
        this.codeState = this.codeText ? 'done' : 'empty';
      } catch (e) {
        const d = e && e.response && e.response.data;
        this.codeError = (d && d.error && (d.error.message || d.error))
          || (e && e.message) || '源码加载失败';
        this.codeState = 'error';
      }
    },
    initCharts() {
      if (!this.hasEquity) return;
      this.initNavChart();
      this.initRiskChart();
      this.initReturnChart();
    },
    disposeCharts() {
      Object.values(this.charts).forEach((c) => { try { c.dispose(); } catch (e) { /* ignore */ } });
      this.charts = {};
    },
    initNavChart() {
      const el = this.$refs.navChart;
      if (!el || !el.clientWidth) return; // 隐藏容器 0 宽守卫
      const chart = echarts.init(el);
      this.charts.nav = chart;
      const dates = this.equity.dates || [];
      const nav = (this.equity.nav || []).map(Number);
      const bench = (this.equity.benchmark_nav || []).map(Number);
      const base = nav.find((v) => Number.isFinite(v) && v !== 0) || 1;
      const benchBase = bench.find((v) => Number.isFinite(v) && v !== 0) || 1;
      const t = readChartTokens();
      const ax = axisTokens(t);
      const lg = legendTokens(t);
      const main = seriesLine(t, 0);
      const benchLine = seriesLine(t, 1); // 基准虚线 s2（模板图注「虚线为基准」同构）
      const series = [{
        name: '策略净值', type: 'line', showSymbol: false,
        data: nav.map((v) => (Number.isFinite(v) ? v / base : null)),
        lineStyle: { color: main.color, width: main.width, type: main.type },
        itemStyle: { color: main.color },
      }];
      if (this.hasBenchmark) {
        series.push({
          name: '基准净值', type: 'line', showSymbol: false,
          data: bench.map((v) => (Number.isFinite(v) ? v / benchBase : null)),
          lineStyle: { color: benchLine.color, width: benchLine.width, type: benchLine.type },
          itemStyle: { color: benchLine.color },
        });
      }
      chart.setOption({
        tooltip: { trigger: 'axis', ...tooltipTokens(t) },
        legend: { top: 0, right: 4, ...lg, textStyle: { fontSize: 11, ...lg.textStyle } },
        grid: { left: 18, right: 22, top: 32, bottom: 18, containLabel: true },
        xAxis: {
          type: 'category', data: dates, boundaryGap: false,
          ...ax, axisLabel: { fontSize: 10, ...ax.axisLabel },
        },
        yAxis: {
          type: 'value', ...ax,
          axisLabel: { fontSize: 10, formatter: (v) => `${Number(v).toFixed(2)}x`, ...ax.axisLabel },
        },
        series,
      });
    },
    initRiskChart() {
      const el = this.$refs.riskChart;
      if (!el || !el.clientWidth) return;
      const t = readChartTokens();
      const ax = axisTokens(t);
      const lg = legendTokens(t);
      const dd = seriesLine(t, 0); // 回撤主线借实线宽/线型；色随裁决 #10 用 down 绿（回撤=下跌语义）
      const sharpe = seriesLine(t, 1); // 滚动夏普次序列虚线 s2（铜金）
      const chart = echarts.init(el);
      this.charts.risk = chart;
      chart.setOption({
        tooltip: { trigger: 'axis', ...tooltipTokens(t) },
        legend: { top: 0, right: 4, ...lg, textStyle: { fontSize: 11, ...lg.textStyle } },
        grid: { left: 18, right: 24, top: 32, bottom: 18, containLabel: true },
        xAxis: {
          type: 'category', data: this.equity.dates || [], boundaryGap: false,
          ...ax, axisLabel: { fontSize: 10, ...ax.axisLabel },
        },
        yAxis: [
          { type: 'value', ...ax, axisLabel: { fontSize: 10, formatter: (v) => `${(v * 100).toFixed(0)}%`, ...ax.axisLabel } },
          { type: 'value', ...ax, splitLine: { show: false }, axisLabel: { fontSize: 10, ...ax.axisLabel } },
        ],
        series: [
          {
            name: '回撤', type: 'line', showSymbol: false, data: this.drawdownSeries(),
            lineStyle: { color: t.down, width: dd.width, type: dd.type },
            areaStyle: { color: areaFill(t.down, 0.08) }, itemStyle: { color: t.down },
          },
          {
            name: '滚动夏普(20日)', type: 'line', yAxisIndex: 1, showSymbol: false,
            connectNulls: false, data: this.rollingSharpe(this.dailyReturns(), 20),
            lineStyle: { color: sharpe.color, width: sharpe.width, type: sharpe.type },
            itemStyle: { color: sharpe.color },
          },
        ],
      });
    },
    initReturnChart() {
      const el = this.$refs.retChart;
      if (!el || !el.clientWidth) return;
      const t = readChartTokens();
      const ax = axisTokens(t);
      const chart = echarts.init(el);
      this.charts.ret = chart;
      chart.setOption({
        tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' }, ...tooltipTokens(t) },
        grid: { left: 18, right: 18, top: 14, bottom: 18, containLabel: true },
        xAxis: {
          type: 'category', data: this.equity.dates || [],
          ...ax, axisLabel: { fontSize: 9, hideOverlap: true, ...ax.axisLabel },
        },
        yAxis: {
          type: 'value', ...ax,
          axisLabel: { fontSize: 10, formatter: (v) => `${(v * 100).toFixed(1)}%`, ...ax.axisLabel },
        },
        series: [{
          type: 'bar', barMaxWidth: 12,
          // 正收益日实心涨红 / 负收益日空心跌绿描边（K 线同族语法，§12.2 红涨绿跌）
          data: this.dailyReturns().map((v) => ({
            value: v,
            itemStyle: {
              color: (v || 0) >= 0 ? t.up : t.surface,
              borderColor: (v || 0) >= 0 ? t.up : t.down, borderWidth: 1,
            },
          })),
        }],
      });
    },
    resizeCharts() {
      Object.values(this.charts).forEach((c) => { try { c.resize(); } catch (e) { /* ignore */ } });
    },
    resizeAll() {
      this.resizeCharts();
      Object.values(CHILD_REF_MAP).forEach((refName) => {
        const child = this.$refs[refName];
        if (child && child.resize) child.resize();
      });
    },
    dailyReturns() {
      const nav = (this.equity.nav || []).map(Number);
      const out = [null];
      for (let i = 1; i < nav.length; i += 1) {
        const prev = nav[i - 1];
        out.push(Number.isFinite(nav[i]) && Number.isFinite(prev) && prev !== 0
          ? nav[i] / prev - 1 : null);
      }
      return out;
    },
    drawdownSeries() {
      const nav = (this.equity.nav || []).map(Number);
      let peak = -Infinity;
      return nav.map((v) => {
        if (!Number.isFinite(v)) return null;
        peak = Math.max(peak, v);
        return peak > 0 ? v / peak - 1 : null;
      });
    },
    rollingSharpe(returns, window) {
      return returns.map((_, i) => {
        if (i + 1 < window) return null;
        const sample = returns.slice(i + 1 - window, i + 1)
          .filter((v) => v != null && Number.isFinite(v));
        if (sample.length < window) return null;
        const mean = sample.reduce((s, v) => s + v, 0) / sample.length;
        const variance = sample.reduce((s, v) => s + (v - mean) ** 2, 0)
          / Math.max(sample.length - 1, 1);
        const std = Math.sqrt(variance);
        return std > 0 ? (mean / std) * Math.sqrt(252) : 0;
      });
    },
  },
};
</script>

<style scoped>
.report-card {
  border: 1px solid var(--hairline); background: var(--surface); border-radius: var(--radius-ctl);
  overflow: hidden;
}
/* 失败横幅：700 danger（错误族统一；❌ 模板已有，不叠加 CSS ✕） */
.report-error {
  padding: 12px var(--sp-3); background: var(--surface-2); color: var(--danger); font-weight: 700;
  font-size: 13px; border-bottom: 1px solid var(--hairline); word-break: break-all;
}
/* 降级横幅：浅彩底删除（⚠ 模板已有），文字走 ink-2 */
.report-notice {
  padding: 10px var(--sp-3); background: var(--surface-2); color: var(--ink-2); font-size: 13px;
  border-bottom: 1px solid var(--hairline);
}
/* 页签条骨架与标签排印归 global.css（.page-subnav / .subnav-tab）；
   这里只留 <button> 元素复位——不再自带灰底带、不再自定内边距与下划线 */
.tab-btn {
  appearance: none; border: none; background: transparent; cursor: pointer;
}
/* 导出条：hairline 收口的一行文本钮，不造方框；零值降静，禁用钮靠 title 自证原因 */
.export-row {
  display: flex; align-items: center; gap: 14px; flex-wrap: wrap;
  padding: var(--sp-2) var(--sp-3); border-bottom: 1px solid var(--hairline);
  font-size: var(--fs-meta); color: var(--ink-3);
}
.export-label {
  font-family: var(--font-body); letter-spacing: 0.12em; text-transform: uppercase;
}
.export-btn {
  appearance: none; border: none; background: transparent; cursor: pointer;
  padding: 2px 0; color: var(--ink-2); font-size: var(--fs-meta);
  border-bottom: 1px solid transparent;
}
.export-btn:hover:not(:disabled) { color: var(--accent); border-bottom-color: var(--accent); }
.export-btn:disabled { cursor: not-allowed; color: var(--ink-3); }
.export-count {
  margin-left: 4px; font-variant-numeric: tabular-nums; color: var(--ink-2);
}
.export-count.zero { color: var(--ink-3); }
.tab-body { min-height: 200px; }
.tab-panel {
  padding: var(--sp-3) var(--sp-3) var(--sp-5);
  display: flex; flex-direction: column; gap: var(--sp-5);
}
.kpi-band {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(140px, 1fr));
  gap: 16px;
  /* 水平缩进交给 .kpi-cell 自己的 16px（= 全站页内缩进 --sp-3），带体自身不再
     叠 14px——旧「14 + 16 = 30px」比别页多缩一整档，是本页看着不一样的成因之一。
     上沿不画线：本卡首个可见块，上沿分隔由页头 .page-mast 的 2px rule 承担 */
  padding: 0;
  border-bottom: 2px solid var(--rule);
  margin-bottom: var(--sp-3);
}
.kpi-band .kpi-value { font-size: var(--fs-title); }
.kpi-cell { padding: 16px; }
.kpi-label { margin: 0; font-size: 11px; color: var(--ink-2); }
.kpi-value {
  margin: 4px 0 0; font-family: var(--font-mono); font-size: 18px; font-weight: 700;
  font-variant-numeric: tabular-nums;
  /* 裁决 #15：关键数字 CSS 上色 gold 保留（模板死绑定不碰）；
     计划 5b 路③：字级对齐正典 .folio 语法（mono 18px/700/gold） */
  color: var(--gold);
}
.fig-section { min-width: 0; }
.fig-title { border-left: 4px solid var(--accent); padding-left: 12px; margin-bottom: 12px; }
.fig-eyebrow {
  margin: 0; font-family: var(--font-mono); font-size: 10px; letter-spacing: 0.18em;
  text-transform: uppercase; color: var(--ink-3);
}
.fig-title h3 { margin: 2px 0 0; font-size: 14px; font-weight: 600; color: var(--ink); }
.fig-note { margin: 4px 0 0; font-size: 12px; color: var(--ink-3); }
.fig-box { border: 1px solid var(--hairline); background: var(--surface); }
.fig-nav { height: 320px; }
.fig-risk { height: 300px; }
.fig-ret { height: 260px; }
.fig-empty {
  border: 1px dashed var(--hairline); padding: 24px; text-align: center;
  font-size: 12px; color: var(--ink-3);
}
.tab-state { padding: 24px; text-align: center; font-size: 13px; color: var(--ink-2); }
.tab-state.error { color: var(--danger); font-weight: 700; }
/* 暗色代码区：UnifiedReport .extra-pre / Vnpy .log-container 同构，canvas 底 surface 字双主题自动翻面 */
.code-pre {
  background: var(--canvas); color: var(--surface); border-radius: var(--radius-ctl); padding: 14px;
  font-size: 12px; line-height: 1.5; overflow: auto; max-height: 520px;
  white-space: pre-wrap; word-break: break-all; margin: 0;
}
.ledger-wrap { max-height: 440px; overflow: auto; border: 1px solid var(--hairline); }
.ledger { width: 100%; min-width: 640px; border-collapse: collapse; font-size: 12px; }
.ledger thead th {
  position: sticky; top: 0; background: var(--surface-2); color: var(--ink);
  text-align: left; padding: 8px 12px; font-weight: 600; border-bottom: 1px solid var(--hairline);
}
.ledger td { padding: 7px 12px; border-top: 1px solid var(--hairline); color: var(--ink); }
.ledger .num-col, .ledger th.num-col { text-align: right; }
.mono { font-family: var(--font-mono); }
/* 买卖语法 v2（裁决 #17，与 K 线三角同源）：买 = 700 up 红，卖 = 常规 down 绿 */
.side-tag {
  display: inline-block; padding: 1px 7px; border-radius: var(--radius-ctl); font-size: 11px;
}
.side-tag.buy { color: var(--up); font-weight: 700; }
.side-tag.sell { color: var(--down); font-weight: 400; }
/* 标的链接按钮：虚线随 ink-3，hover 加深 accent + 加粗（边框宽度不变防行高跳动） */
.sym-link {
  appearance: none; background: none; border: none; padding: 0;
  font: inherit; color: inherit; cursor: pointer;
  border-bottom: 1px dashed var(--ink-3);
}
.sym-link:hover { color: var(--accent); font-weight: 700; border-bottom-color: var(--accent); }
.metrics-wrap { overflow-x: auto; border: 1px solid var(--hairline); }
.metrics-table { width: 100%; border-collapse: collapse; font-size: 12px; }
.metrics-table td { border-bottom: 1px solid var(--hairline); padding: 7px 12px; }
.metrics-table tr:last-child td { border-bottom: none; }
.metric-key { width: 50%; background: var(--surface-2); color: var(--ink-2); font-family: var(--font-mono); }
.metric-val { text-align: right; font-variant-numeric: tabular-nums; color: var(--gold); }
</style>
