"""F206 S3 — each provider's launch options come from its own files, and the
launch routes hold a request to exactly that vocabulary (R5, I5–I7)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from lib.agent_acp.client import AcpClient
from lib.agent_sdk import supervisor
from lib.providers import kimi as kimi_mod
from lib.providers import launch_caps, registry
from lib.providers.codex import CodexProvider
from lib.providers.registry import build_provider
from lib.settings import settings
from lib.tasks.arm import parse_arm
from lib.tasks.capture import CaptureRejected

FAKE = str(Path(__file__).resolve().parents[1] / "agent_acp"
           / "fake_acp_server.py")

KIMI_CONFIG = '''
default_model = "kimi-code/kimi-for-coding-highspeed"

[models."kimi-code/k3"]
provider = "managed:kimi-code"
model = "k3"
display_name = "K3"
support_efforts = [ "low", "high", "max" ]
default_effort = "high"

[models."kimi-code/kimi-for-coding-highspeed"]
provider = "managed:kimi-code"
model = "kimi-for-coding-highspeed"
display_name = "K2.7 Code Highspeed"
'''


@pytest.fixture
def kimi_config(tmp_path, monkeypatch):
    path = tmp_path / "config.toml"
    path.write_text(KIMI_CONFIG, encoding="utf-8")
    monkeypatch.setattr(kimi_mod, "_KIMI_CONFIG", path)
    return path


@pytest.fixture
def codex_cache(tmp_path, monkeypatch):
    path = tmp_path / "models_cache.json"
    path.write_text(json.dumps({"models": [{
        "slug": "gpt-6.1-sol", "display_name": "GPT-6.1-Sol",
        "visibility": "list", "default_reasoning_level": "low",
        "supported_reasoning_levels": [
            {"effort": e} for e in ("low", "medium", "high", "ultra")]}]}))
    real = registry._provider_overrides
    monkeypatch.setattr(
        registry, "_provider_overrides",
        lambda pid: {"models_cache_path": str(path)} if pid == "codex"
        else real(pid))
    return path


@pytest.fixture
def launched(monkeypatch):
    """Every channel launch the route hands off, kept instead of run."""
    calls: list[dict] = []

    def _launch_channel(runner, prompt, **kwargs):
        calls.append(kwargs)
        return "t-channel"

    monkeypatch.setattr(supervisor, "launch_channel", _launch_channel)
    monkeypatch.setattr(settings.agent_sdk, "enabled", True)
    for cls in (CodexProvider, kimi_mod.KimiProvider):
        monkeypatch.setattr(cls, "prepare_workspace", lambda self, cwd: None)
    return calls


def _row(flask_client, pid):
    rows = flask_client.get("/api/agent-runs/launch-options").get_json()
    return next(r for r in rows["providers"] if r["id"] == pid)


def test_kimi_launch_capabilities_from_config_toml(flask_client, kimi_config):
    kimi = _row(flask_client, "kimi")

    assert {m["id"]: m["efforts"] for m in kimi["models"]} == {
        "kimi-code/k3": ["low", "high", "max"],
        "kimi-code/kimi-for-coding-highspeed": []}
    k3 = next(m for m in kimi["models"] if m["id"] == "kimi-code/k3")
    assert (k3["label"], k3["default_effort"]) == ("K3", "high")
    assert kimi["default_model"] == "kimi-code/kimi-for-coding-highspeed"
    assert {"effort", "permission_mode"} <= set(kimi["fields"]["sdk"])
    assert kimi["fields"]["tmux"] == ["model"]


def test_kimi_launch_capabilities_without_config_offer_nothing():
    caps = build_provider("kimi").launch_capabilities()
    assert caps["models"] == [] and caps["default_model"] == ""


def test_codex_effort_ultra_accepted(flask_client, codex_cache, launched):
    res = flask_client.post("/api/agent-runs", json={
        "provider": "codex", "model": "gpt-6.1-sol", "effort": "ultra",
        "prompt": "go"})

    body = res.get_json()
    assert res.status_code == 200, body
    assert "effort" not in body.get("error", "")
    assert body["launched"] is True
    assert parse_arm({"provider": "codex", "model": "gpt-6.1-sol",
                      "effort": "ultra"})["params"]["effort"] == "ultra"


def test_live_channel_launch_passes_effort(flask_client, codex_cache,
                                          monkeypatch):
    """Through the real `supervisor.launch_channel`: the route used to drop
    `effort` before the channel launcher ever saw it."""
    received: list[dict] = []

    class _Handle:
        trace_id = "t-codex"

        def add_close_callback(self, callback):
            pass

    def _runner(prompt, **kwargs):
        received.append(kwargs)
        return _Handle()

    monkeypatch.setattr(settings.agent_sdk, "enabled", True)
    monkeypatch.setattr(CodexProvider, "prepare_workspace",
                        lambda self, cwd: None)
    monkeypatch.setattr(CodexProvider, "channel_launcher",
                        lambda self: _runner)
    monkeypatch.setattr(supervisor.registry, "hand_over_reservation",
                        lambda *a: None)

    res = flask_client.post("/api/agent-runs", json={
        "kind": "sdk", "provider": "codex", "model": "gpt-6.1-sol",
        "effort": "high", "prompt": "go"})

    assert res.get_json()["launched"] is True, res.get_json()
    assert received[0]["effort"] == "high"


def test_kimi_effort_outside_model_set_400(flask_client, kimi_config,
                                           launched):
    res = flask_client.post("/api/agent-runs", json={
        "provider": "kimi", "model": "kimi-code/kimi-for-coding-highspeed",
        "effort": "max", "prompt": "go"})

    assert res.status_code == 400
    error = res.get_json()["error"]
    assert "kimi-code/kimi-for-coding-highspeed" in error
    assert "its efforts: none" in error
    assert launched == []


def test_kimi_effort_inside_model_set_launches(flask_client, kimi_config,
                                               launched):
    res = flask_client.post("/api/agent-runs", json={
        "provider": "kimi", "model": "kimi-code/k3", "effort": "max",
        "prompt": "go"})

    assert res.status_code == 200, res.get_json()
    assert len(launched) == 1


def test_custom_model_effort_held_to_the_union(kimi_config):
    """A model the provider does not list may take any effort some listed
    model takes; the agent is the final word on it."""
    caps = build_provider("kimi").launch_capabilities()
    assert launch_caps.effort_refusal(caps, "kimi-code/other", "low") == ""
    assert "unknown effort" in launch_caps.effort_refusal(
        caps, "kimi-code/other", "xhigh")


def test_no_model_is_held_to_the_default_models_efforts(kimi_config):
    """The sheet reads an unset model as the default one; so does the
    server, or the two would disagree on what is offered."""
    caps = build_provider("kimi").launch_capabilities()
    assert "its efforts: none" in launch_caps.effort_refusal(caps, "", "max")
    with pytest.raises(CaptureRejected):
        parse_arm({"provider": "kimi", "effort": "max"})


def test_arm_refuses_effort_outside_model_set(kimi_config):
    with pytest.raises(CaptureRejected) as err:
        parse_arm({"provider": "kimi",
                   "model": "kimi-code/kimi-for-coding-highspeed",
                   "effort": "max"})
    assert err.value.field == "effort"


def test_claude_effort_still_validated(flask_client, launched, monkeypatch):
    monkeypatch.setattr(supervisor, "launch", lambda prompt, **kw: "sdk-x")
    res = flask_client.post("/api/agent-runs",
                            json={"prompt": "hi", "effort": "ultra"})
    assert res.status_code == 400
    assert "effort" in res.get_json()["error"]


CODEBUDDY_SESSION = {
    "configOptions": [
        {"type": "select", "id": "model", "category": "model",
         "currentValue": "hy3",
         "options": [{"value": "hy3", "name": "Hy3"},
                     {"value": "glm-5.3", "name": "GLM-5.3"}]},
        {"type": "select", "id": "thought_level", "category": "thought_level",
         "currentValue": "enabled",
         "options": [{"value": "high", "name": "High"},
                     {"value": "enabled", "name": "On (default)"}]}],
    "models": {"currentModelId": "hy3", "availableModels": [
        {"modelId": "hy3", "name": "Hy3", "_meta": {"effortOptions": [
            {"value": "low", "name": "Low"},
            {"value": "xhigh", "name": "X-High"}]}},
        {"modelId": "glm-5.3", "name": "GLM-5.3", "_meta": {}}]},
}


def test_acp_session_open_writes_options_cache(tmp_path):
    provider = build_provider("codebuddy")
    client = AcpClient(cmd=[sys.executable, FAKE], provider=provider, env={
        "FAKE_ACP_SESSION_EXTRA": json.dumps(CODEBUDDY_SESSION)})
    client.connect()
    try:
        client.initialize()
        client.session_new(str(tmp_path))
    finally:
        client.close()

    cached = json.loads(launch_caps.acp_options_path("codebuddy").read_text())
    assert cached["configOptions"] == CODEBUDDY_SESSION["configOptions"]
    assert cached["models"] == CODEBUDDY_SESSION["models"]
    models = build_provider("codebuddy").launch_capabilities()["models"]
    assert {m["id"]: m["efforts"] for m in models} == {
        "hy3": ["low", "xhigh"], "glm-5.3": []}


def test_acp_session_with_no_options_leaves_no_cache(tmp_path):
    client = AcpClient(cmd=[sys.executable, FAKE],
                       provider=build_provider("codebuddy"))
    client.connect()
    try:
        client.initialize()
        client.session_new(str(tmp_path))
    finally:
        client.close()

    assert not launch_caps.acp_options_path("codebuddy").exists()
    from lib.providers.codebuddy import MODELS
    assert [m["id"] for m in build_provider("codebuddy")
            .launch_capabilities()["models"]] == list(MODELS)


def test_launch_capabilities_never_spawn_an_agent(monkeypatch):
    """I7: file and cache reads only."""
    import subprocess

    def _refuse(*a, **k):
        raise AssertionError("launch_capabilities spawned a process")

    monkeypatch.setattr(subprocess, "Popen", _refuse)
    for pid in registry.list_provider_ids():
        build_provider(pid).launch_capabilities()


def test_agy_effort_validation_enforces_per_model_efforts(flask_client, launched):
    launch_caps.write_acp_options(
        "agy",
        {
            "configOptions": [
                {
                    "id": "model",
                    "category": "model",
                    "type": "select",
                    "currentValue": "gemini-4-neon",
                    "options": [
                        {"value": "gemini-4-neon", "name": "Gemini Neon"},
                        {
                            "value": "gemini-pro-orchestrator-neon",
                            "name": "Orchestrator (Neon)",
                        },
                        {
                            "value": "gemini-pro-orchestrator",
                            "name": "Orchestrator (Carbon)",
                        },
                        {"value": "claude-opus-5-5", "name": "Claude Opus 5.5"},
                    ],
                },
                {
                    "id": "thought_level",
                    "category": "thought_level",
                    "type": "select",
                    "currentValue": "high",
                    "options": [
                        {"value": "low", "name": "Low"},
                        {"value": "medium", "name": "Medium"},
                        {"value": "high", "name": "High"},
                        {"value": "xhigh", "name": "Extra"},
                    ],
                },
            ],
            "models": {
                "currentModelId": "gemini-4-neon-high",
                "availableModels": [
                    {"modelId": "gemini-4-neon-high"},
                    {"modelId": "gemini-4-neon-xhigh"},
                    {"modelId": "gemini-4-neon-medium"},
                    {"modelId": "gemini-4-neon-low"},
                    {"modelId": "gemini-pro-orchestrator-neon"},
                    {"modelId": "gemini-pro-orchestrator"},
                    {"modelId": "claude-opus-5-5-low"},
                    {"modelId": "claude-opus-5-5-medium"},
                    {"modelId": "claude-opus-5-5-high"},
                ],
            },
        },
    )

    agy = _row(flask_client, "agy")
    efforts = {m["id"]: m["efforts"] for m in agy["models"]}
    assert efforts == {
        "gemini-4-neon": ["low", "medium", "high", "xhigh"],
        "gemini-pro-orchestrator-neon": [],
        "gemini-pro-orchestrator": [],
        "claude-opus-5-5": ["low", "medium", "high"],
    }

    with pytest.raises(CaptureRejected) as err:
        parse_arm(
            {
                "provider": "agy",
                "model": "gemini-pro-orchestrator-neon",
                "effort": "low",
            }
        )
    assert err.value.field == "effort"
    assert "its efforts: none" in str(err.value)

    assert (
        parse_arm(
            {
                "provider": "agy",
                "model": "gemini-pro-orchestrator-neon",
                "effort": "",
            }
        )["params"]["effort"]
        == ""
    )

    with pytest.raises(CaptureRejected) as err:
        parse_arm(
            {
                "provider": "agy",
                "model": "claude-opus-5-5",
                "effort": "xhigh",
            }
        )
    assert err.value.field == "effort"

    assert (
        parse_arm(
            {
                "provider": "agy",
                "model": "claude-opus-5-5",
                "effort": "high",
            }
        )["params"]["effort"]
        == "high"
    )
    assert (
        parse_arm(
            {
                "provider": "agy",
                "model": "gemini-4-neon",
                "effort": "xhigh",
            }
        )["params"]["effort"]
        == "xhigh"
    )

    res = flask_client.post(
        "/api/agent-runs",
        json={
            "provider": "agy",
            "model": "gemini-pro-orchestrator-neon",
            "effort": "low",
            "prompt": "go",
        },
    )
    assert res.status_code == 400
    assert "its efforts: none" in res.get_json()["error"]
    assert launched == []
