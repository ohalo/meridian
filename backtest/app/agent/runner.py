# -*- coding: utf-8 -*-
"""嵌入式 Claude Code agent 任务运行器。

把无头 `claude -p`（完整工程能力：读/改代码、bash、测试）作为任务执行器：
- 任务 = 一条 prompt + 项目 cwd（默认仓库根）+ meridian-mcp 注册
- 事件流 = claude --output-format stream-json 逐行落盘（jsonl，可审计/回放）
- 并发上限 AGENT_MAX_CONCURRENT（默认 2）；任务可取消（terminate 进程组）
- 网关配置 ~/.meridian/agent.env（KEY=VALUE，0600，不入 repo）> 进程 env

权限模型：permission_mode="bypass"（--dangerously-skip-permissions，
全自动：写代码/跑测试/重启服务）仅限 admin——API 层对非 admin 强制降级
acceptEdits；"acceptEdits" 次之（文件编辑免审批，命令执行仍走权限校验）。
bypass 的安全网 = cwd 白名单（项目根 + AGENT_CWD_ALLOWED_ROOTS，runner 层
realpath 校验，越界抛 CwdNotAllowedError）+ git 可追溯 + jsonl 全程审计。

运维护栏：任务超时 AGENT_TASK_TIMEOUT_SEC（默认 3600s）为总墙钟
deadline——读 stdout + 等退出全程受控（卡死不输出也能杀），超时杀进程
组标 failed；worker 进程消亡遗留的孤儿 running 任务由 recover_orphan_tasks()
在 create_app 启动时回收（仅 pid 已死的标 interrupted，pid 存活绝不动——
多 worker 下任务可能在他 worker 上跑）；meta 读-改-写全程 _META_LOCK +
原子写（事件循环/cancel/backfill 并发安全）。
"""
from __future__ import annotations

import json
import os
import queue
import shutil
import signal
import subprocess
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path

from app.agent import usage as usage_mod

_AGENT_HOME = Path.home() / ".meridian"
_TASKS_DIR_NAME = "agent_tasks"
_MAX_CONCURRENT_DEFAULT = 2
_TASK_TIMEOUT_DEFAULT_SEC = 3600.0  # AGENT_TASK_TIMEOUT_SEC 缺省值
_KILL_GRACE_SEC = 5.0               # SIGTERM 后等进程组退出的宽限，超时 SIGKILL
_READ_POLL_SEC = 1.0                # stdout 读取轮询粒度（deadline 检查间隔）

# meta 读-改-写互斥锁：事件循环线程（每 20 事件写一次）/ cancel_task /
# backfill_usage / 孤儿回收并发写同一 <task_id>.json——锁保证串行，
# 落盘走 _write_json_atomic（读者永不读半截）。
_META_LOCK = threading.Lock()


class CwdNotAllowedError(ValueError):
    """cwd 越出允许根（项目根 / AGENT_CWD_ALLOWED_ROOTS）——API 层映射 400。"""


