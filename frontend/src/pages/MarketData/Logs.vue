<template>
  <div class="logs-page">
    <!-- 报头：正典 doc 语法（eyebrow → 大字 → mono 规格行，2px rule 收边） -->
    <header class="page-mast doc-mast">
      <div class="doc-id">
        <p class="sec-eyebrow">Market Data · 数据管理</p>
        <h2 class="doc-title">运行日志</h2>
        <p class="doc-submeta mono">
          <span class="spec-seg"><i>源</i>/api/market-data/logs</span>
          <span class="spec-seg"><i>每页</i>{{ pageSize }} 条</span>
          <span class="spec-seg"><i>状态</i>{{ logsLoading ? '刷新中' : '空闲' }}</span>
        </p>
      </div>
      <!-- 操作带：关键字 + 刷新/清空 + 分页条（mono 页码 + 总条数常驻） -->
      <div class="sec-actions">
        <div class="action-band">
          <input
            v-model="keyword"
            type="search"
            class="kw-input mono"
            placeholder="消息关键字…"
            aria-label="消息关键字高亮"
          />
          <button @click="loadLogs" class="btn btn-quiet" :disabled="logsLoading">
            {{ logsLoading ? '刷新中...' : '刷新' }}
          </button>
          <button @click="showClearConfirm = true" class="btn btn-danger" :disabled="logsLoading || logs.length === 0">
            清空
          </button>
        </div>
        <div class="pager mono">
          <button @click="prevPage" :disabled="currentPage === 1" class="pager-btn">‹ 上一页</button>
          <span class="pager-meta">第 {{ pageLabel }}<span class="pager-split">·</span>共 <b class="folio">{{ total }}</b> 条</span>
          <button @click="nextPage" :disabled="currentPage >= totalPages" class="pager-btn">下一页 ›</button>
        </div>
      </div>
    </header>

    <div class="page-body">
      <!-- 级别 chips 汇总带：当前页本地过滤 + 各自计数；右侧 task_status 汇总 -->
      <div class="chip-band">
        <div class="chip-group" role="group" aria-label="级别过滤">
          <button
            class="chip"
            :class="{ 'chip-on': activeLevels.length === 0 }"
            :aria-pressed="activeLevels.length === 0"
            @click="activeLevels = []"
          >全部<i class="chip-n">{{ logs.length }}</i></button>
          <button
            v-for="lv in levelOrder"
            :key="lv"
            class="chip"
            :class="['chip-' + lv.toLowerCase(), { 'chip-on': activeLevels.includes(lv) }]"
            :aria-pressed="activeLevels.includes(lv)"
            title="当前页计数"
            @click="toggleLevel(lv)"
          >{{ lv }}<i class="chip-n">{{ levelCounts[lv] }}</i></button>
        </div>
        <div class="task-status-summary mono" title="任务状态计数（当前页）">
          <span class="tss tss-success" :class="{ 'is-zero': taskStatusCounts.success === 0 }">成功 {{ taskStatusCounts.success }}</span>
          <span class="tss tss-failed" :class="{ 'is-zero': taskStatusCounts.failed === 0 }">失败 {{ taskStatusCounts.failed }}</span>
          <span class="tss tss-running" :class="{ 'is-zero': taskStatusCounts.running === 0 }">运行 {{ taskStatusCounts.running }}</span>
        </div>
      </div>

      <div v-if="logsLoading" class="loading-state">加载中...</div>
      <div v-else-if="logs.length === 0" class="empty-state">暂无日志</div>
      <template v-else>
        <div v-if="filteredLogs.length === 0" class="filter-empty">
          无匹配级别的日志——本页共 {{ logs.length }} 条
        </div>
        <div v-else class="table-scroll">
          <table class="table">
            <colgroup>
              <col class="col-time">
              <col class="col-level">
              <col class="col-task">
              <col class="col-source">
              <col class="col-msg">
            </colgroup>
            <thead>
              <tr>
                <th scope="col">时间</th>
                <th scope="col">级别</th>
                <th scope="col">任务类型</th>
                <th scope="col">来源</th>
                <th scope="col">消息</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="log in filteredLogs" :key="log.log_id">
                <td class="mono cell-time" :title="formatDate(log.timestamp)">{{ relativeTime(log.timestamp) }}</td>
                <td :title="log.level">
                  <span :class="'level-tag level-' + log.level.toLowerCase()">
                    {{ log.level }}
                  </span>
                </td>
                <td class="cell-task mono" :title="formatTaskType(log.task_type) + ' · ' + log.task_status">
                  {{ formatTaskType(log.task_type) }}
                  <span :class="'st-' + log.task_status">{{ formatTaskStatus(log.task_status) }}</span>
                </td>
                <td :title="formatSource(log.source)">{{ formatSource(log.source) }}</td>
                <td class="log-message" :title="log.message">
                  <!-- 关键字高亮：分段渲染 mark（禁 v-html，防 XSS 面） -->
                  <template v-if="keyword.trim()">
                    <span v-for="(seg, si) in messageSegments(log.message)" :key="si">
                      <mark v-if="seg.hit" class="kw-mark">{{ seg.text }}</mark>
                      <template v-else>{{ seg.text }}</template>
                    </span>
                  </template>
                  <template v-else>{{ log.message }}</template>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </template>
    </div>

    <!-- 清空确认弹框（行为等价：原确认/清空流程与按钮签名不动） -->
    <div v-if="showClearConfirm" class="dialog-overlay" @click.self="showClearConfirm = false">
      <div class="dialog">
        <div class="dialog-header">
          <h4>确认清空</h4>
        </div>
        <div class="dialog-body">
          <p>确定要清空所有运行日志吗？此操作不可恢复。</p>
        </div>
        <div class="dialog-footer">
          <button @click="showClearConfirm = false" class="btn btn-secondary">取消</button>
          <button @click="clearLogs" class="btn btn-danger" :disabled="clearing">
            {{ clearing ? '清空中...' : '确认清空' }}
          </button>
        </div>
      </div>
    </div>
  </div>
