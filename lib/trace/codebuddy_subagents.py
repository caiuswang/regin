"""Nest a CodeBuddy-family session's subagents under their own markers.

CodeBuddy Code (and WorkBuddy, which embeds it) runs a subagent as a child
session and writes it to ``<slug>/<sessionId>/subagents/agent-<id>.jsonl`` in
the main transcript's own format. Its hooks fire under the PARENT's
``session_id``, tagged ``agent_id`` = that file's stem, so the tool spans land
on the parent already scoped to the agent. The prompt and the model's turns
exist only in the file, and nothing on disk or in a hook payload names the
``Agent`` call that launched it.

That edge is recovered by content: the subagent's first user turn is the
launch call's ``prompt`` argument, verbatim. Parallel launches with identical
prompts are told apart by launch order, which is also the order their
transcripts open in — and if they are identical, either pairing reads the same.

Idempotent: spans post under stable ids and the stamps are value-stable
``json_set`` / column UPDATEs, so every SubagentStart / SubagentStop / Stop and
each live-rescan poll may re-run it.
"""

from __future__ import annotations

from pathlib import Path

from lib.activity_log import get_activity_logger

_log = get_activity_logger("trace_ingest")


def _agents(provider, main_path: str) -> list[tuple[str, str, list]]:
    """`(agent_id, path, prompts)` per subagent, ordered by when it was asked."""
    from lib.trace.codebuddy_transcript import user_prompts
    out = []
    for path in provider.subagent_transcript_paths(main_path):
        out.append((Path(path).stem, path, user_prompts(path)))
    out.sort(key=lambda a: ((a[2][0][1] or '') if a[2] else '', a[0]))
    return out


def match_launches(agents, launches) -> dict[str, tuple[str, str | None]]:
    """`agent_id -> (callId, description)`: each agent claims the earliest
    unclaimed launch whose prompt is its first turn."""
    claimed: set[str] = set()
    out: dict[str, tuple[str, str | None]] = {}
    for agent_id, _path, prompts in agents:
        if not prompts:
            continue
        first = prompts[0][0]
        for call_id, prompt, description in launches:
            if call_id not in claimed and prompt == first:
                claimed.add(call_id)
                out[agent_id] = (call_id, description)
                break
    return out


def _post_stream(trace_id: str, provider, agent_id: str, path: str, prompts,
                 seen) -> object:
    from hook_manager.handlers.subagent_lifecycle import (
        _post_subagent_turns, post_subagent_prompts, subagent_response_capture,
    )
    post_subagent_prompts(trace_id, agent_id, prompts, seen=seen)
    capture, read_cap = subagent_response_capture()
    usage = provider.parse_transcript(path, max_text_bytes=read_cap)
    if usage is not None and capture:
        _post_subagent_turns(trace_id, usage, agent_id, seen)
    return usage


def _stamp(trace_id: str, agents, links: dict[str, str], usages: dict) -> int:
    from lib.orm.engine import get_connection
    from lib.trace.claude_subagents import (
        _agent_totals, _stamp_launch_link, _stamp_stop_marker,
    )
    conn = get_connection()
    try:
        linked = 0
        for agent_id, _path, _prompts in agents:
            call_id, description = links.get(agent_id, (None, None))
            if _stamp_launch_link(conn, trace_id, agent_id, call_id):
                linked += 1
            if description:
                _stamp_description(conn, trace_id, agent_id, description)
            usage = usages.get(agent_id)
            if usage is not None:
                _stamp_stop_marker(conn, trace_id, agent_id, *_agent_totals(usage))
        conn.commit()
        return linked
    finally:
        conn.close()


def _stamp_description(conn, trace_id: str, agent_id: str, description: str) -> None:
    """The launch's description on the markers — what the child trace's header
    and the roster title an agent by. The SubagentStart payload carries none."""
    conn.execute(
        "UPDATE session_spans SET attributes = json_set(attributes, '$.description', ?) "
        " WHERE trace_id = ? AND name IN ('subagent.start', 'subagent.stop') "
        "   AND json_extract(attributes, '$.agent_id') = ? "
        "   AND json_extract(attributes, '$.description') IS NULL",
        (description, trace_id, agent_id))


def reconcile_codebuddy_subagents(provider, trace_id: str, *, seen=None) -> dict:
    """Post every subagent's prompt and turns tagged with its ``agent_id``,
    and stamp its markers with the launching call and its spend. ``seen`` is
    the session's posted-uuid cache; None posts everything."""
    from lib.trace.codebuddy_transcript import launch_calls
    main = provider.find_session_transcript(trace_id)
    agents = _agents(provider, main) if main else []
    if not agents:
        return {"subagents": 0, "linked": 0}
    links = match_launches(agents, launch_calls(main))
    usages = {agent_id: _post_stream(trace_id, provider, agent_id, path, prompts, seen)
              for agent_id, path, prompts in agents}
    linked = _stamp(trace_id, agents, links, usages)

    from lib.trace.trace_service import projection_cache
    projection_cache.invalidate(trace_id)
    result = {"subagents": len(agents), "linked": linked}
    _log.write("codebuddy_subagents_reconciled", trace_id=trace_id, **result)
    return result
