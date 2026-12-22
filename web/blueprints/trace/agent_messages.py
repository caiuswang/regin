"""Agent → human message endpoints (the `send_to_user` inbox).

Reads/writes go through `lib.agent_messages.store`, the canonical
`agent_messages` table. Two surfaces:

  * per-session feed  — `/api/sessions/<id>/agent-messages` (Messages tab)
  * cross-session inbox — `/api/agent-messages/*` (Inbox view + nav badge)

The per-session feed falls back to the legacy span-derived query for
sessions captured before `agent_messages` existed, so historical traces
still render their progress feed.
"""

from __future__ import annotations

import json

from flask import request, jsonify

from lib.agent_messages import store
from lib.notifications import hub
from web.blueprints.trace import trace_bp


def _bool_arg(name: str, default: bool = False) -> bool:
    raw = request.args.get(name)
    if raw is None:
        return default
    return raw.lower() in ('1', 'true', 'yes')


def _session_goal(session_id: str):
    """First user prompt — frames the per-session feed."""
    from lib.orm.engine import get_connection
    conn = get_connection()
    try:
        row = conn.execute("""
            SELECT json_extract(attributes, '$.text') as text
            FROM session_spans
            WHERE trace_id = ? AND name = 'prompt'
              AND json_extract(attributes, '$.text') IS NOT NULL
            ORDER BY start_time ASC LIMIT 1
        """, (session_id,)).fetchone()
        return row['text'] if row else None
    finally:
        conn.close()


def _legacy_span_messages(session_id: str) -> list[dict]:
    """Span-derived feed for pre-`agent_messages` sessions, mapped into the
    same shape the store emits so the UI renders one way."""
    from lib.orm.engine import get_connection
    from lib.trace.alias import ORIGIN_KEY, sql_in, trace_group
    from lib.trace.merge import merge_spans

    conn = get_connection()
    try:
        group = trace_group(conn, session_id)
        where, ids = sql_in(group)
        rows = conn.execute(f"""
            SELECT trace_id, span_id, name, start_time, status_code, agent_id, tool_use_id, attributes
            FROM session_spans
            WHERE trace_id IN {where}
              AND status_code != 'PENDING'
              AND (name LIKE 'tool.mcp__%send_to_user%'
                   OR json_extract(attributes, '$.tool_name') LIKE 'mcp__%send_to_user%')
            ORDER BY start_time, id
        """, ids).fetchall()
    finally:
        conn.close()
    spans = merge_spans([{**dict(row), 'trace_id': group[0],
                          ORIGIN_KEY: 'hook' if row['trace_id'] == group[0] else 'sdk',
                          'attributes': json.loads(row['attributes'])} for row in rows])
    return [{
        'id': None, 'span_id': span['span_id'], 'msg_type': 'progress',
        'title': span['attributes'].get('user_message_title'), 'body': body, 'links': None,
        'created_at': span['start_time'], 'pinned': False, 'version': 1,
        'read_at': None, 'webhook_status': None,
    } for span in spans if (body := span['attributes'].get('user_message'))]


@trace_bp.route('/api/sessions/<session_id>/agent-messages')
def api_session_agent_messages(session_id):
    """send_to_user messages for one session, oldest first."""
    messages = store.list_session_messages(session_id)
    if not messages:
        messages = _legacy_span_messages(session_id)
    return jsonify({
        'messages': messages,
        'session_goal': _session_goal(session_id),
    })


@trace_bp.route('/api/agent-messages/inbox')
def api_agent_messages_inbox():
    """Cross-session inbox feed (newest first) + the unread count."""
    include_tests = _bool_arg('include_tests')
    unread_only = _bool_arg('unread')
    types_arg = request.args.get('types')
    types = [t for t in types_arg.split(',') if t] if types_arg else None
    try:
        limit = min(int(request.args.get('limit', 200)), 500)
    except (TypeError, ValueError):
        limit = 200
    messages = store.list_inbox(
        unread_only=unread_only, include_tests=include_tests,
        types=types, limit=limit)
    return jsonify({
        'messages': messages,
        'unread_count': store.unread_count(include_tests=include_tests),
    })


