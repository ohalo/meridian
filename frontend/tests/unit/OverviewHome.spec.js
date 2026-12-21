import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { mount, flushPromises } from '@vue/test-utils';
import OverviewHome from '@/pages/OverviewHome.vue';
import { listAccounts } from '@/api/paper';
import { getProgress } from '@/api/batch';
import { fetchReportLibrary } from '@/api/report';
import { listStrategies } from '@/api/strategies';
import { listTasks } from '@/api/agent';

vi.mock('@/api/paper', () => ({ listAccounts: vi.fn() }));
vi.mock('@/api/batch', () => ({ getProgress: vi.fn() }));
vi.mock('@/api/report', () => ({ fetchReportLibrary: vi.fn() }));
vi.mock('@/api/strategies', () => ({ listStrategies: vi.fn() }));
vi.mock('@/api/agent', () => ({ listTasks: vi.fn() }));

const ROUTER_LINK_STUB = { props: ['to'], template: '<a :href="typeof to === \'string\' ? to : to.path"><slot /></a>' };

// 测试卫生：收集全部 mount 实例，afterEach 统一 unmount——
// batch_running=true 的 mount 会挂真实 setInterval，不清理会活到文件尾。
const wrappers = [];

function okResponses() {
  listAccounts.mockResolvedValue({ accounts: [
    { id: 1, name: '测试账户A', summary: { total_value: 100000, return_pct: 3.2, running: true, last_run_status: 'success' } },
    { id: 2, name: '测试账户B', summary: { total_value: 50000, return_pct: -1.5, running: false, last_run_status: 'success' } }
  ] });
  getProgress.mockResolvedValue({ progress: { total: 10, completed: 4, succeeded: 3, failed: 1, current_name: '双均线v3', batch_running: true, status: 'running' } });
  fetchReportLibrary.mockResolvedValue({ ok: true, total: 42, items: [
    { report_key: 'batch:9', source: 'batch', id: 9, name: '沪深300轮动', strategy_name: '轮动', metrics: { total_return: 0.2706 }, created_at: '2026-12-18T08:00:00' }
  ] });
  listStrategies.mockResolvedValue({ total: 17, items: [] });
  listTasks.mockResolvedValue({ tasks: [
    { task_id: 't1', prompt: '排查因子库依赖', status: 'running', created_at: '2026-12-18T07:30:00' }
  ] });
}

function mountHome() {
  const wrapper = mount(OverviewHome, {
    global: { stubs: { 'router-link': ROUTER_LINK_STUB } }
  });
  wrappers.push(wrapper);
  return wrapper;
}

