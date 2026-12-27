"""Feature #231 S3 — Identity-keyed agy DB parser, WAL rescan, subagents, import & pricing."""

from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path

import pytest

from lib import settings as settings_mod
from lib.providers.agy import AgyProvider
from lib.trace import agy_transcript, live_rescan as lr, transcript_import


# ── Minimal protobuf wire encoder for synthetic agy DB fixtures ──────────


def _varint(val: int) -> bytes:
    out = bytearray()
    while True:
        chunk = val & 0x7F
        val >>= 7
        if val:
            out.append(chunk | 0x80)
        else:
            out.append(chunk)
            return bytes(out)


def _pb_varint(field_num: int, val: int) -> bytes:
    return _varint((field_num << 3) | 0) + _varint(val)


def _pb_bytes(field_num: int, data: bytes) -> bytes:
    return _varint((field_num << 3) | 2) + _varint(len(data)) + data


def _pb_str(field_num: int, text: str) -> bytes:
    return _pb_bytes(field_num, text.encode("utf-8"))


def _pb_ts(field_num: int, seconds: int, nanos: int = 0) -> bytes:
    body = _pb_varint(1, seconds)
    if nanos:
        body += _pb_varint(2, nanos)
    return _pb_bytes(field_num, body)


def _init_conv_db(path: Path, cascade_id: str | None = None, *, wal: bool = False) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path))
    if wal:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA wal_autocheckpoint=0")
    conn.executescript(
        """
        CREATE TABLE steps (
            idx INTEGER PRIMARY KEY,
            step_type INTEGER NOT NULL DEFAULT 0,
            status INTEGER NOT NULL DEFAULT 0,
            has_subtrajectory NUMERIC NOT NULL DEFAULT 0,
            metadata BLOB,
            error_details BLOB,
            permissions BLOB,
            task_details BLOB,
            render_info BLOB,
            step_payload BLOB,
            step_format INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE executor_metadata (idx INTEGER PRIMARY KEY, data BLOB);
        CREATE TABLE gen_metadata (idx INTEGER PRIMARY KEY, data BLOB, size INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE trajectory_meta (
            trajectory_id TEXT PRIMARY KEY,
            cascade_id TEXT,
            trajectory_type INTEGER,
            source INTEGER
        );
        """
    )
    if cascade_id:
        conn.execute(
            "INSERT INTO trajectory_meta (trajectory_id, cascade_id) VALUES (?, ?)",
            (f"traj-{cascade_id}", cascade_id),
        )
    conn.commit()
    return conn


def _init_summaries_db(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path))
    conn.executescript(
        """
        CREATE TABLE conversation_parents (
            conversation_id TEXT PRIMARY KEY,
            parent_id TEXT NOT NULL
        ) WITHOUT ROWID;
        CREATE TABLE conversation_summaries (
            conversation_id TEXT PRIMARY KEY,
            title TEXT NOT NULL DEFAULT '',
            workspace_uris TEXT NOT NULL DEFAULT '[]',
            status TEXT NOT NULL DEFAULT '',
            parent_conversation_id TEXT NOT NULL DEFAULT '',
            spawner_conversation_id TEXT NOT NULL DEFAULT '',
            last_modified_time TEXT NOT NULL DEFAULT ''
        );
        """
    )
    conn.commit()
    return conn


def _user_step(
    idx: int,
    exec_id: str,
    prompt_uuid: str,
    text: str,
    created_sec: int,
    workspace_uri: str = "file:///tmp/repo",
) -> tuple:
    meta = _pb_ts(1, created_sec) + _pb_str(12, exec_id)
    p19 = (
        _pb_str(2, text)
        + _pb_bytes(12, _pb_str(12, workspace_uri))
        + _pb_str(19, prompt_uuid)
    )
    payload = _pb_varint(1, 14) + _pb_varint(4, 3) + _pb_bytes(19, p19)
    return (idx, 14, 3, meta, None, payload)


def _planner_step(
    idx: int,
    exec_id: str,
    *,
    message_id: str,
    model_id: int = 1532,
    input_tokens: int = 1000,
    output_tokens: int = 300,
    cache_creation_tokens: int = 50,
    cache_read_tokens: int = 4000,
    reasoning_tokens: int = 180,
    response_text: str | None = None,
    thinking_text: str | None = None,
    tool_calls: list[tuple[str, str, dict]] | None = None,
    started_sec: int = 1_700_000_010,
    completed_sec: int = 1_700_000_012,
    status: int = 3,
) -> tuple:
    u = (
        _pb_varint(1, model_id)
        + _pb_varint(2, input_tokens)
        + _pb_varint(3, output_tokens)
        + (_pb_varint(4, cache_creation_tokens) if cache_creation_tokens else b"")
        + (_pb_varint(5, cache_read_tokens) if cache_read_tokens else b"")
        + _pb_str(7, message_id)
        + _pb_varint(9, reasoning_tokens)
    )
    meta = (
        _pb_ts(1, started_sec)
        + _pb_ts(6, started_sec)
        + _pb_ts(8, completed_sec)
        + _pb_bytes(9, u)
        + _pb_varint(11, model_id)
        + _pb_str(12, exec_id)
    )
    p20 = b""
    if response_text:
        p20 += _pb_str(1, response_text)
    if thinking_text:
        p20 += _pb_str(3, thinking_text)
    p20 += _pb_str(6, message_id)
    for call_id, name, args in tool_calls or ():
        tc = _pb_str(1, call_id) + _pb_str(2, name) + _pb_str(3, json.dumps(args))
        p20 += _pb_bytes(7, tc)
    payload = _pb_varint(1, 15) + _pb_varint(4, status) + _pb_bytes(20, p20)
    return (idx, 15, status, meta, None, payload)


