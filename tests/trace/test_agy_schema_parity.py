"""Antigravity (`agy`) payload-schema parity.

Antigravity's hook payloads arrive in camelCase protojson with common system
metadata (`conversationId`, `workspacePaths`, `transcriptPath`,
`artifactDirectoryPath`, `modelName`, `lastUserInput`, `hookEventName`, `cwd`)
plus `toolCall` / `stepIdx` on tool events. `HookPayload.from_stdin_json`
normalizes these onto canonical regin fields and tool names, and
`lib/trace/payload_schemas/agy/` + `_SCHEMA_PARENT['agy'] = 'claude'` validate
the normalized payloads.

This suite pins every `agy` hook event, core mapped tool, unmapped built-in
tool, lineage fallback, ratify path, and end-to-end `runner.run` ->
`trace_payload.handle` flow to zero false drift while ensuring genuine drift
still surfaces under `agent='agy'`.
"""

from __future__ import annotations

import io
import json
import sqlite3
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from hook_manager import runner
from hook_manager.core import Handler, HookPayload, _normalize_payload
from hook_manager.handlers import trace_payload
from lib import hook_plugin
from lib import settings as settings_mod
import lib.orm.engine as _engine
from lib.trace.payload_validation import (
    _load_schema,
    finding_still_applies,
    validate,
    validate_event,
)


_AGY_SCHEMA_DIR = (
    Path(__file__).resolve().parents[2] / "lib" / "trace" / "payload_schemas" / "agy"
)

_COMMON = {
    "conversationId": "ec33ebf9-0cba-4100-8142-c61503f6c587",
    "workspacePaths": ["/repo"],
    "transcriptPath": "/home/u/.gemini/antigravity-cli/brain/ec33ebf9/transcript.jsonl",
    "artifactDirectoryPath": "/home/u/.gemini/antigravity-cli/brain/ec33ebf9",
    "modelName": "gemini-4-neon-high",
    "lastUserInput": "Fix the failing unit test",
    "cwd": "/repo",
    "agent_type": "agy",
    "provider_id": "agy",
}


@pytest.fixture(autouse=True)
def _isolated_overlay(tmp_path, monkeypatch):
    monkeypatch.setattr(settings_mod.settings, "payload_schemas_overlay_dir", tmp_path)
    monkeypatch.setattr(settings_mod.settings, "diagnostics_enabled", True)
    hook_plugin.set_active_agent_type(None)
    _load_schema.cache_clear()
    yield tmp_path
    hook_plugin.set_active_agent_type(None)
    _load_schema.cache_clear()


def _tool_payload(
    name: str,
    args: dict,
    *,
    event: str = "PostToolUse",
    extra: dict | None = None,
) -> dict:
    data = {
        **_COMMON,
        "hookEventName": event,
        "stepIdx": 5,
        "toolCall": {"id": "call_1", "name": name, "args": args},
    }
    if extra:
        data.update(extra)
    return data


def _drift_for_raw(event_hint: str, raw: dict) -> list:
    payload = HookPayload.from_stdin_json(event_hint, raw)
    agent = payload.resolved_provider.provider_id
    if payload.event == "PostToolUse":
        return validate(payload.tool_name, payload.raw, agent=agent)
    return validate_event(payload.event, payload.raw, agent=agent)


# ── PostToolUse payloads: core mapped tools ──────────────────────────

