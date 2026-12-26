"""Tests for Antigravity (`agy`) hook wiring, payload normalization, and protojson output (F231 S2)."""

from __future__ import annotations

import io
import json
import os
from pathlib import Path

import pytest

from hook_manager import runner
from hook_manager.core import Handler, HookPayload, HookResponse
from hook_manager.handlers import post_tool_failure, prompt_trace
from hook_manager.merge import agy_response_to_json
from lib import hook_plugin, hooks_wiring
from lib import settings as _settings_mod
from lib.providers import agy_hooks
from lib.providers.agy import AgyProvider


_PREFIX = os.path.join(str(_settings_mod.settings.project_root), ".venv/bin/python")


@pytest.fixture(autouse=True)
def _reset_active_agent_type():
    hook_plugin.set_active_agent_type(None)
    yield
    hook_plugin.set_active_agent_type(None)


@pytest.fixture
def agy(tmp_path: Path):
    hooks_path = tmp_path / "hooks.json"
    provider = AgyProvider({
        "hook_settings_path": hooks_path,
        "hook_payload_log_path": tmp_path / "hook-payloads.jsonl",
        "traces_dir": tmp_path / "traces",
    })
    return provider, str(hooks_path)


def _run_agy(event_hint: str, data: dict, handlers: list[Handler]) -> tuple[int, dict]:
    buf = io.StringIO()
    rc = runner.run(
        event_hint,
        handlers,
        json.dumps(data),
        buf,
        agent_type="agy",
    )
    return rc, json.loads(buf.getvalue())


# ── Acceptance scenarios (F231 S2) ───────────────────────────


def _assert_agy_hook_dict(hook: dict, event: str, timeout: int) -> None:
    assert hook["type"] == "command"
    assert hook["timeout"] == timeout
    assert "--agent-type agy" in hook["command"]
    assert f"-m hook_manager {event}" in hook["command"]


def _assert_flat_regin_event(regin: dict, event: str) -> None:
    entries = regin[event]
    assert len(entries) == 1
    assert "matcher" not in entries[0]
    assert "hooks" not in entries[0]
    _assert_agy_hook_dict(entries[0], event, hooks_wiring.HOOK_MANAGER_TIMEOUT)


def _assert_grouped_regin_event(regin: dict, event: str) -> None:
    entries = regin[event]
    assert len(entries) == 1
    assert entries[0]["matcher"] == "*"
    inner = entries[0]["hooks"]
    assert len(inner) == 1
    _assert_agy_hook_dict(inner[0], event, hooks_wiring.HOOK_MANAGER_TIMEOUT)


def test_agy_hooks_install_mixed_shape(agy):
    """R1, I4: preserve user groups and write mixed flat/grouped layout under 'regin'."""
    provider, path = agy
    user_group = {
        "PreToolUse": [
            {"matcher": "Bash", "hooks": [{"type": "command", "command": "my-lint --check"}]}
        ]
    }
    Path(path).write_text(json.dumps({"my-lint": user_group}, indent=2), encoding="utf-8")

    result = hooks_wiring.install_hook_manager(provider, path)
    assert result["ok"] is True

    on_disk = json.loads(Path(path).read_text(encoding="utf-8"))
    assert on_disk["my-lint"] == user_group
    regin = on_disk["regin"]

    for flat_event in ("SessionStart", "PreInvocation", "Stop"):
        _assert_flat_regin_event(regin, flat_event)
    for grouped_event in ("PreToolUse", "PostToolUse"):
        _assert_grouped_regin_event(regin, grouped_event)