def _tool_step(
    idx: int,
    exec_id: str,
    *,
    call_id: str,
    tool_name: str,
    args: dict,
    status: int,
    started_sec: int,
    started_ns: int = 0,
    completed_sec: int | None = None,
    completed_ns: int = 0,
    output_text: str | None = None,
    error_text: str | None = None,
    error_in_payload31: bool = False,
) -> tuple:
    m4 = _pb_str(1, call_id) + _pb_str(2, tool_name) + _pb_str(3, json.dumps(args))
    meta = (
        _pb_ts(1, started_sec, started_ns)
        + _pb_bytes(4, m4)
        + _pb_ts(6, started_sec, started_ns)
        + _pb_str(12, exec_id)
    )
    if completed_sec is not None:
        meta += _pb_ts(8, completed_sec, completed_ns)

    p140_2 = _pb_str(1, output_text) if output_text else b""
    p140 = _pb_bytes(2, p140_2) if p140_2 else b""
    payload = _pb_varint(1, 132) + _pb_varint(4, status)
    if p140:
        payload += _pb_bytes(140, p140)

    error_blob = None
    if error_text:
        err_msg = _pb_str(2, error_text)
        if error_in_payload31:
            payload += _pb_bytes(31, err_msg)
        else:
            error_blob = err_msg
    return (idx, 132, status, meta, error_blob, payload)


def _exec_meta_blob(
    exec_id: str,
    *,
    model: str | None = None,
    model_id: int | None = None,
    end_step_idx: int | None = None,
) -> bytes:
    blob = _pb_str(9, exec_id)
    if end_step_idx is not None:
        blob += _pb_varint(3, end_step_idx)
    f10_1 = b""
    if model_id is not None:
        f10_1 += _pb_varint(1, model_id)
    if model is not None:
        f10_1 += _pb_str(28, model)
    if f10_1:
        blob += _pb_bytes(10, _pb_bytes(1, f10_1))
    return blob


def _gen_meta_blob(
    exec_id: str,
    *,
    model_id: int,
    slug: str | None = None,
    display_name: str | None = None,
) -> bytes:
    g1 = _pb_varint(3, model_id)
    if slug:
        g1 += _pb_str(19, slug)
    if display_name:
        g1 += _pb_str(21, display_name)
    return _pb_bytes(1, g1) + _pb_str(4, exec_id)


def _insert_steps(conn: sqlite3.Connection, rows: list[tuple]) -> None:
    conn.executemany(
        "INSERT INTO steps (idx, step_type, status, metadata, error_details, step_payload) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        rows,
    )
    conn.commit()


@pytest.fixture(autouse=True)
def _isolate_settings(monkeypatch):
    monkeypatch.setattr(settings_mod.settings, "providers", {})


def _provider(tmp_path: Path) -> AgyProvider:
    conv_dir = tmp_path / "conversations"
    conv_dir.mkdir(parents=True, exist_ok=True)
    return AgyProvider({"transcript_projects_dir": str(conv_dir)})


# ── Acceptance Scenario 1 (R5, I5, I6) ───────────────────────────────────


def _seed_parallel_db(db_path: Path) -> None:
    conn = _init_conv_db(db_path, "conv-parallel")
    conn.execute(
        "INSERT INTO executor_metadata (idx, data) VALUES (0, ?)",
        (_exec_meta_blob("exec-1", model="gemini-4-neon-high", model_id=1532, end_step_idx=5),),
    )
    _insert_steps(
        conn,
        [
            _user_step(0, "exec-1", "prompt-uuid-1", "inspect files", 1_700_000_000),
            _planner_step(
                1,
                "exec-1",
                message_id="msg-parallel-1",
                model_id=1532,
                input_tokens=2000,
                output_tokens=550,
                cache_creation_tokens=100,
                cache_read_tokens=15000,
                reasoning_tokens=340,
                thinking_text="checking parallel tools",
                tool_calls=[
                    ("call_done", "run_command", {"CommandLine": "echo ok"}),
                    ("call_err", "read_file", {"Path": "/missing.py"}),
                    ("call_cancel", "run_command", {"CommandLine": "sleep 99"}),
                    ("call_running", "grep_search", {"Query": "foo", "SearchPath": "."}),
                ],
            ),
            # Deliberately OUT OF ORDER relative to payload.20.7[]:
            _tool_step(
                2,
                "exec-1",
                call_id="call_running",
                tool_name="grep_search",
                args={"Query": "foo", "SearchPath": "."},
                status=2,
                started_sec=1_700_000_020,
            ),
            _tool_step(
                3,
                "exec-1",
                call_id="call_cancel",
                tool_name="run_command",
                args={"CommandLine": "sleep 99"},
                status=6,
                started_sec=1_700_000_021,
                started_ns=100_000_000,
                completed_sec=1_700_000_023,
                completed_ns=600_000_000,
                output_text="terminated",
            ),
            _tool_step(
                4,
                "exec-1",
                call_id="call_err",
                tool_name="read_file",
                args={"Path": "/missing.py"},
                status=7,
                started_sec=1_700_000_022,
                started_ns=0,
                completed_sec=1_700_000_022,
                completed_ns=250_000_000,
                error_text="file does not exist",
                error_in_payload31=True,
            ),
            _tool_step(
                5,
                "exec-1",
                call_id="call_done",
                tool_name="run_command",
                args={"CommandLine": "echo ok"},
                status=3,
                started_sec=1_700_000_020,
                started_ns=0,
                completed_sec=1_700_000_021,
                completed_ns=750_000_000,
                output_text="ok\n",
            ),
        ],
    )
    conn.close()


