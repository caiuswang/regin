from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from datetime import datetime
from queue import Queue
from threading import Event
from uuid import uuid4

import pytest

from hook_manager.core import HookPayload
from hook_manager.handlers import permission_events
from lib.agent_codex import external_approvals, external_takeover
from lib.agent_codex.approval_scope import OBSERVED_MESSAGE_TOOLS
from lib.auth import create_token
from lib.notifications import hub
from lib.orm import SessionLocal
from lib.orm.models import Session, SessionSpan
from lib.providers.codex.app_server import AppServer, AppServerError
from lib.trace.pending_spans import tool_pending_id

_DETAILS = {"title": "审批标题", "message": "审批正文", "key": "key",
            "links": ["https://example.com/approval"]}


class Stream(AppServer):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.writes = Queue()
        self.broken = False
        self.resumed_thread = None

    def start(self, *, explicit_stdio=False):
        assert explicit_stdio

    def request(self, method, params):
        assert method == "thread/resume"
        self.thread = params["threadId"]
        return {"thread": {"id": self.resumed_thread or self.thread}}

    def listen(self, on_notification, on_exit, *, inline_handlers):
        self._on_notification = on_notification
        self._on_exit = on_exit
        self._inline_handlers = inline_handlers

    def _send(self, message):
        if self.broken:
            raise AppServerError("pipe closed")
        self.writes.put(message)

    def event(self, method, **params):
        self._dispatch({"method": method, "params": {"threadId": self.thread, **params}})

    def turn(self, turn_id="turn"):
        self.event("turn/started", turn={"id": turn_id})

    def ask(self, request_id, **params):
        self._dispatch({"method": external_approvals.ELICITATION, "id": request_id, "params": {
            "threadId": self.thread, "turnId": "turn", "serverName": "regin", "mode": "form",
            "_meta": {"codex_approval_kind": "mcp_tool_call", "tool_name": "send_to_user",
                      "tool_params": _DETAILS},
            **params,
        }})

    def settled(self, request_id, **params):
        self.event("serverRequest/resolved", requestId=request_id, **params)

    def item(self, item_id, *, turn_id="turn", status="inProgress", error=None):
        method = "item/started" if status == "inProgress" else "item/completed"
        self.event(method, turnId=turn_id, item={
            "type": "mcpToolCall", "id": item_id, "server": "regin", "tool": "send_to_user",
            "arguments": _DETAILS,
            "status": status, "error": {"message": error} if error else None,
        })

    def exit(self):
        self._mark_exited()


@pytest.fixture
def own(monkeypatch):
    monkeypatch.setattr(external_approvals, "AppServer", Stream)
    owners = []

    def bind(thread_id):
        owner = external_approvals.resume(thread_id)
        owners.append(owner)
        owner.server.turn()
        return owner

    yield bind
    for owner in owners:
        owner.close()


def _feed(client):
    return client.get("/api/agent-messages/blockers").get_json()


def _target(client, thread, request_id):
    for card in _feed(client)["blockers"]:
        approval = card.get("message_approval")
        if approval and approval["target"]["threadId"] == thread:
            target = approval["target"]
            if type(target["requestId"]) is type(request_id) and target["requestId"] == request_id:
                return target
    raise AssertionError((thread, request_id))


def _post(client, thread, target, decision="allow_once", **kwargs):
    return client.post(f"/api/sessions/{thread}/external-codex-approval",
                       json={"target": target, "decision": decision}, **kwargs)


def _tab_post(client, thread, target, decision="allow_once"):
    tab = client.application.test_client()
    token = create_token(3, "editor", "editor")
    tab.environ_base["HTTP_AUTHORIZATION"] = f"Bearer {token}"
    return _post(tab, thread, target, decision)


