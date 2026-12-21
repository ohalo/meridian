<template>
  <!-- 次级信息条（W1-1 结构末段）：mono 状态方言，workbench/StatusBar 同款语汇。
       事实段全部由调用方注入（无数据支撑的段调用方不传，本组件不造假）。 -->
  <footer v-if="factsText || right" class="ov-statusbar">
    <div v-if="factsText" class="osb-left" :title="factsText">{{ factsText }}</div>
    <div v-if="right" class="osb-right" :title="right">{{ right }}</div>
  </footer>
</template>

<script>
/* OverviewStatusBar：概览页底状态条。facts = 字符串数组（以 ' · ' 连接，
 * 空数组不出悬空分隔符）；right = 可选右段（空串不渲染）。
 * 说明：不直接复用 workbench/StatusBar.vue——其 props 为工作台语义
 * （engine/framework/dirty/savedAt），注入概览页即假数据；此处复刻其方言
 * （mono/--fs-meta/ink-3/hairline 上沿/左右两段 ellipsis）。 */
export default {
  name: 'OverviewStatusBar',
  props: {
    facts: { type: Array, default: () => [] },
    right: { type: String, default: '' }
  },
  computed: {
    factsText() {
      return (Array.isArray(this.facts) ? this.facts : []).join(' · ');
    }
  }
};
</script>

<style scoped>
/* 方言逐字对齐 workbench/StatusBar：hairline 上沿 + mono 10px ink-3 + 两端 ellipsis */
.ov-statusbar {
  display: flex; justify-content: space-between; align-items: baseline;
  padding: 6px 0;
  gap: var(--sp-3);
  border-top: 1px solid var(--hairline);
  font-family: var(--font-mono);
  font-size: var(--fs-meta);
  color: var(--ink-3);
}

.osb-left, .osb-right { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.osb-right { text-align: right; }
</style>