def _assert_parallel_turn_usage(usage) -> None:
    turn = usage.turns[0]
    assert (
        turn.message_id,
        turn.input_tokens,
        turn.cache_read_tokens,
        turn.cache_creation_tokens,
        turn.output_tokens,
        turn.reasoning_tokens,
        turn.context_used,
        usage.output_tokens,
    ) == ("msg-parallel-1", 2000, 15000, 100, 550, 340, 17100, 550)


def _assert_parallel_tool_spans(usage) -> None:
    turn = usage.turns[0]
    by_call_id = {s["attributes"]["tool_use_id"]: s for s in usage.tool_spans}
    assert set(by_call_id.keys()) == {"call_done", "call_err", "call_cancel"}

    summary = {
        cid: (s["turn_uuid"], s["name"], s["status_code"], s["attributes"]["status"], s["duration_ms"])
        for cid, s in by_call_id.items()
    }
    assert summary == {
        "call_done": (turn.uuid, "tool.Bash", "OK", "completed", 1750),
        "call_err": (turn.uuid, "tool.Read", "ERROR", "error", 250),
        "call_cancel": (turn.uuid, "tool.Bash", "ERROR", "canceled", 2500),
    }
    assert by_call_id["call_done"]["attributes"]["stdout"] == "ok\n"
    assert by_call_id["call_err"]["attributes"]["error"] == "file does not exist"

    tc_status = {tc["id"]: tc["is_error"] for tc in turn.tool_calls}
    assert tc_status == {
        "call_done": False,
        "call_err": True,
        "call_cancel": True,
        "call_running": None,
    }
    assert usage.tool_use_to_turn_uuid["call_running"] == turn.uuid


def test_agy_db_parser_call_id_and_statuses(tmp_path: Path):
    """Parallel tool calls on step_type=15 join out-of-order step_type=132 rows
    strictly by call_id; status=2 is excluded from settled tool_spans and sets
    main_turn_open=True; TurnUsage carries exact tokens without double-counting."""
    provider = _provider(tmp_path)
    db_path = provider.transcript_projects_dir() / "conv-parallel.db"
    _seed_parallel_db(db_path)

    usage = provider.parse_transcript(str(db_path))
    assert usage is not None
    assert (usage.model, usage.main_turn_open, len(usage.turns)) == (
        "gemini-4-neon-high",
        True,
        1,
    )
    _assert_parallel_turn_usage(usage)
    _assert_parallel_tool_spans(usage)


# ── Acceptance Scenario 2 (R5, I5) ───────────────────────────────────────


def test_agy_db_parser_execution_id_anchoring(tmp_path: Path):
    """USER_INPUT idx=0 (exec A, zero planner steps) followed by USER_INPUT idx=1
    (exec B, two planner steps) anchors both exec B turns strictly to idx=1's
    prompt_uuid while idx=0 owns zero planner turns."""
    provider = _provider(tmp_path)
    db_path = provider.transcript_projects_dir() / "conv-anchor.db"
    conn = _init_conv_db(db_path, "conv-anchor")
    _insert_steps(
        conn,
        [
            _user_step(0, "exec-A", "prompt-uuid-A", "abandoned prompt", 1_700_000_000),
            _user_step(1, "exec-B", "prompt-uuid-B", "real prompt", 1_700_000_010),
            _planner_step(
                2,
                "exec-B",
                message_id="msg-B-1",
                response_text="step one",
                started_sec=1_700_000_011,
                completed_sec=1_700_000_012,
            ),
            _planner_step(
                3,
                "exec-B",
                message_id="msg-B-2",
                response_text="step two",
                started_sec=1_700_000_013,
                completed_sec=1_700_000_014,
            ),
        ],
    )
    conn.close()

    usage = provider.parse_transcript(str(db_path))
    assert usage is not None
    assert len(usage.turns) == 2
    assert [t.prompt_uuid for t in usage.turns] == ["prompt-uuid-B", "prompt-uuid-B"]
    assert sum(1 for t in usage.turns if t.prompt_uuid == "prompt-uuid-A") == 0
    assert usage.prompt_texts == {
        "prompt-uuid-A": "abandoned prompt",
        "prompt-uuid-B": "real prompt",
    }
    assert "prompt-uuid-A" in usage.prompt_timestamps
    assert "prompt-uuid-B" in usage.prompt_timestamps
    assert usage.main_turn_open is False


# ── Acceptance Scenario 3 (R5, I6) ───────────────────────────────────────


