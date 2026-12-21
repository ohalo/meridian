<template>
  <div class="vnpy-container">
    <div class="page-container">
      <header class="page-mast doc-mast">
        <div class="sec-id">
          <p class="sec-eyebrow">Market Data · 数据管理</p>
          <h2 class="doc-title">期货数据管理</h2>
          <p class="doc-submeta mono">
            <span class="spec-seg" :title="`统计更新于 ${formatDate(stats.updated_at)}`">
              <i>统计更新</i>{{ formatDate(stats.updated_at) }}
            </span>
            <span class="spec-seg" title="futures.h5 → MariaDB meridian.dbbardata">
              <i>管道</i>{{ pipelineLabel }}
            </span>
          </p>
        </div>
        <div class="sec-actions">
          <div class="tool-row">
            <button
              v-if="currentTaskId"
              @click="cancelTask"
              class="btn btn-secondary btn-quiet"
            >
              取消任务
            </button>
            <button
              @click="refreshStats"
              class="btn btn-secondary btn-quiet"
              :disabled="busy"
            >
              {{ refreshing ? '刷新中...' : '刷新统计' }}
            </button>
          </div>
          <button
            @click="showConfirm = true"
            class="btn btn-primary"
            :disabled="busy"
          >
            {{ importing ? '导入中...' : '期货数据导入' }}
          </button>
        </div>
      </header>

      <div class="page-body">
        <div v-if="loading" class="state-block">
          <p class="state-note mono">正在加载统计…</p>
        </div>

        <div v-else-if="error" class="state-block">
          <div class="inline-error">{{ error }}</div>
          <button @click="loadStats" class="btn btn-secondary">重试</button>
        </div>

        <!-- 空态即首屏（实测 stats 全 0）：编辑式空态，一句结论 + 编号步骤，不许塌 -->
        <section v-else-if="stats.total_rows === 0" class="section empty-section">
          <div class="section-header">
            <h3>管道状态</h3>
            <span class="meta">未导入 · 统计更新 {{ formatDate(stats.updated_at) }}</span>
          </div>
          <!-- 空态不另起 kicker：上方 section-header 的 meta 已写「未导入」、下句结论已写
               「尚未导入」，第三处同义小标只是把同一件事说三遍（与 W6 eyebrow 去重同判例） -->
          <div class="empty-body">
            <p class="empty-lead">
              期货库（meridian.dbbardata）尚未导入，合约、交易所与行数统计均为空。
            </p>
            <ol class="empty-steps mono">
              <li><i>01</i>点击右上角「期货数据导入」触发导入任务</li>
              <li><i>02</i>等待任务完成，过程日志会出现在页面底部控制台</li>
              <li><i>03</i>完成后本页自动展示合约总数与交易所分布</li>
            </ol>
          </div>
        </section>

        <template v-else>
          <!-- 头条带：总行数 + 覆盖区间（两处大字封顶）；合约/交易所走 hairline 行 -->
          <section class="headline-band">
            <div class="headline-lead">
              <p class="sec-eyebrow">总行数</p>
              <p class="headline-num gold">{{ formatNumber(stats.total_rows) }}</p>
            </div>
            <div class="headline-lead">
              <p class="sec-eyebrow">覆盖区间</p>
              <p class="headline-num" :title="`${stats.min_date} ~ ${stats.max_date}`">
                {{ formatDateRange(stats.min_date, stats.max_date) }}
              </p>
            </div>
            <div class="headline-side">
              <div class="kv-row">
                <span class="kv-label mono">合约数</span>
                <span class="kv-value mono">{{ formatNumber(stats.contract_count) }}</span>
              </div>
              <div class="kv-row">
                <span class="kv-label mono">交易所数</span>
                <span class="kv-value mono">{{ formatNumber(stats.exchange_count) }}</span>
              </div>
            </div>
          </section>

          <!-- 交易所分布表（表头本地排序）+ 数据量分布 canvas（readChartTokens/seriesCycle/onThemeFlip 联动保留） -->
          <section class="section">
            <div class="section-header">
              <h3>交易所分布</h3>
              <span class="meta">
                {{ stats.exchange_count }} 家交易所 · 合计 {{ formatNumber(rowsTotal) }} 行 · 点按表头排序
              </span>
            </div>
            <div class="section-body split-body">
              <div class="table-side">
                <table class="data-table">
                  <thead>
                    <tr>
                      <th scope="col" class="th-center th-rank">#</th>
                      <!-- 排序表头正典（ReportLibrary/Overview 同源）：th 承 scope+aria-sort，
                           真 button 承点击——键盘可达，th 不再挂 @click 免双触发 -->
                      <th scope="col" class="sortable" :aria-sort="exchangeAriaSort('exchange')">
                        <button type="button" class="th-sort" @click="setExchangeSort('exchange')">交易所<span v-if="exchangeSortKey === 'exchange'" class="sort-mark">{{ exchangeSortDir === 'asc' ? '↑' : '↓' }}</span></button>
                      </th>
                      <th scope="col" class="sortable num-col" :aria-sort="exchangeAriaSort('contracts')">
                        <button type="button" class="th-sort" @click="setExchangeSort('contracts')">合约数<span v-if="exchangeSortKey === 'contracts'" class="sort-mark">{{ exchangeSortDir === 'asc' ? '↑' : '↓' }}</span></button>
                      </th>
                      <th scope="col" class="sortable num-col" :aria-sort="exchangeAriaSort('rows')">
                        <button type="button" class="th-sort" @click="setExchangeSort('rows')">行数<span v-if="exchangeSortKey === 'rows'" class="sort-mark">{{ exchangeSortDir === 'asc' ? '↑' : '↓' }}</span></button>
                      </th>
                      <th scope="col">区间</th>
                      <th scope="col" class="num-col">占比</th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr v-for="(item, index) in sortedByExchange" :key="item.exchange">
                      <td class="row-number">{{ index + 1 }}</td>
                      <td class="ex-name" :title="item.exchange">{{ item.exchange }}</td>
                      <td class="mono num-col">{{ formatNumber(item.contracts) }}</td>
                      <td class="mono num-col">{{ formatNumber(item.rows) }}</td>
                      <td class="mono range-cell" :title="`${item.min_dt} ~ ${item.max_dt}`">
                        {{ formatDateRange(item.min_dt, item.max_dt) }}
                      </td>
                      <td class="share-cell">
                        <span class="share-wrap">
                          <span class="share-track">
                            <span class="share-fill" :style="{ width: sharePercent(item.rows) + '%' }"></span>
                          </span>
                          <span class="share-num mono" :class="{ zero: !item.rows }">{{ shareText(item.rows) }}</span>
                        </span>
                      </td>
                    </tr>
                  </tbody>
                </table>
              </div>
              <div class="chart-side">
                <p class="sec-eyebrow">Distribution · 数据量分布</p>
                <div class="chart-container">
                  <canvas ref="chartCanvas"></canvas>
                </div>
              </div>
            </div>
          </section>
        </template>

        <!-- 导入日志条：mono 控制台行（canvas 底 + surface 字，双主题自动翻面）；级别前缀着色 -->
        <section v-if="logs.length > 0" class="section">
          <div class="section-header">
            <h3>最近导入日志</h3>
            <span class="meta">{{ logs.length }} 条 · 最新在前</span>
            <button @click="logs = []" class="btn btn-secondary btn-quiet header-btn">清除</button>
          </div>
          <div class="section-body log-body">
            <div class="log-container">
              <div v-for="(row, i) in logRows" :key="i" class="log-line" :title="row.raw">
                <span v-if="row.level" class="log-level" :class="row.levelClass">{{ row.level }}</span>{{ row.text }}
              </div>
            </div>
          </div>
        </section>
      </div>
    </div>

    <ConfirmDialog
      v-if="showConfirm"
      message="将会把 futures.h5 数据导入 MariaDB 数据库（meridian.dbbardata），数据量约百万级，导入过程可能需要几分钟。确认继续？"
      @confirm="doImport"
      @cancel="showConfirm = false"
    />

    <TaskProgress
      v-if="currentTaskId"
      :task-id="currentTaskId"
      :cancelable="true"
      @task-complete="handleTaskComplete"
      @cancel="cancelTask"
    />
  </div>
