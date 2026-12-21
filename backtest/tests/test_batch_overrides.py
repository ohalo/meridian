# -*- coding: utf-8 -*-
"""/api/batch/start 显式 start_date/end_date/cash 覆盖测试。

前端批量回测弹窗提交 {strategy_ids, start_date?, end_date?, cash?}：
显式值须覆盖 BATCH_START_DATE/BATCH_END_DATE/BATCH_CASH 配置默认，
未传时行为与基线完全一致。三层覆盖：

- runner：run_batch/_run_batch_inner/run_one 链路显式值优先于构造快照，
  生效到 config.yml/job_meta/batch_runs；start>end（含显式 start >
  构造 end 混合）在落库前抛 ValueError，无线程/无 batch_runs
- service：cfg 快照回写生效值（worker 实际所用），原始覆盖透传
  run_batch；生效区间倒置同步拒绝（BatchServiceError → API 409）
- API：日期格式（YYYY-MM-DD 正则 + 日历合法）与 cash>0 校验 400，
  非法值不触达 service；strategy_ids + start_date 组合端到端
  （test client + 真 service/runner + mock 子进程）

fixture 复用 test_batch_subset._BatchEnvMixin；绝不真跑 rqalpha
子进程（mock subprocess.run / run_one）；测试全部落 tmp。
"""
import json
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import jwt

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# pandas/h5py 预导入与 tmp 隔离 fixture 均由 test_batch_subset 模块级完成
from test_batch_subset import (_BatchEnvMixin, _fake_subprocess_success,
                               RQALPHA_CODE)


def _count_batch_runs() -> int:
    from app.batch.db import batch_transaction
    with batch_transaction() as db:
        return int(db.fetchone(
            "SELECT COUNT(*) AS n FROM batch_runs")["n"])


def _fetch_batch_runs(where: str = "") -> list[dict]:
    from app.batch.db import batch_transaction
    with batch_transaction() as db:
        return [dict(r) for r in db.fetchall(
            f"SELECT * FROM batch_runs {where}")]


