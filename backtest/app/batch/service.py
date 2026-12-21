# -*- coding: utf-8 -*-
"""批量回测服务层：查询编排 + 后台批量触发（API 层调用）。"""
from __future__ import annotations

import json
import logging
import os
import threading
from pathlib import Path

logger = logging.getLogger(__name__)

_DEFAULT_APP_ROOT = str(Path(__file__).resolve().parents[2])


class BatchServiceError(ValueError):
    pass


class StrategyNotFoundError(BatchServiceError):
    """策略两源（batch_strategies / strategies 登记）皆不存在。

    API 层映射 404（区别于 BatchServiceError 的业务拒绝 409）；
    internal_api 等兜底 except Exception 的调用方不受影响。
    """


# 运行记录双源 JOIN：语料策略（batch_strategies 行）与工作台策略
# （strategies 登记行，ref_id=文件名 stem）的 run 都以 r.strategy_id 落
# batch_runs，但工作台 run 没有语料行——INNER JOIN 会把它们整体隐形
# （批量页看不到刚启动的任务）。LEFT JOIN 双源保证可见性；count 与 rows
# 查询必须共用本片段（total 与 items 结构一致）。strategies 有
# UNIQUE(ref_type, ref_id)，LEFT JOIN 至多命中一行，不会放大行数。
_RUNS_JOIN_SQL = """
                    FROM batch_runs r
                    LEFT JOIN batch_strategies s ON s.id = r.strategy_id
                    LEFT JOIN strategies ws ON ws.ref_type = 'workspace_file'
                        AND ws.ref_id = r.strategy_id"""

# 名称回退链：语料名 → 工作台登记名 → strategy_id 本身
_RUN_NAME_SQL = "COALESCE(s.name, ws.name, r.strategy_id)"


def _row_to_run(row: dict) -> dict:
    row = dict(row)
    return row


