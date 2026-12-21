/* 初始化状态（沿用计划 1 前的唯一就绪源 GET /api/system/bundle-status）。
 * 后端无独立「init 完成」持久标志（已核实），就绪 = bundle status==='ready'。
 * 模块级缓存在页面刷新后自然重置（重新探一次，成本 1 个 GET）。
 * fetchBundleStatus/isBundleReady 已归位 @/api/system（计划 2 台账 5），
 * 此处 import + re-export 保持原有导入面不变（createInitGuard 默认参数亦取此绑定）。 */
import { fetchBundleStatus, isBundleReady } from '@/api/system';

export { fetchBundleStatus, isBundleReady };

let knownReady = null;

export function isInitKnownReady() { return knownReady === true; }
export function markInitReady() { knownReady = true; }
export function __resetInitStatusForTest() { knownReady = null; }

export function createInitGuard({
  fetchStatus = fetchBundleStatus,
  isReady = isBundleReady,
  getCurrentLocation = null
} = {}) {
  return async function initGuard(to) {
    if (to.name !== 'overview-home' || knownReady === true) return true;
    // 进门先取一次浏览器位置：程序式 push 期间地址栏尚未写（落地时才写），
    // 后退/前进则先写地址栏再进守卫——两个基准合起来才分得清「我还没落地」与「用户已经走了」
    const locationAtEntry = readLocation(getCurrentLocation);
    let payload;
    try {
      payload = await fetchStatus();
    } catch (err) {
      // 刻意 fail-open：后端不可达/5xx 放行概览（各区块自带错误块+重试），在此拦截会在后端故障时把用户锁死在守卫外——勿改成 fail-closed
      return isStaleGuard(to, locationAtEntry, getCurrentLocation) ? false : true;
    }
    const ready = isReady(payload);
    // 就绪是事实，与本次导航是否还作数无关：先入缓存，再决定作废
    if (ready) knownReady = true;
    if (isStaleGuard(to, locationAtEntry, getCurrentLocation)) return false;
    return ready ? true : { name: 'system-init' };
  };
}

/* 迟到守卫的自证作废。不这么做的后果已实测复现：首航被本守卫挂住的最坏 5s 里
 * （GET /api/system/bundle-status 慢或不可达），vue-router 还没挂 history 监听
 * （markAsReady 内才 setupListeners），期间的后退/前进整批丢失且不会置
 * pendingLocation → 自带的「被取代即取消」失效 → 守卫迟到返回照样写地址栏，
 * 把用户从当前页拽回 /（真机：/paper 被拽回 /，且这 5s 内的点击全部无效）。
 * 判定基准：live===to 放行（程序式 push 尚未落地 / 用户又回到概览），
 * live===入口位置放行（程序式 push 期间地址栏不动），其余一律作废。 */
function isStaleGuard(to, locationAtEntry, getCurrentLocation) {
  const live = readLocation(getCurrentLocation);
  if (live === null || locationAtEntry === null) return false;
  return live !== to.fullPath && live !== locationAtEntry;
}

function readLocation(getCurrentLocation) {
  if (typeof getCurrentLocation !== 'function') return null;
  try {
    const value = getCurrentLocation();
    return typeof value === 'string' ? value : null;
  } catch (err) {
    return null;
  }
}
