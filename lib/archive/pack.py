"""Pack an archived feature's bulk into a package, then drop it from the DB.

**What moves.** The bytes: every attachment row under the feature (its own,
its tasks', its defects', and those on comments about any of them), and the
per-span detail of each *exclusive* session — ended, not a test fixture, not
already cold. The rows that carry derived facts stay hot as stubs: `features`,
`feature_events`, `agent_tasks`, `agent_task_runs`, `defects`, comments and
`sessions`. The run lane (run → task → feature) decides session ownership and
ledger cost, and a defect's blame decides the `escaped` stage, so moving those
rows would change numbers the archive promises never to change — and they are
kilobytes beside the spans.

**Order is the safety argument.** The package is written to `.tmp/`, fsynced,
re-opened and checked member by member, and only then renamed into place. The
registry row, the stub pointers and the deletes are one transaction after
that; if it fails, the verified file stays where it is and `regin archive
verify` lists it as unregistered.

**Exactly what was packed is deleted.** Reads page by `rowid`; the delete
repeats each table's predicate bounded by the highest rowid read and refuses
the whole commit when the count differs — a late span that arrived meanwhile
has a higher rowid and simply stays hot.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterator

from sqlmodel import text

from lib.archive.core import (
    KIND_FEATURE, ArchiveRefused, archive_dir, log, now,
)
from lib.archive.fmt import PackageReader, PackageWriter, sha256_file
from lib.orm import SessionLocal

_BATCH = 500

_TRACES = "trace_id IN (SELECT value FROM json_each(:traces))"

#: Session detail, by trace. `sessions` itself is never here: it is the stub.
SESSION_TABLES: tuple[tuple[str, str], ...] = tuple(
    (t, _TRACES) for t in ("session_spans", "session_trace_map",
                           "prompt_images", "bridge_panes", "bridge_messages",
                           "bridge_attachments"))

_FEATURE_TASKS = "SELECT id FROM agent_tasks WHERE feature_id = :f"
_FEATURE_DEFECTS = "SELECT id FROM defects WHERE feature_id = :f"
_FEATURE_COMMENTS = (
    "SELECT c.id FROM comments c JOIN comment_threads t ON t.id = c.thread_id"
    " WHERE (t.subject_kind = 'feature' AND t.subject_id = CAST(:f AS TEXT))"
    " OR (t.subject_kind = 'task' AND t.subject_id IN"
    f"     (SELECT CAST(id AS TEXT) FROM ({_FEATURE_TASKS})))"
    " OR (t.subject_kind = 'defect' AND t.subject_id IN"
    f"     (SELECT CAST(id AS TEXT) FROM ({_FEATURE_DEFECTS})))")

ATTACHMENT_TABLES: tuple[tuple[str, str], ...] = (
    ("feature_attachments", "feature_id = :f"),
    ("agent_task_attachments", f"task_id IN ({_FEATURE_TASKS})"),
    ("defect_attachments", f"defect_id IN ({_FEATURE_DEFECTS})"),
    ("comment_attachments", f"comment_id IN ({_FEATURE_COMMENTS})"),
)

#: Every table a package may carry, in restore order.
PACKABLE_TABLES: tuple[str, ...] = tuple(
    t for t, _ in ATTACHMENT_TABLES + SESSION_TABLES)


@dataclass
class PackPlan:
    kind: str
    subject: str
    tables: tuple[tuple[str, str], ...]
    binds: dict
    feature_id: int | None = None
    #: Session rows that become stubs (both alias halves when present).
    cold_traces: list[str] = field(default_factory=list)
    shared_sessions: list[str] = field(default_factory=list)
    held_sessions: list[str] = field(default_factory=list)
    #: Extra eligibility re-check run under the write lock (sweep's owners).
    recheck: Callable | None = None


# ── selection ─────────────────────────────────────────────────

_IDS = "(SELECT value FROM json_each(:ids))"

#: Sessions rows that may not go cold: not ended, a test fixture, or cold.
_UNFIT = (f"SELECT trace_id FROM sessions WHERE trace_id IN {_IDS}"
          " AND (status IS NULL OR status <> 'ended' OR is_test <> 0"
          " OR cold_package_id IS NOT NULL)")


def _ids_where(session, sql: str, ids) -> set[str]:
    """`sql`'s first column, with `:ids` bound as a JSON array — no bound
    variable per id, so a sweep's thousands of traces fit one statement."""
    ids = sorted(ids)
    if not ids:
        return set()
    return {r[0] for r in session.execute(text(sql).bindparams(
        ids=json.dumps(ids))).all()}


