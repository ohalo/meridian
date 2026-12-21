# -*- coding: utf-8 -*-
"""runner 骨架：分钟模式全程驱动 / 状态机边界 / 落库 / 心跳 / 错误熔断 /
停止请求 / 盘前规则 / 尾项 15 引擎路由。HTTP 全离线（fake provider 注入）。"""
import json
import os
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest import mock

from flask import Flask

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

try:
    from app.paper.runner import FEATURE_JQ_DISPATCH   # T7 置 True
except ImportError:      # T6 red 阶段 runner 未实装
    FEATURE_JQ_DISPATCH = False


class ClockExhausted(Exception):
    pass


class FakeClock:
    """脚本时钟：sleep 精确推进；超过 end 抛 ClockExhausted（防死循环）。"""

    def __init__(self, start, end):
        self.t = start
        self.end = end

    def now(self):
        return self.t

    def sleep(self, seconds):
        self.t = self.t + timedelta(seconds=seconds)
        if self.t > self.end:
            raise ClockExhausted(f"fake clock exhausted at {self.t}")


class FakeMinuteProvider:
    """分钟行情替身：09:30-11:30 / 13:01-15:00 每分钟一根（收盘=10+i*0.01）。"""

    interval_min = 1

    def __init__(self, obids, trade_date):
        self._obids = list(obids)
        self._date = trade_date
        self._bars = {}
        i = 0
        for h, m0, m1 in ((9, 30, 60), (10, 0, 60), (11, 0, 30),
                          (13, 0, 60), (14, 0, 60)):
            for m in range(m0, m1):
                if h == 11 and m >= 30:
                    continue
                hh, mm = h, m
                if mm >= 60:
                    continue
                i += 1
                dt = f"{trade_date} {hh:02d}:{mm:02d}:00"
                for obid in self._obids:
                    self._bars.setdefault(obid, []).append({
                        "datetime": dt, "open": 10.0, "high": 10.5,
                        "low": 9.5, "close": round(10.0 + i * 0.01, 4),
                        "volume": 1000.0, "amount": 1e4})

    def get_bars(self, obid):
        return list(self._bars.get(obid, []))

    def load_cached(self, trade_date, start_dt, end_dt, order_book_id=None):
        # 签名对齐真实 MinuteBarProvider.load_cached（含 order_book_id 过滤）
        ids = [order_book_id] if order_book_id else list(self._obids)
        out = []
        for obid in ids:
            for b in self._bars.get(obid, []):
                if (b["datetime"][:10] == trade_date
                        and start_dt <= b["datetime"] <= end_dt):
                    out.append(b)
        return out

    def purge(self, retention_days):
        return 0


class OfflineMinuteProvider(FakeMinuteProvider):
    """断网 fixture（T9 审查结转 Tc）：get_bars 恒抛（模拟上游全断）；
    load_cached 照常（本地缓存）——重放数据源必须仅缓存，零网络钉。

    T10 审查 Minor-3：增 load_cached_calls 计数——平账户跟踪集空时重放
    两个取数面（_refresh_minute_bars/_resolve_price 重放分支）不可达，
    零网络断言空转（变异走 get_bars 仍绿）；用例播种持仓使跟踪集非空，
    正钉（load_cached > 0）+ 负钉（get_bars == 0）真实咬合。
    """

    def __init__(self, obids, trade_date):
        super().__init__(obids, trade_date)
        self.get_bars_calls = 0
        self.load_cached_calls = 0

    def get_bars(self, obid):
        self.get_bars_calls += 1
        raise ConnectionError("模拟断网：上游行情源全不可用")

    def load_cached(self, trade_date, start_dt, end_dt, order_book_id=None):
        self.load_cached_calls += 1
        return super().load_cached(trade_date, start_dt, end_dt,
                                   order_book_id=order_book_id)


class FakeDailyProvider:
    """日线替身：单交易日；get_bar 收盘 10.0；历史 3 根。

    publish_today=False 模拟盘中现实：当日日线 15:30 后才发布——
    execution_price 的日线落回路径（T4：resolver None → provider）盘中
    取不到当日 bar → None → 拒单（stale 拒撮合钉依赖此形态）。
    """

    def __init__(self, trade_date, publish_today=True):
        self._date = trade_date
        self._publish_today = publish_today

    def get_trade_dates(self, benchmark, start, end):
        return [self._date] if str(start) <= self._date <= str(end) else []

    def latest_trade_date(self, benchmark, today):
        return self._date

    def get_bar(self, obid, day):
        if str(day) == self._date:
            if not self._publish_today:
                return None
            return {"open": 10.0, "high": 10.5, "low": 9.5, "close": 10.0,
                    "volume": 1e6, "amount": 1e7}
        return None

    def get_history_bars(self, obid, day, count, field):
        return [10.0] * int(count)


class FakeSnapshotProvider:
    """快照行情替身：固定价；stale 开关模拟全链路失败（T3 契约形态）。"""

    def __init__(self, prices, stale=False):
        self.prices = dict(prices)
        self.stale = stale
        self.calls = 0

    def get_snapshots(self, codes):
        self.calls += 1
        out = {}
        for c in codes:
            price = self.prices.get(c)
            if price is None:
                continue
            out[c] = {"last_price": price, "preclose": None, "name": c,
                      "volume": 1000.0, "amount": price * 1000.0,
                      "ts": "2026-12-15T09:30:00",
                      "stale": self.stale, "age_sec": 0.0}
        return out


# bar_dict 跟踪集 = 持仓 ∪ 已缓存分钟行情（daily LazyBarDict 同口径）——
# 策略下单不依赖 bar_dict 可见性，撮合价走 resolver（未跟踪标的按需抓取）
# 计划偏离注记：计划原文缺 `from rqalpha.api import *`——仓库现实是 rqalpha
# 风格策略源码自带该 import（test_paper_unified_strategy.py:22 _RQ_CODE 同款），
# exec 在 rqalpha_shim_installed 上下文内完成 API 绑定；缺 import 则裸
# order_shares 在 handle_bar 调用期 NameError。以现实为准补齐。
RQ_STRATEGY = """
from rqalpha.api import *


def init(context):
    context.fired = False


def handle_bar(context, bar_dict):
    if context.fired:
        return
    order_shares('600519.XSHG', 100)
    context.fired = True
"""

RQ_BOOM_STRATEGY = """
def handle_bar(context, bar_dict):
    raise RuntimeError('boom')
"""

