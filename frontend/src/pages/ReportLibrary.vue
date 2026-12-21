<template>
  <div class="library-page" :class="{ 'density-compact': density === 'compact' }">
    <div class="page-container">
      <header class="page-mast sec-mast">
        <div class="sec-id">
          <p class="sec-eyebrow">Reports · 报告档案</p>
          <h2 class="sec-title">报告库</h2>
          <p class="sec-count"><span class="folio">{{ total }}</span> 份报告 · 三源聚合<span v-if="loading"> · 刷新中</span></p>
        </div>
        <div class="sec-actions">
          <div class="tool-row">
            <div class="density-toggle" role="group" aria-label="行距密度">
              <button type="button" :class="{ active: density === 'comfort' }" :aria-pressed="density === 'comfort'"
                      title="舒适行距" @click="setDensity('comfort')">舒适</button>
              <button type="button" :class="{ active: density === 'compact' }" :aria-pressed="density === 'compact'"
                      title="紧凑行距" @click="setDensity('compact')">紧凑</button>
            </div>
            <button class="btn btn-secondary btn-quiet" :disabled="loading" @click="fetchList()">
              {{ loading ? '刷新中...' : '刷新' }}
            </button>
          </div>
        </div>
      </header>

      <!-- 检索主视觉（Scholar 式大输入框）：输入即 200ms 本地过滤（叠加在
           服务端结果上）；回车立即提交服务端检索（防抖等待作废） -->
      <div class="search-hero">
        <input
          v-model="qInput"
          class="search-input"
          type="search"
          placeholder="检索策略 / 账户 / 状态 / 来源…"
          aria-label="检索报告"
          @input="onSearchInput"
          @keyup.enter="onSearchEnter"
        >
      </div>

      <div class="search-meta">
        <span class="filter-note">
          命中 {{ total }} 条<template v-if="localQuery"> · 本地过滤「{{ localQuery }}」→ 本页 {{ displayItems.length }} 条</template><template v-if="sortLabel"> · {{ sortLabel }}{{ sortDir === 'desc' ? '↓' : '↑' }}</template>
        </span>
      </div>

      <div class="page-body">
        <div v-if="errorMessage" class="inline-error">{{ errorMessage }}</div>

        <div class="table-scroll">
          <table class="table">
            <colgroup>
              <col class="col-check"><col class="col-source"><col class="col-name"><col class="col-strategy">
              <col class="col-status"><col class="col-period"><col class="col-ret">
              <col class="col-sharpe"><col class="col-date"><col class="col-ops">
            </colgroup>
            <thead>
              <tr>
                <th class="th-check">对比</th>
                <th>来源</th>
                <th>名称</th>
                <th>策略</th>
                <th>状态</th>
                <th>区间</th>
                <th class="num-col sortable" :class="{ 'sort-active': sortKey === 'ret' }" tabindex="0"
                    :aria-sort="sortKey === 'ret' ? (sortDir === 'asc' ? 'ascending' : 'descending') : 'none'"
                    title="点击排序" @click="toggleSort('ret')"
                    @keydown.enter.prevent="toggleSort('ret')" @keydown.space.prevent="toggleSort('ret')">收益{{ sortMark('ret') }}</th>
                <th class="num-col sortable" :class="{ 'sort-active': sortKey === 'sharpe' }" tabindex="0"
                    :aria-sort="sortKey === 'sharpe' ? (sortDir === 'asc' ? 'ascending' : 'descending') : 'none'"
                    title="点击排序" @click="toggleSort('sharpe')"
                    @keydown.enter.prevent="toggleSort('sharpe')" @keydown.space.prevent="toggleSort('sharpe')">夏普{{ sortMark('sharpe') }}</th>
                <th class="sortable" :class="{ 'sort-active': sortKey === 'created_at' }" tabindex="0"
                    :aria-sort="sortKey === 'created_at' ? (sortDir === 'asc' ? 'ascending' : 'descending') : 'none'"
                    title="点击排序" @click="toggleSort('created_at')"
                    @keydown.enter.prevent="toggleSort('created_at')" @keydown.space.prevent="toggleSort('created_at')">创建时间{{ sortMark('created_at') }}</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="item in displayItems" :key="item.report_key" class="data-row"
                  :class="{ 'is-selected': isSelected(item.report_key) }" @click="openReport(item)">
                <td class="row-select-cell" @click.stop>
                  <input class="row-checkbox" type="checkbox"
                    :checked="isSelected(item.report_key)"
                    title="加入对比（最多 3 条）"
                    @change="onToggleCompare(item, $event)">
                </td>
                <td>
                  <span class="source-chip" :class="item.source">
                    {{ sourceLabel(item.source) }}
                  </span>
                </td>
                <td class="cell-name" :title="item.name">{{ item.name || '—' }}</td>
                <td class="cell-strategy" :title="item.strategy_name">{{ item.strategy_name || '—' }}</td>
                <td>
                  <span class="status-badge" :class="statusClass(item)">
                    {{ statusLabel(item) }}
                  </span>
                </td>
                <td class="cell-date" :title="periodText(item)">{{ periodText(item) }}</td>
                <td class="num-col" :class="retClass(returnOf(item))">
                  {{ fmtPct(returnOf(item)) }}
                </td>
                <td class="num-col">{{ fmtNum(sharpeOf(item)) }}</td>
                <td class="cell-date" :title="shortTime(item.created_at)">{{ shortTime(item.created_at) }}</td>
                <td class="row-actions" @click.stop>
                  <router-link
                    :to="`/reports/${item.source}/${item.id}`"
                    class="row-action"
                  >打开完整报告</router-link>
                </td>
              </tr>
              <tr v-if="!displayItems.length && !loading">
                <td colspan="10" class="empty-cell">
                  {{ emptyText }}
                </td>
              </tr>
            </tbody>
          </table>
        </div>

        <!-- 分页（翻页边界：page 钳 1..pageCount） -->
        <div class="pager">
          <button class="btn" :disabled="page <= 1 || loading" @click="goPage(page - 1)">‹ 上一页</button>
          <div class="pager-meta">
            第 {{ page }} / {{ pageCount }} 期
            <span class="pager-split">·</span>
            共 {{ total }} 条
          </div>
          <button class="btn" :disabled="page >= pageCount || loading" @click="goPage(page + 1)">下一页 ›</button>
        </div>
      </div>
    </div>

    <!-- 对比台：勾选 ≥1 条即底部浮出（固定 surface 面板 + 上沿 2px rule） -->
    <CompareDrawer
      :selected="selectedRows"
      :hint="compareHint"
      @remove="removeCompare"
      @clear="clearCompare"
    />
    <!-- 抽屉展开时的滚动占位：防止末行/分页被固定面板盖住 -->
    <div v-if="selectedRows.length" class="drawer-spacer" aria-hidden="true"></div>
  </div>
