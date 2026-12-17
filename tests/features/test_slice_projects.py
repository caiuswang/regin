from __future__ import annotations

import asyncio
import json
from dataclasses import replace

import pytest
from sqlmodel import select
from typer.testing import CliRunner

from cli.app import app
from lib.auth import create_token
from lib.features import store as feature_store
from lib.orm import SessionLocal
from lib.orm.models.sync import Repo
from lib.orm.models.tasks import AgentTask, DEP_KIND_AFTER, DEP_KIND_REQUIRES
from lib.regin_mcp import server
from lib.tasks import deps, runs, store
from lib.tasks.slice_table import parse_slice_table
from lib.tasks.slicing import append_rows, render_slice_table
from tests.spec_fixtures import gherkin, row, spec

EDITOR = {"Authorization": f"Bearer {create_token(2, 'ed', 'editor')}"}
BASE = "f1/integration"
SKILL = "goal-verified-treenav"


@pytest.fixture
def repos(tmp_db, tmp_path):
    with SessionLocal() as session:
        a = Repo(name="a", path=str(tmp_path / "a"))
        b = Repo(name="b", path=str(tmp_path / "b"))
        session.add_all([a, b])
        session.commit()
        session.refresh(a)
        session.refresh(b)
    return a, b


def _body(*projects: str | int, dependency: str = "S1 (after)") -> str:
    body = spec(gherkin("test_a", "test_b"), row("S1", "test_a"),
                row("S2", "test_b", deps=dependency))
    if not projects:
        return body
    body = body.replace(" Base |\n", " Base | Project |\n").replace(
        "|---|\n", "|---|---|\n")
    project_cells = iter(projects)
    return "".join(
        line.rstrip() + f" {next(project_cells)} |\n" if line.startswith("| S") else line
        for line in body.splitlines(keepends=True)
    )


def _tasks(fid):
    with SessionLocal() as session:
        return session.exec(select(AgentTask).where(AgentTask.feature_id == fid)
                            .order_by(AgentTask.id)).all()


def _transcribe(client, fid):
    return client.post(f"/api/features/{fid}/transcribe", headers=EDITOR)


def _proposal(client, tid):
    return client.get(f"/api/tasks/{tid}/arm-proposal", headers=EDITOR)


@pytest.mark.parametrize("surface", ["cli", "api", "mcp"])
def test_transcribe_resolves_projects_per_slice(flask_client, repos, surface):
    a, b = repos
    body = _body("", b.id)
    feature = feature_store.create("cross-repo", body=body, project_id=a.id)
    rows = parse_slice_table(body)
    rendered = parse_slice_table(render_slice_table(rows, BASE))
    assert rendered[1].project == str(b.id)
    assert rendered[1].depends_on[0].kind == DEP_KIND_AFTER
    extended = append_rows(body, [replace(rows[0], n="S3")])
    assert [r.project for r in parse_slice_table(extended)] == [None, str(b.id), None]

    def transcribe():
        if surface == "cli":
            result = CliRunner().invoke(app, ["task", "transcribe", str(feature.id), "--json"])
            assert result.exit_code == 0, result.output
            return json.loads(result.output)["slices"]
        if surface == "mcp":
            result = asyncio.run(server.build_server().call_tool(
                "feature_transcribe", {"feature_id": feature.id}))
            payload = (result[1]["result"] if isinstance(result, tuple)
                       else json.loads(result[0].text))
            return payload["slices"]
        response = _transcribe(flask_client, feature.id)
        assert response.status_code == 200, response.get_json()
        return response.get_json()["slices"]

    first = transcribe()
    assert [out["action"] for out in first] == ["created", "created"]
    task_ids = [out["task_id"] for out in first]
    replay = transcribe()
    assert [out["action"] for out in replay] == ["updated", "updated"]
    assert [out["task_id"] for out in replay] == task_ids
    for index, (repo, task) in enumerate(zip(repos, _tasks(feature.id), strict=True)):
        branch = f"f{feature.id}/s{index + 1}"
        target = {"project_id": repo.id, "cwd": repo.path}
        expected_arm = {**target, "worktree": {"branch": branch, "base": BASE},
                        "skill": {"name": SKILL}}
        assert first[index]["arm"] == replay[index]["arm"] == expected_arm
        assert _proposal(flask_client, task.id).get_json() == {
            **target, "branch": branch, "base": BASE, "skill": SKILL}
        assert (task.id, task.project_id, task.status) == (task_ids[index], repo.id, "idea")
        assert runs.list_runs(task.id) == []
    assert deps.dep_edges(task_ids[1]) == [deps.DepEdge(task_ids[0], DEP_KIND_AFTER)]


