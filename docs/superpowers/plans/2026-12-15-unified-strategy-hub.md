# 计划 A：统一策略登记表 + 策略管理入口 + 批量子集回测 + 加入模拟实盘

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 建立统一策略登记表（新建/导入/扫描三来源单一事实源），策略管理页成为唯一入口（勾选子集发起批量回测、一键加入模拟实盘按日账户）。

**Architecture:** 新 `strategies` 登记表落在 `batch.sqlite3`（只存户口：id/来源/引擎/引用指针，代码留在工作台文件或语料库）；`/api/strategies` 统一 CRUD；batch runner 的 `start_batch` 支持 `strategy_ids` 子集；`paper_accounts` 增 `strategy_uuid` + 执行模式列（本计划只交付 daily，B 计划接续盘中模式）。

**Tech Stack:** Flask Blueprint + sqlite/mariadb 双兼容 DDL（`DatabaseConnection`，`?` 占位符、`replace_into`）、unittest（`backtest/tests/`）、Vue3 + axios 封装（`frontend/src/api/`）。

**Spec:** `docs/superpowers/specs/2026-12-15-unified-strategy-paper-intraday-design.md` §3–§5

**环境命令约定:**
- 后端测试（**本仓库 venv 无 pytest，用 unittest**）：`cd /Users/halo/workspace/legacy-app/backtest && .venv/bin/python -m unittest discover -s tests -p "<file>.py" -v`；全量：`-p "test_*.py"`
- 前端构建校验：`cd /Users/halo/workspace/legacy-app/frontend && npm run build`
- 提交身份：`git -c user.name=bloom8262 -c user.email=bloom8262@users.noreply.github.com commit ...`（消息尾一行 `Co-Authored-By: Claude Code <noreply@anthropic.com>`）

**不动的东西:** jq_compat 兼容层、rqalpha 子进程执行、paper 撮合/引擎结算逻辑（除策略源码加载点改走解析器）、语料库源文件（只读）。

---

## 文件结构

```
backtest/app/batch/registry.py        # 新：登记表 DDL + 幂等同步 + 解析（户口→代码）
backtest/app/api/strategies_api.py    # 新：/api/strategies 统一 CRUD/导入/扫描
backtest/app/paper/strategy_source.py # 新：账户→策略源码解析（统一 id 或旧 stem）
backtest/app/batch/db.py              # 改：init_batch_database 内调 registry.init/sync
backtest/app/batch/inventory.py       # 改：scan_corpus 每行 upsert 后同步登记
backtest/app/batch/runner.py          # 改：run_batch/_select_strategies 支持 strategy_ids；engine=rqalpha 直通
backtest/app/batch/service.py         # 改：start_batch 透传 strategy_ids
backtest/app/api/batch_api.py         # 改：/start 解析 strategy_ids
backtest/app/paper/db.py              # 改：paper_accounts 迁移列
backtest/app/paper/service.py         # 改：create_account 接受 strategy_uuid + 模式字段
backtest/app/paper/engine.py          # 改：两处 load_strategy 改走 strategy_source
backtest/app/__init__.py              # 改：注册 bp_strategies
backtest/tests/test_strategy_registry.py   # 新
backtest/tests/test_paper_unified_strategy.py # 新
backtest/tests/test_batch_subset.py        # 新
frontend/src/api/strategies.js        # 新
frontend/src/components/AddPaperModal.vue  # 新（策略管理/批量页共用）
frontend/src/pages/StrategiesIndex.vue     # 大改：统一列 + 勾选 + 弹窗
frontend/src/pages/StrategyBatch.vue       # 改：结果行「加入模拟实盘」
frontend/src/pages/PaperTrading.vue        # 改：query 预填 strategy
```

---

### Task 1: 登记表模块（DDL + 幂等同步 + 引擎判定）

**Files:**
- Create: `backtest/app/batch/registry.py`
- Modify: `backtest/app/batch/db.py:168-174`（`init_batch_database` 末尾挂 registry）
- Test: `backtest/tests/test_strategy_registry.py`

- [ ] **Step 1: 写失败测试**

`backtest/tests/test_strategy_registry.py`（fixture 模式对齐 `tests/test_strategy_batch.py`：tmp 目录 + 环境变量覆盖 + unittest.TestCase）：

```python
# -*- coding: utf-8 -*-
"""统一策略登记表：建表 / 幂等同步 / 引擎判定 / 源码解析。"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class RegistryTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        os.environ["BACKTEST_BASE_DIR"] = str(self.base)
        os.environ["BACKTEST_BATCH_DB_PATH"] = str(self.base / "batch.sqlite3")
        (self.base / "strategies").mkdir()
        from app.database import get_db_connection
        self.conn_ctx = get_db_connection("batch")
        self.db = self.conn_ctx.__enter__()
        from app.batch.db import init_batch_database
        init_batch_database(self.db)

    def tearDown(self):
        self.conn_ctx.__exit__(None, None, None)
        os.environ.pop("BACKTEST_BASE_DIR", None)
        os.environ.pop("BACKTEST_BATCH_DB_PATH", None)
        self.tmp.cleanup()

    def _sync(self):
        from app.batch.registry import sync_registry
        return sync_registry(self.db)
```

测试用例（同文件追加）：

```python
    def test_sync_registers_workspace_and_batch(self):
        # 工作台 rqalpha 策略
        (self.base / "strategies" / "demo_mom.py").write_text(
            "from rqalpha.api import *\ndef init(context): pass\n"
            "def handle_bar(context, bar_dict): pass\n", encoding="utf-8")
        # 工作台聚宽策略（load_jq_strategy 标记，见 app/paper/jq_replay.is_jq_strategy_code）
        (self.base / "strategies" / "jq-demo.py").write_text(
            "def initialize(context): pass\n", encoding="utf-8")
        # 扫描库策略
        self.db.replace_into(
            "batch_strategies",
            ["id", "source_path", "folder", "name", "ext", "file_size",
             "classification", "reasons", "features", "scanned_at", "updated_at"],
            ("b1", "/corpus/a.py", "", "a", ".py", 10, "runnable", "[]", "{}",
             "2026-12-15T00:00:00", "2026-12-15T00:00:00"))
        stats = self._sync()
        self.assertEqual(stats["created"], 3)
        self.assertEqual(self._sync()["created"], 0)          # 幂等
        rows = {r["ref_id"]: r for r in
                self.db.fetchall("SELECT * FROM strategies")}
        self.assertEqual(rows["demo_mom"]["engine"], "rqalpha")
        self.assertEqual(rows["demo_mom"]["source"], "created")
        self.assertEqual(rows["jq-demo"]["engine"], "jq")
        self.assertEqual(rows["b1"]["source"], "scanned")
        self.assertEqual(rows["b1"]["ref_type"], "batch_strategy")
        self.assertEqual(rows["b1"]["classification"], "runnable")

    def test_classification_follow_batch_rescan(self):
        self.db.replace_into(
            "batch_strategies",
            ["id", "source_path", "folder", "name", "ext", "file_size",
             "classification", "reasons", "features", "scanned_at", "updated_at"],
            ("b2", "/corpus/b.py", "", "b", ".py", 10, "runnable", "[]", "{}",
             "2026-12-15T00:00:00", "2026-12-15T00:00:00"))
        self._sync()
        self.db.execute("UPDATE batch_strategies SET classification='unsupported'"
                        " WHERE id='b2'")
        self._sync()
        row = self.db.fetchone("SELECT classification FROM strategies"
                               " WHERE ref_id='b2'")
        self.assertEqual(row["classification"], "unsupported")

    def test_engine_detection(self):
        from app.batch.registry import detect_engine
        self.assertEqual(detect_engine("def initialize(context):\n    pass\n"), "jq")
        self.assertEqual(detect_engine("from jqdata import *\ndef initialize(c): pass\n"), "jq")
        self.assertEqual(
            detect_engine("from rqalpha.api import *\ndef init(c): pass\n"), "rqalpha")
        self.assertEqual(detect_engine("print(1)\n"), "rqalpha")   # 兜底
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd backtest && .venv/bin/python -m unittest discover -s tests -p "test_strategy_registry.py" -v`
Expected: `ModuleNotFoundError: No module named 'app.batch.registry'`（以及 strategies 表不存在）

