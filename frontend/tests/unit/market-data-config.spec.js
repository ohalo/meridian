/* W2-B Config 页 mount spec（规格 2026-12-19-meridian-w2-marketdata-brief.md §3）。
   钉：①真实契约灌数（cron/config enabled 为 int 0/1）后表单回显与关键 DOM 在场；
   ②新能力：cron 人类读（常见形直译/不中回落原文+自定义徽）/ dirty 标记（徽+保存钮 disabled）
     / 分区锚条 / hasRunningTask 状态带；
   ③API 调用串与参数逐字未变（含 PUT 写回口径：enabled 读出 Boolean 后原样写回）。
   子组件（TaskProgress/ConfirmDialog/SuccessDialog）以 stub 钉 props/事件签名，不依赖后端在跑。 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { mount, flushPromises } from '@vue/test-utils';
import Config from '@/pages/MarketData/Config.vue';
import axiosInstance from '@/utils/axios';

vi.mock('@/utils/axios', () => ({
  default: { get: vi.fn(), post: vi.fn(), delete: vi.fn(), put: vi.fn() }
}));

// 实测契约（2026-12-19）：{ cron_expression, enabled: int 0/1, id, task_type, updated_at }
const CRON_CONFIG = {
  cron_expression: '0 4 1 * *',
  enabled: 1,
  id: 1,
  task_type: 'full',
  updated_at: '2026-12-18T20:11:22'
};

const STUBS = {
  TaskProgress: { name: 'TaskProgress', props: ['taskId'], template: '<div class="tp-stub"></div>' },
  ConfirmDialog: {
    name: 'ConfirmDialog',
    props: ['message'],
    emits: ['confirm', 'cancel'],
    template: '<div class="cd-stub">{{ message }}' +
      '<button class="cd-confirm" @click="$emit(\'confirm\')">确认</button>' +
      '<button class="cd-cancel" @click="$emit(\'cancel\')">取消</button></div>'
  },
  SuccessDialog: {
    name: 'SuccessDialog',
    props: ['message'],
    emits: ['close'],
    template: '<div class="sd-stub">{{ message }}</div>'
  }
};

const wrappers = [];

function mountConfig({ cron = CRON_CONFIG, running = { task: null } } = {}) {
  axiosInstance.get.mockImplementation((url) => {
    if (url === '/api/market-data/cron/config') return Promise.resolve({ data: cron });
    if (url === '/api/market-data/tasks/running') return Promise.resolve({ data: running });
    return Promise.resolve({ data: {} });
  });
  const wrapper = mount(Config, { global: { stubs: STUBS } });
  wrappers.push(wrapper);
  return wrapper;
}

describe('MarketDataConfig（W2-B · 调度设置表单）', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    axiosInstance.post.mockResolvedValue({ data: {} });
    axiosInstance.put.mockResolvedValue({ data: { ok: true } });
  });

  afterEach(() => {
    wrappers.splice(0).forEach((w) => w.unmount());
    vi.unstubAllGlobals();
  });

  it('真实契约灌数：表单回显（enabled int→Boolean），GET 调用串逐字未变', async () => {
    const wrapper = mountConfig();
    await flushPromises();

    expect(axiosInstance.get).toHaveBeenCalledWith('/api/market-data/cron/config');
    expect(axiosInstance.get).toHaveBeenCalledWith('/api/market-data/tasks/running');
    expect(wrapper.find('input[type="text"]').element.value).toBe('0 4 1 * *');
    expect(wrapper.find('input[type="checkbox"]').element.checked).toBe(true);
    expect(wrapper.find('.doc-title').text()).toBe('下载配置');
  });

  it('cron 人类读：常见 5 段形直译；不中回落原文并标「自定义」', async () => {
    const wrapper = mountConfig();
    await flushPromises();

    expect(wrapper.find('.cron-read').text()).toContain('每月 1 日 04:00');
    expect(wrapper.find('.custom-mark').exists()).toBe(false);

    const input = wrapper.find('input[type="text"]');
    await input.setValue('30 8 * * 1');
    expect(wrapper.find('.cron-read').text()).toContain('每周一 08:30');

    await input.setValue('0 0 * * *');
    expect(wrapper.find('.cron-read').text()).toContain('每天 00:00');

    await input.setValue('0 0 1 1 *');
    expect(wrapper.find('.cron-read').text()).toContain('每年 1 月 1 日 00:00');

    await input.setValue('*/5 * * * *');
    expect(wrapper.find('.cron-read').text()).toContain('*/5 * * * *');
    expect(wrapper.find('.custom-mark').exists()).toBe(true);
  });

  it('dirty 标记：加载后 clean（保存钮 disabled）→ 编辑后徽在场且保存可点', async () => {
    const wrapper = mountConfig();
    await flushPromises();

    const saveBtn = wrapper.findAll('button').find((b) => b.text().includes('保存配置'));
    expect(saveBtn.attributes('disabled')).toBeDefined();
    expect(wrapper.find('.dirty-badge').exists()).toBe(false);

    await wrapper.find('input[type="text"]').setValue('0 4 2 * *');
    expect(wrapper.find('.dirty-badge').exists()).toBe(true);
    expect(saveBtn.attributes('disabled')).toBeUndefined();
  });

  it('保存：PUT 串与请求体口径逐字未变（enabled 写回仍为 Boolean）→ 快照更新 dirty 消除', async () => {
    vi.stubGlobal('alert', vi.fn());
    const wrapper = mountConfig();
    await flushPromises();

    await wrapper.find('input[type="text"]').setValue('0 4 2 * *');
    const saveBtn = wrapper.findAll('button').find((b) => b.text().includes('保存配置'));
    await saveBtn.trigger('click');
    await flushPromises();

    expect(axiosInstance.put).toHaveBeenCalledWith('/api/market-data/cron/config', {
      cron_expression: '0 4 2 * *',
      enabled: true, // int 0/1 读出为 Boolean，写回口径不变（红线：请求体逐字保留）
      id: 1,
      task_type: 'full',
      updated_at: '2026-12-18T20:11:22'
    });
    expect(wrapper.find('.dirty-badge').exists()).toBe(false);
    const after = wrapper.findAll('button').find((b) => b.text().includes('保存配置'));
    expect(after.attributes('disabled')).toBeDefined();
  });

  it('hasRunningTask：状态带 + 表单/触发锁定 + TaskProgress 接管', async () => {
    const wrapper = mountConfig({
      running: { task: { task_id: 'tk-9', status: 'running' } }
    });
    await flushPromises();

    expect(wrapper.find('.status-band').text()).toContain('运行');
    expect(wrapper.find('.band-running').exists()).toBe(true);
    expect(wrapper.find('input[type="checkbox"]').attributes('disabled')).toBeDefined();
    const dlBtn = wrapper.findAll('button').find((b) => b.text().includes('下载'));
    expect(dlBtn.text()).toContain('下载中');
    expect(dlBtn.attributes('disabled')).toBeDefined();
    expect(wrapper.findComponent({ name: 'TaskProgress' }).props('taskId')).toBe('tk-9');
  });

  it('手动下载：POST 体逐字未变；need_confirm → 确认框 → force:true 再 POST', async () => {
    axiosInstance.post.mockResolvedValue({
      data: { need_confirm: true, message: '当月数据包已存在，仍要继续？' }
    });
    const wrapper = mountConfig();
    await flushPromises();

    const dlBtn = wrapper.findAll('button').find((b) => b.text().includes('开始全量下载'));
    await dlBtn.trigger('click');
    await flushPromises();
    expect(axiosInstance.post).toHaveBeenCalledWith('/api/market-data/download/full', { force: false });
    expect(wrapper.find('.cd-stub').exists()).toBe(true);

    await wrapper.find('.cd-confirm').trigger('click');
    await flushPromises();
    expect(axiosInstance.post)
      .toHaveBeenLastCalledWith('/api/market-data/download/full', { force: true });
    expect(wrapper.find('.cd-stub').exists()).toBe(false);
  });

  it('手动下载：返回 task_id → TaskProgress 以原 props 签名接管', async () => {
    axiosInstance.post.mockResolvedValue({ data: { task_id: 'tk-9' } });
    const wrapper = mountConfig();
    await flushPromises();

    const dlBtn = wrapper.findAll('button').find((b) => b.text().includes('开始全量下载'));
    await dlBtn.trigger('click');
    await flushPromises();
    expect(axiosInstance.post).toHaveBeenCalledWith('/api/market-data/download/full', { force: false });
    const tp = wrapper.findComponent({ name: 'TaskProgress' });
    expect(tp.exists()).toBe(true);
    expect(tp.props('taskId')).toBe('tk-9');
  });

  it('分区锚条：定时任务 / 手动下载 两锚在场', async () => {
    const wrapper = mountConfig();
    await flushPromises();

    const links = wrapper.findAll('.anchor-link');
    expect(links).toHaveLength(2);
    expect(links[0].attributes('href')).toBe('#mdb-cron-section');
    expect(links[1].attributes('href')).toBe('#mdb-download-section');
    expect(wrapper.find('#mdb-cron-section').exists()).toBe(true);
    expect(wrapper.find('#mdb-download-section').exists()).toBe(true);
  });
});
