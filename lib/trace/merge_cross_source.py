"""Cross-source de-duplication: pair the same logical row reported by hook,
transcript and SDK sources, and collapse shared span ids."""

from __future__ import annotations

from lib.trace.codex_projection import source_turn
from lib.trace.codex_collaboration import is_user_notice, public_collaboration_attrs
from lib.trace.pending_spans import is_pending_span_id
from lib.trace.alias import ORIGIN_KEY as _ORIGIN_KEY
from lib.trace.merge_anchors import _attrs
from lib.trace.merge_gates import _tool_use_id


_CROSS_SOURCE_SINGLETON_NAMES = frozenset({'session.start', 'session.end'})


# Assistant spans both writers derive from one API message, so the message's own
# id (`msg_…`, the same string on both) buckets AND pairs them exactly — see
# `_cross_source_key`. Wall-clock distance is never consulted: the two writers'
# stamps for one message sit a whole generation apart by construction (measured
# +0.03s at 73 chars rising past +16s at 3418 chars), and a queued steer's two
# stamps sit *minutes* apart, so any finite window is a duplicate waiting on a
# long enough gap. Rows predating `message_id` capture carry no key and pass
# through unpaired.
_CROSS_SOURCE_MESSAGE_NAMES = frozenset({'assistant_response',
                                         'assistant.thinking'})


# How many head characters key an in-flight prompt placeholder pair. Matches
# the head `prompt_placeholder_id` hashes, so two writers' placeholders for one
# submission — which hold the identical untruncated text — share a key.
_PENDING_PROMPT_KEY_CHARS = 512


def _agent_scope(span: dict) -> str | None:
    agent = span.get('agent_id') or _attrs(span).get('agent_id')
    return agent if isinstance(agent, str) else None


def _dedup_codex_communications(spans: list[dict]) -> list[dict]:
    spans = [_public_communication(span) for span in spans]
    groups: dict[tuple, list[dict]] = {}
    retired = set()
    for span in spans:
        attrs = _attrs(span)
        operation = attrs.get('collaboration_operation')
        call_id = _tool_use_id(span)
        if is_user_notice(_tool_span_class(span.get('name') or '', attrs)):
            operation = 'user_notice'
        if not isinstance(operation, str) or not isinstance(call_id, str):
            continue
        if (operation == 'send_message' and attrs.get('transcript_source')
                and not attrs.get('collaboration_message') and call_id.startswith('subagent-completed-')):
            retired.add(id(span))
            continue
        event = operation if operation in ('agent_message', 'user_notice') else 'collaboration_call'
        key = (span.get('trace_id'), _agent_scope(span), event, call_id)
        groups.setdefault(key, []).append(span)

    replacements = {}
    for rows in groups.values():
        pair = _communication_pair(rows)
        if pair:
            winner, echo = pair
            replacements[id(winner)] = _combine_communication(winner, echo)
            retired.add(id(echo))
    return [replacements.get(id(s), s) for s in spans if id(s) not in retired]


def _public_communication(span: dict) -> dict:
    attrs = _attrs(span)
    public = public_collaboration_attrs(attrs)
    return span if public is attrs else {**span, 'attributes': public}


def _communication_pair(rows: list[dict]) -> tuple[dict, dict] | None:
    transcripts = [s for s in rows if _attrs(s).get('transcript_source')]
    hooks = [s for s in rows if not _attrs(s).get('transcript_source')]
    if len(transcripts) != 1 or len(hooks) != 1:
        return None
    recorded, hook = transcripts[0], hooks[0]
    if recorded.get('status_code') != 'PENDING' and hook.get('status_code') == 'PENDING':
        return recorded, hook
    return hook, recorded


def _communication_attrs(kept: dict, other: dict) -> dict:
    attrs = {**other, **kept}
    for field in ('collaboration_sender', 'collaboration_recipients', 'collaboration_message',
                  'user_message', 'user_message_title', 'output'):
        if not attrs.get(field) and other.get(field):
            attrs[field] = other[field]
    return attrs


