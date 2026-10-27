"""Unit tests for web.blueprints.settings JSON API.

GET /api/settings is unauthenticated. POST /api/settings requires the
editor role — tested here by asserting the 401 response when no JWT
cookie is present. The authenticated-save happy path is left to
integration tests (the auth flow and cookie shape is exercised by
tests/test_auth.py).
"""

from __future__ import annotations

import json

import pytest


@pytest.fixture
def isolated_settings_files(tmp_path, monkeypatch):
    """Redirect SETTINGS_PATH / SETTINGS_LOCAL_PATH to tmp_path."""
    shared = tmp_path / "settings.json"
    local = tmp_path / "settings.local.json"
    from lib import settings as _cfg
    monkeypatch.setattr(_cfg, "SETTINGS_PATH", str(shared))
    monkeypatch.setattr(_cfg, "SETTINGS_LOCAL_PATH", str(local))
    monkeypatch.setattr(_cfg, "CONFIG_DIR", str(tmp_path))
    return {"shared": shared, "local": local}


# ── GET /api/settings ────────────────────────────────────────

def test_get_settings_returns_schema_envelope(
        flask_client, isolated_settings_files):
    resp = flask_client.get("/api/settings")
    assert resp.status_code == 200
    body = resp.get_json()
    assert isinstance(body, list)
    # Envelope columns match SETTINGS_SCHEMA row shape.
    keys = {"key", "default", "value", "description", "is_list",
            "overridden", "scope"}
    assert all(keys <= set(row.keys()) for row in body)


def test_get_settings_reports_overridden_value(
        flask_client, isolated_settings_files):
    isolated_settings_files["shared"].write_text(
        json.dumps({"web_port": 12345})
    )
    resp = flask_client.get("/api/settings")
    body = resp.get_json()
    web_port = next(r for r in body if r["key"] == "web_port")
    assert web_port["value"] == 12345
    assert web_port["overridden"] is True


# ── POST /api/settings (auth-protected) ─────────────────────

def test_post_settings_without_auth_rejected(
        anon_client, isolated_settings_files):
    resp = anon_client.post(
        "/api/settings",
        json={"web_port": 9999},
    )
    assert resp.status_code == 401
    body = resp.get_json()
    assert "Authentication" in body["error"]


# ── Authenticated POSTs ─────────────────────────────────────

def _editor_auth_header():
    """Return a Bearer-token header for a fake editor identity.

    create_token signs the payload with the same secret lib.auth
    verifies against — no DB row is required for verify_token to
    accept a well-formed token.
    """
    from lib.auth import create_token
    token = create_token(1, "test-editor", "editor")
    return {"Authorization": f"Bearer {token}"}


def test_post_settings_save_writes_to_file(
        flask_client, isolated_settings_files):
    resp = flask_client.post(
        "/api/settings",
        json={"web_port": 7777},
        headers=_editor_auth_header(),
    )
    assert resp.status_code == 200
    assert resp.get_json()["ok"] is True

    shared = json.loads(isolated_settings_files["shared"].read_text())
    assert shared["web_port"] == 7777


def test_post_settings_save_coerces_int_fields(
        flask_client, isolated_settings_files):
    resp = flask_client.post(
        "/api/settings",
        json={"web_port": "8888"},  # string
        headers=_editor_auth_header(),
    )
    assert resp.status_code == 200
    shared = json.loads(isolated_settings_files["shared"].read_text())
    assert shared["web_port"] == 8888  # int


# ── GET /api/settings/providers ──────────────────────────────

def test_get_provider_settings_returns_providers(
        flask_client, isolated_settings_files):
    resp = flask_client.get("/api/settings/providers")
    assert resp.status_code == 200
    body = resp.get_json()
    assert "providers" in body
    assert "handler_defaults" in body
    claude = next((p for p in body["providers"] if p["id"] == "claude"), None)
    assert claude is not None
    assert claude["active"] is True
    assert claude["enabled"] is True
    assert "path_overrides" in claude
    assert "disabled_handlers" in claude
    assert "priority_overrides" in claude


# ── PUT /api/settings/providers ──────────────────────────────

