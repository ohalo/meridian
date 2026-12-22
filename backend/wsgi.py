#!/opt/anaconda3/bin/python3
#coding: utf8

import os
from pathlib import Path


def _load_env_file() -> None:
    env_path = os.environ.get("WSGI_ENV_FILE")
    if env_path:
        target = Path(env_path).expanduser()
    else:
        target = Path(__file__).resolve().parent / ".env.wsgi"

    if not target.exists():
        return

    for line in target.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        key = key.strip()
        value = value.strip()
        if not key:
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        os.environ.setdefault(key, value)


# Ensure app config can read env vars before importing app modules.
_load_env_file()

from app import create_app
from app.config import CONFIG_ENV

app = create_app(CONFIG_ENV)

if __name__ == '__main__':
    # 本地开发入口：只绑定回环——平台默认无登录鉴权，端口绑定即安全边界。
    # 局域网开放需显式改 0.0.0.0：本网段任意设备全权操作（无鉴权），勿轻易打开。
    # debug=True 保留：仅本机可达，werkzeug debugger 随之不可远程触达。
    app.run(host='127.0.0.1', debug=True, port=54321)
