import axiosInstance from '@/utils/axios';

const VIBE_PREFIX = '/api/vibe';

export function vibeHealth() {
  return axiosInstance
    .get(`${VIBE_PREFIX}/health`)
    .then((res) => res.data);
}

export function analyzeFailure(runId) {
  return axiosInstance
    .post(`${VIBE_PREFIX}/analyze-failure`, { run_id: runId })
    .then((res) => res.data);
}

export function vibeThread(sessionId) {
  return axiosInstance
    .get(`${VIBE_PREFIX}/sessions/${sessionId}/thread`)
    .then((res) => res.data);
}

export function listAnalyses() {
  return axiosInstance
    .get(`${VIBE_PREFIX}/analyses`)
    .then((res) => res.data);
}