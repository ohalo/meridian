<template>
  <div class="overview-container">
    <div v-if="loading" class="loading-state">
      <p>加载中...</p>
    </div>

    <div v-else-if="error" class="error-state">
      <div class="inline-error">{{ error }}</div>
      <button @click="loadOverview" class="btn btn-secondary">重试</button>
    </div>

    <div v-else-if="!data.analyzed" class="empty-state">
      <div v-if="analyzing || currentTaskId" class="analyzing-message">
        <div class="spinner"></div>
        <p>行情数据分析中，请稍等...</p>
      </div>
      <div v-else>
        <p>{{ data.message }}</p>
        <button @click="triggerAnalyze" class="btn btn-primary">
          触发数据分析
        </button>
      </div>
    </div>

    <div v-else class="content-layout">
      <div class="main-panel">
        <!-- ① doc-mast 报头：eyebrow + 标题 + mono 规格行（bundle 路径 / 分析时刻 / 数据最后更新 + 龄期徽） -->
        <header class="page-mast doc-mast">
          <div class="doc-id">
            <p class="sec-eyebrow">Market Data · 数据管理</p>
            <h2 class="doc-title">数据概览</h2>
            <p class="doc-submeta mono">
              <span class="spec-seg" :title="data.data.bundle_path"><i>BUNDLE</i>{{ data.data.bundle_path }}</span>
              <span class="spec-seg" :title="formatDate(data.data.analyzed_at)"><i>分析于</i>{{ formatDate(data.data.analyzed_at) }}<span v-if="analyzedAge" class="age-badge" :class="analyzedAge.tone">{{ analyzedAge.days }} 天前</span></span>
              <span class="spec-seg" :title="formatDate(data.data.last_modified)"><i>数据更新</i>{{ formatDate(data.data.last_modified) }}<span v-if="lastModifiedAge" class="age-badge" :class="lastModifiedAge.tone">{{ lastModifiedAge.days }} 天前</span></span>
            </p>
          </div>
          <div class="sec-actions">
            <button @click="triggerAnalyze" class="btn btn-secondary btn-quiet" :disabled="analyzing">
              {{ analyzing ? '分析中...' : '重新分析' }}
            </button>
          </div>
        </header>

        <div class="panel-body">
          <!-- ② 头条带：总大小人类读（大字其一）+ 文件数 + 品种数 -->
          <section class="headline-band" aria-label="数据总量">
            <div class="headline-cell headline-cell--primary">
              <p class="hl-label mono">Total Size · 总大小</p>
              <p class="hl-value hl-value--big">{{ formatSizeHuman(data.data.total_size_bytes) }}</p>
            </div>
            <div class="headline-cell">
              <p class="hl-label mono">Files · 文件数</p>
              <p class="hl-value">{{ formatNumber(data.data.total_files) }}</p>
            </div>
            <div class="headline-cell">
              <p class="hl-label mono">Varieties · 品种数</p>
              <p class="hl-value">{{ formatNumber(totalVarieties) }}</p>
            </div>
          </section>

          <!-- ③ 品种覆盖分组表：5 行 hairline，mono 标签左 / tabular-nums 值右 / 占比条＝count ÷ max(count) -->
          <section class="section coverage-section">
            <div class="section-header">
              <h3>品种覆盖</h3>
              <span class="meta">占比条＝数量 ÷ 最大品种</span>
            </div>
            <ul class="coverage-list">
              <li v-for="row in coverageRows" :key="row.key" class="coverage-row">
                <span class="cov-label mono"><i>{{ row.en }}</i>{{ row.label }}</span>
                <span class="cov-bar" aria-hidden="true">
                  <span class="cov-fill" :style="{ width: row.pct + '%' }"></span>
                </span>
                <span class="cov-count mono">{{ formatNumber(row.count) }}</span>
              </li>
            </ul>
          </section>

          <!-- ④ 文件清单表：三列本地排序 + 即时关键字过滤 + 底部合计行本地 reduce -->
          <section class="section files-section">
            <div class="section-header">
              <h3>数据文件</h3>
              <span class="meta">{{ displayedFiles.length }} / {{ (files || []).length }} 个文件</span>
              <input
                v-model="fileKeyword"
                class="file-filter mono"
                type="search"
                placeholder="过滤文件名…"
                aria-label="按文件名过滤"
              />
            </div>
            <div v-if="!files || files.length === 0" class="empty-inline">
              <p>暂无文件信息</p>
            </div>
            <table v-else class="files-table">
              <colgroup>
                <col class="col-name">
                <col class="col-size">
                <col class="col-modified">
              </colgroup>
              <thead>
                <tr>
                  <th scope="col" :aria-sort="ariaSort('file_name')">
                    <button type="button" class="th-sort" @click="toggleFileSort('file_name')">
                      文件名<span class="sort-caret mono">{{ sortIndicator('file_name') }}</span>
                    </button>
                  </th>
                  <th scope="col" class="th-right" :aria-sort="ariaSort('file_size')">
                    <button type="button" class="th-sort" @click="toggleFileSort('file_size')">
                      大小<span class="sort-caret mono">{{ sortIndicator('file_size') }}</span>
                    </button>
                  </th>
                  <th scope="col" class="th-right" :aria-sort="ariaSort('modified_at')">
                    <button type="button" class="th-sort" @click="toggleFileSort('modified_at')">
                      数据更新时间<span class="sort-caret mono">{{ sortIndicator('modified_at') }}</span>
                    </button>
                  </th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="(file, index) in displayedFiles" :key="file.file_path || index">
                  <td class="file-name" :title="file.file_name">{{ file.file_name }}</td>
                  <td class="file-size mono">{{ formatSizeHuman(file.file_size) }}</td>
                  <td class="file-modified mono" :title="formatDate(file.modified_at)">{{ formatFileDate(file.modified_at) }}</td>
                </tr>
                <tr v-if="displayedFiles.length === 0">
                  <td class="no-match" colspan="3">无匹配「{{ fileKeyword }}」的文件</td>
                </tr>
              </tbody>
              <tfoot>
                <tr>
                  <td>合计 {{ displayedFiles.length }} 个文件</td>
                  <td class="file-size mono">{{ formatSizeHuman(displayedFilesSize) }}</td>
                  <td class="file-modified mono"></td>
                </tr>
              </tfoot>
            </table>
          </section>
        </div>
      </div>
    </div>

    <TaskProgress v-if="currentTaskId" :task-id="currentTaskId" @task-complete="handleTaskComplete" />
  </div>
