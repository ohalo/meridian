"""ETF 净值 / 候选池数据集服务层（service layer）。

MVC 分层约定：
  - controller：app/api/market_data_api.py（HTTP 参数解析与响应，只调本服务）
  - service：   本模块（业务逻辑 + 数据访问；SQLite 数据文件只经由这里触达）
  - 回测策略：  etf_discount_rotation 通过 BACKTEST_APP_ROOT 把平台代码加入
                sys.path 后直接 import 本服务接口取数（进程内调用，无 HTTP）

数据来源：
  - 单位净值：东财 pingzhongdata/{code}.js（Data_netWorthTrend，一次请求返回
    该基金全量历史净值；注意 f10/lsjz 接口每页仅 20 条，勿用）
  - 候选池：  rqalpha bundle funds.h5 的 total_turnover，按「上一交易日成交额
    在 (min, max) 区间」离线预计算
"""
from __future__ import annotations

import json
import os
import pickle
import re
import sqlite3
import time
import urllib.request
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Callable, List, Optional

_BEIJING_TZ = timezone(timedelta(hours=8))

# 净值抓取参数
REQUEST_INTERVAL = 0.15   # 每个基金请求间隔（秒）
RETRY_TIMES = 3
LOG_EVERY = 50            # 每 N 个基金记一条日志

# 候选池默认过滤区间（元）——与策略 etf_discount_rotation 的
# MIN_MONEY/MAX_MONEY 保持一致；修改策略参数后需按新参数重建候选池
DEFAULT_MIN_MONEY = 5e6
DEFAULT_MAX_MONEY = 2e7

# 进度/日志回调签名：
#   progress(percent: int, stage: str, message: str) -> None
#   log(level: str, message: str) -> None
ProgressCallback = Optional[Callable[[int, str, str], None]]
LogCallback = Optional[Callable[[str, str], None]]


