from __future__ import annotations

import os
from concurrent.futures import Future
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from threading import Lock
from uuid import uuid4

from lib.activity_log import get_activity_logger
from lib.agent_acp import registry as acp_registry
from lib.agent_bridge import child_env
from lib.notifications import hub
from lib.providers.codex.app_server import AppServer, AppServerError

from .approval_scope import (OBSERVED_MESSAGE_TOOLS, approval_arguments,
                             memory_approval, observed_details, same_arguments)
from .approvals import ApprovalResolution, RpcId

ELICITATION = "mcpServer/elicitation/request"
TOOL = "send_to_user"
MCP_SERVER = "regin"
DECISIONS = ("allow_once", "cancel")
UNAVAILABLE = ApprovalResolution(False, "该审批请求已失效或不属于此会话。", True)
_UNCONFIRMED = ApprovalResolution(False, "请求已关闭，Codex 未确认此决定生效。", True)
log = get_activity_logger("agent_codex")

_lock = Lock()
_owners: dict[str, _Connection] = {}


@dataclass(frozen=True)
class Target:
    connection_id: str
    generation: str
    request_id: RpcId

    @classmethod
    def parse(cls, data) -> Target | None:
        if not isinstance(data, dict):
            return None
        connection_id = data.get("connectionId")
        generation = data.get("generation")
        request_id = data.get("requestId")
        if not isinstance(connection_id, str) or not isinstance(generation, str):
            return None
        if type(request_id) not in (int, str):
            return None
        return cls(connection_id, generation, request_id)


@dataclass
class _Request:
    request_id: RpcId
    turn_id: str
    arguments: dict
    parked_at: str
    item_id: str | None
    server_name: str
    tool: str
    decision: str | None = None
    settlement: Future[ApprovalResolution] | None = None


def _changed() -> None:
    hub.broadcast_event(hub.CODEX_APPROVALS_EVENT, {}, topic=hub.CODEX_APPROVALS_TOPIC)


def _item_confirms(item: dict, decision: str | None) -> bool:
    if decision == "allow_once":
        return item.get("status") == "completed"
    error = item.get("error")
    return (item.get("status") == "failed" and isinstance(error, dict)
            and error.get("message") == "user cancelled MCP tool call")