def test_put_provider_settings_without_auth_rejected(
        anon_client, isolated_settings_files):
    resp = anon_client.put(
        "/api/settings/providers",
        json={"providers": {"claude": {"enabled": True}}},
    )
    assert resp.status_code == 401


def test_put_provider_settings_persists_local(
        flask_client, isolated_settings_files):
    resp = flask_client.put(
        "/api/settings/providers",
        json={
            "providers": {
                "kimi": {
                    "enabled": True,
                    "disabled_handlers": ["trace_payload"],
                    "priority_overrides": {"rule_check": 200},
                }
            }
        },
        headers=_editor_auth_header(),
    )
    assert resp.status_code == 200
    assert resp.get_json()["ok"] is True

    local = json.loads(isolated_settings_files["local"].read_text())
    assert local["providers"]["kimi"]["enabled"] is True
    assert local["providers"]["kimi"]["disabled_handlers"] == ["trace_payload"]
    assert local["providers"]["kimi"]["priority_overrides"] == {"rule_check": 200}


def test_put_provider_settings_rejects_unknown_provider(
        flask_client, isolated_settings_files):
    resp = flask_client.put(
        "/api/settings/providers",
        json={"providers": {"unknown": {"enabled": True}}},
        headers=_editor_auth_header(),
    )
    assert resp.status_code == 400
    assert "unknown provider" in resp.get_json()["errors"][0]


def test_put_provider_settings_rejects_bad_priority(
        flask_client, isolated_settings_files):
    resp = flask_client.put(
        "/api/settings/providers",
        json={"providers": {"claude": {"priority_overrides": {"rule_check": "x"}}}},
        headers=_editor_auth_header(),
    )
    assert resp.status_code == 400
    errors = resp.get_json()["errors"]
    assert any("priority_overrides" in e for e in errors)


# ── /api/settings/agent-memory list field (inject_skip_commands) ──

def _agent_memory_field(flask_client, key):
    body = flask_client.get("/api/settings/agent-memory").get_json()
    return next(f for f in body["fields"] if f["key"] == key)


def test_agent_memory_get_exposes_skip_commands_list(
        flask_client, isolated_settings_files):
    """The skip-list surfaces as a list-typed field with its array default."""
    field = _agent_memory_field(flask_client, "inject_skip_commands")
    assert field["type"] == "list"
    assert field["default"] == ["/goal", "/goal-verified"]
    assert field["value"] == ["/goal", "/goal-verified"]


def test_agent_memory_put_persists_and_coerces_skip_commands(
        flask_client, isolated_settings_files):
    """Saving an edited list strips entries, drops empties, persists to the
    shared scope, and round-trips back through GET."""
    resp = flask_client.put(
        "/api/settings/agent-memory",
        json={"inject_skip_commands": ["  /review  ", "", "   ", "/goal"]},
        headers=_editor_auth_header(),
    )
    assert resp.status_code == 200
    assert resp.get_json()["ok"] is True

    # Persistence is the contract this endpoint owns; the live singleton is
    # reloaded in a real process but not under the monkeypatched paths here
    # (mirrors test_post_settings_save_writes_to_file, which also only reads
    # the file back).
    shared = json.loads(isolated_settings_files["shared"].read_text())
    assert shared["agent_memory"]["inject_skip_commands"] == ["/review", "/goal"]


