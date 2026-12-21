<template>
  <div class="research-notebook-page has-research-rail">
    <!-- W3-C 新增呈现层：研究列表栏（标题/描述检索 + 标签诚实空态 + status/session 徽 + 龄期徽）。
         iframe 引导/恢复区（frameNonce/iframeReadyTimer/isBootstrapping/iframePathRecoveryTried/
         bootstrap 轮询）零改动，调用时机不变。 -->
    <aside class="research-rail" aria-label="研究列表">
      <header class="rail-head">
        <p class="rail-eyebrow">Research · 研究列表</p>
        <p class="rail-total">
          <template v-if="researchQuery.trim()">命中 {{ filteredResearchList.length }} / 共 {{ researchList.length }} 项</template>
          <template v-else>共 {{ researchList.length }} 项</template>
        </p>
      </header>
      <div class="rail-search-row">
        <input
          v-model="researchQuery"
          type="text"
          class="rail-search"
          placeholder="检索标题 / 描述"
          aria-label="按标题或描述检索研究"
        />
      </div>

      <div v-if="researchListLoading" class="rail-state">正在加载研究列表…</div>
      <div v-else-if="researchListError" class="rail-state rail-error">
        <span>{{ researchListError }}</span>
        <button type="button" class="rail-retry" @click="loadResearchList">重试</button>
      </div>
      <div v-else-if="!researchList.length" class="rail-state">暂无研究记录</div>
      <div v-else-if="!filteredResearchList.length" class="rail-state">
        无匹配「{{ researchQuery.trim() }}」的研究
      </div>
      <div v-else class="rail-list">
        <article
          v-for="item in filteredResearchList"
          :key="item.id || item.title"
          class="rail-item"
        >
          <h3 class="rail-item-title" :title="item.title">{{ item.title }}</h3>
          <p
            v-if="item.description"
            class="rail-item-desc"
            :title="item.description"
          >{{ item.description }}</p>
          <p class="rail-item-meta">
            <span
              class="status-badge"
              :class="{ 'is-active': item.status === 'ACTIVE' }"
              :title="item.status ? `研究状态：${item.status}` : '未返回状态'"
            >{{ item.status || '—' }}</span>
            <span
              class="session-badge"
              :class="{ 'is-idle': !item.session_status }"
              :title="item.session_status ? `会话状态：${item.session_status}` : '会话未启动（session_status 未返回）'"
            >{{ item.session_status || '会话未启动' }}</span>
            <span class="age" :class="item.ageLevel" :title="item.ageDetail">{{ item.ageText }}</span>
          </p>
          <p class="rail-item-tags">
            <template v-if="item.tags.length">
              <span class="tag-label">标签</span>
              <span class="tag-values">{{ item.tags.join(' · ') }}</span>
            </template>
            <span v-else class="tag-empty">暂无标签</span>
          </p>
        </article>
      </div>
      <p class="rail-note">标签取自各研究记录的 tags 字段，未维护时如实显示「暂无标签」。</p>
    </aside>
    <div v-if="isBootstrapping" class="state-shell">
      <header class="page-mast doc-mast">
        <div class="sec-id">
          <p class="sec-eyebrow">Research · 研究</p>
          <h2 class="doc-title">研究工作台</h2>
          <p class="doc-meta">正在连接 Notebook 会话，请稍候。</p>
        </div>
      </header>
      <div class="state-card">
        <div class="state-title">正在打开研究工作台</div>
        <p class="state-text">正在连接 Notebook 会话，请稍候。</p>
      </div>
    </div>

    <div v-else-if="!hasNotebookSession" class="state-shell">
      <header class="page-mast doc-mast">
        <div class="sec-id">
          <p class="sec-eyebrow">Research · 研究</p>
          <h2 class="doc-title">研究工作台</h2>
          <p class="doc-meta">{{ stateMessage }}</p>
        </div>
      </header>
      <div class="state-card">
        <div class="state-title">Notebook 会话</div>
        <p class="state-text">{{ stateMessage }}</p>
        <button class="state-action" type="button" :disabled="sessionLoading" @click="bootstrap(false)">
          {{ sessionLoading ? '连接中...' : '重新连接' }}
        </button>
      </div>
    </div>

    <div v-else class="session-shell">
      <header class="page-mast doc-mast">
        <div class="sec-id">
          <p class="sec-eyebrow">Research · 研究</p>
          <h2 class="doc-title">{{ research.title }}</h2>
          <p class="doc-meta">
            {{ research.id }} · {{ research.kernel }} · {{ research.status }}<template v-if="research.updated_at"> · 更新 {{ research.updated_at }}</template>
          </p>
        </div>
      </header>
      <div class="iframe-shell" :class="{ 'is-loading': iframeLoading }">
        <transition name="loading-fade">
          <div v-if="iframeLoading" class="iframe-loading-mask">
            <div class="loading-card">
              <div class="loading-spinner" aria-hidden="true"></div>
              <div class="loading-title">Notebook 正在启动</div>
              <p class="loading-text">Jupyter 前端初始化通常需要一点时间，请稍候。</p>
            </div>
          </div>
        </transition>
        <iframe
          :key="`notebook-frame-${frameNonce}`"
          ref="notebookFrame"
          class="notebook-iframe"
          :src="notebookUrl"
          frameborder="0"
          @load="handleIframeLoad"
        />
      </div>
    </div>

    <transition name="toast">
      <div v-if="showToast" class="toast" :class="toastType">
        <span>{{ toastMessage }}</span>
      </div>
    </transition>
  </div>
