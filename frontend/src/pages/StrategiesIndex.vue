<template>
  <div class="strategies-page">
    <div class="page-container">
      <header class="page-mast sec-mast">
        <div class="sec-id">
          <p class="sec-eyebrow">Strategies · 策略档案</p>
          <h2 class="sec-title">策略管理</h2>
          <p class="sec-count"><span class="folio">{{ total }}</span> 条在册<span v-if="loading"> · 刷新中</span></p>
        </div>
        <div class="sec-actions">
          <div class="tool-row">
            <button class="btn btn-secondary btn-quiet" :disabled="loading" @click="fetchList()">
              {{ loading ? '刷新中...' : '刷新' }}
            </button>
            <button class="btn btn-secondary btn-quiet" type="button" @click="openImportDialog">导入</button>
            <button class="btn btn-secondary btn-quiet" type="button" @click="openScanDialog">扫描收录</button>
          </div>
          <button class="btn btn-primary" @click="handleCreateStrategy">新建策略</button>
        </div>
      </header>

      <div class="filter-bar">
        <select v-model="filters.source" class="text-input filter-select"
                title="按来源筛选" @change="handleFilterChange">
          <option value="">全部来源</option>
          <option value="created">新建</option>
          <option value="imported">导入</option>
          <option value="scanned">扫描</option>
        </select>
        <select v-model="filters.classification" class="text-input filter-select"
                title="按可运行性筛选" @change="handleFilterChange">
          <option value="">全部可运行性</option>
          <option value="runnable">可运行</option>
          <option value="needs_review">待复核</option>
          <option value="unsupported">不支持</option>
          <option value="not_strategy">非策略</option>
        </select>
        <!-- 目录筛选：/batch 策略清单退役后由本页承接（服务端前缀过滤）。
             口径同语料侧 inventory.get_folders()——facet 是全量分组计数，不随其他过滤变化。 -->
        <select v-model="filters.folder" class="text-input filter-select-wide"
                title="按目录筛选（语料库目录前缀，服务端过滤）" @change="handleFilterChange">
          <option value="">全部目录</option>
          <option v-for="f in folderOptions" :key="f.folder" :value="f.folder">
            {{ f.folder }}（{{ f.n }}）
          </option>
        </select>
        <div class="search-wrap">
          <input
            v-model.trim="keyword"
            class="text-input"
            type="text"
            placeholder="搜索策略名"
            @keyup.enter="handleFilterChange"
          >
        </div>
        <!-- W3-B 口径诚实：窗口（items 截窗）与全库（total）分列，禁拿窗口数当总数；
             本地过滤激活时才追加「命中」前缀（同一信息不重复呈现） -->
        <span class="filter-note">
          <template v-if="localFilterActive">命中 {{ displayRows.length }} · </template>窗口 {{ rows.length }} / 全库 {{ total }}
        </span>
      </div>

      <!-- W3-B 维度 facet 带：engine/source/classification chip 即时本地过滤（不进 fetch 参数）；
           计数 = 当前窗口在其他维度过滤上下文中的出现数，零值降静；词表与既有 select 选项同源 -->
      <div v-if="rows.length" class="facet-band">
        <div class="facet-group">
          <span class="facet-label mono" title="窗口内计数（本地过滤，不触发请求）">engine</span>
          <button v-for="facet in engineFacets" :key="facet.value" type="button"
                  class="facet-btn"
                  :class="{ active: chipFilters.engine === facet.value, quiet: !facet.count }"
                  :aria-pressed="chipFilters.engine === facet.value ? 'true' : 'false'"
                  @click="toggleChip('engine', facet.value)">
            {{ facet.label }} <span class="facet-count">{{ facet.count }}</span>
          </button>
        </div>
        <div class="facet-group">
          <span class="facet-label mono" title="窗口内计数（本地过滤，不触发请求）">source</span>
          <button v-for="facet in sourceFacets" :key="facet.value" type="button"
                  class="facet-btn"
                  :class="{ active: chipFilters.source === facet.value, quiet: !facet.count }"
                  :aria-pressed="chipFilters.source === facet.value ? 'true' : 'false'"
                  @click="toggleChip('source', facet.value)">
            {{ facet.label }} <span class="facet-count">{{ facet.count }}</span>
          </button>
        </div>
        <div class="facet-group">
          <span class="facet-label mono" title="窗口内计数（本地过滤，不触发请求）">classification</span>
          <button v-for="facet in classificationFacets" :key="facet.value" type="button"
                  class="facet-btn"
                  :class="{ active: chipFilters.classification === facet.value, quiet: !facet.count }"
                  :aria-pressed="chipFilters.classification === facet.value ? 'true' : 'false'"
                  @click="toggleChip('classification', facet.value)">
            {{ facet.label }} <span class="facet-count">{{ facet.count }}</span>
          </button>
        </div>
        <button v-if="localFilterActive" type="button" class="facet-clear"
                @click="clearLocalFilters">清除本地过滤</button>
      </div>

      <div v-if="selectedIds.length" class="batch-bar">
        <span class="batch-count">已选 <strong class="folio">{{ selectedIds.length }}</strong> 条</span>
        <div class="batch-actions">
          <button class="btn btn-secondary" type="button"
                  :disabled="!!deletingId"
                  title="清空当前勾选（筛选变化后选中集可能不在本页）"
                  @click="clearSelection">清空选择</button>
          <button class="btn btn-danger" type="button"
                  :disabled="!selectedIds.length || !!deletingId"
                  @click="handleBatchDelete">{{ deletingId === '__batch__' ? '删除中...' : `批量删除（${selectedIds.length}）` }}</button>
          <button class="btn btn-primary" type="button"
                  :disabled="!selectedIds.length || !allSelectedRunnable || !!deletingId"
                  :title="batchStartDisabledReason"
                  @click="openBatchStartDialog">批量回测</button>
        </div>
      </div>

      <div class="page-body">
        <div v-if="errorMessage" class="inline-error">
          {{ errorMessage }}
        </div>

        <div class="table-scroll">
          <table class="table">
            <colgroup>
              <col class="col-check"><col class="col-name"><col class="col-attr">
              <col class="col-class"><col class="col-date"><col class="col-ops">
            </colgroup>
            <thead>
              <tr>
                <th>
                  <input class="row-checkbox" type="checkbox"
                    :checked="isAllPageSelected"
                    :indeterminate.prop="isPageSelectionIndeterminate"
                    :disabled="!pageSelectableRows.length || !!deletingId"
                    title="全选本页可操作策略（镜像行除外）"
                    @change="toggleSelectAllOnPage($event)">
                </th>
                <th>名称</th>
                <th>属性</th>
                <th>可运行性</th>
                <th>更新</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              <tr v-if="editingNewRow" class="new-row">
                <td class="row-select-cell"></td>
                <td class="mono" colspan="2">
                  <input
                    ref="newStrategyInput"
                    v-model="newStrategyName"
                    class="inline-input"
                    type="text"
                    placeholder="输入策略名称（支持中文、字母、数字、下划线、中横线）"
                    @keydown="handleNewStrategyKeydown"
                  >
                </td>
                <td colspan="2" class="new-row-hint">
                  <span class="hint-text">输入策略名称后点击确认（自动生成 RQAlpha 模板代码）</span>
                </td>
                <td class="row-actions">
                  <button class="btn btn-primary" type="button" @click="confirmNewStrategy">确认</button>
                  <button class="btn btn-secondary" type="button" @click="cancelNewStrategy">取消</button>
                </td>
              </tr>
              <tr v-if="!rows.length && !editingNewRow && !errorMessage">
                <td colspan="6" class="empty-cell">
                  {{ loading ? '加载中...' : '暂无登记策略（可「新建策略」「导入」「扫描收录」）' }}
                </td>
              </tr>
              <tr v-if="!rows.length && errorMessage && !editingNewRow">
                <td colspan="6" class="empty-cell error-cell">
                  列表加载失败，请点击「刷新」重试
                </td>
              </tr>
              <!-- W3-B 命中空态：窗口有数据但本地过滤收窄为零（与「暂无登记策略」语义分开） -->
              <tr v-if="rows.length && !displayRows.length && !editingNewRow" class="hit-empty-row">
                <td colspan="6" class="empty-cell">
                  当前窗口无命中（本地过滤收窄）·
                  <button type="button" class="row-action" @click="clearLocalFilters">清除本地过滤</button>
                </td>
              </tr>
            </tbody>
            <!-- W3-B 目录分组：组头（rule 顶线 + mono 路径 + 计数，可折叠）+ 组体
                 （v-show 保 DOM；id 与 aria-controls 同函数产出，钮不指空） -->
            <template v-for="group in folderGroups" :key="group.key">
              <tbody class="folder-head-body">
                <tr class="folder-head">
                  <td colspan="6">
                    <button class="folder-toggle" type="button"
                            :aria-expanded="collapsedFolders[group.key] ? 'false' : 'true'"
                            :aria-controls="folderBodyId(group.key)"
                            @click="toggleFolderGroup(group.key)">
                      <span class="folder-caret">{{ collapsedFolders[group.key] ? '▸' : '▾' }}</span>
                      <span class="folder-path mono" :title="group.label">{{ group.label }}</span>
                      <span class="folder-count">{{ group.rows.length }}</span>
                    </button>
                  </td>
                </tr>
              </tbody>
              <tbody v-show="!collapsedFolders[group.key]" :id="folderBodyId(group.key)">
                <template v-for="row in group.rows" :key="row.id">
                  <tr class="data-row"
                      :class="{ 'is-selected': isRowSelected(row.id) }" @click="handleRowClick(row)">
                    <td class="row-select-cell" @click.stop>
                      <input class="row-checkbox" type="checkbox"
                        :checked="isRowSelected(row.id)"
                        :disabled="isMirrorRow(row) || !!deletingId"
                        :title="isMirrorRow(row) ? '聚宽镜像行不支持批量操作' : '选择策略'"
                        @change="toggleRowSelection(row, $event.target.checked)">
                    </td>
                    <td class="cell-name mono" :title="isMirrorRow(row) ? row.name : null">
                      <template v-if="isMirrorRow(row)">
                        聚宽镜像（模拟实盘）<span class="mirror-badge">模拟实盘镜像</span>
                      </template>
                      <!-- W3-B 命中分段高亮：span 分段渲染（禁 v-html） -->
                      <template v-else>
                        <span v-for="(seg, si) in nameSegments(row.name)" :key="si"
                              :class="{ hit: seg.hit }">{{ seg.text }}</span>
                      </template>
                    </td>
                    <td class="cell-attr">
                      <span class="source-badge" :class="row.source">{{ sourceLabel(row.source) }}</span>
                      <span class="engine-badge" :class="row.engine">{{ engineLabel(row.engine) }}</span>
                    </td>
                    <td>
                      <span class="class-badge" :class="row.classification"
                            :title="classificationReasons(row)">{{ classLabel(row.classification) }}</span>
                      <!-- W3-B reasons 内联展开钮（tooltip 仅辅助，非唯一呈现） -->
                      <button v-if="rowHasReasons(row)" class="reasons-toggle" type="button"
                              :aria-expanded="expandedReasons[row.id] ? 'true' : 'false'"
                              :aria-controls="reasonsBodyId(row.id)"
                              title="展开/收起原因"
                              @click.stop="toggleReasons(row.id)">原因 {{ row.reasons.length }}</button>
                    </td>
                    <td class="cell-date">{{ formatMetaDate(row.updated_at || row.created_at) }}</td>
                    <td class="row-actions" @click.stop>
                      <template v-if="isMirrorRow(row)">
                        <button class="row-action danger" type="button" :disabled="!!deletingId"
                                title="删除镜像文件并解除登记" @click.stop="handleDelete(row)">
                          {{ deletingId === row.id ? '删除中...' : '删除' }}
                        </button>
                      </template>
                      <template v-else>
                        <button class="row-action" type="button" @click.stop="goView(row)">查看</button>
                        <button v-if="row.classification === 'runnable'" class="row-action" type="button"
                                :disabled="!!runningId || !!deletingId"
                                @click.stop="handleRunSingle(row)">{{ runningId === row.id ? '启动中...' : '回测' }}</button>
                        <button v-if="row.classification === 'runnable'" class="row-action" type="button"
                                @click.stop="openPaperModal(row)">模拟盘</button>
                        <button class="row-action danger" type="button"
                                :disabled="!!deletingId || isBuiltinRow(row)"
                                :title="isBuiltinRow(row) ? '内置示例策略不支持删除' : deleteHint(row)"
                                @click.stop="handleDelete(row)">{{ deletingId === row.id ? '删除中...' : '删除' }}</button>
                      </template>
                    </td>
                  </tr>
                  <!-- W3-B reasons 内联展开体：全宽承载（可运行性列太窄），v-show 保 DOM -->
                  <tr v-if="rowHasReasons(row)" v-show="expandedReasons[row.id]"
                      :id="reasonsBodyId(row.id)" class="reasons-row">
                    <td colspan="6">
                      <ul class="reasons-list">
                        <li v-for="(reason, ri) in row.reasons" :key="ri">{{ reason }}</li>
                      </ul>
                    </td>
                  </tr>
                </template>
              </tbody>
            </template>
          </table>
        </div>

        <div class="pager">
          <button class="btn" :disabled="currentPage <= 1 || loading" @click="gotoPage(currentPage - 1)">‹ 上一页</button>
          <div class="pager-meta">
            第 {{ currentPage }} / {{ totalPages }} 期
            <span class="pager-split">·</span>
            共 {{ total }} 条
          </div>
          <button class="btn" :disabled="currentPage >= totalPages || loading" @click="gotoPage(currentPage + 1)">下一页 ›</button>
        </div>
      </div>
    </div>

    <transition name="toast">
      <div v-if="showToast" class="toast" :class="toastType">
        <span>{{ toastMessage }}</span>
      </div>
    </transition>

    <!-- 删除/解除登记确认 -->
    <div v-if="showDeleteModal" class="dialog-overlay" @click.self="closeDeleteModal">
      <div class="dialog danger">
        <div class="dialog-header">
          <h3>{{ pendingScannedOnly ? '解除登记确认' : '删除确认' }}</h3>
          <button class="dialog-close" type="button" @click="closeDeleteModal">×</button>
        </div>
        <div class="dialog-body">
          <p v-if="pendingDeleteRows.length === 1 && pendingDeleteRows[0].source === 'scanned'">
            确认解除登记 <span class="mono">「{{ pendingDeleteRows[0].name }}」</span>？
            仅解除登记（语料源文件不动，force 重新扫描会再收录）。
          </p>
          <p v-else-if="pendingDeleteRows.length === 1">
            确认删除策略 <span class="mono">「{{ pendingDeleteRows[0].name }}」</span>？
            {{ pendingDeleteRows[0].ref_type === 'workspace_file' ? '工作台源码文件将一并删除，' : '' }}删除后无法恢复。
          </p>
          <p v-else>
            确认删除已选中的 {{ pendingDeleteRows.length }} 个策略？
            工作台来源将一并删除源码文件；扫描来源仅解除登记（force 重新扫描会再收录）。
          </p>
          <p v-if="pendingSkipCount > 0" class="dialog-tip">
            已跳过内置示例 {{ pendingSkipCount }} 个（不支持删除）。
          </p>
          <!-- 历史运行级联清理（P2 裁决①落点）：统一端点 DELETE /api/strategies/<uuid>
               只摘登记表 + 工作台文件/meta，从不碰历史 legacy 回测任务；
               这里给显式 opt-in（默认不勾），勾上才复用 legacy 级联同一套清理逻辑。 -->
          <label v-if="pendingPurgeable" class="dialog-purge">
            <input v-model="purgeRuns" type="checkbox" class="row-checkbox" :disabled="!!deletingId" />
            <span>同时清理历史运行产物（该策略名下的回测任务与产物，逐条删除，不可恢复）</span>
          </label>
          <p v-if="pendingPurgeable && purgeRuns" class="dialog-tip">
            先清历史再删登记：某条清理失败则该行整体跳过，不会只删一半。
          </p>
          <p v-if="pendingDeleteRows.length > 1" class="delete-list mono">
            {{ pendingDeleteRows.map((row) => row.name || row.id).join('、') }}
          </p>
        </div>
        <div class="dialog-footer">
          <button class="btn btn-secondary" type="button" @click="closeDeleteModal">取消</button>
          <button class="btn btn-danger" type="button" :disabled="!!deletingId" @click="confirmDelete">
            {{ deletingId ? '删除中...' : (pendingScannedOnly ? '确认解除登记' : '确认删除') }}
          </button>
        </div>
      </div>
    </div>

    <!-- 导入策略 -->
    <div v-if="showImportModal" class="dialog-overlay" @click.self="closeImportDialog">
      <div class="dialog">
        <div class="dialog-header">
          <h3>导入策略</h3>
          <button class="dialog-close" type="button" @click="closeImportDialog">×</button>
        </div>
        <div class="dialog-body">
          <div v-if="importError" class="inline-error">{{ importError }}</div>
          <template v-if="!importResult">
            <label class="dialog-label">服务器上的策略文件路径（.py，≤ 5MB）</label>
            <input
              v-model.trim="importPath"
              class="text-input"
              type="text"
              placeholder="/path/to/strategy.py"
              @keyup.enter="confirmImport"
            >
            <div class="dialog-tip">导入后源码保存到工作台并登记（来源=导入），同时完成静态分类。</div>
          </template>
          <template v-else>
            <p>导入成功：<span class="mono">{{ importResult.name }}</span></p>
            <p class="import-result-line">
              分类：
              <span class="class-badge" :class="importResult.classification">{{ classLabel(importResult.classification) }}</span>
            </p>
            <p v-if="importResult.reasons.length" class="import-reasons">
              原因：{{ importResult.reasons.join('；') }}
            </p>
          </template>
        </div>
        <div class="dialog-footer">
          <button class="btn btn-secondary" type="button" @click="closeImportDialog">
            {{ importResult ? '关闭' : '取消' }}
          </button>
          <button v-if="!importResult" class="btn btn-primary" type="button" :disabled="importing" @click="confirmImport">
            {{ importing ? '导入中...' : '导入' }}
          </button>
        </div>
      </div>
    </div>

    <!-- 扫描收录 -->
    <div v-if="showScanModal" class="dialog-overlay" @click.self="closeScanDialog">
      <div class="dialog">
        <div class="dialog-header">
          <h3>扫描收录</h3>
          <button class="dialog-close" type="button" @click="closeScanDialog">×</button>
        </div>
        <div class="dialog-body">
          <div v-if="scanError" class="inline-error">{{ scanError }}</div>
          <label class="dialog-label">策略语料目录（递归扫描 .py / .txt）</label>
          <input
            v-model.trim="scanForm.source_dir"
            class="text-input"
            type="text"
            placeholder="E:/BaiduNetdiskDownload"
          >
          <label class="dialog-check">
            <input v-model="scanForm.force" type="checkbox">
            force（重新收录已解除登记的扫描策略）
          </label>
          <div class="dialog-tip">
            扫描结果按统一策略表登记（来源=扫描）并自动分类；
            已解除登记的策略需勾选 force 才会再次收录。
          </div>
        </div>
        <div class="dialog-footer">
          <button class="btn btn-secondary" type="button" :disabled="scanning" @click="closeScanDialog">取消</button>
          <button class="btn btn-primary" type="button" :disabled="scanning" @click="confirmScan">
            {{ scanning ? '扫描中...' : '开始扫描' }}
          </button>
        </div>
      </div>
    </div>

    <!-- 批量回测（勾选子集） -->
    <div v-if="showBatchStartModal" class="dialog-overlay" @click.self="closeBatchStartDialog">
      <div class="dialog">
        <div class="dialog-header">
          <h3>批量回测（已选 {{ selectedIds.length }} 个策略）</h3>
          <button class="dialog-close" type="button" @click="closeBatchStartDialog">×</button>
        </div>
        <div class="dialog-body">
          <div v-if="batchStartError" class="inline-error">{{ batchStartError }}</div>
          <label class="dialog-label">起始日期（留空 = 后端默认）</label>
          <input v-model="batchStartForm.start_date" class="text-input" type="date">
          <label class="dialog-label">结束日期（留空 = 后端默认）</label>
          <input v-model="batchStartForm.end_date" class="text-input" type="date">
          <label class="dialog-label">初始资金（元）</label>
          <input v-model="batchStartForm.cash" class="text-input" type="number" min="1000" step="1000">
          <div class="dialog-tip">启动后跳转「批量回测」页查看执行进度。</div>
        </div>
        <div class="dialog-footer">
          <button class="btn btn-secondary" type="button" :disabled="batchStarting" @click="closeBatchStartDialog">取消</button>
          <button class="btn btn-primary" type="button" :disabled="batchStarting" @click="confirmBatchStart">
            {{ batchStarting ? '启动中...' : '启动批量回测' }}
          </button>
        </div>
      </div>
    </div>

    <!-- 加入模拟实盘（登记表行） -->
    <AddPaperModal
      v-if="paperStrategy"
      :show="!!paperStrategy"
      :strategy="paperStrategy"
      @close="paperStrategy = null"
      @created="handlePaperCreated"
    />
  </div>
