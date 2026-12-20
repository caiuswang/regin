"""用真实 Codex 和 regin MCP 验证审批协议，模型输出由本地 Responses 服务固定。"""

from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from queue import Empty, Queue
from shlex import join as shell_join
from subprocess import DEVNULL, PIPE, STDOUT, Popen, TimeoutExpired
from tempfile import TemporaryDirectory
from threading import Thread
from uuid import uuid4
import json
import os
import re
import select
import shutil
import struct
import sys
import time

import pytest
from simple_websocket import Client

if os.name == "posix":
    import fcntl
    import pty
    import termios

pytestmark = pytest.mark.skipif(os.name != "posix", reason="Codex TUI 验收需要 POSIX 伪终端")

ROOT = Path(__file__).resolve().parents[2]
TIMEOUT = 20
ELICITATION = "mcpServer/elicitation/request"
ARGUMENTS = {
    "message": "审批传输测试正文",
    "title": "审批传输测试标题",
    "key": "external-codex-transport",
    "links": ["https://example.com/approval"],
}
PROMPT = "调用 send_to_user。"
RECALL_ARGUMENTS = {"query": "D438 审批回归", "reinforce": False}
MEMORY_ARGUMENTS = {
    "recall": RECALL_ARGUMENTS,
    "memory_read": {"memory_id": "abcd"},
    "index_root": {},
    "index_expand": {"node_id": "agent-memory", "scope": "all"},
    "index_fetch": {"node_id": "agent-memory", "reinforce": False},
}


class Responses(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        turn = []
        for item in body["input"]:
            if item.get("role") == "user":
                turn.clear()
            turn.append(item)
        names = {"mcp__memory"} if self.server.tool in MEMORY_ARGUMENTS else {"mcp__regin", "mcp__send_to_user"}
        namespace = next((tool for tool in body["tools"] if tool.get("name") in names), None)
        outcomes = [item["output"] for item in turn if item["type"] == "function_call_output"]
        if namespace is None or outcomes:
            if outcomes:
                self.server.outcomes.put(outcomes)
            self.reply([("response.completed", {"response": {"id": "resp_done", "output": []}})])
            return

        arguments = self.server.arguments if self.server.arguments is not None else browser_arguments(turn)
        call_id = uuid4().hex
        call = {
            "id": f"fc_{call_id}", "type": "function_call", "call_id": f"call_{call_id}",
            "namespace": namespace["name"], "name": self.server.tool,
            "arguments": json.dumps(arguments, ensure_ascii=False),
        }
        self.reply([
            ("response.output_item.added", {"output_index": 0, "item": call}),
            ("response.output_item.done", {"output_index": 0, "item": call}),
            ("response.completed", {"response": {"id": "resp_call", "output": [call]}}),
        ])

    def reply(self, events):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for kind, data in events:
            payload = json.dumps({"type": kind, **data})
            self.wfile.write(f"event: {kind}\ndata: {payload}\n\n".encode())

    def log_message(self, *_args):
        return


def browser_arguments(turn):
    text = json.dumps(turn, ensure_ascii=False)
    for marker in ("确认发送", "取消发送"):
        if f"网页验收：{marker}" in text:
            return {**ARGUMENTS, "title": marker, "message": f"{marker}的正文"}
    return ARGUMENTS


@pytest.fixture
def responses():
    with ThreadingHTTPServer(("127.0.0.1", 0), Responses) as provider:
        provider.outcomes = Queue()
        thread = Thread(target=provider.serve_forever, daemon=True)
        thread.start()
        try:
            yield provider
        finally:
            provider.shutdown()
            thread.join()


@pytest.fixture
def codex(tmp_path, monkeypatch, responses, request):
    from lib.settings import settings

    binary = shutil.which("codex")
    if binary is None:
        pytest.skip("此验收需要本机安装 Codex CLI")

    home = tmp_path / "codex"
    home.mkdir()
    monkeypatch.setenv("CODEX_HOME", str(home))
    monkeypatch.setattr(settings, "codex_home", home)
    monkeypatch.setenv("TERM", "xterm-256color")
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    monkeypatch.chdir(tmp_path)
    port = responses.server_port
    requested_tool = getattr(request, "param", "send_to_user")
    responses.tool = "send_to_user" if requested_tool == "lesson" else requested_tool
    responses.arguments = MEMORY_ARGUMENTS.get(requested_tool)
    if requested_tool == "lesson":
        from lib.memory import remember

        previous = remember("需要替换的旧经验", title="先核对调用身份")
        responses.arguments = {**ARGUMENTS, "type": "lesson", "supersedes": previous}
    server, script = (
        ("memory", "lib/memory/mcp_server.py") if responses.tool in MEMORY_ARGUMENTS
        else ("regin", "lib/regin_mcp/server.py")
    )
    (home / "config.toml").write_text(f"""
model = "gpt-5.4"
model_provider = "probe"
approval_policy = "on-request"
sandbox_mode = "read-only"
check_for_update_on_startup = false
[analytics]
enabled = false
[features]
apps = false
plugins = false
[model_providers.probe]
name = "Probe"
base_url = "http://127.0.0.1:{port}/v1"
wire_api = "responses"
request_max_retries = 0
stream_max_retries = 0
[projects.{json.dumps(str(tmp_path))}]
trust_level = "trusted"
[mcp_servers.{server}]
command = {json.dumps(sys.executable)}
args = [{json.dumps(str(ROOT / script))}]
env = {{ REGIN_AGENT_MEMORY__DB_PATH = {json.dumps(str(tmp_path / "memory.db"))}, REGIN_AGENT_MEMORY__DENSE_ENABLED = "false" }}
enabled_tools = [{json.dumps(responses.tool)}]
default_tools_approval_mode = "prompt"
startup_timeout_sec = 45
""", encoding="utf-8")
    return binary, home


@contextmanager
def process(argv, **kwargs):
    with Popen(argv, **kwargs) as proc:
        try:
            yield proc
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except TimeoutExpired:
                    proc.kill()
                    proc.wait()


def read_until(fd, pattern):
    output = bytearray()
    deadline = time.monotonic() + TIMEOUT
    match = None
    while match is None:
        ready, _, _ = select.select([fd], [], [], max(0, deadline - time.monotonic()))
        assert ready, output.decode(errors="replace")[-4000:]
        chunk = os.read(fd, 65536)
        assert chunk, output.decode(errors="replace")[-4000:]
        output.extend(chunk)
        match = re.search(pattern, output)
    return match


@contextmanager
def terminal(argv):
    master, slave = pty.openpty()
    try:
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 40, 120, 0, 0))
        with process(argv, stdin=slave, stdout=slave, stderr=slave, start_new_session=True) as proc:
            yield master, proc
    finally:
        os.close(slave)
        os.close(master)


