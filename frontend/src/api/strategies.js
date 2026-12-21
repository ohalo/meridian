import axiosInstance from '@/utils/axios';

// 统一策略登记表 API（/api/strategies，模式对齐 api/batch.js）
const STRATEGIES_PREFIX = '/api/strategies';

export function listStrategies(params = {}) {
  return axiosInstance
    .get(STRATEGIES_PREFIX, { params })
    .then((res) => res.data);
}

export function createStrategy(payload = {}) {
  return axiosInstance
    .post(STRATEGIES_PREFIX, payload)
    .then((res) => res.data);
}

export function importStrategy(payload = {}) {
  return axiosInstance
    .post(`${STRATEGIES_PREFIX}/import`, payload)
    .then((res) => res.data);
}

export function scanStrategies(payload = {}) {
  return axiosInstance
    .post(`${STRATEGIES_PREFIX}/scan`, payload)
    .then((res) => res.data);
}

export function getStrategy(id) {
  return axiosInstance
    .get(`${STRATEGIES_PREFIX}/${encodeURIComponent(id)}`)
    .then((res) => res.data);
}

export function deleteStrategy(id) {
  return axiosInstance
    .delete(`${STRATEGIES_PREFIX}/${encodeURIComponent(id)}`)
    .then((res) => res.data);
}

// ---- 统一策略工作台四端点（docs/superpowers/plans/2026-12-19-unified-strategy-subsystem.md §1；
// 后端 app/strategies_engines.py REGISTRY 分发，旧端点全保留不动）。
// 错误契约：404=未登记/源码不可用、403=非 admin、409=批量队列繁忙（jq 语料链透传）——
// status/payload 整形到 error 对象上（error.status / error.payload），调用方据此区分语义。----
function withUnifiedErrorMeta(promise) {
  return promise.catch((error) => {
    if (error && error.response) {
      error.status = error.response.status;
      error.payload = error.response.data;
    }
    throw error;
  });
}

// GET /api/strategies/<uuid>：登记表行（含 code/engine）+ adapter 块
// {engine, param_schema, capabilities}——编辑器一次拉全驱动 UI（spec §1）
export function getUnified(id) {
  return withUnifiedErrorMeta(getStrategy(id));
}

// POST /api/strategies/<uuid>/code：adapter.save_code → {version?, ok, engine_recheck?}
// （workspace 链引擎重判回写登记表并回显；jq 链写新版本 author='user'）
export function saveUnifiedCode(id, code) {
  return withUnifiedErrorMeta(axiosInstance
    .post(`${STRATEGIES_PREFIX}/${encodeURIComponent(id)}/code`, { code })
    .then((res) => res.data));
}

// POST /api/strategies/<uuid>/compile：adapter.compile_check（响应整形复用页面 normalizeCompilePayload）
export function compileUnified(id, code) {
  return withUnifiedErrorMeta(axiosInstance
    .post(`${STRATEGIES_PREFIX}/${encodeURIComponent(id)}/compile`, { code })
    .then((res) => res.data));
}

// POST /api/strategies/<uuid>/run：adapter.submit_run → 统一回执
// {mode, job_id, report_path, progress_path, cancellable}；批量在跑时 409 原样透传。
// mode==='batch' 且 2s 限时等待超时 → job_id/report_path 降级 null（批量已真实启动，
// 非错误；调用方据 mode 区分语义——见 StrategyEditor.startUnifiedRun）。
export function runUnified(id, params = {}) {
  return withUnifiedErrorMeta(axiosInstance
    .post(`${STRATEGIES_PREFIX}/${encodeURIComponent(id)}/run`, params)
    .then((res) => res.data));
}

// POST /api/strategies/<uuid>/rename：登记表 name 列改名（uuid 恒定不变，≠ stem
// id===name 语义）。载荷 {name}；错误整形复用 withUnifiedErrorMeta（403=非 admin、
// 404=未登记）。语料链 capabilities.can_rename=false → 编辑器隐藏改名钮，不达此路。
export function renameUnified(id, name) {
  return withUnifiedErrorMeta(axiosInstance
    .post(`${STRATEGIES_PREFIX}/${encodeURIComponent(id)}/rename`, { name })
    .then((res) => res.data));
}

// 子集批量回测（统一策略登记表 uuid 子集；与 only_failed 互斥）
export function startBatch(payload = {}) {
  return axiosInstance
    .post('/api/batch/start', payload)
    .then((res) => res.data);
}