/* AgentTasks 增强 spec（W3-A，docs/superpowers/plans/
   2026-12-19-meridian-w3-brief.md §2 W3-A / §3 / §9）。
   钉：①真契约灌数后状态汇总带/任务表/龄期/耗时在场，GET /api/agent/tasks 串与参数逐字未变；
   ②状态 chip 点击联动过滤 + 口径诚实（命中 N / 全窗口 M）+ 清除过滤；
   ③表头本地排序（th 承 aria-sort、内部真 button 承点击、th 自身不挂 @click）；
   ④零值降静（带零值 chip / usage 0 值 / exit_code 0 与缺测）；
   ⑤详情 usage 分组表 + getTask/getTaskStages 串逐字未变。axios 走 vi.mock——不依赖后端在跑。 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { mount, flushPromises } from '@vue/test-utils';
import AgentTasks from '@/pages/AgentTasks.vue';
import axiosInstance from '@/utils/axios';

vi.mock('@/utils/axios', () => ({
  default: { get: vi.fn(), post: vi.fn(), delete: vi.fn(), put: vi.fn() }
}));

function agoIso(minutes) {
  return new Date(Date.now() - Math.round(minutes * 60000)).toISOString();
}

/* 契约形状（brief §1）：{ ok, tasks: [{ task_id, status, prompt, model, cwd,
   permission_mode, created_at, finished_at, exit_code, event_count, usage }] }。
   cancelled / interrupted 零值——钉汇总带零值降静。 */
const TASKS = [
  {
    task_id: 'a1b2c3d4-0001', status: 'running',
    prompt: '诊断并修复 subportfolios 缺属性导致的策略失败，TDD，重跑验证后汇报',
    model: 'claude-sonnet-4-5-20250929', cwd: '/srv/meridian',
    permission_mode: 'bypassPermissions',
    created_at: agoIso(12), finished_at: null, exit_code: null,
    event_count: 37, usage: null,
  },
  {
    task_id: 'e5f6a7b8-0002', status: 'completed',
    prompt: '回测 jq 引擎语料并产出统一报告',
    model: 'claude-sonnet-4-5-20250929', cwd: '/srv/meridian',
    permission_mode: 'bypassPermissions',
    created_at: agoIso(3000), finished_at: agoIso(2940), exit_code: 0,
    event_count: 128,
    usage: {
      input_tokens: 1200, output_tokens: 3400, cache_read_input_tokens: 800,
      total_cost_usd: 0.1234, num_turns: 9, duration_ms: 65000,
    },
  },
  {
    task_id: 'c9d0e1f2-0003', status: 'completed',
    prompt: '升级 pandas 至 2.2 并回归行情数据管道',
    model: 'claude-opus-4-1', cwd: '/srv/meridian',
    permission_mode: 'bypassPermissions',
    created_at: agoIso(180), finished_at: agoIso(150), exit_code: 0,
    event_count: 56,
    usage: {
      input_tokens: 0, output_tokens: 512, cache_read_input_tokens: 0,
      total_cost_usd: 0, num_turns: 3, duration_ms: 1800000,
    },
  },
  {
    task_id: 'f3a4b5c6-0004', status: 'failed',
    prompt: '重启 mariadb 容器并校验数据完整性',
    model: 'claude-sonnet-4-5-20250929', cwd: '/srv/meridian',
    permission_mode: 'bypassPermissions',
    created_at: agoIso(480), finished_at: agoIso(475), exit_code: 1,
    event_count: 12,
    usage: {
      input_tokens: 200, output_tokens: 30, cache_read_input_tokens: null,
      total_cost_usd: 0.0021, num_turns: 2, duration_ms: 300000,
    },
  },
  {
    task_id: 'd7e8f9a0-0005', status: 'completed',
    prompt: '编写 W2 行情重写自查报告',
    model: 'claude-opus-4-1', cwd: '/srv/meridian',
    permission_mode: 'bypassPermissions',
    created_at: agoIso(1560), finished_at: agoIso(1500), exit_code: 0,
    event_count: 200, usage: null,
  },
  {
    task_id: 'b1c2d3e4-0006', status: 'completed',
    prompt: '整理回测产物目录',
    model: 'claude-sonnet-4-5-20250929', cwd: '/srv/meridian',
    permission_mode: 'bypassPermissions',
    created_at: agoIso(45), finished_at: agoIso(40), exit_code: 0,
    event_count: 8,
    usage: {
      input_tokens: 10, output_tokens: 0, cache_read_input_tokens: null,
      total_cost_usd: null, num_turns: 1, duration_ms: null,
    },
  },
];

