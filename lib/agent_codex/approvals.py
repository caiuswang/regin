from __future__ import annotations

import json
import threading
from base64 import urlsafe_b64encode
from dataclasses import dataclass
from datetime import datetime
from queue import SimpleQueue
from uuid import uuid4

from lib.activity_log import get_activity_logger
from lib.agent_acp.permissions import AcpPark, PermissionParks, _post
from lib.agent_events import PermissionRequested, PermissionResolved
from lib.notifications import hub
from lib.providers.codex.app_server import AppServerError

from .approval_scope import APPROVAL_TOOLS, DECISIONS, ITEM_TYPES, approval_view, item_details, reply
from . import user_input

log = get_activity_logger("agent_codex")
TARGET_PREFIX = "codex-approval:"
CARD_KIND = "codexApproval"
RpcId = str | int


@dataclass(frozen=True)
class Approval:
    request_id: RpcId
    target: str
    method: str
    params: dict
    parked_at: str

    @property
    def turn_id(self) -> str:
        return self.params["turnId"]

    @property
    def item_key(self) -> tuple:
        return self.turn_id, self.params["itemId"], ITEM_TYPES.get(self.method)

    @property
    def tool(self) -> str:
        return user_input.TOOL if self.method == user_input.METHOD else APPROVAL_TOOLS[self.method]


@dataclass(frozen=True)
class ApprovalResolution:
    delivered: bool
    detail: str
    request_closed: bool