</template>

<script>
import {
  listStrategies, createStrategy, importStrategy, scanStrategies,
  deleteStrategy, startBatch
} from '@/api/strategies';
import { runStrategy } from '@/api/batch';
import { purgeStrategyRuns } from '@/utils/strategyDeletion';
import AddPaperModal from '@/components/AddPaperModal.vue';

// paper 物化的聚宽镜像文件名：jq_<32位hex>（折叠显示，仅可删除）
const MIRROR_NAME_RE = /^jq_[0-9a-f]{32}$/;
const PAGE_SIZE = 20;
// W3-B facet 词表：与 filter-bar 既有 select 选项同源（实测值 jq/runnable/created 均在集内），
// 仅作本地过滤 chip 呈现，不进 fetch 参数
const FACET_VALUES = {
  engine: ['jq', 'rqalpha'],
  source: ['created', 'imported', 'scanned'],
  classification: ['runnable', 'needs_review', 'unsupported', 'not_strategy']
};
// 内置示例策略（runner._BUILTIN_STRATEGIES 会 seed 成工作台文件进登记表）
const BUILTIN_STRATEGY_IDS = new Set(['demo', 'golden_cross_demo']);

const CREATE_TEMPLATE_CODE = `from rqalpha.api import *


def init(context):
    # 只订阅一只股票（示例：平安银行）
    context.s1 = "000001.XSHE"


def before_trading(context):
    # 每天开盘前会调用一次
    pass


def handle_bar(context, bar_dict):
    pos = get_position(context.s1)
    # 每个 bar（取决于你设置的频率）都会调用
    # 最简单逻辑：如果没有持仓，就买 100 股
    if pos.quantity == 0:
        order_target_percent(context.s1, 1.0)


def after_trading(context):
    # 每天收盘后会调用一次
    pass
`;

