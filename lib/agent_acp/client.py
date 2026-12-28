"""A minimal ACP v1 client: one subprocess, one reader thread, request ids."""

from __future__ import annotations

import inspect
import itertools
import json
import os
import queue
import shutil
import subprocess
import threading
from dataclasses import dataclass

from lib.activity_log import get_activity_logger
from lib.agent_bridge import child_env

log = get_activity_logger("agent_acp")

DEFAULT_HANDSHAKE_TIMEOUT = 30.0


class AcpError(RuntimeError):
    """The subprocess died, the wire broke, or the server answered with an
    error other than the ones with dedicated types."""


class AcpRpcError(AcpError):
    """JSON-RPC error answered by a live agent (the wire is still up)."""


class AcpTurnBusy(AcpError):
    """session/prompt while a turn is in flight: JSON-RPC -32600 with
    data.code 'turn.agent_busy' (no queueing on the ACP wire)."""


class AcpLaunchRefused(AcpError):
    """Structured refusal before anything is spawned or asked."""


@dataclass(frozen=True)
class PromptResult:
    """What settled the prompt request."""

    stop_reason: str


def binary_argv(binary: str, *args: str) -> list[str]:
    """`[<binary on PATH>, *args]`, refusing when the binary is absent."""
    path = shutil.which(binary)
    if not path:
        raise AcpLaunchRefused(f"{binary} CLI not found on PATH")
    return [path, *args]


def _provider_acp_argv(provider, permission_mode: str = "") -> list[str] | None:
    acp_argv = provider.acp_argv
    try:
        params = inspect.signature(acp_argv).parameters
    except (TypeError, ValueError):
        params = {}
    if "permission_mode" in params:
        return acp_argv(permission_mode=permission_mode)
    return acp_argv()


def resolve_acp_command(cmd: list[str] | None, provider=None, *,
                        permission_mode: str = "") -> list[str]:
    """The argv to spawn: `cmd` verbatim, else `provider.acp_argv()` (kimi
    when no provider is named)."""
    if cmd is not None:
        return list(cmd)
    if provider is None:
        from lib.providers.registry import build_provider  # noqa: PLC0415
        provider = build_provider("kimi")
    argv = _provider_acp_argv(provider, permission_mode)
    if not argv:
        raise AcpLaunchRefused(f"{provider.provider_id} speaks no ACP")
    return argv


def _mode_id(item: object) -> str | None:
    if isinstance(item, str) and item:
        return item
    if isinstance(item, dict):
        mid = item.get("id")
        return mid if isinstance(mid, str) and mid else None
    return None


def _config_modes(options: list[dict]) -> list[str] | None:
    from lib.providers.launch_caps import option_values

    for option in options:
        if isinstance(option, dict) and option.get("category") == "mode":
            return [entry["value"] for entry in option_values(option.get("options"))]
    return None


def _extract_mode_ids(result: object) -> list[str] | None:
    if not isinstance(result, dict):
        return None
    configured = _config_modes(result.get("configOptions") or [])
    if configured is not None:
        return configured
    if "modes" not in result:
        return None
    modes = result.get("modes")
    raw = modes.get("availableModes") if isinstance(modes, dict) else modes
    if not isinstance(raw, list):
        return []
    return [mid for item in raw if (mid := _mode_id(item))]


