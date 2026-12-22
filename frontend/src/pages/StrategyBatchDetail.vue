<template>
  <div class="batch-detail-page">
    <div v-if="loading" class="empty-state">加载中...</div>
    <div v-else-if="errorMessage" class="inline-error">{{ errorMessage }}</div>

    <div v-else-if="strategy" class="page-container">
      <router-link to="/batch" class="doc-back">‹ BACK · 返回</router-link>
      <!-- 场景报头：语料策略档案（§5.4 收编：runs 驱动徽章退役，页头保留
           身份/分类/元信息 + 运行触发；运行史全量视图迁统一运行史中心） -->
      <header class="page-mast doc-mast">
        <div class="doc-id">
          <p class="sec-eyebrow">Batch Strategy · 语料策略档案</p>
          <!-- 徽标与页题同行（doc 正典 .title-row）：另起一行会让报头比全站高一档 -->
          <div class="title-row">
            <h2 class="doc-title" :title="strategy.source_path">{{ strategy.name }}</h2>
            <span class="class-badge" :class="strategy.classification">
              {{ classLabel(strategy.classification) }}
            </span>
            <span class="folder-chip mono" :title="strategy.folder || '(根目录)'">{{ strategy.folder || '(根目录)' }}</span>
          </div>
          <!-- 元信息条（mono 规格行；逐段截断 + :title） -->
          <p class="doc-submeta mono">
            <span v-for="seg in metaSegments" :key="seg.label" class="spec-seg" :title="seg.title">
              <i>{{ seg.label }}</i>{{ seg.value }}<span v-if="seg.warn" class="warn">（已截断至 1MB）</span>
            </span>
          </p>
        </div>
        <div class="sec-actions">
          <button class="btn btn-primary" :disabled="busy" @click="handleRun">
            {{ busy ? '已触发...' : '立即回测' }}
          </button>
        </div>
      </header>

      <div class="page-body">
        <div v-if="toast" class="inline-toast" :class="toastType">{{ toast }}</div>

        <!-- 原因/提示 -->
        <div v-if="strategy.reasons && strategy.reasons.length" class="reasons-box">
          <strong>不支持原因：</strong>{{ strategy.reasons.join('；') }}
        </div>

        <!-- ① 运行史退役为统一运行史中心链接（规格 §5.4 收编切换）：
             上下文模式承接该策略全部 run（batch 链 run 由 H1 统一端点聚合，
             strategy_id=语料 batch id 多形解析覆盖）；本页不再渲染运行表格 -->
        <section class="section section-runs">
          <div class="section-header">
            <h3>运行历史</h3>
            <span class="meta">已收编至统一运行史中心</span>
            <router-link :to="historyUrl" class="history-link">查看完整运行史 →</router-link>
          </div>
        </section>

        <!-- ② 策略源码（功能保留，层级后置：可折叠 details，默认展开） -->
        <section class="section source-section">
          <details class="source-disclosure" open>
            <summary class="section-header">
              <h3>策略源码</h3>
              <span class="meta">聚宽格式（只读）· 回测经兼容层自动适配</span>
            </summary>
            <div v-if="sourceError" class="inline-error source-body">{{ sourceError }}</div>
            <div v-else-if="!codeLines.length" class="empty-inline">（无源码内容）</div>
            <div v-else class="code-scroll">
              <table class="code-table">
                <tbody>
                  <tr v-for="(line, idx) in visibleLines" :key="idx">
                    <td class="line-no">{{ idx + 1 }}</td>
                    <td class="line-text">{{ line }}</td>
                  </tr>
                </tbody>
              </table>
              <div v-if="codeLines.length > visibleLines.length" class="code-more">
                … 其余 {{ codeLines.length - visibleLines.length }} 行未显示（上限 3000 行）
              </div>
            </div>
          </details>
        </section>
      </div>
    </div>
  </div>
</template>

<script>
import { getStrategyDetail, getStrategySource, runStrategy } from '@/api/batch';
import { listStrategies } from '@/api/strategies';

const MAX_RENDER_LINES = 3000;