# 项目知识注入（--append-system-prompt）：让 agent 像熟悉项目一样干活
_PROJECT_KNOWLEDGE = """\
你是「子午 Meridian」项目的工程 agent，拥有完整代码执行能力（读写文件/bash/测试）。

## 项目结构
- 仓库根（你的 cwd）：meridian 单仓库（目录名以 cwd 实际为准）
  - backtest/：Flask 后端 + rqalpha 批量回测（Python 3.10 venv：backtest/.venv）
  - frontend/：Vue3 前端（dev server :8080）
  - docs/：设计与文档（vibe-trading-integration.md 等）
  - AGENTS.md：项目规约（Git 身份、Docker 重启纪律等，以该文件现文为准）

## 常用操作
- 后端测试：cd backtest && .venv/bin/python -m unittest discover tests -v
- 后端重启：backtest/restart.sh（gunicorn :54321；先确认无批次在跑：
  mcp__meridian__batch_status）
- 单策略重跑：mcp__meridian__trigger_rerun_strategy；批量：mcp__meridian__trigger_batch
- 失败诊断第一手证据：mcp__meridian__get_run_log（完整 traceback）
- 策略修复入版本库：mcp__meridian__apply_strategy_fix（语料原始文件只读；
  平台代码 jq_compat 等修改后必须跑测试）
- vibe-trading 服务：~/workspace/vibe-trading/start-serve.sh（:8899）

## 关键约定
- A股代码后缀：.XSHG/.XSHE（rqalpha 原生）——不要转成 .SH/.SZ
- 回测指标以 meridian 后端为准；免费数据源有硬限制（rqdatac 专业字段/tick/
  资金流/概念板块不支持——属 by design，不要试图"修复"）
- 改动要可追溯：重要修改跑测试；提交遵循 AGENTS.md（勿主动 commit/push，
  除非任务明确要求）

## 流程节点结论（重要：必须输出）
你的工作按 定位失败→分析根因→实施修复→验证→汇报 推进。每个节点收工时，
必须输出一行结论标记（系统会解析展示给用户，单独一行）：
【结论|定位失败】发现了什么问题（哪些策略/什么错误/影响范围）
【结论|分析根因】根因是什么 + 打算怎么解决
【结论|实施修复】改了什么（文件 + 改动要点）
【结论|验证】测试/重跑结果（通过与否、关键数字）
【结论|汇报】最终总结（解决了什么、结论是什么）
要求：结论要具体（带策略名/数字/文件名）、单行一句话；
查询型任务跳过的节点不输出结论；纯咨询任务在汇报节点给结论即可。
输出示例（必须是单独一行、以此格式开头）：
【结论|定位失败】发现策略 3/10 因 subportfolios 缺属性失败，影响 2 个 run
【结论|汇报】subportfolios 兼容层已修复，两策略重跑 success（收益 1.99%）
"""


def _agent_cfg() -> dict:
    """~/.meridian/agent.env（KEY=VALUE）优先，进程 env 兜底。"""
    cfg: dict[str, str] = {}
    p = _AGENT_HOME / "agent.env"
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                cfg[k.strip()] = v.strip()
    for k in ("ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL", "ANTHROPIC_MODEL",
              "AGENT_CLAUDE_BIN", "AGENT_PERMISSION_MODE",
              "AGENT_MAX_CONCURRENT", "AGENT_PROJECT_ROOT",
              "AGENT_CWD_ALLOWED_ROOTS", "AGENT_TASK_TIMEOUT_SEC"):
        env_v = os.environ.get(k, "").strip()
        if env_v and k not in cfg:
            cfg[k] = env_v
    return cfg


def _tasks_dir() -> Path:
    base = Path(os.environ.get("BACKTEST_BASE_DIR")
                or Path(__file__).resolve().parents[2] / ".local_storage")
    d = base / _TASKS_DIR_NAME
    d.mkdir(parents=True, exist_ok=True)
    return d


def _project_root() -> str:
    cfg = _agent_cfg()
    root = cfg.get("AGENT_PROJECT_ROOT") or ""
    if root:
        return root
    # backtest/app/agent/runner.py → 仓库根 = parents[3]
    return str(Path(__file__).resolve().parents[3])


def _allowed_cwd_roots() -> list[str]:
    """允许的 cwd 根：项目根 + AGENT_CWD_ALLOWED_ROOTS（冒号分隔逃生口）。

    全部 realpath——两边同解析才能消掉 macOS /tmp → /private/tmp 这类
    符号链接差异，否则前缀判断可被软链绕过。
    """
    roots = [_project_root()]
    extra = _agent_cfg().get("AGENT_CWD_ALLOWED_ROOTS", "") or ""
    roots += [p.strip() for p in extra.split(":") if p.strip()]
    resolved: list[str] = []
    for r in roots:
        try:
            resolved.append(os.path.realpath(r))
        except (OSError, ValueError):
            continue  # 坏配置项跳过（不因逃生口配置错误拖垮校验）
    return resolved


def _validate_cwd(cwd: str) -> str:
    """cwd 必须位于某允许根子树内（纵深防御：runner 层兜底，不只 API 层）。

    返回 realpath 解析后的 cwd（落 meta 的是真实目录）；越界抛
    CwdNotAllowedError——消息保持通用，不回显解析后的路径（防路径侦察）。
    """
    real_cwd = os.path.realpath(str(cwd))
    for root in _allowed_cwd_roots():
        try:
            common = os.path.commonpath([root, real_cwd])
        except ValueError:
            continue  # 无法求公共路径（如 Windows 跨盘符）→ 视为越界
        if common == root:
            return real_cwd
    raise CwdNotAllowedError("cwd 越界：仅允许项目目录（或 AGENT_CWD_ALLOWED_ROOTS）")


