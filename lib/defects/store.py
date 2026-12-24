"""The writer and reader of `defects`.

Every write lands here so the rules that make the count trustworthy hold
whichever caller did the write: recording an already-open defect is idempotent
rather than a second row, closing demands the answer to *what check would have
caught this*, attribution stays late-binding so a defect can wait unattributed
instead of being guessed onto the wrong feature, and the round only ever moves
through `reopen` — a declared act, never a re-typed string.

`feature_id` names **the feature that caused the bug**, which is not
necessarily the one the reporting session was working on. Nothing here
propagates a session's declared feature onto a defect, and `reported_by_trace`
carries the invariant in its own name: it records who reported it, never who
caused it.
"""

from __future__ import annotations

import json
import re
from contextlib import nullcontext
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Iterable, Optional

from sqlmodel import select

from lib.activity_log import get_activity_logger
from lib.defects import query as defect_query
from lib.orm import SessionLocal
from lib.pipeline import live  # noqa: F401  (registers the `pipeline` frames on commit)
from lib.orm.models.defects import (
    STATUS_CLOSED, STATUS_OPEN, SYMPTOM_MAX, TRIAGE_DECLINED, TRIAGE_SNOOZED,
    Defect, DefectAttachment,
)
from lib.tasks.query import like_pattern
from lib.utils.pagination import (
    DEFAULT_PAGE_SIZE, Page, paginate_query_stmt,
)
from lib.workspaces import scope as ws_scope

log = get_activity_logger("defects")

_WHITESPACE = re.compile(r"\s+")
_DRAFT_IMAGE = re.compile(r"\n?!\[[^\]]*\]\(image:(\d+)\)\n?")

#: What `record` did, so a caller can say so. An agent that retries a failed
#: command must not read a silent no-op as a successful open.
OPENED = "opened"
DEDUPED = "deduped"


class DefectError(ValueError):
    """A write that would leave the ledger untrustworthy.

    `remedy` is set when the sentence names another verb as the way out, so a
    surface can offer that verb as a control instead of making the operator
    re-type the CLI command the sentence quotes. `args` always carries the
    `defect_id` the remedy acts on, which is not always the refused one.
    """

    def __init__(self, message: str, *, remedy: Optional[dict] = None):
        super().__init__(message)
        self.remedy = remedy


def remedy(verb: str, defect_id: int, **args) -> dict:
    return {"verb": verb, "args": {"defect_id": defect_id, **args}}


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def symptom_key(symptom: str) -> str:
    """The dedup axis: case- and whitespace-insensitive, so the same complaint
    typed twice matches while the reporter's own wording is stored verbatim."""
    return _WHITESPACE.sub(" ", symptom).strip().lower()


def _report_key(symptom: str, draft_image_indices: Iterable[int]) -> str:
    indices = {str(idx) for idx in draft_image_indices}
    text = _DRAFT_IMAGE.sub(
        lambda match: "" if match[1] in indices else match[0], symptom)
    return symptom_key(text) or symptom_key(symptom)


def _check_symptom(symptom: str) -> None:
    if len(symptom.strip()) > SYMPTOM_MAX:
        raise DefectError(
            f"a symptom is at most {SYMPTOM_MAX} characters; this one is "
            f"{len(symptom.strip())}")


def _touch(row: Defect) -> None:
    """Mark that something happened to this row.

    Two writes, because they answer two questions: `updated_at` is what a
    reader sorts and renders, and `activity_seq` is what the triage queue
    compares a snooze watermark against. The timestamp cannot do the second
    job — it has second resolution, so two writes inside one second look like
    none, and a snoozed defect would stay snoozed through a merge.

    Every verb in this module calls this instead of setting `updated_at`
    itself, so a verb added later cannot forget half of it.
    """
    row.updated_at = _now()
    row.activity_seq = (row.activity_seq or 0) + 1


def _get(session, defect_id: int) -> Defect:
    row = session.get(Defect, defect_id)
    if row is None:
        raise DefectError(f"no defect {defect_id}")
    return row


def get(defect_id: int) -> Defect:
    with SessionLocal() as session:
        return _get(session, defect_id)


def _existing(session, feature_id: int, key: str) -> Optional[Defect]:
    return session.exec(
        select(Defect).where(Defect.feature_id == feature_id,
                             Defect.symptom_key == key)).first()


def _existing_in_session(session, trace_id: str,
                         key: str) -> Optional[Defect]:
    """The unattributed twin of `_existing`, matching the partial unique index.

    Scoped to one trace on purpose: across two traces the same wording really
    is two independent reports, and collapsing them would lose a real count.
    """
    return session.exec(
        select(Defect).where(Defect.feature_id.is_(None),
                             Defect.reported_by_trace == trace_id,
                             Defect.symptom_key == key)).first()


def _paths(row: Defect) -> list[str]:
    return json.loads(row.suspect_paths_json) if row.suspect_paths_json else []


def _union_paths(row: Defect, extra: Iterable[str]) -> Optional[str]:
    merged = _paths(row) + [p for p in extra if p not in _paths(row)]
    return json.dumps(merged) if merged else None


