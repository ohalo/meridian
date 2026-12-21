/**
 * 子午 Meridian 前端本地部署服务器（无 Docker）
 *
 * 复刻 Docker 部署中 nginx.conf 的行为：
 *   - 静态托管 frontend/dist（Vue 生产构建产物）
 *   - /api     -> 后端 Flask (127.0.0.1:54321)
 *   - /jupyter -> JupyterLab (127.0.0.1:8888)，保留 /jupyter 前缀，支持 WebSocket
 *   - SPA 路由回退到 index.html
 *
 * 用法：node serve-dist.js
 * 环境变量：PORT（默认 8088）、HOST（默认 127.0.0.1，仅本机访问；
 *           局域网开放需显式 HOST=0.0.0.0——平台默认无登录鉴权，
 *           0.0.0.0 = 本网段任意设备全权操作）、
 *           API_TARGET（默认 http://127.0.0.1:54321）、
 *           JUPYTER_TARGET（默认 http://127.0.0.1:8888）
 */
const path = require('path');
const express = require('express');
const { createProxyMiddleware } = require('http-proxy-middleware');

const PORT = parseInt(process.env.PORT || '8088', 10);
// 默认只绑定回环地址（无鉴权平台的唯一安全边界）；HOST 环境变量可覆盖
const HOST = process.env.HOST || '127.0.0.1';
const DIST_DIR = path.join(__dirname, 'dist');
// 注意：express app.use('/api', ...) 会剥掉挂载前缀，因此把前缀放进代理目标的
// path 里（node-http-proxy 的 prependPath 默认会把 target.path 拼回转发路径），
// 等价于 nginx proxy_pass 不带 URI 时保留完整原始路径的行为。
const API_TARGET = process.env.API_TARGET || 'http://127.0.0.1:54321/api';
const JUPYTER_TARGET = process.env.JUPYTER_TARGET || 'http://127.0.0.1:8888/jupyter';

const app = express();
app.disable('x-powered-by');

// /api -> 后端（对应 nginx: location /api/ { proxy_pass http://backend:54321; }）
app.use(
  '/api',
  createProxyMiddleware({
    target: API_TARGET,
    changeOrigin: true,
    secure: false,
  })
);

// /jupyter -> JupyterLab（对应 nginx: location /jupyter/ { proxy_pass http://jupyter:8888; }）
// 不做 pathRewrite，保留 /jupyter 前缀（Jupyter base_url=/jupyter）；ws:true 支持内核终端 WebSocket
app.use(
  '/jupyter',
  createProxyMiddleware({
    target: JUPYTER_TARGET,
    changeOrigin: false,
    secure: false,
    ws: true,
  })
);

// 静态资源
app.use(express.static(DIST_DIR, { index: 'index.html' }));

// SPA 回退：未匹配静态文件的 GET/HEAD 请求返回 index.html
app.use((req, res, next) => {
  if (req.method !== 'GET' && req.method !== 'HEAD') return next();
  res.sendFile(path.join(DIST_DIR, 'index.html'));
});

const server = app.listen(PORT, HOST, () => {
  const shown = HOST === '0.0.0.0' ? 'localhost' : HOST;
  console.log(`子午 Meridian 前端已启动: http://${shown}:${PORT}`);
  console.log(`  /api     -> ${API_TARGET}`);
  console.log(`  /jupyter -> ${JUPYTER_TARGET}`);
});

server.on('error', (err) => {
  console.error('前端服务启动失败:', err.message);
  process.exit(1);
});