class Rpc:
    def __init__(self, send, receive):
        self.write = send
        self.receive = receive
        self.next_id = 0
        self.events = []
        self.call("initialize", {
            "clientInfo": {"name": "regin-transport-probe", "version": "1"},
            "capabilities": {"experimentalApi": True, "requiredHumanApproval": True},
        })
        self.send(method="initialized")

    def send(self, **message):
        self.write(json.dumps(message))

    def wait_for(self, predicate):
        deadline = time.monotonic() + TIMEOUT
        while True:
            payload = self.receive(max(0, deadline - time.monotonic()))
            assert payload, [(msg.get("method"), msg.get("id")) for msg in self.events]
            message = json.loads(payload)
            if predicate(message):
                return message
            self.events.append(message)

    def call(self, method, params):
        self.next_id += 1
        rid = self.next_id
        self.send(id=rid, method=method, params=params)
        reply = self.wait_for(lambda msg: msg.get("id") == rid and "method" not in msg)
        assert "error" not in reply, reply
        return reply["result"]

    def event(self, method, *, item_type=None, **params):
        def matches(message):
            actual = message.get("params", {})
            if item_type and actual.get("item", {}).get("type") != item_type:
                return False
            return message.get("method") == method and all(
                key in actual and type(actual[key]) is type(value) and actual[key] == value
                for key, value in params.items()
            )

        for index, message in enumerate(self.events):
            if matches(message):
                return self.events.pop(index)
        return self.wait_for(matches)

    def decide(self, request_id, action):
        self.send(id=request_id, result={"action": action, "content": {} if action == "accept" else None})


@contextmanager
def server(binary):
    with process([binary, "app-server", "--listen", "ws://127.0.0.1:0"],
                 stdin=DEVNULL, stdout=PIPE, stderr=STDOUT) as proc:
        url = read_until(proc.stdout.fileno(), rb"listening on: (ws://127\.0\.0\.1:\d+)").group(1)
        yield url.decode()


