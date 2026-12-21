// 统一回测报告数据契约 + 三源适配器（batch / job 工作台 / paper 模拟盘）。
// 契约（RunReport.vue 消费）：
// { source, id, status, statusText, hero{runBadge,title,chips[]},
//   links[{label,to}], error, notice, kpis[{label,value}],
//   equity{dates[],nav[],benchmark_nav[]}, trades[{datetime,code,name,side,effect,price,quantity}],
//   positions[{code,name,quantity,avg_cost,market_value}]|null, metrics[{label,value}], metricsNote,
//   capabilities{positions:boolean, target_positions:false}, strategyUuid }
// strategyUuid = 统一登记表 uuid（规格 2026-12-19-unified-strategy-subsystem §2 报告侧收尾：
// 代码 tab 走 GET /api/strategies/<uuid>、「策略编辑」link 指 /strategies/<uuid>/edit）。
// 可得性实态（T6 后端补键已落地——三源 payload 键已带）：
// - paper：列 paper_accounts.strategy_uuid（get_account SELECT * 透传；旧行
//   workspace_file 映射回填）；
// - batch：run 行带 strategy_uuid（get_run 登记表 JOIN COALESCE 补键）；
// - job：result 顶层带 strategy_uuid（api_job_result 补键，job_meta
//   .strategy_id → workspace_file 反查）；状态端点无身份字段。
// 统一语义：null = 未登记回落（旧行/语料未关联登记表），非「待补键」。
// 消费点（links / RunReport 代码 tab）一律「uuid 存在则用、缺回落现状」：
// 已登记 → 统一端点/编辑页；未登记（null）→ batch link 维持 /batch/strategies/:id、
// 代码 tab no_uuid 显式提示。前端零特判（键在则用、null 则落现状）。
import axiosInstance from '@/utils/axios';
import { getRunReport } from './batch';
import { getJob, getResult } from './backtest';
import { getAccount, getEquity, getTrades, getPositions } from './paper';
import { returnToPctPoints } from '@/lib/returnUnits';

const STATUS_TEXT = {
  success: '成功', failed: '失败', failure: '失败', no_trade: '无成交',
  running: '运行中', skipped: '跳过', FINISHED: '完成', FAILED: '失败',
  RUNNING: '运行中', PENDING: '排队中',
};

// null/undefined/'' 一律按缺值处理（→ null → 展示层 '—'）——旧实现直接
// Number(v)，而 Number(null)=0、Number('')=0 都是有限数，job KPI 缺键会
// 拿 0 冒充缺值（'0.0%'/'0.00'），且 paper positions 的市值回算分支
// （mv 缺键 → latest_close×quantity）因 mv 恒非 null 永不可达。与
// PositionsTab.vue 本地 num 同形态（打磨批 B/F2）。
function num(v) {
  if (v == null || v === '') return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
}

// batch/job 侧收益为分数（fraction），×100 展示。
function fmtPct(v) {
  const n = num(v);
  return n == null ? '—' : `${(n * 100).toFixed(1)}%`;
}

// paper 侧 return_pct 入库已是百分点（engine.py/runner.py ×100.0，累计语义），
// 直接展示、不再乘——单位分派统一走 returnToPctPoints（审查 B1/连坐）。
function fmtPctPoints(v) {
  const n = returnToPctPoints(v, 'paper');
  return n == null ? '—' : `${n.toFixed(1)}%`;
}

function fmtFixed(v, digits = 2) {
  const n = num(v);
  return n == null ? '—' : n.toFixed(digits);
}

function pick(obj, keys) {
  for (const k of keys) {
    if (obj && obj[k] != null && obj[k] !== '') return obj[k];
  }
  return null;
}

// trades 形态规整：数组 | {columns, items|records}
function normalizeTradeRows(raw) {
  let rows = [];
  if (Array.isArray(raw)) {
    rows = raw;
  } else if (raw && typeof raw === 'object') {
    const items = raw.items || raw.records || raw.rows;
    const cols = raw.columns;
    if (Array.isArray(items)) {
      if (Array.isArray(cols) && items.length
          && !Array.isArray(items[0])) {
        // columns + 值数组（按列对齐）
        rows = items.map((arr) => {
          const o = {};
          cols.forEach((c, i) => { o[typeof c === 'string' ? c : c.key] = arr[i]; });
          return o;
        });
      } else {
        rows = items;
      }
    }
  }
  return rows.map((t) => ({
    datetime: String(pick(t, ['datetime', 'trading_datetime', 'trade_date',
      'trade_time', 'created_at', 'date', 'time']) || ''),
    code: String(pick(t, ['order_book_id', 'code', 'security', 'symbol_code']) || ''),
    name: String(pick(t, ['symbol', 'name', 'symbol_name', 'instrument_name']) || ''),
    side: String(pick(t, ['side', 'direction', 'buy_sell']) || ''),
    effect: String(pick(t, ['position_effect', 'offset', 'offset_flag']) || ''),
    price: num(pick(t, ['last_price', 'price', 'trade_price', 'exec_price'])),
    quantity: num(pick(t, ['last_quantity', 'quantity', 'volume', 'amount'])),
  }));
}