class AcpClient:
    """One ACP agent child process (`kimi acp`, `codebuddy --acp`, …).

    `connect()` spawns; every public method after that is safe to call from
    any thread — a single reader thread owns the pipe and settles pending
    requests by id. Reverse-RPC the caller did not register a handler for
    answers methodNotFound, which is how the server learns this client does
    not serve fs/terminal/elicitation.
    """

    def __init__(self, cmd: list[str] | None = None,
                 env: dict[str, str] | None = None,
                 cwd: str | None = None, provider=None,
                 mcp_servers: list | None = None,
                 permission_mode: str = "") -> None:
        self._cmd = cmd
        self._provider = provider
        self._env = env
        self._cwd = cwd
        self._mcp_servers = mcp_servers or []
        self._permission_mode = permission_mode
        self._proc: subprocess.Popen | None = None
        self._ids = itertools.count(1)
        self._pending: dict[int, queue.Queue] = {}
        self._handlers: dict[str, object] = {
            # A client nobody parks for (a probe, a bare handshake) answers
            # with the one outcome that is neither allow nor a fabricated
            # deny; a launched run replaces this with its operator park.
            "session/request_permission": _cancel_permission,
            "elicitation/create": _cancel_elicitation,
        }
        self._blocking: set[str] = set()
        self._update_callbacks: list[object] = []
        self._update_listeners: list[object] = []
        self._send_lock = threading.Lock()
        self._closed = False
        self.config_options: list[dict] = []
        self.available_modes: list[str] = []

    # ── lifecycle ──────────────────────────────────────────────

    def connect(self) -> None:
        argv = resolve_acp_command(
            self._cmd, self._provider, permission_mode=self._permission_mode)
        provider_env = (
            self._provider.acp_env()
            if self._provider is not None and hasattr(self._provider, "acp_env")
            else None
        ) or {}
        env = child_env({**os.environ, **provider_env, **(self._env or {})})
        try:
            self._proc = subprocess.Popen(
                argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, text=True, bufsize=1,
                env=env, cwd=self._cwd)
        except (OSError, ValueError) as exc:
            raise AcpLaunchRefused(str(exc)) from exc
        threading.Thread(target=self._read_loop, daemon=True,
                         name="acp-reader").start()

    @property
    def pid(self) -> int | None:
        """The child pid, for the `agent_runs` row. None before `connect()`
        and after `close()`."""
        proc = self._proc
        return proc.pid if proc is not None else None

    def close(self) -> None:
        self._closed = True
        proc, self._proc = self._proc, None
        if proc is None:
            return
        try:
            proc.terminate()
            proc.wait(timeout=5)
        except Exception:  # noqa: BLE001 — teardown must not raise
            proc.kill()

    def __enter__(self) -> "AcpClient":
        self.connect()
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # ── ACP surface ────────────────────────────────────────────

    def initialize(self, timeout: float = DEFAULT_HANDSHAKE_TIMEOUT) -> dict:
        client_caps = (
            self._provider.acp_client_capabilities()
            if self._provider is not None
            else {}
        )
        result = self._request("initialize", {
            "protocolVersion": 1,
            # fs/terminal are never advertised; providers opt into elicitation
            # via `acp_client_capabilities()`.
            "clientCapabilities": client_caps,
        }, timeout=timeout)
        self._remember_options(result)
        return result

    def session_new(self, cwd: str,
                    timeout: float = DEFAULT_HANDSHAKE_TIMEOUT) -> str:
        result = self._request("session/new", {"cwd": cwd, "mcpServers": self._mcp_servers},
                               timeout=timeout)
        self._cache_options(result)
        self._remember_options(result)
        return result["sessionId"]

    def session_load(self, session_id: str, cwd: str,
                     timeout: float = DEFAULT_HANDSHAKE_TIMEOUT) -> None:
        """Take over an existing session under its own id. The agent replays
        the conversation as `session/update` notifications before answering;
        only an agent declaring `loadSession` serves this."""
        result = self._request("session/load", {"sessionId": session_id,
                                                "cwd": cwd, "mcpServers": self._mcp_servers},
                               timeout=timeout)
        self._cache_options(result)
        self._remember_options(result)

    def session_resume(self, session_id: str, cwd: str,
                       timeout: float = DEFAULT_HANDSHAKE_TIMEOUT) -> None:
        """Resume an existing session without replaying history, for agents
        declaring `sessionCapabilities.resume`."""
        result = self._request("session/resume", {"sessionId": session_id,
                                                  "cwd": cwd, "mcpServers": self._mcp_servers},
                               timeout=timeout)
        self._cache_options(result)
        self._remember_options(result)

    def _remember_options(self, result) -> None:
        """The session's current `configOptions` and `available_modes`. Agents
        return the refreshed set on every change, and the thought_level values
        differ per model."""
        if not isinstance(result, dict):
            return
        if "configOptions" in result:
            self.config_options = list(result.get("configOptions") or [])
        modes = _extract_mode_ids(result)
        if modes is not None:
            self.available_modes = modes

    def _cache_options(self, result) -> None:
        if self._provider is not None:
            from lib.providers.launch_caps import write_acp_options
            write_acp_options(self._provider.provider_id, result)

    def session_set_mode(self, session_id: str, mode: str,
                         timeout: float = DEFAULT_HANDSHAKE_TIMEOUT) -> None:
        self._request("session/set_mode",
                      {"sessionId": session_id, "modeId": mode},
                      timeout=timeout)

    def session_set_model(self, session_id: str, model: str,
                          timeout: float = DEFAULT_HANDSHAKE_TIMEOUT) -> None:
        self._request("session/set_model",
                      {"sessionId": session_id, "modelId": model},
                      timeout=timeout)

    def session_set_config_option(self, session_id: str, config_id: str,
                                  value: str,
                                  timeout: float = DEFAULT_HANDSHAKE_TIMEOUT
                                  ) -> None:
        result = self._request("session/set_config_option",
                               {"sessionId": session_id, "configId": config_id,
                                "value": value}, timeout=timeout)
        self._remember_options(result)

    def session_prompt(self, session_id: str, text: str,
                       on_chunk: object = None,
                       timeout: float | None = None,
                       images: list | None = None) -> PromptResult:
        """`images` are `{media_type, data_b64}` entries, sent as ACP image
        content blocks after the text block."""
        if on_chunk is not None:
            self._update_callbacks.append(on_chunk)
        prompt = [{"type": "text", "text": text}]
        prompt += [{"type": "image", "mimeType": img["media_type"],
                    "data": img["data_b64"]} for img in images or ()]
        try:
            result = self._request("session/prompt", {
                "sessionId": session_id,
                "prompt": prompt,
            }, timeout=timeout)
        finally:
            if on_chunk is not None:
                self._update_callbacks.remove(on_chunk)
        return PromptResult(stop_reason=result.get("stopReason", ""))

    def session_cancel(self, session_id: str) -> None:
        self._notify("session/cancel", {"sessionId": session_id})

    # ── wire ───────────────────────────────────────────────────

    def on_update(self, listener: object) -> None:
        """Call `listener(session_id, update)` for every `session/update`
        notification, on the reader thread."""
        self._update_listeners.append(listener)

    def on_request(self, method: str, handler: object, *,
                   blocking: bool = False) -> None:
        """Answer an agent→client reverse-RPC; the callable returns the
        `result` object echoed back. A `blocking` handler — one that waits on
        a human — runs on its own thread: on the reader thread it would stall
        every update and reply behind it, including the turn it is part of."""
        self._handlers[method] = handler
        if blocking:
            self._blocking.add(method)
        else:
            self._blocking.discard(method)

    def _read_loop(self) -> None:
        assert self._proc is not None and self._proc.stdout is not None
        for line in self._proc.stdout:
            line = line.strip()
            if line:
                self._dispatch(line)
        for pending in self._pending.values():
            pending.put(_DEAD)
        self._pending.clear()

    def _dispatch(self, line: str) -> None:
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            log.read("acp_garbage_line", detail=line[:200])
            return
        if "method" in msg:
            if "id" in msg:
                self._serve_reverse_rpc(msg)
            else:
                self._fan_out(msg)
        elif "id" in msg:
            pending = self._pending.pop(msg["id"], None)
            if pending is not None:
                pending.put(msg)

    def _serve_reverse_rpc(self, msg: dict) -> None:
        method = msg["method"]
        handler = self._handlers.get(method)
        if handler is None:
            self._send({"jsonrpc": "2.0", "id": msg["id"],
                        "error": {"code": -32601,
                                  "message": f"methodNotFound: {method}"}})
            return
        if method in self._blocking:
            threading.Thread(target=self._answer_reverse_rpc,
                             args=(msg, handler), daemon=True,
                             name=f"acp-{method}").start()
            return
        self._answer_reverse_rpc(msg, handler)

    def _answer_reverse_rpc(self, msg: dict, handler) -> None:
        method = msg["method"]
        try:
            result = handler(msg.get("params") or {})
            reply = {"jsonrpc": "2.0", "id": msg["id"],
                     "result": result if result is not None else {}}
        except Exception as exc:  # noqa: BLE001 — answer, don't hang the agent
            log.error("acp_reverse_rpc_failed", method=method, exc_info=True)
            reply = {"jsonrpc": "2.0", "id": msg["id"],
                     "error": {"code": -32603, "message": str(exc)}}
        try:
            self._send(reply)
        except (AcpError, OSError, ValueError):
            # A blocking handler can outlive the wire: the close that
            # cancelled its park is the close that took the pipe away.
            log.read("acp_reverse_rpc_unsent", method=method)

    def _fan_out(self, msg: dict) -> None:
        if msg.get("method") != "session/update":
            return
        params = msg.get("params") or {}
        update = params.get("update") or {}
        for listener in list(self._update_listeners):
            try:
                listener(params.get("sessionId"), update)
            except Exception:  # noqa: BLE001 — a listener must not kill the reader
                log.error("acp_update_listener_failed", exc_info=True)
        if update.get("sessionUpdate") != "agent_message_chunk":
            return
        text = ((update.get("content") or {}).get("text")) or ""
        for callback in list(self._update_callbacks):
            callback(text)

    def _request(self, method: str, params: dict,
                 timeout: float | None) -> dict:
        if self._proc is None or self._closed:
            raise AcpError("ACP client is not connected")
        msg_id = next(self._ids)
        inbox: queue.Queue = queue.Queue(maxsize=1)
        self._pending[msg_id] = inbox
        try:
            self._send({"jsonrpc": "2.0", "id": msg_id, "method": method,
                        "params": params})
            reply = inbox.get(timeout=timeout)
        except queue.Empty as exc:
            raise AcpError(f"ACP request {method} timed out") from exc
        finally:
            self._pending.pop(msg_id, None)
        if reply is _DEAD:
            raise AcpError(f"ACP subprocess exited during {method}")
        if "error" in reply:
            self._raise_error(method, reply["error"])
        return reply.get("result") or {}

    @staticmethod
    def _raise_error(method: str, error: dict) -> None:
        data = error.get("data") or {}
        if error.get("code") == -32600 and data.get("code") == "turn.agent_busy":
            raise AcpTurnBusy(error.get("message") or "turn.agent_busy")
        raise AcpRpcError(f"{method} failed: {error.get('message')}"
                          f" ({error.get('code')})")

    def _notify(self, method: str, params: dict) -> None:
        if self._proc is None:
            raise AcpError("ACP client is not connected")
        self._send({"jsonrpc": "2.0", "method": method, "params": params})

    def _send(self, msg: dict) -> None:
        with self._send_lock:
            proc = self._proc
            if proc is None or proc.stdin is None:
                raise AcpError("ACP client is not connected")
            proc.stdin.write(json.dumps(msg) + "\n")
            proc.stdin.flush()


