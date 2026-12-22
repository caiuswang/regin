"""What is the operator parked on *right now* — derived, not replayed.

The feed is assembled from the two authorities that actually know whether an
agent is stopped, not from the notification cards that were emitted about it:

* **Sessions regin owns** (SDK runs): the in-process ask registry
  (`lib.agent_sdk.registry`). A parked call sits in `_asks` until the very
  moment it is resolved, so its presence *is* the parked state.
* **Sessions regin merely traces** (hook-observed): the newest PENDING
  decision span, minus the read-time retirement signals (its call's resolved
  twin, a completed same-named tool, a denial, a newer main-loop prompt).

Message rows are attached for identity (dismiss id, read state, push history)
but no longer decide presence — an emit that fired twice, or never fired,
cannot double or hide the banner. A CLI session that is an SDK run's child
(`agent_runs.cli_session_id`) is excluded from the hook leg so one agent is
never derived twice under its two ids.

Three rules carried over from the row-driven assembly, still load-bearing:

* **Read state plays no part.** Acknowledging a question is not answering it.
* **Liveness is recency, never `status`.** A session that dies without an end
  event stays `status='active'` forever.
* **Options come from the span (or the parked call), not the body.** The
  card's body is prose built for push channels; re-parsing it invents data.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta

from lib.activity_log import get_activity_logger

log = get_activity_logger("agent_messages")

# Mirrors the frontend `isActive` fallback and `STALE_FALLBACK_WINDOW_MS`.
LIVE_WINDOW_MINUTES = 10

# The parked-decision span classes. `permreq-` is the pending-id prefix
# `lib/trace/pending_spans.py` mints before a tool_use_id exists.
_DECISION_SPAN_NAMES = ('permission.request', 'tool.AskUserQuestion',
                        'tool.ExitPlanMode')



def _decision_predicate(prefix: str = '') -> str:
    """The "is this a decision span" SQL, with the names spelled as literals.

    Not bound parameters: SQLite matches a partial index only when the query's
    terms are syntactically implied by the index's WHERE clause, and
    `name IN (?,?,?)` defeats that — the parked probe fell back to scanning all
    75k PENDING spans (58ms) rather than the 2.4k decision ones (1ms).
    Interpolation is safe here and nowhere else: these are module constants,
    never user input. Kept in lockstep with `idx_session_spans_pending`
    (alembic 0015, db/schema.sql), which indexes exactly this predicate.
    """
    names = ','.join("'%s'" % n for n in _DECISION_SPAN_NAMES)
    return ("({p}name IN ({names}) OR {p}span_id LIKE 'permreq-%')"
            .format(p=prefix, names=names))

_MAX_BLOCKERS = 20

# A live row younger than this is left alone by the hygiene pass: the row is
# written moments *before* its span (hook leg) or its registry entry (SDK
# leg), so a read landing in that gap would otherwise dismiss a card whose
# park is about to appear.
_HEAL_GRACE_SECONDS = 120


def _cutoff() -> str:
    return (datetime.now() - timedelta(minutes=LIVE_WINDOW_MINUTES)
            ).strftime('%Y-%m-%dT%H:%M:%S')


def _recent_trace_ids() -> set[str]:
    """Sessions that emitted something inside the live window."""
    from lib.orm import SessionLocal
    from lib.orm.models import Session as SessionModel
    from sqlmodel import or_, select
    with SessionLocal() as session:
        # NULL-safe: a row minted by raw span ingest carries no status at
        # all, and `status != 'ended'` silently drops NULL — exactly the
        # freshly-parked session this feed exists to surface.
        rows = session.exec(
            select(SessionModel.trace_id)
            .where(or_(SessionModel.status.is_(None),
                       SessionModel.status != 'ended'),
                   SessionModel.last_seen >= _cutoff())).all()
    return {t for t in rows if t}


def _parked_trace_ids() -> set[str]:
    """Sessions holding an unresolved decision span, at any age.

    Age-free by design; the read-time retirement signals downstream and
    `session.end` are what take these back out.
    """
    from lib.orm.engine import get_connection
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT DISTINCT sp.trace_id "
            "  FROM session_spans sp "
            "  JOIN sessions s ON s.trace_id = sp.trace_id "
            " WHERE sp.status_code = 'PENDING' "
            f"   AND {_decision_predicate('sp.')} "
            "   AND (s.status IS NULL OR s.status != 'ended')").fetchall()
    finally:
        conn.close()
    return {r['trace_id'] for r in rows if r['trace_id']}


def _reachable(trace_id: str) -> bool:
    """Is there still a process behind this session to receive an answer?

    A PENDING span is not on its own proof that anyone is waiting: an agent
    killed mid-park never resolves it and never writes `session.end`, so the
    span outlives the process forever. The bridge's pane resolution is the
    state authority that separates the two — a live pane means the question
    can still be answered, its absence means nobody is there to answer it.
    SDK runs answer over their own typed channel and have no pane at all.

    `resolve_reachable_pane`, not `get_reachable_pane`: the fail-closed view
    collapses "the store says no pane" into "the store could not be asked"
    (a locked DB, or a pre-migration shape missing a column the SELECT names),
    and its docstring names this exact caller as the one that must not. On an
    install that has not run `regin migrate`, collapsing them would deny every
    aged park on every poll — silently reproducing the vanishing card this leg
    exists to fix. So an unanswerable store fails OPEN: no evidence a session
    died is not evidence that it did, and for a "someone is waiting on you"
    surface a stale card the operator can dismiss beats a missing one they
    never see.
    """
    from lib import agent_sdk
    from lib.settings import settings
    if agent_sdk.is_sdk_owned(trace_id):
        return True
    if not settings.agent_bridge.enabled:
        return False
    from lib.agent_bridge import store as bridge_store
    pane, answered = bridge_store.resolve_reachable_pane(trace_id)
    if not answered:
        log.error("blocker_reachability_unanswerable", trace_id=trace_id)
        return True
    return pane is not None


def _live_hook_trace_ids() -> list[str]:
    """Sessions the hook tier alone speaks for: recently seen, plus every
    older session still parked on a decision it can still be answered on.

    Recency alone is exactly backwards for a park. An agent stopped on a
    question emits nothing until a human answers, so its `last_seen` freezes
    at the moment it parked and the window measures the wait rather than the
    session's health — every genuine blocker left this feed after
    LIVE_WINDOW_MINUTES while the session's own `_main_phase` verdict still
    read `waiting-input`.

    Dropping the window outright is the opposite error. `status` is unreliable
    in that direction (an agent killed mid-prompt stays 'active' forever), so
    an age-free span test alone readmits every abandoned park ever recorded —
    and since the feed is oldest-first and capped, those zombies would sit at
    the head of the sort and starve the live blocker out of the banner. The
    same bug, reached from the other side.

    So an aged park has to prove its session is still there: `_reachable`.
    Where no such proof is obtainable — the bridge is off, and the run is not
    SDK-owned — there is no authority to appeal to and the window stands.

    SDK runs and their CLI children are the registry's to report, and so are
    live ACP runs: their parks are read off the handle (`_acp_parked`), and a
    hook-filed PENDING span for the same call would be its twin.
    """
    from lib.agent_acp import registry as acp_registry
    from lib.agent_sdk.store import sdk_child_session_ids
    recent = _recent_trace_ids()
    aged_parks = _parked_trace_ids() - recent
    aged = {t for t in aged_parks if _reachable(t)}
    aged |= _daemon_approval_traces(aged_parks - aged)
    owned = sdk_child_session_ids() | {h.trace_id
                                       for h in acp_registry.handles()}
    return sorted(t for t in recent | aged
                  if not t.startswith('sdk-') and t not in owned)


def _decision_spans(trace_ids: list[str]) -> dict:
    """trace_id → {span_id: row} for every decision span.

    `session_spans` is UNIQUE on (trace_id, span_id) — a resolving prompt
    updates its row rather than landing a second one — so a `status_code`
    read here is the span's current state, not a snapshot that a later row
    might contradict.
    """
    if not trace_ids:
        return {}
    from lib.orm.engine import get_connection
    traces = ','.join('?' * len(trace_ids))
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT id, trace_id, span_id, name, status_code, start_time, attributes "
            "  FROM session_spans "
            f" WHERE trace_id IN ({traces}) "
            f"   AND {_decision_predicate()} "
            " ORDER BY id ASC",
            tuple(trace_ids)).fetchall()
    finally:
        conn.close()
    by_trace: dict[str, dict] = {}
    for r in rows:
        by_trace.setdefault(r['trace_id'], {})[r['span_id']] = dict(r)
    return by_trace


def _daemon_approval_traces(trace_ids: set[str]) -> set[str]:
    if not trace_ids:
        return set()
    from sqlalchemy import func
    from sqlmodel import select

    from lib.agent_codex.approval_scope import OBSERVED_APPROVAL_TOOLS
    from lib.orm import SessionLocal
    from lib.orm.models import SessionSpan
    from lib.providers.codex.daemon import loaded_threads

    with SessionLocal() as db:
        candidates = set(db.exec(select(SessionSpan.trace_id).distinct().where(
            SessionSpan.trace_id.in_(trace_ids),
            SessionSpan.name == "permission.request",
            SessionSpan.status_code == "PENDING",
            func.json_extract(SessionSpan.attributes, "$.agent_type") == "codex",
            func.json_extract(SessionSpan.attributes, "$.tool_name").in_(tuple(OBSERVED_APPROVAL_TOOLS)),
        )))
    return candidates & loaded_threads() if candidates else set()


def _attributes(span: dict) -> dict:
    raw = span.get('attributes')
    if not raw:
        return {}
    try:
        parsed = json.loads(raw) if isinstance(raw, str) else raw
    except (json.JSONDecodeError, ValueError, TypeError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _answered_tool_use_ids(trace_ids: list[str], tool_use_ids: set[str]) -> set[tuple[str, str]]:
    """Gated calls that have since resolved, whatever tool carried them.

    The resolved twin of a permission gate is the tool's own span — a
    `tool.Bash`, say — which no decision-span name matches, so it has to be
    looked up by `tool_use_id` rather than by class.
    """
    if not trace_ids or not tool_use_ids:
        return set()
    from lib.orm.engine import get_connection
    traces = ','.join('?' * len(trace_ids))
    ids = ','.join('?' * len(tool_use_ids))
    wanted = sorted(tool_use_ids)
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT DISTINCT trace_id, json_extract(attributes,'$.tool_use_id') AS tu "
            "  FROM session_spans "
            f" WHERE trace_id IN ({traces}) AND status_code != 'PENDING' "
            f"   AND json_extract(attributes,'$.tool_use_id') IN ({ids})",
            (*trace_ids, *wanted)).fetchall()
    finally:
        conn.close()
    return {(r['trace_id'], r['tu']) for r in rows if r['tu']}


def _latest_prompt_times(trace_ids: list[str]) -> dict[str, str]:
    """trace_id → newest MAIN-LOOP `prompt` span start_time.

    A main-loop prompt strictly newer than a park proves the park was
    decided: the terminal does not accept a prompt while a permission menu
    or plan approval holds it. Subagent launch prompts share `name='prompt'`
    (`prompt-sa-<agent_id>`) but prove nothing — a parallel subagent can
    start while the main agent is parked — so they are excluded by prefix.
    """
    if not trace_ids:
        return {}
    from lib.orm.engine import get_connection
    traces = ','.join('?' * len(trace_ids))
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT trace_id, MAX(start_time) AS at FROM session_spans "
            f" WHERE trace_id IN ({traces}) AND name = 'prompt' "
            "   AND span_id NOT LIKE 'prompt-sa-%' "
            " GROUP BY trace_id", tuple(trace_ids)).fetchall()
    finally:
        conn.close()
    return {r['trace_id']: r['at'] for r in rows if r['at']}


def _latest_tool_completions(trace_ids: list[str]) -> dict:
    """(trace_id, tool name) → newest non-PENDING `tool.<name>` start_time.

    The retirement signal for a park whose span carries no usable
    tool_use_id: the same-named tool completing after the park started means
    the gate was approved (a denial never runs the tool — see denials below).
    Main-loop completions only: the terminal serializes the main loop around
    a park, but a parallel subagent keeps running tools, and its same-named
    completion proves nothing about the parked prompt.
    """
    if not trace_ids:
        return {}
    from lib.orm.engine import get_connection
    from lib.trace.pending_spans import AGENT_ID_SQL
    traces = ','.join('?' * len(trace_ids))
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT trace_id, name, MAX(start_time) AS at FROM session_spans "
            f" WHERE trace_id IN ({traces}) AND name LIKE 'tool.%' "
            "   AND status_code != 'PENDING' "
            f"   AND {AGENT_ID_SQL} IS NULL "
            " GROUP BY trace_id, name", tuple(trace_ids)).fetchall()
    finally:
        conn.close()
    return {(r['trace_id'], r['name'][len('tool.'):]): r['at']
            for r in rows if r['at']}


def _request_call_ids(trace_ids: list[str]) -> dict:
    """(trace_id, request span_id) → the tool_use_id of the call it gates.

    A `permission.request` never carries the id of the call it gates, and its
    grant cannot be recovered from `start_time` either: the granting `tool.<X>`
    row is stamped with the CALL's start, which is *earlier* than the request
    span (measured ~10ms), so the name-based `completed > parked_since` test
    can only ever match the NEXT call of that tool — leaving the card up for
    the whole of the run the operator already approved. The PreToolUse
    placeholder written moments before the request does carry the id, and
    `gate_key` — a digest of the gated call — is what links the two.
    """
    if not trace_ids:
        return {}
    from lib.orm.engine import get_connection
    traces = ','.join('?' * len(trace_ids))
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT id, trace_id, span_id, name, "
            "       json_extract(attributes,'$.gate_key') AS gk, "
            "       json_extract(attributes,'$.approval_turn_id') AS approval_turn_id, "
            "       json_extract(attributes,'$.tool_use_id') AS tu "
            "  FROM session_spans "
            f" WHERE trace_id IN ({traces}) "
            "   AND (status_code = 'PENDING' OR (name = 'permission.request' AND status_code = 'UNSET' "
            "        AND json_extract(attributes,'$.approval_turn_id') IS NOT NULL)) "
            "   AND json_extract(attributes,'$.gate_key') IS NOT NULL "
            "   AND (name LIKE 'tool.%' OR name = 'permission.request') "
            " ORDER BY id ASC", tuple(trace_ids)).fetchall()
    finally:
        conn.close()
    return _pair_gates(rows)


def _pair_gates(rows) -> dict:
    """Bind each request to its placeholder, greedily and in store order.

    A placeholder is claimed by the FIRST request that follows it, because
    `gate_key` is a digest of tool+input: a session that runs `git status`
    twice reuses the key, and binding on the key alone left both pairs
    ambiguous — 2011 placeholders sit PENDING in the live store (append-only:
    the resolved twin is a separate row) and four keys were already doubled,
    so the repeat case is the common one, not the exotic one.

    Claiming still preserves the refusal that matters. Two agents parked on
    the identical call leave two unclaimed candidates for one request, and an
    ambiguous key must name nothing rather than bind one of two — the same
    call `merge._pair_open_gates` makes, and what stops one agent's granted
    Bash from retiring another's live park.

    Known limit, deliberately not narrowed: `pre_tool_trace` stamps a
    `gate_key` on EVERY placeholder, gated or not, so an un-gated earlier run
    of the same command leaves an unclaimed candidate that makes a later
    request ambiguous. Taking the newest candidate instead would resolve that
    — and would hand one subagent's call to the other's request, which is the
    error this must never make. An unpaired request simply falls through to
    the tool-name leg, exactly as before.
    """
    unclaimed: dict = {}
    paired: dict = {}
    for row in rows:
        key = (row['trace_id'], row['approval_turn_id'], row['gk'])
        if row['name'] == 'permission.request':
            candidates = unclaimed.pop(key, ())
            if len(candidates) == 1:
                paired[(row['trace_id'], row['span_id'])] = candidates[0]
        elif row['tu']:
            unclaimed.setdefault(key, []).append(row['tu'])
    return paired


def _latest_denials(trace_ids: list[str]) -> dict:
    """(trace_id, tool name) → newest `permission.denied` start_time. A
    denial resolves the park without ever running the tool, so the completed
    -twin signal above never fires for it. Main-loop only, as above."""
    if not trace_ids:
        return {}
    from lib.orm.engine import get_connection
    from lib.trace.pending_spans import AGENT_ID_SQL
    traces = ','.join('?' * len(trace_ids))
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT trace_id, json_extract(attributes,'$.tool_name') AS tn, "
            "       MAX(start_time) AS at FROM session_spans "
            f" WHERE trace_id IN ({traces}) AND name = 'permission.denied' "
            f"   AND {AGENT_ID_SQL} IS NULL "
            " GROUP BY trace_id, tn", tuple(trace_ids)).fetchall()
    finally:
        conn.close()
    return {(r['trace_id'], r['tn']): r['at'] for r in rows if r['tn'] and r['at']}


def _never_ran_agents(trace_ids: list[str]) -> set[tuple]:
    from lib.orm.engine import get_connection
    from lib.trace.pending_spans import never_ran_pending_agents
    conn = get_connection()
    try:
        return never_ran_pending_agents(conn, trace_ids)
    finally:
        conn.close()


def _codex_stop_ids(trace_ids: set[str]) -> dict[tuple[str, str], int]:
    if not trace_ids:
        return {}
    from sqlalchemy import func
    from sqlmodel import select

    from lib.agent_codex.approval_scope import OBSERVED_TURN_CLOSED
    from lib.orm import SessionLocal
    from lib.orm.models import SessionSpan

    turn = func.json_extract(SessionSpan.attributes, '$.approval_turn_id')
    with SessionLocal() as session:
        rows = session.exec(select(SessionSpan.trace_id, turn, func.max(SessionSpan.id)).where(
            SessionSpan.trace_id.in_(trace_ids), SessionSpan.name == OBSERVED_TURN_CLOSED,
            SessionSpan.status_code == 'OK', turn.is_not(None),
        ).group_by(SessionSpan.trace_id, turn))
        return {(trace_id, turn_id): stop_id for trace_id, turn_id, stop_id in rows}


class _RetireSignals:
    """The read-time evidence that a pending span's question was decided."""

    def __init__(self, trace_ids: list[str], tool_use_ids: set[str],
                 request_calls: dict, codex_stops: dict[tuple[str, str], int]):
        self.answered = _answered_tool_use_ids(trace_ids, tool_use_ids)
        self.prompted = _latest_prompt_times(trace_ids)
        self.completed = _latest_tool_completions(trace_ids)
        self.denied = _latest_denials(trace_ids)
        self.request_calls = request_calls
        self.codex_stops = codex_stops
        self.never_ran = _never_ran_agents(trace_ids)

    def never_asked(self, trace_id: str, span: dict) -> bool:
        """A side fork's placeholder — see `never_ran_pending_agents`."""
        agent = _attributes(span).get('agent_id')
        return bool(agent) and (trace_id, agent) in self.never_ran

    def retires(self, trace_id: str, span: dict) -> bool:
        attrs = _attributes(span)
        if _is_observed_codex_approval(attrs):
            return self._codex_request_closed(trace_id, span, attrs)
        started = span.get('start_time') or ''
        if self._call_answered(trace_id, span, attrs):
            return True
        return (self.prompted.get(trace_id) or '') > started

    def _codex_request_closed(self, trace_id: str, span: dict, attrs: dict) -> bool:
        call_id = attrs.get('tool_use_id') or self.request_calls.get((trace_id, span.get('span_id')))
        turn_id = attrs.get('approval_turn_id')
        # A Stop hook can continue the same turn, so later requests stay visible.
        stopped_at = self.codex_stops.get((trace_id, turn_id), 0) if isinstance(turn_id, str) else 0
        return (trace_id, call_id) in self.answered or stopped_at > span['id']

    def _call_answered(self, trace_id: str, span: dict, attrs: dict) -> bool:
        """Did the call this park gates already resolve?"""
        tu = attrs.get('tool_use_id')
        if tu:
            return (trace_id, tu) in self.answered
        borrowed = self.request_calls.get((trace_id, span.get('span_id')))
        # The gated call's id, borrowed off the placeholder this request
        # pairs with — see `_request_call_ids`. Strictly additive: the name
        # leg below still runs for a park it cannot name (a denial carries
        # neither a tool_use_id nor a placeholder to borrow from).
        if (trace_id, borrowed) in self.answered:
            return True
        # Name-based matching is strictly the fallback for a park that names
        # no call. A park that DOES carry a tool_use_id has an exact signal
        # (the `answered` set above), and letting a same-named completion
        # retire it hands a parallel subagent's `tool.Bash` the power to
        # permanently dismiss a live main-loop park.
        tool = attrs.get('tool_name') or _span_tool_name(span)
        started = span.get('start_time') or ''
        return bool(tool) and self._tool_decided(trace_id, tool, started)

    def _tool_decided(self, trace_id: str, tool: str, started: str) -> bool:
        return ((self.completed.get((trace_id, tool)) or '') > started
                or (self.denied.get((trace_id, tool)) or '') > started)