def test_agent_memory_put_preserves_shared_fields_when_block_also_in_local(
        flask_client, isolated_settings_files):
    """Regression: a partial PUT must merge against the SHARED file's block,
    not `_load_settings()`'s shallow {**shared, **local} view — which returns
    only the local copy for a block present in both files, so re-saving to the
    shared file wipes every shared-only field. See _scope_block_base."""
    isolated_settings_files["shared"].write_text(json.dumps({"agent_memory": {
        "auto_inject": False,
        "inject_top_k": 9,
        "inject_skip_commands": ["/goal", "/review"],
    }}))
    # SAME block key present in local too — this is what triggered the wipe.
    isolated_settings_files["local"].write_text(json.dumps({"agent_memory": {
        "recall_mode": "subagent",
    }}))

    resp = flask_client.put(
        "/api/settings/agent-memory",
        json={"scope_policy": "global"},       # a single-key change
        headers=_editor_auth_header(),
    )
    assert resp.status_code == 200, resp.get_data(as_text=True)

    from lib.settings import _deep_merge
    shared = json.loads(isolated_settings_files["shared"].read_text())
    local = json.loads(isolated_settings_files["local"].read_text())
    effective = _deep_merge(shared, local)["agent_memory"]
    assert effective["scope_policy"] == "global"     # the change landed
    assert effective["auto_inject"] is False         # …and nothing was dropped
    assert effective["inject_top_k"] == 9
    assert effective["inject_skip_commands"] == ["/goal", "/review"]
    assert effective["recall_mode"] == "subagent"    # the local override kept
    # local overrides the block, so the edit lands there, not in the shadowed
    # shared copy
    assert shared["agent_memory"] == {"auto_inject": False, "inject_top_k": 9,
                                      "inject_skip_commands": ["/goal", "/review"]}


def test_agent_memory_put_accepts_empty_skip_commands(
        flask_client, isolated_settings_files):
    """An empty list is valid (restores inject-on-every-command) and
    round-trips as []."""
    resp = flask_client.put(
        "/api/settings/agent-memory",
        json={"inject_skip_commands": []},
        headers=_editor_auth_header(),
    )
    assert resp.status_code == 200
    shared = json.loads(isolated_settings_files["shared"].read_text())
    assert shared["agent_memory"]["inject_skip_commands"] == []


def test_agent_memory_put_rejects_non_list_skip_commands(
        flask_client, isolated_settings_files):
    """A scalar where a list is expected is a 400, not silently coerced."""
    resp = flask_client.put(
        "/api/settings/agent-memory",
        json={"inject_skip_commands": "/goal"},
        headers=_editor_auth_header(),
    )
    assert resp.status_code == 400
    errors = resp.get_json()["errors"]
    assert any("inject_skip_commands" in e for e in errors)


def test_agent_memory_put_requires_auth(anon_client, isolated_settings_files):
    resp = anon_client.put(
        "/api/settings/agent-memory",
        json={"inject_skip_commands": []},
    )
    assert resp.status_code == 401


# ── /api/settings/topic-evolution (Phase 4c UI exposure) ──────

def _topic_evo_fields(flask_client):
    body = flask_client.get("/api/settings/topic-evolution").get_json()
    return {f["key"]: f for f in body["fields"]}


def test_topic_evolution_get_exposes_all_fields(
        flask_client, isolated_settings_files):
    """The block surfaces every flag with its type + defaults-off value."""
    fields = _topic_evo_fields(flask_client)
    assert set(fields) == {
        "evolution_enabled", "mechanical_autoapply", "auto_spawn_agents",
        "content_drift_cosine", "drift_proposal_batch_max",
        "auto_proposal_expire_days", "auto_review_notes"}
    assert fields["evolution_enabled"]["type"] == "bool"
    assert fields["evolution_enabled"]["value"] is False      # off by default
    assert fields["auto_review_notes"]["type"] == "bool"
    assert fields["auto_review_notes"]["value"] is False       # off by default
    cdc = fields["content_drift_cosine"]
    assert cdc["type"] == "float" and cdc["min"] == 0 and cdc["max"] == 1
    assert fields["drift_proposal_batch_max"]["type"] == "int"


def test_topic_evolution_put_persists_to_shared(
        flask_client, isolated_settings_files):
    """Enabling evolution + tuning a number persists to the shared scope and
    round-trips."""
    resp = flask_client.put(
        "/api/settings/topic-evolution",
        json={"evolution_enabled": True, "auto_proposal_expire_days": 30},
        headers=_editor_auth_header(),
    )
    assert resp.status_code == 200
    assert resp.get_json()["ok"] is True
    shared = json.loads(isolated_settings_files["shared"].read_text())
    assert shared["topic_evolution"]["evolution_enabled"] is True
    assert shared["topic_evolution"]["auto_proposal_expire_days"] == 30


