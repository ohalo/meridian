import axiosInstance from '@/utils/axios';

const PAPER_PREFIX = '/api/paper';

export function listAccounts() {
  return axiosInstance
    .get(`${PAPER_PREFIX}/accounts`)
    .then((res) => res.data);
}

export function createAccount(payload) {
  return axiosInstance
    .post(`${PAPER_PREFIX}/accounts`, payload)
    .then((res) => res.data);
}

export function getAccount(id) {
  return axiosInstance
    .get(`${PAPER_PREFIX}/accounts/${encodeURIComponent(id)}`)
    .then((res) => res.data);
}

export function deleteAccount(id) {
  return axiosInstance
    .delete(`${PAPER_PREFIX}/accounts/${encodeURIComponent(id)}`)
    .then((res) => res.data);
}

export function pauseAccount(id) {
  return axiosInstance
    .post(`${PAPER_PREFIX}/accounts/${encodeURIComponent(id)}/pause`)
    .then((res) => res.data);
}

export function resumeAccount(id) {
  return axiosInstance
    .post(`${PAPER_PREFIX}/accounts/${encodeURIComponent(id)}/resume`)
    .then((res) => res.data);
}

export function runAccount(id, payload = {}) {
  return axiosInstance
    .post(`${PAPER_PREFIX}/accounts/${encodeURIComponent(id)}/run`, payload)
    .then((res) => res.data);
}

export function getPositions(id) {
  return axiosInstance
    .get(`${PAPER_PREFIX}/accounts/${encodeURIComponent(id)}/positions`)
    .then((res) => res.data);
}

export function getTrades(id, params = {}) {
  return axiosInstance
    .get(`${PAPER_PREFIX}/accounts/${encodeURIComponent(id)}/trades`, { params })
    .then((res) => res.data);
}

export function getEquity(id, params = {}) {
  return axiosInstance
    .get(`${PAPER_PREFIX}/accounts/${encodeURIComponent(id)}/equity`, { params })
    .then((res) => res.data);
}

export function getRuns(id, limit = 20) {
  return axiosInstance
    .get(`${PAPER_PREFIX}/accounts/${encodeURIComponent(id)}/runs`, { params: { limit } })
    .then((res) => res.data);
}

export function getIntraday(id, params = {}) {
  return axiosInstance
    .get(`${PAPER_PREFIX}/accounts/${encodeURIComponent(id)}/intraday`, { params })
    .then((res) => res.data);
}

export function stopRunner(id) {
  return axiosInstance
    .post(`${PAPER_PREFIX}/accounts/${encodeURIComponent(id)}/runner/stop`)
    .then((res) => res.data);
}
