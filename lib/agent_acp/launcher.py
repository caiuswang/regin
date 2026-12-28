"""Launch a task run through a provider's ACP channel (feature #140).

`launch_run` mirrors `lib.agent_sdk.supervisor.launch_run`'s contract: the
call returns a handle before the turn runs, and the handle settles a
`RunOutcome` when the run can no longer finish on its own terms. Unlike the
SDK arm there is no trace-id placeholder or alias group — `session/new`
answers with the session id the child will be traced under before the prompt
is even sent, so the handle's `trace_id` is the real one from birth.

The handle settles (D6) only on a failure: a turn ending with a stopReason
other than `end_turn`, or the channel closing. A turn ending `end_turn` is
not the work being done — the agent's `task finish` report is, and it
arrives through `lib.tasks.runs.finish_run`, not through this handle — so the
session stays open, steerable, until that report or a close. The handle's
outcome is therefore always `failed`; the attempt's `ended_at` guard lets a
report written first win over it.

Feature #141 makes the run steerable while it lives: the handle registers
itself (`lib.agent_acp.registry`) before the turn thread starts, so the
ownership layer sees the whole live window, and it carries a FIFO prompt
queue the web UI's steers land on. The turn thread is a serial pump — the
launch prompt is turns[0], then each queued prompt runs as its own
`session/prompt` on the same session, one at a time, awaited to its
stopReason before the next is sent. The wire itself has no queueing: a
prompt arriving mid-turn is rejected with `turn.agent_busy`, which is why
the pump must never send concurrently.
"""

from __future__ import annotations

import itertools
import os
import threading
import time
from concurrent.futures import Future
from dataclasses import dataclass
from typing import TYPE_CHECKING, NamedTuple

from lib.activity_log import get_activity_logger
from lib.providers import launch_caps
from lib.settings import settings

from . import registry as acp_registry
from .activity import AcpActivity
from .client import (AcpClient, AcpError, AcpLaunchRefused, AcpRpcError,
                     AcpTurnBusy)
from .permissions import PermissionParks

if TYPE_CHECKING:
    from lib.agent_codex.skills import SkillBinding

log = get_activity_logger("agent_acp")

# Pacing for a queued prompt the server rejects as turn.agent_busy anyway
# (a cancel or a slow turn-close can race the next send). The retry doubles
# up to the cap so a server that stays busy is retried, never spun.
_BUSY_RETRY_SEC = 0.25
_BUSY_RETRY_MAX_SEC = 4.0

END_TURN = "end_turn"


class LaunchRefused(RuntimeError):
    """Structured refusal — binary missing, or a param the channel can't honor."""


@dataclass(frozen=True)
class RunOutcome:
    """How a run ended, in the same vocabulary as the `agent_runs` row."""

    trace_id: str
    status: str
    detail: str = ""


class _QueuedPrompt(NamedTuple):
    """One steer waiting behind the current turn."""

    id: str
    text: str
    row_id: int | None = None
    images: tuple[dict, ...] = ()
    skill: SkillBinding | None = None


