<template>
  <div class="history-page">
    <!-- Z1 档案报头（正典 .sec-mast 同谱：eyebrow→大字→folio 计数竖排居左，
         AUTO·3s 脉冲徽与查询/返回钮归条右）。W1-7 命令条形态退役：旧形态把报头
         留在卡面之外，与下方带边框卡面并存 → 同页两套容器语法，主题断裂 -->
    <header class="page-mast archive-mast">
      <div class="mast-id">
        <p class="mast-kicker">Unified Run History</p>
        <h2 class="mast-title">统一运行史中心</h2>
        <p class="mast-count"><span class="folio">{{ runsTotal }}</span> 条运行</p>
      </div>
      <div class="mast-side">
        <!-- 自动刷新可视化（纯展示）：当前窗口有 queued/running 在跑才亮；轮询本身是数据刷新，
             不受 prefers-reduced-motion 影响（退化只作用于动画） -->
        <span v-if="hasActiveRuns" class="auto-badge"
              title="检测到 queued / running 运行，状态将每 3 秒自动轮询刷新">
          <span class="auto-dot" aria-hidden="true"></span>AUTO · 3s
        </span>
        <div class="tool-row">
          <button class="btn btn-secondary btn-quiet" :disabled="runsLoading" @click="handleRefresh">
            {{ runsLoading ? '查询中...' : '查询' }}
          </button>
          <button class="btn btn-secondary btn-quiet" type="button" @click="handleGoBack">返回上一页</button>
        </div>
      </div>
    </header>

    <!-- Z1.5 策略上下文条（仅 ?strategy_id= 上下文模式）：meta.strategy 名称 + 引擎徽
         +「回编辑」（meta.strategy.id 存在才渲染 → /strategies/<uuid>/edit）
         +「退出上下文」（router.replace 去 query）。meta 为 null 降级：显示原始 id、回编辑钮不渲染 -->
    <div v-if="contextStrategyId" class="context-bar" data-testid="strategy-context-bar">
      <span class="context-kicker">Strategy Context</span>
      <span class="context-divider" aria-hidden="true"></span>
      <span class="context-name" :title="contextStrategyId">{{ contextStrategyName }}</span>
      <span v-if="contextStrategyEngine" class="engine-badge"
            :title="`引擎 ${contextStrategyEngine}`">{{ contextStrategyEngine }}</span>
      <span class="context-spacer" aria-hidden="true"></span>
      <button v-if="contextEditId" class="btn btn-quiet btn-mini" type="button"
              data-testid="context-edit-btn" title="返回该策略编辑器"
              @click="goEditContext">回编辑</button>
      <button class="btn btn-quiet btn-mini" type="button"
              data-testid="context-exit-btn" title="退出策略上下文，回到全库时间线"
              @click="exitContext">退出上下文</button>
    </div>

    <!-- Z2 状态汇总带：归一词表六格（已加载窗口本地 reduce，披露 title 继承），
         失败格点击 → status=failed 透传统一端点 -->
    <div class="band-row">
      <JobStatusBand :runs="runs" :status-filter="statusFilter" @toggle-failed="handleBandToggleFailed" />
    </div>

    <!-- Z3 检索条：策略下拉变更 → router.replace 写 ?strategy_id 进上下文（URL 可分享）；
         状态选项 = 归一词表，服务器端过滤透传 -->
    <div class="filter-bar">
      <label class="filter-kicker" for="history-strategy">Strategy</label>
      <select
        id="history-strategy"
        v-model="contextStrategyId"
        class="filter-select"
        data-testid="strategy-select"
        :disabled="loadingStrategies"
        @change="handleStrategyChange"
      >
        <option value="">全部策略</option>
        <option v-for="item in strategyOptions" :key="item.id" :value="item.id">
          {{ item.id }}
        </option>
      </select>
      <label class="filter-kicker" for="history-status">Status</label>
      <select
        id="history-status"
        v-model="statusFilter"
        class="filter-select"
        data-testid="status-filter"
        @change="handleStatusFilterChange"
      >
        <option value="">全部</option>
        <option value="queued">queued</option>
        <option value="running">running</option>
        <option value="success">success</option>
        <option value="failed">failed</option>
        <option value="cancelled">cancelled</option>
        <option value="no_trade">no_trade</option>
      </select>
    </div>

    <p v-if="listError" class="error-line">{{ listError }}</p>
    <p v-if="locateNotice" class="hint-line">{{ locateNotice }}</p>
    <!-- 行内 toast（StrategyBatchDetail 同谱）：删除结果反馈，4s 自动消隐 -->
    <div v-if="toast" class="inline-toast" :class="toastType" data-testid="history-toast"
         role="status">{{ toast }}</div>

    <div class="content-grid" :class="{ 'runs-collapsed': runsPanelCollapsed }">
      <!-- Z4 运行时间线：两源合并行（source 徽 工作台/批量回测；batch 链 run 首次入列），
           字段全部映射统一行契约（api/runs.js 头注） -->
      <section v-if="!runsPanelCollapsed" class="panel runs-panel">
        <div class="panel-kicker">
          <span class="kicker-label">Run Timeline · 运行时间线</span>
          <span class="kicker-folio">{{ runsTotal }}</span>
          <button class="panel-collapse" type="button" title="折叠运行时间线面板" @click="toggleRunsPanel(true)">收起 ‹</button>
        </div>

        <div class="table-scroll">
          <table class="table" data-testid="runs-table">
            <colgroup>
              <col class="col-state"><col class="col-source"><col class="col-strategy">
              <col class="col-run"><col class="col-time"><col class="col-duration">
              <col class="col-metrics"><col class="col-ops">
            </colgroup>
            <thead>
              <tr>
                <th>状态</th>
                <th>来源</th>
                <th>策略</th>
                <th>运行</th>
                <!-- 排序 th 正典（ReportLibrary/StrategyBatch 同源）：tabindex+aria-sort+Enter/Space；
                     排序作用于当前页已加载窗口（后端默认 epoch 降序，缺值恒居尾） -->
                <th v-for="col in sortableCols" :key="col.key" class="sortable" tabindex="0"
                    :aria-sort="runSort.key === col.key ? (runSort.dir === 'asc' ? 'ascending' : 'descending') : 'none'"
                    title="点击按此列排序（当前页窗口）"
                    @click="setRunSort(col.key)"
                    @keydown.enter.prevent="setRunSort(col.key)"
                    @keydown.space.prevent="setRunSort(col.key)">{{ col.label }}<span class="sort-mark">{{ sortMark(col.key) }}</span></th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              <tr v-if="runsLoading">
                <td colspan="8" class="empty-cell">加载中...</td>
              </tr>
              <tr v-else-if="!runs.length">
                <td colspan="8" class="empty-cell">
                  <template v-if="statusFilter || contextStrategyId">当前条件下暂无运行记录</template>
                  <template v-else>暂无运行记录</template>
                </td>
              </tr>
              <tr
                v-for="run in displayRuns"
                :key="`${run.source}:${run.id || run.job_id}`"
                data-testid="run-row"
                class="data-row"
                :class="{ 'is-selected': selectedRunId === rowKey(run) }"
                @click="handleSelectRun(run)"
              >
                <td class="cell-state">
                  <!-- 色不独载语义：状态点带状态词 title，状态词本体随行呈现；
                       未知状态（词表外/缺值）归一 'unknown' → 词位 '—'+title 未知状态（F5 禁造数） -->
                  <span class="state-cell">
                    <span class="status-dot" :class="statusTagClass(run.status)" :title="statusTitleText(run.status)" aria-hidden="true"></span>
                    <span class="status-tag" :class="statusTagClass(run.status)" :title="statusTitleText(run.status)">{{ statusDisplayText(run.status) }}</span>
                  </span>
                </td>
                <td class="cell-source">
                  <span class="source-badge" :class="'source-' + run.source"
                        :title="sourceTitle(run.source)">{{ sourceLabel(run.source) }}</span>
                </td>
                <td class="cell-strategy">
                  <div class="strategy-name-row">
                    <span class="strategy-name" :title="run.name || run.strategy_id || '-'">{{ run.name || run.strategy_id || '-' }}</span>
                    <span v-if="run.engine" class="engine-badge" :title="`引擎 ${run.engine}`">{{ run.engine }}</span>
                  </div>
                  <div class="strategy-sub mono" :title="run.strategy_id || '-'">{{ run.strategy_id || '-' }}</div>
                </td>
                <td class="cell-run">
                  <div class="run-id-row">
                    <span class="mono run-id" :title="runIdentityId(run) || '-'">{{ runIdentityId(run) || '-' }}</span>
                    <button v-if="runIdentityId(run)" class="row-action" type="button" title="复制运行 ID" @click.stop="copyJobId(runIdentityId(run))">复制</button>
                  </div>
                </td>
                <td class="cell-time" :title="`开始于 ${formatEpochTime(run.created_at)}`">
                  <span class="time-line mono">{{ formatEpochTime(run.created_at) }}</span>
                </td>
                <td class="cell-duration" :title="`耗时 ${formatRunSeconds(run.run_seconds)}`">
                  <span class="duration-line mono">{{ formatRunSeconds(run.run_seconds) }}</span>
                </td>
                <!-- 该列按 total_return 排序、列名即「总收益」→ 单元格只摆它所排的那个值。
                     原样把四项指标平进 15% 列宽：列名在表头与单元格各写一遍（冗余），
                     且被 ellipsis 截成「总收益 3.10% · 年…」读不全（2026-12-19 截图自查）。
                     信息不丢：整行四项全文留 :title，选中后进详情面板按语义分组看全 -->
                <td class="cell-metrics" :title="metricCellText(run)">
                  <span class="metrics-line" :class="primaryMetric(run) ? metricTone(primaryMetric(run)) : ''">{{ primaryMetricText(run) }}</span>
                </td>
                <td class="row-actions" @click.stop>
                  <button class="row-action" type="button" title="查看运行详情" @click.stop="handleSelectRun(run)">查看</button>
                  <button
                    v-if="canViewReport(run)"
                    class="row-action"
                    type="button"
                    title="打开完整报告页"
                    @click.stop="openReport(run)"
                  >报告</button>
                </td>
              </tr>
            </tbody>
          </table>
        </div>

        <!-- 页码器：total = 后端过滤后真数（offset 分页在册语义） -->
        <div class="pager" v-if="runsTotalPages > 1">
          <button class="btn" :disabled="runsPage <= 1 || runsLoading" @click="goPrevRunsPage">‹ 上一页</button>
          <div class="pager-meta">
            第 {{ runsPage }} / {{ runsTotalPages }} 期
            <span class="pager-split">·</span>
            共 {{ runsTotal }} 条
          </div>
          <button class="btn" :disabled="runsPage >= runsTotalPages || runsLoading" @click="goNextRunsPage">下一页 ›</button>
        </div>
      </section>

      <section v-else class="panel runs-collapsed-panel">
        <button class="panel-expand" type="button" title="展开运行时间线" @click="toggleRunsPanel(false)">› 展开运行时间线</button>
        <!-- 折叠态必须继续报数：收起后用户仍要知道这里有多少条运行。
             原实现只留一根竖排文字的窄轨，收起后整页塌成一条无信息空柱 -->
        <span class="folio">{{ runsTotal }}</span>
        <span class="meta-text">条运行</span>
      </section>

      <!-- Z5 运行详情：档案明细层（tab 导航 + 概览/交易/日志/性能，W1-7 形态保留），
           顶部升级为运行档案：eyebrow（来源徽/范围钮）+ 状态/操作行 + dossier 字段区
           + 行级 metrics 摘要条——契约字段单处呈现（去重优先于新增） -->
      <section class="panel detail-panel">
        <div class="panel-kicker">
          <span class="kicker-label">Run Detail · 运行详情</span>
        </div>

        <div v-if="!selectedRun" class="empty-block">点击运行时间线中的行查看详情。</div>
        <template v-else>
          <!-- 档案 eyebrow 行（契约字段 1/6）：来源徽居左——读者先辨运行来源再读档案
               （报告页 dossier-eyebrow 同谱）；居右为同策略范围钮——行 scope 与当前
               上下文相等=冗余切换、为空=无 scope 可切，均不渲染。运行 ID 自
               panel-kicker 移入 dossier：同一身份只呈现一次 -->
          <div class="detail-eyebrow">
            <span class="source-badge" :class="'source-' + selectedRun.source"
                  :title="sourceTitle(selectedRun.source)">{{ sourceLabel(selectedRun.source) }}</span>
            <button
              v-if="canSwitchScope(selectedRun)"
              class="btn btn-quiet btn-mini"
              type="button"
              data-testid="history-strategy-scope-btn"
              title="切换运行史范围到该策略"
              @click="goStrategyScope"
            >查看同策略运行史</button>
          </div>

          <div class="detail-top-row">
            <span class="detail-status-group">
              <span class="status-tag" :class="statusTagClass(selectedRun.status)" :title="statusTitleText(selectedRun.status)">{{ statusDisplayText(selectedRun.status) }}</span>
            </span>
            <div class="detail-time-row">
              <!-- 报告直达升主操作钮（accent 语义色，档案区唯一正向出口）；openReport 为
                   编程式跳转（$router.push）→ 保留按钮形式而非 router-link。运行时间/耗时
                   两 meta 移入 dossier（同值禁两处重复） -->
              <button
                v-if="selectedRun.report_path"
                class="btn btn-secondary btn-mini detail-report-btn"
                type="button"
                data-testid="detail-open-report"
                title="打开完整报告页"
                @click="openReport(selectedRun)"
              >查看完整报告</button>
              <!-- 删除入口（协调者裁定：旧页能力不得在新中心消失）：job 源终态行
                   专用，两步内联确认（禁 window.confirm）；batch 源不显（删除语义未定义） -->
              <button
                v-if="canDeleteSelectedRun"
                class="btn btn-secondary btn-mini detail-delete-btn"
                :class="{ 'is-confirm': deleteConfirmActive }"
                type="button"
                data-testid="delete-run-btn"
                :disabled="deleting"
                :title="deleteConfirmActive ? '再次点击确认删除（5 秒内有效，超时复位）' : '删除该运行（任务与结果一并移除）'"
                @click="handleDeleteRunClick"
              >{{ deleting ? '删除中...' : (deleteConfirmActive ? '确认删除？' : '删除该运行') }}</button>
            </div>
          </div>

          <!-- 档案字段区（契约字段 3/4）：label/value 两列 mono 语法；缺值整行不渲染
               （F5 禁造数同纪律——空值宁缺毋假）。全部取自统一行契约字段，零新增请求 -->
          <div class="detail-dossier" data-testid="detail-dossier">
            <!-- 「策略」行只呈 name（不再 name||strategy_id 兜底）：未登记行的
                 strategy_id 由下一行「策略 ID」唯一承载，否则 name 缺省时两行
                 打印同一个字符串（同页同值双份）；engine/打开策略与本行解耦 -->
            <div v-if="selectedRun.name || selectedRun.engine || selectedRun.strategy_uuid" class="dossier-row">
              <span class="dossier-label">策略</span>
              <span class="dossier-value mono">
                <span v-if="selectedRun.name" :title="selectedRun.name">{{ selectedRun.name }}</span>
                <span v-if="selectedRun.engine" class="engine-badge" :title="`引擎 ${selectedRun.engine}`">{{ selectedRun.engine }}</span>
                <!-- 打开策略（契约字段 3）：仅登记表 uuid（strategy_uuid）可得才渲染——
                     strategy_id 可为工作台 stem / 语料 id，不能直挂编辑路由；禁死链 -->
                <button
                  v-if="selectedRun.strategy_uuid"
                  class="row-action"
                  type="button"
                  data-testid="detail-open-strategy"
                  title="打开该策略的统一编辑器"
                  @click="goEditSelectedStrategy"
                >打开策略</button>
              </span>
            </div>
            <div v-if="selectedRun.strategy_id" class="dossier-row">
              <span class="dossier-label">策略 ID</span>
              <span class="dossier-value mono" :title="selectedRun.strategy_id">{{ selectedRun.strategy_id }}</span>
            </div>
            <div v-if="runIdentityId(selectedRun)" class="dossier-row">
              <span class="dossier-label">运行 ID</span>
              <span class="dossier-value mono" :title="runIdentityId(selectedRun)">
                {{ runIdentityId(selectedRun) }}
                <!-- 复制入口（契约字段 4）：长 ID 肉眼难抄全，一键取全文；复用时间线
                     copyJobId；行门即值门（两 id 全缺整行不渲染，禁空钮） -->
                <button
                  class="row-action"
                  type="button"
                  data-testid="detail-copy-run-id"
                  title="复制完整运行 ID"
                  @click="copyJobId(runIdentityId(selectedRun))"
                >复制</button>
              </span>
            </div>
            <!-- 工作台 Job 行：仅当它与运行身份 ID 不同才成行（= batch 源——批量 run
                 与其派生的工作台 job 是两个不同实体）；job 源两者恒同值 → 单行 -->
            <div v-if="runJobId(selectedRun)" class="dossier-row">
              <span class="dossier-label">工作台 Job</span>
              <span class="dossier-value mono" :title="runJobId(selectedRun)">{{ runJobId(selectedRun) }}</span>
            </div>
            <div v-if="selectedRun.created_at" class="dossier-row">
              <span class="dossier-label">开始时间</span>
              <span class="dossier-value mono">{{ formatEpochTime(selectedRun.created_at) }}</span>
            </div>
            <!-- job 侧 run_seconds 恒 null（后端禁造数）→ 该行不渲染；0 是合法值照常呈现 -->
            <div v-if="selectedRun.run_seconds !== null && selectedRun.run_seconds !== undefined" class="dossier-row">
              <span class="dossier-label">耗时</span>
              <span class="dossier-value mono">{{ formatRunSeconds(selectedRun.run_seconds) }}</span>
            </div>
          </div>

          <!-- 行级指标摘要（统一行契约 metrics，两链产物同构；缺项不渲染）：
               mono 标签 + tabular-nums 值 + 行 hairline。原带边框 chip 族退役——
               方框把每个数封成孤岛，既无法纵向对齐比较，也没有主次。
               出场条件收口（2026-12-19 用户点名「同一组数字连着出现两次」）：详情结果面板
               在场时不出——总收益/年化/最大回撤/夏普四项与「收益概览」头版同源，同值禁两处
               重复（本文件 dossier 同判例：两 meta 移入 dossier）。结果未就绪/加载/出错时
               它仍是唯一可见的指标信号，必须留着 -->
          <div v-if="rowMetricChips.length && !resultPanelVisible" class="detail-metrics" data-testid="detail-metrics-strip">
            <div v-for="chip in rowMetricChips" :key="chip.key" class="metric-line">
              <span class="metric-name">{{ chip.label }}</span>
              <span class="metric-num" :class="metricTone(chip)">{{ chip.text }}</span>
            </div>
          </div>

          <div v-if="detailLoading" class="empty-block">详情加载中...</div>
          <div v-else-if="detailError" class="error-line">{{ detailError }}</div>
          <div
            v-else-if="!isReadyStatus(selectedRun.status) || detailNotReady"
            class="empty-block"
            data-testid="result-not-ready"
          >
            结果未就绪，运行完成后会自动加载详情。
          </div>
          <!-- 终态行 job_id 为空（脏库可达）：fetchDetailResult 的 !jobId 早退是正确行为，
               但此时结果面板永远不会加载——若放任掉进 v-else 会渲染一张无任何解释的
               空卡，用户看不出为什么是空的。故单独一个诚实态，讲清是什么/为什么/影响什么 -->
          <div v-else-if="!selectedRun.job_id" class="empty-block" data-testid="result-no-job">
            该运行没有关联的工作台任务标识（job_id 为空），结果明细无法加载；上方档案区与行级指标摘要不受影响（数据来自运行行本身）。
          </div>
          <section v-else class="detail-layout">
            <aside class="detail-nav">
              <button
                v-for="item in detailNavItems"
                :key="item.key"
                class="detail-nav-item"
                :class="{ active: activeDetailTab === item.key }"
                type="button"
                @click="setActiveDetailTab(item.key)"
              >
                {{ item.label }}
              </button>
            </aside>

            <main class="detail-content">
              <section v-show="activeDetailTab === 'overview'" class="detail-section">
                <!-- 概览分两层：头版两个大字指标定主次，其余进语义分组表。
                     六个同尺寸方块等于没有重点（「不知道看哪个」的根因） -->
                <div v-if="summaryHeadline.length" class="metric-headline">
                  <div v-for="item in summaryHeadline" :key="item.key" class="metric-headline-item">
                    <p class="metric-headline-label">{{ item.label }}</p>
                    <p class="metric-headline-value" :class="metricTone(item)">
                      {{ formatRowValue(item) }}
                    </p>
                  </div>
                </div>
                <div v-if="summaryGroups.length" class="metric-groups" data-testid="overview-groups">
                  <section v-for="group in summaryGroups" :key="group.key" class="metric-group">
                    <p class="metric-group-title">{{ group.label }}</p>
                    <div v-for="item in group.items" :key="item.key" class="metric-line">
                      <span class="metric-name">{{ item.label }}</span>
                      <span class="metric-num" :class="metricTone(item)">
                        {{ formatRowValue(item) }}
                      </span>
                    </div>
                  </section>
                </div>
                <div v-if="!summaryCards.length" class="empty-block">暂无概览指标</div>

                <div class="result-section">
                  <div class="section-sub-title">收益曲线（策略 / 基准）</div>
                  <div v-if="hasEquityData" class="chart-wrap">
                    <canvas ref="equityChart" data-testid="equity-chart"></canvas>
                  </div>
                  <div v-else class="empty-block">暂无收益曲线数据</div>
                </div>
              </section>

              <section v-show="activeDetailTab === 'trades'" class="detail-section">
                <div class="section-sub-title section-sub-title-row">
                  <span>交易详情</span>
                  <span class="meta-text">共 {{ detailTradeTotal }} 条</span>
                </div>

                <div v-if="tradeRows.length" class="table-wrap trades-table-wrap">
                  <table class="data-table trades-data-table">
                    <thead>
                      <tr>
                        <th v-for="col in tradeDisplayColumns" :key="`trade-col-${col.key}`">{{ col.label }}</th>
                      </tr>
                    </thead>
                    <tbody>
                      <tr v-for="(row, idx) in tradeRows" :key="`trade-row-${idx}`">
                        <td v-for="col in tradeDisplayColumns" :key="`trade-cell-${idx}-${col.key}`">
                          {{ formatTradeCellValue(resolveTradeValue(row, col), col) }}
                        </td>
                      </tr>
                    </tbody>
                  </table>
                </div>
                <div v-else class="empty-block">暂无交易数据</div>

                <div class="pagination" v-if="detailTradeTotalPages > 1">
                  <button class="btn btn-secondary" :disabled="detailPage <= 1 || detailLoading" @click="goPrevDetailPage">上一页</button>
                  <span>第 {{ detailPage }} / {{ detailTradeTotalPages }} 页（共 {{ detailTradeTotal }} 条）</span>
                  <button class="btn btn-secondary" :disabled="detailPage >= detailTradeTotalPages || detailLoading" @click="goNextDetailPage">下一页</button>
                </div>
              </section>

              <section v-show="activeDetailTab === 'logs'" class="detail-section">
                <div class="section-sub-title section-sub-title-row">
                  <!-- 词表对齐 UnifiedReport（审③ Minor）：任务日志 → 运行日志 -->
                  <span>运行日志</span>
                  <button
                    class="btn btn-secondary btn-mini"
                    type="button"
                    :disabled="detailLogLoading"
                    @click="fetchDetailLog()"
                  >
                    {{ detailLogLoading ? '加载中...' : '刷新日志' }}
                  </button>
                </div>
                <div v-if="detailLogError" class="error-line">{{ detailLogError }}</div>
                <pre class="log-block">{{ detailLogText || '暂无日志' }}</pre>
              </section>

              <section v-show="activeDetailTab === 'performance'" class="detail-section">
                <div class="section-sub-title section-sub-title-row">
                  <span>性能分析</span>
                  <span class="meta-text">共 {{ performanceRows.length }} 项</span>
                </div>
                <!-- 16 项指标按「收益 → 风险 → 单位风险收益 → 相对基准 → 交易」
                     的审阅顺序分组呈现，组即导航、组内 hairline 便于纵向扫读 -->
                <div v-if="performanceRows.length" class="metric-groups" data-testid="performance-groups">
                  <section v-for="group in performanceGroups" :key="group.key" class="metric-group">
                    <!-- 次要组（周期口径/账户/其他）标题即开关：默认折叠，计数常驻
                         ——收起也要知道这里躺着多少项，不靠「点开才发现有东西」 -->
                    <button
                      v-if="group.secondary"
                      type="button"
                      class="metric-group-title metric-group-toggle"
                      :aria-expanded="isMetricGroupOpen(group) ? 'true' : 'false'"
                      :aria-controls="`metric-group-${group.key}`"
                      @click="toggleMetricGroup(group)"
                    >
                      {{ group.label }}
                      <span class="metric-group-count">
                        {{ group.items.length }}<span aria-hidden="true">{{ isMetricGroupOpen(group) ? ' ▾' : ' ▸' }}</span>
                      </span>
                    </button>
                    <p v-else class="metric-group-title">
                      {{ group.label }}
                      <span class="metric-group-count">{{ group.items.length }}</span>
                    </p>
                    <!-- 展开区带 id：折叠钮靠 aria-controls 指过来，读屏能从
                         「周期口径 17 ▸」直接跳到被控内容 -->
                    <div
                      v-if="isMetricGroupOpen(group)"
                      :id="`metric-group-${group.key}`"
                      class="metric-group-body"
                    >
                      <div v-for="item in group.items" :key="item.key" class="metric-line">
                        <span class="metric-name">{{ item.label }}</span>
                        <span class="metric-num" :class="metricTone(item)">
                          {{ formatRowValue(item) }}
                        </span>
                      </div>
                    </div>
                  </section>
                </div>
                <div v-else class="empty-block">暂无性能指标</div>
              </section>
            </main>
          </section>
        </template>
      </section>
    </div>
  </div>
