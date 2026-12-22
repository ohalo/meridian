# -*- coding: utf-8 -*-
"""运行卡片（计划 D T2）：meridian 版运行可复现性摘要。

分两层（设计红线）：
- ``build_run_card``：**纯函数**（fixture 无 I/O）——分组组装 + 降级
  （缺数据 → 组内 null/空数组 + note，绝不抛）；出段过
  ``attribution._json_finite``。
- ``collect_card_input`` / ``build_card``：服务层组装——DB 读取
  （batch_runs/paper_accounts/strategies 登记表/strategy_versions）与
  文件 sha 现算在这里完成后传入纯函数。

卡片分组（计划口径）::

    {
      "run": {source, status, period, benchmark, cash, run_seconds},
      "strategy": {name, engine, origin},        # 登记表缺失 → null+note
      "reproducibility": {strategy_sha256, bundle},  # sha 缺失 → null+note
      "warnings": [str],                          # 扫描/近似/失败记录
      "artifacts": [str],                         # extracted.json 顶层键名
    }

warnings 来源（按源）：
- batch：``batch_strategies.reasons``（JSON 数组，扫描不支持项）+
  ``features.strip_warning``（文章头尾剥离记录——features 现有键为
  benchmark/order_cost/imports/schedules/data_apis/code_lines/
  strip_warning/_sha256，无独立「未支持 API」键，不支持记录实际落
  reasons 列）+ failed run 的 error_message；坏 JSON 行跳过不崩。
- paper：price_mode 近似项固定文案（措辞对照 docs/paper-trading.md
  撮合规则表：收盘价「与日线回测撮合语义一致」/ 开盘价「接近原 QMT
  策略 09:30 开盘撮合」）。
- job：无独立扫描记录 → 空（failed 时挂 status.json error——dict 取
  message 键，非 dict/缺 message 回退 str，见 _collect_job）。

sha256 口径：``strategy_versions`` 命中（active_version>0）取行 sha256
列；否则 workspace/语料源文件现算 ``hashlib.sha256``（job 源优先取
job_meta.code_sha256，空则回退 workspace 文件现算）。
"""
from __future__ import annotations

import hashlib
import json
import logging
from pathlib import Path

from app.report.attribution import _json_finite
from app.report.sources import (_db_kwargs, _is_missing_table_error,
                                _load_json_dict)

logger = logging.getLogger(__name__)

#: 行情 bundle 口径（rqalpha 月度数据包；三源统一文案）
BUNDLE_LABEL = "月度包（见数据管理）"
#: paper 撮合价近似固定文案（docs/paper-trading.md 撮合规则表同式）
_PAPER_WARNING_CLOSE = "模拟成交价为当日收盘价（与日线回测撮合语义一致，非实盘实时价）"
_PAPER_WARNING_OPEN = "模拟成交价为当日开盘价（接近原 QMT 策略 09:30 开盘撮合）"
#: 降级占位文案
_STRATEGY_DEGRADE_NOTE = "登记表无此策略条目（解除登记或语料行缺失）"
_SHA_DEGRADE_NOTE = "策略源码哈希不可用（未登记或源码文件缺失）"


# ---------------------------------------------------------------------------
# 纯函数层（无 I/O）
# ---------------------------------------------------------------------------

def build_run_card(source: str, run: dict, registry_row: dict | None,
                   source_sha256: str | None, warnings: list,
                   artifacts: list | None = None) -> dict:
    """组装运行卡片。全部输入为已就绪数据（服务层组装后传入）。

    缺数据不抛：registry_row 缺失 → strategy 组 null+note；
    source_sha256 缺失 → reproducibility 组 note；出段过 _json_finite。
    """
    run = run if isinstance(run, dict) else {}
    start = run.get("start_date")
    end = run.get("end_date")
    if isinstance(registry_row, dict) and registry_row:
        strategy = {"name": registry_row.get("name"),
                    "engine": registry_row.get("engine"),
                    "origin": registry_row.get("source")}
    else:
        strategy = {"name": None, "engine": None, "origin": None,
                    "note": _STRATEGY_DEGRADE_NOTE}
    sha = source_sha256 if isinstance(source_sha256, str) and source_sha256 \
        else None
    reproducibility = {"strategy_sha256": sha, "bundle": BUNDLE_LABEL}
    if sha is None:
        reproducibility["note"] = _SHA_DEGRADE_NOTE
    card = {
        "run": {"source": source, "status": run.get("status"),
                "period": [start, end],
                "benchmark": run.get("benchmark") or None,
                "cash": run.get("cash"),
                "run_seconds": run.get("run_seconds")},
        "strategy": strategy,
        "reproducibility": reproducibility,
        "warnings": [str(w) for w in (warnings or []) if w],
        "artifacts": [str(a) for a in (artifacts or [])],
    }
    return _json_finite(card)


