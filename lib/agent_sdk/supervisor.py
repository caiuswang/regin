"""Run agent sessions inside the web process.

The parked-question registry is process-local, so answering from `/live` only
works if the runner lives in the same process as the Flask route that resolves
it. This module owns one long-lived asyncio loop on a daemon thread and
schedules runs onto it — that shared loop is what makes the typed answer path
reachable from a browser at all.

The loop is created lazily: a regin install with `agent_sdk` off never starts a
thread, and importing this module costs nothing.

`launch` serves an operator's session. `launch_run` serves regin's own spawns:
it carries the environment and per-run model/permission mode the caller's job
needs, can end the session with its first turn, and hands back a `RunHandle` —
the completion signal a programmatic caller has to have and a watching UI does
not.
"""

from __future__ import annotations

import asyncio
import threading
import uuid
from dataclasses import dataclass

from lib.activity_log import get_activity_logger
from lib.settings import settings
from . import client, registry, store
from .runner import run_session

log = get_activity_logger("agent_sdk")

_lock = threading.Lock()
_loop: asyncio.AbstractEventLoop | None = None


class LaunchRefused(RuntimeError):
    """Structured refusal — disabled, at capacity, or missing the SDK."""


class AtCapacity(LaunchRefused):
    """Every `max_concurrent_runs` slot is held."""


def refuse_restricted_resume(resume, trace_id=None):
    if not (resume or trace_id):
        return
    from lib.agent_sdk.session_restrictions import is_restricted

    if any(is_restricted(identity) for identity in (resume, trace_id) if identity):
        raise LaunchRefused("历史讨论会话不可恢复")


def _serve(loop: asyncio.AbstractEventLoop) -> None:
    asyncio.set_event_loop(loop)
    loop.run_forever()


def _ensure_loop() -> asyncio.AbstractEventLoop:
    global _loop
    with _lock:
        if _loop is not None and not _loop.is_closed():
            return _loop
        _loop = asyncio.new_event_loop()
        threading.Thread(target=_serve, args=(_loop,), daemon=True,
                         name="agent-sdk-loop").start()
        return _loop


def _undo_revive(trace_id: str, revived: list[dict]) -> None:
    """Put back the end markers a resume cleared, unless the id has moved on.

    A stopped run can be resumed AGAIN while the previous one is still tearing
    down — `unregister_run` happens before the grace period, so the trace id is
    unowned for that whole stretch. The second launch then finds the row
    already live and captures nothing to restore, so an unconditional undo from
    the first would stamp a *running* session 'ended' and kill its card's poll
    loop: the very bug this change exists to fix, reintroduced.

    Ownership is the discriminator the row cannot supply — it says only "not
    marked", which is equally true of a session nothing wrote yet and one a
    newer run just revived.
    """
    if registry.is_sdk_owned(trace_id):
        return
    store.restore_trace_session(revived)


def _retire_terminal_claim(resume: str | None) -> None:
    """Drop the pane claim a resumed session's terminal life left behind.

    The claim is provably false by the time a resume is admitted:
    `resumable._refusal` turns one down with `in_pane` while a terminal still
    holds the id, so an admitted resume means no terminal does. The child then
    registers no pane of its own (`REGIN_BRIDGE=0` in `client.py`), and the
    session that abnormally ended — its tmux server killed with it — never
    fired the SessionEnd that would have retired the row. Left standing it is
    read as evidence about a live session: the tmux sweep settles the
    conversation as 'tmux server gone' while this run is driving it, and
    `store._still_claimed` reports a terminal that is not there.

    Never fatal to the launch: a registry that cannot be written is a stale
    row, not a reason to refuse a run.
    """
    if not resume:
        return
    try:
        from lib.agent_bridge.store import retire_pane
        retire_pane(resume)
    except Exception:
        log.error("sdk_pane_retire_failed", trace_id=resume, exc_info=True)


def _on_done(trace_id: str, token: object, future) -> None:
    """Give the trace id back, and drain the run's result so a failure is
    logged rather than swallowed by the loop's default exception handler.

    Runs on every terminal path — returned, raised and cancelled — which is
    what the reservation needs: one that outlived its run would refuse every
    later resume of that id for the life of the process.
    """
    registry.release_run(trace_id, token)
    error = future.exception() if not future.cancelled() else None
    if error is not None:
        log.error("sdk_run_crashed", trace_id=trace_id, detail=repr(error))


