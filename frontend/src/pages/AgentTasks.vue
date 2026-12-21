<template>
  <div class="agent-page page-container">
    <header class="page-mast doc-mast">
      <div class="doc-id">
        <!-- eyebrow 家规：恰好两段「板块拉丁名 · 板块中文名」，与同板块 AI 研究/研究工作台同款。
             原值「Agent · AI 工程」的中文段与本页 h2「AI 工程」逐字同，等于把同一名称写两遍；
             本页归属见 navSections PREFIX_MAP（/agent -> research），故取研究板块对名。
             页面的拉丁身份不丢：doc-meta 首句即「嵌入式 Claude Code agent」，导航侧栏另有本页名。 -->
        <p class="sec-eyebrow">Research · 研究</p>
        <h2 class="doc-title">AI 工程</h2>
        <p class="doc-meta">嵌入式 Claude Code agent · 诊断 / 写代码 / 测试 / 回测闭环<span v-if="tasks.length"> · <span class="folio">{{ tasks.length }}</span> 项在册</span></p>
      </div>
      <div class="sec-actions">
        <div class="tool-row">
          <button class="btn btn-secondary btn-quiet" @click="fetchTasks">刷新</button>
        </div>
        <button class="btn btn-primary" @click="showForm = !showForm">
          {{ showForm ? '收起' : '新建任务' }}
        </button>
      </div>
    </header>

    <!-- W3-A 状态汇总带：status 本地 reduce；零值降静；状态 chip 可点联动过滤表体 -->
    <div class="status-band" role="group" aria-label="任务状态汇总">
      <button v-for="s in statusSummary" :key="s.key" type="button"
              class="status-cell" :class="[s.key, { zero: !s.count, active: statusFilter === s.key }]"
              :aria-pressed="statusFilter === s.key ? 'true' : 'false'"
              @click="toggleStatusFilter(s.key)">
        <span class="status-cell-label">{{ s.label }}</span>
        <span class="status-cell-count">{{ s.count }}</span>
      </button>
    </div>
    <div v-if="statusFilter" class="filter-note">
      <!-- 同一信息只呈现一次：命中数即上方状态带该格计数，全窗口数即页头「项在册」，此处不复读 -->
      按状态「{{ statusText(statusFilter) }}」过滤
      <button type="button" class="row-action" @click="statusFilter = ''">清除过滤</button>
    </div>

    <div v-if="showForm" class="agent-form">
      <textarea v-model="formPrompt" class="agent-prompt" rows="5"
                placeholder="描述任务（agent 拥有完整工程能力：读写代码/跑测试/重启服务/调 meridian MCP 工具）。&#10;例：诊断并修复 subportfolios 缺属性导致的策略失败，TDD，重跑验证后汇报。"
                @keyup.enter.meta="submitTask"></textarea>
      <div class="agent-form-actions">
        <span class="agent-form-hint">⌘/Ctrl+Enter 提交 · 并发上限 2 · bypass 权限（git 可追溯 + 全程审计）</span>
        <button class="btn btn-primary" :disabled="submitting || !formPrompt.trim()"
                @click="submitTask">
          {{ submitting ? '提交中…' : '提交任务' }}
        </button>
      </div>
      <div v-if="formError" class="agent-form-error">{{ formError }}</div>
    </div>

    <div class="agent-table-wrap">
      <table class="agent-table">
        <thead>
          <tr>
            <th scope="col" :aria-sort="sortState('task_id')">
              <button type="button" class="th-sort" :class="sortBtnCls('task_id')"
                      @click="setSort('task_id')">ID</button>
            </th>
            <th scope="col">任务</th>
            <th scope="col" :aria-sort="sortState('status')">
              <button type="button" class="th-sort" :class="sortBtnCls('status')"
                      @click="setSort('status')">状态</button>
            </th>
            <th scope="col">模型</th>
            <th scope="col" class="num-col" :aria-sort="sortState('event_count')">
              <button type="button" class="th-sort" :class="sortBtnCls('event_count')"
                      @click="setSort('event_count')">事件</button>
            </th>
            <th scope="col" :aria-sort="sortState('created_at')">
              <button type="button" class="th-sort" :class="sortBtnCls('created_at')"
                      @click="setSort('created_at')">创建</button>
            </th>
            <th scope="col">完成</th>
            <th scope="col" class="num-col" :aria-sort="sortState('elapsed')">
              <button type="button" class="th-sort" :class="sortBtnCls('elapsed')"
                      @click="setSort('elapsed')">耗时</button>
            </th>
            <th scope="col" class="num-col" :aria-sort="sortState('exit_code')">
              <button type="button" class="th-sort" :class="sortBtnCls('exit_code')"
                      @click="setSort('exit_code')">退出码</button>
            </th>
            <th scope="col" class="ops-col">操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="t in sortedTasks" :key="t.task_id" class="data-row" @click="openTask(t)">
            <td class="cell-id" :title="t.task_id">{{ shortId(t.task_id) }}</td>
            <td class="agent-prompt-cell" :title="t.prompt">
              {{ promptExcerpt(t.prompt) }}
            </td>
            <td><span class="status-badge" :class="t.status">{{ statusLabel(t) }}</span></td>
            <td class="cell-model">{{ shortModel(t.model) }}</td>
            <td class="num-col">{{ t.event_count || 0 }}</td>
            <td class="cell-date" :title="t.created_at || ''">{{ fmtAge(t.created_at) }}</td>
            <td class="cell-date">{{ shortTime(t.finished_at) }}</td>
            <td class="num-col">{{ taskElapsed(t) }}</td>
            <td class="num-col" :class="exitCls(t.exit_code)">{{ exitText(t.exit_code) }}</td>
            <td class="row-actions">
              <button class="row-action" type="button" @click.stop="openTask(t)">查看</button>
              <button v-if="t.status === 'running'" class="row-action danger" type="button"
                      @click.stop="handleCancel(t)">取消</button>
            </td>
          </tr>
          <tr v-if="!tasks.length && !loading">
            <td colspan="10" class="empty-cell">暂无任务。点「新建任务」提交第一个工程任务。</td>
          </tr>
          <tr v-else-if="tasks.length && !sortedTasks.length && !loading">
            <td colspan="10" class="empty-cell">状态过滤「{{ statusText(statusFilter) }}」下暂无任务。</td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- 任务详情：实时事件流 -->
    <div v-if="detail" class="va-overlay" @click.self="closeDetail">
      <div class="agent-detail">
        <div class="agent-detail-head">
          <div class="agent-detail-title">
            <span class="status-badge" :class="detail.status">{{ statusLabel(detail) }}</span>
            <span class="agent-detail-id">{{ detail.task_id }}</span>
            <span v-if="detail.attempt > 1" class="agent-attempt-badge">第 {{ detail.attempt }} 次执行</span>
          </div>
          <div class="agent-detail-actions">
            <template v-if="detail.status === 'running'">
              <button class="btn btn-mini btn-danger-mini"
                      @click="handleCancel(detail)">取消</button>
            </template>
            <template v-else>
              <input v-model="resumePrompt" class="agent-resume-input"
                     placeholder="继续指示（可选）"
                     @keyup.enter="handleContinue" />
              <button class="btn btn-mini" :disabled="resuming"
                      @click="handleContinue">
                {{ resuming ? '续跑中…' : '▶ 继续任务' }}
              </button>
            </template>
            <button class="va-close" @click="closeDetail">✕</button>
          </div>
        </div>
        <div v-if="resumeError" class="agent-resume-error">{{ resumeError }}</div>
        <div class="agent-detail-meta">
          <span>模型：{{ detail.model || '-' }}</span>
          <span>权限：{{ detail.permission_mode || '-' }}</span>
          <span>cwd：{{ detail.cwd || '-' }}</span>
          <span v-if="detail.error" class="agent-detail-error">错误：{{ detail.error }}</span>
        </div>
        <div class="agent-detail-prompt" :title="detail.prompt">
          <strong>任务：</strong>{{ detail.prompt }}
        </div>
        <!-- Token/费用：result 事件收尾采集；存量任务详情读取时一次性补采
             （W3-A：重排为正典分组表——mono 标签左 / tabular-nums 值右，组标题 2px rule） -->
        <div v-if="detail.usage" class="agent-usage">
          <div class="usage-group">
            <p class="usage-group-title">令牌</p>
            <div class="usage-row">
              <span class="usage-k">输入</span>
              <span class="usage-v" :class="usageCls(detail.usage.input_tokens)">{{ fmtTokens(detail.usage.input_tokens) }}</span>
            </div>
            <div class="usage-row">
              <span class="usage-k">缓存读</span>
              <span class="usage-v" :class="usageCls(detail.usage.cache_read_input_tokens)">{{ fmtTokens(detail.usage.cache_read_input_tokens) }}</span>
            </div>
            <div class="usage-row">
              <span class="usage-k">输出</span>
              <span class="usage-v" :class="usageCls(detail.usage.output_tokens)">{{ fmtTokens(detail.usage.output_tokens) }}</span>
            </div>
          </div>
          <div class="usage-group">
            <p class="usage-group-title">费用 · 轮次 · 耗时</p>
            <div class="usage-row">
              <span class="usage-k">费用</span>
              <span class="usage-v" :class="usageCls(detail.usage.total_cost_usd)">${{ fmtCost(detail.usage.total_cost_usd) }}</span>
            </div>
            <div class="usage-row">
              <span class="usage-k">轮次</span>
              <span class="usage-v" :class="usageCls(detail.usage.num_turns)">{{ detail.usage.num_turns ?? '-' }}</span>
            </div>
            <div class="usage-row">
              <span class="usage-k">耗时</span>
              <span class="usage-v" :class="usageCls(detail.usage.duration_ms)">{{ fmtDuration(detail.usage.duration_ms) }}</span>
            </div>
          </div>
        </div>
        <div v-else class="agent-usage-none">Token / 费用 · 未采集</div>
        <!-- 流程节点条：定位→分析→实施→验证→汇报（点击节点看结论） -->
        <div v-if="detailStages" class="stage-stepper">
          <div v-for="(s, i) in detailStages.stages" :key="s.key"
               class="stage-node" :class="[s.status, { selected: isSelected(s) }]"
               :title="s.desc" @click="selectedStageKey = s.key">
            <div class="stage-dot">{{ stageMark(s, i) }}</div>
            <div class="stage-label">{{ s.label }}<template v-if="s.conclusions && s.conclusions.length"> 💬</template></div>
          </div>
        </div>
        <!-- 选中节点：结论 + 过程记录 + 任务清单 -->
        <div v-if="selectedStage" class="stage-current">
          <div class="stage-current-head">
            <span class="stage-current-name">{{ selectedStage.status === 'current' ? '▶ ' : '' }}{{ selectedStage.label }}</span>
            <span class="stage-current-desc">{{ selectedStage.desc }}</span>
            <span class="stage-current-count">{{ selectedStage.count }} 事件</span>
          </div>
          <div v-if="selectedStage.conclusions && selectedStage.conclusions.length"
               class="stage-conclusions">
            <div v-for="(c, k) in selectedStage.conclusions" :key="'c' + k"
                 class="stage-conclusion">💡 {{ c }}</div>
          </div>
          <div v-if="selectedStage.notes && selectedStage.notes.length"
               class="stage-notes">
            <div v-for="(n, k) in selectedStage.notes" :key="'n' + k"
                 class="stage-note">· {{ n }}</div>
          </div>
          <div class="stage-current-items">
            <div v-for="(it, j) in selectedStage.items.slice(-8)" :key="j"
                 class="agent-tool-line">
              <span class="agent-tool-name">{{ shortTool(it.tool) }}</span>
              <span class="agent-tool-input">{{ it.brief }}</span>
            </div>
            <div v-if="detail.status === 'running' && selectedStage.status === 'current'"
                 class="agent-running-hint">
              工作中…（节点与任务每 4 秒刷新）
            </div>
            <div v-if="!selectedStage.conclusions?.length && !selectedStage.notes?.length
                        && !selectedStage.items?.length"
                 class="agent-running-hint">该节点暂无内容</div>
          </div>
        </div>
        <!-- 原始日志（默认折叠——节点视图为主，日志为审计兜底） -->
        <div class="agent-stream-bar">
          <button class="btn btn-mini" @click="showRaw = !showRaw">
            {{ showRaw ? '收起原始日志' : `原始日志（${detailRawCount} 事件）` }}
          </button>
        </div>
        <div v-show="showRaw" class="agent-detail-body" ref="body">
          <template v-for="(ev, i) in renderedEvents">
            <div v-if="ev.kind === 'text'" :key="'t' + i" class="va-md"
                 v-html="renderMd(ev.text)"></div>
            <div v-else-if="ev.kind === 'tool'" :key="'l' + i" class="agent-tool-line">
              <span class="agent-tool-name">{{ ev.name }}</span>
              <span class="agent-tool-input">{{ ev.input }}</span>
            </div>
            <div v-else-if="ev.kind === 'init'" :key="'i' + i" class="agent-init-line">
              会话初始化 · MCP：{{ ev.mcp || '无' }} · 模型：{{ ev.model || '-' }}
            </div>
            <div v-else-if="ev.kind === 'result'" :key="'r' + i"
                 class="agent-result-line" :class="ev.ok ? 'ok' : 'bad'">
              {{ ev.ok ? '✓' : '✗' }} {{ ev.text }}
            </div>
          </template>
          <div v-if="detail.status === 'running'" class="agent-running-hint">
            agent 工作中…（每 4 秒增量刷新）
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<script>
import { marked } from 'marked';
import { sanitizeHtml, escapeHtml } from '@/utils/sanitize';
import { listTasks, getTask, submitTask, cancelTask,
         getTaskStages, continueTask } from '@/api/agent';

