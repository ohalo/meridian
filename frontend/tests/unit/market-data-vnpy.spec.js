/* W2-D Vnpy.vue mount spec（docs/superpowers/plans/2026-12-19-meridian-w2-marketdata-brief.md §3）。
   钉：① 真实契约灌数后关键 DOM 在场（头条带/分布表/日志控制台/编辑式空态）；
   ② 新能力行为：表头本地排序 toggle / 占比条 / 日志级别着色 / busy 互斥；
   ③ API 调用串与参数逐字未变（stats/running-task/logs/cancel/refresh-stats/import 六端点
      toHaveBeenCalledWith）；
   ④ 图表红线：readChartTokens / seriesCycle / onThemeFlip 主题联动不得丢。
   全部 API 走 vi.mock——不依赖后端在跑。 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { mount, flushPromises } from '@vue/test-utils';
import Vnpy from '@/pages/MarketData/Vnpy.vue';
import axiosInstance from '@/utils/axios';
import { readChartTokens, seriesCycle, onThemeFlip } from '@/theme/chartTheme';

vi.mock('@/utils/axios', () => ({
  default: { get: vi.fn(), post: vi.fn(), delete: vi.fn(), put: vi.fn() }
}));

vi.mock('@/theme/chartTheme', () => ({
  readChartTokens: vi.fn(() => ({
    surface: '#FBFBF9', surface2: '#F3F3F0', ink: '#111111', ink2: '#555550',
    ink3: '#6E6E68', hairline: '#E3E3E0', rule: '#111111', accent: '#1D4F91',
    gold: '#8A6524', up: '#B93A2B', down: '#1E7B4C',
    s1: '#1D4F91', s2: '#9A742E', s3: '#1F6F6B', s4: '#55606E'
  })),
  seriesCycle: vi.fn((t, i) => ['#1D4F91', '#9A742E', '#1F6F6B', '#55606E', '#6E6E68'][i % 5]),
  onThemeFlip: vi.fn()
}));

// 真实契约形状（GET /api/market-data/vnpy/stats，2026-12-19 实测字段）
const STATS = {
  contract_count: 7710,
  exchange_count: 4,
  min_date: '2010-01-04 09:00:00',
  max_date: '2026-12-18 15:00:00',
  total_rows: 48200000,
  updated_at: '2026-12-18T22:10:05',
  by_exchange: [
    { exchange: 'CFFEX', contracts: 210, rows: 22100000, min_dt: '2010-04-16 09:00:00', max_dt: '2026-12-18 15:00:00' },
    { exchange: 'SHFE', contracts: 3200, rows: 15300000, min_dt: '2010-01-04 09:00:00', max_dt: '2026-12-18 15:00:00' },
    { exchange: 'DCE', contracts: 2400, rows: 6100000, min_dt: '2010-01-08 21:00:00', max_dt: '2026-12-18 15:00:00' },
    { exchange: 'CZCE', contracts: 1900, rows: 4700000, min_dt: '2010-01-11 09:00:00', max_dt: '2026-12-18 15:00:00' }
  ]
};

// 实测默认视图：全 0 / 空数组（未导入）——空态即首屏
const EMPTY_STATS = {
  contract_count: 0,
  exchange_count: 0,
  min_date: null,
  max_date: null,
  total_rows: 0,
  updated_at: null,
  by_exchange: []
};

const CONFIRM_STUB = {
  props: ['message'],
  template: '<div class="confirm-stub">{{ message }}<button class="stub-confirm" @click="$emit(\'confirm\')">确定</button></div>'
};
const TASK_STUB = {
  props: ['taskId', 'cancelable'],
  template: '<div class="task-stub" :data-task="taskId"><button class="stub-cancel" @click="$emit(\'cancel\')">取消</button></div>'
};

function fakeCtx() {
  return {
    scale: vi.fn(), beginPath: vi.fn(), moveTo: vi.fn(), lineTo: vi.fn(), arc: vi.fn(),
    closePath: vi.fn(), fill: vi.fn(), stroke: vi.fn(), fillRect: vi.fn(), fillText: vi.fn()
  };
}

function routeGet(handler) {
  axiosInstance.get.mockImplementation((url, cfg) =>
    Promise.resolve({ data: handler(url, cfg) }));
}

const wrappers = [];
function mountPage() {
  const wrapper = mount(Vnpy, {
    global: { stubs: { ConfirmDialog: CONFIRM_STUB, TaskProgress: TASK_STUB } }
  });
  wrappers.push(wrapper);
  return wrapper;
}

function buttonByText(wrapper, text) {
  return wrapper.findAll('button').find((b) => b.text().includes(text));
}

describe('W2-D Vnpy.vue（接口管道健康页）', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    HTMLCanvasElement.prototype.getContext = vi.fn(() => fakeCtx());
  });

  afterEach(() => {
    vi.useRealTimers();
    wrappers.splice(0).forEach((w) => w.unmount());
  });

  it('空态即首屏：stats 全 0 → 编辑式空态在场，分布表/头条带不渲染', async () => {
    routeGet((url) => {
      if (url === '/api/market-data/vnpy/stats') return EMPTY_STATS;
      return {};
    });
    const wrapper = mountPage();
    await flushPromises();

    expect(wrapper.find('.empty-section').exists(), '空态区块不在场').toBe(true);
    expect(wrapper.text()).toContain('尚未导入');
    expect(wrapper.text()).toContain('期货数据导入');
    expect(wrapper.find('.headline-band').exists()).toBe(false);
    expect(wrapper.find('.data-table').exists()).toBe(false);
    // 报头管道状态语（由既有 state 派生）
    expect(wrapper.text()).toContain('未导入');
    // 空态禁再挂 kicker 小标：header meta「未导入」+ 结论句「尚未导入」已说两遍，
    // 第三处同义小标（曾是英文「No data」）是纯重复——与 W6 eyebrow 去重同判例
    expect(wrapper.find('.empty-body .sec-eyebrow').exists(), '空态不得再挂同义 kicker').toBe(false);
    // 空态文案必须全中文：英文裸标签（No data / N/A 这类）即违例
    expect(wrapper.get('.empty-body').text()).not.toMatch(/\bno data\b|\bn\/a\b|\bempty\b/i);
  });

  it('真实契约灌数：头条带大字 + 覆盖区间 + 分布表千分位/区间/占比条在场', async () => {
    routeGet((url) => {
      if (url === '/api/market-data/vnpy/stats') return STATS;
      return {};
    });
    const wrapper = mountPage();
    await flushPromises();

    // 头条带：总行数（千分位）+ 覆盖区间（两处大字封顶）
    expect(wrapper.find('.headline-band').exists()).toBe(true);
    expect(wrapper.find('.headline-num.gold').text()).toBe('48,200,000');
    expect(wrapper.text()).toContain('2010-01-04 ~ 2026-12-18');
    expect(wrapper.findAll('.kv-row')).toHaveLength(2);
    expect(wrapper.text()).toContain('7,710');

    // 分布表：4 行 hairline，rows 千分位，区间列取 min_dt~max_dt 前 10 位
    const rows = wrapper.findAll('.data-table tbody tr');
    expect(rows).toHaveLength(4);
    expect(wrapper.text()).toContain('22,100,000');
    expect(rows[0].findAll('td')[4].text()).toBe('2010-04-16 ~ 2026-12-18');

    // 占比条＝rows / sum(rows)：CFFEX 22.1M/48.2M ≈ 45.9%
    const firstFill = wrapper.findAll('.share-fill')[0];
    expect(firstFill.attributes('style')).toMatch(/width: 45\.85/);
    expect(wrapper.findAll('.share-num')[0].text()).toBe('45.9%');
  });

  it('表头本地排序：同键 toggle 升降、异键重置默认方向，且不动 API', async () => {
    routeGet((url) => {
      if (url === '/api/market-data/vnpy/stats') return STATS;
      return {};
    });
    const wrapper = mountPage();
    await flushPromises();

    const names = () => wrapper.findAll('.data-table tbody tr td.ex-name').map((td) => td.text());
    // 默认 rows desc（与后端 rows DESC 同序）
    expect(names()[0]).toBe('CFFEX');

    const sortableThs = () => wrapper.findAll('.data-table thead th.sortable'); // 交易所 / 合约数 / 行数
    const sortBtn = (i) => sortableThs().at(i).find('button.th-sort');
    expect(sortableThs().at(1).attributes('scope'), '排序 th 缺 scope=col').toBe('col');
    expect(sortBtn(1).exists(), '排序表头非真 button＝键盘不可达').toBe(true);

    await sortBtn(1).trigger('click'); // 合约数 desc → SHFE 3200 居首
    expect(sortableThs().at(1).attributes('aria-sort')).toBe('descending');
    expect(names()[0]).toBe('SHFE');
    await sortBtn(1).trigger('click'); // toggle asc → CFFEX 210 居首
    expect(sortableThs().at(1).attributes('aria-sort')).toBe('ascending');
    expect(names()[0]).toBe('CFFEX');

    await sortBtn(0).trigger('click'); // 交易所 asc（localeCompare）
    expect(names()).toEqual(['CFFEX', 'CZCE', 'DCE', 'SHFE']);

    // 排序纯本地：stats 拉取仍只发生一次
    expect(axiosInstance.get).toHaveBeenCalledTimes(2); // stats + running-task
  });

  it('图表红线：onThemeFlip 订阅 + 重绘现场读令牌 + seriesCycle 切片色（canvas 在场）', async () => {
    routeGet((url) => {
      if (url === '/api/market-data/vnpy/stats') return STATS;
      return {};
    });
    const wrapper = mountPage();
    await flushPromises();
    await wrapper.vm.$nextTick();
    await wrapper.vm.$nextTick();

    expect(wrapper.find('canvas').exists(), 'canvas 图表被删').toBe(true);
    expect(onThemeFlip, '主题翻面订阅丢失').toHaveBeenCalled();
    expect(onThemeFlip.mock.calls[0].length).toBe(2);
    expect(typeof onThemeFlip.mock.calls[0][1]).toBe('function');
    expect(readChartTokens, '重绘未现场读取图表令牌').toHaveBeenCalled();
    expect(seriesCycle, '切片色未走系列循环').toHaveBeenCalled();
  });

  it('API 串逐字未变：running-task 命中 → 日志轮询/取消 + 刷新 + 导入六端点全钉', async () => {
    routeGet((url) => {
      if (url === '/api/market-data/vnpy/stats') return STATS;
      if (url === '/api/market-data/vnpy/running-task') return { task_id: 'task-9' };
      if (url === '/api/market-data/tasks/task-9/logs') {
        return { logs: [{ level: 'INFO', message: 'import started' }, { level: 'ERROR', message: 'disk full' }] };
      }
      return {};
    });
    axiosInstance.post.mockResolvedValue({ data: { task_id: 'task-1' } });

    vi.useFakeTimers();
    const wrapper = mountPage();
    await flushPromises();

    // running-task 命中 → TaskProgress props 逐字（task-id/cancelable）+ 取消按钮在场
    expect(wrapper.find('.task-stub').attributes('data-task')).toBe('task-9');
    expect(axiosInstance.get).toHaveBeenCalledWith('/api/market-data/vnpy/running-task');
    expect(axiosInstance.get).toHaveBeenCalledWith('/api/market-data/vnpy/stats');
    // busy 互斥：importing=true → 刷新钮 disabled、导入钮文案切换
    expect(buttonByText(wrapper, '刷新统计').attributes('disabled')).toBeDefined();
    expect(buttonByText(wrapper, '导入中...')).toBeTruthy();

    // 日志轮询（2s 一拍）→ 串与参数逐字；日志条渲染 + 级别着色
    await vi.advanceTimersByTimeAsync(2000);
    expect(axiosInstance.get).toHaveBeenCalledWith('/api/market-data/tasks/task-9/logs', { params: { limit: 200 } });
    expect(wrapper.find('.log-container').exists()).toBe(true);
    const levels = wrapper.findAll('.log-level').map((n) => n.text());
    expect(levels).toContain('INFO');
    expect(levels).toContain('ERROR');
    const danger = wrapper.findAll('.log-level.log-danger');
    expect(danger).toHaveLength(1);
    expect(danger[0].text()).toBe('ERROR');
    // 行 :title 挂原始串（含级别前缀），正文与级别分离渲染
    expect(danger[0].element.closest('.log-line').getAttribute('title')).toBe('[ERROR] disk full');

    // 取消任务 → POST cancel/{task_id}（串逐字）
    await buttonByText(wrapper, '取消任务').trigger('click');
    await flushPromises();
    expect(axiosInstance.post).toHaveBeenCalledWith('/api/market-data/vnpy/cancel/task-9');
    expect(wrapper.find('.task-stub').exists()).toBe(false);

    // 刷新统计 → POST refresh-stats 后再 GET stats
    await buttonByText(wrapper, '刷新统计').trigger('click');
    await flushPromises();
    expect(axiosInstance.post).toHaveBeenCalledWith('/api/market-data/vnpy/refresh-stats');
    expect(axiosInstance.get).toHaveBeenCalledWith('/api/market-data/vnpy/stats');

    // 导入 → 确认框（message 逐字）→ POST import
    await buttonByText(wrapper, '期货数据导入').trigger('click');
    expect(wrapper.find('.confirm-stub').exists()).toBe(true);
    expect(wrapper.find('.confirm-stub').text()).toContain('meridian.dbbardata');
    await wrapper.find('.stub-confirm').trigger('click');
    await flushPromises();
    expect(axiosInstance.post).toHaveBeenCalledWith('/api/market-data/vnpy/import');
  });
});
