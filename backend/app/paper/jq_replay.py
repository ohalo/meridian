# -*- coding: utf-8 -*-
"""聚宽风格策略（jq_compat 包装）的模拟实盘执行后端。

背景：批量语料里的聚宽策略依赖真实 rqalpha 运行环境（attribute_history /
get_fundamentals / run_daily 调度等），paper 引擎的进程内 shim 无法满足。
因此采用「重放式」模拟：每次运行把账户 start_date 起、到目标日（缺省取数据
bundle 内最近交易日）的完整策略执行交给 rqalpha 子进程跑一遍，再把结果写回
paper 库：

- paper_positions  最后一日持仓快照（全量覆盖）
- paper_trades     区间内全部成交（全量覆盖，重放幂等）
- paper_equity     逐日净值曲线（全量覆盖）
- paper_accounts   cash / last_trade_date
- paper_runs       本次重放记录（mode=replay）

重放以账户 initial_capital 为起始资金，同一区间重放结果一致（幂等）。
"""
from __future__ import annotations

import logging
import os
import pickle
import shutil
import subprocess
import sys
import time
import uuid
from datetime import date, datetime
from pathlib import Path

from app.child_env import scrub_child_env

logger = logging.getLogger(__name__)

JQ_MARKER = "load_jq_strategy"
JQ_SOURCES_SUBDIR = "jq_sources"
JQ_JOBS_SUBDIR = "paper_jobs"
DEFAULT_BENCHMARK = "000300.XSHG"
_REPLAY_TIMEOUT = 1800


def is_jq_strategy_code(code: str | None) -> bool:
    return JQ_MARKER in (code or "")


def read_source_text_compat(path: Path) -> str:
    """按 utf-8/gb18030 尝试读取聚宽源文件（语料多为 GBK）。"""
    raw = Path(path).read_bytes()
    for enc in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def import_jq_source(source_path: str | Path, strategy_id: str,
                     display_name: str = "") -> Path:
    """把聚宽策略原文导入策略库：jq_sources/<id>.txt + 包装 <id>.py。

    包装文件即批量回测同款（load_jq_strategy 绝对路径引用原文），
    paper 引擎识别 JQ_MARKER 后走本模块重放，而非进程内 shim。
    """
    from flask import current_app
    from app.backtest.services.runner import _write_text_atomic, save_strategy
    from app.batch.wrapper_gen import generate_wrapper

    base = Path(current_app.config["BACKTEST_BASE_DIR"]).expanduser()
    sources_dir = base / "strategies" / JQ_SOURCES_SUBDIR
    sources_dir.mkdir(parents=True, exist_ok=True)
    text = read_source_text_compat(Path(source_path))
    # 原子写：并发 load/重放读者不会看到半截 txt
    _write_text_atomic(sources_dir / f"{strategy_id}.txt", text)
    wrapper = generate_wrapper(sources_dir, f"{strategy_id}.txt",
                               source_name=display_name or strategy_id)
    return save_strategy(strategy_id, wrapper)


def _bundle_root() -> Path:
    return Path(os.environ.get("RQALPHA_BUNDLE_PATH")
                or (Path.home() / ".rqalpha" / "bundle"))


def _fmt_day(day_int: int) -> str:
    s = f"{int(day_int):08d}"
    return f"{s[:4]}-{s[4:6]}-{s[6:8]}"


def latest_bundle_trade_date(benchmark: str | None = None,
                             today: date | None = None) -> str | None:
    """bundle 内 <= 今天的最近「有行情数据」交易日（YYYY-MM-DD）。

    trading_dates.npy 是预生成日历（会覆盖到未来），不能单独当数据边界；
    因此优先取基准指数最后一根日线日期，日历只作兜底。
    """
    import numpy as np
    root = _bundle_root()
    limit = int((today or date.today()).strftime("%Y%m%d"))

    if benchmark:
        path = root / "indexes.h5"
        if path.exists():
            try:
                import h5py
                with h5py.File(path, "r") as f:
                    ds = f.get(str(benchmark))
                    if ds is not None and len(ds):
                        dt = np.asarray(ds["datetime"], dtype="int64") // 1_000_000
                        dt = dt[dt <= limit]
                        if len(dt):
                            return _fmt_day(int(dt[-1]))
            except Exception:  # noqa: BLE001
                logger.debug("bundle 指数日期读取失败: %s", benchmark, exc_info=True)

    path = root / "trading_dates.npy"
    if not path.exists():
        return None
    arr = np.load(path).astype("int64")
    if arr.max() > 10_000_000_000:  # 兼容 YYYYMMDD000000 形式
        arr = arr // 1_000_000
    arr = arr[arr <= limit]
    if not len(arr):
        return None
    return _fmt_day(int(arr[-1]))


