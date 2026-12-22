<template>
  <div class="editor-page">
    <!-- Wave B 装配：命令条 → workbench/CommandBar（二轮 IDE 工作台语法、2px rule 线、
         按钮禁用三元全部由组件承接；backTo 默认 /strategies 不传；新增 dirty 徽与编译状态片） -->
    <CommandBar
      :strategy-id="strategyId"
      :display-name="strategyName"
      :engine="engineBadge"
      :can-rename="canRenameStrategy"
      :saving="saving"
      :renaming="renaming"
      :compiling="compiling"
      :dirty="dirty"
      :compile-state="compileState"
      @history="goHistory"
      @rename="openRenameModal"
      @compile="handleCompile"
      @save="handleSave"
      @run="openRunParam"
    />

    <!-- [白名单·新方法] 降级 batch 回执跟踪条：jq 统一入口运行 2s 限时等待超时降级时
         （回执 job_id=null、mode=batch），progress_path 非空 → 以 getProgress() 轮询
         全站批量队列（3s，与全站 AUTO·3s 一致）。progress_path 只作「可查」布尔开关
         （请求串单一来源红线：请求一律走 @/api/batch，绝不拿 progress_path 发请求）。
         呈现照批量页 3C 冻结语法；诚实优先：明示这是全站队列进度（非本次运行专属）、
         batch_tag 供核对批次；「· 本策略」仅 current_strategy_id 与提交 id 相等才附
         （禁反推「本策略已完成」）；队列停跑/连续取不到/手动停/20 分钟上限各有显式态，
         不把「已结束」伪装成「进行中」、不留假百分比。 -->
    <div v-if="batchTrack && batchTrack.path" class="batch-track">
      <div class="progress-panel">
        <div class="progress-head">
          <strong>{{ batchTrackTitle }}</strong>
          <template v-if="batchTrackHasCounts">
            <span class="meta">{{ batchTrackProgress.completed || 0 }} / {{ batchTrackProgress.total || 0 }}</span>
            <span class="meta right">成功 {{ batchTrackProgress.succeeded || 0 }} · 失败 {{ batchTrackProgress.failed || 0 }} · 无成交 {{ batchTrackProgress.no_trade || 0 }} · 跳过 {{ batchTrackProgress.skipped || 0 }}</span>
          </template>
        </div>
        <!-- 进度条只在实时运行态出现：停跑/停跟踪/不可查后撤条，杜绝「已结束伪装进行中」 -->
        <div v-if="batchTrackLive" class="progress-bar">
          <div class="progress-fill" :style="{ width: batchTrackPct }"></div>
        </div>
        <!-- 交代语 + 当前项 + 操作收进同一行（原三段纵堆把一条状态撑成 160px 的空框）；
             「当前」只在实时运行态出现——队列已停再挂「当前：…」就是装活 -->
        <div class="batch-track-foot">
          <p v-if="batchTrackHasCounts" class="meta batch-track-note">
            全站批量队列进度，非仅限本次运行<template v-if="batchTrackProgress.batch_tag != null"> · 批次 {{ batchTrackProgress.batch_tag }}</template><template v-if="batchTrackLive"> · 当前：{{ batchTrackProgress.current_name || '…' }}<template v-if="batchTrackIsCurrentStrategy"> · 本策略</template></template>
          </p>
          <!-- 只留「停止跟踪」：去历史页的入口命令条上常驻（就在正上方，同一个 goHistory），
               跟踪条再摆一颗同名钮就是把同一个动作摆两处 -->
          <div v-if="batchTrackCanStop" class="batch-track-actions">
            <button class="btn btn-secondary" type="button" @click="stopBatchTracking">停止跟踪</button>
          </div>
        </div>
      </div>
    </div>

    <section class="content">
      <!-- 左列去壳（样板裁定）：PythonCodeEditor 自带 hairline 边框+surface 承托，页面壳全删，
           编辑器直接承接命令条下沿；card-header 三信息（代码/字符数/加载中）与命令条重复已删。
           二轮：编辑器自身边框经 :deep 去除，全出血融入工作台（见 style 段 .python-editor 注） -->
      <div class="left">
        <!-- 统一模式加载失败 = 显式错误态（错误文案 + 重试 + 返回钮，spec §2 红线：
             禁 DEFAULT_TEMPLATE 静默回落；stem 模式 loadError 恒空 → 分支不触发、行为逐字保留） -->
        <PythonCodeEditor v-if="!loadError && (!loading || code)" v-model="code" :min-height="560" />
        <div v-else-if="loadError" class="load-error">
          <p class="load-error-title">策略加载失败</p>
          <p class="load-error-message">{{ loadError }}</p>
          <div class="load-error-actions">
            <button class="btn btn-primary" type="button" @click="loadStrategy">重试</button>
            <button class="btn btn-secondary" type="button" @click="goBack">返回列表</button>
          </div>
        </div>
        <div v-else class="loading-placeholder">
          <p>加载策略代码中...</p>
        </div>
      </div>

      <div class="right">
        <ResizableSidePanel v-model:width="panelWidth" :collapsed="panelCollapsed" @toggle="panelCollapsed = !panelCollapsed">
          <template #title>
            <div class="panel-title">
              <span>调试 / 输出</span>
              <span v-if="lastRunId" class="mono run-chip" title="最近回测任务 ID">{{ lastRunId }}</span>
              <!-- 取消任务钮：仅统一 run 回执 cancellable=true 时渲染（jq 链批量无单任务取消——诚实呈现，spec §0） -->
              <button
                v-if="lastRunCancellable"
                class="run-cancel"
                type="button"
                :disabled="cancelling"
                @click="cancelLastRun"
              >
                {{ cancelling ? '取消中...' : '取消任务' }}
              </button>
            </div>
          </template>

          <!-- Wave B 装配：输出区 → workbench/ConsolePanel（拉取/清空改走 emits；
               log 自动滚底由组件内 watch 承接） -->
          <ConsolePanel
            :output-text="outputText"
            :loading-log="loadingLog"
            :last-run-id="lastRunId"
            @fetch="fetchLatestLog"
            @clear="clearOutput"
          />
        </ResizableSidePanel>
      </div>
    </section>

    <!-- Wave B 装配：状态栏 → workbench/StatusBar（左=引擎信息，右=dirty/已保存/最近任务 ID；
         纯展示无 emits，默认 flex:0 1 auto 不参与撑高拉伸） -->
    <StatusBar
      :code-size-text="codeSizeText"
      :last-run-id="lastRunId"
      :loading="loading"
      :dirty="dirty"
      :saved-at="savedAt"
    />

    <BacktestParamModal
      v-if="showParam"
      :submitting="starting"
      :default-params="defaultParams"
      @close="showParam = false"
      @confirm="startBacktest"
    />

    <!-- 统一模式运行参数弹窗：字段由 adapter.param_schema 渲染（schema 驱动通用渲染器，
         date/number/select 三类覆盖当前契约，未知类型降级 text 输入——零引擎字面量，spec §2；
         param_schema 缺失/为空回落上方 BacktestParamModal，分派在 openRunParam） -->
    <div v-if="showUnifiedParam" class="dialog-overlay" @click.self="closeUnifiedParam">
      <div class="dialog">
        <div class="dialog-header">
          <h3>回测参数</h3>
          <button class="dialog-close" type="button" @click="closeUnifiedParam">×</button>
        </div>
        <div class="dialog-body">
          <div class="param-grid">
            <div v-for="field in unifiedParamSchema" :key="field.key" class="param-field">
              <label :for="`unified-param-${field.key}`">{{ field.label }}<span v-if="field.required" class="param-required" title="必填">*</span></label>
              <input
                v-if="field.type === 'date'"
                :id="`unified-param-${field.key}`"
                v-model="unifiedParamForm[field.key]"
                :aria-describedby="field.hint ? `unified-param-hint-${field.key}` : undefined"
                :aria-required="field.required ? 'true' : undefined"
                class="text-input"
                type="date"
              >
              <input
                v-else-if="field.type === 'number'"
                :id="`unified-param-${field.key}`"
                v-model="unifiedParamForm[field.key]"
                :aria-describedby="field.hint ? `unified-param-hint-${field.key}` : undefined"
                :aria-required="field.required ? 'true' : undefined"
                class="text-input"
                type="number"
              >
              <select
                v-else-if="field.type === 'select'"
                :id="`unified-param-${field.key}`"
                v-model="unifiedParamForm[field.key]"
                :aria-describedby="field.hint ? `unified-param-hint-${field.key}` : undefined"
                :aria-required="field.required ? 'true' : undefined"
                class="text-input"
              >
                <option v-for="opt in field.options" :key="opt.value" :value="opt.value">{{ opt.label }}</option>
              </select>
              <input
                v-else
                :id="`unified-param-${field.key}`"
                v-model="unifiedParamForm[field.key]"
                :aria-describedby="field.hint ? `unified-param-hint-${field.key}` : undefined"
                :aria-required="field.required ? 'true' : undefined"
                class="text-input"
                type="text"
              >
              <p v-if="field.hint" :id="`unified-param-hint-${field.key}`" class="param-hint">{{ field.hint }}</p>
            </div>
          </div>
          <div v-if="unifiedParamWarning" class="dialog-warning">{{ unifiedParamWarning }}</div>
          <div v-if="bundleCutoff" class="cutoff-note mono">
            <p>免费 bundle 数据截止 {{ bundleCutoff }}（每月 1 号发布、覆盖到上月末）</p>
            <p v-if="unifiedCutoffExceeded" class="cutoff-warn">
              结束日期超出截止：rqalpha 会裁剪到实际数据范围；整段越界任务将失败
            </p>
          </div>
        </div>
        <div class="dialog-footer">
          <button class="btn btn-secondary" type="button" @click="closeUnifiedParam">取消</button>
          <button class="btn btn-primary" type="button" :disabled="starting" @click="confirmUnifiedRun">
            {{ starting ? '提交中...' : '开始回测' }}
          </button>
        </div>
      </div>
    </div>

    <div v-if="showSaveConfirm" class="dialog-overlay" @click.self="closeSaveConfirm">
      <div class="dialog">
        <div class="dialog-header">
          <h3>保存确认</h3>
          <button class="dialog-close" type="button" @click="closeSaveConfirm">×</button>
        </div>
        <div class="dialog-body">
          <p>确认保存策略 <span class="mono">「{{ strategyId }}」</span> 吗？</p>
        </div>
        <div class="dialog-footer">
          <button class="btn btn-secondary" type="button" @click="closeSaveConfirm">取消</button>
          <button class="btn btn-primary" type="button" :disabled="saving" @click="confirmSave">
            {{ saving ? '保存中...' : '确认保存' }}
          </button>
        </div>
      </div>
    </div>

    <div v-if="showRenameModal" class="dialog-overlay">
      <div class="dialog">
        <div class="dialog-header">
          <h3>修改策略名称</h3>
          <button class="dialog-close" type="button" @click="closeRenameModal">×</button>
        </div>
        <div class="dialog-body">
          <label for="rename-strategy-input" class="dialog-label">新策略名称</label>
          <input
            id="rename-strategy-input"
            v-model.trim="renameDraftId"
            class="text-input"
            type="text"
            placeholder="例如：策略A_2026"
            @keyup.enter="confirmRename"
          >
          <div class="dialog-tip">支持中文、字母、数字、下划线和中横线，不能包含空格。</div>
        </div>
        <div class="dialog-footer">
          <button class="btn btn-secondary" type="button" @click="closeRenameModal">取消</button>
          <button class="btn btn-primary" type="button" :disabled="renaming" @click="confirmRename">
            {{ renaming ? '修改中...' : '确认修改' }}
          </button>
        </div>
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
import PythonCodeEditor from '@/components/PythonCodeEditor.vue';
import BacktestParamModal from '@/components/BacktestParamModal.vue';
import ResizableSidePanel from '@/components/ResizableSidePanel.vue';
import CommandBar from '@/components/workbench/CommandBar.vue';
import StatusBar from '@/components/workbench/StatusBar.vue';
import ConsolePanel from '@/components/workbench/ConsolePanel.vue';
import { compileStrategy, getStrategy, renameStrategy, saveStrategy } from '@/api/strategyFiles';
import { cancelJob, getLog, runBacktest } from '@/api/runs';
import { getUnified, listStrategies, saveUnifiedCode, compileUnified, runUnified, renameUnified } from '@/api/strategies';
// [白名单·新方法] 降级 batch 回执跟踪条唯一进度来源（GET /api/batch/progress，
// 全站批量队列共享状态）——请求串单一来源在 api 层，页面禁自拼 URL
import { getProgress } from '@/api/batch';
import axiosInstance from '@/utils/axios';
import { normalizeCodePayload } from '@/utils/strategyNormalize';
import { mergeLocalStrategyId, renameLocalStrategyId } from '@/utils/backtestStrategies';
import { upsertBacktestRunSummary, renameBacktestRunStrategyId } from '@/stores/backtestRunStore';
import {
  getStrategyAliasIds,
  getStrategyRenameMap,
  resolveCurrentStrategyId,
  syncStrategyRenameMap
} from '@/utils/strategyRenameMap';

