from __future__ import annotations

import base64
import copy
import json
from dataclasses import replace
from pathlib import Path

import pytest

from lib.trace.codex_transcript import read_usage_codex
from lib.trace.in_process_ingest import in_process_ingest
from lib.orm.engine import get_connection

FIXTURES = Path(__file__).resolve().parents[1] / 'fixtures' / 'codex'
PNG = json.loads((FIXTURES / 'artifacts_generated.json').read_text())[6]['result']


def _event(item, stage='item_completed'):
    return {'timestamp': '2026-11-05T09:00:00Z', 'type': 'event_msg',
            'payload': {'type': stage, 'item': item}}


def _write(tmp_path, records, name='rollout.jsonl'):
    path = tmp_path / name
    path.write_text(''.join(json.dumps(r) + '\n' for r in records))
    return str(path)


def _rows(sql, *args):
    conn = get_connection()
    try:
        return [dict(r) for r in conn.execute(sql, args).fetchall()]
    finally:
        conn.close()


def _post(usage, trace_id, *, agent_id=None):
    from hook_manager.handlers.turn_trace.entry import _post_transcript_usage
    from hook_manager.handlers.turn_trace.transcript_tool_spans import post_transcript_tool_spans
    with in_process_ingest() as errors:
        if agent_id:
            post_transcript_tool_spans(trace_id, usage, set(), True, agent_id=agent_id)
        else:
            _post_transcript_usage(trace_id, usage, None, capture_text=True,
                                   max_text_bytes=50000, effort_level=None, with_tool_spans=True)
    assert not errors


def _mcp(source='mcp-image', image=PNG):
    return {'type': 'McpToolCall', 'id': source, 'server': 'fixture', 'tool': 'image',
            'result': {'content': [{'type': 'text', 'text': '图片之前'},
                                   {'type': 'image', 'data': image, 'mimeType': 'image/png'},
                                   {'type': 'text', 'text': '图片之后'},
                                   {'type': 'image', 'data': PNG, 'mimeType': 'image/png'}]}}


def test_codex_artifacts_real_rollout(tmp_path, monkeypatch):
    monkeypatch.setenv('REGIN_TURN_TRACE_STATE_DIR', str(tmp_path / 'seen'))
    records = [json.loads(r) for r in (FIXTURES / 'artifacts_real.jsonl').read_text().splitlines()]
    real = read_usage_codex(_write(tmp_path, records))
    assert len(real.artifacts) == 2
    view, mirrored = real.artifacts
    assert view['locator'] == {'type': 'local', 'path': '/tmp/example.png'}
    assert view['source_id'] == 'exec-636219d7-020d-4510-8a38-8eaf2bb689f7'
    assert mirrored['source_id'] == 'call_5c3fda2594044eb2916f06ae4c7e1cdd'
    assert mirrored['locator']['type'] == 'captured'
    # A valid PNG can carry trailing data; the media exceeds the tool's 8k cap.
    large = base64.b64encode(base64.b64decode(PNG) + b'\0' * 12000).decode()
    records.append(_event(_mcp(image=large)))
    usage = read_usage_codex(_write(tmp_path, records))
    assert len(usage.artifacts) == 4
    assert large in [p['data_b64'] for p in usage.artifact_image_parts.values()]
    output = usage.tool_spans[-1]['attributes']['output']
    assert '图片之前' in output and '图片之后' in output
    assert large not in output and PNG not in output
    assert all(turn.text is None for turn in usage.turns)
    _post(usage, view['trace_id'])
    spans = _rows('SELECT name, attributes FROM session_spans WHERE trace_id = ?', view['trace_id'])
    assert len([s for s in spans if s['name'] == 'artifact']) == 4
    encoded = json.dumps(spans)
    assert PNG not in encoded and large not in encoded and 'data:image' not in encoded
    _assert_business_json_unchanged(tmp_path)


