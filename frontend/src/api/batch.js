import axiosInstance from '@/utils/axios';

const BATCH_PREFIX = '/api/batch';

export function scanCorpus(payload = {}) {
  return axiosInstance
    .post(`${BATCH_PREFIX}/scan`, payload)
    .then((res) => res.data);
}

export function listStrategies(params = {}) {
  return axiosInstance
    .get(`${BATCH_PREFIX}/strategies`, { params })
    .then((res) => res.data);
}

export function getSummary() {
  return axiosInstance
    .get(`${BATCH_PREFIX}/summary`)
    .then((res) => res.data);
}

export function listRuns(params = {}) {
  return axiosInstance
    .get(`${BATCH_PREFIX}/runs`, { params })
    .then((res) => res.data);
}

export function getRun(runId) {
  return axiosInstance
    .get(`${BATCH_PREFIX}/runs/${encodeURIComponent(runId)}`)
    .then((res) => res.data);
}

export function getRunReport(runId) {
  return axiosInstance
    .get(`${BATCH_PREFIX}/runs/${encodeURIComponent(runId)}/report`)
    .then((res) => res.data);
}

export function rerunRun(runId) {
  return axiosInstance
    .post(`${BATCH_PREFIX}/runs/${encodeURIComponent(runId)}/rerun`)
    .then((res) => res.data);
}

export function runStrategy(strategyId) {
  return axiosInstance
    .post(`${BATCH_PREFIX}/strategies/${encodeURIComponent(strategyId)}/run`)
    .then((res) => res.data);
}

export function getStrategyDetail(strategyId) {
  return axiosInstance
    .get(`${BATCH_PREFIX}/strategies/${encodeURIComponent(strategyId)}`)
    .then((res) => res.data);
}

export function getStrategySource(strategyId) {
  return axiosInstance
    .get(`${BATCH_PREFIX}/strategies/${encodeURIComponent(strategyId)}/source`)
    .then((res) => res.data);
}

export function getRunLog(runId, maxBytes) {
  return axiosInstance
    .get(`${BATCH_PREFIX}/runs/${encodeURIComponent(runId)}/log`,
      { params: maxBytes ? { max_bytes: maxBytes } : {} })
    .then((res) => res.data);
}

export function startBatch(payload = {}) {
  return axiosInstance
    .post(`${BATCH_PREFIX}/start`, payload)
    .then((res) => res.data);
}

export function stopBatch() {
  return axiosInstance
    .post(`${BATCH_PREFIX}/stop`)
    .then((res) => res.data);
}

export function getProgress() {
  return axiosInstance
    .get(`${BATCH_PREFIX}/progress`)
    .then((res) => res.data);
}