</template>

<script>
import JobStatusBand from '@/components/backtest/JobStatusBand.vue';
import Chart from 'chart.js/auto';
import { listStrategies, getResult, getLog, deleteJob } from '@/api/backtest';
import { listRuns } from '@/api/runs';
import {
  getStrategyRenameMap,
  resolveCurrentStrategyId,
  syncStrategyRenameMap
} from '@/utils/strategyRenameMap';
import {
  readChartTokens, applyChartJsDefaults, seriesLine, areaFill, onThemeFlip
} from '@/theme/chartTheme';
import { returnToPctPoints } from '@/lib/returnUnits';

/* 统一运行史中心（规格 2026-12-19-unified-strategy-subsystem.md §5.2，H2 能力波）。
   数据路径整体切到统一端点 GET /api/backtest/runs（api/runs.js listRuns）：
   - 双模态：无 ?strategy_id = 档案模式（全库两源时间线，batch 链 run 首次入列）；
     ?strategy_id = 策略上下文模式（上下文条 + 汇总带/列表限定该策略）。
   - 退役（本页数据路径重建，旧端点函数本身保留他处在用）：
     per-strategy jobs 双路拉取、别名 200×500 全量循环（后端 registry 反查归一含改名别名）、
     批量策略短路及其空态引导（统一端点已含 batch 源，分叉不复存在）、前端假分页/合并排序。
   - 行契约见 api/runs.js 头注：{source:'job'|'batch', id, job_id, strategy_id,
     strategy_uuid, name, engine, status(归一词表), created_at(epoch 秒), run_seconds,
     metrics, report_path}。信封契约（后端 H1 已钉死并有测试锁键集）：平铺包
     {ok, runs, total, limit, offset}；带 strategy_id 时加 meta:{strategy:{id,name,engine}|null}
     ——策略解析不到不 404，是 200 + runs:[] + meta.strategy:null，上下文条按 null 降级。
     job 侧 run_seconds 恒 null（禁造数），耗时列渲染 '—'。 */

const ACTIVE_STATUSES = new Set(['queued', 'running']);
const READY_STATUSES = new Set(['success', 'no_trade']);
// 归一词表六值（api/runs.js 头注钉死；JobStatusBand 六格同源）
const RUN_STATUS_VOCAB = new Set(
  ['queued', 'running', 'success', 'failed', 'cancelled', 'no_trade']
);
// 归一词表兼容映射（后端已归一 FINISHED→success，前端仅兜底历史词形）
const RUN_STATUS_ALIASES = { finished: 'success' };
// 可排序列 = 已加载窗口内真实存在的数据（默认序 = 后端 epoch 降序 + id tie-break）
const SORTABLE_RUN_COLS = [
  { key: 'created_at', label: '时间' },
  { key: 'run_seconds', label: '耗时' },
  { key: 'total_return', label: '总收益' }
];
// 行级指标摘要 chip：行契约 metrics 四键固定（H1 钉死），缺任一即 null → 该 chip 不渲染
const ROW_METRIC_CHIP_DEFS = [
  // signed=值的正负可直接判好坏，才允许上涨跌色（A 股语法：--up 红涨 / --down 绿跌）。
  // 最大回撤是风险量级、夏普可正可负但非盈亏本体，都不着色——色不独载易误读的判断
  { key: 'total_return', label: '总收益', paths: ['total_return'], percent: true, signed: true },
  { key: 'annual_return', label: '年化', paths: ['annual_return'], percent: true, signed: true },
  { key: 'max_drawdown', label: '最大回撤', paths: ['max_drawdown'], percent: true, signed: false },
  { key: 'sharpe', label: '夏普', paths: ['sharpe'], percent: false, signed: false }
];

// 指标分组词表（性能分析 / 概览共用）：16 项指标平铺成一堆同尺寸方块时读者无从
// 下手，按「赚了多少 → 冒了多大险 → 单位风险赚多少 → 相对基准如何 → 交易层面」
// 的审阅顺序分组，顺序即阅读顺序；未归类键一律落 other，禁静默丢数
const METRIC_GROUP_DEFS = [
  { key: 'returns', label: '收益表现' },
  { key: 'risk', label: '风险' },
  { key: 'risk_adj', label: '单位风险收益' },
  { key: 'benchmark', label: '相对基准' },
  { key: 'trading', label: '交易特征' },
  // 次要组＝查阅型数据：同一指标的周/月频变体与账户量级（真契约 50 个数值键里
  // 这两组占 26 个）。默认折叠，否则和主口径同屏平铺时把重点全淹了
  { key: 'frequency', label: '周期口径', secondary: true },
  { key: 'account', label: '账户与资金', secondary: true },
  // 「其他指标」＝归不进上面任何语义组的兜底：同样默认折叠，
  // 让「未分类」不得与主口径争版面
  { key: 'other', label: '其他指标', secondary: true }
];

// 账户量级键（资金/份额/初始资金按市场拆分）：是账户状态不是绩效指标，
// 单独成组，不得混进收益/风险里比较。cash/total_value/units/unit_net_value/
// stock/future 已有 def（def 先消费，不会走到这里），本集合实际只兜底
// starting_cash 这类无 def 的账户键——删 def 不会自动回落到这里，别想当然
const ACCOUNT_SUMMARY_KEYS = new Set([
  'cash', 'total_value', 'units', 'unit_net_value', 'starting_cash', 'stock', 'future'
]);

// 词表外键的分组推断：周期口径看前缀（weekly_/monthly_），账户口径看键集，
// 两条都不中才落「其他指标」——既不静默丢数，也不假装知道它的语义
function classifySummaryMetricGroup(key) {
  const normalized = String(key || '').toLowerCase();
  if (/^(weekly|monthly)_/.test(normalized)) {
    return 'frequency';
  }
  if (ACCOUNT_SUMMARY_KEYS.has(normalized)) {
    return 'account';
  }
  return 'other';
}