def _span_tool_name(span: dict) -> str:
    name = span.get('name') or ''
    return name[len('tool.'):] if name.startswith('tool.') else ''


def _question_of(attrs: dict) -> dict:
    """The first question on a parked ask, or {} for a plan/tool gate."""
    questions = attrs.get('questions')
    if isinstance(questions, list) and questions:
        first = questions[0]
        return first if isinstance(first, dict) else {}
    return {}


def _options_of(question: dict) -> list[dict]:
    """Option labels, descriptions + previews, positionally indexed.

    The index is the payload `bridge-answer` takes, so it must stay the
    span's own ordering — never a re-sort or a de-duplication. `preview` is
    the option's own comparison blob (the AskUserQuestion field the terminal
    renders under the choice); without it the operator is asked to pick
    between mockups they cannot see, which is why /live shows it too.
    """
    out = []
    for index, opt in enumerate(question.get('options') or []):
        label = opt.get('label') if isinstance(opt, dict) else opt
        if not label:
            continue
        out.append({
            'index': index,
            'label': str(label),
            'description': (opt.get('description') or ''
                            if isinstance(opt, dict) else ''),
            'preview': (opt.get('preview') or ''
                        if isinstance(opt, dict) else ''),
        })
    return out


def _questions_of(attrs: dict) -> list[dict]:
    """EVERY question on a parked ask, normalized — not just the first.

    A multi-question AskUserQuestion is one park behind one Submit (the
    select TUI is tabbed), so a card carrying only `questions[0]` can never
    be answered from here: the operator picks for tab 1 and the agent stays
    blocked on the rest.
    """
    raw = attrs.get('questions')
    if not isinstance(raw, list):
        return []
    return [{'question': q.get('question') or '',
             'header': q.get('header') or '',
             'multiSelect': bool(q.get('multiSelect')),
             **{key: q[key] for key in ('freeText', 'secret') if key in q},
             'options': _options_of(q)}
            for q in raw if isinstance(q, dict)]