- [ ] **Step 3: 实现 registry.py**

`backtest/app/batch/registry.py`：

```python
# -*- coding: utf-8 -*-
"""统一策略登记表（表落 batch.sqlite3，与 strategy_versions 同库）。

只存「户口」不搬代码：
- ref_type=workspace_file：工作台策略，ref_id=文件名 stem，代码在 strategies/*.py
- ref_type=batch_strategy：扫描收录，ref_id=batch_strategies.id，代码在语料库
  （active_version>0 时生效版本为 strategy_versions 行文件）

同步幂等：init_batch_database 每次调用 sync_registry；扫描器每行入库后调
upsert_from_batch_row。引擎判定 detect_engine（jq 标记/initialize → jq）。
"""
from __future__ import annotations

import uuid as _uuid
from datetime import datetime

_REGISTRY_DDL_SQLITE = """
CREATE TABLE IF NOT EXISTS strategies (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    source TEXT NOT NULL,
    engine TEXT NOT NULL,
    ref_type TEXT NOT NULL,
    ref_id TEXT NOT NULL,
    classification TEXT NOT NULL DEFAULT 'runnable',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (ref_type, ref_id)
);
CREATE INDEX IF NOT EXISTS idx_strategies_source ON strategies (source);
"""

_REGISTRY_DDL_MARIADB = """
CREATE TABLE IF NOT EXISTS strategies (
    id VARCHAR(64) PRIMARY KEY,
    name VARCHAR(256) NOT NULL,
    source VARCHAR(16) NOT NULL,
    engine VARCHAR(16) NOT NULL,
    ref_type VARCHAR(24) NOT NULL,
    ref_id VARCHAR(128) NOT NULL,
    classification VARCHAR(32) NOT NULL DEFAULT 'runnable',
    created_at VARCHAR(32) NOT NULL,
    updated_at VARCHAR(32) NOT NULL,
    UNIQUE KEY uk_strategies_ref (ref_type, ref_id),
    INDEX idx_strategies_source (source)
);
"""


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def init_registry(db) -> None:
    script = (_REGISTRY_DDL_MARIADB if db.config.db_type == "mariadb"
              else _REGISTRY_DDL_SQLITE)
    for statement in script.split(";"):
        statement = statement.strip()
        if statement:
            db.execute(statement)


def detect_engine(code: str) -> str:
    """jq 风格判定优先复用 paper.jq_replay 的标记检测。"""
    try:
        from app.paper.jq_replay import is_jq_strategy_code
        if is_jq_strategy_code(code):
            return "jq"
    except Exception:  # noqa: BLE001  # 导入链失败退化为文本启发
        pass
    if "def initialize(" in code or "from jqdata import" in code:
        return "jq"
    return "rqalpha"


def upsert_registry(db, *, name: str, source: str, engine: str, ref_type: str,
                    ref_id: str, classification: str = "runnable") -> str:
    """按 (ref_type, ref_id) upsert，返回统一 id。已有行只刷新 name/引擎/分类。"""
    now = _now_iso()
    existing = db.fetchone(
        "SELECT id FROM strategies WHERE ref_type = ? AND ref_id = ?",
        (ref_type, ref_id))
    if existing:
        db.execute(
            "UPDATE strategies SET name=?, engine=?, classification=?,"
            " updated_at=? WHERE id=?",
            (name, engine, classification, now, existing["id"]))
        return existing["id"]
    new_id = _uuid.uuid4().hex
    db.execute(
        """INSERT INTO strategies (id, name, source, engine, ref_type, ref_id,
                                   classification, created_at, updated_at)
           VALUES (?,?,?,?,?,?,?,?,?)""",
        (new_id, name, source, engine, ref_type, ref_id, classification, now, now))
    return new_id


def sync_registry(db) -> dict:
    """幂等全量同步：工作台 .py 文件 + batch_strategies 全部行。返回统计。"""
    from app.backtest.services.runner import _storage_dirs
    stats = {"created": 0, "updated": 0}
    strategies_dir = _storage_dirs()["strategies"]
    for path in sorted(strategies_dir.glob("*.py")):
        if path.stem.endswith(".meta"):
            continue
        try:
            code = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        before = db.fetchone("SELECT id FROM strategies WHERE ref_type=? AND ref_id=?",
                             ("workspace_file", path.stem))
        upsert_registry(db, name=path.stem, source="created",
                        engine=detect_engine(code), ref_type="workspace_file",
                        ref_id=path.stem)
        stats["created" if not before else "updated"] += 1
    for row in db.fetchall("SELECT id, name, classification FROM batch_strategies"):
        before = db.fetchone("SELECT id FROM strategies WHERE ref_type=? AND ref_id=?",
                             ("batch_strategy", row["id"]))
        upsert_registry(db, name=row["name"], source="scanned", engine="jq",
                        ref_type="batch_strategy", ref_id=row["id"],
                        classification=row["classification"])
        stats["created" if not before else "updated"] += 1
    return stats


def upsert_from_batch_row(db, batch_row_id: str) -> None:
    """扫描器单行入库后增量登记（scan_corpus 内调用）。"""
    row = db.fetchone(
        "SELECT id, name, classification FROM batch_strategies WHERE id = ?",
        (batch_row_id,))
    if row:
        upsert_registry(db, name=row["name"], source="scanned", engine="jq",
                        ref_type="batch_strategy", ref_id=row["id"],
                        classification=row["classification"])


def get_by_id(db, strategy_uuid: str) -> dict | None:
    row = db.fetchone("SELECT * FROM strategies WHERE id = ?", (strategy_uuid,))
    return dict(row) if row else None


def resolve_source(db, strategy_uuid: str) -> dict:
    """统一 id → {row, engine, code}。找不到抛 LookupError。"""
    row = get_by_id(db, strategy_uuid)
    if not row:
        raise LookupError(f"策略不存在: {strategy_uuid}")
    if row["ref_type"] == "workspace_file":
        from app.backtest.services.runner import load_strategy
        code = load_strategy(row["ref_id"])
    else:
        code = _load_batch_source(db, row["ref_id"])
    return {"row": row, "engine": row["engine"], "code": code}


def _load_batch_source(db, batch_strategy_id: str) -> str:
    """batch 策略生效源码：active_version>0 读版本文件，否则读语料原文件。"""
    row = db.fetchone(
        "SELECT source_path, active_version FROM batch_strategies WHERE id = ?",
        (batch_strategy_id,))
    if not row:
        raise LookupError(f"扫描策略不存在: {batch_strategy_id}")
    version = int(row["active_version"] or 0)
    if version > 0:
        ver = db.fetchone(
            "SELECT source_path FROM strategy_versions"
            " WHERE strategy_id = ? AND version = ?", (batch_strategy_id, version))
        if ver:
            from app.batch.jq_compat import read_source_text
            return read_source_text(ver["source_path"])
    from app.batch.jq_compat import read_source_text
    return read_source_text(row["source_path"])
```

