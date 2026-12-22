# -*- coding: utf-8 -*-
"""统一报告 REST API（controller 层，计划 C T5）。

前缀 /api/reports，全部接口需要登录态（auth_required）——认证方式对齐
既有报告 serving 与 paper 先例（batch_api ``/runs/<run_id>/report``、
paper_api 全量 ``@auth_required``，缺 token → 401 UNAUTHORIZED）。

T5 挂 attribution 端点的 factor/cumulative 段；T6 补 brinson 段：
- 数据缺失（无 equity/无基准/序列过短）→ 各段独立 null+note，HTTP 恒
  200（vibe attribution 路由降级语义：缺产物不 fail 整个请求）。
- 未知 source / 记录不存在 → 404 JSON（T4 解析层 LookupError 单一契约，
  test_backtest_jobs_api M-1/I-1 收敛后同式）。
- brinson 段（T6）：capabilities.positions False（存量 run 无每日持仓
  产物）维持 null+note「重跑后可用」；True → attribution.brinson_section
  真算（payload positions + industry 行业映射；推不出收益等降级场景
  null+note，段出段已过 _json_finite）。

T7 挂 studio 端点（组合工作室 = 风险透视 + 调仓笔记）：
- risk_xray：capabilities.positions True → risk_xray.compute_risk_xray
  真算（mv 环比推收益；缺 mv 时各收益推导演段段内 null+note）；False →
  段整体 null+note。
- rebalance_notes：target_positions 本期恒空 → null+「目标权重即将随
  引擎升级可用」；非空 → rebalance_notes.compute_rebalance_notes 逐日
  「实际≠目标」差异（vibe fill 级执行证据的替代，随段注记）。
- 两段各自 try/except 独立降级（本行 brinson 兜底先例同式），HTTP 恒 200。

T8 挂 validation 端点（MC/bootstrap/walk-forward，固定种子可复现）：
- resolve payload → equity.nav → validation.run_validation（nav<30 或含
  非有限/非正值 → 各段 null+note，HTTP 恒 200）。
- seed 查询参数可选 int（0..2**32−1）；非法 → 400 {"ok": false}（客户端
  输入错误与数据降级分离，数据问题仍 200）。

计划 D T2 挂 card 端点（运行卡片，可复现性摘要）：
- run_card.collect_card_input（DB/文件组装）→ build_run_card 纯函数
  分组（run/strategy/reproducibility/warnings/artifacts）；缺数据组内
  null+note，HTTP 恒 200；LookupError → 404。

计划 D T4 挂报告库列表（GET ""，三源聚合 + 统一分页，aggregate.py）：
- 根路径与段点共存；source 非法/limit 非数字 → 400，items 出参过
  _json_finite + _round_values。

计划 D T1 挂 ohlcv 端点（K 线买卖点回源）：
- ?symbol= 缺省取 trades 首个标的；period 取 run 区间 → ohlcv.
  fetch_daily_bars 三级回源（paper_bar_cache → dbbardata → bundle，
  命中即停逐级降级）→ build_ohlcv 挂 marks（同日多笔逐笔平铺不合并、
  出段过 _json_finite）。无数据 → {"bars": [], "marks": [], "note"}，
  HTTP 恒 200；LookupError → 404。
"""
from __future__ import annotations

import logging

from flask import Blueprint, jsonify, request

from app.auth import auth_required
from app.report.aggregate import (DEFAULT_LIMIT, MAX_LIMIT, list_reports)
from app.report.attribution import (_json_finite, brinson_section,
                                    cumulative_section, factor_section,
                                    returns_from_nav)
from app.report.ohlcv import (build_ohlcv, fetch_daily_bars,
                              filter_trades_by_symbol, first_trade_symbol)
from app.report.rebalance_notes import (EVIDENCE_SUBSTITUTE_NOTE,
                                        compute_rebalance_notes,
                                        summarize_rebalance_notes)
from app.report.risk_xray import compute_risk_xray
from app.report.run_card import build_card
from app.report.sources import VALID_SOURCES, resolve_report_payload
from app.report.validation import DEFAULT_SEED, run_validation

logger = logging.getLogger(__name__)

bp_report = Blueprint("bp_report", __name__, url_prefix="/api/reports")

