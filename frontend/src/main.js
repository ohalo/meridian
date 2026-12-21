import { createApp } from 'vue';
import App from './App.vue';
import router from './router';
import './theme/tokens.css';
import './theme/global.css';
// 打印样式（W4-B）：只在 @media print 内生效，屏显零影响；须晚于 tokens/global 以便令牌重赋值后来居上
import './theme/print.css';
import { ensureTheme } from './theme/useTheme';

ensureTheme();

const app = createApp(App);
app.use(router);
app.mount('#app');
