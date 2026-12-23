"""The defect ledger on the web — `regin defects` behind the JWT.

A surface over `lib.defects.store`, never a second rulebook. Every rule that
makes the count trustworthy — dedup, the closed-twin refusal, write-once
blame, `close` demanding the check that would have caught it — is raised by
the store; this module's whole job is to map those refusals onto status codes
and the row onto JSON. It holds no `SessionLocal()` of its own, which is what
keeps that true: a blueprint that cannot reach the table cannot grow a rule.

The store speaks one exception for every refusal, so the code a route returns
is decided *before* the call, from the shape of the request:

  * a field the store would reject as blank is rejected here as `400`, the
    posture `POST /api/defects` already takes for a missing symptom;
  * a row that is not there is `404`, read by asking the store for it;
  * whatever is left is the ledger refusing a well-formed act — the merge
    remedy, the already-open round — and that is `409`.

`session_id` is never read from the body. A defect opened on a page belongs to
no trace: the browser has no session of its own to be the reporter, and letting
it name one would let it attribute a report to a trace it never ran.
"""

from __future__ import annotations

from flask import Blueprint, jsonify, request

from lib.auth import require_auth, require_editor
from lib.defects import auto_attribute, fix_items
from lib.defects import attachments as defect_attachments
from lib.defects import query as defect_query
from lib.defects import store
from lib.defects import view as defect_view
from lib.utils.pagination import clamp_page, clamp_size, list_page
from web import attachment_http
from lib.workspaces import scope as ws_scope

defects_bp = Blueprint("defects", __name__)

_FIELDS = {"symptom", "feature_id", "suspect_paths", "draft_image_indices"}

SCOPE_ALL = defect_query.SCOPE_ALL
SCOPE_UNATTRIBUTED = defect_query.SCOPE_UNATTRIBUTED
SCOPE_TRIAGE = defect_query.SCOPE_TRIAGE
SCOPE_FEATURE = defect_query.SCOPE_FEATURE
SCOPE_FIX_ITEM = defect_query.SCOPE_FIX_ITEM

_TRUE = {"1", "true", "yes", "on"}


def _draft_images_problem(payload: dict):
    if "expected_symptom" in payload and not isinstance(payload["expected_symptom"], str):
        return "expected_symptom must be a string"
    indices = payload.get("draft_image_indices", [])
    if not isinstance(indices, list) or any(
            type(idx) is not int or not 1 <= idx < 2**53 for idx in indices):
        return "draft_image_indices must be a list of positive integers"
    return None


def _bad_request(payload: dict):
    unknown = sorted(set(payload) - _FIELDS)
    if unknown:
        return f"unknown field(s): {', '.join(unknown)}"
    if not isinstance(payload.get("symptom"), str) \
            or not payload["symptom"].strip():
        return "symptom is required"
    paths = payload.get("suspect_paths", [])
    if not isinstance(paths, list) or any(not isinstance(p, str) for p in paths):
        return "suspect_paths must be a list of strings"
    return _draft_images_problem(payload)


