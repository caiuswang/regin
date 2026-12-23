from flask import request
from sqlmodel import select

from lib.agent_codex.history import session_changes
from lib.agent_codex.workspace import workspace_changes
from lib.orm import SessionLocal
from lib.orm.models.trace import Session
from lib.providers import canonical_agent_kind
from web.blueprints.trace import trace_bp
from web.blueprints.trace.sessions.common import _alias_group_ids


def _codex_session(trace_id):
    group = _alias_group_ids(trace_id)
    with SessionLocal() as db:
        row = db.exec(
            select(Session.trace_id, Session.agent_type)
            .where(Session.trace_id.in_(group))
            .order_by((Session.trace_id == group[0]).desc())
        ).first()
    if row and canonical_agent_kind(row.agent_type) == "codex":
        return row.trace_id


@trace_bp.get("/api/sessions/<trace_id>/changes")
def api_session_changes(trace_id):
    session_id = _codex_session(trace_id)
    if not session_id:
        return {"error": "not_found"}, 404
    args = request.args
    if any(k not in {"scope", "id"} or len(v) != 1 for k, v in args.lists()):
        return {"error": "bad_request"}, 400
    scope = args.get("scope")
    reader = {"workspace": workspace_changes, "session": session_changes}.get(scope)
    if reader is None:
        return {"error": "bad_scope"}, 400
    result = reader(session_id, args.get("id"))
    if result is None:
        return {"error": "refresh_required"}, 404
    return result
