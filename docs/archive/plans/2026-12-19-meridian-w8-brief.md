# W8 P3 批量跟踪条 · 规格与收口（2026-12-19）

无人值守可做的 P3 前端收口项：消费统一运行降级 batch 回执里的 `progress_path`。
本批只动前端，禁碰后端、禁改 API 请求串、禁假数据、禁擅自重启 Docker/容器。

## 1. 本批一件事

- **T 波 ③**：`pages/StrategyEditor.vue` 的 jq 统一运行链在 2s 限时等待超时后，后端会返回
  `mode=batch`、`job_id=null`、`progress_path=/api/batch/progress` 的降级回执。此前前端只
  toast 提示已入队，没有消费 `progress_path`，用户提交后在策略编辑器内看不到队列推进。

## 2. 契约口径

统一运行降级回执：

```json
{
  "ok": true,
  "mode": "batch",
  "job_id": null,
  "report_path": null,
  "progress_path": "/api/batch/progress",
  "cancellable": false,
  "message": "已提交批量队列"
}
```

批量进度端点仍走既有 `@/api/batch.getProgress()`，形状保持：

```json
{
  "ok": true,
  "progress": {
    "status": "running",
    "batch_running": true,
    "batch_tag": 20261219999999,
    "total": 3,
    "completed": 1,
    "succeeded": 0,
    "failed": 1,
    "no_trade": 0,
    "skipped": 0,
    "current_name": "jq_alpha_01",
    "current_strategy_id": null,
    "started_at": "2026-12-19T20:00:00",
    "stop_reason": null,
    "only_failed": false
  }
}
```

## 3. 实现口径

- `progress_path` 只作为「后端明示进度可查」的布尔开关；真实请求一律走既有
  `getProgress()`，保持请求串单一来源，页面不拿 `progress_path` 自拼 URL。
- 跟踪条只在降级 batch 回执且 `progress_path` 为非空字符串时启动；正常 `job` 回执
  仍按原链路跳转，不出现批量跟踪条，也不产生进度请求。
- 轮询节奏为 3s，和全站批量页 AUTO·3s 一致；启动时立即取一次首包，避免 3s 空窗。
- 定时器统一收口在 `stopBatchTrackTimer()`：队列停跑、连续 3 次取不到、手动停止、
  20 分钟上限、组件卸载全部清定时器，避免后台句柄残留。
- 呈现保持批量页 `.progress-panel` 语法，不新增第二套进度样式；坐标/间距优先使用既有
  `--sp-*`、`--fs-*`、surface/hairline/accent 令牌。
- 状态不串门：运行中、已结束、已停止跟踪、已停止自动跟踪、进度暂不可查分别显式呈现；
  已结束态不再显示「当前：…」，进度条只在实时运行态出现，不可查态不摆假计数和假百分比。
- 「· 本策略」只在进度里的 `current_strategy_id` 与本次提交归一后的策略 id 相等时附加；
  `null`/`undefined`/不等一律不反推。
- 跟踪条只保留「停止跟踪」；「历史回测」入口仍由命令条唯一承担，避免同一个 `goHistory`
  动作在同屏摆两颗按钮。
- 协调者复核后把三段纵堆收成一行，跟踪条高度从 162px 收到 114px，降低页内噪音。

## 4. 测试与真机

- 定向单测：`npx vitest run tests/unit/strategy-editor-unified.spec.js` → 36/36 通过。
- 全量门禁：`npx vitest run` → 540/540 通过，57 文件全绿。
- Lint：`npm run lint` → 0 错。
- 真机脚本：`node /tmp/w8/w8verify.js` → `ALL PASS`，覆盖降级回执跟踪、轮询推进、
  队列停跑转已结束、手动停止、进度端点 500、正常 job 链回归；全程拦截
  `POST /run` 与 `GET /api/batch/progress`，零真实回测。

## 5. 剩余项

T 波 ①④⑤⑥ 与 H 波 f 仍属后端行为、跨端契约或用户裁决项，不在 W8 无人值守范围内：
裸 stem 301、`_resolve_batch` 错误码对称、CommandBar 显示名越界、capabilities
越界键、anchor `near=1` 裁剪。
