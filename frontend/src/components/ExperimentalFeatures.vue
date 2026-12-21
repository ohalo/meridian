<template>
  <div class="init-page">
    <div class="init-card">
      <div class="system-brand">
        <svg
          class="system-logo"
          viewBox="0 0 64 64"
          fill="none"
          role="img"
          aria-label="子午 Meridian logo"
        >
          <circle cx="32" cy="32" r="24" stroke="currentColor" stroke-width="6" />
          <path d="M32 8a24 24 0 0 1 0 48z" fill="currentColor" />
        </svg>
        <span class="system-name">子午 MERIDIAN</span>
      </div>

      <div class="init-title" role="status">系统初始化中</div>
      <p class="init-message">
        系统首次启动，RQAlpha 行情数据下载中，请稍后...
      </p>

      <!-- W3-D 新增：三态向导步条（bundle 检查 → 下载 → 就绪）。
           状态全部由既有 data 派生（computed，纯呈现）：无信号时明说
           「等待响应」，连败/失败时落「状态未知/中断」——bundle-status
           实测可 25s 不返，步条绝不停留在假进行中，也不误报成功。 -->
      <ol class="init-steps" aria-label="初始化步骤">
        <li
          v-for="step in stepStates"
          :key="step.label"
          class="init-step"
          :class="'state-' + step.state"
        >
          <span class="step-index">{{ step.index }}</span>
          <span class="step-label">{{ step.label }}</span>
          <span class="step-state">{{ step.note }}</span>
        </li>
      </ol>

      <p v-if="bundleProgressText" class="init-progress" :class="{ error: bundleFailed }">
        {{ bundleProgressText }}
      </p>
      <p v-else class="init-progress muted">
        正在获取下载进度...
      </p>
      <!-- W3-D 新增：轮询实况元信息行（慢/挂时的诚实呈现，不造进度） -->
      <p class="init-meta">{{ pollMeta }}</p>
      <div class="init-tip">
        请保持页面开启，下载完成后会自动进入系统。
      </div>
    </div>
  </div>
</template>

<script>
import { markInitReady } from '@/lib/initStatus';
import { fetchBundleStatus, isBundleReady } from '@/api/system';

