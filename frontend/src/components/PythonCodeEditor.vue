<template>
  <div class="python-editor" :style="editorStyle">
    <div class="editor-main">
      <div ref="lineNumbers" class="line-numbers" aria-hidden="true">
        <span v-for="line in lineCount" :key="`line-${line}`">{{ line }}</span>
      </div>

      <div class="editor-stack">
        <pre ref="highlight" class="highlight-layer" v-html="highlightedHtml"></pre>
        <textarea
          ref="textarea"
          :value="modelValue"
          class="editor-textarea"
          :class="{ 'is-readonly': readOnly }"
          :readonly="readOnly"
          spellcheck="false"
          @input="handleInput"
          @scroll="syncScroll"
          @keydown.tab.prevent="handleTab"
          @keydown.enter.prevent="handleEnter"
          @keydown.space="handleSpace"
        ></textarea>
      </div>
    </div>

    <!-- Completion Popup (lazy-loaded) -->
    <CompletionPopup
      v-if="completionPopupLoaded"
      :visible="showCompletion"
      :items="completionItems"
      :position="completionPosition"
      @select="insertCompletion"
      @close="hideCompletionPopup"
    />
  </div>
</template>

<script>
import { defineAsyncComponent } from 'vue';
import { useEditorFeatureFlags } from '@/composables/useEditorFeatureFlags';
import { sanitizeHtml } from '@/utils/sanitize';

const KEYWORDS = new Set([
  'False', 'None', 'True', 'and', 'as', 'assert', 'async', 'await', 'break', 'class', 'continue',
  'def', 'del', 'elif', 'else', 'except', 'finally', 'for', 'from', 'global', 'if', 'import',
  'in', 'is', 'lambda', 'nonlocal', 'not', 'or', 'pass', 'raise', 'return', 'try', 'while',
  'with', 'yield'
]);

const BUILTINS = new Set([
  'abs', 'all', 'any', 'bool', 'dict', 'enumerate', 'filter', 'float', 'int', 'len', 'list',
  'map', 'max', 'min', 'open', 'print', 'range', 'set', 'sorted', 'str', 'sum', 'tuple', 'zip', 'self'
]);

