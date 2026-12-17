"""The feature ledger on the web — the index, one feature, and declaring.

**Every read here is local**, including the stage: it is the feature's last
`feature_events` row plus a count of escapes. That used to need a cached
tracker snapshot, so a request the page fired on mount was a read that could
turn into a poll against someone else's API, and a feature nobody had fetched
had no stage at all. There is nothing left on this surface that a remote can
fail to answer.

Reads are authenticated-any-role and writes are editor-or-better, which is the
split regin's roles actually encode: they guard against write-accidents, not
read-secrets. `GET /api/grades` already serves a viewer every session's
`cost_usd` plus fleet totals, so gating a per-feature *slice* of numbers a
viewer can already sum would protect nothing.

The one exception is `POST …/refresh` on a remotely-tracked feature: a write
despite being read-shaped, because it spends someone else's API quota and
appends to an append-only table. Native features have no such route at all.
"""

from __future__ import annotations

from flask import Blueprint, jsonify, request

from lib.auth import require_auth, require_editor
from lib.features import archive as archive_module
from lib.features import attribution, attachments as attachments_module
from lib.features import branches as branches_module
from lib.features import index as index_module
from lib.features import ledger as ledger_module
from lib.features import links as links_module
from lib.features import next_step as next_step_module
from lib.features import spans
from lib.features import steps as steps_module
from lib.features import store as feature_store
from lib.features import sync as sync_module
from lib.refs import backlinks
from lib.tasks import feature_slices
from lib.tasks.integrations import IntegrationError
from lib.specs.reader import problems_summary
from lib.tasks.transcribe import TranscribeRefused
from lib.tasks.query import FilterRejected
from lib.utils.pagination import clamp_page, clamp_size
from web import attachment_http

features_bp = Blueprint("features", __name__)


def _payload() -> dict:
    return request.get_json(silent=True) or {}


@features_bp.route("/api/features")
def api_features_index():
    """One offset page of the feature index, under the URL's own filters.

    Offset rather than a cursor: the population grows by an operator act —
    link, declare, blame — not by ingest, so a page number still names the
    same rows on the next read, and both "page 7" and a sortable column are
    things a cursor cannot express.

    An unknown *facet value* is a 400 naming the parameter, while an unknown
    *sort key* falls back to the default. A filter that silently vanished
    would show a list contradicting the controls above it; a sort that did
    is the same rows in another order.
    """
    try:
        filters = index_module.parse_filters(request.args)
    except FilterRejected as exc:
        return jsonify({"error": str(exc), "field": exc.field}), 400
    page = index_module.page(
        filters=filters,
        page_index=clamp_page(request.args.get("page")),
        size=clamp_size(request.args.get("size")))
    return jsonify(page.to_dict())


@features_bp.route("/api/features", methods=["POST"])
@require_editor
def api_feature_create():
    """Declare a feature, or adopt a tracker issue as one.

    Two shapes because they have two writers of the title: a native feature's
    is typed here, and an adopted one's comes from the fetch — the operator is
    naming an issue that already has a name, and a second one for it would be
    two writers on one field.

    A feature may be created with no task at all. It can be shipped, blamed
    and reported on; it simply has nothing for an agent to run.
    """
    payload = _payload()
    ref = (payload.get("ref") or "").strip()
    project_id = payload.get("project_id")
    try:
        if ref:
            row = sync_module.adopt(ref, provider_id=(
                payload.get("provider") or "").strip(), project_id=project_id)
        else:
            row = feature_store.create((payload.get("title") or ""),
                                       body=payload.get("body"),
                                       project_id=project_id,
                                       follows=payload.get("follows"))
    except (feature_store.FeatureError, IntegrationError) as exc:
        return jsonify({"error": str(exc),
                        "field": getattr(exc, "field", None)}), 400
    return jsonify(ledger_module.build(row.id).to_dict()), 201


