"""Feature archiving: hide finished work from the default working set, in place.

`features.archived_at` is the only stored archive state. A task or a defect is
archived because its `feature_id` names an archived feature; a session is
archived when every owner it has — declared `session_features` rows merged with
the run lane, on the canonical trace — is archived. A session nobody owns, or
one with a single live owner, stays live: archiving one feature never hides
work another feature still counts.

Nothing is copied, moved or deleted. Unarchiving clears one column, so every
id, status, attribution and byte is exactly what it was.

**Check and write are one transaction.** Both the archive and every guarded
writer take the write lock *before* reading the archive state (`_lock`), so a
task launch or an attribution racing an archive serialises behind it and
re-reads the outcome — on SQLite the lock is the database's, on MySQL the
feature row's. A preview is advice; the commit re-runs the same rules.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Iterable, Optional

from sqlalchemy import bindparam
from sqlmodel import text

from lib.activity_log import get_activity_logger
from lib.features.attribution import LANE
from lib.orm import SessionLocal

log = get_activity_logger("defects")

HIDE = "hide"
ONLY = "only"
SHOW = "show"
ARCHIVE_FILTERS: tuple[str, ...] = (HIDE, ONLY, SHOW)

#: Stages a feature may be archived from: it has been published. `abandoned`
#: is not one — the spec names an unpublished feature as a blocker.
_ARCHIVABLE_STAGES = ("shipped", "escaped")
_TERMINAL_TASK = ("done", "failed", "archived")
_OPEN_RUN = ("armed", "starting", "running")
_ENDED_SESSION = "ended"


class ArchiveFilterRejected(ValueError):
    """An `archive=` value that is not hide, only or show."""

    field = "archive"


class FeatureArchived(RuntimeError):
    """A write against an archived feature, or against what it owns.

    A `RuntimeError` rather than a `ValueError` on purpose: the stores' own
    `ValueError` families map to 400, and this is a state conflict (409) that
    `web/app.py` maps once for every route.
    """

    def __init__(self, feature_id: int, what: str = "this"):
        self.feature_id = feature_id
        super().__init__(
            f"feature {feature_id} is archived — `regin feature unarchive "
            f"{feature_id}` before changing {what}")


class ArchiveBlocked(RuntimeError):
    """The eligibility rules refused; nothing was written."""

    def __init__(self, preview: "ArchivePreview"):
        self.preview = preview
        named = ", ".join(f"{b['kind']} {b['id']}" for b in preview.blockers)
        super().__init__(
            f"feature {preview.feature_id} cannot be archived: {named}")


class ProtectedByArchive(RuntimeError):
    """A destructive operation would remove data an archived feature owns."""

    def __init__(self, trace_ids: Iterable[str], verb: str = "delete"):
        self.trace_ids = sorted(set(trace_ids))
        shown = ", ".join(self.trace_ids[:10])
        more = len(self.trace_ids) - 10
        super().__init__(
            f"refusing to {verb}: {len(self.trace_ids)} session(s) belong to an "
            f"archived feature ({shown}{f', +{more} more' if more > 0 else ''})"
            " — unarchive the feature first")


@dataclass
class ArchivePreview:
    feature_id: int
    tasks: int = 0
    defects: int = 0
    exclusive_sessions: int = 0
    shared_sessions: int = 0
    blockers: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


def parse_filter(raw: Optional[str], default: str = HIDE) -> str:
    """`archive=` off a request. Absent is `default`; anything else is a 400."""
    value = (raw or "").strip().lower()
    if not value:
        return default
    if value not in ARCHIVE_FILTERS:
        raise ArchiveFilterRejected(
            f"unknown archive: {value} (expected hide, only or show)")
    return value


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ── derived archive state, as SQL ─────────────────────────────

#: Every `(canonical trace, feature)` ownership pair: declared rows ∪ the lane.
_OWNERS = (f"{LANE}, owners AS ("
           " SELECT trace_id AS c, feature_id FROM session_features"
           " UNION SELECT trace_id AS c, feature_id FROM lane)")

#: Canonical traces whose owners are all archived (and of which there is one).
_ARCHIVED_CANON = (
    "SELECT DISTINCT o.c FROM owners o"
    " WHERE o.feature_id IN (SELECT id FROM features"
    "                        WHERE archived_at IS NOT NULL)"
    " AND o.c NOT IN (SELECT o2.c FROM owners o2"
    "                 JOIN features f ON f.id = o2.feature_id"
    "                 WHERE f.archived_at IS NULL)")

#: Canonical traces with at least one archived owner — what prune protects.
_TOUCHED_CANON = (
    "SELECT DISTINCT o.c FROM owners o"
    " WHERE o.feature_id IN (SELECT id FROM features"
    "                        WHERE archived_at IS NOT NULL)")


def _with_aliases(canon_sql: str) -> str:
    """`canon_sql`'s traces plus every run trace that collapses onto one."""
    return (f"WITH {_OWNERS}, canon AS ({canon_sql})"
            " SELECT c AS trace_id FROM canon"
            " UNION SELECT a.trace_id FROM agent_run_sessions a"
            " WHERE a.cli_session_id IN (SELECT c FROM canon)"
            " AND a.id = (SELECT MIN(b.id) FROM agent_run_sessions b"
            "             WHERE b.trace_id = a.trace_id)")


