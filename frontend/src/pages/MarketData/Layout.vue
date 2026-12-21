<template>
  <div class="market-data-page">
    <div class="page-container">
      <!-- 板块次级页签条走全站正典 .page-subnav（global.css）：页题不在壳页重复，
           子页自己的 .page-mast 已带 eyebrow「Market Data · 数据管理」+ 页题。 -->
      <div class="page-subnav">
        <!-- mast-tabs 谱系（与全站报头同谱）：mono 标签 + 2px 活跃下划 + aria-current="page" -->
        <nav class="mast-tabs" aria-label="数据板块页签">
          <router-link
            v-for="tab in tabs"
            :key="tab.id"
            :to="tab.path"
            class="mast-tab"
            :class="{ 'is-active': isCurrent(tab.path) }"
            :aria-current="isCurrent(tab.path) ? 'page' : undefined"
          >
            <svg class="mast-tab-icon" viewBox="0 0 24 24" fill="none" aria-hidden="true">
              <path
                :d="tab.iconPath"
                stroke="currentColor"
                stroke-linecap="round"
                stroke-linejoin="round"
                stroke-width="1.8"
              />
            </svg>
            <span class="mast-tab-label">{{ tab.label }}</span>
          </router-link>
        </nav>
      </div>

      <div class="page-body">
        <router-view />
      </div>
    </div>
  </div>
</template>

<script>
export default {
  name: 'MarketDataLayout',
  data() {
    return {
      tabs: [
        {
          id: 'overview',
          label: '数据全景',
          path: '/market-data/overview',
          iconPath: 'M9 19v-6a2 2 0 00-2-2H5a2 2 0 00-2 2v6a2 2 0 002 2h2a2 2 0 002-2zm0 0V9a2 2 0 012-2h2a2 2 0 012 2v10m-6 0a2 2 0 002 2h2a2 2 0 002-2m0 0V5a2 2 0 012-2h2a2 2 0 012 2v14a2 2 0 01-2 2h-2a2 2 0 01-2-2z'
        },
        {
          id: 'config',
          label: '下载配置',
          path: '/market-data/config',
          iconPath: 'M4 16v1a3 3 0 003 3h10a3 3 0 003-3v-1m-4-4l-4 4m0 0l-4-4m4 4V4'
        },
        {
          id: 'packages',
          label: 'Python包管理',
          path: '/market-data/packages',
          iconPath: 'M20 7l-8-4-8 4m16 0l-8 4m8-4v10l-8 4m0-10L4 7m8 4v10M4 7v10l8 4'
        },
        {
          id: 'vnpy',
          label: 'VNPY管理',
          path: '/market-data/vnpy',
          iconPath: 'M13 10V3L4 14h7v7l9-11h-7z'
        },
        {
          id: 'etfnav',
          label: 'ETF数据',
          path: '/market-data/etf-nav',
          iconPath: 'M5 20V10m5 10V4m5 16v-7m5 7V8'
        },
        {
          id: 'freequote',
          label: '免费行情',
          path: '/market-data/free-quote',
          iconPath: 'M21 21l-6-6m2-5a7 7 0 11-14 0 7 7 0 0114 0z'
        },
        {
          id: 'logs',
          label: '运行日志',
          path: '/market-data/logs',
          iconPath: 'M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z'
        }
      ]
    };
  },
  methods: {
    // 页签现态判定（纯 UI 新增）：路由路径精确匹配，供 aria-current="page" 与 2px 活跃下划线
    isCurrent(path) {
      return String(this.$route.path || '') === path;
    }
  }
};
</script>

<style scoped>
.market-data-page {
  display: flex;
  flex-direction: column;
  flex: 1;
  gap: 0;
  min-height: 0;
}


/* 页签条骨架归 global.css 的 .page-subnav（本页 scoped 不重复声明根级六项）。
   mast-tabs：mono 标签行，活跃项 accent + 700 + 2px 下划（::after 落至页签条 rule 下沿） */
.mast-tabs {
  display: flex;
  align-items: center;
  gap: var(--sp-3);
  flex-wrap: wrap;
}

.mast-tab {
  position: relative;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: var(--sp-2) 0;
  text-decoration: none;
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  font-size: var(--fs-body);
  color: var(--ink-2);
  white-space: nowrap;
  transition: color 0.15s ease;
}

.mast-tab:hover {
  color: var(--accent);
}

.mast-tab.is-active {
  color: var(--accent);
  font-weight: 700;
}

.mast-tab.is-active::after {
  content: '';
  position: absolute;
  left: 0;
  right: 0;
  bottom: calc(-1 * var(--sp-2));
  height: var(--rule-w);
  background: var(--accent);
}

.mast-tab-icon {
  width: 14px;
  height: 14px;
  flex-shrink: 0;
}

.page-body {
  display: flex;
  flex-direction: column;
  flex: 1;
  min-height: 0;
  overflow: auto;
}
/* 与 App.vue .app-main 同型缺陷的第二层（宽屏才暴露）：.page-body 是纵向 flex，
   cross 轴上的子页根写 `max-width: var(--page-max); margin: 0 auto`——auto 外边距
   令其放弃 stretch、退化成 max-content 宽，2560 视口下运行日志页内层仅 734px。
   同样显式撑满，封顶权仍归子页根自己的 --page-max。 */
.page-body > * {
  width: 100%;
  min-width: 0;
}
</style>
