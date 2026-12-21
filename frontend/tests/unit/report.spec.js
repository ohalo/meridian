/* global describe, it, expect, vi, beforeEach */
// report.js 三源适配层数据整形 spec（T7）。网络边界打桩在 api 模块层
// （getJob/getResult/... 是 report.js 与 axios 之间唯一的取数面），
// 不真发请求；returnUnits 用真实实现（fmtPctPoints 的 B1 语义要钉住）。
import { fetchReport } from '@/api/report';
import { getRunReport } from '@/api/batch';
import { getJob, getResult } from '@/api/backtest';
import { getAccount, getEquity, getTrades, getPositions } from '@/api/paper';

vi.mock('@/api/batch', () => ({ getRunReport: vi.fn() }));
vi.mock('@/api/backtest', () => ({ getJob: vi.fn(), getResult: vi.fn() }));
vi.mock('@/api/paper', () => ({
  getAccount: vi.fn(),
  getEquity: vi.fn(),
  getTrades: vi.fn(),
  getPositions: vi.fn(),
}));

const kpiValue = (report, label) =>
  report.kpis.find((k) => k.label === label).value;

beforeEach(() => {
  vi.resetAllMocks();
});

describe("fetchReport('job') — 工作台单测报告整形", () => {
  it('双源正常：契约字段全整形（hero/kpis/equity/trades/metrics/links）', async () => {
    getJob.mockResolvedValue({
      job: { id: 'job-1', status: 'FINISHED', strategy_id: 's1', name: '双均线' },
    });
    getResult.mockResolvedValue({
      result: {
        summary: {
          strategy_name: '动量策略', start_date: '2026-01-01',
          end_date: '2026-06-30', benchmark_symbol: '000300',
          benchmark: '000300.SH', total_returns: 0.25, sharpe: 1.5,
          annualized_returns: 0.4,
        },
        equity: {
          dates: ['2026-01-01', '2026-06-30'], nav: [1, 1.25],
          benchmark_nav: [1, 1.1],
        },
        trades: [{
          trading_datetime: '2026-02-03 10:00', order_book_id: '600000.XSHG',
          symbol: '浦发银行', side: 'buy', last_price: 10.5, last_quantity: 100,
        }],
        trades_total: 1,
        positions: [],
      },
    });

    const r = await fetchReport('job', 'job-1');
    expect(r.source).toBe('job');
    expect(r.id).toBe('job-1');
    expect(r.status).toBe('FINISHED');
    expect(r.statusText).toBe('完成');
    expect(r.hero.title).toBe('动量策略');
    expect(r.hero.runBadge).toBe('JOB JOB-1');
    expect(r.links).toEqual([{ label: '策略编辑', to: '/strategies/s1/edit' }]);
    expect(r.error).toBeNull();
    expect(r.notice).toBeNull();

    // batch/job 分数 → ×100 百分点；成交笔数走 result.trades_total
    // （job 侧 fmtFixed 未传 digits → 默认 2 位小数；batch 侧才传 0）
    expect(kpiValue(r, '总收益')).toBe('25.0%');
    expect(kpiValue(r, 'Sharpe')).toBe('1.50');
    expect(kpiValue(r, '成交笔数')).toBe('1.00');

    expect(r.equity).toEqual({
      dates: ['2026-01-01', '2026-06-30'], nav: [1, 1.25],
      benchmark_nav: [1, 1.1],
    });
    // trades 形态规整：多别名键 → 契约七字段
    expect(r.trades).toEqual([{
      datetime: '2026-02-03 10:00', code: '600000.XSHG', name: '浦发银行',
      side: 'buy', effect: '', price: 10.5, quantity: 100,
    }]);
    expect(r.positions).toBeNull();
    // 端点未透传 capabilities → 按可见持仓推导（空 → false，fail-closed）
    expect(r.capabilities).toEqual({ positions: false, target_positions: false });
    expect(r.strategyId).toBe('s1');
    // metrics = summary 数值项，fmtFixed(v, 4)；字符串项不进
    expect(r.metrics).toContainEqual({ label: 'total_returns', value: '0.2500' });
    expect(r.metrics).toContainEqual({ label: 'sharpe', value: '1.5000' });
    expect(r.metrics.find((m) => m.label === 'strategy_name')).toBeUndefined();
  });

  it('result 顶层带 strategy_uuid（T6 补键落点）→ link 指统一编辑页（uuid 优先于裸 stem）', async () => {
    getJob.mockResolvedValue({ job: { status: 'FINISHED', strategy_id: 's1' } });
    getResult.mockResolvedValue({
      result: { summary: {}, strategy_uuid: 'u-9' },
    });

    const r = await fetchReport('job', 'job-9');
    expect(r.strategyUuid).toBe('u-9');
    expect(r.links).toEqual([{ label: '策略编辑', to: '/strategies/u-9/edit' }]);
    // 旧残留位不受 links 统一影响（整形其余逻辑零改）
    expect(r.strategyId).toBe('s1');
  });

  it('双源全失败 → throw 固定文案（不再静默渲染空报告）', async () => {
    getJob.mockRejectedValue(new Error('500 boom'));
    getResult.mockRejectedValue(new Error('404 boom'));
    await expect(fetchReport('job', 'job-x'))
      .rejects.toThrow('报告加载失败，请稍后重试');
  });

  it('单源失败降级①：job 缺、result 在 → FINISHED + 字段缺省', async () => {
    getJob.mockRejectedValue(new Error('500'));
    getResult.mockResolvedValue({ result: { summary: {}, total_return: 0.1 } });

    const r = await fetchReport('job', 'job-2');
    expect(r.status).toBe('FINISHED'); // resultRes 在 → 视为已完成
    expect(r.notice).toBeNull();
    expect(r.error).toBeNull();
    expect(r.hero.title).toBe('回测任务 job-2'); // 全缺省命名回退
    // equity 缺失 → 空数组缺省；summary 缺键 → g() 回退 result 顶层字段
    expect(r.equity).toEqual({ dates: [], nav: [], benchmark_nav: [] });
    expect(kpiValue(r, '总收益')).toBe('10.0%');
    // pick 缺键 → null → fmtFixed '—'（打磨批 B/F2：num 已修，
    // null/undefined/'' 不再被 Number() 吞成 0 冒充缺值）
    expect(kpiValue(r, 'Sharpe')).toBe('—');
  });

  it('单源失败降级②：result 缺、job RUNNING → 状态展示 + notice 提示', async () => {
    getJob.mockResolvedValue({ job: { status: 'RUNNING' } });
    getResult.mockRejectedValue(new Error('404'));

    const r = await fetchReport('job', 'job-3');
    expect(r.status).toBe('RUNNING');
    expect(r.statusText).toBe('运行中');
    expect(r.notice).toBe('任务运行中——完成后刷新查看结果');
    expect(r.error).toBeNull();
    // job KPI 缺数据 → '—'（num 修复后不拿 0 冒充缺值）
    expect(kpiValue(r, '总收益')).toBe('—');
  });

  it('FAILED 状态：error_message 进 error 字段，notice 提示刷新', async () => {
    getJob.mockResolvedValue({ job: { status: 'FAILED', error_message: 'boom' } });
    getResult.mockRejectedValue(new Error('404'));

    const r = await fetchReport('job', 'job-4');
    expect(r.status).toBe('FAILED');
    expect(r.error).toBe('boom');
    expect(r.notice).toBe('任务失败——完成后刷新查看结果');
  });
});