def _account_cost_mapping(account: dict) -> dict:
    """账户费用设置 → rqalpha sys_transaction_cost 映射（同批量口径）。"""
    mapping: dict[str, float] = {}
    rate = float(account.get("commission_rate") or 0.0)
    if rate > 0:
        mapping["stock_commission_multiplier"] = round(rate / 0.0008, 6)
    tax = float(account.get("stamp_tax_rate") or 0.0)
    if tax > 0:
        mapping["tax_multiplier"] = round(tax / 0.0005, 6)
    mapping["stock_min_commission"] = float(
        account.get("min_commission") or 5.0)
    return mapping


def _bundle_bars(code: str, start: str, end: str) -> list[dict]:
    """bundle h5 取 [start, end] 日线（bundle close 为原始价，与重放价格同口径）。

    写入 paper_bar_cache 后，前端持仓最新价、基准净值曲线才有数据。
    """
    import numpy as np
    start_i = int(str(start).replace("-", ""))
    end_i = int(str(end).replace("-", ""))
    for name in ("stocks.h5", "funds.h5", "indexes.h5"):
        path = _bundle_root() / name
        if not path.exists():
            continue
        try:
            import h5py
            with h5py.File(path, "r") as f:
                ds = f.get(str(code))
                if ds is None or not len(ds) or ds.dtype.names is None:
                    continue
                arr = ds[:]
        except Exception:  # noqa: BLE001
            continue

        def _col(field):
            if field not in arr.dtype.names:
                return None
            vals = np.asarray(arr[field], dtype="float64")
            return [None if not np.isfinite(v) else float(v) for v in vals]

        days = np.asarray(arr["datetime"], dtype="int64") // 1_000_000
        cols = {k: _col(k) for k in
                ("open", "high", "low", "close", "volume", "total_turnover")}
        bars = []
        for i in np.nonzero((days >= start_i) & (days <= end_i))[0]:
            d = f"{int(days[i]):08d}"
            bars.append({
                "date": f"{d[:4]}-{d[4:6]}-{d[6:]}",
                "open": cols["open"][i] if cols["open"] else None,
                "high": cols["high"][i] if cols["high"] else None,
                "low": cols["low"][i] if cols["low"] else None,
                "close": cols["close"][i] if cols["close"] else None,
                "volume": cols["volume"][i] if cols["volume"] else None,
                "amount": (cols["total_turnover"][i]
                           if cols["total_turnover"] else None),
            })
        return bars
    return []


def _finish_run(db_config, run_id, account_id, run_date, mode, status,
                trades_count, message, started_at) -> dict:
    from app.paper.db import paper_transaction
    finished_at = datetime.now().isoformat(timespec="seconds")
    with paper_transaction(db_config_dict=db_config) as db:
        db.replace_into(
            "paper_runs",
            ["id", "account_id", "run_date", "mode", "status",
             "trades_count", "message", "started_at", "finished_at"],
            (run_id, account_id, run_date, mode, status,
             trades_count, (message or "")[:4000], started_at, finished_at),
        )
    return {"account_id": account_id, "run_id": run_id, "run_date": run_date,
            "status": status, "trades": trades_count,
            "message": (message or "")[:600]}