#: 无持仓产物的 brinson 占位文案（T5 语义维持；studio 风险透视段同文案）
_BRINSON_NOTE_NO_POSITIONS = "该 run 无每日持仓产物，重跑后可用"
#: studio 调仓笔记段占位（本期 target_positions 恒空，任务钉定文案）
_STUDIO_NOTE_NO_TARGET = "目标权重即将随引擎升级可用"
#: 响应 float 递归舍入位数（vibe _ATTRIBUTION_FLOAT_DECIMALS 同值；
#: 段函数内部保持全精度，舍入只在出 API 时做）
_FLOAT_DECIMALS = 6
#: validation seed 查询参数上界（np.random.default_rng 合法 int 域的子集，
#: 与 vibe validation seed 守卫同族「非负 int」，超出即 400）
_MAX_SEED = 2 ** 32 - 1
#: ohlcv 无成交标的/无区间降级文案（数据缺失 200，不 fail 请求）
_OHLCV_NOTE_NO_SYMBOL = "无成交标的，无法回源行情"
_OHLCV_NOTE_NO_PERIOD = "报告区间缺失，无法确定回源日期"
_OHLCV_NOTE_FETCH_FAILED = "K 线回源失败"


def _error(status: int, message: str):
    return jsonify({"ok": False, "error": message}), status


def _round_values(value, decimals: int = _FLOAT_DECIMALS):
    """递归舍入 JSON-ready 结构里的 float（vibe _attribution_round_values
    同式）。非有限值已在段出段时转 None，此处不再判定。"""
    if isinstance(value, float):
        return round(value, decimals)
    if isinstance(value, dict):
        return {k: _round_values(v, decimals) for k, v in value.items()}
    if isinstance(value, list):
        return [_round_values(v, decimals) for v in value]
    return value


@bp_report.route('', methods=['GET'])
@auth_required
def api_list_reports():
    """报告库列表（三源聚合，计划 D T4）——blueprint 根路径，与
    /<source>/<obj_id>/<section> 段点共存（根路径精确匹配，无路由冲突）。

    查询参数：
    - source：batch|job|paper（缺省/空串 = 三源全部；非法值 → 400，
      与 seed 校验同族「客户端输入错误 400」口径）；
    - q：name/strategy_name 子串（空 = 不过滤，大小写不敏感）；
    - limit/offset：整数（非数字 → 400；limit 钳 1..MAX_LIMIT、
      offset 钳 ≥0，回显钳制后生效值）。

    出参 {ok, items, total, limit, offset}——items 过 _json_finite 收口
    （值可 null，绝不 NaN/Inf）+ _round_values 舍入（段点同式）。
    """
    source = request.args.get("source")
    if source is not None:
        source = source.strip()
        if source and source not in VALID_SOURCES:
            allowed = "/".join(VALID_SOURCES)
            return _error(400, f"source 必须是 {allowed} 之一：{source!r}")
    limit_arg = (request.args.get("limit") or "").strip()
    offset_arg = (request.args.get("offset") or "").strip()
    try:
        limit = DEFAULT_LIMIT if not limit_arg else int(limit_arg)
        offset = 0 if not offset_arg else int(offset_arg)
    except (TypeError, ValueError):
        return _error(400, f"limit/offset 必须是整数：limit={limit_arg!r},"
                           f" offset={offset_arg!r}")
    limit = max(1, min(limit, MAX_LIMIT))
    offset = max(0, offset)
    items, total = list_reports({"source": source or None,
                                 "q": request.args.get("q"),
                                 "limit": limit, "offset": offset})
    return jsonify({"ok": True,
                    "items": _round_values(_json_finite(items)),
                    "total": total, "limit": limit, "offset": offset})


@bp_report.route('/<source>/<obj_id>/attribution', methods=['GET'])
@auth_required
def api_report_attribution(source: str, obj_id: str):
    """归因（factor OLS 回归 + cumulative 财富曲线 + Brinson 行业归因）。

    resolve_report_payload → equity.nav/benchmark_nav 差分推日收益 →
    factor_section/cumulative_section；capabilities.positions True 时
    brinson_section（T6：持仓 mv 环比 + 行业映射）。HTTP 恒 200（缺数据
    各段 null+note），LookupError（未知 source/记录不存在/存储根未配置）
    → 404。
    """
    try:
        payload = resolve_report_payload(source, obj_id)
    except LookupError as exc:
        return _error(404, str(exc))
    equity = payload.get("equity") or {}
    strat_returns, bench_returns, aligned_dates = returns_from_nav(
        equity.get("nav") or [],
        equity.get("benchmark_nav") or [],
        equity.get("dates") or [])
    has_positions = bool((payload.get("capabilities") or {}).get("positions"))
    if has_positions:
        try:
            brinson = brinson_section(payload.get("positions") or [])
        except Exception:  # noqa: BLE001 —— 段降级契约：绝不 fail 整个请求
            logger.exception("Brinson 段计算异常 source=%s id=%s",
                             source, obj_id)
            brinson = {"value": None, "note": "Brinson 归因计算失败"}
    else:
        brinson = {"value": None, "note": _BRINSON_NOTE_NO_POSITIONS}
    return jsonify({
        "ok": True,
        "source": source,
        "id": obj_id,
        "factor": _round_values(factor_section(strat_returns, bench_returns)),
        "cumulative": _round_values(cumulative_section(
            strat_returns, bench_returns, dates=aligned_dates)),
        "brinson": _round_values(brinson),
    })