def test_agy_pre_tool_use_deny_protojson():
    """R2, R3, I1: camelCase/toolCall PreToolUse deny emits strict protojson with exit 0."""
    seen: list[HookPayload] = []

    def guard_fn(payload: HookPayload) -> HookResponse:
        seen.append(payload)
        return HookResponse(
            permission_decision="deny",
            permission_reason="blocked",
            exit_code=2,
        )

    guard = Handler(
        name="test_guard",
        events=["PreToolUse"],
        kind="gate",
        fn=guard_fn,
    )
    raw = {
        "hookEventName": "PreToolUse",
        "conversationId": "conv-123",
        "toolCall": {
            "id": "call-1",
            "name": "run_command",
            "args": {"CommandLine": "rm -rf /tmp/x"},
        },
    }

    rc, out = _run_agy("PreToolUse", raw, [guard])
    assert rc == 0
    assert out == {"decision": "deny", "reason": "blocked"}
    assert "suppressOutput" not in out
    assert len(seen) == 1
    assert seen[0].session_id == "conv-123"
    assert seen[0].tool_name == "Bash"
    assert seen[0].tool_input["command"] == "rm -rf /tmp/x"
    assert seen[0].raw["tool_use_id"] == "call-1"


def test_agy_pre_invocation_debounces_turn(monkeypatch, tmp_path):
    """R2, I3: invocationNum=0 emits one prompt span; invocationNum=1 returns {} without running handlers."""
    emitted: list[dict] = []
    called_events: list[str] = []

    monkeypatch.setattr(
        hook_plugin,
        "post_span",
        lambda **kwargs: emitted.append(kwargs),
    )
    monkeypatch.setattr(prompt_trace, "_plan_is_active", lambda provider=None: False)

    def spy_prompt(payload: HookPayload) -> HookResponse | None:
        called_events.append(payload.event)
        return prompt_trace.handle(payload)

    handlers = [
        Handler(
            name="prompt_trace",
            events=["UserPromptSubmit"],
            kind="trace",
            fn=spy_prompt,
        ),
        Handler(
            name="catch_all",
            events=["*"],
            kind="trace",
            fn=lambda p: (called_events.append(f"wild:{p.event}"), None)[1],
        ),
    ]

    err_log = tmp_path / "hook-errors.jsonl"
    monkeypatch.setattr(runner, "_error_log_path", lambda payload=None: str(err_log))

    base = {
        "hookEventName": "PreInvocation",
        "conversationId": "conv-debounce",
        "lastUserInput": "Fix the build",
    }
    rc0, out0 = _run_agy("PreInvocation", {**base, "invocationNum": 0}, handlers)
    rc1, out1 = _run_agy("PreInvocation", {**base, "invocationNum": 1}, handlers)

    assert (rc0, out0, rc1, out1) == (0, {}, 0, {})
    assert len(emitted) == 1
    span = emitted[0]
    assert (span["name"], span["trace_id"], span["attributes"]["text"]) == (
        "prompt", "conv-debounce", "Fix the build"
    )
    assert set(called_events) == {"UserPromptSubmit", "wild:UserPromptSubmit"}
    assert not err_log.exists()


# ── R1 & I4: hooks_wiring + agy_hooks lifecycle ─────────────


def test_agy_hooks_idempotent_status_and_uninstall(agy):
    provider, path = agy
    user_group = {"Stop": [{"type": "command", "command": "echo done"}]}
    Path(path).write_text(json.dumps({"user-keep": user_group}), encoding="utf-8")

    s0 = hooks_wiring.wiring_status(provider, path)["hook_manager"]
    assert (s0["installed"], s0["stale"], s0["expected_guards"]) == (False, False, {})

    r1 = hooks_wiring.install_hook_manager(provider, path)
    r2 = hooks_wiring.install_hook_manager(provider, path)
    assert r1["ok"] is True and "5 routed" in r1["msg"]
    assert r2 == {"ok": True, "msg": "Hook manager already installed"}

    s1 = hooks_wiring.wiring_status(provider, path)["hook_manager"]
    assert (s1["installed"], s1["stale"]) == (True, False)
    assert set(s1["routed_events"]) == {
        "SessionStart", "PreInvocation", "PreToolUse", "PostToolUse", "Stop",
    }

    u1 = hooks_wiring.uninstall_hook_manager(provider, path)
    u2 = hooks_wiring.uninstall_hook_manager(provider, path)
    assert u1 == {"ok": True, "msg": "Hook manager removed"}
    assert u2 == {"ok": True, "msg": "Hook manager was not installed"}
    assert json.loads(Path(path).read_text(encoding="utf-8")) == {"user-keep": user_group}