</template>

<script>
/* W3-C 新增：列表栏消费既有 listResearches（api/research.js 零改动，
   调用串固定 GET /api/research/items，2026-12-19 实测契约） */
import {
  getResearch,
  createResearch,
  createNotebookSession,
  listResearches
} from '@/api/research';

const DEFAULT_RESEARCH_ID = 'research_workbench';
const DEFAULT_RESEARCH_TITLE = '研究工作台';
const DEFAULT_KERNEL = 'python3';
const DEFAULT_NOTEBOOK_PATH = 'research/notebooks/research_workbench.ipynb';

function normalizeTags(raw) {
  if (Array.isArray(raw)) {
    return raw.map((item) => String(item || '').trim()).filter(Boolean);
  }
  if (typeof raw === 'string') {
    return raw
      .split(',')
      .map((item) => item.trim())
      .filter(Boolean);
  }
  return [];
}

function normalizeResearch(payload, fallbackId = DEFAULT_RESEARCH_ID) {
  const raw = payload && typeof payload === 'object' ? payload : {};
  const root = raw.research && typeof raw.research === 'object' ? raw.research : raw;
  return {
    id: String(root.id || root.research_id || fallbackId || '').trim(),
    title: String(root.title || root.name || DEFAULT_RESEARCH_TITLE).trim(),
    description: String(root.description || root.desc || '').trim(),
    notebook_path: String(root.notebook_path || root.notebookPath || root.path || '').trim(),
    kernel: String(root.kernel || root.kernel_name || DEFAULT_KERNEL).trim(),
    status: String(root.status || 'ACTIVE').trim().toUpperCase(),
    tags: normalizeTags(root.tags),
    created_at: root.created_at || root.createdAt || root.ctime || '',
    updated_at: root.updated_at || root.updatedAt || root.mtime || ''
  };
}

function normalizeSession(payload) {
  if (!payload || typeof payload !== 'object') {
    return null;
  }

  const root = payload.session && typeof payload.session === 'object'
    ? payload.session
    : (payload.notebook_session && typeof payload.notebook_session === 'object'
      ? payload.notebook_session
      : payload);

  const sessionId = String(root.session_id || root.id || '').trim();
  const notebookUrl = String(
    root.notebook_url
      || root.url
      || root.jupyter_url
      || root.launch_url
      || root.open_url
      || ''
  ).trim();
  const embedUrl = String(root.iframe_url || root.embed_url || root.notebook_iframe_url || '').trim();

  if (!sessionId && !notebookUrl && !embedUrl) {
    return null;
  }

  return {
    session_id: sessionId,
    notebook_url: notebookUrl,
    embed_url: embedUrl,
    status: String(root.status || '').trim().toUpperCase(),
    started_at: root.started_at || root.created_at || '',
    last_active_at: root.last_active_at || root.updated_at || '',
    expires_at: root.expires_at || ''
  };
}

