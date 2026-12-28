"""Feature #231 S4 — `agy acp` launch capabilities, mode resolution,
`session/resume` + workspace guard, `elicitation/create` + `interaction_*`
parks, and post-turn `conversations/<id>.db` `step_type=17` error detection
(R4, I7).
"""

from __future__ import annotations

import json
import sqlite3
import sys
import time
from pathlib import Path

import pytest

from lib import agent_sdk
from lib.agent_acp import registry as acp_registry
from lib.agent_acp.launcher import LaunchRefused, launch_run
from lib.agent_messages import blockers
from lib.providers import launch_caps
from lib.providers.agy import AgyProvider

FAKE = str(Path(__file__).parent / "fake_acp_server.py")
WAIT = 20

AGY_SESSION_DEFAULT_ONLY = {
    "modes": {
        "currentModeId": "default",
        "availableModes": [{"id": "default", "name": "Default"}],
    },
    "configOptions": [
        {
            "id": "model",
            "category": "model",
            "type": "select",
            "currentValue": "gemini-4-neon",
            "options": [
                {"value": "gemini-4-neon", "name": "Gemini Neon"},
                {"value": "gemini-4-carbon", "name": "Gemini Carbon"},
            ],
        },
        {
            "id": "thought_level",
            "category": "thought_level",
            "type": "select",
            "currentValue": "high",
            "options": [
                {"value": "low", "name": "Low"},
                {"value": "high", "name": "High"},
            ],
        },
    ],
}

AGY_SESSION_WITH_AUTO = {
    **AGY_SESSION_DEFAULT_ONLY,
    "modes": {
        "currentModeId": "default",
        "availableModes": [
            {"id": "default", "name": "Default"},
            {"id": "auto", "name": "Auto"},
            {"id": "plan", "name": "Plan"},
        ],
    },
}


@pytest.fixture(autouse=True)
def _close_live_runs():
    yield
    for handle in list(acp_registry._handles.values()):
        handle.close()


@pytest.fixture
def spans(monkeypatch):
    posted: list[dict] = []
    monkeypatch.setattr(
        "lib.hook_plugin.post_span", lambda **span: posted.append(span) or True
    )
    monkeypatch.setattr(
        "lib.agent_messages.event_notify.notify_permission_request",
        lambda **_kw: True,
    )
    monkeypatch.setattr(
        "lib.agent_messages.event_notify.resolve_permission",
        lambda _trace_id: None,
    )
    return posted


def _until(cond, timeout=WAIT, what="condition"):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        val = cond()
        if val:
            return val
        time.sleep(0.05)
    pytest.fail(f"timed out waiting for {what}")


def _wire_messages(record: Path) -> list[dict]:
    if not record.exists():
        return []
    return [json.loads(line) for line in record.read_text().splitlines() if line.strip()]


def _requests(record: Path, method: str) -> list[dict]:
    return [m for m in _wire_messages(record) if m.get("method") == method]


def _reply_for(record: Path, msg_id: str) -> dict:
    _until(
        lambda: any(
            m.get("id") == msg_id and "method" not in m
            for m in _wire_messages(record)
        ),
        what=f"reply for {msg_id}",
    )
    return next(
        m["result"]
        for m in _wire_messages(record)
        if m.get("id") == msg_id and "method" not in m
    )


def _encode_varint(value: int) -> bytes:
    out = bytearray()
    while value > 0x7F:
        out.append((value & 0x7F) | 0x80)
        value >>= 7
    out.append(value)
    return bytes(out)


def _pb_bytes_field(field_num: int, data: bytes) -> bytes:
    return _encode_varint((field_num << 3) | 2) + _encode_varint(len(data)) + data


def _write_workspace_db(db_path: Path, workspace_uri: str) -> None:
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute(
            "CREATE TABLE trajectory_metadata_blob (id TEXT PRIMARY KEY, data BLOB)"
        )
        conn.execute(
            "CREATE TABLE steps ("
            "idx INTEGER PRIMARY KEY, step_type INTEGER NOT NULL DEFAULT 0, "
            "status INTEGER NOT NULL DEFAULT 3, error_details BLOB, step_payload BLOB)"
        )
        blob = _pb_bytes_field(7, workspace_uri.encode("utf-8"))
        conn.execute(
            "INSERT INTO trajectory_metadata_blob (id, data) VALUES ('main', ?)",
            (blob,),
        )
        conn.commit()
    finally:
        conn.close()


# ── Acceptance test 1 (Spec R4, I7) ─────────────────────────────────


