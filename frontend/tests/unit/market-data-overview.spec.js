/* MarketData Overview 重写 spec（W2-A 路 A，规格
   docs/superpowers/plans/2026-12-19-meridian-w2-marketdata-brief.md §1 契约 + §2 W2-A）。
   钉：① 真实契约灌数后关键 DOM（doc-mast 规格行 / 头条带 / 品种覆盖 5 行 / 文件清单表）；
   ② 新能力：占比条 pct、龄期徽阈值（>7d warn、>30d danger）、formatSizeHuman 一位小数、
      表头三列升降排序、关键字即时过滤、合计行本地 reduce；
   ③ API 调用串与参数逐字未变（get overview / post analyze auto|manual）；
   ④ 饼图 canvas 退役但 renderChart 保留（无 canvas 即空转，不抛错）。
   axios 全 vi.mock——不依赖后端在跑。 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { mount, flushPromises } from '@vue/test-utils';
import MarketDataOverview from '@/pages/MarketData/Overview.vue';
import axiosInstance from '@/utils/axios';

vi.mock('@/utils/axios', () => ({
  default: { get: vi.fn(), post: vi.fn(), delete: vi.fn(), put: vi.fn() }
}));

// 龄期 fixture：以当前时刻为基准回推，保证 days 判定确定
const daysAgo = (d) => new Date(Date.now() - d * 86400000).toISOString();

// 契约形状：files[] 元素 = { file_name, file_path, file_size, modified_at }
const FILES = [
  { file_name: 'stock_daily.h5', file_path: '/bundle/stock_daily.h5', file_size: 2147483648, modified_at: daysAgo(2) },
  { file_name: 'index_daily.h5', file_path: '/bundle/index_daily.h5', file_size: 1073741824, modified_at: daysAgo(9) },
  { file_name: 'futures_daily.h5', file_path: '/bundle/futures_daily.h5', file_size: 536870912, modified_at: daysAgo(2) },
  { file_name: 'fund_nav.h5', file_path: '/bundle/fund_nav.h5', file_size: 52428800, modified_at: daysAgo(35) },
  { file_name: 'dividends.h5', file_path: '/bundle/dividends.h5', file_size: 6740008, modified_at: daysAgo(2) },
  { file_name: 'bond_daily.h5', file_path: '/bundle/bond_daily.h5', file_size: 921, modified_at: daysAgo(2) }
];

// 实测契约数值（规格 §1：stock 5542 / index 7219 / futures 11206 / fund 2792 / bond 0）
const OVERVIEW = {
  analyzed: true,
  data: {
    analyzed_at: daysAgo(2),
    last_modified: daysAgo(2),
    bundle_path: '/data/market-data/bundle',
    total_files: 14,
    total_size_bytes: 3601421122,
    stock_count: 5542,
    index_count: 7219,
    futures_count: 11206,
    fund_count: 2792,
    bond_count: 0,
    id: 'bundle-001'
  },
  files: FILES
};

const wrappers = [];

function mountOverview() {
  const wrapper = mount(MarketDataOverview, {
    global: { stubs: { TaskProgress: true } }
  });
  wrappers.push(wrapper);
  return wrapper;
}

async function mountSettled(payload = OVERVIEW) {
  axiosInstance.get.mockResolvedValue({ data: payload });
  const wrapper = mountOverview();
  await flushPromises();
  return wrapper;
}

const rowNames = (wrapper) => wrapper.findAll('.files-table tbody tr td.file-name')
  .map((td) => td.text());

describe('MarketDataOverview 重写（W2-A）', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  afterEach(() => {
    wrappers.splice(0).forEach((w) => w.unmount());
  });

  it('挂载即载入：get /api/market-data/overview 逐字调用，加载态先行', async () => {
    axiosInstance.get.mockResolvedValue({ data: OVERVIEW });
    const wrapper = mountOverview();
    await wrapper.vm.$nextTick();
    expect(wrapper.find('.loading-state').exists()).toBe(true);
    await flushPromises();
    expect(axiosInstance.get).toHaveBeenCalledWith('/api/market-data/overview');
    expect(axiosInstance.post).not.toHaveBeenCalled();
  });

  it('① doc-mast 报头：eyebrow + 标题 + mono 规格行（bundle/分析于/数据更新）', async () => {
    const wrapper = await mountSettled();
    expect(wrapper.find('.doc-mast').exists()).toBe(true);
    expect(wrapper.find('.sec-eyebrow').text()).toBe('Market Data · 数据管理');
    expect(wrapper.find('.doc-title').text()).toBe('数据概览');
    const submeta = wrapper.find('.doc-submeta').text();
    expect(submeta).toContain('/data/market-data/bundle');
    expect(submeta).toContain('分析于');
    expect(submeta).toContain('数据更新');
  });

  it('② 头条带：总大小人类读（一位小数大字）+ 文件数 + 品种数合计', async () => {
    const wrapper = await mountSettled();
    // 3601421122 B → 3.4GB（规格口径：B/KB/MB/GB 一位小数）
    expect(wrapper.find('.hl-value--big').text()).toBe('3.4GB');
    const values = wrapper.findAll('.headline-band .hl-value').map((el) => el.text());
    expect(values).toContain('3.4GB');
    expect(values).toContain('14');
    // 品种数 = 5542+7219+11206+2792+0 = 26759
    expect(values).toContain('26,759');
  });

  it('③ 品种覆盖：5 行 hairline，值千分位，占比条＝count ÷ max(count)', async () => {
    const wrapper = await mountSettled();
    const rows = wrapper.findAll('.coverage-row');
    expect(rows).toHaveLength(5);
    expect(rows.map((r) => r.find('.cov-label').text())).toEqual([
      'STOCK股票', 'FUND基金', 'FUTURES期货', 'INDEX指数', 'BOND债券'
    ]);
    expect(rows.map((r) => r.find('.cov-count').text())).toEqual([
      '5,542', '2,792', '11,206', '7,219', '0'
    ]);
    // 占比条：期货为 max → 100.0%；其余按 count/11206 一位小数
    const widths = wrapper.findAll('.cov-fill').map((el) => el.attributes('style'));
    expect(widths[0]).toContain('width: 49.5%');
    expect(widths[1]).toContain('width: 24.9%');
    expect(widths[2]).toContain('width: 100%');
    expect(widths[3]).toContain('width: 64.4%');
    expect(widths[4]).toContain('width: 0%');
  });

  it('④ 文件清单：默认序＝loadOverview 的大小降序，三列可排 + 升降 toggle', async () => {
    const wrapper = await mountSettled();
    expect(rowNames(wrapper)).toEqual([
      'stock_daily.h5', 'index_daily.h5', 'futures_daily.h5',
      'fund_nav.h5', 'dividends.h5', 'bond_daily.h5'
    ]);

    // 点「大小」→ 升序（最小先行）；再点 → 降序
    const sizeBtn = wrapper.findAll('.th-sort').find((b) => b.text().includes('大小'));
    await sizeBtn.trigger('click');
    expect(rowNames(wrapper)[0]).toBe('bond_daily.h5');
    expect(rowNames(wrapper).at(-1)).toBe('stock_daily.h5');
    await sizeBtn.trigger('click');
    expect(rowNames(wrapper)[0]).toBe('stock_daily.h5');

    // 点「文件名」→ 字典升序
    const nameBtn = wrapper.findAll('.th-sort').find((b) => b.text().includes('文件名'));
    await nameBtn.trigger('click');
    expect(rowNames(wrapper)).toEqual([
      'bond_daily.h5', 'dividends.h5', 'fund_nav.h5',
      'futures_daily.h5', 'index_daily.h5', 'stock_daily.h5'
    ]);

    // 点「数据更新时间」→ 最早先行（fund_nav 35 天前）
    const dateBtn = wrapper.findAll('.th-sort').find((b) => b.text().includes('数据更新时间'));
    await dateBtn.trigger('click');
    expect(rowNames(wrapper)[0]).toBe('fund_nav.h5');

    // aria-sort 随排序态走
    const ths = wrapper.findAll('.files-table thead th');
    expect(ths[2].attributes('aria-sort')).toBe('ascending');
  });

  it('④ 即时关键字过滤 + 底部合计行本地 reduce', async () => {
    const wrapper = await mountSettled();
    // 合计行初值：6 文件全量 reduce = 3817266113 B → 3.6GB
    expect(wrapper.find('.files-table tfoot').text()).toContain('合计 6 个文件');
    expect(wrapper.find('.files-table tfoot').text()).toContain('3.6GB');

    const input = wrapper.find('input.file-filter');
    await input.setValue('fund');
    expect(rowNames(wrapper)).toEqual(['fund_nav.h5']);
    expect(wrapper.find('.files-section .meta').text()).toContain('1 / 6');
    expect(wrapper.find('.files-table tfoot').text()).toContain('合计 1 个文件');
    expect(wrapper.find('.files-table tfoot').text()).toContain('50.0MB');

    // 无命中 → 空态行（非塌方）
    await input.setValue('不存在关键字');
    expect(wrapper.find('.no-match').exists()).toBe(true);

    // 清空 → 全量恢复
    await input.setValue('');
    expect(rowNames(wrapper)).toHaveLength(6);
  });

  it('龄期徽：新鲜不着色，>7d warn，>30d danger', async () => {
    const wrapper = await mountSettled();
    const badges = wrapper.findAll('.age-badge');
    expect(badges.length).toBeGreaterThanOrEqual(2);
    expect(badges[0].text()).toBe('2 天前');
    expect(badges[0].classes()).not.toContain('warn');
    expect(badges[0].classes()).not.toContain('danger');

    // analyzed_at 回推 10 天 → warn；40 天 → danger（last_modified 徽不受影响）
    wrapper.vm.data.data.analyzed_at = daysAgo(10);
    await wrapper.vm.$nextTick();
    expect(wrapper.findAll('.age-badge')[0].text()).toBe('10 天前');
    expect(wrapper.findAll('.age-badge')[0].classes()).toContain('warn');

    wrapper.vm.data.data.analyzed_at = daysAgo(40);
    await wrapper.vm.$nextTick();
    const dangerBadge = wrapper.findAll('.age-badge')[0];
    expect(dangerBadge.text()).toBe('40 天前');
    expect(dangerBadge.classes()).toContain('danger');
    expect(dangerBadge.classes()).not.toContain('warn');
  });

  it('饼图 canvas 退役：DOM 无 canvas，renderChart 保留且空转不抛错', async () => {
    const wrapper = await mountSettled();
    expect(wrapper.find('canvas').exists()).toBe(false);
    expect(() => wrapper.vm.renderChart()).not.toThrow();
  });

  it('触发分析：按钮点击事件透传 → source auto（既有语义），无参直调 → manual', async () => {
    axiosInstance.post.mockResolvedValue({ data: { task_id: 'task-manual' } });
    const wrapper = await mountSettled();
    const btn = wrapper.findAll('.sec-actions button')
      .find((b) => b.text().includes('重新分析'));
    await btn.trigger('click');
    await flushPromises();
    // 既有行为：@click="triggerAnalyze" 将 MouseEvent 传入 isAuto（truthy）→ 'auto'。
    // 红线 1/3：API 与行为等价，原样钉死不改写。
    expect(axiosInstance.post).toHaveBeenCalledWith('/api/market-data/analyze', { source: 'auto' });
    expect(wrapper.find('task-progress-stub').exists()).toBe(true);

    // 方法体 manual 分支：无参直调 → { source: 'manual' }
    await wrapper.vm.triggerAnalyze();
    await flushPromises();
    expect(axiosInstance.post).toHaveBeenLastCalledWith('/api/market-data/analyze', { source: 'manual' });
  });

  it('未分析态：自动触发 post analyze { source: auto }，完成后重拉 overview', async () => {
    axiosInstance.post.mockResolvedValue({ data: { task_id: 'task-auto' } });
    const wrapper = await mountSettled({ analyzed: false, message: '尚未分析', data: {} });
    expect(axiosInstance.post).toHaveBeenCalledWith('/api/market-data/analyze', { source: 'auto' });
    expect(wrapper.find('.analyzing-message').exists()).toBe(true);
    expect(wrapper.find('task-progress-stub').exists()).toBe(true);

    // TaskProgress 完成 → 重拉 overview（get 第二次），任务位清空
    wrapper.vm.handleTaskComplete({ status: 'success' });
    await flushPromises();
    expect(axiosInstance.get).toHaveBeenCalledTimes(2);
    expect(wrapper.vm.currentTaskId).toBe(null);
  });

  it('HTTP 失败 → 加载数据失败 + 重试重拉', async () => {
    axiosInstance.get.mockRejectedValue(Object.assign(new Error('Request failed'), { response: { status: 500 } }));
    const wrapper = mountOverview();
    await flushPromises();
    expect(wrapper.find('.inline-error').text()).toBe('加载数据失败');
    const retry = wrapper.findAll('button').find((b) => b.text() === '重试');
    expect(retry).toBeTruthy();
    await retry.trigger('click');
    await flushPromises();
    expect(axiosInstance.get).toHaveBeenCalledTimes(2);
  });
});
