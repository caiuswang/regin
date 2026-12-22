"""Agent bridge — HTTP surface (human/system → live claude session).

Three routes for the inverse of the `send_to_user` inbox: push a steering
message into a running session's tmux pane (`POST`), and read the reachable
sessions / delivered messages back (`GET`). See `docs/agent-bridge-design.md`
(*Architecture*, *Security model*, *Slice 4*). The Mod channel adds two held
streams under the same token: `listen` (prompts) and `hold` (one permission
request awaiting a web decision).

Auth is the `require_bridge_token` decorator ALONE: these endpoints join the
app's PUBLIC_API_ENDPOINTS allowlist (the JWT gate returns without auth for
them), so this bearer check — a constant-time compare against
`settings.agent_bridge.token`, a credential separate from the web-UI JWT — is
the sole guard. It fails closed: a disabled bridge 404s, and any missing /
mismatched / (crucially) unconfigured token 401s. Both GETs are guarded too;
the inbox exposes steering bodies.

One deliberate exception: `api_session_bridge_send` (the /live composer's
proxy) is NOT bridge-token-guarded and NOT in PUBLIC_API_ENDPOINTS — its
auth is the app-wide JWT gate plus `require_editor` (keystroke injection
into a live agent terminal outranks every editor-gated mutation, so viewer
JWTs are refused). It calls the same delivery layer in-process, so the
bridge bearer token never reaches the browser; that token remains the
credential for headless/external callers only.

The VIEW orchestrates record → deliver → mark; the store never calls delivery
(avoids the store→delivery import cycle).
"""

from __future__ import annotations

import base64
import binascii
import hmac
import re
from functools import wraps

from flask import Blueprint, Response, request, jsonify

from lib.auth import get_current_user, require_editor
from lib.agent_acp import registry as acp_registry
from lib.agent_codex import external_approvals, external_takeover
from lib.agent_codex.approvals import ApprovalResolution, CodexPermissions, TARGET_PREFIX
from lib.providers.codex.app_server import AppServerError
from lib.settings import settings
from lib.agent_bridge import (store, delivery, commands, files, ansi_html,
                              attachments, attach, mod_channel,
                              mod_hold, phase_state, roots)
from lib.agent_acp import registry as acp_registry
from lib.agent_codex import skills as codex_skills
from lib import agent_sdk, live_session
from lib.agent_sdk import registry as sdk_registry
from lib.providers.base import session_agent_type
from lib.providers.registry import canonical_agent_kind
from lib.tasks import message_gate

bridge_bp = Blueprint('bridge', __name__)

# Sender is a short label (a phone name, a system id), never body-length
# free text — bound it hard so a rogue payload can't stuff the inbox row.
_SENDER_MAX = 200
_SENDER_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")


def _clip_sender(sender) -> str | None:
    """Strip control/newline bytes from `sender` and cap at 200 chars.

    None passes through as None (nullable column); anything else is coerced
    to str, cleaned, and clipped so an oversized/binary sender can't bloat or
    corrupt the rendered inbox row."""
    if sender is None:
        return None
    cleaned = _SENDER_CTRL_RE.sub("", str(sender))
    return cleaned[:_SENDER_MAX]


