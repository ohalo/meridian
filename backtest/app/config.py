#coding: utf8

import fcntl
import os
import secrets
from pathlib import Path

basedir = os.path.abspath(os.path.dirname(__file__))
project_root = Path(basedir).parent


def _abs_path_from_env(env_name: str, default: str) -> str:
    raw = os.environ.get(env_name, default)
    path = Path(raw).expanduser()
    if path.is_absolute():
        return str(path)
    return str((project_root / path).resolve())


def _int_from_env(env_name: str, default: int) -> int:
    raw = os.environ.get(env_name)
    if raw is None:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _list_from_env(env_name: str, default: tuple[str, ...]) -> tuple[str, ...]:
    raw = os.environ.get(env_name)
    if raw is None:
        return default
    values = tuple(item.strip() for item in raw.split(",") if item.strip())
    return values or default


def _bool_from_env(env_name: str, default: bool) -> bool:
    raw = os.environ.get(env_name)
    if raw is None:
        return default
    normalized = raw.strip().lower()
    if normalized in {"1", "true", "yes", "y", "on"}:
        return True
    if normalized in {"0", "false", "no", "n", "off"}:
        return False
    return default


def _str_from_env(env_name: str, default: str) -> str:
    raw = os.environ.get(env_name)
    if raw is None:
        return default
    return raw.strip()


def _secret_key_default_path() -> Path:
    """SECRET_KEY 持久化默认路径：~/.meridian/secret_key（SECRET_KEY_FILE 可覆盖）。"""
    override = os.environ.get("SECRET_KEY_FILE", "").strip()
    if override:
        return Path(override).expanduser()
    return Path.home() / ".meridian" / "secret_key"