describe("fetchReport('batch') — 批量报告 links 统一 / uuid 可得性", () => {
  const runRes = (run) => ({
    ok: true, run, summary: {}, equity: {}, trades: [], positions: null,
  });

  it('run 行携带 strategy_uuid → 「策略编辑」link 指统一编辑页 + strategyUuid 透出', async () => {
    getRunReport.mockResolvedValue(runRes({
      id: 'r1', status: 'success', strategy_id: 'abc123',
      strategy_uuid: 'u-uuid-1',
    }));

    const r = await fetchReport('batch', 'r1');
    expect(r.strategyUuid).toBe('u-uuid-1');
    expect(r.links).toEqual([
      { label: '策略编辑', to: '/strategies/u-uuid-1/edit' },
    ]);
  });

  it('run 行无 uuid（后端现状：batch_runs 无此列）→ 维持现状语料详情页（待 T6）', async () => {
    getRunReport.mockResolvedValue(runRes({
      id: 'r2', status: 'success', strategy_id: 'abc123',
    }));

    const r = await fetchReport('batch', 'r2');
    expect(r.strategyUuid).toBeNull();
    expect(r.links).toEqual([
      { label: '策略详情与版本历史', to: '/batch/strategies/abc123' },
    ]);
  });

  it('run 行既无 uuid 也无 strategy_id → links 空（不造链接）', async () => {
    getRunReport.mockResolvedValue(runRes({ id: 'r3', status: 'failed' }));

    const r = await fetchReport('batch', 'r3');
    expect(r.links).toEqual([]);
  });
});

