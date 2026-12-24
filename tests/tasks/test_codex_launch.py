"""A codex task run launches over `codex app-server` through the real launcher.

A fake `codex` on PATH (`fake_codex_run_server.py`) speaks the app-server
JSON-RPC and logs every message it is sent, so each test reads what codex
would actually have been asked.
"""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import Mock

import pytest

from lib.agent_acp import registry as acp_registry
from lib.agent_bridge import attachments, store as bridge_store
from lib.agent_codex import launcher
from lib.agent_sdk import registry as sdk_registry, supervisor
from lib.orm.models.tasks import RUN_STATUS_RUNNING, TASK_STATUS_ARMED
from lib.providers.codex import CodexProvider
from lib.settings import settings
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
    skill_path = _make_skill(tmp_path / "native", "demo")
    monkeypatch.setenv("FAKE_CODEX_SKILL_PATH", str(skill_path))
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


def _make_skill(root: Path, name: str, body="") -> Path:
    path = root / name / "SKILL.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body or f"---\nname: {name}\ndescription: Describe {name}\n---\nUse this workflow.")
    return path.resolve()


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


@pytest.mark.parametrize("resume,tier", [(None, "priority"), ("thread-fake-1", "default")])
def test_codex_thread_options(flask_client, tmp_db, fake_codex, tmp_path, handles,
                              monkeypatch, resume, tier):
    monkeypatch.setattr(settings.agent_sdk, "enabled", True)
    if resume:
        monkeypatch.setattr("web.blueprints.agent_runs.provider_for_trace", lambda _: CodexProvider())
    response = flask_client.post("/api/agent-runs", json={
        "provider": "codex", "cwd": str(tmp_path), "resume": resume,
        "service_tier": tier, "reasoning_summary": "concise",
    })
    assert response.status_code == 200
    assert response.get_json()["launched"]
    handle = acp_registry.get("thread-fake-1")
    handles.append(handle)
    method = "thread/resume" if resume else "thread/start"
    assert _calls(fake_codex, method)[0]["serviceTier"] == tier
    assert handle.enqueue("first prompt")
    assert _until(lambda: _calls(fake_codex, "turn/start"))[0]["summary"] == "concise"


def test_codex_options_apply_to_next_turn(flask_client, tmp_db, fake_codex, tmp_path,
                                          handles, monkeypatch):
    monkeypatch.setenv("FAKE_CODEX_HOLD_TURN", "1")
    handle = _launch(handles, tmp_path, service_tier="priority")
    _until(lambda: handle._active_turn == "turn-1")
    config_url = f"/api/sessions/{handle.trace_id}/config"
    for key, value in [("service_tier", "default"), ("reasoning_summary", "detailed")]:
        response = flask_client.post(config_url, json={"key": key, "value": value})
        assert response.status_code == 200
        result = response.get_json()
        assert result["applied"]
        setting = next(s for s in result["config"]["settings"] if s["key"] == key)
        assert (setting["mode"], setting["pending"]) == ("next_turn", value)
        assert setting["effective"] == ("priority" if key == "service_tier" else None)

    assert handle.enqueue("steer current")
    steer = _calls(fake_codex, "turn/steer")[0]
    assert "serviceTier" not in steer and "summary" not in steer
    _until(lambda: handle.turns and not handle.turn_in_flight)

    assert handle.enqueue("start next turn")
    second = _until(lambda: _calls(fake_codex, "turn/start")[1:])[0]
    assert (second["serviceTier"], second["summary"]) == ("default", "detailed")
    _until(lambda: handle._active_turn == "turn-2")
    assert handle.enqueue("finish second turn")
    _until(lambda: len(handle.turns) == 2)

    state = {s["key"]: s for s in flask_client.get(config_url).get_json()["settings"]}
    assert state["service_tier"]["effective"] == "default"
    assert state["reasoning_summary"]["effective"] == "detailed"
    assert state["service_tier"]["pending"] is None
    assert handle.enqueue("start third turn")
    third = _until(lambda: _calls(fake_codex, "turn/start")[2:])[0]
    assert "serviceTier" not in third and "summary" not in third


def test_codex_one_shot_refuses_next_turn_settings(flask_client, tmp_db, fake_codex,
                                                  tmp_path, handles, monkeypatch):
    monkeypatch.setenv("FAKE_CODEX_HOLD_TURN", "1")
    handle = _launch(handles, tmp_path, service_tier="priority",
                     reasoning_summary="concise", one_shot=True)
    _until(lambda: handle._active_turn == "turn-1")
    assert _calls(fake_codex, "thread/start")[0]["serviceTier"] == "priority"
    assert _calls(fake_codex, "turn/start")[0]["summary"] == "concise"
    url = f"/api/sessions/{handle.trace_id}/config"
    state = {s["key"]: s for s in flask_client.get(url).get_json()["settings"]}
    for key, value in [("service_tier", "default"), ("reasoning_summary", "none")]:
        assert state[key]["mode"] == "resume"
        assert not flask_client.post(url, json={"key": key, "value": value}).get_json()["applied"]
        with pytest.raises(ValueError, match="one-shot"):
            handle.apply_setting(key, value)
    assert handle.enqueue("finish")
    _until(lambda: not acp_registry.is_owned(handle.trace_id))
    assert len(_calls(fake_codex, "turn/start")) == 1


def test_codex_settings_snapshot_across_turn_ack(tmp_path, monkeypatch):
    server = Mock()
    server.request.return_value = {"turn": {"id": "turn-1"}}
    handle = launcher.CodexRunHandle("trace", server, str(tmp_path), "", service_tier="priority")
    monkeypatch.setattr(sdk_registry, "_acp_handle", lambda _: handle)
    monkeypatch.setattr(handle, "_await_turn", lambda _: {"status": "completed"})
    handle.apply_setting("service_tier", "default")
    confirmations = []

    def record_confirmation(name, payload, *, topic=None):
        if name == "session_config_changed":
            snapshot = sdk_registry.live_settings(payload["trace_id"])
            confirmations.append((topic, snapshot.values["service_tier"],
                                  snapshot.next_turn["service_tier"]))

    monkeypatch.setattr("lib.notifications.hub.broadcast_event", record_confirmation)
    condition = handle._cond

    @contextmanager
    def start_turn_after_read():
        with condition:
            yield
        monkeypatch.setattr(handle, "_cond", condition)
        handle.run_turn([{"type": "text", "text": "next"}])

    monkeypatch.setattr(handle, "_cond", start_turn_after_read())
    before = sdk_registry.live_settings(handle.trace_id)
    after = sdk_registry.live_settings(handle.trace_id)
    assert confirmations == [(f"trace:{handle.trace_id}", "default", None)]
    assert (before.values["service_tier"], before.next_turn["service_tier"]) == ("priority", "default")
    assert (after.values["service_tier"], after.next_turn["service_tier"]) == ("default", None)