_MAPPED_TOOL_CASES = [
    (
        "run_command",
        {
            "CommandLine": "pytest -q",
            "WaitMsBeforeAsync": 5000,
            "toolSummary": "Run unit tests",
            "IsDaemon": False,
            "NotificationTimeoutSeconds": 30,
        },
        None,
    ),
    (
        "run_command_empty_error",
        {"CommandLine": "ls -la"},
        {"error": ""},
    ),
    (
        "read_file",
        {
            "Path": "/repo/app.py",
            "StartLine": 1,
            "EndLine": 100,
            "ByteOffset": 0,
            "ImageOptions": {"MediaResolution": "high"},
        },
        None,
    ),
    (
        "view_file",
        {"AbsolutePath": "/repo/app.py", "StartLine": 10, "EndLine": 50},
        None,
    ),
    (
        "edit_file",
        {"Path": "/repo/app.py", "Target": "old", "Replacement": "new"},
        None,
    ),
    (
        "edit_file_multi",
        {
            "Path": "/repo/app.py",
            "Edits": [
                {"Target": "a", "Replacement": "b"},
                {"Target": "c", "Replacement": "d"},
            ],
        },
        None,
    ),
    (
        "replace_file_content",
        {
            "TargetFile": "/repo/app.py",
            "Target": "a",
            "Replacement": "b",
            "StartLine": 1,
            "EndLine": 5,
            "AllowMultiple": False,
        },
        None,
    ),
    (
        "multi_replace_file_content",
        {
            "TargetFile": "/repo/app.py",
            "ReplacementChunks": [{"StartLine": 1, "EndLine": 2, "ReplacementContent": "x"}],
            "Instruction": "update imports",
        },
        None,
    ),
    (
        "write_file",
        {
            "Path": "/repo/new.py",
            "Content": "print(1)\n",
            "Overwrite": True,
            "Append": False,
            "ArtifactMetadata": {
                "Summary": "summary",
                "UserFacing": True,
                "RequestFeedback": False,
            },
        },
        None,
    ),
    (
        "write_to_file",
        {"TargetFile": "/repo/new2.py", "CodeContent": "x = 1\n", "Overwrite": True},
        None,
    ),
    (
        "grep_search",
        {
            "Query": "def validate",
            "SearchPath": "/repo/lib",
            "Includes": ["*.py"],
            "MatchPerLine": True,
            "CaseInsensitive": False,
        },
        None,
    ),
    (
        "find_by_name",
        {
            "Pattern": "*.py",
            "SearchDirectory": "/repo",
            "Extensions": ["py"],
            "Excludes": [".venv"],
            "MaxDepth": 4,
        },
        None,
    ),
    (
        "invoke_subagent",
        {
            "TypeName": "research",
            "Role": "Codebase Researcher",
            "Prompt": "Inspect payload validation",
            "Model": "inherit",
            "Workspace": "inherit",
        },
        None,
    ),
    (
        "ask_question",
        {
            "questions": [
                {
                    "question": "Which option?",
                    "options": ["Option A", "Option B"],
                    "is_multi_select": False,
                }
            ]
        },
        None,
    ),
    (
        "update_steps",
        {
            "steps": [
                {"title": "Add schemas", "status": "in_progress"},
                {"title": "Run tests", "status": "pending"},
            ]
        },
        None,
    ),
    (
        "search_web",
        {"query": "json schema draft 2020-12", "domain": "json-schema.org"},
        None,
    ),
    (
        "call_mcp_tool",
        {
            "ServerName": "memory",
            "ToolName": "recall",
            "Arguments": {"query": "schema drift", "toolSummary": "Search memory"},
        },
        None,
    ),
    (
        "call_mcp_tool_fallback",
        {"Arguments": {"query": "missing server name"}},
        None,
    ),
]


def _raw_tool_name(case_id: str) -> str:
    return {
        "run_command_empty_error": "run_command",
        "edit_file_multi": "edit_file",
        "call_mcp_tool_fallback": "call_mcp_tool",
    }.get(case_id, case_id)


@pytest.mark.parametrize(
    "case_id,args,extra",
    _MAPPED_TOOL_CASES,
    ids=[c[0] for c in _MAPPED_TOOL_CASES],
)
def test_agy_mapped_tool_post_tool_use_validates_clean(case_id, args, extra):
    raw = _tool_payload(_raw_tool_name(case_id), args, extra=extra)
    findings = _drift_for_raw("PostToolUse", raw)
    assert findings == [], [
        (f.drift_kind, f.field_path, f.actual_sample) for f in findings
    ]


# ── PostToolUse payloads: unmapped built-in agy tools ────────────────