export default {
  name: 'StrategiesIndex',
  components: { AddPaperModal },
  data() {
    return {
      loading: false,
      errorMessage: '',
      // 列表请求令牌：防抖/翻页/筛选并发时丢弃过期响应（I-1）
      listReqId: 0,
      keyword: '',
      filters: { source: '', classification: '', folder: '' },
      folders: [], // 服务端 folders facet（全语料目录分组，供目录下拉计数）
      // 深链灌入的 q 已随同一次 fetchList 带上，抑制 keyword 防抖补发重复请求
      routeHydrating: false,
      rows: [],
      total: 0,
      currentPage: 1,
      pageSize: PAGE_SIZE,
      // 勾选支持跨页保留：selectedMeta 存行快照（批量回测需校验全部 runnable）
      selectedIds: [],
      selectedMeta: {},
      deletingId: '',
      runningId: '',
      editingNewRow: false,
      newStrategyName: '',
      showDeleteModal: false,
      pendingDeleteRows: [],
      // 批量删除时跳过的内置示例数（确认框提示用，M-3）
      pendingSkipCount: 0,
      // 确认框「同时清理历史运行产物」勾选态（默认关：破坏性范围扩张必须每次显式表态）
      purgeRuns: false,
      showImportModal: false,
      importPath: '',
      importing: false,
      importError: '',
      importResult: null,
      showScanModal: false,
      scanning: false,
      scanError: '',
      scanForm: { source_dir: 'E:/BaiduNetdiskDownload', force: false },
      showBatchStartModal: false,
      batchStarting: false,
      batchStartError: '',
      batchStartForm: { start_date: '', end_date: '', cash: 1000000 },
      paperStrategy: null,
      showToast: false,
      toastType: 'success',
      toastMessage: '',
      toastTimer: null,
      keywordTimer: null,
      // ---- W3-B 本地增强层（纯 UI 状态；一律不进 listStrategies 参数） ----
      // 维度 facet 过滤：'' = 未选（全部）
      chipFilters: { engine: '', source: '', classification: '' },
      // 目录分组折叠态：key = folder 路径（null/空归「(根目录)」）
      collapsedFolders: {},
      // reasons 内联展开态：key = 行 id
      expandedReasons: {}
    };
  },
  computed: {
    // 根目录行的 folder 本就是空串，而后端 folder 沿用 `if folder:` 真值语义
    // （空串＝不过滤）——给它一个选项只会渲染出点了没反应的「(根目录)」，故不出现在下拉。
    folderOptions() {
      return (this.folders || []).filter((item) => !!item.folder);
    },
    // 只有每行都能解析出 legacy 侧 strategy_id（登记表 ref_id，统一运行链按它落 job）
    // 时才提供历史清理选项——解析不出就不提供，不给「勾了但没清」的假承诺。
    pendingPurgeable() {
      return this.pendingDeleteRows.length > 0
        && this.pendingDeleteRows.every((row) => String((row || {}).ref_id || '').trim() !== '');
    },
    totalPages() {
      return Math.max(1, Math.ceil(this.total / this.pageSize));
    },
    pageSelectableRows() {
      return this.rows.filter((row) => !this.isMirrorRow(row));
    },
    isAllPageSelected() {
      if (!this.pageSelectableRows.length) {
        return false;
      }
      const selectedSet = new Set(this.selectedIds);
      return this.pageSelectableRows.every((row) => selectedSet.has(row.id));
    },
    isPageSelectionIndeterminate() {
      if (!this.pageSelectableRows.length) {
        return false;
      }
      const selectedSet = new Set(this.selectedIds);
      const selectedCount = this.pageSelectableRows.filter((row) => selectedSet.has(row.id)).length;
      return selectedCount > 0 && selectedCount < this.pageSelectableRows.length;
    },
    allSelectedRunnable() {
      if (!this.selectedIds.length) {
        return false;
      }
      return this.selectedIds.every((id) => {
        const meta = this.selectedMeta[id] || {};
        return meta.classification === 'runnable';
      });
    },
    batchStartDisabledReason() {
      if (!this.selectedIds.length) {
        return '请先勾选要回测的策略';
      }
      if (!this.allSelectedRunnable) {
        return '批量回测要求所选策略全部为「可运行」';
      }
      return '';
    },
    pendingScannedOnly() {
      return this.pendingDeleteRows.length > 0
        && this.pendingDeleteRows.every((row) => row.source === 'scanned');
    },
    // ---- W3-B 本地增强层（纯 UI：facet 过滤 / 目录分组；不触 fetch 链） ----
    // 本地过滤是否激活（facet chip 或检索词）——决定 filter-note「命中」前缀与清除钮
    localFilterActive() {
      return !!(this.chipFilters.engine
        || this.chipFilters.source
        || this.chipFilters.classification
        || String(this.keyword || '').trim());
    },
    // 本地过滤后的当前窗口行（facet chip + 检索词），纯前端，不重发请求
    displayRows() {
      return this.rows.filter((row) => this.rowMatchesLocal(row));
    },
    engineFacets() {
      return this.buildFacets('engine');
    },
    sourceFacets() {
      return this.buildFacets('source');
    },
    classificationFacets() {
      return this.buildFacets('classification');
    },
    // 目录分组：displayRows 按 folder 分组（null/空 → 「(根目录)」），根目录置顶、余按路径字典序
    folderGroups() {
      const root = '(根目录)';
      const groups = new Map();
      this.displayRows.forEach((row) => {
        const key = this.folderKey(row);
        if (!groups.has(key)) {
          groups.set(key, []);
        }
        groups.get(key).push(row);
      });
      return Array.from(groups.entries())
        .map(([key, rows]) => ({ key, label: key, rows }))
        .sort((a, b) => {
          if (a.key === root) {
            return -1;
          }
          if (b.key === root) {
            return 1;
          }
          return a.label.localeCompare(b.label);
        });
    }
  },
  watch: {
    // 同一路由只换 query（地址栏改深链 / 书签跳转）不会重新挂载组件——URL 是深链的
    // 唯一真相，重灌一次筛选并回第 1 页重查；否则页头计数深链点了没反应。
    '$route.query'() {
      if (!this.$route) {
        return;
      }
      this.reloadFromRoute();
    },
    keyword() {
      if (this.routeHydrating) {
        return;
      }
      if (this.keywordTimer) {
        clearTimeout(this.keywordTimer);
      }
      this.keywordTimer = setTimeout(() => {
        this.handleFilterChange();
      }, 350);
    }
  },
  methods: {
    // ---- 深链承接（/batch 页头计数与清册链接跳来的 ?classification=/?folder=/?q=） ----
    // URL 是深链的唯一真相：query 里没有的维度复位为「全部」，白名单外的脏值同样忽略
    // （宁可不筛选，也不能把乱码塞进服务端参数）。
    async reloadFromRoute() {
      const allowed = {
        source: ['created', 'imported', 'scanned'],
        classification: ['runnable', 'needs_review', 'unsupported', 'not_strategy']
      };
      // 无 router 的挂载（单测）也要能跑：$route 缺席时按无深链处理
      const query = (this.$route && this.$route.query) || {};
      const next = { source: '', classification: '', folder: '' };
      Object.keys(allowed).forEach((key) => {
        const val = String(query[key] || '');
        if (allowed[key].includes(val)) {
          next[key] = val;
        }
      });
      const folder = String(query.folder || '');
      if (folder) {
        next.folder = folder;
      }
      this.routeHydrating = true;
      this.filters = next;
      this.keyword = String(query.q || '');
      this.currentPage = 1;
      try {
        await this.fetchList();
      } finally {
        this.routeHydrating = false;
      }
    },
    // ---- 列表加载（服务端筛选 + 分页） ----
    // 请求令牌 listReqId：防抖/翻页/筛选并发时，过期响应直接丢弃——
    // 不落 rows、不复位 loading（M-2 的页码回退递归闪烁随令牌一并消除）。
    // 错误一律置 errorMessage（保留旧 rows 降级展示），空态与错误态分开。
    async fetchList(retry = false) {
      const reqId = ++this.listReqId;
      this.loading = true;
      this.errorMessage = '';
      try {
        const params = {
          limit: this.pageSize,
          offset: (Math.max(1, this.currentPage) - 1) * this.pageSize
        };
        if (this.filters.source) {
          params.source = this.filters.source;
        }
        if (this.filters.classification) {
          params.classification = this.filters.classification;
        }
        if (this.filters.folder) {
          params.folder = this.filters.folder;
        }
        if (this.keyword) {
          params.q = this.keyword;
        }
        const res = await listStrategies(params);
        if (reqId !== this.listReqId) {
          return;
        }
        this.rows = res.items || [];
        this.total = res.total || 0;
        if (Array.isArray(res.folders)) {
          this.folders = res.folders;
        }
        const totalPages = Math.max(1, Math.ceil(this.total / this.pageSize));
        if (!retry && this.currentPage > totalPages) {
          // 删除/筛选后页码越界：收回最后一页重取一次（retry=true 防二次递归）
          this.currentPage = totalPages;
          return this.fetchList(true);
        }
      } catch (error) {
        if (reqId !== this.listReqId) {
          return;
        }
        this.errorMessage = this.getErrorMessage(error, '获取策略列表失败');
      } finally {
        if (reqId === this.listReqId) {
          this.loading = false;
        }
      }
    },
    gotoPage(page) {
      const target = Math.min(Math.max(1, page), this.totalPages);
      if (target === this.currentPage) {
        return;
      }
      this.currentPage = target;
      this.fetchList();
    },
    handleFilterChange() {
      // Enter 触发时取消待执行的防抖请求，避免重复请求（M-1）
      if (this.keywordTimer) {
        clearTimeout(this.keywordTimer);
        this.keywordTimer = null;
      }
      this.currentPage = 1;
      this.fetchList();
    },
    // ---- 展示辅助 ----
    showMessage(message, type = 'success') {
      this.toastType = type;
      this.toastMessage = message;
      this.showToast = true;
      if (this.toastTimer) {
        clearTimeout(this.toastTimer);
      }
      this.toastTimer = setTimeout(() => {
        this.showToast = false;
      }, 2600);
    },
    getErrorMessage(error, fallback) {
      const data = error && error.response && error.response.data;
      if (data) {
        if (typeof data === 'string') {
          return data;
        }
        if (typeof data.error === 'string' && data.error) {
          return data.error;
        }
        if (data.message) {
          return data.message;
        }
      }
      return (error && error.message) || fallback;
    },
    formatMetaDate(value) {
      if (!value) {
        return '-';
      }
      const date = new Date(value);
      if (Number.isNaN(date.getTime())) {
        return String(value);
      }
      return date.toLocaleString('zh-CN');
    },
    isMirrorRow(row) {
      return MIRROR_NAME_RE.test(String((row || {}).name || ''));
    },
    isBuiltinRow(row) {
      return BUILTIN_STRATEGY_IDS.has(String((row || {}).ref_id || ''));
    },
    sourceLabel(source) {
      return { created: '新建', imported: '导入', scanned: '扫描' }[source] || source || '—';
    },
    engineLabel(engine) {
      return { rqalpha: 'rqalpha', jq: '聚宽' }[engine] || engine || '—';
    },
    classLabel(classification) {
      return {
        runnable: '可运行',
        needs_review: '待复核',
        unsupported: '不支持',
        not_strategy: '非策略'
      }[classification] || classification || '—';
    },
    classificationReasons(row) {
      const cls = (row || {}).classification;
      if (cls !== 'unsupported' && cls !== 'needs_review') {
        return '';
      }
      const reasons = (row || {}).reasons;
      return Array.isArray(reasons) && reasons.length ? reasons.join('；') : '';
    },
    deleteHint(row) {
      if ((row || {}).source === 'scanned') {
        return '仅解除登记（force 重新扫描会再收录）';
      }
      return '删除策略（工作台文件一并删除）';
    },
    // ---- 查看 / 行点击 ----
    // 统一跳转：所有非镜像行 → 编辑器（路由参数 = 登记表 uuid，即行数据 id
    // 字段；不再按 ref_type 分叉到 batch-strategy-detail）。镜像行维持不跳。
    goView(row) {
      if (this.isMirrorRow(row)) {
        return;
      }
      this.$router.push({ name: 'strategy-edit', params: { id: String((row || {}).id || '') } });
    },
    handleRowClick(row) {
      // 镜像行（聚宽模拟实盘快照）无源码可编：HEAD 在此静默 return——用户点了一下
      // 什么都没发生、也不知道为什么。改为走既有 toast 说明原因（编辑入口只在非镜像行）。
      if (this.isMirrorRow(row)) {
        this.showMessage('聚宽镜像行是模拟实盘快照，无源码可编辑（如需移除该登记请用行内「删除」）', 'error');
        return;
      }
      this.goView(row);
    },
    // ---- 勾选（跨页保留） ----
    isRowSelected(id) {
      const target = String(id || '').trim();
      return !!target && this.selectedIds.includes(target);
    },
    toggleRowSelection(row, checked) {
      const target = String((row || {}).id || '').trim();
      if (!target) {
        return;
      }
      if (checked) {
        if (!this.selectedIds.includes(target)) {
          this.selectedIds = [...this.selectedIds, target];
        }
        this.selectedMeta = { ...this.selectedMeta, [target]: { ...row } };
        return;
      }
      this.selectedIds = this.selectedIds.filter((id) => id !== target);
      const meta = { ...this.selectedMeta };
      delete meta[target];
      this.selectedMeta = meta;
    },
    toggleSelectAllOnPage(event) {
      const checked = Boolean(event && event.target && event.target.checked);
      const pageRows = this.pageSelectableRows;
      if (!pageRows.length) {
        return;
      }
      if (checked) {
        const nextIds = new Set(this.selectedIds);
        const nextMeta = { ...this.selectedMeta };
        pageRows.forEach((row) => {
          nextIds.add(row.id);
          nextMeta[row.id] = { ...row };
        });
        this.selectedIds = Array.from(nextIds);
        this.selectedMeta = nextMeta;
        return;
      }
      const pageSet = new Set(pageRows.map((row) => row.id));
      this.selectedIds = this.selectedIds.filter((id) => !pageSet.has(id));
      const nextMeta = { ...this.selectedMeta };
      pageSet.forEach((id) => delete nextMeta[id]);
      this.selectedMeta = nextMeta;
    },
    clearSelection() {
      this.selectedIds = [];
      this.selectedMeta = {};
    },
    // ---- 新建策略（保留模板生成，改走统一登记表 API） ----
    handleCreateStrategy() {
      this.editingNewRow = true;
      this.newStrategyName = `strategy_${Date.now()}`;
      this.$nextTick(() => {
        const input = this.$refs.newStrategyInput;
        if (input) {
          input.select();
        }
      });
    },
    cancelNewStrategy() {
      this.editingNewRow = false;
      this.newStrategyName = '';
    },
    async confirmNewStrategy() {
      const name = String(this.newStrategyName || '').trim();
      if (!name) {
        this.cancelNewStrategy();
        return;
      }
      if (/\s/.test(name)) {
        this.showMessage('策略名称不能包含空白字符', 'error');
        return;
      }
      if (!/^[A-Za-z0-9_\-\u4E00-\u9FFF]+$/.test(name)) {
        this.showMessage('策略名称仅支持中文、字母、数字、下划线和中横线', 'error');
        return;
      }

      this.editingNewRow = false;
      try {
        await createStrategy({ name, code: CREATE_TEMPLATE_CODE });
        this.showMessage(`策略「${name}」创建成功`);
        await this.fetchList();
      } catch (error) {
        this.showMessage(this.getErrorMessage(error, '创建策略失败'), 'error');
      }
    },
    handleNewStrategyKeydown(event) {
      if (event.key === 'Enter') {
        this.confirmNewStrategy();
      } else if (event.key === 'Escape') {
        this.cancelNewStrategy();
      }
    },
    // ---- 导入 ----
    openImportDialog() {
      this.importPath = '';
      this.importError = '';
      this.importResult = null;
      this.showImportModal = true;
    },
    closeImportDialog() {
      if (this.importing) {
        return;
      }
      const hadResult = !!this.importResult;
      this.showImportModal = false;
      this.importResult = null;
      if (hadResult) {
        this.fetchList();
      }
    },
    async confirmImport() {
      const path = String(this.importPath || '').trim();
      if (!path) {
        this.importError = '请输入策略文件路径';
        return;
      }
      this.importing = true;
      this.importError = '';
      try {
        const res = await importStrategy({ path });
        const strategy = res.strategy || {};
        this.importResult = {
          name: strategy.name || path,
          classification: res.classification || strategy.classification || '',
          reasons: Array.isArray(res.reasons) ? res.reasons : []
        };
        this.showMessage(`策略「${this.importResult.name}」导入成功`);
      } catch (error) {
        this.importError = this.getErrorMessage(error, '导入失败');
      } finally {
        this.importing = false;
      }
    },
    // ---- 扫描收录 ----
    openScanDialog() {
      this.scanError = '';
      this.showScanModal = true;
    },
    closeScanDialog() {
      if (this.scanning) {
        return;
      }
      this.showScanModal = false;
    },
    async confirmScan() {
      this.scanning = true;
      this.scanError = '';
      try {
        const res = await scanStrategies({
          source_dir: this.scanForm.source_dir,
          force: !!this.scanForm.force
        });
        const stats = res.stats || {};
        this.showMessage(
          `扫描完成：共 ${stats.total || 0} 个文件，新收录 ${stats.new || 0}，`
          + `可运行 ${stats.runnable || 0}，待复核 ${stats.needs_review || 0}，`
          + `不支持 ${stats.unsupported || 0}，出错 ${stats.errors || 0}`
        );
        this.showScanModal = false;
        await this.fetchList();
      } catch (error) {
        this.scanError = this.getErrorMessage(error, '扫描失败');
      } finally {
        this.scanning = false;
      }
    },
    // ---- 单策略回测 ----
    async handleRunSingle(row) {
      this.runningId = row.id;
      try {
        if (row.source === 'scanned') {
          // 扫描来源走既有 batch 单策略端点（batch_strategies id）
          await runStrategy(row.ref_id);
          this.showMessage(`「${row.name}」已触发回测，可在「批量回测」页查看进度`);
        } else {
          await startBatch({ strategy_ids: [row.id] });
          this.$router.push('/batch');
        }
      } catch (error) {
        this.showMessage(this.getErrorMessage(error, '触发回测失败'), 'error');
      } finally {
        this.runningId = '';
      }
    },
    // ---- 批量回测（勾选子集） ----
    openBatchStartDialog() {
      if (!this.selectedIds.length) {
        this.showMessage('请先勾选要回测的策略', 'error');
        return;
      }
      if (!this.allSelectedRunnable) {
        this.showMessage('批量回测要求所选策略全部为「可运行」', 'error');
        return;
      }
      this.batchStartError = '';
      this.showBatchStartModal = true;
    },
    closeBatchStartDialog() {
      if (this.batchStarting) {
        return;
      }
      this.showBatchStartModal = false;
    },
    async confirmBatchStart() {
      this.batchStarting = true;
      this.batchStartError = '';
      const payload = { strategy_ids: [...this.selectedIds] };
      if (this.batchStartForm.start_date) {
        payload.start_date = this.batchStartForm.start_date;
      }
      if (this.batchStartForm.end_date) {
        payload.end_date = this.batchStartForm.end_date;
      }
      const cash = Number(this.batchStartForm.cash);
      if (Number.isFinite(cash) && cash > 0) {
        payload.cash = cash;
      }
      try {
        await startBatch(payload);
        this.showBatchStartModal = false;
        this.clearSelection();
        this.$router.push('/batch');
      } catch (error) {
        // 409（已有批量在执行/策略不可运行）与 400 都在弹窗内展示
        this.batchStartError = this.getErrorMessage(error, '启动批量回测失败');
      } finally {
        this.batchStarting = false;
      }
    },
    // ---- 加入模拟实盘 ----
    openPaperModal(row) {
      this.paperStrategy = { ...row };
    },
    handlePaperCreated(account) {
      this.paperStrategy = null;
      const name = (account && account.name) || '';
      this.showMessage(name ? `模拟实盘账户「${name}」创建成功` : '模拟实盘账户创建成功');
      // paper 物化会生成 jq_<hex> 镜像行并登记——刷新让镜像即时可见（M-8）
      this.fetchList();
    },
    // ---- 删除 / 解除登记 ----
    handleDelete(row) {
      // 上次批量删除早退（全选皆为内置示例）可能残留 skip 计数，单删前复位（T7-P0）
      this.pendingSkipCount = 0;
      if (this.isBuiltinRow(row)) {
        this.showMessage('内置示例策略不支持删除', 'error');
        return;
      }
      this.pendingDeleteRows = [row];
      this.purgeRuns = false;
      this.showDeleteModal = true;
    },
    handleBatchDelete() {
      if (!this.selectedIds.length) {
        this.showMessage('请先勾选要删除的策略', 'error');
        return;
      }
      const allSelected = this.selectedIds
        .map((id) => this.selectedMeta[id] || { id, name: id });
      const rows = allSelected.filter((row) => !this.isBuiltinRow(row));
      this.pendingSkipCount = allSelected.length - rows.length;
      if (!rows.length) {
        this.showMessage('未找到可删除的已选策略', 'error');
        return;
      }
      this.pendingDeleteRows = rows;
      this.purgeRuns = false;
      this.showDeleteModal = true;
    },
    closeDeleteModal() {
      if (this.deletingId) {
        return;
      }
      this.showDeleteModal = false;
      this.pendingDeleteRows = [];
      this.pendingSkipCount = 0;
      this.purgeRuns = false;
    },
    async confirmDelete() {
      const targets = this.pendingDeleteRows.filter((row) => row && row.id);
      if (!targets.length) {
        return;
      }

      const purge = this.purgeRuns;
      this.deletingId = targets.length > 1 ? '__batch__' : targets[0].id;
      let deletedCount = 0;
      let unregisteredCount = 0;
      let purgedJobs = 0;
      const failures = [];
      try {
        for (let i = 0; i < targets.length; i += 1) {
          const row = targets[i];
          try {
            // 勾选态：先清历史运行再删登记行。清理失败即整行跳过（不进删除），
            // 否则留下「策略没了、历史还在」的半态，比不删更难解释。
            if (purge) {
              const purgeResult = await purgeStrategyRuns(row.ref_id);
              purgedJobs += purgeResult.deletedJobs;
            }
            await deleteStrategy(row.id);
            if (row.source === 'scanned') {
              unregisteredCount += 1;
            } else {
              deletedCount += 1;
            }
            this.selectedIds = this.selectedIds.filter((id) => id !== row.id);
            const meta = { ...this.selectedMeta };
            delete meta[row.id];
            this.selectedMeta = meta;
          } catch (error) {
            failures.push({
              id: row.id,
              message: (purge ? '历史运行清理/删除中断：' : '') + this.getErrorMessage(error, '策略删除失败')
            });
          }
        }

        if (!failures.length) {
          const parts = [];
          if (purge) {
            parts.push(purgedJobs ? `清理历史运行 ${purgedJobs} 个` : '历史运行无可清理');
          }
          if (deletedCount) {
            parts.push(`删除 ${deletedCount} 条`);
          }
          if (unregisteredCount) {
            parts.push(`解除登记 ${unregisteredCount} 条（force 重新扫描会再收录）`);
          }
          if (this.pendingSkipCount > 0) {
            parts.push(`跳过内置示例 ${this.pendingSkipCount} 个`);
          }
          this.showMessage(`操作成功：${parts.join('，')}`);
        } else if (deletedCount + unregisteredCount > 0) {
          this.showMessage(
            `已成功 ${deletedCount + unregisteredCount} 条，`
            + `失败 ${failures.length} 条：${failures[0].message}${failures.length > 1 ? ' 等' : ''}`,
            'error'
          );
        } else {
          this.showMessage(failures[0].message || '策略删除失败', 'error');
        }
      } catch (error) {
        this.showMessage(this.getErrorMessage(error, '策略删除失败'), 'error');
      } finally {
        this.showDeleteModal = false;
        this.pendingDeleteRows = [];
        this.pendingSkipCount = 0;
        this.purgeRuns = false;
        this.deletingId = '';
        await this.fetchList();
      }
    },
    // ---- W3-B 本地增强层（纯 UI 方法：过滤/分组/折叠/分段；不动既有方法体） ----
    // 本地命中谓词；excludeDim = facet 计数「剔除自身维度」口径
    rowMatchesLocal(row, excludeDim = '') {
      const chips = this.chipFilters;
      if (excludeDim !== 'engine' && chips.engine
        && String((row || {}).engine || '') !== chips.engine) {
        return false;
      }
      if (excludeDim !== 'source' && chips.source
        && String((row || {}).source || '') !== chips.source) {
        return false;
      }
      if (excludeDim !== 'classification' && chips.classification
        && String((row || {}).classification || '') !== chips.classification) {
        return false;
      }
      const kw = String(this.keyword || '').trim().toLowerCase();
      if (kw && !String((row || {}).name || '').toLowerCase().includes(kw)) {
        return false;
      }
      return true;
    },
    // facet 计数：当前窗口在「其他维度过滤」上下文中的出现数；词表与既有 select 同源
    buildFacets(dim) {
      const vocab = FACET_VALUES[dim] || [];
      const base = this.rows.filter((row) => this.rowMatchesLocal(row, dim));
      return vocab.map((value) => ({
        value,
        count: base.filter((row) => String(((row || {})[dim]) || '') === value).length,
        label: this.facetLabel(dim, value)
      }));
    },
    facetLabel(dim, value) {
      if (dim === 'engine') {
        return this.engineLabel(value);
      }
      if (dim === 'source') {
        return this.sourceLabel(value);
      }
      return this.classLabel(value);
    },
    toggleChip(dim, value) {
      if (!value) {
        return;
      }
      const next = this.chipFilters[dim] === value ? '' : value;
      this.chipFilters = { ...this.chipFilters, [dim]: next };
    },
    clearLocalFilters() {
      this.chipFilters = { engine: '', source: '', classification: '' };
      this.keyword = '';
    },
    // 目录分组键：folder null/空归「(根目录)」
    folderKey(row) {
      return String(((row || {}).folder) || '').trim() || '(根目录)';
    },
    // DOM id 安全壳：保留字母数字，其余折为下划线 + 长度哈希（防撞名）
    folderSlug(value) {
      const text = String(value || '');
      const safe = text.replace(/[^a-zA-Z0-9_-]+/g, '_');
      let hash = 0;
      for (let i = 0; i < text.length; i += 1) {
        hash = ((hash << 5) - hash + text.charCodeAt(i)) | 0;
      }
      return `${safe}_${Math.abs(hash).toString(36)}`;
    },
    // 组体 id 与钮的 aria-controls 同函数产出（钮不指空）
    folderBodyId(key) {
      return `folder-body-${this.folderSlug(key)}`;
    },
    toggleFolderGroup(key) {
      this.collapsedFolders = { ...this.collapsedFolders, [key]: !this.collapsedFolders[key] };
    },
    // 命中分段切分（模板渲染 span.hit，禁 v-html）——与 Packages.vue 同款语法
    nameSegments(name) {
      const text = String(name || '');
      const kw = String(this.keyword || '').trim().toLowerCase();
      if (!kw) {
        return [{ text, hit: false }];
      }
      const lower = text.toLowerCase();
      const segments = [];
      let cursor = 0;
      while (cursor <= text.length) {
        const idx = lower.indexOf(kw, cursor);
        if (idx === -1) {
          segments.push({ text: text.slice(cursor), hit: false });
          break;
        }
        if (idx > cursor) {
          segments.push({ text: text.slice(cursor, idx), hit: false });
        }
        segments.push({ text: text.slice(idx, idx + kw.length), hit: true });
        cursor = idx + kw.length;
      }
      return segments;
    },
    rowHasReasons(row) {
      const reasons = (row || {}).reasons;
      return Array.isArray(reasons) && reasons.length > 0;
    },
    reasonsBodyId(id) {
      return `reasons-body-${this.folderSlug(id)}`;
    },
    toggleReasons(id) {
      const key = String(id || '');
      this.expandedReasons = { ...this.expandedReasons, [key]: !this.expandedReasons[key] };
    }
  },
  async mounted() {
    await this.reloadFromRoute();
  },
  beforeUnmount() {
    if (this.toastTimer) {
      clearTimeout(this.toastTimer);
      this.toastTimer = null;
    }
    if (this.keywordTimer) {
      clearTimeout(this.keywordTimer);
      this.keywordTimer = null;
    }
  }
};
</script>