class _Connection:
    def __init__(self, thread_id: str, server: AppServer, *, tools=frozenset({(MCP_SERVER, TOOL)})):
        self.thread_id = thread_id
        self.server = server
        self.tools = tools
        self.connection_id = uuid4().hex
        self.generation = uuid4().hex
        self._lock = Lock()
        self._close_lock = Lock()
        self._closed = False
        self._bound = False
        self._seen: set[RpcId] = set()
        self._active_turns: set[str] = set()
        self._requests: dict[RpcId, _Request] = {}
        self._items: dict[str, dict[str, dict]] = {}
        self._awaiting_result: dict[tuple[str, str], _Request] = {}

    def _request(self, request_id: RpcId, params: dict) -> bool | None:
        if type(request_id) not in (int, str):
            return
        with self._lock:
            if self._closed or request_id in self._seen:
                return
            self._seen.add(request_id)
            request = self._parse_request(request_id, params)
            if request is None:
                return False
            self._requests[request_id] = request
        _changed()

    def _parse_request(self, request_id: RpcId, params: dict) -> _Request | None:
        if not isinstance(params, dict) or params.get("threadId") != self.thread_id:
            return None
        turn_id = params.get("turnId")
        if not isinstance(turn_id, str) or turn_id not in self._active_turns:
            return None
        meta = params.get("_meta")
        if params.get("mode") != "form" or not isinstance(meta, dict):
            return None
        server_name, tool = params.get("serverName"), meta.get("tool_name")
        if not isinstance(server_name, str) or not isinstance(tool, str):
            return None
        if (server_name, tool) not in self.tools or meta.get("codex_approval_kind") != "mcp_tool_call":
            return None
        arguments = approval_arguments(tool, meta.get("tool_params"))
        if arguments is None:
            return None
        item_id = self._unique_item(turn_id, server_name, tool, arguments)
        if item_id is None and memory_approval(tool, arguments):
            return None
        return _Request(request_id, turn_id, arguments, datetime.now().isoformat(), item_id,
                        server_name, tool)

    def _unique_item(self, turn_id: str, server_name: str, tool: str, arguments: dict) -> str | None:
        # 表单未携带工具项 ID。只有回合内存在唯一候选时才能确认结果。
        matches = [item_id for item_id, item in self._items.get(turn_id, {}).items()
                   if (item.get("server"), item.get("tool")) == (server_name, tool)
                   and same_arguments(item.get("arguments"), arguments)]
        if len(matches) != 1:
            return None
        item_id = matches[0]
        if any(req.turn_id == turn_id and req.item_id == item_id
               for req in self._requests.values()) or (turn_id, item_id) in self._awaiting_result:
            return None
        return item_id

    def _notification(self, method: str, params: dict) -> None:
        if params.get("threadId") != self.thread_id:
            return
        if method == "serverRequest/resolved":
            self._settled(params.get("requestId"))
        elif method in ("turn/started", "turn/completed"):
            self._turn_event(method, params.get("turn"))
        elif method in ("item/started", "item/completed"):
            self._item_event(method, params.get("turnId"), params.get("item"))
        elif method == "thread/closed":
            self.disconnect()

    def _item_event(self, method: str, turn_id: str, item: dict) -> None:
        if not isinstance(item, dict) or item.get("type") != "mcpToolCall":
            return
        item_id = item.get("id")
        if not isinstance(turn_id, str) or not isinstance(item_id, str):
            return
        withdrawn = None
        with self._lock:
            if turn_id not in self._active_turns:
                return
            items = self._items.setdefault(turn_id, {})
            if method == "item/started":
                if (item.get("server"), item.get("tool")) in self.tools:
                    items[item_id] = item
                return
            items.pop(item_id, None)
            current = self._awaiting_result.pop((turn_id, item_id), None)
            withdrawn = self._pop_item_request(turn_id, item_id)
            current = current or withdrawn
            if current is not None and current.settlement is not None:
                self._confirm(current, item)
        if withdrawn:
            self._request_settled(withdrawn)
            _changed()

    def _pop_item_request(self, turn_id: str, item_id: str) -> _Request | None:
        request_id = next((rid for rid, req in self._requests.items()
                           if (req.turn_id, req.item_id) == (turn_id, item_id)), None)
        return self._requests.pop(request_id, None)

    def _confirm(self, current: _Request, item: dict) -> None:
        if ((item.get("server"), item.get("tool")) == (current.server_name, current.tool)
                and same_arguments(item.get("arguments"), current.arguments)
                and _item_confirms(item, current.decision)):
            result = ApprovalResolution(True, "Codex 已确认审批决定生效。", True)
        else:
            result = _UNCONFIRMED
        current.settlement.set_result(result)

    def _turn_event(self, method: str, turn: dict) -> None:
        turn_id = turn.get("id") if isinstance(turn, dict) else None
        if not isinstance(turn_id, str) or not turn_id:
            return
        if method == "turn/completed":
            self._end_turn(turn_id)
        else:
            with self._lock:
                if not self._closed:
                    self._active_turns.add(turn_id)

    def _settled(self, request_id: RpcId) -> None:
        if type(request_id) not in (int, str):
            return
        with self._lock:
            current = self._requests.pop(request_id, None)
            if current and current.settlement is not None:
                if current.item_id is None:
                    current.settlement.set_result(_UNCONFIRMED)
                else:
                    self._awaiting_result[current.turn_id, current.item_id] = current
        if current:
            self._request_settled(current)
            _changed()

    def _request_settled(self, current: _Request) -> None:
        pass

    def _end_turn(self, turn_id: str) -> None:
        with self._lock:
            self._active_turns.discard(turn_id)
            self._items.pop(turn_id, None)
            closed = [rid for rid, req in self._requests.items() if req.turn_id == turn_id]
            for request_id in closed:
                self._fail(self._requests.pop(request_id), "所属回合已结束")
            awaiting = [key for key in self._awaiting_result if key[0] == turn_id]
            for key in awaiting:
                self._awaiting_result.pop(key).settlement.set_result(_UNCONFIRMED)
        if closed:
            _changed()

    def _fail(self, current: _Request, detail: str) -> None:
        if current.settlement is not None:
            current.settlement.set_result(
                ApprovalResolution(False, f"决定未交付。{detail}。", True))

    def _invalidate(self) -> None:
        with self._lock:
            self._closed = True
            self._active_turns.clear()
            self._items.clear()
            for current in self._requests.values():
                self._fail(current, "Codex 连接已关闭")
            self._requests.clear()
            for current in self._awaiting_result.values():
                current.settlement.set_result(_UNCONFIRMED)
            self._awaiting_result.clear()

    def close(self) -> None:
        with self._close_lock:
            self.disconnect()
            self.server.close()
            with _lock:
                if _owners.get(self.thread_id) is self:
                    del _owners[self.thread_id]

    def disconnect(self) -> None:
        self._invalidate()
        self._connection_closed()

    def _connection_closed(self) -> None:
        _changed()

    def _reply(self, current: _Request, decision: str) -> None:
        result = ({"action": "accept", "content": {}} if decision == "allow_once"
                  else {"action": "cancel", "content": None})
        try:
            self.server.respond(current.request_id, result)
        except AppServerError:
            log.error("external_codex_approval_unsent", trace_id=self.thread_id, exc_info=True)
            del self._requests[current.request_id]
            self._fail(current, "Codex 连接写入失败")

    def decide(self, target: Target, decision: str) -> ApprovalResolution:
        with self._lock:
            if (target.connection_id, target.generation) != (self.connection_id, self.generation):
                return UNAVAILABLE
            current = self._requests.get(target.request_id)
            if current is None:
                return UNAVAILABLE
            if decision not in DECISIONS:
                return ApprovalResolution(False, "该请求不支持此决定。", False)
            if current.settlement is not None:
                return ApprovalResolution(False, "已有决定在等待 Codex 确认。", False)
            settlement: Future[ApprovalResolution] = Future()
            current.settlement = settlement
            current.decision = decision
            self._reply(current, decision)
        _changed()
        return settlement.result()

    def _card(self, current: _Request) -> dict:
        sending = current.settlement is not None
        return {
            "target": {"threadId": self.thread_id, "connectionId": self.connection_id,
                       "generation": self.generation, "requestId": current.request_id},
            "item": {"threadId": self.thread_id, "turnId": current.turn_id,
                     "itemId": current.item_id},
            "server": current.server_name,
            "tool": current.tool,
            "args": current.arguments,
            "details": observed_details(current.server_name, current.tool, current.arguments),
            "state": "sending" if sending else "pending",
            "decision_options": [] if sending else list(DECISIONS),
        }

    def pending(self) -> list[tuple[str, dict]]:
        with self._lock:
            return [(current.parked_at, self._card(current))
                    for current in self._requests.values()]

    def start_turn(self, prompt: str) -> None:
        self._require_message_tool()
        self.server.request("turn/start", {
            "threadId": self.thread_id, "input": [{"type": "text", "text": prompt}],
        })

    def _require_message_tool(self) -> None:
        response = self.server.request("mcpServerStatus/list", {
            "threadId": self.thread_id, "serverName": MCP_SERVER, "detail": "toolsAndAuthOnly",
        })
        for entry in response.get("data", []):
            if entry.get("name") == MCP_SERVER and entry.get("runtimeStatus") == "connected":
                if TOOL in (entry.get("tools") or {}):
                    return
        raise AppServerError("Codex 尚未在此线程接通 regin 的 send_to_user 工具。")

    def is_bound(self) -> bool:
        with self._lock:
            return self._bound and not self._closed


