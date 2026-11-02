"""F195 — a pipeline row carries any file, not only images.

Storage and validation (A1–A10) through the routes, and delivery to a run
(A11–A15): images keep riding the launch, files are named in the prompt with
the command that fetches them.
"""

from __future__ import annotations

import base64
import hashlib
import io
import sqlite3
import zipfile
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import unquote

import pytest
from alembic import command
from sqlalchemy import text
from typer.testing import CliRunner

from lib import db_migrate
from lib.auth import create_token
from lib.comments import store as comments
from lib.orm import SessionLocal
from lib.settings import settings
from lib.tasks import runs

EDITOR = {"Authorization": f"Bearer {create_token(2, 'ed', 'editor')}"}
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
_SCHEMA_SQL = Path(__file__).resolve().parents[2] / "db" / "schema.sql"


def _zip() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        archive.writestr("rows.csv", "a,b\n1,2\n")
    return buf.getvalue()


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _post(client, url, data, filename=None):
    body = {"data_b64": _b64(data)}
    if filename is not None:
        body["filename"] = filename
    return client.post(url, json=body, headers=EDITOR)


def _feature(client, title="a feature") -> int:
    resp = client.post("/api/features", json={"title": title}, headers=EDITOR)
    assert resp.status_code == 201, resp.get_json()
    return resp.get_json()["id"]


def _task(client, **body) -> int:
    resp = client.post("/api/tasks", json={"title": "a slice", **body},
                       headers=EDITOR)
    assert resp.status_code == 201, resp.get_json()
    return resp.get_json()["task"]["id"]


def _defect(client, feature_id) -> int:
    resp = client.post("/api/defects", json={"symptom": "it broke",
                                             "feature_id": feature_id},
                       headers=EDITOR)
    assert resp.status_code == 201, resp.get_json()
    return resp.get_json()["defect"]["id"]


def _count(table: str) -> int:
    with SessionLocal() as session:
        return session.execute(text(f"SELECT count(*) FROM {table}")).scalar()


@pytest.fixture
def launcher(monkeypatch):
    state = SimpleNamespace(calls=[])

    def _fake(prompt, **kwargs):
        state.calls.append({"prompt": prompt, **kwargs})
        return SimpleNamespace(trace_id=f"sdk-fake{len(state.calls)}",
                               add_done_callback=lambda callback: None)

    monkeypatch.setattr(runs.supervisor, "launch_run", _fake)
    return state


def _launch(client, launcher, task_id) -> dict:
    assert client.post(f"/api/tasks/{task_id}/arm", json={},
                       headers=EDITOR).status_code == 200
    resp = client.post(f"/api/tasks/{task_id}/run", headers=EDITOR)
    assert resp.status_code == 201, resp.get_json()
    return launcher.calls[-1]


# ── storage and validation ───────────────────────────────────

def test_feature_accepts_zip_attachment(flask_client):
    feature_id = _feature(flask_client)

    resp = _post(flask_client, f"/api/features/{feature_id}/attachments",
                 _zip(), "data.zip")

    assert resp.status_code == 201, resp.get_json()
    row = resp.get_json()["attachment"]
    assert (row["kind"], row["filename"], row["media_type"]) == (
        "file", "data.zip", "application/zip")
    listed = flask_client.get(f"/api/features/{feature_id}",
                              headers=EDITOR).get_json()["attachments"]
    assert [r["filename"] for r in listed] == ["data.zip"]
    assert set(listed[0]) == {"id", "idx", "kind", "filename", "media_type",
                              "byte_size"}


def test_image_kind_sniffed_not_named(flask_client):
    task_id = _task(flask_client)

    row = _post(flask_client, f"/api/tasks/{task_id}/attachments", PNG,
                "x.zip").get_json()["attachment"]

    assert (row["kind"], row["media_type"]) == ("image", "image/png")


