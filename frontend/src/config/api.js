// 支持运行时配置（public/config.js）与构建时环境变量
const runtimeBase =
  typeof window !== 'undefined' &&
  window.__APP_CONFIG__ &&
  window.__APP_CONFIG__.API_BASE_URL
    ? window.__APP_CONFIG__.API_BASE_URL
    : '';
const envBase = process.env.VUE_APP_API_BASE || '';
// 默认空字符串表示同域（通过反向代理转发 /api）
export const API_BASE_URL = runtimeBase || envBase || '';

// 集中式 API 端点表已随 T6 死码清剿整表删除（21 键零消费者，最后一名
// 消费者组件亦已删——其后端端点根本不存在）。请求现统一走 axiosInstance
// + 相对路径，不再集中拼绝对 URL。