function rowKeyOf(row) {
  if (!row) {
    return '';
  }
  return String(row.job_id || `${row.source}:${row.id}`);
}

// F5 禁造数：空值/词表外值归一 'unknown'（渲染 '—'+title 未知状态，色不独载）——
// 旧行为伪 'queued' 会把垃圾行拖进 3s 轮询并误导状态过滤；历史词形仅兜底 finished
function normalizeRunStatus(value) {
  const status = String(value || '').trim().toLowerCase();
  if (!status) {
    return 'unknown';
  }
  if (RUN_STATUS_ALIASES[status]) {
    return RUN_STATUS_ALIASES[status];
  }
  return RUN_STATUS_VOCAB.has(status) ? status : 'unknown';
}

function unwrapPayload(payload) {
  if (!payload || typeof payload !== 'object') {
    return payload;
  }
  if (Array.isArray(payload)) {
    return payload;
  }
  if (payload.data !== undefined && payload.data !== null) {
    return payload.data;
  }
  return payload;
}

function normalizeStrategyOptions(payload) {
  const root = unwrapPayload(payload);
  const source = Array.isArray(root)
    ? root
    : (Array.isArray(root?.strategies)
      ? root.strategies
      : (Array.isArray(root?.items)
        ? root.items
        : (Array.isArray(root?.strategy_list)
          ? root.strategy_list
          : (Array.isArray(root?.list)
            ? root.list
            : (Array.isArray(root?.rows) ? root.rows : [])))));

  const dedup = new Map();
  source.forEach((item) => {
    if (typeof item === 'string') {
      const id = item.trim();
      if (id) {
        dedup.set(id, { id });
      }
      return;
    }
    if (!item || typeof item !== 'object') {
      return;
    }
    const id = String(item.id || item.strategy_id || item.strategyId || item.name || '').trim();
    if (!id) {
      return;
    }
    dedup.set(id, { ...item, id });
  });

  return Array.from(dedup.values());
}

function toNumberOrNull(value) {
  if (value === null || value === undefined) {
    return null;
  }
  // 布尔不是数：Number(true)=1 会把开关字段读成 0/1 混进排序与着色
  if (typeof value === 'boolean') {
    return null;
  }
  const text = typeof value === 'string' ? value.trim() : value;
  // 纯空白串不是数：Number('   ')=0 等于凭空造一个 0
  if (text === '') {
    return null;
  }
  const num = Number(text);
  return Number.isFinite(num) ? num : null;
}

// 百分口径按源契约判定，不按值猜量纲（全站正典 returnToPctPoints）。本页数据面
// 只有 job|batch 两源（listRuns 行契约 source ∈ job|batch，详情走 getResult(jobId)），
// 二者收益/风险键一律是分数——returnUnits.js 头注 2026-12-17 逐行核实过后端，
// 本仓语料亦实测（11 个 job summary + 30 条 batch 行 metrics 全为分数）。
// 原 |n|<=2 试探是全站最后一处「按值猜单位」，会把 ≥200% 的累计型指标少显示 100 倍
// （excess_cum_returns=3.1 曾渲染成 3.10%）。已 ×100 的 paper 源不进本页。
// 排印与着色共用本函数，保证「显示的数」与「染的色」永远同号。
const METRIC_PCT_SOURCE = 'job';

function toDisplayedNumber(value, isPercent = false) {
  return isPercent ? returnToPctPoints(value, METRIC_PCT_SOURCE) : toNumberOrNull(value);
}

// 渲染位的舍入阈值：两位小数（百分）/ 四位小数（比率）低于此值就显示成 0
function displayEpsilon(isPercent) {
  return isPercent ? 0.005 : 0.00005;
}

function formatDisplayedNumber(value, isPercent) {
  const shown = toDisplayedNumber(value, isPercent);
  if (shown === null) {
    return 'N/A';
  }
  // 舍入到 0 就写 0：-0.00004 不是「-0.00%」，负号在这里没有信息量只有噪声
  const normalized = Math.abs(shown) < displayEpsilon(isPercent) ? 0 : shown;
  if (isPercent) {
    return `${normalized.toFixed(2)}%`;
  }
  return normalized.toFixed(4).replace(/\.?0+$/, '');
}

// 固定小数位（不去尾零）：单位净值这类指标的尾零是口径本身——1.0300 是「4 位精度」
// 的承诺，1.03 不是，不能走 formatDisplayedNumber 的去尾零分支
function formatFixedDigits(value, digits) {
  const num = toNumberOrNull(value);
  if (num === null) {
    return 'N/A';
  }
  const normalized = Math.abs(num) < 0.5 * Math.pow(10, -digits) ? 0 : num;
  return normalized.toFixed(digits);
}

// epoch 秒（契约口径）→ 毫秒；兼容数字串与 ISO 串防御（后端契约=epoch 秒）
function toEpochMs(value) {
  if (value === null || value === undefined || value === '') {
    return null;
  }
  if (typeof value === 'number') {
    if (!Number.isFinite(value)) {
      return null;
    }
    return value < 1e12 ? value * 1000 : value;
  }
  const text = String(value).trim();
  if (/^\d+$/.test(text)) {
    const num = Number(text);
    return num < 1e12 ? num * 1000 : num;
  }
  const date = new Date(text);
  return Number.isNaN(date.getTime()) ? null : date.getTime();
}

function formatDateTime(value) {
  if (!value) {
    return '-';
  }
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return String(value);
  }
  return date.toLocaleString(undefined, {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hour12: false
  });
}

function formatEpochTime(value) {
  const ms = toEpochMs(value);
  if (ms === null) {
    return '-';
  }
  return new Date(ms).toLocaleString(undefined, {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hour12: false
  });
}

// 耗时 = run_seconds（统一行契约字段；job 侧恒 null → 渲染 '—'，缺失/非正同此）
function formatRunSeconds(value) {
  const totalSec = toNumberOrNull(value);
  if (totalSec === null || totalSec < 0) {
    return '—';
  }
  const sec = Math.round(totalSec);
  if (sec < 60) {
    return `${sec}s`;
  }
  const min = Math.floor(sec / 60);
  const rem = sec % 60;
  if (min < 60) {
    return rem ? `${min}m ${rem}s` : `${min}m`;
  }
  return `${Math.floor(min / 60)}h ${min % 60}m`;
}

// source 徽文案（三页共享契约词表：job→工作台 / batch→批量回测；本页无 paper 源）；
// 未知源原样呈现不吞
function sourceLabel(source) {
  if (source === 'batch') {
    return '批量回测';
  }
  if (source === 'job') {
    return '工作台';
  }
  return String(source || '-');
}

function sourceTitle(source) {
  if (source === 'batch') {
    return '来源：批量回测链（batch_runs，工作台策略经批量启动也在此列）';
  }
  if (source === 'job') {
    return '来源：工作台运行链（jobs）';
  }
  return `来源：${sourceLabel(source)}`;
}

function getErrorMessage(error, fallback) {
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
}

// 统一行契约 → 视图行（字段逐项映射；metrics 仅收对象形，缺项诚实降级）
function normalizeRunRow(item) {
  const metrics = (item?.metrics && typeof item.metrics === 'object' && !Array.isArray(item.metrics))
    ? item.metrics
    : null;
  return {
    source: String(item?.source || 'job'),
    id: String(item?.id ?? ''),
    job_id: String(item?.job_id ?? ''),
    strategy_id: String(item?.strategy_id ?? ''),
    strategy_uuid: String(item?.strategy_uuid ?? ''),
    name: item?.name ? String(item.name) : '',
    engine: item?.engine ? String(item.engine) : '',
    status: normalizeRunStatus(item?.status),
    created_at: item?.created_at ?? null,
    run_seconds: toNumberOrNull(item?.run_seconds),
    metrics,
    report_path: item?.report_path ? String(item.report_path) : ''
  };
}

// listRuns 响应 → {rows, total, meta}。信封契约（H1 钉死）：{ok, runs, total, limit, offset, meta?}；
// items|rows 仅防御性兜底；meta 缺失或 strategy:null → null（上下文条降级为原始 id）
function normalizeRunsPayload(payload) {
  const root = unwrapPayload(payload) || {};
  const rowsRaw = Array.isArray(root)
    ? root
    : (Array.isArray(root.runs)
      ? root.runs
      : (Array.isArray(root.items)
        ? root.items
        : (Array.isArray(root.rows) ? root.rows : [])));
  const rows = rowsRaw
    .filter((item) => item && typeof item === 'object')
    .map(normalizeRunRow);
  const totalNum = Number(root.total);
  const total = Number.isFinite(totalNum) && totalNum >= 0 ? totalNum : rows.length;
  const meta = (root.meta && typeof root.meta === 'object') ? root.meta : null;
  return { rows, total, meta };
}

function runSortValue(run, key) {
  if (key === 'created_at') {
    return toEpochMs(run?.created_at);
  }
  if (key === 'run_seconds') {
    return toNumberOrNull(run?.run_seconds);
  }
  if (key === 'total_return') {
    const metrics = run?.metrics;
    if (!metrics || typeof metrics !== 'object') {
      return null;
    }
    return toNumberOrNull(metrics.total_return);
  }
  return null;
}

// 缺值恒居尾（升/降序同向诚实），非缺值按方向比较
function compareRunsForSort(a, b, key, sign) {
  const va = runSortValue(a, key);
  const vb = runSortValue(b, key);
  if (va === null && vb === null) {
    return 0;
  }
  if (va === null) {
    return 1;
  }
  if (vb === null) {
    return -1;
  }
  if (va === vb) {
    return 0;
  }
  return (va - vb) * sign;
}

function normalizeTrades(payload) {
  if (!payload) {
    return { rows: [], columns: [] };
  }

  const columns = Array.isArray(payload.trade_columns) ? payload.trade_columns : [];
  const rawTrades = Array.isArray(payload.trades)
    ? payload.trades
    : (Array.isArray(payload?.trades?.items)
      ? payload.trades.items
      : (Array.isArray(payload?.trades?.records) ? payload.trades.records : []));

  if (!rawTrades.length) {
    return { rows: [], columns };
  }

  const first = rawTrades.find((item) => item !== null && item !== undefined);
  if (!first) {
    return { rows: [], columns };
  }

  if (Array.isArray(first)) {
    const resolvedColumns = columns.length === first.length
      ? columns
      : first.map((_, index) => `col_${index + 1}`);
    const rows = rawTrades.map((line) => {
      if (!Array.isArray(line)) {
        return {};
      }
      const row = {};
      resolvedColumns.forEach((key, index) => {
        row[key] = line[index];
      });
      return row;
    });
    return { rows, columns: resolvedColumns };
  }

  const rows = rawTrades
    .filter((item) => item && typeof item === 'object' && !Array.isArray(item))
    .map((item) => ({ ...item }));

  const fallbackColumns = columns.length
    ? columns
    : Object.keys(rows[0] || {});

  return { rows, columns: fallbackColumns };
}

function getValueByPath(obj, path) {
  if (!obj || typeof obj !== 'object') {
    return undefined;
  }
  const parts = String(path || '').split('.');
  let cur = obj;
  for (let i = 0; i < parts.length; i += 1) {
    const key = parts[i];
    if (!cur || typeof cur !== 'object') {
      return undefined;
    }
    cur = cur[key];
  }
  return cur;
}

function pickFirstAvailable(sources, keys) {
  for (let i = 0; i < sources.length; i += 1) {
    const source = sources[i];
    if (!source || typeof source !== 'object') {
      continue;
    }
    for (let k = 0; k < keys.length; k += 1) {
      const key = keys[k];
      if (key.includes('.')) {
        const nested = getValueByPath(source, key);
        if (nested !== undefined && nested !== null && nested !== '') {
          return nested;
        }
      } else if (source[key] !== undefined && source[key] !== null && source[key] !== '') {
        return source[key];
      }
    }
  }
  return undefined;
}

function normalizeLogPayload(payload) {
  if (!payload) {
    return '';
  }
  if (typeof payload === 'string') {
    return payload;
  }
  if (payload.data !== undefined && payload.data !== null) {
    return normalizeLogPayload(payload.data);
  }
  if (typeof payload.log === 'string') {
    return payload.log;
  }
  if (typeof payload.text === 'string') {
    return payload.text;
  }
  return JSON.stringify(payload, null, 2);
}

const SUMMARY_KEY_LABEL_MAP = {
  total_returns: '总收益',
  total_return: '总收益',
  annualized_returns: '年化收益',
  annualized_return: '年化收益',
  annual_return: '年化收益',
  benchmark_returns: '基准收益',
  benchmark_return: '基准收益',
  excess_returns: '超额收益',
  excess_return: '超额收益',
  alpha_returns: '超额收益',
  max_drawdown: '最大回撤',
  maximum_drawdown: '最大回撤',
  volatility: '波动率',
  annualized_volatility: '年化波动率',
  annual_volatility: '年化波动率',
  sharpe: '夏普比率',
  sharpe_ratio: '夏普比率',
  sortino: '索提诺比率',
  sortino_ratio: '索提诺比率',
  calmar: '卡玛比率',
  calmar_ratio: '卡玛比率',
  information_ratio: '信息比率',
  ir: '信息比率',
  alpha: '阿尔法',
  beta: '贝塔',
  win_rate: '胜率',
  winning_rate: '胜率',
  profit_factor: '盈亏比',
  turnover: '换手率',
  turnover_rate: '换手率',
  trade_count: '交易次数',
  trades_count: '交易次数',
  trades: '交易次数',
  // 账户口径的实键已进 PERFORMANCE_METRIC_DEFS（带 money 标记）；这里只兜底
  // 词表外的历史别名——starting_cash 在真契约里是串（"STOCK:1e6,FUTURE:1e6"），
  // 被拆成数值 stock/future 两键才是账户键
  starting_cash: '初始资金'
};

const METRIC_TOKEN_LABEL_MAP = {
  annualized: '年化',
  annual: '年化',
  benchmark: '基准',
  excess: '超额',
  total: '总',
  cumulative: '累计',
  cum: '累计',
  return: '收益',
  returns: '收益',
  drawdown: '回撤',
  max: '最大',
  maximum: '最大',
  volatility: '波动率',
  sharpe: '夏普',
  sortino: '索提诺',
  calmar: '卡玛',
  information: '信息',
  ratio: '比率',
  alpha: '阿尔法',
  beta: '贝塔',
  win: '胜',
  winning: '胜',
  rate: '率',
  turnover: '换手率',
  trade: '交易',
  trades: '交易',
  count: '次数',
  profit: '盈利',
  loss: '亏损',
  factor: '因子',
  weekly: '周频',
  monthly: '月频',
  daily: '日均',
  avg: '平均',
  downside: '下行',
  risk: '风险',
  var: '在险价值',
  tracking: '跟踪',
  error: '误差',
  duration: '持续',
  days: '天数',
  ulcer: '溃疡',
  index: '指数',
  performance: '绩效',
  cash: '现金',
  units: '份额',
  unit: '单位',
  net: '净值',
  value: '值',
  stock: '股票',
  future: '期货'
};

function formatMetricKeyLabelZh(key) {
  const raw = String(key || '').trim();
  if (!raw) {
    return '指标';
  }
  const normalized = raw.replace(/([a-z0-9])([A-Z])/g, '$1_$2').toLowerCase();
  if (SUMMARY_KEY_LABEL_MAP[normalized]) {
    return SUMMARY_KEY_LABEL_MAP[normalized];
  }
  const parts = normalized.split('_').filter(Boolean);
  if (!parts.length) {
    return `指标（${raw}）`;
  }
  const translated = parts.map((part) => METRIC_TOKEN_LABEL_MAP[part] || null);
  if (translated.every(Boolean)) {
    return translated.join('');
  }
  return `指标（${raw}）`;
}

