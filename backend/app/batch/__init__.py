# -*- coding: utf-8 -*-
"""策略批量回测模块（聚宽策略 → rqalpha 2026 批量回测）。

子模块：
- jq_compat:   聚宽 API → rqalpha 兼容运行时（rqalpha 子进程内执行）
- static_scan: 源码扫描/分类/配置静态提取（benchmark、费用、不支持特性）
- wrapper_gen: 生成 rqalpha 可执行的 strategy.py 包装文件
- inventory:   语料库扫描入库（batch.sqlite3: batch_strategies）
- runner:      批量执行编排（顺序、可续跑、指标提取）
- service:     查询/编排服务层
"""