def _check_refusals(client, first, stale):
    target = _target(client, "a", 7)
    viewer = {"Authorization": f"Bearer {create_token(2, 'viewer', 'viewer')}"}
    editor = {"Authorization": f"Bearer {create_token(3, 'editor', 'editor')}"}
    assert _post(client, "a", target, headers=viewer).status_code == 403
    assert _post(client, "a", target, headers={"Authorization": ""}).status_code == 401
    assert _post(client, "a", target, "allow_always").status_code == 400
    assert _post(client, "b", target, headers=editor).status_code == 409
    assert _post(client, "unknown", target).status_code == 409
    assert _post(client, "a", stale).status_code == 409
    assert _post(client, "a", {**target, "generation": "old"}).status_code == 409
    assert _post(client, "a", {**target, "requestId": True}).status_code == 409
    assert _post(client, "a", {**target, "requestId": "7"}).status_code == 409
    assert first.writes.empty()
    return target


def test_external_codex_approval_exact_target(flask_client, own):
    client = flask_client
    old = own("a").server
    old.ask(7)
    stale = _target(client, "a", 7)
    old.exit()
    first, second = own("a").server, own("b").server
    first.item("allow")
    first.ask(7)
    second.ask(7)
    target = _check_refusals(client, first, stale)
    assert second.writes.empty()

    with ThreadPoolExecutor(max_workers=2) as pool, ExitStack() as cleanup:
        cleanup.callback(first.exit)
        cleanup.callback(second.exit)
        pending = pool.submit(_tab_post, client, "a", target)
        assert first.writes.get(timeout=5) == {
            "jsonrpc": "2.0", "id": 7, "result": {"action": "accept", "content": {}},
        }
        duplicate = pool.submit(_tab_post, client, "a", target, "cancel")
        assert duplicate.result(timeout=5).status_code == 409
        for stream, request_id, extra in ((old, 7, {}), (first, "7", {}),
                                          (first, 7, {"threadId": "b"}), (second, 99, {})):
            stream.settled(request_id, **extra)
        assert not pending.done()
        first.settled(7)
        first.item("different-item", status="completed")
        assert not pending.done()
        first.item("allow", status="completed")
        assert pending.result(timeout=5).get_json()["delivered"] is True
        assert _post(client, "a", target).status_code == 409
        assert first.writes.empty() and second.writes.empty()

        second.turn("cancel-turn")
        second.item("cancel", turn_id="cancel-turn")
        second.ask("7", turnId="cancel-turn")
        pending = pool.submit(_tab_post, client, "b", _target(client, "b", "7"), "cancel")
        assert second.writes.get(timeout=5) == {
            "jsonrpc": "2.0", "id": "7", "result": {"action": "cancel", "content": None},
        }
        second.settled("7")
        second.item("cancel", turn_id="cancel-turn", status="failed",
                    error="user cancelled MCP tool call")
        assert pending.result(timeout=5).get_json()["delivered"] is True
        assert _target(client, "b", 7)["requestId"] == 7


def _observe(thread_id, call_id):
    at = datetime.now().isoformat()
    tool = OBSERVED_MESSAGE_TOOLS[0]
    with SessionLocal() as db:
        db.add(Session(trace_id=thread_id, started_at=at, last_seen=at,
                       status="active", agent_type="codex"))
        db.add(SessionSpan(trace_id=thread_id, span_id=tool_pending_id("old-call"),
                           name="tool." + tool, start_time=at, status_code="PENDING",
                           attributes=json.dumps({
                               "gate_key": call_id, "tool_use_id": "old-call",
                               "approval_turn_id": "old-turn",
                           })))
        for span_id, name, attrs in (
            (tool_pending_id(call_id), "tool." + tool, {"tool_use_id": call_id, "tool_input": _DETAILS}),
            ("approval", "permission.request", {"agent_type": "codex", "tool_name": tool}),
        ):
            db.add(SessionSpan(trace_id=thread_id, span_id=span_id, name=name, start_time=at,
                               status_code="PENDING", attributes=json.dumps({
                                   "gate_key": call_id, "approval_turn_id": "current-turn", **attrs,
                               })))
        db.commit()