_BUILTIN_TOOL_CASES = [
    ("manage_task", {"Action": "status", "TaskId": "task-1"}),
    (
        "define_subagent",
        {
            "Name": "verifier",
            "Description": "Read-only verifier",
            "SystemPrompt": "Check everything",
            "EnableWriteTools": False,
            "EnableSubagentTools": False,
            "EnableMCPTools": False,
        },
    ),
    ("manage_subagents", {"Action": "list", "ConversationIds": ["c-1"]}),
    ("send_message", {"Recipient": "c-1", "Message": "Done"}),
    (
        "schedule",
        {
            "Prompt": "Check build",
            "DurationSeconds": 60,
            "TimerCondition": "any",
            "IsDaemon": False,
        },
    ),
    (
        "run_workflow",
        {
            "Description": "Fan out review",
            "Script": "print('ok')",
            "Args": {"branch": "master"},
            "Cwd": "/repo",
            "WaitMsBeforeAsync": 5000,
        },
    ),
    (
        "swarm",
        {
            "action": "add",
            "name": "worker",
            "brief": "Do work",
            "workspace": "share",
            "n": 2,
        },
    ),
]


@pytest.mark.parametrize(
    "tool_name,args",
    _BUILTIN_TOOL_CASES,
    ids=[c[0] for c in _BUILTIN_TOOL_CASES],
)
def test_agy_builtin_tool_post_tool_use_validates_clean(tool_name, args):
    raw = _tool_payload(tool_name, args)
    findings = _drift_for_raw("PostToolUse", raw)
    assert findings == [], [
        (f.drift_kind, f.field_path, f.actual_sample) for f in findings
    ]


# ── Hook-event payloads ──────────────────────────────────────────────

_HOOK_EVENT_CASES = [
    (
        "SessionStart",
        {**_COMMON, "hookEventName": "SessionStart"},
    ),
    (
        "PreInvocation",
        {
            **_COMMON,
            "hookEventName": "PreInvocation",
            "invocationNum": 0,
            "initialNumSteps": 4,
        },
    ),
    (
        "PostInvocation",
        {
            **_COMMON,
            "hookEventName": "PostInvocation",
            "invocationNum": 1,
            "initialNumSteps": 6,
        },
    ),
    (
        "PreToolUse",
        _tool_payload("run_command", {"CommandLine": "git status"}, event="PreToolUse"),
    ),
    (
        "PostToolUse",
        _tool_payload(
            "run_command",
            {"CommandLine": "false"},
            event="PostToolUse",
            extra={"error": "exit status 1"},
        ),
    ),
    (
        "Stop",
        {
            **_COMMON,
            "hookEventName": "Stop",
            "executionNum": 1,
            "terminationReason": "NO_TOOL_CALL",
            "error": "",
            "fullyIdle": True,
            "continuationActive": False,
        },
    ),
]


@pytest.mark.parametrize(
    "event_hint,raw",
    _HOOK_EVENT_CASES,
    ids=[
        "SessionStart",
        "PreInvocation->UserPromptSubmit",
        "PostInvocation",
        "PreToolUse",
        "PostToolUse(error)->PostToolUseFailure",
        "Stop",
    ],
)
def test_agy_hook_event_validates_clean(event_hint, raw):
    findings = _drift_for_raw(event_hint, raw)
    assert findings == [], [
        (f.drift_kind, f.field_path, f.actual_sample) for f in findings
    ]


def test_agy_direct_pre_invocation_event_validates_clean():
    """Calling validate_event('PreInvocation', ..., agent='agy') directly
    (before PreInvocation -> UserPromptSubmit rewriting) also validates clean."""
    norm = _normalize_payload(
        {
            **_COMMON,
            "hookEventName": "PreInvocation",
            "invocationNum": 1,
            "initialNumSteps": 10,
        }
    )
    assert validate_event("PreInvocation", norm, agent="agy") == []


# ── End-to-end runner + trace_payload handler ────────────────────────