def test_agy_acp_launch_mode_and_error_step(tmp_path, tmp_db):
    """Given an ACP mock agent advertising modes ["default"] and models in
    configOptions, when launch_run starts an agy run and the turn ends with
    end_turn after writing step_type=17 to <id>.db, then session/set_mode is
    never called with "yolo" or "auto_edit" and the handle records a failed
    RunOutcome instead of exited.
    """
    conv_dir = tmp_path / "conversations"
    conv_dir.mkdir()
    record = tmp_path / "wire.jsonl"
    provider = AgyProvider(overrides={"transcript_projects_dir": str(conv_dir)})

    handle = launch_run(
        "do work",
        cwd=str(tmp_path),
        model="gemini-4-neon",
        effort="high",
        cmd=[sys.executable, FAKE],
        provider=provider,
        env={
            "FAKE_ACP_RECORD": str(record),
            "FAKE_ACP_SESSION_EXTRA": json.dumps(AGY_SESSION_DEFAULT_ONLY),
            "FAKE_ACP_REJECT_MODES": json.dumps(["yolo", "auto_edit"]),
            "FAKE_ACP_AGY_ERROR_DB_DIR": str(conv_dir),
            "FAKE_ACP_AGY_ERROR_MSG": "QUOTA_EXHAUSTED: 429 rate limited",
        },
    )

    outcome = handle.wait(timeout=WAIT)

    # Mode invariant I7: never "yolo" or "auto_edit".
    modes = [r["params"]["modeId"] for r in _requests(record, "session/set_mode")]
    assert modes == ["default"]
    assert "yolo" not in modes and "auto_edit" not in modes

    # Client capabilities advertise elicitation.form only — never fs/terminal.
    (init_req,) = _requests(record, "initialize")
    client_caps = init_req["params"]["clientCapabilities"]
    assert client_caps == {"elicitation": {"form": {}}}
    assert "fs" not in client_caps and "terminal" not in client_caps

    # session/new passes mcpServers: [] (I7: no duplicate MCP servers).
    (new_req,) = _requests(record, "session/new")
    assert new_req["params"]["mcpServers"] == []

    # Model & effort sent unconditionally even when equal to currentValue.
    config_calls = [
        (r["params"]["configId"], r["params"]["value"])
        for r in _requests(record, "session/set_config_option")
    ]
    assert config_calls == [("model", "gemini-4-neon"), ("thought_level", "high")]

    # Options cached under acp_options/agy.json and surfaced in launch_capabilities.
    assert launch_caps.acp_options_path("agy").is_file()
    caps = provider.launch_capabilities()
    assert [m["id"] for m in caps["models"]] == ["gemini-4-neon", "gemini-4-carbon"]
    assert caps["default_model"] == "gemini-4-neon"
    assert caps["models"][0]["efforts"] == ["low", "high"]

    # Post-turn step_type=17 check settled RunOutcome as failed while keeping
    # the session open and steerable (Axis A).
    assert outcome.status == "failed"
    assert "QUOTA_EXHAUSTED" in outcome.detail
    assert len(handle.turns) == 1
    assert handle.turns[0].status == "failed"
    assert not handle.is_closed
    assert acp_registry.is_owned(handle.trace_id)


# ── Acceptance test 2 (Spec R4) ─────────────────────────────────────


def test_agy_acp_elicitation_park(tmp_path, tmp_db, flask_client, spans):
    """Given a live agy ACP run that sends elicitation/create with properties
    q1 and q1_other, when the operator answers the parked question, the ACP
    client replies with action="accept" and the mapped q1 const value.
    """
    record = tmp_path / "wire.jsonl"
    provider = AgyProvider(overrides={"transcript_projects_dir": str(tmp_path)})
    elicit_params = {
        "elicitationId": "elicit-q1",
        "mode": "form",
        "message": "Clarify target database",
        "requestedSchema": {
            "type": "object",
            "properties": {
                "q1": {
                    "type": "string",
                    "title": "Which database should we use?",
                    "oneOf": [
                        {"const": "sqlite", "title": "SQLite (Recommended)"},
                        {"const": "postgres", "title": "PostgreSQL"},
                        {"const": "__other__", "title": "Other"},
                    ],
                },
                "q1_other": {
                    "type": "string",
                    "title": "Other database",
                },
            },
            "required": ["q1"],
        },
    }

    handle = launch_run(
        "pick db",
        cwd=str(tmp_path),
        cmd=[sys.executable, FAKE],
        provider=provider,
        env={
            "FAKE_ACP_RECORD": str(record),
            "FAKE_ACP_SESSION_EXTRA": json.dumps(AGY_SESSION_DEFAULT_ONLY),
            "FAKE_ACP_ELICITATION": json.dumps(elicit_params),
        },
    )

    _until(lambda: handle.permissions.pending(), what="elicitation park")
    assert agent_sdk.run_phase(handle.trace_id) == "waiting-permission"
    [card] = [c for c in blockers.live_blockers() if c["trace_id"] == handle.trace_id]
    assert card["answerable"] == "question"
    assert card["span_id"] == "elicit-q1"
    assert card["question"] == "Which database should we use?"
    assert [o["label"] for o in card["options"]] == [
        "SQLite (Recommended)",
        "PostgreSQL",
        "Other",
    ]

    # Answering via the bridge HTTP route delivers the mapped const value.
    res = flask_client.post(
        f"/api/sessions/{handle.trace_id}/bridge-answer",
        json={"option_index": 1, "label": "PostgreSQL", "tool_use_id": "elicit-q1"},
    )
    assert res.status_code == 200
    assert res.get_json()["delivered"] is True

    reply = _reply_for(record, "elicit-1")
    assert reply == {"action": "accept", "content": {"q1": "postgres"}}

    _until(lambda: handle.turns, what="turn completion")
    assert handle.turns[0].status == "exited"
    assert not handle.permissions.pending()


# ── Supporting R4 & I7 coverage ─────────────────────────────────────


