"""F206 S4 — R6: an ACP session is opened with the armed mode, then the model,
then the effort, each on the option the agent itself offers."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from lib.agent_acp import registry as acp_registry
from lib.agent_acp.launcher import LaunchRefused, launch_run

FAKE = str(Path(__file__).parent / "fake_acp_server.py")
WAIT = 20


def _model_option(current="kimi-code/kimi-for-coding-highspeed"):
    return {"type": "select", "id": "model", "category": "model",
            "currentValue": current,
            "options": [{"value": "kimi-code/k3", "name": "K3"},
                        {"value": "kimi-code/kimi-for-coding-highspeed",
                         "name": "Highspeed"}]}


def _thought(values, current="on"):
    return {"type": "select", "id": "thought_level",
            "category": "thought_level", "currentValue": current,
            "options": [{"value": v, "name": v} for v in values]}


# The highspeed model offers only "on"; k3 offers low/high/max — the effort
# step must read the set the model change returned, not the opening one.
SESSION = {"configOptions": [_model_option(), _thought(["on"])]}
BY_MODEL = {"kimi-code/k3": [_model_option("kimi-code/k3"),
                             _thought(["low", "high", "max"], "high")]}


@pytest.fixture(autouse=True)
def _close_live_runs():
    yield
    for handle in list(acp_registry._handles.values()):
        handle.close()


@pytest.fixture
def record(tmp_db, tmp_path) -> Path:
    return tmp_path / "acp-requests.jsonl"


def _requests(record: Path) -> list[dict]:
    if not record.exists():
        return []
    return [json.loads(line) for line in record.read_text().splitlines()]


def _methods(record: Path) -> list[str]:
    return [r["method"] for r in _requests(record) if "method" in r]


def _launch(record, session=SESSION, **kwargs):
    env = {"FAKE_ACP_RECORD": str(record),
           "FAKE_ACP_SESSION_EXTRA": json.dumps(session),
           "FAKE_ACP_OPTIONS_BY_MODEL": json.dumps(BY_MODEL)}
    return launch_run("go", cmd=[sys.executable, FAKE], env=env, **kwargs)


def _config_calls(record: Path) -> list[dict]:
    return [r["params"] for r in _requests(record)
            if r.get("method") == "session/set_config_option"]


def test_acp_open_sets_thought_level_option(record):
    handle = _launch(record, model="kimi-code/k3", effort="low")

    calls = _config_calls(record)
    assert [(c["configId"], c["value"]) for c in calls] == [
        ("model", "kimi-code/k3"), ("thought_level", "low")]
    assert all(c["sessionId"] == handle.trace_id for c in calls)
    assert "session/set_model" not in _methods(record)
    assert handle.settings_snapshot()["effort"] == "low"


def test_acp_effort_refused_raises_launch_refused(record):
    with pytest.raises(LaunchRefused, match=r"offers on\b"):
        _launch(record, effort="low")

    assert [c["configId"] for c in _config_calls(record)] == []
    assert "session/prompt" not in _methods(record)


def test_acp_effort_without_thought_level_option_refused(record):
    with pytest.raises(LaunchRefused, match="no thought_level option"):
        _launch(record, session={}, effort="low")


def test_acp_no_effort_sends_no_config_option(record):
    _launch(record, session={})

    assert "session/set_config_option" not in _methods(record)


def test_acp_model_without_config_option_uses_set_model(record):
    _launch(record, session={}, model="kimi-k2")

    assert "session/set_model" in _methods(record)
    assert "session/set_config_option" not in _methods(record)


def test_acp_effort_is_a_live_setting(record):
    from lib.agent_sdk import registry

    handle = _launch(record, model="kimi-code/k3")
    assert "effort" in handle.LIVE_SETTINGS

    applied, _detail = registry.apply_setting(handle.trace_id, "effort", "max")

    assert applied is True
    assert _config_calls(record)[-1]["value"] == "max"
    assert handle.settings_snapshot()["effort"] == "max"
    refused, detail = registry.apply_setting(handle.trace_id, "effort", "on")
    assert refused is False and handle.settings_snapshot()["effort"] == "max"


def test_arm_kimi_permission_mode_plan(tmp_db, record, tmp_path, monkeypatch):
    from lib.orm import SessionLocal
    from lib.orm.models.tasks import AgentTask, TASK_STATUS_ARMED
    from lib.tasks import runs
    from lib.tasks.arm import parse_arm

    def _runner(prompt, **kwargs):
        env = {**(kwargs.pop("env") or {}), "FAKE_ACP_RECORD": str(record)}
        return launch_run(prompt, cmd=[sys.executable, FAKE], env=env,
                          **kwargs)

    monkeypatch.setattr(runs, "_channel_launcher", lambda _pid: _runner)
    monkeypatch.setattr(runs, "_launch_images", lambda _task: [])
    with SessionLocal() as session:
        task = AgentTask(title="kimi plan", status=TASK_STATUS_ARMED,
                         source="test")
        session.add(task)
        session.commit()
        session.refresh(task)
        task_id = task.id
    armed = parse_arm({"provider": "kimi", "permission_mode": "plan",
                       "cwd": str(tmp_path)})["params"]
    assert armed["permission_mode"] == "plan"
    runs.arm(task_id, params=armed, autorun=0)

    runs.start_run(task_id)

    modes = [r["params"]["modeId"] for r in _requests(record)
             if r.get("method") == "session/set_mode"]
    assert modes == ["plan"]
