"""Workbench extensions on the web: list, trust, enable, and serve files.

Listing and file reads are any signed-in role, since every viewer runs the
extensions a project renders; trust, enablement and applying a preset or
stage template are admin-only (R6). A file is served only while its
extension is trusted (I2). An extension's
key-value store is read by any signed-in role and written by editors (I9).
"""

from __future__ import annotations

from typing import Optional

from flask import Blueprint, jsonify, request, send_file

from lib.auth import require_auth, require_editor, require_role
from lib.features import stages
from lib.workbench import data_contributions as data
from lib.workbench import extensions as ext
from lib.workbench import layout, storage

extensions_bp = Blueprint("extensions", __name__)

_MIMETYPES = {".js": "text/javascript", ".mjs": "text/javascript",
              ".css": "text/css"}


def _refused(exc: ext.ExtensionError):
    return jsonify({"error": str(exc)}), exc.status


def _project_arg(raw) -> Optional[int]:
    if raw in (None, "", "default"):
        return None
    if isinstance(raw, bool) or not isinstance(raw, (int, str)):
        raise ext.ExtensionError(f"project must be a repo id: {raw!r}")
    try:
        return int(raw)
    except ValueError as exc:
        raise ext.ExtensionError(f"project must be a repo id: {raw!r}") from exc


def _body() -> dict:
    payload = request.get_json(silent=True)
    return payload if isinstance(payload, dict) else {}


@extensions_bp.route("/api/extensions")
@require_auth
def api_list_extensions():
    try:
        project_id = _project_arg(request.args.get("project"))
    except ext.ExtensionError as exc:
        return _refused(exc)
    return jsonify({"extensions": [ext.describe(e, project_id)
                                   for e in ext.discover()]})


@extensions_bp.route("/api/extensions/install", methods=["POST"])
@require_role("admin")
def api_install_extension():
    try:
        source = _body().get("source")
        if not isinstance(source, str) or not source.strip():
            raise ext.ExtensionError("source must be a local extension folder or Git URL")
        return jsonify(ext.describe(ext.install(source.strip())))
    except ext.ExtensionError as exc:
        return _refused(exc)
    except OSError as exc:
        return jsonify({"error": str(exc)}), 400


@extensions_bp.route("/api/extensions/<ext_id>/trust", methods=["POST"])
@require_role("admin")
def api_trust_extension(ext_id):
    body = _body()
    seen = body.get("fingerprint")
    if seen is not None and not isinstance(seen, str):
        return jsonify({"error": "fingerprint must be a string"}), 400
    try:
        return jsonify(ext.describe(ext.trust(ext_id, body.get("repo"), seen)))
    except ext.ExtensionError as exc:
        return _refused(exc)


@extensions_bp.route("/api/extensions/<ext_id>/untrust", methods=["POST"])
@require_role("admin")
def api_untrust_extension(ext_id):
    try:
        return jsonify(ext.describe(ext.untrust(ext_id, _body().get("repo"))))
    except ext.ExtensionError as exc:
        return _refused(exc)


def _set_enabled(ext_id: str, enabled: bool):
    try:
        project_id = _project_arg(_body().get("project"))
        ext.set_enabled(ext_id, project_id, enabled)
    except ext.ExtensionError as exc:
        return _refused(exc)
    return jsonify({"id": ext_id, "enabled": ext.enablement(ext_id)})


@extensions_bp.route("/api/extensions/<ext_id>/enable", methods=["POST"])
@require_role("admin")
def api_enable_extension(ext_id):
    return _set_enabled(ext_id, True)


@extensions_bp.route("/api/extensions/<ext_id>/disable", methods=["POST"])
@require_role("admin")
def api_disable_extension(ext_id):
    return _set_enabled(ext_id, False)


def _apply(fn, ext_id: str, key: str):
    try:
        return jsonify(fn(ext_id, key, _project_arg(_body().get("project"))))
    except (ext.ExtensionError, layout.LayoutError, stages.StageError) as exc:
        return jsonify({"error": str(exc),
                        "field": getattr(exc, "field", None)}), exc.status


@extensions_bp.route("/api/extensions/<ext_id>/presets/<key>/apply",
                     methods=["POST"])
@require_role("admin")
def api_apply_preset(ext_id, key):
    return _apply(data.apply_preset, ext_id, key)


@extensions_bp.route("/api/extensions/<ext_id>/stage-templates/<key>/apply",
                     methods=["POST"])
@require_role("admin")
def api_apply_stage_template(ext_id, key):
    return _apply(data.apply_stage_template, ext_id, key)


@extensions_bp.route("/api/extensions/<ext_id>/files/<path:rel>")
@require_auth
def api_extension_file(ext_id, rel):
    try:
        path = ext.code_file(ext_id, rel)
    except ext.ExtensionError as exc:
        return _refused(exc)
    resp = send_file(path, mimetype=_MIMETYPES.get(path.suffix.lower()),
                     max_age=0)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Cache-Control"] = "no-store"
    return resp


@extensions_bp.route("/api/extensions/<ext_id>/data")
@require_auth
def api_extension_keys(ext_id):
    try:
        project_id = _project_arg(request.args.get("project"))
        return jsonify({"keys": storage.keys(ext_id, project_id)})
    except ext.ExtensionError as exc:
        return _refused(exc)


@extensions_bp.route("/api/extensions/<ext_id>/data/<key>")
@require_auth
def api_extension_get(ext_id, key):
    try:
        project_id = _project_arg(request.args.get("project"))
        return jsonify({"key": key,
                        "value": storage.get(ext_id, project_id, key)})
    except ext.ExtensionError as exc:
        return _refused(exc)


@extensions_bp.route("/api/extensions/<ext_id>/data/<key>", methods=["PUT"])
@require_editor
def api_extension_put(ext_id, key):
    body = _body()
    if "value" not in body:
        return jsonify({"error": "body must carry a value"}), 400
    try:
        project_id = _project_arg(request.args.get("project"))
        storage.put(ext_id, project_id, key, body["value"])
        return jsonify({"key": key, "value": body["value"]})
    except ext.ExtensionError as exc:
        return _refused(exc)
