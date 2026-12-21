import axiosInstance from '@/utils/axios';

const AGENT_PREFIX = '/api/agent';

export function listTasks(limit = 50) {
  return axiosInstance
    .get(`${AGENT_PREFIX}/tasks`, { params: { limit } })
    .then((res) => res.data);
}

export function getTask(taskId, after = 0) {
  return axiosInstance
    .get(`${AGENT_PREFIX}/tasks/${taskId}`, { params: { after } })
    .then((res) => res.data);
}

export function submitTask(prompt, opts = {}) {
  return axiosInstance
    .post(`${AGENT_PREFIX}/tasks`, { prompt, ...opts })
    .then((res) => res.data);
}

export function cancelTask(taskId) {
  return axiosInstance
    .post(`${AGENT_PREFIX}/tasks/${taskId}/cancel`)
    .then((res) => res.data);
}

export function getTaskStages(taskId) {
  return axiosInstance
    .get(`${AGENT_PREFIX}/tasks/${taskId}/stages`)
    .then((res) => res.data);
}

export function continueTask(taskId, prompt = '') {
  return axiosInstance
    .post(`${AGENT_PREFIX}/tasks/${taskId}/continue`, { prompt })
    .then((res) => res.data);
}