def test_topic_evolution_put_rejects_out_of_range_cosine(
        flask_client, isolated_settings_files):
    """A cosine above its max is a 400 (full pydantic re-validation), not saved."""
    resp = flask_client.put(
        "/api/settings/topic-evolution",
        json={"content_drift_cosine": 5},
        headers=_editor_auth_header(),
    )
    assert resp.status_code == 400
    assert not isolated_settings_files["shared"].exists() or \
        "content_drift_cosine" not in json.loads(
            isolated_settings_files["shared"].read_text()).get(
                "topic_evolution", {})


def test_topic_evolution_put_requires_auth(
        anon_client, isolated_settings_files):
    resp = anon_client.put(
        "/api/settings/topic-evolution", json={"evolution_enabled": True})
    assert resp.status_code == 401


# ── Block GET smoke + spec/model lockstep (drift guard) ───────
#
# A field-spec key that the pydantic model lacks 500s the block's GET at
# runtime (`_field_payload` does a bare `getattr`), and a green suite hides
# it unless every block has a GET test. These two guards make spec/model
# drift fail in CI instead of in the browser. (Regression: d2d4efa dropped
# retention_days/retention_keep_pinned from AgentMessagesConfig while the
# spec still listed them, 500ing the agent-messages tab.)

def _block_names():
    from web.blueprints.settings import _settings_blocks
    return sorted(_settings_blocks().keys())


@pytest.mark.parametrize("block", _block_names())
def test_settings_block_get_returns_200(
        block, flask_client, isolated_settings_files):
    """Every registered block's GET resolves every field value (no 500)."""
    resp = flask_client.get(f"/api/settings/{block}")
    assert resp.status_code == 200, resp.get_data(as_text=True)
    body = resp.get_json()
    assert isinstance(body.get("fields"), list) and body["fields"]
    for f in body["fields"]:
        assert "value" in f and "default" in f


@pytest.mark.parametrize("block", _block_names())
def test_settings_block_spec_keys_exist_on_model(block):
    """Each field-spec key must be a real attribute of the block's model, so
    `getattr(current, key)` in _field_payload can never raise."""
    from web.blueprints.settings import _settings_blocks
    spec = _settings_blocks()[block]
    model_keys = set(spec["model"].model_fields)
    spec_keys = {f["key"] for f in spec["fields"]}
    missing = spec_keys - model_keys
    assert not missing, (
        f"{block}: field-spec keys absent from "
        f"{spec['model'].__name__}: {sorted(missing)}")


def test_agent_messages_get_exposes_retention_fields(
        flask_client, isolated_settings_files):
    """The retention fields round-trip through GET with their defaults-off
    values (the exact regression from d2d4efa)."""
    body = flask_client.get("/api/settings/agent-messages").get_json()
    fields = {f["key"]: f for f in body["fields"]}
    # retention_days default None surfaces as the -1 null_as sentinel.
    assert fields["retention_days"]["value"] == -1
    assert fields["retention_keep_pinned"]["value"] is True


def test_agent_messages_channel_enable_switches(
        flask_client, isolated_settings_files):
    """Each push channel's mute switch defaults on and a PUT toggle persists
    to the block's local scope without clearing the channel's URL/token."""
    body = flask_client.get("/api/settings/agent-messages").get_json()
    fields = {f["key"]: f for f in body["fields"]}
    for key in ("webhook_enabled", "telegram_enabled", "lark_enabled"):
        assert fields[key]["value"] is True

    resp = flask_client.put(
        "/api/settings/agent-messages",
        json={"telegram_enabled": False},
        headers=_editor_auth_header(),
    )
    assert resp.status_code == 200
    assert resp.get_json()["ok"] is True
    local = json.loads(isolated_settings_files["local"].read_text())
    assert local["agent_messages"]["telegram_enabled"] is False


def test_rate_limit_thresholds_round_trip_as_whole_numbers(
        flask_client, isolated_settings_files):
    body = flask_client.get("/api/settings/agent-messages").get_json()
    field = {f["key"]: f for f in body["fields"]}["rate_limit_alert_at"]
    assert (field["type"], field["value"], field["default"]) == (
        "list", [80, 95], [80, 95])

    resp = flask_client.put("/api/settings/agent-messages",
                            json={"rate_limit_alert_at": ["70", " 90 ", ""]},
                            headers=_editor_auth_header())
    assert resp.status_code == 200
    local = json.loads(isolated_settings_files["local"].read_text())
    assert local["agent_messages"]["rate_limit_alert_at"] == [70, 90]

    resp = flask_client.put("/api/settings/agent-messages",
                            json={"rate_limit_alert_at": ["eighty"]},
                            headers=_editor_auth_header())
    assert resp.status_code == 400


