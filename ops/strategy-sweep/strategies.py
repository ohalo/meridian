"""48 条候选策略源码生成器：24 族 × 2 参数变体（RQAlpha，日线，只做多）。

每个 builder 是纯函数：参数 → 自包含策略源码字符串。
规约：history_bars 取数必须判 None/长度；留 2% 现金；只用 numpy 手算指标。
"""
from string import Template

ETF_WIDE = ["510300.XSHG", "510500.XSHG", "159915.XSHE", "588000.XSHG"]
ETF_DEFENSE = "511880.XSHG"
ETF_GOLD = "518880.XSHG"
ETF_SECTOR = ["512880.XSHG", "512010.XSHG", "516160.XSHG"]
STOCK_POOL = ["600519.XSHG", "000858.XSHE", "601318.XSHG", "600036.XSHG",
              "600900.XSHG", "601899.XSHG", "002594.XSHE", "600276.XSHG",
              "601012.XSHG", "300750.XSHE"]
HS300 = "510300.XSHG"

# ---------------------------------------------------------------- 模板

SIG_TMPL = Template('''# ${name}：${desc}
from rqalpha.api import *
import numpy as np

${helpers}UNIVERSE = ${universe}
FRAC = ${frac}

def init(context):
    pass

def handle_bar(context, bar_dict):
    for s in UNIVERSE:
        try:
            c = history_bars(s, ${need}, "1d", "close")
        except Exception:
            continue
        if c is None or len(c) < ${need}:
            continue
        c = np.asarray(c, dtype=float)
        pos = context.portfolio.positions[s]
        if pos.quantity == 0 and (${buy}):
            order_target_percent(s, FRAC)
        elif pos.quantity > 0 and (${sell}):
            order_target_percent(s, 0.0)
''')

VOL_TMPL = Template('''# ${name}：${desc}
from rqalpha.api import *
import numpy as np

UNIVERSE = ${universe}
FRAC = ${frac}

def init(context):
    pass

def handle_bar(context, bar_dict):
    for s in UNIVERSE:
        try:
            c = history_bars(s, ${need}, "1d", "close")
            v = history_bars(s, ${need}, "1d", "volume")
        except Exception:
            continue
        if c is None or v is None or len(c) < ${need} or len(v) < ${need}:
            continue
        c = np.asarray(c, dtype=float)
        v = np.asarray(v, dtype=float)
        pos = context.portfolio.positions[s]
        if pos.quantity == 0 and (${buy}):
            order_target_percent(s, FRAC)
        elif pos.quantity > 0 and (${sell}):
            order_target_percent(s, 0.0)
''')

ROT_TMPL = Template('''# ${name}：${desc}
from rqalpha.api import *
import numpy as np

UNIVERSE = ${universe}
DEF = ${defn}
LOOK, HOLD, REB, ABSMIN = ${look}, ${hold}, ${reb}, ${absm}

def init(context):
    context.bar_no = 0
    context.seen = set()

def handle_bar(context, bar_dict):
    context.bar_no += 1
    if (context.bar_no - 1) % REB != 0:
        return
    scored = []
    for s in UNIVERSE:
        try:
            c = history_bars(s, LOOK + 1, "1d", "close")
        except Exception:
            continue
        if c is None or len(c) < LOOK + 1:
            continue
        c = np.asarray(c, dtype=float)
        context.seen.add(s)
        scored.append((c[-1] / c[-LOOK - 1] - 1.0, s))
    if not scored:
        return
    scored.sort(reverse=True)
    picks = [s for m, s in scored[:HOLD] if m > ABSMIN]
    if not picks and DEF is not None:
        try:
            ok_def = history_bars(DEF, 2, "1d", "close") is not None
        except Exception:
            ok_def = False
        if ok_def:
            context.seen.add(DEF)
            picks = [DEF]
    frac = 0.98 / len(picks) if picks else 0.0
    for s in picks:
        order_target_percent(s, frac)
    for s in list(context.seen):
        if s not in picks and context.portfolio.positions[s].quantity > 0:
            order_target_percent(s, 0.0)
''')

