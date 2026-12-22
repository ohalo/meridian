# -*- coding: utf-8 -*-
"""语料库清单：扫描策略目录 → 静态分类 → batch_strategies 入库。

扫描规则：
- 递归收集 .py / .txt 文件（跳过隐藏目录、__pycache__、node_modules、.venv）
- 每个文件走 static_scan.scan_file 分类
- source_path 唯一：重复扫描按内容 sha256 判断是否需要重新分类
  （未变化的文件跳过，秒级重扫）
- 每行入库后增量登记统一 strategies 表（registry.upsert_from_batch_row）
"""
from __future__ import annotations

import hashlib
import json
import logging
import uuid
from datetime import datetime
from pathlib import Path

from app.batch.db import batch_transaction
from app.batch.static_scan import scan_file

_logger = logging.getLogger(__name__)

_SCAN_EXTENSIONS = {".py", ".txt"}
_SKIP_DIR_NAMES = {"__pycache__", "node_modules", ".venv", "venv", ".git",
                   ".idea", ".vscode", "dist", "build"}


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def iter_candidate_files(source_dir: str | Path):
    root = Path(source_dir)
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        if path.suffix.lower() not in _SCAN_EXTENSIONS:
            continue
        if any(part in _SKIP_DIR_NAMES for part in path.parts):
            continue
        # 跳过明显的数据/文档文件（xlsx 等已被后缀过滤；这里防超大二进制误入）
        try:
            if path.stat().st_size > 5 * 1024 * 1024:
                continue
        except OSError:
            continue
        yield path


def scan_corpus(source_dir: str, db_config_dict: dict | None = None,
                force: bool = False) -> dict:
    """扫描语料库并入库。返回统计 {total, runnable, unsupported, not_strategy,
    needs_review, unchanged, new}。

    force=True 时忽略 sha256 缓存全量重扫（分类规则更新后使用）。
    """
    from app.batch.registry import upsert_from_batch_row

    root = Path(source_dir)
    if not root.is_dir():
        raise FileNotFoundError(f"目录不存在: {source_dir}")

    stats = {"total": 0, "runnable": 0, "unsupported": 0, "not_strategy": 0,
             "needs_review": 0, "unchanged": 0, "new": 0, "errors": 0}
    now = _now_iso()

    with batch_transaction(db_config_dict=db_config_dict) as db:
        existing = {
            row["source_path"]: row
            for row in db.fetchall(
                "SELECT id, source_path, classification, features "
                "FROM batch_strategies")
        }

    for path in iter_candidate_files(root):
        stats["total"] += 1
        path_str = str(path)
        rel_folder = str(path.parent.relative_to(root)) if path.parent != root else ""
        try:
            digest = _file_sha256(path)
            prev = existing.get(path_str)
            if prev and not force:
                prev_features = json.loads(prev["features"] or "{}")
                if prev_features.get("_sha256") == digest:
                    stats["unchanged"] += 1
                    stats[prev["classification"]] = \
                        stats.get(prev["classification"], 0) + 1
                    continue
            scan = scan_file(path_str)
            features = scan["features"]
            features["_sha256"] = digest
            row_id = prev["id"] if prev else uuid.uuid4().hex
            if not prev:
                stats["new"] += 1
            with batch_transaction(db_config_dict=db_config_dict) as db:
                db.replace_into(
                    "batch_strategies",
                    ["id", "source_path", "folder", "name", "ext", "file_size",
                     "classification", "reasons", "features", "scanned_at",
                     "updated_at"],
                    (row_id, path_str, rel_folder, path.stem, path.suffix.lower(),
                     path.stat().st_size, scan["classification"],
                     json.dumps(scan["reasons"], ensure_ascii=False),
                     json.dumps(features, ensure_ascii=False),
                     now, now),
                )
            # 注意：batch_transaction 的 init 亦触发全量 sync_registry，
            # 大语料库首扫为 O(M²) 热路径（实测 800 文件 ~16s、2000 文件 ~75s）；
            # 后续考虑 batch_transaction 加 init=False 或 sync 增量化。
            try:
                with batch_transaction(db_config_dict=db_config_dict) as db:
                    upsert_from_batch_row(db, row_id)
            except Exception:  # noqa: BLE001 — 行已入库，登记失败不污染扫描统计
                _logger.warning("strategy registry upsert failed for row_id=%s",
                                row_id, exc_info=True)
            stats[scan["classification"]] = stats.get(scan["classification"], 0) + 1
        except Exception:  # noqa: BLE001 — 单文件失败不阻塞全库扫描
            stats["errors"] += 1

    return stats


def list_strategies(db_config_dict: dict | None = None, *,
                    classification: str | None = None, folder: str | None = None,
                    q: str | None = None, limit: int = 100,
                    offset: int = 0) -> tuple[list[dict], int]:
    limit = max(1, min(int(limit or 100), 1000))
    offset = max(0, int(offset or 0))
    where, params = [], []
    if classification:
        where.append("classification = ?")
        params.append(classification)
    if folder:
        where.append("folder LIKE ?")
        params.append(folder.replace("%", r"\%") + "%")
    if q:
        where.append("(name LIKE ? OR source_path LIKE ?)")
        like = f"%{q}%"
        params.extend([like, like])
    clause = (" WHERE " + " AND ".join(where)) if where else ""

    with batch_transaction(db_config_dict=db_config_dict) as db:
        total = db.fetchone(
            f"SELECT COUNT(*) AS n FROM batch_strategies{clause}",
            tuple(params))["n"]
        rows = db.fetchall(
            f"""SELECT * FROM batch_strategies{clause}
                ORDER BY folder, name LIMIT ? OFFSET ?""",
            tuple(params) + (limit, offset))
    out = []
    for row in rows or []:
        row = dict(row)
        row["reasons"] = json.loads(row.pop("reasons", "[]") or "[]")
        features = json.loads(row.pop("features", "{}") or "{}")
        features.pop("_sha256", None)
        row["features"] = features
        out.append(row)
    return out, int(total or 0)


def get_folders(db_config_dict: dict | None = None) -> list[dict]:
    with batch_transaction(db_config_dict=db_config_dict) as db:
        rows = db.fetchall(
            """SELECT folder, COUNT(*) AS n FROM batch_strategies
               GROUP BY folder ORDER BY folder""")
    return [dict(r) for r in rows or []]


def classification_summary(db_config_dict: dict | None = None) -> dict:
    with batch_transaction(db_config_dict=db_config_dict) as db:
        rows = db.fetchall(
            "SELECT classification, COUNT(*) AS n FROM batch_strategies GROUP BY classification")
    return {r["classification"]: int(r["n"]) for r in rows or []}


def get_strategy_by_id(strategy_id: str, db_config_dict: dict | None = None) -> dict | None:
    with batch_transaction(db_config_dict=db_config_dict) as db:
        row = db.fetchone(
            "SELECT * FROM batch_strategies WHERE id = ?", (strategy_id,))
    if not row:
        return None
    row = dict(row)
    row["reasons"] = json.loads(row.pop("reasons", "[]") or "[]")
    features = json.loads(row.pop("features", "{}") or "{}")
    row["features"] = features
    return row