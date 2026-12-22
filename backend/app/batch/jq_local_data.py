# -*- coding: utf-8 -*-
"""聚宽基本面/指数成分的本地懒加载缓存。

设计：
- 查询先命中本地 SQLite（.local_storage/jq_data.sqlite3）；缺失才走
  akshare 拉取并落盘，下次纯本地。
- akshare 东财财报接口是「按季度全市场一张表」，缓存粒度=报告期：
  首次回测拉回测区间涉及的季度，之后全命中。
- 历史季度数据不再变更（财报更正极罕见）；最近 120 天内的报告期允许
  每天重拉一次（披露期数据会更新）。
- 指数成分免费源只有当前快照（存 snapshot_date），历史回测存在
  幸存者偏差，结果解读时需注意（构建时打 WARNING）。
"""
from __future__ import annotations

import logging
import os
import re
import sqlite3
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path

logger = logging.getLogger(__name__)

_LOCK = threading.RLock()

_CODE_PREFIXES = ("60", "00", "30", "68")  # 沪深主板/创业板/科创板

# 申万 2021 行业分类修订：废止的旧 L1 代码 → 后继代码元组。
# 官网成分接口对旧代码返回空（akshare 解析抛 KeyError）：
# 采掘(801020) 拆分为 煤炭(801950) + 石油石化(801960)；其余 L1 代码未变。
_SW_SUCCESSOR_MAP = {"801020": ("801950", "801960")}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS fundamentals_q (
    code TEXT, report_date TEXT, announce_date TEXT,
    eps REAL, revenue REAL, revenue_yoy REAL, revenue_qoq REAL,
    net_profit REAL, net_profit_yoy REAL, net_profit_qoq REAL,
    bps REAL, roe REAL,
    total_assets REAL, total_liabilities REAL, equity REAL,
    debt_to_assets REAL, total_assets_yoy REAL,
    cash_and_cash_equivalents REAL, accounts_receivable REAL,
    inventory REAL,
    net_operate_cash_flow REAL, net_invest_cash_flow REAL,
    net_finance_cash_flow REAL,
    PRIMARY KEY (code, report_date)
);
CREATE INDEX IF NOT EXISTS idx_fq_ann ON fundamentals_q(announce_date);
CREATE TABLE IF NOT EXISTS index_constituents (
    index_code TEXT, snapshot_date TEXT, code TEXT, name TEXT,
    include_date TEXT, weight REAL,
    PRIMARY KEY (index_code, code)
);
CREATE TABLE IF NOT EXISTS industry (
    code TEXT PRIMARY KEY, name TEXT, industry_name TEXT
);
CREATE TABLE IF NOT EXISTS macro_month (
    name TEXT NOT NULL, stat_month TEXT NOT NULL, value REAL,
    PRIMARY KEY (name, stat_month)
);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
"""


def db_path() -> Path:
    env = os.environ.get("JQ_LOCAL_DATA_DB", "").strip()
    if env:
        return Path(env)
    return Path(__file__).resolve().parents[2] / ".local_storage" / "jq_data.sqlite3"


def _connect() -> sqlite3.Connection:
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=60000")
    conn.executescript(_SCHEMA)
    # 轻量迁移：旧库补列（gross_profit_margin=业绩报表「销售毛利率」；
    # operating_profit/total_profit/financial_expense=利润表摘要）
    have = {r[1] for r in conn.execute("PRAGMA table_info(fundamentals_q)")}
    for col in ("gross_profit_margin", "operating_profit",
                "total_profit", "financial_expense"):
        if col not in have:
            conn.execute(
                f"ALTER TABLE fundamentals_q ADD COLUMN {col} REAL")
    # 轻量迁移：指数成分补 weight 列（中证系官方权重，get_index_weights 用）
    have_ic = {r[1] for r in
               conn.execute("PRAGMA table_info(index_constituents)")}
    if "weight" not in have_ic:
        conn.execute(
            "ALTER TABLE index_constituents ADD COLUMN weight REAL")
    return conn


def jq_code(code: str) -> str:
    code = str(code).strip()
    if "." in code and len(code) > 6:
        return code
    if code.startswith(("6", "9", "5", "11", "204")):
        return f"{code[:6]}.XSHG"
    return f"{code[:6]}.XSHE"


def plain_code(code: str) -> str:
    code = str(code).strip().lower()
    if code.startswith(("sh.", "sz.")):
        return code[3:]
    return code.split(".")[0]


_QEND_DAY = {3: 31, 6: 30, 9: 30, 12: 31}


def _disclosure_deadline(report_date: str) -> str:
    y, m, _d = (int(x) for x in report_date.split("-"))
    return {3: f"{y}-04-30", 6: f"{y}-08-31",
            9: f"{y}-10-31", 12: f"{y + 1}-04-30"}[m]


def quarter_ends_upto(asof: date, back_quarters: int = 6) -> list[str]:
    """截至 asof（含）的最近 back_quarters 个季度末，升序。"""
    ends = []
    yy, mm = asof.year, asof.month
    guard = 0
    while len(ends) < back_quarters and guard < 40:
        guard += 1
        qm = ((mm - 1) // 3) * 3 + 3
        cand = date(yy, qm, _QEND_DAY[qm])
        if cand <= asof:
            ends.append(cand.isoformat())
        mm -= 3
        if mm <= 0:
            mm += 12
            yy -= 1
    return sorted(set(ends))


# ---------------------------------------------------------------------------
# akshare 拉取
# ---------------------------------------------------------------------------

def _ak():
    import warnings
    warnings.filterwarnings("ignore")
    import akshare as ak
    return ak


def _retry(fn, *args, tries: int = 3, wait: float = 2.0, **kwargs):
    last = None
    for i in range(tries):
        try:
            return fn(*args, **kwargs)
        except Exception as exc:  # noqa: BLE001
            last = exc
            time.sleep(wait * (i + 1))
    raise RuntimeError(f"{getattr(fn, '__name__', fn)} 拉取失败: {last}")


def _pick_col(df, *keywords):
    for col in df.columns:
        if all(k in col for k in keywords):
            return col
    return None


def _num(series):
    import pandas as pd
    return pd.to_numeric(series, errors="coerce")


def ensure_quarters(report_dates: list[str]) -> None:
    """确保给定报告期的基本面已缓存；缺失（或近端可刷新）才拉取。"""
    today = date.today()
    with _LOCK:
        conn = _connect()
        try:
            _ensure_quarters_inner(conn, report_dates, today)
        finally:
            conn.close()


def _ensure_quarters_inner(conn, report_dates, today):
        need = []
        for rd in report_dates:
            has = conn.execute(
                "SELECT COUNT(*) FROM fundamentals_q WHERE report_date=?",
                (rd,)).fetchone()[0]
            fetch_day = conn.execute(
                "SELECT value FROM meta WHERE key=?",
                (f"qfetched:{rd}",)).fetchone()
            recent = False
            try:
                recent = (datetime.strptime(rd, "%Y-%m-%d").date()
                          > today - timedelta(days=120))
            except ValueError:
                pass
            if has and not (recent and (not fetch_day
                                        or fetch_day[0] != today.isoformat())):
                continue
            need.append(rd)
        if not need:
            return
        ak = _ak()
        for rd in need:
            qkey = rd.replace("-", "")
            try:
                yjbb = _retry(ak.stock_yjbb_em, date=qkey)
                zcfz = _retry(ak.stock_zcfz_em, date=qkey)
                xjll = _retry(ak.stock_xjll_em, date=qkey)
                lrb = _retry(ak.stock_lrb_em, date=qkey)
            except Exception as exc:  # noqa: BLE001
                logger.warning("拉取 %s 季度财报失败（用已有缓存继续）: %s", rd, exc)
                continue

            def norm(df):
                col = _pick_col(df, "代码") or "股票代码"
                df = df.copy()
                df["code"] = df[col].map(plain_code)
                return df[df["code"].str.startswith(_CODE_PREFIXES)]

            yjbb, zcfz, xjll, lrb = (norm(x) for x in (yjbb, zcfz, xjll, lrb))

            # 可得日期用法定披露截止日（数据源的"公告日期"是最新更正日，不可靠）：
            # Q1→4-30，中报→8-31，Q3→10-31，年报→次年4-30。保守、无前视。
            ann = _disclosure_deadline(rd)
            rows = {}
            for _, r in yjbb.iterrows():
                code = r["code"]
                rows[code] = {
                    "code": code, "report_date": rd, "announce_date": ann,
                    "eps": _num_val(r.get(_pick_col(yjbb, "每股收益"))),
                    "revenue": _num_val(r.get(_pick_col(yjbb, "营业总收入-营业总收入"))),
                    "revenue_yoy": _num_val(r.get(_pick_col(yjbb, "营业总收入-同比增长"))),
                    "revenue_qoq": _num_val(r.get(_pick_col(yjbb, "营业总收入-季度环比增长"))),
                    "net_profit": _num_val(r.get(_pick_col(yjbb, "净利润-净利润"))),
                    "net_profit_yoy": _num_val(r.get(_pick_col(yjbb, "净利润-同比增长"))),
                    "net_profit_qoq": _num_val(r.get(_pick_col(yjbb, "净利润-季度环比增长"))),
                    "bps": _num_val(r.get(_pick_col(yjbb, "每股净资产"))),
                    "roe": _num_val(r.get(_pick_col(yjbb, "净资产收益率"))),
                    # 聚宽 indicator.gross_profit_margin（毛利率%）= 东财「销售毛利率」
                    "gross_profit_margin": _num_val(
                        r.get(_pick_col(yjbb, "毛利率"))),
                }

            def merge(df, mapping):
                for _, r in df.iterrows():
                    row = rows.get(r["code"])
                    if row is None:
                        continue
                    for dst, src in mapping.items():
                        col = _pick_col(df, *src) if isinstance(src, tuple) else None
                        if col is None and isinstance(src, str):
                            col = src
                        if col:
                            row[dst] = _num_val(r.get(col))

            merge(zcfz, {  # 东财资负摘要单位为亿元 → 统一成元
                "total_assets": ("资产", "总资产"), "total_liabilities": ("负债", "总负债"),
                "equity": ("股东权益",), "debt_to_assets": ("资产负债率",),
                "total_assets_yoy": ("资产", "总资产同比"),
                "cash_and_cash_equivalents": ("资产", "货币资金"),
                "accounts_receivable": ("资产", "应收账款"),
                "inventory": ("资产", "存货"),
            })
            for row in rows.values():
                if row.get("debt_to_assets") is not None:
                    row["debt_to_assets"] = row["debt_to_assets"] / 100.0

            merge(xjll, {
                "net_operate_cash_flow": ("经营性", "净额"),
                "net_invest_cash_flow": ("投资性", "净额"),
                "net_finance_cash_flow": ("融资性", "净额"),
            })

            merge(lrb, {  # 利润表摘要（单位元，报告期累计）
                "operating_profit": ("营业利润",),
                "total_profit": ("利润总额",),
                "financial_expense": ("财务费用",),
            })

            cols = ["code", "report_date", "announce_date", "eps", "revenue",
                    "revenue_yoy", "revenue_qoq", "net_profit", "net_profit_yoy",
                    "net_profit_qoq", "bps", "roe", "gross_profit_margin",
                    "operating_profit", "total_profit", "financial_expense",
                    "total_assets",
                    "total_liabilities", "equity", "debt_to_assets",
                    "total_assets_yoy", "cash_and_cash_equivalents",
                    "accounts_receivable", "inventory", "net_operate_cash_flow",
                    "net_invest_cash_flow", "net_finance_cash_flow"]
            placeholders = ",".join("?" * len(cols))
            update_clause = ",".join(f"{c}=excluded.{c}" for c in cols
                                     if c not in ("code", "report_date"))
            sql = (f"INSERT INTO fundamentals_q ({','.join(cols)}) "
                   f"VALUES ({placeholders}) "
                   f"ON CONFLICT(code,report_date) DO UPDATE SET {update_clause}")
            conn.executemany(sql, [
                tuple(r.get(c) for c in cols) for r in rows.values()])
            conn.execute("INSERT OR REPLACE INTO meta VALUES (?,?)",
                         (f"qfetched:{rd}", today.isoformat()))
            conn.commit()
            logger.info("本地基本面: 已缓存 %s（%d 只）", rd, len(rows))


def _num_val(value):
    try:
        if value is None or value == "" or value == "--":
            return None
        f = float(value)
        return f
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------------------
# 查询
# ---------------------------------------------------------------------------

def fundamentals_rows(conn, asof: str, codes: set | None):
    """date 时点已披露的最新一期 + TTM 计算所需历史行。"""
    q = ("SELECT * FROM fundamentals_q WHERE announce_date <= ?"
         " AND report_date >= ?")
    params = [asof, str(int(asof[:4]) - 2) + "-01-01"]
    if codes:
        q += f" AND code IN ({','.join('?' * len(codes))})"
        params += list(codes)
    cur = conn.execute(q, params)
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, row)) for row in cur.fetchall()]


# ---------------------------------------------------------------------------
# 月度宏观序列（macro.run_query 数据源，统计局官方口径）
# ---------------------------------------------------------------------------

def _month_key(value):
    """date/'2026年11月份'/'2026-11' 等 → 'YYYY-MM-01'；解析失败 None。"""
    m = re.match(r"(\d{4})\D{0,4}(\d{1,2})", str(value))
    if not m:
        return None
    month = int(m.group(2))
    if not 1 <= month <= 12:
        return None
    return f"{int(m.group(1)):04d}-{month:02d}-01"


def _macro_add(series_map, name, df, month_col, *value_keywords):
    """把 df 的月份列+匹配值列并入 series_map[name]；先写入者保留。"""
    vc = _pick_col(df, *value_keywords)
    if vc is None:
        logger.warning("宏观数据缺少列 %s: %s", name, value_keywords)
        return
    base = series_map.setdefault(name, {})
    for rec in df.to_dict("records"):
        mk = _month_key(rec.get(month_col))
        val = _num_val(rec.get(vc))
        if mk is None or val is None:
            continue
        base.setdefault(mk, val)


def ensure_macro_month() -> None:
    """确保月度宏观序列已缓存；每月刷新一次。

    东财 yearly 接口覆盖早年但更新有滞后，新浪 macro_china_pmi 更新及时，
    两者按月份合并（先写入的东财口径优先，新浪只补缺口月份）。
    """
    month_key = date.today().strftime("%Y-%m")
    with _LOCK:
        conn = _connect()
        try:
            if conn.execute("SELECT value FROM meta WHERE key=?",
                            (f"macro:{month_key}",)).fetchone():
                return
            ak = _ak()
            series_map: dict = {}
            ok = 0
            try:
                df = _retry(ak.macro_china_pmi_yearly)
                _macro_add(series_map, "MAC_MANUFACTURING_PMI.pmi",
                           df, "日期", "今值")
                ok += 1
            except Exception as exc:  # noqa: BLE001
                logger.warning("拉取官方制造业PMI失败: %s", exc)
            try:
                df = _retry(ak.macro_china_non_man_pmi)
                _macro_add(series_map, "MAC_NONMANUFACTURING_PMI.pmi",
                           df, "日期", "今值")
                ok += 1
            except Exception as exc:  # noqa: BLE001
                logger.warning("拉取官方非制造业PMI失败: %s", exc)
            try:
                df = _retry(ak.macro_china_pmi)
                _macro_add(series_map, "MAC_MANUFACTURING_PMI.pmi",
                           df, "月份", "制造业-指数")
                _macro_add(series_map, "MAC_NONMANUFACTURING_PMI.pmi",
                           df, "月份", "非制造业-指数")
                ok += 1
            except Exception as exc:  # noqa: BLE001
                logger.warning("拉取月度PMI指数失败: %s", exc)
            try:
                df = _retry(ak.macro_china_money_supply)
                _macro_add(series_map, "MAC_MONEY_SUPPLY_MONTH.m2",
                           df, "月份", "M2", "数量")
                ok += 1
            except Exception as exc:  # noqa: BLE001
                logger.warning("拉取货币供应量M2失败: %s", exc)
            total = 0
            for name, series in series_map.items():
                rows = [(name, mk, mv) for mk, mv in series.items()]
                conn.executemany(
                    "INSERT OR REPLACE INTO macro_month VALUES (?,?,?)", rows)
                total += len(rows)
            if ok == 4 and total:
                conn.execute("INSERT OR REPLACE INTO meta VALUES (?,?)",
                             (f"macro:{month_key}", date.today().isoformat()))
            conn.commit()
            logger.info("本地宏观月度序列: 已缓存 %d 行（%d/4 接口成功）",
                        total, ok)
        finally:
            conn.close()


def macro_month_rows(conn, names):
    """{name: {stat_month: value}}；name 形如 'MAC_MANUFACTURING_PMI.pmi'。"""
    names = sorted(set(names))
    if not names:
        return {}
    ph = ",".join("?" * len(names))
    out = {n: {} for n in names}
    for name, month, value in conn.execute(
            f"SELECT name, stat_month, value FROM macro_month"
            f" WHERE name IN ({ph})", names):
        out[name][month] = value
    return out


def ensure_index_snapshot(conn, index_code: str) -> None:
    index_code = plain_code(index_code)
    has = conn.execute("SELECT COUNT(*) FROM index_constituents"
                       " WHERE index_code=?", (index_code,)).fetchone()[0]
    if has:
        return
    ak = _ak()
    snap = date.today().isoformat()
    rows = []
    try:
        if index_code.startswith("801"):
            # 申万行业指数（SW L1/L2/L3，801xxx）官方成分快照（含计入日期）。
            # 2021 修订废止的旧代码映射到后继指数，成分合并（口径差异打 WARNING）
            sources = _SW_SUCCESSOR_MAP.get(index_code, (index_code,))
            if len(sources) > 1:
                logger.warning(
                    "申万 %s 已在 2021 行业分类修订中调整，成分取后继指数 %s "
                    "合并（与聚宽原版口径存在差异）",
                    index_code, "+".join(sources))
            rows = []
            for src in sources:
                df = _retry(ak.index_component_sw, symbol=src)
                c_code = _pick_col(df, "代码") or "证券代码"
                c_name = _pick_col(df, "名称") or "证券名称"
                c_inc = _pick_col(df, "计入日期") or _pick_col(df, "纳入日期")
                rows += [
                    (str(r[c_code]).strip()[-6:], str(r[c_name]),
                     str(r[c_inc])[:10] if c_inc and r.get(c_inc) else None)
                    for _, r in df.iterrows()]
        elif index_code.startswith("399"):
            df = _retry(ak.index_stock_cons, symbol=index_code)
            c_code = _pick_col(df, "代码") or "品种代码"
            c_name = _pick_col(df, "名称") or "品种名称"
            c_inc = _pick_col(df, "纳入日期")
            rows = [(r[c_code].strip()[-6:], str(r[c_name]),
                     str(r[c_inc])[:10] if c_inc and r.get(c_inc) else None)
                    for _, r in df.iterrows()]
        else:
            df = _retry(ak.index_stock_cons_csindex, symbol=index_code)
            c_code = _pick_col(df, "成分券代码") or _pick_col(df, "代码")
            c_name = _pick_col(df, "成分券名称") or _pick_col(df, "名称")
            rows = [(str(r[c_code]).zfill(6), str(r[c_name]), None)
                    for _, r in df.iterrows()]
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"获取指数 {index_code} 成分失败: {exc}") from exc
    rows = [r for r in rows if r[0].startswith(_CODE_PREFIXES)]
    # 显式列名（表含 weight 列；REPLACE 仅在缓存为空时发生，不覆盖权重）
    conn.executemany(
        "INSERT OR REPLACE INTO index_constituents"
        " (index_code, snapshot_date, code, name, include_date)"
        " VALUES (?,?,?,?,?)",
        [(index_code, snap, c, n, d) for c, n, d in rows])
    conn.commit()
    logger.warning("指数 %s 成分为当前快照(%s，共%d只)——历史回测存在幸存者偏差",
                   index_code, snap, len(rows))


def ensure_index_weights(conn, index_code: str) -> bool:
    """中证系指数官方成分权重回填 index_constituents.weight。

    源：ak.index_stock_cons_weight_csindex（中证指数官网，含 weight 列）。
    申万(801)/深交所(399)系无免费官方权重源 → False（调用方等权回退）。
    已有权重行则跳过（快照级缓存，与成分快照同生命周期）。
    """
    index_code = plain_code(index_code)
    has = conn.execute(
        "SELECT COUNT(*) FROM index_constituents"
        " WHERE index_code=? AND weight IS NOT NULL",
        (index_code,)).fetchone()[0]
    if has:
        return True
    if index_code.startswith(("801", "399")):
        return False
    ak = _ak()
    try:
        df = _retry(ak.index_stock_cons_weight_csindex, symbol=index_code)
    except Exception as exc:  # noqa: BLE001
        logger.warning("指数 %s 权重拉取失败: %s", index_code, exc)
        return False
    c_code = _pick_col(df, "代码") or "成分券代码"
    c_w = _pick_col(df, "权重")
    if c_code is None or c_w is None:
        return False
    rows = []
    for _, r in df.iterrows():
        code = plain_code(str(r[c_code]))
        try:
            w = float(r[c_w])
        except (TypeError, ValueError):
            continue
        if w > 0:
            rows.append((w, index_code, code))
    if not rows:
        return False
    conn.executemany(
        "UPDATE index_constituents SET weight=? WHERE index_code=? AND code=?",
        rows)
    conn.commit()
    logger.info("指数 %s 官方权重: 回填 %d 条", index_code, len(rows))
    return True


def ensure_industry(conn) -> None:
    has = conn.execute("SELECT COUNT(*) FROM industry").fetchone()[0]
    if has > 1000:
        return
    ak = _ak()
    boards = _retry(ak.stock_board_industry_name_em)
    name_col = _pick_col(boards, "板块名称") or "板块名称"
    rows = []
    for _, b in boards.iterrows():
        board = str(b[name_col])
        try:
            cons = _retry(ak.stock_board_industry_cons_em, symbol=board,
                          tries=2, wait=1.0)
        except Exception:  # noqa: BLE001
            logger.warning("行业板块 %s 成分获取失败，跳过", board)
            continue
        c_code = _pick_col(cons, "代码")
        c_name = _pick_col(cons, "名称")
        for _, r in cons.iterrows():
            code = plain_code(str(r[c_code]))
            if code.startswith(_CODE_PREFIXES):
                rows.append((code, str(r[c_name]), board))
    if rows:
        conn.executemany("INSERT OR REPLACE INTO industry VALUES (?,?,?)", rows)
        conn.commit()
        logger.info("本地行业分类: 已缓存 %d 条", len(rows))
