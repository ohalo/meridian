import { describe, it, expect, vi, afterEach } from 'vitest';
import {
  STORAGE_KEY, AUTO, DAY, NIGHT,
  readMode, themeAt, nextMode, applyTheme, createThemeController,
} from '@/theme/engine';

afterEach(() => {
  vi.useRealTimers();
});

const at = (h) => new Date(2026, 11, 18, h, 0, 0);

describe('readMode', () => {
  it('默认 auto', () => {
    expect(readMode({ getItem: () => null })).toBe(AUTO);
  });
  it('接受三个合法值', () => {
    for (const v of [AUTO, DAY, NIGHT]) {
      expect(readMode({ getItem: () => v })).toBe(v);
    }
  });
  it('损坏值回退 auto', () => {
    expect(readMode({ getItem: () => '{oops' })).toBe(AUTO);
  });
  it('storage 抛异常回退 auto', () => {
    expect(readMode({ getItem: () => { throw new Error('denied'); } })).toBe(AUTO);
  });
});

describe('themeAt 时钟边界', () => {
  it('05:59 夜 / 06:00 昼 / 17:59 昼 / 18:00 夜', () => {
    expect(themeAt(at(5), AUTO)).toBe('night');
    expect(themeAt(at(6), AUTO)).toBe('day');
    expect(themeAt(at(17), AUTO)).toBe('day');
    expect(themeAt(at(18), AUTO)).toBe('night');
  });
  it('钉死 day 时无视时钟', () => {
    expect(themeAt(at(23), DAY)).toBe('day');
  });
  it('钉死 night 时无视时钟', () => {
    expect(themeAt(at(12), NIGHT)).toBe('night');
  });
});

describe('nextMode 三态循环', () => {
  it('auto → day → night → auto', () => {
    expect(nextMode(AUTO)).toBe(DAY);
    expect(nextMode(DAY)).toBe(NIGHT);
    expect(nextMode(NIGHT)).toBe(AUTO);
  });
});

describe('applyTheme', () => {
  it('写 data-theme 与 color-scheme', () => {
    const doc = { documentElement: { style: {} }, };
    doc.documentElement.setAttribute = function (k, v) { this[k] = v; };
    applyTheme('night', doc);
    expect(doc.documentElement['data-theme']).toBe('night');
    expect(doc.documentElement.style.colorScheme).toBe('dark');
    applyTheme('day', doc);
    expect(doc.documentElement.style.colorScheme).toBe('light');
  });
});

describe('常量', () => {
  it('存储键固定', () => {
    expect(STORAGE_KEY).toBe('meridian.theme');
  });
});

function fakeStorage(initial) {
  const map = { ...(initial || {}) };
  return {
    getItem: (k) => (k in map ? map[k] : null),
    setItem: (k, v) => { map[k] = String(v); },
    map,
  };
}

function fakeDoc() {
  const listeners = {};
  const el = {
    style: {},
    attrs: {},
    setAttribute(k, v) { this.attrs[k] = v; },
  };
  return {
    documentElement: el,
    addEventListener: (ev, fn) => { (listeners[ev] = listeners[ev] || []).push(fn); },
    removeEventListener: (ev, fn) => { listeners[ev] = (listeners[ev] || []).filter((f) => f !== fn); },
    fire: (ev) => (listeners[ev] || []).forEach((f) => f()),
    el,
  };
}

