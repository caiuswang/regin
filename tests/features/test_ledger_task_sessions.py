"""A session row names the task it serves, so the feature page can draw each
task's sessions and stop showing N runs of one skill as N identical titles."""

from __future__ import annotations

from typer.testing import CliRunner
from sqlmodel import text

from cli.app import app
from lib.features import attribution, ledger
from lib.features.cost import facts_for
from lib.orm import SessionLocal

runner = CliRunner()


def test_feature_workbench_session_icons_match_global_sessions(
        session_row, task_lane, feature_row, counted_queries, flask_client):
    from lib.auth import create_token
    from lib.providers import canonical_agent_kind

    feature = feature_row()
    agents = ["claude", "openai", "kimi-code", "codebuddy", "workbuddy",
              "future-agent", None, "codex", "claude"]
    origins = ["session"] * 7 + ["workflow", "llm-stage"]
    traces = [f"session-{i}" for i in range(len(agents))]
    task_lane(42, feature.id, [(trace, "done") for trace in traces + ["missing"]])
    for trace, agent, origin in zip(traces, agents, origins):
        session_row(trace, cost=1.5, title="Claude gpt-5 kimi", input_tokens=11,
                    output_tokens=22, cache_read_tokens=33, cache_creation_tokens=44)
        with SessionLocal() as session:
            session.exec(text(
                "UPDATE sessions SET agent_type=:agent, origin=:origin WHERE trace_id=:trace"
            ).bindparams(agent=agent, origin=origin, trace=trace))
            session.commit()

    with counted_queries() as queries:
        facts = facts_for(traces + ["missing"])
    assert queries.value == 1
    assert facts["missing"].known is False
    for trace in traces:
        assert list(facts[trace].tokens.values()) == [11, 22, 33, 44]

    report = ledger.build(feature.id).to_dict()
    response = flask_client.get(f"/api/features/{feature.id}", headers={
        "Authorization": f"Bearer {create_token(2, 'ed', 'editor')}"})
    assert response.status_code == 200
    assert response.get_json()["sessions"] == report["sessions"]
    rows = report["sessions"]["rows"]
    assert [row["trace_id"] for row in rows] == ["missing"] + traces
    by_trace = {row["trace_id"]: row for row in rows}
    for trace, agent, origin in zip(traces, agents, origins):
        row = by_trace[trace]
        assert (row["agent_type"], row["agent_kind"], row["origin"]) == (
            agent, canonical_agent_kind(agent), origin)
        assert (row["task_id"], row["provenance"], row["cost_usd"]) == (42, "run", 1.5)
    missing = by_trace["missing"]
    assert (missing["agent_type"], missing["agent_kind"], missing["origin"]) == (None, None, None)
    assert report["cost"]["usd"] == 1.5 * len(traces)
    assert report["cost"]["sessions"] == len(traces) + 1
    assert report["tokens"] == {"input": 99, "output": 198, "cache_read": 297, "cache_creation": 396}


def _rows(feature_id):
    return {r["short_trace"]: r
            for r in ledger.build(feature_id).to_dict()["sessions"]["rows"]}


def test_bare_command_matches_only_a_title_that_is_one_command():
    assert ledger.bare_command("/goal-verified-treenav") == "/goal-verified-treenav"
    assert ledger.bare_command("  /feature-pipeline ") == "/feature-pipeline"
    assert ledger.bare_command("/plugin:skill") == "/plugin:skill"
    assert ledger.bare_command("/goal-verified-treenav build it") is None
    assert ledger.bare_command("Fix the /api/sessions select") is None
    assert ledger.bare_command("/") is None
    assert ledger.bare_command("") is None
    assert ledger.bare_command(None) is None


def test_a_skill_line_session_reads_as_its_tasks_title(
        session_row, task_lane, feature_row):
    feature = feature_row()
    session_row("aaaaaaaa-run", cost=1.0, title="/goal-verified-treenav")
    task_lane(7, feature.id, [("aaaaaaaa-run", "done")])

    row = _rows(feature.id)["aaaaaaaa"]

    assert row["task_id"] == 7
    assert row["task_title"] == "task 7"
    assert row["command"] == "/goal-verified-treenav"
    assert row["display_title"] == "task 7"
    assert row["title"] == "/goal-verified-treenav"


def test_a_session_with_its_own_words_keeps_them(
        session_row, task_lane, feature_row):
    feature = feature_row()
    session_row("bbbbbbbb-run", cost=1.0, title="Rename untitled sessions")
    task_lane(8, feature.id, [("bbbbbbbb-run", "done")])

    row = _rows(feature.id)["bbbbbbbb"]

    assert row["command"] is None
    assert row["display_title"] == "Rename untitled sessions"


def test_a_skill_line_with_no_task_keeps_the_command_as_its_title(
        session_row, feature_row, attributing_trace):
    feature = feature_row()
    session_row("cccccccc-decl", cost=1.0, title="/feature-pipeline")
    attributing_trace("cccccccc-decl")
    runner.invoke(app, ["feature", "attribute", str(feature.id),
                        "--session", "cccccccc-decl"])

    row = _rows(feature.id)["cccccccc"]

    assert row["task_id"] is None
    assert row["display_title"] == "/feature-pipeline"


def test_a_declared_session_a_run_also_produced_carries_the_task(
        session_row, task_lane, feature_row, attributing_trace):
    """The declaration keeps its provenance; the task still gets to see it."""
    feature = feature_row()
    session_row("dddddddd-both", cost=1.0, title="/goal-verified")
    attributing_trace("dddddddd-both")
    runner.invoke(app, ["feature", "attribute", str(feature.id),
                        "--session", "dddddddd-both"])
    task_lane(9, feature.id, [("dddddddd-both", "done")])

    [row] = attribution.sessions_for_feature(feature.id)

    assert row.provenance == "declared"
    assert row.task_id == 9


def test_the_cli_ledger_prints_the_display_title(
        session_row, task_lane, feature_row):
    feature = feature_row()
    session_row("eeeeeeee-run", cost=1.0, title="/goal-verified-treenav")
    task_lane(10, feature.id, [("eeeeeeee-run", "done")])

    output = runner.invoke(app, ["feature", "ledger", str(feature.id)]).output

    assert "eeeeeeee  task 10" in output
