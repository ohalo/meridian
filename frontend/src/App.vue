<template>
  <div class="app-shell">
    <MastHead @open-palette="openPalette" />
    <main class="app-main">
      <ResearchNotebook v-show="isResearchWorkbenchRoute" />
      <router-view v-if="!isResearchWorkbenchRoute" />
    </main>
    <CommandPalette v-if="paletteOpen" :show="true" @close="closePalette" />
  </div>
</template>

<script>
import MastHead from '@/components/MastHead.vue';
import CommandPalette from '@/components/CommandPalette.vue';
import ResearchNotebook from '@/pages/ResearchNotebook.vue';

export default {
  name: 'App',
  components: { MastHead, CommandPalette, ResearchNotebook },
  data() {
    return { paletteOpen: false };
  },
  computed: {
    isResearchWorkbenchRoute() {
      return String(this.$route.path || '') === '/research';
    }
  },
  mounted() {
    document.addEventListener('keydown', this.onGlobalKeydown);
  },
  beforeUnmount() {
    document.removeEventListener('keydown', this.onGlobalKeydown);
  },
  methods: {
    // 开启路径唯一收口：徽标 emit 与 ⌘K 都先记焦点，closePalette 才能还原。
    openPalette() {
      this.lastFocused = document.activeElement;
      this.paletteOpen = true;
    },
    onGlobalKeydown(event) {
      // 长按自动重复会造成面板高频开合 + 每次重载双 API；Alt 组合（Ctrl+Alt+K 等）不该命中；
      // 中文 IME 组合期（拼音选候选）同样不该误触。
      if (event.repeat || event.altKey || event.isComposing) return;
      if ((event.metaKey || event.ctrlKey) && String(event.key).toLowerCase() === 'k') {
        event.preventDefault();
        if (this.paletteOpen) {
          this.closePalette();
        } else {
          this.openPalette();
        }
      }
    },
    // 关闭路径唯一收口：Esc / 遮罩 / 跳转的 emit close 与 ⌘K 再次 toggle 都走这里。
    closePalette() {
      this.paletteOpen = false;
      this.$nextTick(() => {
        const el = this.lastFocused;
        if (el && el.focus) el.focus();
        this.lastFocused = null;
      });
    }
  }
};
</script>

<style>
.app-shell {
  min-height: 100vh;
  display: flex;
  flex-direction: column;
}
.app-main {
  flex: 1;
  min-width: 0;
  padding: var(--sp-3);
  display: flex;
  flex-direction: column;
}
/* 版式宽度收口（全站缺陷修，非补丁）：.app-main 是纵向 flex，cross 轴＝水平。
   页面根普遍写 `max-width: var(--page-max); margin: 0 auto`，而 cross 轴上的
   auto 外边距会让 flex item 放弃 align-items: stretch、退化成按 max-content 取宽
   ——于是版面宽度由「当前加载进来的内容有多宽」决定：收起运行时间线（980px 定宽
   表格撤场）整页塌成 576px 窄带并居中；报告页切 tab / 异步数据先后到达时在 729
   与 1568 之间跳。显式 width:100% 恢复版式意图：占满可用宽 → 由 --page-max 封顶
   → 剩余额度交回 margin auto 居中，宽度自此与内容无关。 */
.app-main > * {
  width: 100%;
  min-width: 0;
}
@media (max-width: 900px) {
  .app-main { padding: var(--sp-2); }
}
</style>