def test_agy_live_rescan_wal_freshness(tmp_path: Path, monkeypatch):
    """When conversations/<id>.db mtime is unchanged while <id>.db-wal advances
    with a new step, live_rescan detects the WAL change and re-parses it."""
    provider = _provider(tmp_path)
    db_path = provider.transcript_projects_dir() / "conv-wal.db"
    wal_path = Path(f"{db_path}-wal")

    # Open in WAL mode with autocheckpoint disabled so writes stay in -wal.
    writer = _init_conv_db(db_path, "conv-wal", wal=True)
    _insert_steps(
        writer,
        [
            _user_step(0, "exec-1", "p-wal-1", "hello", 1_700_000_000),
            _planner_step(1, "exec-1", message_id="msg-wal-1", response_text="first"),
        ],
    )
    # Pin main .db mtime to a fixed historical timestamp.
    pinned_mtime = 1_700_000_000.0
    os.utime(db_path, (pinned_mtime, pinned_mtime))

    parsed_turn_counts: list[int] = []

    def _capture_ingest(trace_id, path, fallback_model, prov, **kwargs):
        usage = prov.parse_transcript(path)
        parsed_turn_counts.append(len(usage.turns) if usage else 0)
        return (usage.model if usage else None, None, usage.main_turn_open if usage else None)

    monkeypatch.setattr(lr, "_find_main_transcript", lambda tid: str(db_path))
    monkeypatch.setattr(lr, "_session_provider", lambda tid: provider)
    monkeypatch.setattr(
        "hook_manager.handlers.turn_trace.entry._ingest_transcript_usage",
        _capture_ingest,
    )
    lr._last_mtime.clear()
    lr._rescan_gate.clear()
    lr._running.clear()

    # First rescan sees turn 1 and primes the throttle gate.
    lr._do_rescan("conv-wal")
    assert parsed_turn_counts == [1]
    assert lr._should_skip_rescan("conv-wal", str(db_path)) is True

    # Write a second step into the WAL while leaving main .db mtime untouched.
    _insert_steps(
        writer,
        [_planner_step(2, "exec-1", message_id="msg-wal-2", response_text="second")],
    )
    assert wal_path.is_file()
    os.utime(db_path, (pinned_mtime, pinned_mtime))
    future_wal = pinned_mtime + 120.0
    os.utime(wal_path, (future_wal, future_wal))

    # Throttle gate MUST detect the WAL write even though .db mtime is unchanged.
    assert os.path.getmtime(db_path) == pinned_mtime
    assert lr._should_skip_rescan("conv-wal", str(db_path)) is False

    # Rescan MUST re-parse and observe the newly written step in WAL.
    lr._do_rescan("conv-wal")
    assert parsed_turn_counts == [1, 2]

    writer.close()
    lr._last_mtime.clear()
    lr._rescan_gate.clear()


# ── Additional R5 coverage: main_turn_open, model fallback, summaries, import ──


def test_agy_main_turn_open_signals(tmp_path: Path):
    """main_turn_open is True on unsettled planner tool_calls OR active
    executor_metadata lacking end_step_idx, and False once settled even if an
    earlier abandoned execution lacked end_step_idx."""
    provider = _provider(tmp_path)

    # Case 1: latest planner has an unsettled tool_call (no step_type=132 yet)
    db1 = provider.transcript_projects_dir() / "open-tool.db"
    c1 = _init_conv_db(db1, "open-tool")
    _insert_steps(
        c1,
        [
            _user_step(0, "exec-1", "p1", "go", 1_700_000_000),
            _planner_step(
                1,
                "exec-1",
                message_id="m1",
                tool_calls=[("call_pending", "read_file", {"Path": "a.py"})],
            ),
        ],
    )
    c1.close()
    assert provider.parse_transcript(str(db1)).main_turn_open is True

    # Case 2: active execution's executor_metadata lacks end_step_idx
    db2 = provider.transcript_projects_dir() / "open-exec.db"
    c2 = _init_conv_db(db2, "open-exec")
    c2.execute(
        "INSERT INTO executor_metadata (idx, data) VALUES (0, ?)",
        (_exec_meta_blob("exec-live", model="gemini-4-neon-high", end_step_idx=None),),
    )
    _insert_steps(
        c2,
        [
            _user_step(0, "exec-live", "p2", "hi", 1_700_000_000),
            _planner_step(1, "exec-live", message_id="m2", response_text="partial"),
        ],
    )
    c2.close()
    assert provider.parse_transcript(str(db2)).main_turn_open is True

    # Case 3: earlier abandoned exec lacks end_step_idx, latest active exec HAS end_step_idx
    db3 = provider.transcript_projects_dir() / "closed-after-abandoned.db"
    c3 = _init_conv_db(db3, "closed-after-abandoned")
    c3.executemany(
        "INSERT INTO executor_metadata (idx, data) VALUES (?, ?)",
        [
            (0, _exec_meta_blob("exec-old", model="gemini-4-neon-high", end_step_idx=None)),
            (1, _exec_meta_blob("exec-done", model="gemini-4-neon-high", end_step_idx=2)),
        ],
    )
    _insert_steps(
        c3,
        [
            _user_step(0, "exec-old", "p-old", "cancel", 1_700_000_000),
            _user_step(1, "exec-done", "p-done", "finish", 1_700_000_010),
            _planner_step(2, "exec-done", message_id="m3", response_text="all done"),
        ],
    )
    c3.close()
    assert provider.parse_transcript(str(db3)).main_turn_open is False


