# -*- coding: utf-8 -*-
"""EngineAdapter 注册表（统一策略子系统规格 2026-12-19 §0，方案 A · 多引擎）。

把 RQAlpha 工作台链与聚宽语料链的隐式引擎分支收敛为显式适配器协议：
引擎是策略的属性（登记表 strategies.engine）与适配器键，端点/前端禁止
出现 ``engine ==`` 字面量分支，只许查 REGISTRY 分发 / capabilities /
param_schema。

**包裹既有链，不重写执行逻辑**（规格红线）：
- rqalpha：save/load=`backtest.services.runner.save_strategy/load_strategy`；
  compile=`runner.compile_strategy_debug`（现 worker 沙箱）；run=直通
  `api/backtest_api.api_run_backtest` 视图（嵌套 request context 直调——
  指纹去重/幂等窗/job 链产物/可取消语义全部由旧端点承担，本层只做回执
  整形与错误语义转换，零逻辑复制）。
- jq：resolve=`batch.registry.resolve_source/_load_batch_source`；
  save=`batch.versions.apply_strategy_fix(author='user')`（复用 AI 修复
  闭环，版本链 append-only 天然留痕）；compile=同 worker + jqdata 假
  依赖剔除（见 JqCorpusAdapter.compile_check 注释）；run=
  `batch.service.BatchService.start_batch(strategy_ids=[uuid])` 单策略
  子集（批量互斥 BatchServiceError → 409 原样透传）。

QMT 扩展位（记档不实现——规格 §0/§4 验收项）：新引擎 = ①本文件新增一个
EngineAdapter 子类（实现七方法协议）②模块尾部 ``register(...)`` 一行。
端点层（strategies_api）零改动——所需改动 ≤1 文件（注册表与适配器本体
同文件）。

镜像行红线（规格红线①，T1 落点）：paper 物化镜像 ``jq_<hex>`` 行禁
编辑/禁运行（用户改动会被 paper 重物化覆盖，paper/strategy_source.py
materialize_batch_wrapper）——判定函数 is_paper_mirror_row 供 code/run
端点 403 拦截，HEAD 实查依据见该函数注释。
"""
from __future__ import annotations

import logging
import re
import time
from datetime import datetime

_logger = logging.getLogger(__name__)


class RunSubmitError(RuntimeError):
    """submit_run 拒绝（自带 HTTP 语义状态码）——端点层转 _error(status, msg)。

    两个适配器把各自链路的既有错误契约（backtest run 端点的 4xx/409、
    batch 链的 BatchServiceError）统一收敛到本异常，端点层因此保持引擎
    无关（无 engine 分支、无链别异常处理）。
    """

    def __init__(self, status: int, message: str):
        self.status = int(status)
        self.message = str(message)
        super().__init__(self.message)


class EngineAdapter:
    """引擎适配器协议基类（规格 §0 七方法）。

    row = strategies 登记表行（dict：id/name/source/engine/ref_type/
    ref_id/classification/...）。workdir 参数为协议占位：现两链 compile
    均为自包含沙箱（compile_strategy_debug 自建 TemporaryDirectory），
    不需要外部工作目录；保留入参供未来引擎（如需要预置依赖目录的 QMT）。
    """

    engine: str = ""

    def resolve_code(self, row: dict) -> str:
        """生效源码（含 active_version 语义）。源码不可用抛 LookupError。"""
        raise NotImplementedError

    def save_code(self, row: dict, code: str, author: str = "user") -> dict:
        """保存代码。返回 {ok, ...}：workspace 分支带 engine_recheck；
        语料分支带 version（版本链 +1）。ValueError → 400、KeyError → 404
        由端点层映射。"""
        raise NotImplementedError

    def compile_check(self, code: str, workdir=None) -> dict:
        """编译检查。返回 {ok, stdout, stderr, diagnostics}。"""
        raise NotImplementedError

    def submit_run(self, row: dict, params: dict) -> dict:
        """提交运行。统一回执 {mode, job_id, report_path, progress_path,
        cancellable}；拒绝抛 RunSubmitError(status, message)。"""
        raise NotImplementedError

    def rename(self, row: dict, new_name: str) -> dict:
        """改名（仅工作台文件名域，三审 I2）。不支持改名的引擎不实现本
        方法——端点层以 capabilities.can_rename 门槛先行 403（jq 语料行），
        正常不会到达这里。"""
        raise NotImplementedError

    def param_schema(self) -> list:
        """前端运行参数表单元数据（零引擎字面量渲染）。list[dict]。"""
        raise NotImplementedError

    def capabilities(self, row: dict) -> dict:
        """能力元数据：{can_rename, can_cancel_run, can_delete,
        history_view, compile}。前端按钮/跳转全由此驱动。"""
        raise NotImplementedError


