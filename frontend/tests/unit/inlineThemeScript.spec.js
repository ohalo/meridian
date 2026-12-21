import { describe, it, expect } from 'vitest';
import fs from 'node:fs';
import path from 'node:path';
import { themeAt } from '@/theme/engine';

const html = fs.readFileSync(path.resolve(process.cwd(), 'public/index.html'), 'utf8');

function extractInlineScript() {
  const m = html.match(/<script>\s*\/\* 防闪烁首帧主题[\s\S]*?<\/script>/);
  if (!m) throw new Error('index.html 缺少防闪烁内联脚本');
  return m[0].replace(/<\/?script>/g, '');
}

function runScript({ stored, hour }) {
  const el = {
    style: {},
    attrs: {},
    setAttribute(k, v) { this.attrs[k] = v; },
  };
  const fakeWindow = {
    localStorage: {
      getItem: () => {
        if (stored === 'throw') throw new Error('denied');
        return stored;
      },
    },
  };
  const fakeDoc = { documentElement: el };
  const FakeDate = function () { return { getHours: () => hour }; };
  // eslint-disable-next-line no-new-func
  new Function('window', 'document', 'Date', extractInlineScript())(fakeWindow, fakeDoc, FakeDate);
  return el;
}

describe('index.html 防闪烁首帧脚本', () => {
  it('auto + 中午 → day/light', () => {
    const el = runScript({ stored: null, hour: 12 });
    expect(el.attrs['data-theme']).toBe('day');
    expect(el.style.colorScheme).toBe('light');
  });
  it('auto + 深夜 → night/dark', () => {
    const el = runScript({ stored: null, hour: 23 });
    expect(el.attrs['data-theme']).toBe('night');
    expect(el.style.colorScheme).toBe('dark');
  });
  it('钉死 night + 中午 → night', () => {
    expect(runScript({ stored: 'night', hour: 12 }).attrs['data-theme']).toBe('night');
  });
  it('钉死 day + 深夜 → day', () => {
    expect(runScript({ stored: 'day', hour: 23 }).attrs['data-theme']).toBe('day');
  });
  it('坏值按 auto', () => {
    expect(runScript({ stored: '{oops', hour: 12 }).attrs['data-theme']).toBe('day');
  });
  it('存储抛异常按 auto', () => {
    expect(runScript({ stored: 'throw', hour: 23 }).attrs['data-theme']).toBe('night');
  });
  it('边界与引擎一致：6 → day、18 → night', () => {
    expect(runScript({ stored: null, hour: 6 }).attrs['data-theme']).toBe('day');
    expect(runScript({ stored: null, hour: 18 }).attrs['data-theme']).toBe('night');
  });
  it('与引擎单一真源等价：0-23 全小时 auto 输出一致', () => {
    for (let hour = 0; hour < 24; hour += 1) {
      const el = runScript({ stored: null, hour });
      expect(el.attrs['data-theme'], `hour=${hour}`).toBe(themeAt(new Date(2026, 11, 18, hour, 0, 0), 'auto'));
    }
  });
});