def _archive():
    from lib.features import archive  # noqa: PLC0415  (features imports defects)
    return archive


def _require_live_defect(session, defect_id: int) -> None:
    """Refuse a write to a defect its archived feature owns."""
    _archive().require_live_defect(session, defect_id)


def _require_feature(feature_id: Optional[int]) -> None:
    """Refuse a feature that does not exist, rather than letting the foreign
    key surface as a 500.

    The padding and blank-string normalisation this replaced existed because
    the key was a free string — `' CAI-206'` was a second feature nobody could
    spell. An integer has no spelling to normalize, but it can still name
    nothing, and that is the one check left worth making at the writer.
    """
    if feature_id is None:
        return
    from lib.orm.models.features import Feature  # noqa: PLC0415

    with SessionLocal() as session:
        if session.get(Feature, feature_id) is None:
            raise DefectError(f"no feature {feature_id}")


def _bind_blame(row: Defect) -> None:
    """Point the defect at the feature's current last event, once per blame.

    No fetch, no failure mode, no gap to count: the event is a local row that
    already exists. Its predecessor asked a tracker for a state word, so a
    network blip decided whether an escape was countable — which is why the
    old column had two gap counters and this one has none.
    """
    if row.feature_id is None or row.blamed_event_id is not None:
        return
    from lib.defects import escapes  # noqa: PLC0415  (circular at import time)
    row.blamed_event_id = escapes.blame_pointer(row.feature_id)


@dataclass(frozen=True)
class Recorded:
    """A defect plus what actually happened to it."""

    defect: Defect
    outcome: str

    @property
    def deduped(self) -> bool:
        return self.outcome == DEDUPED


def record_reporting(symptom: str, *, feature_id: Optional[int] = None,
                     session_id: Optional[str] = None,
                     suspect_paths: Iterable[str] = (), session=None,
                     draft_image_indices: Iterable[int] = ()) -> Recorded:
    """Open a defect, or report the one already tracking this symptom.

    Dedup runs on whichever axis the row has: `(feature_id, symptom_key)` when
    attributed, `(reported_by_trace, symptom_key)` when not. A row with neither has
    nothing to collide with and is always distinct — that is a real record, not
    a defect in the record-keeping.

    A hit on a *closed* row refuses and points at `reopen`. Re-reporting a
    fixed bug is the definition of a walked-back completion, but auto-reopening
    would let the rework metric increment from a re-typed string.
    """
    if not symptom.strip():
        raise DefectError("a defect needs a symptom")
    _check_symptom(symptom)
    _require_feature(feature_id)
    draft_image_indices = tuple(draft_image_indices)
    key = _report_key(symptom, draft_image_indices)
    paths = list(suspect_paths)
    own_session = session is None
    with SessionLocal() if own_session else nullcontext(session) as session:
        _archive().require_live(session, feature_id, "its defects")
        found = None
        if feature_id is not None:
            found = _existing(session, feature_id, key)
            if found is None and key != symptom_key(symptom):
                found = _existing(session, feature_id, symptom_key(symptom))
        elif session_id:
            found = _existing_in_session(session, session_id, key)
        if found is not None:
            return Recorded(_dedup_hit(session, found, paths, commit=own_session), DEDUPED)
        row = Defect(
            feature_id=feature_id, symptom=symptom.strip(), symptom_key=key,
            attachment_high_water=max(draft_image_indices, default=0),
            reported_by_trace=session_id, opened_at=_now(), updated_at=_now(),
            suspect_paths_json=json.dumps(paths) if paths else None)
        _bind_blame(row)
        session.add(row)
        if own_session:
            session.commit()
        else:
            session.flush()
        session.refresh(row)
        log.write("defect_opened", defect_id=row.id, feature_id=feature_id,
                  blamed_event_id=row.blamed_event_id)
        return Recorded(row, OPENED)


def _dedup_hit(session, found: Defect, paths: list[str], *, commit=True) -> Defect:
    if found.status == STATUS_CLOSED:
        raise DefectError(
            f"#{found.id} reports this symptom and was closed — "
            f"`regin defects reopen {found.id}` if it is back. Re-reporting "
            "must not move the round by itself.",
            remedy=remedy("reopen", found.id))
    found.suspect_paths_json = _union_paths(found, paths)
    _touch(found)
    session.add(found)
    if commit:
        session.commit()
    else:
        session.flush()
    session.refresh(found)
    log.read("defect_deduped", defect_id=found.id,
             feature_id=found.feature_id)
    return found


def record(symptom: str, *, feature_id: Optional[int] = None,
           session_id: Optional[str] = None,
           suspect_paths: Iterable[str] = ()) -> Defect:
    """`record_reporting`, for callers that do not need the outcome."""
    return record_reporting(symptom, feature_id=feature_id,
                            session_id=session_id,
                            suspect_paths=suspect_paths).defect


