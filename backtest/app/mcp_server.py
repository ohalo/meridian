# -*- coding: utf-8 -*-
"""meridian-mcp：meridian 能力的 stdio MCP server（零新依赖）。

把 meridian 的批量回测状态/策略清单/运行历史/A股日线/指数成分暴露为
MCP 工具，供 vibe-trading（external MCP：mcp_<server>_<tool>）、Claude
Desktop 等任意 MCP 客户端驱动。

v1 工具面（全部只读，无写操作/无鉴权面）：
- batch_status      批量回测当前状态（batch_state）
- list_strategies   策略清单（batch_strategies，按分类过滤）
- list_runs         回测运行历史（batch_runs，按状态/批次/策略过滤）
- get_run           单次运行详情（含错误信息）
- query_market      A股/指数/基金日线（rqalpha bundle h5 只读）
- index_stocks      指数成分快照（jq_data 缓存，含幸存者偏差提示）

运行：Meridian 虚拟环境内 `python -m app.mcp_server`
（stdout=MCP 协议流，stderr=日志；DB/h5 全部只读打开）。
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import sys
from pathlib import Path

_PROTOCOL_VERSION = "2024-11-05"
_SERVER_INFO = {"name": "meridian", "version": "0.1.0"}

_BASE_DIR = Path(os.environ.get("BACKTEST_BASE_DIR")
                or Path(__file__).resolve().parents[1] / ".local_storage")
_BATCH_DB = _BASE_DIR / "batch.sqlite3"
_JQ_DB = _BASE_DIR / "jq_data.sqlite3"
_BUNDLE = Path(os.environ.get("RQALPHA_BUNDLE_PATH")
               or Path.home() / ".rqalpha" / "bundle")

_MAX_ROWS = 2000  # 单工具响应行数硬上限（保护 LLM 上下文）


def _log(msg: str) -> None:
    print(f"[meridian-mcp] {msg}", file=sys.stderr, flush=True)


def _ro_conn(path: Path) -> sqlite3.Connection:
    if not path.exists():
        raise FileNotFoundError(f"数据库不存在: {path}")
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def _rows(cur) -> list[dict]:
    return [dict(r) for r in cur.fetchall()]


# ---------------------------------------------------------------------------
# 工具实现（只读）
# ---------------------------------------------------------------------------

def tool_batch_status(**kw) -> dict:
    conn = _ro_conn(_BATCH_DB)
    try:
        state = {r["state_key"]: r["value"] for r in conn.execute(
            "SELECT state_key, value FROM batch_state")}
        tag = state.get("batch_tag")
        counts = _rows(conn.execute(
            "SELECT status, COUNT(*) AS n FROM batch_runs"
            " WHERE batch_tag=? GROUP BY status", (tag,))) if tag else []
        return {"state": state, "current_batch_counts": counts}
    finally:
        conn.close()


def tool_list_strategies(classification: str | None = None,
                         limit: int = 50) -> dict:
    limit = max(1, min(int(limit), 500))
    conn = _ro_conn(_BATCH_DB)
    try:
        q = ("SELECT id, folder, name, ext, classification, source_path"
             " FROM batch_strategies")
        params: list = []
        if classification:
            q += " WHERE classification=?"
            params.append(classification)
        q += " ORDER BY folder, name LIMIT ?"
        params.append(limit)
        rows = _rows(conn.execute(q, params))
        total = conn.execute("SELECT COUNT(*) FROM batch_strategies").fetchone()[0]
        return {"total": total, "returned": len(rows), "strategies": rows}
    finally:
        conn.close()


def tool_list_runs(status: str | None = None, batch_tag: str | None = None,
                   strategy_id: str | None = None,
                   limit: int = 50) -> dict:
    limit = max(1, min(int(limit), 500))
    conn = _ro_conn(_BATCH_DB)
    try:
        q = ("SELECT r.id, r.strategy_id, s.name, r.status, r.batch_tag,"
             " r.total_return, r.annual_return, r.max_drawdown, r.sharpe,"
             " r.trade_count, r.run_seconds, r.started_at,"
             " substr(r.error_message, 1, 300) AS error_head"
             " FROM batch_runs r LEFT JOIN batch_strategies s"
             " ON s.id = r.strategy_id")
        conds, params = [], []
        if status:
            conds.append("r.status=?")
            params.append(status)
        if batch_tag:
            conds.append("r.batch_tag=?")
            params.append(batch_tag)
        if strategy_id:
            conds.append("r.strategy_id=?")
            params.append(strategy_id)
        if conds:
            q += " WHERE " + " AND ".join(conds)
        q += " ORDER BY r.started_at DESC LIMIT ?"
        params.append(limit)
        return {"runs": _rows(conn.execute(q, params))}
    finally:
        conn.close()


def tool_get_run(run_id: str) -> dict:
    conn = _ro_conn(_BATCH_DB)
    try:
        row = conn.execute(
            "SELECT r.*, s.name AS strategy_name, s.source_path"
            " FROM batch_runs r LEFT JOIN batch_strategies s"
            " ON s.id = r.strategy_id WHERE r.id=?", (run_id,)).fetchone()
        if row is None:
            return {"error": f"run 不存在: {run_id}"}
        return dict(row)
    finally:
        conn.close()


def _normalize_symbol(symbol: str) -> str:
    """'600000'/'sh600000'/'600000.XSHG'/'600519.SH' → bundle order_book_id。

    vibe-trading agent 惯例用 .SH/.SZ 后缀（如 600519.SH）——映射到
    rqalpha 的 .XSHG/.XSHE；其余形态（裸码/sh 前缀/bundle 原样）照旧。
    """
    s = str(symbol).strip().upper()
    if s.endswith(".SH"):
        return s[:-3] + ".XSHG"
    if s.endswith(".SZ"):
        return s[:-3] + ".XSHE"
    if s.endswith(".BJ"):
        return s[:-3] + ".XBSE"
    if "." in s and len(s) > 6:
        return s
    if s.startswith(("SH", "SZ")):
        s = s[2:]
    digits = "".join(ch for ch in s if ch.isdigit())[:6]
    if not digits:
        return s
    if digits[0] in "569" or digits.startswith(("11", "204")):
        return f"{digits}.XSHG"
    return f"{digits}.XSHE"


def tool_query_market(symbol: str, start_date: str | None = None,
                      end_date: str | None = None,
                      fields: list | str | None = None,
                      limit: int = 500) -> dict:
    import h5py  # noqa: PLC0415  （venv 已有；延迟导入便于工具级报错）
    import numpy as np  # noqa: PLC0415

    obid = _normalize_symbol(symbol)
    want = (["open", "high", "low", "close", "volume"] if not fields
            else [fields] if isinstance(fields, str) else [str(f) for f in fields])
    rows: list[dict] = []
    src = None
    for fname in ("stocks.h5", "funds.h5", "indexes.h5"):
        path = _BUNDLE / fname
        if not path.exists():
            continue
        with h5py.File(path, "r") as fh:
            if obid not in fh:
                continue
            dset = fh[obid]
            names = dset.dtype.names or ()
            cols = [c for c in want if c in names]
            missing = [c for c in want if c not in names]
            dt = np.asarray(dset["datetime"])
            dates = (dt // 1_000_000).astype("int64")  # YYYYMMDD
            lo = int(str(start_date).replace("-", "")[:8]) if start_date else 0
            hi = int(str(end_date).replace("-", "")[:8]) if end_date else 99999999
            mask = (dates >= lo) & (dates <= hi)
            idx = np.flatnonzero(mask)[-int(limit):]
            arrays = {c: np.asarray(dset[c], dtype="float64")[idx] for c in cols}
            dstr = dates[idx].astype(str)
            src = fname
            rows = [{**{"date": f"{d[:4]}-{d[4:6]}-{d[6:]}"},
                     **{c: (None if np.isnan(arrays[c][i]) else round(float(arrays[c][i]), 4))
                        for c in cols}}
                    for i, d in enumerate(dstr)]
            break
    if src is None:
        return {"error": f"bundle 中无 {obid}（stocks/funds/indexes.h5 均未命中）"}
    return {"symbol": obid, "source": src, "rows": rows,
            "missing_fields": missing if src else [],
            "note": "日线未复权口径以 bundle 为准；A股回测指标以 meridian 为准"}


def tool_index_stocks(index_code: str, limit: int = 600) -> dict:
    conn = _ro_conn(_JQ_DB)
    try:
        code = str(index_code).strip().split(".")[0].lower()
        snap = conn.execute(
            "SELECT snapshot_date, COUNT(*) AS n FROM index_constituents"
            " WHERE index_code=? GROUP BY snapshot_date", (code,)).fetchone()
        rows = _rows(conn.execute(
            "SELECT code, name, include_date FROM index_constituents"
            " WHERE index_code=? ORDER BY code LIMIT ?", (code, int(limit))))
        if snap is None:
            return {"error": f"本地缓存无指数 {code} 成分（先跑一次回测触发拉取）"}
        return {"index_code": code, "snapshot_date": snap["snapshot_date"],
                "count": snap["n"], "constituents": rows,
                "note": "免费源为当前快照——历史回测存在幸存者偏差"}
    finally:
        conn.close()


def tool_get_run_log(run_id: str, tail_chars: int = 20000) -> dict:
    """读取批量回测 run.log 尾部（含策略层帧与完整 traceback）。

    失败诊断第一手证据——error_message 只有截断摘要，完整调用链看这里。
    """
    conn = _ro_conn(_BATCH_DB)
    try:
        row = conn.execute(
            "SELECT run_dir, status FROM batch_runs WHERE id=?",
            (run_id,)).fetchone()
    finally:
        conn.close()
    if row is None:
        return {"error": f"run 不存在: {run_id}"}
    run_dir = row["run_dir"] or ""
    log_path = Path(run_dir) / "run.log" if run_dir else None
    if not log_path or not log_path.exists():
        return {"error": f"run.log 不存在: {log_path}",
                "status": row["status"]}
    text = log_path.read_text(encoding="utf-8", errors="replace")
    tail_chars = max(1000, min(int(tail_chars), 200_000))
    return {"run_id": run_id, "status": row["status"],
            "log_chars": len(text), "truncated": len(text) > tail_chars,
            "log_tail": text[-tail_chars:]}


def _read_source_text(path: Path, max_bytes: int = 200_000) -> str:
    """策略源文件读取（utf-8 优先，GBK 回退——语料混编码）。"""
    raw = path.read_bytes()[: max_bytes * 4]
    for enc in ("utf-8", "gbk"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def tool_get_strategy_source(strategy_id: str,
                             max_bytes: int = 120_000) -> dict:
    """策略生效源码（active_version>0 → 版本库修复版；否则语料原始文件）。"""
    conn = _ro_conn(_BATCH_DB)
    try:
        row = conn.execute(
            "SELECT name, folder, classification, source_path"
            " FROM batch_strategies WHERE id=?", (strategy_id,)).fetchone()
        if row is None:
            return {"error": f"策略不存在: {strategy_id}"}
        version_info = None
        p = Path(row["source_path"])
        try:
            active = int(conn.execute(
                "SELECT active_version FROM batch_strategies WHERE id=?",
                (strategy_id,)).fetchone()["active_version"] or 0)
        except (sqlite3.OperationalError, KeyError, TypeError):
            active = 0  # 迁移前旧库：无 active_version 列
        if active > 0:
            vrow = conn.execute(
                "SELECT version, author, change_note, created_at, source_path"
                " FROM strategy_versions WHERE strategy_id=? AND version=?",
                (strategy_id, active)).fetchone()
            if vrow:
                version_info = {k: vrow[k] for k in vrow.keys()}
                p = Path(vrow["source_path"])
    finally:
        conn.close()
    if not p.exists():
        return {"error": f"源文件不存在: {p}"}
    text = _read_source_text(p)
    truncated = len(text) > max_bytes
    return {"strategy_id": strategy_id, "name": row["name"],
            "folder": row["folder"], "classification": row["classification"],
            "source_path": str(p), "active_version": active,
            "version_info": version_info, "truncated": truncated,
            "source": text[:max_bytes]}


def tool_list_strategy_versions(strategy_id: str) -> dict:
    """策略版本历史（version/author/change_note/sha256/created_at/生效标记）。"""
    conn = _ro_conn(_BATCH_DB)
    try:
        try:
            active = int(conn.execute(
                "SELECT active_version FROM batch_strategies WHERE id=?",
                (strategy_id,)).fetchone()["active_version"] or 0)
        except (sqlite3.OperationalError, KeyError, TypeError):
            active = 0
        rows = _rows(conn.execute(
            "SELECT version, author, change_note, sha256, source_path,"
            " created_at FROM strategy_versions WHERE strategy_id=?"
            " ORDER BY version", (strategy_id,)))
        origin = conn.execute(
            "SELECT source_path FROM batch_strategies WHERE id=?",
            (strategy_id,)).fetchone()
    finally:
        conn.close()
    history = [{**r, "is_active": int(r["version"]) == active}
               for r in rows]
    history.insert(0, {"version": 0, "author": "corpus",
                       "change_note": "语料原始版本", "sha256": None,
                       "source_path": origin["source_path"] if origin else "",
                       "created_at": None, "is_active": active == 0})
    return {"strategy_id": strategy_id, "active_version": active,
            "versions": history}


def tool_get_strategy_version(strategy_id: str, version: int = 0) -> dict:
    """指定版本源码（version=0 → 语料原始文件）。"""
    conn = _ro_conn(_BATCH_DB)
    try:
        if int(version) <= 0:
            row = conn.execute(
                "SELECT source_path, name FROM batch_strategies WHERE id=?",
                (strategy_id,)).fetchone()
            if row is None:
                return {"error": f"策略不存在: {strategy_id}"}
            p, note = Path(row["source_path"]), "语料原始版本"
        else:
            row = conn.execute(
                "SELECT source_path, author, change_note, created_at"
                " FROM strategy_versions WHERE strategy_id=? AND version=?",
                (strategy_id, int(version))).fetchone()
            if row is None:
                return {"error": f"版本不存在: {strategy_id} v{version}"}
            p = Path(row["source_path"])
            note = f"{row['author']}: {row['change_note']}"
    finally:
        conn.close()
    if not p.exists():
        return {"error": f"源文件不存在: {p}"}
    text = _read_source_text(p)
    return {"strategy_id": strategy_id, "version": int(version),
            "note": note, "source_path": str(p), "source": text}


_CLUSTER_SUBS = (
    (re.compile(r"got \d{6}\.\w+"), "got CODE"),
    (re.compile(r"字段 '[^']+'"), "字段 'X'"),
    (re.compile(r"不支持字段 \S+"), "不支持字段 X"),
    (re.compile(r"'[0-9]{6}\.\w{4}'"), "'CODE'"),
    (re.compile(r"Length of values \(\d+\)[^\n]*"), "Length mismatch"),
)


def _cluster_key(error_message: str) -> str:
    """错误信息 → 聚类键（取末行异常 + 变量部分归一化）。"""
    e = (error_message or "").replace("\\n ", "\n").replace("\\n", "\n")
    msgs = re.findall(r"(?:CustomException|Error|Exception): (.+)", e)
    msg = msgs[-1] if msgs else (e.strip().split("\n")[-1] if e.strip() else "EMPTY")
    for rx, repl in _CLUSTER_SUBS:
        msg = rx.sub(repl, msg)
    return msg[:85]


def tool_failure_clusters(limit: int = 20, batch_tag: str = "") -> dict:
    """最近失败运行的聚类分析（每策略取最新 run，仍为 failed 才计入）。

    limit = 返回的聚类条数（分析全量失败行，不截断输入）。
    """
    conn = _ro_conn(_BATCH_DB)
    try:
        q = ("SELECT r.id, r.strategy_id, s.name, r.error_message"
             " FROM batch_runs r JOIN batch_strategies s"
             " ON s.id = r.strategy_id WHERE r.status='failed'"
             " AND r.started_at = (SELECT MAX(started_at) FROM batch_runs r2"
             " WHERE r2.strategy_id = r.strategy_id)")
        params: list = []
        if batch_tag:
            q += " AND r.batch_tag=?"
            params.append(batch_tag)
        rows = _rows(conn.execute(q, params))
    finally:
        conn.close()
    clusters: dict = {}
    for r in rows:
        k = _cluster_key(r["error_message"])
        c = clusters.setdefault(k, {"count": 0, "examples": []})
        c["count"] += 1
        if len(c["examples"]) < 3:
            c["examples"].append({"run_id": r["id"], "name": r["name"]})
    ranked = sorted(clusters.items(), key=lambda kv: -kv[1]["count"])
    top = max(1, min(int(limit), 100))
    return {"failed_strategies": len(rows),
            "clusters": [{"error": k, **v} for k, v in ranked[:top]]}


_FUND_SELECT_COLS = ("code", "report_date", "announce_date", "eps", "revenue",
                     "revenue_yoy", "net_profit", "net_profit_yoy", "bps",
                     "roe", "gross_profit_margin", "debt_to_assets")
_FUND_ORDER_COLS = {c for c in _FUND_SELECT_COLS
                    if c not in ("code", "report_date", "announce_date")}


def tool_fundamentals_query(report_date: str = "", code: str = "",
                            order_by: str = "roe", descending: bool = True,
                            limit: int = 50) -> dict:
    """基本面缓存查询（jq_data.fundamentals_q，按报告期）。

    缺省取最近报告期；order_by 白名单列（roe/revenue/net_profit/…）。
    """
    db = _BASE_DIR / "jq_data.sqlite3"
    if not db.exists():
        return {"error": f"基本面缓存不存在: {db}"}
    if order_by not in _FUND_ORDER_COLS:
        return {"error": f"order_by 仅支持: {sorted(_FUND_ORDER_COLS)}"}
    conn = _ro_conn(db)
    try:
        rd = report_date or conn.execute(
            "SELECT MAX(report_date) FROM fundamentals_q").fetchone()[0]
        if not rd:
            return {"error": "基本面缓存为空"}
        q = (f"SELECT {', '.join(_FUND_SELECT_COLS)} FROM fundamentals_q"
             " WHERE report_date=?")
        params: list = [rd]
        if code:
            q += " AND code=?"
            params.append(str(code).strip().split(".")[0].lower())
        q += f" ORDER BY {order_by} {'DESC' if descending else 'ASC'} LIMIT ?"
        params.append(max(1, min(int(limit), 500)))
        rows = _rows(conn.execute(q, params))
        return {"report_date": rd, "order_by": order_by,
                "returned": len(rows), "rows": rows}
    finally:
        conn.close()


def tool_paper_overview(account_id: str = "") -> dict:
    """paper trading 总览：账户 + 最新净值 + 持仓数 + 最近运行状态。"""
    db = _BASE_DIR / "paper.sqlite3"
    if not db.exists():
        return {"error": f"paper 库不存在: {db}"}
    conn = _ro_conn(db)
    try:
        q = ("SELECT a.id, a.name, a.status, a.initial_capital, a.cash,"
             " a.last_trade_date,"
             " (SELECT COUNT(*) FROM paper_positions p"
             "   WHERE p.account_id=a.id) AS position_count,"
             " (SELECT total_value FROM paper_equity e"
             "   WHERE e.account_id=a.id ORDER BY trade_date DESC LIMIT 1)"
             " AS latest_total_value,"
             " (SELECT return_pct FROM paper_equity e"
             "   WHERE e.account_id=a.id ORDER BY trade_date DESC LIMIT 1)"
             " AS latest_return_pct,"
             " (SELECT trade_date FROM paper_equity e"
             "   WHERE e.account_id=a.id ORDER BY trade_date DESC LIMIT 1)"
             " AS equity_date,"
             " (SELECT status FROM paper_runs r"
             "   WHERE r.account_id=a.id ORDER BY run_date DESC LIMIT 1)"
             " AS last_run_status,"
             " (SELECT run_date FROM paper_runs r"
             "   WHERE r.account_id=a.id ORDER BY run_date DESC LIMIT 1)"
             " AS last_run_date"
             " FROM paper_accounts a")
        params: list = []
        if account_id:
            q += " WHERE a.id=?"
            params.append(account_id)
        rows = _rows(conn.execute(q, params))
        return {"accounts": rows}
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 写路径工具（C1：agent → meridian 编排层；经内部服务 token 鉴权）
# ---------------------------------------------------------------------------

_API_BASE = os.environ.get("MERIDIAN_API_BASE", "http://127.0.0.1:54321")


def _internal_call(method: str, path: str, payload: dict | None = None) -> dict:
    """调 meridian 内部服务 API（urllib stdlib；token 读共享文件）。"""
    import urllib.error
    import urllib.request
    token_path = _BASE_DIR / "vibe_service_token"
    token = token_path.read_text().strip() if token_path.exists() else ""
    if not token:
        raise RuntimeError(
            "内部服务 token 未生成（.local_storage/vibe_service_token）——"
            "backend 首次被 /api/internal 访问时自动生成；先让 backend 起来"
            "并触发一次内部调用")
    url = _API_BASE + path
    body = json.dumps(payload or {}).encode("utf-8")
    req = urllib.request.Request(
        url, data=body, method=method,
        headers={"Content-Type": "application/json",
                 "X-Meridian-Service-Token": token})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:300]
        raise RuntimeError(f"内部 API {path} → HTTP {exc.code}: {detail}")


def tool_trigger_batch(only_failed: bool = True, limit: int | None = None,
                       max_workers: int = 1) -> dict:
    return _internal_call("POST", "/api/internal/batch/start",
                          {"only_failed": bool(only_failed), "limit": limit,
                           "max_workers": max_workers})


def tool_trigger_rerun(strategy_id: str) -> dict:
    return _internal_call("POST",
                          f"/api/internal/strategies/{strategy_id}/run")


def tool_batch_stop() -> dict:
    return _internal_call("POST", "/api/internal/batch/stop")


def tool_apply_strategy_fix(strategy_id: str, new_source: str,
                            change_note: str = "",
                            author: str = "vibe-agent") -> dict:
    """应用策略修复：新代码入版本库（可回滚）并激活，重扫特征。

    修复闭环：get_run_log 诊断 → 生成修复代码 → 本工具入库 →
    trigger_rerun_strategy 验证 → get_run/list_runs 读指标 → 报告。
    """
    return _internal_call(
        "POST", f"/api/internal/strategies/{strategy_id}/fix",
        {"new_source": new_source, "change_note": change_note,
         "author": author})


TOOLS = {
    "batch_status": (tool_batch_status,
                     "meridian 批量回测当前状态（进度/成功/失败计数）",
                     {"type": "object", "properties": {}}),
    "list_strategies": (tool_list_strategies,
                        "聚宽语料策略清单（按分类 runnable/unsupported/… 过滤）",
                        {"type": "object", "properties": {
                            "classification": {"type": "string",
                                               "description": "runnable/unsupported/needs_review/not_strategy，缺省全部"},
                            "limit": {"type": "integer", "default": 50}}}),
    "list_runs": (tool_list_runs,
                  "回测运行历史（可按状态/批次/策略过滤；含收益/回撤/夏普/错误摘要）",
                  {"type": "object", "properties": {
                      "status": {"type": "string", "description": "success/failed/no_trade/running"},
                      "batch_tag": {"type": "string"},
                      "strategy_id": {"type": "string"},
                      "limit": {"type": "integer", "default": 50}}}),
    "get_run": (tool_get_run, "单次回测运行完整详情（error_message 为截断摘要；完整 traceback 用 get_run_log）",
                {"type": "object", "properties": {"run_id": {"type": "string"}},
                 "required": ["run_id"]}),
    "get_run_log": (tool_get_run_log,
                    "读取批量回测 run.log 尾部（含策略层帧/完整调用链——失败诊断第一手证据）",
                    {"type": "object", "properties": {
                        "run_id": {"type": "string"},
                        "tail_chars": {"type": "integer", "default": 20000}},
                     "required": ["run_id"]}),
    "query_market": (tool_query_market,
                     "A股/指数/基金日线行情（rqalpha bundle 只读；symbol 支持 600000/sh600000/600000.XSHG。"
                     "注意：meridian/rqalpha 引擎原生代码格式为 .XSHG/.XSHE——这是聚宽/rqalpha 约定，"
                     "不要转换成 .SH/.SZ；vibe 数据源的 .SH/.SZ 惯例仅适用于 vibe 自带工具）",
                     {"type": "object", "properties": {
                         "symbol": {"type": "string"},
                         "start_date": {"type": "string", "description": "YYYY-MM-DD"},
                         "end_date": {"type": "string"},
                         "fields": {"oneOf": [{"type": "string"},
                                              {"type": "array", "items": {"type": "string"}}],
                                    "description": "缺省 open/high/low/close/volume"},
                         "limit": {"type": "integer", "default": 500}},
                      "required": ["symbol"]}),
    "index_stocks": (tool_index_stocks,
                     "指数成分股快照（本地缓存；当前快照口径，有幸存者偏差）",
                     {"type": "object", "properties": {
                         "index_code": {"type": "string", "description": "如 000300/399101/801010"},
                         "limit": {"type": "integer", "default": 600}},
                      "required": ["index_code"]}),
    # ---- 研究支撑工具（读路径扩展：源码/失败聚类/基本面/paper）----
    "get_strategy_source": (tool_get_strategy_source,
                            "读取聚宽语料策略源码（batch_strategies 清单；分析/改造策略用）",
                            {"type": "object", "properties": {
                                "strategy_id": {"type": "string"},
                                "max_bytes": {"type": "integer", "default": 120000}},
                             "required": ["strategy_id"]}),
    "failure_clusters": (tool_failure_clusters,
                         "批量回测失败聚类分析（每策略最新 failed run 的错误归一化聚类）",
                         {"type": "object", "properties": {
                             "limit": {"type": "integer", "default": 200},
                             "batch_tag": {"type": "string",
                                           "description": "限定批次，缺省跨批次"}}}),
    "fundamentals_query": (tool_fundamentals_query,
                           "基本面缓存查询（按报告期；roe/revenue/net_profit 等排序筛选）",
                           {"type": "object", "properties": {
                               "report_date": {"type": "string",
                                               "description": "YYYY-MM-DD，缺省最近期"},
                               "code": {"type": "string", "description": "6 位代码，缺省全市场"},
                               "order_by": {"type": "string",
                                            "description": "roe/revenue/net_profit/eps/bps/gross_profit_margin/debt_to_assets…"},
                               "descending": {"type": "boolean", "default": True},
                               "limit": {"type": "integer", "default": 50}}}),
    "paper_overview": (tool_paper_overview,
                       "paper trading 总览（账户/最新净值/持仓数/最近运行状态）",
                       {"type": "object", "properties": {
                           "account_id": {"type": "string",
                                          "description": "缺省全部账户"}}}),
    # ---- 写路径（C1：触发 meridian 批量编排；批次锁/状态机由 backend 保护）----
    "trigger_batch": (tool_trigger_batch,
                      "【写操作】启动 meridian 批量回测（默认只跑最近失败项；"
                      "已有批次在跑时会返回冲突）",
                      {"type": "object", "properties": {
                          "only_failed": {"type": "boolean", "default": True},
                          "limit": {"type": "integer"},
                          "max_workers": {"type": "integer", "default": 1}}}),
    "trigger_rerun_strategy": (tool_trigger_rerun,
                               "【写操作】单策略立即重跑（修完兼容层后验证用）",
                               {"type": "object", "properties": {
                                   "strategy_id": {"type": "string"}},
                                "required": ["strategy_id"]}),
    "batch_stop": (tool_batch_stop,
                   "【写操作】请求停止当前批次（当前策略完成后暂停）",
                   {"type": "object", "properties": {}}),
    # ---- AI 自修复闭环（版本库：修复入版本可回滚，语料原始文件只读）----
    "apply_strategy_fix": (tool_apply_strategy_fix,
                           "【写操作】应用策略修复：新代码入版本库并激活"
                           "（自动重扫分类/特征），随后用 trigger_rerun_strategy "
                           "验证。语料原始文件不受影响，版本可查可回退",
                           {"type": "object", "properties": {
                               "strategy_id": {"type": "string"},
                               "new_source": {"type": "string",
                                              "description": "修复后的完整策略源码"},
                               "change_note": {"type": "string",
                                               "description": "变更说明（进版本历史）"}},
                            "required": ["strategy_id", "new_source"]}),
    "list_strategy_versions": (tool_list_strategy_versions,
                               "策略版本历史（v0=语料原始；version/author/change_note/时间/生效标记）",
                               {"type": "object", "properties": {
                                   "strategy_id": {"type": "string"}},
                                "required": ["strategy_id"]}),
    "get_strategy_version": (tool_get_strategy_version,
                             "读取指定版本源码（version=0 → 语料原始文件）",
                             {"type": "object", "properties": {
                                 "strategy_id": {"type": "string"},
                                 "version": {"type": "integer", "default": 0}},
                              "required": ["strategy_id"]}),
}


# ---------------------------------------------------------------------------
# stdio JSON-RPC 2.0 循环
# ---------------------------------------------------------------------------

def _handle(msg: dict):
    method = msg.get("method")
    msg_id = msg.get("id")
    is_notification = msg_id is None

    if method == "initialize":
        result = {
            "protocolVersion": _PROTOCOL_VERSION,
            "capabilities": {"tools": {}},
            "serverInfo": _SERVER_INFO,
        }
        return {"jsonrpc": "2.0", "id": msg_id, "result": result}
    if method == "notifications/initialized" or method == "initialized":
        return None
    if method == "ping":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {}}
    if method == "tools/list":
        tools = [{"name": name, "description": desc, "inputSchema": schema}
                 for name, (_fn, desc, schema) in TOOLS.items()]
        return {"jsonrpc": "2.0", "id": msg_id, "result": {"tools": tools}}
    if method == "tools/call":
        params = msg.get("params") or {}
        name = params.get("name")
        args = params.get("arguments") or {}
        entry = TOOLS.get(name)
        if entry is None:
            return {"jsonrpc": "2.0", "id": msg_id, "result": {
                "content": [{"type": "text",
                             "text": f"未知工具: {name}"}],
                "isError": True}}
        fn = entry[0]
        try:
            out = fn(**args)
            text = json.dumps(out, ensure_ascii=False, default=str)
            if len(text) > _MAX_ROWS * 400:
                text = text[: _MAX_ROWS * 400] + "\n…(截断)"
            return {"jsonrpc": "2.0", "id": msg_id, "result": {
                "content": [{"type": "text", "text": text}],
                "isError": False}}
        except Exception as exc:  # noqa: BLE001
            _log(f"tool {name} error: {exc}")
            return {"jsonrpc": "2.0", "id": msg_id, "result": {
                "content": [{"type": "text",
                             "text": f"{type(exc).__name__}: {exc}"}],
                "isError": True}}
    if is_notification:
        return None
    return {"jsonrpc": "2.0", "id": msg_id, "error": {
        "code": -32601, "message": f"Method not found: {method}"}}


def main() -> None:
    _log(f"starting; base_dir={_BASE_DIR} bundle={_BUNDLE}")
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError as exc:
            sys.stdout.write(json.dumps(
                {"jsonrpc": "2.0", "id": None,
                 "error": {"code": -32700, "message": f"parse error: {exc}"}})
                + "\n")
            sys.stdout.flush()
            continue
        resp = _handle(msg)
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()