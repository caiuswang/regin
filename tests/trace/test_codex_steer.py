import json
import sqlite3

from lib.trace.merge import merge_spans
from lib.trace.pending_spans import prompt_placeholder_id, tool_pending_id
from lib.trace.trace_service import fetch_session_paginated, fetch_session_projection

TRACE = '01a20000-0000-7000-8000-000000000227'
TURN = 'shared-turn'
INPUTS = ['初始任务', '语法高亮', '新增文件空白', '目录树', '左侧空白说明', '带图长文件问题']


def span(row_id, span_id, name, second, **fields):
    start = f'2026-12-23T12:00:{second:02d}'
    return {'id': row_id, 'trace_id': TRACE, 'span_id': span_id, 'parent_id': None,
            'name': name, 'start_time': start, 'end_time': start,
            'status_code': 'OK', 'attributes': {}, **fields}


def submission(row_id, key, second, *, text=None, turn=TURN):
    text = text or key
    return [
        span(row_id, prompt_placeholder_id(TRACE, text), 'prompt', second,
             status_code='PENDING', attributes={'text': text}),
        span(row_id + 1, f'prompt-{key}', 'prompt', second,
             attributes={'text': text, 'prompt_id': turn}),
    ]


def command(row_id, key, second, *, turn=TURN, issued=True, **fields):
    attrs = {'codex_command': True, 'codex_command_thread_id': TRACE,
             'codex_command_turn_id': turn, 'codex_command_live': True,
             'codex_command_started': issued, 'tool_use_id': key, 'command': key}
    return span(row_id, key, 'tool.Bash', second, attributes=attrs,
                source_prompt_id=turn, **fields)


def project(rows):
    return {s['span_id']: s for s in merge_spans(rows, session_activity={'agent_type': 'codex'})}


def seed(db, rows):
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO sessions (trace_id, started_at, last_seen, status, agent_type) "
            "VALUES (?, ?, ?, 'ended', 'codex')",
            (TRACE, rows[0]['start_time'], rows[-1]['start_time']),
        )
        for s in rows:
            conn.execute(
                "INSERT INTO session_spans (id, trace_id, span_id, parent_id, name, "
                "start_time, end_time, status_code, attributes, source_prompt_id, turn_uuid) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (s['id'], TRACE, s['span_id'], s['parent_id'], s['name'], s['start_time'],
                 s['end_time'], s['status_code'], json.dumps(s['attributes']),
                 s.get('source_prompt_id'), s.get('turn_uuid')),
            )


def six_inputs():
    rows = [s for i, label in enumerate(INPUTS, 1)
            for s in submission(10 * i, str(i), 5 * i, text=label)]
    rows[-1]['attributes']['image_indices'] = [1]
    rows.append(command(13, 'codex-command-cce49ece77c38', 6, issued=False))
    # A valid late-group child can begin before its prompt's recorded timestamp.
    rows.append(span(65, 'resp-late', 'assistant_response', 7, parent_id='prompt-6'))
    return rows


def test_codex_steer_six_inputs(tmp_db):
    seed(tmp_db, six_inputs())
    with sqlite3.connect(tmp_db) as conn:
        original = conn.execute('SELECT * FROM session_spans ORDER BY id').fetchall()
        spans, tree, _, _ = fetch_session_paginated(TRACE)
        assert [n['data']['attributes']['text'] for n in tree] == INPUTS
        assert next(s for s in spans if s['span_id'] == 'codex-command-cce49ece77c38')[
            'parent_id'] == 'prompt-1'
        assert tree[-1]['data']['attributes']['image_indices'] == [1]
        assert tree[-1]['data']['start_time'] < tree[1]['data']['start_time']
        assert conn.execute('SELECT * FROM session_spans ORDER BY id').fetchall() == original


def test_codex_steer_work_segments():
    rows = submission(10, 'A', 1) + submission(20, 'B', 3) + submission(30, 'C', 5)
    x = command(12, 'X', 2, end_time='2026-12-23T12:00:06')
    rows += [x, command(22, 'Y', 4), command(32, 'Z', 6)]
    attrs = {**x['attributes'], 'codex_command_live': False}
    rows.append(span(40, 'rollout-X', 'tool.Bash', 6, attributes=attrs, source_prompt_id=TURN))
    result = project(rows[::-1])
    assert 'X' not in result
    assert [result[key]['parent_id'] for key in ['rollout-X', 'Y', 'Z']] == [
        'prompt-A', 'prompt-B', 'prompt-C',
    ]


def test_codex_steer_owner_evidence():
    rows = submission(10, 'A', 1) + submission(20, 'B', 3)
    rows += [
        span(12, 'resp-step-A', 'assistant_response', 2, parent_id='prompt-A', turn_uuid='step-A'),
        command(22, 'X', 4, parent_id='resp-step-A'),
        command(23, 'Y', 4, turn_uuid='step-A'),
        command(24, 'Z', 4, issued=False),
        span(25, 'no-evidence', 'tool.Bash', 4),
    ]
    result = project(rows)
    assert [result[key]['parent_id'] for key in ['X', 'Y', 'Z']] == [
        'resp-step-A', 'resp-step-A', None,
    ]
    assert result['no-evidence']['parent_id'] is None