def _assert_business_json_unchanged(tmp_path):
    output = json.dumps({'catalog_entry': {'type': 'image', 'title': 'asset record', 'width': 64}})
    records = [{'type': 'session_meta', 'payload': {'id': 'business-json'}},
               {'type': 'response_item', 'payload': {'type': 'function_call',
                    'call_id': 'catalog', 'name': 'inspect_catalog', 'arguments': '{}'}},
               {'type': 'response_item', 'payload': {'type': 'function_call_output',
                    'call_id': 'catalog', 'output': output}}]
    usage = read_usage_codex(_write(tmp_path, records))
    assert usage.artifacts == ()
    assert usage.tool_spans[0]['attributes']['output'] == output


@pytest.mark.parametrize('kind', ['ImageGeneration', 'imageGeneration'])
def test_codex_generated_image_contract(tmp_path, monkeypatch, kind):
    monkeypatch.setenv('REGIN_TURN_TRACE_STATE_DIR', str(tmp_path / 'seen'))
    cases = json.loads((FIXTURES / 'artifacts_generated.json').read_text())
    records = [{'type': 'session_meta', 'payload': {'id': 'generated'}}]
    cases.append({'type': kind, 'id': 'failed-media', 'status': 'failed',
                  'failure': {'message': '失败', 'content': [{'type': 'image', 'data': PNG, 'mimeType': 'image/png'}]}})
    records += [_event({**item, 'type': kind}) for item in cases]
    usage = read_usage_codex(_write(tmp_path, records))
    locators = {a['source_id']: a['locator'] for a in usage.artifacts}
    assert locators['saved-path'] == {'type': 'local', 'path': '/tmp/generated.png'}
    assert locators['saved-snake']['path'] == '/tmp/snake.png'
    assert locators['result-path']['path'] == '/tmp/result.png'
    assert locators['result-url']['url'] == 'https://example.test/image.png'
    assert locators['url-string']['type'] == 'remote'
    for key in ('data-url', 'base64', 'data-object'):
        assert locators[key]['type'] == 'captured'
        assert usage.artifact_image_parts[locators[key]['key']]['data_b64'] == PNG
    for key in ('failed', 'missing', 'invalid'):
        assert locators[key]['type'] == 'unavailable'
    failed = next(a for a in usage.artifacts if a['source_id'] == 'failed')
    assert failed['status'] == 'failed' and '生成失败' in failed['locator']['reason']
    assert PNG not in json.dumps(usage.tool_spans)
    assert PNG not in json.dumps(usage.artifacts)
    _assert_failed_generation(usage)
    _assert_generation_boundaries(locators)
    _assert_failed_mirror_orders(tmp_path, kind)


def _assert_failed_mirror_orders(tmp_path, kind):
    failed = _event({'type': kind, 'id': 'failure-with-mirror', 'status': 'failed',
                     'failure': {'message': '生成失败'}, 'result': PNG})
    mirror = {'type': 'response_item', 'timestamp': '2026-11-05T09:00:00Z',
              'payload': {'type': 'custom_tool_call_output', 'call_id': 'failure-with-mirror',
                          'output': [{'type': 'input_image', 'image_url': 'data:image/png;base64,' + PNG}] * 2}}
    meta = {'type': 'session_meta', 'payload': {'id': 'failure-orders'}}
    first = read_usage_codex(_write(tmp_path, [meta, mirror]))
    _post(first, 'failure-orders')
    assert len(first.artifacts) == 2
    outcomes = []
    for order in ((failed, mirror), (mirror, failed)):
        usage = read_usage_codex(_write(tmp_path, [meta, *order]))
        _post(usage, 'failure-orders')
        _assert_failure_tombstones(usage)
        outcomes.append(usage.artifacts)
    assert outcomes[0] == outcomes[1]


def _assert_failure_tombstones(usage):
    assert len(usage.artifacts) == 2
    for artifact in usage.artifacts:
        assert artifact['status'] == 'failed'
        assert artifact['locator'] == {'type': 'unavailable', 'reason': '生成失败'}
    assert usage.artifact_image_parts == {}
    rows = _rows('SELECT attributes FROM session_spans WHERE trace_id = ? AND name = ?',
                 'failure-orders', 'artifact')
    stored = {json.loads(r['attributes'])['artifact']['id']: json.loads(r['attributes'])['artifact'] for r in rows}
    assert stored == {a['id']: a for a in usage.artifacts}


