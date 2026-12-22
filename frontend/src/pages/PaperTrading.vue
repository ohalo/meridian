<template>
  <div class="paper-page">
    <div class="page-container">
      <!-- Z1 报头（场景化：组合舰队监控台）：eyebrow 承载页面域身份，大字给场景；
           命令条位 = 刷新（次）+ 新建账户（主）同排一命令带 -->
      <header class="page-mast sec-mast">
        <div class="sec-id">
          <p class="sec-eyebrow">Paper · 模拟实盘</p>
          <h2 class="sec-title">舰队总览</h2>
          <p class="sec-count"><span class="folio">{{ accounts.length }}</span> 个账户<span v-if="loading"> · 刷新中</span></p>
        </div>
        <div class="sec-actions">
          <div class="tool-row">
            <button class="btn btn-secondary btn-quiet" :disabled="loading" @click="fetchList(false)">
              {{ loading ? '刷新中...' : '刷新' }}
            </button>
            <button class="btn btn-primary" @click="openCreateDialog">新建账户</button>
          </div>
        </div>
      </header>

      <!-- Z2 舰队 KPI 带：accounts 本地聚合（FleetKpiBand 纯 computed；空列表整带不渲染）。
           舰队总览口径 = 全量 accounts（不随「只看今日」过滤变形） -->
      <FleetKpiBand :accounts="accounts" />

      <!-- 今日盈亏排行 mini（前3/后3）：砍除记档——字段实查账户行 summary 无任何盈亏
           字段（无当日/日盈亏；return_pct 为累计收益率非今日盈亏，today_trade_count
           为笔数非金额），总纲规则 6 禁假数据，不留排序假替身 -->

      <div class="filter-bar">
        <label class="filter-check">
          <input type="checkbox" v-model="onlyToday"> 只看今日有交易
        </label>
        <span class="filter-note">显示 {{ visibleAccounts.length }} / {{ accounts.length }} 个账户</span>
      </div>

      <div class="page-body">
        <div v-if="errorMessage" class="inline-error">{{ errorMessage }}</div>
        <div v-if="toast" class="inline-toast" :class="toastType">{{ toast }}</div>

        <div v-if="loading && !accounts.length" class="empty-state">加载中...</div>
        <div v-else-if="!accounts.length" class="empty-state">
          还没有模拟实盘账户。点击「新建账户」，选择一个回测策略，绑定虚拟资金即可开始每日自动模拟。
        </div>
        <div v-else-if="!visibleAccounts.length" class="empty-state">
          今日没有账户产生成交。
        </div>

        <div v-else class="table-scroll">
          <table class="table">
            <colgroup>
              <col class="col-acct"><col class="col-strategy"><col class="col-status">
              <col class="col-capital"><col class="col-total"><col class="col-return"><col class="col-holdings">
              <col class="col-today"><col class="col-lasttrade"><col class="col-lastdate">
              <col class="col-lastrun"><col class="col-ops">
            </colgroup>
            <thead>
              <tr>
                <th>账户</th>
                <th>策略</th>
                <th>状态</th>
                <th class="num-col">初始资金</th>
                <th class="num-col">总资产</th>
                <th class="num-col">累计收益</th>
                <th class="num-col">持仓</th>
                <th class="num-col sortable"
                    :aria-sort="sortDir ? (sortDir === 'desc' ? 'descending' : 'ascending') : 'none'"
                    title="点击切换排序：降序 → 升序 → 默认">
                  <button class="th-sort" @click="toggleSort">当日成交<span v-if="sortDir">{{ sortDir === 'desc' ? ' ▼' : ' ▲' }}</span></button>
                </th>
                <th class="num-col">最近模拟日成交</th>
                <th>最后模拟日</th>
                <th>最近运行</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              <template v-for="acct in visibleAccounts" :key="acct.id">
                <tr>
                  <td class="cell-name" :title="acct.name">
                    <button class="expand-btn" :disabled="!canExpand(acct)"
                            :title="canExpand(acct) ? '展开最近模拟日成交' : '账户尚未运行'"
                            @click="toggleExpand(acct)">
                      {{ expanded[acct.id] ? '▾' : '▸' }}
                    </button>
                    <router-link :to="`/paper/${acct.id}`" class="link">
                      {{ acct.name }}
                    </router-link>
                  </td>
                  <td :title="acct.strategy_id"><code class="code-chip">{{ acct.strategy_id }}</code></td>
                  <td>
                    <!-- 运行状态脉冲灯：运行中账户行 accent 脉冲状态点（模板内联判断，
                         零 script 增改；reduced-motion 退化为静点） -->
                    <span v-if="acct.status === 'running'" class="pulse-dot" title="账户运行中"></span>
                    <span class="status-badge" :class="acct.status">{{ statusLabel(acct) }}</span>
                    <span v-if="acct.execution_mode && acct.execution_mode !== 'daily'"
                          class="mode-chip" :title="runnerTitle(acct)">
                      {{ modeLabel(acct) }}
                    </span>
                  </td>
                  <td class="num-col">{{ formatMoney(acct.initial_capital) }}</td>
                  <td class="num-col">
                    {{ acct.summary && acct.summary.total_value != null
                       ? formatMoney(acct.summary.total_value) : '—' }}
                  </td>
                  <td class="num-col">
                    <span v-if="acct.summary && acct.summary.return_pct != null"
                          :class="retClass(acct.summary.return_pct)">
                      {{ formatPct(acct.summary.return_pct) }}
                    </span>
                    <span v-else>—</span>
                  </td>
                  <td class="num-col">{{ acct.summary ? acct.summary.position_count : 0 }}</td>
                  <td class="num-col">
                    <span v-if="todayCount(acct) > 0" class="trade-badge">{{ todayCount(acct) }}</span>
                    <span v-else>0</span>
                  </td>
                  <td class="num-col">
                    <span v-if="acct.summary && acct.summary.latest_date != null">
                      {{ acct.summary.latest_trade_count != null ? acct.summary.latest_trade_count : 0 }}
                    </span>
                    <span v-else>—</span>
                  </td>
                  <td>{{ (acct.summary && acct.summary.latest_date) || '—' }}</td>
                  <td>
                    <span v-if="acct.summary && acct.summary.last_run_status"
                          :title="acct.summary.last_run_message || ''">
                      <span class="run-dot" :class="acct.summary.last_run_status"></span>
                      {{ acct.summary.last_run_status }}
                      {{ acct.summary.last_run_date || '' }}
                    </span>
                    <span v-else>未运行</span>
                  </td>
                  <td class="row-actions">
                    <button class="row-action" type="button" :disabled="busyId === acct.id"
                            @click="handleRun(acct)">运行</button>
                    <button v-if="acct.status === 'running'" class="row-action" type="button"
                            :disabled="busyId === acct.id" @click="handlePause(acct)">暂停</button>
                    <button v-else class="row-action" type="button"
                            :disabled="busyId === acct.id" @click="handleResume(acct)">恢复</button>
                    <router-link :to="`/paper/${acct.id}`" class="row-action">详情</router-link>
                    <button class="row-action danger" type="button" :disabled="busyId === acct.id"
                            @click="handleDelete(acct)">删除</button>
                  </td>
                </tr>
                <tr v-if="expanded[acct.id]" class="detail-row">
                  <td colspan="12">
                    <div class="detail-panel">
                      <div class="detail-title">
                        {{ tradeDetails[acct.id].day }} 成交
                        <template v-if="tradeDetails[acct.id] && tradeDetails[acct.id].trades && tradeDetails[acct.id].trades.length">
                          （{{ tradeDetails[acct.id].trades.length }} 笔）
                        </template>
                      </div>
                      <div v-if="!tradeDetails[acct.id] || tradeDetails[acct.id].loading"
                           class="detail-hint">加载中...</div>
                      <div v-else-if="tradeDetails[acct.id].error" class="detail-hint detail-error">
                        {{ tradeDetails[acct.id].error }}
                        <button class="btn btn-secondary btn-quiet" @click="loadTrades(acct)">重试</button>
                      </div>
                      <div v-else-if="!tradeDetails[acct.id].trades.length" class="detail-hint">
                        当日无成交
                      </div>
                      <table v-else class="table detail-table">
                        <thead>
                          <tr>
                            <th>方向</th>
                            <th>代码</th>
                            <th class="num-col">数量</th>
                            <th class="num-col">成交价</th>
                            <th class="num-col">金额</th>
                            <th class="num-col">费用</th>
                          </tr>
                        </thead>
                        <tbody>
                          <tr v-for="t in tradeDetails[acct.id].trades" :key="t.id">
                            <td>
                              <span class="side-badge" :class="t.side">
                                {{ t.side === 'buy' ? '买入' : '卖出' }}
                              </span>
                            </td>
                            <td><code class="code-chip">{{ t.order_book_id }}</code></td>
                            <td class="num-col">{{ t.quantity }}</td>
                            <td class="num-col">{{ formatPrice(t.price) }}</td>
                            <td class="num-col">{{ formatMoney(t.amount) }}</td>
                            <td class="num-col">{{ formatMoney(t.fee) }}</td>
                          </tr>
                        </tbody>
                      </table>
                    </div>
                  </td>
                </tr>
              </template>
            </tbody>
          </table>
        </div>
      </div>
    </div>

    <!-- 新建账户对话框 -->
    <div v-if="showCreate" class="modal-mask" @click.self="closeCreateDialog">
      <div class="modal-panel">
        <div class="modal-header">
          <h3>新建模拟实盘账户</h3>
          <button class="modal-close" @click="closeCreateDialog">×</button>
        </div>
        <div class="modal-body">
          <div v-if="createError" class="inline-error">{{ createError }}</div>
          <div class="form-grid">
            <label class="form-item">
              <span class="form-label">账户名称 *</span>
              <input v-model.trim="form.name" class="text-input" type="text"
                     placeholder="如：ETF折价轮动-实盘模拟">
            </label>
            <label class="form-item">
              <span class="form-label">绑定策略 *</span>
              <div v-if="lockedMode" class="locked-strategy">
                <code class="code-chip">{{ lockedStrategyName || lockedStrategyUuid }}</code>
                <span class="locked-hint">已锁定来源策略，不可更改</span>
              </div>
              <select v-else v-model="form.strategy_id" class="text-input">
                <option value="">请选择策略</option>
                <option v-for="s in strategies" :key="s.id" :value="s.id">
                  {{ s.id }}{{ s.name && s.name !== s.id ? `（${s.name}）` : '' }}
                </option>
              </select>
            </label>
            <label class="form-item">
              <span class="form-label">初始资金（元）</span>
              <input v-model="form.initial_capital" class="text-input" type="number" min="1000" step="1000">
            </label>
            <label class="form-item">
              <span class="form-label">起始日期</span>
              <input v-model="form.start_date" class="text-input" type="date">
            </label>
            <label class="form-item">
              <span class="form-label">成交价模式</span>
              <select v-model="form.price_mode" class="text-input">
                <option value="close">当日收盘价（与日线回测一致）</option>
                <option value="open">当日开盘价（接近实盘开盘撮合）</option>
              </select>
            </label>
            <label class="form-item">
              <span class="form-label">佣金费率</span>
              <input v-model="form.commission_rate" class="text-input" type="number" step="0.0001" min="0">
            </label>
            <label class="form-item">
              <span class="form-label">最低佣金（元）</span>
              <input v-model="form.min_commission" class="text-input" type="number" step="1" min="0">
            </label>
            <label class="form-item">
              <span class="form-label">印花税率（卖出，ETF=0）</span>
              <input v-model="form.stamp_tax_rate" class="text-input" type="number" step="0.0001" min="0">
            </label>
            <label class="form-item">
              <span class="form-label">滑点（bp，1bp=0.01%）</span>
              <input v-model="form.slippage_bp" class="text-input" type="number" step="1" min="0">
            </label>
            <label class="form-item">
              <span class="form-label">基准指数</span>
              <input v-model="form.benchmark" class="text-input" type="text" placeholder="000300.XSHG">
            </label>
            <label class="form-check">
              <input v-model="form.t_plus_one" type="checkbox"> T+1（当日买入次日可卖）
            </label>
            <label class="form-check">
              <input v-model="form.auto_run" type="checkbox"> 创建后立即补跑历史
            </label>
          </div>
          <p class="form-hint">
            补跑说明：账户将从起始日期逐交易日模拟到最新行情（需要 ETF 候选池/净值数据覆盖，
            行情来自新浪/东财日线接口）。此后每个工作日 15:30 自动运行当日模拟。
          </p>
        </div>
        <div class="modal-footer">
          <button class="btn btn-secondary" @click="closeCreateDialog">取消</button>
          <button class="btn btn-primary" :disabled="creating" @click="handleCreate">
            {{ creating ? '创建中...' : '创建' }}
          </button>
        </div>
      </div>
    </div>
  </div>