# ── /api/settings/agent-sdk ──────────────────────────────────

def _agent_sdk_fields(flask_client):
    body = flask_client.get("/api/settings/agent-sdk").get_json()
    return {f["key"]: f for f in body["fields"]}


def test_agent_sdk_get_exposes_every_model_field(
        flask_client, isolated_settings_files):
    """The block surfaces the whole config, defaults-off."""
    from lib.settings import AgentSdkConfig
    fields = _agent_sdk_fields(flask_client)
    assert set(fields) == set(AgentSdkConfig.model_fields)
    assert fields["enabled"]["value"] is False
    assert fields["gate_plan"]["value"] is False
    assert fields["gated_tools"]["type"] == "list"
    assert fields["gated_tools"]["value"] == []
    assert fields["cli_path"]["type"] == "string"
    assert fields["max_concurrent_runs"]["type"] == "int"


def test_agent_sdk_permission_mode_offers_the_cli_vocabulary(
        flask_client, isolated_settings_files):
    """The picker's options are the launch surface's own accepted modes, so a
    choice made here can never be one the launch route rejects."""
    from lib.agent_sdk.client import PERMISSION_MODES
    mode = _agent_sdk_fields(flask_client)["permission_mode"]
    assert mode["type"] == "choice"
    assert mode["options"] == list(PERMISSION_MODES)


def test_agent_sdk_put_persists_to_local(
        flask_client, isolated_settings_files):
    """Enabling the tier persists to the machine-local scope, never the
    git-tracked file."""
    resp = flask_client.put(
        "/api/settings/agent-sdk",
        json={"enabled": True, "max_concurrent_runs": 2,
              "gated_tools": ["Bash", " Write "]},
        headers=_editor_auth_header(),
    )
    assert resp.status_code == 200
    assert resp.get_json()["ok"] is True
    local = json.loads(isolated_settings_files["local"].read_text())
    assert local["agent_sdk"]["enabled"] is True
    assert local["agent_sdk"]["max_concurrent_runs"] == 2
    assert local["agent_sdk"]["gated_tools"] == ["Bash", "Write"]
    assert not isolated_settings_files["shared"].exists()


def test_agent_sdk_partial_put_keeps_unsent_fields(
        flask_client, isolated_settings_files):
    """A single-key PUT merges against the scope's own file instead of
    dropping every field it did not send."""
    isolated_settings_files["local"].write_text(json.dumps(
        {"agent_sdk": {"cli_path": "/opt/claude", "gated_tools": ["Write"]}}))
    resp = flask_client.put(
        "/api/settings/agent-sdk",
        json={"enabled": True},
        headers=_editor_auth_header(),
    )
    assert resp.status_code == 200
    block = json.loads(isolated_settings_files["local"].read_text())["agent_sdk"]
    assert block == {"cli_path": "/opt/claude", "gated_tools": ["Write"],
                     "enabled": True}


def test_agent_sdk_put_rejects_unknown_permission_mode(
        flask_client, isolated_settings_files):
    resp = flask_client.put(
        "/api/settings/agent-sdk",
        json={"permission_mode": "yolo"},
        headers=_editor_auth_header(),
    )
    assert resp.status_code == 400
    assert not isolated_settings_files["local"].exists()


def test_agent_sdk_put_requires_auth(anon_client, isolated_settings_files):
    resp = anon_client.put(
        "/api/settings/agent-sdk", json={"enabled": True})
    assert resp.status_code == 401
    assert not isolated_settings_files["local"].exists()


