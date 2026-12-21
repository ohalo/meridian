/* exportCsv spec（W4 路 A，docs/superpowers/plans/2026-12-19-meridian-w4-brief.md §2）。
   钉：①表头取 label / 数据取 key / format(cell, row) 生效；②RFC4180 引号转义（逗号/引号/换行）；
   ③null/undefined → 空串；④CSV 注入防护（= + - @ 前导加单引号）；⑤数字原样、无千分位；
   ⑥空 rows 只出表头；⑦downloadCsv：BOM、文件名补 .csv、createObjectURL/a[download]/revokeObjectURL。
   jsdom 下 URL.createObjectURL 与 a.click() 自行 stub，断言被调用参数；
   jsdom Blob 无 .text()，BOM 断言走 stub 后的 Blob 构造参数。 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { toCsv, downloadCsv } from '@/lib/exportCsv';

const COLS_AB = [
  { key: 'a', label: 'A' },
  { key: 'b', label: 'B' }
];

describe('toCsv', () => {
  it('表头行取 label，数据行取 key；format 回调收到 (cell, row) 且结果同样转义', () => {
    const columns = [
      { key: 'date', label: '日期' },
      { key: 'nav', label: '净值', format: (cell, row) => row.date + '=' + cell },
      { key: 'tag', label: '标签', format: () => 'a,b' }
    ];
    const rows = [{ date: '2026-12-19', nav: 1.05, tag: 'x' }];
    expect(toCsv(columns, rows)).toBe('日期,净值,标签\r\n2026-12-19,2026-12-19=1.05,"a,b"');
  });

  it('RFC4180：含 , " 换行符 的字段整体加双引号，内部 " 翻倍', () => {
    const rows = [
      { a: 'x,y', b: 'he said "hi"' },
      { a: 'line1\nline2', b: 'p\rq' }
    ];
    expect(toCsv(COLS_AB, rows)).toBe(
      'A,B\r\n"x,y","he said ""hi"""\r\n"line1\nline2","p\rq"'
    );
  });

  it('表头含逗号同样被转义', () => {
    expect(toCsv([{ key: 'a', label: '净值,元' }], [{ a: 1 }])).toBe('"净值,元"\r\n1');
  });

  it('null / undefined / 缺键 → 空串（不是 "null" / "undefined"）', () => {
    const columns = [
      { key: 'a', label: 'A' },
      { key: 'b', label: 'B' },
      { key: 'c', label: 'C' }
    ];
    expect(toCsv(columns, [{ a: null, b: undefined }])).toBe('A,B,C\r\n,,');
  });

  it('负收益显示串不得被注入防护污染：-3.1% 原样出，不露可见单引号', () => {
    const cols = [{ key: 'v', label: 'V' }];
    ['-3.1%', '-0.0872', '+18.67%', '-42', '2.4%', '1.00x'].forEach((v) => {
      expect(toCsv(cols, [{ v }])).toBe(`V\r\n${v}`);
    });
    // 两条规则并存：数值形态免注入防护，但含逗号仍须按 RFC4180 整体加引号
    expect(toCsv(cols, [{ v: '-1,234.5' }])).toBe('V\r\n"-1,234.5"');
  });

  it('CSV 注入防护：前导 = + - @ 且非数值形态的字符串仍前置单引号', () => {
    const columns = [{ key: 'v', label: 'V' }];
    const rows = [{ v: '=1+1' }, { v: '+cmd|calc' }, { v: '-1+1' }, { v: '@SUM(A1)' }];
    expect(toCsv(columns, rows)).toBe("V\r\n'=1+1\r\n'+cmd|calc\r\n'-1+1\r\n'@SUM(A1)");
  });

  it('注入防护与引号转义叠加：前导 = 且含逗号的字段先加单引号再整体加引号', () => {
    expect(toCsv([{ key: 'v', label: 'V' }], [{ v: '=SUM(A1,B2)' }])).toBe('V\r\n"\'=SUM(A1,B2)"');
  });

  it('数字原样输出：不加千分位、负号不触发注入防护', () => {
    const columns = [
      { key: 'n', label: 'N' },
      { key: 'neg', label: '负' },
      { key: 'f', label: '浮' }
    ];
    expect(toCsv(columns, [{ n: 1234567, neg: -5, f: 12.5 }])).toBe('N,负,浮\r\n1234567,-5,12.5');
  });

  it('空 rows → 只出表头行，不抛错、不返回空串', () => {
    expect(toCsv(COLS_AB, [])).toBe('A,B');
    expect(toCsv(COLS_AB, [])).not.toBe('');
  });

  it('返回文本不含 BOM（BOM 只由 downloadCsv 追加）', () => {
    expect(toCsv(COLS_AB, [{ a: 1, b: 2 }]).startsWith('\uFEFF')).toBe(false);
  });
});

describe('downloadCsv', () => {
  const origCreate = URL.createObjectURL;
  const origRevoke = URL.revokeObjectURL;
  const origClick = HTMLAnchorElement.prototype.click;
  let createSpy;
  let revokeSpy;
  let clickSpy;
  let clicked;

  beforeEach(() => {
    clicked = [];
    createSpy = vi.fn(() => 'blob:mock-url');
    revokeSpy = vi.fn();
    URL.createObjectURL = createSpy;
    URL.revokeObjectURL = revokeSpy;
    clickSpy = vi.fn(function () {
      clicked.push({ download: this.download, href: this.href });
    });
    HTMLAnchorElement.prototype.click = clickSpy;
  });

  afterEach(() => {
    URL.createObjectURL = origCreate;
    URL.revokeObjectURL = origRevoke;
    HTMLAnchorElement.prototype.click = origClick;
    vi.unstubAllGlobals();
  });

  it('文件名缺 .csv 后缀自动补上；已有后缀（含大写）不重复补', () => {
    downloadCsv('report-2026', 'A,B');
    downloadCsv('report.csv', 'A,B');
    downloadCsv('REPORT.CSV', 'A,B');
    expect(clicked.map((a) => a.download)).toEqual(['report-2026.csv', 'report.csv', 'REPORT.CSV']);
  });

  it('Blob 内容前置 UTF-8 BOM，类型 text/csv;charset=utf-8', () => {
    class FakeBlob {
      constructor(parts, options) {
        this.parts = parts;
        this.type = options && options.type;
      }
    }
    vi.stubGlobal('Blob', FakeBlob);
    downloadCsv('r', 'A,B\r\n1,2');
    expect(createSpy).toHaveBeenCalledTimes(1);
    const blob = createSpy.mock.calls[0][0];
    expect(blob).toBeInstanceOf(FakeBlob);
    expect(blob.type).toBe('text/csv;charset=utf-8');
    expect(blob.parts[0]).toBe('\uFEFFA,B\r\n1,2');
    expect(blob.parts[0].charCodeAt(0)).toBe(0xfeff);
  });

  it('createObjectURL(blob) → a[download] click → revokeObjectURL(url)，锚点用后即删', () => {
    downloadCsv('trades.csv', 'x,y');
    expect(createSpy).toHaveBeenCalledTimes(1);
    expect(createSpy.mock.calls[0][0]).toBeInstanceOf(Blob);
    expect(clickSpy).toHaveBeenCalledTimes(1);
    expect(clicked[0]).toEqual({ download: 'trades.csv', href: 'blob:mock-url' });
    expect(revokeSpy).toHaveBeenCalledWith('blob:mock-url');
    expect(document.body.querySelector('a[download]')).toBeNull();
  });
});