const PERFORMANCE_METRIC_DEFS = [
  { key: 'total_returns', label: '总收益', paths: ['total_returns', 'total_return', 'returns', 'cumulative_returns', 'cum_returns'], percent: true, group: 'returns', signed: true },
  { key: 'annualized_returns', label: '年化收益', paths: ['annualized_returns', 'annualized_return', 'annual_return'], percent: true, group: 'returns', signed: true },
  // 真契约的累计基准收益键名是 benchmark_total_returns（无 benchmark_returns）
  { key: 'benchmark_returns', label: '基准收益', paths: ['benchmark_returns', 'benchmark_return', 'benchmark_total_returns'], percent: true, group: 'returns', signed: true },
  { key: 'benchmark_annualized_returns', label: '基准年化收益', paths: ['benchmark_annualized_returns'], percent: true, group: 'returns', signed: true },
  { key: 'excess_returns', label: '超额收益', paths: ['excess_returns', 'excess_return', 'alpha_returns'], percent: true, group: 'benchmark', signed: true },
  { key: 'excess_cum_returns', label: '超额累计收益', paths: ['excess_cum_returns'], percent: true, group: 'benchmark', signed: true },
  { key: 'excess_annual_returns', label: '超额年化收益', paths: ['excess_annual_returns'], percent: true, group: 'benchmark', signed: true },
  { key: 'max_drawdown', label: '最大回撤', paths: ['max_drawdown', 'maximum_drawdown'], percent: true, group: 'risk', signed: false },
  { key: 'max_drawdown_duration_days', label: '回撤持续天数', paths: ['max_drawdown_duration_days'], percent: false, group: 'risk', signed: false },
  { key: 'excess_max_drawdown', label: '超额最大回撤', paths: ['excess_max_drawdown'], percent: true, group: 'risk', signed: false },
  { key: 'excess_max_drawdown_duration_days', label: '超额回撤持续天数', paths: ['excess_max_drawdown_duration_days'], percent: false, group: 'risk', signed: false },
  { key: 'downside_risk', label: '下行风险', paths: ['downside_risk'], percent: true, group: 'risk', signed: false },
  { key: 'var', label: '在险价值', paths: ['var'], percent: true, group: 'risk', signed: false },
  { key: 'volatility', label: '波动率', paths: ['volatility', 'annualized_volatility', 'annual_volatility'], percent: true, group: 'risk', signed: false },
  { key: 'excess_volatility', label: '超额波动率', paths: ['excess_volatility'], percent: true, group: 'risk', signed: false },
  { key: 'sharpe', label: '夏普比率', paths: ['sharpe', 'sharpe_ratio'], percent: false, group: 'risk_adj', signed: false },
  // 超额夏普不着色：与同组的信息比率/索提诺保持一致——比率族一律中性，
  // 一半染一半不染会让读者把「没颜色」误读成「没跑赢」
  { key: 'excess_sharpe', label: '超额夏普比率', paths: ['excess_sharpe'], percent: false, group: 'risk_adj', signed: false },
  { key: 'sortino', label: '索提诺比率', paths: ['sortino', 'sortino_ratio'], percent: false, group: 'risk_adj', signed: false },
  { key: 'calmar', label: '卡玛比率', paths: ['calmar', 'calmar_ratio'], percent: false, group: 'risk_adj', signed: false },
  { key: 'information_ratio', label: '信息比率', paths: ['information_ratio', 'ir'], percent: false, group: 'risk_adj', signed: false },
  { key: 'tracking_error', label: '跟踪误差', paths: ['tracking_error'], percent: true, group: 'benchmark', signed: false },
  { key: 'alpha', label: '阿尔法', paths: ['alpha'], percent: true, group: 'benchmark', signed: true },
  { key: 'beta', label: '贝塔', paths: ['beta'], percent: false, group: 'benchmark', signed: false },
  { key: 'win_rate', label: '胜率', paths: ['win_rate', 'winning_rate'], percent: true, group: 'trading', signed: false },
  { key: 'excess_win_rate', label: '超额胜率', paths: ['excess_win_rate'], percent: true, group: 'trading', signed: false },
  // 盈亏比是真盈亏比（1.59 不是 159%），必须显式声明 percent:false：让它走
  // 词表外的 isPercentMetricKey 启发式会被 '_rate' 后缀误判成百分数
  { key: 'profit_factor', label: '盈亏比', paths: ['profit_factor', 'profit_loss_rate'], percent: false, group: 'trading', signed: false },
  { key: 'turnover', label: '换手率', paths: ['turnover', 'turnover_rate'], percent: true, group: 'trading', signed: false },
  // 日均换手不是总换手的别名（口径不同，实测 0.0111 vs 0.4992），单独一项
  { key: 'avg_daily_turnover', label: '日均换手率', paths: ['avg_daily_turnover'], percent: true, group: 'trading', signed: false },
  { key: 'trade_count', label: '交易次数', paths: ['trade_count', 'trades_count', 'trades'], percent: false, group: 'trading', signed: false },
  // 账户口径：是账户状态不是绩效。money=true 的按金额排印（千分位 + 两位小数）；
  // 单位净值走 digits:4 固定位——按金额排会把它糊成 1.03，丢净值的精度口径
  { key: 'cash', label: '期末现金', paths: ['cash'], percent: false, group: 'account', signed: false, money: true },
  { key: 'total_value', label: '期末总资产', paths: ['total_value'], percent: false, group: 'account', signed: false, money: true },
  { key: 'units', label: '总份额', paths: ['units'], percent: false, group: 'account', signed: false, money: true },
  { key: 'unit_net_value', label: '单位净值', paths: ['unit_net_value'], percent: false, group: 'account', signed: false, digits: 4 },
  // 真契约里初始资金按市场拆成大写键 STOCK/FUTURE（源自 starting_cash 串），
  // 别名必须两形都收，否则退化成「指标（STOCK）」
  { key: 'stock', label: '初始资金·股票', paths: ['stock', 'STOCK'], percent: false, group: 'account', signed: false, money: true },
  { key: 'future', label: '初始资金·期货', paths: ['future', 'FUTURE'], percent: false, group: 'account', signed: false, money: true }
];

// 概览出场清单：label/percent/group/signed 一律沿用 PERFORMANCE_METRIC_DEFS，本表
// 只声明「哪些指标进概览」和「谁当头版大字」——同一指标在两处各写一份口径时，
// 曾出现 alpha 概览显示 0.0123、性能 tab 显示 1.23% 的同源双值
const SUMMARY_OVERVIEW_DEFS = [
  { key: 'total_returns', headline: true },
  { key: 'annualized_returns', headline: true },
  { key: 'sharpe' },
  { key: 'max_drawdown' },
  { key: 'alpha' },
  { key: 'beta' }
];

const TRADE_COLUMN_PRESETS = [
  {
    key: 'trade_time',
    label: '交易时间',
    type: 'datetime',
    paths: ['trading_datetime', 'datetime', 'traded_at', 'created_at', 'time', 'date']
  },
  {
    key: 'order_book_id',
    label: '标的代码',
    type: 'text',
    paths: ['order_book_id', 'symbol', 'instrument', 'security', 'ticker', 'code']
  },
  {
    key: 'side',
    label: '方向',
    type: 'direction',
    paths: ['side', 'position_effect', 'order_side']
  },
  {
    key: 'price',
    label: '成交价',
    type: 'number',
    paths: ['price', 'avg_price', 'last_price', 'close_price']
  },
  {
    key: 'quantity',
    label: '成交数量',
    type: 'number',
    paths: ['quantity', 'filled', 'filled_quantity', 'amount_quantity', 'last_quantity']
  },
  {
    key: 'amount',
    label: '成交金额',
    type: 'number',
    paths: ['amount', 'value', 'notional']
  }
];

function getTradeValueByPath(row, path) {
  if (!row || typeof row !== 'object' || !path) {
    return undefined;
  }
  if (Object.prototype.hasOwnProperty.call(row, path)) {
    return row[path];
  }
  return undefined;
}

function resolveTradePresetValue(row, preset) {
  if (!preset || !Array.isArray(preset.paths)) {
    return undefined;
  }
  for (let i = 0; i < preset.paths.length; i += 1) {
    const value = getTradeValueByPath(row, preset.paths[i]);
    if (value !== undefined && value !== null && value !== '') {
      return value;
    }
  }
  return undefined;
}