def test_codex_task_arm_carries_turn_options(tmp_db, native_task, fake_codex, tmp_path):
    task_id = native_task(title="codex options", status=TASK_STATUS_ARMED)
    armed = parse_arm({"provider": "codex", "cwd": str(tmp_path),
                       "service_tier": "priority", "reasoning_summary": "none"})
    runs.open_attempt(task_id, params=armed["params"])
    view = runs.start_run(task_id)
    assert _calls(fake_codex, "thread/start")[0]["serviceTier"] == "priority"
    assert _until(lambda: _calls(fake_codex, "turn/start"))[0]["summary"] == "none"
    _until(lambda: not acp_registry.is_owned(view["trace_id"]))


def test_armed_skill_rides_as_a_skill_input_item(tmp_db, fake_codex, tmp_path, handles):
    _launch(handles, tmp_path, skill="demo", one_shot=True)
    items = _until(lambda: _calls(fake_codex, "turn/start"))[0]["input"]
    assert items[0] == {"type": "skill", "name": "demo",
                        "path": str((tmp_path / "native/demo/SKILL.md").resolve())}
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


_THREAD = "thread-fake-1"
_PNG1 = ("iVBORw0KGgoAAAANSUhEUgAAAAIAAAAECAIAAAArjXluAAAAEElEQVR42mM4oaEBRAzYKAB/"
         "nAjB1BwJlwAAAABJRU5ErkJggg==")
_PNG2 = ("iVBORw0KGgoAAAANSUhEUgAAAAMAAAAECAIAAADETxJQAAAAEElEQVR42mM4oaEBQQx4WQAO"
         "Nw0hwo0ilwAAAABJRU5ErkJggg==")


@pytest.fixture
def pause_codex_queue(monkeypatch):
    drain = threading.Event()
    take = launcher.CodexRunHandle._take

    def paused(handle, block):
        assert drain.wait(10)
        return take(handle, block)

    monkeypatch.setattr(launcher.CodexRunHandle, "_take", paused)
    yield drain.set
    drain.set()


def _stage_image(client, png, trace_id=_THREAD):
    response = client.post(f"/api/sessions/{trace_id}/bridge-attachments",
                           json={"data_b64": png})
    assert response.status_code == 200, response.get_json()
    return response.get_json()["marker"]


def _send(client, text, **fields):
    return client.post(f"/api/sessions/{_THREAD}/bridge-send",
                       json={"text": text, **fields}).get_json()


def _prompt_input(text, *images):
    return [{"type": "text", "text": text}] + [
        {"type": "image", "url": f"data:image/png;base64,{image}"} for image in images]


def test_codex_paste_reaches_active_turn(flask_client, fake_codex, tmp_path,
                                         handles, monkeypatch):
    monkeypatch.setenv("FAKE_CODEX_HOLD_TURN", "1")
    handle = _launch(handles, tmp_path)
    _until(lambda: handle._active_turn == "turn-1")
    first, second = [_stage_image(flask_client, png) for png in (_PNG1, _PNG2)]
    text = f"compare {second} {first} {second}"

    sent = _send(flask_client, text)

    assert sent["delivered"]
    assert _calls(fake_codex, "turn/steer") == [
        {"threadId": _THREAD, "expectedTurnId": "turn-1",
         "input": _prompt_input(text, _PNG2, _PNG1)}]
    assert len(_calls(fake_codex, "turn/start")) == 1
    assert handle.queued_prompts() == []
    audit, = bridge_store.list_bridge_messages(_THREAD)
    assert (audit["id"], audit["body"]) == (sent["id"], text)


@pytest.mark.parametrize("mode", ["idle", "resume", "stale"])
def test_codex_queued_image_delivery(flask_client, fake_codex, tmp_path, handles,
                                     monkeypatch, pause_codex_queue, mode):
    if mode == "resume":
        launcher._record_session_start(_THREAD, str(tmp_path), "")
        marker = _stage_image(flask_client, _PNG1)
        sent = {}

        def launch_during_reservation(prompt, **kwargs):
            sent.update(_send(flask_client, marker))
            assert sent["delivered"] and "starting" in sent["detail"]
            assert _calls(fake_codex, "turn/start") == []
            return _launch(handles, tmp_path, prompt=prompt,
                           resume=kwargs["resume"])

        monkeypatch.setattr(settings.agent_sdk, "enabled", True)
        supervisor.launch_channel(launch_during_reservation, "", resume=_THREAD)
        handle = handles[-1]
    else:
        if mode == "stale":
            monkeypatch.setenv("FAKE_CODEX_STALE_STEER", "1")
        handle = _launch(handles, tmp_path, prompt="launch" if mode == "stale" else "")
        if mode == "stale":
            _until(lambda: handle._active_turn == "turn-1")
        marker = _stage_image(flask_client, _PNG1)
        sent = _send(flask_client, marker)

    assert sent["delivered"]
    entry, = handle._queue
    assert entry.row_id == sent["id"]
    summary, = sdk_registry.queued_prompts(_THREAD)
    assert summary == {"id": entry.id, "text": marker}
    pause_codex_queue()

    turns = _until(lambda: handle.turns[1:] if mode == "stale" else handle.turns)
    assert [turn.status for turn in turns] == ["exited"]
    starts = _calls(fake_codex, "turn/start")
    assert [call["input"] for call in starts] == (
        [_prompt_input("launch"), _prompt_input(marker, _PNG1)] if mode == "stale"
        else [_prompt_input(marker, _PNG1)])
    assert [call["input"] for call in _calls(fake_codex, "turn/steer")] == (
        [_prompt_input(marker, _PNG1)] if mode == "stale" else [])
    assert handle.queued_prompts() == []


