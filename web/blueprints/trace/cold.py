"""Detail reads of a cold-archived session answer 409 with the package.

The `sessions` row is a stub that stays hot, so the list row and the session
header read as before; only routes that need the moved span detail refuse.
"""

from __future__ import annotations

from flask import request

from web.blueprints.trace import trace_bp

_SESSION_RULE = "/api/sessions/<trace_id>"

_DETAIL_RULES = frozenset({
    _SESSION_RULE,
    "/api/sessions/<trace_id>/map",
    "/api/sessions/<trace_id>/subtrees",
    "/api/sessions/<trace_id>/workflow-runs",
    "/api/sessions/<trace_id>/tool-rollup",
    "/api/sessions/<trace_id>/spans/<span_id>/children",
    "/api/sessions/<trace_id>/spans/<span_id>/content",
    "/api/sessions/<trace_id>/spans/<span_id>/rewind",
    "/api/sessions/<trace_id>/spans/<span_id>/ancestors",
    "/api/sessions/<trace_id>/background/<task_id>/output",
    "/api/sessions/<trace_id>/prompts/<span_id>/images/<int:idx>",
})

#: Writes that would re-derive span rows into a cold session's hot side.
_SPAN_WRITE_RULES = frozenset({
    "/api/sessions/<trace_id>/materialize",
    "/api/sessions/<trace_id>/repair-spans",
})


@trace_bp.before_request
def _refuse_cold_detail():
    rule = request.url_rule.rule if request.url_rule else None
    guarded = (rule in _DETAIL_RULES and request.method == "GET") or (
        rule in _SPAN_WRITE_RULES and request.method == "POST")
    if not guarded:
        return None
    from lib.archive.registry import refuse_cold_session  # noqa: PLC0415
    refuse_cold_session((request.view_args or {}).get("trace_id", ""))
    return None