def _selectable(options: list[dict], questions: list[dict]) -> bool:
    """Does every question the operator must answer offer indexable options?

    `index is None` marks an option recovered from the card's prose: there is
    nothing to index into, so clicking it would be a guess. A multi-question
    ask is only answerable if EVERY tab is — the walk submits them together.
    """
    return all(q.get('freeText') or (
        q['options'] and all(o['index'] is not None for o in q['options']))
        for q in (questions or [{'options': options}]))


def _answerable(*, kind: str, declared_kind: str, options: list[dict],
                questions: list[dict],
                bridge_reachable: bool, sdk_owned: bool):
    """Which operator surface may act on this card from anywhere, or None.

    `question` drives the option buttons over `bridge-answer`; `decision`
    drives allow/deny over `bridge-decide`, which only a session regin owns
    can take — there is no way to carry a typed decision into someone
    else's terminal, and guessing keystrokes for one is what must not happen.

    A multi-QUESTION ask is answerable: `agent_bridge.delivery.deliver_answers`
    walks the tabbed select TUI server-side and presses the final Submit. So is
    a multi-SELECT question: its rows are checkboxes the walk toggles before
    Enter'ing the question's own advance row (`delivery._toggle_multi`), and the
    SDK tier answers it as one comma-joined string without keystrokes at all.
    """
    if kind == 'question':
        if bridge_reachable and _selectable(options, questions):
            return 'question'
        return None
    # `declared_kind`, never the display default. `_prompt_fields` falls back
    # to 'tool' for a park whose attrs carry no kind, and gating on that
    # offered allow/deny for an ask that needs an option index — a decision
    # the parked call cannot even accept.
    if sdk_owned and declared_kind in ('plan', 'tool'):
        return 'decision'
    return None


