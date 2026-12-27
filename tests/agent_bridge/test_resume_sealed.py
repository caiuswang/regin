"""D345 — a task run its report sealed can still be continued: resuming its
session lifts the seal, so the continuation takes sends instead of refusing
them, and a tmux `Stop` no longer ends it as the reported attempt."""

from __future__ import annotations

import pytest

from lib.agent_bridge import delivery
from lib.settings import settings
from lib.tasks import message_gate, run_ending
from tests.tasks.test_finish_pending_messages import (  # noqa: F401 — fixtures
    _finish, _params, _send, loop, runners, typed)
from tests.tasks.test_tmux_launch import (  # noqa: F401 — fixtures
    _armed, _attempt, _run, no_sdk, tmux)
from web.blueprints import agent_runs


@pytest.fixture
def resumes(monkeypatch):
    launched = []

    def _launch(prompt, **kwargs):
        launched.append({"prompt": prompt, **kwargs})
        return kwargs.get("trace_id") or kwargs["resume"]

    monkeypatch.setattr(settings.agent_sdk, "enabled", True)
    monkeypatch.setattr(agent_runs.supervisor, "launch", _launch)
    monkeypatch.setattr(delivery, "session_is_live", lambda _sid: False)
    return launched


def _sealed_tmux_run(client):
    run = _run(client, _armed(client, launch="tmux", one_shot=True))
    assert _finish(client, run["id"]).status_code == 200
    assert _params(run["id"]).get(run_ending.END_REQUESTED)
    return run


def test_a_refused_send_names_the_session_to_resume(flask_client, tmux,
                                                    typed):
    run = _sealed_tmux_run(flask_client)

    sent = _send(flask_client, run["trace_id"], "继续刚才的会话")

    assert sent["reason"] == "run_sealed"
    assert sent["resume"]["session_id"] == run["trace_id"]


def test_resuming_a_sealed_run_lets_the_next_send_through(
        flask_client, tmux, typed, resumes):
    run = _sealed_tmux_run(flask_client)

    resp = flask_client.post("/api/agent-runs", json={
        "resume": run["trace_id"], "prompt": "继续刚才的会话"})

    assert resp.get_json()["launched"] is True, resp.get_json()
    assert resumes[0]["prompt"] == "继续刚才的会话"
    assert not _params(run["id"]).get(run_ending.END_REQUESTED)
    assert _attempt(run["id"]).status == "done", "the report stays settled"
    assert run_ending.end_reported_tmux(run["trace_id"]) is False

    sent = _send(flask_client, run["trace_id"], "再补一句")

    assert sent["delivered"] is True and "reason" not in sent
    assert typed == ["再补一句"]


def test_a_refused_resume_of_a_live_session_keeps_the_seal(
        flask_client, tmux, typed, resumes, monkeypatch):
    run = _sealed_tmux_run(flask_client)
    monkeypatch.setattr(delivery, "session_is_live", lambda _sid: True)

    resp = flask_client.post("/api/agent-runs",
                             json={"resume": run["trace_id"], "prompt": "x"})

    assert resp.status_code == 400
    assert _params(run["id"]).get(run_ending.END_REQUESTED)


def test_release_ignores_unsealed_and_unknown_ids(flask_client, tmux):
    run = _run(flask_client, _armed(flask_client, launch="tmux",
                                    one_shot=True))

    assert message_gate.release_for_resume([run["trace_id"], "nope", ""]) == []


# ── D475: resuming a sealed run whose channel/SDK session is still closing ──

def _until(predicate, what, timeout=15.0):
    import time

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(0.03)
    pytest.fail(f"timed out waiting for {what}")


def _acp_requests(record, method: str) -> list[dict]:
    import json

    if not record.exists():
        return []
    rows = [json.loads(line) for line in record.read_text().splitlines()]
    return [r for r in rows if r.get("method") == method]


@pytest.fixture
def agy_channel(monkeypatch, tmp_path):
    import sys
    from pathlib import Path
    from lib.agent_acp import registry as acp_registry
    from lib.agent_acp.launcher import launch_run
    from lib.providers.agy import AgyProvider

    fake = str(Path(__file__).parents[1] / "agent_acp" / "fake_acp_server.py")
    record = tmp_path / "acp.jsonl"
    knobs = {"FAKE_ACP_RESUME": "1", "FAKE_ACP_STALL": "3.0"}

    def _runner(prompt, **kwargs):
        env = {**(kwargs.pop("env", None) or {}),
               "FAKE_ACP_RECORD": str(record), **knobs}
        return launch_run(prompt, cmd=[sys.executable, fake], env=env,
                          provider=AgyProvider(), **kwargs)

    monkeypatch.setattr(settings.agent_sdk, "enabled", True)
    monkeypatch.setattr(AgyProvider, "channel_launcher", lambda self: _runner)
    monkeypatch.setattr(AgyProvider, "validate_resume_workspace",
                        lambda self, _sid, _cwd: None)
    yield record, knobs
    for handle in list(acp_registry._handles.values()):
        handle.close()
    acp_registry._retired.clear()