LOWVOL_TMPL = Template('''# ${name}：${desc}
from rqalpha.api import *
import numpy as np

UNIVERSE = ${universe}
LOOK, HOLD, REB = ${look}, ${hold}, ${reb}

def init(context):
    context.bar_no = 0

def handle_bar(context, bar_dict):
    context.bar_no += 1
    if (context.bar_no - 1) % REB != 0:
        return
    scored = []
    for s in UNIVERSE:
        try:
            c = history_bars(s, LOOK + 1, "1d", "close")
        except Exception:
            continue
        if c is None or len(c) < LOOK + 1:
            continue
        c = np.asarray(c, dtype=float)
        r = c[1:] / c[:-1] - 1.0
        scored.append((-r[-LOOK:].std(), s))
    if not scored:
        return
    scored.sort(reverse=True)
    picks = [s for _, s in scored[:HOLD]]
    frac = 0.98 / len(picks)
    for s in picks:
        order_target_percent(s, frac)
    for s in UNIVERSE:
        if s not in picks and context.portfolio.positions[s].quantity > 0:
            order_target_percent(s, 0.0)
''')

DEF_TREND_TMPL = Template('''# ${name}：${desc}
from rqalpha.api import *
import numpy as np

SYM = "${sym}"
DEF = "${defn}"

def init(context):
    context.ma = ${ma}

def handle_bar(context, bar_dict):
    c = history_bars(SYM, context.ma + 1, "1d", "close")
    if c is None or len(c) < context.ma + 1:
        return
    c = np.asarray(c, dtype=float)
    up = c[-1] > c[-context.ma:].mean()
    order_target_percent(SYM, 0.98 if up else 0.0)
    order_target_percent(DEF, 0.98 if not up else 0.0)
''')

VOL_SW_TMPL = Template('''# ${name}：${desc}
from rqalpha.api import *
import numpy as np

SYM = "510300.XSHG"
DEF = "511880.XSHG"
THR = ${thr}

def init(context):
    pass

def handle_bar(context, bar_dict):
    c = history_bars(SYM, 42, "1d", "close")
    if c is None or len(c) < 42:
        return
    c = np.asarray(c, dtype=float)
    r = c[1:] / c[:-1] - 1.0
    vol = r[-20:].std() * np.sqrt(252.0)
    main = vol < THR
    order_target_percent(SYM, 0.98 if main else 0.0)
    order_target_percent(DEF, 0.98 if not main else 0.0)
''')

GRID_TMPL = Template('''# ${name}：${desc}
from rqalpha.api import *
import numpy as np

SYM = "510300.XSHG"

def init(context):
    context.step = ${step}
    context.anchor = None

def handle_bar(context, bar_dict):
    c = history_bars(SYM, 2, "1d", "close")
    if c is None or len(c) < 2:
        return
    p = float(c[-1])
    if context.anchor is None:
        context.anchor = p
    if abs(p / context.anchor - 1.0) > 0.15:
        context.anchor = p
    lvl = int((p - context.anchor) / (context.step * context.anchor))
    lvl = max(-2, min(2, lvl))
    order_target_percent(SYM, 0.5 + 0.24 * lvl)
''')

ATR_TMPL = Template('''# ${name}：${desc}
from rqalpha.api import *
import numpy as np

UNIVERSE = ${universe}

def init(context):
    context.hi = {}
    context.ma = ${ma}
    context.k = ${k}
    context.frac = 0.98 / len(UNIVERSE)

def handle_bar(context, bar_dict):
    need = max(context.ma, 15) + 1
    for s in UNIVERSE:
        try:
            h = history_bars(s, need, "1d", "high")
            l = history_bars(s, need, "1d", "low")
            c = history_bars(s, need, "1d", "close")
        except Exception:
            continue
        if h is None or l is None or c is None or min(len(h), len(l), len(c)) < need:
            continue
        h = np.asarray(h, dtype=float)
        l = np.asarray(l, dtype=float)
        c = np.asarray(c, dtype=float)
        tr = np.maximum(h[1:] - l[1:],
                        np.maximum(np.abs(h[1:] - c[:-1]), np.abs(l[1:] - c[:-1])))
        atr = max(tr[-14:].mean(), 1e-8)
        pos = context.portfolio.positions[s]
        if pos.quantity == 0:
            if c[-1] > c[-context.ma:].mean():
                context.hi[s] = c[-1]
                order_target_percent(s, context.frac)
        else:
            context.hi[s] = max(context.hi.get(s, c[-1]), c[-1])
            if c[-1] < context.hi[s] - context.k * atr:
                order_target_percent(s, 0.0)
''')