REGISTRY: dict = {}


def register(adapter: EngineAdapter) -> EngineAdapter:
    """幂等注册（重复注册同 engine 即覆盖——模块导入期各注册一次，天然幂等）。"""
    REGISTRY[adapter.engine] = adapter
    return adapter


def adapter_for(row: dict):
    """按登记表行分发适配器；engine 未注册（如未来 'qmt' 半成品值/脏数据）
    返回 None——端点层映射 500「引擎未注册」，绝不静默挑一个引擎跑。"""
    return REGISTRY.get(str((row or {}).get("engine") or ""))


def adapter_block(adapter: EngineAdapter, row: dict) -> dict:
    """GET /api/strategies/<uuid> 响应扩展块（规格 §1：只增键）。"""
    return {
        "engine": adapter.engine,
        "param_schema": adapter.param_schema(),
        "capabilities": adapter.capabilities(row),
    }


# ---------------------------------------------------------------------------
# 镜像行判定（规格红线①；2026-12-19 HEAD 实查记档）
# ---------------------------------------------------------------------------
# 判定依据（为何用 name 模式而非 features 标记）：
# - paper 物化 = strategies/jq_<ref_id>.py 包装体（paper/strategy_source.py
#   BATCH_WRAPPER_PREFIX="jq_" + batch_wrapper_stem），ref_id =
#   batch_strategies.id = uuid4().hex（batch/inventory.py scan_corpus
#   row_id 生成）→ 32 位小写 hex，故模式 ^jq_[0-9a-f]{32}$；
# - strategies 登记表**无 features 列**（features 在 batch_strategies 表），
#   「registry features 镜像标记」在 HEAD 不可用——name/ref_id 模式匹配是
#   唯一可靠判法；
# - 镜像行经 sync_registry 登记为 workspace_file（name=ref_id=文件 stem），
#   判定限定 ref_type=workspace_file：batch_strategy 行 ref_id 是 batch 行
#   id（纯 hex 无 jq_ 前缀）、name 是语料文件名，均不会误判。
_PAPER_MIRROR_RE = re.compile(r"^jq_[0-9a-f]{32}$")


def is_paper_mirror_row(row: dict) -> bool:
    """是否 paper 物化镜像行（code/run 端点须 403；改动会被 paper 重物化覆盖）。"""
    if not row or str(row.get("ref_type") or "") != "workspace_file":
        return False
    for key in ("ref_id", "name"):
        if _PAPER_MIRROR_RE.match(str(row.get(key) or "")):
            return True
    return False


def history_view_for(row: dict) -> str:
    """运行史视图目标（capabilities.history_view；规格 §5.4 收编切换）。

    - 非镜像行：统一运行史中心上下文模式 ``/backtest/history?strategy_id=
      <登记表 uuid>``——uuid 随行携带且改名稳定（stem 改名不漂移）；
      统一端点 strategy_id 双形归一（uuid/stem/别名）承接解析（§5.1）。
    - 镜像行例外：paper 物化镜像的 run 属语料身份（batch run 的
      strategy_id=语料 batch 行），维持旧视图 ``/batch/strategies/<ref_id>``
      ——与切换前逐字同值（「维持」= 不动，非新行为）。
    """
    if is_paper_mirror_row(row):
        return f"/batch/strategies/{row.get('ref_id')}"
    return f"/backtest/history?strategy_id={row.get('id')}"


# ---------------------------------------------------------------------------
# 共用件
# ---------------------------------------------------------------------------

# 统一 run 端点可透传给适配器的运行参数键（请求体白名单，端点层过滤）
RUN_PARAM_KEYS = ("start_date", "end_date", "cash", "benchmark", "frequency")