def _ledger_body(feature_id: int) -> dict:
    """The ledger every route that returns one serves.

    Shared rather than inlined per route: a PATCH that answered with a thinner
    body than the GET made the page it re-seated worse than the one it
    replaced — `stage_live` came back absent, `!undefined` read as true, and a
    refresh-from-remote control appeared on a native feature.
    """
    body = ledger_module.build(feature_id).to_dict()
    # Beside the stage rather than inside it: a remote's freshness is a fact
    # about the fetch, not about where the feature stands, and a native
    # feature has no "as of T" at all because its stage is derived here.
    feature = feature_store.require(feature_id)
    body["synced_at"] = feature.synced_at
    body["branch"] = feature.branch
    body["archived_at"] = feature.archived_at
    body["archive_state"] = "archived" if feature.archived_at else "live"
    body["stage_live"] = not sync_module.is_remote(feature)
    # Summaries, never the bytes: a spec with four screenshots on it would
    # otherwise put megabytes of base64 into every read of the ledger.
    body["attachments"] = attachments_module.list_for(feature_id)
    body["next_step"] = next_step_module.for_feature(feature_id).to_dict()
    body["verbs"] = list(feature_store.verbs(body["stage"]["stage"]))
    body["ship_check"] = next_step_module.ship_check(feature_id)
    body["slice_tasks"] = next_step_module.task_facts(
        [feature_id])[feature_id].slices
    body["referenced_by"] = backlinks.referenced_by(f"feature:{feature_id}")
    body["links"] = links_module.for_feature(feature_id)
    return body


@features_bp.route("/api/features/<int:feature_id>")
def api_feature_ledger(feature_id):
    """One feature's ledger, computed entirely from local tables."""
    try:
        return jsonify(_ledger_body(feature_id))
    except feature_store.FeatureError:
        return jsonify({"error": f"no feature {feature_id}"}), 404


@features_bp.route("/api/features/<int:feature_id>/archive-preview")
def api_feature_archive_preview(feature_id):
    """What archiving would hide, and every blocker — the same rules the
    archive itself re-runs under its lock."""
    try:
        return jsonify(archive_module.preview(feature_id).to_dict())
    except feature_store.FeatureError:
        return jsonify({"error": f"no feature {feature_id}"}), 404


@features_bp.route("/api/features/<int:feature_id>/archive", methods=["POST"])
@require_editor
def api_feature_archive(feature_id):
    """Archive; 409 with the preview when a blocker refuses it. `{cascade:
    true}` settles the cascadable items in the same transaction."""
    cascade = _payload().get("cascade") is True
    try:
        return jsonify(archive_module.archive(feature_id, cascade=cascade))
    except feature_store.FeatureError:
        return jsonify({"error": f"no feature {feature_id}"}), 404


@features_bp.route("/api/features/<int:feature_id>/unarchive",
                   methods=["POST"])
@require_editor
def api_feature_unarchive(feature_id):
    try:
        return jsonify(archive_module.unarchive(feature_id))
    except feature_store.FeatureError:
        return jsonify({"error": f"no feature {feature_id}"}), 404


@features_bp.route("/api/features/<int:feature_id>/next-step")
def api_feature_next_step(feature_id):
    """The scoped Tasks head (`next_step.scope_head`)."""
    try:
        return jsonify(next_step_module.scope_head(feature_id))
    except feature_store.FeatureError:
        return jsonify({"error": f"no feature {feature_id}"}), 404


@features_bp.route("/api/features/<int:feature_id>", methods=["PATCH"])
@require_editor
def api_feature_edit(feature_id):
    """Edit the feature's own title, spec, project or integration branch.

    `project_id` is keyed on PRESENCE, not truthiness: an explicit `null`
    unfiles the feature and an absent key leaves it alone, because "move this
    to no project" and "leave the project alone" are different requests and
    collapsing them is how an unrelated title edit silently unfiles a feature.
    """
    payload = _payload()
    try:
        if "branch" in payload:
            feature_store.clean_branch(payload["branch"])
        if "title" in payload:
            feature_store.rename(feature_id, payload["title"])
        if "body" in payload:
            feature_store.set_body(feature_id, payload["body"])
        if "project_id" in payload:
            feature_store.set_project(feature_id, payload["project_id"])
        if "branch" in payload:
            feature_store.set_branch(feature_id, payload["branch"])
    except feature_store.FeatureError as exc:
        return jsonify({"error": str(exc),
                        "field": getattr(exc, "field", None)}), 400
    out = _ledger_body(feature_id)
    if "body" in payload:
        out["spec_problems"] = problems_summary(payload["body"] or "")
    return jsonify(out)


@features_bp.route("/api/features/<int:feature_id>/branches")
def api_feature_branches(feature_id):
    """The feature's integration and run branches, read live from git."""
    try:
        return jsonify(branches_module.for_feature(feature_id))
    except feature_store.FeatureError:
        return jsonify({"error": f"no feature {feature_id}"}), 404


@features_bp.route("/api/features/<int:feature_id>/ship", methods=["POST"])
@require_editor
def api_feature_ship(feature_id):
    """The done-claim. This is the boundary later defects are blamed against.

    Filing a defect never walks it back: a board that flaps is a board nobody
    trusts, and the escape is counted from the defect's own pointer at the
    event this appends.
    """
    return _lifecycle(feature_store.ship, feature_id)