</template>

<script>
import ConfirmDialog from '@/components/MarketData/ConfirmDialog.vue';
import TaskProgress from '@/components/MarketData/TaskProgress.vue';
import axiosInstance from '@/utils/axios';
import { readChartTokens, seriesCycle, onThemeFlip } from '@/theme/chartTheme';

export default {
  name: 'MarketDataVnpy',
  components: {
    ConfirmDialog,
    TaskProgress
  },
  data() {
    return {
      loading: false,
      error: null,
      stats: {
        total_rows: 0,
        contract_count: 0,
        exchange_count: 0,
        min_date: null,
        max_date: null,
        by_exchange: []
      },
      showConfirm: false,
      importing: false,
      refreshing: false,
      currentTaskId: null,
      logs: [],
      // W2-D 新增（纯 UI）：交易所分布表本地排序状态
      exchangeSortKey: 'rows',
      exchangeSortDir: 'desc'
    };
  },
  computed: {
    // W2-D 新增（纯 UI）：导入/刷新 busy 互斥
    busy() {
      return this.importing || this.refreshing;
    },
    // W2-D 新增（纯 UI）：报头管道状态语（由既有 state 派生，无新数据源）
    pipelineLabel() {
      if (this.currentTaskId || this.importing) return '导入任务运行中';
      return this.stats.total_rows > 0 ? '已导入' : '未导入';
    },
    // W2-D 新增（纯 UI）：rows 本地合计（占比条分母）
    rowsTotal() {
      return (this.stats.by_exchange || []).reduce((sum, item) => sum + (item.rows || 0), 0);
    },
    // W2-D 新增（纯 UI）：交易所分布表排序视图（不改 stats 原数组，图表仍消费原序）
    sortedByExchange() {
      const list = (this.stats.by_exchange || []).slice();
      const dir = this.exchangeSortDir === 'asc' ? 1 : -1;
      return list.sort((a, b) => {
        if (this.exchangeSortKey === 'exchange') {
          return String(a.exchange).localeCompare(String(b.exchange)) * dir;
        }
        return ((a[this.exchangeSortKey] || 0) - (b[this.exchangeSortKey] || 0)) * dir;
      });
    },
    // W2-D 新增（纯 UI）：把 pollLogs 产出的「[LEVEL] message」串解析为着色行（不改写方法体）
    logRows() {
      return (this.logs || []).map((raw) => {
        const m = /^\[([A-Z]+)]\s?([\s\S]*)$/.exec(raw);
        const level = m ? m[1] : '';
        return {
          raw,
          level,
          text: m ? m[2] : raw,
          levelClass: level === 'ERROR' ? 'log-danger' : level === 'WARNING' ? 'log-warn' : ''
        };
      });
    }
  },
  created() {
    // 主题翻面 → 重画饼图（drawPieChart 内每次现场取令牌）
    onThemeFlip(this, () => this.renderChart());
  },
  mounted() {
    this.loadStats();
    this.checkRunningTask();
  },
  watch: {
    'stats.by_exchange': {
      handler(val) {
        if (val && val.length > 0) {
          this.$nextTick(() => {
            this.renderChart();
          });
        }
      }
    }
  },
  methods: {
    async checkRunningTask() {
      try {
        const response = await axiosInstance.get('/api/market-data/vnpy/running-task');
        const task = response.data;
        if (task && task.task_id) {
          this.currentTaskId = task.task_id;
          this.importing = true;
          this.pollLogs(task.task_id);
        }
      } catch (e) {
        // ignore
      }
    },
    async cancelTask() {
      if (!this.currentTaskId) return;
      try {
        await axiosInstance.post(`/api/market-data/vnpy/cancel/${this.currentTaskId}`);
        this.currentTaskId = null;
        this.importing = false;
        if (this._logPoll) {
          clearInterval(this._logPoll);
          this._logPoll = null;
        }
      } catch (e) {
        if (e.response) {
          const data = e.response.data || {};
          alert(data.error || '取消失败');
        } else {
          alert('网络错误');
        }
      }
    },
    async loadStats() {
      this.loading = true;
      this.error = null;
      try {
        const response = await axiosInstance.get('/api/market-data/vnpy/stats');
        this.stats = response.data;
      } catch (err) {
        if (err.response) {
          const data = err.response.data || {};
          this.error = data.error || '加载统计数据失败';
        } else {
          this.error = '网络错误，请重试';
        }
      } finally {
        this.loading = false;
      }
    },
    async refreshStats() {
      this.refreshing = true;
      try {
        await axiosInstance.post('/api/market-data/vnpy/refresh-stats');
        await this.loadStats();
      } catch (err) {
        if (err.response) {
          const data = err.response.data || {};
          alert(data.error || '刷新失败');
        } else {
          alert('网络错误，请重试');
        }
      } finally {
        this.refreshing = false;
      }
    },
    async doImport() {
      this.showConfirm = false;
      this.importing = true;
      try {
        const response = await axiosInstance.post('/api/market-data/vnpy/import');
        const result = response.data;
        this.currentTaskId = result.task_id;
        this.pollLogs(result.task_id);
      } catch (err) {
        if (err.response && err.response.status === 409) {
          alert('已有任务正在运行，请等待完成');
        } else if (err.response) {
          const data = err.response.data || {};
          alert(data.error || '触发导入失败');
        } else {
          alert('网络错误，请重试');
        }
      } finally {
        this.importing = false;
      }
    },
    async pollLogs(taskId) {
      this._logPoll = setInterval(async () => {
        try {
          const response = await axiosInstance.get(
            `/api/market-data/tasks/${taskId}/logs`, { params: { limit: 200 } });
          const data = response.data;
          this.logs = (data.logs || []).map(l => `[${l.level}] ${l.message}`).reverse();
        } catch (e) {
          // ignore
        }
      }, 2000);
    },
    handleTaskComplete(task) {
      this.currentTaskId = null;
      if (this._logPoll) {
        clearInterval(this._logPoll);
        this._logPoll = null;
      }
      if (task.status === 'success') {
        this.loadStats();
      }
    },
    renderChart() {
      const canvas = this.$refs.chartCanvas;
      if (!canvas || !this.stats.by_exchange || this.stats.by_exchange.length === 0) return;

      const dpr = window.devicePixelRatio || 1;
      const displayWidth = 450;
      const displayHeight = 300;

      canvas.width = displayWidth * dpr;
      canvas.height = displayHeight * dpr;
      canvas.style.width = displayWidth + 'px';
      canvas.style.height = displayHeight + 'px';

      const ctx = canvas.getContext('2d');
      ctx.scale(dpr, dpr);

      const data = this.stats.by_exchange.map((item) => ({
        label: item.exchange,
        value: item.rows
      }));

      this.drawPieChart(ctx, data, displayWidth, displayHeight);
    },
    drawPieChart(ctx, data, width, height) {
      // 每次重绘现场取令牌（主题翻面即生效）；切片走 v2 系列五色循环（裁决 #12 + 勘误批一 I-1）
      const t = readChartTokens();
      const slices = Array.from({ length: data.length }, (_, i) => seriesCycle(t, i));
      const total = data.reduce((sum, d) => sum + d.value, 0);
      if (total === 0) return;

      const centerX = width * 0.4;
      const centerY = height / 2;
      // 半径扣除引导线标签空间（外侧标签 + 图例需横向余量）
      const radius = Math.min(centerX, centerY) - 80;

      let startAngle = -Math.PI / 2;

      // Draw slices（系列色填充 + surface 描边区分相邻切片）
      data.forEach((item, index) => {
        const sliceAngle = (item.value / total) * 2 * Math.PI;

        ctx.beginPath();
        ctx.moveTo(centerX, centerY);
        ctx.arc(centerX, centerY, radius, startAngle, startAngle + sliceAngle);
        ctx.closePath();
        ctx.fillStyle = slices[index];
        ctx.fill();
        ctx.strokeStyle = t.surface;
        ctx.lineWidth = 2;
        ctx.stroke();

        startAngle += sliceAngle;
      });

      // Percentage labels on leader lines outside slices（ink 字）
      startAngle = -Math.PI / 2;
      data.forEach((item) => {
        const sliceAngle = (item.value / total) * 2 * Math.PI;
        const midAngle = startAngle + sliceAngle / 2;
        const cosA = Math.cos(midAngle);
        const sinA = Math.sin(midAngle);
        const side = cosA >= 0 ? 1 : -1;
        const anchorX = centerX + cosA * radius;
        const anchorY = centerY + sinA * radius;
        const elbowX = centerX + cosA * (radius + 12);
        const elbowY = centerY + sinA * (radius + 12);
        const endX = elbowX + side * 8;
        const pct = ((item.value / total) * 100).toFixed(1);

        ctx.beginPath();
        ctx.moveTo(anchorX, anchorY);
        ctx.lineTo(elbowX, elbowY);
        ctx.lineTo(endX, elbowY);
        ctx.strokeStyle = t.ink3;
        ctx.lineWidth = 1;
        ctx.stroke();

        ctx.fillStyle = t.ink;
        ctx.font = 'bold 11px ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace';
        ctx.textAlign = side > 0 ? 'left' : 'right';
        ctx.textBaseline = 'middle';
        ctx.fillText(pct + '%', endX + side * 3, elbowY);

        startAngle += sliceAngle;
      });

      // Legend on right side
      const legendX = width * 0.72;
      const legendStartY = (height - data.length * 24) / 2;
      ctx.font = '12px sans-serif';
      ctx.textAlign = 'left';
      ctx.textBaseline = 'middle';
      data.forEach((item, i) => {
        const y = legendStartY + i * 24;
        ctx.fillStyle = slices[i];
        ctx.fillRect(legendX, y - 5, 12, 12);
        ctx.fillStyle = t.ink;
        const label = item.value >= 10000
          ? item.label + ' ' + (item.value / 10000).toFixed(1) + '万'
          : item.label + ' ' + item.value.toLocaleString();
        ctx.fillText(label, legendX + 18, y + 1);
      });
    },
    formatNumber(num) {
      if (!num && num !== 0) return '0';
      return Number(num).toLocaleString('zh-CN');
    },
    formatDateRange(minDate, maxDate) {
      if (!minDate || !maxDate) return '-';
      const min = minDate.substring(0, 10);
      const max = maxDate.substring(0, 10);
      return `${min} ~ ${max}`;
    },
    formatDate(dateStr) {
      if (!dateStr) return '-';
      const date = new Date(dateStr.endsWith('Z') ? dateStr : dateStr + 'Z');
      const y = date.getFullYear();
      const m = String(date.getMonth() + 1).padStart(2, '0');
      const d = String(date.getDate()).padStart(2, '0');
      const h = String(date.getHours()).padStart(2, '0');
      const mi = String(date.getMinutes()).padStart(2, '0');
      const s = String(date.getSeconds()).padStart(2, '0');
      return `${y}-${m}-${d} ${h}:${mi}:${s}`;
    },
    // W2-D 新增（纯 UI）：表头排序——同键 toggle 升降，异键重置默认方向
    setExchangeSort(key) {
      if (this.exchangeSortKey === key) {
        this.exchangeSortDir = this.exchangeSortDir === 'asc' ? 'desc' : 'asc';
      } else {
        this.exchangeSortKey = key;
        this.exchangeSortDir = key === 'exchange' ? 'asc' : 'desc';
      }
    },
    // W2-D 新增（a11y）：表头 aria-sort 三态，与 aria-sort 规范串一致
    exchangeAriaSort(key) {
      if (this.exchangeSortKey !== key) return 'none';
      return this.exchangeSortDir === 'asc' ? 'ascending' : 'descending';
    },
    // W2-D 新增（纯 UI）：占比＝rows / sum(rows)（比率族不着涨跌色）
    sharePercent(rows) {
      if (!this.rowsTotal) return 0;
      return ((rows || 0) / this.rowsTotal) * 100;
    },
    shareText(rows) {
      return this.sharePercent(rows).toFixed(1) + '%';
    }
  },
  beforeUnmount() {
    if (this._logPoll) {
      clearInterval(this._logPoll);
    }
  }
};
</script>