export default {
  name: 'StrategyBatchDetail',
  data() {
    return {
      loading: true,
      busy: false,
      errorMessage: '',
      sourceError: '',
      toast: '',
      toastType: 'ok',
      strategy: null,
      source: null,
      toastTimer: null
    };
  },
  computed: {
    strategyId() {
      return this.$route.params.id;
    },
    // 统一运行史中心上下文模式（规格 §5.4）：strategy_id=语料 batch id
    // ——登记表 batch_strategy 行 ref_id 即该 id，统一端点多形解析覆盖
    historyUrl() {
      return `/backtest/history?strategy_id=${this.strategyId}`;
    },
    features() {
      return (this.strategy && this.strategy.features) || {};
    },
    codeLines() {
      if (!this.source || !this.source.content) return [];
      return this.source.content.split(/\r?\n/);
    },
    visibleLines() {
      return this.codeLines.slice(0, MAX_RENDER_LINES);
    },
    scheduleSummary() {
      const s = this.features.schedules || {};
      const parts = [];
      if (s.run_daily) parts.push(`run_daily×${s.run_daily}`);
      if (s.run_weekly) parts.push(`run_weekly×${s.run_weekly}`);
      if (s.run_monthly) parts.push(`run_monthly×${s.run_monthly}`);
      if (s.every_bar) parts.push('every_bar');
      if (s.handle_data) parts.push('handle_data');
      return parts.join(' · ') || '—';
    },
    // 报头 mono 规格行（数据与元信息逐项同源）
    metaSegments() {
      if (!this.strategy) return [];
      const f = this.features;
      const bench = f.benchmark || '默认 000300.XSHG';
      const benchValue = f.order_cost ? `${bench} · ${this.costSummary(f.order_cost)}` : bench;
      const apis = (f.data_apis || []).join(' / ') || '—';
      const lines = this.source ? `${this.source.line_count} 行` : `${f.code_lines} 行（剥离后）`;
      const size = this.formatSize(this.source ? this.source.file_size : this.strategy.file_size);
      return [
        { label: '文件路径', value: this.strategy.source_path, title: this.strategy.source_path },
        { label: '基准/费用', value: benchValue, title: benchValue },
        { label: '调度方式', value: this.scheduleSummary, title: this.scheduleSummary },
        { label: '数据 API', value: apis, title: apis },
        {
          label: '代码规模',
          value: `${lines} · ${size}`,
          title: `${lines} · ${size}`,
          warn: !!(this.source && this.source.truncated)
        }
      ];
    }
  },
  mounted() {
    this.fetchAll();
  },
  beforeUnmount() {
    if (this.toastTimer) clearTimeout(this.toastTimer);
  },
  methods: {
    async fetchAll() {
      this.loading = !this.strategy;
      this.errorMessage = '';
      try {
        // §5.4 收编：runs 拉取退役（运行史归统一运行史中心），仅详情+源码
        const detailRes = await getStrategyDetail(this.strategyId);
        this.strategy = detailRes.strategy;
        try {
          this.source = await getStrategySource(this.strategyId);
          this.sourceError = '';
        } catch (e) {
          this.source = null;
          this.sourceError = this.extractError(e, '源码读取失败');
        }
      } catch (e) {
        // workspace 注册策略（如 AI 生成的 G 系列）不在语料库：详情 404 时
        // 按名字回查统一登记表，命中则转统一编辑页而非报错
        try {
          const res = await listStrategies({ q: this.strategyId, limit: 10 });
          const hit = (res.items || []).find(
            (i) => i.name === this.strategyId || i.ref_id === this.strategyId);
          if (hit && hit.ref_type === 'workspace_file') {
            this.$router.replace(`/strategies/${hit.id}/edit`);
            return;
          }
        } catch (lookupErr) { /* 回查失败保留原始报错 */ }
        this.errorMessage = this.extractError(e, '策略详情加载失败');
      } finally {
        this.loading = false;
      }
    },
    async handleRun() {
      this.busy = true;
      try {
        await runStrategy(this.strategyId);
        this.showToast('回测已在后台触发，可经「查看完整运行史」跟踪', 'ok');
      } catch (e) {
        this.showToast(this.extractError(e, '触发回测失败'), 'error');
      } finally {
        this.busy = false;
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
    classLabel(cls) {
      return { runnable: '可回测', unsupported: '不支持', needs_review: '待复核', not_strategy: '非策略' }[cls] || cls;
    },
    costSummary(cost) {
      if (!cost) return '';
      const parts = [];
      if (cost.open_commission != null) parts.push(`佣金${(cost.open_commission * 10000).toFixed(1)}‱`);
      if (cost.close_tax) parts.push(`印花税${(cost.close_tax * 1000).toFixed(1)}‰`);
      if (cost.min_commission != null) parts.push(`最低${cost.min_commission}元`);
      return `${cost.type || '?'}: ${parts.join(' ')}`;
    },
    formatSize(bytes) {
      if (bytes == null) return '—';
      if (bytes < 1024) return `${bytes} B`;
      if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
      return `${(bytes / 1024 / 1024).toFixed(2)} MB`;
    }
  }
};
</script>

<style scoped>
.batch-detail-page {
  display: flex;
  flex-direction: column;
  flex: 1;
  min-height: 0;
  max-width: var(--page-max);
  margin: 0 auto;
}


/* doc 语法（计划 5b 正典转录）：返回眉 + 文档报头 + mono 元信息行 */
.doc-back {
  /* 返回眉是报头的第一行：内缩必须与 .page-mast 的左内边距同值，否则贴在卡边框上、
     比下面每一行都偏左 16px（实报「这一页看着很怪」的直接观感来源） */
  display: inline-block;
  padding: var(--sp-2) var(--sp-3) 0;
  font-family: var(--font-mono); font-size: 10px; letter-spacing: 0.18em;
  text-transform: uppercase; color: var(--ink-3); text-decoration: none;
}
.doc-back:hover { color: var(--accent); }

/* .doc-mast 根级六项（display/justify/align/gap/padding/border-bottom）已交还 theme/global.css 的 .page-mast 正典 */
/* 左右段收缩纪律（左段 min-width:0 / 右段 flex-shrink:0）亦属正典，见 global.css——
   本页不重声明：缺它时左段按 max-content 撑到最宽，主钮被挤成 65px 折成两行 */
.sec-eyebrow {
  margin: 0; font-family: var(--font-mono); font-size: 10px; letter-spacing: 0.18em;
  text-transform: uppercase; color: var(--ink-3);
}
/* 徽标/目录徽与页题同行（doc 正典 .title-row，见 PaperAccountDetail） */
.title-row { display: flex; align-items: center; gap: var(--sp-2); margin-top: 2px; min-width: 0; }
/* doc-title 保留长策略名截断（旧 title-section h2 同款） */
.doc-title {
  margin: 0; font-size: var(--fs-title); font-weight: 700; color: var(--ink);
  max-width: 520px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}

/* 元信息规格行：doc 正典同值（--fs-body + 等宽数字），逐段截断 + :title */
.doc-submeta {
  margin: 6px 0 0;
  display: flex; flex-wrap: wrap;
  font-size: var(--fs-body); color: var(--ink-2);
  font-variant-numeric: tabular-nums;
}
.spec-seg {
  max-width: 380px;
  overflow: hidden;
  text-overflow: ellipsis; white-space: nowrap;
  padding-right: 12px;
}
.spec-seg + .spec-seg::before { content: '· '; color: var(--ink-3); }
.spec-seg i { font-style: normal; margin-right: 4px; color: var(--ink-3); }

.sec-actions { display: flex; flex-direction: column; align-items: flex-end; gap: var(--sp-2); }

.page-body {
  padding: 14px 16px;
  display: flex;
  flex-direction: column;
  gap: 14px;
  overflow: auto;
  flex: 1;
  min-height: 0;
}

.reasons-box {
  border: 1px solid var(--hairline);
  color: var(--ink-2);
  padding: 8px 12px;
  border-radius: var(--radius-ctl);
  font-size: 12px;
}

.warn { color: var(--ink-3); }

.section { border: 1px solid var(--hairline); border-radius: var(--radius-ctl); }

.section-header {
  display: flex;
  align-items: baseline;
  gap: 10px;
  padding: 10px 14px;
  border-bottom: 1px solid var(--hairline);
  background: var(--surface-2);
}

.section-header h3 { margin: 0; font-size: 13px; font-weight: 600; }

.meta { font-size: 11px; color: var(--ink-2); }

/* ① 运行史退役链接（§5.4）：卡头即整行，链接右置走 accent 悬停语法。
   原「卡头 + 一行孤链接」在卡内留下大片空白，是本页仅剩的「别页没有的形状」。 */
.section-runs .section-header { border-bottom: none; }
.history-link {
  margin-left: auto; font-size: 13px; font-weight: 600; color: var(--accent);
  text-decoration: none; border-bottom: 1px solid var(--hairline);
}
.history-link:hover { border-bottom-color: var(--accent); }

/* ② 源码可折叠（details 式）：summary 复用 section-header 语法，自绘 mono caret */
.source-disclosure > summary { list-style: none; cursor: pointer; }
.source-disclosure > summary::-webkit-details-marker { display: none; }
.source-disclosure > summary::before {
  content: '▸'; color: var(--ink-3); font-size: 11px;
}
.source-disclosure[open] > summary::before { content: '▾'; }
.source-disclosure:not([open]) > .section-header { border-bottom: none; }
.source-disclosure > summary:hover h3 { color: var(--accent); }
.source-body { margin: 12px 14px; }

.code-scroll {
  max-height: 560px;
  overflow: auto;
  background: var(--surface);
}

.code-table {
  border-collapse: collapse;
  width: 100%;
  font-family: var(--font-mono);
  font-size: 12px;
  line-height: 1.55;
}

.code-table td { padding: 0; border: none; vertical-align: top; }

.line-no {
  width: 48px;
  min-width: 48px;
  text-align: right;
  padding: 0 8px !important;
  color: var(--ink-3);
  background: var(--surface-2);
  border-right: 1px solid var(--hairline);
  user-select: none;
  position: sticky;
  left: 0;
}

.line-text {
  white-space: pre;
  padding: 0 10px !important;
  color: var(--ink);
  tab-size: 4;
}

.code-more {
  padding: 8px 14px;
  font-size: 11px;
  color: var(--ink-3);
  border-top: 1px solid var(--hairline);
}

.mono {
  font-family: var(--font-mono);
}

/* 分类徽章：删底留字走状态语法——runnable/not_strategy 基态，unsupported 失败式，needs_review 待复核式 */
.class-badge {
  display: inline-block;
  padding: 1px 8px;
  border-radius: var(--radius-ctl);
  font-size: 11px;
}

.class-badge.unsupported { color: var(--danger); font-weight: 700; }
.class-badge.unsupported::before { content: '✕ '; }
.class-badge.needs_review { color: var(--warn); }

.folder-chip {
  background: var(--surface-2);
  border: 1px solid var(--hairline);
  border-radius: var(--radius-ctl);
  padding: 1px 6px;
  font-size: 11px;
  /* 截断守卫（审② M-4）：病态长目录名禁撑破报头 */
  max-width: 260px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.empty-state { padding: 48px 16px; text-align: center; color: var(--ink-2); font-size: 13px; }
.empty-inline { padding: 20px; text-align: center; color: var(--ink-3); font-size: 12px; }

.inline-error {
  border: 1px solid var(--hairline);
  color: var(--danger);
  font-weight: 700;
  padding: 8px 12px;
  border-radius: var(--radius-ctl);
  font-size: 12px;
}

.inline-error::before { content: '✕ '; }

.inline-toast { padding: 8px 12px; font-size: 12px; }
.inline-toast.ok { color: var(--ink-2); }
.inline-toast.error { color: var(--danger); font-weight: 700; }
.inline-toast.error::before { content: '✕ '; }

/* 按钮族（正典转录；.btn 附 router-link 基底 text-decoration/display） */
.btn {
  border: 1px solid var(--hairline);
  background: var(--surface);
  color: var(--ink);
  padding: 6px 12px;
  border-radius: var(--radius-ctl);
  cursor: pointer;
  font-size: 12px;
  font-weight: 500;
  text-decoration: none;
  display: inline-block;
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
  color: var(--on-accent);
  border-color: var(--accent-hover);
}
</style>
