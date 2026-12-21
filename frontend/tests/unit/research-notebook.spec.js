/* ResearchNotebook W3-C 呈现层 spec（docs/superpowers/plans/
   2026-12-19-meridian-w3-brief.md §2 W3-C / §3）。
   只钉新增呈现层：①真契约灌数后列表栏关键 DOM 在场（实测形状：tags 空数组 /
   status ACTIVE / session_status null）；②标题/描述本地检索过滤 + 命中/共 口径诚实；
   ③无命中诚实空态；④列表失败错误 + 重试；⑤status/session 徽与 updated_at 龄期徽分档；
   ⑥API 调用串与参数逐字未变。
   冻结区（iframe 引导/恢复：frameNonce/iframeReadyTimer/isBootstrapping/
   iframePathRecoveryTried/bootstrap 轮询）在本 spec 中零断言。
   API 走 vi.mock('@/api/research')——不依赖后端在跑。写法仿 market-data-packages.spec.js。 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { mount, flushPromises } from '@vue/test-utils';
import ResearchNotebook from '@/pages/ResearchNotebook.vue';
import {
  listResearches,
  getResearch,
  createNotebookSession
} from '@/api/research';

vi.mock('@/api/research', () => ({
  listResearches: vi.fn(),
  getResearch: vi.fn(),
  createResearch: vi.fn(),
  createNotebookSession: vi.fn(),
  updateResearch: vi.fn(),
  deleteResearch: vi.fn(),
  getNotebookSession: vi.fn(),
  refreshNotebookSession: vi.fn(),
  stopNotebookSession: vi.fn()
}));

function updatedAtAgo(days) {
  return new Date(Date.now() - days * 86400000 - 60000).toISOString();
}

/* 实测契约形状（2026-12-19 GET /api/research/items）：
   { items: [{ id, title, description, tags(实测空), status(实测 ACTIVE), kernel(实测 python3),
     notebook_path, session_status(实测 null), created_at, updated_at }] } */
const MEASURED_ITEM = {
  id: 'research_workbench',
  title: '研究工作台',
  description: '默认研究工作台的列表记录。',
  tags: [],
  status: 'ACTIVE',
  kernel: 'python3',
  notebook_path: 'research/notebooks/research_workbench.ipynb',
  session_status: null,
  created_at: '2026-12-01T02:00:00.000Z',
  updated_at: updatedAtAgo(2)
};

function variant(overrides) {
  return { ...MEASURED_ITEM, ...overrides };
}

const wrappers = [];

/* 引导链（冻结区）既有行为灌数：getResearch 命中 → createNotebookSession 返回地址 */
function primeWorkbenchApis() {
  getResearch.mockResolvedValue({
    id: 'research_workbench',
    title: '研究工作台',
    description: '默认研究工作台的列表记录。',
    kernel: 'python3',
    status: 'ACTIVE',
    tags: [],
    notebook_path: 'research/notebooks/research_workbench.ipynb'
  });
  createNotebookSession.mockResolvedValue({
    session_id: 'session-1',
    notebook_url: 'http://localhost:8888/lab?token=abc'
  });
}

function mountPage(items = [MEASURED_ITEM]) {
  listResearches.mockResolvedValue({ items });
  const wrapper = mount(ResearchNotebook);
  wrappers.push(wrapper);
  return wrapper;
}