def test_memory_approval_repeated_query_keeps_its_item():
    from lib.agent_messages.blockers import _request_call_ids

    trace_id = "repeated-memory-request"
    with SessionLocal() as db:
        for index, status in enumerate(("UNSET", "PENDING")):
            attrs = {"approval_turn_id": "same-turn", "gate_key": "same-query"}
            call_id = f"item-{index}"
            db.add(SessionSpan(trace_id=trace_id, span_id=tool_pending_id(call_id),
                               name="tool.mcp__memory__recall", start_time=datetime.now().isoformat(),
                               status_code="PENDING", attributes=json.dumps({**attrs, "tool_use_id": call_id})))
            db.add(SessionSpan(trace_id=trace_id, span_id=f"request-{index}", name="permission.request",
                               start_time=datetime.now().isoformat(), status_code=status,
                               attributes=json.dumps(attrs)))
        db.commit()
    assert _request_call_ids([trace_id])[(trace_id, "request-1")] == "item-1"


def _complete(client, thread_id, call_id, *, status="OK"):
    response = client.post("/api/session-spans", json={
        "trace_id": thread_id, "span_id": f"result-{call_id}",
        "name": "tool." + OBSERVED_MESSAGE_TOOLS[0],
        "start_time": datetime.now().isoformat(), "status_code": status,
        "attributes": {"tool_use_id": call_id, "agent_type": "codex"},
    })
    assert response.get_json()["ingested"] == 1


def _assert_surfaces(client, threads):
    feed = _feed(client)
    assert {card["trace_id"] for card in feed["blockers"]} == threads
    assert {entry["trace_id"] for entry in feed["parked"]} == threads


def test_external_codex_approval_owner_lifecycle(flask_client, own, monkeypatch):
    client = flask_client
    _observe("terminal-a", "call")
    _observe("terminal-b", "call")
    _assert_surfaces(client, {"terminal-a", "terminal-b"})
    assert all(row["terminal_only"] and row["answerable"] is None for row in _feed(client)["blockers"])
    _assert_read_only(client, monkeypatch)
    events = []
    monkeypatch.setattr(hub, "subscriber_count", lambda: 1)
    monkeypatch.setattr(hub, "broadcast_event", lambda name, *_args, **_kwargs: events.append(name))
    _complete(client, "terminal-b", "call", status="ERROR")
    assert hub.CODEX_APPROVALS_EVENT in events
    _complete(client, "terminal-a", "other-call")
    _assert_surfaces(client, {"terminal-a"})
    _complete(client, "terminal-a", "call")
    _assert_surfaces(client, set())

    _observe("owned", "old-terminal-call")
    _assert_surfaces(client, {"owned"})
    stream = own("owned").server
    stream.ask(1, serverName="other")
    stream.ask(2, mode="url")
    stream.ask(3, turnId="old")
    stream.ask(4, threadId="elsewhere")
    assert [stream.writes.get_nowait()["error"]["code"] for _ in range(4)] == [-32601] * 4
    _assert_surfaces(client, set())
    stream.ask(5)
    target = _target(client, "owned", 5)
    card, = _feed(client)["blockers"]
    assert card["message_approval"]["details"] == _DETAILS
    _assert_surfaces(client, {"owned"})
    stream.settled(5)
    assert _post(client, "owned", target).status_code == 409
    stream.ask(5)
    _assert_surfaces(client, set())

    _assert_withdrawn_while_submitting(client, stream)
    stream.ask(6)
    with ThreadPoolExecutor(max_workers=1) as pool, ExitStack() as cleanup:
        cleanup.callback(stream.exit)
        pending = pool.submit(_tab_post, client, "owned", _target(client, "owned", 6))
        assert stream.writes.get(timeout=5)["id"] == 6
        sending, = _feed(client)["blockers"]
        assert sending["message_approval"]["state"] == "sending"
        assert sending["message_approval"]["decision_options"] == []
        stream.exit()
        failure = pending.result(timeout=5)
        assert failure.status_code == 409 and not failure.get_json()["delivered"]
    _assert_surfaces(client, set())

    reconnect = own("owned").server
    reconnect.ask(6)
    reconnect.broken = True
    failure = _post(client, "owned", _target(client, "owned", 6))
    assert failure.status_code == 409 and "写入失败" in failure.get_json()["detail"]
    _assert_surfaces(client, set())


