/**
 * 报告「绩效」tearsheet 纯函数（计划 C T9）——零框架依赖，浏览器 ESM 与 node 直跑。
 *
 * 口径与后端对齐（改口径先对齐 backtest/app/report/*，勿单边改）：
 * - 年化 252：attribution.DEFAULT_BARS_PER_YEAR / risk_xray.PERIODS_PER_YEAR /
 *   validation.PERIODS_PER_YEAR 同值；
 *   夏普 = mean/std(ddof=1)×√252（validation._sharpe 同口径），
 *   std ≤ 1e-12（validation._DEGENERATE_DISPERSION_ATOL 同值）→ null，
 *   退化不用 0 冒充。
 * - 回撤 = 净值/历史峰值 − 1（RunReport.vue drawdownSeries /
 *   risk_xray._drawdown_section / validation._max_drawdown 同口径）；
 *   annualBreakdown 的年段峰值自「上年末锚点」起步重置（年内口径）。
 * - 日收益 r_t = nav_t / nav_{t-1} − 1，但先把无效点（非有限/≤0）剔除后
 *   跨洞重接邻再差分；后端 attribution.returns_from_nav 是缺前值当日直接
 *   跳过（不跨洞重接）。净值无洞时两式逐值一致；有洞时本表相邻对跨度可
 *   大于 1 个交易日（展示级口径，勿与后端日收益序列逐值对账）。
 * - 月度收益 = 月末净值 / 上月末净值 − 1（月末 = 该月最后一个有效点），
 *   逐月链式复利——「月初」即上月末（复利链乘口径）；首个观测月基数 =
 *   序列首个有效净值点；无观测月 → null 且链不断（下月基数仍取最近观测月末）。
 * - YTD 列 = 该年已有月度收益链乘 Π(1+r_m) − 1。
 * - 周胜率：日收益按 5 个连续交易日成组（周 ≈ 5 交易日，无日历输入时的
 *   行业惯用近似），组内链乘 > 0 记周胜；末尾不足 5 日按实际天数成组计入。
 * - 求和用 reduce（展示级；后端用 math.fsum，差异远小于展示位数）。
 */

const PERIODS_PER_YEAR = 252;
const DEGENERATE_ATOL = 1e-12;

function finite(v) {
  if (v == null || v === '') return null; // Number(null)===0——null 不得当 0 收益
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
}

/** dates+nav → 有效点序列 [{date, value}]（按原顺序；无效点剔除，相邻即成环比对）。 */
function validPoints(dates, nav) {
  const out = [];
  const n = Math.min((dates || []).length, (nav || []).length);
  for (let i = 0; i < n; i += 1) {
    const v = finite(nav[i]);
    if (v == null || v <= 0) continue;
    out.push({ date: String((dates || [])[i] ?? ''), value: v });
  }
  return out;
}

/** 样本标准差 ddof=1；n<2 或退化/非有限 → null（validation._sharpe 守卫同式）。 */
function sampleStd(values) {
  const n = values.length;
  if (n < 2) return null;
  const mean = values.reduce((s, v) => s + v, 0) / n;
  const variance = values.reduce((s, v) => s + (v - mean) ** 2, 0) / (n - 1);
  const std = Math.sqrt(variance);
  if (!(std > DEGENERATE_ATOL) || !Number.isFinite(std)) return null;
  return std;
}

/** 年化夏普（口径见文件头）；观测 <2 或退化 → null。 */
function sharpe(returns) {
  const std = sampleStd(returns);
  if (std == null) return null;
  const mean = returns.reduce((s, v) => s + v, 0) / returns.length;
  return (mean / std) * Math.sqrt(PERIODS_PER_YEAR);
}

/**
 * 月度收益矩阵（行=自然年，列=1..12 + YTD）。
 * 返回 {available, years:[{year, months:(Array<12> 小数|null), ytd:number|null,
 *        ytd_month:string|null}]}；无有效点 → available:false。
 */