def _start_agy_task(client, *, one_shot=True):
    from lib.agent_acp import registry as acp_registry

    tid = _armed(client, "agy task", provider="agy", one_shot=one_shot)
    run = _run(client, tid)
    handle = acp_registry.get(run["trace_id"])
    assert handle is not None
    _until(lambda: handle.turn_in_flight, "launch turn in flight")
    return run, handle


def test_resuming_sealed_closing_acp_session_stops_old_and_reopens(
        flask_client, agy_channel, tmp_path):
    from lib.agent_acp import registry as acp_registry

    record, knobs = agy_channel
    run, old_handle = _start_agy_task(flask_client, one_shot=True)
    trace_id = run["trace_id"]

    # Agent finishes while the closing turn is still stalled in flight.
    assert _finish(flask_client, run["id"]).status_code == 200
    assert old_handle.is_closing_sealed is True
    assert acp_registry.is_owned(trace_id) is True

    # Sending during the closing window returns run_sealed with resume target.
    sent = _send(flask_client, trace_id, "continue")
    assert sent["reason"] == "run_sealed"
    assert sent["resume"]["session_id"] == trace_id

    # Clicking "Resume session & send" stops the closing handle and resumes.
    knobs["FAKE_ACP_STALL"] = "0"
    resp = flask_client.post("/api/agent-runs", json={
        "resume": trace_id, "cwd": str(tmp_path), "prompt": "continue"})
    body = resp.get_json()
    assert resp.status_code == 200 and body["launched"] is True, body
    assert body["trace_id"] == trace_id
    assert old_handle.is_closed is True
    new_handle = acp_registry.get(trace_id)
    assert new_handle is not None and new_handle is not old_handle
    assert not _params(run["id"]).get(run_ending.END_REQUESTED)

    # Settled agent report is untouched by stopping the closing handle.
    attempt = _attempt(run["id"])
    assert attempt.status == "done"
    assert attempt.settled_by == "agent"

    # The resumed session opened with session/resume and received "continue".
    resumes = _acp_requests(record, "session/resume")
    assert [r["params"]["sessionId"] for r in resumes] == [trace_id]
    _until(lambda: any(
        r["params"]["prompt"] == [{"type": "text", "text": "continue"}]
        for r in _acp_requests(record, "session/prompt")
    ), "resumed prompt turn")

    # Follow-up sends on the resumed session deliver instead of refusing.
    followup = _send(flask_client, trace_id, "next step")
    assert followup["delivered"] is True and "reason" not in followup


def test_unsealed_live_acp_session_is_still_refused_on_resume(
        flask_client, agy_channel):
    from lib.agent_acp import registry as acp_registry

    _record, _knobs = agy_channel
    run, handle = _start_agy_task(flask_client, one_shot=False)
    trace_id = run["trace_id"]

    resp = flask_client.post("/api/agent-runs", json={
        "resume": trace_id, "prompt": "continue"})

    assert resp.status_code == 400
    assert "still live" in resp.get_json()["error"]
    assert handle.is_closed is False
    assert acp_registry.is_owned(trace_id) is True


def test_sealed_only_acp_session_before_end_after_turn_is_still_refused(
        flask_client, agy_channel):
    from lib.agent_acp import registry as acp_registry

    _record, _knobs = agy_channel
    run, handle = _start_agy_task(flask_client, one_shot=True)
    trace_id = run["trace_id"]
    assert handle.seal_if_idle() == []
    assert handle.sealed is True
    assert handle.is_closing_sealed is False

    resp = flask_client.post("/api/agent-runs", json={
        "resume": trace_id, "prompt": "continue"})

    assert resp.status_code == 400
    assert "still live" in resp.get_json()["error"]
    assert handle.is_closed is False
    assert acp_registry.is_owned(trace_id) is True


def test_invalid_resume_does_not_stop_closing_sealed_acp_session(
        flask_client, agy_channel):
    from lib.agent_acp import registry as acp_registry

    _record, _knobs = agy_channel
    run, handle = _start_agy_task(flask_client, one_shot=True)
    trace_id = run["trace_id"]
    assert _finish(flask_client, run["id"]).status_code == 200
    assert handle.is_closing_sealed is True

    resp = flask_client.post("/api/agent-runs", json={
        "resume": trace_id, "one_shot": True, "prompt": ""})

    assert resp.status_code == 400
    assert handle.is_closed is False
    assert acp_registry.is_owned(trace_id) is True
    assert _params(run["id"]).get(run_ending.END_REQUESTED) is True