</template>

<script>
import { fetchReportLibrary } from '@/api/report';
import { returnToPctPoints } from '@/lib/returnUnits';
import CompareDrawer from '@/components/reports/CompareDrawer.vue';

const PAGE_SIZE = 20;
const SEARCH_DEBOUNCE_MS = 300;
/** 本地过滤防抖：键入即滤，快于服务端 300ms 一跳（叠加在 fetch 结果上） */
const LOCAL_DEBOUNCE_MS = 200;
/** 密度偏好持久化键（纯 UI，不进 URL/后端） */
const DENSITY_KEY = 'meridian.reports.density';
/** 对比容量上限：超出即拒收并闪提示 */
const COMPARE_MAX = 3;
/** 超选提示自动消失毫秒数 */
const COMPARE_HINT_MS = 2600;
/** 可排序列 → 元信息标签（meta 行「按 X ↓」文案用） */
const SORT_LABELS = { created_at: '创建时间', ret: '收益', sharpe: '夏普' };

export default {
  name: 'ReportLibrary',
  components: { CompareDrawer },
  data() {
    return {
      items: [],
      total: 0,
      page: 1,
      pageSize: PAGE_SIZE,
      q: '',
      qInput: '',
      loading: false,
      errorMessage: '',
      debounceTimer: null,
      reqSeq: 0, // 乱序守卫序号：过滤/翻页快速连切时仅最新一次请求允许提交
      // ---- 本地过滤层（叠加在服务端结果上，不再发请求）----
      localQuery: '',
      localTimer: null,
      // ---- 表头本地排序（默认序 = 服务端 created_at 倒序）----
      sortKey: '',
      sortDir: 'desc',
      // ---- 密度（comfort/compact，localStorage 持久化）----
      density: 'comfort',
      // ---- 对比台选择（≤3 条，持整行对象，跨翻页/刷新保留）----
      selectedRows: [],
      compareHint: '',
      compareHintTimer: null
    };
  },
  computed: {
    pageCount() {
      return Math.max(1, Math.ceil(this.total / this.pageSize));
    },
    /** 渲染行 = 服务端条目 → 本地过滤 → 本地排序（零请求，纯 computed） */
    displayItems() {
      let rows = this.items;
      const needle = String(this.localQuery || '').trim().toLowerCase();
      if (needle) {
        rows = rows.filter((item) => this.matchesLocal(item, needle));
      }
      if (this.sortKey) {
        rows = rows.slice().sort((a, b) => this.compareForSort(a, b));
      }
      return rows;
    },
    sortLabel() {
      return SORT_LABELS[this.sortKey] || '';
    },
    emptyText() {
      if (this.localQuery && this.items.length) {
        return `本页没有匹配本地过滤「${this.localQuery}」的报告。`;
      }
      if (this.q) return `没有匹配「${this.q}」的报告。换个关键词试试。`;
      return '暂无报告。批量回测、工作台任务与模拟实盘账户完成后会聚合到这里。';
    }
  },
  mounted() {
    // URL query → 状态（刷新/分享链接保持）
    const query = this.$route.query || {};
    this.q = String(query.q || '');
    this.qInput = this.q;
    const page = parseInt(query.page, 10);
    this.page = Number.isFinite(page) && page > 0 ? page : 1;
    this.loadDensity();
    this.fetchList();
  },
  beforeUnmount() {
    if (this.debounceTimer) clearTimeout(this.debounceTimer);
    if (this.localTimer) clearTimeout(this.localTimer);
    if (this.compareHintTimer) clearTimeout(this.compareHintTimer);
  },
  methods: {
    async fetchList() {
      // 乱序守卫（KlineTab.ensureLoaded 同款）：搜索/翻页快速连发时
      // 旧请求可能后到——发放递增序号，响应/收尾仅在仍属最新请求时生效，
      // 过期响应整包丢弃（含错误态），避免旧列表闪现覆盖新过滤结果。
      const seq = (this.reqSeq += 1);
      this.loading = true;
      this.errorMessage = '';
      try {
        const res = await fetchReportLibrary({
          limit: this.pageSize,
          offset: (this.page - 1) * this.pageSize,
          q: this.q || undefined
        });
        if (seq !== this.reqSeq) return; // 已被更新请求取代：迟到响应整包丢弃
        this.items = res.items || [];
        this.total = res.total || 0;
        // 翻页边界：过滤变化导致当前页越界 → 钳回末页重取
        if (!this.items.length && this.total > 0 && this.page > this.pageCount) {
          this.page = this.pageCount;
          this.syncQuery();
          await this.fetchList(); // 递归取新序号，外层收尾自动失效
          return;
        }
      } catch (e) {
        if (seq !== this.reqSeq) return; // 被取代请求的失败同样丢弃，不污染错误态
        this.errorMessage = this.extractError(e, '报告库加载失败');
        this.items = [];
        this.total = 0;
      } finally {
        // 仅最新请求收尾：被取代的旧请求不得误清新请求的 loading
        if (seq === this.reqSeq) this.loading = false;
      }
    },
    onSearchInput() {
      // 本地过滤层：200ms 防抖镜像 qInput → localQuery（computed 消费，
      // 零请求）；下方服务端 300ms 防抖路径原样保留，两层叠加。
      if (this.localTimer) clearTimeout(this.localTimer);
      this.localTimer = setTimeout(() => {
        this.localQuery = String(this.qInput || '').trim();
      }, LOCAL_DEBOUNCE_MS);
      if (this.debounceTimer) clearTimeout(this.debounceTimer);
      this.debounceTimer = setTimeout(() => {
        const q = String(this.qInput || '').trim();
        if (q === this.q) return;
        this.q = q;
        this.page = 1;
        this.syncQuery();
        this.fetchList();
      }, SEARCH_DEBOUNCE_MS);
    },
    /** 回车 = 立即提交：作废两个防抖等待，本地过滤即刻生效并直发服务端检索 */
    onSearchEnter() {
      if (this.debounceTimer) {
        clearTimeout(this.debounceTimer);
        this.debounceTimer = null;
      }
      if (this.localTimer) {
        clearTimeout(this.localTimer);
        this.localTimer = null;
      }
      this.localQuery = String(this.qInput || '').trim();
      const q = this.localQuery;
      if (q === this.q) return;
      this.q = q;
      this.page = 1;
      this.syncQuery();
      this.fetchList();
    },
    goPage(page) {
      const clamped = Math.min(Math.max(1, page), this.pageCount);
      if (clamped === this.page) return;
      this.page = clamped;
      this.syncQuery();
      this.fetchList();
    },
    syncQuery() {
      // replace 不加历史记录；空值不写入 query
      this.$router.replace({
        query: {
          q: this.q || undefined,
          page: this.page > 1 ? String(this.page) : undefined
        }
      }).catch(() => { /* 导航重复忽略 */ });
    },
    extractError(e, fallback) {
      const data = e && e.response && e.response.data;
      return (data && (data.error || data.message)) || (e && e.message) || fallback;
    },
    // ---- 本地过滤 / 排序 ----
    /** 本地检索 haystack：名称/策略/状态/来源/区间（服务端 q 只查
     * name/strategy_name——本地层更宽，是叠加不是重复） */
    matchesLocal(item, needle) {
      const hay = [
        item && item.name,
        item && item.strategy_name,
        item && item.status,
        this.sourceLabel(item && item.source),
        this.periodText(item)
      ].map((v) => String(v == null ? '' : v).toLowerCase()).join(' ');
      return hay.includes(needle);
    },
    sortValueOf(item) {
      if (this.sortKey === 'created_at') return String((item && item.created_at) || '');
      if (this.sortKey === 'ret') return this.returnOf(item);
      if (this.sortKey === 'sharpe') return this.sharpeOf(item);
      return null;
    },
    compareForSort(a, b) {
      const va = this.sortValueOf(a);
      const vb = this.sortValueOf(b);
      const dir = this.sortDir === 'asc' ? 1 : -1;
      // 缺值（数值列 null）恒沉底，不随方向翻转
      if (va == null && vb == null) return 0;
      if (va == null) return 1;
      if (vb == null) return -1;
      if (typeof va === 'number' && typeof vb === 'number') return (va - vb) * dir;
      return String(va).localeCompare(String(vb)) * dir;
    },
    toggleSort(key) {
      if (!SORT_LABELS[key]) return;
      if (this.sortKey !== key) {
        this.sortKey = key;
        this.sortDir = 'desc'; // 首跳降序（时间新在上/收益高在上）
        return;
      }
      this.sortDir = this.sortDir === 'desc' ? 'asc' : 'desc';
    },
    sortMark(key) {
      if (this.sortKey !== key) return '';
      return this.sortDir === 'asc' ? ' ▲' : ' ▼';
    },
    // ---- 对比台选择（≤COMPARE_MAX 条）----
    isSelected(key) {
      return this.selectedRows.some((i) => i.report_key === key);
    },
    onToggleCompare(item, event) {
      const checked = !!(event && event.target && event.target.checked);
      if (checked) {
        if (this.isSelected(item.report_key)) return;
        if (this.selectedRows.length >= COMPARE_MAX) {
          // 拒收第 4 条：DOM 勾选态回拨（:checked 绑定值未变、Vue 不会
          // 自动 patch，须手动复位）+ 闪提示
          if (event && event.target) event.target.checked = false;
          this.flashCompareHint();
          return;
        }
        this.selectedRows = this.selectedRows.concat([item]);
        return;
      }
      this.selectedRows = this.selectedRows
        .filter((i) => i.report_key !== item.report_key);
    },
    removeCompare(key) {
      this.selectedRows = this.selectedRows
        .filter((i) => i.report_key !== key);
    },
    clearCompare() {
      this.selectedRows = [];
      this.compareHint = '';
      if (this.compareHintTimer) {
        clearTimeout(this.compareHintTimer);
        this.compareHintTimer = null;
      }
    },
    flashCompareHint() {
      this.compareHint = `最多同时对比 ${COMPARE_MAX} 条——请先取消一条再添加`;
      if (this.compareHintTimer) clearTimeout(this.compareHintTimer);
      this.compareHintTimer = setTimeout(() => {
        this.compareHint = '';
      }, COMPARE_HINT_MS);
    },
    // ---- 行点击进详情（延续既有「打开完整报告」跳转语义；
    // 复选框格与操作格已 @click.stop，不会误触）----
    openReport(item) {
      if (!item || !item.source || item.id == null) return;
      this.$router
        .push(`/reports/${item.source}/${item.id}`)
        .catch(() => { /* 导航重复忽略 */ });
    },
    // ---- 密度切换（纯 UI：class 切行高/padding + localStorage 持久化）----
    setDensity(mode) {
      const next = mode === 'compact' ? 'compact' : 'comfort';
      if (this.density === next) return;
      this.density = next;
      try {
        window.localStorage.setItem(DENSITY_KEY, next);
      } catch (e) { /* 隐私模式写入失败忽略：本次会话内仍生效 */ }
    },
    loadDensity() {
      try {
        const saved = window.localStorage.getItem(DENSITY_KEY);
        if (saved === 'compact' || saved === 'comfort') this.density = saved;
      } catch (e) { /* 读取失败回退 comfort */ }
    },
    // ---- 展示 ----
    sourceLabel(source) {
      return { batch: '批量', job: '工作台', paper: '模拟盘' }[source] || source;
    },
    statusLabel(item) {
      const s = String((item && item.status) || '');
      const map = {
        success: '成功', no_trade: '零成交', failed: '失败', running: '执行中',
        FINISHED: '完成', FAILED: '失败', RUNNING: '运行中',
        paused: '已暂停'
      };
      return map[s] || s || '—';
    },
    statusClass(item) {
      const s = String((item && item.status) || '');
      if (s === 'success' || s === 'FINISHED') return 'success';
      if (s === 'no_trade') return 'no_trade';
      if (s === 'running' || s === 'RUNNING') return 'running';
      if (s === 'paused') return 'pending';
      if (s === 'failed' || s === 'FAILED') return 'failed';
      return 'pending';
    },
    // 收益胶囊：batch/job = total_return（分数）；paper = 最新 equity 行
    // return_pct（百分点）——单位分派统一走 returnToPctPoints（审查 B1：
    // paper 入库已 ×100，此处不得再乘）。返回值已是百分点数值。
    returnOf(item) {
      const m = (item && item.metrics) || {};
      const v = item && item.source === 'paper' ? m.return_pct : m.total_return;
      return returnToPctPoints(v, item && item.source);
    },
    sharpeOf(item) {
      const v = (item && item.metrics && item.metrics.sharpe);
      return v == null ? null : Number(v);
    },
    periodText(item) {
      const p = (item && item.period) || [];
      const start = p[0] || '—';
      const end = p[1] || '—';
      return `${start} — ${end}`;
    },
    // 入参为 returnToPctPoints 分派后的百分点数值（不再 ×100）
    fmtPct(pct) {
      if (pct == null || !Number.isFinite(pct)) return '—';
      return `${pct >= 0 ? '+' : ''}${pct.toFixed(2)}%`;
    },
    fmtNum(v) {
      if (v == null || !Number.isFinite(v)) return '—';
      return Number(v).toFixed(2);
    },
    retClass(v) {
      if (v == null || !Number.isFinite(v)) return '';
      return v >= 0 ? 'ret-pos' : 'ret-neg';
    },
    shortTime(iso) {
      if (!iso) return '—';
      return String(iso).replace('T', ' ').slice(0, 16);
    }
  }
};
</script>