class BatchService:
    def __init__(self, db_config_dict: dict | None = None):
        self._db_config_dict = db_config_dict

    def _tx(self):
        from app.batch.db import batch_transaction
        return batch_transaction(db_config_dict=self._db_config_dict)

    # ---------- 清单 ----------

    def scan(self, source_dir: str, force: bool = False) -> dict:
        from app.batch.inventory import scan_corpus
        if not source_dir or not str(source_dir).strip():
            raise BatchServiceError("source_dir 为必填项")
        return scan_corpus(str(source_dir).strip(),
                           db_config_dict=self._db_config_dict, force=force)

    def list_strategies(self, *, classification=None, folder=None, q=None,
                        limit=100, offset=0) -> tuple[list[dict], int]:
        from app.batch.inventory import list_strategies
        return list_strategies(self._db_config_dict, classification=classification,
                               folder=folder, q=q, limit=limit, offset=offset)

    def folders(self) -> list[dict]:
        from app.batch.inventory import get_folders
        return get_folders(self._db_config_dict)

    def get_strategy(self, strategy_id: str) -> dict | None:
        """单个策略详情（含分类原因与特征）。"""
        from app.batch.inventory import get_strategy_by_id
        return get_strategy_by_id(strategy_id, db_config_dict=self._db_config_dict)

    def get_strategy_source(self, strategy_id: str) -> dict:
        """读取策略源码（内容 + 元信息）。超 1MB 截断并标记。"""
        from app.batch.inventory import get_strategy_by_id
        from app.batch.jq_compat import read_source_text
        strategy = get_strategy_by_id(strategy_id,
                                      db_config_dict=self._db_config_dict)
        if not strategy:
            return None
        path = strategy["source_path"]
        max_bytes = 1024 * 1024
        try:
            size = os.path.getsize(path)
        except OSError as exc:
            # 收口：OSError 原文带绝对路径（且经 400 响应回显）——路径/errno
            # 细节只进日志，BatchServiceError 消息通用化
            logger.exception('策略源码文件不可读: %s', path)
            raise BatchServiceError('源码文件不可读或不存在') from exc
        truncated = size > max_bytes
        if truncated:
            with open(path, "rb") as f:
                raw = f.read(max_bytes)
            content = raw.decode("utf-8", errors="replace")
        else:
            content = read_source_text(path)
        lines = content.splitlines()
        return {
            "content": content,
            "line_count": len(lines),
            "file_size": size,
            "truncated": truncated,
            "source_path": path,
        }

    def get_strategy_runs(self, strategy_id: str, limit: int = 20) -> list[dict]:
        """该策略的全部运行历史（新→旧）。"""
        limit = max(1, min(int(limit or 20), 100))
        with self._tx() as db:
            rows = db.fetchall(
                """SELECT * FROM batch_runs WHERE strategy_id = ?
                   ORDER BY started_at DESC LIMIT ?""",
                (strategy_id, limit))
        return [dict(r) for r in rows or []]

    def get_run_log(self, run_id: str, max_bytes: int = 512 * 1024) -> dict | None:
        """读取一次运行的 run.log（默认取尾部 512KB；执行中可并发读）。

        返回 {exists, content, size, truncated, log_path, status}。
        """
        with self._tx() as db:
            row = db.fetchone(
                "SELECT job_id, run_dir, status, error_message "
                "FROM batch_runs WHERE id = ?", (run_id,))
        if not row:
            return None
        result = {
            "run_id": run_id,
            "status": row["status"],
            "error_message": row["error_message"],
            "exists": False,
            "content": "",
            "size": 0,
            "truncated": False,
            "log_path": None,
        }
        run_dir = row["run_dir"]
        if not run_dir:
            return result
        log_path = Path(run_dir) / "run.log"
        result["log_path"] = str(log_path)
        if not log_path.exists():
            return result
        size = log_path.stat().st_size
        result["size"] = size
        with open(log_path, "rb") as f:
            if size > max_bytes:
                f.seek(-max_bytes, os.SEEK_END)
                data = f.read()
                result["truncated"] = True
            else:
                data = f.read()
        result["content"] = data.decode("utf-8", errors="replace")
        result["exists"] = True
        return result

    def summary(self) -> dict:
        """清单分类汇总 + 执行状态汇总。"""
        from app.batch.inventory import classification_summary
        inv = classification_summary(self._db_config_dict)
        with self._tx() as db:
            run_rows = db.fetchall(
                "SELECT status, COUNT(*) AS n FROM batch_runs GROUP BY status")
            # 最新 run 汇总同样 LEFT JOIN 双源：工作台策略的 run 不再隐形。
            # 相关子查询取每策略「started_at 最新、同秒按 id DESC」的唯一
            # 一行——MAX(started_at) JOIN 在同秒并列行时会双计
            latest = db.fetchall(
                f"""SELECT r.*, {_RUN_NAME_SQL} AS name{_RUNS_JOIN_SQL}
                    WHERE r.id = (SELECT r2.id FROM batch_runs r2
                                  WHERE r2.strategy_id = r.strategy_id
                                  ORDER BY r2.started_at DESC, r2.id DESC
                                  LIMIT 1)""")
        runs = {r["status"]: int(r["n"]) for r in run_rows or []}
        # 每个策略的最新一次执行 → 成功/失败统计 + 收益分布
        latest_runs = [dict(r) for r in latest or []]
        succeeded = [r for r in latest_runs if r["status"] == "success"
                     and r.get("total_return") is not None]
        returns = sorted(float(r["total_return"]) for r in succeeded)
        top = sorted(succeeded, key=lambda r: float(r["total_return"] or 0),
                     reverse=True)[:10]
        return {
            "inventory": inv,
            "runs": runs,
            "latest_status_counts": {
                "success": len([r for r in latest_runs if r["status"] == "success"]),
                "failed": len([r for r in latest_runs if r["status"] == "failed"]),
                "no_trade": len([r for r in latest_runs if r["status"] == "no_trade"]),
                "running": len([r for r in latest_runs if r["status"] == "running"]),
            },
            "return_stats": {
                "count": len(returns),
                "avg": sum(returns) / len(returns) if returns else None,
                "median": returns[len(returns) // 2] if returns else None,
                "max": returns[-1] if returns else None,
                "min": returns[0] if returns else None,
                "positive_ratio": (len([x for x in returns if x > 0]) / len(returns)
                                   if returns else None),
            },
            "top10": [{
                "strategy_id": r["strategy_id"],
                "name": r.get("name"),
                "total_return": r.get("total_return"),
            } for r in top],
        }

    # ---------- 执行结果 ----------

    def list_runs(self, *, status=None, q=None, folder=None,
                  limit=50, offset=0) -> tuple[list[dict], int]:
        limit = max(1, min(int(limit or 50), 500))
        offset = max(0, int(offset or 0))
        where, params = [], []
        if status:
            where.append("r.status = ?")
            params.append(status)
        if folder:
            # folder 是语料清单概念：工作台 run 的 s.folder 为 NULL，被该
            # 过滤天然排除（目录筛选只命中语料行，语义正确）
            where.append("s.folder LIKE ?")
            params.append(folder.replace("%", r"\%") + "%")
        if q:
            # 名称搜索走与展示一致的 COALESCE 回退链（可命中工作台策略名）
            where.append(f"({_RUN_NAME_SQL} LIKE ? OR s.source_path LIKE ?)")
            like = f"%{q}%"
            params.extend([like, like])
        clause = (" WHERE " + " AND ".join(where)) if where else ""
        with self._tx() as db:
            total = db.fetchone(
                f"""SELECT COUNT(*) AS n{_RUNS_JOIN_SQL}{clause}""",
                tuple(params))["n"]
            rows = db.fetchall(
                f"""SELECT r.*, {_RUN_NAME_SQL} AS name, s.folder,
                       s.source_path, s.classification{_RUNS_JOIN_SQL}
                    {clause}
                    ORDER BY r.started_at DESC, r.id DESC
                    LIMIT ? OFFSET ?""",
                tuple(params) + (limit, offset))
        return [_row_to_run(r) for r in rows or []], int(total or 0)

    def get_run(self, run_id: str) -> dict | None:
        # T6 补登记键：strategy_uuid = 登记表 id。batch_runs.strategy_id
        # 双源语义（语料 id / 工作台 stem）→ 同 SQL 追加登记表 LEFT JOIN，
        # COALESCE 语料登记优先、工作台兜底（与 _RUN_NAME_SQL 同序）；
        # UNIQUE(ref_type, ref_id) 保证至多各一行，不放大行数、无 N+1。
        # 仅报告详情侧（get_run）携带；list_runs 列表侧不带（任务钉定）。
        with self._tx() as db:
            row = db.fetchone(
                f"""SELECT r.*, {_RUN_NAME_SQL} AS name, s.folder,
                       s.source_path, COALESCE(bs.id, ws.id) AS strategy_uuid
                       {_RUNS_JOIN_SQL}
                       LEFT JOIN strategies bs ON bs.ref_type = 'batch_strategy'
                           AND bs.ref_id = r.strategy_id
                    WHERE r.id = ?""", (run_id,))
        return _row_to_run(row) if row else None

    def latest_run_by_strategy(self, strategy_id: str) -> dict | None:
        with self._tx() as db:
            row = db.fetchone(
                """SELECT * FROM batch_runs WHERE strategy_id = ?
                   ORDER BY started_at DESC LIMIT 1""", (strategy_id,))
        return _row_to_run(row) if row else None

    def progress(self) -> dict:
        from app.batch.runner import is_batch_running
        with self._tx() as db:
            rows = db.fetchall("SELECT state_key, value FROM batch_state")
        state = {}
        for row in rows or []:
            try:
                state[row["state_key"]] = json.loads(row["value"])
            except (TypeError, ValueError):
                state[row["state_key"]] = row["value"]
        state["batch_running"] = is_batch_running()
        return state

    # ---------- 触发 ----------

    def start_batch(self, *, only_failed: bool = False, limit: int | None = None,
                    source_dir: str | None = None, max_workers: int = 1,
                    strategy_ids: list[str] | None = None,
                    start_date: str | None = None,
                    end_date: str | None = None,
                    cash: float | None = None) -> dict:
        from app.batch.runner import (is_batch_running, range_inverted,
                                      validate_strategy_ids)
        if is_batch_running():
            raise BatchServiceError("已有批量回测在执行中")
        if source_dir and str(source_dir).strip():
            # 启动前先扫描入库（增量，秒级）
            self.scan(str(source_dir).strip())

        # Flask 上下文快照（后台线程无上下文）
        from flask import current_app, has_app_context
        from app.database import DatabaseConfig
        from app.batch.db import get_batch_db_path
        from app.batch.runner import BatchRunner

        if not has_app_context():
            raise BatchServiceError("start_batch 需要在 Flask 上下文内调用")
        if strategy_ids is not None:
            # 空列表显式拒绝：不得静默回落全量（误传 [] 会触发全量批量）
            if not strategy_ids:
                raise BatchServiceError(
                    "strategy_ids 为空列表：请至少提供一个策略 id")
            # 同步前置校验：非法/不可运行/裸 jq 工作台 id 立即抛
            # BatchServiceError（API 层映射 409），不等后台 _worker 才失败。
            # workspace_file 源码校验需读文件（load_strategy 依赖
            # current_app），故置于上下文检查之后。
            try:
                validate_strategy_ids(strategy_ids)
            except ValueError as exc:
                raise BatchServiceError(str(exc)) from exc
        app = current_app._get_current_object()
        cfg = {key: current_app.config.get(key) for key in (
            "DB_TYPE", "BACKTEST_BASE_DIR", "RQALPHA_BUNDLE_PATH",
            "RQALPHA_COMMAND", "BATCH_START_DATE", "BATCH_END_DATE",
            "BATCH_CASH", "BATCH_RUN_TIMEOUT")}

        # 显式覆盖优先于配置默认（None = 沿用配置）。生效值回写快照：
        # cfg 即 worker 实际所用（BatchRunner 构造入参），override 生效时
        # 快照必须反映真实值，避免审计/排查口径漂移。
        # cash 守卫对 eff_cash 生效（override 与配置侧一并覆盖）：直调
        # service 绕过 API 400 层可能传数字字符串（先 float 归一，非法
        # → BatchServiceError 而非 TypeError→500）；配置侧 falsy 沿用
        # 默认、非正（含负数配置）同样拒绝；同时防止 falsy 0 回写快照后
        # 被 worker 的 `or 默认值` 复活
        raw_cash = (cash if cash is not None
                    else (cfg.get("BATCH_CASH") or 1000000))
        try:
            eff_cash = float(raw_cash)
        except (TypeError, ValueError):
            raise BatchServiceError("cash 必须为正数")
        if not eff_cash > 0:
            raise BatchServiceError("cash 必须为正数")
        eff_start = str(start_date or cfg.get("BATCH_START_DATE")
                        or "2026-01-01")
        eff_end = str(end_date or cfg.get("BATCH_END_DATE") or "2026-12-11")
        if range_inverted(eff_start, eff_end):
            # 生效区间倒置（含显式 start > 配置默认 end 的混合情形）：
            # 归一化比较后同步拒绝，不拉 worker、不落 batch_runs
            # （API 映射 409）
            raise BatchServiceError(
                f"start_date 不能晚于 end_date: {eff_start} > {eff_end}")
        cfg["BATCH_START_DATE"] = eff_start
        cfg["BATCH_END_DATE"] = eff_end
        cfg["BATCH_CASH"] = eff_cash

        def _worker():
            try:
                with app.app_context():
                    runner = BatchRunner(
                        db_config_dict=DatabaseConfig.from_flask_config(
                            "batch").to_dict(),
                        base_dir=str(cfg.get("BACKTEST_BASE_DIR") or ""),
                        bundle_path=str(cfg.get("RQALPHA_BUNDLE_PATH") or ""),
                        app_root=os.environ.get("BACKTEST_APP_ROOT", "")
                        or _DEFAULT_APP_ROOT,
                        start_date=str(cfg.get("BATCH_START_DATE") or "2026-01-01"),
                        end_date=str(cfg.get("BATCH_END_DATE") or "2026-12-11"),
                        cash=float(cfg.get("BATCH_CASH") or 1000000),
                        timeout_seconds=int(cfg.get("BATCH_RUN_TIMEOUT") or 900),
                    )
                    summary = runner.run_batch(only_failed=only_failed,
                                               limit=limit,
                                               max_workers=max_workers,
                                               strategy_ids=strategy_ids,
                                               start_date=start_date,
                                               end_date=end_date,
                                               cash=cash)
                    logger.info("batch finished: %s", summary)
            except Exception:
                logger.exception("batch worker crashed")

        threading.Thread(target=_worker, daemon=True,
                         name="batch-runner").start()
        return {"ok": True, "message": "批量回测已在后台启动"}

    def stop_batch(self) -> dict:
        from app.batch.runner import request_stop, is_batch_running
        if not is_batch_running():
            raise BatchServiceError("当前没有执行中的批量回测")
        request_stop()
        return {"ok": True, "message": "已发送停止请求（当前策略完成后暂停）"}

    def rerun_strategy(self, strategy_id: str) -> dict:
        from app.batch.runner import is_batch_running, BatchRunner
        if is_batch_running():
            raise BatchServiceError("批量回测执行中，请等待完成或先停止")
        from flask import current_app, has_app_context
        if not has_app_context():
            raise BatchServiceError("rerun 需要在 Flask 上下文内调用")

        # 策略存在性在返回之前同步解析（不得先 ok:true 再在 worker 里
        # 静默空转）：语料行可重跑；工作台策略明确拒绝（BatchServiceError
        # → API 409）；两源皆无 → StrategyNotFoundError（→ API 404）
        strategy = self._get_strategy_row(strategy_id)
        if strategy is None:
            with self._tx() as db:
                workspace = db.fetchone(
                    "SELECT id FROM strategies"
                    " WHERE ref_type = 'workspace_file' AND ref_id = ?",
                    (strategy_id,))
            if workspace:
                raise BatchServiceError(
                    "工作台策略暂不支持单策略重跑，请在策略中心勾选后批量启动")
            raise StrategyNotFoundError(f"策略不存在: {strategy_id}")

        app = current_app._get_current_object()

        def _worker():
            try:
                with app.app_context():
                    from app.database import DatabaseConfig
                    runner = BatchRunner(
                        db_config_dict=DatabaseConfig.from_flask_config(
                            "batch").to_dict(),
                        base_dir=str(current_app.config.get("BACKTEST_BASE_DIR")),
                        bundle_path=str(current_app.config.get("RQALPHA_BUNDLE_PATH")),
                        app_root=os.environ.get("BACKTEST_APP_ROOT", "")
                        or _DEFAULT_APP_ROOT,
                        start_date=str(current_app.config.get("BATCH_START_DATE")
                                       or "2026-01-01"),
                        end_date=str(current_app.config.get("BATCH_END_DATE")
                                     or "2026-12-11"),
                        cash=float(current_app.config.get("BATCH_CASH") or 1000000),
                        timeout_seconds=int(current_app.config.get(
                            "BATCH_RUN_TIMEOUT") or 900),
                    )
                    result = runner.run_one(strategy)
                    logger.info("rerun finished: %s", result.get("status"))
            except Exception:
                logger.exception("rerun worker crashed: %s", strategy_id)

        threading.Thread(target=_worker, daemon=True,
                         name=f"batch-rerun-{strategy_id[:8]}").start()
        return {"ok": True, "message": "已触发重跑"}

    def _get_strategy_row(self, strategy_id: str) -> dict | None:
        with self._tx() as db:
            row = db.fetchone(
                "SELECT * FROM batch_strategies WHERE id = ?", (strategy_id,))
        return dict(row) if row else None