def _combine_communication(winner: dict, echo: dict) -> dict:
    kept, other = _attrs(winner), _attrs(echo)
    attrs = _communication_attrs(kept, other)
    if winner.get('status_code') != echo.get('status_code') and not kept.get('status'):
        attrs.pop('status', None)
    if kept.get('collaboration_operation') == 'agent_activity' and other.get('collaboration_operation'):
        attrs['collaboration_operation'] = other['collaboration_operation']
        winner = {**winner, 'name': echo['name']}
    if not kept.get('transcript_source'):
        attrs.pop('transcript_source', None)
    if attrs.get('collaboration_operation') != 'agent_message' and attrs.get('collaboration_message'):
        attrs.pop('collaboration_message_encrypted', None)
    return {**winner, 'attributes': attrs}


# Attribute values that carry no information, so a twin's concrete value wins.
# `session.end` is the case that matters: the child's hook reports the generic
# 'other' for a run the SDK ended deliberately, and only the runner knows it was
# an idle timeout. Dropping the SDK row without this would delete the only
# record of WHY a session stopped.
_VAGUE_ATTR_VALUES = frozenset({None, '', 'other', 'unknown'})


def _tool_span_class(name: str, attrs: dict) -> str:
    """One name for a call, whichever writer described it.

    A FAILED call has two shapes: the hook writes `tool.failure` carrying the
    real tool in `attrs.tool_name`, while the SDK keeps `tool.<Name>` and sets
    ERROR (`post_tool_failure.py`; the same split that made
    `lib/grader/evidence.py` blind to hook-side failures). Keying on the raw
    name filed one call's two rows under different keys, so the failure rendered
    twice — once per writer.
    """
    if name != 'tool.failure':
        return name
    tool = attrs.get('tool_name')
    return f'tool.{tool}' if isinstance(tool, str) and tool else name


def _row_identity(span: dict, name: str, attrs: dict):
    """The identifier this row shares with its twin, or None.

    Decides PAIRING (`_may_pair`): two rows that both name themselves must
    agree; a missing id on either side is "no opinion", never disagreement.
    For assistant rows the same `message_id` is also the bucket key — safe
    because both writers stamp it on every row they emit today, and a row
    without one carries no key at all (it passes through unpaired rather than
    landing in a single-origin bucket that reconciles to itself). The one key
    that must NOT bucket is `permission.request`'s `tool_use_id`: Claude
    Code's PermissionRequest payload omits it on most hook rows, so it can
    only ever refuse a pair, not file rows.
    """
    if name in _CROSS_SOURCE_MESSAGE_NAMES:
        return attrs.get('message_id') or None
    if name == 'permission.request':
        return _tool_use_id(span)
    return None


def _cross_source_identity(span: dict, name: str, attrs: dict):
    """The key that names one EVENT outright, or None.

    Only `tool_use_id` on a tool span qualifies: it is the same `toolu_*` on
    both sides, globally unique, and — unlike the identities above — recorded
    by both writers on every row, so bucketing on it strands nothing.
    """
    call_id = _tool_use_id(span)
    if call_id and name.startswith('tool.') and not attrs.get('codex_command'):
        tool = _tool_span_class(name, attrs)
        if is_user_notice(tool):
            return ('id', 'user_notice', _agent_scope(span), call_id)
        if attrs.get('collaboration_operation') or tool == 'tool.apply_patch':
            return ('id', tool, _agent_scope(span), call_id)
        return ('id', tool, call_id)
    return None


def _cross_source_class(name: str, attrs: dict):
    """The key that names a CLASS of event, or None.

    A class can repeat within a session (three `session.start`s after two
    resumes), so pairing inside it is positional — see `_pair_cross_source`.
    A row that names no class passes through unpaired: an event only one
    writer described, or one that predates identity capture.
    """
    if name == 'permission.request':
        # Deliberately NOT keyed on `tool_use_id` even when one is present:
        # Claude Code's PermissionRequest payload omits it (32 of 947 hook rows
        # carry one), so an id key would file the SDK's row apart from the
        # hook's and pair neither. `tool_name` is what both always record, and
        # `_may_pair` still refuses two rows whose ids disagree.
        tool = attrs.get('tool_name')
        # Attributes are arbitrary JSON: an unhashable value here would raise
        # inside the bucket dict and 500 the whole trace read.
        return ('cls', name, tool if isinstance(tool, str) else '')
    if name in _CROSS_SOURCE_MESSAGE_NAMES:
        # The API message id is the same `msg_…` string on both writers, so it
        # names the emission outright. `output_tokens`, `turn_index`, text and
        # thinking shape are all writer-skewed views of it and key nothing.
        mid = attrs.get('message_id')
        return ('cls', name, mid) if isinstance(mid, str) and mid else None
    if name in _CROSS_SOURCE_SINGLETON_NAMES:
        return ('cls', name)
    return None


