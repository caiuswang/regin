"""Feature #140 — a provider declares how a task run may be launched.

The vocabulary (`launch` modes, parameter fields) lives in the adapter, so
arm validation, the launch-options answer and doctor read one declaration and
shared code carries no per-provider branch.
"""

from __future__ import annotations

import shutil

import pytest

from lib import doctor
from lib.agent_sdk import client
from lib.providers import registry
from lib.providers.base import AgentProvider
from lib.providers.codebuddy import MODELS as CODEBUDDY_MODELS
from lib.providers.registry import build_provider
from lib.tasks import runs
from lib.tasks.arm import parse_arm
from lib.tasks.capture import CaptureRejected


class _SdkOnlyProvider(AgentProvider):
    """A provider with a launch channel but no parameter fields."""

    provider_id = "sdkonly"
    display_name = "Sdk Only"

    def __init__(self, overrides=None):
        self._overrides = overrides or {}

    def launch_capabilities(self):
        return {"launch_modes": ["sdk"], "fields": {"sdk": []},
                "models": [], "default_model": "", "permission_modes": [],
                "default_permission_mode": "", "binary": "sdkonly",
                "pane_commands": [], "labels": {"sdk": "Sdk"}}


@pytest.fixture
def sdk_only(monkeypatch):
    monkeypatch.setitem(registry._PROVIDER_BUILDERS, "sdkonly",
                        _SdkOnlyProvider)


def test_provider_declares_launch_capabilities():
    claude = build_provider("claude").launch_capabilities()
    assert claude["launch_modes"] == ["sdk", "tmux"]
    assert claude["fields"] == {"sdk": ["model", "permission_mode", "effort"],
                                "tmux": ["model", "permission_mode", "effort"]}
    assert claude["binary"] == "claude"

    kimi = build_provider("kimi").launch_capabilities()
    assert kimi["launch_modes"] == ["sdk", "tmux"]
    assert kimi["fields"] == {"sdk": ["model", "permission_mode", "effort"],
                              "tmux": ["model"]}
    assert kimi["binary"] == "kimi"
    assert kimi["labels"]["sdk"] == "ACP"

    # D308: codebuddy's own model menu and its permission tier — the
    # `--permission-mode` choices and the ACP `session/set_mode` ids are one
    # vocabulary, so it declares the shared `permission_mode` field.
    codebuddy = build_provider("codebuddy").launch_capabilities()
    assert codebuddy["fields"] == {
        "sdk": ["model", "permission_mode", "effort"],
        "tmux": ["model", "permission_mode"]}
    assert [m["id"] for m in codebuddy["models"]] == list(CODEBUDDY_MODELS)
    assert "bypassPermissions" in client.PERMISSION_MODES


@pytest.mark.parametrize("provider_id", ["generic"])
def test_provider_without_channel_declares_nothing(provider_id):
    caps = build_provider(provider_id).launch_capabilities()
    assert caps["launch_modes"] == []
    assert caps["fields"] == {}


@pytest.mark.parametrize("provider_id", ["generic"])
def test_arm_rejects_provider_without_launch_channel(provider_id):
    with pytest.raises(CaptureRejected) as err:
        parse_arm({"provider": provider_id})
    assert err.value.field == "provider"
    assert provider_id in str(err.value)


def test_arm_rejects_launch_mode_provider_does_not_declare(sdk_only):
    with pytest.raises(CaptureRejected) as err:
        parse_arm({"provider": "sdkonly", "launch": "tmux"})
    assert err.value.field == "launch"
    assert "sdkonly" in str(err.value) and "tmux" in str(err.value)


def test_arm_accepts_launch_mode_provider_declares():
    for mode in ("sdk", "tmux"):
        fields = parse_arm({"provider": "kimi", "launch": mode})
        assert fields["params"]["launch"] == mode


def test_arm_drops_and_reports_field_provider_does_not_declare(sdk_only):
    """R5: arm drops an undeclared field and names the drop, rather than
    refusing the arm or losing the value silently."""
    fields = parse_arm({"provider": "sdkonly", "model": "m1",
                        "effort": "high"})
    assert fields["params"]["model"] == ""
    assert fields["params"]["effort"] == ""
    assert fields["dropped"] == ["model", "effort"]