// KPI 数值色不带数据层颜色（计划 3 任务 9）：RunReport .kpi-value 继承
// body ink，模板 :style="{ color: k.color }" 绑定值 undefined 自然失效。
function buildKpis(specs) {
  return specs.map(([label, value]) => ({ label, value }));
}

// capabilities 契约 = 后端 app/report/sources.py::_capabilities 公式同、输入异：
// 后端按统一 payload 的每日持仓行判定，客户端按旧 adapter 端点当前可见的
// 持仓数据推导（{positions: bool, target_positions: false}）。客户端可见
// ⊆ 服务端，属 fail-closed（batch extracted.positions 未透出 → false，持仓
// tab 只隐藏不误开；归因/工作室 tab 内分段自降级不受影响）。统一 payload
// 端点上线后改取服务端 capabilities（接线归 T10，本次不做）；端点若已透传
// capabilities 键则优先原样使用（raw 参数）。
function deriveCapabilities(raw, positions) {
  if (raw && raw.capabilities && typeof raw.capabilities === 'object') {
    return {
      positions: !!raw.capabilities.positions,
      target_positions: !!raw.capabilities.target_positions,
    };
  }
  return {
    positions: Array.isArray(positions) ? positions.length > 0 : false,
    target_positions: false,
  };
}

/* ---------- batch（批量回测） ---------- */
async function batchReport(id) {
  const res = await getRunReport(id);
  if (!res.ok) throw new Error((res.error && res.error.message) || res.error || '报告加载失败');
  const r = res.run || {};
  const s = res.summary || {};
  const eq = res.equity || {};
  const status = r.status || 'unknown';
  const benchCode = r.benchmark || s.benchmark || '';
  const benchLabel = s.benchmark_symbol || '';
  // 登记表 uuid：T6 已落地，run 行带 strategy_uuid 键（get_run 登记表 JOIN COALESCE 补键）；
  // null = 未登记回落（旧 run 未关联登记表）。res 根顶层作二查位（外层挂键亦接得住）
  const strategyUuid = pick(r, ['strategy_uuid', 'strategyUuid'])
    || pick(res, ['strategy_uuid', 'strategyUuid']);
  return {
    source: 'batch', id, status,
    statusText: STATUS_TEXT[status] || status,
    hero: {
      runBadge: `RUN ${String(id).slice(-8).toUpperCase()}`,
      title: r.name || s.strategy_name || '未命名策略',
      chips: [
        `📅 ${r.start_date || '—'} — ${r.end_date || '—'}`,
        benchCode ? `基准 ${benchLabel ? `${benchLabel}（${benchCode}）` : benchCode}` : null,
        'RQALPHA 引擎',
        r.batch_tag ? `批次 ${r.batch_tag}` : null,
        r.run_seconds != null ? `耗时 ${Number(r.run_seconds).toFixed(0)}s` : null,
      ].filter(Boolean),
    },
    // links 统一（§2 报告侧收尾）：uuid 可得 → 统一编辑页；未登记（null）→ 维持现状
    // （语料详情/版本历史页）。T6 已落地键已带：已登记 run 自动切统一编辑页。
    links: strategyUuid
      ? [{ label: '策略编辑', to: `/strategies/${strategyUuid}/edit` }]
      : (r.strategy_id
        ? [{ label: '策略详情与版本历史', to: `/batch/strategies/${r.strategy_id}` }]
        : []),
    error: status === 'failed' ? (r.error_message || '运行失败') : null,
    notice: status === 'no_trade' ? '本次运行无成交（no_trade）——以下为引擎产出的原始数据' : null,
    kpis: buildKpis([
      ['总收益', fmtPct(r.total_return)],
      ['年化收益', fmtPct(r.annual_return)],
      ['Sharpe', fmtFixed(r.sharpe)],
      ['最大回撤', fmtPct(r.max_drawdown)],
      ['胜率', fmtPct(r.win_rate)],
      ['成交笔数', fmtFixed(r.trade_count, 0)],
    ]),
    equity: {
      dates: eq.dates || [], nav: eq.nav || [], benchmark_nav: eq.benchmark_nav || [],
    },
    trades: normalizeTradeRows(res.trades || []),
    positions: null,
    // batch 旧报告端点不透出 extracted.positions → 持仓能力按可见数据推导
    // （=false；持仓 tab 隐藏）。Brinson/风险透视仍可在归因/工作室 tab 内自降级。
    capabilities: deriveCapabilities(res, res.positions),
    strategyUuid, // 统一登记表 uuid（T6 键已带；null=未登记回落；代码 tab / 编辑页 link 消费）
    metrics: [
      ...[['总收益 total_return', r.total_return, 'pct'],
        ['年化收益 annual_return', r.annual_return, 'pct'],
        ['基准收益 benchmark_return', r.benchmark_return, 'pct'],
        ['超额收益 excess_return', r.excess_return, 'pct'],
        ['超额年化 excess_annual_return', r.excess_annual_return, 'pct'],
        ['最大回撤 max_drawdown', r.max_drawdown, 'pct'],
        ['胜率 win_rate', r.win_rate, 'pct'],
        ['换手率 turnover', r.turnover, 'pct']].map(([label, v]) => ({ label, value: fmtPct(v) })),
      ...[['夏普 sharpe', r.sharpe], ['Alpha', r.alpha], ['Beta', r.beta],
        ['波动率 volatility', r.volatility], ['期末总值 total_value', r.total_value],
        ['可用现金 cash', r.cash], ['成交笔数 trade_count', r.trade_count],
        ['运行秒数 run_seconds', r.run_seconds],
        ['年化收益(提取) annualized_returns', s.annualized_returns],
        ['基准年化 benchmark_annualized_returns', s.benchmark_annualized_returns],
        ['日均换手 avg_daily_turnover', s.avg_daily_turnover]].map(([label, v]) => ({
        label, value: fmtFixed(v, 4),
      })),
    ],
    metricsNote: '批量回测引擎产出（rqalpha + 免费数据源口径）',
  };
}