<style scoped>
.vnpy-container {
  display: flex;
  flex-direction: column;
  flex: 1;
  min-height: 0;
  max-width: var(--page-max);
  margin: 0 auto;
}


/* doc 语法（计划 5b 正典转录）：报头 + mono 元信息规格行 */
/* .doc-mast 根级六项（display/justify/align/gap/padding/border-bottom）已交还 theme/global.css 的 .page-mast 正典 */
.sec-eyebrow {
  margin: 0; font-family: var(--font-mono); font-size: var(--fs-meta);
  letter-spacing: 0.18em; text-transform: uppercase; color: var(--ink-3);
}
.sec-eyebrow + .doc-title { margin-top: 2px; }
.doc-title { margin: 2px 0 0; font-size: var(--fs-title); font-weight: 700; color: var(--ink); }
.doc-submeta {
  margin: 6px 0 0; display: flex; flex-wrap: wrap;
  font-size: var(--fs-meta); color: var(--ink-2);
}
.spec-seg {
  max-width: 380px; overflow: hidden;
  text-overflow: ellipsis; white-space: nowrap;
  padding-right: 12px;
  font-variant-numeric: tabular-nums;
}
.spec-seg + .spec-seg::before { content: '· '; color: var(--ink-3); }
.spec-seg i { font-style: normal; margin-right: 4px; color: var(--ink-3); }