def _assert_read_only(client, monkeypatch):
    from lib.agent_bridge import delivery
    from lib.settings import settings

    def unexpected(*_args, **_kwargs):
        pytest.fail("只读 Codex 审批不可转发给终端")

    monkeypatch.setattr(settings.agent_bridge, "enabled", True)
    monkeypatch.setattr(delivery, "deliver_decision_option", unexpected)
    response = client.post("/api/sessions/terminal-a/bridge-decide", json={"option_index": 0})
    assert response.status_code == 409 and not response.get_json()["delivered"]


def _assert_withdrawn_while_submitting(client, stream):
    stream.item("withdrawn")
    stream.ask("withdrawn")
    stream.item("ambiguous")
    stream.ask("ambiguous")
    with ThreadPoolExecutor(max_workers=1) as pool, ExitStack() as cleanup:
        cleanup.callback(stream.event, "turn/completed", turn={"id": "turn"})
        target = _target(client, "owned", "withdrawn")
        pending = pool.submit(_tab_post, client, "owned", target)
        assert stream.writes.get(timeout=5)["id"] == "withdrawn"
        stream.settled("withdrawn")
        assert not pending.done()
        stream.item("withdrawn", status="failed", error="interrupted")
        response = pending.result(timeout=5)
        assert response.status_code == 409 and not response.get_json()["delivered"]

        target = _target(client, "owned", "ambiguous")
        pending = pool.submit(_tab_post, client, "owned", target)
        assert stream.writes.get(timeout=5)["id"] == "ambiguous"
        stream.settled("ambiguous")
        assert pending.result(timeout=5).status_code == 409
    stream.turn()


def test_external_codex_resume_rejects_wrong_thread(monkeypatch):
    monkeypatch.setattr(external_approvals, "AppServer", Stream)
    monkeypatch.setattr(Stream, "request", lambda *_: {"thread": {"id": "different"}})
    for _ in range(2):
        with pytest.raises(AppServerError, match="恢复的线程"):
            external_approvals.resume("intended")


def test_external_codex_resume_waits_for_previous_runtime_exit(tmp_db, own, monkeypatch):
    owner = own("closing")
    closing, stopped = Event(), Event()

    def close_server():
        closing.set()
        assert stopped.wait(timeout=5)

    monkeypatch.setattr(owner.server, "close", close_server)
    with ThreadPoolExecutor(max_workers=1) as pool, ExitStack() as cleanup:
        cleanup.callback(stopped.set)
        finished = pool.submit(owner.close)
        assert closing.wait(timeout=5)
        with pytest.raises(AppServerError, match="已有 regin 连接"):
            external_approvals.resume("closing")
        stopped.set()
        finished.result(timeout=5)
    assert own("closing") is not owner


def test_owned_external_codex_hook_does_not_create_a_second_observation(monkeypatch):
    from lib.settings import settings

    observed = []
    monkeypatch.setattr(settings, "external_codex_approval_thread", "owned")
    monkeypatch.setattr(permission_events, "_emit_span",
                        lambda payload, *_args, **_kwargs: observed.append(payload.session_id))
    for thread, tool in (("owned", "mcp__regin__send_to_user"),
                         ("external", "mcp__regin__send_to_user"), ("owned", "Bash")):
        permission_events.handle_request(HookPayload.from_stdin_json("PermissionRequest", {
            "session_id": thread, "tool_name": tool, "hook_event_name": "PermissionRequest",
        }))
    assert observed == ["external", "owned"]


