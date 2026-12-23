# -*- coding: utf-8 -*-
"""子进程 env 脱敏（纵深防御，与鉴权开关无关）。

回测 / 批量 / 模拟三条执行链都会 subprocess 拉起 rqalpha（或平台
runner）执行**用户可控的策略代码**。策略代码里一行
``os.environ["DB_PASSWORD"]`` 就能把服务端机密读走——因此子进程 env
不再全量继承 ``os.environ``，而是经 :func:`scrub_child_env` 剔除内部
机密键后再传入。

黑名单键位来源（grep app/ 与 docker-compose.yml 实际在用的键）：

- ``DB_*`` / ``MYSQL_*``      数据库连接（database.py 直读 DB_HOST/PORT/
  USER/PASSWORD/NAME；compose 侧另有 MYSQL_ROOT_PASSWORD 等）
- ``SECRET_KEY``              Flask session/JWT 签名密钥（config.py）
- ``LOCAL_AUTH_*``            本地登录凭据（LOCAL_AUTH_PASSWORD[_HASH] 等）
- ``ANTHROPIC_*``             LLM 网关凭据（ANTHROPIC_AUTH_TOKEN 等）
- ``VIBE_*``                  vibe-trading 集成（VIBE_API_KEY /
  VIBE_SERVICE_TOKEN 内部写端点 token）
- ``MERIDIAN_*`` / ``AGENT_*``  内嵌 agent 配置（~/.meridian/agent.env
  注入的同族键）
- 键名同时含 ``INTERNAL`` 与 ``TOKEN`` 的内部服务 token
- ``RESEARCH_NOTEBOOK_API_TOKEN`` / ``JUPYTER_TOKEN``  Notebook API token
- ``PAPER_RUNNER_DB_CONFIG``      paper 链 DB 凭据 JSON（supervisor 在
                                  脱敏**之后**重新注入，生产路径不受影响；拉黑防其余继承链把凭据
                                  经 os.environ 透传给用户代码）
- ``PAPER_RUNNER_BATCH_DB_CONFIG`` batch 登记表 DB 凭据 JSON（同上，
                                  supervisor 脱敏后专注入 runner 子进程）
- ``*_PASSWORD`` 后缀兜底（如 compose 的 US_EQUITY_DB_PASSWORD）

保留（默认不剔除，另有显式白名单防误伤）：PATH/HOME/LANG/TMPDIR/TZ 等
运行必需键，以及 TUSHARE_*、RQAPI* 等数据源键——策略取数要活。
BACKTEST_*（平台自有路径/超时配置）不在黑名单：batch/jq 子进程依赖
BACKTEST_APP_ROOT。
"""
from __future__ import annotations

import os
from typing import Mapping

# 前缀黑名单（键名大写后前缀匹配）
_BLOCK_PREFIXES = (
    "DB_",
    "MYSQL_",
    "LOCAL_AUTH_",
    "ANTHROPIC_",
    "VIBE_",
    "MERIDIAN_",
    "AGENT_",
)

# 精确键名黑名单
_BLOCK_KEYS = frozenset({
    "SECRET_KEY",
    "RESEARCH_NOTEBOOK_API_TOKEN",
    "JUPYTER_TOKEN",
    # mariadb 权威连接参数 JSON（paper 链）：supervisor 在脱敏之后注入
    # （见 supervisor._default_spawn），拉黑不影响生产路径——防的是
    # 手动 spawn / 孙进程等其余继承链经 os.environ 原样带出凭据
    "PAPER_RUNNER_DB_CONFIG",
    "PAPER_RUNNER_BATCH_DB_CONFIG",
})

# 后缀黑名单（*_PASSWORD 兜底：DB_PASSWORD 已被前缀覆盖，此处兜住
# US_EQUITY_DB_PASSWORD 一类变体；子进程不存在正当的密码需求）
_BLOCK_SUFFIXES = ("_PASSWORD",)

# 显式保留白名单：即使命中黑名单规则也绝不剔除（运行必需 + 数据源）
_PRESERVE_KEYS = frozenset({
    "PATH", "HOME", "LANG", "LANGUAGE", "LC_ALL", "LC_CTYPE",
    "TMPDIR", "TZ", "PWD", "SHELL", "USER", "LOGNAME", "HOSTNAME",
    "TUSHARE_TOKEN",
})
_PRESERVE_PREFIXES = ("LC_", "TUSHARE_", "RQAPI")


def _is_blocked(key: str) -> bool:
    upper = str(key).upper()
    if upper in _PRESERVE_KEYS or upper.startswith(_PRESERVE_PREFIXES):
        return False
    if (
        upper in _BLOCK_KEYS
        or upper.startswith(_BLOCK_PREFIXES)
        or upper.endswith(_BLOCK_SUFFIXES)
    ):
        return True
    # *INTERNAL*TOKEN*：内部服务 token（键名两段式匹配，容许中缀变体）
    if "INTERNAL" in upper and "TOKEN" in upper:
        return True
    return False


def scrub_child_env(env: Mapping[str, str] | None = None) -> dict[str, str]:
    """返回剔除内部机密键后的子进程 env 拷贝（原 Mapping 不被修改）。

    ``env=None`` 时以 ``os.environ`` 为源。调用方如需在脱敏 env 上追加
    子进程专用键（BACKTEST_APP_ROOT 等），在返回值上设置即可——追加键
    不受黑名单影响（黑名单只作用于源 env）。
    """
    source = os.environ if env is None else env
    return {
        key: value
        for key, value in source.items()
        if not _is_blocked(key)
    }