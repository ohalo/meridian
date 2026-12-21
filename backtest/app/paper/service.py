# -*- coding: utf-8 -*-
"""模拟实盘服务层：账户 CRUD、状态查询与运行编排（API 与调度器共用）。

DB 访问模式与 market_data scheduler 一致：
- Flask 请求线程内：db_config_dict=None（走 get_db_connection(db_name='paper')）
- 后台线程（cron / 手动触发的运行线程）：传入序列化的 db_config_dict
"""
from __future__ import annotations

import logging
import re
import threading
import uuid
from contextlib import nullcontext
from datetime import date, datetime

logger = logging.getLogger(__name__)

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_HHMM_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
_PRICE_MODES = ("close", "open")
_STATUSES = ("running", "paused")
_EXECUTION_MODES = ("daily", "minute", "tick")
_MINUTE_INTERVALS = (1, 5, 15)


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


class PaperServiceError(ValueError):
    """业务校验失败（API 层转 400）。"""


class PaperService:
    def __init__(self, db_config_dict: dict | None = None):
        self._db_config_dict = db_config_dict

    def _tx(self):
        from app.paper.db import paper_transaction
        return paper_transaction(db_config_dict=self._db_config_dict)

    def _rx(self):
        """只读连接（查询专用）。

        列表/详情/净值/成交这些接口原先也走 paper_transaction →
        BEGIN IMMEDIATE（写锁）：账户补跑期间前端轮询会排在写事务后面，
        30s busy_timeout 到点整页 500。读走 WAL 快照，与写互不阻塞。
        """
        from app.paper.db import paper_read
        return paper_read(db_config_dict=self._db_config_dict)

    # ---------- 账户 CRUD ----------

    def create_account(self, payload: dict) -> dict:
        name = str(payload.get("name") or "").strip()
        if not name:
            raise PaperServiceError("name 为必填项")
        if len(name) > 64:
            raise PaperServiceError("name 过长（<= 64 字符）")

        # 策略定位：strategy_uuid（统一登记表 id，优先）或 strategy_id（旧语义）。
        # 登记表读取走只读连接（init_registry 确保建表，不触发 sync_registry
        # 全量扫描——建账户不应有登记副作用；同步由 batch 侧入口负责）。
        strategy_uuid = str(payload.get("strategy_uuid") or "").strip()
        strategy_id = str(payload.get("strategy_id") or "").strip()
        if strategy_uuid:
            from app.database import get_db_connection
            from app.batch.registry import (get_by_id, init_registry,
                                            resolve_source)
            with get_db_connection(db_name="batch") as bdb:
                init_registry(bdb)
                reg = get_by_id(bdb, strategy_uuid)
                if not reg:
                    raise PaperServiceError(f"策略不存在: {strategy_uuid}")
                if reg.get("ref_type") != "batch_strategy":
                    # workspace_file：resolve_source 一次完成存在性校验
                    # （工作台文件可读）+ 取 ref_id——别盲插（文件缺失
                    # → 400，与 batch 分支同一 fail-fast 语义）
                    try:
                        reg = resolve_source(bdb, strategy_uuid)["row"]
                    except LookupError as exc:
                        raise PaperServiceError(
                            f"该策略源码不可用: {exc}") from exc
                    strategy_id = reg["ref_id"]
                else:
                    if reg.get("classification") != "runnable":
                        raise PaperServiceError(
                            f"该扫描策略不可运行（classification="
                            f"{reg.get('classification')}），无法加入模拟实盘")
                    # 物化聚宽包装（fail-fast：源不可读/写盘失败 → 400）；
                    # strategy_id = jq_<ref_id>：replay_account 按
                    # strategies/<id>.py 查找包装体，回填 ref_id 本身必挂
                    from app.paper.strategy_source import (
                        batch_wrapper_stem, materialize_batch_wrapper)
                    try:
                        materialize_batch_wrapper(bdb, reg)
                        strategy_id = batch_wrapper_stem(reg)
                    except (LookupError, OSError) as exc:
                        # OSError：TOCTOU（源文件在校验后被删）或写盘失败
                        raise PaperServiceError(
                            f"该扫描策略源码不可用或物化失败: {exc}") from exc
        elif strategy_id:
            # 策略存在性校验（兼容改名映射之外的直接 id）
            from app.backtest.services.runner import load_strategy
            try:
                load_strategy(strategy_id)
            except FileNotFoundError as exc:
                raise PaperServiceError(f"策略不存在: {strategy_id}") from exc
            # 登记表已有该 workspace 行 → 自动补统一 id（尽力而为，
            # 不阻塞建账户；未登记则保持旧语义 uuid=NULL）
            try:
                from app.database import get_db_connection
                from app.batch.registry import init_registry
                with get_db_connection(db_name="batch") as bdb:
                    init_registry(bdb)
                    row = bdb.fetchone(
                        "SELECT id FROM strategies"
                        " WHERE ref_type = 'workspace_file' AND ref_id = ?",
                        (strategy_id,))
                    if row:
                        strategy_uuid = row["id"]
            except Exception:  # noqa: BLE001
                logger.warning("strategy_uuid auto-fill failed: %s",
                               strategy_id, exc_info=True)
        else:
            raise PaperServiceError("strategy_uuid 或 strategy_id 至少填一项")

        execution_mode = str(payload.get("execution_mode") or "daily").strip()
        if execution_mode not in _EXECUTION_MODES:
            raise PaperServiceError(f"execution_mode 必须是 {_EXECUTION_MODES} 之一")
        minute_interval = _parse_minute_interval(payload.get("minute_interval"))
        window_start = str(payload.get("window_start") or "09:15").strip()
        if not _HHMM_RE.match(window_start):
            raise PaperServiceError("window_start 格式应为 HH:MM")
        window_end = str(payload.get("window_end") or "15:30").strip()
        if not _HHMM_RE.match(window_end):
            raise PaperServiceError("window_end 格式应为 HH:MM")
        snapshot_interval_sec = _parse_snapshot_interval(
            payload.get("snapshot_interval_sec"))

        initial_capital = _parse_positive_float(payload.get("initial_capital"),
                                                "initial_capital", default=100000.0)
        start_date = str(payload.get("start_date") or "").strip()
        if not _DATE_RE.match(start_date):
            raise PaperServiceError("start_date 格式应为 YYYY-MM-DD")

        price_mode = str(payload.get("price_mode") or "close").strip()
        if price_mode not in _PRICE_MODES:
            raise PaperServiceError(f"price_mode 必须是 {_PRICE_MODES} 之一")

        commission_rate = _parse_range_float(payload.get("commission_rate"),
                                             "commission_rate", 0.0, 0.01, 0.0003)
        min_commission = _parse_range_float(payload.get("min_commission"),
                                            "min_commission", 0.0, 1000.0, 5.0)
        stamp_tax_rate = _parse_range_float(payload.get("stamp_tax_rate"),
                                            "stamp_tax_rate", 0.0, 0.01, 0.0)
        slippage_bp = _parse_range_float(payload.get("slippage_bp"),
                                         "slippage_bp", 0.0, 500.0, 0.0)
        t_plus_one = 1 if payload.get("t_plus_one", True) in (True, 1, "1", "true", "True") else 0
        lot_size = int(_parse_range_float(payload.get("lot_size"), "lot_size",
                                          1.0, 10000.0, 100.0))
        benchmark = str(payload.get("benchmark") or "").strip() or None
        if benchmark is not None:
            # 全仓规范白名单（与 backtest_api/wrapper_gen 同源）：benchmark
            # 被 f-string 裸插进 config.yml，换行/引号可注入 YAML 键——
            # 建户即拒（消息为 crafted 文案不回显原值），不留到重放期
            from app.backtest.services.runner import BENCHMARK_PATTERN
            if not BENCHMARK_PATTERN.match(benchmark):
                raise PaperServiceError(
                    "benchmark 非法：仅允许 [0-9A-Za-z._-]，长度 1-16")
        status = str(payload.get("status") or "running").strip()
        if status not in _STATUSES:
            raise PaperServiceError(f"status 必须是 {_STATUSES} 之一")

        account_id = uuid.uuid4().hex
        now = _now_iso()
        with self._tx() as db:
            db.execute(
                """INSERT INTO paper_accounts
                   (id, name, strategy_id, strategy_uuid, initial_capital,
                    cash, start_date, last_trade_date, price_mode,
                    commission_rate, min_commission, stamp_tax_rate,
                    slippage_bp, t_plus_one, lot_size, benchmark,
                    execution_mode, minute_interval, window_start, window_end,
                    snapshot_interval_sec, status, created_at, updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (account_id, name, strategy_id, strategy_uuid or None,
                 initial_capital, initial_capital, start_date, None,
                 price_mode, commission_rate, min_commission, stamp_tax_rate,
                 slippage_bp, t_plus_one, lot_size, benchmark,
                 execution_mode, minute_interval, window_start, window_end,
                 snapshot_interval_sec, status, now, now),
            )
        return self.get_account(account_id)

    def list_accounts(self) -> list[dict]:
        with self._rx() as db:
            rows = db.fetchall(
                "SELECT * FROM paper_accounts ORDER BY created_at DESC")
            # 概览复用同一只读连接：账户页每行 6 条聚合查询，
            # 逐账户新开连接在 10+ 账户时就是 60 次连接开销
            accounts = []
            for row in rows or []:
                row = dict(row)
                row["summary"] = self._account_summary(row["id"], db=db)
                accounts.append(row)
        return accounts

    def get_account(self, account_id: str) -> dict | None:
        with self._rx() as db:
            row = db.fetchone(
                "SELECT * FROM paper_accounts WHERE id = ?", (account_id,))
        if not row:
            return None
        row = dict(row)
        row["summary"] = self._account_summary(account_id)
        return row

    def delete_account(self, account_id: str) -> bool:
        with self._tx() as db:
            acct = db.fetchone(
                "SELECT strategy_id FROM paper_accounts WHERE id = ?",
                (account_id,))
            if not acct:
                return False
            strategy_id = acct["strategy_id"]
            # 计划 B：盘中三表清理（intraday_equity/fired/runners——
            # 计划 A 版本只清旧四表，盘中表残留）
            # 计划 C：+paper_positions_daily（同 fd1d9b7 尾项7 的泄漏模式）
            for table in ("paper_positions", "paper_trades", "paper_equity",
                          "paper_runs", "paper_intraday_equity",
                          "paper_fired_schedules", "paper_runners",
                          "paper_positions_daily"):
                db.execute(f"DELETE FROM {table} WHERE account_id = ?",
                           (account_id,))
            db.execute("DELETE FROM paper_accounts WHERE id = ?",
                       (account_id,))
        self._cleanup_jq_mirror(account_id, strategy_id)
        return True

    def _cleanup_jq_mirror(self, account_id: str, strategy_id) -> None:
        """残留 7：账户删除后清理 jq_<ref_id> 镜像三件套
        （strategies/jq_<ref>.py + .meta.json + jq_sources/jq_<ref>.txt）。

        条件清理：仍有其它账户引用同一 strategy_id → 不删（镜像共享，
        误删会断掉对方重放）。strategies 登记表行不动（目录语义，与
        其它功能共享；即便误删也会被下轮 sync_registry 按 batch 行重建）。
        清理失败只 WARNING（账户已删是主事实，镜像残留可人工/再删清理）。
        """
        from app.paper.strategy_source import BATCH_WRAPPER_PREFIX
        if not strategy_id or not str(strategy_id).startswith(
                BATCH_WRAPPER_PREFIX):
            return
        with self._tx() as db:
            others = db.fetchone(
                "SELECT COUNT(*) AS n FROM paper_accounts"
                " WHERE strategy_id = ? AND id != ?",
                (strategy_id, account_id))
            if others and int(others["n"] or 0) > 0:
                return
        try:
            from app.backtest.services.runner import (
                _strategy_meta_path, _strategy_path, _storage_dirs)
            stem = str(strategy_id)
            wrapper = _strategy_path(stem)
            wrapper.unlink(missing_ok=True)
            _strategy_meta_path(wrapper).unlink(missing_ok=True)
            jq_txt = (_storage_dirs()["base"] / "strategies"
                      / "jq_sources" / f"{stem}.txt")
            jq_txt.unlink(missing_ok=True)
        except (OSError, ValueError) as exc:
            logger.warning("jq mirror cleanup failed (account=%s, strategy=%s): %s",
                           account_id, strategy_id, exc)

    def set_status(self, account_id: str, status: str) -> dict:
        if status not in _STATUSES:
            raise PaperServiceError(f"status 必须是 {_STATUSES} 之一")
        with self._tx() as db:
            changed = db.execute(
                """UPDATE paper_accounts SET status = ?, updated_at = ?
                   WHERE id = ?""", (status, _now_iso(), account_id))
            if getattr(changed, "rowcount", 1) == 0:
                return {}
        account = self.get_account(account_id)
        if not account:
            raise PaperServiceError(f"账户不存在: {account_id}")
        return account

    # ---------- 查询 ----------

    def get_positions(self, account_id: str, enrich: bool = False) -> list[dict]:
        """当前持仓。enrich=True 时附带本地缓存的最近收盘价（不发起网络请求）。"""
        with self._rx() as db:
            rows = db.fetchall(
                """SELECT * FROM paper_positions
                   WHERE account_id = ? AND quantity > 0
                   ORDER BY order_book_id""", (account_id,))
            out = [dict(r) for r in rows or []]
            if enrich:
                for row in out:
                    latest = db.fetchone(
                        """SELECT trade_date, close FROM paper_bar_cache
                           WHERE order_book_id = ? AND close IS NOT NULL
                           ORDER BY trade_date DESC LIMIT 1""",
                        (row["order_book_id"],))
                    if latest:
                        row["latest_close"] = latest["close"]
                        row["latest_close_date"] = latest["trade_date"]
                    else:
                        row["latest_close"] = None
                        row["latest_close_date"] = None
        return out

    def get_trades(self, account_id: str, limit: int = 100, offset: int = 0,
                   start_date: str | None = None,
                   end_date: str | None = None) -> list[dict]:
        limit = max(1, min(int(limit or 100), 1000))
        offset = max(0, int(offset or 0))
        query = "SELECT * FROM paper_trades WHERE account_id = ?"
        params: list = [account_id]
        if start_date:
            query += " AND trade_date >= ?"
            params.append(start_date)
        if end_date:
            query += " AND trade_date <= ?"
            params.append(end_date)
        query += " ORDER BY trade_date DESC, created_at DESC LIMIT ? OFFSET ?"
        params += [limit, offset]
        with self._rx() as db:
            rows = db.fetchall(query, tuple(params))
        return [dict(r) for r in rows or []]

    def count_trades(self, account_id: str) -> int:
        with self._rx() as db:
            row = db.fetchone(
                "SELECT COUNT(*) AS n FROM paper_trades WHERE account_id = ?",
                (account_id,))
        return int(row["n"]) if row else 0

    def get_equity(self, account_id: str, start_date: str | None = None,
                   end_date: str | None = None) -> list[dict]:
        query = "SELECT * FROM paper_equity WHERE account_id = ?"
        params: list = [account_id]
        if start_date:
            query += " AND trade_date >= ?"
            params.append(start_date)
        if end_date:
            query += " AND trade_date <= ?"
            params.append(end_date)
        query += " ORDER BY trade_date"
        with self._rx() as db:
            rows = db.fetchall(query, tuple(params))
        return [dict(r) for r in rows or []]

    def get_runs(self, account_id: str, limit: int = 20) -> list[dict]:
        limit = max(1, min(int(limit or 20), 200))
        with self._rx() as db:
            rows = db.fetchall(
                """SELECT * FROM paper_runs WHERE account_id = ?
                   ORDER BY started_at DESC LIMIT ?""", (account_id, limit))
        return [dict(r) for r in rows or []]

    # ---------- 盘中 runner（计划 B） ----------

    def get_intraday(self, account_id: str, limit: int = 320) -> dict | None:
        """盘中视图：账户执行配置 + runner 状态 + 盘中净值点（升序）。

        账户不存在返回 None（API 层转 404）。points 只回当日
        （trade_date = 服务器本地今日）——表保留近 5 天（purge 只在分钟
        模式 runner 内触发），不过滤会混入前日点位（终审 I-1）。上限钳位
        1440（全天分钟点上限），默认 320（≈最近半个交易日的 5 分钟粒度或
        5 分钟级账户全天）。
        """
        # None → 默认 320；显式 0 落入 max(1,...) 钳位（不走默认）
        if limit is None:
            limit = 320
        limit = max(1, min(int(limit), 1440))
        with self._rx() as db:
            acct = db.fetchone(
                """SELECT execution_mode, minute_interval, window_start,
                          window_end, snapshot_interval_sec
                   FROM paper_accounts WHERE id = ?""", (account_id,))
            if not acct:
                return None
            acct = dict(acct)
            runner = db.fetchone(
                "SELECT * FROM paper_runners WHERE account_id = ?",
                (account_id,))
            points = db.fetchall(
                """SELECT minute_dt, total_value, cash, market_value
                   FROM paper_intraday_equity
                   WHERE account_id = ? AND trade_date = ?
                   ORDER BY minute_dt DESC LIMIT ?""",
                (account_id, date.today().isoformat(), limit))
        return {
            "account_id": account_id,
            "execution": acct,
            "runner": dict(runner) if runner else None,
            "points": [dict(p) for p in reversed(points or [])],
        }

    def stop_runner(self, account_id: str) -> dict:
        """请求盘中 runner 退出（runners.status → 'stopping'）。

        runner 循环内 _check_stop ≤60s 感知后直接 _finish(STOPPED) 落库退出
        ——不做当日 settle/收盘估值（settle + after_trading_end 仅在 15:00
        自然收盘路径触发；盘中账户不经 daily 引擎——其查询过滤
        execution_mode='daily'）；进程无响应（心跳超时）由 supervisor
        SIGKILL 兜底（T10）。无 runner 记录 → PaperServiceError（API 转 404）。
        """
        with self._tx() as db:
            row = db.fetchone(
                "SELECT status FROM paper_runners WHERE account_id = ?",
                (account_id,))
            if row is None:
                raise PaperServiceError(f"账户无 runner 记录: {account_id}")
            if row["status"] not in ("running", "starting"):
                return {"account_id": account_id,
                        "runner_status": row["status"], "stoppable": False}
            db.execute(
                """UPDATE paper_runners SET status = 'stopping',
                   message = '手动停止请求（API）' WHERE account_id = ?""",
                (account_id,))
        return {"account_id": account_id, "runner_status": "stopping",
                "stoppable": True}

    def _account_summary(self, account_id: str, db=None) -> dict:
        """账户概览：最新净值、累计收益、持仓数、累计费用、最近一次运行、
        当日与最近模拟日成交笔数。"""
        summary = {
            "latest_date": None,
            "total_value": None,
            "cash": None,
            "market_value": None,
            "return_pct": None,
            "position_count": 0,
            "total_fee": 0.0,
            "trade_count": 0,
            "today_trade_count": 0,
            "latest_trade_count": 0,
            "last_run_status": None,
            "last_run_date": None,
            "last_run_message": None,
            "running": False,
            "runner_status": None,
            "runner_heartbeat": None,
        }
        today = date.today().isoformat()
        with (nullcontext(db) if db is not None else self._rx()) as conn:
            eq = conn.fetchone(
                """SELECT * FROM paper_equity WHERE account_id = ?
                   ORDER BY trade_date DESC LIMIT 1""", (account_id,))
            pos = conn.fetchone(
                """SELECT COUNT(*) AS n FROM paper_positions
                   WHERE account_id = ? AND quantity > 0""", (account_id,))
            fee = conn.fetchone(
                """SELECT COALESCE(SUM(fee), 0) AS s, COUNT(*) AS n
                   FROM paper_trades WHERE account_id = ?""", (account_id,))
            run = conn.fetchone(
                """SELECT status, run_date, message, started_at FROM paper_runs
                   WHERE account_id = ? ORDER BY started_at DESC LIMIT 1""",
                (account_id,))
            runner = conn.fetchone(
                """SELECT status, last_heartbeat FROM paper_runners
                   WHERE account_id = ?""", (account_id,))
            latest_date = eq["trade_date"] if eq else None
            # 当日 + 最近模拟日成交笔数一次聚合（两日期相同时参数去重无副作用）
            tc_rows = conn.fetchall(
                """SELECT trade_date, COUNT(*) AS n FROM paper_trades
                   WHERE account_id = ? AND (trade_date = ? OR trade_date = ?)
                   GROUP BY trade_date""",
                (account_id, today, latest_date or today))
        if eq:
            summary.update({
                "latest_date": eq["trade_date"],
                "total_value": eq["total_value"],
                "cash": eq["cash"],
                "market_value": eq["market_value"],
                "return_pct": eq["return_pct"],
            })
        if pos:
            summary["position_count"] = int(pos["n"] or 0)
        if fee:
            summary["total_fee"] = float(fee["s"] or 0.0)
            summary["trade_count"] = int(fee["n"] or 0)
        for r in tc_rows or []:
            if r["trade_date"] == today:
                summary["today_trade_count"] = int(r["n"] or 0)
            if latest_date and r["trade_date"] == latest_date:
                summary["latest_trade_count"] = int(r["n"] or 0)
        if run:
            summary["last_run_status"] = run["status"]
            summary["last_run_date"] = run["run_date"]
            summary["last_run_message"] = (run["message"] or "")[:300]
            summary["running"] = run["status"] == "running"
        if runner:
            summary["runner_status"] = runner["status"]
            summary["runner_heartbeat"] = runner["last_heartbeat"]
        return summary

    # ---------- 后台运行 ----------

    def start_background_run(self, account_id: str, target_date: str | None = None,
                             mode: str = "manual") -> threading.Thread:
        """在后台线程运行账户模拟（API 手动触发 / 创建后自动补跑）。

        后台线程无 Flask 请求上下文：DB 走序列化的 config_dict；同时把
        current_app 带入线程并 push app context——引擎加载策略需要
        runner.load_strategy（读 current_app.config['BACKTEST_BASE_DIR']）。
        """
        from flask import current_app, has_app_context
        from app.database import DatabaseConfig
        from app.paper.engine import PaperEngine
        config_dict = (self._db_config_dict
                       or DatabaseConfig.from_flask_config("paper").to_dict())
        app = None
        if has_app_context():
            try:
                app = current_app._get_current_object()
            except RuntimeError:
                app = None

        def _worker():
            engine = PaperEngine(config_dict)

            def _run():
                return engine.run_account(account_id, target_date=target_date,
                                          mode=mode, allow_paused=True)

            try:
                if app is not None:
                    with app.app_context():
                        result = _run()
                else:
                    result = _run()
                logger.info("paper background run finished: %s", result)
            except Exception:
                logger.exception("paper background run failed: account=%s", account_id)

        thread = threading.Thread(target=_worker, daemon=True,
                                  name=f"paper-run-{account_id[:8]}")
        thread.start()
        return thread


# ---------- 参数解析帮助 ----------

def _parse_positive_float(value, field: str, default: float | None = None) -> float:
    if value is None or value == "":
        if default is None:
            raise PaperServiceError(f"{field} 为必填项")
        return float(default)
    try:
        result = float(value)
    except (TypeError, ValueError):
        raise PaperServiceError(f"{field} 必须是数字") from None
    if result <= 0:
        raise PaperServiceError(f"{field} 必须大于 0")
    return result


def _parse_range_float(value, field: str, low: float, high: float,
                       default: float) -> float:
    if value is None or value == "":
        return float(default)
    try:
        result = float(value)
    except (TypeError, ValueError):
        raise PaperServiceError(f"{field} 必须是数字") from None
    if result < low or result > high:
        raise PaperServiceError(f"{field} 必须在 [{low}, {high}] 范围内")
    return result


def _parse_minute_interval(value) -> int:
    if value is None or value == "":
        return 1
    try:
        result = int(value)
    except (TypeError, ValueError):
        raise PaperServiceError(
            f"minute_interval 必须是 {_MINUTE_INTERVALS} 之一") from None
    if result not in _MINUTE_INTERVALS:
        raise PaperServiceError(
            f"minute_interval 必须是 {_MINUTE_INTERVALS} 之一")
    return result


def _parse_snapshot_interval(value) -> int:
    if value is None or value == "":
        return 5
    try:
        result = int(value)
    except (TypeError, ValueError):
        raise PaperServiceError("snapshot_interval_sec 必须是整数") from None
    return max(3, result)