def _body_options(body: str) -> list[dict]:
    """Option labels recovered from the card's prose, for DISPLAY only.

    `_format_question` writes each option as a `• ` line, and for a
    hook-observed prompt that body is the only record of them — the span
    carries no `questions`. They get no index because there is nothing to
    index into: showing them is honest, clicking them would be a guess.
    """
    return [{'index': None, 'label': line.strip()[2:].strip(), 'description': ''}
            for line in (body or '').split('\n')
            if line.strip().startswith('• ') and line.strip()[2:].strip()]


# `__…__` is deliberately NOT here. A permission body quotes real paths and
# identifiers (`requested_permission` is the command being approved), and
# treating dunders as emphasis turned `__init__.py` into `init.py` — showing
# the operator a different file than the one they are approving. The inner
# edges must be non-space so `a ** b ** c` survives as arithmetic.
_PAIRED_EMPHASIS = re.compile(r'(\*\*|~~)(\S(?:.*?\S)?)\1')


def _unwrap_line(line: str) -> str:
    """Drop a single `_`/`*` pair wrapping a whole line, leaving dunders be."""
    for mark in ('_', '*'):
        if (len(line) > 2 and line.startswith(mark) and line.endswith(mark)
                and line[1] != mark and line[-2] != mark):
            return line[1:-1]
    return line


