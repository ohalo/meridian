# 模拟实盘列表「当日成交」可见性 实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 模拟实盘列表页直接显示每个账户「当日成交」「最近模拟日成交」笔数（有交易高亮），支持排序与「只看今日有交易」筛选，并可展开行懒加载最近模拟日成交明细。

**Architecture:** 后端在 `PaperService._account_summary` 增加一次分组聚合查询，返回 `today_trade_count` / `latest_trade_count` 两个新字段（API 结构不变）；前端 `PaperTrading.vue` 消费新字段渲染两列 + 排序 + 筛选，展开行复用现有 `/accounts/<id>/trades?start=&end=` 接口懒加载明细。

**Tech Stack:** Flask + SQLite（后端，unittest 测试）；Vue 3 options API + vue-cli dev server :8080（前端，HMR，无组件测试，手动验证）。

**设计文档:** `docs/superpowers/specs/2026-12-15-paper-list-trade-visibility-design.md`

**关键约定:**
- 后端测试命令必须在 `backtest/` 目录下运行：`.venv/bin/python -m unittest tests.test_paper_trading.<Class>.<test> -v`
- 前端由 `node scripts/vue-cli-service-safe.js serve`（:8080）热更新，改完即生效，无需构建
- 后端 gunicorn（:54321）在 Task 4 才重启——**重启前必须先征得用户同意**（AGENTS.md：不得擅自重启服务进程/容器）
- 每个 Task 的 commit 消息末尾加 `Co-Authored-By: Claude Code <noreply@anthropic.com>`；Git 身份须为 bloom8262 / bloom8262@users.noreply.github.com（仓库已配置）

---

### Task 1: 后端 — summary 增加成交计数字段（TDD）

**Files:**
- Modify: `backtest/app/paper/service.py`（import 行 14；`_account_summary` 方法 行 222-268）
- Test: `backtest/tests/test_paper_trading.py`（在 `test_missing_strategy_fails_run` 之后、`if __name__ == "__main__":` 之前插入）

- [ ] **Step 1: 写失败测试**

在 `backtest/tests/test_paper_trading.py` 的 `EngineIntegrationTestCase` 类末尾（`self.assertIn("策略不存在", result["message"])` 之后、`if __name__ == "__main__":` 之前）插入三个测试方法：

```python
    def test_summary_counts_never_run(self):
        """从未运行的账户：两个成交计数字段为 0，latest_date 为 None。"""
        from app.paper.service import PaperService

        account = self._create_account()
        summary = PaperService().get_account(account["id"])["summary"]
        self.assertEqual(summary["today_trade_count"], 0)
        self.assertEqual(summary["latest_trade_count"], 0)
        self.assertIsNone(summary["latest_date"])

    def test_summary_today_trade_count(self):
        """今天已有成交/净值：latest_date == 今天，两字段均等于当日成交笔数。"""
        import uuid
        from datetime import date as _date

        from app.paper.db import paper_transaction
        from app.paper.service import PaperService

        account = self._create_account()
        today = _date.today().isoformat()
        with paper_transaction() as db:
            db.execute(
                """INSERT INTO paper_trades
                   (id, account_id, trade_date, order_book_id, side, quantity,
                    price, amount, fee, created_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (uuid.uuid4().hex, account["id"], today, "510300.XSHG", "buy",
                 100, 4.0, 400.0, 5.0, f"{today}T15:30:00"))
            db.execute(
                """INSERT INTO paper_equity
                   (account_id, trade_date, cash, market_value, total_value,
                    return_pct, benchmark_close)
                   VALUES (?,?,?,?,?,?,?)""",
                (account["id"], today, 99000.0, 400.0, 99400.0, -0.6, 3900.0))

        summary = PaperService().get_account(account["id"])["summary"]
        self.assertEqual(summary["latest_date"], today)
        self.assertEqual(summary["today_trade_count"], 1)
        self.assertEqual(summary["latest_trade_count"], 1)

    def test_summary_counts_after_catchup_run(self):
        """补跑完成后：latest_trade_count=最后模拟日成交笔数；合成行情在过去 → 今日为 0。"""
        from app.paper.engine import PaperEngine
        from app.paper.service import PaperService

        account = self._create_account()
        account_id = account["id"]
        em, sina = self._patched_fetchers()
        with em, sina:
            engine = PaperEngine()
            result = engine.run_account(account_id, target_date="2026-01-16",
                                        mode="manual")
        self.assertEqual(result["status"], "success", msg=result.get("message"))

        service = PaperService()
        summary = service.get_account(account_id)["summary"]
        self.assertEqual(summary["latest_date"], "2026-01-16")
        trades = service.get_trades(account_id, limit=200)
        n_last_day = sum(1 for t in trades if t["trade_date"] == "2026-01-16")
        self.assertGreater(n_last_day, 0)  # 01-16 偶数日 → 卖出有成交
        self.assertEqual(summary["latest_trade_count"], n_last_day)
        # 合成行情日期（2026-01）均早于今天 → 今日成交为 0
        self.assertEqual(summary["today_trade_count"], 0)
```