def test_agy_elicitation_other_text_and_cancel(tmp_path, tmp_db, spans):
    record = tmp_path / "wire.jsonl"
    provider = AgyProvider(overrides={"transcript_projects_dir": str(tmp_path)})
    elicit_params = {
        "elicitationId": "elicit-other",
        "mode": "form",
        "requestedSchema": {
            "type": "object",
            "properties": {
                "q1": {
                    "type": "string",
                    "title": "Pick framework",
                    "oneOf": [
                        {"const": "vue", "title": "Vue"},
                        {"const": "__other__", "title": "Other"},
                    ],
                },
                "q1_other": {"type": "string", "title": "Custom framework"},
            },
        },
    }

    handle = launch_run(
        "pick",
        cwd=str(tmp_path),
        cmd=[sys.executable, FAKE],
        provider=provider,
        env={
            "FAKE_ACP_RECORD": str(record),
            "FAKE_ACP_SESSION_EXTRA": json.dumps(AGY_SESSION_DEFAULT_ONLY),
            "FAKE_ACP_ELICITATION": json.dumps(elicit_params),
        },
    )
    _until(lambda: handle.permissions.pending(), what="elicitation park")

    # Out-of-bounds option_index without text is refused without consuming park.
    ok, _ = agent_sdk.resolve_ask(
        handle.trace_id, [{"option_index": 9}], tool_use_id="elicit-other"
    )
    assert ok is False
    assert handle.permissions.pending()

    # Free-text answer routes into q1_other + maps q1 to __other__.
    ok, _ = agent_sdk.resolve_ask(
        handle.trace_id,
        [{"option_index": 2, "text": "Svelte"}],
        tool_use_id="elicit-other",
    )
    assert ok is True
    assert _reply_for(record, "elicit-1") == {
        "action": "accept",
        "content": {"q1": "__other__", "q1_other": "Svelte"},
    }
    _until(lambda: handle.turns, what="turn completion")

    # Interrupting a parked elicitation replies with action="cancel".
    record2 = tmp_path / "wire2.jsonl"
    handle2 = launch_run(
        "pick2",
        cwd=str(tmp_path),
        cmd=[sys.executable, FAKE],
        provider=provider,
        env={
            "FAKE_ACP_RECORD": str(record2),
            "FAKE_ACP_SESSION_EXTRA": json.dumps(AGY_SESSION_DEFAULT_ONLY),
            "FAKE_ACP_ELICITATION": json.dumps(elicit_params),
        },
    )
    _until(lambda: handle2.permissions.pending(), what="second elicitation park")
    assert agent_sdk.interrupt_run(handle2.trace_id)[0] is True
    assert _reply_for(record2, "elicit-1") == {"action": "cancel"}


def test_agy_interaction_permission_parks_as_question(tmp_path, tmp_db, spans):
    record = tmp_path / "wire.jsonl"
    provider = AgyProvider(overrides={"transcript_projects_dir": str(tmp_path)})
    interaction_params = {
        "options": [
            {"optionId": "opt_a", "name": "Use SQLite", "kind": "allow_once"},
            {"optionId": "opt_b", "name": "Use DuckDB", "kind": "allow_once"},
            {"optionId": "opt_skip", "name": "Cancel", "kind": "reject_once"},
        ],
        "toolCall": {
            "toolCallId": "interaction_42",
            "title": "Choose embedded storage engine?",
        },
    }

    handle = launch_run(
        "ask",
        cwd=str(tmp_path),
        cmd=[sys.executable, FAKE],
        provider=provider,
        permission_mode="acceptEdits",
        env={
            "FAKE_ACP_RECORD": str(record),
            "FAKE_ACP_SESSION_EXTRA": json.dumps(AGY_SESSION_DEFAULT_ONLY),
            "FAKE_ACP_PERMISSION": "1",
            "FAKE_ACP_PERMISSION_PARAMS": json.dumps(interaction_params),
        },
    )

    _until(lambda: handle.permissions.pending(), what="interaction park")
    [card] = [c for c in blockers.live_blockers() if c["trace_id"] == handle.trace_id]
    assert card["answerable"] == "question"
    assert card["span_id"] == "interaction_42"
    assert card["question"] == "Choose embedded storage engine?"
    assert [o["label"] for o in card["options"]] == ["Use SQLite", "Use DuckDB"]

    assert agent_sdk.resolve_ask(
        handle.trace_id,
        [{"option_index": 1, "label": "Use DuckDB"}],
        tool_use_id="interaction_42",
    ) == (True, "answer delivered")
    assert _reply_for(record, "perm-1") == {
        "outcome": {"outcome": "selected", "optionId": "opt_b"}
    }
    _until(lambda: handle.turns, what="turn completion")
    assert handle.turns[0].status == "exited"


