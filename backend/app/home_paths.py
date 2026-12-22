"""agent home 路径助手：解析并校验 ``~/.meridian`` 落点。

后端启动调用 ensure_agent_home()：目录在就返回它，不在就返回 None（目录由消费方
按需自建，如 ensure_app_secret_key 落 secret_key）；任何异常吞掉返回 None——
家目录问题绝不阻断启动，由调用方按需 warning。
"""
from pathlib import Path
from typing import Optional


def ensure_agent_home(home_root: Optional[Path] = None) -> Optional[Path]:
    root = home_root or Path.home()
    home = root / ".meridian"
    try:
        return home if home.is_dir() else None
    except OSError:
        return None