- [ ] **Step 2: 运行测试，确认失败**

Run: `cd /Users/halo/workspace/legacy-app/backtest && .venv/bin/python -m unittest tests.test_paper_trading.EngineIntegrationTestCase.test_summary_counts_never_run tests.test_paper_trading.EngineIntegrationTestCase.test_summary_today_trade_count tests.test_paper_trading.EngineIntegrationTestCase.test_summary_counts_after_catchup_run -v`

Expected: 3 个测试全部 ERROR/FAIL，原因是 `KeyError: 'today_trade_count'`（字段尚不存在）。

- [ ] **Step 3: 实现 — service.py**

3a. 修改 import（行 14）：

```python
# 旧
from datetime import datetime
# 新
from datetime import date, datetime
```

3b. 将 `_account_summary` 方法整体替换为（新增 `today_trade_count`/`latest_trade_count` 字段与一条聚合查询；`latest_date` 为 None 时第二参数回填 today，静态 SQL 无需动态占位符）：

```python
    def _account_summary(self, account_id: str) -> dict:
        """账户概览：最新净值、累计收益、持仓数、累计费用、最近一次运行、
        当日与最近模拟日成交笔数。"""
        summary = {
            "latest_date": None,
            "total_value": None,
            "cash": None,
            "market_value": None,
            "return_pct": None,
            "position_count": 0,
            "total_fee": 0.0,
            "trade_count": 0,
            "today_trade_count": 0,
            "latest_trade_count": 0,
            "last_run_status": None,
            "last_run_date": None,
            "last_run_message": None,
            "running": False,
        }
        today = date.today().isoformat()
        with self._tx() as db:
            eq = db.fetchone(
                """SELECT * FROM paper_equity WHERE account_id = ?
                   ORDER BY trade_date DESC LIMIT 1""", (account_id,))
            pos = db.fetchone(
                """SELECT COUNT(*) AS n FROM paper_positions
                   WHERE account_id = ? AND quantity > 0""", (account_id,))
            fee = db.fetchone(
                """SELECT COALESCE(SUM(fee), 0) AS s, COUNT(*) AS n
                   FROM paper_trades WHERE account_id = ?""", (account_id,))
            run = db.fetchone(
                """SELECT status, run_date, message, started_at FROM paper_runs
                   WHERE account_id = ? ORDER BY started_at DESC LIMIT 1""",
                (account_id,))
            latest_date = eq["trade_date"] if eq else None
            # 当日 + 最近模拟日成交笔数一次聚合（两日期相同时参数去重无副作用）
            tc_rows = db.fetchall(
                """SELECT trade_date, COUNT(*) AS n FROM paper_trades
                   WHERE account_id = ? AND (trade_date = ? OR trade_date = ?)
                   GROUP BY trade_date""",
                (account_id, today, latest_date or today))
        if eq:
            summary.update({
                "latest_date": eq["trade_date"],
                "total_value": eq["total_value"],
                "cash": eq["cash"],
                "market_value": eq["market_value"],
                "return_pct": eq["return_pct"],
            })
        if pos:
            summary["position_count"] = int(pos["n"] or 0)
        if fee:
            summary["total_fee"] = float(fee["s"] or 0.0)
            summary["trade_count"] = int(fee["n"] or 0)
        for r in tc_rows or []:
            if r["trade_date"] == today:
                summary["today_trade_count"] = int(r["n"] or 0)
            if latest_date and r["trade_date"] == latest_date:
                summary["latest_trade_count"] = int(r["n"] or 0)
        if run:
            summary["last_run_status"] = run["status"]
            summary["last_run_date"] = run["run_date"]
            summary["last_run_message"] = (run["message"] or "")[:300]
            summary["running"] = run["status"] == "running"
        return summary
```

