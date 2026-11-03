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

#: Stages a feature may be archived from: published, or given up on.
#: `spec`/`building` must be abandoned first — archiving never decides that.
_ARCHIVABLE_STAGES = ("shipped", "escaped", "abandoned")
_TERMINAL_TASK = ("done", "failed", "archived")
#: Task statuses `--cascade` may file away: nothing has started executing.
_CASCADABLE_TASK = ("idea", "armed", "queued")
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

    def __init__(self, preview: "ArchivePreview", cascade: bool = False):
        self.preview = preview
        refusing = preview.refusing(cascade)
        named = ", ".join(f"{b['kind']} {b['id']}" for b in refusing)
        hint = ("" if cascade or preview.blockers or preview.stage_blocker
                else " — `--cascade` settles these")
        super().__init__(
            f"feature {preview.feature_id} cannot be archived: {named}{hint}")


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
    #: Must be handled by hand; `--cascade` never touches these.
    blockers: list[dict] = field(default_factory=list)
    #: What `--cascade` settles in the archive's own transaction.
    cascadable: list[dict] = field(default_factory=list)
    #: The stage is not terminal — abandon the feature first.
    stage_blocker: Optional[dict] = None

    def to_dict(self) -> dict:
        return asdict(self)

    def refusing(self, cascade: bool) -> list[dict]:
        """Everything that refuses an archive asked with `cascade`."""
        out = ([self.stage_blocker] if self.stage_blocker else []) + self.blockers
        if not out and not cascade:
            out = list(self.cascadable)
        return out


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
    ids = list(trace_ids)
    from lib.archive.registry import refuse_cold_stub_delete  # noqa: PLC0415
    refuse_cold_stub_delete(ids)
    with SessionLocal() as session:
        hit = protected_among(session, ids)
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


def _stage_blocker(feature_id: int) -> Optional[dict]:
    from lib.features import events  # noqa: PLC0415
    stage = events.stage(feature_id)
    if stage in _ARCHIVABLE_STAGES:
        return None
    return {"kind": "feature", "id": str(feature_id),
            "reason": f"stage is {stage}; abandon it first"}


def _open_sessions(session, members: dict, exclusive: set) -> list[dict]:
    """Unended sessions only this feature (or archived ones) own. A session a
    live feature still shares is neither blocking nor touched."""
    ids = sorted(exclusive)
    if not ids:
        return []
    rows = session.execute(text(
        "SELECT trace_id, status FROM sessions WHERE trace_id IN :ids"
        " ORDER BY trace_id"
    ).bindparams(bindparam("ids", ids, expanding=True))).all()
    return [{"kind": "session", "id": trace,
             "reason": f"session has not ended (status {status or 'unknown'})"}
            for trace, status in rows if status != _ENDED_SESSION]


def _classify_tasks(tasks: list) -> tuple[list[dict], list[dict]]:
    """`(blockers, cascadable)` by task status alone."""
    out, cascadable = [], []
    for tid, status in tasks:
        if status in _TERMINAL_TASK:
            continue
        settles = status in _CASCADABLE_TASK
        (cascadable if settles else out).append({
            "kind": "task", "id": str(tid),
            "reason": f"task is {status}; "
                      + ("--cascade archives it" if settles else "stop it first")})
    return out, cascadable