def reopen(defect_id: int) -> Defect:
    """Record that we claimed this fixed and were wrong. This is the round.

    `missing_check` is cleared, buying the readable invariant *it is non-NULL
    if and only if the defect is closed*: reopening is itself the evidence the
    named check did not catch the bug, so leaving the string standing would
    leave the ledger holding a claim it has disproven.
    """
    with SessionLocal() as session:
        _require_live_defect(session, defect_id)
        row = _get(session, defect_id)
        if row.status == STATUS_OPEN:
            raise DefectError(
                f"#{row.id} is already open — the round counts fix attempts "
                "that were walked back, and incrementing it here would record "
                "one that never happened")
        row.round += 1
        row.status = STATUS_OPEN
        row.closed_at = None
        row.missing_check = None
        # Reopening a DECLINED defect is the operator saying the decline was
        # wrong, so it goes back into the queue rather than reappearing as an
        # open defect nobody will ever be shown again.
        row.triage_state = None
        row.triage_reason = None
        row.snooze_watermark = None
        _touch(row)
        session.add(row)
        session.commit()
        session.refresh(row)
        log.write("defect_reopened", defect_id=row.id, round=row.round)
        return row


def close(defect_id: int, *, missing_check: str) -> Defect:
    """Close a defect, naming the check that would have caught it.

    The answer is mandatory because it is the only output of this ledger that
    changes future behaviour rather than describing past behaviour — and a
    closure with no answer is where that gets quietly skipped. Closing writes
    neither `feature_key` nor the fix-item pointer: attribution keeps one verb
    and one writer, and a bug being fixed says nothing about whether the work
    item scheduling the fix is still open.
    """
    if not missing_check.strip():
        raise DefectError(
            "closing a defect requires naming the check that would have "
            "caught it")
    with SessionLocal() as session:
        row = _get(session, defect_id)
        row.status = STATUS_CLOSED
        row.missing_check = missing_check.strip()
        row.closed_at = _now()
        _touch(row)
        session.add(row)
        session.commit()
        session.refresh(row)
        log.write("defect_closed", defect_id=row.id)
        return row


def decline(defect_id: int, *, reason: Optional[str] = None) -> Defect:
    """Route a defect out of triage as not-a-defect, without naming a feature.

    The third terminal verb, and the one `close` cannot stand in for: `close`
    demands the check that would have caught the bug, and a report that was
    never a bug has no such check to name. Writing "not a defect" into that
    field would put an answer into the ledger's only behaviour-changing
    column, so the reason lives on `triage_reason` and `missing_check` stays
    NULL — which is what `triage_state` is then read to explain.

    `feature_id` is untouched, so it stays NULL. Declining is the operator
    saying nobody caused this, and inferring a parent on the way out would be
    the exact attribution the queue refuses to guess.
    """
    with SessionLocal() as session:
        row = _get(session, defect_id)
        if row.status == STATUS_CLOSED:
            raise DefectError(
                f"#{row.id} is already closed — declining is a way OUT of "
                "triage, and this one has already left")
        row.status = STATUS_CLOSED
        row.triage_state = TRIAGE_DECLINED
        row.triage_reason = (reason or "").strip() or None
        row.closed_at = _now()
        _touch(row)
        session.add(row)
        session.commit()
        session.refresh(row)
        log.write("defect_declined", defect_id=row.id)
        return row


def snooze(defect_id: int) -> Defect:
    """Hold a defect out of the queue until something happens to it.

    The watermark is the row's **own `activity_seq` as it stands right now**,
    and the counter is deliberately not bumped: a snooze is not activity on
    the defect, and bumping it would return the row to the queue in the same
    breath that removed it. Every other verb in this module goes through
    `_touch`, so any of them is the event that ends the snooze — there is no
    timer, no window and nothing to poll.
    """
    with SessionLocal() as session:
        row = _get(session, defect_id)
        if row.status == STATUS_CLOSED:
            raise DefectError(
                f"#{row.id} is closed — a closed defect is not in the queue "
                "to be held out of it")
        if row.feature_id is not None:
            raise DefectError(
                f"#{row.id} is already blamed on feature {row.feature_id} — "
                "it left the queue when it was attributed")
        row.triage_state = TRIAGE_SNOOZED
        row.snooze_watermark = row.activity_seq or 0
        session.add(row)
        session.commit()
        session.refresh(row)
        log.write("defect_snoozed", defect_id=row.id)
        return row


def unsnooze(defect_id: int) -> Defect:
    """Put a snoozed defect back in the queue now, rather than on its next
    write. Clears the verdict; the round is untouched."""
    with SessionLocal() as session:
        row = _get(session, defect_id)
        if row.triage_state != TRIAGE_SNOOZED or row.status != STATUS_OPEN:
            raise DefectError(f"#{row.id} is not snoozed")
        row.triage_state = None
        row.snooze_watermark = None
        _touch(row)
        session.add(row)
        session.commit()
        session.refresh(row)
        log.write("defect_unsnoozed", defect_id=row.id)
        return row