- [ ] **Step 4: 运行新测试 + 全量回归**

Run: `cd /Users/halo/workspace/legacy-app/backtest && .venv/bin/python -m unittest tests.test_paper_trading -v`

Expected: 全部 PASS（原有 20 个 + 新增 3 个）。

- [ ] **Step 5: Commit**

```bash
cd /Users/halo/workspace/legacy-app
git add backtest/app/paper/service.py backtest/tests/test_paper_trading.py
git commit -m "$(cat <<'EOF'
feat(paper): summary 增加当日/最近模拟日成交笔数字段

Co-Authored-By: Claude Code <noreply@anthropic.com>
EOF
)"
```

---

### Task 2: 前端 — 两列 + 排序 + 筛选

**Files:**
- Modify: `frontend/src/pages/PaperTrading.vue`（template：actions-section 行 9-16、empty-state 行 23-26、thead 行 31-42、tbody 行 45-89；script：data 行 188-204、methods；style：`.ret-pos/.ret-neg` 行 567-568 之后、`.table` 行 482-486）

- [ ] **Step 1: template 修改**

1a. actions-section 在「刷新」按钮前插入筛选复选框（行 9-11 处）：

```html
        <div class="actions-section">
          <label class="filter-check">
            <input type="checkbox" v-model="onlyToday"> 只看今日有交易
          </label>
          <button class="btn btn-secondary" :disabled="loading" @click="fetchList(false)">
```

1b. empty-state：在「还没有模拟实盘账户…」的 `<div v-else-if="!accounts.length">…</div>`（行 24-26）之后、`<div v-else class="table-scroll">` 之前插入：

```html
        <div v-else-if="!visibleAccounts.length" class="empty-state">
          今日没有账户产生成交。
        </div>
```

1c. thead：在 `<th class="num-col">持仓</th>`（行 38）之后插入两个表头：

```html
                <th class="num-col sortable" @click="toggleSort"
                    title="点击切换排序：降序 → 升序 → 默认">
                  当日成交<span v-if="sortDir">{{ sortDir === 'desc' ? ' ▼' : ' ▲' }}</span>
                </th>
                <th class="num-col">最近模拟日成交</th>
```

1d. tbody：`<tr v-for="acct in accounts" :key="acct.id">`（行 45）改为：

```html
              <tr v-for="acct in visibleAccounts" :key="acct.id">
```

1e. 在持仓单元格 `<td class="num-col">{{ acct.summary ? acct.summary.position_count : 0 }}</td>`（行 67）之后插入两个数据单元格：

```html
                <td class="num-col">
                  <span v-if="todayCount(acct) > 0" class="trade-badge">{{ todayCount(acct) }}</span>
                  <span v-else>0</span>
                </td>
                <td class="num-col">
                  <span v-if="acct.summary && acct.summary.latest_date != null">
                    {{ acct.summary.latest_trade_count != null ? acct.summary.latest_trade_count : 0 }}
                  </span>
                  <span v-else>—</span>
                </td>
```

- [ ] **Step 2: script 修改**

2a. data() 返回对象中（`form: this.defaultForm()` 之前或之后均可）追加：

```js
      onlyToday: false,
      sortDir: '',
```

