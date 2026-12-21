<template>
  <div
    v-if="show"
    class="cp-mask"
    role="dialog"
    aria-modal="true"
    aria-label="命令面板"
    @click.self="$emit('close')"
    @keydown.tab.prevent
  >
    <!-- 根遮罩 = 唯一 dialog（role/aria-modal/aria-label 挂这里，内层面板不再重复挂
         role="dialog"——嵌套 dialog 会被读屏重复播报）。@keydown.tab.prevent 锁面板：
         面板唯一焦点是检索输入框，preventDefault 即等效焦点 trap。
         注：本注释必须留在 div 内——根级注释会把组件变 fragment 根，$el 退化为注释节点。 -->
    <div class="cp-panel">
      <input
        ref="searchInput"
        v-model="query"
        class="cp-input"
        type="text"
        placeholder="检索页面 / 策略 / 报告…"
        aria-label="命令检索"
        @keydown="onKeydown"
      >
      <div v-if="loading" class="cp-status">载入中…</div>
      <div v-else-if="!filtered.length" class="empty-block cp-status">无匹配</div>
      <div v-else class="cp-list">
        <template v-for="group in grouped" :key="group.name">
          <div class="cp-group">{{ group.name }}</div>
          <button
            v-for="item in group.items"
            :key="item.id"
            type="button"
            class="cp-item"
            :class="{ 'is-selected': item.id === selectedId }"
            @click="open(item)"
            @mouseenter="selectItem(item)"
          >
            <span class="cp-label">{{ item.label }}</span>
            <span class="cp-hint">{{ hintDisplay(item) }}</span>
          </button>
        </template>
      </div>
    </div>
  </div>
</template>

<script>
import { buildCommandItems, filterCommands } from '@/lib/commands';
import { listStrategies } from '@/api/strategies';
import { fetchReportLibrary } from '@/api/report';

const GROUP_ORDER = ['页面', '策略', '报告'];
const DEBOUNCE_MS = 200;
const SNAPSHOT_LIMIT = 50;
// hint 展示层中文化字典（计划 2 台账 6d）：仅改展示，filterCommands 匹配面
// 仍是原始 hint（label+hint 拼接）——检索行为不受此表影响。
// 键与 StrategiesIndex.classLabel / OverviewHome.SOURCE_LABEL 同义。
const HINT_LABELS = {
  runnable: '可运行', needs_review: '待复核', unsupported: '不支持', not_strategy: '非策略',
  batch: '批量', job: '单次', paper: '模拟盘'
};

