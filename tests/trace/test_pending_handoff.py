"""Placeholder → resolved handoff, post-refactor.

The store is now APPEND-ONLY: ingest never deletes or promotes rows, so a
live PENDING placeholder and its resolved counterpart coexist in
`session_spans`. All dedup/supersession moved to the pure serve-time
`merge_spans` (lib/trace/merge.py), which drops the superseded placeholder
at read time. These tests cover both halves:

  * ingest stays append-only and counts pending placeholders toward no
    aggregate (reserved id prefixes are skipped);
  * `merge_spans` is the golden spec for which row wins when a placeholder
    and its resolution are both present in a window.
"""

from __future__ import annotations

import sqlite3

import pytest

from lib.trace.merge import merge_spans
from lib.trace.pending_spans import (
    perm_pending_id,
    prompt_placeholder_id,
    tool_pending_id,
)


# ── merge_spans: pure dedup spec (no DB) ─────────────────────────

def _row(span_id, name, attrs, *, status='UNSET', tid='t1', id=1, parent_id=None):
    return {
        'id': id, 'trace_id': tid, 'span_id': span_id, 'parent_id': parent_id,
        'name': name, 'kind': 'internal',
        'start_time': '2026-04-18T12:00:00', 'end_time': '2026-04-18T12:00:00',
        'duration_ms': 0, 'status_code': status, 'status_message': None,
        'attributes': attrs, 'turn_uuid': None,
    }


def _survivors(rows):
    return {s['span_id'] for s in merge_spans(rows)}


def test_merge_anchor_supersedes_prompt_placeholder():
    pid = prompt_placeholder_id('t1', 'hello world')
    rows = [
        _row(pid, 'prompt', {'text': 'hello world', 'live_placeholder': True},
             status='PENDING', id=1),
        _row('prompt-abcdef0123456', 'prompt', {'text': 'hello world'}, id=2),
    ]
    assert _survivors(rows) == {'prompt-abcdef0123456'}


def test_merge_keeps_in_flight_placeholder_with_no_anchor_yet():
    """A placeholder whose real anchor hasn't landed survives — that's the
    in-flight prompt the live view must still show."""
    pid = prompt_placeholder_id('t1', 'still typing')
    rows = [_row(pid, 'prompt', {'text': 'still typing'}, status='PENDING', id=1)]
    assert _survivors(rows) == {pid}


def test_merge_drops_peer_message_placeholder_that_no_anchor_retires():
    """A hook placeholder stored for a subagent hand-back has no anchor to
    retire it; as the session's newest prompt it must still not survive as a
    user turn."""
    text = '<agent-message from="ad9feb5ec1d97688a">\n[Subagent hand-back] ok'
    peer = prompt_placeholder_id('t1', text)
    rows = [
        _row('prompt-abcdef0123456', 'prompt', {'text': 'fix it'}, id=1),
        _row(peer, 'prompt', {'text': text, 'live_placeholder': True},
             status='PENDING', id=2),
    ]
    assert _survivors(rows) == {'prompt-abcdef0123456'}


def test_merge_drops_main_placeholder_of_a_subagent_prompt():
    """Codex fires a subagent's UserPromptSubmit under the parent session, so
    a stored placeholder for it sits unscoped on the parent while its anchor
    is the agent-scoped `prompt-sa-` row. It must not survive as a user turn."""
    text = '请对当前工作区做只读独立审查'
    agent = '01a1b006-7261-7a73-8a43-e921571a8495'
    placeholder = prompt_placeholder_id('t1', text)
    rows = [
        _row('prompt-abcdef0123456', 'prompt', {'text': 'fix it'}, id=1),
        _row('sa-start', 'subagent.start', {'agent_id': agent}, id=2),
        _row(placeholder, 'prompt', {'text': text, 'live_placeholder': True},
             status='PENDING', id=3),
        _row(f'prompt-sa-{agent}', 'prompt', {'text': text, 'agent_id': agent}, id=4),
    ]
    assert _survivors(rows) == {'prompt-abcdef0123456', 'sa-start', f'prompt-sa-{agent}'}


def test_merge_keeps_user_placeholder_a_subagent_relays_verbatim():
    """The user's placeholder predates the launch, so the relayed prompt's
    scoped anchor must not retire it mid-turn."""
    text = 'relay this exact request'
    placeholder = prompt_placeholder_id('t1', text)
    rows = [
        _row(placeholder, 'prompt', {'text': text}, status='PENDING', id=1),
        _row('sa-start', 'subagent.start', {'agent_id': 'child'}, id=2),
        _row('prompt-sa-child', 'prompt', {'text': text, 'agent_id': 'child'}, id=3),
    ]
    assert placeholder in _survivors(rows)