// 系统初始化引导页（原登录页）。单人本地系统免登录
// （后端 AUTH_ENABLED 默认关）：登录表单/凭据/token 已全部移除，
// 本组件只保留首次启动的 RQAlpha 行情 bundle 下载进度展示——
// bundle 就绪后自动跳转概览头版，未就绪时轮询进度。
export default {
  name: 'SystemInit',
  data() {
    return {
      bundleProgressText: '',
      bundlePollTimer: null,
      bundlePollFailures: 0,
      bundleFailed: false,
      // 卸载守卫：用户在 '/' 点导航离开后，在途 getBundleStatus 的迟到
      // 响应不得再驱动 $router.replace（否则把用户拽回总览）
      unmounted: false
    };
  },
  computed: {
    // W3-D 三态步条（纯呈现层，零方法体改动）：状态词全部由既有 data 派生。
    // fetch-连败（>=3）与后端 status:'failed' 的区分锚在 bundlePollFailures>=3：
    // 前者对 bundle 真实状态一无所知（unknown），后者后端明言下载失败（halted）。
    stepStates() {
      const text = this.bundleProgressText || '';
      if (this.bundleFailed && this.bundlePollFailures >= 3) {
        return [
          { index: '01', label: 'bundle 检查', state: 'unknown', note: '状态未知' },
          { index: '02', label: '行情下载', state: 'unknown', note: '状态未知' },
          { index: '03', label: '就绪', state: 'pending', note: '未开始' }
        ];
      }
      if (this.bundleFailed) {
        return [
          { index: '01', label: 'bundle 检查', state: 'done', note: '未完成' },
          { index: '02', label: '行情下载', state: 'halted', note: '下载失败' },
          { index: '03', label: '就绪', state: 'pending', note: '未开始' }
        ];
      }
      if (!text.trim()) {
        return [
          { index: '01', label: 'bundle 检查', state: 'active', note: '等待响应' },
          { index: '02', label: '行情下载', state: 'pending', note: '未开始' },
          { index: '03', label: '就绪', state: 'pending', note: '未开始' }
        ];
      }
      const extracting = text.includes('解压');
      return [
        { index: '01', label: 'bundle 检查', state: 'done', note: '未就绪' },
        { index: '02', label: '行情下载', state: 'active', note: extracting ? '解压中' : '进行中' },
        { index: '03', label: '就绪', state: 'pending', note: '未开始' }
      ];
    },
    // 轮询实况（诚实元信息）：零值降静——失败计数为 0 时不渲染计数段。
    pollMeta() {
      if (this.bundleFailed) {
        return this.bundlePollFailures >= 3
          ? '轮询已停止 · 状态接口连续不可达'
          : '轮询已停止';
      }
      const fails = this.bundlePollFailures > 0 ? ` · 本轮连续失败 ${this.bundlePollFailures} 次` : '';
      return this.bundlePollTimer ? `进度轮询进行中${fails}` : '等待状态接口首次响应';
    }
  },
  mounted() {
    this.checkBundleAndEnter();
  },
  beforeUnmount() {
    this.unmounted = true;
    this.stopBundlePolling();
  },
  methods: {
    async checkBundleAndEnter() {
      try {
        const payload = await this.getBundleStatus();
        if (this.unmounted) return;
        if (isBundleReady(payload)) {
          markInitReady();
          await this.$router.replace({ name: 'overview-home' });
          return;
        }
        this.startBundlePolling();
      } catch (err) {
        if (this.unmounted) return;
        // 状态接口暂不可达：仍开始轮询（连续失败会自动停止并留本页）
        this.startBundlePolling();
      }
    },
    startBundlePolling() {
      this.stopBundlePolling();
      this.bundlePollFailures = 0;
      this.bundleFailed = false;
      this.fetchBundleProgress();
      this.bundlePollTimer = setInterval(() => {
        this.fetchBundleProgress();
      }, 1000);
    },
    stopBundlePolling() {
      if (this.bundlePollTimer) {
        clearInterval(this.bundlePollTimer);
        this.bundlePollTimer = null;
      }
    },
    formatBytes(value) {
      if (!Number.isFinite(value) || value < 0) return '';
      const units = ['B', 'KB', 'MB', 'GB', 'TB'];
      let size = value;
      let unitIndex = 0;
      while (size >= 1024 && unitIndex < units.length - 1) {
        size /= 1024;
        unitIndex += 1;
      }
      return `${size.toFixed(size >= 10 || unitIndex === 0 ? 0 : 1)} ${units[unitIndex]}`;
    },
    async fetchBundleProgress() {
      try {
        const payload = await this.getBundleStatus();
        if (this.unmounted) return;
        // 成功即清零——"连续失败"语义与下方 >=3 停止逻辑对齐
        // （原累计计数：下载期间零星 3 次超时即永久停轮询，页面假死）
        this.bundlePollFailures = 0;
        const progress = payload.progress || {};
        const percent = Number(progress.percent);
        const downloaded = Number(progress.downloaded_bytes);
        const total = Number(progress.total_bytes);
        const extracted = Number(progress.extracted_bytes);
        if (payload.status === 'failed') {
          this.bundleProgressText = payload.message || '行情数据下载失败，请检查网络后重试。';
          this.bundleFailed = true;
          this.stopBundlePolling();
          return;
        }

        if (typeof payload.message === 'string' && payload.message.trim() === 'bundle extracting') {
          if (Number.isFinite(extracted) && extracted > 0) {
            this.bundleProgressText = `下载完成，正在解压中...（已解压 ${this.formatBytes(extracted)}）`;
          } else {
            this.bundleProgressText = '下载完成，正在解压中...';
          }
        } else if (Number.isFinite(percent)) {
          if (Number.isFinite(downloaded) && Number.isFinite(total) && total > 0) {
            this.bundleProgressText = `下载进度：${percent.toFixed(1)}%（${this.formatBytes(downloaded)} / ${this.formatBytes(total)}）`;
          } else if (Number.isFinite(total) && total > 0) {
            this.bundleProgressText = `下载进度：${percent.toFixed(1)}%（总计 ${this.formatBytes(total)}）`;
          } else {
            this.bundleProgressText = `下载进度：${percent.toFixed(1)}%`;
          }
        } else if (Number.isFinite(downloaded) && Number.isFinite(total) && total > 0) {
          this.bundleProgressText = `已下载 ${this.formatBytes(downloaded)} / ${this.formatBytes(total)}`;
        } else if (Number.isFinite(downloaded) && downloaded > 0) {
          this.bundleProgressText = `已下载 ${this.formatBytes(downloaded)}`;
        } else if (typeof payload.message === 'string' && payload.message.trim()) {
          this.bundleProgressText = payload.message.trim();
        } else {
          this.bundleProgressText = '';
        }
        if (isBundleReady(payload)) {
          this.stopBundlePolling();
          markInitReady();
          await this.$router.replace({ name: 'overview-home' });
        }
      } catch (err) {
        if (this.unmounted) return;
        this.bundlePollFailures += 1;
        if (this.bundlePollFailures >= 3) {
          this.stopBundlePolling();
          this.bundleProgressText = '下载进度获取失败，请检查后端服务后刷新重试。';
          this.bundleFailed = true;
        }
      }
    },
    async getBundleStatus() {
      // 端点归位 @/api/system（timeout 5000 同体）；`|| {}` 保留原空响应兜底形状
      return (await fetchBundleStatus()) || {};
    }
  }
};
</script>

