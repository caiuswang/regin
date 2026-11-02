import json

import pytest

from lib.trace.codex_transcript import read_usage_codex, spawn_edges


@pytest.mark.parametrize('generation', ['legacy', 'item'])
@pytest.mark.parametrize('recipients', [[], ['a'], ['a', 'b']])
def test_collaboration_message_keeps_identity_and_route(tmp_path, generation, recipients):
    path = tmp_path / 'rollout.jsonl'
    records = [{'type': 'session_meta', 'payload': {'id': 'sender'}}]
    _RECORD_BUILDERS[generation](records, recipients)
    path.write_text('\n'.join(json.dumps(record) for record in records))
    spans = read_usage_codex(str(path)).tool_spans
    assert len(spans) == 1
    attrs = spans[0]['attributes']
    assert attrs['collaboration_operation'] == 'send_message'
    assert attrs['collaboration_message'] == 'Please review **this**.'
    assert attrs['collaboration_recipients'] == (recipients if generation == 'item' else recipients[:1])
    assert spans[0]['name'] == ('tool.send_message' if generation == 'item' else 'tool.collaboration.send_message')
    assert spawn_edges(str(path)) == []


def test_non_collaboration_tool_does_not_gain_message_metadata():
    from lib.trace.codex_collaboration import collaboration_attrs
    assert collaboration_attrs('mcp__mail__send_message', {'message': 'hello'}) == {}


@pytest.mark.parametrize('prefix', ['', 'collaboration.', 'collaboration__', 'collaboration'])
@pytest.mark.parametrize('operation', ['spawn_agent', 'followup_task', 'wait_agent', 'interrupt_agent', 'close_agent'])
def test_collaboration_operations_preserve_target(operation, prefix):
    from lib.trace.codex_collaboration import collaboration_attrs
    attrs = collaboration_attrs(prefix + operation, {'target': 'reviewer'})
    assert attrs == {'collaboration_operation': operation, 'collaboration_recipients': ['reviewer']}


def _item_records(records, recipients):
    for event, data in [('item_started', {}), ('item_completed', {
        'sender_thread_id': 'sender', 'receiver_thread_ids': recipients,
        'prompt': 'Please review **this**.', 'status': 'completed',
    })]:
        records.append({'type': 'event_msg', 'payload': {'type': event, 'item': {
            'id': 'message', 'type': 'CollabAgentToolCall', 'tool': 'send_message', **data,
        }}})


def _legacy_records(records, recipients):
    records.extend([
        {'type': 'response_item', 'payload': {'type': 'function_call', 'call_id': 'message',
            'name': 'collaboration.send_message', 'arguments': json.dumps({
                'target': recipients[0] if recipients else None,
                'message': 'Please review **this**.',
            })}},
        {'type': 'response_item', 'payload': {'type': 'function_call_output',
            'call_id': 'message', 'output': '{"ok":true}'}},
    ])


_RECORD_BUILDERS = {'item': _item_records, 'legacy': _legacy_records}
