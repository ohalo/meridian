<template>
  <header class="cmd-bar">
    <router-link class="cmd-back" :to="backTo">‹ BACK · 返回</router-link>
    <span class="cmd-divider" aria-hidden="true"></span>
    <span class="cmd-name" :title="displayNameLabel">{{ displayNameLabel }}</span>
    <!-- 引擎徽（统一模式 adapter.engine：rqalpha/jq，纯展示；'' 不渲染——stem 模式零变化） -->
    <span v-if="engine" class="cmd-chip cmd-engine" :title="`引擎：${engine}`">{{ engine }}</span>
    <span v-if="dirty" class="cmd-dirty"><span class="cmd-dirty-dot">●</span> 未保存</span>
    <span v-if="compileState === 'ok'" class="cmd-chip cmd-chip-ok">编译通过</span>
    <span v-if="compileState === 'fail'" class="cmd-chip cmd-chip-fail">编译失败</span>

    <div class="cmd-actions">
      <div class="cmd-group">
        <button class="btn btn-secondary btn-quiet" type="button" :disabled="!strategyId" @click="$emit('history')">历史回测</button>
        <!-- 改名钮可见性 = capabilities.can_rename（默认 true：stem 模式/旧后端零变化；语料链 false 隐藏） -->
        <button v-if="canRename" class="btn btn-secondary btn-quiet" type="button" :disabled="renaming || !strategyId" @click="$emit('rename')">
          {{ renaming ? '改名中...' : '修改策略名' }}
        </button>
        <button class="btn btn-secondary btn-quiet" type="button" :disabled="compiling || !strategyId" @click="$emit('compile')">
          {{ compiling ? '编译中...' : '编译调试' }}
        </button>
      </div>
      <div class="cmd-group">
        <button class="btn btn-secondary" type="button" :disabled="saving" @click="$emit('save')">
          {{ saving ? '保存中...' : '保存' }}
        </button>
        <button class="btn btn-primary btn-run" type="button" :disabled="!strategyId" @click="$emit('run')">运行回测</button>
      </div>
    </div>
  </header>
</template>

<script>
/* 子午 Meridian · 命令条（IDE 工作台语法，替换旧文档大标题头）。
   文案/禁用逻辑逐字基准：HEAD StrategyEditor.vue 按钮区（历史/改名/编译空 strategyId 禁用 + 改名/编译/保存三元文案）。 */
export default {
  name: 'CommandBar',
  props: {
    strategyId: { type: String, default: '' },
    // 显示名（统一模式登记表 name 列；stem 模式为空时回退 strategyId）
    displayName: { type: String, default: '' },
    saving: { type: Boolean, default: false },
    renaming: { type: Boolean, default: false },
    compiling: { type: Boolean, default: false },
    dirty: { type: Boolean, default: false },
    // '' | 'ok' | 'fail'：'' 不渲染编译状态片
    compileState: { type: String, default: '' },
    // 引擎徽（统一模式 adapter.engine，如 'rqalpha'/'jq'；纯展示，'' 不渲染）
    engine: { type: String, default: '' },
    // 改名钮可见性 = capabilities.can_rename（默认 true，隐藏仅当显式 false）
    canRename: { type: Boolean, default: true },
    backTo: { type: String, default: '/strategies' }
  },
  emits: ['history', 'rename', 'compile', 'save', 'run'],
  computed: {
    displayNameLabel() {
      const name = String(this.displayName || '').trim();
      return name || this.strategyId || '-';
    }
  }
};
</script>

<style scoped>
.cmd-bar {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: var(--sp-2);
  padding: 10px 16px;
  border-bottom: 2px solid var(--rule);
}

/* 返回链接：eyebrow 排印方言（ReportLibrary .sec-eyebrow 同源） */
.cmd-back {
  font-family: var(--font-mono);
  font-size: 10px;
  letter-spacing: 0.18em;
  text-transform: uppercase;
  color: var(--ink-3);
  text-decoration: none;
  white-space: nowrap;
}
.cmd-back:hover { color: var(--accent); }

/* 竖 hairline 分隔 */
.cmd-divider {
  width: 1px;
  height: 16px;
  background: var(--hairline);
  align-self: center;
}

.cmd-name {
  font-size: 16px;
  font-weight: 600;
  color: var(--ink);
  max-width: 320px;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

/* dirty 徽：● 用 accent，文案 ink-2 */
.cmd-dirty {
  font-family: var(--font-mono);
  font-size: 10px;
  color: var(--ink-2);
  white-space: nowrap;
}
.cmd-dirty-dot { color: var(--accent); }

/* 编译状态片（mono 10px 徽）。tokens.css 无成功色令牌（旧成功色名属全库禁现名单），
   ok 走 ink-2 + hairline 边框方案；fail 用正典失败令牌 --danger。 */
.cmd-chip {
  font-family: var(--font-mono);
  font-size: 10px;
  padding: 2px 6px;
  border: 1px solid var(--hairline);
  color: var(--ink-2);
  white-space: nowrap;
}
.cmd-chip-fail { color: var(--danger); border-color: var(--danger); }

/* 引擎徽：chip 基语法 + mono 大写字距（eyebrow 方言），与编译状态片同排不同义 */
.cmd-engine {
  text-transform: uppercase;
  letter-spacing: 0.08em;
  color: var(--ink);
}

.cmd-actions {
  margin-left: auto;
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--sp-3);
}
.cmd-group {
  display: inline-flex;
  align-items: center;
  gap: var(--sp-2);
}

/* 按钮语法（正典逐字；btn-quiet 依正典顺序居 .btn-secondary 后） */
.btn {
  border: 1px solid var(--hairline);
  background: var(--surface);
  color: var(--ink);
  padding: 6px 12px;
  border-radius: var(--radius-ctl);
  cursor: pointer;
  font-size: 12px;
  font-weight: 500;
  transition: background-color 0.15s ease, border-color 0.15s ease, color 0.15s ease;
}

.btn:hover:not(:disabled) {
  border-color: var(--ink-3);
  background: var(--surface-2);
}

.btn:active:not(:disabled) {
  background: var(--surface-2);
}

.btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.btn-primary {
  background: var(--accent);
  color: var(--on-accent);
  border-color: var(--accent);
}

.btn-primary:hover:not(:disabled) {
  background: var(--accent-hover);
  border-color: var(--accent-hover);
}

.btn-secondary {
  background: var(--surface);
}

/* 次操作降档：透明底+hairline，hover 走 accent 语法（与 .btn-secondary 基语法一致，仅默认更静） */
.btn-quiet { background: transparent; border-color: var(--hairline); }
.btn-quiet:hover:not(:disabled) { border-color: var(--accent); color: var(--accent); }

/* 运行主钮：沿用 HEAD 的宽度强调；旧 12px 圆角/加大内边距属旧设计语，弃用以守 --radius-ctl 纪律 */
.btn-run {
  min-width: 110px;
}
</style>