def test_resuming_sealed_closing_sdk_run_stops_runner_and_launches(
        flask_client, no_sdk, runners, resumes):
    import threading
    from lib.agent_sdk import registry as sdk_registry, store as sdk_store

    run = _run(flask_client, _armed(flask_client, one_shot=True))
    trace_id = run["trace_id"]
    child_id = "11111111-2222-3333-4444-555555555555"
    sdk_store.upsert_run(trace_id, status="running")
    sdk_store.set_cli_session(trace_id, child_id)
    runner = runners(trace_id)
    stopped = threading.Event()
    stop_calls = []

    async def _request_stop():
        stop_calls.append(True)
        sdk_registry.unregister_run(trace_id)
        stopped.set()

    runner.request_stop = _request_stop
    runner.wait_stopped = lambda timeout=15.0: stopped.wait(timeout)

    assert _finish(flask_client, run["id"]).status_code == 200
    assert sdk_registry.is_closing_sealed(trace_id) is True

    resp = flask_client.post("/api/agent-runs", json={
        "resume": child_id, "prompt": "continue"})

    assert resp.status_code == 200 and resp.get_json()["launched"] is True
    assert stop_calls == [True]
    assert not sdk_registry.is_sdk_owned(trace_id)
    assert not _params(run["id"]).get(run_ending.END_REQUESTED)
    assert resumes[0]["resume"] == child_id
    assert resumes[0]["trace_id"] == trace_id
    assert resumes[0]["prompt"] == "continue"


def test_unsealed_live_sdk_run_is_still_refused_on_resume(
        flask_client, no_sdk, runners, resumes):
    from lib.agent_sdk import registry as sdk_registry, store as sdk_store

    run = _run(flask_client, _armed(flask_client, one_shot=False))
    trace_id = run["trace_id"]
    child_id = "22222222-2222-3333-4444-555555555555"
    sdk_store.upsert_run(trace_id, status="running")
    sdk_store.set_cli_session(trace_id, child_id)
    runner = runners(trace_id)
    stop_calls = []

    async def _request_stop():
        stop_calls.append(True)

    runner.request_stop = _request_stop

    resp = flask_client.post("/api/agent-runs", json={
        "resume": child_id, "prompt": "continue"})

    assert resp.status_code == 400
    assert "still live" in resp.get_json()["error"]
    assert stop_calls == []
    assert sdk_registry.is_sdk_owned(trace_id) is True


def test_stop_closing_sdk_guards_missing_closed_and_stopped_loops(
        flask_client, no_sdk, runners):
    import asyncio
    from lib.agent_sdk import registry as sdk_registry

    for kind in ("none", "closed", "stopped"):
        run = _run(flask_client, _armed(flask_client, f"loop {kind}",
                                        one_shot=True))
        trace_id = run["trace_id"]
        runner = runners(trace_id)
        assert _finish(flask_client, run["id"]).status_code == 200
        if kind == "none":
            runner.loop = None
        else:
            loop = asyncio.new_event_loop()
            if kind == "closed":
                loop.close()
            runner.loop = loop

        try:
            stopped, detail = sdk_registry.stop_closing_sealed(
                trace_id, timeout=5.0)
            assert stopped is False
            assert "still closing" in detail
        finally:
            if kind == "stopped":
                runner.loop.close()


def test_real_agent_runner_stop_closing_sealed_and_wait_stopped(
        flask_client, loop):
    import asyncio
    from lib.agent_sdk import registry as sdk_registry, store as sdk_store
    from lib.agent_sdk.runner import AgentRunner

    # 1. Real AgentRunner driven on a live loop: seal + close -> stop_closing_sealed
    trace_id = "sdk-real-close-1"
    runner = AgentRunner(trace_id)
    runner.loop = loop
    disconnected = []

    class _FakeClient:
        async def interrupt(self):
            await runner.stop(detail="stopped")

        async def disconnect(self):
            disconnected.append(True)

    runner._client = _FakeClient()
    sdk_store.upsert_run(trace_id, status="running")
    sdk_registry.register_run(trace_id, runner)
    assert runner.seal_if_idle() == []
    runner.close("completed")
    assert runner.is_closing_sealed is True
    assert sdk_registry.is_closing_sealed(trace_id) is True

    stopped, detail = sdk_registry.stop_closing_sealed(trace_id, timeout=5.0)
    assert (stopped, detail) == (True, "stopped")
    assert disconnected == [True]
    assert not sdk_registry.is_sdk_owned(trace_id)
    assert runner.wait_stopped(timeout=0.1) is True
    assert sdk_store.get_run(trace_id)["status"] == "exited"

    # 2. _client is None still sets _stopped_event
    r_none = AgentRunner("sdk-real-close-none")
    sdk_store.upsert_run("sdk-real-close-none", status="running")
    asyncio.run_coroutine_threadsafe(r_none.stop(), loop).result(timeout=5.0)
    assert r_none.wait_stopped(timeout=0.1) is True

    # 3. disconnect() raising still sets _stopped_event
    r_err = AgentRunner("sdk-real-close-err")

    class _BoomClient:
        async def disconnect(self):
            raise RuntimeError("disconnect boom")

    r_err._client = _BoomClient()
    sdk_store.upsert_run("sdk-real-close-err", status="running")
    with pytest.raises(RuntimeError, match="disconnect boom"):
        asyncio.run_coroutine_threadsafe(r_err.stop(), loop).result(timeout=5.0)
    assert r_err.wait_stopped(timeout=0.1) is True
