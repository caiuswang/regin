"""Shared vocabulary of the cold archive: errors, the directory, containment.

A registry row's absolute path is `dir / path`, where `dir` is the archive
directory *at registration*. Resolution refuses anything that lands outside
that directory — an absolute `path`, a `..` component, or a symlink pointing
out — so a tampered row can never make restore read, or `rm` delete, a file
the archive does not own.
"""

from __future__ import annotations

import os
from datetime import datetime, timezone
from pathlib import Path

from lib.activity_log import get_activity_logger
from lib.features.archive import ProtectedByArchive

log = get_activity_logger("features")

FORMAT = "regin-archive/1"
KIND_FEATURE = "feature"
KIND_SWEEP = "sweep"


class ArchiveRefused(RuntimeError):
    """A state conflict — not eligible, already cold, not yet restored.
    Mapped to 409; nothing was written."""


class PackageRefused(ArchiveRefused):
    """A package file failed a check — missing, digest, format, revision,
    columns, or a path outside its directory. Nothing was written."""

    def __init__(self, package_id, reason: str):
        self.package_id = package_id
        self.reason = reason
        super().__init__(f"archive package {package_id}: {reason}")


class UnknownPackage(LookupError):
    """No registry row with that id (404)."""


class SessionCold(RuntimeError):
    """A detail read of a session whose detail lives in a package (409)."""

    def __init__(self, trace_id: str, package: dict):
        self.trace_id = trace_id
        self.package = package
        super().__init__(
            f"session {trace_id} is cold-archived in package "
            f"{package['package_id']} — `regin archive restore "
            f"{package['package_id']}` to read it")


class ProtectedByColdPackage(ProtectedByArchive):
    """A delete would remove a cold session's stub — the only pointer to the
    package holding its detail. A `ProtectedByArchive`, so every caller that
    already refuses that refuses this too."""

    def __init__(self, trace_ids):
        self.trace_ids = sorted(set(trace_ids))
        shown = ", ".join(self.trace_ids[:10])
        RuntimeError.__init__(
            self, f"refusing to delete: {len(self.trace_ids)} session(s) are"
                  f" cold-archived stubs ({shown}) — `regin archive restore`"
                  " their package first")


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def archive_dir() -> Path:
    """`settings.archive.dir`, or `<data_dir>/archive` when unset."""
    from lib.settings import settings  # noqa: PLC0415
    configured = settings.archive.dir
    base = configured if configured else Path(settings.data_dir) / "archive"
    return Path(os.path.expanduser(str(base)))


def contained(directory: str | Path, relative: str, package_id=None) -> Path:
    """`directory / relative`, refused unless it resolves inside `directory`."""
    rel = Path(relative)
    if rel.is_absolute() or ".." in rel.parts or not rel.parts:
        raise PackageRefused(package_id, f"path {relative!r} escapes {directory}")
    root = Path(directory).resolve()
    target = (root / rel).resolve()
    if not target.is_relative_to(root):
        raise PackageRefused(package_id, f"path {relative!r} resolves to"
                                         f" {target}, outside {root}")
    return target