/* getTaskStages 契约：阶段时间线（节点条既有能力，详情联动一并钉住） */
const STAGES = {
  current: 'impl',
  stages: [
    { key: 'locate', label: '定位', status: 'done', desc: '复现与定位', count: 3,
      conclusions: ['根因已定位'], notes: [], items: [] },
    { key: 'impl', label: '实施', status: 'current', desc: '修复并回归', count: 5,
      conclusions: [], notes: [], items: [] },
    { key: 'verify', label: '验证', status: 'todo', desc: '重跑回测', count: 0,
      conclusions: [], notes: [], items: [] },
  ],
};

const wrappers = [];

function mountPage(tasks = TASKS) {
  axiosInstance.get.mockImplementation((url) => {
    if (url === '/api/agent/tasks') {
      return Promise.resolve({ data: { ok: true, tasks } });
    }
    if (url.endsWith('/stages')) {
      return Promise.resolve({ data: STAGES });
    }
    /* 任务详情增量拉取：无新事件、终态（轮询即停） */
    return Promise.resolve({ data: { status: 'completed', events: [] } });
  });
  const wrapper = mount(AgentTasks);
  wrappers.push(wrapper);
  return wrapper;
}

const rowById = (wrapper, idPrefix) =>
  wrapper.findAll('.data-row').find((r) => r.find('.cell-id').text().startsWith(idPrefix));
const cellOf = (wrapper, key) =>
  wrapper.findAll('.status-cell').find((c) => c.classes().includes(key));
const thOf = (wrapper, label) =>
  wrapper.findAll('th').find((th) => th.text().includes(label));