注意：`from app.backtest.services.runner import load_strategy` 若在本仓库是模块内函数（`runner.py:661`），按 `app.backtest.services.runner` 包路径导入；执行时以 `grep -n "def load_strategy" app/backtest/services/runner.py` 确认。

- [ ] **Step 4: 挂到 init_batch_database**

`backtest/app/batch/db.py` 的 `init_batch_database` 改为：

```python
def init_batch_database(db) -> None:
    script = _BATCH_DDL_MARIADB if db.config.db_type == "mariadb" else _BATCH_DDL_SQLITE
    for statement in script.split(";"):
        statement = statement.strip()
        if statement:
            db.execute(statement)
    _migrate_batch_database(db)
    from app.batch.registry import init_registry, sync_registry
    init_registry(db)
    try:
        sync_registry(db)
    except Exception:  # noqa: BLE001  # 同步失败不阻塞批量功能启动
        import logging
        logging.getLogger(__name__).exception("strategy registry sync failed")
```

- [ ] **Step 5: 跑测试确认通过**

Run: `cd backtest && .venv/bin/python -m unittest discover -s tests -p "test_strategy_registry.py tests/test_strategy_batch.py" -v`
Expected: 新测试全 PASS；存量 `test_strategy_batch.py` 不回归。

- [ ] **Step 6: Commit**

```bash
git add backtest/app/batch/registry.py backtest/app/batch/db.py backtest/tests/test_strategy_registry.py
git -c user.name=bloom8262 -c user.email=bloom8262@users.noreply.github.com commit -m "feat(strategies): 统一策略登记表（户口制，幂等同步+引擎判定）

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 2: 扫描收录自动登记（inventory 钩子）

**Files:**
- Modify: `backtest/app/batch/inventory.py:99-109`（`scan_corpus` 行入库处）
- Test: `backtest/tests/test_strategy_registry.py`（追加）

- [ ] **Step 1: 写失败测试**

```python
    def test_scan_corpus_upserts_registry(self):
        corpus = self.base / "corpus"
        corpus.mkdir()
        (corpus / "s1.py").write_text(
            "from jqdata import *\ndef initialize(context): pass\n"
            "def handle_data(context, data): pass\n", encoding="utf-8")
        from app.batch.inventory import scan_corpus
        scan_corpus(str(corpus), db_config_dict=None)
        rows = self.db.fetchall(
            "SELECT * FROM strategies WHERE source='scanned'")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["classification"],
                         self.db.fetchone("SELECT classification FROM batch_strategies")["classification"])
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd backtest && .venv/bin/python -m unittest discover -s tests -p "test_strategy_registry.py" -v`
Expected: FAIL（registry 无 scanned 行——测试类名以文件实际为准）

- [ ] **Step 3: 实现钩子**

`inventory.py` `scan_corpus` 内 `db.replace_into("batch_strategies", ...)` 的 `with batch_transaction(...)` 块之后（同一 try 内）追加：

```python
            with batch_transaction(db_config_dict=db_config_dict) as db:
                from app.batch.registry import upsert_from_batch_row
                upsert_from_batch_row(db, row_id)
```

- [ ] **Step 4: 跑测试确认通过 + 全量 batch 测试回归**

Run: `cd backtest && .venv/bin/python -m unittest discover -s tests -p "test_strategy_registry.py tests/test_strategy_batch.py" -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add backtest/app/batch/inventory.py backtest/tests/test_strategy_registry.py
git -c user.name=bloom8262 -c user.email=bloom8262@users.noreply.github.com commit -m "feat(strategies): 扫描收录自动登记统一策略表

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 3: `/api/strategies` 统一 API

**Files:**
- Create: `backtest/app/api/strategies_api.py`
- Modify: `backtest/app/__init__.py:8-39`（导入 + `app.register_blueprint(bp_strategies)`）
- Test: `backtest/tests/test_strategies_api.py`

- [ ] **Step 1: 写失败测试**

`backtest/tests/test_strategies_api.py`——app fixture 对齐 `tests/test_backtest_strategies_api.py`（开工前先读该文件头部 30 行，复用其 `Flask()` + `create_app`/bp 注册 + `auth` 绕过方式）。用例：

```python
    def test_list_pagination_filters(self):
        # 造 2 created + 1 scanned；GET /api/strategies?source=created
        # → total=2；?classification=runnable → 3；?q=<name 片段> 过滤命中
        ...

    def test_create_get_delete_workspace(self):
        # POST /api/strategies {name:'my_mom', code:'from rqalpha.api import *\n...'}
        # → 200 且返回 {id, source:'created', engine:'rqalpha'}；
        # 落盘 strategies/my_mom.py 存在；GET /api/strategies/<id> 返回 code；
        # DELETE → 登记表行与文件同时消失。

    def test_import_from_path(self):
        # POST /api/strategies/import {"path": "<tmp 内一个含 initialize 的 .py>"}
        # → 200 {source:'imported', engine:'jq'}；strategies/ 目录出现同名文件；
        # 登记表 classification 来自 static_scan 判定。

    def test_scan_endpoint_delegates(self):
        # POST /api/strategies/scan {"source_dir": <corpus tmp>} → ok，
        # scanned 登记行数量与 scan_corpus stats 一致。
        ...
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd backtest && .venv/bin/python -m unittest discover -s tests -p "test_strategies_api.py" -v`
Expected: 404 / ImportError（blueprint 不存在）

- [ ] **Step 3: 实现 strategies_api.py**

`backtest/app/api/strategies_api.py`（`_error`/`auth_required` 用法与 `batch_api.py` 完全一致）：