def test_file_over_attachment_ceiling_refused(flask_client, monkeypatch):
    monkeypatch.setattr(settings, "attachment_max_bytes", 1000)
    feature_id = _feature(flask_client)

    resp = _post(flask_client, f"/api/features/{feature_id}/attachments",
                 b"x" * 1001, "big.bin")

    assert resp.status_code == 400
    assert "1000 bytes" in resp.get_json()["error"]
    assert _count("feature_attachments") == 0


def test_image_over_prompt_ceiling_refused(flask_client, monkeypatch):
    monkeypatch.setattr(settings, "prompt_image_max_bytes", 1000)
    monkeypatch.setattr(settings, "attachment_max_bytes", 100000)
    task_id = _task(flask_client)

    resp = _post(flask_client, f"/api/tasks/{task_id}/attachments",
                 PNG + b"\x00" * 2000)

    assert resp.status_code == 400
    assert "image is larger than 1000 bytes" in resp.get_json()["error"]


def test_defect_accepts_log_file(flask_client):
    defect_id = _defect(flask_client, _feature(flask_client))

    resp = _post(flask_client, f"/api/defects/{defect_id}/attachments",
                 b"line one\nline two\n", "run.log")

    row = resp.get_json()["attachment"]
    assert (row["kind"], row["media_type"]) == ("file", "text/plain")
    with SessionLocal() as session:
        session.execute(text("PRAGMA foreign_keys = ON"))
        session.execute(text("DELETE FROM defects WHERE id = :i"),
                        {"i": defect_id})
        session.commit()
    assert _count("defect_attachments") == 0


def test_comment_posts_with_file_attachment(flask_client, monkeypatch):
    task_id = _task(flask_client)

    resp = flask_client.post(f"/api/tasks/{task_id}/comments", json={
        "body": "see attached", "attachments": [
            {"idx": 1, "data_b64": _b64(PNG)},
            {"idx": 2, "data_b64": _b64(_zip()), "filename": "trace.zip"}]},
        headers=EDITOR)

    assert resp.status_code == 201, resp.get_json()
    held = resp.get_json()["comment"]["attachments"]
    assert [(a["idx"], a["kind"]) for a in held] == [(1, "image"), (2, "file")]
    assert held[1]["filename"] == "trace.zip"

    monkeypatch.setattr(settings, "attachment_max_bytes", 10)
    before = _count("comments")
    refused = flask_client.post(f"/api/tasks/{task_id}/comments", json={
        "body": "too big", "attachments": [
            {"idx": 1, "data_b64": _b64(b"y" * 11), "filename": "big.bin"}]},
        headers=EDITOR)
    assert refused.status_code == 400
    assert _count("comments") == before


def test_attachment_filename_sanitized(flask_client):
    feature_id = _feature(flask_client)

    row = _post(flask_client, f"/api/features/{feature_id}/attachments",
                b"root:x:0:0", "../../etc/passwd").get_json()["attachment"]

    assert row["filename"] == "passwd"


def test_attachment_idx_never_reused(flask_client):
    task_id = _task(flask_client)
    url = f"/api/tasks/{task_id}/attachments"
    _post(flask_client, url, PNG)
    _post(flask_client, url, b"notes", "a.txt")

    assert flask_client.delete(f"{url}/2", headers=EDITOR).status_code == 200
    again = _post(flask_client, url, b"more", "b.txt").get_json()["attachment"]

    assert again["idx"] == 3


def test_file_download_has_disposition(flask_client):
    feature_id = _feature(flask_client)
    url = f"/api/features/{feature_id}/attachments"
    _post(flask_client, url, PNG)
    pdf = b"%PDF-1.4 fake report"
    _post(flask_client, url, pdf, "报告.pdf")

    resp = flask_client.get(f"{url}/2", headers=EDITOR)

    disposition = resp.headers["Content-Disposition"]
    assert disposition.startswith("attachment;")
    assert unquote(disposition.split("filename*=UTF-8''", 1)[1]) == "报告.pdf"
    assert resp.data == pdf
    inline = flask_client.get(f"{url}/1", headers=EDITOR)
    assert inline.headers["Content-Disposition"] == "inline"


