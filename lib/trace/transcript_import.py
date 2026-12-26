"""Import a provider's on-disk transcripts into the trace store on demand.

Backs `regin trace import-transcripts`: sessions whose hooks never ran (a
WorkBuddy conversation from before regin's hooks were installed) still get
their spans and turn usage. It goes through the same posters as the hook
and live-rescan paths, so the span ids — and therefore idempotency — are the
ones those paths produce.
"""

from __future__ import annotations

import glob
from pathlib import Path

from lib.activity_log import get_activity_logger

log = get_activity_logger("trace_ingest")


def _codebuddy_trace_id(path: str) -> str | None:
    from lib.trace.codebuddy_transcript import transcript_session_id
    return transcript_session_id(path)


def _codex_trace_id(path: str) -> str | None:
    """A subagent rollout is not a session of its own: it is posted under
    its parent by `reconcile_subagents`."""
    from lib.trace.codex_transcript import is_subagent_rollout, thread_id
    return None if is_subagent_rollout(path) else thread_id(path)


def _agy_trace_id(path: str) -> str | None:
    """Skip non-conversation DBs lacking a `steps` table and subagent DBs
    (reconciled under their parent via `conversation_summaries.db`)."""
    from lib.trace.agy_transcript import (
        conversation_id_from_db,
        is_subagent_conversation,
    )
    conv_id = conversation_id_from_db(path)
    if not conv_id:
        return None
    summaries_db = Path(path).parent.parent / 'conversation_summaries.db'
    if is_subagent_conversation(summaries_db, conv_id):
        return None
    return conv_id


# transcript_format -> (glob under transcript_projects_dir, path -> trace id
# or None when the file is not a session of its own, reconcile subagents).
_FORMATS = {
    'agy': ('*.db', _agy_trace_id, True),
    'codebuddy': ('*/*.jsonl', _codebuddy_trace_id, False),
    'codex': ('**/rollout-*.jsonl', _codex_trace_id, True),
}


def _format(provider):
    return _FORMATS.get(getattr(provider, 'transcript_format', 'claude'))


def importable(provider) -> bool:
    return _format(provider) is not None


def transcript_paths(provider, session: str | None = None) -> list[str]:
    if session:
        found = provider.find_session_transcript(session)
        return [found] if found else []
    pattern = _format(provider)[0]
    base = provider.transcript_projects_dir()
    return sorted(glob.glob(str(Path(base) / pattern), recursive=True))


def _hook_resolved_calls(trace_id: str) -> set[str]:
    """tool_use_ids a hook already wrote a finished tool span for. Those calls
    keep the hook row alone: a transcript twin would count twice in every
    ingest-time aggregate."""
    from lib.orm.engine import get_connection
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT DISTINCT COALESCE(tool_use_id, json_extract(attributes, '$.tool_use_id')) "
            "FROM session_spans WHERE trace_id = ? AND agent_id IS NULL AND name LIKE 'tool.%' "
            "AND status_code != 'PENDING' "
            "AND json_extract(attributes, '$.codex_command_live') IS NULL "
            "AND json_extract(attributes, '$.transcript_source') IS NULL",
            (trace_id,)).fetchall()
    finally:
        conn.close()
    return {r[0] for r in rows if r[0]}


def _without_hooked_calls(usage, trace_id: str):
    from lib.trace.codex_collaboration import is_user_notice

    hooked = _hook_resolved_calls(trace_id)
    if not hooked:
        return usage
    from dataclasses import replace
    return replace(usage, tool_spans=tuple(
        s for s in usage.tool_spans
        if (s['attributes'].get('tool_use_id') not in hooked
            or s['attributes'].get('collaboration_operation')
            or s['name'] in ('tool.apply_patch', 'tool.view_image')
            or is_user_notice(s['name']))))


def import_session(provider, path: str) -> tuple[str | None, list[str]]:
    """Ingest one transcript under its own sessionId. Returns that id (None
    when the file holds nothing to ingest) and the posts the store rejected."""
    from hook_manager.handlers.turn_trace.entry import (
        _post_transcript_usage, _text_capture_config,
    )
    from lib import hook_plugin
    from lib.trace.in_process_ingest import in_process_ingest

    _pattern, trace_id_of, with_subagents = _format(provider)
    trace_id = trace_id_of(path)
    if not trace_id:
        return None, []
    capture_text, max_text_bytes, read_cap = _text_capture_config()
    usage = provider.parse_transcript(path, max_text_bytes=read_cap)
    if usage is None:
        return None, []
    usage = _without_hooked_calls(usage, trace_id)
    previous = hook_plugin._active_agent_type
    hook_plugin.set_active_agent_type(provider.provider_id)
    try:
        with in_process_ingest() as errors:
            if getattr(provider, 'transcript_format', 'claude') in ('codex', 'agy'):
                from types import SimpleNamespace
                from hook_manager.handlers.turn_trace.cache import _load_seen
                from hook_manager.handlers.turn_trace.span_posters import (
                    _post_prompt_anchor_spans,
                )
                _post_prompt_anchor_spans(
                    trace_id,
                    [SimpleNamespace(prompt_uuid=k) for k in usage.prompt_texts],
                    usage.prompt_texts, usage.prompt_timestamps,
                    usage.prompt_image_parts, _load_seen(trace_id),
                    usage.prompt_ids,
                )
            _post_transcript_usage(trace_id, usage, None, capture_text=capture_text,
                                   max_text_bytes=max_text_bytes, effort_level=None,
                                   with_tool_spans=True)
            if with_subagents:
                provider.reconcile_subagents(trace_id)
    finally:
        hook_plugin.set_active_agent_type(previous)
    if errors:
        log.error("transcript_import_failed", provider=provider.provider_id,
                  trace_id=trace_id, path=path, errors=errors[:5])
    else:
        log.write("transcript_imported", provider=provider.provider_id,
                  trace_id=trace_id, path=path)
    return trace_id, errors


def import_transcripts(provider, session: str | None = None) -> dict:
    counts = {'imported': 0, 'empty': 0, 'failed': 0}
    for path in transcript_paths(provider, session):
        trace_id, errors = import_session(provider, path)
        if trace_id is None:
            counts['empty'] += 1
        elif errors:
            counts['failed'] += 1
        else:
            counts['imported'] += 1
    return counts
