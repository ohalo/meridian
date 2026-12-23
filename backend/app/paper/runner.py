# -*- coding: utf-8 -*-
"""盘中 runner 主进程（计划 B §6）：python -m app.paper.runner --account <id>。

每 minute/tick 账户一个常驻子进程：
- 虚拟时钟 + A 股时段状态机：window_start(09:15) 启动 observe-only
  （initialize/before_trading_start）→ 09:30 撮合开启 → 11:30 午休睡到
  13:00 → 15:00 停撮合 + 收盘估值（最后一根分钟收盘，决策 2）→
  after_trading_end → exited；window_end(15:30) 仅 supervisor 兜底期限。
- 两条独立时间线：数据抓取按间隔驱动（分钟 bar / 快照轮询），jq 调度按
  时刻驱动（注册时刻到点派发，paper_fired_schedules at-most-once，T7）。
- 撮合复用 PaperBroker 全套规则；成交价来源经 SimSession.price_resolver
  注入（T4：分钟收盘 / 最新快照价）。
- 每 bar 单事务落库（trades + positions + 账户 cash + paper_equity 日行 +
  paper_intraday_equity 净值点）——崩溃重启后库内状态即一致基线，
  supervisor 心跳丢失 respawn → 干跑重放恢复（T9）。
- 策略连续错误 PAPER_CONSECUTIVE_ERROR_LIMIT → 自动暂停账户（spec §6.5）。
- 无 Flask 上下文依赖：main 建最小 Flask app（load_strategy /
  strategy_source / materialize_batch_wrapper 依赖 current_app.config——
  app/backtest/services/runner.py:299-311 已核实）。
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import threading
import time
import types
from datetime import date, datetime, timedelta

from app.paper import strategy_source
from app.paper.rqalpha_shim import ContextShim as ContextShimBase

logger = logging.getLogger(__name__)

# jq 派发驱动已接线（T7）：runner jq 驱动经 _dispatch_jq 派发注册时刻调度
FEATURE_JQ_DISPATCH = True

# runner 生命周期状态（paper_runners.status）
RUNNER_STARTING = "starting"
RUNNER_RUNNING = "running"
RUNNER_STOPPING = "stopping"
RUNNER_STOPPED = "stopped"
RUNNER_ERROR = "error"
RUNNER_EXITED = "exited"

# 撮合窗口（决策 1：仅此时段撮合；9:15-9:30 observe-only）
MORNING_START = (9, 30)
MORNING_END = (11, 30)
AFTERNOON_START = (13, 0)
MATCH_END = (15, 0)
_LUNCH_SLEEP_CHUNK = 60          # 长睡分片秒数（停止请求感知粒度）


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _as_date(value) -> date:
    """date / datetime / 'YYYY-MM-DD' 字符串 → date。

    get_trade_dates 契约是 date 对象（data_provider._fmt_date 直接
    start.isoformat()，str 入参会 AttributeError）；jq_compat feed 协议
    传 'YYYY-MM-DD' 字符串，此处归一。
    """
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return datetime.strptime(str(value)[:10], "%Y-%m-%d").date()


class RunnerError(Exception):
    """runner 级致命错误（账户不存在/模式不符/驱动异常）。"""


class ClockExhausted(Exception):
    """测试 FakeClock 越界保护（生产 RealClock 不抛）。"""


class RealClock:
    def now(self) -> datetime:
        return datetime.now()

    def sleep(self, seconds: float) -> None:
        if seconds > 0:
            time.sleep(seconds)


# ---------------------------------------------------------------------------
# feed 协议实现（T5 协议：runner 是 jq_compat 盘中模式的唯一 feed 供给方）
# ---------------------------------------------------------------------------

class _FeedPortfolio:
    """broker → JQPortfolioProxy 消费的 portfolio 形态。

    positions 值为 PaperPosition（quantity/available/avg_price/order_book_id）
    ——JQPositionsDict 适配链与日线进程内路径同款（JQPortfolioProxy 1120-1236
    零改动复用）。
    """

    def __init__(self, broker, starting_cash: float):
        self._broker = broker
        self._starting = float(starting_cash)

    @property
    def cash(self):
        return self._broker.cash

    @property
    def available_cash(self):
        # paper T+1：可卖数量在持仓侧（position.available），资金侧无冻结语义
        return self._broker.cash

    @property
    def positions_value(self):
        return self._broker.market_value()

    @property
    def total_value(self):
        return self._broker.total_value()

    @property
    def starting_cash(self):
        return self._starting

    @property
    def positions(self):
        return self._broker.positions


class _FeedRunInfo:
    def __init__(self, starting_cash: float):
        self.stock_starting_cash = float(starting_cash)


class RunnerFeed:
    """盘中 feed：数据（分钟/日线/快照）+ 订单（session）+ 组合（broker）。

    撮合价不经 order 通道：order_* 全部委托 SimSession.order_*（T4），
    价格由 session.price_resolver（runner 注入）给出——委托链与日线进程内
    路径（engine.py:250-262 exec 后的 rqalpha api shim）完全一致。
    """

    def __init__(self, runner: "IntradayRunner"):
        self._r = runner

    # ---- 时间 ----

    def now(self) -> datetime:
        return self._r.current_minute_dt or self._r.clock.now()

    # ---- 日历/历史 ----

    def trading_dates(self, start, end):
        # 计划偏离注记：计划原文直接透传 str(start)/str(end)——仓库现实是
        # get_trade_dates 收 date 对象（_fmt_date 调 .isoformat()），以现实
        # 为准经 _as_date 归一（jq_compat._trading_dates 传字符串）。
        return list(self._r.daily_provider.get_trade_dates(
            self._r.account.get("benchmark"), _as_date(start), _as_date(end)))

    def history_bars(self, obid, count, unit, end_dt=None, include_now=True):
        if str(unit).lower() == "1d":
            return self._daily_history(str(obid), int(count), end_dt)
        return self._minute_history(str(obid), int(count), end_dt)

    def _daily_history(self, obid, count, end_dt):
        provider = self._r.daily_provider
        today = self._r.trade_date
        end = str(end_dt)[:10] if end_dt else today
        # get_trade_dates 契约是 date 对象（data_provider.py:344 直接 start.isoformat()），勿传 str
        end_d = datetime.strptime(end, "%Y-%m-%d").date()
        dates = provider.get_trade_dates(
            self._r.account.get("benchmark"),
            end_d - timedelta(days=int(count * 2.2) + 30), end_d)
        out = []
        for d in dates[-int(count):]:
            bar = provider.get_bar(obid, datetime.strptime(d, "%Y-%m-%d").date())
            if bar:
                row = {"date": d, **bar}
                # jq 消费面键对齐：money/成交额 别名归一 total_turnover
                # （jq_compat._FIELD_ALIASES；bar 缺键 → 策略取全 NaN）
                row.setdefault("total_turnover", row["amount"])
                out.append(row)
        return out

    def _minute_history(self, obid, count, end_dt):
        """分钟历史（feed 协议）：缓存优先（T2 load_cached 按 obid 过滤），
        缓存空 → get_bars 现场抓取（抓取即落库，T2 已含 _save_bars）。"""
        r = self._r
        if r.minute_provider is None:
            return []
        today = r.trade_date
        day_start = f"{today} 00:00:00"
        end_str = str(end_dt) if end_dt else ""
        # end_dt 为日线口径（YYYY-MM-DD，10 字符）→ 全天；否则视为分钟时刻
        if len(end_str) == 10:
            cutoff = f"{today} 23:59:59"
        elif end_str:
            cutoff = end_str
        else:
            cutoff = (r.current_minute_dt.strftime("%Y-%m-%d %H:%M:%S")
                      if r.current_minute_dt else f"{today} 23:59:59")
        bars = r.minute_provider.load_cached(today, day_start, cutoff,
                                             order_book_id=str(obid))
        if not bars:
            fetched = r.minute_provider.get_bars(str(obid))
            bars = [b for b in fetched if b["datetime"] <= cutoff]
        out = bars[-int(count):]
        result = []
        for bar in out:
            # jq 消费面键对齐（与 _daily_history 同款）：money/成交额 →
            # total_turnover。T7 审查 nit：副本补键——不原地改写 provider
            # 共享 dict（load_cached/get_bars 返回缓存对象）；缺 amount 键
            # 时 row.get 条件补键（不再 KeyError，消费面 _feed_num 取全 NaN）
            row = dict(bar)
            if "total_turnover" not in row and row.get("amount") is not None:
                row["total_turnover"] = row["amount"]
            result.append(row)
        return result

    # ---- 报价 ----

    def quote(self, obid):
        return self._r._quote_for(str(obid))

    # ---- 订单（委托 session；拒单由 session 记 broker.rejections）----

    def order(self, obid, volume, side="buy"):
        session = self._r.session
        n = int(abs(volume))
        if side == "sell":
            return session.order_shares(str(obid), -n)
        return session.order_shares(str(obid), n)

    def order_target(self, obid, target):
        return self._r.session.order_target(str(obid), int(target))

    def order_value(self, obid, value):
        return self._r.session.order_value(str(obid), float(value))

    def order_percent(self, obid, percent):
        return self._r.session.order_percent(str(obid), float(percent))

    def order_target_value(self, obid, target_value):
        return self._r.session.order_target_value(str(obid), float(target_value))

    def order_target_percent(self, obid, percent):
        return self._r.session.order_target_percent(str(obid), float(percent))

    # ---- 组合 ----

    def portfolio(self):
        return _FeedPortfolio(self._r.broker,
                              float(self._r.account["initial_capital"]))

    def run_info(self):
        return _FeedRunInfo(float(self._r.account["initial_capital"]))


# ---------------------------------------------------------------------------
# 盘中 context（rqalpha 风格驱动：context.now = 当前分钟）
# ---------------------------------------------------------------------------

class IntradayContextShim(ContextShimBase):
    """ContextShim（rqalpha_shim.py:218-231）的盘中覆写：now = current_minute。"""

    @property
    def now(self) -> datetime:
        s = self._session
        minute = getattr(s, "current_minute", None)
        if minute:
            try:
                return datetime.strptime(minute, "%Y-%m-%d %H:%M:%S")
            except ValueError:
                pass
        return super().now


# ---------------------------------------------------------------------------
# runner 主体
# ---------------------------------------------------------------------------

class IntradayRunner:
    def __init__(self, account_id: str, db_config_dict: dict | None = None,
                 clock=None, minute_provider=None, snapshot_provider=None,
                 daily_provider=None, error_limit: int | None = None,
                 batch_db_config_dict: dict | None = None):
        self.account_id = str(account_id)
        self.db_config_dict = db_config_dict
        # batch 登记表连接参数：子进程 env 脱敏剔除 DB_*，由 supervisor 经
        # PAPER_RUNNER_BATCH_DB_CONFIG 注入（与 paper 凭据通道分离）
        self.batch_db_config_dict = batch_db_config_dict
        self.clock = clock or RealClock()
        self._minute_provider = minute_provider
        self._snapshot_provider = snapshot_provider
        self._daily_provider = daily_provider
        self._error_limit = int(error_limit) if error_limit else None
        self.consecutive_errors = 0
        self.current_minute_dt: datetime | None = None
        self._last_minute: datetime | None = None
        self._stop_requested = False
        self._fired: set[str] = set()
        self._latest_snapshots: dict[str, dict] = {}
        self._replay_mode = False     # T9 干跑重放期间置 True：只查 fired 不写 DB
        self._last_handle_minute = None      # tick：jq handle_data 每分钟门
        self._last_handle_bar_dt = None      # tick：rqalpha handle_bar 节流基线
        self._last_persist_minute = None     # tick：落库每分钟门
        self._pre_done = False          # 盘前钩子幂等（重放与 live 共享一次）
        # dispatch-skip WARNING 按分钟去重（T8-Minor-4：tick 5s 轮询同分钟
        # 多次调和只记一条；分钟模式每分一调用行为不变）
        self._last_dispatch_skip_minute = None
        self.driver: str | None = None
        self.status = RUNNER_STARTING
        self.started_at = _now_iso()
        self._hb_thread: threading.Thread | None = None
        self._hb_stop = threading.Event()

    # ---- 基础设施 ----

    def _tx(self):
        from app.paper.db import paper_transaction
        return paper_transaction(db_config_dict=self.db_config_dict)

    def _cfg(self, name, default):
        from app.config import CONFIG, CONFIG_ENV
        cfg = CONFIG[CONFIG_ENV]          # CONFIG 是 dict，非属性袋
        value = getattr(cfg, name, default)
        return default if value is None else value

    def _parse_hhmm(self, value, default):
        try:
            h, m = str(value or default).split(":")
            return int(h), int(m)
        except (ValueError, AttributeError):
            h, m = str(default).split(":")
            return int(h), int(m)

    # ---- 启动 ----

    def setup(self):
        from app.paper.broker import PaperBroker, PaperPosition
        from app.paper.data_provider import DailyBarProvider
        from app.paper.intraday_session import IntradaySimSession

        with self._tx() as db:
            row = db.fetchone(
                "SELECT * FROM paper_accounts WHERE id = ?", (self.account_id,))
        if not row:
            raise RunnerError(f"账户不存在: {self.account_id}")
        self.account = dict(row)
        mode = self.account["execution_mode"]
        if mode not in ("minute", "tick"):
            raise RunnerError(
                f"账户 {self.account_id} 非盘中模式: {mode}")
        if self.account["status"] != "running":
            raise RunnerError(
                f"账户 {self.account_id} 非 running（{self.account['status']}），"
                "supervisor 不应拉起")
        now = self.clock.now()
        self.trade_date = now.date().isoformat()
        self.mode = mode
        self.window_start = self._parse_hhmm(
            self.account.get("window_start"), "09:15")
        self.snapshot_interval = max(1, int(
            self.account.get("snapshot_interval_sec")
            or self._cfg("PAPER_SNAPSHOT_INTERVAL_SEC", 5)))

        # 持仓恢复 + T+1 交收（engine.py:196-224 同款语义）
        positions = {}
        with self._tx() as db:
            rows = db.fetchall(
                "SELECT * FROM paper_positions"
                " WHERE account_id = ? AND quantity > 0", (self.account_id,))
        for r in rows or []:
            positions[r["order_book_id"]] = PaperPosition(
                order_book_id=r["order_book_id"],
                quantity=int(r["quantity"]),
                available=int(r["available"]),
                avg_price=float(r["avg_price"]),
            )
        self.broker = PaperBroker(
            account_id=self.account_id,
            trade_date=self.trade_date,
            cash=float(self.account["cash"]),
            commission_rate=float(self.account["commission_rate"]),
            min_commission=float(self.account["min_commission"]),
            stamp_tax_rate=float(self.account.get("stamp_tax_rate") or 0.0),
            slippage_bp=float(self.account.get("slippage_bp") or 0.0),
            t_plus_one=bool(self.account.get("t_plus_one", 1)),
            lot_size=int(self.account.get("lot_size") or 100),
            positions=positions,
        )
        self.broker.roll_trading_day()

        # provider（测试注入 fake；生产按模式建真 provider）
        self.daily_provider = self._daily_provider or DailyBarProvider(
            self.db_config_dict)
        if mode == "minute":
            from app.paper.minute_provider import MinuteBarProvider
            self.minute_provider = self._minute_provider or MinuteBarProvider(
                interval_min=int(self.account.get("minute_interval") or 1))
        else:
            from app.paper.snapshot_provider import SnapshotProvider
            self.snapshot_provider = (self._snapshot_provider
                                      or SnapshotProvider())
            self.minute_provider = None

        # session + 撮合价 resolver（T4 参数化点）
        self.session = IntradaySimSession(
            account=self.account, broker=self.broker,
            provider=self.daily_provider,
            starting_cash=float(self.account["initial_capital"]),
            price_mode=self.account.get("price_mode") or "close",
            interval_min=int(self.account.get("minute_interval") or 1))
        self.session.price_resolver = self._resolve_price
        self.session.context = IntradayContextShim(self.session)
        self.feed = RunnerFeed(self)

        # 策略源码 + 引擎路由（尾项 15：engine_for_account 接线）
        # 子进程无 Flask 上下文且 DB_* 被脱敏，batch 登记表走注入的
        # batch_db_config_dict；未注入时保持单参调用兼容既有调用方/测试
        batch_db_kw = ({"db_config_dict": self.batch_db_config_dict}
                       if self.batch_db_config_dict else {})
        self.engine = strategy_source.engine_for_account(
            self.account, **batch_db_kw)
        if self.engine == "jq":
            self.driver = "jq"
            source_name, raw_text = \
                strategy_source.load_runtime_source_for_account(
                    self.account, **batch_db_kw)
            from app.batch.jq_compat import JQRuntime, _FeedRawContext
            self.runtime = JQRuntime(raw_text, source_name=source_name)
            self.runtime.exec_strategy()
            self.runtime.attach_feed(self.feed)
            self.runtime.init(_FeedRawContext(self.runtime))
        else:
            self.driver = "rqalpha"
            self.strategy_code = strategy_source.load_code_for_account(
                self.account, **batch_db_kw)
            self._rq_module = self._exec_rqalpha_strategy()

        # 已执行调度集合（去重基线，T7 填充；T6 空表也走同一路径）
        self._load_fired()

        # runners 行（starting → running）
        with self._tx() as db:
            db.replace_into(
                "paper_runners",
                ["account_id", "trade_date", "pid", "status", "started_at",
                 "last_heartbeat", "next_fire_at", "message"],
                (self.account_id, self.trade_date, os.getpid(),
                 RUNNER_RUNNING, self.started_at, None, None, None))
        logger.info("paper runner started: account=%s mode=%s driver=%s",
                    self.account_id, self.mode, self.driver)

    def _exec_rqalpha_strategy(self):
        """engine.py:250-262 同款：_SHIM_LOCK + shim 注入 + exec 模块。"""
        from app.paper.rqalpha_shim import _SHIM_LOCK, rqalpha_shim_installed
        with _SHIM_LOCK:
            with rqalpha_shim_installed(self.session):
                module = types.ModuleType(f"paper_strategy_{self.account_id}")
                module.__dict__["__file__"] = \
                    f"<paper-intraday:{self.account_id}>"
                exec(compile(self.strategy_code,
                             f"<paper-intraday:{self.account_id}>", "exec"),
                     module.__dict__)
                handle_bar = getattr(module, "handle_bar", None)
                if not callable(handle_bar):
                    raise RunnerError("rqalpha 风格策略缺少 handle_bar(context, bar_dict)")
        return module

    def _resolve_price(self, obid: str):
        """撮合价来源：minute=最新分钟收盘；tick=最新快照（stale 拒撮合）。

        分钟模式对未跟踪标的**按需抓取**（daily 路径 provider.get_bar
        按需定价的同款语义——平账户首单不依赖 bar_dict 跟踪集）：
        get_bars 抓取即落库（T2 已含 _save_bars）+ 注入 session 分钟历史，
        后续分钟走 _refresh_minute_bars 缓存刷新。
        """
        if self.mode == "minute":
            price = self.session.latest_minute_close(obid)
            if price is not None:
                return price
            if self._replay_mode:
                # 重放零网络：仅缓存切片；未命中 → 拒撮合（重放尽力而为）
                try:
                    bars = self.minute_provider.load_cached(
                        self.trade_date, f"{self.trade_date} 00:00:00",
                        self.session.current_minute
                        or f"{self.trade_date} 23:59:59",
                        order_book_id=str(obid))
                except Exception:  # noqa: BLE001
                    bars = []
                if not bars:
                    return None
                self.session.set_minute_history(str(obid), bars)
                return self.session.latest_minute_close(obid)
            try:
                bars = self.minute_provider.get_bars(str(obid))
            except Exception as exc:  # noqa: BLE001 — 抓取失败拒撮合
                logger.warning("paper runner %s: on-demand minute fetch "
                               "failed %s: %s", self.account_id, obid, exc)
                return None
            if not bars:
                return None
            self.session.set_minute_history(str(obid), bars)
            return self.session.latest_minute_close(obid)
        snap = self._latest_snapshots.get(str(obid))
        if snap is None:
            # 平账户/新代码按需单次抓取（与分钟模式按需抓取同款语义）；
            # 结果并入 _latest_snapshots（下轮 _refresh_snapshots 跟踪集
            # 已含该代码——tracked_symbols = 分钟缓存 ∪ 持仓）
            try:
                got = self.snapshot_provider.get_snapshots([str(obid)])
            except Exception as exc:  # noqa: BLE001 — 抓取失败拒撮合
                logger.warning("paper runner %s: on-demand snapshot failed"
                               " %s: %s", self.account_id, obid, exc)
                return None
            self._latest_snapshots.update(got)
            snap = self._latest_snapshots.get(str(obid))
        if not snap:
            return None
        if snap.get("stale"):
            # 决策：快照全链路失败（stale）时拒撮合——宁缺毋错（spec §6.5）。
            # 返回 None 后 execution_price 落回日线 provider（T4）——盘中
            # 当日日线未发布（决策 2：15:30 后才有）→ 落回恒 None →
            # _price_or_reject 记通用拒单 (obid, reason)，此处只留 WARNING
            # 不重复 append。
            logger.warning("paper runner %s: snapshot stale, "
                           "reject matching %s", self.account_id, obid)
            return None
        return snap.get("last_price")

    def _quote_for(self, obid: str):
        """get_current_data 数据源：minute=分钟 bar 合成；tick=快照。"""
        if self.mode == "tick":
            snap = dict(self._latest_snapshots.get(obid) or {})
            if not snap:
                return None
            snap.setdefault("paused", snap.get("last_price") is None)
            return snap
        bars = self.session._minute_bars.get(str(obid)) or []
        if not bars:
            return None
        first, last = bars[0], bars[-1]
        day_open = first.get("open")
        day_high = max((b.get("high") or 0.0) for b in bars) or None
        day_low = min((b.get("low") or b["high"]) for b in bars) or None
        return {"last_price": last.get("close"), "preclose": None,
                "paused": not (last.get("volume") or 0) > 0, "stale": False,
                "day_open": day_open, "day_high": day_high, "day_low": day_low}

    # ---- 心跳 ----

    def _beat_once(self):
        next_fire = None
        if self._last_minute is not None:
            next_fire = (self._last_minute + timedelta(minutes=1)) \
                .strftime("%Y-%m-%d %H:%M:%S")
        with self._tx() as db:
            db.execute(
                "UPDATE paper_runners SET last_heartbeat = ?, next_fire_at = ?"
                " WHERE account_id = ?",
                (_now_iso(), next_fire, self.account_id))

    def _start_heartbeat(self):
        timeout = int(self._cfg("PAPER_RUNNER_HEARTBEAT_TIMEOUT", 90))
        interval = max(5, timeout // 3)

        def loop():
            while not self._hb_stop.wait(interval):
                try:
                    self._beat_once()
                except Exception as exc:  # noqa: BLE001 — 心跳失败不致命
                    logger.warning("paper runner heartbeat failed: %s", exc)

        self._hb_thread = threading.Thread(
            target=loop, daemon=True, name=f"paper-hb-{self.account_id}")
        self._hb_thread.start()

    def _stop_heartbeat(self):
        self._hb_stop.set()
        if self._hb_thread is not None:
            self._hb_thread.join(timeout=2)

    # ---- 停止/暂停感知 ----

    def _check_stop(self) -> bool:
        """supervisor 停止请求（runners.status='stopping'）或账户被暂停/删除。"""
        if self._stop_requested:
            return True
        try:
            with self._tx() as db:
                row = db.fetchone(
                    "SELECT status FROM paper_runners WHERE account_id = ?",
                    (self.account_id,))
                acct = db.fetchone(
                    "SELECT status FROM paper_accounts WHERE id = ?",
                    (self.account_id,))
        except Exception:  # noqa: BLE001 — DB 抖动不误杀 runner
            return False
        if row is None:
            return True                      # runners 行被清 → 外部干预
        if row["status"] == RUNNER_STOPPING:
            self._stop_requested = True
            return True
        if acct is None or acct["status"] != "running":
            self._stop_requested = True      # 暂停/删除即时终止（spec §6）
            return True
        return False

    # ---- 调度去重（T7 完整语义；T6 提供骨架与持久化）----

    def _load_fired(self):
        with self._tx() as db:
            rows = db.fetchall(
                "SELECT schedule_key FROM paper_fired_schedules"
                " WHERE account_id = ? AND trade_date = ?",
                (self.account_id, self.trade_date))
        self._fired = {str(r["schedule_key"]) for r in rows or []}

    def _mark_fired(self, keys):
        new = [k for k in keys if k not in self._fired]
        if not new:
            return False
        now = _now_iso()
        with self._tx() as db:
            for key in new:
                db.execute(
                    """INSERT INTO paper_fired_schedules
                       (account_id, trade_date, schedule_key, fired_at)
                       VALUES (?,?,?,?)""",
                    (self.account_id, self.trade_date, key, now))
        self._fired.update(new)
        return True

    # ---- 分钟处理 ----

    def _refresh_minute_bars(self, minute_str: str, *,
                             replay: bool = False):
        for obid in list(self.session.tracked_symbols()):
            if replay:
                # 重放零网络：仅缓存切片（至重放分钟）
                try:
                    bars = self.minute_provider.load_cached(
                        self.trade_date, f"{self.trade_date} 00:00:00",
                        minute_str, order_book_id=obid)
                except Exception as exc:  # noqa: BLE001
                    logger.warning("replay cache read failed %s: %s",
                                   obid, exc)
                    continue
            else:
                try:
                    bars = self.minute_provider.get_bars(obid)
                except Exception as exc:  # noqa: BLE001 — 单标的失败不致命
                    logger.warning("minute bars refresh failed %s: %s",
                                   obid, exc)
                    continue
            if bars:
                self.session.set_minute_history(obid, bars)
        if not replay and self.minute_provider is not None:
            self.minute_provider.purge(
                int(self._cfg("PAPER_MINUTE_RETENTION_DAYS", 5)))

    def _refresh_snapshots(self):
        codes = list(self.session.tracked_symbols())
        if not codes:
            return   # 平账户：保留既有快照（按需单标的项目不逐 tick 清空）
        try:
            self._latest_snapshots = self.snapshot_provider.get_snapshots(codes)
        except Exception as exc:  # noqa: BLE001
            logger.warning("snapshot refresh failed: %s", exc)
            # 全失败且无历史 → 保留上一轮（provider 内部已有 stale 语义）

    def _update_prices(self):
        prices = {}
        for obid in list(self.broker.positions.keys()):
            if self.mode == "minute":
                price = self.session.latest_minute_close(obid)
            else:
                snap = self._latest_snapshots.get(obid) or {}
                price = snap.get("last_price") if not snap.get("stale") else None
            if price:
                prices[obid] = float(price)
        self.broker.set_prices(prices)

    def _process_minute(self, minute_dt: datetime, replay: bool = False):
        """单分钟处理：取数 → 估值价 → 驱动策略 → 单事务落库。

        策略异常不杀 runner（计错误数，熔断见 _on_error）；落库无条件执行
        （崩溃一致性：库内状态永远 ≥ 已成功处理的 bar 序列）。
        replay=True（T9 重放）：缓存取数（零网络）、跳过落库。
        """
        minute_str = minute_dt.strftime("%Y-%m-%d %H:%M:%S")
        self.current_minute_dt = minute_dt
        self.session.set_current_minute(minute_str)
        if self.mode == "minute":
            self._refresh_minute_bars(minute_str, replay=replay)
        else:
            self._refresh_snapshots()
        self._update_prices()
        try:
            self._drive_strategy(minute_dt)
            self.consecutive_errors = 0
        except Exception as exc:  # noqa: BLE001 — 策略错误隔离（spec §6.5）
            self._on_error(minute_dt, exc)
        finally:
            self._last_minute = minute_dt
            if not replay:
                self._persist_minute(minute_str)

    def _drive_strategy(self, minute_dt: datetime):
        if self.driver == "jq":
            self._dispatch_jq(minute_dt)
            self.runtime.run_minute(minute_dt, self.session.bar_dict)
        else:
            from app.paper.rqalpha_shim import _SHIM_LOCK
            handle_bar = getattr(self._rq_module, "handle_bar", None)
            if callable(handle_bar):
                with _SHIM_LOCK:
                    handle_bar(self.session.context, self.session.bar_dict)

    def _dispatch_jq(self, minute_dt: datetime) -> list[str]:
        """jq 注册时刻派发 + runner 侧 at-most-once 去重（决策 3）。

        返回本次触发的 description 清单（跳过/无到期 → []）。
        """
        if not FEATURE_JQ_DISPATCH:
            return []
        entries = self.runtime.schedule_entries()
        minute_of_day = minute_dt.hour * 60 + minute_dt.minute
        due_keys: list[str] = []
        for e in entries:
            desc = e["description"] or ""
            is_every = (e["sort_key"] is not None and e["sort_key"] < 0) \
                or "'every_bar'" in desc
            if is_every:
                # every_bar 逐分钟独立键（崩溃重放按分钟跳过语义一致）
                due_keys.append(f"{e['key']}@{minute_dt:%Y-%m-%d %H:%M}")
            elif e["sort_key"] == minute_of_day:
                due_keys.append(e["key"])
        if not due_keys:
            return []
        already = [k for k in due_keys if k in self._fired]
        if already:
            # 分钟级调和：任一 key 已 fire → 整分钟跳过（避免双发）；
            # 未-fire 兄弟键补记 missed——宁丢一次不双下单
            missing = [k for k in due_keys if k not in self._fired]
            if missing and not self._replay_mode:
                self._mark_fired(missing)
            # WARNING 按分钟去重（T8-Minor-4）：tick 轮询同分钟多次调和
            # 只记一条，防日志刷屏
            minute_key = minute_dt.replace(second=0, microsecond=0)
            if self._last_dispatch_skip_minute != minute_key:
                self._last_dispatch_skip_minute = minute_key
                logger.warning(
                    "paper runner %s minute %s dispatch skipped"
                    " (already fired: %s)", self.account_id, minute_dt,
                    already)
            return []
        if not self._replay_mode:
            # DB INSERT 在派发前：崩溃后重放跳过该分钟（at-most-once）
            self._mark_fired(due_keys)
        fired = self.runtime.dispatch_schedules_at(minute_dt)
        if fired:
            logger.info("paper runner %s dispatched at %s: %s",
                        self.account_id, minute_dt, fired)
        return fired or []

    def _preload_missed(self, first_minute: datetime):
        """live 首个撮合分钟：已过期调度标记 missed（不迟到补发——决策 1）。

        口径：非 every_bar 且 sort_key < 当前分钟角分 且未-fire → 调和记录
        + WARNING（9:30 前注册的调度天然涵盖：首撮合分钟 cutoff=570）。
        every_bar 无 missed 概念（逐分钟触发）。重放模式不写 DB。
        """
        cutoff = first_minute.hour * 60 + first_minute.minute
        missed = []
        for e in self.runtime.schedule_entries():
            desc = e["description"] or ""
            if e["sort_key"] is None or e["sort_key"] < 0 \
                    or "'every_bar'" in desc:
                continue
            if e["sort_key"] < cutoff and e["key"] not in self._fired:
                missed.append(e["key"])
        if missed:
            if not self._replay_mode:
                self._mark_fired(missed)
            logger.warning(
                "paper runner %s skipped %d missed schedule(s) before %s: %s",
                self.account_id, len(missed), first_minute, missed)

    def _on_error(self, minute_dt: datetime, exc: Exception):
        self.consecutive_errors += 1
        limit = int(self._cfg("PAPER_CONSECUTIVE_ERROR_LIMIT", 20))
        effective = self._error_limit or limit
        logger.exception("paper runner strategy error: account=%s minute=%s"
                         " (%d/%d)", self.account_id, minute_dt,
                         self.consecutive_errors, effective)
        if self.consecutive_errors >= effective:
            raise RunnerPause(
                f"策略连续错误 {self.consecutive_errors} 次（阈值 {effective}），"
                f"账户自动暂停: {exc}")

    def _persist_minute(self, minute_str: str, *, settle: bool = False):
        """单事务落库（engine.py:310-364 _persist_day 同款形态 + 盘中净值点）。"""
        # 基准收盘价先取（行情抓取可能很慢）：网络 I/O 不进写事务，
        # 否则 BEGIN IMMEDIATE 会持锁等 HTTP/busy 超时（engine 同款修复）
        bench_close = self._benchmark_close() if settle else None
        with self._tx() as db:
            for trade in self.broker.trades:
                db.replace_into(
                    "paper_trades",
                    ["id", "account_id", "trade_date", "order_book_id", "side",
                     "quantity", "price", "amount", "fee", "created_at"],
                    (trade.id, trade.account_id, trade.trade_date,
                     trade.order_book_id, trade.side, trade.quantity,
                     trade.price, trade.amount, trade.fee, _now_iso()))
            db.execute("DELETE FROM paper_positions WHERE account_id = ?",
                       (self.account_id,))
            now = _now_iso()
            for pos in self.broker.positions.values():
                if pos.quantity <= 0:
                    continue
                db.replace_into(
                    "paper_positions",
                    ["account_id", "order_book_id", "quantity", "available",
                     "avg_price", "updated_at"],
                    (self.account_id, pos.order_book_id, pos.quantity,
                     pos.available, pos.avg_price, now))
            snapshot = self.broker.snapshot()
            initial = float(self.account["initial_capital"])
            return_pct = ((snapshot["total_value"] - initial) / initial * 100.0
                          if initial else 0.0)
            db.replace_into(
                "paper_equity",
                ["account_id", "trade_date", "cash", "market_value",
                 "total_value", "return_pct", "benchmark_close"],
                (self.account_id, self.trade_date, snapshot["cash"],
                 snapshot["market_value"], snapshot["total_value"],
                 return_pct, bench_close))
            db.replace_into(
                "paper_intraday_equity",
                ["account_id", "trade_date", "minute_dt", "total_value",
                 "cash", "market_value"],
                (self.account_id, self.trade_date, minute_str,
                 snapshot["total_value"], snapshot["cash"],
                 snapshot["market_value"]))
            db.execute(
                """UPDATE paper_accounts
                   SET cash = ?, last_trade_date = ?, updated_at = ?
                   WHERE id = ?""",
                (self.broker.cash, self.trade_date, now, self.account_id))
            self.broker.trades = []       # 已落库，防重复（engine 同款）

    def _benchmark_close(self):
        """结算基准收盘：尽力取当日日线（未发布 → None，决策 2）。"""
        try:
            benchmark = self.account.get("benchmark")
            day = datetime.strptime(self.trade_date, "%Y-%m-%d").date()
            bar = self.daily_provider.get_bar(benchmark, day)
            if bar and bar.get("close"):
                return float(bar["close"])
        except Exception:  # noqa: BLE001
            pass
        return None

    # ---- tick 模式时间线（快照轮询驱动）----

    def _tick_loop(self) -> dict:
        """tick 主循环：撮合窗口内每 snapshot_interval 一次 _process_tick；
        窗口外 60s 分片睡到边界（停止请求感知一致、整分对齐）。"""
        interval = self.snapshot_interval
        while True:
            if self._check_stop():
                return self._finish(RUNNER_STOPPED, "收到停止请求")
            now = self.clock.now()
            mh, mm = MORNING_START
            eh, em = MORNING_END
            ah, am = AFTERNOON_START
            fh, fm = MATCH_END
            base = now.replace(second=0, microsecond=0)
            morning_start = base.replace(hour=mh, minute=mm)
            morning_end = base.replace(hour=eh, minute=em)
            afternoon_start = base.replace(hour=ah, minute=am)
            match_end = base.replace(hour=fh, minute=fm)
            if now >= match_end:
                self._settle()
                self._after_trading_end()
                return self._finish(RUNNER_EXITED)
            in_window = (morning_start <= now < morning_end) or \
                (afternoon_start <= now < match_end)
            if not in_window:
                candidates = [b for b in (morning_start, afternoon_start,
                                          match_end) if b > now]
                target = min(candidates) if candidates else match_end
                wait = (target - self.clock.now()).total_seconds()
                self.clock.sleep(min(_LUNCH_SLEEP_CHUNK, max(1, wait)))
                continue
            minute = now.replace(second=0, microsecond=0)
            if self._last_minute is None and self.driver == "jq":
                self._preload_missed(minute)
            try:
                self._process_tick(now, minute)
            except (ClockExhausted, RunnerPause):
                raise
            except Exception:  # noqa: BLE001 — 取数/落库层异常兜底
                self._on_error(minute, Exception("tick processing failed"))
            self.clock.sleep(interval)

    def _process_tick(self, now: datetime, minute: datetime):
        """单 tick：快照轮询 → 合成 bar → 估值价 → （节流）驱动 → 每分钟落库。

        落库门 `_last_persist_minute`：每撮合分钟一次（PK=minute_dt），DB
        负载与分钟模式一致；`_last_minute` 同步置位（结算/心跳/预载门复用）。
        """
        minute_str = minute.strftime("%Y-%m-%d %H:%M:%S")
        self.current_minute_dt = minute
        self.session.set_current_minute(minute_str)
        self._refresh_snapshots()
        self._synthetic_bars(minute_str)
        self._update_prices()
        try:
            if self.driver == "jq":
                self._dispatch_jq(minute)      # 注册时刻派发（T5 幂等守卫）
                if self._last_handle_minute != minute:
                    self._last_handle_minute = minute
                    self.runtime.run_minute(now, self.session.bar_dict)
            else:
                throttle = int(self._cfg("PAPER_TICK_HANDLE_BAR_INTERVAL_SEC",
                                         60))
                if self._last_handle_bar_dt is None or \
                        (now - self._last_handle_bar_dt).total_seconds() \
                        >= throttle:
                    self._last_handle_bar_dt = now
                    handle_bar = getattr(self._rq_module, "handle_bar", None)
                    if callable(handle_bar):
                        from app.paper.rqalpha_shim import _SHIM_LOCK
                        with _SHIM_LOCK:
                            handle_bar(self.session.context,
                                       self.session.bar_dict)
            self.consecutive_errors = 0
        except Exception as exc:  # noqa: BLE001 — 策略错误隔离（spec §6.5）
            self._on_error(minute, exc)
        finally:
            self._last_minute = minute
            if self._last_persist_minute != minute:
                self._last_persist_minute = minute
                self._persist_minute(minute_str)

    def _synthetic_bars(self, minute_str: str):
        """tick bar_dict 数据源：快照合成单根「分钟 bar」（OHLC=最新价）。

        IntradayBarDict/BarShim/_JQBar 链零改动；high/low 非真实日内极值
        （已知局限，Self-Review 现场确认清单登记）。stale/无价标的不注入。
        """
        for obid, snap in list(self._latest_snapshots.items()):
            if snap.get("stale"):
                continue
            try:
                price = float(snap.get("last_price"))
            except (TypeError, ValueError):
                continue
            if price <= 0:
                continue
            self.session._minute_bars[str(obid)] = [{
                "datetime": minute_str, "open": price, "high": price,
                "low": price, "close": price,
                "volume": snap.get("volume") or 0.0,
                "amount": snap.get("amount") or 0.0,
            }]

    # ---- 崩溃恢复（T9）----

    def _replay_needed(self) -> bool:
        """当日已有盘中净值行 → 本进程是崩溃/停止后的恢复启动。"""
        with self._tx() as db:
            row = db.fetchone(
                "SELECT COUNT(*) AS n FROM paper_intraday_equity"
                " WHERE account_id = ? AND trade_date = ?",
                (self.account_id, self.trade_date))
        return bool(row and int(row["n"]) > 0)

    def _replay(self):
        """干跑重放（决策 5）：分钟模式 window_start → now-1m；tick 仅告警。

        数据源 paper_minute_cache（load_cached，零网络）；broker.dry_run
        抑制成交但保留校验/拒单/合成返回；不写 DB（fired/净值/持仓——
        崩溃前记录即一致基线）；fired 集合防重发（T7 分钟级调和语义）。
        重放耗时跨分钟的间隙分钟不补：重放结束后 live 循环自当前时刻
        继续，重放期间流逝的间隙分钟不再派发——at-most-once 容忍
        （决策 3；T9 审查结转登记）。
        """
        now = self.clock.now().replace(second=0, microsecond=0)
        if not self._replay_needed():
            return
        if self.mode != "minute":
            logger.warning(
                "paper runner %s: tick 模式不支持分钟重放，仅状态恢复"
                " + 重新 init（决策 5）", self.account_id)
            return
        ws_h, ws_m = self.window_start
        start = now.replace(hour=ws_h, minute=ws_m)
        logger.warning("paper runner %s: 检测到当日盘中状态，干跑重放 %s → %s",
                       self.account_id, start, now)
        self._replay_mode = True
        self.broker.dry_run = True
        try:
            self._enter_pre(start)       # 盘前钩子（幂等，live 循环跳过）
            morning_lo = MORNING_START[0] * 60 + MORNING_START[1]
            morning_hi = MORNING_END[0] * 60 + MORNING_END[1]
            afternoon_lo = AFTERNOON_START[0] * 60 + AFTERNOON_START[1]
            match_hi = MATCH_END[0] * 60 + MATCH_END[1]
            m = start
            while m < now:
                hod = m.hour * 60 + m.minute
                in_window = (morning_lo <= hod < morning_hi) or \
                    (afternoon_lo <= hod < match_hi)
                if in_window:
                    try:
                        self._process_minute(m, replay=True)
                    except (ClockExhausted, RunnerPause):
                        raise
                    except Exception:  # noqa: BLE001 — 重放层异常兜底
                        self._on_error(m, Exception("replay minute failed"))
                m += timedelta(minutes=1)
        finally:
            self.broker.dry_run = False
            self._replay_mode = False

    # ---- 收盘结算 / 收尾 ----

    def _settle(self):
        last = self._last_minute or self.clock.now().replace(second=0,
                                                             microsecond=0)
        minute_str = last.strftime("%Y-%m-%d %H:%M:%S")
        self.current_minute_dt = last
        self.session.set_current_minute(minute_str)
        self._update_prices()
        self._persist_minute(minute_str, settle=True)

    def _after_trading_end(self):
        try:
            if self.driver == "jq":
                self.runtime.run_after_trading_end(self.clock.now())
            else:
                after = getattr(self._rq_module, "after_trading_end", None)
                if callable(after):
                    from app.paper.rqalpha_shim import _SHIM_LOCK
                    with _SHIM_LOCK:
                        after(self.session.context)
        except Exception:  # noqa: BLE001 — 收尾钩子错误不翻成败
            logger.exception("paper runner after_trading_end failed: %s",
                             self.account_id)

    def _finish(self, status: str, message: str | None = None) -> dict:
        with self._tx() as db:
            db.replace_into(
                "paper_runners",
                ["account_id", "trade_date", "pid", "status", "started_at",
                 "last_heartbeat", "next_fire_at", "message"],
                (self.account_id, self.trade_date, os.getpid(), status,
                 self.started_at, _now_iso(), None, message))
        return {"account_id": self.account_id, "status": status,
                "trades": self._trades_count(), "message": message}

    def _trades_count(self) -> int:
        with self._tx() as db:
            row = db.fetchone(
                "SELECT COUNT(*) AS n FROM paper_trades"
                " WHERE account_id = ? AND trade_date = ?",
                (self.account_id, self.trade_date))
        return int(row["n"]) if row else 0

    # ---- 主循环 ----

    def run(self) -> dict:
        self.setup()
        self._start_heartbeat()
        try:
            self._replay()              # 崩溃恢复（T9，决策 5）
            return self._run_loop()
        except RunnerPause as exc:
            self._pause_account(str(exc))
            return self._finish(RUNNER_ERROR, str(exc))
        except Exception as exc:  # noqa: BLE001 — 兜底：状态必落库
            logger.exception("paper runner fatal: account=%s", self.account_id)
            return self._finish(RUNNER_ERROR, f"runner 致命错误: {exc}")
        finally:
            self._stop_heartbeat()

    def _run_loop(self) -> dict:
        now = self.clock.now()
        ws_h, ws_m = self.window_start
        # 早于 window_start 启动（supervisor 09:10 拉起）：等到 09:15
        start_dt = now.replace(hour=ws_h, minute=ws_m, second=0, microsecond=0)
        while self.clock.now() < start_dt:
            if self._check_stop():
                return self._finish(RUNNER_STOPPED, "收到停止请求（盘前）")
            self.clock.sleep(min(60, max(
                1, (start_dt - self.clock.now()).total_seconds())))
        # observe-only：initialize/before_trading_start（决策 1：不派发不撮合）
        self._enter_pre(start_dt)
        if self.mode == "tick":
            return self._tick_loop()
        while True:
            if self._check_stop():
                return self._finish(RUNNER_STOPPED, "收到停止请求")
            now = self.clock.now().replace(second=0, microsecond=0)
            mh, mm = MORNING_START
            eh, em = MORNING_END
            ah, am = AFTERNOON_START
            fh, fm = MATCH_END
            morning_start = now.replace(hour=mh, minute=mm, second=0,
                                        microsecond=0)
            morning_end = now.replace(hour=eh, minute=em, second=0,
                                      microsecond=0)
            afternoon_start = now.replace(hour=ah, minute=am, second=0,
                                          microsecond=0)
            match_end = now.replace(hour=fh, minute=fm, second=0,
                                    microsecond=0)
            if now >= match_end:
                self._settle()
                self._after_trading_end()
                return self._finish(RUNNER_EXITED)
            if morning_end <= now < afternoon_start:
                # 午休：睡到 13:00（60s 分片，停止请求感知）
                wait = (afternoon_start - self.clock.now()).total_seconds()
                self.clock.sleep(min(_LUNCH_SLEEP_CHUNK, max(1, wait)))
                continue
            if now < morning_start:
                wait = (morning_start - self.clock.now()).total_seconds()
                self.clock.sleep(min(_LUNCH_SLEEP_CHUNK, max(1, wait)))
                continue
            if self._last_minute is None and self.driver == "jq":
                self._preload_missed(now)   # 迟到启动/respawn：过期调度不补发
            # 撮合窗口内：处理当前分钟（未处理过），然后睡到下一分钟界
            if self._last_minute is None or self._last_minute < now:
                try:
                    self._process_minute(now)
                except (ClockExhausted, RunnerPause):
                    raise
                except Exception:  # noqa: BLE001 — _process_minute 已内捕；
                    # 此处兜住取数/落库层异常（计错误熔断同路径）
                    self._on_error(now, Exception("minute processing failed"))
            wait = (now + timedelta(minutes=1)
                    - self.clock.now()).total_seconds()
            if wait > 0:
                self.clock.sleep(min(_LUNCH_SLEEP_CHUNK, wait))
            else:
                self.clock.sleep(1)   # 处理超时越界：1s 推进防原地死循环

    def _enter_pre(self, start_dt: datetime):
        """09:15 observe-only：jq=run_before_trading_start；rqalpha=init。

        幂等（_pre_done）：重放路径已先行调用时，live 循环跳过——
        initialize/before_trading_start 当日只跑一次（聚宽/rqalpha 语义）。
        """
        if self._pre_done:
            return
        try:
            if self.driver == "jq":
                self.runtime.run_before_trading_start(start_dt)
            else:
                init_fn = getattr(self._rq_module, "init", None)
                if callable(init_fn):
                    from app.paper.rqalpha_shim import _SHIM_LOCK
                    with _SHIM_LOCK:
                        init_fn(self.session.context)
            self._beat_once()
            self._pre_done = True
        except Exception as exc:  # noqa: BLE001 — 盘前钩子错误同样熔断计数
            self.consecutive_errors += 1
            logger.exception("paper runner pre-open hook failed: account=%s",
                             self.account_id)
            if self.consecutive_errors >= int(
                    self._error_limit
                    or self._cfg("PAPER_CONSECUTIVE_ERROR_LIMIT", 20)):
                raise RunnerPause(f"盘前钩子连续错误: {exc}")

    def _pause_account(self, message: str):
        with self._tx() as db:
            db.execute(
                "UPDATE paper_accounts SET status = 'paused', updated_at = ?"
                " WHERE id = ?", (_now_iso(), self.account_id))
        logger.warning("paper runner auto-paused account=%s: %s",
                       self.account_id, message)


class RunnerPause(Exception):
    """错误熔断触发：账户自动暂停 + runner error 退出。"""


# ---------------------------------------------------------------------------
# 入口
# ---------------------------------------------------------------------------

def build_runner_app(batch_db_config: dict | None = None):
    """runner 子进程的最小 Flask app（current_app.config 依赖见模块 docstring）。

    键名已对实名核实：DB 凭据键是 DB_HOST/DB_PORT/DB_USER/DB_PASSWORD/DB_NAME
    （database.py:67-71 直读这五个，**不存在 MYSQL_*** 键）；CONFIG 是
    dict{env: Config}，直接下标（getattr(CONFIG, env) 必 AttributeError）。
    mariadb 权威连接参数 = supervisor 注入的 PAPER_RUNNER_DB_CONFIG env
    （main() 解析后构造 db_config_dict），Flask config 键仅供同进程消费兜底。
    batch_db_config：supervisor 注入的 batch 登记表连接参数，回填 DB_TYPE /
    DB_* 供子进程中未显式传 config_dict 的 batch 连接兜底。
    """
    from flask import Flask
    from app.config import CONFIG, CONFIG_ENV
    cfg = CONFIG[CONFIG_ENV]
    app = Flask("paper_runner")
    for key in ("DB_TYPE", "DB_HOST", "DB_PORT", "DB_USER", "DB_PASSWORD",
                "DB_NAME", "BACKTEST_BASE_DIR", "BACKTEST_BATCH_DB_PATH",
                "BACKTEST_PAPER_DB_PATH", "RQALPHA_BUNDLE_PATH"):
        value = getattr(cfg, key, None)
        if value is not None:
            app.config[key] = value
    # 环境变量兜底：BACKTEST_* 不被子进程脱敏拦截，生产路径仍经此覆盖；
    # DB_* 一段仅对手动直跑生效——supervisor spawn 走 scrub_child_env
    # （DB_* 前缀被拉黑），生产凭据只经 PAPER_RUNNER_DB_CONFIG JSON
    # （见 main() 解析），不依赖本循环
    for env_key in ("BACKTEST_BASE_DIR", "BACKTEST_PAPER_DB_PATH",
                    "BACKTEST_BATCH_DB_PATH", "DB_TYPE", "DB_HOST", "DB_PORT",
                    "DB_USER", "DB_PASSWORD", "DB_NAME"):
        if os.environ.get(env_key):
            app.config[env_key] = os.environ[env_key]
    if batch_db_config and batch_db_config.get("db_type") == "mariadb":
        app.config["DB_TYPE"] = "mariadb"
        for key in ("DB_HOST", "DB_PORT", "DB_NAME", "DB_USER", "DB_PASSWORD"):
            if batch_db_config.get(key.lower()) is not None:
                app.config[key] = batch_db_config[key.lower()]
    app.config["TESTING"] = True
    return app


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m app.paper.runner",
        description="模拟实盘盘中 runner（minute/tick 账户）")
    parser.add_argument("--account", required=True, help="paper_accounts.id")
    args = parser.parse_args(argv)
    # pop 而非 get：解析后立即从本进程 env 移除——同进程代码经
    # os.environ 读取、及此后 spawn 的子进程 env 继承都拿不到这份
    # 凭据 JSON。边界（非「闭环」）：只覆盖 os.environ/env 继承面，
    # Linux /proc/self/environ 可能仍留 exec 时快照；内存里的
    # db_config_dict 继续用于本进程 DB 连接（职责所在）
    raw_batch = os.environ.pop("PAPER_RUNNER_BATCH_DB_CONFIG", None)
    batch_db_config = json.loads(raw_batch) if raw_batch else None
    app = build_runner_app(batch_db_config=batch_db_config)
    with app.app_context():
        logging.basicConfig(
            level=logging.INFO,
            format="%(asctime)s %(levelname)s %(name)s %(message)s")
        db_config = None
        raw = os.environ.pop("PAPER_RUNNER_DB_CONFIG", None)
        if raw:
            db_config = json.loads(raw)
        runner = IntradayRunner(args.account, db_config_dict=db_config,
                                batch_db_config_dict=batch_db_config)
        summary = runner.run()
        print(json.dumps(summary, ensure_ascii=False))
        return 0 if summary["status"] in (RUNNER_EXITED, RUNNER_STOPPED) else 1


if __name__ == "__main__":
    import sys
    sys.exit(main())