class _Dead:
    """Sentinel settled on every pending request when the pipe closes."""


_CANCEL_DETAIL = "regin ACP channel: no human on the wire"


def _cancel_permission(params: dict) -> dict:
    """The phase-1 answer to any approval/question on the unattended wire."""
    _record_cancelled(params)
    return {"outcome": {"outcome": "cancelled"}, "message": _CANCEL_DETAIL}


def _cancel_elicitation(_params: dict) -> dict:
    """Default unattended answer to `elicitation/create` when no park is wired."""
    return {"action": "cancel"}


def _record_cancelled(params: dict) -> None:
    """Put the cancellation on the trace as the request's resolution.

    An agent that also runs hooks (codebuddy) files its own PENDING
    `permission.request` for the same call, and nothing else ever resolves
    it — the call was cancelled, so no tool span follows. Left alone it reads
    as a park forever: a blocker card with no answer to give, because this
    wire already gave it. Keyed on the call id, so it retires the park
    whichever of the two writes lands first.
    """
    trace_id = params.get("sessionId")
    call = params.get("toolCall") or {}
    call_id = call.get("toolCallId")
    if not trace_id or not call_id:
        return
    from lib.agent_acp.activity import hook_tool_use_id
    from lib.agent_acp.permissions import meta_tool_name, post_resolution

    post_resolution(trace_id, hook_tool_use_id(call_id), meta_tool_name(call),
                    "cancelled", _CANCEL_DETAIL)


_DEAD = _Dead()
