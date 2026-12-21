/* W3-D SystemInit（components/ExperimentalFeatures.vue）三态步条 spec
   （docs/superpowers/plans/2026-12-19-meridian-w3-brief.md §2 W3-D/§3）。
   钉：①三态步条（bundle 检查→下载→就绪）契约灌数后在场且状态正确；
   ②慢/挂不空转不误报——首响应在途时步条明说「等待响应」（无假进行中），
   连败 >=3 落「状态未知」，后端 status:'failed' 落「下载失败/中断」；
   ③API 串与参数逐字未变（/api/system/bundle-status + { timeout: 5000 }）；
   ④轮询实况元信息行（零失败计数不渲染计数段——零值降静）。
   axios 走 vi.mock——不依赖后端在跑。写法仿 market-data-packages.spec.js。 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { mount } from '@vue/test-utils';
import SystemInit from '@/components/ExperimentalFeatures.vue';
import axiosInstance from '@/utils/axios';
import { __resetInitStatusForTest } from '@/lib/initStatus';

vi.mock('@/utils/axios', () => ({
  default: { get: vi.fn() }
}));

const wrappers = [];

async function flushPromises(times = 12) {
  for (let i = 0; i < times; i += 1) {
    await Promise.resolve();
  }
}

function mountInit() {
  const wrapper = mount(SystemInit, {
    global: { mocks: { $router: { replace: vi.fn(() => Promise.resolve()) } } }
  });
  wrappers.push(wrapper);
  return wrapper;
}

const stepOf = (wrapper, idx) => wrapper.findAll('.init-step')[idx];

describe('SystemInit 三态步条（W3-D：bundle-status 慢/挂诚实呈现）', () => {
  beforeEach(() => {
    axiosInstance.get.mockReset();
    __resetInitStatusForTest();
  });

  afterEach(() => {
    wrappers.splice(0).forEach((w) => w.unmount());
    vi.useRealTimers();
  });

  it('契约灌数（downloading 50%）后三步步条在场：检查已完成/下载进行中/就绪未开始', async () => {
    /* 实测契约形状：{ status, progress: { percent, downloaded_bytes, total_bytes } } */
    axiosInstance.get.mockResolvedValue({
      data: { status: 'downloading', progress: { percent: 50, downloaded_bytes: 536870912, total_bytes: 1073741824 } }
    });
    const wrapper = mountInit();
    await flushPromises();

    const steps = wrapper.findAll('.init-step');
    expect(steps.length).toBe(3);
    expect(steps[0].text()).toContain('bundle 检查');
    expect(steps[1].text()).toContain('行情下载');
    expect(steps[2].text()).toContain('就绪');

    expect(steps[0].classes()).toContain('state-done');
    expect(steps[1].classes()).toContain('state-active');
    expect(steps[1].text()).toContain('进行中');
    expect(steps[2].classes()).toContain('state-pending');
    expect(steps[2].text()).toContain('未开始');

    /* 既有进度行不回归（冻结锁）+ 元信息行呈轮询实况 */
    expect(wrapper.find('.init-progress').text()).toContain('50.0%');
    expect(wrapper.find('.init-meta').text()).toContain('进度轮询进行中');
  });

  it('API 调用串与参数逐字未变：GET /api/system/bundle-status { timeout: 5000 }', async () => {
    axiosInstance.get.mockResolvedValue({ data: { status: 'ready' } });
    mountInit();
    await flushPromises();
    expect(axiosInstance.get).toHaveBeenCalledWith('/api/system/bundle-status', { timeout: 5000 });
  });

  it('首响应在途（端点慢/挂）：步条明说「等待响应」，下载步不得假进行中', async () => {
    axiosInstance.get.mockReturnValue(new Promise(() => {})); // 永不resolve＝挂
    const wrapper = mountInit();
    await flushPromises();

    expect(stepOf(wrapper, 0).classes()).toContain('state-active');
    expect(stepOf(wrapper, 0).text()).toContain('等待响应');
    expect(stepOf(wrapper, 1).classes()).toContain('state-pending');
    expect(stepOf(wrapper, 1).text()).toContain('未开始');
    expect(wrapper.find('.init-progress.muted').text()).toContain('正在获取下载进度');
    expect(wrapper.find('.init-meta').text()).toContain('等待状态接口首次响应');
  });

  it('解压态：下载步保持进行中并标注「解压中」（实测 message=bundle extracting）', async () => {
    axiosInstance.get.mockResolvedValue({
      data: { status: 'downloading', message: 'bundle extracting', progress: { extracted_bytes: 3145728 } }
    });
    const wrapper = mountInit();
    await flushPromises();

    expect(wrapper.find('.init-progress').text()).toContain('正在解压中');
    expect(stepOf(wrapper, 1).classes()).toContain('state-active');
    expect(stepOf(wrapper, 1).text()).toContain('解压中');
  });

  it('轮询连败 >=3（端点挂）：步条落「状态未知」，不误报成功也不停假进行中', async () => {
    vi.useFakeTimers();
    axiosInstance.get.mockRejectedValue(new Error('timeout'));
    const wrapper = mountInit();
    await flushPromises();                      // #0 首查失败→轮询；#1 失败(1)
    await vi.advanceTimersByTimeAsync(1000);    // #2 失败(2)
    await flushPromises();
    await vi.advanceTimersByTimeAsync(1000);    // #3 失败(3)→停轮询
    await flushPromises();

    expect(stepOf(wrapper, 0).classes()).toContain('state-unknown');
    expect(stepOf(wrapper, 1).classes()).toContain('state-unknown');
    expect(stepOf(wrapper, 0).text()).toContain('状态未知');
    expect(stepOf(wrapper, 2).classes()).toContain('state-pending');
    /* 既有 error 纪律（danger+✕）不回归 */
    expect(wrapper.find('.init-progress').classes()).toContain('error');
    expect(wrapper.find('.init-progress').text()).toContain('获取失败');
    expect(wrapper.find('.init-meta').text()).toContain('轮询已停止');
    expect(wrapper.vm.$router.replace).not.toHaveBeenCalled();
  });

  it('后端明言 status=failed：下载步落「下载失败/中断」，检查步记「未完成」', async () => {
    axiosInstance.get.mockResolvedValue({ data: { status: 'failed', message: '网络中断' } });
    const wrapper = mountInit();
    await flushPromises();

    expect(stepOf(wrapper, 0).classes()).toContain('state-done');
    expect(stepOf(wrapper, 0).text()).toContain('未完成');
    expect(stepOf(wrapper, 1).classes()).toContain('state-halted');
    expect(stepOf(wrapper, 1).text()).toContain('下载失败');
    expect(wrapper.find('.init-progress').classes()).toContain('error');
    expect(wrapper.find('.init-progress').text()).toContain('网络中断');
  });

  it('零值降静：轮询中且零连续失败时元信息行不渲染失败计数段', async () => {
    axiosInstance.get.mockResolvedValue({ data: { status: 'downloading', progress: { percent: 10 } } });
    const wrapper = mountInit();
    await flushPromises();

    const meta = wrapper.find('.init-meta').text();
    expect(meta).toContain('进度轮询进行中');
    expect(meta).not.toContain('连续失败');
  });
});
