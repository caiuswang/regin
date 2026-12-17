"""Resolve an explicit conversation open and read a confirmed external file."""

from __future__ import annotations

import os
import re
import stat
from contextlib import contextmanager
from pathlib import Path

from lib.agent_bridge.roots import session_cwd
from lib.files.classify import MEDIA_CAP, classify
from lib.files.errors import FileAccessError


def resolve(trace_id: str, path: str) -> Path:
    if (not isinstance(path, str) or not path or "\x00" in path
            or re.match(r"^(?:[a-z][a-z0-9+.-]*:|//|\\)", path, re.I)):
        raise FileAccessError("bad_source")
    try:
        if path.startswith("~/"):
            target = Path.home() / path[2:].lstrip("/")
        elif path.startswith("/"):
            target = Path(path)
        else:
            cwd = session_cwd(trace_id)
            if cwd is None or not cwd.is_absolute():
                raise FileAccessError("unknown_cwd")
            target = cwd / path
        return target.resolve(strict=True)
    except FileNotFoundError:
        raise FileAccessError("missing") from None
    except (OSError, RuntimeError, ValueError):
        raise FileAccessError("unreadable") from None


@contextmanager
def open_regular(path: Path):
    # A realpath check alone leaves a race when any directory component is
    # swapped for a symlink. Pin each ancestor and refuse links at open time.
    if path == path.parent:
        raise FileAccessError("missing")
    dir_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    directory = os.open(path.anchor, dir_flags)
    try:
        for part in path.parts[1:-1]:
            child = os.open(part, dir_flags, dir_fd=directory)
            os.close(directory)
            directory = child
        if not stat.S_ISREG(os.stat(path.name, dir_fd=directory, follow_symlinks=False).st_mode):
            raise FileAccessError("missing")
        fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                     dir_fd=directory)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode):
                raise FileAccessError("missing")
            yield fd, info
        finally:
            os.close(fd)
    except FileNotFoundError:
        raise FileAccessError("missing") from None
    except OSError:
        raise FileAccessError("unreadable") from None
    finally:
        os.close(directory)


def identity(info: os.stat_result) -> list[int]:
    return [info.st_dev, info.st_ino]


def read_preview(fd: int, path: Path, size: int) -> tuple[dict, bytes]:
    def read(n: int | None) -> bytes:
        return os.pread(fd, min(size + 1, n if n is not None else MEDIA_CAP + 1), 0)

    kind = classify(path.name, size, read)
    data = b""
    if kind.preview not in {"binary", "too_large"}:
        data = read(None)
        if len(data) != size:
            raise FileAccessError("target_changed")
        kind = classify(path.name, size, lambda n: data if n is None else data[:n])
        if kind.preview == "binary":
            data = b""
    return {"size": size, "preview": kind.preview,
            "mime": kind.mime, "language": kind.language}, data