def _task_timeout_sec(cfg: dict) -> float:
    """任务超时秒数：AGENT_TASK_TIMEOUT_SEC（agent.env/进程 env），默认 3600。"""
    try:
        v = float(cfg.get("AGENT_TASK_TIMEOUT_SEC", "")
                  or _TASK_TIMEOUT_DEFAULT_SEC)
    except (TypeError, ValueError):
        return _TASK_TIMEOUT_DEFAULT_SEC
    return v if v > 0 else _TASK_TIMEOUT_DEFAULT_SEC


def _write_json_atomic(path: Path, payload: dict) -> None:
    """原子写 JSON：同目录唯一临时文件 + os.replace（rename 原子性）。

    读者（list_tasks/get_task/详情 API）永不读半截；写失败清理临时文件
    并抛原异常。临时名带 pid+uuid——多 gunicorn worker 跨进程写同名 meta
    也不互踩（threading 锁只管进程内）。
    """
    tmp_path = path.with_name(
        f".{path.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        tmp_path.write_text(json.dumps(payload, ensure_ascii=False, indent=1),
                            encoding="utf-8")
        os.replace(tmp_path, path)
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


def _claude_bin() -> str:
    cfg = _agent_cfg()
    for cand in (cfg.get("AGENT_CLAUDE_BIN"),
                 shutil.which("claude"),
                 "/opt/homebrew/bin/claude"):
        if cand and Path(cand).exists():
            return cand
    raise RuntimeError("claude CLI 未找到（AGENT_CLAUDE_BIN/PATH/homebrew）")


def _mcp_config_path() -> str:
    """生成/复用 meridian-mcp 的 stdio 注册配置（claude --mcp-config）。"""
    p = _AGENT_HOME / "agent-mcp.json"
    # runner.py 位于 backtest/app/agent/ → backtest 根 = parents[2]
    backtest_root = Path(__file__).resolve().parents[2]
    base_dir = Path(os.environ.get("BACKTEST_BASE_DIR")
                    or backtest_root / ".local_storage")
    cfg = {"mcpServers": {"meridian": {
        "type": "stdio",
        "command": str(backtest_root / ".venv" / "bin" / "python"),
        "args": ["-m", "app.mcp_server"],
        "env": {
            "BACKTEST_BASE_DIR": str(base_dir),
            "RQALPHA_BUNDLE_PATH": os.environ.get(
                "RQALPHA_BUNDLE_PATH", str(Path.home() / ".rqalpha" / "bundle")),
            "PYTHONPATH": str(backtest_root),
        },
    }}}
    if not p.exists() or json.loads(p.read_text(encoding="utf-8")) != cfg:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(cfg, ensure_ascii=False, indent=1),
                     encoding="utf-8")
    return str(p)


def _max_concurrent() -> int:
    try:
        return max(1, int(_agent_cfg().get("AGENT_MAX_CONCURRENT", "")
                          or _MAX_CONCURRENT_DEFAULT))
    except ValueError:
        return _MAX_CONCURRENT_DEFAULT


def list_tasks(limit: int = 50) -> list[dict]:
    tasks = []
    for f in sorted(_tasks_dir().glob("*.json"),
                    key=lambda x: x.stat().st_mtime, reverse=True):
        try:
            tasks.append(json.loads(f.read_text(encoding="utf-8")))
        except (ValueError, OSError):
            continue
        if len(tasks) >= limit:
            break
    return tasks


def get_task(task_id: str, after: int = 0) -> dict | None:
    meta_p = _tasks_dir() / f"{task_id}.json"
    if not meta_p.exists():
        return None
    meta = json.loads(meta_p.read_text(encoding="utf-8"))
    events = []
    log_p = _tasks_dir() / f"{task_id}.jsonl"
    if log_p.exists():
        with log_p.open(encoding="utf-8", errors="replace") as f:
            for i, line in enumerate(f):
                if i < after:
                    continue
                line = line.strip()
                if not line:
                    continue
                try:
                    events.append(json.loads(line))
                except ValueError:
                    events.append({"type": "raw", "text": line[:2000]})
    return {**meta, "events": events, "event_count": meta.get("event_count", 0)}


