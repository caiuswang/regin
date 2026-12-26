"""Feature #231 S1 — AgyProvider adapter, registry, skills & MCP registration."""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from cli import output as cli_output
from cli.app import app
from hook_manager import runner
from hook_manager.core import HookPayload
from hook_manager.handlers import session_lifecycle
from lib import settings as settings_mod
from lib.providers import (
    build_provider,
    canonical_agent_kind,
    list_provider_ids,
    list_visible_provider_ids,
    provider_id_from_model,
    resolve_provider,
)
from lib.providers.agy import AgyProvider
from lib.providers.mcp_registration import (
    MEMORY,
    REGIN,
    McpConfigUnreadable,
    register_provider,
    server_entry,
)
from lib.skills import skill_targets
from lib.tasks.skill_catalog import available_skills


@pytest.fixture(autouse=True)
def _isolate_settings(monkeypatch):
    monkeypatch.setattr(settings_mod.settings, "providers", {})
    monkeypatch.setattr(settings_mod.settings, "active_provider", "claude")
    monkeypatch.setattr(settings_mod.settings, "experimental_providers", False)


@pytest.fixture
def fake_home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    return tmp_path


def test_agy_claude_model_keeps_provider_id(monkeypatch):
    raw_payload = {
        "hookEventName": "SessionStart",
        "conversationId": "agy-conv-1",
        "modelName": "claude-opus-5-5-high",
    }

    seen: list[HookPayload] = []

    class _Spy:
        name = "spy"
        priority = 0

        def matches(self, payload):
            seen.append(payload)
            return False

    monkeypatch.setattr(runner, "_stash_agent_type", lambda _v: None)
    runner.run(
        "SessionStart",
        [_Spy()],
        json.dumps(raw_payload),
        io.StringIO(),
        agent_type="agy",
    )

    assert seen
    assert seen[0].resolved_provider.provider_id == "agy"
    assert session_lifecycle._session_agent_type(seen[0]) == "agy"

    # Even when the canonical `model` key holds a claude-* slug, explicit
    # provider_id="agy" from `--agent-type agy` wins over model sniffing.
    direct = HookPayload.from_stdin_json(
        "SessionStart",
        {
            **raw_payload,
            "model": "claude-opus-5-5-high",
            "agent_type": "agy",
            "provider_id": "agy",
        },
    )
    assert direct.resolved_provider.provider_id == "agy"
    assert session_lifecycle._session_agent_type(direct) == "agy"


def test_agy_contract():
    p = build_provider("agy")
    assert isinstance(p, AgyProvider)
    assert (p.provider_id, p.display_name, p.experimental) == ("agy", "Antigravity", False)
    assert (p.hook_config_format, p.hook_output_format, p.transcript_format) == (
        "agy", "agy", "agy",
    )
    assert (
        p.synthesizes_session_end_from_stop,
        p.supports_guard_entries,
        p.supports_mods,
        p.mcp_cli,
        p.acp_unattended_mode,
    ) == (False, False, False, None, "default")
    assert (
        p.capabilities.skills,
        p.capabilities.hooks,
        p.capabilities.sessions,
        p.capabilities.transcript_usage,
    ) == (True, True, True, True)
    assert p.hook_events() == (
        "SessionStart",
        "PreInvocation",
        "PreToolUse",
        "PostToolUse",
        "Stop",
    )


