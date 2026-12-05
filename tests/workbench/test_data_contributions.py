"""Workbench data contributions — feature #207, slice S5 (R2, I6)."""

from __future__ import annotations

import shutil
import textwrap
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from cli.commands.extension import extension_app
from lib.auth import create_token
from lib.features import stages
from lib.orm import SessionLocal
from lib.orm.models.sync import Repo
from lib.settings import settings
from lib.workbench import extensions as ext
from lib.workbench import layout
from lib.workbench import manifest as mf

EDITOR = {"Authorization": f"Bearer {create_token(2, 'ed', 'editor')}"}
REPO_ROOT = Path(__file__).resolve().parents[2]
SAMPLE = REPO_ROOT / "example" / "extensions" / "project-notes"

NOTES = textwrap.dedent("""\
    schema: workbench-extension/v1
    id: notes
    name: Notes
    version: 0.1.0
    api: 1
    entry: main.js
    contributes:
      surfaces:
        - {key: panel, slot: overview.panel, title: Notes, export: Panel}
      themes:
        - {key: paper, label: Paper, css: paper.css}
      layout_presets:
        - {key: review, label: Review, file: presets/review.yaml}
        - {key: broken, label: Broken, file: presets/broken.yaml}
      stage_templates:
        - {key: design-review, label: Design review, role: spec, prompt_file: prompts/design-review.md}
""")
PRESET = textwrap.dedent("""\
    schema: workbench-layout/v1
    slots:
      feature.section:
        order: [core.defects, notes.panel]
        hidden: [core.branch]
    theme: notes.paper
""")
PROMPT = "Review the design of {{feature_named}} before it is built.\n"


@pytest.fixture()
def data_dir(tmp_path, monkeypatch) -> Path:
    path = tmp_path / "data"
    path.mkdir()
    monkeypatch.setattr(settings, "data_dir", path)
    return path


@pytest.fixture()
def repo(tmp_db, data_dir, tmp_path) -> Repo:
    path = tmp_path / "repo"
    root = path / ".regin" / "extensions" / "notes"
    (root / "presets").mkdir(parents=True)
    (root / "prompts").mkdir()
    (root / mf.MANIFEST_FILE).write_text(NOTES)
    (root / "main.js").write_text("export function activate(ctx) {}\n")
    (root / "paper.css").write_text("html{}\n")
    (root / "presets" / "review.yaml").write_text(PRESET)
    (root / "presets" / "broken.yaml").write_text("schema: nope\n")
    (root / "prompts" / "design-review.md").write_text(PROMPT)
    with SessionLocal() as session:
        row = Repo(name="app", path=str(path))
        session.add(row)
        session.commit()
        session.refresh(row)
        return row


def _apply(client, kind, key, project, headers=None):
    return client.post(f"/api/extensions/notes/{kind}/{key}/apply",
                       json={"project": project}, headers=headers or {})


def _listed(client, pid) -> dict:
    rows = client.get(f"/api/extensions?project={pid}").get_json()
    return next(r for r in rows["extensions"] if r["id"] == "notes")


def _snapshot(pid) -> tuple:
    return layout.stored(pid), stages.resolve(pid, "design-review")


def test_preset_and_stage_template_are_copies(flask_client, repo):
    pid = repo.id
    flask_client.post("/api/extensions/notes/enable", json={"project": pid})
    row = _listed(flask_client, pid)
    assert (row["state"], row["offers_data"], row["renders"]) == (
        "discovered", True, False)

    assert _apply(flask_client, "presets", "review", pid).status_code == 200
    assert _apply(flask_client, "stage-templates", "design-review",
                  pid).status_code == 200

    applied, stage = _snapshot(pid)
    assert applied["layout"] == layout.validate(yaml.safe_load(PRESET))
    assert (stage["label"], stage["role"], stage["prompt_body"]) == (
        "Design review", "spec", PROMPT)

    shutil.rmtree(Path(repo.path) / ".regin" / "extensions" / "notes")
    assert all(e.id != "notes" for e in ext.discover())
    assert _snapshot(pid) == (applied, stage)
    resolved = flask_client.get(f"/api/workbench/layout?project={pid}")
    order = resolved.get_json()["effective"]["slots"]["feature.section"]["order"]
    assert order[0] == "core.defects" and "core.branch" not in order


def test_preset_replaces_an_existing_row(flask_client, repo):
    pid = repo.id
    ext.set_enabled("notes", None, True)
    layout.save(pid, {"schema": layout.SCHEMA, "slots": {}}, None)
    resp = _apply(flask_client, "presets", "review", pid)
    assert resp.status_code == 200
    assert resp.get_json()["version"] == 2
    assert layout.stored(pid)["layout"]["theme"] == "notes.paper"


def test_data_contributions_need_enablement_not_trust(flask_client, repo):
    pid = repo.id
    assert _apply(flask_client, "presets", "review", pid).status_code == 403
    ext.set_enabled("notes", None, True)
    ext.set_enabled("notes", pid, False)
    assert _apply(flask_client, "presets", "review", pid).status_code == 403
    assert _apply(flask_client, "presets", "review", None).status_code == 200
    assert layout.stored(pid) is None


def test_apply_refusals(flask_client, repo):
    pid = repo.id
    ext.set_enabled("notes", pid, True)
    assert _apply(flask_client, "presets", "review", pid,
                  EDITOR).status_code == 403
    assert _apply(flask_client, "presets", "nope", pid).status_code == 404
    assert _apply(flask_client, "presets", "broken", pid).status_code == 400
    assert layout.stored(pid) is None
    assert _apply(flask_client, "stage-templates", "design-review",
                  pid).status_code == 200
    assert _apply(flask_client, "stage-templates", "design-review",
                  pid).status_code == 409
    assert _apply(flask_client, "presets", "review", 9999).status_code == 404


def test_cli_applies_preset_and_stage(tmp_db, repo):
    pid = repo.id
    ext.set_enabled("notes", pid, True)
    runner = CliRunner()
    out = runner.invoke(extension_app, ["apply-preset", "notes", "review",
                                        "--project", str(pid)])
    assert out.exit_code == 0, out.output
    out = runner.invoke(extension_app, ["apply-stage", "notes",
                                        "design-review", "--project", str(pid)])
    assert out.exit_code == 0, out.output
    assert "design-review" in out.output
    assert layout.stored(pid)["version"] == 1


def test_sample_extension_manifest_is_valid():
    m = mf.load((SAMPLE / mf.MANIFEST_FILE).read_text())
    assert m.id == SAMPLE.name
    slots = {s["slot"] for s in m.contributes["surfaces"]}
    assert {"overview.panel", "feature.section"} <= slots
    for preset in m.contributes["layout_presets"]:
        layout.validate(yaml.safe_load((SAMPLE / preset["file"]).read_text()))
    for theme in m.contributes.get("themes", []):
        assert (SAMPLE / theme["css"]).is_file()


def test_stage_template_key_must_be_a_stage_key():
    bad = NOTES.replace("key: design-review", "key: Design.Review")
    with pytest.raises(mf.ManifestError, match="stage key"):
        mf.load(bad)
