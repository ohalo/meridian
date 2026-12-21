/* global describe, it, expect, vi, beforeEach */
import { mount } from '@vue/test-utils';
import StrategiesIndex from '@/pages/StrategiesIndex.vue';
import { listStrategies } from '@/api/strategies';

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

// 登记表 uuid 与 ref_id（stem / batch id）刻意不同值：锁死「跳 uuid 不跳 ref_id」。
// uuid 正形 = uuid4().hex（32 位 hex 无连字符，registry.py:121；同 strategy-editor-
// unified.spec.js:31）——带连字符是假形，会被 isUnified（/^[0-9a-f]{32}$/i）误判为非 uuid。
const UUID_A = 'a1b2c3d4e5f67890abcdef1234567890';
const UUID_B = 'ffffffffeeeeddddccccbbbb00000000';
const MIRROR_UUID = '12345678123412341234123456789abc';

function workspaceRow() {
  return {
    id: UUID_A,
    name: 'my_alpha',
    ref_type: 'workspace_file',
    ref_id: 'my_alpha',
    source: 'created',
    classification: 'runnable'
  };
}

function batchRow() {
  return {
    id: UUID_B,
    name: 'jq_corpus_strategy',
    ref_type: 'batch_strategy',
    ref_id: '42',
    source: 'scanned',
    classification: 'runnable'
  };
}

function mirrorRow() {
  return {
    id: MIRROR_UUID,
    name: 'jq_0123456789abcdef0123456789abcdef',
    // 真实镜像行形态：paper 物化的 jq_<hex> 镜像 = 工作台源码文件（ref_type=workspace_file），
    // 非 batch_strategy。镜像识别走 name 正则（MIRROR_NAME_RE），与 ref_type 无关——此改仅
    // 校正 fixture 真值，断言逻辑（镜像行不跳）不动。
    ref_type: 'workspace_file',
    ref_id: '99',
    source: 'imported',
    classification: 'runnable'
  };
}

function mountIndex() {
  const push = vi.fn(() => Promise.resolve());
  const wrapper = mount(StrategiesIndex, {
    shallow: true,
    global: {
      mocks: {
        $router: { push }
      }
    }
  });
  return { wrapper, push };
}

async function flushPromises(times = 8) {
  for (let i = 0; i < times; i += 1) {
    await Promise.resolve();
  }
}

describe('StrategiesIndex goView 统一跳转（T3：编辑器 = 唯一策略工作台）', () => {
  beforeEach(() => {
    listStrategies.mockReset();
    listStrategies.mockResolvedValue({ items: [], total: 0 });
  });

  it('workspace_file 行：跳 strategy-edit，参数 = 登记表 uuid（行 id，非 ref_id）', async () => {
    const { wrapper, push } = mountIndex();
    await flushPromises();
    wrapper.vm.goView(workspaceRow());
    expect(push).toHaveBeenCalledTimes(1);
    expect(push.mock.calls[0][0]).toEqual({
      name: 'strategy-edit',
      params: { id: UUID_A }
    });
  });

  it('batch_strategy 行：不再分叉 batch-strategy-detail，同样跳 strategy-edit + uuid', async () => {
    const { wrapper, push } = mountIndex();
    await flushPromises();
    wrapper.vm.goView(batchRow());
    expect(push).toHaveBeenCalledTimes(1);
    const arg = push.mock.calls[0][0];
    expect(arg).toEqual({
      name: 'strategy-edit',
      params: { id: UUID_B }
    });
    // 旧分叉锁死为零：既不跳 batch-strategy-detail，也不用 ref_id
    expect(arg.name).not.toBe('batch-strategy-detail');
    expect(arg.params.id).not.toBe(batchRow().ref_id);
  });

  it('镜像行（jq_<32位hex>）：维持不跳', async () => {
    const { wrapper, push } = mountIndex();
    await flushPromises();
    wrapper.vm.goView(mirrorRow());
    expect(push).not.toHaveBeenCalled();
  });

  it('行点击 handleRowClick 与 goView 行为一致（batch_strategy 行也跳 strategy-edit + uuid）', async () => {
    const { wrapper, push } = mountIndex();
    await flushPromises();
    wrapper.vm.handleRowClick(batchRow());
    expect(push).toHaveBeenCalledTimes(1);
    expect(push.mock.calls[0][0]).toEqual({
      name: 'strategy-edit',
      params: { id: UUID_B }
    });
  });

  it('行点击 handleRowClick：镜像行不跳', async () => {
    const { wrapper, push } = mountIndex();
    await flushPromises();
    wrapper.vm.handleRowClick(mirrorRow());
    expect(push).not.toHaveBeenCalled();
  });
});