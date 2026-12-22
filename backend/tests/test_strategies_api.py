# -*- coding: utf-8 -*-
"""统一策略登记 REST 层（/api/strategies）测试。

fixture 对齐 test_backtest_strategies_api.py（Flask() + blueprint 注册 +
JWT auth），另加环境变量隔离：batch.sqlite3 路径由 BACKTEST_BATCH_DB_PATH /
BACKTEST_BASE_DIR 解析（app.batch.db.get_batch_db_path），必须指 tmp，
绝不写仓库 .local_storage。
"""
import os
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt
from flask import Flask

from app.api.strategies_api import bp_strategies

RQALPHA_CODE = "from rqalpha.api import *\n\n\ndef init(context):\n    pass\n"
JQ_CODE = "from jqdata import *\n\n\ndef initialize(context):\n    pass\n"


class StrategiesApiTestCase(unittest.TestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.base_dir = Path(self._tmpdir.name)
        self.db_path = self.base_dir / "batch.sqlite3"
        # batch 库路径走环境变量（get_batch_db_path），工作台目录走 app config
        self._old_env = {}
        for key, value in (("BACKTEST_BASE_DIR", str(self.base_dir)),
                           ("BACKTEST_BATCH_DB_PATH", str(self.db_path))):
            self._old_env[key] = os.environ.get(key)
            os.environ[key] = value

        app = Flask(__name__)
        app.config.update(
            DB_TYPE="sqlite",
            BACKTEST_BASE_DIR=str(self.base_dir),
            RQALPHA_BUNDLE_PATH="/tmp",
            SECRET_KEY="test-secret",
            # 允许根之一（path_guard.allowed_path_roots）：指向临时目录，
            # 令既有 import/scan fixture（base_dir 下）落在 containment 子树内
            BATCH_SOURCE_DIR=str(self.base_dir),
            TESTING=True,
            # 本基座钉 401/403 鉴权语义：显式打开鉴权开关
            # （生产默认 AUTH_ENABLED=false 免登录）
            AUTH_ENABLED=True,
        )
        app.register_blueprint(bp_strategies)
        self.app = app
        self.client = app.test_client()

    def tearDown(self):
        for key, value in self._old_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self._tmpdir.cleanup()

    def _auth_headers(self, *, is_admin: bool = True) -> dict:
        token = jwt.encode(
            {"user_id": 1, "is_admin": is_admin,
             "exp": datetime.now(timezone.utc) + timedelta(hours=1)},
            self.app.config["SECRET_KEY"], algorithm="HS256")
        return {"Authorization": token}

    def _seed(self, rows):
        """直接调 registry 函数造登记行（不经过文件落盘/扫描）。"""
        from app.batch.db import batch_transaction
        from app.batch.registry import upsert_registry
        with self.app.app_context(), batch_transaction() as db:
            for spec in rows:
                upsert_registry(db, engine="jq" if spec["source"] == "scanned"
                                else "rqalpha", **spec)

    def _query(self, sql, params=()):
        """直读 batch.sqlite3——绕过 batch_transaction 的 sync_registry，
        避免已删登记行被同步复活后再断言。"""
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        try:
            return [dict(r) for r in conn.execute(sql, params)]
        finally:
            conn.close()


class StrategiesApiListTestCase(StrategiesApiTestCase):
    def test_list_pagination_filters(self):
        self._seed([
            {"name": "alpha_mom", "source": "created",
             "ref_type": "workspace_file", "ref_id": "alpha_mom"},
            {"name": "beta_dual", "source": "created",
             "ref_type": "workspace_file", "ref_id": "beta_dual"},
            {"name": "jq_scanned", "source": "scanned",
             "ref_type": "batch_strategy", "ref_id": "b-scan-1"},
        ])

        # source 过滤
        resp = self.client.get("/api/strategies?source=created",
                               headers=self._auth_headers())
        self.assertEqual(resp.status_code, 200)
        payload = resp.get_json()
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["total"], 2)
        self.assertEqual({i["name"] for i in payload["items"]},
                         {"alpha_mom", "beta_dual"})

        # classification 过滤（三种来源均默认 runnable）
        resp = self.client.get("/api/strategies?classification=runnable",
                               headers=self._auth_headers())
        self.assertEqual(resp.get_json()["total"], 3)

        # q 模糊匹配（LOWER，大小写不敏感）
        resp = self.client.get("/api/strategies?q=ALPHA",
                               headers=self._auth_headers())
        items = resp.get_json()["items"]
        self.assertEqual([i["name"] for i in items], ["alpha_mom"])

        # ref_type/ref_id 反查（Task 6 前端「从扫描记录跳登记」依赖）
        resp = self.client.get(
            "/api/strategies?ref_type=batch_strategy&ref_id=b-scan-1",
            headers=self._auth_headers())
        payload = resp.get_json()
        self.assertEqual(payload["total"], 1)
        self.assertEqual(payload["items"][0]["name"], "jq_scanned")
        self.assertEqual(payload["items"][0]["source"], "scanned")

        # 分页：limit 截断但 total 不变；offset 续页
        resp = self.client.get("/api/strategies?limit=2",
                               headers=self._auth_headers())
        payload = resp.get_json()
        self.assertEqual(payload["total"], 3)
        self.assertEqual(len(payload["items"]), 2)
        resp = self.client.get("/api/strategies?limit=2&offset=2",
                               headers=self._auth_headers())
        self.assertEqual(len(resp.get_json()["items"]), 1)

    def test_list_limit_guards(self):
        # limit=0 → 空页但 total 不变；负数钳制到 0（负 LIMIT 在 mariadb
        # 是语法错误，sqlite 是无上限——两边都必须返回空页而非 500/全量）
        self._seed([{"name": "alpha_mom", "source": "created",
                     "ref_type": "workspace_file", "ref_id": "alpha_mom"}])
        resp = self.client.get("/api/strategies?limit=0",
                               headers=self._auth_headers())
        payload = resp.get_json()
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(payload["items"], [])
        self.assertEqual(payload["total"], 1)
        resp = self.client.get("/api/strategies?limit=-5",
                               headers=self._auth_headers())
        payload = resp.get_json()
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(payload["items"], [])

    def test_list_corrupt_reasons_degrade(self):
        # M-6：batch 行 reasons 为损坏 JSON 时列表不炸，降级为 []
        corpus = self.base_dir / "corpus"
        corpus.mkdir()
        src = corpus / "broken.py"
        src.write_text(JQ_CODE, encoding="utf-8")
        from app.batch.db import batch_transaction
        from app.batch.registry import upsert_from_batch_row
        with self.app.app_context(), batch_transaction() as db:
            db.replace_into(
                "batch_strategies",
                ["id", "source_path", "folder", "name", "ext", "file_size",
                 "classification", "reasons", "features", "scanned_at",
                 "updated_at"],
                ("b-bad", str(src), "corpus", "broken", ".py",
                 src.stat().st_size, "runnable", '{"broken', "{}",
                 "2026-12-15T00:00:00", "2026-12-15T00:00:00"))
            upsert_from_batch_row(db, "b-bad")
        resp = self.client.get("/api/strategies?ref_id=b-bad",
                               headers=self._auth_headers())
        self.assertEqual(resp.status_code, 200)
        items = resp.get_json()["items"]
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["reasons"], [])

    def test_sync_sweeps_tombstoned_registry_rows(self):
        # I-1 回归：手动种不一致终态（墓碑=1 与登记行并存——并发
        # delete/sync 竞态的产物）→ 下次 sync 自愈清扫登记行
        corpus = self.base_dir / "corpus"
        corpus.mkdir()
        src = corpus / "race.py"
        src.write_text(JQ_CODE, encoding="utf-8")
        from app.batch.db import batch_transaction
        from app.batch.registry import upsert_from_batch_row
        with self.app.app_context(), batch_transaction() as db:
            db.replace_into(
                "batch_strategies",
                ["id", "source_path", "folder", "name", "ext", "file_size",
                 "classification", "reasons", "features", "scanned_at",
                 "updated_at"],
                ("b-race", str(src), "corpus", "race", ".py",
                 src.stat().st_size, "runnable", "[]", "{}",
                 "2026-12-15T00:00:00", "2026-12-15T00:00:00"))
            upsert_from_batch_row(db, "b-race")
            db.execute("UPDATE batch_strategies SET registry_removed = 1"
                       " WHERE id = 'b-race'")
            sid = db.fetchone(
                "SELECT id FROM strategies WHERE ref_id = 'b-race'")["id"]
        # GET 列表（其事务触发 sync_registry）→ 清扫后登记行消失
        resp = self.client.get("/api/strategies?ref_id=b-race",
                               headers=self._auth_headers())
        self.assertEqual(resp.get_json()["total"], 0)
        self.assertEqual(self._query(
            "SELECT id FROM strategies WHERE id = ?", (sid,)), [])
        # batch 行与语料文件不受清扫影响
        self.assertEqual(len(self._query(
            "SELECT id FROM batch_strategies WHERE id = 'b-race'")), 1)
        self.assertTrue(src.is_file())

    def test_list_requires_auth(self):
        resp = self.client.get("/api/strategies")
        self.assertEqual(resp.status_code, 401)