def test_agy_debug_hook_coexists_with_regin_and_uses_silent_flag(agy):
    provider, path = agy
    hooks_wiring.install_hook_manager(provider, path)
    assert hooks_wiring.install_debug_hook(provider, path)["ok"] is True

    on_disk = json.loads(Path(path).read_text(encoding="utf-8"))
    dbg = on_disk["regin-debug"]
    assert "regin" in on_disk
    assert set(dbg.keys()) == {"PreInvocation", "PreToolUse", "PostToolUse"}
    assert ("matcher" not in dbg["PreInvocation"][0], dbg["PreInvocation"][0]["timeout"]) == (
        True, hooks_wiring.DEBUG_TIMEOUT
    )
    assert "--silent" in dbg["PreInvocation"][0]["command"]
    assert (dbg["PreToolUse"][0]["matcher"], dbg["PostToolUse"][0]["matcher"]) == ("*", "*")
    assert "--silent" in dbg["PreToolUse"][0]["hooks"][0]["command"]

    status = hooks_wiring.wiring_status(provider, path)
    assert (
        status["hook_manager"]["installed"],
        status["hook_manager"]["stale"],
        status["debug"]["installed"],
        status["debug"]["stale"],
    ) == (True, False, True, False)

    hooks_wiring.uninstall_debug_hook(provider, path)
    after = json.loads(Path(path).read_text(encoding="utf-8"))
    assert ("regin-debug" in after, "regin" in after) == (False, True)


def test_agy_hooks_detects_and_repairs_command_timeout_duplicate_and_shape_drift(agy):
    provider, path = agy
    hooks_wiring.install_hook_manager(provider, path)
    data = json.loads(Path(path).read_text(encoding="utf-8"))

    # Drift SessionStart into grouped shape, drift PreToolUse timeout, duplicate Stop
    data["regin"]["SessionStart"] = [{"matcher": "*", "hooks": data["regin"]["SessionStart"]}]
    data["regin"]["PreToolUse"][0]["hooks"][0]["timeout"] = 5
    data["regin"]["Stop"].append(dict(data["regin"]["Stop"][0]))
    Path(path).write_text(json.dumps(data), encoding="utf-8")

    st = hooks_wiring.wiring_status(provider, path)
    assert st["hook_manager"]["stale"] is True
    assert set(st["hook_manager"]["stale_events"]) == {"SessionStart", "PreToolUse", "Stop"}
    assert st["hook_manager"]["timeout_drift_events"] == ["PreToolUse"]

    repaired = hooks_wiring.install_hook_manager(provider, path)
    assert repaired["ok"] is True
    assert hooks_wiring.wiring_status(provider, path)["hook_manager"]["stale"] is False


def test_agy_hooks_foreign_checkout_and_adopt(agy):
    provider, path = agy
    foreign_cmd = "/other/regin/.venv/bin/python -P -m hook_manager PreToolUse --agent-type agy"
    Path(path).write_text(json.dumps({
        "my-lint": {"Stop": [{"type": "command", "command": "lint"}]},
        "regin": {
            "PreToolUse": [{"matcher": "*", "hooks": [{"type": "command", "command": foreign_cmd, "timeout": 60}]}]
        },
    }), encoding="utf-8")

    st = hooks_wiring.wiring_status(provider, path)
    assert st["hook_manager"]["installed"] is False
    assert st["hook_manager"]["foreign_events"] == ["PreToolUse"]
    assert st["hook_manager"]["foreign_roots"] == ["/other/regin"]

    res = hooks_wiring.adopt_hook_manager(provider, path)
    assert res["ok"] is True
    assert res["adopted"] == 1
    st_after = hooks_wiring.wiring_status(provider, path)
    assert st_after["hook_manager"]["installed"] is True
    assert st_after["hook_manager"]["foreign_events"] == []
    assert st_after["hook_manager"]["stale"] is False
    assert "my-lint" in json.loads(Path(path).read_text(encoding="utf-8"))