describe('ResearchNotebook W3-C：研究列表栏呈现层', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    primeWorkbenchApis();
  });

  afterEach(() => {
    wrappers.splice(0).forEach((w) => w.unmount());
  });

  it('契约灌数后列表栏关键 DOM 在场（实测形状：tags 空 / session_status null / status ACTIVE）', async () => {
    const wrapper = mountPage();
    await flushPromises();

    const rail = wrapper.find('.research-rail');
    expect(rail.exists(), '研究列表栏不在场').toBe(true);
    expect(rail.find('.rail-total').text()).toContain('共 1 项');

    const item = rail.find('.rail-item');
    expect(item.find('.rail-item-title').text()).toBe('研究工作台');
    expect(item.find('.rail-item-desc').text()).toContain('默认研究工作台的列表记录。');

    const statusBadge = item.find('.status-badge');
    expect(statusBadge.text()).toBe('ACTIVE');
    expect(statusBadge.classes()).toContain('is-active');

    const sessionBadge = item.find('.session-badge');
    expect(sessionBadge.text(), 'session_status null 应呈「会话未启动」空态').toBe('会话未启动');
    expect(sessionBadge.classes()).toContain('is-idle');

    const age = item.find('.age');
    expect(age.text()).toContain('2 天前');
    expect(age.classes()).not.toContain('warn');
    expect(age.classes()).not.toContain('danger');

    /* 标签诚实空态：禁编造、禁假计数，并给出标签来源说明 */
    expect(item.find('.tag-empty').text()).toBe('暂无标签');
    expect(item.find('.tag-values').exists(), '实测 tags 为空，不得出现标签值').toBe(false);
    expect(rail.find('.rail-note').text()).toContain('tags 字段');
  });

  it('标题/描述本地检索：即时过滤、不区分大小写、命中/共 口径诚实、不重发请求', async () => {
    const wrapper = mountPage([
      MEASURED_ITEM,
      variant({
        id: 'research_alpha',
        title: 'Alpha 动量实验室',
        description: '动量因子研究',
        tags: ['momentum'],
        session_status: 'RUNNING',
        updated_at: updatedAtAgo(10)
      }),
      variant({
        id: 'research_beta',
        title: '债券久期',
        description: '利率与久期监控',
        tags: [],
        status: 'ARCHIVED',
        session_status: null,
        updated_at: updatedAtAgo(40)
      })
    ]);
    await flushPromises();

    const rail = wrapper.find('.research-rail');
    const input = rail.find('input[type="text"]');
    expect(rail.findAll('.rail-item').length).toBe(3);
    expect(rail.find('.rail-total').text()).toContain('共 3 项');
    expect(rail.find('.rail-total').text()).not.toContain('命中');

    /* 描述命中（标题不含关键词） */
    await input.setValue('久期');
    expect(rail.findAll('.rail-item').length).toBe(1);
    expect(rail.find('.rail-item-title').text()).toBe('债券久期');
    expect(rail.find('.rail-total').text()).toContain('命中 1');
    expect(rail.find('.rail-total').text()).toContain('共 3 项');

    /* 标题命中 + 不区分大小写 */
    await input.setValue('ALPHA');
    expect(rail.findAll('.rail-item').length).toBe(1);
    expect(rail.find('.rail-item-title').text()).toBe('Alpha 动量实验室');

    /* 清空恢复全量，命中口径退场 */
    await input.setValue('');
    expect(rail.findAll('.rail-item').length).toBe(3);
    expect(rail.find('.rail-total').text()).not.toContain('命中');

    /* 本地过滤：检索全程不得重发列表请求 */
    expect(listResearches).toHaveBeenCalledTimes(1);
  });

  it('无命中诚实空态：无匹配呈空态，计数口径仍诚实', async () => {
    const wrapper = mountPage([
      MEASURED_ITEM,
      variant({ id: 'research_beta', title: '债券久期', description: '利率与久期监控' })
    ]);
    await flushPromises();

    const rail = wrapper.find('.research-rail');
    await rail.find('input[type="text"]').setValue('不存在的关键词');

    expect(rail.findAll('.rail-item').length).toBe(0);
    expect(rail.find('.rail-state').text()).toContain('无匹配');
    expect(rail.find('.rail-total').text()).toContain('命中 0');
    expect(rail.find('.rail-total').text()).toContain('共 2 项');
  });

  it('列表加载失败：错误在场、工作台主链不受影响，重试重拉且调用串逐字未变', async () => {
    listResearches
      .mockRejectedValueOnce(new Error('研究列表接口不可达'))
      .mockResolvedValue({ items: [MEASURED_ITEM] });
    const wrapper = mount(ResearchNotebook);
    wrappers.push(wrapper);
    await flushPromises();

    const rail = wrapper.find('.research-rail');
    expect(rail.find('.rail-error').text()).toContain('研究列表接口不可达');
    expect(rail.findAll('.rail-item').length).toBe(0);
    /* 列表栏失败不得击穿工作台主区（冻结区行为等价） */
    expect(wrapper.find('.doc-title').text()).toBe('研究工作台');

    expect(listResearches).toHaveBeenCalledTimes(1);
    expect(listResearches).toHaveBeenCalledWith();
    await rail.find('.rail-retry').trigger('click');
    await flushPromises();

    expect(listResearches).toHaveBeenCalledTimes(2);
    expect(wrapper.find('.research-rail .rail-error').exists()).toBe(false);
    expect(wrapper.find('.research-rail .rail-item').exists()).toBe(true);
  });

  it('updated_at 龄期徽分档：新龄不着色、>7d warn、>30d danger、无时间戳降静', async () => {
    const wrapper = mountPage([
      MEASURED_ITEM,
      variant({ id: 'research_w', updated_at: updatedAtAgo(10) }),
      variant({ id: 'research_m', updated_at: updatedAtAgo(40) }),
      variant({ id: 'research_none', updated_at: '' }),
      variant({ id: 'research_today', updated_at: new Date().toISOString() })
    ]);
    await flushPromises();

    const ages = wrapper.findAll('.research-rail .rail-item .age');
    expect(ages.length).toBe(5);
    expect(ages[0].text()).toContain('2 天前');
    expect(ages[0].classes()).not.toContain('warn');
    expect(ages[0].classes()).not.toContain('danger');
    expect(ages[1].classes()).toContain('warn');
    expect(ages[2].classes()).toContain('danger');
    expect(ages[3].text()).toBe('—');
    expect(ages[3].classes()).not.toContain('warn');
    expect(ages[3].classes()).not.toContain('danger');
    expect(ages[4].text()).toBe('今日更新');
  });

  it('session 徽：session_status 有值呈值本身，null 呈「会话未启动」降静', async () => {
    const wrapper = mountPage([
      MEASURED_ITEM,
      variant({ id: 'research_running', title: '运行中的会话', session_status: 'RUNNING' })
    ]);
    await flushPromises();

    const items = wrapper.findAll('.research-rail .rail-item');
    expect(items.length).toBe(2);

    const idleBadge = items[0].find('.session-badge');
    expect(idleBadge.text()).toBe('会话未启动');
    expect(idleBadge.classes()).toContain('is-idle');

    const runningBadge = items[1].find('.session-badge');
    expect(runningBadge.text()).toBe('RUNNING');
    expect(runningBadge.classes()).not.toContain('is-idle');
  });

  it('API 调用串与参数逐字未变（listResearches 无参 / getResearch / createNotebookSession）', async () => {
    mountPage();
    await flushPromises();

    /* 新增呈现层数据源：既有 listResearches（api 文件零改动），无参调用 */
    expect(listResearches).toHaveBeenCalledTimes(1);
    expect(listResearches).toHaveBeenCalledWith();
    /* 冻结区引导链的调用串与参数逐字未变 */
    expect(getResearch).toHaveBeenCalledTimes(1);
    expect(getResearch).toHaveBeenCalledWith('research_workbench');
    expect(createNotebookSession).toHaveBeenCalledTimes(1);
    expect(createNotebookSession).toHaveBeenCalledWith('research_workbench', {
      kernel: 'python3',
      notebook_path: 'research/notebooks/research_workbench.ipynb'
    });
  });
});