@defects_bp.route("/api/defects", methods=["GET"])
@require_auth
def api_list_defects():
    """One bounded page of the ledger, under one narrowing and one order.

    Every scope is a predicate over the same read, not a reader of its own —
    which is what retires the reported bug. `all` came back
    `id DESC` and every other scope `id ASC`, so pressing a scope pill
    silently reversed the list; direction is a property of the sort, the sort
    is a parameter, and no scope holds a private opinion about it.

    `all` stays the default. Unattributed used to be, so a defect reported
    against a feature — the shape every report from a task page has —
    belonged to no scope any surface opened. It keeps its own name because it
    is what the `/features` counter links to.
    """
    try:
        query = defect_query.from_args(request.args)
    except defect_query.QueryError as exc:
        return jsonify({"error": str(exc)}), 400
    result = store.listing(query,
                           page=clamp_page(request.args.get("page")),
                           size=clamp_size(request.args.get("size")))
    body = result.to_envelope()
    # One read for the page's attachments, not one per row: this is a BLOB table
    # and a per-row call would be an N+1 against it.
    by_defect = defect_attachments.summaries_for(
        row.defect.id for row in result.items)
    # One read for the whole page's fix tasks, for the same reason. Drift
    # needs it on every page; the raw status is echoed only when asked.
    states = store.fix_states([row.defect for row in result.items])
    with_state = (request.args.get("with_fix_state") or "").lower() in _TRUE
    body["items"] = [
        defect_view.view(row.defect, row.feature_title, row.blamed_event_kind,
                         by_defect.get(row.defect.id, []),
                         states.get(row.defect.id) if with_state else None,
                         store.is_fix_drift(row.defect,
                                            states.get(row.defect.id)))
        for row in result.items]
    # The scope and the sort are echoed because the controls above the list
    # have to be able to render what the server actually applied — a sort key
    # the server fell back on, shown as the one that was asked for, is a
    # control that lies about its own list.
    return jsonify(list_page(
        body, population=store.population(query), sort=str(query.sort),
        filters={"scope": query.scope, "status": query.status, "q": query.q,
                 "triage": query.triage_position,
                 "queue": defect_query.QUEUE_OUT if query.queue_out else None,
                 "feature_id": query.feature_id,
                 "fix_item": query.fix_task_id,
                 "project": "none" if query.project_none
                 else ws_scope.echo(query.project_id),
                 "archive": query.archive},
        # Over the whole filtered population, not this page — the I-B2 count.
        extras={"scope": query.scope,
                "fix_drift": store.fix_drift_count(query),
                "archived_hidden_count": store.archived_hidden(query)}))


@defects_bp.route("/api/defects/<int:defect_id>", methods=["GET"])
@require_auth
def api_read_defect(defect_id: int):
    """One defect by id — what a permalink resolves to.

    The list is a predicate and a page position; neither survives being sent
    to someone else. A row needs an address of its own, and an address needs
    a read that does not depend on which page the row happened to be on.
    """
    try:
        row = store.get(defect_id)
    except store.DefectError:
        return jsonify({"error": f"no defect {defect_id}"}), 404
    return jsonify({"defect": defect_view.serialize(row)})


def _edit_problem(payload: dict):
    unknown = sorted(set(payload) - {"symptom", "suspect_paths", "draft_image_indices",
                                     "expected_symptom"})
    if unknown:
        return f"unknown field(s): {', '.join(unknown)}"
    if not {"symptom", "suspect_paths"} & payload.keys():
        return "send symptom, suspect_paths, or both"
    if "symptom" in payload and (not isinstance(payload["symptom"], str)
                                 or not payload["symptom"].strip()):
        return "symptom is required"
    paths = payload.get("suspect_paths", [])
    if not isinstance(paths, list) or any(not isinstance(p, str) for p in paths):
        return "suspect_paths must be a list of strings"
    return _draft_images_problem(payload)


@defects_bp.route("/api/defects/<int:defect_id>", methods=["PATCH"])
@require_editor
def api_edit_defect(defect_id: int):
    """Rewrite a defect's wording and/or its suspect paths — open or closed."""
    payload = request.get_json(silent=True)
    payload = payload if isinstance(payload, dict) else {}
    problem = _edit_problem(payload)
    if problem:
        return jsonify({"error": problem}), 400
    return _write(defect_id, lambda: store.edit(
        defect_id, symptom=payload.get("symptom"),
        suspect_paths=payload.get("suspect_paths"),
        expected_symptom=payload.get("expected_symptom"),
        draft_image_indices=payload.get("draft_image_indices", ())))