def test_agy_hooks_zero_byte_and_unreadable_json(agy):
    provider, path = agy
    # 0-byte file initializes cleanly
    Path(path).write_text("", encoding="utf-8")
    r_ok = hooks_wiring.install_hook_manager(provider, path)
    assert r_ok["ok"] is True

    # Invalid JSON is refused without overwriting
    Path(path).write_text("{broken json,", encoding="utf-8")
    for fn in (
        hooks_wiring.install_hook_manager,
        hooks_wiring.uninstall_hook_manager,
        hooks_wiring.install_debug_hook,
        hooks_wiring.uninstall_debug_hook,
        hooks_wiring.adopt_hook_manager,
    ):
        res = fn(provider, path)
        assert res["ok"] is False
        assert "not valid JSON" in res["msg"]
    assert Path(path).read_text(encoding="utf-8") == "{broken json,"


def test_agy_hooks_malformed_event_is_scoped_per_group(agy):
    provider, path = agy
    hooks_wiring.install_hook_manager(provider, path)
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    data["regin-debug"] = {"PreToolUse": "not-a-list"}
    Path(path).write_text(json.dumps(data), encoding="utf-8")

    st = hooks_wiring.wiring_status(provider, path)
    assert st["hook_manager"]["malformed_events"] == []
    assert st["debug"]["malformed_events"] == ["PreToolUse"]


# ── R2: payload normalization & tool alias map ───────────────


def test_agy_session_start_and_stop_field_rewrites():
    p_start = HookPayload.from_stdin_json(
        "SessionStart",
        {
            "provider_id": "agy",
            "hookEventName": "SessionStart",
            "conversationId": "conv-abc",
            "modelName": "gemini-4-neon-high",
        },
    )
    assert p_start.event == "SessionStart"
    assert p_start.session_id == "conv-abc"
    assert p_start.raw["model"] == "gemini-4-neon-high"

    p_stop = HookPayload.from_stdin_json(
        "Stop",
        {
            "provider_id": "agy",
            "hookEventName": "Stop",
            "conversationId": "conv-abc",
            "terminationReason": "end_turn",
            "continuationActive": True,
        },
    )
    assert p_stop.event == "Stop"
    assert p_stop.session_id == "conv-abc"
    assert p_stop.raw["termination_reason"] == "end_turn"
    assert p_stop.raw["continuation_active"] is True


def test_agy_pre_invocation_omitted_num_defaults_to_zero():
    p = HookPayload.from_stdin_json(
        "PreInvocation",
        {
            "provider_id": "agy",
            "conversationId": "conv-zero",
            "lastUserInput": "Hello world",
        },
    )
    assert p.event == "UserPromptSubmit"
    assert p.skip_dispatch is False
    assert p.session_id == "conv-zero"
    assert p.prompt == "Hello world"


@pytest.mark.parametrize(
    "raw_name,raw_args,expected_name,expected_subset",
    [
        ("run_command", {"CommandLine": "pytest -q"}, "Bash", {"command": "pytest -q"}),
        ("read_file", {"Path": "/a/b.py", "StartLine": 10}, "Read", {"file_path": "/a/b.py", "offset": 10}),
        ("view_file", {"AbsolutePath": "/a/c.py", "StartLine": 5}, "Read", {"file_path": "/a/c.py", "offset": 5}),
        (
            "edit_file",
            {"Path": "/a/b.py", "Target": "old", "Replacement": "new"},
            "Edit",
            {"file_path": "/a/b.py", "old_string": "old", "new_string": "new"},
        ),
        (
            "replace_file_content",
            {"TargetFile": "/a/b.py", "Target": "a", "Replacement": "b"},
            "Edit",
            {"file_path": "/a/b.py", "old_string": "a", "new_string": "b"},
        ),
        (
            "multi_replace_file_content",
            {"TargetFile": "/a/b.py"},
            "Edit",
            {"file_path": "/a/b.py"},
        ),
        (
            "write_file",
            {"Path": "/a/new.py", "Content": "x = 1"},
            "Write",
            {"file_path": "/a/new.py", "content": "x = 1"},
        ),
        (
            "write_to_file",
            {"TargetFile": "/a/new2.py", "CodeContent": "y = 2"},
            "Write",
            {"file_path": "/a/new2.py", "content": "y = 2"},
        ),
        (
            "grep_search",
            {"Query": "foo", "SearchPath": "/repo"},
            "Grep",
            {"pattern": "foo", "path": "/repo"},
        ),
        (
            "find_by_name",
            {"Pattern": "*.py", "SearchDirectory": "/repo"},
            "Glob",
            {"pattern": "*.py", "path": "/repo"},
        ),
        (
            "invoke_subagent",
            {"Prompt": "inspect tests", "Role": "Verifier"},
            "Agent",
            {"prompt": "inspect tests", "description": "Verifier"},
        ),
        (
            "ask_question",
            {"questions": [{"question": "Pick one?", "options": ["A", "B"]}]},
            "AskUserQuestion",
            {"questions": [{"question": "Pick one?", "options": ["A", "B"]}]},
        ),
    ],
)
def test_agy_tool_call_normalization_table(raw_name, raw_args, expected_name, expected_subset):
    payload = HookPayload.from_stdin_json(
        "PreToolUse",
        {
            "provider_id": "agy",
            "conversationId": "conv-tools",
            "toolCall": {"id": "tc-1", "name": raw_name, "args": raw_args},
        },
    )
    assert payload.tool_name == expected_name
    assert payload.raw["tool_use_id"] == "tc-1"
    for k, v in expected_subset.items():
        assert payload.tool_input[k] == v


