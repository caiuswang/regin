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


def test_codex_collaboration_merges_activity_with_message_details(tmp_path):
    from lib.trace.merge import merge_spans

    path = tmp_path / 'rollout.jsonl'
    records = [
        {'type': 'session_meta', 'payload': {'id': 'sender'}},
        {'type': 'response_item', 'payload': {'type': 'function_call', 'call_id': 'message',
            'namespace': 'collaboration', 'name': 'send_message',
            'arguments': '{"target":"/root/reviewer","message":"Review **literal** text."}'}},
        {'type': 'event_msg', 'payload': {'type': 'item_completed', 'item': {
            'type': 'SubAgentActivity', 'id': 'message', 'kind': 'interacted',
            'agent_path': '/root/reviewer', 'agent_thread_id': 'child'}}},
        {'type': 'response_item', 'payload': {'type': 'function_call_output',
            'call_id': 'message', 'output': ''}},
        {'type': 'response_item', 'payload': {'type': 'agent_message', 'id': 'incoming',
            'author': '/root/reviewer', 'recipient': '/root', 'content': [
                {'type': 'input_text', 'text': 'Ready for review.'},
                {'type': 'encrypted_content', 'encrypted_content': 'opaque-token'}]}},
    ]
    path.write_text('\n'.join(json.dumps({'timestamp': '2026-12-22T00:00:00Z', **r}) for r in records))
    outbound, inbound = read_usage_codex(str(path)).tool_spans
    echo = {**outbound, 'span_id': 'hook', 'name': 'tool.collaborationsend_message',
            'attributes': {'tool_use_id': 'message', 'collaboration_operation': 'send_message'}}
    spans = merge_spans([echo, outbound, inbound])
    sent, received = [s['attributes'] for s in spans]
    assert sent['collaboration_message'] == 'Review **literal** text.'
    assert sent['collaboration_recipients'] == ['/root/reviewer']
    assert received['collaboration_sender'] == '/root/reviewer'
    assert received['collaboration_recipients'] == ['/root']
    assert received['collaboration_message'] == 'Ready for review.'
    assert received['collaboration_message_encrypted']
    assert 'opaque-token' not in json.dumps(received)


def test_codex_background_cell_wait_updates_one_span(tmp_path):
    from lib.trace.merge import merge_spans

    path = tmp_path / 'rollout.jsonl'
    records = [
        {'type': 'session_meta', 'payload': {'id': 'main'}},
        {'type': 'token_usage_record', 'payload': {'response_id': 'first', 'usage': {}}},
    ]

    def emit(kind, **payload):
        records.append({'type': 'response_item', 'payload': {'type': kind, **payload}})

    def tools():
        path.write_text('\n'.join(map(json.dumps, records)))
        return read_usage_codex(str(path)).tool_spans

    emit('custom_tool_call', name='exec', call_id='launch')
    emit('custom_tool_call_output', call_id='launch', output='Script running with cell ID 42\n')
    emit('function_call', name='wait', call_id='other', arguments='{"cell_id":"41"}')
    emit('function_call_output', call_id='other', output='Script completed\n')
    emit('function_call', name='wait', call_id='wait-first', arguments='{"cell_id":"42"}')
    emit('function_call_output', call_id='wait-first', output='Script running with cell ID 42\n')
    (pending,) = tools()
    assert pending['status_code'] == 'PENDING'
    assert pending['attributes']['codex_cell_id'] == '42'
    assert merge_spans([{**pending, 'id': 1}], prompt_id_ceiling=2)[0]['span_id'] == pending['span_id']

    emit('function_call', name='wait', call_id='wait-final', arguments='{"cell_id":"42"}')
    emit('function_call_output', call_id='wait-final', output=[
        {'type': 'input_text', 'text': 'Script completed\nOutput:\n'},
        {'type': 'input_text', 'text': 'checks passed'}])
    (terminal,) = tools()
    assert terminal['status_code'] == 'OK'
    assert terminal['attributes']['status'] == 'completed'
    assert 'checks passed' in terminal['attributes']['output']
    assert terminal['attributes']['pending_span_id'] == pending['span_id']
    assert [s['span_id'] for s in merge_spans([pending, terminal])] == [terminal['span_id']]