def _feature_sessions(session, feature_id: int) -> tuple[list, list, list]:
    """`(cold traces, shared, held)` for an archived feature's sessions.

    Exclusive means every owner is archived; of those, only an ended,
    non-test session that is not already cold goes cold — the rest are
    `held` and named in the manifest."""
    from lib.features.archive import _member_sessions  # noqa: PLC0415
    members = _member_sessions(session, feature_id)
    archived = {r[0] for r in session.execute(text(
        "SELECT id FROM features WHERE archived_at IS NOT NULL")).all()}
    exclusive = sorted(t for t, owners in members.items()
                       if set(owners) <= archived)
    shared = sorted(set(members) - set(exclusive))
    groups = {canon: {canon} | _ids_where(
        session, "SELECT DISTINCT trace_id FROM agent_run_sessions"
        f" WHERE cli_session_id IN {_IDS} AND trace_id IS NOT NULL", [canon])
        for canon in exclusive}
    # A run alias shares its conversation's owners, so the group goes cold
    # together or not at all: every sessions row in it must be eligible.
    unfit = _ids_where(session, _UNFIT, sorted(set().union(*groups.values())))
    stubbed = _ids_where(session, "SELECT trace_id FROM sessions"
                         f" WHERE trace_id IN {_IDS}", exclusive)
    held = [c for c, group in groups.items()
            if group & unfit or c not in stubbed]
    cold = set().union(*(g for c, g in groups.items() if c not in held))
    return sorted(cold), shared, held


def plan_feature(feature_id: int) -> PackPlan:
    """The feature's closure. Refused unless archived and not yet cold."""
    with SessionLocal() as session:
        row = session.execute(text(
            "SELECT archived_at, cold_package_id FROM features WHERE id = :f"
        ).bindparams(f=feature_id)).first()
        if row is None:
            raise LookupError(f"no feature {feature_id}")
        if not row[0]:
            raise ArchiveRefused(
                f"feature {feature_id} is not archived — `regin feature "
                f"archive {feature_id}` first")
        if row[1] is not None:
            raise ArchiveRefused(f"feature {feature_id} is already cold in"
                                 f" package {row[1]}")
        cold, shared, held = _feature_sessions(session, feature_id)
    return PackPlan(kind=KIND_FEATURE, subject=f"feature:{feature_id}",
                    tables=ATTACHMENT_TABLES + SESSION_TABLES,
                    binds={"f": feature_id, "traces": json.dumps(cold)},
                    feature_id=feature_id, cold_traces=cold,
                    shared_sessions=shared, held_sessions=held)


# ── reading ───────────────────────────────────────────────────

def _columns(session, table: str) -> list[str]:
    return [r[1] for r in session.execute(text(
        f"PRAGMA table_info('{table}')")).all()]


def _binds_for(sql: str, binds: dict) -> dict:
    return {k: v for k, v in binds.items() if f":{k}" in sql}


def _stream(session, table: str, columns: list[str], where: str, binds: dict,
            high: dict) -> Iterator[tuple]:
    """The selected rows, paged by rowid; records the highest rowid read."""
    cols = ", ".join(f'"{c}"' for c in columns)
    sql = (f"SELECT rowid, {cols} FROM {table} WHERE ({where})"
           f" AND rowid > :after ORDER BY rowid LIMIT {_BATCH}")
    after = 0
    while True:
        rows = session.execute(text(sql).bindparams(
            after=after, **_binds_for(where, binds))).all()
        if not rows:
            return
        for row in rows:
            yield tuple(row[1:])
        after = rows[-1][0]
        high[table] = after


