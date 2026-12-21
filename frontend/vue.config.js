const config = require('./config');

module.exports = {
  devServer: {
    // 只绑回环：vue-cli-service serve 隐式默认 0.0.0.0，会把 dev server
    // 及其 /api 代理暴露到局域网（平台默认无鉴权，见 README「安全边界」）。
    host: '127.0.0.1',
    proxy: {
      '/api': {
        target: config.API_SERVER,
        changeOrigin: true,
        secure: false
      }
    }
  }
}