@contextmanager
def connect(url):
    client = Client.connect(url + "/")
    try:
        yield Rpc(client.send, client.receive)
    finally:
        client.close()


def assert_approval(rpc, thread_id, turn_id):
    request = rpc.event(
        ELICITATION, threadId=thread_id, turnId=turn_id, serverName="regin", mode="form",
    )
    assert type(request["id"]) in (str, int)
    meta = request["params"]["_meta"]
    assert meta["codex_approval_kind"] == "mcp_tool_call"
    assert meta["tool_name"] == "send_to_user"
    assert meta["tool_params"] == ARGUMENTS
    return request["id"]


def assert_settled(rpc, thread_id, turn_id, request_id, *, approved):
    rpc.event("serverRequest/resolved", threadId=thread_id, requestId=request_id)
    target = {"threadId": thread_id, "turnId": turn_id, "item_type": "mcpToolCall"}
    started = rpc.event("item/started", **target)["params"]["item"]
    item = rpc.event("item/completed", **target)["params"]["item"]
    assert item["id"] == started["id"]
    assert item["arguments"] == ARGUMENTS
    assert (item["type"], item["server"], item["tool"]) == ("mcpToolCall", "regin", "send_to_user")
    assert item["status"] == ("completed" if approved else "failed"), item
    if approved:
        assert item["result"]["content"] == [{"type": "text", "text": "delivered"}]
    else:
        assert "cancel" in item["error"]["message"].lower(), item
    completed = rpc.event("turn/completed", threadId=thread_id)["params"]["turn"]
    assert completed["id"] == turn_id


def start_turn(rpc, thread_id, **settings):
    return rpc.call("turn/start", {
        "threadId": thread_id, "input": [{"type": "text", "text": PROMPT}], **settings,
    })["turn"]["id"]



def resume(rpc, thread_id):
    assert rpc.call("thread/resume", {"threadId": thread_id})["thread"]["id"] == thread_id


@contextmanager
def owned_server(binary):
    with process([binary, "app-server", "--listen", "stdio://"],
                 stdin=PIPE, stdout=PIPE, stderr=DEVNULL, text=True, encoding="utf-8") as proc:
        lines = Queue()

        def read():
            for line in proc.stdout:
                lines.put(line)

        def write(message):
            proc.stdin.write(message + "\n")
            proc.stdin.flush()

        def receive(timeout):
            try:
                return lines.get(timeout=timeout)
            except Empty:
                return None

        Thread(target=read, daemon=True).start()
        yield Rpc(write, receive)


def decide_new_request(rpc, thread_id, action):
    turn_id = start_turn(rpc, thread_id)
    started = rpc.event("turn/started", threadId=thread_id)["params"]["turn"]
    assert started["id"] == turn_id
    request_id = assert_approval(rpc, thread_id, turn_id)
    rpc.decide(request_id, action)
    assert_settled(rpc, thread_id, turn_id, request_id, approved=action == "accept")


def assert_shared_connection(binary):
    with server(binary) as url, connect(url) as subscribed, connect(url) as unbound:
        thread_id = subscribed.call("thread/start", {})["thread"]["id"]
        decide_new_request(subscribed, thread_id, "accept")
        argv = [binary, "resume", "--remote", url, "--no-alt-screen", thread_id, PROMPT]
        with terminal(argv) as (screen, _):
            read_until(screen, rb"Allow .*send_to_user")
            turn_id = subscribed.event("turn/started", threadId=thread_id)["params"]["turn"]["id"]
            request_id = assert_approval(subscribed, thread_id, turn_id)
            subscribed.decide(request_id, "cancel")
            assert_settled(subscribed, thread_id, turn_id, request_id, approved=False)
            unbound.call("thread/read", {"threadId": thread_id})
            assert not any(msg.get("method") == ELICITATION for msg in unbound.events)


