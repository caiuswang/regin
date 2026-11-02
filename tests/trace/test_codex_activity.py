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
    assert [s['name'] for s in usage.tool_spans] == ['tool.spawn_agent', 'tool.send_message']
    spawn = usage.tool_spans[0]['attributes']
    assert spawn['agent_ids'] == ['child']
    assert json.loads(spawn['output']) == {'agent_id': 'child', 'agent_path': '/root/audit'}
    assert 'SubAgentActivity' not in str(usage.tool_spans)
