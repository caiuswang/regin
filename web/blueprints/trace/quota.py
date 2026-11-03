"""Observed session account quota and explicit retry consent."""
from flask import jsonify, request
from lib.trace import session_quota
from lib.auth import require_editor
from web.blueprints.trace import trace_bp


@trace_bp.get('/api/sessions/<trace_id>/quota')
def get_quota(trace_id):
    value = session_quota.refresh(trace_id)
    if value is None:
        return jsonify(error='Session not found'), 404
    return jsonify(value)


@trace_bp.put('/api/sessions/<trace_id>/quota')
@require_editor
def put_quota(trace_id):
    body = request.get_json(silent=True) or {}
    if type(body.get('enabled')) is not bool:
        return jsonify(error='enabled must be a boolean'), 400
    try:
        return jsonify(session_quota.consent(trace_id, body['enabled']))
    except ValueError as exc:
        return jsonify(error=str(exc)), 409