def _cross_source_key(span: dict):
    """What makes a span the same EVENT across the two writers, or None.

    An identity wins where one exists; otherwise the span falls back to its
    class. A `permission.request` is class-keyed even when it carries an id,
    for the reason given in `_cross_source_class`.

    Resolved `prompt` rows carry NO key here: the ones that are the same event
    share `(trace_id, span_id)` outright (both writers derive it from the
    transcript entry uuid) and were already collapsed by
    `_collapse_shared_span_ids`. An in-flight placeholder pair — one per
    writer, holding the identical untruncated submission — is keyed on its
    text head instead, the same head `prompt_placeholder_id` hashes.
    """
    name = span.get('name') or ''
    attrs = _attrs(span)
    if name == 'prompt':
        if span.get('status_code') != 'PENDING':
            return None
        text = (attrs.get('text') or '').strip()
        return (('cls', 'prompt.pending', text[:_PENDING_PROMPT_KEY_CHARS])
                if text else None)
    return (_cross_source_identity(span, name, attrs)
            or _cross_source_class(name, attrs))


def _prefer_cross_source(a: dict, b: dict) -> tuple[dict, dict]:
    """(survivor, dropped) for one duplicated pair.

    A resolved row always beats a pending one, whichever writer produced it —
    that is what keeps the SDK's liveness: its span lands the moment the model
    emits it, while the hook twin can still be a placeholder waiting on the
    next hook to fire. Only when the two are at the same stage does the hook
    row win, for its richer attributes and turn linkage.
    """
    a_pending = is_pending_span_id(a.get('span_id') or '')
    b_pending = is_pending_span_id(b.get('span_id') or '')
    if a_pending != b_pending:
        return (b, a) if a_pending else (a, b)
    return (a, b) if a.get(_ORIGIN_KEY) == 'hook' else (b, a)


def _is_vague(value) -> bool:
    """True for a value that carries no information.

    Attributes are arbitrary JSON, so dicts and lists reach here and a bare
    `in` against a set raises `TypeError` on them. They are never vague.
    """
    return isinstance(value, (str, type(None))) and value in _VAGUE_ATTR_VALUES


def _fill_vague_attrs(survivor: dict, dropped: dict) -> dict:
    """Carry the dropped twin's concrete attributes onto the survivor."""
    kept, lost = _attrs(survivor), _attrs(dropped)
    fills = {k: v for k, v in lost.items()
             if not _is_vague(v) and (k not in kept or _is_vague(kept.get(k)))}
    if not fills:
        return survivor
    return {**survivor, 'attributes': {**kept, **fills}}


def _identity_agreement(a: dict, b: dict):
    """`True`/`False` when both rows name themselves, else `None` (unknown).

    Asymmetry is the normal state during an upgrade — one writer stamps the id
    for rows written from now on, the other's older rows have none — so a
    missing id must read as "no opinion", never as disagreement.
    """
    ia = _row_identity(a, a.get('name') or '', _attrs(a))
    ib = _row_identity(b, b.get('name') or '', _attrs(b))
    if ia is None or ib is None:
        return None
    return ia == ib


def _may_pair(a: dict, b: dict) -> bool:
    """Are these two rows the same event?

    Only identity speaks: two rows that both name themselves must agree —
    DIFFERING ids stay two rows however close in time. Rows inside one bucket
    already share their class key (message_id, tool_name, text head …), so
    with no row-level disagreement the n-th on one side IS the n-th on the
    other. Wall-clock distance is never evidence: a queued steer's two stamps
    sit minutes apart by construction, and the writers' stamps for one API
    message drift with generation length, so any finite window is a duplicate
    waiting on a long enough gap.
    """
    agreed = _identity_agreement(a, b)
    return True if agreed is None else agreed


