<template>
  <div class="paper-detail-page">
    <div v-if="loading" class="empty-state">加载中...</div>
    <div v-else-if="errorMessage" class="inline-error">{{ errorMessage }}</div>

    <div v-else-if="account" class="page-container">
      <router-link to="/paper" class="doc-back">‹ BACK · 返回</router-link>

      <!-- 页头（场景化）：账户名升格标题 + 状态徽常驻；右侧净值迷你 sparkline -->
      <header class="page-mast doc-mast">
        <div class="doc-id">
          <p class="sec-eyebrow">Paper · 模拟实盘账户</p>
          <div class="title-row">
            <h2 class="doc-title">{{ account.name }}</h2>
            <span class="status-badge" :class="statusClass">{{ statusText }}</span>
          </div>
          <p class="doc-meta">
            ID {{ accountId }}
            · 策略 <code class="code-chip">{{ account.strategy_id }}</code>
            · 起始 {{ account.start_date }}
            · {{ account.price_mode === 'open' ? '开盘价成交' : '收盘价成交' }}
            · 佣金 {{ (account.commission_rate * 10000).toFixed(2) }}‱
            · 滑点 {{ account.slippage_bp }}bp
            · {{ account.t_plus_one ? 'T+1' : 'T+0' }}
          </p>
        </div>
        <!-- 净值 sparkline：equityRows 现有时序（getEquity 已取，零新增 API）；<2 点不渲染 -->
        <figure v-if="sparkPoints" class="mast-spark"
                :title="`净值趋势（总资产）· 最新 ${fmtMoney(sparkLast)}`">
          <svg viewBox="0 0 100 28" preserveAspectRatio="none" aria-hidden="true">
            <polyline :points="sparkPoints" fill="none" stroke="var(--accent)"
                      stroke-width="1.5" vector-effect="non-scaling-stroke" />
          </svg>
          <figcaption>净值 · {{ equityRows.length }} 个交易日</figcaption>
        </figure>
      </header>

      <!-- 命令条：操作钮归位（功能与文案与原页头一致） -->
      <div class="command-bar">
        <div class="tool-row">
          <router-link :to="`/reports/paper/${accountId}`" class="btn btn-secondary btn-quiet">绩效报告</router-link>
          <button class="btn btn-secondary btn-quiet" :disabled="busy" @click="fetchAll(false)">刷新</button>
          <button v-if="account.status === 'running'" class="btn btn-secondary btn-quiet"
                  :disabled="busy" @click="handlePause">暂停</button>
          <button v-else class="btn btn-secondary btn-quiet"
                  :disabled="busy" @click="handleResume">恢复</button>
          <button v-if="canStopRunner" class="btn btn-secondary btn-quiet" :disabled="busy"
                  @click="handleStopRunner">停止 Runner</button>
        </div>
        <button class="btn btn-primary" :disabled="busy || summary.running" @click="handleRun">
          {{ summary.running ? '模拟运行中...' : '立即运行' }}
        </button>
      </div>

      <!-- 锚点快速导航：sticky 于页头下方（滚动吸顶）；右段状态常驻 -->
      <nav class="anchor-nav" aria-label="页内导航">
        <div class="anchor-tabs">
          <button v-for="a in anchors" :key="a.key" class="anchor-tab"
                  :class="{ on: activeAnchor === a.key }" @click="scrollToSection(a)">
            {{ a.label }}
          </button>
        </div>
        <span class="anchor-status" :class="statusClass">
          <span class="status-dot" />{{ statusText }}
        </span>
      </nav>

      <div class="page-body">
        <div v-if="toast" class="inline-toast" :class="toastType">{{ toast }}</div>

        <!-- 账户概览（驾驶舱常驻区） -->
        <div class="stats-grid">
          <div class="stat-item">
            <div class="stat-label">总资产</div>
            <div class="stat-value">{{ fmtMoney(summary.total_value) }}</div>
          </div>
          <div class="stat-item">
            <div class="stat-label">累计收益</div>
            <div class="stat-value" :class="retClass(summary.return_pct)">
              {{ fmtPct(summary.return_pct) }}
            </div>
          </div>
          <div class="stat-item">
            <div class="stat-label">现金</div>
            <div class="stat-value">{{ fmtMoney(summary.cash) }}</div>
          </div>
          <div class="stat-item">
            <div class="stat-label">持仓市值</div>
            <div class="stat-value">{{ fmtMoney(summary.market_value) }}</div>
          </div>
          <div class="stat-item">
            <div class="stat-label">初始资金</div>
            <div class="stat-value">{{ fmtMoney(account.initial_capital) }}</div>
          </div>
          <div class="stat-item">
            <div class="stat-label">当前持仓</div>
            <div class="stat-value">{{ summary.position_count }}</div>
          </div>
          <div class="stat-item">
            <div class="stat-label">累计成交</div>
            <div class="stat-value">{{ summary.trade_count }} 笔</div>
          </div>
          <div class="stat-item">
            <div class="stat-label">累计费用</div>
            <div class="stat-value">{{ fmtMoney(summary.total_fee) }}</div>
          </div>
        </div>

        <!-- 净值曲线（容器冻结） -->
        <div class="section">
          <div class="section-header">
            <h3>净值曲线</h3>
            <span class="meta">
              总资产（蓝） vs 基准 {{ account.benchmark || '000300.XSHG' }} 归一化（铜金虚线）
              · {{ equityRows.length }} 个交易日
            </span>
          </div>
          <div class="chart-wrap">
            <canvas ref="equityChart"></canvas>
          </div>
        </div>

        <!-- 盘中净值（minute/tick 账户；points 为空不渲染——daily 账户零影响；容器冻结） -->
        <div v-if="intraday && intraday.points.length" class="section">
          <div class="section-header">
            <h3>盘中净值曲线</h3>
            <span class="meta">
              {{ intraday.runner && intraday.runner.trade_date || '—' }} ·
              {{ intraday.points.length }} 个净值点 · runner
              {{ intraday.runner ? intraday.runner.status : '未启动' }}
            </span>
          </div>
          <div class="chart-wrap">
            <canvas ref="intradayChart"></canvas>
          </div>
        </div>

        <!-- 三段式 · 01 仓位结构 -->
        <section ref="secPositions" class="section anchor-target">
          <div class="section-header">
            <span class="sec-index">01</span>
            <h3>当前持仓</h3>
            <span class="meta">最新价为本地缓存的最近收盘价（非实时）</span>
          </div>
          <PositionsBar :positions="positions" :trade-count="summary.trade_count" />
          <div v-if="!positions.length" class="empty-inline">当前空仓</div>
          <div v-else class="table-scroll">
            <table class="table">
              <colgroup>
                <col class="col-symbol">
                <col class="col-pnum"><col class="col-pnum"><col class="col-pnum"><col class="col-pnum">
                <col class="col-pnum"><col class="col-pnum"><col class="col-pnum">
              </colgroup>
              <thead>
                <tr>
                  <th><button class="th-sort" :class="{ on: isSorted('pos', 'symbol') }"
                              @click="sortBy('pos', 'symbol')">代码<i class="sort-ind">{{ sortIndicator('pos', 'symbol') }}</i></button></th>
                  <th class="num-col"><button class="th-sort" :class="{ on: isSorted('pos', 'quantity') }"
                              @click="sortBy('pos', 'quantity')">数量<i class="sort-ind">{{ sortIndicator('pos', 'quantity') }}</i></button></th>
                  <th class="num-col"><button class="th-sort" :class="{ on: isSorted('pos', 'available') }"
                              @click="sortBy('pos', 'available')">可用（T+1）<i class="sort-ind">{{ sortIndicator('pos', 'available') }}</i></button></th>
                  <th class="num-col"><button class="th-sort" :class="{ on: isSorted('pos', 'avg_price') }"
                              @click="sortBy('pos', 'avg_price')">成本价<i class="sort-ind">{{ sortIndicator('pos', 'avg_price') }}</i></button></th>
                  <th class="num-col"><button class="th-sort" :class="{ on: isSorted('pos', 'cost_value') }"
                              @click="sortBy('pos', 'cost_value')">成本金额<i class="sort-ind">{{ sortIndicator('pos', 'cost_value') }}</i></button></th>
                  <th class="num-col"><button class="th-sort" :class="{ on: isSorted('pos', 'latest_close') }"
                              @click="sortBy('pos', 'latest_close')">最新价<i class="sort-ind">{{ sortIndicator('pos', 'latest_close') }}</i></button></th>
                  <th class="num-col"><button class="th-sort" :class="{ on: isSorted('pos', 'latest_date') }"
                              @click="sortBy('pos', 'latest_date')">最新价日期<i class="sort-ind">{{ sortIndicator('pos', 'latest_date') }}</i></button></th>
                  <th class="num-col"><button class="th-sort" :class="{ on: isSorted('pos', 'pnl') }"
                              @click="sortBy('pos', 'pnl')">浮动盈亏<i class="sort-ind">{{ sortIndicator('pos', 'pnl') }}</i></button></th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="pos in sortedPositions" :key="pos.order_book_id">
                  <td :title="pos.order_book_id"><code class="code-chip">{{ pos.order_book_id }}</code></td>
                  <td class="num-col" :title="pos.quantity">{{ pos.quantity }}</td>
                  <td class="num-col" :title="pos.available">{{ pos.available }}</td>
                  <td class="num-col" :title="fmtPrice(pos.avg_price)">{{ fmtPrice(pos.avg_price) }}</td>
                  <td class="num-col" :title="fmtMoney(pos.quantity * pos.avg_price)">{{ fmtMoney(pos.quantity * pos.avg_price) }}</td>
                  <td class="num-col"
                      :title="pos.latest_close != null ? fmtPrice(pos.latest_close) : '—'">
                    {{ pos.latest_close != null ? fmtPrice(pos.latest_close) : '—' }}
                  </td>
                  <td class="num-col" :title="pos.latest_close_date || '—'">{{ pos.latest_close_date || '—' }}</td>
                  <td class="num-col"
                      :title="pos.latest_close != null ? fmtMoney((pos.latest_close - pos.avg_price) * pos.quantity) : '—'">
                    <span v-if="pos.latest_close != null" :class="retClass(pos.latest_close - pos.avg_price)">
                      {{ fmtMoney((pos.latest_close - pos.avg_price) * pos.quantity) }}
                    </span>
                    <span v-else>—</span>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </section>

        <!-- 三段式 · 02 交易流水 -->
        <section ref="secTrades" class="section anchor-target">
          <div class="section-header">
            <span class="sec-index">02</span>
            <h3>成交记录</h3>
            <span class="meta">共 {{ tradesTotal }} 笔，显示最近 {{ trades.length }} 笔</span>
          </div>
          <div v-if="!trades.length" class="empty-inline">暂无成交</div>
          <div v-else class="table-scroll trades-scroll">
            <table class="table">
              <colgroup>
                <col class="col-date"><col class="col-symbol"><col class="col-side">
                <col class="col-tnum"><col class="col-tnum"><col class="col-tnum"><col class="col-tnum">
              </colgroup>
              <thead>
                <tr>
                  <th><button class="th-sort" :class="{ on: isSorted('trade', 'trade_date') }"
                              @click="sortBy('trade', 'trade_date')">日期<i class="sort-ind">{{ sortIndicator('trade', 'trade_date') }}</i></button></th>
                  <th><button class="th-sort" :class="{ on: isSorted('trade', 'symbol') }"
                              @click="sortBy('trade', 'symbol')">代码<i class="sort-ind">{{ sortIndicator('trade', 'symbol') }}</i></button></th>
                  <th><button class="th-sort" :class="{ on: isSorted('trade', 'side') }"
                              @click="sortBy('trade', 'side')">方向<i class="sort-ind">{{ sortIndicator('trade', 'side') }}</i></button></th>
                  <th class="num-col"><button class="th-sort" :class="{ on: isSorted('trade', 'quantity') }"
                              @click="sortBy('trade', 'quantity')">数量<i class="sort-ind">{{ sortIndicator('trade', 'quantity') }}</i></button></th>
                  <th class="num-col"><button class="th-sort" :class="{ on: isSorted('trade', 'price') }"
                              @click="sortBy('trade', 'price')">成交价<i class="sort-ind">{{ sortIndicator('trade', 'price') }}</i></button></th>
                  <th class="num-col"><button class="th-sort" :class="{ on: isSorted('trade', 'amount') }"
                              @click="sortBy('trade', 'amount')">金额<i class="sort-ind">{{ sortIndicator('trade', 'amount') }}</i></button></th>
                  <th class="num-col"><button class="th-sort" :class="{ on: isSorted('trade', 'fee') }"
                              @click="sortBy('trade', 'fee')">费用<i class="sort-ind">{{ sortIndicator('trade', 'fee') }}</i></button></th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="t in sortedTrades" :key="t.id">
                  <td :title="t.trade_date">{{ t.trade_date }}</td>
                  <td :title="t.order_book_id"><code class="code-chip">{{ t.order_book_id }}</code></td>
                  <td :title="t.side === 'buy' ? '买入' : '卖出'">
                    <span class="side-badge" :class="t.side">{{ t.side === 'buy' ? '买入' : '卖出' }}</span>
                  </td>
                  <td class="num-col" :title="t.quantity">{{ t.quantity }}</td>
                  <td class="num-col" :title="fmtPrice(t.price)">{{ fmtPrice(t.price) }}</td>
                  <td class="num-col" :title="fmtMoney(t.amount)">{{ fmtMoney(t.amount) }}</td>
                  <td class="num-col" :title="fmtMoney(t.fee)">{{ fmtMoney(t.fee) }}</td>
                </tr>
              </tbody>
            </table>
          </div>
          <div v-if="trades.length < tradesTotal" class="load-more">
            <button class="btn btn-secondary" :disabled="loadingTrades" @click="loadMoreTrades">
              {{ loadingTrades ? '加载中...' : '加载更多' }}
            </button>
          </div>
        </section>

        <!-- 三段式 · 03 运行日志（并入第三段；run-message pre 多行设计保持） -->
        <section ref="secLogs" class="section anchor-target">
          <div class="section-header">
            <span class="sec-index">03</span>
            <h3>运行日志</h3>
            <span class="meta">最近 {{ runs.length }} 次</span>
          </div>
          <div v-if="!runs.length" class="empty-inline">尚未运行</div>
          <div v-else class="runs-list">
            <div v-for="r in runs" :key="r.id" class="run-item">
              <div class="run-head">
                <span class="run-dot" :class="r.status"></span>
                <strong>{{ r.run_date }}</strong>
                <span class="meta">{{ modeLabel(r.mode) }} · {{ r.status }} · 成交 {{ r.trades_count }} 笔</span>
                <span class="meta right">{{ r.started_at }}</span>
              </div>
              <details v-if="r.message" class="run-message">
                <summary>查看输出</summary>
                <pre>{{ r.message }}</pre>
              </details>
            </div>
          </div>
        </section>
      </div>
    </div>
  </div>
