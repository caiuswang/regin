"""Persist DriftFinding rows into `payload_schema_drift` via upsert.

Kept separate from `payload_validation.py` so pure-validation code has
no DB dependency (used by tests, the bootstrap CLI, etc.). The hook
handler calls `record_findings()` on the hot path; it must never raise.
"""

from __future__ import annotations

import hashlib
import json
from typing import Iterable

from sqlalchemy import text as sa_text

from lib.notifications.notify import notify_counts_changed
from lib.orm import SessionLocal
from lib.activity_log import get_activity_logger
from lib.trace.payload_validation import (
    DriftFinding, finding_still_applies, snake_field_path,
)

log = get_activity_logger("trace_ingest")


def _sha256(payload: dict) -> str:
    raw = json.dumps(payload, sort_keys=True, default=str, ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


_UPSERT_SQL = sa_text("""
    INSERT INTO payload_schema_drift (
        agent, subject_kind, tool_name, drift_kind, field_path, expected, sample_value,
        sample_payload_sha, claude_version
    )
    VALUES (
        :agent, :subject_kind, :tool_name, :drift_kind, :field_path, :expected, :sample_value,
        :sample_payload_sha, :claude_version
    )
    ON CONFLICT(agent, subject_kind, tool_name, drift_kind, field_path, claude_version) DO UPDATE SET
        last_seen        = datetime('now'),
        occurrence_count = occurrence_count + 1
""")


def _client_version_for(agent: str) -> str | None:
    """Per-provider CLI version for the drift fingerprint. Dispatches to the
    provider adapter's `client_version()` so a new provider's version probe is
    just an override — no vendor `if` here. (The `claude_version` column keeps
    its legacy name but holds whichever provider's version applies.) Today only
    Claude's probe is wired; others return None until theirs lands."""
    from lib.providers import build_provider, is_provider_id
    if not is_provider_id(agent):
        return None
    return build_provider(agent).client_version()


_BUMP_VERSIONLESS_SQL = sa_text("""
    UPDATE payload_schema_drift
    SET last_seen = datetime('now'), occurrence_count = occurrence_count + 1
    WHERE agent = :agent AND subject_kind = :subject_kind AND tool_name = :tool_name
      AND drift_kind = :drift_kind AND field_path = :field_path
      AND claude_version IS NULL
""")


def _bump_or_insert_versionless(session, params: dict) -> None:
    """SQLite treats every NULL as distinct inside a UNIQUE constraint, so a
    provider with no version probe never hits the upsert's ON CONFLICT and
    got a fresh row per occurrence."""
    if session.execute(_BUMP_VERSIONLESS_SQL, params).rowcount == 0:
        session.execute(_UPSERT_SQL, params)


def pending_drift_count() -> int:
    """Findings awaiting a human decision — the nav badge number."""
    with SessionLocal() as session:
        return session.execute(sa_text(
            "SELECT COUNT(*) FROM payload_schema_drift WHERE status = 'pending'"
        )).scalar() or 0


def record_findings(findings: Iterable[DriftFinding], payload: dict) -> int:
    """Insert or bump each finding. Returns rows written. Never raises."""
    items = list(findings)
    if not items:
        return 0
    sha = _sha256(payload)
    written = 0
    try:
        with SessionLocal() as session:
            for f in items:
                params = {
                    "agent": f.agent,
                    "subject_kind": f.subject_kind,
                    "tool_name": f.tool_name,
                    "drift_kind": f.drift_kind,
                    "field_path": f.field_path,
                    "expected": f.expected,
                    "sample_value": f.actual_sample,
                    "sample_payload_sha": sha,
                    "claude_version": _client_version_for(f.agent),
                }
                if params["claude_version"] is None:
                    _bump_or_insert_versionless(session, params)
                else:
                    session.execute(_UPSERT_SQL, params)
                written += 1
            session.commit()
    except Exception:
        return 0
    if written:
        notify_counts_changed()
    return written


_PENDING_SQL = sa_text("""
    SELECT id, agent, subject_kind, tool_name, drift_kind, field_path,
           sample_value, claude_version, occurrence_count
    FROM payload_schema_drift WHERE status = 'pending'
""")


def _fold_alias_spellings(session, rows: list[dict]) -> int:
    """Rewrite camelCase paths to their snake spelling; when the snake row
    already exists the camel row is the same observation counted twice and
    is dropped."""
    folded = 0
    for row in rows:
        snake = snake_field_path(row["field_path"])
        if snake == row["field_path"]:
            continue
        twin = session.execute(sa_text("""
            SELECT id FROM payload_schema_drift
            WHERE agent = :agent AND subject_kind = :subject_kind
              AND tool_name = :tool_name AND drift_kind = :drift_kind
              AND field_path = :snake AND claude_version IS :claude_version
        """), {**row, "snake": snake}).scalar()
        if twin is None:
            session.execute(sa_text(
                "UPDATE payload_schema_drift SET field_path = :snake WHERE id = :id"
            ), {"snake": snake, "id": row["id"]})
        else:
            session.execute(sa_text(
                "DELETE FROM payload_schema_drift WHERE id = :id"), {"id": row["id"]})
            row["folded"] = True
        row["field_path"] = snake
        folded += 1
    return folded


def _fold_versionless_duplicates(session, rows: list[dict]) -> int:
    """Merge the per-occurrence rows `_bump_or_insert_versionless` now
    prevents into the oldest row of each key, summing their counts."""
    keeper: dict[tuple, dict] = {}
    folded = 0
    for row in sorted(rows, key=lambda r: r["id"]):
        if row.get("folded") or row["claude_version"] is not None:
            continue
        key = (row["agent"], row["subject_kind"], row["tool_name"],
               row["drift_kind"], row["field_path"])
        first = keeper.setdefault(key, row)
        if first is row:
            continue
        session.execute(sa_text("""
            UPDATE payload_schema_drift
            SET occurrence_count = occurrence_count + :n,
                last_seen = max(last_seen, (SELECT last_seen FROM payload_schema_drift WHERE id = :dup)),
                first_seen = min(first_seen, (SELECT first_seen FROM payload_schema_drift WHERE id = :dup))
            WHERE id = :keep
        """), {"n": row["occurrence_count"], "dup": row["id"], "keep": first["id"]})
        session.execute(sa_text(
            "DELETE FROM payload_schema_drift WHERE id = :id"), {"id": row["id"]})
        row["folded"] = True
        folded += 1
    return folded


def reconcile_pending() -> dict[str, int]:
    """Close every pending finding the current schemas already cover.

    Pending rows otherwise outlive the schema edit that answers them: a
    field added to the baseline (or ratified on one version's row) leaves
    the same field's rows for every other version waiting forever, and the
    nav badge stops meaning anything. Covered rows become `ratified` — the
    schema has absorbed them, whoever made the edit."""
    with SessionLocal() as session:
        rows = [dict(r) for r in session.execute(_PENDING_SQL).mappings().all()]
        folded = _fold_alias_spellings(session, rows)
        folded += _fold_versionless_duplicates(session, rows)
        covered = [
            r["id"] for r in rows
            if not r.get("folded") and not finding_still_applies(
                r["agent"], r["tool_name"], r["subject_kind"], r["drift_kind"],
                r["field_path"], r["sample_value"])
        ]
        for drift_id in covered:
            session.execute(sa_text(
                "UPDATE payload_schema_drift SET status = 'ratified' WHERE id = :id"
            ), {"id": drift_id})
        session.commit()
    result = {"checked": len(rows), "folded": folded, "ratified": len(covered),
              "pending": len(rows) - len(covered) - sum(1 for r in rows if r.get("folded"))}
    log.write("schema_drift_reconciled", **result)
    if folded or covered:
        notify_counts_changed()
    return result
