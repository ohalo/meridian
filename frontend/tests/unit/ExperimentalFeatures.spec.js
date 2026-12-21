/* global describe, it, expect, vi, beforeEach, afterEach */
import { mount } from '@vue/test-utils';
import SystemInit from '@/components/ExperimentalFeatures.vue';
import axiosInstance from '@/utils/axios';

vi.mock('@/utils/axios', () => ({
  default: { get: vi.fn() }
}));

function deferred() {
  let resolve;
  let reject;
  const promise = new Promise((res, rej) => { resolve = res; reject = rej; });
  return { promise, resolve, reject };
}

async function flushPromises(times = 12) {
  for (let i = 0; i < times; i += 1) {
    await Promise.resolve();
  }
}

function mountInit(replaceSpy) {
  return mount(SystemInit, {
    global: { mocks: { $router: { replace: replaceSpy } } }
  });
}

describe('ExperimentalFeatures（系统初始化引导页）bundle 轮询', () => {
  let replaceSpy;

  beforeEach(() => {
    axiosInstance.get.mockReset();
    replaceSpy = vi.fn(() => Promise.resolve());
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it('bundle 就绪即跳转数据总览', async () => {
    axiosInstance.get.mockResolvedValue({ data: { status: 'ready' } });
    const wrapper = mountInit(replaceSpy);
    await flushPromises();
    expect(replaceSpy).toHaveBeenCalledWith({ name: 'overview-home' });
    wrapper.unmount();
  });

  it('卸载后迟到的 ready 响应不再 $router.replace（unmounted 守卫）', async () => {
    const pending = deferred();
    axiosInstance.get.mockReturnValue(pending.promise);

    const wrapper = mountInit(replaceSpy);
    await flushPromises(); // 首次 getBundleStatus 在途
    wrapper.unmount();     // 用户点导航离开 '/'
    pending.resolve({ data: { status: 'ready' } }); // 迟到响应
    await flushPromises();
    expect(replaceSpy).not.toHaveBeenCalled();
  });

  it('失败计数在成功路径清零——零星超时不触发"连续 3 次"停轮询', async () => {
    vi.useFakeTimers();
    const calls = [];
    axiosInstance.get.mockImplementation(() => {
      const d = deferred();
      calls.push(d);
      return d.promise;
    });

    const wrapper = mountInit(replaceSpy);
    await flushPromises();
    // 调用序：#0 checkBundleAndEnter（失败→开始轮询）
    //        #1 首次轮询失败(1)  #2 失败(2)  #3 成功→清零
    //        #4 失败(1)  #5 失败(2) → 计数未达 3，轮询必须仍存活
    calls[0].reject(new Error('timeout'));
    await flushPromises();
    expect(calls.length).toBe(2); // startBundlePolling 立即拉一次

    calls[1].reject(new Error('timeout'));
    await flushPromises();
    await vi.advanceTimersByTimeAsync(1000);
    calls[2].reject(new Error('timeout'));
    await flushPromises();

    await vi.advanceTimersByTimeAsync(1000);
    calls[3].resolve({ data: { status: 'downloading', progress: { percent: 50 } } });
    await flushPromises();

    await vi.advanceTimersByTimeAsync(1000);
    calls[4].reject(new Error('timeout'));
    await flushPromises();
    await vi.advanceTimersByTimeAsync(1000);
    calls[5].reject(new Error('timeout'));
    await flushPromises();

    // 成功已清零：此时计数为 2 < 3，interval 仍在（若为累计计数则已停）
    expect(wrapper.vm.bundlePollFailures).toBe(2);
    expect(vi.getTimerCount()).toBe(1);
    wrapper.unmount();
    expect(vi.getTimerCount()).toBe(0); // beforeUnmount 清 interval
  });

  it('bundle status=failed：进度行挂 .error（danger+✕ 纪律）且停轮询', async () => {
    axiosInstance.get.mockResolvedValue({ data: { status: 'failed', message: '网络中断' } });
    const wrapper = mountInit(replaceSpy);
    await flushPromises();
    const el = wrapper.find('.init-progress');
    expect(el.classes()).toContain('error');
    expect(el.text()).toContain('网络中断');
    expect(replaceSpy).not.toHaveBeenCalled();
    wrapper.unmount();
  });

  it('轮询连续 3 次异常：error 文案取代 muted 假 idle（fake-idle 修复）', async () => {
    vi.useFakeTimers();
    axiosInstance.get.mockRejectedValue(new Error('timeout'));
    const wrapper = mountInit(replaceSpy);
    await flushPromises();                      // #0 checkBundleAndEnter 失败→轮询；#1 失败(1)
    await vi.advanceTimersByTimeAsync(1000);    // #2 失败(2)
    await flushPromises();
    await vi.advanceTimersByTimeAsync(1000);    // #3 失败(3)→停轮询+error 文案
    await flushPromises();
    const el = wrapper.find('.init-progress');
    expect(wrapper.vm.bundlePollFailures).toBe(3);
    expect(el.classes()).toContain('error');
    expect(el.text()).toContain('获取失败');
    expect(vi.getTimerCount()).toBe(0);
    wrapper.unmount();
  });
});