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
    return usage


def _stamp(trace_id: str, agents, usages: dict) -> int:
    from lib.orm.engine import get_connection
    from lib.trace.claude_subagents import (
        _agent_totals, _stamp_launch_link, _stamp_stop_marker,
    )
    conn = get_connection()
    try:
        linked = 0
        for agent_id, tool_use_id, _path in agents:
            if _stamp_launch_link(conn, trace_id, agent_id, tool_use_id):
                linked += 1
            usage = usages.get(agent_id)
            if usage is not None:
                _stamp_stop_marker(conn, trace_id, agent_id, *_agent_totals(usage))
        conn.commit()
        return linked
    finally:
        conn.close()


def reconcile_codex_subagents(provider, trace_id: str, *, seen=None) -> dict:
    """Post every subagent's prompt and turns tagged with its ``agent_id``,
    and stamp its markers with the spawning call and its spend. ``seen`` is
    the session's posted-uuid cache; None posts everything."""
    main = provider.find_session_transcript(trace_id)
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
