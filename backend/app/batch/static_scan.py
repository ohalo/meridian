# -*- coding: utf-8 -*-
"""策略源码静态扫描：分类（可跑/不支持/非策略/待复核）+ 配置特征提取。

分类规则（优先级从高到低）：
1. 无 `def initialize(` → not_strategy（研究脚本/笔记等）
2. import jqlib（Alpha191 因子库）→ unsupported
3. 调用 get_fundamentals → unsupported（本地 bundle 无 rqdatac 基本面数据）
4. 调用 get_index_stocks / get_industry / get_concept / get_sz50_stocks /
   get_csi500_stocks / get_margin_stocks / get_money_flow → unsupported（成分/行业数据）
5. 期货/期权类 API（get_dominant_future、get_future_*、option 合约交易）→ unsupported
6. import 重型依赖（sklearn/torch/tensorflow/xgboost/lightgbm/akshare/tushare/
   pandas_ta 等）→ needs_review（环境未装依赖，人工复核后可手动跑）
7. 其余 → runnable（日线兼容层可执行）

特征提取（ast）：set_benchmark 字面量、set_order_cost 参数、调度方式统计、
数据 API 使用统计——批量执行时用 benchmark/费用构建 config。
"""
from __future__ import annotations

import ast
import re
from typing import Any

from app.batch.jq_compat import read_source_text, strip_preamble

# 需要 rqdatac / 本地不可用的聚宽 API → 不支持原因
# get_fundamentals/get_index_stocks/get_industry/get_sz50/csi500/hs300 已由
# 本地缓存层（jq_local_data + akshare）支持，不再拦截
_RQDATA_REQUIRED_CALLS = {
    "get_concept": "概念板块数据（需要 rqdatac）",
    "get_concept_stocks": "概念板块成分股（需要 rqdatac，本地免费源无）",
    "get_margin_stocks": "融资融券标的（需要 rqdatac）",
    "get_money_flow": "资金流数据（需要 rqdatac）",
}

# 期货/期权交易类调用前缀（日线股票回测不支持）
_FUTURES_OPTION_PREFIXES = ("get_future", "get_dominant", "get_maturity",
                            "option_", "get_option")

# 重型第三方依赖：venv 可 import 即放行，装不上的才 needs_review
_HEAVY_IMPORTS = {
    "sklearn": "scikit-learn", "tensorflow": "tensorflow", "torch": "pytorch",
    "keras": "keras", "xgboost": "xgboost", "lightgbm": "lightgbm",
    "akshare": "akshare", "tushare": "tushare", "pandas_ta": "pandas_ta",
    "statsmodels": "statsmodels", "scipy": "scipy", "networkx": "networkx",
    "gensim": "gensim", "matplotlib": "matplotlib",
}


def _heavy_import_blocked(mod: str) -> bool:
    """模块能否 import（结果缓存）；能 import 的重依赖不再拦 needs_review。"""
    cache = getattr(_heavy_import_blocked, "_cache", None)
    if cache is None:
        cache = _heavy_import_blocked._cache = {}
    if mod not in cache:
        import importlib.util
        try:
            cache[mod] = importlib.util.find_spec(mod) is None
        except (ImportError, ValueError, ModuleNotFoundError):
            cache[mod] = True
    return cache[mod]

# JQ 专业数据模块（需要 rqdatac，本地不可用）——import 或属性调用即拦截
_JQ_DATA_MODULES = {
    "finance": "财务数据", "option": "期权数据", "bond": "债券数据",
    "macro": "宏观数据", "econ": "经济数据",
}
_FINANCE_USAGE_RE = re.compile(r"\bfinance\.\w+")

_BENCHMARK_RE = re.compile(r"""set_benchmark\(\s*['"]([0-9A-Za-z.]+)['"]""")
# 期货/期权合约代码字面量（如 'IF1809'、'RB2601'、'm1809'、'xxx.ZCE' 等）
_FUTURES_LITERAL_RES = (
    re.compile(r"""['"][A-Za-z]{1,3}\d{3,4}['"]"""),
    re.compile(r"""['"]\w+\.(?:XSGE|DCE|ZCE|GFEX|SHFE|INE)['"]"""),
)