def test_agy_model_resolution_precedence(tmp_path: Path):
    """Resolve model_id via executor_metadata -> gen_metadata (f19/f21) -> MODEL_IDS."""
    provider = _provider(tmp_path)

    # Tier 2: gen_metadata f19 and f21 display-name fallback when executor_metadata is empty
    db_gen = provider.transcript_projects_dir() / "gen-only.db"
    c = _init_conv_db(db_gen, "gen-only")
    c.executemany(
        "INSERT INTO gen_metadata (idx, data) VALUES (?, ?)",
        [
            (0, _gen_meta_blob("exec-1", model_id=1901, slug="gemini-4-carbon")),
            (1, _gen_meta_blob("exec-2", model_id=1902, display_name="Gemini Helium (High)")),
        ],
    )
    _insert_steps(
        c,
        [
            _planner_step(0, "exec-1", message_id="m-gen-1", model_id=1901, response_text="a"),
            _planner_step(1, "exec-2", message_id="m-gen-2", model_id=1902, response_text="b"),
        ],
    )
    c.close()
    u_gen = provider.parse_transcript(str(db_gen))
    assert [t.model for t in u_gen.turns] == ["gemini-4-carbon", "gemini-4-helium-high"]

    # Tier 3: offline MODEL_IDS fallback when both metadata tables are empty
    db_off = provider.transcript_projects_dir() / "offline-only.db"
    c2 = _init_conv_db(db_off, "offline-only")
    _insert_steps(
        c2,
        [_planner_step(0, "exec-off", message_id="m-off", model_id=1532, response_text="c")],
    )
    c2.close()
    u_off = provider.parse_transcript(str(db_off))
    assert u_off.model == agy_transcript.MODEL_IDS[1532]


def _seed_summaries_fixture(provider: AgyProvider) -> tuple[Path, Path, Path]:
    conv_dir = provider.transcript_projects_dir()
    summaries_db = provider.summaries_db_path()
    main_db = conv_dir / "parent-1.db"
    cm = _init_conv_db(main_db, "parent-1")
    _insert_steps(
        cm,
        [
            _user_step(0, "exec-p", "p-parent", "run subagents", 1_700_000_000),
            _planner_step(
                1,
                "exec-p",
                message_id="m-parent",
                tool_calls=[
                    ("call_sub1", "invoke_subagent", {"Role": "Verifier", "Prompt": "check diff"}),
                ],
            ),
            _tool_step(
                2,
                "exec-p",
                call_id="call_sub1",
                tool_name="invoke_subagent",
                args={"Role": "Verifier", "Prompt": "check diff"},
                status=3,
                started_sec=1_700_000_010,
                completed_sec=1_700_000_020,
                output_text='Created:\n{"conversationId": "child-1"}',
            ),
        ],
    )
    cm.close()

    for cid in ("child-1", "child-2"):
        cc = _init_conv_db(conv_dir / f"{cid}.db", cid)
        _insert_steps(
            cc,
            [_planner_step(0, f"exec-{cid}", message_id=f"m-{cid}", response_text=f"hi {cid}")],
        )
        cc.close()

    stray_db = conv_dir / "not-a-conversation.db"
    cs = sqlite3.connect(str(stray_db))
    cs.execute("CREATE TABLE other (id INTEGER PRIMARY KEY)")
    cs.commit()
    cs.close()

    sc = _init_summaries_db(summaries_db)
    sc.execute(
        "INSERT INTO conversation_summaries "
        "(conversation_id, title, status, last_modified_time) VALUES (?, ?, ?, ?)",
        ("parent-1", "Audit WAL freshness", "CASCADE_RUN_STATUS_IDLE", "2026-12-26 05:15:35.500000+00:00"),
    )
    sc.execute(
        "INSERT INTO conversation_summaries "
        "(conversation_id, parent_conversation_id, spawner_conversation_id, last_modified_time) "
        "VALUES (?, ?, ?, ?)",
        ("child-1", "parent-1", "parent-1", "2026-12-26 05:16:00+00:00"),
    )
    sc.execute(
        "INSERT INTO conversation_parents (conversation_id, parent_id) VALUES (?, ?)",
        ("child-2", "parent-1"),
    )
    sc.commit()
    sc.close()
    return main_db, stray_db, summaries_db


def test_agy_summaries_title_subagent_discovery_and_import_filtering(tmp_path: Path):
    """Reads title + last_modified_time and discovers subagents from both
    conversation_parents and conversation_summaries; transcript_import skips
    non-conversation DBs (no steps table) and subagent DBs."""
    provider = _provider(tmp_path)
    conv_dir = provider.transcript_projects_dir()
    main_db, stray_db, summaries_db = _seed_summaries_fixture(provider)

    from datetime import datetime

    usage = provider.parse_transcript(str(main_db))
    assert usage is not None
    expected_title_ts = (
        datetime.fromisoformat("2026-12-26 05:15:35.500000+00:00")
        .astimezone()
        .replace(tzinfo=None)
        .isoformat()
    )
    assert (usage.title, usage.title_timestamp) == (
        "Audit WAL freshness",
        expected_title_ts,
    )
    assert {Path(p).stem for p in provider.subagent_transcript_paths(str(main_db))} == {
        "child-1",
        "child-2",
    }
    assert agy_transcript.spawn_edges(main_db)["child-1"] == ("call_sub1", "Verifier", "check diff")
    assert transcript_import.importable(provider) is True
    assert [
        transcript_import._agy_trace_id(str(p))
        for p in (main_db, conv_dir / "child-1.db", conv_dir / "child-2.db", stray_db, summaries_db)
    ] == ["parent-1", None, None, None, None]