class AcpRunHandle:
    """The completion signal for a channel-launched run (see
    `supervisor.RunHandle` for the contract this mirrors)."""

    def __init__(self, trace_id: str, future: Future,
                 client: AcpClient, session_id: str,
                 cwd: str | None = None, model: str = "",
                 effort: str = "", permission_mode: str = "",
                 provider=None) -> None:
        self.trace_id = trace_id
        self._future = future
        self._client = client
        self._session_id = session_id
        self._cwd = cwd
        self._model = model
        self._effort = effort
        self._permission_mode = permission_mode
        self._provider = provider
        self._activity = AcpActivity()
        self.permissions = PermissionParks(
            trace_id, permission_mode=permission_mode, provider=provider)
        # Every turn that ran, launch turn first. Written by the pump thread
        # only; readers poll it from other threads (a list append is atomic
        # under the GIL, and each outcome is a frozen dataclass).
        self.turns: list[RunOutcome] = []
        self._cond = threading.Condition()
        self._queue: list[_QueuedPrompt] = []
        self._prompt_ids = itertools.count(1)
        self._closed = False
        self._ending = False
        self._sealed = False
        self._settled = False
        self._in_flight = False
        self._close_callbacks: list = []
        self._torn_down = False
        self._closed_done = threading.Event()

    # Model and effort changes are answered by the agent, so a reply is an
    # acknowledgement. `session/set_mode` is not offered: the run's mode is the
    # unattended tier regin's permission parking is built on, and switching it
    # back to an asking mode cancels the next tool call (see `_open_session`).
    LIVE_SETTINGS = frozenset({"model", "effort"})

    def settings_snapshot(self) -> dict:
        return {"model": self._model or None, "effort": self._effort or None,
                "permission_mode": self._permission_mode or None}

    def settings_with_pending(self) -> tuple[dict, dict[str, str | None]]:
        return self.settings_snapshot(), {}

    def apply_setting(self, key: str, value: str) -> None:
        if key == "model":
            _set_model(self._client, self._session_id, value)
            self._model = value
        elif key == "effort":
            _set_effort(self._client, self._session_id, value)
            self._effort = value
        else:
            raise ValueError(f"{key} cannot change on a live run")

    # ── completion: settles once, on a failed turn or the close (D6) ──

    def done(self) -> bool:
        return self._future.done()

    def wait(self, timeout: float | None = None) -> RunOutcome:
        try:
            return self._future.result(timeout)
        except TimeoutError:
            raise
        except Exception as exc:  # noqa: BLE001 — a crash is a failed run
            return RunOutcome(self.trace_id, "failed", str(exc))

    def add_done_callback(self, callback) -> None:
        self._future.add_done_callback(
            lambda f: callback(f.result() if not f.cancelled()
                               else RunOutcome(self.trace_id, "failed",
                                               "cancelled")))

    def add_close_callback(self, callback) -> None:
        """Call `callback()` once the channel is closed — later than the done
        callbacks, which fire on the first failed turn while an interrupted
        session is still open. Runs at once on a handle already closed."""
        with self._cond:
            if not self._torn_down:
                self._close_callbacks.append(callback)
                return
        callback()

    def _settle(self, outcome: RunOutcome) -> None:
        """Settle the future once. The flag is taken under the lock and the
        result set outside it: the done callbacks run on this thread, and
        they must not run holding the queue's lock."""
        with self._cond:
            if self._settled:
                return
            self._settled = True
        self._future.set_result(outcome)

    # ── steer queue ──────────────────────────────────────────────

    def enqueue(self, text: str, row_id: int | None = None, *,
                images: list[dict] | None = None,
                skill: SkillBinding | None = None) -> bool:
        """Queue a follow-up prompt behind the current turn. False once the
        handle is closed or sealed — the prompt has nowhere to run. `row_id`
        is the `bridge_messages` row the send recorded, so a drop can be
        written back onto it."""
        with self._cond:
            if self._closed or self._ending or self._sealed:
                return False
            self._queue.append(_QueuedPrompt(f"acp-{next(self._prompt_ids)}",
                                             text, row_id, tuple(images or ()), skill))
            self._cond.notify()
            return True

    @property
    def sealed(self) -> bool:
        with self._cond:
            return self._sealed

    @property
    def is_closing_sealed(self) -> bool:
        with self._cond:
            return self._sealed and self._ending

    def wait_closed(self, timeout: float = 10.0) -> bool:
        return self._closed_done.wait(timeout)

    def seal_if_idle(self) -> list[dict]:
        """Refuse further steers when the queue is empty; otherwise return
        what waits in it. Serialized with `enqueue` by the handle's lock."""
        with self._cond:
            if self._queue:
                return [{"id": q.id, "text": q.text} for q in self._queue]
            self._sealed = True
        return []

    def unseal(self) -> None:
        with self._cond:
            self._sealed = False

    def queued_prompts(self) -> list[dict]:
        """`{id, text}` for each prompt waiting behind the current turn."""
        with self._cond:
            return [{"id": q.id, "text": q.text} for q in self._queue]

    def cancel_queued(self, prompt_id: str) -> bool:
        with self._cond:
            for i, q in enumerate(self._queue):
                if q.id == prompt_id:
                    entry = self._queue.pop(i)
                    break
            else:
                return False
        if entry.row_id is not None:
            from lib.agent_bridge import store as bridge_store

            try:
                bridge_store.mark_cancelled(entry.row_id)
            except Exception:  # noqa: BLE001 — the queue entry is already gone
                log.error("acp_prompt_cancel_unrecorded", trace_id=self.trace_id,
                          row_id=entry.row_id, exc_info=True)
        return True

    def edit_queued(self, prompt_id: str, text: str) -> tuple[bool, str]:
        with self._cond:
            for i, q in enumerate(self._queue):
                if q.id == prompt_id:
                    try:
                        self._queue[i] = self._edit_entry(q, text)
                    except ValueError as exc:
                        return False, str(exc)
                    return True, ""
        return False, "that prompt is no longer queued"

    def _edit_entry(self, entry: _QueuedPrompt, text: str) -> _QueuedPrompt:
        return entry._replace(text=text)

    def _take(self, block: bool) -> _QueuedPrompt | None:
        """Pop the next queued steer. None when closed or ending, or —
        non-blocking — when the queue is empty. `close()` and
        `end_after_turn()` wake a blocked pump."""
        with self._cond:
            while (block and not self._closed and not self._ending
                   and not self._queue):
                self._cond.wait()
            if self._closed or self._ending or not self._queue:
                return None
            return self._queue.pop(0)

    def _requeue_front(self, entry: _QueuedPrompt) -> None:
        with self._cond:
            self._queue.insert(0, entry)

    @property
    def is_closed(self) -> bool:
        with self._cond:
            return self._closed

    @property
    def turn_in_flight(self) -> bool:
        with self._cond:
            return self._in_flight

    def live_state(self):
        """This run's status now, as a `ScreenState` — what the SDK runner's
        `live_state` answers for its tier, read here off the ACP update
        stream (`AcpActivity`)."""
        return self._activity.screen_state(session_id=self._session_id,
                                           cwd=self._cwd, model=self._model)

    def open_tool_use_ids(self) -> set[str]:
        return self._activity.open_tool_use_ids()

    def _on_update(self, session_id: str | None, update: dict) -> None:
        if session_id == self._session_id:
            self._activity.apply(update)

    # ── lifecycle ────────────────────────────────────────────────

    def interrupt(self) -> None:
        """Cancel the turn in flight and answer its parks; the session and
        its queue survive. Raises when the wire refuses the cancel."""
        self._client.session_cancel(self._session_id)
        self.permissions.cancel_all()

    def stop(self) -> tuple[bool, str]:
        """Cancel the in-flight turn and tear the run down. The queue does
        not survive a stop — unlike `interrupt_run`, which cancels the turn
        alone and leaves the session steerable."""
        try:
            self._client.session_cancel(self._session_id)
        except Exception:  # noqa: BLE001 — stop is best-effort
            log.error("acp_cancel_failed", trace_id=self.trace_id,
                      exc_info=True)
        self.close("stopped")
        self.wait_closed()
        return True, "cancelled"

    def end_after_turn(self) -> tuple[bool, str]:
        """Close the run once the turn now running has finished. An idle run
        closes at once — its pump is parked on the queue and wakes to close.

        The finish guard seals an empty queue before this is called, so a
        steer still queued here got past it; each is recorded as dropped
        rather than cleared silently."""
        with self._cond:
            if self._closed:
                return False, "agent session is no longer running"
            if self._ending:
                return True, "already ending"
            self._ending = True
            stranded = self._take_all()
            self._cond.notify_all()
        self._report_drops(stranded, "session ended after the report")
        return True, "ending after this turn"

    def _take_all(self) -> list[_QueuedPrompt]:
        """Empty the queue and return what it held. Caller holds the lock."""
        stranded, self._queue = list(self._queue), []
        return stranded

    def _report_drops(self, stranded: list[_QueuedPrompt], reason: str) -> None:
        for entry in stranded:
            log.error("acp_prompt_dropped", trace_id=self.trace_id,
                      prompt_id=entry.id, row_id=entry.row_id, reason=reason)
            if entry.row_id is None:
                continue
            try:
                from lib.agent_bridge import store as bridge_store
                bridge_store.mark_dropped(entry.row_id, reason)
            except Exception:  # noqa: BLE001 — the drop is already logged
                log.error("acp_prompt_drop_unrecorded", trace_id=self.trace_id,
                          row_id=entry.row_id, exc_info=True)

    def close(self, reason: str = "closed") -> None:
        """Idempotent teardown: drop the queue, close the wire, unregister,
        then settle `failed` unless a turn already did. A non-one-shot run
        stays registered and steerable until this is called (or `stop()`
        is) — the ACP arm of `idle_timeout_sec = 0`."""
        with self._cond:
            if self._closed:
                return
            self._closed = True
            stranded = self._take_all()
            self._cond.notify_all()
        try:
            self._report_drops(stranded, reason)
            self.permissions.cancel_all(close=True)
            try:
                self._client.close()
            except Exception:  # noqa: BLE001 — teardown must not raise
                log.error("acp_close_failed", trace_id=self.trace_id,
                          exc_info=True)
            acp_registry.unregister(self.trace_id)
            # Taken only once unregistered, so a callback added mid-close still
            # runs here rather than at once while the id reads as owned.
            with self._cond:
                self._torn_down = True
                callbacks, self._close_callbacks = self._close_callbacks, []
            _record_run_closed(self)
            _end_trace_session(self.trace_id, reason)
            self._settle(RunOutcome(self.trace_id, "failed",
                                    f"channel closed: {reason}"))
        finally:
            self._closed_done.set()
        for callback in callbacks:
            try:
                callback()
            except Exception:  # noqa: BLE001 — teardown must not raise
                log.error("acp_close_callback_failed", trace_id=self.trace_id,
                          exc_info=True)

    # Pump-side helpers, not part of the public surface.

    def _set_in_flight(self, value: bool) -> None:
        with self._cond:
            self._in_flight = value
        if value:
            self._activity.turn_started()
        else:
            self._activity.turn_ended()


