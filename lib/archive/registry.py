"""The `archive_packages` registry: list, verify, remove, and cold lookups."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

from sqlmodel import text

from lib.archive.core import (
    ArchiveRefused, PackageRefused, SessionCold, UnknownPackage, archive_dir,
    contained, log,
)
from lib.orm import SessionLocal

_COLUMNS = ("id", "kind", "subject", "dir", "path", "sha256", "byte_size",
            "format", "schema_revision", "row_counts_json", "created_at",
            "restored_at")
_PATTERN = "*.regin.zip"


def _row(values) -> dict:
    out = dict(zip(_COLUMNS, values))
    out["row_counts"] = json.loads(out.pop("row_counts_json") or "{}")
    return out


def get(package_id: int) -> dict:
    with SessionLocal() as session:
        row = session.execute(text(
            f"SELECT {', '.join(_COLUMNS)} FROM archive_packages WHERE id = :p"
        ).bindparams(p=package_id)).first()
    if row is None:
        raise UnknownPackage(f"no archive package {package_id}")
    return _row(row)


def list_packages() -> list[dict]:
    with SessionLocal() as session:
        rows = session.execute(text(
            f"SELECT {', '.join(_COLUMNS)} FROM archive_packages ORDER BY id"
        )).all()
    return [_row(r) for r in rows]


def _check(row: dict) -> tuple[str, Optional[str]]:
    from lib.archive.fmt import sha256_file  # noqa: PLC0415
    try:
        path = contained(row["dir"], row["path"], row["id"])
    except PackageRefused as exc:
        return "refused", exc.reason
    if not path.is_file():
        return "missing", f"{path} does not exist"
    if sha256_file(path) != row["sha256"]:
        return "mismatch", f"{path} does not match its registered sha256"
    return "ok", None


def _unregistered(rows: list[dict]) -> list[str]:
    registered = {(Path(r["dir"]).resolve() / r["path"]) for r in rows}
    dirs = {Path(r["dir"]) for r in rows} | {archive_dir()}
    found = set()
    for directory in dirs:
        if directory.is_dir():
            found |= {p.resolve() for p in directory.glob(_PATTERN)}
    return sorted(str(p) for p in found - registered)


def verify() -> dict:
    """Re-hash every registered package and name any unregistered file."""
    rows = list_packages()
    packages = []
    for row in rows:
        status, reason = _check(row)
        packages.append({"id": row["id"], "subject": row["subject"],
                         "path": row["path"], "status": status,
                         "reason": reason})
    return {"packages": packages, "unregistered": _unregistered(rows)}


def remove(package_id: int) -> dict:
    """Delete a restored package's file and registry row. An unrestored
    package holds the only copy of its rows, so it is refused."""
    row = get(package_id)
    if not row["restored_at"]:
        raise ArchiveRefused(
            f"archive package {package_id} has not been restored — it is the"
            f" only copy; `regin archive restore {package_id}` first")
    path = contained(row["dir"], row["path"], package_id)
    path.unlink(missing_ok=True)
    with SessionLocal() as session:
        session.execute(text("DELETE FROM archive_packages WHERE id = :p")
                        .bindparams(p=package_id))
        session.commit()
    log.write("archive_removed", package_id=package_id, subject=row["subject"])
    return {"package_id": package_id, "removed": str(path)}


def cold_package_for_session(trace_id: str) -> Optional[dict]:
    if not trace_id:
        return None
    with SessionLocal() as session:
        row = session.execute(text(
            "SELECT p.id, p.path, p.created_at, p.dir FROM sessions s"
            " JOIN archive_packages p ON p.id = s.cold_package_id"
            " WHERE s.trace_id = :t OR s.trace_id IN"
            " (SELECT cli_session_id FROM agent_run_sessions WHERE trace_id = :t)"
            " LIMIT 1").bindparams(t=trace_id)).first()
    if row is None:
        return None
    return {"package_id": row[0], "path": row[1], "created_at": row[2],
            "dir": row[3]}


def refuse_cold_session(trace_id: str) -> None:
    package = cold_package_for_session(trace_id)
    if package is not None:
        raise SessionCold(trace_id, package)


def refuse_cold_stub_delete(trace_ids) -> None:
    """Deleting a cold session's row would orphan its package's detail."""
    ids = [t for t in dict.fromkeys(trace_ids) if t]
    if not ids:
        return
    from sqlalchemy import bindparam  # noqa: PLC0415
    with SessionLocal() as session:
        cold = [r[0] for r in session.execute(text(
            "SELECT trace_id FROM sessions WHERE trace_id IN :ids"
            " AND cold_package_id IS NOT NULL").bindparams(
                bindparam("ids", ids, expanding=True))).all()]
    if cold:
        from lib.archive.core import ProtectedByColdPackage  # noqa: PLC0415
        log.read("archive_stub_delete_refused", sessions=len(cold))
        raise ProtectedByColdPackage(cold)


def cold_package_for_feature(feature_id: int) -> Optional[int]:
    with SessionLocal() as session:
        row = session.execute(text(
            "SELECT cold_package_id FROM features WHERE id = :f"
        ).bindparams(f=feature_id)).first()
    return row[0] if row else None