def test_agy_subagent_wal_freshness_defeats_throttle(tmp_path: Path, monkeypatch):
    """When main .db is static while a subagent .db-wal advances, live_rescan
    defeats the throttle and reconciles subagents with live=True."""
    provider = _provider(tmp_path)
    conv_dir = provider.transcript_projects_dir()
    main_db = conv_dir / "parent-wal.db"
    sub_db = conv_dir / "sub-wal.db"

    cm = _init_conv_db(main_db, "parent-wal")
    _insert_steps(cm, [_user_step(0, "exec-m", "p-m", "delegate", 1_700_000_000)])
    cm.close()

    sub_writer = _init_conv_db(sub_db, "sub-wal", wal=True)
    _insert_steps(sub_writer, [_planner_step(0, "exec-s", message_id="m-s1", response_text="s1")])

    sc = _init_summaries_db(provider.summaries_db_path())
    sc.execute(
        "INSERT INTO conversation_parents (conversation_id, parent_id) VALUES (?, ?)",
        ("sub-wal", "parent-wal"),
    )
    sc.commit()
    sc.close()

    pinned = 1_700_000_000.0
    os.utime(main_db, (pinned, pinned))
    os.utime(sub_db, (pinned, pinned))

    reconciled: list[bool] = []
    monkeypatch.setattr(lr, "_find_main_transcript", lambda tid: str(main_db))
    monkeypatch.setattr(lr, "_session_provider", lambda tid: provider)
    monkeypatch.setattr(
        "hook_manager.handlers.turn_trace.entry._ingest_transcript_usage",
        lambda *a, **k: (None, None, False),
    )
    monkeypatch.setattr(
        provider, "reconcile_subagents", lambda sid, *, live=False: reconciled.append(live)
    )
    lr._last_mtime.clear()
    lr._rescan_gate.clear()
    lr._running.clear()

    lr._do_rescan("parent-wal")
    assert reconciled == [True]
    assert lr._should_skip_rescan("parent-wal", str(main_db)) is True

    _insert_steps(sub_writer, [_planner_step(1, "exec-s", message_id="m-s2", response_text="s2")])
    sub_wal = Path(f"{sub_db}-wal")
    os.utime(sub_db, (pinned, pinned))
    os.utime(sub_wal, (pinned + 60.0, pinned + 60.0))

    assert lr._should_skip_rescan("parent-wal", str(main_db)) is False
    lr._do_rescan("parent-wal")
    assert reconciled == [True, True]

    sub_writer.close()
    lr._last_mtime.clear()
    lr._rescan_gate.clear()


def test_agy_running_planner_step_excluded_until_settled(tmp_path: Path):
    """An in-flight step_type=15 (status=2) must NOT emit a premature TurnUsage
    that would poison the seen-uuid cache, while still marking main_turn_open=True."""
    provider = _provider(tmp_path)
    db_path = provider.transcript_projects_dir() / "conv-streaming.db"
    conn = _init_conv_db(db_path, "conv-streaming")
    _insert_steps(
        conn,
        [
            _user_step(0, "exec-1", "p-stream", "write code", 1_700_000_000),
            _planner_step(
                1,
                "exec-1",
                message_id="msg-in-flight",
                input_tokens=0,
                output_tokens=0,
                cache_creation_tokens=0,
                cache_read_tokens=0,
                reasoning_tokens=0,
                response_text=None,
                status=2,
            ),
        ],
    )
    conn.close()

    usage = provider.parse_transcript(str(db_path))
    assert usage is not None
    assert usage.turns == []
    assert usage.main_turn_open is True
    assert usage.prompt_texts == {"p-stream": "write code"}


def test_agy_import_transcripts_end_to_end(tmp_path: Path, monkeypatch):
    """Real in_process_ingest() import against the test SQLite store: imports
    main sessions (with naive local timestamps), skips subagents & stray DBs,
    and reconciles subagents with zero ingest errors."""
    from lib.orm.engine import get_connection

    provider = _provider(tmp_path)
    _seed_summaries_fixture(provider)
    monkeypatch.setenv("REGIN_TURN_TRACE_STATE_DIR", str(tmp_path / "state"))

    counts = transcript_import.import_transcripts(provider)
    assert counts == {"imported": 1, "empty": 3, "failed": 0}

    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT name, agent_id, attributes FROM session_spans WHERE trace_id = ?",
            ("parent-1",),
        ).fetchall()
    finally:
        conn.close()

    spans = [(r["name"], r["agent_id"], json.loads(r["attributes"] or "{}")) for r in rows]
    assert {"prompt", "session.title", "tool.Agent", "subagent.start", "subagent.stop"} <= {
        name for name, _aid, _attrs in spans
    }
    sub_starts = {
        attrs["agent_id"]: attrs
        for name, _aid, attrs in spans
        if name == "subagent.start"
    }
    assert set(sub_starts) == {"child-1", "child-2"}
    assert (
        sub_starts["child-1"]["launch_tool_use_id"],
        sub_starts["child-1"]["description"],
        sub_starts["child-1"]["prompt"],
    ) == ("call_sub1", "Verifier", "check diff")


