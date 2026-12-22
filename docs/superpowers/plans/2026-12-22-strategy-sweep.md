# 48 条策略两段回测选优 + Top10 模拟盘 实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在 NAS 实例（http://192.168.3.167:8088）上生成 48 条 RQAlpha 策略，两段回测（样本内 2019-01~2024-12 / 样本外 2025-01~2026-11）选出前 10，并逐条开模拟实盘账户。

**Architecture:** 本地 Python 驱动脚本（stdlib only）通过 REST API 操作远端系统：策略源码由 `strategies.py` 的 24 个 builder 函数生成 → `POST /api/strategies` 注册 → `/compile` 闸门 → `POST /api/runs` 回测（并发 2）→ 台账 `ledger.json` 记录全链路 → 排名 → `POST /api/paper/accounts`。

**Tech Stack:** Python3（仅标准库）、Meridian Flask API、RQAlpha 日线回测。

**Spec:** `docs/superpowers/specs/2026-12-22-strategy-sweep-design.md`

**约束（必须遵守）：** 不重启/重建任何 Docker 容器；不修改 NAS 上任何配置；Git 提交身份 `bloom8262`（已 `git config` 设好）；API 连续 3 次不可达即中止上报。

---

## 文件结构

```
ops/strategy-sweep/
├── meridian_api.py   # REST 客户端：req/retry、提交回测+轮询、台账读写
├── strategies.py     # 24 族策略 builder → {name: source}，离线可测（纯 stdlib）
├── sweep.py          # 编排：注册+编译 → 主回测 → 过滤 → 样本外 → 排名 → 模拟盘
├── ledger.json       # 运行台账（生成，不进 git）
├── results.csv       # 最终排名表（生成，不进 git）
└── .gitignore        # ledger.json / results.csv / __pycache__
```

- `meridian_api.py`：唯一接触网络的模块，其余全离线可测。
- `strategies.py`：策略源码即产品，builder 是纯函数（输入参数 → 源码字符串）。
- `sweep.py`：每个阶段是独立子命令（`register|main|oos|rank|paper|status`），断点可续跑。

---

### Task 1: API 客户端 + 台账

**Files:**
- Create: `ops/strategy-sweep/meridian_api.py`
- Create: `ops/strategy-sweep/.gitignore`
- Test: 冒烟 = 对真实 NAS 跑 2 个只读调用

- [ ] **Step 1: 写 `.gitignore`**

```
ledger.json
results.csv
__pycache__/
```

- [ ] **Step 2: 写 `meridian_api.py`**