export default {
  name: 'CommandPalette',
  props: { show: { type: Boolean, required: true } },
  emits: ['close'],
  data() {
    return { query: '', items: [], loading: true, selectedIndex: 0, debouncedQuery: '', timer: null };
  },
  computed: {
    filtered() { return filterCommands(this.items, this.debouncedQuery); },
    grouped() {
      const buckets = GROUP_ORDER.map(name => ({ name, items: [] }));
      for (const item of this.filtered) {
        const bucket = buckets.find(b => b.name === item.group);
        if (bucket) bucket.items.push(item);
      }
      return buckets.filter(b => b.items.length);
    },
    selectedId() {
      const item = this.filtered[this.selectedIndex];
      return item ? item.id : null;
    }
  },
  // 面板由父级 v-if 控制挂载：mounted 一次性载入数据并聚焦即可，无需 watch show。
  watch: {
    query(value) {
      if (this.timer) clearTimeout(this.timer);
      this.timer = setTimeout(() => {
        this.debouncedQuery = value;
        this.selectedIndex = 0;
      }, DEBOUNCE_MS);
    },
    // 键盘选中项滚动跟随：结果可达 20 条，超出可视高度时选中行不能进不可见区。
    selectedIndex() {
      this.$nextTick(() => {
        const el = this.$el && this.$el.querySelector('.cp-item.is-selected');
        if (el && el.scrollIntoView) el.scrollIntoView({ block: 'nearest' });
      });
    }
  },
  mounted() {
    this.$nextTick(() => this.$refs.searchInput && this.$refs.searchInput.focus());
    this.load();
  },
  beforeUnmount() { if (this.timer) clearTimeout(this.timer); },
  methods: {
    async load() {
      this.loading = true;
      const [strat, reps] = await Promise.allSettled([
        listStrategies({ limit: SNAPSHOT_LIMIT }),
        fetchReportLibrary({ limit: SNAPSHOT_LIMIT })
      ]);
      this.items = buildCommandItems({
        strategies: strat.status === 'fulfilled' && strat.value ? strat.value.items || [] : [],
        reports: reps.status === 'fulfilled' && reps.value ? reps.value.items || [] : []
      });
      this.loading = false;
    },
    onKeydown(event) {
      if (event.key === 'ArrowDown') {
        event.preventDefault();
        this.selectedIndex = Math.min(this.selectedIndex + 1, Math.max(this.filtered.length - 1, 0));
      } else if (event.key === 'ArrowUp') {
        event.preventDefault();
        this.selectedIndex = Math.max(this.selectedIndex - 1, 0);
      } else if (event.key === 'Enter') {
        event.preventDefault();
        const item = this.filtered[this.selectedIndex];
        if (item) this.open(item);
      } else if (event.key === 'Escape') {
        event.preventDefault();
        this.$emit('close');
      }
    },
    open(item) {
      this.$router.push(item.path);
      this.$emit('close');
    },
    // hover 与键盘共用同一扁平序列（filtered）：不造第二套索引
    selectItem(item) {
      const idx = this.filtered.indexOf(item);
      if (idx !== -1) this.selectedIndex = idx;
    },
    // hint 仅展示中文化：'策略 · runnable'/'报告 · batch' 的尾 token 查字典，
    // 路由路径 hint 与未知值原样透传
    hintDisplay(item) {
      const sep = item.hint.indexOf('· ');
      if (sep === -1) return item.hint;
      const head = item.hint.slice(0, sep + 2);
      const token = item.hint.slice(sep + 2).trim();
      return head + (HINT_LABELS[token] || token);
    }
  }
};
</script>

<style>
.cp-mask {
  position: fixed;
  inset: 0;
  z-index: 1000;
  background: var(--overlay);
  display: flex;
  justify-content: center;
  align-items: flex-start;
  padding-top: 12vh;
}
.cp-panel {
  width: min(560px, 92vw);
  max-height: 60vh;
  display: flex;
  flex-direction: column;
  background: var(--surface);
  border: var(--rule-w) solid var(--rule);
}
.cp-input {
  border: 0;
  border-bottom: 1px solid var(--hairline);
  background: var(--surface);
  color: var(--ink);
  font-size: var(--fs-lead);
  font-family: var(--font-body);
  padding: var(--sp-3);
}
.cp-input:focus:not(:focus-visible) { outline: none; }
.cp-status { padding: var(--sp-3); font-size: var(--fs-body); color: var(--ink-3); }
.cp-list { overflow-y: auto; padding: var(--sp-2) 0; }
.cp-group {
  padding: var(--sp-1) var(--sp-3);
  font-size: var(--fs-meta);
  letter-spacing: 2px;
  color: var(--ink-3);
}
.cp-item {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: var(--sp-3);
  width: 100%;
  border: 0;
  background: transparent;
  color: var(--ink);
  font-size: var(--fs-body);
  text-align: left;
  padding: var(--sp-2) var(--sp-3);
  cursor: pointer;
}
.cp-item:hover, .cp-item.is-selected { background: var(--surface-2); }
.cp-item.is-selected { box-shadow: inset var(--rule-w) 0 0 var(--accent); font-weight: 700; }
.cp-label { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.cp-hint { font-size: var(--fs-meta); color: var(--ink-3); flex: 0 0 auto; }
</style>