export default {
  name: 'BacktestHistory',
  components: { JobStatusBand },
  data() {
    return {
      loadingStrategies: false,
      strategyRenameMap: {},
      strategyOptions: [],
      // '' = 档案模式（全库时间线）；非空 = 策略上下文模式（?strategy_id 驱动）
      contextStrategyId: '',
      // 统一端点 meta 块（{strategy:{id,name,engine}} | null）：null → 上下文条降级
      contextMeta: null,

      statusFilter: '',
      runsPanelCollapsed: false,
      runsLoading: false,
      runs: [],
      runsTotal: 0,
      runsPage: 1,
      runsPageSize: 10,
      listError: '',
      locateNotice: '',
      runSort: { key: '', dir: '' },

      selectedRunId: '',
      selectedRunSnapshot: null,

      detailLoading: false,
      detailError: '',
      detailNotReady: false,
      detailResult: null,
      detailPage: 1,
      detailPageSize: 20,
      activeDetailTab: 'overview',
      // 次要指标组（周期口径/账户/其他）默认折叠：数组装已展开的 group.key
      expandedMetricGroups: [],
      detailLogLoading: false,
      detailLogText: '',
      detailLogError: '',

      pollingTimer: null,
      pollingRequesting: false,

      // 删除入口（job 终态行专用）：两步内联确认状态机——deleteConfirmRunId
      // 记录已武装的行（切换选中即失效），5s 超时自动复位；禁 window.confirm
      deleteConfirmRunId: '',
      deleteConfirmTimer: null,
      deleting: false,
      // 删除成功后关详情：本轮 fetchRuns 跳过「自动选首行」（否则详情立刻被顶开）
      detailClosedByDelete: false,

      // 行内 toast（StrategyBatchDetail 同谱）：4s 自动消隐
      toast: '',
      toastType: 'ok',
      toastTimer: null,

      chart: null
    };
  },
  computed: {
    runsTotalPages() {
      return Math.max(1, Math.ceil(this.runsTotal / this.runsPageSize));
    },
    sortableCols() {
      return SORTABLE_RUN_COLS;
    },
    selectedRun() {
      if (!this.selectedRunId) {
        return null;
      }
      return this.runs.find((item) => rowKeyOf(item) === this.selectedRunId) || this.selectedRunSnapshot;
    },
    hasActiveRuns() {
      return this.runs.some((item) => ACTIVE_STATUSES.has(item.status));
    },
    displayRuns() {
      const rows = Array.isArray(this.runs) ? this.runs : [];
      const { key, dir } = this.runSort;
      if (!key || !dir) {
        return rows;
      }
      const sign = dir === 'asc' ? 1 : -1;
      return rows.slice().sort((a, b) => compareRunsForSort(a, b, key, sign));
    },
    contextStrategyName() {
      const strategy = this.contextMeta && this.contextMeta.strategy;
      return (strategy && strategy.name) || this.contextStrategyId;
    },
    contextStrategyEngine() {
      const strategy = this.contextMeta && this.contextMeta.strategy;
      return (strategy && strategy.engine) || '';
    },
    contextEditId() {
      const strategy = this.contextMeta && this.contextMeta.strategy;
      return (strategy && strategy.id) || '';
    },
    rowMetricChips() {
      return this.metricChipsFrom(this.selectedRun ? this.selectedRun.metrics : null);
    },
    // 详情结果面板是否在场（与模板 v-if/v-else-if 链逐条件同源）：行级指标摘要条据此让位，
    // 避免同一组四项指标在档案区与概览头版各摆一份
    resultPanelVisible() {
      const run = this.selectedRun;
      if (!run) return false;
      return !this.detailLoading && !this.detailError
        && this.isReadyStatus(run.status) && !this.detailNotReady
        && !!run.job_id;
    },
    summaryPayload() {
      const result = this.detailResult || {};
      if (result.summary && typeof result.summary === 'object') {
        return result.summary;
      }
      if (result.result && result.result.summary && typeof result.result.summary === 'object') {
        return result.result.summary;
      }
      if (result.data && result.data.summary && typeof result.data.summary === 'object') {
        return result.data.summary;
      }
      return {};
    },
    summaryMetricSources() {
      return [this.summaryPayload, this.detailResult || {}];
    },
    summaryCards() {
      const sources = [this.summaryPayload];
      const cards = [];
      SUMMARY_OVERVIEW_DEFS.forEach((def) => {
        const metricDef = PERFORMANCE_METRIC_DEFS.find((item) => item.key === def.key);
        if (!metricDef) {
          return;
        }
        const value = pickFirstAvailable(sources, metricDef.paths);
        // 宁缺毋假：非数值整项剔除，概览排一排 N/A 不如不排。数组/对象必须先挡——
        // 空数组经 Number 得 0、单元素数组得该元素本身，挡不住就是头版凭空造数
        if (Array.isArray(value) || (value !== null && typeof value === 'object')) {
          return;
        }
        if (toNumberOrNull(value) === null) {
          return;
        }
        cards.push({
          key: metricDef.key,
          label: metricDef.label,
          value,
          percent: metricDef.percent,
          group: metricDef.group,
          signed: metricDef.signed === true,
          money: metricDef.money === true,
          digits: metricDef.digits,
          headline: def.headline === true
        });
      });
      return cards;
    },
    // 概览头版：只留最多两个大字指标建立主次，其余降为分组表——六个同尺寸方块
    // 等于没有主次（「一堆数字不知道看哪个」的根因）
    summaryHeadline() {
      return this.summaryCards.filter((item) => item.headline).slice(0, 2);
    },
    summaryGroups() {
      return this.groupByMetricDefs(this.summaryCards.filter((item) => !item.headline));
    },
    // 性能分析按语义分组（顺序=METRIC_GROUP_DEFS 声明序），空组不出标题
    performanceGroups() {
      return this.groupByMetricDefs(this.performanceRows);
    },
    performanceRows() {
      const rows = [];
      const consumedKeys = new Set();
      PERFORMANCE_METRIC_DEFS.forEach((def) => {
        // 消费登记按 def 声明的原样键登记（不归一大小写）：归一会让「只有大写
        // 变体」的载荷被当成已消费而静默丢数——真契约的大小写例外（STOCK/FUTURE）
        // 一律走 paths 显式别名，不靠猜
        def.paths.forEach((path) => consumedKeys.add(path));
        const value = pickFirstAvailable(this.summaryMetricSources, def.paths);
        if (value === undefined || value === null || value === '') {
          return;
        }
        if (Array.isArray(value) || (typeof value === 'object' && value !== null)) {
          return;
        }
        // 词表指标同样要「显示得出数」：NaN/Infinity/非数串渲染成 N/A 行既占位
        // 又进「共 N 项」计数，与概览的 toNumberOrNull 判据同源归一
        if (toNumberOrNull(value) === null) {
          return;
        }
        rows.push({
          key: def.key,
          label: def.label,
          value,
          percent: def.percent,
          group: def.group,
          signed: def.signed === true,
          money: def.money === true,
          digits: def.digits
        });
      });

      const summary = this.summaryPayload || {};
      Object.keys(summary).forEach((key) => {
        if (consumedKeys.has(key)) {
          return;
        }
        const value = summary[key];
        if (value === undefined || value === null || value === '') {
          return;
        }
        if (Array.isArray(value) || (typeof value === 'object' && value !== null)) {
          return;
        }
        // 「是不是指标」的硬判据是数值性，不是标签翻译得出来吗：非数值键（名称/
        // 日期/枚举串）挡掉，数值键即使词表翻不出中文也必须出场（兜底标签
        // 「指标（raw_key）」落其他指标组）。旧实现在此按标签静默丢项，与下方
        // 「禁静默丢数」自相矛盾，且「共 N 项」跟着少报
        if (toNumberOrNull(value) === null) {
          return;
        }
        const label = this.formatSummaryKeyLabel(key);
        rows.push({
          key: `summary_${key}`,
          label,
          value,
          percent: this.isPercentMetricKey(key),
          // 词表外键按键形推断分组（周期口径/账户口径），推断不出才落「其他指标」
          group: classifySummaryMetricGroup(key),
          // 只有「收益」类才按正负着色；风险量级与账户余额的正负不是盈亏
          signed: String(key).toLowerCase().includes('return')
        });
      });

      return rows;
    },
    equityDates() {
      return Array.isArray(this.detailResult?.equity?.dates) ? this.detailResult.equity.dates : [];
    },
    equityNav() {
      return Array.isArray(this.detailResult?.equity?.nav) ? this.detailResult.equity.nav : [];
    },
    benchmarkNav() {
      return Array.isArray(this.detailResult?.equity?.benchmark_nav) ? this.detailResult.equity.benchmark_nav : [];
    },
    hasEquityData() {
      return this.equityDates.length > 0 && this.equityNav.length > 0;
    },
    normalizedTrades() {
      return normalizeTrades(this.detailResult);
    },
    tradeRows() {
      return this.normalizedTrades.rows;
    },
    tradeColumns() {
      return this.normalizedTrades.columns;
    },
    tradeDisplayColumns() {
      if (!this.tradeRows.length) {
        return [];
      }

      const presetColumns = TRADE_COLUMN_PRESETS.filter((preset) => this.tradeRows.some((row) => {
        const value = resolveTradePresetValue(row, preset);
        return value !== undefined && value !== null && value !== '';
      }));

      if (presetColumns.length) {
        return presetColumns;
      }

      const fallbackSource = this.tradeColumns.length
        ? this.tradeColumns
        : Object.keys(this.tradeRows[0] || {});
      return fallbackSource.slice(0, 6).map((key, index) => ({
        key,
        label: this.getTradeColumnLabel(key, index),
        type: this.guessTradeColumnType(key),
        paths: [key]
      }));
    },
    detailTradeTotal() {
      const total = Number(this.detailResult?.trades_total);
      if (Number.isFinite(total) && total >= 0) {
        return total;
      }
      return this.tradeRows.length;
    },
    detailTradeTotalPages() {
      return Math.max(1, Math.ceil(this.detailTradeTotal / this.detailPageSize));
    },
    detailNavItems() {
      return [
        { key: 'overview', label: '收益概览' },
        { key: 'trades', label: '交易详情' },
        { key: 'logs', label: '日志' },
        { key: 'performance', label: '性能分析' }
      ];
    },
    // 删除钮门：job 源 + job_id + 终态（success/failed/cancelled）——running/
    // queued 在途禁删；batch 源不显（batch_runs 删除语义未定义，禁越界）
    canDeleteSelectedRun() {
      const run = this.selectedRun;
      if (!run) {
        return false;
      }
      return run.source === 'job' && !!run.job_id
        && ['success', 'failed', 'cancelled'].includes(normalizeRunStatus(run.status));
    },
    // 确认态仅在武装行仍是当前选中行时成立（换行即失效）
    deleteConfirmActive() {
      return !!this.deleteConfirmRunId
        && !!this.selectedRun
        && this.deleteConfirmRunId === rowKeyOf(this.selectedRun);
    }
  },
  watch: {
    detailResult() {
      this.$nextTick(() => {
        this.renderChart();
      });
    },
    activeDetailTab(value) {
      if (value === 'logs' && !this.detailLogText && !this.detailLogLoading) {
        this.fetchDetailLog(true);
      }
      if (value === 'overview') {
        this.$nextTick(() => {
          this.renderChart();
        });
      }
    },
    // URL 即状态：外部导航（后退/分享链接/编辑器历史钮）改 ?strategy_id → 同步上下文并重取
    '$route.query.strategy_id'() {
      this.syncContextFromRoute();
    }
  },
  created() {
    // 主题翻面 → 重绘净值曲线（renderChart 内每次现场取令牌）
    onThemeFlip(this, () => this.renderChart());
  },
  async mounted() {
    // 改名映射先行：URL ?strategy_id 归一（legacy→canonical）依赖映射在场（与旧页同步序一致）
    await syncStrategyRenameMap();
    this.refreshRenameMap();
    const rawStrategyId = String((this.$route && this.$route.query && this.$route.query.strategy_id) || '').trim();
    this.contextStrategyId = this.normalizeCanonicalStrategyId(rawStrategyId);
    await this.loadStrategyOptions();
    await this.fetchRuns();
  },
  beforeUnmount() {
    this.stopPolling();
    this.clearDeleteConfirm();
    if (this.toastTimer) {
      clearTimeout(this.toastTimer);
      this.toastTimer = null;
    }
    if (this.chart) {
      this.chart.destroy();
      this.chart = null;
    }
  },
  methods: {
    rowKey: rowKeyOf,
    formatEpochTime,
    formatRunSeconds,
    sourceLabel,
    // 状态词呈现（F5）：unknown → '—'（词位诚实占位），词表内原样小写呈现
    statusDisplayText(status) {
      const normalized = normalizeRunStatus(status);
      return normalized === 'unknown' ? '—' : normalized;
    },
    // 状态 title（色不独载）：unknown → 显式「未知状态」说明，其余同旧式
    statusTitleText(status) {
      const normalized = normalizeRunStatus(status);
      return normalized === 'unknown' ? '未知状态' : `状态 ${normalized}`;
    },
    handleGoBack() {
      if (window.history.length > 1) {
        this.$router.back();
        return;
      }
      this.$router.push({ name: 'strategies' });
    },
    setActiveDetailTab(tab) {
      this.activeDetailTab = String(tab || 'overview');
    },
    toggleRunsPanel(collapsed) {
      this.runsPanelCollapsed = !!collapsed;
    },
    statusTagClass(status) {
      return `status-${normalizeRunStatus(status)}`;
    },
    sourceTitle,
    isReadyStatus(status) {
      return READY_STATUSES.has(normalizeRunStatus(status));
    },
    // 报告直达门：success/no_trade 且有 report_path（统一端点按 source 拼好的目标）
    canViewReport(run) {
      return !!run && this.isReadyStatus(run.status) && !!run.report_path;
    },
    openReport(run) {
      if (run && run.report_path) {
        this.$router.push(run.report_path);
      }
    },
    metricChipsFrom(metrics) {
      const source = (metrics && typeof metrics === 'object' && !Array.isArray(metrics))
        ? [metrics]
        : [];
      const chips = [];
      ROW_METRIC_CHIP_DEFS.forEach((def) => {
        const value = pickFirstAvailable(source, def.paths);
        if (value === undefined || value === null || value === '') {
          return;
        }
        if (Array.isArray(value) || typeof value === 'object') {
          return;
        }
        chips.push({
          key: def.key,
          label: def.label,
          text: this.formatMetricValue(value, def.percent),
          // value/signed 供着色判定：text 已格式化，负号可能被百分号逻辑吞掉，
          // 着色必须看原始数值
          value: toNumberOrNull(value),
          signed: def.signed === true
        });
      });
      return chips;
    },
    // 指标分组：按 METRIC_GROUP_DEFS 声明序出组（顺序即审阅顺序），空组不出标题。
    // 词表外的 group 值兜底进 other，禁静默丢项
    groupByMetricDefs(rows) {
      const buckets = new Map();
      (rows || []).forEach((row) => {
        const key = METRIC_GROUP_DEFS.some((g) => g.key === row.group) ? row.group : 'other';
        if (!buckets.has(key)) {
          buckets.set(key, []);
        }
        buckets.get(key).push(row);
      });
      return METRIC_GROUP_DEFS
        .filter((def) => (buckets.get(def.key) || []).length)
        .map((def) => ({
          key: def.key,
          label: def.label,
          secondary: def.secondary === true,
          items: buckets.get(def.key)
        }));
    },
    // 次要组折叠态：主口径永远展开，周期口径/账户/其他要点开才出行——
    // 真契约 50 个数值键同屏平铺时，读者找不到「先看哪个」
    isMetricGroupOpen(group) {
      if (!group || group.secondary !== true) {
        return true;
      }
      return this.expandedMetricGroups.indexOf(group.key) >= 0;
    },
    toggleMetricGroup(group) {
      if (!group || group.secondary !== true) {
        return;
      }
      if (this.isMetricGroupOpen(group)) {
        this.expandedMetricGroups = this.expandedMetricGroups.filter((key) => key !== group.key);
        return;
      }
      this.expandedMetricGroups = this.expandedMetricGroups.concat(group.key);
    },
    // 涨跌着色（A 股语法：--up 红涨 / --down 绿跌）：只给词表声明 signed 的项着色
    // ——回撤/夏普/信息比率等比率族着色会把「风险量级」误读成「盈亏」。判色走
    // toDisplayedNumber + displayEpsilon（与 formatDisplayedNumber 同一口径）：
    // 显示成 0 的数不染色，NaN 归 null 也不得被判成绿
    metricTone(entry) {
      if (!entry || entry.signed !== true) {
        return '';
      }
      const shown = toDisplayedNumber(entry.value, entry.percent);
      if (shown === null) {
        return '';
      }
      if (Math.abs(shown) < displayEpsilon(entry.percent)) {
        return '';
      }
      return shown > 0 ? 'is-up' : 'is-down';
    },
    metricCellText(run) {
      const chips = this.metricChipsFrom(run && run.metrics);
      if (!chips.length) {
        return '-';
      }
      return chips.map((chip) => `${chip.label} ${chip.text}`).join(' · ');
    },
    // 列表主指标（该列所排序的那一个）：值本身裸呈，标签交给表头，禁同名列重复
    primaryMetric(run) {
      const chips = this.metricChipsFrom(run && run.metrics);
      return chips.find((chip) => chip.key === 'total_return') || null;
    },
    primaryMetricText(run) {
      const chip = this.primaryMetric(run);
      return chip ? chip.text : '-';
    },
    setRunSort(key) {
      if (this.runSort.key === key) {
        this.runSort.dir = this.runSort.dir === 'desc' ? 'asc' : 'desc';
      } else {
        this.runSort = { key, dir: 'desc' };
      }
    },
    sortMark(key) {
      if (this.runSort.key !== key) {
        return '';
      }
      return this.runSort.dir === 'desc' ? ' ▼' : ' ▲';
    },
    formatMetricValue(value, isPercent = false) {
      return formatDisplayedNumber(value, isPercent);
    },
    // 账户量级（现金/资产/份额）是钱不是比率：无分隔的 2062090.3216 读不出量级，
    // 四位小数尾巴对金额也是噪声。手写千分位，不依赖 Intl 的区域设置
    formatAccountValue(value) {
      const num = toNumberOrNull(value);
      if (num === null) {
        return 'N/A';
      }
      const fixed = Math.abs(num).toFixed(2);
      const dotIndex = fixed.indexOf('.');
      // 超过 1e21 时 toFixed 退化成科学计数（无小数段）：补两位小数而不是输出 undefined
      const intPart = dotIndex < 0 ? fixed : fixed.slice(0, dotIndex);
      const fraction = dotIndex < 0 ? '00' : fixed.slice(dotIndex + 1);
      const grouped = intPart.replace(/\B(?=(\d{3})+(?!\d))/g, ',');
      return `${num < 0 ? '-' : ''}${grouped}.${fraction}`;
    },
    formatRowValue(item) {
      if (item && item.money === true) {
        return this.formatAccountValue(item.value);
      }
      if (item && typeof item.digits === 'number') {
        return formatFixedDigits(item.value, item.digits);
      }
      return this.formatMetricValue(item.value, item.percent);
    },
    formatSummaryKeyLabel(key) {
      return formatMetricKeyLabelZh(key);
    },
    isPercentMetricKey(key) {
      const val = String(key || '').toLowerCase();
      // 天数/持续期不是比率口径：max_drawdown_duration_days 命中 'drawdown'，
      // 但它是「28 天」——渲染成 28.00% 属于造数
      if (val.includes('duration') || val.endsWith('_days')) {
        return false;
      }
      return (
        val.includes('return')
        || val.includes('drawdown')
        || val.includes('volatility')
        || val.includes('turnover')
        || val.endsWith('_rate')
        || val.includes('ratio_pct')
        // 词表外真契约键同样是比率口径的小数：下行风险/跟踪误差/在险价值
        || val.includes('risk')
        || val.includes('tracking_error')
        || val === 'var'
      );
    },
    getTradeColumnLabel(key, index = 0) {
      const labelMap = {
        datetime: '交易时间',
        trading_datetime: '交易时间',
        traded_at: '交易时间',
        date: '日期',
        time: '时间',
        order_book_id: '标的代码',
        symbol: '标的代码',
        instrument: '标的代码',
        security: '标的代码',
        ticker: '标的代码',
        code: '标的代码',
        side: '方向',
        position_effect: '开平方向',
        price: '成交价',
        avg_price: '成交均价',
        quantity: '成交数量',
        filled: '成交数量',
        filled_quantity: '成交数量',
        amount: '成交金额',
        value: '成交金额',
        commission: '手续费',
        tax: '税费',
        pnl: '盈亏'
      };
      const text = String(key || '');
      if (labelMap[text]) {
        return labelMap[text];
      }
      const colMatch = /^col_(\d+)$/i.exec(text);
      if (colMatch) {
        return `字段${colMatch[1]}`;
      }
      return `字段${index + 1}`;
    },
    guessTradeColumnType(key) {
      const normalized = String(key || '').toLowerCase();
      if (normalized.includes('date') || normalized.includes('time')) {
        return 'datetime';
      }
      if (normalized.includes('side') || normalized.includes('position')) {
        return 'direction';
      }
      if (
        normalized.includes('price')
        || normalized.includes('qty')
        || normalized.includes('quantity')
        || normalized.includes('amount')
        || normalized.includes('value')
        || normalized.includes('pnl')
      ) {
        return 'number';
      }
      return 'text';
    },
    resolveTradeValue(row, column) {
      if (!row || typeof row !== 'object' || !column) {
        return undefined;
      }
      if (Array.isArray(column.paths)) {
        for (let i = 0; i < column.paths.length; i += 1) {
          const value = getTradeValueByPath(row, column.paths[i]);
          if (value !== undefined && value !== null && value !== '') {
            return value;
          }
        }
      }
      return getTradeValueByPath(row, column.key);
    },
    formatTradeDirection(value) {
      const normalized = String(value || '').trim().toUpperCase();
      const map = {
        BUY: '买入',
        SELL: '卖出',
        LONG: '多',
        SHORT: '空',
        OPEN: '开仓',
        CLOSE: '平仓'
      };
      return map[normalized] || (value === null || value === undefined || value === '' ? '-' : String(value));
    },
    formatTradeCellValue(value, column) {
      if (value === null || value === undefined || value === '') {
        return '-';
      }

      const type = column?.type || 'text';
      if (type === 'datetime') {
        return formatDateTime(value);
      }

      if (type === 'direction') {
        return this.formatTradeDirection(value);
      }

      if (type === 'number') {
        const num = toNumberOrNull(value);
        if (num !== null) {
          return num.toLocaleString('zh-CN', { maximumFractionDigits: 6 });
        }
      }

      if (typeof value === 'object') {
        return JSON.stringify(value);
      }
      return String(value);
    },
    async copyJobId(jobId) {
      if (!jobId) {
        return;
      }
      try {
        if (window.isSecureContext && navigator.clipboard && navigator.clipboard.writeText) {
          await navigator.clipboard.writeText(jobId);
          return;
        }
      } catch (error) {
        // fallback below
      }

      const input = document.createElement('textarea');
      input.value = String(jobId);
      input.setAttribute('readonly', '');
      input.style.position = 'fixed';
      input.style.opacity = '0';
      document.body.appendChild(input);
      input.select();
      document.execCommand('copy');
      document.body.removeChild(input);
    },
    refreshRenameMap() {
      this.strategyRenameMap = getStrategyRenameMap();
    },
    normalizeCanonicalStrategyId(id) {
      const normalized = String(id || '').trim();
      if (!normalized) {
        return '';
      }
      return resolveCurrentStrategyId(normalized, this.strategyRenameMap) || normalized;
    },
    normalizeCanonicalOptions(options) {
      const dedup = new Map();
      (options || []).forEach((item) => {
        const rawId = typeof item === 'string'
          ? String(item || '').trim()
          : String(item?.id || item?.strategy_id || item?.strategyId || item?.name || '').trim();
        if (!rawId) {
          return;
        }
        const canonicalId = this.normalizeCanonicalStrategyId(rawId);
        if (!canonicalId || dedup.has(canonicalId)) {
          return;
        }
        if (item && typeof item === 'object' && !Array.isArray(item)) {
          dedup.set(canonicalId, { ...item, id: canonicalId });
        } else {
          dedup.set(canonicalId, { id: canonicalId });
        }
      });
      return Array.from(dedup.values());
    },
    // 路由 query 重写：剥离定位键后按 patch 增改（undefined/'' = 删除键）
    replaceRouteQuery(patch = {}) {
      const query = { ...(this.$route && this.$route.query ? this.$route.query : {}) };
      delete query.strategy_id;
      delete query.job_id;
      Object.keys(patch).forEach((key) => {
        const value = patch[key];
        if (value === undefined || value === null || value === '') {
          delete query[key];
        } else {
          query[key] = value;
        }
      });
      this.$router.replace({ query });
    },
    // 策略下拉变更：写入 ?strategy_id 进上下文（'' = 全部策略 → 退出上下文），URL 可分享
    async handleStrategyChange() {
      const next = String(this.contextStrategyId || '').trim();
      this.runsPage = 1;
      this.resetDetailState();
      this.contextMeta = null;
      this.replaceRouteQuery({ strategy_id: next || undefined });
      await this.fetchRuns();
    },
    // 外部导航同步：?strategy_id 变化 → 上下文切换（与本地状态一致时 no-op，防双取）
    async syncContextFromRoute() {
      const raw = String((this.$route && this.$route.query && this.$route.query.strategy_id) || '').trim();
      const next = this.normalizeCanonicalStrategyId(raw);
      if (next === this.contextStrategyId) {
        return;
      }
      this.contextStrategyId = next;
      if (next && !this.strategyOptions.some((item) => item.id === next)) {
        this.strategyOptions = [{ id: next }, ...this.strategyOptions];
      }
      this.runsPage = 1;
      this.resetDetailState();
      this.contextMeta = null;
      await this.fetchRuns();
    },
    // 退出上下文：router.replace 去 query，回全库档案时间线
    async exitContext() {
      this.contextStrategyId = '';
      this.runsPage = 1;
      this.resetDetailState();
      this.contextMeta = null;
      this.replaceRouteQuery({});
      await this.fetchRuns();
    },
    // 回编辑：meta.strategy.id → 登记表 uuid 编辑路由（meta null 时钮不渲染，此处置顶防御）
    goEditContext() {
      const id = String(this.contextEditId || '').trim();
      if (!id) {
        return;
      }
      this.$router.push(`/strategies/${encodeURIComponent(id)}/edit`);
    },
    // 打开选中行策略（档案 dossier，契约字段 3）：strategy_uuid → 统一编辑路由；
    // 与 goEditContext 同谱——uuid 缺失钮不渲染，此处置顶防御
    goEditSelectedStrategy() {
      const id = String((this.selectedRun && this.selectedRun.strategy_uuid) || '').trim();
      if (!id) {
        return;
      }
      this.$router.push(`/strategies/${encodeURIComponent(id)}/edit`);
    },
    // 运行身份 ID（契约字段 4 唯一口径）：= 行本体 id。报告路由 /reports/<source>/<id>
    // 与行 report_path 都以它为准（job 源 id≡job_id；batch 源 id=批量 run、
    // job_id 另指其派生的工作台 job）。禁把 job_id 当运行 ID：同一次运行会在
    // 历史页与报告页给出两个不同 ID，复制结果也与报告页 ID 对不上
    runIdentityId(run) {
      if (!run) {
        return '';
      }
      return String(run.id || run.job_id || '');
    },
    // 工作台 Job ID：仅当它与运行身份 ID 不同（batch 源）才值得单列一行
    runJobId(run) {
      const jobId = String((run && run.job_id) || '');
      return jobId && jobId !== this.runIdentityId(run) ? jobId : '';
    },
    // 同策略范围可切判定（档案 eyebrow 钮渲染门）：行 strategy_id 先归一再比对。
    // 禁拿原始 strategy_id 直比已归一的 contextStrategyId——策略改名后两者字面不等
    // 而 canonical 相等，钮会出现但点击写入的值经 syncContextFromRoute 归一后与当前
    // 上下文相同 → 提前 return（只改 URL 不切列表，点了没反应）
    canSwitchScope(run) {
      const raw = String((run && run.strategy_id) || '').trim();
      if (!raw) {
        return false;
      }
      return this.normalizeCanonicalStrategyId(raw) !== this.contextStrategyId;
    },
    // 同策略范围切换（契约字段 6）：写入归一后的 canonical id。列表重取交由既有
    // '$route.query.strategy_id' watcher 承接（此处不另 fetch，防双取）。
    // 走页面既有 replaceRouteQuery 而非直挂 {path,query}：它会一并剥掉 ?job_id
    // 定位键，否则切到新策略上下文后旧的行定位提示会挂在无关列表上
    goStrategyScope() {
      if (!this.canSwitchScope(this.selectedRun)) {
        return;
      }
      this.replaceRouteQuery({
        strategy_id: this.normalizeCanonicalStrategyId(this.selectedRun.strategy_id),
      });
    },
    async loadStrategyOptions() {
      this.loadingStrategies = true;
      try {
        const data = await listStrategies({
          q: '',
          limit: 100,
          offset: 0
        });
        const list = this.normalizeCanonicalOptions(normalizeStrategyOptions(data));
        if (this.contextStrategyId && !list.some((item) => item.id === this.contextStrategyId)) {
          list.unshift({ id: this.contextStrategyId });
        }
        this.strategyOptions = list;
      } catch (error) {
        if (this.contextStrategyId) {
          this.strategyOptions = [{ id: this.contextStrategyId }];
          this.listError = '策略列表加载失败，已按 URL 中的策略 ID 查询运行史';
        } else {
          this.listError = getErrorMessage(error, '策略列表加载失败');
        }
      } finally {
        this.loadingStrategies = false;
      }
    },
    // 统一端点唯一数据路径：strategy_id（上下文模式）/ status（服务器过滤透传）/ limit+offset
    async fetchRuns({ silent = false } = {}) {
      if (!silent) {
        this.runsLoading = true;
        this.listError = '';
      }
      const params = {
        limit: this.runsPageSize,
        offset: (this.runsPage - 1) * this.runsPageSize
      };
      if (this.contextStrategyId) {
        params.strategy_id = this.contextStrategyId;
      }
      if (this.statusFilter) {
        params.status = this.statusFilter;
      }
      try {
        const data = await listRuns(params);
        const payload = normalizeRunsPayload(data);
        this.runs = payload.rows;
        this.runsTotal = payload.total;
        if (this.contextStrategyId) {
          this.contextMeta = payload.meta;
        }
        await this.syncSelectedRunAfterFetch();
        this.ensurePollingState();
      } catch (error) {
        this.listError = getErrorMessage(error, '运行史加载失败');
      } finally {
        if (!silent) {
          this.runsLoading = false;
        }
      }
    },
    async syncSelectedRunAfterFetch() {
      // 删除成功后的重取：关详情语义保持——本轮不自动选首行、不做 ?job_id= 定位
      if (this.detailClosedByDelete) {
        this.detailClosedByDelete = false;
        return;
      }
      // ?job_id= 定位语义保留：拉首页后前端定位选中，找不到则提示（不静默）
      const routeJobId = String((this.$route && this.$route.query && this.$route.query.job_id) || '').trim();
      if (routeJobId && !this.selectedRunId) {
        const index = this.runs.findIndex(
          (item) => item.job_id === routeJobId || rowKeyOf(item) === routeJobId
        );
        if (index >= 0) {
          this.locateNotice = '';
          await this.handleSelectRun(this.runs[index]);
          return;
        }
        this.locateNotice = `运行「${routeJobId}」未在当前窗口找到，请翻页或调整筛选后定位`;
      }

      if (!this.selectedRunId) {
        const firstRun = this.runs[0];
        if (firstRun) {
          await this.handleSelectRun(firstRun);
          return;
        }
      }

      if (this.selectedRunId) {
        const latest = this.runs.find((item) => rowKeyOf(item) === this.selectedRunId);
        if (latest) {
          const prevReady = READY_STATUSES.has(normalizeRunStatus(this.selectedRunSnapshot?.status));
          const nextReady = READY_STATUSES.has(latest.status);
          this.selectedRunSnapshot = { ...latest };
          if (!prevReady && nextReady) {
            await Promise.all([
              this.fetchDetailResult(true),
              this.fetchDetailLog(true)
            ]);
          }
        }
      }
    },
    ensurePollingState() {
      if (this.hasActiveRuns && !this.pollingTimer) {
        this.pollingTimer = setInterval(() => {
          this.pollActiveRuns();
        }, 3000);
      } else if (!this.hasActiveRuns && this.pollingTimer) {
        this.stopPolling();
      }
    },
    stopPolling() {
      if (this.pollingTimer) {
        clearInterval(this.pollingTimer);
        this.pollingTimer = null;
      }
      this.pollingRequesting = false;
    },
    // 轻量轮询 = 原参重取 listRuns（窗口整体替换；状态过滤下出窗即自然消失）。
    // 轮询是数据刷新，不受 prefers-reduced-motion 影响。
    async pollActiveRuns() {
      if (this.pollingRequesting) {
        return;
      }

      const activeRuns = this.runs.filter((item) => ACTIVE_STATUSES.has(item.status));
      if (!activeRuns.length) {
        this.stopPolling();
        return;
      }

      this.pollingRequesting = true;
      try {
        await this.fetchRuns({ silent: true });
      } finally {
        this.pollingRequesting = false;
        this.ensurePollingState();
      }
    },
    async handleStatusFilterChange() {
      this.runsPage = 1;
      this.resetDetailState();
      await this.fetchRuns();
    },
    // 状态汇总带失败格联动：failed ↔ 全部，复用既有 handleStatusFilterChange 路径
    // （status=failed 透传统一端点，不新增取数链）
    async handleBandToggleFailed() {
      this.statusFilter = this.statusFilter === 'failed' ? '' : 'failed';
      await this.handleStatusFilterChange();
    },
    async handleRefresh() {
      await this.fetchRuns();
      if (this.selectedRun && this.isReadyStatus(this.selectedRun.status)) {
        await Promise.all([
          this.fetchDetailResult(),
          this.fetchDetailLog()
        ]);
      }
    },
    resetDetailState() {
      this.clearDeleteConfirm();
      this.selectedRunId = '';
      this.selectedRunSnapshot = null;
      this.locateNotice = '';
      this.detailResult = null;
      this.detailError = '';
      this.detailNotReady = false;
      this.detailPage = 1;
      this.activeDetailTab = 'overview';
      this.detailLogLoading = false;
      this.detailLogText = '';
      this.detailLogError = '';
      if (this.chart) {
        this.chart.destroy();
        this.chart = null;
      }
    },
    async handleSelectRun(run) {
      if (!run) {
        return;
      }
      this.clearDeleteConfirm(); // 换选中行即解除待确认武装
      this.selectedRunId = rowKeyOf(run);
      this.selectedRunSnapshot = { ...run };
      this.detailError = '';
      this.detailResult = null;
      this.detailNotReady = false;
      this.detailPage = 1;
      this.activeDetailTab = 'overview';
      this.detailLogLoading = false;
      this.detailLogText = '';
      this.detailLogError = '';

      if (!this.isReadyStatus(run.status)) {
        this.detailNotReady = true;
        return;
      }

      await Promise.all([
        this.fetchDetailResult(),
        this.fetchDetailLog(true)
      ]);
    },
    async fetchDetailResult(isAutoRefresh = false) {
      const jobId = this.selectedRun ? this.selectedRun.job_id : '';
      if (!this.selectedRun || !jobId) {
        return;
      }
      if (!this.isReadyStatus(this.selectedRun.status)) {
        this.detailNotReady = true;
        return;
      }

      this.detailLoading = true;
      this.detailError = '';
      try {
        const data = await getResult(jobId, {
          page: this.detailPage,
          page_size: this.detailPageSize
        });
        this.detailResult = data || null;
        this.detailNotReady = false;
      } catch (error) {
        const status = error?.response?.status;
        const code = error?.response?.data?.error?.code || error?.response?.data?.code;
        if (status === 409 && code === 'RESULT_NOT_READY') {
          this.detailNotReady = true;
          this.detailError = '';
          if (!isAutoRefresh) {
            this.detailResult = null;
          }
          return;
        }
        this.detailError = getErrorMessage(error, '任务结果加载失败');
      } finally {
        this.detailLoading = false;
      }
    },
    async fetchDetailLog(silent = false) {
      const jobId = this.selectedRun ? this.selectedRun.job_id : '';
      if (!this.selectedRun || !jobId || this.detailLogLoading) {
        return;
      }
      this.detailLogLoading = true;
      if (!silent) {
        this.detailLogError = '';
      }
      try {
        const data = await getLog(jobId);
        this.detailLogText = normalizeLogPayload(data) || '';
        this.detailLogError = '';
      } catch (error) {
        const status = error?.response?.status;
        if (status === 404) {
          // 日志接口已实现（GET /jobs/<id>/log）：404 = 任务或日志文件尚不存在
          this.detailLogText = '';
          this.detailLogError = '暂无运行日志';
          return;
        }
        this.detailLogError = getErrorMessage(error, '日志加载失败');
      } finally {
        this.detailLogLoading = false;
      }
    },
    // 行内 toast（StrategyBatchDetail 同谱）：4s 自动消隐，重复触发重置计时
    showToast(message, type = 'ok') {
      this.toast = message;
      this.toastType = type;
      if (this.toastTimer) {
        clearTimeout(this.toastTimer);
      }
      this.toastTimer = setTimeout(() => {
        this.toast = '';
        this.toastTimer = null;
      }, 4000);
    },
    clearDeleteConfirm() {
      if (this.deleteConfirmTimer) {
        clearTimeout(this.deleteConfirmTimer);
        this.deleteConfirmTimer = null;
      }
      this.deleteConfirmRunId = '';
    },
    // 两步内联确认（禁 window.confirm）：首点武装（钮变「确认删除？」），
    // 5s 内再点执行；超时自动复位。确认态跨行失效（computed 比对选中行）
    handleDeleteRunClick() {
      if (this.deleting) {
        return;
      }
      if (!this.deleteConfirmActive) {
        this.deleteConfirmRunId = this.selectedRun ? rowKeyOf(this.selectedRun) : '';
        if (this.deleteConfirmTimer) {
          clearTimeout(this.deleteConfirmTimer);
        }
        this.deleteConfirmTimer = setTimeout(() => {
          this.clearDeleteConfirm();
        }, 5000);
        return;
      }
      this.executeDeleteSelectedRun();
    },
    async executeDeleteSelectedRun() {
      const run = this.selectedRun;
      if (!run || !run.job_id) {
        return;
      }
      this.clearDeleteConfirm();
      this.deleting = true;
      try {
        await deleteJob(run.job_id);
        this.showToast(`运行 ${run.job_id} 已删除`, 'ok');
        this.resetDetailState(); // 关详情（选中/详情态/确认态一并清）
        this.detailClosedByDelete = true; // 重取不自动选首行——关详情语义保持
        await this.fetchRuns();
      } catch (error) {
        this.showToast(getErrorMessage(error, '删除失败'), 'error');
      } finally {
        this.deleting = false;
      }
    },
    async goPrevRunsPage() {
      if (this.runsPage <= 1 || this.runsLoading) {
        return;
      }
      this.runsPage -= 1;
      this.resetDetailState();
      await this.fetchRuns();
    },
    async goNextRunsPage() {
      if (this.runsPage >= this.runsTotalPages || this.runsLoading) {
        return;
      }
      this.runsPage += 1;
      this.resetDetailState();
      await this.fetchRuns();
    },
    async goPrevDetailPage() {
      if (this.detailPage <= 1 || this.detailLoading) {
        return;
      }
      this.detailPage -= 1;
      await this.fetchDetailResult();
    },
    async goNextDetailPage() {
      if (this.detailPage >= this.detailTradeTotalPages || this.detailLoading) {
        return;
      }
      this.detailPage += 1;
      await this.fetchDetailResult();
    },
    renderChart() {
      if (this.chart) {
        this.chart.destroy();
        this.chart = null;
      }
      if (!this.hasEquityData || !this.$refs.equityChart) {
        return;
      }

      const context = this.$refs.equityChart.getContext('2d');
      if (!context) {
        return;
      }

      // 每次重绘现场取令牌（主题翻面即生效，不做闭包缓存）
      const t = readChartTokens();
      applyChartJsDefaults(t, Chart);

      const datasets = [
        {
          label: '策略净值',
          data: this.equityNav,
          borderColor: t.s1,
          backgroundColor: areaFill(t.s1, 0.08),
          borderWidth: 2,
          pointRadius: 0,
          tension: 0.2,
          spanGaps: true
        }
      ];

      if (this.benchmarkNav.length) {
        const bench = seriesLine(t, 1);
        datasets.push({
          label: '基准净值',
          data: this.benchmarkNav,
          borderColor: bench.color,
          borderWidth: bench.width,
          borderDash: [6, 4],
          pointRadius: 0,
          tension: 0.2,
          spanGaps: true
        });
      }

      this.chart = new Chart(context, {
        type: 'line',
        data: {
          labels: this.equityDates,
          datasets
        },
        options: {
          animation: false,
          responsive: true,
          maintainAspectRatio: false,
          interaction: {
            mode: 'index',
            intersect: false
          }
        }
      });
    }
  }
};
</script>

