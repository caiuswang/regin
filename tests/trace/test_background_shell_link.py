"""A backgrounded Bash call must read as a background shell, not a 3 ms success.

`run_in_background` hands control back in milliseconds; the completion arrives
much later as a `task.notification` span with its own `task_id`. Before these
tests the two rows were never joined, so the trace showed an instant no-output
success and an unrelated notification elsewhere, and a shell still running left
no state at all.
"""

from __future__ import annotations

import pytest

from hook_manager.core import HookPayload
from hook_manager.handlers import post_tool_trace, pre_tool_trace
from lib import hook_plugin
from lib.trace.merge import merge_spans


@pytest.fixture
def _captured(monkeypatch):
    spans: list[dict] = []
    monkeypatch.setattr(hook_plugin, 'post_span', lambda **kw: spans.append(kw))
    return spans


def _post_payload(tool_input, tool_response):
    return HookPayload.from_stdin_json('PostToolUse', {
        'hook_event_name': 'PostToolUse',
        'agent_type': 'claude',
        'session_id': 'sess_bg',
        'cwd': '/Users/taowang/regin',
        'tool_name': 'Bash',
        'tool_use_id': 'toolu_bg1',
        'tool_input': tool_input,
        'tool_response': tool_response,
    })


def _pre_payload(tool_input):
    return HookPayload.from_stdin_json('PreToolUse', {
        'hook_event_name': 'PreToolUse',
        'agent_type': 'claude',
        'session_id': 'sess_bg',
        'cwd': '/Users/taowang/regin',
        'tool_name': 'Bash',
        'tool_use_id': 'toolu_bg1',
        'tool_input': tool_input,
    })


def test_pending_span_marks_the_declared_background_launch(_captured):
    """PreToolUse is the only event that exists when a lost PostToolUse leaves
    the pending row as the whole record of the call."""
    pre_tool_trace.handle(_pre_payload({
        'command': 'npm run dev',
        'description': 'Start the dev server',
        'run_in_background': True,
    }))

    attrs = _captured[0]['attributes']
    assert attrs['run_in_background'] is True
    assert attrs['command_description'] == 'Start the dev server'


def test_resolved_span_carries_intent_and_description(_captured):
    post_tool_trace._emit_span(_post_payload(
        {'command': 'npm run dev', 'description': 'Start the dev server',
         'run_in_background': True},
        {'stdout': '', 'stderr': '', 'backgroundTaskId': 'bo58vwcaw'},
    ))

    attrs = _captured[0]['attributes']
    assert attrs['run_in_background'] is True
    assert attrs['command_description'] == 'Start the dev server'
    assert attrs['background_task_id'] == 'bo58vwcaw'


def test_foreground_bash_gains_no_background_keys(_captured):
    post_tool_trace._emit_span(_post_payload(
        {'command': 'ls', 'description': 'List files'},
        {'stdout': 'a\n', 'stderr': ''},
    ))

    attrs = _captured[0]['attributes']
    assert 'run_in_background' not in attrs
    assert 'background_task_id' not in attrs
    assert attrs['command_description'] == 'List files'


def _bash_span(**attrs):
    return {
        'id': 1, 'trace_id': 't', 'span_id': 'bash1', 'parent_id': None,
        'name': 'tool.Bash', 'status_code': 'OK',
        'start_time': '2026-09-19T11:17:26.100000',
        'end_time': '2026-09-19T11:17:26.103000', 'duration_ms': 3,
        'tool_use_id': 'toolu_bg1',
        'attributes': {'tool_name': 'Bash', 'command_preview': 'npm run dev',
                       **attrs},
    }


def _notification_span(span_id='task-bo58vwcaw', **attrs):
    return {
        'id': 2, 'trace_id': 't', 'span_id': span_id, 'parent_id': None,
        'name': 'task.notification', 'status_code': 'OK',
        'start_time': '2026-09-19T11:17:56.100000',
        'end_time': '2026-09-19T11:17:56.100000', 'duration_ms': 0,
        'attributes': {'text': '<task-notification>…</task-notification>',
                       **attrs},
    }


def _by_id(spans):
    return {s['span_id']: s for s in spans}


def test_a_shell_with_no_completion_reads_as_running():
    out = merge_spans([_bash_span(background_task_id='bo58vwcaw')])

    assert _by_id(out)['bash1']['attributes']['background_status'] == 'running'


def test_the_completion_is_joined_onto_the_launching_call():
    out = merge_spans([
        _bash_span(background_task_id='bo58vwcaw'),
        _notification_span(
            task_id='bo58vwcaw', tool_use_id='toolu_bg1', status='completed',
            summary='Background command "Start the dev server" completed (exit code 0)',
            output_file='/tmp/tasks/bo58vwcaw.output'),
    ])

    bash = _by_id(out)['bash1']
    a = bash['attributes']
    assert a['background_status'] == 'completed'
    assert a['background_elapsed_ms'] == 30000
    assert a['background_summary'].startswith('Background command')
    assert a['background_output_file'] == '/tmp/tasks/bo58vwcaw.output'
    assert a['background_ended_at'] == '2026-09-19T11:17:56.100000'
    # The tool call really did cost 3 ms; cost/stats aggregates read this.
    assert bash['duration_ms'] == 3