@defects_bp.route("/api/defects", methods=["POST"])
@require_editor
def api_open_defect():
    payload = request.get_json(silent=True) or {}
    problem = _bad_request(payload)
    if problem:
        return jsonify({"error": problem}), 400
    feature_id = payload.get("feature_id")
    try:
        recorded = store.record_reporting(
            payload["symptom"], feature_id=feature_id,
            suspect_paths=payload.get("suspect_paths", []),
            draft_image_indices=payload.get("draft_image_indices", ()))
    except store.DefectError as exc:
        return _refused(exc)
    return jsonify({"outcome": recorded.outcome,
                    "defect": defect_view.serialize(recorded.defect)}), \
        200 if recorded.deduped else 201


def _missing(defect_id: int) -> bool:
    try:
        store.get(defect_id)
    except store.DefectError:
        return True
    return False


def _write(defect_id: int, act):
    """Run one store verb, mapping its refusal onto a code.

    `404` is decided by asking the store whether the row exists rather than by
    reading the refusal's wording: matching on a message would make the
    sentence the store writes for a human into an API contract.
    """
    if _missing(defect_id):
        return jsonify({"error": f"no defect {defect_id}"}), 404
    try:
        row = act()
    except store.DefectError as exc:
        return _refused(exc)
    return jsonify({"defect": defect_view.serialize(row)}), 200


def _refused(exc):
    body = {"error": str(exc)}
    if exc.remedy:
        body["remedy"] = exc.remedy
    return jsonify(body), 409


@defects_bp.route("/api/defects/<int:defect_id>/attribute", methods=["POST"])
@require_editor
def api_attribute_defect(defect_id: int):
    """Name the feature that caused the bug — a human's assertion.
    `auto-attribute` below is the explicit agent-picked alternative.

    Nothing here proposes a key from the defect's suspect paths, its session
    or its cost. An unattributed defect stays unattributed until somebody
    types one: a wrong parent inflates one feature's rounds and exonerates
    another, which is corrupted data that looks fine.
    """
    payload = request.get_json(silent=True) or {}
    feature_id = payload.get("feature_id")
    if not feature_id:
        return jsonify({"error": "attribution needs a feature id"}), 400
    return _write(defect_id, lambda: store.attribute(defect_id, feature_id))


@defects_bp.route("/api/defects/<int:defect_id>/auto-attribute",
                  methods=["POST"])
@require_editor
def api_auto_attribute_defect(defect_id: int):
    """Have the external agent name the feature, for a defect the operator
    cannot place; `fix_task: true` also files the fix task it unblocks.

    The agent may only choose a live feature id it was shown, and any other
    answer is a 409 that writes nothing. A fix task refused after the
    attribution landed is `fix_error` on a 200, not a 409 over a write.
    """
    payload = request.get_json(silent=True) or {}
    fix_task = payload.get("fix_task", False)
    if fix_task is not True and fix_task is not False:
        return jsonify({"error": "fix_task is a flag: send true, or leave "
                                 "it out"}), 400
    if _missing(defect_id):
        return jsonify({"error": f"no defect {defect_id}"}), 404
    try:
        result = auto_attribute.auto_attribute(defect_id, fix_task=fix_task)
    except store.DefectError as exc:
        return _refused(exc)
    return jsonify({"defect": defect_view.serialize(result.defect),
                    "reason": result.reason,
                    "fix_error": result.fix_error}), 200


@defects_bp.route("/api/defects/<int:defect_id>/close", methods=["POST"])
@require_editor
def api_close_defect(defect_id: int):
    payload = request.get_json(silent=True) or {}
    missing_check = (payload.get("missing_check") or "").strip()
    if not missing_check:
        return jsonify({"error": "closing a defect requires naming the check "
                                 "that would have caught it"}), 400
    return _write(defect_id,
                  lambda: store.close(defect_id, missing_check=missing_check))