export function monthlyReturns(dates, nav) {
  const points = validPoints(dates, nav);
  if (!points.length) return { available: false, years: [] };
  // 月末 = 该月最后一个有效点（points 已按时间序）
  const monthEnd = new Map(); // 'YYYY-MM' -> value
  for (const p of points) {
    const key = p.date.slice(0, 7);
    if (/^\d{4}-\d{2}$/.test(key)) monthEnd.set(key, p.value);
  }
  const keys = [...monthEnd.keys()].sort();
  if (!keys.length) return { available: false, years: [] };
  // 链式复利：首个观测月基数 = 序列首个有效净值点
  const byYear = new Map(); // year -> {months: Array(12), chain}
  let prevEnd = null;
  for (const key of keys) {
    const year = Number(key.slice(0, 4));
    const month = Number(key.slice(5, 7));
    if (!byYear.has(year)) {
      byYear.set(year, { year, months: new Array(12).fill(null), chain: 1 });
    }
    const row = byYear.get(year);
    const end = monthEnd.get(key);
    const base = prevEnd == null ? points[0].value : prevEnd;
    const r = base > 0 ? end / base - 1 : null;
    row.months[month - 1] = r;
    if (r != null) row.chain *= 1 + r;
    prevEnd = end;
  }
  const years = [...byYear.values()]
    .sort((a, b) => a.year - b.year)
    .map((row) => {
      const present = row.months.map((v, i) => (v == null ? -1 : i))
        .filter((i) => i >= 0);
      return {
        year: row.year,
        months: row.months,
        ytd: row.chain - 1,
        ytd_month: present.length ? `${row.year}-${String(present[present.length - 1] + 1).padStart(2, '0')}` : null,
      };
    });
  return { available: true, years };
}

/**
 * 日/周胜率（winRates(dailyReturns)）：null/非有限剔除后——
 * 日胜率 = 正收益天数/有效天数；周胜率 = 5 日连续分组链乘>0 的组占比。
 * 返回 {daily:{count,wins,rate}, weekly:{count,wins,rate}}；无样本 rate=null。
 */
export function winRates(dailyReturns) {
  const rets = (dailyReturns || [])
    .map(finite)
    .filter((v) => v != null);
  const dailyWins = rets.filter((v) => v > 0).length;
  let weeklyWins = 0;
  let weeklyCount = 0;
  for (let i = 0; i < rets.length; i += 5) {
    const chunk = rets.slice(i, i + 5);
    const compounded = chunk.reduce((w, r) => w * (1 + r), 1) - 1;
    weeklyCount += 1;
    if (compounded > 0) weeklyWins += 1;
  }
  return {
    daily: {
      count: rets.length, wins: dailyWins,
      rate: rets.length ? dailyWins / rets.length : null,
    },
    weekly: {
      count: weeklyCount, wins: weeklyWins,
      rate: weeklyCount ? weeklyWins / weeklyCount : null,
    },
  };
}

/**
 * 逐年分解（收益/最大回撤/夏普）。
 * 段界 = 自然年；第 2 个自然年起以「上年末有效净值」为锚点计入跨年日收益
 * （validation._walk_forward_section 边界收益归后段同语义）。
 * 返回 [{year, start_date, end_date, return, max_drawdown, sharpe,
 *        observations}]（升序）；无有效点 → []。
 */
export function annualBreakdown(dates, nav) {
  const points = validPoints(dates, nav);
  if (!points.length) return [];
  const years = []; // {year, first, last, returns:[], start_date, end_date}
  const index = new Map(); // year -> entry
  let anchor = null; // 上年末净值
  let anchorDate = null;
  let current = null;
  const flush = () => { if (current) years.push(current); current = null; };
  points.forEach((p, i) => {
    const year = Number(p.date.slice(0, 4));
    if (!Number.isFinite(year)) return;
    let isNewYear = false;
    if (!current || current.year !== year) {
      flush();
      isNewYear = true;
      current = {
        year, anchor, anchorDate,
        returns: [],
        first: p.value, last: p.value,
        start_date: p.date, end_date: p.date,
      };
      if (index.has(year)) current = null; // 自然年非单调（脏数据）：放弃该行
      else if (current) index.set(year, current);
      if (!current) return;
      if (anchor != null && anchor > 0) {
        current.returns.push(p.value / anchor - 1); // 跨年边界收益归本年
      }
    }
    // 跨年日已以锚点计入，通用环比仅在年内进行（否则边界收益双计）
    if (i > 0 && !isNewYear) {
      const prev = points[i - 1].value;
      if (prev > 0) current.returns.push(p.value / prev - 1);
    }
    current.last = p.value;
    current.end_date = p.date;
    anchor = p.value;
    anchorDate = p.date;
  });
  flush();
  return years.map((y) => {
    // 年内回撤：峰值自上年末锚点起步（无锚点则本年首点，锚点即路径首点）
    const start = y.anchor != null ? y.anchor : y.first;
    const levels = [start];
    let level = start;
    for (const r of y.returns) {
      level *= 1 + r;
      levels.push(level);
    }
    let peak = -Infinity;
    let maxDd = 0;
    for (const v of levels) {
      if (v > peak) peak = v;
      const dd = peak > 0 ? v / peak - 1 : null;
      if (dd != null && dd < maxDd) maxDd = dd;
    }
    return {
      year: y.year,
      start_date: y.start_date,
      end_date: y.end_date,
      return: start > 0 ? y.last / start - 1 : null,
      max_drawdown: maxDd,
      sharpe: sharpe(y.returns),
      observations: y.returns.length,
    };
  });
}

