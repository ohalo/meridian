# -*- coding: utf-8 -*-
"""批量回测执行编排：逐策略生成 rqalpha job → 子进程执行 → 指标入库。

设计要点：
- job 产物与现有回测任务体系同布局（runs/<date>/<job_id>/ + runs_index +
  status.json + job_meta.json），现有 /api/backtest/jobs/<id>/result 与
  BacktestResult 详情页直接可用
- 顺序执行（rqalpha 子进程各自加载 bundle，并行会成倍吃内存）
- 可续跑：只挑「没有 success 记录」的 runnable 策略；失败可单独重跑
- 进度写 batch_state（status/current/completed/...），前端轮询
- 连续失败保护：连续 N 个失败自动暂停批量（防止 shim 级故障空烧几小时）
- 后台线程无 Flask 上下文：全部路径/DB 配置在触发时序列化传入
"""
from __future__ import annotations

import json
import logging
import math
import os
import shutil
import subprocess
import sys
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

from app.child_env import scrub_child_env

logger = logging.getLogger(__name__)

_BATCH_LOCK = threading.Lock()
_STOP_EVENT = threading.Event()

DEFAULT_START_DATE = "2026-01-01"
DEFAULT_END_DATE = "2026-12-11"
DEFAULT_CASH = 1000000
DEFAULT_BENCHMARK = "000300.XSHG"
DEFAULT_TIMEOUT_SECONDS = 1800
# 连续失败熔断阈值：单策略失败约 2 秒，全量一轮也就几分钟；
# 阈值用于防 shim 级系统性故障空烧，6 轮迭代后失败多为策略自身局限
CONSECUTIVE_FAILURE_ABORT = 40


def range_inverted(start: str, end: str) -> bool:
    """日期区间倒置判断（service/runner 共用）。

    双方先经 strptime 归一化再比：未零填充配置（env
    BATCH_START_DATE=2026-9-1）按字典序会双向误判（正序误拒 →
    每次 start 409、倒置漏判）。任一侧解析失败回落原字符串比较
    （保持现状语义，非法格式由 API 层 400 先行拦截）。
    """
    dates = []
    for value in (start, end):
        try:
            dates.append(datetime.strptime(str(value), "%Y-%m-%d").date())
        except ValueError:
            dates.append(None)
    if dates[0] is not None and dates[1] is not None:
        return dates[0] > dates[1]
    return str(start) > str(end)


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def request_stop():
    _STOP_EVENT.set()


def is_batch_running() -> bool:
    return _BATCH_LOCK.locked()


def _is_jq_wrapper_code(code) -> bool:
    """jq 包装体标记检测（复用 paper.jq_replay 的 JQ_MARKER 口径）。

    包装体以绝对路径引用 original_strategy.txt，可独立被 rqalpha 执行；
    裸聚宽代码（无标记）不可——批量执行需要 jq_compat 包装/语料路径。
    """
    if not code:
        return False
    try:
        from app.paper.jq_replay import is_jq_strategy_code
        return is_jq_strategy_code(code)
    except ImportError:
        return "load_jq_strategy" in code


def _load_workspace_code(ref_id: str) -> str:
    """读取工作台策略源码；文件缺失等统一包装为 ValueError（契约一致）。"""
    from app.backtest.services.runner import load_strategy
    try:
        return load_strategy(ref_id)
    except (OSError, ValueError) as exc:
        raise ValueError(f"工作台策略源码不可用: {ref_id}: {exc}") from exc