function toAbsoluteUrl(rawUrl) {
  let raw = String(rawUrl || '').trim();
  if (!raw) {
    return '';
  }

  try {
    if (typeof window !== 'undefined' && window.location) {
      const url = new URL(raw, window.location.origin);
      if (/^(localhost|127\.0\.0\.1)$/i.test(url.hostname)) {
        return new URL(`${url.pathname}${url.search}${url.hash}`, window.location.origin).toString();
      }
      if (/^(jupyter|backend)$/i.test(url.hostname)) {
        return new URL(`${url.pathname}${url.search}${url.hash}`, window.location.origin).toString();
      }
      return url.toString();
    }
    return new URL(raw).toString();
  } catch (error) {
    return '';
  }
}

export default {
  name: 'ResearchNotebook',
  data() {
    return {
      /* —— W3-C 新增（研究列表呈现层；既有键与初值语义零改动）—— */
      researchQuery: '',
      researchList: [],
      researchListLoading: true,
      researchListError: '',
      research: {
        id: DEFAULT_RESEARCH_ID,
        title: DEFAULT_RESEARCH_TITLE,
        description: '',
        notebook_path: '',
        kernel: DEFAULT_KERNEL,
        status: 'ACTIVE',
        tags: [],
        created_at: '',
        updated_at: ''
      },
      session: null,
      sessionLoading: false,
      isBootstrapping: true,
      iframeLoading: false,
      iframeReady: false,
      frameNonce: 0,
      iframePathRecoveryTried: false,
      iframeReadyTimer: null,
      bootstrapError: '',
      showToast: false,
      toastType: 'success',
      toastMessage: '',
      toastTimer: null
    };
  },
  computed: {
    /* W3-C 新增：研究列表本地检索（title/description，不区分大小写）；
       纯 UI 过滤，不改任何 fetch 参数 */
    filteredResearchList() {
      const query = this.researchQuery.trim().toLowerCase();
      if (!query) {
        return this.researchList;
      }
      return this.researchList.filter(
        (item) => item.title.toLowerCase().includes(query)
          || item.description.toLowerCase().includes(query)
      );
    },
    researchId() {
      return DEFAULT_RESEARCH_ID;
    },
    remoteNotebookUrl() {
      return toAbsoluteUrl(
        this.session?.embed_url
          || this.session?.notebook_url
          || ''
      );
    },
    notebookUrl() {
      return this.remoteNotebookUrl;
    },
    hasNotebookSession() {
      return Boolean(this.notebookUrl);
    },
    hasSessionRecord() {
      return Boolean(this.session?.session_id);
    },
    stateMessage() {
      if (this.bootstrapError) {
        return this.bootstrapError;
      }
      if (this.sessionLoading) {
        return '正在建立 Notebook 会话，请稍候。';
      }
      if (this.hasSessionRecord) {
        return '会话已创建，正在等待 Notebook 地址。';
      }
      return '当前没有可用的 Notebook 会话。';
    }
  },
  methods: {
    /* —— W3-C 新增（纯 UI：列表拉取与格式化）；既有方法体零改动 —— */
    async loadResearchList() {
      this.researchListLoading = true;
      this.researchListError = '';
      try {
        const data = await listResearches();
        const items = Array.isArray(data && data.items) ? data.items : [];
        this.researchList = items.map((raw) => {
          const item = raw && typeof raw === 'object' ? raw : {};
          const age = this.updatedAtInfo(item.updated_at);
          return {
            id: String(item.id || '').trim(),
            title: String(item.title || '').trim() || '(无标题)',
            description: String(item.description || '').trim(),
            tags: normalizeTags(item.tags),
            status: String(item.status || '').trim().toUpperCase(),
            session_status: String(item.session_status || '').trim().toUpperCase(),
            ageText: age.text,
            ageLevel: age.level,
            ageDetail: age.detail
          };
        });
      } catch (error) {
        this.researchList = [];
        this.researchListError = this.getErrorMessage(error, '研究列表加载失败');
      } finally {
        this.researchListLoading = false;
      }
    },
    /* updated_at 龄期徽：与 Packages 页同语法——<=7d 不着色，>7d warn，>30d danger；
       无时间戳降静呈「—」 */
    updatedAtInfo(raw) {
      if (!raw) {
        return { text: '—', level: '', detail: '无更新时间记录' };
      }
      const time = new Date(raw).getTime();
      if (Number.isNaN(time)) {
        return { text: '—', level: '', detail: '无更新时间记录' };
      }
      const days = Math.floor((Date.now() - time) / 86400000);
      const level = days > 30 ? 'danger' : days > 7 ? 'warn' : '';
      const text = days <= 0 ? '今日更新' : `更新于 ${days} 天前`;
      return { text, level, detail: `updated_at: ${raw}` };
    },
    showMessage(message, type = 'success') {
      this.toastType = type;
      this.toastMessage = message;
      this.showToast = true;
      if (this.toastTimer) {
        clearTimeout(this.toastTimer);
      }
      this.toastTimer = setTimeout(() => {
        this.showToast = false;
      }, 2200);
    },
    getErrorMessage(error, fallback) {
      if (error && error.response && error.response.data) {
        const data = error.response.data;
        if (typeof data === 'string') {
          return data;
        }
        if (data.message) {
          return data.message;
        }
        if (data.error && typeof data.error === 'string') {
          return data.error;
        }
        if (data.error && typeof data.error === 'object' && data.error.message) {
          return data.error.message;
        }
      }
      return (error && error.message) || fallback;
    },
    buildSessionPayload() {
      const payload = {};
      const kernel = String(this.research.kernel || DEFAULT_KERNEL).trim();
      if (kernel) {
        payload.kernel = kernel;
      }
      payload.notebook_path = DEFAULT_NOTEBOOK_PATH;
      return payload;
    },
    isNotebookPathIssue(message) {
      const text = String(message || '').toLowerCase();
      if (!text) {
        return false;
      }
      return (
        text.includes('cannot open')
        || text.includes('could not find path')
        || text.includes('notebook_path')
        || text.includes('路径')
        || text.includes('not found')
      );
    },
    async ensureResearchExists() {
      try {
        const data = await getResearch(this.researchId);
        this.research = normalizeResearch(data, this.researchId);
        return;
      } catch (error) {
        const status = Number(error?.response?.status || 0);
        if (status !== 404) {
          throw error;
        }
      }

      try {
        const created = await createResearch({
          id: this.researchId,
          title: DEFAULT_RESEARCH_TITLE,
          description: '',
          notebook_path: DEFAULT_NOTEBOOK_PATH,
          kernel: DEFAULT_KERNEL,
          status: 'ACTIVE',
          tags: []
        });
        this.research = normalizeResearch(created, this.researchId);
      } catch (error) {
        const status = Number(error?.response?.status || 0);
        if (status !== 409) {
          throw error;
        }
        const data = await getResearch(this.researchId);
        this.research = normalizeResearch(data, this.researchId);
      }
    },
    async requestSessionWithFallback() {
      const firstPayload = this.buildSessionPayload();
      try {
        const data = await createNotebookSession(this.researchId, firstPayload);
        return normalizeSession(data);
      } catch (error) {
        const message = this.getErrorMessage(error, '');
        if (!this.isNotebookPathIssue(message)) {
          throw error;
        }
        const fallbackPayload = this.buildSessionPayload();
        const data = await createNotebookSession(this.researchId, fallbackPayload);
        return normalizeSession(data);
      }
    },
    async recoverSessionAfterPathError() {
      try {
        const session = await this.requestSessionWithFallback();
        if (!session) {
          return false;
        }
        this.session = session;
        this.iframePathRecoveryTried = false;
        this.iframeReady = false;
        this.frameNonce += 1;
        this.iframeLoading = !!this.notebookUrl;
        return this.hasNotebookSession;
      } catch (error) {
        return false;
      }
    },
    sleep(ms) {
      return new Promise((resolve) => {
        setTimeout(resolve, ms);
      });
    },
    async waitForNotebookUrl(maxAttempts = 8, intervalMs = 1000) {
      for (let i = 0; i < maxAttempts; i += 1) {
        if (this.hasNotebookSession) {
          return true;
        }
        await this.sleep(intervalMs);
        try {
          const latest = await this.requestSessionWithFallback();
          if (latest) {
            this.session = latest;
          }
          if (this.hasNotebookSession) {
            return true;
          }
        } catch (error) {
          const message = this.getErrorMessage(error, '');
          if (this.isNotebookPathIssue(message)) {
            const recovered = await this.recoverSessionAfterPathError();
            if (recovered) {
              return true;
            }
          }
        }
      }
      return this.hasNotebookSession;
    },
    async bootstrap(showErrorToast = false) {
      this.sessionLoading = true;
      this.isBootstrapping = true;
      this.bootstrapError = '';
      try {
        await this.ensureResearchExists();
        this.session = await this.requestSessionWithFallback();
        if (!this.session) {
          throw new Error('后端未返回会话信息');
        }
        if (!this.hasNotebookSession) {
          const ready = await this.waitForNotebookUrl(10, 1000);
          if (!ready) {
            throw new Error('会话已创建，但后端尚未返回可用的 Notebook 地址');
          }
        }
        this.frameNonce += 1;
        this.iframePathRecoveryTried = false;
        this.iframeReady = false;
        this.iframeLoading = !!this.notebookUrl;
      } catch (error) {
        const message = this.getErrorMessage(error, '启动会话失败');
        this.bootstrapError = message;
        if (showErrorToast) {
          this.showMessage(message, 'error');
        }
      } finally {
        this.sessionLoading = false;
        this.isBootstrapping = false;
      }
    },
    isNotebookUiReady() {
      const frame = this.$refs.notebookFrame;
      if (!frame) {
        return false;
      }
      try {
        const frameDocument = frame.contentDocument || frame.contentWindow?.document;
        if (!frameDocument) {
          return false;
        }
        const body = frameDocument.body;
        if (!body) {
          return false;
        }

        const hasLabShell = Boolean(
          frameDocument.querySelector('.jp-LabShell')
          || frameDocument.querySelector('#jp-main-dock-panel')
          || frameDocument.querySelector('.jp-FileBrowser')
          || frameDocument.querySelector('.jp-Launcher')
          || frameDocument.querySelector('.jp-NotebookPanel')
        );
        if (hasLabShell) {
          return true;
        }

        const bodyText = String(body.innerText || '').trim();
        if (bodyText && bodyText.length > 20 && !/loading|starting|kernel/i.test(bodyText)) {
          return true;
        }
      } catch (error) {
        return true;
      }
      return false;
    },
    clearIframeReadyTimer() {
      if (this.iframeReadyTimer) {
        clearInterval(this.iframeReadyTimer);
        this.iframeReadyTimer = null;
      }
    },
    beginIframeReadyWatch() {
      this.clearIframeReadyTimer();
      const startedAt = Date.now();
      const tick = () => {
        if (!this.hasNotebookSession) {
          this.clearIframeReadyTimer();
          return;
        }
        if (this.isNotebookUiReady()) {
          this.iframeReady = true;
          this.iframeLoading = false;
          this.clearIframeReadyTimer();
          return;
        }
        if (Date.now() - startedAt >= 30000) {
          this.iframeReady = true;
          this.iframeLoading = false;
          this.clearIframeReadyTimer();
        }
      };
      tick();
      this.iframeReadyTimer = setInterval(tick, 300);
    },
    async handleIframeLoad() {
      this.iframeReady = false;
      this.iframeLoading = true;
      this.beginIframeReadyWatch();
      if (this.iframePathRecoveryTried || !this.hasNotebookSession) {
        return;
      }
      const frame = this.$refs.notebookFrame;
      if (!frame) {
        return;
      }
      let pageText = '';
      try {
        const frameDocument = frame.contentDocument || frame.contentWindow?.document;
        pageText = String(
          frameDocument?.body?.innerText
          || frameDocument?.documentElement?.innerText
          || ''
        ).toLowerCase();
      } catch (error) {
        return;
      }
      if (!this.isNotebookPathIssue(pageText)) {
        return;
      }
      this.iframePathRecoveryTried = true;
      this.showMessage('检测到 Notebook 路径异常，正在重建会话...');
      const recovered = await this.recoverSessionAfterPathError();
      if (recovered) {
        this.showMessage('路径异常已恢复，已使用新的会话地址');
        return;
      }
      this.bootstrapError = 'Notebook 路径异常，重建会话失败';
      this.showMessage(this.bootstrapError, 'error');
    }
  },
  /* W3-C 新增：研究列表栏独立数据加载；不改 bootstrap/mounted 的调用时机 */
  created() {
    this.loadResearchList();
  },
  async mounted() {
    await this.bootstrap(false);
  },
  beforeUnmount() {
    this.clearIframeReadyTimer();
    if (this.toastTimer) {
      clearTimeout(this.toastTimer);
      this.toastTimer = null;
    }
  }
};
</script>

