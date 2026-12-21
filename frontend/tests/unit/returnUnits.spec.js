/* global describe, it, expect */
// returnToPctPoints 行为断言（T7：原 src/lib/returnUnits.js 尾注 node
// 直跑自检块转正）。覆盖意图 = 原自检①-④ + 边界（0/负/非数/数字串）。
import { returnToPctPoints } from '@/lib/returnUnits';

describe('returnToPctPoints — 收益单位按源分派', () => {
  it('① 分数源（batch/job）×100 转百分点', () => {
    // 例值取二进制可精确表示的 0.25——0.2706×100=27.060000000000002
    // 属浮点表示误差，函数层不舍入，显示层 toFixed 收口。
    expect(returnToPctPoints(0.25, 'batch')).toBe(25);
    expect(returnToPctPoints(0.25, 'job')).toBe(25);
  });

  it('② paper 百分点源直显不乘 100（B1 事故回归：27.06 不得变 2706）', () => {
    expect(returnToPctPoints(27.06, 'paper')).toBe(27.06);
  });

  it('③ null / 空串 / 非有限数 → null（不拿 0 冒充缺值）', () => {
    expect(returnToPctPoints(null, 'batch')).toBeNull();
    expect(returnToPctPoints(undefined, 'job')).toBeNull();
    expect(returnToPctPoints('', 'paper')).toBeNull();
    expect(returnToPctPoints('abc', 'job')).toBeNull();
    expect(returnToPctPoints(NaN, 'batch')).toBeNull();
    expect(returnToPctPoints(Infinity, 'paper')).toBeNull();
  });

  it('④ 负值符号保留（retClass 红涨绿跌判色依赖）', () => {
    expect(returnToPctPoints(-0.02, 'batch')).toBe(-2);
    expect(returnToPctPoints(-2, 'paper')).toBe(-2);
  });

  it('边界：0 是合法值 → 0（非 null）', () => {
    expect(returnToPctPoints(0, 'batch')).toBe(0);
    expect(returnToPctPoints(0, 'paper')).toBe(0);
  });

  it('边界：数字字符串按数值转换（后端 JSON 可能携带字符串数字）', () => {
    expect(returnToPctPoints('0.25', 'batch')).toBe(25);
    expect(returnToPctPoints('27.06', 'paper')).toBe(27.06);
  });

  it('边界：非 paper 的未知源按分数语义 ×100（缺省分支）', () => {
    expect(returnToPctPoints(0.25, undefined)).toBe(25);
    expect(returnToPctPoints(0.25, 'unknown-source')).toBe(25);
  });
});
