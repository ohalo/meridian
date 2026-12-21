# 统一报告（三源 payload + 分节端点）

把批量回测（batch）、回测工作台（job）、模拟实盘（paper）三种产物归一到同一
报告契约：后端 `app/report/sources.py` 解析统一 payload，`app/api/report_api.py`
（前缀 `/api/reports`）挂报告库列表与归因/组合工作室/验证统计/运行卡片/K 线
回源五个分节端点；前端有报告库列表页（`/reports`，`ReportLibrary.vue`）与
报告页（`RunReport.vue`）tab 化消费（仪表盘/图表/K线/绩效/交易/持仓/归因/
组合工作室/验证/代码）。

## 分节端点

全部接口需要登录态（`auth_required`，缺 token → 401）。数据缺失一律
**段级 null+note、HTTP 恒 200**（缺产物不 fail 整个请求）；仅路由级错误走
非 200。响应 float 出 API 时递归舍入 6 位（段函数内部保持全精度）。

| 方法 | 路径 | 参数 | 响应（200） | 非 200 |
| --- | --- | --- | --- | --- |
| GET | `/api/reports/<source>/<obj_id>/attribution` | 无 | `{ok, source, id, factor, cumulative, brinson}` | 404（见下） |
| GET | `/api/reports/<source>/<obj_id>/studio` | 无 | `{ok, source, id, risk_xray, rebalance_notes}` | 404 |
| GET | `/api/reports/<source>/<obj_id>/validation` | `seed`（可选 int，0..4294967295，缺省 20261215） | `{ok, source, id, seed, monte_carlo, bootstrap, walk_forward, notes}` | 400（seed 非法）/ 404 |
| GET | `/api/reports/<source>/<obj_id>/card` | 无 | `{ok, source, id, card}`（见「运行卡片」） | 404 |
| GET | `/api/reports/<source>/<obj_id>/ohlcv` | `symbol`（可选，缺省取 trades 首个带代码成交标的） | `{ok, source, id, symbol, bars, marks, note}`（见「K 线回源」） | 404 |

- `source ∈ {batch, job, paper}`；`obj_id` 分别为 batch run id / 工作台
  job id / paper 账户 id。
- **404 契约**：未知 source、记录不存在、job 存储根未配置（解析层
  `LookupError` 单一收敛）→ `{"ok": false, "error": "<原因>"}`。
- **400 契约**：`seed` 非整数或超出 0..2³²−1 → `{"ok": false, "error": ...}`
  （客户端输入错误与数据降级分离——数据问题仍 200）。

### 段语义

| 段 | 计算 | 降级（null+note）场景 |
| --- | --- | --- |
| `factor` | nav/benchmark_nav 差分推日收益 → OLS beta/alpha + 滚动窗（60） | 对齐观测 < 10 天（含无基准）/ 基准收益近似常数（方差低于下限，beta 不可识别） |
| `cumulative` | 策略/基准财富曲线 + 超额（active） | 无可用收益对齐点 |
| `brinson` | `capabilities.positions` 真 → 持仓 mv 环比推收益 + 行业映射（东财板块口径，`jq_local_data` industry 表，非严格申万 L1），单期三因子（配置/选择/交互）可加；行业权重取窗口末日持仓 | positions False → 「该 run 无每日持仓产物，重跑后可用」；推不出收益（单日窗等）→ 「持仓权重不足以推收益」 |
| `risk_xray` | positions（权重×市值）→ 集中度（HHI/有效持仓数）、波动、回撤段、CVaR95、分散比、相关性 | 同上 null+note；缺 mv 时收益推导演段段内各自降级 |
| `rebalance_notes` | target_positions 非空 → 逐日「实际≠目标」差异（执行证据替代） | 本期 target_positions 恒空 → 「目标权重即将随引擎升级可用」 |
| `monte_carlo` / `bootstrap` / `walk_forward` | nav 重排 MC（1000 次）/ 重采样 bootstrap（2000 次，95% CI）/ walk-forward（5 段），固定种子可复现（缺省 seed=20261215，夏普 √252 年化） | nav 有效点 < 30 或含非有限/非正值，或任一日收益经浮点舍入恰为 -100%（财富塌缩）→ 三段一律 null+note |

## 报告库列表（GET /api/reports，根路径）

三源聚合列表（`app/report/aggregate.py list_reports`）——blueprint 根路径与
段点共存（精确匹配，无路由冲突）；同样 `auth_required`（缺 token → 401）。

| 参数 | 缺省 | 契约 |
| --- | --- | --- |
| `source` | 空 = 三源全部 | `batch`/`job`/`paper`；非法值 → 400 |
| `q` | 不过滤 | 对 `name`/`strategy_name` 大小写不敏感子串 |
| `limit` | 20（`DEFAULT_LIMIT`） | 非整数 → 400；钳 1..100（`MAX_LIMIT`），回显钳制后值 |
| `offset` | 0 | 非整数 → 400；钳 ≥0；超 total → items 空、total 原值 |