def assert_native_and_resume(binary, home):
    argv = [binary, "--no-daemon", "--no-alt-screen", PROMPT]
    with terminal(argv) as (screen, tui):
        read_until(screen, rb"Allow .*send_to_user")
        rollout, = (home / "sessions").rglob("*.jsonl")
        with rollout.open(encoding="utf-8") as stream:
            thread_id = json.loads(next(stream))["payload"]["id"]
        with server(binary) as url, connect(url) as observer:
            assert observer.call("thread/read", {"threadId": thread_id})["thread"]["id"] == thread_id
            assert thread_id not in observer.call("thread/loaded/list", {})["data"]
            assert not any(msg.get("method") == ELICITATION for msg in observer.events)
            assert tui.poll() is None

    assert tui.poll() is not None
    with owned_server(binary) as owner:
        resume(owner, thread_id)
        decide_new_request(owner, thread_id, "accept")
        decide_new_request(owner, thread_id, "cancel")
        assert not any(msg.get("method") == ELICITATION for msg in owner.events)


@pytest.mark.parametrize("transport", ("shared", "native_resume"))
def test_external_codex_approval_transport(codex, transport):
    binary, home = codex
    if transport == "shared":
        assert_shared_connection(binary)
    else:
        assert_native_and_resume(binary, home)


@pytest.fixture
def browser_server(codex, flask_client, tmp_db, tmp_memory_db, tmp_path, monkeypatch):
    from werkzeug.serving import make_server

    from lib.settings import settings
    from lib.providers.codex.trust import trust

    frontend = ROOT / "frontend"
    if not (frontend / "node_modules/@playwright/test").is_dir():
        pytest.skip("此验收需要安装前端依赖和 Playwright Chromium")
    if not (ROOT / "web/static/dist/index.html").is_file():
        pytest.skip("此验收需要先运行 vite build")

    with make_server("127.0.0.1", 0, flask_client.application, threaded=True) as web:
        origin = f"http://127.0.0.1:{web.server_port}"
        monkeypatch.setattr(settings, "web_port", web.server_port)
        monkeypatch.setenv("REGIN_WEB_PORT", str(web.server_port))
        monkeypatch.setenv("REGIN_INGEST_BASE_URL", origin)
        monkeypatch.setenv("REGIN_TRACE_DB_PATH", str(tmp_db))
        monkeypatch.setenv("REGIN_CONFIG_DIR", str(tmp_path / "config"))
        monkeypatch.setenv("REGIN_DATA_DIR", str(tmp_path / "data"))
        monkeypatch.setenv("REGIN_TRACE_TEST", "0")
        monkeypatch.setenv("REGIN_AGENT_MEMORY__DB_PATH", str(tmp_memory_db))
        monkeypatch.setenv("REGIN_AGENT_MEMORY__DENSE_ENABLED", "false")
        monkeypatch.setenv("PYTHONPATH", str(ROOT))
        events = ("SessionStart", "PreToolUse", "PermissionRequest", "PostToolUse", "Stop", "SessionEnd")
        hooks = {}
        for event in events:
            command = shell_join([sys.executable, "-m", "hook_manager", event, "--agent-type", "codex"])
            hooks[event] = [{"hooks": [{"type": "command", "command": command}]}]
        hooks_path = codex[1] / "hooks.json"
        hooks_path.write_text(json.dumps({"hooks": hooks}), encoding="utf-8")
        report = trust(str(hooks_path), lambda command: "-m hook_manager" in command, events)
        assert report["status"] == "trusted", report

        thread = Thread(target=web.serve_forever, daemon=True)
        thread.start()
        try:
            token = flask_client.environ_base["HTTP_AUTHORIZATION"].removeprefix("Bearer ")
            yield origin, token
        finally:
            web.shutdown()
            thread.join()


@contextmanager
def native_pending(codex):
    binary, home = codex
    sessions = home / "sessions"
    before = set(sessions.rglob("*.jsonl"))
    with terminal([binary, "--no-daemon", "--no-alt-screen", "--", PROMPT]) as (screen, tui):
        read_until(screen, rb"enter(?:\x1b\[[0-9;]*m)* to submit")
        rollout, = set(sessions.rglob("*.jsonl")) - before
        with rollout.open(encoding="utf-8") as stream:
            thread_id = json.loads(next(stream))["payload"]["id"]
        yield thread_id, screen, tui


def resumed_turn(owner, marker):
    return owner.server.request("turn/start", {
        "threadId": owner.thread_id,
        "input": [{"type": "text", "text": f"网页验收：{marker}"}],
    })


