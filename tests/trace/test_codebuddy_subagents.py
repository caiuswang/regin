"""CodeBuddy-family subagents: their hooks fire under the parent session with
the subagent's own file as `transcript_path`; their prompt and turns must land
tagged with `agent_id`, never as the main conversation's."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from lib.orm.engine import get_connection

SID = "01a17c75-a2b9-73c4-93de-5c25cc12bf1c"
PROMPT_ONE = "Translate common.json"
PROMPT_TWO = "Translate shell.json"


def _rec(**kw) -> dict:
    return kw


def _main_records() -> list[dict]:
    pd = {"conversationRequestId": "req-1", "messageId": "m1", "model": "hy3"}
    return [
        _rec(id="u1", type="message", role="user", timestamp=1793089446677,
             content=[{"type": "input_text", "text": "fix D348"}],
             providerData={"conversationRequestId": "req-1"}),
        _rec(id="c1", type="function_call", callId="call-one", name="Agent", timestamp=1793089683686,
             arguments=json.dumps({"description": "common", "prompt": PROMPT_ONE}), providerData=pd),
        _rec(id="c2", type="function_call", callId="call-two", name="Agent", timestamp=1793089683690,
             arguments=json.dumps({"description": "shell", "prompt": PROMPT_TWO}), providerData=pd),
        _rec(id="r1", type="function_call_result", callId="call-one", name="Agent",
             status="completed", timestamp=1793090323751, output={"type": "text", "text": "done 1"}),
        _rec(id="r2", type="function_call_result", callId="call-two", name="Agent",
             status="completed", timestamp=1793090323757, output={"type": "text", "text": "done 2"}),
        _rec(id="cmp_1", type="message", role="user", timestamp=1793090589082,
             content=[{"type": "input_text", "text": "<conversation_history_summary>…"}],
             providerData={"isCompactInternal": True, "isSummary": True,
                           "conversationRequestId": "req-1"}),
        _rec(id="u2", type="message", role="user", timestamp=1793090589477,
             content=[{"type": "input_text", "text": "Please continue with the conversation"}],
             providerData={"isCompactInternal": True, "skipRun": False,
                           "conversationRequestId": "req-1"}),
        _rec(id="a9", type="message", role="assistant", timestamp=1793090600000,
             content=[{"type": "output_text", "text": "All six done."}],
             providerData={"conversationRequestId": "req-1", "messageId": "m9", "model": "hy3"}),
        _rec(id="u3", type="message", role="user", timestamp=1793090975000,
             content=[{"type": "input_text", "text": "what's going on now"}],
             providerData={"startsNewUserRequest": True, "conversationRequestId": "req-2"}),
        _rec(id="a10", type="message", role="assistant", timestamp=1793090980000,
             content=[{"type": "output_text", "text": "Finishing up."}],
             providerData={"conversationRequestId": "req-2", "messageId": "m10", "model": "hy3"}),
    ]


def _sub_records(sub_sid: str, prompt: str, ts: int) -> list[dict]:
    pd = {"conversationRequestId": f"req-{sub_sid}", "messageId": f"m-{sub_sid}",
          "model": "hy3", "usage": {"inputTokens": 1000, "outputTokens": 40,
                                    "inputTokensDetails": [{"cached_tokens": 600}]}}
    return [
        _rec(id=f"{sub_sid}-u", type="message", role="user", timestamp=ts,
             content=[{"type": "input_text", "text": prompt}]),
        _rec(id=f"{sub_sid}-nudge", type="message", role="user", timestamp=ts + 5,
             content=[{"type": "input_text",
                       "text": '<system-reminder data-role="error-recovery">Stream timeout'}],
             providerData={"isMeta": True, "startsNewUserRequest": False}),
        _rec(id=f"{sub_sid}-r", type="reasoning", timestamp=ts + 10, providerData=pd,
             rawContent=[{"type": "reasoning_text", "text": "thinking about " + prompt}]),
        _rec(id=f"{sub_sid}-a", type="message", role="assistant", timestamp=ts + 20, providerData=pd,
             content=[{"type": "output_text", "text": "Done with " + prompt}]),
    ]


def _write(path, sid, records) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps({**r, "sessionId": sid}) + "\n" for r in records))
    return str(path)


@pytest.fixture
def codebuddy_home(tmp_path, monkeypatch):
    from lib.settings import settings
    root = tmp_path / ".codebuddy"
    monkeypatch.setattr(settings, "codebuddy_config_dir", root)
    monkeypatch.setenv("REGIN_TURN_TRACE_STATE_DIR", str(tmp_path / "seen"))
    project = root / "projects" / "Users-dev-regin"
    main = _write(project / f"{SID}.jsonl", SID, _main_records())
    subs = project / SID / "subagents"
    # agent-b opens first but was asked the SECOND launch's prompt: pairing
    # must follow content, not order.
    _write(subs / "agent-b.jsonl", "sub-b", _sub_records("sub-b", PROMPT_TWO, 1793089684261))
    _write(subs / "agent-a.jsonl", "sub-a", _sub_records("sub-a", PROMPT_ONE, 1793089684306))
    return SimpleNamespace(main=main, sub_a=str(subs / "agent-a.jsonl"),
                           sub_b=str(subs / "agent-b.jsonl"))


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
    from lib.hook_plugin import post_span
    for agent_id in ("agent-a", "agent-b"):
        for name in ("subagent.start", "subagent.stop"):
            post_span(trace_id=SID, name=name,
                      start_time="2026-10-27T12:28:04.224000",
                      attributes={"agent_id": agent_id, "agent_type": "general-purpose"})


def _ingest_main_then_reconcile() -> None:
    from hook_manager.handlers.turn_trace.entry import _ingest_transcript_usage
    from lib import hook_plugin
    from lib.providers.codebuddy import CodeBuddyProvider
    from lib.trace.in_process_ingest import in_process_ingest
    provider = CodeBuddyProvider()
    hook_plugin.set_active_agent_type("codebuddy")
    try:
        with in_process_ingest() as errors:
            _post_markers()
            _ingest_transcript_usage(SID, provider.find_session_transcript(SID), None, provider)
            provider.reconcile_subagents(SID)
    finally:
        hook_plugin.set_active_agent_type(None)
    assert not errors


def test_subagent_hook_ingests_the_parent_transcript(codebuddy_home):
    from lib.providers.codebuddy import CodeBuddyProvider
    payload = SimpleNamespace(session_id=SID, raw={"transcript_path": codebuddy_home.sub_a,
                                                   "agent_id": "agent-a"})
    assert CodeBuddyProvider().resolve_transcript_path(payload) == codebuddy_home.main
    own = SimpleNamespace(session_id=SID, raw={"transcript_path": codebuddy_home.main})
    assert CodeBuddyProvider().resolve_transcript_path(own) == codebuddy_home.main


def test_compaction_messages_are_not_prompts(codebuddy_home):
    from lib.trace.codebuddy_transcript import read_usage_codebuddy, user_prompts
    usage = read_usage_codebuddy(codebuddy_home.main)
    assert list(usage.prompt_texts.values()) == ["fix D348", "what's going on now"]
    # The post-compaction answer still belongs to the request it continues.
    answer = next(t for t in usage.turns if t.text == "All six done.")
    assert usage.prompt_ids[answer.prompt_uuid] == "req-1"
    assert [p[0] for p in user_prompts(codebuddy_home.main)] == ["fix D348", "what's going on now"]


def _owned_by(agent_id, name: str) -> list[dict]:
    return [s for s in _spans(SID) if s["agent_id"] == agent_id and s["name"] == name]


def test_main_conversation_holds_only_typed_prompts(codebuddy_home):
    _ingest_main_then_reconcile()
    texts = [s["attributes"]["text"] for s in _owned_by(None, "prompt")]
    assert texts == ["fix D348", "what's going on now"]
    replies = [s["attributes"].get("text") for s in _owned_by(None, "assistant_response")]
    assert replies == ["All six done.", "Finishing up."]


@pytest.mark.parametrize("agent_id, prompt", [("agent-a", PROMPT_ONE), ("agent-b", PROMPT_TWO)])
def test_subagent_stream_lands_tagged_with_its_agent(codebuddy_home, agent_id, prompt):
    _ingest_main_then_reconcile()
    (launch,) = _owned_by(agent_id, "prompt")
    assert (launch["span_id"], launch["attributes"]["text"]) == (f"prompt-sa-{agent_id}", prompt)
    assert len(_owned_by(agent_id, "assistant.thinking")) == 1
    (reply,) = _owned_by(agent_id, "assistant_response")
    assert reply["attributes"]["text"] == "Done with " + prompt


def test_markers_are_linked_to_their_launch_by_prompt(codebuddy_home):
    _ingest_main_then_reconcile()
    starts = {s["agent_id"]: s["attributes"] for s in _spans(SID) if s["name"] == "subagent.start"}
    assert starts["agent-a"]["launch_tool_use_id"] == "call-one"
    assert starts["agent-b"]["launch_tool_use_id"] == "call-two"
    assert starts["agent-a"]["child_trace_id"] == "sa-agent-a"
    assert (starts["agent-a"]["description"], starts["agent-b"]["description"]) == ("common", "shell")


def test_subagent_spend_is_stamped_on_its_stop_marker(codebuddy_home):
    _ingest_main_then_reconcile()
    stops = {s["agent_id"]: s for s in _spans(SID) if s["name"] == "subagent.stop"}
    assert stops["agent-a"]["output_tokens"] == 40


def test_reconcile_is_idempotent(codebuddy_home, tmp_path):
    import shutil
    _ingest_main_then_reconcile()
    first = sorted((s["span_id"], s["name"]) for s in _spans(SID))
    shutil.rmtree(tmp_path / "seen", ignore_errors=True)
    _ingest_main_then_reconcile()
    second = sorted((s["span_id"], s["name"]) for s in _spans(SID)
                    if not s["name"].startswith("subagent."))
    assert second == [r for r in first if not r[1].startswith("subagent.")]


def test_identical_prompts_pair_in_launch_order():
    from lib.trace.codebuddy_subagents import match_launches
    agents = [("agent-x", "", [("same", "t1", "u")]), ("agent-y", "", [("same", "t2", "u")]),
              ("agent-z", "", [])]
    links = match_launches(agents, [("call-1", "same", "a"), ("call-2", "same", None)])
    assert links == {"agent-x": ("call-1", "a"), "agent-y": ("call-2", None)}