# T8：tick 模式 rqalpha 策略。计划偏离注记：计划原文缺
# `from rqalpha.api import *`——与 RQ_STRATEGY 同款现实（rqalpha_shim_installed
# 注入假 rqalpha.api 模块，缺 import 则裸 order_shares 在 handle_bar 调用期
# NameError），以现实为准补齐。
RQ_TICK_BUY_STRATEGY = """
from rqalpha.api import *


def init(context):
    context.fired = False


def handle_bar(context, bar_dict):
    if context.fired:
        return
    order_shares('600519.XSHG', 100)
    context.fired = True
"""

RQ_TICK_COUNT_STRATEGY = """
CALLS = []


def handle_bar(context, bar_dict):
    CALLS.append(str(context.now))
"""

# 附带任务 5（T6-Minor-3）：第 1/3 次调用炸、第 2 次好——钉「成功复位
# consecutive_errors」行；无复位则第 3 次错误触阈值（error_limit=2）熔断
RQ_FLAKY_STRATEGY = """
from rqalpha.api import *

CALLS = []


def handle_bar(context, bar_dict):
    CALLS.append(1)
    if len(CALLS) in (1, 3):
        raise RuntimeError('flaky boom')
"""

JQ_STRATEGY = """
from jqdata import *

FIRED = []


def initialize(context):
    context.stock = '600519.XSHG'
    run_daily(buy, time='9:31')


def buy(context):
    FIRED.append(str(context.now))
    order(context.stock, 100)
"""

JQ_EARLY_STRATEGY = """
from jqdata import *

FIRED = []


def initialize(context):
    context.stock = '600519.XSHG'
    run_daily(early, time='9:25')
    run_daily(buy, time='9:31')


def early(context):
    FIRED.append('early')
    order(context.stock, 100)


def buy(context):
    FIRED.append('buy')
    order(context.stock, 100)
"""

JQ_TWICE_STRATEGY = """
from jqdata import *

FIRED = []


def initialize(context):
    context.stock = '600519.XSHG'
    run_daily(buy, time='9:31')
    run_daily(sell_later, time='9:31')


def buy(context):
    FIRED.append('buy')
    order(context.stock, 100)


def sell_later(context):
    FIRED.append('sell_later')
"""

# 附带任务 2（计划级洞）：jq 别名 money/成交额 → total_turnover 消费面
# （jq_compat._FIELD_ALIASES + _history feed 分支 _feed_num(b.get(f))）——
# RunnerFeed bar 缺 total_turnover 键时策略取全 NaN
JQ_MONEY_STRATEGY = """
from jqdata import *

RESULT = []


def initialize(context):
    context.stock = '600519.XSHG'
    run_daily(check_money, time='9:31')


def check_money(context):
    m = get_bars(context.stock, 2, '1m', ['money'], include_now=True)
    d = get_bars(context.stock, 1, '1d', ['money'], include_now=True)
    RESULT.append([float(m['money'].iloc[-1]), float(d['money'].iloc[-1])])
"""

# T7 审查附带补钉：cutoff 精确边界——run_daily(time='9:30') 的 sort_key==570
# 恰在首撮合分钟 cutoff（审查者探针 FIRED=['buy30'] 形态改造成 JQ 策略源：
# _preload_missed 严格 < 不吞边界调度，_dispatch_jq == 正常派发成交）
JQ_BOUNDARY_STRATEGY = """
from jqdata import *

FIRED = []


def initialize(context):
    context.stock = '600519.XSHG'
    run_daily(buy30, time='9:30')


def buy30(context):
    FIRED.append('buy30')
    order(context.stock, 100)
"""

# T9：崩溃恢复重放——buy@9:31（预置 fired，重放跳过）+ probe@9:45
# （未-fire，重放干跑派发重建策略内存态）
JQ_REPLAY_STRATEGY = """
from jqdata import *

FIRED = []


def initialize(context):
    context.stock = '600519.XSHG'
    run_daily(buy, time='9:31')
    run_daily(probe, time='9:45')


def buy(context):
    FIRED.append('buy')
    order(context.stock, 100)


def probe(context):
    FIRED.append('probe')
"""


