<template>
  <aside v-if="selected.length" class="compare-drawer">
    <div class="compare-inner">
      <div class="compare-head">
        <p class="compare-title">报告对比 <span class="compare-count">{{ selected.length }}/{{ maxSelect }}</span></p>
        <p v-if="hint" class="compare-hint" role="status">{{ hint }}</p>
        <button class="compare-close" type="button" title="收起对比台" @click="$emit('clear')">关闭 ✕</button>
      </div>
      <div class="compare-scroll">
        <table class="compare-table">
          <thead>
            <tr>
              <th class="cmp-corner"></th>
              <th v-for="item in selected" :key="item.report_key" class="cmp-colhead">
                <span class="cmp-head-top">
                  <span class="source-chip">{{ sourceLabel(item.source) }}</span>
                  <button class="cmp-remove" type="button"
                          :title="`移出对比：${item.name || item.report_key}`"
                          @click="$emit('remove', item.report_key)">✕</button>
                </span>
                <span class="cmp-col-name" :title="item.name">{{ item.name || '—' }}</span>
              </th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="f in fieldRows" :key="f.key">
              <th scope="row" class="cmp-field">{{ f.label }}</th>
              <td v-for="item in selected" :key="item.report_key"
                  class="cmp-val" :class="f.cls(item)" :title="f.text(item)">{{ f.text(item) }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  </aside>
</template>

<script>
import { returnToPctPoints } from '@/lib/returnUnits';

/** 对比容量上限（与 ReportLibrary 页侧勾选校验同值；此处仅供表头计数展示） */
const COMPARE_MAX = 3;

// ---- 展示整形：与 ReportLibrary 页同语法（任务文件白名单内不建共享模块，
// 两处改动须同步；纯函数不触 this，经 methods  shorthand 暴露给模板）----
function sourceLabel(source) {
  return { batch: '批量', job: '工作台', paper: '模拟盘' }[source] || source;
}
function statusLabel(item) {
  const s = String((item && item.status) || '');
  const map = {
    success: '成功', no_trade: '零成交', failed: '失败', running: '执行中',
    FINISHED: '完成', FAILED: '失败', RUNNING: '运行中',
    paused: '已暂停'
  };
  return map[s] || s || '—';
}
function statusClass(item) {
  const s = String((item && item.status) || '');
  if (s === 'success' || s === 'FINISHED') return 'success';
  if (s === 'no_trade') return 'no_trade';
  if (s === 'running' || s === 'RUNNING') return 'running';
  if (s === 'paused') return 'pending';
  if (s === 'failed' || s === 'FAILED') return 'failed';
  return 'pending';
}
// 收益分派与页侧同源：batch/job 分数 ×100、paper 百分点直显（B1 语义走
// returnToPctPoints 唯一口径）
function returnOf(item) {
  const m = (item && item.metrics) || {};
  const v = item && item.source === 'paper' ? m.return_pct : m.total_return;
  return returnToPctPoints(v, item && item.source);
}
function sharpeOf(item) {
  const v = (item && item.metrics && item.metrics.sharpe);
  return v == null ? null : Number(v);
}
function periodText(item) {
  const p = (item && item.period) || [];
  const start = p[0] || '—';
  const end = p[1] || '—';
  return `${start} — ${end}`;
}
function fmtPct(pct) {
  if (pct == null || !Number.isFinite(pct)) return '—';
  return `${pct >= 0 ? '+' : ''}${pct.toFixed(2)}%`;
}
function fmtNum(v) {
  if (v == null || !Number.isFinite(v)) return '—';
  return Number(v).toFixed(2);
}
function retClass(v) {
  if (v == null || !Number.isFinite(v)) return '';
  return v >= 0 ? 'ret-pos' : 'ret-neg';
}
function shortTime(iso) {
  if (!iso) return '—';
  return String(iso).replace('T', ' ').slice(0, 16);
}

/** 对比表字段行 = 列表条目实有字段（名称/来源在列头；回撤不在三源
 * 聚合 payload——aggregate.py metrics 胶囊仅 total_return/return_pct +
 * sharpe——故不设恒空行） */
const FIELD_ROWS = [
  { key: 'strategy', label: '策略', text: (i) => i.strategy_name || '—', cls: () => '' },
  { key: 'status', label: '状态', text: (i) => statusLabel(i), cls: (i) => statusClass(i) },
  { key: 'period', label: '区间', text: (i) => periodText(i), cls: () => '' },
  {
    key: 'ret', label: '收益',
    text: (i) => fmtPct(returnOf(i)),
    cls: (i) => retClass(returnOf(i))
  },
  { key: 'sharpe', label: '夏普', text: (i) => fmtNum(sharpeOf(i)), cls: () => '' },
  { key: 'created', label: '创建时间', text: (i) => shortTime(i.created_at), cls: () => '' }
];

export default {
  name: 'CompareDrawer',
  props: {
    // 已勾选的报告条目（≤3，页侧把关）；空数组 → 抽屉不渲染
    selected: { type: Array, default: () => [] },
    // 超选等提示文案（页侧 flash 后传入；空串不渲染）
    hint: { type: String, default: '' }
  },
  emits: ['remove', 'clear'],
  computed: {
    fieldRows() {
      return FIELD_ROWS;
    },
    maxSelect() {
      return COMPARE_MAX;
    }
  },
  methods: {
    sourceLabel
  }
};
</script>

<style scoped>
/* 对比台：固定底部 surface 面板 + 上沿 2px rule（--rule-w 令牌）；
   窄屏天然全宽（left/right 0），内层 --page-max 居中收敛 */
.compare-drawer {
  position: fixed;
  left: 0;
  right: 0;
  bottom: 0;
  z-index: 900; /* 低于弹窗族 1000+，高于页面内容 */
  background: var(--surface);
  border-top: var(--rule-w) solid var(--rule);
}

.compare-inner {
  max-width: var(--page-max);
  margin: 0 auto;
  padding: var(--sp-2) var(--sp-3) var(--sp-3);
}

.compare-head {
  display: flex;
  align-items: baseline;
  gap: var(--sp-3);
  padding-bottom: var(--sp-2);
  border-bottom: 1px solid var(--hairline);
  margin-bottom: var(--sp-2);
}

.compare-title {
  margin: 0;
  font-family: var(--font-mono);
  font-size: 11px;
  letter-spacing: 0.14em;
  text-transform: uppercase;
  color: var(--ink-3);
}

.compare-count { color: var(--gold); font-weight: 700; }

.compare-hint {
  margin: 0;
  font-size: 12px;
  font-weight: 700;
  color: var(--danger);
}

.compare-close {
  margin-left: auto;
  border: none;
  background: none;
  padding: 2px 6px;
  cursor: pointer;
  font: inherit;
  font-size: 12px;
  font-weight: 600;
  color: var(--ink);
  border-bottom: 1px solid var(--hairline);
}

.compare-close:hover { color: var(--accent); border-bottom-color: var(--accent); }

.compare-scroll {
  max-height: 38vh;
  overflow: auto;
}

/* 字段行表：首列字段名（mono 大写），其余列 = 选中报告并排 */
.compare-table { width: 100%; border-collapse: collapse; table-layout: fixed; min-width: 420px; }
.cmp-corner, .cmp-field { width: 96px; }

.cmp-colhead {
  padding: 6px 10px;
  text-align: left;
  vertical-align: bottom;
  border-bottom: 1px solid var(--rule);
}

.cmp-head-top { display: flex; align-items: center; gap: var(--sp-1); }

.cmp-col-name {
  display: block;
  margin-top: 2px;
  font-weight: 600;
  font-size: 13px;
  color: var(--ink);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.cmp-remove {
  margin-left: auto;
  border: none;
  background: none;
  padding: 0 2px;
  cursor: pointer;
  font-size: 11px;
  color: var(--ink-3);
}

.cmp-remove:hover { color: var(--danger); }

.cmp-field {
  padding: 5px 10px;
  text-align: left;
  vertical-align: top;
  font-family: var(--font-mono);
  font-size: 10px;
  font-weight: 400;
  letter-spacing: 0.12em;
  text-transform: uppercase;
  color: var(--ink-3);
  border-bottom: 1px solid var(--hairline);
}

.cmp-val {
  padding: 5px 10px;
  vertical-align: top;
  font-size: 13px;
  color: var(--ink);
  border-bottom: 1px solid var(--hairline);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

/* 来源徽章 / 状态语义 / 涨跌语法：与页侧同值（scoped 各自持有） */
.source-chip {
  display: inline-block;
  padding: 1px 8px;
  border-radius: var(--radius-ctl);
  font-size: 11px;
  background: var(--surface-2);
  color: var(--ink-2);
  border: 1px solid var(--hairline);
}

.cmp-val.success { color: var(--ink-2); }
.cmp-val.failed { color: var(--danger); font-weight: 700; }
.cmp-val.running { color: var(--accent); font-weight: 700; }
.cmp-val.pending { color: var(--ink-3); }
.cmp-val.no_trade { color: var(--ink-3); }

.cmp-val.ret-pos { color: var(--up); font-weight: 700; }
.cmp-val.ret-neg { color: var(--down); font-weight: 400; }

@media (max-width: 900px) {
  .compare-inner { padding: var(--sp-2); }
}
</style>