<style scoped>
.strategies-page {
  display: flex;
  flex-direction: column;
  gap: 0;
  flex: 1;
  min-height: 0;
  max-width: var(--page-max);
  margin: 0 auto;
}


.text-input {
  width: 100%;
  border: 1px solid var(--hairline);
  border-radius: var(--radius-ctl);
  padding: 6px 8px;
  font-size: 12px;
  color: var(--ink);
  background: var(--surface);
  transition: border-color 0.15s ease;
}

.text-input:hover {
  border-color: var(--ink-3);
}

.text-input:focus:not(:focus-visible) {
  outline: none;
  border-color: var(--accent);
}

.page-body {
  padding: 0;
  display: flex;
  flex-direction: column;
  flex: 1;
  min-height: 0;
}

.table-scroll { margin: 0 var(--sp-3); border: 1px solid var(--rule); background: var(--surface); }

.inline-error {
  border: 1px solid var(--hairline);
  color: var(--danger);
  font-weight: 700;
  padding: 8px 12px;
  border-radius: var(--radius-ctl);
  margin: 12px 16px;
  font-size: 12px;
}

.inline-error::before {
  content: '✕ ';
}

.table { width: 100%; border-collapse: collapse; table-layout: fixed; }
.col-check { width: 3.5rem; } .col-name { width: 32%; } .col-attr { width: 13%; }
.col-class { width: 11%; } .col-date { width: 11%; }
.table thead th {
  padding: 8px 10px; text-align: left; vertical-align: middle;
  font-family: var(--font-mono); font-size: 10px; font-weight: 400;
  letter-spacing: 0.14em; text-transform: uppercase;
  color: var(--ink-3); border-bottom: 1px solid var(--rule);
}
.table tbody td {
  padding: 10px; vertical-align: middle;
  font-size: 13px; color: var(--ink); border-bottom: 1px solid var(--hairline);
}