describe('AgentTasks 增强（W3-A：任务舰队控制台）', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    axiosInstance.post.mockResolvedValue({ data: { ok: true } });
  });

  afterEach(() => {
    wrappers.splice(0).forEach((w) => w.unmount());
  });

  it('契约灌数后汇总带/任务表在场，GET /api/agent/tasks 串与参数逐字未变', async () => {
    const wrapper = mountPage();
    await flushPromises();

    expect(axiosInstance.get).toHaveBeenCalledWith('/api/agent/tasks', { params: { limit: 50 } });
    expect(axiosInstance.post).not.toHaveBeenCalled();
    expect(wrapper.find('.doc-meta .folio').text()).toBe('6');

    /* 汇总带：本地 reduce 计数 = running 1 / completed 4 / failed 1 / cancelled 0 / interrupted 0 */
    const cells = wrapper.findAll('.status-cell');
    expect(cells.length).toBe(5);
    expect(cellOf(wrapper, 'running').find('.status-cell-count').text()).toBe('1');
    expect(cellOf(wrapper, 'completed').find('.status-cell-count').text()).toBe('4');
    expect(cellOf(wrapper, 'failed').find('.status-cell-count').text()).toBe('1');
    expect(cellOf(wrapper, 'cancelled').find('.status-cell-count').text()).toBe('0');
    expect(cellOf(wrapper, 'interrupted').find('.status-cell-count').text()).toBe('0');

    /* 零值降静：无事的 cancelled/interrupted 挂 .zero；有事发生的不挂 */
    expect(cellOf(wrapper, 'cancelled').classes()).toContain('zero');
    expect(cellOf(wrapper, 'interrupted').classes()).toContain('zero');
    expect(cellOf(wrapper, 'running').classes()).not.toContain('zero');
    expect(cellOf(wrapper, 'failed').classes()).not.toContain('zero');

    expect(wrapper.findAll('.data-row').length).toBe(6);
  });

  it('状态 chip 点击联动过滤：命中数由状态带承载（不复读），可清除', async () => {
    const wrapper = mountPage();
    await flushPromises();

    await cellOf(wrapper, 'failed').trigger('click');
    expect(wrapper.findAll('.data-row').length).toBe(1);
    expect(wrapper.find('.data-row').text()).toContain('重启 mariadb');
    expect(cellOf(wrapper, 'failed').attributes('aria-pressed')).toBe('true');
    /* 同一信息只呈现一次：命中数即该格计数（1），全窗口数即页头「项在册」（6），
       提示行只说明「按什么过滤」，不再复读这两个数 */
    const note = wrapper.find('.filter-note').text();
    expect(note).toContain('按状态');
    expect(note).not.toMatch(/命中/);
    expect(cellOf(wrapper, 'failed').text()).toContain('1');

    /* 切到另一状态：过滤互斥切换，旧 chip 退出选中 */
    await cellOf(wrapper, 'running').trigger('click');
    expect(wrapper.findAll('.data-row').length).toBe(1);
    expect(wrapper.find('.data-row').text()).toContain('诊断并修复');
    expect(cellOf(wrapper, 'running').attributes('aria-pressed')).toBe('true');
    expect(cellOf(wrapper, 'failed').attributes('aria-pressed')).toBe('false');

    /* 零计数状态过滤 → 诚实空态（不假装有数据） */
    await cellOf(wrapper, 'interrupted').trigger('click');
    expect(wrapper.findAll('.data-row').length).toBe(0);
    expect(wrapper.find('.empty-cell').text()).toContain('已中断');

    await wrapper.findAll('button').find((b) => b.text() === '清除过滤').trigger('click');
    expect(wrapper.findAll('.data-row').length).toBe(6);
    expect(wrapper.find('.filter-note').exists()).toBe(false);
  });

  it('表头本地排序：th 承 aria-sort、button 承点击，th 自身不挂 @click', async () => {
    const wrapper = mountPage();
    await flushPromises();

    const thEvents = thOf(wrapper, '事件');
    expect(thEvents.attributes('aria-sort')).toBe('none');
    expect(thEvents.find('button').exists(), '排序钮须在 th 内部（键盘可达）').toBe(true);

    /* th 自身点击不排序（处理只在 button 上） */
    await thEvents.trigger('click');
    expect(rowById(wrapper, 'a1b2c3d4'), 'th 自身点击不应触发排序').toBeTruthy();

    /* 事件数：默认 desc → 首行 200 事件（d7e8f9a0）；再点 asc → 首行 8 事件（b1c2d3e4） */
    await thEvents.find('button').trigger('click');
    expect(thEvents.attributes('aria-sort')).toBe('descending');
    expect(wrapper.find('.data-row .cell-id').text()).toBe('d7e8f9a0…');

    await thEvents.find('button').trigger('click');
    expect(thEvents.attributes('aria-sort')).toBe('ascending');
    expect(wrapper.find('.data-row .cell-id').text()).toBe('b1c2d3e4…');

    /* 创建龄期排序：desc 末行 = 最旧（e5f6a7b8，50h 前）；asc 首行翻转 */
    const thCreated = thOf(wrapper, '创建');
    await thCreated.find('button').trigger('click');
    expect(thCreated.attributes('aria-sort')).toBe('descending');
    const rows = wrapper.findAll('.data-row');
    expect(rows[rows.length - 1].find('.cell-id').text()).toBe('e5f6a7b8…');
    await thCreated.find('button').trigger('click');
    expect(wrapper.find('.data-row .cell-id').text()).toBe('e5f6a7b8…');
  });

  it('龄期 / 耗时 / 退出码：created_at 龄期、created~finished 耗时、0 与缺测降静', async () => {
    const wrapper = mountPage();
    await flushPromises();

    /* 50h 前创建 → 「2 天前」，:title 承载完整 ISO */
    const done = rowById(wrapper, 'e5f6a7b8');
    const createdCell = done.findAll('td')[5];
    expect(createdCell.text()).toBe('2 天前');
    expect(createdCell.attributes('title')).toContain('T');

    /* 耗时 = finished_at - created_at，逐级进位（60 分钟 → 1h 0m，不写 60m 0s） */
    expect(done.findAll('td')[7].text()).toBe('1h 0m');
    /* 运行中无 finished_at → 耗时降静为 — */
    expect(rowById(wrapper, 'a1b2c3d4').findAll('td')[7].text()).toBe('—');

    /* 进位口径：秒/分/时/天各档；跨天不再堆成四位数分钟（原 3778m 47s 类观感） */
    expect(wrapper.vm.fmtElapsedCompact(900)).toBe('900ms');
    expect(wrapper.vm.fmtElapsedCompact(45200)).toBe('45s');
    expect(wrapper.vm.fmtElapsedCompact(90000)).toBe('1m 30s');
    expect(wrapper.vm.fmtElapsedCompact(3600000)).toBe('1h 0m');
    expect(wrapper.vm.fmtElapsedCompact(226927000)).toBe('2d 15h');
    expect(wrapper.vm.fmtElapsedCompact(null)).toBe('—');
    expect(wrapper.vm.fmtElapsedCompact(-1)).toBe('—');

    /* 退出码：0 降静（不染涨跌色）/ 非 0 承重 / 缺测 — */
    expect(done.findAll('td')[8].text()).toBe('0');
    expect(done.findAll('td')[8].classes()).toContain('exit-zero');
    expect(rowById(wrapper, 'f3a4b5c6').findAll('td')[8].text()).toBe('1');
    expect(rowById(wrapper, 'f3a4b5c6').findAll('td')[8].classes()).toContain('exit-bad');
    expect(rowById(wrapper, 'a1b2c3d4').findAll('td')[8].text()).toBe('—');
    expect(rowById(wrapper, 'a1b2c3d4').findAll('td')[8].classes()).toContain('exit-miss');
  });

  it('详情：usage 分组表 + 阶段条在场，getTask/getTaskStages 串逐字未变', async () => {
    const wrapper = mountPage();
    await flushPromises();

    await rowById(wrapper, 'e5f6a7b8').trigger('click');
    await flushPromises();

    expect(axiosInstance.get).toHaveBeenCalledWith(
      '/api/agent/tasks/e5f6a7b8-0002', { params: { after: 0 } });
    expect(axiosInstance.get).toHaveBeenCalledWith('/api/agent/tasks/e5f6a7b8-0002/stages');

    /* usage 分组表：两组（令牌 / 费用·轮次·耗时），值逐字来自既有消费字段 */
    expect(wrapper.findAll('.usage-group').length).toBe(2);
    const detailText = wrapper.find('.agent-detail').text();
    expect(detailText).toContain('1,200');
    expect(detailText).toContain('$0.1234');
    expect(detailText).toContain('1m 5s');

    /* 阶段条（getTaskStages 既有能力）联动在场 */
    expect(wrapper.findAll('.stage-node').length).toBe(3);
    expect(wrapper.find('.stage-current-name').text()).toContain('实施');

    /* 零值降静：c9d0e1f2 的 usage 含 0 值——输入/缓存读/费用 0 值挂 usage-zero */
    await wrapper.find('.va-close').trigger('click');
    await flushPromises();
    await rowById(wrapper, 'c9d0e1f2').trigger('click');
    await flushPromises();
    const rows = wrapper.findAll('.usage-row');
    const inputRow = rows.find((r) => r.text().includes('输入'));
    const cacheRow = rows.find((r) => r.text().includes('缓存读'));
    const costRow = rows.find((r) => r.text().includes('费用'));
    expect(inputRow.find('.usage-v').text()).toBe('0');
    expect(inputRow.find('.usage-v').classes()).toContain('usage-zero');
    expect(cacheRow.find('.usage-v').classes()).toContain('usage-zero');
    expect(costRow.find('.usage-v').text()).toBe('$0.0000');
    expect(costRow.find('.usage-v').classes()).toContain('usage-zero');

    /* usage 缺测（null）→ 诚实「未采集」，不假造数字 */
    await wrapper.find('.va-close').trigger('click');
    await flushPromises();
    await rowById(wrapper, 'a1b2c3d4').trigger('click');
    await flushPromises();
    expect(wrapper.find('.agent-usage-none').text()).toContain('未采集');
  });
});