const DEFAULT_TEMPLATE = `# RQAlpha 默认策略示例
from rqalpha.api import *

# 在这个方法中编写任何的初始化逻辑。context对象将会在你的算法策略的任何方法之间做传递。
def init(context):
    logger.info("init")
    context.s1 = "000001.XSHE"
    update_universe(context.s1)
    # 是否已发送了order
    context.fired = False
    context.cnt = 1


def before_trading(context):
    logger.info("Before Trading", context.cnt)
    context.cnt += 1


# 你选择的证券的数据更新将会触发此段逻辑，例如日或分钟历史数据切片或者是实时数据切片更新
def handle_bar(context, bar_dict):
    context.cnt += 1
    logger.info("handle_bar", context.cnt)
    # 开始编写你的主要的算法逻辑

    # bar_dict[order_book_id] 可以拿到某个证券的bar信息
    # context.portfolio 可以拿到现在的投资组合状态信息

    # 使用order_shares(id_or_ins, amount)方法进行落单

    # TODO: 开始编写你的算法吧！
    if not context.fired:
        # order_percent并且传入1代表买入该股票并且使其占有投资组合的100%
        order_percent(context.s1, 1)
        context.fired = True

`;
function unwrapDataPayload(payload) {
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

function normalizeCompilePayload(payload) {
  const rootPayload = unwrapDataPayload(payload);
  // 形状宽容（C1 防御分支）：后端 compile 端点已拍平为顶层 {ok,stdout,stderr,diagnostics}
  // （与旧端点同构）→ 落 rootPayload 支。此增 rootPayload.compile 嵌套支纯为防回归——
  // 若某链回 {ok:true, compile:{ok:false,...}} 嵌套，须下钻 compile 判定（顶层 ok 不蒙混），
  // 否则嵌套 compile.ok:false 会被顶层 ok:true 掩盖、stderr 丢失。result/compile_result
  // 为更早的历史包裹形态，优先级保持在前。
  const root = rootPayload && typeof rootPayload === 'object'
    ? (rootPayload.result && typeof rootPayload.result === 'object'
      ? rootPayload.result
      : (rootPayload.compile_result && typeof rootPayload.compile_result === 'object'
        ? rootPayload.compile_result
        : (rootPayload.compile && typeof rootPayload.compile === 'object'
          ? rootPayload.compile
          : rootPayload)))
    : null;

  if (!root || typeof root !== 'object') {
    return {
      ok: false,
      stdout: '',
      stderr: '',
      diagnostics: []
    };
  }

  const diagnosticsSource = Array.isArray(root.diagnostics)
    ? root.diagnostics
    : (Array.isArray(root.errors)
      ? root.errors
      : (Array.isArray(root.messages) ? root.messages : []));

  const diagnostics = diagnosticsSource.map((item) => {
    const line = Number(item?.line ?? item?.lineno ?? item?.line_no ?? item?.row);
    const column = Number(item?.column ?? item?.col ?? item?.column_no);
    const rawLevel = String(item?.level || item?.severity || item?.type || 'INFO').toUpperCase();
    const message = String(item?.message || item?.msg || item?.text || '').trim();
    return {
      line: Number.isFinite(line) ? line : null,
      column: Number.isFinite(column) ? column : null,
      level: rawLevel,
      message
    };
  }).filter((item) => item.message);

  const stdout = typeof root.stdout === 'string'
    ? root.stdout
    : (typeof root.output === 'string'
      ? root.output
      : (typeof root.message === 'string' ? root.message : ''));
  let stderr = '';
  if (typeof root.stderr === 'string') {
    stderr = root.stderr;
  } else if (typeof root.error === 'string') {
    stderr = root.error;
  } else if (root.error && typeof root.error === 'object' && typeof root.error.message === 'string') {
    stderr = root.error.message;
  } else if (typeof root.error_message === 'string') {
    stderr = root.error_message;
  }

  const ok = root.ok !== undefined
    ? root.ok !== false
    : (root.success !== undefined
      ? root.success !== false
      : (!stderr && diagnostics.every((item) => item.level !== 'ERROR')));

  return {
    ok,
    stdout,
    stderr,
    diagnostics
  };
}

export default {
  name: 'StrategyEditor',
  components: {
    PythonCodeEditor,
    BacktestParamModal,
    ResizableSidePanel,
    CommandBar,
    StatusBar,
    ConsolePanel
  },
  data() {
    return {
      strategyId: '',
      code: '',
      savedCode: '',
      loading: false,
      saving: false,
      savedAt: '',
      compiling: false,
      compileState: '',
      starting: false,
      showParam: false,
      showSaveConfirm: false,
      showRenameModal: false,
      renaming: false,
      renameDraftId: '',
      defaultParams: {},
      panelWidth: 440,
      panelCollapsed: false,
      outputText: '未运行\n',
      lastRunId: '',
      loadingLog: false,
      showToast: false,
      toastType: 'success',
      toastMessage: '',
      toastTimer: null,
      // ---- 统一模式（登记表 uuid）新增键；stem 模式下恒为缺省值 → 旧链行为逐字保留 ----
      // 登记表 name 列（≠ uuid）：load 时自 strategy.name 捕获，uuid 改名成功后同步——
      // stem 模式恒 ''（旧链改名走 strategyId 语义，不触此键）
      strategyName: '',
      // 统一 GET 的 adapter 块 {engine, param_schema, capabilities}（stem 恒 null）
      adapterInfo: null,
      // 统一加载显式错误文案（'' = 无错误态；禁 DEFAULT_TEMPLATE 静默回落，spec §2）
      loadError: '',
      // schema 驱动运行参数弹窗（param_schema 缺失时回落 BacktestParamModal）
      showUnifiedParam: false,
      unifiedParamForm: {},
      unifiedParamWarning: '',
      // 免费 bundle 数据截止（YYYY-MM-DD；null = 未取到/无标记，截止提示不渲染）
      bundleCutoff: null,
      // run 回执 cancellable——面板「取消任务」钮门控（仅 true 渲染）
      lastRunCancellable: false,
      cancelling: false,
      // ---- [白名单·新数据] 降级 batch 回执（mode=batch、job_id=null）队列跟踪态 ----
      // 一个对象收口全部状态（null = 无跟踪：stem/普通 job 链/回执无 progress_path →
      // 跟踪条整体不渲染，行为与改动前逐字相同）：
      // path——progress_path 非空开关（布尔化；禁拿它当 URL 发请求）
      // progress——最近一次成功取回的队列快照（载荷逐字，零加工）
      // failedTimes——连续取数失败计数（3 次封顶转「进度暂不可查」，禁静默重试到永远）
      // ended——队列停跑（batch_running 与 status==='running' 双假；转「已结束」态保计数）
      // unavailable——连续 3 次取不到（显式「进度暂不可查」，禁留假百分比）
      // stoppedByUser——手动停止跟踪（此后不再自动起）
      // hitLimit——累计 20 分钟上限自动停（写明「已停止自动跟踪」）
      // startedAt——跟踪启动时间戳（20 分钟上限计量起点）
      // strategyId——本次提交归一后的策略 id（「· 本策略」匹配用，禁反推）
      batchTrack: null,
      // [白名单·新数据] 跟踪轮询定时器句柄（3s；重入 if(timer)return / 手动停 /
      // unmount / 20 分钟上限——四处统一经 stopBatchTrackTimer 收口）
      batchTrackTimer: null
    };
  },
  computed: {
    codeSizeText() {
      return `${(this.code || '').length} 字符`;
    },
    dirty() {
      return !!this.strategyId && this.code !== this.savedCode;
    },
    // ---- 统一模式派生（全部查 route 参数/adapter 数据，零 engine=== 字面量——spec 红线；
    // stem 模式：isUnified=false、adapterInfo=null → 各派生落回旧语义缺省） ----
    // 模式分派判据：路由参数 = 32 位 hex uuid（登记表 uuid4().hex）→ 统一模式
    isUnified() {
      return /^[0-9a-f]{32}$/i.test(this.strategyId || '');
    },
    // 引擎徽（CommandBar engine prop 源）：adapter.engine，缺省 '' 不渲染
    engineBadge() {
      const adapter = this.adapterInfo;
      return adapter && typeof adapter.engine === 'string' ? adapter.engine : '';
    },
    // 改名钮可见性：capabilities.can_rename 显式 false 才隐藏（旧后端无 capabilities → 显示，同 HEAD）
    canRenameStrategy() {
      const caps = this.adapterInfo && this.adapterInfo.capabilities;
      return !caps || caps.can_rename !== false;
    },
    // 历史回测目标：capabilities.history_view（§5.4 收编切换：统一→
    // /backtest/history?strategy_id=<uuid>——带 query string，push 字符串式
    // 由 vue-router 解析 query；镜像行→/batch/strategies/<ref_id> 无 query）；
    // '' → goHistory 落回 stem 旧跳转
    historyView() {
      const caps = this.adapterInfo && this.adapterInfo.capabilities;
      return (caps && typeof caps.history_view === 'string' && caps.history_view.trim()) || '';
    },
    // schema 驱动参数表单字段元数据（空数组 → openRunParam 回落 BacktestParamModal）
    unifiedParamSchema() {
      const adapter = this.adapterInfo;
      return this.normalizeParamSchema(adapter && adapter.param_schema);
    },
    // 统一 schema 弹窗截止告警：YYYY-MM-DD 字典序即时间序（与 BacktestParamModal.cutoffExceeded 同语义）
    unifiedCutoffExceeded() {
      return Boolean(
        this.bundleCutoff &&
        this.unifiedParamForm.end_date &&
        this.unifiedParamForm.end_date > this.bundleCutoff
      );
    },
    // ---- [白名单·新数据] 降级 batch 回执跟踪条派生（全部由 batchTrack 快照派生，
    // 零新增请求；batchTrack=null → 跟踪条不渲染，各派生恒 falsy/缺省） ----
    batchTrackProgress() {
      const track = this.batchTrack;
      return track && track.progress && typeof track.progress === 'object' ? track.progress : null;
    },
    // 运行中判定 = 批量页 progressRunning 逐字口径（batch_running || status==='running'），
    // 叠加跟踪自身已停（ended/unavailable/stoppedByUser/hitLimit）→ 非 live（快照再新也不装活）
    batchTrackLive() {
      const track = this.batchTrack;
      const progress = this.batchTrackProgress;
      if (!track || !progress) {
        return false;
      }
      if (track.ended || track.unavailable || track.stoppedByUser || track.hitLimit) {
        return false;
      }
      return !!(progress.batch_running || progress.status === 'running');
    },
    // 计数呈现门：有快照且非「暂不可查」态才展示（不可查态零计数零百分比——诚实）
    batchTrackHasCounts() {
      return !!this.batchTrackProgress && !(this.batchTrack && this.batchTrack.unavailable);
    },
    // 进度百分比 = 批量页 progressPct 同式（total 0 → '0%'，封顶 100）
    batchTrackPct() {
      const progress = this.batchTrackProgress;
      if (!progress) {
        return '0%';
      }
      const total = Number(progress.total || 0);
      const done = Number(progress.completed || 0);
      if (!total) {
        return '0%';
      }
      return Math.min(100, Math.round(done / total * 100)) + '%';
    },
    // 标题诚实分态：不可查/已结束/手动停/上限停/首包未到/运行中——禁把任何一态伪装成另一态
    batchTrackTitle() {
      const track = this.batchTrack;
      if (!track) {
        return '';
      }
      if (track.unavailable) {
        return '进度暂不可查';
      }
      if (track.ended) {
        return '批量队列已结束';
      }
      if (track.stoppedByUser) {
        return '已停止跟踪';
      }
      if (track.hitLimit) {
        return '已停止自动跟踪';
      }
      if (!this.batchTrackProgress) {
        return '批量队列进度获取中...';
      }
      return '批量队列执行中';
    },
    // 「· 本策略」仅当 current_strategy_id 恰等于本次提交归一后的 id 才附（null/undefined
    // 不参与相等比较——禁反推「本策略已完成」这类端点没给的事实）
    batchTrackIsCurrentStrategy() {
      const track = this.batchTrack;
      const progress = this.batchTrackProgress;
      if (!track || !progress || !track.strategyId) {
        return false;
      }
      const current = progress.current_strategy_id;
      return current !== null && current !== undefined
        && String(current) === String(track.strategyId);
    },
    // 停止钮仅在「自动轮询可能仍在」时可达（ended/不可查/已停/上限后无定时器可停，隐藏防假动作）
    batchTrackCanStop() {
      const track = this.batchTrack;
      return !!track && !track.ended && !track.unavailable
        && !track.stoppedByUser && !track.hitLimit;
    }
  },
  watch: {
    '$route.params.id': {
      immediate: true,
      handler(value) {
        this.strategyId = String(value || '').trim();
        this.loadStrategy();
      }
    }
  },
  methods: {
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
        return data.message || data.error || fallback;
      }
      return (error && error.message) || fallback;
    },
    normalizeStrategyId(value) {
      return String(value || '').trim();
    },
    // [白名单·新方法] 裸 stem 旧 URL 收敛：命中统一登记表时返回登记表 uuid；
    // 未命中/查询失败返回空，调用方继续旧 stem 链，不把旧入口硬改成 404。
    async resolveUnifiedIdFromStem(rawId) {
      const id = this.normalizeStrategyId(rawId);
      if (!id || /^[0-9a-f]{32}$/i.test(id)) {
        return '';
      }
      const map = getStrategyRenameMap();
      const canonicalId = resolveCurrentStrategyId(id, map) || id;
      const ids = Array.from(new Set([canonicalId, ...getStrategyAliasIds(canonicalId, map)]));
      for (const candidate of ids.filter(Boolean)) {
        try {
          const payload = unwrapDataPayload(await listStrategies({
            ref_type: 'workspace_file',
            ref_id: candidate,
            limit: 1
          })) || {};
          const items = Array.isArray(payload.items)
            ? payload.items
            : (Array.isArray(payload.strategies) ? payload.strategies : []);
          const hit = items.find((item) => item && String(item.ref_id || '') === String(candidate));
          if (hit && hit.id && /^[0-9a-f]{32}$/i.test(String(hit.id))) {
            return String(hit.id);
          }
        } catch (error) {
          // 登记表解析失败不是致命错——旧 stem 链仍可用，不能因收敛失败把用户挡在门外。
          return '';
        }
      }
      return '';
    },
    validateStrategyId(id) {
      if (!id) {
        return '策略 ID 不能为空';
      }
      if (/\s/.test(id)) {
        return '策略 ID 不能包含空白字符';
      }
      if (!/^[A-Za-z0-9_\-\u4E00-\u9FFF]+$/.test(id)) {
        return '策略 ID 仅支持中文、字母、数字、下划线和中横线';
      }
      return '';
    },
    appendOutput(text) {
      const incoming = String(text || '').trim();
      if (!incoming) {
        return;
      }
      const current = String(this.outputText || '').trim();
      if (!current || current === '未运行') {
        this.outputText = `${incoming}\n`;
        return;
      }
      this.outputText = `${current}\n\n${incoming}\n`;
    },
    formatDiagnostics(diagnostics) {
      if (!Array.isArray(diagnostics) || !diagnostics.length) {
        return '无';
      }
      return diagnostics.map((item, index) => {
        const line = Number(item?.line);
        const column = Number(item?.column);
        const level = String(item?.level || 'INFO').toUpperCase();
        const message = String(item?.message || '').trim() || '-';
        const lineText = Number.isFinite(line) && line > 0 ? line : '-';
        const colText = Number.isFinite(column) && column > 0 ? column : '-';
        return `${index + 1}. [${level}] 行 ${lineText}, 列 ${colText}: ${message}`;
      }).join('\n');
    },
    goBack() {
      this.$router.push({ name: 'strategies' });
    },
    goHistory() {
      // [白名单·统一模式分支] 目标 = capabilities.history_view（页面决定 push 目标，
      // CommandBar history 事件不变；stem 模式 historyView='' → 旧跳转逐字保留）。
      // §5.4 后该值带 ?strategy_id= query——push 字符串式路径 vue-router 原样
      // 解析 query（hash 历史下 query 落 hash 内不丢失），无需对象式改写
      if (this.historyView) {
        this.$router.push(this.historyView);
        return;
      }
      this.$router.push({
        name: 'backtest-history',
        query: {
          strategy_id: this.strategyId,
          job_id: this.lastRunId || undefined
        }
      });
    },
    async loadStrategy() {
      const rawId = this.normalizeStrategyId(this.strategyId);
      if (!rawId) {
        return;
      }
      // [白名单·新增] 加载入口复位错误态（重试/切策略即清旧错误；stem 模式该键恒 ''，无行为差）
      this.loadError = '';
      // 模式分派（唯一分派点）：32 位 hex uuid → 统一端点；其余 stem 旧链逐字保留
      if (this.isUnified) {
        await this.loadUnifiedStrategy(rawId);
        return;
      }
      await syncStrategyRenameMap();

      const canonicalId = resolveCurrentStrategyId(rawId, getStrategyRenameMap()) || rawId;
      if (canonicalId !== rawId) {
        this.strategyId = canonicalId;
        this.$router.replace({ name: 'strategy-edit', params: { id: canonicalId } });
        return;
      }
      const id = canonicalId;
      const unifiedId = await this.resolveUnifiedIdFromStem(id);
      if (unifiedId) {
        this.strategyId = unifiedId;
        this.$router.replace({ name: 'strategy-edit', params: { id: unifiedId } });
        return;
      }
      // 工作台态随策略切换复位：保存时间/编译片属上一策略（savedCode 随后在成功路径同步，dirty 自动归零）
      this.savedAt = '';
      this.compileState = '';

      this.loading = true;
      try {
        const data = await getStrategy(id);
        const loaded = normalizeCodePayload(data);
        if (loaded) {
          this.code = loaded;
        } else {
          this.code = DEFAULT_TEMPLATE;
        }
        this.savedCode = this.code;
        mergeLocalStrategyId(id);
      } catch (error) {
        const status = error && error.response && error.response.status;
        if (status === 404) {
          this.code = DEFAULT_TEMPLATE;
          this.savedCode = this.code;
        } else {
          this.code = DEFAULT_TEMPLATE;
          this.savedCode = this.code;
          this.showMessage(this.getErrorMessage(error, '策略加载失败，已使用模板'), 'error');
        }
      } finally {
        this.loading = false;
      }
    },
    // [白名单·新方法] 统一模式加载：GET /api/strategies/<uuid> 一次拉全
    // （code + adapter 块 {engine, param_schema, capabilities}，spec §1 契约）。
    // 失败 = 显式错误态（loadError 文案 → 错误面板 重试/返回），禁 DEFAULT_TEMPLATE
    // 静默回落（旧 :414-417 的 404 回落仅保留给 stem 模式）。登记表 uuid 无本地
    // 改名链语义，不走 syncStrategyRenameMap/resolveCurrentStrategyId/mergeLocalStrategyId。
    async loadUnifiedStrategy(id) {
      // 工作台态随策略切换复位（与 stem 链同语义：savedCode 成功路径同步，dirty 自动归零）
      this.savedAt = '';
      this.compileState = '';
      this.adapterInfo = null;
      this.strategyName = '';
      this.lastRunCancellable = false;
      this.loading = true;
      try {
        const payload = await getUnified(id);
        const root = unwrapDataPayload(payload);
        const strategy = root && typeof root === 'object'
          ? (root.strategy && typeof root.strategy === 'object' ? root.strategy : root)
          : null;
        if (!strategy) {
          throw new Error('策略响应缺少 strategy 数据');
        }
        // adapter 块位置宽容：契约可挂 strategy 行内或响应顶层（T1 并行实现，两处都认）
        const adapter = (root.adapter && typeof root.adapter === 'object')
          ? root.adapter
          : (strategy.adapter && typeof strategy.adapter === 'object' ? strategy.adapter : null);
        const code = normalizeCodePayload(strategy);
        this.code = code;
        this.savedCode = code;
        this.adapterInfo = adapter;
        // 登记表 name 列捕获（≠ uuid）：改名后同步此键（uuid 恒定，name 才是显示名）
        this.strategyName = typeof strategy.name === 'string' ? strategy.name : '';
      } catch (error) {
        // 显式错误态：code 保持空（绝不回填模板），错误文案交错误面板呈现
        this.code = '';
        this.savedCode = '';
        this.loadError = this.getErrorMessage(error, '策略加载失败，请重试');
      } finally {
        this.loading = false;
      }
    },
    openRenameModal() {
      const id = this.normalizeStrategyId(this.strategyId);
      if (!id) {
        this.showMessage('缺少策略 ID', 'error');
        return;
      }
      this.renameDraftId = id;
      this.showRenameModal = true;
    },
    closeRenameModal(force = false) {
      if (this.renaming && !force) {
        return;
      }
      this.showRenameModal = false;
      this.renameDraftId = '';
    },
    async confirmRename() {
      const fromId = this.normalizeStrategyId(this.strategyId);
      const toId = this.normalizeStrategyId(this.renameDraftId);

      const invalidReason = this.validateStrategyId(toId);
      if (invalidReason) {
        this.showMessage(invalidReason, 'error');
        return;
      }
      if (fromId === toId) {
        this.showMessage('策略名称未变化');
        this.closeRenameModal();
        return;
      }

      // [白名单·统一模式分支] uuid → POST /api/strategies/<uuid>/rename {name}：
      // 登记表 uuid 恒定（路由参数仍合法），改的是 name 列（≠ stem id===name 语义）。
      // 成功后仅同步本地 strategyName（显示名），不经 stem 的 renameLocalStrategyId /
      // renameBacktestRunStrategyId / syncStrategyRenameMap / router.replace 本地改名链
      // （登记表 uuid 无此语义，见 loadUnifiedStrategy 注）。stem 模式旧链逐字保留于下。
      if (this.isUnified) {
        this.renaming = true;
        try {
          const res = await renameUnified(fromId, toId);
          const payload = res && typeof res === 'object' ? res : {};
          const warningText = String(payload.warning || payload.message || '').trim();
          // uuid 不变（strategyId 保持路由值），只同步本地 name 显示（登记表 name 列）
          this.strategyName = toId;
          this.closeRenameModal(true);
          const successMessage = warningText
            ? `修改成功：策略名称已更新为 ${toId}（${warningText}）`
            : `修改成功：策略名称已更新为 ${toId}`;
          this.showMessage(successMessage);
        } catch (error) {
          this.showMessage(this.getErrorMessage(error, '策略名称修改失败'), 'error');
        } finally {
          this.renaming = false;
        }
        return;
      }

      this.renaming = true;
      try {
        let cleanupWarning = '';
        const renameRes = await renameStrategy(fromId, toId, {
          code: this.code || undefined
        });
        const payload = renameRes?.data && typeof renameRes.data === 'object' ? renameRes.data : renameRes;
        if (payload && typeof payload === 'object') {
          const warningText = String(payload.warning || payload.message || '').trim();
          if (warningText) {
            cleanupWarning = warningText;
          }
        }

        await syncStrategyRenameMap();
        renameLocalStrategyId(fromId, toId);
        renameBacktestRunStrategyId(fromId, toId);
        this.strategyId = toId;
        if (this.lastRunId) {
          upsertBacktestRunSummary(this.lastRunId, { strategyId: toId });
        }
        this.closeRenameModal(true);
        this.$router.replace({ name: 'strategy-edit', params: { id: toId } });
        const successMessage = cleanupWarning
          ? `修改成功：策略名称已更新为 ${toId}（${cleanupWarning}）`
          : `修改成功：策略名称已更新为 ${toId}`;
        this.showMessage(successMessage);
      } catch (error) {
        this.showMessage(this.getErrorMessage(error, '策略名称修改失败'), 'error');
      } finally {
        this.renaming = false;
      }
    },
    handleSave() {
      const id = this.normalizeStrategyId(this.strategyId);
      if (!id) {
        this.showMessage('缺少策略 ID', 'error');
        return;
      }
      // [白名单·新增] 统一错误态锁：加载失败不开保存确认（confirmSave 内另有同语义兜底；
      // stem 模式 loadError 恒 '' → 守卫不触发）
      if (this.loadError) {
        this.showMessage('策略未加载成功，无法保存', 'error');
        return;
      }
      this.showSaveConfirm = true;
    },
    closeSaveConfirm() {
      if (this.saving) {
        return;
      }
      this.showSaveConfirm = false;
    },
    async confirmSave() {
      const id = this.normalizeStrategyId(this.strategyId);
      if (!id) return;
      // [白名单·新增] 统一错误态锁：加载失败禁保存（防以空 code 覆盖登记表源码；
      // stem 模式 loadError 恒 '' → 守卫不触发，行为逐字保留）
      if (this.loadError) {
        this.showMessage('策略未加载成功，无法保存', 'error');
        return;
      }
      this.saving = true;
      try {
        let successMessage = '保存成功';
        if (this.adapterInfo) {
          // [白名单·统一模式分支] POST /api/strategies/<uuid>/code → adapter.save_code。
          // workspace 链引擎重判（engine_recheck）回写登记表 → 引擎徽同步回显（spec §1）；
          // jq 链写新版本（version 回执回显）。本地改名链 mergeLocalStrategyId 属 stem
          // 语义，uuid 模式不经。
          const res = await saveUnifiedCode(id, this.code || '');
          const payload = unwrapDataPayload(res) || {};
          const recheck = payload.engine_recheck && typeof payload.engine_recheck === 'object'
            ? payload.engine_recheck
            : null;
          const recheckedEngine = recheck && typeof recheck.engine === 'string' ? recheck.engine : '';
          if (recheckedEngine && recheckedEngine !== this.engineBadge) {
            this.adapterInfo = { ...this.adapterInfo, engine: recheckedEngine };
            successMessage = `保存成功，引擎重判：${recheckedEngine}`;
          } else if (payload.version !== undefined && payload.version !== null && payload.version !== '') {
            successMessage = `保存成功（版本 v${payload.version}）`;
          }
        } else {
          await saveStrategy(id, this.code || '');
          mergeLocalStrategyId(id);
        }
        this.savedCode = this.code;
        const savedNow = new Date();
        this.savedAt = `${String(savedNow.getHours()).padStart(2, '0')}:${String(savedNow.getMinutes()).padStart(2, '0')}`;
        this.showSaveConfirm = false;
        this.showMessage(successMessage);
      } catch (error) {
        this.showMessage(this.getErrorMessage(error, '保存失败'), 'error');
      } finally {
        this.saving = false;
      }
    },
    async handleCompile() {
      const id = this.normalizeStrategyId(this.strategyId);
      if (!id) {
        this.showMessage('缺少策略 ID', 'error');
        return;
      }
      // [白名单·新增] 统一错误态锁：加载失败禁编译（防拿空 code 出误导性 FAIL 结论；
      // stem 模式 loadError 恒 '' → 守卫不触发）
      if (this.loadError) {
        this.showMessage('策略未加载成功，无法编译', 'error');
        return;
      }

      this.outputText = '';
      this.compiling = true;
      // 开编译即复位旧状态片：本次针对的已是改后的代码，旧 ok/fail 结论不再成立
      this.compileState = '';
      try {
        // [白名单·统一模式分支] adapter 在 → POST /api/strategies/<uuid>/compile
        // （jq 链 compile_check 由后端处理假依赖剔除，spec §1）；响应整形两链共用
        // normalizeCompilePayload，下方输出/状态片逻辑零改动。
        const data = this.adapterInfo
          ? await compileUnified(id, this.code || '')
          : await compileStrategy(id, { code: this.code || '' });
        const result = normalizeCompilePayload(data);
        const now = new Date().toLocaleString('zh-CN', { hour12: false });

        const diagnosticsText = this.formatDiagnostics(result.diagnostics);
        const section = [
          `[${now}] 编译调试：${id}`,
          `结果：${result.ok ? 'OK' : 'FAILED'}`,
          '',
          'STDOUT:',
          result.stdout || '(空)',
          '',
          'STDERR:',
          result.stderr || '(空)',
          '',
          'DIAGNOSTICS:',
          diagnosticsText
        ].join('\n');
        this.appendOutput(section);

        const hasDiagnostics = Array.isArray(result.diagnostics) && result.diagnostics.length > 0;
        if (!result.ok || result.stderr || hasDiagnostics) {
          this.compileState = 'fail';
          this.showMessage('编译完成，发现问题，请查看输出', 'error');
        } else {
          this.compileState = 'ok';
          this.showMessage('编译调试成功');
        }
      } catch (error) {
        this.compileState = 'fail';
        const status = error && error.response && error.response.status;
        const now = new Date().toLocaleString('zh-CN', { hour12: false });
        const responseData = error && error.response ? error.response.data : null;
        const parsed = normalizeCompilePayload(responseData);
        const diagnosticsText = this.formatDiagnostics(parsed.diagnostics);
        const errorMessage = this.getErrorMessage(error, '编译调试失败');
        const section = [
          `[${now}] 编译调试：${id}`,
          '结果：FAILED',
          `HTTP状态：${Number.isFinite(status) ? status : 'N/A'}`,
          '',
          'ERROR:',
          errorMessage || '(空)',
          '',
          'STDOUT:',
          parsed.stdout || '(空)',
          '',
          'STDERR:',
          parsed.stderr || '(空)',
          '',
          'DIAGNOSTICS:',
          diagnosticsText
        ].join('\n');
        this.appendOutput(section);
        // 编译端点已实现（POST /strategies/<id>/compile，只会回 400/403/409），
        // 失败一律展示通用错误信息
        this.showMessage(errorMessage, 'error');
      } finally {
        this.compiling = false;
      }
    },
    clearOutput() {
      this.outputText = '';
    },
    async fetchLatestLog() {
      if (!this.lastRunId) {
        return;
      }
      this.loadingLog = true;
      try {
        const data = await getLog(this.lastRunId);
        const text = (data && (data.log || data.data || data.text)) || data;
        this.outputText = typeof text === 'string' ? text : JSON.stringify(text, null, 2);
      } catch (error) {
        this.showMessage(this.getErrorMessage(error, '获取日志失败'), 'error');
      } finally {
        this.loadingLog = false;
      }
    },
    async startBacktest(params) {
      const id = this.normalizeStrategyId(this.strategyId);
      if (!id) {
        return;
      }

      this.starting = true;
      try {
        const payload = {
          strategy_id: id,
          ...params
        };
        const data = await runBacktest(payload);
        const jobId = data && (data.job_id || data.jobId);
        if (!jobId) {
          throw new Error('回测任务返回缺少 job_id');
        }

        this.lastRunId = String(jobId);
        this.defaultParams = { ...params };
        this.outputText = `回测任务已提交：${jobId}\n`;

        upsertBacktestRunSummary(String(jobId), {
          strategyId: id,
          params: { ...params }
        });

        this.showParam = false;
        this.$router.push({ name: 'backtest-result', params: { runId: String(jobId) } });
      } catch (error) {
        this.showMessage(this.getErrorMessage(error, '回测启动失败'), 'error');
      } finally {
        this.starting = false;
      }
    },
    // [白名单·新方法] 运行入口分派（CommandBar @run）：adapter.param_schema 非空 →
    // schema 驱动弹窗（表单值以 schema default 初始化）；否则回落既有 BacktestParamModal
    // （stem 模式 adapterInfo=null 恒走此路，行为逐字保留）
    openRunParam() {
      const schema = this.unifiedParamSchema;
      if (schema.length) {
        this.unifiedParamWarning = '';
        const form = {};
        schema.forEach((field) => {
          form[field.key] = field.defaultValue;
        });
        this.unifiedParamForm = form;
        this.showUnifiedParam = true;
      } else {
        this.showParam = true;
      }
    },
    closeUnifiedParam() {
      // 提交中不让关（与 closeSaveConfirm 同语义）
      if (this.starting) {
        return;
      }
      this.showUnifiedParam = false;
      this.unifiedParamWarning = '';
    },
    // param_schema → 表单元数据（契约宽容：key|name / label / type / default / options / hint / required）。
    // 通用渲染器只认 date/number/select 三类（当前两 adapter 契约全覆盖）；
    // 未知类型降级 text 输入——新增引擎扩类只改这里，零 engine 字面量（spec 红线）
    normalizeParamSchema(schema) {
      if (!Array.isArray(schema)) {
        return [];
      }
      return schema.map((item) => {
        const field = item && typeof item === 'object' ? item : {};
        const key = String(field.key || field.name || '').trim();
        if (!key) {
          return null;
        }
        // options 词表整形：字符串数组 ['1d'] 与对象数组 [{value,label}] 都吃
        const options = Array.isArray(field.options)
          ? field.options.map((opt) => {
            if (opt && typeof opt === 'object') {
              return {
                value: String(opt.value !== undefined && opt.value !== null ? opt.value : ''),
                label: String(opt.label !== undefined && opt.label !== null ? opt.label : (opt.value !== undefined && opt.value !== null ? opt.value : ''))
              };
            }
            return { value: String(opt), label: String(opt) };
          }).filter((opt) => opt.value !== '')
          : [];
        const rawType = String(field.type || 'text').toLowerCase();
        const recognized = ['date', 'number', 'select'].includes(rawType) ? rawType : 'text';
        // [白名单·M3 词表] options 非空 → select 控件：后端 frequency type:'string'+options
        // 词表即下拉选择义（不再降自由文本框）；字符串 ['1d'] 与对象 [{value,label}] 都吃。
        // 显式 date/number 类型识别不变（各有专属输入控件，不被 options 劫持）；type 识别
        // （date/number/select 透传、其余降 text）对无 options 字段逐字保留。
        const type = (options.length && recognized !== 'date' && recognized !== 'number')
          ? 'select'
          : recognized;
        const hasDefault = field.default !== undefined && field.default !== null;
        // hint 原样透传后端字符串（String 化后 trim，缺省 ''）——渲染器零自造文案（spec 红线）
        const hintText = field.hint === undefined || field.hint === null ? '' : String(field.hint).trim();
        // required 宽容判定：仅严格 true 或字符串 'true' 算必填，0/'false' 等一律 false
        const required = field.required === true || field.required === 'true';
        return {
          key,
          label: String(field.label || key),
          type,
          defaultValue: hasDefault ? String(field.default) : '',
          options,
          hint: hintText,
          required
        };
      }).filter(Boolean);
    },
    confirmUnifiedRun() {
      // 通用提交整形：required 前置必填拦截（排在 number 校验前——否则 number 空值先
      // continue 掉，必填永远漏网）、number 空值不提交（后端缺省接管）、非数字即警告拦截；
      // 其余类型 trim 后原样上送（键名 = schema key，零引擎字面量）
      const params = {};
      for (const field of this.unifiedParamSchema) {
        const raw = this.unifiedParamForm[field.key];
        const text = String(raw === undefined || raw === null ? '' : raw).trim();
        if (field.required && text === '') {
          this.unifiedParamWarning = `参数「${field.label}」为必填`;
          return;
        }
        if (field.type === 'number') {
          if (text === '') {
            continue;
          }
          const num = Number(text);
          if (!Number.isFinite(num)) {
            this.unifiedParamWarning = `参数「${field.label}」需为数字`;
            return;
          }
          params[field.key] = num;
        } else if (text !== '') {
          params[field.key] = text;
        }
      }
      this.unifiedParamWarning = '';
      this.startUnifiedRun(params);
    },
    // [白名单·新方法] 统一模式运行：POST /api/strategies/<uuid>/run → 统一回执
    // {mode, job_id, report_path, progress_path, cancellable}（spec §1）。跳转以回执为准：
    // report_path 即目标（/reports/:source/:id 现路由两链通用；不经
    // /backtest/result/:runId 重定向壳——job 链语义等价但回执优先）。
    // 409 = jq 语料链批量在跑原样透传 → toast 明示「批量队列繁忙」。
    // mode==='batch' 且 job_id=null（2s 限时等待超时降级，批量已真实启动）= 非错误路径：
    // 成功类 toast、留驻本页（详见下方 !jobId 分支）。
    async startUnifiedRun(params) {
      const id = this.normalizeStrategyId(this.strategyId);
      if (!id) {
        return;
      }
      this.starting = true;
      try {
        const payload = unwrapDataPayload(await runUnified(id, params));
        const receipt = payload && typeof payload === 'object' ? payload : {};
        const mode = String(receipt.mode || receipt.runMode || '');
        const jobId = String(receipt.job_id || receipt.jobId || '');
        if (!jobId) {
          // batch 链 2s 限时等待超时降级：批量已真实提交队列，回执 job_id/report_path
          // 为 null（strategies_engines JqCorpusAdapter.submit_run 降级记档）——非错误
          // 路径：成功类 toast 告知进度可在批量页查看，留驻本页（不跳报告、不判死）。
          // 服务端 message 优先，缺失落默认文案。
          if (mode === 'batch') {
            const batchMsg = typeof receipt.message === 'string' && receipt.message.trim()
              ? receipt.message.trim()
              : '已提交批量队列，进度可在批量页查看';
            this.defaultParams = { ...params };
            this.showUnifiedParam = false;
            this.showMessage(batchMsg);
            // [白名单·新方法] progress_path 非空字符串 = 后端明示本轮队列进度可查 →
            // 启动跟踪条（此前该回执字段无人消费，用户提交后无处看队列进度）。
            // 缺失/非字符串/空串 → 不启动，本分支行为与改动前逐字相同（只 toast）。
            if (typeof receipt.progress_path === 'string' && receipt.progress_path.trim()) {
              this.startBatchTrack(id);
            }
            return;
          }
          // job 链（或 mode 缺失）缺 job_id = 回执不完整，维持判死
          throw new Error('运行回执缺少 job_id');
        }

        this.lastRunId = jobId;
        this.defaultParams = { ...params };
        this.lastRunCancellable = receipt.cancellable === true;
        this.outputText = `回测任务已提交：${jobId}\n`;

        upsertBacktestRunSummary(jobId, {
          strategyId: id,
          params: { ...params }
        });

        this.showUnifiedParam = false;
        const reportPath = typeof receipt.report_path === 'string' ? receipt.report_path.trim() : '';
        if (reportPath) {
          this.$router.push(reportPath);
        }
        // 无 report_path → 留驻本页（cancellable 时面板出现取消任务钮）
      } catch (error) {
        const status = error && (error.status || (error.response && error.response.status));
        if (status === 409) {
          this.showMessage(this.getErrorMessage(error, '批量队列繁忙，请稍后再试'), 'error');
        } else {
          this.showMessage(this.getErrorMessage(error, '回测启动失败'), 'error');
        }
      } finally {
        this.starting = false;
      }
    },
    // [白名单·新方法] 启动降级 batch 回执的队列跟踪：3s 轮询（与全站 AUTO·3s 一致），
    // 首包立即取一次避免 3s 空窗。重入防护：已有定时器直接 return（防重复提交叠第二条链）。
    // 跟踪态收口在 batchTrack 单对象；progress_path 只作开关，请求一律走 getProgress()。
    startBatchTrack(submittedId) {
      if (this.batchTrackTimer) {
        return;
      }
      this.batchTrack = {
        path: true,
        progress: null,
        failedTimes: 0,
        ended: false,
        unavailable: false,
        stoppedByUser: false,
        hitLimit: false,
        startedAt: Date.now(),
        strategyId: String(submittedId || '')
      };
      this.tickBatchTrack();
      this.batchTrackTimer = setInterval(() => {
        this.tickBatchTrack();
      }, 3000);
    },
    // [白名单·新方法] 单次跟踪取数：成功 → 更新快照 + 失败计数清零 + 队列停跑转「已结束」
    // （停轮询、保最后一次计数）；失败 → 连续计数，满 3 次停轮询转「进度暂不可查」
    // （禁静默重试到永远、禁留假百分比）。载荷缺 progress 对象视同取数失败（契约防御）。
    // 累计跟踪 20 分钟上限 → 自动停并写明「已停止自动跟踪」。
    async tickBatchTrack() {
      const track = this.batchTrack;
      if (!track || track.ended || track.unavailable || track.stoppedByUser || track.hitLimit) {
        return;
      }
      if (Date.now() - track.startedAt >= 20 * 60 * 1000) {
        this.stopBatchTrackTimer();
        track.hitLimit = true;
        return;
      }
      try {
        const payload = await getProgress();
        const progress = payload && payload.progress && typeof payload.progress === 'object'
          ? payload.progress
          : null;
        if (!progress) {
          throw new Error('batch progress payload missing');
        }
        if (!this.batchTrack) {
          return;
        }
        this.batchTrack.progress = progress;
        this.batchTrack.failedTimes = 0;
        // 队列停跑 = 批量页 progressRunning 逐字口径的双假（batch_running || status==='running'）
        if (!(progress.batch_running || progress.status === 'running')) {
          this.stopBatchTrackTimer();
          this.batchTrack.ended = true;
        }
      } catch (error) {
        if (!this.batchTrack) {
          return;
        }
        this.batchTrack.failedTimes += 1;
        if (this.batchTrack.failedTimes >= 3) {
          this.stopBatchTrackTimer();
          this.batchTrack.unavailable = true;
        }
      }
    },
    // [白名单·新方法] 跟踪定时器统一收口点（重入防护/队列停跑/连续失败/手动停/
    // 20 分钟上限/unmount 全部走此方法清定时器，防句柄残留）
    stopBatchTrackTimer() {
      if (this.batchTrackTimer) {
        clearInterval(this.batchTrackTimer);
        this.batchTrackTimer = null;
      }
    },
    // [白名单·新方法] 手动停止跟踪：清定时器 + 标记 stoppedByUser——快照保留可看，
    // 标题转「已停止跟踪」，此后无任何自动重启路径（唯一启动点 = 降级回执分支）
    stopBatchTracking() {
      this.stopBatchTrackTimer();
      if (this.batchTrack) {
        this.batchTrack.stoppedByUser = true;
      }
    },
    // [白名单·新方法] 取消任务（仅统一回执 cancellable=true 渲染的钮可达）：
    // 后端 runner.request_job_cancel 内部实现已在、HTTP 面待暴露——未暴露时
    // 404 由 toast 原样呈现（诚实失败，见 api/runs.js cancelJob 注）
    async cancelLastRun() {
      if (!this.lastRunId || this.cancelling) {
        return;
      }
      this.cancelling = true;
      try {
        await cancelJob(this.lastRunId);
        this.lastRunCancellable = false;
        this.showMessage('已请求取消任务');
      } catch (error) {
        this.showMessage(this.getErrorMessage(error, '取消任务失败'), 'error');
      } finally {
        this.cancelling = false;
      }
    },
    onSaveKeydown(e) {
      if (!((e.metaKey || e.ctrlKey) && String(e.key || '').toLowerCase() === 's')) return;
      e.preventDefault();
      // 长按自动重复、Option/Alt 组合（避开 IDE「另存全部」类键位）、中文 IME 组合期不该误触（先例：App.vue CommandPalette）
      if (e.repeat || e.altKey || e.isComposing) return;
      // 弹窗态不抢 ⌘S：保存确认/改名/运行参数（含统一 schema 弹窗）开着时让位各自流程，防叠加第二层保存流
      if (this.showSaveConfirm || this.showRenameModal || this.showParam || this.showUnifiedParam) return;
      if (!this.strategyId || this.saving) return;
      this.handleSave();
    }
  },
  mounted() {
    window.addEventListener('keydown', this.onSaveKeydown);
    // 截止提示为可选信息：拉取失败/无标记静默降级，不阻塞工作台（既有钩子内追加）
    axiosInstance
      .get('/api/system/bundle-cutoff', { timeout: 5000 })
      .then((res) => {
        this.bundleCutoff = (res.data && res.data.cutoff) || null;
      })
      .catch(() => {
        this.bundleCutoff = null;
      });
  },
  beforeUnmount() {
    window.removeEventListener('keydown', this.onSaveKeydown);
    if (this.toastTimer) {
      clearTimeout(this.toastTimer);
      this.toastTimer = null;
    }
    // [白名单·新方法] 跟踪条定时器随组件卸载收口（既有钩子内追加，不新开钩子）
    this.stopBatchTrackTimer();
  }
};
</script>

