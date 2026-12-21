/* 统一删除确认框的「同时清理历史运行产物」显式选项（P2 裁决①落点，2026-12-20 W13）。
   钉：①默认不勾——不勾选时统一删除零 legacy 请求（破坏性范围不得默认扩张）；
   ②勾选才清，且清理用登记表行的 ref_id（legacy 侧真身），不是登记表 uuid；
   ③顺序：先清历史再删登记（反序会留下「策略没了、历史还在」的半态）；
   ④清理失败 → 该行不调用统一删除端点，错误文案说明是清理/删除中断；
   ⑤批量逐行按各自 ref_id 清；⑥解析不出 ref_id 的行不提供该选项（不给假承诺）；
   ⑦勾选态不残留（关框、跑完都要复位，避免下次误清）。
   api 与 util 全 mock，不依赖后端。 */
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { mount } from '@vue/test-utils';
import StrategiesIndex from '@/pages/StrategiesIndex.vue';
import { deleteStrategy, listStrategies } from '@/api/strategies';
import { purgeStrategyRuns } from '@/utils/strategyDeletion';

vi.mock('@/api/strategies', () => ({
  listStrategies: vi.fn(),
  createStrategy: vi.fn(),
  importStrategy: vi.fn(),
  scanStrategies: vi.fn(),
  deleteStrategy: vi.fn(),
  startBatch: vi.fn()
}));

vi.mock('@/api/batch', () => ({
  runStrategy: vi.fn()
}));

vi.mock('@/utils/strategyDeletion', () => ({
  purgeStrategyRuns: vi.fn(),
  deleteStrategyCascade: vi.fn()
}));

const UUID_A = 'a1b2c3d4e5f67890abcdef1234567890';
const UUID_B = 'ffffffffeeeeddddccccbbbb00000000';

function workspaceRow() {
  return {
    id: UUID_A, name: 'my_alpha', ref_type: 'workspace_file', ref_id: 'my_alpha',
    source: 'created', classification: 'runnable'
  };
}

function batchRow() {
  return {
    id: UUID_B, name: 'jq_corpus_strategy', ref_type: 'batch_strategy', ref_id: '42',
    source: 'scanned', classification: 'runnable'
  };
}

const flush = async (times = 8) => {
  for (let i = 0; i < times; i += 1) {
    await Promise.resolve();
  }
};

async function mounted() {
  const wrapper = mount(StrategiesIndex, {
    shallow: true,
    global: { mocks: { $router: { push: vi.fn(() => Promise.resolve()) } } }
  });
  await flush();
  return wrapper;
}

