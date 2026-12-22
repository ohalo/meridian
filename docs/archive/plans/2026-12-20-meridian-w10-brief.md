# W10 首航守卫迟到回写 + bundle-status 远程探测挂起 · 规格与记档（2026-12-20）

P2 页面冒烟的唯一红项（`#/research` 落到 `#/`）在真机上追到底，抓到**两个独立缺陷**。
本批只做可逆代码修复与记档：不执行迁移脚本、不删 legacy 路由、不 push/PR/merge、
不重启任何容器，也未重启用户的本地后端进程。

## 1. 现象与真凶（冒烟脚本的断言口径误导了我们）

- 表象：8 页冒烟里只有 `#/research` 落回 `#/`，且零 pageerror / 零 console error。
- 实测时间线（Edge 无头 · 1600x1000 · 冷缓存 · `page.goto` 同文档换 hash）：

  | 时刻 | 事件 |
  | --- | --- |
  | 0ms | 加载 `#/`，首航进入 `createInitGuard`，`GET /api/system/bundle-status` 发出 |
  | 1512ms | 换到 `#/strategies`：地址栏变了，router 却没收到（见下） |
  | 2920ms | 换到 `#/batch`：同上 |
  | 4327ms | 换到 `#/paper`：同上 |
  | 5115ms | 守卫的 axios 5s 超时到期 → 迟到返回 → `finalizeNavigation` 把地址栏写回 `#/` |
  | 5736ms | 换到 `#/research` 才第一次真正走完导航 |

- **受害者不是 research**：落在哪一页取决于「5s 到期时钟」撞上哪一步，与页面本身无关。
- 两个独立缺陷：
  1. **前端**：迟到的初始化守卫仍会写地址栏。vue-router 4 的「被取代即取消」依赖
     `pendingLocation`，而 router 的 history 监听器是在 `markAsReady()` 内才挂上的——
     首航未落地期间 router 根本不在听，后退/前进整批丢失且不会置 `pendingLocation`，
     取消机制失效，守卫迟到返回照样 `replace` 到 `/`。
  2. **后端**：`GET /api/system/bundle-status` 在 ready 态仍要为进度条解析
     `total_bytes`，落到 `_bundle_total_bytes_from_head()` 串行探 12 个候选 URL，
     `urlopen(timeout=5)` 只约束 socket 不约束 DNS/连接。本机离线实测：curl 30s 未返，
     独立复现脚本（12 候选 × HEAD）跑过 14 分钟未结束被人工中止。
     后果链：下载期该端点被前端 1s 轮询 → gunicorn worker 成批占死；
     首航守卫被同一挂起拖满 5s → 触发缺陷 ①。
     （`/setup/init` 的 W3 记档早已写过「bundle-status 实测可 25s 不返」，当时只做了
     前端诚实显示，没去挖服务端为何不返。）

## 2. 修法

### 前端 · 守卫自证陈旧（`frontend/src/lib/initStatus.js`、`frontend/src/router/index.js`）

- `createInitGuard` 新增可选注入 `getCurrentLocation`；`router/index.js` 传
  `() => router.options.history.location`（hash 模式已归一为 `/xxx`，且地址栏一变化就更新，
  router 尚未监听时也更新）。
- 进门先取一次位置基准，等待结束后按三态判定：
  - `live === to.fullPath` → 放行（程序式 push 尚未写地址栏 / 用户又回到概览）；
  - `live === 入口位置` → 放行（程序式 push 期间地址栏本来就不动，**不误伤品牌按钮 `$router.push('/')`**）；
  - 其余 → 本次导航作废（返回 `false`），迟到返回不再有机会改写地址栏。
- fail-open 分支（后端不可达）同样先判陈旧再放行，否则迟到返回照样拽页。
- 「就绪」是事实、与导航是否作数无关：payload ready 仍写入模块缓存，再作废导航。
- 未注入位置源时行为与旧实现逐字一致（无从自证就不作废），旧测试面零改动。

### 后端 · 就绪态零网络 + 探测下沉（`backtest/app/api/system_api.py`）

- ready 态 `total_bytes = None`：进度条恒 100%，就绪后不再走任何总量解析/探测路径。
- 未就绪时的远程 HEAD 探测从请求线程挪到**守护线程**：本轮取不到就返回 `None`
  （前端「总量未知」形态本就有降级分支），下一轮轮询自然读到缓存。
- 同进程内只允许一个探测在飞（下载期 1s 轮询，否则会堆线程）。
- 缓存 TTL 分档：成功 10 分钟不变；失败改 60 秒（旧实现把失败也钉 10 分钟，
  一次抖动会让整段下载看不到总进度）。

