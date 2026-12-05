"""A project's workbench layout on the web.

`?project=<id>` names a registered repo; absent, the global layout. Reads are
any signed-in role and resolve per viewer (an admin-only surface is not in a
non-admin's slot); writes are admin-only.
"""

from __future__ import annotations

from typing import Optional

from flask import Blueprint, jsonify, request

from lib.auth import get_current_user, require_auth, require_role
from lib.workbench import layout

workbench_bp = Blueprint("workbench", __name__)


def _project() -> Optional[int]:
    raw = request.args.get("project", "")
    if raw in ("", "default"):
        return None
    try:
        return int(raw)
    except ValueError as exc:
        raise layout.LayoutNotFound(f"unknown project: {raw}",
                                    "project") from exc


def _refused(exc: layout.LayoutError):
    body = {"error": str(exc), "field": exc.field}
    if isinstance(exc, layout.LayoutConflict):
        body["stored"] = exc.stored
    return jsonify(body), exc.status


def _view(project_id: Optional[int]) -> dict:
    row = layout.stored(project_id)
    admin = (get_current_user() or {}).get("role") == "admin"
    return {"project_id": project_id,
            "layout": row["layout"] if row else None,
            "version": row["version"] if row else None,
            "effective": layout.effective(project_id, admin=admin)}


@workbench_bp.route("/api/workbench/layout")
@require_auth
def api_get_layout():
    try:
        return jsonify(_view(_project()))
    except layout.LayoutError as exc:
        return _refused(exc)


@workbench_bp.route("/api/workbench/layout", methods=["PUT"])
@require_role("admin")
def api_put_layout():
    payload = request.get_json(silent=True)
    payload = payload if isinstance(payload, dict) else {}
    version = payload.get("version")
    if version is not None and (isinstance(version, bool)
                                or not isinstance(version, int)):
        return jsonify({"error": "version must be an integer",
                        "field": "version"}), 400
    try:
        project_id = _project()
        layout.save(project_id, payload.get("layout"), version)
        return jsonify(_view(project_id))
    except layout.LayoutError as exc:
        return _refused(exc)


@workbench_bp.route("/api/workbench/layout", methods=["DELETE"])
@require_role("admin")
def api_reset_layout():
    try:
        project_id = _project()
        layout.reset(project_id)
        return jsonify(_view(project_id))
    except layout.LayoutError as exc:
        return _refused(exc)