<style scoped>
.research-notebook-page {
  position: relative;
  /* 打磨批（偏差 7 批二遗留）：再减 32px = .app-main padding(sp-3×2)，消页面溢出滚动残量 */
  height: calc(100vh - var(--mast-tabs-h) - 32px);
  min-height: 560px;
  overflow: hidden;
  border-radius: var(--radius-ctl);
  background: var(--surface-2);
  border: 1px solid var(--hairline);
}

/* 文档语法报头：eyebrow→大标→mono 元信息行（Z1 2px rule 下沿保留）；
   会话态内容槽 = 报头 + iframe 区纵向排布 */
.session-shell {
  display: flex;
  flex-direction: column;
  height: 100%;
  min-height: 0;
}

.doc-mast {
  /* 页面底为 surface-2，报头供底对齐正典卡面（⑤M-4） */
  background: var(--surface);
}

.sec-eyebrow {
  margin: 0; font-family: var(--font-mono); font-size: 10px; letter-spacing: 0.18em;
  text-transform: uppercase; color: var(--ink-3);
}

.doc-title { margin: 2px 0 0; font-size: var(--fs-title); font-weight: 700; color: var(--ink); }

.doc-meta { margin: 4px 0 0; font-family: var(--font-mono); font-size: 11px; color: var(--ink-3); }