def test_codex_attachment_edit_and_isolation(flask_client, fake_codex, tmp_path,
                                             handles, pause_codex_queue):
    handle = _launch(handles, tmp_path, prompt="")
    first, second, cancelled = [_stage_image(flask_client, png)
                                for png in (_PNG1, _PNG2, _PNG1)]
    _stage_image(flask_client, _PNG2, "other-trace")
    assert _stage_image(flask_client, _PNG1, "other-trace") == second

    original = f"compare {first} {second}"
    assert _send(flask_client, original)["delivered"]
    cancel_row = _send(flask_client, cancelled)["id"]
    entry, to_cancel = handle.queued_prompts()
    queue = f"/api/agent-runs/{_THREAD}/queue"
    result = flask_client.patch(f"{queue}/{entry['id']}",
                                json={"prompt": cancelled}).get_json()
    assert not result["updated"] and cancelled in result["detail"]
    assert handle.queued_prompts()[0]["text"] == original
    reordered = f"{second} {first} {second}"
    assert flask_client.patch(f"{queue}/{entry['id']}",
                              json={"prompt": reordered}).get_json()["updated"]
    assert [pic["idx"] for pic in handle._queue[0].images] == [2, 1]
    assert flask_client.patch(f"{queue}/{entry['id']}",
                              json={"prompt": second}).get_json()["updated"]
    removed = flask_client.delete(f"{queue}/{to_cancel['id']}")
    assert removed.status_code == 200, removed.get_json()
    assert removed.get_json()["removed"]
    bridge_store.mark_delivered(cancel_row, True, "prompt queued")
    audit = next(row for row in bridge_store.list_bridge_messages(_THREAD)
                 if row["id"] == cancel_row)
    assert audit["delivery_detail"] == "cancelled by operator"
    assert not audit["delivered"]

    pause_codex_queue()

    assert _until(lambda: handle.turns)[0].status == "exited"
    assert [call["input"] for call in _calls(fake_codex, "turn/start")] == [
        _prompt_input(second, _PNG2)]
    assert handle.queued_prompts() == []


@pytest.mark.parametrize("invalid", ["missing", "claimed", "other_trace", "admitted"])
def test_codex_invalid_picture_refusal(flask_client, fake_codex, tmp_path, handles,
                                       pause_codex_queue, invalid):
    handle = _launch(handles, tmp_path, prompt="")
    valid = _stage_image(flask_client, _PNG1)
    bad = "[Image #2]"
    if invalid == "claimed":
        assert _stage_image(flask_client, _PNG2) == bad
        assert attachments.mark_claimed(_THREAD, 2, "previous-prompt")
    elif invalid == "other_trace":
        _stage_image(flask_client, _PNG2, "other-trace")
        assert _stage_image(flask_client, _PNG2, "other-trace") == bad
    elif invalid == "admitted":
        assert _stage_image(flask_client, _PNG2) == bad
        assert _send(flask_client, bad)["delivered"]
    prior_queue = handle.queued_prompts()

    refused = _send(flask_client, f"{valid} {bad}")

    assert not refused["delivered"] and bad in refused["detail"]
    assert handle.queued_prompts() == prior_queue
    assert _calls(fake_codex, "turn/start") == _calls(fake_codex, "turn/steer") == []
    assert _send(flask_client, valid)["delivered"]
    pause_codex_queue()
    _until(lambda: len(handle.turns) == len(prior_queue) + 1)
    assert _calls(fake_codex, "turn/start")[-1]["input"] == _prompt_input(valid, _PNG1)


def test_approval_request_parks_for_the_operator(tmp_db, fake_codex, tmp_path,
                                                 handles, spans, monkeypatch):
    from lib.agent_sdk import registry as sdk_registry

    monkeypatch.setenv("FAKE_CODEX_APPROVAL", "1")
    handle = _launch(handles, tmp_path, permission_mode="default")
    started = _calls(fake_codex, "thread/start")[0]
    assert (started["approvalPolicy"], started["sandbox"]) == (
        "on-request", "workspace-write")

    park = _until(handle.permissions.pending)[0]
    assert park.tool_name == "Bash"
    assert park.tool_input["item"]["itemId"] == "exec-approve-1"
    assert park.tool_input["scope"]["command"] == "rm -rf build"
    assert _until(lambda: [s["attributes"].get("tool_use_id") for s in spans]) == [
        park.tool_use_id]

    ok, _ = sdk_registry.resolve_permission("thread-fake-1", {"behavior": "deny"},
                                            park.tool_use_id)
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
    park = _until(handle.permissions.pending)[0]
    assert handle.permissions.resolve({"behavior": "allow"}, park.tool_use_id)[0]
    answer = _until(lambda: [m for m in _wire(fake_codex)
                             if m.get("id") == "approval-1"])[0]
    assert answer["result"] == {"decision": "accept"}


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
    assert codex["fields"] == {"sdk": ["model", "permission_mode", "effort",
                                      "service_tier", "reasoning_summary"]}
    assert codex["turn_options"]["service_tier"] == ["default", "priority"]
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


def _approval(method, request_id, *, thread_id="thread-fake-1", turn_id="turn-1",
              item_id="item-1", **details):
    return {"jsonrpc": "2.0", "id": request_id,
            "method": f"item/{method}/requestApproval",
            "params": {"threadId": thread_id, "turnId": turn_id,
                       "itemId": item_id, **details}}


def _notification(method, **params):
    return {"jsonrpc": "2.0", "method": method,
            "params": {"threadId": "thread-fake-1", **params}}


def _emit(handle, *messages):
    handle._client.request("test/emit", {"messages": messages})


def _replies(handle, wire):
    _emit(handle)
    return [(msg["id"], msg["result"]) for msg in _wire(wire) if "result" in msg]


def _approval_cards(client, handle):
    response = client.get("/api/agent-messages/blockers")
    assert response.status_code == 200
    return {card["approval"]["requestId"]: card for card in response.get_json()["blockers"]
            if card["trace_id"] == handle.trace_id}