def resolve_secret_key(*, secret_key_file: str = "", warn=None) -> str:
    """读取/生成 SECRET_KEY 并持久化，保证跨进程、跨 gunicorn worker 复用同一密钥。

    - 文件已存在 → 直接读用；
    - 不存在 → 生成随机密钥 → 临时文件 + os.replace 原子落盘（0600），
      写后**重读文件内容为准**；
    - 并发首建用 .lock 文件锁串行化整个"检查→生成→落盘→重读"序列——
      无锁时两个 worker 各自生成不同密钥先后 replace，重读仍可能各拿
      一个值而分叉（A 签发的 JWT 在 B 上验签失败）；
    - 写失败（HOME 不可写等）或文件内容损坏（非 UTF-8 字节 →
      UnicodeDecodeError，ValueError 子类）→ 回退进程内随机密钥，由调用方
      warning（重启/跨 worker 后 token 会失效）。
    """
    path = Path(secret_key_file) if secret_key_file else _secret_key_default_path()
    tmp_path = None
    lock_handle = None
    try:
        parent = path.parent
        if not parent.is_dir():
            parent.mkdir(parents=True, exist_ok=True)
            os.chmod(parent, 0o700)
        lock_handle = open(path.with_name(f".{path.name}.lock"), "a+")
        fcntl.flock(lock_handle, fcntl.LOCK_EX)
        if path.is_file():
            existing = path.read_text(encoding="utf-8").strip()
            if existing:
                return existing
        generated = secrets.token_urlsafe(48)
        tmp_path = path.with_name(f".{path.name}.tmp.{os.getpid()}")
        fd = os.open(tmp_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(generated)
        os.chmod(tmp_path, 0o600)
        os.replace(tmp_path, path)
        tmp_path = None
        # 以最终落盘内容为准（持锁期间不会被其他进程覆盖）
        return path.read_text(encoding="utf-8").strip()
    except (OSError, ValueError) as exc:
        # ValueError：read_text 撞非 UTF-8 字节时抛 UnicodeDecodeError——
        # 不让损坏的密钥文件把 create_app 启动打崩，同走回退
        if warn is not None:
            warn(
                "SECRET_KEY 持久化失败（%s）：回退进程内随机密钥；"
                "重启或跨 gunicorn worker 后已签发的 token/会话将失效" % exc)
        return secrets.token_urlsafe(48)
    finally:
        if lock_handle is not None:
            lock_handle.close()
        if tmp_path is not None:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass


def ensure_app_secret_key(app) -> None:
    """create_app 早期接线：SECRET_KEY 为空时读取/生成并写回 app.config。

    AUTH_ENABLED 与否都要执行——会话/JWT 全链路都需要密钥。
    """
    if str(app.config.get("SECRET_KEY") or "").strip():
        return
    app.config["SECRET_KEY"] = resolve_secret_key(
        secret_key_file=str(app.config.get("SECRET_KEY_FILE", "") or ""),
        warn=app.logger.warning,
    )


class Config:
    FLASKY_POSTS_PER_PAGE = 20
    # 登录鉴权总开关。默认关 = 单人本地系统免登录（auth_required 自动以
    # 本地管理员身份放行），安全边界 = 后端仅绑定 127.0.0.1；
    # AUTH_ENABLED=true 恢复 JWT 登录鉴权（需配强 SECRET_KEY）。
    AUTH_ENABLED = _bool_from_env("AUTH_ENABLED", False)
    # JWT 签名密钥。留空 = create_app 时自动生成并持久化到
    # ~/.meridian/secret_key（SECRET_KEY_FILE 可覆盖路径），
    # gunicorn 多 worker 复用同一密钥。
    SECRET_KEY = _str_from_env("SECRET_KEY", "")
    SECRET_KEY_FILE = _str_from_env("SECRET_KEY_FILE", "")
    JWT_EXPIRES_HOURS = _int_from_env("JWT_EXPIRES_HOURS", 24)
    LOCAL_AUTH_MOBILE = _str_from_env("LOCAL_AUTH_MOBILE", "admin")
    LOCAL_AUTH_PASSWORD = os.environ.get("LOCAL_AUTH_PASSWORD", "")
    LOCAL_AUTH_PASSWORD_HASH = os.environ.get("LOCAL_AUTH_PASSWORD_HASH", "")
    LOCAL_AUTH_USER_ID = _int_from_env("LOCAL_AUTH_USER_ID", 1)
    LOCAL_AUTH_IS_ADMIN = _bool_from_env("LOCAL_AUTH_IS_ADMIN", True)
    AUTH_DB_PATH = _str_from_env("AUTH_DB_PATH", "")
    RQALPHA_BUNDLE_PATH = _abs_path_from_env(
        "RQALPHA_BUNDLE_PATH",
        "/home/app/.rqalpha/bundle",
    )
    # Optional explicit command used to launch rqalpha, for example:
    # "/opt/meridian/backtest/.venv/bin/rqalpha" or "python -m rqalpha".
    RQALPHA_COMMAND = _str_from_env("RQALPHA_COMMAND", "")
    BACKTEST_BASE_DIR = _abs_path_from_env(
        "BACKTEST_BASE_DIR",
        "/home/app/rqalpha_platform_storage",
    )
    # Optional path to strategy rename metadata DB (default: <BACKTEST_BASE_DIR>/backtest_meta.sqlite3).
    BACKTEST_RENAME_DB_PATH = _str_from_env("BACKTEST_RENAME_DB_PATH", "")
    BACKTEST_TIMEOUT = _int_from_env("BACKTEST_TIMEOUT", 900)
    BACKTEST_COMPILE_TIMEOUT = _int_from_env("BACKTEST_COMPILE_TIMEOUT", 10)
    BACKTEST_KEEP_DAYS = _int_from_env("BACKTEST_KEEP_DAYS", 30)
    # ---- 模拟实盘（Paper Trading）----
    # 每日模拟任务 cron（默认工作日 15:30，A 股 15:00 收盘后行情已更新）
    PAPER_TRADE_CRON = _str_from_env("PAPER_TRADE_CRON", "30 15 * * 1-5")
    # 应用启动时是否为运行中的账户自动补跑错过的交易日
    PAPER_CATCHUP_ON_STARTUP = _bool_from_env("PAPER_CATCHUP_ON_STARTUP", True)
    # ---- 盘中 runner（计划 B：minute/tick 执行模式）----
    # 盘中引擎总开关（supervisor 消费；False 时不拉起任何 runner）。
    # 默认关（安全红线：常驻 gunicorn 开发机不得自动拉起盘中 runner——
    # 需要时显式 env PAPER_INTRADAY_ENABLED=true 开启）
    PAPER_INTRADAY_ENABLED = _bool_from_env("PAPER_INTRADAY_ENABLED", False)
    # supervisor 轮询间隔（秒）
    PAPER_INTRADAY_SUPERVISOR_INTERVAL = _int_from_env(
        "PAPER_INTRADAY_SUPERVISOR_INTERVAL", 60)
    # 分笔模式快照轮询间隔默认值（账户级 snapshot_interval_sec 的缺省来源）
    PAPER_SNAPSHOT_INTERVAL_SEC = _int_from_env("PAPER_SNAPSHOT_INTERVAL_SEC", 5)
    # runner 心跳超时（秒）；超过 → supervisor kill + respawn
    PAPER_RUNNER_HEARTBEAT_TIMEOUT = _int_from_env(
        "PAPER_RUNNER_HEARTBEAT_TIMEOUT", 90)
    # 策略连续错误 N 次 → 自动暂停账户（spec §6.5）
    PAPER_CONSECUTIVE_ERROR_LIMIT = _int_from_env(
        "PAPER_CONSECUTIVE_ERROR_LIMIT", 20)
    # paper_minute_cache / paper_intraday_equity 保留天数
    PAPER_MINUTE_RETENTION_DAYS = _int_from_env("PAPER_MINUTE_RETENTION_DAYS", 5)
    # tick 模式 rqalpha 风格 handle_bar 节流间隔（秒；jq 调度派发不受此限）
    PAPER_TICK_HANDLE_BAR_INTERVAL_SEC = _int_from_env(
        "PAPER_TICK_HANDLE_BAR_INTERVAL_SEC", 60)
    # ---- 批量回测（聚宽策略语料库 → rqalpha）----
    BATCH_START_DATE = _str_from_env("BATCH_START_DATE", "2026-01-01")
    BATCH_END_DATE = _str_from_env("BATCH_END_DATE", "2026-12-11")
    BATCH_CASH = _int_from_env("BATCH_CASH", 1000000)
    BATCH_RUN_TIMEOUT = _int_from_env("BATCH_RUN_TIMEOUT", 900)
    # 策略语料库默认目录（前端扫描/启动批量时可覆盖）
    BATCH_SOURCE_DIR = _str_from_env("BATCH_SOURCE_DIR", "E:/BaiduNetdiskDownload")
    BACKTEST_IDEMPOTENCY_WINDOW_SECONDS = _int_from_env("BACKTEST_IDEMPOTENCY_WINDOW_SECONDS", 30)
    BACKTEST_ALLOWED_FREQUENCIES = _list_from_env("BACKTEST_ALLOWED_FREQUENCIES", ("1d",))
    # ---- vibe-trading 集成（LLM 研究智能体；通道设计见 docs/vibe-trading-integration.md）----
    VIBE_API_BASE = _str_from_env("VIBE_API_BASE", "http://127.0.0.1:8899")
    VIBE_API_KEY = _str_from_env("VIBE_API_KEY", "")
    # vibe agent → meridian 内部服务 token（C1 通道；空 = 内部写端点不开放）
    VIBE_SERVICE_TOKEN = _str_from_env("VIBE_SERVICE_TOKEN", "")
    # Market data database path (default: <BACKTEST_BASE_DIR>/market_data.sqlite3).
    MARKET_DATA_DB_PATH = _str_from_env("MARKET_DATA_DB_PATH", "")
    # Database configuration (SQLite or MariaDB)
    DB_TYPE = _str_from_env("DB_TYPE", "sqlite")
    DB_HOST = _str_from_env("DB_HOST", "localhost")
    DB_PORT = _int_from_env("DB_PORT", 3306)
    DB_NAME = _str_from_env("DB_NAME", "meridian")
    DB_USER = _str_from_env("DB_USER", "root")
    DB_PASSWORD = _str_from_env("DB_PASSWORD", "")
    # VnPy futures bar data table
    DB_TABLE = _str_from_env("DB_TABLE", "dbbardata")
    # Research workbench storage and notebook session settings.
    # RESEARCH_PUBLIC_BASE_URL is optional; when empty, request.host_url is used.
    RESEARCH_PUBLIC_BASE_URL = _str_from_env("RESEARCH_PUBLIC_BASE_URL", "")
    RESEARCH_NOTEBOOK_PROXY_BASE = _str_from_env("RESEARCH_NOTEBOOK_PROXY_BASE", "/jupyter")
    # Optional base URL for the Jupyter server API (defaults to <public_base_url><proxy_base>).
    RESEARCH_NOTEBOOK_API_BASE = _str_from_env("RESEARCH_NOTEBOOK_API_BASE", "")
    # Optional Jupyter API token (if Jupyter auth is enabled).
    RESEARCH_NOTEBOOK_API_TOKEN = _str_from_env("RESEARCH_NOTEBOOK_API_TOKEN", "")
    RESEARCH_NOTEBOOK_API_TIMEOUT_SECONDS = _int_from_env("RESEARCH_NOTEBOOK_API_TIMEOUT_SECONDS", 3)
    # Optional notebook filesystem root (default: project root).
    RESEARCH_NOTEBOOK_ROOT_DIR = _str_from_env("RESEARCH_NOTEBOOK_ROOT_DIR", "")
    # Optional default notebook dir (relative). Empty = research_api fallback:
    # RESEARCH_NOTEBOOK_ROOT_DIR set → root, else "research/notebooks".
    # （必须在此声明键：research_api 走 config.get，类上缺键会让 env 配置永远失效）
    RESEARCH_NOTEBOOK_DEFAULT_DIR = _str_from_env("RESEARCH_NOTEBOOK_DEFAULT_DIR", "")
    RESEARCH_SESSION_TTL_SECONDS = _int_from_env("RESEARCH_SESSION_TTL_SECONDS", 2 * 60 * 60)

    @staticmethod
    def init_app(app):
        pass


class ProductionConfig(Config):
    DEBUG = False


class DevelopmentConfig(Config):
    DEBUG = True


CONFIG = {
    "product": ProductionConfig,
    "production": ProductionConfig,
    "development": DevelopmentConfig,
    "default": DevelopmentConfig,
}

CONFIG_ENV = os.environ.get("CONFIG_ENV", "development")
