"""Nest a Codex session's subagents under their spawn calls.

A Codex subagent is its own thread with its own rollout, named by the child
thread id. Its hooks fire under the PARENT's ``session_id`` tagged
``agent_id`` = that child thread id, so its tool spans already land on the
parent scoped to the agent; its prompt, reasoning and replies exist only in
its rollout.

Unlike CodeBuddy, the launch edge is an identity, not a content match: the
``spawn_agent`` call's output names the child thread (``receiver_thread_ids``
on the item model, ``{"agent_id": …}`` in the legacy output), and the child
rollout's ``session_meta`` names its parent back. A rollout whose parent is
not this session is ignored.

Idempotent: spans post under stable ids and the stamps are value-stable
``json_set`` / column UPDATEs, so every Stop / SubagentStop and each
live-rescan poll may re-run it.
"""

from __future__ import annotations

from collections import defaultdict

from lib.activity_log import get_activity_logger

_log = get_activity_logger("trace_ingest")


def subagent_rollouts(provider, main_path: str) -> list[tuple[str, str, str]]:
    """`(agent_id, spawn tool_use_id, rollout path)` per subagent of the
    session at `main_path` whose rollout is on disk and names it as parent."""
    from lib.trace.codex_transcript import parent_thread_id, session_meta, spawn_edges
    parent = session_meta(main_path).get('id')
    out = []
    for tool_use_id, agent_id in spawn_edges(main_path):
        path = provider.find_session_transcript(agent_id)
        if path and parent and parent_thread_id(session_meta(path)) == parent:
            out.append((agent_id, tool_use_id, path))
    return out


def _post_stream(trace_id: str, provider, agent_id: str, path: str, seen) -> object:
    from hook_manager.handlers.subagent_lifecycle import (
        _post_subagent_turns, post_subagent_prompts, subagent_response_capture,
    )
    from lib.trace.codex_transcript import user_prompts
    post_subagent_prompts(trace_id, agent_id, user_prompts(path), seen=seen)
    capture, read_cap = subagent_response_capture()
    usage = provider.parse_transcript(path, max_text_bytes=read_cap)
    if usage is not None and capture:
        _post_subagent_turns(trace_id, usage, agent_id, seen)
    if usage is not None:
        from hook_manager.handlers.turn_trace.transcript_tool_spans import post_transcript_tool_spans
        post_transcript_tool_spans(trace_id, usage, seen or set(), capture, agent_id=agent_id)
    return usage


def _existing_markers(trace_id: str) -> dict:
    from lib.orm.engine import get_connection

    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT name, agent_id, start_time FROM session_spans WHERE trace_id = ? "
            "AND name IN ('subagent.start', 'subagent.stop') ORDER BY start_time",
            (trace_id,)).fetchall()
    finally:
        conn.close()
    markers = defaultdict(list)
    for row in rows:
        markers[row['agent_id'], row['name']].append(row['start_time'])
    return markers


def _post_activity_markers(trace_id: str, path: str) -> None:
    from lib.hook_plugin import post_span
    from lib.trace.codex_transcript import entry_key, subagent_activity
    from lib.trace.subagent_trace import subagent_trace_id

    activity = subagent_activity(path)
    if not activity:
        return
    existing = _existing_markers(trace_id)
    events = defaultdict(list)
    for item, ts, details in activity:
        agent_id = item.get('agent_thread_id')
        if isinstance(agent_id, str) and agent_id:
            events[agent_id].append((item, ts, details))
    for agent_id, records in events.items():
        launch, segments = _activity_segments(records)
        for index, (start, stop) in enumerate(segments):
            item, ts, details = start
            end = segments[index + 1][0][1] if index + 1 < len(segments) else None
            title = (item.get('agent_path') or agent_id).rsplit('/', 1)[-1]
            attrs = {'agent_id': agent_id, 'agent_type': 'codex', 'description': title,
                     'child_trace_id': subagent_trace_id(agent_id), 'launch_tool_use_id': launch}
            if index and (prompt := details.get('collaboration_message')):
                attrs['agent_segment_prompt'] = prompt
            for kind, event in (('start', start), ('stop', stop)):
                if event is None:
                    continue
                name = f'subagent.{kind}'
                lower = '' if index == 0 and kind == 'start' else ts
                if any(lower <= stamp and (end is None or stamp < end)
                       for stamp in existing[agent_id, name]):
                    continue
                post_span(trace_id=trace_id, name=name, start_time=event[1], end_time=event[1],
                          span_id=f'codex-{name}-{entry_key(trace_id, event[0]["id"])}',
                          attributes=attrs)