# 分钟级数据请求（两种模式：① 历史/行情函数调用参数里出现 '1m'/'5m'/'60min'
# 等；② unit=/frequency=/scale= 关键字参数直接赋分钟值。小写 m=分钟，
# 大写 '1M' 为月线不误伤）——批量回测仅日线
_MINUTE_USAGE_RE = re.compile(
    r"""(?:(?:attribute_history|get_bars|get_price|history|get_data)\s*\("""
    r"""(?:[^()]{0,400}?)['"][1-9]\d*m(?:in)?['"]"""
    r"""|(?:unit|frequency|scale)\s*=\s*['"][1-9]\d*m(?:in)?['"])""",
    re.S,
)
_ORDER_COST_RE = re.compile(
    r"set_order_cost\(\s*OrderCost\((?P<args>[^)]*)\)\s*,\s*type\s*=\s*['\"](\w+)['\"]",
    re.S)
_KV_RE = re.compile(r"(\w+)\s*=\s*([0-9.eE+-]+)")


def _collect_calls(tree: ast.AST) -> set[str]:
    """收集所有被调用的函数名（含属性调用末段名）。"""
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name):
                names.add(func.id)
            elif isinstance(func, ast.Attribute):
                names.add(func.attr)
    return names


def _collect_imports(tree: ast.AST) -> tuple[set[str], set[str]]:
    """返回 (顶层模块名集合, from-import 模块名集合)。"""
    mods: set[str] = set()
    froms: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                mods.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                froms.add(node.module.split(".")[0])
                mods.add(node.module.split(".")[0])
    return mods, froms


def _parse_order_cost(text: str) -> dict[str, Any] | None:
    match = _ORDER_COST_RE.search(text)
    if not match:
        return None
    args_text = match.group("args")
    kwargs = {k: float(v) for k, v in _KV_RE.findall(args_text)}
    kwargs["type"] = match.group(2)
    return kwargs