</template>

<script>
import TaskProgress from '@/components/MarketData/TaskProgress.vue';
import axiosInstance from '@/utils/axios';
import { readChartTokens, seriesCycle, onThemeFlip } from '@/theme/chartTheme';

export default {
  name: 'MarketDataOverview',
  components: {
    TaskProgress
  },
  data() {
    return {
      loading: false,
      error: null,
      data: {},
      files: [],
      analyzing: false,
      currentTaskId: null,
      autoTriggered: false,
      // —— W2-A 新增（纯 UI state：文件清单过滤/排序） ——
      fileKeyword: '',
      fileSortKey: '',
      fileSortDir: 'asc'
    };
  },
  computed: {
    // —— W2-A 新增 computed（纯 UI 派生，全部映射实测契约字段） ——
    totalVarieties() {
      const d = this.data.data;
      if (!d) return 0;
      return (d.stock_count || 0) + (d.index_count || 0) + (d.futures_count || 0)
        + (d.fund_count || 0) + (d.bond_count || 0);
    },
    coverageRows() {
      const d = this.data.data;
      if (!d) return [];
      const rows = [
        { key: 'stock', en: 'STOCK', label: '股票', count: d.stock_count || 0 },
        { key: 'fund', en: 'FUND', label: '基金', count: d.fund_count || 0 },
        { key: 'futures', en: 'FUTURES', label: '期货', count: d.futures_count || 0 },
        { key: 'index', en: 'INDEX', label: '指数', count: d.index_count || 0 },
        { key: 'bond', en: 'BOND', label: '债券', count: d.bond_count || 0 }
      ];
      const max = rows.reduce((m, r) => Math.max(m, r.count), 0);
      return rows.map((r) => ({
        ...r,
        pct: max > 0 ? ((r.count / max) * 100).toFixed(1) : '0.0'
      }));
    },
    analyzedAge() {
      return this.ageOf(this.data.data && this.data.data.analyzed_at);
    },
    lastModifiedAge() {
      return this.ageOf(this.data.data && this.data.data.last_modified);
    },
    displayedFiles() {
      const kw = String(this.fileKeyword || '').trim().toLowerCase();
      let list = this.files || [];
      if (kw) {
        list = list.filter((f) => String(f.file_name || '').toLowerCase().includes(kw));
      }
      if (!this.fileSortKey) return list;
      const key = this.fileSortKey;
      const dir = this.fileSortDir === 'desc' ? -1 : 1;
      return [...list].sort((a, b) => {
        if (key === 'file_size') return (a.file_size - b.file_size) * dir;
        return String(a[key] || '').localeCompare(String(b[key] || '')) * dir;
      });
    },
    displayedFilesSize() {
      return (this.displayedFiles || []).reduce((sum, f) => sum + (f.file_size || 0), 0);
    }
  },
  created() {
    // 主题翻面 → 重画饼图（drawPieChart 内每次现场取令牌）
    onThemeFlip(this, () => this.renderChart());
  },
  mounted() {
    this.loadOverview();
  },
  beforeUnmount() {
    // No chart library to destroy
  },
  watch: {
    'data.analyzed': {
      handler(newVal) {
        if (newVal) {
          this.$nextTick(() => {
            // Double-check canvas is available
            if (this.$refs.chartCanvas) {
              this.renderChart();
            } else {
              // Retry after another tick if canvas not ready
              setTimeout(() => {
                if (this.$refs.chartCanvas) {
                  this.renderChart();
                }
              }, 100);
            }
          });
        }
      },
      immediate: true
    }
  },
  methods: {
    async loadOverview() {
      this.loading = true;
      this.error = null;

      try {
        const response = await axiosInstance.get('/api/market-data/overview');
        const result = response.data;
        this.data = result;
        // Sort files by size (largest to smallest)
        this.files = (result.files || []).sort((a, b) => b.file_size - a.file_size);
        if (this.data.analyzed) {
          this.$nextTick(() => {
            this.renderChart();
          });
        } else if (!this.autoTriggered) {
          // 首次加载且没有数据时，自动触发数据分析
          this.autoTriggered = true;
          this.triggerAnalyze(true);
        }
      } catch (err) {
        // HTTP 错误 → 加载数据失败；网络层错误 → 网络错误（保持原 fetch 分支语义）
        this.error = err.response ? '加载数据失败' : '网络错误，请重试';
      } finally {
        this.loading = false;
      }
    },
    async triggerAnalyze(isAuto = false) {
      this.analyzing = true;

      try {
        const response = await axiosInstance.post('/api/market-data/analyze', {
          source: isAuto ? 'auto' : 'manual'
        });
        this.currentTaskId = response.data.task_id;
      } catch (err) {
        if (err.response && err.response.status === 409) {
          alert('已有任务正在运行，请等待完成');
        } else if (err.response) {
          alert('触发分析失败');
        } else {
          alert('网络错误，请重试');
        }
      } finally {
        this.analyzing = false;
      }
    },
    handleTaskComplete(task) {
      this.currentTaskId = null;
      if (task.status === 'success') {
        this.loadOverview();
      }
    },
    // W2-A 记档：模板已撤饼图 <canvas>——五类品种构成改由「品种覆盖分组表 + 占比条」
    // 承载（同一份 stock/index/futures/fund/bond_count，饼图与之信息完全重复，用户
    // 明确反感重复信息）。renderChart / drawPieChart 按全局红线 2「禁删既有方法」原样
    // 保留：$refs.chartCanvas 不在 → 首行守卫即返回，翻主题回调是零副作用空转。
    // 清理窗口＝大爆炸验收（与 BatchRunTimeline 孤儿三连同批裁决），本波不动。
    renderChart() {
      const canvas = this.$refs.chartCanvas;
      if (!canvas || !this.data.data) return;

      // Scale canvas for high DPI displays
      const dpr = window.devicePixelRatio || 1;
      const displayWidth = 450;
      const displayHeight = 300;

      canvas.width = displayWidth * dpr;
      canvas.height = displayHeight * dpr;
      canvas.style.width = displayWidth + 'px';
      canvas.style.height = displayHeight + 'px';

      const ctx = canvas.getContext('2d');
      ctx.scale(dpr, dpr);

      const chartData = [
        { label: '股票', value: this.data.data.stock_count },
        { label: '基金', value: this.data.data.fund_count },
        { label: '期货', value: this.data.data.futures_count },
        { label: '指数', value: this.data.data.index_count },
        { label: '债券', value: this.data.data.bond_count }
      ].filter(item => item.value > 0);

      if (chartData.length === 0) return;

      this.drawPieChart(ctx, chartData, displayWidth, displayHeight);
    },
    drawPieChart(ctx, data, width, height) {
      // 每次重绘现场取令牌（主题翻面即生效）；切片走 v2 系列五色循环（裁决 #12 + 勘误批一 I-1）
      const t = readChartTokens();
      const slices = Array.from({ length: data.length }, (_, i) => seriesCycle(t, i));
      const pieWidth = 280;
      const centerX = pieWidth / 2;
      const centerY = height / 2;
      // 半径扣除引导线标签空间（外侧标签 + 图例需横向余量）
      const radius = Math.min(pieWidth, height) / 2 - 80;
      const total = data.reduce((sum, item) => sum + item.value, 0);
      let currentAngle = -Math.PI / 2;

      // Draw pie slices（系列色填充 + surface 描边区分相邻切片）
      data.forEach((item, index) => {
        const sliceAngle = (item.value / total) * 2 * Math.PI;
        ctx.beginPath();
        ctx.moveTo(centerX, centerY);
        ctx.arc(centerX, centerY, radius, currentAngle, currentAngle + sliceAngle);
        ctx.closePath();
        ctx.fillStyle = slices[index];
        ctx.fill();
        ctx.strokeStyle = t.surface;
        ctx.lineWidth = 2;
        ctx.stroke();
        currentAngle += sliceAngle;
      });

      // Percentage labels on leader lines outside slices（ink 字）
      currentAngle = -Math.PI / 2;
      data.forEach((item) => {
        const sliceAngle = (item.value / total) * 2 * Math.PI;
        const midAngle = currentAngle + sliceAngle / 2;
        const cosA = Math.cos(midAngle);
        const sinA = Math.sin(midAngle);
        const side = cosA >= 0 ? 1 : -1;
        const anchorX = centerX + cosA * radius;
        const anchorY = centerY + sinA * radius;
        const elbowX = centerX + cosA * (radius + 12);
        const elbowY = centerY + sinA * (radius + 12);
        const endX = elbowX + side * 8;
        const percentage = ((item.value / total) * 100).toFixed(1);

        ctx.beginPath();
        ctx.moveTo(anchorX, anchorY);
        ctx.lineTo(elbowX, elbowY);
        ctx.lineTo(endX, elbowY);
        ctx.strokeStyle = t.ink3;
        ctx.lineWidth = 1;
        ctx.stroke();

        ctx.fillStyle = t.ink;
        ctx.font = 'bold 11px sans-serif';
        ctx.textAlign = side > 0 ? 'left' : 'right';
        ctx.textBaseline = 'middle';
        ctx.fillText(`${percentage}%`, endX + side * 3, elbowY);

        currentAngle += sliceAngle;
      });

      // Draw legend on the right
      const legendX = pieWidth + 30;
      const legendStartY = (height - data.length * 30) / 2;

      data.forEach((item, index) => {
        const y = legendStartY + index * 30;

        // Draw color box
        ctx.fillStyle = slices[index];
        ctx.fillRect(legendX, y, 12, 12);

        // Draw label
        ctx.fillStyle = t.ink;
        ctx.font = '12px sans-serif';
        ctx.textAlign = 'left';
        ctx.textBaseline = 'middle';
        ctx.fillText(item.label, legendX + 18, y + 6);
      });
    },
    formatDate(dateStr) {
      if (!dateStr) return '-';
      // 后端存储的是 UTC 时间，添加 Z 后缀让浏览器自动转换为本地时间
      const date = new Date(dateStr.endsWith('Z') ? dateStr : dateStr + 'Z');
      const year = date.getFullYear();
      const month = String(date.getMonth() + 1).padStart(2, '0');
      const day = String(date.getDate()).padStart(2, '0');
      const hours = String(date.getHours()).padStart(2, '0');
      const minutes = String(date.getMinutes()).padStart(2, '0');
      const seconds = String(date.getSeconds()).padStart(2, '0');
      return `${year}-${month}-${day} ${hours}:${minutes}:${seconds}`;
    },
    formatSize(bytes) {
      if (!bytes) return '-';
      const units = ['B', 'KB', 'MB', 'GB'];
      let size = bytes;
      let unitIndex = 0;
      while (size >= 1024 && unitIndex < units.length - 1) {
        size /= 1024;
        unitIndex++;
      }
      // 如果数字大于等于10，不显示小数
      const decimals = size >= 10 ? 0 : 2;
      return `${size.toFixed(decimals)}${units[unitIndex]}`;
    },
    formatNumber(num) {
      if (!num) return '0';
      return num.toLocaleString('zh-CN');
    },
    formatFileDate(dateStr) {
      if (!dateStr) return '-';
      // 后端存储的是 UTC 时间，添加 Z 后缀让浏览器自动转换为本地时间
      const date = new Date(dateStr.endsWith('Z') ? dateStr : dateStr + 'Z');
      const month = String(date.getMonth() + 1).padStart(2, '0');
      const day = String(date.getDate()).padStart(2, '0');
      const hours = String(date.getHours()).padStart(2, '0');
      const minutes = String(date.getMinutes()).padStart(2, '0');
      const seconds = String(date.getSeconds()).padStart(2, '0');
      return `${month}/${day} ${hours}:${minutes}:${seconds}`;
    },
    // —— W2-A 新增 methods（纯 UI 格式化/排序/过滤/龄期，不改既有方法） ——
    // 规格口径：B/KB/MB/GB 一位小数（区别于既有 formatSize 的 ≥10 取整口径）
    formatSizeHuman(bytes) {
      const n = Number(bytes);
      if (bytes === null || bytes === undefined || Number.isNaN(n)) return '-';
      const units = ['B', 'KB', 'MB', 'GB'];
      let size = n;
      let unitIndex = 0;
      while (size >= 1024 && unitIndex < units.length - 1) {
        size /= 1024;
        unitIndex++;
      }
      return `${size.toFixed(1)}${units[unitIndex]}`;
    },
    // 龄期徽：距今天数；>7d warn、>30d danger（规格固定口径）
    ageOf(dateStr) {
      if (!dateStr) return null;
      const date = new Date(dateStr.endsWith('Z') ? dateStr : dateStr + 'Z');
      if (Number.isNaN(date.getTime())) return null;
      const days = Math.max(0, Math.floor((Date.now() - date.getTime()) / 86400000));
      const tone = days > 30 ? 'danger' : days > 7 ? 'warn' : '';
      return { days, tone };
    },
    // 表头本地排序：同列再点升降 toggle，换列从 asc 起
    toggleFileSort(key) {
      if (this.fileSortKey === key) {
        this.fileSortDir = this.fileSortDir === 'asc' ? 'desc' : 'asc';
      } else {
        this.fileSortKey = key;
        this.fileSortDir = 'asc';
      }
    },
    sortIndicator(key) {
      if (this.fileSortKey !== key) return '';
      return this.fileSortDir === 'asc' ? '↑' : '↓';
    },
    ariaSort(key) {
      if (this.fileSortKey !== key) return 'none';
      return this.fileSortDir === 'asc' ? 'ascending' : 'descending';
    }
  }
};
</script>

