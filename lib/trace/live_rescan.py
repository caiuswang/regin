"""Server-side live transcript rescan, triggered by the trace view's poll.

Assistant text/thinking has no Claude Code hook — it lands only in the
transcript file, which the hooks scan only when a hook fires (PostToolUse /
Stop / SubagentStop). During a long agentic turn (or a running subagent) the
file is flushed between hook events, so the text waits for the next hook —
seconds for the main agent, until SubagentStop for a subagent.

This closes that gap: while someone is viewing a session, the `/map?shallow`
poll fires a fire-and-forget rescan that re-reads the main transcript (and any
subagent transcripts) and ingests turns the hook scan hasn't posted yet, so
they appear within a poll or two. It reuses the exact hook emission (which
posts to localhost), gated by the per-session seen-uuid cache so a steady
session costs one transcript read and zero posts. Deduped per trace so
overlapping polls don't pile up threads.
"""

from __future__ import annotations

import glob
import os
import threading
import time
from pathlib import Path

from lib.trace.alias import SDK_RUN_PREFIX, canonical_trace_id

_running: set = set()
_lock = threading.Lock()
# path -> last-seen mtime, so an idle/ended session's poll skips the
# transcript re-read entirely (a cheap stat instead of a parse every 4s).
_last_mtime: dict = {}
# trace_id -> (main-transcript mtime, monotonic wall) of the last COMPLETED
# rescan. `trigger_rescan` skips spawning a thread when the file hasn't changed
# since that rescan AND we ran one within `_MIN_RESCAN_INTERVAL_SEC` — so a
# multi-viewer idle session doesn't pay a thread + roster/gate queries on every
# 4s poll. A changed file, a never-scanned trace, or one past the interval is
# never skipped.
_rescan_gate: dict = {}
_MIN_RESCAN_INTERVAL_SEC = 10.0
# Only walk the transcript for lost tool spans when a PENDING placeholder has
# been stuck this long — generous enough that a live PostToolUse (which posts
# within ~seconds) is never raced into a duplicate span; a genuinely lost span
# is stuck far longer.
_BACKFILL_PENDING_AGE_SEC = 60
# trace_id -> ResumableScanState for the main transcript. Persists the scan
# accumulator + committed byte offset across polls so a changed file costs
# O(new bytes) to parse, not O(file size). See lib/trace/transcript_usage.py.
_scan_states: dict = {}
# trace_id -> {subagent_path: ResumableScanState}. Same idea, per subagent
# transcript (each subagent writes its own jsonl under <session>/subagents/).
_sub_scan_states: dict = {}
# trace_id -> AgentProvider, so the per-poll transcript lookup doesn't re-read
# sessions.agent_type. Cleared wholesale past `_MAX_TRACKED`.
_provider_cache: dict = {}
# LRU cap on the live accumulator maps. The SessionEnd hook fires in a
# separate subprocess and can't reach this server-process state, so there's
# no clean session-end signal to evict on; instead we bound the set to the
# most-recently-rescanned traces. A dropped-but-still-live session just
# re-parses once on its next poll (offset 0) and then resumes incrementally.
_MAX_TRACKED = 32


def _bound_tracked() -> None:
    """Evict least-recently-rescanned traces beyond `_MAX_TRACKED`. Dicts keep
    insertion order and `_do_rescan` re-inserts each touched trace at the end,
    so `next(iter(...))` is the oldest."""
    for store in (_scan_states, _sub_scan_states):
        while len(store) > _MAX_TRACKED:
            store.pop(next(iter(store)), None)


def _wal_path(path: str) -> str | None:
    return f'{path}-wal' if path.endswith('.db') else None


def _path_freshness(path: str):
    """Freshness token for `path`. For SQLite `.db` files, includes the sibling
    `-wal` mtime and size because SQLite WAL writes do not advance the main
    `.db` mtime between checkpoints."""
    try:
        main_mtime = os.path.getmtime(path)
    except OSError:
        return None
    wal = _wal_path(path)
    if wal is None:
        return main_mtime
    try:
        st = os.stat(wal)
        return (main_mtime, st.st_mtime, st.st_size)
    except OSError:
        return (main_mtime, None, None)


def _file_changed(path: str) -> bool:
    """True (and records the new freshness token) when `path` (or its `-wal`
    for SQLite DBs) changed since the last scan. An unreadable path is treated
    as unchanged (skip)."""
    token = _path_freshness(path)
    if token is None:
        return False
    if _last_mtime.get(path) == token:
        return False
    _last_mtime[path] = token
    return True


