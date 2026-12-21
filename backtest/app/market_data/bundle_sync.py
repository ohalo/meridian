"""RQAlpha bundle version check and automatic sync.

The RQAlpha monthly bundle is published on the 1st of each month at
http://bundle.assets.ricequant.com/bundles_v4/rqbundle_YYYYMM.tar.bz2
(data covers up to the end of the previous month). This module:

- tracks the local bundle version in a marker file
  (``<bundle_path>/.rqalpha_bundle_version``, content ``YYYYMM``);
- probes the newest bundle available on the CDN (HEAD requests);
- submits the existing ``do_full_download`` task when the remote version is
  newer than the local one.

Used by:
- backend startup (background thread, see ``app/__init__.py``);
- the monthly APScheduler cron (``market_data_cron_config``, task_type=full)
  which updates unconditionally on schedule.

Note: ``rqalpha update-bundle`` requires the paid rqdatac service, so all
automatic updates go through the free monthly ``download-bundle`` path.
"""
from __future__ import annotations

import logging
import os
import sys
import time
import calendar
import urllib.request
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Optional, Tuple

logger = logging.getLogger(__name__)

_BEIJING_TZ = timezone(timedelta(hours=8))
_MARKER_NAME = '.rqalpha_bundle_version'


def get_bundle_path() -> Path:
    return Path(
        os.environ.get('RQALPHA_BUNDLE_PATH', '/data/rqalpha/bundle')
    ).expanduser()


def get_local_coverage_end() -> Optional[str]:
    """免费 bundle 的数据截止日：每月 1 号发布、覆盖到上个月末 → 返回 YYYY-MM-DD。

    无版本标记（bundle 手工放置等）返回 None——调用方（回测弹窗提示等）
    须按「未知」优雅降级，不得臆测。
    """
    ver = get_local_bundle_version()
    if not ver:
        return None
    year, month = int(ver[:4]), int(ver[4:])
    if month == 1:
        year, month = year - 1, 12
    else:
        month -= 1
    return "%04d-%02d-%02d" % (year, month, calendar.monthrange(year, month)[1])


def get_local_bundle_version() -> Optional[str]:
    """Read the local bundle version marker (YYYYMM), or None if unknown."""
    marker = get_bundle_path() / _MARKER_NAME
    try:
        if marker.is_file():
            value = marker.read_text(encoding='utf-8').strip()
            if len(value) == 6 and value.isdigit():
                return value
    except OSError:
        pass
    return None


def get_latest_remote_version(timeout: float = 5.0) -> Optional[Tuple[str, str, int]]:
    """Probe the CDN for the newest available bundle.

    Returns (version_YYYYMM, url, total_bytes) or None when unreachable.
    Mirrors the docker-entrypoint logic: try the current Beijing-time month
    first, then walk backwards up to 12 months.
    """
    base = os.environ.get(
        'RQALPHA_BUNDLE_URL_BASE',
        'http://bundle.assets.ricequant.com/bundles_v4',
    ).strip()
    if not base:
        return None

    now = datetime.now(_BEIJING_TZ)
    year, month = now.year, now.month
    for _ in range(12):
        url = f'{base}/rqbundle_{year}{month:02d}.tar.bz2'
        try:
            request = urllib.request.Request(url, method='HEAD')
            with urllib.request.urlopen(request, timeout=timeout) as response:
                length = response.headers.get('Content-Length')
            if length and int(length) > 0:
                return f'{year}{month:02d}', url, int(length)
        except Exception:
            continue
        month -= 1
        if month <= 0:
            month = 12
            year -= 1
    return None


def check_and_sync(source: str = 'startup') -> dict:
    """Compare local vs remote bundle version; submit an update when newer.

    ``source`` is recorded on the task ('startup' / 'cron' / 'manual').
    Returns an info dict describing the outcome (for logging/debugging).
    """
    from app.market_data.task_manager import get_task_manager
    from app.market_data.tasks import do_full_download

    local = get_local_bundle_version()
    remote = get_latest_remote_version()
    info = {'local': local, 'remote': remote[0] if remote else None, 'action': 'none'}

    if remote is None:
        info['action'] = 'remote-unavailable'
        return info

    if local is None:
        # Bundle present but version unknown (e.g. manually placed): do not
        # auto-overwrite; the user can trigger an update from the UI.
        info['action'] = 'unknown-local-version'
        return info

    if remote[0] > local:  # YYYYMM strings compare lexicographically
        tm = get_task_manager()
        try:
            task_id = tm.submit_task('full', do_full_download, source=source)
            info['action'] = 'update-submitted'
            info['task_id'] = task_id
        except RuntimeError as exc:
            info['action'] = 'update-skipped'
            info['reason'] = str(exc)
    return info


def startup_bundle_check(delay_seconds: int = 10) -> None:
    """Run :func:`check_and_sync` after a delay; intended for a daemon thread.

    Never raises: failures are logged/printed only. The result is also written
    to stderr because the app's INFO-level logger records may have no handler
    configured (they would otherwise be silently dropped).
    """
    time.sleep(delay_seconds)
    try:
        info = check_and_sync(source='startup')
        logger.info('bundle startup check: %s', info)
        print(f'[bundle-sync] startup check: {info}', file=sys.stderr, flush=True)
    except Exception:
        logger.exception('bundle startup check failed')
        print(f'[bundle-sync] startup check failed', file=sys.stderr, flush=True)