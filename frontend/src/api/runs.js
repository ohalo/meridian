import axiosInstance from '@/utils/axios';

// 运行（runs）契约——后端 /api/runs/*（app/api/runs_api.py）。
//
// 统一运行史中心（规格 2026-12-19-unified-strategy-subsystem.md §5.1）：
// GET /api/runs?strategy_id=&status=&limit=&offset=&anchor=<source:id>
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
//
// 单次运行（job_id 维度）：POST /api/runs 创建、GET /api/runs/<id>
// {/progress,/result,/log}、POST /api/runs/<id>/cancel、DELETE /api/runs/<id>、
// GET /api/runs/strategy/<id>（同策略历史）。

const RUNS_PREFIX = '/api/runs';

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

// 提交一次回测（异步拉起 rqalpha 子进程）。回执 {job_id}——指纹命中幂等窗
// 时返回既有 job_id（同参重跑不重复起进程）。admin 门槛（执行用户代码）。
export function runBacktest(params) {
  return axiosInstance
    .post(RUNS_PREFIX, params)
    .then((res) => res.data);
}

export function getJob(jobId) {
  return axiosInstance
    .get(`${RUNS_PREFIX}/${encodeURIComponent(jobId)}`)
    .then((res) => res.data);
}

export function listStrategyJobs(strategyId, params = {}) {
  return axiosInstance
    .get(`${RUNS_PREFIX}/strategy/${encodeURIComponent(strategyId)}`, { params })
    .then((res) => res.data);
}

export function getResult(jobId, params = {}) {
  return axiosInstance
    .get(`${RUNS_PREFIX}/${encodeURIComponent(jobId)}/result`, { params })
    .then((res) => res.data);
}

export function getLog(jobId) {
  return axiosInstance
    .get(`${RUNS_PREFIX}/${encodeURIComponent(jobId)}/log`)
    .then((res) => res.data);
}

// 取消在跑任务（统一 run 回执 cancellable 门控钮专用）：落取消旗标，
// QUEUED 起跑前即被判取消，RUNNING 中的 rqalpha 子进程收 SIGTERM。
export function cancelJob(jobId) {
  return axiosInstance
    .post(`${RUNS_PREFIX}/${encodeURIComponent(jobId)}/cancel`)
    .then((res) => res.data);
}

export function deleteJob(jobId) {
  return axiosInstance
    .delete(`${RUNS_PREFIX}/${encodeURIComponent(jobId)}`)
    .then((res) => res.data);
}