def test_agy_default_paths(fake_home):
    p = build_provider("agy")
    cfg = fake_home / ".gemini" / "config"
    cli_dir = fake_home / ".gemini" / "antigravity-cli"
    state = cli_dir / "regin"
    assert {
        "config_root": p.config_root(),
        "global_skills": p.global_skills_dir(),
        "project_subpath": p.project_skills_subpath(),
        "hooks": p.hook_settings_path(),
        "mcp": p.mcp_config_path(),
        "conversations": p.transcript_projects_dir(),
        "summaries": p.summaries_db_path(),
        "state": p.regin_state_dir(),
        "plans": p.plans_dir(),
        "traces": p.traces_dir(),
        "hmc": p.hook_manager_config_path(),
        "payload_log": p.hook_payload_log_path(),
    } == {
        "config_root": cfg,
        "global_skills": cfg / "skills",
        "project_subpath": (".agents", "skills"),
        "hooks": cfg / "hooks.json",
        "mcp": cfg / "mcp_config.json",
        "conversations": cli_dir / "conversations",
        "summaries": cli_dir / "conversation_summaries.db",
        "state": state,
        "plans": state / "plans",
        "traces": state / "traces",
        "hmc": state / "hook-manager-config.json",
        "payload_log": state / "hook-payloads.jsonl",
    }


def test_agy_path_overrides(tmp_path, monkeypatch):
    monkeypatch.setattr(
        settings_mod.settings,
        "providers",
        {
            "agy": settings_mod.ProviderConfig(
                skills_dir=str(tmp_path / "skills"),
                plans_dir=str(tmp_path / "plans"),
                traces_dir=str(tmp_path / "traces"),
                hook_settings_path=str(tmp_path / "hooks.json"),
                hook_manager_config_path=str(tmp_path / "hmc.json"),
                hook_payload_log_path=str(tmp_path / "payloads.jsonl"),
                transcript_projects_dir=str(tmp_path / "convs"),
            )
        },
    )
    p = build_provider("agy")
    assert p.global_skills_dir() == tmp_path / "skills"
    assert p.plans_dir() == tmp_path / "plans"
    assert p.traces_dir() == tmp_path / "traces"
    assert p.hook_settings_path() == tmp_path / "hooks.json"
    assert p.hook_manager_config_path() == tmp_path / "hmc.json"
    assert p.hook_payload_log_path() == tmp_path / "payloads.jsonl"
    assert p.transcript_projects_dir() == tmp_path / "convs"
    assert p.summaries_db_path() == tmp_path / "conversation_summaries.db"


def test_agy_registry_and_kind_mapping():
    assert "agy" in list_provider_ids()
    assert "agy" in list_visible_provider_ids()
    assert provider_id_from_model("gemini-4-neon-high") == "agy"
    assert provider_id_from_model("gemini-2.5-pro") == "agy"
    assert resolve_provider({"model": "gemini-4-neon-high"}).provider_id == "agy"
    assert canonical_agent_kind("agy") == "agy"
    assert canonical_agent_kind("Antigravity") == "agy"
    assert canonical_agent_kind("gemini-4-neon-high") == "agy"
    fresh = settings_mod.Settings(active_provider="agy")
    assert fresh.active_provider == "agy"


def test_agy_transcript_paths_ignore_jsonl_and_find_db(fake_home):
    p = build_provider("agy")
    db_file = fake_home / ".gemini" / "antigravity-cli" / "conversations" / "conv-42.db"
    db_file.parent.mkdir(parents=True)
    db_file.write_bytes(b"")

    assert p.find_session_transcript("conv-42") == str(db_file)
    assert p.find_session_transcript("missing") is None
    assert p.find_session_transcript("../conv-42") is None

    payload = HookPayload.from_stdin_json(
        "Stop",
        {
            "hook_event_name": "Stop",
            "session_id": "conv-42",
            "agent_type": "agy",
            "transcriptPath": str(fake_home / ".gemini" / "antigravity-cli" / "brain" / "conv-42" / "transcript.jsonl"),
        },
    )
    assert p.resolve_transcript_path(payload) == str(db_file)


