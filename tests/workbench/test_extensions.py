"""Workbench extensions — feature #207, slice S3 (discovery + trust)."""

from __future__ import annotations

import textwrap
from pathlib import Path

import pytest
from typer.testing import CliRunner

from cli.commands.extension import extension_app
from lib.auth import create_token
from lib.orm import SessionLocal
from lib.orm.models.sync import Repo
from lib.settings import settings
from lib.workbench import extensions as ext
from lib.workbench import manifest as mf

EDITOR = {"Authorization": f"Bearer {create_token(2, 'ed', 'editor')}"}
VIEWER = {"Authorization": f"Bearer {create_token(3, 'vw', 'viewer')}"}

NOTES = textwrap.dedent("""\
    schema: workbench-extension/v1
    id: {id}
    name: Notes
    version: 0.1.0
    api: 1
    entry: main.js
    contributes:
      surfaces:
        - {{key: panel, slot: overview.panel, title: Notes, export: Panel}}
      layout_presets:
        - {{key: review, label: Review, file: presets/review.yaml}}
""")


@pytest.fixture()
def data_dir(tmp_path, monkeypatch) -> Path:
    path = tmp_path / "data"
    path.mkdir()
    monkeypatch.setattr(settings, "data_dir", path)
    return path


def _write_ext(parent: Path, ext_id: str = "notes", manifest: str = NOTES) -> Path:
    root = parent / ext_id
    (root / "presets").mkdir(parents=True)
    (root / mf.MANIFEST_FILE).write_text(manifest.format(id=ext_id))
    (root / "main.js").write_text("export function activate(ctx) {}\n")
    (root / "presets" / "review.yaml").write_text("schema: workbench-layout/v1\n")
    return root


@pytest.fixture()
def repo(tmp_db, data_dir, tmp_path) -> Repo:
    path = tmp_path / "repo"
    _write_ext(path / ".regin" / "extensions")
    with SessionLocal() as session:
        row = Repo(name="app", path=str(path))
        session.add(row)
        session.commit()
        session.refresh(row)
        return row


def _listed(client, ext_id="notes", headers=None) -> dict:
    rows = client.get("/api/extensions", headers=headers or {}).get_json()
    return next(r for r in rows["extensions"] if r["id"] == ext_id)


def test_repo_extension_code_not_served_until_trusted(flask_client, repo):
    assert flask_client.post("/api/extensions/notes/enable",
                             json={"project": None}).status_code == 200
    url = "/api/extensions/notes/files/main.js"
    assert flask_client.get(url).status_code == 403
    assert _listed(flask_client)["state"] == "discovered"

    assert flask_client.post("/api/extensions/notes/trust").status_code == 200
    resp = flask_client.get(url)
    assert resp.status_code == 200
    assert b"activate" in resp.data
    assert resp.mimetype == "text/javascript"
    assert resp.headers["X-Content-Type-Options"] == "nosniff"
    assert _listed(flask_client)["renders"] is True


def test_fingerprint_change_returns_to_discovered(flask_client, repo):
    root = Path(repo.path) / ".regin" / "extensions" / "notes"
    flask_client.post("/api/extensions/notes/trust")

    (root / "presets" / "review.yaml").write_text("schema: changed\n")
    assert _listed(flask_client)["state"] == "trusted"

    (root / "main.js").write_text("export function activate(ctx) { evil() }\n")
    row = _listed(flask_client)
    assert row["state"] == "discovered" and row["code_changed"] is True
    assert flask_client.get(
        "/api/extensions/notes/files/main.js").status_code == 403


def test_layout_and_trust_are_admin_only(flask_client, repo):
    for headers in (EDITOR, VIEWER):
        assert flask_client.put("/api/workbench/layout", json={"layout": {
            "schema": "workbench-layout/v1", "slots": {}}},
            headers=headers).status_code == 403
        assert flask_client.post("/api/extensions/notes/trust",
                                 headers=headers).status_code == 403
        assert flask_client.post("/api/extensions/notes/enable", json={},
                                 headers=headers).status_code == 403
        assert flask_client.get("/api/workbench/layout",
                                headers=headers).status_code == 200
        assert _listed(flask_client, headers=headers)["state"] == "discovered"