const TOKEN_REGEX = /("""[\s\S]*?"""|'''[\s\S]*?'''|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|#[^\n]*|\b[A-Za-z_][A-Za-z0-9_]*\b|\b\d+(?:\.\d+)?\b)/g;

function escapeHtml(text) {
  return text
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function classifyToken(token) {
  if (token.startsWith('#')) {
    return 'token-comment';
  }

  if (
    token.startsWith('"""') || token.startsWith("'''") ||
    token.startsWith('"') || token.startsWith("'")
  ) {
    return 'token-string';
  }

  if (/^\d/.test(token)) {
    return 'token-number';
  }

  if (KEYWORDS.has(token)) {
    return 'token-keyword';
  }

  if (BUILTINS.has(token)) {
    return 'token-builtin';
  }

  return '';
}

function renderHighlighted(code) {
  const source = code || '';
  TOKEN_REGEX.lastIndex = 0;
  let result = '';
  let lastIndex = 0;
  let match = TOKEN_REGEX.exec(source);

  while (match) {
    const token = match[0];
    const start = match.index;

    result += escapeHtml(source.slice(lastIndex, start));

    const tokenClass = classifyToken(token);
    if (tokenClass) {
      result += `<span class="${tokenClass}">${escapeHtml(token)}</span>`;
    } else {
      result += escapeHtml(token);
    }

    lastIndex = start + token.length;
    match = TOKEN_REGEX.exec(source);
  }

  result += escapeHtml(source.slice(lastIndex));

  TOKEN_REGEX.lastIndex = 0;
  return `${result}\n`;
}

export default {
  name: 'PythonCodeEditor',
  components: {
    CompletionPopup: defineAsyncComponent(() => import('./CompletionPopup.vue'))
  },
  props: {
    modelValue: {
      type: String,
      default: ''
    },
    minHeight: {
      type: Number,
      default: 360
    },
    readOnly: {
      type: Boolean,
      default: false
    }
  },
  emits: ['update:modelValue'],
  data() {
    return {
      featureFlags: null,
      performanceMonitor: null,
      autoIndent: null,
      codeCompletion: null,
      completionPopupLoaded: false,
      showCompletion: false,
      completionItems: [],
      completionPosition: { top: 0, left: 0 }
    };
  },
  computed: {
    lineCount() {
      return Math.max(1, (this.modelValue || '').split('\n').length);
    },
    highlightedHtml() {
      // renderHighlighted 已逐 token 转义；再过 sanitizeHtml 收口
      // （v-html 统一出口约定，span/class 均在 DOMPurify 默认白名单内）
      return sanitizeHtml(renderHighlighted(this.modelValue));
    },
    editorStyle() {
      return {
        '--editor-min-height': `${this.minHeight}px`
      };
    }
  },
  async mounted() {
    // Initialize feature flags
    this.featureFlags = useEditorFeatureFlags();

    // Lazy load performance monitoring if enabled
    if (this.featureFlags.isEnabled('performanceMonitoring')) {
      const { usePerformanceMonitor } = await import('@/composables/usePerformanceMonitor');
      this.performanceMonitor = usePerformanceMonitor();
    }

    // Lazy load auto-indent if enabled
    if (this.featureFlags.isEnabled('autoIndent')) {
      const { useAutoIndent } = await import('@/composables/useAutoIndent');
      this.autoIndent = useAutoIndent();
    }

    // Lazy load code completion if enabled
    if (this.featureFlags.isEnabled('codeCompletion')) {
      const { useCodeCompletion } = await import('@/composables/useCodeCompletion');
      this.codeCompletion = useCodeCompletion();
      this.completionPopupLoaded = true;
    }
  },
  methods: {
    handleInput(event) {
      if (this.readOnly) {
        return;
      }

      const startTime = performance.now();
      this.$emit('update:modelValue', event.target.value);

      // Record performance metric
      if (this.performanceMonitor) {
        const latency = performance.now() - startTime;
        this.performanceMonitor.recordMetric('inputLatency', latency);
      }

      // Trigger code completion
      if (this.codeCompletion && !this.readOnly) {
        const textarea = this.$refs.textarea;
        this.codeCompletion.triggerCompletion(
          event.target.value,
          textarea.selectionStart,
          (items) => {
            if (items.length > 0) {
              this.completionItems = items;
              this.updateCompletionPosition();
              this.showCompletion = true;
            } else {
              this.showCompletion = false;
            }
          }
        );
      }
    },
    syncScroll(event) {
      if (this.$refs.highlight) {
        this.$refs.highlight.scrollTop = event.target.scrollTop;
        this.$refs.highlight.scrollLeft = event.target.scrollLeft;
      }
      if (this.$refs.lineNumbers) {
        this.$refs.lineNumbers.scrollTop = event.target.scrollTop;
      }
    },
    handleTab(event) {
      if (this.readOnly) {
        return;
      }

      // If completion is showing, let it handle Tab
      if (this.showCompletion) {
        return;
      }

      const textarea = this.$refs.textarea;
      if (!textarea) {
        return;
      }

      // Use auto-indent if available
      if (this.autoIndent) {
        const result = this.autoIndent.handleTabKey(
          textarea,
          this.modelValue || '',
          event.shiftKey
        );

        if (result) {
          this.$emit('update:modelValue', result.value);
          this.$nextTick(() => {
            if (result.cursorPos !== undefined) {
              textarea.selectionStart = textarea.selectionEnd = result.cursorPos;
            } else if (result.selectionStart !== undefined) {
              textarea.selectionStart = result.selectionStart;
              textarea.selectionEnd = result.selectionEnd;
            }
          });
        }
      } else {
        // Fallback to simple tab insertion
        const start = textarea.selectionStart;
        const end = textarea.selectionEnd;
        const original = this.modelValue || '';
        const nextValue = `${original.slice(0, start)}    ${original.slice(end)}`;

        this.$emit('update:modelValue', nextValue);

        this.$nextTick(() => {
          textarea.selectionStart = textarea.selectionEnd = start + 4;
        });
      }
    },
    handleEnter() {
      if (this.readOnly) {
        return;
      }

      // If completion is showing, let it handle Enter
      if (this.showCompletion) {
        return;
      }

      const textarea = this.$refs.textarea;
      if (!textarea) {
        return;
      }

      // Use auto-indent if available
      if (this.autoIndent) {
        const result = this.autoIndent.handleEnterKey(textarea, this.modelValue || '');

        if (result) {
          this.$emit('update:modelValue', result.value);
          this.$nextTick(() => {
            textarea.selectionStart = textarea.selectionEnd = result.cursorPos;
          });
        }
      } else {
        // Fallback to simple newline
        const start = textarea.selectionStart;
        const end = textarea.selectionEnd;
        const original = this.modelValue || '';
        const nextValue = `${original.slice(0, start)}\n${original.slice(end)}`;

        this.$emit('update:modelValue', nextValue);

        this.$nextTick(() => {
          textarea.selectionStart = textarea.selectionEnd = start + 1;
        });
      }
    },
    handleSpace() {
      if (this.readOnly || !this.autoIndent) {
        return;
      }

      // Check for dedent keywords after space
      this.$nextTick(() => {
        const textarea = this.$refs.textarea;
        if (!textarea) {
          return;
        }

        const result = this.autoIndent.handleDedentKeyword(textarea, this.modelValue || '');
        if (result) {
          this.$emit('update:modelValue', result.value);
          this.$nextTick(() => {
            textarea.selectionStart = textarea.selectionEnd = result.cursorPos;
          });
        }
      });
    },
    updateCompletionPosition() {
      const textarea = this.$refs.textarea;
      if (!textarea) {
        return;
      }

      // Get cursor position in textarea
      const cursorPos = textarea.selectionStart;
      const textBeforeCursor = this.modelValue.substring(0, cursorPos);
      const lines = textBeforeCursor.split('\n');
      const currentLine = lines.length;
      const currentCol = lines[lines.length - 1].length;

      // Calculate pixel position (approximate)
      const lineHeight = 20.8; // From CSS
      const charWidth = 7.8; // Approximate monospace char width
      const padding = 12; // From CSS

      const rect = textarea.getBoundingClientRect();
      const top = rect.top + (currentLine - 1) * lineHeight + lineHeight + padding - textarea.scrollTop;
      const left = rect.left + currentCol * charWidth + padding + 48 - textarea.scrollLeft; // 48 = line numbers width

      this.completionPosition = { top, left };
    },
    insertCompletion(item) {
      if (!this.codeCompletion) {
        return;
      }

      const textarea = this.$refs.textarea;
      if (!textarea) {
        return;
      }

      const result = this.codeCompletion.insertCompletion(
        this.modelValue || '',
        textarea.selectionStart,
        item
      );

      this.$emit('update:modelValue', result.text);
      this.$nextTick(() => {
        textarea.selectionStart = textarea.selectionEnd = result.cursorPos;
        textarea.focus();
      });

      this.hideCompletionPopup();
    },
    hideCompletionPopup() {
      this.showCompletion = false;
      this.completionItems = [];
    }
  }
};
</script>

<style scoped>
.python-editor {
  border: 1px solid var(--hairline);
  border-radius: var(--radius-ctl);
  overflow: hidden;
  min-height: var(--editor-min-height);
  background: var(--surface);
}

/* 焦点态（计划 3 任务 7）：textarea 自带 outline:none，容器边框承接 focus 提示 */
.python-editor:focus-within {
  border-color: var(--accent);
}

.editor-main {
  display: flex;
  min-height: var(--editor-min-height);
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 13px;
  line-height: 1.6;
}

.line-numbers {
  width: 48px;
  background: var(--surface-2);
  border-right: 1px solid var(--hairline);
  padding: 12px 8px;
  overflow: hidden;
  text-align: right;
  color: var(--ink-3);
  user-select: none;
}

.line-numbers span {
  display: block;
  min-height: 20.8px;
}

.editor-stack {
  position: relative;
  flex: 1;
  min-height: var(--editor-min-height);
}

.highlight-layer,
.editor-textarea {
  margin: 0;
  padding: 12px;
  border: 0;
  width: 100%;
  height: 100%;
  min-height: var(--editor-min-height);
  font: inherit;
  line-height: inherit;
  letter-spacing: 0;
  tab-size: 4;
  white-space: pre;
  overflow: auto;
  box-sizing: border-box;
}

.highlight-layer {
  pointer-events: none;
  color: var(--ink);
  background: var(--surface);
}

.editor-textarea {
  position: absolute;
  inset: 0;
  resize: none;
  color: transparent;
  background: transparent;
  caret-color: var(--ink);
  z-index: 2;
  outline: none; /* focus-indicator: .python-editor:focus-within { border-color: var(--accent) } 容器边框承接焦点提示 */
}

.editor-textarea.is-readonly {
  caret-color: transparent;
}

/* 选区高亮：半透明蓝→surface-2 底；color 必须显式 ink——全局 ::selection 的
   surface 字色叠同族浅底会不可读（计划 3 任务 7） */
.editor-textarea::selection {
  background: var(--surface-2);
  color: var(--ink);
}

/* 语法角色（3C 裁决#7）：关键字 700 accent、字符串 gold 点缀、注释 ink-3；
   builtin/number 留灰（低频角色不夺版面），规则保留显式以存角色语义 */
:deep(.token-keyword) {
  color: var(--accent);
  font-weight: 700;
}

:deep(.token-builtin) {
  color: var(--ink);
}

:deep(.token-string) {
  color: var(--gold);
}

:deep(.token-number) {
  color: var(--ink);
}

:deep(.token-comment) {
  color: var(--ink-3);
  font-style: italic;
}
</style>