def validate_strategy_ids(ids, db=None) -> list[dict]:
    """校验统一策略 id 子集：逐个查登记表，必须存在且 classification=runnable；
    workspace_file 行额外校验源码可用与引擎合法——裸聚宽工作台代码（非包装体）
    无法被批量直接执行，须先经扫描收录/导入包装，校验期即拒绝（service 映射
    同步 409，不落进 worker）。

    返回登记表行（与入参同序）。service.start_batch 的同步前置校验与
    runner._select_strategies 共用本函数；db 参数供调用方复用已开启的
    事务句柄（缺省时自开 batch_transaction）。校验失败抛 ValueError。
    """
    from app.batch.registry import detect_engine, get_by_id

    def _check(handle) -> list[dict]:
        rows = []
        for sid in ids:
            row = get_by_id(handle, sid)
            if not row:
                raise ValueError(f"策略不存在: {sid}")
            if row.get("classification") != "runnable":
                raise ValueError(
                    f"策略 {row.get('name') or sid} 不可运行"
                    f"（{row.get('classification')}）")
            if row.get("ref_type") == "workspace_file":
                code = _load_workspace_code(row["ref_id"])
                if (detect_engine(code) == "jq"
                        and not _is_jq_wrapper_code(code)):
                    raise ValueError(
                        "工作台聚宽策略需先经扫描收录/导入包装后再批量执行: "
                        f"{row['name']}")
            rows.append(row)
        return rows

    if db is not None:
        return _check(db)
    from app.batch.db import batch_transaction
    with batch_transaction() as handle:
        return _check(handle)