def restore(defect_id: int) -> Defect:
    """Undo a decline: the report goes back into the queue, open.

    Not `reopen`. A declined report was never claimed fixed, so nothing was
    walked back and the round stays where it is; `missing_check` is already
    NULL because a decline never names one.
    """
    with SessionLocal() as session:
        row = _get(session, defect_id)
        if row.triage_state != TRIAGE_DECLINED:
            raise DefectError(
                f"#{row.id} was not declined — only a declined report is "
                "restored; a closed fix is reopened",
                remedy=remedy("reopen", row.id)
                if row.status == STATUS_CLOSED else None)
        row.status = STATUS_OPEN
        row.closed_at = None
        row.missing_check = None
        row.triage_state = None
        row.triage_reason = None
        row.snooze_watermark = None
        _touch(row)
        session.add(row)
        session.commit()
        session.refresh(row)
        log.write("defect_restored", defect_id=row.id)
        return row


def queue_position(row: Defect) -> Optional[str]:
    """Where a row sits on the triage axis as the queue reads it:
    `queue`, `snoozed` (still held out), `declined`, or None (left by
    attribution or closure). The Python twin of `in_queue()`."""
    if row.triage_state == TRIAGE_DECLINED:
        return defect_query.TRIAGE_DECLINED
    if row.feature_id is not None or row.status != STATUS_OPEN:
        return None
    if row.triage_state == TRIAGE_SNOOZED \
            and row.snooze_watermark == row.activity_seq:
        return defect_query.TRIAGE_SNOOZED
    return defect_query.TRIAGE_QUEUE


def attribute(defect_id: int, feature_id: int, *,
              only_if_unattributed: bool = False) -> Defect:
    """Late-bind a defect to the feature that caused it — normally once blame
    on the fix commit names the origin, not at report time.

    A collision with a defect already carrying this symptom for this feature is
    refused rather than absorbed: two reports of one bug counted twice inflate
    defects-per-feature, the metric this ledger exists for. `merge` is the way
    out, because it is the operator asserting the two are the same.
    """
    if feature_id is None:
        raise DefectError("attribution needs a feature")
    _require_feature(feature_id)
    with SessionLocal() as session:
        _archive().require_live(session, feature_id, "its defects")
        _require_live_defect(session, defect_id)
        row = _get(session, defect_id)
        if only_if_unattributed and row.feature_id is not None:
            raise DefectError(
                f"#{row.id} was attributed to feature {row.feature_id} "
                "meanwhile — left as it is")
        clash = _existing(session, feature_id, row.symptom_key)
        if clash is not None and clash.id != row.id:
            raise DefectError(
                f"#{clash.id} already reports this symptom for feature "
                f"{feature_id} — `regin defects merge {row.id} --into "
                f"{clash.id}` if they are the same bug",
                remedy=remedy("merge", row.id, into=clash.id))
        # Re-attribution is a NEW blame against a DIFFERENT feature, so the
        # pointer is re-taken. Write-once is per blame, not per row: keeping
        # the first feature's event would leave the escape verdict describing
        # a feature this defect is no longer blamed on — one feature's escape
        # counted against another's ledger.
        if row.feature_id is not None and row.feature_id != feature_id:
            row.blamed_event_id = None
        row.feature_id = feature_id
        # Accepting is the first of the queue's four exits, and the verdict
        # column describes a row's place IN the queue — a defect that left by
        # being blamed keeps no opinion about being snoozed or declined.
        row.triage_state = None
        row.triage_reason = None
        row.snooze_watermark = None
        _bind_blame(row)
        _touch(row)
        session.add(row)
        refresh_fix_tasks(session, row.fix_task_id)
        session.commit()
        session.refresh(row)
        log.write("defect_attributed", defect_id=row.id,
                  feature_id=row.feature_id,
                  blamed_event_id=row.blamed_event_id)
        return row


def clean_paths(paths: Iterable[str]) -> list[str]:
    """Stripped, blank-free and first-occurrence unique, in the given order."""
    return list(dict.fromkeys(p.strip() for p in paths if p.strip()))


def edit(defect_id: int, *, symptom: Optional[str] = None,
         suspect_paths: Optional[Iterable[str]] = None,
         expected_symptom: Optional[str] = None,
         draft_image_indices: Iterable[int] = ()) -> Defect:
    """Rewrite a defect's wording and/or its suspect paths, open or closed.

    The dedup key moves with the wording, so a rewrite that lands on another
    row's key is refused the way `attribute` refuses one: two rows reporting
    the same symptom is a duplicate, and `merge` is the operator's word for it.
    Paths are replaced, not unioned — this is the correction of a list, and
    only `record`'s dedup hit and `merge` accumulate.
    """
    if symptom is None and suspect_paths is None:
        raise DefectError("nothing to edit")
    with SessionLocal() as session:
        _require_live_defect(session, defect_id)
        row = _get(session, defect_id)
        if expected_symptom is not None and row.symptom != expected_symptom:
            raise DefectError("the symptom changed while its attachments were uploading")
        if symptom is not None:
            _reword(session, row, symptom, draft_image_indices)
            if expected_symptom is not None:
                # A later attachment must not take over a missing reference.
                row.attachment_high_water = max(
                    row.attachment_high_water, max(draft_image_indices, default=0))
        if suspect_paths is not None:
            paths = clean_paths(suspect_paths)
            row.suspect_paths_json = json.dumps(paths) if paths else None
        _touch(row)
        session.add(row)
        refresh_fix_tasks(session, row.fix_task_id)
        session.commit()
        session.refresh(row)
        log.write("defect_edited", defect_id=row.id)
        return row