<style scoped>
.editor-page {
  display: flex;
  flex-direction: column;
  gap: 0;
  /* B · 全出血（二轮范式重排）：负 margin 吃掉 .app-main 壳层 16px 留白，工作台抵达屏幕边缘；
     命令条/状态栏自带 16px 横向 padding 保证文字不贴屏。≤900px 壳层留白变 sp-2，负 margin 随之切换 */
  margin: calc(var(--sp-3) * -1);
  /* D · 撑高链 1/2：grow 占满视口余量；shrink=0 使矮视口退化为自然页面滚动，
     而非被压到内容高以下导致状态栏叠压（min-height:0 防 flex 最小内容钳制） */
  flex: 1 0 auto;
  min-height: 0;
}

/* B/D · 工作区：gap 0 + 右栏 2px rule 硬分栏；撑高链 2/2（grow 占满、shrink 0 防叠压） */
.content {
  display: grid;
  grid-template-columns: 1fr auto;
  gap: 0;
  align-items: stretch;
  flex: 1 0 auto;
  min-height: 0;
}

.left {
  min-width: 0;
  display: flex;
  flex-direction: column;
}

/* 编辑器与全出血融为一体（组件文件零改动，仅页面 :deep）：去自带边框/圆角——
   分栏由命令条下沿 2px、.right 左 2px、状态栏上沿 1px 承接，全页无双框；
   焦点提示以 inset box-shadow 承接组件 focus-within 边框语义（border 已 none） */