```python
# -*- coding: utf-8 -*-
"""统一策略管理 REST 层：/api/strategies（登记表）。

列表联查 batch_strategies（scanned 行的分类原因/特征）；CRUD 语义：
- created：删行同时删工作台文件；imported 同 created（文件在工作台库）
- scanned：仅删登记，语料源文件不动（重新扫描会再收录）
"""
from __future__ import annotations

import os
from pathlib import Path

from flask import Blueprint, jsonify, request

from app.auth import auth_required

bp_strategies = Blueprint("strategies", __name__, url_prefix="/api/strategies")


def _error(code: int, message: str):
    return jsonify({"ok": False, "error": message}), code


def _tx():
    from app.batch.db import batch_transaction
    return batch_transaction()


@bp_strategies.route("", methods=["GET"])
@auth_required
def api_list():
    source = (request.args.get("source") or "").strip() or None
    engine = (request.args.get("engine") or "").strip() or None
    classification = (request.args.get("classification") or "").strip() or None
    q = (request.args.get("q") or "").strip().lower() or None
    limit = min(int(request.args.get("limit", 100)), 500)
    offset = max(int(request.args.get("offset", 0)), 0)
    ref_type = (request.args.get("ref_type") or "").strip() or None
    ref_id = (request.args.get("ref_id") or "").strip() or None
    where, params = [], []
    for col, val in (("source", source), ("engine", engine),
                     ("classification", classification),
                     ("ref_type", ref_type), ("ref_id", ref_id)):
        if val:
            where.append(f"s.{col} = ?")
            params.append(val)
    if q:
        where.append("LOWER(s.name) LIKE ?")
        params.append(f"%{q}%")
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    with _tx() as db:
        total = db.fetchone(
            f"SELECT COUNT(*) AS c FROM strategies s{clause}", tuple(params))["c"]
        rows = db.fetchall(
            f"""SELECT s.*, b.source_path, b.reasons, b.folder
                FROM strategies s
                LEFT JOIN batch_strategies b ON b.id = s.ref_id
                    AND s.ref_type = 'batch_strategy'
                {clause} ORDER BY s.updated_at DESC LIMIT ? OFFSET ?""",
            tuple(params) + (limit, offset))
    items = []
    import json as _json
    for row in rows or []:
        item = dict(row)
        item["reasons"] = _json.loads(item.get("reasons") or "[]")
        items.append(item)
    return jsonify({"ok": True, "items": items, "total": total})


@bp_strategies.route("", methods=["POST"])
@auth_required
def api_create():
    data = request.get_json(silent=True) or {}
    name = str(data.get("name") or "").strip()
    code = str(data.get("code") or "")
    if not name or not code.strip():
        return _error(400, "name 与 code 为必填项")
    from app.backtest.services.runner import save_strategy, load_strategy
    from app.batch.registry import upsert_registry, get_by_id
    try:
        save_strategy(name, code)
    except ValueError as exc:
        return _error(400, f"策略 id 非法: {exc}")
    with _tx() as db:
        sid = upsert_registry(db, name=name, source="created",
                              engine=_detect(name), ref_type="workspace_file",
                              ref_id=name)
        row = get_by_id(db, sid)
    return jsonify({"ok": True, "strategy": row}), 201


@bp_strategies.route("/import", methods=["POST"])
@auth_required
def api_import():
    data = request.get_json(silent=True) or {}
    src = str(data.get("path") or "").strip()
    if not src or not Path(src).is_file():
        return _error(400, f"文件不存在: {src}")
    from app.batch.static_scan import scan_file
    scan = scan_file(src)
    from app.batch.jq_compat import read_source_text
    code = read_source_text(src)
    stem = Path(src).stem
    from app.backtest.services.runner import save_strategy
    from app.batch.registry import upsert_registry, get_by_id
    try:
        save_strategy(stem, code)
    except ValueError as exc:
        return _error(400, f"策略名非法: {exc}")
    with _tx() as db:
        sid = upsert_registry(db, name=stem, source="imported",
                              engine=_detect(stem), ref_type="workspace_file",
                              ref_id=stem,
                              classification=scan["classification"])
        row = get_by_id(db, sid)
    return jsonify({"ok": True, "strategy": row,
                    "classification": scan["classification"],
                    "reasons": scan["reasons"]}), 201


@bp_strategies.route("/scan", methods=["POST"])
@auth_required
def api_scan():
    data = request.get_json(silent=True) or {}
    source_dir = str(data.get("source_dir") or "").strip()
    if not source_dir:
        source_dir = os.environ.get("BATCH_SOURCE_DIR", "")
    from app.batch.service import BatchService, BatchServiceError
    try:
        stats = BatchService().scan(source_dir,
                                    force=bool(data.get("force", False)))
    except FileNotFoundError as exc:
        return _error(400, str(exc))
    except BatchServiceError as exc:
        return _error(409, str(exc))
    return jsonify({"ok": True, "stats": stats})


@bp_strategies.route("/<strategy_id>", methods=["GET"])
@auth_required
def api_detail(strategy_id: str):
    from app.batch.registry import get_by_id, resolve_source
    with _tx() as db:
        row = get_by_id(db, strategy_id)
        if not row:
            return _error(404, f"策略不存在: {strategy_id}")
        try:
            resolved = resolve_source(db, strategy_id)
        except LookupError as exc:
            return _error(404, str(exc))
    row["code"] = resolved["code"]
    return jsonify({"ok": True, "strategy": row})


@bp_strategies.route("/<strategy_id>", methods=["DELETE"])
@auth_required
def api_delete(strategy_id: str):
    from app.batch.registry import get_by_id
    with _tx() as db:
        row = get_by_id(db, strategy_id)
        if not row:
            return _error(404, f"策略不存在: {strategy_id}")
        db.execute("DELETE FROM strategies WHERE id = ?", (strategy_id,))
        if row["ref_type"] == "workspace_file":
            from app.backtest.services.runner import _strategy_path
            try:
                _strategy_path(row["ref_id"]).unlink(missing_ok=True)
            except OSError:
                pass
    return jsonify({"ok": True,
                    "note": "扫描策略仅解除登记（语料库重新扫描会再次收录）"
                    if row["ref_type"] == "batch_strategy" else ""})


def _detect(strategy_id: str) -> str:
    from app.backtest.services.runner import load_strategy
    from app.batch.registry import detect_engine
    try:
        return detect_engine(load_strategy(strategy_id))
    except FileNotFoundError:
        return "rqalpha"
```

（`_strategy_path` 见 `runner.py:575`；`load_strategy` 见 `runner.py:661`；`save_strategy` 见 `runner.py:627`。）

> **执行期裁决（T3，实现方发现）**：`sync_registry` 每次 `batch_transaction` 都会把 batch 行重新登记，scanned 删除会被立即复活；而 `list_runs` 以 INNER JOIN batch_strategies 关联历史（service.py:204-212），不能连带删行。故加墓碑列：`batch_strategies.registry_removed`（INTEGER/TINYINT NOT NULL DEFAULT 0，建表 DDL + 幂等迁移）；`sync_registry` 跳过 `registry_removed=1` 的行；`api_delete` 的 batch_strategy 分支同事务置 1；force 重扫（REPLACE INTO）自然复位复活，符合「重新扫描会再收录」。

- [ ] **Step 4: 注册 blueprint**

`app/__init__.py`：`from .api.agent_api import bp_agent` 之后加 `from .api.strategies_api import bp_strategies`；`app.register_blueprint(bp_agent)` 之后加 `app.register_blueprint(bp_strategies)`。

- [ ] **Step 5: 跑测试确认通过**

Run: `cd backtest && .venv/bin/python -m unittest discover -s tests -p "test_strategies_api.py tests/test_strategy_registry.py" -v`
Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add backtest/app/api/strategies_api.py backtest/app/__init__.py backtest/tests/test_strategies_api.py
git -c user.name=bloom8262 -c user.email=bloom8262@users.noreply.github.com commit -m "feat(strategies): /api/strategies 统一登记 CRUD/导入/扫描收录

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 4: paper 账户统一策略引用 + 执行模式列

**Files:**
- Modify: `backtest/app/paper/db.py`（sqlite+mariadb 两份 DDL 与迁移函数）
- Create: `backtest/app/paper/strategy_source.py`
- Modify: `backtest/app/paper/service.py:41-99`（create_account）
- Modify: `backtest/app/paper/engine.py:124-130, 218-224`
- Test: `backtest/tests/test_paper_unified_strategy.py`

- [ ] **Step 1: 写失败测试**

要点（fixture 同 Task 1 模式，另建 registry 数据）：

```python
    def test_create_with_strategy_uuid_batch(self):
        # batch_strategies 行 + registry 登记（engine=jq, classification=runnable）
        # POST 语义直测 service.create_account({"strategy_uuid": sid, ...})
        # → 账户落库 strategy_uuid 正确、strategy_id 回填 batch id
        # → execution_mode 默认 'daily'，window_start='09:15'，window_end='15:30'

    def test_create_legacy_strategy_id_still_works(self):
        # 旧 payload（strategy_id=工作台 stem）仍成功，strategy_uuid 自动补登记

    def test_create_rejects_unrunnable_batch(self):
        # classification=unsupported 的 scanned 策略 → PaperServiceError

    def test_strategy_source_resolution(self):
        # strategy_source.load_code_for_account：workspace → 文件内容；
        # batch → 语料文件内容；active_version>0 → 版本文件内容
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd backtest && .venv/bin/python -m unittest discover -s tests -p "test_paper_unified_strategy.py" -v`
Expected: FAIL（列不存在 / 函数不存在）

