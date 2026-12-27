"""Serve-time demotion of stuck PENDING blockers (lib/trace/merge.py).

A PENDING `tool.*` / `permission.request` / ask placeholder that the
stale-blocker sweep can't reach (it is NEWER than the last prompt) is
demoted at read time to a resolved-interrupted rendering (status ERROR +
`is_interrupt`) when Claude demonstrably moved on OR the session is
inactive. The golden invariant: a legitimately-running long tool on an
ACTIVE session is never demoted.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from lib.trace.merge import merge_spans


def _iso(dt: datetime) -> str:
    return dt.isoformat()


def _row(span_id, name, attrs, *, status='UNSET', start=None, tid='t1', id=1):
    return {
        'id': id, 'trace_id': tid, 'span_id': span_id, 'parent_id': None,
        'name': name, 'kind': 'internal',
        'start_time': start or '2026-04-18T12:00:00',
        'end_time': None, 'duration_ms': 0,
        'status_code': status, 'status_message': None,
        'attributes': attrs, 'turn_uuid': None,
    }


def _served(rows, **kw):
    return {s['span_id']: s for s in merge_spans(rows, **kw)}


# ── rule (a): same-agent moved on ────────────────────────────────

def test_demote_when_same_agent_moved_on():
    """A main PENDING tool with a later main assistant_response PAST THE GRACE
    → demoted (Claude produced more output, so the tool never resolved). The
    gap must exceed `_MOVED_ON_GRACE_SEC` (90s) so the backfill has had its
    shot at superseding a merely-lost PostToolUse first."""
    rows = [
        _row('pending-tu1', 'tool.Bash', {'tool_use_id': 'tu1'},
             status='PENDING', start='2026-04-18T12:00:00', id=1),
        _row('resp-1', 'assistant_response', {'text': 'moved on'},
             start='2026-04-18T12:03:00', id=2),
    ]
    served = _served(rows)
    demoted = served['pending-tu1']
    assert demoted['status_code'] == 'ERROR'
    assert demoted['attributes']['is_interrupt'] is True
    assert demoted['attributes']['interrupt_source'] == 'stale'


def test_no_demote_when_same_agent_moved_on_within_grace():
    """A same-agent response only 10s after the pending must NOT demote it: the
    grace window protects a merely-lost PostToolUse from a transient
    '⏹ interrupted' mislabel before the 60s transcript backfill can supersede
    it with the true OK span."""
    rows = [
        _row('pending-tu1', 'tool.Bash', {'tool_use_id': 'tu1'},
             status='PENDING', start='2026-04-18T12:00:00', id=1),
        _row('resp-1', 'assistant_response', {'text': 'moved on'},
             start='2026-04-18T12:00:10', id=2),
    ]
    served = _served(rows)  # no session_activity → active
    assert served['pending-tu1']['status_code'] == 'PENDING'
    assert 'is_interrupt' not in served['pending-tu1']['attributes']


def test_moved_on_only_counts_same_agent():
    """A SUBAGENT's later assistant_response must not demote a MAIN pending —
    the main tool may still be legitimately running."""
    rows = [
        _row('pending-tu1', 'tool.Bash', {'tool_use_id': 'tu1'},
             status='PENDING', start='2026-04-18T12:00:00', id=1),
        _row('resp-sub', 'assistant_response',
             {'text': 'subagent output', 'agent_id': 'a1'},
             start='2026-04-18T12:03:00', id=2),  # past grace, but different agent
    ]
    served = _served(rows)  # no session_activity → active
    assert served['pending-tu1']['status_code'] == 'PENDING'


# ── rule (b): session inactive + old pending ─────────────────────

def test_demote_when_session_ended_and_old():
    now = datetime(2026, 4, 18, 13, 0, 0)
    old = now - timedelta(seconds=120)
    rows = [_row('pending-tu2', 'tool.Bash', {'tool_use_id': 'tu2'},
                 status='PENDING', start=_iso(old), id=1)]
    served = _served(rows, session_activity={'status': 'ended', 'now': now})
    assert served['pending-tu2']['status_code'] == 'ERROR'
    assert served['pending-tu2']['attributes']['interrupt_source'] == 'stale'


def test_demote_when_session_stale_and_old():
    now = datetime(2026, 4, 18, 13, 0, 0)
    old = now - timedelta(seconds=200)
    last_seen = now - timedelta(seconds=1200)  # > INACTIVE_THRESHOLD
    rows = [_row('pending-tu3', 'tool.Bash', {'tool_use_id': 'tu3'},
                 status='PENDING', start=_iso(old), id=1)]
    served = _served(rows, session_activity={
        'status': 'active', 'last_seen': _iso(last_seen), 'now': now})
    assert served['pending-tu3']['status_code'] == 'ERROR'


# ── the human-blocker exemption from rule (b) ────────────────────

def test_never_demote_a_human_blocker_that_is_the_newest_span():
    """A permission gate / question the session is parked on stays PENDING no
    matter how long the human takes. Its own age IS the wait — demoting it
    rendered a live blocker as '⏹ interrupted' after 10 minutes, and left the
    switcher's 'needs you' verdict contradicting the span it points at."""
    now = datetime(2026, 4, 18, 13, 0, 0)
    blocked = now - timedelta(seconds=1200)
    for span_id, name in (('permreq-tu7', 'permission.request'),
                          ('pending-tu8', 'tool.AskUserQuestion'),
                          ('pending-tu9', 'tool.ExitPlanMode')):
        rows = [_row(span_id, name, {'tool_use_id': span_id},
                     status='PENDING', start=_iso(blocked), id=1)]
        served = _served(rows, session_activity={
            'status': 'active', 'last_seen': _iso(blocked), 'now': now})
        assert served[span_id]['status_code'] == 'PENDING', name
        assert 'is_interrupt' not in served[span_id]['attributes'], name