</template>

<script>
import {
  listAccounts, createAccount, deleteAccount,
  pauseAccount, resumeAccount, runAccount, getTrades
} from '@/api/paper';
import { listStrategies } from '@/api/strategyFiles';
import { getStrategy as getRegistryStrategy } from '@/api/strategies';
import { normalizeStrategyList } from '@/utils/strategyNormalize';
// W1-5 白名单增改①：舰队 KPI 带组件（本地聚合，零 API）
import FleetKpiBand from '@/components/paper/FleetKpiBand.vue';

export default {
  name: 'PaperTrading',
  // W1-5 白名单增改②：组件注册（除此之外 script 零改动）
  components: { FleetKpiBand },
  data() {
    return {
      loading: false,
      accounts: [],
      strategies: [],
      errorMessage: '',
      toast: '',
      toastType: 'ok',
      busyId: '',
      showCreate: false,
      creating: false,
      createError: '',
      // route.query.strategy 预填：锁定统一策略登记表 uuid（payload 走 strategy_uuid）
      lockedMode: false,
      lockedStrategyUuid: '',
      lockedStrategyName: '',
      pollTimer: null,
      toastTimer: null,
      onlyToday: false,
      sortDir: '',
      expanded: {},
      tradeDetails: {},
      form: this.defaultForm()
    };
  },
  mounted() {
    this.fetchList(true);
    this.fetchStrategies();
    const preset = this.$route.query.strategy;
    // 深链入口按设计预留；query 重复参数（数组）时取首个（M-6）
    const uuid = Array.isArray(preset) ? preset[0] : preset;
    if (uuid) {
      // 策略管理/批量结果跳转携带统一策略 uuid：打开创建弹窗并锁定该策略
      this.openLockedCreateDialog(String(uuid).trim());
    }
  },
  beforeUnmount() {
    this.stopPolling();
    if (this.toastTimer) clearTimeout(this.toastTimer);
  },
  computed: {
    visibleAccounts() {
      let list = this.accounts;
      if (this.onlyToday) {
        list = list.filter((a) => a.summary && (a.summary.today_trade_count || 0) > 0);
      }
      if (this.sortDir) {
        list = [...list].sort((a, b) => {
          const av = (a.summary && a.summary.today_trade_count) || 0;
          const bv = (b.summary && b.summary.today_trade_count) || 0;
          return this.sortDir === 'desc' ? bv - av : av - bv;
        });
      }
      return list;
    },
  },
  methods: {
    defaultForm() {
      return {
        name: '',
        strategy_id: '',
        strategy_uuid: '',
        initial_capital: 1000000,
        start_date: new Date().toISOString().slice(0, 10),
        price_mode: 'close',
        commission_rate: 0.0003,
        min_commission: 5,
        stamp_tax_rate: 0,
        slippage_bp: 0,
        benchmark: '000300.XSHG',
        t_plus_one: true,
        auto_run: true
      };
    },
    async fetchList(showLoading = true) {
      if (showLoading) this.loading = true;
      this.errorMessage = '';
      try {
        const res = await listAccounts();
        this.accounts = res.accounts || [];
        this.syncPolling();
      } catch (e) {
        this.errorMessage = this.extractError(e, '账户列表加载失败');
      } finally {
        this.loading = false;
      }
    },
    async fetchStrategies() {
      try {
        const res = await listStrategies({ limit: 200 });
        this.strategies = normalizeStrategyList(res);
      } catch (e) {
        // 策略列表加载失败不阻塞页面（创建时再提示）
        this.strategies = [];
      }
    },
    openCreateDialog() {
      this.form = this.defaultForm();
      this.createError = '';
      this.lockedMode = false;
      this.lockedStrategyUuid = '';
      this.lockedStrategyName = '';
      this.showCreate = true;
    },
    // 统一关闭入口（×/取消/遮罩）：创建中禁止关闭；
    // 锁定态关闭时复位并清掉 query 预填参数（I-3/M-5）
    closeCreateDialog() {
      if (this.creating) {
        return;
      }
      this.showCreate = false;
      if (this.lockedMode) {
        this.lockedMode = false;
        this.lockedStrategyUuid = '';
        this.lockedStrategyName = '';
        this.$router.replace({ query: {} });
      }
    },
    async openLockedCreateDialog(uuid) {
      this.form = this.defaultForm();
      this.form.strategy_uuid = uuid;
      this.form.strategy_id = '';
      this.createError = '';
      this.lockedMode = true;
      this.lockedStrategyUuid = uuid;
      this.lockedStrategyName = '';
      this.showCreate = true;
      try {
        const res = await getRegistryStrategy(uuid);
        const row = (res && res.strategy) || {};
        this.lockedStrategyName = row.name || uuid;
        if (!this.form.name) {
          this.form.name = `${this.lockedStrategyName}-模拟`;
        }
      } catch (e) {
        // 展示名拉取失败不阻塞建账户（后端提交时仍会校验 uuid）
        this.lockedStrategyName = uuid;
        this.createError = this.extractError(e, '策略信息加载失败');
      }
    },
    async handleCreate() {
      this.creating = true;
      this.createError = '';
      try {
        await createAccount({ ...this.form });
        this.showCreate = false;
        this.showToast('账户创建成功' + (this.form.auto_run ? '，后台补跑已启动' : ''), 'ok');
        if (this.lockedMode) {
          // 清掉 query 预填参数，避免刷新后再次进入锁定态
          this.lockedMode = false;
          this.$router.replace({ query: {} });
        }
        await this.fetchList(false);
      } catch (e) {
        this.createError = this.extractError(e, '账户创建失败');
      } finally {
        this.creating = false;
      }
    },
    async handleRun(acct) {
      this.busyId = acct.id;
      try {
        await runAccount(acct.id, {});
        this.showToast(`账户「${acct.name}」模拟任务已启动`, 'ok');
        this.startPolling();
      } catch (e) {
        this.showToast(this.extractError(e, '触发运行失败'), 'error');
      } finally {
        this.busyId = '';
      }
    },
    async handlePause(acct) {
      this.busyId = acct.id;
      try {
        await pauseAccount(acct.id);
        this.showToast(`账户「${acct.name}」已暂停`, 'ok');
        await this.fetchList(false);
      } catch (e) {
        this.showToast(this.extractError(e, '暂停失败'), 'error');
      } finally {
        this.busyId = '';
      }
    },
    async handleResume(acct) {
      this.busyId = acct.id;
      try {
        await resumeAccount(acct.id);
        this.showToast(`账户「${acct.name}」已恢复`, 'ok');
        await this.fetchList(false);
      } catch (e) {
        this.showToast(this.extractError(e, '恢复失败'), 'error');
      } finally {
        this.busyId = '';
      }
    },
    async handleDelete(acct) {
      if (!window.confirm(`确定删除账户「${acct.name}」？持仓/成交/净值记录将一并删除。`)) {
        return;
      }
      this.busyId = acct.id;
      try {
        await deleteAccount(acct.id);
        this.showToast(`账户「${acct.name}」已删除`, 'ok');
        await this.fetchList(false);
      } catch (e) {
        this.showToast(this.extractError(e, '删除失败'), 'error');
      } finally {
        this.busyId = '';
      }
    },
    // ---- 轮询：有账户在运行中时每 5s 刷新 ----
    syncPolling() {
      const anyRunning = this.accounts.some(
        (a) => a.summary && (a.summary.running || a.status === 'running' && a.summary.last_run_status === 'running')
      );
      const anyManualRunning = this.accounts.some(
        (a) => a.summary && a.summary.last_run_status === 'running'
      );
      if (anyRunning || anyManualRunning) this.startPolling();
      else this.stopPolling();
    },
    startPolling() {
      if (this.pollTimer) return;
      this.pollTimer = setInterval(() => {
        this.fetchList(false).then(() => {
          const stillRunning = this.accounts.some(
            (a) => a.summary && a.summary.last_run_status === 'running'
          );
          if (!stillRunning) this.stopPolling();
        });
      }, 5000);
    },
    stopPolling() {
      if (this.pollTimer) {
        clearInterval(this.pollTimer);
        this.pollTimer = null;
      }
    },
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
    statusLabel(acct) {
      if (acct.summary && acct.summary.last_run_status === 'running') return '运行中';
      return acct.status === 'running' ? '进行中' : '已暂停';
    },
    modeLabel(acct) {
      return acct.execution_mode === 'minute' ? '分钟' : 'Tick';
    },
    runnerTitle(acct) {
      const rs = acct.summary && acct.summary.runner_status;
      if (!rs) return '盘中模式（runner 未启动——拉起窗口 09:10–15:00）';
      const hb = acct.summary.runner_heartbeat || '';
      return `runner: ${rs}${hb ? ` · 心跳 ${hb}` : ''}`;
    },
    formatMoney(v) {
      if (v == null) return '—';
      return Number(v).toLocaleString('zh-CN', { maximumFractionDigits: 2 });
    },
    formatPct(v) {
      if (v == null) return '—';
      return `${Number(v) >= 0 ? '+' : ''}${Number(v).toFixed(2)}%`;
    },
    retClass(v) {
      if (v == null) return '';
      return Number(v) >= 0 ? 'ret-pos' : 'ret-neg';
    },
    toggleSort() {
      if (this.sortDir === '') this.sortDir = 'desc';
      else if (this.sortDir === 'desc') this.sortDir = 'asc';
      else this.sortDir = '';
    },
    todayCount(acct) {
      return (acct.summary && acct.summary.today_trade_count) || 0;
    },
    canExpand(acct) {
      return !!(acct.summary && acct.summary.latest_date);
    },
    toggleExpand(acct) {
      const id = acct.id;
      if (this.expanded[id]) {
        delete this.expanded[id];
        return;
      }
      this.expanded[id] = true;
      this.loadTrades(acct);
    },
    async loadTrades(acct) {
      const id = acct.id;
      const day = acct.summary && acct.summary.latest_date;
      if (!day) return;
      this.tradeDetails[id] = { day, loading: true, error: '', trades: [] };
      try {
        const res = await getTrades(id, { start: day, end: day, limit: 200 });
        this.tradeDetails[id] = { day, loading: false, error: '', trades: res.trades || [] };
      } catch (e) {
        this.tradeDetails[id] = {
          day,
          loading: false,
          error: this.extractError(e, '成交明细加载失败'),
          trades: [],
        };
      }
    },
    formatPrice(v) {
      if (v == null) return '—';
      return Number(v).toFixed(4);
    }
  }
};
</script>

