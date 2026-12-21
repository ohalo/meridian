<template>
  <!-- 头条带（W1-1 晨报头版正典）：auto-fit 栅格大数字格，格间留白非描边。
       纯展示组件——格子内容由调用方（页面 computed）拼装注入，本组件零业务。 -->
  <section v-if="cells.length" class="fp-band" aria-label="今日头版数据带">
    <div v-for="(cell, index) in cells" :key="index" class="fp-cell">
      <p class="fp-cell-kicker">{{ cell.kicker }}</p>
      <p class="fp-cell-value ov-kpi-value num" :title="cell.value">{{ cell.value }}</p>
      <p class="fp-cell-label">{{ cell.label }}</p>
      <p v-if="cell.note" class="fp-cell-note" :title="cell.note">{{ cell.note }}</p>
    </div>
  </section>
</template>

<script>
/* FrontPageBand：头条数字带。cells 形状（调用方保证字段为字符串）：
 *   { kicker: String,  // mono 英文小字（大写由 CSS 负责）
 *     label: String,  // 中文格名
 *     value: String,  // 大数字（--fs-title/mono/gold，缺值由调用方传 '—'）
 *     note: String }  // 可选附注（mono 小字；有值才渲染，带 :title）
 * 正典出处：RunReport .kpi-band（gap 16px 留白分隔）+ .fig-eyebrow（mono kicker）。 */
export default {
  name: 'FrontPageBand',
  props: {
    cells: { type: Array, default: () => [] }
  }
};
</script>

<style scoped>
/* 格间纯留白（gap = RunReport kpi-band 同款 16px），不画描边不铺底色 */
.fp-band {
  display: grid;
  /* minmax 140px=RunReport kpi-band 先例（150px 在 1024 视口差 12px 即跌 5+1 孤行，审② M-5/05ada2f 判例） */
  grid-template-columns: repeat(auto-fit, minmax(140px, 1fr));
  gap: var(--sp-3);
  padding: var(--sp-2) 0 var(--sp-3);
  border-bottom: 1px solid var(--hairline);
}
.fp-cell { min-width: 0; }

.fp-cell-kicker {
  margin: 0; font-family: var(--font-mono); font-size: var(--fs-meta);
  letter-spacing: 0.18em; text-transform: uppercase; color: var(--ink-3);
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}

/* 大数字正典：mono/--fs-title/700/gold/tabular（RunReport .kpi-value 同谱系，
   字号按 W1-1 规格升 --fs-title） */
.fp-cell-value {
  margin: var(--sp-1) 0 0; font-family: var(--font-mono); font-size: var(--fs-title);
  font-weight: 700; color: var(--gold); font-variant-numeric: tabular-nums;
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}

.fp-cell-label {
  margin: 2px 0 0; font-size: var(--fs-meta); color: var(--ink-2);
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}

.fp-cell-note {
  margin: 2px 0 0; font-family: var(--font-mono); font-size: var(--fs-meta); color: var(--ink-3);
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}
</style>