def _pair_cross_source(hooks: list[dict], sdks: list[dict]) -> list[dict]:
    """Reconcile one key's rows from the two writers, positionally.

    Both lists are the SAME class of event (see `_cross_source_key`), each in
    its writer's own order, so the n-th occurrence on one side is the n-th on
    the other. A row-level identity disagreement refuses the pair and retires
    whichever row sorts earlier on its own, keeping the walk aligned.

    An unpaired row on either side survives untouched: it is an event only
    that writer saw, which is the whole reason both traces are kept.
    """
    out, i, j = [], 0, 0
    while i < len(hooks) and j < len(sdks):
        if not _may_pair(hooks[i], sdks[j]):
            older = hooks if _starts_before(hooks[i], sdks[j]) else sdks
            out.append(hooks[i] if older is hooks else sdks[j])
            i, j = (i + 1, j) if older is hooks else (i, j + 1)
            continue
        keep, drop = _prefer_cross_source(hooks[i], sdks[j])
        out.append(_fill_vague_attrs(keep, drop))
        i, j = i + 1, j + 1
    return out + hooks[i:] + sdks[j:]


def _starts_before(a: dict, b: dict) -> bool:
    return (a.get('start_time') or '') <= (b.get('start_time') or '')


def _dedup_cross_source(spans: list[dict]) -> list[dict]:
    """Collapse the same event recorded by both writers of one session.

    A regin-launched run is traced twice (`lib/trace/alias.py`), so the union
    the read path hands us holds two rows for most events. Runs LATE in
    `merge_spans` — after each writer's own placeholder/pending rules have
    settled — because those rules read span-id conventions that only hold
    within one writer: collapsing a cross-writer pair first would strip the
    `pending-` row that `_inherit_turn_linkage` reads turn linkage from, and
    hand `_absorb_slash_command_expansions` a survivor it can't pair.

    The cross-source BUCKETING is a no-op unless the window actually mixes
    writers, which is what keeps every ordinary session's output identical.
    The shared-span-id collapse runs unconditionally: it needs no origins to be
    correct, and a single-origin window has no same-id pairs to collapse.
    """
    spans = _collapse_shared_span_ids(spans)
    origins = {s.get(_ORIGIN_KEY) for s in spans}
    if 'sdk' not in origins or 'hook' not in origins:
        return spans
    spans = _mark_queued_sdk_placeholders(spans)
    merged, buckets = _bucket_by_cross_source_key(spans)
    for key, rows in buckets.items():
        merged.extend(_reconcile_bucket(key, rows))
    return sorted(merged, key=lambda s: (s.get('start_time') or '',
                                         s.get('id') or 0))


QUEUED_STATUS_MESSAGE = 'queued'


def _mark_queued_sdk_placeholders(spans: list[dict]) -> list[dict]:
    """Render an SDK-only `pending-` tool placeholder as queued, not running.

    The runner posts a placeholder the moment the model STREAMS a tool_use
    block, so a batch of three parallel calls lands as three PENDING rows at
    once. The harness executes them one at a time, and the hook's PreToolUse
    twin (same `pending-<tool_use_id>` id, hook origin) is what marks the
    moment a call actually starts — `_collapse_shared_span_ids` has just made
    the hook row the survivor wherever that twin exists. A runner row still
    standing alone is therefore a call the model asked for that the harness
    has not begun, and it must not read as a running one.

    Only reached for a dual-writer window (the caller checks origins), so a
    hook-less SDK session keeps its placeholders as its only liveness signal.
    Stamped on `status_message`, a top-level column, so the client's keyed
    merge replaces it the moment the hook twin arrives — an attribute would
    survive the shallow map's attribute strip and read queued forever.
    """
    out = []
    for s in spans:
        if (s.get(_ORIGIN_KEY) == 'sdk' and s.get('status_code') == 'PENDING'
                and (s.get('name') or '').startswith('tool.')
                and is_pending_span_id(s.get('span_id'))):
            s = {**s, 'status_message': QUEUED_STATUS_MESSAGE}
        out.append(s)
    return out