marked.setOptions({ breaks: true, gfm: true });

const STATUS_LABEL = {
  running: '运行中', completed: '完成', failed: '失败', cancelled: '已取消',
  interrupted: '已中断', // 后端 runner 回收死 pid 任务时标记（app/agent/runner.py）
};

export default {
  name: 'AgentTasks',
  data() {
    return {
      tasks: [],
      loading: false,
      showForm: false,
      formPrompt: '',
      submitting: false,
      formError: '',
      detail: null,
      detailEvents: [],   // 累积渲染条目
      detailRawCount: 0,  // 已拉取的原始事件数（增量轮询游标）
      detailStages: null, // 流程节点时间线（/stages）
      showRaw: false,     // 原始日志折叠（节点视图可用时默认收起）
      selectedStageKey: '', // 用户点选的节点（空=跟随当前节点）
      resumePrompt: '',   // 续跑指示（可选）
      resuming: false,
      resumeError: '',
      timer: null,
      listTimer: null,
      /* W3-A 新增（纯 UI）：状态过滤联动 / 表体本地排序 */
      statusFilter: '',
      sortKey: '',
      sortDir: 'asc',
    };
  },
  computed: {
    renderedEvents() {
      return this.detailEvents;
    },
    selectedStage() {
      if (!this.detailStages || !this.detailStages.stages) return null;
      const key = this.selectedStageKey || this.detailStages.current;
      return this.detailStages.stages.find((s) => s.key === key)
        || this.detailStages.stages.find(
          (s) => s.key === this.detailStages.current) || null;
    },
    /* W3-A：状态汇总带（tasks 本地 reduce；零值项由渲染层 .zero 降静） */
    statusSummary() {
      return ['running', 'completed', 'failed', 'cancelled', 'interrupted'].map((key) => ({
        key,
        label: STATUS_LABEL[key],
        count: this.tasks.filter((t) => t.status === key).length,
      }));
    },
    filteredTasks() {
      if (!this.statusFilter) return this.tasks;
      return this.tasks.filter((t) => t.status === this.statusFilter);
    },
    sortedTasks() {
      if (!this.sortKey) return this.filteredTasks;
      const dir = this.sortDir === 'asc' ? 1 : -1;
      const key = this.sortKey;
      return this.filteredTasks
        .slice()
        .sort((a, b) => this.taskCompare(a, b, key) * dir);
    },
  },
  mounted() {
    this.fetchTasks();
    this.listTimer = setInterval(this.fetchTasks, 5000);
  },
  beforeUnmount() {
    if (this.listTimer) clearInterval(this.listTimer);
    if (this.timer) clearInterval(this.timer);
  },
  methods: {
    async fetchTasks() {
      try {
        const res = await listTasks(50);
        this.tasks = res.tasks || [];
        this.loading = false;
        // 详情打开时同步状态徽标
        if (this.detail) {
          const cur = this.tasks.find(t => t.task_id === this.detail.task_id);
          if (cur) this.detail = { ...this.detail, ...cur };
        }
      } catch (e) { /* 静默：轮询容忍瞬时失败 */ }
    },
    async submitTask() {
      const prompt = this.formPrompt.trim();
      if (!prompt || this.submitting) return;
      this.submitting = true;
      this.formError = '';
      try {
        const res = await submitTask(prompt);
        if (res.ok) {
          this.showForm = false;
          this.formPrompt = '';
          await this.fetchTasks();
          this.openTask({ task_id: res.task_id });
        } else {
          this.formError = res.error || '提交失败';
        }
      } catch (e) {
        this.formError = this.extractErr(e);
      } finally {
        this.submitting = false;
      }
    },
    async handleCancel(task) {
      try {
        await cancelTask(task.task_id);
        this.$nextTick(this.fetchTasks);
      } catch (e) { /* 忽略 */ }
    },
    async handleContinue() {
      if (!this.detail || this.resuming) return;
      this.resuming = true;
      this.resumeError = '';
      try {
        const res = await continueTask(this.detail.task_id,
                                       this.resumePrompt.trim());
        if (res.ok) {
          // 事件是追加的——重置游标全量重拉，轮询续跑
          this.detail = { ...res };
          this.detailEvents = [];
          this.detailRawCount = 0;
          this.detailStages = null;
          this.selectedStageKey = '';
          this.resumePrompt = '';
          this.pollDetail(true);
          this.pollStages();
          if (this.timer) clearInterval(this.timer);
          this.timer = setInterval(() => {
            this.pollDetail(false);
            this.pollStages();
          }, 4000);
        } else {
          this.resumeError = res.error || '续跑失败';
        }
      } catch (e) {
        this.resumeError = this.extractErr(e);
      } finally {
        this.resuming = false;
      }
    },
    openTask(task) {
      this.closeDetail();
      this.detail = { ...task };
      this.detailEvents = [];
      this.detailRawCount = 0;
      this.detailStages = null;
      this.showRaw = false;
      this.selectedStageKey = '';
      this.pollDetail(true);
      this.pollStages();
      this.timer = setInterval(() => {
        this.pollDetail(false);
        this.pollStages();
      }, 4000);
    },
    closeDetail() {
      if (this.timer) { clearInterval(this.timer); this.timer = null; }
      this.detail = null;
      this.detailEvents = [];
      this.detailStages = null;
    },
    async pollStages() {
      if (!this.detail) return;
      const tid = this.detail.task_id;
      try {
        const res = await getTaskStages(tid);
        if (this.detail && this.detail.task_id === tid) {
          this.detailStages = res;
        }
      } catch (e) { /* 404（后端未加载 stages 端点）等：静默，隐藏节点条 */ }
    },
    async pollDetail(reset) {
      if (!this.detail) return;
      const tid = this.detail.task_id;
      try {
        const res = await getTask(tid, reset ? 0 : this.detailRawCount);
        if (!this.detail || this.detail.task_id !== tid) return;
        const raw = res.events || [];
        this.detailRawCount += raw.length;
        const newItems = this.renderEvents(raw);
        if (newItems.length) {
          this.detailEvents = reset ? newItems : this.detailEvents.concat(newItems);
          this.$nextTick(() => {
            const el = this.$refs.body;
            if (el) el.scrollTop = el.scrollHeight;
          });
        }
        const status = res.status || this.detail.status;
        this.detail = { ...this.detail, ...res };
        if (status !== 'running' && this.timer) {
          clearInterval(this.timer);
          this.timer = null;
        }
      } catch (e) { /* 轮询容忍 */ }
    },
    renderEvents(rawEvents) {
      const items = [];
      for (const ev of rawEvents) {
        const type = ev.type;
        if (type === 'assistant') {
          for (const c of (ev.message || {}).content || []) {
            if (c.type === 'text' && (c.text || '').trim()) {
              items.push({ kind: 'text', text: c.text });
            } else if (c.type === 'tool_use') {
              let inp = '';
              try {
                const raw = JSON.stringify(c.input || {});
                inp = raw.length > 160 ? raw.slice(0, 160) + '…' : raw;
              } catch (e) { inp = ''; }
              items.push({ kind: 'tool', name: c.name || 'tool', input: inp });
            }
          }
        } else if (type === 'system' && ev.subtype === 'init') {
          const mcp = (ev.mcp_servers || [])
            .map(s => `${s.name}:${s.status}`).join(' ') || '无';
          items.push({ kind: 'init', mcp, model: ev.model });
        } else if (type === 'result') {
          const ok = ev.subtype === 'success';
          items.push({
            kind: 'result', ok,
            text: ok ? (String(ev.result || '').slice(0, 400) || '完成')
                     : `结束（${ev.subtype || ''}）`,
          });
        }
        // system 其它子类型 / user / raw：不渲染（保持信噪比）
      }
      return items;
    },
    renderMd(text) {
      const raw = String(text || '');
      try {
        // agent 输出为不可信内容——marked 产物必须过 sanitizeHtml 再 v-html
        return sanitizeHtml(marked.parse(raw));
      } catch (e) {
        // 解析失败退化为转义纯文本（原实现裸返回原文会被 v-html 直插）
        return escapeHtml(raw).replace(/\n/g, '<br>');
      }
    },
    stageMark(s, i) {
      if (s.status === 'done') return '✓';
      if (s.status === 'current') return '▶';
      if (s.status === 'skipped') return '—';
      return String(i + 1);
    },
    isSelected(s) {
      const key = this.selectedStageKey || (this.detailStages || {}).current;
      return s.key === key;
    },
    shortTool(name) {
      return String(name || '').replace(/^mcp__meridian__/, '');
    },
    statusLabel(t) {
      if (!t) return '';
      if (t.status === 'running' && t.event_count > 0) {
        return `运行中 · ${t.event_count} 事件`;
      }
      return STATUS_LABEL[t.status] || t.status || '';
    },
    promptExcerpt(p) {
      const s = String(p || '').replace(/\s+/g, ' ');
      return s.length > 60 ? s.slice(0, 60) + '…' : s;
    },
    shortModel(m) {
      const s = String(m || '');
      return s.length > 18 ? s.slice(0, 18) + '…' : (s || '-');
    },
    shortTime(iso) {
      if (!iso) return '—';
      const s = String(iso);
      return s.length >= 16 ? s.slice(5, 16).replace('T', ' ') : s;
    },
    fmtTokens(v) {
      const n = Number(v);
      if (v === null || v === undefined || !Number.isFinite(n)) return '-';
      return new Intl.NumberFormat('en-US').format(n);
    },
    fmtCost(v) {
      const n = Number(v);
      if (v === null || v === undefined || !Number.isFinite(n)) return '-';
      return n.toFixed(4);
    },
    fmtDuration(ms) {
      const n = Number(ms);
      if (ms === null || ms === undefined || !Number.isFinite(n)) return '-';
      if (n < 1000) return `${n}ms`;
      const s = n / 1000;
      if (s < 60) return `${s.toFixed(1)}s`;
      return `${Math.floor(s / 60)}m ${Math.round(s % 60)}s`;
    },
    extractErr(e) {
      const d = e && e.response && e.response.data;
      return (d && d.error && (d.error.message || d.error))
        || (e && e.message) || String(e);
    },
    /* ===== W3-A 新增（纯 UI：过滤 / 排序 / 格式化；不改任何既有方法体） ===== */
    toggleStatusFilter(key) {
      this.statusFilter = this.statusFilter === key ? '' : key;
    },
    statusText(key) {
      return STATUS_LABEL[key] || key || '';
    },
    setSort(key) {
      if (this.sortKey === key) {
        this.sortDir = this.sortDir === 'asc' ? 'desc' : 'asc';
      } else {
        this.sortKey = key;
        this.sortDir = ['created_at', 'elapsed', 'event_count', 'exit_code'].includes(key)
          ? 'desc' : 'asc';
      }
    },
    sortState(key) {
      if (this.sortKey !== key) return 'none';
      return this.sortDir === 'asc' ? 'ascending' : 'descending';
    },
    sortBtnCls(key) {
      return {
        on: this.sortKey === key,
        desc: this.sortKey === key && this.sortDir === 'desc',
      };
    },
    taskCompare(a, b, key) {
      const ts = (iso) => {
        const t = iso ? new Date(iso).getTime() : NaN;
        return Number.isFinite(t) ? t : 0;
      };
      if (key === 'event_count') {
        return (Number(a.event_count) || 0) - (Number(b.event_count) || 0);
      }
      if (key === 'exit_code') {
        const an = a.exit_code === null || a.exit_code === undefined;
        const bn = b.exit_code === null || b.exit_code === undefined;
        if (an && bn) return 0;
        if (an) return 1;
        if (bn) return -1;
        return a.exit_code - b.exit_code;
      }
      if (key === 'created_at') return ts(a.created_at) - ts(b.created_at);
      if (key === 'elapsed') {
        const dur = (t) => (t.created_at && t.finished_at
          ? ts(t.finished_at) - ts(t.created_at) : NaN);
        const ad = dur(a);
        const bd = dur(b);
        if (Number.isNaN(ad) && Number.isNaN(bd)) return 0;
        if (Number.isNaN(ad)) return 1;
        if (Number.isNaN(bd)) return -1;
        return ad - bd;
      }
      return String(a[key] || '').localeCompare(String(b[key] || ''));
    },
    fmtAge(iso) {
      if (!iso) return '—';
      const ms = Date.now() - new Date(iso).getTime();
      if (!Number.isFinite(ms) || ms < 0) return '—';
      const min = Math.floor(ms / 60000);
      if (min < 1) return '刚刚';
      if (min < 60) return `${min} 分钟前`;
      const h = Math.floor(min / 60);
      if (h < 24) return `${h} 小时前`;
      return `${Math.floor(h / 24)} 天前`;
    },
    taskElapsed(t) {
      if (!t || !t.created_at || !t.finished_at) return '—';
      const ms = new Date(t.finished_at).getTime() - new Date(t.created_at).getTime();
      if (!Number.isFinite(ms) || ms < 0) return '—';
      return this.fmtElapsedCompact(ms);
    },
    // 耗时进位可读化：跨小时的值不再堆成「3778m 47s」这类无法一眼读的位数，
    // 逐级进位到 d/h/m/s（既有 fmtDuration 保持原样供 usage 明细使用）
    fmtElapsedCompact(ms) {
      const n = Number(ms);
      if (ms === null || ms === undefined || !Number.isFinite(n) || n < 0) return '—';
      if (n < 1000) return `${n}ms`;
      const s = Math.round(n / 1000);
      if (s < 60) return `${s}s`;
      if (s < 3600) return `${Math.floor(s / 60)}m ${s % 60}s`;
      if (s < 86400) return `${Math.floor(s / 3600)}h ${Math.floor((s % 3600) / 60)}m`;
      return `${Math.floor(s / 86400)}d ${Math.floor((s % 86400) / 3600)}h`;
    },
    shortId(id) {
      const s = String(id || '');
      if (!s) return '—';
      return s.length > 8 ? s.slice(0, 8) + '…' : s;
    },
    exitText(v) {
      return v === null || v === undefined ? '—' : String(v);
    },
    exitCls(v) {
      if (v === null || v === undefined) return 'exit-miss';
      const n = Number(v);
      if (!Number.isFinite(n)) return 'exit-miss';
      return n === 0 ? 'exit-zero' : 'exit-bad';
    },
    usageCls(v) {
      if (v === null || v === undefined) return 'usage-miss';
      const n = Number(v);
      if (!Number.isFinite(n)) return 'usage-miss';
      return n === 0 ? 'usage-zero' : '';
    },
  },
};
</script>