def test_merge_keeps_user_placeholder_beside_a_different_subagent_prompt():
    placeholder = prompt_placeholder_id('t1', 'next user turn')
    rows = [
        _row('sa-start', 'subagent.start', {'agent_id': 'child'}, id=1),
        _row('prompt-sa-child', 'prompt',
             {'text': 'review this', 'agent_id': 'child'}, id=2),
        _row(placeholder, 'prompt', {'text': 'next user turn'}, status='PENDING', id=3),
    ]
    assert placeholder in _survivors(rows)


def test_merge_pending_tool_superseded_by_resolved_tool():
    tu = 'toolu_abc123456789'
    rows = [
        _row(tool_pending_id(tu), 'tool.AskUserQuestion',
             {'tool_use_id': tu, 'live': True}, status='PENDING', id=1),
        _row('rand16hexabcdef0', 'tool.AskUserQuestion',
             {'tool_use_id': tu, 'answers': {'q': 'A'}}, id=2),
    ]
    assert _survivors(rows) == {'rand16hexabcdef0'}


def test_merge_pending_tool_superseded_by_deny_synth():
    tu = 'toolu_deny99999999'
    rows = [
        _row(tool_pending_id(tu), 'tool.AskUserQuestion', {'tool_use_id': tu},
             status='PENDING', id=1),
        _row(f'askdeny-{tu[:13]}', 'tool.AskUserQuestion',
             {'tool_use_id': tu, 'denied': True}, status='ERROR', id=2),
    ]
    assert tool_pending_id(tu) not in _survivors(rows)


def test_merge_permreq_superseded_by_granting_tool_via_tool_use_id():
    tu = 'toolu_grant1234567'
    rows = [
        _row(perm_pending_id(tu), 'permission.request', {'tool_use_id': tu},
             status='PENDING', id=1),
        _row('rand9', 'tool.Bash', {'tool_use_id': tu}, id=2),
    ]
    assert perm_pending_id(tu) not in _survivors(rows)


def test_merge_no_false_supersession_on_different_tool_use_id():
    pend = tool_pending_id('toolu_keepme1234567')
    rows = [
        _row(pend, 'tool.AskUserQuestion', {'tool_use_id': 'toolu_keepme1234567'},
             status='PENDING', id=1),
        _row('rand', 'tool.AskUserQuestion', {'tool_use_id': 'toolu_other7654321'}, id=2),
    ]
    assert pend in _survivors(rows)


def test_merge_permreq_without_tool_use_id_dropped_by_tool_name():
    """Claude Code's PermissionRequest payload has no tool_use_id, so the
    placeholder lands with a random id. It's correlated by tool_name when the
    granted tool resolves."""
    rows = [
        _row('rand-perm-1', 'permission.request', {'tool_name': 'Bash'},
             status='PENDING', id=1),
        _row('rand-bash-1', 'tool.Bash', {'tool_name': 'Bash', 'tool_use_id': 'toolu_x'}, id=2),
    ]
    assert 'rand-perm-1' not in _survivors(rows)


def test_merge_permreq_dropped_by_tool_name_from_span_name_fallback():
    rows = [
        _row('rand-perm-2', 'permission.request', {'tool_name': 'AskUserQuestion'},
             status='PENDING', id=1),
        _row('rand-auq', 'tool.AskUserQuestion', {}, id=2),  # no tool_name attr
    ]
    assert 'rand-perm-2' not in _survivors(rows)


def test_merge_permreq_dropped_by_permission_denied():
    rows = [
        _row('rand-perm-3', 'permission.request', {'tool_name': 'Edit'},
             status='PENDING', id=1),
        _row('deny-3', 'permission.denied', {'tool_name': 'Edit'}, status='ERROR', id=2),
    ]
    assert 'rand-perm-3' not in _survivors(rows)


def test_merge_permreq_kept_for_different_tool_name():
    rows = [
        _row('rand-perm-4', 'permission.request', {'tool_name': 'Bash'},
             status='PENDING', id=1),
        _row('rand-read', 'tool.Read', {'tool_name': 'Read'}, id=2),
    ]
    assert 'rand-perm-4' in _survivors(rows)


def test_merge_lone_pending_permission_not_self_dropped():
    rows = [_row('rand-perm-5', 'permission.request', {'tool_name': 'Bash'},
                 status='PENDING', id=1)]
    assert 'rand-perm-5' in _survivors(rows)