describe('OverviewHome', () => {
  beforeEach(() => { vi.clearAllMocks(); okResponses(); });
  afterEach(() => {
    wrappers.splice(0).forEach((w) => w.unmount());
    vi.useRealTimers();
  });

  it('四个区块渲染真实数据与 ▲▼ 涨跌', async () => {
    const wrapper = mountHome();
    await flushPromises();
    const html = wrapper.html();
    expect(html).toContain('测试账户A');
    expect(html).toContain('▲3.20%');
    expect(html).toContain('▼1.50%');
    expect(html).toContain('沪深300轮动');
    expect(html).toContain('▲27.06%');
    expect(html).toContain('双均线v3');
    expect(html).toContain('排查因子库依赖');
    expect(html).toContain('40'); // 4/10 进度取整改为 40%
    // KPI 四格：总市值 100000+50000、运行中 1/2、策略 17、报告 42
    expect(html).toContain('150,000');
    expect(html).toContain('1 / 2');
    expect(html).toContain('17');
    expect(html).toContain('42');
    expect(wrapper.find('.ov-progress-fill').attributes('style')).toContain('width: 40%');
  });

  it('单区块 API 失败只降级该区块：账户区出错误块，报告区照常', async () => {
    listAccounts.mockRejectedValue(new Error('boom'));
    const wrapper = mountHome();
    await flushPromises();
    expect(wrapper.find('#ov-block-accounts .error-block').exists()).toBe(true);
    expect(wrapper.find('#ov-block-reports').text()).toContain('沪深300轮动');
  });

  it('账户区错误块可重试：恢复后错误块消失、账户行回来', async () => {
    listAccounts.mockRejectedValueOnce(new Error('boom'));
    const wrapper = mountHome();
    await flushPromises();
    expect(wrapper.find('#ov-block-accounts .error-block').exists()).toBe(true);
    listAccounts.mockResolvedValue({ accounts: [
      { id: 1, name: '测试账户A', summary: { total_value: 100000, return_pct: 3.2, running: true, last_run_status: 'success' } }
    ] });
    await wrapper.find('#ov-block-accounts .ov-retry').trigger('click');
    await flushPromises();
    expect(wrapper.find('#ov-block-accounts .error-block').exists()).toBe(false);
    expect(wrapper.find('#ov-block-accounts').text()).toContain('测试账户A');
  });

  it('首载期 KPI 显示 —，不拿 0 冒充缺值', () => {
    const wrapper = mountHome();
    // 不 flushPromises——四个请求都还在途，账户两格必须是 —
    // （VTU 默认挂载在游离节点上，须查 wrapper 而非 document）
    const values = wrapper.findAll('.ov-kpi-value');
    expect(values[0].text()).toBe('—');
    expect(values[1].text()).toBe('—');
  });

  it('空数组渲染空态而非错误', async () => {
    listTasks.mockResolvedValue({ tasks: [] });
    const wrapper = mountHome();
    await flushPromises();
    expect(wrapper.find('#ov-block-tasks .error-block').exists()).toBe(false);
    expect(wrapper.find('#ov-block-tasks .empty-block').exists()).toBe(true);
  });

  it('batch_running 时 5s 轮询进度，停止后不再轮询', async () => {
    vi.useFakeTimers();
    const wrapper = mountHome();
    await flushPromises();
    expect(getProgress).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(5000);
    expect(getProgress).toHaveBeenCalledTimes(2);
    expect(wrapper.find('.ov-progress-fill').exists()).toBe(true); // tick 后进度条仍在（静默刷新）
    getProgress.mockResolvedValue({ progress: { total: 10, completed: 10, succeeded: 10, failed: 0, batch_running: false, status: 'done' } });
    await vi.advanceTimersByTimeAsync(5000);
    const callsAfterStop = getProgress.mock.calls.length;
    await vi.advanceTimersByTimeAsync(15000);
    expect(getProgress).toHaveBeenCalledTimes(callsAfterStop);
    wrapper.unmount();
  });

  it('轮询 tick 响应挂起期间进度块静默刷新，不清空为「载入中…」', async () => {
    vi.useFakeTimers();
    const wrapper = mountHome();
    await flushPromises();
    expect(wrapper.find('.ov-progress-fill').exists()).toBe(true);
    // 第二次 tick 的响应挂起——loading=true 但旧数据仍在，进度条不得被换掉
    let resolveSlow;
    getProgress.mockImplementationOnce(() => new Promise((resolve) => { resolveSlow = resolve; }));
    await vi.advanceTimersByTimeAsync(5000);
    expect(getProgress).toHaveBeenCalledTimes(2);
    expect(wrapper.find('.ov-progress-fill').exists()).toBe(true);
    resolveSlow({ progress: { total: 10, completed: 5, succeeded: 5, failed: 0, batch_running: true, status: 'running' } });
    await flushPromises();
    expect(wrapper.find('#ov-block-progress').text()).toContain('5 / 10');
  });

  it('乱序守卫：迟到的旧进度响应整包丢弃，不得覆盖新数据或重启轮询', async () => {
    vi.useFakeTimers();
    getProgress.mockResolvedValueOnce({ progress: { total: 10, completed: 2, succeeded: 2, failed: 0, batch_running: true, status: 'running' } });
    const wrapper = mountHome();
    await flushPromises();
    expect(wrapper.find('#ov-block-progress').text()).toContain('2 / 10');
    // 第二次 tick 响应挂起（旧请求在途）；第三次 tick 返回更新数据且 batch 停止
    let resolveSlow;
    getProgress.mockImplementationOnce(() => new Promise((resolve) => { resolveSlow = resolve; }));
    await vi.advanceTimersByTimeAsync(5000);
    expect(getProgress).toHaveBeenCalledTimes(2);
    getProgress.mockResolvedValueOnce({ progress: { total: 10, completed: 9, succeeded: 9, failed: 0, batch_running: false, status: 'done' } });
    await vi.advanceTimersByTimeAsync(5000);
    expect(getProgress).toHaveBeenCalledTimes(3);
    // 旧响应迟到——必须整包作废
    resolveSlow({ progress: { total: 10, completed: 5, succeeded: 5, failed: 0, batch_running: true, status: 'running' } });
    await flushPromises();
    expect(wrapper.find('#ov-block-progress').text()).toContain('9 / 10');
    const calls = getProgress.mock.calls.length;
    await vi.advanceTimersByTimeAsync(15000);
    expect(getProgress).toHaveBeenCalledTimes(calls); // 轮询未被迟到响应复活
  });

  it('策略总数 KPI：成功响应缺 total → 显示 —，不拿 0 冒充缺值', async () => {
    listStrategies.mockResolvedValue({ items: [] }); // 无 total 字段
    const wrapper = mountHome();
    await flushPromises();
    const values = wrapper.findAll('.ov-kpi-value');
    expect(values[2].text()).toBe('—'); // 第三格 = 策略总数
  });

  it('todayLabel 跨午夜推进：过零点后 60s 巡检刷新日期标签', async () => {
    vi.useFakeTimers({ now: new Date('2026-12-18T23:59:10') });
    const wrapper = mountHome();
    await flushPromises();
    expect(wrapper.find('.ov-date').text()).toContain('12月18');
    await vi.advanceTimersByTimeAsync(60_000); // 跨过午夜 → 12月19
    expect(wrapper.find('.ov-date').text()).toContain('12月19');
  });

  it('unmount 清跨午夜巡检 timer：卸载后不残留 60s interval', async () => {
    vi.useFakeTimers();
    // batch 停止 → 无轮询 timer，getTimerCount 里只可能是 _dayTimer——
    // 删掉 beforeUnmount 的 clearInterval 变异会让卸载后计数仍为 1
    getProgress.mockResolvedValue({ progress: { total: 10, completed: 10, succeeded: 10, failed: 0, batch_running: false, status: 'done' } });
    const wrapper = mountHome();
    await flushPromises();
    expect(vi.getTimerCount()).toBe(1);
    wrapper.unmount();
    expect(vi.getTimerCount()).toBe(0);
  });

  it('卸载时挂起的进度响应迟到：组件销毁后不得重启轮询', async () => {
    vi.useFakeTimers();
    let resolveSlow;
    getProgress.mockImplementationOnce(() => new Promise((resolve) => { resolveSlow = resolve; }));
    const wrapper = mountHome();
    await flushPromises();
    // 首请求自身挂起 → 卸载 → 响应迟到（batch_running=true 诱导 startPolling）
    wrapper.unmount();
    resolveSlow({ progress: { total: 10, completed: 5, succeeded: 5, failed: 0, batch_running: true, status: 'running' } });
    await flushPromises();
    const calls = getProgress.mock.calls.length;
    await vi.advanceTimersByTimeAsync(15000);
    expect(getProgress).toHaveBeenCalledTimes(calls);
  });
});
