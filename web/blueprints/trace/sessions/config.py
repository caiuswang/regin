"""`/api/sessions/<id>/config` — one session's model, effort and permission
mode, each with the capability its channel actually has
(`lib.agent_sdk.session_config`).

Both routes are scoped to the session in the path: a write reaches only the
live run holding it, never `settings.agent_sdk` defaults, and never rewrites
the recorded `turn_usage` history. Editor-gated like every other route that
reaches a running agent (`agent_runs`).
"""

from __future__ import annotations

from flask import jsonify, request

from lib.agent_sdk import session_config
from lib.auth import require_editor
from web.blueprints.trace import trace_bp


@trace_bp.route('/api/sessions/<trace_id>/config', methods=['GET'])
@require_editor
def api_session_config(trace_id):
    return jsonify(session_config.session_config(trace_id))


@trace_bp.route('/api/sessions/<trace_id>/config', methods=['POST'])
@require_editor
def api_apply_session_config(trace_id):
    """Apply one live setting. `applied` is true only after the channel
    acknowledged it; a refusal is structured, with the unchanged config."""
    payload = request.get_json(silent=True) or {}
    key, value = payload.get("key"), payload.get("value")
    if not isinstance(key, str) or not isinstance(value, str) or not value:
        return jsonify({"error": "key and value required"}), 400
    try:
        result = session_config.apply(trace_id, key, value)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify({**result, "scope": "session"})