def _scan_warnings(reasons_raw, features_raw) -> list:
    """batch_strategies.reasons/features → warnings 列表。

    reasons：JSON 数组（扫描不支持项文案）；features：strip_warning
    为真时补文章头尾记录。任一侧坏 JSON/类型不符 → 该侧跳过不崩
    （审查红线「坏行跳过」）。输入也接受已解析的 list/dict。
    """
    out: list[str] = []
    reasons = reasons_raw
    if isinstance(reasons, str):
        try:
            reasons = json.loads(reasons)
        except ValueError:
            reasons = None
    if isinstance(reasons, list):
        out.extend(str(r) for r in reasons if isinstance(r, str) and r)
    features = features_raw
    if isinstance(features, str):
        try:
            features = json.loads(features)
        except ValueError:
            features = None
    if isinstance(features, dict) and features.get("strip_warning"):
        out.append("策略源码含文章头尾（扫描前已剥离）")
    return out


#: _first_line 单行摘要字符上限（内容截到此字数；超限追加「…」，
#: 标记本身不计入上限——warnings 是单行摘要位，长文留库/日志）
_FIRST_LINE_MAX_CHARS = 200


def _first_line(text) -> str:
    """失败信息截断规则（审查修批）：多行 traceback → 仅首行 + 「…」；
    单行内容超 _FIRST_LINE_MAX_CHARS → 前 N 字 + 「…」（恰上限不动）。

    卡片 warnings 是单行摘要位——完整 traceback 留在 batch_runs
    .error_message 列 / status.json / 服务端日志，此处只保可读性。
    """
    s = str(text or "").strip()
    lines = s.splitlines()
    first = lines[0] if lines else ""
    truncated = len(lines) > 1
    if len(first) > _FIRST_LINE_MAX_CHARS:
        first = first[:_FIRST_LINE_MAX_CHARS]
        truncated = True
    return first + "…" if truncated else first


def sha256_file(path: Path) -> str | None:
    """源文件字节级 sha256；不可读 → None（降级信号，不抛）。"""
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except OSError:
        return None


# ---------------------------------------------------------------------------
# 服务层组装（DB/文件读取；仅 LookupError 外抛）
# ---------------------------------------------------------------------------

def _safe_fetch(db, sql: str, params: tuple, *, missing=None,
                lookup_msg: str | None = None):
    """单行查询 + 「表不存在」定向收敛（sources._is_missing_table_error 先例）。

    - ``lookup_msg`` 给定 → 表缺失即记录不可能存在，收敛 LookupError
      （404 契约，不留裸 500）；
    - 否则返回 ``missing`` 默认值（辅助表缺失 → 组内降级）。
    """
    try:
        return db.fetchone(sql, params)
    except Exception as exc:  # noqa: BLE001 —— 定向收敛，未命中原样重抛
        if _is_missing_table_error(exc):
            if lookup_msg is not None:
                raise LookupError(lookup_msg) from exc
            return missing
        raise


def _strategies_dir() -> Path:
    from app.backtest.services.runner import _storage_dirs
    return _storage_dirs()["strategies"]


def _strategy_sha256(db, registry_row: dict | None,
                     batch_row: dict | None = None) -> str | None:
    """登记表行 → 策略源码 sha256。

    - workspace_file：strategies/<ref_id>.py 现算；
    - batch_strategy：active_version>0 → strategy_versions.sha256 列取行；
      否则生效源文件（版本文件优先，回退语料原文件）现算。
    """
    if not registry_row:
        return None
    if registry_row.get("ref_type") == "workspace_file":
        return sha256_file(_strategies_dir() / f"{registry_row['ref_id']}.py")
    if batch_row is None:
        batch_row = _safe_fetch(
            db, "SELECT id, source_path, active_version FROM batch_strategies"
            " WHERE id = ?", (registry_row.get("ref_id"),))
    batch_row = dict(batch_row) if batch_row else None
    if not batch_row:
        return None
    version = int(batch_row.get("active_version") or 0)
    if version > 0:
        ver = _safe_fetch(
            db, "SELECT sha256 FROM strategy_versions"
            " WHERE strategy_id = ? AND version = ?",
            (batch_row["id"], version))
        if ver and ver.get("sha256"):
            return str(ver["sha256"])
    try:
        from app.batch.versions import effective_source_path
        return sha256_file(effective_source_path(db, batch_row))
    except (OSError, KeyError, ValueError):
        return sha256_file(batch_row.get("source_path"))
    except Exception as exc:  # noqa: BLE001 —— 定向收敛，未命中原样重抛
        # 审查修批：strategy_versions 表缺失（引入版本库后未重启的旧库）时
        # effective_source_path 内部裸 fetchone 抛 sqlite3.OperationalError
        # （非 OSError 子类）会逃出上面分支 → 端点裸 500。同式收敛到语料
        # 原文件现算路径（sources._is_missing_table_error 先例）。
        if _is_missing_table_error(exc):
            return sha256_file(batch_row.get("source_path"))
        raise