@dataclass(frozen=True)
class RunOutcome:
    """How a run ended, in the same vocabulary as the `agent_runs` row."""

    trace_id: str
    status: str
    detail: str = ""


class RunHandle:
    """The completion signal for a launched run.

    `launch` returns before the agent has done anything, which is the point —
    but a programmatic caller (unlike `/live`, which watches the trace) needs
    to know when the run ended and how. That signal is the
    `concurrent.futures.Future` the loop already hands back, wrapped here:
    it gives a callback (`add_done_callback`) *and* a bounded block (`wait`)
    from the one mechanism, so a Flask thread can stay non-blocking while a
    worker thread that genuinely wants the result doesn't need a second one.
    Polling `GET /api/agent-runs/<id>` remains the answer for a reader in
    another process — this is the in-process, no-poll path.

    The outcome itself is read back from the durable `agent_runs` row rather
    than the coroutine's return value: the runner writes that row in a
    `finally`, so it is the one report that exists on every exit path.
    """

    def __init__(self, trace_id: str, future):
        self.trace_id = trace_id
        self._future = future

    def done(self) -> bool:
        return self._future.done()

    def wait(self, timeout: float | None = None) -> RunOutcome:
        """Block up to `timeout` seconds for the run to end.

        Raises `TimeoutError` if it hasn't — the run keeps going, and `stop`
        is how a caller that has given up ends it.
        """
        try:
            self._future.result(timeout)
        except TimeoutError:
            # An Exception subclass, so it would otherwise be reported below
            # as a run that failed — the opposite of a run still going.
            raise
        except Exception as exc:
            return RunOutcome(self.trace_id, "failed", str(exc))
        return self._stored_outcome()

    def add_done_callback(self, callback) -> None:
        """Call `callback(RunOutcome)` when the run ends, on the shared loop's
        thread — so it must not block."""
        self._future.add_done_callback(
            lambda f: callback(self._outcome(f)))

    def stop(self) -> tuple[bool, str]:
        return registry.stop_run(self.trace_id)

    def _outcome(self, future) -> RunOutcome:
        error = future.exception() if not future.cancelled() else None
        if error is not None:
            return RunOutcome(self.trace_id, "failed", str(error))
        return self._stored_outcome()

    def _stored_outcome(self) -> RunOutcome:
        row = store.get_run(self.trace_id) or {}
        return RunOutcome(self.trace_id, row.get("status") or "exited",
                          row.get("detail") or "")


def _announce_prompt(trace_id: str, prompt: str,
                     images: list | None = None) -> bool:
    """Post the launch prompt's span before the run is scheduled.

    A launch prompt's row would otherwise be written by `_run_turn`, which the
    pump reaches only after `connect()` has spawned the child — seconds during
    which the card the operator was just navigated to has nothing to show and
    no amount of polling would help, because the row does not exist yet. Posting
    here puts it in the store before the launch route even answers, so the
    card's FIRST read already carries it.

    Returns whether the runner should skip its own emission for that prompt. A
    failed post returns False, which leaves the row to `_run_turn` exactly as
    before — a late prompt row is a far better outcome than none.

    `images` are recorded against this span too, numbered 1..n in delivery
    order. Nothing else would: the launch images carry no `[Image #N]` marker
    for the ingest to bind, and an SDK run has no transcript anchor to pick
    them up from, so without this the trace shows only the body's
    `![](image:N)` text while the model saw the picture.
    """
    if not prompt.strip():
        return False
    from lib.agent_events.from_sdk import prompt_event
    from lib.agent_events.spans import to_span
    from lib.hook_plugin import post_event, post_span

    span = to_span(prompt_event(trace_id, prompt))
    if not span:
        return False
    if images:
        span['attributes']['image_indices'] = list(range(1, len(images) + 1))
    try:
        post_span(**span)
    except Exception as exc:  # noqa: BLE001 — the run must launch regardless
        log.error("sdk_prompt_announce_failed", trace_id=trace_id,
                  detail=repr(exc))
        return False
    if images:
        post_event('prompt_images', [
            {'trace_id': span['trace_id'], 'prompt_span_id': span['span_id'],
             'idx': idx, 'media_type': img['media_type'],
             'data_b64': img['data_b64']}
            for idx, img in enumerate(images, start=1)])
    return True