def test_human_blocker_still_demotes_once_the_session_moved_past_it():
    """The exemption is anchored to being the newest span its own agent wrote.
    A later span means the gate was answered and this row is genuinely stuck."""
    now = datetime(2026, 4, 18, 13, 0, 0)
    blocked = now - timedelta(seconds=1200)
    rows = [
        _row('permreq-tu10', 'permission.request', {'tool_use_id': 'tu10'},
             status='PENDING', start=_iso(blocked), id=1),
        _row('tool-after', 'tool.Bash', {'tool_use_id': 'tuA'}, status='OK',
             start=_iso(blocked + timedelta(seconds=30)), id=2),
    ]
    served = _served(rows, session_activity={
        'status': 'active', 'now': now,
        'last_seen': _iso(blocked + timedelta(seconds=30))})
    assert served['permreq-tu10']['status_code'] == 'ERROR'


def test_a_live_park_survives_a_last_seen_heartbeat():
    """`sessions.last_seen` is a heartbeat every ingest writer bumps — a
    transcript rescan, a backfill landing rows stamped in the past. Judging
    newest-ness by it demoted a question the agent was still blocked on ~2
    minutes after it was raised, and `/live` then offered no answer sheet for
    an agent that had not moved (trace d8c59c0e, feature #91)."""
    now = datetime(2026, 4, 18, 13, 0, 0)
    blocked = now - timedelta(seconds=54000)
    rows = [_row('pending-tu11', 'tool.AskUserQuestion',
                 {'tool_use_id': 'tu11'},
                 status='PENDING', start=_iso(blocked), id=1)]
    served = _served(rows, session_activity={
        'status': 'active', 'now': now,
        'last_seen': _iso(blocked + timedelta(seconds=113))})
    assert served['pending-tu11']['status_code'] == 'PENDING'
    assert 'is_interrupt' not in served['pending-tu11']['attributes']


def test_a_subagents_activity_does_not_demote_the_main_loops_park():
    """A parallel subagent keeps writing spans while the main agent is parked;
    its rows say nothing about the main loop's question."""
    now = datetime(2026, 4, 18, 13, 0, 0)
    blocked = now - timedelta(seconds=1200)
    rows = [
        _row('permreq-tu12', 'permission.request', {'tool_use_id': 'tu12'},
             status='PENDING', start=_iso(blocked), id=1),
        _row('sa-tool', 'tool.Bash', {'tool_use_id': 'tuS', 'agent_id': 'a1'},
             status='OK', start=_iso(blocked + timedelta(seconds=60)), id=2),
    ]
    served = _served(rows, session_activity={
        'status': 'active', 'now': now, 'last_seen': _iso(blocked)})
    assert served['permreq-tu12']['status_code'] == 'PENDING'