def _spawn_client(env: dict | None, cwd: str | None,
                  cmd: list[str] | None, provider=None, *,
                  permission_mode: str = "") -> AcpClient:
    client = AcpClient(cmd=cmd, env=env, cwd=cwd, provider=provider,
                       permission_mode=permission_mode)
    try:
        client.connect()
    except AcpLaunchRefused as exc:
        raise LaunchRefused(str(exc)) from exc
    return client


def _accepts_images(init: dict) -> bool:
    caps = (init.get("agentCapabilities") or {}).get("promptCapabilities")
    return bool((caps or {}).get("image"))


def _supports_resume(init: dict) -> bool:
    caps = init.get("agentCapabilities") or {}
    session_caps = caps.get("sessionCapabilities") or caps.get("session_capabilities")
    if not isinstance(session_caps, dict):
        return False
    val = session_caps.get("resume")
    return isinstance(val, dict) or val is True


def _supports_load(init: dict) -> bool:
    caps = init.get("agentCapabilities") or {}
    return bool(caps.get("loadSession") or caps.get("load_session"))


def _start_session(client: AcpClient, init: dict, cwd: str,
                   resume: str | None, provider=None) -> str:
    """A fresh session, or `resume` taken over under its own id — the trace
    keeps landing on the conversation it continues (Invariant 2)."""
    if not resume:
        return client.session_new(cwd)
    if provider is not None:
        provider.validate_resume_workspace(resume, cwd)
    if _supports_resume(init):
        try:
            client.session_resume(resume, cwd)
        except AcpError as exc:
            raise LaunchRefused(f"the agent could not resume {resume}: {exc}") from exc
        return resume
    if not _supports_load(init):
        raise LaunchRefused("the agent does not declare loadSession, so "
                            f"{resume} cannot be resumed over ACP")
    try:
        client.session_load(resume, cwd)
    except AcpError as exc:
        raise LaunchRefused(f"the agent could not load {resume}: {exc}") from exc
    return resume