STOP_TMPL = Template('''# ${name}：${desc}
from rqalpha.api import *
import numpy as np

UNIVERSE = ${universe}

def init(context):
    context.entry = {}
    context.frac = 0.98 / len(UNIVERSE)

def handle_bar(context, bar_dict):
    for s in UNIVERSE:
        c = history_bars(s, 61, "1d", "close")
        if c is None or len(c) < 61:
            continue
        c = np.asarray(c, dtype=float)
        ma = c[-60:].mean()
        pos = context.portfolio.positions[s]
        if pos.quantity == 0:
            if c[-1] > ma:
                context.entry[s] = c[-1]
                order_target_percent(s, context.frac)
        else:
            if c[-1] < context.entry.get(s, c[-1]) * (1.0 - ${stop}) or c[-1] < ma:
                order_target_percent(s, 0.0)
                context.entry.pop(s, None)
''')

# ---------------------------------------------------------------- 内联指标（写进策略源码，自包含）

HELP_RSI = '''def _rsi(c, n):
    d = np.diff(c)
    if len(d) <= n:
        return 50.0
    up = np.clip(d, 0.0, None)
    dn = np.clip(-d, 0.0, None)
    au, ad = up[:n].mean(), dn[:n].mean()
    for i in range(n, len(d)):
        au = (au * (n - 1) + up[i]) / n
        ad = (ad * (n - 1) + dn[i]) / n
    if ad <= 1e-12:
        return 100.0
    return 100.0 - 100.0 / (1.0 + au / ad)

'''

HELP_MACD = '''def _ema_series(a, n):
    out = np.empty(len(a))
    out[0] = a[0]
    k = 2.0 / (n + 1)
    for i in range(1, len(a)):
        out[i] = a[i] * k + out[i - 1] * (1 - k)
    return out

def _macd(c, f, s, g):
    dif = _ema_series(c, f) - _ema_series(c, s)
    dea = _ema_series(dif, g)
    return dif[-1], dea[-1]

'''

# ---------------------------------------------------------------- builders

def _sig(name, desc, universe, need, buy, sell, helpers=""):
    frac = round(0.98 / len(universe), 4)
    return SIG_TMPL.substitute(name=name, desc=desc, helpers=helpers,
                               universe=repr(universe), need=need,
                               buy=buy, sell=sell, frac=frac)