# ── one still-open gate → one row (gate_key pairing) ─────────────

def _gate_rows(key, *, tu='toolu_gate0000001', tool='AskUserQuestion',
               perm_attrs=None, tool_attrs=None, agent=None, tid='t1'):
    perm = {'tool_name': tool, 'gate_key': key,
            'options': [{'id': 'deny', 'label': 'Deny'}], **(perm_attrs or {})}
    pend = {'tool_name': tool, 'tool_use_id': tu, 'gate_key': key,
            **(tool_attrs or {})}
    if agent:
        perm['agent_id'] = pend['agent_id'] = agent
    return (
        _row(tool_pending_id(tu), f'tool.{tool}', pend, status='PENDING',
             tid=tid, id=1),
        _row('rand-perm-gate', 'permission.request', perm, status='PENDING',
             tid=tid, id=2),
    )


def test_merge_collapses_one_open_gate_into_the_request_row():
    """PreToolUse and PermissionRequest both announce one gated call. While the
    gate is open both are PENDING — the two cards the /live tail drew for a
    single parked question."""
    pend, perm = _gate_rows('deadbeef00000',
                            perm_attrs={'questions': [{'question': 'Scope?'}]},
                            tool_attrs={'questions': [{'question': 'Scope?'}]})
    merged = merge_spans([pend, perm])
    assert [s['span_id'] for s in merged] == ['rand-perm-gate']
    # The request survives, but keeps what only PreToolUse knew.
    assert merged[0]['attributes']['tool_use_id'] == 'toolu_gate0000001'


def test_merge_collapse_absorbs_without_overwriting_the_request():
    pend, perm = _gate_rows('deadbeef00001',
                            perm_attrs={'requested_permission': 'Run: git status'},
                            tool_attrs={'command_preview': 'git status',
                                        'requested_permission': 'stale'})
    merged = merge_spans([pend, perm])
    attrs = merged[0]['attributes']
    assert attrs['command_preview'] == 'git status'
    assert attrs['requested_permission'] == 'Run: git status'


def test_merge_leaves_ambiguous_gate_key_alone():
    """`gate_key` digests the call, so a session that runs `git status` twice
    reuses it. Two open candidates must pair NEITHER — binding one of two is
    the failure this guard exists to make impossible."""
    pend, perm = _gate_rows('deadbeef00002', tool='Bash')
    twin = _row(tool_pending_id('toolu_second00001'), 'tool.Bash',
                {'tool_name': 'Bash', 'tool_use_id': 'toolu_second00001',
                 'gate_key': 'deadbeef00002'}, status='PENDING', id=3)
    assert _survivors([pend, perm, twin]) == {
        pend['span_id'], 'rand-perm-gate', twin['span_id']}


def test_merge_repeat_of_the_same_call_pairs_only_the_open_one():
    """The same command a second time: the first call's rows are already
    retired by its resolved span, so the digest it shares with the second is
    never asked to tell them apart."""
    key = 'deadbeef00003'
    done_tu, open_tu = 'toolu_first000001', 'toolu_second00001'
    rows = [
        _row(tool_pending_id(done_tu), 'tool.Bash',
             {'tool_name': 'Bash', 'tool_use_id': done_tu, 'gate_key': key},
             status='PENDING', id=1),
        _row('rand-bash-done', 'tool.Bash',
             {'tool_name': 'Bash', 'tool_use_id': done_tu}, id=2),
        _row(tool_pending_id(open_tu), 'tool.Bash',
             {'tool_name': 'Bash', 'tool_use_id': open_tu, 'gate_key': key},
             status='PENDING', id=3),
        _row('rand-perm-open', 'permission.request',
             {'tool_name': 'Bash', 'gate_key': key}, status='PENDING', id=4),
    ]
    merged = merge_spans(rows)
    assert {s['span_id'] for s in merged} == {'rand-bash-done', 'rand-perm-open'}
    absorbed = next(s for s in merged if s['span_id'] == 'rand-perm-open')
    assert absorbed['attributes']['tool_use_id'] == open_tu


def test_merge_collapses_a_subagent_park():
    """A `permission.request` never carries an agent_id while its placeholder
    does, so the pair must not be keyed on one — a subagent's park has to
    collapse like anyone else's."""
    pend, perm = _gate_rows('deadbeef00004')
    pend['attributes']['agent_id'] = 'agent-a'
    assert _survivors([pend, perm]) == {'rand-perm-gate'}