def _position_maps(rows: list) -> tuple[dict, dict]:
    """payload positions 行 → (weights_by_date, mv_by_date)。

    weight/market_value 原值透传（含 None），数值解析与缺失回推归
    risk_xray 段内（单一职责）；date/security 缺失的行剔除。
    """
    weights: dict[str, dict] = {}
    market_values: dict[str, dict] = {}
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        date = row.get("date")
        security = str(row.get("security") or "").strip()
        if date is None or not security:
            continue
        weights.setdefault(str(date), {})[security] = row.get("weight")
        market_values.setdefault(str(date), {})[security] = row.get(
            "market_value")
    return weights, market_values


@bp_report.route('/<source>/<obj_id>/studio', methods=['GET'])
@auth_required
def api_report_studio(source: str, obj_id: str):
    """组合工作室（风险透视 risk x-ray + 调仓笔记，计划 C T7）。

    risk_xray：payload positions（权重×市值）→ compute_risk_xray；无持仓
    产物 → null+note。rebalance_notes：target_positions 本期恒空 →
    null+「目标权重即将随引擎升级可用」；非空 → 实际≠目标逐日差异。
    两段独立降级（brinson 兜底先例），HTTP 恒 200，LookupError → 404。
    """
    try:
        payload = resolve_report_payload(source, obj_id)
    except LookupError as exc:
        return _error(404, str(exc))
    positions = payload.get("positions") or []
    has_positions = bool((payload.get("capabilities") or {}).get("positions")) \
        and bool(positions)
    if has_positions:
        try:
            weights_by_date, mv_by_date = _position_maps(positions)
            risk_xray = compute_risk_xray(weights_by_date, mv_by_date)
        except Exception:  # noqa: BLE001 —— 段降级契约：绝不 fail 整个请求
            logger.exception("风险透视段计算异常 source=%s id=%s",
                             source, obj_id)
            risk_xray = {"value": None, "note": "风险透视计算失败"}
    else:
        risk_xray = {"value": None, "note": _BRINSON_NOTE_NO_POSITIONS}
    target_rows = payload.get("target_positions") or []
    if target_rows:
        try:
            notes = compute_rebalance_notes(target_rows, positions)
            rebalance_notes = {
                "value": {"rebalances": notes,
                          "summary": summarize_rebalance_notes(notes)},
                "note": EVIDENCE_SUBSTITUTE_NOTE,
            }
        except Exception:  # noqa: BLE001 —— 段降级契约：绝不 fail 整个请求
            logger.exception("调仓笔记段计算异常 source=%s id=%s",
                             source, obj_id)
            rebalance_notes = {"value": None, "note": "调仓笔记计算失败"}
    else:
        rebalance_notes = {"value": None, "note": _STUDIO_NOTE_NO_TARGET}
    return jsonify({
        "ok": True,
        "source": source,
        "id": obj_id,
        "risk_xray": _round_values(risk_xray),
        "rebalance_notes": _round_values(rebalance_notes),
    })


