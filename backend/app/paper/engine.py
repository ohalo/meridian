# -*- coding: utf-8 -*-
"""模拟实盘引擎：按交易日推进策略模拟。

一次 run_account 的流程：
1. 取账户配置，恢复虚拟账户状态（现金 / 持仓）
2. 计算待模拟交易日区间：(last_trade_date, target_date]，
   target_date 默认 = 基准指数最近有行情的交易日（<= 今天）
3. 注入 rqalpha.api shim，exec 策略代码，调用 init(context) 一次
4. 逐交易日：T+1 交收 → 更新当日价格 → handle_bar(context, bar_dict)
   → 订单按当日收盘价（或开盘价模式）撮合 → 原子落库
   （trades / positions / equity / 账户现金与 last_trade_date 同一事务）
5. 写运行记录（paper_runs：状态、成交数、策略 stdout、拒单原因）

语义说明（与 rqalpha 回测的差异，v1 约定）：
- init 在本次 run 开始时调用一次；补跑（catchup）模式下 context 跨日保持
  （与回测一致）；每日定时运行（single）模式下每天重新 init——策略应把
  每日逻辑放在 handle_bar，init 保持幂等（现有策略均满足）。
- 成交价 = 当日收盘价（price_mode='close'，与日线回测撮合语义一致）
  或当日开盘价（price_mode='open'，接近原 QMT 策略 09:30 开盘成交）。
- 不模拟涨跌停/集合竞价；停牌（当日无 bar）自动拒单并记录原因。
- 策略执行期间持有进程级 _SHIM_LOCK：同一时刻只运行一个账户的策略代码。
"""
from __future__ import annotations

import io
import logging
import threading
import traceback
import types
import uuid
from contextlib import redirect_stdout
from datetime import date, datetime, timedelta

from app.paper.broker import PaperBroker, PaperPosition
from app.paper.data_provider import DailyBarProvider, _parse_date
from app.paper.rqalpha_shim import SimSession, _SHIM_LOCK, rqalpha_shim_installed

logger = logging.getLogger(__name__)

DEFAULT_BENCHMARK = "000300.XSHG"
_MESSAGE_MAX_CHARS = 4000

_ACCOUNT_LOCKS: dict[str, threading.Lock] = {}
_LOCK_REGISTRY = threading.Lock()


class PaperAccountBusy(RuntimeError):
    """账户已有运行中的模拟任务。"""


class PaperAccountNotFound(RuntimeError):
    pass


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _truncate(text: str, limit: int = _MESSAGE_MAX_CHARS) -> str:
    if text is None:
        return ""
    text = str(text)
    return text if len(text) <= limit else text[:limit] + f"...[截断，共{len(text)}字符]"


def _get_account_lock(account_id: str) -> threading.Lock:
    with _LOCK_REGISTRY:
        lock = _ACCOUNT_LOCKS.get(account_id)
        if lock is None:
            lock = threading.Lock()
            _ACCOUNT_LOCKS[account_id] = lock
        return lock


def is_account_busy(account_id: str) -> bool:
    """账户是否已有模拟任务在运行（API 层做 409 预判；引擎锁仍保证最终互斥）。"""
    return _get_account_lock(account_id).locked()