# 运行参数表单元数据（param_schema 返回值来源；副本下发防调用方改常量）。
# rqalpha 默认值对齐旧端点 _validate_run_request（backtest_api.py：
# cash=100000 / benchmark=000300.XSHG / frequency=1d）；frequency options
# 反映默认允许集（部署可用 BACKTEST_ALLOWED_FREQUENCIES 放宽，服务端校验
# 为准，表单仅提示）。
_RQALPHA_PARAM_SCHEMA = (
    {"name": "start_date", "label": "开始日期", "type": "date",
     "required": True},
    {"name": "end_date", "label": "结束日期", "type": "date",
     "required": True},
    {"name": "cash", "label": "初始资金", "type": "number",
     "required": False, "default": 100000},
    {"name": "benchmark", "label": "基准", "type": "string",
     "required": False, "default": "000300.XSHG"},
    {"name": "frequency", "label": "频率", "type": "string",
     "required": False, "default": "1d", "options": ["1d"]},
)

# jq 语料链仅 start/end/cash（规格 §0）：benchmark 由批量链从
# features.benchmark 自动取（batch/runner.py run_one），frequency 固定 1d；
# 空值 = 沿用 BATCH_START_DATE/BATCH_END_DATE/BATCH_CASH 配置默认
# （batch/service.py start_batch 回落语义）。
_JQ_PARAM_SCHEMA = (
    {"name": "start_date", "label": "开始日期", "type": "date",
     "required": False, "default": None, "hint": "空 = 沿用系统配置默认"},
    {"name": "end_date", "label": "结束日期", "type": "date",
     "required": False, "default": None, "hint": "空 = 沿用系统配置默认"},
    {"name": "cash", "label": "初始资金", "type": "number",
     "required": False, "default": None, "hint": "空 = 沿用系统配置默认（1000000）"},
)


def _compile_timeout_seconds() -> int:
    """编译超时（对齐 backtest_api._compile_timeout_seconds：config
    BACKTEST_COMPILE_TIMEOUT，缺省 10s）。无 Flask 上下文（脚本/测试直调）
    回落默认值。"""
    from flask import current_app, has_app_context
    raw = current_app.config.get("BACKTEST_COMPILE_TIMEOUT", 10) \
        if has_app_context() else 10
    try:
        return max(1, int(raw))
    except (TypeError, ValueError):
        return 10


def _save_workspace_code(row: dict, code: str) -> dict:
    """workspace 分支保存（两适配器共用）：save_strategy 落盘 +
    detect_engine 改判回写登记表（规格 §1 P1）。

    engine 改判（如 rqalpha 行粘贴了 jq 代码）时经 upsert_registry 回写
    strategies 表（source/classification 受 upsert 语义保护不改写），并以
    engine_recheck 回显。即使不显式回写，下一次 batch_transaction 的
    sync_registry 也会按文件重算 engine——显式回写保证本请求内即生效
    （响应与库状态一致），不依赖 sync 副作用时序。
    """
    from app.backtest.services.runner import save_strategy
    from app.batch.db import batch_transaction
    from app.batch.registry import detect_engine, upsert_registry

    save_strategy(row["ref_id"], code)  # ValueError → 端点层 400
    new_engine = detect_engine(code)
    changed = new_engine != row.get("engine")
    if changed:
        with batch_transaction() as db:
            upsert_registry(
                db, name=row["name"], source=row["source"],
                engine=new_engine, ref_type=row["ref_type"],
                ref_id=row["ref_id"],
                classification=row.get("classification") or "runnable")
        _logger.info("engine recheck reclassified strategy %s: %s -> %s",
                     row.get("id"), row.get("engine"), new_engine)
    return {"ok": True,
            "engine_recheck": {"engine": new_engine, "changed": bool(changed)}}


# 批量链 run 行限时等待（JqCorpusAdapter.submit_run）：job_id/run_id 由后台
# worker 的 run_one 内 uuid4 生成，提交时刻无法同步得知；run 行先于 rqalpha
# 子进程落库（正常 <1s 可见）。超时 → 回执降级 null + progress_path（前端
# 回落轮询 /api/batch/progress 定位 run，既有批量页 UX 同模式）。
_BATCH_RUN_ROW_WAIT_SECONDS = 2.0
_BATCH_RUN_ROW_POLL_INTERVAL = 0.1


