# -*- coding: utf-8 -*-
"""paper 账户 → 策略源码解析（统一 id 优先，旧 strategy_id 兼容）。

batch_strategy 登记行在执行期物化为聚宽包装：
- jq_sources/jq_<ref_id>.txt：语料/生效版本原文（import_jq_source 落盘）
- strategies/jq_<ref_id>.py：包装体（generate_wrapper，含 load_jq_strategy
  标记），replay_account 按 strategies/<account.strategy_id>.py 定位，
  engine 按代码内容标记分流到 rqalpha 子进程重放。

物化幂等：源文本与现有 txt 不一致（或缺失/包装体缺失/读取异常）才重写——
跟踪语料文件与 active_version（AI 修复版本）演进；源未变时零写入。

登记表读取走只读连接（get_db_connection + init_registry，不触发
sync_registry 全量扫描；完整 schema 由 batch 侧启动初始化保证）——
与 service.create_account 同一原则；sqlite 锁超时等 OperationalError
规范化为 LookupError，保住「engine 加载失败必留 paper_runs 记录」契约。
"""
from __future__ import annotations

BATCH_WRAPPER_PREFIX = "jq_"


def batch_wrapper_stem(row: dict) -> str:
    """batch 登记行 → paper strategy_id（jq_<ref_id>，ref_id 为 batch 行 id）。

    runner._validate_strategy_id 允许 [A-Za-z0-9._-]，uuid hex + 前缀合法。
    """
    return f"{BATCH_WRAPPER_PREFIX}{row['ref_id']}"


def load_code_for_account(account: dict, db_config_dict: dict | None = None) -> str:
    """账户 dict → 策略源码文本。

    strategy_uuid 存在：走登记表解析——batch_strategy 返回物化包装体
    （含 JQ_MARKER，engine 分流据此走 jq_replay）；workspace_file 返回
    工作台文件内容。否则回退旧语义（load_strategy(strategy_id)）。
    解析失败统一抛 LookupError（resolve_source 契约）。

    db_config_dict：无 Flask 上下文的子进程（盘中 runner）传入经凭据注入
    通道序列化的 batch 库连接参数；不给则沿用 Flask 上下文解析。
    """
    strategy_uuid = str(account.get("strategy_uuid") or "").strip()
    if strategy_uuid:
        from app.database import get_db_connection
        from app.batch.registry import get_by_id, init_registry, resolve_source
        try:
            with get_db_connection(db_name="batch",
                                   config_dict=db_config_dict) as db:
                init_registry(db)
                row = get_by_id(db, strategy_uuid)
                if row is None:
                    raise LookupError(f"策略不存在: {strategy_uuid}")
                if row["ref_type"] == "batch_strategy":
                    return materialize_batch_wrapper(db, row)
                return resolve_source(db, strategy_uuid)["code"]
        except Exception as exc:
            # sqlite 锁超时/缺表等 OperationalError → LookupError：
            # engine 加载点按 LookupError 契约捕获，必留 paper_runs 失败记录
            # （类名判断兼容 sqlite3/pymysql 两套驱动，同 registry 先例）
            if type(exc).__name__ == "OperationalError":
                raise LookupError(
                    f"登记表读取失败: {strategy_uuid}: {exc}") from exc
            raise
    from app.backtest.services.runner import load_strategy
    return load_strategy(account["strategy_id"])


def engine_for_account(account: dict,
                       db_config_dict: dict | None = None) -> str:
    strategy_uuid = str(account.get("strategy_uuid") or "").strip()
    if strategy_uuid:
        from app.database import get_db_connection
        from app.batch.registry import get_by_id, init_registry
        try:
            with get_db_connection(db_name="batch",
                                   config_dict=db_config_dict) as db:
                init_registry(db)
                row = get_by_id(db, strategy_uuid)
                if row:
                    return row["engine"]
        except Exception as exc:
            if type(exc).__name__ == "OperationalError":
                raise LookupError(
                    f"登记表读取失败: {strategy_uuid}: {exc}") from exc
            raise
    return "rqalpha"


