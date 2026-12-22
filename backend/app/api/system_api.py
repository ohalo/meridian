from __future__ import annotations

import json
import os
import time
import urllib.request
import threading
from datetime import datetime
from pathlib import Path

from flask import Blueprint, current_app, jsonify
from app.auth import auth_required
from app.market_data.analyzer import ensure_bundle_analysis_task
from app.market_data import bundle_sync

bp_system = Blueprint("bp_system", __name__, url_prefix="/api/system")


_BUNDLE_REQUIRED_FILES = ("future_info.json", "instruments.pk", "trading_dates.npy")
_BUNDLE_META_CACHE: dict[str, float | int | str | None] = {"total_bytes": None, "url": None, "expires_at": 0.0}
_BUNDLE_META_TTL_SECONDS = 10 * 60
# 探测失败后的重试间隔：成功缓存可以很久（同一 bundle 总量不变），失败缓存必须短
# ——下载期前端每 1s 轮询，把失败钉 10 分钟等于整段下载都看不到总进度
_BUNDLE_META_FAIL_TTL_SECONDS = 60
_BUNDLE_HEAD_TIMEOUT_SECONDS = 5
_BUNDLE_META_LOCK = threading.Lock()
_BUNDLE_PROBE: dict[str, bool] = {"running": False}


def reset_bundle_meta_cache_for_test() -> None:
    """测试专用：清缓存与在飞标志，避免用例间互相污染。"""
    with _BUNDLE_META_LOCK:
        _BUNDLE_META_CACHE["total_bytes"] = None
        _BUNDLE_META_CACHE["url"] = None
        _BUNDLE_META_CACHE["expires_at"] = 0.0
        _BUNDLE_PROBE["running"] = False


def _bundle_is_ready(bundle_path: Path) -> bool:
    if not bundle_path.exists() or not bundle_path.is_dir():
        return False
    try:
        if not any(bundle_path.iterdir()):
            return False
    except OSError:
        return False
    for filename in _BUNDLE_REQUIRED_FILES:
        candidate = bundle_path / filename
        try:
            if not candidate.is_file() or candidate.stat().st_size <= 0:
                return False
        except OSError:
            return False
    return True


def _dir_size_bytes(path: Path) -> int:
    if not path.exists():
        return 0
    if path.is_file():
        try:
            return path.stat().st_size
        except OSError:
            return 0
    total = 0
    for root, _dirs, files in os.walk(path):
        for name in files:
            try:
                total += (Path(root) / name).stat().st_size
            except OSError:
                continue
    return total


def _bundle_status_file() -> Path:
    raw = os.environ.get("RQALPHA_BUNDLE_STATUS_FILE", "").strip()
    if raw:
        return Path(raw).expanduser()
    return Path("/data/rqalpha/bundle_status.json")


def _write_bundle_status(*, status: str, work_dir: str, message: str) -> None:
    path = _bundle_status_file()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "status": status,
            "work_dir": work_dir,
            "bundle_path": str(Path(os.environ.get("RQALPHA_BUNDLE_PATH", "") or "").expanduser() or ""),
            "message": message,
            "updated_at": datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    except OSError:
        return


def _read_bundle_status() -> dict | None:
    path = _bundle_status_file()
    if not path.exists():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict):
        return None
    return payload


def _bundle_total_bytes(status_payload: dict | None) -> int | None:
    raw = os.environ.get("RQALPHA_BUNDLE_TOTAL_BYTES", "").strip()
    if raw:
        try:
            value = int(raw)
        except ValueError:
            value = None
        if value and value > 0:
            return value

    if isinstance(status_payload, dict):
        raw_status = status_payload.get("total_bytes")
        try:
            value = int(raw_status)
        except (TypeError, ValueError):
            value = None
        if value and value > 0:
            return value

    return _bundle_total_bytes_from_head(status_payload)


