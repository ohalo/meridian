# -*- coding: utf-8 -*-
"""批量回测 job 产物生成：strategy.py 包装 + config.yml。

job 目录布局与现有回测任务体系一致（runs/<date>/<job_id>/），并写
runs_index/<job_id>.json + status.json + job_meta.json，使现有
GET /api/backtest/jobs/<id>/result 与前端 BacktestResult 详情页直接可用。
"""
from __future__ import annotations

import json
import textwrap
from datetime import datetime, timezone
from pathlib import Path

# benchmark 白名单取自全仓规范定义（app.backtest.services.runner）：批量链
# 的 benchmark 来自语料静态扫描 features（用户可控）且被裸插进 config.yml，
# generate_config 生成处兜底断言，越界即报错不生成
from app.backtest.services.runner import BENCHMARK_PATTERN
from app.batch.recorder_bootstrap import BQ_RECORDER_SNIPPET

_WRAPPER_TEMPLATE = textwrap.dedent('''\
    # -*- coding: utf-8 -*-
    """自动生成：聚宽策略 → rqalpha 包装（批量回测）。

    原始策略文件：{source_name}
    生成时间：{generated_at}
    """
    import atexit
    import os
    import sys

    _root = os.environ.get("BACKTEST_APP_ROOT", "")
    if _root and _root not in sys.path:
        sys.path.insert(0, _root)

    from app.batch.jq_compat import load_jq_strategy

    _job_dir = r"{job_dir}"
    _ns = load_jq_strategy(os.path.join(_job_dir, "{source_filename}"))

    init = _ns["init"]
    handle_bar = _ns["handle_bar"]

    # 计划 C T2：日终持仓快照 → 本 run 的 job 目录 positions.json。
    # 落点用 cwd 而非烘焙的 _job_dir：镜像包装（paper jq_replay 以
    # sources_dir 生成、批跑 direct_source 直通执行）的 _job_dir 是共享
    # 源目录——按 _job_dir 写会令本 run 拿不到文件且越界竞写共享目录；
    # 全部执行路径（batch runner / jq_replay / 工作台 job）子进程均
    # cwd=job_dir。atexit 在正常结束与策略异常（解释器展开退场）两条
    # 路径都会执行，等价 finally 语义；超时 SIGKILL 不执行——runner 把
    # 文件缺失按 [] 处理（无持仓），不影响失败路径判定。
    _runtime = _ns["runtime"]

    def _dump_positions():
        import json as _json
        try:
            rows = _runtime.position_rows()
        except Exception:  # noqa: BLE001
            rows = []
        try:
            with open(os.path.join(os.getcwd(), "positions.json"), "w",
                      encoding="utf-8") as f:
                _json.dump(rows, f, ensure_ascii=False)
        except OSError:
            pass

    atexit.register(_dump_positions)
''')


def generate_wrapper(job_dir: Path, source_filename: str,
                     source_name: str = "") -> str:
    """生成 strategy.py 内容（job 目录内绝对路径字面量——rqalpha 加载时
    __file__ 解析不可靠，不能用相对路径定位原始策略文件）。"""
    return _WRAPPER_TEMPLATE.format(
        source_name=source_name or source_filename,
        generated_at=datetime.now().isoformat(timespec="seconds"),
        job_dir=str(job_dir).replace("\\", "\\\\"),
        source_filename=source_filename,
    )


def generate_strategy_py(source_text: str, engine: str) -> str:
    """直通（direct_source）strategy.py 内容。

    engine=rqalpha（原生策略直通、不经 jq_compat）：原文尾部追加持仓
    recorder 引导段（计划 C T3，env BQ_POSITIONS_OUT 门控，批跑 runner
    注入）。其余引擎原样返回——jq 镜像包装体（engine=jq 也走直通）的
    持仓落盘由 T2 模板自带 atexit 完成，不得二次包装。workbench 不经
    本函数（其 strategy.py 为用户原文），零影响。
    """
    if engine != "rqalpha":
        return source_text
    return source_text.rstrip("\n") + "\n\n" + BQ_RECORDER_SNIPPET