def test_agy_mode_auto_when_advertised_and_accept_edits_in_parks(
    tmp_path, tmp_db, spans
):
    record = tmp_path / "wire.jsonl"
    provider = AgyProvider(overrides={"transcript_projects_dir": str(tmp_path)})

    # Unarmed run selects "auto" when advertised.
    handle = launch_run(
        "go",
        cwd=str(tmp_path),
        cmd=[sys.executable, FAKE],
        provider=provider,
        env={
            "FAKE_ACP_RECORD": str(record),
            "FAKE_ACP_SESSION_EXTRA": json.dumps(AGY_SESSION_WITH_AUTO),
        },
    )
    _until(lambda: handle.turns, what="auto turn")
    assert [r["params"]["modeId"] for r in _requests(record, "session/set_mode")] == [
        "auto"
    ]
    handle.close()

    # acceptEdits runs under wire mode "default", auto-approves Edit/Write,
    # and still parks Bash (`run_command`).
    record_edit = tmp_path / "wire-edit.jsonl"
    edit_perm = {
        "options": [
            {"optionId": "allow_once", "name": "Allow", "kind": "allow_once"},
            {"optionId": "reject_once", "name": "Reject", "kind": "reject_once"},
        ],
        "toolCall": {
            "toolCallId": "call_edit_1",
            "title": "edit_file",
            "kind": "edit",
            "rawInput": {"Path": "a.py", "Target": "x", "Replacement": "y"},
        },
    }
    handle_edit = launch_run(
        "edit",
        cwd=str(tmp_path),
        permission_mode="acceptEdits",
        cmd=[sys.executable, FAKE],
        provider=provider,
        env={
            "FAKE_ACP_RECORD": str(record_edit),
            "FAKE_ACP_SESSION_EXTRA": json.dumps(AGY_SESSION_WITH_AUTO),
            "FAKE_ACP_PERMISSION": "1",
            "FAKE_ACP_PERMISSION_PARAMS": json.dumps(edit_perm),
        },
    )
    _until(lambda: handle_edit.turns, what="auto-approved edit turn")
    assert [
        r["params"]["modeId"] for r in _requests(record_edit, "session/set_mode")
    ] == ["default"]
    assert _reply_for(record_edit, "perm-1") == {
        "outcome": {"outcome": "selected", "optionId": "allow_once"}
    }
    assert handle_edit.turns[0].status == "exited"
    handle_edit.close()

    record_bash = tmp_path / "wire-bash.jsonl"
    bash_perm = {
        "options": [
            {"optionId": "allow_once", "name": "Allow", "kind": "allow_once"},
            {"optionId": "reject_once", "name": "Reject", "kind": "reject_once"},
        ],
        "toolCall": {
            "toolCallId": "call_bash_1",
            "title": "run_command",
            "kind": "execute",
            "rawInput": {"CommandLine": "rm -rf build"},
        },
    }
    handle_bash = launch_run(
        "bash",
        cwd=str(tmp_path),
        permission_mode="acceptEdits",
        cmd=[sys.executable, FAKE],
        provider=provider,
        env={
            "FAKE_ACP_RECORD": str(record_bash),
            "FAKE_ACP_SESSION_EXTRA": json.dumps(AGY_SESSION_WITH_AUTO),
            "FAKE_ACP_PERMISSION": "1",
            "FAKE_ACP_PERMISSION_PARAMS": json.dumps(bash_perm),
        },
    )
    _until(lambda: handle_bash.permissions.pending(), what="bash park under acceptEdits")
    [park] = handle_bash.permissions.pending()
    assert park.tool_name == "Bash"
    assert park.tool_input["command"] == "rm -rf build"
    assert agent_sdk.resolve_permission(
        handle_bash.trace_id, {"behavior": "deny", "reason": "no"}
    )[0] is True
    assert _reply_for(record_bash, "perm-1") == {
        "outcome": {"outcome": "selected", "optionId": "reject_once"}
    }


def test_agy_session_resume_preference_and_workspace_guard(tmp_path, tmp_db):
    conv_dir = tmp_path / "conversations"
    conv_dir.mkdir()
    ws_a = tmp_path / "ws-a"
    ws_b = tmp_path / "ws-b"
    ws_a.mkdir()
    ws_b.mkdir()
    sid = "agy-conv-resume-1"
    _write_workspace_db(conv_dir / f"{sid}.db", ws_a.as_uri())
    provider = AgyProvider(overrides={"transcript_projects_dir": str(conv_dir)})

    # Cross-workspace resume is refused BEFORE sending session/resume or load.
    record_bad = tmp_path / "wire-bad.jsonl"
    with pytest.raises(LaunchRefused, match="cannot resume agy session"):
        launch_run(
            "",
            cwd=str(ws_b),
            resume=sid,
            cmd=[sys.executable, FAKE],
            provider=provider,
            env={
                "FAKE_ACP_RECORD": str(record_bad),
                "FAKE_ACP_RESUME": "1",
            },
        )
    assert _requests(record_bad, "session/resume") == []
    assert _requests(record_bad, "session/load") == []

    # Same workspace prefers session/resume when advertised.
    record_ok = tmp_path / "wire-ok.jsonl"
    handle = launch_run(
        "",
        cwd=str(ws_a),
        resume=sid,
        cmd=[sys.executable, FAKE],
        provider=provider,
        env={
            "FAKE_ACP_RECORD": str(record_ok),
            "FAKE_ACP_RESUME": "1",
            "FAKE_ACP_SESSION_EXTRA": json.dumps(AGY_SESSION_DEFAULT_ONLY),
        },
    )
    assert handle.trace_id == sid
    (res_req,) = _requests(record_ok, "session/resume")
    assert res_req["params"]["sessionId"] == sid
    assert _requests(record_ok, "session/load") == []
    handle.close()

    # Without sessionCapabilities.resume, falls back to session/load.
    record_load = tmp_path / "wire-load.jsonl"
    handle2 = launch_run(
        "",
        cwd=str(ws_a),
        resume=sid,
        cmd=[sys.executable, FAKE],
        provider=provider,
        env={
            "FAKE_ACP_RECORD": str(record_load),
            "FAKE_ACP_SESSION_EXTRA": json.dumps(AGY_SESSION_DEFAULT_ONLY),
        },
    )
    (load_req,) = _requests(record_load, "session/load")
    assert load_req["params"]["sessionId"] == sid
    assert _requests(record_load, "session/resume") == []
    handle2.close()


