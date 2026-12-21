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

// 测试卫生：收集 mount 实例统一 unmount（batch_running=true 会挂真实 setInterval）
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

function bandValues(wrapper) {
  return wrapper.findAll('.fp-cell-value').map((n) => n.text());
}

describe('OverviewHome 晨报头版（W1-1 新能力）', () => {
  beforeEach(() => { vi.clearAllMocks(); okResponses(); });
  afterEach(() => {
    wrappers.splice(0).forEach((w) => w.unmount());
    vi.useRealTimers();
  });

  it('头条带六格逐格映射现有 fetch：金额/账户/策略/报告/最新活动/批量', async () => {
    const wrapper = mountHome();
    await flushPromises();
    const values = bandValues(wrapper);
    expect(values).toHaveLength(6);
    expect(values[0]).toBe('150,000');   // 模拟盘总市值 ← listAccounts 聚合
    expect(values[1]).toBe('1 / 2');     // 运行中账户 ← summary.running 计数
    expect(values[2]).toBe('17');        // 策略总数 ← listStrategies total
    expect(values[3]).toBe('42');        // 报告总数 ← fetchReportLibrary total
    expect(values[4]).toBe('12-18 08:00'); // 最新活动 ← 两源 created_at 极值
    expect(values[5]).toBe('4 / 10');    // 批量 ← getProgress completed/total
    // 批量格附注：进度百分比 + 运行中状态（batch_running=true）
    expect(wrapper.find('.fp-cell-note').text()).toBe('40% · 运行中');
  });

  it('最新活动取报告与 Agent 任务两源时间最大值（任务更新则随任务）', async () => {
    listTasks.mockResolvedValue({ tasks: [
      { task_id: 't9', prompt: '更晚的任务', status: 'completed', created_at: '2026-12-19T09:15:00' }
    ] });
    const wrapper = mountHome();
    await flushPromises();
    expect(bandValues(wrapper)[4]).toBe('12-19 09:15');
  });

  it('首载期六格全部 —，不拿 0 冒充缺值；状态条整体不渲染', () => {
    const wrapper = mountHome();
    expect(bandValues(wrapper)).toEqual(['—', '—', '—', '—', '—', '—']);
    expect(wrapper.find('.ov-statusbar').exists()).toBe(false);
  });

  it('单源失败只降级对应格：报告源失败 → 第 4 格 —，其余照常', async () => {
    fetchReportLibrary.mockRejectedValue(new Error('boom'));
    const wrapper = mountHome();
    await flushPromises();
    const values = bandValues(wrapper);
    expect(values[3]).toBe('—');
    expect(values[0]).toBe('150,000');
    expect(values[2]).toBe('17');
  });

  it('策略源缺 total：第 3 格 —（loadStrategyTotal 既有语义在头条带的延续）', async () => {
    listStrategies.mockResolvedValue({ items: [] });
    const wrapper = mountHome();
    await flushPromises();
    expect(bandValues(wrapper)[2]).toBe('—');
  });

  it('批量停止：状态条「批量 空闲」且无刷新提示；执行中任务计数随任务源', async () => {
    getProgress.mockResolvedValue({ progress: { total: 10, completed: 10, succeeded: 10, failed: 0, batch_running: false, status: 'done' } });
    const wrapper = mountHome();
    await flushPromises();
    expect(wrapper.find('.osb-left').text()).toBe('批量 空闲 · 执行中任务 1 · 最新活动 12-18 08:00');
    expect(wrapper.find('.osb-right').exists()).toBe(false);
    // 批量格附注只剩百分比（无「运行中」）
    expect(wrapper.find('.fp-cell-note').text()).toBe('100%');
  });

  it('批量运行中：状态条右段给出自动刷新提示（时长派生自轮询常量）', async () => {
    const wrapper = mountHome();
    await flushPromises();
    expect(wrapper.find('.osb-left').text()).toContain('批量 运行中');
    expect(wrapper.find('.osb-right').text()).toBe('自动刷新 · 5s');
  });

  it('进度源失败：头条带批量格 —、状态条缺席批量段（无数据支撑不硬造）', async () => {
    getProgress.mockRejectedValue(new Error('boom'));
    const wrapper = mountHome();
    await flushPromises();
    expect(bandValues(wrapper)[5]).toBe('—');
    const left = wrapper.find('.osb-left').text();
    expect(left).not.toContain('批量');
    expect(left).toContain('执行中任务 1');
  });

  it('任务源失败：执行中任务段缺席，其余段保留', async () => {
    listTasks.mockRejectedValue(new Error('boom'));
    const wrapper = mountHome();
    await flushPromises();
    const left = wrapper.find('.osb-left').text();
    expect(left).not.toContain('执行中任务');
    expect(left).toContain('批量 运行中');
    expect(left).toContain('最新活动 12-18 08:00'); // 报告源仍有时间 → 极值不退化
  });

  it('快捷入口：行级 router-link 指向现有路由（账户详情/统一报告/Agent 任务台）', async () => {
    const wrapper = mountHome();
    await flushPromises();
    expect(wrapper.find('#ov-block-accounts a[href="/paper/1"]').exists()).toBe(true);
    expect(wrapper.find('#ov-block-reports a[href="/reports/batch/9"]').exists()).toBe(true);
    expect(wrapper.find('#ov-block-tasks a[href="/agent"]').exists()).toBe(true);
    // 块头入口链接四条路由零改动
    expect(wrapper.find('.fp-block a[href="/paper"]').exists()).toBe(true);
    expect(wrapper.find('.fp-block a[href="/reports"]').exists()).toBe(true);
    expect(wrapper.find('.fp-block a[href="/batch"]').exists()).toBe(true);
  });

  it('执行中任务状态点走 accent 语义类，已完成态不带', async () => {
    listTasks.mockResolvedValue({ tasks: [
      { task_id: 't1', prompt: '跑中的', status: 'running', created_at: '2026-12-18T07:30:00' },
      { task_id: 't2', prompt: '跑完的', status: 'completed', created_at: '2026-12-18T06:00:00' }
    ] });
    const wrapper = mountHome();
    await flushPromises();
    const statuses = wrapper.findAll('#ov-block-tasks .fp-row-status');
    expect(statuses).toHaveLength(2);
    expect(statuses[0].classes()).toContain('is-running');
    expect(statuses[1].classes()).not.toContain('is-running');
  });

  it('长文本排印纪律：账户名/任务 prompt 携带 :title', async () => {
    const longPrompt = '这是一个非常长的任务描述'.repeat(6);
    listTasks.mockResolvedValue({ tasks: [
      { task_id: 't1', prompt: longPrompt, status: 'completed', created_at: '2026-12-18T07:30:00' }
    ] });
    const wrapper = mountHome();
    await flushPromises();
    expect(wrapper.find('#ov-block-accounts .fp-row-title').attributes('title')).toBe('测试账户A');
    expect(wrapper.find('#ov-block-tasks .fp-row-title').attributes('title')).toBe(longPrompt);
  });
});