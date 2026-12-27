"""Launch a task run through `codex app-server` (feature #197).

The handle is the ACP arm's (`lib.agent_acp.launcher.AcpRunHandle`) — the
same steer queue, seal, close and settle rules, registered in the same
process-local registry so the steer routes, the blocker list and the live
state read a codex run exactly as they read a kimi one. What differs is the
wire:

- the session is a thread (`thread/start`, or `thread/resume` on a
  takeover); its id is the trace id, known before the first turn;
- `turn/start` answers at once with the turn id and the turn ends on the
  `turn/completed` notification, so the pump waits on that notification,
  matched by turn id;
- a steer arriving while a turn is active goes out as `turn/steer` into that
  turn instead of waiting behind it; one that finds no active turn (or loses
  the race with its end) queues for the next `turn/start`;
- approvals use the connection's JSON-RPC request IDs and are settled on
  the wire or by a server lifecycle event.

The child inherits regin's whole environment: codex reads its proxy only
from `HTTP(S)_PROXY`/`ALL_PROXY`, never from config.
"""

from __future__ import annotations

import os
import threading
from concurrent.futures import Future
from datetime import datetime
from pathlib import Path

from lib.activity_log import get_activity_logger
from lib.agent_acp import registry as acp_registry
from lib.agent_acp.launcher import (AcpRunHandle, LaunchRefused, RunOutcome,
                                    _QueuedPrompt, _record_run_started)
from lib.agent_bridge import attachments, child_env
from lib.agent_codex import skills
from lib.notifications import hub
from lib.providers.codex.app_server import AppServer, AppServerError
from lib.settings import settings
from .approval_scope import APPROVAL_TOOL_PAIRS, APPROVAL_TOOLS
from .approvals import CodexPermissions
from .user_input import METHOD as USER_INPUT_METHOD
from .commands import OUTPUT_DELTA, CommandExecutions
from .external_approvals import ELICITATION, _Connection

log = get_activity_logger("agent_codex")

# Unarmed is regin's own run with nobody watching, the tier codebuddy's
# channel uses too.
UNATTENDED_MODE = "bypassPermissions"

_PRESETS = {
    "default": {"approvalPolicy": "on-request", "sandbox": "workspace-write"},
    "acceptEdits": {"approvalPolicy": "on-request", "sandbox": "workspace-write"},
    "plan": {"approvalPolicy": "on-request", "sandbox": "read-only"},
    "auto": {"approvalPolicy": "on-request", "sandbox": "workspace-write",
             "approvalsReviewer": "auto_review"},
    "dontAsk": {"approvalPolicy": "never", "sandbox": "workspace-write"},
    "bypassPermissions": {"approvalPolicy": "never",
                          "sandbox": "danger-full-access"},
}

# Item types that are the conversation, not a call: everything else an
# `item/started` names is a tool the live state shows as running.
_NON_TOOL_ITEMS = {"userMessage", "agentMessage", "reasoning", "plan",
                   "contextCompaction", "enteredReviewMode", "exitedReviewMode"}
_STREAM_ITEMS = {"agentMessage": "agent_message_chunk",
                 "reasoning": "agent_thought_chunk"}

_TURN_OK = "completed"


def thread_params(cwd: str, model: str, permission_mode: str,
                  service_tier: str = "") -> dict:
    """`thread/start` params for the armed tier (spec: permission_mode
    mapping). An unknown tier is refused, never widened to full access."""
    mode = permission_mode or UNATTENDED_MODE
    preset = _PRESETS.get(mode)
    if preset is None:
        raise LaunchRefused(f"codex has no permission preset for {mode!r}")
    params = {"cwd": cwd, **preset}
    if model:
        params["model"] = model
    if service_tier:
        params["serviceTier"] = service_tier
    return params


_TURN_OPTIONS = {"service_tier": "serviceTier", "reasoning_summary": "summary"}