.sec-actions { display: flex; flex-direction: column; align-items: flex-end; gap: var(--sp-2); }
.tool-row { display: flex; gap: var(--sp-1); }

.page-body {
  padding: var(--sp-3);
  display: flex; flex-direction: column; gap: var(--sp-3);
}

/* 状态块（加载中 / 失败） */
.state-block { padding: var(--sp-5) 0; text-align: center; }
.state-note { margin: 0; color: var(--ink-2); font-size: var(--fs-body); }

/* 失败语法：700 danger + CSS ✕ 前缀（模板无符号，防双符号检查已过） */
.inline-error {
  border: 1px solid var(--hairline);
  color: var(--danger);
  font-weight: 700;
  padding: var(--sp-2) 12px;
  border-radius: var(--radius-ctl);
  margin-bottom: 12px;
  font-size: var(--fs-body);
  display: inline-block;
}
.inline-error::before { content: '✕ '; }

/* 头条带：两处大字封顶（总行数 gold / 覆盖区间 ink），合约与交易所走 hairline 行 */
.headline-band {
  display: flex; flex-wrap: wrap; align-items: flex-end;
  gap: var(--sp-3) var(--sp-5);
  padding-bottom: var(--sp-3);
  border-bottom: 1px solid var(--hairline);
}
.headline-lead { min-width: 200px; }
.headline-num {
  margin: var(--sp-1) 0 0; font-size: var(--fs-title); font-weight: 700;
  color: var(--ink); font-variant-numeric: tabular-nums; white-space: nowrap;
}
.headline-num.gold { color: var(--gold); }
.headline-side { margin-left: auto; min-width: 220px; }
.kv-row {
  display: flex; justify-content: space-between; align-items: baseline;
  gap: var(--sp-3);
  padding: var(--sp-1) 0;
  border-bottom: 1px solid var(--hairline);
  font-size: var(--fs-body);
}
.kv-row:last-child { border-bottom: none; }
.kv-label { color: var(--ink-3); letter-spacing: 0.08em; font-size: var(--fs-meta); }
.kv-value { color: var(--ink); font-variant-numeric: tabular-nums; }