@contextmanager
def chromium_approval(browser_server, mode, thread_id, marker, other_id="", replacement=""):
    script = ROOT / "frontend/tests/fixtures/f220_chromium_approval.mjs"
    argv = ["node", str(script), mode, thread_id, marker, other_id, replacement]
    origin, token = browser_server
    env = {key: os.environ[key] for key in ("HOME", "PATH", "TMPDIR", "PLAYWRIGHT_BROWSERS_PATH")
           if key in os.environ}
    env.update(REGIN_APPROVAL_TEST_ORIGIN=origin, REGIN_APPROVAL_TEST_JWT=token)
    with process(argv, env=env, stdin=PIPE, stdout=PIPE) as proc:
        yield proc
        assert proc.wait(timeout=TIMEOUT) == 0


def assert_messages(thread_id, *, title):
    from lib.agent_messages.store import list_session_messages

    messages = [row for row in list_session_messages(thread_id) if row["msg_key"] == ARGUMENTS["key"]]
    message, = messages
    assert (message["title"], message["version"]) == (title, 1)


def test_external_codex_approval_browser_roundtrip(codex, browser_server):
    from lib.agent_codex.external_approvals import owner_for

    thread_id = None
    try:
        with native_pending(codex) as (thread_id, _, tui), chromium_approval(
                browser_server, "takeover", thread_id, ARGUMENTS["title"]) as browser:
            read_until(browser.stdout.fileno(), rb"CHROMIUM_PREPARED")
            assert owner_for(thread_id) is None
            tui.terminate()
            tui.wait(timeout=TIMEOUT)
            browser.stdin.write(b"\n")
            browser.stdin.flush()
        assert_messages(thread_id, title="确认发送")
        assert owner_for(thread_id) is None
    finally:
        owner = owner_for(thread_id)
        if owner is not None:
            owner.close()


@contextmanager
def daemon_thread(codex, *, server_name, tool):
    from websockets.sync.client import unix_connect

    binary, home = codex
    config = home / "config.toml"
    shared_config = config.read_text().replace("[mcp_servers.regin]", '[mcp_servers."send-to-user"]')
    config.write_text(shared_config, encoding="utf-8")
    with TemporaryDirectory(prefix="regin-codex-", dir="/tmp") as directory:
        socket = Path(directory) / "daemon.sock"
        control = home / "app-server-control" / "app-server-control.sock"
        control.parent.mkdir()
        control.symlink_to(socket)
        with process([binary, "app-server", "--listen", f"unix://{socket}"], stdin=DEVNULL) as proc:
            deadline = time.monotonic() + TIMEOUT
            while not socket.exists():
                assert proc.poll() is None and time.monotonic() < deadline
                time.sleep(0.01)
            with unix_connect(socket) as native:
                rpc = Rpc(native.send, native.recv)
                thread_id = rpc.call("thread/start", {})["thread"]["id"]
                status = rpc.call("mcpServerStatus/list", {
                    "threadId": thread_id, "serverName": server_name, "detail": "toolsAndAuthOnly",
                })
                entry, = status["data"]
                assert tool in entry["tools"]
                yield rpc, thread_id


@contextmanager
def daemon_pending(codex, *, server_name="send-to-user", tool="send_to_user"):
    with daemon_thread(codex, server_name=server_name, tool=tool) as (rpc, thread_id):
        turn_id = start_turn(rpc, thread_id)
        parked = rpc.event(ELICITATION, threadId=thread_id, turnId=turn_id, serverName=server_name)
        yield rpc, thread_id, turn_id, parked["id"]


@pytest.mark.parametrize("decision", ("allow_once", "cancel"))
def test_f218_shared_daemon_message_approval(codex, browser_server, responses, decision):
    from lib.orm import SessionLocal
    from lib.orm.models import Session

    with daemon_pending(codex) as (native, thread_id, turn_id, request_id):
        with SessionLocal() as db:
            session = db.get(Session, thread_id)
            session.last_seen = "2000-01-01T00:00:00"
            db.add(session)
            db.commit()
        with chromium_approval(browser_server, "daemon", thread_id, ARGUMENTS["title"], decision):
            native.event("serverRequest/resolved", threadId=thread_id, requestId=request_id)
            native.event("turn/completed", threadId=thread_id)
        allowed = decision == "allow_once"
        expected = "delivered" if allowed else "user cancelled MCP tool call"
        assert expected in str(responses.outcomes.get(timeout=TIMEOUT))
        if allowed:
            assert_messages(thread_id, title=ARGUMENTS["title"])
        else:
            from lib.agent_messages.store import list_session_messages

            assert not list_session_messages(thread_id)