def archived_traces_sql() -> str:
    """Every session trace id (both alias halves) whose archive state is
    `archived`. Bind-free, so it nests in any statement."""
    return _with_aliases(_ARCHIVED_CANON)


def protected_traces_sql() -> str:
    """Every trace id at least one archived feature owns — never pruned."""
    return _with_aliases(_TOUCHED_CANON)


def archived_trace_ids(conn_or_session) -> list[str]:
    """`archived_traces_sql()` evaluated once, for a caller that filters
    several statements by it."""
    return [r[0] for r in conn_or_session.execute(
        text(archived_traces_sql())).all()]


def session_clause(column, mode: str, archived_ids: Optional[list[str]] = None):
    """`mode` as a SQLAlchemy predicate on a sessions `trace_id` column.

    With `archived_ids` (from `archived_trace_ids`) the set is bound as one
    JSON parameter instead of re-deriving the owners CTE inside every
    statement; an empty set then adds no predicate at all under `hide`.
    """
    if mode == SHOW:
        return None
    from sqlalchemy import column as sa_column, false  # noqa: PLC0415
    if archived_ids is None:
        archived = text(archived_traces_sql()).columns(sa_column("trace_id"))
    elif not archived_ids:
        return false() if mode == ONLY else None
    else:
        # json_each, not an expanding IN list: one bound parameter however
        # many sessions are archived, so SQLITE_MAX_VARIABLE_NUMBER never caps it.
        archived = text("SELECT value FROM json_each(:archived_ids)").bindparams(
            archived_ids=json.dumps(archived_ids)).columns(sa_column("value"))
    return column.in_(archived) if mode == ONLY else column.notin_(archived)


def feature_clause(column, mode: str):
    """`mode` as a predicate on a `features.archived_at`-valued column. A NULL
    from an outer join (no feature) reads live, which is what it is."""
    if mode == SHOW:
        return None
    return column.is_not(None) if mode == ONLY else column.is_(None)


def feature_sql(column: str, mode: str) -> Optional[str]:
    """`feature_clause` for hand-written SQL."""
    if mode == SHOW:
        return None
    return f"{column} IS {'NOT ' if mode == ONLY else ''}NULL"


def owned_clause(feature_id_column, mode: str):
    """`mode` for a row archived through a nullable `feature_id`."""
    if mode == SHOW:
        return None
    from sqlmodel import select  # noqa: PLC0415
    from lib.orm.models.features import Feature  # noqa: PLC0415
    archived_ids = select(Feature.id).where(Feature.archived_at.is_not(None))
    if mode == ONLY:
        return feature_id_column.in_(archived_ids)
    return feature_id_column.is_(None) | feature_id_column.notin_(archived_ids)