class CodexPermissions(PermissionParks):
    def __init__(self, thread_id: str, server) -> None:
        super().__init__(thread_id)
        self._server = server
        self._connection = uuid4().hex
        self._approval_lock = threading.Lock()
        self._approvals: dict[str, Approval] = {}
        self._seen_requests: set[str] = set()
        self._turns_ended: set[str] = set()
        self._items: dict[tuple, dict] = {}
        self._stopped = False
        self._trace_events: SimpleQueue = SimpleQueue()
        self._trace_worker: threading.Thread | None = None

    def _target(self, request_id: RpcId) -> str:
        typed_id = urlsafe_b64encode(json.dumps(request_id).encode()).decode().rstrip("=")
        return f"{TARGET_PREFIX}{self._connection}:{typed_id}"

    def request(self, method: str, request_id: RpcId, params: dict) -> None:
        if type(request_id) not in (str, int):
            return
        target = self._target(request_id)
        with self._approval_lock:
            if target in self._seen_requests:
                return
            self._seen_requests.add(target)
            if not self._owns_request(params) or self._stopped or params["turnId"] in self._turns_ended:
                self._send(request_id, self._cancel_reply(method))
                return
            if method == user_input.METHOD and not params.get("questions"):
                self._send(request_id, user_input.CANCELLED)
                return
            approval = Approval(request_id, target, method, params, datetime.now().isoformat())
            self._approvals[target] = approval
            card = self._card(approval)
            self._trace(PermissionRequested(trace_id=card.trace_id, tool_name=card.tool_name,
                                            tool_use_id=target, tool_input=card.tool_input,
                                            kind=card.kind))
        self._notify_changed()

    def _owns_request(self, params: dict) -> bool:
        return (isinstance(params, dict) and params.get("threadId") == self._trace_id
                and all(isinstance(params.get(key), str) and params[key]
                        for key in ("turnId", "itemId")))

    def update_item(self, turn_id: str, item: dict) -> None:
        details = item_details(item)
        if not details:
            return
        with self._approval_lock:
            if turn_id in self._turns_ended or self._stopped:
                return
            key = turn_id, item.get("id"), item.get("type")
            previous = self._items.get(key, {})
            updated = {**details, **previous}
            self._items[key] = updated
            changed = updated != previous and any(
                approval.item_key == key for approval in self._approvals.values())
        if changed:
            self._notify_changed()

    def _card(self, approval: Approval) -> AcpPark:
        if approval.method == user_input.METHOD:
            return AcpPark(self._trace_id, approval.target, approval.tool,
                           {"questions": user_input.questions_of(approval.params)},
                           [], approval.parked_at, kind="question")
        scope, options, blocked = self._view(approval)
        data = {"target": approval.target, "requestId": approval.request_id,
                "item": {"threadId": self._trace_id, "turnId": approval.turn_id,
                         "itemId": approval.params["itemId"]},
                "scope": scope, "approval_disabled_reason": blocked}
        if approval.params.get("approvalId") is not None:
            data["approvalId"] = approval.params["approvalId"]
        return AcpPark(self._trace_id, approval.target, APPROVAL_TOOLS[approval.method],
                       data, options, approval.parked_at, kind=CARD_KIND)

    def _view(self, approval: Approval) -> tuple[dict, list[str], str]:
        return approval_view(approval.method, approval.params, self._items.get(approval.item_key, {}))

    def pending(self) -> list[AcpPark]:
        with self._approval_lock:
            cards = [self._card(approval) for approval in self._approvals.values()]
        return cards + super().pending()

    def resolve(self, decision: dict, tool_use_id: str = "") -> tuple[bool, str]:
        result = self.resolve_approval(tool_use_id, decision.get("behavior"))
        return result.delivered, result.detail

    def resolve_approval(self, target: str, behavior: str | None) -> ApprovalResolution:
        with self._approval_lock:
            approval = self._approvals.get(target)
            if approval is None or approval.method == user_input.METHOD:
                return ApprovalResolution(False, "该审批请求已失效或不属于此会话。", True)
            scope, options, blocked = self._view(approval)
            if behavior not in options:
                detail = blocked if behavior == "allow" and blocked else "该请求不支持此决定。"
                return ApprovalResolution(False, detail, False)
            del self._approvals[target]
            result = reply(approval.method, DECISIONS[behavior], scope)
            delivered = self._send(approval.request_id, result)
            detail = "决定已发往 Codex。" if delivered else "决定未交付，Codex 连接写入失败。"
            self._record_resolution(approval, behavior if delivered else "cancelled", detail)
        self._notify_changed()
        return ApprovalResolution(delivered, detail, True)

    def answer(self, answers: list, tool_use_id: str = "") -> tuple[bool, str]:
        with self._approval_lock:
            request = self._approvals.get(tool_use_id)
            if request is None or request.method != user_input.METHOD:
                return False, "no pending Codex question for this request"
            result = user_input.response(user_input.questions_of(request.params), answers)
            if result is None:
                return False, "a valid answer is required for each question"
            del self._approvals[tool_use_id]
            delivered = self._send(request.request_id, result)
            detail = "answer delivered" if delivered else "Codex connection write failed"
            self._record_resolution(request, "allow" if delivered else "cancelled", detail)
        self._notify_changed()
        return delivered, detail

    def withdraw(self, request_id: RpcId) -> None:
        if type(request_id) not in (str, int):
            return
        with self._approval_lock:
            approval = self._approvals.pop(self._target(request_id), None)
            if approval is not None:
                self._record_resolution(approval, "cancelled", "Codex 已撤回请求。")
        if approval is not None:
            self._notify_changed()

    def end_turn(self, turn_id: str) -> None:
        self._close_approvals(turn_id=turn_id, send=True)

    def disconnect(self) -> None:
        self._close_approvals(send=False)

    def stop_approvals(self) -> None:
        self._close_approvals(send=True)

    def cancel_all(self, *, close: bool = False) -> None:
        if close:
            self.stop_approvals()
        super().cancel_all(close=close)

    def _close_approvals(self, *, send: bool, turn_id: str | None = None) -> None:
        with self._approval_lock:
            if self._stopped:
                return
            if turn_id is None:
                self._stopped = True
            else:
                self._turns_ended.add(turn_id)
            closed = self._take_approvals(turn_id)
            for approval in closed:
                if send:
                    self._send(approval.request_id, self._cancel_reply(approval.method))
                self._record_resolution(approval, "cancelled", "所属回合或连接已结束。")
            if self._stopped and self._trace_worker is not None:
                self._trace_events.put(None)
        if closed:
            self._notify_changed()

    def _notify_changed(self) -> None:
        hub.broadcast_event(hub.CODEX_APPROVALS_EVENT, {}, topic=hub.CODEX_APPROVALS_TOPIC)

    @staticmethod
    def _cancel_reply(method: str) -> dict:
        return user_input.CANCELLED if method == user_input.METHOD else reply(method, "cancel", {})

    def _take_approvals(self, turn_id: str | None) -> list[Approval]:
        def matches(candidate: str) -> bool:
            return turn_id is None or candidate == turn_id

        closed = [a for a in self._approvals.values() if matches(a.turn_id)]
        for approval in closed:
            del self._approvals[approval.target]
        self._items = {key: item for key, item in self._items.items() if not matches(key[0])}
        return closed

    def _send(self, request_id: RpcId, result: dict) -> bool:
        try:
            self._server.respond(request_id, result)
        except AppServerError:
            log.error("codex_approval_reply_unsent", trace_id=self._trace_id, exc_info=True)
            return False
        return True

    def _record_resolution(self, approval: Approval, behavior: str, detail: str) -> None:
        self._trace(PermissionResolved(
            trace_id=self._trace_id, tool_use_id=approval.target,
            tool_name=approval.tool, behavior=behavior, detail=detail))

    def _trace(self, event: PermissionRequested | PermissionResolved) -> None:
        # Ingest retries cannot hold up the next app-server message.
        self._trace_events.put(event)
        if self._trace_worker is None:
            self._trace_worker = threading.Thread(target=self._post_trace, daemon=True,
                                                  name="codex-approval-trace")
            self._trace_worker.start()

    def _post_trace(self) -> None:
        while (event := self._trace_events.get()) is not None:
            _post(event)