@trace_bp.route('/api/agent-messages/blockers')
def api_agent_messages_blockers():
    """Every decision a human is parked on, with what it takes to answer one.

    The blocker banner's rehydrate. The stream delivers a frame once, so a
    reload or a first mount on any route has no other way to learn an agent
    is stopped — see `lib.agent_messages.blockers` for why read state and
    `status='active'` are both deliberately absent from the gate.
    """
    from lib.agent_messages import blockers
    include_tests = _bool_arg('include_tests')
    cards = blockers.live_blockers(include_tests=include_tests,
                                   include_dismissed=True)
    return jsonify({
        'blockers': [c for c in cards if not c['dismissed']],
        # The dismissed cards whole, for the session detail page: silencing
        # the banner must not take away the one surface scoped to that session
        # where the park can still be answered.
        'silenced': [c for c in cards if c['dismissed']],
        # Every live park, dismissed cards included, as
        # `{trace_id, since}` — one entry per id the park answers to, since an
        # SDK run is traced twice and the sessions list shows the child's id.
        # Dismissing silences the banner; it must not also erase the "awaiting
        # decision" marker that is how an operator finds the session again and
        # answers it there.
        'parked': [{'trace_id': tid, 'since': c['created_at']}
                   for c in cards
                   for tid in [c['trace_id'], *(c['alias_trace_ids'] or [])]
                   if tid],
    })


@trace_bp.route('/api/agent-messages/unread-count')
def api_agent_messages_unread_count():
    """Just the badge number and its urgency. The badge is pushed over the
    event stream; this serves the first paint and the stream-down fallback."""
    include_tests = _bool_arg('include_tests')
    return jsonify({
        'count': store.unread_count(include_tests=include_tests),
        'severity': store.unread_top_severity(include_tests=include_tests),
    })


@trace_bp.route('/api/agent-messages/read', methods=['POST'])
def api_agent_messages_read():
    """Mark a batch of messages read. Body: {ids: [int, …]}."""
    payload = request.get_json(silent=True) or {}
    ids = [i for i in (payload.get('ids') or []) if isinstance(i, int)]
    marked = store.mark_read(ids)
    _retire({'message_ids': ids, 'reason': 'read'})
    hub.broadcast_counts()
    return jsonify({'marked': marked})


@trace_bp.route('/api/agent-messages/read-all', methods=['POST'])
def api_agent_messages_read_all():
    """Mark every unread message read — the whole inbox, not just a loaded
    page. Body: {include_tests?: bool} (scope matches the unread badge)."""
    payload = request.get_json(silent=True) or {}
    include_tests = bool(payload.get('include_tests', False))
    marked = store.mark_all_read(include_tests=include_tests)
    _retire({'all': True, 'reason': 'read'})
    hub.broadcast_counts()
    return jsonify({'marked': marked})


@trace_bp.route('/api/agent-messages/<int:message_id>/ack', methods=['POST'])
def api_agent_messages_ack(message_id):
    acked = store.ack(message_id)
    _retire({'message_ids': [message_id], 'reason': 'read'})
    hub.broadcast_counts()
    return jsonify({'acked': acked})


@trace_bp.route('/api/agent-messages/<int:message_id>/dismiss', methods=['POST'])
def api_agent_messages_dismiss(message_id):
    dismissed = store.dismiss(message_id)
    # `hidden`, not `dismissed`: this is a human hiding a card, which is the
    # only escape from a banner whose session died mid-prompt. It closes the
    # surface but claims nothing about the agent, so the row must not be
    # painted "resumed".
    _retire({'message_ids': [message_id], 'reason': 'hidden'})
    hub.broadcast_counts()
    return jsonify({'dismissed': dismissed})


def _retire(payload: dict) -> None:
    """Tell every open stream a notification was handled here, so the toast or
    blocker banner clears in the tab that did *not* click it. In-process, so
    the hub is called directly — the loopback trigger is for other processes.

    `reason` says what actually happened, on two independent axes — whether
    the surface closes, and whether the agent was un-parked:

      read       the human acknowledged it. Toast closes; a blocker banner does
                 NOT, because acknowledging a question is not answering it
                 (`useLiveDecisions.js` records this trap being fixed once
                 before on the inbox's own decision surfaces).
      hidden     the human closed the card. Everything closes, but nothing is
                 claimed about the agent — no "resumed".
      dismissed  the condition itself is gone (the prompt was answered), which
                 only `store.dismiss_keyed` can know. Closes and reports
                 resumed.

    Anything else — including a missing reason — must fail CLOSED at the
    client: leave the blocker up. A banner wrongly shown is noise; a banner
    wrongly cleared silently loses a stopped agent.
    """
    hub.broadcast_event('resolved', payload)


@trace_bp.route('/api/agent-messages/<int:message_id>/pin', methods=['POST'])
def api_agent_messages_pin(message_id):
    payload = request.get_json(silent=True) or {}
    pinned = bool(payload.get('pinned', True))
    return jsonify({'ok': store.set_pinned(message_id, pinned)})
