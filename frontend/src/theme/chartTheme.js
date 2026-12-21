// 图表令牌工厂：从 tokens.css 读取当前主题色，供 ECharts/Chart.js/canvas 共用。
// jsdom/SSR 读不到自定义属性时逐键回退 FALLBACK（值与 tokens.css day 支同，仅兜底非双主题源）。
import { useTheme } from './useTheme';

const FALLBACK = {
  surface: '#FBFBF9', surface2: '#F3F3F0', ink: '#111111', ink2: '#555550',
  ink3: '#6E6E68', hairline: '#E3E3E0', rule: '#111111',
  accent: '#1D4F91', gold: '#8A6524', up: '#B93A2B', down: '#1E7B4C',
  s1: '#1D4F91', s2: '#9A742E', s3: '#1F6F6B', s4: '#55606E',
};
const NAMES = {
  surface: '--surface', surface2: '--surface-2', ink: '--ink', ink2: '--ink-2',
  ink3: '--ink-3', hairline: '--hairline', rule: '--rule',
  accent: '--accent', gold: '--gold', up: '--up', down: '--down',
  s1: '--series-1', s2: '--series-2', s3: '--series-3', s4: '--series-4',
};

export function readChartTokens(read) {
  const src = read || ((name) =>
    getComputedStyle(document.documentElement).getPropertyValue(name).trim());
  const out = {};
  Object.keys(NAMES).forEach((key) => { out[key] = src(NAMES[key]) || FALLBACK[key]; });
  return out;
}

function hexToRgb(hex) {
  const h = hex.replace('#', '');
  const full = h.length === 3 ? h.split('').map((c) => c + c).join('') : h;
  return [parseInt(full.slice(0, 2), 16), parseInt(full.slice(2, 4), 16), parseInt(full.slice(4, 6), 16)];
}

export function areaFill(hex, alpha) {
  const [r, g, b] = hexToRgb(hex);
  return `rgba(${r}, ${g}, ${b}, ${alpha})`;
}

// 多序列折线四线型语法（spec §4.3 + 3C v2）：s1 实粗 / s2 虚 / s3 点 / s4 细——
// 系列彩色化避红绿（红绿专职涨跌，spec §12.4）
export function seriesLine(t, index) {
  const styles = [
    { color: t.s1, type: 'solid', width: 2 },
    { color: t.s2, type: 'dashed', width: 1.5 },
    { color: t.s3, type: 'dotted', width: 1.5 },
    { color: t.s4, type: 'solid', width: 1 },
  ];
  return styles[index % styles.length];
}

// K 线 v2（spec §12.2 红涨绿跌 + 空心涨实心跌）：涨空心（surface 底·涨红描边）/ 跌实心（跌绿体）。
// 印刷传统（涨空心黑框/跌实心黑体）废止——裁决 #13。
export function candleStyle(t) {
  return { color: t.surface, borderColor: t.up, color0: t.down, borderColor0: t.down };
}

// v2 系列色循环（spec §12.4：蓝/铜金/深青/板岩/墨灰，避红绿防与涨跌混淆）。
// 勘误批一 I-1：五色循环——饼图切片现实 ≤5（Overview 资产五类过滤后 ≤5、Vnpy 五交易所
// GROUP BY），四色环 n=5 时末位回绕与首色同色并坨；第 5 色 = 既有 ink-3 令牌
//（day 4.95 / night 5.86 对 surface ≥3 ✓）。n≥6 才回绕，引导线兜底记档。
export function seriesCycle(t, index) {
  return [t.s1, t.s2, t.s3, t.s4, t.ink3][index % 5];
}

export function axisTokens(t) {
  return {
    axisLine: { lineStyle: { color: t.hairline } },
    axisTick: { lineStyle: { color: t.hairline } },
    axisLabel: { color: t.ink2 }, // 勘误批九：ink3→ink2——轴刻度是功能性数据标签非页面元信息，且与 Chart.js defaults.color=ink2 跨库统一
    splitLine: { lineStyle: { color: t.hairline } },
  };
}

export function tooltipTokens(t) {
  // 勘误批九：统一反白台语法（ink 底 surface 字）≡ Chart.js defaults tooltip ≡ canvas console——tooltip 是瞬时浮层非台面板
  return {
    backgroundColor: t.ink, borderColor: t.ink, borderWidth: 1,
    textStyle: { color: t.surface },
  };
}

export function legendTokens(t) {
  return { textStyle: { color: t.ink2 }, inactiveColor: t.hairline };
}

// M-5：dataZoom-slider 令牌化——库默认浅蓝灰族（#d2dbee/#8fb0f7/#fff/#ACB8D1/#6E7079）
// 夜主题下浮于暗 surface（textStyle 夜对比仅 3.91）。同源语法：家具线→hairline（同
// axisTokens）、选中窗/高亮→accent、功能标签→ink2（勘误批九轴刻度先例）、手柄面→
// surface（空心语法同 candleStyle 涨空心）。filler/brush 走 areaFill 半透明——须透出
// 下方 selectedDataBackground 阴影，勿用实色 accent-soft（裁决：零增键）。
// 库残项记档：moveHandleIcon grip fill 在 SliderZoomView 硬编码 '#fff'，option 不可
// 覆盖——白压 ink3 拖拽条双主题对比均足，接受。
export function dataZoomTokens(t) {
  return {
    borderColor: t.hairline,
    backgroundColor: 'transparent',
    fillerColor: areaFill(t.accent, 0.15),
    dataBackground: {
      lineStyle: { color: t.hairline, width: 0.5 },
      areaStyle: { color: t.hairline, opacity: 0.2 },
    },
    selectedDataBackground: {
      lineStyle: { color: t.accent, width: 0.5 },
      areaStyle: { color: t.accent, opacity: 0.2 },
    },
    handleStyle: { color: t.surface, borderColor: t.ink3 },
    moveHandleStyle: { color: t.ink3, opacity: 0.85 },
    textStyle: { color: t.ink2 },
    brushStyle: { color: areaFill(t.accent, 0.15) },
    emphasis: {
      handleStyle: { borderColor: t.accent },
      moveHandleStyle: { color: t.accent },
    },
  };
}

export function applyChartJsDefaults(t, Chart) {
  Chart.defaults.color = t.ink2;
  Chart.defaults.borderColor = t.hairline;
  if (Chart.defaults.plugins) {
    if (Chart.defaults.plugins.legend && Chart.defaults.plugins.legend.labels) {
      Chart.defaults.plugins.legend.labels.color = t.ink2;
    }
    if (Chart.defaults.plugins.tooltip) {
      Chart.defaults.plugins.tooltip.backgroundColor = t.ink;
      Chart.defaults.plugins.tooltip.titleColor = t.surface;
      Chart.defaults.plugins.tooltip.bodyColor = t.surface;
      Chart.defaults.plugins.tooltip.borderColor = t.ink;
    }
  }
}

// 主题翻面订阅：在组件 created 里调，theme 变化即回调（重绘）。随组件销毁。
export function onThemeFlip(vm, handler) {
  const { theme } = useTheme();
  vm.$watch(() => theme.value, handler);
}
