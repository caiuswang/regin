"""A codex task run launches over `codex app-server` through the real launcher.

A fake `codex` on PATH (`fake_codex_run_server.py`) speaks the app-server
JSON-RPC and logs every message it is sent, so each test reads what codex
would actually have been asked.
"""

from __future__ import annotations

import json
import os
import stat
import sys
import time
from pathlib import Path

import pytest

from lib.agent_acp import registry as acp_registry
from lib.agent_codex import launcher
from lib.orm.models.tasks import RUN_STATUS_RUNNING, TASK_STATUS_ARMED
from lib.providers.codex import CodexProvider
from lib.tasks import runs
from lib.tasks.arm import parse_arm
from lib.tasks.capture import CaptureRejected

FAKE = Path(__file__).with_name("fake_codex_run_server.py")


@pytest.fixture
def fake_codex(tmp_path, monkeypatch):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    script = bindir / "codex"
    script.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{FAKE}" "$@"\n')
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{bindir}{os.pathsep}{os.environ['PATH']}")
    wire = tmp_path / "wire.jsonl"
    monkeypatch.setenv("FAKE_CODEX_LOG", str(wire))
    return wire


@pytest.fixture
def spans(monkeypatch):
    posted: list[dict] = []
    monkeypatch.setattr("lib.hook_plugin.post_span",
                        lambda **span: posted.append(span))
    return posted


@pytest.fixture
def handles():
    opened = []
    yield opened
    for handle in opened:
        handle.close("test over")


def _wire(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines()] \
        if path.exists() else []


def _calls(path: Path, method: str) -> list[dict]:
    return [m.get("params") or {} for m in _wire(path) if m.get("method") == method]


def _until(predicate, timeout: float = 20):
    deadline = time.time() + timeout
    while time.time() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(0.05)
    raise AssertionError("condition not reached")


def _launch(handles, tmp_path, **kwargs):
    handle = launcher.launch_run(kwargs.pop("prompt", "do the thing"),
                                 cwd=str(tmp_path), **kwargs)
    handles.append(handle)
    return handle


def test_codex_task_run_launches_over_app_server(tmp_db, native_task, fake_codex,
                                                 tmp_path, monkeypatch):
    from lib.orm import SessionLocal
    from lib.orm.models import Session as TraceSession

    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.example:3128")
    monkeypatch.setattr(runs.supervisor, "launch_run", lambda *a, **k: (
        pytest.fail("codex must not launch through the Claude SDK")))
    task_id = native_task(title="codex task", status=TASK_STATUS_ARMED)
    runs.open_attempt(task_id, params={"provider": "codex", "cwd": str(tmp_path),
                                       "one_shot": True})

    view = runs.start_run(task_id)

    assert view["status"] == RUN_STATUS_RUNNING
    assert view["trace_id"] == "thread-fake-1"
    with SessionLocal() as session:
        row = session.get(TraceSession, "thread-fake-1")
        assert row is not None and row.agent_type == "codex"
    started = _calls(fake_codex, "thread/start")
    assert len(started) == 1
    assert (started[0]["approvalPolicy"], started[0]["sandbox"]) == (
        "never", "danger-full-access")
    assert "model" not in started[0]
    turn = _until(lambda: _calls(fake_codex, "turn/start"))[0]
    assert turn["threadId"] == "thread-fake-1"
    assert "codex task" in turn["input"][-1]["text"]
    env = _wire(fake_codex)[0]["env"]
    assert env == {"HTTPS_PROXY": "http://proxy.example:3128", "REGIN_BRIDGE": "0"}
    _until(lambda: not acp_registry.is_owned("thread-fake-1"))