class CodexRunHandle(AcpRunHandle):
    """`AcpRunHandle` over an app-server thread. `_client` is the
    `AppServer`, `_session_id` the thread id."""

    def __init__(self, thread_id: str, server: AppServer, cwd: str,
                 model: str, effort: str = "", *, permission_mode: str = "",
                 service_tier: str | None = None,
                 reasoning_summary: str = "", one_shot: bool = False) -> None:
        super().__init__(thread_id, Future(), server, thread_id,
                         cwd=cwd, model=model, permission_mode=permission_mode)
        self.permissions = CodexPermissions(thread_id, server)
        self.mcp_approvals = _Connection(thread_id, server, tools=APPROVAL_TOOL_PAIRS)
        self._commands = CommandExecutions(thread_id, self._activity)
        self._effort = effort
        self.one_shot = one_shot
        self._turn_options = {"service_tier": service_tier, "reasoning_summary": None}
        self._next_turn_options = {"reasoning_summary": reasoning_summary} if reasoning_summary else {}
        self._active_turn: str | None = None
        self._finished_turns: dict[str, dict] = {}
        self._server_gone = False

    LIVE_SETTINGS = frozenset()

    def settings_snapshot(self) -> dict:
        return self.settings_with_pending()[0]

    def settings_with_pending(self) -> tuple[dict, dict[str, str | None]]:
        with self._cond:
            values = {**super().settings_snapshot(), **self._turn_options}
            pending = {} if self.one_shot else {
                key: self._next_turn_options.get(key) for key in _TURN_OPTIONS}
            return values, pending

    def apply_setting(self, key: str, value: str) -> None:
        if self.one_shot:
            raise ValueError("one-shot Codex runs do not accept next-turn settings")
        if key not in _TURN_OPTIONS:
            raise ValueError(f"{key} cannot change on a Codex run")
        with self._cond:
            if self._closed or self._ending or self._sealed or self._server_gone:
                raise ValueError("Codex run is closing")
            self._next_turn_options[key] = value

    # ── steer ────────────────────────────────────────────────────

    def enqueue(self, text: str, row_id: int | None = None, *,
                images: list[dict] | None = None,
                skill: skills.SkillBinding | None = None) -> bool:
        with self._cond:
            if self._closed or self._ending or self._sealed:
                return False
            turn_id = self._active_turn
        if skill and skill.skill.identity(Path(self._cwd)) != skill.id:
            raise skills.SkillError("The Codex working directory has changed. Choose the skill again.")
        if turn_id and self._steer(turn_id, _prompt_items(text, images, skill and skill.skill), row_id):
            return True
        return super().enqueue(text, row_id, images=images, skill=skill)

    def skill_catalog_context(self) -> dict:
        return {"cwd": self._cwd, "server": self._client}

    def _edit_entry(self, entry: _QueuedPrompt, text: str) -> _QueuedPrompt:
        return entry._replace(
            text=text, images=attachments.edit_codex_pictures(text, entry.images),
            skill=entry.skill.edited(entry.text, text) if entry.skill else None)

    def _steer(self, turn_id: str, items: list[dict], row_id: int | None) -> bool:
        try:
            self._client.request("turn/steer", {
                "threadId": self._session_id, "expectedTurnId": turn_id,
                "input": items})
        except AppServerError as exc:
            message = str(exc)
            if (message != "turn/steer: no active turn to steer"
                    and not message.startswith("turn/steer: expected active turn id ")):
                raise
            log.write("codex_steer_queued", trace_id=self.trace_id,
                      turn_id=turn_id, row_id=row_id)
            return False
        log.write("codex_steered", trace_id=self.trace_id, turn_id=turn_id,
                  row_id=row_id)
        return True

    # ── turns ────────────────────────────────────────────────────

    def run_turn(self, items: list[dict], entry: _QueuedPrompt | None = None) -> RunOutcome:
        """One `turn/start`, awaited to its `turn/completed`."""
        params = {"threadId": self._session_id, "input": items}
        if self._effort:
            params["effort"] = self._effort
        with self._cond:
            options = dict(self._next_turn_options)
        params.update({_TURN_OPTIONS[key]: value for key, value in options.items()})
        try:
            turn = self._client.request("turn/start", params).get("turn") or {}
            if not turn.get("id"):
                raise AppServerError("turn/start answered without a turn id")
        except AppServerError:
            if entry is not None:
                self._report_drops([entry], "Codex did not accept the queued prompt")
                raise AppServerError("Codex did not accept the queued prompt") from None
            raise
        with self._cond:
            self._turn_options.update(options)
            for key, value in options.items():
                if self._next_turn_options.get(key) == value:
                    del self._next_turn_options[key]
        if options:
            hub.broadcast_event("session_config_changed", {"trace_id": self.trace_id},
                                topic=f"trace:{self.trace_id}")
        finished = self._await_turn(turn["id"])
        status = finished.get("status") or _TURN_OK
        if status == _TURN_OK:
            return RunOutcome(self.trace_id, "exited", status)
        error = (finished.get("error") or {}).get("message") or ""
        if entry and entry.images:
            error = ""
        return RunOutcome(self.trace_id, "failed",
                          f"{status}: {error}" if error else status)

    def _await_turn(self, turn_id: str) -> dict:
        """The `turn/completed` turn for `turn_id`, which may have arrived
        before `turn/start`'s own answer was read."""
        with self._cond:
            if turn_id not in self._finished_turns:
                self._active_turn = turn_id
            while turn_id not in self._finished_turns and not self._server_gone:
                self._cond.wait()
            finished = self._finished_turns.pop(turn_id, None)
            if self._active_turn == turn_id:
                self._active_turn = None
        if finished is None:
            raise AppServerError("app-server exited mid-turn")
        return finished

    def _on_notification(self, method: str, params: dict) -> None:
        if params.get("threadId") not in (None, self._session_id):
            return
        self.mcp_approvals._notification(method, params)
        if method == "turn/started":
            self._turn_started((params.get("turn") or {}).get("id"))
        elif method == "turn/completed":
            self._turn_completed(params.get("turn") or {})
        elif method in ("item/started", "item/completed"):
            self._on_item(method, params)
        elif method == OUTPUT_DELTA:
            self._commands.delta(params)
        elif method == "serverRequest/resolved":
            self.permissions.withdraw(params.get("requestId"))

    def _on_item(self, method: str, params: dict) -> None:
        item = params.get("item") or {}
        if params.get("turnId") and item.get("id"):
            self.permissions.update_item(params["turnId"], item)
        if item.get("type") == "commandExecution":
            turn_id, item_id = params.get("turnId"), item.get("id")
            if all(isinstance(value, str) and value for value in (turn_id, item_id)):
                self._commands.item(turn_id, item, completed=method == "item/completed")
        else:
            self._apply_item(method, item)

    def _turn_started(self, turn_id: str | None) -> None:
        with self._cond:
            if turn_id and turn_id not in self._finished_turns:
                self._active_turn = turn_id

    def _turn_completed(self, turn: dict) -> None:
        if turn.get("id"):
            self.permissions.end_turn(turn["id"])
            self._commands.end_turn(turn["id"])
        with self._cond:
            if turn.get("id"):
                self._finished_turns[turn["id"]] = turn
            if self._active_turn == turn.get("id"):
                self._active_turn = None
            self._cond.notify_all()

    def _on_server_exit(self) -> None:
        """The child is gone: wake a pump waiting on a turn, and close a run
        idling on its queue, which nothing else would."""
        self.permissions.disconnect()
        self.mcp_approvals.disconnect()
        self._commands.disconnect()
        with self._cond:
            self._server_gone = True
            self._active_turn = None
            self._cond.notify_all()
        self.close("app-server exited")

    def _apply_item(self, method: str, item: dict) -> None:
        kind, item_id = item.get("type"), item.get("id")
        if kind in _STREAM_ITEMS and method == "item/started":
            self._activity.apply({"sessionUpdate": _STREAM_ITEMS[kind]})
        elif kind and item_id and kind not in _NON_TOOL_ITEMS:
            self._activity.apply({
                "sessionUpdate": "tool_call", "toolCallId": item_id,
                "title": kind,
                "status": "completed" if method == "item/completed" else "in_progress"})

    # ── control ──────────────────────────────────────────────────

    def interrupt(self) -> None:
        with self._cond:
            turn_id = self._active_turn
        if turn_id:
            self._client.request("turn/interrupt", {
                "threadId": self._session_id, "turnId": turn_id})
        self.permissions.cancel_all()

    def stop(self) -> tuple[bool, str]:
        self.permissions.stop_approvals()
        try:
            self.interrupt()
        except Exception:  # noqa: BLE001 — stop is best-effort
            log.error("codex_interrupt_failed", trace_id=self.trace_id,
                      exc_info=True)
        self.close("stopped")
        self.wait_closed()
        return True, "cancelled"


