/* StrategyEditor 统一模式 mount spec（T4，docs/archive/plans/2026-12-19-unified-strategy-subsystem.md §1/§2）。
   全部 API 走 vi.mock——不依赖后端在跑。覆盖：uuid 模式 load 走新端点、加载失败显式错误态
   （禁 DEFAULT_TEMPLATE 静默回落）、引擎徽渲染、can_rename 隐藏改名钮、409 toast、
   schema 驱动参数弹窗、report_path 回执跳转、cancellable 取消钮、history_view 目标、
   save/compile 统一端点分派 + stem 旧链回归（含 404 模板回落仅存 stem）。 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { mount, flushPromises } from '@vue/test-utils';
import StrategyEditor from '@/pages/StrategyEditor.vue';
import { getUnified, listStrategies, saveUnifiedCode, compileUnified, runUnified, renameUnified } from '@/api/strategies';
import { compileStrategy, getStrategy, renameStrategy, saveStrategy } from '@/api/strategyFiles';
import { cancelJob } from '@/api/runs';
import { getProgress } from '@/api/batch';
import axiosInstance from '@/utils/axios';

vi.mock('@/api/strategies', () => ({
  getUnified: vi.fn(),
  listStrategies: vi.fn(),
  saveUnifiedCode: vi.fn(),
  compileUnified: vi.fn(),
  runUnified: vi.fn(),
  renameUnified: vi.fn()
}));
vi.mock('@/api/strategyFiles', () => ({
  getStrategy: vi.fn(),
  saveStrategy: vi.fn(),
  renameStrategy: vi.fn(),
  compileStrategy: vi.fn(),
  // strategyRenameMap.js 的具名依赖（test 环境 syncStrategyRenameMap 短路不触发，仅为 import 安全）
  fetchStrategyRenameMap: vi.fn()
}));
vi.mock('@/api/runs', () => ({
  runBacktest: vi.fn(),
  getLog: vi.fn(),
  cancelJob: vi.fn()
}));
// [白名单·新增用例] 跟踪条唯一进度来源 mock（vi.mock 提升，须与既有 mock 同置文件顶层；
// 本页依赖链不触 @/api/batch 其余导出，只挂 getProgress，不改既有 mock 的既有导出）
vi.mock('@/api/batch', () => ({
  getProgress: vi.fn()
}));
// [白名单·新增用例] 运行参数弹窗截止提示为本页 @/utils/axios 唯一消费者；
// vi.mock 提升须与既有 mock 同置文件顶层，默认实现由各 beforeEach 给出
vi.mock('@/utils/axios', () => ({
  default: { get: vi.fn(), post: vi.fn(), delete: vi.fn(), put: vi.fn() }
}));

// 登记表 uuid = uuid4().hex（32 位 hex 无连字符，registry.py:121）——isUnified 分派判据
const UUID = 'a1b2c3d4e5f60718293a4b5c6d7e8f90';
const STEM_ID = 'demo-ma-cross';
const ROUTER_LINK_STUB = { props: ['to'], template: '<a :href="to"><slot /></a>' };

function adapterBlock(overrides = {}) {
  return {
    engine: 'rqalpha',
    param_schema: [
      { key: 'start_date', label: '开始日期', type: 'date', default: '2026-01-01' },
      { key: 'end_date', label: '结束日期', type: 'date', default: '2026-06-30' },
      { key: 'cash', label: '初始资金', type: 'number', default: 1000000 },
      {
        key: 'frequency',
        label: '频率',
        type: 'select',
        default: '1d',
        options: [
          { value: '1d', label: '日频（1d）' },
          { value: '1m', label: '分钟（1m）' }
        ]
      }
    ],
    capabilities: {
      can_rename: true,
      can_cancel_run: true,
      can_delete: true,
      // §5.4 收编切换后的后端契约形态：统一运行史中心上下文模式（带 query）
      history_view: `/backtest/history?strategy_id=${UUID}`,
      compile: true
    },
    ...overrides
  };
}

// 统一 GET 契约响应：{ok, strategy:{..., code, adapter?}}——adapter 默认挂行内，
// 顶层挂法另案测（页面两处都认）
function detailPayload(adapterOverrides = {}, strategyOverrides = {}) {
  return {
    ok: true,
    strategy: {
      id: UUID,
      name: 'my_alpha',
      engine: 'rqalpha',
      ref_type: 'workspace_file',
      ref_id: 'my_alpha',
      source: 'created',
      code: 'def init(context):\n    logger.info("hi")\n',
      adapter: adapterBlock(adapterOverrides),
      ...strategyOverrides
    }
  };
}

function httpError(status, data) {
  const err = new Error(`HTTP ${status}`);
  err.response = { status, data };
  return err;
}

const wrappers = [];

function mountEditor(id = UUID) {
  const push = vi.fn(() => Promise.resolve());
  const replace = vi.fn(() => Promise.resolve());
  const wrapper = mount(StrategyEditor, {
    global: {
      stubs: { 'router-link': ROUTER_LINK_STUB },
      mocks: {
        $route: { params: { id } },
        $router: { push, replace }
      }
    }
  });
  wrappers.push(wrapper);
  return { wrapper, push, replace };
}

function buttonByText(wrapper, text) {
  return wrapper.findAll('button').find((b) => b.text() === text);
}

async function clickText(wrapper, text) {
  const btn = buttonByText(wrapper, text);
  expect(btn, `button "${text}" not found`).toBeTruthy();
  await btn.trigger('click');
  await flushPromises();
}

describe('StrategyEditor 统一模式（登记表 uuid）', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    axiosInstance.get.mockResolvedValue({ data: { ok: true, cutoff: null } });
    getUnified.mockResolvedValue(detailPayload());
    getStrategy.mockResolvedValue({ code: '' });
    listStrategies.mockResolvedValue({ ok: true, items: [] });
    saveUnifiedCode.mockResolvedValue({ ok: true });
    compileUnified.mockResolvedValue({ ok: true, stdout: '', stderr: '' });
    runUnified.mockResolvedValue({ job_id: 'job-1', report_path: '/reports/job/job-1', progress_path: '/p.json', cancellable: true });
    cancelJob.mockResolvedValue({ ok: true });
    renameUnified.mockResolvedValue({ ok: true });
    renameStrategy.mockResolvedValue({ data: {} });
  });

  afterEach(() => {
    wrappers.splice(0).forEach((w) => w.unmount());
  });

  it('T波① 裸 stem 命中登记表：replace 到统一 uuid，不先走旧 stem 编辑器', async () => {
    listStrategies.mockResolvedValueOnce({
      ok: true,
      items: [{ id: UUID, ref_type: 'workspace_file', ref_id: STEM_ID, name: 'my_alpha' }]
    });
    const { wrapper, replace } = mountEditor(STEM_ID);
    await flushPromises();

    expect(listStrategies).toHaveBeenCalledWith(expect.objectContaining({
      ref_type: 'workspace_file',
      ref_id: STEM_ID,
      limit: 1
    }));
    expect(replace).toHaveBeenCalledWith({ name: 'strategy-edit', params: { id: UUID } });
    expect(getStrategy).not.toHaveBeenCalled();
    expect(wrapper.vm.strategyId).toBe(UUID);
  });

  it('T波① 裸 stem 未命中登记表：继续旧 stem 链，不误报 404', async () => {
    listStrategies.mockResolvedValueOnce({ ok: true, items: [] });
    getStrategy.mockResolvedValueOnce({ code: 'print("stem")' });
    const { wrapper, replace } = mountEditor(STEM_ID);
    await flushPromises();

    expect(listStrategies).toHaveBeenCalledTimes(1);
    expect(replace).not.toHaveBeenCalled();
    expect(getStrategy).toHaveBeenCalledWith(STEM_ID);
    expect(wrapper.vm.code).toContain('print');
  });

  it('uuid 模式 load 走新端点：getUnified(uuid)，旧 getStrategy 零调用，代码入编辑器', async () => {
    const { wrapper } = mountEditor();
    await flushPromises();

    expect(getUnified).toHaveBeenCalledTimes(1);
    expect(getUnified).toHaveBeenCalledWith(UUID);
    expect(getStrategy).not.toHaveBeenCalled();
    expect(wrapper.vm.code).toContain('logger.info');
    expect(wrapper.vm.adapterInfo).toBeTruthy();
    expect(wrapper.vm.adapterInfo.engine).toBe('rqalpha');
    // 成功路径无错误态、编辑器在场
    expect(wrapper.vm.loadError).toBe('');
    expect(wrapper.find('.python-editor').exists()).toBe(true);
  });

  it('adapter 块挂响应顶层同样被识别（契约位置宽容）', async () => {
    const payload = detailPayload();
    payload.adapter = payload.strategy.adapter;
    delete payload.strategy.adapter;
    getUnified.mockResolvedValue(payload);

    const { wrapper } = mountEditor();
    await flushPromises();
    expect(wrapper.vm.adapterInfo.engine).toBe('rqalpha');
    expect(wrapper.find('.cmd-engine').text()).toBe('rqalpha');
  });

  it('加载失败 = 显式错误态：文案+重试+返回钮；code 不回落 DEFAULT_TEMPLATE；编辑器不渲染', async () => {
    getUnified.mockRejectedValue(httpError(404, { ok: false, error: '策略不存在: x' }));
    const { wrapper } = mountEditor();
    await flushPromises();

    // 显式错误态（禁静默模板回落——spec §2 红线）
    expect(wrapper.vm.loadError).toContain('策略不存在');
    expect(wrapper.vm.code).toBe('');
    expect(wrapper.vm.code).not.toContain('rqalpha.api');
    expect(wrapper.find('.load-error').exists()).toBe(true);
    expect(wrapper.find('.python-editor').exists()).toBe(false);
    expect(wrapper.find('.load-error-title').text()).toBe('策略加载失败');
    expect(wrapper.find('.load-error-message').text()).toContain('策略不存在');

    // 重试 → 再次走新端点；成功后错误态清除、编辑器接管
    getUnified.mockResolvedValue(detailPayload());
    await clickText(wrapper, '重试');
    expect(getUnified).toHaveBeenCalledTimes(2);
    expect(wrapper.vm.loadError).toBe('');
    expect(wrapper.find('.load-error').exists()).toBe(false);
    expect(wrapper.find('.python-editor').exists()).toBe(true);
  });

  it('错误态返回钮 → 策略列表（goBack）', async () => {
    getUnified.mockRejectedValue(httpError(500, { ok: false, error: '服务器内部错误' }));
    const { wrapper, push } = mountEditor();
    await flushPromises();
    expect(wrapper.find('.load-error').exists()).toBe(true);
    await clickText(wrapper, '返回列表');
    expect(push).toHaveBeenCalledWith({ name: 'strategies' });
  });

  it('引擎徽渲染：adapter.engine 注入 CommandBar（jq 例）；stem 模式无徽', async () => {
    getUnified.mockResolvedValue(detailPayload({ engine: 'jq' }, { engine: 'jq' }));
    const { wrapper } = mountEditor();
    await flushPromises();
    const chip = wrapper.find('.cmd-engine');
    expect(chip.exists()).toBe(true);
    expect(chip.text()).toBe('jq');
  });

  it('can_rename=false 隐藏改名钮；true/缺省保持可见', async () => {
    getUnified.mockResolvedValue(detailPayload({
      capabilities: { can_rename: false, can_cancel_run: false, history_view: '/batch/strategies/42', compile: true }
    }));
    const hidden = mountEditor();
    await flushPromises();
    expect(buttonByText(hidden.wrapper, '修改策略名')).toBeFalsy();
    // 其余四钮仍在
    expect(buttonByText(hidden.wrapper, '历史回测')).toBeTruthy();
    expect(buttonByText(hidden.wrapper, '编译调试')).toBeTruthy();
    expect(buttonByText(hidden.wrapper, '保存')).toBeTruthy();
    expect(buttonByText(hidden.wrapper, '运行回测')).toBeTruthy();
    hidden.wrapper.unmount();
    wrappers.splice(wrappers.indexOf(hidden.wrapper), 1);

    getUnified.mockResolvedValue(detailPayload());
    const shown = mountEditor();
    await flushPromises();
    expect(buttonByText(shown.wrapper, '修改策略名')).toBeTruthy();
  });

  it('历史钮目标 = capabilities.history_view：统一形态 push 完整路径含 query（§5.4）；镜像形态原样透传', async () => {
    // 统一形态（rqalpha/jq 语料行）：带 ?strategy_id= query 的完整路径字符串
    // 直推——vue-router 解析 query（hash 历史下不丢失），非 {name} 对象式
    const unified = mountEditor();
    await flushPromises();
    await clickText(unified.wrapper, '历史回测');
    expect(unified.push).toHaveBeenCalledWith(`/backtest/history?strategy_id=${UUID}`);
    unified.wrapper.unmount();
    wrappers.splice(wrappers.indexOf(unified.wrapper), 1);

    // 镜像行例外形态（/batch/strategies/<ref_id>，无 query）：透传不破
    getUnified.mockResolvedValue(detailPayload({
      capabilities: { can_rename: false, history_view: '/batch/strategies/42', compile: true }
    }));
    const { wrapper, push } = mountEditor();
    await flushPromises();
    await clickText(wrapper, '历史回测');
    expect(push).toHaveBeenCalledWith('/batch/strategies/42');
  });

  it('运行参数弹窗按 param_schema 渲染：三类字段+缺省预填；confirm → runUnified 收整形参数', async () => {
    const { wrapper, push } = mountEditor();
    await flushPromises();

    await clickText(wrapper, '运行回测');
    // schema 弹窗（非旧 BacktestParamModal）
    const dialog = wrapper.findAll('.dialog-overlay').find((d) => d.find('.param-grid').exists());
    expect(dialog).toBeTruthy();
    const dateInputs = dialog.findAll('input[type="date"]');
    const numberInput = dialog.find('input[type="number"]');
    const select = dialog.find('select');
    expect(dateInputs).toHaveLength(2);
    expect(numberInput.exists()).toBe(true);
    expect(select.exists()).toBe(true);
    expect(select.findAll('option')).toHaveLength(2);
    // 缺省预填来自 param_schema default
    expect(wrapper.vm.unifiedParamForm.start_date).toBe('2026-01-01');
    expect(wrapper.vm.unifiedParamForm.end_date).toBe('2026-06-30');
    expect(wrapper.vm.unifiedParamForm.cash).toBe('1000000');
    expect(wrapper.vm.unifiedParamForm.frequency).toBe('1d');

    await clickText(wrapper, '开始回测');
    expect(runUnified).toHaveBeenCalledTimes(1);
    expect(runUnified).toHaveBeenCalledWith(UUID, {
      start_date: '2026-01-01',
      end_date: '2026-06-30',
      cash: 1000000,
      frequency: '1d'
    });
    // 回执驱动跳转：report_path 即目标（不经 backtest-result 重定向壳）
    expect(push).toHaveBeenCalledWith('/reports/job/job-1');
    expect(wrapper.vm.lastRunId).toBe('job-1');
    expect(wrapper.find('.run-chip').text()).toBe('job-1');
  });

  it('run 409（批量队列繁忙）：toast 明示；服务端消息优先、缺失时落兜底文案', async () => {
    runUnified.mockRejectedValue(httpError(409, { ok: false, error: '已有批次在跑' }));
    const first = mountEditor();
    await flushPromises();
    await clickText(first.wrapper, '运行回测');
    await clickText(first.wrapper, '开始回测');
    expect(first.wrapper.find('.toast').exists()).toBe(true);
    expect(first.wrapper.find('.toast').text()).toContain('已有批次在跑');
    expect(first.wrapper.find('.toast').classes()).toContain('error');
    first.wrapper.unmount();
    wrappers.splice(wrappers.indexOf(first.wrapper), 1);

    // 无响应体的 409（异常形态）→ 落兜底文案「批量队列繁忙」
    runUnified.mockRejectedValue({ response: { status: 409 } });
    const second = mountEditor();
    await flushPromises();
    await clickText(second.wrapper, '运行回测');
    await clickText(second.wrapper, '开始回测');
    expect(second.wrapper.find('.toast').text()).toContain('批量队列繁忙');
  });

  it('取消钮仅 cancellable：true 渲染并可调 cancelJob；false 不渲染；无 report_path 留驻本页', async () => {
    // cancellable=true + 有 report_path：测试环境路由不真跳，页面留驻 → 取消钮在场
    const { wrapper, push } = mountEditor();
    await flushPromises();
    await clickText(wrapper, '运行回测');
    await clickText(wrapper, '开始回测');
    expect(push).toHaveBeenCalledWith('/reports/job/job-1');
    const cancelBtn = buttonByText(wrapper, '取消任务');
    expect(cancelBtn).toBeTruthy();
    await cancelBtn.trigger('click');
    await flushPromises();
    expect(cancelJob).toHaveBeenCalledWith('job-1');
    expect(wrapper.vm.lastRunCancellable).toBe(false);
    expect(buttonByText(wrapper, '取消任务')).toBeFalsy();

    // cancellable=false → 钮不渲染（jq 链批量无单任务取消——诚实呈现）
    wrapper.unmount();
    wrappers.splice(wrappers.indexOf(wrapper), 1);
    runUnified.mockResolvedValue({ job_id: 'job-2', report_path: '/reports/batch/job-2', cancellable: false });
    const jq = mountEditor();
    await flushPromises();
    await clickText(jq.wrapper, '运行回测');
    await clickText(jq.wrapper, '开始回测');
    expect(buttonByText(jq.wrapper, '取消任务')).toBeFalsy();

    // 无 report_path → 不跳转、留驻（此时 cancellable=true 才有取消钮语义）
    jq.wrapper.unmount();
    wrappers.splice(wrappers.indexOf(jq.wrapper), 1);
    runUnified.mockResolvedValue({ job_id: 'job-3', report_path: '', cancellable: true });
    const stay = mountEditor();
    await flushPromises();
    await clickText(stay.wrapper, '运行回测');
    await clickText(stay.wrapper, '开始回测');
    expect(stay.push).not.toHaveBeenCalled();
    expect(stay.wrapper.vm.lastRunId).toBe('job-3');
    expect(stay.wrapper.vm.outputText).toContain('job-3');
    expect(buttonByText(stay.wrapper, '取消任务')).toBeTruthy();
  });

  it('保存走 saveUnifiedCode：成功回显 savedAt；engine_recheck 改判 → 引擎徽同步回显', async () => {
    saveUnifiedCode.mockResolvedValue({ ok: true, engine_recheck: { engine: 'jq' } });
    const { wrapper } = mountEditor();
    await flushPromises();

    wrapper.vm.code = 'from jqdata import *';
    await clickText(wrapper, '保存');
    expect(wrapper.vm.showSaveConfirm).toBe(true);
    await clickText(wrapper, '确认保存');

    expect(saveUnifiedCode).toHaveBeenCalledWith(UUID, 'from jqdata import *');
    expect(saveStrategy).not.toHaveBeenCalled();
    expect(wrapper.vm.savedCode).toBe('from jqdata import *');
    expect(wrapper.vm.savedAt).toBeTruthy();
    // 引擎重判回写 → 徽同步（rqalpha → jq）
    expect(wrapper.vm.adapterInfo.engine).toBe('jq');
    expect(wrapper.find('.cmd-engine').text()).toBe('jq');
    expect(wrapper.find('.toast').text()).toContain('引擎重判');
  });

  it('保存 version 回执（jq 链新版本）回显 toast', async () => {
    saveUnifiedCode.mockResolvedValue({ ok: true, version: 7 });
    const { wrapper } = mountEditor();
    await flushPromises();
    await clickText(wrapper, '保存');
    await clickText(wrapper, '确认保存');
    expect(saveUnifiedCode).toHaveBeenCalledWith(UUID, wrapper.vm.code);
    expect(wrapper.find('.toast').text()).toContain('版本 v7');
  });

  it('编译走 compileUnified：旧 compileStrategy 零调用；ok 回执 → compileState=ok', async () => {
    const { wrapper } = mountEditor();
    await flushPromises();
    await clickText(wrapper, '编译调试');
    expect(compileUnified).toHaveBeenCalledWith(UUID, wrapper.vm.code);
    expect(compileStrategy).not.toHaveBeenCalled();
    expect(wrapper.vm.compileState).toBe('ok');
    expect(wrapper.find('.cmd-chip-ok').exists()).toBe(true);
    expect(wrapper.vm.outputText).toContain('编译调试');
  });

  it('加载失败态锁保存/编译：防以空 code 覆盖登记表源码', async () => {
    getUnified.mockRejectedValue(httpError(500, { ok: false, error: '服务器内部错误' }));
    const { wrapper } = mountEditor();
    await flushPromises();
    expect(wrapper.vm.loadError).toBeTruthy();

    await clickText(wrapper, '保存');
    expect(wrapper.vm.showSaveConfirm).toBe(false);
    expect(saveUnifiedCode).not.toHaveBeenCalled();

    await clickText(wrapper, '编译调试');
    expect(compileUnified).not.toHaveBeenCalled();
  });

  it('stem 旧模式回归：旧端点链、无引擎徽、改名钮在、404 仍回落 DEFAULT_TEMPLATE（回落仅存 stem）', async () => {
    getStrategy.mockResolvedValue({ code: 'print("stem")' });
    const { wrapper } = mountEditor(STEM_ID);
    await flushPromises();

    expect(getStrategy).toHaveBeenCalledWith(STEM_ID);
    expect(getUnified).not.toHaveBeenCalled();
    expect(wrapper.vm.code).toBe('print("stem")');
    expect(wrapper.vm.adapterInfo).toBeNull();
    expect(wrapper.find('.cmd-engine').exists()).toBe(false);
    expect(buttonByText(wrapper, '修改策略名')).toBeTruthy();
    // 运行入口回落旧 BacktestParamModal（无 schema）
    expect(wrapper.vm.showParam).toBe(false);
    wrapper.vm.openRunParam();
    expect(wrapper.vm.showParam).toBe(true);
    expect(wrapper.vm.showUnifiedParam).toBe(false);
  });

  it('stem 404：DEFAULT_TEMPLATE 静默回落保留（统一模式禁用的回落只属于旧链）', async () => {
    getStrategy.mockRejectedValue(httpError(404, { error: 'not found' }));
    const { wrapper } = mountEditor(STEM_ID);
    await flushPromises();

    expect(wrapper.vm.code).toContain('from rqalpha.api import *');
    expect(wrapper.vm.loadError).toBe('');
    expect(wrapper.find('.load-error').exists()).toBe(false);
    expect(wrapper.find('.python-editor').exists()).toBe(true);
  });

  // ---- C1：compile 嵌套形状防御分支（后端已拍平为顶层 {ok,stdout,stderr,diagnostics}，
  // 此分支防回归——若某链回 {ok:true, compile:{ok:false,...}} 嵌套，须下钻 compile 判定） ----
  it('C1 compile 嵌套形状防御：{ok:true, compile:{ok:false, stderr}} → 下钻判 ok=false、stderr 透传', async () => {
    compileUnified.mockResolvedValue({
      ok: true,
      compile: { ok: false, stdout: '', stderr: 'SyntaxError: invalid syntax', diagnostics: [] }
    });
    const { wrapper } = mountEditor();
    await flushPromises();
    await clickText(wrapper, '编译调试');
    // 顶层 ok:true 不蒙混——嵌套 compile.ok:false 主导判定 → FAILED
    expect(wrapper.vm.compileState).toBe('fail');
    expect(wrapper.vm.outputText).toContain('FAILED');
    expect(wrapper.vm.outputText).toContain('SyntaxError: invalid syntax');
  });

  // ---- I1：batch 链 2s 限时等待超时降级（job_id=null 但批量已真实启动）= 非错误路径 ----
  it('I1 batch 链缺 job_id（降级）：成功类 toast、不跳报告、不判失败', async () => {
    runUnified.mockResolvedValue({
      ok: true, mode: 'batch', job_id: null, report_path: null,
      progress_path: '/api/batch/progress', cancellable: false
    });
    const { wrapper, push } = mountEditor();
    await flushPromises();
    await clickText(wrapper, '运行回测');
    await clickText(wrapper, '开始回测');
    const toast = wrapper.find('.toast');
    expect(toast.exists()).toBe(true);
    // 成功语义：无 error 类、文案指向批量页
    expect(toast.classes()).not.toContain('error');
    expect(toast.text()).toContain('已提交批量队列');
    // 不跳报告、弹窗关闭
    expect(push).not.toHaveBeenCalled();
    expect(wrapper.vm.showUnifiedParam).toBe(false);
  });

  it('I1 job 链缺 job_id：仍判死（失败 toast，不降级）', async () => {
    runUnified.mockResolvedValue({
      ok: true, mode: 'job', job_id: null, report_path: null, cancellable: true
    });
    const { wrapper, push } = mountEditor();
    await flushPromises();
    await clickText(wrapper, '运行回测');
    await clickText(wrapper, '开始回测');
    const toast = wrapper.find('.toast');
    expect(toast.exists()).toBe(true);
    expect(toast.classes()).toContain('error');
    expect(toast.text()).toContain('job_id');
    expect(push).not.toHaveBeenCalled();
  });

  it('I1 batch 降级：服务端 message 优先于默认文案', async () => {
    runUnified.mockResolvedValue({
      ok: true, mode: 'batch', job_id: null, report_path: null,
      message: '批量已入队（服务端提示）', cancellable: false
    });
    const { wrapper } = mountEditor();
    await flushPromises();
    await clickText(wrapper, '运行回测');
    await clickText(wrapper, '开始回测');
    const toast = wrapper.find('.toast');
    expect(toast.classes()).not.toContain('error');
    expect(toast.text()).toContain('批量已入队（服务端提示）');
  });

  // ---- I2：统一改名接线（uuid → renameUnified POST /rename {name}；stem → 旧链逐字保留） ----
  it('I2 uuid 模式改名：走 renameUnified(uuid, 新名)（POST /rename 载荷 {name}）；uuid 不变、旧链零调用', async () => {
    const { wrapper, replace } = mountEditor();
    await flushPromises();
    wrapper.vm.renameDraftId = 'my_alpha_renamed';
    await wrapper.vm.confirmRename();

    expect(renameUnified).toHaveBeenCalledTimes(1);
    // 载荷 {name}：第二参 = 新名（renameUnified 内部 POST /api/strategies/<uuid>/rename {name}）
    expect(renameUnified).toHaveBeenCalledWith(UUID, 'my_alpha_renamed');
    // 旧 stem 链零调用
    expect(renameStrategy).not.toHaveBeenCalled();
    // uuid 不变（路由参数仍合法），不 router.replace 到新 id
    expect(wrapper.vm.strategyId).toBe(UUID);
    expect(replace).not.toHaveBeenCalled();
    // 本地 name 同步
    expect(wrapper.vm.strategyName).toBe('my_alpha_renamed');
    // 命令条显示名同步：uuid 仍作为稳定 id，页头展示的是登记表 name
    expect(wrapper.find('.cmd-name').text()).toBe('my_alpha_renamed');
    expect(wrapper.find('.toast').text()).toContain('my_alpha_renamed');
  });

  it('I2 stem 模式改名：仍走旧 renameStrategy 链，renameUnified 零调用', async () => {
    getStrategy.mockResolvedValue({ code: 'print("stem")' });
    const { wrapper, replace } = mountEditor(STEM_ID);
    await flushPromises();
    wrapper.vm.renameDraftId = 'new_stem_name';
    await wrapper.vm.confirmRename();

    expect(renameStrategy).toHaveBeenCalledTimes(1);
    expect(renameUnified).not.toHaveBeenCalled();
    // 旧链 router.replace 到新 stem id（语义保留）
    expect(replace).toHaveBeenCalledWith({
      name: 'strategy-edit',
      params: { id: 'new_stem_name' }
    });
  });

  // ---- M3：schema 词表——type:'string' + 非空 options（字符串数组）→ select 控件 ----
  it('M3 schema 词表：type:string + 字符串 options → select 渲染（不再降自由文本）', async () => {
    getUnified.mockResolvedValue(detailPayload({
      param_schema: [
        { key: 'frequency', label: '频率', type: 'string', default: '1d', options: ['1d', '1m'] }
      ]
    }));
    const { wrapper } = mountEditor();
    await flushPromises();
    await clickText(wrapper, '运行回测');
    const dialog = wrapper.findAll('.dialog-overlay').find((d) => d.find('.param-grid').exists());
    expect(dialog).toBeTruthy();
    const select = dialog.find('select');
    expect(select.exists()).toBe(true);
    expect(select.findAll('option')).toHaveLength(2);
  });

  // ---- hint/required 契约透传（2026-12-19 GET /api/strategies/<uuid> 实测契约：两引擎
  // 键名用 name；一链日期 required:true；另一链三字段 required:false 且各带 hint） ----
  it('normalizeParamSchema 透传 hint/required：name 键形态、\'true\' 字符串算必填、0/\'false\' 判 false、hint trim/缺省空串', () => {
    const { wrapper } = mountEditor();
    const fields = wrapper.vm.normalizeParamSchema([
      { name: 'start_date', label: '开始日期', type: 'date', required: true },
      { name: 'cash', label: '初始资金', type: 'number', required: 'true', default: 100000 },
      { name: 'benchmark', label: '基准', type: 'string', required: false, hint: '空 = 沿用系统配置默认' },
      { name: 'zero', label: '零值', type: 'string', required: 0 },
      { name: 'flag', label: '旗标', type: 'string', required: 'false', hint: '  带空格  ' }
    ]);
    expect(fields.map((f) => f.key)).toEqual(['start_date', 'cash', 'benchmark', 'zero', 'flag']);
    expect(fields[0].required).toBe(true);
    expect(fields[0].hint).toBe('');
    expect(fields[1].required).toBe(true);
    expect(fields[1].defaultValue).toBe('100000');
    expect(fields[2].required).toBe(false);
    expect(fields[2].hint).toBe('空 = 沿用系统配置默认');
    expect(fields[3].required).toBe(false);
    expect(fields[3].hint).toBe('');
    expect(fields[4].required).toBe(false);
    expect(fields[4].hint).toBe('带空格');
  });

  it('渲染层：hint 逐字透传且 aria-describedby 指向 hint id；无 hint 不渲染 hint 元素；required 有必填标记、非必填无', async () => {
    getUnified.mockResolvedValue(detailPayload({
      param_schema: [
        { name: 'start_date', label: '开始日期', type: 'date', required: true },
        { name: 'cash', label: '初始资金', type: 'number', required: false, hint: '空 = 沿用系统配置默认（1000000）' }
      ]
    }));
    const { wrapper } = mountEditor();
    await flushPromises();
    await clickText(wrapper, '运行回测');
    const dialog = wrapper.findAll('.dialog-overlay').find((d) => d.find('.param-grid').exists());
    expect(dialog).toBeTruthy();
    const fields = dialog.findAll('.param-field');
    expect(fields).toHaveLength(2);
    // hint 与后端串逐字同；输入控件 aria-describedby 指向 hint 稳定 id
    const hintEl = fields[1].find('.param-hint');
    expect(hintEl.exists()).toBe(true);
    expect(hintEl.text()).toBe('空 = 沿用系统配置默认（1000000）');
    const numberInput = fields[1].find('input');
    expect(numberInput.attributes('aria-describedby')).toBe(hintEl.attributes('id'));
    // 无 hint 字段不渲染 hint 元素（禁空 <p>）
    expect(fields[0].find('.param-hint').exists()).toBe(false);
    expect(fields[0].find('input').attributes('aria-describedby')).toBeUndefined();
    // 必填标记：required 字段出 *（title=必填），非必填不出
    const requiredMark = fields[0].find('.param-required');
    expect(requiredMark.exists()).toBe(true);
    expect(requiredMark.text()).toBe('*');
    expect(requiredMark.attributes('title')).toBe('必填');
    expect(fields[1].find('.param-required').exists()).toBe(false);
    // 必填的机器可读通道：title 读屏不可靠，控件必须同时带 aria-required
    expect(fields[0].find('input').attributes('aria-required')).toBe('true');
    expect(fields[1].find('input').attributes('aria-required')).toBeUndefined();
  });

  it('行为层：required 留空点「开始回测」→ 必填警告、零 run 请求、弹窗不关；填上后提交放行且整形不变', async () => {
    getUnified.mockResolvedValue(detailPayload({
      param_schema: [
        { name: 'start_date', label: '开始日期', type: 'date', required: true },
        { name: 'cash', label: '初始资金', type: 'number', required: false, default: 100000 }
      ]
    }));
    const { wrapper } = mountEditor();
    await flushPromises();
    await clickText(wrapper, '运行回测');
    // 留空 → 必填前置拦截（排在 number 校验前，弹窗不关、请求不发）
    await clickText(wrapper, '开始回测');
    const dialog = wrapper.findAll('.dialog-overlay').find((d) => d.find('.param-grid').exists());
    expect(dialog.find('.dialog-warning').text()).toBe('参数「开始日期」为必填');
    expect(runUnified).toHaveBeenCalledTimes(0);
    expect(wrapper.vm.showUnifiedParam).toBe(true);
    // 填上 → 无警告、请求发出、提交整形逐字保留（number 数字上送）
    wrapper.vm.unifiedParamForm.start_date = '2026-01-01';
    await clickText(wrapper, '开始回测');
    expect(runUnified).toHaveBeenCalledTimes(1);
    expect(runUnified).toHaveBeenCalledWith(UUID, { start_date: '2026-01-01', cash: 100000 });
    expect(wrapper.vm.unifiedParamWarning).toBe('');
  });

  it('行为层：required 的 number 字段留空也被必填拦截（必填校验先于 number 空值 continue）', async () => {
    getUnified.mockResolvedValue(detailPayload({
      param_schema: [
        { name: 'cash', label: '初始资金', type: 'number', required: true }
      ]
    }));
    const { wrapper } = mountEditor();
    await flushPromises();
    await clickText(wrapper, '运行回测');
    await clickText(wrapper, '开始回测');
    const dialog = wrapper.findAll('.dialog-overlay').find((d) => d.find('.param-grid').exists());
    expect(dialog.find('.dialog-warning').text()).toBe('参数「初始资金」为必填');
    expect(runUnified).toHaveBeenCalledTimes(0);
    expect(wrapper.vm.showUnifiedParam).toBe(true);
  });

  it('全 required:false + 带 hint 形态：三框留空提交放行——空值由后端缺省接管（必填校验不一刀切）', async () => {
    getUnified.mockResolvedValue(detailPayload({
      param_schema: [
        { name: 'start_date', label: '开始日期', type: 'date', required: false, hint: '空 = 沿用系统配置默认' },
        { name: 'end_date', label: '结束日期', type: 'date', required: false, hint: '空 = 沿用系统配置默认' },
        { name: 'cash', label: '初始资金', type: 'number', required: false, hint: '空 = 沿用系统配置默认（1000000）' }
      ]
    }));
    const { wrapper } = mountEditor();
    await flushPromises();
    await clickText(wrapper, '运行回测');
    // 三个 hint 逐字渲染
    const hints = wrapper.findAll('.param-hint');
    expect(hints).toHaveLength(3);
    expect(hints[0].text()).toBe('空 = 沿用系统配置默认');
    expect(hints[2].text()).toBe('空 = 沿用系统配置默认（1000000）');
    // 留空提交仍放行：无必填警告、空值不上送（后端缺省接管）
    await clickText(wrapper, '开始回测');
    expect(runUnified).toHaveBeenCalledTimes(1);
    expect(runUnified).toHaveBeenCalledWith(UUID, {});
    expect(wrapper.vm.unifiedParamWarning).toBe('');
  });
});

// ---- [白名单·新增用例] T 波③：降级 batch 回执 progress_path 跟踪条 ----
// 契约（2026-12-19 实测 GET /api/batch/progress）：{ok, progress:{status, batch_running,
// batch_tag, total, completed, succeeded, failed, no_trade, skipped, current_name,
// current_strategy_id, started_at, stop_reason, only_failed}}——全站批量队列共享状态。

// jq 语料链 2s 限时等待超时的降级回执（strategies_engines JqCorpusAdapter.submit_run）
const BATCH_DEGRADED_RECEIPT = {
  ok: true,
  mode: 'batch',
  job_id: null,
  report_path: null,
  progress_path: '/api/batch/progress',
  cancellable: false
};

// 端点载荷工厂：默认「执行中」形态（字段逐字对齐实测契约，零编造）
function batchProgressPayload(overrides = {}) {
  return {
    ok: true,
    progress: {
      status: 'running',
      batch_running: true,
      batch_tag: 20261219143216,
      total: 5,
      completed: 2,
      succeeded: 1,
      failed: 1,
      no_trade: 0,
      skipped: 0,
      current_name: 'my_alpha',
      current_strategy_id: UUID,
      started_at: '2026-12-19T14:32:16',
      stop_reason: null,
      only_failed: false,
      ...overrides
    }
  };
}

// 统一入口跑完整提交流：运行回测 → schema 弹窗 → 开始回测（复用既有 clickText 范式）
async function submitDegradedBatch(wrapper) {
  await clickText(wrapper, '运行回测');
  await clickText(wrapper, '开始回测');
  await flushPromises();
}

function trackPanelText(wrapper) {
  const panel = wrapper.find('.batch-track');
  expect(panel.exists(), '.batch-track not found').toBe(true);
  return panel.text();
}

describe('StrategyEditor 降级 batch 回执 progress_path 跟踪条', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    axiosInstance.get.mockResolvedValue({ data: { ok: true, cutoff: null } });
    getUnified.mockResolvedValue(detailPayload());
    getStrategy.mockResolvedValue({ code: '' });
    runUnified.mockResolvedValue({ ...BATCH_DEGRADED_RECEIPT });
    getProgress.mockResolvedValue(batchProgressPayload());
  });

  afterEach(() => {
    wrappers.splice(0).forEach((w) => w.unmount());
    vi.useRealTimers();
  });

  it('① 降级回执带 progress_path → 跟踪条出现；既有 toast/关弹窗行为逐字保留', async () => {
    const { wrapper } = mountEditor();
    await flushPromises();
    await submitDegradedBatch(wrapper);

    // 既有分支行为不动：成功类 toast（默认文案）、弹窗关闭、留驻本页
    expect(wrapper.find('.toast').exists()).toBe(true);
    expect(wrapper.find('.toast').text()).toContain('已提交批量队列，进度可在批量页查看');
    expect(wrapper.vm.showUnifiedParam).toBe(false);
    // defaultParams 记录逐字保留（schema 缺省预填值原样入档）
    expect(wrapper.vm.defaultParams.cash).toBe(1000000);
    expect(wrapper.vm.defaultParams.frequency).toBe('1d');
    // 跟踪条出现（CommandBar 之下、content 之上）
    expect(wrapper.find('.batch-track').exists()).toBe(true);
    expect(trackPanelText(wrapper)).toContain('批量队列执行中');
  });

  it('① 降级回执 progress_path 缺失/空串/纯空白/非字符串 → 不出现跟踪条（行为与改动前逐字相同）', async () => {
    const receipts = [
      { ok: true, mode: 'batch', job_id: null, report_path: null, cancellable: false },
      { ...BATCH_DEGRADED_RECEIPT, progress_path: '' },
      { ...BATCH_DEGRADED_RECEIPT, progress_path: '   ' },
      { ...BATCH_DEGRADED_RECEIPT, progress_path: 123 }
    ];
    for (const receipt of receipts) {
      runUnified.mockResolvedValue(receipt);
      const { wrapper } = mountEditor();
      await flushPromises();
      await submitDegradedBatch(wrapper);
      // 只 toast 不跟踪：文案照旧、跟踪条零渲染
      expect(wrapper.find('.toast').text()).toContain('已提交批量队列，进度可在批量页查看');
      expect(wrapper.find('.batch-track').exists()).toBe(false);
      expect(wrapper.vm.batchTrack).toBeNull();
      wrapper.unmount();
      wrappers.splice(wrappers.indexOf(wrapper), 1);
    }
    expect(getProgress).not.toHaveBeenCalled();
  });

  it('② 轮询真调 getProgress（首包即取 + 3s 间隔）；running 载荷计数/当前名/批次/全站交代如实呈现', async () => {
    vi.useFakeTimers();
    const { wrapper } = mountEditor();
    await flushPromises();
    await submitDegradedBatch(wrapper);

    // 首包立即取一次（避免 3s 空窗），运行中形态全量呈现
    expect(getProgress).toHaveBeenCalledTimes(1);
    const text = trackPanelText(wrapper);
    expect(wrapper.find('.batch-track .progress-head strong').text()).toBe('批量队列执行中');
    expect(text).toContain('2 / 5');
    expect(text).toContain('成功 1');
    expect(text).toContain('失败 1');
    expect(text).toContain('无成交 0');
    expect(text).toContain('跳过 0');
    expect(text).toContain('当前：my_alpha');
    expect(text).toContain('批次 20261219143216');
    // 全站队列归属交代（不是「你这一次运行的专属进度」）
    expect(text).toContain('全站批量队列进度，非仅限本次运行');
    expect(wrapper.find('.batch-track .progress-bar').exists()).toBe(true);

    // 3s（全站 AUTO·3s 同拍）轮询发生
    await vi.advanceTimersByTimeAsync(3000);
    expect(getProgress).toHaveBeenCalledTimes(2);
  });

  it('③ 队列停跑 → 定时器停（getTimerCount=0）、转「已结束」态、最后计数保留、批量页入口在', async () => {
    vi.useFakeTimers();
    getProgress
      .mockResolvedValueOnce(batchProgressPayload())
      .mockResolvedValueOnce(batchProgressPayload({
        status: 'idle',
        batch_running: false,
        completed: 5,
        succeeded: 3,
        failed: 2,
        current_name: null,
        current_strategy_id: null
      }));
    const { wrapper } = mountEditor();
    await flushPromises();
    await submitDegradedBatch(wrapper);
    expect(trackPanelText(wrapper)).toContain('批量队列执行中');

    await vi.advanceTimersByTimeAsync(3000);
    // 定时器收口实证：batch interval 已清（toast 2200ms 亦同窗自然到期）→ 0 残留
    expect(vi.getTimerCount()).toBe(0);

    // 已结束态：标题诚实、最后计数保留、进度条撤除（禁伪装进行中）、停止钮收起
    expect(wrapper.find('.batch-track .progress-head strong').text()).toBe('批量队列已结束');
    const text = trackPanelText(wrapper);
    expect(text).toContain('5 / 5');
    expect(text).toContain('成功 3');
    expect(text).toContain('失败 2');
    expect(wrapper.find('.batch-track .progress-bar').exists()).toBe(false);
    expect(buttonByText(wrapper, '停止跟踪')).toBeFalsy();
    // 批量页入口保留（与 CommandBar 同一个 goHistory）
    // 跟踪条不得重复命令条上常驻的「历史回测」（同一个 goHistory 摆两处＝重复动作），
    // 但命令条那颗必须仍在——用户的出路只有一颗，不是没有出路
    const trackBtns = wrapper.findAll('.batch-track button').map((b) => b.text());
    expect(trackBtns).not.toContain('历史回测');
    expect(buttonByText(wrapper, '历史回测')).toBeTruthy();

    // 停后不再轮询
    await vi.advanceTimersByTimeAsync(9000);
    expect(getProgress).toHaveBeenCalledTimes(2);
  });

  it('④ 端点连续 3 次取不到 → 停止轮询、显式「进度暂不可查」+ 批量页入口；此后调用次数不再涨', async () => {
    vi.useFakeTimers();
    getProgress.mockRejectedValue(new Error('network down'));
    const { wrapper } = mountEditor();
    await flushPromises();
    await submitDegradedBatch(wrapper);
    expect(getProgress).toHaveBeenCalledTimes(1); // 首包失败 #1

    await vi.advanceTimersByTimeAsync(3000); // 失败 #2
    expect(getProgress).toHaveBeenCalledTimes(2);
    await vi.advanceTimersByTimeAsync(3000); // 失败 #3 → 停轮询

    expect(wrapper.find('.batch-track .progress-head strong').text()).toBe('进度暂不可查');
    const text = trackPanelText(wrapper);
    // 零假百分比零假计数；批量页入口在
    expect(text).not.toContain('%');
    expect(wrapper.find('.batch-track .progress-bar').exists()).toBe(false);
    // 跟踪条不得重复命令条上常驻的「历史回测」（同一个 goHistory 摆两处＝重复动作），
    // 但命令条那颗必须仍在——用户的出路只有一颗，不是没有出路
    const trackBtns = wrapper.findAll('.batch-track button').map((b) => b.text());
    expect(trackBtns).not.toContain('历史回测');
    expect(buttonByText(wrapper, '历史回测')).toBeTruthy();

    // 禁静默重试到永远：再推时间调用次数不涨
    const calls = getProgress.mock.calls.length;
    await vi.advanceTimersByTimeAsync(15000);
    expect(getProgress).toHaveBeenCalledTimes(calls);
  });

  it('⑤ 手动「停止跟踪」→ 定时器停、此后不再调用；按钮收起、标题转「已停止跟踪」', async () => {
    vi.useFakeTimers();
    const { wrapper } = mountEditor();
    await flushPromises();
    await submitDegradedBatch(wrapper);
    expect(buttonByText(wrapper, '停止跟踪')).toBeTruthy();

    await buttonByText(wrapper, '停止跟踪').trigger('click');
    await flushPromises();
    expect(wrapper.find('.batch-track .progress-head strong').text()).toBe('已停止跟踪');
    expect(buttonByText(wrapper, '停止跟踪')).toBeFalsy();

    const calls = getProgress.mock.calls.length;
    await vi.advanceTimersByTimeAsync(15000);
    expect(getProgress).toHaveBeenCalledTimes(calls); // 停了之后不再自动起
  });

  it('⑥ 「· 本策略」仅 current_strategy_id === 提交归一 id 才附；不等/null 一律不加（禁反推）', async () => {
    // 相等 → 附「· 本策略」
    getProgress.mockResolvedValue(batchProgressPayload({ current_strategy_id: UUID }));
    const mine = mountEditor();
    await flushPromises();
    await submitDegradedBatch(mine.wrapper);
    expect(trackPanelText(mine.wrapper)).toContain('当前：my_alpha · 本策略');
    mine.wrapper.unmount();
    wrappers.splice(wrappers.indexOf(mine.wrapper), 1);

    // 不等 → 什么都不加（当前名照旧呈现）
    getProgress.mockResolvedValue(batchProgressPayload({ current_strategy_id: 'other-id' }));
    const others = mountEditor();
    await flushPromises();
    await submitDegradedBatch(others.wrapper);
    const otherText = trackPanelText(others.wrapper);
    expect(otherText).toContain('当前：my_alpha');
    expect(otherText).not.toContain('本策略');
    others.wrapper.unmount();
    wrappers.splice(wrappers.indexOf(others.wrapper), 1);

    // null（端点明示无当前项）→ 同样不加
    getProgress.mockResolvedValue(batchProgressPayload({ current_strategy_id: null }));
    const none = mountEditor();
    await flushPromises();
    await submitDegradedBatch(none.wrapper);
    const noneText = trackPanelText(none.wrapper);
    expect(noneText).toContain('当前：my_alpha');
    expect(noneText).not.toContain('本策略');
  });

  it('⑦ unmount → 跟踪定时器与 toast 定时器一并收口（getTimerCount === 0）', async () => {
    vi.useFakeTimers();
    const { wrapper } = mountEditor();
    await flushPromises();
    await submitDegradedBatch(wrapper);
    expect(vi.getTimerCount()).toBeGreaterThan(0); // interval + toast 在跑

    wrapper.unmount();
    wrappers.splice(wrappers.indexOf(wrapper), 1);
    expect(vi.getTimerCount()).toBe(0);

    // unmount 后推进时间也不得再触发取数
    const calls = getProgress.mock.calls.length;
    await vi.advanceTimersByTimeAsync(9000);
    expect(getProgress).toHaveBeenCalledTimes(calls);
  });
});

describe('StrategyEditor 统一 schema 弹窗数据截止提示', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    getUnified.mockResolvedValue(detailPayload());
    getStrategy.mockResolvedValue({ code: '' });
    listStrategies.mockResolvedValue({ ok: true, items: [] });
    runUnified.mockResolvedValue({ job_id: 'job-1', report_path: '/reports/job/job-1', progress_path: '/p.json', cancellable: true });
  });

  afterEach(() => {
    wrappers.splice(0).forEach((w) => w.unmount());
  });

  it('挂载拉 cutoff;schema 弹窗开→提示行在场,默认止日未越界不告警', async () => {
    axiosInstance.get.mockResolvedValue({ data: { ok: true, cutoff: '2026-11-30' } });
    const { wrapper } = mountEditor();
    await flushPromises();
    expect(axiosInstance.get).toHaveBeenCalledWith('/api/system/bundle-cutoff', { timeout: 5000 });
    await clickText(wrapper, '运行回测');
    expect(wrapper.vm.showUnifiedParam).toBe(true);
    expect(wrapper.find('.cutoff-note').text()).toContain('2026-11-30');
    // schema 默认止日 2026-06-30 未越界 → 只提示不告警;改到越界日告警在场
    expect(wrapper.find('.cutoff-warn').exists()).toBe(false);
    await wrapper.setData({ unifiedParamForm: { ...wrapper.vm.unifiedParamForm, end_date: '2026-12-31' } });
    expect(wrapper.find('.cutoff-warn').text()).toContain('结束日期超出截止');
    await wrapper.setData({ unifiedParamForm: { ...wrapper.vm.unifiedParamForm, end_date: '2026-11-30' } });
    expect(wrapper.find('.cutoff-warn').exists()).toBe(false);
  });

  it('接口失败静默降级:零提示不崩', async () => {
    axiosInstance.get.mockRejectedValue(new Error('net down'));
    const { wrapper } = mountEditor();
    await flushPromises();
    expect(wrapper.vm.bundleCutoff).toBeNull();
    await clickText(wrapper, '运行回测');
    expect(wrapper.find('.cutoff-note').exists()).toBe(false);
  });

  it('cutoff=null(无版本标记)不落提示行', async () => {
    axiosInstance.get.mockResolvedValue({ data: { ok: true, cutoff: null } });
    const { wrapper } = mountEditor();
    await flushPromises();
    await clickText(wrapper, '运行回测');
    expect(wrapper.find('.cutoff-note').exists()).toBe(false);
  });
});
