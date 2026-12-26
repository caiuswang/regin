"""Session configuration capabilities (`lib/agent_sdk/session_config.py`).

The capability of each field must be the channel's, not the launch form's: a
live setter only where the channel has a control request that answers, a
resume draft where only the launch path takes the value, read-only otherwise.
"""

from __future__ import annotations

import asyncio

import pytest

from lib.agent_acp.launcher import AcpRunHandle
from lib.agent_codex.launcher import CodexRunHandle
from lib.agent_sdk import registry, session_config
from lib.agent_sdk import runner as runner_mod
from lib.agent_sdk.registry import LiveSettings
from lib.providers import launch_caps, registry as provider_registry
from lib.settings import settings

from tests.agent_sdk.test_runner_session import (  # noqa: F401
    FakeClient, captured, fake_client,
)

# provider → its live channel's settings class → expected mode per field
# while that channel holds the session.
_LIVE_MATRIX = {
    "claude": (runner_mod.AgentRunner, ("live", "resume", "live")),
    "kimi": (AcpRunHandle, ("live", "resume", "resume")),
    "codebuddy": (AcpRunHandle, ("live", "resume", "resume")),
    "codex": (CodexRunHandle, ("resume", "resume", "resume", "next_turn", "next_turn")),
    "agy": (AcpRunHandle, ("live", "live", "resume")),
}


def _provider(pid):
    return provider_registry.build_provider(pid)


@pytest.fixture
def session(monkeypatch):
    """A session whose provider, liveness and recorded values the test sets."""
    state = {"provider": "claude", "live": None, "recorded": {},
             "resumable": True, "pane": False}
    monkeypatch.setattr("lib.providers.base.provider_for_trace",
                        lambda tid: _provider(state["provider"]))
    monkeypatch.setattr(registry, "live_settings", lambda tid: state["live"])
    monkeypatch.setattr(session_config, "_recorded",
                        lambda tid: dict(state["recorded"]))
    monkeypatch.setattr("lib.agent_sdk.resumable.is_resumable",
                        lambda tid: state["resumable"])
    monkeypatch.setattr(settings.agent_bridge, "enabled", True)
    monkeypatch.setattr("lib.agent_bridge.store.get_reachable_pane",
                        lambda tid: {"pane_id": "%1"} if state["pane"] else None)
    return state


def _modes(cfg):
    return tuple(s["mode"] for s in cfg["settings"])


def _check_live(session, pid):
    channel, expected = _LIVE_MATRIX[pid]
    session.update(provider=pid, live=LiveSettings(
        {"model": None, "effort": None, "permission_mode": None},
        channel.LIVE_SETTINGS,
        dict.fromkeys(_provider(pid).launch_capabilities().get("turn_options", ())),
    ))
    cfg = session_config.session_config("t-1")
    assert (cfg["live"], cfg["provider"]) == (True, pid)
    assert _modes(cfg) == _offerable(pid, expected), pid
    # Every effective value is unknown here, which the panel renders Unknown.
    assert {s["effective"] for s in cfg["settings"]} == {None}
    _check_offered(cfg)


def _offerable(pid, expected):
    """A field the provider lists no values for cannot be offered, whatever
    its channel could do with one (kimi lists no models on some installs)."""
    caps = _provider(pid).launch_capabilities()
    return tuple(
        "readonly" if mode != "readonly"
        and not session_config._choices(key, caps) else mode
        for key, mode in zip((*session_config.SETTING_KEYS, *caps.get("turn_options", {})), expected, strict=True))


def _check_offered(cfg):
    """A selectable field always has something to select; a read-only one
    has a reason and nothing to pick."""
    for s in cfg["settings"]:
        if s["mode"] == "readonly":
            assert s["reason"] in {"not_supported", "no_choices",
                                   "terminal_pane", "not_resumable"}
            assert "choices" not in s
        else:
            assert s["choices"], s


def _check_offline(session, pid):
    # Nothing live, resumable: every declared field is a resume input.
    session.update(live=None, resumable=True, pane=False)
    declared = set(launch_caps.fields_for(
        _provider(pid).launch_capabilities(), "sdk"))
    cfg = session_config.session_config("t-1")
    offered = {s["key"] for s in cfg["settings"]
               if s.get("reason") != "no_choices"}
    assert {s["key"] for s in cfg["settings"] if s["mode"] == "resume"} \
        == declared & offered
    _check_offered(cfg)
    # A terminal pane regin types into has no acknowledged setter, and a
    # session nothing can reach has no setter at all.
    for pane, reason in ((True, "terminal_pane"), (False, "not_resumable")):
        session.update(resumable=False, pane=pane)
        cfg = session_config.session_config("t-1")
        assert set(_modes(cfg)) == {"readonly"}
        assert {s["reason"] for s in cfg["settings"]} <= {
            reason, "not_supported", "no_choices"}


def _check_resume_draft_is_inert(session, monkeypatch):
    calls = []
    monkeypatch.setattr(registry, "apply_setting",
                        lambda *a: calls.append(a) or (True, "applied"))
    before = settings.agent_sdk.model_dump()
    session.update(provider="claude", live=LiveSettings(
        {"model": "opus", "effort": "high", "permission_mode": "default"},
        runner_mod.AgentRunner.LIVE_SETTINGS))
    result = session_config.apply("t-1", "effort", "low")
    assert result["applied"] is False
    assert calls == []
    assert settings.agent_sdk.model_dump() == before
    effort = next(s for s in result["config"]["settings"]
                  if s["key"] == "effort")
    assert effort["effective"] == "high"