</template>

<script>
import Chart from 'chart.js/auto';
import PositionsBar from '@/components/paper/PositionsBar.vue';
import {
  getAccount, getPositions, getTrades, getEquity, getRuns,
  runAccount, pauseAccount, resumeAccount,
  getIntraday, stopRunner
} from '@/api/paper';
import {
  readChartTokens, applyChartJsDefaults, seriesLine, areaFill, onThemeFlip
} from '@/theme/chartTheme';

const TRADE_PAGE_SIZE = 100;

// 表头本地排序取值器（仅呈现层排序，数据获取零改动）；null/空串恒沉底（与方向无关）
const POS_SORT_GETTERS = {
  symbol: (p) => p.order_book_id,
  quantity: (p) => p.quantity,
  available: (p) => p.available,
  avg_price: (p) => p.avg_price,
  cost_value: (p) => p.quantity * p.avg_price,
  latest_close: (p) => p.latest_close,
  latest_date: (p) => p.latest_close_date,
  pnl: (p) => (p.latest_close != null ? (p.latest_close - p.avg_price) * p.quantity : null)
};
const TRADE_SORT_GETTERS = {
  trade_date: (t) => t.trade_date,
  symbol: (t) => t.order_book_id,
  side: (t) => t.side,
  quantity: (t) => t.quantity,
  price: (t) => t.price,
  amount: (t) => t.amount,
  fee: (t) => t.fee
};

