/* legacy 删除级联契约钉（docs/archive/plans/2026-12-20-meridian-w10-brief.md §4）。
   背景：`/backtest/strategy-editor` 是否退役属 P2 待裁决项，而 `deleteStrategyCascade`
   只被该页消费——「历史运行随策略一并清理」这条能力目前**只有 legacy 入口**。
   本 spec 不新增任何入口，只把既有契约钉成可迁移的规格：将来无论落到统一删除流程
   还是后端级联，都能用它证明行为未丢。api 与改名映射全 mock，不依赖后端。 */
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { deleteStrategyCascade } from '@/utils/strategyDeletion';
import { deleteJob, listStrategyJobs } from '@/api/runs';
import { deleteStrategy } from '@/api/strategyFiles';
import {
  getStrategyAliasIds,
  getStrategyRenameMap,
  resolveCurrentStrategyId,
  syncStrategyRenameMap
} from '@/utils/strategyRenameMap';

vi.mock('@/api/runs', () => ({
  deleteJob: vi.fn(),
  listStrategyJobs: vi.fn()
}));
vi.mock('@/api/strategyFiles', () => ({
  deleteStrategy: vi.fn()
}));

vi.mock('@/utils/strategyRenameMap', () => ({
  getStrategyAliasIds: vi.fn(() => []),
  getStrategyRenameMap: vi.fn(() => ({})),
  resolveCurrentStrategyId: vi.fn(() => ''),
  syncStrategyRenameMap: vi.fn()
}));

const httpError = (status, data) =>
  Object.assign(new Error(`HTTP ${status}`), { response: { status, data } });
const jobsPage = (ids) => ({ jobs: ids.map((id) => ({ job_id: id })) });

/** 依次吐给定页；耗尽后一律空页（让 purge 收敛） */
function pageScript(pages) {
  let call = 0;
  listStrategyJobs.mockImplementation(async () => {
    const page = call < pages.length ? pages[call] : { jobs: [] };
    call += 1;
    return page;
  });
}