<style scoped>
/* 页面包络：正典列表页语法（StrategiesIndex .strategies-page 同款） */
.paper-page {
  display: flex;
  flex-direction: column;
  gap: 0;
  flex: 1;
  min-height: 0;
  max-width: var(--page-max);
  margin: 0 auto;
}


/* Z1 档案报头：eyebrow→大字→folio 计数，编辑部件语（正典逐字） */
/* .sec-mast 根级六项（display/justify/align/gap/padding/border-bottom）已交还 theme/global.css 的 .page-mast 正典 */
.sec-eyebrow {
  margin: 0; font-family: var(--font-mono); font-size: 10px; letter-spacing: 0.18em;
  text-transform: uppercase; color: var(--ink-3);
}
.sec-title { margin: 2px 0 0; font-size: var(--fs-title); font-weight: 700; color: var(--ink); }
.sec-count { margin: 4px 0 0; font-size: var(--fs-meta); color: var(--ink-2); }
.folio { font-family: var(--font-mono); font-size: 18px; font-weight: 700; color: var(--gold); }
.sec-actions { display: flex; flex-direction: column; align-items: flex-end; gap: var(--sp-2); }
.tool-row { display: flex; gap: var(--sp-1); }

/* Z2 检索条（正典；本页筛选器只有「只看今日」勾选，filter-select/search-wrap 无引用不引） */
.filter-bar {
  display: flex; align-items: center; gap: var(--sp-2);
  padding: var(--sp-2) var(--sp-3);
}
.filter-note { margin-left: auto; font-family: var(--font-mono); font-size: 11px; color: var(--ink-3); }