/* 区块（样板 .section 语法：hairline 单框 + surface-2 区头，禁卡片堆叠） */
.section { border: 1px solid var(--hairline); border-radius: var(--radius-ctl); }
.section-header {
  display: flex; align-items: baseline; gap: 10px;
  padding: 10px 14px;
  border-bottom: 1px solid var(--hairline);
  background: var(--surface-2);
}
.section-header h3 { margin: 0; font-size: var(--fs-lead); font-weight: 600; color: var(--ink); }
.meta { font-size: var(--fs-meta); color: var(--ink-2); font-variant-numeric: tabular-nums; }
.header-btn { margin-left: auto; }
.section-body { padding: var(--sp-3); }
.split-body {
  display: flex; gap: var(--sp-4); flex-wrap: wrap; align-items: flex-start;
}
.table-side { flex: 1 1 420px; min-width: 0; overflow-x: auto; }
.chart-side { flex: 0 0 auto; }
.chart-side .sec-eyebrow { margin-bottom: var(--sp-2); }
.chart-container { display: flex; align-items: center; justify-content: center; }
.chart-container canvas { display: block; }

/* 交易所分布表：hairline 走行，数字 mono + tabular-nums 右对齐 */
.data-table { width: 100%; border-collapse: collapse; }
.data-table thead th {
  padding: var(--sp-2) 10px;
  border-bottom: 1px solid var(--hairline);
  font-family: var(--font-mono); font-size: var(--fs-meta); font-weight: 600;
  letter-spacing: 0.08em; text-transform: uppercase;
  color: var(--ink-3); text-align: left; white-space: nowrap;
}
.data-table tbody td {
  padding: var(--sp-2) 10px;
  border-bottom: 1px solid var(--hairline);
  font-size: var(--fs-body); color: var(--ink);
}
.data-table tbody tr:last-child td { border-bottom: none; }
.th-center { text-align: center; }
.th-rank { width: 40px; }
.num-col { text-align: right; }
.row-number {
  color: var(--ink-3); font-size: var(--fs-meta);
  font-variant-numeric: tabular-nums; text-align: center;
}
.ex-name {
  max-width: 160px; overflow: hidden;
  text-overflow: ellipsis; white-space: nowrap;
}
.range-cell { white-space: nowrap; color: var(--ink-2); font-size: var(--fs-meta); }