</template>

<script>
import axiosInstance from '@/utils/axios';

export default {
  name: 'MarketDataLogs',
  data() {
    return {
      logs: [],
      logsLoading: false,
      currentPage: 1,
      pageSize: 10,
      total: 0,
      showClearConfirm: false,
      clearing: false,
      // —— W2-B 新增（纯 UI）：级别过滤态 + 关键字高亮 ——
      activeLevels: [],
      levelOrder: ['INFO', 'WARNING', 'ERROR'],
      keyword: ''
    };
  },
  computed: {
    totalPages() {
      return Math.ceil(this.total / this.pageSize);
    },
    // —— W2-B 新增（纯 UI）：级别计数（当前页；不动原 fetch 参数） ——
    levelCounts() {
      const counts = { INFO: 0, WARNING: 0, ERROR: 0 };
      this.logs.forEach((log) => {
        if (Object.prototype.hasOwnProperty.call(counts, log.level)) counts[log.level] += 1;
      });
      return counts;
    },
    // —— W2-B 新增（纯 UI）：task_status 汇总（当前页） ——
    taskStatusCounts() {
      const counts = { success: 0, failed: 0, running: 0 };
      this.logs.forEach((log) => {
        if (Object.prototype.hasOwnProperty.call(counts, log.task_status)) counts[log.task_status] += 1;
      });
      return counts;
    },
    // —— W2-B 新增（纯 UI）：级别过滤只作用当前页 ——
    filteredLogs() {
      if (this.activeLevels.length === 0) return this.logs;
      return this.logs.filter((log) => this.activeLevels.includes(log.level));
    },
    // —— W2-B 新增（纯 UI）：mono 页码（补零对齐） ——
    pageLabel() {
      const width = Math.max(String(this.totalPages).length, 2);
      return `${String(this.currentPage).padStart(width, '0')} / ${String(this.totalPages).padStart(width, '0')}`;
    }
  },
  mounted() {
    this.loadLogs();
  },
  methods: {
    async loadLogs() {
      this.logsLoading = true;

      try {
        const offset = (this.currentPage - 1) * this.pageSize;
        const response = await axiosInstance.get('/api/market-data/logs', {
          params: { limit: this.pageSize, offset }
        });
        const data = response.data;
        this.logs = data.logs;
        this.total = data.total;
      } catch (err) {
        console.error('Failed to load logs:', err);
      } finally {
        this.logsLoading = false;
      }
    },
    async clearLogs() {
      this.clearing = true;
      try {
        await axiosInstance.delete('/api/market-data/logs');
        this.showClearConfirm = false;
        this.currentPage = 1;
        this.logs = [];
        this.total = 0;
      } catch (err) {
        if (err.response) {
          const data = err.response.data || {};
          alert(data.error || '清空失败');
        } else {
          alert('网络错误，请重试');
        }
      } finally {
        this.clearing = false;
      }
    },
    goToPage(page) {
      if (page >= 1 && page <= this.totalPages) {
        this.currentPage = page;
        this.loadLogs();
      }
    },
    prevPage() {
      this.goToPage(this.currentPage - 1);
    },
    nextPage() {
      this.goToPage(this.currentPage + 1);
    },
    formatDate(dateStr) {
      if (!dateStr) return '-';
      return new Date(dateStr).toLocaleString('zh-CN', { timeZone: 'Asia/Shanghai' });
    },
    formatTaskType(taskType) {
      const types = {
        full: '全量下载',
        incremental: '增量更新',
        analyze: '数据分析'
      };
      return types[taskType] || taskType || '-';
    },
    formatSource(source) {
      const sources = {
        manual: '手动',
        auto: '自动',
        cron: '定时'
      };
      return sources[source] || source || '-';
    },
    // —— W2-B 新增（纯 UI）：级别 chip 切换（多选，再击取消） ——
    toggleLevel(level) {
      if (this.activeLevels.includes(level)) {
        this.activeLevels = this.activeLevels.filter((lv) => lv !== level);
      } else {
        this.activeLevels = [...this.activeLevels, level];
      }
    },
    // —— W2-B 新增（纯 UI）：相对龄期（绝对值由 :title 承担） ——
    relativeTime(dateStr) {
      if (!dateStr) return '-';
      const ts = new Date(dateStr).getTime();
      if (Number.isNaN(ts)) return '-';
      const diff = Date.now() - ts;
      if (diff < 0) return '刚刚';
      if (diff < 60000) return `${Math.max(1, Math.floor(diff / 1000))} 秒前`;
      if (diff < 3600000) return `${Math.floor(diff / 60000)} 分钟前`;
      if (diff < 86400000) return `${Math.floor(diff / 3600000)} 小时前`;
      return `${Math.floor(diff / 86400000)} 天前`;
    },
    // —— W2-B 新增（纯 UI）：task_status 词（着色语法同全站） ——
    formatTaskStatus(status) {
      const labels = { success: '成功', failed: '失败', running: '运行中' };
      return labels[status] || status || '-';
    },
    // —— W2-B 新增（纯 UI）：message 按命中切段（mark 分段渲染，禁 v-html） ——
    messageSegments(message) {
      const text = message || '';
      const needle = (this.keyword || '').trim();
      if (!needle) return [{ text, hit: false }];
      const lower = text.toLowerCase();
      const target = needle.toLowerCase();
      const segments = [];
      let cursor = 0;
      for (;;) {
        const idx = lower.indexOf(target, cursor);
        if (idx === -1) {
          segments.push({ text: text.slice(cursor), hit: false });
          break;
        }
        if (idx > cursor) segments.push({ text: text.slice(cursor, idx), hit: false });
        segments.push({ text: text.slice(idx, idx + target.length), hit: true });
        cursor = idx + target.length;
      }
      return segments;
    }
  }
};
</script>