- [ ] **Step 3: paper_accounts 迁移列**

`backtest/app/paper/db.py`：仿照 `_migrate_batch_database`（`batch/db.py:177-191`）新增/扩展 paper 的迁移函数（如现有 `init_paper_database` 内无迁移钩子则新建 `_migrate_paper_database(db)` 并在 init 末尾调用）：

```python
def _migrate_paper_database(db) -> None:
    """幂等迁移：统一策略引用 + 执行模式列（计划 A 仅写入，B 计划消费）。"""
    columns = [
        ("strategy_uuid", "TEXT"),                    # sqlite 方言；mariadb 分支同理 VARCHAR(64)
        ("execution_mode", "TEXT NOT NULL DEFAULT 'daily'"),
        ("minute_interval", "INTEGER NOT NULL DEFAULT 1"),
        ("window_start", "TEXT NOT NULL DEFAULT '09:15'"),
        ("window_end", "TEXT NOT NULL DEFAULT '15:30'"),
        ("snapshot_interval_sec", "INTEGER NOT NULL DEFAULT 5"),
    ]
    for name, ddl in columns:
        try:
            db.execute(f"ALTER TABLE paper_accounts ADD COLUMN {name} {ddl}")
        except Exception:  # noqa: BLE001  # 列已存在
            pass
    # 回填：workspace stem 已登记为 created → 映射 strategy_uuid
    rows = db.fetchall(
        "SELECT id, strategy_id FROM paper_accounts"
        " WHERE strategy_uuid IS NULL OR strategy_uuid = ''")
    for row in rows or []:
        reg = db.fetchone(
            "SELECT id FROM strategies WHERE ref_type='workspace_file'"
            " AND ref_id = ?", (row["strategy_id"],))
        if reg:
            db.execute("UPDATE paper_accounts SET strategy_uuid = ? WHERE id = ?",
                       (reg["id"], row["id"]))
```

sqlite 用 `ADD COLUMN <name> <ddl>`；mariadb 分支列定义换成 `VARCHAR(64) NULL` / `VARCHAR(16) NOT NULL DEFAULT 'daily'` 等，且 mariadb 可用 `ADD COLUMN IF NOT EXISTS`（对齐 `batch/db.py:183-187` 的写法）。同时把新列补进两份建表 DDL（新库直接全列）。

- [ ] **Step 4: 实现 strategy_source.py**

```python
# -*- coding: utf-8 -*-
"""paper 账户 → 策略源码解析（统一 id 优先，旧 strategy_id 兼容）。"""
from __future__ import annotations


def load_code_for_account(account: dict) -> str:
    """账户 dict → 策略源码文本。

    strategy_uuid 存在：走登记表解析（workspace 文件或 batch 生效版本）；
    否则回退旧语义（load_strategy(strategy_id)，工作台文件）。
    """
    strategy_uuid = str(account.get("strategy_uuid") or "").strip()
    if strategy_uuid:
        from app.batch.db import batch_transaction
        from app.batch.registry import resolve_source
        with batch_transaction() as db:
            return resolve_source(db, strategy_uuid)["code"]
    from app.backtest.services.runner import load_strategy
    return load_strategy(account["strategy_id"])


def engine_for_account(account: dict) -> str:
    strategy_uuid = str(account.get("strategy_uuid") or "").strip()
    if strategy_uuid:
        from app.batch.db import batch_transaction
        from app.batch.registry import get_by_id
        with batch_transaction() as db:
            row = get_by_id(db, strategy_uuid)
            if row:
                return row["engine"]
    return "rqalpha"
```

- [ ] **Step 5: create_account 扩展**

`service.py:48-56` 策略校验改为统一解析（保留旧 payload 兼容），并在 INSERT 列与值中补 `strategy_uuid, execution_mode, minute_interval, window_start, window_end, snapshot_interval_sec`：

```python
        strategy_uuid = str(payload.get("strategy_uuid") or "").strip()
        strategy_id = str(payload.get("strategy_id") or "").strip()
        if strategy_uuid:
            from app.batch.db import batch_transaction
            from app.batch.registry import get_by_id
            with batch_transaction(db_config_dict=self._db_config_dict) as db:
                reg = get_by_id(db, strategy_uuid)
            if not reg:
                raise PaperServiceError(f"策略不存在: {strategy_uuid}")
            if reg["ref_type"] == "batch_strategy" \
                    and reg["classification"] != "runnable":
                raise PaperServiceError("该扫描策略不可运行（classification="
                                        f"{reg['classification']}），不能加入模拟实盘")
            strategy_id = strategy_id or reg["ref_id"]
        elif strategy_id:
            from app.backtest.services.runner import load_strategy
            try:
                load_strategy(strategy_id)
            except FileNotFoundError as exc:
                raise PaperServiceError(f"策略不存在: {strategy_id}") from exc
            from app.batch.db import batch_transaction
            from app.batch.registry import get_by_id
            with batch_transaction(db_config_dict=self._db_config_dict) as db:
                reg = db.fetchone(
                    "SELECT id FROM strategies WHERE ref_type='workspace_file'"
                    " AND ref_id = ?", (strategy_id,))
            strategy_uuid = reg["id"] if reg else ""
        else:
            raise PaperServiceError("strategy_uuid 或 strategy_id 至少填一项")

        execution_mode = str(payload.get("execution_mode") or "daily").strip()
        if execution_mode not in ("daily", "minute", "tick"):
            raise PaperServiceError("execution_mode 必须是 daily/minute/tick")
        minute_interval = int(payload.get("minute_interval") or 1)
        if minute_interval not in (1, 5, 15):
            raise PaperServiceError("minute_interval 必须是 1/5/15")
        window_start = str(payload.get("window_start") or "09:15").strip()
        window_end = str(payload.get("window_end") or "15:30").strip()
        snapshot_interval_sec = max(3, int(payload.get("snapshot_interval_sec") or 5))
```

INSERT 增加对应六个占位符与值（`minute_interval`/`snapshot_interval_sec` 存 int）。

- [ ] **Step 6: engine 加载点改走解析器**

`engine.py:124-130`：`_code = load_strategy(account["strategy_id"])` → `_code = strategy_source.load_code_for_account(account)`（`from app.paper import strategy_source`）。
`engine.py:218-224` 同样替换。然后执行：

Run: `grep -rn "load_strategy" backtest/app/paper/`
Expected: 仅 `strategy_source.py` 内出现（兼容路径）。`jq_replay.py` 若命中，同样替换为解析器调用。

- [ ] > **执行期裁决（T4，实现方发现）**：`replay_account` 硬依赖 `strategies/<strategy_id>.py` 包装文件（jq_replay.py:326-330），uuid 解析出的语料原文无 JQ_MARKER 会错落到进程内 shim。修法：batch_strategy 账户创建时 `strategy_id = "jq_" + ref_id` 并立即物化（`jq_replay.import_jq_source`）；`load_code_for_account` 对 batch 行做**执行期物化**——登记表源文本与 `jq_sources/<stem>.txt` 比对、变更才重写包装（幂等，跟踪语料/AI 修复版本更新），返回含 marker 的包装体 → engine 内容分流走 replay。engine 分流保持内容判定不变。