def scan_file(path: str) -> dict:
    """扫描单个策略文件，返回分类与特征 dict。

    Returns:
        {
          'classification': runnable|unsupported|not_strategy|needs_review,
          'reasons': [str],
          'features': {'benchmark':..., 'order_cost':..., 'imports':..., 'calls_sample':...,
                       'schedules': {...}, 'data_apis': [...], 'code_lines': int,
                       'strip_warning': bool}
        }
    """
    text = read_source_text(path)
    stripped_text = strip_preamble(text)
    strip_warning = stripped_text.strip() != text.strip()

    result: dict[str, Any] = {
        "classification": "runnable",
        "reasons": [],
        "features": {
            "benchmark": None,
            "order_cost": None,
            "imports": [],
            "schedules": {},
            "data_apis": [],
            "code_lines": len(stripped_text.splitlines()),
            "strip_warning": strip_warning,
        },
    }

    if "def initialize(" not in stripped_text and "def initialize (" not in stripped_text:
        result["classification"] = "not_strategy"
        result["reasons"].append("未定义 initialize()（非聚宽回测策略结构）")
        return result

    try:
        tree = ast.parse(stripped_text)
    except SyntaxError as exc:
        result["classification"] = "unsupported"
        result["reasons"].append(f"语法错误（剥离文章头尾后仍无法解析）: 第{exc.lineno}行 {exc.msg}")
        return result

    calls = _collect_calls(tree)
    mods, froms = _collect_imports(tree)

    reasons = result["reasons"]

    # 2) jqlib / jqfactor 因子库
    if "jqlib" in mods or "jqlib" in froms or "jqlib" in calls:
        reasons.append("jqlib 因子库（Alpha191 等）不支持")
    if "jqfactor" in mods or "jqfactor" in froms:
        reasons.append("jqfactor 因子库不支持")

    # 2c) 分钟级数据请求（日线批量回测无法提供分钟历史）
    if _MINUTE_USAGE_RE.search(stripped_text):
        reasons.append("分钟级数据请求（批量回测为日线频率，无分钟历史数据）")

    # 2b) JQ 专业数据模块（finance/option/bond/macro/econ）
    data_mod_hits = sorted(m for m in (mods | froms) if m in _JQ_DATA_MODULES)
    finance_usage = bool(_FINANCE_USAGE_RE.search(stripped_text))
    if data_mod_hits or finance_usage:
        hits = sorted(set(data_mod_hits) | ({"finance"} if finance_usage else set()))
        reasons.append("JQ 专业数据模块不支持（需要 rqdatac）: "
                       + ", ".join(f"{m}({_JQ_DATA_MODULES.get(m, '?')})" for m in hits))

    # 3/4) rqdatac 依赖 API
    for api, reason in _RQDATA_REQUIRED_CALLS.items():
        if api in calls:
            reasons.append(reason)

    # 5) 期货/期权
    futures_hits = sorted(
        name for name in calls
        if any(name.startswith(prefix) for prefix in _FUTURES_OPTION_PREFIXES)
    )
    if futures_hits:
        reasons.append(f"期货/期权交易 API 不支持（日线股票回测）: {', '.join(futures_hits[:5])}")
    elif any(rx.search(stripped_text) for rx in _FUTURES_LITERAL_RES):
        reasons.append("期货/期权合约代码（日线股票回测不支持期货交易）")

    # 6) 重型依赖（venv 已能 import 的放行）
    heavy_hits = sorted(name for name in (mods | froms)
                        if name in _HEAVY_IMPORTS
                        and _heavy_import_blocked(name))
    if heavy_hits:
        result["classification"] = "needs_review"
        reasons.append("重型第三方依赖（未确认环境可用）: " + ", ".join(
            f"{m}({_HEAVY_IMPORTS[m]})" for m in heavy_hits))

    # 分类收敛：unsupported 优先于 needs_review
    if reasons and result["classification"] != "needs_review":
        result["classification"] = "unsupported"
    elif reasons and any("不支持" in r or "需要 rqdatac" in r for r in reasons):
        result["classification"] = "unsupported"

    # 特征提取
    bench_match = _BENCHMARK_RE.search(stripped_text)
    if bench_match:
        result["features"]["benchmark"] = bench_match.group(1)
    result["features"]["order_cost"] = _parse_order_cost(stripped_text)
    result["features"]["imports"] = sorted(mods | froms)[:30]
    result["features"]["schedules"] = {
        "run_daily": len(re.findall(r"\brun_daily\(", stripped_text)),
        "run_weekly": len(re.findall(r"\brun_weekly\(", stripped_text)),
        "run_monthly": len(re.findall(r"\brun_monthly\(", stripped_text)),
        "handle_data": 1 if re.search(r"\bdef handle_data\(", stripped_text) else 0,
        "every_bar": 1 if "every_bar" in stripped_text else 0,
    }
    data_apis = [api for api in (
        "attribute_history", "get_price", "get_bars", "get_current_data",
        "get_all_securities", "get_trade_days", "get_extras", "is_open",
        "get_stock_status", "history",
    ) if api in calls]
    result["features"]["data_apis"] = data_apis
    return result


def commission_mapping(order_cost: dict | None) -> dict:
    """聚宽 set_order_cost 声明 → rqalpha config 映射（仅 type='stock' 有意义；
    fund 类型由 jq_compat 运行时注册 decider，这里返回空映射）。

    rqalpha 基准：股票佣金万八（multiplier=1）、印花税千五（tax_multiplier=1）。
    """
    if not order_cost:
        return {}
    cost_type = str(order_cost.get("type", "stock")).lower()
    if cost_type not in ("stock",):
        return {}
    mapping: dict[str, float] = {}
    open_comm = float(order_cost.get("open_commission") or 0.0)
    close_comm = float(order_cost.get("close_commission") or open_comm)
    commission = max(open_comm, close_comm)
    if commission > 0:
        mapping["stock_commission_multiplier"] = round(
            commission / 0.0008, 6)
    close_tax = float(order_cost.get("close_tax") or 0.0)
    if close_tax > 0:
        mapping["tax_multiplier"] = round(close_tax / 0.0005, 6)
    min_commission = order_cost.get("min_commission")
    if min_commission is not None:
        mapping["stock_min_commission"] = float(min_commission)
    return mapping