```python
"""Meridian REST 客户端（stdlib only）+ JSON 台账。"""
import json, os, time, urllib.request, urllib.error

BASE = os.environ.get("MERIDIAN_BASE", "http://192.168.3.167:8088")
LEDGER = os.path.join(os.path.dirname(__file__), "ledger.json")
MAX_UNREACHABLE = 3  # 连续不可达次数上限，超过即中止（spec：错误处理）


def req(method, path, body=None, timeout=60, _tries=0):
    data = json.dumps(body).encode() if body is not None else None
    r = urllib.request.Request(
        BASE + path, data=data, method=method,
        headers={"Content-Type": "application/json"} if data else {})
    try:
        with urllib.request.urlopen(r, timeout=timeout) as resp:
            return json.loads(resp.read().decode())
    except (urllib.error.URLError, TimeoutError) as e:
        if _tries >= MAX_UNREACHABLE:
            raise SystemExit(f"API 连续 {MAX_UNREACHABLE} 次不可达，中止: {e}")
        time.sleep(5 * (_tries + 1))
        return req(method, path, body, timeout, _tries + 1)


def load_ledger():
    if os.path.exists(LEDGER):
        return json.load(open(LEDGER))
    return {"strategies": {}, "runs": {}, "paper": {}}


def save_ledger(d):
    tmp = LEDGER + ".tmp"
    json.dump(d, open(tmp, "w"), ensure_ascii=False, indent=1)
    os.replace(tmp, LEDGER)


def create_strategy(name, code):
    return req("POST", "/api/strategies", {"name": name, "code": code})


def compile_strategy(uuid):
    return req("POST", f"/api/strategies/{uuid}/compile", {}, timeout=45)


def submit_run(strategy_id, start, end, cash=100000):
    return req("POST", "/api/runs", {
        "strategy_id": strategy_id, "start_date": start, "end_date": end,
        "cash": cash, "benchmark": "000300.XSHG", "frequency": "1d"})


def run_status(job_id):
    return req("GET", f"/api/runs/{job_id}", timeout=30)


def run_result(job_id):
    return req("GET", f"/api/runs/{job_id}/result", timeout=60)


def run_log_tail(job_id, tail=3000):
    r = urllib.request.Request(f"{BASE}/api/runs/{job_id}/log?tail={tail}")
    try:
        with urllib.request.urlopen(r, timeout=30) as resp:
            return resp.read().decode()[:4000]
    except Exception as e:
        return f"<log error: {e}>"


def create_paper_account(payload):
    return req("POST", "/api/paper/accounts", payload, timeout=90)


def run_pool(items, worker, concurrency=2):
    """简易并发池：worker(item)->item（同步长任务），控制同时跑 concurrency 个。"""
    import threading
    results, lock = [], threading.Lock()

    def wrap(it):
        out = worker(it)
        with lock:
            results.append(out)

    threads = []
    queue = list(items)
    while queue or threads:
        threads = [t for t in threads if t.is_alive()]
        while queue and len(threads) < concurrency:
            t = threading.Thread(target=wrap, args=(queue.pop(0),))
            t.start(); threads.append(t)
        time.sleep(2)
    return results
```

- [ ] **Step 3: 冒烟（只读）**

Run: `python3 -c "import sys; sys.path.insert(0,'ops/strategy-sweep'); import meridian_api as m; print(m.req('GET','/api/strategies')['total'])"`
Expected: 输出当前策略数（应为 `0` 或已注册条数），无异常。

- [ ] **Step 4: Commit** `git add ops/strategy-sweep && git commit -m "feat(sweep): Meridian API 客户端与台账"`

---

### Task 2: 48 条策略源码库（24 族 × 2 变体）

**Files:**
- Create: `ops/strategy-sweep/strategies.py`
- Test: 离线断言脚本（stdlib `ast`）

**统一规约：** 只做多、无杠杆；每次调仓留 2% 现金（`order_target_percent(sym, 0.98/份数)`）；
取数一律 `history_bars(sym, n, "1d", "close")` 并判 `None`/不足即 `return`；
指标用 `numpy` 手算（EMA/RSI/ATR/布林），不依赖 talib。

**标的池（写死为常量）：**

```python
ETF_WIDE = ["510300.XSHG", "510500.XSHG", "159915.XSHE", "588000.XSHG"]
ETF_DEFENSE = "511880.XSHG"          # 货币 ETF（防御仓）
ETF_BOND = "511010.XSHG"             # 国债 ETF（低波动族备选）
ETF_GOLD = "518880.XSHG"             # 黄金 ETF
ETF_SECTOR = ["512880.XSHG", "512010.XSHG", "516160.XSHG"]  # 证券/医药/新能源
STOCK_POOL = ["600519.XSHG", "000858.XSHE", "601318.XSHG", "600036.XSHG",
              "600900.XSHG", "601899.XSHG", "002594.XSHE", "600276.XSHG",
              "601012.XSHG", "300750.XSHE"]
```

**24 族参数表（族号即 S01~S24；变体 A/B 只差参数）：**