class StrategiesApiCrudTestCase(StrategiesApiTestCase):
    def test_create_get_delete_workspace(self):
        resp = self.client.post("/api/strategies",
                                json={"name": "my_mom", "code": RQALPHA_CODE},
                                headers=self._auth_headers())
        self.assertEqual(resp.status_code, 201)
        payload = resp.get_json()
        self.assertTrue(payload["ok"])
        strategy = payload["strategy"]
        self.assertEqual(strategy["name"], "my_mom")
        self.assertEqual(strategy["source"], "created")
        self.assertEqual(strategy["engine"], "rqalpha")
        sid = strategy["id"]
        self.assertTrue((self.base_dir / "strategies" / "my_mom.py").is_file())

        # 详情含源码（resolve_source）
        resp = self.client.get(f"/api/strategies/{sid}",
                               headers=self._auth_headers())
        self.assertEqual(resp.status_code, 200)
        detail = resp.get_json()["strategy"]
        self.assertEqual(detail["id"], sid)
        self.assertEqual(detail["code"], RQALPHA_CODE)

        # 删除：登记表行与工作台文件同时消失
        resp = self.client.delete(f"/api/strategies/{sid}",
                                  headers=self._auth_headers())
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.get_json()["ok"])
        self.assertEqual(self._query(
            "SELECT id FROM strategies WHERE id = ?", (sid,)), [])
        self.assertFalse((self.base_dir / "strategies" / "my_mom.py").exists())

    def test_create_missing_fields_400(self):
        for payload in ({}, {"name": "x"}, {"code": "print(1)"}):
            resp = self.client.post("/api/strategies", json=payload,
                                    headers=self._auth_headers())
            self.assertEqual(resp.status_code, 400)
            self.assertFalse(resp.get_json()["ok"])

    def test_detail_unknown_id_404(self):
        resp = self.client.get("/api/strategies/no-such-id",
                               headers=self._auth_headers())
        self.assertEqual(resp.status_code, 404)
        self.assertFalse(resp.get_json()["ok"])

    def test_delete_unknown_id_404(self):
        resp = self.client.delete("/api/strategies/no-such-id",
                                  headers=self._auth_headers())
        self.assertEqual(resp.status_code, 404)

    def test_import_from_path(self):
        src_dir = self.base_dir / "incoming"
        src_dir.mkdir()
        src = src_dir / "imported_demo.py"
        src.write_text(JQ_CODE, encoding="utf-8")
        from app.batch.static_scan import scan_file
        expected = scan_file(str(src))

        resp = self.client.post("/api/strategies/import",
                                json={"path": str(src)},
                                headers=self._auth_headers())
        self.assertEqual(resp.status_code, 201)
        payload = resp.get_json()
        self.assertTrue(payload["ok"])
        strategy = payload["strategy"]
        self.assertEqual(strategy["name"], "imported_demo")
        self.assertEqual(strategy["source"], "imported")
        self.assertEqual(strategy["engine"], "jq")
        self.assertEqual(payload["classification"], expected["classification"])
        self.assertEqual(payload["reasons"], expected["reasons"])
        # 代码复制进工作台 strategies/
        self.assertTrue(
            (self.base_dir / "strategies" / "imported_demo.py").is_file())
        row = self._query(
            "SELECT * FROM strategies WHERE ref_id = 'imported_demo'")[0]
        self.assertEqual(row["source"], "imported")
        self.assertEqual(row["ref_type"], "workspace_file")

        # M-5a 变异护栏：GET 列表（其事务触发 sync_registry）后 source 仍为
        # "imported"——防「source 进 sync UPDATE 列」式重构把它改回 "created"
        resp = self.client.get("/api/strategies?ref_id=imported_demo",
                               headers=self._auth_headers())
        items = resp.get_json()["items"]
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["source"], "imported")

        # imported 删除回归：登记行与工作台文件同时消失（同 created 语义）
        resp = self.client.delete(f"/api/strategies/{strategy['id']}",
                                  headers=self._auth_headers())
        self.assertEqual(resp.status_code, 200)
        resp = self.client.get(f"/api/strategies/{strategy['id']}",
                               headers=self._auth_headers())
        self.assertEqual(resp.status_code, 404)
        self.assertFalse(
            (self.base_dir / "strategies" / "imported_demo.py").exists())

    def test_import_not_strategy_survives_sync_and_blocks_batch(self):
        # 终审 I-1：sync 工作区分支不得把已存在行的 classification 覆回
        # 默认 "runnable"——imported 的静态判定（此处 not_strategy）经
        # 任何一次 batch_transaction open（GET 列表触发 sync_registry）
        # 必须原样保留，批量子集校验持续拒绝
        src_dir = self.base_dir / "incoming"
        src_dir.mkdir()
        src = src_dir / "note_probe.py"
        src.write_text("# 研究笔记\nprint('hello')\n", encoding="utf-8")
        resp = self.client.post("/api/strategies/import",
                                json={"path": str(src)},
                                headers=self._auth_headers())
        self.assertEqual(resp.status_code, 201)
        payload = resp.get_json()
        self.assertEqual(payload["classification"], "not_strategy")
        sid = payload["strategy"]["id"]
        # GET 列表（其事务触发 sync_registry 全量同步）
        resp = self.client.get("/api/strategies?ref_id=note_probe",
                               headers=self._auth_headers())
        items = resp.get_json()["items"]
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["classification"], "not_strategy")
        row = self._query(
            "SELECT classification FROM strategies WHERE id = ?", (sid,))[0]
        self.assertEqual(row["classification"], "not_strategy")
        # 批量 validate 仍拒（classification 被覆回 runnable 即放行 → 红）
        from app.batch.db import batch_transaction
        from app.batch.runner import validate_strategy_ids
        with self.app.app_context(), batch_transaction() as db:
            with self.assertRaises(ValueError) as ctx:
                validate_strategy_ids([sid], db=db)
        self.assertIn("not_strategy", str(ctx.exception))

    def test_import_missing_file_400(self):
        resp = self.client.post(
            "/api/strategies/import",
            json={"path": str(self.base_dir / "nope.py")},
            headers=self._auth_headers())
        self.assertEqual(resp.status_code, 400)

    def test_scan_endpoint_delegates(self):
        corpus = self.base_dir / "corpus"
        (corpus / "sub").mkdir(parents=True)
        (corpus / "s1.py").write_text(JQ_CODE, encoding="utf-8")
        (corpus / "sub" / "s2.py").write_text(
            "from jqdata import *\n\n\ndef initialize(context):\n"
            "    set_order_cost(OrderCost(0, 0, 0, 0), type='stock')\n",
            encoding="utf-8")
        resp = self.client.post("/api/strategies/scan",
                                json={"source_dir": str(corpus)},
                                headers=self._auth_headers())
        self.assertEqual(resp.status_code, 200)
        payload = resp.get_json()
        self.assertTrue(payload["ok"])
        stats = payload["stats"]
        self.assertEqual(stats["new"], 2)
        # 登记表 scanned 行数与扫描入库数一致（scan_corpus 增量登记）
        self.assertEqual(len(self._query(
            "SELECT id FROM strategies WHERE source = 'scanned'")),
            stats["new"])
        self.assertEqual(len(self._query(
            "SELECT id FROM strategies WHERE ref_type = 'batch_strategy'")),
            stats["new"])
        self.assertEqual(len(self._query("SELECT id FROM batch_strategies")),
                         stats["new"])

    def test_delete_scanned_keeps_corpus_file(self):
        corpus = self.base_dir / "corpus"
        corpus.mkdir()
        src = corpus / "keepme.py"
        src.write_text(JQ_CODE, encoding="utf-8")
        from app.batch.db import batch_transaction
        from app.batch.registry import upsert_from_batch_row
        with self.app.app_context(), batch_transaction() as db:
            db.replace_into(
                "batch_strategies",
                ["id", "source_path", "folder", "name", "ext", "file_size",
                 "classification", "reasons", "features", "scanned_at",
                 "updated_at"],
                ("b-keep", str(src), "corpus", "keepme", ".py",
                 src.stat().st_size, "runnable", "[]", "{}",
                 "2026-12-15T00:00:00", "2026-12-15T00:00:00"))
            upsert_from_batch_row(db, "b-keep")
            sid = db.fetchone(
                "SELECT id FROM strategies WHERE ref_id = 'b-keep'")["id"]

        resp = self.client.delete(f"/api/strategies/{sid}",
                                  headers=self._auth_headers())
        self.assertEqual(resp.status_code, 200)
        payload = resp.get_json()
        self.assertTrue(payload["ok"])
        self.assertIn("force", payload["note"])

        # 墓碑后语义稳定：GET 列表（其事务会触发 sync_registry）该行仍不出现
        resp = self.client.get(
            "/api/strategies?ref_type=batch_strategy&ref_id=b-keep",
            headers=self._auth_headers())
        self.assertEqual(resp.get_json()["total"], 0)

        # batch_strategies 行保留（回测历史靠 INNER JOIN 它）且已置墓碑；
        # 语料源文件不动
        self.assertTrue(src.is_file())
        batch_row = self._query(
            "SELECT registry_removed FROM batch_strategies"
            " WHERE id = 'b-keep'")
        self.assertEqual(len(batch_row), 1)
        self.assertEqual(batch_row[0]["registry_removed"], 1)

        # force 重扫：REPLACE 重插把墓碑重置回 0 → 重新收录（复活）
        from app.batch.inventory import scan_corpus
        with self.app.app_context():
            scan_corpus(str(corpus), force=True)
        resp = self.client.get(
            "/api/strategies?ref_type=batch_strategy&ref_id=b-keep",
            headers=self._auth_headers())
        payload = resp.get_json()
        self.assertEqual(payload["total"], 1)
        self.assertEqual(payload["items"][0]["source"], "scanned")
        self.assertEqual(payload["items"][0]["ref_id"], "b-keep")