class EtfNavService:
    """ETF 折价轮动数据集服务。

    所有方法均为静态方法，无实例状态；路径配置来自环境变量：
      ETF_NAV_DB_PATH / ETF_CANDIDATES_DB_PATH（缺省由 BACKTEST_BASE_DIR 推导）、
      RQALPHA_BUNDLE_PATH、BACKTEST_BASE_DIR。
    """

    # ------------------------------------------------------------------
    # 路径配置
    # ------------------------------------------------------------------
    @staticmethod
    def market_dir() -> Path:
        """数据集目录：<BACKTEST_BASE_DIR>/../market/"""
        base = Path(os.environ.get('BACKTEST_BASE_DIR', '/tmp')).expanduser()
        return base.parent / 'market'

    @staticmethod
    def nav_db_path() -> Path:
        raw = os.environ.get('ETF_NAV_DB_PATH', '').strip()
        if raw:
            return Path(raw).expanduser()
        return EtfNavService.market_dir() / 'etf_nav.sqlite3'

    @staticmethod
    def candidates_db_path() -> Path:
        raw = os.environ.get('ETF_CANDIDATES_DB_PATH', '').strip()
        if raw:
            return Path(raw).expanduser()
        return EtfNavService.market_dir() / 'etf_candidates.sqlite3'

    @staticmethod
    def bundle_path() -> Path:
        return Path(os.environ.get('RQALPHA_BUNDLE_PATH', '/data/rqalpha/bundle')).expanduser()

    # ------------------------------------------------------------------
    # 状态查询
    # ------------------------------------------------------------------
    @staticmethod
    def get_status() -> dict:
        """两个数据集的状态概要（仅 SQLite 查询，不加载 bundle）。"""
        status: dict = {
            'nav_db': {'path': str(EtfNavService.nav_db_path()), 'exists': False},
            'candidates_db': {'path': str(EtfNavService.candidates_db_path()), 'exists': False},
        }

        nav_path = EtfNavService.nav_db_path()
        if nav_path.is_file():
            try:
                conn = sqlite3.connect(f'file:{nav_path}?mode=ro', uri=True)
                funds = conn.execute('SELECT COUNT(DISTINCT fund_code) FROM etf_nav').fetchone()[0]
                rows = conn.execute('SELECT COUNT(*) FROM etf_nav').fetchone()[0]
                last = conn.execute('SELECT MAX(fetched_at) FROM fetch_done').fetchone()[0]
                no_nav = conn.execute('SELECT COUNT(*) FROM fetch_done WHERE n_rows = 0').fetchone()[0]
                max_date = conn.execute('SELECT MAX(date) FROM etf_nav').fetchone()[0]
                conn.close()
                status['nav_db'].update({
                    'exists': True, 'funds': funds, 'rows': rows,
                    'last_fetched_at': last, 'no_nav_funds': no_nav,
                    'latest_nav_date': str(max_date) if max_date else None,
                })
            except sqlite3.Error:
                pass

        cand_path = EtfNavService.candidates_db_path()
        if cand_path.is_file():
            try:
                conn = sqlite3.connect(f'file:{cand_path}?mode=ro', uri=True)
                rows = conn.execute('SELECT COUNT(*) FROM etf_candidates').fetchone()[0]
                days = conn.execute('SELECT COUNT(DISTINCT date) FROM etf_candidates').fetchone()[0]
                funds = conn.execute('SELECT COUNT(DISTINCT fund_code) FROM etf_candidates').fetchone()[0]
                min_date, max_date = conn.execute(
                    'SELECT MIN(date), MAX(date) FROM etf_candidates').fetchone()
                conn.close()
                status['candidates_db'].update({
                    'exists': True, 'rows': rows, 'days': days, 'funds': funds,
                    'min_date': str(min_date) if min_date else None,
                    'max_date': str(max_date) if max_date else None,
                })
            except sqlite3.Error:
                pass

        return status

    # ------------------------------------------------------------------
    # 数据查询（策略 / controller 取数入口）
    # ------------------------------------------------------------------
    @staticmethod
    def get_candidates(date_int: int) -> list:
        """指定交易日（YYYYMMDD）的候选池。

        返回 [{'order_book_id', 'fund_code', 'prev_turnover'}, ...]
        """
        cand_path = EtfNavService.candidates_db_path()
        if not cand_path.is_file():
            raise FileNotFoundError(
                f'候选池数据集不存在: {cand_path}（请先在平台「数据管理 → ETF数据」页重建）')
        conn = sqlite3.connect(f'file:{cand_path}?mode=ro', uri=True)
        try:
            rows = conn.execute(
                'SELECT order_book_id, fund_code, prev_turnover '
                'FROM etf_candidates WHERE date = ? ORDER BY order_book_id',
                (int(date_int),),
            ).fetchall()
        finally:
            conn.close()
        return [
            {'order_book_id': r[0], 'fund_code': r[1], 'prev_turnover': r[2]}
            for r in rows
        ]

    @staticmethod
    def get_nav_for_codes(codes: List[str], date_int: int) -> list:
        """一组基金代码在 date_int 之前（不含当日）的最近一条单位净值（T-1 语义）。

        返回 [{'fund_code', 'date', 'dwjz'}, ...]；无净值的代码不出现在结果中。
        """
        nav_path = EtfNavService.nav_db_path()
        if not nav_path.is_file():
            raise FileNotFoundError(
                f'净值数据集不存在: {nav_path}（请先在平台「数据管理 → ETF数据」页更新）')
        codes = [str(c).strip() for c in codes if str(c).strip()]
        if not codes:
            return []
        conn = sqlite3.connect(f'file:{nav_path}?mode=ro', uri=True)
        results = []
        try:
            # 分块查询，避免 IN 子句参数过多
            for i in range(0, len(codes), 500):
                chunk = codes[i:i + 500]
                placeholders = ','.join('?' * len(chunk))
                rows = conn.execute(
                    f'SELECT fund_code, date, dwjz FROM etf_nav '
                    f'WHERE date < ? AND fund_code IN ({placeholders}) '
                    f'ORDER BY fund_code, date',
                    [int(date_int)] + chunk,
                ).fetchall()
                latest: dict = {}
                for code, d, v in rows:
                    latest[code] = (d, v)  # ORDER BY date 升序，后写覆盖 → 每只保留最新
                results.extend(
                    {'fund_code': c, 'date': dv[0], 'dwjz': dv[1]}
                    for c, dv in latest.items()
                )
        finally:
            conn.close()
        return results

    # ------------------------------------------------------------------
    # 数据集构建核心逻辑
    # ------------------------------------------------------------------
    @staticmethod
    def fetch_nav_rows(code6: str) -> list:
        """抓取单个基金的东财 pingzhongdata，返回 [(date_int, dwjz), ...]。"""
        url = f'https://fund.eastmoney.com/pingzhongdata/{code6}.js'
        req = urllib.request.Request(url, headers={
            'Referer': 'https://fund.eastmoney.com/',
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)',
        })
        with urllib.request.urlopen(req, timeout=15) as resp:
            content = resp.read().decode('utf-8', errors='replace')
        m = re.search(r'Data_netWorthTrend\s*=\s*(\[.*?\]);', content, re.DOTALL)
        if not m:
            return []
        rows = []
        for item in json.loads(m.group(1)):
            x, y = item.get('x'), item.get('y')
            if x is None or y is None:
                continue
            try:
                y = float(y)
            except (TypeError, ValueError):
                continue
            if y <= 0:
                continue
            date_int = int(datetime.fromtimestamp(x / 1000, tz=_BEIJING_TZ).strftime('%Y%m%d'))
            rows.append((date_int, y))
        return rows

    @staticmethod
    def bundle_etf_ids() -> list:
        """bundle 中全部 ETF 的 order_book_id（需 instruments.pk 存在）。"""
        pk_path = EtfNavService.bundle_path() / 'instruments.pk'
        if not pk_path.is_file():
            return []
        with open(pk_path, 'rb') as f:
            instruments = pickle.load(f)
        return [i['order_book_id'] for i in instruments if i.get('type') == 'ETF']

    @staticmethod
    def resolve_update_targets(nav_conn: sqlite3.Connection, full: bool,
                               recent_days: int) -> list:
        """确定要抓取的基金代码（6 位）：full=全部 ETF；否则=未抓过 + 近 N 天候选。"""
        done = {r[0] for r in nav_conn.execute('SELECT fund_code FROM fetch_done')}
        etf_ids = EtfNavService.bundle_etf_ids()
        if full:
            return sorted({oid.split('.')[0] for oid in etf_ids})
        targets = {oid.split('.')[0] for oid in etf_ids} - done
        cutoff = int((datetime.now(_BEIJING_TZ) - timedelta(days=recent_days)).strftime('%Y%m%d'))
        cand_path = EtfNavService.candidates_db_path()
        if cand_path.is_file():
            cand_conn = sqlite3.connect(str(cand_path))
            try:
                recent = cand_conn.execute(
                    'SELECT DISTINCT fund_code FROM etf_candidates WHERE date >= ?', (cutoff,)
                ).fetchall()
                targets |= {r[0] for r in recent}
            finally:
                cand_conn.close()
        return sorted(targets)

    @staticmethod
    def run_nav_update(progress: ProgressCallback = None, log: LogCallback = None,
                       full: bool = False, recent_days: int = 14) -> dict:
        """更新净值数据集核心逻辑（平台任务与独立脚本均可复用）。"""
        def _progress(pct, stage, msg):
            if progress:
                progress(pct, stage, msg)

        def _log(level, msg):
            if log:
                log(level, msg)

        nav_path = EtfNavService.nav_db_path()
        nav_path.parent.mkdir(parents=True, exist_ok=True)

        mode = '全量' if full else '增量'
        _log('INFO', f'开始 ETF 净值{mode}更新 -> {nav_path}')
        _progress(0, '准备', f'{mode}更新：确定目标基金 ...')

        conn = sqlite3.connect(str(nav_path))
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS etf_nav (
                fund_code TEXT NOT NULL,
                date      INTEGER NOT NULL,
                dwjz      REAL NOT NULL,
                PRIMARY KEY (fund_code, date)
            );
            CREATE TABLE IF NOT EXISTS fetch_done (
                fund_code  TEXT PRIMARY KEY,
                fetched_at TEXT,
                n_rows     INTEGER
            );
            """
        )
        conn.commit()

        targets = EtfNavService.resolve_update_targets(conn, full, recent_days)
        total = len(targets)
        if total == 0:
            _progress(100, '完成', '无需更新：目标基金为空')
            _log('INFO', '目标基金为空，跳过')
            conn.close()
            return {'total': 0, 'ok': 0, 'no_nav': 0, 'failed': 0, 'new_rows': 0}

        ok = no_nav = failed = 0
        new_rows = 0
        for idx, code6 in enumerate(targets, 1):
            rows = None
            for attempt in range(1, RETRY_TIMES + 1):
                try:
                    rows = EtfNavService.fetch_nav_rows(code6)
                    break
                except Exception:
                    if attempt == RETRY_TIMES:
                        failed += 1
                        _log('ERROR', f'抓取失败 {code6}（重试 {RETRY_TIMES} 次）')
                    else:
                        time.sleep(attempt)
            if rows is not None:
                if rows:
                    conn.executemany(
                        'INSERT OR REPLACE INTO etf_nav (fund_code, date, dwjz) VALUES (?,?,?)',
                        [(code6, d, v) for d, v in rows],
                    )
                    new_rows += len(rows)
                    ok += 1
                else:
                    no_nav += 1
                conn.execute(
                    'INSERT OR REPLACE INTO fetch_done (fund_code, fetched_at, n_rows) VALUES (?,?,?)',
                    (code6, datetime.now(_BEIJING_TZ).isoformat(), len(rows or [])),
                )
                conn.commit()
            if idx % LOG_EVERY == 0 or idx == total:
                _progress(int(idx / total * 100), '更新净值',
                          f'{idx}/{total}（成功 {ok}，无净值 {no_nav}，失败 {failed}，新增 {new_rows} 行）')
                _log('INFO', f'进度 {idx}/{total}：成功 {ok}，无净值 {no_nav}，失败 {failed}')
            time.sleep(REQUEST_INTERVAL)

        conn.close()
        summary = {'total': total, 'ok': ok, 'no_nav': no_nav,
                   'failed': failed, 'new_rows': new_rows}
        text = (f'{mode}更新完成：目标 {total}，成功 {ok}，无净值 {no_nav}，'
                f'失败 {failed}，新增 {new_rows} 行')
        _progress(100, '完成', text)
        _log('INFO', text)
        if failed and failed == total:
            raise RuntimeError(f'ETF 净值更新失败：{failed}/{total} 全部失败')
        return summary

    @staticmethod
    def run_candidates_rebuild(progress: ProgressCallback = None, log: LogCallback = None,
                               min_money: float = DEFAULT_MIN_MONEY,
                               max_money: float = DEFAULT_MAX_MONEY) -> dict:
        """重建候选池核心逻辑：扫描 bundle funds.h5 成交额过滤，全量替换。"""
        import numpy as np
        import h5py

        def _progress(pct, stage, msg):
            if progress:
                progress(pct, stage, msg)

        def _log(level, msg):
            if log:
                log(level, msg)

        cand_path = EtfNavService.candidates_db_path()
        cand_path.parent.mkdir(parents=True, exist_ok=True)
        bundle_path = EtfNavService.bundle_path()

        _log('INFO', f'开始重建候选池（成交额 {min_money:.0f} ~ {max_money:.0f} 元）-> {cand_path}')
        _progress(0, '扫描', '加载 ETF 标清单 ...')

        etf_ids = EtfNavService.bundle_etf_ids()
        if not etf_ids:
            raise RuntimeError(
                f'bundle 中未找到 ETF 标的清单: {bundle_path / "instruments.pk"}')

        conn = sqlite3.connect(str(cand_path))
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS etf_candidates (
                date           INTEGER NOT NULL,
                order_book_id  TEXT NOT NULL,
                fund_code      TEXT NOT NULL,
                prev_turnover  REAL NOT NULL,
                PRIMARY KEY (date, order_book_id)
            );
            CREATE INDEX IF NOT EXISTS idx_cand_date ON etf_candidates(date);
            """
        )
        conn.execute('DELETE FROM etf_candidates')
        conn.commit()

        funds_path = bundle_path / 'funds.h5'
        if not funds_path.is_file():
            raise RuntimeError(f'bundle 缺少 funds.h5: {funds_path}')

        total_rows = 0
        scanned = 0
        with h5py.File(funds_path, 'r') as f:
            n_etf = len(etf_ids)
            for i, obid in enumerate(etf_ids, 1):
                if obid not in f:
                    continue
                ds = f[obid]
                if not ds.dtype.names or 'total_turnover' not in ds.dtype.names \
                        or 'datetime' not in ds.dtype.names:
                    continue
                scanned += 1
                dates = ds['datetime']          # 14 位 YYYYMMDDHHMMSS
                turnover = ds['total_turnover']
                if len(dates) < 2:
                    continue
                prev_turnover = turnover[:-1]
                in_band = (prev_turnover > min_money) & (prev_turnover < max_money)
                idx = np.nonzero(in_band)[0]
                if len(idx) == 0:
                    continue
                # 信号日 = 成交额行的下一行日期（datetime // 1e6 -> YYYYMMDD）
                signal_dates = dates[idx + 1]
                rows = [
                    (int(d) // 1000000, obid, obid.split('.')[0], float(turnover[j]))
                    for d, j in zip(signal_dates, idx)
                ]
                conn.executemany(
                    'INSERT OR REPLACE INTO etf_candidates '
                    '(date, order_book_id, fund_code, prev_turnover) VALUES (?,?,?,?)',
                    rows,
                )
                total_rows += len(rows)
                if total_rows % 50000 < len(rows):
                    conn.commit()
                if i % 200 == 0 or i == n_etf:
                    _progress(int(i / n_etf * 95), '扫描',
                              f'{i}/{n_etf} 只 ETF，已写入 {total_rows} 行候选')
            conn.commit()

        n_days = conn.execute('SELECT COUNT(DISTINCT date) FROM etf_candidates').fetchone()[0]
        n_codes = conn.execute('SELECT COUNT(DISTINCT fund_code) FROM etf_candidates').fetchone()[0]
        conn.close()

        summary = {'rows': total_rows, 'days': n_days, 'funds': n_codes, 'scanned': scanned}
        text = (f'候选池重建完成：扫描 {scanned} 只 ETF，候选 {total_rows} 行，'
                f'覆盖 {n_days} 个交易日、{n_codes} 只')
        _progress(100, '完成', text)
        _log('INFO', text)
        return summary

    # ------------------------------------------------------------------
    # 平台任务适配（task_manager 进度/日志接入）
    # ------------------------------------------------------------------
    @staticmethod
    def update_nav_task(task_id: str, full: bool = False, recent_days: int = 14):
        from app.market_data.task_manager import get_task_manager
        tm = get_task_manager()
        EtfNavService.run_nav_update(
            progress=lambda p, s, m: tm.update_progress(task_id, p, s, m),
            log=lambda lv, m: tm.log(task_id, lv, m),
            full=full, recent_days=recent_days,
        )

    @staticmethod
    def rebuild_candidates_task(task_id: str, min_money: float = DEFAULT_MIN_MONEY,
                                max_money: float = DEFAULT_MAX_MONEY):
        from app.market_data.task_manager import get_task_manager
        tm = get_task_manager()
        EtfNavService.run_candidates_rebuild(
            progress=lambda p, s, m: tm.update_progress(task_id, p, s, m),
            log=lambda lv, m: tm.log(task_id, lv, m),
            min_money=min_money, max_money=max_money,
        )

    # ------------------------------------------------------------------
    # 任务入口（controller 调用；互斥时抛 RuntimeError）
    # ------------------------------------------------------------------
    @staticmethod
    def start_update_nav(full: bool = False, recent_days: int = 14,
                         source: str = 'manual') -> str:
        from app.market_data.task_manager import get_task_manager
        tm = get_task_manager()
        return tm.submit_task('etf_nav', EtfNavService.update_nav_task,
                              task_args=(full, recent_days), source=source)

    @staticmethod
    def start_rebuild_candidates(min_money: float = DEFAULT_MIN_MONEY,
                                 max_money: float = DEFAULT_MAX_MONEY,
                                 source: str = 'manual') -> str:
        from app.market_data.task_manager import get_task_manager
        tm = get_task_manager()
        return tm.submit_task('etf_candidates', EtfNavService.rebuild_candidates_task,
                              task_args=(min_money, max_money), source=source)