def _fill_capped_text(survivor: dict, dropped: dict) -> dict:
    """Replace a byte-capped survivor text with its twin's full text.

    Reached only for rows already proved to be one event, so the longer text
    is the same prompt uncapped — the wrapper stores the full submission while
    the transcript anchor is truncated at post time."""
    kept, lost = _attrs(survivor), _attrs(dropped)
    text, full = kept.get('text'), lost.get('text')
    if not (kept.get('text_truncated') and isinstance(full, str)
            and isinstance(text, str) and len(full) > len(text)):
        return survivor
    attrs = {**kept, 'text': full, 'chars': len(full)}
    attrs.pop('text_truncated', None)
    return {**survivor, 'attributes': attrs}


def _collapse_shared_span_ids(spans: list[dict]) -> list[dict]:
    """Collapse rows sharing `(trace_id, span_id)` across writers.

    Within one stored trace the unique index forbids the collision, so two
    rows under one id in an aliased window are by construction the two
    writers describing one event — both prompt anchors derive their id from
    the same transcript entry uuid. No text, shape, or clock comparison: the
    id IS the identity. The hook row survives for its richer attributes; a
    byte-capped survivor takes the twin's full text."""
    keep: dict[tuple, dict] = {}
    order: list[tuple] = []
    for s in spans:
        k = (s.get('trace_id'), s.get('span_id'))
        prev = keep.get(k)
        if prev is None:
            keep[k] = s
            order.append(k)
            continue
        survivor, dropped = _prefer_cross_source(prev, s)
        survivor = _fill_vague_attrs(survivor, dropped)
        keep[k] = _fill_capped_text(survivor, dropped)
    if len(order) == len(spans):
        return spans
    return [keep[k] for k in order]


def _bucket_by_cross_source_key(spans: list[dict]):
    """`(unkeyed, {key: rows})`. A span with no cross-source identity — most of
    the enrichment the hooks add — passes straight through."""
    unkeyed: list[dict] = []
    buckets: dict = {}
    for span in spans:
        key = _cross_source_key(span)
        if key is None:
            unkeyed.append(span)
        else:
            buckets.setdefault(key, []).append(span)
    return unkeyed, buckets


def _settled(rows: list[dict]) -> list[dict]:
    """One writer's rows for an event, minus its own placeholders once it has
    resolved the event.

    Positional pairing would otherwise match the OTHER writer's resolved row
    against this writer's leftover placeholder — which wins on
    `_prefer_cross_source` for being resolved — and leave this writer's real
    anchor unpaired and rendered a second time. Keeping the placeholders when
    NOTHING resolved is what preserves liveness: the SDK's resolved row still
    pairs with a hook side that is still only a placeholder.
    """
    resolved = [r for r in rows
                if not is_pending_span_id(r.get('span_id') or '')]
    return resolved or rows


def _collapse_one_message(hooks: list[dict], sdks: list[dict]) -> list[dict]:
    """One API message's rows from both writers, as ONE writer's rows.

    The writers cut a message at different grain: the SDK stream stores a row
    per content BLOCK, the transcript writer one row per MESSAGE
    (`thinking_blocks: 2`). Positional pairing matched the SDK's first block —
    often an empty one — to the whole-message row and left the second block
    rendered as a duplicate card. The bucket key is the message id itself, so
    every row here is the same emission: keep the preferred writer's rows and
    let each dropped row fill what the survivor left vague.
    """
    keep, _ = _prefer_cross_source(hooks[0], sdks[0])
    kept, dropped = (hooks, sdks) if keep is hooks[0] else (sdks, hooks)
    head = kept[0]
    for row in dropped:
        head = _fill_vague_attrs(head, row)
    return [head, *kept[1:]]