def _strip_emphasis(line: str) -> str:
    """Unwrap markdown emphasis for a surface that renders text, not markdown.

    The body is authored for the push channels, which DO render markdown, so
    the markers stay in `body` and come off only here. Conservative on
    purpose: a lone `*` or `_` in a permission prompt is far more often a glob
    or a filename than emphasis, and unwrapping those corrupts exactly the
    text the operator has to read before approving it. Newlines survive — the
    banner renders the question `pre-line`.
    """
    return _unwrap_line(_PAIRED_EMPHASIS.sub(r'\2', line))


def _question_text(body: str) -> str:
    """The body with its `• ` option lines removed and emphasis unwrapped."""
    return '\n'.join(_strip_emphasis(line.strip())
                     for line in (body or '').split('\n')
                     if line.strip() and not line.strip().startswith('• '))


def _asked(question: dict, message: dict, questions: list[dict]) -> dict:
    """What the operator is being asked, and the choices offered.

    The flat `question`/`options`/`multi_select` fields describe the FIRST
    question and are what every legacy surface reads; `questions` carries the
    whole ask. `multi_select` is true when ANY tab is one — it drives display
    (the `· multi-select` chip), not answerability.
    """
    body = message.get('body') or ''
    fallback = _question_text(body) or message.get('title') or ''
    return {
        'question': question.get('question') or fallback,
        'header': question.get('header') or '',
        'options': _options_of(question) or _body_options(body),
        'multi_select': any(q['multiSelect'] for q in questions),
        'questions': questions,
    }


def _prompt_fields(attrs: dict, question: dict, message: dict) -> dict:
    """The human-facing half of a card, plus what names the gated call."""
    # `kind` is stamped only by the SDK tier; an ask reaching us as a
    # `tool.AskUserQuestion` placeholder carries none, and its questions are
    # what identify it — same rule as `liveRows.isAskSpan`.
    prompt = {
        **_asked(question, message, _questions_of(attrs)),
        'kind': attrs.get('kind') or ('question' if question else 'tool'),
        'requested_permission': attrs.get('requested_permission') or '',
        'tool_name': attrs.get('tool_name') or '',
    }
    if 'terminal_message' in attrs:
        details = attrs['terminal_message']
        prompt.update(terminal_only=True, title=details['title'], question=details['title'],
                      header=details['body'], terminal_details=details['metadata'],
                      options=[], requested_permission='')
    return prompt


def _card_stub(trace_id: str, attrs: dict, *, msg_key: str,
               created_at: str, span_id: str | None) -> dict:
    """A card for a park no emit ever produced a row for (events disabled,
    push failed). id=None — there is no row to dismiss, and the frontend
    hides the Dismiss control for it; the park itself is the state."""
    from lib.agent_messages.event_notify import _format_permission
    title, body = _format_permission(attrs)
    return {
        'id': None, 'trace_id': trace_id, 'msg_type': 'blocker',
        'msg_key': msg_key, 'title': title, 'body': body,
        'span_id': span_id, 'links': [], 'pinned': False, 'version': 1,
        'webhook_status': None, 'read_at': None, 'acked_at': None,
        'dismissed_at': None, 'is_test': False,
        'created_at': created_at, 'updated_at': created_at,
        'session_title': None,
    }


def _decision_rows(trace_ids: set[str], *, include_tests: bool) -> dict:
    """(trace_id, msg_key) → newest decision row, dismissed or not.

    The newest row is what dismissal state is judged against: an older
    dismissed duplicate must not suppress a newer live card, and vice versa.
    """
    if not trace_ids:
        return {}
    from lib.agent_messages.event_notify import DECISION_KEYS
    from lib.agent_messages.store import serialize_rows
    from lib.orm import SessionLocal
    from lib.orm.models import AgentMessage
    from sqlmodel import select
    with SessionLocal() as session:
        stmt = select(AgentMessage).where(
            AgentMessage.trace_id.in_(sorted(trace_ids)),
            AgentMessage.msg_key.in_(DECISION_KEYS))
        if not include_tests:
            stmt = stmt.where(AgentMessage.is_test == 0)
        rows = session.exec(stmt.order_by(AgentMessage.id.asc())).all()
        serialized = serialize_rows(session, rows)
    return {(r['trace_id'], r['msg_key']): r for r in serialized}


