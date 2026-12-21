<template>
  <div class="unified-report-page">
    <router-link :to="backLink.to" class="doc-back">{{ backLink.label }}</router-link>

    <header class="page-mast doc-mast">
      <div class="sec-id">
        <!-- 档案头 eyebrow 行（契约字段 1）：来源徽标居左先于文案——读者先辨
             运行来源（工作台/批量回测/模拟实盘），再读报告眉文案 -->
        <div class="dossier-eyebrow">
          <!-- 来源徽带 title：历史详情页同名徽带 sourceTitle 提示，跨页悬停信息量
               不一致会被当成两种不同的徽（title 只作补充，词本体已足义） -->
          <span class="source-badge" :class="sourceBadgeClass" :title="sourceTitleText"
                data-testid="source-badge">{{ sourceLabel }}</span>
          <p class="sec-eyebrow">Report · 回测报告</p>
        </div>
        <h2 v-if="report" class="doc-title">{{ report.hero.title }}</h2>
        <p v-if="report" class="doc-meta run-dossier-meta">
          {{ report.hero.runBadge }} · ID {{ report.id }} ·
          <!-- 完整 ID 复制入口（契约字段 4）：长 ID 肉眼难抄全，一键取全文；
               id 缺失不渲染（禁空钮），成功态由钮文案自证 -->
          <button v-if="report && report.id" data-testid="copy-run-id" class="copy-btn"
                  :title="copied ? '已复制' : '复制完整运行 ID'" @click="copyRunId">
            {{ copied ? '已复制' : '复制' }}</button>
          · <span class="status-badge" :class="badgeClass">{{ report.statusText }}</span>
        </p>
        <!-- 运行 chips（契约字段 5）：T2 删除 RunReport .report-hero 后本页唯一
             chips 落点（去重优先）；数据复用 report.hero.chips 整形产物，零新增拉取 -->
        <div v-if="chips.length" class="dossier-chips">
          <span v-for="(c, i) in chips" :key="i" class="doc-meta-chip">{{ c }}</span>
        </div>
        <!-- 上下文链接区（契约字段 6）：策略上下文自 doc-meta 迁入此处——整页
             策略身份只出现一次；失败态整区不渲染（不挂死链，同 ‹› 钮纪律） -->
        <div v-if="!error && (strategyCtx || strategyHistoryPath || extraLinks.length)" class="dossier-links">
          <!-- 策略上下文（§5.3）：uuid 可得才渲染（缺=未登记回落，禁空链）；
               容器恒渲染（「打开策略」链之家），名称文本条件呈现（W5 路 B 去重）：
               strategyCtx.name 派生自 hero.title，三源皆与页 h2 同名 → 名称不再
               重写一遍，只留链。判定（含缺失宽容）见 showsStrategyName -->
          <span v-if="!error && strategyCtx" class="meta-strategy" data-testid="strategy-context">
            <template v-if="showsStrategyName">策略 {{ strategyCtx.name }} ·</template>
            <router-link class="meta-strategy-link" data-testid="strategy-link"
                         :to="strategyCtx.to">打开策略</router-link>
          </span>
          <router-link v-if="strategyHistoryPath" data-testid="strategy-history-link"
                       class="link-btn" :to="strategyHistoryPath">同策略运行史</router-link>
          <!-- 其余 links 已按 to 去重（extraLinks）：避免「策略编辑」与「打开策略」同页双份 -->
          <router-link v-for="(l, i) in extraLinks" :key="`extra-link-${i}`"
                       class="link-btn" :to="l.to">{{ l.label }}</router-link>
        </div>
      </div>
      <div class="sec-actions">
        <div class="tool-row">
          <!-- ‹› 同策略邻居切换（§5.3，数据=§5.1 anchor 模式 {prev,next}）：
               渲染门 = canShowNeighbors（报告成功 + source∈{job,batch} + 有策略
               scope，见 computed 注释）；边界/在途/不在时间线置 disabled+title -->
          <button v-if="canShowNeighbors" data-testid="neighbor-prev"
                  class="btn btn-secondary btn-quiet neighbor-btn"
                  :disabled="neighborDisabled('prev')" :title="neighborTitle('prev')"
                  :aria-label="neighborTitle('prev')" @click="goNeighbor('prev')">‹</button>
          <button v-if="canShowNeighbors" data-testid="neighbor-next"
                  class="btn btn-secondary btn-quiet neighbor-btn"
                  :disabled="neighborDisabled('next')" :title="neighborTitle('next')"
                  :aria-label="neighborTitle('next')" @click="goNeighbor('next')">›</button>
          <button data-testid="btn-refresh" class="btn btn-secondary btn-quiet" :disabled="loading" @click="load">
            {{ loading ? '加载中…' : '刷新' }}
          </button>
          <button v-if="source === 'job'" class="btn btn-secondary btn-quiet" :disabled="loading"
                  @click="toggleLog">
            {{ showLog ? '收起日志' : '运行日志' }}
          </button>
          <!-- 打印：print.css 在 @media print 里重赋令牌为浅底深字、隐去导航与操作区。
               刻意**不**展开非激活页签——图表按 tab 惰性 init（未 init 的容器是空框），
               强行展开只会印出一堆空白图表，比只印当前视图更误导。
               文案如实标注视角范围，数据类需求走上方「导出 CSV」拿全量。 -->
          <button data-testid="btn-print" class="btn btn-secondary btn-quiet"
                  :disabled="loading || !report" title="打印当前视图（仅当前页签；全量数据请用导出 CSV）"
                  @click="printReport">打印</button>
        </div>
      </div>
    </header>

    <div v-if="loading && !report" class="report-state">加载报告中…</div>
    <div v-else-if="error" class="report-state error">{{ error }}</div>

    <RunReport v-else-if="report" :report="report" />

    <div v-if="showLog" class="extra-section">
      <div class="extra-title">运行日志（尾部）</div>
      <pre class="extra-pre">{{ logText || '（无日志或加载失败）' }}</pre>
    </div>
    <!-- 策略源码已迁入 RunReport「代码」tab（计划 C T9 tab 化） -->
  </div>