def build_all():
    out = {}

    def add(name, src):
        assert name not in out, name
        out[name] = src

    # S01/S14 双均线择时
    for fid, grp, uni in (("01", "ETF", [HS300]), ("14", "STK", STOCK_POOL)):
        for f, s in ((5, 20), (10, 60)):
            nm = f"S{fid}-{grp}_MA_{f}x{s}"
            add(nm, _sig(nm, f"双均线 {f}/{s} 择时（金叉持有/死叉清仓）", uni, s + 1,
                         f"c[-{f}:].mean() > c[-{s}:].mean()",
                         f"c[-{f}:].mean() < c[-{s}:].mean()"))

    # S02 宽基动量轮动 / S13 个股截面动量 / S11 黄金-股票相对强弱
    add("S02-ETF_ROT_w20h1", ROT_TMPL.substitute(
        name="S02-ETF_ROT_w20h1", desc="宽基20日动量轮动持有1只/每20日调", universe=repr(ETF_WIDE),
        defn="None", look=20, hold=1, reb=20, absm=-9.0))
    add("S02-ETF_ROT_w60h2", ROT_TMPL.substitute(
        name="S02-ETF_ROT_w60h2", desc="宽基60日动量轮动持有2只/每20日调", universe=repr(ETF_WIDE),
        defn="None", look=60, hold=2, reb=20, absm=-9.0))
    add("S13-STK_MOM_20r5", ROT_TMPL.substitute(
        name="S13-STK_MOM_20r5", desc="蓝筹池20日截面动量持有2只/每5日调", universe=repr(STOCK_POOL),
        defn="None", look=20, hold=2, reb=5, absm=-9.0))
    add("S13-STK_MOM_60r20", ROT_TMPL.substitute(
        name="S13-STK_MOM_60r20", desc="蓝筹池60日截面动量持有3只+绝对动量过滤/每20日调",
        universe=repr(STOCK_POOL), defn="None", look=60, hold=3, reb=20, absm=0.0))
    add("S11-ETF_GOLD_20", ROT_TMPL.substitute(
        name="S11-ETF_GOLD_20", desc="沪深300与黄金ETF 20日相对强弱，强者优先",
        universe=repr([HS300, ETF_GOLD]), defn="None", look=20, hold=1, reb=20, absm=-9.0))
    add("S11-ETF_GOLD_60pos", ROT_TMPL.substitute(
        name="S11-ETF_GOLD_60pos", desc="沪深300与黄金ETF 60日相对强弱+动量为正才持仓",
        universe=repr([HS300, ETF_GOLD]), defn="None", look=60, hold=1, reb=20, absm=0.0))

    # S03 趋势+货币ETF防御
    for ma in (200, 60):
        nm = f"S03-ETF_DEF_MA{ma}"
        add(nm, DEF_TREND_TMPL.substitute(name=nm, desc=f"510300 上{ma}日线持有，否则货币ETF",
                                          sym=HS300, defn=ETF_DEFENSE, ma=ma))

    # S04 行业动量轮动（防御位货币ETF）
    for look in (20, 60):
        nm = f"S04-ETF_SECT_m{look}"
        add(nm, ROT_TMPL.substitute(
            name=nm, desc=f"行业ETF {look}日动量买最强，全负则货币ETF/每20日调",
            universe=repr(ETF_SECTOR), defn=repr(ETF_DEFENSE),
            look=look, hold=1, reb=20, absm=0.0))

    # S05/S16 布林波段
    for fid, grp, uni, params in (("05", "ETF", ["510050.XSHG"], ((20, 2.0), (60, 2.0))),
                                  ("16", "STK", STOCK_POOL, ((20, 2.0), (10, 1.5)))):
        for n, k in params:
            nm = f"S{fid}-{grp}_BOLL_{n}x{str(k).replace('.', '')}"
            add(nm, _sig(nm, f"布林{n}日{k}倍：穿下轨买入，回中轨离场", uni, n,
                         f"c[-1] < c[-{n}:].mean() - {k} * c[-{n}:].std()",
                         "c[-1] > c[-20:].mean()"))

    # S06 MACD 择时（510500）
    for f, s, g in ((12, 26, 9), (5, 35, 5)):
        nm = f"S06-ETF_MACD_{f}_{s}_{g}"
        expr = f"_macd(c, {f}, {s}, {g})"
        add(nm, _sig(nm, f"MACD({f},{s},{g}) DIF上穿DEA持有，下穿清仓", ["510500.XSHG"],
                     60, f"{expr}[0] > {expr}[1]", f"{expr}[0] < {expr}[1]", HELP_MACD))

    # S07/S15 RSI
    for fid, grp, uni, params in (("07", "ETF", [HS300], ((2, 10, 50), (5, 15, 60))),
                                  ("15", "STK", STOCK_POOL, ((2, 5, 70), (3, 10, 70)))):
        for n, b, sl in params:
            nm = f"S{fid}-{grp}_RSI_{n}_{b}_{sl}"
            add(nm, _sig(nm, f"RSI({n})<{b}超卖买入，>{sl}离场", uni, 45,
                         f"_rsi(c, {n}) < {b}", f"_rsi(c, {n}) > {sl}", HELP_RSI))

    # S08 网格（510300）
    for step, tag in ((0.03, "3"), (0.05, "5")):
        nm = f"S08-ETF_GRID_{tag}"
        add(nm, GRID_TMPL.substitute(name=nm, desc=f"±{tag}%五档网格（±15%重锚）", step=step))

    # S09/S18 唐奇安/海龟突破
    for fid, grp, uni in (("09", "ETF", ["510050.XSHG"]), ("18", "STK", STOCK_POOL)):
        for n, m in ((20, 10), (55, 20)):
            nm = f"S{fid}-{grp}_DONCH_{n}_{m}"
            add(nm, _sig(nm, f"突破{n}日新高买入，跌破{m}日新低离场", uni, n + 1,
                         f"c[-1] > c[-{n + 1}:-1].max()", f"c[-1] < c[-{m}:].min()"))

    # S10/S19 ATR 追踪止损
    for fid, grp, uni, params in (("10", "ETF", ["159915.XSHE"], ((20, 2.0), (60, 3.0))),
                                  ("19", "STK", STOCK_POOL, ((20, 2.5), (10, 2.0)))):
        for ma, k in params:
            nm = f"S{fid}-{grp}_ATR_{ma}_{str(k).replace('.', '')}"
            add(nm, ATR_TMPL.substitute(name=nm, desc=f"上{ma}日线买入，高点回撤{k}×ATR14止损",
                                        universe=repr(uni), ma=ma, k=k))

    # S12 低波动防御（510300 vs 货币ETF）
    for thr, tag in ((0.30, "30"), (0.40, "40")):
        nm = f"S12-ETF_VOL_{tag}"
        add(nm, VOL_SW_TMPL.substitute(name=nm, desc=f"20日年化波动>{tag}%切货币ETF", thr=thr))

    # S17 量能突破（个股）
    for n, k, tag in ((20, 1.5, "15"), (60, 2.0, "20")):
        nm = f"S17-STK_BREAK_{n}_{tag}"
        add(nm, VOL_TMPL.substitute(
            name=nm, desc=f"破{n}日新高且量>20日均量{k}倍买入，跌破MA10离场",
            universe=repr(STOCK_POOL), frac=0.098, need=max(n + 1, 21),
            buy=f"c[-1] >= c[-{n + 1}:-1].max() and v[-1] > v[-21:-1].mean() * {k}",
            sell="c[-1] < c[-10:].mean()"))

    # S20 均值回归（个股）
    for x, tag in ((0.05, "5"), (0.03, "3")):
        nm = f"S20-STK_MR_{tag}"
        add(nm, _sig(nm, f"低于MA20的{int(x * 100)}%买入，回到MA20上离场", STOCK_POOL, 20,
                     f"c[-1] < c[-20:].mean() * {1 - x}", "c[-1] > c[-20:].mean()"))

    # S21 新高动量（个股）
    for n in (10, 20):
        nm = f"S21-STK_NEWHI_{n}"
        add(nm, _sig(nm, f"{n}日新高买入，跌破MA10离场", STOCK_POOL, n,
                     "c[-1] >= c[-{0}:].max()".format(n), "c[-1] < c[-10:].mean()"))

    # S22 低波动选股（个股）
    add("S22-STK_LOVOL_20h3", LOWVOL_TMPL.substitute(
        name="S22-STK_LOVOL_20h3", desc="20日波动最低3只/每20日调", universe=repr(STOCK_POOL),
        look=20, hold=3, reb=20))
    add("S22-STK_LOVOL_60h2", LOWVOL_TMPL.substitute(
        name="S22-STK_LOVOL_60h2", desc="60日波动最低2只/每20日调", universe=repr(STOCK_POOL),
        look=60, hold=2, reb=20))

    # S23 趋势+固定止损（个股）
    for stop, tag in ((0.08, "8"), (0.05, "5")):
        nm = f"S23-STK_STOP_{tag}"
        add(nm, STOP_TMPL.substitute(name=nm, desc=f"上60日线买入，-{tag}%固定止损或跌破MA60离场",
                                     universe=repr(STOCK_POOL), stop=stop))

    # S24 量价齐升（个股）
    for k, tag in ((3, "3"), (5, "5")):
        nm = f"S24-STK_VOLUP_{tag}"
        add(nm, VOL_TMPL.substitute(
            name=nm, desc=f"连涨{k}日且逐日放量买入，跌破MA10离场", universe=repr(STOCK_POOL),
            frac=0.098, need=21,
            buy=f"all(c[-i] > c[-i - 1] and v[-i] > v[-i - 1] for i in range(1, {k + 1}))",
            sell="c[-1] < c[-10:].mean()"))

    return out


if __name__ == "__main__":
    all_src = build_all()
    import ast
    assert len(all_src) == 48, f"应为48条，实际 {len(all_src)}"
    for nm, src in all_src.items():
        ast.parse(src)
        assert "def init(" in src and "def handle_bar(" in src, nm
    print(f"OK {len(all_src)} strategies, 全部语法通过")
