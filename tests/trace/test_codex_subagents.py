"""Codex subagents: a child thread with its own rollout, paired to the
`spawn_agent` call that created it by thread id (not by content).

Fixtures: `spawn_parent.jsonl` / `spawn_child.jsonl`, a scrubbed codex-cli
0.166.0 run that spawned one subagent ("Reply with exactly the word PING.")."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

from lib.orm.engine import get_connection

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "codex"
SID = "01a19c1a-387e-7c92-a74c-0a383e82749e"
AGENT = "01a19c1a-5269-7313-94a0-516366bc7877"
SPAWN_CALL = "exec-67dee567-0f18-43f8-b808-1c73b31d16b5"


@pytest.fixture
def codex_home(tmp_path, monkeypatch):
    from lib.providers import registry
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("REGIN_TURN_TRACE_STATE_DIR", str(tmp_path / "seen"))
    # A developer's settings may pin `transcript_projects_dir` to the real
    # ~/.codex/sessions; the provider must read this tmp home instead.
    monkeypatch.setattr(registry, "_provider_overrides", lambda pid: {})
    day = tmp_path / ".codex" / "sessions" / "2026" / "11" / "02"
    day.mkdir(parents=True)
    main = day / f"rollout-2026-11-02T15-52-06-{SID}.jsonl"
    child = day / f"rollout-2026-11-02T15-52-13-{AGENT}.jsonl"
    shutil.copyfile(FIXTURES / "spawn_parent.jsonl", main)
    shutil.copyfile(FIXTURES / "spawn_child.jsonl", child)
    return SimpleNamespace(main=str(main), child=str(child))


def _spans(trace_id: str) -> list[dict]:
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT trace_id, span_id, name, agent_id, attributes, output_tokens, "
            "status_code, start_time, end_time, parent_id FROM session_spans "
            "WHERE trace_id = ? ORDER BY start_time, id", (trace_id,)).fetchall()
    finally:
        conn.close()
    return [{**dict(r), "attributes": json.loads(r["attributes"] or "{}")} for r in rows]


def _post_markers() -> None:
    """What the SubagentStart / SubagentStop hooks write: Codex's own role
    name as `agent_type`, the child thread id as `agent_id`."""
    from lib.hook_plugin import post_span
    for name in ("subagent.start", "subagent.stop"):
        post_span(trace_id=SID, name=name, start_time="2026-11-02T11:52:13.300000",
                  attributes={"agent_id": AGENT, "agent_type": "default"})


def _ingest_main_then_reconcile(*, with_hooks: bool = True) -> None:
    from hook_manager.handlers.turn_trace.entry import _ingest_transcript_usage
    from lib import hook_plugin
    from lib.providers.codex import CodexProvider
    from lib.trace.in_process_ingest import in_process_ingest
    provider = CodexProvider()
    hook_plugin.set_active_agent_type("codex")
    try:
        with in_process_ingest() as errors:
            if with_hooks:
                _post_markers()
            _ingest_transcript_usage(SID, provider.find_session_transcript(SID), None, provider)
            provider.reconcile_subagents(SID)
    finally:
        hook_plugin.set_active_agent_type(None)
    assert not errors


def test_subagent_hook_ingests_the_parent_rollout(codex_home):
    from lib.providers.codex import CodexProvider
    payload = SimpleNamespace(session_id=SID, raw={"transcript_path": codex_home.child,
                                                   "agent_id": AGENT})
    assert CodexProvider().resolve_transcript_path(payload) == codex_home.main
    assert CodexProvider().subagent_transcript_paths(codex_home.main) == [codex_home.child]


def _of(spans: list[dict], name: str, agent_id: str | None) -> list[dict]:
    return [s for s in spans if s["name"] == name and s["agent_id"] == agent_id]


def test_subagent_nests_under_its_spawn_call(codex_home):
    _ingest_main_then_reconcile()

    spans = _spans(SID)
    (start,) = _of(spans, "subagent.start", AGENT)
    assert start["attributes"]["launch_tool_use_id"] == SPAWN_CALL
    assert start["attributes"]["child_trace_id"] == f"sa-{AGENT}"

    (prompt,) = _of(spans, "prompt", AGENT)
    assert (prompt["span_id"], prompt["attributes"]["text"]) == (
        f"prompt-sa-{AGENT}", "Reply with exactly the word PING.")
    (reply,) = _of(spans, "assistant_response", AGENT)
    assert (reply["attributes"]["text"], reply["span_id"][:8]) == ("PING", "resp-sa-")

    (main_prompt,) = _of(spans, "prompt", None)
    assert main_prompt["attributes"]["text"].startswith("Spawn one subagent")
    main_replies = [s["attributes"].get("text") for s in _of(spans, "assistant_response", None)]
    assert "PING" not in main_replies


def test_subagent_spend_lands_on_its_stop_marker_not_turn_usage(codex_home):
    _ingest_main_then_reconcile()
    stop = next(s for s in _spans(SID) if s["name"] == "subagent.stop")
    assert stop["output_tokens"] > 0
    conn = get_connection()
    try:
        n = conn.execute("SELECT COUNT(*) FROM turn_usage WHERE trace_id = ?", (SID,)).fetchone()[0]
    finally:
        conn.close()
    assert n == 4  # the parent's four response_ids only


def test_a_rollout_that_names_another_parent_is_not_paired(codex_home):
    from lib.providers.codex import CodexProvider
    from lib.trace.codex_subagents import subagent_rollouts
    lines = Path(codex_home.child).read_text().splitlines()
    meta = json.loads(lines[0])
    meta["payload"]["source"]["subagent"]["thread_spawn"]["parent_thread_id"] = "someone-else"
    meta["payload"].pop("parent_thread_id", None)
    Path(codex_home.child).write_text("\n".join([json.dumps(meta), *lines[1:]]) + "\n")
    assert subagent_rollouts(CodexProvider(), codex_home.main) == []


def test_bulk_import_skips_subagent_rollouts(codex_home):
    from lib.providers.codex import CodexProvider
    from lib.trace.transcript_import import import_transcripts
    counts = import_transcripts(CodexProvider())
    assert counts == {"imported": 1, "empty": 1, "failed": 0}
    conn = get_connection()
    try:
        assert conn.execute("SELECT COUNT(*) FROM sessions WHERE trace_id = ?",
                            (AGENT,)).fetchone()[0] == 0
    finally:
        conn.close()


def test_reconcile_is_idempotent(codex_home, tmp_path):
    _ingest_main_then_reconcile()
    first = sorted((s["span_id"], s["name"]) for s in _spans(SID)
                   if not s["name"].startswith("subagent."))
    shutil.rmtree(tmp_path / "seen", ignore_errors=True)
    _ingest_main_then_reconcile()
    second = sorted((s["span_id"], s["name"]) for s in _spans(SID)
                    if not s["name"].startswith("subagent."))
    assert second == first


def test_subagent_rollout_tools_are_scoped_and_idempotent(codex_home):
    path = Path(codex_home.child)
    records = [json.loads(line) for line in path.read_text().splitlines()]
    user_index = next(i for i, row in enumerate(records)
                      if row.get('payload', {}).get('item', {}).get('type') == 'UserMessage')
    tool = {'timestamp': '2026-11-02T11:52:15.800Z', 'type': 'event_msg',
            'payload': {'type': 'item_completed', 'turn_id': 'child-turn',
                        'item': {'type': 'CommandExecution', 'id': 'child-exec',
                                 'command': 'echo child', 'status': 'completed',
                                 'aggregated_output': 'child', 'exit_code': 0}}}
    records.insert(user_index + 1, tool)
    path.write_text(''.join(json.dumps(row) + '\n' for row in records))
    _ingest_main_then_reconcile()
    child_tools = [s for s in _spans(SID)
                   if s['attributes'].get('tool_use_id') == 'child-exec']
    assert len(child_tools) == 1
    assert child_tools[0]['agent_id'] == AGENT
    assert child_tools[0]['attributes']['stdout'] == 'child'
    _ingest_main_then_reconcile()
    assert len([s for s in _spans(SID)
                if s['attributes'].get('tool_use_id') == 'child-exec']) == 1


def test_subagent_pending_tool_can_complete_on_a_later_scan(codex_home):
    from lib import hook_plugin
    from lib.providers.codex import CodexProvider
    from lib.trace.in_process_ingest import in_process_ingest
    from lib.trace.merge import merge_spans

    path = Path(codex_home.child)
    record = {'timestamp': '2026-11-02T11:52:17.000Z', 'type': 'event_msg',
              'payload': {'type': 'item_started', 'turn_id': 'child-turn',
                          'item': {'type': 'CommandExecution', 'id': 'child-pending',
                                   'command': 'echo child', 'status': 'in_progress'}}}
    with path.open('a') as stream:
        stream.write(json.dumps(record) + '\n')
    _ingest_main_then_reconcile()
    pending = [s for s in _spans(SID) if s['attributes'].get('tool_use_id') == 'child-pending']
    assert len(pending) == 1 and pending[0]['agent_id'] == AGENT
    assert pending[0]['span_id'].startswith('pending-')
    record['payload']['type'] = 'item_completed'
    record['payload']['item'].update(status='completed', exit_code=0, aggregated_output='child')
    with path.open('a') as stream:
        stream.write(json.dumps(record) + '\n')
    hook_plugin.set_active_agent_type('codex')
    try:
        with in_process_ingest() as errors:
            CodexProvider().reconcile_subagents(SID)
    finally:
        hook_plugin.set_active_agent_type(None)
    assert not errors
    merged = merge_spans(_spans(SID))
    tools = [s for s in merged if s['attributes'].get('tool_use_id') == 'child-pending']
    assert len(tools) == 1
    assert tools[0]['agent_id'] == AGENT
    assert tools[0]['attributes']['stdout'] == 'child'


def test_running_v2_subagent_uses_own_history_and_path_title(codex_home):
    from lib import hook_plugin
    from lib.providers.codex import CodexProvider
    from lib.trace.in_process_ingest import in_process_ingest
    from lib.trace.codex_transcript import user_prompts

    path = Path(codex_home.child)
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    meta = rows[0]
    meta['payload'].update(agent_path='/root/audit', subagent_history_start_ordinal=3)
    inherited = {'type': 'event_msg', 'payload': {'type': 'item_completed', 'item': {
        'type': 'UserMessage', 'id': 'inherited', 'content': [{'text': 'parent secret'}]}}}
    rows = [meta, inherited, *rows[1:]]
    for index, row in enumerate(rows):
        row['ordinal'] = index
    path.write_text(''.join(json.dumps(row) + '\n' for row in rows))
    hook_plugin.set_active_agent_type('codex')
    try:
        with in_process_ingest() as errors:
            hook_plugin.post_span(trace_id=SID, name='subagent.start',
                                  start_time='2026-11-02T11:52:13.300000',
                                  attributes={'agent_id': AGENT, 'agent_type': 'default'})
            CodexProvider().reconcile_subagents(SID, live=True)
    finally:
        hook_plugin.set_active_agent_type(None)
    assert not errors
    assert all(text != 'parent secret' for text, _, _ in user_prompts(str(path)))
    (start,) = _of(_spans(SID), 'subagent.start', AGENT)
    assert start['attributes']['description'] == 'audit'
    assert start['attributes']['prompt_preview'] == 'Reply with exactly the word PING.'
    assert _of(_spans(SID), 'assistant_response', AGENT)
    assert not _of(_spans(SID), 'subagent.stop', AGENT)


def _write_encrypted_child(codex_home):
    from lib.trace.codex_transcript import read_usage_codex, spawn_edges

    path = Path(codex_home.child)
    meta = json.loads(path.read_text().splitlines()[0])
    meta['payload'].update(agent_path='/root/audit', subagent_history_start_ordinal=3)
    rows = [meta,
            {'type': 'session_meta', 'payload': {'id': SID}},
            {'type': 'event_msg', 'payload': {'type': 'item_completed', 'item': {
                'type': 'SubAgentActivity', 'id': 'inherited-spawn', 'kind': 'started',
                'agent_thread_id': 'not-a-child'}}},
            {'type': 'event_msg', 'payload': {'type': 'task_started', 'turn_id': 'child-turn'}},
            {'type': 'response_item', 'payload': {'type': 'agent_message', 'author': '/root',
                'recipient': '/root/audit', 'content': [{'type': 'encrypted_content',
                                                      'encrypted_content': 'unreadable'}]}},
            {'type': 'event_msg', 'payload': {'type': 'item_completed', 'item': {
                'type': 'AgentMessage', 'id': 'own-reply', 'content': [{'text': 'own answer'}]}}}]
    for index, row in enumerate(rows):
        row.update(ordinal=index, timestamp='2026-11-02T11:52:14.000Z')
    path.write_text(''.join(json.dumps(row) + '\n' for row in rows))
    assert spawn_edges(str(path)) == []
    assert read_usage_codex(str(path)).turns


def _assert_launch_prompt(attrs, launch_call):
    if launch_call == SPAWN_CALL:
        assert attrs['prompt_unavailable'] is False
        assert attrs['prompt'] == 'Review the exact launch prompt. ' * 30
        assert attrs['prompt_preview'] == attrs['prompt'][:500]
    else:
        assert attrs['prompt_unavailable'] is True
        assert 'prompt_preview' not in attrs


@pytest.mark.parametrize('launch_call', [None, SPAWN_CALL, 'another-call'])
def test_running_v2_encrypted_prompt_keeps_identity_without_inherited_work(codex_home, launch_call):
    from lib import hook_plugin
    from lib.providers.codex import CodexProvider
    from lib.trace.in_process_ingest import in_process_ingest

    _write_encrypted_child(codex_home)
    hook_plugin.set_active_agent_type('codex')
    try:
        with in_process_ingest() as errors:
            hook_plugin.post_span(trace_id=SID, name='subagent.start',
                                  start_time='2026-11-02T11:52:13.300000',
                                  attributes={'agent_id': AGENT, 'agent_type': 'default'})
            if launch_call:
                hook_plugin.post_span(
                    trace_id=SID, name='tool.collaborationspawn_agent',
                    start_time='2026-11-02T11:52:13.200000',
                    attributes={'tool_use_id': launch_call,
                                'collaboration_operation': 'spawn_agent',
                                'collaboration_message': 'Review the exact launch prompt. ' * 30})
            CodexProvider().reconcile_subagents(SID, live=True)
            first = _spans(SID)
            CodexProvider().reconcile_subagents(SID, live=True)
    finally:
        hook_plugin.set_active_agent_type(None)
    assert not errors
    assert _spans(SID) == first
    (start,) = _of(first, 'subagent.start', AGENT)
    assert start['attributes']['description'] == 'audit'
    _assert_launch_prompt(start['attributes'], launch_call)
    (reply,) = _of(first, 'assistant_response', AGENT)
    assert reply['attributes']['text'] == 'own answer'


def test_subagent_string_source_with_top_level_parent_reconciles(codex_home):
    path = Path(codex_home.child)
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    rows[0]['payload']['source'] = 'subagent'
    path.write_text(''.join(json.dumps(row) + '\n' for row in rows))
    _ingest_main_then_reconcile()
    (start,) = _of(_spans(SID), 'subagent.start', AGENT)
    assert start['attributes']['description'] == 'Chandrasekhar'
    assert start['attributes']['prompt_preview'] == 'Reply with exactly the word PING.'


def test_codex_rollout_agent_restarts_without_lifecycle_hooks(codex_home):
    path = Path(codex_home.main)
    meta = json.loads(path.read_text().splitlines()[0])

    def event(kind, call_id, minute):
        return {'type': 'event_msg', 'timestamp': f'2026-11-02T11:{minute}:00Z',
                'payload': {'type': 'item_completed', 'item': {
                    'type': 'SubAgentActivity', 'id': call_id, 'kind': kind,
                    'agent_thread_id': AGENT, 'agent_path': '/root/reviewer'}}}

    followup = {'type': 'response_item', 'payload': {'type': 'function_call',
                'namespace': 'collaboration', 'name': 'followup_task', 'call_id': 'resume',
                'arguments': '{"target":"/root/reviewer","message":"Review the follow-up."}'}}
    records = [meta, event('started', 'launch', 51), event('completed', 'result', 52),
               followup, event('interacted', 'resume', 53)]
    path.write_text('\n'.join(map(json.dumps, records)) + '\n')
    _ingest_main_then_reconcile(with_hooks=False)
    spans = _spans(SID)
    first, resumed = _of(spans, 'subagent.start', AGENT)
    (first_stop,) = _of(spans, 'subagent.stop', AGENT)
    assert first['attributes']['launch_tool_use_id'] == 'launch'
    assert resumed['attributes']['agent_segment_prompt'] == 'Review the follow-up.'
    assert first['start_time'] < first_stop['start_time'] < resumed['start_time']

    with path.open('a') as stream:
        stream.write(json.dumps(event('completed', 'resumed-result', 54)) + '\n')
    _ingest_main_then_reconcile(with_hooks=False)
    _ingest_main_then_reconcile(with_hooks=False)
    spans = _spans(SID)
    assert len(_of(spans, 'subagent.start', AGENT)) == 2
    first_stop, last_stop = _of(spans, 'subagent.stop', AGENT)
    from lib.trace.codex_transcript import read_usage_codex
    assert first_stop['output_tokens'] is None
    assert last_stop['output_tokens'] == read_usage_codex(codex_home.child).output_tokens
    assert _of(spans, 'assistant_response', AGENT)


def _mail(message_id, sender, recipient):
    return {'type': 'response_item', 'payload': {
        'type': 'agent_message', 'id': message_id, 'author': sender, 'recipient': recipient,
        'content': [{'type': 'input_text', 'text': '已核对。'}]}}


def _notice(thread, body):
    return {'type': 'event_msg', 'payload': {'type': 'item_completed', 'thread_id': thread,
            'item': {'type': 'McpToolCall', 'id': 'notice-call', 'server': 'send-to-user',
                     'tool': 'send_to_user', 'arguments': {'message': body, 'title': '核对进度'},
                     'status': 'completed', 'result': {'content': [
                         {'type': 'text', 'text': 'delivered'}]}}}}


def _add_replay_records(path, own_mail, notice, inherited=None):
    path = Path(path)
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    if inherited:
        rows.insert(1, inherited.copy())
        rows[0]['payload']['subagent_history_start_ordinal'] = 2
    rows.extend([own_mail, notice])
    for ordinal, row in enumerate(rows):
        row['ordinal'] = ordinal
        row.setdefault('timestamp', '2026-11-02T11:52:18.000Z')
    path.write_text('\n'.join(map(json.dumps, rows)) + '\n')


def _assert_replayed_mail(spans):
    mail = [(s['agent_id'], a['tool_use_id'], a['collaboration_sender'],
             a['collaboration_recipients'], a['collaboration_message'])
            for s in spans if (a := s['attributes']).get('collaboration_operation') == 'agent_message']
    assert sorted(mail, key=lambda row: row[1]) == [
        (AGENT, 'child-mail', '/root', ['/root/reviewer'], '已核对。'),
        (None, 'parent-mail', '/root/reviewer', ['/root'], '已核对。')]


def _assert_replayed_notices(spans):
    notices = [s for s in spans if s['attributes'].get('tool_use_id') == 'notice-call']
    assert len(notices) == 2
    assert {(s['agent_id'], s['attributes']['user_message'],
             s['attributes']['user_message_title']) for s in notices} == {
        (None, '父线程进度', '核对进度'), (AGENT, '子线程进度', '核对进度')}
    assert all('delivered' in s['attributes']['output'] and s['status_code'] == 'OK'
               for s in notices)


@pytest.mark.parametrize('with_hook', [False, True], ids=['transcript', 'hook-first'])
def test_codex_message_replay_identity(codex_home, tmp_path, with_hook, flask_client):
    from lib.hook_plugin import post_span
    from lib.providers.codex import CodexProvider
    from lib.trace.in_process_ingest import in_process_ingest
    from lib.trace.merge import merge_spans
    from lib.trace.transcript_import import import_session

    parent_mail = _mail('parent-mail', '/root/reviewer', '/root')
    _add_replay_records(codex_home.main, parent_mail, _notice(SID, '父线程进度'))
    _add_replay_records(codex_home.child, _mail('child-mail', '/root', '/root/reviewer'),
                        _notice(AGENT, '子线程进度'), inherited=parent_mail)
    if with_hook:
        with in_process_ingest() as errors:
            post_span(trace_id=SID, name='tool.mcp__send_to_user__send_to_user',
                      span_id='hook-notice', start_time='2026-11-02T11:52:17',
                      attributes={'tool_use_id': 'notice-call', 'user_message': '父线程进度'})
        assert not errors

    provider = CodexProvider()
    for _ in range(2):
        assert import_session(provider, codex_home.main) == (SID, [])
        spans = merge_spans(_spans(SID))
        _assert_replayed_mail(spans)
        _assert_replayed_notices(spans)
        feed = flask_client.get(f'/api/sessions/{SID}/agent-messages').get_json()['messages']
        assert sorted((m['body'], m['title']) for m in feed) == [
            ('子线程进度', '核对进度'), ('父线程进度', '核对进度')]
        shutil.rmtree(tmp_path / 'seen', ignore_errors=True)