def test_agy_runner_trace_payload_records_zero_drift(tmp_path, monkeypatch):
    """Full hook_manager.runner.run -> trace_payload.handle pipeline with
    diagnostics enabled produces zero rows in payload_schema_drift."""
    conn = sqlite3.connect(_engine.DB_PATH)
    conn.execute("DELETE FROM payload_schema_drift")
    conn.commit()
    try:
        log_path = tmp_path / "hook-payloads.jsonl"
        monkeypatch.setattr(trace_payload, "_log_path", lambda provider=None: str(log_path))
        monkeypatch.setattr(
            runner, "_error_log_path", lambda payload=None: str(tmp_path / "errors.jsonl")
        )
        handler = Handler(
            name="trace_payload",
            events=["*"],
            kind="trace",
            fn=trace_payload.handle,
        )

        # Strip pre-injected provider_id/agent_type so runner.run stamps them itself.
        wire_common = {
            k: v for k, v in _COMMON.items() if k not in ("agent_type", "provider_id")
        }
        events = [
            ("SessionStart", {**wire_common, "hookEventName": "SessionStart"}),
            (
                "PreInvocation",
                {
                    **wire_common,
                    "hookEventName": "PreInvocation",
                    "invocationNum": 0,
                    "initialNumSteps": 0,
                },
            ),
            (
                "PreToolUse",
                {
                    **wire_common,
                    "hookEventName": "PreToolUse",
                    "stepIdx": 2,
                    "toolCall": {
                        "id": "call-1",
                        "name": "run_command",
                        "args": {"CommandLine": "pytest -q", "toolSummary": "Run tests"},
                    },
                },
            ),
            (
                "PostToolUse",
                {
                    **wire_common,
                    "hookEventName": "PostToolUse",
                    "stepIdx": 2,
                    "toolCall": {
                        "id": "call-1",
                        "name": "run_command",
                        "args": {"CommandLine": "pytest -q", "toolSummary": "Run tests"},
                    },
                },
            ),
            (
                "PostToolUse",
                {
                    **wire_common,
                    "hookEventName": "PostToolUse",
                    "stepIdx": 3,
                    "error": "exit status 1",
                    "toolCall": {
                        "id": "call-2",
                        "name": "read_file",
                        "args": {"Path": "/missing.py"},
                    },
                },
            ),
            (
                "Stop",
                {
                    **wire_common,
                    "hookEventName": "Stop",
                    "executionNum": 0,
                    "terminationReason": "NO_TOOL_CALL",
                    "fullyIdle": True,
                    "continuationActive": False,
                },
            ),
        ]
        for hint, data in events:
            buf = io.StringIO()
            rc = runner.run(hint, [handler], json.dumps(data), buf, agent_type="agy")
            assert rc == 0
            assert json.loads(buf.getvalue()) == {}

        rows = conn.execute(
            "SELECT agent, subject_kind, tool_name, drift_kind, field_path "
            "FROM payload_schema_drift"
        ).fetchall()
        assert rows == []
        assert len(log_path.read_text(encoding="utf-8").splitlines()) == len(events)
    finally:
        conn.execute("DELETE FROM payload_schema_drift")
        conn.commit()
        conn.close()


# ── Alias-pop, lineage, drift detection, ratify, and reconcile ───────


def test_normalization_drops_redundant_agy_aliases():
    norm = _normalize_payload(
        _tool_payload("run_command", {"CommandLine": "ls"})
    )
    for dropped in (
        "conversationId",
        "conversation_id",
        "modelName",
        "model_name",
        "lastUserInput",
        "last_user_input",
        "toolCall",
        "tool_call",
    ):
        assert dropped not in norm
    assert norm["session_id"] == _COMMON["conversationId"]
    assert norm["model"] == _COMMON["modelName"]
    assert norm["prompt"] == _COMMON["lastUserInput"]
    assert norm["tool_use_id"] == "call_1"
    assert norm["tool_name"] == "run_command"


def test_agy_inherits_claude_schema_for_unoverridden_tool():
    """Tools without an agy override (e.g. WebFetch) inherit claude's baseline
    via _SCHEMA_PARENT['agy'] = 'claude' and still accept agy's common envelope."""
    clean = _tool_payload("WebFetch", {"url": "https://example.com", "prompt": "read"})
    assert _drift_for_raw("PostToolUse", clean) == []

    drifted = _tool_payload(
        "WebFetch",
        {"url": "https://example.com", "prompt": "read", "agy_surprise": 123},
    )
    findings = _drift_for_raw("PostToolUse", drifted)
    assert {(f.agent, f.drift_kind, f.field_path) for f in findings} == {
        ("agy", "unknown_field", "tool_input.agy_surprise"),
    }