def _reconcile_bucket(key: tuple, rows: list[dict]) -> list[dict]:
    """The surviving rows for one cross-source key."""
    hooks = _settled([r for r in rows if r.get(_ORIGIN_KEY) == 'hook'])
    sdks = _settled([r for r in rows if r.get(_ORIGIN_KEY) != 'hook'])
    if not hooks or not sdks:
        return rows
    if key[0] == 'cls' and key[1] in _CROSS_SOURCE_MESSAGE_NAMES:
        return _collapse_one_message(hooks, sdks)
    # Positional pairing for BOTH kinds. A `tool_use_id` identifies the call,
    # not the row: one call legitimately leaves several rows per writer (real
    # traces carry up to 31 under one id), and collapsing only the first pair
    # left the rest standing as duplicates.
    return _pair_cross_source(hooks, sdks)



def _resolved_tool_use_ids(spans: list[dict]) -> set[tuple]:
    return {
        (s.get('trace_id'), _agent_scope(s), tu) for s in spans
        if (s.get('name') or '').startswith('tool.')
        and s.get('status_code') != 'PENDING'
        and not _attrs(s).get('codex_command')
        and (tu := _tool_use_id(s))
    }


def _codex_command_identity(span: dict) -> tuple | None:
    attrs = _attrs(span)
    thread_id, turn_id = attrs.get('codex_command_thread_id'), attrs.get('codex_command_turn_id')
    if attrs.get('codex_command') and all(isinstance(value, str) and value for value in (thread_id, turn_id)):
        if item_id := _tool_use_id(span):
            return thread_id, turn_id, item_id
    return None


def _combine_codex_command(wire: dict, rollout: dict) -> tuple[dict, dict]:
    live_result = _attrs(wire).get('codex_command_result')
    winner, other = (wire, rollout) if live_result or rollout['status_code'] == 'PENDING' \
        else (rollout, wire)
    attrs, fallback = dict(_attrs(winner)), _attrs(other)
    for field in ('cwd', 'exitCode', 'codex_input_span_id'):
        if attrs.get(field) is None and fallback.get(field) is not None:
            attrs[field] = fallback[field]
    for field, related in (
        ('command', ('command_preview', 'command_truncated_bytes')),
        ('stdout', ('stdout_truncated_bytes',)),
    ):
        if field not in attrs and field in fallback:
            attrs.update({key: fallback[key] for key in (field, *related) if key in fallback})
    from lib.trace.codex_projection import issue_row

    return ({**winner, 'codex_issue_row': issue_row(wire), 'attributes': attrs, 'turn_uuid': rollout.get('turn_uuid'),
             'parent_id': winner.get('parent_id') or other.get('parent_id')}, other)


def _handoff_codex_commands(spans: list[dict]) -> list[dict]:
    live, transcript = {}, {}
    for span in spans:
        key = _codex_command_identity(span)
        if key is None:
            continue
        if _attrs(span).get('codex_command_live'):
            live[key] = span
        elif span.get('status_code') != 'PENDING' or key not in transcript:
            transcript[key] = span

    dropped, linked = set(), {}
    for key in live.keys() & transcript.keys():
        merged, retired = _combine_codex_command(live[key], transcript[key])
        dropped.add(retired['span_id'])
        linked[merged['span_id']] = merged
    return [linked.get(span['span_id'], span) for span in spans if span['span_id'] not in dropped]


def _hook_command_result(command: dict, hook: dict) -> dict | None:
    if hook.get('status_code') == 'PENDING':
        return None
    if command.get('status_code') != 'PENDING' and _attrs(command).get('status') != 'unknown':
        return None
    attrs = {**_attrs(command), **_attrs(hook)}
    status = 'completed' if hook['status_code'] == 'OK' else 'failed'
    if attrs.get('interrupted') or attrs.get('is_interrupt'):
        status = 'interrupted'
    return {**hook, 'attributes': {**attrs, 'status': status}}


def _drop_codex_command_hook_echoes(spans: list[dict]) -> list[dict]:
    commands: dict[tuple, dict[str, dict]] = {}
    for span in spans:
        if identity := _codex_command_identity(span):
            thread, turn, item = identity
            commands.setdefault((span.get('trace_id'), thread, item), {})[turn] = span

    echoes: set[int] = set()
    completed_hooks: dict[int, dict] = {}
    for span in spans:
        command = _codex_command_for_hook(span, commands)
        if command is None:
            continue
        echoes.add(id(span))
        if result := _hook_command_result(command, span):
            completed_hooks[id(command)] = result
    return [completed_hooks.get(id(span), span) for span in spans if id(span) not in echoes]