def test_merge_collapsed_request_inherits_the_agents_identity():
    """A `permission.request` never carries an agent_id, so a subagent's park
    used to render in the MAIN scope. The placeholder it collapses knows which
    agent it belongs to."""
    pend, perm = _gate_rows('deadbeef00008')
    pend['attributes']['agent_id'] = 'agent-a'
    merged = merge_spans([pend, perm])
    assert [s['span_id'] for s in merged] == ['rand-perm-gate']
    assert merged[0]['attributes']['agent_id'] == 'agent-a'


def test_merge_one_agents_grant_does_not_retire_another_agents_park():
    """Two subagents parked on different calls of the same tool. The grant for
    A's call named it; B's park is a different call and must survive."""
    tu_a, tu_b = 'toolu_agentacall1', 'toolu_agentbcall1'
    rows = [
        _row(tool_pending_id(tu_a), 'tool.Bash',
             {'tool_name': 'Bash', 'tool_use_id': tu_a, 'agent_id': 'agent-a',
              'gate_key': 'aaaa000000001'}, status='PENDING', id=1),
        _row('rand-perm-a', 'permission.request',
             {'tool_name': 'Bash', 'gate_key': 'aaaa000000001'},
             status='PENDING', id=2),
        _row(tool_pending_id(tu_b), 'tool.Bash',
             {'tool_name': 'Bash', 'tool_use_id': tu_b, 'agent_id': 'agent-b',
              'gate_key': 'bbbb000000002'}, status='PENDING', id=3),
        _row('rand-perm-b', 'permission.request',
             {'tool_name': 'Bash', 'gate_key': 'bbbb000000002'},
             status='PENDING', id=4),
        _row('rand-bash-a-done', 'tool.Bash',
             {'tool_name': 'Bash', 'tool_use_id': tu_a}, id=5),
    ]
    survivors = _survivors(rows)
    assert 'rand-perm-a' not in survivors      # its own call resolved
    assert 'rand-perm-b' in survivors          # a different call, still parked


def test_merge_one_agents_denial_does_not_retire_another_agents_park():
    """The deny half of the same class: a `permission.denied` carries no
    tool_use_id, so it borrows one from the placeholder its gate_key points at
    rather than retiring every park on that tool."""
    tu_a, tu_b = 'toolu_denyacall01', 'toolu_denybcall01'
    rows = [
        _row(tool_pending_id(tu_a), 'tool.Bash',
             {'tool_name': 'Bash', 'tool_use_id': tu_a, 'agent_id': 'agent-a',
              'gate_key': 'dddd000000001'}, status='PENDING', id=1),
        _row('rand-perm-a', 'permission.request',
             {'tool_name': 'Bash', 'gate_key': 'dddd000000001'},
             status='PENDING', id=2),
        _row(tool_pending_id(tu_b), 'tool.Bash',
             {'tool_name': 'Bash', 'tool_use_id': tu_b, 'agent_id': 'agent-b',
              'gate_key': 'eeee000000002'}, status='PENDING', id=3),
        _row('rand-perm-b', 'permission.request',
             {'tool_name': 'Bash', 'gate_key': 'eeee000000002'},
             status='PENDING', id=4),
        _row('deny-a', 'permission.denied',
             {'tool_name': 'Bash', 'gate_key': 'dddd000000001'},
             status='ERROR', id=5),
    ]
    survivors = _survivors(rows)
    assert 'rand-perm-a' not in survivors      # the denied call
    assert 'rand-perm-b' in survivors          # a different agent, still parked


def test_merge_denial_still_retires_a_request_it_cannot_name():
    """`permission.denied` carries no tool_use_id, so a call-scoped rule alone
    would leave the denied park standing until the next prompt."""
    tu = 'toolu_deniedcall1'
    rows = [
        _row(tool_pending_id(tu), 'tool.Bash',
             {'tool_name': 'Bash', 'tool_use_id': tu, 'gate_key': 'cccc00000003'},
             status='PENDING', id=1),
        _row('rand-perm-denied', 'permission.request',
             {'tool_name': 'Bash', 'gate_key': 'cccc00000003'},
             status='PENDING', id=2),
        _row('deny-row', 'permission.denied', {'tool_name': 'Bash'},
             status='ERROR', id=3),
    ]
    assert 'rand-perm-denied' not in _survivors(rows)