def _reword(session, row: Defect, symptom: str,
            draft_image_indices: Iterable[int] = ()) -> None:
    if not symptom.strip():
        raise DefectError("a defect needs a symptom")
    _check_symptom(symptom)
    key = _report_key(symptom, draft_image_indices)
    clash = None
    if row.feature_id is not None:
        clash = _existing(session, row.feature_id, key)
    elif row.reported_by_trace:
        clash = _existing_in_session(session, row.reported_by_trace, key)
    if clash is not None and clash.id != row.id:
        raise DefectError(
            f"#{clash.id} already reports this symptom — `regin defects "
            f"merge {row.id} --into {clash.id}` if they are the same bug",
            remedy=remedy("merge", row.id, into=clash.id))
    row.symptom = symptom.strip()
    row.symptom_key = key


def merge(duplicate_id: int, *, into: int) -> Defect:
    return merge_many([duplicate_id], into=into)


def _merge_refusal(dups: list[Defect],
                   keeper: Defect) -> Optional[DefectError]:
    fix_tasks = {r.fix_task_id for r in [keeper, *dups] if r.fix_task_id}
    if len(fix_tasks) > 1:
        return DefectError(
            f"these defects point at different fix items (tasks "
            f"{', '.join(str(t) for t in sorted(fix_tasks))}) — somebody "
            "thought they were separate bugs; detach all but one first")
    still_open = [r.id for r in dups if r.status == STATUS_OPEN]
    if keeper.status == STATUS_CLOSED and still_open:
        return DefectError(
            f"#{keeper.id} is closed and "
            f"{', '.join(f'#{i}' for i in still_open)} still open — folding "
            f"an open bug into a closed one hides it; `regin defects reopen "
            f"{keeper.id}` first, or keep the open one",
            remedy=remedy("reopen", keeper.id))
    return None


def _move_images(session, dups: list[Defect], keeper: Defect) -> None:
    """Re-home the duplicates' screenshots after the keeper's own, instead of
    letting `ON DELETE CASCADE` take them with the row.

    Moved without the per-owner count ceiling: that ceiling bounds what an
    upload may add, and this is evidence that already exists."""
    used = session.exec(select(DefectAttachment.idx).where(
        DefectAttachment.defect_id == keeper.id)).all()
    nxt = max(used, default=0) + 1
    for dup in dups:
        for img in session.exec(select(DefectAttachment).where(
                DefectAttachment.defect_id == dup.id)
                .order_by(DefectAttachment.idx)).all():
            img.defect_id, img.idx = keeper.id, nxt
            nxt += 1
            session.add(img)
    session.flush()


def merge_many(duplicate_ids: Iterable[int], *, into: int) -> Defect:
    """Fold one or more duplicates into a keeper and delete them — all of
    them, or none.

    Deletion rather than closure: `close` demands a `missing_check`, so routing
    a duplicate through it means either fabricating one or writing "duplicate
    of #17" into the ledger's only behaviour-changing field — and the row would
    still count against the feature either way. The audit trail, each
    duplicate's wording included, lives in the activity log.

    No symptom or feature equality is required: the operator is asserting
    sameness, and differently-worded reports of one bug is the case this is
    most needed for. The keeper's wording and round stand; `edit` rewrites
    the wording. What the duplicates carried as evidence — suspect paths,
    screenshots, a fix item — moves onto the keeper.
    """
    ids = list(dict.fromkeys(duplicate_ids))
    if not ids:
        raise DefectError("name at least one duplicate to merge")
    if into in ids:
        raise DefectError("a defect cannot be merged into itself")
    with SessionLocal() as session:
        for defect_id in (into, *ids):
            _require_live_defect(session, defect_id)
        keeper = _get(session, into)
        dups = [_get(session, i) for i in ids]
        refusal = _merge_refusal(dups, keeper)
        if refusal:
            raise refusal
        for dup in dups:
            keeper.suspect_paths_json = _union_paths(keeper, _paths(dup))
            keeper.fix_task_id = keeper.fix_task_id or dup.fix_task_id
        _move_images(session, dups, keeper)
        _touch(keeper)
        left = [dup.fix_task_id for dup in dups]
        for dup in dups:
            session.delete(dup)
        session.add(keeper)
        refresh_fix_tasks(session, keeper.fix_task_id, *left)
        session.commit()
        session.refresh(keeper)
        for dup in dups:
            log.write("defect_merged", defect_id=dup.id, into=keeper.id,
                      symptom=dup.symptom)
        return keeper


