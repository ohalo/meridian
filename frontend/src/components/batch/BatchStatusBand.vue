<template>
  <div class="fleet-band" role="group" aria-label="批量回测状态汇总">
    <template v-for="cell in cells" :key="cell.key">
      <!-- 失败格 = 唯一可操作格：点击联动「仅看失败」过滤（emit filter-failed，由页面持有开关态） -->
      <button v-if="cell.key === 'failed'" type="button"
              class="band-cell cell-failed" :class="{ 'is-active': activeFailed }"
              :aria-pressed="activeFailed"
              :title="activeFailed ? '仅看失败过滤生效中，点击退出' : '点击仅看失败记录'"
              @click="$emit('filter-failed')">
        <span class="cell-kicker">{{ cell.kicker }}</span>
        <span class="cell-num">{{ cell.value }}</span>
      </button>
      <div v-else class="band-cell" :class="'cell-' + cell.key" :title="cell.title">
        <span class="cell-kicker">{{ cell.kicker }}</span>
        <span class="cell-num">{{ cell.value }}<span
            v-if="cell.key === 'running' && cell.value > 0" class="cell-pulse"
            aria-hidden="true"></span></span>
      </div>
    </template>
  </div>
</template>

<script>
/* 子午 Meridian · 批量状态汇总带（任务舰队控制台：CI 队列 / Grafana 队列页状态带）。
   入参 = 页面已加载的 runs 窗口（未过滤全量——状态带永远反映全局吞吐，
   「仅看失败」开启时计数不塌缩），本地 reduce 出六格计数：
   成功 / 执行中 / 失败 / 排队(pending) / 零成交(no_trade) / 已加载(total)。
   分页时 total = 已加载行数（非服务端 total）；未知状态只计入 total，
   与页面 statusLabel 的兜底语义一致。
   末格刻意叫「已加载」不叫「在册」：本页页头另有「在册 N」= 语料在册策略数
   （summary.inventory 求和），同一屏同一个词两个口径就是让人猜哪个是真的。 */
export default {
  name: 'BatchStatusBand',
  props: {
    runs: { type: Array, default: () => [] },
    // 外部「仅看失败」激活态：失败格加 is-active 高亮（inset danger 环）
    activeFailed: { type: Boolean, default: false }
  },
  emits: ['filter-failed'],
  computed: {
    counts() {
      const c = { total: 0, success: 0, running: 0, failed: 0, pending: 0, no_trade: 0 };
      for (const r of this.runs || []) {
        c.total += 1;
        if (r && Object.prototype.hasOwnProperty.call(c, r.status)) c[r.status] += 1;
      }
      return c;
    },
    cells() {
      const c = this.counts;
      return [
        { key: 'success', kicker: '成功', value: c.success },
        { key: 'running', kicker: '执行中', value: c.running },
        { key: 'failed', kicker: '失败', value: c.failed },
        { key: 'pending', kicker: '排队', value: c.pending },
        { key: 'no_trade', kicker: '零成交', value: c.no_trade },
        // 措辞即口径：这里是「已加载的回测记录数」，不是「在册策略数」
        { key: 'total', kicker: '已加载', value: c.total, title: '已加载窗口内的回测记录数（随「加载更多」增长，非在册策略数）' }
      ];
    }
  }
};
</script>

<style scoped>
/* 队列页状态带：1px hairline 沟槽栅格（gap 透底），换行不断线 */
.fleet-band {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(118px, 1fr));
  gap: 1px;
  background: var(--hairline);
  border: 1px solid var(--hairline);
  border-radius: var(--radius-ctl);
  overflow: hidden;
}

.band-cell {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 10px 14px 12px;
  background: var(--surface);
  border: none;
  font: inherit;
  text-align: left;
  min-width: 0;
}

/* mono kicker 方言（sec-eyebrow 同源）：小号距阔 ink-3 */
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
  font-size: var(--fs-title);
  font-weight: 700;
  line-height: 1.1;
  font-variant-numeric: tabular-nums;
  color: var(--ink);
  white-space: nowrap;
}

/* 计数语义（沿旧 stats-grid 裁决 #9/#15）：成功 = 粗体 ink、失败 = danger 刺眼、
   排队/零成交 = 等待族 ink-3、在册 = gold 关键数字 */
.cell-success .cell-num { color: var(--ink); }
.cell-running .cell-num { color: var(--accent); }
.cell-failed .cell-kicker { color: var(--danger); }
.cell-failed .cell-num { color: var(--danger); }
.cell-pending .cell-num,
.cell-no_trade .cell-num { color: var(--ink-3); font-weight: 400; }
.cell-total .cell-num { color: var(--gold); }

/* 失败格按钮语法：hover 降 surface-2，激活 = inset danger 环（无 danger-soft 令牌，禁旧名） */
button.band-cell { cursor: pointer; transition: background-color 0.15s ease; }
button.band-cell:hover { background: var(--surface-2); }
button.band-cell:focus-visible { outline: 1px solid var(--danger); outline-offset: -1px; }
.cell-failed.is-active { background: var(--surface-2); box-shadow: inset 0 0 0 1px var(--danger); }

/* 运行格脉冲点：仅 running > 0 时渲染（模板 v-if），opacity 呼吸 */
.cell-pulse {
  display: inline-block;
  width: 7px;
  height: 7px;
  margin-left: 6px;
  border-radius: 50%;
  background: var(--accent);
  animation: fleet-pulse 1.4s ease-in-out infinite;
}

@keyframes fleet-pulse {
  0%, 100% { opacity: 1; }
  50% { opacity: 0.15; }
}

/* 动效退化（paper 族先例）：减少动态偏好下退化为静点不闪 */
@media (prefers-reduced-motion: reduce) {
  .cell-pulse { animation: none; }
}
</style>