def _assert_generation_boundaries(locators):
    assert locators['malformed-url']['type'] == 'unavailable'
    assert locators['malformed-local']['type'] == 'unavailable'
    assert locators['failed-nested']['reason'] == 'generation failed'
    assert locators['failed-no-message']['reason'] == '图片生成失败'


def _assert_failed_generation(usage):
    failed_span = next(s for s in usage.tool_spans if s['attributes']['tool_use_id'] == 'failed')
    assert failed_span['status_code'] == 'ERROR'
    assert '生成失败' in failed_span['attributes']['error']


def _totals(trace_id):
    return _rows('SELECT tool_calls, cost_usd, input_tokens, output_tokens FROM sessions WHERE trace_id = ?', trace_id)


def test_codex_artifacts_replay_identity(tmp_path, monkeypatch):
    monkeypatch.setenv('REGIN_TURN_TRACE_STATE_DIR', str(tmp_path / 'seen'))
    tid = 'artifact-replay'
    started = {'type': 'ImageGeneration', 'id': 'generation'}
    records = [{'type': 'session_meta', 'payload': {'id': tid}},
               {'type': 'turn_context', 'payload': {'turn_id': 'turn', 'model': 'gpt-5'}},
               _event({'type': 'UserMessage', 'id': 'prompt', 'content': [{'text': '生成图片'}]}),
               _event(started, 'item_started')]
    first = read_usage_codex(_write(tmp_path, records))
    _post(first, tid)
    key = first.artifacts[0]['id']
    completed = {**started, 'result': PNG}
    mirror = {'timestamp': '2026-11-05T09:00:00Z', 'type': 'response_item',
              'payload': {'type': 'custom_tool_call_output', 'call_id': 'shared',
                          'output': [{'type': 'input_image', 'image_url': 'data:image/png;base64,' + PNG}]}}
    records += [_event(completed), _event(completed), _event(started, 'item_started'),
                _event(_mcp('shared')), mirror, mirror,
                _event(_mcp('other')), {'type': 'token_usage_record',
                    'payload': {'response_id': 'response', 'usage': {'input_tokens': 123, 'output_tokens': 7}}}]
    usage = read_usage_codex(_write(tmp_path, records))
    assert usage.artifacts[0]['id'] == key
    assert usage.artifacts[0]['locator']['type'] == 'captured'
    assert len(usage.artifacts) == 5
    _post(replace(usage, artifacts=(), artifact_image_parts={}), tid)
    baseline = _totals(tid)
    _post(usage, tid)
    _post(read_usage_codex(_write(tmp_path, records)), tid)
    assert _totals(tid) == baseline
    stored = _rows('SELECT attributes FROM session_spans WHERE trace_id = ? AND name = ?', tid, 'artifact')
    assert len(stored) == 5
    saved = {json.loads(r['attributes'])['artifact']['id']: json.loads(r['attributes'])['artifact'] for r in stored}
    assert saved[key]['locator']['type'] == 'captured'
    assert len({a['source_id'] for a in saved.values()}) == 3
    child_records = copy.deepcopy(records)
    child_records[0]['payload'] = {'id': 'child', 'parent_thread_id': tid}
    child = read_usage_codex(_write(tmp_path, child_records, 'child.jsonl'))
    assert not {a['id'] for a in child.artifacts} & set(saved)
    _post(child, tid, agent_id='child')
    child_rows = _rows('SELECT attributes FROM session_spans WHERE trace_id = ? AND name = ?', 'child', 'artifact')
    assert len(child_rows) == 5
    assert all(json.loads(r['attributes'])['artifact']['trace_id'] == 'child' for r in child_rows)
    assert len(_rows('SELECT id FROM session_spans WHERE trace_id = ? AND name = ?', tid, 'artifact')) == 5