def _decide(client, handle, behavior, target=None, **kwargs):
    payload = {"behavior": behavior}
    if target is not None:
        payload["tool_use_id"] = target
    return client.post(f"/api/sessions/{handle.trace_id}/bridge-decide", json=payload, **kwargs)


@pytest.fixture
def approval_handle(tmp_path, handles, fake_codex, spans, monkeypatch):
    monkeypatch.setenv("FAKE_CODEX_HOLD_TURN", "1")
    handle = _launch(handles, tmp_path, permission_mode="default")
    _until(lambda: handle._active_turn == "turn-1")
    return handle


def _user_input(request_id, *questions, turn_id="turn-1"):
    return {"jsonrpc": "2.0", "id": request_id, "method": "item/tool/requestUserInput",
            "params": {"threadId": "thread-fake-1", "turnId": turn_id,
                       "itemId": "same-item", "questions": questions}}


def test_codex_user_input_submits_all_questions(flask_client, approval_handle, fake_codex):
    handle = approval_handle
    choice = {"id": "q1", "question": "Which?", "options": [{"label": "A"}, {"label": "B"}]}
    note = {"id": "q2", "question": "Why?", "options": None, "isSecret": True}
    custom = {"id": "q3", "question": "What else?", "isOther": True, "options": [{"label": "C"}]}
    _emit(handle, _user_input(7, choice), _user_input("7", choice, note, custom))
    cards = flask_client.get("/api/agent-messages/blockers").get_json()["blockers"]
    short, long = sorted(cards, key=lambda card: len(card["questions"]))
    assert long["answerable"] == "question"
    assert long["questions"][1]["freeText"] and long["questions"][1]["secret"]
    assert short["msg_key"] != long["msg_key"]
    url = f"/api/sessions/{handle.trace_id}/bridge-answer"

    def submit(card, *answers):
        return flask_client.post(url, json={"tool_use_id": card["span_id"],
                                            "answers": answers}).get_json()["delivered"]

    assert not submit(long, {"option_index": 1})
    assert not submit(short, {"option_index": 2, "text": "unsupported"})
    assert _replies(handle, fake_codex) == []
    assert submit(long, {"option_index": 1, "label": "untrusted"},
                  {"option_index": 0, "text": "private answer"},
                  {"option_index": 1, "text": "different choice"})
    assert _replies(handle, fake_codex) == [("7", {"answers": {
        "q1": {"answers": ["B"]}, "q2": {"answers": ["user_note: private answer"]},
        "q3": {"answers": ["None of the above", "user_note: different choice"]},
    }})]
    assert "private answer" not in str(bridge_store.list_bridge_messages(handle.trace_id))
    assert not submit(long, {"option_index": 0})
    assert handle.permissions.pending()[0].tool_use_id == short["span_id"]


def test_codex_user_input_retires_with_its_rpc_or_turn(approval_handle, fake_codex):
    handle = approval_handle
    question = {"id": "q", "question": "Why?", "options": None}
    _emit(handle, _user_input(7, question), _user_input("7", question, turn_id="turn-2"))
    _emit(handle, _notification("serverRequest/resolved", requestId=7))
    assert len(handle.permissions.pending()) == 1
    _emit(handle, _notification("turn/completed", turn={"id": "turn-2", "status": "completed"}))
    assert not handle.permissions.pending()
    assert _replies(handle, fake_codex) == [("7", {"answers": {}})]
    _emit(handle, _user_input(7, question))
    assert not handle.permissions.pending()


def test_memory_approval_lesson_identity(flask_client, approval_handle, fake_codex):
    from lib.agent_codex.external_approvals import ELICITATION

    handle = approval_handle
    turn = {"threadId": handle.trace_id, "turnId": "turn-1"}
    base = {"message": "同一段正文", "title": "保留原始参数"}
    inputs = {
        1: {**base, "type": "lesson", "supersedes": "old-a"},
        "1": {**base, "type": "lesson", "supersedes": "old-b"},
        2: {**base, "type": "note", "supersedes": "old-a"},
    }
    items = {
        rid: {"type": "mcpToolCall", "id": item_id, "server": "regin",
              "tool": "send_to_user", "arguments": args}
        for (rid, args), item_id in zip(inputs.items(), ("replace-a", "replace-b", "note"))
    }
    _emit(handle, *(_notification("item/started", **turn, item=item) for item in items.values()))
    for rid, args in inputs.items():
        _emit(handle, {"jsonrpc": "2.0", "id": rid, "method": ELICITATION, "params": {
            **turn, "mode": "form", "serverName": "regin", "_meta": {
                "codex_approval_kind": "mcp_tool_call", "tool_name": "send_to_user", "tool_params": args,
            },
        }})

    def cards():
        response = flask_client.get("/api/agent-messages/blockers").get_json()
        return {card["target"]["requestId"]: card for row in response["blockers"]
                if row["trace_id"] == handle.trace_id for card in (row["message_approval"],)}

    pending = cards()
    assert pending.keys() == inputs.keys()
    for rid, card in pending.items():
        assert card["args"] == inputs[rid]
        assert card["item"] == {**turn, "itemId": items[rid]["id"]}
    assert pending["1"]["details"]["operation"] == "replace_lesson"
    assert pending["1"]["details"]["supersedes"] == "old-b"
    assert "operation" not in pending[2]["details"]
    tab = flask_client.application.test_client()
    tab.environ_base.update(flask_client.environ_base)
    with ThreadPoolExecutor() as pool:
        result = pool.submit(tab.post, f"/api/sessions/{handle.trace_id}/external-codex-approval",
                             json={"target": pending["1"]["target"], "decision": "allow_once"})
        try:
            _until(lambda: result.done() or _replies(handle, fake_codex))
            assert _replies(handle, fake_codex) == [("1", {"action": "accept", "content": {}})]
        finally:
            _emit(handle, _notification("serverRequest/resolved", requestId="1"),
                  _notification("item/completed", **turn, item={**items["1"], "status": "completed"}))
        assert result.result(timeout=5).get_json()["delivered"]
    assert cards() == {1: pending[1], 2: pending[2]}