def set_fix_item(defect_id: int, task_id: int) -> Defect:
    """Point a defect at the task that will close it.

    A foreign key rather than the `(provider, external_key)` pair it replaces:
    every item regin can point at is a row in `agent_tasks` now, so the loop
    closes in the schema and a reader can join it instead of re-parsing a
    string. The cost, stated: a defect can no longer be pointed at a remote
    issue that has no task here.

    Last-writer-wins, unlike `session_features.is_primary`: that flag is a
    claim about the past that a later session could silently rewrite, while a
    fix item points at future work and legitimately moves. Nothing is counted
    from it, so a rewrite corrupts no metric.
    """
    from lib.orm.models.tasks import AgentTask  # noqa: PLC0415

    with SessionLocal() as session:
        row = _get(session, defect_id)
        if session.get(AgentTask, task_id) is None:
            raise DefectError(f"no task {task_id}")
        left = row.fix_task_id
        row.fix_task_id = task_id
        _touch(row)
        session.add(row)
        refresh_fix_tasks(session, left, task_id)
        session.commit()
        session.refresh(row)
        log.write("defect_fix_item_set", defect_id=row.id,
                  fix_task_id=row.fix_task_id)
        return row


def set_fix_items(defect_ids: Iterable[int], task_id: int) -> None:
    """Point several defects at one task in a single commit, so the retitle
    sees the whole set rather than each intermediate one."""
    defect_ids = list(defect_ids)
    with SessionLocal() as session:
        rows = [_get(session, defect_id) for defect_id in defect_ids]
        left = [row.fix_task_id for row in rows]
        for row in rows:
            row.fix_task_id = task_id
            _touch(row)
            session.add(row)
        refresh_fix_tasks(session, *left, task_id)
        session.commit()
    for defect_id in defect_ids:
        log.write("defect_fix_item_set", defect_id=defect_id,
                  fix_task_id=task_id)


def clear_fix_item(defect_id: int) -> Defect:
    with SessionLocal() as session:
        row = _get(session, defect_id)
        left = row.fix_task_id
        row.fix_task_id = None
        _touch(row)
        session.add(row)
        refresh_fix_tasks(session, left)
        session.commit()
        session.refresh(row)
        log.write("defect_fix_item_set", defect_id=row.id, fix_task_id=None)
        return row


def fix_task_title(rows: Iterable[Defect]) -> str:
    """One defect's task is labelled by its symptom; a task several defects
    share names only their ids — one symptom cut to fit would read as the
    whole task, and the body cites each in full."""
    from lib.orm.models.tasks import TITLE_MAX  # noqa: PLC0415

    rows = sorted(rows, key=lambda r: r.id)
    if len(rows) == 1:
        return rows[0].symptom[:TITLE_MAX]
    ids = ", ".join(f"#{r.id}" for r in rows)
    return f"Fix {ids}"[:TITLE_MAX]


def refresh_fix_tasks(session, *task_ids: Optional[int]) -> None:
    """Recompute each task's title and body from the defects now pointing at
    it — each only while it is still the one regin wrote (`title ==
    auto_title`, `body == auto_body`); a hand edit breaks the equality and
    that field is the operator's from then.

    Takes the caller's session so the label moves in the same commit as the
    pointer: a task never shows a defect set it no longer has.
    """
    from lib.defects.fix_items import task_body  # noqa: PLC0415
    from lib.orm.models.tasks import AgentTask  # noqa: PLC0415

    session.flush()
    for task_id in dict.fromkeys(t for t in task_ids if t is not None):
        task = session.get(AgentTask, task_id)
        if task is None:
            continue
        rows = session.exec(
            select(Defect).where(Defect.fix_task_id == task_id)).all()
        if not rows:
            continue
        if task.auto_title is not None and task.title == task.auto_title:
            task.title = task.auto_title = fix_task_title(rows)
        if task.auto_body is not None and task.body == task.auto_body:
            task.body = task.auto_body = task_body(rows)
        session.add(task)


def by_fix_item(task_id: int) -> list[Defect]:
    """Every defect one task is meant to close — the batch-fix query.

    There is deliberately no bulk-close verb: that is where the missing-check
    answer gets rubber-stamped.
    """
    with SessionLocal() as session:
        rows = session.exec(
            select(Defect).where(Defect.fix_task_id == task_id)
            .order_by(Defect.id.desc())).all()
        return list(rows)


def fix_states(rows: Iterable[Defect]) -> dict:
    """`{defect_id: task status}` for each row carrying a fix item.

    A local read now, so there is no unreachable-tracker reading to report and
    no cache to go stale. A fix task somebody deleted yields nothing at all
    rather than "in sync", which would be a claim about two axes that do not
    measure the same thing.
    """
    from lib.orm.models.tasks import AgentTask  # noqa: PLC0415

    ids = {row.fix_task_id for row in rows if row.fix_task_id}
    if not ids:
        return {}
    with SessionLocal() as session:
        status = {task_id: session.get(AgentTask, task_id) for task_id in ids}
    return {row.id: status[row.fix_task_id].status
            for row in rows
            if row.fix_task_id and status.get(row.fix_task_id) is not None}


def is_fix_drift(row: Defect, fix_state: Optional[str]) -> bool:
    """Open, while the task meant to fix it reads finished.

    A run cannot settle a fix task `done` over an open defect, but an operator
    can (Mark done), and a reopen leaves the task where it was; regin never
    writes one side from the other, so this flag is how the gap is seen.
    """
    from lib.orm.models.tasks import (  # noqa: PLC0415
        TASK_STATUS_ARCHIVED, TASK_STATUS_DONE)

    return (row.status == STATUS_OPEN
            and fix_state in (TASK_STATUS_DONE, TASK_STATUS_ARCHIVED))


