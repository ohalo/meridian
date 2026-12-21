import { describe, it, expect, beforeEach, afterEach } from 'vitest';
import { useTheme, __resetThemeForTest } from '@/theme/useTheme';

describe('useTheme 单例', () => {
  beforeEach(() => {
    localStorage.clear();
    __resetThemeForTest();
  });

  afterEach(__resetThemeForTest);

  it('auto 模式按当前时钟出主题，且写入 html data-theme', () => {
    const { theme } = useTheme();
    const hour = new Date().getHours();
    const expected = hour >= 6 && hour < 18 ? 'day' : 'night';
    expect(theme.value).toBe(expected);
    expect(document.documentElement.getAttribute('data-theme')).toBe(expected);
  });

  it('钉死 night 后 data-theme 即翻面，再 cycle 回 auto', () => {
    const { theme, mode, cycle } = useTheme();
    cycle(); // auto → day
    cycle(); // day → night
    expect(theme.value).toBe('night');
    expect(document.documentElement.getAttribute('data-theme')).toBe('night');
    expect(mode.value).toBe('night');
    cycle(); // night → auto
    expect(mode.value).toBe('auto');
  });

  it('两次 useTheme 共享同一状态', () => {
    const a = useTheme();
    const b = useTheme();
    a.cycle();
    expect(b.mode.value).toBe('day');
  });
});
