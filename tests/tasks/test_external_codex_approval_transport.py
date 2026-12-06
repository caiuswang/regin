"""用真实 Codex 和 regin MCP 验证审批协议，模型输出由本地 Responses 服务固定。"""

from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from queue import Empty, Queue
from subprocess import DEVNULL, PIPE, STDOUT, Popen, TimeoutExpired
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


class Responses(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        turn = []
        for item in body["input"]:
            if item.get("role") == "user":
                turn.clear()
            turn.append(item)
        namespace = next((tool for tool in body["tools"] if tool.get("name") == "mcp__regin"), None)
        if namespace is None or any(item["type"] == "function_call_output" for item in turn):
            self.reply([("response.completed", {"response": {"id": "resp_done", "output": []}})])
            return

        assert "send_to_user" in {tool["name"] for tool in namespace["tools"]}
        call_id = uuid4().hex
        call = {
            "id": f"fc_{call_id}", "type": "function_call", "call_id": f"call_{call_id}",
            "namespace": namespace["name"], "name": "send_to_user",
            "arguments": json.dumps(ARGUMENTS, ensure_ascii=False),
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


@pytest.fixture
def codex(tmp_path, monkeypatch):
    binary = shutil.which("codex")
    if binary is None:
        pytest.skip("此验收需要本机安装 Codex CLI")

    with ThreadingHTTPServer(("127.0.0.1", 0), Responses) as provider:
        thread = Thread(target=provider.serve_forever, daemon=True)
        thread.start()
        home = tmp_path / "codex"
        home.mkdir()
        monkeypatch.setenv("CODEX_HOME", str(home))
        monkeypatch.setenv("TERM", "xterm-256color")
        monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
        monkeypatch.chdir(tmp_path)
        port = provider.server_port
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
[mcp_servers.regin]
command = {json.dumps(sys.executable)}
args = [{json.dumps(str(ROOT / "lib/regin_mcp/server.py"))}]
enabled_tools = ["send_to_user"]
default_tools_approval_mode = "prompt"
""", encoding="utf-8")
        try:
            yield binary, home
        finally:
            provider.shutdown()
            thread.join()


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


def start_turn(rpc, thread_id):
    return rpc.call("turn/start", {
        "threadId": thread_id, "input": [{"type": "text", "text": PROMPT}],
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