**Step 7: 跑测试 + paper 全量回归**

Run: `cd backtest && .venv/bin/python -m unittest discover -s tests -p "test_paper_unified_strategy.py tests/test_paper_trading.py" -v`
Expected: PASS

- [ ] **Step 8: Commit**

```bash
git add backtest/app/paper/ backtest/tests/test_paper_unified_strategy.py
git -c user.name=bloom8262 -c user.email=bloom8262@users.noreply.github.com commit -m "feat(paper): 账户支持统一策略 id（扫描策略可入池）+ 执行模式列迁移

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 5: 批量回测按 id 子集启动

**Files:**
- Modify: `backtest/app/batch/runner.py:95-138`（run_batch/_select_strategies/_run_batch_inner）
- Modify: `backtest/app/batch/service.py:246-262`（start_batch 透传）
- Modify: `backtest/app/api/batch_api.py:224-242`（解析 strategy_ids）
- Test: `backtest/tests/test_batch_subset.py`

- [ ] **Step 1: 写失败测试**

fixture 复用 `test_strategy_batch.py` 的 tmp/batch 模式；关键用例：

```python
    def test_select_by_strategy_ids(self):
        # 3 个 runnable batch 策略 + registry 登记；
        # runner.run_batch(strategy_ids=[<uuid1>, <uuid3>]) →
        # 只执行对应 2 个（mock run_one 记录调用序列）
        ...

    def test_workspace_rqalpha_strategy_via_registry(self):
        # 工作台 rqalpha 策略登记后，strategy_ids 提交其 uuid →
        # run_one 收到 {"engine": "rqalpha", "source_text": <文件代码>, ...}
        # （mock 子进程，断言 run_one 入参带 engine 与直通源码）
        ...

    def test_api_start_with_strategy_ids(self):
        # POST /api/batch/start {"strategy_ids": [...]} →
        # service.start_batch 收到解析后的 batch id 列表；
        # 非法 uuid → 400；strategy_ids 与 only_failed 同时提交 → 400 二选一
        ...
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd backtest && .venv/bin/python -m unittest discover -s tests -p "test_batch_subset.py" -v`
Expected: FAIL（run_batch 不接受 strategy_ids）

- [ ] **Step 3: runner 支持子集与双引擎**

`runner.py` 变更：

```python
    def run_batch(self, *, only_failed: bool = False, limit: int | None = None,
                  batch_tag: str | None = None, max_workers: int = 1,
                  strategy_ids: list[str] | None = None) -> dict:
        ...
            return self._run_batch_inner(only_failed=only_failed, limit=limit,
                                         batch_tag=tag, max_workers=max_workers,
                                         strategy_ids=strategy_ids)

    def _select_strategies(self, only_failed: bool, limit: int | None,
                           strategy_ids: list[str] | None = None) -> list[dict]:
        if strategy_ids:
            # 统一 id（登记表）→ 可执行策略 dict 列表（保序）
            from app.batch.registry import get_by_id
            selected = []
            for sid in strategy_ids:
                with self._tx() as db:
                    reg = get_by_id(db, sid)
                    if not reg:
                        raise ValueError(f"策略不存在: {sid}")
                    if reg["classification"] != "runnable":
                        raise ValueError(
                            f"策略 {reg['name']} 不可运行（{reg['classification']}）")
                    if reg["ref_type"] == "workspace_file":
                        from app.backtest.services.runner import load_strategy
                        from app.batch.registry import detect_engine
                        code = load_strategy(reg["ref_id"])
                        selected.append({
                            "id": reg["ref_id"], "name": reg["name"],
                            "engine": detect_engine(code), "source_text": code,
                            "features": {}, "registry_id": reg["id"],
                        })
                    else:
                        row = db.fetchone(
                            "SELECT * FROM batch_strategies WHERE id = ?",
                            (reg["ref_id"],))
                        if not row:
                            raise ValueError(f"扫描策略缺失: {reg['ref_id']}")
                        item = dict(row)
                        import json as _json
                        item["features"] = _json.loads(item.get("features") or "{}")
                        item["engine"] = reg["engine"]
                        item["registry_id"] = reg["id"]
                        selected.append(item)
            return selected
        # ……以下保持原 only_failed/limit 全量逻辑不动（现有代码）……
```

`run_one(strategy, batch_tag=...)`：入口按 `strategy.get("engine")` 分支——`"jq"` 走现有 wrapper 路径不变；`"rqalpha"` 时跳过 jq 包装，`source_text`（或按 `id` 读 `load_strategy`）原样写入 job 目录 `strategy.py`，其余 config.yml/job 登记/指标提取逻辑复用。实现前先读 `runner.py` 的 `run_one` 与 `wrapper_gen.py:17-52`，以最小 diff 增加分支：jq 路径与 rqalpha 路径只差 `strategy.py` 内容来源（包装体 vs 原文）。

`service.py` `start_batch` 增参 `strategy_ids: list[str] | None = None`，透传给 `runner.run_batch(..., strategy_ids=strategy_ids)`；cfg 快照逻辑不动。

`batch_api.py` `api_start_batch` 增：

```python
    strategy_ids = data.get('strategy_ids')
    if strategy_ids:
        if only_failed:
            return _error(400, "strategy_ids 与 only_failed 二选一")
        if not isinstance(strategy_ids, list) or not all(
                isinstance(x, str) and x.strip() for x in strategy_ids):
            return _error(400, "strategy_ids 必须是非空字符串数组")
```

并透传；`ValueError`（策略不存在/不可运行）捕获为 `_error(400, str(exc))`——注意现在 `_worker` 内异常只进日志，需把「解析校验」提前到 `start_batch` 调用点同步做：在 `start_batch` 内 `strategy_ids` 提供时先调用 `_select_strategies` 的同名校验逻辑（抽成模块函数 `validate_strategy_ids(ids)` 供 service 与 runner 共用），校验失败直接 raise `BatchServiceError` → API 层已有 409；把 API 对这种情况的返回码保持 409 即可（前端展示 error 文案）。

- [ ] > **后续留白（T5 审查裁定）**：工作台策略 run 的「单策略重跑」暂返回 409 引导走策略中心批量启动；完整支持（登记表 uuid 反查 + `_select_by_registry_ids([uuid])` 复用直通）随计划 B 或后续小任务落地。

> **执行期裁决（T5，实现方发现）**：`list_runs`/`get_run`/latest 汇总对 batch_strategies 是 INNER JOIN，工作台（created/imported）策略的 run 会在批量列表隐形。修法：改 LEFT JOIN + `LEFT JOIN strategies ws ON ws.ref_type='workspace_file' AND ws.ref_id=r.strategy_id`，名称 `COALESCE(s.name, ws.name, r.strategy_id)`；count 与 rows 查询 JOIN 结构必须一致；q 搜索用同一 COALESCE；`?folder=` 仅命中语料行（语义正确）。

**Step 4: 跑测试 + 存量回归**

Run: `cd backtest && .venv/bin/python -m unittest discover -s tests -p "test_batch_subset.py tests/test_strategy_batch.py" -v`
Expected: PASS（全量/only_failed 行为不变）

- [ ] **Step 5: Commit**

```bash
git add backtest/app/batch/ backtest/app/api/batch_api.py backtest/tests/test_batch_subset.py
git -c user.name=bloom8262 -c user.email=bloom8262@users.noreply.github.com commit -m "feat(batch): 批量回测支持按统一策略 id 子集启动（rqalpha 策略直通）

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 6: 前端 api/strategies.js + 策略管理页改造