def test_agy_skill_catalog_and_shared_target(fake_home, tmp_path):
    project = tmp_path / "repo"
    (project / ".git").mkdir(parents=True)

    for rel, name in (
        (project / ".agents" / "skills", "proj-agents"),
        (project / ".gemini" / "skills", "proj-gemini"),
        (project / ".agent" / "skills", "proj-agent"),
        (fake_home / ".gemini" / "config" / "skills", "user-config"),
        (fake_home / ".agents" / "skills", "user-agents"),
    ):
        d = rel / name
        d.mkdir(parents=True)
        (d / "SKILL.md").write_text("---\nname: test\n---\n")

    found = {item["name"]: item["source"] for item in available_skills(project, home=fake_home, provider="agy")}
    assert found == {
        "proj-agents": "project",
        "proj-gemini": "project",
        "proj-agent": "project",
        "user-config": "user",
        "user-agents": "user",
    }

    reach = skill_targets.reach_by_id("agy")
    assert (reach.reads, reach.write_target) == (("agents",), "agents")


def test_agy_skill_read_paths():
    p = build_provider("agy")
    assert (
        p.skill_invoke_path("demo"),
        p.skill_launch_path("demo"),
        p.skill_content_relpath("demo"),
    ) == (
        ".agents/skills/demo/invoke",
        ".agents/skills/demo/launch",
        ".agents/skills/demo/content.md",
    )
    assert [
        p.skill_id_from_read_path(path, home="/home/u")
        for path in (
            "/home/u/.agents/skills/demo/content.md",
            "/home/u/.gemini/config/skills/demo/content.md",
            "/home/u/.gemini/skills/demo/content.md",
            "/home/u/.agent/skills/demo/content.md",
            "/home/u/.claude/skills/demo/content.md",
        )
    ] == ["demo", "demo", "demo", "demo", None]


def test_agy_mcp_registration_handles_zero_byte_file(fake_home):
    provider = build_provider("agy")
    cfg = provider.mcp_config_path()
    assert cfg == fake_home / ".gemini" / "config" / "mcp_config.json"

    cfg.parent.mkdir(parents=True)
    cfg.write_bytes(b"")

    res = register_provider(provider)
    assert res is not None and res.changed is True
    assert res.registered == [MEMORY, REGIN]
    data = json.loads(cfg.read_text(encoding="utf-8"))
    assert data["mcpServers"] == {
        MEMORY: server_entry(MEMORY, hooks=True),
        REGIN: server_entry(REGIN, hooks=True),
    }

    before = cfg.read_bytes()
    again = register_provider(provider)
    assert again.changed is False and cfg.read_bytes() == before


def test_agy_mcp_registration_preserves_user_entries_and_refuses_corrupt_json(fake_home):
    provider = build_provider("agy")
    cfg = provider.mcp_config_path()
    cfg.parent.mkdir(parents=True)

    user_server = {"command": "npx", "args": ["-y", "@acme/mcp"], "env": {"KEY": "val"}}
    cfg.write_text(json.dumps({"mcpServers": {"acme": user_server}, "extra": {"k": 1}}, indent=2))
    res = register_provider(provider)
    assert res.changed is True
    merged = json.loads(cfg.read_text(encoding="utf-8"))
    assert merged["extra"] == {"k": 1}
    assert merged["mcpServers"]["acme"] == user_server
    assert set(merged["mcpServers"]) == {"acme", MEMORY, REGIN}

    cfg.write_text('{"mcpServers": {bad}}')
    with pytest.raises(McpConfigUnreadable):
        register_provider(provider)


def test_agy_mcp_unscoped_register_skips_when_config_dir_absent(fake_home, monkeypatch):
    buf = io.StringIO()
    monkeypatch.setattr(cli_output, "_stdout", buf)

    out = CliRunner().invoke(app, ["mcp", "register"])

    assert out.exit_code == 0, out.output
    assert not (fake_home / ".gemini").exists()


def test_agy_visible_on_api_providers_and_settings(flask_client):
    body = flask_client.get("/api/providers").get_json()
    rows = {row["id"]: row for row in body["providers"]}
    assert "agy" in rows
    assert rows["agy"]["name"] == "Antigravity"
    assert rows["agy"]["capabilities"] == {
        "skills": True,
        "hooks": True,
        "sessions": True,
        "transcript_usage": True,
    }

    settings_rows = {
        row["id"] for row in flask_client.get("/api/settings/providers").get_json()["providers"]
    }
    assert "agy" in settings_rows