class PaperEngine:
    def __init__(self, db_config_dict: dict | None = None):
        # None → 依赖 Flask 上下文（API 请求线程内使用）
        self._db_config_dict = db_config_dict

    # ---------- DB 帮助 ----------

    def _tx(self):
        from app.paper.db import paper_transaction
        return paper_transaction(db_config_dict=self._db_config_dict)

    def _load_account(self, db, account_id: str) -> dict | None:
        return db.fetchone(
            "SELECT * FROM paper_accounts WHERE id = ?", (account_id,))

    # ---------- 主入口 ----------

    def run_account(self, account_id: str, target_date: str | None = None,
                    mode: str = "auto", allow_paused: bool = False) -> dict:
        """运行（或补跑）一个模拟账户，返回 run 摘要 dict。

        target_date: 'YYYY-MM-DD'，缺省自动取基准指数最近交易日（<= 今天）。
        mode: auto（按区间长度决定 catchup/single）| catchup | single | manual。
        allow_paused: True 时暂停中的账户也可手动运行（API 手动触发用）。
        """
        lock = _get_account_lock(account_id)
        if not lock.acquire(blocking=False):
            raise PaperAccountBusy(f"账户 {account_id} 已有模拟任务在运行")
        try:
            return self._run_account_locked(account_id, target_date, mode, allow_paused)
        finally:
            lock.release()

    def _run_account_locked(self, account_id, target_date, mode, allow_paused) -> dict:
        with self._tx() as db:
            account = self._load_account(db, account_id)
        if not account:
            raise PaperAccountNotFound(f"账户不存在: {account_id}")
        if account["status"] != "running" and not allow_paused:
            return {"account_id": account_id, "status": "skipped",
                    "message": "账户已暂停", "trades": 0, "run_id": None}

        # 盘中模式（minute/tick）由 supervisor 在交易时段拉起 intraday runner
        # 驱动，不走本模块的日线补跑：其策略多为 jq handle_data / run_daily，
        # 进程内 shim 要求 handle_bar，误判必失败（前端误显示"运行失败"）。
        # 这里写一条 success 运行记录说明情况：既让 last_run_status 正确反映
        # "无需补跑"，又不触碰账户净值/持仓（盘中撮合由 runner 独立负责）。
        # 真正想推进历史行情时，用 daily 账户或 jq_replay 的语料策略。
        if str(account.get("execution_mode") or "daily") in ("minute", "tick"):
            run_id = uuid.uuid4().hex
            started_at = _now_iso()
            return self._finish_run(
                run_id, account_id, started_at[:10], "success",
                started_at, _now_iso(), 0,
                "盘中模式账户由交易时段的模拟 runner 驱动（9:30-15:00 按实时快照撮合）；"
                "无需手动日线补跑，本条记录仅表示该账户不需补跑、非策略运行失败。",
                mode)

        # 聚宽风格策略（jq_compat 包装）依赖真实 rqalpha 运行环境，
        # 进程内 shim 无法承载 → 走 rqalpha 子进程重放后端。
        # 源码解析走 strategy_source（统一 id 优先，旧 strategy_id 兼容）；
        # 分流仍按代码内容标记（JQ_MARKER），对 jq 账户行为不变。
        from app.paper.jq_replay import is_jq_strategy_code, replay_account
        from app.paper.strategy_source import load_code_for_account
        try:
            _code = load_code_for_account(account)
        except (FileNotFoundError, LookupError) as exc:
            # 源码不可用：记录原因后按非 jq 走进程内路径——第二加载点
            # 会对同一异常落 failed 运行记录（paper_runs 契约）
            logger.warning("paper run strategy code unavailable: "
                           "account=%s: %s", account_id, exc)
            _code = ""
        if is_jq_strategy_code(_code):
            return replay_account(self._db_config_dict, account,
                                  target_date=target_date)

        provider = DailyBarProvider(self._db_config_dict)
        benchmark = account.get("benchmark") or DEFAULT_BENCHMARK
        today = date.today()

        run_id = uuid.uuid4().hex
        started_at = _now_iso()

        # ---- 计算目标日与待模拟区间 ----
        try:
            if target_date:
                target = _parse_date(target_date)
            else:
                latest = provider.latest_trade_date(benchmark, today)
                target = _parse_date(latest) if latest else today
        except Exception as exc:  # noqa: BLE001 — 行情源全不可用时显式记失败
            return self._finish_run(run_id, account_id, _fmt(today), "failed",
                                    started_at, _now_iso(), 0,
                                    f"目标日计算失败（行情源均不可用）: {exc}", mode)

        last = account.get("last_trade_date")
        range_start = (_parse_date(last) + timedelta(days=1)) if last \
            else _parse_date(account["start_date"])

        if range_start > target:
            return self._finish_run(run_id, account_id, _fmt(target), "skipped",
                                    started_at, _now_iso(), 0,
                                    "无待模拟交易日（已是最新）", mode)

        try:
            trade_dates = provider.get_trade_dates(benchmark, range_start, target)
        except Exception as exc:  # noqa: BLE001
            return self._finish_run(run_id, account_id, _fmt(target), "failed",
                                    started_at, _now_iso(), 0,
                                    f"交易日历获取失败: {exc}", mode)
        dates = [d for d in trade_dates if range_start <= _parse_date(d) <= target]
        if not dates:
            return self._finish_run(run_id, account_id, _fmt(target), "skipped",
                                    started_at, _now_iso(), 0,
                                    "区间内无交易日数据（当日行情可能尚未发布）", mode)

        resolved_mode = mode
        if resolved_mode in ("auto", ""):
            resolved_mode = "catchup" if len(dates) > 1 or not last else "single"
        if mode == "manual":
            resolved_mode = "manual"

        # ---- 运行记录（running）----
        with self._tx() as db:
            db.replace_into("paper_runs",
                            ["id", "account_id", "run_date", "mode", "status",
                             "trades_count", "message", "started_at", "finished_at"],
                            (run_id, account_id, _fmt(target), resolved_mode, "running",
                             0, None, started_at, None))

        # ---- 恢复账户状态 + 加载策略（统一异常防护：任何意外都落 failed
        #      运行记录，避免 running 行卡死；后台线程无 Flask 上下文时
        #      策略加载（strategy_source）的失败也会在这里显式暴露）----
        try:
            positions = {}
            with self._tx() as db:
                rows = db.fetchall(
                    "SELECT * FROM paper_positions WHERE account_id = ? AND quantity > 0",
                    (account_id,))
            for row in rows or []:
                positions[row["order_book_id"]] = PaperPosition(
                    order_book_id=row["order_book_id"],
                    quantity=int(row["quantity"]),
                    available=int(row["available"]),
                    avg_price=float(row["avg_price"]),
                )

            broker = PaperBroker(
                account_id=account_id,
                trade_date=_fmt(_parse_date(dates[0])),
                cash=float(account["cash"]),
                commission_rate=float(account["commission_rate"]),
                min_commission=float(account["min_commission"]),
                stamp_tax_rate=float(account.get("stamp_tax_rate") or 0.0),
                slippage_bp=float(account.get("slippage_bp") or 0.0),
                t_plus_one=bool(account.get("t_plus_one", 1)),
                lot_size=int(account.get("lot_size") or 100),
                positions=positions,
            )

            from app.paper.strategy_source import load_code_for_account
            try:
                strategy_code = load_code_for_account(account)
            except (FileNotFoundError, LookupError) as exc:
                return self._finish_run(run_id, account_id, _fmt(target), "failed",
                                        started_at, _now_iso(), 0,
                                        f"策略不存在: {account['strategy_id']}（{exc}）",
                                        mode)

            session = SimSession(
                account=account,
                broker=broker,
                provider=provider,
                starting_cash=float(account["initial_capital"]),
                price_mode=account.get("price_mode") or "close",
            )
        except Exception as exc:  # noqa: BLE001
            logger.exception("paper run init failed: account=%s", account_id)
            return self._finish_run(
                run_id, account_id, _fmt(target), "failed",
                started_at, _now_iso(), 0,
                f"运行初始化失败: {exc}\n{traceback.format_exc()[-1200:]}",
                resolved_mode)

        output_buf = io.StringIO()
        trades_total = 0
        try:
            with _SHIM_LOCK, redirect_stdout(output_buf):
                with rqalpha_shim_installed(session):
                    module = types.ModuleType(f"paper_strategy_{account_id}")
                    module.__dict__["__file__"] = f"<paper:{account['strategy_id']}>"
                    exec(compile(strategy_code,
                                 f"<paper:{account['strategy_id']}>", "exec"),
                         module.__dict__)
                    handle_bar = getattr(module, "handle_bar", None)
                    if not callable(handle_bar):
                        raise RuntimeError("策略缺少 handle_bar(context, bar_dict)")
                    init_fn = getattr(module, "init", None)

                    for day_str in dates:
                        day = _parse_date(day_str)
                        # 每个模拟日开始前做 T+1 交收：上一交易日买入的股票今日可卖
                        # （含 run 的第一天——账户状态是从库中恢复的，交收语义连续）
                        broker.roll_trading_day()
                        broker.trade_date = day_str
                        session.trade_date = day_str
                        session.trade_date_obj = day

                        # 当日估值价（持仓标的收盘价；缺失时 broker 回退 avg_price）
                        prices = {}
                        for obid in list(broker.positions.keys()):
                            bar = provider.get_bar(obid, day)
                            if bar and bar.get("close"):
                                prices[obid] = float(bar["close"])
                        broker.set_prices(prices)

                        if init_fn is not None and day_str == dates[0]:
                            init_fn(session.context)

                        handle_bar(session.context, session.bar_dict)

                        self._persist_day(db_config=self._db_config_dict,
                                          account=account, broker=broker,
                                          provider=provider, session=session,
                                          day_str=day_str, benchmark=benchmark,
                                          close_map=prices)
                        trades_total += len(broker.trades)
                        broker.trades = []  # 已落库，避免重复统计
        except Exception as exc:  # noqa: BLE001
            logger.exception("paper run failed: account=%s", account_id)
            message = (f"模拟失败: {exc}\n{traceback.format_exc()[-1500:]}")
            return self._finish_run(run_id, account_id, _fmt(target), "failed",
                                    started_at, _now_iso(), trades_total,
                                    _compose_message(output_buf.getvalue(),
                                                     broker.rejections, session.notes,
                                                     message),
                                    resolved_mode)

        # ---- 成功收尾 ----
        message = _compose_message(output_buf.getvalue(), broker.rejections,
                                   session.notes, None)
        return self._finish_run(run_id, account_id, _fmt(target), "success",
                                started_at, _now_iso(), trades_total, message,
                                resolved_mode)

    # ---------- 每日落库（单事务原子提交）----------

    def _persist_day(self, *, db_config, account, broker, provider, session,
                     day_str, benchmark, close_map=None) -> None:
        from app.paper.db import paper_transaction, write_positions_daily
        # 基准收盘价先取（可能触发行情网络抓取）——网络 I/O 绝不能落在
        # BEGIN IMMEDIATE 事务内：写锁会被挂住整个 HTTP 超时窗口，
        # 期间其它账户/前端接口全部 database is locked
        bench_close = None
        try:
            bench_bar = provider.get_bar(benchmark, _parse_date(day_str))
            if bench_bar and bench_bar.get("close"):
                bench_close = float(bench_bar["close"])
        except Exception:  # noqa: BLE001 — 基准缺失不影响主流程
            pass

        with paper_transaction(db_config_dict=db_config) as db:
            for trade in broker.trades:
                db.replace_into(
                    "paper_trades",
                    ["id", "account_id", "trade_date", "order_book_id", "side",
                     "quantity", "price", "amount", "fee", "created_at"],
                    (trade.id, trade.account_id, trade.trade_date, trade.order_book_id,
                     trade.side, trade.quantity, trade.price, trade.amount,
                     trade.fee, _now_iso()),
                )

            # 持仓全量重写（事务内先删后插，保证与 broker 状态一致）
            db.execute("DELETE FROM paper_positions WHERE account_id = ?",
                       (account["id"],))
            now = _now_iso()
            for pos in broker.positions.values():
                if pos.quantity <= 0:
                    continue
                db.replace_into(
                    "paper_positions",
                    ["account_id", "order_book_id", "quantity", "available",
                     "avg_price", "updated_at"],
                    (account["id"], pos.order_book_id, pos.quantity,
                     pos.available, pos.avg_price, now),
                )

            snapshot = broker.snapshot()
            initial = float(account["initial_capital"])
            return_pct = (snapshot["total_value"] - initial) / initial * 100.0 if initial else 0.0

            db.replace_into(
                "paper_equity",
                ["account_id", "trade_date", "cash", "market_value", "total_value",
                 "return_pct", "benchmark_close"],
                (account["id"], day_str, snapshot["cash"], snapshot["market_value"],
                 snapshot["total_value"], return_pct, bench_close),
            )

            # 每日持仓快照（归因/工作室消费）。close_map 为当日撮合前估值价
            # map（与 broker.mark_to_market 同源），缺价标的退 avg_price；
            # 须在上方持仓全量重写之后调用（读当日终态）。无持仓日不写行。
            # 注：close_map 实为收盘估值 map——price_mode='open' 账户的撮合价
            # ≠ 此价，快照按估值口径计值（与 mark_to_market/净值一致），非撮合价。
            write_positions_daily(db, account_id=account["id"],
                                  trade_date=day_str,
                                  total_value=snapshot["total_value"],
                                  close_map=close_map)

            db.execute(
                """UPDATE paper_accounts
                   SET cash = ?, last_trade_date = ?, updated_at = ?
                   WHERE id = ?""",
                (broker.cash, day_str, now, account["id"]),
            )

    # ---------- 运行记录收尾 ----------

    def _finish_run(self, run_id, account_id, run_date, status,
                    started_at, finished_at, trades_count, message,
                    mode: str = "auto") -> dict:
        with self._tx() as db:
            # replace_into 整行写入：running 行已插入时为更新；
            # 早期失败（尚未插入 running 行）时等价于直接插入失败记录
            db.replace_into(
                "paper_runs",
                ["id", "account_id", "run_date", "mode", "status",
                 "trades_count", "message", "started_at", "finished_at"],
                (run_id, account_id, run_date, mode, status,
                 trades_count, _truncate(message), started_at, finished_at),
            )
        result = {
            "account_id": account_id,
            "run_id": run_id,
            "run_date": run_date,
            "status": status,
            "trades": trades_count,
            "message": _truncate(message, 600),
        }
        if status == "success":
            logger.info("paper run success: account=%s date=%s trades=%d",
                        account_id, run_date, trades_count)
        return result