def _codex_command_for_hook(span: dict, commands: dict[tuple, dict[str, dict]]) -> dict | None:
    attrs = _attrs(span)
    if (span.get(_ORIGIN_KEY) == 'sdk' or attrs.get('codex_command') or attrs.get('transcript_source')
            or _tool_span_class(span.get('name') or '', attrs) != 'tool.Bash'):
        return None
    trace = span.get('trace_id')
    thread = attrs.get('agent_id') or trace
    turns = commands.get((trace, thread, _tool_use_id(span)), {})
    turn = source_turn(span)
    # The hook can omit the turn id. A repeated item id then leaves no unique match.
    if isinstance(turn, str) and turn:
        return turns.get(turn)
    return next(iter(turns.values())) if len(turns) == 1 else None


def _patch_identity(span: dict) -> tuple | None:
    attrs = _attrs(span)
    if _tool_span_class(span.get('name') or '', attrs) == 'tool.apply_patch':
        if call_id := _tool_use_id(span):
            return (span.get('trace_id'), _agent_scope(span), call_id)
    return None


def _combine_patch(patch: dict, echo: dict) -> dict:
    attrs = {**_attrs(echo), **_attrs(patch)}
    merged = {**patch, 'attributes': attrs}
    if echo.get('status_code') == 'ERROR':
        diagnostic = _attrs(echo).get('error') or echo.get('status_message')
        merged.update(status_code='ERROR', status_message=diagnostic or patch.get('status_message'))
        if diagnostic:
            attrs['error'] = diagnostic
        if attrs.get('status') == 'completed':
            attrs['status'] = 'failed'
    return merged


def _merged_patch_group(rows: list[dict]) -> tuple[dict, dict] | None:
    recorded = [s for s in rows if _attrs(s).get('transcript_source')]
    hooks = [s for s in rows if not _attrs(s).get('transcript_source')]
    if not recorded or not hooks:
        return None
    patch = next((s for s in recorded if s.get('status_code') != 'PENDING'), recorded[0])
    winner = patch
    if patch.get('status_code') == 'PENDING':
        winner = next((s for s in hooks if s.get('status_code') != 'PENDING'), patch)
    merged = patch
    for hook in hooks:
        merged = _combine_patch(merged, hook)
    if winner is not patch:
        merged = {**winner, 'name': patch['name'], 'attributes': merged['attributes'],
                  'status_message': merged.get('status_message') or winner.get('status_message')}
        merged['attributes']['status'] = 'failed' if winner.get('status_code') == 'ERROR' else 'completed'
    return winner, merged


def _prefer_recorded_patches(spans: list[dict]) -> list[dict]:
    groups = {}
    for span in spans:
        if key := _patch_identity(span):
            groups.setdefault(key, []).append(span)
    replacements = {}
    echoes = set()
    for rows in groups.values():
        if pair := _merged_patch_group(rows):
            winner, merged = pair
            replacements[id(winner)] = merged
            echoes.update(id(s) for s in rows if s is not winner)
    return [replacements.get(id(s), s) for s in spans if id(s) not in echoes]


def _drop_resolved_transcript_pendings(spans: list[dict]) -> list[dict]:
    """Retire transcript tool twins by session and call id: any terminal row
    resolves a transcript pending, and a hook result outranks its transcript
    echo. A hook cannot know the transcript's entry-key-based span id."""
    resolved = _resolved_tool_use_ids(spans)
    if not resolved:
        return spans
    hooked = _resolved_tool_use_ids([
        s for s in spans if not _attrs(s).get('transcript_source')])
    return [s for s in spans
            if not (_attrs(s).get('transcript_source')
                    and not _attrs(s).get('codex_command')
                    and (s.get('name') or '').startswith('tool.')
                    and (s.get('trace_id'), _agent_scope(s), _tool_use_id(s)) in
                    (resolved if s.get('status_code') == 'PENDING' else hooked))]