def _refuse_unless_launchable(prompt: str, one_shot: bool) -> None:
    """A run may start with nothing to say — bare `claude` in a terminal does,
    and the first turn then arrives through `send_prompt`. `one_shot` is the
    exception: a run told to end with its first turn and given no turn to run
    would connect and immediately disconnect."""
    if not settings.agent_sdk.enabled:
        raise LaunchRefused("agent_sdk disabled")
    if one_shot and not (prompt or "").strip():
        raise LaunchRefused("a one-shot run needs a prompt — it ends with its "
                            "first turn")
    if registry.active_run_count() >= settings.agent_sdk.max_concurrent_runs:
        raise AtCapacity("max_concurrent_runs reached")


def launch_run(prompt: str, *, cwd: str | None = None,
               env: dict[str, str] | None = None,
               permission_mode: str = "", model: str = "", effort: str = "",
               one_shot: bool = False,
               resume: str | None = None,
               images: list | None = None,
               trace_id: str | None = None) -> RunHandle:
    """Schedule a run on the shared loop and return its completion handle.

    This is the programmatic entry point: `env` reaches the launched agent's
    process (as an overlay on this one's), and `permission_mode` / `model`
    override the global defaults for this run alone. `one_shot` ends the
    session with its first turn instead of leaving it open for follow-ups.
    `resume` continues an earlier session instead of starting a fresh one.

    `images` are `{media_type, data_b64}` entries delivered WITH the launch
    prompt, as content blocks beside its text. They stay off the announced
    prompt span for the same reason a composer's staged image does: the span is
    the trace's copy of what was *said*, and the bytes belong to the turn.

    `trace_id` reuses an earlier run's identity rather than minting one, which
    is what makes resuming a stopped run *the same session* to every reader:
    the row is revived, the spans keep landing on one trace, and the child
    keeps its own session id, so the pair stays aliased. An id this process is
    already running — or already starting — under is refused rather than fused
    into the run holding it.
    """
    refuse_restricted_resume(resume, trace_id)
    _refuse_unless_launchable(prompt, one_shot)
    if resume and not permission_mode:
        inherited = (
            store.recorded_permission_mode(resume)
            or store.recorded_permission_mode(trace_id or "")
        )
        if inherited in client.PERMISSION_MODES:
            permission_mode = inherited
    reused = bool(trace_id)
    trace_id = trace_id or f"sdk-{uuid.uuid4().hex[:12]}"
    # Claimed before the run is scheduled, because ownership has to be true
    # before the child exists: the runner registers only after `connect()` has
    # spawned it, and two launches reusing one trace id inside that window
    # would both be admitted — the second runner replacing the first, whose
    # teardown then evicts it, orphaning a live child.
    token = object()
    if not registry.reserve_run(trace_id, token):
        raise LaunchRefused("that run is already starting")
    # The child keeps the id it is resumed under (`fork_session=False`), so
    # the alias the runner would learn from the first message is already known
    # here — and a resume may carry no prompt at all, in which case no message
    # ever arrives and it would never be learned. Until it is registered, the
    # operator's card is open on an id nothing owns, and its first prompt falls
    # through to the tmux bridge: a pane, not this run.
    registry.register_alias(resume or "", trace_id)
    _retire_terminal_claim(resume)
    # Both halves of the alias group: `resume` is the child session id, which
    # is the one a trace read resolves to.
    revived = store.revive_trace_session(trace_id, resume or "") if reused else []
    try:
        # Ordered inside the try, and after the loop: the announcement is a
        # durable write with no undo, so everything that can still refuse the
        # launch happens first, while the reservation and the revive still get
        # their rollback if anything here raises. Only
        # `run_coroutine_threadsafe` is left after it, and a live loop does not
        # refuse work — otherwise the card would show a session holding a
        # prompt no run was ever scheduled for.
        loop = _ensure_loop()
        announced = _announce_prompt(trace_id, prompt, images)
        options = client.RunOptions(env=dict(env or {}),
                                    permission_mode=permission_mode,
                                    model=model, effort=effort)
        future = asyncio.run_coroutine_threadsafe(
            run_session(trace_id, prompt, cwd=cwd, options=options,
                        one_shot=one_shot, resume=resume, images=images,
                        prompt_announced=announced),
            loop)
    except BaseException:
        registry.release_run(trace_id, token)
        _undo_revive(trace_id, revived)
        raise
    # The revive is optimistic — it declared the session live before the child
    # existed — so its undo has to run on every terminal path, hence the
    # `finally`: a raise inside `_on_done` must not be the reason a session is
    # left claiming to be live forever. Chained beside `_on_done` rather than
    # inside it because the test suite's spawn guard replaces that function.
    def _finish(f):
        try:
            _on_done(trace_id, token, f)
        finally:
            _undo_revive(trace_id, revived)

    future.add_done_callback(_finish)
    log.write("sdk_run_launched", trace_id=trace_id, cwd=cwd,
              one_shot=one_shot, resumed_from=resume)
    return RunHandle(trace_id, future)