def test_merge_refuses_two_agents_parked_on_the_identical_call():
    """Two agents blocked on the same call are two candidates for one key, so
    neither pairs — the one-candidate rule is what the agent term would have
    bought, without breaking the subagent case above."""
    pend_a, perm = _gate_rows('deadbeef00007')
    pend_b = _row(tool_pending_id('toolu_agentb00001'), 'tool.AskUserQuestion',
                  {'tool_name': 'AskUserQuestion', 'agent_id': 'agent-b',
                   'tool_use_id': 'toolu_agentb00001',
                   'gate_key': 'deadbeef00007'}, status='PENDING', id=3)
    assert _survivors([pend_a, pend_b, perm]) == {
        pend_a['span_id'], pend_b['span_id'], 'rand-perm-gate'}


def test_merge_does_not_collapse_across_traces():
    pend, _ = _gate_rows('deadbeef00005', tid='t1')
    _, perm = _gate_rows('deadbeef00005', tid='t2')
    assert _survivors([pend, perm]) == {pend['span_id'], 'rand-perm-gate'}


def test_merge_leaves_rows_without_a_gate_key_untouched():
    """Rows recorded before the key existed keep the old two-row behavior —
    nothing is paired on a guess."""
    rows = [
        _row('pending-toolu_old1', 'tool.AskUserQuestion',
             {'tool_name': 'AskUserQuestion', 'tool_use_id': 'toolu_old1'},
             status='PENDING', id=1),
        _row('rand-perm-old', 'permission.request',
             {'tool_name': 'AskUserQuestion'}, status='PENDING', id=2),
    ]
    assert _survivors(rows) == {'pending-toolu_old1', 'rand-perm-old'}


def test_merge_collapse_is_idempotent_and_pure():
    pend, perm = _gate_rows('deadbeef00006')
    raw = [pend, perm]
    once = merge_spans(raw)
    assert pend['attributes'].get('gate_key') == 'deadbeef00006'
    assert 'tool_use_id' not in perm['attributes']  # input never mutated
    assert [s['span_id'] for s in merge_spans(once)] == [s['span_id'] for s in once]


def test_merge_stale_pending_tool_dropped_by_later_prompt():
    """An interrupted AskUserQuestion/ExitPlanMode pending (never resolved) is
    dropped once a higher-id prompt lands — it blocked the session, so a new
    prompt means it's stale."""
    rows = [
        _row('pending-toolu_intr', 'tool.AskUserQuestion', {'tool_use_id': 'toolu_intr'},
             status='PENDING', id=1),
        _row('prompt-next00000', 'prompt', {'text': 'next'}, id=2),
    ]
    assert 'pending-toolu_intr' not in _survivors(rows)


def test_merge_stale_pending_permission_dropped_by_later_prompt():
    rows = [
        _row('rand-perm-stale', 'permission.request', {'tool_name': 'Bash'},
             status='PENDING', id=1),
        _row(prompt_placeholder_id('t1', 'hi'), 'prompt', {'text': 'hi'},
             status='PENDING', id=2),
    ]
    assert 'rand-perm-stale' not in _survivors(rows)


def test_merge_keeps_current_turn_pending_tool():
    """A pending tool created AFTER the latest prompt (higher id) is the active
    turn's own blocker and must survive."""
    rows = [
        _row('prompt-cur000000', 'prompt', {'text': 'current'}, id=1),
        _row('pending-toolu_cur', 'tool.AskUserQuestion', {'tool_use_id': 'toolu_cur'},
             status='PENDING', id=2),
    ]
    assert 'pending-toolu_cur' in _survivors(rows)


def test_merge_keeps_pending_tool_when_no_prompt_present():
    rows = [
        _row('pending-toolu_keep', 'tool.AskUserQuestion', {'tool_use_id': 'toolu_keep'},
             status='PENDING', id=1),
        _row('rand-bash', 'tool.Bash', {'tool_use_id': 'toolu_other'}, id=2),
    ]
    assert 'pending-toolu_keep' in _survivors(rows)


def test_merge_drops_stray_prompt_placeholder_below_newer_prompt():
    """A client-only command (/workflows) leaves a `promptlive-` prompt
    placeholder that no model turn backs. A later prompt makes it stale —
    subsumes the old reconcile_prompt_spans deletion."""
    rows = [
        _row('promptlive-workflows1', 'prompt', {'text': '/workflows'},
             status='PENDING', id=1),
        _row('prompt-realnext00000', 'prompt', {'text': 'real next'}, id=2),
    ]
    sv = _survivors(rows)
    assert 'promptlive-workflows1' not in sv
    assert 'prompt-realnext00000' in sv