class RunnerOverrideTestCase(_BatchEnvMixin, unittest.TestCase):
    """runner 链路：run_batch/run_one 显式值优先于构造快照。

    构造快照基线（_runner()）：2026-01-01 → 2026-02-27，cash 1000000。
    """

    def _capture_fake(self, captured):
        """mock 子进程：捕获 config.yml/job_meta.json，写假 result.pkl。"""
        def _fake(command, cwd=None, **kwargs):
            job_dir = Path(cwd)
            captured["config_yml"] = (job_dir / "config.yml") \
                .read_text(encoding="utf-8")
            captured["job_meta"] = (job_dir / "job_meta.json") \
                .read_text(encoding="utf-8")
            return _fake_subprocess_success(command, cwd=cwd)
        return _fake

    # ---------- 子集模式 ----------

    def test_run_batch_overrides_reach_config_and_run_row(self):
        self._add_batch_strategy("b1")
        u1 = self._registry_uuid("b1")
        runner = self._runner()
        captured = {}
        with patch("subprocess.run", side_effect=self._capture_fake(captured)):
            result = runner.run_batch(strategy_ids=[u1],
                                      start_date="2026-03-01",
                                      end_date="2026-06-30", cash=250000)
        self.assertEqual(result["succeeded"], 1)
        # config.yml / job_meta 用覆盖值（非构造快照 2026-01-01/2026-02-27）
        self.assertIn("start_date: 2026-03-01", captured["config_yml"])
        self.assertIn("end_date: 2026-06-30", captured["config_yml"])
        self.assertIn("STOCK: 250000.0", captured["config_yml"])
        self.assertNotIn("2026-01-01", captured["config_yml"])
        self.assertNotIn("2026-02-27", captured["config_yml"])
        self.assertIn('"start_date": "2026-03-01"', captured["job_meta"])
        # batch_runs 行 start_date/end_date/cash 为覆盖值
        rows = _fetch_batch_runs()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["start_date"], "2026-03-01")
        self.assertEqual(rows[0]["end_date"], "2026-06-30")
        self.assertAlmostEqual(rows[0]["cash"], 250000)
        # runs_index params 有效钉：本用例构造快照（2026-01-01/2026-02-27/
        # 1000000）≠ 覆盖值，FINISHED 写入若回退 self.start_date/self.cash
        # 即红（e2e 用例经 service cfg 回写构造==覆盖，那里的同款断言无
        # 变异效力，仅结构价值）
        index_path = self.base_dir / "runs_index" / f"{rows[0]['job_id']}.json"
        self.assertTrue(index_path.exists(), str(index_path))
        index = json.loads(index_path.read_text(encoding="utf-8"))
        self.assertEqual(index["status"], "FINISHED")
        self.assertEqual(index["params"]["start_date"], "2026-03-01")
        self.assertEqual(index["params"]["end_date"], "2026-06-30")
        self.assertAlmostEqual(index["params"]["cash"], 250000)

    def test_run_batch_without_overrides_uses_constructor_values(self):
        # 基线钉：不传覆盖 → 与现状一致（构造快照值生效）
        self._add_batch_strategy("b1")
        u1 = self._registry_uuid("b1")
        runner = self._runner()
        captured = {}
        with patch("subprocess.run", side_effect=self._capture_fake(captured)):
            result = runner.run_batch(strategy_ids=[u1])
        self.assertEqual(result["succeeded"], 1)
        self.assertIn("start_date: 2026-01-01", captured["config_yml"])
        self.assertIn("end_date: 2026-02-27", captured["config_yml"])
        self.assertIn("STOCK: 1000000.0", captured["config_yml"])
        rows = _fetch_batch_runs()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["start_date"], "2026-01-01")
        self.assertEqual(rows[0]["end_date"], "2026-02-27")
        self.assertAlmostEqual(rows[0]["cash"], 1000000)

    def test_run_batch_partial_override_mixes_with_constructor(self):
        # 只覆盖 start_date → end_date/cash 回落构造快照
        self._add_batch_strategy("b1")
        u1 = self._registry_uuid("b1")
        runner = self._runner()
        with patch("subprocess.run",
                   side_effect=_fake_subprocess_success):
            result = runner.run_batch(strategy_ids=[u1],
                                      start_date="2026-02-01")
        self.assertEqual(result["succeeded"], 1)
        rows = _fetch_batch_runs()
        self.assertEqual(rows[0]["start_date"], "2026-02-01")
        self.assertEqual(rows[0]["end_date"], "2026-02-27")
        self.assertAlmostEqual(rows[0]["cash"], 1000000)

    # ---------- 全量 / only_failed 模式同样支持覆盖 ----------

    def test_run_batch_overrides_full_mode(self):
        self._add_batch_strategy("b1")
        self._add_batch_strategy("b2")
        runner = self._runner()
        with patch("subprocess.run",
                   side_effect=_fake_subprocess_success):
            result = runner.run_batch(start_date="2026-05-01",
                                      end_date="2026-05-31", cash=88888)
        self.assertEqual(result["total"], 2)
        self.assertEqual(result["succeeded"], 2)
        rows = _fetch_batch_runs()
        self.assertEqual(len(rows), 2)
        for r in rows:
            self.assertEqual(r["start_date"], "2026-05-01")
            self.assertEqual(r["end_date"], "2026-05-31")
            self.assertAlmostEqual(r["cash"], 88888)

    def test_run_batch_overrides_only_failed_mode(self):
        self._add_batch_strategy("b1")
        self._add_batch_strategy("b2")
        self._mark_run("b1", status="failed",
                       started_at="2026-12-15T01:00:00")
        self._mark_run("b2", status="success",
                       started_at="2026-12-15T01:00:00")
        runner = self._runner()
        with patch("subprocess.run",
                   side_effect=_fake_subprocess_success):
            result = runner.run_batch(only_failed=True,
                                      start_date="2026-06-01",
                                      end_date="2026-06-30", cash=66)
        # 只重跑 b1（最新 run 为 failed），覆盖值生效
        self.assertEqual(result["total"], 1)
        self.assertEqual(result["succeeded"], 1)
        rows = _fetch_batch_runs("WHERE run_dir IS NOT NULL")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["strategy_id"], "b1")
        self.assertEqual(rows[0]["start_date"], "2026-06-01")
        self.assertAlmostEqual(rows[0]["cash"], 66)

    # ---------- start>end 拒绝（runner 层 ValueError） ----------

    def test_run_batch_start_after_end_raises_value_error(self):
        self._add_batch_strategy("b1")
        runner = self._runner()
        # 显式倒置
        with self.assertRaises(ValueError) as ctx:
            runner.run_batch(start_date="2026-07-01", end_date="2026-01-01")
        self.assertIn("start_date", str(ctx.exception))
        # 混合：显式 start > 构造 end（2026-02-27）
        with self.assertRaises(ValueError):
            runner.run_batch(start_date="2026-03-01")
        # 拒绝发生在入口：不持锁、无 batch_runs、无 running 状态
        from app.batch.runner import is_batch_running
        self.assertFalse(is_batch_running())
        self.assertEqual(_count_batch_runs(), 0)
        self.assertNotEqual(runner._read_state().get("status"), "running")

    # ---------- 未零填充日期：不得按字典序误判（T7 修复批） ----------

    def test_run_batch_unpadded_dates_not_treated_inverted(self):
        # 配置/入参未零填充（2026-9-1 < 2026-12-11 按字典序却「大于」）：
        # strptime 归一化后正常启动，不误判倒置
        self._add_batch_strategy("b1")
        u1 = self._registry_uuid("b1")
        runner = self._runner()
        with patch("subprocess.run", side_effect=_fake_subprocess_success):
            result = runner.run_batch(strategy_ids=[u1],
                                      start_date="2026-9-1",
                                      end_date="2026-12-11")
        self.assertEqual(result["succeeded"], 1)

    def test_run_batch_unpadded_real_inverted_rejected(self):
        # 反向：真倒置的未零填充区间（2026-12-1 > 2026-9-1 字典序却「小于」）
        # 归一化后必须拦住
        self._add_batch_strategy("b1")
        runner = self._runner()
        with patch("subprocess.run", side_effect=_fake_subprocess_success):
            with self.assertRaises(ValueError):
                runner.run_batch(start_date="2026-12-1",
                                 end_date="2026-9-1")

    def test_run_one_unpadded_range_normalized(self):
        runner = self._runner()
        strategy = {"id": "ws_mom", "name": "ws_mom", "engine": "rqalpha",
                    "source_text": RQALPHA_CODE, "features": {},
                    "registry_id": "y" * 32}
        with patch("subprocess.run", side_effect=_fake_subprocess_success):
            outcome = runner.run_one(strategy, batch_tag="t-pad",
                                     start_date="2026-9-1",
                                     end_date="2026-12-11")
        self.assertEqual(outcome["status"], "success")
        before = _count_batch_runs()
        with patch("subprocess.run", side_effect=_fake_subprocess_success):
            with self.assertRaises(ValueError):
                runner.run_one(strategy, batch_tag="t-pad-bad",
                               start_date="2026-12-1",
                               end_date="2026-9-1")
        self.assertEqual(_count_batch_runs(), before)

    def test_run_one_explicit_overrides_and_bad_range(self):
        runner = self._runner()
        strategy = {"id": "ws_mom", "name": "ws_mom", "engine": "rqalpha",
                    "source_text": RQALPHA_CODE, "features": {},
                    "registry_id": "x" * 32}
        captured = {}
        with patch("subprocess.run", side_effect=self._capture_fake(captured)):
            outcome = runner.run_one(strategy, batch_tag="t-ov",
                                     start_date="2026-04-01",
                                     end_date="2026-04-30", cash=50000)
        self.assertEqual(outcome["status"], "success")
        self.assertIn("start_date: 2026-04-01", captured["config_yml"])
        self.assertIn("STOCK: 50000.0", captured["config_yml"])
        rows = _fetch_batch_runs()
        self.assertEqual(rows[0]["start_date"], "2026-04-01")
        self.assertAlmostEqual(rows[0]["cash"], 50000)
        # 直调 run_one 传倒置区间 → ValueError 且无 batch_runs 落行
        before = _count_batch_runs()
        with self.assertRaises(ValueError):
            runner.run_one(strategy, batch_tag="t-bad",
                           start_date="2026-05-01", end_date="2026-04-01")
        self.assertEqual(_count_batch_runs(), before)