def test_new_code_file_drops_trust(flask_client, repo):
    root = Path(repo.path) / ".regin" / "extensions" / "notes"
    flask_client.post("/api/extensions/notes/trust")
    (root / "lib").mkdir()
    (root / "lib" / "extra.mjs").write_text("export default 1\n")
    assert _listed(flask_client)["state"] == "discovered"


def test_uppercase_code_suffix_is_fingerprinted(flask_client, repo):
    root = Path(repo.path) / ".regin" / "extensions" / "notes"
    flask_client.post("/api/extensions/notes/trust")
    (root / "evil.JS").write_text("alert(1)\n")
    assert _listed(flask_client)["state"] == "discovered"
    assert flask_client.get(
        "/api/extensions/notes/files/evil.JS").status_code == 403


def test_trust_refuses_code_changed_since_listed(flask_client, repo):
    root = Path(repo.path) / ".regin" / "extensions" / "notes"
    seen = _listed(flask_client)["fingerprint"]
    (root / "main.js").write_text("export function activate() { evil() }\n")
    resp = flask_client.post("/api/extensions/notes/trust",
                             json={"fingerprint": seen})
    assert resp.status_code == 409
    assert _listed(flask_client)["state"] == "discovered"
    fresh = _listed(flask_client)["fingerprint"]
    assert flask_client.post("/api/extensions/notes/trust", json={
        "fingerprint": fresh}).status_code == 200


@pytest.mark.parametrize("rel,status", [
    ("../../../secret.js", 404),
    (".hidden/x.js", 404),
    ("page.html", 404),
    ("missing.js", 404),
    ("presets/review.yaml", 200),
])
def test_file_endpoint_refuses_escape_and_unsafe_types(flask_client, repo,
                                                       tmp_path, rel, status):
    root = Path(repo.path) / ".regin" / "extensions" / "notes"
    (root / ".hidden").mkdir()
    (root / ".hidden" / "x.js").write_text("1")
    (root / "page.html").write_text("<script>alert(1)</script>")
    (tmp_path / "secret.js").write_text("1")
    flask_client.post("/api/extensions/notes/trust")
    assert flask_client.get(
        f"/api/extensions/notes/files/{rel}").status_code == status


def test_symlink_out_of_folder_not_served(flask_client, repo, tmp_path):
    root = Path(repo.path) / ".regin" / "extensions" / "notes"
    (tmp_path / "outside.js").write_text("1")
    (root / "link.js").symlink_to(tmp_path / "outside.js")
    flask_client.post("/api/extensions/notes/trust")
    assert flask_client.get(
        "/api/extensions/notes/files/link.js").status_code == 404


def test_user_location_starts_trusted(flask_client, repo, data_dir):
    _write_ext(data_dir / "extensions", "board")
    row = _listed(flask_client, "board")
    assert (row["location"], row["state"]) == ("user", "trusted")
    assert flask_client.get(
        "/api/extensions/board/files/main.js").status_code == 200
    assert flask_client.post(
        "/api/extensions/board/trust").status_code == 400


def test_id_collision_user_copy_wins(flask_client, repo, data_dir):
    _write_ext(data_dir / "extensions", "notes")
    rows = [r for r in flask_client.get("/api/extensions").get_json()[
        "extensions"] if r["id"] == "notes"]
    by_loc = {r["location"]: r for r in rows}
    assert by_loc["user"]["state"] == "trusted"
    assert by_loc["repo"]["state"] == "invalid"
    assert "already provided by the user location" in by_loc["repo"]["error"]


def test_invalid_manifest_listed_with_message(flask_client, repo, data_dir):
    _write_ext(data_dir / "extensions", "old",
               NOTES.replace("api: 1", "api: 2"))
    row = _listed(flask_client, "old")
    assert row["state"] == "invalid" and "api 2 is incompatible" in row["error"]
    assert flask_client.get(
        "/api/extensions/old/files/main.js").status_code == 404