<style scoped>
.init-page {
  /* 报头派生：64px 旧报头项 → --mast-h；-32px 为 app-main 上下 padding 预算保留 */
  min-height: calc(100vh - var(--mast-h) - 32px);
  display: flex;
  align-items: center;
  justify-content: center;
  flex-direction: column;
  gap: 24px;
  max-width: var(--page-max);
  margin: 0 auto;
}

.init-card {
  width: 100%;
  max-width: 420px;
  background: var(--surface);
  border-radius: var(--radius-ctl);
  border: 1px solid var(--hairline);
  padding: 32px;
  text-align: center;
}

.system-brand {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 20px;
  color: var(--ink);
  font-size: 14px;
  font-weight: 700;
}

.system-logo {
  width: 36px;
  height: 36px;
  display: block;
}

.system-name {
  font-family: var(--font-display);
  font-size: 18px;
  letter-spacing: 0.3px;
}

/* 页题骨架（font-display + fs-title + 700）；.init-icon 死规则连同 init-spin
   已删——模板无该元素（登录页时代残骸），其色值无可映射载体 */
.init-title {
  font-family: var(--font-display);
  font-size: var(--fs-title);
  font-weight: 700;
  color: var(--ink);
  margin-bottom: 8px;
}

.init-message {
  color: var(--ink);
  font-size: 14px;
  line-height: 1.6;
  margin-bottom: 8px;
}

.init-progress {
  color: var(--ink);
  font-size: 13px;
  margin: 0;
}

.init-progress.muted {
  color: var(--ink-2);
}

/* M-7 错误族纪律（正典=StrategyBatchDetail .inline-error）：danger + ✕ 前缀 */
.init-progress.error { color: var(--danger); font-weight: 700; }
.init-progress.error::before { content: '✕ '; }

/* W3-D 三态步条：编辑式行排版（mono 序号左 / 步骤名 / 状态词右），
   行间 hairline、顶部 2px rule；零值降静（pending=ink-3 400），
   只有真在发生的步承重（active=ink+accent）。 */
.init-steps {
  list-style: none;
  margin: 0 0 var(--sp-3);
  padding: 0;
  text-align: left;
  border-top: var(--rule-w) solid var(--rule);
}

.init-step {
  display: flex;
  align-items: baseline;
  gap: var(--sp-2);
  padding: var(--sp-2) 0;
  border-bottom: 1px solid var(--hairline);
}

.step-index {
  font-family: var(--font-mono);
  font-size: var(--fs-meta);
  letter-spacing: 0.12em;
  color: var(--ink-3);
}

.step-label {
  font-size: var(--fs-body);
  color: var(--ink-2);
}

.step-state {
  margin-left: auto;
  font-size: var(--fs-body);
  font-weight: 400;
  color: var(--ink-3);
}

.init-step.state-active .step-label { color: var(--ink); font-weight: 600; }
.init-step.state-active .step-state { color: var(--accent); font-weight: 600; }
.init-step.state-done .step-state { color: var(--ink-2); }
.init-step.state-done .step-state::before { content: '✓ '; }
.init-step.state-halted .step-state { color: var(--danger); font-weight: 600; }
.init-step.state-halted .step-state::before { content: '✕ '; }
.init-step.state-unknown .step-state { color: var(--warn); font-weight: 600; }

/* 轮询实况元信息行：mono 静字，慢/挂时给出诚实状态而非假进度 */
.init-meta {
  margin: var(--sp-2) 0 0;
  font-family: var(--font-mono);
  font-size: var(--fs-meta);
  letter-spacing: 0.08em;
  color: var(--ink-3);
}

.init-tip {
  margin-top: 14px;
  padding: 10px 12px;
  border-radius: var(--radius-ctl);
  background: var(--surface-2);
  color: var(--ink-2);
  font-size: 12px;
  line-height: 1.5;
}

@media (max-width: 768px) {
  .init-page {
    min-height: calc(100vh - var(--mast-h) - 24px);
  }

  .init-card {
    padding: 20px;
  }
}
</style>