def _config_option(client: AcpClient, category: str) -> dict:
    return next((o for o in client.config_options
                 if isinstance(o, dict) and o.get("category") == category), {})


def _send_model(client: AcpClient, session_id: str, model: str) -> None:
    """Through the `model` config option when the agent offers one, so the
    session's options refresh for the effort step; `session/set_model`
    otherwise."""
    option = _config_option(client, "model")
    if option.get("id"):
        client.session_set_config_option(session_id, option["id"], model)
    else:
        client.session_set_model(session_id, model)


def _set_model(client: AcpClient, session_id: str, model: str) -> None:
    try:
        _send_model(client, session_id, model)
    except AcpError as exc:
        raise LaunchRefused(
            f"the agent refused model {model!r}: {exc}") from exc


def _resume_model_context(resume: str) -> tuple[str, str]:
    """`(sessions.model, agent_runs.model)` recorded for `resume`."""
    try:
        from lib.agent_sdk import store as sdk_store
        from lib.orm import SessionLocal
        from lib.orm.models.trace import Session as TraceSession

        with SessionLocal() as db:
            row = db.get(TraceSession, resume)
            session_model = (row.model or "") if row is not None else ""
        run = sdk_store.find_run(resume)
        run_model = (run.get("model") or "") if run is not None else ""
        return session_model, run_model
    except Exception:  # noqa: BLE001 — lookup failure must not mask refusal
        log.error("acp_resume_model_lookup_failed", trace_id=resume,
                  exc_info=True)
        return "", ""


