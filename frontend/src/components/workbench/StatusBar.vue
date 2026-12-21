<template>
  <div class="status-bar">
    <!-- 左段：引擎 · 框架 · 代码量（条件段以 v-if 拼接，避免悬空 ·） -->
    <div class="sb-left">引擎 {{ engine }} · {{ framework }}<span v-if="codeSizeText"> · {{ codeSizeText }}</span><span v-if="loading"> · 加载中</span></div>
    <!-- 右段：dirty 优先于 savedAt；RUN 段仅在有前文时以 · 分隔（同样避免悬空分隔符） -->
    <div class="sb-right">
      <span v-if="dirty" class="sb-dirty"><span class="sb-dot">●</span> 未保存</span>
      <span v-else-if="savedAt">已保存 {{ savedAt }}</span>
      <span v-if="lastRunId"><span v-if="dirty || savedAt" class="sb-split"> · </span>RUN {{ lastRunId }}</span>
    </div>
  </div>
</template>

<script>
/* 工作台底部状态栏：纯展示（无 emits、无 slots），文案与状态全部由 props 注入 */
export default {
  name: 'StatusBar',
  props: {
    engine: { type: String, default: 'Python' },
    framework: { type: String, default: 'RQAlpha' },
    codeSizeText: { type: String, default: '' },
    lastRunId: { type: String, default: '' },
    loading: { type: Boolean, default: false },
    dirty: { type: Boolean, default: false },
    // 'HH:mm' 或 ''（空 = 从未保存过，不渲染「已保存」段）
    savedAt: { type: String, default: '' }
  }
};
</script>

<style scoped>
/* mono 小字方言 = ReportLibrary .sec-eyebrow 同族（monospace / 10px=--fs-meta / ink-3）；
   颜色全走 v2 令牌，禁裸 hex */
.status-bar {
  display: flex; justify-content: space-between; align-items: baseline;
  padding: 6px 16px;
  gap: var(--sp-3);
  border-top: 1px solid var(--hairline);
  font-family: var(--font-mono);
  font-size: var(--fs-meta);
  color: var(--ink-3);
}

.sb-left, .sb-right { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.sb-right { text-align: right; }

/* 未保存脏点 ● 走 accent；「未保存」文字保持 ink-3 */
.sb-dot { color: var(--accent); }
</style>