def load_runtime_source_for_account(
        account: dict,
        db_config_dict: dict | None = None) -> tuple[str, str]:
    """盘中驱动运行时源码 → (source_name, source_text)。

    与 load_code_for_account 的差别：batch 登记行不物化聚宽包装体，
    直接取**聚宽原始源码**（_batch_active_source）——jq_compat.JQRuntime
    吃原始源码；workspace 行/旧 strategy_id 与 load_code_for_account 同。

    db_config_dict：盘中 runner 子进程传入的 batch 库连接参数（见
    load_code_for_account）；不给则沿用 Flask 上下文解析。
    """
    strategy_uuid = str(account.get("strategy_uuid") or "").strip()
    if strategy_uuid:
        from app.database import get_db_connection
        from app.batch.registry import get_by_id, init_registry, resolve_source
        try:
            with get_db_connection(db_name="batch",
                                   config_dict=db_config_dict) as db:
                init_registry(db)
                row = get_by_id(db, strategy_uuid)
                if row is None:
                    raise LookupError(f"策略不存在: {strategy_uuid}")
                if row["ref_type"] == "batch_strategy":
                    _, text = _batch_active_source(db, str(row["ref_id"]))
                    return batch_wrapper_stem(row), text
                return strategy_uuid, resolve_source(db, strategy_uuid)["code"]
        except Exception as exc:
            if type(exc).__name__ == "OperationalError":
                raise LookupError(
                    f"登记表读取失败: {strategy_uuid}: {exc}") from exc
            raise
    legacy_id = account.get("strategy_id") or "strategy"
    return str(legacy_id), load_code_for_account(account)


def materialize_batch_wrapper(db, row: dict) -> str:
    """batch 登记行 → 幂等物化聚宽包装，返回包装体代码（含 JQ_MARKER）。

    db 为已打开的 batch 连接（调用方负责 schema）；row 为登记表行
    （get_by_id 结果）。源解析镜像 registry.resolve_source 的 batch 分支
    契约（active_version>0 → strategy_versions 版本文件，否则语料原文件；
    失败统一 LookupError），但额外返回源路径——import_jq_source 需要它
    写 jq_sources txt。文本比对两侧统一用 read_source_text_compat 解码
    （import_jq_source 落盘同款）：read_source_text（gbk）与 compat
    （gb18030）对 GBK 语料可能解码不一致，混用会导致每次加载都重写。
    """
    from pathlib import Path

    from flask import current_app
    from app.paper.jq_replay import (JQ_SOURCES_SUBDIR, import_jq_source,
                                     read_source_text_compat)

    ref_id = str(row["ref_id"])
    source_path, text = _batch_active_source(db, ref_id)
    stem = batch_wrapper_stem(row)

    base = Path(current_app.config["BACKTEST_BASE_DIR"]).expanduser()
    txt_path = base / "strategies" / JQ_SOURCES_SUBDIR / f"{stem}.txt"
    wrapper_path = base / "strategies" / f"{stem}.py"
    if txt_path.is_file() and wrapper_path.is_file():
        try:
            if txt_path.read_text(encoding="utf-8") == text:
                # 幂等：源未变 → txt/包装体都不重写（包装体含生成时间戳，
                # 重写必产生内容抖动）
                return wrapper_path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            pass  # txt/包装体读取异常 → 视为不一致 → 重物化（自修复）

    wrapper = import_jq_source(str(source_path), stem,
                               display_name=str(row.get("name") or ""))
    return wrapper.read_text(encoding="utf-8")


def _batch_active_source(db, ref_id: str) -> tuple[Path, str]:
    """batch 策略生效源（路径, 文本）——镜像 registry._load_batch_source
    语义（active_version>0 → 版本文件，否则语料原文件；LookupError 契约）。
    解码链保留 compat（与 import_jq_source 落盘同款，保证幂等比对对称）。
    """
    from pathlib import Path

    from app.paper.jq_replay import read_source_text_compat

    row = db.fetchone(
        "SELECT source_path, active_version FROM batch_strategies WHERE id = ?",
        (ref_id,))
    if not row:
        raise LookupError(f"扫描策略不存在: {ref_id}")
    path = Path(str(row["source_path"]))
    version = int(row["active_version"] or 0)
    if version > 0:
        ver = db.fetchone(
            "SELECT source_path FROM strategy_versions"
            " WHERE strategy_id = ? AND version = ?", (ref_id, version))
        if ver:
            path = Path(str(ver["source_path"]))
    try:
        return path, read_source_text_compat(path)
    except OSError as exc:
        raise LookupError(f"扫描策略源码不可用: {path}: {exc}") from exc