describe('统一删除确认框 · 历史运行级联清理选项', () => {
  beforeEach(() => {
    listStrategies.mockReset().mockResolvedValue({ items: [], total: 0 });
    deleteStrategy.mockReset().mockResolvedValue({ ok: true });
    purgeStrategyRuns.mockReset().mockResolvedValue({ strategyId: 'my_alpha', deletedJobs: 3 });
  });

  it('默认不勾：确认框打开即 OFF，且确认删除零历史清理请求', async () => {
    const wrapper = await mounted();
    wrapper.vm.handleDelete(workspaceRow());
    await wrapper.vm.$nextTick();
    const box = wrapper.find('.dialog-purge input');
    expect(box.exists()).toBe(true);
    expect(box.element.checked).toBe(false);
    expect(wrapper.vm.purgeRuns).toBe(false);

    await wrapper.vm.confirmDelete();
    await flush();
    expect(purgeStrategyRuns).not.toHaveBeenCalled();
    expect(deleteStrategy).toHaveBeenCalledTimes(1);
    expect(deleteStrategy).toHaveBeenCalledWith(UUID_A);
  });

  it('勾选：用 ref_id 清理（不是 uuid），且严格先清后删', async () => {
    const calls = [];
    purgeStrategyRuns.mockImplementation(async (id) => {
      calls.push(`purge:${id}`);
      return { strategyId: id, deletedJobs: 7 };
    });
    deleteStrategy.mockImplementation(async (id) => {
      calls.push(`delete:${id}`);
      return { ok: true };
    });
    const wrapper = await mounted();
    wrapper.vm.handleDelete(workspaceRow());
    await wrapper.vm.$nextTick();
    await wrapper.find('.dialog-purge input').setValue(true);
    expect(wrapper.vm.purgeRuns).toBe(true);

    await wrapper.vm.confirmDelete();
    await flush();
    expect(calls).toEqual(['purge:my_alpha', `delete:${UUID_A}`]);
    expect(wrapper.vm.toastMessage).toContain('清理历史运行 7 个');
  });

  it('批量：逐行按各自 ref_id 清理后再删登记', async () => {
    const purged = [];
    purgeStrategyRuns.mockImplementation(async (id) => {
      purged.push(id);
      return { strategyId: id, deletedJobs: 2 };
    });
    const wrapper = await mounted();
    wrapper.vm.pendingSkipCount = 0;
    wrapper.vm.pendingDeleteRows = [workspaceRow(), batchRow()];
    wrapper.vm.purgeRuns = true;
    wrapper.vm.showDeleteModal = true;

    await wrapper.vm.confirmDelete();
    await flush();
    expect(purged).toEqual(['my_alpha', '42']);
    expect(deleteStrategy.mock.calls.map((c) => c[0])).toEqual([UUID_A, UUID_B]);
    expect(wrapper.vm.toastMessage).toContain('清理历史运行 4 个');
  });

  it('无可清理时口径诚实：提示「历史运行无可清理」而不是虚报条数', async () => {
    purgeStrategyRuns.mockResolvedValue({ strategyId: 'my_alpha', deletedJobs: 0 });
    const wrapper = await mounted();
    wrapper.vm.handleDelete(workspaceRow());
    await wrapper.vm.$nextTick();
    await wrapper.find('.dialog-purge input').setValue(true);
    await wrapper.vm.confirmDelete();
    await flush();
    expect(wrapper.vm.toastMessage).toContain('历史运行无可清理');
  });

  it('清理失败：该行不调用统一删除端点，错误文案说明是清理/删除中断', async () => {
    purgeStrategyRuns.mockRejectedValue({ response: { status: 405, data: { message: '后端未支持该接口 Method Not Allowed' } } });
    const wrapper = await mounted();
    wrapper.vm.handleDelete(workspaceRow());
    await wrapper.vm.$nextTick();
    await wrapper.find('.dialog-purge input').setValue(true);

    await wrapper.vm.confirmDelete();
    await flush();
    expect(deleteStrategy).not.toHaveBeenCalled();
    expect(wrapper.vm.toastMessage).toContain('历史运行清理/删除中断');
    expect(wrapper.vm.toastMessage).toContain('Method Not Allowed');
  });

  it('行缺 ref_id：不提供该选项（解析不出 legacy 身份就不给假承诺）', async () => {
    const wrapper = await mounted();
    const row = workspaceRow();
    delete row.ref_id;
    wrapper.vm.handleDelete(row);
    await wrapper.vm.$nextTick();
    expect(wrapper.vm.pendingPurgeable).toBe(false);
    expect(wrapper.find('.dialog-purge input').exists()).toBe(false);
  });

  it('勾选态不残留：关框复位、跑完复位、重开仍为 OFF', async () => {
    const wrapper = await mounted();
    wrapper.vm.handleDelete(workspaceRow());
    await wrapper.vm.$nextTick();
    await wrapper.find('.dialog-purge input').setValue(true);
    wrapper.vm.closeDeleteModal();
    expect(wrapper.vm.purgeRuns).toBe(false);

    wrapper.vm.handleDelete(workspaceRow());
    expect(wrapper.vm.purgeRuns).toBe(false);
    await wrapper.vm.$nextTick();
    await wrapper.find('.dialog-purge input').setValue(true);
    await wrapper.vm.confirmDelete();
    await flush();
    expect(wrapper.vm.purgeRuns).toBe(false);
  });
});
