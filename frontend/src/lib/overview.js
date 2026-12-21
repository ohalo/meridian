/* 概览头版拼装纯函数（计划 2）。收益一律经 returnToPctPoints 分派（B1 事故红线），
 * 本文件是概览页唯一允许的数值出口；金额/时间格式沿用仓库既有先例
 * （PaperTrading.vue formatMoney、StrategyBatch.vue shortTime 同款行为）。 */
import { returnToPctPoints } from './returnUnits';

export function summarizeAccounts(accounts) {
  const list = Array.isArray(accounts) ? accounts : [];
  let totalValue = 0;
  let running = 0;
  for (const acct of list) {
    const s = acct && acct.summary;
    const value = Number(s && s.total_value);
    if (Number.isFinite(value)) totalValue += value;
    if (s && s.running === true) running += 1;
  }
  return { count: list.length, running, totalValue };
}

export function accountReturnPctPoints(acct) {
  const s = acct && acct.summary;
  return returnToPctPoints(s && s.return_pct, 'paper');
}

export function reportReturnPctPoints(item) {
  const source = item && item.source;
  const metrics = (item && item.metrics) || {};
  const raw = source === 'paper' ? metrics.return_pct : metrics.total_return;
  return returnToPctPoints(raw, source);
}

export function formatPctPoints(points) {
  if (points == null || !Number.isFinite(points)) return { sign: 'flat', text: '—' };
  if (points > 0) return { sign: 'up', text: `▲${points.toFixed(2)}%` };
  if (points < 0) return { sign: 'down', text: `▼${Math.abs(points).toFixed(2)}%` };
  return { sign: 'flat', text: '·0.00%' };
}

export function formatMoney(value) {
  // 计划勘误：Number(null)===0 会把缺值显成 '0'，违背本文件测试与
  // PaperTrading.vue formatMoney 先例（v == null → '—'），补空值守卫。
  if (value == null) return '—';
  const n = Number(value);
  if (!Number.isFinite(n)) return '—';
  return n.toLocaleString('zh-CN', { maximumFractionDigits: 2 });
}

export function shortTime(iso) {
  if (!iso) return '—';
  return String(iso).replace('T', ' ').slice(5, 16);
}

export function progressPercent(progress) {
  const total = Number(progress && progress.total);
  const completed = Number(progress && progress.completed);
  if (!Number.isFinite(total) || total <= 0) return 0;
  if (!Number.isFinite(completed) || completed <= 0) return 0;
  return Math.min(100, Math.round((completed / total) * 100));
}