def _await_batch_run_row(strategy_ref_id: str, since_iso: str):
    """限时等待 batch worker 的 batch_runs 行落库；返回 {id, job_id} 或 None。

    只读连接轮询（不走 batch_transaction——避免每轮 poll 重复 init+
    sync_registry 全量扫描）；WAL 下读不阻塞 worker 写。started_at >= since
    过滤旧 run（字符串 ISO 同格式同秒精度可比）；互斥锁保证同一时刻只有
    本 worker 在写 batch_runs，无误配窗口。
    """
    from app.database import get_db_connection
    deadline = time.monotonic() + _BATCH_RUN_ROW_WAIT_SECONDS
    while True:
        try:
            with get_db_connection(db_name="batch") as db:
                row = db.fetchone(
                    "SELECT id, job_id FROM batch_runs"
                    " WHERE strategy_id = ? AND started_at >= ?"
                    " ORDER BY started_at DESC, id DESC LIMIT 1",
                    (strategy_ref_id, since_iso))
            if row:
                return dict(row)
        except Exception:  # noqa: BLE001  # 表缺失/连接异常：不阻塞回执，降级 null
            return None
        if time.monotonic() >= deadline:
            return None
        time.sleep(_BATCH_RUN_ROW_POLL_INTERVAL)


# ---------------------------------------------------------------------------
# RQAlpha 工作台适配器
# ---------------------------------------------------------------------------

