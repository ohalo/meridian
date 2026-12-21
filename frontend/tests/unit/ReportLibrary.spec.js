/* global describe, it, expect, vi, beforeEach */
import { mount } from '@vue/test-utils';
import ReportLibrary from '@/pages/ReportLibrary.vue';
import { fetchReportLibrary } from '@/api/report';

vi.mock('@/api/report', () => ({
  fetchReportLibrary: vi.fn()
}));

vi.mock('@/lib/returnUnits', () => ({
  returnToPctPoints: (v) => (v == null ? null : Number(v))
}));

function deferred() {
  let resolve;
  let reject;
  const promise = new Promise((res, rej) => { resolve = res; reject = rej; });
  return { promise, resolve, reject };
}

async function flushPromises(times = 8) {
  for (let i = 0; i < times; i += 1) {
    await Promise.resolve();
  }
}

function item(key) {
  return {
    report_key: key, source: 'job', id: key, name: key, strategy_name: 's',
    status: 'FINISHED', metrics: {}, period: [], created_at: '2026-12-17T10:00:00'
  };
}

function mountLibrary() {
  return mount(ReportLibrary, {
    shallow: true,
    global: {
      mocks: {
        $route: { query: {} },
        $router: { replace: vi.fn(() => Promise.resolve()) }
      }
    }
  });
}

describe('ReportLibrary 请求竞态守卫（reqSeq）', () => {
  beforeEach(() => {
    fetchReportLibrary.mockReset();
  });

  it('过期响应被丢弃：仅最新序号的请求结果被渲染', async () => {
    const d1 = deferred();
    const d2 = deferred();
    const d3 = deferred();
    const queue = [d1, d2, d3];
    fetchReportLibrary.mockImplementation(() => queue.shift().promise);

    const wrapper = mountLibrary();
    await flushPromises();
    // 挂载触发的首次请求：正常提交
    d1.resolve({ items: [item('first')], total: 1 });
    await flushPromises();
    expect(wrapper.vm.items.map((i) => i.report_key)).toEqual(['first']);

    // 连发两次请求（旧 p1 在后、新 p2 在前返回）——旧响应必须整包丢弃
    const p1 = wrapper.vm.fetchList(); // 较早序号
    const p2 = wrapper.vm.fetchList(); // 最新序号
    await flushPromises();
    d3.resolve({ items: [item('latest')], total: 1 });
    await p2;
    await flushPromises();
    expect(wrapper.vm.items.map((i) => i.report_key)).toEqual(['latest']);

    d2.resolve({ items: [item('stale')], total: 1 });
    await p1;
    await flushPromises();
    // 迟到旧响应不得覆盖最新结果
    expect(wrapper.vm.items.map((i) => i.report_key)).toEqual(['latest']);
    expect(wrapper.vm.loading).toBe(false);
    wrapper.unmount();
  });

  it('被取代请求的失败不污染错误态', async () => {
    const dMount = deferred();
    const dSlow = deferred(); // 较早序号：稍后 reject
    const dFast = deferred(); // 最新序号：成功
    const queue = [dMount, dSlow, dFast];
    fetchReportLibrary.mockImplementation(() => queue.shift().promise);

    const wrapper = mountLibrary();
    await flushPromises();
    dMount.resolve({ items: [item('ok')], total: 1 });
    await flushPromises();

    const p1 = wrapper.vm.fetchList(); // 较早序号（稍后 reject）
    const p2 = wrapper.vm.fetchList(); // 最新序号（成功）
    await flushPromises();
    dFast.resolve({ items: [item('latest')], total: 1 });
    await p2;
    dSlow.reject(new Error('boom'));
    await p1;
    await flushPromises();
    expect(wrapper.vm.errorMessage).toBe('');
    expect(wrapper.vm.items.map((i) => i.report_key)).toEqual(['latest']);
    wrapper.unmount();
  });
});