def generate_config(*, start_date: str, end_date: str, cash: float,
                    benchmark: str, bundle_path: str, output_file: str,
                    commission_mapping: dict | None = None) -> str:
    """构建 rqalpha config.yml 文本。

    commission_mapping（来自 static_scan.commission_mapping，仅 stock 类型）：
    stock_commission_multiplier / tax_multiplier / stock_min_commission。

    benchmark 越界（含换行/引号/超长等 YAML 注入面）时抛 ValueError，
    不生成 config——错误消息不回显原始值。
    """
    if not BENCHMARK_PATTERN.match(str(benchmark or "")):
        raise ValueError(
            "benchmark 非法：仅允许 [0-9A-Za-z._-]，长度 1-16")
    bundle_path = str(Path(bundle_path).resolve()).replace("\\", "/")
    output_file = str(Path(output_file).resolve()).replace("\\", "/")
    progress_path = (Path(output_file).parent / "progress.json").as_posix()

    # 显式行拼接（不用 textwrap.dedent：多行插值块会破坏公共缩进计算）
    lines = [
        "version: 0.1.6",
        "whitelist: [base, extra, validator, mod]",
        "",
        "base:",
        f"  start_date: {start_date}",
        f"  end_date: {end_date}",
        "  frequency: 1d",
        f"  data_bundle_path: {bundle_path}",
        "  accounts:",
        f"    STOCK: {cash}",
        "    FUTURE: 0",
        "",
        "mod:",
    ]
    if commission_mapping:
        lines.append("  sys_transaction_cost:")
        lines.extend(f"    {key}: {value}"
                     for key, value in commission_mapping.items())
    lines.extend([
        "  sys_analyser:",
        "    enabled: true",
        f"    benchmark: {benchmark}",
        "    plot: false",
        f"    output_file: {output_file}",
        "  sys_progress:",
        "    enabled: true",
        f"    output_file: {progress_path}",
        "",
    ])
    return "\n".join(lines)


def write_job_artifacts(job_dir: Path, *, job_id: str, strategy_label: str,
                        start_date: str, end_date: str, cash: float,
                        benchmark: str) -> None:
    """写 status.json / job_meta.json（与现有任务体系格式一致）。"""
    now = datetime.now(timezone.utc).astimezone().isoformat()
    meta = {
        "strategy_id": strategy_label,
        "start_date": start_date,
        "end_date": end_date,
        "cash": cash,
        "benchmark": benchmark,
        "frequency": "1d",
        "code_sha256": "",
        "created_at": now,
        "source": "batch/jq_corpus",
    }
    (job_dir / "job_meta.json").write_text(
        json.dumps(meta, ensure_ascii=False), encoding="utf-8")


def write_status(job_dir: Path, status: str, error: dict | None = None) -> None:
    """status.json：{status, error, updated_at}（VALID_JOB_STATUSES 之一）。"""
    now = datetime.now(timezone.utc).astimezone().isoformat()
    payload = {"status": status, "error": error, "updated_at": now}
    (job_dir / "status.json").write_text(
        json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def write_runs_index(index_dir: Path, job_dir: Path, *, job_id: str,
                     strategy_label: str, status: str, error: dict | None,
                     params: dict) -> None:
    """runs_index/<job_id>.json（与现有格式一致，详情页 locate_job_dir 依赖）。"""
    now = datetime.now(timezone.utc).astimezone().isoformat()
    payload = {
        "job_id": job_id,
        "job_dir": str(job_dir),
        "updated_at": now,
        "status": status,
        "error": error,
        "strategy_id": strategy_label,
        "created_at": params.pop("_created_at", now),
        "params": params,
    }
    index_dir.mkdir(parents=True, exist_ok=True)
    (index_dir / f"{job_id}.json").write_text(
        json.dumps(payload, ensure_ascii=False), encoding="utf-8")