出参 `{ok, items, total, limit, offset}`——`total` 为过滤后总条数；items 过
`_json_finite`（值可 null，绝不 NaN/Inf）+ 递归舍入 6 位（段点同式）。三源
各自读取后内存合并，`created_at` 倒序（tie-break `report_key` 倒序）。

条目 schema（三源统一）::

    {report_key: "source:id", source, id, name, strategy_name, status,
     metrics: dict, period: [start, end], benchmark, created_at}

| 源 | 计入状态 | metrics 键 | 指标口径 | created_at |
| --- | --- | --- | --- | --- |
| batch | success / no_trade | `total_return`、`sharpe` | `batch_runs` 行数字列（行值优先，不重算） | finished_at ‖ started_at |
| job | FINISHED（索引 status 缺失/过期时 status.json 兜底） | `total_return`、`sharpe` | `extracted.json` summary（复数键 total_returns 归一 total_return） | index.created_at ‖ job_meta.created_at |
| paper | running / paused | `return_pct` | 最新 `paper_equity` 行 return_pct | 账户创建时间 |

**指标单位口径**（前端展示分派，`frontend/src/lib/returnUnits.js`）：batch/job
收益为**分数**（0.2706 = 27.06%，展示 ×100）；paper `return_pct` 引擎入库前
已 ×100、为**百分点**（开账户起累计语义），直显——再乘 100 即单位事故。

名称链路：batch 双源 LEFT JOIN 回退（COALESCE(语料名, 登记名, strategy_id)）；
job/paper 策略名经统一登记表反查（batch 库 `strategies`，job 按
ref_type=workspace_file+ref_id、paper 按 id=strategy_uuid），无名回退
strategy_uuid/strategy_id/job_id。单源库表缺失（旧库该功能未启动）→ 该源
置空（warning 日志）、其它源正常；其它异常原样重抛。

前端报告库页 `/reports`（`pages/ReportLibrary.vue`，顶部导航「报告库」）：
source 过滤 tab（与 URL query 同步、刷新保持）+ 搜索框（q）+ 分页
（PAGE_SIZE=20 → limit/offset，page 钳 1..pageCount、越界自动回末页）；
表格列 = 来源徽章/名称/策略/状态徽章/区间/收益/夏普/创建时间/操作，收益
胶囊经 `returnToPctPoints` 按源分派（单位口径见上），「打开完整报告」跳
`/reports/:source/:id`。

## 运行卡片（GET /<source>/<obj_id>/card）

运行可复现性摘要（`app/report/run_card.py`）：`collect_card_input` 服务层
组装（DB/文件读取、sha 现算）→ `build_run_card` 纯函数分组。缺数据组内
降级 null/空数组+note，HTTP 恒 200；LookupError（未知 source/记录不存在）
→ 404。

```
card = {
  run: {source, status, period, benchmark, cash, run_seconds},
  strategy: {name, engine, origin},           # 登记表缺失 → null+note
  reproducibility: {strategy_sha256, bundle}, # sha 缺失 → null+note
  warnings: [str],                            # 扫描/近似/失败记录
  artifacts: [str],                           # extracted.json 顶层键名
}
```

- **warnings**（按源）：batch = 扫描不支持项（`batch_strategies.reasons`）+
  文章头尾剥离记录（features.strip_warning）+ failed run 的 error_message
  首行截断；paper = price_mode 近似固定文案（收盘价/开盘价两条）；job =
  无独立扫描记录，failed 时挂 status.json error——dict 取 `message` 键，
  非 dict/缺 message 回退 str（repr 不进卡片）。
- **sha256 口径**：`strategy_versions` 命中（active_version>0）取行 sha256
  列；否则 workspace/语料源文件现算；job 源优先 `job_meta.code_sha256`
  （提交时刻快照），空则回退文件现算。bundle 固定文案「月度包（见数据
  管理）」。
- **失败信息截断**：单行摘要仅首行且 ≤200 字符（`_first_line`，超限追加
  「…」）——完整 traceback 留库/日志。
- 当前**无前端消费**：API 层端点，报告页暂未渲染卡片。

## K 线回源（GET /<source>/<obj_id>/ohlcv）与 K 线 tab