.filter-check {
  display: flex;
  align-items: center;
  gap: 4px;
  font-size: 12px;
  color: var(--ink);
  cursor: pointer;
  white-space: nowrap;
}

.page-body {
  padding: 0;
  display: flex;
  flex-direction: column;
  flex: 1;
  min-height: 0;
}

/* Z4 表格语法（正典逐字） */
.table-scroll { margin: 0 var(--sp-3); border: 1px solid var(--rule); background: var(--surface); }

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

.cell-name { font-weight: 600; }

/* 行操作文字链接排：常态 ink 600、hover accent、danger 位常态 danger 700（正典逐字） */
.row-actions { white-space: nowrap; }
.row-action {
  border: none; background: none; padding: 2px 4px; cursor: pointer;
  font: inherit; font-weight: 600; color: var(--ink);
  border-bottom: 1px solid var(--hairline);
}
.row-action:hover:not(:disabled) { color: var(--accent); border-bottom-color: var(--accent); }
.row-action.danger { color: var(--danger); font-weight: 700; border-bottom-color: transparent; }
/* danger 位 hover 保红（特异性压过通用 :hover 变蓝规则） */
.row-action.danger:hover:not(:disabled) { color: var(--danger); border-bottom-color: var(--danger); }
.row-action:disabled { opacity: 0.45; cursor: not-allowed; }
.row-action + .row-action { margin-left: 10px; }

