/* W2-B Logs 页 mount spec（规格 2026-12-19-meridian-w2-marketdata-brief.md §3）。
   钉：①真实契约灌数（GET /api/market-data/logs 实测形状）后关键 DOM 在场；
   ②新能力：级别 chips 当前页本地过滤+计数 / task_status 汇总 / 关键字 mark 分段高亮（禁 v-html）
     / 相对龄期+绝对 :title / 分页条 mono 页码+总条数常驻；
   ③API 调用串与参数逐字未变（toHaveBeenCalledWith）。axios 全 mock，不依赖后端在跑。 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { mount, flushPromises } from '@vue/test-utils';
import Logs from '@/pages/MarketData/Logs.vue';
import axiosInstance from '@/utils/axios';

vi.mock('@/utils/axios', () => ({
  default: { get: vi.fn(), post: vi.fn(), delete: vi.fn(), put: vi.fn() }
}));

const NOW = Date.now();
const iso = (msAgo) => new Date(NOW - msAgo).toISOString();

// 实测契约形状（2026-12-19）：logs<{log_id,level,message,source,task_id,task_status,task_type,timestamp}>
// + total/limit/offset；level ∈ INFO|WARNING|ERROR；task_status ∈ success|failed|running
const LOG_ROWS = [
  { log_id: 'lg-1', level: 'INFO', message: '分析完成：处理 5542 只股票', source: 'auto',
    task_id: 'tk-1', task_status: 'success', task_type: 'analyze', timestamp: iso(3 * 60 * 1000) },
  { log_id: 'lg-2', level: 'WARNING', message: 'bond 数量为 0，跳过债券数据', source: 'cron',
    task_id: 'tk-1', task_status: 'success', task_type: 'full', timestamp: iso(2 * 3600 * 1000) },
  { log_id: 'lg-3', level: 'ERROR', message: '下载失败：网络超时', source: 'manual',
    task_id: 'tk-2', task_status: 'failed', task_type: 'full', timestamp: iso(30 * 60 * 1000) }
];
const PAGE = { logs: LOG_ROWS, total: 47, limit: 10, offset: 0 };

const wrappers = [];

function mountLogs() {
  const wrapper = mount(Logs);
  wrappers.push(wrapper);
  return wrapper;
}

describe('MarketDataLogs（W2-B · CI 日志控制台）', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    axiosInstance.get.mockResolvedValue({ data: PAGE });
    axiosInstance.delete.mockResolvedValue({ data: { ok: true } });
  });

  afterEach(() => {
    wrappers.splice(0).forEach((w) => w.unmount());
  });

  it('真实契约灌数：关键 DOM 在场，GET 调用串与参数逐字未变', async () => {
    const wrapper = mountLogs();
    await flushPromises();

    expect(axiosInstance.get)
      .toHaveBeenCalledWith('/api/market-data/logs', { params: { limit: 10, offset: 0 } });
    expect(wrapper.find('.doc-title').text()).toBe('运行日志');
    expect(wrapper.findAll('.table tbody tr')).toHaveLength(3);
    expect(wrapper.find('.level-info').exists()).toBe(true);
    expect(wrapper.find('.level-warning').exists()).toBe(true);
    expect(wrapper.find('.level-error').exists()).toBe(true);
    // 可达性钉：表头必须承 scope=col
    const heads = wrapper.findAll('thead th');
    expect(heads.length).toBe(5);
    expect(heads.at(0).attributes('scope'), '表头缺 scope=col').toBe('col');
    expect(heads.at(4).attributes('scope'), '表头缺 scope=col').toBe('col');
  });

  it('级别 chips：计数 + 当前页本地过滤 + 再击取消 + 多选', async () => {
    const wrapper = mountLogs();
    await flushPromises();

    const chips = wrapper.findAll('.chip');
    expect(chips).toHaveLength(4); // 全部 / INFO / WARNING / ERROR
    expect(chips[0].text()).toContain('全部');
    expect(chips[1].text()).toContain('INFO');
    expect(chips[1].text()).toContain('1');
    expect(chips[2].text()).toContain('WARNING');

    await chips[2].trigger('click');
    expect(wrapper.findAll('.table tbody tr')).toHaveLength(1);
    expect(wrapper.find('.table tbody tr').text()).toContain('bond');

    await chips[2].trigger('click'); // 再击取消 → 复原
    expect(wrapper.findAll('.table tbody tr')).toHaveLength(3);

    await chips[1].trigger('click'); // 多选 INFO + ERROR
    await chips[3].trigger('click');
    expect(wrapper.findAll('.table tbody tr')).toHaveLength(2);
  });

  it('task_status 汇总：success/failed/running 计数（当前页）', async () => {
    const wrapper = mountLogs();
    await flushPromises();

    const summary = wrapper.find('.task-status-summary');
    expect(summary.exists()).toBe(true);
    expect(summary.text()).toContain('成功 2');
    expect(summary.text()).toContain('失败 1');
    expect(summary.text()).toContain('运行 0');
    expect(summary.find('.tss-running').classes()).toContain('is-zero'); // 0 值不着色
  });

  it('关键字高亮：mark 分段渲染；关键字含 HTML 也只作文本（禁 v-html）', async () => {
    const wrapper = mountLogs();
    await flushPromises();
    const input = wrapper.find('.kw-input');

    await input.setValue('失败');
    const errorRow = wrapper.findAll('.log-message')[2];
    expect(errorRow.find('mark').exists()).toBe(true);
    expect(errorRow.find('mark').text()).toBe('失败');
    expect(wrapper.findAll('.log-message')[0].find('mark').exists()).toBe(false);

    await input.setValue('<b>x</b>');
    expect(wrapper.find('.log-message b').exists()).toBe(false);
    expect(wrapper.find('.log-message').html()).not.toContain('<b>');
  });

  it('时间戳：相对龄期显示 + 绝对值挂 :title', async () => {
    const wrapper = mountLogs();
    await flushPromises();

    const timeCell = wrapper.findAll('.table tbody tr')[0].find('.cell-time');
    expect(timeCell.text()).toBe('3 分钟前');
    const title = timeCell.attributes('title');
    expect(title).toBeTruthy();
    expect(title).toContain(String(new Date().getFullYear())); // 绝对值含年
    expect(title).not.toBe('3 分钟前');
  });

  it('分页条：mono 页码 + 总条数常驻；翻页 API 参数逐字未变', async () => {
    const wrapper = mountLogs();
    await flushPromises();

    const pager = wrapper.find('.pager');
    expect(pager.text()).toContain('第 01 / 05');
    expect(pager.text()).toContain('共 47 条');

    await pager.findAll('button')[1].trigger('click'); // 下一页
    await flushPromises();
    expect(axiosInstance.get)
      .toHaveBeenLastCalledWith('/api/market-data/logs', { params: { limit: 10, offset: 10 } });
    expect(wrapper.find('.pager').text()).toContain('第 02 / 05');
  });

  it('清空流程：确认弹框 → DELETE /api/market-data/logs → 列表归零', async () => {
    const wrapper = mountLogs();
    await flushPromises();

    const clearBtn = wrapper.findAll('button').find((b) => b.text() === '清空');
    await clearBtn.trigger('click');
    expect(wrapper.find('.dialog').exists()).toBe(true);

    await wrapper.find('.dialog-footer .btn-danger').trigger('click');
    await flushPromises();
    expect(axiosInstance.delete).toHaveBeenCalledWith('/api/market-data/logs');
    expect(wrapper.find('.dialog').exists()).toBe(false);
    expect(wrapper.find('.empty-state').text()).toContain('暂无日志');
  });
});