def _subagent_glob(main_path: str) -> str:
    """Glob for a session's subagent transcripts (`<session>/subagents/
    agent-*.jsonl`). Used by the Claude-format rescan, which parses them; the
    throttle gate goes through the provider so a non-Claude layout is stat'd
    where it actually lives."""
    return str(Path(main_path).with_suffix('') / 'subagents' / 'agent-*.jsonl')


def _subagent_paths(trace_id: str, main_path: str) -> list[str]:
    """This session's subagent transcripts, per its provider. Guarded: a
    provider that cannot resolve them must not sink the whole rescan."""
    try:
        return _session_provider(trace_id).subagent_transcript_paths(main_path)
    except Exception:
        return []


def _max_transcript_mtime(trace_id: str, main_path: str) -> float | None:
    """Newest mtime across the main transcript, any SQLite `-wal` sidecar, AND
    every subagent transcript. The gate compares this (not the main mtime
    alone) so a WAL write or a subagent streaming while the main file is static
    still defeats the throttle and gets rescanned."""
    newest: float | None = None
    for path in (main_path, *_subagent_paths(trace_id, main_path)):
        wal = _wal_path(path)
        candidates = (path, wal) if wal else (path,)
        for candidate in candidates:
            try:
                mtime = os.path.getmtime(candidate)
            except OSError:
                continue
            if newest is None or mtime > newest:
                newest = mtime
    return newest


def _safe_mtime(path: str) -> float | None:
    try:
        return os.path.getmtime(path)
    except OSError:
        return None


def _wal_stat(path: str) -> tuple[str, float, int] | None:
    wal = _wal_path(path)
    if not wal:
        return None
    try:
        st = os.stat(wal)
        return (wal, st.st_mtime, st.st_size)
    except OSError:
        return None


def _transcript_freshness(trace_id: str, main_path: str):
    """Combined freshness token for the rescan throttle: max mtime plus any
    SQLite `-wal` (mtime, size) in a single pass over main + subagent paths so
    even a same-tick WAL append or in-place overwrite defeats the throttle."""
    mtimes: list[float] = []
    wal_sigs: list[tuple[str, float, int]] = []
    for path in (main_path, *_subagent_paths(trace_id, main_path)):
        mt = _safe_mtime(path)
        if mt is not None:
            mtimes.append(mt)
        ws = _wal_stat(path)
        if ws is not None:
            wal_sigs.append(ws)
            mtimes.append(ws[1])
    if not mtimes:
        return None
    newest = max(mtimes)
    return (newest, tuple(wal_sigs)) if wal_sigs else newest


def _session_provider(trace_id: str):
    """Provider adapter for this trace, memoized on the recorded agent_type.

    `trigger_rescan` runs on every 4s poll, so the lookup has to stay off the
    DB for a steady session; `sessions.agent_type` is written once at
    SessionStart and never changes, so a hit is permanently valid. A session
    with no agent_type yet is left uncached so it can be re-resolved once the
    SessionStart ingest lands."""
    provider = _provider_cache.get(trace_id)
    if provider is not None:
        return provider
    from lib.providers.base import provider_for_agent_type, session_agent_type
    agent_type = session_agent_type(trace_id)
    provider = provider_for_agent_type(agent_type)
    if agent_type:
        if len(_provider_cache) > _MAX_TRACKED:
            _provider_cache.clear()
        _provider_cache[trace_id] = provider
    return provider


def _find_main_transcript(trace_id: str) -> str | None:
    """The session's own transcript, found by trace_id through the provider
    that wrote it (avoids reconstructing the CLI's cwd→dir encoding, and keeps
    a Kimi session off Claude's ~/.claude/projects layout)."""
    return _session_provider(trace_id).find_session_transcript(trace_id)


def _selfheal_ghost_agents(trace_id: str) -> None:
    """Reconstruct subagent.start/stop markers lost to an ingest outage:
    agent_id-tagged spans with no start marker. Gated on one cheap EXISTS; the
    reconstruction is idempotent (deterministic substart-sa-* ids). Own guard so
    a heal failure can't lose the caller's scan states."""
    try:
        from lib.trace.repair import has_ghost_agents, reconstruct_subagent_markers
        if has_ghost_agents(trace_id):
            reconstruct_subagent_markers(trace_id)
    except Exception:
        pass