.row-select-cell {
  text-align: center;
}

.row-checkbox {
  width: 16px;
  height: 16px;
  cursor: pointer;
  accent-color: var(--accent);
  transition: transform 0.15s ease;
}

.row-checkbox:hover {
  transform: scale(1.1);
}

.row-checkbox:checked {
  transform: scale(1.05);
}

.data-row { cursor: pointer; }
.data-row td { box-shadow: inset 3px 0 0 transparent; transition: background-color 0.15s; }
.data-row:hover td { background: var(--surface-2); box-shadow: inset 3px 0 0 var(--rule); }
.data-row.is-selected td { background: var(--accent-soft); box-shadow: inset 3px 0 0 var(--accent); }
.cell-name { font-weight: 600; }
.cell-date, .cell-attr { color: var(--ink-2); }
.cell-attr .source-badge, .cell-attr .engine-badge { margin-right: 4px; }

.empty-cell {
  text-align: center;
  color: var(--ink-3);
  padding: 16px 10px;
}

.empty-cell.error-cell {
  color: var(--danger);
  font-weight: 700;
}

.empty-cell.error-cell::before {
  content: '✕ ';
}

/* 行操作文字链接排：常态 ink 600、hover accent、danger 位常态 danger 700 */
.row-actions { white-space: nowrap; }
.row-action {
  border: none; background: none; padding: 2px 4px; cursor: pointer;
  font: inherit; font-weight: 600; color: var(--ink);
  border-bottom: 1px solid var(--hairline);
}
.row-action:hover:not(:disabled) { color: var(--accent); border-bottom-color: var(--accent); }
.row-action.danger { color: var(--danger); font-weight: 700; border-bottom-color: transparent; }
/* danger 位 hover 保红（特异性压过通用 :hover 变蓝规则） */
.row-action.danger:hover:not(:disabled) { color: var(--danger); border-bottom-color: var(--danger); }
.row-action:disabled { opacity: 0.45; cursor: not-allowed; }
.row-action + .row-action { margin-left: 10px; }

