"""Operator decisions for an ACP agent's `session/request_permission`.

A call the agent still needs approval for under its unattended mode
(codebuddy's bypassPermissions keeps a few, `git worktree remove --force`
among them) parks here until the operator answers it from the blocker card —
the same `bridge-decide` → `resolve_permission` route an SDK run's parked
call takes. Answering `cancelled` instead ends the agent's turn, and the run
stops halfway with nobody told why.

A park never expires, for the reason `runner_park._await_operator` gives: a
refusal on a timer is a decision the human did not make. It ends on an
answer, on an interrupt (ACP requires every pending request to be answered
`cancelled` after `session/cancel`), or on the run's close.
"""

from __future__ import annotations

import itertools
import re
import threading
from concurrent.futures import Future
from dataclasses import dataclass, field
from datetime import datetime

from lib.activity_log import get_activity_logger

from .activity import hook_tool_use_id

log = get_activity_logger("agent_acp")

CANCELLED = {"outcome": {"outcome": "cancelled"}}
ELICITATION_CANCELLED = {"action": "cancel"}

_ALLOW_KINDS = ("allow_once", "allow")
_REJECT_KINDS = ("reject_once", "reject")
_EDIT_TOOLS = frozenset({"Edit", "Write", "MultiEdit", "NotebookEdit"})
_Q_KEY_RE = re.compile(r"^q(\d+)$")
_OTHER_CONSTS = frozenset({"__other__", "other"})


@dataclass
class AcpPark:
    """One `session/request_permission` or `elicitation/create` waiting on the
    operator."""

    trace_id: str
    tool_use_id: str
    tool_name: str
    tool_input: dict
    options: list
    parked_at: str
    future: Future = field(default_factory=Future)
    kind: str = "tool"
    # A question's option ids, positionally: the index the card's answer
    # carries is an index into this list.
    option_ids: list = field(default_factory=list)
    protocol: str = "permission"
    elicitation_fields: list = field(default_factory=list)


def meta_tool_name(call: dict) -> str:
    """The tool's own name, which ACP leaves to vendor `_meta` (codebuddy:
    `codebuddy.ai/toolName`). `title` is display prose, not a name. The
    serve-time merge needs the name to retire the call's tool placeholder."""
    meta = call.get("_meta") or {}
    return next((str(v) for k, v in meta.items()
                 if k.endswith("/toolName") and v), "")


_ASK_TOOL = "AskUserQuestion"


def _is_interaction_call(call: dict) -> bool:
    raw_id = str(call.get("toolCallId") or "")
    return (
        raw_id.startswith("interaction_")
        or hook_tool_use_id(raw_id).startswith("interaction_")
    )


def _pickable_options(options: list) -> list[dict]:
    return [
        o for o in options
        if o.get("optionId") and not str(o.get("kind") or "").startswith("reject")
    ]


def _question_text(call: dict, is_interaction: bool) -> str:
    parts = [
        str((c.get("content") or {}).get("text") or "")
        for c in call.get("content") or []
        if isinstance(c, dict)
    ]
    text = "\n".join(parts).strip()
    if not text and is_interaction:
        return str(call.get("title") or "").strip()
    return text


def question_of(call: dict, options: list) -> dict | None:
    """The AskUserQuestion or `interaction_*` prompt an agent sent as a
    permission request, or None."""
    is_interaction = _is_interaction_call(call)
    if not is_interaction and _ASK_TOOL not in (call.get("title"), meta_tool_name(call)):
        return None
    picks = _pickable_options(options)
    if not picks:
        return None
    return {
        "question": _question_text(call, is_interaction),
        "header": "",
        "multiSelect": False,
        "options": [
            {"label": str(o.get("name") or o["optionId"]), "description": ""}
            for o in picks
        ],
        "option_ids": [o["optionId"] for o in picks],
    }


def _elicit_option_entries(node: dict) -> tuple[list[dict], list, object | None]:
    choices = node.get("oneOf") or node.get("anyOf")
    if isinstance(choices, list) and choices:
        return _parse_choice_objects(choices)
    enum_vals = node.get("enum")
    if isinstance(enum_vals, list) and enum_vals:
        names = node.get("enumNames") if isinstance(node.get("enumNames"), list) else []
        return _parse_enum_values(enum_vals, names)
    return [], [], None


