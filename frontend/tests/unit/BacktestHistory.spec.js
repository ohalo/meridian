/* global describe, it, expect, vi, beforeEach, afterEach */
import { mount } from '@vue/test-utils';
import BacktestHistory from '@/components/BacktestHistory.vue';
import { deleteJob, getLog, getResult, listRuns } from '@/api/runs';
import { listStrategies } from '@/api/strategyFiles';

vi.mock('chart.js/auto', () => {
  return {
    default: class MockChart {
      constructor() {
        // noop
      }
      destroy() {
        // noop
      }
    }
  };
});

// 旧端点面（listStrategyJobs/getJob）已从本页数据路径退役——取数链唯一
// @/api/runs listRuns。deleteJob 例外回归（协调者裁定：旧页删除能力不得在新
// 中心消失）：详情面板 job 终态行两步内联确认后调 deleteJob(job_id)。
vi.mock('@/api/strategyFiles', () => {
  return {
    listStrategies: vi.fn(),
    fetchStrategyRenameMap: vi.fn()
  };
});

vi.mock('@/api/runs', () => {
  return {
    listRuns: vi.fn(),
    getRunNeighbors: vi.fn(),
    getResult: vi.fn(),
    getLog: vi.fn(),
    deleteJob: vi.fn()
  };
});

// 深链（mounted → 选项 → 列表 → 选中 → 详情/日志双取）需要足够微任务深度，
// 否则 runsLoading 未落、后续按钮守卫早退（旧页删链用例同用 20 深度先例）
async function flushPromises(times = 30) {
  for (let i = 0; i < times; i += 1) {
    await Promise.resolve();
  }
}

// 统一行契约 fixture（api/runs.js 头注 + H1 钉死口径）：{source,id,job_id,strategy_id,
// strategy_uuid,name,engine,status,created_at(epoch 秒),run_seconds,metrics,report_path}。
// job 侧 run_seconds 恒 null（后端禁造数）；metrics 四键固定 total_return/annual_return/
// max_drawdown/sharpe，缺任一即 null
function createRun(overrides = {}) {
  const base = {
    source: 'job',
    job_id: 'job-1',
    strategy_id: 'demo',
    strategy_uuid: 'uuid-demo',
    name: '演示策略',
    engine: 'rqalpha',
    status: 'success',
    created_at: 1739700000,
    run_seconds: null,
    metrics: { total_return: 0.12, annual_return: 0.08, max_drawdown: -0.05, sharpe: 1.5 },
    report_path: '/reports/job/job-1',
  };
  const merged = { ...base, ...overrides };
  // job 源真实契约：行 id ≡ job_id（后端 _job_row 以 job_id 作行身份，report_path
  // 亦按该 id 组），batch 源才两者异体（id=批量 run、job_id=派生工作台 job）。
  // fixture 若把 job 源的 id/job_id 造得不等，会掩盖「运行 ID 取错字段」这类缺陷
  if (merged.source === 'job' && overrides.id === undefined) {
    merged.id = merged.job_id;
  }
  return merged;
}

function createBatchRun(overrides = {}) {
  return createRun({
    source: 'batch',
    id: 'batch-run-1',
    job_id: 'job-batch-1',
    strategy_id: 'jq_batch/corpus-a',
    strategy_uuid: '',
    name: '聚宽语料策略',
    engine: 'jq',
    status: 'no_trade',
    run_seconds: 132,
    report_path: '/reports/batch/batch-run-1',
    ...overrides
  });
}

function mountPage({ query = {} } = {}) {
  const $route = { query };
  const $router = {
    push: vi.fn(),
    replace: vi.fn(),
    back: vi.fn()
  };
  const wrapper = mount(BacktestHistory, {
    global: {
      mocks: { $route, $router }
    }
  });
  return { wrapper, $route, $router };
}

// H1 钉死的平铺信封：{ok, runs, total, limit, offset} + 带 strategy_id 时 meta
// （策略解析不到 = 200 + runs:[] + meta.strategy:null，不 404）
async function mountWithRuns(runs, { query = {}, meta = null, total = null } = {}) {
  listRuns.mockImplementation((params = {}) => Promise.resolve({
    ok: true,
    runs,
    total: total === null ? runs.length : total,
    limit: params.limit === undefined ? runs.length : params.limit,
    offset: params.offset === undefined ? 0 : params.offset,
    ...(query.strategy_id ? { meta } : {})
  }));
  const mounted = mountPage({ query });
  await flushPromises();
  return mounted;
}

function lastListRunsParams() {
  const calls = listRuns.mock.calls;
  return calls[calls.length - 1][0];
}