def _fallback_resume_model(
    client: AcpClient, session_id: str, refused_model: str, run_model: str
) -> str:
    """Try the run's launch model when the transcript model is unselectable,
    otherwise keep the agent's resumed session default."""
    if run_model and run_model != refused_model:
        try:
            _send_model(client, session_id, run_model)
        except AcpRpcError as exc:
            log.write("acp_resume_fallback_model_refused",
                      trace_id=session_id, model=run_model, error=str(exc))
        except AcpError as exc:
            raise LaunchRefused(
                f"the agent refused model {run_model!r}: {exc}") from exc
        else:
            log.write("acp_resume_model_fallback", trace_id=session_id,
                      refused_model=refused_model, effective_model=run_model)
            return run_model
    current = str(_config_option(client, "model").get("currentValue") or "")
    log.write("acp_resume_model_fallback", trace_id=session_id,
              refused_model=refused_model, effective_model=current)
    return current


def _apply_open_model(
    client: AcpClient, session_id: str, model: str, resume: str | None
) -> str:
    if not model:
        return ""
    try:
        _send_model(client, session_id, model)
        return model
    except AcpRpcError as exc:
        if resume:
            session_model, run_model = _resume_model_context(resume)
            if session_model == model:
                return _fallback_resume_model(
                    client, session_id, model, run_model)
        raise LaunchRefused(
            f"the agent refused model {model!r}: {exc}") from exc
    except AcpError as exc:
        raise LaunchRefused(
            f"the agent refused model {model!r}: {exc}") from exc