def test_f218_approval_roundtrip(flask_client, approval_handle, fake_codex):
    from lib.agent_bridge.store import list_bridge_messages
    from lib.auth import create_token

    handle = approval_handle
    initialize = _calls(fake_codex, "initialize")[0]
    assert initialize["capabilities"] == {"experimentalApi": True}
    command = "printf '%s' 'a b' | wc -c"
    _emit(handle, _approval("commandExecution", "rpc-1", reason="sandbox"),
          _approval("fileChange", 2, item_id="edit", reason="edit files"))
    initial = _approval_cards(flask_client, handle)
    assert initial[2]["decision_options"] == ["deny"]
    _emit(handle, _notification("item/started", turnId="turn-other",
                                item={"id": "item-1", "type": "commandExecution",
                                      "command": "wrong turn", "cwd": "/other"}))
    assert _approval_cards(flask_client, handle)["rpc-1"]["decision_options"] == ["deny"]
    _emit(handle, _notification("item/started", turnId="turn-1",
                                item={"id": "item-1", "type": "commandExecution",
                                      "command": command, "cwd": "/work"}),
          _notification("item/started", turnId="turn-1",
                        item={"id": "edit", "type": "fileChange",
                              "changes": [{"path": "/work/a"}, {"path": "/work/b",
                                          "kind": {"type": "update",
                                                   "move_path": "/elsewhere/b"}}]}))
    cards = _approval_cards(flask_client, handle)
    cmd, edit = cards["rpc-1"], cards[2]
    assert (cmd["span_id"], edit["span_id"]) == (initial["rpc-1"]["span_id"],
                                                initial[2]["span_id"])
    assert cmd["approval"]["scope"] == {
        "kind": "command", "command": command, "cwd": "/work", "reason": "sandbox"}
    assert edit["approval"]["scope"] == {
        "kind": "fileChange", "paths": ["/work/a", "/work/b", "/elsewhere/b"],
        "reason": "edit files"}
    viewer = {"Authorization": f"Bearer {create_token(2, 'reader', 'viewer')}"}
    editor = {"Authorization": f"Bearer {create_token(3, 'operator', 'editor')}"}
    denied = _decide(flask_client, handle, "allow", cmd["span_id"], headers=viewer)
    assert denied.status_code == 403
    assert _replies(handle, fake_codex) == []
    for behavior, card in [("allow", cmd), ("deny", edit)]:
        assert _decide(flask_client, handle, behavior, card["span_id"],
                       headers=editor).get_json()["delivered"]
    assert _replies(handle, fake_codex) == [
        ("rpc-1", {"decision": "accept"}), (2, {"decision": "decline"})]
    rows = list_bridge_messages(handle.trace_id)
    assert [(row["delivered"], row["delivery_path"], card["span_id"] in row["body"])
            for row, card in zip(rows, (edit, cmd), strict=True)] == [
        (1, "codex", True), (1, "codex", True)]
    assert _approval_cards(flask_client, handle) == {}


def test_f218_permission_grant_scope(flask_client, approval_handle, fake_codex):
    handle = approval_handle
    profile = {"network": {"enabled": True}, "fileSystem": {
        "entries": [{"access": "read", "path": {"type": "path", "path": "/work/in"}},
                    {"access": "write", "path": {"type": "path", "path": "/work/out"}}]}}
    _emit(handle, *(_approval("permissions", rid, permissions=profile, cwd="/work",
                             reason="read input and write output") for rid in (1, 2)))
    cards = _approval_cards(flask_client, handle)
    assert cards[1]["approval"]["scope"] == {
        "kind": "permissions", "requested": profile, "cwd": "/work",
        "reason": "read input and write output"}
    assert _decide(flask_client, handle, "allow", cards[1]["span_id"]).get_json()["delivered"]
    assert set(_approval_cards(flask_client, handle)) == {2}
    assert _decide(flask_client, handle, "deny", cards[2]["span_id"]).get_json()["delivered"]
    assert _replies(handle, fake_codex) == [
        (1, {"permissions": profile, "scope": "turn"}),
        (2, {"permissions": {}, "scope": "turn"})]


def test_f218_approval_options(flask_client, approval_handle, fake_codex):
    handle = approval_handle
    _emit(handle,
          _approval("commandExecution", 1, command="pwd",
                    availableDecisions=["acceptForSession", "decline"]),
          _approval("commandExecution", 2),
          _approval("fileChange", 3, grantRoot="/scope"),
          _approval("commandExecution", 4, kind="writeStdin", command="input"),
          _approval("permissions", 5, permissions={"unknown": True}),
          _approval("commandExecution", 6, command="curl https://example.test",
                    networkApprovalContext={"host": "example.test", "protocol": "https"},
                    availableDecisions=["accept", "acceptForSession"]),
          _approval("commandExecution", 7, command="pwd", availableDecisions=[]),
          _approval("commandExecution", 8, command="pwd",
                    additionalPermissions={"network": {"enabled": True}}))
    cards = _approval_cards(flask_client, handle)
    assert cards[3]["approval"]["scope"]["grantRoot"] == "/scope"
    assert cards[6]["approval"]["scope"] == {
        "kind": "network", "host": "example.test", "protocol": "https"}
    for rid in (1, 2, 3, 4, 5, 7, 8):
        assert "allow" not in cards[rid]["decision_options"]
        assert cards[rid]["approval"]["approval_disabled_reason"]
        assert not _decide(flask_client, handle, "allow", cards[rid]["span_id"]).get_json()["delivered"]
    assert cards[7]["decision_options"] == []
    assert cards[6]["decision_options"] == ["allow"]
    assert not _decide(flask_client, handle, "deny", cards[6]["span_id"]).get_json()["delivered"]
    assert _replies(handle, fake_codex) == []
    for rid in (1, 2, 3, 4, 5, 8):
        assert cards[rid]["decision_options"] == ["deny"]
        assert _decide(flask_client, handle, "deny", cards[rid]["span_id"]).get_json()["delivered"]
    assert _replies(handle, fake_codex) == [
        (rid, {"permissions": {}, "scope": "turn"} if rid == 5 else {"decision": "decline"})
        for rid in (1, 2, 3, 4, 5, 8)]


