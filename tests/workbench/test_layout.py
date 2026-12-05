"""Workbench layouts — feature #207, slice S1 (registry + layout).

One test per acceptance scenario the slice owns, plus the edges they lean on.
"""

from __future__ import annotations

import json
import pathlib
import re

import pytest
from typer.testing import CliRunner

from cli.commands.workbench import workbench_app
from lib.auth import create_token
from lib.orm import SessionLocal
from lib.orm.models.sync import Repo
from lib.orm.models.tasks import AgentTask
from lib.workbench import core, layout

EDITOR = {"Authorization": f"Bearer {create_token(2, 'ed', 'editor')}"}
VIEWER = {"Authorization": f"Bearer {create_token(3, 'vw', 'viewer')}"}

# Today's order of every slot, read off the views before the registry existed.
TODAY = {
    "nav": ["core.pipeline", "core.inbox", "core.trace", "core.memory",
            "core.audit", "core.live", "core.patterns", "core.repos",
            "core.prompts", "core.rules", "core.plans", "core.schema-drift",
            "core.payload-log", "core.settings"],
    "pipeline.tab": ["core.overview", "core.features", "core.tasks"],
    "overview.panel": ["core.loop", "core.project-scope",
                       "core.features-in-flight", "core.needs-decision",
                       "core.run-next", "core.loose-tasks", "core.projects"],
    "feature.section": ["core.spec", "core.slices", "core.images",
                        "core.tasks", "core.branch", "core.defects",
                        "core.sessions", "core.related"],
    "page": [],
}


@pytest.fixture()
def project(tmp_db) -> int:
    with SessionLocal() as session:
        row = Repo(name="regin", path="/tmp/regin")
        session.add(row)
        session.commit()
        session.refresh(row)
        return row.id


def _doc(**slots) -> dict:
    return {"schema": layout.SCHEMA,
            "slots": {k.replace("_", "."): v for k, v in slots.items()}}


def _put(client, doc, version=None, project=None, headers=None):
    qs = f"?project={project}" if project is not None else ""
    body = {"layout": doc}
    if version is not None:
        body["version"] = version
    return client.put(f"/api/workbench/layout{qs}", json=body,
                      headers=headers or {})


def test_default_layout_matches_core(flask_client, project):
    resp = flask_client.get(f"/api/workbench/layout?project={project}")
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["layout"] is None and body["version"] is None
    slots = body["effective"]["slots"]
    assert {s: v["order"] for s, v in slots.items()} == TODAY
    assert slots["feature.section"]["open"] == ["core.tasks", "core.defects"]
    assert body["effective"]["theme"] is None


def test_default_layout_omits_admin_only_for_non_admin(flask_client, project):
    body = flask_client.get(f"/api/workbench/layout?project={project}",
                            headers=VIEWER).get_json()
    nav = body["effective"]["slots"]["nav"]["order"]
    assert "core.trace" not in nav
    assert nav == [i for i in TODAY["nav"] if i != "core.trace"]


def test_project_layout_overrides_global_per_slot(flask_client, project):
    assert _put(flask_client, _doc(
        feature_section={"order": ["core.tasks", "core.spec"]},
        pipeline_tab={"order": ["core.tasks"]})).status_code == 200
    assert _put(flask_client, _doc(feature_section={
        "order": ["core.defects"], "hidden": ["core.branch"]}),
        project=project).status_code == 200

    slots = layout.effective(project)["slots"]
    sections = slots["feature.section"]["order"]
    assert sections[0] == "core.defects"
    assert "core.branch" not in sections
    # The project's slot replaced the global one whole: no core.tasks-first.
    assert sections == ["core.defects", "core.spec", "core.slices",
                        "core.images", "core.tasks", "core.sessions",
                        "core.related"]
    # A slot the project does not carry still reads the global row.
    assert slots["pipeline.tab"]["order"] == [
        "core.tasks", "core.overview", "core.features"]
    # And the global layout itself is untouched.
    assert layout.effective(None)["slots"]["feature.section"]["order"][:2] == [
        "core.tasks", "core.spec"]


def test_unknown_ids_skipped_but_kept_in_stored_row(flask_client, project):
    doc = _doc(overview_panel={"order": ["notes.panel", "core.loop"],
                               "hidden": ["notes.other"]})
    resp = _put(flask_client, doc, project=project)
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["effective"]["slots"]["overview.panel"]["order"] == \
        TODAY["overview.panel"]
    assert body["layout"]["slots"]["overview.panel"]["order"] == [
        "notes.panel", "core.loop"]


def test_layout_put_stale_version_409(flask_client, project):
    doc = _doc(nav={"hidden": ["core.live"]})
    versions = [_put(flask_client, doc, project=project).get_json()["version"]]
    for _ in range(2):
        versions.append(_put(flask_client, doc, versions[-1],
                             project=project).get_json()["version"])
    assert versions == [1, 2, 3]
    before = layout.stored(project)

    resp = _put(flask_client, _doc(nav={"hidden": ["core.audit"]}), 2,
                project=project)

    assert resp.status_code == 409
    assert resp.get_json()["stored"]["version"] == 3
    assert resp.get_json()["stored"]["layout"] == before["layout"]
    assert layout.stored(project) == before


def test_layout_put_without_version_over_existing_row_409(flask_client, project):
    assert _put(flask_client, _doc(), project=project).status_code == 200
    resp = _put(flask_client, _doc(), project=project)
    assert resp.status_code == 409
    assert resp.get_json()["stored"]["version"] == 1


