import axiosInstance from '@/utils/axios';

// 策略代码文件契约——后端 /api/strategy-files/*（app/api/strategy_files_api.py）。
// 磁盘上的 rqalpha 策略 .py 文件本身（列表/读/写/删/改名/编译检查）；
// 统一工作台登记策略（按引擎分发）走 @/api/strategies，两者勿混用。
// rename-map：改名后的旧 stem 别名表，历史/报告按旧名解析用。

const STRATEGY_FILES_PREFIX = '/api/strategy-files';

export function listStrategies(params = {}) {
  return axiosInstance
    .get(STRATEGY_FILES_PREFIX, { params })
    .then((res) => res.data);
}

export function saveStrategy(id, code) {
  return axiosInstance
    .post(`${STRATEGY_FILES_PREFIX}/${encodeURIComponent(id)}`, { code })
    .then((res) => res.data);
}

export function getStrategy(id) {
  return axiosInstance
    .get(`${STRATEGY_FILES_PREFIX}/${encodeURIComponent(id)}`)
    .then((res) => res.data);
}

export function deleteStrategy(id) {
  return axiosInstance
    .delete(`${STRATEGY_FILES_PREFIX}/${encodeURIComponent(id)}`)
    .then((res) => res.data);
}

export function renameStrategy(fromId, toId, payload = {}) {
  return axiosInstance
    .post(`${STRATEGY_FILES_PREFIX}/${encodeURIComponent(fromId)}/rename`, {
      to_id: toId,
      ...payload
    })
    .then((res) => res.data);
}

export function compileStrategy(id, payload = {}) {
  return axiosInstance
    .post(`${STRATEGY_FILES_PREFIX}/${encodeURIComponent(id)}/compile`, payload)
    .then((res) => res.data);
}

export function fetchStrategyRenameMap() {
  return axiosInstance
    .get(`${STRATEGY_FILES_PREFIX}/rename-map`)
    .then((res) => res.data);
}