<style scoped>
.overview-container {
  display: flex;
  flex-direction: column;
  gap: var(--sp-3);
  max-width: var(--page-max);
  margin: 0 auto;
}

.loading-state,
.error-state,
.empty-state {
  padding: var(--sp-5);
  text-align: center;
}

.analyzing-message {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: var(--sp-3);
}

.analyzing-message p {
  margin: 0;
  color: var(--ink);
  font-size: var(--fs-lead);
  font-weight: 500;
}

.spinner {
  width: 40px;
  height: 40px;
  border: 4px solid var(--hairline);
  border-top-color: var(--accent);
  border-radius: 50%;
  animation: spin 1s linear infinite;
}

@keyframes spin {
  to {
    transform: rotate(360deg);
  }
}

.loading-state p,
.empty-state p {
  margin: 0 0 var(--sp-3) 0;
  color: var(--ink-2);
  font-size: var(--fs-body);
}

/* 失败语法：700 danger + CSS ✕ 前缀（模板无符号，防双符号检查已过） */
.inline-error {
  border: 1px solid var(--hairline);
  color: var(--danger);
  font-weight: 700;
  padding: var(--sp-2) var(--sp-3);
  border-radius: var(--radius-ctl);
  margin-bottom: var(--sp-3);
  font-size: var(--fs-body);
}