def test_agy_post_turn_error_step_ignores_prior_errors_and_clean_turns(
    tmp_path, tmp_db
):
    conv_dir = tmp_path / "conversations"
    conv_dir.mkdir()
    provider = AgyProvider(overrides={"transcript_projects_dir": str(conv_dir)})

    # A clean turn that writes step_type=15 (PLANNER_RESPONSE) stays exited.
    handle = launch_run(
        "clean turn",
        cwd=str(tmp_path),
        cmd=[sys.executable, FAKE],
        provider=provider,
        env={
            "FAKE_ACP_SESSION_EXTRA": json.dumps(AGY_SESSION_DEFAULT_ONLY),
            "FAKE_ACP_AGY_ERROR_DB_DIR": str(conv_dir),
            "FAKE_ACP_AGY_STEP_TYPE": "15",
        },
    )
    _until(lambda: handle.turns, what="clean turn")
    assert handle.turns[0].status == "exited"
    assert not handle.done()
    handle.close()

    # Prior step_type=17 already in the DB before a resumed turn must NOT fail
    # a subsequent turn that writes no new error step.
    sid = "agy-prior-err"
    db_path = conv_dir / f"{sid}.db"
    _write_workspace_db(db_path, tmp_path.as_uri())
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute(
            "INSERT INTO steps (idx, step_type, status) VALUES (0, 17, 3)"
        )
        conn.commit()
    finally:
        conn.close()

    handle2 = launch_run(
        "follow up",
        cwd=str(tmp_path),
        resume=sid,
        cmd=[sys.executable, FAKE],
        provider=provider,
        env={
            "FAKE_ACP_RESUME": "1",
            "FAKE_ACP_SESSION_EXTRA": json.dumps(AGY_SESSION_DEFAULT_ONLY),
        },
    )
    _until(lambda: handle2.turns, what="follow-up turn")
    assert handle2.turns[0].status == "exited"
    assert not handle2.done()


def test_agy_plan_mode_never_escalates_and_resume_false_falls_back(tmp_path):
    from lib.agent_acp.launcher import _supports_resume
    from lib.agent_acp.permissions import CANCELLED, PermissionParks

    provider = AgyProvider()
    assert provider.resolve_acp_mode("plan", ["default", "auto"]) == "default"
    assert provider.resolve_acp_mode("plan", ["default", "auto", "plan"]) == "plan"
    assert provider.resolve_acp_mode("yolo", ["default"]) == "default"
    assert provider.resolve_acp_mode("auto_edit", ["default", "auto"]) == "auto"

    assert _supports_resume({"agentCapabilities": {"sessionCapabilities": {"resume": False}}}) is False
    assert _supports_resume({"agentCapabilities": {"sessionCapabilities": {"resume": {}}}}) is True

    # Closed PermissionParks under acceptEdits cancels instead of auto-allowing.
    parks = PermissionParks("t-closed", permission_mode="acceptEdits", provider=provider)
    parks.cancel_all(close=True)
    assert parks.ask({
        "options": [{"optionId": "allow_once", "kind": "allow_once"}],
        "toolCall": {"toolCallId": "c1", "title": "edit_file", "kind": "edit"},
    }) == CANCELLED


def test_agy_elicitation_multiselect_freetext_and_malformed_schema(
    tmp_path, tmp_db, spans
):
    from lib.agent_acp.permissions import build_elicitation

    # Malformed non-dict property falls back to an answerable free-text question.
    qs, fields = build_elicitation({
        "message": "Enter value",
        "requestedSchema": {"type": "object", "properties": {"q1": "not-a-dict"}},
    })
    assert len(qs) == 1 and qs[0]["freeText"] is True and len(fields) == 1

    # Multi-select uses regin's UI payload shape (`option_index: [0, 1]`) and
    # preserves selected indices when `q1_other` text is also provided.
    record = tmp_path / "wire-multi.jsonl"
    provider = AgyProvider(overrides={"transcript_projects_dir": str(tmp_path)})
    multi_schema = {
        "elicitationId": "elicit-multi",
        "mode": "form",
        "requestedSchema": {
            "type": "object",
            "properties": {
                "q1": {
                    "type": "array",
                    "title": "Select targets",
                    "items": {
                        "oneOf": [
                            {"const": "mac", "title": "macOS"},
                            {"const": "linux", "title": "Linux"},
                        ]
                    },
                },
                "q1_other": {"type": "string", "title": "Extra target"},
                "q2": {"type": "string", "title": "Release tag"},
            },
        },
    }

    handle = launch_run(
        "multi",
        cwd=str(tmp_path),
        cmd=[sys.executable, FAKE],
        provider=provider,
        env={
            "FAKE_ACP_RECORD": str(record),
            "FAKE_ACP_SESSION_EXTRA": json.dumps(AGY_SESSION_DEFAULT_ONLY),
            "FAKE_ACP_ELICITATION": json.dumps(multi_schema),
        },
    )
    _until(lambda: handle.permissions.pending(), what="multi elicitation park")
    [card] = [c for c in blockers.live_blockers() if c["trace_id"] == handle.trace_id]
    assert card["answerable"] == "question"
    assert card["questions"][1]["freeText"] is True

    ok, _ = agent_sdk.resolve_ask(
        handle.trace_id,
        [
            {"option_index": [0, 1], "text": "freebsd"},
            {"text": "v1.2.3"},
        ],
        tool_use_id="elicit-multi",
    )
    assert ok is True
    assert _reply_for(record, "elicit-1") == {
        "action": "accept",
        "content": {
            "q1": ["mac", "linux"],
            "q1_other": "freebsd",
            "q2": "v1.2.3",
        },
    }
    _until(lambda: handle.turns, what="multi turn completion")


