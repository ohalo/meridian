"""Meridian REST 客户端（stdlib only）+ JSON 台账。"""
import json, os, time, urllib.request, urllib.error

BASE = os.environ.get("MERIDIAN_BASE", "http://192.168.3.167:8088")
LEDGER = os.path.join(os.path.dirname(__file__), "ledger.json")
MAX_UNREACHABLE = 3  # 连续不可达次数上限，超过即中止（spec：错误处理）


def req(method, path, body=None, timeout=60, _tries=0):
    data = json.dumps(body).encode() if body is not None else None
    r = urllib.request.Request(
        BASE + path, data=data, method=method,
        headers={"Content-Type": "application/json"} if data else {})
    try:
        with urllib.request.urlopen(r, timeout=timeout) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        # 协议层错误（4xx/5xx）不重试：读 body 直接抛出，避免把 404 当网络故障
        raise RuntimeError(f"HTTP {e.code} {method} {path}: {e.read().decode()[:300]}")
    except (urllib.error.URLError, TimeoutError) as e:
        if _tries >= MAX_UNREACHABLE:
            raise SystemExit(f"API 连续 {MAX_UNREACHABLE} 次不可达，中止: {e}")
        time.sleep(5 * (_tries + 1))
        return req(method, path, body, timeout, _tries + 1)


def load_ledger():
    if os.path.exists(LEDGER):
        return json.load(open(LEDGER))
    return {"strategies": {}, "runs": {}, "paper": {}}


def save_ledger(d):
    tmp = LEDGER + ".tmp"
    json.dump(d, open(tmp, "w"), ensure_ascii=False, indent=1)
    os.replace(tmp, LEDGER)


def create_strategy(name, code):
    return req("POST", "/api/strategies", {"name": name, "code": code})


def compile_strategy(uuid):
    return req("POST", f"/api/strategies/{uuid}/compile", {}, timeout=45)


def submit_run(strategy_id, start, end, cash=100000):
    return req("POST", "/api/runs", {
        "strategy_id": strategy_id, "start_date": start, "end_date": end,
        "cash": cash, "benchmark": "000300.XSHG", "frequency": "1d"})


def run_status(job_id):
    return req("GET", f"/api/runs/{job_id}", timeout=30)


def run_result(job_id):
    return req("GET", f"/api/runs/{job_id}/result", timeout=60)


def run_log_tail(job_id, tail=3000):
    r = urllib.request.Request(f"{BASE}/api/runs/{job_id}/log?tail={tail}")
    try:
        with urllib.request.urlopen(r, timeout=30) as resp:
            return resp.read().decode()[-4000:]
    except Exception as e:
        return f"<log error: {e}>"


def create_paper_account(payload):
    return req("POST", "/api/paper/accounts", payload, timeout=90)


def run_pool(items, worker, concurrency=2):
    """简易并发池：worker(item) 为同步长任务，同时最多 concurrency 个。"""
    import threading
    results, lock = [], threading.Lock()

    def wrap(it):
        out = worker(it)
        with lock:
            results.append(out)

    threads = []
    queue = list(items)
    while queue or threads:
        threads = [t for t in threads if t.is_alive()]
        while queue and len(threads) < concurrency:
            t = threading.Thread(target=wrap, args=(queue.pop(0),))
            t.start()
            threads.append(t)
        time.sleep(2)
    return results