class RqalphaWorkspaceAdapter(EngineAdapter):
    """原生 RQAlpha 工作台策略（ref_type=workspace_file，engine=rqalpha）。

    run 可取消（request_job_cancel 机制在 runner 层）、freedom 参数全
    （start/end/cash/benchmark/frequency）。
    """

    engine = "rqalpha"

    def resolve_code(self, row: dict) -> str:
        from app.backtest.services.runner import load_strategy
        return load_strategy(row["ref_id"])

    def save_code(self, row: dict, code: str, author: str = "user") -> dict:
        # author 仅语料版本链有意义；workspace 分支直接落盘覆盖（无版本链）
        return _save_workspace_code(row, code)

    def compile_check(self, code: str, workdir=None) -> dict:
        from app.backtest.services.runner import compile_strategy_debug
        result, _kind = compile_strategy_debug(
            code, timeout_seconds=_compile_timeout_seconds())
        return result

    def submit_run(self, row: dict, params: dict) -> dict:
        """直通 POST /api/backtest/run 语义：嵌套 request context 内直调
        旧端点视图函数 api_run_backtest——执行编排零复制（指纹去重/幂等窗/
        job 产物链/取消支持全由旧端点承担），本方法只做：
        ①入参整形（strategy_id=登记表 ref_id + 运行参数白名单透传）；
        ②Authorization 头透传（AUTH_ENABLED 开启时内层 auth_required 用
          同一凭据复验，g.is_admin 挂 app context 不会丢）；
        ③非 200 → RunSubmitError 原状态码/消息透传（400 参数非法/404 策略
          不存在/409 改名环等语义与旧端点一致）。
        """
        from flask import current_app, has_request_context, \
            request as flask_request
        from app.api.backtest_api import api_run_backtest

        body = {"strategy_id": row["ref_id"]}
        body.update({k: params[k] for k in RUN_PARAM_KEYS if k in params})
        headers = {}
        if has_request_context():
            auth = (flask_request.headers.get("Authorization") or "").strip()
            if auth:
                headers["Authorization"] = auth
        with current_app.test_request_context(
                "/api/backtest/run", method="POST", json=body,
                headers=headers):
            outcome = api_run_backtest()
        response, status = outcome if isinstance(outcome, tuple) \
            else (outcome, 200)
        payload = response.get_json(silent=True) \
            if hasattr(response, "get_json") else None
        payload = payload if isinstance(payload, dict) else {}
        if status != 200:
            error = payload.get("error")
            message = error.get("message") if isinstance(error, dict) \
                else (error or "运行提交失败")
            raise RunSubmitError(status, str(message))
        job_id = payload.get("job_id")
        if not job_id:
            raise RunSubmitError(500, "运行端点未返回 job_id")
        # 两链产物同构（batch/runner.py 头注）：job 报告端点/统一报告页
        # /reports/job/<job_id> 对两链通用
        return {"mode": "job",
                "job_id": str(job_id),
                "report_path": f"/reports/job/{job_id}",
                "progress_path": f"/api/backtest/jobs/{job_id}/progress",
                "cancellable": True}

    def rename(self, row: dict, new_name: str) -> dict:
        """workspace 行改名（三审 I2）：包裹既有 runner.rename_strategy 底层
        ——与旧端点 POST /api/backtest/strategies/<from>/rename 同一实现
        （文件改名 + backtest_meta 别名映射，旧 stem 仍可解析；冲突/环/
        非法名分别抛 Conflict/Cycle/ValueError，端点层映射 409/409/400）。

        登记表同步必须在此做（旧链不含——rename_strategy 只写别名映射、
        不触 batch.sqlite3）：batch_transaction 内建 sync_registry 会把新
        stem 抢先登记为新行（新 uuid），故删其新造行再 UPDATE 原行
        （uuid 不变，name/ref_id 跟随）——前端持有 uuid 稳定、无重复行。
        """
        from flask import g, has_request_context
        from app.backtest.services.runner import rename_strategy

        updated_by = None
        if has_request_context():
            updated_by = str(getattr(g, "user_id", "")) or None
        result = rename_strategy(row["ref_id"], new_name,
                                 updated_by=updated_by)
        if result.get("no_op"):
            # 同名 / 别名已解析到目标：文件层即目标态，登记表无需动
            return {"strategy_id": row["id"], "name": row["name"],
                    "no_op": True,
                    "warning": result.get("warning", "")}
        from app.batch.db import batch_transaction
        now = datetime.now().isoformat(timespec="seconds")
        with batch_transaction() as db:
            # sync_registry（batch_transaction 内建触发）已把新 stem 登记为
            # 新行——先删防 UNIQUE(ref_type, ref_id) 冲突，再 UPDATE 原行
            dup = db.fetchone(
                "SELECT id FROM strategies"
                " WHERE ref_type = 'workspace_file' AND ref_id = ?",
                (new_name,))
            if dup and str(dup["id"]) != str(row["id"]):
                db.execute("DELETE FROM strategies WHERE id = ?",
                           (dup["id"],))
            db.execute(
                "UPDATE strategies SET name = ?, ref_id = ?, updated_at = ?"
                " WHERE id = ?",
                (new_name, new_name, now, row["id"]))
        return {"strategy_id": row["id"], "name": new_name,
                "from_id": result.get("from_id"),
                "to_id": result.get("to_id"), "no_op": False}

    def param_schema(self) -> list:
        return [dict(field) for field in _RQALPHA_PARAM_SCHEMA]

    def capabilities(self, row: dict) -> dict:
        return {"can_rename": True, "can_cancel_run": True,
                "can_delete": True, "history_view": history_view_for(row),
                "compile": True}


# ---------------------------------------------------------------------------
# 聚宽语料适配器
# ---------------------------------------------------------------------------

# jq 引擎编译依赖剔除名单（规格 §1 P4「jqdata 假依赖错」最小修复）。
# 方案取舍记档（二选一裁决 = 剔除，而非注入 jq_compat 包路径）：
# - jqdata 是运行期假模块：jq_compat.py _build_namespace 内
#   types.ModuleType("jqdata") 现造现用（4609 行起），磁盘上不存在可安装的
#   jqdata 包——把 jq_compat 所在包路径注入 worker sys.path 并不能让
#   find_spec("jqdata") 命中（jq_compat 模块本身不叫 jqdata），除非再造
#   磁盘 stub 包（扩大沙箱导入面 + 新增物化产物，违背最小改动）；
# - 剔除名单只跳过 jqdata 的依赖存在性检查，语法检查照做、沙箱隔离面
#   （PYTHONPATH=""、-I、resource limits）零变化——影响面最小。
JQ_COMPILE_DEPENDENCY_EXEMPTIONS = ("jqdata",)