def test_f218_approval_exact_target(flask_client, approval_handle, fake_codex, tmp_path,
                                   handles, monkeypatch):
    handle = approval_handle
    second_wire = tmp_path / "second-wire.jsonl"
    monkeypatch.setenv("FAKE_CODEX_THREAD", "another-thread")
    monkeypatch.setenv("FAKE_CODEX_LOG", str(second_wire))
    other = _launch(handles, tmp_path, permission_mode="default")
    _emit(handle, _approval("commandExecution", 7, command="pwd", approvalId="callback-a"),
          _approval("commandExecution", "7", command="pwd", approvalId="callback-b"))
    _emit(other, _approval("commandExecution", 7, command="pwd", thread_id=other.trace_id))
    cards = _approval_cards(flask_client, handle)
    second = _approval_cards(flask_client, other)
    target = cards["7"]["span_id"]
    assert len({target, cards[7]["span_id"], second[7]["span_id"]}) == 3
    assert cards["7"]["approval"]["approvalId"] == "callback-b"
    assert _decide(flask_client, handle, "allow", target).get_json()["delivered"]
    for owner, wrong_target in ((handle, target), (handle, None), (other, target),
                                (handle, second[7]["span_id"]), (handle, "item-1")):
        assert not _decide(flask_client, owner, "deny", wrong_target).get_json()["delivered"]
    assert _replies(handle, fake_codex) == [("7", {"decision": "accept"})]
    assert _replies(other, second_wire) == []
    assert set(_approval_cards(flask_client, handle)) == {7}
    assert set(_approval_cards(flask_client, other)) == {7}


@pytest.mark.parametrize("end", ["stop", "exit"])
def test_f218_approval_ends_by_event(flask_client, approval_handle, fake_codex,
                                     end, monkeypatch):
    from threading import Event

    from lib.agent_codex import approvals
    from lib.agent_events import PermissionRequested
    from lib.providers.codex.app_server import AppServerError

    trace_started, release_trace, trace_finished = Event(), Event(), Event()
    post = approvals._post

    def hold_trace(event):
        if isinstance(event, PermissionRequested) and event.tool_input["requestId"] == "withdrawn":
            trace_started.set()
            release_trace.wait(5)
            trace_finished.set()
        post(event)

    monkeypatch.setattr(approvals, "_post", hold_trace)
    handle = approval_handle
    try:
        _emit(handle, _approval("commandExecution", 7, command="pwd"),
              _approval("commandExecution", "7", command="pwd"),
              _approval("permissions", 8, permissions={"network": {"enabled": True}}),
              _approval("commandExecution", 9, command="pwd", turn_id="turn-2"),
              _approval("commandExecution", "withdrawn", command="pwd"),
              _notification("serverRequest/resolved", requestId="withdrawn"))
        assert trace_started.wait(5)
        assert not trace_finished.is_set()
    finally:
        release_trace.set()
    cards = _approval_cards(flask_client, handle)
    assert set(cards) == {7, "7", 8, 9}
    assert _replies(handle, fake_codex) == []
    assert _approval_cards(flask_client, handle) == cards

    _emit(handle, _notification("serverRequest/resolved", requestId=7))
    assert set(_approval_cards(flask_client, handle)) == {"7", 8, 9}
    assert _replies(handle, fake_codex) == []
    _emit(handle, _notification("turn/completed", turn={"id": "turn-1", "status": "interrupted"}))
    assert set(_approval_cards(flask_client, handle)) == {9}
    assert _replies(handle, fake_codex) == [
        ("7", {"decision": "cancel"}), (8, {"permissions": {}, "scope": "turn"})]

    if end == "stop":
        handle.stop()
    else:
        with pytest.raises(AppServerError, match="app-server exited"):
            handle._client.request("test/exit")
    _until(lambda: not acp_registry.is_owned(handle.trace_id))
    assert _approval_cards(flask_client, handle) == {}
    final_replies = [(msg["id"], msg["result"]) for msg in _wire(fake_codex)
                     if "result" in msg][2:]
    assert final_replies == ([(9, {"decision": "cancel"})] if end == "stop" else [])
    for card in cards.values():
        assert not _decide(flask_client, handle, "allow", card["span_id"]).get_json()["delivered"]


def test_f218_approval_delivery_failure(flask_client, approval_handle, fake_codex,
                                         monkeypatch, spans):
    from lib.agent_bridge.store import list_bridge_messages
    from lib.providers.codex.app_server import AppServerError

    handle = approval_handle
    _emit(handle, _approval("commandExecution", "unsent", command="pwd"),
          _approval("commandExecution", "unrelated", command="pwd"))
    cards = _approval_cards(flask_client, handle)
    target = cards["unsent"]["span_id"]
    send = handle._client._send
    attempted = []

    def fail_reply(message):
        if message.get("id") == "unsent" and "result" in message:
            attempted.append(message["result"])
            raise AppServerError("broken pipe")
        return send(message)

    monkeypatch.setattr(handle._client, "_send", fail_reply)
    decision = _decide(flask_client, handle, "allow", target).get_json()
    assert decision["delivered"] is False
    assert decision["request_closed"] is True
    row = list_bridge_messages(handle.trace_id)[0]
    assert (row["id"], row["delivered"], row["delivery_detail"]) == (
        decision["id"], 0, decision["detail"])
    assert set(_approval_cards(flask_client, handle)) == {"unrelated"}
    assert not _decide(flask_client, handle, "allow", target).get_json()["delivered"]
    assert attempted == [{"decision": "accept"}]
    assert _replies(handle, fake_codex) == []
    assert _until(lambda: [span["attributes"]["behavior"] for span in spans
                           if "behavior" in span["attributes"]]) == ["cancelled"]


def _command_item(event, item_id, *, turn_id="turn-1", **fields):
    return _notification(f"item/{event}", turnId=turn_id, item={
        "type": "commandExecution", "id": item_id, **fields,
    })


def _command_delta(item_id, text, *, turn_id="turn-1"):
    return _notification("item/commandExecution/outputDelta", turnId=turn_id,
                         itemId=item_id, delta=text)


