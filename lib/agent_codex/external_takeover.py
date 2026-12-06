from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from threading import Lock
from uuid import UUID, uuid4

from lib.activity_log import get_activity_logger
from lib.orm import SessionLocal
from lib.orm.models import Session
from lib.providers.codex.app_server import AppServerError
from lib.settings import settings

from . import external_approvals

log = get_activity_logger("agent_codex")


class TakeoverError(RuntimeError):
    pass


@dataclass(frozen=True)
class Preparation:
    actor: int
    ticket: str
    writer: int
    lock_path: Path
    cwd: str | None


_lock = Lock()
_prepared: dict[str, Preparation] = {}


def _closed_lock(path: Path) -> bool:
    import fcntl

    try:
        with path.open("rb") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except FileNotFoundError:
        return True
    except BlockingIOError:
        return False
    return True


def _command(*args: str) -> str:
    result = subprocess.run(args, capture_output=True, text=True, check=True)
    return result.stdout


def _standalone_writer(path: Path) -> int:
    pids = {int(line) for line in _command("lsof", "-t", "--", str(path)).splitlines()
            if line.isdecimal()}
    if len(pids) != 1:
        raise TakeoverError("无法唯一确认该线程的写入者。")
    pid, = pids
    process = _command("ps", "-ww", "-p", str(pid), "-o", "uid=", "-o", "args=").strip()
    uid, _, command = process.partition(" ")
    if uid != str(os.getuid()) or not _standalone_command(command.lstrip()):
        raise TakeoverError("接管只支持使用 --no-daemon 启动的本机 Codex 终端。")
    return pid


def _standalone_command(command: str) -> bool:
    executable, _, arguments = command.partition(" ")
    if Path(executable).name != "codex":
        return False
    switches, _, _ = arguments.partition(" -- ")
    args = switches.split()
    if args[:1] == ["resume"]:
        if not _is_thread_id(args[-1]):
            return False
        args = args[1:-1]
    return args in (["--no-daemon"], ["--no-daemon", "--no-alt-screen"])


def _is_thread_id(thread_id: str) -> bool:
    try:
        return str(UUID(thread_id)) == thread_id
    except ValueError:
        return False


def _writer_path(thread_id: str) -> Path:
    if not _is_thread_id(thread_id) or os.name != "posix":
        raise TakeoverError("此会话无法验证本机 Codex 线程写入者。")
    return settings.codex_home.resolve() / "thread-writer-locks" / f"{thread_id}.lock"


def _capture_writer(path: Path) -> int:
    try:
        if not _closed_lock(path):
            writer = _standalone_writer(path)
            if not _closed_lock(path):
                return writer
    except (OSError, subprocess.CalledProcessError) as exc:
        raise TakeoverError("无法验证本机 Codex 线程写入者。") from exc
    raise TakeoverError("请在原独立 Codex 终端仍运行时准备接管。")


def prepare(thread_id: str, actor: int) -> str:
    path = _writer_path(thread_id)
    with SessionLocal() as db:
        session = db.get(Session, thread_id)
        if session is None or session.agent_type != "codex":
            raise TakeoverError("找不到此 Codex 会话。")
        cwd = session.cwd
    with _lock:
        if external_approvals.owner_for(thread_id) is not None:
            raise TakeoverError("此线程已由 regin 接管。")
        prepared = Preparation(actor, uuid4().hex, _capture_writer(path), path, cwd)
        _prepared[thread_id] = prepared
        return prepared.ticket


def _verify_exit(prepared: Preparation) -> None:
    # --no-daemon embeds the runtime in the TUI process. The writer lock
    # also detects a different process taking the thread before confirmation.
    try:
        os.kill(prepared.writer, 0)
    except ProcessLookupError:
        try:
            if _closed_lock(prepared.lock_path):
                return
        except OSError as exc:
            raise TakeoverError("无法验证 Codex 已释放线程。") from exc
        raise TakeoverError("Codex 线程仍有写入者。")
    except OSError as exc:
        raise TakeoverError("无法验证原 Codex 进程已退出。") from exc
    raise TakeoverError("原 Codex 终端及其运行时仍在运行。")


def status(thread_id: str, actor: int) -> dict:
    owner = external_approvals.owner_for(thread_id)
    if owner is not None:
        return {"generation": owner.generation}
    with _lock:
        prepared = _prepared.get(thread_id)
        return {"ticket": prepared.ticket} if prepared and prepared.actor == actor else {}


def confirm(thread_id: str, actor: int, ticket: str, prompt: str) -> str:
    with _lock:
        prepared = _prepared.get(thread_id)
        if prepared is None or (prepared.actor, prepared.ticket) != (actor, ticket):
            raise TakeoverError("接管确认已失效，请重新准备接管。")
        _verify_exit(prepared)
        del _prepared[thread_id]
    try:
        owner = external_approvals.resume(thread_id, cwd=prepared.cwd,
                                          home=prepared.lock_path.parent.parent)
        try:
            owner.start_turn(prompt)
        except AppServerError:
            owner.close()
            raise
    except AppServerError:
        log.error("external_codex_takeover_failed", trace_id=thread_id, exc_info=True)
        with _lock:
            _prepared.setdefault(thread_id, prepared)
        raise
    log.write("external_codex_taken_over", trace_id=thread_id, user_id=actor)
    return owner.generation