**Files:**
- Create: `frontend/src/api/strategies.js`
- Create: `frontend/src/components/AddPaperModal.vue`
- Modify: `frontend/src/pages/StrategiesIndex.vue`
- Modify: `frontend/src/pages/StrategyBatch.vue`、`frontend/src/pages/PaperTrading.vue`

- [ ] **Step 1: api/strategies.js**（模式对齐 `api/batch.js`）

```javascript
import axiosInstance from '@/utils/axios';

const PREFIX = '/api/strategies';

export function listStrategies(params = {}) {
  return axiosInstance.get(PREFIX, { params }).then((res) => res.data);
}
export function createStrategy(payload) {
  return axiosInstance.post(PREFIX, payload).then((res) => res.data);
}
export function importStrategy(payload) {
  return axiosInstance.post(`${PREFIX}/import`, payload).then((res) => res.data);
}
export function scanStrategies(payload = {}) {
  return axiosInstance.post(`${PREFIX}/scan`, payload).then((res) => res.data);
}
export function getStrategy(id) {
  return axiosInstance.get(`${PREFIX}/${encodeURIComponent(id)}`).then((res) => res.data);
}
export function deleteStrategy(id) {
  return axiosInstance.delete(`${PREFIX}/${encodeURIComponent(id)}`).then((res) => res.data);
}
export function startBatch(payload) {
  return axiosInstance.post('/api/batch/start', payload).then((res) => res.data);
}
```

- [ ] **Step 2: AddPaperModal.vue（策略管理 / 批量结果共用）**

props：`show`、`strategy`（登记表行：`{id, name, engine, classification}`）；emits：`close`、`created`（返回账户）。表单字段：账户名（默认 `<策略名>-模拟`）、初始资金、执行频率（`daily`｜`minute`｜`tick`；minute/tick 选项文案注明「盘中引擎即将上线，创建后先按日执行」——**B 计划交付前 minute/tick 选项 disabled，仅 daily 可选**）、成交价模式（close/open）、佣金/印花税/滑点、T+1、起始日期（默认今日）。提交 `POST /api/paper/accounts`（`api/paper.js` 已有 create 封装，payload 含 `strategy_uuid: strategy.id` + 上述字段）。校验失败展示后端 error 文案（400/409）。UI 结构复用 `PaperTrading.vue` 现有创建弹窗的表单样式。

- [ ] **Step 3: StrategiesIndex.vue 改造**

数据源从 `api/backtest.js` 的 `listStrategies`（工作台文件）切到 `api/strategies.js`（登记表），保留现页样式：

1. 列：`选择框｜名称｜来源徽章（新建/导入/扫描）｜引擎徽章（rqalpha/聚宽）｜可运行性（runnable 绿/needs_review 橙/unsupported 红/not_strategy 灰，unsupported 悬浮显示 reasons）｜更新时间｜操作`。
2. 操作列：查看（跳编辑/详情：workspace_file → 现有 StrategyEditor；scanned → 现有 batch 策略详情）、单策略回测（runnable only；scanned 走 `batchApi.runStrategy`，created/imported 走登记表 uuid → `startBatch({strategy_ids:[id]})`）、**加入模拟实盘**（runnable only，打开 AddPaperModal）、删除（走 `deleteStrategy(uuid)`；scanned 删除时弹确认文案「仅解除登记，重新扫描会再收录」）。
3. 勾选：现有 checkbox 状态复用；「批量回测」按钮（选中 ≥1 且全部 runnable 才可用）→ 弹窗（日期区间默认空=后端默认、初始资金默认 1000000）→ `startBatch({ strategy_ids, start_date?, end_date?, cash? })` → 成功后 `router.push('/batch')`。批量删除逻辑改为循环 `deleteStrategy`。
4. 页头：`新建`（现有模板逻辑保留，改调 `createStrategy({name, code})`）、`导入`（弹窗：服务器路径输入 → `importStrategy({path})`，展示返回的 classification/reasons）、`扫描收录`（弹窗：source_dir 输入，逻辑从 StrategyBatch.vue 的扫描弹窗搬移，调 `scanStrategies`）、`刷新`。
5. 列表筛选：来源/可运行性下拉 + 名称搜索（走 listStrategies params）。
6. 旧 `api/backtest.js listStrategies` 的页面引用（如 PaperTrading 下拉）暂不切换，Task 7 后 PaperTrading 预填走统一 id。

- [ ] > **T4 观察（T6 处理）**：batch 账户物化出的 `strategies/jq_<hex>.py` 会被 sync 作为 workspace_file 登记，列表出现 `jq_<hex>` 名称行。T6 列表对 `name` 匹配 `^jq_[0-9a-f]{32}$` 的行折叠显示（徽章「模拟实盘镜像」，隐藏删除按钮以外的操作），不做后端改动。

**Step 4: PaperTrading.vue 预填 + StrategyBatch.vue 入口**

- `PaperTrading.vue`：`onMounted` 读 `route.query.strategy`（统一 id）→ 打开创建弹窗、策略选择器锁定为该策略（展示名从登记表拉取）；payload 用 `strategy_uuid`。
- `StrategyBatch.vue`：回测结果 tab 每行加「加入模拟实盘」按钮（`status in (success,no_trade)` 显示）→ `getStrategyByRun(run)`：结果行已含 `strategy_id`（batch 行 id），需统一 id——`api/strategies.js` 加 `getStrategy` 按 ref 反查：后端 `GET /api/strategies?ref_id=`（Task 3 列表接口补 `ref_id`+`ref_type` 过滤参数，1 行 where 条件）→ 拿 uuid → AddPaperModal。

- [ ] **Step 5: 构建校验**

Run: `cd frontend && npm run build`
Expected: 构建成功无未引用变量/导入错误

- [ ] **Step 6: Commit**

```bash
git add frontend/src/api/strategies.js frontend/src/components/AddPaperModal.vue frontend/src/pages/StrategiesIndex.vue frontend/src/pages/StrategyBatch.vue frontend/src/pages/PaperTrading.vue
git -c user.name=bloom8262 -c user.email=bloom8262@users.noreply.github.com commit -m "feat(web): 策略管理统一入口（登记表列表/子集批量回测/加入模拟实盘/导入/扫描收录）

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 7: 端到端验证 + 文档

**Files:**
- Modify: `docs/strategy-batch.md`、`docs/paper-trading.md`（新入口/新 API 补记）

- [ ] **Step 1: 后端全量测试**

Run: `cd backtest && .venv/bin/python -m unittest discover -s tests -p "test_*.py" -q`
Expected: 无新增失败（基线已知 5 个既有失败：test_login_api 2 errors + test_backtest_strategies_api 3 failures，勿修）

- [ ] **Step 2: 本地起服务冒烟（不重启 Docker；本地 gunicorn dev 流程按现有方式）**

1. 打开策略管理：登记表数据齐（created/scanned 徽章正确、unsupported 有原因悬浮）；
2. 勾选 2 个 runnable → 批量回测弹窗 → 启动 → 批量页进度只跑这 2 个；
3. 扫描策略行「加入模拟实盘」→ daily 账户创建成功 → `/paper` 列表出现且补跑出净值（jq_replay 路径）；
4. 导入一个服务器路径 .py（含 initialize）→ 列表出现 source=导入、引擎=聚宽；
5. 删除一个 scanned 策略 → 列表消失、语料库文件仍在、重扫后回归。

- [ ] **Step 3: 文档补记**

`docs/strategy-batch.md`：`/start` 增 `strategy_ids` 说明；扫描入口迁移注记。
`docs/paper-trading.md`：创建 payload 增 `strategy_uuid`/`execution_mode`/窗口字段；注明 minute/tick 为 B 计划范围、当前按 daily 执行。

- [ ] **Step 4: Commit**

```bash
git add docs/strategy-batch.md docs/paper-trading.md
git -c user.name=bloom8262 -c user.email=bloom8262@users.noreply.github.com commit -m "docs: 统一策略入口与批量子集/模拟实盘扩展字段说明

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