def _persist_result(db_config, account, run_date, result_pkl: Path) -> int:
    """result.pkl → paper 库（持仓/成交/净值/账户），返回成交数。"""
    import pandas as pd
    from app.paper.db import paper_transaction

    payload = pickle.loads(result_pkl.read_bytes())
    portfolio = payload.get("portfolio")
    if portfolio is None or len(portfolio) == 0:
        raise RuntimeError("result.pkl 缺少 portfolio 日频序列")
    stock_positions = payload.get("stock_positions")
    trades = payload.get("trades")
    initial = float(account["initial_capital"])

    acct_id = account["id"]
    now = datetime.now().isoformat(timespec="seconds")
    trade_rows: list[tuple] = []
    if trades is not None and len(trades):
        for _, t in trades.iterrows():
            dt = str(t.get("trading_datetime") or t.get("datetime"))[:10]
            qty = float(t.get("last_quantity") or 0.0)
            price = float(t.get("last_price") or 0.0)
            fee = float(t.get("commission") or 0.0) + float(t.get("tax") or 0.0)
            trade_rows.append((
                uuid.uuid4().hex, acct_id, dt, str(t["order_book_id"]),
                str(t.get("side") or "").lower(), int(abs(qty)), price,
                abs(qty) * price, fee, now))

    benchmark = str(account.get("benchmark") or DEFAULT_BENCHMARK)
    win_start = str(portfolio.index[0])[:10]
    win_end = str(portfolio.index[-1])[:10]
    bench_bars = _bundle_bars(benchmark, win_start, win_end)
    bench_close = {b["date"]: b["close"] for b in bench_bars}

    equity_rows: list[tuple] = []
    for ts, row in portfolio.iterrows():
        d = str(ts)[:10]
        total = float(row.get("total_value") or 0.0)
        equity_rows.append((
            acct_id, d, float(row.get("cash") or 0.0),
            float(row.get("market_value") or 0.0), total,
            (total - initial) / initial * 100.0 if initial else 0.0,
            bench_close.get(d)))

    final_cash = float(portfolio.iloc[-1].get("cash") or 0.0)
    pos_rows: list[tuple] = []
    if stock_positions is not None and len(stock_positions):
        last_day = stock_positions.index[-1]
        day_frame = stock_positions.loc[[last_day]]
        for _, p in day_frame.iterrows():
            qty = int(p.get("quantity") or 0)
            if qty <= 0:
                continue
            pos_rows.append((acct_id, str(p["order_book_id"]), qty, qty,
                             float(p.get("avg_price") or 0.0), now))
    final_day = str(portfolio.index[-1])[:10]

    with paper_transaction(db_config_dict=db_config) as db:
        db.execute("DELETE FROM paper_trades WHERE account_id = ?", (acct_id,))
        for row in trade_rows:
            db.replace_into(
                "paper_trades",
                ["id", "account_id", "trade_date", "order_book_id", "side",
                 "quantity", "price", "amount", "fee", "created_at"], row)
        db.execute("DELETE FROM paper_positions WHERE account_id = ?",
                   (acct_id,))
        for row in pos_rows:
            db.replace_into(
                "paper_positions",
                ["account_id", "order_book_id", "quantity", "available",
                 "avg_price", "updated_at"], row)
        db.execute("DELETE FROM paper_equity WHERE account_id = ?", (acct_id,))
        for row in equity_rows:
            db.replace_into(
                "paper_equity",
                ["account_id", "trade_date", "cash", "market_value",
                 "total_value", "return_pct", "benchmark_close"], row)
        # 行情缓存：基准 + 当前持仓的日线（前端持仓最新价、基准曲线读此表）
        cached = {benchmark: bench_bars}
        for code in sorted({r[1] for r in pos_rows}):
            cached[code] = _bundle_bars(code, win_start, win_end)
        for code, bars in cached.items():
            for b in bars:
                db.replace_into(
                    "paper_bar_cache",
                    ["order_book_id", "trade_date", "open", "high", "low",
                     "close", "volume", "amount", "fetched_at"],
                    (code, b["date"], b["open"], b["high"], b["low"],
                     b["close"], b["volume"], b["amount"], now))
        db.execute(
            "UPDATE paper_accounts SET cash = ?, last_trade_date = ?,"
            " updated_at = ? WHERE id = ?",
            (final_cash, final_day, now, acct_id))
    return len(trade_rows)


_KEEP_JOB_DIRS = 6


def _prune_job_dirs(acct_dir: Path, keep: int = _KEEP_JOB_DIRS) -> None:
    """重放目录按次保留最近 keep 个（每个含 config/run.log/result.pkl）。"""
    try:
        subs = sorted((d for d in acct_dir.iterdir() if d.is_dir()),
                      key=lambda d: d.stat().st_mtime, reverse=True)
    except OSError:
        return
    for old in subs[keep:]:
        shutil.rmtree(old, ignore_errors=True)