def test_agy_resume_allows_symlinked_cwd(tmp_path, tmp_db):
    conv_dir = tmp_path / "conversations"
    conv_dir.mkdir()
    real_ws = tmp_path / "real-ws"
    real_ws.mkdir()
    link_ws = tmp_path / "link-ws"
    link_ws.symlink_to(real_ws)

    sid = "agy-conv-symlink"
    _write_workspace_db(conv_dir / f"{sid}.db", real_ws.as_uri())
    provider = AgyProvider(overrides={"transcript_projects_dir": str(conv_dir)})

    handle = launch_run(
        "",
        cwd=str(link_ws),
        resume=sid,
        cmd=[sys.executable, FAKE],
        provider=provider,
        env={
            "FAKE_ACP_RESUME": "1",
            "FAKE_ACP_SESSION_EXTRA": json.dumps(AGY_SESSION_DEFAULT_ONLY),
        },
    )
    assert handle.trace_id == sid
    handle.close()


def test_agy_read_env_file_parsing(tmp_path):
    from lib.providers.agy.acp import read_env_file

    assert read_env_file(tmp_path / "missing.env") == {}

    bad_utf8 = tmp_path / "binary.env"
    bad_utf8.write_bytes(b"\xff\xfe\x00invalid")
    assert read_env_file(bad_utf8) == {}

    env_file = tmp_path / ".env"
    env_file.write_text(
        "\n"
        "# comment line\n"
        "HTTP_PROXY=http://127.0.0.1:10808\n"
        "export HTTPS_PROXY=\"http://127.0.0.1:10808\"\n"
        "ALL_PROXY='socks5://127.0.0.1:10808'\n"
        "QUERY_URL=https://example.com/?a=1&b=2\n"
        "EMPTY_VAL=\n"
        "not a valid line\n"
        "BAD KEY=ignored\n"
        "BAD_VAL=a\x00b\n"
        "BAD\x00KEY=1\n"
        "=missing_key\n"
        "DUP=first\n"
        "DUP=second\n",
        encoding="utf-8",
    )
    assert read_env_file(env_file) == {
        "HTTP_PROXY": "http://127.0.0.1:10808",
        "HTTPS_PROXY": "http://127.0.0.1:10808",
        "ALL_PROXY": "socks5://127.0.0.1:10808",
        "QUERY_URL": "https://example.com/?a=1&b=2",
        "EMPTY_VAL": "",
        "DUP": "second",
    }


def test_agy_acp_env_loaded_with_precedence_and_bridge_scrubbed(tmp_path, monkeypatch):
    from lib.agent_acp import client as acp_client
    from lib.providers.kimi import KimiProvider

    conv_dir = tmp_path / "conversations"
    conv_dir.mkdir()
    provider = AgyProvider(overrides={"transcript_projects_dir": str(conv_dir)})
    # Isolated from host ~/.gemini/antigravity-cli/.env when absent.
    assert provider.acp_env() == {}
    assert KimiProvider().acp_env() == {}

    (tmp_path / ".env").write_text(
        "HTTP_PROXY=http://127.0.0.1:10808\n"
        "HTTPS_PROXY=http://127.0.0.1:10808\n"
        "ALL_PROXY=socks5://127.0.0.1:10808\n"
        "CUSTOM_KEY=from_dotenv\n"
        "REGIN_BRIDGE=1\n",
        encoding="utf-8",
    )

    monkeypatch.setenv("REGIN_BRIDGE", "1")
    monkeypatch.setenv("HTTP_PROXY", "http://ambient:1")
    monkeypatch.setenv("AMBIENT_ONLY", "keep")

    captured: list[dict[str, str]] = []

    def _popen(_argv, **kw):
        captured.append(dict(kw["env"]))
        raise OSError("stop before spawning")

    monkeypatch.setattr(acp_client.subprocess, "Popen", _popen)

    client = acp_client.AcpClient(
        cmd=["agy", "acp", "--stdio"],
        provider=provider,
        env={"CUSTOM_KEY": "from_run", "REGIN_BRIDGE": "1"},
    )
    with pytest.raises(acp_client.AcpLaunchRefused):
        client.connect()

    assert len(captured) == 1
    env = captured[0]
    assert env["HTTP_PROXY"] == "http://127.0.0.1:10808"
    assert env["HTTPS_PROXY"] == "http://127.0.0.1:10808"
    assert env["ALL_PROXY"] == "socks5://127.0.0.1:10808"
    assert env["CUSTOM_KEY"] == "from_run"
    assert env["AMBIENT_ONLY"] == "keep"
    assert env["REGIN_BRIDGE"] == "0"