class ServiceOverrideTestCase(_BatchEnvMixin, unittest.TestCase):
    """service.start_batch：cfg 快照记录生效值 + 原始覆盖透传 run_batch。"""

    def _start_and_run_worker(self, **kwargs):
        """mock Thread 捕获 worker target 同步执行；mock BatchRunner 类
        捕获构造参数（= cfg 快照生效值）与 run_batch 透传参数。"""
        from app.batch.service import BatchService
        with patch("threading.Thread") as m_thread, \
                patch("app.batch.runner.BatchRunner") as mock_cls:
            result = BatchService().start_batch(**kwargs)
            target = m_thread.call_args.kwargs["target"]
            target()  # 同步跑 worker：service→BatchRunner 装配链真实执行
        return result, mock_cls, m_thread

    def test_service_overrides_reach_ctor_and_run_batch(self):
        result, mock_cls, _ = self._start_and_run_worker(
            start_date="2026-05-01", end_date="2026-06-30", cash=250000)
        self.assertTrue(result["ok"])
        # cfg 快照生效值 → BatchRunner 构造参数
        ctor = mock_cls.call_args.kwargs
        self.assertEqual(ctor["start_date"], "2026-05-01")
        self.assertEqual(ctor["end_date"], "2026-06-30")
        self.assertAlmostEqual(ctor["cash"], 250000)
        # 原始覆盖透传 runner.run_batch
        rb_kwargs = mock_cls.return_value.run_batch.call_args.kwargs
        self.assertEqual(rb_kwargs["start_date"], "2026-05-01")
        self.assertEqual(rb_kwargs["end_date"], "2026-06-30")
        self.assertAlmostEqual(rb_kwargs["cash"], 250000)

    def test_service_partial_override_falls_back_to_config(self):
        # 只传 start_date → end/cash 生效值回落配置默认（无 BATCH_* 配置）
        _, mock_cls, _ = self._start_and_run_worker(start_date="2026-05-01")
        ctor = mock_cls.call_args.kwargs
        self.assertEqual(ctor["start_date"], "2026-05-01")
        self.assertEqual(ctor["end_date"], "2026-12-11")
        self.assertAlmostEqual(ctor["cash"], 1000000)
        # 透传保持原始语义：未传 = None（runner 层回落构造值）
        rb_kwargs = mock_cls.return_value.run_batch.call_args.kwargs
        self.assertEqual(rb_kwargs["start_date"], "2026-05-01")
        self.assertIsNone(rb_kwargs["end_date"])
        self.assertIsNone(rb_kwargs["cash"])

    def test_service_no_overrides_uses_config_values(self):
        # 基线钉：不传覆盖 → 生效值 = BATCH_* 配置（快照如实记录）
        self.app.config.update(BATCH_START_DATE="2026-04-01",
                               BATCH_END_DATE="2026-09-30",
                               BATCH_CASH=777000)
        _, mock_cls, _ = self._start_and_run_worker()
        ctor = mock_cls.call_args.kwargs
        self.assertEqual(ctor["start_date"], "2026-04-01")
        self.assertEqual(ctor["end_date"], "2026-09-30")
        self.assertAlmostEqual(ctor["cash"], 777000)
        rb_kwargs = mock_cls.return_value.run_batch.call_args.kwargs
        self.assertIsNone(rb_kwargs["start_date"])
        self.assertIsNone(rb_kwargs["end_date"])
        self.assertIsNone(rb_kwargs["cash"])

    def test_service_inverted_effective_range_rejected(self):
        from app.batch.service import BatchService, BatchServiceError
        # 显式倒置 → BatchServiceError（API 映射 409），不拉 worker
        with patch("threading.Thread") as m_thread:
            with self.assertRaises(BatchServiceError) as ctx:
                BatchService().start_batch(start_date="2027-01-01",
                                           end_date="2026-01-01")
        self.assertIn("start_date", str(ctx.exception))
        m_thread.assert_not_called()
        # 混合：显式 start > 配置默认 end（2026-12-11）同样拒绝
        with patch("threading.Thread") as m_thread:
            with self.assertRaises(BatchServiceError):
                BatchService().start_batch(start_date="2027-01-01")
        m_thread.assert_not_called()
        # 无线程/无 batch_runs/无 running 状态
        self.assertEqual(_count_batch_runs(), 0)
        runner = self._runner()
        self.assertNotEqual(runner._read_state().get("status"), "running")

    def test_service_non_positive_cash_rejected(self):
        # 与 API 层 cash>0 契约的防御一致性（API 路径已先行 400 拦截）
        from app.batch.service import BatchService, BatchServiceError
        with patch("threading.Thread") as m_thread:
            with self.assertRaises(BatchServiceError):
                BatchService().start_batch(cash=0)
        m_thread.assert_not_called()
        self.assertEqual(_count_batch_runs(), 0)

    # ---------- 未零填充配置日期：不得字典序误判（T7 修复批） ----------

    def test_service_unpadded_config_dates_start_ok(self):
        # env BATCH_START_DATE=2026-9-1（未零填充）vs end 2026-12-11：
        # 字典序「倒置」是误判，strptime 归一化后应正常启动
        self.app.config.update(BATCH_START_DATE="2026-9-1",
                               BATCH_END_DATE="2026-12-11")
        result, mock_cls, _ = self._start_and_run_worker()
        self.assertTrue(result["ok"])
        ctor = mock_cls.call_args.kwargs
        self.assertEqual(ctor["start_date"], "2026-9-1")
        self.assertEqual(ctor["end_date"], "2026-12-11")

    def test_service_unpadded_real_inverted_rejected(self):
        # 反向：真倒置的未零填充区间必须拦住（字典序会漏判）
        from app.batch.service import BatchService, BatchServiceError
        with patch("threading.Thread") as m_thread:
            with self.assertRaises(BatchServiceError):
                BatchService().start_batch(start_date="2026-12-1",
                                           end_date="2026-9-1")
        m_thread.assert_not_called()

    # ---------- cash：数字字符串直调 / 配置侧非法与非正 ----------

    def test_service_numeric_string_cash_accepted(self):
        # 直调 service 绕过 API 400 层：数字字符串不得炸 TypeError→500
        _, mock_cls, _ = self._start_and_run_worker(cash="50000")
        ctor = mock_cls.call_args.kwargs
        self.assertAlmostEqual(ctor["cash"], 50000)

    def test_service_invalid_string_cash_rejected(self):
        from app.batch.service import BatchService, BatchServiceError
        with patch("threading.Thread") as m_thread:
            with self.assertRaises(BatchServiceError):
                BatchService().start_batch(cash="abc")
        m_thread.assert_not_called()

    def test_service_non_positive_config_cash_rejected(self):
        # 守卫覆盖 eff_cash：配置负数 cash（无 override）同样拒绝
        self.app.config.update(BATCH_CASH=-100)
        from app.batch.service import BatchService, BatchServiceError
        with patch("threading.Thread") as m_thread:
            with self.assertRaises(BatchServiceError):
                BatchService().start_batch()
        m_thread.assert_not_called()

    def test_service_invalid_config_cash_rejected(self):
        # 无 override + 配置 cash 非法字符串：BatchServiceError 而非 TypeError
        self.app.config.update(BATCH_CASH="abc")
        from app.batch.service import BatchService, BatchServiceError
        with patch("threading.Thread") as m_thread:
            with self.assertRaises(BatchServiceError):
                BatchService().start_batch()
        m_thread.assert_not_called()


