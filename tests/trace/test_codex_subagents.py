"""Codex subagents: a child thread with its own rollout, paired to the
`spawn_agent` call that created it by thread id (not by content).

Fixtures: `spawn_parent.jsonl` / `spawn_child.jsonl`, a scrubbed codex-cli
0.166.0 run that spawned one subagent ("Reply with exactly the word PING.")."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

from lib.orm.engine import get_connection

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "codex"
SID = "01a19c1a-387e-7c92-a74c-0a383e82749e"
AGENT = "01a19c1a-5269-7313-94a0-516366bc7877"
SPAWN_CALL = "exec-67dee567-0f18-43f8-b808-1c73b31d16b5"


@pytest.fixture
def codex_home(tmp_path, monkeypatch):
    from lib.providers import registry
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("REGIN_TURN_TRACE_STATE_DIR", str(tmp_path / "seen"))
    # A developer's settings may pin `transcript_projects_dir` to the real
    # ~/.codex/sessions; the provider must read this tmp home instead.
    monkeypatch.setattr(registry, "_provider_overrides", lambda pid: {})
    day = tmp_path / ".codex" / "sessions" / "2026" / "11" / "02"
    day.mkdir(parents=True)
    main = day / f"rollout-2026-11-02T15-52-06-{SID}.jsonl"
    child = day / f"rollout-2026-11-02T15-52-13-{AGENT}.jsonl"
    shutil.copyfile(FIXTURES / "spawn_parent.jsonl", main)
    shutil.copyfile(FIXTURES / "spawn_child.jsonl", child)
    return SimpleNamespace(main=str(main), child=str(child))


def _spans(trace_id: str) -> list[dict]:
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT span_id, name, agent_id, attributes, output_tokens FROM session_spans "
            "WHERE trace_id = ? ORDER BY start_time, id", (trace_id,)).fetchall()
    finally:
        conn.close()
    return [{**dict(r), "attributes": json.loads(r["attributes"] or "{}")} for r in rows]


def _post_markers() -> None:
    """What the SubagentStart / SubagentStop hooks write: Codex's own role
    name as `agent_type`, the child thread id as `agent_id`."""
    from lib.hook_plugin import post_span
    for name in ("subagent.start", "subagent.stop"):
        post_span(trace_id=SID, name=name, start_time="2026-11-02T11:52:13.300000",
                  attributes={"agent_id": AGENT, "agent_type": "default"})


def _ingest_main_then_reconcile() -> None:
    from hook_manager.handlers.turn_trace.entry import _ingest_transcript_usage
    from lib import hook_plugin
    from lib.providers.codex import CodexProvider
    from lib.trace.in_process_ingest import in_process_ingest
    provider = CodexProvider()
    hook_plugin.set_active_agent_type("codex")
    try:
        with in_process_ingest() as errors:
            _post_markers()
            _ingest_transcript_usage(SID, provider.find_session_transcript(SID), None, provider)
            provider.reconcile_subagents(SID)
    finally:
        hook_plugin.set_active_agent_type(None)
    assert not errors


def test_subagent_hook_ingests_the_parent_rollout(codex_home):
    from lib.providers.codex import CodexProvider
    payload = SimpleNamespace(session_id=SID, raw={"transcript_path": codex_home.child,
                                                   "agent_id": AGENT})
    assert CodexProvider().resolve_transcript_path(payload) == codex_home.main
    assert CodexProvider().subagent_transcript_paths(codex_home.main) == [codex_home.child]


def _of(spans: list[dict], name: str, agent_id: str | None) -> list[dict]:
    return [s for s in spans if s["name"] == name and s["agent_id"] == agent_id]


def test_subagent_nests_under_its_spawn_call(codex_home):
    _ingest_main_then_reconcile()

    spans = _spans(SID)
    (start,) = _of(spans, "subagent.start", AGENT)
    assert start["attributes"]["launch_tool_use_id"] == SPAWN_CALL
    assert start["attributes"]["child_trace_id"] == f"sa-{AGENT}"

    (prompt,) = _of(spans, "prompt", AGENT)
    assert (prompt["span_id"], prompt["attributes"]["text"]) == (
        f"prompt-sa-{AGENT}", "Reply with exactly the word PING.")
    (reply,) = _of(spans, "assistant_response", AGENT)
    assert (reply["attributes"]["text"], reply["span_id"][:8]) == ("PING", "resp-sa-")

    (main_prompt,) = _of(spans, "prompt", None)
    assert main_prompt["attributes"]["text"].startswith("Spawn one subagent")
    main_replies = [s["attributes"].get("text") for s in _of(spans, "assistant_response", None)]
    assert "PING" not in main_replies


def test_subagent_spend_lands_on_its_stop_marker_not_turn_usage(codex_home):
    _ingest_main_then_reconcile()
    stop = next(s for s in _spans(SID) if s["name"] == "subagent.stop")
    assert stop["output_tokens"] > 0
    conn = get_connection()
    try:
        n = conn.execute("SELECT COUNT(*) FROM turn_usage WHERE trace_id = ?", (SID,)).fetchone()[0]
    finally:
        conn.close()
    assert n == 4  # the parent's four response_ids only


def test_a_rollout_that_names_another_parent_is_not_paired(codex_home):
    from lib.providers.codex import CodexProvider
    from lib.trace.codex_subagents import subagent_rollouts
    lines = Path(codex_home.child).read_text().splitlines()
    meta = json.loads(lines[0])
    meta["payload"]["source"]["subagent"]["thread_spawn"]["parent_thread_id"] = "someone-else"
    meta["payload"].pop("parent_thread_id", None)
    Path(codex_home.child).write_text("\n".join([json.dumps(meta), *lines[1:]]) + "\n")
    assert subagent_rollouts(CodexProvider(), codex_home.main) == []


def test_bulk_import_skips_subagent_rollouts(codex_home):
    from lib.providers.codex import CodexProvider
    from lib.trace.transcript_import import import_transcripts
    counts = import_transcripts(CodexProvider())
    assert counts == {"imported": 1, "empty": 1, "failed": 0}
    conn = get_connection()
    try:
        assert conn.execute("SELECT COUNT(*) FROM sessions WHERE trace_id = ?",
                            (AGENT,)).fetchone()[0] == 0
    finally:
        conn.close()


def test_reconcile_is_idempotent(codex_home, tmp_path):
    _ingest_main_then_reconcile()
    first = sorted((s["span_id"], s["name"]) for s in _spans(SID)
                   if not s["name"].startswith("subagent."))
    shutil.rmtree(tmp_path / "seen", ignore_errors=True)
    _ingest_main_then_reconcile()
    second = sorted((s["span_id"], s["name"]) for s in _spans(SID)
                    if not s["name"].startswith("subagent."))
    assert second == first