def test_agy_real_drift_still_surfaces():
    # Unknown field inside tool_input
    drifted_tool = _tool_payload(
        "run_command", {"CommandLine": "ls", "surpriseFlag": True}
    )
    tool_findings = _drift_for_raw("PostToolUse", drifted_tool)
    assert {(f.agent, f.drift_kind, f.field_path) for f in tool_findings} == {
        ("agy", "unknown_field", "tool_input.surprise_flag"),
    }

    # Unknown top-level field on hook event
    drifted_stop = {
        **_COMMON,
        "hookEventName": "Stop",
        "terminationReason": "NO_TOOL_CALL",
        "unexpectedMeta": "hello",
    }
    stop_findings = _drift_for_raw("Stop", drifted_stop)
    assert {
        (f.agent, f.subject_kind, f.drift_kind, f.field_path) for f in stop_findings
    } == {
        ("agy", "hook_event", "unknown_field", "unexpected_meta"),
    }

    # Unknown tool & unknown event
    unknown_tool = _drift_for_raw("PostToolUse", _tool_payload("BrandNewAgyTool", {}))
    assert [(f.agent, f.drift_kind) for f in unknown_tool] == [("agy", "unknown_tool")]

    unknown_event = validate_event("NoSuchAgyEvent", {"hook_event_name": "NoSuchAgyEvent"}, agent="agy")
    assert [(f.agent, f.subject_kind, f.drift_kind) for f in unknown_event] == [
        ("agy", "hook_event", "unknown_event"),
    ]


def test_claude_hook_envelope_not_loosened_by_agy():
    """agy's provider-specific common fields must not leak into claude's envelope."""
    payload = {
        "hook_event_name": "Stop",
        "session_id": "s1",
        "transcript_path": "/tmp/t.jsonl",
        "cwd": "/repo",
        "workspace_paths": ["/repo"],
    }
    findings = validate_event("Stop", payload, agent="claude")
    assert any(
        f.drift_kind == "unknown_field" and f.field_path == "workspace_paths"
        for f in findings
    )


def test_agy_ratify_writes_to_agy_overlay_without_claude_versions(_isolated_overlay):
    from web.blueprints.schema_drift import _apply_ratify_to_schema

    drift = {
        "id": 1,
        "agent": "agy",
        "subject_kind": "tool",
        "tool_name": "Bash",
        "drift_kind": "unknown_field",
        "field_path": "tool_input.custom_agy_opt",
        "sample_value": '"v"',
        "claude_version": None,
    }
    _apply_ratify_to_schema(drift)

    overlay_path = _isolated_overlay / "agy" / "Bash.schema.json"
    assert overlay_path.is_file()
    overlay = json.loads(overlay_path.read_text())
    assert "custom_agy_opt" in overlay["properties"]["tool_input"]["properties"]
    assert "x-claude-versions" not in overlay
    assert not (_isolated_overlay / "claude" / "Bash.schema.json").exists()

    _load_schema.cache_clear()
    drifted = _tool_payload("run_command", {"CommandLine": "ls", "customAgyOpt": "v"})
    assert _drift_for_raw("PostToolUse", drifted) == []


def test_finding_still_applies_reconciles_old_agy_drift():
    assert finding_still_applies("agy", "Bash", "tool", "unknown_tool", "(root)", "{}") is False
    assert (
        finding_still_applies("agy", "PreInvocation", "hook_event", "unknown_event", "(root)", "{}")
        is False
    )
    assert (
        finding_still_applies("agy", "Bash", "tool", "unknown_field", "workspace_paths", '["/r"]')
        is False
    )
    assert (
        finding_still_applies("agy", "Stop", "hook_event", "unknown_field", "workspace_paths", '["/r"]')
        is False
    )
    assert (
        finding_still_applies("agy", "Bash", "tool", "unknown_field", "tool_input.real_new_field", '"x"')
        is True
    )


def test_all_committed_agy_schemas_are_valid_draft_202012():
    schema_files = sorted(_AGY_SCHEMA_DIR.rglob("*.schema.json"))
    assert len(schema_files) >= 15
    for path in schema_files:
        schema = json.loads(path.read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(schema)
        assert schema.get("additionalProperties") is True, f"{path.name} missing additionalProperties: true"
        assert "x-claude-versions" not in schema, f"{path.name} should not carry x-claude-versions"