## 计划 A 执行残留尾项（审查裁定不阻塞，随计划 B 或后续小任务处理）

1. 熔断 stopped 分支（连续失败阈值）零测试覆盖；`_run_batch_inner` 空选择 idle 收尾不清 `current_strategy_id`（runner.py，M-8 同类）。
2. `latest_run_by_strategy`/`get_strategy_runs` 的 `ORDER BY started_at DESC` 无 id tie-break（同秒并列序不定，M-2 同类、危害小）。
3. 并行模式 `_run_one_task` 子线程无 Flask context → 每次 init 的 sync_registry 打「registry sync failed」traceback（被 db.py 有意吞掉，功能无损；修复=线程内重建 app context）。既有问题，e0a2c28 同形。→ **已修（计划 B T12 `fd1d9b7`）**：根因是 sync 采集 workspace_file 引用必经 `services/runner._base_dir`（需 app context）；T12 给 `_base_dir` 加 config→env 两级兜底后无 ctx 线程 sync 可完成，`test_plan_b_residuals` 钉。当初「线程重建 context」只是猜测性修法，未采用。
4. 工作台策略「单策略重跑」完整支持：登记表 uuid 反查 + `_select_by_registry_ids([uuid])` 复用直通（当前 409 引导）。
5. `sync_registry` O(M²) 热路径（大语料库首扫）：`batch_transaction` 加 `init=False` 或 sync 增量化（T2 M-1 注释同源）。→ **已修（计划 B T12 `fd1d9b7`）**：sync 头部一次 existing_map 快照（O(M)），bulk fetchall 恰 1 次钉；c0da3dd 分类保留语义经变异证活。
6. jq_compat.py:735 `open().read()` 未关闭（ResourceWarning）。
7. paper 账户删除后 `jq_<ref>.py`/txt 文件与镜像登记行泄漏（引用计数清理，计划 B）。→ **已修（计划 B T12 `fd1d9b7`）**：delete_account 清 7 表 + `_cleanup_jq_mirror` 共享引用计数（两账户共镜像删一存一/最后引用三件套齐删，变异红证）。
8. 前端：`.btn/.text-input/.inline-error` 等样式三处复制、StrategiesIndex 内联 4 弹窗可拆分、AddPaperModal 与 PaperTrading 自带表单两套并存（payload 字段差异：min_commission/auto_run）、`api/batch.js scanCorpus` 死导出。
9. （e7ef600 审查 I-1）配置日期未零填充（如 `2026-9-1`）时字典序比较误报倒置 409：service.py:327 / runner.py:170,398 比较前应 strptime 归一化（解析失败回落字符串比较）。仓库默认配置均零填充，条件性。→ 已修（6516a83 `range_inverted`，变异验证通过）。
10. （e7ef600 审查 Minor）runs_index 4 写入点覆盖值无测试钉（M-3）；nan/inf cash 拒绝无测试钉（M-4）；service 守卫对字符串 cash 抛 TypeError→500（M-1）；负数配置 cash 未守卫（M-2）；默认值三处重复（M-7）；并行模式 override 无测试（M-4'）；scan 副作用先于倒置 409（M-6）。→ M-1/M-2/M-4 已修（6516a83/68688e3）；M-3 首钉在 e2e 路径失效（构造==覆盖不可区分），T7 复审后补 runner 级钉；M-6/M-7/M-4' 留后续。
11. （c3651f8 复审 Minor）`handleBatchDelete` 早退分支不复位 `pendingSkipCount`（StrategiesIndex.vue:932-936），污染下次单删提示——一行复位。→ 已修（7d79f50）。
12. `/api/strategies` DELETE workspace_file 只删 `.py` 不删配套 `.meta.json`（T7 冒烟发现；测试残留已手动清理）。→ **已修（计划 B T12 `fd1d9b7`）**：workspace 分支同删 `.meta.json`（异常留 WARNING），用例钉双删。
13. T7 冒烟 force 重扫使 35 个语料策略由旧扫描器的 runnable 改判 unsupported（数据与当前 HEAD 扫描器对齐，裁定非破坏）——抽查 1-2 个确认改判合理即可。→ **已抽查（2026-12-16）**：随机 2 例——①「北上资金最佳持股时间」实测第 35 行 `print '...'`（Python 2 语法，py3 必语法错）；②「7年40倍扩容50只」理由=分钟级数据请求（批量为日线频率），均与规则一致，改判合理，关闭。
14. （T7 复审 Minor 残留）service 直调面 `inf` cash 未守卫（API 层已拒，MIN-2）；`rerun_strategy` 路径无 cash 守卫（MIN-3）；runs_index FAILED/RUNNING 写入点无覆盖值钉。→ 后续测试/守卫补强批。
15. （终审 Minor）`engine_for_account` 应用内暂无消费（T4 为计划 B 预留的前向接口，非事故）——计划 B runner 接线时消费或删除。
16. （终审信息性）mariadb 迁移仅代码对称性核对，缺服务器实证（Docker 禁动约束）——NAS 恢复/下次 mariadb 环境可用时跑一次旧 schema 升级验证。→ **已实证（2026-12-16，NAS mariadb 只读核查）**：旧库经 backend 启动迁移成功——`batch_strategies.registry_removed` TINYINT NOT NULL DEFAULT 0 已由 ALTER 路径补上；`strategies` 新表与 `registry.py` DDL 逐列一致（PK/`uk_strategies_ref`/`idx_strategies_source` 全在）；数据面 697 行登记（created 3 / scanned 694；jq 分类 runnable 89、needs_review 26、not_strategy 103、unsupported 476），`batch_strategies` 694 行、墓碑 0。无遗留。
17. （终审 Important #1/#2 已修注记）sync 覆写 imported classification、批量页 workspace run 加入模拟实盘死路——随终审修复批提交，回归钉已设。

## Self-Review 结论

- Spec 覆盖：§3 登记表=T1-3；§4 策略管理页+批量子集=T5-6；§5 加入模拟实盘（daily 范围）=T4/T6/T7；minute/tick 执行、数据对接、runner 属计划 B，本计划只落列不消费（T4 Step 3 已注明）。
- 类型一致性：`strategy_uuid` 全链路命名一致；`detect_engine` 返回 `'jq'|'rqalpha'` 与登记表 DDL `engine` 列取值一致；`run_one` 入参 `engine` 字段在 T5 Step 3 定义、Step 3 分支消费。
- 已知留白（执行时需现场确认，均已给出确认命令）：`jq_replay.replay_account` 内部加载策略方式（T4 Step 6 grep）、`wrapper_gen` 包装体细节（T5 Step 3 先读后改）、`test_backtest_strategies_api.py` 的 auth fixture 形态（T3 Step 1 先读）。