.iframe-shell {
  position: relative;
  width: 100%;
  /* 报头引入后的容纳调整：session-shell 纵向 flex 中占据剩余空间（原 height:100%） */
  flex: 1;
  min-height: 0;
  background: var(--surface);
  overflow: hidden;
}

.notebook-iframe {
  width: 100%;
  height: 100%;
  border: 0;
  background: var(--surface);
  opacity: 1;
  transition: opacity 0.18s ease;
}

.iframe-shell.is-loading .notebook-iframe {
  opacity: 0;
}

.iframe-loading-mask {
  position: absolute;
  inset: 0;
  z-index: 2;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px;
  background: var(--surface-2);
  backdrop-filter: blur(2px);
}

.loading-card {
  width: min(420px, 100%);
  padding: 28px 24px;
  border-radius: var(--radius-ctl);
  background: var(--surface);
  border: 1px solid var(--hairline);
  text-align: center;
}

.loading-spinner {
  width: 44px;
  height: 44px;
  margin: 0 auto 16px;
  border-radius: 999px;
  border: 3px solid var(--hairline);
  border-top-color: var(--accent);
  animation: spin 0.9s linear infinite;
}

.loading-title {
  color: var(--ink);
  font-size: 18px;
  font-weight: 600;
}

.loading-text {
  margin: 10px 0 0;
  color: var(--ink-2);
  font-size: 14px;
  line-height: 1.7;
}