| 族 | 组 | 逻辑 | 变体A | 变体B |
|---|---|---|---|---|
| S01 | ETF | 双均线择时单标的(510300) | fast5/slow20 | fast10/slow60 |
| S02 | ETF | 宽基动量轮动：N日涨幅最高 1 只满仓，每 N 日调 | lookback20/hold1 | lookback60/hold2 |
| S03 | ETF | 趋势防御：510300>N日线持有，否则换货币ETF | MA200 | MA60 |
| S04 | ETF | 行业动量轮动(ETF_SECTOR)：动量>0 买最强，否则货币ETF | 20日 | 60日 |
| S05 | ETF | 布林波段(510050)：下轨买入，中轨离场 | N20/k2.0 | N60/k2.0 |
| S06 | ETF | MACD 择时(510500)：DIF>DEA 持，反之空 | 12/26/9 | 5/35/5 |
| S07 | ETF | RSI 均值回归(510300)：RSI<a 买，RSI>b 卖 | 2日/10/50 | 5日/15/60 |
| S08 | ETF | 网格(510300)：以建仓价为锚，跌 step 买一份，涨 step 卖一份，5 档 | step3% | step5% |
| S09 | ETF | 唐奇安突破(510050)：破 N 日高买，破 M 日低卖 | 20/10 | 55/20 |
| S10 | ETF | ATR 追踪(159915)：上 MA 买，自最高点回撤 k×ATR 卖 | MA20/k2.0 | MA60/k3.0 |
| S11 | ETF | 黄金/股票相对强弱：510300 vs 518880 动量高者持仓 | 20日 | 60日 |
| S12 | ETF | 低波动防御：510300 的 20日年化波动 > 分位阈值→货币ETF | vol阈值30% | 40% |
| S13 | 股 | 池内截面动量轮动（每 N 日 hold 只） | 20日/top2 | 60日/top3+绝对动量>0 |
| S14 | 股 | 每股独立双均线择时，等权 | 5/20 | 10/60 |
| S15 | 股 | RSI 超卖反弹：RSI(2)<5 买，RSI>70 卖 | 2/5/70 | 3/10/70 |
| S16 | 股 | 布林下轨反弹：穿下轨买，回中轨卖 | 20/2.0 | 10/1.5 |
| S17 | 股 | 量能突破：破 N 日高 且 量>均量×k | 20日/1.5 | 60日/2.0 |
| S18 | 股 | 海龟：破 20 日高买/破 10 日低卖 | 20/10 | 55/20 |
| S19 | 股 | ATR 追踪：上 N 日 MA 买，k×ATR 移动止损 | MA20/2.5 | MA10/2.0 |
| S20 | 股 | 均值回归：close<MA20×(1-x) 买，回到 MA20 上卖 | x5% | x3% |
| S21 | 股 | 新高动量：N 日新高买，跌破 MA10 卖 | 10日新高 | 20日新高 |
| S22 | 股 | 低波动选股：20日波动最低 3 只，每 20 日调 | 20日/hold3 | 60日/hold2 |
| S23 | 股 | 趋势+固定止损：上 60 日 MA 买，-x% 止损 | 8% | 5% |
| S24 | 股 | 量价齐升：连涨 k 日且逐日量增买，跌破 MA10 卖 | 3日 | 5日 |

**命名：** `S{族:02d}-{ETF|STK}_{逻辑简称}_{变体}`，如 `S07-STK_RSI2_5` → 实际 `S07-ETF_RSI_a`。
每条源码顶部注释 = 名字 + 一行中文说明（系统 UI 展示用）。

- [ ] **Step 1: 写离线失败测试**

```python
# 内联执行：python3 - <<'EOF'
import ast, sys
sys.path.insert(0, "ops/strategy-sweep")
import strategies as S
all_src = S.build_all()                      # {name: source}
assert len(all_src) == 48, len(all_src)
assert len(set(all_src)) == 48, "名字重复"
for name, src in all_src.items():
    ast.parse(src)                            # 语法合法
    assert "def init(" in src and "def handle_bar(" in src, name
print("OK 48 strategies")
# EOF
```

Expected: 先 FAIL（`strategies` 模块不存在）。

