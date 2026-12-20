"""Scope resolution for the *deliberate* retrieval front-ends.

`resolve_recall_scope` is the hook's auto-injection policy; `resolve_tool_scope`
is what the `recall` / `index_*` tools and CLI commands apply, so a skill's own
recall obeys the same policy as the injected `<recalled_experience>` block.
"""

from __future__ import annotations

import json
import os
from unittest.mock import Mock

import pytest
from typer.testing import CliRunner

import lib.memory as memory
from cli.commands.memory import memory_app
from hook_manager.core import HookPayload
from hook_manager.handlers import memory_recall, post_tool_trace
from lib.memory import mcp_server, scoping
from lib.memory.scoping import ALL_SCOPES, resolve_tool_scope
from lib.settings import settings


def _registered_repo(monkeypatch, tmp_path):
    repo = tmp_path / "myrepo"
    (repo / "src").mkdir(parents=True)
    monkeypatch.setattr(settings, "repo_paths", [repo])
    return repo


def test_empty_request_applies_per_repo_policy(monkeypatch, tmp_path):
    repo = _registered_repo(monkeypatch, tmp_path)
    monkeypatch.setattr(settings.agent_memory, "scope_policy", "per-repo")
    assert resolve_tool_scope("", str(repo / "src")) == "repo:myrepo"
    assert resolve_tool_scope(None, str(repo / "src")) == "repo:myrepo"


def test_empty_request_is_unscoped_under_the_default_policy(monkeypatch,
                                                            tmp_path):
    repo = _registered_repo(monkeypatch, tmp_path)
    # per-repo-tagged records the scope but never filters on it.
    monkeypatch.setattr(settings.agent_memory, "scope_policy",
                        "per-repo-tagged")
    assert resolve_tool_scope("", str(repo / "src")) is None


def test_explicit_scope_beats_the_policy(monkeypatch, tmp_path):
    repo = _registered_repo(monkeypatch, tmp_path)
    monkeypatch.setattr(settings.agent_memory, "scope_policy", "per-repo")
    assert resolve_tool_scope("repo:other", str(repo / "src")) == "repo:other"
    assert resolve_tool_scope("global", str(repo / "src")) == "global"


def test_all_opts_out_of_scoping(monkeypatch, tmp_path):
    repo = _registered_repo(monkeypatch, tmp_path)
    monkeypatch.setattr(settings.agent_memory, "scope_policy", "per-repo")
    assert resolve_tool_scope(ALL_SCOPES, str(repo / "src")) is None
    assert resolve_tool_scope("all", str(repo / "src")) is None


@pytest.mark.parametrize("cwd", [None, "unregistered"])
def test_memory_unknown_project_scope(monkeypatch, tmp_path, cwd):
    repo = _registered_repo(monkeypatch, tmp_path)
    monkeypatch.setattr(settings.agent_memory, "scope_policy", "per-repo")
    monkeypatch.setattr(settings.agent_memory, "dense_enabled", False)
    monkeypatch.chdir(tmp_path)
    if cwd is None:
        missing_cwd = Mock(wraps=os)
        missing_cwd.getcwd.side_effect = FileNotFoundError
        monkeypatch.setattr(scoping, "os", missing_cwd)
    else:
        cwd = str(tmp_path / cwd)
    global_id = memory.remember("Quasar telescope calibration", kind="fact")
    repo_id = memory.remember("Quasar telescope alignment", kind="fact",
                              scope=f"repo:{repo.name}")
    other_id = memory.remember("Quasar telescope optics", kind="fact",
                               scope="repo:other")

    runner = CliRunner()
    args = ["recall", "quasar telescope", "--fts-only", "--json"]
    assert _recall_ids(runner, args) == {global_id}
    assert _recall_ids(runner, args + ["--scope", ALL_SCOPES]) == {
        global_id, repo_id, other_id}
    assert _recall_ids(runner, args + ["--scope", "repo:myrepo"]) == {global_id, repo_id}
    _assert_mcp_scopes(global_id, repo_id)

    prompt = HookPayload(event="UserPromptSubmit", cwd=cwd, session_id="unknown",
                         prompt="quasar telescope")
    hits, _, _ = memory_recall._recall(prompt)
    assert {hit.memory["id"] for hit in hits} == {global_id}

    response = _capture_lesson(cwd)
    assert "无法识别" in response.additional_context
    assert {row["id"] for row in memory.get_store().list_memories(
        include_tests=True)} == {global_id, repo_id, other_id}


def _recall_ids(runner, args):
    result = runner.invoke(memory_app, args)
    assert result.exit_code == 0, result.output
    return {row["id"] for row in json.loads(result.stdout)}


def _assert_mcp_scopes(global_id, repo_id):
    recalled = mcp_server.recall("quasar telescope")
    assert global_id[:8] in recalled
    assert repo_id[:8] not in recalled
    assert repo_id[:8] in mcp_server.recall("quasar telescope", scope=ALL_SCOPES)


@pytest.mark.parametrize("scope", ["global", "repo:myrepo"])
def test_unknown_project_explicit_lesson_scope(monkeypatch, tmp_path, scope):
    _registered_repo(monkeypatch, tmp_path)
    monkeypatch.setattr(settings.agent_memory, "scope_policy", "per-repo")
    response = _capture_lesson(None, scope=scope)
    rows = memory.get_store().list_memories(include_tests=True)
    assert response.additional_context is None
    assert [row["scope"] for row in rows] == [scope]


def _capture_lesson(cwd, scope=None):
    payload = HookPayload(
        event="PostToolUse", tool_name="mcp__send_to_user__send_to_user",
        session_id="unknown", cwd=cwd,
        tool_input={"type": "lesson", "message": "Quasar telescope"})
    if scope is not None:
        payload.tool_input["scope"] = scope
    return post_tool_trace.handle(payload)


@pytest.mark.parametrize(("scope", "error"), [
    (None, "无法识别"), ("all", "all 只用于检索"),
    ("global", None), ("repo:myrepo", None),
])
def test_unknown_project_cli_write(monkeypatch, tmp_path, scope, error):
    _registered_repo(monkeypatch, tmp_path)
    monkeypatch.setattr(settings.agent_memory, "scope_policy", "per-repo")
    monkeypatch.chdir(tmp_path)
    args = ["remember", "Quasar telescope", "--kind", "fact"]
    if scope is not None:
        args += ["--scope", scope]
    result = CliRunner().invoke(memory_app, args)
    rows = memory.get_store().list_memories()
    if error:
        assert result.exit_code == 1
        assert error in result.stderr
        assert rows == []
    else:
        assert result.exit_code == 0, result.output
        assert [row["scope"] for row in rows] == [scope]