_OLD = (("feature_images", "feature_id", "features"),
        ("agent_task_images", "task_id", "agent_tasks"),
        ("defect_images", "defect_id", "defects"),
        ("comment_images", "comment_id", "comments"))
_NEW = ("feature_attachments", "agent_task_attachments",
        "defect_attachments", "comment_attachments")


def _shape(path, tables) -> dict:
    conn = sqlite3.connect(str(path))
    try:
        out = {}
        for table in tables:
            cols = [(r[1], r[2].upper(), r[4], r[5]) for r in
                    conn.execute(f"PRAGMA table_info({table})").fetchall()]
            fks = sorted(tuple(r[2:5]) + (r[6],) for r in conn.execute(
                f"PRAGMA foreign_key_list({table})").fetchall())
            out[table] = (cols, fks)
        return out
    finally:
        conn.close()


def _seed_0050(db) -> str:
    conn = sqlite3.connect(str(db))
    try:
        conn.execute("INSERT INTO features (id, title, origin, created_at, "
                     "image_high_water) VALUES (1, 'f', 'native', "
                     "datetime('now'), 4)")
        conn.execute("INSERT INTO agent_tasks (id, title, status, source, "
                     "created_at, updated_at, image_high_water) VALUES (1, "
                     "'t', 'idea', 'web', datetime('now'), datetime('now'), 4)")
        conn.execute("INSERT INTO defects (id, symptom, symptom_key, status, "
                     "round, opened_at, updated_at, image_high_water) VALUES "
                     "(1, 's', 's', 'open', 0, datetime('now'), datetime('now'), 4)")
        conn.execute("INSERT INTO comment_threads (id, subject_kind, "
                     "subject_id, resolution_state, created_at, updated_at) "
                     "VALUES (1, 'task', '1', 'open', datetime('now'), "
                     "datetime('now'))")
        conn.execute("INSERT INTO comments (id, thread_id, body, created_at, "
                     "updated_at, image_high_water) VALUES (1, 1, 'c', "
                     "datetime('now'), datetime('now'), 4)")
        digest = hashlib.sha256(PNG).hexdigest()
        for table, owner_col, _ in _OLD:
            conn.execute(f"INSERT INTO {table} ({owner_col}, idx, media_type, "
                         "bytes, byte_size, sha256) VALUES (1, 3, "
                         "'image/png', ?, ?, ?)", (PNG, len(PNG), digest))
        conn.commit()
        return digest
    finally:
        conn.close()


def test_migration_keeps_existing_images(tmp_db, tmp_path):
    config = db_migrate._config()
    command.stamp(config, "head")
    command.downgrade(config, "0050")
    digest = _seed_0050(tmp_db)

    command.upgrade(config, "head")

    conn = sqlite3.connect(str(tmp_db))
    try:
        for (old, owner_col, owner), new in zip(_OLD, _NEW):
            rows = conn.execute(
                f"SELECT {owner_col}, idx, sha256, kind, filename FROM {new}"
            ).fetchall()
            assert rows == [(1, 3, digest, "image", "image-3.png")], new
            assert conn.execute(
                f"SELECT attachment_high_water FROM {owner}").fetchone() == (4,)
            assert conn.execute(
                "SELECT name FROM sqlite_master WHERE name = ?",
                (old,)).fetchone() is None
    finally:
        conn.close()
    fresh = tmp_path / "fresh.db"
    conn = sqlite3.connect(str(fresh))
    conn.executescript(_SCHEMA_SQL.read_text())
    conn.close()
    assert _shape(tmp_db, _NEW) == _shape(fresh, _NEW)


# ── delivery ─────────────────────────────────────────────────