<style scoped>
/* 列表语法 = 正典 StrategiesIndex.vue Z1-Z5 谱系；W1-2 重写：检索条升格
   Scholar 式主视觉、表头点击排序、对比台勾选列、密度二态、行点击进详情
   （data-row 纪律延续既有「打开完整报告」跳转语义） */
.library-page {
  /* 对比台展开时的底部滚动占位高（抽屉实高随字段行数，预留略大于实测） */
  --compare-reserve: 300px;
  display: flex;
  flex-direction: column;
  gap: 0;
  flex: 1;
  min-height: 0;
  max-width: var(--page-max);
  margin: 0 auto;
}


/* Z1 档案报头：eyebrow→大字→folio 计数，编辑部件语 */
/* .sec-mast 根级六项（display/justify/align/gap/padding/border-bottom）已交还 theme/global.css 的 .page-mast 正典 */
.sec-eyebrow {
  margin: 0; font-family: var(--font-mono); font-size: 10px; letter-spacing: 0.18em;
  text-transform: uppercase; color: var(--ink-3);
}
.sec-title { margin: 2px 0 0; font-size: var(--fs-title); font-weight: 700; color: var(--ink); }
.sec-count { margin: 4px 0 0; font-size: var(--fs-meta); color: var(--ink-2); }
.folio { font-family: var(--font-mono); font-size: 18px; font-weight: 700; color: var(--gold); }
.sec-actions { display: flex; flex-direction: column; align-items: flex-end; gap: var(--sp-2); }
.tool-row { display: flex; gap: var(--sp-1); align-items: center; }