def _bundle_url_candidates(status_payload: dict | None) -> list[str]:
    explicit = os.environ.get("RQALPHA_BUNDLE_URL", "").strip()
    if explicit:
        return [explicit]
    if isinstance(status_payload, dict):
        url = str(status_payload.get("url") or "").strip()
        if url:
            return [url]

    base = os.environ.get(
        "RQALPHA_BUNDLE_URL_BASE",
        "http://bundle.assets.ricequant.com/bundles_v4",
    ).strip()
    if not base:
        return []

    candidates: list[str] = []
    # Use Beijing time (UTC+8) to determine the correct bundle month
    from datetime import timezone, timedelta
    beijing_tz = timezone(timedelta(hours=8))
    now = datetime.now(beijing_tz)
    year = now.year
    month = now.month
    for _ in range(0, 12):
        candidates.append(f"{base}/rqbundle_{year}{month:02d}.tar.bz2")
        month -= 1
        if month <= 0:
            month = 12
            year -= 1
    return candidates


def _bundle_total_bytes_from_head(status_payload: dict | None) -> int | None:
    """远程 HEAD 探得的 bundle 总量——只读缓存，绝不在请求线程里等网络。

    `urlopen(timeout=5)` 只约束 socket，不约束 DNS：离线/NAS 部署实测单次探测
    可挂 2 分钟以上，而本端点在下载期被前端 1s 轮询——在请求线程里等它等于把
    gunicorn worker 成批占死（整站不可用），且首航守卫会被同一挂起拖住 5s
    （axios 超时），期间用户导航全部丢失。故探测下沉到守护线程，本轮取不到
    就返回 None（前端"总量未知"形态本就有降级分支），下一轮轮询自然读到缓存。
    """
    if _bundle_meta_cache_is_fresh():
        cached = _BUNDLE_META_CACHE.get("total_bytes")
        return int(cached) if isinstance(cached, (int, float)) and cached > 0 else None

    _start_bundle_total_bytes_probe(_bundle_url_candidates(status_payload))
    return None


def _bundle_meta_cache_is_fresh() -> bool:
    expires_at = _BUNDLE_META_CACHE.get("expires_at")
    try:
        return bool(expires_at) and time.time() < float(expires_at)
    except (TypeError, ValueError):
        return False


def _start_bundle_total_bytes_probe(candidates: list[str]) -> None:
    """同一进程内只允许一个探测在飞（下载期 1s 一次轮询，否则会堆出几十个线程）。"""
    if not candidates:
        return
    with _BUNDLE_META_LOCK:
        if _BUNDLE_PROBE["running"]:
            return
        _BUNDLE_PROBE["running"] = True
    threading.Thread(
        target=_probe_bundle_total_bytes,
        args=(list(candidates),),
        daemon=True,
    ).start()


def _probe_bundle_total_bytes(candidates: list[str]) -> None:
    """逐个候选 URL 探 Content-Length，结果（含"探不到"）写回缓存。"""
    total = None
    resolved_url = None
    try:
        for url in candidates:
            try:
                request = urllib.request.Request(url, method="HEAD")
                with urllib.request.urlopen(request, timeout=_BUNDLE_HEAD_TIMEOUT_SECONDS) as response:
                    length = response.headers.get("Content-Length")
                if length:
                    total = int(length)
                    resolved_url = url
                    break
            except Exception:
                continue
    finally:
        ttl = _BUNDLE_META_TTL_SECONDS if total else _BUNDLE_META_FAIL_TTL_SECONDS
        with _BUNDLE_META_LOCK:
            _BUNDLE_META_CACHE["total_bytes"] = total
            _BUNDLE_META_CACHE["url"] = resolved_url
            _BUNDLE_META_CACHE["expires_at"] = time.time() + ttl
            _BUNDLE_PROBE["running"] = False


@bp_system.get("/healthz")
def healthz():
    """容器 healthcheck 专用探针（compose backend healthcheck 指向此端点）。

    零依赖：无鉴权、无 DB/网络/文件 IO——bundle-status 在 ready 态会周期性
    发远程 HEAD（缓存 TTL 过期后），不适合作健康探针（NAS/离线部署会
    周期性超时误判 unhealthy）。
    """
    return jsonify({"status": "ok"})