def test_human_blocker_demotes_on_an_ended_session():
    """`ended` overrides the exemption — the same rule `_main_phase` applies."""
    now = datetime(2026, 4, 18, 13, 0, 0)
    blocked = now - timedelta(seconds=1200)
    rows = [_row('permreq-tu11', 'permission.request', {'tool_use_id': 'tu11'},
                 status='PENDING', start=_iso(blocked), id=1)]
    served = _served(rows, session_activity={
        'status': 'ended', 'last_seen': _iso(blocked), 'now': now})
    assert served['permreq-tu11']['status_code'] == 'ERROR'


def test_a_stuck_tool_gets_no_blocker_exemption():
    """Nothing about a silent `tool.Bash` explains the session's silence, so
    rule (b) still reaches it."""
    now = datetime(2026, 4, 18, 13, 0, 0)
    stuck = now - timedelta(seconds=1200)
    rows = [_row('pending-tu12', 'tool.Bash', {'tool_use_id': 'tu12'},
                 status='PENDING', start=_iso(stuck), id=1)]
    served = _served(rows, session_activity={
        'status': 'active', 'last_seen': _iso(stuck), 'now': now})
    assert served['pending-tu12']['status_code'] == 'ERROR'


def test_no_demote_when_inactive_but_pending_too_fresh():
    """An ended session whose pending only just started (< 60s) is not yet
    demoted — the guard against calling a barely-started tool dead."""
    now = datetime(2026, 4, 18, 13, 0, 0)
    fresh = now - timedelta(seconds=10)
    rows = [_row('pending-tu4', 'tool.Bash', {'tool_use_id': 'tu4'},
                 status='PENDING', start=_iso(fresh), id=1)]
    served = _served(rows, session_activity={'status': 'ended', 'now': now})
    assert served['pending-tu4']['status_code'] == 'PENDING'


def test_session_end_span_demotes_prior_pending_immediately_without_clock_wait():
    """An explicit `session.end` span ingested AFTER a PENDING tool or
    permission request proves the session ended after the call began — demote
    immediately with zero 60s clock wait, while leaving any post-resume pending
    (higher id than session.end) untouched."""
    now = datetime(2026, 4, 18, 13, 0, 0)
    fresh = now - timedelta(seconds=5)
    rows = [
        _row('pending-tu-before', 'tool.Bash', {'tool_use_id': 'tuB'},
             status='PENDING', start=_iso(fresh), id=1),
        _row('permreq-before', 'permission.request', {'tool_use_id': 'tuP'},
             status='PENDING', start=_iso(fresh), id=2),
        _row('end-1', 'session.end', {}, status='OK', start=_iso(now), id=3),
        _row('pending-tu-after', 'tool.Bash', {'tool_use_id': 'tuA'},
             status='PENDING', start=_iso(now), id=4),
    ]
    served = _served(rows, session_activity={'status': 'active', 'now': now})

    assert served['pending-tu-before']['status_code'] == 'ERROR'
    assert served['pending-tu-before']['attributes']['is_interrupt'] is True
    assert served['permreq-before']['status_code'] == 'ERROR'
    assert served['pending-tu-after']['status_code'] == 'PENDING'


# ── golden invariant: never demote a live long tool ──────────────

def test_never_demote_running_long_tool_on_active_session():
    """A long-running tool (started 5000s ago) on an ACTIVE session with NO
    same-agent completion activity after it must stay PENDING."""
    now = datetime(2026, 4, 18, 13, 0, 0)
    started = now - timedelta(seconds=5000)
    last_seen = now - timedelta(seconds=3)  # session actively advancing
    rows = [_row('pending-tu5', 'tool.Bash', {'tool_use_id': 'tu5'},
                 status='PENDING', start=_iso(started), id=1)]
    served = _served(rows, session_activity={
        'status': 'active', 'last_seen': _iso(last_seen), 'now': now})
    assert served['pending-tu5']['status_code'] == 'PENDING'
    assert 'is_interrupt' not in served['pending-tu5']['attributes']