.mono {
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, 'Liberation Mono', monospace;
  word-break: break-all;
}

/* 来源徽章（中性芯片；语义由文字承担） */
.source-badge {
  display: inline-block;
  padding: 1px 8px;
  border-radius: var(--radius-ctl);
  font-size: 11px;
  border: 1px solid var(--hairline);
  background: var(--surface-2);
  color: var(--ink-2);
}

/* 引擎徽章（中性芯片） */
.engine-badge {
  display: inline-block;
  padding: 1px 8px;
  border-radius: var(--radius-ctl);
  font-size: 11px;
  border: 1px solid var(--hairline);
  background: var(--surface-2);
  color: var(--ink-2);
}

/* 可运行性徽章：字重/灰阶语法——runnable 与 not_strategy 走基态芯片，
   needs_review 待复核 = warn 琥珀，unsupported 失败 = 700 danger + ✕ 前缀 */
.class-badge {
  display: inline-block;
  padding: 1px 8px;
  border-radius: var(--radius-ctl);
  font-size: 11px;
  border: 1px solid var(--hairline);
  background: var(--surface-2);
  color: var(--ink-2);
}

.class-badge.needs_review {
  color: var(--warn);
  cursor: help;
}

.class-badge.unsupported {
  color: var(--danger);
  font-weight: 700;
  cursor: help;
}