def test_claude_arm_unchanged():
    fields = parse_arm({"model": "opus", "permission_mode": "plan",
                        "effort": "high", "launch": "tmux"})
    params = fields["params"]
    assert params["provider"] == "claude"
    assert (params["model"], params["permission_mode"], params["effort"],
            params["launch"]) == ("opus", "plan", "high", "tmux")
    assert parse_arm({})["params"]["launch"] == "sdk"
    with pytest.raises(CaptureRejected) as err:
        parse_arm({"launch": "carrier-pigeon"})
    assert err.value.field == "launch"
    assert str(err.value) == "unknown launch 'carrier-pigeon'"


def test_codebuddy_arm_takes_a_model_and_a_mode():
    """D308: both are offered for codebuddy, and both survive arm — the mode
    in the CLI's own vocabulary, so a tier it has no word for is refused."""
    params = parse_arm({"provider": "codebuddy", "model": "hy3",
                        "permission_mode": "plan"})["params"]
    assert (params["model"], params["permission_mode"]) == ("hy3", "plan")
    with pytest.raises(CaptureRejected) as err:
        parse_arm({"provider": "codebuddy", "permission_mode": "yolo"})
    assert err.value.field == "permission_mode"


def test_channel_launcher_refuses_provider_without_channel():
    with pytest.raises(runs.RunRefused):
        runs._channel_launcher("generic")


def test_launch_options_lists_providers_with_availability(flask_client,
                                                          monkeypatch):
    monkeypatch.setattr(
        shutil, "which",
        lambda name, *a, **k: "/bin/kimi" if name == "kimi" else None)

    body = flask_client.get("/api/agent-runs/launch-options").get_json()

    rows = {row["id"]: row for row in body["providers"]}
    assert set(rows) == {"claude", "kimi", "codebuddy", "codex", "agy"}
    assert rows["agy"]["available"] is False
    assert rows["agy"]["launch_modes"] == ["sdk"]
    assert rows["agy"]["labels"] == {"sdk": "ACP"}
    assert rows["agy"]["binary"] == "agy"
    assert rows["codex"]["available"] is False
    assert rows["codebuddy"]["available"] is False
    assert rows["codebuddy"]["fields"]["tmux"] == ["model", "permission_mode"]
    assert [m["id"] for m in rows["codebuddy"]["models"]] == \
        list(CODEBUDDY_MODELS)
    kimi = rows["kimi"]
    assert (kimi["display_name"], kimi["binary"], kimi["available"]) == \
        ("Kimi Code", "kimi", True)
    assert kimi["launch_modes"] == ["sdk", "tmux"]
    assert kimi["labels"] == {"sdk": "ACP", "tmux": "tmux"}
    assert kimi["permission_modes"] == ["yolo", "auto", "plan", "default"]
    assert kimi["default_permission_mode"] == "yolo"
    assert rows["claude"]["available"] is False
    assert rows["claude"]["launch_modes"] == ["sdk", "tmux"]
    assert rows["claude"]["binary"] == "claude"
    assert [m["id"] for m in rows["claude"]["models"]] == \
        list(client.MODEL_CHOICES)
    assert rows["claude"]["models"][0]["efforts"] == \
        list(client.EFFORT_LEVELS)


def test_doctor_reports_task_launch_providers(monkeypatch):
    monkeypatch.setattr(
        doctor, "_which",
        lambda name: "/bin/kimi" if name == "kimi" else None)
    monkeypatch.setattr(doctor, "_version", lambda cmd: " ".join(cmd) + " 9.9")

    items = {i["id"]: i for i in doctor._task_launch_provider_items()}

    assert set(items) == {"launch_claude", "launch_kimi", "launch_codebuddy",
                          "launch_codex", "launch_agy"}
    assert items["launch_codebuddy"]["present"] is False
    assert items["launch_kimi"]["present"] is True
    assert items["launch_kimi"]["version"] == "kimi --version 9.9"
    assert items["launch_claude"]["present"] is False
    assert items["launch_claude"]["optional"] is True
    groups = {g["name"] for g in doctor.run_checks()["groups"]}
    assert "Task launch providers" in groups