def _set_effort(client: AcpClient, session_id: str, effort: str) -> None:
    """The `thought_level` config option, read after the model is set — its
    values change per model. A value the agent does not offer is refused
    here rather than sent (I6)."""
    option = _config_option(client, "thought_level")
    offered = [o["value"] for o in launch_caps.option_values(
        option.get("options"))]
    if not option.get("id") or effort not in offered:
        raise LaunchRefused(
            f"the agent does not offer effort {effort!r}; it offers "
            f"{', '.join(offered) or 'no thought_level option'}")
    try:
        client.session_set_config_option(session_id, option["id"], effort)
    except AcpError as exc:
        raise LaunchRefused(
            f"the agent refused effort {effort!r} (it offers "
            f"{', '.join(offered)}): {exc}") from exc


def _resolve_mode(provider, permission_mode: str,
                  available_modes: list[str]) -> str:
    if provider is not None and hasattr(provider, "resolve_acp_mode"):
        return provider.resolve_acp_mode(permission_mode, available_modes)
    return permission_mode or getattr(provider, "acp_unattended_mode", None) or "yolo"


def _open_session(client: AcpClient, cwd: str, model: str,
                  images: list | None, resume: str | None = None,
                  mode: str | None = "yolo", effort: str = "",
                  provider=None) -> tuple[str, str]:
    """Handshake + session/new (or session/resume / session/load), then R6's
    order: mode, model, effort.

    `mode` is the armed permission mode (resolved through the provider once
    `available_modes` are known), else the provider's unattended tier. Routine
    calls never reach the wire; what does parks for the operator
    (`permissions.PermissionParks`). An armed model, effort or image the agent
    cannot take refuses the launch rather than running without it.
    """
    init = client.initialize()
    if images and not _accepts_images(init):
        raise LaunchRefused(
            f"the task has {len(images)} image(s) but the agent does not "
            "declare image prompts (promptCapabilities.image); remove the "
            "images or arm a provider that accepts them")
    session_id = _start_session(client, init, cwd, resume, provider=provider)
    wire_mode = _resolve_mode(provider, mode or "", client.available_modes)
    try:
        config_id = _config_option(client, "mode").get("id")
        if wire_mode and config_id:
            client.session_set_config_option(session_id, config_id, wire_mode)
        elif wire_mode:
            client.session_set_mode(session_id, wire_mode)
    except AcpError:
        log.error("acp_set_mode_failed", trace_id=session_id, mode=wire_mode,
                  exc_info=True)
    effective_model = _apply_open_model(client, session_id, model, resume)
    if effort:
        _set_effort(client, session_id, effort)
    return session_id, effective_model


def _inherited_permission_mode(resume: str, provider) -> str:
    """Recover the session's previous `permission_mode` on resume when the
    caller did not specify one, ignoring values the provider no longer offers."""
    try:
        from lib.agent_sdk import store as sdk_store

        mode = sdk_store.recorded_permission_mode(resume)
    except Exception:  # noqa: BLE001 — lookup failure must not block resume
        log.error("acp_resume_permission_mode_lookup_failed", trace_id=resume,
                  exc_info=True)
        return ""
    if not mode:
        return ""
    if provider is not None:
        caps = provider.launch_capabilities()
        if launch_caps.mode_refusal(caps, mode):
            return ""
    return mode


def _record_run_started(handle: AcpRunHandle, cwd: str,
                        model: str, provider_id: str) -> None:
    """The `agent_runs` row claiming this run while it lives, and the
    `sessions` row that makes it visible before any hook reports in.

    The pid is what keeps `reap_orphaned_runs` honest: a `running` row with
    a dead or missing pid is condemned, and `find_run` is how the steer
    routes tell "regin launched this" from "never ours". Imported here, not
    at module level: `agent_acp` must not import `agent_sdk` at import
    time, or the ownership seam the SDK registry routes through this
    package cycles. A failed write must not kill a run over bookkeeping.
    """
    try:
        from lib.agent_sdk import store as sdk_store

        sdk_store.upsert_run(handle.trace_id, status="running",
                             pid=handle._client.pid, cwd=cwd,
                             model=model or None,
                             permission_mode=handle._permission_mode or None)
        sdk_store.open_trace_session(handle.trace_id, agent_type=provider_id,
                                     cwd=cwd, model=model)
    except Exception:  # noqa: BLE001 — bookkeeping must not fail the launch
        log.error("acp_run_row_unwritten", trace_id=handle.trace_id,
                  exc_info=True)