def test_agent_sdk_get_warns_when_gating_is_shadowed(
        flask_client, isolated_settings_files, monkeypatch):
    """Configuring gating under a mode that skips the permission callback is
    exactly the inert combination this page can create, so the same GET that
    renders the fields has to say so."""
    from lib.settings import AgentSdkConfig, settings
    assert flask_client.get(
        "/api/settings/agent-sdk").get_json()["warnings"] == []

    monkeypatch.setattr(settings, "agent_sdk", AgentSdkConfig(
        gate_plan=True, permission_mode="acceptEdits"))
    warnings = flask_client.get("/api/settings/agent-sdk").get_json()["warnings"]
    assert len(warnings) == 1
    assert warnings[0]["code"] == "gating_inert_skips_callback"
    assert warnings[0]["params"] == {"mode": "acceptEdits"}
    assert "acceptEdits" in warnings[0]["text"]


def test_agent_sdk_get_does_not_warn_when_gating_can_take_effect(
        flask_client, isolated_settings_files, monkeypatch):
    """Gating under a mode that consults the callback is not shadowed — the
    warning must not fire on every gated install."""
    from lib.settings import AgentSdkConfig, settings
    monkeypatch.setattr(settings, "agent_sdk", AgentSdkConfig(
        gate_plan=True, gated_tools=["Bash"], permission_mode="default"))
    assert flask_client.get(
        "/api/settings/agent-sdk").get_json()["warnings"] == []


def test_settings_block_get_carries_a_warnings_list(
        flask_client, isolated_settings_files):
    """Every block's GET answers the same shape, warn-less blocks included."""
    body = flask_client.get("/api/settings/agent-memory").get_json()
    assert body["warnings"] == []




# ── /api/settings/agent-bridge ───────────────────────────────

def test_agent_bridge_get_exposes_the_terminal_switch(
        flask_client, isolated_settings_files):
    """The switch has to be reachable from the UI: a config value with no
    field spec never reaches the Settings page at all."""
    body = flask_client.get("/api/settings/agent-bridge").get_json()
    fields = {f["key"]: f for f in body["fields"]}
    assert fields["terminal_enabled"]["default"] is False


def test_agent_bridge_get_never_ships_the_token(
        flask_client, isolated_settings_files):
    """The bridge bearer token is the credential for headless callers and
    must not reach the browser (docs/agent-bridge-design.md). `_block_get`
    returns declared fields only, so leaving it out of the spec IS the
    control — this pins that it stays out."""
    isolated_settings_files["local"].write_text(json.dumps(
        {"agent_bridge": {"token": "tok-must-not-leak"}}))
    resp = flask_client.get("/api/settings/agent-bridge")
    assert "token" not in {f["key"] for f in resp.get_json()["fields"]}
    assert b"tok-must-not-leak" not in resp.data


def test_agent_bridge_put_preserves_the_token_it_never_showed(
        flask_client, isolated_settings_files):
    """A partial PUT from the UI must not drop the unexposed field."""
    isolated_settings_files["local"].write_text(json.dumps(
        {"agent_bridge": {"token": "tok-keep-me", "enabled": True}}))
    resp = flask_client.put("/api/settings/agent-bridge",
                            json={"terminal_enabled": True},
                            headers=_editor_auth_header())
    assert resp.status_code == 200, resp.get_data(as_text=True)
    block = json.loads(
        isolated_settings_files["local"].read_text())["agent_bridge"]
    assert block == {"token": "tok-keep-me", "enabled": True,
                     "terminal_enabled": True}
    assert not isolated_settings_files["shared"].exists()


def test_agent_bridge_warns_that_the_terminal_grants_a_shell(monkeypatch):
    """Turning it on is a security decision, so the tab says so."""
    from lib.settings import settings
    from web.blueprints.settings import _agent_bridge_warnings
    monkeypatch.setattr(settings.agent_bridge, "terminal_enabled", True)
    assert any(w["code"] == "pane_terminal_on" and "full shell" in w["text"]
               for w in _agent_bridge_warnings(settings.agent_bridge))


def test_agent_bridge_is_quiet_when_the_terminal_is_off(monkeypatch):
    from lib.settings import settings
    from web.blueprints.settings import _agent_bridge_warnings
    monkeypatch.setattr(settings.agent_bridge, "terminal_enabled", False)
    monkeypatch.setattr(settings.agent_bridge, "enabled", False)
    assert _agent_bridge_warnings(settings.agent_bridge) == []