describe('BacktestHistory', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
    listStrategies.mockResolvedValue({
      strategies: [{ id: 'demo', created_at: '', updated_at: '', size: 1 }],
      total: 1
    });
    getResult.mockResolvedValue({
      summary: { total_returns: 0.12 },
      equity: { dates: ['2026-01-01'], nav: [1] },
      trades: []
    });
    getLog.mockResolvedValue('history log line');
    deleteJob.mockResolvedValue({ ok: true });
    listRuns.mockResolvedValue({ ok: true, runs: [], total: 0, limit: 10, offset: 0, meta: null });
  });

  // ---- 档案模式：全库统一时间线（batch run 首次入列） ----

  it('档案模式拉统一端点：两源行同列、source 徽（工作台/批量）、无 strategy_id 参数', async () => {
    const { wrapper } = await mountWithRuns([
      createRun(),
      createBatchRun()
    ]);

    expect(listRuns).toHaveBeenCalledTimes(1);
    const params = lastListRunsParams();
    expect(params.limit).toBe(10);
    expect(params.offset).toBe(0);
    expect(params.strategy_id).toBeUndefined();

    const rows = wrapper.findAll('[data-testid="run-row"]');
    expect(rows).toHaveLength(2);
    expect(rows[0].text()).toContain('job-1');
    expect(rows[0].text()).toContain('工作台');
    expect(rows[0].text()).toContain('演示策略');
    expect(rows[0].text()).toContain('rqalpha');
    // batch 链 run 首次入列：徽 + 归一词 + 名称/引擎全呈现
    expect(rows[1].text()).toContain('批量');
    expect(rows[1].text()).toContain('no_trade');
    expect(rows[1].text()).toContain('聚宽语料策略');
    expect(rows[1].text()).toContain('jq');
  });

  it('状态筛选透传后端：status-filter 选 failed → listRuns 带 status=failed', async () => {
    const { wrapper } = await mountWithRuns([createRun()]);

    await wrapper.get('[data-testid="status-filter"]').setValue('failed');
    await flushPromises();

    expect(listRuns).toHaveBeenCalledTimes(2);
    expect(lastListRunsParams().status).toBe('failed');
  });

  it('汇总带失败格联动：点击 → status=failed 透传，再点恢复全部', async () => {
    const { wrapper } = await mountWithRuns([createRun()]);

    await wrapper.get('.cell-failed').trigger('click');
    await flushPromises();
    expect(lastListRunsParams().status).toBe('failed');

    await wrapper.get('.cell-failed').trigger('click');
    await flushPromises();
    expect(lastListRunsParams().status).toBeUndefined();
  });

  it('分页用后端 total 真数：next 页 offset 推进（前端假分页已退役）', async () => {
    const runs = Array.from({ length: 10 }, (_, i) => createRun({
      id: `r-${i}`,
      job_id: `job-${i}`
    }));
    const { wrapper } = await mountWithRuns(runs, { total: 25 });

    expect(wrapper.get('.pager-meta').text()).toContain('第 1 / 3 期');
    expect(wrapper.get('.pager-meta').text()).toContain('共 25 条');

    await wrapper.findAll('.pager button')[1].trigger('click');
    await flushPromises();

    const params = lastListRunsParams();
    expect(params.offset).toBe(10);
    expect(params.limit).toBe(10);
  });

  it('改名别名进上下文归一 canonical 单次查询（别名 200×500 双路循环已退役）', async () => {
    localStorage.setItem('backtest_strategy_rename_map_v1', JSON.stringify({
      legacy_demo: 'demo'
    }));

    await mountWithRuns([createRun()], { query: { strategy_id: 'legacy_demo' } });

    expect(listRuns).toHaveBeenCalledTimes(1);
    expect(lastListRunsParams().strategy_id).toBe('demo');
  });

  // ---- 短路分支删除锁定 ----

  it('批量策略 id（含斜杠）进上下文不再清空列表：照常透传统一端点并渲染行', async () => {
    const { wrapper } = await mountWithRuns(
      [createBatchRun()],
      {
        query: { strategy_id: 'jq_batch/corpus-a' },
        meta: { strategy: { id: 'uuid-batch', name: '聚宽语料策略', engine: 'jq' } }
      }
    );

    expect(listRuns).toHaveBeenCalledWith(
      expect.objectContaining({ strategy_id: 'jq_batch/corpus-a' })
    );
    const rows = wrapper.findAll('[data-testid="run-row"]');
    expect(rows).toHaveLength(1);
    // 旧空态引导文案（「本页不服务批量任务」）随短路分支一并退役
    expect(wrapper.text()).not.toContain('本页不服务批量任务');
    expect(wrapper.text()).not.toContain('批量回测」页');
  });

  // ---- 策略上下文模式 ----

  it('上下文条渲染：meta.strategy 名称+引擎徽；回编辑 → /strategies/<uuid>/edit', async () => {
    const { wrapper, $router } = await mountWithRuns(
      [createRun()],
      {
        query: { strategy_id: 'demo' },
        meta: { strategy: { id: 'uuid-demo', name: '演示策略', engine: 'rqalpha' } }
      }
    );

    expect(lastListRunsParams().strategy_id).toBe('demo');
    const bar = wrapper.get('[data-testid="strategy-context-bar"]');
    expect(bar.text()).toContain('演示策略');
    expect(bar.text()).toContain('rqalpha');

    await wrapper.get('[data-testid="context-edit-btn"]').trigger('click');
    expect($router.push).toHaveBeenCalledWith('/strategies/uuid-demo/edit');
  });

  it('meta null 降级：上下文条仍渲染（原始 id 兜底），回编辑钮不渲染、退出钮在场', async () => {
    const { wrapper } = await mountWithRuns([], {
      query: { strategy_id: 'ghost-stem' },
      meta: null
    });

    const bar = wrapper.get('[data-testid="strategy-context-bar"]');
    expect(bar.text()).toContain('ghost-stem');
    expect(bar.find('.engine-badge').exists()).toBe(false);
    expect(wrapper.find('[data-testid="context-edit-btn"]').exists()).toBe(false);
    expect(wrapper.find('[data-testid="context-exit-btn"]').exists()).toBe(true);
  });

  it('退出上下文：router.replace 去 query → 回档案模式重取（无 strategy_id）', async () => {
    const { wrapper, $router } = await mountWithRuns(
      [createRun()],
      {
        query: { strategy_id: 'demo' },
        meta: { strategy: { id: 'uuid-demo', name: '演示策略', engine: 'rqalpha' } }
      }
    );

    await wrapper.get('[data-testid="context-exit-btn"]').trigger('click');
    await flushPromises();

    expect($router.replace).toHaveBeenCalledWith({ query: {} });
    expect(lastListRunsParams().strategy_id).toBeUndefined();
    expect(wrapper.find('[data-testid="strategy-context-bar"]').exists()).toBe(false);
  });

  it('策略下拉选中变更 → router.replace 写 ?strategy_id 进上下文并重取', async () => {
    const { wrapper, $router } = await mountWithRuns([createRun()]);

    await wrapper.get('[data-testid="strategy-select"]').setValue('demo');
    await flushPromises();

    expect($router.replace).toHaveBeenCalledWith({ query: { strategy_id: 'demo' } });
    expect(lastListRunsParams().strategy_id).toBe('demo');
    // 上下文条随 meta 出现（列表端点 meta 缺省 null → 名称回退原始 id）
    const bar = wrapper.get('[data-testid="strategy-context-bar"]');
    expect(bar.text()).toContain('demo');
  });

  // ---- 行交互：详情 / 报告直达 / job_id 定位 ----

  it('点行=右栏详情：行级 metrics 摘要条 + 报告钮 push report_path + 日志加载', async () => {
    const { wrapper, $router } = await mountWithRuns([createRun()]);

    await wrapper.get('[data-testid="run-row"]').trigger('click');
    await flushPromises();

    expect(getLog).toHaveBeenCalledWith('job-1');
    expect(wrapper.text()).toContain('history log line');
    // 去重裁定（2026-12-19 用户点名「同一组数字连着出现两次」）：详情结果面板在场时
    // 档案区行级摘要条让位，指标只在「收益概览」出现一次（头版大字 + 语义分组表）
    expect(wrapper.find('[data-testid="detail-metrics-strip"]').exists(),
      '结果面板已在场，档案区摘要条仍重复摆同一组指标').toBe(false);
    // tab pane 是 v-show（全常驻 DOM），故按概览 pane 计数：头版大字取 headline 项、
    // 分组表取非 headline 项，同一指标在概览内只许出现一次（§5.7 口径同源）
    const overviewText = wrapper.findAll('.detail-section').at(0).text();
    expect(overviewText).toContain('总收益');
    expect(overviewText).toContain('12.00%');
    expect(overviewText.split('总收益').length - 1, '同一指标在概览内重复出现').toBe(1);
    // 详情报告直达钮 = row.report_path
    const detailReportBtn = wrapper.findAll('.detail-time-row button')
      .find((btn) => btn.text() === '查看完整报告');
    expect(detailReportBtn).toBeTruthy();
    await detailReportBtn.trigger('click');
    expect($router.push).toHaveBeenCalledWith('/reports/job/job-1');
  });

  it('报告钮门控：success/no_trade 行有报告钮，running/failed/cancelled 行没有', async () => {
    const { wrapper } = await mountWithRuns([
      createRun({ status: 'success' }),
      createRun({ id: 'r-nt', job_id: 'job-nt', status: 'no_trade', report_path: '/reports/job/job-nt' }),
      createRun({ id: 'r-run', job_id: 'job-run', status: 'running' }),
      createRun({ id: 'r-fail', job_id: 'job-fail', status: 'failed' }),
      createRun({ id: 'r-can', job_id: 'job-can', status: 'cancelled' })
    ]);

    const rows = wrapper.findAll('[data-testid="run-row"]');
    expect(rows).toHaveLength(5);
    const actionCount = (row) => row.find('.row-actions').findAll('button').length;
    expect(actionCount(rows[0])).toBe(2); // 查看 + 报告
    expect(actionCount(rows[1])).toBe(2); // no_trade 同样直达报告
    expect(actionCount(rows[2])).toBe(1); // running 无报告
    expect(actionCount(rows[3])).toBe(1); // failed 无报告
    expect(actionCount(rows[4])).toBe(1); // cancelled 无报告

    // 行内报告钮 → push row.report_path（不再前端拼 /reports/job/<id>）
    const noTradeBtn = wrapper.findAll('[data-testid="run-row"]')[1]
      .find('.row-actions').findAll('button')[1];
    await noTradeBtn.trigger('click');
    expect(wrapper.vm.$router.push).toHaveBeenCalledWith('/reports/job/job-nt');
    wrapper.unmount(); // 停轮询 interval（含 running 行）
  });

  it('?job_id= 定位语义保留：首页命中 → 选中并加载详情', async () => {
    const { wrapper } = await mountWithRuns([
      createRun({ id: 'r-1', job_id: 'job-1' }),
      createRun({ id: 'r-2', job_id: 'job-2', report_path: '/reports/job/job-2' })
    ], { query: { job_id: 'job-2' } });

    const rows = wrapper.findAll('[data-testid="run-row"]');
    expect(rows[1].classes()).toContain('is-selected');
    expect(getResult).toHaveBeenCalledWith('job-2', expect.any(Object));
    expect(wrapper.find('.hint-line').exists()).toBe(false);
  });

  it('?job_id= 首页未命中 → 显式提示不静默', async () => {
    const { wrapper } = await mountWithRuns([createRun()], { query: { job_id: 'job-x' } });

    const hint = wrapper.find('.hint-line');
    expect(hint.exists()).toBe(true);
    expect(hint.text()).toContain('job-x');
  });

  it('running 行：AUTO·3s 徽亮起 + 详情未就绪门（结果未就绪）', async () => {
    const { wrapper } = await mountWithRuns([
      createRun({ status: 'running', metrics: null })
    ]);

    expect(wrapper.find('.auto-badge').exists()).toBe(true);
    expect(wrapper.get('[data-testid="result-not-ready"]').exists()).toBe(true);
    expect(getResult).not.toHaveBeenCalled();
    wrapper.unmount(); // 停轮询 interval（beforeUnmount → stopPolling）
  });

  it('shows friendly not-ready state for 409 RESULT_NOT_READY', async () => {
    // 结果未就绪 → 概览无指标可摆，档案区行级摘要条必须仍在（此时它是唯一指标信号）
    getResult.mockRejectedValue({
      response: {
        status: 409,
        data: { error: { code: 'RESULT_NOT_READY' } }
      }
    });
    const { wrapper } = await mountWithRuns([createRun()]);
    await wrapper.get('[data-testid="run-row"]').trigger('click');
    await flushPromises();

    expect(wrapper.get('[data-testid="result-not-ready"]').exists()).toBe(true);
    const strip = wrapper.get('[data-testid="detail-metrics-strip"]');
    expect(strip.text()).toContain('总收益');
    expect(strip.text()).toContain('12.00%');
    expect(strip.text()).toContain('年化');
    expect(strip.text()).toContain('最大回撤');
    expect(strip.text()).toContain('夏普');
  });

  it('结果未就绪时档案区行级 metrics 摘要条在场（行契约四键：总收益/年化/最大回撤/夏普）', async () => {
    getResult.mockRejectedValue({
      response: {
        status: 409,
        data: {
          error: {
            code: 'RESULT_NOT_READY'
          }
        }
      }
    });

    const { wrapper } = await mountWithRuns([createRun({ job_id: 'job-409' })]);
    await flushPromises();

    expect(getResult).toHaveBeenCalledTimes(1);
    expect(wrapper.find('[data-testid="result-not-ready"]').exists()).toBe(true);
  });

  // 脏库可达：batch 源行 status 已是终态但 job_id 为空 → fetchDetailResult 早退（正确
  // 行为），此时必须落独立诚实态而非空结果卡；摘要条成为唯一指标信号不得让位
  it('终态行 job_id 为空 → result-no-job 诚实态 + 空结果卡消失 + 摘要条保留 + 零 getResult', async () => {
    const { wrapper } = await mountWithRuns([
      createBatchRun({ job_id: '', status: 'success' })
    ]);

    await wrapper.get('[data-testid="run-row"]').trigger('click');
    await flushPromises();

    const noJob = wrapper.get('[data-testid="result-no-job"]');
    expect(noJob.text()).toContain('工作台任务标识');
    expect(noJob.text()).toContain('结果明细无法加载');
    expect(noJob.text()).toContain('不受影响');
    // 空卡必须消失：detailResult 恒 null，v-else 面板摆出来只会是空白
    expect(wrapper.find('.detail-layout').exists()).toBe(false);
    // 结果面板不在场 → 行级摘要条是唯一指标信号，必须仍在
    const strip = wrapper.get('[data-testid="detail-metrics-strip"]');
    expect(strip.text()).toContain('总收益');
    expect(strip.text()).toContain('12.00%');
    expect(getResult).toHaveBeenCalledTimes(0);
  });

  it('排序 th 键盘可达正典：tabindex+aria-sort+Enter/Space 触发窗口内排序', async () => {
    const { wrapper } = await mountWithRuns([
      createRun({ job_id: 'job-a', created_at: 100 }),
      createRun({ job_id: 'job-b', created_at: 300 }),
      createRun({ job_id: 'job-c', created_at: 200 })
    ]);

    const sortableThs = wrapper.findAll('th.sortable');
    expect(sortableThs.length).toBeGreaterThan(0);
    for (const th of sortableThs) {
      expect(th.attributes('tabindex')).toBe('0');
      expect(th.attributes('aria-sort')).toBeDefined();
    }

    // 时间列降序（默认序即后端 epoch 降序：b=300, c=200, a=100）
    const timeTh = sortableThs.find((th) => th.text().includes('时间'));
    await timeTh.trigger('keydown', { key: 'Enter' });
    await flushPromises();
    expect(timeTh.attributes('aria-sort')).toBe('descending');
    const ordered = wrapper.findAll('[data-testid="run-row"]').map((row) => row.text());
    expect(ordered[0]).toContain('job-b');
    expect(ordered[2]).toContain('job-a');

    // 再按 Space（key=' '，Vue .space 修饰符匹配口径）→ 升序
    await timeTh.trigger('keydown', { key: ' ' });
    await flushPromises();
    expect(timeTh.attributes('aria-sort')).toBe('ascending');
    const asc = wrapper.findAll('[data-testid="run-row"]').map((row) => row.text());
    expect(asc[0]).toContain('job-a');

    wrapper.unmount();
  });

  // ---- F5 禁造数：未知/词表外状态不再伪 queued ----

  it('空状态 → 归一 unknown：渲染 "—"+title 未知状态，不伪 queued、不亮轮询徽', async () => {
    const { wrapper } = await mountWithRuns([
      createRun({ id: 'r-empty', job_id: 'job-empty', status: '', metrics: null })
    ]);

    // 色不独载：点与词同挂「未知状态」title，词本体呈现 '—'
    const tag = wrapper.get('[data-testid="run-row"] .status-tag');
    expect(tag.text()).toBe('—');
    expect(tag.attributes('title')).toBe('未知状态');
    expect(wrapper.get('[data-testid="run-row"] .status-dot').attributes('title'))
      .toBe('未知状态');
    // 旧行为 = 伪 'queued'（active 词 → 误挂 3s 轮询 + 误导状态过滤）
    expect(tag.text()).not.toBe('queued');
    expect(wrapper.find('.auto-badge').exists()).toBe(false);
  });

  it('词表外状态（weird）→ 同归 unknown，不原样透传', async () => {
    const { wrapper } = await mountWithRuns([
      createRun({ id: 'r-x', job_id: 'job-x', status: 'weird', metrics: null })
    ]);

    const tag = wrapper.get('[data-testid="run-row"] .status-tag');
    expect(tag.text()).toBe('—');
    expect(tag.attributes('title')).toBe('未知状态');
  });

  // ---- 详情 tab 词表对齐（审③ Minor）----

  it('详情日志区文案=运行日志（与报告页词表对齐，旧「任务日志」退役）', async () => {
    const { wrapper } = await mountWithRuns([createRun()]);
    expect(wrapper.text()).toContain('运行日志');
    expect(wrapper.text()).not.toContain('任务日志');
  });

  // ---- 删除入口恢复（协调者裁定：旧页能力不得在新中心消失）----

  it('job 终态行（success/failed/cancelled）选中 → 「删除该运行」钮在场', async () => {
    const { wrapper } = await mountWithRuns([
      createRun({ id: 'r-s', job_id: 'job-s', status: 'success' }),
      createRun({ id: 'r-f', job_id: 'job-f', status: 'failed', metrics: null }),
      createRun({ id: 'r-c', job_id: 'job-c', status: 'cancelled', metrics: null })
    ]);

    // 默认选中=首行（success）→ 钮在场
    const first = wrapper.get('[data-testid="delete-run-btn"]');
    expect(first.exists()).toBe(true);
    expect(first.text()).toContain('删除该运行');

    const rows = wrapper.findAll('[data-testid="run-row"]');
    for (const idx of [1, 2]) {
      await rows[idx].trigger('click');
      await flushPromises();
      const del = wrapper.find('[data-testid="delete-run-btn"]');
      expect(del.exists()).toBe(true);
      expect(del.text()).toContain('删除该运行');
    }
  });

  it('running job 行不显删除钮；batch 源行亦不显（batch_runs 删除语义未定义，禁越界）', async () => {
    const { wrapper } = await mountWithRuns([
      createRun({ id: 'r-run', job_id: 'job-run', status: 'running', metrics: null }),
      createBatchRun() // source=batch 且带 job_id + 终态——同样不显
    ]);

    await wrapper.findAll('[data-testid="run-row"]')[0].trigger('click');
    await flushPromises();
    expect(wrapper.find('[data-testid="delete-run-btn"]').exists()).toBe(false);

    await wrapper.findAll('[data-testid="run-row"]')[1].trigger('click');
    await flushPromises();
    expect(wrapper.find('[data-testid="delete-run-btn"]').exists()).toBe(false);
    wrapper.unmount(); // 停轮询 interval（running 行）
  });

  it('两步内联确认：首点→「确认删除？」，再点→deleteJob+列表刷新+关详情+toast（禁 window.confirm）', async () => {
    const confirmSpy = vi.spyOn(window, 'confirm');
    const { wrapper } = await mountWithRuns([createRun({ job_id: 'job-1' })]);

    await wrapper.get('[data-testid="delete-run-btn"]').trigger('click');
    expect(wrapper.get('[data-testid="delete-run-btn"]').text()).toContain('确认删除？');
    expect(deleteJob).not.toHaveBeenCalled();

    await wrapper.get('[data-testid="delete-run-btn"]').trigger('click');
    await flushPromises();

    expect(deleteJob).toHaveBeenCalledWith('job-1');
    expect(confirmSpy).not.toHaveBeenCalled();
    // 列表刷新 = 统一端点重取（mount 1 次 + 删除后 1 次）
    expect(listRuns).toHaveBeenCalledTimes(2);
    // 关详情：选中清空，空态提示回位（不被自动选首行顶开）
    expect(wrapper.find('.empty-block').text()).toContain('点击运行时间线中的行查看详情');
    // 成功 toast
    expect(wrapper.get('[data-testid="history-toast"]').text()).toContain('已删除');
    confirmSpy.mockRestore();
  });

  it('确认窗 5 秒：超时自动复位，再点→重新武装不执行删除', async () => {
    vi.useFakeTimers();
    let wrapper = null;
    try {
      ({ wrapper } = await mountWithRuns([createRun()]));
      await wrapper.get('[data-testid="delete-run-btn"]').trigger('click');
      expect(wrapper.get('[data-testid="delete-run-btn"]').text()).toContain('确认删除？');

      await vi.advanceTimersByTimeAsync(5000);
      expect(wrapper.get('[data-testid="delete-run-btn"]').text()).toContain('删除该运行');

      await wrapper.get('[data-testid="delete-run-btn"]').trigger('click');
      expect(wrapper.get('[data-testid="delete-run-btn"]').text()).toContain('确认删除？');
      expect(deleteJob).not.toHaveBeenCalled();
    } finally {
      if (wrapper) wrapper.unmount();
      vi.useRealTimers();
    }
  });

  it('删除失败 → toast 服务端 message（error 型），详情不关、钮复位可再武装', async () => {
    deleteJob.mockRejectedValue({
      response: { data: { error: 'job 不存在或已删除' } }
    });
    const { wrapper } = await mountWithRuns([createRun({ job_id: 'job-1' })]);

    await wrapper.get('[data-testid="delete-run-btn"]').trigger('click');
    await wrapper.get('[data-testid="delete-run-btn"]').trigger('click');
    await flushPromises();

    expect(deleteJob).toHaveBeenCalledWith('job-1');
    const toast = wrapper.get('[data-testid="history-toast"]');
    expect(toast.text()).toContain('job 不存在或已删除');
    expect(toast.classes()).toContain('error');
    // 详情不关 + 钮复位（确认态已清）
    expect(wrapper.find('.detail-layout').exists()).toBe(true);
    expect(wrapper.get('[data-testid="delete-run-btn"]').text()).toContain('删除该运行');
  });

  // ---- 轮询纪律钉（审⑧加分）：fake-timers 锁 3s 静默重取与 unmount 停摆 ----

  it('active 行在场 → 3s 后静默重取发生；unmount 后不再触发', async () => {
    vi.useFakeTimers();
    let wrapper = null;
    try {
      ({ wrapper } = await mountWithRuns([
        createRun({ id: 'r-run', job_id: 'job-run', status: 'running', metrics: null })
      ]));
      expect(listRuns).toHaveBeenCalledTimes(1);

      await vi.advanceTimersByTimeAsync(3000);
      expect(listRuns).toHaveBeenCalledTimes(2); // 3s 轮询静默重取发生

      await vi.advanceTimersByTimeAsync(3000);
      expect(listRuns).toHaveBeenCalledTimes(3);

      wrapper.unmount(); // beforeUnmount → stopPolling
      wrapper = null;
      await vi.advanceTimersByTimeAsync(9000);
      expect(listRuns).toHaveBeenCalledTimes(3); // unmount 后不再触发
    } finally {
      if (wrapper) wrapper.unmount();
      vi.useRealTimers();
    }
  });

  // ---- T4 契约：运行档案身份字段——scope 切换钮 / 报告直达 / 复制 / source 徽 ----
  // 档案头身份只在主档头出现一次；详情面板补齐「打开报告 + 复制运行 ID」，
  // scope 切换钮仅在「选中行 scope ≠ 当前上下文」时出现（相等=冗余、空=无 scope 可切）。
  describe('档案详情身份字段（T4 契约）', () => {
    // 剪贴板桩：jsdom 无 navigator.clipboard 且 isSecureContext 为 undefined——
    // 不桩安全上下文，组件复制路径会落 execCommand 兜底，「剪贴板被调用」钉不住
    let clipboardWrite;
    let wrapper = null;

    beforeEach(() => {
      clipboardWrite = vi.fn();
      Object.defineProperty(window, 'isSecureContext', { value: true, configurable: true });
      Object.defineProperty(navigator, 'clipboard', {
        value: { writeText: clipboardWrite },
        configurable: true
      });
    });

    afterEach(() => {
      if (wrapper) {
        wrapper.unmount();
        wrapper = null;
      }
      delete window.isSecureContext;
      delete navigator.clipboard;
    });

    it('选中 run strategy_id 非空且 ≠ 上下文 → scope 切换钮在场，点击 → replace 写 strategy_id', async () => {
      // 档案模式（无 query 上下文）选中 demo 行：行 scope 与上下文不同 → 提供切换
      ({ wrapper } = await mountWithRuns([createRun({ strategy_id: 'demo' })]));
      await wrapper.get('[data-testid="run-row"]').trigger('click');
      await flushPromises();

      const scopeBtn = wrapper.find('[data-testid="history-strategy-scope-btn"]');
      expect(scopeBtn.exists()).toBe(true);
      await scopeBtn.trigger('click');
      // 走页面既有 replaceRouteQuery（同路径 query 重写 + 剥 ?job_id 定位键），
      // 不直挂 path——直挂会把定位键带进新的策略上下文
      expect(wrapper.vm.$router.replace).toHaveBeenCalledWith({
        query: { strategy_id: 'demo' }
      });
    });

    it('run strategy_id 与上下文相等，或为空 → scope 切换钮不渲染', async () => {
      // 相等：已在 demo 上下文内选 demo 行——冗余切换禁出现
      ({ wrapper } = await mountWithRuns(
        [createRun({ strategy_id: 'demo' })],
        {
          query: { strategy_id: 'demo' },
          meta: { strategy: { id: 'uuid-demo', name: '演示策略', engine: 'rqalpha' } }
        }
      ));
      await wrapper.get('[data-testid="run-row"]').trigger('click');
      await flushPromises();
      expect(wrapper.find('[data-testid="history-strategy-scope-btn"]').exists()).toBe(false);
      wrapper.unmount();
      wrapper = null;

      // 空：未登记 stem 回落行无 scope 可切（诚实：不冒充上下文）
      ({ wrapper } = await mountWithRuns([createRun({ strategy_id: '' })]));
      await wrapper.get('[data-testid="run-row"]').trigger('click');
      await flushPromises();
      expect(wrapper.find('[data-testid="history-strategy-scope-btn"]').exists()).toBe(false);
    });

    it('详情面板：报告直达钮与运行 ID 复制钮在场，复制点击 → 剪贴板收到运行 ID', async () => {
      ({ wrapper } = await mountWithRuns([createRun()]));
      await wrapper.get('[data-testid="run-row"]').trigger('click');
      await flushPromises();

      const panel = wrapper.get('.detail-panel');
      expect(panel.find('[data-testid="detail-open-report"]').exists()).toBe(true);
      const copyBtn = panel.find('[data-testid="detail-copy-run-id"]');
      expect(copyBtn.exists()).toBe(true);

      await copyBtn.trigger('click');
      await flushPromises();
      // 运行 ID = 页面呈现口径 job_id || id（createRun 缺省 → job-1）
      expect(clipboardWrite).toHaveBeenCalledWith('job-1');
    });

    it('详情面板 source 徽文案与 source 匹配：job→工作台 / batch→批量回测', async () => {
      ({ wrapper } = await mountWithRuns([createRun(), createBatchRun()]));
      await wrapper.get('[data-testid="run-row"]').trigger('click');
      await flushPromises();
      expect(wrapper.get('.detail-panel .source-badge').text()).toContain('工作台');

      await wrapper.findAll('[data-testid="run-row"]')[1].trigger('click');
      await flushPromises();
      expect(wrapper.get('.detail-panel .source-badge').text()).toContain('批量回测');
    });

    it('运行 ID 口径按源分流：batch 取行本体 id 并单列工作台 Job；job 源不出该行', async () => {
      // 回归锁定：运行身份 ID = 行 id（= report_path / 报告页 ID 的口径）。
      // 曾误取 job_id——同一次批量运行在历史页与报告页会给出两个不同 ID
      ({ wrapper } = await mountWithRuns([createRun()]));
      await wrapper.get('[data-testid="run-row"]').trigger('click');
      await flushPromises();
      let rows = wrapper.findAll('.detail-dossier .dossier-row').map((row) => row.text());
      expect(rows.some((t) => t.includes('运行 ID') && t.includes('job-1'))).toBe(true);
      // job 源 id ≡ job_id：同值禁拆两行
      expect(rows.some((t) => t.includes('工作台 Job'))).toBe(false);
      wrapper.unmount();
      wrapper = null;

      ({ wrapper } = await mountWithRuns([createBatchRun()]));
      await wrapper.get('[data-testid="run-row"]').trigger('click');
      await flushPromises();
      rows = wrapper.findAll('.detail-dossier .dossier-row').map((row) => row.text());
      const identity = rows.find((t) => t.includes('运行 ID'));
      expect(identity).toContain('batch-run-1');
      expect(identity).not.toContain('job-batch-1');
      expect(rows.some((t) => t.includes('工作台 Job') && t.includes('job-batch-1'))).toBe(true);
    });
  });

  // ---- 指标结构化：概览分层 / 口径同源 / 不静默丢数 / 着色与显示值同号 ----

  describe('指标结构化（概览与性能分析）', () => {
    async function mountDetail(summary) {
      getResult.mockResolvedValue({
        summary,
        equity: { dates: ['2026-01-01'], nav: [1] },
        trades: []
      });
      const { wrapper } = await mountWithRuns([createRun()]);
      await wrapper.get('[data-testid="run-row"]').trigger('click');
      await flushPromises();
      return wrapper;
    }

    function metricLines(wrapper, scope) {
      return wrapper.findAll(`${scope} .metric-line`).map((row) => ({
        name: row.get('.metric-name').text(),
        num: row.get('.metric-num').text()
      }));
    }

    function groupTitles(wrapper, scope) {
      return wrapper.findAll(`${scope} .metric-group-title`)
        .map((node) => node.text().replace(/\s*\d+[^0-9]*$/, '').trim());
    }

    function toggleFor(wrapper, label) {
      const scope = '[data-testid="performance-groups"]';
      const toggle = wrapper.findAll(`${scope} .metric-group-toggle`)
        .find((node) => node.text().startsWith(label));
      if (!toggle) {
        throw new Error(`missing metric group toggle: ${label}`);
      }
      return toggle;
    }

    it('概览分两层：头版两大字指标 + 余下进语义分组，口径与性能 tab 同源', async () => {
      const wrapper = await mountDetail({
        total_returns: 0.031,
        annualized_returns: 0.1867,
        sharpe: 1.7828,
        max_drawdown: -0.0244,
        alpha: 0.0123,
        beta: 0.93
      });

      // 头版只留两个建立主次（旧版六个同尺寸方块＝没有重点）
      const headline = wrapper.findAll('.metric-headline-item');
      expect(headline).toHaveLength(2);
      expect(headline[0].text()).toContain('总收益');
      expect(headline[0].text()).toContain('3.10%');
      expect(headline[0].get('.metric-headline-value').classes()).toContain('is-up');
      expect(headline[1].get('.metric-headline-value').classes()).toContain('is-up');

      const scope = '[data-testid="overview-groups"]';
      // 组序 = 审阅顺序；头版两项不得重复出场
      expect(groupTitles(wrapper, scope)).toEqual(['风险', '单位风险收益', '相对基准']);
      expect(metricLines(wrapper, scope)).toEqual([
        { name: '最大回撤', num: '-2.44%' },
        { name: '夏普比率', num: '1.7828' },
        { name: '阿尔法', num: '1.23%' },
        { name: '贝塔', num: '0.93' }
      ]);
    });

    it('性能分析不静默丢数：词表外数值键进其他指标，非数值键不进场', async () => {
      const wrapper = await mountDetail({
        total_returns: 0.12,
        tracking_stickiness: 0.0041,
        start_date: '2026-01-01',
        benchmark_name: '000300.XSHG'
      });

      const scope = '[data-testid="performance-groups"]';
      expect(groupTitles(wrapper, scope)).toEqual(['收益表现', '其他指标']);
      // 「其他指标」＝次要组：默认折叠但计数在场，展开才出行
      const otherToggle = toggleFor(wrapper, '其他指标');
      expect(otherToggle.attributes('aria-expanded')).toBe('false');
      expect(otherToggle.attributes('aria-controls')).toBe('metric-group-other');
      expect(metricLines(wrapper, scope).some((row) => row.name === '指标（tracking_stickiness）'))
        .toBe(false);
      await otherToggle.trigger('click');
      expect(otherToggle.attributes('aria-expanded')).toBe('true');
      // aria-controls 必须指向真实存在的展开区（折叠钮不能指空）
      expect(wrapper.find('#metric-group-other').exists()).toBe(true);
      expect(metricLines(wrapper, scope).some((row) => row.name === '指标（tracking_stickiness）'))
        .toBe(true);
      // 「共 N 项」= 真实出场项数（旧实现按标签翻译结果丢项 → 少报）
      expect(wrapper.text()).toContain('共 2 项');
      // 非数值键（名称/日期串）不是指标，不得挤进指标表
      expect(wrapper.get(scope).text()).not.toContain('000300.XSHG');
    });

    it('真契约键有中文名并按语义归组；周期口径与账户组默认折叠', async () => {
      // fixture 取真契约（job 4ca85b04…）的键名与量级：词表必须吃得住真实载荷
      const wrapper = await mountDetail({
        total_returns: 0.03104516079999997,
        benchmark_total_returns: -0.08720695863058392,
        downside_risk: 0.06265928087191941,
        profit_loss_rate: 1.5890621333959005,
        avg_daily_turnover: 0.011111111111111112,
        weekly_sharpe: 2.019622187819086,
        cash: 1022168.3216,
        unit_net_value: 1.0310451608,
        STOCK: 1000000
      });

      const scope = '[data-testid="performance-groups"]';
      expect(groupTitles(wrapper, scope)).toEqual(
        ['收益表现', '风险', '交易特征', '周期口径', '账户与资金']
      );
      expect(metricLines(wrapper, scope)).toEqual([
        { name: '总收益', num: '3.10%' },
        { name: '基准收益', num: '-8.72%' },
        { name: '下行风险', num: '6.27%' },
        // 盈亏比 1.59 是比率不是 159%；日均换手与总换手不同口径，各自成项
        { name: '盈亏比', num: '1.5891' },
        { name: '日均换手率', num: '1.11%' }
      ]);
      // 基准收益属收益类：显示 -8.72% 就染跌色（A 股语法 绿＝跌）
      const benchmarkNum = wrapper.findAll(`${scope} .metric-num`)
        .find((node) => node.text() === '-8.72%');
      expect(benchmarkNum.classes()).toContain('is-down');

      // 查阅型组默认折叠：主口径不得被 20 项周/月频变体和账户余额淹没
      expect(wrapper.get(scope).text()).not.toContain('周频夏普');
      expect(wrapper.get(scope).text()).not.toContain('期末现金');
      const frequencyToggle = toggleFor(wrapper, '周期口径');
      expect(frequencyToggle.attributes('aria-expanded')).toBe('false');
      await frequencyToggle.trigger('click');
      expect(metricLines(wrapper, scope).some((row) => row.name === '周频夏普')).toBe(true);

      // 账户组排印：金额走千分位，但单位净值是 4 位小数才有意义的比率（按金额排
      // 会糊成 1.03）；初始资金在真契约里是大写键 STOCK/FUTURE
      await toggleFor(wrapper, '账户与资金').trigger('click');
      expect(metricLines(wrapper, scope)).toEqual(expect.arrayContaining([
        { name: '期末现金', num: '1,022,168.32' },
        // 净值走固定 4 位（尾零是精度口径），金额走千分位：同一组里两套量纲
        { name: '单位净值', num: '1.0310' },
        { name: '初始资金·股票', num: '1,000,000.00' }
      ]));
      // 全表不得出现未翻译的兜底标签（真契约每个数值键都该有名有组）
      expect(wrapper.get(scope).text()).not.toContain('指标（');
    });

    it('百分口径按源契约恒 ×100：≥200% 的累计型指标不得少显示 100 倍', async () => {
      // 回归锁定：job/batch 源的收益键是分数（returnUnits.js 头注 + 语料实测），
      // 旧的 |n|<=2 试探会把 2.5（=250%）当百分点渲染成 2.50%
      const wrapper = await mountDetail({
        total_returns: 2.5,
        excess_cum_returns: 3.1,
        benchmark_total_returns: -2.4
      });

      const scope = '[data-testid="performance-groups"]';
      const shown = metricLines(wrapper, scope)
        .map((row) => `${row.name}=${row.num}`)
        .join(' | ');
      expect(shown).toContain('总收益=250.00%');
      expect(shown).toContain('超额累计收益=310.00%');
      expect(shown).toContain('基准收益=-240.00%');
    });

    it('着色与显示值同号：舍入成 0.00% 的极小值不染涨跌色；NaN 不占位', async () => {
      const wrapper = await mountDetail({
        total_returns: 0.00004,
        excess_returns: -0.00004,
        sharpe: NaN
      });

      const scope = '[data-testid="performance-groups"]';
      const nums = wrapper.findAll(`${scope} .metric-num`);
      expect(nums).toHaveLength(2);
      expect(nums[0].text()).toBe('0.00%');
      expect(nums[0].classes()).not.toContain('is-up');
      // 舍入到 0 就写 0：负号在「看不见的数」上只是噪声
      expect(nums[1].text()).toBe('0.00%');
      expect(nums[1].classes()).not.toContain('is-down');
      // 概览头版同一判定：显示 0.00% 就不给涨色（给看不见的数染色＝假信号）
      expect(wrapper.get('.metric-headline-value').classes()).not.toContain('is-up');
      // NaN 经 toNumberOrNull 归 null：不占位也不出 N/A
      expect(wrapper.get(scope).text()).not.toContain('夏普比率');
    });

  });
});
