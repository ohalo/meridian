#!/usr/bin/env python3
"""策略选优流水线：register | main | filter-in | oos | rank | paper | verify | status"""
import argparse, json, os, sys, time, urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import meridian_api as m
from strategies import build_all

IN = ("2019-01-01", "2024-12-31")
OOS = ("2025-01-01", "2026-11-30")
HERE = os.path.dirname(os.path.abspath(__file__))
RUN_TIMEOUT = 960
POLL = 10
METRIC_KEYS = ("total_returns", "annualized_returns", "max_drawdown", "sharpe", "win_rate")


TERMINAL = ("FINISHED", "SUCCESS", "FAILED", "CANCELLED", "NO_TRADE")


def _finish(rec, job):
    res = m.run_result(job)
    s = res.get("summary") or {}
    rec["metrics"] = {k: s.get(k) for k in METRIC_KEYS}
    rec["metrics"]["trades_total"] = res.get("trades_total")


def _run_one(name, window):
    """提交（或续跟已有 job）并轮询到终态；对瞬时 API 故障容错，绝不抛出。"""
    key = f"{name}|{window[0]}"
    prev = m.load_ledger()["runs"].get(key) or {}
    rec = {"status": "ERROR", "log": ""}
    try:
        if prev.get("job_id") and prev.get("status", "").upper() not in TERMINAL:
            job, rec = prev["job_id"], dict(prev)  # 续跟已提交任务，不重复提交
        else:
            job = m.submit_run(name, *window).get("job_id")
            rec = {"job_id": job, "status": "SUBMITTED", "log": ""}
        t0 = time.time()
        while time.time() - t0 < RUN_TIMEOUT:
            time.sleep(POLL)
            try:
                st = m.run_status(job).get("status", "")
            except BaseException as e:  # 瞬时故障继续轮询，不杀线程
                rec["log"] = (rec.get("log", "") + " poll:" + repr(e)[:120])[-400:]
                continue
            if not st:
                continue
            rec["status"] = st
            if st.upper() in TERMINAL:
                break
        if rec["status"].upper() in ("FINISHED", "SUCCESS"):
            _finish(rec, job)
        elif not rec.get("log"):
            rec["log"] = m.run_log_tail(job)[-600:]
    except BaseException as e:
        rec["log"] = (rec.get("log", "") + " " + repr(e)[:400])[-600:]
    m.update_ledger(lambda led: led["runs"].__setitem__(key, rec))
    return key, rec["status"]


def cmd_register():
    led = m.load_ledger()
    srcs = build_all()
    exists = {it.get("name") or it.get("id") for it in m.req("GET", "/api/strategies?limit=500").get("items", [])}
    fails = []
    for name, code in srcs.items():
        if name not in exists:
            r = m.create_strategy(name, code)
            row = r.get("strategy") or {}
            led["strategies"][name] = {"uuid": row.get("id") or row.get("uuid")}
            time.sleep(0.3)
        led["strategies"].setdefault(name, {})
        uuid = led["strategies"][name].get("uuid")
        if not uuid:
            items = m.req("GET", f"/api/strategies?q={urllib.parse.quote(name, safe='')}&limit=5").get("items", [])
            uuid = next((it["id"] for it in items if it.get("name") == name or it.get("ref_id") == name), None)
            led["strategies"][name]["uuid"] = uuid
        c = m.compile_strategy(uuid)
        ok = bool(c.get("ok"))
        led["strategies"][name]["compiled"] = ok
        if not ok:
            fails.append((name, c.get("diagnostics") or c.get("stderr", "")))
        m.save_ledger(led)
    print(f"registered={len(srcs)} compile_fail={len(fails)}")
    for f in fails:
        print("FAIL", f[0], json.dumps(f[1], ensure_ascii=False)[:300])


def cmd_backtest(window_key):
    window = {"in": IN, "oos": OOS}[window_key]
    led = m.load_ledger()
    names = sorted(led["strategies"])
    if window_key == "oos":
        names = led.get("stage", {}).get("in_sample", [])
    todo = [n for n in names if led["runs"].get(f"{n}|{window[0]}", {}).get("status", "").upper()
            not in ("FINISHED", "SUCCESS")]
    print(f"window={window_key} total={len(names)} todo={len(todo)} concurrency=1")
    done = m.run_pool(todo, lambda n: _run_one(n, window), concurrency=1)
    ok = sum(1 for _, st in done if st.upper() in ("FINISHED", "SUCCESS"))
    print(f"{window_key} done={len(done)} ok={ok}")