.state-shell {
  /* 报头在上（与会话态同报头）、状态卡在剩余空间内居中：
     报头须贴卡面左/右/上沿，故横向内边距归零、卡片居中改由 margin:auto 承接 */
  display: flex;
  flex-direction: column;
  width: 100%;
  height: 100%;
  padding: 0 0 24px;
}
.state-shell > .state-card {
  margin: auto;
}

.state-card {
  width: min(440px, 100%);
  padding: 28px;
  border-radius: var(--radius-ctl);
  background: var(--surface);
  border: 1px solid var(--hairline);
  text-align: center;
}

.state-title {
  margin-bottom: 10px;
  color: var(--ink);
  font-size: 18px;
  font-weight: 600;
}

.state-text {
  margin: 0;
  color: var(--ink-2);
  font-size: 14px;
  line-height: 1.7;
}

.state-action {
  margin-top: 18px;
  padding: 10px 16px;
  border: 0;
  border-radius: var(--radius-ctl);
  background: var(--accent);
  color: var(--on-accent);
  font-size: 14px;
  cursor: pointer;
  transition: opacity 0.18s ease, background-color 0.18s ease;
}

.state-action:hover:not(:disabled) {
  background: var(--accent-hover);
}

.state-action:disabled {
  opacity: 0.65;
  cursor: default;
}