<style scoped>
.logs-page {
  display: flex; flex-direction: column;
  max-width: var(--page-max);
  margin: 0 auto;
}

/* 报头：正典 doc 语法转录（StrategyBatchDetail 同谱） */
/* .doc-mast 根级六项（display/justify/align/gap/padding/border-bottom）已交还 theme/global.css 的 .page-mast 正典 */
.sec-eyebrow {
  margin: 0; font-family: var(--font-mono); font-size: var(--fs-meta); letter-spacing: 0.18em;
  text-transform: uppercase; color: var(--ink-3);
}
.doc-title { margin: 2px 0 0; font-size: var(--fs-title); font-weight: 700; color: var(--ink); }
.doc-submeta {
  margin: 6px 0 0; display: flex; flex-wrap: wrap;
  font-size: var(--fs-body); color: var(--ink-2);
  font-variant-numeric: tabular-nums;
}
.spec-seg {
  max-width: 380px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
  padding-right: 12px;
}
.spec-seg + .spec-seg::before { content: '· '; color: var(--ink-3); }
.spec-seg i { font-style: normal; margin-right: 4px; color: var(--ink-3); }

.sec-actions { display: flex; flex-direction: column; align-items: flex-end; gap: var(--sp-2); }

/* 操作带：关键字输入 + 刷新/清空 */
.action-band { display: flex; align-items: center; gap: var(--sp-2); }
.kw-input {
  border: 1px solid var(--hairline); border-radius: var(--radius-ctl);
  background: var(--surface); color: var(--ink);
  padding: 6px 8px; font-size: var(--fs-body); width: 180px;
}
.kw-input::placeholder { color: var(--ink-3); }
.kw-input:focus:not(:focus-visible) { outline: none; border-color: var(--accent); }