def _extracted_artifacts(run_dir) -> list:
    """run_dir/extracted.json 顶层键名列表（缺失/坏 JSON → 空）。"""
    if not run_dir:
        return []
    data = _load_json_dict(Path(str(run_dir)) / "extracted.json")
    return sorted(data.keys()) if data else []


def _collect_batch(obj_id: str, db_config_dict: dict | None) -> dict:
    from app.batch.db import get_batch_db_path
    from app.database import get_db_connection
    with get_db_connection(
            **_db_kwargs(db_config_dict, "batch", get_batch_db_path)) as db:
        # 库未初始化（表缺失）= 记录不可能存在 → 同式 404 契约
        row = _safe_fetch(db, "SELECT * FROM batch_runs WHERE id = ?",
                          (obj_id,), lookup_msg=f"batch run 不存在: {obj_id}")
        if not row:
            raise LookupError(f"batch run 不存在: {obj_id}")
        row = dict(row)
        strategy_id = row.get("strategy_id")
        batch_row = None
        registry_row = None
        if strategy_id:
            batch_row = _safe_fetch(
                db, "SELECT id, name, source_path, active_version, reasons,"
                " features FROM batch_strategies WHERE id = ?",
                (strategy_id,))
            registry_row = _safe_fetch(
                db, "SELECT * FROM strategies WHERE ref_type ="
                " 'batch_strategy' AND ref_id = ?", (strategy_id,))
            registry_row = dict(registry_row) if registry_row else None
        source_sha256 = _strategy_sha256(db, registry_row, batch_row)
    warnings = _scan_warnings(
        (batch_row or {}).get("reasons"), (batch_row or {}).get("features"))
    if row.get("status") == "failed" and row.get("error_message"):
        warnings.append(f"运行失败：{_first_line(row['error_message'])}")
    return {
        "run": {"status": row.get("status"),
                "start_date": row.get("start_date"),
                "end_date": row.get("end_date"),
                "benchmark": row.get("benchmark"),
                "cash": row.get("cash"),
                "run_seconds": row.get("run_seconds"),
                "strategy_id": strategy_id,
                "error_message": row.get("error_message")},
        "registry_row": registry_row,
        "source_sha256": source_sha256,
        "warnings": warnings,
        "artifacts": _extracted_artifacts(row.get("run_dir")),
    }