@pytest.mark.parametrize("mode, policy, sandbox, extra", [
    ("default", "on-request", "workspace-write", {}),
    ("acceptEdits", "on-request", "workspace-write", {}),
    ("plan", "on-request", "read-only", {}),
    ("auto", "on-request", "workspace-write", {"approvalsReviewer": "auto_review"}),
    ("dontAsk", "never", "workspace-write", {}),
    ("bypassPermissions", "never", "danger-full-access", {}),
    ("", "never", "danger-full-access", {}),
])
def test_permission_mode_maps_to_thread_params(mode, policy, sandbox, extra):
    params = launcher.thread_params("/w", "gpt-x", mode)
    assert params == {"cwd": "/w", "model": "gpt-x", "approvalPolicy": policy,
                      "sandbox": sandbox, **extra}


def test_model_and_effort_reach_the_wire(tmp_db, fake_codex, tmp_path, handles):
    _launch(handles, tmp_path, model="gpt-6.1-sol", effort="high", one_shot=True)
    assert _calls(fake_codex, "thread/start")[0]["model"] == "gpt-6.1-sol"
    assert _until(lambda: _calls(fake_codex, "turn/start"))[0]["effort"] == "high"


def test_armed_skill_rides_as_a_skill_input_item(tmp_db, fake_codex, tmp_path, handles):
    _launch(handles, tmp_path, skill="demo", one_shot=True)
    items = _until(lambda: _calls(fake_codex, "turn/start"))[0]["input"]
    assert items[0] == {"type": "skill", "name": "demo",
                        "path": "/skills/demo/SKILL.md"}
    assert items[1] == {"type": "text", "text": "do the thing"}


def test_enqueue_during_an_active_turn_steers_it(tmp_db, fake_codex, tmp_path,
                                                 handles, monkeypatch):
    monkeypatch.setenv("FAKE_CODEX_HOLD_TURN", "1")
    handle = _launch(handles, tmp_path)
    _until(lambda: handle._active_turn == "turn-1")

    assert handle.enqueue("also check the docs")

    steer = _until(lambda: _calls(fake_codex, "turn/steer"))[0]
    assert steer == {"threadId": "thread-fake-1", "expectedTurnId": "turn-1",
                     "input": [{"type": "text", "text": "also check the docs"}]}
    assert len(_calls(fake_codex, "turn/start")) == 1
    assert handle.queued_prompts() == []
    _until(lambda: handle.turns)
    assert handle.turns[0].status == "exited"


def test_enqueue_while_idle_starts_a_new_turn(tmp_db, fake_codex, tmp_path, handles):
    handle = _launch(handles, tmp_path)
    _until(lambda: handle.turns and not handle.turn_in_flight)

    assert handle.enqueue("next step")

    second = _until(lambda: _calls(fake_codex, "turn/start")[1:])[0]
    assert second["input"] == [{"type": "text", "text": "next step"}]
    assert _calls(fake_codex, "turn/steer") == []


def test_approval_request_parks_for_the_operator(tmp_db, fake_codex, tmp_path,
                                                 handles, spans, monkeypatch):
    from lib.agent_sdk import registry as sdk_registry

    monkeypatch.setenv("FAKE_CODEX_APPROVAL", "1")
    handle = _launch(handles, tmp_path, permission_mode="default")
    started = _calls(fake_codex, "thread/start")[0]
    assert (started["approvalPolicy"], started["sandbox"]) == (
        "on-request", "workspace-write")

    park = _until(handle.permissions.pending)[0]
    assert (park.tool_name, park.tool_use_id) == ("Bash", "exec-approve-1")
    assert park.tool_input["command"] == "rm -rf build"
    assert [s["attributes"].get("tool_use_id") for s in spans] == ["exec-approve-1"]

    ok, _ = sdk_registry.resolve_permission("thread-fake-1", {"behavior": "deny"},
                                            "exec-approve-1")
    assert ok
    answer = _until(lambda: [m for m in _wire(fake_codex)
                             if m.get("id") == "approval-1"])[0]
    assert answer["result"] == {"decision": "decline"}
    _until(lambda: handle.turns)
    assert handle.turns[0].status == "exited"
    assert not handle.is_closed