/* 分页条（重立）：mono 页码 + 总条数常驻 */
.pager {
  display: flex; align-items: baseline; gap: var(--sp-3);
  font-family: var(--font-mono); font-size: var(--fs-body); color: var(--ink-2);
  font-variant-numeric: tabular-nums;
}
.pager-meta { white-space: nowrap; }
.pager-split { margin: 0 6px; color: var(--ink-3); }
.folio { color: var(--gold); font-weight: 700; }
.pager-btn {
  border: none; background: none; color: var(--ink); font-weight: 600;
  padding: 2px 6px; cursor: pointer; font-size: var(--fs-body);
}
.pager-btn:hover:not(:disabled) { color: var(--accent); }
.pager-btn:disabled { opacity: 0.45; cursor: not-allowed; }

.page-body { padding: 14px 16px; display: flex; flex-direction: column; gap: 14px; }

/* 级别 chips 汇总带：mono 文字钮 + 2px 下划活跃（非方卡族——数字不封岛） */
.chip-band {
  display: flex; justify-content: space-between; align-items: baseline;
  gap: var(--sp-3); flex-wrap: wrap;
  border-bottom: 1px solid var(--hairline); padding-bottom: 10px;
}
.chip-group { display: flex; gap: var(--sp-1); flex-wrap: wrap; }
.chip {
  border: none; background: none; cursor: pointer;
  font-family: var(--font-mono); font-size: var(--fs-meta); letter-spacing: 0.08em;
  color: var(--ink-3); padding: 4px 8px;
  border-bottom: var(--rule-w) solid transparent;
}
.chip:hover { color: var(--ink); }
.chip-on { color: var(--ink); font-weight: 700; border-bottom-color: var(--rule); }
.chip-warning.chip-on { color: var(--warn); border-bottom-color: var(--warn); }
.chip-error.chip-on { color: var(--danger); border-bottom-color: var(--danger); }
.chip-n { font-style: normal; margin-left: 6px; color: var(--ink-3); font-variant-numeric: tabular-nums; }
.chip-on .chip-n { color: inherit; }

/* task_status 汇总：状态语法 v2（success=ink-2 400 / failed=danger 700+✕ / running=accent 700）；0 值不着色 */
.task-status-summary {
  display: flex; gap: 12px;
  font-size: var(--fs-meta); letter-spacing: 0.06em;
  font-variant-numeric: tabular-nums;
}
.tss-success { color: var(--ink-2); font-weight: 400; }
.tss-failed { color: var(--danger); font-weight: 700; }
.tss-failed::before { content: '✕ '; }
.tss-running { color: var(--accent); font-weight: 700; }
.tss.is-zero { color: var(--ink-3); font-weight: 400; }
.tss-failed.is-zero::before { content: none; }