def test_merge_slash_command_expansion_transferred_to_resolved_anchor():
    """A slash command (`/goal-verified`) yields TWO prompt rows: a resolved
    `prompt-<uuid>` anchor carrying only the 14-char `/command` echo, and a
    PENDING `promptlive-` placeholder carrying the full expansion. A later
    turn's prompt would otherwise make the placeholder stale and drop the
    expansion. Instead exactly the resolved anchor survives for turn 1, status
    OK, now carrying the FULL expansion text."""
    expansion = '/goal-verified # Roadmap — refactor the current session ' + 'x' * 2000
    ph = prompt_placeholder_id('t1', expansion)
    rows = [
        _row(ph, 'prompt', {'text': expansion, 'live_placeholder': True},
             status='PENDING', id=1),
        _row('prompt-35cecf24cf68', 'prompt', {'text': '/goal-verified'},
             status='OK', id=2),
        _row('prompt-next00000000', 'prompt', {'text': 'merge it back to master'},
             status='OK', id=3),
    ]
    merged = merge_spans(rows)
    turn1 = [s for s in merged if s['span_id'] == 'prompt-35cecf24cf68']
    # the placeholder is gone; the resolved anchor is the sole turn-1 prompt
    assert ph not in {s['span_id'] for s in merged}
    assert len(turn1) == 1
    survivor = turn1[0]
    assert survivor['status_code'] == 'OK'
    assert survivor['attributes']['text'] == expansion
    assert len(survivor['attributes']['text']) > len('/goal-verified')
    # `chars` counts the text it ships with. Left at the anchor's own 14, the
    # reader's attribute rail contradicts the body beside it.
    assert survivor['attributes']['chars'] == len(expansion)


def test_merge_truncated_prompt_anchor_absorbs_full_placeholder_text():
    """A large prompt (e.g. an external-agent regenerate task) yields a resolved
    `prompt-<uuid>` anchor whose text was byte-capped with the `\n…[truncated]`
    marker at post time, plus a PENDING `promptlive-` placeholder holding the
    untruncated prompt. The anchor's first 512 chars hash identically to the
    placeholder (same prefix), so the supersession sweep would otherwise drop
    the placeholder and strand the 8 KiB view. Instead the anchor survives
    carrying the FULL text, marker gone."""
    full = '# Regin Topic Proposal Agent Task\n\n' + 'y' * 20000
    head = full[:8182]                       # the byte-capped prefix
    anchor_text = head + '\n…[truncated]'     # _PROMPT_ANCHOR_TRUNC_MARKER
    ph = prompt_placeholder_id('t1', full)
    rows = [
        _row(ph, 'prompt', {'text': full, 'live_placeholder': True},
             status='PENDING', id=1),
        _row('prompt-cafebabe0001', 'prompt', {'text': anchor_text, 'chars': len(full)},
             status='OK', id=2),
        _row('prompt-next00000000', 'prompt', {'text': 'a later prompt'},
             status='OK', id=3),
    ]
    merged = {s['span_id']: s for s in merge_spans(rows)}
    assert ph not in merged                       # placeholder absorbed + dropped
    survivor = merged['prompt-cafebabe0001']
    assert survivor['status_code'] == 'OK'
    assert survivor['attributes']['text'] == full     # full text, not the 8 KiB head
    assert not survivor['attributes']['text'].endswith('…[truncated]')


def test_merge_untruncated_prompt_placeholder_drops_normally():
    """A normal short prompt (anchor == placeholder text, no marker) is NOT an
    expansion anchor: the placeholder is dropped by the supersession sweep as
    before and no absorb copy is made."""
    text = 'just a short prompt'
    ph = prompt_placeholder_id('t1', text)
    rows = [
        _row(ph, 'prompt', {'text': text}, status='PENDING', id=1),
        _row('prompt-deadbeef0001', 'prompt', {'text': text}, status='OK', id=2),
        _row('prompt-next00000000', 'prompt', {'text': 'later'}, status='OK', id=3),
    ]
    merged = {s['span_id']: s for s in merge_spans(rows)}
    assert ph not in merged
    assert merged['prompt-deadbeef0001']['attributes']['text'] == text


