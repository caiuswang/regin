"""Feature #197 S1 — CodexProvider declarations for codex-cli 0.166."""

from __future__ import annotations

import io
import json
import sqlite3
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from cli import output as cli_output
from cli.commands import hooks as hooks_cmd
from hook_manager import runner
from hook_manager.core import HookPayload
from hook_manager.handlers import session_lifecycle
from lib import hook_plugin
from lib import settings as settings_mod
from lib.providers import build_provider
from lib.providers.registry import provider_session_id_env_vars

REPO_ROOT = Path(__file__).resolve().parents[2]
SID = "019a0000-0000-7000-8000-00000000c0de"
CHILD = "019a0000-0000-7000-8000-0000000c41d0"

CODEX_EVENTS = (
    "SessionStart", "SessionEnd", "UserPromptSubmit", "PreToolUse",
    "PostToolUse", "PermissionRequest", "Stop", "SubagentStart",
    "SubagentStop", "PreCompact", "PostCompact",
)


@pytest.fixture(autouse=True)
def _isolate(monkeypatch, tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr(settings_mod.settings, "providers", {})
    monkeypatch.setattr(settings_mod.settings, "active_provider", "claude")
    monkeypatch.setattr(settings_mod.settings, "experimental_providers", False)
    return home


# ── declarations ─────────────────────────────────────────────────────

def test_codex_declares_the_0166_hook_surface():
    p = build_provider("codex")
    assert p.experimental is False
    assert p.hook_events() == CODEX_EVENTS
    assert p.permission_request_events() == ("PermissionRequest",)
    assert p.synthesizes_session_end_from_stop is False
    assert p.session_id_env_vars == ("CODEX_THREAD_ID", "CODEX_SESSION_ID")
    assert {"CODEX_THREAD_ID", "CODEX_SESSION_ID"} <= set(provider_session_id_env_vars())


def test_permission_request_event_builds_a_request():
    payload = HookPayload.from_stdin_json("PermissionRequest", {
        "hook_event_name": "PermissionRequest", "session_id": SID,
        "agent_type": "codex", "tool_name": "Bash",
        "tool_input": {"command": "rm -rf build"},
    })
    info = payload.permission_request
    assert info is not None
    assert info.requested_permission == "Run shell command: rm -rf build"

    pre = HookPayload.from_stdin_json("PreToolUse", {
        "hook_event_name": "PreToolUse", "session_id": SID, "agent_type": "codex",
        "tool_name": "Bash", "tool_input": {"command": "ls"},
        "permission_suggestions": [{"id": "allow"}],
    })
    assert pre.permission_request is None


def test_codex_is_listed_without_the_experimental_flag(flask_client, monkeypatch):
    providers = {row["id"] for row in flask_client.get("/api/providers").get_json()["providers"]}
    assert "codex" in providers

    sink = io.StringIO()
    monkeypatch.setattr(cli_output, "_stdout", sink)
    monkeypatch.setattr(cli_output, "_stderr", sink)
    result = CliRunner().invoke(hooks_cmd.hooks_app, ["status"])
    assert result.exit_code in (0, 1), result.output
    assert "codex" in sink.getvalue()


# ── transcript location ──────────────────────────────────────────────

def _rollout(home: Path, thread_id: str, day: str = "2026/11/02") -> Path:
    path = home / ".codex" / "sessions" / day / f"rollout-2026-11-02T10-00-00-{thread_id}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{}\n")
    return path


def test_find_session_transcript_globs_dated_rollouts(_isolate):
    main = _rollout(_isolate, SID)
    _rollout(_isolate, CHILD, day="2026/11/03")
    p = build_provider("codex")
    assert p.find_session_transcript(SID) == str(main)
    assert p.find_session_transcript("missing") is None
    assert p.find_session_transcript("") is None


def test_subagent_transcript_path_falls_back_to_the_main_rollout(_isolate):
    main = _rollout(_isolate, SID)
    child = _rollout(_isolate, CHILD)
    p = build_provider("codex")
    sub = HookPayload.from_stdin_json("PostToolUse", {
        "hook_event_name": "PostToolUse", "session_id": SID, "agent_id": CHILD,
        "agent_type": "default", "transcript_path": str(child),
    })
    assert p.resolve_transcript_path(sub) == str(main)
    top = HookPayload.from_stdin_json("PostToolUse", {
        "hook_event_name": "PostToolUse", "session_id": SID,
        "transcript_path": str(main),
    })
    assert p.resolve_transcript_path(top) == str(main)


# ── skills ───────────────────────────────────────────────────────────