# ── /api/settings/tasks ──────────────────────────────────────

def test_tasks_get_exposes_every_model_field(
        flask_client, isolated_settings_files):
    """A settings field with no field spec never reaches the Settings page."""
    from lib.settings import TasksConfig
    body = flask_client.get("/api/settings/tasks").get_json()
    assert {f["key"] for f in body["fields"]} == set(
        TasksConfig.model_fields)


def test_tasks_put_persists_to_local(flask_client, isolated_settings_files):
    """Machine-local: a git-tracked switch would arm the key-authenticated
    capture route for everyone who pulls."""
    resp = flask_client.put("/api/settings/tasks",
                            json={"capture_enabled": True,
                                  "capture_rate_limit_per_minute": 5},
                            headers=_editor_auth_header())
    assert resp.status_code == 200, resp.get_data(as_text=True)
    block = json.loads(isolated_settings_files["local"].read_text())["tasks"]
    assert block == {"capture_enabled": True,
                     "capture_rate_limit_per_minute": 5}
    assert not isolated_settings_files["shared"].exists()


def test_tasks_put_requires_auth(anon_client, isolated_settings_files):
    assert anon_client.put("/api/settings/tasks",
                           json={"capture_enabled": True}).status_code == 401


def test_tasks_warns_when_capture_is_armed_with_no_key(monkeypatch, tmp_db):
    from lib.settings import TasksConfig
    from web.blueprints.settings import _tasks_warnings
    assert any(w["code"] == "capture_without_key" and "no live API key" in w["text"]
               for w in _tasks_warnings(TasksConfig(capture_enabled=True)))


def test_tasks_is_quiet_when_capture_is_off(monkeypatch, tmp_db):
    from lib.settings import TasksConfig
    from web.blueprints.settings import _tasks_warnings
    assert _tasks_warnings(TasksConfig()) == []


def test_post_settings_save_keeps_a_concurrent_repo_registration(
        flask_client, isolated_settings_files, monkeypatch):
    """The save re-writes every setting it loaded, so a `repo_paths` write
    landing between its load and its save is lost unless the load is inside
    the settings lock."""
    import threading

    import portalocker

    import web.blueprints.settings as bp
    from lib.settings import save_settings

    isolated_settings_files["local"].write_text(json.dumps({"repo_paths": ["/old"]}))
    reached = threading.Event()
    real_lock, real_load = portalocker.lock, bp._load_settings
    writers = []

    def lock(fh, flags):
        if threading.current_thread().name == "registrar" and flags == portalocker.LOCK_EX:
            reached.set()
        return real_lock(fh, flags)

    def register():
        save_settings({"repo_paths": ["/old", "/new"]}, scope="local")
        reached.set()

    def load():
        loaded = real_load()
        if not writers:
            writers.append(threading.Thread(target=register, name="registrar"))
            writers[0].start()
            reached.wait()
        return loaded

    monkeypatch.setattr(portalocker, "lock", lock)
    monkeypatch.setattr(bp, "_load_settings", load)

    resp = flask_client.post("/api/settings", json={"web_port": 7777},
                             headers=_editor_auth_header())
    writers[0].join()

    assert resp.status_code == 200
    local = json.loads(isolated_settings_files["local"].read_text())
    assert local["repo_paths"] == ["/old", "/new"]


def test_every_settings_field_description_has_a_translation_key():
    """The Settings page translates each server-sent description by
    `shell.settings_field_descriptions.<block>.<key>`; a field added to a
    registry without one renders in English under every locale."""
    from pathlib import Path
    from web.blueprints.settings_fields import _settings_blocks
    root = Path(__file__).resolve().parents[2] / "frontend/src/locales"
    for locale in ("en", "zh-CN"):
        shell = json.loads((root / locale / "shell.json").read_text())
        descs = shell["settings_field_descriptions"]
        missing = [f"{name}.{f['key']}"
                   for name, block in _settings_blocks().items()
                   for f in block["fields"]
                   if f["key"] not in descs.get(name.replace("-", "_"), {})]
        assert missing == [], (locale, missing)