def test_allow_answers_accept(tmp_db, fake_codex, tmp_path, handles, spans,
                              monkeypatch):
    monkeypatch.setenv("FAKE_CODEX_APPROVAL", "1")
    handle = _launch(handles, tmp_path, permission_mode="default")
    _until(handle.permissions.pending)
    assert handle.permissions.resolve({"behavior": "allow"})[0]
    answer = _until(lambda: [m for m in _wire(fake_codex)
                             if m.get("id") == "approval-1"])[0]
    assert answer["result"] == {"decision": "accept"}


def test_user_input_request_parks_as_a_question(tmp_db, spans):
    import threading

    handle = launcher.CodexRunHandle("t1", None, "/w", "")
    out = {}
    worker = threading.Thread(target=lambda: out.update(handle.on_user_input({
        "itemId": "call-q", "questions": [
            {"id": "q1", "header": "Pick", "question": "Which?",
             "options": [{"label": "A", "description": ""},
                         {"label": "B", "description": ""}]},
            {"id": "q2", "header": "Free", "question": "Why?", "options": None}]})))
    worker.start()
    park = _until(handle.permissions.pending)[0]
    assert park.kind == "question"
    assert park.tool_input["questions"][0]["question"] == "Which?"
    assert handle.permissions.answer([{"option_index": 1}])[0]
    worker.join(5)
    assert out == {"answers": {"q1": {"answers": ["B"]}, "q2": {"answers": []}}}


def test_missing_codex_refuses_launch(tmp_db, native_task, tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    task_id = native_task(title="codex task", status=TASK_STATUS_ARMED)
    runs.open_attempt(task_id, params={"provider": "codex", "cwd": str(tmp_path)})
    with pytest.raises(runs.RunRefused, match="codex CLI not found"):
        runs.start_run(task_id)
    assert runs.latest_attempt(task_id)["status"] == "failed"


def test_codex_cannot_launch_in_tmux(flask_client):
    rows = flask_client.get("/api/agent-runs/launch-options").get_json()["providers"]
    codex = next(r for r in rows if r["id"] == "codex")
    assert codex["launch_modes"] == ["sdk"]
    assert codex["labels"] == {"sdk": "app-server"}
    assert codex["fields"] == {"sdk": ["model", "permission_mode", "effort"]}
    with pytest.raises(CaptureRejected) as err:
        parse_arm({"provider": "codex", "launch": "tmux"})
    assert err.value.field == "launch"


def test_models_come_from_the_codex_models_cache(tmp_path):
    cache = tmp_path / "models_cache.json"
    cache.write_text(json.dumps({"models": [
        {"slug": "gpt-a", "visibility": "list"},
        {"slug": "codex-auto-review", "visibility": "hide"},
        {"slug": "gpt-b"}]}))
    provider = CodexProvider({"models_cache_path": str(cache)})
    assert [m["id"] for m in provider.launch_capabilities()["models"]] == \
        ["gpt-a", "gpt-b"]
    missing = CodexProvider({"models_cache_path": str(tmp_path / "none.json")})
    assert missing.launch_capabilities()["models"] == []


def test_skill_invocation_leaves_the_skill_to_the_input_item():
    text = CodexProvider().skill_invocation("demo", "--fast", ["other"])
    assert not text.startswith("/")
    assert text.startswith("--fast\n\n")
    assert "`other`" in text


def test_codex_start_assigns_primary_repo(tmp_path):
    from lib.orm import SessionLocal
    from lib.orm.models import Repo, SessionRepo
    from sqlmodel import select
    with SessionLocal() as session:
        repo = Repo(name='codex-start-repo', path=str(tmp_path), is_active=1)
        session.add(repo)
        session.commit()
        repo_id = repo.id
    launcher._record_session_start('codex-repo-session', str(tmp_path), 'gpt-test')
    with SessionLocal() as session:
        row = session.exec(select(SessionRepo).where(
            SessionRepo.trace_id == 'codex-repo-session')).one()
        assert row.repo_id == repo_id
        assert row.is_primary == 1
