"""Workbench editor — feature #207, slice S2: the reset the Workbench tab
calls, and the project → global layering of the theme it edits (R3, R4, R6).

The client half of R4 (viewer pick > project theme > default) is
`test_theme_resolution_order` in frontend/tests/f207-workbench-editor.spec.js.
"""

from __future__ import annotations

import pytest

from lib.auth import create_token
from lib.orm import SessionLocal
from lib.orm.models.sync import Repo
from lib.workbench import layout

EDITOR = {"Authorization": f"Bearer {create_token(2, 'ed', 'editor')}"}
VIEWER = {"Authorization": f"Bearer {create_token(3, 'vw', 'viewer')}"}


@pytest.fixture()
def project(tmp_db) -> int:
    with SessionLocal() as session:
        row = Repo(name="regin", path="/tmp/regin")
        session.add(row)
        session.commit()
        session.refresh(row)
        return row.id


def _doc(theme=None, **slots) -> dict:
    doc = {"schema": layout.SCHEMA,
           "slots": {k.replace("_", "."): v for k, v in slots.items()}}
    if theme:
        doc["theme"] = theme
    return doc


def _qs(project):
    return "" if project is None else f"?project={project}"


def _get(client, project=None, headers=None):
    return client.get(f"/api/workbench/layout{_qs(project)}",
                      headers=headers or {})


def test_effective_theme_layers_project_over_global(flask_client, project):
    assert _get(flask_client, project).get_json()["effective"]["theme"] is None
    layout.save(None, _doc(theme="pixel"), None)
    assert _get(flask_client, project).get_json()["effective"]["theme"] == "pixel"
    layout.save(project, _doc(theme="classic"), None)
    assert _get(flask_client, project).get_json()["effective"]["theme"] == "classic"
    assert _get(flask_client).get_json()["effective"]["theme"] == "pixel"


def test_reset_drops_project_row_and_falls_back_to_global(flask_client, project):
    layout.save(None, _doc(theme="pixel", nav={"hidden": ["core.audit"]}), None)
    layout.save(project, _doc(theme="classic",
                              nav={"order": ["core.settings"]}), None)
    resp = flask_client.delete(f"/api/workbench/layout{_qs(project)}")
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["layout"] is None and body["version"] is None
    assert body["effective"]["theme"] == "pixel"
    nav = body["effective"]["slots"]["nav"]["order"]
    assert "core.audit" not in nav and nav[0] == "core.pipeline"
    assert layout.stored(project) is None
    assert layout.stored(None) is not None


def test_reset_without_a_row_is_a_noop(flask_client, project):
    resp = flask_client.delete(f"/api/workbench/layout{_qs(project)}")
    assert resp.status_code == 200
    assert resp.get_json()["layout"] is None


def test_reset_global_returns_to_core_defaults(flask_client, project):
    layout.save(None, _doc(nav={"hidden": ["core.audit"]}), None)
    assert flask_client.delete("/api/workbench/layout").status_code == 200
    assert layout.stored(None) is None
    nav = _get(flask_client, project).get_json()["effective"]["slots"]["nav"]
    assert "core.audit" in nav["order"]


def test_reset_is_admin_only(flask_client, project):
    layout.save(project, _doc(theme="classic"), None)
    for headers in (EDITOR, VIEWER):
        resp = flask_client.delete(f"/api/workbench/layout{_qs(project)}",
                                   headers=headers)
        assert resp.status_code == 403
    assert layout.stored(project) is not None


def test_reset_unknown_project_404(flask_client, tmp_db):
    assert flask_client.delete("/api/workbench/layout?project=99").status_code == 404
