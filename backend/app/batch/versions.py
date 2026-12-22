# -*- coding: utf-8 -*-
"""策略版本库（AI 自修复闭环的持久层）。

设计（2026-12-15）：
- 语料原始文件只读不动；修复代码写入
  ``<BACKTEST_BASE_DIR>/strategy_versions/<strategy_id>/v<N>.py``；
- ``batch_strategies.active_version`` 指向生效版本（0 = 语料原始）；
- 版本行含 author/change_note/sha256/created_at——「什么时候的代码」可查；
- 应用修复时用新源码重扫（static_scan.scan_file）刷新
  classification/reasons/features（benchmark/order_cost 随之更新）。

写路径统一走内部服务 API（/api/internal/strategies/<id>/fix）→
本模块；MCP/agent 与前端共用同一入口。
"""
from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime
from pathlib import Path

from app.batch.db import batch_transaction


def _versions_dir(strategy_id: str) -> Path:
    import os
    base = Path(os.environ.get("BACKTEST_BASE_DIR")
                or Path(__file__).resolve().parents[2] / ".local_storage")
    return base / "strategy_versions" / str(strategy_id)


def effective_source_path(db, row) -> Path:
    """策略生效源码路径：active_version>0 → 版本文件，否则语料原始。

    版本行缺失时回退原始文件（防御：库手动删改）。
    """
    try:
        version = int(row.get("active_version") or 0)
    except (TypeError, ValueError, AttributeError):
        version = 0
    original = Path(row["source_path"])
    if version <= 0:
        return original
    vr = db.fetchone(
        "SELECT source_path FROM strategy_versions"
        " WHERE strategy_id=? AND version=?", (row["id"], version))
    if vr:
        p = Path(dict(vr)["source_path"])
        if p.exists():
            return p
    return original


def apply_strategy_fix(strategy_id: str, new_source: str,
                       change_note: str = "", author: str = "agent") -> dict:
    """把修复代码写入版本库并激活；重扫刷新分类/特征。返回版本信息。

    Raises:
        KeyError: 策略不存在。
    """
    if not str(new_source or "").strip():
        raise ValueError("new_source 不能为空")
    from app.batch import static_scan

    with batch_transaction() as db:
        row = db.fetchone(
            "SELECT id FROM batch_strategies WHERE id=?", (strategy_id,))
        if not row:
            raise KeyError(f"策略不存在: {strategy_id}")

        cur = db.fetchone(
            "SELECT COALESCE(MAX(version), 0) AS max_v FROM strategy_versions"
            " WHERE strategy_id=?", (strategy_id,))
        version = int(dict(cur)["max_v"]) + 1

        vdir = _versions_dir(strategy_id)
        vdir.mkdir(parents=True, exist_ok=True)
        vpath = vdir / f"v{version}.py"
        vpath.write_text(new_source, encoding="utf-8")
        sha = hashlib.sha256(new_source.encode("utf-8")).hexdigest()
        now = datetime.now().isoformat(timespec="seconds")

        db.replace_into(
            "strategy_versions",
            ["id", "strategy_id", "version", "source_path", "sha256",
             "author", "change_note", "created_at"],
            (uuid.uuid4().hex, strategy_id, version, str(vpath), sha,
             author, change_note, now))

        # 重扫新源码：分类/原因/特征（benchmark/order_cost）随版本刷新
        scan = static_scan.scan_file(str(vpath))
        db.execute(
            "UPDATE batch_strategies SET active_version=?, classification=?,"
            " reasons=?, features=?, file_size=?, updated_at=? WHERE id=?",
            (version, scan["classification"],
             json.dumps(scan["reasons"], ensure_ascii=False),
             json.dumps(scan["features"], ensure_ascii=False),
             vpath.stat().st_size, now, strategy_id))

    return {"strategy_id": strategy_id, "version": version,
            "source_path": str(vpath), "sha256": sha, "author": author,
            "change_note": change_note, "created_at": now,
            "classification": scan["classification"],
            "reasons": scan["reasons"], "features": scan["features"]}


def list_versions(strategy_id: str) -> list[dict]:
    """版本历史（升序）：version/author/change_note/sha256/created_at。"""
    with batch_transaction() as db:
        rows = db.fetchall(
            "SELECT version, author, change_note, sha256, source_path,"
            " created_at FROM strategy_versions WHERE strategy_id=?"
            " ORDER BY version", (strategy_id,))
        active = db.fetchone(
            "SELECT active_version FROM batch_strategies WHERE id=?",
            (strategy_id,))
    active_v = 0
    if active:
        try:
            active_v = int(dict(active)["active_version"])
        except (TypeError, ValueError, KeyError):
            active_v = 0
    return [{**dict(r), "is_active": int(dict(r)["version"]) == active_v}
            for r in (rows or [])]


def get_version_source(strategy_id: str, version: int) -> str:
    """指定版本源码；版本不存在抛 KeyError。"""
    with batch_transaction() as db:
        row = db.fetchone(
            "SELECT source_path FROM strategy_versions"
            " WHERE strategy_id=? AND version=?", (strategy_id, int(version)))
    if not row:
        raise KeyError(f"版本不存在: {strategy_id} v{version}")
    p = Path(dict(row)["source_path"])
    return p.read_text(encoding="utf-8", errors="replace")