class BatchOverrideApiTestCase(_BatchEnvMixin, unittest.TestCase):
    """/api/batch/start：格式/范围 400、透传、端到端覆盖生效。"""

    def setUp(self):
        super().setUp()
        from app.api.batch_api import bp_batch
        self.app.register_blueprint(bp_batch)
        self.client = self.app.test_client()

    def _headers(self):
        token = jwt.encode(
            {"user_id": 1, "is_admin": True,
             "exp": datetime.now(timezone.utc) + timedelta(hours=1)},
            self.app.config["SECRET_KEY"], algorithm="HS256")
        return {"Authorization": token}

    def _post(self, payload):
        return self.client.post("/api/batch/start", json=payload,
                                headers=self._headers())

    # ---------- 透传 ----------

    def test_api_start_overrides_passthrough(self):
        with patch("app.batch.service.BatchService.start_batch",
                   return_value={"ok": True,
                                 "message": "批量回测已在后台启动"}) as m:
            resp = self._post({"strategy_ids": ["u1"],
                               "start_date": "2026-03-01",
                               "end_date": "2026-06-30",
                               "cash": 250000})
        self.assertEqual(resp.status_code, 200)
        kw = m.call_args.kwargs
        self.assertEqual(kw["start_date"], "2026-03-01")
        self.assertEqual(kw["end_date"], "2026-06-30")
        self.assertAlmostEqual(kw["cash"], 250000)

    def test_api_start_numeric_string_cash_accepted(self):
        # 表单来源的字符串数值同样接受（前端 input 直传场景）
        with patch("app.batch.service.BatchService.start_batch",
                   return_value={"ok": True,
                                 "message": "批量回测已在后台启动"}) as m:
            resp = self._post({"cash": "88888"})
        self.assertEqual(resp.status_code, 200)
        self.assertAlmostEqual(m.call_args.kwargs["cash"], 88888)

    def test_api_start_absent_or_empty_overrides_default_none(self):
        with patch("app.batch.service.BatchService.start_batch",
                   return_value={"ok": True,
                                 "message": "批量回测已在后台启动"}) as m:
            resp = self._post({"strategy_ids": ["u1"]})
        self.assertEqual(resp.status_code, 200)
        kw = m.call_args.kwargs
        self.assertIsNone(kw["start_date"])
        self.assertIsNone(kw["end_date"])
        self.assertIsNone(kw["cash"])
        # 空串 = 未传（与 source_dir 空串语义一致）
        with patch("app.batch.service.BatchService.start_batch",
                   return_value={"ok": True,
                                 "message": "批量回测已在后台启动"}) as m:
            resp = self._post({"strategy_ids": ["u1"], "start_date": "",
                               "end_date": "  ", "cash": ""})
        self.assertEqual(resp.status_code, 200)
        kw = m.call_args.kwargs
        self.assertIsNone(kw["start_date"])
        self.assertIsNone(kw["end_date"])
        self.assertIsNone(kw["cash"])

    # ---------- 格式/范围 400（不触达 service） ----------

    def test_api_start_invalid_date_400(self):
        bad_payloads = [
            {"start_date": "2026-1-1"},        # 未零填充
            {"start_date": "2026-13-45"},      # 正则过、日历非法
            {"start_date": "2026/03/01"},      # 斜杠分隔
            {"start_date": "2026-02-30"},      # 2 月无 30 日
            {"start_date": "abc"},
            {"start_date": 20260301},          # 非字符串
            {"end_date": "tomorrow"},
            {"end_date": "2026-6-30"},
        ]
        with patch("app.batch.service.BatchService.start_batch") as m:
            for payload in bad_payloads:
                resp = self._post(payload)
                self.assertEqual(resp.status_code, 400, payload)
                self.assertFalse(resp.get_json()["ok"])
        # 400 全部在 API 层拦截，不得触达 service
        m.assert_not_called()

    def test_api_start_invalid_cash_400(self):
        # "nan"/"Infinity"：Flask JSON/float 字面量可解析，math.isfinite 拒
        bad_cash = [0, -5, -0.5, "abc", True, [1], {"v": 1},
                    "nan", "Infinity"]
        with patch("app.batch.service.BatchService.start_batch") as m:
            for cash in bad_cash:
                resp = self._post({"cash": cash})
                self.assertEqual(resp.status_code, 400, cash)
                self.assertFalse(resp.get_json()["ok"])
        m.assert_not_called()

    # ---------- start>end → 409（service 层同步拒绝） ----------

    def test_api_start_start_after_end_returns_409(self):
        self._add_batch_strategy("b1")
        u1 = self._registry_uuid("b1")
        with patch("threading.Thread") as m_thread:
            resp = self._post({"strategy_ids": [u1],
                               "start_date": "2027-01-01",
                               "end_date": "2026-01-01"})
        self.assertEqual(resp.status_code, 409)
        body = resp.get_json()
        self.assertFalse(body["ok"])
        self.assertIn("start_date", body["error"])
        # 同步拒绝：不拉 worker、无 batch_runs
        m_thread.assert_not_called()
        self.assertEqual(_count_batch_runs(), 0)

    # ---------- 端到端：API → service → runner → run_one（mock 子进程） ----------

    def test_api_start_end_to_end_overrides_reach_run_row(self):
        self._add_batch_strategy("b1")
        u1 = self._registry_uuid("b1")
        with patch("threading.Thread") as m_thread, \
                patch("subprocess.run", side_effect=_fake_subprocess_success):
            resp = self._post({"strategy_ids": [u1],
                               "start_date": "2026-03-01",
                               "end_date": "2026-06-30",
                               "cash": 250000})
            self.assertEqual(resp.status_code, 200)
            target = m_thread.call_args.kwargs["target"]
            target()  # 同步执行 worker：真 run_one + mock 子进程
        rows = _fetch_batch_runs()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["strategy_id"], "b1")
        self.assertEqual(rows[0]["status"], "success")
        self.assertEqual(rows[0]["start_date"], "2026-03-01")
        self.assertEqual(rows[0]["end_date"], "2026-06-30")
        self.assertAlmostEqual(rows[0]["cash"], 250000)
        # runs_index/<job_id>.json 钉（结构价值：文件存在 + params 键为
        # 覆盖值形态；变异效力在 RunnerOverrideTestCase 的 runs_index 钉，
        # 本用例构造==覆盖，FINISHED 回退 self.* 在此抓不住）
        index_path = self.base_dir / "runs_index" / f"{rows[0]['job_id']}.json"
        self.assertTrue(index_path.exists(), str(index_path))
        index = json.loads(index_path.read_text(encoding="utf-8"))
        self.assertEqual(index["status"], "FINISHED")
        self.assertEqual(index["params"]["start_date"], "2026-03-01")
        self.assertEqual(index["params"]["end_date"], "2026-06-30")
        self.assertAlmostEqual(index["params"]["cash"], 250000)


if __name__ == "__main__":
    unittest.main()