def _selfheal_lost_tool_spans(trace_id: str, main_changed: bool) -> None:
    """Recover tool.* spans (stuck pendings, lost TaskCreate/TaskUpdate,
    user-interrupted calls) the live PostToolUse path never posted. Only when
    the main transcript changed this poll AND a pending has been stuck past the
    age gate — a healthy session pays one cheap EXISTS, not a transcript walk.
    The backfill is idempotent and skips any tool_use lacking a transcript
    result, so it can't race a live post into a duplicate."""
    if not main_changed:
        return
    try:
        from lib.trace.repair import (
            backfill_transcript_tool_spans, has_stuck_pending_tools,
        )
        if has_stuck_pending_tools(trace_id, _BACKFILL_PENDING_AGE_SEC):
            backfill_transcript_tool_spans(trace_id)
    except Exception:
        pass


def _selfheal_lost_task_notifications(trace_id: str, main: str,
                                      main_changed: bool) -> None:
    """Recover `task.notification` spans the UserPromptSubmit hook never saw.

    A notification arriving as a QUEUED item fires no prompt hook, so the hook
    was a single point of loss.

    Two writers run here: the transcript, for an envelope the hook missed, and
    the shell's own output file, for the death the harness told nobody about.
    The file writer runs last, so a real envelope wins the span id they share,
    and unconditionally, because a killed shell may leave no further
    transcript entry to trigger on. Both are gated on a shell that never
    settled — one roster read on a session with nothing outstanding.
    """
    try:
        from lib.orm.engine import get_connection
        from lib.trace.background_shells import has_unreported_shells
        from lib.trace.repair import (
            backfill_killed_shell_notifications, backfill_task_notifications,
        )
        if main_changed and main:
            conn = get_connection()
            try:
                unreported = has_unreported_shells(conn, [trace_id])
            finally:
                conn.close()
            if unreported:
                backfill_task_notifications(trace_id, main)
        backfill_killed_shell_notifications(trace_id)
    except Exception:
        pass


def _rescan_foreign_format(trace_id: str, provider, main: str) -> None:
    """Rescan a session whose transcript is not Claude-shaped.

    The resumable scanner, the `<session>/subagents/agent-*.jsonl` layout and
    both transcript self-heals are Claude-format readers with no analogue for
    e.g. Kimi's event-sourced wire.jsonl, so those are skipped and the session
    gets the same full provider parse the hook path already uses. The
    seen-uuid cache makes a poll with no new rows cost a parse and zero posts.

    A subagent's own stream is re-nested here too: Kimi fires its tool hooks
    under the PARENT session, so until the reconciler stamps `agent_id` those
    calls read as the main agent's and the subagent is missing from the roster
    entirely. Hanging that off the lifecycle hooks alone made it land only
    once the subagent had already finished.
    """
    main_changed = _file_changed(main)
    if main_changed:
        from hook_manager.handlers.turn_trace.entry import _ingest_transcript_usage
        _ingest_transcript_usage(trace_id, main, None, provider)
    child_changed = any([_file_changed(p) for p in _subagent_paths(trace_id, main)])
    if child_changed or (main_changed and provider.transcript_format in ('codex', 'agy')):
        _reconcile_live_subagents(trace_id, provider)
    _record_rescan_gate(trace_id, main)


def _reconcile_live_subagents(trace_id: str, provider) -> None:
    """Re-nest the session's subagent spans, declaring nothing finished (a
    subagent whose wire just grew is by definition still writing). Own guard:
    a reconcile failure must not cost the caller its scan states."""
    try:
        provider.reconcile_subagents(trace_id, live=True)
    except Exception:
        pass