def test_f218_shared_daemon_native_cancel(codex, browser_server, responses):
    with daemon_pending(codex) as (native, thread_id, turn_id, request_id):
        with chromium_approval(browser_server, "daemon-native", thread_id, ARGUMENTS["title"]) as browser:
            read_until(browser.stdout.fileno(), rb"CHROMIUM_READY")
            native.decide(request_id, "cancel")
            native.event("serverRequest/resolved", threadId=thread_id, requestId=request_id)
            native.event("turn/completed", threadId=thread_id)
        assert "user cancelled MCP tool call" in str(responses.outcomes.get(timeout=TIMEOUT))


@pytest.mark.parametrize("codex", ("recall",), indirect=True)
@pytest.mark.parametrize("decision", ("allow_once", "cancel"))
def test_f218_shared_daemon_memory_recall_approval(codex, browser_server, responses, decision):
    from lib.orm import SessionLocal
    from lib.orm.models import Session

    with daemon_pending(codex, server_name="memory", tool="recall") as (native, thread_id, turn_id, request_id):
        with SessionLocal() as db:
            session = db.get(Session, thread_id)
            session.last_seen = "2000-01-01T00:00:00"
            db.add(session)
            db.commit()
        with chromium_approval(browser_server, "daemon-recall", thread_id, "memory/recall", decision):
            pass
        native.event("serverRequest/resolved", threadId=thread_id, requestId=request_id)
        item = native.event("item/completed", threadId=thread_id, turnId=turn_id,
                            item_type="mcpToolCall")["params"]["item"]
        assert (item["server"], item["tool"], item["arguments"]) == ("memory", "recall", RECALL_ARGUMENTS)
        if decision == "allow_once":
            assert item["status"] == "completed", item
            assert item["result"]["content"] == [
                {"type": "text", "text": "no stored experience matched this query"}
            ], item
        else:
            assert item["status"] == "failed", item
            assert item["error"]["message"] == "user cancelled MCP tool call"
        assert responses.outcomes.get(timeout=TIMEOUT)


@contextmanager
def memory_connection(codex, transport, server_name, tool, cwd):
    if transport == "daemon":
        with daemon_pending(codex, server_name=server_name, tool=tool) as (native, thread_id, turn_id, rid):
            yield thread_id, native, turn_id, rid
        return
    from lib.agent_codex.launcher import launch_run

    handle = launch_run(PROMPT, cwd=str(cwd), permission_mode="default")
    try:
        yield handle.trace_id, None, None, None
    finally:
        handle.close("测试结束")


def request_cards(client, thread_id):
    rows = client.get("/api/agent-messages/blockers").get_json()["blockers"]
    return [row for row in rows if row["trace_id"] == thread_id]


def wait_for_card(client, thread_id):
    deadline = time.monotonic() + TIMEOUT
    while time.monotonic() < deadline:
        rows = request_cards(client, thread_id)
        if rows:
            card, = rows
            return card["message_approval"]
        time.sleep(0.02)
    pytest.fail(f"会话 {thread_id} 未出现审批卡")


def exercise_memory_decision(client, browser_server, native, decision, card):
    target, args = card["target"], card["args"]
    thread_id = target["threadId"]
    if decision == "original":
        native.decide(target["requestId"], "cancel")
    elif card["tool"] == "send_to_user" and decision == "allow_once":
        with chromium_approval(browser_server, "memory-lesson", thread_id, args["title"], decision,
                               args["supersedes"]):
            pass
    else:
        response = client.post(f"/api/sessions/{thread_id}/external-codex-approval",
                               json={"target": target, "decision": decision})
        assert response.get_json() == {
            "delivered": True, "detail": "Codex 已确认审批决定生效。", "request_closed": True,
        }


def assert_lesson_write(thread, previous_id, allowed):
    from lib.agent_messages.store import list_session_messages
    from lib.memory import get

    previous = get(previous_id)
    if allowed:
        assert_messages(thread, title=ARGUMENTS["title"])
        assert previous.status == "retired"
        assert get(previous.superseded_by).source_trace_id == thread
    else:
        assert not list_session_messages(thread)
        assert previous.status == "active" and previous.superseded_by is None