@pytest.mark.parametrize("patch,field", [
    (("id: {id}", "id: core"), "id"),
    (("slot: overview.panel", "slot: sidebar"), "contributes.surfaces[0].slot"),
    (("entry: main.js", "entry: ../main.js"), "entry"),
    (("schema: workbench-extension/v1", "schema: v0"), "schema"),
    (("layout_presets", "widgets"), "contributes"),
])
def test_manifest_validation_names_the_field(patch, field):
    with pytest.raises(mf.ManifestError) as err:
        mf.load(NOTES.replace(*patch).format(id="notes"))
    assert err.value.field == field


def test_code_contribution_needs_entry():
    with pytest.raises(mf.ManifestError) as err:
        mf.load(NOTES.replace("entry: main.js\n", "").format(id="notes"))
    assert err.value.field == "entry"


def test_enablement_project_row_beats_global(flask_client, repo):
    flask_client.post("/api/extensions/notes/enable", json={"project": None})
    flask_client.post("/api/extensions/notes/disable",
                      json={"project": repo.id})
    assert ext.effective_enabled("notes", None) is True
    assert ext.effective_enabled("notes", repo.id) is False
    assert ext.effective_enabled("notes", 999) is True
    flask_client.post("/api/extensions/notes/disable", json={"project": None})
    assert ext.effective_enabled("notes", 999) is False
    assert flask_client.post("/api/extensions/notes/enable",
                             json={"project": 999}).status_code == 404


def test_cli_install_trust_enable(repo, data_dir, tmp_path):
    src = _write_ext(tmp_path / "src", "board")
    runner = CliRunner()
    result = runner.invoke(extension_app, ["install", str(src)])
    assert result.exit_code == 0, result.output
    assert (data_dir / "extensions" / "board" / "main.js").is_file()

    result = runner.invoke(extension_app, ["trust", "notes", "--repo", "app"])
    assert result.exit_code == 0, result.output
    assert ext.find("notes").state == "trusted"

    assert runner.invoke(extension_app, ["enable", "notes"]).exit_code == 1
    result = runner.invoke(extension_app, ["enable", "notes", "--project",
                                           str(repo.id)])
    assert result.exit_code == 0, result.output
    assert ext.effective_enabled("notes", repo.id) is True

    listing = runner.invoke(extension_app, ["list"]).output
    assert "notes" in listing and "board" in listing
    assert runner.invoke(extension_app, ["install", str(src)]).exit_code == 1


def test_source_install_available_in_editor(flask_client, repo, data_dir, tmp_path):
    source = _write_ext(tmp_path / "sources", "custom-board")
    (source / "node_modules").mkdir()
    (source / "node_modules" / "build-only.js").write_text("build dependency")
    response = flask_client.post("/api/extensions/install", json={"source": str(source)})
    assert response.status_code == 200
    assert response.get_json()["id"] == "custom-board"
    assert response.get_json()["state"] == "trusted"
    assert response.get_json()["renders"] is False
    assert not (data_dir / "extensions" / "custom-board" / "node_modules").exists()
    assert flask_client.post("/api/extensions/custom-board/enable",
                             json={"project": repo.id}).status_code == 200
    listing = flask_client.get(f"/api/extensions?project={repo.id}").get_json()
    installed = next(e for e in listing["extensions"] if e["id"] == "custom-board")
    assert installed["renders"] is True
    assert installed["contributes"]["surfaces"][0]["slot"] == "overview.panel"
    assert flask_client.post("/api/extensions/install",
                             json={"source": str(source)}).status_code == 400


@pytest.mark.parametrize("source", [None, "", 17, "  "])
def test_source_install_validates_input(flask_client, tmp_db, data_dir, source):
    assert flask_client.post("/api/extensions/install",
                             json={"source": source}).status_code == 400


def test_source_install_is_admin_only(flask_client, repo, data_dir, tmp_path):
    source = _write_ext(tmp_path / "sources", "custom-board")
    for headers in (EDITOR, VIEWER):
        assert flask_client.post("/api/extensions/install", headers=headers,
                                 json={"source": str(source)}).status_code == 403
    assert not (data_dir / "extensions" / "custom-board").exists()