def _text_item(text: str) -> dict:
    return {"type": "text", "text": text}


def _image_items(images) -> list[dict]:
    items = []
    for image in images or []:
        data, mime = image.get("data_b64"), image.get("media_type")
        if data and mime:
            items.append({"type": "image", "url": f"data:{mime};base64,{data}"})
    return items


def _prompt_items(text: str, images, skill: skills.Skill | None = None) -> list[dict]:
    items = []
    if skill and skill.native:
        items.append({"type": "skill", "name": skill.name, "path": skill.path})
    elif skill:
        text = f"Read and follow the skill in {skill.path!r}.\n\n{text}"
    return items + [_text_item(text)] + _image_items(images)


def _launch_items(server: AppServer, cwd: str, prompt: str,
                  images: list | None, skill: str, skill_id: str,
                  skill_cwd: str, provider) -> list[dict]:
    selected = (skills.for_launch(cwd, skill, skill_id, skill_cwd, server, provider)
                if skill else None)
    return _prompt_items(prompt, images, selected)


def _open_thread(server: AppServer, cwd: str, model: str,
                 permission_mode: str, resume: str | None,
                 service_tier: str = "") -> tuple[str, dict]:
    params = thread_params(cwd, model, permission_mode, service_tier)
    try:
        if resume:
            result = server.request("thread/resume", {"threadId": resume, **params})
        else:
            result = server.request("thread/start", params)
    except AppServerError as exc:
        raise LaunchRefused(f"codex app-server refused the thread: {exc}") from exc
    thread_id = (result.get("thread") or {}).get("id") or resume
    if not thread_id:
        raise LaunchRefused("codex app-server answered without a thread id")
    return thread_id, result