/* 本页 12 列 colgroup 宽度（th 宽度统一走 colgroup，不用内联 style） */
.col-acct { width: 10%; } .col-strategy { width: 9%; } .col-status { width: 10%; }
.col-capital { width: 7%; } .col-total { width: 8%; } .col-return { width: 7%; }
.col-holdings { width: 5%; } .col-today { width: 6%; } .col-lasttrade { width: 8%; }
.col-lastdate { width: 8%; } .col-lastrun { width: 7%; } .col-ops { width: 15%; }

.num-col {
  text-align: right;
  font-variant-numeric: tabular-nums;
}

/* 覆盖 .table thead th 的 text-align:left（特异性更高），保证数字列头右对齐 */
.table .num-col {
  text-align: right;
}

.sortable {
  cursor: pointer;
  user-select: none;
}

.sortable:hover {
  color: var(--accent);
}

/* 排序表头钮（button 正典=PaperAccountDetail .th-sort；审②③ M1 判例：
   th 裸 @click 键盘不可达，HEAD 继承雷一律钮化收编，v2 新页不留） */
.th-sort {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  padding: 0;
  border: none;
  background: transparent;
  font: inherit;
  letter-spacing: inherit;
  text-transform: inherit;
  color: inherit;
  cursor: pointer;
}
.th-sort:hover { color: var(--accent); }