class RunnerTestCase(unittest.TestCase):
    trade_date = "2026-12-15"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self._old_env = {k: os.environ.get(k) for k in
                         ("BACKTEST_BASE_DIR", "BACKTEST_PAPER_DB_PATH",
                          "BACKTEST_BATCH_DB_PATH")}
        os.environ["BACKTEST_BASE_DIR"] = str(self.base)
        os.environ["BACKTEST_PAPER_DB_PATH"] = str(self.base / "paper.sqlite3")
        os.environ["BACKTEST_BATCH_DB_PATH"] = str(self.base / "batch.sqlite3")
        app = Flask(__name__)
        app.config.update(DB_TYPE="sqlite",
                          BACKTEST_BASE_DIR=str(self.base),
                          BACKTEST_PAPER_DB_PATH=str(self.base / "paper.sqlite3"),
                          BACKTEST_BATCH_DB_PATH=str(self.base / "batch.sqlite3"),
                          TESTING=True)
        self.app_ctx = app.app_context()
        self.app_ctx.push()
        from app.paper.db import init_paper_database
        from app.database import get_db_connection
        with get_db_connection("paper") as db:
            init_paper_database(db)

    def tearDown(self):
        self.app_ctx.pop()
        for k, v in self._old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self.tmp.cleanup()

    def _make_account(self, **over):
        from app.paper.db import paper_transaction
        payload = {
            "id": "acct1", "name": "盘中测试", "strategy_id": "s1",
            "initial_capital": 100000.0, "cash": 100000.0,
            "start_date": self.trade_date, "price_mode": "close",
            "benchmark": "000300.XSHG", "execution_mode": "minute",
            "minute_interval": 1, "window_start": "09:15",
            "window_end": "15:30", "snapshot_interval_sec": 5,
            "status": "running",
        }
        payload.update(over)
        now = datetime.now().isoformat(timespec="seconds")
        with paper_transaction() as db:
            db.replace_into(
                "paper_accounts",
                ["id", "name", "strategy_id", "initial_capital", "cash",
                 "start_date", "price_mode", "benchmark", "execution_mode",
                 "minute_interval", "window_start", "window_end",
                 "snapshot_interval_sec", "status", "created_at",
                 "updated_at"],
                tuple(payload[k] for k in
                      ("id", "name", "strategy_id", "initial_capital",
                       "cash", "start_date", "price_mode", "benchmark",
                       "execution_mode", "minute_interval", "window_start",
                       "window_end", "snapshot_interval_sec", "status"))
                + (now, now))
        return payload

    def _runner(self, clock, code=RQ_STRATEGY, engine="rqalpha",
                daily_provider=None, minute_provider=None, **kw):
        # minute_provider 可注入（T9 审查结转 Tc：断网 fixture）
        from app.paper import runner as runner_mod
        rn = runner_mod.IntradayRunner(
            "acct1",
            clock=clock,
            minute_provider=(minute_provider if minute_provider is not None
                            else FakeMinuteProvider(["600519.XSHG",
                                                     "000300.XSHG"],
                                                    self.trade_date)),
            daily_provider=(daily_provider
                            or FakeDailyProvider(self.trade_date)),
            **kw)
        patches = [
            mock.patch.object(runner_mod.strategy_source,
                              "load_code_for_account",
                              lambda account: code),
            mock.patch.object(runner_mod.strategy_source,
                              "engine_for_account", lambda account: engine),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        return rn

    # ---- rqalpha 风格：分钟模式全程 ----

    def test_minute_mode_full_day(self):
        self._make_account()
        clock = FakeClock(datetime(2026, 12, 15, 9, 10, 0),
                          datetime(2026, 12, 15, 15, 5, 0))
        rn = self._runner(clock)
        summary = rn.run()
        self.assertEqual(summary["status"], "exited")
        # 订单在 9:30 首个撮合分钟成交（resolver 按需抓取定价，不依赖
        # bar_dict 跟踪集；此后 _refresh_minute_bars 每分钟缓存刷新）
        from app.paper.db import paper_transaction
        with paper_transaction() as db:
            trades = db.fetchall(
                "SELECT * FROM paper_trades WHERE account_id='acct1'")
            positions = db.fetchall(
                "SELECT * FROM paper_positions WHERE account_id='acct1'")
            equity = db.fetchall(
                "SELECT * FROM paper_intraday_equity WHERE account_id='acct1'")
            day_row = db.fetchone(
                "SELECT * FROM paper_equity WHERE account_id='acct1'"
                " AND trade_date='2026-12-15'")
            acct = db.fetchone(
                "SELECT * FROM paper_accounts WHERE id='acct1'")
            run_row = db.fetchone(
                "SELECT * FROM paper_runners WHERE account_id='acct1'")
        self.assertEqual(len(trades), 1)
        self.assertEqual(trades[0]["order_book_id"], "600519.XSHG")
        self.assertEqual(trades[0]["quantity"], 100)
        self.assertEqual(positions[0]["quantity"], 100)
        self.assertGreater(len(equity), 100)          # 盘中净值点逐分钟
        # 附带任务 4（T6-Minor-1）：决策 1 observe-only——盘前不落盘中净值点
        # （09:30 前无 paper_intraday_equity 行）
        self.assertTrue(all(e["minute_dt"] >= "2026-12-15 09:30:00"
                            for e in equity))
        self.assertIsNotNone(day_row)
        self.assertAlmostEqual(day_row["total_value"],
                               equity[-1]["total_value"], places=2)
        self.assertEqual(acct["last_trade_date"], self.trade_date)
        self.assertLess(acct["cash"], 100000.0)
        self.assertEqual(run_row["status"], "exited")
        self.assertIsNotNone(run_row["last_heartbeat"])

    def test_pre_open_observe_only(self):
        # 9:15-9:30 只跑 init/before_trading_start，不派发不撮合；
        # 启动时已过注册时刻的调度标记 missed（不迟到补发，决策 1/尾项注记）
        self._make_account()
        clock = FakeClock(datetime(2026, 12, 15, 10, 0, 0),
                          datetime(2026, 12, 15, 15, 5, 0))
        rn = self._runner(clock, code=JQ_STRATEGY, engine="jq")
        summary = rn.run()
        self.assertEqual(summary["status"], "exited")
        from app.paper.db import paper_transaction
        with paper_transaction() as db:
            trades = db.fetchall(
                "SELECT * FROM paper_trades WHERE account_id='acct1'")
            fired = db.fetchall(
                "SELECT * FROM paper_fired_schedules"
                " WHERE account_id='acct1' AND trade_date='2026-12-15'")
        # 10:00 启动：9:31 调度已过期 → 只记 missed，不成交
        self.assertEqual(trades, [])
        self.assertEqual(len(fired), 1)
        self.assertIn("buy", fired[0]["schedule_key"])

    # ---- jq 风格：注册时刻派发 + 去重 ----

    def test_jq_minute_dispatch_and_dedup(self):
        self._make_account()
        clock = FakeClock(datetime(2026, 12, 15, 9, 10, 0),
                          datetime(2026, 12, 15, 15, 5, 0))
        rn = self._runner(clock, code=JQ_STRATEGY, engine="jq")
        summary = rn.run()
        self.assertEqual(summary["status"], "exited")
        from app.paper.db import paper_transaction
        with paper_transaction() as db:
            trades = db.fetchall(
                "SELECT * FROM paper_trades WHERE account_id='acct1'")
            fired = db.fetchall(
                "SELECT * FROM paper_fired_schedules"
                " WHERE account_id='acct1' AND trade_date='2026-12-15'")
        self.assertEqual(len(trades), 1)               # 9:31 派发一次
        self.assertEqual(len(fired), 1)

    def test_jq_runtime_source_helper(self):
        # 尾项 15 配套：load_runtime_source_for_account 旧 id 回退分支
        # （batch 行分支在 T7 用 registry 补测）
        from app.paper import strategy_source
        with mock.patch("app.backtest.services.runner.load_strategy",
                        return_value="LEGACY_CODE"):
            name, text = strategy_source.load_runtime_source_for_account(
                {"strategy_uuid": "", "strategy_id": "s1"})
        self.assertEqual(name, "s1")
        self.assertEqual(text, "LEGACY_CODE")

    # ---- 错误熔断 ----

    def test_consecutive_errors_pause_account(self):
        self._make_account()
        clock = FakeClock(datetime(2026, 12, 15, 9, 10, 0),
                          datetime(2026, 12, 15, 15, 5, 0))
        rn = self._runner(clock, code=RQ_BOOM_STRATEGY, error_limit=3)
        summary = rn.run()
        self.assertEqual(summary["status"], "error")
        from app.paper.db import paper_transaction
        with paper_transaction() as db:
            acct = db.fetchone(
                "SELECT * FROM paper_accounts WHERE id='acct1'")
            run_row = db.fetchone(
                "SELECT * FROM paper_runners WHERE account_id='acct1'")
        self.assertEqual(acct["status"], "paused")     # spec §6.5 自动暂停
        self.assertEqual(run_row["status"], "error")
        self.assertIn("连续错误", run_row["message"] or "")

    # ---- 停止请求 ----

    def test_stop_request_exits_gracefully(self):
        self._make_account()
        clock = FakeClock(datetime(2026, 12, 15, 9, 10, 0),
                          datetime(2026, 12, 15, 15, 5, 0))
        rn = self._runner(clock)
        rn.setup()   # setup 会写入 runners 行（status=running）
        # setup 之后预置 stopping（supervisor 停止路径）→ _check_stop 感知
        from app.paper.db import paper_transaction
        with paper_transaction() as db:
            db.execute("UPDATE paper_runners SET status = 'stopping'"
                       " WHERE account_id = 'acct1'")
        self.assertTrue(rn._check_stop())
        # 账户被暂停 → 同样终止（spec §6：paused/deleted 即时终止）
        rn._stop_requested = False
        with paper_transaction() as db:
            db.execute("UPDATE paper_accounts SET status = 'paused'"
                       " WHERE id = 'acct1'")
        self.assertTrue(rn._check_stop())

    # ---- 引擎路由（尾项 15）----

    def test_engine_routing(self):
        self._make_account()
        clock = FakeClock(datetime(2026, 12, 15, 9, 10, 0),
                          datetime(2026, 12, 15, 15, 5, 0))
        rn = self._runner(clock, code=JQ_STRATEGY, engine="jq")
        rn.setup()
        self.assertEqual(rn.driver, "jq")
        self.assertTrue(hasattr(rn, "runtime"))
        rn2 = self._runner(clock, code=RQ_STRATEGY, engine="rqalpha")
        rn2.setup()
        self.assertEqual(rn2.driver, "rqalpha")

    # ---- 心跳单拍 ----

    def test_beat_once_writes_heartbeat(self):
        self._make_account()
        clock = FakeClock(datetime(2026, 12, 15, 9, 10, 0),
                          datetime(2026, 12, 15, 15, 5, 0))
        rn = self._runner(clock)
        rn.setup()
        rn._beat_once()
        from app.paper.db import paper_transaction
        with paper_transaction() as db:
            row = db.fetchone(
                "SELECT * FROM paper_runners WHERE account_id='acct1'")
        self.assertIsNotNone(row["last_heartbeat"])

    # ---- T7：missed 预载 / at-most-once 去重 / 派发幂等 ----

    def test_preopen_schedule_skipped(self):
        # 9:30 前注册的调度（9:25）missed 调和记录、不迟到补发（决策 1）；
        # 9:31 调度正常触发
        self._make_account()
        clock = FakeClock(datetime(2026, 12, 15, 9, 10, 0),
                          datetime(2026, 12, 15, 15, 5, 0))
        rn = self._runner(clock, code=JQ_EARLY_STRATEGY, engine="jq")
        summary = rn.run()
        self.assertEqual(summary["status"], "exited")
        self.assertEqual(rn.runtime._ns["FIRED"], ["buy"])
        from app.paper.db import paper_transaction
        with paper_transaction() as db:
            trades = db.fetchall(
                "SELECT * FROM paper_trades WHERE account_id='acct1'")
            fired = db.fetchall(
                "SELECT schedule_key FROM paper_fired_schedules"
                " WHERE account_id='acct1' AND trade_date='2026-12-15'")
        keys = {r["schedule_key"] for r in fired}
        self.assertEqual(len(trades), 1)
        self.assertIn("run_daily(early, '9:25')", keys)   # missed 调和记录
        self.assertIn("run_daily(buy, '9:31')", keys)

    def test_jq_cutoff_boundary_930_fires(self):
        # T7 审查附带补钉 1：time='9:30' 注册 → sort_key==570 恰在首撮合
        # 分钟 cutoff——_preload_missed（严格 <）不吞、_dispatch_jq（==）
        # 正常派发成交（对照 test_preopen_schedule_skipped 的 missed 侧）
        self._make_account()
        clock = FakeClock(datetime(2026, 12, 15, 9, 10, 0),
                          datetime(2026, 12, 15, 15, 5, 0))
        rn = self._runner(clock, code=JQ_BOUNDARY_STRATEGY, engine="jq")
        summary = rn.run()
        self.assertEqual(summary["status"], "exited")
        self.assertEqual(rn.runtime._ns["FIRED"], ["buy30"])
        from app.paper.db import paper_transaction
        with paper_transaction() as db:
            trades = db.fetchall(
                "SELECT * FROM paper_trades WHERE account_id='acct1'")
            fired = db.fetchall(
                "SELECT schedule_key FROM paper_fired_schedules"
                " WHERE account_id='acct1' AND trade_date='2026-12-15'")
        self.assertEqual(len(trades), 1)
        # 分钟模式按需抓取定价：FakeMinuteProvider 最后一根收盘 12.40
        self.assertAlmostEqual(trades[0]["price"], 12.40, places=2)
        keys = {r["schedule_key"] for r in fired}
        self.assertIn("run_daily(buy30, '9:30')", keys)
        self.assertEqual(len(fired), 1)   # 边界调度只记一次，无 missed 调和行

    def test_crash_dedup_skips_fired_minute(self):
        # 崩溃前已调和记录 buy@9:31 → 重启后整分钟跳过：sell_later@9:31
        # 调和补记 missed，两者都不再触发（at-most-once，决策 3）
        self._make_account()
        from app.paper.db import paper_transaction
        now = datetime.now().isoformat(timespec="seconds")
        with paper_transaction() as db:
            db.execute(
                "INSERT INTO paper_fired_schedules"
                " (account_id, trade_date, schedule_key, fired_at)"
                " VALUES (?,?,?,?)",
                ("acct1", "2026-12-15", "run_daily(buy, '9:31')", now))
        clock = FakeClock(datetime(2026, 12, 15, 9, 10, 0),
                          datetime(2026, 12, 15, 15, 5, 0))
        rn = self._runner(clock, code=JQ_TWICE_STRATEGY, engine="jq")
        summary = rn.run()
        self.assertEqual(summary["status"], "exited")
        with paper_transaction() as db:
            trades = db.fetchall(
                "SELECT * FROM paper_trades WHERE account_id='acct1'")
            fired = db.fetchall(
                "SELECT schedule_key FROM paper_fired_schedules"
                " WHERE account_id='acct1' AND trade_date='2026-12-15'")
        self.assertEqual(trades, [])
        keys = {r["schedule_key"] for r in fired}
        self.assertEqual(len(keys), 2)   # buy（预置）+ sell_later（调和补记）
        self.assertEqual(rn.runtime._ns["FIRED"], [])

    def test_dispatch_idempotent_within_minute(self):
        # 同分钟重入：DB 去重（_fired）+ T5 runtime 幂等守卫双保险
        self._make_account()
        clock = FakeClock(datetime(2026, 12, 15, 9, 10, 0),
                          datetime(2026, 12, 15, 15, 5, 0))
        rn = self._runner(clock, code=JQ_STRATEGY, engine="jq")
        rn.setup()
        # 计划偏离注记：JQRuntime.init 延迟 initialize 到首个 bar 相位
        # （jq_compat init 注释——生产路径 _run_loop 经 _enter_pre 先跑
        # run_before_trading_start 注册调度）。计划原文假设 setup 后即有
        # 调度注册——以现实为准，直调 _dispatch_jq 前先过盘前相位。
        rn.runtime.run_before_trading_start(datetime(2026, 12, 15, 9, 15, 0))
        first = rn._dispatch_jq(datetime(2026, 12, 15, 9, 31, 0))
        second = rn._dispatch_jq(datetime(2026, 12, 15, 9, 31, 30))
        self.assertEqual(first, ["run_daily(buy, '9:31')"])
        self.assertEqual(second, [])
        self.assertEqual(len(rn.broker.trades), 1)

    # ---- T7：load_runtime_source_for_account batch/workspace 分支 ----

    def test_runtime_source_batch_row_returns_raw(self):
        # batch 登记行 → 聚宽**原始源码**（非物化包装体）——JQRuntime 直接
        # 吃原文；name = batch_wrapper_stem 口径
        from contextlib import contextmanager
        from app.paper import strategy_source

        @contextmanager
        def fake_conn(db_name=None):
            yield object()

        row = {"id": "u1", "ref_type": "batch_strategy", "ref_id": "r1",
               "engine": "jq", "name": "jq 策略"}
        with mock.patch("app.database.get_db_connection", fake_conn), \
             mock.patch("app.batch.registry.init_registry",
                        lambda db: None), \
             mock.patch("app.batch.registry.get_by_id", return_value=row), \
             mock.patch.object(strategy_source, "_batch_active_source",
                               return_value=(Path("/tmp/x.py"),
                                             "RAW_JQ_TEXT")):
            name, text = strategy_source.load_runtime_source_for_account(
                {"strategy_uuid": "u1", "strategy_id": "jq_r1"})
        self.assertEqual(text, "RAW_JQ_TEXT")
        self.assertEqual(name, "jq_r1")

    def test_runtime_source_workspace_row(self):
        # workspace 行 → resolve_source 原文；name = strategy_uuid
        from contextlib import contextmanager
        from app.paper import strategy_source

        @contextmanager
        def fake_conn(db_name=None):
            yield object()

        row = {"id": "u2", "ref_type": "workspace_file", "ref_id": "f2",
               "engine": "jq", "name": "工作台 jq"}
        with mock.patch("app.database.get_db_connection", fake_conn), \
             mock.patch("app.batch.registry.init_registry",
                        lambda db: None), \
             mock.patch("app.batch.registry.get_by_id", return_value=row), \
             mock.patch("app.batch.registry.resolve_source",
                        return_value={"code": "WS_JQ_CODE"}):
            name, text = strategy_source.load_runtime_source_for_account(
                {"strategy_uuid": "u2"})
        self.assertEqual(text, "WS_JQ_CODE")
        self.assertEqual(name, "u2")

    # ---- 附带任务：money 键差 / 旗门 / 熔断计数复位 ----

    def test_money_field_alias_total_turnover(self):
        # 附带任务 2：RunnerFeed bar 补 total_turnover（jq money/成交额别名
        # 归一口径）——缺键时消费面 _feed_num(b.get(f)) 全 NaN
        self._make_account()
        clock = FakeClock(datetime(2026, 12, 15, 9, 10, 0),
                          datetime(2026, 12, 15, 15, 5, 0))
        rn = self._runner(clock, code=JQ_MONEY_STRATEGY, engine="jq")
        summary = rn.run()
        self.assertEqual(summary["status"], "exited")
        result = rn.runtime._ns["RESULT"]
        self.assertEqual(len(result), 1)
        self.assertAlmostEqual(result[0][0], 1e4, places=2)   # 分钟 bar amount
        self.assertAlmostEqual(result[0][1], 1e7, places=2)   # 日线 bar amount

    def test_minute_history_turnover_copy_and_missing_amount(self):
        # T7 审查附带补钉 2（nit）：_minute_history 补 total_turnover 走副本
        # ——不原地改写 provider 共享 dict（load_cached/get_bars 返回的缓存
        # 对象）；缺 amount 键时 row.get 条件补键不再 KeyError（消费面
        # _feed_num(b.get(f)) 取全 NaN 契约，与 money 端到端钉同口径）
        self._make_account()
        clock = FakeClock(datetime(2026, 12, 15, 9, 10, 0),
                          datetime(2026, 12, 15, 15, 5, 0))
        rn = self._runner(clock)
        rn.setup()
        feed = rn.feed
        out = feed._minute_history("600519.XSHG", 2, None)
        self.assertEqual(len(out), 2)
        self.assertTrue(all("total_turnover" in b for b in out))
        self.assertAlmostEqual(out[0]["total_turnover"], 1e4, places=2)
        # provider 缓存原 bar 未被原地改写
        cached = rn.minute_provider._bars["600519.XSHG"]
        self.assertTrue(all("total_turnover" not in b for b in cached))
        # 缺 amount 键：不 KeyError、不补键
        rn.minute_provider._bars["000300.XSHG"] = [
            {"datetime": "2026-12-15 09:30:00", "open": 1.0, "high": 1.0,
             "low": 1.0, "close": 1.0, "volume": 0.0}]
        out2 = feed._minute_history("000300.XSHG", 5, None)
        self.assertEqual(len(out2), 1)
        self.assertNotIn("total_turnover", out2[0])

    def test_jq_dispatch_flag_gate(self):
        # 附带任务 3（计划 :3931 门）：旗未开 → _dispatch_jq 直接 []
        # （不派发不落库——避免 NotImplementedError 连环熔断的吵杂失败姿态）
        from app.paper import runner as runner_mod
        self._make_account()
        clock = FakeClock(datetime(2026, 12, 15, 9, 10, 0),
                          datetime(2026, 12, 15, 15, 5, 0))
        rn = self._runner(clock, code=JQ_STRATEGY, engine="jq")
        rn.setup()
        rn.runtime.run_before_trading_start(datetime(2026, 12, 15, 9, 15, 0))
        with mock.patch.object(runner_mod, "FEATURE_JQ_DISPATCH", False):
            self.assertEqual(
                rn._dispatch_jq(datetime(2026, 12, 15, 9, 31, 0)), [])
        self.assertEqual(rn.runtime._ns["FIRED"], [])   # 旗关不派发不记 fired
        # 对照：旗开（模块现值 True）→ 正常派发
        self.assertTrue(runner_mod.FEATURE_JQ_DISPATCH)
        self.assertEqual(
            rn._dispatch_jq(datetime(2026, 12, 15, 9, 31, 0)),
            ["run_daily(buy, '9:31')"])

    def test_consecutive_errors_reset_on_success(self):
        # 附带任务 5（T6-Minor-3）：炸一拍→好一拍→再炸——成功复位
        # consecutive_errors=0（钉 _process_minute 复位行）；无复位则
        # 第 3 拍错误触阈值（error_limit=2）RunnerPause 暂停账户
        self._make_account()
        clock = FakeClock(datetime(2026, 12, 15, 9, 10, 0),
                          datetime(2026, 12, 15, 15, 5, 0))
        rn = self._runner(clock, code=RQ_FLAKY_STRATEGY, error_limit=2)
        summary = rn.run()
        self.assertEqual(summary["status"], "exited")
        from app.paper.db import paper_transaction
        with paper_transaction() as db:
            acct = db.fetchone(
                "SELECT * FROM paper_accounts WHERE id='acct1'")
        self.assertEqual(acct["status"], "running")   # 未触发自动暂停

    # ---- T8：tick 模式 ----

    def _tick_runner(self, clock, code=RQ_TICK_BUY_STRATEGY,
                     engine="rqalpha", prices=None, stale=False,
                     publish_today=True):
        provider = FakeSnapshotProvider(
            prices or {"600519.XSHG": 12.34, "000300.XSHG": 4000.0},
            stale=stale)
        rn = self._runner(clock, code=code, engine=engine,
                          snapshot_provider=provider,
                          daily_provider=FakeDailyProvider(
                              self.trade_date, publish_today=publish_today))
        return rn, provider

    def test_tick_mode_full_day(self):
        self._make_account(execution_mode="tick", snapshot_interval_sec=5)
        clock = FakeClock(datetime(2026, 12, 15, 9, 10, 0),
                          datetime(2026, 12, 15, 15, 5, 0))
        rn, provider = self._tick_runner(clock)
        summary = rn.run()
        self.assertEqual(summary["status"], "exited")
        # 5s 轮询：持仓建立后每 tick 一次快照刷新（撮合窗口 ~2880 tick）
        self.assertGreater(provider.calls, 1000)
        from app.paper.db import paper_transaction
        with paper_transaction() as db:
            trades = db.fetchall(
                "SELECT * FROM paper_trades WHERE account_id='acct1'")
            equity = db.fetchall(
                "SELECT * FROM paper_intraday_equity WHERE account_id='acct1'")
            run_row = db.fetchone(
                "SELECT * FROM paper_runners WHERE account_id='acct1'")
        self.assertEqual(len(trades), 1)
        self.assertAlmostEqual(trades[0]["price"], 12.34, places=2)
        # 净值点每分钟一条（9:30-11:29 + 13:00-14:59 = 240），
        # 结算覆写 14:59 同 PK 行
        self.assertEqual(len(equity), 240)
        self.assertEqual(run_row["status"], "exited")

    def test_tick_handle_bar_throttled_per_interval(self):
        # 决策 4：handle_bar 每 PAPER_TICK_HANDLE_BAR_INTERVAL_SEC(60s) 一次。
        # 单元级直调 _process_tick（不依赖全天驱动的 FakeClock 对齐——
        # 全天路径下 60s 节流与每分钟一次驱动不可区分，此测钉死节流语义）
        self._make_account(execution_mode="tick", snapshot_interval_sec=5)
        clock = FakeClock(datetime(2026, 12, 15, 9, 10, 0),
                          datetime(2026, 12, 15, 15, 5, 0))
        rn, _ = self._tick_runner(clock, code=RQ_TICK_COUNT_STRATEGY)
        rn.setup()
        rn._process_tick(datetime(2026, 12, 15, 9, 30, 0),
                         datetime(2026, 12, 15, 9, 30, 0))
        rn._process_tick(datetime(2026, 12, 15, 9, 30, 5),
                         datetime(2026, 12, 15, 9, 30, 0))
        self.assertEqual(len(rn._rq_module.CALLS), 1)   # 5s < 60s → 节流
        rn._process_tick(datetime(2026, 12, 15, 9, 31, 0),
                         datetime(2026, 12, 15, 9, 31, 0))
        self.assertEqual(len(rn._rq_module.CALLS), 2)   # 恰 60s → 触发
        self.assertEqual(rn._rq_module.CALLS[0], "2026-12-15 09:30:00")

    def test_tick_stale_snapshots_reject_matching(self):
        # stale（全链路失败）→ 拒撮合（宁缺毋错）；零成交但 runner 正常收尾。
        # 计划偏离注记：计划原文 _tick_runner(clock, stale=True)——仓库现实是
        # T4 execution_price 对 resolver None 落回日线 provider（已审钉
        # test_resolver_none_falls_back_to_provider），而 FakeDailyProvider
        # 默认发布当日 bar → stale 单会经落回以日线收盘成交，与本测「零成交」
        # 冲突。盘中现实是当日日线 15:30 后才发布（决策 2），落回盘中恒 None
        # → 拒单——以 publish_today=False 建模该现实，断言保持计划原文。
        self._make_account(execution_mode="tick", snapshot_interval_sec=5)
        clock = FakeClock(datetime(2026, 12, 15, 9, 10, 0),
                          datetime(2026, 12, 15, 15, 5, 0))
        rn, provider = self._tick_runner(clock, stale=True,
                                         publish_today=False)
        summary = rn.run()
        self.assertEqual(summary["status"], "exited")
        self.assertGreater(provider.calls, 0)
        from app.paper.db import paper_transaction
        with paper_transaction() as db:
            trades = db.fetchall(
                "SELECT * FROM paper_trades WHERE account_id='acct1'")
            acct = db.fetchone(
                "SELECT * FROM paper_accounts WHERE id='acct1'")
        self.assertEqual(trades, [])
        self.assertAlmostEqual(acct["cash"], 100000.0, places=2)

    def test_tick_jq_dispatches_at_registered_minute(self):
        # jq tick：注册时刻（9:31）到点派发一次；虚拟时间 = 注册时分
        self._make_account(execution_mode="tick", snapshot_interval_sec=5)
        clock = FakeClock(datetime(2026, 12, 15, 9, 10, 0),
                          datetime(2026, 12, 15, 15, 5, 0))
        rn, _ = self._tick_runner(clock, code=JQ_STRATEGY, engine="jq")
        summary = rn.run()
        self.assertEqual(summary["status"], "exited")
        self.assertEqual(rn.runtime._ns["FIRED"], ["2026-12-15 09:31:00"])
        from app.paper.db import paper_transaction
        with paper_transaction() as db:
            trades = db.fetchall(
                "SELECT * FROM paper_trades WHERE account_id='acct1'")
            fired = db.fetchall(
                "SELECT schedule_key FROM paper_fired_schedules"
                " WHERE account_id='acct1' AND trade_date='2026-12-15'")
        self.assertEqual(len(trades), 1)
        self.assertAlmostEqual(trades[0]["price"], 12.34, places=2)
        self.assertEqual(len(fired), 1)

    # ---- T9：崩溃恢复 ----

    def test_replay_needed_flag(self):
        self._make_account()
        clock = FakeClock(datetime(2026, 12, 15, 9, 10, 0),
                          datetime(2026, 12, 15, 15, 5, 0))
        rn = self._runner(clock)
        rn.setup()
        self.assertFalse(rn._replay_needed())     # 无当日净值行 → 不重放
        from app.paper.db import paper_transaction
        with paper_transaction() as db:
            db.replace_into(
                "paper_intraday_equity",
                ["account_id", "trade_date", "minute_dt", "total_value",
                 "cash", "market_value"],
                ("acct1", "2026-12-15", "2026-12-15 09:31:00",
                 100000.0, 100000.0, 0.0))
        self.assertTrue(rn._replay_needed())

    def test_minute_replay_dry_run(self):
        # 崩溃恢复：当日净值行存在 → 9:15→now-1m 干跑重放。
        # 预置 fired（9:31 buy 崩溃前已 live 派发）→ 重放整分钟跳过不重发；
        # 9:45 probe 未-fire → 重放干跑派发（策略内存态重建、不写库、零成交）
        self._make_account()
        from app.paper.db import paper_transaction
        now_iso = datetime.now().isoformat(timespec="seconds")
        with paper_transaction() as db:
            db.execute(
                "INSERT INTO paper_fired_schedules"
                " (account_id, trade_date, schedule_key, fired_at)"
                " VALUES (?,?,?,?)",
                ("acct1", "2026-12-15", "run_daily(buy, '9:31')", now_iso))
            db.replace_into(
                "paper_intraday_equity",
                ["account_id", "trade_date", "minute_dt", "total_value",
                 "cash", "market_value"],
                ("acct1", "2026-12-15", "2026-12-15 09:31:00",
                 100000.0, 100000.0, 0.0))
        clock = FakeClock(datetime(2026, 12, 15, 9, 50, 0),
                          datetime(2026, 12, 15, 15, 5, 0))
        rn = self._runner(clock, code=JQ_REPLAY_STRATEGY, engine="jq")
        summary = rn.run()
        self.assertEqual(summary["status"], "exited")
        # 重放重建策略内存态：9:45 probe 干跑派发；9:31 buy 未重发
        self.assertEqual(rn.runtime._ns["FIRED"], ["probe"])
        with paper_transaction() as db:
            trades = db.fetchall(
                "SELECT * FROM paper_trades WHERE account_id='acct1'")
            positions = db.fetchall(
                "SELECT * FROM paper_positions WHERE account_id='acct1'")
            fired = db.fetchall(
                "SELECT schedule_key FROM paper_fired_schedules"
                " WHERE account_id='acct1' AND trade_date='2026-12-15'")
        self.assertEqual(trades, [])              # 干跑零成交零写库
        self.assertEqual(positions, [])
        self.assertEqual(len(fired), 1)           # 重放不写 fired（库内只留 live 记录）
        # T9 审查结转 Ta：重放不得多写 equity——当日最早分钟 = live 切换点
        # （预置 09:31），重放窗（切换点 → 重启点 09:50）间隙零行、行数恒等
        with paper_transaction() as db:
            equity = db.fetchall(
                "SELECT minute_dt FROM paper_intraday_equity"
                " WHERE account_id='acct1' AND trade_date='2026-12-15'")
        mins = sorted(r["minute_dt"] for r in equity)
        self.assertEqual(mins[0], "2026-12-15 09:31:00")   # 最早分钟=live 切换点
        gap = [m for m in mins
               if "2026-12-15 09:31:00" < m < "2026-12-15 09:50:00"]
        self.assertEqual(gap, [])                          # 重放窗零 equity 行
        self.assertEqual(
            len(mins),
            1 + sum(1 for m in mins if m >= "2026-12-15 09:50:00"))

    def test_minute_replay_offline_network_down(self):
        # T9 审查结转 Tc：断网（get_bars 恒抛）下重放照常完成——数据源仅
        # paper_minute_cache（load_cached），钉死重放零网络保证（T9/决策 5）；
        # 仅覆盖重放段（live 段触 get_bars 失败属本钉范围外）
        self._make_account()
        from app.paper.db import paper_transaction
        now_iso = datetime.now().isoformat(timespec="seconds")
        with paper_transaction() as db:
            db.execute(
                "INSERT INTO paper_fired_schedules"
                " (account_id, trade_date, schedule_key, fired_at)"
                " VALUES (?,?,?,?)",
                ("acct1", "2026-12-15", "run_daily(buy, '9:31')", now_iso))
            db.replace_into(
                "paper_intraday_equity",
                ["account_id", "trade_date", "minute_dt", "total_value",
                 "cash", "market_value"],
                ("acct1", "2026-12-15", "2026-12-15 09:31:00",
                 100000.0, 100000.0, 0.0))
            # T10 审查 Minor-3：播种持仓——跟踪集非空 → 重放
            # _refresh_minute_bars 每分钟真实走 load_cached（零网络取数面
            # 咬合；平账户时两个取数面不可达、断言空转）
            db.replace_into(
                "paper_positions",
                ["account_id", "order_book_id", "quantity", "available",
                 "avg_price", "updated_at"],
                ("acct1", "600519.XSHG", 100, 100, 10.0, now_iso))
        clock = FakeClock(datetime(2026, 12, 15, 9, 50, 0),
                          datetime(2026, 12, 15, 15, 5, 0))
        provider = OfflineMinuteProvider(["600519.XSHG", "000300.XSHG"],
                                         self.trade_date)
        rn = self._runner(clock, code=JQ_REPLAY_STRATEGY, engine="jq",
                          minute_provider=provider)
        rn.setup()
        provider.get_bars_calls = 0    # 只计重放段（setup 基线不属本钉）
        provider.load_cached_calls = 0
        rn._replay()                   # 断网下重放照常完成、不抛
        self.assertEqual(rn.runtime._ns["FIRED"], ["probe"])   # 内存态重建
        # 正钉：重放取数 = 缓存且真实发生（数据面咬合，非空转）
        self.assertGreater(provider.load_cached_calls, 0)
        # 负钉：零网络——重放全程未触 get_bars
        self.assertEqual(provider.get_bars_calls, 0)

    def test_tick_no_replay_warns(self):
        # 决策 5：tick 模式不重放——仅状态恢复 + 重新 init + WARNING
        self._make_account(execution_mode="tick", snapshot_interval_sec=5)
        from app.paper.db import paper_transaction
        with paper_transaction() as db:
            db.replace_into(
                "paper_intraday_equity",
                ["account_id", "trade_date", "minute_dt", "total_value",
                 "cash", "market_value"],
                ("acct1", "2026-12-15", "2026-12-15 09:30:00",
                 100000.0, 100000.0, 0.0))
        clock = FakeClock(datetime(2026, 12, 15, 9, 50, 0),
                          datetime(2026, 12, 15, 15, 5, 0))
        from app.paper import runner as runner_mod
        with mock.patch.object(runner_mod.logger, "warning") as warn:
            rn, _ = self._tick_runner(clock)
            summary = rn.run()
        self.assertEqual(summary["status"], "exited")
        joined = " ".join(str(c) for c in warn.call_args_list)
        self.assertIn("tick", joined)
        self.assertIn("重放", joined)

    # ---- T7/T8 审查结转附带补钉 ----

    def test_dispatch_marks_fired_before_dispatch(self):
        # T7-Minor-1：「先落库后派发」顺序钉——dispatch_schedules_at 派发
        # 后抛错（崩溃窗口），fired 行已落库（at-most-once 决策 3：丢一次
        # 好过双发）；同分钟重入返回 [] 且 runtime 不再被调（不双发）
        self._make_account()
        clock = FakeClock(datetime(2026, 12, 15, 9, 10, 0),
                          datetime(2026, 12, 15, 15, 5, 0))
        rn = self._runner(clock, code=JQ_STRATEGY, engine="jq")
        rn.setup()
        rn.runtime.run_before_trading_start(datetime(2026, 12, 15, 9, 15, 0))
        minute = datetime(2026, 12, 15, 9, 31, 0)
        with mock.patch.object(
                rn.runtime, "dispatch_schedules_at",
                side_effect=RuntimeError("crash after dispatch")) as disp:
            with self.assertRaises(RuntimeError):
                rn._dispatch_jq(minute)
        self.assertEqual(disp.call_count, 1)
        from app.paper.db import paper_transaction
        with paper_transaction() as db:
            fired = db.fetchall(
                "SELECT schedule_key FROM paper_fired_schedules"
                " WHERE account_id='acct1' AND trade_date='2026-12-15'")
        self.assertEqual(len(fired), 1)     # 派发前已落库
        self.assertEqual(fired[0]["schedule_key"], "run_daily(buy, '9:31')")
        # 重入：已-fire 分钟调和跳过 → []（runtime 不再被调，不双发）
        self.assertEqual(rn._dispatch_jq(minute), [])
        self.assertEqual(disp.call_count, 1)

    def test_tick_persist_gate_once_per_minute(self):
        # T8-Minor-1：落库每分钟门——同分钟连调两次 _process_tick 恰落库
        # 一次；跨分钟恢复落库（门按分钟重置）
        self._make_account(execution_mode="tick", snapshot_interval_sec=5)
        clock = FakeClock(datetime(2026, 12, 15, 9, 10, 0),
                          datetime(2026, 12, 15, 15, 5, 0))
        rn, _ = self._tick_runner(clock, code=RQ_TICK_COUNT_STRATEGY)
        rn.setup()
        calls = []
        orig = rn._persist_minute

        def counting(minute_str, **kw):
            calls.append(minute_str)
            return orig(minute_str, **kw)

        rn._persist_minute = counting
        rn._process_tick(datetime(2026, 12, 15, 9, 30, 0),
                         datetime(2026, 12, 15, 9, 30, 0))
        rn._process_tick(datetime(2026, 12, 15, 9, 30, 5),
                         datetime(2026, 12, 15, 9, 30, 0))
        self.assertEqual(calls, ["2026-12-15 09:30:00"])   # 同分钟 → 恰一次
        rn._process_tick(datetime(2026, 12, 15, 9, 31, 0),
                         datetime(2026, 12, 15, 9, 31, 0))
        self.assertEqual(len(calls), 2)                    # 跨分钟 → 再落库
        self.assertEqual(calls[1], "2026-12-15 09:31:00")

    def test_tick_flat_account_snapshot_cache_retained(self):
        # T8-Minor-2：平账户（跟踪集空）→ _refresh_snapshots 早退保留既有
        # 按需快照——不逐 tick 清空、不打 provider（provider.calls 零增）
        self._make_account(execution_mode="tick", snapshot_interval_sec=5)
        clock = FakeClock(datetime(2026, 12, 15, 9, 10, 0),
                          datetime(2026, 12, 15, 15, 5, 0))
        rn, provider = self._tick_runner(clock, code=RQ_TICK_COUNT_STRATEGY)
        rn.setup()
        rn._latest_snapshots["600519.XSHG"] = {
            "last_price": 12.34, "stale": False, "age_sec": 0.0}
        self.assertEqual(rn.session.tracked_symbols(), [])   # 平：跟踪集空
        calls_before = provider.calls
        rn._refresh_snapshots()
        self.assertEqual(provider.calls, calls_before)       # 未打 provider
        self.assertEqual(
            rn._latest_snapshots["600519.XSHG"]["last_price"], 12.34)

    def test_dispatch_skip_warning_deduped_per_minute(self):
        # T8-Minor-4（可选）：同分钟重复 dispatch-skip 的 WARNING 按分钟
        # 去重——tick 5s 轮询同分钟多次调和只记一条（分钟模式每分一调用
        # 行为不变）
        from app.paper import runner as runner_mod
        self._make_account(execution_mode="tick", snapshot_interval_sec=5)
        clock = FakeClock(datetime(2026, 12, 15, 9, 10, 0),
                          datetime(2026, 12, 15, 15, 5, 0))
        rn, _ = self._tick_runner(clock, code=JQ_STRATEGY, engine="jq")
        rn.setup()
        rn.runtime.run_before_trading_start(datetime(2026, 12, 15, 9, 15, 0))
        with mock.patch.object(runner_mod.logger, "warning") as warn:
            first = rn._dispatch_jq(datetime(2026, 12, 15, 9, 31, 0))
            self.assertEqual(first, ["run_daily(buy, '9:31')"])  # 正常派发
            rn._dispatch_jq(datetime(2026, 12, 15, 9, 31, 0))   # skip #1
            rn._dispatch_jq(datetime(2026, 12, 15, 9, 31, 55))  # 同分钟去重
            rn._dispatch_jq(datetime(2026, 12, 15, 9, 32, 0))   # 无到期→无告警
        skips = [c for c in warn.call_args_list
                 if "dispatch skipped" in str(c)]
        self.assertEqual(len(skips), 1)


if __name__ == "__main__":
    unittest.main()