2b. 在 `beforeUnmount()` 与 `methods` 之间插入 computed：

```js
  computed: {
    visibleAccounts() {
      let list = this.accounts;
      if (this.onlyToday) {
        list = list.filter((a) => a.summary && (a.summary.today_trade_count || 0) > 0);
      }
      if (this.sortDir) {
        list = [...list].sort((a, b) => {
          const av = (a.summary && a.summary.today_trade_count) || 0;
          const bv = (b.summary && b.summary.today_trade_count) || 0;
          return this.sortDir === 'desc' ? bv - av : av - bv;
        });
      }
      return list;
    },
  },
```

2c. methods 中（`retClass(v)` 之后）追加：

```js
    toggleSort() {
      if (this.sortDir === '') this.sortDir = 'desc';
      else if (this.sortDir === 'desc') this.sortDir = 'asc';
      else this.sortDir = '';
    },
    todayCount(acct) {
      return (acct.summary && acct.summary.today_trade_count) || 0;
    },
```

- [ ] **Step 3: style 修改**

3a. `.table` 的 `min-width: 980px;` 改为 `min-width: 1100px;`（12 列）。

3b. 在 `.ret-pos { … } / .ret-neg { … }` 两行（行 567-568）之后插入：

```css
.trade-badge {
  display: inline-block;
  padding: 1px 8px;
  border-radius: 10px;
  font-size: 11px;
  font-weight: 600;
  background: #e3f2fd;
  color: #1565c0;
  border: 1px solid #90caf9;
}

.sortable {
  cursor: pointer;
  user-select: none;
}

.sortable:hover {
  color: #1976d2;
}

.filter-check {
  display: flex;
  align-items: center;
  gap: 4px;
  font-size: 12px;
  color: #333;
  cursor: pointer;
  white-space: nowrap;
}
```

- [ ] **Step 4: 手动验证（vite/vue-cli HMR 自动生效）**

打开 http://localhost:8080/paper（已登录会话），确认：
1. 「持仓」后出现「当日成交」「最近模拟日成交」两列；后端未重启时新字段缺失 → 当日成交显示 `0`、最近模拟日成交按 `latest_date` 有无显示数字或 `—`（前端有 `|| 0` / `!= null` 兜底，不报错）
2. 点击「当日成交」表头：▼ 降序 → ▲ 升序 → 无指示（恢复默认），列表顺序随之变化
3. 勾选「只看今日有交易」：当前所有账户 today_trade_count 均为 0（或字段缺失）→ 列表显示「今日没有账户产生成交。」；取消勾选恢复
4. 浏览器控制台无 Vue 警告/报错

- [ ] **Step 5: Commit**

```bash
cd /Users/halo/workspace/legacy-app
git add frontend/src/pages/PaperTrading.vue
git commit -m "$(cat <<'EOF'
feat(paper-web): 列表新增当日/最近模拟日成交列 + 排序 + 筛选

Co-Authored-By: Claude Code <noreply@anthropic.com>
EOF
)"
```

---

### Task 3: 前端 — 展开行成交明细

**Files:**
- Modify: `frontend/src/pages/PaperTrading.vue`（template：tbody 行结构、账户单元格；script：import、data、methods；style：文件末尾 `</style>` 前追加；复用 `frontend/src/api/paper.js` 已有的 `getTrades`）

- [ ] **Step 1: template 修改**

1a. 把 Task 2 后的 `<tr v-for="acct in visibleAccounts" :key="acct.id"> … </tr>` 整体改为 `<template v-for>` 包裹的两个 `<tr>`（主行 + 明细行）。主行 `<tr>` 去掉 v-for/key（移到 template 上），**原有 12 个单元格原样保留**（账户、策略、状态、初始资金、总资产、累计收益、持仓、当日成交、最近模拟日成交、最后模拟日、最近运行、操作；其中账户单元格按 1b 修改），仅在关闭的主行 `</tr>` 之后追加明细行：

