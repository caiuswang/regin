"""Nest Antigravity (`agy`) subagent conversations under their parent session.

Subagent conversations live alongside parent DBs in
``~/.gemini/antigravity-cli/conversations/<child_id>.db`` and are linked to
their parent in ``conversation_summaries.db`` via ``conversation_parents`` and
``conversation_summaries.{parent_conversation_id,spawner_conversation_id}``.
"""

from __future__ import annotations

from lib.activity_log import get_activity_logger
from lib.trace.agy_transcript import (
    conversation_id_from_db,
    discover_subagent_ids,
    entry_key,
    spawn_edges,
    subagent_parent_ids,
    user_prompts,
)

_log = get_activity_logger("trace_ingest")


def discover_subagent_sessions() -> list[str]:
    from lib.providers import build_provider

    provider = build_provider("agy")
    return [
        sid for sid in subagent_parent_ids(provider.summaries_db_path())
        if (main := provider.find_session_transcript(sid))
        and subagent_db_paths(provider, main)
    ]


def backfill_agy_subagents(trace_id: str) -> dict:
    from lib.providers import build_provider
    from lib.trace.in_process_ingest import in_process_ingest

    with in_process_ingest() as errors:
        result = reconcile_agy_subagents(build_provider("agy"), trace_id)
    if errors:
        raise RuntimeError(errors[0])
    return result


def subagent_db_paths(provider, main_path: str) -> list[tuple[str, str]]:
    """`(child_id, db_path)` for every subagent of `main_path` on disk."""
    parent_id = conversation_id_from_db(main_path)
    if not parent_id:
        return []
    child_ids = discover_subagent_ids(provider.summaries_db_path(), parent_id)
    out: list[tuple[str, str]] = []
    for child_id in child_ids:
        child_path = provider.find_session_transcript(child_id)
        if child_path:
            out.append((child_id, child_path))
    return out


def _marker_timestamps(usage, prompts: list) -> tuple[str | None, str | None]:
    first_turn = usage.turns[0].timestamp if usage and usage.turns else None
    last_turn = usage.turns[-1].timestamp if usage and usage.turns else None
    start_ts = (prompts[0][1] if prompts else None) or first_turn
    return start_ts, last_turn or start_ts


def _marker_attrs(
    child_id: str,
    prompts: list,
    edge: tuple[str, str | None, str | None] | None,
) -> dict[str, object]:
    from lib.trace.subagent_trace import subagent_trace_id

    launch_id, desc, launch_prompt = edge or (None, None, None)
    attrs: dict[str, object] = {
        "agent_id": child_id,
        "agent_type": "agy",
        "child_trace_id": subagent_trace_id(child_id),
    }
    if launch_id:
        attrs["launch_tool_use_id"] = launch_id
    if desc:
        attrs["description"] = desc
    prompt_text = (prompts[0][0] if prompts else None) or launch_prompt
    if prompt_text:
        attrs["prompt"] = prompt_text
        attrs["prompt_preview"] = prompt_text[:500]
    return attrs


def _post_markers(
    trace_id: str,
    child_id: str,
    usage,
    prompts: list,
    edge: tuple[str, str | None, str | None] | None,
    *,
    live: bool,
) -> None:
    from lib.hook_plugin import post_span

    start_ts, end_ts = _marker_timestamps(usage, prompts)
    attrs = _marker_attrs(child_id, prompts, edge)
    key = entry_key(trace_id, child_id)
    post_span(
        trace_id=trace_id,
        name="subagent.start",
        span_id=f"agy-subagent.start-{key}",
        start_time=start_ts,
        end_time=start_ts,
        attributes=attrs,
    )
    if not (live and (usage is None or usage.main_turn_open)):
        post_span(
            trace_id=trace_id,
            name="subagent.stop",
            span_id=f"agy-subagent.stop-{key}",
            start_time=end_ts,
            end_time=end_ts,
            attributes=attrs,
        )


def _post_stream(trace_id: str, provider, child_id: str, path: str, prompts, seen):
    from hook_manager.handlers.subagent_lifecycle import (
        _post_subagent_turns,
        post_subagent_prompts,
        subagent_response_capture,
    )
    from hook_manager.handlers.turn_trace.transcript_tool_spans import (
        post_transcript_tool_spans,
    )

    post_subagent_prompts(trace_id, child_id, prompts, seen=seen)
    capture, read_cap = subagent_response_capture()
    usage = provider.parse_transcript(path, max_text_bytes=read_cap)
    if usage is not None and capture:
        _post_subagent_turns(trace_id, usage, child_id, seen)
    if usage is not None:
        post_transcript_tool_spans(trace_id, usage, seen or set(), capture, agent_id=child_id)
    return usage


def _stamp_subagents(
    trace_id: str,
    children: list[tuple[str, str]],
    edges: dict[str, tuple[str, str | None, str | None]],
    usages: dict[str, object],
) -> int:
    from lib.orm.engine import get_connection
    from lib.trace.claude_subagents import (
        _agent_totals,
        _stamp_launch_link,
        _stamp_stop_marker,
    )

    conn = get_connection()
    try:
        linked = 0
        for child_id, _path in children:
            edge = edges.get(child_id)
            call_id = edge[0] if edge else None
            if _stamp_launch_link(conn, trace_id, child_id, call_id):
                linked += 1
            usage = usages.get(child_id)
            if usage is not None:
                _stamp_stop_marker(conn, trace_id, child_id, *_agent_totals(usage))
        conn.commit()
        return linked
    finally:
        conn.close()


def reconcile_agy_subagents(
    provider, trace_id: str, *, seen=None, live: bool = False
) -> dict:
    """Discover subagent DBs from `conversation_summaries.db`, post their spans
    under `trace_id`, and stamp launch links + spend onto subagent markers."""
    main = provider.find_session_transcript(trace_id)
    children = subagent_db_paths(provider, main) if main else []
    if not children:
        return {"subagents": 0, "linked": 0}
    edges = spawn_edges(main) if main else {}
    usages: dict[str, object] = {}
    for child_id, child_path in children:
        prompts = user_prompts(child_path)
        usage = _post_stream(trace_id, provider, child_id, child_path, prompts, seen)
        usages[child_id] = usage
        _post_markers(trace_id, child_id, usage, prompts, edges.get(child_id), live=live)
    linked = _stamp_subagents(trace_id, children, edges, usages)

    from lib.trace.trace_service import projection_cache

    projection_cache.invalidate(trace_id)
    result = {"subagents": len(children), "linked": linked}
    _log.write("agy_subagents_reconciled", trace_id=trace_id, **result)
    return result