/* 密度二态切换：分段小控件（纯 UI，键 meridian.reports.density） */
.density-toggle {
  display: inline-flex;
  border: 1px solid var(--hairline);
  border-radius: var(--radius-ctl);
  overflow: hidden;
}
.density-toggle button {
  border: none; background: transparent; cursor: pointer;
  padding: 4px 10px; font-size: 11px; color: var(--ink-3);
  transition: background-color 0.15s ease, color 0.15s ease;
}
.density-toggle button:hover { color: var(--ink); background: var(--surface-2); }
.density-toggle button.active {
  background: var(--accent-soft); color: var(--accent); font-weight: 600;
}

.page-body {
  padding: 0;
  display: flex;
  flex-direction: column;
  flex: 1;
  min-height: 0;
}

/* 检索主视觉：大号 Scholar 式输入框（16px 字/大内距），focus 提 surface
   收 accent 边；本地过滤即输即滤，服务端检索仍走 300ms 防抖 */
.search-hero { padding: var(--sp-3) var(--sp-3) 0; }
.search-input {
  width: 100%;
  padding: 12px 14px;
  font-size: 16px;
  line-height: 1.4;
  color: var(--ink);
  background: var(--surface-2);
  border: 1px solid var(--hairline);
  border-radius: var(--radius-ctl);
  transition: background-color 0.15s ease, border-color 0.15s ease;
}
.search-input::placeholder { color: var(--ink-3); }
.search-input:hover { border-color: var(--ink-3); }
.search-input:focus:not(:focus-visible) {
  outline: none;
  background: var(--surface);
  border-color: var(--accent);
}