def test_codex_steer_live_handoff():
    rows = submission(10, 'A', 1) + [command(12, 'X', 2)]
    b, confirmed_b = submission(20, 'B', 3, text='again')
    c, confirmed_c = submission(20, 'C', 5, text='again')
    ambiguous = command(22, 'late-without-start', 4, issued=False)
    assert project(rows + [b, ambiguous])['late-without-start']['parent_id'] is None
    assert project(rows + [b, confirmed_b, ambiguous])['late-without-start']['parent_id'] is None
    for stage, expected in [
        ([b], ['prompt-A', b['span_id']]),
        ([b, confirmed_b], ['prompt-A', 'prompt-B']),
        ([c, confirmed_b], ['prompt-A', c['span_id'], 'prompt-B']),
        ([c, confirmed_b, confirmed_c], ['prompt-A', 'prompt-B', 'prompt-C']),
    ]:
        result = project(rows + stage)
        assert [s['span_id'] for s in result.values() if s['name'] == 'prompt'] == expected
        assert result['X']['parent_id'] == 'prompt-A'

    repeated, a = submission(10, 'A', 1, text='again')
    _, repeated_b = submission(20, 'B', 3, text='again')
    repeated['start_time'] = '2026-12-23T12:00:05'
    result = project([repeated, a, repeated_b])
    assert set(result) == {repeated['span_id'], 'prompt-A', 'prompt-B'}

    _, latest = submission(30, 'C', 9)
    result = project(rows + [b, confirmed_b, command(22, 'Y', 4), latest])
    assert result['Y']['parent_id'] == 'prompt-B'


def test_codex_steer_page_consistency(tmp_db, flask_client):
    rows = submission(10, 'A', 1) + submission(20, 'B', 3) + submission(30, 'C', 3)
    rows += [command(12, 'X', 2), command(42, 'rollout-X', 7, issued=False)]
    rows[-1]['attributes'].update(tool_use_id='X', codex_command_live=False)
    rows += [command(43, 'unknown-after-C', 8, issued=False)]
    seed(tmp_db, rows)
    with sqlite3.connect(tmp_db) as conn:
        conn.execute('UPDATE sessions SET agent_type = NULL WHERE trace_id = ?', (TRACE,))
    base = f'/api/sessions/{TRACE}'
    def page(query=''):
        return flask_client.get(base + '/map?shallow=1&limit=1' + query).get_json()
    tail = page()
    assert tail['has_more_older']
    assert [s['span_id'] for s in tail['spans'] if s['name'] == 'prompt'] == ['prompt-C']
    assert next(n for n in tail['tree'] if n['span_id'] == 'prompt-C')['leaf']
    assert next(s for s in tail['spans'] if s['span_id'] == 'unknown-after-C')['parent_id'] is None
    middle = page(f"&before_id={tail['oldest_loaded_id']}")
    head = page(f"&before_id={middle['oldest_loaded_id']}")
    pages = [s['span_id'] for p in [head, middle, tail] for s in p['spans'] if s['name'] == 'prompt']
    _, tree = fetch_session_projection(TRACE)
    assert pages == [n['data']['span_id'] for n in tree if n['data']['name'] == 'prompt'] == ['prompt-A', 'prompt-B', 'prompt-C']
    expanded = flask_client.get(base + '/subtrees?ids=' + ','.join(pages)).get_json()
    assert {key: [n['span_id'] for n in children] for key, children in expanded['subtrees'].items()} == {
        'prompt-A': ['rollout-X'], 'prompt-B': [], 'prompt-C': [],
    }


def test_codex_steer_scope():
    rows = submission(10, 'A', 1) + submission(20, 'B', 3, turn='next')
    rows += [span(14, 'subagent.start-child', 'subagent.start', 2, attributes={'agent_id': 'child'}),
             span(15, 'prompt-sa-child', 'prompt', 2,
                  attributes={'agent_id': 'child', 'text': 'A', 'prompt_id': TURN}),
             span(21, 'resp-step-B', 'assistant_response', 3,
                  parent_id='prompt-B', turn_uuid='step-B'),
             command(22, 'X', 4, issued=False, turn_uuid='step-B')]
    foreign = command(23, 'foreign-X', 4, turn='next', turn_uuid='step-B')
    foreign['attributes']['codex_command_thread_id'] = 'other-thread'
    result = project(rows + [foreign])
    assert result['foreign-X']['parent_id'] is None
    assert result['X']['parent_id'] == 'prompt-A'
    assert [s['span_id'] for s in result.values() if s['name'] == 'prompt'
            and not s['attributes'].get('agent_id')] == ['prompt-A', 'prompt-B']
    assert result['prompt-sa-child']['attributes']['agent_id'] == 'child'