export default {
  name: 'PaperAccountDetail',
  components: { PositionsBar },
  data() {
    return {
      loading: true,
      loadingTrades: false,
      busy: false,
      errorMessage: '',
      toast: '',
      toastType: 'ok',
      account: null,
      summary: {},
      positions: [],
      trades: [],
      tradesTotal: 0,
      tradesOffset: 0,
      equityRows: [],
      runs: [],
      intraday: null,
      intradayChart: null,
      intradayPollTimer: null,
      chart: null,
      pollTimer: null,
      toastTimer: null,
      // 锚点导航（纯 UI）：默认高亮第一段
      activeAnchor: 'positions',
      anchors: [
        { key: 'positions', label: '持仓', ref: 'secPositions' },
        { key: 'trades', label: '成交', ref: 'secTrades' },
        { key: 'logs', label: '日志', ref: 'secLogs' }
      ],
      // 表头本地排序：null = 原始接口顺序；点击循环 降序→升序→还原
      posSort: null,
      tradeSort: null
    };
  },
  computed: {
    accountId() {
      return this.$route.params.id;
    },
    canStopRunner() {
      const rs = this.summary && this.summary.runner_status;
      return !!(this.account && this.account.execution_mode !== 'daily'
                && (rs === 'running' || rs === 'starting'));
    },
    // 状态语义沿用原页头三态判词（页头徽与锚条常驻状态同源）
    statusClass() {
      if (this.summary.last_run_status === 'running') return 'running';
      return this.account && this.account.status === 'running' ? 'running' : 'paused';
    },
    statusText() {
      if (this.summary.last_run_status === 'running') return '运行中';
      return this.account && this.account.status === 'running' ? '进行中' : '已暂停';
    },
    sortedPositions() {
      return this.sortRows(this.positions, this.posSort, POS_SORT_GETTERS);
    },
    sortedTrades() {
      return this.sortRows(this.trades, this.tradeSort, TRADE_SORT_GETTERS);
    },
    // 净值 sparkline：equityRows.total_value 现有时序归一化折线点（<2 点返回空 → 不渲染）
    sparkPoints() {
      const rows = (this.equityRows || []).filter((r) => r && r.total_value != null);
      if (rows.length < 2) return '';
      const vals = rows.map((r) => Number(r.total_value));
      const min = Math.min(...vals);
      const max = Math.max(...vals);
      const span = max - min || 1;
      const W = 100;
      const H = 28;
      const PAD = 2;
      return rows.map((r, i) => {
        const x = ((W * i) / (rows.length - 1)).toFixed(2);
        const y = (PAD + (1 - (Number(r.total_value) - min) / span) * (H - PAD * 2)).toFixed(2);
        return `${x},${y}`;
      }).join(' ');
    },
    sparkLast() {
      const rows = this.equityRows || [];
      for (let i = rows.length - 1; i >= 0; i -= 1) {
        if (rows[i] && rows[i].total_value != null) return rows[i].total_value;
      }
      return null;
    }
  },
  created() {
    // 主题翻面 → 重绘两图（render 内每次现场取令牌）
    onThemeFlip(this, () => {
      this.renderChart();
      this.renderIntradayChart();
    });
  },
  mounted() {
    this.fetchAll(true);
  },
  beforeUnmount() {
    this.stopPolling();
    if (this.toastTimer) clearTimeout(this.toastTimer);
    if (this.chart) {
      this.chart.destroy();
      this.chart = null;
    }
    this.stopIntradayPolling();
    if (this.intradayChart) {
      this.intradayChart.destroy();
      this.intradayChart = null;
    }
  },
  updated() {
    // 首渲染走 v-if="loading" 分支时，account/equityRows 等未被模板读取（条件分支
    // 短路），数据赋值不会排入组件更新；真正的 DOM patch 由 finally 里的
    // loading=false 触发，可能晚于 fetchAll 中的 $nextTick 回调——导致首次加载
    // canvas ref 尚不存在、净值曲线不渲染（点刷新才出现）。updated() 保证在每次
    // DOM patch 完成后触发，这里兜底补画首次图表；后续数据刷新仍走 fetchAll 的
    // 显式 renderChart（destroy + 重建）。
    if (!this.chart && this.$refs.equityChart && this.equityRows.length) {
      this.renderChart();
    }
  },
  methods: {
    async fetchAll(showLoading = true) {
      if (showLoading) this.loading = true;
      this.errorMessage = '';
      try {
        const [acctRes, posRes, tradeRes, eqRes, runRes] = await Promise.all([
          getAccount(this.accountId),
          getPositions(this.accountId),
          getTrades(this.accountId, { limit: TRADE_PAGE_SIZE, offset: 0 }),
          getEquity(this.accountId),
          getRuns(this.accountId, 20)
        ]);
        this.account = acctRes.account;
        this.summary = (acctRes.account && acctRes.account.summary) || {};
        this.positions = posRes.positions || [];
        this.trades = tradeRes.trades || [];
        this.tradesTotal = tradeRes.total || 0;
        this.tradesOffset = this.trades.length;
        this.equityRows = eqRes.equity || [];
        this.runs = runRes.runs || [];
        this.loadIntraday();
        this.$nextTick(() => this.renderChart());
        this.syncPolling();
      } catch (e) {
        this.errorMessage = this.extractError(e, '账户详情加载失败');
      } finally {
        this.loading = false;
      }
    },
    async loadMoreTrades() {
      this.loadingTrades = true;
      try {
        const res = await getTrades(this.accountId, {
          limit: TRADE_PAGE_SIZE, offset: this.tradesOffset
        });
        const more = res.trades || [];
        this.trades = this.trades.concat(more);
        this.tradesOffset += more.length;
      } catch (e) {
        this.showToast(this.extractError(e, '成交加载失败'), 'error');
      } finally {
        this.loadingTrades = false;
      }
    },
    async handleRun() {
      this.busy = true;
      try {
        await runAccount(this.accountId, {});
        this.showToast('模拟任务已在后台启动，完成后自动刷新', 'ok');
        this.startPolling();
      } catch (e) {
        this.showToast(this.extractError(e, '触发运行失败'), 'error');
      } finally {
        this.busy = false;
      }
    },
    async handlePause() {
      this.busy = true;
      try {
        await pauseAccount(this.accountId);
        this.showToast('账户已暂停', 'ok');
        await this.fetchAll(false);
      } catch (e) {
        this.showToast(this.extractError(e, '暂停失败'), 'error');
      } finally {
        this.busy = false;
      }
    },
    async handleResume() {
      this.busy = true;
      try {
        await resumeAccount(this.accountId);
        this.showToast('账户已恢复', 'ok');
        await this.fetchAll(false);
      } catch (e) {
        this.showToast(this.extractError(e, '恢复失败'), 'error');
      } finally {
        this.busy = false;
      }
    },
    // ---- 锚点导航（纯 UI：scrollIntoView，不动数据） ----
    scrollToSection(a) {
      this.activeAnchor = a.key;
      const el = this.$refs[a.ref];
      if (el && typeof el.scrollIntoView === 'function') {
        el.scrollIntoView({ behavior: 'smooth', block: 'start' });
      }
    },
    // ---- 表头本地排序（点击循环：降序 → 升序 → 还原接口顺序） ----
    sortBy(table, key) {
      const cur = table === 'pos' ? this.posSort : this.tradeSort;
      let next;
      if (!cur || cur.key !== key) next = { key, dir: 'desc' };
      else if (cur.dir === 'desc') next = { key, dir: 'asc' };
      else next = null;
      if (table === 'pos') this.posSort = next;
      else this.tradeSort = next;
    },
    isSorted(table, key) {
      const cur = table === 'pos' ? this.posSort : this.tradeSort;
      return !!(cur && cur.key === key);
    },
    sortIndicator(table, key) {
      if (!this.isSorted(table, key)) return '';
      const cur = table === 'pos' ? this.posSort : this.tradeSort;
      return cur.dir === 'asc' ? '▲' : '▼';
    },
    sortRows(rows, sort, getters) {
      if (!sort) return rows;
      const get = getters[sort.key];
      if (!get) return rows;
      const sign = sort.dir === 'asc' ? 1 : -1;
      return [...rows].sort((a, b) => {
        const va = get(a);
        const vb = get(b);
        const aNil = va == null || va === '';
        const bNil = vb == null || vb === '';
        if (aNil || bNil) {
          if (aNil && bNil) return 0;
          return aNil ? 1 : -1;    // 空值恒沉底，与排序方向无关
        }
        const c = (typeof va === 'number' && typeof vb === 'number')
          ? va - vb
          : String(va).localeCompare(String(vb));
        return c * sign;
      });
    },
    // ---- 图表 ----
    renderChart() {
      const ctx = this.$refs.equityChart;
      if (!ctx || !this.equityRows.length) return;
      if (this.chart) {
        this.chart.destroy();
        this.chart = null;
      }
      // 每次重绘现场取令牌（主题翻面即生效，不做闭包缓存）
      const t = readChartTokens();
      applyChartJsDefaults(t, Chart);
      const labels = this.equityRows.map((r) => r.trade_date);
      const datasets = [{
        label: '总资产',
        data: this.equityRows.map((r) => r.total_value),
        borderColor: t.s1,
        backgroundColor: areaFill(t.s1, 0.08),
        borderWidth: 2,
        pointRadius: 0,
        pointHoverRadius: 3,
        tension: 0.2,
        fill: true
      }];
      // 基准归一化：benchmark_close 首日 → 初始资金
      const benchRows = this.equityRows.filter((r) => r.benchmark_close != null);
      if (benchRows.length > 1) {
        const first = benchRows[0].benchmark_close;
        const initial = this.account.initial_capital;
        const benchByDate = {};
        benchRows.forEach((r) => { benchByDate[r.trade_date] = r.benchmark_close; });
        const bench = seriesLine(t, 1);
        datasets.push({
          label: '基准（归一化）',
          data: labels.map((d) => (benchByDate[d] != null
            ? benchByDate[d] / first * initial : null)),
          borderColor: bench.color,
          borderWidth: bench.width,
          borderDash: [6, 4],
          pointRadius: 0,
          pointHoverRadius: 3,
          tension: 0.2,
          spanGaps: true,
          fill: false
        });
      }
      this.chart = new Chart(ctx, {
        type: 'line',
        data: { labels, datasets },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          animation: false,
          interaction: { mode: 'index', intersect: false },
          plugins: {
            legend: { display: true }
          },
          scales: {
            x: {
              type: 'category',
              ticks: { autoSkip: true, maxTicksLimit: 10 }
            },
            y: {
              ticks: { padding: 8 }
            }
          }
        }
      });
    },
    // ---- 盘中（计划 B：minute/tick）----
    async loadIntraday() {
      try {
        const res = await getIntraday(this.accountId);
        this.intraday = res.intraday || null;
        this.$nextTick(() => this.renderIntradayChart());
        this.syncIntradayPolling();
      } catch (e) {
        this.intraday = null;      // 盘中数据可选：失败不打断主页面
      }
    },
    renderIntradayChart() {
      const ctx = this.$refs.intradayChart;
      const rows = (this.intraday && this.intraday.points) || [];
      if (!ctx || !rows.length) return;
      if (this.intradayChart) {
        this.intradayChart.destroy();
        this.intradayChart = null;
      }
      // 每次重绘现场取令牌（主题翻面即生效，不做闭包缓存）
      const t = readChartTokens();
      applyChartJsDefaults(t, Chart);
      const labels = rows.map((r) => String(r.minute_dt).slice(11, 16));
      this.intradayChart = new Chart(ctx, {
        type: 'line',
        data: {
          labels,
          datasets: [{
            label: '总资产（盘中）',
            data: rows.map((r) => r.total_value),
            borderColor: t.s1,
            backgroundColor: areaFill(t.s1, 0.08),
            borderWidth: 2,
            pointRadius: 0,
            pointHoverRadius: 3,
            tension: 0.2,
            fill: true
          }]
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          animation: false,
          interaction: { mode: 'index', intersect: false },
          plugins: { legend: { display: true } },
          scales: {
            x: {
              type: 'category',
              ticks: { autoSkip: true, maxTicksLimit: 12 }
            },
            y: {
              ticks: { padding: 8 }
            }
          }
        }
      });
    },
    syncIntradayPolling() {
      const rs = this.summary && this.summary.runner_status;
      const intradayMode = this.account && this.account.execution_mode !== 'daily';
      if (intradayMode && (rs === 'running' || rs === 'starting')) {
        this.startIntradayPolling();
      } else {
        this.stopIntradayPolling();
      }
    },
    startIntradayPolling() {
      if (this.intradayPollTimer) return;
      this.intradayPollTimer = setInterval(() => this.loadIntraday(), 60000);
    },
    stopIntradayPolling() {
      if (this.intradayPollTimer) {
        clearInterval(this.intradayPollTimer);
        this.intradayPollTimer = null;
      }
    },
    async handleStopRunner() {
      this.busy = true;
      try {
        await stopRunner(this.accountId);
        this.showToast('已发送停止请求：runner 将在 60 秒内优雅退出', 'ok');
        await this.fetchAll(false);
      } catch (e) {
        this.showToast(this.extractError(e, '停止 runner 失败'), 'error');
      } finally {
        this.busy = false;
      }
    },
    // ---- 轮询 ----
    syncPolling() {
      if (this.summary && this.summary.last_run_status === 'running') {
        this.startPolling();
      } else {
        this.stopPolling();
      }
    },
    startPolling() {
      if (this.pollTimer) return;
      this.pollTimer = setInterval(() => {
        this.fetchAll(false).then(() => {
          if (!(this.summary && this.summary.last_run_status === 'running')) {
            this.stopPolling();
          }
        });
      }, 5000);
    },
    stopPolling() {
      if (this.pollTimer) {
        clearInterval(this.pollTimer);
        this.pollTimer = null;
      }
    },
    // ---- 格式化 ----
    showToast(message, type = 'ok') {
      this.toast = message;
      this.toastType = type;
      if (this.toastTimer) clearTimeout(this.toastTimer);
      this.toastTimer = setTimeout(() => { this.toast = ''; }, 4000);
    },
    extractError(e, fallback) {
      const data = e && e.response && e.response.data;
      return (data && (data.error || data.message)) || (e && e.message) || fallback;
    },
    fmtMoney(v) {
      if (v == null) return '—';
      return Number(v).toLocaleString('zh-CN', { maximumFractionDigits: 2 });
    },
    fmtPrice(v) {
      if (v == null) return '—';
      return Number(v).toFixed(4);
    },
    fmtPct(v) {
      if (v == null) return '—';
      return `${Number(v) >= 0 ? '+' : ''}${Number(v).toFixed(2)}%`;
    },
    retClass(v) {
      if (v == null) return '';
      return Number(v) >= 0 ? 'ret-pos' : 'ret-neg';
    },
    modeLabel(mode) {
      return { catchup: '补跑', single: '单日', manual: '手动' }[mode] || mode;
    }
  }
};
</script>