@pytest.mark.parametrize(
    ("error_blob", "error_payload", "message"),
    [
        (
            None,
            _pb_bytes(24, _pb_bytes(3, _pb_str(2, "RESOURCE_EXHAUSTED (code 429): Individual quota reached."))),
            "RESOURCE_EXHAUSTED (code 429): Individual quota reached.",
        ),
        (
            _pb_str(2, "RESOURCE_EXHAUSTED from error_details"),
            _pb_bytes(24, _pb_bytes(3, _pb_str(2, "   "))),
            "RESOURCE_EXHAUSTED from error_details",
        ),
        (
            _pb_str(2, "   "),
            _pb_bytes(24, _pb_bytes(3, _pb_str(2, " \n "))),
            "agy error step (step_type=17)",
        ),
    ],
)
def test_agy_error_step_surfaces_as_api_error_span(
    tmp_path: Path,
    error_blob: bytes | None,
    error_payload: bytes,
    message: str,
):
    """A quota/API failure ends the turn with a step_type=17 and nothing else;
    without a span the trace stops mid-conversation with no stated reason."""
    provider = _provider(tmp_path)
    db_path = provider.transcript_projects_dir() / "conv-quota.db"
    conn = _init_conv_db(db_path, "conv-quota")
    error_meta = _pb_ts(1, 1_700_000_050) + _pb_str(12, "exec-1")
    _insert_steps(
        conn,
        [
            _user_step(0, "exec-1", "p-quota", "do the thing", 1_700_000_000),
            (1, 17, 3, error_meta, error_blob, error_payload),
        ],
    )
    conn.close()

    usage = provider.parse_transcript(str(db_path))
    assert usage is not None
    errors = [s for s in usage.tool_spans if s["name"] == "harness.api_error"]
    assert len(errors) == 1
    span = errors[0]
    assert span["status_code"] == "ERROR"
    assert span["parent_id"] == "prompt-p-quota"
    assert span["attributes"]["label"] == message
    assert span["attributes"]["step_idx"] == 1
    assert span["span_id"].startswith("apierr-")


def test_agy_latest_model_prefers_user_prompted_turn_over_internal_worker(tmp_path: Path):
    """Orchestrator sessions spawn system-triggered worker executions using
    internal models (e.g. `gemini-flash-worker-agy`) with no USER_INPUT step.
    Session-level `usage.model` must keep the user-prompted model while each
    worker TurnUsage preserves its own model for tracing/cost."""
    provider = _provider(tmp_path)
    db_path = provider.transcript_projects_dir() / "conv-orch-worker.db"
    conn = _init_conv_db(db_path, "conv-orch-worker")
    conn.executemany(
        "INSERT INTO executor_metadata (idx, data) VALUES (?, ?)",
        [
            (0, _exec_meta_blob("exec-user", model="gemini-pro-orchestrator-neon", model_id=1537, end_step_idx=2)),
            (1, _exec_meta_blob("exec-worker", model="gemini-flash-worker-agy", model_id=1669, end_step_idx=4)),
        ],
    )
    _insert_steps(
        conn,
        [
            _user_step(0, "exec-user", "p-orch", "fix defect", 1_700_000_000),
            _planner_step(1, "exec-user", message_id="m-orch", model_id=1537, response_text="planning"),
            _planner_step(3, "exec-worker", message_id="m-worker", model_id=1669, response_text="worker step"),
        ],
    )
    conn.close()

    usage = provider.parse_transcript(str(db_path))
    assert usage is not None
    assert usage.model == "gemini-pro-orchestrator-neon"
    assert [t.model for t in usage.turns] == [
        "gemini-pro-orchestrator-neon",
        "gemini-flash-worker-agy",
    ]
    assert usage.turns[0].prompt_uuid == "p-orch"
    assert usage.turns[1].prompt_uuid is None

    # Subagent DB with no USER_INPUT steps still resolves its latest turn model.
    sub_path = provider.transcript_projects_dir() / "conv-sub-worker.db"
    sc = _init_conv_db(sub_path, "conv-sub-worker")
    sc.execute(
        "INSERT INTO executor_metadata (idx, data) VALUES (?, ?)",
        (0, _exec_meta_blob("exec-sub", model="gemini-flash-worker-agy", model_id=1669, end_step_idx=1)),
    )
    _insert_steps(
        sc,
        [_planner_step(0, "exec-sub", message_id="m-sub", model_id=1669, response_text="sub work")],
    )
    sc.close()

    sub_usage = provider.parse_transcript(str(sub_path))
    assert sub_usage is not None
    assert sub_usage.model == "gemini-flash-worker-agy"