def fix_drift_count(query=None) -> int:
    """How many defects under `query` are fix drift — the I-B2 query, joined
    in SQL rather than summed off a page, so the number covers rows the page
    did not load."""
    from sqlalchemy import func  # noqa: PLC0415
    from lib.orm.models.features import Feature  # noqa: PLC0415
    from lib.orm.models.tasks import (  # noqa: PLC0415
        AgentTask, TASK_STATUS_ARCHIVED, TASK_STATUS_DONE)

    query = query or defect_query.DefectQuery()
    stmt = (select(func.count(Defect.id))
            .join(AgentTask, AgentTask.id == Defect.fix_task_id)
            .join(Feature, Feature.id == Defect.feature_id, isouter=True)
            .where(Defect.status == STATUS_OPEN,
                   AgentTask.status.in_((TASK_STATUS_DONE,
                                         TASK_STATUS_ARCHIVED))))
    with SessionLocal() as session:
        return int(session.exec(_narrowed(stmt, query)).one())


def for_feature(feature_id: int) -> list[Defect]:
    with SessionLocal() as session:
        rows = session.exec(
            select(Defect).where(Defect.feature_id == feature_id)
            .order_by(Defect.id.desc())).all()
        log.read("defects_listed", feature_id=feature_id, count=len(rows))
        return list(rows)


def latest_open_for_session(session_id: str) -> Optional[Defect]:
    """The defect this session is currently arguing about.

    Session locality is the strongest signal there is for *which defect is
    being discussed* — a "still not fixed" typed mid-session means the thing
    just worked on. It says nothing about *which feature is to blame*, and
    nothing here reads it that way.
    """
    with SessionLocal() as session:
        return session.exec(
            select(Defect)
            .where(Defect.reported_by_trace == session_id,
                   Defect.status == STATUS_OPEN)
            .order_by(Defect.id.desc())).first()


def every() -> list[Defect]:
    """The whole ledger, newest first.

    The scope that makes the other three a partition rather than a filter:
    without it, a defect attributed at the moment it was reported belonged to
    no listable scope, and reporting one from a page was a write nothing could
    read back. Newest first because this is the scope a reader opens to find
    the thing they just filed.
    """
    with SessionLocal() as session:
        rows = session.exec(
            select(Defect).order_by(Defect.id.desc())).all()
        log.read("defects_listed", scope="all", count=len(rows))
        return list(rows)


def unattributed(status: Optional[str] = None) -> list[Defect]:
    """Newest first, the one direction every scope reads in.

    These four helpers used to disagree — `every()` descending, the other
    three ascending — so the CLI reversed its list on the same pill press the
    page did. The web list is `listing()` now; these stay for the terminal and
    for internal counts, and they hold the same order so the two surfaces
    cannot describe the ledger differently.
    """
    stmt = select(Defect).where(Defect.feature_id.is_(None))
    if status:
        stmt = stmt.where(Defect.status == status)
    with SessionLocal() as session:
        return list(session.exec(stmt.order_by(Defect.id.desc())).all())


# ── The list ──────────────────────────────────────────────────

@dataclass(frozen=True)
class ListRow:
    """One line of a defect list, with the two facts a row renders that are
    not columns on `defects`.

    They arrive **on the row**, from the same statement, because the two ways
    of getting them here before were a session per row (`_blamed_kind`) and a
    store call per row (`feature_store.get`) — an unbounded query times an
    N+1. A figure that costs a query per row is a figure that stops being
    affordable exactly when the ledger gets interesting.
    """

    defect: Defect
    feature_title: Optional[str]
    blamed_event_kind: Optional[str]


def _sort_column(key: str):
    from lib.orm.models.features import Feature  # noqa: PLC0415

    return {
        defect_query.SORT_OPENED: Defect.opened_at,
        defect_query.SORT_UPDATED: Defect.updated_at,
        defect_query.SORT_ROUND: Defect.round,
        defect_query.SORT_STATUS: Defect.status,
        defect_query.SORT_FEATURE: Feature.title,
    }[key]


def _ordered(stmt, sort):
    """Apply the sort, tie-broken by `id`.

    The tiebreaker follows the sort's own direction rather than being pinned
    ascending: `opened_at` has second resolution, so a page of defects filed
    in the same second is ordered *entirely* by the tiebreaker, and a
    newest-first list whose ties read oldest-first is the reported bug in
    miniature. Either direction is a total order, which is what keeps a row
    from landing on two pages or on none.
    """
    descending = sort.dir == defect_query.DESC
    column = _sort_column(sort.key)
    return stmt.order_by(column.desc() if descending else column.asc(),
                         Defect.id.desc() if descending else Defect.id.asc())


def _by_project(stmt, query):
    from lib.orm.models.features import Feature  # noqa: PLC0415

    if query.project_id is not None:
        return stmt.where(ws_scope.project_clause(Feature.project_id,
                                                  query.project_id))
    if query.project_none:
        # The outer join already renders an unattributed defect's project as
        # NULL, which is the answer the ledger gives: it has none. One
        # predicate covers both halves of R4's `none` scope, so the two
        # cannot drift apart.
        return stmt.where(Feature.project_id.is_(None))
    return stmt


