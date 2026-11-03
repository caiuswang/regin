"""`/api/archive/packages` — the HTTP face of `regin archive`.

Packing is `POST /api/archive/packages` rather than a route under a package
id: the package does not exist until the pack writes it. State conflicts
(`ArchiveRefused`) and unknown ids (`UnknownPackage`) map through the app's
error handlers to 409 and 404.
"""

from __future__ import annotations

from flask import Blueprint, jsonify, request

from lib.auth import require_editor

archive_bp = Blueprint("archive", __name__)


def _payload() -> dict:
    body = request.get_json(silent=True)
    return body if isinstance(body, dict) else {}


def _bad(msg: str):
    return jsonify({"error": msg}), 400


@archive_bp.route("/api/archive/packages")
def api_archive_packages():
    """Registered packages; `?verify=1` re-hashes each and names unregistered
    files in the archive directory."""
    from lib.archive import registry  # noqa: PLC0415
    rows = registry.list_packages()
    if request.args.get("verify") not in ("1", "true"):
        return jsonify({"packages": rows})
    result = registry.verify()
    checked = {p["id"]: p for p in result["packages"]}
    for row in rows:
        row["status"] = checked[row["id"]]["status"]
        row["reason"] = checked[row["id"]]["reason"]
    return jsonify({"packages": rows, "unregistered": result["unregistered"]})


@archive_bp.route("/api/archive/packages/<int:package_id>")
def api_archive_package(package_id: int):
    from lib.archive import registry  # noqa: PLC0415
    return jsonify(registry.get(package_id))


def _pack_feature(body: dict, dry_run: bool):
    from lib.archive.pack import pack_feature  # noqa: PLC0415
    subject = body.get("subject")
    if isinstance(subject, bool) or not isinstance(subject, int):
        return _bad("subject must be a feature id")
    from lib.features.store import FeatureError, require  # noqa: PLC0415
    try:
        require(subject)
    except FeatureError:
        return jsonify({"error": f"no feature {subject}"}), 404
    return jsonify(pack_feature(subject, dry_run=dry_run,
                                vacuum=body.get("vacuum") is True))


def _strings(value) -> tuple | None:
    if value is None:
        return ()
    if not isinstance(value, list):
        return None
    return tuple(value)


def _pack_sweep(body: dict, dry_run: bool):
    from lib.archive.sweep import (  # noqa: PLC0415
        SelectionRequired, SweepSelection, sweep,
    )
    raw = body.get("selection")
    if not isinstance(raw, dict):
        return _bad("selection must be an object")
    traces, features = _strings(raw.get("trace_ids")), _strings(raw.get("feature_ids"))
    if traces is None or features is None:
        return _bad("trace_ids and feature_ids must be lists")
    if raw.get("before") is not None and not isinstance(raw["before"], str):
        return _bad("before must be a date string")
    selection = SweepSelection(before=raw.get("before") or None,
                               trace_ids=traces, feature_ids=features)
    try:
        return jsonify(sweep(selection, dry_run=dry_run,
                             vacuum=body.get("vacuum") is True))
    except SelectionRequired as exc:
        return _bad(str(exc))


_PACKERS = {"feature": _pack_feature, "sweep": _pack_sweep}


@archive_bp.route("/api/archive/packages", methods=["POST"])
@require_editor
def api_archive_pack():
    """`{kind: "feature", subject: N}` or `{kind: "sweep", selection: {before,
    trace_ids, feature_ids}}`; `dry_run: true` counts and estimates only."""
    body = _payload()
    packer = _PACKERS.get(body.get("kind"))
    if packer is None:
        return _bad("kind must be feature or sweep")
    return packer(body, body.get("dry_run") is True)


@archive_bp.route("/api/archive/packages/<int:package_id>/restore",
                  methods=["POST"])
@require_editor
def api_archive_restore(package_id: int):
    from lib.archive.restore import restore  # noqa: PLC0415
    return jsonify(restore(package_id))


@archive_bp.route("/api/archive/packages/<int:package_id>", methods=["DELETE"])
@require_editor
def api_archive_remove(package_id: int):
    from lib.archive import registry  # noqa: PLC0415
    return jsonify(registry.remove(package_id))