<style scoped>
/* 整幅单一卡面（正典 ReportLibrary .page-container 语法）：报头 / 策略上下文 /
   状态带 / 检索条 / 两栏区同处一张 surface 卡，内部分隔一律交给 hairline。
   原形态 = 报头无卡面 + 下方两张带边框子卡，同页三套容器语法 → 视觉断裂 */
.history-page {
  display: flex;
  flex-direction: column;
  gap: 0;
  max-width: var(--page-max);
  margin: 0 auto;
  background: var(--surface);
  border: 1px solid var(--hairline);
  border-radius: var(--radius-ctl);
  /* 圆角由整幅卡面统一承担，内部块不再各自取圆角 */
  overflow: hidden;
}

/* 时间线 / 详情两区降为「卡内列」：不再自带边框与圆角（消除卡面套边框盒的
   框中框），列间分隔改由 .runs-panel 右沿 hairline 承担 */
.panel {
  background: transparent;
  border: none;
  border-radius: 0;
  padding: 0;
  min-width: 0;
}

/* Z1 档案报头：eyebrow→大字→folio 计数竖排成组，操作组贴右下（.sec-mast 同谱） */
/* .archive-mast 根级六项（display/justify/align/gap/padding/border-bottom）已交还 theme/global.css 的 .page-mast 正典 */