def protected_among(conn_or_session, trace_ids: Iterable[str]) -> list[str]:
    """The ids in `trace_ids` an archived feature owns."""
    ids = [t for t in dict.fromkeys(trace_ids) if t]
    if not ids:
        return []
    stmt = text(f"SELECT trace_id FROM ({protected_traces_sql()})"
                " WHERE trace_id IN :ids").bindparams(
                    bindparam("ids", ids, expanding=True))
    return sorted(r[0] for r in conn_or_session.execute(stmt).all())


def archived_session_owner(trace_id: str) -> Optional[int]:
    """An archived owner of `trace_id` when the session itself is archived
    (every owner archived), else None."""
    if not trace_id:
        return None
    with SessionLocal() as session:
        hit = session.execute(text(
            f"SELECT 1 FROM ({archived_traces_sql()}) WHERE trace_id = :t"
        ).bindparams(t=trace_id)).first()
        if hit is None:
            return None
        from lib.features.attribution import canonical_trace  # noqa: PLC0415
        row = session.execute(text(
            f"WITH {_OWNERS} SELECT MIN(feature_id) FROM owners WHERE c = :c"
        ).bindparams(c=canonical_trace(trace_id))).first()
    return row[0] if row else None


def refuse_archived_session(trace_id: str) -> None:
    """Refuse new execution on a session whose every owner is archived."""
    owner = archived_session_owner(trace_id)
    if owner is not None:
        raise FeatureArchived(owner, "this session")


def refuse_protected(trace_ids: Iterable[str], verb: str = "delete") -> None:
    with SessionLocal() as session:
        hit = protected_among(session, trace_ids)
    if hit:
        log.read("archive_protected_refusal", verb=verb, sessions=len(hit))
        raise ProtectedByArchive(hit, verb)


# ── reading one feature's state ───────────────────────────────

def archived_ids(feature_ids: Iterable[int]) -> set[int]:
    ids = sorted({f for f in feature_ids if f is not None})
    if not ids:
        return set()
    with SessionLocal() as session:
        rows = session.execute(text(
            "SELECT id FROM features WHERE id IN :ids"
            " AND archived_at IS NOT NULL").bindparams(
                bindparam("ids", ids, expanding=True))).all()
    return {r[0] for r in rows}


def state(feature_id: int) -> dict:
    from lib.features import store  # noqa: PLC0415
    row = store.require(feature_id)
    return {"feature_id": feature_id,
            "state": "archived" if row.archived_at else "live",
            "archived_at": row.archived_at}


def _lock(session, feature_id: int) -> Optional[str]:
    """Take the write lock, then read the archive state under it.

    The no-op UPDATE is the lock: it opens the write transaction before the
    read, so nothing can commit between this check and the caller's write.
    Returns the `archived_at` value; raises `LookupError` for an unknown id.
    """
    session.execute(text(
        "UPDATE features SET archived_at = archived_at WHERE id = :f"
    ).bindparams(f=feature_id))
    row = session.execute(text(
        "SELECT id, archived_at FROM features WHERE id = :f"
    ).bindparams(f=feature_id)).first()
    if row is None:
        raise LookupError(feature_id)
    return row[1]


def require_live(session, feature_id: Optional[int], what: str = "it") -> None:
    """Refuse a write that would touch an archived feature. Call it first in
    the writer's own transaction, before any other statement."""
    if feature_id is None:
        return
    try:
        archived_at = _lock(session, feature_id)
    except LookupError:
        return
    if archived_at:
        log.read("archive_write_refused", feature_id=feature_id, what=what)
        raise FeatureArchived(feature_id, what)


def require_live_task(session, task_id: Optional[int],
                      what: str = "this task") -> None:
    """`require_live` for the feature that holds `task_id`, if any."""
    if task_id is None:
        return
    require_live(session, _owner_under_lock(session, "agent_tasks", task_id),
                 what)


