import { describe, it, expect, vi, beforeEach } from 'vitest';
import { createInitGuard, isBundleReady, isInitKnownReady, markInitReady, __resetInitStatusForTest } from '@/lib/initStatus';
import router from '@/router';

describe('isBundleReady', () => {
  it('仅 status === ready 为真', () => {
    expect(isBundleReady({ status: 'ready' })).toBe(true);
    expect(isBundleReady({ status: 'downloading' })).toBe(false);
    expect(isBundleReady(null)).toBe(false);
  });
});

describe('initGuard（仅拦 /）', () => {
  beforeEach(() => __resetInitStatusForTest());

  it('未初始化访问概览 → 跳 /setup/init（system-init）', async () => {
    const fetchStatus = vi.fn().mockResolvedValue({ status: 'downloading' });
    const guard = createInitGuard({ fetchStatus });
    expect(await guard({ name: 'overview-home' })).toEqual({ name: 'system-init' });
    expect(fetchStatus).toHaveBeenCalledTimes(1);
  });

  it('已就绪 → 放行且缓存，第二次不再请求', async () => {
    const fetchStatus = vi.fn().mockResolvedValue({ status: 'ready' });
    const guard = createInitGuard({ fetchStatus });
    expect(await guard({ name: 'overview-home' })).toBe(true);
    expect(await guard({ name: 'overview-home' })).toBe(true);
    expect(fetchStatus).toHaveBeenCalledTimes(1);
    expect(isInitKnownReady()).toBe(true);
  });

  it('接口不可达 → 放行概览（避免死锁，概览各区块自带错误块）', async () => {
    const guard = createInitGuard({ fetchStatus: vi.fn().mockRejectedValue(new Error('net down')) });
    expect(await guard({ name: 'overview-home' })).toBe(true);
    expect(isInitKnownReady()).toBe(false);
  });

  it('非概览路由不检查', async () => {
    const fetchStatus = vi.fn();
    const guard = createInitGuard({ fetchStatus });
    expect(await guard({ name: 'paper' })).toBe(true);
    expect(fetchStatus).not.toHaveBeenCalled();
  });

  it('markInitReady 后守卫直通', async () => {
    markInitReady();
    const fetchStatus = vi.fn();
    const guard = createInitGuard({ fetchStatus });
    expect(await guard({ name: 'overview-home' })).toBe(true);
    expect(fetchStatus).not.toHaveBeenCalled();
  });
});

/* 首航被守卫挂住的最坏 5s 里（bundle-status 慢/不可达），vue-router 尚未挂 history
 * 监听，期间的后退/前进整批丢失且不会置 pendingLocation → 自带的「被取代即取消」
 * 失效 → 迟到返回仍写地址栏，把用户从当前页拽回 /（真机复现：/paper 被拽回 /）。
 * 故守卫须以浏览器位置自证陈旧并作废（返回 false）。 */
describe('initGuard 陈旧作废（等待期间用户已离开概览）', () => {
  beforeEach(() => __resetInitStatusForTest());

  it('地址已离开概览 → 作废本次导航，就绪事实仍入缓存', async () => {
    let live = '/';
    const guard = createInitGuard({
      fetchStatus: vi.fn().mockResolvedValue({ status: 'ready' }),
      getCurrentLocation: () => live
    });
    const pending = guard({ name: 'overview-home', fullPath: '/' });
    live = '/paper';
    expect(await pending).toBe(false);
    expect(isInitKnownReady()).toBe(true);
  });

  it('接口不可达且用户已离开 → 仍作废（fail-open 不给迟到导航写地址栏的机会）', async () => {
    let live = '/';
    const guard = createInitGuard({
      fetchStatus: vi.fn().mockRejectedValue(new Error('net down')),
      getCurrentLocation: () => live
    });
    const pending = guard({ name: 'overview-home', fullPath: '/' });
    live = '/batch';
    expect(await pending).toBe(false);
  });

  it('程序式进概览（地址栏尚未写）不作废', async () => {
    const guard = createInitGuard({
      fetchStatus: vi.fn().mockResolvedValue({ status: 'ready' }),
      getCurrentLocation: () => '/strategies'
    });
    expect(await guard({ name: 'overview-home', fullPath: '/' })).toBe(true);
  });

  it('等待期间用户又回到概览 → 正常放行', async () => {
    let live = '/strategies';
    const guard = createInitGuard({
      fetchStatus: vi.fn().mockResolvedValue({ status: 'downloading' }),
      getCurrentLocation: () => live
    });
    const pending = guard({ name: 'overview-home', fullPath: '/' });
    live = '/';
    expect(await pending).toEqual({ name: 'system-init' });
  });

  it('未注入位置源 → 行为与旧一致（无从自证就不作废）', async () => {
    const guard = createInitGuard({ fetchStatus: vi.fn().mockResolvedValue({ status: 'downloading' }) });
    expect(await guard({ name: 'overview-home', fullPath: '/' })).toEqual({ name: 'system-init' });
  });

  it('位置源抛错 → 不自作聪明作废', async () => {
    const guard = createInitGuard({
      fetchStatus: vi.fn().mockResolvedValue({ status: 'ready' }),
      getCurrentLocation: () => {
        throw new Error('no history');
      }
    });
    expect(await guard({ name: 'overview-home', fullPath: '/' })).toBe(true);
  });
});

describe('路由表接线', () => {
  it('守卫陈旧自证依赖的 history.location 契约在位（hash 模式已归一为 /xxx）', () => {
    const location = router.options.history.location;
    expect(typeof location).toBe('string');
    expect(location.startsWith('/')).toBe(true);
  });

  it('/ = overview-home，/setup/init = system-init，旧 URL 不动', () => {
    expect(router.resolve('/').name).toBe('overview-home');
    expect(router.resolve('/setup/init').name).toBe('system-init');
    expect(router.resolve('/strategies').name).toBe('strategies');
    expect(router.resolve('/reports/batch/9').name).toBe('unified-report');
    expect(router.resolve('/market-data/packages').name).toBe('market-data-packages');
    // catch-all 仍指 /：vue-router 4 的 resolve() 不跟随 redirect（仅在真实
    // 导航时经 handleRedirectRecord 落地），故断言 catch-all 记录的 redirect 目标
    const unknown = router.resolve('/totally-unknown');
    expect(unknown.matched[unknown.matched.length - 1].redirect).toBe('/');
  });
});