def _sys_task_notification(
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


def test_agy_continuation_exec_inherits_owning_prompt_and_timeout_status(tmp_path: Path):
    """Reactive wakeups in agy (task_notification, agent_message, plan handoff)
    allocate a fresh execution_id with no USER_INPUT step. Their notifications
    and tool spans must inherit the owning USER_INPUT's prompt anchor and
    source_prompt_id (never a phantom execution_id), and timeout pings must
    carry status='running' rather than 'completed'."""
    provider = _provider(tmp_path)
    db_path = provider.transcript_projects_dir() / "conv-continuation.db"
    conn = _init_conv_db(db_path, "conv-continuation")
    _insert_steps(
        conn,
        [
            _user_step(0, "exec-1", "prompt-uuid-1", "run tests", 1_700_000_000),
            _sys_task_notification(
                1,
                "exec-wakeup-timeout",
                summary="Run pytest: Notification timeout reached",
                task_id="conv-continuation/task-9",
                result_text="Background command is still running after 120s: pytest",
                created_sec=1_700_000_120,
            ),
            _planner_step(
                2,
                "exec-wakeup-timeout",
                message_id="msg-silent",
                tool_calls=[
                    ("call_mt", "manage_task", {"Action": "status", "TaskId": "t9"}),
                    ("call_late", "read_file", {"Path": "x.py"}),
                ],
                started_sec=1_700_000_121,
                completed_sec=1_700_000_122,
            ),
            _tool_step(
                3,
                "exec-wakeup-timeout",
                call_id="call_mt",
                tool_name="manage_task",
                args={"Action": "status", "TaskId": "t9"},
                status=3,
                started_sec=1_700_000_122,
                completed_sec=1_700_000_123,
                output_text="still running",
            ),
            _sys_task_notification(
                4,
                "exec-wakeup-done",
                summary="Run pytest finished",
                task_id="conv-continuation/task-9",
                result_text="Command exited with code 0.",
                created_sec=1_700_000_180,
            ),
            _sys_task_notification(
                5,
                "exec-wakeup-done",
                summary="Check still running shells finished",
                task_id="conv-continuation/task-10",
                result_text=(
                    '[Message] timestamp=2026-12-27T04:05:00Z sender=conv/task-10 '
                    'content=Task id "conv/task-10" finished with result:\n'
                    'stdout mentions: Background command is still running after 120s'
                ),
                created_sec=1_700_000_185,
            ),
            _user_step(6, "exec-2", "prompt-uuid-2", "follow-up", 1_700_000_200),
            _tool_step(
                7,
                "exec-wakeup-timeout",
                call_id="call_late",
                tool_name="read_file",
                args={"Path": "x.py"},
                status=3,
                started_sec=1_700_000_201,
                completed_sec=1_700_000_202,
                output_text="ok",
            ),
        ],
    )
    conn.close()

    usage = provider.parse_transcript(str(db_path))
    assert usage is not None
    valid_prompt_ids = set(usage.prompt_ids.values())
    assert valid_prompt_ids == {"exec-1", "exec-2"}

    # Continuation planner turn keeps prompt_uuid=None (for _latest_model),
    # while its declared calls carry the owning user prompt's source_prompt_id.
    assert usage.turns[0].prompt_uuid is None
    assert {tc["source_prompt_id"] for tc in usage.turns[0].tool_calls} == {"exec-1"}

    by_kind = {
        s["attributes"].get("tool_use_id") or s["attributes"].get("summary"): s
        for s in usage.tool_spans
    }
    timeout_tn = by_kind["Run pytest: Notification timeout reached"]
    done_tn = by_kind["Run pytest finished"]
    stdout_tn = by_kind["Check still running shells finished"]
    mt_span = by_kind["call_mt"]
    late_span = by_kind["call_late"]

    assert timeout_tn["parent_id"] == "prompt-prompt-uuid-1"
    assert timeout_tn["attributes"]["source_prompt_id"] == "exec-1"
    assert timeout_tn["attributes"]["status"] == "running"

    assert done_tn["parent_id"] == "prompt-prompt-uuid-1"
    assert done_tn["attributes"]["source_prompt_id"] == "exec-1"
    assert done_tn["attributes"]["status"] == "completed"

    # Finished command whose title/stdout mentions "still running" must stay completed.
    assert stdout_tn["attributes"]["status"] == "completed"

    assert mt_span["attributes"]["source_prompt_id"] == "exec-1"
    # Even settling after USER_INPUT #2, exec-wakeup-timeout stays pinned to prompt 1.
    assert late_span["attributes"]["source_prompt_id"] == "exec-1"

    # Zero-prompt DB (e.g. subagent) must never stamp an unmatched source_prompt_id.
    sub_path = provider.transcript_projects_dir() / "conv-sub-noprompt.db"
    sc = _init_conv_db(sub_path, "conv-sub-noprompt")
    _insert_steps(
        sc,
        [
            _planner_step(
                0,
                "exec-sub-only",
                message_id="msg-sub",
                tool_calls=[("call_sub", "read_file", {"Path": "a.py"})],
            ),
            _tool_step(
                1,
                "exec-sub-only",
                call_id="call_sub",
                tool_name="read_file",
                args={"Path": "a.py"},
                status=3,
                started_sec=1_700_000_010,
                completed_sec=1_700_000_011,
                output_text="hi",
            ),
        ],
    )
    sc.close()
    sub_usage = provider.parse_transcript(str(sub_path))
    assert sub_usage is not None
    assert "source_prompt_id" not in sub_usage.tool_spans[0]["attributes"]
    assert sub_usage.turns[0].tool_calls[0]["source_prompt_id"] is None