describe('createThemeController', () => {
  it('初始即应用主题', () => {
    const doc = fakeDoc();
    const c = createThemeController({
      storage: fakeStorage({ 'meridian.theme': NIGHT }),
      doc,
      now: () => new Date(2026, 11, 18, 12, 0, 0),
    });
    expect(doc.el.attrs['data-theme']).toBe('night');
    expect(c.theme()).toBe('night');
    c.destroy();
  });

  it('跨夜自动翻面并广播', () => {
    vi.useFakeTimers();
    const doc = fakeDoc();
    let fakeNow = new Date(2026, 11, 18, 17, 59, 30);
    const seen = [];
    const c = createThemeController({
      storage: fakeStorage(),
      doc,
      now: () => fakeNow,
      intervalMs: 60000,
    });
    c.onChange((t) => seen.push(t));
    expect(c.theme()).toBe('day');
    fakeNow = new Date(2026, 11, 18, 18, 0, 30);
    vi.advanceTimersByTime(61000);
    expect(c.theme()).toBe('night');
    expect(doc.el.attrs['data-theme']).toBe('night');
    expect(seen).toEqual(['night']);
    c.destroy();
    vi.useRealTimers();
  });

  it('visibilitychange 立即复查', () => {
    const doc = fakeDoc();
    let fakeNow = new Date(2026, 11, 18, 12, 0, 0);
    const c = createThemeController({ storage: fakeStorage(), doc, now: () => fakeNow });
    fakeNow = new Date(2026, 11, 18, 22, 0, 0);
    doc.fire('visibilitychange');
    expect(c.theme()).toBe('night');
    c.destroy();
  });

  it('cycle 轮换存储值且钉死模式压过时钟', () => {
    const storage = fakeStorage();
    const doc = fakeDoc();
    const c = createThemeController({
      storage,
      doc,
      now: () => new Date(2026, 11, 18, 12, 0, 0),
    });
    expect(c.cycle()).toBe(DAY);
    expect(c.cycle()).toBe(NIGHT);
    expect(c.theme()).toBe('night');
    expect(c.cycle()).toBe(AUTO);
    expect(c.theme()).toBe('day');
    c.destroy();
  });

  it('cycle 后时钟不再驱动翻面', () => {
    vi.useFakeTimers();
    const storage = fakeStorage({ 'meridian.theme': DAY });
    const doc = fakeDoc();
    let fakeNow = new Date(2026, 11, 18, 23, 0, 0);
    const c = createThemeController({ storage, doc, now: () => fakeNow });
    fakeNow = new Date(2026, 11, 19, 3, 0, 0);
    vi.advanceTimersByTime(121000);
    expect(c.theme()).toBe('day');
    c.destroy();
    vi.useRealTimers();
  });

  it('destroy 后不再响应定时器', () => {
    vi.useFakeTimers();
    const doc = fakeDoc();
    let fakeNow = new Date(2026, 11, 18, 17, 59, 30);
    const c = createThemeController({ storage: fakeStorage(), doc, now: () => fakeNow });
    c.destroy();
    fakeNow = new Date(2026, 11, 18, 19, 0, 0);
    vi.advanceTimersByTime(121000);
    expect(doc.el.attrs['data-theme']).toBe('day');
    vi.useRealTimers();
  });

  it('存储写入失败仍会话内钉死', () => {
    vi.useFakeTimers();
    const doc = fakeDoc();
    const storage = { getItem: () => null, setItem: () => { throw new Error('full'); } };
    let fakeNow = new Date(2026, 11, 18, 12, 0, 0);
    const c = createThemeController({ storage, doc, now: () => fakeNow });
    expect(c.cycle()).toBe(DAY);
    expect(c.cycle()).toBe(NIGHT);
    expect(c.mode()).toBe(NIGHT);
    fakeNow = new Date(2026, 11, 19, 3, 0, 0);
    vi.advanceTimersByTime(121000);
    expect(c.theme()).toBe('night');
    c.destroy();
  });

  it('cycle 写入存储实际值', () => {
    const storage = fakeStorage();
    const doc = fakeDoc();
    const c = createThemeController({
      storage,
      doc,
      now: () => new Date(2026, 11, 18, 12, 0, 0),
    });
    c.cycle();
    expect(storage.map['meridian.theme']).toBe('day');
    c.destroy();
  });

  it('坏监听器不影响其他监听器', () => {
    vi.useFakeTimers();
    const doc = fakeDoc();
    let fakeNow = new Date(2026, 11, 18, 17, 59, 30);
    const seen = [];
    const c = createThemeController({
      storage: fakeStorage(),
      doc,
      now: () => fakeNow,
      intervalMs: 60000,
    });
    c.onChange(() => { throw new Error('boom'); });
    c.onChange((t) => seen.push(t));
    fakeNow = new Date(2026, 11, 18, 18, 0, 30);
    vi.advanceTimersByTime(61000);
    expect(seen).toEqual(['night']);
    c.destroy();
  });

  it('onChange 反订阅生效', () => {
    vi.useFakeTimers();
    const doc = fakeDoc();
    let fakeNow = new Date(2026, 11, 18, 17, 59, 30);
    const fn = vi.fn();
    const c = createThemeController({
      storage: fakeStorage(),
      doc,
      now: () => fakeNow,
      intervalMs: 60000,
    });
    const off = c.onChange(fn);
    off();
    fakeNow = new Date(2026, 11, 18, 18, 0, 30);
    vi.advanceTimersByTime(61000);
    expect(fn).not.toHaveBeenCalled();
    c.destroy();
  });
});