def test_retranscribe_reassigns_only_idea_slices(flask_client, repos):
    a, b = repos
    feature = feature_store.create("retarget", body=_body(a.id, a.id))
    s1, s2 = _transcribe(flask_client, feature.id).get_json()["created"]
    store.arm_task(s2, params={"cwd": a.path, "worktree": {"base": BASE}}, autorun=0)
    attempt = runs.armed_attempt(s2)
    feature_store.set_body(feature.id, _body(b.id, b.id, dependency="S1"))

    proposal = _proposal(flask_client, s2).get_json()
    assert (proposal["project_id"], proposal["cwd"]) == (b.id, b.path)
    summary = _transcribe(flask_client, feature.id).get_json()
    assert summary["updated"] == [s1]
    assert [refused["n"] for refused in summary["refused"]] == ["S2"]
    assert [(t.id, t.project_id, t.status) for t in _tasks(feature.id)] == [
        (s1, b.id, "idea"), (s2, a.id, "armed")]
    assert deps.dep_edges(s2) == [deps.DepEdge(s1, DEP_KIND_AFTER)]
    assert runs.armed_attempt(s2) == attempt


@pytest.mark.parametrize("invalid", ["repo-b", "0", "-1", "1.5", "999999", "9" * 25])
def test_transcribe_refuses_invalid_slice_project_before_writes(flask_client, repos, invalid):
    a, b = repos
    feature = feature_store.create("invalid", body=_body(a.id, invalid))

    def assert_refused(response):
        assert response.status_code == 409
        error = response.get_json()
        assert (error["row"], error["column"]) == ("S2", "project")
        assert "S2 Project" in error["error"] and invalid in error["error"]

    assert_refused(_transcribe(flask_client, feature.id))
    assert _tasks(feature.id) == []

    feature_store.set_body(feature.id, _body(a.id, b.id, dependency="S1"))
    s1, s2 = _transcribe(flask_client, feature.id).get_json()["created"]
    before = [task.model_dump() for task in _tasks(feature.id)]
    feature_store.set_body(feature.id, _body(b.id, invalid))
    assert_refused(_transcribe(flask_client, feature.id))
    assert_refused(_proposal(flask_client, s2))
    assert _proposal(flask_client, s1).get_json()["project_id"] == b.id
    assert [task.model_dump() for task in _tasks(feature.id)] == before
    assert deps.dep_edges(s2) == [deps.DepEdge(s1, DEP_KIND_REQUIRES)]


@pytest.mark.parametrize("defaults", [(), ("", "—")])
def test_transcribe_slice_without_project_keeps_existing_defaults(flask_client, repos, defaults):
    a, b = repos
    body = _body(*defaults)
    feature = feature_store.create("projectless", body=body)
    before = _transcribe(flask_client, feature.id).get_json()
    s1, s2 = before["created"]
    assert [(row["arm"]["project_id"], row["arm"]["cwd"])
            for row in before["slices"]] == [(None, None), (None, None)]
    store.update_task(s1, {"project_id": b.id})
    feature_store.set_project(feature.id, a.id)
    body = body.replace("```\n\n## Slices", "Scenario: test_c\n  Then c\n```\n\n## Slices")
    third = replace(parse_slice_table(body)[0], n="S3", tests=["test_c"])
    feature_store.set_body(feature.id, append_rows(body, [third]))
    summary = _transcribe(flask_client, feature.id).get_json()
    assert summary["updated"] == [s1, s2]
    s3, = summary["created"]
    assert [(t.id, t.project_id) for t in _tasks(feature.id)] == [
        (s1, b.id), (s2, a.id), (s3, a.id)]
