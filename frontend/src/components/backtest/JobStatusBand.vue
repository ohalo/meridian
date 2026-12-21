<template>
  <div class="job-band" role="group" aria-label="统一运行史状态汇总"
       title="计数范围 = 当前页已加载运行窗口，非全库分布">
    <template v-for="cell in cells" :key="cell.key">
      <!-- 失败格 = 唯一可操作格：点击联动状态过滤 failed ↔ 全部（emit toggle-failed，由页面走
           既有 handleStatusFilterChange 路径落库→status=failed 透传统一端点），再点取消 -->
      <button v-if="cell.key === 'failed'" type="button"
              class="band-cell cell-failed" :class="{ 'is-active': failedFilterActive, 'is-zero': cell.value === 0 }"
              :aria-pressed="failedFilterActive"
              :title="failedFilterActive ? 'failed 过滤生效中，点击恢复全部状态' : '点击仅看 failed 运行'"
              @click="$emit('toggle-failed')">
        <span class="cell-kicker">{{ cell.label }}</span>
        <span class="cell-num">{{ cell.value }}</span>
      </button>
      <div v-else class="band-cell" :class="'cell-' + cell.cls + (cell.value === 0 ? ' is-zero' : '')">
        <span class="cell-kicker">{{ cell.label }}</span>
        <span class="cell-num">{{ cell.value }}<span
            v-if="cell.key === 'running' && cell.value > 0" class="cell-pulse"
            aria-hidden="true"></span></span>
      </div>
    </template>
  </div>
</template>

<script>
/* 子午 Meridian · 统一运行史中心状态汇总带（W1-7 谱系继承：已加载窗口披露 title、
   失败格唯一 button + aria-pressed、running 脉冲点 1.4s/谷值 0.15 + reduced-motion 退化）。
   H2 能力波适配：状态词表切到统一端点归一词表
   queued | running | success | failed | cancelled | no_trade（规格 §5.1；
   FINISHED→success，batch 侧 success 不细分 no_trade 属诚实降级）。
   入参 = 页面已加载的 runs 窗口，本地 reduce 出六格计数。
   注意：本页状态过滤是服务器端参数——过滤生效时窗口即该状态子集，
   带计数如实反映「已加载窗口」（与分页在册语义一致），不做跨窗口缓存。
   未知状态不计入任何格（页面 normalizeRunStatus 已归一，此处仅兜底防御）。 */
const STATUS_CELLS = [
  { key: 'queued', label: 'queued' },
  { key: 'running', label: 'running' },
  { key: 'success', label: 'success' },
  { key: 'failed', label: 'failed' },
  { key: 'cancelled', label: 'cancelled' },
  { key: 'no_trade', label: 'no_trade' }
];

export default {
  name: 'JobStatusBand',
  props: {
    runs: { type: Array, default: () => [] },
    // 页面当前服务器端状态过滤值（'' = 全部）：failed 时失败格加 is-active 高亮
    statusFilter: { type: String, default: '' }
  },
  emits: ['toggle-failed'],
  computed: {
    failedFilterActive() {
      return this.statusFilter === 'failed';
    },
    counts() {
      const c = {};
      STATUS_CELLS.forEach((cell) => { c[cell.key] = 0; });
      for (const run of this.runs || []) {
        const key = String(run?.status || '').trim().toLowerCase();
        if (Object.prototype.hasOwnProperty.call(c, key)) {
          c[key] += 1;
        }
      }
      return c;
    },
    cells() {
      const c = this.counts;
      return STATUS_CELLS.map((cell) => ({
        key: cell.key,
        label: cell.label,
        cls: cell.key.replace(/_/g, '-'),
        value: c[cell.key]
      }));
    }
  }
};
</script>

<style scoped>
/* 运行史带去框（2026-12-19 用户点名「框框里面的都不好看」）：原语法是 1px hairline
   沟槽栅格（border + radius + gap 透底）——六个计数被封进六个格子，与全站 KPI 头版带
   （UnifiedReport KPI 带同源：纯留白分栏、无盒无沟槽）语法冲突。改留白分栏，换行仍不断线 */
.job-band {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(128px, 1fr));
  gap: var(--sp-2) var(--sp-4);
}

.band-cell {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 0;
  background: none;
  border: none;
  font: inherit;
  text-align: left;
  min-width: 0;
}

/* mono kicker 方言（sec-eyebrow 同源）：小号距阔 ink-3，归一词表原样小写呈现 */
.cell-kicker {
  font-family: var(--font-mono);
  font-size: 10px;
  letter-spacing: 0.18em;
  color: var(--ink-3);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.cell-num {
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, 'Liberation Mono', monospace;
  /* 降档：六格六个 --fs-title 大字＝六个重点，与页题抢层级（「看不出重点」根因之一）。
     汇总带是页面的次级信息，取 --fs-lead，大字权交回报头 */
  font-size: var(--fs-lead);
  font-weight: 700;
  line-height: 1.1;
  font-variant-numeric: tabular-nums;
  color: var(--ink);
  white-space: nowrap;
}

/* 计数语义（状态词令牌色纪律同源）：success/no_trade = 粗体 ink（成功不绿）、
   failed = danger 刺眼、queued/cancelled = 静默族 ink-3、running = accent */
.cell-success .cell-num,
.cell-no-trade .cell-num { color: var(--ink); }
.cell-running .cell-num { color: var(--accent); }
.cell-failed:not(.is-zero) .cell-kicker { color: var(--danger); }
.cell-failed .cell-num { color: var(--danger); }
.cell-queued .cell-num,
.cell-cancelled .cell-num { color: var(--ink-3); font-weight: 400; }

/* 零值降静（去框后的新层级来源）：六个同重数字＝没有重点，只有真的有事发生的状态承重 */
.is-zero .cell-num { color: var(--ink-3); font-weight: 400; }

/* 失败格按钮语法（无盒可描）：hover 走 danger-hover，激活改下沿 2px 实线——
   inset 环是「框」，与去框裁定冲突 */
button.band-cell { cursor: pointer; }
button.band-cell .cell-num { transition: color 0.15s ease; }
button.band-cell:hover .cell-num { color: var(--danger-hover); }
button.band-cell:focus-visible { outline: 1px solid var(--danger); outline-offset: 2px; }
.cell-failed.is-active .cell-kicker { color: var(--danger); }
.cell-failed.is-active { box-shadow: inset 0 -2px 0 var(--danger); }

/* 运行格脉冲点：仅 running > 0 时渲染（模板 v-if），opacity 呼吸——「跑着的运行要活着」 */
.cell-pulse {
  display: inline-block;
  width: 7px;
  height: 7px;
  margin-left: 6px;
  border-radius: 50%;
  background: var(--accent);
  animation: band-pulse 1.4s ease-in-out infinite;
}

@keyframes band-pulse {
  0%, 100% { opacity: 1; }
  50% { opacity: 0.15; }
}

/* 动效退化（paper 族先例）：减少动态偏好下脉冲点退化为静点不闪
   （仅动画退化；轮询是数据刷新不受 prefers-reduced-motion 影响） */
@media (prefers-reduced-motion: reduce) {
  .cell-pulse { animation: none; }
}
</style>