def test_skills_deploy_to_the_agents_dir(_isolate, tmp_db, tmp_path, monkeypatch):
    from lib.skills import skill_sync
    slug = "login-fix"
    src = tmp_path / "patterns" / slug
    src.mkdir(parents=True)
    (src / "SKILL.md").write_text(
        "---\ntitle: Login fix\nprocedure: login-fix\n"
        "description: Repair the login flow\n---\n## Steps\n\nRead it.\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(settings_mod.settings, "patterns_dir", str(tmp_path / "patterns"))

    msg = skill_sync.push(slug, provider_id="codex")

    assert msg.startswith("pushed pattern"), msg
    from lib.skills import skill_targets
    skill_md = skill_targets.global_dir("agents") / slug / "SKILL.md"
    assert skill_md.is_file()
    _, fm, _ = skill_md.read_text(encoding="utf-8").split("---", 2)
    assert yaml.safe_load(fm)["name"] == slug
    assert not (_isolate / ".codex" / "skills").exists()
    p = build_provider("codex")
    assert p.project_skills_subpath() == (".agents", "skills")
    assert p.skill_id_from_read_path(
        f"{_isolate}/.agents/skills/{slug}/content.md", home=str(_isolate)) == slug


# ── attribution ──────────────────────────────────────────────────────

SUBAGENT_START = {
    "hook_event_name": "SubagentStart",
    "session_id": SID,
    "agent_id": CHILD,
    "agent_type": "default",
    "cwd": "/tmp/repo",
    "model": "gpt-5.5",
    "transcript_path": f"/tmp/rollout-2026-11-02T10-00-00-{CHILD}.jsonl",
}


@pytest.fixture
def ingest(flask_client, monkeypatch):
    """Run hook handlers in-process, posting their spans into the test app."""
    from hook_manager.registry import REGISTRY

    def _post(endpoint, data, agent_type=None):
        return flask_client.post(hook_plugin._ENDPOINT_PATHS[endpoint], json=data).status_code < 300

    monkeypatch.setattr(hook_plugin, "post_event", _post)
    monkeypatch.setattr(hook_plugin, "_active_agent_type", None)

    def _run(names: set[str], event: str, data: dict) -> None:
        handlers = [h for h in REGISTRY if h.name in names]
        assert {h.name for h in handlers} == names
        runner.run(event, handlers, json.dumps({"hook_event_name": event, **data}),
                   io.StringIO(), agent_type="codex")
    return _run


def _session_row(db_path) -> tuple[str | None, str | None]:
    conn = sqlite3.connect(str(db_path))
    try:
        return conn.execute(
            "SELECT agent_type, status FROM sessions WHERE trace_id = ?", (SID,)).fetchone()
    finally:
        conn.close()


def _span_names(db_path) -> list[str]:
    conn = sqlite3.connect(str(db_path))
    try:
        return [r[0] for r in conn.execute(
            "SELECT name FROM session_spans WHERE trace_id = ? ORDER BY start_time", (SID,))]
    finally:
        conn.close()


SUBAGENT_HANDLERS = {"subagent_start"}


@pytest.mark.parametrize("session_started", [True, False])
def test_subagent_hook_is_attributed_to_codex(ingest, tmp_db, session_started):
    if session_started:
        ingest({"session_start"}, "SessionStart",
               {"session_id": SID, "cwd": "/tmp/repo", "source": "startup"})
    ingest(SUBAGENT_HANDLERS, "SubagentStart", {k: v for k, v in SUBAGENT_START.items()
                                                if k != "hook_event_name"})

    assert _session_row(tmp_db)[0] in (None, "codex")
    tool = {"session_id": SID, "cwd": "/tmp/repo", "tool_name": "Bash",
            "tool_use_id": "exec-0001", "tool_input": {"command": "ls"}}
    ingest({"pre_tool_trace"}, "PreToolUse", tool)
    ingest({"post_tool_trace"}, "PostToolUse", {**tool, "tool_response": {"stdout": "ok"}})

    assert "subagent.start" in _span_names(tmp_db)
    assert _session_row(tmp_db)[0] == "codex"


def test_codex_role_name_never_becomes_the_session_agent_type(monkeypatch):
    data = {**SUBAGENT_START, "hook_event_name": "SessionStart", "provider_id": "codex"}
    payload = HookPayload.from_stdin_json("SessionStart", data)
    assert payload.resolved_provider.provider_id == "codex"
    assert session_lifecycle._session_agent_type(payload) == "codex"


# ── lifecycle ────────────────────────────────────────────────────────

def test_stop_no_longer_ends_a_codex_session(ingest, tmp_db):
    base = {"session_id": SID, "cwd": "/tmp/repo", "model": "gpt-5.5"}
    lifecycle = {"session_start", "session_end", "session_end_from_stop", "prompt_trace"}
    for event, extra in (
        ("SessionStart", {"source": "startup"}),
        ("Stop", {"last_assistant_message": "done"}),
        ("UserPromptSubmit", {"prompt": "and one more thing"}),
    ):
        ingest(lifecycle, event, {**base, **extra})

    agent_type, status = _session_row(tmp_db)
    names = _span_names(tmp_db)
    assert agent_type == "codex"
    assert "prompt" in names
    assert "session.end" not in names
    assert status != "ended"