.toast-enter-active,
.toast-leave-active {
  transition: opacity 0.18s ease, transform 0.18s ease;
}

.loading-fade-enter-active,
.loading-fade-leave-active {
  transition: opacity 0.22s ease;
}

.loading-fade-enter-from,
.loading-fade-leave-to {
  opacity: 0;
}

.toast-enter-from,
.toast-leave-to {
  opacity: 0;
  transform: translateY(8px);
}

.toast {
  position: absolute;
  right: 20px;
  bottom: 20px;
  z-index: 3;
  padding: 10px 14px;
  border-radius: var(--radius-ctl);
  background: var(--surface);
  border: 1px solid var(--hairline);
  color: var(--ink);
  font-size: 13px;
}

.toast.success {
  color: var(--ink-2);
}

/* 失败 toast = 700 danger + ✕ 前缀 */
.toast.error {
  color: var(--danger);
  font-weight: 700;
}

.toast.error::before { content: '✕ '; }

@media (max-width: 768px) {
  .research-notebook-page {
    /* 打磨批：同 :505 口径再减 32px（.app-main padding 残量） */
    height: calc(100vh - var(--mast-tabs-h) - 32px);
    min-height: 480px;
    border-radius: var(--radius-ctl);
  }

  .state-shell {
    padding: 0 0 16px;
  }

  .state-card {
    padding: 22px 18px;
    border-radius: var(--radius-ctl);
  }

  .iframe-loading-mask,
  .toast {
    right: 14px;
    left: 14px;
    width: auto;
  }

  .loading-card {
    padding: 24px 18px;
    border-radius: var(--radius-ctl);
  }
}

@keyframes spin {
  from {
    transform: rotate(0deg);
  }
  to {
    transform: rotate(360deg);
  }
}

/* ============================================================
   W3-C 新增呈现层：研究列表栏（标题/描述检索 + 标签诚实空态 +
   status/session 徽 + 龄期徽）。编辑式排版：mono 短标签 / hairline
   行分隔 / 组头 2px rule；零卡片堆叠，零值降静。iframe 区样式零改动。
   ============================================================ */
.research-notebook-page.has-research-rail {
  display: flex;
  align-items: stretch;
}

.research-notebook-page.has-research-rail > .state-shell,
.research-notebook-page.has-research-rail > .session-shell {
  flex: 1;
  min-width: 0;
}

.research-rail {
  width: 288px;
  min-width: 0;
  display: flex;
  flex-direction: column;
  min-height: 0;
  background: var(--surface);
  border-right: 1px solid var(--hairline);
}

/* 纵向 flex 壳层：直接子项显式撑满，防宽度退化成 max-content（版心正典同源） */
.research-rail > * {
  width: 100%;
  min-width: 0;
}

.rail-head {
  padding: var(--sp-2) var(--sp-3);
  border-bottom: var(--rule-w) solid var(--rule);
}

.rail-eyebrow {
  margin: 0;
  font-family: var(--font-mono);
  font-size: var(--fs-meta);
  letter-spacing: 0.18em;
  text-transform: uppercase;
  color: var(--ink-3);
}