def test_configuration_capabilities_are_truthful(session, monkeypatch):
    enabled = {row["id"] for row in provider_registry.launch_provider_rows()}
    assert enabled <= set(_LIVE_MATRIX), \
        f"no capability row for {enabled - set(_LIVE_MATRIX)}"
    for pid in sorted(enabled):
        _check_live(session, pid)
        _check_offline(session, pid)
    _check_resume_draft_is_inert(session, monkeypatch)


def test_recorded_values_fill_in_when_no_run_is_live(session):
    session.update(recorded={"model": "claude-opus-5", "effort": "max"})
    values = {s["key"]: s["effective"]
              for s in session_config.session_config("t-1")["settings"]}
    assert values == {"model": "claude-opus-5", "effort": "max",
                      "permission_mode": None}


def test_a_provider_with_no_listed_values_offers_no_setter(session,
                                                          monkeypatch):
    monkeypatch.setattr(session_config, "_choices", lambda key, caps: [])
    session["live"] = LiveSettings({}, runner_mod.AgentRunner.LIVE_SETTINGS)
    cfg = session_config.session_config("t-1")
    assert set(_modes(cfg)) == {"readonly"}
    assert {s["reason"] for s in cfg["settings"]} == {"no_choices"}


def test_an_unacknowledged_apply_is_cancelled_not_left_to_land(monkeypatch):
    class _Future:
        cancelled = False

        def result(self, timeout):
            raise TimeoutError

        def cancel(self):
            _Future.cancelled = True

    class _Loop:
        def is_running(self):
            return True

        def is_closed(self):
            return False

    class _Runner:
        loop = _Loop()

        def apply_setting(self, key, value):
            return None

    monkeypatch.setattr(registry, "_acp_handle", lambda tid: None)
    monkeypatch.setattr(registry, "_live_runner", lambda tid: (_Runner(), ""))
    monkeypatch.setattr(registry.asyncio, "run_coroutine_threadsafe",
                        lambda coro, loop: _Future())
    applied, detail = registry.apply_setting("sdk-x", "model", "sonnet")
    assert applied is False and "acknowledgement" in detail
    assert _Future.cancelled


def test_an_unoffered_value_or_key_is_a_bad_request(session):
    session["live"] = LiveSettings({}, runner_mod.AgentRunner.LIVE_SETTINGS)
    with pytest.raises(ValueError):
        session_config.apply("t-1", "model", "gpt-nonsense")
    with pytest.raises(ValueError):
        session_config.apply("t-1", "temperature", "1")


class _FlakySetter(FakeClient):
    """Refuses the first set_model, acknowledges the rest."""

    def __init__(self):
        super().__init__()
        self.model_calls: list[str] = []
        self.mode_calls: list[str] = []

    async def set_model(self, model):
        self.model_calls.append(model)
        if len(self.model_calls) == 1:
            raise RuntimeError("model switch refused")

    async def set_permission_mode(self, mode):
        self.mode_calls.append(mode)


def test_configuration_acknowledgement_and_failure(captured, monkeypatch):
    fake = _FlakySetter()
    monkeypatch.setattr(runner_mod.client, "new_client", lambda **kw: fake)
    monkeypatch.setattr(runner_mod.store, "upsert_run", lambda *a, **kw: None)
    monkeypatch.setattr(settings.agent_sdk, "enabled", True)
    monkeypatch.setattr(settings.agent_sdk, "model", "opus")
    monkeypatch.setattr("lib.providers.base.provider_for_trace",
                        lambda tid: _provider("claude"))
    monkeypatch.setattr(session_config, "_recorded", lambda tid: {})

    async def scenario():
        target = runner_mod.AgentRunner("sdk-cfg-target")
        other = runner_mod.AgentRunner("sdk-cfg-other")
        await target.start()
        await other.start()
        try:
            failed = await asyncio.to_thread(
                session_config.apply, "sdk-cfg-target", "model", "sonnet")
            acked = await asyncio.to_thread(
                session_config.apply, "sdk-cfg-target", "model", "sonnet")
            mode = await asyncio.to_thread(
                session_config.apply, "sdk-cfg-target", "permission_mode",
                "plan")
            other_cfg = await asyncio.to_thread(
                session_config.session_config, "sdk-cfg-other")
        finally:
            await target.stop()
            await other.stop()
        return failed, acked, mode, other_cfg

    failed, acked, mode, other_cfg = asyncio.run(scenario())
    _check_ack(fake, failed, acked, mode, other_cfg)


def _effective(cfg, key):
    return next(s["effective"] for s in cfg["settings"] if s["key"] == key)


def _check_ack(fake, failed, acked, mode, other_cfg):
    assert failed["applied"] is False
    assert "refused" in failed["detail"]
    assert _effective(failed["config"], "model") == "opus"

    assert acked["applied"] is True
    assert _effective(acked["config"], "model") == "sonnet"
    assert fake.model_calls == ["sonnet", "sonnet"]

    _check_scope(fake, mode, other_cfg)


def _check_scope(fake, mode, other_cfg):
    assert mode["applied"] is True
    assert fake.mode_calls == ["plan"]
    assert _effective(mode["config"], "permission_mode") == "plan"

    assert _effective(other_cfg, "model") == "opus"
    assert settings.agent_sdk.model == "opus"


def test_config_routes_are_scoped_and_structured(flask_client, monkeypatch):
    seen = {}

    def _apply(trace_id, key, value):
        seen["args"] = (trace_id, key, value)
        return {"applied": False, "detail": "no live agent session",
                "config": {"trace_id": trace_id}}

    monkeypatch.setattr(session_config, "apply", _apply)
    res = flask_client.post("/api/sessions/abc/config",
                            json={"key": "model", "value": "sonnet"})
    assert res.status_code == 200
    assert res.get_json()["scope"] == "session"
    assert seen["args"] == ("abc", "model", "sonnet")
    assert flask_client.post("/api/sessions/abc/config",
                             json={"key": "model"}).status_code == 400