- [ ] **Step 2: 实现 `strategies.py`**

结构：每族一个 `_s01(variant)` 私有 builder 返回源码字符串；公共入口

```python
def build_all():
    out = {}
    for fam in _FAMILIES:          # 24 个 builder 引用
        for v in ("a", "b"):
            out[fam.name(v)] = fam.source(v)
    return out
```

**范例族 S01 全码（其余 23 族按同一模式 + 参数表实现）：**

```python
_S01 = '''# {name}：沪深300ETF 双均线择时
from rqalpha.api import *
import numpy as np

def init(context):
    context.s = "510300.XSHG"
    context.fast, context.slow = {fast}, {slow}

def handle_bar(context, bar_dict):
    c = history_bars(context.s, context.slow + 1, "1d", "close")
    if c is None or len(c) < context.slow + 1:
        return
    c = np.asarray(c, dtype=float)
    fast, slow = c[-context.fast:].mean(), c[-context.slow:].mean()
    pos = context.portfolio.positions[context.s]
    if fast > slow and pos.quantity == 0:
        order_target_percent(context.s, 0.98)
    elif fast < slow and pos.quantity > 0:
        order_target_percent(context.s, 0)
'''
```

手算指标内联小函数（EMA→MACD、Wilder RSI、ATR、布林 μ±kσ）在各族源码内以
10 行内的局部函数形式给出，不跨文件共享（策略源码必须自包含）。
轮动/选股族统一用 `history_bars(s, max_look+1, "1d", "close")` 拼 numpy 矩阵，
每 `rebalance_days` 交易日调一次（`context.bar_no % n == 0`，`init` 里 `context.bar_no = 0`
起算并在 `handle_bar` 自增）。量能族加取 `"volume"` 字段。

- [ ] **Step 3: 跑测试通过**

Run: Step 1 的脚本。Expected: `OK 48 strategies`。

- [ ] **Step 4: Commit** `git commit -am "feat(sweep): 24族×2变体策略源码生成器（48条）"`

---

### Task 3: 注册 + 编译闸门（逐条上墙）

**Files:** Modify `ops/strategy-sweep/sweep.py`（`register` 子命令）

- [ ] **Step 1: 实现 `register`**：遍历 `build_all()`，逐条（串行，间隔 0.5s）
  `create_strategy` → 记 `ledger.strategies[name].uuid`；随后 `compile_strategy(uuid)`；
  编译失败 → 打印 `diagnostics`，修 `strategies.py` 后仅重传失败者（≤2 轮）。

- [ ] **Step 2: 执行** `python3 ops/strategy-sweep/sweep.py register`
  Expected: `registered=48 compiled_ok=48`。若注册重名报错（二次运行）：先 `GET /api/strategies?q=` 查重，存在即跳过。

- [ ] **Step 3: 抽样验证** `curl -s "http://192.168.3.167:8088/api/strategies" | python3 -m json.tool | head`
  Expected: `total: 48`，engine 均为 `rqalpha`。

- [ ] **Step 4: Commit**（含 ledger 结构说明；ledger.json 不入库）

---

### Task 4: 主回测（样本内 2019-01-01~2024-12-31）

**Files:** Modify `sweep.py`（`main` 子命令）；产出 `ledger.runs`

- [ ] **Step 1: 实现 `main`**：对 48 条（跳过 ledger 中已 FINISHED 者）用 `run_pool(concurrency=2)`：
  `submit_run(name, "2019-01-01", "2024-12-31")` → 每 10s `run_status` 至终态（900s 上限）→
  `FINISHED` 则 `run_result` 存 `summary` 六指标到 ledger；`FAILED` 则存 `run_log_tail` 摘要并标记。
  注意用 `strategy_id`（=name，workspace 文件名）提交而非 uuid。

- [ ] **Step 2: 执行** `python3 ops/strategy-sweep/sweep.py main`（后台跑，~30-60 分钟）
  Expected: `done=48 ok≈40+`。失败者按日志分类：代码 bug → 修码 → `POST /api/strategies/{uuid}/code` 重传 → 重跑；数据缺 → 记 failed 弃用。

