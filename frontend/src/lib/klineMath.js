/**
 * 报告「K线」tab 纯函数（计划 D T1.5）——零框架依赖，浏览器 ESM 与 node
 * 直跑（frontend/src/lib/tearsheet.js 同式：改口径先对齐后端
 * backtest/app/report/ohlcv.py，勿单边改）。
 *
 * 输入契约对齐 ohlcv 端点（GET /api/reports/<source>/<id>/ohlcv）：
 * - bars: [{date:"YYYY-MM-DD", open, high, low, close, volume, amount?}]
 *   按日期升序去重（build_ohlcv 已排好，前端不再排）；
 * - marks: 逐笔平铺数组 [{date, order_book_id, side(小写 buy/sell/…|null),
 *   price, quantity}]——**同日可多条不合并**（后端 docstring 钉定：
 *   「渲染方自行按日期分组挂载」），groupMarksByDate 即该分组件。
 */

function finite(v) {
  if (v == null || v === '') return null; // Number(null)===0——null 不得当 0 价
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
}

/**
 * 简单移动平均（收盘价）：out[i] = mean(closes[i-window+1..i])。
 * - 前 window-1 项恒 null（数据不足期段留空——echarts line
 *   connectNulls=false 下不绘制、不跨 null 连线）；
 * - 窗口内任一值非有限（停牌洞/缺值）→ 该点 null，不拿 0 冒充；
 * - window 非正整数 → 全 null（防御，正常传 5/20/60）。
 * O(n·window)，日线量级（≤ 数千行）直接跑，不做滚动和优化。
 */
export function sma(closes, window) {
  const arr = Array.isArray(closes) ? closes : [];
  const out = new Array(arr.length).fill(null);
  if (!Number.isInteger(window) || window <= 0) return out;
  for (let i = window - 1; i < arr.length; i += 1) {
    let sum = 0;
    let ok = true;
    for (let j = i - window + 1; j <= i; j += 1) {
      const v = finite(arr[j]);
      if (v == null) { ok = false; break; }
      sum += v;
    }
    out[i] = ok ? sum / window : null;
  }
  return out;
}

/**
 * marks 按日期分组：Map<"YYYY-MM-DD", mark[]>。
 * - 组内保持输入序（后端已按日期升序平铺，同日多条维持逐笔明细）；
 * - 无 date / 非对象条目丢弃（无法挂 K 轴类目）；
 * - 日期取前 10 位（"YYYY-MM-DD HH:MM:SS" 形态兜底归一到日）。
 */
export function groupMarksByDate(marks) {
  const byDate = new Map();
  for (const m of Array.isArray(marks) ? marks : []) {
    if (!m || typeof m !== 'object' || m.date == null) continue;
    const day = String(m.date).slice(0, 10);
    if (!day) continue;
    if (!byDate.has(day)) byDate.set(day, []);
    byDate.get(day).push(m);
  }
  return byDate;
}

/* -------------------------------------------------------------------
 * 尾注断言（tearsheet.js 同式；node 直跑，无测试基建下的可复现自检）：
 * 关键例钉住——
 * ① 前 window-1 项恒 null（数据不足期不产线），窗口首值落在第 window 项；
 * ② 窗内洞（停牌/缺值）→ null，**不拿 0 冒充**（finite() 把 null 挡在
 *    Number(null)===0 之外——若误放行，含洞例 [4] 会得 2.4 而非 null）；
 * ③ marks 同日多条分组保留逐笔（后端「渲染方自行按日期分组」契约）。
 * 断言命令（仓库根目录）：
 *   node --input-type=module <<'EOF'
 *   const m = await import('./frontend/src/lib/klineMath.js');
 *   const chk = (name, got, want) => {
 *     const ok = JSON.stringify(got) === JSON.stringify(want);
 *     console.log(`${ok ? 'PASS' : 'FAIL'} ${name}: got=${JSON.stringify(got)} want=${JSON.stringify(want)}`);
 *     if (!ok) process.exitCode = 1;
 *   };
 *   chk('MA5(6日) 前4项 null', m.sma([1, 2, 3, 4, 5, 6], 5).slice(0, 4), [null, null, null, null]);
 *   chk('MA5 窗口首值=(1+2+3+4+5)/5', m.sma([1, 2, 3, 4, 5, 6], 5)[4], 3);
 *   chk('MA20(6日) 不足期全 null', m.sma([1, 2, 3, 4, 5, 6], 20), [null, null, null, null, null, null]);
 *   chk('窗内洞→null 不拿0冒充', m.sma([1, 2, null, 4, 5], 5), [null, null, null, null, null]);
 *   const g = m.groupMarksByDate([
 *     { date: '2026-01-05', side: 'buy' },
 *     { date: '2026-01-05', side: 'sell' },
 *     { date: '2026-01-06', side: 'buy' },
 *     { date: null, side: 'buy' },
 *   ]);
 *   chk('分组数(无 date 条目丢弃)', g.size, 2);
 *   chk('同日组内保输入序', g.get('2026-01-05').map((x) => x.side), ['buy', 'sell']);
 *   EOF
 * 期望（手算，2026-12-17 node 实跑全 PASS）：MA5 首值 3=(1+…+5)/5、
 * 次值 4=(2+…+6)/5；含洞窗唯一完整窗 [4] 含 null → 全 null（拿 0 冒充
 * 则得 2.4）；同日 buy/sell 两条同组、顺序不变。
 * ------------------------------------------------------------------- */
