/* 六板块导航（spec §6.2）：导航标签、路由锚点、路径→板块归属。纯数据零依赖。 */

export const SECTIONS = [
  { id: 'overview', label: '概览', path: '/' },
  { id: 'strategies', label: '策略', path: '/strategies' },
  { id: 'backtest', label: '回测', path: '/batch' },
  { id: 'paper', label: '实盘', path: '/paper' },
  { id: 'research', label: '研究', path: '/research' },
  { id: 'data', label: '数据', path: '/market-data' }
];

// 板块内页签（spec §6.2「三页保留，板块内标签切换」）：仅给报头一层渲染的多页板块；
// 数据板块的 MarketData/Layout.vue 自带 6 页签（计划 3 换肤），不在此重复。
export const SUB_SECTIONS = {
  backtest: [
    { id: 'batch', label: '批量回测', path: '/batch' },
    { id: 'reports', label: '报告库', path: '/reports' }
  ],
  research: [
    { id: 'workbench', label: '研究工作台', path: '/research' },
    { id: 'vibe', label: 'AI 研究', path: '/vibe' },
    { id: 'agent', label: 'AI 工程', path: '/agent' }
  ]
};

// 前缀表：以 '/' 结尾的前缀做 startsWith；否则要求整段相等或加 '/' 前缀。
// 旧 backtest 工作台路由（含 /backtests/:id redirect 入口）并入「策略」。
const PREFIX_MAP = [
  ['/strategies', 'strategies'],
  ['/backtest/', 'strategies'],
  ['/backtests/', 'strategies'],
  ['/batch', 'backtest'],
  ['/reports', 'backtest'],
  ['/paper', 'paper'],
  ['/research', 'research'],
  ['/vibe', 'research'],
  ['/agent', 'research'],
  ['/market-data', 'data'],
  ['/setup', 'data']
];

export function activeSectionId(path) {
  const p = String(path == null ? '' : path);
  if (p === '/') return 'overview';
  if (p === '') return null;
  for (const [prefix, id] of PREFIX_MAP) {
    if (prefix.endsWith('/')) {
      if (p.startsWith(prefix)) return id;
    } else if (p === prefix || p.startsWith(`${prefix}/`)) {
      return id;
    }
  }
  return null;
}