def _lifecycle(verb, feature_id: int):
    """Run one operator verb: 409 when the stage refuses it, 404 when there
    is no such feature."""
    try:
        verb(feature_id)
    except feature_store.VerbRefused as exc:
        return jsonify({"error": str(exc)}), 409
    except feature_store.FeatureError as exc:
        return jsonify({"error": str(exc)}), 404
    return jsonify(_ledger_body(feature_id))


@features_bp.route("/api/features/<int:feature_id>/reopen", methods=["POST"])
@require_editor
def api_feature_reopen(feature_id):
    """Walk a shipped or escaped feature back (+1 round), or return an
    abandoned one to spec (no round)."""
    return _lifecycle(feature_store.reopen, feature_id)


@features_bp.route("/api/features/<int:feature_id>/abandon", methods=["POST"])
@require_editor
def api_feature_abandon(feature_id):
    """Take a feature down. Costs no round, and there is no delete.

    A feature's events are the only source of its rounds and its escapes, so
    removing one would not be a cleanup but a rewrite of history.
    """
    return _lifecycle(feature_store.abandon, feature_id)


@features_bp.route("/api/features/<int:feature_id>/attribute",
                   methods=["POST"])
@require_editor
def api_feature_attribute(feature_id):
    """Declare that a session built this feature.

    The browser has no trace of its own to be the declarer, so this is always
    `recalled` — the rule `_provenance_for` already applied, not a fourth
    provenance. Origin is a different axis from identity.
    """
    trace_id = (_payload().get("trace_id") or "").strip()
    if not trace_id:
        return jsonify({"error": "trace_id is required"}), 400
    try:
        attribution.require_known_trace(trace_id)
    except attribution.UnknownSession as exc:
        return jsonify({"error": str(exc)}), 404

    row = attribution.attribute(feature_id, trace_id,
                                primary=bool(_payload().get("is_primary")))
    spans.attributed(row)
    return jsonify({"feature_id": row.feature_id, "trace_id": row.trace_id,
                    "provenance": row.provenance,
                    "is_primary": bool(row.is_primary),
                    "round": row.round}), 201


@features_bp.route("/api/features/<int:feature_id>/attribute/<trace_id>",
                   methods=["DELETE"])
@require_editor
def api_feature_unattribute(feature_id, trace_id):
    """Withdraw a declaration.

    A session reaching this feature through a run has no row to remove, and
    says so rather than reporting a silent success: the assertion is the
    task's placement under the feature, and withdrawing it is an act there.
    """
    if attribution.unattribute(feature_id, trace_id):
        spans.unattributed(feature_id,
                           attribution.canonical_trace(trace_id))
        return jsonify({"feature_id": feature_id, "trace_id": trace_id,
                        "unattributed": True})
    return jsonify({
        "error": attribution.no_declaration(feature_id, trace_id)}), 404


@features_bp.route("/api/features/<int:feature_id>/refresh", methods=["POST"])
@require_editor
def api_feature_refresh(feature_id):
    """Ask the remote tracker, once, and fold what it says into the log.

    A write despite being read-shaped: it spends someone else's API quota and
    appends to an append-only table. Exactly the `GET …/ledger` versus
    `POST …/refresh` split the task surface drew.

    A failure records the reason on the feature and appends no event, so the
    caller can state that the stage beside it is unchanged — and every other
    figure on the page was local anyway.
    """
    try:
        error = sync_module.refresh(feature_id)
    except sync_module.NotRemote as exc:
        return jsonify({"error": str(exc)}), 400
    except feature_store.FeatureError as exc:
        return jsonify({"error": str(exc)}), 404
    body = _ledger_body(feature_id)
    if error:
        body["error"] = (
            "the tracker could not answer — it may be unreachable, or it may "
            "hold no such issue; the stage shown is unchanged and every other "
            "figure is local")
        return jsonify(body), 502
    return jsonify(body)


# ── links ────────────────────────────────────────────────────

@features_bp.route("/api/features/<int:feature_id>/links", methods=["POST"])
@require_editor
def api_feature_link(feature_id: int):
    """Link this feature to another (R4). Answers with the fresh `links`."""
    payload = _payload()
    try:
        links_module.link(feature_id, payload.get("other_id"),
                          (payload.get("kind") or "").strip())
    except links_module.LinkRefused as exc:
        return jsonify({"error": str(exc), "field": exc.field}), 400
    return jsonify({"links": links_module.for_feature(feature_id)}), 201


