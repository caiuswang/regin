"""Codex rollout import: parser → posters → session_spans / turn_usage.

Fixtures are real codex-cli rollouts with paths, account ids, encrypted
reasoning and long instruction blocks scrubbed: `item_model.jsonl` from
0.166.0, `legacy.jsonl` from 0.128.0 (2026-05)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from typer.testing import CliRunner

from lib.orm.engine import get_connection

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "codex"
ITEM_SID = "01a19c17-3444-7d70-afb6-220e8e4af5ba"
LEGACY_SID = "019de2da-cd1e-7af0-a26f-9975927aa2a0"
BASH_ITEM_ID = "exec-8dbb0355-aabc-40b6-8f11-48bc10494b88"
PATCH_ITEM_ID = "exec-f3dedf65-cd2e-4214-bc84-6364486e00c4"


def _install(sessions: Path, name: str, sid: str, day: str) -> Path:
    target = sessions / day / f"rollout-{day.replace('/', '-')}T00-00-00-{sid}.jsonl"
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(FIXTURES / name, target)
    return target


@pytest.fixture
def codex_home(tmp_path, monkeypatch):
    from lib.providers import registry
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("REGIN_TURN_TRACE_STATE_DIR", str(tmp_path / "seen"))
    # A developer's settings may pin `transcript_projects_dir` to the real
    # ~/.codex/sessions; the provider must read this tmp home instead.
    monkeypatch.setattr(registry, "_provider_overrides", lambda pid: {})
    sessions = tmp_path / ".codex" / "sessions"
    _install(sessions, "item_model.jsonl", ITEM_SID, "2026/11/02")
    _install(sessions, "legacy.jsonl", LEGACY_SID, "2026/05/01")
    return sessions


def _import(session: str) -> None:
    from cli.app import app
    result = CliRunner().invoke(
        app, ["trace", "import-transcripts", "--provider", "codex", "--session", session])
    assert result.exit_code == 0, result.output


def _spans(trace_id: str) -> list[dict]:
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT span_id, name, status_code, agent_id, attributes FROM session_spans "
            "WHERE trace_id = ? ORDER BY start_time, id", (trace_id,)).fetchall()
    finally:
        conn.close()
    return [{**dict(r), "attributes": json.loads(r["attributes"] or "{}")} for r in rows]


def _one(sql: str, *args):
    conn = get_connection()
    try:
        return conn.execute(sql, args).fetchone()
    finally:
        conn.close()


def _counts(trace_id: str) -> tuple[int, int]:
    return (_one("SELECT COUNT(*) FROM session_spans WHERE trace_id = ?", trace_id)[0],
            _one("SELECT COUNT(*) FROM turn_usage WHERE trace_id = ?", trace_id)[0])


def _named(trace_id: str, name: str) -> list[dict]:
    return [s for s in _spans(trace_id) if s["name"] == name]


def _tools(trace_id: str) -> list[dict]:
    return [s for s in _spans(trace_id)
            if s["name"].startswith("tool.") and s["status_code"] != "PENDING"]


def _usage_totals(trace_id: str):
    return _one("SELECT COUNT(*) n, SUM(input_tokens) i, SUM(cache_read_tokens) c, "
                "SUM(output_tokens) o, SUM(reasoning_tokens) r FROM turn_usage "
                "WHERE trace_id = ?", trace_id)


def test_reimport_enriches_cached_codex_notice(codex_home):
    from hook_manager.handlers.turn_trace.cache import _mark_seen
    from lib.trace.codex_transcript import entry_key
    from lib.trace.trace_service import ingest_session_spans

    path, = codex_home.rglob(f'*{ITEM_SID}.jsonl')
    item = {'id': 'notice', 'type': 'McpToolCall', 'server': 'send-to-user',
            'tool': 'send_to_user', 'status': 'completed', 'result': 'delivered',
            'arguments': {'title': '核验', 'message': '完成核对'}}
    stamp = '2026-11-02T11:48:58.180'
    with path.open('a') as stream:
        stream.write(json.dumps({'timestamp': stamp, 'type': 'event_msg',
                                 'payload': {'type': 'item_completed', 'item': item}}) + '\n')
    name = 'tool.mcp__send-to-user__send_to_user'
    span_id = 'trtool-' + entry_key(ITEM_SID, 'notice')
    ingest_session_spans([({'trace_id': ITEM_SID, 'span_id': span_id, 'name': name,
                            'start_time': stamp, 'end_time': stamp, 'status_code': 'OK'},
                           {'transcript_source': True, 'tool_use_id': 'notice',
                            'status': 'completed', 'output': 'delivered'})])
    _mark_seen(ITEM_SID, [span_id])

    _import(ITEM_SID)
    notice, = _named(ITEM_SID, name)
    assert notice['span_id'] == span_id
    assert notice['attributes']['user_message'] == '完成核对'
    assert notice['attributes']['user_message_title'] == '核验'
    assert notice['attributes']['output'] == 'delivered'


def _texts(trace_id: str, name: str) -> list[str]:
    return [t for s in _named(trace_id, name) if (t := s["attributes"].get("text"))]


def _assert_item_tools(trace_id: str) -> None:
    tools = {s["attributes"]["tool_use_id"]: s for s in _tools(trace_id)}
    assert set(tools) == {BASH_ITEM_ID, PATCH_ITEM_ID}
    bash, patch = tools[BASH_ITEM_ID], tools[PATCH_ITEM_ID]
    assert (bash["name"], bash["status_code"]) == ("tool.Bash", "OK")
    assert (bash["attributes"]["command"], bash["attributes"]["stdout"]) == ("cat a.txt", "hi\n")
    assert (patch["name"], patch["attributes"]["file_path"]) == (
        "tool.apply_patch", "/work/demo/b.txt")


def _assert_no_guidance_or_wrappers(trace_id: str) -> None:
    spans = _spans(trace_id)
    texts = json.dumps([s["attributes"] for s in spans], ensure_ascii=False)
    assert "environment_context" not in texts and "You are Codex" not in texts
    assert "tool.exec" not in {s["name"] for s in spans}


def test_rollout_import_builds_the_conversation(codex_home):
    _import(ITEM_SID)

    session = _one("SELECT agent_type FROM sessions WHERE trace_id = ?", ITEM_SID)
    assert session["agent_type"] == "codex"
    (prompt,) = _named(ITEM_SID, "prompt")
    assert prompt["attributes"]["text"].startswith("Run the shell command 'cat a.txt'")
    assert prompt["attributes"]["prompt_id"] == "01a19c17-3866-7b41-9e53-60408000c5c2"
    _assert_item_tools(ITEM_SID)
    assert _texts(ITEM_SID, "assistant_response") == [
        "I’ll run the requested command, then create `b.txt` with `apply_patch`.", "DONE"]
    # Guidance (developer / <environment_context>) and the code-mode `exec`
    # wrappers produce nothing.
    _assert_no_guidance_or_wrappers(ITEM_SID)

    usage = _usage_totals(ITEM_SID)
    assert (usage["n"], usage["i"] + usage["c"], usage["c"], usage["o"], usage["r"]) == (
        3, 13925 + 14045 + 14116, 10240 + 13696 + 13824, 95 + 47 + 5, 15)


def test_legacy_rollout_is_parsed(codex_home):
    _import(LEGACY_SID)

    (prompt,) = _named(LEGACY_SID, "prompt")
    assert prompt["attributes"]["text"] == (
        "Run one Bash command: echo STOP_FALLBACK_CHECK. Then answer exactly: STOP_FALLBACK_DONE")
    (bash,) = _tools(LEGACY_SID)
    assert (bash["name"], bash["status_code"], bash["attributes"]["tool_use_id"]) == (
        "tool.Bash", "OK", "call_JbZZEBUZvSpmgsZktq6S7v6A")
    assert bash["attributes"]["command"] == "echo STOP_FALLBACK_CHECK"
    assert _texts(LEGACY_SID, "assistant_response") == [
        "Running the requested Bash command now.", "STOP_FALLBACK_DONE"]
    # Four token_count events: a null-info one, two real, and a verbatim repeat
    # of the first real one — counted once.
    usage = _usage_totals(LEGACY_SID)
    assert (usage["n"], usage["i"] + usage["c"], usage["o"]) == (2, 10067 + 10253, 135 + 9)


def _post_hook_bash_span() -> None:
    from lib import hook_plugin
    from lib.trace.in_process_ingest import in_process_ingest
    hook_plugin.set_active_agent_type("codex")
    try:
        with in_process_ingest() as errors:
            hook_plugin.post_span(
                trace_id=ITEM_SID, name="tool.Bash", span_id="abcd1234abcd1234",
                start_time="2026-11-02T11:48:55.900000", end_time="2026-11-02T11:48:55.950000",
                attributes={"tool_name": "Bash", "tool_use_id": BASH_ITEM_ID,
                            "command": "cat a.txt"})
    finally:
        hook_plugin.set_active_agent_type(None)
    assert errors == []


def test_import_does_not_duplicate_hook_tool_spans(codex_home):
    _post_hook_bash_span()

    _import(ITEM_SID)

    bash = [s for s in _spans(ITEM_SID) if s["status_code"] != "PENDING"
            and s["attributes"].get("tool_use_id") == BASH_ITEM_ID]
    assert [s["span_id"] for s in bash] == ["abcd1234abcd1234"]
    assert [s["attributes"]["tool_use_id"] for s in _tools(ITEM_SID)].count(PATCH_ITEM_ID) == 1


@pytest.mark.parametrize("sid", [ITEM_SID, LEGACY_SID])
def test_rollout_import_is_idempotent(codex_home, tmp_path, sid):
    _import(sid)
    first_ids = {s["span_id"] for s in _spans(sid)}
    first = _counts(sid)
    # Drop the client-side seen cache so the second import really re-posts
    # every row and the store's own id dedup is what is under test.
    shutil.rmtree(tmp_path / "seen")

    _import(sid)

    assert _counts(sid) == first
    assert {s["span_id"] for s in _spans(sid)} == first_ids


def test_span_ids_depend_only_on_thread_and_entry_identity(tmp_path):
    from lib.trace.codex_transcript import read_usage_codex
    copy = tmp_path / "elsewhere.jsonl"
    shutil.copyfile(FIXTURES / "item_model.jsonl", copy)
    a = read_usage_codex(str(FIXTURES / "item_model.jsonl"))
    b = read_usage_codex(str(copy))
    assert [t.uuid for t in a.turns] == [t.uuid for t in b.turns]
    assert [s["span_id"] for s in a.tool_spans] == [s["span_id"] for s in b.tool_spans]


def test_a_finished_rollout_closes_the_turn():
    from lib.trace.codex_transcript import read_usage_codex
    assert read_usage_codex(str(FIXTURES / "item_model.jsonl")).main_turn_open is False
    assert read_usage_codex(str(FIXTURES / "legacy.jsonl")).main_turn_open is False


def _write(path: Path, records: list[dict]) -> str:
    path.write_text("".join(json.dumps(r) + "\n" for r in records))
    return str(path)


def _meta(tid: str) -> dict:
    return {"timestamp": "2026-11-02T10:00:00.000Z", "type": "session_meta",
            "payload": {"id": tid, "session_id": tid, "cwd": "/work/demo"}}


def _item(turn: str, item: dict, ts: str, kind: str = "item_completed") -> dict:
    return {"timestamp": ts, "type": "event_msg",
            "payload": {"type": kind, "turn_id": turn, "item": item}}


def test_started_but_unfinished_tool_stays_pending(tmp_path):
    from lib.trace.codex_transcript import read_usage_codex
    path = _write(tmp_path / "r.jsonl", [
        _meta("t1"),
        _item("u1", {"type": "UserMessage", "id": "m1",
                     "content": [{"type": "text", "text": "go"}]}, "2026-11-02T10:00:01Z"),
        _item("u1", {"type": "CommandExecution", "id": "exec-1", "command": ["zsh", "-lc", "sleep 9"],
                     "status": "in_progress"}, "2026-11-02T10:00:02Z", kind="item_started"),
    ])
    (span,) = read_usage_codex(path).tool_spans
    assert (span["status_code"], span["span_id"].startswith("pending-")) == ("PENDING", True)


def test_failed_command_and_aborted_turn_are_errors(tmp_path):
    from lib.trace.codex_transcript import read_usage_codex
    path = _write(tmp_path / "r.jsonl", [
        _meta("t1"),
        _item("u1", {"type": "UserMessage", "id": "m1",
                     "content": [{"type": "text", "text": "go"}]}, "2026-11-02T10:00:01Z"),
        _item("u1", {"type": "CommandExecution", "id": "exec-1", "command": "false",
                     "exit_code": 1}, "2026-11-02T10:00:02Z"),
        _item("u1", {"type": "CommandExecution", "id": "exec-2", "command": "sleep 9"},
              "2026-11-02T10:00:03Z", kind="item_started"),
        {"timestamp": "2026-11-02T10:00:04Z", "type": "event_msg",
         "payload": {"type": "turn_aborted", "turn_id": "u1", "reason": "interrupted"}},
        {"timestamp": "2026-11-02T10:00:05Z", "type": "mystery_record", "payload": {}},
    ])
    usage = read_usage_codex(path)
    by_id = {s["attributes"]["tool_use_id"]: s for s in usage.tool_spans}
    assert by_id["exec-1"]["status_code"] == "ERROR"
    assert (by_id["exec-2"]["status_code"], by_id["exec-2"]["attributes"]["status"]) == (
        "ERROR", "unknown")
    assert usage.main_turn_open is False


def test_codex_late_terminal_replay(tmp_path, codex_home):
    from lib.trace.in_process_ingest import in_process_ingest
    from lib.providers.codex import CodexProvider
    from hook_manager.handlers.turn_trace.entry import _ingest_transcript_usage
    from lib.trace.codex_transcript import read_usage_codex

    ts = "2026-11-02T10:00:02Z"
    command = {"type": "CommandExecution", "id": "shared", "command": "sleep 9"}
    start = _item("u1", command, ts, "item_started")
    end = {"timestamp": ts, "type": "event_msg",
           "payload": {"type": "task_complete", "turn_id": "u1"}}
    records = [_meta("t1"), start, _item("u2", command, ts, "item_started"), end]

    def read():
        path = _write(tmp_path / "replay.jsonl", records)
        usage = read_usage_codex(path)
        with in_process_ingest() as errors:
            _ingest_transcript_usage("t1", path, None, CodexProvider())
        assert not errors
        stored, = _tools("t1")
        assert stored["attributes"]["status"] == usage.tool_spans[0]["attributes"]["status"]
        assert stored["attributes"]["command"] == "sleep 9"
        assert usage.main_turn_open
        return [(s["attributes"]["source_prompt_id"], s["status_code"],
                 s["attributes"].get("status")) for s in usage.tool_spans]

    assert read() == [("u1", "ERROR", "unknown"), ("u2", "PENDING", None)]
    terminal = _item("u1", {**command, "status": "interrupted"}, ts)
    records.append(terminal)
    expected = [("u1", "ERROR", "interrupted"), ("u2", "PENDING", None)]
    assert read() == expected
    replay = _item("u1", {**command, "status": "interrupted", "command": "stale"}, ts)
    records.extend([start, replay])
    assert read() == expected
    assert read() == expected


def test_live_hook_path_recovers_codex_tools(codex_home):
    from hook_manager.handlers.turn_trace.entry import _ingest_transcript_usage
    from lib import hook_plugin
    from lib.providers.codex import CodexProvider
    from lib.trace.in_process_ingest import in_process_ingest
    provider = CodexProvider()
    hook_plugin.set_active_agent_type("codex")
    try:
        with in_process_ingest() as errors:
            _ingest_transcript_usage(ITEM_SID, provider.find_session_transcript(ITEM_SID),
                                     None, provider)
    finally:
        hook_plugin.set_active_agent_type(None)
    assert errors == []
    _assert_item_tools(ITEM_SID)
    assert len(_named(ITEM_SID, "prompt")) == 1


def test_prompt_interrupted_before_any_reply_still_anchors_a_turn(tmp_path):
    from lib.trace.codex_transcript import read_usage_codex
    abort = {"timestamp": "2026-11-02T10:00:02Z", "type": "event_msg",
             "payload": {"type": "turn_aborted", "turn_id": "u1", "reason": "interrupted"}}
    path = _write(tmp_path / "r.jsonl", [
        _meta("t1"),
        _item("u1", {"type": "UserMessage", "id": "m1",
                     "content": [{"type": "text", "text": "first"}]}, "2026-11-02T10:00:01Z"),
        abort,
        _item("u2", {"type": "UserMessage", "id": "m2",
                     "content": [{"type": "text", "text": "second"}]}, "2026-11-02T10:00:03Z"),
        _item("u2", {"type": "AgentMessage", "id": "a2", "phase": "final_answer",
                     "content": [{"type": "Text", "text": "ok"}]}, "2026-11-02T10:00:04Z"),
    ])
    usage = read_usage_codex(path)
    anchored = [usage.prompt_texts[t.prompt_uuid] for t in usage.turns]
    assert anchored == ["first", "second"]


def test_legacy_shell_and_apply_patch_keep_their_command_and_path(tmp_path):
    from lib.trace.codex_transcript import read_usage_codex

    def ri(payload: dict, ts: str) -> dict:
        return {"timestamp": ts, "type": "response_item", "payload": payload}
    path = _write(tmp_path / "r.jsonl", [
        _meta("t1"),
        {"timestamp": "2026-05-01T10:00:00Z", "type": "event_msg",
         "payload": {"type": "user_message", "message": "go"}},
        ri({"type": "function_call", "name": "shell", "call_id": "c1",
            "arguments": json.dumps({"command": ["bash", "-lc", "ls -la"]})}, "2026-05-01T10:00:01Z"),
        ri({"type": "custom_tool_call", "name": "apply_patch", "call_id": "c2",
            "input": "*** Begin Patch\n*** Update File: lib/x.py\n@@\n-a\n+b\n*** End Patch"},
           "2026-05-01T10:00:02Z"),
    ])
    spans = {s["attributes"]["tool_use_id"]: s["attributes"] for s in read_usage_codex(path).tool_spans}
    assert (spans["c1"]["command"], spans["c1"]["command_preview"]) == ("ls -la", "ls -la")
    assert spans["c2"]["file_path"] == "lib/x.py"


def test_live_codex_ingest_includes_tools(codex_home):
    from hook_manager.handlers.turn_trace.entry import _ingest_transcript_usage
    from lib.providers.codex import CodexProvider
    from lib.trace.in_process_ingest import in_process_ingest

    provider = CodexProvider()
    path = provider.find_session_transcript(ITEM_SID)
    with in_process_ingest() as errors:
        _ingest_transcript_usage(ITEM_SID, path, None, provider)
    assert not errors
    _assert_item_tools(ITEM_SID)


def test_live_codex_prompt_visible_before_first_reply(codex_home):
    from hook_manager.handlers.turn_trace.entry import _ingest_transcript_usage
    from lib.providers.codex import CodexProvider
    from lib.trace.in_process_ingest import in_process_ingest
    provider = CodexProvider()
    path = Path(provider.find_session_transcript(ITEM_SID))
    records = []
    for line in path.read_text().splitlines():
        records.append(line)
        if json.loads(line).get('payload', {}).get('item', {}).get('type') == 'UserMessage':
            break
    path.write_text('\n'.join(records) + '\n')
    with in_process_ingest() as errors:
        _ingest_transcript_usage(ITEM_SID, str(path), None, provider)
    assert not errors
    assert len(_named(ITEM_SID, 'prompt')) == 1
    assert not _named(ITEM_SID, 'assistant_response')


def test_incremental_usage_arrives_after_reply(codex_home):
    from hook_manager.handlers.turn_trace.entry import _ingest_transcript_usage
    from lib import hook_plugin
    from lib.providers.codex import CodexProvider
    from lib.trace.in_process_ingest import in_process_ingest

    provider = CodexProvider()
    path = Path(provider.find_session_transcript(ITEM_SID))
    complete = path.read_text()
    records = complete.splitlines(keepends=True)
    cutoff = next(i for i, line in enumerate(records)
                  if json.loads(line)['type'] == 'token_usage_record')
    path.write_text(''.join(records[:cutoff]))
    hook_plugin.set_active_agent_type('codex')
    try:
        with in_process_ingest() as errors:
            _ingest_transcript_usage(ITEM_SID, str(path), None, provider)
            path.write_text(complete)
            _ingest_transcript_usage(ITEM_SID, str(path), None, provider)
    finally:
        hook_plugin.set_active_agent_type(None)
    assert errors == []
    usage = _usage_totals(ITEM_SID)
    assert usage['o'] == 95 + 47 + 5
    assert usage['i'] + usage['c'] == 13925 + 14045 + 14116


@pytest.mark.parametrize('hook_finished', [False, True])
def test_codex_hook_pending_and_rollout_result_render_once(hook_finished):
    from lib.trace.merge import merge_spans
    from lib.trace.pending_spans import tool_pending_id

    def row(sid, status, transcript=False, trace_id=ITEM_SID):
        return {'trace_id': trace_id, 'span_id': sid, 'name': 'tool.Bash',
                'status_code': status, 'start_time': '2026-11-02T10:00:00',
                'attributes': {'tool_use_id': BASH_ITEM_ID,
                               **({'transcript_source': True} if transcript else {})}}

    pending = row(tool_pending_id(BASH_ITEM_ID), 'PENDING')
    result = row('trtool-result', 'OK', True)
    rows = [pending, result]
    if hook_finished:
        rows.append(row('hook-result', 'OK'))
    other = row('pending-other-session', 'PENDING', trace_id=LEGACY_SID)
    merged = merge_spans([*rows, other])
    own = [s for s in merged if s['trace_id'] == ITEM_SID]
    assert len(own) == 1
    assert own[0]['status_code'] == 'OK'
    assert own[0]['span_id'] == ('hook-result' if hook_finished else 'trtool-result')
    assert other in merged


def test_codex_handoff_preserves_fields_and_requires_the_full_item_identity(tmp_db, tmp_path):
    from datetime import datetime

    from lib.agent_codex.commands import Command
    from lib.trace.codex_transcript import read_usage_codex
    from lib.trace.merge import merge_spans
    from lib.trace.trace_service import ingest_session_spans
    from lib.trace.transcript_import import _without_hooked_calls

    timestamp = datetime.now().isoformat()
    path = tmp_path / "rollout.jsonl"

    def item(event, turn_id, item_id, **fields):
        return {"timestamp": timestamp, "type": "event_msg", "payload": {
            "type": event, "thread_id": ITEM_SID, "turn_id": turn_id,
            "item": {"type": "CommandExecution", "id": item_id, **fields},
        }}

    records = [
        {"type": "session_meta", "payload": {"id": ITEM_SID}},
        item("item_completed", "a", "same", command="printf ok", cwd="/work",
             status="completed", exit_code=0, aggregated_output="rollout output"),
        item("item_started", "b", "same", command="printf ok"),
        item("item_completed", "b", "different", status="completed", aggregated_output=""),
    ]
    path.write_text("\n".join(map(json.dumps, records)) + "\n")
    wire = Command("a", "same", datetime.now())
    wire.complete({"status": "completed", "aggregatedOutput": ""})
    fallback = Command("b", "different", datetime.now())
    fallback.append("partial that must be replaced")
    fallback.finish("unknown")
    captures = [wire.span(ITEM_SID), fallback.span(ITEM_SID)]
    ingest_session_spans(captures)
    usage = _without_hooked_calls(read_usage_codex(str(path)), ITEM_SID)
    history = [{**row, "trace_id": ITEM_SID} for row in usage.tool_spans]
    rows = merge_spans([*(span for span, _ in captures), *history])
    commands = {(attrs["codex_command_turn_id"], attrs["tool_use_id"]): (row["status_code"], attrs)
                for row in rows if (attrs := row.get("attributes", {})).get("codex_command")}

    assert set(commands) == {("a", "same"), ("b", "same"), ("b", "different")}
    assert commands["b", "same"][0] == "PENDING"
    result = commands["a", "same"][1]
    assert (result["command"], result["cwd"], result["exitCode"], result["stdout"]) == (
        "printf ok", "/work", 0, "")
    status, result = commands["b", "different"]
    assert (status, result["stdout"]) == ("OK", "")


def test_codex_command_hook_echoes_share_one_card():
    from datetime import datetime

    from lib.agent_codex.commands import Command
    from lib.trace.alias import ORIGIN_KEY
    from lib.trace.merge import merge_spans
    from lib.trace.pending_spans import tool_pending_id

    now = datetime.now()
    command = Command("turn", "exec-shared", now)
    command.complete({"status": "failed", "exitCode": 7, "aggregatedOutput": "failed output"})
    live, _ = command.span(ITEM_SID)
    hook = {"trace_id": ITEM_SID, "span_id": "hook", "name": "tool.Bash",
            "start_time": now.isoformat(), "status_code": "OK",
            "attributes": {"tool_use_id": "exec-shared", "tool_name": "Bash"}}
    pending = {**hook, "span_id": tool_pending_id("exec-shared"), "status_code": "PENDING"}
    other_agent = {**hook, "span_id": "child", "attributes": {
        **hook["attributes"], "agent_id": "other-thread"}}
    other_turn = {**hook, "span_id": "other-turn", "attributes": {
        **hook["attributes"], "source_prompt_id": "different-turn"}}

    rows = {row["span_id"]: row for row in merge_spans(
        [pending, hook, live, other_agent, other_turn])}
    assert set(rows) == {live["span_id"], "child", "other-turn"}
    result = rows[live["span_id"]]
    assert result["status_code"] == "ERROR"
    assert (result["attributes"]["exitCode"], result["attributes"]["stdout"]) == (7, "failed output")

    another = Command("different-turn", "exec-shared", now).span(ITEM_SID)[0]
    assert {row["span_id"] for row in merge_spans([hook, live, another])} == {
        "hook", live["span_id"], another["span_id"],
    }

    inflight = Command("turn", "exec-shared", now).span(ITEM_SID)[0]
    completed = merge_spans([pending, inflight, hook])
    assert [(row["span_id"], row["status_code"]) for row in completed] == [("hook", "OK")]

    sdk = {**hook, "span_id": "sdk", ORIGIN_KEY: "sdk"}
    assert {row["span_id"] for row in merge_spans([sdk, live])} == {"sdk", live["span_id"]}


@pytest.mark.parametrize('session', [ITEM_SID, LEGACY_SID])
def test_codex_file_changes_reach_trace(codex_home, flask_client, session):
    from lib.trace.trace_service import ingest_session_spans

    from lib.trace.codex_transcript import entry_key

    stamp = '2026-11-02T11:49:00'
    changes = {
        'new': {'type': 'add', 'content': '<literal>\n'},
        'edited': {'type': 'update', 'unified_diff': '@@\n context\n\n-before\n+after\n'},
        'removed': {'type': 'delete'},
        'previous': {'type': 'update', 'move_path': 'next', 'unified_diff': '@@\n-x\n+y\n'},
    }
    expected = [
        {'op': 'add', 'path': 'new', 'diff': '+<literal>\n'},
        {'op': 'update', 'path': 'edited', 'diff': '@@\n context\n\n-before\n+after\n'},
        {'op': 'delete', 'path': 'removed'},
        {'op': 'move', 'path': 'previous', 'to': 'next', 'diff': '@@\n-x\n+y\n'},
    ]
    call_id = 'patch-all'
    if session == ITEM_SID:
        item = {'id': call_id, 'type': 'FileChange'}
        records = [_item('turn', {**item, 'changes': {}}, stamp, 'item_started'),
                   _item('turn', {**item, 'changes': changes, 'status': 'completed'}, stamp)]
    else:
        patch = ('*** Begin Patch\n*** Add File: new\n+<literal>\n*** Update File: edited\n'
                 '@@\n context\n\n-before\n+after\n*** Delete File: removed\n*** Update File: previous\n'
                 '*** Move to: next\n@@\n-x\n+y\n*** End Patch')
        records = [{'timestamp': stamp, 'type': 'response_item', 'payload': payload} for payload in (
            {'type': 'custom_tool_call', 'name': 'apply_patch', 'call_id': call_id, 'input': patch},
            {'type': 'custom_tool_call_output', 'call_id': call_id,
             'output': {'output': 'done', 'metadata': {'exit_code': 0}}})]
    path, = codex_home.rglob(f'*{session}.jsonl')
    with path.open('a') as stream:
        stream.writelines(json.dumps(record) + '\n' for record in records)
    ingest_session_spans([({'trace_id': session, 'span_id': 'hookpatch', 'name': 'tool.apply_patch',
                            'start_time': stamp, 'status_code': 'OK'}, {'tool_use_id': call_id})])
    from lib.providers.codex import CodexProvider
    from lib.trace.transcript_import import import_session
    trace_id, errors = import_session(CodexProvider(), str(path))
    assert not errors, errors
    assert trace_id == session

    spans = flask_client.get(f'/api/sessions/{session}/map').json['spans']
    patch_id = 'trtool-' + entry_key(session, call_id)
    assert 'hookpatch' not in {s['span_id'] for s in spans}
    span, = [s for s in spans if s['span_id'] == patch_id]
    content = flask_client.get(f"/api/sessions/{session}/spans/{span['span_id']}/content")
    assert content.status_code == 200
    attrs = content.json['attributes']
    assert attrs['file_changes'] == expected
    assert (attrs['tool_use_id'], attrs['status']) == (call_id, 'completed')


def test_patch_failure_diagnostic_survives_import(codex_home, flask_client):
    from lib.trace.trace_service import ingest_session_spans

    stamp = '2026-11-02T11:49:00'
    path, = codex_home.rglob(f'*{ITEM_SID}.jsonl')
    payload = _item('turn', {'id': 'no-detail', 'type': 'FileChange', 'status': 'failed',
                             'changes': {'known': {}}}, stamp)
    with path.open('a') as stream:
        stream.write(json.dumps(payload) + '\n')
    ingest_session_spans([({'trace_id': ITEM_SID, 'span_id': 'failedhook', 'name': 'tool.failure',
                            'start_time': stamp, 'status_code': 'ERROR'}, {
                                'tool_use_id': 'no-detail', 'tool_name': 'apply_patch',
                                'error': '文件不存在'})])
    _import(ITEM_SID)
    spans = flask_client.get(f'/api/sessions/{ITEM_SID}/map').json['spans']
    assert 'failedhook' not in {s['span_id'] for s in spans}
    failed, = [s for s in spans if s['name'] == 'tool.apply_patch' and s['status_code'] == 'ERROR']
    assert failed['status_message'] == '文件不存在'
    content = flask_client.get(f"/api/sessions/{ITEM_SID}/spans/{failed['span_id']}/content")
    assert content.json['attributes']['file_changes'] == [{'op': 'unknown', 'path': 'known'}]

    path, = codex_home.rglob(f'*{LEGACY_SID}.jsonl')
    diagnostic = 'Exit code: 1\nWall time: 0 seconds\nOutput:\n找不到上下文'
    with path.open('a') as stream:
        for payload in (
            {'type': 'custom_tool_call', 'call_id': 'failed', 'name': 'apply_patch',
             'input': '*** Begin Patch\n*** Update File: old\n@@\n-x\n+y\n*** End Patch'},
            {'type': 'custom_tool_call_output', 'call_id': 'failed', 'output': diagnostic},
        ):
            stream.write(json.dumps({'type': 'response_item', 'timestamp': stamp, 'payload': payload}) + '\n')
    _import(LEGACY_SID)
    failed, = _named(LEGACY_SID, 'tool.apply_patch')
    assert failed['status_code'] == 'ERROR'
    assert failed['attributes']['output'] == diagnostic
    assert failed['attributes']['exitCode'] == 1


def test_unparsed_patch_keeps_both_sources_on_trace_reads(codex_home, flask_client):
    from lib.trace.trace_service import ingest_session_spans

    stamp = '2026-05-01T21:00:00'
    path, = codex_home.rglob(f'*{LEGACY_SID}.jsonl')
    with path.open('a') as stream:
        for payload in (
            {'type': 'custom_tool_call', 'call_id': 'unparsed', 'name': 'apply_patch', 'input': '???'},
            {'type': 'custom_tool_call_output', 'call_id': 'unparsed', 'output': 'Invalid patch: 缺少头部'},
        ):
            stream.write(json.dumps({'type': 'response_item', 'timestamp': stamp, 'payload': payload}) + '\n')
    ingest_session_spans([({'trace_id': LEGACY_SID, 'span_id': 'echo', 'name': 'tool.failure',
                            'start_time': stamp, 'status_code': 'ERROR'},
                           {'tool_use_id': 'unparsed', 'tool_name': 'apply_patch',
                            'file_path': '文件甲', 'error': '执行失败'})])
    _import(LEGACY_SID)

    api = f'/api/sessions/{LEGACY_SID}'
    spans = flask_client.get(api + '/map').json['spans']
    patch, = [s for s in spans if s['name'] in ('tool.failure', 'tool.apply_patch')]
    assert (patch['status_code'], patch['status_message']) == ('ERROR', '执行失败')
    shallow = flask_client.get(api + '/map?shallow=1').json
    roots = ','.join(s['span_id'] for s in shallow['spans'])
    expanded = flask_client.get(api + '/subtrees?ids=' + roots).json
    body, = [s for s in shallow['spans'] + expanded['spans'] if s['span_id'] == patch['span_id']]
    content = flask_client.get(api + '/spans/' + patch['span_id'] + '/content').json
    for attrs in (body['attributes'], content['attributes']):
        assert attrs['file_path'] == '文件甲'
        assert attrs['error'] == '执行失败'
        assert attrs['output'] == 'Invalid patch: 缺少头部'
        assert not attrs.get('file_changes')


def test_failed_hook_completes_pending_patch_with_recorded_path(codex_home, flask_client):
    from lib.trace.trace_service import ingest_session_spans

    stamp = '2026-05-01T21:00:00'
    path, = codex_home.rglob(f'*{LEGACY_SID}.jsonl')
    with path.open('a') as stream:
        stream.write(json.dumps({'type': 'response_item', 'timestamp': stamp, 'payload': {
            'type': 'custom_tool_call', 'call_id': 'waiting', 'name': 'apply_patch',
            'input': '*** Begin Patch\n*** Delete File: 旧文件\n*** End Patch'}}) + '\n')
    ingest_session_spans([({'trace_id': LEGACY_SID, 'span_id': 'failedhook', 'name': 'tool.failure',
                            'start_time': stamp, 'status_code': 'ERROR'},
                           {'tool_use_id': 'waiting', 'tool_name': 'apply_patch', 'error': '操作未执行'})])
    _import(LEGACY_SID)
    api = f'/api/sessions/{LEGACY_SID}'
    spans = flask_client.get(api + '/map').json['spans']
    patch, = [s for s in spans if s['name'] in ('tool.failure', 'tool.apply_patch')]
    assert (patch['span_id'], patch['status_code']) == ('failedhook', 'ERROR')
    attrs = flask_client.get(api + '/spans/' + patch['span_id'] + '/content').json['attributes']
    assert attrs['file_changes'] == [{'path': '旧文件', 'op': 'delete'}]
    assert (attrs['status'], attrs['error']) == ('failed', '操作未执行')


def test_image_view_completed_after_steer_keeps_issuing_input(tmp_path):
    from lib.trace.codex_transcript import entry_key, read_usage_codex

    records = [json.loads(line) for line in (FIXTURES / 'artifacts_real.jsonl').read_text().splitlines()]
    meta, prompt, _, image = records[:4]
    trace = meta['payload']['id']
    steer = {**prompt, 'timestamp': image['timestamp'], 'payload': {
        **prompt['payload'], 'item': {**prompt['payload']['item'], 'id': 'steer'},
    }}
    before_steer = {**image['payload'], 'started_at_ms': image['payload']['started_at_ms'] - 1}
    path = tmp_path / 'rollout.jsonl'
    path.write_text('\n'.join(map(json.dumps, [meta, prompt, steer, {**image, 'payload': before_steer}])))
    call, = read_usage_codex(str(path)).tool_spans
    assert call['attributes']['codex_input_span_id'] == 'prompt-' + entry_key(trace, prompt['payload']['item']['id'])