.inline-error::before { content: '✕ '; }

.content-layout {
  display: flex;
  flex-direction: column;
  gap: var(--sp-3);
}

.main-panel {
  background: var(--surface);
  border: 1px solid var(--hairline);
  border-radius: var(--radius-ctl);
}

/* doc 语法（样板正典转录）：eyebrow → 大标 → mono 规格行，右侧操作组；2px rule 下沿 */
/* .doc-mast 根级六项（display/justify/align/gap/padding/border-bottom）已交还 theme/global.css 的 .page-mast 正典 */

.sec-eyebrow {
  margin: 0;
  font-family: var(--font-mono);
  font-size: var(--fs-meta);
  letter-spacing: 0.18em;
  text-transform: uppercase;
  color: var(--ink-3);
}

.doc-title {
  margin: 2px 0 0;
  font-size: var(--fs-title);
  font-weight: 700;
  color: var(--ink);
}

/* 元信息规格行：mono、逐段截断 + :title（龄期徽内嵌于对应段） */
.doc-submeta {
  margin: var(--sp-1) 0 0;
  display: flex;
  flex-wrap: wrap;
  font-size: var(--fs-meta);
  color: var(--ink-2);
}

.spec-seg {
  max-width: 380px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  padding-right: var(--sp-3);
}

