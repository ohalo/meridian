# 嵌入式 Agent 任务台（/api/agent/*）

无头 Claude Code 任务执行器：POST 提交 prompt → 后台 `claude -p` 子进程
执行（`--output-format stream-json` 事件落盘）→ GET 轮询事件/状态 → 可
取消/续跑。后端 `app/agent/`（runner 调度 + usage 解析 + stages 节点
时间线），REST `app/api/agent_api.py`（前缀 `/api/agent`），前端任务台页
`/agent`（`pages/AgentTasks.vue`）。

## 端点

全部 `auth_required`：默认 `AUTH_ENABLED=false` 时自动以本地管理员放行
（免登录）；`AUTH_ENABLED=true` 时需用户 JWT（缺 token → 401）。

| 方法 | 路径 | 说明 | 非 200 |
| --- | --- | --- | --- |
| POST | `/api/agent/tasks` | 提交任务（body：`prompt`/`cwd`/`permission_mode`/`extra_prompt`） | 400（cwd 越界）、409（prompt 空/并发上限/网关凭据缺失）、500 |
| GET | `/api/agent/tasks` | 列表（`limit` 缺省 50，钳 1..200） | — |
| GET | `/api/agent/tasks/<id>` | 详情 + 事件增量（`?after=` 事件序号偏移）+ `usage` | 404 |
| POST | `/api/agent/tasks/<id>/cancel` | 取消（进程组 SIGTERM；多 worker 下按 meta.pid 兜底） | 409（不在运行中） |
| POST | `/api/agent/tasks/<id>/continue` | 续跑（`claude --resume` 恢复会话，事件追加同一 jsonl；meta 的 cwd 复校验白名单） | 400（cwd 越界）/ 404 / 409 / 500 |
| GET | `/api/agent/tasks/<id>/stages` | 流程节点时间线（定位→分析→实施→验证→汇报，单调状态机） | 404 |

任务落盘：存储根（`BACKTEST_BASE_DIR` 或 `backtest/.local_storage`）下
`agent_tasks/`——meta `<task_id>.json` + 事件流 `<task_id>.jsonl`。meta
字段：`task_id`/`prompt`/`cwd`/`model`/`permission_mode`/`status`
（running → completed/failed/cancelled/interrupted）/`created_at`/
`finished_at`/`exit_code`/`event_count`（另有运行期写入的 `pid`/
`session_id`/`usage`）。并发上限 `AGENT_MAX_CONCURRENT`（默认 2）；配置
`~/.meridian/agent.env`（KEY=VALUE，进程 env 兜底）：
`ANTHROPIC_AUTH_TOKEN`（必需，缺失提交 409）/`ANTHROPIC_BASE_URL`/
`ANTHROPIC_MODEL`/`AGENT_CLAUDE_BIN`/`AGENT_PERMISSION_MODE`/
`AGENT_MAX_CONCURRENT`/`AGENT_PROJECT_ROOT`/`AGENT_CWD_ALLOWED_ROOTS`/
`AGENT_TASK_TIMEOUT_SEC`。

## 安全与护栏

**bypass 仅 admin**：`permission_mode="bypass"`
（`--dangerously-skip-permissions`）只对 admin JWT 生效；非 admin 的空/
bypass 请求在提交与续跑端点一律降级 `acceptEdits`（文件编辑免审批，
命令执行仍走权限校验——headless 下未获审批的工具默认拒绝）。admin
行为不变；续跑时降级模式落盘 meta（防经 `--resume` 复用 meta 存储的
bypass 提权）。

**cwd 白名单**：提交/续跑的 `cwd` 经 `realpath` 解析后必须位于项目根
（`AGENT_PROJECT_ROOT`，缺省仓库根）或 `AGENT_CWD_ALLOWED_ROOTS`
（冒号分隔的附加合法根，默认空）子树内；越界抛 `CwdNotAllowedError`
→ API 400（通用消息，不回显解析后路径，防路径侦察）。校验在 runner
层（纵深防御，不只 API 层），项目内软链指向外部同样拦截；续跑对存量
meta 的 cwd 按当前白名单复校验。

**任务超时**：`AGENT_TASK_TIMEOUT_SEC`（默认 3600s，坏值/非正数回退
默认）为总墙钟 deadline——读 stdout + 等退出全程受控（进程卡死不再
输出也能被杀，不会永久卡 running）；超时杀进程组（SIGTERM → 5s 宽限
→ SIGKILL），meta 标 `failed`（error 含 timeout）。

**孤儿回收**：执行线程是 daemon，随 worker 进程消亡后 meta 永远停留
`running`（挤占并发额度）。`recover_orphan_tasks()` 在 `create_app`
启动路径调用：仅 pid 缺失/无效或 `os.kill(pid, 0)` 报 ProcessLookupError
的任务标 `interrupted`（附 error/finished_at）；pid 仍存活的任务绝不
动（可能在其他 gunicorn worker 上跑）。

**meta 并发安全**：读-改-写全程模块级锁 + 原子写（同目录唯一临时名 +
`os.replace`）——事件循环线程/cancel/backfill/孤儿回收并发写不丢字段，
读者永不读半截 JSON。限定：模块级锁是**进程内锁**（只覆盖线程间并发）；
跨进程互斥仅 cron 任务由 flock 保证（market_data/scheduler.py 的
`_with_cron_lock`，口径见其头注释），agent 任务本身不做跨进程互斥。

## usage 字段（token/费用统计）

来源：stream-json 收尾 **result 事件**，`app/agent/usage.py
parse_usage_from_jsonl` 解析——坏行/非 dict 行跳过；多条 result 取最后
一条（续跑事件追加到同一 jsonl 的场景）。出参为扁平 8 键 dict：

| 键 | 事件内来源 | 含义 |
| --- | --- | --- |
| `input_tokens` | result.usage | 输入 token 数 |
| `output_tokens` | result.usage | 输出 token 数 |
| `cache_read_input_tokens` | result.usage | 缓存读取 token 数 |
| `cache_creation_input_tokens` | result.usage | 缓存写入 token 数 |
| `total_cost_usd` | result 顶层 | 费用（美元） |
| `num_turns` | result 顶层 | 轮次 |
| `duration_ms` | result 顶层 | 耗时（毫秒） |
| `model` | result 顶层 | 实际模型 |

（真实 usage 事件还带 server_tool_use 等杂键，入库只保留上表 4 个规范
token 键。）

**null 语义**：

- usage 子键缺失 → 该键为 null（其余键保留）；
- 无 result 事件 / jsonl 缺失 / 不可读 → `usage` 整体为 null（详情端点
  返回 `"usage": null`，前端详情显示「未采集」）；
- runner 收尾采集：usage 非 None 才写 `meta["usage"]`，None 不写字段
  （不影响任务状态落盘）。

**补采（backfill_usage）**：详情端点发现 meta 无 usage 时做一次性存量
补采——`agent_tasks/<id>.jsonl` 有 result 事件 → 现算并回写 meta。幂等：
meta 已有 usage 直接返回不重写；回写失败弃写（不损坏既有 meta，详情
响应仍带现算值）。任务不存在 / 无 result 事件 → null。