```html
              <template v-for="acct in visibleAccounts" :key="acct.id">
                <tr>
                  <!-- …原有全部单元格保持不变，仅账户单元格按 1b 修改… -->
                </tr>
                <tr v-if="expanded[acct.id]" class="detail-row">
                  <td colspan="12">
                    <div class="detail-panel">
                      <div class="detail-title">
                        {{ acct.summary.latest_date }} 成交
                        <template v-if="tradeDetails[acct.id] && tradeDetails[acct.id].trades && tradeDetails[acct.id].trades.length">
                          （{{ tradeDetails[acct.id].trades.length }} 笔）
                        </template>
                      </div>
                      <div v-if="!tradeDetails[acct.id] || tradeDetails[acct.id].loading"
                           class="detail-hint">加载中...</div>
                      <div v-else-if="tradeDetails[acct.id].error" class="detail-hint detail-error">
                        {{ tradeDetails[acct.id].error }}
                        <button class="btn btn-mini" @click="loadTrades(acct)">重试</button>
                      </div>
                      <div v-else-if="!tradeDetails[acct.id].trades.length" class="detail-hint">
                        当日无成交
                      </div>
                      <table v-else class="table detail-table">
                        <thead>
                          <tr>
                            <th>方向</th>
                            <th>代码</th>
                            <th class="num-col">数量</th>
                            <th class="num-col">成交价</th>
                            <th class="num-col">金额</th>
                            <th class="num-col">费用</th>
                          </tr>
                        </thead>
                        <tbody>
                          <tr v-for="t in tradeDetails[acct.id].trades" :key="t.id">
                            <td>
                              <span class="side-badge" :class="t.side">
                                {{ t.side === 'buy' ? '买入' : '卖出' }}
                              </span>
                            </td>
                            <td><code class="code-chip">{{ t.order_book_id }}</code></td>
                            <td class="num-col">{{ t.quantity }}</td>
                            <td class="num-col">{{ formatPrice(t.price) }}</td>
                            <td class="num-col">{{ formatMoney(t.amount) }}</td>
                            <td class="num-col">{{ formatMoney(t.fee) }}</td>
                          </tr>
                        </tbody>
                      </table>
                    </div>
                  </td>
                </tr>
              </template>
```

1b. 账户单元格（原 `<td>` 内只有 router-link）改为带展开按钮：

```html
                <td>
                  <button class="expand-btn" :disabled="!canExpand(acct)"
                          :title="canExpand(acct) ? '展开最近模拟日成交' : '账户尚未运行'"
                          @click="toggleExpand(acct)">
                    {{ expanded[acct.id] ? '▾' : '▸' }}
                  </button>
                  <router-link :to="`/paper/${acct.id}`" class="link">
                    {{ acct.name }}
                  </router-link>
                </td>
```

- [ ] **Step 2: script 修改**

2a. import 追加 `getTrades`：

```js
import {
  listAccounts, createAccount, deleteAccount,
  pauseAccount, resumeAccount, runAccount, getTrades
} from '@/api/paper';
```

2b. data() 追加（Vue 3 Proxy 响应式，直接增删键即可触发的更新）：

```js
      expanded: {},
      tradeDetails: {},
```

2c. methods 中（Task 2 追加的 `todayCount` 之后）追加：

```js
    canExpand(acct) {
      return !!(acct.summary && acct.summary.latest_date);
    },
    toggleExpand(acct) {
      const id = acct.id;
      if (this.expanded[id]) {
        delete this.expanded[id];
        return;
      }
      this.expanded[id] = true;
      this.loadTrades(acct);
    },
    async loadTrades(acct) {
      const id = acct.id;
      const day = acct.summary && acct.summary.latest_date;
      if (!day) return;
      this.tradeDetails[id] = { loading: true, error: '', trades: [] };
      try {
        const res = await getTrades(id, { start: day, end: day, limit: 200 });
        this.tradeDetails[id] = { loading: false, error: '', trades: res.trades || [] };
      } catch (e) {
        this.tradeDetails[id] = {
          loading: false,
          error: this.extractError(e, '成交明细加载失败'),
          trades: [],
        };
      }
    },
    formatPrice(v) {
      if (v == null) return '—';
      return Number(v).toFixed(4);
    },
```