def _fix_item_problem(payload, task_id, create):
    """Why this body cannot be a fix-item write, or None.

    `task_id` and `create` are two different assertions — *that* item is the
    fix, versus write me one from the symptom — so a body naming both has no
    single answer and one naming neither is a no-op the caller would read as
    a write.
    """
    if not isinstance(payload, dict):
        return "the body must name exactly one of task_id or create"
    if create is not True and create is not False:
        return "create is a flag: send true, or leave it out"
    if (task_id is None) == (not create):
        return "name exactly one of task_id or create"
    # `isinstance(True, int)` — and a bool reaching the foreign key would
    # point the defect at task 1.
    if not create and (isinstance(task_id, bool)
                       or not isinstance(task_id, int) or task_id < 1):
        return "task_id must be a positive whole number"
    return None


@defects_bp.route("/api/defects/<int:defect_id>/fix-item", methods=["POST"])
@require_editor
def api_set_fix_item(defect_id: int):
    """Point a defect at the task that will close it, or author that task.

    The pointer is last-writer-wins, so a browser that mis-pointed re-points;
    unpointing it entirely is `DELETE` on the same path.
    """
    payload = request.get_json(silent=True)
    body = payload if isinstance(payload, dict) else {}
    task_id, create = body.get("task_id"), body.get("create", False)
    problem = _fix_item_problem(payload, task_id, create)
    if problem:
        return jsonify({"error": problem}), 400
    if create:
        return _write(defect_id, lambda: fix_items.create_for(defect_id))
    return _write(defect_id, lambda: store.set_fix_item(defect_id, task_id))


@defects_bp.route("/api/defects/<int:defect_id>/fix-item",
                  methods=["DELETE"])
@require_editor
def api_clear_fix_item(defect_id: int):
    """Unpoint a defect from its fix task. The task itself is untouched."""
    return _write(defect_id, lambda: store.clear_fix_item(defect_id))


def _positive_id(value) -> bool:
    # `isinstance(True, int)` — and a bool here would name defect 1.
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _defect_ids(payload) -> "list[int] | None":
    ids = payload.get("defect_ids") if isinstance(payload, dict) else None
    if not isinstance(ids, list) or not ids \
            or not all(_positive_id(i) for i in ids):
        return None
    return ids


@defects_bp.route("/api/defects/fix-task", methods=["POST"])
@require_editor
def api_create_fix_task():
    """One fix task for every defect the body names, or nothing.

    A refusal is `409` with `blocking` listing each defect that cannot join,
    so the page marks them all instead of failing one per retry.
    """
    ids = _defect_ids(request.get_json(silent=True))
    if ids is None:
        return jsonify({"error": "defect_ids must be a non-empty list of "
                                 "defect ids"}), 400
    missing = [i for i in ids if _missing(i)]
    if missing:
        return jsonify({"error": f"no defect {missing[0]}"}), 404
    try:
        task_id, rows = fix_items.create_batch(ids)
    except fix_items.BatchRefused as exc:
        return jsonify({"error": str(exc), "blocking": exc.blocking}), 409
    except store.DefectError as exc:
        return _refused(exc)
    return jsonify({"task_id": task_id,
                    "defects": [defect_view.serialize(row)
                                for row in rows]}), 200


@defects_bp.route("/api/defects/<int:defect_id>/merge", methods=["POST"])
@require_editor
def api_merge_defect(defect_id: int):
    """Fold this defect into the one the body names, and keep the other.

    The remedy this module's own docstring has named as a 409 case since it
    was written, with no route that could produce it: `attribute` refuses a
    symptom already reported against that feature and points at `merge`, so an
    operator following that sentence in the browser reached a dead end.

    The keeper is what comes back, because the duplicate no longer exists —
    the store deletes it rather than closing it, so a caller holding the
    duplicate's id must be handed the row that absorbed it.
    """
    payload = request.get_json(silent=True) or {}
    into = payload.get("into")
    if not _positive_id(into):
        return jsonify({"error": "name the defect to keep as `into`"}), 400
    if _missing(into):
        return jsonify({"error": f"no defect {into}"}), 404
    return _write(defect_id, lambda: store.merge(defect_id, into=into))


