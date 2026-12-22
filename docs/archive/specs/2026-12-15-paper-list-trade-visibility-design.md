# 模拟实盘列表「当日成交」可见性设计

- 日期：2026-12-15
- 状态：设计已确认，待 spec 评审

## 背景

模拟实盘列表页（`frontend/src/pages/PaperTrading.vue`）目前没有任何成交相关的列：
无论某个账户当天有没有交易、交易几笔，列表显示都一样，只能逐个点进账户详情页查看。
策略账户已有 9 个且会继续增加，每日人工排查成本高。

## 目标

- 列表上直接看出哪些账户「今天」有交易、各几笔
- 不点进详情页，即可展开查看该账户最近模拟日的成交明细
- 提供「只看今日有交易」筛选，以及按今日成交笔数排序

## 非目标（YAGNI）

- 不改详情页 `PaperAccountDetail.vue`
- 展开行明细不随轮询自动刷新
- 不做全列通用排序（仅「当日成交」一列可排序）
- 不新增后端接口（复用现有 `/trades?start=&end=`）

## 方案选择

- **A（采用）扩展现有 `_account_summary`**：每账户 summary 增加一次分组聚合查询，
  返回两个新计数字段。列表一次请求拿全数据，API 结构不变。
  代价是每账户多一条查询——`list_accounts` 本就是每账户一条 summary 的模式，当前规模无感。
- **B（否决）`list_accounts` 一次性批量聚合**：「今天」是固定值、「最新模拟日」是每账户变量，
  SQL 需 join equity 表，复杂度上升而收益在几十个账户规模下可忽略。
- **C（否决）前端逐账户调 `/trades` 自行统计**：每次刷新 N 个请求，排除。

## 详细设计

### 1. 后端：summary 新增两个字段（`backtest/app/paper/service.py`）

`_account_summary(account_id)` 返回的 dict 新增：

- `today_trade_count: int` —— `trade_date` = 服务器当天（本地日期，YYYY-MM-DD）的成交笔数
- `latest_trade_count: int` —— `trade_date` = `latest_date`（「最后模拟日」列所示日期，
  取自 `paper_equity` 最新行）的成交笔数

实现：在现有 `self._tx()` 块内追加一条分组聚合查询：

```sql
SELECT trade_date, COUNT(*) AS n FROM paper_trades
WHERE account_id = ? AND trade_date IN (?, ?) GROUP BY trade_date
```

参数为 `(account_id, today, latest_date)`；`latest_date` 为 `None`（从未运行）时只按
`today` 查询。按返回的 `trade_date` 映射到两个字段，缺失即 0。

- API 路由与响应结构不变：`/api/paper/accounts` 每个账户的 `summary` 多两个字段
- `trade_date` 为 TEXT 'YYYY-MM-DD'，与 `date.today().isoformat()` 直接可比

### 2. 前端列表（`PaperTrading.vue`）

新增列（插在「持仓」之后，两列相邻）：

- **当日成交**（num-col）：显示笔数；>0 时蓝色徽章高亮（新增 `.trade-badge` 样式：
  底 #e3f2fd / 字 #1565c0 / 边 #90caf9，沿用 `status-badge` 形态）。
  不用红绿色，避免与收益涨跌色冲突
- **最近模拟日成交**（num-col）：普通数字；`latest_date` 为 null 时显示 `—`

排序：

- 点击「当日成交」列头三态循环：降序 → 升序 → 默认（API 的 created_at 倒序）
- 列头显示 ▲/▼ 指示；仅此一列可排序

筛选：

- 页头 actions 区加「只看今日有交易」复选框
- 勾选后列表仅显示 `today_trade_count > 0` 的账户（纯前端 computed 过滤，无额外请求）
- 过滤结果为空时显示提示「今日没有账户产生成交」

### 3. 展开行成交明细

- 账户列加 ▸/▾ 展开按钮；`latest_date` 为 null（从未运行）时禁用
- 允许多行同时展开，展开状态按账户 id 管理
- 展开时懒加载：`getTrades(id, { start: latest_date, end: latest_date, limit: 200 })`
- 明细行插在该账户行下方（colspan 覆盖全部列），包含：
  - 标题：「YYYY-MM-DD 成交（N 笔）」——即该账户最近模拟日；15:30 每日运行后即等于今天
  - 内嵌表格：买/卖（复用详情页 `.side-badge` 的 buy/sell 配色）、标的、数量、价格、金额、费用
  - 三种状态：加载中 / 加载失败（带重试按钮）/ 当日无成交
- 展开的明细不随列表 5s 轮询自动刷新；收起再展开会重新拉取

### 4. 语义与边界情况

- 「当天」= 服务器本地日期。非交易日（周末/节假日）或 15:30 每日运行之前，
  `today_trade_count` 为 0，属预期
- 从未运行的账户：「当日成交」显示 0，「最近模拟日成交」显示 `—`，展开按钮禁用
- 最近模拟日跑了但未成交：`latest_trade_count` = 0，展开显示「当日无成交」
- 轮询刷新列表时展开状态保留（按 id keyed），明细数据仍是展开时的快照

### 5. 测试

- `backtest/tests/test_paper_trading.py` 补用例（沿用现有 catchup run 测试模式）：
  - 运行完成后 `summary.today_trade_count` 等于 trade_date=今天 的实际成交笔数
  - `summary.latest_trade_count` 等于 latest_date 当天的实际成交笔数
  - 从未运行的账户两字段均为 0
- 前端无测试设施，手动验证（vite 热更新）：新列、徽章、排序三态、筛选、
  展开懒加载与三种状态

### 6. 生效方式

- 前端 :8080 dev server 热更新，即时生效
- 后端 gunicorn（:54321，本地进程）需重启才能加载新代码——重启前先与用户确认，不擅自操作
- 无 Docker、无依赖变更