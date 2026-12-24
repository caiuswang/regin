"""Read-time ownership of work in a Codex turn with multiple inputs."""

from bisect import bisect_left
from collections import defaultdict

from lib.trace.pending_spans import is_agent_scoped_prompt, pending_id_for_resolved


def is_main_input(span: dict) -> bool:
    return span['name'] == 'prompt' and not is_agent_scoped_prompt(span)


def input_order(span: dict) -> tuple:
    return span.get('prompt_start_time') or span['start_time'], span.get('id') or 0


def source_turn(span: dict) -> str | None:
    return span.get('source_prompt_id') or (span.get('attributes') or {}).get('source_prompt_id') or span.get('codex_issue_turn')


def codex_scopes(spans: list[dict], activity: dict | None) -> set[str]:
    agent_type = (activity or {}).get('agent_type')
    if agent_type and agent_type != 'codex':
        return set()
    return {s['trace_id'] for s in spans if s.get('trace_id')
            and (agent_type == 'codex' or _has_codex_evidence(s))}


def _has_codex_evidence(span: dict) -> bool:
    attrs = span.get('attributes') or {}
    return bool(attrs.get('codex_command') or attrs.get('codex_command_thread_id')
                or (span['name'] == 'session.start' and attrs.get('agent_type') == 'codex'))


def _closed_turn(span: dict) -> str | None:
    attrs = span.get('attributes') or {}
    if span['name'] == 'turn' and attrs.get('hook_event') == 'Stop':
        return source_turn(span)
    if span['name'] == 'permission.turn_closed' and span.get('status_code') == 'OK':
        return attrs.get('approval_turn_id')
    return None


def _project_pending_call(span: dict, session_ended: bool, ends: dict, closed: set) -> dict:
    trace = span.get('trace_id')
    if not span['name'].startswith('tool.'):
        return span
    attrs = span.get('attributes') or {}
    if span.get('status_code') != 'PENDING':
        return _label_tool_result(span, attrs)
    turn = source_turn(span) or attrs.get('codex_command_turn_id')
    turn_closed = (trace, attrs.get('agent_id'), turn) in closed and not attrs.get('codex_cell_id')
    if session_ended or (trace in ends and input_order(span) <= ends[trace]) or turn_closed:
        return {**span, 'status_code': 'ERROR', 'attributes': _call_attrs(attrs, 'unknown')}
    return {**span, 'codex_open_call': True, 'attributes': _call_attrs(attrs, 'inProgress')}


def _label_tool_result(span: dict, attrs: dict) -> dict:
    if attrs.get('codex_command') or not (attrs.get('tool_use_id') or span.get('tool_use_id')):
        return span
    status = attrs.get('status')
    if attrs.get('interrupted') or attrs.get('is_interrupt'):
        status = 'interrupted'
    if status not in ('completed', 'failed', 'interrupted', 'declined', 'unknown'):
        status = {'OK': 'completed', 'ERROR': 'failed'}.get(span.get('status_code'))
    if not status:
        return span
    return {**span, 'attributes': {**attrs, 'codex_call_status': status}}


def _call_attrs(attrs: dict, status: str) -> dict:
    if attrs.get('codex_command'):
        return {**attrs, 'status': status}
    return {**attrs, 'status': status, 'codex_call_status': status}


def project_pending_calls(spans: list[dict], scopes: set[str], session_ended: bool) -> list[dict]:
    closed = {(s.get('trace_id'), (s.get('attributes') or {}).get('agent_id'), turn)
              for s in spans if (turn := _closed_turn(s))}
    ends = {}
    for span in spans:
        if span['name'] == 'session.end':
            trace, order = span.get('trace_id'), input_order(span)
            ends[trace] = max(ends.get(trace, order), order)
    return [_project_pending_call(s, session_ended, ends, closed) if s.get('trace_id') in scopes else s
            for s in spans]


def prepare_codex_spans(spans: list[dict], scopes: set[str]) -> list[dict]:
    if not scopes:
        return spans
    placeholders = {
        (s['trace_id'], s['span_id']): s for s in spans
        if s.get('trace_id') in scopes and is_main_input(s) and s['span_id'].startswith('promptlive-')
    }
    paired = set()
    birth_rows = set()
    prepared = {}
    for span in sorted(spans, key=input_order):
        if span.get('trace_id') not in scopes or not is_main_input(span):
            continue
        updated = {**span, 'prompt_start_time': span['start_time']}
        prepared[(span['trace_id'], span['span_id'])] = updated
        if not span['span_id'].startswith('prompt-'):
            continue
        updated['codex_submit_id'] = None
        for pending_id in pending_id_for_resolved(span, span['attributes']):
            key = span['trace_id'], pending_id
            placeholder = placeholders.get(key)
            if not placeholder:
                continue
            if key not in birth_rows and (placeholder.get('id') or 0) < (span.get('id') or 0):
                updated['codex_submit_id'] = placeholder.get('id')
                birth_rows.add(key)
            if key not in paired and input_order(placeholder) < input_order(span):
                paired.add(key)
                updated['codex_submit_time'] = placeholder['start_time']
                updated['codex_pending_id'] = pending_id
                break
    inputs = [prepared.get((s.get('trace_id'), s['span_id']), s) for s in spans]
    return _attach_hook_issues(_attach_image_owners(inputs, scopes), scopes)