def _is_other_marker(const_val: object, label: str) -> bool:
    if isinstance(const_val, str) and const_val.strip().lower() in _OTHER_CONSTS:
        return True
    return label.strip().lower() == "other"


def _parse_choice_objects(choices: list) -> tuple[list[dict], list, object | None]:
    ui_opts: list[dict] = []
    values: list = []
    other_const: object | None = None
    for item in choices:
        if not isinstance(item, dict) or "const" not in item:
            continue
        const_val = item["const"]
        label = str(item.get("title") or item.get("name") or const_val)
        desc = str(item.get("description") or "")
        ui_opts.append({"label": label, "description": desc})
        values.append(const_val)
        if other_const is None and _is_other_marker(const_val, label):
            other_const = const_val
    return ui_opts, values, other_const


def _parse_enum_values(enum_vals: list, names: list) -> tuple[list[dict], list, object | None]:
    ui_opts: list[dict] = []
    values: list = []
    other_const: object | None = None
    for idx, val in enumerate(enum_vals):
        label = str(names[idx]) if idx < len(names) and names[idx] else str(val)
        ui_opts.append({"label": label, "description": ""})
        values.append(val)
        if other_const is None and _is_other_marker(val, label):
            other_const = val
    return ui_opts, values, other_const


def _elicit_question_keys(properties: dict) -> list[str]:
    primary = [
        k for k in properties
        if not (k.endswith("_other") and k[:-6] in properties)
    ]
    numbered = []
    rest = []
    for k in primary:
        m = _Q_KEY_RE.match(k)
        if m:
            numbered.append((int(m.group(1)), k))
        else:
            rest.append(k)
    numbered.sort(key=lambda item: item[0])
    return [k for _, k in numbered] + rest


def _fallback_elicitation(message: str) -> tuple[list[dict], list[dict]]:
    q_text = message or "Input required"
    return (
        [{
            "question": q_text,
            "header": "",
            "multiSelect": False,
            "options": [],
            "freeText": True,
        }],
        [{
            "key": "value",
            "other_key": None,
            "multi": False,
            "values": [],
            "labels": [],
            "other_const": None,
        }],
    )


def _build_elicit_entry(
    key: str, prop: dict, props: dict, message: str
) -> tuple[dict, dict]:
    is_multi = prop.get("type") == "array"
    items = prop.get("items")
    choice_node = items if is_multi and isinstance(items, dict) else prop
    ui_opts, values, other_const = _elicit_option_entries(choice_node)
    other_key = f"{key}_other" if f"{key}_other" in props else None
    q_text = str(prop.get("title") or prop.get("description") or message or key).strip()
    question = {
        "question": q_text,
        "header": "",
        "multiSelect": is_multi,
        "options": ui_opts,
        "freeText": bool(other_key) or not ui_opts,
    }
    field_meta = {
        "key": key,
        "other_key": other_key,
        "multi": is_multi,
        "values": values,
        "labels": [o["label"] for o in ui_opts],
        "other_const": other_const,
    }
    return question, field_meta


def build_elicitation(params: dict) -> tuple[list[dict], list[dict]]:
    """Convert an ACP/MCP `elicitation/create` form schema into regin's
    `questions` list plus field-mapping metadata for the reply."""
    message = str(params.get("message") or "").strip()
    schema = params.get("requestedSchema")
    props = schema.get("properties") if isinstance(schema, dict) else None
    if not isinstance(props, dict) or not props:
        return _fallback_elicitation(message)
    questions: list[dict] = []
    fields: list[dict] = []
    for key in _elicit_question_keys(props):
        prop = props.get(key)
        if isinstance(prop, dict):
            question, field_meta = _build_elicit_entry(key, prop, props, message)
            questions.append(question)
            fields.append(field_meta)
    if not questions:
        return _fallback_elicitation(message)
    return questions, fields


def _valid_index(index: object, length: int) -> bool:
    return isinstance(index, int) and not isinstance(index, bool) and 0 <= index < length


def _elicit_indices(ans: dict) -> object:
    explicit = ans.get("option_indices")
    if explicit is not None:
        return explicit
    index = ans.get("option_index")
    return index if isinstance(index, list) else None