/* ---------------------------------------------------------------------
 * node 验证（手动，无测试框架依赖）。fixture（2024-01 → 2024-03）：
 *   dates = ['2024-01-02','2024-01-15','2024-01-31','2024-02-29','2024-03-29']
 *   nav   = [1.0, 1.02, 1.05, 1.1025, 0.99225]
 * 验证命令（仓库根目录）：
 *   node --input-type=module <<'EOF'
 *   const m = await import('./frontend/src/lib/tearsheet.js');
 *   const dates = ['2024-01-02','2024-01-15','2024-01-31','2024-02-29','2024-03-29'];
 *   const nav = [1.0, 1.02, 1.05, 1.1025, 0.99225];
 *   console.log(JSON.stringify(m.monthlyReturns(dates, nav)));
 *   console.log(JSON.stringify(m.winRates([null, 0.02, 1.05/1.02-1, 0.05, -0.10])));
 *   console.log(JSON.stringify(m.annualBreakdown(dates, nav)));
 *   EOF
 * 期望值（手算，2026-12-17 对照通过）：
 * - 月度：2024-01 = 1.05/1.0−1 = 0.05；2024-02 = 1.1025/1.05−1 = 0.05；
 *   2024-03 = 0.99225/1.1025−1 = −0.10；YTD = 1.05×1.05×0.9−1 = −0.00775。
 *   （即 months[0]≈0.05、months[1]≈0.05、months[2]≈−0.1，ytd≈−0.00775）
 * - 胜率：日 = 3胜/4有效 = 0.75；周 = 单组链乘 −0.00775 ≤ 0 → 0/1 = 0。
 * - 年度：2024 return = 0.99225/1.0−1 = −0.00775；max_drawdown =
 *   0.99225/1.1025−1 = −0.10；夏普（日收益 [0.02, 1.05/1.02−1, 0.05, −0.10]，
 *   mean≈−1.4706e−4、std(ddof1)≈0.0677372、×√252）≈ −0.0345；observations=4。
 *
 * 跨年 fixture（钉住「边界收益归后段、只计一次」，单自然年用例钉不住；
 * 把 annualBreakdown 的 `i > 0 && !isNewYear` 改回 `i > 0` 下本组必红：
 * 2024 observations 变 3、max_drawdown 变 ≈−0.19）：
 *   dates = ['2023-12-01','2023-12-29','2024-01-05','2024-01-31']
 *   nav   = [1.0, 1.2, 1.08, 1.188]
 * 断言命令（仓库根目录）：
 *   node --input-type=module <<'EOF'
 *   const m = await import('./frontend/src/lib/tearsheet.js');
 *   const chk = (name, got, want) => {
 *     const ok = typeof want === 'number'
 *       ? Number.isFinite(got) && Math.abs(got - want) < 1e-9
 *       : got === want;
 *     console.log(`${ok ? 'PASS' : 'FAIL'} ${name}: got=${got} want=${want}`);
 *     if (!ok) process.exitCode = 1;
 *   };
 *   const y = m.annualBreakdown(
 *     ['2023-12-01','2023-12-29','2024-01-05','2024-01-31'],
 *     [1.0, 1.2, 1.08, 1.188]);
 *   chk('rows', y.length, 2);
 *   chk('2023 observations', y[0].observations, 1);
 *   chk('2023 return', y[0].return, 0.2);
 *   chk('2024 observations(跨年边界只计一次、归后段)', y[1].observations, 2);
 *   chk('2024 return(锚点=上年末1.2)', y[1].return, -0.01);
 *   chk('2024 max_drawdown(1.08/1.2−1，勿双计成≈−0.19)', y[1].max_drawdown, -0.10);
 *   EOF
 * 期望（手算，2026-12-17 node 实跑全 PASS）：2023 obs=1、return=1.2/1.0−1=0.2
 * （锚点缺失→首点起）；2024 obs=2（边界 −0.10 归本年一次 + 年内 +0.10）、
 * return=1.188/1.2−1=−0.01、mdd=1.08/1.2−1=−0.10、夏普=0（收益 ±0.10 对称）。
 * ------------------------------------------------------------------- */