@defects_bp.route("/api/defects/<int:defect_id>/absorb", methods=["POST"])
@require_editor
def api_absorb_defects(defect_id: int):
    """Fold every defect the body names into this one, in one transaction.

    The keeper is the path's id — the row the operator is looking at when
    they recognise several reports as one bug — so N duplicates are one call
    and one refusal, rather than N merges that can stop halfway.
    """
    payload = request.get_json(silent=True) or {}
    dups = payload.get("duplicates")
    if not isinstance(dups, list) or not dups \
            or not all(_positive_id(d) for d in dups):
        return jsonify({"error": "name the duplicates as `duplicates`, a "
                                 "list of defect ids"}), 400
    gone = [d for d in dups if _missing(d)]
    if gone:
        return jsonify({"error": "no defect "
                        + ", ".join(str(d) for d in gone)}), 404
    return _write(defect_id, lambda: store.merge_many(dups, into=defect_id))


@defects_bp.route("/api/defects/<int:defect_id>/decline", methods=["POST"])
@require_editor
def api_decline_defect(defect_id: int):
    """Route a report out of triage without naming a feature.

    The reason is optional and `missing_check` stays NULL: a report that was
    never a bug has no check that would have caught it, and `close` is the
    route for the ones that do.
    """
    payload = request.get_json(silent=True) or {}
    reason = payload.get("reason")
    if reason is not None and not isinstance(reason, str):
        return jsonify({"error": "reason is text, or leave it out"}), 400
    return _write(defect_id, lambda: store.decline(defect_id, reason=reason))


@defects_bp.route("/api/defects/<int:defect_id>/snooze", methods=["POST"])
@require_editor
def api_snooze_defect(defect_id: int):
    """Hold a defect out of the queue until something writes to it.

    No body: there is nothing to say. The return condition is an event on the
    row, not a date the caller could name — a snooze-until would make the
    queue's contents a function of the clock.
    """
    return _write(defect_id, lambda: store.snooze(defect_id))


@defects_bp.route("/api/defects/<int:defect_id>/unsnooze", methods=["POST"])
@require_editor
def api_unsnooze_defect(defect_id: int):
    """Return a snoozed defect to the queue now, without waiting for a write."""
    return _write(defect_id, lambda: store.unsnooze(defect_id))


@defects_bp.route("/api/defects/<int:defect_id>/restore", methods=["POST"])
@require_editor
def api_restore_defect(defect_id: int):
    """Undo a decline: open again, back in the queue, round unchanged."""
    return _write(defect_id, lambda: store.restore(defect_id))


@defects_bp.route("/api/defects/<int:defect_id>/reopen", methods=["POST"])
@require_editor
def api_reopen_defect(defect_id: int):
    """Record that we claimed this fixed and were wrong. This is the round."""
    return _write(defect_id, lambda: store.reopen(defect_id))


# ── attachments ──────────────────────────────────────────────

@defects_bp.route("/api/defects/<int:defect_id>/attachments", methods=["POST"])
@require_editor
def api_attach_defect_attachment(defect_id: int):
    """Attach one file — a screenshot, a log — to a defect.

    A refusal is a 400 with the reason, not a silent drop: the reporter is
    watching a card that has to either appear or explain itself.
    """
    if _missing(defect_id):
        return jsonify({"error": f"no defect {defect_id}"}), 404
    return attachment_http.attach(defect_attachments, defect_id,
                                  request.get_json(silent=True))


@defects_bp.route("/api/defects/<int:defect_id>/attachments/<int:idx>",
                  methods=["DELETE"])
@require_editor
def api_remove_defect_attachment(defect_id: int, idx: int):
    """Detach one attachment. 404 when nothing is at that index."""
    return attachment_http.remove(defect_attachments, defect_id, idx)


@defects_bp.route("/api/defects/<int:defect_id>/attachments/<int:idx>")
@require_auth
def api_get_defect_attachment(defect_id: int, idx: int):
    """Serve one attachment's bytes."""
    return attachment_http.serve(defect_attachments.get_bytes(defect_id, idx))