def _dismissed_for(row: dict | None, *, span_id: str | None,
                   parked_since: str) -> bool:
    """Did the user already dismiss THIS park ("never show again")?

    Matched by the gated call's id when both sides carry one; otherwise by
    time — a dismissal stamped before the park began belonged to an earlier
    prompt under the same key. `_HEAL_GRACE_SECONDS` of slack covers the
    emit-before-span write order.
    """
    if not row or not row.get('dismissed_at'):
        return False
    if span_id and row.get('span_id'):
        return row['span_id'] == span_id
    since = _shifted(parked_since, -_HEAL_GRACE_SECONDS)
    return (row.get('updated_at') or '') >= since


def _shifted(stamp: str, seconds: int) -> str:
    try:
        return (datetime.fromisoformat(stamp)
                + timedelta(seconds=seconds)).isoformat()
    except (TypeError, ValueError):
        return stamp or ''


# ── The SDK leg: parks read off the ask registry ─────────────────────

def _sdk_parked() -> list[dict]:
    """One entry per parked call in a run this process owns.

    The registry is the same process the Flask app runs in (it is what
    `_bridge_reachability` already consults), so this read is exact: an ask
    listed here is blocked on the operator right now.
    """
    from lib.agent_sdk import policy, registry
    from lib.agent_sdk.store import cli_session_for
    out = []
    for ask in registry.all_pending_asks():
        attrs = policy.notify_attrs(ask.kind, ask.tool_name, ask.tool_input,
                                    ask.tool_use_id)
        attrs.setdefault('kind', ask.kind)
        # The CLI child id rides along: the sessions list shows the CHILD's
        # row (the sdk- row is alias-hidden), so the "awaiting decision"
        # highlight has to be able to match the id the user actually sees.
        child = cli_session_for(ask.trace_id)
        out.append({'trace_id': ask.trace_id, 'attrs': attrs,
                    'span_id': ask.tool_use_id or None,
                    'parked_since': ask.parked_at,
                    'alias_trace_ids': [child] if child else [],
                    'kind': ask.kind, 'sdk': True})
    return out + _acp_parked() + _external_codex_parked()


def _external_codex_parked() -> list[dict]:
    from lib.agent_codex.external_approvals import pending

    return [
        {'trace_id': approval['target']['threadId'], 'parked_since': parked_at,
         'attrs': {'tool_name': approval['tool']}, 'span_id': None,
         'kind': 'tool', 'sdk': False, 'message_approval': approval}
        for parked_at, approval in pending()
    ]


def _acp_parked() -> list[dict]:
    """One entry per permission request a live ACP run is holding open."""
    from lib.agent_acp import registry as acp_registry
    from lib.agent_codex.approvals import CARD_KIND, TARGET_PREFIX
    from lib.agent_sdk import policy
    out = []
    for handle in acp_registry.handles():
        for park in handle.permissions.pending():
            attrs = policy.notify_attrs(park.kind, park.tool_name,
                                        park.tool_input, park.tool_use_id)
            attrs.setdefault('kind', park.kind)
            entry = {'trace_id': park.trace_id, 'attrs': attrs,
                        'span_id': park.tool_use_id or None,
                        'parked_since': park.parked_at,
                        'alias_trace_ids': [], 'kind': park.kind,
                        'sdk': True}
            if park.kind == CARD_KIND:
                entry['approval'] = park.tool_input
                entry['decision_options'] = park.options
            if park.kind == 'question' and park.tool_use_id.startswith(TARGET_PREFIX):
                entry['codex_input'] = True
            out.append(entry)
    return out


# ── The hook leg: parks derived from PENDING decision spans ──────────

def _hook_parked(live_traces: list[str], rows: dict) -> list[dict]:
    """Both hook-session legs: at most one span-derived permission park per
    session, plus its row-derived plan-review card if one is live.

    One permission park, not every PENDING span: the terminal parks its main
    loop on a single decision at a time, and stray placeholders that never
    got retired (a random-id `permission.request` has no key for ingest to
    resolve it by) would otherwise each raise a card of their own.
    """
    spans_by_trace = _decision_spans(live_traces)
    signals = _retire_signals(live_traces, spans_by_trace)
    parks = [park for trace_id, spans in spans_by_trace.items()
             for park in _surviving_parks(trace_id, spans, signals)]
    return (parks
            + _plan_row_parks(rows, live_traces, signals))


def _retire_signals(live_traces: list[str],
                    spans_by_trace: dict) -> "_RetireSignals":
    request_calls = _request_call_ids(list(live_traces))
    tool_use_ids = set(request_calls.values())
    # Both the park's own id and the one borrowed from its placeholder, or
    # the borrowed id would never be looked up in `answered`.
    tool_use_ids.update(
        _attributes(s).get('tool_use_id')
        for spans in spans_by_trace.values() for s in spans.values()
        if s.get('status_code') == 'PENDING' and _attributes(s).get('tool_use_id'))
    codex_traces = {
        trace_id for trace_id, spans in spans_by_trace.items()
        if any(_is_observed_codex_approval(_attributes(span)) for span in spans.values())
    }
    return _RetireSignals(list(live_traces), tool_use_ids, request_calls, _codex_stop_ids(codex_traces))


def _plan_row_parks(rows: dict, live_traces: list[str],
                    signals: "_RetireSignals") -> list[dict]:
    """A live `plan-pending` card on a hook session IS its own presence.

    Unlike a permission park, "a plan awaits your review" has no span or
    registry entry behind it — the emit is the only record the condition
    ever existed. It coexists with a permission park in the same session
    (approve the plan, and the first gated tool can park before anything
    completes), so it is a second card, not a variant of the first. A newer
    main-loop prompt still retires it: nothing stays awaiting review across
    the operator typing.
    """
    from lib.agent_messages.event_notify import PLAN_KEY
    live = set(live_traces)
    return [
        {'trace_id': trace_id, 'attrs': {'kind': 'plan'},
         'span_id': row.get('span_id') or None,
         'parked_since': row.get('created_at') or '',
         'kind': 'plan', 'sdk': False, 'row': row}
        for (trace_id, key), row in rows.items()
        if key == PLAN_KEY and trace_id in live
        and not row.get('dismissed_at') and not row.get('is_test')
        and not _prompted_after_raise(signals, trace_id, row)]


def _prompted_after_raise(signals: "_RetireSignals", trace_id: str,
                          row: dict) -> bool:
    raised = max(row.get('created_at') or '', row.get('updated_at') or '')
    return (signals.prompted.get(trace_id) or '') > raised