.class-badge.unsupported::before {
  content: '✕ ';
}

/* 聚宽镜像行 */
.mirror-badge {
  display: inline-block;
  margin-left: 8px;
  padding: 1px 8px;
  border-radius: var(--radius-ctl);
  font-size: 11px;
  background: var(--surface-2);
  color: var(--ink-2);
  border: 1px solid var(--hairline);
  white-space: nowrap;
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

.btn-primary {
  background: var(--accent);
  color: var(--on-accent);
  border-color: var(--accent);
}

.btn-primary:hover:not(:disabled) {
  background: var(--accent-hover);
  border-color: var(--accent-hover);
}

/* 危险按钮（裁决#1：danger 红底 + on-accent 字，hover --danger-hover） */
.btn-danger {
  background: var(--danger);
  color: var(--on-accent);
  border-color: var(--danger);
}

.btn-danger:hover:not(:disabled) {
  background: var(--danger-hover);
  border-color: var(--danger-hover);
}

.btn-secondary {
  background: var(--surface);
}

/* Z1 档案报头：eyebrow→大字→folio 计数，编辑部件语 */
/* .sec-mast 根级六项（display/justify/align/gap/padding/border-bottom）已交还 theme/global.css 的 .page-mast 正典 */
.sec-eyebrow {
  margin: 0; font-family: var(--font-mono); font-size: 10px; letter-spacing: 0.18em;
  text-transform: uppercase; color: var(--ink-3);
}
.sec-title { margin: 2px 0 0; font-size: var(--fs-title); font-weight: 700; color: var(--ink); }
.sec-count { margin: 4px 0 0; font-size: var(--fs-meta); color: var(--ink-2); }
.folio { font-family: var(--font-mono); font-size: 18px; font-weight: 700; color: var(--gold); }
.sec-actions { display: flex; flex-direction: column; align-items: flex-end; gap: var(--sp-2); }
.tool-row { display: flex; gap: var(--sp-1); }
/* 次操作降档：透明底+hairline，hover 走 accent 语法（与 .btn-secondary 基语法一致，仅默认更静） */
.btn-quiet { background: transparent; border-color: var(--hairline); }
.btn-quiet:hover:not(:disabled) { border-color: var(--accent); color: var(--accent); }

/* Z2 检索条 */
.filter-bar {
  display: flex; align-items: center; gap: var(--sp-2);
  padding: var(--sp-2) var(--sp-3);
}
.filter-select { width: 130px; }
.filter-select-wide { width: 190px; }
.search-wrap { flex: 1; max-width: 320px; }
.filter-note { margin-left: auto; font-family: var(--font-mono); font-size: 11px; color: var(--ink-3); }

/* Z3 批量操作条：accent-soft 底+左内嵌蓝线，选中才出现 */
.batch-bar {
  display: flex; justify-content: space-between; align-items: center;
  padding: var(--sp-2) var(--sp-3); margin: 0 var(--sp-3) var(--sp-2);
  background: var(--accent-soft);
  box-shadow: inset 3px 0 0 var(--accent);
}
.batch-count { font-size: 13px; color: var(--ink); }
.batch-count .folio { font-size: 15px; }
.batch-actions { display: flex; gap: var(--sp-1); }

/* Z5 页码排印：文字钮 + folio 期数 */
.pager { display: flex; justify-content: center; align-items: baseline; gap: var(--sp-4); padding: var(--sp-3); }
.pager-meta { font-family: var(--font-mono); font-size: 12px; color: var(--ink-2); }
.pager-split { margin: 0 6px; color: var(--ink-3); }
.pager .btn { border: none; background: none; color: var(--ink); font-weight: 600; padding: 2px 6px; }
.pager .btn:hover:not(:disabled) { color: var(--accent); background: none; }
.pager .btn:disabled { opacity: 0.45; }

.toast {
  position: fixed;
  right: 20px;
  bottom: 20px;
  padding: 12px 16px;
  border-radius: var(--radius-ctl);
  font-size: 13px;
  font-weight: 400;
  z-index: 9999;
  background: var(--surface);
  color: var(--ink);
  border: 1px solid var(--hairline);
  backdrop-filter: blur(8px);
}

/* 失败 toast = 700 danger + ✕ 前缀（成功/中性 toast 维持灰阶，§12.4 禁绿） */
.toast.error {
  color: var(--danger);
  font-weight: 700;
}

.toast.error::before {
  content: '✕ ';
}

.toast-enter-active,
.toast-leave-active {
  transition: opacity 0.15s ease, transform 0.15s ease;
}

.toast-enter-from {
  transform: translateY(10px) scale(0.95);
  opacity: 0;
}

.inline-input {
  width: 100%;
  border: 1px solid var(--hairline);
  border-radius: var(--radius-ctl);
  padding: 8px 10px;
  font-size: 13px;
  color: var(--ink);
  background: var(--surface);
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, 'Liberation Mono', monospace;
}

.inline-input:focus:not(:focus-visible) {
  outline: none;
  border-color: var(--accent);
}

.new-row {
  background: var(--surface-2);
  border-left: 3px solid var(--accent);
}

.new-row-hint {
  color: var(--ink-3);
  font-size: 12px;
  font-style: italic;
}

.hint-text {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}

.dialog-overlay {
  position: fixed;
  inset: 0;
  z-index: 10010;
  background: var(--overlay);
  backdrop-filter: blur(4px);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 16px;
  animation: fadeIn 0.2s ease;
}

@keyframes fadeIn {
  from {
    opacity: 0;
  }
  to {
    opacity: 1;
  }
}

.dialog {
  width: min(520px, 100%);
  background: var(--surface);
  border: 1px solid var(--hairline);
  border-radius: var(--radius-ctl);
  overflow: hidden;
  animation: slideUp 0.3s cubic-bezier(0.4, 0, 0.2, 1);
}

@keyframes slideUp {
  from {
    opacity: 0;
    transform: translateY(20px) scale(0.96);
  }
  to {
    opacity: 1;
    transform: translateY(0) scale(1);
  }
}

.dialog.danger {
  max-width: 460px;
}

.dialog-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 12px 14px;
  background: var(--surface-2);
  border-bottom: 1px solid var(--hairline);
}