def launch(prompt: str, *, cwd: str | None = None,
           model: str = "", effort: str = "", permission_mode: str = "",
           one_shot: bool = False, resume: str | None = None,
           trace_id: str | None = None) -> str:
    """Start a session for `prompt` and return its trace id immediately.

    Returns as soon as the run is scheduled — the agent works on the shared
    loop while the caller's request completes, which is what lets `/live` show
    the session and answer its questions while it runs. The run does not end
    with the prompt: it stays open for follow-ups (`send_prompt`) until it is
    stopped or goes idle, unless `one_shot`.

    The operator's launch path, so the per-run overrides an operator can pick
    on `/live` travel here rather than only through `launch_run`.
    """
    return launch_run(prompt, cwd=cwd, model=model, effort=effort,
                      permission_mode=permission_mode, one_shot=one_shot,
                      resume=resume, trace_id=trace_id).trace_id


def launch_channel(runner, prompt: str, *, cwd: str | None = None,
                   model: str = "", permission_mode: str = "",
                   effort: str = "", one_shot: bool = False,
                   resume: str | None = None, **turn_options: str) -> str:
    """`launch` for a provider whose session runs over its own structured
    channel (`AgentProvider.channel_launcher`, kimi's ACP).

    The channel answers with the real session id before the first turn, so
    there is no `sdk-…` placeholder: a fresh run is traced under that id, and
    a resume is taken over under the id it continues. A resume is reserved for
    the handshake — the channel registers the handle only once the session is
    loaded, and two clicks inside that window would load one session twice —
    and its trace row is revived up front for the same reason `launch_run`
    revives one.
    """
    refuse_restricted_resume(resume)
    _refuse_unless_launchable(prompt, one_shot)
    token = object()
    if resume and not registry.reserve_run(resume, token):
        raise LaunchRefused("that session is already starting")
    revived = store.revive_trace_session(resume) if resume else []
    try:
        handle = runner(prompt, cwd=cwd, model=model,
                        permission_mode=permission_mode, effort=effort,
                        one_shot=one_shot, resume=resume, **turn_options)
    except BaseException:
        registry.release_run(resume or "", token)
        _undo_revive(resume or "", revived)
        raise
    registry.hand_over_reservation(resume or "", token, handle)
    # On close, not on the handle's settle: an interrupted turn settles it
    # while the session is still open, which would spend the undo early.
    handle.add_close_callback(lambda: _undo_revive(handle.trace_id, revived))
    log.write("sdk_run_launched", trace_id=handle.trace_id, cwd=cwd,
              one_shot=one_shot, resumed_from=resume, launch="channel")
    return handle.trace_id


def end_after_turn(trace_id: str) -> tuple[bool, str]:
    """End a run once the turn now running has finished. Any thread.

    Unlike `registry.stop_run` nothing is interrupted: the queue is closed, so
    the pump stops at the next turn boundary and the teardown still waits out
    delegated work (`_settle_stream`). A run that is idle ends at once.
    """
    handle = registry._acp_handle(trace_id)
    if handle is not None:
        ended, detail = handle.end_after_turn()
        log.write("sdk_run_end_after_turn", trace_id=trace_id, launch="acp")
        return ended, detail
    runner, refusal = registry._live_runner(trace_id)
    if runner is None:
        return False, refusal
    if runner.is_stopping:
        return True, "already ending"
    try:
        runner.loop.call_soon_threadsafe(runner.close, "completed")
    except RuntimeError:
        return False, "agent session is no longer running"
    log.write("sdk_run_end_after_turn", trace_id=trace_id)
    return True, "ending after this turn"


def send_prompt(trace_id: str, text: str) -> tuple[bool, str]:
    """Queue a follow-up prompt onto a run this process owns.

    Reachability is the registry's answer, not the stored status: a `running`
    row left behind by a previous process names a session nobody can talk to.
    """
    if not (text or "").strip():
        return False, "prompt required"
    return registry.submit_prompt(trace_id, text)
