import DOMPurify from 'dompurify';

// v-html 统一出口：外部/LLM 生成的 HTML（marked 产物、agent 输出等）
// 一律先过这里再插入 DOM。DOMPurify 默认配置：放行常规富文本标签与
// 安全属性（marked 产物所需标签均在默认白名单内），剥离 <script>、
// on* 事件属性、javascript: 等危险内容。
export function sanitizeHtml(html) {
  if (html === null || html === undefined) return '';
  return DOMPurify.sanitize(String(html));
}

// 转义为纯文本 HTML（markdown 解析失败等兜底场景用：不裸插 v-html）
export function escapeHtml(text) {
  return String(text == null ? '' : text)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}