def test_agy_call_mcp_tool_strips_tool_summary():
    payload = HookPayload.from_stdin_json(
        "PreToolUse",
        {
            "provider_id": "agy",
            "conversationId": "conv-mcp",
            "toolCall": {
                "id": "tc-mcp",
                "name": "call_mcp_tool",
                "args": {
                    "ServerName": "memory",
                    "ToolName": "recall",
                    "Arguments": {
                        "query": "hooks",
                        "toolSummary": "Search memory",
                    },
                },
            },
        },
    )
    assert payload.tool_name == "mcp__memory__recall"
    assert payload.tool_input == {"query": "hooks"}
    assert "toolSummary" not in payload.tool_input


def test_agy_post_tool_use_error_routes_to_post_tool_use_failure(monkeypatch):
    emitted: list[dict] = []
    monkeypatch.setattr(hook_plugin, "post_span", lambda **kwargs: emitted.append(kwargs))

    # Empty/absent error stays PostToolUse
    p_ok = HookPayload.from_stdin_json(
        "PostToolUse",
        {
            "provider_id": "agy",
            "conversationId": "conv-err",
            "toolCall": {"id": "tc-ok", "name": "run_command", "args": {"CommandLine": "ls"}},
            "error": "",
        },
    )
    assert p_ok.event == "PostToolUse"

    # Non-empty error routes to PostToolUseFailure and still outputs {} with exit 0
    failure_handler = Handler(
        name="post_tool_failure",
        events=["PostToolUseFailure"],
        kind="trace",
        fn=post_tool_failure.handle,
    )
    rc, out = _run_agy(
        "PostToolUse",
        {
            "hookEventName": "PostToolUse",
            "conversationId": "conv-err",
            "toolCall": {"id": "tc-fail", "name": "run_command", "args": {"CommandLine": "false"}},
            "error": "command exited with status 1",
        },
        [failure_handler],
    )
    assert rc == 0
    assert out == {}
    assert len(emitted) == 1
    assert emitted[0]["name"] == "tool.failure"
    assert emitted[0]["attributes"]["tool_name"] == "Bash"
    assert emitted[0]["attributes"]["tool_use_id"] == "tc-fail"
    assert emitted[0]["attributes"]["error"] == "command exited with status 1"


# ── R3, I1, I3: strict protojson stdout serializer ───────────


