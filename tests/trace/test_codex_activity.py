"""Codex multi-agent activity records preserve the child-thread identity."""

import json

from lib.trace.codex_transcript import read_usage_codex, spawn_edges


def test_subagent_activity_links_only_the_start_event(tmp_path):
    path = tmp_path / 'rollout.jsonl'
    records = [
        {'type': 'session_meta', 'payload': {'id': 'parent'}},
        {'type': 'event_msg', 'payload': {'type': 'item_completed', 'item': {
            'type': 'UserMessage', 'id': 'prompt', 'content': [{'text': '检查'}],
        }}},
    ]
    for call_id, kind in [('spawn-call', 'started'), ('message-call', 'interacted')]:
        records.append({'type': 'event_msg', 'payload': {'type': 'item_completed', 'item': {
            'type': 'SubAgentActivity', 'id': call_id, 'kind': kind,
            'agent_thread_id': 'child', 'agent_path': '/root/audit',
            'model': 'gpt-6.1-sol', 'reasoning_effort': 'medium',
        }}})
    path.write_text('\n'.join(json.dumps(r) for r in records))

    assert spawn_edges(str(path)) == [('spawn-call', 'child')]
    usage = read_usage_codex(str(path))
    assert [s['name'] for s in usage.tool_spans] == ['tool.spawn_agent', 'tool.agent_activity']
    spawn = usage.tool_spans[0]['attributes']
    assert spawn['agent_ids'] == ['child']
    assert json.loads(spawn['output']) == {'agent_id': 'child', 'agent_path': '/root/audit'}
    assert 'SubAgentActivity' not in str(usage.tool_spans)


def test_same_call_keeps_public_message_and_recorded_failure(tmp_path):
    path = tmp_path / 'rollout.jsonl'
    item = {'type': 'CollabAgentToolCall', 'id': 'send', 'tool': 'send_message',
            'status': 'failed', 'message': '公开指令', 'error': '目标已关闭'}
    activity = {'type': 'SubAgentActivity', 'id': 'send', 'kind': 'interacted',
                'agent_path': '/root/audit', 'message': 'gAAAA' + 'A' * 100}
    for first, last in [(item, activity), (activity, item)]:
        records = [{'type': 'session_meta', 'payload': {'id': 'parent'}},
                   *({'type': 'event_msg', 'payload': {'type': 'item_completed', 'item': i}}
                     for i in [first, last])]
        path.write_text('\n'.join(map(json.dumps, records)))
        span, = read_usage_codex(str(path)).tool_spans
        attrs = span['attributes']
        assert span['name'] == 'tool.send_message'
        assert attrs['collaboration_message'] == '公开指令'
        assert attrs['collaboration_recipients'] == ['/root/audit']
        assert (attrs['status'], attrs['output']) == ('failed', '目标已关闭')


def test_reread_replaces_cached_send_with_identity_only_activity(tmp_path, monkeypatch):
    from hook_manager.handlers.turn_trace import transcript_tool_spans
    from lib.providers.codex import CodexProvider
    from lib.trace.transcript_import import import_session
    from tests.trace.test_codex_transcript import _spans

    monkeypatch.setenv('REGIN_TURN_TRACE_STATE_DIR', str(tmp_path / 'seen'))
    sid = '10000000-0000-4000-8000-000000000033'
    path = tmp_path / 'rollout.jsonl'
    records = [
        {'type': 'session_meta', 'payload': {'id': sid}},
        {'type': 'event_msg', 'payload': {'type': 'item_completed', 'item': {
            'type': 'UserMessage', 'id': 'prompt', 'content': [{'text': '检查活动'}]}}},
        {'type': 'event_msg', 'payload': {'type': 'item_completed', 'item': {
            'type': 'CollabAgentToolCall', 'tool': 'send_message', 'id': 'interaction'}}},
    ]

    def reread():
        path.write_text('\n'.join(json.dumps(dict(row, timestamp='2026-01-01T00:00:00Z'))
                                  for row in records))
        assert import_session(CodexProvider(), str(path)) == (sid, [])
        span, = [s for s in _spans(sid) if s['attributes'].get('tool_use_id') == 'interaction']
        return span

    with monkeypatch.context() as old_cache:
        old_cache.setattr(transcript_tool_spans, '_cache_key', lambda spec: spec['span_id'])
        previous = reread()
        assert previous['name'] == 'tool.send_message'
    records[-1]['payload']['item'] = {'type': 'SubAgentActivity', 'kind': 'interacted',
                                      'id': 'interaction', 'agent_path': '/root/audit'}
    updated = reread()
    assert (updated['span_id'], updated['name']) == (previous['span_id'], 'tool.agent_activity')
    assert updated['attributes']['collaboration_recipients'] == ['/root/audit']