/* meta 行：命中计数 + 本地过滤/排序状态注记 */
.search-meta {
  display: flex; align-items: baseline; gap: var(--sp-2);
  padding: var(--sp-2) var(--sp-3) 0;
}
.filter-note { font-family: var(--font-mono); font-size: 11px; color: var(--ink-3); }

/* Z4 排印列表：colgroup 定宽 + thead mono 大写 + td hairline */
.table-scroll { margin: var(--sp-2) var(--sp-3) 0; border: 1px solid var(--rule); background: var(--surface); }

.table { width: 100%; border-collapse: collapse; table-layout: fixed; }
.col-check { width: 4%; } .col-source { width: 7%; } .col-name { width: 20%; }
.col-strategy { width: 12%; } .col-status { width: 8%; } .col-period { width: 12%; }
.col-ret { width: 8%; } .col-sharpe { width: 7%; } .col-date { width: 12%; }
.col-ops { width: 10%; }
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

/* 密度 compact：行高/padding 收紧（class 切换，纯展示层） */
.density-compact .table thead th { padding: 3px 10px; }
.density-compact .table tbody td { padding: 3px 10px; font-size: 12px; }

/* 表头点击排序：可排列入 hover 提 accent，激活列加粗提 ink，▲▼ 随文 */
.sortable { cursor: pointer; user-select: none; }
.sortable:hover { color: var(--accent); }
.sort-active { color: var(--ink); font-weight: 700; }