def _metrics(led, name, window):
    return led["runs"].get(f"{name}|{window[0]}", {})


def cmd_filter_in(top, mdd, min_trades):
    led = m.load_ledger()
    rows = []
    for name in sorted(led["strategies"]):
        rec = _metrics(led, name, IN)
        mt = rec.get("metrics") or {}
        if rec.get("status", "").upper() in ("FINISHED", "SUCCESS") \
           and (mt.get("max_drawdown") or 1) <= mdd and (mt.get("trades_total") or 0) >= min_trades:
            rows.append((mt.get("total_returns") or -9, name, mt))
    rows.sort(reverse=True)
    sel = [n for _, n, _ in rows[:top]]
    led.setdefault("stage", {})["in_sample"] = sel
    m.save_ledger(led)
    print(f"qualified={len(rows)} -> in_sample={len(sel)}")
    for r, n, mt in rows[: max(top, 12)]:
        print(f"{n:24s} ret={mt.get('total_returns'):8.3f} mdd={mt.get('max_drawdown'):6.3f} "
              f"sharpe={mt.get('sharpe') or 0:6.2f} trades={mt.get('trades_total')}")


def cmd_rank(out_csv, mdd, min_trades, per_fam, topn):
    led = m.load_ledger()
    rows = []
    for name in led.get("stage", {}).get("in_sample", []):
        rec = _metrics(led, name, OOS)
        mt = rec.get("metrics") or {}
        if rec.get("status", "").upper() in ("FINISHED", "SUCCESS") \
           and (mt.get("max_drawdown") or 1) <= mdd and (mt.get("trades_total") or 0) >= min_trades:
            inm = (_metrics(led, name, IN).get("metrics")) or {}
            rows.append((mt.get("total_returns") or -9, name, inm, mt))
    rows.sort(reverse=True)
    top, fam_cnt = [], {}
    for r, n, inm, mt in rows:
        fam = n.split("-")[0]
        if fam_cnt.get(fam, 0) >= per_fam:
            continue
        fam_cnt[fam] = fam_cnt.get(fam, 0) + 1
        top.append({"name": n, "family": fam, "in_return": inm.get("total_returns"),
                    "in_mdd": inm.get("max_drawdown"), "oos_return": mt.get("total_returns"),
                    "oos_annual": mt.get("annualized_returns"), "oos_mdd": mt.get("max_drawdown"),
                    "oos_sharpe": mt.get("sharpe"), "oos_win_rate": mt.get("win_rate"),
                    "oos_trades": mt.get("trades_total")})
        if len(top) >= topn:
            break
    led.setdefault("stage", {})["top10"] = [t["name"] for t in top]
    m.save_ledger(led)
    path = os.path.join(HERE, "results.csv")
    import csv as _csv
    with open(path, "w", newline="") as f:
        w = _csv.DictWriter(f, fieldnames=list(top[0].keys()))
        w.writeheader()
        w.writerows(top)
    print(f"ranked={len(top)} -> {path}")
    for t in top:
        print(f"{t['name']:26s} 样本内={t['in_return']} 样本外={t['oos_return']} "
              f"OOS回撤={t['oos_mdd']} sharpe={t['oos_sharpe']}")


def cmd_paper():
    led = m.load_ledger()
    for name in led.get("stage", {}).get("top10", []):
        if name in led["paper"]:
            continue
        r = m.create_paper_account({
            "name": f"纸面-{name}", "strategy_id": name, "initial_capital": 100000,
            "start_date": "2026-12-01", "price_mode": "close",
            "commission_rate": 0.0003, "min_commission": 5, "stamp_tax_rate": 0,
            "slippage_bp": 0, "t_plus_one": True, "lot_size": 100,
            "benchmark": "000300.XSHG", "execution_mode": "daily",
            "auto_run": True, "status": "running"})
        acc = r.get("account") or r
        led["paper"][name] = {"account_id": acc.get("id") or acc.get("account_id")}
        m.save_ledger(led)
        print("paper created", name, led["paper"][name])
        time.sleep(1)


