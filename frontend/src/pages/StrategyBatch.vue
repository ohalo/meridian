<template>
  <div class="batch-page">
    <div class="page-container">
      <!-- 命令条式场景横幅（任务舰队控制台）：eyebrow + 标题/计数摘要同行 + 动作区 -->
      <header class="page-mast cmd-mast">
        <div class="mast-id">
          <p class="mast-eyebrow">Batch Fleet · 任务舰队控制台</p>
          <div class="mast-title-row">
            <h2 class="mast-title">批量回测</h2>
            <p class="mast-counts">
              <span>在册 <b class="num">{{ invTotal }}</b></span>
              <span class="dot">·</span>
              <span><router-link class="mast-count-link" :to="{ path: '/strategies', query: { classification: 'runnable' } }"
                    title="到「策略管理」按「可回测」复核清单（服务端过滤，深链可分享）">可回测 <b class="num">{{ summary.inventory && summary.inventory.runnable || 0 }}</b></router-link></span>
              <span class="dot">·</span>
              <span><router-link class="mast-count-link" :to="{ path: '/strategies', query: { classification: 'unsupported' } }"
                    title="到「策略管理」按「不支持」复核清单（服务端过滤，深链可分享）">不支持 <b class="num bad">{{ summary.inventory && summary.inventory.unsupported || 0 }}</b></router-link></span>
              <span class="dot">·</span>
              <span><router-link class="mast-count-link" :to="{ path: '/strategies', query: { classification: 'needs_review' } }"
                    title="到「策略管理」按「待复核」复核清单（服务端过滤，深链可分享）">待复核 <b class="num warn">{{ summary.inventory && summary.inventory.needs_review || 0 }}</b></router-link></span>
              <span class="dot">·</span>
              <span>平均收益 <b class="num" :class="retClass(summary.return_stats && summary.return_stats.avg)">{{ fmtPct(summary.return_stats && summary.return_stats.avg) }}</b></span>
              <span class="dot">·</span>
              <span>正收益占比 <b class="num">{{ positiveRatio }}</b></span>
              <span v-if="busy"> · 刷新中</span>
            </p>
          </div>
        </div>
        <div class="mast-actions">
          <button class="btn btn-secondary btn-quiet" :disabled="busy" @click="fetchAll">刷新</button>
          <button v-if="!progressRunning" class="btn btn-primary" :disabled="busy" @click="openStartDialog">
            启动批量回测
          </button>
          <button v-else class="btn btn-danger" :disabled="busy" @click="handleStop">停止</button>
        </div>
      </header>

      <div class="page-body">
        <div v-if="errorMessage" class="inline-error">{{ errorMessage }}</div>
        <div v-if="toast" class="inline-toast" :class="toastType">{{ toast }}</div>

        <!-- 状态汇总带：已加载窗口本地 reduce（点击失败格联动「仅看失败」） -->
        <BatchStatusBand :runs="runs" :active-failed="onlyFailed" @filter-failed="toggleOnlyFailed" />

        <!-- 批量进度（3C 冻结语法保留） -->
        <div v-if="progressRunning" class="progress-panel">
          <div class="progress-head">
            <strong>批量执行中</strong>
            <span class="meta">{{ progress.completed || 0 }} / {{ progress.total || 0 }}</span>
            <span class="meta right">成功 {{ progress.succeeded || 0 }} · 失败 {{ progress.failed || 0 }}</span>
          </div>
          <div class="progress-bar"><div class="progress-fill" :style="{ width: progressPct }"></div></div>
          <div class="meta">当前：{{ progress.current_name || '…' }}</div>
        </div>

        <!-- 回测结果分节（kicker 条） -->
        <section class="fleet-section">
          <div class="section-kicker">
            <span class="kicker-label">Backtest Runs · 回测结果</span>
            <span class="kicker-folio">{{ runsTotal }}</span>
            <button type="button" class="fail-toggle" :class="{ 'is-on': onlyFailed }" :aria-pressed="onlyFailed"
                    :title="onlyFailed ? '点击恢复显示全部已加载记录' : '仅显示已加载记录中的失败行'"
                    @click="toggleOnlyFailed">
              {{ onlyFailed ? '仅看失败 · ON' : '仅看失败' }}
            </button>
            <!-- 清单交接（裁决 C）：语料策略的分类/原因/目录清册原先铺在本页第二段，
                 与本页 runs 表同级、又与「策略管理」同义——两处主人只会让人猜哪张是真的。
                 本页只留「发起 + 进度 + 结果」，清册唯一主人＝策略管理（扫描收录亦已在该页）。 -->
            <router-link class="kicker-link" to="/strategies"
                         title="在册策略的分类、原因与目录清册统一在「策略管理」页（含扫描收录与单策略回测）">
              在册策略清册 · 分类复核 →
            </router-link>
          </div>
          <div class="filter-bar">
            <select v-model="runFilters.status" class="text-input filter-select" @change="fetchRuns(true)">
              <option value="">全部状态</option>
              <option value="success">成功（有成交）</option>
              <option value="no_trade">零成交</option>
              <option value="failed">失败</option>
              <option value="running">执行中</option>
            </select>
            <select v-model="runFilters.folder" class="text-input filter-select-wide" @change="fetchRuns(true)">
              <option value="">全部目录</option>
              <option v-for="f in folders" :key="f.folder" :value="f.folder">
                {{ f.folder || '(根目录)' }}（{{ f.n }}）
              </option>
            </select>
            <div class="search-wrap">
              <input v-model.trim="runFilters.q" class="text-input" type="text"
                     placeholder="搜索策略名" @keyup.enter="fetchRuns(true)">
            </div>
            <button class="btn btn-secondary" @click="fetchRuns(true)">查询</button>
          </div>
          <div class="table-scroll">
            <table class="table">
              <colgroup>
                <col class="col-strategy"><col class="col-folder"><col class="col-status">
                <col class="col-num"><col class="col-num"><col class="col-num"><col class="col-num">
                <col class="col-num"><col class="col-num"><col class="col-num"><col class="col-num">
                <col class="col-time"><col class="col-ops">
              </colgroup>
              <thead>
                <tr>
                  <th>策略</th>
                  <th>目录</th>
                  <th>状态</th>
                  <th v-for="col in sortableCols" :key="col.key" class="num-col sortable" tabindex="0"
                      :aria-sort="runSort.key === col.key ? (runSort.dir === 'asc' ? 'ascending' : 'descending') : 'none'"
                      title="点击按此列排序" @click="setRunSort(col.key)"
                      @keydown.enter.prevent="setRunSort(col.key)" @keydown.space.prevent="setRunSort(col.key)">{{ col.label }}<span class="sort-mark">{{ sortMark(col.key) }}</span></th>
                  <th>完成时间</th>
                  <th class="ops-col">操作</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="run in displayedRuns" :key="run.id"
                    :class="{ 'row-running': run.status === 'running' }">
                  <td class="cell-name">
                    <router-link :to="run.strategy_uuid
                                       ? `/strategies/${run.strategy_uuid}/edit`
                                       : `/batch/strategies/${run.strategy_id}`"
                                 class="strategy-name link" :title="run.source_path">
                      {{ run.name }}
                    </router-link>
                  </td>
                  <td :title="run.folder || '(根)'"><span class="folder-chip mono">{{ run.folder || '(根)' }}</span></td>
                  <td>
                    <span class="status-badge" :class="run.status">
                      <span v-if="run.status === 'running'" class="status-pulse" aria-hidden="true"></span>{{ statusLabel(run) }}
                    </span>
                    <span v-if="run.status === 'failed'" class="error-hint"
                          :title="run.error_message">!</span>
                  </td>
                  <td class="num-col" :class="retClass(run.total_return)">
                    {{ fmtPct(run.total_return) }}
                  </td>
                  <td class="num-col">{{ fmtPct(run.annual_return) }}</td>
                  <td class="num-col drawdown">
                    {{ run.max_drawdown != null ? (-run.max_drawdown * 100).toFixed(2) + '%' : '—' }}
                  </td>
                  <td class="num-col">{{ run.sharpe != null ? Number(run.sharpe).toFixed(2) : '—' }}</td>
                  <td class="num-col" :class="retClass(run.benchmark_return)">
                    {{ fmtPct(run.benchmark_return) }}
                  </td>
                  <td class="num-col" :class="retClass(run.excess_return)">
                    {{ fmtPct(run.excess_return) }}
                  </td>
                  <td class="num-col">{{ run.trade_count != null ? run.trade_count : '—' }}</td>
                  <td class="num-col">{{ run.run_seconds != null ? run.run_seconds.toFixed(0) + 's' : '—' }}</td>
                  <td class="cell-date">{{ shortTime(run.finished_at) }}</td>
                  <td class="row-actions">
                    <router-link :to="`/reports/batch/${run.id}`"
                                 class="row-action">详情</router-link>
                    <button class="row-action" type="button" @click="logRun = run">日志</button>
                    <button class="row-action" type="button" :disabled="busyId === run.id"
                            @click="handleRerun(run)">重跑</button>
                    <button class="row-action" type="button" @click="vibeRun = run">AI 诊断</button>
                    <button v-if="run.status === 'success' || run.status === 'no_trade'"
                            class="row-action" type="button" :disabled="paperLookupId === run.id"
                            title="反查统一策略登记表并创建模拟实盘账户"
                            @click="handleAddPaper(run)">
                      {{ paperLookupId === run.id ? '反查中...' : '加入模拟实盘' }}
                    </button>
                  </td>
                </tr>
                <tr v-if="!displayedRuns.length && !loadingRuns">
                  <td colspan="13" class="empty-cell">{{ runsEmptyHint }}</td>
                </tr>
              </tbody>
            </table>
          </div>
          <div v-if="runs.length < runsTotal" class="load-more">
            <button class="btn" :disabled="loadingRuns" @click="loadMoreRuns">
              {{ loadingRuns ? '加载中...' : `加载更多（共 ${runsTotal} 条）` }}
            </button>
          </div>
        </section>

      </div>
    </div>

    <!-- 启动对话框（扫描收录已移至「策略管理」统一入口） -->
    <div v-if="showDialog" class="modal-mask" @click.self="showDialog = false">
      <div class="modal-panel">
        <div class="modal-header">
          <h3>启动批量回测</h3>
          <button class="modal-close" @click="showDialog = false">×</button>
        </div>
        <div class="modal-body">
          <div v-if="dialogError" class="inline-error">{{ dialogError }}</div>
          <label class="form-item">
            <span class="form-label">策略目录（启动前先扫描入库）</span>
            <input v-model.trim="dialogForm.source_dir" class="text-input wide" type="text">
          </label>
          <label class="form-check">
            <input v-model="dialogForm.only_failed" type="checkbox">
            只补跑未成功的策略（默认跳过已成功）
          </label>
          <label class="form-item">
            <span class="form-label">数量上限（留空 = 全部待跑）</span>
            <input v-model="dialogForm.limit" class="text-input" type="number" min="1" placeholder="不限制">
          </label>
          <p class="form-hint">
            回测区间：2026-01-01 ~ 2026-12-11（bundle 数据实际止于最新月度包），
            初始资金 100 万，基准取策略 set_benchmark 声明（默认沪深300）。
            顺序执行约 1~3 分钟/策略，可随时停止；完成后在「回测结果」查看收益率等指标。
          </p>
        </div>
        <div class="modal-footer">
          <button class="btn btn-secondary" @click="showDialog = false">取消</button>
          <button class="btn btn-primary" :disabled="dialogBusy" @click="submitDialog">
            {{ dialogBusy ? '执行中...' : '启动' }}
          </button>
        </div>
      </div>
    </div>

    <!-- 运行日志弹窗 -->
    <BatchRunLogModal v-if="logRun" :run="logRun" @close="logRun = null" />
    <VibeAnalysisModal v-if="vibeRun" :run="vibeRun" @close="vibeRun = null" />

    <!-- 加入模拟实盘（反查统一登记表命中后打开） -->
    <AddPaperModal
      v-if="paperStrategy"
      :show="!!paperStrategy"
      :strategy="paperStrategy"
      @close="paperStrategy = null"
      @created="handlePaperCreated"
    />
  </div>