def test_notice_aliases_keep_separate_threads():
    from lib.trace.alias import ORIGIN_KEY
    from lib.trace.merge import merge_spans

    parent = {'trace_id': 'parent', 'span_id': 'parent-call', 'status_code': 'OK',
              'start_time': '2026-12-22T00:00:00',
              'name': 'tool.mcp__send_to_user__send_to_user', ORIGIN_KEY: 'hook',
              'attributes': {'tool_use_id': 'notice', 'user_message': '父通知'}}
    echo = {**parent, 'trace_id': 'sdk-alias', 'span_id': 'sdk-call', ORIGIN_KEY: 'sdk',
            'name': 'tool.mcp__regin__send_to_user', 'attributes': {
                'tool_use_id': 'notice', 'user_message_title': '通知标题', 'output': 'delivered'}}
    combined, = merge_spans([parent, echo])
    assert combined['attributes']['user_message_title'] == '通知标题'
    assert combined['attributes']['user_message'] == '父通知'
    assert combined['attributes']['output'] == 'delivered'
    child = {**parent, 'span_id': 'child-call', ORIGIN_KEY: 'sdk', 'attributes': {
        'tool_use_id': 'notice', 'user_message': '子通知', 'agent_id': 'child'}}
    assert {s['attributes']['user_message'] for s in merge_spans([parent, child])} == {
        '父通知', '子通知'}


def test_cached_collaboration_keeps_public_twin():
    from lib.trace.merge import merge_spans

    cached = {'trace_id': 'parent', 'span_id': 'cached', 'status_code': 'OK',
              'name': 'tool.spawn_agent', 'start_time': '2026-12-22T00:00:00',
              'attributes': {'transcript_source': True, 'tool_use_id': 'spawn',
                             'collaboration_operation': 'spawn_agent',
                             'collaboration_message': 'gAAAA' + 'x' * 100}}
    cached_only, = merge_spans([cached])
    assert cached_only['attributes']['collaboration_message_encrypted']
    assert 'collaboration_message' not in cached_only['attributes']
    hook = {**cached, 'span_id': 'hook', 'attributes': {'tool_use_id': 'spawn',
            'collaboration_operation': 'spawn_agent', 'collaboration_message': '检查样本'}}
    combined, = merge_spans([cached, hook])
    assert combined['attributes']['collaboration_message'] == '检查样本'
    assert 'collaboration_message_encrypted' not in combined['attributes']


def test_same_call_public_prompt_survives_opaque_message():
    from lib.trace.codex_collaboration import collaboration_attrs

    attrs = collaboration_attrs('spawn_agent', {
        'message': 'gAAAA' + 'x' * 100, 'prompt': '公开任务'})
    assert attrs['collaboration_message'] == '公开任务'
    assert 'collaboration_message_encrypted' not in attrs


def test_mail_capture_caps_public_text_across_blocks(tmp_path):
    path = tmp_path / 'rollout.jsonl'
    opaque = 'gAAAA' + 'A' * 100
    records = [
        {'type': 'session_meta', 'payload': {'id': 'sender'}},
        {'type': 'response_item', 'payload': {'type': 'agent_message', 'id': 'incoming',
            'author': '/root/child', 'recipient': '/root', 'content': [
                {'type': 'input_text', 'text': '甲' + opaque},
                {'type': 'input_text', 'text': '乙丙'},
                {'type': 'encrypted_content', 'encrypted_content': opaque},
                {'type': 'input_text', 'text': '未捕获'},
            ]}},
    ]
    path.write_text('\n'.join(map(json.dumps, records)))
    span, = read_usage_codex(str(path), max_text_bytes=6).tool_spans
    parts = span['attributes']['collaboration_parts']
    assert parts == [{'kind': 'text', 'text': '甲'}, {'kind': 'unavailable'},
                     {'kind': 'text', 'text': '乙\n\n…[truncated]'}, {'kind': 'unavailable'}]
    assert opaque not in json.dumps(span)
