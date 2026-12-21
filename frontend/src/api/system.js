/* 系统级端点（计划 2 台账 5：自 lib/initStatus.js 原样归位，行为零改动）。
 * bundle-status 是唯一就绪源：后端无独立「init 完成」持久标志，
 * 就绪 = status === 'ready'。 */
import axiosInstance from '@/utils/axios';
import { API_BASE_URL } from '@/config/api';

export async function fetchBundleStatus() {
  const res = await axiosInstance.get(`${API_BASE_URL}/api/system/bundle-status`, { timeout: 5000 });
  return res.data;
}

export function isBundleReady(payload) {
  return Boolean(payload) && payload.status === 'ready';
}
