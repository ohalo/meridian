/*
 * 纯前端 CSV 导出工具（W4 路 A，docs/superpowers/plans/2026-12-19-meridian-w4-brief.md §2）。
 * 零依赖、零请求；downloadCsv 仅用 document/URL/Blob，jsdom 下可 stub 测试。
 * 契约（协调者按同一签名并行接入，不得改名）：
 *   toCsv(columns, rows)     → 不含 BOM 的 CSV 文本（\r\n 行分隔，RFC4180 引号转义）
 *   downloadCsv(filename, csv) → 追加 UTF-8 BOM 触发下载并 revokeObjectURL
 */

const BOM = '\uFEFF';

/* 数值形态串不做注入防护：Excel 对 "-3.1%" / "-0.0872" 这类纯数值串直接按数字/百分比
   解析，不构成公式注入；而负收益恰是本产品最常见的负号串——一刀切加前导单引号会让
   Excel 单元格里露出可见的 '（'-3.1%），把最该看的那列弄脏。
   判据从严：整串必须是「符号 + 数字(可含千分位逗号/小数点) + 可选 % ‰ x 倍」，
   形如 -1+1 / -cmd 一律仍按注入防护处理。 */
const NUMERICISH = /^[-+]?(\d{1,3}(,\d{3})*|\d+)(\.\d+)?\s*(%|‰|x|倍)?$/;

/* 单字段转义：null/undefined → 空串；数字原样；字符串做 CSV 注入防护 + RFC4180 引号转义。 */
function escapeField(value) {
  if (value === null || value === undefined) return '';
  if (typeof value === 'number') return String(value);
  let text = String(value);
  const first = text.charAt(0);
  if ((first === '=' || first === '+' || first === '-' || first === '@')
    && !NUMERICISH.test(text)) {
    text = "'" + text;
  }
  const needQuote =
    text.indexOf('"') !== -1 ||
    text.indexOf(',') !== -1 ||
    text.indexOf('\n') !== -1 ||
    text.indexOf('\r') !== -1;
  if (needQuote) {
    return '"' + text.replace(/"/g, '""') + '"';
  }
  return text;
}

/* columns: [{ key: string, label: string, format?: (cell, row) => string }]
 * rows: object[] → 返回不含 BOM 的 CSV 文本（\r\n 行分隔，RFC4180 引号转义）。
 * 表头行取 label；数据行取 key，有 format 走 format(cell, row)；空 rows 只出表头行。 */
export function toCsv(columns, rows) {
  const cols = Array.isArray(columns) ? columns : [];
  const list = Array.isArray(rows) ? rows : [];
  const lines = [cols.map((col) => escapeField(col.label)).join(',')];
  for (let i = 0; i < list.length; i += 1) {
    const row = list[i];
    const cells = [];
    for (let j = 0; j < cols.length; j += 1) {
      const col = cols[j];
      const cell = row === null || row === undefined ? undefined : row[col.key];
      cells.push(escapeField(col.format ? col.format(cell, row) : cell));
    }
    lines.push(cells.join(','));
  }
  return lines.join('\r\n');
}

/* 追加 UTF-8 BOM（Excel 识别中文必需），Blob + a[download] 触发下载并 revokeObjectURL。
 * 文件名缺 .csv 后缀时自动补上，已有后缀不重复补。 */
export function downloadCsv(filename, csv) {
  const base = filename === null || filename === undefined ? '' : String(filename);
  const name = base.toLowerCase().endsWith('.csv') ? base : base + '.csv';
  const text = csv === null || csv === undefined ? '' : String(csv);
  const blob = new Blob([BOM + text], { type: 'text/csv;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = name;
  document.body.appendChild(anchor);
  anchor.click();
  document.body.removeChild(anchor);
  URL.revokeObjectURL(url);
}