def _write(plan: PackPlan, part: Path, created_at: str) -> tuple[dict, dict]:
    """Write the package to `part`. Returns `(manifest, high rowids)`."""
    from lib.archive.restore import schema_head  # noqa: PLC0415
    writer = PackageWriter(part, {
        "schema_revision": schema_head(), "regin_version": _regin_version(),
        "kind": plan.kind, "subject": plan.subject, "created_at": created_at,
        "sessions": plan.cold_traces, "shared_sessions": plan.shared_sessions,
        "held_sessions": plan.held_sessions})
    high: dict = {}
    try:
        with SessionLocal() as session:
            for table, where in plan.tables:
                cols = _columns(session, table)
                writer.table(table, cols, _stream(
                    session, table, cols, where, plan.binds, high))
            session.rollback()
        writer.close()
    except BaseException:
        writer.abort()
        part.unlink(missing_ok=True)
        raise
    return writer.manifest, high


def _regin_version() -> str:
    from importlib.metadata import PackageNotFoundError, version  # noqa: PLC0415
    try:
        return version("regin")
    except PackageNotFoundError:
        return "unknown"


# ── committing ────────────────────────────────────────────────

def _lock_feature(session, plan: PackPlan) -> None:
    from lib.features.archive import _lock  # noqa: PLC0415
    _lock(session, plan.feature_id)
    row = session.execute(text(
        "SELECT archived_at, cold_package_id FROM features WHERE id = :f"
    ).bindparams(f=plan.feature_id)).first()
    if not row[0] or row[1] is not None:
        raise ArchiveRefused(f"feature {plan.feature_id} changed while packing")


def _lock_subject(session, plan: PackPlan) -> None:
    """Take the write lock, then re-check eligibility under it."""
    if plan.feature_id is not None:
        _lock_feature(session, plan)
    else:
        session.execute(text(
            f"UPDATE sessions SET cold_package_id = cold_package_id"
            f" WHERE {_TRACES}").bindparams(traces=plan.binds["traces"]))
        if plan.recheck:
            plan.recheck(session, plan)
    changed = _ids_where(session, _UNFIT, plan.cold_traces)
    if changed:
        raise ArchiveRefused(
            f"session(s) {', '.join(sorted(changed))} resumed or went cold"
            " while packing; nothing deleted")


def _register(session, plan: PackPlan, directory: Path, name: str,
              manifest: dict) -> int:
    from lib.orm.models.archive import ArchivePackage  # noqa: PLC0415
    final = directory / name
    row = ArchivePackage(
        kind=plan.kind, subject=plan.subject, dir=str(directory), path=name,
        sha256=sha256_file(final), byte_size=final.stat().st_size,
        format=manifest["format"], schema_revision=manifest["schema_revision"],
        row_counts_json=json.dumps({t: m["rows"] for t, m
                                    in manifest["tables"].items()}),
        created_at=manifest["created_at"])
    session.add(row)
    session.flush()
    return row.id


def _mark_cold(session, plan: PackPlan, package_id: int) -> None:
    if plan.feature_id is not None:
        session.execute(text(
            "UPDATE features SET cold_package_id = :p WHERE id = :f"
        ).bindparams(p=package_id, f=plan.feature_id))
    session.execute(text(
        f"UPDATE sessions SET cold_package_id = :p WHERE {_TRACES}"
        " AND cold_package_id IS NULL"
    ).bindparams(p=package_id, traces=plan.binds["traces"]))