class StrategiesApiPathContainmentTestCase(StrategiesApiTestCase):
    """import/scan 路径收敛：用户输入必须落在允许根（项目根 +
    BATCH_SOURCE_DIR）子树内；越界 400 通用消息且不回显解析路径。"""

    def setUp(self):
        super().setUp()
        # 400 路径在 _tx() 之前返回——先开一次事务初始化库表，
        # 令「未产生登记行」断言可直读 batch.sqlite3
        from app.batch.db import batch_transaction
        with self.app.app_context(), batch_transaction():
            pass

    def _assert_no_path_echo(self, resp, *paths: str) -> None:
        body = resp.get_data(as_text=True)
        for path in paths:
            self.assertNotIn(path, body)
        # macOS /tmp、/etc 等符号链接解析形态也不得回显
        for path in paths:
            self.assertNotIn(os.path.realpath(path), body)

    def test_import_etc_passwd_returns_400_without_echo(self):
        resp = self.client.post(
            "/api/strategies/import",
            json={"path": "/etc/passwd"},
            headers=self._auth_headers())
        self.assertEqual(resp.status_code, 400)
        self.assertFalse(resp.get_json()["ok"])
        self._assert_no_path_echo(resp, "/etc/passwd")
        # 未产生登记行
        self.assertEqual(self._query(
            "SELECT id FROM strategies WHERE name = ?", ("passwd",)), [])

    def test_import_agent_env_returns_400_without_echo(self):
        # 审计上报的真实攻击面：导入家目录机密文件再 GET 详情读明文
        secret = Path.home() / ".meridian" / "agent.env"
        resp = self.client.post(
            "/api/strategies/import",
            json={"path": str(secret)},
            headers=self._auth_headers())
        self.assertEqual(resp.status_code, 400)
        self.assertFalse(resp.get_json()["ok"])
        self._assert_no_path_echo(resp, str(secret))
        self.assertEqual(self._query(
            "SELECT id FROM strategies WHERE name = ?", ("agent.env",)), [])
        self.assertEqual(self._query(
            "SELECT id FROM strategies WHERE ref_id = ?", ("agent",)), [])

    def test_import_tmp_path_returns_400(self):
        # /tmp 不在允许根子树（临时 base_dir 是 /var/folders|/tmp/tmpXXX，
        # 与该固定探测路径无公共子树）
        resp = self.client.post(
            "/api/strategies/import",
            json={"path": "/tmp/bq_containment_probe.py"},
            headers=self._auth_headers())
        self.assertEqual(resp.status_code, 400)
        self._assert_no_path_echo(resp, "/tmp/bq_containment_probe.py")

    def test_import_traversal_outside_roots_returns_400(self):
        # 词法 .. 逃逸（realpath 归一后指向 /etc/passwd）同样拒绝
        escaped = os.path.abspath(os.path.join(
            str(self.base_dir), *[os.pardir] * 12, "etc", "passwd"))
        resp = self.client.post(
            "/api/strategies/import",
            json={"path": escaped},
            headers=self._auth_headers())
        self.assertEqual(resp.status_code, 400)
        self._assert_no_path_echo(resp, "/etc/passwd")

    def test_scan_outside_roots_returns_400(self):
        for source_dir in ("/etc", "/tmp", str(Path.home())):
            with self.subTest(source_dir=source_dir):
                resp = self.client.post(
                    "/api/strategies/scan",
                    json={"source_dir": source_dir},
                    headers=self._auth_headers())
                self.assertEqual(resp.status_code, 400)
                self.assertFalse(resp.get_json()["ok"])
                self._assert_no_path_echo(resp, source_dir)

    def test_import_relative_path_within_project_root_ok(self):
        # 项目根内相对路径（cwd=项目根）正常导入：仓库自身文件作 fixture
        from app.config import project_root
        old_cwd = os.getcwd()
        os.chdir(str(project_root))
        try:
            resp = self.client.post(
                "/api/strategies/import",
                json={"path": "app/config.py"},
                headers=self._auth_headers())
        finally:
            os.chdir(old_cwd)
        self.assertEqual(resp.status_code, 201)
        payload = resp.get_json()
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["strategy"]["name"], "config")
        self.assertEqual(payload["strategy"]["source"], "imported")
        # 代码复制进工作台（临时目录，不污染仓库）
        self.assertTrue(
            (self.base_dir / "strategies" / "config.py").is_file())

    def test_import_non_py_extension_returns_400_without_echo(self):
        # 导入源限定 .py（大小写不敏感）：允许根内 auth.sqlite3/.env.wsgi
        # 等文件不得经 import 外泄；扩展名校验先于 is_file（非 .py 连
        # 存在性都不探测），400 通用消息不回显路径
        from app.config import project_root
        # 1) 项目根内敏感文件名（不依赖其真实存在——扩展名 400 先返回）
        old_cwd = os.getcwd()
        os.chdir(str(project_root))
        try:
            resp = self.client.post(
                "/api/strategies/import",
                json={"path": "auth.sqlite3"},
                headers=self._auth_headers())
        finally:
            os.chdir(old_cwd)
        self.assertEqual(resp.status_code, 400)
        self._assert_no_path_echo(resp, "auth.sqlite3")
        # 未产生登记行
        self.assertEqual(
            self._query("SELECT * FROM strategies WHERE ref_id = 'auth'"), [])
        # 2) BATCH_SOURCE_DIR（允许根）内已存在的非 .py / 无扩展名文件
        for name in ("creds.txt", "noext", "key.pem"):
            with self.subTest(name=name):
                victim = self.base_dir / name
                victim.write_text("SECRET=leak-me\n", encoding="utf-8")
                resp = self.client.post(
                    "/api/strategies/import",
                    json={"path": str(victim)},
                    headers=self._auth_headers())
                self.assertEqual(resp.status_code, 400)
                self._assert_no_path_echo(resp, str(victim))
                body = resp.get_data(as_text=True)
                self.assertNotIn("leak-me", body)
        # 3) 大写 .PY 同等对待（后缀大小写不敏感）→ 正常导入
        upper = self.base_dir / "case_probe.PY"
        upper.write_text(JQ_CODE, encoding="utf-8")
        resp = self.client.post(
            "/api/strategies/import",
            json={"path": str(upper)},
            headers=self._auth_headers())
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(resp.get_json()["strategy"]["name"], "case_probe")

    def test_scan_within_batch_source_dir_ok(self):
        # BATCH_SOURCE_DIR（允许根）内扫描正常——既有前端流程不回归
        corpus = self.base_dir / "corpus_ok"
        corpus.mkdir()
        (corpus / "s1.py").write_text(JQ_CODE, encoding="utf-8")
        resp = self.client.post(
            "/api/strategies/scan",
            json={"source_dir": str(corpus)},
            headers=self._auth_headers())
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.get_json()["ok"])
        self.assertEqual(resp.get_json()["stats"]["new"], 1)