<style scoped>
.agent-page {
  max-width: var(--page-max);
  margin: 0 auto;
}
/* doc 语法（计划 5b 正典转录）：文档报头（顶级板块页，无返回眉） */
.doc-mast {
  margin-bottom: var(--sp-3);
}
.sec-eyebrow {
  margin: 0; font-family: var(--font-mono); font-size: 10px; letter-spacing: 0.18em;
  text-transform: uppercase; color: var(--ink-3);
}
.doc-title { margin: 2px 0 0; font-size: var(--fs-title); font-weight: 700; color: var(--ink); }
.doc-meta { margin: 4px 0 0; font-family: var(--font-mono); font-size: 11px; color: var(--ink-3); }
/* 内联 folio 计数（与正典 .batch-count .folio 同档 15px） */
.doc-meta .folio { font-family: var(--font-mono); font-size: 15px; font-weight: 700; color: var(--gold); }
.sec-actions { display: flex; flex-direction: column; align-items: flex-end; gap: var(--sp-2); }
.tool-row { display: flex; gap: var(--sp-1); }
.agent-form {
  background: var(--surface); border: 1px solid var(--hairline); border-radius: var(--radius-ctl);
  padding: 14px; margin-bottom: 14px;
}
.agent-prompt {
  width: 100%; box-sizing: border-box; font-size: 13.5px; line-height: 1.6;
  border: 1px solid var(--hairline); border-radius: var(--radius-ctl); padding: 10px 12px;
  resize: vertical; font-family: inherit;
}
.agent-prompt:focus { border-color: var(--accent); }
.agent-prompt:focus:not(:focus-visible) { outline: none; }
.agent-form-actions {
  display: flex; align-items: center; justify-content: space-between;
  margin-top: 10px; gap: 10px;
}
.agent-form-hint { font-size: 12px; color: var(--ink-3); }
/* 失败提示 = 700 danger + ✕ 前缀 */
.agent-form-error { color: var(--danger); font-weight: 700; font-size: 13px; margin-top: 8px; }
.agent-form-error::before { content: '✕ '; }
.agent-table-wrap {
  background: var(--surface); border: 1px solid var(--hairline); border-radius: var(--radius-ctl);
  overflow-x: auto;
}
.agent-table { width: 100%; border-collapse: collapse; font-size: 13px; }
/* Z4 thead mono 大写（正典转录） */
.agent-table thead th {
  text-align: left; padding: 8px 10px; vertical-align: middle;
  font-family: var(--font-mono); font-size: 10px; font-weight: 400;
  letter-spacing: 0.14em; text-transform: uppercase;
  color: var(--ink-3); border-bottom: 1px solid var(--rule); white-space: nowrap;
}
.agent-table tbody td {
  padding: 9px 12px; border-bottom: 1px solid var(--hairline); color: var(--ink);
}
/* Z4 行 hover inset（正典转录；行点击开详情） */
.data-row { cursor: pointer; }
.data-row td { box-shadow: inset 3px 0 0 transparent; transition: background-color 0.15s; }
.data-row:hover td { background: var(--surface-2); box-shadow: inset 3px 0 0 var(--rule); }
.agent-prompt-cell { max-width: 420px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.num-col { text-align: right; font-variant-numeric: tabular-nums; }
.ops-col { white-space: nowrap; }
.cell-date, .cell-model { color: var(--ink-2); }

/* 行操作文字链接（正典 Z4 转录）：常态 ink 600、hover accent；danger 位 hover 保红 */
.row-actions { white-space: nowrap; }
.row-action {
  border: none; background: none; padding: 2px 4px; cursor: pointer;
  font: inherit; font-weight: 600; color: var(--ink);
  border-bottom: 1px solid var(--hairline);
}
.row-action:hover:not(:disabled) { color: var(--accent); border-bottom-color: var(--accent); }
.row-action.danger { color: var(--danger); font-weight: 700; border-bottom-color: transparent; }
.row-action.danger:hover:not(:disabled) { color: var(--danger); border-bottom-color: var(--danger); }
.row-action:disabled { opacity: 0.45; cursor: not-allowed; }
.row-action + .row-action { margin-left: 10px; }
.empty-cell { text-align: center; color: var(--ink-3); padding: 26px 0; }
/* 任务状态徽章：删底留字走状态语法（运行 700 accent / 完成 400 ink-2 / 失败 700 danger+✕ / 取消 400 ink-3） */
.status-badge {
  display: inline-block; padding: 2px 9px; border-radius: var(--radius-ctl);
  font-size: 12px; white-space: nowrap;
}
.status-badge.running { color: var(--accent); font-weight: 700; }
.status-badge.completed { color: var(--ink-2); }
.status-badge.failed { color: var(--danger); font-weight: 700; }
.status-badge.failed::before { content: '✕ '; }
.status-badge.cancelled { color: var(--ink-3); }
.btn {
  padding: 7px 14px; font-size: 13px; border-radius: var(--radius-ctl); cursor: pointer;
  border: 1px solid transparent;
}
.btn-primary { background: var(--accent); color: var(--on-accent); }
.btn-primary:hover { background: var(--accent-hover); }
.btn-primary:disabled { opacity: 0.55; cursor: not-allowed; }
.btn-secondary { background: var(--surface); border-color: var(--hairline); color: var(--ink); }
.btn-secondary:hover { background: var(--surface-2); }
/* 次操作降档：透明底+hairline，hover 走 accent 语法（正典 Z1；置于按钮族后保层叠序） */
.btn-quiet { background: transparent; border-color: var(--hairline); }
.btn-quiet:hover:not(:disabled) { border-color: var(--accent); color: var(--accent); }
.btn-mini {
  padding: 3px 10px; font-size: 12px; border-radius: var(--radius-ctl); cursor: pointer;
  border: 1px solid var(--hairline); background: var(--surface); color: var(--ink);
}
.btn-mini:hover { background: var(--surface-2); }
/* 危险按钮（裁决#1：danger 红底 + on-accent 字，hover --danger-hover） */
.btn-danger-mini { background: var(--danger); border-color: var(--danger); color: var(--on-accent); }
.btn-danger-mini:hover { background: var(--danger-hover); border-color: var(--danger-hover); }
/* 详情 modal（与 VibeAnalysisModal 同视觉语言） */
.va-overlay {
  position: fixed; inset: 0; background: var(--overlay);
  display: flex; align-items: center; justify-content: center; z-index: 1000;
}
.agent-detail {
  width: min(980px, 94vw);
  /* 弹窗高度非报头派生：88vh 保留 */
  max-height: 88vh; background: var(--surface);
  border: 1px solid var(--hairline);
  border-radius: var(--radius-ctl); display: flex; flex-direction: column;
}
.agent-detail-head {
  display: flex; align-items: center; justify-content: space-between;
  padding: 12px 16px; border-bottom: 1px solid var(--hairline);
}
.agent-detail-title { display: flex; align-items: center; gap: 10px; }
.agent-detail-id { font-size: 12px; color: var(--ink-3); font-family: var(--font-mono); }
.agent-detail-actions { display: flex; align-items: center; gap: 10px; }
.va-close { border: none; background: none; font-size: 16px; cursor: pointer; color: var(--ink-2); }
.agent-detail-meta {
  display: flex; gap: 16px; flex-wrap: wrap; padding: 8px 16px;
  font-size: 12px; color: var(--ink-2); border-bottom: 1px solid var(--hairline);
}
/* 错误行 = 700 danger + ✕ 前缀 */
.agent-detail-error { color: var(--danger); font-weight: 700; }
.agent-detail-error::before { content: '✕ '; }
.agent-usage-bar {
  display: flex; gap: 14px; flex-wrap: wrap; align-items: baseline;
  padding: 7px 16px; font-size: 12px; color: var(--ink-2);
  border-bottom: 1px solid var(--hairline); background: var(--surface-2);
}
.usage-label { font-weight: 600; color: var(--ink-2); white-space: nowrap; }
.usage-item { white-space: nowrap; }
.usage-item b { color: var(--ink); font-weight: 600; font-family: var(--font-mono); font-variant-numeric: tabular-nums; }
.usage-none { color: var(--ink-3); }
.agent-detail-prompt {
  padding: 10px 16px; font-size: 13px; color: var(--ink); background: var(--surface-2);
  border-bottom: 1px solid var(--hairline); max-height: 88px; overflow-y: auto;
  line-height: 1.55;
}
.agent-detail-body { flex: 1; overflow-y: auto; padding: 14px 16px; min-height: 260px; }
.agent-running-hint { color: var(--ink-2); font-size: 12.5px; padding: 8px 0; }
.agent-tool-line {
  font-size: 12px; color: var(--ink-2); border-left: 3px solid var(--hairline);
  padding: 3px 0 3px 10px; margin: 6px 0;
}
.agent-tool-name { font-weight: 600; color: var(--ink-2); margin-right: 8px; }
.agent-tool-input {
  font-family: var(--font-mono); word-break: break-all; color: var(--ink-2);
}
.agent-init-line { font-size: 12px; color: var(--ink-3); margin: 4px 0; }
.agent-result-line {
  font-size: 13px; padding: 8px 12px; border-radius: var(--radius-ctl); margin: 8px 0;
}
/* 结果行：ok = ink-2 / bad = 700 danger（错误族统一；✗ 前缀由模板文案提供，不重复加 ✕） */
.agent-result-line.ok { color: var(--ink-2); }
.agent-result-line.bad { color: var(--danger); font-weight: 700; }
.va-md {
  font-size: 13.5px; line-height: 1.65; color: var(--ink);
  background: var(--surface-2); border: 1px solid var(--hairline); border-radius: var(--radius-ctl);
  padding: 10px 14px; margin: 8px 0; word-break: break-word;
}
.va-md :deep(h1), .va-md :deep(h2), .va-md :deep(h3), .va-md :deep(h4) {
  margin: 12px 0 6px; font-weight: 600; color: var(--ink);
}
.va-md :deep(h1) { font-size: 16px; } .va-md :deep(h2) { font-size: 15px; }
.va-md :deep(h3) { font-size: 14px; } .va-md :deep(h4) { font-size: 13.5px; }
.va-md :deep(p) { margin: 6px 0; }
.va-md :deep(table) { border-collapse: collapse; margin: 8px 0; width: 100%; font-size: 12.5px; }
.va-md :deep(th), .va-md :deep(td) { border: 1px solid var(--hairline); padding: 4px 8px; text-align: left; }
.va-md :deep(th) { background: var(--hairline); }
.va-md :deep(code) { background: var(--hairline); border-radius: var(--radius-ctl); padding: 1px 5px; font-size: 12.5px; }
.va-md :deep(pre) { background: var(--canvas); color: var(--surface); border-radius: var(--radius-ctl); padding: 10px 12px; overflow-x: auto; margin: 8px 0; }
.va-md :deep(pre code) { background: none; color: inherit; padding: 0; }
.va-md :deep(blockquote) { border-left: 3px solid var(--hairline); margin: 6px 0; padding: 2px 10px; color: var(--ink-2); }
.va-md :deep(ul), .va-md :deep(ol) { padding-left: 20px; margin: 6px 0; }
.va-md :deep(hr) { border: none; border-top: 1px solid var(--hairline); margin: 10px 0; }
/* ===== 流程节点条（灰阶状态语法：待办 hairline / 完成 ink-2 / 当前 rule 强线） ===== */
.stage-stepper {
  display: flex;
  padding: 14px 16px 10px;
  border-bottom: 1px solid var(--hairline);
}
.stage-node {
  flex: 1;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 6px;
  position: relative;
}
.stage-node::before {
  content: "";
  position: absolute;
  top: 11px;
  left: -50%;
  width: 100%;
  height: 2px;
  background: var(--hairline);
  z-index: 0;
}
.stage-node:first-child::before { display: none; }
.stage-node.done::before { background: var(--ink-2); }
.stage-node.current::before { background: var(--rule); }
.stage-dot {
  width: 22px;
  height: 22px;
  border-radius: 50%;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 12px;
  z-index: 1;
  background: var(--surface-2);
  color: var(--ink-3);
  border: 2px solid var(--hairline);
}
.stage-node.done .stage-dot { background: var(--ink-2); border-color: var(--ink-2); color: var(--surface); }
.stage-node.current .stage-dot {
  background: var(--accent);
  border-color: var(--accent);
  color: var(--on-accent);
}
.stage-node.skipped { opacity: 0.55; }
.stage-node { cursor: pointer; }
/* 选中环：阴影环已删，改强线 outline 表达 */
.stage-node.selected .stage-dot { outline: 2px solid var(--accent); outline-offset: 2px; }
.stage-node.selected .stage-label { color: var(--ink); font-weight: 700; }
.stage-conclusions { margin: 6px 0; display: flex; flex-direction: column; gap: 5px; }
.stage-conclusion {
  font-size: 13px; line-height: 1.55; color: var(--ink);
  background: var(--surface-2); border: 1px solid var(--hairline); border-left: 3px solid var(--accent);
  border-radius: var(--radius-ctl); padding: 7px 11px;
}
.stage-notes { margin: 6px 0; }
.stage-note {
  font-size: 12px; color: var(--ink-2); line-height: 1.5;
  padding: 2px 0 2px 10px; border-left: 2px solid var(--hairline);
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}
.stage-label { font-size: 12px; color: var(--ink-3); white-space: nowrap; }
.stage-node.done .stage-label { color: var(--ink-2); }
.stage-node.current .stage-label { color: var(--ink); font-weight: 700; }
.stage-current {
  padding: 10px 16px;
  border-bottom: 1px solid var(--hairline);
  background: var(--surface-2);
}
.stage-current-head {
  display: flex;
  align-items: baseline;
  gap: 10px;
  flex-wrap: wrap;
  margin-bottom: 6px;
}
.stage-current-name { font-size: 13.5px; font-weight: 700; color: var(--accent); }
.stage-current-desc { font-size: 12px; color: var(--ink-2); }
.stage-current-count { font-size: 12px; color: var(--ink-3); margin-left: auto; }
.stage-current-items { max-height: 180px; overflow-y: auto; }
.agent-stream-bar { padding: 8px 16px 0; }
.agent-attempt-badge {
  font-size: 11px; color: var(--ink-2); background: var(--surface-2);
  border: 1px solid var(--hairline); border-radius: var(--radius-ctl); padding: 1px 7px;
}
.agent-resume-input {
  width: 180px; padding: 4px 9px; font-size: 12px;
  border: 1px solid var(--hairline); border-radius: var(--radius-ctl);
}
.agent-resume-input:focus { border-color: var(--accent); }
.agent-resume-input:focus:not(:focus-visible) { outline: none; }
/* 失败提示 = 700 danger + ✕ 前缀（无底色，文字承载） */
.agent-resume-error {
  padding: 6px 16px; font-size: 12.5px; color: var(--danger); font-weight: 700;
  border-bottom: 1px solid var(--hairline);
}
.agent-resume-error::before { content: '✕ '; }

/* ===== W3-A 新增：状态汇总带 / 可排序表头 / 龄期·耗时·退出码 / usage 分组表 ===== */
.status-band {
  display: flex; align-items: stretch; flex-wrap: wrap;
  border-top: 1px solid var(--hairline);
  border-bottom: 1px solid var(--hairline);
  margin-bottom: var(--sp-3);
}
.status-cell {
  appearance: none; border: none; background: none; cursor: pointer;
  display: flex; align-items: baseline; gap: var(--sp-2);
  padding: var(--sp-2) var(--sp-4) var(--sp-2) 0;
  margin-right: var(--sp-4);
  font: inherit; text-align: left;
}
.status-cell + .status-cell {
  border-left: 1px solid var(--hairline);
  padding-left: var(--sp-4);
}
.status-cell-label {
  font-family: var(--font-mono); font-size: var(--fs-meta);
  letter-spacing: 0.1em; color: var(--ink-3); white-space: nowrap;
}
.status-cell-count {
  font-family: var(--font-mono); font-size: var(--fs-lead);
  font-variant-numeric: tabular-nums; font-weight: 600; color: var(--ink-2);
}
/* 零值降静（ink-3 + 400）：只有真有事发生的状态才承重 */
.status-cell.zero .status-cell-label,
.status-cell.zero .status-cell-count { color: var(--ink-3); font-weight: 400; }
.status-cell.running:not(.zero) .status-cell-count { color: var(--accent); font-weight: 700; }
.status-cell.failed:not(.zero) .status-cell-count { color: var(--danger); font-weight: 700; }
.status-cell.completed:not(.zero) .status-cell-count { color: var(--ink); }
.status-cell:hover .status-cell-label { color: var(--ink-2); }
/* 过滤选中态：rule 强线下划线表达（不填底，避免 chip 化） */
.status-cell.active { box-shadow: inset 0 calc(-1 * var(--rule-w)) 0 var(--accent); }
.status-cell.active .status-cell-label { color: var(--ink); }
.status-cell:focus-visible { outline: var(--rule-w) solid var(--accent); outline-offset: -2px; }
.filter-note {
  display: flex; align-items: baseline; gap: var(--sp-2);
  padding-bottom: var(--sp-2);
  font-family: var(--font-mono); font-size: var(--fs-body); color: var(--ink-2);
}
/* 可排序表头正典：th 承 aria-sort，点击由内部真 button 承载 */
.th-sort {
  border: none; background: none; padding: 0; margin: 0; cursor: pointer;
  font: inherit; letter-spacing: inherit; color: inherit;
}
.th-sort:hover { color: var(--accent); }
.th-sort.on { color: var(--ink); font-weight: 700; }
.th-sort.on::after { content: ' ↑'; }
.th-sort.on.desc::after { content: ' ↓'; }
.cell-id { font-family: var(--font-mono); color: var(--ink-2); white-space: nowrap; }
/* 退出码：缺测降静 / 0 降静（不染涨跌色）/ 非 0 承重 danger */
.agent-table td.exit-miss { color: var(--ink-3); }
.agent-table td.exit-zero { color: var(--ink-3); font-weight: 400; }
.agent-table td.exit-bad { color: var(--danger); font-weight: 700; }
/* usage 分组表：编辑式排版——组标题 2px rule，行 hairline，mono 标签左 / 值右 */
.agent-usage {
  display: flex; gap: var(--sp-4);
  padding: var(--sp-2) var(--sp-3);
  border-bottom: 1px solid var(--hairline);
}
.usage-group { flex: 1; min-width: 0; }
.usage-group-title {
  margin: 0 0 var(--sp-1); padding-top: var(--sp-1);
  border-top: var(--rule-w) solid var(--rule);
  font-family: var(--font-mono); font-size: var(--fs-meta);
  letter-spacing: 0.14em; text-transform: uppercase; color: var(--ink-3);
}
.usage-row {
  display: flex; justify-content: space-between; align-items: baseline;
  gap: var(--sp-2); padding: 3px 0;
  border-bottom: 1px solid var(--hairline);
  font-size: var(--fs-body);
}
.usage-row:last-child { border-bottom: none; }
.usage-k { font-family: var(--font-mono); color: var(--ink-2); }
.usage-v {
  font-family: var(--font-mono); font-variant-numeric: tabular-nums;
  color: var(--ink); text-align: right;
}
.usage-v.usage-miss, .usage-v.usage-zero { color: var(--ink-3); font-weight: 400; }
.agent-usage-none {
  padding: var(--sp-2) var(--sp-3);
  font-size: var(--fs-body); color: var(--ink-3);
  border-bottom: 1px solid var(--hairline);
}
</style>
