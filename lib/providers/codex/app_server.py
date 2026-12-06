"""Stdio JSON-RPC client for `codex app-server`.

Two modes over one pipe. Until `listen()` the caller blocks on each response
and the lines in between are dropped (notifications) or refused (server
requests) — enough for the one-shot hook-trust calls. `listen()` hands the
pipe to a reader thread: responses settle the request awaiting them by id,
notifications go to a callback, and server requests run their registered
handler on a thread of their own, since an approval handler blocks until the
operator answers. A server request with no handler is answered with a
JSON-RPC error so the server never waits on us.
"""

from __future__ import annotations

import itertools
import json
import shutil
import subprocess
import threading
from concurrent.futures import Future

from lib.activity_log import get_activity_logger

log = get_activity_logger("hooks")

CLIENT_NAME = "regin"
CLIENT_VERSION = "0.1"
_METHOD_NOT_FOUND = -32601
_INTERNAL_ERROR = -32603


class AppServerError(RuntimeError):
    """The app-server could not be started, died, or answered with an error."""


def codex_binary() -> str | None:
    return shutil.which("codex")


class AppServer:
    """`with AppServer() as srv: srv.request('hooks/list', {...})`."""

    def __init__(self, binary: str | None = None, env: dict | None = None,
                 cwd: str | None = None):
        self._binary = binary or codex_binary()
        self._env = env
        self._cwd = cwd
        self._proc: subprocess.Popen | None = None
        self._ids = itertools.count(1)
        self._send_lock = threading.Lock()
        self._pending: dict[int, Future] = {}
        self._pending_lock = threading.Lock()
        self._listening = False
        self._exited = False
        self._handlers: dict = {}
        self._inline_handlers: dict = {}
        self._on_notification = None
        self._on_exit = None

    def __enter__(self) -> "AppServer":
        self.start()
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    @property
    def pid(self) -> int | None:
        proc = self._proc
        return proc.pid if proc is not None else None

    def start(self, *, experimental_api: bool = False, explicit_stdio: bool = False) -> dict:
        if not self._binary:
            raise AppServerError("codex is not on PATH")
        command = [self._binary, "app-server"]
        if explicit_stdio:
            command += ["--listen", "stdio://"]
        try:
            self._proc = subprocess.Popen(
                command,
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                text=True, encoding="utf-8", bufsize=1, env=self._env, cwd=self._cwd,
            )
        except OSError as exc:
            raise AppServerError(f"could not start codex app-server: {exc}") from exc
        return self._initialize(experimental_api)

    def _initialize(self, experimental_api: bool) -> dict:
        params = {"clientInfo": {"name": CLIENT_NAME, "version": CLIENT_VERSION}}
        if experimental_api:
            params["capabilities"] = {"experimentalApi": True}
        result = self.request("initialize", params)
        self._send({"jsonrpc": "2.0", "method": "initialized"})
        return result

    def listen(self, on_notification=None, handlers: dict | None = None,
               on_exit=None, *, inline_handlers: dict | None = None) -> None:
        """Start the reader thread. `handlers` maps a server-request method
        to `fn(params) -> result`. Non-waiting `inline_handlers` receive
        `fn(request_id, params)` in wire order and send their own replies.
        返回 False 时继续使用常规请求处理。"""
        self._on_notification = on_notification
        self._handlers = dict(handlers or {})
        self._inline_handlers = dict(inline_handlers or {})
        self._on_exit = on_exit
        self._listening = True
        threading.Thread(target=self._read_loop, daemon=True,
                         name="codex-app-server-reader").start()

    def close(self) -> None:
        proc, self._proc = self._proc, None
        if proc is None:
            return
        try:
            proc.stdin.close()
        except OSError:
            pass
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()

    def request(self, method: str, params: dict | None = None) -> dict:
        rid = next(self._ids)
        msg = {"jsonrpc": "2.0", "id": rid, "method": method, "params": params or {}}
        if not self._listening:
            self._send(msg)
            return self._await_inline(method, rid)
        future: Future = Future()
        with self._pending_lock:
            if self._exited:
                raise AppServerError(f"{method}: app-server has exited")
            self._pending[rid] = future
        try:
            self._send(msg)
        except AppServerError:
            with self._pending_lock:
                self._pending.pop(rid, None)
            raise
        return self._result(method, future.result())

    def _await_inline(self, method: str, rid: int) -> dict:
        while True:
            msg = self._read()
            if msg.get("id") == rid and "method" not in msg:
                return self._result(method, msg)
            self._before_listening(msg)

    def _before_listening(self, msg: dict) -> None:
        if "method" in msg and "id" in msg:
            self._refuse(msg)

    def _result(self, method: str, msg: dict) -> dict:
        if "error" in msg:
            err = msg["error"] or {}
            raise AppServerError(f"{method}: {err.get('message', err)}")
        return msg.get("result") or {}

    def _refuse(self, msg: dict) -> None:
        log.write("server_request_refused", method=msg.get("method"))
        self._send({"jsonrpc": "2.0", "id": msg["id"],
                    "error": {"code": _METHOD_NOT_FOUND,
                              "message": f"unsupported: {msg.get('method')}"}})

    def respond(self, request_id: int | str, result: dict) -> None:
        if self._exited:
            raise AppServerError("app-server has exited")
        self._send({"jsonrpc": "2.0", "id": request_id, "result": result})

    def _send(self, msg: dict) -> None:
        proc = self._proc
        if proc is None:
            raise AppServerError("app-server is not running")
        try:
            with self._send_lock:
                proc.stdin.write(json.dumps(msg) + "\n")
                proc.stdin.flush()
        except (BrokenPipeError, OSError, ValueError) as exc:
            raise AppServerError(f"app-server closed its input: {exc}") from exc

    def _read(self) -> dict:
        while True:
            line = self._proc.stdout.readline()
            if not line:
                raise AppServerError("app-server exited before answering")
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            if isinstance(msg, dict):
                return msg

    # ── listening mode ───────────────────────────────────────────

    def _messages(self):
        proc = self._proc
        if proc is None:
            return
        for line in proc.stdout:
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            if isinstance(msg, dict):
                yield msg

    def _read_loop(self) -> None:
        try:
            for msg in self._messages():
                self._dispatch(msg)
        except (AppServerError, OSError, ValueError):
            pass
        finally:
            self._mark_exited()

    def _dispatch(self, msg: dict) -> None:
        method = msg.get("method")
        if method is None:
            with self._pending_lock:
                future = self._pending.pop(msg.get("id"), None)
            if future is not None:
                future.set_result(msg)
            return
        if "id" not in msg:
            self._notify(method, msg.get("params") or {})
            return
        inline = self._inline_handlers.get(method)
        if inline is not None and inline(msg["id"], msg.get("params") or {}) is not False:
            return
        handler = self._handlers.get(method)
        if handler is None:
            self._refuse(msg)
            return
        threading.Thread(target=self._serve, args=(handler, msg), daemon=True,
                         name=f"codex-request-{method}").start()

    def _notify(self, method: str, params: dict) -> None:
        if self._on_notification is None:
            return
        try:
            self._on_notification(method, params)
        except Exception:  # noqa: BLE001 — one bad notification must not kill the reader
            log.error("app_server_notification_failed", method=method, exc_info=True)

    def _serve(self, handler, msg: dict) -> None:
        try:
            reply = {"result": handler(msg.get("params") or {})}
        except Exception as exc:  # noqa: BLE001 — the server must get an answer
            log.error("app_server_request_failed", method=msg.get("method"), exc_info=True)
            reply = {"error": {"code": _INTERNAL_ERROR, "message": str(exc)}}
        try:
            self._send({"jsonrpc": "2.0", "id": msg["id"], **reply})
        except AppServerError:
            log.error("app_server_reply_unsent", method=msg.get("method"))

    def _mark_exited(self) -> None:
        with self._pending_lock:
            self._exited = True
            pending, self._pending = list(self._pending.values()), {}
        for future in pending:
            future.set_result({"error": {"message": "app-server exited"}})
        if self._on_exit is not None:
            try:
                self._on_exit()
            except Exception:  # noqa: BLE001 — teardown must not raise
                log.error("app_server_exit_callback_failed", exc_info=True)