def test_task_launch_carries_images_not_files(flask_client, launcher):
    task_id = _task(flask_client, body="do it")
    url = f"/api/tasks/{task_id}/attachments"
    _post(flask_client, url, PNG)
    _post(flask_client, url, _zip(), "data.zip")

    call = _launch(flask_client, launcher, task_id)

    assert [i["media_type"] for i in call["images"]] == ["image/png"]
    assert "data.zip" in call["prompt"]
    assert f"task attachment {task_id} '<N>'" in call["prompt"]


def test_task_attachment_cli_writes_original_filename(flask_client):
    from cli.commands.tasks import tasks_app  # noqa: PLC0415

    task_id = _task(flask_client)
    url = f"/api/tasks/{task_id}/attachments"
    _post(flask_client, url, PNG)
    data = _zip()
    _post(flask_client, url, data, "data.zip")

    result = CliRunner().invoke(tasks_app, ["attachment", str(task_id), "2"])

    assert result.exit_code == 0, result.output
    path = Path(result.output.strip())
    assert str(path).endswith("/data.zip")
    assert path.read_bytes() == data
    missing = CliRunner().invoke(tasks_app, ["attachment", str(task_id), "9"])
    assert missing.exit_code == 2
    assert "(it has: 1, 2)" in missing.output


def test_feature_prompt_lists_attachments_with_names(flask_client, launcher):
    feature_id = _feature(flask_client)
    url = f"/api/features/{feature_id}/attachments"
    _post(flask_client, url, PNG, "mock.png")
    _post(flask_client, url, _zip(), "data.zip")
    task_id = _task(flask_client, feature_id=feature_id, kind="build")

    call = _launch(flask_client, launcher, task_id)

    assert "  1 mock.png\n  2 data.zip" in call["prompt"]
    assert f"feature attachment {feature_id} '<N>'" in call["prompt"]
    assert call["images"] == []


def test_comment_file_listed_not_launched(flask_client, launcher):
    task_id = _task(flask_client, body="do it")
    from lib.comments import attachments as comment_attachments  # noqa: PLC0415

    staged = comment_attachments.check_post("look", [
        {"idx": 1, "data_b64": _b64(PNG)},
        {"idx": 2, "data_b64": _b64(_zip()), "filename": "trace.zip"}])
    thread = comments.open_thread("task", str(task_id))
    cid = comments.add_comment(thread["id"], body="look",
                               attachments=staged)["id"]

    call = _launch(flask_client, launcher, task_id)

    sent = [base64.b64decode(i["data_b64"]) for i in call["images"]]
    assert sent == [PNG]
    line = next(row for row in call["prompt"].splitlines() if "look" in row)
    assert line.endswith(
        f"(attachment:2 trace.zip — attachment_get(owner=\"comment\", "
        f"owner_id={cid}, idx=2))")


def test_defect_fix_prompt_lists_attachments(flask_client):
    from cli.commands.defects import defects_app  # noqa: PLC0415
    from lib.defects import fix_items  # noqa: PLC0415
    from lib.orm.models.tasks import AgentTask  # noqa: PLC0415
    from lib.tasks.run_prompt import _references_block  # noqa: PLC0415

    defect_id = _defect(flask_client, _feature(flask_client))
    url = f"/api/defects/{defect_id}/attachments"
    _post(flask_client, url, PNG, "shot.png")
    _post(flask_client, url, b"boom\n", "run.log")
    task_id = fix_items.create_for(defect_id).fix_task_id
    with SessionLocal() as session:
        body = session.get(AgentTask, task_id).body

    block = _references_block({"id": task_id, "body": body}, None)

    line = next(ln for ln in block.splitlines() if f"D{defect_id} " in ln)
    assert "attachments 1 shot.png, 2 run.log" in line
    assert f"defects attachment {defect_id} '<N>'" in line
    result = CliRunner().invoke(defects_app,
                                ["attachment", str(defect_id), "2"])
    assert result.exit_code == 0, result.output
    assert result.output.strip().endswith("/run.log")