def _valid_indices(indices: object, length: int) -> list[int] | None:
    if not isinstance(indices, list) or not indices:
        return None
    if not all(_valid_index(i, length) for i in indices):
        return None
    return indices


def _primary_for_other_text(
    field: dict, index: object, indices: object
) -> object:
    values = field["values"]
    if field["multi"]:
        picked = _valid_indices(indices, len(values))
        if picked is not None:
            return [values[i] for i in picked]
    if _valid_index(index, len(values)):
        val = values[index]
        return [val] if field["multi"] else val
    if field["other_const"] is not None:
        oc = field["other_const"]
        return [oc] if field["multi"] else oc
    return None


def _map_elicit_text(
    field: dict, text: str, index: object, indices: object
) -> tuple[dict, str] | None:
    key, other_key, values = field["key"], field["other_key"], field["values"]
    if other_key:
        entry: dict = {other_key: text}
        primary = _primary_for_other_text(field, index, indices)
        if primary is not None:
            entry[key] = primary
        return entry, text
    if not values:
        return {key: [text] if field["multi"] else text}, text
    return None


def _map_elicit_multi(field: dict, indices: object) -> tuple[dict, str] | None:
    values, labels = field["values"], field["labels"]
    picked = _valid_indices(indices, len(values))
    if picked is None:
        return None
    return (
        {field["key"]: [values[i] for i in picked]},
        ", ".join(labels[i] for i in picked),
    )


def _map_elicit_field(field: dict, ans: dict) -> tuple[dict, str] | None:
    raw_text = ans.get("text")
    text = raw_text.strip() if isinstance(raw_text, str) else ""
    index = ans.get("option_index")
    indices = _elicit_indices(ans)
    if text:
        return _map_elicit_text(field, text, index, indices)
    if field["multi"]:
        multi = _map_elicit_multi(field, indices)
        if multi is not None:
            return multi
    values, labels = field["values"], field["labels"]
    if _valid_index(index, len(values)):
        val = values[index]
        return {field["key"]: [val] if field["multi"] else val}, labels[index]
    return None


def _map_elicitation_answers(fields: list[dict], answers: list) -> dict | None:
    if not fields or not isinstance(answers, list):
        return None
    content: dict = {}
    summary: list[str] = []
    for idx, field in enumerate(fields):
        ans = answers[idx] if idx < len(answers) and isinstance(answers[idx], dict) else {}
        mapped = _map_elicit_field(field, ans)
        if mapped is None:
            return None
        part, label = mapped
        content.update(part)
        summary.append(label)
    return {"content": content, "label": "; ".join(summary)}


def selected_outcome(options: list, behavior: str) -> dict:
    """The ACP answer for an allow/deny, picked from the options the agent
    offered: the once-only option of that side, never an `allow_always` the
    operator did not choose. `cancelled` when the agent offered no option for
    that side — the one answer that is neither."""
    wanted = _ALLOW_KINDS if behavior == "allow" else _REJECT_KINDS
    pick = (_first_of_kind(options, lambda kind: kind in wanted)
            or _first_of_kind(options, lambda kind: kind.startswith(wanted[1])))
    if pick is None:
        return CANCELLED
    return {"outcome": {"outcome": "selected", "optionId": pick}}


def _first_of_kind(options: list, accepts) -> str | None:
    ranked = sorted((o for o in options
                     if o.get("optionId") and accepts(str(o.get("kind") or ""))),
                    key=lambda o: o.get("kind") != "allow_once"
                    and o.get("kind") != "reject_once")
    return ranked[0]["optionId"] if ranked else None


def post_resolution(trace_id: str, tool_use_id: str, tool_name: str,
                    behavior: str, detail: str) -> None:
    """Put the resolution on the trace, keyed on the call id: it retires the
    PENDING `permission.request` whichever writer filed it (this module, or
    the agent's own hook)."""
    from lib.agent_events import PermissionResolved
    _post(PermissionResolved(trace_id=trace_id, tool_use_id=tool_use_id,
                             tool_name=tool_name, behavior=behavior,
                             detail=detail))