</template>

<script>
import {
  listStrategies, listRuns, getSummary, getProgress,
  startBatch, stopBatch, rerunRun
} from '@/api/batch';
import { listStrategies as listRegistryStrategies } from '@/api/strategies';
import BatchRunLogModal from '@/components/BatchRunLogModal.vue';
import VibeAnalysisModal from '@/components/VibeAnalysisModal.vue';
import AddPaperModal from '@/components/AddPaperModal.vue';
// W1-3 新增：状态汇总带（任务舰队控制台）
import BatchStatusBand from '@/components/batch/BatchStatusBand.vue';

const PAGE_SIZE = 50;

// W1-3 审② I-1：排序表头数据驱动（八列收 v-for，tabindex+aria-sort+Enter/Space 正典=ReportLibrary）
const SORTABLE_RUN_COLS = [
  { key: 'total_return', label: '总收益' },
  { key: 'annual_return', label: '年化' },
  { key: 'max_drawdown', label: '最大回撤' },
  { key: 'sharpe', label: '夏普' },
  { key: 'benchmark_return', label: '基准' },
  { key: 'excess_return', label: '超额' },
  { key: 'trade_count', label: '成交' },
  { key: 'run_seconds', label: '耗时' }
];

export default {
  name: 'StrategyBatch',
  components: { BatchRunLogModal, VibeAnalysisModal, AddPaperModal, BatchStatusBand },
  data() {
    return {
      logRun: null,
      vibeRun: null,
      paperStrategy: null,
      paperLookupId: '',
      loadingRuns: false,
      busy: false,
      busyId: '',
      errorMessage: '',
      toast: '',
      toastType: 'ok',
      sortableCols: SORTABLE_RUN_COLS,
      runs: [],
      runsTotal: 0,
      runsOffset: 0,
      runFilters: { status: '', folder: '', q: '' },
      folders: [],
      summary: {},
      progress: {},
      pollTimer: null,
      toastTimer: null,
      showDialog: false,
      dialogBusy: false,
      dialogError: '',
      dialogForm: { source_dir: 'E:/BaiduNetdiskDownload', only_failed: false, limit: '' },
      // ---- W1-3 新增（纯 UI 视图层）：仅看失败开关 + 指标列本地排序 ----
      onlyFailed: false,
      runSort: { key: '', dir: 'desc' }
    };
  },
  computed: {
    invTotal() {
      const inv = this.summary.inventory || {};
      return (inv.runnable || 0) + (inv.unsupported || 0)
        + (inv.needs_review || 0) + (inv.not_strategy || 0);
    },
    progressRunning() {
      return !!(this.progress && (this.progress.batch_running
        || this.progress.status === 'running'));
    },
    progressPct() {
      const total = Number(this.progress.total || 0);
      const done = Number(this.progress.completed || 0);
      if (!total) return '0%';
      return Math.min(100, Math.round(done / total * 100)) + '%';
    },
    // ---- W1-3 新增 computed（零 API 触碰：仅作用于已加载窗口的视图层） ----
    // 「仅看失败」过滤 × 指标列本地排序。分页处置记档：过滤作用于「已加载全部页」
    // 而非仅当前页——fetchRuns 的 offset 累积语义不变，服务端分页零改动；
    // 「加载更多」仍按 runs.length < runsTotal 判定（加载窗口 vs 服务端总数）。
    displayedRuns() {
      let rows = this.runs;
      if (this.onlyFailed) rows = rows.filter((r) => r.status === 'failed');
      const { key, dir } = this.runSort;
      if (!key) return rows;
      const sign = dir === 'asc' ? 1 : -1;
      return rows.slice().sort((a, b) => {
        const av = a[key];
        const bv = b[key];
        const aNil = av == null || av === '';
        const bNil = bv == null || bv === '';
        if (aNil && bNil) return 0;
        if (aNil) return 1; // 空值恒沉底（不随升/降向翻转）
        if (bNil) return -1;
        return (Number(av) - Number(bv)) * sign;
      });
    },
    positiveRatio() {
      const rs = this.summary.return_stats;
      return rs && rs.positive_ratio != null
        ? (rs.positive_ratio * 100).toFixed(1) + '%' : '—';
    },
    runsEmptyHint() {
      if (this.onlyFailed) {
        return this.runs.length
          ? '已加载窗口内无失败记录——可关闭「仅看失败」或「加载更多」扩大窗口。'
          : '暂无回测记录。点击「启动批量回测」开始；在册策略的分类与原因清册见「策略管理」。';
      }
      return '暂无回测记录。点击「启动批量回测」开始；在册策略的分类与原因清册见「策略管理」。';
    }
  },
  mounted() {
    this.fetchAll();
  },
  beforeUnmount() {
    this.stopPolling();
    if (this.toastTimer) clearTimeout(this.toastTimer);
  },
  methods: {
    async fetchAll() {
      this.errorMessage = '';
      await Promise.all([
        this.fetchSummary(), this.fetchFolders(),
        this.fetchRuns(false), this.fetchProgress()
      ]);
      this.syncPolling();
    },
    async fetchSummary() {
      try {
        const res = await getSummary();
        this.summary = res;
      } catch (e) {
        this.errorMessage = this.extractError(e, '汇总加载失败');
      }
    },
    async fetchFolders() {
      try {
        const res = await listStrategies({ limit: 1 });
        this.folders = res.folders || [];
      } catch (e) { /* 目录加载失败不阻塞 */ }
    },
    async fetchRuns(reset = true) {
      if (reset) { this.runsOffset = 0; }
      this.loadingRuns = true;
      try {
        const res = await listRuns({
          limit: PAGE_SIZE, offset: this.runsOffset,
          status: this.runFilters.status || undefined,
          folder: this.runFilters.folder || undefined,
          q: this.runFilters.q || undefined
        });
        const rows = res.runs || [];
        this.runs = reset ? rows : this.runs.concat(rows);
        this.runsTotal = res.total || 0;
        this.runsOffset += rows.length;
      } catch (e) {
        this.errorMessage = this.extractError(e, '回测结果加载失败');
      } finally {
        this.loadingRuns = false;
      }
    },
    loadMoreRuns() { this.fetchRuns(false); },
    async fetchProgress() {
      try {
        const res = await getProgress();
        this.progress = res.progress || {};
      } catch (e) { /* 进度加载失败不阻塞 */ }
    },
    openStartDialog() {
      this.dialogError = '';
      this.showDialog = true;
    },
    async submitDialog() {
      this.dialogBusy = true;
      this.dialogError = '';
      try {
        const payload = {
          source_dir: this.dialogForm.source_dir,
          only_failed: this.dialogForm.only_failed
        };
        if (this.dialogForm.limit) payload.limit = Number(this.dialogForm.limit);
        await startBatch(payload);
        this.showToast('批量回测已在后台启动，进度自动刷新', 'ok');
        this.showDialog = false;
        this.startPolling();
        await this.fetchAll();
      } catch (e) {
        this.dialogError = this.extractError(e, '操作失败');
      } finally {
        this.dialogBusy = false;
      }
    },
    // ---- 加入模拟实盘：反查统一策略登记表（workspace run 同样在列，终审 I-2） ----
    async handleAddPaper(run) {
      this.paperLookupId = run.id;
      try {
        let items = (await listRegistryStrategies({
          ref_type: 'batch_strategy',
          ref_id: run.strategy_id
        })).items || [];
        if (!items.length) {
          // workspace run（T5 LEFT JOIN 后进列表）：按 workspace_file 回退二查
          items = (await listRegistryStrategies({
            ref_type: 'workspace_file',
            ref_id: run.strategy_id
          })).items || [];
        }
        if (!items.length) {
          // 两路皆空才提示；文案中性（workspace 行本就不经「扫描收录」）
          this.showToast(`「${run.name}」未找到该策略的登记记录`, 'error');
          return;
        }
        this.paperStrategy = items[0];
      } catch (e) {
        this.showToast(this.extractError(e, '登记反查失败'), 'error');
      } finally {
        this.paperLookupId = '';
      }
    },
    handlePaperCreated(account) {
      this.paperStrategy = null;
      const name = (account && account.name) || '';
      this.showToast(name ? `模拟实盘账户「${name}」创建成功` : '模拟实盘账户创建成功', 'ok');
    },
    async handleStop() {
      if (!window.confirm('确定停止批量回测？当前策略完成后暂停。')) return;
      this.busy = true;
      try {
        await stopBatch();
        this.showToast('已发送停止请求', 'ok');
      } catch (e) {
        this.showToast(this.extractError(e, '停止失败'), 'error');
      } finally {
        this.busy = false;
        this.fetchProgress();
      }
    },
    async handleRerun(run) {
      this.busyId = run.id;
      try {
        await rerunRun(run.id);
        this.showToast(`「${run.name}」已触发重跑`, 'ok');
        this.startPolling();
      } catch (e) {
        this.showToast(this.extractError(e, '重跑触发失败'), 'error');
      } finally {
        this.busyId = '';
      }
    },
    // ---- W1-3 新增纯 UI toggle（不触碰任何 API/既有方法） ----
    toggleOnlyFailed() {
      this.onlyFailed = !this.onlyFailed;
    },
    setRunSort(key) {
      if (this.runSort.key === key) {
        this.runSort.dir = this.runSort.dir === 'desc' ? 'asc' : 'desc';
      } else {
        this.runSort = { key, dir: 'desc' };
      }
    },
    sortMark(key) {
      if (this.runSort.key !== key) return '';
      return this.runSort.dir === 'desc' ? ' ▼' : ' ▲';
    },
    // ---- 轮询 ----
    syncPolling() {
      const anyRunning = (this.runs || []).some((r) => r.status === 'running');
      if (this.progressRunning || anyRunning) this.startPolling();
      else this.stopPolling();
    },
    startPolling() {
      if (this.pollTimer) return;
      this.pollTimer = setInterval(async () => {
        await this.fetchProgress();
        await this.fetchRuns(true);
        await this.fetchSummary();
        const still = this.progressRunning
          || (this.runs || []).some((r) => r.status === 'running');
        if (!still) {
          // 批次收尾：刷新目录 facet（启动对话框会扫描入库，目录计数可能变）；
          // 分类清册已交「策略管理」，本页不再拉清单。
          this.stopPolling();
          await this.fetchFolders();
        }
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
      this.toastTimer = setTimeout(() => { this.toast = ''; }, 5000);
    },
    extractError(e, fallback) {
      const data = e && e.response && e.response.data;
      return (data && (data.error || data.message)) || (e && e.message) || fallback;
    },
    statusLabel(run) {
      return { success: '成功', failed: '失败', running: '执行中', pending: '排队', no_trade: '零成交' }[run.status] || run.status;
    },
    fmtPct(v) {
      if (v == null) return '—';
      const pct = Number(v) * 100;
      return `${pct >= 0 ? '+' : ''}${pct.toFixed(2)}%`;
    },
    retClass(v) {
      if (v == null) return '';
      return Number(v) >= 0 ? 'ret-pos' : 'ret-neg';
    },
    shortTime(iso) {
      if (!iso) return '—';
      return String(iso).replace('T', ' ').slice(5, 16);
    }
  }
};
</script>

<style scoped>
.batch-page {
  display: flex;
  flex-direction: column;
  flex: 1;
  min-height: 0;
  max-width: var(--page-max);
  margin: 0 auto;
}


/* ---- 命令条式场景横幅（W1-3：doc-mast 重排——eyebrow 行 + 标题/计数摘要同行） ---- */
/* .cmd-mast 根级六项（display/justify/align/gap/padding/border-bottom）已交还 theme/global.css 的 .page-mast 正典 */

.mast-id { min-width: 0; }

.mast-eyebrow {
  margin: 0;
  font-family: var(--font-mono);
  font-size: 10px;
  letter-spacing: 0.18em;
  text-transform: uppercase;
  color: var(--ink-3);
}

.mast-title-row {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: var(--sp-1) var(--sp-3);
  margin-top: 2px;
}

.mast-title {
  margin: 0;
  font-size: var(--fs-title);
  font-weight: 700;
  color: var(--ink);
  white-space: nowrap;
}

/* 计数摘要条（旧 stats-grid 卡堆的清单/收益维度并入此行——弃卡片堆） */
.mast-counts {
  margin: 0;
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: var(--sp-1) var(--sp-2);
  font-family: var(--font-mono);
  font-size: 10px;
  letter-spacing: 0.06em;
  color: var(--ink-2);
}

.mast-counts .dot { color: var(--ink-3); }
.mast-counts .num { font-size: 12px; font-weight: 700; color: var(--ink); font-variant-numeric: tabular-nums; }
.mast-counts .num.bad { color: var(--danger); }
.mast-counts .num.warn { color: var(--warn); }

.mast-actions {
  display: flex;
  align-items: center;
  gap: var(--sp-2);
  flex-shrink: 0;
}

/* 批量进度区保留 3C 语法（.meta 仍被冻结的 progress-panel 消费） */
.meta { font-size: 11px; color: var(--ink-2); }
.meta.right { margin-left: auto; }

.page-body {
  padding: 14px 16px;
  display: flex;
  flex-direction: column;
  gap: 14px;
  overflow: auto;
  flex: 1;
  min-height: 0;
}

.progress-panel {
  border: 1px solid var(--hairline);
  background: var(--surface-2);
  border-radius: var(--radius-ctl);
  padding: 10px 14px;
}

.progress-head { display: flex; align-items: center; gap: 10px; font-size: 12px; }

.progress-bar {
  height: 8px;
  background: var(--surface);
  border: 1px solid var(--hairline);
  border-radius: var(--radius-ctl);
  margin: 8px 0 6px;
  overflow: hidden;
}

.progress-fill {
  height: 100%;
  background: var(--accent);
  transition: width 0.5s ease;
}

/* ---- 分节 kicker 条（回测结果 / 策略清单同一信息层级；替代旧 tabs） ---- */
.fleet-section { display: flex; flex-direction: column; gap: 10px; }

.fleet-section + .fleet-section {
  border-top: 1px solid var(--hairline);
  padding-top: var(--sp-3);
}

.section-kicker {
  display: flex;
  align-items: baseline;
  gap: var(--sp-2);
}

/* 清册交接链（清单从本页退役后就地留的门）：靠右、mono，与 kicker 同谱不当按钮 */
.kicker-link {
  margin-left: auto;
  font-family: var(--font-mono);
  font-size: 10px;
  letter-spacing: 0.14em;
  text-transform: uppercase;
  color: var(--ink-3);
  text-decoration: none;
  border-bottom: 1px solid transparent;
}

.kicker-link:hover {
  color: var(--accent);
  border-bottom-color: var(--accent);
}

.kicker-label {
  font-family: var(--font-mono);
  font-size: 10px;
  letter-spacing: 0.18em;
  text-transform: uppercase;
  color: var(--ink-3);
}

.kicker-folio {
  font-family: var(--font-mono);
  font-size: 14px;
  font-weight: 700;
  color: var(--gold);
  font-variant-numeric: tabular-nums;
}

/* 「仅看失败」toggle：mono 片钮；ON = danger 底反白（沿 btn-danger 裁决#1 语法） */
.fail-toggle {
  margin-left: auto;
  border: 1px solid var(--hairline);
  background: var(--surface);
  color: var(--ink-2);
  font-family: var(--font-mono);
  font-size: 10px;
  letter-spacing: 0.14em;
  padding: 3px 10px;
  border-radius: var(--radius-ctl);
  cursor: pointer;
  white-space: nowrap;
  transition: color 0.15s ease, border-color 0.15s ease, background-color 0.15s ease;
}

.fail-toggle:hover { border-color: var(--danger); color: var(--danger); }
.fail-toggle.is-on {
  background: var(--danger);
  border-color: var(--danger);
  color: var(--on-accent);
}

/* Z2 检索条（正典转录；分节内保留 wrap） */
.filter-bar {
  display: flex; align-items: center; gap: var(--sp-2);
  flex-wrap: wrap;
}
.text-input {
  border: 1px solid var(--hairline);
  border-radius: var(--radius-ctl);
  padding: 6px 8px;
  font-size: 12px;
  color: var(--ink);
  background: var(--surface);
  transition: border-color 0.15s ease;
}
.text-input:hover { border-color: var(--ink-3); }
.text-input:focus:not(:focus-visible) { outline: none; border-color: var(--accent); }
/* 弹窗输入框保留 wide 语法 */
.text-input.wide { min-width: 420px; width: 100%; }
.filter-select { width: 130px; }
.filter-select-wide { width: 180px; }
.search-wrap { flex: 1; max-width: 320px; min-width: 160px; }

/* Z4 排印列表（正典转录）：table+colgroup / thead mono 大写 / 行 hover inset */
.table-scroll { overflow: auto; border: 1px solid var(--rule); background: var(--surface); }

/* 13 列宽表：保留 auto 布局防 fixed+nowrap 溢出（colgroup 百分比作宽度提示）；横向滚动现状保持 */
.table { width: 100%; border-collapse: collapse; min-width: 1080px; }
.col-strategy { width: 13%; } .col-folder { width: 9%; } .col-status { width: 9%; }
.col-num { width: 6.0%; } .col-time { width: 8%; } .col-ops { width: 13%; }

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
/* 宽表（13 列）保留单行排布——3C 既有语法 */
.table th, .table td { white-space: nowrap; }

/* 列表长文本单行截断（报告库 5b 审查⑥ I-1 同方言）：正文格 nowrap+ellipsis，全文靠 :title 兜底 */
.table tbody td { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
/* 截断例外：操作格 / 空态提示格放行（高特异性压过正文格规则） */
.table tbody td.row-actions,
.table tbody td.empty-cell { overflow: visible; text-overflow: clip; }

/* ---- W1-3：指标列本地排序表头（▲▼ 指示挂激活列） ---- */
th.sortable { cursor: pointer; user-select: none; }
th.sortable:hover { color: var(--accent); }
.sort-mark { color: var(--accent); margin-left: 2px; }

/* ---- W1-3：运行中行——首格 hairline 左 accent inset 线（进行中语义） ---- */
.table tbody tr.row-running > td:first-child {
  box-shadow: inset 3px 0 0 0 var(--accent);
}

.cell-name { font-weight: 600; }
.cell-date { color: var(--ink-2); }

.mono {
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, 'Liberation Mono', monospace;
}

/* 行操作文字链接排（正典 Z4）：常态 ink 600、hover accent */
.row-actions { white-space: nowrap; }
.row-action {
  border: none; background: none; padding: 2px 4px; cursor: pointer;
  font: inherit; font-weight: 600; color: var(--ink); text-decoration: none;
  border-bottom: 1px solid var(--hairline);
}
.row-action:hover:not(:disabled) { color: var(--accent); border-bottom-color: var(--accent); }
.row-action:disabled { opacity: 0.45; cursor: not-allowed; }
.row-action + .row-action { margin-left: 10px; }

.num-col { text-align: right; font-variant-numeric: tabular-nums; }

/* 覆盖 .table td 的 text-align:left（优先级更高），保证数字列右对齐 */
.table .num-col { text-align: right; }

.strategy-name { font-weight: 600; color: var(--ink); text-decoration: none; }

/* 链接语法：accent + 下划线；hover 去 underline 改粗 */
.strategy-name.link {
  color: var(--accent);
  text-decoration: underline;
}

.strategy-name.link:hover { text-decoration: none; font-weight: 700; }

.folder-chip {
  background: var(--surface-2);
  border: 1px solid var(--hairline);
  border-radius: var(--radius-ctl);
  padding: 1px 6px;
  font-size: 11px;
  color: var(--ink-2);
}

/* 状态徽章：删底留字，走状态语法（完成 ink-2 / 失败 700 danger+✕ / 运行 700 accent / 等待 ink-3） */
.status-badge {
  display: inline-block;
  padding: 1px 8px;
  border-radius: var(--radius-ctl);
  font-size: 11px;
}

.status-badge.success { color: var(--ink-2); }
.status-badge.failed { color: var(--danger); font-weight: 700; }
.status-badge.failed::before { content: '✕ '; }
.status-badge.running { color: var(--accent); font-weight: 700; }
.status-badge.pending { color: var(--ink-3); }
.status-badge.no_trade { color: var(--ink-3); }

/* W1-3：运行中状态点脉冲（徽章内 accent 圆点，opacity 呼吸） */
.status-pulse {
  display: inline-block;
  width: 6px;
  height: 6px;
  margin-right: 5px;
  border-radius: 50%;
  background: var(--accent);
  animation: row-pulse 1.4s ease-in-out infinite;
}

@keyframes row-pulse {
  0%, 100% { opacity: 1; }
  50% { opacity: 0.15; }
}

/* 动效退化（paper 族先例）：减少动态偏好下状态点退化为静点不闪 */
@media (prefers-reduced-motion: reduce) {
  .status-pulse { animation: none; }
}

.error-hint {
  display: inline-block;
  margin-left: 4px;
  color: var(--ink);
  font-weight: 700;
  cursor: help;
}

/* 收益列走全站涨跌语法（§12.2 红涨绿跌）：正 = ▲ 粗体 up，负 = down
   （W1-3：旧 stats-grid 已弃，stat-value 复合选择器随之退役） */
/* 页头分类计数深链：文字本色，hover 给 accent 下划——是入口不是按钮 */
.mast-count-link {
  color: inherit;
  text-decoration: none;
  border-bottom: 1px solid transparent;
}

.mast-count-link:hover {
  color: var(--accent);
  border-bottom-color: var(--accent);
}

.ret-pos { color: var(--up); font-weight: 700; }
.ret-neg { color: var(--down); font-weight: 400; }
.drawdown { color: var(--down); }

.empty-cell {
  text-align: center;
  color: var(--ink-3);
  padding: 16px 10px;
}

/* 加载更多=分页语义：Z5 文字钮语法（background:none） */
.load-more { text-align: center; padding: var(--sp-2) 0; }
.load-more .btn { border: none; background: none; color: var(--ink); font-weight: 600; padding: 2px 6px; }
.load-more .btn:hover:not(:disabled) { color: var(--accent); background: none; }
.load-more .btn:disabled { opacity: 0.45; }

.inline-error {
  border: 1px solid var(--hairline);
  color: var(--danger);
  font-weight: 700;
  padding: 8px 12px;
  border-radius: var(--radius-ctl);
  font-size: 12px;
}

.inline-error::before { content: '✕ '; }

.inline-toast { padding: 8px 12px; border-radius: var(--radius-ctl); font-size: 12px; }
.inline-toast.ok { color: var(--ink-2); }
.inline-toast.error { color: var(--danger); font-weight: 700; }
.inline-toast.error::before { content: '✕ '; }

/* 按钮族（正典转录） */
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

/* 危险按钮（裁决#1：danger 红底 + on-accent 字，hover --danger-hover） */
.btn-danger {
  background: var(--danger);
  color: var(--on-accent);
  border-color: var(--danger);
}

.btn-danger:hover:not(:disabled) {
  background: var(--danger-hover);
  border-color: var(--danger-hover);
}

.btn-secondary {
  background: var(--surface);
}

/* 次操作降档：透明底+hairline，hover 走 accent 语法（正典 Z1；置于按钮族后保层叠序） */
.btn-quiet { background: transparent; border-color: var(--hairline); }
.btn-quiet:hover:not(:disabled) { border-color: var(--accent); color: var(--accent); }

.ops-col { white-space: nowrap; }

/* modal */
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
  width: 560px;
  max-width: calc(100vw - var(--sp-6));
  max-height: calc(100vh - var(--modal-inset-y));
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

.modal-header h3 { margin: 0; font-size: 15px; font-weight: 600; }

.modal-close { border: none; background: none; font-size: 20px; cursor: pointer; color: var(--ink-2); line-height: 1; }

.modal-body { padding: 16px 20px; overflow: auto; display: flex; flex-direction: column; gap: 12px; }

.modal-footer {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  padding: 12px 20px;
  border-top: 1px solid var(--hairline);
}

.form-item { display: flex; flex-direction: column; gap: 4px; }
.form-label { font-size: 12px; color: var(--ink-2); }
.form-check { display: flex; align-items: center; gap: 6px; font-size: 12px; color: var(--ink); }
.form-hint { margin: 4px 0 0; font-size: 11px; color: var(--ink-3); line-height: 1.6; }
</style>