def _task_blockers(session, feature_id: int
                   ) -> tuple[int, list[dict], list[dict]]:
    """`(task count, blockers, cascadable)` among this feature's tasks."""
    tasks = _q(session, "SELECT id, status FROM agent_tasks"
               " WHERE feature_id = :f ORDER BY id", f=feature_id)
    out, cascadable = _classify_tasks(tasks)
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
    cascadable += [{"kind": "schedule", "id": str(tid),
                    "reason": f"task {tid} has an enabled schedule;"
                              " --cascade disables it"}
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
    return len(tasks), out, cascadable


def _preview(session, feature_id: int) -> ArchivePreview:
    members = _member_sessions(session, feature_id)
    archived = {r[0] for r in _q(
        session, "SELECT id FROM features WHERE archived_at IS NOT NULL")}
    archived.add(feature_id)
    exclusive = {trace for trace, owners in members.items()
                 if all(o in archived for o in owners)}
    task_count, blockers, cascadable = _task_blockers(session, feature_id)
    defects = _q(session, "SELECT id, status FROM defects"
                 " WHERE feature_id = :f ORDER BY id", f=feature_id)
    cascadable += ([{"kind": "defect", "id": str(did),
                     "reason": "defect is still open; --cascade declines it"}
                    for did, status in defects if status == "open"]
                   + _open_sessions(session, members, exclusive))
    return ArchivePreview(feature_id=feature_id, tasks=task_count,
                          defects=len(defects),
                          exclusive_sessions=len(exclusive),
                          shared_sessions=len(members) - len(exclusive),
                          blockers=blockers, cascadable=cascadable,
                          stage_blocker=_stage_blocker(feature_id))


def preview(feature_id: int) -> ArchivePreview:
    """What archiving would hide, and every reason it would be refused."""
    from lib.features import store  # noqa: PLC0415
    store.require(feature_id)
    with SessionLocal() as session:
        return _preview(session, feature_id)


# ── the two verbs ─────────────────────────────────────────────

def _ids(items: list[dict], kind: str) -> list[str]:
    return [b["id"] for b in items if b["kind"] == kind]


def _in(session, sql: str, ids: list, **binds) -> None:
    if ids:
        session.execute(text(sql).bindparams(
            bindparam("ids", ids, expanding=True), **binds))


_SETTLED = ("tasks", "schedules", "defects", "sessions")


def _settle(session, feature_id: int, cascadable: list[dict]) -> dict:
    """Settle every cascadable item inside the caller's transaction.

    Each write leaves its own trace — `archived` task status, a disabled
    schedule, a declined defect with its reason, a `manual` session end —
    the same writes the per-object verbs make, so nothing reads as deleted.
    """
    now = _now()
    tasks = [int(i) for i in _ids(cascadable, "task")]
    schedules = [int(i) for i in _ids(cascadable, "schedule")]
    defects = [int(i) for i in _ids(cascadable, "defect")]
    sessions = _ids(cascadable, "session")
    _in(session, "UPDATE agent_tasks SET status = 'archived', updated_at = :n"
        f" WHERE id IN :ids AND status IN"
        f" ({', '.join(repr(s) for s in _CASCADABLE_TASK)})", tasks, n=now)
    _in(session, "UPDATE agent_task_schedules SET enabled = 0,"
        " updated_at = :n WHERE task_id IN :ids AND enabled = 1",
        schedules, n=now)
    _in(session, "UPDATE defects SET status = 'closed',"
        " triage_state = 'declined', triage_reason = :r, closed_at = :n,"
        " updated_at = :n, activity_seq = activity_seq + 1"
        " WHERE id IN :ids AND status = 'open'", defects,
        r=f"archived with feature #{feature_id}", n=now)
    # Mirrors `api_session_close`: setting `ended_at` is what keeps the
    # sessions upsert from flipping the row back to active on a late span.
    _in(session, "UPDATE sessions SET status = 'ended', ended_reason = 'manual',"
        " ended_at = COALESCE(ended_at, :n) WHERE trace_id IN :ids"
        " AND (status IS NULL OR status <> 'ended')", sessions,
        n=datetime.now().isoformat())
    return {"tasks": len(tasks), "schedules": len(schedules),
            "defects": len(defects), "sessions": len(sessions)}


def archive(feature_id: int, cascade: bool = False) -> dict:
    """Archive the feature, re-checking eligibility under the write lock.

    With `cascade`, the cascadable items are settled and the feature archived
    in one transaction — or, when anything else blocks, nothing is written.
    Idempotent: an archived feature stays archived with its original
    `archived_at` and nothing is cascaded again. Raises `ArchiveBlocked`
    (nothing written) or `FeatureError` for an unknown id.
    """
    from lib.features.store import FeatureError  # noqa: PLC0415
    with SessionLocal() as session:
        try:
            current = _lock(session, feature_id)
        except LookupError:
            raise FeatureError(f"no feature {feature_id}") from None
        if current:
            session.rollback()
            return {**state(feature_id), "cascaded": dict.fromkeys(_SETTLED, 0)}
        found = _preview(session, feature_id)
        refusing = found.refusing(cascade)
        if refusing:
            session.rollback()
            log.read("feature_archive_blocked", feature_id=feature_id,
                     blockers=len(refusing), cascade=cascade)
            raise ArchiveBlocked(found, cascade)
        cascaded = _settle(session, feature_id, found.cascadable)
        session.execute(text(
            "UPDATE features SET archived_at = :at WHERE id = :f"
        ).bindparams(at=_now(), f=feature_id))
        session.commit()
    if found.cascadable:
        log.write("feature_archive_cascaded", feature_id=feature_id,
                  **cascaded)
    log.write("feature_archived", feature_id=feature_id, tasks=found.tasks,
              defects=found.defects, sessions=found.exclusive_sessions)
    return {**state(feature_id), "cascaded": cascaded}


def unarchive(feature_id: int) -> dict:
    """Return the feature to the working set. Idempotent.

    A cascade is not undone: abandoning work is the decision, archiving only
    filed it, so unarchiving restores visibility and nothing else. A cold
    feature's package is restored first; when that is refused, `archived_at`
    is left as it was.
    """
    from lib.archive.registry import cold_package_for_feature  # noqa: PLC0415
    from lib.features.store import FeatureError  # noqa: PLC0415
    package_id = cold_package_for_feature(feature_id)
    if package_id is not None:
        from lib.archive.restore import restore  # noqa: PLC0415
        restore(package_id)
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