.left :deep(.python-editor) {
  flex: 1;
  display: flex;
  flex-direction: column;
  border: none;
  border-radius: 0;
}
.left :deep(.python-editor:focus-within) {
  box-shadow: inset 0 0 0 1px var(--accent);
}
/* D · 撑高链 3/3：editor-main 占满编辑器高度；textarea 在组件内 height:100% 语义随
   editor-stack 打通，行号列随 flex stretch 同步（滚动由组件内 syncScroll 负责） */
.left :deep(.editor-main) {
  flex: 1;
}

.right {
  align-self: stretch;
  /* 硬分栏：与命令条 2px rule 同一条正典线（对齐 RunReport 单条 rule 语法） */
  border-left: 2px solid var(--rule);
  display: flex;
  min-width: 0;
}
/* 右栏面板去壳：贴分栏线/上下的边框与圆角归零，避免与 2px 线、状态栏线成双框；
   splitter 拖拽柄（left:-6px）恰落在 2px 分栏线上作调宽热区 */
.right :deep(.wrap) {
  border-left: none;
  border-right: none;
  border-top: none;
  border-bottom: none;
  border-radius: 0;
}
/* Wave B 装配修复（高度链）：ResizableSidePanel 的 .content 默认块级流，ConsolePanel 作为块级
   子元素会塌缩为内容高——其 log（组件自带 flex:1/overflow:auto）拿不到拉伸容器；
   将 .content 改 flex 列 + console-panel flex:1 接回撑高链（组件文件零改动，页面 :deep 完成） */
