/**
 * 收益率单位分派纯函数（计划 D T4 审查修批 B1）——零框架依赖，浏览器
 * ESM 与 node 直跑（src/lib/klineMath.js 同式）。
 *
 * 后端实存单位（2026-12-17 逐行核实，改口径先对齐后端勿单边改）：
 * - batch：``batch_runs.total_return`` 等 = **分数**（0.2706 = 27.06%），
 *   展示 ×100 转百分点；
 * - job：``extracted.json summary.total_returns`` = 分数，同上；
 * - paper：``paper_equity.return_pct`` = **百分点**——引擎入库前已
 *   ×100（backtest/app/paper/engine.py `(total_value-initial)/initial*100.0`、
 *   runner.py 同式），且语义为**开账户起累计**收益（非「当日」）。
 *   直显，再乘 100 即 B1 事故（27.06 → +2706%）。
 * 参照系：PaperTrading.vue formatPct / PaperAccountDetail.vue fmtPct
 * 对 return_pct 均不乘 100。
 */

/**
 * 收益值 → 百分点（按源单位分派，唯一口径）。
 * - source === 'paper'：值已是百分点，原样返回；
 * - 其它源（batch/job）：分数 ×100；
 * - null/''/非有限 → null（'—' 与符号/小数位是渲染方风格，不归本函数）。
 *
 * @param {*} value 原始收益值（分数或百分点，随 source）
 * @param {string} source 报告源 batch|job|paper
 * @returns {number|null} 百分点数值（正负保留），或 null
 */
export function returnToPctPoints(value, source) {
  if (value == null || value === '') return null;
  const n = Number(value);
  if (!Number.isFinite(n)) return null;
  return source === 'paper' ? n : n * 100;
}

/* 行为断言已转正为正式测试（T7）：tests/unit/returnUnits.spec.js
 * （vitest，随 `npm run test:unit` 跑）。原尾注 node 直跑自检块删除——
 * 覆盖意图不变：分数源 ×100 / paper 百分点直显（B1 事故例 27.06 非
 * 2706）/ null、''、NaN → null / 负值符号保留 / 0 值不冒充缺值。 */