K 线买卖点回源（`app/report/ohlcv.py`）：`resolve_report_payload` →
period（run 区间）× symbol（`?symbol=` 缺省取 trades 首个带代码成交标的）
→ `fetch_daily_bars` **三级回源（命中即停、逐级降级**，网络/缺表/缺文件
都不 500）：① paper 库 `paper_bar_cache` → ② market_data 库 `dbbardata`
（vnpy 日线表，symbol 双候选：原样 obid + plain_code 六位码）→ ③ rqalpha
bundle h5（复用 `jq_replay._bundle_bars`）。

响应 `{ok, source, id, symbol, bars, marks, note}`：

- `bars`：`{date, open, high, low, close, volume, amount}` 按日期升序、
  同日去重保留首条（amount 可为 null）；
- `marks`：**逐笔平铺**数组 `{date, order_book_id, side, price, quantity}`
  ——同日多笔不合并（渲染方自行按日期分组挂载）；side 归一小写（rqalpha
  大写与 paper 小写统一）；只挂请求标的的成交（多标的账户不串点）；
- 降级（HTTP 恒 200）：无成交标的 → `symbol: null` + 「无成交标的，无法
  回源行情」；区间缺失 → 「报告区间缺失，无法确定回源日期」；三级全
  miss → 空 + 「区间内无该标的行情」；回源异常 → 「K 线回源失败」。

前端 K 线 tab（`components/report/KlineTab.vue`，常开）：激活时惰性取数
（同 section tab 激活协议）；标的下拉 = trades 首现序代码 + 外选标的
（交易/持仓表点代码 → `openKlineFor` 跳转选中）+ 响应回带；MA5/MA20/MA60
为收盘价简单均线、前端本地计算（`lib/klineMath.js`，数据不足期段留空不
连线）；买卖点标记 ▼买 = 当日 low 下方、▲卖 = 当日 high 上方，同日同向
多笔归一不互相遮蔽（tooltip 逐笔明细）；成交日期不在行情区间的未标记并
计数透出；默认视窗 60 根、可缩放。

## 统一 payload 契约（解析层，非 HTTP 端点）

`resolve_report_payload(source, obj_id)` 把三源归一（**无对应 REST 端点**，
见「已知边界」）：

```
{
  "metrics": dict,        # 数值指标摊平（键=指标名，值=数值）
  "equity": {"dates": [], "nav": [], "benchmark_nav": []},
  "trades": list,         # 成交行原样（键随源，前端 adapter pick 消费）
  "positions": list,      # 统一口径 {date, security, weight, market_value}
  "target_positions": [], # 本期恒空（目标持仓为后续任务）
  "period": [start, end],
  "benchmark": str,       # 无基准 = ""
  "capabilities": {"positions": bool, "target_positions": false},
}
```

各源取数：

| 源 | metrics | equity | positions 来源 |
| --- | --- | --- | --- |
| batch | `batch_runs` 行数字列覆盖 extracted.summary 同名键 | extracted.equity 三列原样（rqalpha 单位净值口径） | `run_dir/extracted.json` 的 `positions` 键（positions.json 产物 merge 而来，见 `docs/strategy-batch.md`） |
| job | extracted.summary 数字条目 | extracted.equity 三列原样 | extractor 不产 → 恒 `[]`（未来有产物自动生效） |
| paper | 最新 `paper_equity` 行数字条目 | nav=`total_value` 原值；benchmark_nav=`benchmark_close` 归一到基期 1.0 | `paper_positions_daily` 行映射（`{date←trade_date, security←order_book_id, weight, market_value←value}`，见 `docs/paper-trading.md`） |

`capabilities.positions` = payload positions 行非空；`target_positions` 恒
false。降级：extracted.json 缺失/坏 JSON → 对应键降级为空，不抛；仅未知
source / 记录不存在抛 `LookupError`。

## 三源 capability 矩阵

| 能力 | batch | job | paper | 原因 |
| --- | --- | --- | --- | --- |
| positions（每日持仓行） | ✅（新 run）/ ❌（存量） | ❌ | ✅（daily 账户，表启用后逐日累积） | batch 靠 positions.json 产物（jq 包装 / rqalpha recorder 双路径）；job 的 extractor 不产 positions；paper 靠 `paper_positions_daily`（仅 daily 进程内路径写，jq_replay 与盘中 runner 不写——见已知边界） |
| target_positions | ❌ | ❌ | ❌ | 本期恒空（目标持仓为后续任务），rebalance_notes 段恒 null+note |
| attribution（factor/cumulative） | ✅ | ✅ | ✅ | 只依赖 equity.nav（+benchmark） |
| attribution.brinson / studio.risk_xray | 视 positions | ❌（恒降级） | 视 positions | 持仓段依赖每日持仓行；无 → 指定文案 null+note |
| validation | ✅（nav≥30） | ✅（nav≥30） | ✅（nav≥30） | 只依赖 equity.nav |
| 前端「持仓」tab | 隐藏（客户端推导 false） | 隐藏 | 有当前持仓快照时显示 | 见已知边界：前端 capabilities 客户端推导 fail-closed |
| 前端「代码」tab | ❌ | ✅ | ❌ | 策略源码懒取仅工作台 job 有（`/strategies/<id>` 体系） |