def _do_rescan(trace_id: str) -> None:
    try:
        provider = _session_provider(trace_id)
        main = _find_main_transcript(trace_id)
        if not main:
            return
        if getattr(provider, 'transcript_format', 'claude') != 'claude':
            _rescan_foreign_format(trace_id, provider, main)
            return
        # Main agent: reuse turn_trace's scan (seen-cache gated, posts to self).
        # mtime gate skips the rescan when the file hasn't changed since the
        # last poll — idle/ended sessions cost a stat, not a parse. When it HAS
        # changed, the resumable scan parses only the appended bytes (state
        # carries the accumulator + committed offset across polls).
        from hook_manager.handlers.turn_trace.cache import _load_seen
        from hook_manager.handlers.turn_trace.entry import (
            ingest_transcript_usage_resumable,
        )
        from hook_manager.handlers.subagent_lifecycle import (
            emit_subagent_responses_resumable,
        )
        # Detach this trace's accumulators under the lock (heavy parsing runs
        # lock-free below); they're re-attached + LRU-bounded under the lock
        # at the end. Flask is threaded, so the dict structure mutations must
        # not race a concurrent trace's `_bound_tracked` iteration.
        with _lock:
            main_state = _scan_states.pop(trace_id, None)
            subs = _sub_scan_states.pop(trace_id, {})

        main_changed = _file_changed(main)
        if main_changed:
            main_state = ingest_transcript_usage_resumable(
                trace_id, main, main_state,
            )
        # Subagents: each writes its own transcript under <session>/subagents/.
        for path in glob.glob(_subagent_glob(main)):
            if not _file_changed(path):
                continue
            name = os.path.basename(path)
            agent_id = name[len('agent-'):-len('.jsonl')]
            subs[path] = emit_subagent_responses_resumable(
                trace_id, path, agent_id, subs.get(path), seen=_load_seen(trace_id),
            )

        _selfheal_ghost_agents(trace_id)
        _selfheal_lost_tool_spans(trace_id, main_changed)
        _selfheal_lost_task_notifications(trace_id, main, main_changed)
        _record_rescan_gate(trace_id, main)

        with _lock:
            if main_state is not None:
                _scan_states[trace_id] = main_state
            if subs:
                _sub_scan_states[trace_id] = subs
            _bound_tracked()
    except Exception:
        pass
    finally:
        with _lock:
            _running.discard(trace_id)


def _record_rescan_gate(trace_id: str, main_path: str) -> None:
    """Stamp the newest transcript freshness (main + WAL + subagents) +
    wall-clock at rescan completion so `trigger_rescan` can throttle the next
    poll."""
    freshness = _transcript_freshness(trace_id, main_path)
    if freshness is None:
        return
    _rescan_gate[trace_id] = (freshness, time.monotonic())


def _should_skip_rescan(trace_id: str, main_path: str) -> bool:
    """True when NEITHER the main, any `-wal` sidecar, nor any subagent
    transcript changed since the last completed rescan AND that rescan ran
    within `_MIN_RESCAN_INTERVAL_SEC`."""
    prev = _rescan_gate.get(trace_id)
    if prev is None:
        return False
    prev_fresh, prev_wall = prev
    fresh = _transcript_freshness(trace_id, main_path)
    if fresh is None or fresh != prev_fresh:
        return False
    return (time.monotonic() - prev_wall) < _MIN_RESCAN_INTERVAL_SEC


def trigger_rescan(trace_id: str) -> None:
    """Fire-and-forget background rescan for a viewed session. No-op (returns
    immediately) if one is already running for this trace, so the 4 s poll
    can't pile up scans. The freshly-ingested turns appear on the next poll.

    Also throttled: if the main transcript is unchanged since the last completed
    rescan and that rescan ran within `_MIN_RESCAN_INTERVAL_SEC`, skip spawning
    entirely — a multi-viewer idle session then costs one `stat`, not a thread +
    roster/gate queries, on every poll."""
    if not trace_id:
        return
    from lib.agent_sdk.session_restrictions import is_restricted
    if is_restricted(trace_id):
        return
    # A regin-launched run is viewable under its own `sdk-…` id, but its
    # transcript is named for the CHILD session — so the lookup, the gate and
    # the spans the rescan posts all have to be keyed on the canonical id.
    # Resolving here rather than inside `_find_main_transcript` is deliberate:
    # `_do_rescan` posts under whatever id it is handed, and posting the
    # child's transcript under the run's id would misattribute every row.
    #
    # Gated on the prefix, not asked unconditionally. Only a run regin launched
    # is ever aliased and only regin mints that prefix (`supervisor.launch_run`)
    # — every other id, including the child's, already IS canonical. This runs
    # on the request thread ahead of the `_should_skip_rescan` throttle, so an
    # unconditional lookup would put a connect+query on every poll of every
    # viewer of every ordinary session, which is exactly what that throttle
    # exists to avoid.
    if trace_id.startswith(SDK_RUN_PREFIX):
        trace_id = canonical_trace_id(trace_id)
    main = _find_main_transcript(trace_id)
    if main and _should_skip_rescan(trace_id, main):
        return
    with _lock:
        if trace_id in _running:
            return
        _running.add(trace_id)
    if trace_id not in _rescan_gate and _session_provider(trace_id).transcript_format in ('codex', 'agy'):
        _do_rescan(trace_id)
    else:
        threading.Thread(target=_do_rescan, args=(trace_id,), daemon=True).start()
