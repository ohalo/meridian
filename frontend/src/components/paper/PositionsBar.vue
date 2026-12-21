<template>
  <div class="positions-bar">
    <!-- 主态：单条横向堆叠占比条（前 4 大持仓分色段，其余并入「其他」ink-3） -->
    <template v-if="segments.length">
      <div class="bar-track">
        <span v-for="seg in segments" :key="seg.key" class="bar-seg"
              :style="{ width: seg.width, background: seg.color }" :title="seg.title" />
      </div>
      <ul class="bar-legend">
        <li v-for="seg in segments" :key="`lg-${seg.key}`" class="legend-item">
          <i class="legend-swatch" :style="{ background: seg.color }" />
          <span class="legend-name" :title="seg.name">{{ seg.name }}</span>
          <span class="legend-pct">{{ seg.pctText }}</span>
        </li>
      </ul>
    </template>
    <!-- 降级态：无可用市值数据（空仓 / latest_close 全缺）→ 持仓数/买卖笔数摘要条 -->
    <div v-else class="bar-fallback">
      持仓 <strong>{{ positions.length }}</strong> · 买卖 <strong>{{ tradeCountText }}</strong> 笔
    </div>
  </div>
</template>

<script>
// 主题系列令牌实查（tokens.css）：day/night 各 4 枚 --series-1..4；不足段并入「其他」走 --ink-3
const SEGMENT_COLORS = ['var(--series-1)', 'var(--series-2)', 'var(--series-3)', 'var(--series-4)'];
const TOP_N = SEGMENT_COLORS.length;
const OTHER_KEY = '__other__';

export default {
  name: 'PositionsBar',
  props: {
    // 持仓行（getPositions 原样）：order_book_id / quantity / latest_close 参与占比计算
    positions: { type: Array, default: () => [] },
    // 降级态摘要用买卖笔数（页面传入 summary.trade_count；缺省显 —）
    tradeCount: { type: Number, default: null }
  },
  computed: {
    // 可计值持仓：quantity>0 且 latest_close 非空 → 市值 = 最新价 × 数量（前端派生，
    // 与页面成本金额/浮动盈亏同纪律；API 无现成市值字段，禁新增调用）；按市值降序
    valued() {
      return (this.positions || [])
        .filter((p) => p && Number(p.quantity) > 0 && p.latest_close != null)
        .map((p) => ({
          key: String(p.order_book_id),
          name: String(p.order_book_id || '—'),
          value: Number(p.latest_close) * Number(p.quantity)
        }))
        .filter((s) => s.value > 0)
        .sort((a, b) => b.value - a.value);
    },
    totalValue() {
      return this.valued.reduce((sum, s) => sum + s.value, 0);
    },
    hasValueData() {
      return this.valued.length > 0 && this.totalValue > 0;
    },
    segments() {
      if (!this.hasValueData) return [];
      const top = this.valued.slice(0, TOP_N);
      const rest = this.valued.slice(TOP_N);
      const raw = top.map((s, i) => ({
        key: s.key,
        name: s.name,
        color: SEGMENT_COLORS[i],
        pct: (s.value / this.totalValue) * 100
      }));
      if (rest.length) {
        const restValue = rest.reduce((sum, s) => sum + s.value, 0);
        raw.push({
          key: OTHER_KEY,
          name: '其他',
          color: 'var(--ink-3)',
          pct: (restValue / this.totalValue) * 100
        });
      }
      return raw.map((s) => ({
        ...s,
        width: `${s.pct}%`,
        pctText: `${s.pct.toFixed(1)}%`,
        title: `${s.name} · ${s.pct.toFixed(1)}%`
      }));
    },
    tradeCountText() {
      return this.tradeCount == null ? '—' : String(this.tradeCount);
    }
  }
};
</script>

<style scoped>
.positions-bar {
  padding: 12px 14px;
  border-bottom: 1px solid var(--hairline);
}

/* 占比条轨道：固定高度单条，段宽即占比；surface-2 底托底（极小段不塌缩） */
.bar-track {
  display: flex;
  height: 14px;
  border-radius: var(--radius-ctl);
  overflow: hidden;
  background: var(--surface-2);
}

.bar-seg {
  height: 100%;
  flex: none;
}

/* 图例行：mono 小字（页面语法同源），名截断 + :title 兜可读 */
.bar-legend {
  list-style: none;
  margin: 8px 0 0;
  padding: 0;
  display: flex;
  flex-wrap: wrap;
  gap: 4px 14px;
}

.legend-item {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
  font-family: var(--font-mono);
  font-size: 10px;
  color: var(--ink-2);
}

.legend-swatch {
  width: 8px;
  height: 8px;
  border-radius: 1px;
  flex: none;
}

.legend-name {
  max-width: 150px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.legend-pct {
  color: var(--ink-3);
  font-variant-numeric: tabular-nums;
}

/* 降级态摘要条：mono 小字，数字升 ink 加粗 */
.bar-fallback {
  font-family: var(--font-mono);
  font-size: 11px;
  color: var(--ink-2);
}

.bar-fallback strong {
  color: var(--ink);
  font-weight: 700;
  font-variant-numeric: tabular-nums;
}
</style>