def owner_for(thread_id: str) -> _Connection | None:
    with _lock:
        owner = _owners.get(thread_id)
    return owner if owner and owner.is_bound() else None


def resume(thread_id: str, *, cwd: str | None = None, home: Path | None = None) -> _Connection:
    """调用前须取得操作者的接管确认，并验证原运行时已释放线程。"""
    env = child_env(os.environ)
    if home is not None:
        env["CODEX_HOME"] = str(home)
    env["REGIN_EXTERNAL_CODEX_APPROVAL_THREAD"] = thread_id
    server = AppServer(cwd=cwd, env=env)
    owner = _Connection(thread_id, server)
    with _lock:
        if thread_id in _owners or acp_registry.is_owned(thread_id):
            raise AppServerError("该线程已有 regin 连接。")
        _owners[thread_id] = owner
    bound = False
    try:
        server.start(explicit_stdio=True)
        result = server.request("thread/resume", {"threadId": thread_id})
        thread = result.get("thread")
        if not isinstance(thread, dict) or thread.get("id") != thread_id:
            raise AppServerError("Codex 恢复的线程与接管目标不符。")
        _retire_terminal_observations(thread_id)
        server.listen(on_notification=owner._notification, on_exit=owner.close,
                      inline_handlers={ELICITATION: owner._request})
        with owner._lock:
            owner._bound = True
        bound = True
    finally:
        if not bound:
            owner.close()
    _changed()
    return owner


def _retire_terminal_observations(thread_id: str) -> None:
    from sqlalchemy import func, update

    from lib.orm import SessionLocal
    from lib.orm.models import SessionSpan

    with SessionLocal() as db:
        db.exec(update(SessionSpan).where(
            SessionSpan.trace_id == thread_id,
            SessionSpan.name == "permission.request",
            SessionSpan.status_code == "PENDING",
            func.json_extract(SessionSpan.attributes, "$.tool_name").in_(OBSERVED_MESSAGE_TOOLS),
        ).values(status_code="UNSET"))
        db.commit()


def decide(thread_id: str, data, decision: str) -> ApprovalResolution:
    target = Target.parse(data)
    if target is None or data.get("threadId") != thread_id:
        return UNAVAILABLE
    with _lock:
        owner = _owners.get(thread_id)
    if owner:
        return owner.decide(target, decision)
    managed = getattr(acp_registry.get(thread_id), "mcp_approvals", None)
    if managed is not None:
        return managed.decide(target, decision)
    from .daemon_approvals import decide_observed

    return decide_observed(thread_id, target, decision)


def pending() -> list[tuple[str, dict]]:
    with _lock:
        owners = list(_owners.values())
    owners.extend(handle.mcp_approvals for handle in acp_registry.handles()
                  if getattr(handle, "mcp_approvals", None) is not None)
    return [card for owner in owners for card in owner.pending()]