def cmd_update():
    """把本地生成器的最新源码同步到 NAS（重传 code + 重编译），不新建。"""
    led = m.load_ledger()
    fails = []
    for name, code in build_all().items():
        uuid = (led["strategies"].get(name) or {}).get("uuid")
        if not uuid:
            fails.append((name, "no uuid")); continue
        m.req("POST", f"/api/strategies/{uuid}/code", {"code": code})
        c = m.compile_strategy(uuid)
        led["strategies"][name]["compiled"] = bool(c.get("ok"))
        if not c.get("ok"):
            fails.append((name, c.get("diagnostics")))
        m.save_ledger(led)
    print(f"updated={len(build_all())} compile_fail={len(fails)}", fails[:5])


def cmd_recover():
    """从服务端找回本轮已提交但未入台账的回测（success 直接收结果，running 续跟）。"""
    led = m.load_ledger()
    cut = time.time() - 8 * 3600  # 本轮 sweep 从今天午后开始
    adopted = resumed = 0
    for name in sorted(led["strategies"]):
        key = f"{name}|{IN[0]}"
        rec = led["runs"].get(key) or {}
        if rec.get("status", "").upper() in ("FINISHED", "SUCCESS"):
            continue
        rows = m.req("GET", f"/api/runs?strategy_id={urllib.parse.quote(name, safe='')}&limit=10").get("runs", [])
        for row in rows:
            if (row.get("created_at") or 0) < cut:
                continue
            if row.get("status") in ("success", "finished"):
                new = {"job_id": row.get("job_id"), "status": "FINISHED", "log": ""}
                try:
                    _finish(new, row["job_id"])
                except BaseException as e:
                    new["log"] = repr(e)[:200]
                led["runs"][key] = new
                adopted += 1
                break
            if row.get("status") in ("running", "queued") and not rec.get("job_id"):
                led["runs"][key] = {"job_id": row.get("job_id"), "status": row["status"], "log": ""}
                resumed += 1
                break
    m.save_ledger(led)
    print(f"recovered: adopted={adopted} resumed={resumed}")


def cmd_verify():
    led = m.load_ledger()
    for key, rec in led["runs"].items():
        if rec.get("status", "").upper() not in ("FINISHED", "SUCCESS"):
            continue
        res = m.run_result(rec["job_id"])
        nav = (res.get("equity") or {}).get("nav") or []
        tr = (res.get("summary") or {}).get("total_returns")
        if len(nav) >= 2 and tr is not None:
            calc = nav[-1] / nav[0] - 1.0
            print(f"{key}: nav推算={calc:.4f} summary={tr:.4f} 偏差={abs(calc - tr):.4f}")
            return


def cmd_status():
    led = m.load_ledger()
    n = {"注册": len(led["strategies"]),
         "编译OK": sum(1 for v in led["strategies"].values() if v.get("compiled")),
         "主回测完成": sum(1 for k, v in led["runs"].items() if "|2019" in k
                     and v.get("status", "").upper() in ("FINISHED", "SUCCESS")),
         "样本外完成": sum(1 for k, v in led["runs"].items() if "|2025" in k
                     and v.get("status", "").upper() in ("FINISHED", "SUCCESS")),
         "模拟盘": len(led["paper"])}
    print(json.dumps(n, ensure_ascii=False))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("cmd", choices=["register", "main", "filter-in", "oos", "rank",
                                   "paper", "verify", "status", "recover", "update"])
    a = p.parse_args()
    {"register": cmd_register, "recover": cmd_recover, "update": cmd_update,
     "main": lambda: cmd_backtest("in"),
     "filter-in": lambda: cmd_filter_in(top=24, mdd=0.35, min_trades=10),
     "oos": lambda: cmd_backtest("oos"),
     "rank": lambda: cmd_rank(out_csv=None, mdd=0.35, min_trades=5, per_fam=3, topn=10),
     "paper": cmd_paper, "verify": cmd_verify, "status": cmd_status}[a.cmd]()
