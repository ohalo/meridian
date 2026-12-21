<template>
  <header class="masthead">
    <button class="brand" type="button" @click="$router.push('/')">
      <span class="brand-cn">子午</span>
      <span class="brand-en">MERIDIAN</span>
      <span class="brand-sub">量化研究台</span>
    </button>

    <nav class="mast-nav" aria-label="板块导航">
      <router-link
        v-for="section in sections"
        :key="section.id"
        :to="section.path"
        class="mast-link"
        :class="{ 'is-active': section.id === activeId }"
        :aria-current="section.id === activeId ? 'page' : undefined"
      >{{ section.label }}</router-link>
    </nav>

    <div v-if="subLinks.length" class="mast-sub">
      <!-- aria-current 用 'true' 而非 'page'：板块链接已占 'page'，子页签用 'true' 表从属层级，勿"修正"为 page -->
      <router-link
        v-for="sub in subLinks"
        :key="sub.id"
        :to="sub.path"
        class="mast-sublink"
        :class="{ 'is-current': isSubCurrent(sub.path) }"
        :aria-current="isSubCurrent(sub.path) ? 'true' : undefined"
      >{{ sub.label }}</router-link>
    </div>

    <div class="mast-tools">
      <button class="tool-chip palette-chip" type="button" aria-label="打开命令面板" @click="$emit('open-palette')">{{ modKeyLabel }}</button>
      <button class="tool-chip theme-toggle" type="button" :aria-label="`主题模式：${modeLabel}，点击循环切换`" @click="cycleTheme()">
        <span class="theme-glyph" aria-hidden="true">{{ modeGlyph }}</span>
        <span>{{ modeLabel }}</span>
      </button>
    </div>
  </header>
</template>

<script>
import { SECTIONS, SUB_SECTIONS, activeSectionId } from '@/lib/navSections';
import { useTheme } from '@/theme/useTheme';

export default {
  name: 'MastHead',
  emits: ['open-palette'],
  setup() {
    const { mode, cycle } = useTheme();
    return { sections: SECTIONS, mode, cycleTheme: cycle };
  },
  computed: {
    activeId() { return activeSectionId(this.$route.path); },
    subLinks() { return SUB_SECTIONS[this.activeId] || []; },
    modeGlyph() {
      if (this.mode === 'day') return '☀';
      if (this.mode === 'night') return '☾';
      return '◐';
    },
    modeLabel() {
      if (this.mode === 'day') return '白昼';
      if (this.mode === 'night') return '黑夜';
      return '自动';
    },
    // 面板快捷键徽标平台感知（计划 2 台账 6a）：Apple 系显 ⌘，其余平台显 Ctrl
    modKeyLabel() {
      const p = (typeof navigator !== 'undefined' && navigator.platform) || '';
      return /Mac|iPhone|iPad|iPod/.test(p) ? '⌘K' : 'Ctrl K';
    }
  },
  methods: {
    isSubCurrent(path) {
      const current = String(this.$route.path || '');
      return current === path || current.startsWith(`${path}/`);
    }
  }
};
</script>

<style>
.masthead {
  position: sticky;
  top: 0;
  z-index: 120;
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  column-gap: var(--sp-4);
  row-gap: var(--sp-1);
  padding: var(--sp-2) var(--sp-3);
  /* 报头定高（计划 3 台账 9）：页面 calc(100vh - var(--mast-h)) 的偏移常量 */
  height: var(--mast-h);
  box-sizing: border-box;
  background: var(--surface);
  border-bottom: var(--rule-w) solid var(--rule);
}
/* 带子页签行的板块（回测/研究）整体定高 = --mast-tabs-h，子页签行不被定高裁切。
   回退记档：老浏览器无 :has() 时保持 --mast-h(54px)、子页签行溢出可见——本地现代浏览器环境接受此回退 */
.masthead:has(.mast-sub) {
  height: var(--mast-tabs-h);
}
.mast-sub {
  flex: 0 0 100%;
  order: 3;
  display: flex;
  gap: var(--sp-3);
  border-top: 1px solid var(--hairline);
  padding-top: var(--sp-1);
}
.mast-sublink {
  font-size: var(--fs-meta);
  color: var(--ink-3);
  text-decoration: none;
}
.mast-sublink:hover { color: var(--accent); }
.mast-sublink.is-current { color: var(--accent); font-weight: 700; }
.brand {
  border: 0;
  background: transparent;
  cursor: pointer;
  padding: 0;
  display: inline-flex;
  align-items: baseline;
  gap: var(--sp-2);
  color: var(--ink);
}
.brand-cn { font-family: var(--font-display); font-size: var(--fs-title); font-weight: 700; letter-spacing: 2px; }
.brand-en { font-size: var(--fs-meta); font-weight: 700; letter-spacing: 3px; color: var(--ink-2); }
.brand-sub { font-size: var(--fs-meta); color: var(--ink-3); }
/* 记档：overflow-x auto——经典滚动条平台（Windows）滚动条会占行盒高、影响定高预算，跨 Windows 时需处理 */
.mast-nav { flex: 1; display: flex; align-items: baseline; gap: var(--sp-3); overflow-x: auto; }
.mast-link {
  position: relative;
  white-space: nowrap;
  text-decoration: none;
  font-size: var(--fs-body);
  color: var(--ink-2);
  padding: var(--sp-1) 0;
}
.mast-link:hover { color: var(--accent); }
.mast-link.is-active { color: var(--accent); font-weight: 700; }
.mast-link.is-active::after {
  content: '';
  position: absolute;
  left: 0;
  right: 0;
  bottom: -3px;
  height: var(--rule-w);
  background: var(--accent);
}
.mast-tools { display: inline-flex; align-items: center; gap: var(--sp-2); }
.tool-chip {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  border: 1px solid var(--hairline);
  background: var(--surface);
  color: var(--ink-2);
  font-size: var(--fs-meta);
  padding: 3px 8px;
  cursor: pointer;
}
.tool-chip:hover { color: var(--accent); border-color: var(--ink-3); }
.theme-glyph { font-size: var(--fs-body); line-height: 1; }
@media (max-width: 900px) {
  .brand-sub, .brand-en { display: none; }
  .masthead { gap: var(--sp-3); }
}
</style>