/* mono kicker 方言（cmd-back / sec-eyebrow 同源）：小号距阔 ink-3 */
.mast-kicker {
  margin: 0;
  font-family: var(--font-mono);
  font-size: 10px;
  letter-spacing: 0.18em;
  text-transform: uppercase;
  color: var(--ink-3);
  white-space: nowrap;
}

/* 身份列（eyebrow / 大字 / 计数）竖排成组；去掉 nowrap——长标题在窄栏应折行，
   而不是把右侧操作组挤出报头 */
.mast-id {
  display: flex;
  flex-direction: column;
  min-width: 0;
}

.mast-title {
  margin: 2px 0 0;
  font-size: var(--fs-title);
  font-weight: 700;
  line-height: 1.2;
  color: var(--ink);
}

.mast-count {
  margin: var(--sp-1) 0 0;
  font-size: var(--fs-meta);
  color: var(--ink-2);
}

.folio {
  font-family: var(--font-mono);
  font-size: 18px;
  font-weight: 700;
  color: var(--gold);
}

.mast-side {
  margin-left: auto;
  /* 报头改竖排后按基线贴底对齐，操作组与大字同沿 */
  align-self: flex-end;
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--sp-2);
}

.tool-row { display: flex; gap: var(--sp-1); }

/* AUTO·3s 脉冲徽：有 queued/running 在跑才渲染（hasActiveRuns），accent 呼吸点 */
.auto-badge {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 3px 8px;
  border: 1px solid var(--hairline);
  border-radius: var(--radius-ctl);
  font-family: var(--font-mono);
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 0.14em;
  color: var(--accent);
  white-space: nowrap;
}

.auto-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--accent);
  animation: auto-pulse 1.4s ease-in-out infinite;
}

@keyframes auto-pulse {
  0%, 100% { opacity: 1; }
  50% { opacity: 0.15; }
}

/* Z1.5 策略上下文条：accent 左Inset 线（上下文语义），名称截断 + 引擎徽 + 右侧动作钮 */
.context-bar {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--sp-2);
  /* 上下文条改为卡内横带（贴边、下沿 hairline），不再是卡里浮着的一个边框盒；
     accent 左沿由 border-left 改 inset 阴影——去掉盒子的同时保住「当前范围」提示 */
  margin: 0;
  padding: var(--sp-2) var(--sp-3);
  background: var(--surface-2);
  border: none;
  border-bottom: 1px solid var(--hairline);
  border-radius: 0;
  box-shadow: inset 3px 0 0 var(--accent);
  min-width: 0;
}

.context-kicker {
  font-family: var(--font-mono);
  font-size: 10px;
  letter-spacing: 0.18em;
  text-transform: uppercase;
  color: var(--ink-3);
  white-space: nowrap;
}

.context-divider {
  width: 1px;
  height: 14px;
  background: var(--hairline);
}

.context-name {
  font-weight: 700;
  font-size: 14px;
  color: var(--ink);
  min-width: 0;
  max-width: 46ch;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.context-spacer { margin-left: auto; }

/* 引擎徽：元数据直显（零引擎字面量分支——徽文案=engine 值本体） */
.engine-badge {
  display: inline-flex;
  align-items: center;
  padding: 2px 6px;
  border: 1px solid var(--hairline);
  border-radius: var(--radius-ctl);
  font-family: var(--font-mono);
  font-size: 10px;
  letter-spacing: 0.08em;
  color: var(--ink-2);
  background: var(--surface);
  white-space: nowrap;
}

/* 来源徽：词本体判别，色不独载语义也不排高下——三源同一中性徽。
   唯 paper（模拟实盘）不是回测运行、是另一类运行载体，换材料（ink 反色实底）区分。
   本表与 UnifiedReport.vue .source-badge 同构：跨页同义必同色——原 job=accent /
   batch=gold 会被读成来源有主次，且与报告页那套配色打架 */
.source-badge {
  display: inline-flex;
  align-items: center;
  padding: 2px 6px;
  border: 1px solid var(--hairline);
  border-radius: var(--radius-ctl);
  font-size: 11px;
  font-weight: 600;
  color: var(--ink-2);
  background: var(--surface);
  white-space: nowrap;
}

.source-badge.source-paper {
  color: var(--surface);
  background: var(--ink);
  border-color: var(--ink);
}

/* Z2 状态汇总带外槽（带体语法在 JobStatusBand 内）：上下等距 + 下沿 hairline，
   与上下文条/检索条同有一条分隔节奏，不再靠单边 margin 硬撑 */
.band-row {
  padding: var(--sp-2) var(--sp-3);
  border-bottom: 1px solid var(--hairline);
}

/* Z3 检索条：mono kicker 标签 + select（testid/行为冻结） */
.filter-bar {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--sp-2);
  padding: var(--sp-2) var(--sp-3);
  border-bottom: 1px solid var(--hairline);
}

.filter-kicker {
  font-family: var(--font-mono);
  font-size: 10px;
  letter-spacing: 0.18em;
  text-transform: uppercase;
  color: var(--ink-3);
  cursor: pointer;
}

.filter-select {
  border: 1px solid var(--hairline);
  border-radius: var(--radius-ctl);
  padding: 5px 8px;
  font-size: 12px;
  color: var(--ink);
  background: var(--surface);
  max-width: 260px;
  transition: border-color 0.15s ease;
}

.filter-select:hover { border-color: var(--ink-3); }
.filter-select:focus:not(:focus-visible) { outline: none; border-color: var(--accent); }
.filter-select:disabled { opacity: 0.5; cursor: not-allowed; }

/* 主从比例修正：时间线是 8 列定宽表格（.table min-width 980px），需要版面主体；
   原 1fr / 1.35fr 把表格压到 43%、把详情面板抬到 57% —— 比例倒置是本页「挤」的
   主因。列间分隔交给 hairline 而非 gap，与整幅卡面的单层容器语法同构。
   1.9fr 取版面宽度算式的解：卡面宽 = min(视口 - 2*sp-3, --page-max 1600)，
   左列需 ≥ 980 + 2*sp-3 才不触发列内横滚；1.72fr 时满版也只有 1011px（差 1px
   仍横滚），1.9fr 在 1600 版面上左列 1027px 起可容纳，更窄视口交给 overflow-x 优雅降级，
   详情列同屏仍有 ~540px 承载档案字段与图表 */
.content-grid {
  display: grid;
  grid-template-columns: minmax(0, 1.9fr) minmax(0, 1fr);
  gap: 0;
  align-items: stretch;
}

/* 折叠态：详情列独占整幅。原实现给收起后的轨道保留一个窄栅格列，而 .content-grid
   是 align-items:stretch——窄轨被拉到详情面板满高，收起后左侧多出一根贯通整页的
   空白竖条 + 竖排文字，观感等同于「页面塌成手机版」，这就是收起后崩坏的真因 */
.content-grid.runs-collapsed {
  grid-template-columns: minmax(0, 1fr);
}

/* 主列右沿 hairline = 列分隔；折叠态不是「列」而是一条整幅横带，分隔走下沿 */
.runs-panel {
  border-right: 1px solid var(--hairline);
}

/* 窄屏单列堆叠：两列时表格实用宽度不足 980px 会被切到不可读，详情面板本就不
   依赖并排语境；1280px 为表格可读宽 + 侧栏最小宽的经验交点 */
@media (max-width: 1280px) {
  .content-grid {
    grid-template-columns: minmax(0, 1fr);
  }

  .runs-panel {
    border-right: none;
    border-bottom: 1px solid var(--hairline);
  }
}

/* 面板 kicker 条（时间线/详情共用）：mono 标签 + folio/mono 值 + 右侧操作 */
.panel-kicker {
  display: flex;
  align-items: center;
  gap: var(--sp-2);
  padding: var(--sp-2) var(--sp-3);
  border-bottom: 1px solid var(--hairline);
  min-width: 0;
}

.kicker-label {
  font-family: var(--font-mono);
  font-size: 11px;
  letter-spacing: 0.14em;
  text-transform: uppercase;
  color: var(--ink);
  white-space: nowrap;
}

.kicker-folio {
  font-family: var(--font-mono);
  font-size: 12px;
  font-weight: 700;
  color: var(--gold);
}

.panel-collapse {
  margin-left: auto;
  border: none;
  background: none;
  padding: 2px 4px;
  cursor: pointer;
  font-family: var(--font-mono);
  font-size: 10px;
  letter-spacing: 0.14em;
  color: var(--ink-3);
}

.panel-collapse:hover { color: var(--accent); }

/* 折叠态 = 一条整幅横带：横排展开钮 + 继续报运行条数。writing-mode 竖排退役——
   它只在有固定列宽的窄轨里成立，一旦单列堆叠就退化成一行竖字怪相 */
.runs-collapsed-panel {
  display: flex;
  align-items: center;
  gap: var(--sp-2);
  min-height: var(--sp-5);
  padding: var(--sp-2) var(--sp-3);
  border-bottom: 1px solid var(--hairline);
}

.panel-expand {
  border: none;
  background: transparent;
  cursor: pointer;
  padding: var(--sp-1) 0;
  font-family: var(--font-mono);
  font-size: 10px;
  letter-spacing: 0.18em;
  color: var(--ink-3);
}

.panel-expand:hover { color: var(--accent); }

.meta-text {
  font-size: 12px;
  color: var(--ink-2);
}

/* Z4 运行时间线：colgroup 定宽 + mono 大写表头 + 行 hover/选中 inset 语法。
   滚动盒不再自带 border/radius —— 它在卡面内，再套一层边框就是框中框双线 */
.table-scroll {
  margin: var(--sp-3);
  border: none;
  border-radius: 0;
  background: transparent;
  overflow-x: auto;
}

.table {
  width: 100%;
  border-collapse: collapse;
  table-layout: fixed;
  min-width: 980px;
}

.col-state { width: 9%; } .col-source { width: 8%; } .col-strategy { width: 19%; }
.col-run { width: 16%; } .col-time { width: 13%; } .col-duration { width: 8%; }
.col-metrics { width: 15%; } .col-ops { width: 12%; }

.table thead th {
  padding: 8px 10px;
  text-align: left;
  vertical-align: middle;
  font-family: var(--font-mono);
  font-size: 10px;
  font-weight: 400;
  letter-spacing: 0.14em;
  text-transform: uppercase;
  color: var(--ink-3);
  border-bottom: 1px solid var(--rule);
}

/* 排序 th 正典（ReportLibrary/StrategyBatch 同源）：键盘可达 + hover accent + 激活加重 */
th.sortable { cursor: pointer; user-select: none; }
th.sortable:hover { color: var(--accent); }
th.sortable:focus-visible { outline: 1px solid var(--accent); outline-offset: -1px; }
th.sortable[aria-sort]:not([aria-sort='none']) { color: var(--ink); font-weight: 700; }
.sort-mark { color: var(--accent); margin-left: 2px; }

.table tbody td {
  padding: 10px;
  vertical-align: middle;
  font-size: 13px;
  color: var(--ink);
  border-bottom: 1px solid var(--hairline);
}

.data-row { cursor: pointer; }
.data-row td { box-shadow: inset 3px 0 0 transparent; transition: background-color 0.15s; }
.data-row:hover td { background: var(--surface-2); box-shadow: inset 3px 0 0 var(--rule); }
.data-row.is-selected td { background: var(--accent-soft); box-shadow: inset 3px 0 0 var(--accent); }

/* 状态格：脉冲点 + 状态词令牌（归一词表：running 700 accent / success·no_trade 400 ink-2 /
   failed 700 danger+✕ / cancelled·queued 400 ink-3；成功不绿；色不独载——点带状态词 title） */
.cell-state { min-width: 0; }
.state-cell { display: inline-flex; align-items: center; gap: 6px; min-width: 0; }

.status-dot {
  flex: 0 0 auto;
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--ink-3);
}

.status-dot.status-running {
  background: var(--accent);
  animation: dot-pulse 1.4s ease-in-out infinite;
}

.status-dot.status-success,
.status-dot.status-no-trade { background: var(--ink-2); }
.status-dot.status-failed { background: var(--danger); }

@keyframes dot-pulse {
  0%, 100% { opacity: 1; }
  /* 谷值 0.15 正典归一（auto-pulse/band-pulse 同值——审③ Minor） */
  50% { opacity: 0.15; }
}

/* 动效退化（paper 族先例）：AUTO 徽与运行状态点退化为静点不闪（轮询不受影响） */
@media (prefers-reduced-motion: reduce) {
  .auto-dot,
  .status-dot.status-running { animation: none; }
}

.status-tag {
  display: inline-flex;
  align-items: center;
  font-family: var(--font-mono);
  font-size: 11px;
  letter-spacing: 0.08em;
  font-weight: 700;
  white-space: nowrap;
}

.status-running { color: var(--accent); }
.status-success { color: var(--ink-2); font-weight: 400; }
.status-no-trade { color: var(--ink-2); font-weight: 400; }
.status-failed { color: var(--danger); }
/* ✕ 前缀只挂状态词，不挂状态点 */
.status-tag.status-failed::before { content: '✕ '; }
.status-cancelled { color: var(--ink-3); font-weight: 400; }
.status-queued { color: var(--ink-3); font-weight: 400; }
/* unknown = 静默族（词位 '—'+title 未知状态，色不独载——F5 禁造数呈现端） */
.status-unknown { color: var(--ink-3); font-weight: 400; }