def _surviving_parks(trace_id: str, spans: dict, signals) -> list[dict]:
    from lib.agent_codex.approvals import CARD_KIND

    pending = [s for s in spans.values()
               if s.get('status_code') == 'PENDING'
               and _attributes(s).get('kind') != CARD_KIND
               and not signals.never_asked(trace_id, s)
               and not signals.retires(trace_id, s)]
    parks = []
    ordinary = False
    for span in sorted(pending, key=lambda s: s.get('start_time') or '', reverse=True):
        park = _hook_park(trace_id, span, signals)
        if park is None:
            continue
        if park.get('memory_approval'):
            parks.append(park)
        elif not ordinary:
            parks.append(park)
            ordinary = True
    return parks


def _hook_park(trace_id: str, span: dict, signals) -> dict | None:
    from lib.agent_codex.daemon_approvals import observed_approval

    attrs = _attributes(span)
    call_id = attrs.get('tool_use_id') or signals.request_calls.get((trace_id, span['span_id']))
    attrs = _with_observed_codex_details(attrs, trace_id, call_id)
    park = {'trace_id': trace_id, 'attrs': attrs,
            'span_id': attrs.get('tool_use_id') or None,
            'parked_since': span.get('start_time') or '',
            'kind': attrs.get('kind')
            or ('question' if _question_of(attrs) else 'tool'),
            'sdk': False}
    if 'terminal_message' in attrs:
        approval = observed_approval(trace_id, span['span_id'], attrs, call_id)
        is_memory = bool(attrs.pop('memory_approval', False))
        if is_memory and not approval:
            return None
        if approval:
            park.update(message_approval=approval, observed_approval=True, memory_approval=is_memory)
            attrs.pop('terminal_message')
    return park


def _is_observed_codex_approval(attrs: dict) -> bool:
    from lib.agent_codex.approval_scope import OBSERVED_APPROVAL_TOOLS

    return attrs.get('agent_type') == 'codex' and attrs.get('tool_name') in OBSERVED_APPROVAL_TOOLS


def _with_observed_codex_details(attrs: dict, trace_id: str, call_id: str | None) -> dict:
    from lib.agent_codex.approval_scope import (
        OBSERVED_APPROVAL_TOOLS, approval_arguments, memory_approval, observed_arguments_attr,
        observed_details,
    )

    if not _is_observed_codex_approval(attrs):
        return attrs
    server, tool = OBSERVED_APPROVAL_TOOLS[attrs['tool_name']]
    field = observed_arguments_attr(tool)
    arguments = attrs.get(field)
    if not isinstance(arguments, dict) and call_id:
        arguments = _pending_message_input(trace_id, call_id, attrs['tool_name'])
    arguments = approval_arguments(tool, arguments)
    details = observed_details(server, tool, arguments or {})
    return {**attrs, field: arguments, 'terminal_message': _terminal_message_fields(details),
            'memory_approval': memory_approval(tool, arguments or {})}


def _terminal_message_fields(data: dict) -> dict:
    title, body, key, links = (data.get(field) for field in ('title', 'message', 'key', 'links'))
    return {
        'title': title if isinstance(title, str) and title.strip() else 'send_to_user',
        'body': body if isinstance(body, str) else '',
        'metadata': {
            'key': key if isinstance(key, str) else '',
            'links': [link for link in links if isinstance(link, str)] if isinstance(links, list) else [],
        },
    }


def _pending_message_input(trace_id: str, call_id: str, tool: str) -> dict:
    from sqlmodel import select
    from lib.orm import SessionLocal
    from lib.orm.models.trace import SessionSpan
    from lib.trace.pending_spans import tool_pending_id

    with SessionLocal() as session:
        raw = session.exec(select(SessionSpan.attributes).where(
            SessionSpan.trace_id == trace_id,
            SessionSpan.span_id == tool_pending_id(call_id),
            SessionSpan.name == f'tool.{tool}',
            SessionSpan.status_code == 'PENDING',
        )).first()
    data = _attributes({'attributes': raw}).get('tool_input')
    return data if isinstance(data, dict) else {}


# ── Assembly ─────────────────────────────────────────────────────────

def _key_for(park: dict) -> str:
    from lib.agent_messages.event_notify import PERM_KEY, PLAN_KEY
    if 'message_approval' in park and (park.get('memory_approval') or not park.get('observed_approval')):
        return json.dumps(park['message_approval']['target'], sort_keys=True)
    if 'approval' in park:
        return park['approval']['target']
    if park.get('codex_input'):
        return park['span_id']
    return PLAN_KEY if park['kind'] == 'plan' else PERM_KEY


def _session_titles(trace_ids: set[str]) -> dict[str, str]:
    if not trace_ids:
        return {}
    from lib.orm import SessionLocal
    from lib.orm.models import Session as SessionModel
    from sqlmodel import select
    with SessionLocal() as session:
        rows = session.exec(
            select(SessionModel.trace_id, SessionModel.title)
            .where(SessionModel.trace_id.in_(sorted(trace_ids)))).all()
    return {t: title for t, title in rows if title}


def _build(park: dict, row: dict | None, bridge: dict, titles: dict) -> dict:
    attrs = park['attrs']
    base = row or _card_stub(park['trace_id'], attrs,
                             msg_key=_key_for(park),
                             created_at=park['parked_since'],
                             span_id=park['span_id'])
    prompt = _prompt_fields(attrs, _question_of(attrs), base)
    declared = attrs.get('kind') or ''
    card = {
        **base, **prompt, **bridge,
        # The park's own call id, never a placeholder. `bridge-decide`
        # forwards this as `tool_use_id` and the runner exact-matches it, so
        # a `permreq-<tu13>` id would guarantee "no pending permission
        # request" — whereas None lets the runner resolve the oldest park.
        'span_id': park['span_id'],
        'alias_trace_ids': park.get('alias_trace_ids') or [],
        'session_title': (row or {}).get('session_title')
        or titles.get(park['trace_id']),
        'answerable': _answerable(
            kind=prompt['kind'], declared_kind=declared,
            options=prompt['options'],
            questions=prompt['questions'],
            bridge_reachable=bridge['bridge_reachable'],
            sdk_owned=bridge['sdk_owned']),
    }
    if 'approval' in park:
        options = park['decision_options']
        card.update(approval=park['approval'], decision_options=options,
                    answerable='decision' if options else None)
    if park.get('codex_input'):
        card['codex_input'] = True
    if 'message_approval' in park:
        approval = park['message_approval']
        details = _terminal_message_fields(approval['details'])
        card.update(message_approval=approval, title=details['title'],
                    question=details['title'], answerable=None)
    return card


