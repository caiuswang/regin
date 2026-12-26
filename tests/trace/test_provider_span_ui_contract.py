"""Cross-provider span-to-UI attribute contract tests.

Every provider that emits `TranscriptUsage.tool_spans` (or normalizes hook
payloads) must populate the exact flat attributes consumed by the trace UI
cards (`ConversationSpanCard.vue`, `BashCard.vue`, `DiffCard.vue`,
`InlineToolRow.vue`, `TaskListCard.vue`, `AskUserQuestionCard.vue`,
`TaskNotificationCard.vue`, `presentModel.js`, `spanBody.js`) and server
projections (`web/blueprints/trace/sessions/tasks.py`).

If a new provider hand-rolls tool spans without routing through
`post_tool_builders.build_tool_attrs`, these contract assertions fail before
the gap ships into a live session.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from lib import settings as settings_mod
from lib.providers.agy import AgyProvider
from lib.trace import agy_transcript, live_rescan as lr, transcript_import
from tests.trace.test_agy_transcript import (
    _init_conv_db,
    _insert_steps,
    _pb_bytes,
    _pb_str,
    _pb_ts,
    _pb_varint,
    _planner_step,
    _tool_step,
    _user_step,
)


@pytest.fixture(autouse=True)
def _isolate_settings(monkeypatch):
    monkeypatch.setattr(settings_mod.settings, "providers", {})


def _provider(tmp_path: Path) -> AgyProvider:
    conv_dir = tmp_path / "conversations"
    conv_dir.mkdir(parents=True, exist_ok=True)
    return AgyProvider({"transcript_projects_dir": str(conv_dir)})


def _bg_tool_step(
    idx: int,
    exec_id: str,
    *,
    call_id: str,
    command: str,
    summary: str,
    task_id: str,
    log_uri: str,
    output_text: str,
    started_sec: int,
    completed_sec: int,
) -> tuple:
    args = {"CommandLine": command, "toolSummary": summary}
    m4 = _pb_str(1, call_id) + _pb_str(2, "run_command") + _pb_str(3, json.dumps(args))
    meta = (
        _pb_ts(1, started_sec)
        + _pb_bytes(4, m4)
        + _pb_ts(6, started_sec)
        + _pb_ts(8, completed_sec)
        + _pb_str(12, exec_id)
    )
    p140 = _pb_bytes(2, _pb_str(1, output_text))
    p148 = _pb_str(1, task_id) + _pb_str(2, log_uri)
    payload = (
        _pb_varint(1, 132)
        + _pb_varint(4, 3)
        + _pb_bytes(140, p140)
        + _pb_bytes(148, p148)
    )
    return (idx, 132, 3, meta, None, payload)


def _task_notification_step(
    idx: int,
    exec_id: str,
    *,
    summary: str,
    task_id: str,
    result_text: str,
    created_sec: int,
) -> tuple:
    meta = _pb_ts(1, created_sec) + _pb_str(12, exec_id)
    p114 = (
        _pb_str(1, result_text)
        + _pb_bytes(2, _pb_str(1, summary))
        + _pb_str(3, "task_notification")
        + _pb_bytes(4, _pb_str(3, task_id))
    )
    payload = _pb_varint(1, 101) + _pb_varint(4, 3) + _pb_bytes(114, p114)
    return (idx, 101, 3, meta, None, payload)


def _seed_ui_contract_db(db_path: Path) -> None:
    long_cmd = "echo " + ("x" * 240)
    conn = _init_conv_db(db_path, "conv-ui-contract")
    _insert_steps(
        conn,
        [
            _user_step(0, "exec-1", "p-ui-1", "verify ui contract", 1_700_000_000),
            _planner_step(
                1,
                "exec-1",
                message_id="msg-ui-1",
                tool_calls=[
                    ("c-bash", "run_command", {"CommandLine": long_cmd, "toolSummary": "Print long line"}),
                    ("c-read", "read_file", {"Path": "/repo/app.py", "StartLine": 10}),
                    ("c-edit", "edit_file", {"Path": "/repo/app.py", "Target": "a = 1\n", "Replacement": "a = 2\nb = 3\n"}),
                    ("c-multi", "edit_file", {
                        "Path": "/repo/app.py",
                        "Edits": [
                            {"Target": "x = 1", "Replacement": "x = 10"},
                            {"Target": "y = 2", "Replacement": "y = 20"},
                        ],
                    }),
                    ("c-write", "write_file", {"Path": "/repo/new.py", "Content": "print('hi')\n"}),
                    ("c-steps", "update_steps", {"steps": [
                        {"title": "Inspect spans", "status": "done"},
                        {"title": "Patch parser", "status": "in_progress"},
                        {"title": "Skip old work", "status": "skipped"},
                    ]}),
                    ("c-agent", "invoke_subagent", {"TypeName": "research", "Role": "Codebase Researcher", "Prompt": "Audit span cards"}),
                    ("c-ask", "ask_question", {"questions": [
                        {"question": "Pick mode?", "options": ["Fast", "Thorough"], "is_multi_select": True},
                    ]}),
                    ("c-web", "search_web", {"query": "regin trace contract"}),
                    ("c-mcp", "call_mcp_tool", {"ServerName": "memory", "ToolName": "recall", "Arguments": {"query": "span attrs"}}),
                    ("c-send", "call_mcp_tool", {"ServerName": "regin", "ToolName": "send_to_user", "Arguments": {"message": "Step 1 complete"}}),
                    ("c-generic", "manage_task", {"Action": "kill", "TaskId": "conv-ui-contract/task-7"}),
                ],
            ),
            _bg_tool_step(
                2,
                "exec-1",
                call_id="c-bash",
                command=long_cmd,
                summary="Print long line",
                task_id="conv-ui-contract/task-7",
                log_uri="file:///tmp/task-7.log",
                output_text="Command exited with code 0.\n\nCommand output:\nok\n",
                started_sec=1_700_000_010,
                completed_sec=1_700_000_012,
            ),
            _tool_step(
                3, "exec-1", call_id="c-read", tool_name="read_file",
                args={"Path": "/repo/app.py", "StartLine": 10},
                status=3, started_sec=1_700_000_013, completed_sec=1_700_000_014,
                output_text="Showing lines 10-12 of 50\nline10\nline11\nline12\n",
            ),
            _tool_step(
                4, "exec-1", call_id="c-edit", tool_name="edit_file",
                args={"Path": "/repo/app.py", "Target": "a = 1\n", "Replacement": "a = 2\nb = 3\n"},
                status=3, started_sec=1_700_000_015, completed_sec=1_700_000_016,
                output_text="Made 1 replacement",
            ),
            _tool_step(
                5, "exec-1", call_id="c-multi", tool_name="edit_file",
                args={
                    "Path": "/repo/app.py",
                    "Edits": [
                        {"Target": "x = 1", "Replacement": "x = 10"},
                        {"Target": "y = 2", "Replacement": "y = 20"},
                    ],
                },
                status=3, started_sec=1_700_000_017, completed_sec=1_700_000_018,
                output_text="Applied 2 edits",
            ),
            _tool_step(
                6, "exec-1", call_id="c-write", tool_name="write_file",
                args={"Path": "/repo/new.py", "Content": "print('hi')\n"},
                status=3, started_sec=1_700_000_019, completed_sec=1_700_000_020,
                output_text="Created file.",
            ),
            _tool_step(
                7, "exec-1", call_id="c-steps", tool_name="update_steps",
                args={"steps": [
                    {"title": "Inspect spans", "status": "done"},
                    {"title": "Patch parser", "status": "in_progress"},
                    {"title": "Skip old work", "status": "skipped"},
                ]},
                status=3, started_sec=1_700_000_021, completed_sec=1_700_000_022,
                output_text="OK",
            ),
            _tool_step(
                8, "exec-1", call_id="c-agent", tool_name="invoke_subagent",
                args={"TypeName": "research", "Role": "Codebase Researcher", "Prompt": "Audit span cards"},
                status=3, started_sec=1_700_000_023, completed_sec=1_700_000_024,
                output_text="Launched",
            ),
            _tool_step(
                9, "exec-1", call_id="c-ask", tool_name="ask_question",
                args={"questions": [
                    {"question": "Pick mode?", "options": ["Fast", "Thorough"], "is_multi_select": True},
                ]},
                status=3, started_sec=1_700_000_025, completed_sec=1_700_000_026,
                output_text="Fast",
            ),
            _tool_step(
                10, "exec-1", call_id="c-web", tool_name="search_web",
                args={"query": "regin trace contract"},
                status=3, started_sec=1_700_000_027, completed_sec=1_700_000_028,
                output_text="results",
            ),
            _tool_step(
                11, "exec-1", call_id="c-mcp", tool_name="call_mcp_tool",
                args={"ServerName": "memory", "ToolName": "recall", "Arguments": {"query": "span attrs"}},
                status=3, started_sec=1_700_000_029, completed_sec=1_700_000_030,
                output_text="3 memories found",
            ),
            _tool_step(
                12, "exec-1", call_id="c-send", tool_name="call_mcp_tool",
                args={"ServerName": "regin", "ToolName": "send_to_user", "Arguments": {"message": "Step 1 complete"}},
                status=3, started_sec=1_700_000_031, completed_sec=1_700_000_032,
                output_text="sent",
            ),
            _tool_step(
                13, "exec-1", call_id="c-generic", tool_name="manage_task",
                args={"Action": "kill", "TaskId": "conv-ui-contract/task-7"},
                status=3, started_sec=1_700_000_033, completed_sec=1_700_000_034,
                output_text='Task "conv-ui-contract/task-7" cancelled.',
            ),
            _task_notification_step(
                14, "exec-1",
                summary="Print long line finished",
                task_id="conv-ui-contract/task-7",
                result_text="Command exited with code 0.",
                created_sec=1_700_000_035,
            ),
        ],
    )
    conn.close()


def _assert_bash_read_contracts(by_id: dict[str, dict]) -> None:
    bash = by_id["c-bash"]["attributes"]
    assert (
        by_id["c-bash"]["name"],
        bash["command_description"],
        bash["background_task_id"],
        bash["persisted_output_path"],
    ) == ("tool.Bash", "Print long line", "conv-ui-contract/task-7", "/tmp/task-7.log")
    assert bash["command_preview"].endswith("…") and len(bash["command_preview"]) == 201
    assert bash["command"].startswith("echo ") and "ok\n" in bash["stdout"]

    read = by_id["c-read"]["attributes"]
    assert (
        by_id["c-read"]["name"],
        read["file_path"],
        read["content"],
        read["start_line"],
        read["num_lines"],
        read["total_lines"],
    ) == ("tool.Read", "/repo/app.py", "line10\nline11\nline12\n", 10, 3, 50)


def _assert_edit_write_contracts(by_id: dict[str, dict]) -> None:
    edit = by_id["c-edit"]["attributes"]
    assert (by_id["c-edit"]["name"], edit["file_path"], edit["edit_op"], edit["added_lines"], edit["removed_lines"]) == (
        "tool.Edit", "/repo/app.py", "edit", 2, 1,
    )
    assert "@@" in edit["diff"]

    multi = by_id["c-multi"]["attributes"]
    assert (by_id["c-multi"]["name"], multi["file_path"], multi["edit_op"], multi["added_lines"], multi["removed_lines"]) == (
        "tool.MultiEdit", "/repo/app.py", "multi_edit", 2, 2,
    )
    assert "-x = 1" in multi["diff"] and "+y = 20" in multi["diff"]

    write = by_id["c-write"]["attributes"]
    assert (by_id["c-write"]["name"], write["file_path"], write["edit_op"], write["added_lines"], write["removed_lines"]) == (
        "tool.Write", "/repo/new.py", "write", 1, 0,
    )
    assert "+print('hi')" in write["diff"]


def _assert_todo_agent_ask_contracts(by_id: dict[str, dict]) -> None:
    assert (by_id["c-steps"]["name"], by_id["c-steps"]["attributes"]["todos"]) == (
        "tool.TodoList",
        [
            {"task_id": "1", "subject": "Inspect spans", "status": "completed"},
            {"task_id": "2", "subject": "Patch parser", "status": "in_progress"},
            {"task_id": "3", "subject": "Skip old work", "status": "deleted"},
        ],
    )
    agent = by_id["c-agent"]["attributes"]
    assert (by_id["c-agent"]["name"], agent["subagent_type"], agent["description"], agent["prompt"]) == (
        "tool.Agent", "research", "Codebase Researcher", "Audit span cards",
    )
    assert (by_id["c-ask"]["name"], by_id["c-ask"]["attributes"]["questions"]) == (
        "tool.AskUserQuestion",
        [{
            "question": "Pick mode?",
            "header": None,
            "options": [{"label": "Fast"}, {"label": "Thorough"}],
            "multiSelect": True,
        }],
    )


def _assert_web_mcp_generic_contracts(by_id: dict[str, dict]) -> None:
    assert (by_id["c-web"]["name"], by_id["c-web"]["attributes"]["query"]) == (
        "tool.WebSearch", "regin trace contract",
    )
    mcp = by_id["c-mcp"]["attributes"]
    assert (by_id["c-mcp"]["name"], mcp["mcp"], mcp["mcp_result"]) == (
        "tool.mcp__memory__recall", True, "3 memories found",
    )
    assert "span attrs" in mcp["mcp_input"]
    assert (by_id["c-send"]["name"], by_id["c-send"]["attributes"]["user_message"]) == (
        "tool.mcp__regin__send_to_user", "Step 1 complete",
    )
    generic = by_id["c-generic"]["attributes"]
    assert (by_id["c-generic"]["name"], generic["tool_input"]) == (
        "tool.manage_task", {"Action": "kill", "TaskId": "conv-ui-contract/task-7"},
    )
    assert "cancelled" in generic["tool_output"]


def test_agy_tool_spans_satisfy_ui_card_contract(tmp_path: Path):
    """Every Agy tool span emits the canonical UI-card attributes produced by
    `post_tool_builders.build_tool_attrs`, plus `task.notification` for step 101."""
    provider = _provider(tmp_path)
    db_path = provider.transcript_projects_dir() / "conv-ui-contract.db"
    _seed_ui_contract_db(db_path)

    usage = provider.parse_transcript(str(db_path))
    assert usage is not None

    by_id = {
        s["attributes"]["tool_use_id"]: s
        for s in usage.tool_spans
        if "tool_use_id" in s["attributes"]
    }
    _assert_bash_read_contracts(by_id)
    _assert_edit_write_contracts(by_id)
    _assert_todo_agent_ask_contracts(by_id)
    _assert_web_mcp_generic_contracts(by_id)

    notifs = [s for s in usage.tool_spans if s["name"] == "task.notification"]
    assert len(notifs) == 1
    na = notifs[0]["attributes"]
    assert (notifs[0]["parent_id"], na["summary"], na["task_id"], na["status"]) == (
        "prompt-p-ui-1", "Print long line finished", "conv-ui-contract/task-7", "completed",
    )
    assert "Command exited with code 0." in na["result"]


def test_agy_update_steps_folds_into_session_task_list_end_to_end(
    tmp_path: Path, monkeypatch
):
    """Imported Agy `update_steps` spans feed `web/blueprints/trace/sessions/tasks.py`
    so `TaskListCard` and the session header task count work without provider forks."""
    from web.blueprints.trace.sessions.tasks import _fetch_session_task_list

    provider = _provider(tmp_path)
    db_path = provider.transcript_projects_dir() / "conv-ui-contract.db"
    _seed_ui_contract_db(db_path)
    monkeypatch.setenv("REGIN_TURN_TRACE_STATE_DIR", str(tmp_path / "state"))

    counts = transcript_import.import_transcripts(provider)
    assert counts["imported"] == 1

    task_list = _fetch_session_task_list("conv-ui-contract")
    assert task_list is not None
    assert [(t["subject"], t["status"]) for t in task_list["final"]] == [
        ("Inspect spans", "completed"),
        ("Patch parser", "in_progress"),
    ]


def test_agy_incomplete_planner_usage_sets_usage_complete_false(tmp_path: Path):
    """A planner step without `metadata.9` (usage block) marks `usage_complete=False`
    so `_post_live_turn_data` does not permanently lock a 0-token turn in the seen cache."""
    provider = _provider(tmp_path)
    db_path = provider.transcript_projects_dir() / "conv-no-usage.db"
    conn = _init_conv_db(db_path, "conv-no-usage")
    meta = _pb_ts(1, 1_700_000_010) + _pb_str(12, "exec-1")
    p20 = _pb_str(3, "partial reasoning") + _pb_str(6, "msg-no-usage")
    payload = _pb_varint(1, 15) + _pb_varint(4, 8) + _pb_bytes(20, p20)
    _insert_steps(
        conn,
        [
            _user_step(0, "exec-1", "p-1", "hi", 1_700_000_000),
            (1, 15, 8, meta, None, payload),
        ],
    )
    conn.close()

    usage = provider.parse_transcript(str(db_path))
    assert usage is not None
    assert len(usage.turns) == 1
    assert usage.turns[0].usage_complete is False


def test_agy_live_rescan_runs_sync_on_first_view(tmp_path: Path, monkeypatch):
    """First-view `trigger_rescan` for an uncached `agy` trace executes inline
    (matching `codex`) so the initial `/map` poll does not return stale empty spans."""
    provider = _provider(tmp_path)
    db_path = provider.transcript_projects_dir() / "conv-sync.db"
    db_path.write_bytes(b"")

    ran_inline: list[str] = []
    monkeypatch.setattr(lr, "_find_main_transcript", lambda tid: str(db_path))
    monkeypatch.setattr(lr, "_session_provider", lambda tid: provider)
    monkeypatch.setattr(lr, "_do_rescan", lambda tid: ran_inline.append(tid))
    lr._rescan_gate.clear()
    lr._running.clear()

    lr.trigger_rescan("conv-sync")
    assert ran_inline == ["conv-sync"]
    lr._running.discard("conv-sync")


def test_build_tool_attrs_preserves_string_workflow_response():
    """`build_tool_attrs` preserves a bare string `tool_response` for `Workflow`
    so `_build_workflow_attrs` still stamps `workflow_run_id`."""
    from hook_manager.handlers.post_tool_builders import build_tool_attrs

    attrs: dict = {}
    handled = build_tool_attrs(
        attrs,
        "Workflow",
        {},
        "Launched in /tmp/subagents/workflows/wf_abc123",
    )
    assert handled is True
    assert attrs == {"workflow_run_id": "wf_abc123"}