- [ ] **Step 3: 单位抽查**：任选 1 条 FINISHED，`run_result` 的 `equity.nav` 末值/初值-1 与 `summary.total_returns` 偏差 < 0.5%。
  Expected: 一致（确认收益率为小数）。

- [ ] **Step 4: 汇报样本内概况**（完成数/失败数/最好最差），Commit。

---

### Task 5: 样本内过滤 → 前 24

- [ ] **Step 1: 实现 `filter-in` 子命令**：FINISHED ∧ `max_drawdown≤0.35` ∧ `trades_total≥10` → 按 `total_returns` 降序取 24，写 `ledger.stage.in_sample`。
- [ ] **Step 2: 执行并打印 24 条表**（名称、收益率、回撤、Sharpe、笔数）。
  若合格者 <24：取全部合格者继续（不硬凑）。
- [ ] **Step 3: Commit。**

---

### Task 6: 样本外回测（2025-01-01~2026-11-30）

- [ ] **Step 1: 实现 `oos` 子命令**：对 in_sample 名单跑同一流水线（独立 ledger key `oos`）。
- [ ] **Step 2: 执行** `python3 ops/strategy-sweep/sweep.py oos`（~15-30 分钟）。
- [ ] **Step 3: 实现 `rank` 子命令**：样本外 FINISHED ∧ `max_drawdown≤0.35` ∧ `trades_total≥5`，
  按样本外 `total_returns` 降序 + **同族最多 3 条**，取前 10 → `ledger.stage.top10`，导出 `results.csv`（列：name、族、
  样本内收益/回撤、样本外收益/年化/回撤/Sharpe/胜率/笔数）。
- [ ] **Step 4: 执行 rank，输出 Top10 表给用户确认。** Expected: 10 条，族分布可见。

---

### Task 7: 模拟实盘账户（10 个）

- [ ] **Step 1: 实现 `paper` 子命令**：对 top10 逐条（间隔 1s）：

```python
m.create_paper_account({
    "name": f"纸面-{name}", "strategy_uuid": uuid, "initial_capital": 100000,
    "start_date": "2026-12-01", "price_mode": "close",
    "commission_rate": 0.0003, "min_commission": 5, "stamp_tax_rate": 0,
    "slippage_bp": 0, "t_plus_one": True, "lot_size": 100,
    "benchmark": "000300.XSHG", "execution_mode": "daily",
    "auto_run": True, "status": "running"})
```

- [ ] **Step 2: 执行** `sweep.py paper`。Expected: 10 × 201，`GET /api/paper/accounts` 返回 10 条。
- [ ] **Step 3: 首跑验证**：挑 1 个账户 `POST /accounts/<id>/run` → 轮询 `GET /accounts/<id>/runs` 至完成 →
  `GET /accounts/<id>/positions|equity` 有数据（auto_run 已补跑则直接查）。Expected: 有净值曲线、无报错。
- [ ] **Step 4: 确认调度在位**（只读）：明晚 15:30 后 `GET /api/paper/accounts` 各账户 `last_run_at` 更新即验收 cron。
- [ ] **Step 5: Commit + 最终汇报**：Top10 表、10 账户清单（id/名称/本金）、UI 指引（策略页/回测时间线/模拟盘页）。

---

## Self-Review 结论

- 覆盖 spec：生成(2/3)、两段(4/5/6)、排名规则含族上限(6)、模拟盘配置(7)、错误处理(1/3/4)、不动容器(全局约束) ✓
- 无占位符：Task 2 的 23 族以"参数表+范例模板+实现规约"给出，族逻辑在表内唯一确定 ✓
- 类型一致：`build_all()->{name:src}`、`ledger.strategies[name].uuid`、`run_pool(items,worker,concurrency)` 前后引用一致 ✓
