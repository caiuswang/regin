from tests.trace.test_codex_transcript import _write, _meta, _item


def test_first_tool_in_new_prompt_belongs_to_that_prompt(tmp_path):
    from lib.trace.codex_transcript import read_usage_codex
    path = _write(tmp_path / 'r.jsonl', [
        _meta('t1'),
        _item('u1', {'type': 'UserMessage', 'id': 'm1', 'content': 'first'}, '2026-11-02T10:00:01Z'),
        _item('u1', {'type': 'AgentMessage', 'id': 'a1', 'content': 'done', 'phase': 'final_answer'}, '2026-11-02T10:00:02Z'),
        {'type': 'token_usage_record', 'payload': {'response_id': 'r1', 'usage': {'output_tokens': 1}}},
        _item('u2', {'type': 'UserMessage', 'id': 'm2', 'content': 'second'}, '2026-11-02T10:00:03Z'),
        _item('u2', {'type': 'CommandExecution', 'id': 'exec-2', 'command': 'pwd', 'status': 'completed'}, '2026-11-02T10:00:04Z'),
        {'type': 'token_usage_record', 'payload': {'response_id': 'r2', 'usage': {'output_tokens': 2}}},
    ])
    usage = read_usage_codex(path)
    tool = usage.tool_spans[0]
    owner = next(t for t in usage.turns if t.uuid == tool['turn_uuid'])
    assert usage.prompt_texts[owner.prompt_uuid] == 'second'
    assert [c['id'] for c in owner.tool_calls] == ['exec-2']