def require_live_defect(session, defect_id: Optional[int],
                        what: str = "its defects") -> None:
    """`require_live` for the feature a defect is attributed to, if any."""
    if defect_id is None:
        return
    require_live(session, _owner_under_lock(session, "defects", defect_id),
                 what)


def _owner_under_lock(session, table: str, row_id: int) -> Optional[int]:
    """The row's `feature_id`, read after a no-op write on the row so a
    concurrent re-homing cannot slip between this read and the caller's
    write."""
    session.execute(text(
        f"UPDATE {table} SET feature_id = feature_id WHERE id = :i"
    ).bindparams(i=row_id))
    row = session.execute(text(
        f"SELECT feature_id FROM {table} WHERE id = :i"
    ).bindparams(i=row_id)).first()
    return row[0] if row else None


def check_live(feature_id: Optional[int], what: str = "it") -> None:
    """`require_live` in a transaction of its own, for a writer whose
    statements run in nested sessions it does not control."""
    with SessionLocal() as session:
        require_live(session, feature_id, what)
        session.rollback()


# ── eligibility ───────────────────────────────────────────────

def _q(session, sql: str, **binds) -> list:
    return list(session.execute(text(sql).bindparams(**binds)).all())


def _member_sessions(session, feature_id: int) -> dict[str, list[int]]:
    """`{canonical trace: [every owner feature]}` for this feature's sessions."""
    rows = _q(session,
              f"WITH {_OWNERS} SELECT o.c, o.feature_id FROM owners o"
              " WHERE o.c IN (SELECT c FROM owners WHERE feature_id = :f)",
              f=feature_id)
    out: dict[str, list[int]] = {}
    for trace, owner in rows:
        out.setdefault(trace, []).append(owner)
    return out


def _feature_blockers(feature_id: int) -> list[dict]:
    from lib.features import events  # noqa: PLC0415
    stage = events.stage(feature_id)
    if stage in _ARCHIVABLE_STAGES:
        return []
    return [{"kind": "feature", "id": str(feature_id),
             "reason": f"stage is {stage}; only a shipped feature archives"}]


def _session_blockers(session, members: dict) -> list[dict]:
    if not members:
        return []
    rows = session.execute(text(
        "SELECT trace_id, status FROM sessions WHERE trace_id IN :ids"
    ).bindparams(bindparam("ids", sorted(members), expanding=True))).all()
    return [{"kind": "session", "id": trace,
             "reason": f"session has not ended (status {status or 'unknown'})"}
            for trace, status in rows if status != _ENDED_SESSION]


def _task_blockers(session, feature_id: int) -> tuple[int, list[dict]]:
    tasks = _q(session, "SELECT id, status FROM agent_tasks"
               " WHERE feature_id = :f ORDER BY id", f=feature_id)
    out = [{"kind": "task", "id": str(tid),
            "reason": f"task is {status}, not done/failed/archived"}
           for tid, status in tasks if status not in _TERMINAL_TASK]
    runs = _q(session,
              "SELECT r.id, r.task_id, r.status FROM agent_task_runs r"
              " JOIN agent_tasks t ON t.id = r.task_id"
              " WHERE t.feature_id = :f AND r.status IN"
              f" ({', '.join(repr(s) for s in _OPEN_RUN)}) ORDER BY r.id",
              f=feature_id)
    out += [{"kind": "run", "id": str(rid), "task_id": tid,
             "reason": f"run of task {tid} is {status}"}
            for rid, tid, status in runs]
    schedules = _q(session,
                   "SELECT s.task_id FROM agent_task_schedules s"
                   " JOIN agent_tasks t ON t.id = s.task_id"
                   " WHERE t.feature_id = :f AND s.enabled = 1"
                   " ORDER BY s.task_id", f=feature_id)
    out += [{"kind": "schedule", "id": str(tid),
             "reason": f"task {tid} has an enabled schedule"}
            for (tid,) in schedules]
    deps = _q(session,
              "SELECT d.task_id, d.depends_on_id FROM agent_task_deps d"
              " JOIN agent_tasks up ON up.id = d.depends_on_id"
              " JOIN agent_tasks down ON down.id = d.task_id"
              " LEFT JOIN features df ON df.id = down.feature_id"
              " WHERE up.feature_id = :f"
              " AND COALESCE(down.feature_id, -1) <> :f"
              " AND df.archived_at IS NULL"
              f" AND down.status NOT IN"
              f" ({', '.join(repr(s) for s in _TERMINAL_TASK)})"
              " ORDER BY d.task_id", f=feature_id)
    out += [{"kind": "dependency", "id": str(down),
             "reason": f"live task {down} depends on task {up}"}
            for down, up in deps]
    return len(tasks), out