def _observed_commands(client, trace_id):
    response = client.get(f"/api/sessions/{trace_id}/map?shallow=1")
    assert response.status_code == 200
    return {(attrs["codex_command_turn_id"], attrs["tool_use_id"]): attrs
            for row in response.get_json()["spans"] if (attrs := row.get("attributes", {}))
            and attrs.get("codex_command")}


def test_codex_concurrent_command_results(flask_client, approval_handle):
    handle = approval_handle
    _emit(handle,
          _command_item("started", "a", command="pwd"),
          _command_item("started", "b", command="pwd"),
          _command_item("completed", "a", status="completed", exitCode=0),
          _command_delta("b", "partial"))

    def snapshot(status):
        rows = _observed_commands(flask_client, handle.trace_id)
        b = rows.get(("turn-1", "b"), {})
        return rows if (b.get("status"), b.get("stdout")) == (status, "partial") else None

    first = _until(lambda: snapshot("inProgress"))
    assert first["turn-1", "a"]["status"] == "completed"
    assert first["turn-1", "b"]["command"] == "pwd"
    _emit(handle, _command_item("completed", "b", status="completed", exitCode=1))
    final = _until(lambda: snapshot("failed"))
    assert final.keys() == first.keys() == {("turn-1", "a"), ("turn-1", "b")}
    assert final["turn-1", "a"] == first["turn-1", "a"]
    assert final["turn-1", "b"]["exitCode"] == 1


@pytest.mark.parametrize("turn_status, expected", [("interrupted", "unknown"),
                                                    ("failed", "unknown"),
                                                    ("completed", "unknown")])
def test_f218_command_status(flask_client, approval_handle, turn_status, expected):
    handle = approval_handle
    _emit(handle,
          _command_item("started", "approved", command="printf abc"),
          _command_item("started", "denied", command="printf def"),
          _command_item("started", "unfinished", command="printf ghi"),
          _approval("commandExecution", "allow", item_id="approved", command="printf abc"),
          _approval("commandExecution", "deny", item_id="denied", command="printf def"),
          _command_delta("approved", "will be replaced"),
          _command_delta("unfinished", "partial"))
    cards = _approval_cards(flask_client, handle)
    assert _decide(flask_client, handle, "allow", cards["allow"]["approval"]["target"]).get_json()["delivered"]
    active = _until(lambda: rows if len(rows := _observed_commands(flask_client, handle.trace_id)) == 3 else None)
    assert active["turn-1", "approved"]["status"] == "inProgress"
    assert active["turn-1", "denied"]["status"] == "inProgress"
    _emit(handle,
          _command_item("completed", "approved", status="failed", aggregatedOutput=""),
          _command_item("completed", "denied", status="declined"),
          _notification("turn/completed", turn={"id": "turn-1", "status": turn_status}),
          _command_item("started", "approved", command="late"),
          _command_item("started", "unfinished", command="late"),
          _command_item("started", "new-late", command="late"),
          _command_delta("approved", "late"),
          _command_delta("unfinished", "late"))

    def result():
        rows = _observed_commands(flask_client, handle.trace_id)
        return rows if rows.get(("turn-1", "unfinished"), {}).get("status") == expected else None

    final = _until(result)
    assert set(final) == {("turn-1", "approved"), ("turn-1", "denied"), ("turn-1", "unfinished")}
    assert (final["turn-1", "approved"]["status"], final["turn-1", "approved"]["stdout"]) == ("failed", "")
    assert final["turn-1", "denied"]["status"] == "declined"
    assert final["turn-1", "unfinished"]["stdout"] == "partial"
    assert all(row["exitCode"] is None for row in final.values())

    _emit(handle, _command_item("completed", "unfinished", status="completed", exitCode=0),
          _command_item("started", "unfinished", turn_id="other", command="printf ghi"))
    corrected = _until(lambda: rows if ("other", "unfinished") in
                       (rows := _observed_commands(flask_client, handle.trace_id)) else None)
    assert corrected["turn-1", "unfinished"]["status"] == "completed"
    assert corrected["turn-1", "unfinished"]["stdout"] == "partial"
    assert corrected["other", "unfinished"]["status"] == "inProgress"
def _skill_options(client, cwd):
    return client.get("/api/agent-runs/skill-options",
                      query_string={"cwd": str(cwd), "provider": "codex"})


def _session_skills(client):
    return client.get(f"/api/sessions/{_THREAD}/bridge-skills")


def _choose(client, name, start=0):
    skill = next(row for row in _session_skills(client).get_json()["skills"] if row["name"] == name)
    return {"name": skill["name"], "id": skill["id"], "start": start}


def test_codex_skill_catalog_scopes(flask_client, fake_codex, tmp_path, handles, monkeypatch):
    from lib.providers.registry import build_provider

    project = tmp_path / "project"
    nested = project / "src"
    nested.mkdir(parents=True)
    (project / ".git").mkdir()
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    _make_skill(project / ".agent/skills", "review")
    nearest = _make_skill(nested / ".agent/skills", "review")
    _make_skill(home / ".agents/skills", "review")
    _make_skill(home / ".agent/skills", "personal", "No frontmatter here.")
    plural = _make_skill(nested / ".agents/skills", "plural")
    _make_skill(nested / ".agent/skills", "plural")
    native = _make_skill(nested / "extensions", "native")
    _make_skill(nested / ".agents/skills", "native")
    disabled = _make_skill(project / ".agents/skills", "disabled")
    _make_skill(project / ".agent/skills", "broken", "---\nname: [\n---\n")
    _make_skill(tmp_path / ".agents/skills", "outside")
    configured = _make_skill(tmp_path / "custom", "configured")
    provider = CodexProvider({"skills_dir": str(configured.parents[1])})
    monkeypatch.setattr("lib.providers.registry.build_provider",
                        lambda name: provider if name == "codex" else build_provider(name))
    monkeypatch.setenv("FAKE_CODEX_SKILLS", json.dumps([
        {"name": "native", "path": str(native), "enabled": True, "scope": "repo",
         "description": "Native description"},
        {"name": "disabled", "path": str(disabled), "enabled": False, "scope": "repo"},
        {"name": "other", "path": str(_make_skill(tmp_path / "bundle", "other")),
         "enabled": True, "scope": "system"},
    ]))
    _launch(handles, nested, prompt="")

    alias = tmp_path / "alias"
    alias.symlink_to(nested, target_is_directory=True)
    arm = _skill_options(flask_client, alias)
    assert arm.status_code == 200, arm.get_json()
    assert arm.get_json()["cwd"] == str(nested.resolve())
    session = _session_skills(flask_client)
    assert session.status_code == 200, session.get_json()
    assert arm.get_json()["skills"] == session.get_json()["skills"]
    rows = {skill["name"]: skill for skill in arm.get_json()["skills"]}
    assert set(rows) == {"configured", "native", "other", "personal", "plural", "review"}
    assert rows["review"]["path"] == str(nearest)
    assert rows["plural"]["path"] == str(plural)
    assert rows["native"]["native"] and rows["native"]["description"] == "Native description"
    assert (rows["personal"]["source"], rows["personal"]["description"]) == ("user", "")
    assert rows["configured"]["source"] == "user"
    assert rows["other"]["source"] == "other"
    assert _skill_options(flask_client, "").status_code == 400
    monkeypatch.setenv("FAKE_CODEX_SKILL_ERROR", "1")
    assert "Could not read" in _skill_options(flask_client, nested).get_json()["error"]