<style scoped>
.paper-detail-page {
  display: flex;
  flex-direction: column;
  flex: 1;
  min-height: 0;
  overflow: auto;
  max-width: var(--page-max);
  margin: 0 auto;
}


/* ---- 文档语法（详情页）：返回眉 + 账户报头；报头沿用 Z1 的 2px rule 下沿 ---- */
.doc-back {
  display: inline-block;
  padding: var(--sp-2) var(--sp-3) 0;
  font-family: var(--font-mono); font-size: 10px; letter-spacing: 0.18em;
  text-transform: uppercase; color: var(--ink-3); text-decoration: none;
}
.doc-back:hover { color: var(--accent); }

/* .doc-mast 根级六项（display/justify/align/gap/padding/border-bottom）已交还 theme/global.css 的 .page-mast 正典 */

.sec-eyebrow {
  margin: 0; font-family: var(--font-mono); font-size: 10px; letter-spacing: 0.18em;
  text-transform: uppercase; color: var(--ink-3);
}

/* 场景化页头：账户名升格标题，状态徽与题同行 */
.title-row { display: flex; align-items: center; gap: var(--sp-2); margin-top: 2px; }
.doc-title { margin: 0; font-size: var(--fs-title); font-weight: 700; color: var(--ink); }

.doc-meta { margin: 4px 0 0; font-family: var(--font-mono); font-size: 11px; color: var(--ink-3); line-height: 1.7; }

