/* 注意：public/index.html 内联「防闪烁首帧」脚本与本文件规则同源，改时钟边界/存储键必须两边同步，inlineThemeScript.spec.js 会比对等价性 */
export const STORAGE_KEY = 'meridian.theme';
export const AUTO = 'auto';
export const DAY = 'day';
export const NIGHT = 'night';
const VALID_MODES = [AUTO, DAY, NIGHT];

export function readMode(storage) {
  try {
    const value = storage.getItem(STORAGE_KEY);
    return VALID_MODES.includes(value) ? value : AUTO;
  } catch (e) {
    return AUTO;
  }
}

export function themeAt(date, mode) {
  if (mode === DAY) return 'day';
  if (mode === NIGHT) return 'night';
  const hour = date.getHours();
  return hour >= 6 && hour < 18 ? 'day' : 'night';
}

export function nextMode(mode) {
  if (mode === AUTO) return DAY;
  if (mode === DAY) return NIGHT;
  return AUTO;
}

export function applyTheme(theme, doc) {
  const root = doc.documentElement;
  root.setAttribute('data-theme', theme);
  root.style.colorScheme = theme === 'day' ? 'light' : 'dark';
}

export function createThemeController(options = {}) {
  const storage = options.storage || window.localStorage;
  const doc = options.doc || document;
  const now = options.now || (() => new Date());
  const intervalMs = options.intervalMs || 60000;
  const listeners = new Set();
  let mode = readMode(storage);
  let current = themeAt(now(), mode);
  applyTheme(current, doc);

  const tick = () => {
    const next = themeAt(now(), mode);
    if (next !== current) {
      current = next;
      applyTheme(current, doc);
      listeners.forEach((fn) => {
        try { fn(current); } catch (e) { /* 单个坏订阅者不得拖垮其余 */ }
      });
    }
  };

  const timer = setInterval(tick, intervalMs);
  const onVisibility = () => tick();
  doc.addEventListener('visibilitychange', onVisibility);

  const persist = (mode) => {
    try {
      storage.setItem(STORAGE_KEY, mode);
    } catch (e) { /* 存储不可用：本次会话内生效即可 */ }
  };

  return {
    theme: () => current,
    mode: () => mode,
    setMode(next) {
      mode = VALID_MODES.includes(next) ? next : AUTO;
      persist(mode);
      tick();
    },
    cycle() {
      mode = nextMode(mode);
      persist(mode);
      tick();
      return mode;
    },
    onChange(fn) {
      listeners.add(fn);
      return () => listeners.delete(fn);
    },
    destroy() {
      clearInterval(timer);
      doc.removeEventListener('visibilitychange', onVisibility);
      listeners.clear();
    },
  };
}