def test_merge_two_distinct_slash_command_turns_do_not_cross_wire():
    """Two separate `/goal-verified` turns each pair their placeholder with
    their OWN nearest resolved anchor (by id), not the other turn's."""
    exp_a = '/goal-verified ' + 'A' * 100
    exp_b = '/goal-verified ' + 'B' * 200
    ph_a = prompt_placeholder_id('t1', exp_a)
    ph_b = prompt_placeholder_id('t1', exp_b)
    rows = [
        _row(ph_a, 'prompt', {'text': exp_a}, status='PENDING', id=1),
        _row('prompt-aaaaaaaaaaaa', 'prompt', {'text': '/goal-verified'},
             status='OK', id=2),
        _row(ph_b, 'prompt', {'text': exp_b}, status='PENDING', id=3),
        _row('prompt-bbbbbbbbbbbb', 'prompt', {'text': '/goal-verified'},
             status='OK', id=4),
        _row('prompt-laterzzzzzzz', 'prompt', {'text': 'later'}, status='OK', id=5),
    ]
    merged = {s['span_id']: s for s in merge_spans(rows)}
    assert ph_a not in merged and ph_b not in merged
    assert merged['prompt-aaaaaaaaaaaa']['attributes']['text'] == exp_a
    assert merged['prompt-bbbbbbbbbbbb']['attributes']['text'] == exp_b


def test_merge_two_placeholders_before_their_anchors_pair_one_to_one():
    """When BOTH placeholders are ingested before BOTH resolved anchors
    (id order ph_a, ph_b, anchor_a, anchor_b — a batch of two slash commands),
    each placeholder must still claim its OWN anchor. Without one-to-one
    claiming both placeholders would grab the earliest anchor and one expansion
    would be lost."""
    exp_a = '/goal-verified ' + 'A' * 100
    exp_b = '/goal-verified ' + 'B' * 200
    ph_a = prompt_placeholder_id('t1', exp_a)
    ph_b = prompt_placeholder_id('t1', exp_b)
    rows = [
        _row(ph_a, 'prompt', {'text': exp_a}, status='PENDING', id=1),
        _row(ph_b, 'prompt', {'text': exp_b}, status='PENDING', id=2),
        _row('prompt-aaaaaaaaaaaa', 'prompt', {'text': '/goal-verified'},
             status='OK', id=3),
        _row('prompt-bbbbbbbbbbbb', 'prompt', {'text': '/goal-verified'},
             status='OK', id=4),
        _row('prompt-laterzzzzzzz', 'prompt', {'text': 'later'}, status='OK', id=5),
    ]
    merged = {s['span_id']: s for s in merge_spans(rows)}
    assert ph_a not in merged and ph_b not in merged
    # earliest placeholder → earliest anchor; no cross-wire, no lost expansion
    assert merged['prompt-aaaaaaaaaaaa']['attributes']['text'] == exp_a
    assert merged['prompt-bbbbbbbbbbbb']['attributes']['text'] == exp_b


def test_merge_keeps_stray_prompt_placeholder_as_newest():
    """The newest prompt (no later prompt) is kept — it may be a genuine
    in-flight prompt, mirroring reconcile_prompt_spans' 'never delete the
    newest' guard."""
    rows = [_row('promptlive-current0001', 'prompt', {'text': '/workflows'},
                 status='PENDING', id=1)]
    assert 'promptlive-current0001' in _survivors(rows)


def test_merge_ceiling_drops_stray_prompt_newest_in_older_window():
    """In a scroll-up window the stray can be the newest prompt *in the
    window* — the global prompt_id_ceiling still marks it stale so it can't
    resurface mid-history."""
    rows = [_row('promptlive-stray00001', 'prompt', {'text': '/workflows'},
                 status='PENDING', id=3)]
    # window-local max is the stray itself (kept), but a later prompt exists
    # globally (ceiling=9) → dropped.
    assert {s['span_id'] for s in merge_spans(rows, prompt_id_ceiling=9)} == set()
    # no ceiling (whole-session read) → it's genuinely newest → kept.
    assert {s['span_id'] for s in merge_spans(rows)} == {'promptlive-stray00001'}


# ── ingest: append-only + counter discipline (DB) ────────────────

@pytest.fixture
def trace_db(tmp_path, monkeypatch):
    db_path = tmp_path / 'trace.db'
    import lib.orm.engine as db_module
    monkeypatch.setattr(db_module, 'DB_PATH', str(db_path))
    db_module.init_db()
    return str(db_path)


def _span(span_id, name, attrs, *, status='UNSET', tid='t1',
          start='2026-04-18T12:00:00'):
    span = {
        'trace_id': tid, 'span_id': span_id, 'name': name,
        'parent_id': None, 'kind': 'internal',
        'start_time': start, 'end_time': start,
        'duration_ms': 0, 'status_code': status, 'status_message': None,
        'attributes': attrs,
    }
    return (span, attrs)


def _ingest(rows):
    from lib.trace.trace_service import ingest_session_spans
    ingest_session_spans(rows)