def require_bridge_token(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        cfg = settings.agent_bridge
        if not cfg.enabled:
            return jsonify({"error": "not found"}), 404
        configured = cfg.token or ""
        auth = request.headers.get("Authorization", "")
        presented = auth[7:] if auth.startswith("Bearer ") else ""
        # FAIL CLOSED: reject when no token is configured (an empty
        # compare_digest('', '') is True, so guard both sides explicitly).
        if (not configured or not presented
                or not hmac.compare_digest(presented, configured)):
            return jsonify({"error": "unauthorized"}), 401
        return f(*args, **kwargs)
    return wrapper


def _resolve_trace_id(session_id: str) -> tuple[str, dict | None]:
    """Map the POST `session_id` to a delivery target.

    Returns (trace_id, refusal). For a concrete id the refusal is None.
    For the magic 'latest', resolve the most-recent reachable session; when
    none exists, return ("", {structured refusal}) so the caller records the
    attempt (trace_id="") and returns the structured no-delivery body — not a
    500 and not a blind deliver.
    """
    if session_id != "latest":
        return session_id, None
    latest = store.resolve_latest_trace_id()
    if latest is None:
        return "", {"delivered": False, "detail": "no reachable session"}
    return latest, None


@bridge_bp.route('/api/bridge/messages', methods=['POST'])
@require_bridge_token
def api_bridge_post_message():
    """Enqueue a steering message and attempt delivery; return the outcome."""
    payload = request.get_json(silent=True) or {}
    # Sanitize + cap the STORED body with the same rule delivery types with
    # (no ANSI/control bytes, line breaks kept, capped at max_text_len) so the
    # inbox row is bounded and safe to render — not just the typed copy.
    # Coerce non-string text to empty (a JSON number/list would raise inside
    # sanitize_body's re.sub → 500); it then fails the "text required" check.
    raw_text = payload.get("text")
    text = delivery.sanitize_body(raw_text if isinstance(raw_text, str) else "")
    session_id = payload.get("session_id")
    if not text:
        return jsonify({"error": "text required"}), 400
    if not isinstance(session_id, str) or not session_id:
        return jsonify({"error": "session_id required"}), 400
    sender = _clip_sender(payload.get("sender"))
    trace_id, refusal = _resolve_trace_id(session_id)
    row_id, sealed = message_gate.record_tmux_send(trace_id, text, sender)
    if sealed is not None:
        return jsonify(message_gate.refused_send(row_id, sealed, trace_id))
    if refusal is not None:
        store.mark_delivered(row_id, False, refusal["detail"])
        return jsonify({**refusal, "id": row_id})
    # A slash-command body must be typed as a command: sent as a message, the
    # autocomplete menu swallows the Enter and the send acks "delivered" while
    # the command never runs. The sender asked for execution, so as_command's
    # composer reset (which discards a human's terminal draft) is the same
    # trade the graceful-close path already makes.
    result = delivery.deliver(trace_id, text,
                              as_command=delivery.is_slash_command(text))
    store.mark_delivered(row_id, result.delivered, result.detail)
    return jsonify({"delivered": result.delivered,
                    "detail": result.detail, "id": row_id})


# A prompt handed to a typed channel is a message, not keystrokes, so it keeps
# its newlines — but it is still bounded, like the launch route's.
_SDK_PROMPT_MAX = 8000


def _sdk_prompt_text(raw) -> str:
    """The prompt as the agent should receive it.

    The tmux sanitizers cap at `max_text_len`, sized for what a composer can
    take; a queue has no such ceiling and gets its own, larger one. Control
    bytes still go, and line structure is kept — the multi-line prompts (a
    stack trace, a diff) this path exists to carry are the whole point.
    """
    text = raw if isinstance(raw, str) else ""
    cleaned = "".join(c for c in text if c in "\n\t" or c >= " ")
    return cleaned.strip()[:_SDK_PROMPT_MAX]


def _is_codex(trace_id: str) -> bool:
    return canonical_agent_kind(session_agent_type(trace_id)) == "codex"


def _codex_skill_context(trace_id: str) -> dict:
    if not _is_codex(trace_id):
        raise codex_skills.SkillError("Codex skills are unavailable for this session")
    handle = acp_registry.get(trace_id)
    if handle is not None and hasattr(handle, "skill_catalog_context"):
        return handle.skill_catalog_context()
    return {"cwd": roots.session_dir(trace_id)}


def _sdk_deliver(trace_id: str, text: str, row_id: int, selection=None) -> tuple[bool, str]:
    """Carry out what `text` asks of a session regin drives over the SDK.

    A slash command is not automatically a prompt here. This tier has no TUI,
    so the CLI runs only the commands its own catalog offers and answers the
    rest with a synthetic refusal the operator never sees — the composer flashed
    "delivered" while `/exit` did nothing at all. So a quit verb is routed to
    the control that really ends the run, a command the catalog does not list is
    refused in the composer where the operator is looking, and everything else
    is queued exactly as before.
    """
    route, name = commands.route_for_sdk(trace_id, text) if selection is None else (None, None)
    if route == commands.STOP:
        stopped, detail = agent_sdk.stop_run(trace_id)
        return stopped, detail if stopped else f"/{name} refused: {detail}"
    if route == commands.UNSUPPORTED:
        return False, (f"/{name} is not available in this session — it is a "
                       "terminal-only command and regin drives this agent "
                       "over the SDK")
    if not _is_codex(trace_id):
        if selection is not None:
            return False, "Codex skills are unavailable for this session"
        return agent_sdk.submit_prompt(trace_id, text,
                                       attachments.for_sdk(trace_id, text), row_id)
    try:
        skill = (codex_skills.bind(text=text, selection=selection,
                                  **_codex_skill_context(trace_id))
                 if selection is not None else None)
        pictures = attachments.for_codex(trace_id, text)
    except ValueError as exc:
        return False, str(exc)
    skill_kwargs = {"skill": skill} if skill else {}
    delivered, detail = agent_sdk.submit_prompt(trace_id, text, pictures, row_id, **skill_kwargs)
    if not delivered:
        attachments.release_codex_refusal(trace_id, text, pictures)
    return delivered, detail


def _sdk_send(trace_id: str, raw_text, body: str, sender: str | None, selection=None):
    """Steer a session regin owns by queuing the prompt on its input queue.

    No keystrokes and no pane: the runner picks it up when the turn in flight
    ends. `body` is the sanitized single-line form recorded in the steering
    inbox, so the audit trail reads the same whichever transport carried the
    message, while the agent gets the prompt intact.
    """
    row_id = store.record_bridge_message(trace_id, body, sender)
    attempt = message_gate.task_attempt(sdk_registry.owning_run(trace_id))
    if attempt is not None and attempt["sealed"]:
        return _refused(row_id, attempt, trace_id)
    text = _sdk_prompt_text(raw_text)
    delivered, detail = _sdk_deliver(trace_id, text, row_id, selection)
    if detail == sdk_registry.SEALED_DETAIL and attempt is not None:
        return _refused(row_id, attempt, trace_id)
    store.mark_delivered(row_id, delivered, detail)
    return jsonify({"delivered": delivered, "detail": detail, "id": row_id})


def _refused(row_id: int, attempt: dict, trace_id: str):
    """A send to a task run whose report sealed it: the row is closed as
    refused and the composer is told which task to comment on instead."""
    store.mark_delivered(row_id, False, sdk_registry.SEALED_DETAIL)
    return jsonify(message_gate.refused_send(row_id, attempt, trace_id))


def _with_image_paths(trace_id: str, text: str) -> str:
    """`text` with an `@path` prepended for each image it marks, or unchanged.

    Failing to attach must not cost the operator the sentence they typed, so
    any failure — an unwritable directory, a database error — degrades to
    delivering the text alone: the prompt still lands, without the picture,
    which is recoverable. A 500 on send is not, and the draft would be gone.
    """
    from lib.activity_log import get_activity_logger
    try:
        return attachments.for_tmux(trace_id, text)
    except Exception:  # noqa: BLE001 — the sentence must outlive the picture
        get_activity_logger("agent_bridge").error(
            "bridge_attachment_materialize_failed", trace_id=trace_id,
            exc_info=True)
        return text


@bridge_bp.route('/api/sessions/<trace_id>/bridge-send', methods=['POST'])
@require_editor
def api_session_bridge_send(trace_id):
    """Web-JWT-authed proxy for the /live card's composer (editor+ only).

    Same record → deliver → mark orchestration as the bridge POST, called
    in-process (never an HTTP hop carrying the bridge token). Auth is the
    app-wide JWT gate plus `require_editor` — steering a live agent
    terminal outranks every editor-gated mutation, so viewers get 403.
    Deliberately absent from both PUBLIC_API_ENDPOINTS and the
    bridge-token decorator. A disabled bridge is a clean structured
    refusal, not a 404: the composer surfaces `detail` verbatim.

    A session regin launched itself is steered over its typed channel instead
    (`lib/agent_sdk`) — checked first, and deliberately not gated on
    `agent_bridge.enabled`, on the same reasoning as `bridge-answer`: that flag
    authorizes keystroke injection into a terminal, which queuing a prompt for
    a process regin owns never performs.

    A `/clear`ed tmux session is steered through to the conversation that
    replaced it in its pane (`store.clear_successor`), and the response names
    that id as `trace_id` so the composer's page can follow the send. The
    redirect lives HERE and not in `deliver()` on purpose: it is only ever
    right for a prompt. `bridge-interrupt`, `bridge-key` and `shutdown` keep
    refusing a displaced id, because a control keystroke aimed at a session
    that is already over is aimed at nothing — and delivering it anyway is how
    a stale card's `/exit` once ended someone else's running session.

    A slash-command BODY is held to that same rule even though it arrives
    through this route: `/exit` and `/clear` typed on a dead page would
    otherwise be carried forward and executed against the live successor, which
    is that same hazard wearing a prompt's clothes. Commands go to the id the
    operator was looking at and meet the ordinary guards there.

    `is_slash_command` anchors at the first character, which is only sound
    here because it reads the SANITIZED body: `sanitize_body` has already
    stripped the leading whitespace that would otherwise let `" /exit"` past
    the test as a prompt. Keep that ordering.
    """
    owned = agent_sdk.is_sdk_owned(trace_id)
    if not owned and not settings.agent_bridge.enabled:
        return jsonify({"delivered": False, "detail": "bridge disabled"})
    payload = request.get_json(silent=True) or {}
    raw_text = payload.get("text")
    text = delivery.sanitize_body(raw_text if isinstance(raw_text, str) else "")
    if not text:
        return jsonify({"error": "text required"}), 400
    user = get_current_user()
    sender = _clip_sender(f"web:{user['username']}" if user else "web")
    if owned:
        return _sdk_send(trace_id, raw_text, text, sender, payload.get("skill"))
    if payload.get("skill") is not None:
        return jsonify({"delivered": False, "detail": "This session cannot receive Codex skill selections"})
    as_command = delivery.is_slash_command(text)
    target = trace_id if as_command else (store.clear_successor(trace_id)
                                          or trace_id)
    # The inbox row and its /live chip belong to the session that will answer
    # the prompt, which is the page the operator is about to be on.
    row_id, sealed = message_gate.record_tmux_send(target, text, sender)
    if sealed is not None:
        return jsonify(message_gate.refused_send(row_id, sealed, target))
    # Keystrokes cannot carry an image, so each staged one is written to the
    # host and named by path. The `[Image #N]` markers stay in the text
    # alongside those paths: the path is what the agent opens, the marker is
    # what binds the stored bytes to this prompt's span for the trace UI.
    # Staged under the id the composer uploaded them against — the page's, not
    # the successor's.
    text = _with_image_paths(trace_id, text)
    # Same slash-command routing as the bridge POST — see the comment there.
    result = delivery.deliver(target, text, as_command=as_command)
    store.mark_delivered(row_id, result.delivered, result.detail)
    return jsonify({"delivered": result.delivered, "detail": result.detail,
                    "id": row_id, "trace_id": target})


@bridge_bp.route('/api/sessions/<trace_id>/bridge-key', methods=['POST'])
@require_editor
def api_session_bridge_key(trace_id):
    """Inject an allowlisted control key (currently Escape) into the /live
    card's session — the composer's recovery affordance for a harness overlay
    that has swallowed typed input. Same JWT + `require_editor` gate as
    `bridge-send`; a keystroke into a live agent terminal outranks every
    editor-gated mutation, so viewers get 403. Not recorded in the steering
    inbox (a control keystroke is not a message); audited in the delivery log.
    A disabled bridge is a clean structured refusal, not a 404.
    """
    if not settings.agent_bridge.enabled:
        return jsonify({"delivered": False, "detail": "bridge disabled"})
    payload = request.get_json(silent=True) or {}
    key = payload.get("key")
    if not isinstance(key, str) or not key:
        return jsonify({"error": "key required"}), 400
    result = delivery.deliver_key(trace_id, key)
    return jsonify({"delivered": result.delivered, "detail": result.detail})


@bridge_bp.route('/api/sessions/<trace_id>/bridge-interrupt', methods=['POST'])
@require_editor
def api_session_bridge_interrupt(trace_id):
    """Cancel the turn in flight. The session stays open for the next prompt.

    Session-scoped rather than a second control on `/api/agent-runs`, because
    both tiers can do this and the operator pressing it is not thinking about
    which one they are on: a session regin owns is interrupted over its typed
    channel, and one it merely traces gets the Escape a human would press in
    that pane. The SDK branch is deliberately not gated on
    `agent_bridge.enabled`, on the same reasoning as `bridge-send` — that flag
    authorizes keystroke injection into a terminal, which a control message to
    a process regin owns never performs.

    Ending the session is a separate, explicit act (`/api/agent-runs/<id>/stop`).
    Not recorded in the steering inbox — a cancellation is not a message — and
    the tmux branch spends a `rate_limit_per_minute` token like any keystroke.
    """
    if agent_sdk.is_sdk_owned(trace_id):
        delivered, detail = agent_sdk.interrupt_run(trace_id)
        return jsonify({"delivered": delivered, "detail": detail})
    if not settings.agent_bridge.enabled:
        return jsonify({"delivered": False, "detail": "bridge disabled"})
    result = delivery.deliver_key(trace_id, "Escape")
    return jsonify({"delivered": result.delivered, "detail": result.detail})


@bridge_bp.route('/api/sessions/<trace_id>/bridge-send-now', methods=['POST'])
@require_editor
def api_session_bridge_send_now(trace_id):
    """Run the queued prompts now: abort the turn in flight, and Claude Code
    takes the next one off its own queue.

    Only over the session's Mod listener (`delivery.send_now`). Without one
    this is a 409 rather than `bridge-interrupt`'s Escape, which pulls the
    queue back into the composer instead of running it.
    """
    result = delivery.send_now(trace_id)
    body = {"delivered": result.delivered, "detail": result.detail}
    if not result.delivered:
        return jsonify(body), 409
    return jsonify({**body, "channel": "mod"})


@bridge_bp.route('/api/sessions/<trace_id>/attach', methods=['POST'])
@require_editor
def api_session_attach(trace_id):
    """Take a conversation the CLI holds off-pane onto a pane regin owns.

    On demand, never on sight: the alternative is holding a `claude attach`
    client and a tmux pane open for every background session the machine has,
    forever, on the chance someone opens its page. This is the operator saying
    they want to type into this one.

    Gated like every other steering surface, because that is what it buys —
    the pane it creates is one `bridge-send` will type into. The session keeps
    running either way; `attach` is a PTY client, so nothing here starts,
    stops, or moves the conversation.
    """
    result = attach.take_over(trace_id)
    return jsonify({"attached": result.attached, "detail": result.detail,
                    "pane_id": result.pane_id})


@bridge_bp.route('/api/sessions/<trace_id>/attach', methods=['DELETE'])
@require_editor
def api_session_detach(trace_id):
    """Give the pane back. The conversation keeps running without it."""
    return jsonify({"released": attach.release(trace_id)})


@bridge_bp.route('/api/sessions/<trace_id>/live-state', methods=['GET'])
@require_editor
def api_session_live_state(trace_id):
    """Which tier — if any — can still end this session.

    Also whether a Mod listener holds the session (`mod_listener`), which is
    what makes "send now" possible. Read-only, and the wording behind the
    trace list's Close/Delete confirmations: settling a row says nothing to the process behind it, so
    the operator is owed the fact that one is still running and that regin
    can stop it first. Editor-gated with the rest of this blueprint even
    though it injects nothing — the answer names a reachable terminal.
    """
    enabled = settings.agent_bridge.enabled
    return jsonify({**live_session.manageability(trace_id),
                    "mod_listener": (enabled
                                     and mod_channel.has_listener(trace_id)),
                    "mod_held": ([{"tool_use_id": tu}
                                  for tu in mod_hold.held_ids(trace_id)]
                                 if enabled else [])})


@bridge_bp.route('/api/sessions/<trace_id>/shutdown', methods=['POST'])
@require_editor
def api_session_shutdown(trace_id):
    """End the live process behind this session, by whichever tier owns it.

    Separate from `/api/sessions/<id>/close` and the delete routes on
    purpose: those are trace-store writes any editor may make, whereas this
    one terminates a running agent — for the tmux tier by typing into a real
    terminal — which is the surface `require_editor` exists to gate. The
    caller runs this first and settles the row afterwards regardless, so a
    refusal here never strands a session in the list.

    Ending is a distinct act from cancelling the turn in flight
    (`bridge-interrupt`), which deliberately leaves the session open.
    """
    return jsonify(live_session.graceful_close(trace_id))


def _parse_answer(payload: dict):
    """(option_index, text, chat, body) from an answer payload, or (None, ...)
    when `option_index` is missing/invalid. `text` is the sanitized free-form
    answer (None when absent); `chat` selects the "Chat about this" entry (menu
    dismiss + optional composer message); `body` is the human-readable line
    recorded in the inbox (the label, else the text, else the option ordinal)."""
    option_index = payload.get("option_index")
    if not isinstance(option_index, int) or option_index < 0:
        return None, None, None, None
    raw_text = payload.get("text")
    text = (delivery.sanitize_text(raw_text)
            if isinstance(raw_text, str) and raw_text.strip() else None)
    raw_label = payload.get("label")
    label = delivery.sanitize_text(raw_label) if isinstance(raw_label, str) else ""
    chat = payload.get("chat") is True
    return option_index, text, chat, (text or label or f"option {option_index + 1}")


def _answer_body_part(a) -> str:
    """One multi-answer item → its sanitized inbox label (falls back to the
    option ordinal)."""
    if not isinstance(a, dict):
        return "option"
    raw = a.get("label") or a.get("text") or ""
    clean = delivery.sanitize_text(raw) if isinstance(raw, str) else ""
    if clean:
        return clean
    oi = a.get("option_index")
    return f"option {oi + 1}" if isinstance(oi, int) and oi >= 0 else "option"


def _answers_body(answers: list) -> str:
    """Human-readable inbox line summarizing a multi-question submission."""
    return " · ".join(_answer_body_part(a) for a in answers) or "answers"


def _payload_answers(payload: dict) -> list | None:
    """The ordered per-question answer list, whichever shape the sheet sent.

    A single-question ask posts flat `option_index`/`text`/`label`; a
    multi-question ask posts an `answers` array. Both mean the same thing to a
    typed channel, which fills one map keyed by question.
    """
    if isinstance(payload.get("answers"), list):
        return payload["answers"]
    if isinstance(payload.get("option_index"), int):
        return [payload]
    return None


def _target(payload: dict) -> dict:
    """The `tool_use_id` naming which parked call to resolve, as kwargs.

    Omitted entirely when the client sends none — a session can hold several
    parked calls, and an unnamed resolve takes the oldest of its kind, which is
    what every caller predating multiple parks expects.
    """
    tool_use_id = payload.get("tool_use_id")
    if isinstance(tool_use_id, str) and tool_use_id:
        return {"tool_use_id": tool_use_id}
    return {}


def _sdk_answer(trace_id: str, payload: dict, sender: str | None):
    """Answer a session regin owns by handing the tool its input back.

    No keystrokes and no widget: the parked `can_use_tool` call is resolved with
    the operator's choices, so the CLI runs `AskUserQuestion` with `answers`
    already filled in. Recorded in the steering inbox exactly like the tmux
    path, so the audit trail doesn't depend on which transport was used.
    """
    answers = _payload_answers(payload)
    if answers is None:
        return jsonify({"error": "option_index required"}), 400
    target = _target(payload)
    codex = (target.get("tool_use_id", "").startswith(TARGET_PREFIX)
             or isinstance(getattr(acp_registry.get(trace_id), "permissions", None), CodexPermissions))
    body = "Codex question response" if codex else _answers_body(answers)
    row_id = store.record_bridge_message(trace_id, body, sender, kind="answer")
    delivered, detail = agent_sdk.resolve_ask(trace_id, answers, **target)
    store.mark_delivered(row_id, delivered, detail)
    return jsonify({"delivered": delivered, "detail": detail, "id": row_id})


@bridge_bp.route('/api/sessions/<trace_id>/bridge-answer', methods=['POST'])
@require_editor
def api_session_bridge_answer(trace_id):
    """Answer a pending AskUserQuestion in the /live card's session by driving
    its select TUI (editor+ only). A single-question ask takes `option_index`
    (0-based) to pick a listed option; an optional `text` selects the appended
    "Type something." entry and types a free-form answer; `chat=true` targets the
    "Chat about this" entry (menu dismiss + optional composer message). A
    MULTI-question ask sends an ordered `answers` array (`{option_index, text?,
    label?, confirm_text?}`) that `deliver_answers` walks tab-by-tab and submits.
    Same JWT + `require_editor` gate as `bridge-send` — driving a live agent
    terminal outranks every editor-gated mutation, so viewers get 403. The
    human-readable answer is recorded in the steering inbox for audit, mirroring
    `bridge-send`. A disabled bridge is a clean structured refusal.

    A session regin launched itself is answered over its typed channel instead
    (`lib/agent_sdk`) — checked first, and deliberately not gated on
    `agent_bridge.enabled`: that flag authorizes keystroke injection into a
    terminal, which a typed answer to a process regin owns never performs.
    """
    payload = request.get_json(silent=True) or {}
    user = get_current_user()
    sender = _clip_sender(f"web:{user['username']}" if user else "web")
    if (agent_sdk.is_sdk_owned(trace_id)
            or _target(payload).get("tool_use_id", "").startswith(TARGET_PREFIX)):
        return _sdk_answer(trace_id, payload, sender)
    if not settings.agent_bridge.enabled:
        return jsonify({"delivered": False, "detail": "bridge disabled"})
    if isinstance(payload.get("answers"), list):
        answers = payload["answers"]
        row_id = store.record_bridge_message(trace_id, _answers_body(answers),
                                             sender, kind="answer")
        result = delivery.deliver_answers(trace_id, answers)
        store.mark_delivered(row_id, result.delivered, result.detail)
        return jsonify({"delivered": result.delivered,
                        "detail": result.detail, "id": row_id})
    option_index, text, chat, body = _parse_answer(payload)
    if option_index is None:
        return jsonify({"error": "option_index required"}), 400
    row_id = store.record_bridge_message(trace_id, body, sender, kind="answer")
    result = delivery.deliver_answer(trace_id, option_index, text, expect_chat=chat)
    store.mark_delivered(row_id, result.delivered, result.detail)
    return jsonify({"delivered": result.delivered,
                    "detail": result.detail, "id": row_id})


# A denial reason is a sentence for the agent, not a payload; the runner caps
# it again before it reaches the tool.
_DECISION_REASON_MAX = 500


def _parse_decision(payload: dict):
    """(behavior, reason) from a decision payload, or None when `behavior` is
    neither allow nor deny. The reason is sanitized like every other body that
    lands in the steering inbox."""
    behavior = payload.get("behavior")
    if behavior not in ("allow", "deny"):
        return None
    raw = payload.get("reason")
    reason = (delivery.sanitize_text(raw) if isinstance(raw, str) else "")
    return behavior, reason[:_DECISION_REASON_MAX]


def _decision_body(behavior: str, reason: str) -> str:
    verb = "allowed" if behavior == "allow" else "denied"
    return f"{verb} the pending request" + (f" — {reason}" if reason else "")


def _bridge_tier_decide(trace_id: str, payload: dict, sender: str | None):
    """Decide a tmux-observed permission/plan request by driving the pane's
    select-TUI, keyed on `option_index` (0-based, the position the operator
    was shown — whichever source supplied it: the span's hook-captured
    `options` for a structured request, or a fresh `bridge-menu` read for
    one that carries none). `live=true` selects the live-parse path
    (`delivery.deliver_live_menu_decision`), which re-reads the pane and
    refuses rather than acts on stale client state; omitted/false uses the
    structured path (`delivery.deliver_decision_option`). Same clean
    structured refusal as the SDK path for a disabled bridge.

    For the live path, `label` (the option text the operator actually saw
    and tapped at the earlier `bridge-menu` read) is also passed through as
    `expect_label`: the dialog on screen may have resolved and been replaced
    by a different one between that GET and this POST, and a fresh parse
    with enough rows would otherwise pass a bare range check and drive Enter
    into the wrong dialog. `deliver_live_menu_decision` refuses on a
    mismatch instead. Not needed for the structured path — those options
    come from the span's own persisted attrs, not a live re-read.
    """
    if not settings.agent_bridge.enabled:
        return jsonify({"delivered": False, "detail": "bridge disabled"})
    from lib.providers.base import session_agent_type

    if session_agent_type(trace_id) == "codex":
        return jsonify({"delivered": False, "detail": "请在原 Codex 终端处理此请求。"}), 409
    option_index = payload.get("option_index")
    if not isinstance(option_index, int) or option_index < 0:
        return jsonify({"error": "option_index required"}), 400
    raw_label = payload.get("label")
    label = delivery.sanitize_text(raw_label) if isinstance(raw_label, str) else ""
    body = f"selected {label or f'option {option_index + 1}'}"
    row_id = store.record_bridge_message(trace_id, body, sender,
                                         kind="decision")
    if payload.get("live") is True:
        result = delivery.deliver_live_menu_decision(
            trace_id, option_index, expect_label=label or None)
    else:
        result = delivery.deliver_decision_option(trace_id, option_index)
    store.mark_delivered(row_id, result.delivered, result.detail)
    return jsonify({"delivered": result.delivered, "detail": result.detail,
                    "id": row_id})


def _held_decide(trace_id: str, payload: dict, sender: str | None):
    """Decide a permission request the session's regin-permit mod is holding,
    by writing `{behavior, reason}` into its hold stream — or None when no held
    request matches, which leaves the tmux path exactly as it was.

    Off with the bridge: a held stream opened before the kill switch was thrown
    is not a reason to keep steering the session.
    """
    if not settings.agent_bridge.enabled:
        return None
    named = _target(payload).get("tool_use_id")
    hit = mod_hold.match(trace_id, named)
    if hit.ambiguous:
        return jsonify({"delivered": False,
                        "error": "ambiguous held request"}), 409
    if hit.tool_use_id is None:
        return None
    parsed = _parse_decision(payload)
    if parsed is None:
        return jsonify({"error": "behavior must be allow or deny"}), 400
    behavior, reason = parsed
    # Ended since the match: the mod has fallen back to the native dialog,
    # which only the tmux path can answer.
    if not mod_hold.resolve(trace_id, hit.tool_use_id, behavior, reason):
        return None
    detail = "decided over the held stream"
    row_id = store.record_bridge_message(
        trace_id, _decision_body(behavior, reason), sender, kind="decision")
    store.mark_delivered(row_id, True, detail)
    return jsonify({"delivered": True, "detail": detail, "id": row_id,
                    "channel": "mod"})


def _codex_decide(trace_id: str, target: str, payload: dict, sender: str | None):
    parsed = _parse_decision(payload)
    if parsed is None:
        return jsonify({"error": "behavior must be allow or deny"}), 400
    behavior, reason = parsed
    verb = "批准" if behavior == "allow" else "拒绝"
    body = f"{verb} Codex 审批请求 {target}" + (f"（{reason}）" if reason else "")
    row_id = store.record_bridge_message(trace_id, body, sender, kind="decision")
    handle = acp_registry.get(trace_id)
    permissions = getattr(handle, "permissions", None)
    if isinstance(permissions, CodexPermissions):
        result = permissions.resolve_approval(target, behavior)
    else:
        result = ApprovalResolution(False, "该审批请求已失效或不属于此会话。", True)
    store.mark_delivered(row_id, result.delivered, result.detail, path="codex")
    return jsonify({"delivered": result.delivered, "detail": result.detail,
                    "request_closed": result.request_closed, "id": row_id})


@bridge_bp.route('/api/sessions/<trace_id>/external-codex-approval', methods=['POST'])
@require_editor
def api_external_codex_approval(trace_id):
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or payload.get("decision") not in external_approvals.DECISIONS:
        return jsonify({"delivered": False, "detail": "该请求只支持一次允许或取消。"}), 400
    result = external_approvals.decide(trace_id, payload.get("target"), payload["decision"])
    return jsonify({"delivered": result.delivered, "detail": result.detail,
                    "request_closed": result.request_closed}), 200 if result.delivered else 409


@bridge_bp.route('/api/sessions/<trace_id>/external-codex-takeover', methods=['GET'])
@require_editor
def api_external_codex_takeover_status(trace_id):
    return jsonify(external_takeover.status(trace_id, get_current_user()["id"]))


@bridge_bp.route('/api/sessions/<trace_id>/external-codex-takeover/prepare', methods=['POST'])
@require_editor
def api_external_codex_takeover_prepare(trace_id):
    try:
        return jsonify(ticket=external_takeover.prepare(trace_id, get_current_user()["id"]))
    except external_takeover.TakeoverError as exc:
        return jsonify(error=str(exc)), 409


@bridge_bp.route('/api/sessions/<trace_id>/external-codex-takeover', methods=['POST'])
@require_editor
def api_external_codex_takeover_confirm(trace_id):
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or payload.get("confirmed") is not True:
        return jsonify(error="请明确确认接管并提交新回合。"), 400
    ticket, prompt = payload.get("ticket"), _takeover_prompt(payload)
    if not isinstance(ticket, str) or not prompt:
        return jsonify(error="缺少接管凭据或续跑提示。"), 400
    try:
        generation = external_takeover.confirm(trace_id, get_current_user()["id"], ticket, prompt)
    except external_takeover.TakeoverError as exc:
        return jsonify(error=str(exc)), 409
    except AppServerError:
        return jsonify(error="Codex 未能恢复该线程并启动新回合。"), 409
    return jsonify(generation=generation)


def _takeover_prompt(payload: dict) -> str:
    text = payload.get("prompt")
    return delivery.sanitize_body(text) if isinstance(text, str) else ""


@bridge_bp.route('/api/sessions/<trace_id>/external-codex-takeover/turn', methods=['POST'])
@require_editor
def api_external_codex_takeover_turn(trace_id):
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or not (prompt := _takeover_prompt(payload)):
        return jsonify(error="请输入续跑提示。"), 400
    owner = external_approvals.owner_for(trace_id)
    if owner is None or owner.generation != payload.get("generation"):
        return jsonify(error="Codex 接管连接已失效。"), 409
    try:
        owner.start_turn(prompt)
    except AppServerError:
        return jsonify(error="Codex 未能启动新回合。"), 409
    return jsonify(generation=owner.generation)


@bridge_bp.route('/api/sessions/<trace_id>/external-codex-takeover', methods=['DELETE'])
@require_editor
def api_external_codex_takeover_release(trace_id):
    payload = request.get_json(silent=True)
    owner = external_approvals.owner_for(trace_id)
    if owner is None or not isinstance(payload, dict) or owner.generation != payload.get("generation"):
        return jsonify(error="Codex 接管连接已失效。"), 409
    owner.close()
    return jsonify(released=True)


@bridge_bp.route('/api/sessions/<trace_id>/bridge-decide', methods=['POST'])
@require_editor
def api_session_bridge_decide(trace_id):
    """Allow, deny, or pick an option for a pending permission/plan request
    (editor+ only) — regin-owned and tmux-observed sessions both resolve
    here, over two different channels.

    A regin-owned session's `can_use_tool` holds the call open, so a typed
    `{behavior, reason}` resolves it directly (`agent_sdk.resolve_permission`).
    A tmux-observed session has no such channel — deciding means driving
    whatever widget is on screen with keystrokes — so it takes `option_index`
    instead and goes through `_bridge_tier_decide`, which drives the pane's
    select-TUI using either the request's hook-captured options or (when it
    carried none — `ExitPlanMode` today) a fresh, re-validated read of the
    real screen; it never blindly assumes a layout.

    Same JWT + `require_editor` gate either way, and the decision is recorded
    in the steering inbox like every sibling route, so the audit trail reads
    the same whichever transport steered the session.

    `tool_use_id` names which parked call this decides — a session gating
    tools holds one park per call in a multi-call assistant message, and the
    card the operator tapped is not necessarily the oldest. On a tmux-observed
    session it also picks the request its regin-permit mod holds
    (`_held_decide`); with none held the tmux path runs unchanged.
    """
    payload = request.get_json(silent=True) or {}
    user = get_current_user()
    sender = _clip_sender(f"web:{user['username']}" if user else "web")
    target = _target(payload).get("tool_use_id", "")
    if target.startswith(TARGET_PREFIX):
        return _codex_decide(trace_id, target, payload, sender)
    if not agent_sdk.is_sdk_owned(trace_id):
        held = _held_decide(trace_id, payload, sender)
        if held is not None:
            return held
        return _bridge_tier_decide(trace_id, payload, sender)
    parsed = _parse_decision(payload)
    if parsed is None:
        return jsonify({"error": "behavior must be allow or deny"}), 400
    behavior, reason = parsed
    row_id = store.record_bridge_message(
        trace_id, _decision_body(behavior, reason), sender, kind="decision")
    delivered, detail = agent_sdk.resolve_permission(
        trace_id, {"behavior": behavior, "reason": reason}, **_target(payload))
    store.mark_delivered(row_id, delivered, detail)
    return jsonify({"delivered": delivered, "detail": detail, "id": row_id})


@bridge_bp.route('/api/sessions/<trace_id>/bridge-menu', methods=['GET'])
@require_editor
def api_session_bridge_menu(trace_id):
    """Live-parsed numbered select menu on `trace_id`'s reachable pane right
    now (editor+ only, read-only) — the tmux-tier decide UI's option list
    for a permission/plan request whose span carries no usable structured
    `options` (today: `ExitPlanMode` — Claude Code's `PermissionRequest`
    hook never sends `permission_suggestions` for plan approval, verified
    against a live pane; see `lib/agent_bridge/menu_parse.py`).

    `parsed: false` means the capture could not be trusted right now (stale,
    mid-reflow, no live cursor, or nothing reachable) — the UI must fall
    back to "resolve it in the terminal", never a guess. Never types or
    sends Enter, same as `bridge-screen`.
    """
    menu, detail = delivery.read_live_menu(trace_id)
    if menu is None:
        return jsonify({"parsed": False, "detail": detail})
    return jsonify({"parsed": True, "options": menu.options,
                    "cursor_index": menu.cursor_index, "detail": detail})


def _catalog_allowed(trace_id: str) -> bool:
    """May the read-only `/` and `@` catalogs be answered for this session?"""
    return (settings.agent_bridge.enabled
            or agent_sdk.is_sdk_owned(trace_id))


@bridge_bp.route('/api/sessions/<trace_id>/bridge-commands', methods=['GET'])
@require_editor
def api_session_bridge_commands(trace_id):
    """The /live composer's `/`-autocomplete accept list (editor+ only).

    The slash commands + skills the target session would accept, enumerated
    in its own cwd (a registered pane's, or an SDK run's). Same JWT +
    `require_editor` gate as `bridge-send`;
    read-only and fail-closed — any error collapses to `{"commands": []}` so
    the composer just shows no menu, never an error. A disabled bridge is the
    same clean structured refusal the sibling routes return — except for a
    session regin owns, on the same reasoning as `bridge-send`: that flag
    authorizes keystroke injection into someone's terminal, which listing what
    a process regin launched would accept never performs. Gating it there left
    the composer able to steer an owned run but unable to complete a `/`.
    """
    if not _catalog_allowed(trace_id):
        return jsonify({"commands": [], "detail": "bridge disabled"})
    try:
        rows = commands.list_session_commands(trace_id)
    except Exception:  # noqa: BLE001 — read-only convenience list, never 500
        rows = []
    return jsonify({"commands": rows})


@bridge_bp.route('/api/sessions/<trace_id>/bridge-skills', methods=['GET'])
@require_editor
def api_session_bridge_skills(trace_id):
    if not agent_sdk.is_sdk_owned(trace_id):
        return jsonify({"error": "This session cannot receive Codex skill selections"}), 400
    try:
        root, choices = codex_skills.catalog(**_codex_skill_context(trace_id))
    except codex_skills.SkillError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify({"cwd": str(root), "provider": "codex",
                    "skills": [skill.option(root) for skill in choices]})


@bridge_bp.route('/api/sessions/<trace_id>/bridge-files', methods=['GET'])
@require_editor
def api_session_bridge_files(trace_id):
    """The /live composer's `@`-autocomplete path suggestions (editor+ only).

    Files and directories under the target session's own cwd (a registered
    pane's, or an SDK run's), so an `@`-reference typed on the phone names what
    the raw terminal would name. Explicit paths can browse a named directory
    outside that root. Same JWT + `require_editor` gate,
    the same disabled-bridge carve-out for an owned session, and the same
    fail-closed contract as `bridge-commands`: any error, and a session with
    no known cwd, collapse to `{"files": []}` rather than a 500, so the
    composer just shows no menu.
    """
    if not _catalog_allowed(trace_id):
        return jsonify({"files": [], "detail": "bridge disabled"})
    try:
        rows = files.list_session_files(trace_id, request.args.get("q", ""),
                                        request.args.get("limit",
                                                         files.DEFAULT_LIMIT))
    except Exception:  # noqa: BLE001 — read-only convenience list, never 500
        rows = []
    return jsonify({"files": rows})


@bridge_bp.route('/api/sessions/<trace_id>/bridge-attachments', methods=['POST'])
@require_editor
def api_session_bridge_attachment(trace_id):
    """Stage an image a composer pasted, ahead of the prompt it belongs to.

    Editor+ for the same reason `bridge-send` is: these bytes are on their way
    into a live agent's context, and on the tmux tier they also become a file
    on the host. Base64 in JSON rather than multipart because that is what the
    `/api/prompt-images` ingest already takes and what the SPA's api client can
    send without a second transport.

    A refusal here is a 400 with the reason, not a silent drop: the operator is
    watching a thumbnail that needs to either appear or explain itself.
    """
    payload = request.get_json(silent=True) or {}
    raw = payload.get("data_b64")
    if not isinstance(raw, str) or not raw:
        return jsonify({"error": "data_b64 required"}), 400
    try:
        data = base64.b64decode(raw, validate=True)
    except (ValueError, binascii.Error):
        return jsonify({"error": "data_b64 is not valid base64"}), 400
    try:
        staged = attachments.stage(trace_id, data, codex=_is_codex(trace_id))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify(staged)


@bridge_bp.route('/api/sessions/<trace_id>/bridge-screen', methods=['GET'])
@require_editor
def api_session_bridge_screen(trace_id):
    """One-shot raw terminal snapshot for the /live card's terminal-peek
    panel (editor+ only). Read-only: `capture_screen()` reuses the same
    reachability/identity guards as `deliver()` but never types or sends
    Enter. Gated editor+ like every other bridge-* route, not just viewer,
    because a raw screen can show things the parsed trace already redacts
    or never surfaced. Default is a recent PAGE of scrollback (200 lines,
    same idiom as `_await_pane_text`'s capture window) — not just the
    pane's bare current screen, which turned out to cut off too much
    useful recent history. The panel opens scrolled to the BOTTOM of
    whatever comes back (`LiveTerminalSheet.vue`), so the live status line
    is still what you see first; scrolling up reveals the rest. `?lines=N`
    overrides the depth (capped at 2000); a bad/missing value falls back
    to the 200-line default. `html` is `text` run through
    `ansi_html.convert()` so the panel can render it directly with no
    client-side escape parsing.
    """
    try:
        lines = max(1, min(int(request.args.get("lines", 200)), 2000))
    except (TypeError, ValueError):
        lines = 200
    result = delivery.capture_screen(trace_id, lines=lines)
    return jsonify({"ok": result.ok,
                    "html": ansi_html.convert(result.text) if result.ok else "",
                    "detail": result.detail})


@bridge_bp.route('/api/bridge/screen-states', methods=['GET'])
@require_editor
def api_bridge_screen_states():
    """Live busy/idle for every session a claude pane is showing right now,
    plus every run regin launched and owns.

    The session-switcher's status dots. Answering per row would cost two tmux
    subprocesses each; this is one `list-panes` for the whole server plus one
    `capture-pane` per claude pane, and it is keyed by the session id the TUI
    prints in its own footer — so a terminal reused across sessions reports
    under the conversation actually in it, which `bridge_panes` (append-only,
    one row per session that ever held the pane) cannot express.

    Deliberately LEANER than the per-session `live_screen` block: busy, the
    verb and the elapsed clock, and nothing that quotes the screen. A batch
    read sweeps every pane on the machine, including sessions the caller
    never asked about, so it also drops any id regin has no session row for
    rather than reporting on a stranger's terminal. Editor+ like every other
    bridge route.
    """
    try:
        states = delivery.screen_states()
    except Exception:  # noqa: BLE001 - a status sweep must never 500 the list
        from lib.activity_log import get_activity_logger
        get_activity_logger("bridge").error(
            "bridge_screen_states_failed", exc_info=True)
        states = {}
    states.update(_sdk_screen_states())
    known = _known_trace_ids(list(states))
    return jsonify({"states": {
        tid: {"busy": st.busy, "verb": st.verb, "elapsed_sec": st.elapsed_sec}
        for tid, st in states.items() if tid in known
    }})


def _sdk_screen_states() -> dict:
    """The same sweep for the runs regin launched and still owns.

    Outside the tmux read and outside `agent_bridge.enabled`: a run's status
    comes from its runner in this process, not from a pane, so an operator who
    never turned the bridge on would otherwise get a dead dot for the one tier
    regin drives itself. Best-effort like the tmux half — the picker loses a
    dot rather than the list.
    """
    try:
        from lib import agent_sdk
        return agent_sdk.run_live_states()
    except Exception:  # noqa: BLE001 - a status sweep must never 500 the list
        from lib.activity_log import get_activity_logger
        get_activity_logger("agent_sdk").error(
            "sdk_screen_states_failed", exc_info=True)
        return {}


def _known_trace_ids(candidates: list[str]) -> set:
    """Subset of `candidates` that regin has a session row for."""
    if not candidates:
        return set()
    from sqlmodel import select
    from lib.orm import SessionLocal
    from lib.orm.models import Session as SessionModel
    with SessionLocal() as session:
        rows = session.exec(
            select(SessionModel.trace_id)
            .where(SessionModel.trace_id.in_(candidates))
        ).all()
    return set(rows)


@bridge_bp.route('/api/bridge/listen', methods=['GET'])
@require_bridge_token
def api_bridge_listen():
    """Hold an NDJSON stream of the prompts delivered to `?session_id`.

    The session is a Mod-channel target for exactly as long as this response
    is being streamed (`lib/agent_bridge/mod_channel.py`).
    """
    session_id = request.args.get("session_id")
    if not session_id:
        return jsonify({"error": "session_id required"}), 400
    peer = request.environ.get("werkzeug.socket")
    return Response(mod_channel.ndjson_stream(session_id, peer),
                    mimetype="application/x-ndjson")


@bridge_bp.route('/api/bridge/phase', methods=['POST'])
@require_bridge_token
def api_bridge_phase():
    """Feed one main-loop turn event of `session_id` to its phase machine."""
    payload = request.get_json(silent=True) or {}
    session_id = payload.get("session_id")
    event = payload.get("event")
    if not (isinstance(session_id, str) and session_id
            and event in phase_state.EVENTS):
        return jsonify({"error": "session_id and a turn event required"}), 400
    turn_id = payload.get("turn_id")
    reason = payload.get("reason")
    phase = phase_state.record(
        session_id, event,
        turn_id if isinstance(turn_id, str) else None,
        reason if isinstance(reason, str) else None)
    return jsonify({"phase": phase.phase})


@bridge_bp.route('/api/bridge/hold', methods=['GET'])
@require_bridge_token
def api_bridge_hold():
    """Hold `?session_id`'s permission request `?tool_use_id` open as an
    NDJSON stream until the web decides it, the terminal releases it, or the
    stream ends (`lib/agent_bridge/mod_hold.py`)."""
    session_id = request.args.get("session_id")
    tool_use_id = request.args.get("tool_use_id")
    if not session_id or not tool_use_id:
        return jsonify({"error": "session_id and tool_use_id required"}), 400
    if mod_hold.is_held(session_id, tool_use_id):
        return jsonify({"error": "already held"}), 409
    peer = request.environ.get("werkzeug.socket")
    return Response(mod_hold.HoldBody(session_id, tool_use_id, peer),
                    mimetype="application/x-ndjson")


@bridge_bp.route('/api/bridge/release', methods=['POST'])
@require_bridge_token
def api_bridge_release():
    """Hand a held request back to the terminal's native dialog."""
    payload = request.get_json(silent=True) or {}
    session_id = payload.get("session_id")
    tool_use_id = payload.get("tool_use_id")
    if not (isinstance(session_id, str) and session_id
            and isinstance(tool_use_id, str) and tool_use_id):
        return jsonify({"error": "session_id and tool_use_id required"}), 400
    return jsonify({"released": mod_hold.release(session_id, tool_use_id)})


@bridge_bp.route('/api/bridge/sessions', methods=['GET'])
@require_bridge_token
def api_bridge_list_sessions():
    """Live bridge-reachable sessions from the registry."""
    return jsonify(store.list_reachable_sessions())


@bridge_bp.route('/api/bridge/messages', methods=['GET'])
@require_bridge_token
def api_bridge_list_messages():
    """Inbox rows with delivery status; optional ?session_id / ?limit."""
    session_id = request.args.get("session_id")
    try:
        # Floor AND cap: a negative limit is an unlimited SQLite LIMIT (full
        # inbox dump), so clamp into [1, 200]; non-int falls back to 50.
        limit = max(1, min(int(request.args.get("limit", 50)), 200))
    except (TypeError, ValueError):
        limit = 50
    return jsonify(store.list_bridge_messages(session_id, limit))