def _record_run_closed(handle: AcpRunHandle) -> None:
    """Settle the `agent_runs` row. A run that got to turn at all reports
    its last turn's verdict; one that never did (closed in the launch
    window) says so."""
    detail = handle.turns[-1].detail if handle.turns else "closed"
    try:
        from lib.agent_sdk import registry as sdk_registry
        from lib.agent_sdk import store as sdk_store

        if sdk_registry.is_sdk_owned(handle.trace_id):
            return
        sdk_store.upsert_run(handle.trace_id, status="exited", detail=detail)
    except Exception:  # noqa: BLE001 — teardown must not raise
        log.error("acp_run_row_unsettled", trace_id=handle.trace_id,
                  exc_info=True)


def _end_trace_session(trace_id: str, reason: str) -> None:
    """Settle the `sessions` row of a run whose channel just closed.

    kimi emits no `session.end` over ACP, so without this the row keeps its
    `status='active'` until the next boot's `settle_ended_run_sessions`, and
    every status surface reads Working on a session nothing can steer.

    Skipped while the id is owned again: a resume of the same session can
    reserve and revive it between `unregister` and this write, and stamping
    that row ended would kill the new run's card.
    """
    try:
        from lib.agent_sdk import registry as sdk_registry
        from lib.agent_sdk import store as sdk_store

        if sdk_registry.is_sdk_owned(trace_id):
            return
        sdk_store.end_trace_session(trace_id, reason=reason)
    except Exception:  # noqa: BLE001 — teardown must not raise
        log.error("acp_trace_session_unended", trace_id=trace_id,
                  exc_info=True)


def launch_run(prompt: str, *, cwd: str | None = None,
               env: dict | None = None, model: str = "",
               permission_mode: str = "",
               one_shot: bool = False, images: list | None = None,
               client: AcpClient | None = None,
               cmd: list[str] | None = None,
               resume: str | None = None,
               provider=None, effort: str = "",
               skill: str = "") -> AcpRunHandle:
    """Open an ACP session and schedule the prompt turn on a worker thread.

    Registered before the turn thread starts, so `is_owned` is true for the
    whole live window; `one_shot` handles close themselves once the first
    turn ends and the queue drains, the rest live until `close()`/`stop()`/
    `end_after_turn()`. ACP requires an absolute `cwd`; an unset one is the
    project root.

    `resume` loads that session instead of opening a new one. A blank prompt
    runs no launch turn: the session comes up and waits for its first steer,
    as a bare `kimi` does at a terminal.

    The child's argv is `cmd`, else `provider.acp_argv()` (kimi by default).

    `permission_mode` is the operator's armed tier; an unarmed run falls back
    to the provider's own unattended one.

    `effort` is set through the session's `thought_level` config option.
    `skill` is accepted and unused: an armed skill already rides the prompt
    as `skill_invocation` text.
    """
    from lib.agent_sdk.supervisor import refuse_restricted_resume

    refuse_restricted_resume(resume)
    if resume and not permission_mode:
        permission_mode = _inherited_permission_mode(resume, provider)
    cwd = os.path.abspath(cwd or settings.project_root)
    own = client is None
    if client is None:
        client = _spawn_client(env, cwd, cmd, provider,
                               permission_mode=permission_mode)
    try:
        session_id, effective_model = _open_session(
            client, cwd, model, images, resume, permission_mode, effort,
            provider=provider)
    except Exception:
        if own:
            client.close()
        raise
    future: Future = Future()
    handle = AcpRunHandle(session_id, future, client, session_id,
                          cwd=cwd, model=effective_model, effort=effort,
                          permission_mode=permission_mode, provider=provider)
    client.on_update(handle._on_update)
    client.on_request("session/request_permission", handle.permissions.ask, blocking=True)
    client.on_request("elicitation/create", handle.permissions.elicit, blocking=True)
    acp_registry.register(handle)
    _record_run_started(handle, cwd, effective_model,
                        getattr(provider, "provider_id", None) or "kimi")
    threading.Thread(target=_pump, daemon=True,
                     name=f"acp-run-{session_id}",
                     args=(handle, prompt, one_shot, images)).start()
    return handle