def test_demotion_does_not_mutate_input():
    rows = [
        _row('pending-tu6', 'tool.Bash', {'tool_use_id': 'tu6'},
             status='PENDING', start='2026-04-18T12:00:00', id=1),
        _row('resp-2', 'assistant_response', {'text': 'x'},
             start='2026-04-18T12:03:00', id=2),
    ]
    merge_spans(rows)
    assert rows[0]['status_code'] == 'PENDING'
    assert 'is_interrupt' not in rows[0]['attributes']


# ── rule (c): the agent never ran ────────────────────────────────

def test_a_side_fork_ask_is_demoted_on_an_active_session():
    """Defect #228: a side fork's AskUserQuestion placeholder is its agent's
    only span, so the newest-blocker exemption would hold it PENDING forever.
    Its agent never ran, so nobody can answer it."""
    now = datetime.now()
    rows = [_row('pending-fork', 'tool.AskUserQuestion',
                 {'tool_use_id': 'tuF', 'agent_id': 'fork1'},
                 status='PENDING', start=_iso(now), id=1)]
    served = _served(rows, session_activity={
        'status': 'active', 'last_seen': _iso(now),
        'never_ran': {('t1', 'fork1')}})
    assert served['pending-fork']['status_code'] == 'ERROR'


def test_a_started_agents_ask_is_not_demoted_by_rule_c():
    now = datetime.now()
    rows = [_row('pending-a1', 'tool.AskUserQuestion',
                 {'tool_use_id': 'tuA', 'agent_id': 'a1'},
                 status='PENDING', start=_iso(now), id=1)]
    served = _served(rows, session_activity={
        'status': 'active', 'last_seen': _iso(now),
        'never_ran': {('t1', 'fork1')}})
    assert served['pending-a1']['status_code'] == 'PENDING'


def _store(*rows):
    import sqlite3
    conn = sqlite3.connect(':memory:')
    conn.execute("CREATE TABLE session_spans (trace_id TEXT, span_id TEXT, "
                 "name TEXT, status_code TEXT, agent_id TEXT, attributes TEXT)")
    conn.executemany("INSERT INTO session_spans VALUES (?,?,?,?,?,'{}')", rows)
    return conn


def test_a_side_forks_pending_shell_marks_its_agent_never_ran():
    """Defect #250: the fork's placeholder is a `tool.Bash`, not a blocker —
    it rendered as a shell running for half an hour."""
    from lib.trace.pending_spans import never_ran_pending_agents
    conn = _store(('t1', 'pending-fork', 'tool.Bash', 'PENDING', 'fork1'))
    assert never_ran_pending_agents(conn, ['t1']) == {('t1', 'fork1')}


def test_a_started_agents_pending_shell_is_not_never_ran():
    from lib.trace.pending_spans import never_ran_pending_agents
    conn = _store(('t1', 'sa-start', 'subagent.start', 'OK', 'a1'),
                  ('t1', 'pending-a1', 'tool.Bash', 'PENDING', 'a1'),
                  ('t1', 'pending-main', 'tool.Bash', 'PENDING', None))
    assert never_ran_pending_agents(conn, ['t1']) == set()


# ── a call the owning live run still reports open ────────────────

def _parked_mcp_call(now):
    return [_row('pending-tool_isY65', 'tool.mcp__linear__authenticate',
                 {'tool_use_id': 'tool_isY65'}, status='PENDING',
                 start=_iso(now - timedelta(minutes=12)), id=1)]


def test_no_demote_for_a_call_the_live_run_reports_open():
    """A kimi ACP run parked on an MCP OAuth login goes silent past the
    inactive window, but its wire still names the call in progress."""
    now = datetime(2026, 10, 8, 4, 58)
    served = _served(_parked_mcp_call(now), session_activity={
        'status': 'active', 'last_seen': _iso(now - timedelta(minutes=12)),
        'now': now, 'open_tool_ids': {'tool_isY65'}})
    assert served['pending-tool_isY65']['status_code'] == 'PENDING'


def test_the_same_silence_demotes_once_the_run_no_longer_reports_it():
    now = datetime(2026, 10, 8, 4, 58)
    served = _served(_parked_mcp_call(now), session_activity={
        'status': 'active', 'last_seen': _iso(now - timedelta(minutes=12)),
        'now': now, 'open_tool_ids': set()})
    assert served['pending-tool_isY65']['status_code'] == 'ERROR'