/* 净值 sparkline（equityRows 现有时序；<2 点整体不渲染） */
.mast-spark { margin: 0; display: flex; flex-direction: column; align-items: flex-end; gap: 3px; flex: none; }
.mast-spark svg { display: block; width: 140px; height: 28px; }
.mast-spark figcaption {
  font-family: var(--font-mono); font-size: 10px; letter-spacing: 0.14em;
  text-transform: uppercase; color: var(--ink-3);
}

/* 命令条：操作钮自页头归位于此（功能与文案不变） */
.command-bar {
  display: flex; justify-content: space-between; align-items: center;
  gap: var(--sp-3); padding: var(--sp-2) var(--sp-3);
  border-bottom: 1px solid var(--hairline);
}
.tool-row { display: flex; gap: var(--sp-1); flex-wrap: wrap; }

/* ---- 锚点导航：sticky 于页头/命令条下方，滚动吸顶；状态常驻右段 ---- */
.anchor-nav {
  position: sticky; top: 0; z-index: 6;
  display: flex; justify-content: space-between; align-items: stretch;
  padding: 0 var(--sp-3);
  background: var(--surface);
  border-bottom: 1px solid var(--hairline);
}
.anchor-tabs { display: flex; gap: 2px; }
.anchor-tab {
  padding: 9px 12px;
  background: transparent; border: none;
  border-bottom: 2px solid transparent;
  font-size: 12px; color: var(--ink-2); cursor: pointer;
}
.anchor-tab:hover { color: var(--ink); }
.anchor-tab.on { color: var(--accent); font-weight: 600; border-bottom-color: var(--accent); }

