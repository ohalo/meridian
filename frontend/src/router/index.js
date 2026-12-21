import { createRouter, createWebHashHistory } from 'vue-router';
import { createInitGuard } from '@/lib/initStatus';

// 概览头版（Meridian 信息架构首页；未初始化时由全局守卫拦截）
const OverviewHome = () => import(
  /* webpackChunkName: "route-overview" */
  '@/pages/OverviewHome.vue'
);
// 系统初始化引导页（原登录页；免登录改造后仅承担首次启动
// RQAlpha 行情 bundle 下载进度展示，就绪后跳转概览头版）
const SystemInit = () => import(
  /* webpackChunkName: "route-init" */
  '@/components/ExperimentalFeatures.vue'
);
const BacktestStrategyEditor = () => import(
  /* webpackChunkName: "route-backtest-legacy" */
  '@/components/BacktestStrategyEditor.vue'
);
const BacktestHistory = () => import(
  /* webpackChunkName: "route-backtest-legacy" */
  '@/components/BacktestHistory.vue'
);
const StrategiesIndex = () => import(
  /* webpackChunkName: "route-strategies" */
  '@/pages/StrategiesIndex.vue'
);
const StrategyEditor = () => import(
  /* webpackChunkName: "route-strategies" */
  '@/pages/StrategyEditor.vue'
);
const ReportLibrary = () => import(
  /* webpackChunkName: "route-reports" */
  '@/pages/ReportLibrary.vue'
);
const UnifiedReport = () => import(
  /* webpackChunkName: "route-reports" */
  '@/pages/UnifiedReport.vue'
);
const ResearchNotebook = () => import(
  /* webpackChunkName: "route-research" */
  '@/pages/ResearchNotebook.vue'
);
const MarketDataLayout = () => import(
  /* webpackChunkName: "route-market-data" */
  '@/pages/MarketData/Layout.vue'
);
const MarketDataOverview = () => import(
  /* webpackChunkName: "route-market-data" */
  '@/pages/MarketData/Overview.vue'
);
const MarketDataConfig = () => import(
  /* webpackChunkName: "route-market-data" */
  '@/pages/MarketData/Config.vue'
);
const MarketDataPackages = () => import(
  /* webpackChunkName: "route-market-data" */
  '@/pages/MarketData/Packages.vue'
);
const MarketDataLogs = () => import(
  /* webpackChunkName: "route-market-data" */
  '@/pages/MarketData/Logs.vue'
);
const MarketDataVnpy = () => import(
  /* webpackChunkName: "route-market-data" */
  '@/pages/MarketData/Vnpy.vue'
);
const MarketDataEtfNav = () => import(
  /* webpackChunkName: "route-market-data" */
  '@/pages/MarketData/EtfNav.vue'
);
const MarketDataFreeQuote = () => import(
  /* webpackChunkName: "route-market-data" */
  '@/pages/MarketData/FreeQuote.vue'
);
const PaperTrading = () => import(
  /* webpackChunkName: "route-paper" */
  '@/pages/PaperTrading.vue'
);
const PaperAccountDetail = () => import(
  /* webpackChunkName: "route-paper" */
  '@/pages/PaperAccountDetail.vue'
);
const StrategyBatch = () => import(
  /* webpackChunkName: "route-batch" */
  '@/pages/StrategyBatch.vue'
);
const StrategyBatchDetail = () => import(
  /* webpackChunkName: "route-batch" */
  '@/pages/StrategyBatchDetail.vue'
);

const VibeResearch = () => import(
  /* webpackChunkName: "route-vibe" */ '@/pages/VibeResearch.vue'
);
const AgentTasks = () => import(
  /* webpackChunkName: "route-agent" */ '@/pages/AgentTasks.vue'
);

const routes = [
    // 免登录：'/' 挂概览头版（未初始化时守卫拦截跳 /setup/init）
    { path: '/', name: 'overview-home', component: OverviewHome },
    // 系统初始化向导（bundle 就绪后跳概览头版）
    { path: '/setup/init', name: 'system-init', component: SystemInit },
    // 新信息架构（聚宽风格）
    { path: '/strategies', component: StrategiesIndex, name: 'strategies' },
    { path: '/strategies/:id/edit', component: StrategyEditor, name: 'strategy-edit' },
    // 报告库列表（三源聚合，计划 D T4）——置于 /reports/:source/:id 之前
    { path: '/reports', component: ReportLibrary, name: 'report-library' },
    // 统一报告页（batch/job/paper 三源适配器，RunReport 共享组件）
    { path: '/reports/:source/:id', component: UnifiedReport, name: 'unified-report' },
    // 旧详情路由 → 统一报告页（name 保留兼容 $router.push）
    {
      path: '/backtests/:runId',
      name: 'backtest-result',
      redirect: (to) => `/reports/job/${to.params.runId}`,
    },
    { path: '/research', component: ResearchNotebook, name: 'research-workbench' },
    { path: '/research/:id/notebook', redirect: '/research', name: 'research-notebook-legacy' },
    // 模拟实盘（Paper Trading）
    { path: '/paper', component: PaperTrading, name: 'paper' },
    { path: '/paper/:id', component: PaperAccountDetail, name: 'paper-account-detail' },
    // 批量回测（聚宽语料库）
    { path: '/batch', component: StrategyBatch, name: 'strategy-batch' },
    { path: '/batch/strategies/:id', component: StrategyBatchDetail, name: 'batch-strategy-detail' },
    {
      path: '/batch/runs/:runId',
      redirect: (to) => `/reports/batch/${to.params.runId}`,
    },
    // AI 研究（vibe-trading 入口，集成通道 A）
    { path: '/vibe', component: VibeResearch, name: 'vibe' },
    // AI 工程（嵌入式 Claude Code agent 任务台）
    { path: '/agent', component: AgentTasks, name: 'agent-tasks' },
    {
      path: '/market-data',
      component: MarketDataLayout,
      name: 'market-data',
      children: [
        { path: '', redirect: { name: 'market-data-overview' } },
        { path: 'overview', component: MarketDataOverview, name: 'market-data-overview' },
        { path: 'config', component: MarketDataConfig, name: 'market-data-config' },
        { path: 'packages', component: MarketDataPackages, name: 'market-data-packages' },
        { path: 'vnpy', component: MarketDataVnpy, name: 'market-data-vnpy' },
        { path: 'etf-nav', component: MarketDataEtfNav, name: 'market-data-etf-nav' },
        { path: 'free-quote', component: MarketDataFreeQuote, name: 'market-data-free-quote' },
        { path: 'logs', component: MarketDataLogs, name: 'market-data-logs' }
      ]
    },

    // 旧页面保留（避免破坏已有能力 / 兼容历史入口）
    { path: '/backtest/workbench', redirect: '/strategies', name: 'backtest-workbench' },
    { path: '/backtest/strategy-editor', component: BacktestStrategyEditor, name: 'backtest-strategy-editor' },
    { path: '/backtest/history', component: BacktestHistory, name: 'backtest-history' },
    { path: '/backtest/other', redirect: '/research', name: 'backtest-other' },
    { path: '/:pathMatch(.*)*', redirect: '/' }
];

const router = createRouter({
    history: createWebHashHistory(),
    routes
});

// 未初始化只拦 /（概览）；其余路由放行，避免后端故障时全站锁死。
// getCurrentLocation 供守卫自证陈旧（history.location 在 hash 模式下已归一为 '/xxx'，
// 且地址栏变化即更新——router 尚未监听时也更新）
router.beforeEach(createInitGuard({ getCurrentLocation: () => router.options.history.location }));

export default router;