def _spawn(env: dict | None, cwd: str) -> AppServer:
    server = AppServer(env=child_env({**os.environ, **(env or {})}), cwd=cwd)
    if server._binary is None:
        raise LaunchRefused("codex CLI not found on PATH")
    try:
        # Codex omits availableDecisions and additionalPermissions without this.
        server.start(experimental_api=True)
    except AppServerError as exc:
        server.close()
        raise LaunchRefused(str(exc)) from exc
    return server


def launch_run(prompt: str, *, cwd: str | None = None,
               env: dict | None = None, model: str = "",
               permission_mode: str = "", effort: str = "",
               one_shot: bool = False, images: list | None = None,
               resume: str | None = None, skill: str = "",
               skill_id: str = "", skill_cwd: str = "", provider=None,
               service_tier: str = "", reasoning_summary: str = "") -> CodexRunHandle:
    """Start `codex app-server`, open the thread and schedule the launch turn
    on a worker thread; the contract of `lib.agent_acp.launcher.launch_run`."""
    cwd = str(Path(cwd or settings.project_root).expanduser().resolve())
    if resume and not permission_mode:
        from lib.agent_acp.launcher import _inherited_permission_mode

        inherited = _inherited_permission_mode(resume, provider)
        if inherited in _PRESETS:
            permission_mode = inherited
    server = _spawn(env, cwd)
    try:
        items = (_launch_items(server, cwd, prompt, images, skill, skill_id, skill_cwd, provider)
                 if prompt.strip() else None)
        thread_id, thread_config = _open_thread(
            server, cwd, model, permission_mode, resume, service_tier)
    except Exception:
        server.close()
        raise
    model = thread_config.get("model") or model
    handle = CodexRunHandle(
        thread_id, server, cwd, model, effort,
        permission_mode=permission_mode,
        service_tier=thread_config.get("serviceTier"), reasoning_summary=reasoning_summary,
        one_shot=one_shot)
    acp_registry.register(handle)
    _record_run_started(handle, cwd, model, getattr(provider, "provider_id", None) or "codex")
    _record_session_start(thread_id, cwd, model)
    approval_handlers = {method: (lambda rid, params, method=method:
                                  handle.permissions.request(method, rid, params))
                         for method in (*APPROVAL_TOOLS, USER_INPUT_METHOD)}
    server.listen(on_notification=handle._on_notification, on_exit=handle._on_server_exit,
                  inline_handlers={**approval_handlers, ELICITATION: handle.mcp_approvals._request})
    threading.Thread(target=_pump, daemon=True, name=f"codex-run-{thread_id}",
                     args=(handle, items)).start()
    return handle


def _record_session_start(trace_id: str, cwd: str, model: str) -> None:
    from lib.trace.trace_service import ingest_session_spans

    now = datetime.now().isoformat()
    attrs = {"agent_type": "codex", "cwd": cwd, "model": model}
    span = {"trace_id": trace_id, "span_id": f"codex-start-{trace_id}",
            "name": "session.start", "start_time": now, "end_time": now,
            "duration_ms": 0, "status_code": "OK", "attributes": attrs}
    ingest_session_spans([(span, attrs)])


def _pump(handle: CodexRunHandle, launch: list[dict] | None) -> None:
    """The launch turn, then each queued prompt as its own turn, serially.
    A turn whose wire died closes the run; a turn that ended interrupted or
    failed settles the handle `failed` but keeps the thread steerable."""
    while True:
        entry = None
        if launch is not None:
            items, launch = launch, None
        else:
            entry = handle._take(block=not handle.one_shot)
            if entry is None:
                handle.close("one-shot turn ended" if handle.one_shot else "ended after the turn")
                return
            try:
                skill = (skills.lookup(name=entry.skill.skill.name, selection_id=entry.skill.id,
                                       **handle.skill_catalog_context()) if entry.skill else None)
            except skills.SkillError as exc:
                handle._report_drops([entry], str(exc))
                continue
            items = _prompt_items(entry.text, entry.images, skill)
        handle._set_in_flight(True)
        try:
            outcome, dead = handle.run_turn(items, entry), False
        except Exception as exc:  # noqa: BLE001 — wire death is a failed turn
            log.error("codex_turn_failed", trace_id=handle.trace_id, exc_info=True)
            outcome, dead = RunOutcome(handle.trace_id, "failed", str(exc)), True
        finally:
            handle._set_in_flight(False)
            del items
        handle.turns.append(outcome)
        if dead and handle.is_closed:
            return
        if outcome.status != "exited":
            handle._settle(outcome)
        if dead:
            handle.close(outcome.detail)
            return