def _collect_job(obj_id: str) -> dict:
    from app.backtest.services.runner import locate_job_dir
    # 与 sources._resolve_job 同式：不可解析/不存在 → LookupError 单一契约
    try:
        job_dir = locate_job_dir(obj_id)
    except ValueError as exc:
        raise LookupError(
            f"回测 job 不可解析（存储根目录未配置）: {obj_id}") from exc
    if job_dir is None:
        raise LookupError(f"回测 job 不存在: {obj_id}")
    meta = _load_json_dict(job_dir / "job_meta.json") or {}
    status_payload = _load_json_dict(job_dir / "status.json") or {}
    registry_row = None
    source_sha256 = None
    strategy_id = meta.get("strategy_id")
    from app.batch.db import get_batch_db_path
    from app.database import get_db_connection
    with get_db_connection(
            **_db_kwargs(None, "batch", get_batch_db_path)) as db:
        if strategy_id:
            # batch 库未初始化（strategies 表缺失）→ 登记表降级，不 fail
            registry_row = _safe_fetch(
                db, "SELECT * FROM strategies WHERE ref_type ="
                " 'workspace_file' AND ref_id = ?", (strategy_id,))
            registry_row = dict(registry_row) if registry_row else None
        source_sha256 = _strategy_sha256(db, registry_row)
    # job_meta.code_sha256 优先（提交时刻快照）；空 → 文件现算回退
    # （登记表行缺失也按 workspace stem 直取 strategies/<id>.py）
    meta_sha = str(meta.get("code_sha256") or "").strip()
    if meta_sha:
        source_sha256 = meta_sha
    elif not source_sha256 and strategy_id:
        source_sha256 = sha256_file(
            _strategies_dir() / f"{strategy_id}.py")
    warnings: list[str] = []
    error = status_payload.get("error")
    if status_payload.get("status") not in ("FINISHED", "SUCCESS", None) \
            and error:
        # status.json error 为结构化 dict（write_status 写 {code, message}）
        # → 取 message 键：str() 直用会把整个 repr 塞进卡片（审查修批）。
        # message 缺失/为空或非 dict（legacy 字符串形态）→ 回退现有 str
        # 行为；截断统一走 _first_line。
        err_text = error.get("message") if isinstance(error, dict) else None
        if not err_text:
            err_text = error
        warnings.append(f"运行失败：{_first_line(err_text)}")
    return {
        "run": {"status": status_payload.get("status"),
                "start_date": meta.get("start_date"),
                "end_date": meta.get("end_date"),
                "benchmark": meta.get("benchmark"),
                "cash": meta.get("cash"),
                "run_seconds": None,
                "strategy_id": strategy_id,
                "error_message": error},
        "registry_row": registry_row,
        "source_sha256": source_sha256,
        "warnings": warnings,
        "artifacts": _extracted_artifacts(job_dir),
    }


def _collect_paper(obj_id: str, db_config_dict: dict | None) -> dict:
    from app.database import get_db_connection
    from app.paper.db import get_paper_db_path
    with get_db_connection(
            **_db_kwargs(db_config_dict, "paper", get_paper_db_path)) as db:
        acct = _safe_fetch(db, "SELECT * FROM paper_accounts WHERE id = ?",
                           (obj_id,), lookup_msg=f"paper 账户不存在: {obj_id}")
        if not acct:
            raise LookupError(f"paper 账户不存在: {obj_id}")
        acct = dict(acct)
        latest = _safe_fetch(
            db, "SELECT cash FROM paper_equity WHERE account_id = ?"
            " ORDER BY trade_date DESC LIMIT 1", (obj_id,))
    registry_row = None
    source_sha256 = None
    strategy_uuid = acct.get("strategy_uuid")
    if strategy_uuid:
        from app.batch.db import get_batch_db_path
        with get_db_connection(
                **_db_kwargs(db_config_dict, "batch", get_batch_db_path)) as db:
            registry_row = _safe_fetch(
                db, "SELECT * FROM strategies WHERE id = ?", (strategy_uuid,))
            registry_row = dict(registry_row) if registry_row else None
            source_sha256 = _strategy_sha256(db, registry_row)
    price_mode = str(acct.get("price_mode") or "close").strip().lower()
    warnings = [_PAPER_WARNING_OPEN if price_mode == "open"
                else _PAPER_WARNING_CLOSE]
    return {
        "run": {"status": acct.get("status"),
                "start_date": acct.get("start_date"),
                "end_date": acct.get("last_trade_date"),
                "benchmark": acct.get("benchmark"),
                "cash": (latest or {}).get("cash", acct.get("cash")),
                "run_seconds": None,
                "strategy_id": strategy_uuid,
                "error_message": None},
        "registry_row": registry_row,
        "source_sha256": source_sha256,
        "warnings": warnings,
        "artifacts": [],
    }


def collect_card_input(source: str, obj_id: str,
                       db_config_dict: dict | None = None) -> dict:
    """按源组装 build_run_card 的全部入参（DB/文件读取在此层）。

    返回 {run, registry_row, source_sha256, warnings, artifacts}；
    未知 source / 记录不存在 → LookupError（兄弟段单一契约）。
    """
    if source == "batch":
        return _collect_batch(str(obj_id), db_config_dict)
    if source == "job":
        return _collect_job(str(obj_id))
    if source == "paper":
        return _collect_paper(str(obj_id), db_config_dict)
    raise LookupError(f"未知报告源: {source}")


def build_card(source: str, obj_id: str,
               db_config_dict: dict | None = None) -> dict:
    """collect + 纯函数组装（端点入口）。"""
    inputs = collect_card_input(source, str(obj_id),
                                db_config_dict=db_config_dict)
    return build_run_card(source, inputs["run"], inputs["registry_row"],
                          inputs["source_sha256"], inputs["warnings"],
                          artifacts=inputs["artifacts"])