.anchor-status {
  display: inline-flex; align-items: center; gap: 6px;
  font-family: var(--font-mono); font-size: 11px;
}
.anchor-status .status-dot {
  display: inline-block; width: 8px; height: 8px; border-radius: 50%;
}
.anchor-status.running { color: var(--accent); font-weight: 700; }
.anchor-status.running .status-dot { background: var(--accent); }
.anchor-status.paused { color: var(--ink-3); }
.anchor-status.paused .status-dot { background: var(--ink-3); }

/* 锚点段落避让 sticky 吸顶条 */
.anchor-target { scroll-margin-top: 48px; }

/* 区块副标（净值/持仓/成交/日志 section-header 与运行日志行内沿用；
   统一删除项所指 .meta 族为旧页头元信息行，该处用途已随 doc-meta 清剿） */
.meta {
  font-size: 11px;
  color: var(--ink-2);
}

.meta.right { margin-left: auto; }

.page-body {
  padding: 16px;
  display: flex;
  flex-direction: column;
  gap: 20px;
  overflow: auto;
}

.stats-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(140px, 1fr));
  gap: 10px;
}

.stat-item {
  border: 1px solid var(--hairline);
  border-radius: var(--radius-ctl);
  padding: 10px 12px;
  background: var(--surface-2);
}