.spec-seg + .spec-seg::before { content: '· '; color: var(--ink-3); }

.spec-seg i {
  font-style: normal;
  margin-right: var(--sp-1);
  color: var(--ink-3);
}

.age-badge { margin-left: 6px; color: var(--ink-3); }
.age-badge.warn { color: var(--warn); }
.age-badge.danger { color: var(--danger); font-weight: 700; }

.sec-actions {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: var(--sp-2);
}

.panel-body {
  padding: var(--sp-3);
  display: flex;
  flex-direction: column;
  gap: var(--sp-4);
}

/* ② 头条带：编辑式横排，大字仅总大小一处（与 doc-title 合计两处封顶） */
.headline-band {
  display: flex;
  gap: var(--sp-5);
  padding: var(--sp-1) 0 var(--sp-3);
  border-bottom: 1px solid var(--hairline);
  flex-wrap: wrap;
}

.headline-cell {
  display: flex;
  flex-direction: column;
  gap: var(--sp-1);
}

.headline-cell--primary { flex: 1; min-width: 200px; }

.hl-label {
  margin: 0;
  font-size: var(--fs-meta);
  letter-spacing: 0.12em;
  text-transform: uppercase;
  color: var(--ink-3);
}

.hl-value {
  margin: 0;
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  font-size: var(--fs-lead);
  font-weight: 600;
  color: var(--ink);
  font-variant-numeric: tabular-nums;
}