@pytest.mark.parametrize("mode", ["launch", "worktree", "active", "queued", "stale", "local"])
def test_codex_skill_input_with_picture(flask_client, fake_codex, tmp_path, handles,
                                       pause_codex_queue, monkeypatch, native_task, mode):
    if mode in {"launch", "worktree"}:
        name = "demo"
        worktree = None
        if mode == "worktree":
            name = "review"
            _make_skill(tmp_path / ".agent/skills", name)
            for args in (["init", "-b", "main"], ["add", ".agent"],
                         ["-c", "user.name=Test", "-c", "user.email=test@example.com",
                          "commit", "-m", "Project skill"]):
                subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True)
            worktree = {"branch": "review-branch", "base": "main"}
        task_id = native_task(title="codex skill task")
        option = next(row for row in _skill_options(flask_client, tmp_path).get_json()["skills"]
                      if row["name"] == name)
        armed = flask_client.post(f"/api/tasks/{task_id}/arm", json={
            "provider": "codex", "cwd": str(tmp_path), "worktree": worktree,
            "skill": {"name": name, "id": option["id"], "args": "inspect this picture",
                      "path": "/client/supplied/SKILL.md"},
        })
        assert armed.status_code == 200, armed.get_json()
        monkeypatch.setattr(runs, "_launch_images", lambda task: [
            {"media_type": "image/png", "data_b64": _PNG1}])
        view = runs.start_run(task_id)
        if handle := acp_registry.get(view["trace_id"]):
            handles.append(handle)
        items = _until(lambda: _calls(fake_codex, "turn/start"))[0]["input"]
        if mode == "worktree":
            cwd = Path(_calls(fake_codex, "thread/start")[0]["cwd"])
            path = cwd / ".agent/skills/review/SKILL.md"
            assert path != Path(option["path"]) and path.is_file()
            assert str(path) in items[0]["text"]
        else:
            assert items.pop(0) == {"type": "skill", "name": "demo", "path": option["path"]}
        assert "inspect this picture" in items[0]["text"]
        assert items[1:] == _prompt_input("", _PNG1)[1:]
        return

    local_path = _make_skill(tmp_path / ".agent/skills", "local")
    if mode == "active":
        monkeypatch.setenv("FAKE_CODEX_HOLD_TURN", "1")
    if mode == "stale":
        monkeypatch.setenv("FAKE_CODEX_STALE_STEER", "1")
    active = mode in {"active", "stale"}
    handle = _launch(handles, tmp_path, prompt="launch" if active else "")
    if active:
        _until(lambda: handle._active_turn == "turn-1")
    name = "local" if mode == "local" else "demo"
    selection = _choose(flask_client, name, start=8)
    selection["path"] = "/client/supplied/SKILL.md"
    marker = _stage_image(flask_client, _PNG1)
    text = f"please  ${name} inspect {marker}"
    assert _send(flask_client, text, skill=selection)["delivered"]
    pause_codex_queue()

    expected = _prompt_input(text, _PNG1)
    if mode == "local":
        expected[0]["text"] = f"Read and follow the skill in {str(local_path)!r}.\n\n{text}"
    else:
        expected.insert(0, {"type": "skill", "name": name,
                            "path": str((tmp_path / "native/demo/SKILL.md").resolve())})
    if mode == "active":
        assert _calls(fake_codex, "turn/steer")[0]["input"] == expected
    else:
        index = int(mode == "stale")
        assert _until(lambda: _calls(fake_codex, "turn/start")[index:])[0]["input"] == expected
        if mode == "stale":
            assert _calls(fake_codex, "turn/steer")[0]["input"] == expected


def test_codex_skill_selection_validation(flask_client, fake_codex, tmp_path, handles,
                                          pause_codex_queue):
    local = _make_skill(tmp_path / ".agent/skills", "review")
    handle = _launch(handles, tmp_path, prompt="")
    choice = _choose(flask_client, "review")
    marker = _stage_image(flask_client, _PNG1)
    local.unlink()
    _make_skill(tmp_path / ".agents/skills", "review")
    response = _send(flask_client, f"$review {marker}", skill=choice)
    assert not response["delivered"] and "$review" in response["detail"]
    assert handle.queued_prompts() == []
    assert _calls(fake_codex, "turn/start") == []

    choice = _choose(flask_client, "review")
    assert _send(flask_client, f"$review {marker}", skill=choice)["delivered"]
    queued, = handle.queued_prompts()
    revised = f"literal $HOME {marker}"
    result = flask_client.patch(f"/api/agent-runs/{_THREAD}/queue/{queued['id']}",
                                json={"prompt": revised}).get_json()
    assert result["updated"]
    assert handle._queue[0].skill is None
    pause_codex_queue()
    assert _until(lambda: _calls(fake_codex, "turn/start"))[0]["input"] == _prompt_input(revised, _PNG1)