def _attach_image_owners(spans: list[dict], scopes: set[str]) -> list[dict]:
    owners = defaultdict(set)
    for span in spans:
        attrs = span['attributes']
        if (span.get('trace_id') in scopes and span['name'] == 'tool.view_image'
                and attrs.get('transcript_source') and (owner := attrs.get('codex_input_span_id'))
                and (key := issue_key(span))):
            owners[key].add(owner)
    if not owners:
        return spans
    result = []
    for span in spans:
        candidates = owners.get(issue_key(span))
        if candidates and len(candidates) == 1 and not span['attributes'].get('transcript_source'):
            attrs = {**span['attributes'], 'codex_input_span_id': next(iter(candidates))}
            span = {**span, 'attributes': attrs}
        result.append(span)
    return result


def _attach_hook_issues(spans: list[dict], scopes: set[str]) -> list[dict]:
    spans = _resolve_hook_turns(spans, scopes)
    issues = _hook_issues(spans, scopes)
    if not issues:
        return spans
    result = []
    for s in spans:
        key = issue_key(s) if s.get('trace_id') in scopes else None
        if key in issues:
            result.append({**s, 'codex_issue_row': min(issues[key], issue_row(s) or issues[key])})
        else:
            result.append(s)
    return result


def _resolve_hook_turns(spans: list[dict], scopes: set[str]) -> list[dict]:
    turns = defaultdict(set)
    for s in spans:
        if s.get('trace_id') in scopes and (key := issue_key(s)) and key[-1]:
            turns[key[:-1]].add(key[-1])
    resolved = []
    for s in spans:
        key = issue_key(s) if s.get('trace_id') in scopes else None
        if key and not key[-1]:
            candidates = turns.get(key[:-1], ())
            if len(candidates) == 1:
                s = {**s, 'codex_issue_turn': next(iter(candidates))}
            elif candidates:
                s = {**s, 'codex_ambiguous_call': True}
        resolved.append(s)
    return resolved


def issue_key(span: dict) -> tuple | None:
    if not span['name'].startswith('tool.'):
        return None
    attrs = span.get('attributes') or {}
    item = span.get('tool_use_id') or attrs.get('tool_use_id')
    turn = source_turn(span) or attrs.get('codex_command_turn_id')
    if not isinstance(item, str) or not item:
        return None
    thread = attrs.get('codex_command_thread_id') or attrs.get('agent_id') or span['trace_id']
    return span['trace_id'], thread, item, span['name'], turn


def _hook_issues(spans: list[dict], scopes: set[str]) -> dict:
    issues = {}
    for s in spans:
        if (s.get('trace_id') in scopes and s['span_id'].startswith('pending-')
                and s.get('status_code') == 'PENDING' and s['attributes'].get('live')
                and s.get('id') and (key := issue_key(s)) and key[-1]):
            issues[key] = min(s['id'], issues.get(key, s['id']))
    return issues


def issue_row(span: dict) -> int | None:
    if order := span.get('codex_issue_row'):
        return order
    attrs = span['attributes']
    if attrs.get('codex_command_live') and (
        attrs.get('codex_command_started') or span.get('status_code') == 'PENDING'
    ):
        return span.get('id')
    return None


def _segment_owner(span: dict, inputs: list[dict]) -> str | None:
    first, second = inputs[:2]
    attrs = span['attributes']
    ended = span.get('end_time')
    second_submit = second.get('codex_submit_id')
    if (attrs.get('codex_command_live') and second_submit and ended
            and (span.get('id') or 0) < second_submit
            and ended < (second.get('codex_submit_time') or '')):
        return first['span_id']
    order = issue_row(span)
    if order is None:
        return None
    return _issued_owner(span, inputs, order)


def _issued_owner(span: dict, inputs: list[dict], order: int) -> str | None:
    previous = inputs[0]
    if order < (previous.get('codex_submit_id') or 0):
        return None
    for upcoming in inputs[1:]:
        if boundary := upcoming.get('codex_submit_id'):
            if boundary <= (previous.get('codex_submit_id') or 0):
                return None
            if order < boundary:
                return previous['span_id']
        elif _completed_before_input(span, upcoming, order):
            return previous['span_id']
        else:
            return None
        previous = upcoming
    return previous['span_id']


def _completed_before_input(span: dict, upcoming: dict, order: int) -> bool:
    ended = span.get('end_time')
    return bool(span['attributes'].get('codex_command_live') and ended
                and order < upcoming['id'] and ended < input_order(upcoming)[0])


def codex_turn_inputs(spans: list[dict], scopes: set[str]) -> dict:
    turns = defaultdict(list)
    for s in sorted(spans, key=input_order):
        if s.get('trace_id') in scopes and is_main_input(s) and s['span_id'].startswith('prompt-'):
            if turn := s['attributes'].get('prompt_id'):
                turns[s['trace_id'], turn].append(s)
    return turns