def _post(event) -> None:
    from lib.agent_events.spans import to_span
    from lib.hook_plugin import post_span
    try:
        post_span(**to_span(event))
    except Exception:  # noqa: BLE001 — the agent must still get its answer
        log.error("acp_permission_span_unrecorded", trace_id=event.trace_id,
                  exc_info=True)


class PermissionParks:
    """The parked permission requests of one ACP run."""

    def __init__(self, trace_id: str, *, permission_mode: str = "",
                 provider=None) -> None:
        self._trace_id = trace_id
        self._permission_mode = permission_mode
        self._provider = provider
        self._lock = threading.Lock()
        self._parks: dict[int, AcpPark] = {}
        self._ids = itertools.count(1)
        self._elicit_ids = itertools.count(1)
        self._closed = False

    def _normalize_tool(self, tool_name: str, tool_input: dict) -> tuple[str, dict]:
        if self._provider is None or not tool_name:
            return tool_name, tool_input
        normalized, mapped = self._provider.normalize_tool_call(tool_name, tool_input)
        return normalized or tool_name, mapped

    def _should_auto_allow(self, call: dict, tool_name: str) -> bool:
        if self._permission_mode != "acceptEdits":
            return False
        return tool_name in _EDIT_TOOLS or call.get("kind") == "edit"

    def _build_ask_park(
        self, call: dict, options: list, tool_name: str, tool_input: dict,
        question: dict | None,
    ) -> AcpPark:
        park = AcpPark(
            trace_id=self._trace_id,
            tool_use_id=hook_tool_use_id(str(call.get("toolCallId") or "")),
            tool_name=_ASK_TOOL if question is not None else tool_name,
            tool_input=tool_input,
            options=options,
            parked_at=datetime.now().isoformat(),
        )
        if question is not None:
            park.kind = "question"
            park.option_ids = question.pop("option_ids")
            park.tool_input = {"questions": [question]}
        return park

    def ask(self, params: dict) -> dict:
        """The `session/request_permission` handler. Blocks its caller until
        the operator answers, so it must not run on the client's reader
        thread (`AcpClient.on_request(..., blocking=True)`)."""
        with self._lock:
            if self._closed:
                return CANCELLED
        call = params.get("toolCall") or {}
        options = list(params.get("options") or [])
        raw_name = meta_tool_name(call) or str(call.get("title") or "")
        raw_input = call.get("rawInput") if isinstance(call.get("rawInput"), dict) else {}
        tool_name, tool_input = self._normalize_tool(raw_name, raw_input)
        question = question_of(call, options)
        if question is None and self._should_auto_allow(call, tool_name):
            return selected_outcome(options, "allow")
        park = self._build_ask_park(call, options, tool_name, tool_input, question)
        return self.ask_park(park)

    def elicit(self, params: dict) -> dict:
        """The `elicitation/create` handler (e.g. `agy`'s `ask_question`).
        Blocks on the operator until answered or cancelled."""
        questions, fields = build_elicitation(params)
        elicit_id = str(params.get("elicitationId") or params.get("id") or "")
        if not elicit_id:
            elicit_id = f"elicit-{next(self._elicit_ids)}"
        park = AcpPark(
            trace_id=self._trace_id,
            tool_use_id=elicit_id,
            tool_name=_ASK_TOOL,
            tool_input={"questions": questions},
            options=[],
            parked_at=datetime.now().isoformat(),
            kind="question",
            protocol="elicitation",
            elicitation_fields=fields,
        )
        return self.ask_park(park)

    def ask_park(self, park: AcpPark) -> dict:
        """Hold a park already built in the ACP vocabulary until the operator
        answers, and return the ACP outcome. The seam for a channel whose
        wire is not ACP (codex's app-server approvals): it shapes its
        request as a park and maps the outcome back onto its own wire."""
        with self._lock:
            if self._closed:
                return (ELICITATION_CANCELLED if park.protocol == "elicitation"
                        else CANCELLED)
            park_id = next(self._ids)
            self._parks[park_id] = park
        try:
            self._announce(park)
            decision = park.future.result()
        finally:
            with self._lock:
                self._parks.pop(park_id, None)
                empty = not self._parks
            if empty:
                self._dismiss_notice()
        return self._answer(park, decision)

    def pending(self) -> list[AcpPark]:
        with self._lock:
            return list(self._parks.values())

    def resolve(self, decision: dict, tool_use_id: str = "") -> tuple[bool, str]:
        """Hand an operator's `{behavior, reason}` to the named park, or the
        oldest when none is named. Any thread."""
        return self._deliver(lambda park: decision, ("tool",), tool_use_id,
                             "no pending permission request",
                             "decision delivered")

    def answer(self, answers: list, tool_use_id: str = "") -> tuple[bool, str]:
        """Hand an operator's pick to a parked question. Permission-based
        questions carry optionIds only (no typed text); elicitation questions
        map selected options to schema const values and free text to `*_other`."""
        def pick(park: AcpPark):
            if park.protocol == "elicitation":
                return _map_elicitation_answers(park.elicitation_fields, answers)
            first = answers[0] if answers and isinstance(answers[0], dict) else {}
            index = first.get("option_index")
            if not _valid_index(index, len(park.option_ids)):
                return None
            return {"optionId": park.option_ids[index],
                    "label": park.tool_input["questions"][0]["options"][index]["label"]}
        return self._deliver(pick, ("question",), tool_use_id,
                             "no pending question", "answer delivered",
                             refused="this agent takes only a listed option")

    def _deliver(self, result_for, kinds: tuple, tool_use_id: str,
                 missing: str, delivered: str,
                 refused: str = "") -> tuple[bool, str]:
        with self._lock:
            park = next((p for p in self._parks.values()
                         if not p.future.done() and p.kind in kinds
                         and (not tool_use_id or p.tool_use_id == tool_use_id)),
                        None)
            if park is None:
                return False, missing
            result = result_for(park)
            if result is None:
                return False, refused
            park.future.set_result(result)
        log.write("acp_permission_resolved", trace_id=self._trace_id,
                  tool_use_id=park.tool_use_id, kind=park.kind)
        return True, delivered

    def cancel_all(self, *, close: bool = False) -> None:
        """Answer every park `cancelled` — after `session/cancel`, and for
        good on close, when a request arriving later is cancelled at once."""
        with self._lock:
            self._closed = self._closed or close
            parks = list(self._parks.values())
        for park in parks:
            if not park.future.done():
                park.future.set_result(None)

    def _announce(self, park: AcpPark) -> None:
        from lib.agent_events import PermissionRequested
        _post(PermissionRequested(
            trace_id=park.trace_id, tool_name=park.tool_name,
            tool_use_id=park.tool_use_id, tool_input=park.tool_input,
            kind=park.kind))
        try:
            from lib.agent_messages import event_notify
            from lib.agent_sdk import policy
            event_notify.notify_permission_request(
                trace_id=park.trace_id,
                attrs=policy.notify_attrs(park.kind, park.tool_name,
                                          park.tool_input, park.tool_use_id))
        except Exception:  # noqa: BLE001 — a push must never break the park
            log.error("acp_park_notify_failed", trace_id=park.trace_id,
                      exc_info=True)

    def _dismiss_notice(self) -> None:
        try:
            from lib.agent_messages import event_notify
            event_notify.resolve_permission(self._trace_id)
        except Exception:  # noqa: BLE001 — a stale card beats a crash
            log.error("acp_park_dismiss_failed", trace_id=self._trace_id,
                      exc_info=True)

    @staticmethod
    def _answer(park: AcpPark, decision) -> dict:
        if decision is None:
            post_resolution(park.trace_id, park.tool_use_id, park.tool_name,
                            "cancelled", "regin ACP channel: cancelled")
            return (ELICITATION_CANCELLED if park.protocol == "elicitation"
                    else CANCELLED)
        if park.protocol == "elicitation":
            post_resolution(park.trace_id, park.tool_use_id, park.tool_name,
                            "allow", decision["label"])
            return {"action": "accept", "content": decision["content"]}
        if park.kind == "question":
            post_resolution(park.trace_id, park.tool_use_id, park.tool_name,
                            "allow", decision["label"])
            return {"outcome": {"outcome": "selected",
                                "optionId": decision["optionId"]}}
        from lib.agent_sdk import policy
        behavior, detail = policy.decision_outcome(decision)
        post_resolution(park.trace_id, park.tool_use_id, park.tool_name,
                        behavior, detail)
        return selected_outcome(park.options, behavior)