/* 数字列右对齐 + tabular-nums（金融惯例，压过正典 td 左对齐） */
.num-col { text-align: right; font-variant-numeric: tabular-nums; }
.table .num-col { text-align: right; }
.th-check { white-space: nowrap; }

/* 5b 审查⑥ I-1：fixed 布局长 token 防溢出，:title 兜可读（.cell-* 三件套纪律保持） */
.cell-name { font-weight: 600; }
.cell-name, .cell-strategy, .cell-date { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.cell-date { color: var(--ink-2); }

/* 对比勾选列（正典 row-select-cell/row-checkbox 语法） */
.row-select-cell { text-align: center; }
.row-checkbox {
  width: 16px; height: 16px; cursor: pointer;
  accent-color: var(--accent);
  transition: transform 0.15s ease;
}
.row-checkbox:hover { transform: scale(1.1); }
.row-checkbox:checked { transform: scale(1.05); }

/* 行点击进详情（正典 data-row 语法：hover 提灰 + 左缘 rule，选中提 accent） */
.data-row { cursor: pointer; }
.data-row td { box-shadow: inset 3px 0 0 transparent; transition: background-color 0.15s; }
.data-row:hover td { background: var(--surface-2); box-shadow: inset 3px 0 0 var(--rule); }
.data-row.is-selected td { background: var(--accent-soft); box-shadow: inset 3px 0 0 var(--accent); }

/* 来源徽章去彩色：batch/job/paper 统一中性灰阶（语义靠文案自明） */
.source-chip {
  display: inline-block;
  padding: 1px 8px;
  border-radius: var(--radius-ctl);
  font-size: 11px;
  background: var(--surface-2);
  color: var(--ink-2);
  border: 1px solid var(--hairline);
}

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

/* 收益列走全站涨跌语法 v2（红涨绿跌）：正 = 粗体 up 红，负 = 常规 down 绿 */
.ret-pos { color: var(--up); font-weight: 700; }
.ret-neg { color: var(--down); font-weight: 400; }

/* 行操作文字链接：常态 ink 600、hover accent（router-link <a> 补一条去 UA 下划线） */
.row-actions { white-space: nowrap; }
.row-action {
  border: none; background: none; padding: 2px 4px; cursor: pointer;
  font: inherit; font-weight: 600; color: var(--ink);
  border-bottom: 1px solid var(--hairline);
}
.row-action:hover:not(:disabled) { color: var(--accent); border-bottom-color: var(--accent); }
a.row-action { text-decoration: none; }

.empty-cell {
  text-align: center;
  color: var(--ink-3);
  padding: 16px 10px;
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

/* Z5 页码排印：文字钮 + folio 期数 */
.pager { display: flex; justify-content: center; align-items: baseline; gap: var(--sp-4); padding: var(--sp-3); }
.pager-meta { font-family: var(--font-mono); font-size: 12px; color: var(--ink-2); }
.pager-split { margin: 0 6px; color: var(--ink-3); }
.pager .btn { border: none; background: none; color: var(--ink); font-weight: 600; padding: 2px 6px; }
.pager .btn:hover:not(:disabled) { color: var(--accent); background: none; }
.pager .btn:disabled { opacity: 0.45; }

/* 对比台展开占位：固定底部面板悬在内容上，垫一段滚动空间保末行可达 */
.drawer-spacer {
  flex: 0 0 var(--compare-reserve);
  height: var(--compare-reserve);
}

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

.btn-secondary {
  background: var(--surface);
}

/* 次操作降档：透明底+hairline，hover 走 accent 语法（与 .btn-secondary 基语法一致，仅默认更静） */
.btn-quiet { background: transparent; border-color: var(--hairline); }
.btn-quiet:hover:not(:disabled) { border-color: var(--accent); color: var(--accent); }

@media (max-width: 900px) {
  .search-hero, .search-meta { padding-left: var(--sp-2); padding-right: var(--sp-2); }
  .table-scroll { margin-left: var(--sp-2); margin-right: var(--sp-2); }
}
</style>