.stat-label {
  font-size: 11px;
  color: var(--ink-2);
  margin-bottom: 4px;
}

.stat-value {
  font-size: 16px;
  font-weight: 600;
  color: var(--gold);
  font-variant-numeric: tabular-nums;
}

.section {
  border: 1px solid var(--hairline);
  border-radius: var(--radius-ctl);
}

.section-header {
  display: flex;
  align-items: baseline;
  gap: 10px;
  padding: 10px 14px;
  border-bottom: 1px solid var(--hairline);
  background: var(--surface-2);
}

.section-header h3 {
  margin: 0;
  font-size: 13px;
  font-weight: 600;
}

/* 三段式段落序号（01/02/03）：mono 眉语法同源 */
.sec-index {
  font-family: var(--font-mono); font-size: 10px; letter-spacing: 0.14em;
  color: var(--ink-3);
}

.chart-wrap {
  height: 300px;
  padding: 12px;
}

.table-scroll { overflow: auto; }
.trades-scroll { max-height: 360px; }

/* Z4 表格语法（正典逐字；cell-name/row-action 本页无引用不引） */
.table { width: 100%; border-collapse: collapse; table-layout: fixed; }

.table thead th {
  padding: 8px 10px; text-align: left; vertical-align: middle;
  font-family: var(--font-mono); font-size: 10px; font-weight: 400;
  letter-spacing: 0.14em; text-transform: uppercase;
  color: var(--ink-3); border-bottom: 1px solid var(--rule);
}
.table tbody td {
  padding: 10px; vertical-align: middle;
  font-size: 13px; color: var(--ink); border-bottom: 1px solid var(--hairline);
}

/* 排印纪律（Z4 列表，正例 ReportLibrary .cell-* 同源）：正文行长 token 单行截断，:title 兜可读；
   本页两表无操作格，无需例外还原；运行日志 pre 为设计多行格（pre-wrap），非 tbody td 不受波及 */
.table tbody td { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }

/* 本页明细表 colgroup 宽度（th 宽度统一走 colgroup，不用内联 style） */
.col-symbol { width: 16%; }
.col-pnum { width: 12%; }
.col-date { width: 12%; }
.col-side { width: 8%; }
.col-tnum { width: 16%; }

.num-col {
  text-align: right;
  font-variant-numeric: tabular-nums;
}

/* 覆盖 .table thead th 的 text-align:left（特异性更高），保证数字列头右对齐 */
.table .num-col {
  text-align: right;
}

/* ---- 表头本地排序钮（继承 th 眉语法；active 走 accent） ---- */
.th-sort {
  display: inline-flex; align-items: center; gap: 3px;
  padding: 0; border: none; background: transparent;
  font: inherit; letter-spacing: inherit; text-transform: inherit;
  color: inherit; cursor: pointer;
}
.th-sort:hover { color: var(--ink); }
.th-sort.on { color: var(--accent); }
.sort-ind {
  font-style: normal; font-size: 9px; min-width: 9px;
  display: inline-block; text-align: center;
}

/* ---- 页级增补（非正典块；成交记录 360px 内滚需要钉头，正典 thead 无 sticky） ---- */
.trades-scroll .table thead th { position: sticky; top: 0; z-index: 1; background: var(--surface); }

.code-chip {
  background: var(--surface-2);
  border: 1px solid var(--hairline);
  border-radius: var(--radius-ctl);
  padding: 1px 6px;
  font-size: 11px;
}

/* 状态徽章：删底留字，走状态语法 v2（运行 700 accent / 已暂停 400 ink-3） */
.status-badge {
  display: inline-block;
  padding: 1px 8px;
  border-radius: var(--radius-ctl);
  font-size: 11px;
}

.status-badge.running {
  color: var(--accent);
  font-weight: 700;
}

.status-badge.paused {
  color: var(--ink-3);
}

/* 买卖语法：买 = 700 up（A 股买红），卖 = 400 down（A 股卖绿）（裁决 #17，与 K 线三角同源） */
.side-badge {
  display: inline-block;
  padding: 1px 8px;
  border-radius: var(--radius-ctl);
  font-size: 11px;
}

.side-badge.buy {
  color: var(--up);
  font-weight: 700;
}

.side-badge.sell {
  color: var(--down);
  font-weight: 400;
}

/* 收益列走全站涨跌语法：正 = 粗体 up（涨红），负 = down（跌绿）；
   复合选择器钉死对 .stat-value(gold) 的特异性（累计收益瓦片同挂两类，勿依赖源码顺序） */
.ret-pos, .stat-value.ret-pos { color: var(--up); font-weight: 700; }
.ret-neg, .stat-value.ret-neg { color: var(--down); font-weight: 400; }

.empty-state {
  padding: 48px 16px;
  text-align: center;
  color: var(--ink-2);
  font-size: 13px;
}

.empty-inline {
  padding: 20px;
  text-align: center;
  color: var(--ink-3);
  font-size: 12px;
}

.inline-error {
  border: 1px solid var(--hairline);
  color: var(--danger);
  font-weight: 700;
  padding: 8px 12px;
  border-radius: var(--radius-ctl);
  font-size: 12px;
}

.inline-error::before { content: '✕ '; }

.inline-toast {
  padding: 8px 12px;
  border-radius: var(--radius-ctl);
  font-size: 12px;
}

.inline-toast.ok {
  color: var(--ink-2);
}

.inline-toast.error {
  color: var(--danger);
  font-weight: 700;
}

.inline-toast.error::before { content: '✕ '; }

.runs-list {
  display: flex;
  flex-direction: column;
}

.run-item {
  padding: 10px 14px;
  border-bottom: 1px solid var(--hairline);
}

.run-item:last-child { border-bottom: none; }

.run-head {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12px;
}

.run-dot {
  display: inline-block;
  width: 8px;
  height: 8px;
  border-radius: 50%;
}

/* 状态点走状态语法 v2：成功 ink-2 / 失败 danger / 运行 accent / 跳过 ink-3（相邻状态文字承载语义） */
.run-dot.success { background: var(--ink-2); }
.run-dot.failed { background: var(--danger); }
.run-dot.skipped { background: var(--ink-3); }
.run-dot.running { background: var(--accent); }

.run-message {
  margin-top: 6px;
}

/* 折叠触发器走链接语法：accent + 下划线 */
.run-message summary {
  cursor: pointer;
  font-size: 11px;
  color: var(--accent);
  text-decoration: underline;
}

.run-message pre {
  margin: 6px 0 0;
  padding: 8px 10px;
  background: var(--surface-2);
  border: 1px solid var(--hairline);
  border-radius: var(--radius-ctl);
  font-size: 11px;
  white-space: pre-wrap;
  word-break: break-all;
  max-height: 240px;
  overflow: auto;
}

.load-more {
  padding: 10px 14px;
  text-align: center;
  border-top: 1px solid var(--hairline);
}

/* 按钮语法（正典逐字；btn-quiet 依正典顺序居 .btn-secondary 后） */
.btn {
  border: 1px solid var(--hairline);
  background: var(--surface);
  color: var(--ink);
  padding: 6px 12px;
  border-radius: var(--radius-ctl);
  cursor: pointer;
  font-size: 12px;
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

/* 次操作降档：透明底+hairline，hover 走 accent 语法（与 .btn-secondary 基语法一致，仅默认更静） */
.btn-quiet { background: transparent; border-color: var(--hairline); }
.btn-quiet:hover:not(:disabled) { border-color: var(--accent); color: var(--accent); }
</style>