前端 tab 开闭（`RunReport.vue`）：仪表盘/图表/K线/绩效/交易/归因/组合
工作室常开（归因与工作室的持仓段在 tab 内自降级；K 线无行情/无成交时
组件内降级为空+note）；持仓 tab 仅 `capabilities.positions` 真时出现；
验证 tab 仅 nav 非空时出现；代码 tab 仅 job 源。

## 已知边界

- **无主 payload 端点**：`/api/reports` 现有列表（GET ""）+ attribution/
  studio/validation/card/ohlcv 五个分节端点；统一 payload
  （metrics/equity/trades/positions/capabilities）仍无 REST 透出——报告页
  Hero/KPI/成交/持仓仍走各源旧端点（batch `/api/batch/runs/<id>/report`、
  job `getJob`+`getResult`、paper account/equity/trades/positions）。
- **/card 无前端消费**：运行卡片当前仅 API 层端点（报告页未渲染卡片），
  契约由单元测试钉住。
- **浏览器实盘冒烟留用户环境**：报告库页/K 线 tab/卡片端点在仓库内只做
  `npm run build` + 后端 unittest 的契约验证，浏览器实盘冒烟不在仓库内
  执行。
- **持仓行无 REST 透出**：batch 旧报告端点不透出 `extracted.positions`，
  `paper_positions_daily` 亦无直接读取端点（仅解析层消费）→ 前端
  capabilities 为**客户端推导、fail-closed**（`report.js deriveCapabilities`：
  客户端可见 ⊆ 服务端，batch/job 推导恒 false → 持仓 tab 只隐藏不误开；
  paper 由当前持仓快照 `/positions` 推导——是快照口径，非每日历史）。
  端点若透传 capabilities 键则原样优先；改取服务端 capabilities 的主
  payload 端点接线留待后续任务。
- **jq 账户与盘中账户持仓降级**：`paper_positions_daily` 仅 daily 进程内
  结算路径（`engine._persist_day`）写；jq_replay（jq 格式策略账户）与盘中
  runner（minute/tick，含 15:00 收盘结算）不写该表 → 这两类账户的持仓
  相关段（brinson/risk_xray）恒 null+note、持仓 tab 隐藏。
- **存量数据不回填**：positions.json 产物与 paper_positions_daily 都只从
  启用日起累积——历史 batch run 无持仓（重跑该 run 才能补，见
  `docs/strategy-batch.md`）；paper 老账户历史日期无持仓行（只能逐日新增）。
- **旧 paper 库未重启窗口**：`paper_positions_daily` 建表发生在
  create_app 的 `init_paper_database`——引入该表后未重启的旧库上，paper
  源解析定向收敛 LookupError（→ 404，note「重启 app 自动建表」；sqlite
  `no such table` / mariadb errno 1146 两方言，非定向错误原样重抛）；
  下次应用启动自动补建表后恢复。
- **行业映射离线降级**：Brinson 行业映射数据源（`jq_local_data` industry
  表，akshare 东财行业板块拉取落盘）不可用时全部标的标「其他」——段照常
  计算，但行业粒度退化为单扇区（缓存失败不置位，下次请求重试）。

## 代码结构

```
backtest/app/report/
├── sources.py         # 三源 payload 解析（resolve_report_payload）
├── attribution.py     # factor/cumulative/returns_from_nav/brinson
├── risk_xray.py       # 组合风险透视（studio 段）
├── rebalance_notes.py # 调仓笔记（target vs actual）
├── industry.py        # symbol→行业映射（东财板块表，离线降级「其他」）
├── validation.py      # MC/bootstrap/walk-forward（固定种子）
├── aggregate.py       # 报告库三源聚合列表（list_reports）
├── run_card.py        # 运行卡片（collect 组装 + build_run_card 分组）
└── ohlcv.py           # K 线 OHLCV 三级回源 + 成交 marks
backtest/app/api/report_api.py   # REST 层（/api/reports 列表 + 五分节端点）
frontend/src/api/report.js       # 三源 adapter + capabilities 推导 + 列表/分节取数
frontend/src/lib/returnUnits.js  # 收益单位按源分派（paper 百分点直显 / batch·job 分数 ×100）
frontend/src/lib/klineMath.js    # K 线均线/标记分组纯函数
frontend/src/pages/ReportLibrary.vue             # 报告库列表页（/reports）
frontend/src/components/RunReport.vue + report/*Tab.vue  # 报告页 tab 消费（含 KlineTab）
```