describe("fetchReport('paper') — 模拟盘报告整形", () => {
  it('四源正常：KPI/净值/持仓整形 + 累计收益百分点直显（B1 钉）', async () => {
    getAccount.mockResolvedValue({
      account: {
        name: '账户A', status: 'running', benchmark: '000300',
        start_date: '2026-01-01',
      },
    });
    getEquity.mockResolvedValue({
      equity: [
        { trade_date: '2026-01-02', total_value: 100000, market_value: 0,
          cash: 100000, return_pct: 0, benchmark_close: 1000, account_id: 9 },
        { trade_date: '2026-01-03', total_value: 105000, market_value: 52500,
          cash: 52500, return_pct: 5.0, benchmark_close: 1010, account_id: 9 },
      ],
    });
    getTrades.mockResolvedValue({
      trades: [{ trade_date: '2026-01-03', code: '600000.XSHG', side: 'buy',
        price: 10.5, quantity: 100 }],
    });
    getPositions.mockResolvedValue({
      positions: [{ order_book_id: '600000.XSHG', symbol: '浦发银行',
        quantity: 100, avg_price: 10.5, latest_close: 11.0 }],
    });

    const r = await fetchReport('paper', 'acc-1');
    expect(r.source).toBe('paper');
    expect(r.status).toBe('success');
    expect(r.statusText).toBe('running');
    expect(r.hero.title).toBe('账户A');

    // return_pct=5.0 已是百分点（engine.py 入库 ×100）→ 直显 '5.0%'，
    // 误再 ×100 会得 '500.0%'（B1 事故）——此断言必红即回归。
    expect(kpiValue(r, '累计收益')).toBe('5.0%');
    expect(kpiValue(r, '总资产')).toBe('105000.00'); // 取最新净值行
    expect(kpiValue(r, '累计交易日')).toBe('2');
    expect(kpiValue(r, '持仓数')).toBe('1');

    expect(r.equity).toEqual({
      dates: ['2026-01-02', '2026-01-03'], nav: [100000, 105000],
      benchmark_nav: [1000, 1010],
    });
    expect(r.trades).toEqual([{
      datetime: '2026-01-03', code: '600000.XSHG', name: '', side: 'buy',
      effect: '', price: 10.5, quantity: 100,
    }]);
    // 无市值列 → latest_close × quantity = 11.0 × 100 = 1100（打磨批 B/F2：
    // num 修复后 mv 缺键回 null，回算分支可达；close/quantity 也缺 → null
    // → PositionsTab '—'）
    expect(r.positions).toEqual([{
      code: '600000.XSHG', name: '浦发银行', quantity: 100, avg_cost: 10.5,
      market_value: 1100,
    }]);
    expect(r.capabilities).toEqual({ positions: true, target_positions: false });
    // metrics = 最新净值行数值项（剔 account_id），fmtFixed(v, 4)
    expect(r.metrics).toContainEqual({ label: 'return_pct', value: '5.0000' });
    expect(r.metrics.find((m) => m.label === 'account_id')).toBeUndefined();
  });

  it('账户携带 strategy_uuid（三源唯一实有源）→ 追加「策略编辑」link，账户管理 link 原位保留', async () => {
    getAccount.mockResolvedValue({
      account: { name: '账户D', status: 'running', strategy_uuid: 'u-paper-1' },
    });
    getEquity.mockResolvedValue({ equity: [] });
    getTrades.mockResolvedValue({ trades: [] });
    getPositions.mockResolvedValue({ positions: [] });

    const r = await fetchReport('paper', 'acc-4');
    expect(r.strategyUuid).toBe('u-paper-1');
    expect(r.links).toEqual([
      { label: '账户管理（暂停/恢复/运行）', to: '/paper/acc-4' },
      { label: '策略编辑', to: '/strategies/u-paper-1/edit' },
    ]);
  });

  it('账户无 uuid（未登记旧账户）→ 不追加策略 link，维持现状 + strategyUuid null', async () => {
    getAccount.mockResolvedValue({ account: { name: '账户E', status: 'running' } });
    getEquity.mockResolvedValue({ equity: [] });
    getTrades.mockResolvedValue({ trades: [] });
    getPositions.mockResolvedValue({ positions: [] });

    const r = await fetchReport('paper', 'acc-5');
    expect(r.strategyUuid).toBeNull();
    expect(r.links).toEqual([
      { label: '账户管理（暂停/恢复/运行）', to: '/paper/acc-5' },
    ]);
  });

  it('账户+净值核心双失败 → throw 固定文案（不再兜底 success 空报告）', async () => {
    getAccount.mockRejectedValue(new Error('500'));
    getEquity.mockRejectedValue(new Error('500'));
    getTrades.mockResolvedValue({ trades: [] });
    getPositions.mockResolvedValue({ positions: [] });
    await expect(fetchReport('paper', 'acc-x'))
      .rejects.toThrow('报告加载失败，请稍后重试');
  });

  it('补充源失败降级：trades/positions 挂 → 空数组照常渲染不 throw', async () => {
    getAccount.mockResolvedValue({ account: { name: '账户B', status: 'paused' } });
    getEquity.mockResolvedValue({ equity: [] });
    getTrades.mockRejectedValue(new Error('500'));
    getPositions.mockRejectedValue(new Error('500'));

    const r = await fetchReport('paper', 'acc-2');
    expect(r.status).toBe('success');
    expect(r.statusText).toBe('paused');
    expect(r.trades).toEqual([]);
    expect(r.positions).toEqual([]);
    expect(r.capabilities).toEqual({ positions: false, target_positions: false });
  });

  it('净值源失败、账户在 → KPI 缺省、equity 空数组（字段缺省策略）', async () => {
    getAccount.mockResolvedValue({ account: { name: '账户C' } });
    getEquity.mockRejectedValue(new Error('500'));
    getTrades.mockResolvedValue({ trades: [] });
    getPositions.mockResolvedValue({ positions: [] });

    const r = await fetchReport('paper', 'acc-3');
    expect(r.statusText).toBe('运行中'); // acc.status 缺省回退
    expect(kpiValue(r, '总资产')).toBe('—');
    expect(kpiValue(r, '累计收益')).toBe('—');
    expect(kpiValue(r, '累计交易日')).toBe('0');
    expect(r.equity).toEqual({ dates: [], nav: [], benchmark_nav: [] });
  });
});

describe('fetchReport 路由分派', () => {
  it('未知源 → throw 固定文案', async () => {
    await expect(fetchReport('nope', 'x')).rejects.toThrow('未知报告源: nope');
    expect(getRunReport).not.toHaveBeenCalled();
  });
});
