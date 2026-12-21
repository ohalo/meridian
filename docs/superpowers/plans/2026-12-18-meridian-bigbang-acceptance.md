# 子午 Meridian 大爆炸验收单（路线 1 单发）

> 分支 `feat/meridian-redesign` @ `dbfa3ba` · PR #3（Gitea）· 八份计划全收口
> 走查环境 = **8082**（worktree 前端 dev server）→ 代理 → **54321**（主树 gunicorn 后端）。
> 此组合有效的原因：全波红线=接口/数据流/路由/业务逻辑零改动，前端渲染与图表全部由分支码驱动，后端老码不构成失真。

## 一、走查包 A——四项裁定（页面+现象，勾一个处置）

- [ ] **① 报告页策略名双呈**：`/reports/<id>` 页头 doc-title 与 RunReport hero-title 各出现一次策略名。处置：□保留 □删 doc-title □删 hero-title
- [ ] **② StrategyEditor 引导语**：编辑器空态引导文案在结构重设计中消失。处置：□接受消失 □补回
- [ ] **③ 宽表表头不 sticky**：正典（StrategiesIndex）如此，宽表滚动时表头跟走。例外已录 Packages/PAD（sticky 保留）。处置：□接受现状 □全局补 sticky
- [ ] **④ 无点击表行 hover**：不可点行已无 hover 高亮（data-row 纪律）。处置：□接受 □回滚

## 二、走查包 B——本波新增目检四件（每件日/夜两主题各看一次）

- [ ] **K 线 dataZoom slider**（RunReport K线 tab 底部缩略轴）：手柄空心、选中窗蓝染、标签可读；拖动/点选手柄正常。
- [ ] **热力图对角线 label**（组合工作室 StudioTab）：对角格 label 随格底择色（ink/surf 双档），日主题对角线不再糊。
- [ ] **持仓 11 系列色**（PositionsTab 行业/持仓图例）：前五走 seriesCycle（蓝/铜金/深青/板岩…），第六起 ink3 灰收口，双主题不撞底。
- [ ] **初始化页失败态**：访问 `/setup/init`，DevTools 切 Offline（或停后端）→ 进度行变「✕ 红粗行」；恢复后可继续。

## 三、全站快扫（navSections 六项+⌘K，双主题各一遍）

- [ ] 概览头版 `/` → 策略 `/strategies` · 回测 `/batch` · 实盘 `/paper` · 研究 `/research` · 数据 `/market-data` 各开一页
- [ ] ⌘K 检索、主题三态切换（自动 06-18 day / 手动）、窄窗不烂

## 四、裁定后的执行序（每步需用户在场/确认）

1. 四项裁定如需改码 → 小修复批（门禁同规）→ 复审 → 推 PR #3；无改点 → 直接下一步
2. **merge PR #3**（NAS 产线从 main 拉码，merge=切换开始）
3. **迁移窗口**（单独确认才动）：`scripts/migrate-to-meridian.sh --dry-run` → 正式 → backend 重启（AGENTS.md 确认制）→ 冒烟
   - 预告：backend 首启会**一次性**把 `~/.legacy-app` 搬到 `~/.meridian`（agent.env/secret_key 随行；幂等；两侧都在时各留各的）
   - 存量 `.env` 的 `DB_NAME=legacy-app` 等覆写由本窗口收口（脚本有意不碰 .env）
4. 手动步：GitHub 仓库改名（指引小节在九文档）→ README 截图重拍 → vibe `~/.vibe-trading/agent.json` MCP server 重注册（legacy-app→meridian）→ NAS 侧复用同脚本（NAS stack 实况先验）

## 四·补 W10 走查补充（2026-12-20，三项各日/夜一遍）

1. **冷启动首屏**：硬刷 `#/` 应即时出内容（`GET /api/system/bundle-status` 就绪态已零网络，
   实测 2.7ms；修前离线首屏 5495ms）。再把后端整体停掉硬刷：应 fail-open 进概览，
   且**这 5s 内连点侧栏换页不被拽回 `#/`**（本批修的正是这个）。
2. **初始化向导 `#/setup/init`**：就绪源同一端点，W3 的「等待响应/状态未知」诚实显示应不受影响。
3. **legacy `#/backtest/strategy-editor` 删除策略**：历史任务级联清理行为逐字未动
   （本批只给它补了 12 例测试钉契约，零改码）；统一侧删除仍**不级联**历史运行——
   这是待裁决差异，不是回归。

## 五、红线与纪律（不变）

- 验收（本单走完）前 **merge/部署为禁**；NAS docker stack 未经确认不碰
- 后端测试卫生：`HOME=$(mktemp -d)` 强制（真实 HOME 跑 suite 会触发真搬运）
  - 2026-12-20 实测冲突：临时 HOME 下没有本地 bundle，
    `test_jq_wizard_helpers.test_order_style_equal_split_fallback` 会走真实数据层发外网连接
    并卡死（出口被黑洞时无超时保护）→ 该条与「HOME 隔离」互斥，需先给数据层加离线开关。
    本轮以真实 HOME 跑通（60 模块 / 955 例绿），事后核查家目录**逐字节未动**
    （`~/.legacy-app` 早已不存在、迁移于 12-15 完成，`~/.meridian` 内容与 mtime 原样，
    未新增 `secret_key`）——即「触发真搬运」的前提在本机已不成立，但不代表规则可废。
- 观察期资产：旧库/旧目录迁移脚本一律保留不删