@pytest.mark.parametrize("codex", (*MEMORY_ARGUMENTS, "lesson"), indirect=True)
@pytest.mark.parametrize(("transport", "decision"), (
    ("managed", "allow_once"), ("managed", "cancel"),
    ("daemon", "allow_once"), ("daemon", "cancel"), ("daemon", "original"),
))
def test_memory_approval_roundtrip(codex, browser_server, responses, flask_client, tmp_path, transport, decision):
    tool = responses.tool
    message_server = "send-to-user" if transport == "daemon" else "regin"
    server = "memory" if tool in MEMORY_ARGUMENTS else message_server
    with memory_connection(codex, transport, server, tool, tmp_path) as (thread, native, turn, rid):
        card = wait_for_card(flask_client, thread)
        assert (card["server"], card["tool"], card["args"]) == (server, tool, responses.arguments)
        assert card["item"]["threadId"] == thread and card["item"]["itemId"]
        assert card["decision_options"] == ["allow_once", "cancel"]
        target = card["target"]
        if native:
            assert target["requestId"] == rid
        exercise_memory_decision(flask_client, browser_server, native, decision, card)
        if native:
            native.event("serverRequest/resolved", threadId=thread, requestId=rid)
            item = native.event("item/completed", threadId=thread, turnId=turn, item_type="mcpToolCall")
            assert card["item"] == {"threadId": thread, "turnId": turn, "itemId": item["params"]["item"]["id"]}
        result = str(responses.outcomes.get(timeout=TIMEOUT))
        allowed = decision == "allow_once"
        assert ("user cancelled MCP tool call" in result) != allowed, result
        assert not request_cards(flask_client, thread)
        url = f"/api/sessions/{thread}/external-codex-approval"
        assert flask_client.post(url, json={"target": target, "decision": "cancel"}).status_code == 409
        if tool == "send_to_user":
            assert_lesson_write(thread, responses.arguments["supersedes"], allowed)


@pytest.mark.parametrize("codex", ("recall",), indirect=True)
def test_memory_policy_blocked(codex, browser_server, flask_client, responses):
    with daemon_thread(codex, server_name="memory", tool="recall") as (native, thread_id):
        turn = start_turn(native, thread_id, approvalPolicy="never")
        item = native.event("item/completed", threadId=thread_id, turnId=turn, item_type="mcpToolCall")
        reason = "MCP tool call requires approval, but approval policy is never"
        assert item["params"]["item"]["error"]["message"] == reason
        assert reason in str(responses.outcomes.get(timeout=TIMEOUT))
        native.event("turn/completed", threadId=thread_id)
        assert not request_cards(flask_client, thread_id)
        from lib.orm import SessionLocal
        from lib.orm.models import SessionSpan
        from sqlmodel import select

        with SessionLocal() as db:
            observations = db.exec(select(SessionSpan).where(
                SessionSpan.trace_id == thread_id, SessionSpan.name == "permission.request",
            )).all()
        assert any(json.loads(row.attributes)["approval_turn_id"] == turn for row in observations)
        with chromium_approval(browser_server, "memory-policy-blocked", thread_id, reason):
            pass


@pytest.mark.parametrize("decision", ("allow", "cancel"))
def test_external_codex_approval_read_only(codex, browser_server, responses, decision):
    from lib.agent_codex.external_approvals import resume
    from lib.agent_messages.store import list_session_messages

    with native_pending(codex) as (thread_id, screen, tui):
        with native_pending(codex) as (other_id, _, other_tui):
            assert other_tui.poll() is None
        assert other_tui.poll() is not None
        owner = resume(other_id)
        try:
            resumed_turn(owner, "确认发送")
            with chromium_approval(browser_server, "terminal", thread_id, ARGUMENTS["title"], other_id) as browser:
                read_until(browser.stdout.fileno(), rb"CHROMIUM_READY")
                assert tui.poll() is None
                os.write(screen, b"1\r" if decision == "allow" else b"2\r")
                expected = "delivered" if decision == "allow" else "user cancelled MCP tool call"
                assert expected in str(responses.outcomes.get(timeout=TIMEOUT))
                read_until(browser.stdout.fileno(), rb"CHROMIUM_OWNED_READY")
                owner.close()
            if decision == "allow":
                assert_messages(thread_id, title=ARGUMENTS["title"])
            else:
                assert not list_session_messages(thread_id)
        finally:
            owner.close()