@bp_report.route('/<source>/<obj_id>/validation', methods=['GET'])
@auth_required
def api_report_validation(source: str, obj_id: str):
    """验证统计（MC 重排 / bootstrap 重采样 / walk-forward，计划 C T8）。

    resolve_report_payload → equity.nav → run_validation（固定种子
    局部 default_rng；nav<30 或含非有限/非正值 → 各段 null+note，HTTP 恒
    200）。seed 查询参数可选 int（0..2**32−1，缺省 DEFAULT_SEED=
    20261215）；非法 → 400（客户端输入错误与数据降级分离）。
    LookupError → 404。
    """
    try:
        payload = resolve_report_payload(source, obj_id)
    except LookupError as exc:
        return _error(404, str(exc))
    seed = DEFAULT_SEED
    seed_arg = request.args.get("seed")
    if seed_arg is not None:
        try:
            seed = int(seed_arg)
        except (ValueError, TypeError):
            return _error(400, f"seed 必须是整数：{seed_arg!r}")
        if not 0 <= seed <= _MAX_SEED:
            return _error(400, f"seed 必须在 0..{_MAX_SEED}：{seed_arg!r}")
    equity = payload.get("equity") or {}
    try:
        result = run_validation(equity.get("nav") or [], seed=seed,
                                dates=equity.get("dates") or None)
    except Exception:  # noqa: BLE001 —— 段降级契约：绝不 fail 整个请求
        logger.exception("验证统计计算异常 source=%s id=%s", source, obj_id)
        note = "验证统计计算失败"
        degraded = {"value": None, "note": note}
        return jsonify({"ok": True, "source": source, "id": obj_id,
                        "seed": seed, "monte_carlo": degraded,
                        "bootstrap": degraded, "walk_forward": degraded,
                        "notes": [note]})
    return jsonify({
        "ok": True,
        "source": source,
        "id": obj_id,
        "seed": result["seed"],
        "monte_carlo": _round_values(result["monte_carlo"]),
        "bootstrap": _round_values(result["bootstrap"]),
        "walk_forward": _round_values(result["walk_forward"]),
        "notes": result["notes"],
    })


@bp_report.route('/<source>/<obj_id>/card', methods=['GET'])
@auth_required
def api_report_card(source: str, obj_id: str):
    """运行卡片（可复现性摘要，计划 D T2）。

    collect_card_input 组装（batch_runs/paper_accounts/job_meta +
    strategies 登记表 + strategy_versions/文件现算 sha256 + 扫描
    warnings）→ build_run_card 纯函数分组。缺数据组内 null/空数组+note，
    HTTP 恒 200；LookupError（未知 source/记录不存在）→ 404。
    """
    try:
        card = build_card(source, str(obj_id))
    except LookupError as exc:
        return _error(404, str(exc))
    return jsonify({"ok": True, "source": source, "id": obj_id,
                    "card": _round_values(card)})


@bp_report.route('/<source>/<obj_id>/ohlcv', methods=['GET'])
@auth_required
def api_report_ohlcv(source: str, obj_id: str):
    """K 线买卖点（OHLCV 回源，计划 D T1）。

    resolve_report_payload → period（run 区间）× symbol（?symbol= 缺省取
    trades 首个标的）→ fetch_daily_bars 三级回源（paper_bar_cache →
    market_data dbbardata → rqalpha bundle，命中即停逐级降级）→
    build_ohlcv 挂成交 marks（键名归一、出段已过 _json_finite）。
    marks 只挂请求标的的成交（多标的账户不串点）。

    响应契约：marks 为逐笔平铺数组，同日可多条（不合并），每条目
    {date, order_book_id, side, price, quantity}——渲染方自行按日期
    分组挂载到 K 轴；bars 按日期升序去重。
    无数据/无标的/无区间 → 空+note，HTTP 恒 200；LookupError → 404。
    """
    try:
        payload = resolve_report_payload(source, obj_id)
    except LookupError as exc:
        return _error(404, str(exc))
    trades = payload.get("trades") or []
    symbol = str(request.args.get("symbol") or "").strip() \
        or first_trade_symbol(trades)
    if not symbol:
        return jsonify({"ok": True, "source": source, "id": obj_id,
                        "symbol": None, "bars": [], "marks": [],
                        "note": _OHLCV_NOTE_NO_SYMBOL})
    period = payload.get("period") or []
    start = period[0] if len(period) > 0 else None
    end = period[1] if len(period) > 1 else None
    if not start or not end:
        return jsonify({"ok": True, "source": source, "id": obj_id,
                        "symbol": symbol, "bars": [], "marks": [],
                        "note": _OHLCV_NOTE_NO_PERIOD})
    try:
        bars = fetch_daily_bars(symbol, start, end)
        result = build_ohlcv(bars, filter_trades_by_symbol(trades, symbol))
    except Exception:  # noqa: BLE001 —— 降级契约：回源异常不 fail 请求
        logger.exception("OHLCV 回源异常 source=%s id=%s symbol=%s",
                         source, obj_id, symbol)
        result = {"bars": [], "marks": [], "note": _OHLCV_NOTE_FETCH_FAILED}
    return jsonify({
        "ok": True,
        "source": source,
        "id": obj_id,
        "symbol": symbol,
        "bars": _round_values(result.get("bars") or []),
        "marks": _round_values(result.get("marks") or []),
        "note": result.get("note"),
    })