def _is_main_thread_work(span: dict) -> bool:
    attrs = span['attributes']
    return not attrs.get('agent_id') and attrs.get('codex_command_thread_id', span['trace_id']) == span['trace_id']


def codex_source_owner(span: dict, turns: dict, pending: dict | None) -> str | None:
    attrs = span['attributes']
    trace_id = span['trace_id']
    if not _is_main_thread_work(span):
        return None
    inputs = turns.get((trace_id, source_turn(span)), [])
    exact = attrs.get('codex_input_span_id')
    if exact and any(s['span_id'] == exact for s in inputs):
        return exact
    if pending and inputs and input_order(pending) > input_order(inputs[-1]):
        pending_turn = source_turn(pending)
        if (not pending_turn or pending_turn == source_turn(span)) and not _before_pending(span, pending):
            return None
    if len(inputs) == 1:
        return inputs[0]['span_id']
    return _segment_owner(span, inputs) if inputs else None


def _before_pending(span: dict, pending: dict) -> bool:
    if (order := issue_row(span)) and order < pending['id']:
        return True
    ended = span.get('end_time')
    return bool(span['attributes'].get('codex_command_live') and ended
                and ended < pending['start_time'])


def codex_page_bounds(spans, limit, cursor, after_id, live_names):
    end = input_order(cursor) if cursor else None
    if after_id is not None:
        recent = [input_order(s) for s in spans if s['name'] in live_names
                  and (s['id'] > after_id or s['status_code'] == 'PENDING')]
        return min(recent, default=None), end, False, not recent

    anchors = sorted(input_order(s) for s in spans if is_main_input(s))
    older = anchors[:bisect_left(anchors, end)] if end else anchors
    page = older[-limit:]
    return (page[0] if page else None), end, len(older) > limit, cursor is not None and not page



def handles_codex_work(span: dict, scopes: set[str]) -> bool:
    if span.get('trace_id') not in scopes or span['attributes'].get('agent_id'):
        return False
    name = span['name']
    return bool(source_turn(span) or name.startswith('tool.')
                or name in ('assistant_response', 'assistant.thinking'))


def _step_uuid(span: dict) -> str | None:
    return span.get('turn_uuid') or span['attributes'].get('turn_uuid')


def _main_owner(span: dict, by_id: dict) -> dict | None:
    visited = set()
    trace_id = span['trace_id']
    while span and span.get('trace_id') == trace_id and span['span_id'] not in visited:
        if is_main_input(span):
            return span
        if span['attributes'].get('agent_id'):
            return None
        visited.add(span['span_id'])
        span = by_id.get(span.get('parent_id'))
    return None


def _step_owner(span: dict, steps: dict, by_id: dict) -> str | None:
    trace_id = span['trace_id']
    if span['attributes'].get('codex_command_thread_id', trace_id) != trace_id:
        return None
    turn = source_turn(span)
    candidates = {}
    for anchor in steps.get((trace_id, _step_uuid(span)), ()):
        if anchor is span:
            continue
        owner = _main_owner(anchor, by_id)
        if owner and (not turn or owner['attributes'].get('prompt_id') == turn):
            if owner['span_id'] not in candidates or anchor['name'] == 'assistant_response':
                candidates[owner['span_id']] = anchor['span_id']
    if len(candidates) != 1:
        return None
    prompt, anchor = next(iter(candidates.items()))
    return prompt if span['name'] in ('assistant_response', 'assistant.thinking') else anchor


def _repair_premature_parent(span: dict, by_id: dict, turns: dict) -> None:
    order = span.get('codex_issue_row')
    if not order or not _is_main_thread_work(span):
        return
    parent = by_id.get(span.get('parent_id'))
    if not parent or order >= (parent.get('codex_submit_id') or 0):
        return
    turn = source_turn(span)
    if parent['attributes'].get('prompt_id') == turn:
        inputs = turns.get((span['trace_id'], turn), [])
        if inputs and (owner := _issued_owner(span, inputs, order)):
            span['parent_id'] = owner


def assign_codex_work(spans: list[dict], by_id: dict, scopes: set[str]) -> None:
    if not scopes:
        return
    turns = codex_turn_inputs(spans, scopes)
    pending = {s['trace_id']: s for s in sorted(spans, key=input_order)
               if s.get('prompt_start_time') and s['span_id'].startswith('promptlive-')
               and s.get('status_code') == 'PENDING'}
    steps = defaultdict(list)
    for span in spans:
        if (span.get('trace_id') in scopes and span.get('attributes') is not None
                and span['name'] in ('assistant_response', 'assistant.thinking')
                and (step := _step_uuid(span))):
            steps[span['trace_id'], step].append(span)

    # Resolve the step anchors before following their parent chains for tools.
    for span in sorted(spans, key=lambda s: s['name'] not in
                       ('assistant_response', 'assistant.thinking')):
        _repair_premature_parent(span, by_id, turns)
        if span.get('parent_id') or is_main_input(span) or not handles_codex_work(span, scopes):
            continue
        span['parent_id'] = (_step_owner(span, steps, by_id)
                             or codex_source_owner(span, turns, pending.get(span['trace_id'])))
