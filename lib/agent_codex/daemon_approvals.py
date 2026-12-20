from __future__ import annotations

from dataclasses import dataclass
from threading import Lock

from sqlalchemy import update

from lib.agent_acp import registry as acp_registry
from lib.orm import SessionLocal
from lib.orm.models import SessionSpan
from lib.providers.codex.app_server import AppServerError
from lib.providers.codex.daemon import DaemonServer, control_socket

from .approval_scope import (OBSERVED_APPROVAL_TOOLS, approval_arguments,
                             observed_arguments_attr, same_arguments)
from .external_approvals import (ELICITATION, UNAVAILABLE, ApprovalResolution,
                                 RpcId, Target, _Connection, _Request, owner_for)

_lock = Lock()
_observers: dict[tuple[str, str, str], _Observer] = {}


@dataclass(frozen=True)
class Observation:
    trace_id: str
    span_id: str
    turn_id: str
    server_name: str
    tool: str
    arguments: dict
    item_id: str

    @property
    def key(self) -> tuple[str, str, str]:
        return self.trace_id, self.turn_id, self.item_id


class _Observer(_Connection):
    server: DaemonServer

    def __init__(self, observation: Observation) -> None:
        super().__init__(observation.trace_id, DaemonServer(observation.trace_id),
                         tools={(observation.server_name, observation.tool)})
        self.observation = observation
        self._item_id: str | None = None

    def subscribe(self) -> None:
        self.server.start()
        if self.thread_id not in self.server.loaded_threads():
            raise AppServerError("Codex daemon does not own the thread")
        result = self.server.request("thread/resume", {
            "threadId": self.thread_id,
            "excludeTurns": True,
            "initialTurnsPage": {"limit": 1, "itemsView": "full"},
        })
        turn = self._active_snapshot(result)
        self._turn_event("turn/started", turn)
        for item in turn.get("items", []):
            if item.get("status") == "inProgress":
                self._item_event("item/started", turn["id"], item)
        self.server.listen(on_notification=self._notification, on_exit=self.close,
                           inline_handlers={ELICITATION: self._request})

    def _active_snapshot(self, result: dict) -> dict:
        if (result.get("thread") or {}).get("id") == self.thread_id:
            for turn in (result.get("initialTurnsPage") or {}).get("data", []):
                if (turn.get("id"), turn.get("status")) == (self.observation.turn_id, "inProgress"):
                    return turn
        raise AppServerError("Codex daemon did not resume the observed turn")

    def _item_event(self, method: str, turn_id: str, item: dict) -> None:
        if turn_id == self.observation.turn_id:
            super()._item_event(method, turn_id, item)

    def _parse_request(self, request_id: RpcId, params: dict) -> _Request | None:
        approval = super()._parse_request(request_id, params)
        observation = self.observation
        if (approval and (approval.turn_id, approval.item_id) == (observation.turn_id, observation.item_id)
                and same_arguments(approval.arguments, observation.arguments)):
            self._item_id = approval.item_id
            return approval
        return None

    def _request_settled(self, current: _Request) -> None:
        with SessionLocal() as db:
            db.exec(update(SessionSpan).where(
                SessionSpan.trace_id == self.thread_id,
                SessionSpan.span_id == self.observation.span_id,
                SessionSpan.status_code == "PENDING",
            ).values(status_code="UNSET"))
            db.commit()

    def _notification(self, method: str, params: dict) -> None:
        super()._notification(method, params)
        if params.get("threadId") == self.thread_id and self._observation_ended(method, params):
            self.close()

    def _observation_ended(self, method: str, params: dict) -> bool:
        if method == "thread/closed":
            return True
        if method == "item/completed":
            item = params.get("item") or {}
            return (params.get("turnId") == self.observation.turn_id
                    and self._item_id is not None and item.get("id") == self._item_id)
        turn = params.get("turn") or {}
        return method == "turn/completed" and turn.get("id") == self.observation.turn_id

    def _connection_closed(self) -> None:
        if self._item_id is not None:
            super()._connection_closed()

    def close(self) -> None:
        super().close()
        with _lock:
            key = self.observation.key
            if _observers.get(key) is self:
                del _observers[key]


def _observe(observation: Observation) -> _Observer | None:
    key = observation.key
    with _lock:
        current = _observers.get(key)
        if current is not None:
            return current if current.observation == observation else None
        observer = _Observer(observation)
        _observers[key] = observer
    try:
        observer.subscribe()
    except AppServerError:
        observer.close()
        return None
    return observer


def observed_approval(trace_id: str, span_id: str, attrs: dict, call_id: str | None) -> dict | None:
    tool_key = OBSERVED_APPROVAL_TOOLS.get(attrs.get("tool_name"))
    turn_id = attrs.get("approval_turn_id")
    if tool_key is None or not isinstance(turn_id, str) or not call_id:
        return None
    server_name, tool = tool_key
    arguments = approval_arguments(tool, attrs.get(observed_arguments_attr(tool)))
    if arguments is None:
        return None
    if not control_socket().is_socket():
        return None
    if owner_for(trace_id) is not None or acp_registry.is_owned(trace_id):
        return None
    observer = _observe(Observation(trace_id, span_id, turn_id, server_name, tool, arguments, call_id))
    cards = observer.pending() if observer else []
    return cards[0][1] if len(cards) == 1 else None


def decide_observed(trace_id: str, target: Target, decision: str) -> ApprovalResolution:
    with _lock:
        observer = next((o for o in _observers.values()
                         if o.thread_id == trace_id and o.connection_id == target.connection_id), None)
    if owner_for(trace_id) is not None or acp_registry.is_owned(trace_id):
        return UNAVAILABLE
    return observer.decide(target, decision) if observer else UNAVAILABLE
