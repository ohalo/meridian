# -*- coding: utf-8 -*-
"""子午 Meridian → vibe-trading 数据桥导出器（P1，通道 B）。

把 meridian 的研究底座数据导出为共享目录下的 CSV（零依赖；vibe-trading
`local:` 数据源原生支持 CSV/Parquet/DuckDB），供 LLM agent 直接研究：

- corpus.csv               聚宽语料策略清单（分类/原因/源路径）
- batch_runs.csv           批量回测运行指标（最近 N 条，含错误摘要）
- index_constituents.csv   指数成分快照（含 snapshot_date，幸存者偏差标注）
- fundamentals_latest.csv  基本面缓存摘要（最近报告期）
- README.md                schema 说明 + 数据真源原则

用法：
    .venv/bin/python scripts/export_vibe_data.py [--out DIR] [--runs-limit N]

默认输出 ~/workspace/meridian/shared/vibe-data/（与 VIBE_TRADING_ALLOWED_
RUN_ROOTS 共享卷规划一致；迁移期的旧共享目录用 --out 或环境变量
MERIDIAN_VIBE_DATA_DIR 显式指过去）。所有源库只读打开，可与运行中的批次并发。
"""
from __future__ import annotations

import argparse
import csv
import os
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

_DEFAULT_OUT = Path(os.environ.get("MERIDIAN_VIBE_DATA_DIR")
                     or Path.home() / "workspace" / "meridian"
                          / "shared" / "vibe-data")
_BASE_DIR = Path(os.environ.get("BACKTEST_BASE_DIR")
                or Path(__file__).resolve().parents[1] / ".local_storage")

README = """# 子午 Meridian → vibe-trading 数据桥（自动生成，勿手改）

数据真源原则：**A股回测指标以 meridian（rqalpha）为准**；本目录数据供
agent 研究参考。行情按需查询请优先用 meridian-mcp 的 `query_market`
工具（bundle 同源），本目录侧重批量回测结果与语料研究上下文。

| 文件 | 内容 | 更新时机 |
|---|---|---|
| corpus.csv | 聚宽语料策略清单（classification/reasons/source_path） | 每次扫描/导出 |
| batch_runs.csv | 批量回测运行指标（最近 {runs_limit} 条） | 每次导出 |
| index_constituents.csv | 指数成分快照（免费源=当前快照，**历史回测有幸存者偏差**） | 每次导出 |
| fundamentals_latest.csv | 基本面缓存（最近 8 个报告期摘要） | 每次导出 |

生成时间：{generated_at}
"""


def _ro(path: Path) -> sqlite3.Connection:
    if not path.exists():
        raise FileNotFoundError(f"数据库不存在: {path}")
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=15)
    conn.row_factory = sqlite3.Row
    return conn


def _write_csv(path: Path, rows: list[dict], columns: list[str] | None = None):
    if not rows:
        path.write_text("（空）\n", encoding="utf-8")
        return 0
    cols = columns or list(rows[0].keys())
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({c: r.get(c) for c in cols})
    return len(rows)


def export(out: Path, runs_limit: int = 5000) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    stats = {}

    # 1) corpus.csv —— 语料策略清单
    batch_db = _ro(_BASE_DIR / "batch.sqlite3")
    try:
        rows = [dict(r) for r in batch_db.execute(
            "SELECT id, folder, name, ext, classification, reasons,"
            " source_path, file_size, scanned_at, updated_at"
            " FROM batch_strategies ORDER BY folder, name")]
        stats["corpus"] = _write_csv(out / "corpus.csv", rows)
    finally:
        batch_db.close()

    # 2) batch_runs.csv —— 运行指标摘要（错误信息截断 500 字符）
    batch_db = _ro(_BASE_DIR / "batch.sqlite3")
    try:
        rows = [dict(r) for r in batch_db.execute(
            "SELECT r.id, r.strategy_id, s.name AS strategy_name,"
            " s.folder, r.batch_tag, r.status, r.start_date, r.end_date,"
            " r.benchmark, r.total_return, r.annual_return, r.max_drawdown,"
            " r.sharpe, r.alpha, r.beta, r.volatility, r.trade_count,"
            " r.turnover, r.win_rate, r.run_seconds, r.started_at,"
            " substr(r.error_message, 1, 500) AS error_head"
            " FROM batch_runs r LEFT JOIN batch_strategies s"
            " ON s.id = r.strategy_id"
            " ORDER BY r.started_at DESC LIMIT ?", (runs_limit,))]
        stats["batch_runs"] = _write_csv(out / "batch_runs.csv", rows)
    finally:
        batch_db.close()

    # 3) index_constituents.csv —— 指数成分快照
    jq_db_path = _BASE_DIR / "jq_data.sqlite3"
    if jq_db_path.exists():
        conn = _ro(jq_db_path)
        try:
            rows = [dict(r) for r in conn.execute(
                "SELECT index_code, snapshot_date, code, name, include_date"
                " FROM index_constituents ORDER BY index_code, code")]
            stats["index_constituents"] = _write_csv(
                out / "index_constituents.csv", rows)
        finally:
            conn.close()

    # 4) fundamentals_latest.csv —— 基本面缓存（最近 8 期）
    if jq_db_path.exists():
        conn = _ro(jq_db_path)
        try:
            rows = [dict(r) for r in conn.execute(
                "SELECT code, report_date, announce_date, eps, revenue,"
                " revenue_yoy, net_profit, net_profit_yoy, bps, roe,"
                " gross_profit_margin, debt_to_assets"
                " FROM fundamentals_q ORDER BY report_date DESC, code"
                " LIMIT 40000")]
            stats["fundamentals_latest"] = _write_csv(
                out / "fundamentals_latest.csv", rows)
        finally:
            conn.close()

    (out / "README.md").write_text(
        README.format(runs_limit=runs_limit,
                      generated_at=datetime.now().isoformat(timespec="seconds")),
        encoding="utf-8")
    return stats


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", default=str(_DEFAULT_OUT),
                    help=f"输出目录（默认 {_DEFAULT_OUT}）")
    ap.add_argument("--runs-limit", type=int, default=5000,
                    help="batch_runs.csv 最多导出条数（默认 5000）")
    args = ap.parse_args()
    stats = export(Path(args.out).expanduser(), args.runs_limit)
    total = sum(stats.values())
    print(f"导出完成 → {args.out}（{total} 行）")
    for k, v in stats.items():
        print(f"  {k}: {v}")
    return 0


if __name__ == "__main__":
    sys.exit(main())