/* ---------- job（回测工作台单测） ---------- */
async function jobReport(id) {
  const [jobRes, resultRes] = await Promise.all([
    getJob(id).catch(() => null),
    getResult(id).catch(() => null),
  ]);
  // 双源全失败（任务与结果都取不到）不再静默渲染空报告/兜底值——
  // throw 进入调用方错误态（UnifiedReport.load 的 catch 展示错误文案）。
  // 单源失败仍按原语义降级：job 在 → 展示状态；result 在 → 视为已完成。
  if (!jobRes && !resultRes) throw new Error('报告加载失败，请稍后重试');
  const job = (jobRes && (jobRes.job || jobRes)) || {};
  const result = (resultRes && (resultRes.result || resultRes)) || {};
  const status = job.status || (resultRes ? 'FINISHED' : 'UNKNOWN');
  const summary = (result.summary && typeof result.summary === 'object')
    ? result.summary : {};
  const eq = (result.equity && typeof result.equity === 'object') ? result.equity : {};
  const dates = eq.dates || [];
  const nav = eq.nav || [];
  const bench = eq.benchmark_nav || [];
  const firstDate = dates.length ? dates[0] : '';
  const lastDate = dates.length ? dates[dates.length - 1] : '';
  const g = (keys) => {
    const v = pick(summary, keys);
    return v != null ? v : pick(result, keys);
  };
  const finished = String(status).toUpperCase() === 'FINISHED';
  // 登记表 uuid（T6 补键已落地，落点=result 顶层）：api_job_result 归一后追加
  // strategy_uuid（job_meta.strategy_id → workspace_file 反查）；
  // 状态端点（api_job_status）只回 {job_id,status,error,error_message} 无身份
  // 字段。null = 未登记回落，link/代码 tab 回落现状（有则统一、缺则回落）。
  const strategyUuid = pick(job, ['strategy_uuid', 'strategyUuid'])
    || pick(result, ['strategy_uuid', 'strategyUuid']);
  const sName = summary.strategy_name || '';
  const sStart = summary.start_date || firstDate;
  const sEnd = summary.end_date || lastDate;
  return {
    source: 'job', id, status,
    statusText: STATUS_TEXT[status] || status,
    hero: {
      runBadge: `JOB ${String(id).slice(-8).toUpperCase()}`,
      title: sName || job.strategy_id || job.name
        || `回测任务 ${String(id).slice(0, 8)}`,
      chips: [
        sStart ? `📅 ${sStart} — ${sEnd || '—'}` : null,
        summary.benchmark_symbol
          ? `基准 ${summary.benchmark_symbol}（${summary.benchmark || ''}）` : null,
        finished ? 'RQALPHA 引擎' : `状态 ${status}`,
      ].filter(Boolean),
    },
    // links 统一（§2 报告侧收尾）：uuid 可得 → 统一编辑页（优先）；未登记（null）→
    // 维持现状裸 stem 目标（编辑器 uuid 模式下裸 stem 会 404 显式错——job 状态
    // 端点本就不回 strategy_id，该分支线上不可达；已登记 job 走 uuid 支）
    links: strategyUuid
      ? [{ label: '策略编辑', to: `/strategies/${strategyUuid}/edit` }]
      : (job.strategy_id
        ? [{ label: '策略编辑', to: `/strategies/${job.strategy_id}/edit` }]
        : []),
    error: !finished && resultRes ? null
      : (String(status).toUpperCase() === 'FAILED'
        ? (job.error_message || job.error || result.error || '任务失败') : null),
    notice: !finished ? `任务${STATUS_TEXT[status] || status}——完成后刷新查看结果` : null,
    kpis: buildKpis([
      ['总收益', fmtPct(g(['total_return', 'total_returns']))],
      ['年化收益', fmtPct(g(['annual_return', 'annualized_return', 'annualized_returns']))],
      ['Sharpe', fmtFixed(g(['sharpe']))],
      ['最大回撤', fmtPct(g(['max_drawdown']))],
      ['胜率', fmtPct(g(['win_rate']))],
      ['成交笔数', fmtFixed(result.trades_total != null ? result.trades_total
        : g(['trade_count']))],
    ]),
    equity: { dates, nav, benchmark_nav: bench },
    trades: normalizeTradeRows(result.trades || []),
    positions: null,
    capabilities: deriveCapabilities(resultRes, result.positions),
    strategyId: job.strategy_id || null, // 旧工作台端点取码残留位（RunReport 已改走 strategyUuid）
    strategyUuid, // 统一登记表 uuid（T6 键已带；null=未登记回落；代码 tab / 编辑页 link 消费）
    metrics: Object.entries(summary)
      .filter(([, v]) => typeof v === 'number')
      .map(([k, v]) => ({ label: k, value: fmtFixed(v, 4) })),
    metricsNote: '工作台任务产出（rqalpha 引擎）',
  };
}