def in_queue():
    """The triage queue's one predicate: waiting to be routed.

    Every surface that counts the queue and every surface that renders it call
    this, so the badge cannot disagree with the rows under it. Both halves run
    inside one `listing()` session, which is the other half of that guarantee.

    The snooze term compares the watermark to the row's own `activity_seq`
    for INEQUALITY. Nothing here reads the clock: a snoozed defect comes back
    when a write touches it, which is an event, and stays out indefinitely
    when nothing does.
    """
    from sqlalchemy import and_, or_  # noqa: PLC0415

    return and_(
        Defect.feature_id.is_(None),
        Defect.status == STATUS_OPEN,
        or_(Defect.triage_state.is_(None),
            and_(Defect.triage_state == TRIAGE_SNOOZED,
                 Defect.snooze_watermark.is_distinct_from(
                     Defect.activity_seq))))


def _triage_position(position: str):
    from sqlalchemy import and_  # noqa: PLC0415

    if position == defect_query.TRIAGE_QUEUE:
        return in_queue()
    if position == defect_query.TRIAGE_SNOOZED:
        return and_(Defect.feature_id.is_(None),
                    Defect.status == STATUS_OPEN,
                    Defect.triage_state == TRIAGE_SNOOZED,
                    Defect.snooze_watermark.is_not_distinct_from(
                        Defect.activity_seq))
    return Defect.triage_state == TRIAGE_DECLINED


def _narrowed(stmt, query):
    if query.fix_task_id is not None:
        stmt = stmt.where(Defect.fix_task_id == query.fix_task_id)
    if query.feature_id is not None:
        stmt = stmt.where(Defect.feature_id == query.feature_id)
    if query.unattributed:
        stmt = stmt.where(Defect.feature_id.is_(None))
    if query.triage:
        stmt = stmt.where(in_queue())
    if query.triage_position:
        stmt = stmt.where(_triage_position(query.triage_position))
    if query.queue_out:
        stmt = stmt.where(Defect.status == STATUS_OPEN, ~in_queue())
    if query.status:
        stmt = stmt.where(Defect.status == query.status)
    if query.q:
        stmt = stmt.where(Defect.symptom.like(like_pattern(query.q),
                                              escape="\\"))
    return _by_archive(_by_project(stmt, query), query.archive)


def _by_archive(stmt, mode: str):
    """Every statement `_narrowed` sees outer-joins `Feature`, so an
    unattributed defect reads live through the NULL join."""
    from lib.orm.models.features import Feature  # noqa: PLC0415

    clause = _archive().feature_clause(Feature.archived_at, mode)
    return stmt if clause is None else stmt.where(clause)


def listing_stmt(query):
    """The one statement every defect list runs."""
    from lib.orm.models.features import Feature, FeatureEvent  # noqa: PLC0415

    stmt = (select(Defect, Feature.title, FeatureEvent.kind)
            .join(Feature, Feature.id == Defect.feature_id, isouter=True)
            .join(FeatureEvent, FeatureEvent.id == Defect.blamed_event_id,
                  isouter=True))
    return _ordered(_narrowed(stmt, query), query.sort)


def population(query) -> int:
    """The ledger under `query`'s project scope and nothing else — the same
    predicate the shell's Defects tab count uses."""
    from lib.pipeline import counts as counts_module  # noqa: PLC0415

    if query.project_id is not None:
        scope = query.project_id
    elif query.project_none:
        scope = counts_module.SCOPE_NONE
    else:
        scope = counts_module.SCOPE_ALL
    with SessionLocal() as session:
        return int(session.exec(
            counts_module.defects_stmt(scope, query.archive)).one())


def archived_hidden(query) -> Optional[int]:
    """Rows `query` matches among archived features' defects, when hiding."""
    from dataclasses import replace  # noqa: PLC0415
    from sqlalchemy import func  # noqa: PLC0415
    from lib.orm.models.features import Feature  # noqa: PLC0415

    if query.archive != "hide":
        return None
    stmt = (select(func.count(Defect.id))
            .join(Feature, Feature.id == Defect.feature_id, isouter=True))
    with SessionLocal() as session:
        return int(session.exec(
            _narrowed(stmt, replace(query, archive="only"))).one())


def listing(query=None, *, page: int = 0,
            size: int = DEFAULT_PAGE_SIZE) -> Page:
    """One page of the ledger under `query`.

    Bounded, because the alternative was every row the table holds: `total`
    still describes the whole filtered population, so a surface can say
    "50 of 1 204" rather than implying it has shown everything.
    """
    query = query or defect_query.DefectQuery()
    with SessionLocal() as session:
        result = paginate_query_stmt(
            session, listing_stmt(query), page, size,
            row_to_dict=lambda row: ListRow(row[0], row[1], row[2]))
    log.read("defects_listed", scope=query.scope, count=len(result.items),
             total=result.total)
    return result
