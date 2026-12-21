/* ⌘K 命令源拼装与过滤（纯函数）。页面组来自六板块 + 两个补充入口；
 * 策略/报告来自既有列表 API 的一次性快照（调用方负责拉取与缓存）。 */
import { SECTIONS } from './navSections';

const EXTRA_PAGES = [
  { id: 'page:/reports', group: '页面', label: '报告库', hint: '/reports', path: '/reports' },
  { id: 'page:/setup/init', group: '页面', label: '初始化向导', hint: '/setup/init', path: '/setup/init' }
];

const RESULT_LIMIT = 20;

export function buildCommandItems({ strategies = [], reports = [] } = {}) {
  const pages = SECTIONS.map(s => ({
    id: `page:${s.path}`, group: '页面', label: s.label, hint: s.path, path: s.path
  })).concat(EXTRA_PAGES);
  const strategyItems = strategies.map(s => ({
    id: `strategy:${s.id}`, group: '策略', label: s.name || s.id,
    hint: `策略 · ${s.classification || '未知'}`, path: `/strategies/${s.id}/edit`
  }));
  const reportItems = reports.map(r => ({
    id: `report:${r.report_key}`, group: '报告',
    label: r.name || r.strategy_name || String(r.id),
    hint: `报告 · ${r.source}`, path: `/reports/${r.source}/${r.id}`
  }));
  return pages.concat(strategyItems, reportItems);
}

export function filterCommands(items, query) {
  const list = Array.isArray(items) ? items : [];
  const q = String(query == null ? '' : query).trim().toLowerCase();
  const matched = q
    ? list.filter(i => `${i.label} ${i.hint}`.toLowerCase().includes(q))
    : list;
  return matched.slice(0, RESULT_LIMIT);
}