/* 表头本地排序 */
.sortable { user-select: none; }
.th-sort {
  border: 0;
  background: transparent;
  padding: 0;
  font: inherit;
  color: inherit;
  cursor: pointer;
  display: inline-flex;
  align-items: baseline;
  gap: 2px;
}
.th-sort:hover { color: var(--accent); }
.sort-mark { margin-left: 4px; color: var(--accent); }

/* 占比条：纯 CSS（accent 填充，比率族不着涨跌色；0 值数字降 ink-3） */
.share-cell { min-width: 150px; }
.share-wrap { display: flex; align-items: center; gap: var(--sp-2); }
.share-track {
  flex: 1; display: block; height: 4px;
  background: var(--surface-2); border: 1px solid var(--hairline);
  border-radius: var(--radius-ctl); overflow: hidden;
}
.share-fill { display: block; height: 100%; background: var(--accent); }
.share-num {
  min-width: 44px; text-align: right;
  font-size: var(--fs-meta); color: var(--ink-2);
  font-variant-numeric: tabular-nums;
}
.share-num.zero { color: var(--ink-3); }

/* 空态即首屏：编辑式空态（结论一句 + 编号步骤 hairline 行），不许塌 */
.empty-body { padding: var(--sp-4) var(--sp-3); }
.empty-lead {
  margin: var(--sp-2) 0 0; font-size: var(--fs-lead);
  color: var(--ink-2); max-width: 620px; line-height: 1.6;
}
.empty-steps {
  list-style: none; margin: var(--sp-3) 0 0; padding: 0;
  display: flex; flex-direction: column; max-width: 620px;
}
.empty-steps li {
  display: flex; gap: var(--sp-2); align-items: baseline;
  padding: var(--sp-2) 0;
  border-bottom: 1px solid var(--hairline);
  font-size: var(--fs-body); color: var(--ink-2);
}
.empty-steps li:last-child { border-bottom: none; }
.empty-steps i { font-style: normal; color: var(--ink-3); letter-spacing: 0.08em; }

/* 日志控制台反色块：canvas 底 + surface 字（与 BatchRunLogModal .log-content 同构，双主题自动翻面） */
.log-body { padding: var(--sp-3); }
.log-container {
  max-height: 300px;
  overflow-y: auto;
  background: var(--canvas);
  color: var(--surface);
  padding: 12px;
  border-radius: var(--radius-ctl);
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  font-size: var(--fs-meta);
  line-height: 1.6;
}
.log-line { white-space: pre-wrap; word-break: break-all; }
.log-level { margin-right: 6px; }
.log-warn { color: var(--warn); }
.log-danger { color: var(--danger); }

.mono {
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  font-variant-numeric: tabular-nums;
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