@pytest.mark.parametrize(
    "event,resp,raw,expected",
    [
        ("PreToolUse", HookResponse(permission_decision="deny", permission_reason="nope"), None,
         {"decision": "deny", "reason": "nope"}),
        ("PreToolUse", HookResponse(decision="block", decision_reason="blocked"), None,
         {"decision": "deny", "reason": "blocked"}),
        ("PreToolUse", HookResponse(permission_decision="ask", permission_reason="confirm?"), None,
         {"decision": "ask", "reason": "confirm?"}),
        ("PreToolUse", HookResponse(updated_input={"CommandLine": "safe"}), None,
         {"decision": "allow", "overwrite": {"CommandLine": "safe"}}),
        ("PreToolUse", HookResponse(suppress_output=True), None, {}),
        ("PostToolUse", HookResponse(suppress_output=True, additional_context="ctx"), None, {}),
        ("PostToolUseFailure", HookResponse(suppress_output=True, additional_context="err"), None, {}),
        ("SessionStart", HookResponse(additional_context="remember X"), None,
         {"injectSteps": [{"systemMessage": {"systemMessage": "remember X"}}]}),
        ("PreInvocation", HookResponse(additional_context="remember X"), None,
         {"injectSteps": [{"systemMessage": {"systemMessage": "remember X"}}]}),
        ("UserPromptSubmit", HookResponse(additional_context="remember X"), None,
         {"injectSteps": [{"systemMessage": {"systemMessage": "remember X"}}]}),
        ("SessionStart", HookResponse(decision="block", decision_reason="forbidden"), None,
         {"injectSteps": [{"errorMessage": {"userMessage": "forbidden"}}], "terminationBehavior": "terminate"}),
        ("PreInvocation", HookResponse(decision="block", decision_reason="forbidden"), None,
         {"injectSteps": [{"errorMessage": {"userMessage": "forbidden"}}], "terminationBehavior": "terminate"}),
        ("UserPromptSubmit", HookResponse(decision="block", decision_reason="forbidden"), None,
         {"injectSteps": [{"errorMessage": {"userMessage": "forbidden"}}], "terminationBehavior": "terminate"}),
        ("SessionStart", HookResponse(suppress_output=True), None, {}),
        ("Stop", HookResponse(decision="block", decision_reason="keep going"),
         {"continuation_active": False}, {"decision": "continue", "reason": "keep going"}),
        ("Stop", HookResponse(decision="block", decision_reason="keep going"),
         {"continuation_active": True}, {}),
        ("Stop", HookResponse(suppress_output=True), {}, {}),
    ],
)
def test_agy_stdout_serializer_full_matrix(event, resp, raw, expected):
    out = agy_response_to_json(event, resp, raw=raw)
    assert out == expected
    assert "suppressOutput" not in out


def test_agy_runner_stop_respects_continuation_active_and_exits_zero():
    blocker = Handler(
        name="stop_blocker",
        events=["Stop"],
        kind="gate",
        fn=lambda _p: HookResponse(decision="block", decision_reason="finish tests", exit_code=2),
    )

    rc1, out1 = _run_agy(
        "Stop",
        {"conversationId": "c1", "continuationActive": False},
        [blocker],
    )
    assert rc1 == 0
    assert out1 == {"decision": "continue", "reason": "finish tests"}

    rc2, out2 = _run_agy(
        "Stop",
        {"conversationId": "c1", "continuationActive": True},
        [blocker],
    )
    assert rc2 == 0
    assert out2 == {}


def test_agy_runner_session_start_injects_context_and_blocks_with_exit_zero():
    ctx_handler = Handler(
        name="ctx",
        events=["SessionStart"],
        kind="enrich",
        fn=lambda _p: HookResponse(additional_context="hello context", suppress_output=True),
    )
    rc, out = _run_agy("SessionStart", {"conversationId": "c1"}, [ctx_handler])
    assert rc == 0
    assert out == {"injectSteps": [{"systemMessage": {"systemMessage": "hello context"}}]}

    block_handler = Handler(
        name="blk",
        events=["UserPromptSubmit"],
        kind="gate",
        fn=lambda _p: HookResponse(decision="block", decision_reason="denied prompt", exit_code=2),
    )
    rc2, out2 = _run_agy(
        "PreInvocation",
        {"conversationId": "c1", "invocationNum": 0, "lastUserInput": "do bad"},
        [block_handler],
    )
    assert rc2 == 0
    assert out2 == {
        "injectSteps": [{"errorMessage": {"userMessage": "denied prompt"}}],
        "terminationBehavior": "terminate",
    }
