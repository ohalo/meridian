# -*- coding: utf-8 -*-
"""计划 C T6：symbol → 行业名映射（进程级 dict 缓存，单一数据源缝）。

数据源复用 ``app/batch/jq_local_data.py`` 的 ``industry`` 表：
``ensure_industry(conn)`` 在表内 <1000 行时经 akshare 东财行业板块拉取
落盘，随后整表 SELECT——与既有消费方 ``jq_compat.get_industry``
(jq_compat.py:4575) 同一查询、同一 ``plain_code`` 归一先例（本仓库唯一
现成的 symbol→行业 设施）。

行业口径说明（申万 vs 东财板块）：``industry`` 表名为东财板块名，非严格
申万 L1。仓库内的申万先例——2021 分类修订 801020(采掘)→801950+801960
后继合并——位于 ``_SW_SUCCESSOR_MAP``/``ensure_index_snapshot``，那是
「申万成分股走指数快照」的路径；本表不经申万成分指数，该重映射在本文
不适用也无需处理。后续若接申万口径，替换 ``_load_map`` 数据源即可。

- symbol 兼容：归一用 ``jq_local_data.plain_code``（现函数唯一权威）——
  ``510300.XSHG``/``510300.xshg``/``sh.510300``/裸 6 位码 → ``510300``；
  返回 dict 键保持原输入字符串。
- 进程级缓存：成功加载一次即 ``_LOADED``；加载失败仅本次降级全
  「其他」，不置已加载（下次请求重试，避免冷启动网络抖动把全市场永久
  钉成「其他」；触发方是低频归因端点，重试成本可接受）。
- 未命中（含表空/名为空）→ ``"其他"``。

测试打桩缝：替换模块级 ``_load_map``（或预置 ``_MAP`` + ``_LOADED``），
全程不触 SQLite/akshare。
"""
from __future__ import annotations

import logging
import threading

logger = logging.getLogger(__name__)

#: 未命中行业时的兜底名（attribution 外层 import 失败兜底与此同值）。
OTHER_INDUSTRY = "其他"

_LOCK = threading.RLock()
#: plain 6 位码 → 行业名（进程级缓存）
_MAP: dict[str, str] = {}
#: 是否已成功全量加载（成功后不再触数据源）
_LOADED = False


def _load_map() -> dict[str, str]:
    """全量读 jq_local_data industry 表（表内不足时 ensure_industry 联网回
    填）。异常向上传播，由 map_industries 统一降级。"""
    from app.batch import jq_local_data as jd
    conn = jd._connect()
    try:
        jd.ensure_industry(conn)
        rows = conn.execute(
            "SELECT code, industry_name FROM industry").fetchall()
    finally:
        conn.close()
    return {str(code): str(name).strip()
            for code, name in rows if code and str(name or "").strip()}


def normalize_symbol(symbol) -> str:
    """symbol → 裸 6 位码（jq_local_data.plain_code 同式）：
    ``510300.XSHG``/``sh.510300``/``600000`` → ``510300``/``600000``。"""
    from app.batch.jq_local_data import plain_code
    return plain_code(str(symbol))


def map_industries(symbols) -> dict[str, str]:
    """{原 symbol: 行业名}；未命中 → ``"其他"``。

    输入任意可 str() 化的 symbol 序列；返回 dict 键为原输入字符串。
    数据源异常不抛出（整次全「其他」+ WARNING，端点保持 200 语义）。
    """
    global _LOADED
    with _LOCK:
        if not _LOADED:
            try:
                loaded = _load_map()
            except Exception as exc:  # noqa: BLE001
                logger.warning("行业映射数据源加载失败，本次全部标记「%s」：%s",
                               OTHER_INDUSTRY, exc)
                loaded = None
            if loaded is not None:
                _MAP.update(loaded)
                _LOADED = True
    out: dict[str, str] = {}
    for symbol in symbols:
        key = str(symbol)
        name = _MAP.get(normalize_symbol(key)) or ""
        out[key] = name.strip() or OTHER_INDUSTRY
    return out