class JqCorpusAdapter(EngineAdapter):
    """聚宽语料策略（ref_type=batch_strategy，engine=jq；含 engine 改判后的
    workspace jq 行/包装体行）。

    run 走批量链（start_batch 单策略子集）：批量互斥 → 409 原样透传；
    批量链无单任务取消 → can_cancel_run=False（诚实呈现，规格 §0）。
    """

    engine = "jq"

    def resolve_code(self, row: dict) -> str:
        # 统一读取入口 resolve_source（registry.py）：workspace 分支内部即
        # load_strategy，batch 分支即 _load_batch_source（active_version 语义）
        from app.batch.db import batch_transaction
        from app.batch.registry import resolve_source
        with batch_transaction() as db:
            return resolve_source(db, row["id"])["code"]

    def save_code(self, row: dict, code: str, author: str = "user") -> dict:
        if str(row.get("ref_type") or "") == "batch_strategy":
            # 语料行：版本链 +1 并激活（复用 AI 修复闭环；append-only 留痕，
            # author='user' 与 agent 修复区分）。KeyError（batch 行消失）→
            # 端点层 404；ValueError（空码）→ 400
            from app.batch.versions import apply_strategy_fix
            info = apply_strategy_fix(row["ref_id"], code,
                                      author=author or "user")
            return {"ok": True, "version": info["version"],
                    "author": info["author"],
                    "strategy_id": row["id"], "ref_id": row["ref_id"]}
        # workspace_file + engine=jq（保存改判/导入包装/镜像同名形态）：
        # apply_strategy_fix 只认 batch_strategies id，此形态共用 workspace
        # 落盘 + engine 改判回写（与 RqalphaWorkspaceAdapter 同实现）
        return _save_workspace_code(row, code)

    def compile_check(self, code: str, workdir=None) -> dict:
        from app.backtest.services.runner import compile_strategy_debug
        # jqdata 假依赖剔除（取舍理由见 JQ_COMPILE_DEPENDENCY_EXEMPTIONS）：
        # 沙箱 PYTHONPATH="" 现状会把 from jqdata import * 必报
        # "dependency 'jqdata' is not installed" 假依赖错
        result, _kind = compile_strategy_debug(
            code, timeout_seconds=_compile_timeout_seconds(),
            dependency_exemptions=list(JQ_COMPILE_DEPENDENCY_EXEMPTIONS))
        return result

    def submit_run(self, row: dict, params: dict) -> dict:
        """批量链单策略子集：start_batch(strategy_ids=[登记表 uuid])。

        互斥/校验拒绝（BatchServiceError）→ RunSubmitError(409) 原样透传
        （规格 §1：前端 toast「批量队列繁忙」）。benchmark 不入参——批量链
        从 features.benchmark 自动取（batch/runner.py run_one）。
        """
        from app.batch.service import BatchService, BatchServiceError
        t0 = datetime.now().isoformat(timespec="seconds")
        try:
            BatchService().start_batch(
                strategy_ids=[row["id"]],
                start_date=params.get("start_date"),
                end_date=params.get("end_date"),
                cash=params.get("cash"),
            )
        except BatchServiceError as exc:
            raise RunSubmitError(409, str(exc)) from exc
        # job 产物照写故回执尽力补 job_id/report_path（限时等待 run 行落库，
        # 超时降级 null——见 _await_batch_run_row 注释）
        run_row = _await_batch_run_row(row["ref_id"], t0)
        receipt = {"mode": "batch", "job_id": None, "report_path": None,
                   "progress_path": "/api/batch/progress",
                   "cancellable": False}
        if run_row:
            receipt["job_id"] = run_row.get("job_id")
            receipt["report_path"] = f"/reports/batch/{run_row['id']}"
        return receipt

    def param_schema(self) -> list:
        return [dict(field) for field in _JQ_PARAM_SCHEMA]

    def capabilities(self, row: dict) -> dict:
        # can_rename=False：改名 = 语料文件名域，不在本期开放（规格 §0）；
        # history_view：统一运行史中心上下文模式（规格 §5.4 收编切换；
        # 镜像行例外维持 /batch/strategies/<ref_id>——见 history_view_for）
        return {"can_rename": False, "can_cancel_run": False,
                "can_delete": True,
                "history_view": history_view_for(row),
                "compile": True}


register(RqalphaWorkspaceAdapter())
register(JqCorpusAdapter())