@features_bp.route("/api/features/<int:feature_id>/links/<int:other_id>",
                   methods=["DELETE"])
@require_editor
def api_feature_unlink(feature_id: int, other_id: int):
    """Remove one link; one that was never there is still a success."""
    try:
        removed = links_module.unlink(feature_id, other_id,
                                      (request.args.get("kind") or "").strip())
    except links_module.LinkRefused as exc:
        return jsonify({"error": str(exc), "field": exc.field}), 400
    return jsonify({"removed": removed,
                    "links": links_module.for_feature(feature_id)})


# ── slices ───────────────────────────────────────────────────
# Each route wraps the `lib/tasks/feature_slices` function its CLI twin
# calls, so the ledger and a terminal cannot slice one spec two ways.

def _slices_call(fn, *args, ok_status: int = 200):
    """Run one slicing verb: 404 no feature, 409 refused by state, 400 bad
    request. Every refusal carries the lib's own sentence."""
    try:
        result = fn(*args)
    except feature_store.FeatureError as exc:
        return jsonify({"error": str(exc)}), 404
    except feature_slices.SlicesRefused as exc:
        return jsonify({"error": str(exc), "problems": exc.problems}), 409
    except TranscribeRefused as exc:
        return jsonify({"error": str(exc), "row": exc.row,
                        "column": exc.column}), 409
    except feature_slices.SlicesRejected as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify(result), ok_status


@features_bp.route("/api/features/<int:feature_id>/slices")
def api_feature_slices(feature_id: int):
    """The `SlicesReport`: the refusal verbatim, or the rows and their tasks."""
    return _slices_call(feature_slices.report, feature_id)


@features_bp.route("/api/features/<int:feature_id>/transcribe",
                   methods=["POST"])
@require_editor
def api_feature_transcribe(feature_id: int):
    """Land the table as idea tasks and edges. Arms nothing."""
    def run(fid):
        return feature_slices.transcription_summary(
            feature_slices.transcribe_feature(fid))
    return _slices_call(run, feature_id)


@features_bp.route("/api/features/<int:feature_id>/arm-slices",
                   methods=["POST"])
@require_editor
def api_feature_arm_slices(feature_id: int):
    """Arm many idea slices in one request; refusals are named per task and
    nothing is run."""
    return _slices_call(feature_slices.arm_slices, feature_id,
                        _payload().get("items"))


# ── attachments ──────────────────────────────────────────────

@features_bp.route("/api/features/<int:feature_id>/attachments",
                   methods=["POST"])
@require_editor
def api_attach_feature_attachment(feature_id: int):
    """Attach one file to a feature.

    A refusal is a 400 with the reason, not a silent drop: the operator is
    watching a card that has to either appear or explain itself.
    """
    if feature_store.get(feature_id) is None:
        return jsonify({"error": f"no feature {feature_id}"}), 404
    return attachment_http.attach(attachments_module, feature_id,
                                  request.get_json(silent=True))


@features_bp.route("/api/features/<int:feature_id>/attachments/<int:idx>",
                   methods=["DELETE"])
@require_editor
def api_remove_feature_attachment(feature_id: int, idx: int):
    """Detach one attachment. 404 when nothing is at that index."""
    return attachment_http.remove(attachments_module, feature_id, idx)


@features_bp.route("/api/features/<int:feature_id>/attachments/<int:idx>")
@require_auth
def api_get_feature_attachment(feature_id: int, idx: int):
    """Serve one attachment's bytes."""
    return attachment_http.serve(
        attachments_module.get_bytes(feature_id, idx))


@features_bp.route("/api/features/<int:feature_id>/steps", methods=["POST"])
@require_editor
def api_feature_step(feature_id: int):
    """Open the feature's step for one stage, creating it on first use.

    `stage` is a key of the feature's project's stage list; the older `kind`
    field is read as the stage key, which is what `spec` and `build` are.
    201 when this call created it, 200 when it returned the existing row — a
    second attempt is another run of that row, not another task.
    """
    payload = _payload()
    try:
        task, created = steps_module.open_step(
            feature_id, payload.get("stage", payload.get("kind")),
            payload.get("body"))
    except steps_module.StepRejected as exc:
        return jsonify({"error": str(exc), "field": exc.field}), 400
    except feature_store.FeatureError as exc:
        return jsonify({"error": str(exc)}), 404
    feature = feature_store.require(feature_id)
    task["feature_title"] = feature.title
    return jsonify({"task": task, "created": created}), 201 if created else 200
