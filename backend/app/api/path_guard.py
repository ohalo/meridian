# -*- coding: utf-8 -*-
"""用户可控路径 → 允许根子树收敛校验（strategies_api / batch_api 共用）。

import 的 path、scan/start 的 source_dir 都是请求输入，可被用来读取/枚举
服务器任意路径（如 import ~/.meridian/agent.env 再读详情外泄明文密钥，
scan 枚举任意目录）。用户输入 realpath 后必须落在允许根子树内，越界一律
400 通用消息（不回显解析路径，防探测）。

允许根（均 realpath 归一）：
- 项目根（app.config.project_root）
- BATCH_SOURCE_DIR（服务端配置的语料目录；配置本身非请求输入，属可信）

BACKTEST_BASE_DIR 刻意不在允许根内——该目录含 vibe_service_token 等敏感
配置，纳入会重新打开密钥外泄链。

两边都 realpath：macOS /tmp → /private/tmp 等符号链接差异归一后再比较
（commonpath == root 即子树内，含根目录本身）。

调用面依赖 Flask 应用上下文（current_app）：BATCH_SOURCE_DIR 读自
app.config（app 工厂/wsgi 从环境变量载入，非请求输入）；项目根则是
app.config 模块级常量（由包位置推得）。脱离应用上下文调用会
RuntimeError——两个 API 端点都在请求上下文内使用，无此顾虑。
"""
from __future__ import annotations

import os

from flask import current_app

# 越界统一消息：不回显解析后路径（防探测）
OUTSIDE_ROOT_MESSAGE = "路径超出允许目录"


def allowed_path_roots() -> list[str]:
    """用户可控路径的允许根（均 realpath 归一，去重保序）。"""
    from app.config import project_root
    candidates = [str(project_root)]
    configured = str(current_app.config.get("BATCH_SOURCE_DIR") or "").strip()
    if configured:
        candidates.append(configured)
    roots: list[str] = []
    for candidate in candidates:
        try:
            real = os.path.realpath(candidate)
        except (OSError, ValueError):
            continue
        if real and real not in roots:
            roots.append(real)
    return roots


def resolve_within_allowed_roots(raw_path: str) -> str | None:
    """realpath 后落在允许根子树内则返回解析路径，越界/无效返回 None。"""
    if not raw_path:
        return None
    try:
        resolved = os.path.realpath(raw_path)
    except (OSError, ValueError):
        return None
    for root in allowed_path_roots():
        try:
            common = os.path.commonpath([resolved, root])
        except ValueError:
            # 不同盘符（Windows）等 commonpath 无定义情形 → 按越界处理
            continue
        if common == root:
            return resolved
    return None