def test_external_codex_takeover_requires_editor_confirmation(flask_client, monkeypatch):
    thread_id = str(uuid4())
    endpoint = f"/api/sessions/{thread_id}/external-codex-takeover"
    with SessionLocal() as db:
        now = datetime.now().isoformat()
        db.add(Session(trace_id=thread_id, agent_type="codex", started_at=now, last_seen=now))
        db.commit()

    monkeypatch.setattr(external_takeover, "_prepared", {})
    monkeypatch.setattr(external_takeover, "_capture_writer", lambda _path: 10)
    verified = []
    monkeypatch.setattr(external_takeover, "_verify_exit", verified.append)
    prepared = flask_client.post(f"{endpoint}/prepare")
    assert prepared.status_code == 200
    payload = {"ticket": prepared.get_json()["ticket"], "confirmed": True, "prompt": "续跑"}
    viewer = {"Authorization": f"Bearer {create_token(2, 'viewer', 'viewer')}"}
    other_editor = {"Authorization": f"Bearer {create_token(3, 'other', 'editor')}"}
    assert flask_client.post(endpoint, json=payload, headers=viewer).status_code == 403
    assert flask_client.post(endpoint, json=payload, headers=other_editor).status_code == 409
    assert flask_client.post(endpoint, json={**payload, "confirmed": "true"}).status_code == 400
    assert flask_client.post(endpoint, json={**payload, "ticket": "missing"}).status_code == 409
    assert flask_client.post(endpoint.replace(thread_id, str(uuid4())), json=payload).status_code == 409
    assert verified == []


@pytest.mark.parametrize("command", (
    "/bin/codex app-server --listen unix://",
    "/bin/codex --no-daemon app-server --listen unix://",
    "/bin/codex --no-daemon exec resume 01a24b17-0d93-7640-956e-009602bdc09a",
    "/bin/codex resume --remote unix:// --no-daemon",
    "/bin/codex --no-daemon --remote=unix://",
    "/bin/codex --no-daemon --cloud",
))
def test_external_codex_takeover_rejects_shared_runtime(monkeypatch, tmp_path, command):
    monkeypatch.setattr(external_takeover, "_closed_lock", lambda _path: False)
    monkeypatch.setattr(external_takeover.os, "getuid", lambda: 100, raising=False)
    monkeypatch.setattr(external_takeover, "_command",
                        lambda executable, *_args: "10\n" if executable == "lsof" else f"100 {command}")
    with pytest.raises(external_takeover.TakeoverError, match="本机 Codex 终端"):
        external_takeover._capture_writer(tmp_path / "thread.lock")


def test_external_codex_takeover_requires_released_writer(monkeypatch, tmp_path):
    fcntl = pytest.importorskip("fcntl")
    lock_path = tmp_path / "thread.lock"
    prepared = external_takeover.Preparation(1, "ticket", 10, lock_path, None)

    def exited(*_args):
        raise ProcessLookupError

    monkeypatch.setattr(external_takeover.os, "kill", exited)
    with lock_path.open("w") as writer:
        fcntl.flock(writer, fcntl.LOCK_EX)
        with pytest.raises(external_takeover.TakeoverError, match="线程仍有写入者"):
            external_takeover._verify_exit(prepared)
    external_takeover._verify_exit(prepared)


@pytest.mark.parametrize(("status", "tools", "starts"), (
    ("starting", {"send_to_user": {}}, False),
    ("connected", {}, False),
    ("connected", {"send_to_user": {}}, True),
))
def test_external_codex_takeover_checks_message_tool_before_turn(own, status, tools, starts, monkeypatch):
    owner = own("thread")
    calls = []

    def request(method, params):
        calls.append((method, params))
        return {"data": [{"name": "regin", "runtimeStatus": status, "tools": tools}]}

    monkeypatch.setattr(owner.server, "request", request)
    if starts:
        owner.start_turn("续跑")
    else:
        with pytest.raises(AppServerError, match="尚未"):
            owner.start_turn("续跑")
    assert calls[0] == ("mcpServerStatus/list", {
        "threadId": "thread", "serverName": "regin", "detail": "toolsAndAuthOnly",
    })
    assert [method for method, _ in calls[1:]] == (["turn/start"] if starts else [])