def _preview(session, feature_id: int) -> ArchivePreview:
    members = _member_sessions(session, feature_id)
    archived = {r[0] for r in _q(
        session, "SELECT id FROM features WHERE archived_at IS NOT NULL")}
    archived.add(feature_id)
    exclusive = sum(1 for owners in members.values()
                    if all(o in archived for o in owners))
    task_count, task_blockers = _task_blockers(session, feature_id)
    defects = _q(session, "SELECT id, status FROM defects"
                 " WHERE feature_id = :f ORDER BY id", f=feature_id)
    blockers = (_feature_blockers(feature_id)
                + [{"kind": "defect", "id": str(did),
                    "reason": "defect is still open"}
                   for did, status in defects if status == "open"]
                + _session_blockers(session, members)
                + task_blockers)
    return ArchivePreview(feature_id=feature_id, tasks=task_count,
                          defects=len(defects),
                          exclusive_sessions=exclusive,
                          shared_sessions=len(members) - exclusive,
                          blockers=blockers)


def preview(feature_id: int) -> ArchivePreview:
    """What archiving would hide, and every reason it would be refused."""
    from lib.features import store  # noqa: PLC0415
    store.require(feature_id)
    with SessionLocal() as session:
        return _preview(session, feature_id)


# ── the two verbs ─────────────────────────────────────────────

def archive(feature_id: int) -> dict:
    """Archive the feature, re-checking eligibility under the write lock.

    Idempotent: an archived feature stays archived with its original
    `archived_at`. Raises `ArchiveBlocked` (nothing written) or
    `FeatureError` for an unknown id.
    """
    from lib.features.store import FeatureError  # noqa: PLC0415
    with SessionLocal() as session:
        try:
            current = _lock(session, feature_id)
        except LookupError:
            raise FeatureError(f"no feature {feature_id}") from None
        if current:
            session.rollback()
            return state(feature_id)
        found = _preview(session, feature_id)
        if found.blockers:
            session.rollback()
            log.read("feature_archive_blocked", feature_id=feature_id,
                     blockers=len(found.blockers))
            raise ArchiveBlocked(found)
        session.execute(text(
            "UPDATE features SET archived_at = :at WHERE id = :f"
        ).bindparams(at=_now(), f=feature_id))
        session.commit()
    log.write("feature_archived", feature_id=feature_id, tasks=found.tasks,
              defects=found.defects, sessions=found.exclusive_sessions)
    return state(feature_id)


def unarchive(feature_id: int) -> dict:
    """Return the feature to the working set. Idempotent."""
    from lib.features.store import FeatureError  # noqa: PLC0415
    with SessionLocal() as session:
        try:
            current = _lock(session, feature_id)
        except LookupError:
            raise FeatureError(f"no feature {feature_id}") from None
        if not current:
            session.rollback()
            return state(feature_id)
        session.execute(text(
            "UPDATE features SET archived_at = NULL WHERE id = :f"
        ).bindparams(f=feature_id))
        session.commit()
    log.write("feature_unarchived", feature_id=feature_id)
    return state(feature_id)