def test_codex_steer_pretool_hook_preserves_issue_order():
    rows = submission(10, 'A', 1) + submission(20, 'B', 3) + submission(30, 'C', 5)
    pending_id = tool_pending_id('X')
    hook = span(22, pending_id, 'tool.Bash', 4, status_code='PENDING',
                source_prompt_id=TURN, attributes={'tool_use_id': 'X', 'live': True})
    result = command(35, 'X', 6, issued=False)
    assert project(rows[:4] + [hook])[pending_id]['parent_id'] == 'prompt-B'
    assert project(rows + [hook])[pending_id]['parent_id'] == 'prompt-B'
    assert project(rows + [hook] + submission(40, 'D', 8, turn='next'))[pending_id]['status_code'] == 'PENDING'
    projected = project((rows + [hook, result])[::-1])
    assert projected['X']['parent_id'] == 'prompt-B'
    assert pending_id not in projected
    foreign = {**hook, 'source_prompt_id': 'another-turn'}
    assert project(rows + [foreign, result])['X']['parent_id'] is None

    others = project(rows[:4] + [foreign, result])
    assert pending_id in others
    post = {**result, 'attributes': {'tool_use_id': 'X'}}
    assert project(rows + [foreign, post])['X']['parent_id'] is None

    mcp_name = 'tool.mcp__send_to_user__send_to_user'
    notice = {**result, 'name': mcp_name, 'attributes': {'tool_use_id': 'X'}}
    assert project(rows + [hook, notice])['X']['parent_id'] is None
    assert project(rows + [{**hook, 'name': mcp_name}, notice])['X']['parent_id'] == 'prompt-B'

    unscoped = {**hook, 'source_prompt_id': None}
    assert project(rows + [unscoped, result])['X']['parent_id'] == 'prompt-B'
    conflicting = command(36, 'other-X', 7, turn='another-turn', issued=False)
    conflicting['attributes']['tool_use_id'] = 'X'
    assert project(rows + [unscoped, result, conflicting])['X']['parent_id'] is None
    premature = {**result, 'parent_id': 'prompt-C'}
    assert project(rows + [hook, premature])['X']['parent_id'] == 'prompt-B'
    child_hook = {**hook, 'attributes': {**hook['attributes'], 'agent_id': 'child'}}
    child_result = {**premature, 'attributes': {**result['attributes'], 'codex_command_thread_id': 'child'}}
    assert project(rows + [child_hook, child_result])['X']['parent_id'] == 'prompt-C'

    old_parent = {**unscoped, 'parent_id': 'prompt-B', 'turn_uuid': 'step-B'}
    next_post = {**post, 'id': 41, 'span_id': 'next-X', 'source_prompt_id': 'next'}
    projected = project(rows + submission(39, 'D', 7, turn='next') + [old_parent, post, next_post])
    assert projected['next-X']['parent_id'] == 'prompt-D'
    assert not projected['next-X'].get('turn_uuid')


def _call_states(rows):
    return sorted((s['span_id'], s['attributes']['status'], s['status_code'])
                  for s in rows if s['name'] == 'tool.Bash')


def test_codex_unresolved_call_at_boundary():
    first = command(1, 'A', 1, turn='one', status_code='PENDING', end_time=None)
    second = command(2, 'B', 2, turn='two', status_code='PENDING', end_time=None)
    stop = span(3, 'stop', 'turn', 3, source_prompt_id='one', attributes={'hook_event': 'Stop'})
    active = {'agent_type': 'codex', 'status': 'active', 'last_seen': '2020-01-01'}
    rows = merge_spans([first, second, stop], session_activity=active)
    assert _call_states(rows) == [('A', 'unknown', 'ERROR'), ('B', 'inProgress', 'PENDING')]

    end = span(4, 'end', 'session.end', 4)
    for rows in (merge_spans([first, second, end]),
                 merge_spans([first, second], session_activity={**active, 'status': 'ended'})):
        assert _call_states(rows) == [('A', 'unknown', 'ERROR'), ('B', 'unknown', 'ERROR')]

    resumed = command(6, 'C', 6, turn='three', status_code='PENDING', end_time=None)
    reopened = project([first, end, span(5, 'restart', 'session.start', 5), resumed])
    assert reopened['A']['attributes']['status'] == 'unknown'
    assert reopened['C']['status_code'] == 'PENDING'


def test_codex_tool_result_labels():
    rows = [span(i, key, 'tool.Custom', i, status_code=status, attributes={'tool_use_id': key})
            for i, (key, status) in enumerate([('A', 'OK'), ('B', 'ERROR'), ('C', 'PENDING')], 1)]
    result = project(rows)
    assert [result[key]['attributes']['codex_call_status'] for key in 'ABC'] == [
        'completed', 'failed', 'inProgress']