.hl-value--big {
  font-size: var(--fs-title);
  font-weight: 700;
  color: var(--gold);
}

/* 组标题正典：2px solid var(--rule) 下沿（非卡片、非 surface-2 底） */
.section-header {
  display: flex;
  align-items: baseline;
  gap: var(--sp-2);
  padding: var(--sp-2) 0;
  border-bottom: var(--rule-w) solid var(--rule);
}

.section-header h3 {
  margin: 0;
  font-size: var(--fs-lead);
  font-weight: 700;
  color: var(--ink);
}

.section-header .meta {
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  font-size: var(--fs-meta);
  color: var(--ink-3);
}

/* ③ 品种覆盖：行 hairline 走行，mono 标签左 / 占比条中 / tabular-nums 值右 */
.coverage-list {
  list-style: none;
  margin: 0;
  padding: 0;
}

.coverage-row {
  display: flex;
  align-items: center;
  gap: var(--sp-3);
  padding: var(--sp-2) 0;
  border-bottom: 1px solid var(--hairline);
}

.coverage-row:last-child { border-bottom: none; }

.cov-label {
  flex: 0 0 140px;
  font-size: var(--fs-body);
  color: var(--ink);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.cov-label i {
  font-style: normal;
  color: var(--ink-3);
  margin-right: var(--sp-2);
  letter-spacing: 0.08em;
}

.cov-bar {
  flex: 1;
  height: 6px;
  background: var(--surface-2);
  border-radius: var(--radius-ctl);
  overflow: hidden;
}

.cov-fill {
  display: block;
  height: 100%;
  background: var(--accent);
}

.cov-count {
  flex: 0 0 96px;
  text-align: right;
  font-size: var(--fs-body);
  color: var(--ink);
  font-variant-numeric: tabular-nums;
}

/* ④ 文件清单：过滤输入靠右；表头可排（mono caret）；行 hairline；合计行 rule 上沿 */
.file-filter {
  margin-left: auto;
  width: 200px;
  border: 1px solid var(--hairline);
  background: var(--surface);
  color: var(--ink);
  font-size: var(--fs-body);
  padding: var(--sp-1) var(--sp-2);
  border-radius: var(--radius-ctl);
}

.file-filter:focus:not(:focus-visible) {
  outline: none;
  border-color: var(--accent);
}

.file-filter::placeholder { color: var(--ink-3); }

.files-table {
  width: 100%;
  table-layout: fixed;
  border-collapse: collapse;
}

.files-table thead th {
  padding: var(--sp-2);
  border-bottom: 1px solid var(--hairline);
  text-align: left;
  font-size: var(--fs-meta);
  font-weight: 600;
  color: var(--ink-2);
}

.th-right { text-align: right; }

.th-sort {
  border: 0;
  background: transparent;
  padding: 0;
  cursor: pointer;
  font: inherit;
  color: inherit;
  display: inline-flex;
  align-items: baseline;
  gap: var(--sp-1);
}

.th-sort:hover { color: var(--accent); }

.sort-caret { color: var(--accent); }

/* 排印纪律：正文行单行截断（配合 colgroup 定宽 + :title 兜可读） */
.files-table tbody td {
  padding: var(--sp-2);
  border-bottom: 1px solid var(--hairline);
  color: var(--ink);
  font-size: var(--fs-body);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.file-name { color: var(--ink); }

.file-size {
  text-align: right;
  color: var(--ink-2);
  font-variant-numeric: tabular-nums;
}

.file-modified {
  text-align: right;
  color: var(--ink-2);
  font-variant-numeric: tabular-nums;
}

.no-match {
  text-align: center;
  color: var(--ink-3);
}

.files-table tfoot td {
  padding: var(--sp-2);
  border-top: var(--rule-w) solid var(--rule);
  font-size: var(--fs-body);
  font-weight: 600;
  color: var(--ink);
  white-space: nowrap;
}

.empty-inline {
  padding: var(--sp-5) 0;
  text-align: center;
}

.empty-inline p {
  margin: 0;
  color: var(--ink-3);
  font-size: var(--fs-body);
}

.col-name { width: auto; }
.col-size { width: 120px; }
.col-modified { width: 160px; }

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