def _fmt(d: date) -> str:
    return d.isoformat()


def _compose_message(stdout_text: str, rejections: list, notes: list,
                     error_text: str | None) -> str:
    parts = []
    if error_text:
        parts.append(error_text)
    if rejections:
        uniq = []
        seen = set()
        for obid, reason in rejections:
            key = (obid, reason)
            if key in seen:
                continue
            seen.add(key)
            uniq.append(f"{obid}: {reason}")
        parts.append("拒单/跳过: " + "; ".join(uniq[:20])
                     + (f" 等{len(uniq)}条" if len(uniq) > 20 else ""))
    if notes:
        parts.append("备注: " + "; ".join(notes[:5]))
    if stdout_text and stdout_text.strip():
        parts.append("策略输出:\n" + stdout_text.strip())
    return "\n\n".join(parts)


# ---------------------------------------------------------------------------
# 调度器 / 启动补跑入口（后台线程无 Flask 上下文，传 db_config_dict）
# ---------------------------------------------------------------------------

def run_daily_for_all_accounts(db_config_dict: dict, source: str = "cron") -> list[dict]:
    """对全部 running 状态 daily 模式账户执行当日模拟（每日 cron 与启动补跑共用）。

    单账户异常不影响其它账户；返回各账户 run 摘要列表。
    minute/tick 账户由盘中 runner 执行（计划 B T10：查询过滤
    execution_mode='daily'——列 NOT NULL DEFAULT 'daily'，存量行零遗漏）。
    """
    from app.paper.db import paper_transaction
    engine = PaperEngine(db_config_dict)
    results = []
    with paper_transaction(db_config_dict=db_config_dict) as db:
        rows = db.fetchall(
            "SELECT id FROM paper_accounts WHERE status = 'running'"
            " AND execution_mode = 'daily' ORDER BY created_at")
    account_ids = [r["id"] for r in rows or []]
    for account_id in account_ids:
        try:
            result = engine.run_account(account_id, mode="auto")
        except PaperAccountBusy as exc:
            result = {"account_id": account_id, "status": "busy", "message": str(exc)}
        except Exception as exc:  # noqa: BLE001
            logger.exception("paper daily run error: account=%s", account_id)
            result = {"account_id": account_id, "status": "failed", "message": str(exc)}
        result["source"] = source
        results.append(result)
    return results