def replay_account(db_config, account: dict, target_date: str | None = None,
                   mode: str = "replay") -> dict:
    """rqalpha 子进程重放账户策略并回写 paper 库。"""
    from flask import current_app
    from app.batch.wrapper_gen import generate_config

    account_id = account["id"]
    run_id = uuid.uuid4().hex
    started_at = datetime.now().isoformat(timespec="seconds")

    base_dir = Path(current_app.config["BACKTEST_BASE_DIR"]).expanduser()
    bundle_path = str(_bundle_root())
    benchmark = account.get("benchmark") or DEFAULT_BENCHMARK
    strategy_file = base_dir / "strategies" / f"{account['strategy_id']}.py"
    if not strategy_file.exists():
        return _finish_run(db_config, run_id, account_id,
                           target_date or "", mode, "failed", 0,
                           f"策略文件不存在: {strategy_file}", started_at)

    target = target_date or latest_bundle_trade_date(benchmark)
    if not target:
        return _finish_run(db_config, run_id, account_id, "", mode, "failed",
                           0, "bundle 无任何交易日（数据未下载？）", started_at)
    if target <= account["start_date"]:
        return _finish_run(
            db_config, run_id, account_id, target, mode, "success", 0,
            f"区间无新交易日（start={account['start_date']} >= 最新数据日 {target}；"
            "bundle 月度更新后重放即可推进）", started_at)

    # 每次运行独立目录：多 worker 进程可能同时补跑同一账户（account 锁只在
    # 进程内生效），共用目录会互相删掉对方的 config.yml 导致 rqalpha 退出码 1
    job_dir = base_dir / JQ_JOBS_SUBDIR / account_id / run_id
    job_dir.mkdir(parents=True, exist_ok=True)
    _prune_job_dirs(base_dir / JQ_JOBS_SUBDIR / account_id)

    try:
        config_text = generate_config(
            start_date=account["start_date"], end_date=target,
            cash=float(account["initial_capital"]),
            benchmark=benchmark, bundle_path=bundle_path,
            output_file=str(job_dir / "result.pkl"),
            commission_mapping=_account_cost_mapping(account))
    except ValueError as exc:
        # generate_config 兜底断言（benchmark 越界 = YAML 注入面）或
        # cash 转换失败 → paper_runs 落 failed 记录，不让异常穿透调用
        # 线程（契约：每次 run 必留痕；exc 为 crafted 文案不回显原值）
        return _finish_run(db_config, run_id, account_id, target, mode,
                           "failed", 0, f"生成 config 失败: {exc}",
                           started_at)
    (job_dir / "config.yml").write_text(config_text, encoding="utf-8")

    # 重放执行的是账户策略源码（用户可控）：env 脱敏后再传
    env = scrub_child_env(os.environ)
    env["BACKTEST_APP_ROOT"] = str(Path(current_app.root_path).parent)
    # 聚宽 run_params.type='sim_trade'（策略据此区分回测/模拟盘分支）
    env["BQ_JQ_MODE"] = "sim_trade"
    env.setdefault("JQ_LOCAL_DATA_DB",
                   str(base_dir / "jq_data.sqlite3"))
    env.setdefault("RQALPHA_BUNDLE_PATH", bundle_path)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    env.setdefault("PYTHONWARNINGS", "ignore::FutureWarning")

    command = [sys.executable, "-m", "rqalpha", "run", "-f",
               str(strategy_file), "--config", str(job_dir / "config.yml")]
    t0 = time.monotonic()
    log_path = job_dir / "run.log"
    try:
        with log_path.open("w", encoding="utf-8") as log_file:
            proc = subprocess.run(command, cwd=str(job_dir), env=env,
                                  stdout=log_file, stderr=subprocess.STDOUT,
                                  timeout=_REPLAY_TIMEOUT)
        returncode = proc.returncode
    except subprocess.TimeoutExpired:
        return _finish_run(db_config, run_id, account_id, target, mode,
                           "failed", 0, f"重放超时（>{_REPLAY_TIMEOUT}s）",
                           started_at)

    elapsed = round(time.monotonic() - t0, 1)
    result_pkl = job_dir / "result.pkl"
    if returncode != 0 or not result_pkl.exists():
        tail = ""
        try:
            tail = log_path.read_text(encoding="utf-8",
                                      errors="replace")[-1200:]
        except OSError:
            pass
        return _finish_run(
            db_config, run_id, account_id, target, mode, "failed", 0,
            f"rqalpha 退出码 {returncode}（{elapsed}s）\n{tail}", started_at)

    try:
        n_trades = _persist_result(db_config, account, target, result_pkl)
    except Exception as exc:  # noqa: BLE001
        logger.exception("jq replay persist failed: account=%s", account_id)
        return _finish_run(db_config, run_id, account_id, target, mode,
                           "failed", 0, f"结果回写失败: {exc}", started_at)

    return _finish_run(
        db_config, run_id, account_id, target, mode, "success", n_trades,
        f"重放 {account['start_date']} → {target}（{elapsed}s，jq 子进程）",
        started_at)