.rail-total {
  margin: var(--sp-1) 0 0;
  font-family: var(--font-mono);
  font-size: var(--fs-body);
  color: var(--ink-2);
  font-variant-numeric: tabular-nums;
}

.rail-search-row {
  padding: var(--sp-2) var(--sp-3);
  border-bottom: 1px solid var(--hairline);
}

.rail-search {
  width: 100%;
  padding: var(--sp-1) var(--sp-2);
  border: 1px solid var(--hairline);
  border-radius: var(--radius-ctl);
  background: var(--surface-2);
  color: var(--ink);
  font-family: var(--font-body);
  font-size: var(--fs-body);
}

.rail-search::placeholder {
  color: var(--ink-3);
}

.rail-search:focus:not(:focus-visible) {
  border-color: var(--accent);
  outline: none;
  box-shadow: 0 0 0 1px var(--accent);
}

.rail-state {
  padding: var(--sp-3);
  color: var(--ink-3);
  font-size: var(--fs-body);
  line-height: 1.7;
}

.rail-error {
  color: var(--danger);
  font-weight: 700;
}

.rail-error::before {
  content: '✕ ';
}

.rail-retry {
  display: block;
  margin-top: var(--sp-2);
  padding: var(--sp-1) var(--sp-2);
  border: 1px solid var(--hairline);
  border-radius: var(--radius-ctl);
  background: var(--surface);
  color: var(--ink);
  font-size: var(--fs-body);
  cursor: pointer;
  transition: background-color 0.15s ease, border-color 0.15s ease;
}

.rail-retry:hover {
  border-color: var(--ink-3);
  background: var(--surface-2);
}

.rail-list {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
}

.rail-item {
  padding: var(--sp-2) var(--sp-3);
  border-bottom: 1px solid var(--hairline);
}

.rail-item:last-child {
  border-bottom: none;
}

/* 长文本单行 ellipsis + :title 全文（正典） */
.rail-item-title {
  margin: 0;
  font-size: var(--fs-body);
  font-weight: 600;
  color: var(--ink);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.rail-item-desc {
  margin: var(--sp-1) 0 0;
  font-size: var(--fs-body);
  color: var(--ink-2);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.rail-item-meta {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: var(--sp-2);
  margin: var(--sp-1) 0 0;
  font-family: var(--font-mono);
  font-size: var(--fs-meta);
}

/* 徽记删底留字走状态语法（同源语料页 class-badge）；
   零值/无事发生降静：ink-3 + 400 */
.status-badge {
  color: var(--ink-3);
  font-weight: 400;
}

.status-badge.is-active {
  color: var(--accent);
  font-weight: 700;
}

.session-badge {
  color: var(--ink-2);
}

.session-badge.is-idle {
  color: var(--ink-3);
  font-weight: 400;
}

.age {
  color: var(--ink-3);
  font-variant-numeric: tabular-nums;
}

.age.warn {
  color: var(--warn);
  font-weight: 700;
}

.age.danger {
  color: var(--danger);
  font-weight: 700;
}

.rail-item-tags {
  margin: var(--sp-1) 0 0;
  font-family: var(--font-mono);
  font-size: var(--fs-meta);
}

.tag-label {
  color: var(--ink-3);
  margin-right: var(--sp-1);
}

.tag-values {
  color: var(--ink-2);
  word-break: break-all;
}

.tag-empty {
  color: var(--ink-3);
  font-weight: 400;
}

.rail-note {
  margin: 0;
  padding: var(--sp-2) var(--sp-3);
  border-top: 1px solid var(--hairline);
  color: var(--ink-3);
  font-size: var(--fs-meta);
  line-height: 1.6;
}

@media (max-width: 768px) {
  .research-notebook-page.has-research-rail {
    flex-direction: column;
  }

  .research-notebook-page.has-research-rail > .research-rail {
    width: 100%;
    max-height: 40vh;
    border-right: 0;
    border-bottom: 1px solid var(--hairline);
  }

  .research-notebook-page.has-research-rail > .state-shell,
  .research-notebook-page.has-research-rail > .session-shell {
    height: auto;
    flex: 1;
    min-height: 0;
  }
}
</style>