.right :deep(.content) {
  display: flex;
  flex-direction: column;
}
.right :deep(.console-panel) {
  flex: 1;
}

.mono {
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, 'Liberation Mono', monospace;
}

/* 按钮族（正典转录） */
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

/* 面板标题条（样板裁定）：向 eyebrow 小字正典靠拢——mono/11px/.18em，
   基线对齐令 run-chip 与文字同线；色保 ink（surface-2 底上 ink-3 贴 AA 线，不降档） */
.panel-title {
  display: flex;
  align-items: baseline;
  gap: var(--sp-2);
  font-family: var(--font-mono);
  font-size: 11px;
  letter-spacing: 0.18em;
  color: var(--ink);
}

.run-chip {
  background: var(--surface-2);
  border: 1px solid var(--hairline);
  color: var(--ink-2);
  padding: 2px 8px;
  border-radius: var(--radius-ctl);
  font-size: 12px;
  font-weight: 800;
  /* 复位父级 eyebrow 的 .18em 字距——run ID 数字拉长不可读 */
  letter-spacing: normal;
}

.dialog-overlay {
  position: fixed;
  inset: 0;
  z-index: 10010;
  background: var(--overlay);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 16px;
}

.dialog {
  width: min(460px, 100%);
  background: var(--surface);
  border: 1px solid var(--hairline);
  border-radius: var(--radius-ctl);
  overflow: hidden;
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
  width: 32px;
  height: 32px;
  border-radius: var(--radius-ctl);
  cursor: pointer;
  font-size: 18px;
  line-height: 1;
  color: var(--ink);
}