.dialog-header h3 {
  margin: 0;
  font-size: 16px;
}

.dialog-close {
  border: 1px solid var(--hairline);
  background: var(--surface);
  width: 34px;
  height: 34px;
  border-radius: var(--radius-ctl);
  cursor: pointer;
  font-size: 20px;
  line-height: 1;
  color: var(--ink);
  transition: background-color 0.15s ease, border-color 0.15s ease, transform 0.15s ease;
  display: flex;
  align-items: center;
  justify-content: center;
}

.dialog-close:hover {
  background: var(--surface-2);
  border-color: var(--ink-2);
  transform: rotate(90deg);
}

.dialog-body {
  padding: 14px;
  color: var(--ink);
  font-size: 13px;
}

.dialog-body .text-input {
  margin-bottom: 4px;
}

.dialog-body .dialog-label {
  margin-top: 10px;
}

.dialog-body .dialog-label:first-child {
  margin-top: 0;
}

.delete-list {
  margin-top: 8px;
  color: var(--ink-2);
  line-height: 1.5;
  word-break: break-all;
}

.import-result-line {
  margin: 8px 0 0;
}

.import-reasons {
  margin: 8px 0 0;
  color: var(--ink-2);
  font-size: 12px;
  line-height: 1.5;
}

.dialog-label {
  display: block;
  margin-bottom: 6px;
  font-size: 12px;
  color: var(--ink-2);
  font-weight: 700;
}

.dialog-check {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-top: 10px;
  font-size: 12px;
  color: var(--ink);
  cursor: pointer;
}

.dialog-purge {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  margin-top: 10px;
  font-size: 12px;
  line-height: 1.5;
  color: var(--ink-2);
  cursor: pointer;
}

.dialog-tip {
  margin-top: 8px;
  font-size: 12px;
  color: var(--ink-3);
  line-height: 1.5;
}

.dialog-footer {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 8px;
  padding: 12px 14px;
  border-top: 1px solid var(--hairline);
  background: var(--surface);
}

@media (max-width: 720px) {
  .search-wrap {
    width: 100%;
    min-width: 0;
  }
}

/* ================= W3-B 本地增强层（facet 带 / 目录分组 / 命中高亮 / reasons 内联） ================= */

/* facet 带：静字钮（无边框无底无圆角，不造芯片孤岛），active 以 rule 下承重 */
.facet-band {
  display: flex; flex-wrap: wrap; align-items: baseline;
  gap: var(--sp-1) var(--sp-4);
  padding: 0 var(--sp-3) var(--sp-2);
  border-bottom: 1px solid var(--hairline);
}
.facet-group { display: flex; flex-wrap: wrap; align-items: baseline; gap: 2px var(--sp-2); }
.facet-label {
  font-family: var(--font-mono); font-size: var(--fs-meta);
  letter-spacing: 0.14em; text-transform: uppercase; color: var(--ink-3);
}
.facet-btn {
  border: none; background: none; cursor: pointer; padding: 2px;
  font: inherit; font-size: var(--fs-body); font-weight: 600; color: var(--ink-2);
  border-bottom: var(--rule-w) solid transparent;
}
.facet-btn:hover { color: var(--accent); }
.facet-btn.active { color: var(--accent); border-bottom-color: var(--accent); }
/* 零值降静：ink-3 + 400，只有真有事发生的才承重 */
.facet-btn.quiet { color: var(--ink-3); font-weight: 400; }
.facet-btn.quiet.active { color: var(--accent); font-weight: 600; }
.facet-count {
  margin-left: 4px; font-family: var(--font-mono); font-size: var(--fs-meta);
  color: var(--ink-3); font-variant-numeric: tabular-nums;
}
.facet-btn.active .facet-count { color: var(--accent); }
.facet-clear {
  margin-left: auto; border: none; background: none; cursor: pointer; padding: 2px;
  font: inherit; font-size: var(--fs-body); color: var(--ink-3);
  border-bottom: 1px solid var(--hairline);
}
.facet-clear:hover { color: var(--accent); border-bottom-color: var(--accent); }

/* 目录组头：rule 顶线承组分（组标题正典）；mono 路径左（单行 ellipsis + :title）/ 计数右 */
.folder-head td { padding: var(--sp-1) 10px; border-top: var(--rule-w) solid var(--rule); }
.folder-toggle {
  display: flex; align-items: baseline; gap: var(--sp-2);
  width: 100%; border: none; background: none; cursor: pointer;
  font: inherit; text-align: left; padding: 2px 0;
}
.folder-caret { color: var(--ink-3); font-size: var(--fs-meta); }
.folder-toggle:hover .folder-path { color: var(--accent); }
.folder-path {
  font-size: var(--fs-body); font-weight: 600; color: var(--ink);
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 70%;
}
.folder-count {
  margin-left: auto; font-family: var(--font-mono); font-size: var(--fs-meta);
  color: var(--ink-2); font-variant-numeric: tabular-nums;
}

/* 命中分段高亮（span 分段，禁 v-html）——与 Packages 同源语法 */
.cell-name .hit { background: var(--accent-soft); color: var(--accent); font-weight: 700; }

/* reasons 内联展开：全宽行承载（可运行性列太窄），v-show 保 DOM */
.reasons-toggle {
  margin-left: 6px; border: none; background: none; cursor: pointer; padding: 0 2px;
  font: inherit; font-size: var(--fs-meta); font-weight: 600; color: var(--ink-2);
  border-bottom: 1px solid var(--hairline);
}
.reasons-toggle:hover { color: var(--accent); border-bottom-color: var(--accent); }
.reasons-row td { padding: 0 10px var(--sp-2); border-bottom: 1px solid var(--hairline); }
.reasons-list {
  margin: 0; padding: 0; list-style: none;
  color: var(--ink-2); font-size: var(--fs-meta); line-height: 1.6;
  overflow-wrap: anywhere;
}
.reasons-list li + li { margin-top: 2px; }
.reasons-list li::before { content: '· '; color: var(--ink-3); }
</style>