/* ---- 页级增补（非正典块；保本页滚动/12 列最小宽度能力，勿与正典块混改） ---- */
.table-scroll { flex: 1; overflow: auto; min-height: 0; }
.table { min-width: 1280px; }
/* router-link(<a>) 形态的 row-action：去掉 UA 下划线，靠正典 border-bottom 语法 */
a.row-action { text-decoration: none; }

/* 排印纪律：列表长文本单行截断（正例 ReportLibrary 5b 审查⑥ I-1 同款）：fixed 布局 colgroup 定宽，
   长 token（账户名/策略码）ellipsis，模板 :title 兜可读；
   例外放行并列名：操作格见 .table .row-actions，多行明细行格见 .table .detail-row > td */
.table tbody td { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
/* 例外放行①：操作/按钮格不截断不裁切（按钮保持可点可 hover） */
.table .row-actions { overflow: visible; text-overflow: clip; }

.empty-state {
  padding: 48px 16px;
  text-align: center;
  color: var(--ink-2);
  font-size: 13px;
}

.inline-error {
  border: 1px solid var(--hairline);
  color: var(--danger);
  font-weight: 700;
  padding: 8px 12px;
  border-radius: var(--radius-ctl);
  margin: 12px 16px;
  font-size: 12px;
}

.inline-error::before {
  content: '✕ ';
}

.inline-toast {
  padding: 8px 12px;
  border-radius: var(--radius-ctl);
  margin: 12px 16px 0;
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

/* 链接语法：accent + 下划线；hover 去线改粗（3C 保留） */
.link {
  color: var(--accent);
  text-decoration: underline;
  font-weight: 600;
}

.link:hover {
  text-decoration: none;
  font-weight: 700;
}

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

.mode-chip {
  display: inline-block;
  margin-left: 4px;
  padding: 1px 8px;
  border-radius: var(--radius-ctl);
  font-size: 11px;
  background: var(--surface-2);
  color: var(--ink-2);
  border: 1px solid var(--hairline);
}

.run-dot {
  display: inline-block;
  width: 7px;
  height: 7px;
  border-radius: 50%;
  margin-right: 4px;
}

/* 状态点走状态语法 v2：成功 ink-2 / 失败 danger / 运行 accent / 跳过 ink-3（相邻状态文字承载语义） */
.run-dot.success { background: var(--ink-2); }
.run-dot.failed { background: var(--danger); }
.run-dot.skipped { background: var(--ink-3); }
.run-dot.running { background: var(--accent); }

/* ---- W1-5 运行状态脉冲灯（页级增补，非正典块）----
   运行中账户行状态点：accent 静点 + 外圈 ping 扩散（与 FleetKpiBand 脉冲同源语法，
   scoped 各自持有互不串扰）；prefers-reduced-motion 退化为静点 */
.pulse-dot {
  position: relative;
  display: inline-block;
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--accent);
  margin-right: 6px;
  vertical-align: middle;
}

.pulse-dot::after {
  content: '';
  position: absolute;
  inset: 0;
  border-radius: 50%;
  background: var(--accent);
  animation: fleet-ping 1.8s cubic-bezier(0, 0, 0.2, 1) infinite;
}

@keyframes fleet-ping {
  0% { transform: scale(1); opacity: 0.5; }
  75%, 100% { transform: scale(2.2); opacity: 0; }
}

@media (prefers-reduced-motion: reduce) {
  .pulse-dot::after { animation: none; }
}

/* 收益列走全站涨跌语法：正 = 粗体 up（涨红），负 = down（跌绿） */
.ret-pos { color: var(--up); font-weight: 700; }
.ret-neg { color: var(--down); font-weight: 400; }

.trade-badge {
  display: inline-block;
  padding: 1px 8px;
  border-radius: var(--radius-ctl);
  font-size: 11px;
  font-weight: 700;
  color: var(--ink);
}

.expand-btn {
  border: none;
  background: none;
  cursor: pointer;
  font-size: 11px;
  color: var(--ink-2);
  padding: 0 4px 0 0;
}

.expand-btn:disabled {
  color: var(--ink-3);
  cursor: not-allowed;
}

/* 例外放行②：展开明细行格设计多行，不截断（.table 前缀抬特异性压过 .table tbody td 单行纪律） */
.table .detail-row > td {
  background: var(--surface-2);
  padding: 8px 12px 10px 36px;
  white-space: normal;
  overflow: visible;
  text-overflow: clip;
}

.detail-title {
  font-size: 12px;
  font-weight: 600;
  color: var(--ink);
  margin-bottom: 6px;
}

.detail-hint {
  font-size: 12px;
  color: var(--ink-3);
  padding: 4px 0;
}

/* 失败提示 = 700 danger + ✕ 前缀 */
.detail-error {
  color: var(--danger);
  font-weight: 700;
}

.detail-error::before { content: '✕ '; }

/* 嵌套成交明细表：还原内容自适应宽（全局 fixed 布局与 1280 min-width 不适用）；
   正典 thead 无 sticky/底色，原 static 覆盖规则随之清剿 */
.detail-table {
  min-width: 0;
  width: auto;
  table-layout: auto;
}

.detail-table th,
.detail-table td {
  padding: 4px 12px;
  border-bottom: 1px solid var(--hairline);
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

/* 按钮语法（正典逐字；btn-danger 本页无引用不引，btn-quiet 依正典顺序居 .btn-secondary 后） */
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

/* ---- 新建账户弹窗（3C 结构冻结，仅随全局语法） ---- */
.modal-mask {
  position: fixed;
  inset: 0;
  background: var(--overlay);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 1000;
}

.modal-panel {
  background: var(--surface);
  border: 1px solid var(--hairline);
  border-radius: var(--radius-ctl);
  width: 720px;
  max-width: calc(100vw - var(--sp-6));
  /* 弹窗纵边距非报头派生：保留裸 80px（批一台账第 7 条，任务 10 统一收口） */
  max-height: calc(100vh - 80px);
  display: flex;
  flex-direction: column;
}

.modal-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 14px 20px;
  border-bottom: 1px solid var(--hairline);
}

.modal-header h3 {
  margin: 0;
  font-size: 15px;
  font-weight: 600;
}

.modal-close {
  border: none;
  background: none;
  font-size: 20px;
  cursor: pointer;
  color: var(--ink-2);
  line-height: 1;
}

.modal-body {
  padding: 16px 20px;
  overflow: auto;
}

.modal-footer {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  padding: 12px 20px;
  border-top: 1px solid var(--hairline);
}

.form-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 12px 16px;
}

.form-item {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.form-label {
  font-size: 12px;
  color: var(--ink-2);
}

.form-check {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  color: var(--ink);
}

.form-hint {
  margin: 14px 0 0;
  font-size: 11px;
  color: var(--ink-3);
  line-height: 1.6;
}

.locked-strategy {
  display: flex;
  flex-direction: column;
  gap: 4px;
  border: 1px dashed var(--ink-3);
  background: var(--surface-2);
  border-radius: var(--radius-ctl);
  padding: 6px 8px;
}

.locked-hint {
  font-size: 11px;
  color: var(--ink-3);
}

.text-input {
  width: 100%;
  border: 1px solid var(--hairline);
  border-radius: var(--radius-ctl);
  padding: 6px 8px;
  font-size: 12px;
  color: var(--ink);
  background: var(--surface);
  transition: border-color 0.15s ease;
}

.text-input:hover {
  border-color: var(--ink-3);
}

.text-input:focus:not(:focus-visible) {
  outline: none;
  border-color: var(--accent);
}
</style>