def _delete_moved(session, plan: PackPlan, manifest: dict,
                  high: dict) -> None:
    for table, where in reversed(plan.tables):
        expected = manifest["tables"][table]["rows"]
        if not expected:
            continue
        result = session.execute(text(
            f"DELETE FROM {table} WHERE ({where}) AND rowid <= :high"
        ).bindparams(high=high[table], **_binds_for(where, plan.binds)))
        if result.rowcount != expected:
            raise ArchiveRefused(
                f"{table}: packed {expected} rows but {result.rowcount}"
                " match now — rows changed while packing; nothing deleted")


def _commit(plan: PackPlan, directory: Path, name: str, manifest: dict,
            high: dict) -> int:
    with SessionLocal() as session:
        _lock_subject(session, plan)
        package_id = _register(session, plan, directory, name, manifest)
        _mark_cold(session, plan, package_id)
        _delete_moved(session, plan, manifest, high)
        session.commit()
    return package_id


def _file_name(plan: PackPlan, created_at: str) -> str:
    stamp = created_at.replace("-", "").replace(":", "")
    ident = plan.subject.split(":", 1)[-1]
    return f"{plan.kind}-{ident}-{stamp}.regin.zip"


def _fsync_dir(directory: Path) -> None:
    fd = os.open(directory, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def execute(plan: PackPlan, *, vacuum: bool = False) -> dict:
    """Write, verify, rename, then register and delete in one transaction."""
    directory = archive_dir()
    (directory / ".tmp").mkdir(parents=True, exist_ok=True)
    created_at = now()
    name = _file_name(plan, created_at)
    part = directory / ".tmp" / f"{name}.part"
    manifest, high = _write(plan, part, created_at)
    with PackageReader(part) as reader:
        reader.check()
    os.replace(part, directory / name)
    _fsync_dir(directory)
    try:
        package_id = _commit(plan, directory, name, manifest, high)
    except Exception:
        log.error("archive_register_failed", subject=plan.subject,
                  path=str(directory / name), exc_info=True)
        raise
    vacuumed = False
    if vacuum:
        from lib.trace.prune import _vacuum  # noqa: PLC0415
        vacuumed = _vacuum()
    tables = {t: m["rows"] for t, m in manifest["tables"].items()}
    log.write("archive_packed", package_id=package_id, subject=plan.subject,
              rows=sum(tables.values()), sessions=len(plan.cold_traces))
    return {"package_id": package_id, "path": str(directory / name),
            "subject": plan.subject, "tables": tables,
            "sessions": plan.cold_traces,
            "shared_sessions": plan.shared_sessions,
            "held_sessions": plan.held_sessions, "vacuumed": vacuumed}


# ── dry run ───────────────────────────────────────────────────

def _table_bytes(session, table: str):
    try:
        row = session.execute(text(
            "SELECT SUM(pgsize) FROM dbstat WHERE name = :t"
        ).bindparams(t=table)).first()
    except Exception:  # noqa: BLE001 — dbstat is a compile-time option
        return None
    return row[0] if row else None


def estimate(plan: PackPlan) -> dict:
    """Rows per table, and bytes estimated from `dbstat` pro rata."""
    tables, shares = {}, []
    with SessionLocal() as session:
        for table, where in plan.tables:
            n = session.execute(text(
                f"SELECT COUNT(*) FROM {table} WHERE ({where})"
            ).bindparams(**_binds_for(where, plan.binds))).scalar()
            tables[table] = n
            if n:
                total = session.execute(text(
                    f"SELECT COUNT(*) FROM {table}")).scalar()
                size = _table_bytes(session, table)
                shares.append(None if size is None else size * n // total)
    est = None if None in shares else sum(shares)
    return {"subject": plan.subject, "dry_run": True, "tables": tables,
            "estimated_bytes": est, "sessions": plan.cold_traces,
            "shared_sessions": plan.shared_sessions,
            "held_sessions": plan.held_sessions}


def pack_feature(feature_id: int, *, dry_run: bool = False,
                 vacuum: bool = False) -> dict:
    plan = plan_feature(feature_id)
    return estimate(plan) if dry_run else execute(plan, vacuum=vacuum)