def _test_cards(rows: dict) -> list[dict]:
    """The Playwright seeding path: an `is_test` row is its own presence —
    there is no real park behind it, and there never will be."""
    return [{'trace_id': r['trace_id'], 'attrs': {}, 'span_id': r.get('span_id'),
             'parked_since': r.get('created_at') or '', 'kind': 'tool',
             'sdk': False, 'row': r}
            for r in rows.values()
            if r.get('is_test') and not r.get('dismissed_at')]


def _heal_orphans(rows: dict, claimed_ids: set, parked_traces: set) -> None:
    """Retire — for good — live decision rows whose park no longer exists.

    Presence no longer depends on this (the derivation above already ignores
    them); it keeps the unread badge honest and clears the card in any tab
    already showing it. Grace-windowed so a row written moments before its
    park registers is never reaped, and best-effort throughout — a heal
    failure must not break the read.
    """
    from lib.agent_messages import store
    from lib.notifications import hub
    horizon = (datetime.now()
               - timedelta(seconds=_HEAL_GRACE_SECONDS)).isoformat()
    for (trace_id, _key), row in rows.items():
        if (row.get('dismissed_at') or row.get('is_test')
                or row['id'] in claimed_ids or trace_id in parked_traces):
            continue
        if (row.get('updated_at') or '') >= horizon:
            continue
        try:
            store.dismiss(row['id'])
            hub.broadcast_event('resolved', {
                'trace_id': trace_id,
                'message_ids': [row['id']],
                'reason': 'dismissed',
            })
            hub.broadcast_counts()
            log.write("blocker_self_healed", message_id=row['id'],
                      trace_id=trace_id)
        except Exception:  # noqa: BLE001 — hygiene must never break the feed
            log.error("blocker_heal_failed", exc_info=True)


def live_blockers(*, include_tests: bool = False,
                  include_dismissed: bool = False,
                  limit: int = _MAX_BLOCKERS) -> list[dict]:
    """Every decision waiting on a human, oldest first.

    Oldest first because the banner pages through them and the longest-parked
    agent is the one to answer next.

    `include_dismissed` keeps the parks whose card the operator dismissed,
    each stamped `dismissed=True`. Dismissing is "stop interrupting me", and a
    park never expires — so a feed that drops one leaves an agent blocked with
    no surface left to answer it from. The banner still reads the default:
    silencing it is the operator's call, finding the session again must not be.
    """
    live_traces = _live_hook_trace_ids()
    sdk_parks = _sdk_parked()
    # Rows are read for every LIVE trace, not just the parked ones: an
    # orphaned card in a session with no park left is exactly what the
    # hygiene pass exists to retire.
    rows = _decision_rows(
        {p['trace_id'] for p in sdk_parks} | set(live_traces)
        | _sdk_row_traces(sdk_parks),
        include_tests=include_tests)
    parked = sdk_parks + _hook_parked(live_traces, rows)
    if include_tests:
        parked += _test_cards(rows)
    claimed: set = set()
    out = _cards_for(parked, rows, claimed, limit=limit,
                     include_dismissed=include_dismissed)
    _heal_orphans(rows, claimed, {p['trace_id'] for p in parked})
    log.read("live_blockers_listed", count=len(out),
             sdk=sum(1 for p in parked if p.get('sdk')))
    return out


def _cards_for(parked: list[dict], rows: dict, claimed: set, *, limit: int,
               include_dismissed: bool) -> list[dict]:
    """Parks → cards, oldest first, capped at `limit` UNDISMISSED cards.

    Dismissed cards ride along outside the cap: they feed the "awaiting
    decision" markers, never the banner, so letting a backlog of them consume
    the limit would starve the surface the limit exists to bound.
    """
    titles = _session_titles({p['trace_id'] for p in parked})
    out: list[dict] = []
    live = 0
    for park in sorted(parked, key=lambda p: p['parked_since']):
        card = _card_for(park, rows, titles, claimed,
                         include_dismissed=include_dismissed)
        if card is None:
            continue
        out.append(card)
        live += 0 if card['dismissed'] else 1
        if live >= limit:
            break
    return out


def _card_for(park: dict, rows: dict, titles: dict, claimed: set,
              *, include_dismissed: bool = False) -> dict | None:
    """One park → its card, stamped with whether the user dismissed this very
    ask; None when they did and the caller did not ask for those."""
    from web.blueprints.trace.sessions import _bridge_reachability
    standalone_approval = 'message_approval' in park and (
        park.get('memory_approval') or not park.get('observed_approval'))
    row = None if 'approval' in park or standalone_approval else (
        park.get('row') or rows.get((park['trace_id'], _key_for(park))))
    dismissed = False
    if row is not None and row.get('dismissed_at') and 'row' not in park:
        dismissed = _dismissed_for(row, span_id=park['span_id'],
                                   parked_since=park['parked_since'])
        if dismissed and not include_dismissed:
            return None
        if not dismissed:
            row = None
    if row is not None:
        claimed.add(row['id'])
    bridge = ({'bridge_reachable': True, 'bridge_pane': None,
               'sdk_owned': True} if park['sdk']
              else _bridge_reachability(park['trace_id']))
    return {**_build(park, row, bridge, titles), 'dismissed': dismissed}


def _sdk_row_traces(parked: list[dict]) -> set[str]:
    """The CLI-child ids of the SDK parks — their historical rows (from the
    dual-writer era, or a race) are still this feed's to heal."""
    from lib.agent_sdk.store import cli_session_for
    out = set()
    for park in parked:
        if not park.get('sdk'):
            continue
        child = cli_session_for(park['trace_id'])
        if child:
            out.add(child)
    return out


__all__ = ["live_blockers", "LIVE_WINDOW_MINUTES"]