def _run_turn(client: AcpClient, session_id: str, text: str,
              images: list | None = None, provider=None) -> RunOutcome:
    """One session/prompt round trip, as its own turn on the shared session.
    `end_turn` is the one clean stop; any other stopReason (cancelled,
    max_tokens, refusal…) — or a provider-detected post-turn error step — is a
    turn that did not finish on its own terms."""
    snapshot = (
        provider.acp_turn_snapshot(session_id) if provider is not None else None
    )
    result = client.session_prompt(session_id, text, images=images)
    reason = result.stop_reason or END_TURN
    if reason == END_TURN and provider is not None:
        error_detail = provider.acp_turn_error_after(session_id, snapshot)
        if error_detail:
            return RunOutcome(session_id, "failed", error_detail)
    status = "exited" if reason == END_TURN else "failed"
    return RunOutcome(session_id, status, reason)


def _pump(handle: AcpRunHandle, prompt: str, one_shot: bool,
          images: list | None = None) -> None:
    """The turn thread: the launch prompt, then the steer queue, serially.

    One prompt on the wire at a time — each is awaited to its stopReason
    before the next is sent, which is the only thing standing between this
    queue and the server's turn.agent_busy rejection. A queued prompt that
    is rejected anyway (a cancel or a slow turn-close racing the send) goes
    back to the head of the queue and is retried after a growing backoff,
    never dropped and never spun. A turn that fails any other way means the
    wire is dead — nothing further can run, so the handle closes. One-shot
    handles close once the queue drains; the others wait on the condition
    for the next steer, `end_after_turn()` or `close()`.

    A turn that stops other than `end_turn` settles the handle `failed` but
    leaves the session open: an interrupt is exactly such a turn, and the
    session must stay steerable after it.
    """
    client, session_id = handle._client, handle._session_id
    backoff = _BUSY_RETRY_SEC
    launch_pending = bool(prompt.strip())
    while True:
        if launch_pending:
            entry, text, turn_images = None, prompt, images
        else:
            entry = handle._take(block=not one_shot)
            if entry is None:
                handle.close("one-shot turn ended" if one_shot
                             else "ended after the turn")
                return
            text, turn_images = entry.text, None
        handle._set_in_flight(True)
        dead = False
        try:
            outcome = _run_turn(client, session_id, text, turn_images,
                                provider=handle._provider)
        except AcpTurnBusy:
            if entry is not None:
                handle._requeue_front(entry)
                time.sleep(backoff)
                backoff = min(backoff * 2, _BUSY_RETRY_MAX_SEC)
                continue
            # The launch prompt never ran: nothing is left to steer.
            outcome = RunOutcome(session_id, "failed", "turn.agent_busy")
            dead = True
        except Exception as exc:  # noqa: BLE001 — wire death is a failed turn
            log.error("acp_turn_failed", trace_id=session_id, exc_info=True)
            outcome, dead = RunOutcome(session_id, "failed", str(exc)), True
        finally:
            handle._set_in_flight(False)
        backoff = _BUSY_RETRY_SEC
        launch_pending = False
        if dead and handle.is_closed:
            # A close killed the wire under this turn; its own reason
            # ("stopped") is the true one, and it settles with it.
            return
        handle.turns.append(outcome)
        if outcome.status != "exited":
            handle._settle(outcome)
        if dead:
            handle.close(outcome.detail)
            return