## 3. 门禁与实测

- 新增 `backtest/tests/test_system_bundle_status.py` 7 例：就绪态不碰总量解析与
  `urlopen`；未就绪时请求线程不等待探测（注入 5s 阻塞假 `urlopen`，断言响应 <1s）；
  新鲜缓存直供；探测成功落总量+URL 走长 TTL；探测失败落短 TTL 并释放在飞标志；
  在飞期不再起第二个探测线程；未配置 bundle 路径仍优雅降级不 500。
- 前端 `frontend/tests/unit/initStatus.spec.js` 6 例新增：陈旧作废 / fail-open 期陈旧仍作废 /
  程序式进概览不误伤 / 用户回退回概览正常放行 / 未注入位置源行为不变 / 位置源抛错不自作聪明；
  另钉 `router.options.history.location` 契约在位。
- 红/绿自证（真机，`/tmp/w11/snapback.js`：把 `bundle-status` 挂住 20s，首航后连续换页）：
  摘掉位置注入 → `FAIL 迟到守卫返回后仍停在 #/`（缺陷原样复现）；
  装回位置注入 → `ALL PASS`（停在 `#/research`，最终页仍 fail-open 渲染）。
- 整页冒烟 8/8 ALL PASS：8 页 hash 全对（`/market-data` 合法落到子路由
  `#/market-data/overview`），稳定期 URL 零回拽，零 pageerror / console error。
  首屏耗时按后端缓存冷热分组：热缓存 8 页 10~150ms；冷缓存（后端总量缓存过期、
  且**本地后端仍是未含本批修复的旧进程**）首页 5495ms（axios 5s 到期 fail-open），
  其余 7 页 11~39ms——首页那一档就是 §4 记档的「冷启动空白窗口」实测值。
  冒烟脚本口径同步修正两处：`waitForSelector` 默认要求「可见」与 `querySelector`
  口径不一致（改 `state: 'attached'`）；子路由 redirect 要在取稳定期基准前落地，
  否则把合法跳转误判成回拽。
- 中途有一轮出现过 1 条 console error（发生在 dev server 刚重启后的首轮），
  此后连续两轮 8 页冒烟 + 冷挂起专项均为零，未能复现，不掩盖也不追。
- 离线端到端（临时目录隔离，不碰现有服务）：就绪态 12ms 返回 `status=ready`。
- 后端逐模块门禁：60 模块，除 `test_jq_wizard_helpers` 外全绿。
  `test_jq_wizard_helpers.test_order_style_equal_split_fallback` 会发起真实外网连接并卡在
  `SYN_SENT`（`lsof` 实测），**与本批改动无关**：同一用例在纯净 HEAD 新建 worktree 上同样卡死。
  本机此刻到该外部地址的出口被黑洞，`timeout=5` 类参数管不住连接。

## 4. 记档未做（留给用户裁决）

- **冷启动空白窗口**：首航等待期内 `<router-view>` 无路由可渲染 → 整页空白。
  本批只消掉「迟到回写拽页」，等待本身仍在：后端修好后实践中是毫秒级；
  后端整体不可达时最坏仍是 axios 的 5s。两条候选修法（均未动工）：
  ① 守卫用更短的决策预算（如 2s）到期即 fail-open——代价是全新安装且后端慢于 2s 时
  会先落概览而非初始化向导；② 守卫不再阻塞导航，改由启动期探活结果异步
  `replace` 到 `/setup/init`——首屏不再空白，代价是全新安装会闪一下概览。
- **混合态**：bundle 目录未就绪但 `bundle_status.json` 里写着 `ready` 时，端点仍报
  `status=ready`（状态文件被无条件信任）。实测捕获，未动。
- ~~本地后端进程仍是 12-19 拉起的旧代码，后端修复未热生效~~——**2026-12-20 10:07 经用户
  「继续」授权后已 `kill -HUP` 优雅重载**（master 与 pidfile 不变，2 worker 换新，旧 worker
  排空退出）。复测：`bundle-status` 冷缓存 12s+ 未返 → **2.7ms**；冷启动首屏 5495ms → **178ms**；
  整页冒烟 8/8 ALL PASS。注意一个中间态：HUP 后头 30 多秒内旧 worker 里仍卡着一次旧代码
  HEAD 探测，其间个别接口会跟着排队 12s，`graceful_timeout` 到点旧 worker 退净即恢复。
- **既有测试隔离缺陷**：`test_order_style_equal_split_fallback` 走真实数据层并发外网连接，
  无超时保护，出口被黑洞时整个 `discover` 卡死。修法要在数据层加超时/离线开关，
  会改运行期行为，本批不动。