/* ---------- paper（模拟实盘账户） ---------- */
async function paperReport(id) {
  const [accRes, eqRes, trRes, posRes] = await Promise.all([
    getAccount(id).catch(() => null),
    getEquity(id).catch(() => null),
    getTrades(id, { limit: 200 }).catch(() => null),
    getPositions(id).catch(() => null),
  ]);
  // 账户与净值曲线是报告核心（标题/状态 + KPI 全部取自这两源）——两源
  // 同时失败不再静默兜底成 status:'success' 的空报告，throw 进入调用方
  // 错误态。trades/positions 为补充数据，部分失败仍按原语义降级展示。
  if (!accRes && !eqRes) throw new Error('报告加载失败，请稍后重试');
  const acc = (accRes && (accRes.account || accRes)) || {};
  const eqRows = (eqRes && eqRes.equity) || [];
  const posRows = (posRes && posRes.positions) || [];
  const latest = eqRows.length ? eqRows[eqRows.length - 1] : {};
  // paper 登记表 uuid 源：paper_accounts.strategy_uuid（三源中最早即有者；T6 后
  // batch/job 亦补键）。get_account SELECT * 透传；旧行 workspace_file 映射回填，
  // 未登记旧账户为 NULL（=未登记回落）。jq 账户的 strategy_uuid 指向语料登记行而非
  // 物化镜像行（镜像 stem 在 strategy_id 列）——编辑语义合法，镜像行红线不涉。
  const strategyUuid = pick(acc, ['strategy_uuid', 'strategyUuid']);
  return {
    source: 'paper', id, status: 'success',
    statusText: acc.status || '运行中',
    hero: {
      runBadge: `ACCOUNT ${String(id).slice(-8).toUpperCase()}`,
      title: acc.name || `模拟账户 ${String(id).slice(0, 8)}`,
      chips: [
        acc.status ? `状态 ${acc.status}` : null,
        acc.benchmark ? `基准 ${acc.benchmark}` : null,
        `📅 ${acc.start_date || (eqRows.length ? eqRows[0].trade_date : '—')} — ${latest.trade_date || '—'}`,
        `${eqRows.length} 个交易日`,
      ].filter(Boolean),
    },
    // links 统一（§2 报告侧收尾）：uuid 可得 → 追加「策略编辑」统一编辑页 link
    // （现状纯新增——paper adapter 此前无策略类 link）；不可得（未登记旧账户）
    // → 维持现状仅账户管理。账户管理 link 位置/文案不动。
    links: [
      { label: '账户管理（暂停/恢复/运行）', to: `/paper/${id}` },
      ...(strategyUuid
        ? [{ label: '策略编辑', to: `/strategies/${strategyUuid}/edit` }]
        : []),
    ],
    error: null,
    notice: null,
    kpis: buildKpis([
      ['总资产', fmtFixed(latest.total_value)],
      ['持仓市值', fmtFixed(latest.market_value)],
      ['可用现金', fmtFixed(latest.cash)],
      // paper_equity.return_pct 为「自期初累计」语义（engine.py 快照公式），
      // 标签原写「当日收益」与实存语义不符——连坐修正（计划 C 遗留）。
      ['累计收益', fmtPctPoints(latest.return_pct)],
      ['累计交易日', String(eqRows.length)],
      ['持仓数', String(posRows.length)],
    ]),
    equity: {
      dates: eqRows.map((r) => r.trade_date),
      nav: eqRows.map((r) => r.total_value),
      benchmark_nav: eqRows.map((r) => r.benchmark_close),
    },
    trades: normalizeTradeRows((trRes && trRes.trades) || []),
    positions: posRows.map((p) => {
      const quantity = num(pick(p, ['quantity', 'volume', 'last_quantity']));
      const close = num(pick(p, ['latest_close', 'close']));
      const mv = num(pick(p, ['market_value', 'value']));
      return {
        code: pick(p, ['order_book_id', 'code', 'security']) || '',
        name: pick(p, ['symbol', 'name', 'symbol_name']) || '',
        quantity,
        avg_cost: num(pick(p, ['avg_price', 'avg_cost', 'cost_price', 'average_cost'])),
        // paper positions 无市值列——latest_close × quantity 计算
        market_value: mv != null ? mv
          : (close != null && quantity != null ? close * quantity : null),
      };
    }),
    capabilities: deriveCapabilities(null, posRows),
    strategyUuid, // 统一登记表 uuid（null=未登记旧账户回落；代码 tab / 编辑页 link 消费）
    metrics: Object.entries(latest)
      .filter(([k, v]) => typeof v === 'number' && k !== 'account_id')
      .map(([k, v]) => ({ label: k, value: fmtFixed(v, 4) })),
    metricsNote: '模拟盘净值快照（paper_equity 最新行）',
  };
}