def test_acp_client_connect_converts_env_value_error_to_launch_refused():
    from lib.agent_acp import client as acp_client

    client = acp_client.AcpClient(
        cmd=[sys.executable, "-c", "pass"],
        env={"BAD_NUL": "a\x00b"},
    )
    with pytest.raises(acp_client.AcpLaunchRefused):
        client.connect()


AGY_REALISTIC_MODELS = {
    "currentModelId": "gemini-4-neon-high",
    "availableModels": [
        {"modelId": "gemini-4-neon-high", "name": "Gemini Neon (High)"},
        {"modelId": "gemini-4-neon-xhigh", "name": "Gemini Neon (XHigh)"},
        {"modelId": "gemini-4-neon-medium", "name": "Gemini Neon (Medium)"},
        {"modelId": "gemini-4-neon-low", "name": "Gemini Neon (Low)"},
        {"modelId": "gemini-4-carbon-medium", "name": "Gemini Carbon (Medium)"},
        {"modelId": "gemini-4-carbon-high", "name": "Gemini Carbon (High)"},
        {"modelId": "gemini-4-carbon-low", "name": "Gemini Carbon (Low)"},
        {"modelId": "gemini-pro-orchestrator-neon", "name": "Orchestrator (Neon)"},
        {"modelId": "gemini-pro-orchestrator", "name": "Orchestrator (Carbon)"},
        {"modelId": "claude-opus-5-5-low", "name": "Claude Opus 5.5 (Low)"},
        {"modelId": "claude-opus-5-5-medium", "name": "Claude Opus 5.5 (Medium)"},
        {"modelId": "claude-opus-5-5-high", "name": "Claude Opus 5.5 (High)"},
    ],
}

AGY_REALISTIC_MODEL_OPTION = {
    "id": "model",
    "category": "model",
    "type": "select",
    "currentValue": "gemini-4-neon",
    "options": [
        {"value": "gemini-4-neon", "name": "Gemini Neon"},
        {"value": "gemini-4-carbon", "name": "Gemini Carbon"},
        {"value": "gemini-pro-orchestrator-neon", "name": "Orchestrator (Neon)"},
        {"value": "gemini-pro-orchestrator", "name": "Orchestrator (Carbon)"},
        {"value": "claude-opus-5-5", "name": "Claude Opus 5.5"},
    ],
}