/* 策略格：name 主行（引擎徽随行）+ strategy_id 副行，全部单行截断 + :title 兜底 */
.cell-strategy { min-width: 0; }

.strategy-name-row {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
}

.strategy-name {
  min-width: 0;
  font-weight: 600;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.strategy-sub {
  margin-top: 2px;
  font-size: 11px;
  color: var(--ink-2);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

/* 运行格：job_id mono + 复制钮，单行截断 */
.cell-run { min-width: 0; }

.run-id-row { display: flex; align-items: center; gap: 6px; min-width: 0; }

.run-id {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-weight: 600;
}

/* 时间格：epoch → 本地化时间串，单行截断 */
.cell-time { min-width: 0; }

.time-line {
  display: block;
  font-size: 12px;
  color: var(--ink-2);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

/* 耗时格 */
.cell-duration { min-width: 0; }

.duration-line {
  display: block;
  font-size: 12px;
  font-weight: 600;
  color: var(--ink);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

/* 指标格：摘要 chips 文本串，单行截断 + :title 全显 */
.cell-metrics {
  min-width: 0;
  font-size: 12px;
  color: var(--ink-2);
}

.metrics-line {
  display: block;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, 'Liberation Mono', monospace;
  font-variant-numeric: tabular-nums;
}

.empty-cell {
  text-align: center;
  color: var(--ink-3);
  padding: 16px 10px;
}

/* 行操作文字链接排：常态 ink 600、hover accent */
.row-actions { white-space: nowrap; }

.row-action {
  border: none;
  background: none;
  padding: 2px 4px;
  cursor: pointer;
  font: inherit;
  font-size: 12px;
  /* 「复制」被窄列压成竖排两行（复/制）——钮不参与压缩，先占位再让 mono id 截断 */
  white-space: nowrap;
  flex: none;
  font-weight: 600;
  color: var(--ink);
  border-bottom: 1px solid var(--hairline);
}

.row-action:hover:not(:disabled) { color: var(--accent); border-bottom-color: var(--accent); }
.row-action:disabled { opacity: 0.45; cursor: not-allowed; }
.row-action + .row-action { margin-left: 8px; }

.mono {
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, 'Liberation Mono', monospace;
  word-break: break-all;
}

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

.btn-secondary {
  background: var(--surface);
}

/* 次操作降档：透明底+hairline，hover 走 accent 语法（与 .btn-secondary 基语法一致，仅默认更静） */
.btn-quiet { background: transparent; border-color: var(--hairline); }
.btn-quiet:hover:not(:disabled) { border-color: var(--accent); color: var(--accent); }

/* 详情区小钮（「刷新日志」「查看完整报告」）沿用本页 mini 语法 */
.btn-mini {
  padding: 4px 8px;
  font-size: 12px;
}

/* 页码排印：文字钮 + folio 期数（total = 后端过滤后真数） */
.pager { display: flex; justify-content: center; align-items: baseline; gap: var(--sp-4); padding: var(--sp-3); }
.pager-meta { font-family: var(--font-mono); font-size: 12px; color: var(--ink-2); }
.pager-split { margin: 0 6px; color: var(--ink-3); }
.pager .btn { border: none; background: none; color: var(--ink); font-weight: 600; padding: 2px 6px; }
.pager .btn:hover:not(:disabled) { color: var(--accent); background: none; }
.pager .btn:disabled { opacity: 0.45; }

/* 详情面板内层分页（冻结区沿用） */
.pagination {
  margin-top: var(--sp-2);
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: var(--sp-2);
}

.empty-block {
  text-align: center;
  color: var(--ink-2);
  padding: 16px;
}

.detail-top-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--sp-2);
  margin: var(--sp-3) var(--sp-3) 0;
}

.detail-status-group {
  display: inline-flex;
  align-items: center;
  gap: var(--sp-2);
  min-width: 0;
}

.detail-time-row {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  flex-wrap: wrap;
  gap: var(--sp-3);
}

/* 删除钮（详情面板，job 终态行专用）：danger 词syntax（成功不绿同纪律——
   破坏性操作刺眼）；确认态 = inset danger 环 + 加重（无 danger-soft 令牌，
   band-cell is-active 同谱） */
.detail-delete-btn { color: var(--danger); }
.detail-delete-btn:hover:not(:disabled) { border-color: var(--danger); color: var(--danger); }
.detail-delete-btn.is-confirm {
  box-shadow: inset 0 0 0 1px var(--danger);
  font-weight: 700;
}

/* 报告直达钮（详情操作区主操作）：accent 语义色——与删除钮 danger 同族语法，
   一正向出口一破坏入口，色各表其义 */
.detail-report-btn { color: var(--accent); border-color: var(--accent); font-weight: 600; }
.detail-report-btn:hover:not(:disabled) { border-color: var(--accent); color: var(--accent); background: var(--surface-2); }

/* 档案 eyebrow 行（契约字段 1/6 落点）：来源徽居左 + 范围钮居右；侧距与
   detail-top-row 同谱 */
.detail-eyebrow {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--sp-2);
  margin: var(--sp-3) var(--sp-3) 0;
}

/* 档案字段区（契约字段 3/4 落点）：label/value 两列排印，上沿 hairline 分隔。
   不再自带边框盒——详情面板已在卡面内，再套一个带边框圆角盒就是框中框。
   缺值行由模板 v-if 控制不渲染（禁造数纪律在模板层，此层只管呈现） */
.detail-dossier {
  margin: var(--sp-3) var(--sp-3) 0;
  padding: var(--sp-2) 0 0;
  border: none;
  border-top: 1px solid var(--hairline);
  background: transparent;
  display: grid;
  gap: var(--sp-2);
}

.dossier-row {
  display: grid;
  grid-template-columns: 64px minmax(0, 1fr);
  gap: 8px;
  align-items: baseline;
}

/* 标签列：与 .metric-name 同谱（mono 小号灰字短标签） */
.dossier-label {
  font-family: var(--font-mono);
  font-size: 10px;
  letter-spacing: 0.08em;
  color: var(--ink-3);
  white-space: nowrap;
}

/* 值列：flex 容纳引擎徽/行内钮等子件；mono 字法由 .mono 复用承载，此层只管
   颜色与收敛 */
.dossier-value {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 8px;
  min-width: 0;
  color: var(--ink);
  font-size: 12px;
  /* 长 ID（32 位 uuid/job）在窄详情列必须能折行：外层卡面 overflow:hidden 会把
     不折行的长串静默裁掉，用户既看不到尾也复制不全 */
  overflow-wrap: anywhere;
  word-break: break-all;
}

/* ── 指标排印正典（取代原「带边框方卡族」：.metric-chip / .summary-card 整族退役）
   方卡把每个数值封成孤岛：标签与值都居中缩在框里，纵向无法对齐比较，16 项平铺时
   更读不出主次——「一堆数字不知道看哪个」就是这么来的。
   改为编辑排版语法：mono 短标签靠左 + tabular-nums 值靠右 + 行 hairline 走行，
   等宽数字保证小数位对齐，视线能沿值列直接下扫；组标题走 2px rule 与全站报头同谱 */
.metric-headline {
  display: flex;
  align-items: flex-start;
  flex-wrap: wrap;
  gap: var(--sp-2) var(--sp-5);
  padding-bottom: var(--sp-3);
  border-bottom: 1px solid var(--hairline);
}

.metric-headline-item {
  display: flex;
  flex-direction: column;
  gap: var(--sp-1);
  min-width: 0;
}

.metric-headline-label {
  margin: 0;
  font-family: var(--font-mono);
  font-size: var(--fs-meta);
  letter-spacing: 0.14em;
  text-transform: uppercase;
  color: var(--ink-3);
}

/* 头版值用 --fs-title 与大号字重建立唯一视觉重心；余下指标一律降为 13px 表列 */
.metric-headline-value {
  margin: 0;
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, 'Liberation Mono', monospace;
  font-size: var(--fs-title);
  font-weight: 700;
  line-height: 1.15;
  color: var(--ink);
  font-variant-numeric: tabular-nums;
}

.metric-groups {
  display: grid;
  /* 组宽 260px 下限 = 「标签 + 值」单行不折行的实测最小值；列数随详情列实际
     宽度自适应，折叠/堆叠/展开三态共用一套规则，不再靠视口断点各调一次 */
  grid-template-columns: repeat(auto-fill, minmax(260px, 1fr));
  gap: var(--sp-4) var(--sp-5);
  margin-top: var(--sp-3);
}

.metric-group {
  min-width: 0;
}

.metric-group-title {
  display: flex;
  align-items: baseline;
  gap: var(--sp-2);
  margin: 0 0 var(--sp-1);
  padding-bottom: var(--sp-1);
  border-bottom: 2px solid var(--rule);
  font-family: var(--font-mono);
  font-size: var(--fs-meta);
  letter-spacing: 0.14em;
  text-transform: uppercase;
  color: var(--ink);
}

.metric-group-count {
  margin-left: auto;
  font-size: var(--fs-meta);
  letter-spacing: 0;
  color: var(--ink-3);
}

/* 次要组标题＝按钮：排印与 <p> 版标题同谱（button 的 UA 边框/内边距/字体必须
   显式复位，否则在 hairline 版式里长出一圈金属边） */
.metric-group-toggle {
  width: 100%;
  padding: 0 0 var(--sp-1);
  border: none;
  border-bottom: 2px solid var(--rule);
  background: transparent;
  text-align: left;
  cursor: pointer;
}

/* hover 时计数一起变：只动标题会让右侧计数像还停在 --ink-3 的死字 */
.metric-group-toggle:hover,
.metric-group-toggle:hover .metric-group-count { color: var(--accent); }

.metric-line {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: var(--sp-3);
  padding: var(--sp-1) 0;
  border-bottom: 1px solid var(--hairline);
}

.metric-line:last-child {
  border-bottom: none;
}

.metric-name {
  min-width: 0;
  color: var(--ink-2);
  font-size: 12px;
}

.metric-num {
  flex: 0 0 auto;
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, 'Liberation Mono', monospace;
  font-size: 13px;
  font-weight: 600;
  color: var(--ink);
  font-variant-numeric: tabular-nums;
  overflow-wrap: anywhere;
}

/* 涨跌着色（A 股语法 --up 红涨 / --down 绿跌）：仅词表声明 signed 的项会拿到这两个
   类，色为辅、词与数为主；对比度已由 tokenContrast 门禁钉（up/down × surface ≥4.5） */
.metric-num.is-up,
.metric-headline-value.is-up { color: var(--up); }

.metric-num.is-down,
.metric-headline-value.is-down { color: var(--down); }

/* 详情档案指标摘要：与分组表同一行语法，靠上沿 hairline 与档案字段区分层 */
.detail-metrics {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(150px, 1fr));
  gap: 0 var(--sp-4);
  margin: var(--sp-3) var(--sp-3) 0;
  padding-top: var(--sp-2);
  border-top: 1px solid var(--hairline);
}

/* 摘要条是多列网格：.metric-line:last-child 只能去掉全局最后一行的下沿线，
   各列底沿会参差。这一层靠上沿 hairline 与档案字段区分层，行内不走行线；
   行线只保留在 .metric-group（单列语义）里 */
.detail-metrics .metric-line {
  border-bottom: none;
}

/* 详情正文：原 160px sticky 侧栏 + 内容双列，在收窄后的详情列里再切一刀，
   且 sticky top:76px 假设了一个不存在的滚动容器（页面滚动在 window 上，
   面板自身不滚 → 侧栏既不粘也错位）。改单列 + 横向 tab 条 */
.detail-layout {
  display: block;
  padding: var(--sp-3);
}

/* tab 条升为横向语法（RunReport .tab-nav / 正典下划线 tab 同源）：
   窄列里横向排布比竖排侧栏省一半高度，下划线态与全站 tab 语义一致 */
.detail-nav {
  display: flex;
  align-items: flex-end;
  flex-wrap: wrap;
  gap: var(--sp-1);
  background: transparent;
  border: none;
  border-radius: 0;
  border-bottom: 1px solid var(--hairline);
  padding: 0;
  margin-bottom: var(--sp-3);
}

.detail-nav-item {
  width: auto;
  text-align: center;
  border: none;
  border-bottom: 2px solid transparent;
  background: transparent;
  padding: 6px 10px;
  border-radius: 0;
  cursor: pointer;
  font-weight: 600;
  font-size: 12px;
  color: var(--ink-3);
  transition: color 0.15s ease, border-color 0.15s ease;
}

.detail-nav-item:hover {
  background: transparent;
  color: var(--ink);
  border-bottom-color: var(--ink-3);
}

.detail-nav-item.active {
  background: transparent;
  color: var(--accent);
  border-bottom-color: var(--accent);
}

.detail-content {
  min-width: 0;
}

.detail-section {
  min-width: 0;
}

.result-section {
  margin-top: var(--sp-3);
}

/* 明细表滚动盒与时间线表格同语法：卡内不再自带边框（表头 rule + 行 rule 已足以
   界定边界，外加边框是框中框） */
.table-wrap {
  overflow: auto;
  border: none;
  border-radius: 0;
}

.data-table {
  width: 100%;
  border-collapse: collapse;
  min-width: 840px;
  font-size: 13px;
}

.data-table th,
.data-table td {
  border-bottom: 1px solid var(--hairline);
  padding: 8px 10px;
  text-align: left;
  white-space: nowrap;
  vertical-align: middle;
}

.data-table th {
  background: var(--surface-2);
  color: var(--ink);
  font-weight: 700;
}

.trades-data-table {
  min-width: 1200px;
}

.section-sub-title {
  margin-bottom: var(--sp-2);
  font-size: 14px;
  font-weight: 700;
  color: var(--ink);
}

.section-sub-title-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

/* 日志块走全站代码/日志正典（canvas 实底 + 反色字，同 UnifiedReport .extra-pre）：
   与相邻正文的材料区分靠「深色代码面」，不靠再加一圈 hairline */
.log-block {
  margin: 0;
  border: none;
  border-radius: var(--radius-ctl);
  padding: var(--sp-3);
  background: var(--canvas);
  color: var(--surface);
  min-height: 140px;
  max-height: 320px;
  overflow: auto;
  font-size: 12px;
  line-height: 1.5;
  white-space: pre-wrap;
  word-break: break-word;
}

.chart-wrap {
  height: 300px;
  border: 1px solid var(--hairline);
  border-radius: var(--radius-ctl);
  padding: 10px;
}

.error-line {
  margin-top: 8px;
  color: var(--danger);
  font-weight: 700;
  font-size: 13px;
}

.error-line::before {
  content: '✕ ';
}

/* 页级错误行：与检索条横向内距对齐（详情区内 error-line 不受影响） */
.history-page > .error-line {
  margin: var(--sp-2) var(--sp-3) 0;
}

/* 页级提示行（?job_id 定位未命中）：静色非阻塞，与错误行同槽不同语义 */
.hint-line {
  margin: var(--sp-2) var(--sp-3) 0;
  color: var(--ink-2);
  font-size: 13px;
}

/* 行内 toast（StrategyBatchDetail 同谱）：成功灰阶、失败 danger 刺眼 + ✕（§12.4 禁绿） */
.inline-toast {
  margin: var(--sp-2) var(--sp-3) 0;
  padding: 8px 12px;
  font-size: 12px;
  border: 1px solid var(--hairline);
  border-radius: var(--radius-ctl);
  background: var(--surface-2);
  color: var(--ink-2);
}

.inline-toast.error {
  color: var(--danger);
  font-weight: 700;
}

.inline-toast.error::before {
  content: '✕ ';
}

@media (max-width: 760px) {
  .detail-top-row {
    align-items: flex-start;
    flex-direction: column;
  }

  .detail-time-row {
    justify-content: flex-start;
    gap: var(--sp-2);
  }

  .detail-nav-item {
    padding: var(--sp-2) 10px;
    font-size: 12px;
  }
}
</style>