def test_a_failed_shell_keeps_the_harness_word():
    out = merge_spans([
        _bash_span(background_task_id='bo58vwcaw'),
        _notification_span(task_id='bo58vwcaw', status='failed',
                           summary='exit code 1'),
    ])

    assert _by_id(out)['bash1']['attributes']['background_status'] == 'failed'


def test_a_subagent_report_is_not_mistaken_for_a_shell():
    """An agent's completion carries the same envelope; its task_id matches no
    Bash span, so nothing may be stamped and the card must survive."""
    notif = _notification_span(span_id='task-a61cd076a1cd',
                               task_id='a61cd076a1cd4cae0',
                               tool_use_id='toolu_agent',
                               status='completed', result='Findings.')
    out = merge_spans([_bash_span(), notif])

    assert 'background_status' not in _by_id(out)['bash1']['attributes']
    assert _by_id(out)['task-a61cd076a1cd']['attributes']['result'] == 'Findings.'


def test_the_join_is_idempotent():
    raw = [
        _bash_span(background_task_id='bo58vwcaw'),
        _notification_span(task_id='bo58vwcaw', status='completed'),
    ]
    once = merge_spans(raw)

    assert merge_spans(once) == once


def test_ended_session_settles_unreported_shell_to_stopped():
    out = merge_spans(
        [_bash_span(background_task_id='bo58vwcaw')],
        session_activity={'status': 'ended'},
    )

    assert _by_id(out)['bash1']['attributes']['background_status'] == 'stopped'


def test_session_end_span_settles_prior_shell_but_not_resumed_shell():
    prior = _bash_span(background_task_id='old-shell')
    end = {
        'id': 5, 'trace_id': 't', 'span_id': 'end1', 'parent_id': None,
        'name': 'session.end', 'status_code': 'OK',
        'start_time': '2026-09-19T11:18:00.000000',
        'end_time': '2026-09-19T11:18:00.000000', 'duration_ms': 0,
        'attributes': {},
    }
    resumed = {
        **_bash_span(background_task_id='new-shell'),
        'id': 10, 'span_id': 'bash2', 'tool_use_id': 'toolu_bg2',
        'start_time': '2026-09-19T11:19:00.000000',
        'end_time': '2026-09-19T11:19:00.003000',
    }
    out = merge_spans([prior, end, resumed], session_activity={'status': 'active'})
    by_id = _by_id(out)

    assert by_id['bash1']['attributes']['background_status'] == 'stopped'
    assert by_id['bash1']['attributes']['derived_from_id'] == 5
    assert by_id['bash2']['attributes']['background_status'] == 'running'
    assert 'derived_from_id' not in by_id['bash2']['attributes']


def test_aborted_run_in_background_without_task_id_settles_to_stopped():
    aborted = {
        **_bash_span(run_in_background=True, interrupted=True),
        'status_code': 'ERROR',
    }
    out = merge_spans([aborted], session_activity={'status': 'ended'})
    assert _by_id(out)['bash1']['attributes']['background_status'] == 'stopped'


def test_statusless_task_notification_does_not_mask_ended_settlement():
    notif = _notification_span(span_id='tn-nostatus', task_id='bo58vwcaw')
    out = merge_spans(
        [_bash_span(background_task_id='bo58vwcaw'), notif],
        session_activity={'status': 'ended'},
    )
    assert _by_id(out)['bash1']['attributes']['background_status'] == 'stopped'


def test_running_progress_notification_does_not_settle_or_overwrite_completion():
    timeout_ping = _notification_span(
        span_id='tn-timeout', task_id='bo58vwcaw', status='running',
        summary='Run pytest: Notification timeout reached',
    )
    done = {
        **_notification_span(
            span_id='tn-done', task_id='bo58vwcaw', status='completed',
            summary='Run pytest finished',
        ),
        'id': 3, 'start_time': '2026-09-19T11:18:20.000000',
    }

    still_open = merge_spans([_bash_span(background_task_id='bo58vwcaw'), timeout_ping])
    assert _by_id(still_open)['bash1']['attributes']['background_status'] == 'running'

    ended_after_ping = merge_spans(
        [_bash_span(background_task_id='bo58vwcaw'), timeout_ping],
        session_activity={'status': 'ended'},
    )
    assert _by_id(ended_after_ping)['bash1']['attributes']['background_status'] == 'stopped'

    finished = merge_spans([_bash_span(background_task_id='bo58vwcaw'), timeout_ping, done])
    assert _by_id(finished)['bash1']['attributes']['background_status'] == 'completed'
    assert _by_id(finished)['bash1']['attributes']['background_summary'] == 'Run pytest finished'

    out_of_order = merge_spans([_bash_span(background_task_id='bo58vwcaw'), done, timeout_ping])
    assert _by_id(out_of_order)['bash1']['attributes']['background_status'] == 'completed'


def test_multi_id_orphan_notification_settles_each_named_shell():
    b1 = _bash_span(background_task_id='t1')
    b2 = {**_bash_span(background_task_id='t2'), 'id': 2, 'span_id': 'bash2', 'tool_use_id': 'toolu_bg2'}
    notif = {
        **_notification_span(span_id='tn-multi', task_id='t1', task_ids=['t1', 't2'], status='killed'),
        'id': 3,
    }
    out = merge_spans([b1, b2, notif])
    by_id = _by_id(out)

    assert by_id['bash1']['attributes']['background_status'] == 'killed'
    assert by_id['bash2']['attributes']['background_status'] == 'killed'