class StrategiesApiAdminGateTestCase(StrategiesApiTestCase):
    """写端点 admin 门槛：create/import/scan/delete 均需 admin（403 +
    "admin role required"，与 runs_api/strategy_files_api 写端点一致）；
    只读 list 对非 admin 仍开放（门槛只拦写、不拦读）。"""

    def setUp(self):
        super().setUp()
        # 403 在 _tx() 之前返回——先开一次事务初始化库表，
        # 令「无副作用」断言可直读 batch.sqlite3
        from app.batch.db import batch_transaction
        with self.app.app_context(), batch_transaction():
            pass

    def test_write_endpoints_non_admin_returns_403(self):
        calls = {
            "create": lambda h: self.client.post(
                "/api/strategies",
                json={"name": "evil_code", "code": "print('x')\n"},
                headers=h),
            "import": lambda h: self.client.post(
                "/api/strategies/import",
                json={"path": "/etc/passwd"},
                headers=h),
            "scan": lambda h: self.client.post(
                "/api/strategies/scan",
                json={"source_dir": "/etc"},
                headers=h),
            "delete": lambda h: self.client.delete(
                "/api/strategies/any-id", headers=h),
        }
        non_admin = self._auth_headers(is_admin=False)
        for label, call in calls.items():
            with self.subTest(endpoint=label):
                resp = call(non_admin)
                self.assertEqual(resp.status_code, 403)
                payload = resp.get_json()
                self.assertFalse(payload["ok"])
                self.assertEqual(payload["error"], "admin role required")
        # 无副作用：未产生登记行（门槛先于一切业务逻辑）
        self.assertEqual(self._query("SELECT * FROM strategies"), [])
        # 只读端点不受门槛影响：非 admin 仍可列表（空表）
        resp = self.client.get("/api/strategies", headers=non_admin)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json()["total"], 0)


if __name__ == "__main__":
    unittest.main()