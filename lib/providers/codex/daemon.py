from __future__ import annotations

import json
from collections import deque
from contextlib import ExitStack
from pathlib import Path

from websockets.exceptions import WebSocketException
from websockets.sync.client import ClientConnection, unix_connect

from lib.settings import settings

from .app_server import AppServer, AppServerError

_CONNECT_TIMEOUT = 3


def control_socket() -> Path:
    return settings.codex_home / "app-server-control" / "app-server-control.sock"


class DaemonServer(AppServer):
    def __init__(self, thread_id: str | None = None) -> None:
        super().__init__()
        self._thread_id = thread_id
        self._socket: ClientConnection | None = None
        self._resources = ExitStack()
        self._buffer: deque[dict] = deque()

    def start(self) -> dict:
        try:
            self._socket = self._resources.enter_context(unix_connect(
                control_socket().resolve(), open_timeout=_CONNECT_TIMEOUT,
                close_timeout=_CONNECT_TIMEOUT, max_size=16 * 1024 * 1024,
            ))
        except (OSError, WebSocketException) as exc:
            raise AppServerError(f"could not connect to local Codex daemon: {exc}") from exc
        try:
            return self._initialize(True)
        except AppServerError:
            self.close()
            raise

    def close(self) -> None:
        self._socket = None
        self._resources.close()

    def _connection(self) -> ClientConnection:
        if self._socket is None:
            raise AppServerError("Codex daemon connection is closed")
        return self._socket

    def _send(self, msg: dict) -> None:
        try:
            self._connection().send(json.dumps(msg))
        except (OSError, WebSocketException) as exc:
            raise AppServerError(f"could not write to local Codex daemon: {exc}") from exc

    def _read(self) -> dict:
        if self._listening and self._buffer:
            return self._buffer.popleft()
        try:
            timeout = None if self._listening else _CONNECT_TIMEOUT
            msg = json.loads(self._connection().recv(timeout=timeout))
        except (OSError, ValueError, WebSocketException) as exc:
            raise AppServerError(f"could not read from local Codex daemon: {exc}") from exc
        if not isinstance(msg, dict):
            raise AppServerError("Codex daemon sent an invalid JSON-RPC message")
        return msg

    def _messages(self):
        while True:
            yield self._read()

    def _before_listening(self, msg: dict) -> None:
        if self._thread_id and (msg.get("params") or {}).get("threadId") == self._thread_id:
            self._buffer.append(msg)

    def _refuse(self, msg: dict) -> None:
        # Another client may own this request. A JSON-RPC error would settle it for everyone.
        pass

    def loaded_threads(self) -> set[str]:
        return set(self.request("thread/loaded/list").get("data") or [])


def loaded_threads() -> set[str]:
    if not control_socket().is_socket():
        return set()
    try:
        with DaemonServer() as server:
            return server.loaded_threads()
    except AppServerError:
        return set()