class BatchRunner:
    """一次批量执行的上下文（触发时从 Flask config/env 快照参数）。"""

    def __init__(self, *, db_config_dict: dict, base_dir: str,
                 bundle_path: str, app_root: str,
                 start_date: str = DEFAULT_START_DATE,
                 end_date: str = DEFAULT_END_DATE,
                 cash: float = DEFAULT_CASH,
                 timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
                 rqalpha_command: list[str] | None = None):
        self.db_config_dict = db_config_dict
        self.base_dir = Path(base_dir)
        self.bundle_path = str(bundle_path)
        self.app_root = str(app_root)
        self.start_date = start_date
        self.end_date = end_date
        self.cash = float(cash)
        self.timeout_seconds = int(timeout_seconds)
        self.rqalpha_command = rqalpha_command or [sys.executable, "-m", "rqalpha"]
        self.runs_dir = self.base_dir / "runs"
        self.runs_index_dir = self.base_dir / "runs_index"

    # ---------- DB 帮助 ----------

    def _tx(self):
        from app.batch.db import batch_transaction
        return batch_transaction(db_config_dict=self.db_config_dict)

    def _set_state(self, **kv):
        now = _now_iso()
        with self._tx() as db:
            for key, value in kv.items():
                db.replace_into("batch_state", ["state_key", "value", "updated_at"],
                                (key, json.dumps(value, ensure_ascii=False)
                                 if not isinstance(value, str) else value, now))

    # ---------- 批量入口 ----------

    def run_batch(self, *, only_failed: bool = False, limit: int | None = None,
                  batch_tag: str | None = None, max_workers: int = 1,
                  strategy_ids: list[str] | None = None,
                  start_date: str | None = None,
                  end_date: str | None = None,
                  cash: float | None = None) -> dict:
        # 显式覆盖优先于构造快照（config 默认）；缺省 None = 沿用快照。
        # 生效区间倒置在入口拒绝（ValueError）：不持锁、不落库——service 层
        # 已做同步前置校验（→ 409），此处为直调 run_batch 的调用方兜底。
        sd = str(start_date) if start_date is not None else self.start_date
        ed = str(end_date) if end_date is not None else self.end_date
        cd = float(cash) if cash is not None else self.cash
        if range_inverted(sd, ed):
            raise ValueError(
                f"start_date 不能晚于 end_date: {sd} > {ed}")
        if not _BATCH_LOCK.acquire(blocking=False):
            raise RuntimeError("已有批量回测在执行中")
        _STOP_EVENT.clear()
        tag = batch_tag or datetime.now().strftime("%Y%m%d%H%M%S")
        try:
            return self._run_batch_inner(only_failed=only_failed, limit=limit,
                                         batch_tag=tag, max_workers=max_workers,
                                         strategy_ids=strategy_ids,
                                         start_date=sd, end_date=ed, cash=cd)
        finally:
            _BATCH_LOCK.release()

    def _select_by_registry_ids(self, strategy_ids: list[str]) -> list[dict]:
        """按统一策略 id 子集选择（保持入参顺序）。

        - ref_type=workspace_file：load_strategy 取工作台源码，
          engine=detect_engine(code)，dict 带 source_text（run_one 直写
          strategy.py，不经 jq 包装）
        - ref_type=batch_strategy：读 batch_strategies 语料行（jq 包装体
          路径），features json 解析，engine 取登记表值
        校验复用 validate_strategy_ids（缺失/不可运行抛 ValueError）。
        """
        from app.batch.registry import detect_engine
        with self._tx() as db:
            registry_rows = validate_strategy_ids(strategy_ids, db=db)
            strategies = []
            for row in registry_rows:
                if row["ref_type"] == "workspace_file":
                    # 与 validate_strategy_ids 共用同一加载/包装函数
                    # （异常契约一致：ValueError("工作台策略源码不可用: ...")）
                    code = _load_workspace_code(row["ref_id"])
                    strategies.append({
                        "id": row["ref_id"],
                        "name": row["name"],
                        "engine": detect_engine(code),
                        "source_text": code,
                        "features": {},
                        "registry_id": row["id"],
                    })
                else:
                    r = db.fetchone(
                        "SELECT * FROM batch_strategies WHERE id = ?",
                        (row["ref_id"],))
                    if not r:
                        raise ValueError(f"扫描策略缺失: {row['ref_id']}")
                    strategy = dict(r)
                    features = strategy.get("features")
                    if isinstance(features, str):
                        try:
                            features = json.loads(features)
                        except ValueError:
                            features = {}
                    strategy["features"] = \
                        features if isinstance(features, dict) else {}
                    strategy["engine"] = row["engine"]
                    strategy["registry_id"] = row["id"]
                    strategies.append(strategy)
        return strategies

    def _select_strategies(self, only_failed: bool, limit: int | None,
                           strategy_ids: list[str] | None = None) -> list[dict]:
        if strategy_ids is not None:
            # 空列表显式拒绝：不得静默回落全量（误传 [] 会触发全量批量）
            if not strategy_ids:
                raise ValueError(
                    "strategy_ids 为空列表：请至少提供一个策略 id")
            # 子集模式按勾选项精确执行、保持入参顺序；limit 对该模式不适用
            # （忽略——勾选集合即最终执行集合）
            return self._select_by_registry_ids(strategy_ids)
        with self._tx() as db:
            rows = db.fetchall(
                """SELECT s.* FROM batch_strategies s
                   WHERE s.classification = 'runnable'
                   ORDER BY s.folder, s.name""")
            strategies = [dict(r) for r in rows or []]
            if only_failed:
                # 只重跑「最新 run 为 failed」的：no_trade（区间内确实不出手）、
                # 最新 success 和从未跑过的不在此列。注意语义是「当前失败」而非
                # 「从未成功」——历史上成功过、之后又失败的策略必须能被重跑
                # （兼容层修复后的验证场景）
                latest_failed = {
                    r["strategy_id"] for r in db.fetchall(
                        """SELECT r.strategy_id FROM batch_runs r
                           WHERE r.status = 'failed' AND r.started_at = (
                               SELECT MAX(r2.started_at) FROM batch_runs r2
                               WHERE r2.strategy_id = r.strategy_id)""")
                }
                strategies = [s for s in strategies
                              if s["id"] in latest_failed]
            else:
                succeeded = {
                    r["strategy_id"]
                    for r in db.fetchall(
                        """SELECT DISTINCT strategy_id FROM batch_runs
                           WHERE status = 'success'""")
                }
                strategies = [s for s in strategies if s["id"] not in succeeded]
        if limit:
            strategies = strategies[:int(limit)]
        return strategies

    def _run_batch_inner(self, *, only_failed, limit, batch_tag, max_workers=1,
                         strategy_ids=None, start_date=None, end_date=None,
                         cash=None) -> dict:
        strategies = self._select_strategies(only_failed, limit,
                                             strategy_ids=strategy_ids)
        total = len(strategies)
        self._set_state(status="running", batch_tag=batch_tag, total=total,
                        completed=0, succeeded=0, failed=0, skipped=0,
                        current_name=None, current_strategy_id=None,
                        started_at=_now_iso(), stop_reason=None,
                        only_failed=bool(only_failed))
        if not total:
            self._set_state(status="idle", current_name=None)
            return {"batch_tag": batch_tag, "total": 0, "message": "没有待执行的策略"}

        succeeded = failed = skipped = no_trade = 0
        consecutive_failures = 0
        counter_lock = threading.Lock()
        progress_lock = threading.Lock()

        def _run_one_task(strategy, index):
            nonlocal succeeded, failed, skipped, no_trade, consecutive_failures
            if _STOP_EVENT.is_set():
                return
            with progress_lock:
                self._set_state(current_name=strategy["name"],
                                current_strategy_id=strategy["id"],
                                completed=index - 1)
            result = self.run_one(strategy, batch_tag=batch_tag,
                                  start_date=start_date, end_date=end_date,
                                  cash=cash)
            with counter_lock:
                if result["status"] == "success":
                    succeeded += 1
                    consecutive_failures = 0
                elif result["status"] == "no_trade":
                    no_trade += 1
                elif result["status"] == "failed":
                    failed += 1
                    consecutive_failures += 1
                else:
                    skipped += 1
                    consecutive_failures = 0
                self._set_state(completed=index, succeeded=succeeded, failed=failed,
                                skipped=skipped, no_trade=no_trade)

        try:
            if max_workers > 1:
                with ThreadPoolExecutor(max_workers=max_workers) as executor:
                    futures = []
                    for index, strategy in enumerate(strategies, start=1):
                        if _STOP_EVENT.is_set():
                            break
                        future = executor.submit(_run_one_task, strategy, index)
                        futures.append(future)
                    for future in as_completed(futures):
                        try:
                            future.result()
                        except Exception as exc:
                            logger.exception("batch task crashed: %s", exc)
            else:
                for index, strategy in enumerate(strategies, start=1):
                    if _STOP_EVENT.is_set():
                        self._set_state(status="stopped", stop_reason="用户手动停止",
                                        current_name=None,
                                        current_strategy_id=None)
                        break
                    if consecutive_failures >= CONSECUTIVE_FAILURE_ABORT:
                        self._set_state(
                            status="stopped",
                            stop_reason=f"连续 {CONSECUTIVE_FAILURE_ABORT} 个策略失败，自动暂停（请检查环境）",
                            current_name=None,
                            current_strategy_id=None)
                        break
                    _run_one_task(strategy, index)
        except Exception as exc:
            # 意外异常打断整批（单策略任务外泄的未捕获异常等）：立即收尾状态，
            # 不留 running 僵尸；向上抛出（run_batch finally 释放锁，
            # service worker 兜底记录日志）
            logger.exception("batch aborted by unexpected exception: %s", exc)
            try:
                self._set_state(status="failed",
                                stop_reason=f"批量执行被意外异常打断: {exc}",
                                current_name=None,
                                current_strategy_id=None)
            except Exception:  # noqa: BLE001
                logger.exception("batch state finalization after abort failed")
            raise

        final = self._read_state()
        status = final.get("status")
        if status == "running":
            if _STOP_EVENT.is_set():
                # 并行路径提交段不设 stopped（停止时任务可能仍在执行）：
                # 收尾时停止事件已置位 → 补 stopped，与串行路径语义对齐
                self._set_state(status="stopped", stop_reason="用户手动停止",
                                current_name=None,
                                current_strategy_id=None)
            else:
                self._set_state(status="idle", current_name=None,
                                current_strategy_id=None)
        return {"batch_tag": batch_tag, "total": total, "succeeded": succeeded,
                "failed": failed, "skipped": skipped, "no_trade": no_trade}

    # ---------- 单策略执行 ----------

    def run_one(self, strategy: dict, batch_tag: str | None = None, *,
                start_date: str | None = None,
                end_date: str | None = None,
                cash: float | None = None) -> dict:
        """执行一个策略的回测 job，写 batch_runs。返回 {status, ...}。

        start_date/end_date/cash 显式覆盖优先于实例快照（config 默认），
        缺省 None = 沿用快照；区间倒置在落库前拒绝（无 batch_runs 行）。
        """
        from app.batch.static_scan import commission_mapping
        from app.batch.wrapper_gen import (
            generate_config, generate_strategy_py, generate_wrapper,
            write_job_artifacts, write_runs_index, write_status,
        )

        sd = str(start_date) if start_date is not None else self.start_date
        ed = str(end_date) if end_date is not None else self.end_date
        cd = float(cash) if cash is not None else self.cash
        if range_inverted(sd, ed):
            raise ValueError(
                f"start_date 不能晚于 end_date: {sd} > {ed}")

        strategy_id = strategy["id"]
        # 引擎分支（direct_source=源码直通写 job strategy.py）：
        # - rqalpha（工作台策略）：源码本身即可执行入口 → 直通
        # - jq 包装体镜像（工作台 jq_<hex>.py：engine=jq、无 source_path、
        #   含 load_jq_strategy 标记）：绝对路径引用原文 txt，可独立执行 → 直通
        # - 语料行（jq，有 source_path）：生效源码 + 生成包装体（原路径）
        engine = strategy.get("engine") or "jq"
        source_path = None
        direct_source = engine == "rqalpha"
        source_missing = False
        if not direct_source:
            if strategy.get("source_path"):
                # 生效源码：active_version>0 → 版本库文件（AI 修复版），否则语料原始
                from app.batch.versions import effective_source_path
                with self._tx() as db:
                    source_path = effective_source_path(db, strategy)
            elif _is_jq_wrapper_code(strategy.get("source_text")):
                direct_source = True
            else:
                # 三不沾（无 corpus 路径、无包装体源码）：不在此处抛出——
                # 那会在 run 行落库前中断整批。先落 running 行，进 try 后
                # 统一走 failed 收尾（落 failed run 行、批量继续），与下方
                # direct_source 分支的 source_text 同源检查语义对称
                source_missing = True
        features = json.loads(strategy.get("features") or "{}") \
            if isinstance(strategy.get("features"), str) else (strategy.get("features") or {})
        benchmark = features.get("benchmark") or DEFAULT_BENCHMARK
        cost_map = commission_mapping(features.get("order_cost"))

        job_id = uuid.uuid4().hex
        run_date = datetime.now().strftime("%Y-%m-%d")
        job_dir = self.runs_dir / run_date / job_id
        job_dir.mkdir(parents=True, exist_ok=True)

        run_row_id = uuid.uuid4().hex
        started_at = _now_iso()
        t0 = time.monotonic()
        strategy_label = f"jq_batch/{strategy['name'][:40]}"
        run_params = {"start_date": sd, "end_date": ed,
                      "cash": cd, "benchmark": benchmark,
                      "frequency": "1d"}
        self._insert_run_row(run_row_id, strategy_id, job_id, job_dir,
                             batch_tag, "running", started_at, benchmark,
                             start_date=sd, end_date=ed, cash=cd)

        try:
            if source_missing:
                # 防御性 fail-fast（选择/校验期已拦截此形态，此处为直接调用
                # run_one 的兜底）：failed run 行落库，批量不中断
                raise ValueError(
                    f"策略缺少可执行源码（语料路径或包装体源码均缺失）: "
                    f"{strategy.get('name')}")
            write_job_artifacts(job_dir, job_id=job_id,
                                strategy_label=strategy_label,
                                start_date=sd,
                                end_date=ed, cash=cd,
                                benchmark=benchmark)
            write_status(job_dir, "RUNNING")
            write_runs_index(self.runs_index_dir, job_dir, job_id=job_id,
                             strategy_label=strategy_label, status="RUNNING",
                             error=None,
                             params={**run_params, "_created_at": started_at})
            # 1) 原始策略副本 + 包装 + config
            if direct_source:
                # 直通：rqalpha 源码 / jq 包装体镜像（绝对路径引用原文 txt，
                # 可独立执行）——原样写 strategy.py，不经包装、无 original 副本
                source_text = strategy.get("source_text")
                if not source_text:
                    raise ValueError(
                        f"策略缺少源码: {strategy.get('name')}")
                (job_dir / "strategy.py").write_text(
                    generate_strategy_py(source_text, engine=engine),
                    encoding="utf-8")
            else:
                shutil.copyfile(source_path, job_dir / "original_strategy.txt")
                (job_dir / "strategy.py").write_text(
                    generate_wrapper(job_dir, "original_strategy.txt",
                                     source_name=source_path.name),
                    encoding="utf-8")
            (job_dir / "config.yml").write_text(
                generate_config(start_date=sd,
                                end_date=ed, cash=cd,
                                benchmark=benchmark,
                                bundle_path=self.bundle_path,
                                output_file=str(job_dir / "result.pkl"),
                                commission_mapping=cost_map),
                encoding="utf-8")

            # 2) 子进程执行 rqalpha（env 脱敏：包装体执行的是语料/用户
            #    可控代码，DB 密码/网关 token 等内部机密不透传）
            env = scrub_child_env(os.environ)
            env["BACKTEST_APP_ROOT"] = self.app_root
            env.setdefault("JQ_LOCAL_DATA_DB",
                           str(self.base_dir / "jq_data.sqlite3"))
            if self.bundle_path:
                env.setdefault("RQALPHA_BUNDLE_PATH", self.bundle_path)
            env["PYTHONIOENCODING"] = "utf-8"
            env["PYTHONUTF8"] = "1"
            env.setdefault("PYTHONWARNINGS", "ignore::FutureWarning")
            # 计划 C T3：rqalpha 直通引导段（recorder_bootstrap）的持仓落点。
            # 指 job_dir/positions.json——与 T2 jq 路径「atexit 写执行期
            # cwd（子进程 cwd=job_dir）」同落点，_merge_positions_into_extracted
            # 通吃两条路径。jq 包装体不读该 env（无副作用）；workbench
            # 子进程不经过本 env（services/runner.py Popen 自建脱敏 env，
            # 与本 env 无共享）——零影响。
            # .absolute()：base_dir 相对时子进程按自身 cwd 解析会错位
            # （T2 M-1 同族坑）；绝对路径下为恒等变换（不解析符号链接）
            env["BQ_POSITIONS_OUT"] = str(
                (job_dir / "positions.json").absolute())
            command = [*self.rqalpha_command, "run",
                       "-f", "strategy.py", "--config", "config.yml"]
            log_path = job_dir / "run.log"
            with log_path.open("w", encoding="utf-8", errors="replace") as log_file:
                proc = subprocess.run(
                    command, cwd=str(job_dir), stdout=log_file,
                    stderr=subprocess.STDOUT, env=env,
                    timeout=self.timeout_seconds, text=True)
            returncode = proc.returncode

            result_pkl = job_dir / "result.pkl"
            if returncode == 0 and result_pkl.exists():
                metrics = self._extract_metrics(job_dir)
                self._merge_positions_into_extracted(job_dir)
                finished_at = _now_iso()
                write_status(job_dir, "FINISHED")
                # 零成交运行单独标记 no_trade（指标全为 0/NaN，避免与
                # 真实收益混淆）；job 级 status 仍为 FINISHED（平台语义）
                trade_count = metrics.get("trade_count") or 0
                run_status = "success" if trade_count > 0 else "no_trade"
                self._update_run_row(run_row_id, status=run_status,
                                     finished_at=finished_at,
                                     run_seconds=round(time.monotonic() - t0, 1),
                                     metrics=metrics, job_id=job_id)
                self._refresh_runs_index(job_dir, job_id, strategy_label,
                                         "FINISHED", None,
                                         {"start_date": sd,
                                          "end_date": ed,
                                          "cash": cd,
                                          "benchmark": benchmark,
                                          "frequency": "1d"})
                return {"status": run_status, "run_id": run_row_id,
                        "job_id": job_id, "metrics": metrics}

            # 失败：抓取 run.log 尾部作为错误信息
            error_tail = self._tail_log(log_path, max_chars=1500)
            message = (f"rqalpha 退出码 {returncode}"
                       if returncode != 0 else "result.pkl 未生成")
            finished_at = _now_iso()
            error_payload = {"message": message}
            write_status(job_dir, "FAILED", error_payload)
            self._update_run_row(run_row_id, status="failed",
                                 finished_at=finished_at,
                                 run_seconds=round(time.monotonic() - t0, 1),
                                 error_message=f"{message}\n{error_tail}",
                                 job_id=job_id)
            self._refresh_runs_index(job_dir, job_id, strategy_label, "FAILED",
                                     error_payload,
                                     {"start_date": sd,
                                      "end_date": ed,
                                      "cash": cd,
                                      "benchmark": benchmark,
                                      "frequency": "1d"})
            return {"status": "failed", "run_id": run_row_id,
                    "job_id": job_id, "error": message}
        except subprocess.TimeoutExpired:
            finished_at = _now_iso()
            write_status(job_dir, "FAILED",
                         {"message": f"执行超时（>{self.timeout_seconds}s）"})
            self._update_run_row(run_row_id, status="failed",
                                 finished_at=finished_at,
                                 run_seconds=round(time.monotonic() - t0, 1),
                                 error_message=f"执行超时（>{self.timeout_seconds} 秒）",
                                 job_id=job_id)
            self._refresh_runs_index(job_dir, job_id, strategy_label, "FAILED",
                                     {"message": "timeout"},
                                     {"start_date": sd,
                                      "end_date": ed,
                                      "cash": cd,
                                      "benchmark": benchmark,
                                      "frequency": "1d"})
            return {"status": "failed", "run_id": run_row_id,
                    "job_id": job_id, "error": "timeout"}
        except Exception as exc:  # noqa: BLE001
            logger.exception("batch run_one crashed: %s", strategy.get("name"))
            finished_at = _now_iso()
            write_status(job_dir, "FAILED", {"message": str(exc)})
            self._update_run_row(run_row_id, status="failed",
                                 finished_at=finished_at,
                                 run_seconds=round(time.monotonic() - t0, 1),
                                 error_message=str(exc), job_id=job_id)
            return {"status": "failed", "run_id": run_row_id,
                    "job_id": job_id, "error": str(exc)}

    # ---------- 指标与落库 ----------

    def _extract_metrics(self, job_dir: Path) -> dict:
        from app.backtest.services.extractor import extract_result
        payload = extract_result(job_dir / "result.pkl",
                                 job_dir / "extracted.json")
        summary = payload.get("summary") or {}
        trades = payload.get("trades") or []

        def _num(key):
            value = summary.get(key)
            try:
                return float(value) if value is not None else None
            except (TypeError, ValueError):
                return None

        total_return = _num("total_returns")
        benchmark_return = _num("benchmark_total_returns")
        excess_return = None
        if total_return is not None and benchmark_return is not None:
            excess_return = total_return - benchmark_return
        def _finite(value):
            # MySQL 不接受 nan/inf：空仓等场景下 sharpe 等指标会是 NaN
            if isinstance(value, float) and not math.isfinite(value):
                return None
            return value

        metrics = {
            "total_return": total_return,
            "annual_return": _num("annualized_returns"),
            "max_drawdown": _num("max_drawdown"),
            "sharpe": _num("sharpe"),
            "alpha": _num("alpha"),
            "beta": _num("beta"),
            "volatility": _num("volatility"),
            "benchmark_return": benchmark_return,
            "excess_return": excess_return,
            "excess_annual_return": _num("excess_annual_returns"),
            "total_value": _num("total_value"),
            "win_rate": _num("win_rate"),
            "turnover": _num("turnover"),
            "trade_count": len(trades) if isinstance(trades, list) else None,
        }
        return {k: _finite(v) for k, v in metrics.items()}

    @staticmethod
    def _merge_positions_into_extracted(job_dir: Path) -> None:
        """计划 C T2：run_dir/positions.json → extracted.json 的 positions。

        positions.json 由子进程收尾（atexit）写出（[{date, security,
        market_value, weight}, ...]）：jq 包装写执行期 cwd（=job_dir），
        rqalpha 直跑的 recorder 引导段（T3）写 env BQ_POSITIONS_OUT（亦
        指 job_dir）——两条路径同落点，本方法零改动通吃。文件缺失/损坏
        → []（旧 run、超时 SIGKILL、无持仓产物形态均归此列），不报错。
        extractor.extract_result 不改——positions 由 runner 层 merge，
        工作台 job 路径（不经本方法）零影响。
        """
        extracted_path = job_dir / "extracted.json"
        if not extracted_path.exists():
            return
        positions = []
        positions_path = job_dir / "positions.json"
        if positions_path.exists():
            try:
                data = json.loads(positions_path.read_text(encoding="utf-8"))
                if isinstance(data, list):
                    positions = data
            except (OSError, ValueError):
                positions = []
        try:
            payload = json.loads(extracted_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(payload, dict):
            return
        payload["positions"] = positions
        extracted_path.write_text(
            json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    def _insert_run_row(self, run_id, strategy_id, job_id, job_dir,
                        batch_tag, status, started_at, benchmark, *,
                        start_date, end_date, cash):
        with self._tx() as db:
            db.replace_into(
                "batch_runs",
                ["id", "strategy_id", "job_id", "run_dir", "batch_tag",
                 "status", "start_date", "end_date", "benchmark", "cash",
                 "started_at"],
                (run_id, strategy_id, job_id, str(job_dir), batch_tag, status,
                 start_date, end_date, benchmark, cash, started_at))

    def _update_run_row(self, run_id, *, status, finished_at, run_seconds,
                        metrics=None, error_message=None, job_id=None):
        metrics = metrics or {}
        with self._tx() as db:
            db.execute(
                """UPDATE batch_runs SET status = ?, finished_at = ?,
                       run_seconds = ?, job_id = COALESCE(?, job_id),
                       error_message = ?,
                       total_return = ?, annual_return = ?, max_drawdown = ?,
                       sharpe = ?, alpha = ?, beta = ?, volatility = ?,
                       benchmark_return = ?, excess_return = ?,
                       excess_annual_return = ?, total_value = ?,
                       win_rate = ?, turnover = ?, trade_count = ?
                   WHERE id = ?""",
                (status, finished_at, run_seconds, job_id, error_message,
                 metrics.get("total_return"), metrics.get("annual_return"),
                 metrics.get("max_drawdown"), metrics.get("sharpe"),
                 metrics.get("alpha"), metrics.get("beta"),
                 metrics.get("volatility"), metrics.get("benchmark_return"),
                 metrics.get("excess_return"), metrics.get("excess_annual_return"),
                 metrics.get("total_value"), metrics.get("win_rate"),
                 metrics.get("turnover"), metrics.get("trade_count"),
                 run_id),
            )

    def _refresh_runs_index(self, job_dir, job_id, strategy_label, status,
                            error, params):
        from app.batch.wrapper_gen import write_runs_index
        write_runs_index(self.runs_index_dir, job_dir, job_id=job_id,
                         strategy_label=strategy_label, status=status,
                         error=error, params=dict(params))

    @staticmethod
    def _tail_log(log_path: Path, max_chars: int = 1500) -> str:
        try:
            text = log_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""
        return text[-max_chars:] if len(text) > max_chars else text

    def _read_state(self) -> dict:
        with self._tx() as db:
            rows = db.fetchall("SELECT state_key, value FROM batch_state")
        out = {}
        for row in rows or []:
            value = row["value"]
            try:
                out[row["state_key"]] = json.loads(value)
            except (TypeError, ValueError):
                out[row["state_key"]] = value
        return out


def build_runner_from_config(app_config: dict) -> BatchRunner:
    """从 Flask config 快照构建 BatchRunner（后台线程用，无 Flask 上下文）。"""
    from app.batch.db import get_batch_db_path
    from app.database import DatabaseConfig

    db_config = DatabaseConfig.from_dict(
        {"db_type": app_config.get("DB_TYPE", "sqlite"),
         "sqlite_path": str(get_batch_db_path())}).to_dict()
    base_dir = str(app_config.get("BACKTEST_BASE_DIR", ""))
    bundle_path = str(app_config.get("RQALPHA_BUNDLE_PATH", ""))
    app_root = os.environ.get("BACKTEST_APP_ROOT", "") or str(
        Path(__file__).resolve().parents[2])
    rqalpha_command = str(app_config.get("RQALPHA_COMMAND", "") or "").strip()
    command_parts = None
    if rqalpha_command:
        import shlex
        command_parts = shlex.split(rqalpha_command)
    return BatchRunner(
        db_config_dict=db_config,
        base_dir=base_dir,
        bundle_path=bundle_path,
        app_root=app_root,
        start_date=str(app_config.get("BATCH_START_DATE") or DEFAULT_START_DATE),
        end_date=str(app_config.get("BATCH_END_DATE") or DEFAULT_END_DATE),
        cash=float(app_config.get("BATCH_CASH") or DEFAULT_CASH),
        timeout_seconds=int(app_config.get("BATCH_RUN_TIMEOUT")
                            or DEFAULT_TIMEOUT_SECONDS),
        rqalpha_command=command_parts,
    )