def test_agy_cached_models_per_model_efforts_and_prefix_collision():
    launch_caps.write_acp_options(
        "agy",
        {
            "configOptions": [
                AGY_REALISTIC_MODEL_OPTION,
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
            "models": AGY_REALISTIC_MODELS,
        },
    )
    caps = AgyProvider().launch_capabilities()
    by_id = {m["id"]: m for m in caps["models"]}

    assert caps["default_model"] == "gemini-4-neon"
    assert by_id["gemini-4-neon"]["efforts"] == ["low", "medium", "high", "xhigh"]
    assert by_id["gemini-4-neon"]["default_effort"] == "high"
    assert by_id["gemini-4-carbon"]["efforts"] == ["low", "medium", "high"]
    assert by_id["gemini-4-carbon"]["default_effort"] == ""
    assert by_id["claude-opus-5-5"]["efforts"] == ["low", "medium", "high"]
    assert by_id["claude-opus-5-5"]["default_effort"] == ""
    assert by_id["gemini-pro-orchestrator-neon"]["efforts"] == []
    assert by_id["gemini-pro-orchestrator-neon"]["default_effort"] == ""
    assert by_id["gemini-pro-orchestrator"]["efforts"] == []
    assert by_id["gemini-pro-orchestrator"]["default_effort"] == ""


def test_agy_cached_models_when_default_has_no_thought_level():
    launch_caps.write_acp_options(
        "agy",
        {
            "configOptions": [
                {
                    **AGY_REALISTIC_MODEL_OPTION,
                    "currentValue": "gemini-pro-orchestrator-neon",
                },
            ],
            "models": {
                **AGY_REALISTIC_MODELS,
                "currentModelId": "gemini-pro-orchestrator-neon",
            },
        },
    )
    caps = AgyProvider().launch_capabilities()
    by_id = {m["id"]: m for m in caps["models"]}

    assert caps["default_model"] == "gemini-pro-orchestrator-neon"
    assert by_id["gemini-pro-orchestrator-neon"]["efforts"] == []
    assert by_id["gemini-pro-orchestrator-neon"]["default_effort"] == ""
    assert by_id["gemini-4-neon"]["efforts"] == ["low", "medium", "high", "xhigh"]
    assert by_id["claude-opus-5-5"]["efforts"] == ["low", "medium", "high"]
    assert "its efforts: none" in launch_caps.effort_refusal(caps, "", "low")


def test_agy_cached_models_without_available_models_scopes_thought_level_to_default():
    launch_caps.write_acp_options("agy", AGY_SESSION_DEFAULT_ONLY)
    caps = AgyProvider().launch_capabilities()
    by_id = {m["id"]: m for m in caps["models"]}

    assert by_id["gemini-4-neon"]["efforts"] == ["low", "high"]
    assert by_id["gemini-4-neon"]["default_effort"] == "high"
    assert by_id["gemini-4-carbon"]["efforts"] == []
    assert by_id["gemini-4-carbon"]["default_effort"] == ""


def test_agy_cached_models_longest_prefix_and_unknown_effort_order():
    launch_caps.write_acp_options(
        "agy",
        {
            "configOptions": [
                {
                    "id": "model",
                    "category": "model",
                    "type": "select",
                    "currentValue": "foo-pro",
                    "options": [
                        {"value": "foo", "name": "Foo"},
                        {"value": "foo-pro", "name": "Foo Pro"},
                    ],
                },
            ],
            "models": {
                "currentModelId": "foo-pro-max",
                "availableModels": [
                    {"modelId": "foo", "name": "Foo"},
                    {"modelId": "foo-pro", "name": "Foo Pro"},
                    {"modelId": "foo-pro-max", "name": "Foo Pro Max"},
                    {"modelId": "foo-pro-custom", "name": "Foo Pro Custom"},
                    {"modelId": "foo-pro-low", "name": "Foo Pro Low"},
                ],
            },
        },
    )
    caps = AgyProvider().launch_capabilities()
    by_id = {m["id"]: m for m in caps["models"]}

    assert by_id["foo"]["efforts"] == []
    assert by_id["foo"]["default_effort"] == ""
    assert by_id["foo-pro"]["efforts"] == ["low", "max", "custom"]
    assert by_id["foo-pro"]["default_effort"] == "max"


@pytest.mark.parametrize("resume,requested,expected", [
    (None, "acceptEdits", "accept-edits"),
    ("existing", "plan", "plan"),
    (None, "auto", "auto"),
])
def test_agy_config_mode(monkeypatch, tmp_path, resume, requested, expected):
    from lib.agent_acp.client import AcpClient
    from lib.agent_acp.launcher import _open_session

    client = AcpClient()
    modes = ["default", "accept-edits", "auto", "plan"]
    option = {"category": "mode", "id": "mode", "type": "select",
              "options": [{"value": value} for value in modes]}
    calls = []

    def request(method, params, **kwargs):
        if method == "initialize":
            return {"agentCapabilities": {"sessionCapabilities": {"resume": {}}}}
        if method in ("session/new", "session/resume"):
            return {"sessionId": "new", "configOptions": [option]}
        calls.append((method, params))
        return {}

    monkeypatch.setattr(client, "_request", request)
    _open_session(client, str(tmp_path), "", None, resume, requested, provider=AgyProvider())
    assert client.available_modes == modes
    assert calls == [("session/set_config_option", {
        "sessionId": resume or "new", "configId": "mode", "value": expected,
    })]


def test_agy_cold_catalog_yields_to_cache(monkeypatch):
    cache = {}
    monkeypatch.setattr(launch_caps, "read_acp_options", lambda _: cache)
    provider = AgyProvider()
    cold = {m["id"]: m["efforts"] for m in provider.launch_capabilities()["models"]}
    assert len(cold) == 8
    assert cold["claude-sonnet-5-5"] == ["low", "medium", "high"]
    assert cold["gemini-pro-orchestrator"] == []
    cache.update(AGY_SESSION_DEFAULT_ONLY)
    assert len(provider.launch_capabilities()["models"]) == 2


def test_agy_intersects_variants_with_thought_levels(monkeypatch):
    thought = AGY_SESSION_DEFAULT_ONLY["configOptions"][1]
    cache = {
        "configOptions": [dict(AGY_REALISTIC_MODEL_OPTION, currentValue="gemini-4-carbon"),
                          dict(thought, currentValue="xhigh",
                               options=[{"value": "high"}, {"value": "xhigh"}])],
        "models": AGY_REALISTIC_MODELS,
    }
    monkeypatch.setattr(launch_caps, "read_acp_options", lambda _: cache)
    models = {m["id"]: m for m in AgyProvider().launch_capabilities()["models"]}
    assert models["gemini-4-carbon"]["efforts"] == ["high"]
    assert models["claude-opus-5-5"]["efforts"] == ["high"]
    assert models["gemini-4-neon"]["efforts"] == ["high", "xhigh"]


def test_agy_explicit_empty_modes_clear_previous_offers():
    from lib.agent_acp.client import AcpClient

    client = AcpClient()
    client._remember_options(AGY_SESSION_WITH_AUTO)
    assert "auto" in client.available_modes
    client._remember_options({"configOptions": [{"category": "mode", "id": "mode", "options": []}]})
    assert client.available_modes == []


def test_agy_empty_efforts_and_incomplete_orchestrator_cache(monkeypatch):
    model = dict(AGY_REALISTIC_MODEL_OPTION)
    thought = dict(AGY_SESSION_DEFAULT_ONLY["configOptions"][1], options=[])
    cache = {"configOptions": [model, thought], "models": AGY_REALISTIC_MODELS}
    monkeypatch.setattr(launch_caps, "read_acp_options", lambda _: cache)
    provider = AgyProvider()
    assert all(not m["efforts"] for m in provider.launch_capabilities()["models"])
    del cache["models"]
    model["currentValue"] = "gemini-pro-orchestrator"
    thought["options"] = [{"value": "high"}]
    assert all(not m["efforts"] for m in provider.launch_capabilities()["models"])