.dialog-body {
  padding: 14px;
  color: var(--ink);
  font-size: 13px;
}

.dialog-body p {
  margin: 0;
}

.dialog-label {
  display: block;
  margin-bottom: 8px;
  color: var(--ink);
  font-size: 13px;
  font-weight: 700;
}

.text-input {
  width: 100%;
  border: 1.5px solid var(--hairline);
  border-radius: var(--radius-ctl);
  padding: 10px 14px;
  font-size: 14px;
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

.dialog-tip {
  margin-top: 8px;
  color: var(--ink-3);
  font-size: 12px;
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

.toast {
  position: fixed;
  right: 20px;
  bottom: 20px;
  padding: 12px 16px;
  border-radius: var(--radius-ctl);
  font-size: 13px;
  font-weight: 400;
  z-index: 10020;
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

.toast-leave-to {
  transform: translateY(-10px) scale(0.95);
  opacity: 0;
}

.loading-placeholder {
  display: flex;
  flex: 1;
  align-items: center;
  justify-content: center;
  min-height: 560px;
  color: var(--ink-2);
  font-size: 14px;
}

/* 统一模式加载显式错误态（spec §2：错误文案 + 重试 + 返回，禁静默模板回落）——
   与 loading-placeholder 同构居中，标题 ink/正文 ink-2，动作钮复用 btn 族 */
.load-error {
  display: flex;
  flex: 1;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: var(--sp-2);
  min-height: 560px;
  padding: var(--sp-3);
  text-align: center;
}

.load-error-title {
  margin: 0;
  font-size: 15px;
  font-weight: 700;
  color: var(--danger);
}

.load-error-message {
  margin: 0;
  max-width: 520px;
  color: var(--ink-2);
  font-size: 13px;
  word-break: break-word;
}

.load-error-actions {
  display: flex;
  gap: var(--sp-2);
  margin-top: var(--sp-2);
}

/* 取消任务钮（面板标题条，run 回执 cancellable 门控）：quiet 语法降档，
   hover 转 danger（取消是破坏性动作的诚实预告） */
.run-cancel {
  border: 1px solid var(--hairline);
  background: transparent;
  color: var(--ink-2);
  padding: 2px 8px;
  border-radius: var(--radius-ctl);
  cursor: pointer;
  font-size: 11px;
  font-weight: 600;
  transition: border-color 0.15s ease, color 0.15s ease;
}

.run-cancel:hover:not(:disabled) {
  border-color: var(--danger);
  color: var(--danger);
}

.run-cancel:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

/* schema 驱动参数弹窗表单区：单列字段流（字段数随 param_schema 变动，
   不假设两列栅格）；警示行复用 danger 失败色（§12.4 禁绿） */
.param-grid {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.param-field {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.param-field label {
  font-size: 12px;
  color: var(--ink-2);
  font-weight: 500;
}

/* 必填标记走 danger 失败色（tokens 既有）；hint 小字走次级墨色 + body 字号令牌（禁裸 hex/px） */
.param-required {
  color: var(--danger);
  margin-left: var(--sp-1);
}

.param-hint {
  font-size: var(--fs-body);
  color: var(--ink-3);
}

.dialog-warning {
  margin-top: 10px;
  color: var(--danger);
  font-size: 12px;
  font-weight: 700;
}

.cutoff-note {
  margin-top: 10px;
  font-size: 12px;
  color: var(--ink-3);
}

.cutoff-warn {
  margin-top: 4px;
  color: var(--danger);
  font-weight: 700;
}

/* ≤980px：分栏退化为纵向堆叠——右栏分栏线由 border-left 转 border-top（不重叠、仍单线） */
@media (max-width: 980px) {
  .content {
    grid-template-columns: 1fr;
  }

  .right {
    border-left: none;
    border-top: 2px solid var(--rule);
  }
}

/* ≤900px：负 margin 与 .app-main 壳层留白档位同步（sp-3 → sp-2） */
@media (max-width: 900px) {
  .editor-page {
    margin: calc(var(--sp-2) * -1);
  }
}

/* ---- [白名单·新方法] 降级 batch 回执跟踪条（呈现语法照批量页 3C 冻结的
 .progress-panel/.progress-head/.progress-bar/.progress-fill；字号一律 --fs-* 令牌、
 禁裸 hex/!important；仅 --hairline/--surface/--surface-2/--accent/--radius-ctl/
 --ink-2/--ink-3/--sp-* 既有令牌。页面根全出血 → 横向 padding 对齐 CommandBar 的 16px，
 不新增 max-width/margin auto；flex 直接子项 width:100%+min-width:0 防最小内容钳制） ---- */
.batch-track {
  width: 100%;
  min-width: 0;
  box-sizing: border-box;
  padding: var(--sp-2) var(--sp-3);
  display: flex;
  flex-direction: column;
}

.batch-track .progress-panel {
  border: 1px solid var(--hairline);
  background: var(--surface-2);
  border-radius: var(--radius-ctl);
  padding: 10px 14px;
  display: flex;
  flex-direction: column;
  gap: var(--sp-2);
}

.batch-track .progress-head {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  font-size: var(--fs-body);
}

.batch-track .meta {
  font-size: var(--fs-meta);
  color: var(--ink-2);
  margin: 0;
}

.batch-track .meta.right {
  margin-left: auto;
}

.batch-track .batch-track-note {
  color: var(--ink-3);
}

/* 进度条高度/边距为光学值（px 允许），色板全走既有令牌 */
.batch-track .progress-bar {
  height: 8px;
  background: var(--surface);
  border: 1px solid var(--hairline);
  border-radius: var(--radius-ctl);
  overflow: hidden;
}

.batch-track .progress-fill {
  height: 100%;
  background: var(--accent);
  transition: width 0.5s ease;
}

.batch-track .batch-track-foot {
  display: flex;
  align-items: baseline;
  gap: var(--sp-3);
  flex-wrap: wrap;
}

/* 操作靠右（全站页头/条右的既有归属），交代语靠左——不再各占一行 */
.batch-track .batch-track-actions {
  display: flex;
  gap: var(--sp-2);
  margin-left: auto;
}
</style>
