/* global describe, it, expect */
import { sanitizeHtml, escapeHtml } from '@/utils/sanitize';

describe('sanitizeHtml', () => {
  it('放行正常标签与文本（marked 产物场景）', () => {
    const out = sanitizeHtml('<p>hello <strong>world</strong></p>');
    expect(out).toContain('<p>');
    expect(out).toContain('<strong>world</strong>');
  });

  it('剥离 <script> 标签及其内容', () => {
    const out = sanitizeHtml('<p>ok</p><script>alert(1)</script>');
    expect(out).toContain('<p>ok</p>');
    expect(out).not.toContain('<script');
    expect(out).not.toContain('alert(1)');
  });

  it('剥离 onerror= 等事件属性', () => {
    const out = sanitizeHtml('<img src="x.png" onerror="alert(1)">');
    expect(out).not.toContain('onerror');
    expect(out.toLowerCase()).not.toContain('alert(1)');
  });

  it('空值返回空串', () => {
    expect(sanitizeHtml(null)).toBe('');
    expect(sanitizeHtml(undefined)).toBe('');
  });
});

describe('escapeHtml', () => {
  it('转义尖号与引号（v-html 兜底纯文本场景）', () => {
    expect(escapeHtml('<b>"x" & \'y\'</b>'))
      .toBe('&lt;b&gt;&quot;x&quot; &amp; &#39;y&#39;&lt;/b&gt;');
  });
});