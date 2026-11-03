"""Sweep sessions no live feature owns into a cold package, by explicit scope.

**Scope is always the operator's.** A `SweepSelection` names `--before`,
`--trace` and/or `--feature`; with none of them the sweep is refused, never
read as "everything". Given kinds narrow one another (a session must match
every kind given); the ids within one kind are alternatives. Nothing calls
this on a timer — a recurring sweep is a regin task schedule running the CLI.

**Eligibility is per conversation group.** A trace and the run traces that
collapse onto it (`agent_run_sessions`, first row per run trace) go cold
together or not at all: the conversation must have a `sessions` row, every
row in the group must be ended, not a test and not yet cold, and no owner of
the conversation may be live. A group in scope that fails any of that is
`held` — named in the manifest, untouched. The owner check is repeated under
the write lock, so a session attributed to a live feature mid-pack refuses
the whole commit.

What moves is `pack.SESSION_TABLES`; the `sessions` row stays as the stub.
"""

from __future__ import annotations

import json
import secrets
from dataclasses import dataclass

from sqlmodel import text

from lib.archive.core import KIND_SWEEP, ArchiveRefused
from lib.archive.pack import (
    _IDS, _UNFIT, SESSION_TABLES, PackPlan, _ids_where, estimate, execute,
)
from lib.orm import SessionLocal


class SelectionRequired(ValueError):
    """A sweep with no scope (400 / exit 1); nothing was read or written."""


@dataclass(frozen=True)
class SweepSelection:
    before: str | None = None
    trace_ids: tuple[str, ...] = ()
    feature_ids: tuple[int, ...] = ()

    def is_empty(self) -> bool:
        return not (self.before or self.trace_ids or self.feature_ids)


#: The conversation a trace collapses onto: its first run row's child.
_CANON = (
    "SELECT a.trace_id, a.cli_session_id FROM agent_run_sessions a"
    f" WHERE a.trace_id IN {_IDS}"
    " AND a.id = (SELECT MIN(b.id) FROM agent_run_sessions b"
    "             WHERE b.trace_id = a.trace_id)")

_ALIASES = (
    "SELECT a.cli_session_id, a.trace_id FROM agent_run_sessions a"
    f" WHERE a.cli_session_id IN {_IDS}"
    " AND a.id = (SELECT MIN(b.id) FROM agent_run_sessions b"
    "             WHERE b.trace_id = a.trace_id)")


def _pairs(session, sql: str, ids) -> list[tuple[str, str]]:
    ids = sorted(ids)
    if not ids:
        return []
    return [tuple(r) for r in session.execute(
        text(sql).bindparams(ids=json.dumps(ids))).all()]


def _live_owned(session, canon) -> set[str]:
    from lib.features.archive import _OWNERS  # noqa: PLC0415
    return _ids_where(session, (
        f"WITH {_OWNERS} SELECT DISTINCT o.c FROM owners o"
        " JOIN features f ON f.id = o.feature_id"
        f" WHERE f.archived_at IS NULL AND o.c IN {_IDS}"), canon)


def _feature_members(session, feature_ids) -> set[str]:
    """Canonical traces every archived owner of which is archived."""
    from lib.features.archive import _member_sessions  # noqa: PLC0415
    out: set[str] = set()
    for fid in feature_ids:
        row = session.execute(text(
            "SELECT archived_at FROM features WHERE id = :f"
        ).bindparams(f=fid)).first()
        if row is None:
            raise LookupError(f"no feature {fid}")
        if not row[0]:
            raise ArchiveRefused(f"feature {fid} is not archived — `regin"
                                 f" feature archive {fid}` first")
        out |= set(_member_sessions(session, fid))
    return out


def _by_traces(session, trace_ids) -> set[str]:
    given = set(trace_ids)
    canon = dict(_pairs(session, _CANON, given))
    return {canon.get(t, t) for t in given}


def _by_before(session, before: str, scope: set[str] | None) -> set[str]:
    sql = "SELECT trace_id FROM sessions WHERE last_seen < :before"
    binds: dict = {"before": before}
    if scope is not None:
        sql += f" AND trace_id IN {_IDS}"
        binds["ids"] = json.dumps(sorted(scope))
    old = {r[0] for r in session.execute(text(sql).bindparams(**binds))}
    # An old run trace whose conversation is still recent is out of scope:
    # `before` is judged on the conversation, the unit that goes cold.
    aliases = dict(_pairs(session, _CANON, old))
    return old - set(aliases)


def _intersect(scope: set[str] | None, other: set[str]) -> set[str]:
    return other if scope is None else scope & other


def _scoped(session, sel: SweepSelection) -> set[str]:
    """Canonical traces inside every given kind of the selection."""
    scope: set[str] | None = None
    if sel.trace_ids:
        scope = _by_traces(session, sel.trace_ids)
    if sel.feature_ids:
        scope = _intersect(scope, _feature_members(session, sel.feature_ids))
    if sel.before:
        scope = _by_before(session, sel.before, scope)
    return scope or set()


def _groups(session, canon: set[str]) -> dict[str, set[str]]:
    groups = {c: {c} for c in canon}
    for conversation, alias in _pairs(session, _ALIASES, canon):
        groups[conversation].add(alias)
    return groups


def _eligible(session, canon: set[str]) -> tuple[set[str], list[str]]:
    """`(cold traces, held conversations)` for the scoped conversations."""
    groups = _groups(session, canon)
    unfit = _ids_where(session, _UNFIT, set().union(set(), *groups.values()))
    stubbed = _ids_where(session, "SELECT trace_id FROM sessions"
                                  f" WHERE trace_id IN {_IDS}", canon)
    live = _live_owned(session, canon)
    held = sorted(c for c, g in groups.items()
                  if g & unfit or c not in stubbed or c in live)
    cold = set().union(set(), *(g for c, g in groups.items()
                                if c not in held))
    return cold, held


def _recheck_owners(session, plan: PackPlan) -> None:
    live = _live_owned(session, plan.cold_traces)
    if live:
        raise ArchiveRefused(
            f"session(s) {', '.join(sorted(live)[:10])} gained a live owner"
            " while packing; nothing deleted")


def _subject() -> str:
    from lib.archive.core import now  # noqa: PLC0415
    stamp = now().replace("-", "").replace(":", "")
    return f"sweep:{stamp}{secrets.token_hex(3)}"


def plan_sweep(selection: SweepSelection) -> PackPlan:
    if selection.is_empty():
        raise SelectionRequired(
            "sweep needs a scope: --before, --trace or --feature (an empty"
            " scope is refused, not read as everything)")
    with SessionLocal() as session:
        cold, held = _eligible(session, _scoped(session, selection))
    traces = sorted(cold)
    return PackPlan(kind=KIND_SWEEP, subject=_subject(),
                    tables=SESSION_TABLES,
                    binds={"traces": json.dumps(traces)},
                    cold_traces=traces, held_sessions=held,
                    recheck=_recheck_owners)


def sweep(selection: SweepSelection, *, dry_run: bool = False,
          vacuum: bool = False) -> dict:
    """Pack the selection's eligible sessions, or estimate it (`dry_run`).
    Refuses an eligible set that is empty rather than writing an empty
    package."""
    plan = plan_sweep(selection)
    if dry_run:
        return estimate(plan)
    if not plan.cold_traces:
        raise ArchiveRefused(
            f"no session in scope is eligible ({len(plan.held_sessions)}"
            " held: not ended, a test, already cold, or live-owned)")
    return execute(plan, vacuum=vacuum)