def _activity_segments(records: list) -> tuple[str | None, list]:
    launch = None
    open_run = None
    segments = []
    for record in records:
        item, _, details = record
        kind = item.get('kind')
        if kind == 'started' and launch is None:
            launch = item['id']
            open_run = record
        elif kind == 'completed' and open_run:
            segments.append((open_run, record))
            open_run = None
        elif (kind == 'interacted' and launch and open_run is None
              and details.get('collaboration_operation') in ('followup_task', 'resume_agent')):
            open_run = record
    if open_run:
        segments.append((open_run, None))
    return launch, segments


def _identity_title(meta: dict) -> str | None:
    from lib.trace.codex_transcript import _dict
    spawn = _dict(_dict(_dict(meta.get('source')).get('subagent')).get('thread_spawn'))
    agent_path = meta.get('agent_path') or spawn.get('agent_path')
    if agent_path:
        return agent_path.rstrip('/').rsplit('/', 1)[-1]
    return meta.get('agent_nickname') or spawn.get('agent_nickname')


def _launch_prompt(conn, trace_id: str, tool_use_id: str) -> str | None:
    import json
    rows = conn.execute(
        "SELECT attributes FROM session_spans WHERE trace_id = ? "
        "AND name LIKE 'tool.%' AND json_extract(attributes, '$.tool_use_id') = ?",
        (trace_id, tool_use_id)).fetchall()
    for row in rows:
        attrs = json.loads(row['attributes'] or '{}')
        prompt = attrs.get('collaboration_message')
        if isinstance(prompt, str) and prompt.strip():
            return prompt
    return None


def _stamp_identity(conn, trace_id: str, agent_id: str, path: str,
                    tool_use_id: str) -> None:
    from lib.trace.codex_transcript import session_meta, user_prompts
    meta = session_meta(path)
    title = _identity_title(meta)
    prompts = user_prompts(path)
    prompt = prompts[0][0] if prompts else _launch_prompt(conn, trace_id, tool_use_id)
    preview = prompt[:500] if prompt else None
    values = {'description': title or (preview[:80] if preview else None),
              'prompt': prompt,
              'prompt_preview': preview, 'prompt_unavailable': not bool(preview)}
    import json
    conn.execute(
        "UPDATE session_spans SET attributes = json_patch(attributes, ?) "
        "WHERE trace_id = ? AND name IN ('subagent.start', 'subagent.stop') "
        "AND json_extract(attributes, '$.agent_id') = ?",
        (json.dumps({k: v for k, v in values.items() if v is not None}), trace_id, agent_id))


def _stamp(trace_id: str, agents, usages: dict) -> int:
    from lib.orm.engine import get_connection
    from lib.trace.claude_subagents import _agent_totals, _stamp_launch_link
    conn = get_connection()
    try:
        linked = 0
        for agent_id, tool_use_id, path in agents:
            _stamp_identity(conn, trace_id, agent_id, path, tool_use_id)
            if _stamp_launch_link(conn, trace_id, agent_id, tool_use_id):
                linked += 1
            usage = usages.get(agent_id)
            if usage is not None:
                _stamp_latest_stop(conn, trace_id, agent_id, _agent_totals(usage))
        conn.commit()
        return linked
    finally:
        conn.close()


def _stamp_latest_stop(conn, trace_id: str, agent_id: str, totals: tuple) -> None:
    rows = conn.execute(
        "SELECT id FROM session_spans WHERE trace_id = ? AND agent_id = ? "
        "AND name = 'subagent.stop' ORDER BY start_time DESC, id DESC",
        (trace_id, agent_id)).fetchall()
    if not rows:
        return
    conn.executemany(
        "UPDATE session_spans SET cost_usd = ?, input_tokens = ?, output_tokens = ? WHERE id = ?",
        [(*totals, rows[0]['id']), *((None, None, None, row['id']) for row in rows[1:])])


def reconcile_codex_subagents(provider, trace_id: str, *, seen=None) -> dict:
    """Post every subagent's prompt and turns tagged with its ``agent_id``,
    and stamp its markers with the spawning call and its spend. ``seen`` is
    the session's posted-uuid cache; None posts everything."""
    main = provider.find_session_transcript(trace_id)
    if main:
        _post_activity_markers(trace_id, main)
    agents = subagent_rollouts(provider, main) if main else []
    if not agents:
        return {"subagents": 0, "linked": 0}
    usages = {agent_id: _post_stream(trace_id, provider, agent_id, path, seen)
              for agent_id, _tool_use_id, path in agents}
    linked = _stamp(trace_id, agents, usages)

    from lib.trace.trace_service import projection_cache
    projection_cache.invalidate(trace_id)
    result = {"subagents": len(agents), "linked": linked}
    _log.write("codex_subagents_reconciled", trace_id=trace_id, **result)
    return result
