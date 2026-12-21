<template>
  <div
    v-if="visible && items.length > 0"
    ref="popup"
    class="completion-popup"
    :style="popupStyle"
    role="listbox"
    aria-label="Code completion suggestions"
  >
    <div
      v-for="(item, index) in items"
      :key="item.name"
      class="completion-item"
      :class="{ 'is-selected': index === selectedIndex }"
      role="option"
      :aria-selected="index === selectedIndex"
      @click="selectItem(index)"
      @mouseenter="selectedIndex = index"
    >
      <span class="item-icon" :class="`icon-${item.type}`">{{ getIcon(item.type) }}</span>
      <span class="item-name">{{ item.name }}</span>
      <span class="item-source">{{ item.source }}</span>
    </div>
  </div>
</template>

<script>
export default {
  name: 'CompletionPopup',
  props: {
    visible: {
      type: Boolean,
      default: false
    },
    items: {
      type: Array,
      default: () => []
    },
    position: {
      type: Object,
      default: () => ({ top: 0, left: 0 })
    }
  },
  emits: ['select', 'close'],
  data() {
    return {
      selectedIndex: 0
    };
  },
  computed: {
    popupStyle() {
      return {
        top: `${this.position.top}px`,
        left: `${this.position.left}px`
      };
    }
  },
  watch: {
    visible(newVal) {
      if (newVal) {
        this.selectedIndex = 0;
        this.$nextTick(() => {
          document.addEventListener('keydown', this.handleKeydown);
          document.addEventListener('click', this.handleClickOutside);
        });
      } else {
        document.removeEventListener('keydown', this.handleKeydown);
        document.removeEventListener('click', this.handleClickOutside);
      }
    },
    items() {
      this.selectedIndex = 0;
    }
  },
  beforeUnmount() {
    document.removeEventListener('keydown', this.handleKeydown);
    document.removeEventListener('click', this.handleClickOutside);
  },
  methods: {
    getIcon(type) {
      const icons = {
        rqalpha: '📦',
        keyword: '🔑',
        builtin: '⚙️'
      };
      return icons[type] || '•';
    },
    selectItem(index) {
      this.$emit('select', this.items[index]);
    },
    handleKeydown(event) {
      if (!this.visible) return;

      switch (event.key) {
        case 'ArrowDown':
          event.preventDefault();
          this.selectedIndex = Math.min(this.selectedIndex + 1, this.items.length - 1);
          this.scrollToSelected();
          break;
        case 'ArrowUp':
          event.preventDefault();
          this.selectedIndex = Math.max(this.selectedIndex - 1, 0);
          this.scrollToSelected();
          break;
        case 'Enter':
        case 'Tab':
          event.preventDefault();
          this.selectItem(this.selectedIndex);
          break;
        case 'Escape':
          event.preventDefault();
          this.$emit('close');
          break;
      }
    },
    handleClickOutside(event) {
      if (this.$refs.popup && !this.$refs.popup.contains(event.target)) {
        this.$emit('close');
      }
    },
    scrollToSelected() {
      this.$nextTick(() => {
        const popup = this.$refs.popup;
        if (!popup) return;

        const items = popup.querySelectorAll('.completion-item');
        const selectedItem = items[this.selectedIndex];
        if (!selectedItem) return;

        const popupRect = popup.getBoundingClientRect();
        const itemRect = selectedItem.getBoundingClientRect();

        if (itemRect.bottom > popupRect.bottom) {
          selectedItem.scrollIntoView({ block: 'nearest' });
        } else if (itemRect.top < popupRect.top) {
          selectedItem.scrollIntoView({ block: 'nearest' });
        }
      });
    }
  }
};
</script>

<style scoped>
/* 浮层（计划 3 任务 7）：surface 底 + rule 描边承载悬浮感（阴影已删；3C 裁决 #3 框色统一 --rule） */
.completion-popup {
  position: fixed;
  z-index: 9999;
  background: var(--surface);
  border: 1px solid var(--rule);
  border-radius: var(--radius-ctl);
  max-width: 400px;
  max-height: 300px;
  overflow-y: auto;
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 13px;
}

.completion-item {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 6px 12px;
  cursor: pointer;
  transition: background-color 0.15s ease;
}

.completion-item:hover {
  background: var(--surface-2);
}

/* 选中行底 = accent-soft（3C-3 v2 选中语义）；hover 保持 surface-2——mouseenter 即同步 selectedIndex，二者恒共现 */
.completion-item.is-selected {
  background: var(--accent-soft);
}

.item-icon {
  flex-shrink: 0;
  width: 20px;
  text-align: center;
  font-size: 14px;
}

.item-name {
  flex: 1;
  font-weight: 500;
  color: var(--ink);
}

/* 打磨⑦：选中 = 字重 700（此项对齐 CommandPalette）；选中线索 = accent-soft 底差——CP 语法系 surface-2 底+accent 侧条，两器不同构 */
.completion-item.is-selected .item-name {
  font-weight: 700;
}

.item-source {
  flex-shrink: 0;
  font-size: 11px;
  color: var(--ink-3);
  padding: 2px 6px;
  background: var(--surface-2);
  border-radius: var(--radius-ctl);
}

/* Scrollbar styling */
.completion-popup::-webkit-scrollbar {
  width: 8px;
}

.completion-popup::-webkit-scrollbar-track {
  background: transparent;
}

.completion-popup::-webkit-scrollbar-thumb {
  background: var(--hairline);
  border-radius: var(--radius-ctl);
}

.completion-popup::-webkit-scrollbar-thumb:hover {
  background: var(--ink-3);
}
</style>