def _update_meta(task_id: str, **kv) -> None:
    """更新 meta（读-改-写整文件）：_META_LOCK 串行 + 原子写落盘。

    并发源：事件循环线程（每 20 事件）、cancel_task、backfill_usage、
    孤儿回收——无锁读-改-写会互相丢字段。
    """
    meta_p = _tasks_dir() / f"{task_id}.json"
    with _META_LOCK:
        try:
            meta = json.loads(meta_p.read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            meta = {}
        meta.update(kv)
        _write_json_atomic(meta_p, meta)


def submit_task(prompt: str, cwd: str = "", permission_mode: str = "",
                system_prompt_extra: str = "") -> dict:
    """提交一个 agent 任务（后台线程执行 claude -p）。"""
    prompt = str(prompt or "").strip()
    if not prompt:
        raise ValueError("prompt 不能为空")
    # cwd 白名单（纵深防御：runner 层校验，API 层只映射 400）——先于并发/
    # 凭据检查，坏输入快速拒绝
    work_cwd = _validate_cwd(cwd or _project_root())
    running = [t for t in list_tasks(limit=500)
               if t.get("status") == "running"]
    if len(running) >= _max_concurrent():
        raise RuntimeError(
            f"并发已达上限（{_max_concurrent()}）——等任务完成或取消后再试")
    cfg = _agent_cfg()
    if not cfg.get("ANTHROPIC_AUTH_TOKEN"):
        raise RuntimeError(
            "网关凭据缺失：~/.meridian/agent.env 需含 ANTHROPIC_AUTH_TOKEN")

    task_id = uuid.uuid4().hex[:16]
    mode = permission_mode or cfg.get("AGENT_PERMISSION_MODE", "bypass")
    meta = {
        "task_id": task_id,
        "prompt": prompt,
        "cwd": work_cwd,
        "model": cfg.get("ANTHROPIC_MODEL", ""),
        "permission_mode": mode,
        "status": "running",
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "finished_at": None,
        "exit_code": None,
        "event_count": 0,
    }
    _write_json_atomic(_tasks_dir() / f"{task_id}.json", meta)
    threading.Thread(target=_run_task,
                     args=(task_id, prompt, work_cwd, mode,
                           system_prompt_extra, cfg),
                     daemon=True, name=f"agent-task-{task_id[:8]}").start()
    return meta


def cancel_task(task_id: str) -> bool:
    """取消任务：本 worker _PROCS 命中直接杀；未命中按 meta.pid 兜底
    （gunicorn 多 worker 下取消请求可能落到非宿主 worker——pid 落盘解决）。"""
    proc = _PROCS.get(task_id)
    if proc is not None and proc.poll() is None:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
            _update_meta(task_id, status="cancelled")
            return True
        except (ProcessLookupError, PermissionError, OSError):
            return False
    try:
        meta = json.loads(
            (_tasks_dir() / f"{task_id}.json").read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return False
    pid = meta.get("pid")
    if not pid or meta.get("status") != "running":
        return False
    try:
        os.kill(os.getpgid(int(pid)), signal.SIGTERM)
        _update_meta(task_id, status="cancelled")
        return True
    except (ProcessLookupError, PermissionError, OSError, ValueError):
        return False


def continue_task(task_id: str, prompt: str = "",
                  permission_mode: str = "") -> dict:
    """续跑已中止的任务：claude --resume 恢复完整会话上下文。

    agent 带着记忆从中间节点接着做（不重复已完成步骤）；事件追加到
    同一 jsonl——流程节点时间线自然延续（单调状态机兼容）。

    permission_mode：调用方显式覆盖（API 层对非 admin 传降级后的模式，
    防止经续跑复用 meta 里的 bypass 提权）；空串沿用 meta 存储值。
    meta 的 cwd 按当前白名单复校验，越界抛 CwdNotAllowedError。
    """
    meta_p = _tasks_dir() / f"{task_id}.json"
    if not meta_p.exists():
        raise KeyError(f"任务不存在: {task_id}")
    meta = json.loads(meta_p.read_text(encoding="utf-8"))
    if meta.get("status") == "running":
        raise RuntimeError("任务仍在运行中，无需继续")
    # cwd 复校验（与 submit_task 同款白名单，纵深防御）：存量 meta 可能存
    # 有越界目录（白名单修复前的遗留数据），或 AGENT_CWD_ALLOWED_ROOTS
    # 逃生口已被收窄——不过校验则拒绝续跑
    work_cwd = _validate_cwd(meta.get("cwd") or _project_root())
    sid = meta.get("session_id") or ""
    if not sid:
        raise RuntimeError(
            "该任务没有会话记录（session_id），无法续跑——请重新提交任务")
    running = [t for t in list_tasks(limit=500)
               if t.get("status") == "running"]
    if len(running) >= _max_concurrent():
        raise RuntimeError(
            f"并发已达上限（{_max_concurrent()}）——等任务完成或取消后再试")
    cfg = _agent_cfg()
    if not cfg.get("ANTHROPIC_AUTH_TOKEN"):
        raise RuntimeError(
            "网关凭据缺失：~/.meridian/agent.env 需含 ANTHROPIC_AUTH_TOKEN")

    prompt = str(prompt or "").strip() or (
        "继续之前未完成的任务：从当前进度接着做（不要重复已完成的步骤），"
        "走完全部流程节点并给出最终汇报。")
    # 写点锁内重读合并：保留读-写间隙其他线程写入的字段（如 backfill 的
    # usage）；running 复查挡并发续跑（双重 start 竞态）
    with _META_LOCK:
        fresh = json.loads(meta_p.read_text(encoding="utf-8"))
        if fresh.get("status") == "running":
            raise RuntimeError("任务仍在运行中，无需继续")
        mode = (permission_mode or fresh.get("permission_mode")
                or cfg.get("AGENT_PERMISSION_MODE", "bypass"))
        new_meta = {**fresh, "status": "running", "finished_at": None,
                    "exit_code": None, "permission_mode": mode,
                    "attempt": int(fresh.get("attempt") or 1) + 1,
                    "last_resume_prompt": prompt,
                    "resumed_at":
                        datetime.now().isoformat(timespec="seconds")}
        _write_json_atomic(meta_p, new_meta)
    threading.Thread(
        target=_run_task,
        args=(task_id, prompt, work_cwd,
              mode, "", cfg, sid),
        daemon=True, name=f"agent-resume-{task_id[:8]}").start()
    return new_meta


def recover_orphan_tasks() -> list[str]:
    """回收 worker 进程消亡遗留的孤儿任务（create_app 启动路径调用）。

    执行线程是 daemon——随 worker 进程消亡后 meta 永远停留 running，挤占
    AGENT_MAX_CONCURRENT 且前端永远看到 running。扫描 meta：仅当 pid 无效
    （字段缺失/非正数）或 os.kill(pid, 0) 抛 ProcessLookupError（进程已死）
    时标 status=interrupted。

    红线：pid 仍存活的任务绝不动——gunicorn 多 worker 下任务可能正在另一
    worker 上跑；PermissionError 等（进程存在但非本用户）同样保守跳过。
    已知可接受竞态：另一 worker 刚提交、pid 尚未落盘的 running 任务会被
    误标——任务本身照常执行，收尾时状态自然覆写（仅启动瞬间的展示噪音）。

    返回：被标 interrupted 的 task_id 列表。
    """
    interrupted: list[str] = []
    for meta_p in _tasks_dir().glob("*.json"):
        task_id = meta_p.stem
        try:
            meta = json.loads(meta_p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue  # 坏文件跳过（不拖垮回收）
        if not isinstance(meta, dict) or meta.get("status") != "running":
            continue
        pid = meta.get("pid")
        alive: bool | None = None  # True=存活勿动 / False=已死回收
        try:
            pid_i = int(pid)
            if pid_i <= 0:
                raise ValueError(pid)
            os.kill(pid_i, 0)
            alive = True
        except ProcessLookupError:
            alive = False  # 进程已消亡 → 孤儿
        except (TypeError, ValueError, OverflowError):
            alive = False  # 无有效 pid（未及落盘/历史脏数据）→ 孤儿
        except OSError:
            alive = True  # PermissionError 等：进程存在 → 保守不动
        if alive:
            continue
        _update_meta(task_id,
                     status="interrupted",
                     error=(f"任务中断：执行进程已不在（pid={pid}），"
                            f"疑似 worker 进程重启遗留"),
                     finished_at=datetime.now().isoformat(timespec="seconds"))
        interrupted.append(task_id)
    return interrupted


_PROCS: dict[str, subprocess.Popen] = {}


def _collect_usage(log_path: Path) -> dict | None:
    """收尾采集 token/费用：解析失败一律 None（不影响任务状态落盘）。"""
    try:
        return usage_mod.parse_usage_from_jsonl(log_path)
    except Exception:  # noqa: BLE001
        return None


def backfill_usage(task_id: str) -> dict | None:
    """存量任务一次性补采：meta 无 usage 且 jsonl 存在 → 现算并回写。

    幂等：meta 已有 usage 直接返回不重写；读-改-写整文件 JSON 走
    _META_LOCK（与事件循环/cancel 并发不丢字段）+ 原子写，写失败弃写
    （不损坏既有 meta）。任务不存在/无 result 事件 → None。
    """
    meta_p = _tasks_dir() / f"{task_id}.json"
    with _META_LOCK:
        try:
            meta = json.loads(meta_p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if not isinstance(meta, dict):
            return None
        existing = meta.get("usage")
        if isinstance(existing, dict):
            return existing
        usage = _collect_usage(_tasks_dir() / f"{task_id}.jsonl")
        if usage is None:
            return None
        meta["usage"] = usage
        try:
            _write_json_atomic(meta_p, meta)
        except OSError:
            pass  # 弃写：详情响应仍带现算值
        return usage


def _kill_proc_group(proc: subprocess.Popen) -> None:
    """杀任务进程组：SIGTERM（cancel_task 同款 killpg）→ 宽限 → SIGKILL。

    超时场景下进程可能卡死不理会 SIGTERM，故加有界等待 + SIGKILL 兜底；
    SIGTERM 分支的 wait 顺带回收子进程，SIGKILL 分支杀后不再等待——
    僵尸由 subprocess 模块的 _active 清理瞬时回收（任务已收尾，不影响
    语义）。进程已消亡时静默返回。
    """
    try:
        pgid = os.getpgid(proc.pid)
    except (ProcessLookupError, OSError):
        return  # 进程已不在
    try:
        os.killpg(pgid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError, OSError):
        return
    try:
        proc.wait(timeout=_KILL_GRACE_SEC)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(pgid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError, OSError):
            pass
    except Exception:  # noqa: BLE001  # 回收异常不影响杀进程语义
        pass


def _finalize(task_id: str, log_p: Path, count: int, **kv) -> None:
    """_run_task 三条收尾路（成功/超时/异常）的统一落盘。

    补齐 event_count/finished_at（调用方已给则不动）；usage 解析为 None
    时不写该字段（幂等覆盖同值）。log_p 即该任务事件流（usage 解析源）。
    """
    kv.setdefault("event_count", count)
    kv.setdefault("finished_at",
                   datetime.now().isoformat(timespec="seconds"))
    usage = _collect_usage(log_p)
    if usage is not None:
        kv["usage"] = usage
    _update_meta(task_id, **kv)


def _run_task(task_id: str, prompt: str, cwd: str, mode: str,
              extra_prompt: str, cfg: dict,
              resume_sid: str | None = None) -> None:
    log_p = _tasks_dir() / f"{task_id}.jsonl"
    timeout_sec = _task_timeout_sec(cfg)  # AGENT_TASK_TIMEOUT_SEC，默认 3600
    # 总墙钟 deadline：覆盖「读 stdout + 等退出」全程——进程活着但卡死不
    # 输出（不再写 stdout）同样能被超时杀掉，不会永久卡 running
    deadline = time.monotonic() + timeout_sec
    env = dict(os.environ)
    for k in ("ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL", "ANTHROPIC_MODEL"):
        if cfg.get(k):
            env[k] = cfg[k]
    cmd = [_claude_bin(), "-p", prompt,
           "--output-format", "stream-json", "--verbose",
           "--mcp-config", _mcp_config_path(),
           "--append-system-prompt",
           _PROJECT_KNOWLEDGE + ("\n" + extra_prompt if extra_prompt else "")]
    model = cfg.get("ANTHROPIC_MODEL", "")
    if model:
        cmd += ["--model", model]
    if mode == "bypass":
        cmd.append("--dangerously-skip-permissions")
    elif mode == "acceptEdits":
        cmd += ["--permission-mode", "acceptEdits"]
    if resume_sid:
        # 续跑：恢复会话上下文（agent 记得诊断/改动/卡点，接着做）
        cmd += ["--resume", str(resume_sid)]

    # 续跑=事件追加（节点时间线延续）；新任务=覆写
    count = 0
    if resume_sid and log_p.exists():
        with log_p.open(encoding="utf-8", errors="replace") as f:
            count = sum(1 for line in f if line.strip())
    try:
        with log_p.open("a" if resume_sid else "w", encoding="utf-8") as log:
            proc = subprocess.Popen(
                cmd, cwd=cwd, env=env, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, text=True, errors="replace",
                start_new_session=True)
            _PROCS[task_id] = proc
            _update_meta(task_id, pid=proc.pid)
            sid_seen = None
            # reader 线程 + queue 带 deadline 轮询：直接阻塞读 proc.stdout
            # 会在「进程卡死不输出」时永久挂起（select 文本流 fd 又受用户
            # 态缓冲干扰不可靠）——queue.get(timeout) 每轮回查 deadline
            q: "queue.Queue" = queue.Queue()
            eof = object()  # stdout 耗尽哨兵

            def _pump() -> None:
                try:
                    for out_line in proc.stdout:  # type: ignore[union-attr]
                        q.put(out_line)
                except Exception:  # noqa: BLE001  # 流断（被杀等）→ EOF 语义
                    pass
                finally:
                    q.put(eof)

            threading.Thread(target=_pump, daemon=True,
                             name=f"agent-pump-{task_id[:8]}").start()
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise subprocess.TimeoutExpired(
                        cmd=str(cmd[0]), timeout=timeout_sec)
                try:
                    line = q.get(timeout=min(remaining, _READ_POLL_SEC))
                except queue.Empty:
                    continue  # 暂无输出 → 回查 deadline
                if line is eof:
                    break  # stdout EOF
                line = line.rstrip("\n")
                if not line:
                    continue
                log.write(line + "\n")
                log.flush()
                count += 1
                # 会话 id 捕获（init 事件）——续跑凭据 + 跨 worker 取消凭据
                if sid_seen is None and '"session_id"' in line:
                    try:
                        ev = json.loads(line)
                    except ValueError:
                        ev = None
                    if (ev and ev.get("type") == "system"
                            and ev.get("subtype") == "init"):
                        sid_seen = ev.get("session_id")
                        if sid_seen:
                            _update_meta(task_id, session_id=sid_seen)
                if count % 20 == 0:
                    _update_meta(task_id, event_count=count)
            # stdout EOF 后等进程退出——同样受 deadline 约束
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise subprocess.TimeoutExpired(
                    cmd=str(cmd[0]), timeout=timeout_sec)
            proc.wait(timeout=remaining)  # 超时 → TimeoutExpired（下方专属收尾）
        # token/费用入库（meta 写入前解析；None 则不写字段，幂等覆盖同值）
        _finalize(task_id, log_p, count,
                  status="completed" if proc.returncode == 0 else "failed",
                  exit_code=proc.returncode)
    except subprocess.TimeoutExpired:
        # 超时：杀进程组（SIGTERM→宽限→SIGKILL），meta 标 failed + timeout
        _kill_proc_group(proc)
        _finalize(task_id, log_p, count, status="failed",
                  error=(f"任务执行超时（timeout after "
                         f"{timeout_sec:g}s）：进程组已终止"))
    except Exception as exc:  # noqa: BLE001
        _finalize(task_id, log_p, count, status="failed",
                  error=f"{type(exc).__name__}: {exc}")
    finally:
        _PROCS.pop(task_id, None)