- [ ] **Step 3: style 修改**

在 `</style>` 前追加（`.detail-table` 覆盖 `.table` 的 min-width/sticky 表头——两者优先级相同、后者居前生效）：

```css
.expand-btn {
  border: none;
  background: none;
  cursor: pointer;
  font-size: 11px;
  color: #666;
  padding: 0 4px 0 0;
}

.expand-btn:disabled {
  color: #ccc;
  cursor: not-allowed;
}

.detail-row > td {
  background: #fafbfc;
  padding: 8px 12px 10px 36px;
}

.detail-title {
  font-size: 12px;
  font-weight: 600;
  color: #333;
  margin-bottom: 6px;
}

.detail-hint {
  font-size: 12px;
  color: #888;
  padding: 4px 0;
}

.detail-error {
  color: #c62828;
}

.detail-table {
  min-width: 0;
  width: auto;
}

.detail-table th {
  position: static;
  background: #fff;
}

.detail-table th,
.detail-table td {
  padding: 4px 12px;
  border-bottom: 1px solid #eee;
}

.side-badge {
  display: inline-block;
  padding: 1px 8px;
  border-radius: 2px;
  font-size: 11px;
}

.side-badge.buy {
  background: #ffebee;
  color: #c62828;
  border: 1px solid #ef9a9a;
}

.side-badge.sell {
  background: #e8f5e9;
  color: #2e7d32;
  border: 1px solid #a5d6a7;
}
```

- [ ] **Step 4: 手动验证（HMR 自动生效）**

打开 http://localhost:8080/paper，确认：
1. 账户名前出现 ▸ 按钮；点击展开 → 短暂「加载中...」后显示明细，标题为「2026-11-30 成交（N 笔）」（当前各账户最近模拟日均为 2026-11-30；11-30 全库共 4 笔成交，分属不同账户——有的账户显示 N 笔明细、有的显示「当日无成交」，均为正常）
2. 明细表：买入红色徽章/卖出绿色徽章、代码 chip、数量/成交价(4位小数)/金额/费用右对齐
3. 再次点击 ▾ 收起；重新展开会重新拉取
4. 多行可同时展开，互不影响
5. 列表 5s 轮询期间（如有账户运行中）展开状态保持，明细不自动刷新（预期行为）
6. 浏览器控制台无报错

- [ ] **Step 5: Commit**

```bash
cd /Users/halo/workspace/legacy-app
git add frontend/src/pages/PaperTrading.vue
git commit -m "$(cat <<'EOF'
feat(paper-web): 账户列表展开行查看最近模拟日成交明细

Co-Authored-By: Claude Code <noreply@anthropic.com>
EOF
)"
```

---

### Task 4: 后端重启 + 端到端验证 + CHANGELOG

**Files:**
- Modify: `CHANGELOG.md`（[Unreleased] → 模拟实盘 block，`- **REST API**：/api/paper/*…` 行之后）

- [ ] **Step 1: 征得用户同意后重启 gunicorn**

**必须先问用户**（AGENTS.md：不得擅自重启服务进程；重启会中断正在跑的回测/模拟任务）。确认后执行：

```bash
cd /Users/halo/workspace/legacy-app/backtest && ./restart.sh
```

（restart.sh 会读 `.env.wsgi`、按 `.gunicorn/gunicorn.pid` 杀旧进程并拉起新进程；启动后 `init_paper_scheduler` 自动重注册 15:30 cron。）

验证进程存活：`sleep 3 && curl -s -o /dev/null -w "%{http_code}" http://127.0.0.1:54321/api/paper/accounts`——返回任意 HTTP 状态码（接口有 @auth_required，未登录一般 401）即说明服务已监听；返回 `000`/连接失败说明没起来。

- [ ] **Step 2: 浏览器验证新字段生效**