@bp_system.get("/bundle-status")
@auth_required
def bundle_status():
    """bundle 下载/解压进度。

    设计口径：与其余业务端点一致挂 @auth_required——AUTH_ENABLED=false
    （默认）时自动以本地管理员放行，前端初始化引导轮询不受影响；
    =true 时收口为需 token。healthz 是唯一例外（容器 healthcheck 探针，
    必须零依赖免鉴权）。
    """
    raw_bundle_path = str(current_app.config.get("RQALPHA_BUNDLE_PATH") or "").strip()
    if not raw_bundle_path:
        # 未配置 bundle 路径（如裸测试 app）：优雅降级为"未配置"状态，不抛 500
        return jsonify({
            "status": "not_configured",
            "message": "bundle path not configured",
            "progress": {
                "downloaded_bytes": 0,
                "extracted_bytes": 0,
            },
        })
    bundle_path = Path(raw_bundle_path).expanduser()
    ready = _bundle_is_ready(bundle_path)
    status_payload = _read_bundle_status()
    status = None
    message = None
    work_dir = None
    if isinstance(status_payload, dict):
        status = str(status_payload.get("status") or "").strip() or None
        message = str(status_payload.get("message") or "").strip() or None
        work_dir = str(status_payload.get("work_dir") or "").strip() or None

    if ready:
        status = "ready"
        message = "bundle ready"
        size_path = bundle_path
        if status_payload is None or str(status_payload.get("status") or "").strip().lower() != "ready":
            _write_bundle_status(status="ready", work_dir="", message="bundle ready")
        try:
            ensure_bundle_analysis_task(bundle_path)
        except Exception:
            current_app.logger.exception("failed to auto-trigger bundle analysis")
    else:
        size_path = Path(work_dir) if work_dir else bundle_path
        if not size_path.exists():
            size_path = bundle_path

    temp_bundle = Path("/tmp/rq.bundle")
    downloaded_bytes = _dir_size_bytes(temp_bundle) if temp_bundle.exists() else 0
    extracted_bytes = _dir_size_bytes(size_path)
    # 就绪态 percent 恒 100，total_bytes 只服务于下载进度——就绪后不再为它走任何
    # 总量解析路径（含环境变量/状态文件声明：对响应已无可观察影响，却把本端点
    # 挂在探测链路上）
    total_bytes = None if ready else _bundle_total_bytes(status_payload)

    progress: dict[str, float | int] = {
        "downloaded_bytes": downloaded_bytes,
        "extracted_bytes": extracted_bytes,
    }
    if total_bytes:
        progress["total_bytes"] = total_bytes
        if downloaded_bytes > 0:
            percent = min(downloaded_bytes / total_bytes * 100.0, 100.0)
            if not ready and percent >= 100.0:
                percent = 99.9
            progress["percent"] = round(percent, 2)
    if ready:
        progress["percent"] = 100.0

    resolved_status = status or ("ready" if ready else "downloading")
    resolved_message = message or ("bundle ready" if ready else "bundle downloading")
    if not ready:
        total = progress.get("total_bytes")
        downloaded = progress.get("downloaded_bytes")
        try:
            total_value = int(total) if total is not None else 0
            downloaded_value = int(downloaded) if downloaded is not None else 0
        except (TypeError, ValueError):
            total_value = 0
            downloaded_value = 0
        if total_value > 0 and downloaded_value >= total_value:
            resolved_message = "bundle extracting"

    payload = {
        "status": resolved_status,
        "message": resolved_message,
        "progress": progress,
    }
    return jsonify(payload)


@bp_system.route('/bundle-cutoff', methods=['GET'])
@auth_required
def bundle_cutoff():
    """免费 bundle 数据截止日（每月 1 号发布、覆盖到上月末）。

    供回测弹窗等前端提示「选超过截止日的区间会失败」；无版本标记返回
    cutoff=null（优雅降级，不臆测）。
    """
    try:
        cutoff = bundle_sync.get_local_coverage_end()
    except Exception:
        current_app.logger.exception('bundle cutoff 计算失败')
        cutoff = None
    return jsonify({'ok': True, 'cutoff': cutoff}), 200