</template>

<script>
import RunReport from '@/components/RunReport.vue';
import { fetchReport, BACK_LINKS } from '@/api/report';
import { getLog } from '@/api/backtest';
import { getRunNeighbors } from '@/api/runs';

// 邻居钮 title 摘要（§5.3）：方向+时间+状态+名称四件套，名称超长截断。
const NEIGHBOR_NAME_TRUNC = 24;

function truncateName(s) {
  const t = String(s || '');
  return t.length > NEIGHBOR_NAME_TRUNC ? `${t.slice(0, NEIGHBOR_NAME_TRUNC)}…` : t;
}

// runs 行契约 created_at 为 epoch 秒（§5.1）——×1000 转毫秒；缺值/坏值回空串
// （title 组装端 filter(Boolean) 自然缺席，不造假时间）
function fmtEpochSec(sec) {
  const n = Number(sec);
  if (!Number.isFinite(n) || n <= 0) return '';
  const d = new Date(n * 1000);
  if (Number.isNaN(d.getTime())) return '';
  const p = (x) => String(x).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

export default {
  name: 'UnifiedReport',
  components: { RunReport },
  data() {
    return {
      loading: false,
      error: '',
      report: null,
      showLog: false,
      logText: '',
      // 复制态（契约字段 4）：copied 驱动复制钮文案自证；copyTimer 持 1800ms
      // 复原句柄（beforeUnmount 清理，防卸载后误写）
      copied: false,
      copyTimer: null,
      jobId: '',
      reqSeq: 0, // 请求 token：路由快速连切时仅最新一次请求允许提交
      // 同策略时间线邻居（§5.1 anchor 模式 {prev,next}；行契约对象或 null=边界）
      neighbors: { prev: null, next: null },
      neighborsState: 'idle', // idle|loading|ok|error——失败/边界一律 disabled+title，不挂死链
      // anchor_found 三态（FX2-BE 契约）：true=命中（含真边界）/ false=不在当前
      // 时间线（可能已归档，双钮禁用）/ undefined=旧后端未落此键——宽容按现逻辑
      anchorFound: undefined,
    };
  },
  computed: {
    source() {
      return this.$route.params.source;
    },
    // 来源徽标文案（契约字段 1）：三源正名；未知 source 回落「运行」——
    // 不造假来源，也不让徽标缺席（缺值不渲染纪律只管链接/复制钮这类可点元素）
    sourceLabel() {
      return { job: '工作台', batch: '批量回测', paper: '模拟实盘' }[this.source] || '运行';
    },
    // 来源徽补充说明（与历史页 sourceTitle 同信息量）：讲清这条运行是从哪条链路
    // 进来的，徽本体词已足义，title 只作悬停展开
    sourceTitleText() {
      return {
        job: '回测工作台单次运行',
        batch: '策略批量回测派生运行',
        paper: '模拟实盘账户区间',
      }[this.source] || '运行记录';
    },
    // 来源变体类只认三源实值——未知 source 不挂 .source-* 变体（基础样式兜底）
    sourceBadgeClass() {
      return ['job', 'batch', 'paper'].includes(this.source) ? `source-${this.source}` : '';
    },
    reportId() {
      return this.$route.params.id || this.$route.params.runId;
    },
    backLink() {
      return BACK_LINKS[this.source] || { to: '/', label: '← 返回' };
    },
    badgeClass() {
      const s = String((this.report || {}).status || '');
      if (['success', 'FINISHED'].includes(s)) return 'success';
      if (['failed', 'FAILED'].includes(s)) return 'failed';
      if (['running', 'RUNNING', 'PENDING'].includes(s)) return 'running';
      return '';
    },
    // masthead 策略上下文（§5.3）：strategyUuid 可得才成段（null=未登记回落，
    // 禁空链）；名称复用 report.js 已整形的显示名（batch=登记表 JOIN 名 /
    // job=summary 策略名 / paper=账户名），零新增拉取。
    strategyCtx() {
      const r = this.report;
      if (!r || !r.strategyUuid) return null;
      return {
        name: (r.hero && r.hero.title) || '',
        to: `/strategies/${r.strategyUuid}/edit`,
      };
    },
    // 链接区是否呈现策略名称文本（W5 路 B 去重——条件式而非无脑删）：
    // job/batch 源 report.js 契约 hero.title 即策略名（title=r.name||strategy_name /
    // sName||strategy_id），doc-title 已承载策略身份一次，链接区同名再写即重复 →
    // 只留「打开策略」链；paper 源例外：hero.title=acc.name（账户名），策略身份
    // （uuid）不在 hero 中 → 名称非重复，必须保留（删即丢身份）。判定宽容：任一
    // 侧为空/未定义按「不重复」处理（宁可多写一次名称也不丢身份）；统一
    // String().trim() 后比较，不做未知类型严格相等。无名称 → 名称文本不渲染
    // （容器与链接在本门之外，照常渲染）。
    showsStrategyName() {
      const ctx = this.strategyCtx;
      if (!ctx) return false;
      const name = String(ctx.name || '').trim();
      if (!name) return false;
      const hero = (this.report || {}).hero || {};
      const title = String(hero.title || '').trim();
      if (!title) return true; // hero.title 缺失 → 宽容按不重复 → 写名称
      // 三源同名即重复：report.js 的 strategyCtx.name 就派生自 hero.title，
      // paper 也不例外——此时「名称」实为**账户名**，而账户名已经是本页 h2 标题，
      // 再写一遍既重复又把账户称作「策略」（mislabel）。故不再给 paper 开例外。
      // 若日后 report.js 透出真正的策略名，本判据会自动把它写回来（forward-compatible）。
      return name !== title;
    },
    // 运行 chips（契约字段 5）：直接复用 report.js 三源整形产物（周期/标的/
    // 引擎等），本页不重组字段——hero 缺失回落空数组即整行不渲染
    chips() {
      const chips = (this.report && this.report.hero && this.report.hero.chips) || [];
      // 状态族 chip 剔除：job 未完成时 chip 为「状态 <status>」、paper 恒带
      // 「状态 <acc.status>」，与档案头同一行的 status-badge 同值双呈（契约：
      // 同一字段同页禁两处）。状态由 status-badge 唯一承载，chip 带只留周期/基准/引擎
      return chips.filter((c) => !/^状态\s/.test(String(c || '').trim()));
    },
    // 同策略运行史入口（契约字段 6）：仅 job/batch 可挂——history 页的策略
    // 上下文模式与 anchor 端点同受两源限制（F4：paper 恒失败），paper 挂链
    // 即死链；uuid 缺失同样禁渲染（禁空链，同 strategyCtx 纪律）
    strategyHistoryPath() {
      const uuid = String((this.report && this.report.strategyUuid) || '').trim();
      if (!uuid || !['job', 'batch'].includes(this.source)) return '';
      // uuid 进 query 必须编码：登记表 id 理论上可含 URL 保留字，裸插值会改写字义
      return `/backtest/history?strategy_id=${encodeURIComponent(uuid)}`;
    },
    // 其余 links 去重（契约硬约束：同页字段禁双份）：uuid 可得时 report.links
    // 亦含同目标「策略编辑」链，与「打开策略」重复——按 to 相等过滤
    extraLinks() {
      const links = (this.report && this.report.links) || [];
      const ctx = this.strategyCtx;
      if (ctx) return links.filter((l) => l.to !== ctx.to);
      // uuid 缺失（未登记回落）时 report.js 会给裸 stem 回落链
      // /strategies/<strategy_id>/edit——strategy_id 可为工作台 stem / 语料 id，
      // 不是登记表主键，挂进档案链接区即死链。整类剔除，宁缺毋假
      return links.filter((l) => !/^\/strategies\/[^/]+\/edit$/.test(String((l && l.to) || '')));
    },
    // ‹› 钮组渲染门（三条件齐备才渲染，缺一即整组不出现）：
    // ① 报告加载成功（失败态不挂死链）；
    // ② source ∈ {job, batch}——anchor 端点仅收两形（F4：paper 恒 400，
    //    永挂失败钮是坑，禁渲染禁发请求）；
    // ③ 报告带策略身份 strategyUuid（HIGH-F1：scope=同策略——无策略身份
    //    不冒充同策略邻居，也不发无 scope 请求退化成全库时间线）
    canShowNeighbors() {
      if (!this.report || this.error) return false;
      if (!['job', 'batch'].includes(this.source)) return false;
      return !!String(this.report.strategyUuid || '').trim();
    },
  },
  watch: {
    // 单一 $route watch：原三个 watcher（params.id / params.runId / source）
    // 在同一次路由变化时会对同一 query 重复发请求——合并为一个入口，
    // 竞态由 load 内 reqSeq token 守卫（只应用最新一次响应）。
    $route() {
      // 邻居切换/路由重入回顶（文档流为 window 滚动，.app-main 无独立滚动容器）
      if (window.scrollTo) window.scrollTo(0, 0);
      this.load();
    },
  },
  mounted() {
    this.load();
  },
  beforeUnmount() {
    // 复制态复原定时器随组件销毁清理——防卸载后误写 data 与句柄泄漏
    if (this.copyTimer) clearTimeout(this.copyTimer);
  },
  methods: {
    // 打印：把视角落到纸上。浅底深字、隐导航/操作区/导出条由 src/theme/print.css
    // 在 @media print 内负责，本方法零副作用（不写 data，避免打印取消后留下脏状态）
    printReport() {
      if (typeof window === 'undefined' || typeof window.print !== 'function') return;
      window.print();
    },
    async load() {
      if (!this.source || !this.reportId) return;
      // 请求 token 守卫：路由连切/手动刷新并发时，旧请求的响应与
      // 收尾仅在仍属最新一次时生效（KlineTab.ensureLoaded 同款模式）。
      const seq = (this.reqSeq += 1);
      this.loading = true;
      this.error = '';
      // 换锚先清旧邻居：禁上一报告的邻居挂在新报告上（迟到响应由 seq 守卫丢弃）
      this.neighbors = { prev: null, next: null };
      this.neighborsState = 'idle';
      this.anchorFound = undefined;
      try {
        const report = await fetchReport(this.source, this.reportId);
        if (seq !== this.reqSeq) return; // 已被更新请求取代：迟到响应丢弃
        this.report = report;
        if (this.source === 'job') this.jobId = this.reportId;
        // fire-and-forget：邻居失败只降级钮本身（disabled+title），不进报告错误态
        this.loadNeighbors(seq);
      } catch (e) {
        if (seq !== this.reqSeq) return; // 被取代请求的失败同样丢弃
        const d = e && e.response && e.response.data;
        this.error = (d && d.error && (d.error.message || d.error))
          || (e && e.message) || '报告加载失败';
      } finally {
        if (seq === this.reqSeq) this.loading = false;
      }
    },
    // anchor 拼装（§5.1）：`${source}:${reportId}`——报告页 ‹› 切换数据面。
    // scope=同策略（HIGH-F1）：必带 strategy_id=报告 strategyUuid——不传后端
    // 回全库时间线（跨策略邻居是噪声）；渲染门已挡，此处双保险禁发无 scope 请求。
    async loadNeighbors(seq) {
      const scope = String((this.report && this.report.strategyUuid) || '').trim();
      if (!scope || !['job', 'batch'].includes(this.source)) return;
      this.neighborsState = 'loading';
      try {
        const res = await getRunNeighbors(
          `${this.source}:${this.reportId}`,
          { strategy_id: scope },
        );
        if (seq !== this.reqSeq) return; // 报告已被取代：迟到邻居响应丢弃
        const data = res || {};
        this.neighbors = { prev: data.prev || null, next: data.next || null };
        // anchor_found 三态（FX2-BE）：false=不在时间线（可能已归档）→ 双钮禁用；
        // true=真边界文案如常；undefined=旧后端未落此键，宽容按现逻辑（防先后序）
        this.anchorFound = data.anchor_found;
        this.neighborsState = 'ok';
      } catch (e) {
        if (seq !== this.reqSeq) return;
        this.neighborsState = 'error'; // 诚实降级：钮 disabled+title 说明
      }
    },
    neighborRow(side) {
      return (this.neighbors && this.neighbors[side]) || null;
    },
    neighborDisabled(side) {
      if (this.loading || this.neighborsState !== 'ok') return true;
      if (this.anchorFound === false) return true; // 不在当前时间线：双钮不可点
      const row = this.neighborRow(side);
      return !row || !row.report_path; // 边界 null / 缺报告路径均不可点
    },
    neighborTitle(side) {
      if (this.loading) return '加载中…';
      if (this.neighborsState === 'error') return '同策略邻居加载失败';
      if (this.neighborsState !== 'ok') return '加载中…'; // idle|loading 在途
      // anchor_found=false 与真边界区分：不再谎报「已是首/末条」（FX2-BE）
      if (this.anchorFound === false) return '该运行不在当前时间线（可能已归档）';
      const row = this.neighborRow(side);
      if (!row) {
        return side === 'prev' ? '没有更早的运行（已是时间线首条）' : '没有更晚的运行（已是时间线末条）';
      }
      if (!row.report_path) return '邻居缺少报告路径，无法切换';
      const label = side === 'prev' ? '上一次运行' : '下一次运行';
      const parts = [
        fmtEpochSec(row.created_at), row.status || '', truncateName(row.name),
      ].filter(Boolean);
      return `${label} · ${parts.join(' · ')}`;
    },
    goNeighbor(side) {
      if (this.neighborDisabled(side)) return;
      // 邻居行 report_path 直跳——$route watch 触发 load 即完成整链重载（连点安全：
      // 同路径重复 push 为 no-op 导航失败，异路径连切由 reqSeq 守卫收敛）
      this.$router.push(this.neighborRow(side).report_path);
    },
    async toggleLog() {
      this.showLog = !this.showLog;
      if (this.showLog && !this.logText) {
        try {
          const res = await getLog(this.jobId);
          const data = res.log || res.content || res.data || res;
          this.logText = typeof data === 'string' ? data
            : (data.text || JSON.stringify(data, null, 2));
          if (this.logText.length > 20000) {
            this.logText = '…（截断）\n' + this.logText.slice(-20000);
          }
        } catch (e) {
          this.logText = '';
        }
      }
    },
    // 完整运行 ID 复制（契约字段 4）：clipboard API 优先；不可用/被拒
    // （非安全上下文、权限拒绝）回落 execCommand 临时 textarea。成功才置
    // copied 自证 1800ms——双路皆败不改文案（不谎报已复制）
    async copyRunId() {
      const text = String((this.report && this.report.id) || '');
      if (!text) return; // 缺 ID 不造假复制（钮已有 v-if 门，此处双保险）
      let ok = false;
      const nav = typeof navigator !== 'undefined' ? navigator : null;
      if (nav && nav.clipboard && nav.clipboard.writeText) {
        try {
          await nav.clipboard.writeText(text);
          ok = true;
        } catch (e) { ok = false; } // 拒绝态落回落路径
      }
      if (!ok) ok = this.legacyCopy(text);
      if (!ok) return;
      this.copied = true;
      if (this.copyTimer) clearTimeout(this.copyTimer);
      this.copyTimer = setTimeout(() => {
        this.copied = false;
        this.copyTimer = null;
      }, 1800);
    },
    // execCommand 回落：离屏 readonly textarea 选中复制（不闪框、不夺滚动位）
    legacyCopy(text) {
      try {
        const ta = document.createElement('textarea');
        ta.value = text;
        ta.setAttribute('readonly', '');
        ta.style.position = 'fixed';
        ta.style.top = '-100px';
        ta.style.opacity = '0';
        document.body.appendChild(ta);
        ta.select();
        const ok = document.execCommand('copy');
        document.body.removeChild(ta);
        return ok;
      } catch (e) {
        return false;
      }
    },
  },
};
</script>

<style scoped>
/* 文档语法（路⑥ 同构对齐）：返回眉 → eyebrow → 大标 → mono 元信息行 + 右侧操作组；
   Z1 的 2px rule 下沿保留。页面外壳去侧 padding（.app-main 已供 sp-3），报头与正典列表页齐边 */
.unified-report-page { padding-bottom: 40px; max-width: var(--page-max); margin: 0 auto; }

/* 返回眉：mono 大写，常态 ink-3、hover accent。水平内缩必须与报头左内边距同值
   （var(--sp-3)）——本页外壳无侧 padding，缺它时返回眉落在 x=16 而报头每一行在 x=32，
   看着像掉在版心外（守卫 mastShrinkGuard.spec.js S3） */
.doc-back {
  display: inline-block; margin: 0 0 var(--sp-2); padding: 0 var(--sp-3);
  font-family: var(--font-mono); font-size: 10px; letter-spacing: 0.18em;
  text-transform: uppercase; color: var(--ink-3); text-decoration: none;
}
.doc-back:hover { color: var(--accent); }

.doc-mast {
  /* 页面底为 surface-2，报头供底对齐正典卡面（⑤M-4） */
  background: var(--surface);
}
.sec-eyebrow {
  margin: 0; font-family: var(--font-mono); font-size: 10px; letter-spacing: 0.18em;
  text-transform: uppercase; color: var(--ink-3);
}
/* 档案头 eyebrow 行：来源徽标居左、报告眉文案随右（契约字段 1 锚点） */
.dossier-eyebrow { display: flex; align-items: center; gap: var(--sp-1); }

.doc-title { margin: 2px 0 0; font-size: var(--fs-title); font-weight: 700; color: var(--ink); }
.doc-meta { margin: 4px 0 0; font-family: var(--font-mono); font-size: 11px; color: var(--ink-3); }
/* 档案元信息行（契约字段 4 锚点）：mono 单行语法不动；新增复制钮/状态徽
   同排后行距放宽——窄屏折行时钮与徽标不互相贴碰 */
.run-dossier-meta { line-height: 2; }

/* 完整 ID 复制钮：mono 降档小章语法，hover 走 accent；成功态靠文案自证不另配色 */
.copy-btn {
  padding: 1px 7px; border: 1px solid var(--hairline); border-radius: var(--radius-ctl);
  background: var(--surface); color: var(--ink-3);
  font-family: var(--font-mono); font-size: 10px; cursor: pointer;
  transition: color 0.15s ease, border-color 0.15s ease;
}
.copy-btn:hover { color: var(--accent); border-color: var(--accent); }

/* 运行 chips（契约字段 5）：hairline 小片语法，与 mono meta 行同调 */
.dossier-chips { margin-top: var(--sp-1); display: flex; flex-wrap: wrap; gap: var(--sp-1); }
.doc-meta-chip {
  padding: 1px 8px; border: 1px solid var(--hairline); border-radius: var(--radius-ctl);
  background: var(--surface-2); color: var(--ink-2);
  font-family: var(--font-mono); font-size: 11px;
}

/* 上下文链接区（契约字段 6）：单行排布可折行；项距用 sp-3 拉开可点目标 */
.dossier-links {
  margin-top: var(--sp-2); display: flex; flex-wrap: wrap;
  align-items: center; gap: var(--sp-1) var(--sp-3); font-size: 12px;
}
.link-btn { color: var(--accent); text-decoration: none; }
.link-btn:hover { text-decoration: underline; }

.sec-actions { display: flex; flex-direction: column; align-items: flex-end; gap: var(--sp-2); }
.tool-row { display: flex; align-items: center; gap: var(--sp-1); }

/* ‹› 邻居钮（§5.3）：字形窄钮，摘要走 title/aria-label（时间+状态+名称截断） */
.neighbor-btn { min-width: 30px; text-align: center; font-size: 14px; line-height: 1.2; }

/* 策略上下文（自 doc-meta 迁入 .dossier-links，全页唯一策略身份入口）：
   名称+链接同组 nowrap 防折行拆散，链接走 accent 语法（悬停下划线） */
.meta-strategy { white-space: nowrap; }
.meta-strategy-link { color: var(--accent); text-decoration: none; }
.meta-strategy-link:hover { text-decoration: underline; }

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
.btn:hover:not(:disabled) { border-color: var(--ink-3); background: var(--surface-2); }
.btn:active:not(:disabled) { background: var(--surface-2); }
.btn:disabled { opacity: 0.5; cursor: not-allowed; }
.btn-secondary { background: var(--surface); }
/* 次操作降档：透明底+hairline，hover 走 accent 语法 */
.btn-quiet { background: transparent; border-color: var(--hairline); }
.btn-quiet:hover:not(:disabled) { border-color: var(--accent); color: var(--accent); }

/* 状态徽章（3C 色语法冻结） */
.status-badge {
  display: inline-block; padding: 2px 9px; border-radius: var(--radius-ctl); font-size: 12px;
  background: var(--surface-2); color: var(--ink-2);
}
.status-badge.success { color: var(--ink-2); }
.status-badge.failed { color: var(--danger); font-weight: 700; }
.status-badge.failed::before { content: '✕ '; }
.status-badge.running { color: var(--accent); font-weight: 700; }

/* 来源徽标（契约字段 1）：mono 小章语法。三源同一中性徽——色不独载语义也不排高下，
   原 batch=accent 描边会被读成「批量比工作台重要」；唯 paper 是另一类运行载体，
   换材料（ink 反色实底）。本表与 BacktestHistory .source-badge 同构，跨页同义同色 */
.source-badge {
  display: inline-block; padding: 1px 7px;
  border: 1px solid var(--hairline); border-radius: var(--radius-ctl);
  font-family: var(--font-mono); font-size: 10px; letter-spacing: 0.08em;
  background: var(--surface-2); color: var(--ink-2);
}
.source-paper { background: var(--ink); color: var(--surface); border-color: var(--ink); }

.report-state { padding: 40px; text-align: center; color: var(--ink-2); font-size: 14px; }
.report-state.error { color: var(--danger); font-weight: 700; }
.report-state.error::before { content: '✕ '; }
.extra-section { margin-top: 18px; }
.extra-title { font-size: 13px; font-weight: 600; color: var(--ink); margin-bottom: 8px; }
.extra-pre {
  background: var(--canvas); color: var(--surface); border-radius: var(--radius-ctl); padding: 14px;
  font-size: 12px; line-height: 1.5; overflow: auto; max-height: 420px;
  white-space: pre-wrap; word-break: break-all; margin: 0;
}
</style>
