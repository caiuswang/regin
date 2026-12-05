"""Workbench extensions at runtime — feature #207, slice S4 (server side)."""

from __future__ import annotations

from pathlib import Path

import pytest

from lib.auth import create_token
from lib.orm import SessionLocal
from lib.orm.models.sync import Repo
from lib.settings import settings
from lib.workbench import manifest as mf

VIEWER = {"Authorization": f"Bearer {create_token(3, 'vw', 'viewer')}"}

MANIFEST = """\
schema: workbench-extension/v1
id: notes
name: Notes
version: 0.1.0
api: 1
entry: main.js
contributes:
  surfaces:
    - {key: panel, slot: overview.panel, title: Notes, export: Panel}
"""


@pytest.fixture()
def notes(tmp_db, tmp_path, monkeypatch) -> Path:
    data = tmp_path / "data"
    root = data / "extensions" / "notes"
    root.mkdir(parents=True)
    (root / mf.MANIFEST_FILE).write_text(MANIFEST)
    (root / "main.js").write_text("export function activate(ctx) {}\n")
    monkeypatch.setattr(settings, "data_dir", data)
    return root


def _project(name: str, path: Path) -> int:
    with SessionLocal() as session:
        row = Repo(name=name, path=str(path))
        session.add(row)
        session.commit()
        return row.id


@pytest.fixture()
def projects(notes, tmp_path) -> tuple[int, int]:
    return _project("one", tmp_path / "one"), _project("two", tmp_path / "two")


def _panels(client, project: int) -> list[str]:
    body = client.get(f"/api/workbench/layout?project={project}").get_json()
    return body["effective"]["slots"]["overview.panel"]["order"]


def test_unknown_ids_kept_in_stored_layout(flask_client, projects):
    p1, _ = projects
    assert flask_client.post("/api/extensions/notes/enable",
                             json={"project": p1}).status_code == 200
    layout = {"schema": "workbench-layout/v1",
              "slots": {"overview.panel": {"order": ["notes.panel",
                                                     "core.loop"]}}}
    url = f"/api/workbench/layout?project={p1}"
    put = flask_client.put(url, json={"layout": layout})
    assert put.status_code == 200, put.get_json()
    assert _panels(flask_client, p1)[:2] == ["notes.panel", "core.loop"]

    flask_client.post("/api/extensions/notes/disable", json={"project": p1})
    put = flask_client.put(url, json={"layout": layout,
                                      "version": put.get_json()["version"]})
    assert put.status_code == 200, put.get_json()

    body = flask_client.get(url).get_json()
    assert "notes.panel" not in body["effective"]["slots"]["overview.panel"][
        "order"]
    assert body["effective"]["slots"]["overview.panel"]["order"][0] == \
        "core.loop"
    assert body["layout"]["slots"]["overview.panel"]["order"][0] == \
        "notes.panel"


def test_extension_surface_defaults_after_core(flask_client, projects):
    p1, p2 = projects
    flask_client.post("/api/extensions/notes/enable", json={"project": p1})
    assert _panels(flask_client, p1)[-1] == "notes.panel"
    assert "notes.panel" not in _panels(flask_client, p2)


def test_extension_storage_namespaced(flask_client, projects):
    p1, p2 = projects
    base = "/api/extensions/notes/data/draft"
    assert flask_client.put(f"{base}?project={p1}",
                            json={"value": "a"}).status_code == 200
    assert flask_client.put(f"{base}?project={p2}",
                            json={"value": "b"}).status_code == 200

    assert flask_client.get(f"{base}?project={p1}").get_json()["value"] == "a"
    assert flask_client.get(f"{base}?project={p2}").get_json()["value"] == "b"
    assert flask_client.get(base).get_json()["value"] is None
    assert flask_client.get(
        f"/api/extensions/notes/data?project={p1}").get_json()["keys"] == [
            "draft"]

    flask_client.put(f"{base}?project={p1}", json={"value": {"n": 2}})
    assert flask_client.get(f"{base}?project={p1}").get_json()["value"] == {
        "n": 2}


def test_extension_storage_refusals(flask_client, projects):
    p1, _ = projects
    base = f"/api/extensions/notes/data/draft?project={p1}"
    assert flask_client.put(base, json={"value": 1},
                            headers=VIEWER).status_code == 403
    assert flask_client.get(base, headers=VIEWER).status_code == 200
    assert flask_client.put(base, json={}).status_code == 400
    assert flask_client.put("/api/extensions/ghost/data/k",
                            json={"value": 1}).status_code == 404
    assert flask_client.put("/api/extensions/notes/data/k?project=999",
                            json={"value": 1}).status_code == 404
    assert flask_client.put("/api/extensions/notes/data/.k",
                            json={"value": 1}).status_code == 400
