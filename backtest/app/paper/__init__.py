# -*- coding: utf-8 -*-
"""模拟实盘（Paper Trading）模块。

把 rqalpha 格式的策略绑定到虚拟账户，每个交易日自动模拟交易：
取当日行情 → 运行策略 handle_bar → 下单 → 按真实价格与费用规则撮合
→ 记录持仓 / 净值 / 成交。策略代码零修改（rqalpha_shim 注入兼容 API）。

子模块：
- db:            paper.sqlite3 建表与连接（BACKTEST_BASE_DIR 下）
- data_provider: 日线行情（东财主 / 新浪备）+ 持久缓存 + 交易日历
- broker:        虚拟撮合（现金 / 持仓 / T+1 / 整手 / 佣金 / 印花税 / 滑点）
- rqalpha_shim:  注入 rqalpha.api 兼容模块（order_* / get_position(s) / history_bars 等）
- engine:        每日模拟引擎（补跑与单日运行）
- service:       账户 CRUD 与查询编排（API 层调用）
"""