打开 http://localhost:8080/paper（DevTools → Network → `accounts` 请求）：响应中每个账户 `summary` 应包含 `today_trade_count` 与 `latest_trade_count` 两个整数字段。列表「当日成交」列在 15:30 每日运行前应为 0。

- [ ] **Step 3:（可选）15:30 前用演示数据验证徽章/筛选**

仅当验证发生在今天 15:30 每日运行之前、且想立即看到徽章高亮时执行。挑一个 running 账户 ID（`sqlite3 .local_storage/paper.sqlite3 "SELECT id, name FROM paper_accounts WHERE status='running' LIMIT 1;"`），插入一条今日成交：

```bash
sqlite3 /Users/halo/workspace/legacy-app/backtest/.local_storage/paper.sqlite3 \
  "INSERT INTO paper_trades (id, account_id, trade_date, order_book_id, side, quantity, price, amount, fee, created_at) \
   VALUES ('demo_today_check', '<ACCOUNT_ID>', date('now','localtime'), '510300.XSHG', 'buy', 100, 4.0, 400.0, 5.0, datetime('now'));"
```

浏览器刷新列表 → 该账户「当日成交」显示蓝色徽章 `1`；勾选「只看今日有交易」→ 只剩该账户。**验证完立即清理**：

```bash
sqlite3 /Users/halo/workspace/legacy-app/backtest/.local_storage/paper.sqlite3 \
  "DELETE FROM paper_trades WHERE id = 'demo_today_check';"
```

（该演示行不影响引擎逻辑：重跑跳过判断读 `paper_accounts.last_trade_date`，不读 trades 表；清理后无残留。）

- [ ] **Step 4: 端到端检查清单（15:30 运行后做最完整验证）**

- [ ] 两列笔数与 DB 一致（抽查一个账户：`sqlite3 … "SELECT COUNT(*) FROM paper_trades WHERE account_id='<ID>' AND trade_date=date('now','localtime');"` 对照列表值）
- [ ] 当日有成交的账户显示蓝色徽章
- [ ] 「当日成交」列头排序三态正常
- [ ] 「只看今日有交易」筛选正确、空结果提示正常
- [ ] 展开行显示今日（15:30 后 latest_date=今天）成交明细，买卖徽章/金额/费用正确
- [ ] 从未运行的账户（如临时新建）：成交列 0/—、展开按钮禁用

- [ ] **Step 5: CHANGELOG + commit**

在 `CHANGELOG.md` 的 `[Unreleased]` → 「模拟实盘（Paper Trading）」block 中，`- **REST API**：\`/api/paper/*\`（账户 CRUD、pause/resume/run、positions/trades/equity/runs）` 一行之后插入：

```markdown
- **列表成交可见性**：账户列表新增「当日成交」「最近模拟日成交」两列（当日有交易蓝色徽章高亮），支持按当日成交排序与「只看今日有交易」筛选；行内 ▸ 展开懒加载最近模拟日成交明细（复用 trades API，含加载/失败重试/无成交状态）
```

```bash
cd /Users/halo/workspace/legacy-app
git add CHANGELOG.md
git commit -m "$(cat <<'EOF'
docs(changelog): 模拟实盘列表成交可见性

Co-Authored-By: Claude Code <noreply@anthropic.com>
EOF
)"
```

---

## 验收标准（对照 spec）

1. `GET /api/paper/accounts` 每个账户 `summary` 含 `today_trade_count` / `latest_trade_count`，数值与 `paper_trades` 实际一致（含 latest_date=None、latest_date==today 两种边界）——Task 1 三个单测覆盖
2. 列表页两列 + 徽章高亮 + 排序三态 + 筛选开关 + 空提示——Task 2
3. 展开行懒加载最近模拟日成交明细，含加载/失败重试/无成交三态，多行独立，未运行账户禁用——Task 3
4. 后端重启后字段生效、15:30 cron 正常注册——Task 4
5. 不改动详情页、不新增后端接口、明细不随轮询自动刷新（spec 非目标）