describe('deleteStrategyCascade 契约', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    pageScript([]);
    deleteJob.mockResolvedValue({ ok: true });
    deleteStrategy.mockResolvedValue({ ok: true });
    resolveCurrentStrategyId.mockImplementation(() => '');
    getStrategyAliasIds.mockImplementation(() => []);
    getStrategyRenameMap.mockImplementation(() => ({}));
  });

  it('空 ID 直接拒，且不发任何请求', async () => {
    await expect(deleteStrategyCascade('   ')).rejects.toThrow('策略 ID 不能为空');
    expect(syncStrategyRenameMap).not.toHaveBeenCalled();
    expect(listStrategyJobs).not.toHaveBeenCalled();
    expect(deleteStrategy).not.toHaveBeenCalled();
  });

  it('先同步改名映射再解析 id（顺序钉）', async () => {
    const order = [];
    syncStrategyRenameMap.mockImplementation(async () => { order.push('sync'); });
    resolveCurrentStrategyId.mockImplementation(() => { order.push('resolve'); return 'uuid-1'; });
    await deleteStrategyCascade('old_stem');
    expect(order).toEqual(['sync', 'resolve']);
  });

  it('canonical 与全部别名都清历史，删除只打 canonical 一次', async () => {
    resolveCurrentStrategyId.mockImplementation(() => 'uuid-1');
    getStrategyAliasIds.mockImplementation(() => ['old_stem', 'older_stem']);
    await deleteStrategyCascade('old_stem');
    const listed = listStrategyJobs.mock.calls.map((call) => call[0]);
    expect(listed).toEqual(['uuid-1', 'old_stem', 'older_stem']);
    expect(deleteStrategy).toHaveBeenCalledTimes(1);
    expect(deleteStrategy).toHaveBeenCalledWith('uuid-1');
  });

  it('列表按 limit 200/offset 0 翻页，删除按 10 个一批并发', async () => {
    const ids = Array.from({ length: 25 }, (_unused, index) => `j${index}`);
    pageScript([jobsPage(ids)]);
    const result = await deleteStrategyCascade('s1');
    expect(listStrategyJobs).toHaveBeenCalledWith('s1', { limit: 200, offset: 0 });
    expect(deleteJob).toHaveBeenCalledTimes(25);
    expect(result).toEqual({ strategyId: 's1', deletedJobs: 25 });
  });

  it('同页重复 job_id 去重，deletedJobs 不虚报', async () => {
    pageScript([jobsPage(['j1', 'j1', 'j2'])]);
    const result = await deleteStrategyCascade('s1');
    expect(deleteJob).toHaveBeenCalledTimes(2);
    expect(result.deletedJobs).toBe(2);
  });

  it('响应形状归一：data 包裹 / items / 裸数组都认', async () => {
    const shapes = [
      { data: { jobs: [{ job_id: 'j1' }] } },
      { items: [{ job_id: 'j2' }] },
      [{ job_id: 'j3' }]
    ];
    const deletedPerShape = [];
    for (let index = 0; index < shapes.length; index += 1) {
      listStrategyJobs.mockReset();
      listStrategyJobs.mockResolvedValueOnce(shapes[index]);
      listStrategyJobs.mockResolvedValue({ jobs: [] });
      const result = await deleteStrategyCascade(`s${index}`);
      deletedPerShape.push(result.deletedJobs);
    }
    expect(deletedPerShape).toEqual([1, 1, 1]);
  });

  it('历史列表 404 视为「无历史」，不阻断策略删除', async () => {
    listStrategyJobs.mockRejectedValue(httpError(404, { error: { message: 'not found' } }));
    const result = await deleteStrategyCascade('s1');
    expect(result.deletedJobs).toBe(0);
    expect(deleteStrategy).toHaveBeenCalledWith('s1');
    expect(deleteJob).not.toHaveBeenCalled();
  });

  it('单任务删除 404 幂等容忍，其它状态原样上抛', async () => {
    pageScript([jobsPage(['j1', 'j2'])]);
    deleteJob.mockRejectedValueOnce(httpError(404, {}));
    const result = await deleteStrategyCascade('s1');
    expect(result.deletedJobs).toBe(2);

    pageScript([jobsPage(['j3'])]);
    deleteJob.mockRejectedValue(httpError(500, { error: { message: 'disk on fire' } }));
    await expect(deleteStrategyCascade('s1')).rejects.toThrow('HTTP 500');
  });

  it('后端未支持（405/501）→ 中文可读错误并点明端点，绝不静默', async () => {
    pageScript([jobsPage(['j1'])]);
    deleteJob.mockRejectedValue(httpError(405, { error: { message: 'Method Not Allowed' } }));
    const err405 = await deleteStrategyCascade('s1').catch((error) => error);
    expect(err405).toBeInstanceOf(Error);
    expect(err405.message).toMatch(/后端未支持 DELETE .*\/api\/runs\/\{id\}.*HTTP 405/);
    expect(err405.message).toMatch(/无法执行/);

    listStrategyJobs.mockRejectedValue(httpError(501, {}));
    const err501 = await deleteStrategyCascade('s1').catch((error) => error);
    expect(err501.message).toMatch(/后端接口不可用：GET .*\/api\/runs\/strategy\/\{id\}.*HTTP 501/);
  });

  it('删除策略 409 → 再清一轮并重试一次；成功即返回累计清理数', async () => {
    pageScript([jobsPage(['j1'])]);
    deleteStrategy.mockRejectedValueOnce(httpError(409, { error: { message: '仍被历史任务引用' } }));
    const result = await deleteStrategyCascade('s1');
    expect(deleteStrategy).toHaveBeenCalledTimes(2);
    expect(result.deletedJobs).toBe(1);
    // 首轮：j1 + 空页；冲突后重清：空页 → 共 3 次列表请求
    expect(listStrategyJobs).toHaveBeenCalledTimes(3);
  });

  it('409 但后端没给 message → 原样上抛（不吞真实故障）', async () => {
    pageScript([]);
    deleteStrategy.mockRejectedValue(httpError(409, null));
    await expect(deleteStrategyCascade('s1')).rejects.toThrow('HTTP 409');
    expect(deleteStrategy).toHaveBeenCalledTimes(1);
  });

  it('历史任务清不完 → 触顶后明确报错，不无限循环', async () => {
    listStrategyJobs.mockImplementation(async () => jobsPage(['j-loop']));
    await expect(deleteStrategyCascade('s1')).rejects.toThrow(/超出上限/);
    expect(listStrategyJobs).toHaveBeenCalledTimes(500);
  });
});