def _exists(db, table, span_id, tid='t1'):
    conn = sqlite3.connect(db)
    try:
        n = conn.execute(
            f'SELECT COUNT(*) FROM {table} WHERE trace_id=? AND span_id=?',
            (tid, span_id),
        ).fetchone()[0]
        return n > 0
    finally:
        conn.close()


def _session_counter(db, col, tid='t1'):
    conn = sqlite3.connect(db)
    try:
        row = conn.execute(
            f'SELECT {col} FROM sessions WHERE trace_id=?', (tid,)
        ).fetchone()
        return row[0] if row else None
    finally:
        conn.close()


def _dbid(db, table, span_id, tid='t1'):
    conn = sqlite3.connect(db)
    try:
        row = conn.execute(
            f'SELECT id FROM {table} WHERE trace_id=? AND span_id=?',
            (tid, span_id),
        ).fetchone()
        return row[0] if row else None
    finally:
        conn.close()


def test_placeholder_and_anchor_coexist_append_only(trace_db):
    """Append-only: the placeholder is NOT deleted when the real anchor lands —
    both rows persist; the merge drops the placeholder at read time. Only the
    real anchor advances the prompts counter (the placeholder's reserved id
    prefix is skipped)."""
    pid = prompt_placeholder_id('t1', 'hello world')
    _ingest([_span(pid, 'prompt', {'text': 'hello world', 'live_placeholder': True},
                   status='PENDING')])
    ph_dbid = _dbid(trace_db, 'session_spans', pid)
    assert ph_dbid is not None

    _ingest([_span('prompt-abcdef0123456', 'prompt', {'text': 'hello world'})])
    # both rows still present in BOTH tables (no deletion, no promotion)
    assert _exists(trace_db, 'session_spans', pid)
    assert _exists(trace_db, 'session_spans', 'prompt-abcdef0123456')
    assert _exists(trace_db, 'session_trace_map', pid)
    assert _exists(trace_db, 'session_trace_map', 'prompt-abcdef0123456')
    # placeholder keeps its own row id (append-only, no in-place rewrite)
    assert _dbid(trace_db, 'session_spans', pid) == ph_dbid
    # only the real anchor counted toward prompts
    assert _session_counter(trace_db, 'prompts') == 1


def test_anchor_without_placeholder_inserts_normally(trace_db):
    _ingest([_span('prompt-noplaceholder', 'prompt', {'text': 'fresh prompt'})])
    assert _exists(trace_db, 'session_spans', 'prompt-noplaceholder')
    assert _exists(trace_db, 'session_trace_map', 'prompt-noplaceholder')


def test_anchor_reingest_does_not_duplicate(trace_db):
    """Re-ingesting an already-present anchor upserts in place by
    (trace_id, span_id) — no second row."""
    _ingest([_span('prompt-reingest0000', 'prompt', {'text': 'reingest me'})])
    _ingest([_span('prompt-reingest0000', 'prompt', {'text': 'reingest me'})])
    conn = sqlite3.connect(trace_db)
    n = conn.execute(
        "SELECT COUNT(*) FROM session_spans WHERE span_id='prompt-reingest0000'"
    ).fetchone()[0]
    conn.close()
    assert n == 1


def test_pending_placeholder_does_not_advance_counters(trace_db):
    pid = prompt_placeholder_id('t1', 'solo')
    _ingest([_span(pid, 'prompt', {'text': 'solo'}, status='PENDING')])
    assert _session_counter(trace_db, 'prompts') in (None, 0)


def test_paginated_older_window_drops_stray_prompt(trace_db):
    """Integration: a stray `/workflows` prompt placeholder does NOT resurface
    in a scroll-up (before_id) window where it's the newest anchor — the global
    prompt_id_ceiling threaded by fetch_session_paginated drops it. Guards the
    window-local-max gap that would otherwise leak the stray mid-history."""
    from lib.trace.trace_service.queries import fetch_session_paginated
    _ingest([_span('promptlive-strayold', 'prompt', {'text': '/workflows'},
                   status='PENDING', start='2026-04-18T12:00:00')])
    _ingest([_span('prompt-realnewer00', 'prompt', {'text': 'real'},
                   start='2026-04-18T12:00:05')])
    real_id = _dbid(trace_db, 'session_spans', 'prompt-realnewer00')
    # Scroll-up window: anchors older than the real prompt → only the stray.
    widened, _tree, _more, _ = fetch_session_paginated('t1', limit=10, before_id=real_id)
    assert 'promptlive-strayold' not in {s['span_id'] for s in widened}