@pytest.mark.parametrize("doc, field", [
    ({"schema": "nope"}, "schema"),
    ({"schema": layout.SCHEMA, "slots": {"sidebar": {}}}, "slots"),
    ({"schema": layout.SCHEMA, "slots": {"nav": {"order": "core.x"}}},
     "slots.nav.order"),
    ({"schema": layout.SCHEMA, "slots": {"nav": {"order": ["Not An Id"]}}},
     "slots.nav.order"),
    ({"schema": layout.SCHEMA, "slots": {"nav": {"pinned": []}}}, "slots.nav"),
    ({"schema": layout.SCHEMA, "theme": 3}, "theme"),
])
def test_layout_put_refuses_malformed(flask_client, project, doc, field):
    resp = _put(flask_client, doc, project=project)
    assert resp.status_code == 400
    assert resp.get_json()["field"] == field
    assert layout.stored(project) is None


def test_layout_unknown_project_404(flask_client, tmp_db):
    assert flask_client.get("/api/workbench/layout?project=99").status_code == 404
    assert _put(flask_client, _doc(), project=99).status_code == 404
    assert flask_client.get("/api/workbench/layout?project=x").status_code == 404


def test_layout_writes_are_admin_only(flask_client, project):
    for headers in (EDITOR, VIEWER):
        assert _put(flask_client, _doc(), project=project,
                    headers=headers).status_code == 403
        assert flask_client.get(f"/api/workbench/layout?project={project}",
                                headers=headers).status_code == 200
    assert layout.stored(project) is None


def _task_rows(client, project):
    body = client.get(f"/api/tasks?project={project}").get_json()
    return [row["id"] for row in body["items"]]


def test_hidden_tab_route_still_resolves(flask_client, project):
    with SessionLocal() as session:
        for title in ("one", "two"):
            session.add(AgentTask(title=title, project_id=project, source="web"))
        session.commit()
    rows = _task_rows(flask_client, project)
    counts = flask_client.get(
        f"/api/pipeline/counts?project={project}").get_json()
    assert len(rows) == 2

    assert _put(flask_client, _doc(pipeline_tab={"hidden": ["core.tasks"]}),
                project=project).status_code == 200
    tabs = layout.effective(project)["slots"]["pipeline.tab"]["order"]
    assert "core.tasks" not in tabs

    assert _task_rows(flask_client, project) == rows
    assert flask_client.get(
        f"/api/pipeline/counts?project={project}").get_json() == counts
    # The tab's route is a router entry, not a slot entry: hiding the link
    # leaves the route table alone.
    router = pathlib.Path("frontend/src/router.js").read_text()
    assert re.search(r"path: '/tasks'", router)
    assert "useWorkbenchLayout" not in router and "workbench/core" not in router


def test_workbench_cli_show_apply_reset(project, tmp_path):
    runner = CliRunner()
    (tmp_path / "layout.yaml").write_text(
        "schema: workbench-layout/v1\n"
        "slots:\n"
        "  feature.section:\n"
        "    order: [core.defects]\n"
        "    hidden: [core.branch]\n")
    glob = runner.invoke(workbench_app, ["apply", "--file", str(tmp_path / "layout.yaml")])
    assert glob.exit_code == 0, glob.output
    (tmp_path / "project.yaml").write_text(
        "schema: workbench-layout/v1\n"
        "slots:\n"
        "  feature.section:\n"
        "    order: [core.related]\n")

    applied = runner.invoke(workbench_app, [
        "apply", "--file", str(tmp_path / "project.yaml"),
        "--project", str(project)])
    assert applied.exit_code == 0, applied.output
    assert "version 1" in applied.output
    # Applying again overwrites without the caller naming a version.
    again = runner.invoke(workbench_app, [
        "apply", "--file", str(tmp_path / "project.yaml"),
        "--project", str(project)])
    assert "version 2" in again.output

    shown = runner.invoke(workbench_app, ["show", "--project", str(project)])
    assert shown.exit_code == 0, shown.output
    assert "order:\n    - core.related" in shown.output
    assert "feature.section: core.related, core.spec" in shown.output
    as_json = json.loads(runner.invoke(workbench_app, [
        "show", "--project", str(project), "--json"]).output)
    assert as_json["layout"]["slots"]["feature.section"]["order"] == [
        "core.related"]

    reset = runner.invoke(workbench_app, ["reset", "--project", str(project)])
    assert reset.exit_code == 0, reset.output
    assert layout.stored(project) is None
    assert layout.effective(project) == layout.effective(None)
    assert layout.effective(project)["slots"]["feature.section"]["order"][0] \
        == "core.defects"


def test_workbench_cli_apply_refuses_bad_layout(project, tmp_path):
    (tmp_path / "bad.yaml").write_text("schema: nope\n")
    out = CliRunner().invoke(workbench_app, [
        "apply", "--file", str(tmp_path / "bad.yaml"), "--project", str(project)])
    assert out.exit_code == 1
    assert "schema" in out.output
    assert layout.stored(project) is None


def test_core_registry_matches_client():
    """`lib/workbench/core.py` is mirrored in frontend/src/workbench/core.js;
    an id on one side only is a surface one side cannot place."""
    src = pathlib.Path("frontend/src/workbench/core.js").read_text()
    client = []
    for line in re.findall(r"^\s*\{ id: '[^\n]*\},$", src, re.M):
        cid = re.search(r"id: '([^']+)'", line).group(1)
        slot = re.search(r"slot: '([^']+)'", line).group(1)
        order = int(re.search(r"defaultOrder: (\d+)", line).group(1))
        client.append((cid, slot, order, "defaultOpen: true" in line,
                       "adminOnly: true" in line))
    server = [(c.id, c.slot, c.default_order, c.default_open, c.admin_only)
              for c in core.CORE]
    assert client == server
