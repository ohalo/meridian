# W9 P3 残留收口 · 规格与记档（2026-12-19）

用户确认「继续」后，继续执行上一会话剩余的**可逆代码项**。本批不执行迁移脚本、
不删除 legacy 路由、不 push/PR/merge，也不重启 Docker/容器；本地后端进程未重启，
后端改动以 unittest 离线门禁验证。

## 1. 本批范围

- 孤儿三连清理：`BatchRunTimeline.vue` + `batch-run-timeline.spec.js` +
  `api/batch.js getStrategyRuns`。
- T 波 ①：裸 stem 旧 URL 命中统一登记表时收敛到登记表 uuid；未命中继续旧 stem 链。
- T 波 ④：`sources._resolve_batch` 缺 `batch_runs` 表时从裸 500 收敛为
  `LookupError`，与 job/paper 的「记录不可解析」契约对齐；非缺表真实 DB 错误仍保持 500。
- T 波 ⑤：命令条显示名接收宿主 `strategyName`，统一改名后页头显示名即时同步。
- H 波 f：anchor 模式新增 `near=1`，报告页邻居请求只拉锚点前后各一条；旧调用
  不传 `near` 时保持全量时间线兼容。
- T 波 ⑥：capabilities 越界键供给无消费仍按旧裁定记档不删，不在本批删除。

## 2. 逐项口径

### 孤儿三连

- `StrategyBatchDetail` 收编后旧运行史表格/时间线已退役，`getStrategyRuns` 只剩测试 mock，
  不再是运行入口。
- 删除孤儿组件与孤儿测试；`api/batch.js` 不再导出 `getStrategyRuns`。
- `strategy-batch-detail.spec.js` 不再 import/mock 已退役 API，只保留「旧 runs UI 不渲染」
  与「运行史链接指向统一中心」的行为钉。

### T 波 ① 裸 stem 收敛

- `StrategyEditor.loadStrategy()` 在 stem 旧链前尝试登记表解析：按
  `ref_type=workspace_file` + `ref_id=<canonical stem>` 查询，并用改名别名集兜底。
- 命中 32 位 hex uuid 时 `$router.replace` 到 `/strategies/<uuid>/edit`。
- 未命中、查询失败或响应畸形时不阻断旧 stem 加载，保持旧入口可用。
- 这是前端路由收敛，不是 HTTP 301；在 hash SPA 下语义等价于旧 URL replace 到 uuid。

### T 波 ④ batch 报告缺表错误码

- `sources._resolve_batch()` 查询 `batch_runs` 主行时，只把 `_is_missing_table_error`
  命中转换为 `LookupError`。
- 报告 REST 层既有 `LookupError -> 404` 契约不变，避免旧库缺表变成裸 500。
- 其它 DB 错误不被吞，保留真实故障可见性。

### T 波 ⑤ 命令条显示名

- `CommandBar` 新增 `displayName` prop；显示与 `title` 使用
  `displayName || strategyId || '-'`。
- `StrategyEditor` 传 `:display-name="strategyName"`，stem 模式该值通常为空，回退旧
  `strategyId`，无行为差。
- 统一 uuid 模式改名成功后，命令条立即展示登记表 name，不再停留在 uuid。

### H 波 f anchor near 裁剪

- 后端 `GET /api/backtest/runs?anchor=<source:id>&near=1`：
  `near>0` 只裁剪 `runs` 为 anchor 前后窗口；`total` 仍为完整时间线计数；
  `prev`/`next`/`anchor_found` 语义不变。
- `near` 缺省或 0 时保持旧全量返回，兼容现有调用。
- `near=1` 且 anchor 未命中时 `runs=[]`，避免报告页为不在时间线的 run 拉全量。
- 前端 `getRunNeighbors()` 固定带 `near=1`，报告页 ‹› 邻居只需要 prev/next。

## 3. 门禁

- 前端：`npx vitest run` → **535 passed / 56 files**；`npm run lint` → 0 错。
- 后端：`/Users/halo/workspace/legacy-app/backtest/.venv/bin/python -m unittest discover tests`
  → **Ran 949 tests OK (skipped=4)**。
- 本批未跑真机浏览器全案：前端改动有定向/全量单测覆盖，后端改动离线门禁覆盖；
  后端进程未重启，实时 API 复验需要用户在场时再做。

## 4. 剩余

- P2：用户逐波走查、`scripts/migrate-to-meridian.sh` 执行、legacy
  `/backtest/strategy-editor` 解耦删除、分支合并/push/PR/merge。
- P3：T 波 ⑥ capabilities 越界键仍按旧裁定只记档不删。