const ADAPTERS = { batch: batchReport, job: jobReport, paper: paperReport };

export async function fetchReport(source, id) {
  const fn = ADAPTERS[source];
  if (!fn) throw new Error(`未知报告源: ${source}`);
  return fn(id);
}

// 报告库列表（计划 D T4，GET /api/reports 根路径）：三源聚合统一分页。
// params: {source?: 'batch'|'job'|'paper', q?: string, limit?, offset?}
// → {ok, items: [{report_key, source, id, name, strategy_name, status,
//    metrics{...}, period[start,end], benchmark, created_at}], total,
//    limit, offset}；「打开完整报告」跳 /reports/:source/:id。
export function fetchReportLibrary(params) {
  return axiosInstance
    .get('/api/reports', { params })
    .then((res) => res.data);
}

// 统一报告分节端点（backtest/app/api/report_api.py，前缀 /api/reports）：
// section ∈ attribution | studio | validation | ohlcv（ohlcv 收可选
// ?symbol=，缺省后端取 trades 首标的；主 payload 端点尚未上线，Hero/KPI/
// 持仓仍走三 adapter 旧端点）。
// 契约：数据缺失各段 null+note、HTTP 恒 200；未知 source/记录不存在 404
// JSON {"ok": false, "error"}；组件侧降级优先。
export function fetchReportSection(source, id, section, params) {
  return axiosInstance
    .get(`/api/reports/${source}/${encodeURIComponent(id)}/${section}`,
      params ? { params } : undefined)
    .then((res) => res.data);
}

export const BACK_LINKS = {
  batch: { to: '/batch', label: '← 批量回测' },
  job: { to: '/backtest/history', label: '← 回测历史' },
  paper: { to: '/paper', label: '← 模拟实盘' },
};