.loading-state,
.empty-state {
  padding: 20px; text-align: center; color: var(--ink-2); font-size: var(--fs-body);
}
.filter-empty {
  padding: 14px; text-align: center; color: var(--ink-3); font-size: var(--fs-body);
  border: 1px dashed var(--hairline); border-radius: var(--radius-ctl);
}

/* Z4 排印列表（转录；横向滚动与 800px 最小宽保留——日志消息列宽依赖） */
.table-scroll {
  overflow-x: auto;
  border: 1px solid var(--hairline);
  background: var(--surface);
}

.table { width: 100%; border-collapse: collapse; table-layout: fixed; min-width: 800px; }
.col-time { width: 18%; } .col-level { width: 8%; } .col-task { width: 14%; }
.col-source { width: 8%; } .col-msg { width: 52%; }
.table thead th {
  padding: 8px 10px; text-align: left; vertical-align: middle;
  font-family: var(--font-mono); font-size: var(--fs-meta); font-weight: 400;
  letter-spacing: 0.14em; text-transform: uppercase;
  color: var(--ink-3); border-bottom: 1px solid var(--rule);
}
/* 排印纪律：正文行单行截断，超长消息靠 :title 兜底 */
.table tbody td {
  padding: 10px; vertical-align: middle;
  font-size: var(--fs-body); color: var(--ink); border-bottom: 1px solid var(--hairline);
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}
.table tbody tr:hover td { background: var(--surface-2); }
.cell-time { color: var(--ink-2); font-variant-numeric: tabular-nums; }
.cell-task { font-variant-numeric: tabular-nums; }

.mono {
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
}

/* 任务格状态词：着色语法同全站（色不独载，:title 带全量） */
.st-success { color: var(--ink-2); font-weight: 400; }
.st-failed { color: var(--danger); font-weight: 700; }
.st-failed::before { content: '✕ '; }
.st-running { color: var(--accent); font-weight: 700; }

/* 日志级别徽章：删底删框留字，严重度走状态语法 v2 */
.level-tag {
  display: inline-block;
  padding: 2px 6px;
  font-size: var(--fs-meta);
  font-weight: 600;
  letter-spacing: 0.04em;
}
.level-info { color: var(--ink-3); }
.level-warning { color: var(--warn); }
.level-error { color: var(--danger); font-weight: 700; }
.level-error::before { content: '✕ '; }

/* 关键字命中段：accent-soft 底 + ink 字（对比度过线），非 v-html */
.kw-mark {
  background: var(--accent-soft);
  color: var(--ink);
  border-radius: var(--radius-ctl);
  padding: 0 2px;
}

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
.btn:hover:not(:disabled) { border-color: var(--ink-3); background: var(--surface-2); }
.btn:active:not(:disabled) { background: var(--surface-2); }
.btn:disabled { opacity: 0.5; cursor: not-allowed; }
.btn-secondary { background: var(--surface); }
.btn-quiet { background: transparent; border-color: var(--hairline); }
.btn-quiet:hover:not(:disabled) { border-color: var(--accent); color: var(--accent); }
.btn-danger { background: var(--danger); color: var(--on-accent); border-color: var(--danger); }
.btn-danger:hover:not(:disabled) { background: var(--danger-hover); border-color: var(--danger-hover); }

/* 确认弹框（结构不动，字号令牌化） */
.dialog-overlay {
  position: fixed;
  inset: 0;
  background: var(--overlay);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 1000;
}
.dialog {
  background: var(--surface);
  border: 1px solid var(--hairline);
  border-radius: var(--radius-ctl);
  width: 360px;
}
.dialog-header {
  padding: 14px 16px;
  border-bottom: 1px solid var(--hairline);
  background: var(--surface-2);
}
.dialog-header h4 {
  margin: 0;
  font-size: var(--fs-lead);
  font-weight: 600;
  color: var(--ink);
}
.dialog-body { padding: 16px; }
.dialog-body p {
  margin: 0;
  font-size: var(--fs-body);
  color: var(--ink);
  line-height: 1.5;
}
.dialog-footer {
  padding: 12px 16px;
  border-top: 1px solid var(--hairline);
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}
</style>
