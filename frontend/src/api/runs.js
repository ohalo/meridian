import axiosInstance from '@/utils/axios';

// 统一运行史中心契约（规格 2026-12-19-unified-strategy-subsystem.md §5.1）。
// GET /api/backtest/runs?strategy_id=&status=&limit=&offset=&anchor=<source:id>
// 行契约：{source:'job'|'batch', id, job_id, strategy_id, strategy_uuid, name, engine,
//   status(queued|running|success|failed|cancelled|no_trade), created_at(epoch 秒),
//   run_seconds, metrics, report_path}
// strategy_id 三形：登记表 uuid / 工作台 stem / 语料 batch_strategy id
// （后端 resolve_strategy_identity 三形解析归一，含改名别名；解析不到 →
// 200 + runs:[] + meta.strategy:null，不 404）。
// anchor 模式：响应额外携带 {anchor_found, prev, next}——同策略时间线邻居
// （报告页 ‹› 切换数据面）。anchor_found 区分真边界与不在时间线：命中（含
// 头/尾真边界）→ true；未命中（如索引已清理的旧 run）→ false 且 prev/next
// 皆 null（不 404）；非 anchor 请求无此键（零噪音）。
// 去重纪律（后端保证）：job_id ∈ batch_runs 的 runs_index 条目已弃文件侧取 DB 侧。

const RUNS_PREFIX = '/api/backtest/runs';

export function listRuns(params = {}) {
  return axiosInstance
    .get(RUNS_PREFIX, { params })
    .then((res) => res.data);
}

// anchor=`<source>:<id>`（如 batch:r1；source 仅收 job|batch，其余 400）。
// scope=同策略，须传 strategy_id（报告页传 report.strategyUuid）——不传=全库
// 时间线邻居（跨策略噪声，报告页勿用）。返回响应体：anchor 模式额外携带
// {anchor_found, prev, next}——同策略时间线邻居行（行契约同 listRuns，或
// null=时间线边界）；报告页 ‹› 切换消费（UnifiedReport），prev/next 行的
// report_path 直跳；anchor_found=false → 不在当前时间线（可能已归档）。
// near=1：报告页只需要锚点前后各一条，后端可据此裁剪 runs 窗口，
// 避免大策略历史把完整时间线拉到报告页。
export function getRunNeighbors(anchor, params = {}) {
  return axiosInstance
    .get(RUNS_PREFIX, { params: { ...params, anchor, near: 1 } })
    .then((res) => res.data);
}
