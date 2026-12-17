import json

from sqlmodel import text

from lib.files.classify import TEXT_CAP
from lib.orm import SessionLocal
from tests.files.conftest import ADMIN, EDITOR


def _codex_session(traced_session, trace_id, cwd):
    traced_session(trace_id, cwd)
    with SessionLocal() as db:
        db.exec(text("UPDATE sessions SET agent_type = 'codex' WHERE trace_id = :trace"),
                params={"trace": trace_id})
        db.commit()


def _post(client, trace_id="codex", headers=ADMIN, **body):
    return client.post("/api/files/conversation-preview", headers=headers,
                       json={"session": trace_id, **body})


def test_codex_external_preview_confinement(flask_client, traced_session, tmp_path):
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    first = tmp_path / "first.txt"
    sibling = tmp_path / "sibling.txt"
    first.write_text("first private file")
    sibling.write_text("sibling private file")
    alias = cwd / "report.txt"
    alias.symlink_to(first)
    _codex_session(traced_session, "codex", cwd)
    _codex_session(traced_session, "another-codex", cwd)
    traced_session("claude", cwd)
    _codex_session(traced_session, "no-cwd", None)

    response = _post(flask_client, path="report.txt")
    assert response.status_code == 200
    assert response.json["path"] == str(first.resolve())
    assert b"first private file" not in response.data
    confirmation = response.json["confirmation"]

    def raw(trace_id, path, **extra):
        return flask_client.get("/api/files/raw", headers=ADMIN, query_string={
            "session": trace_id, "path": str(path), **extra,
        })

    assert raw("codex", alias, confirmation=confirmation).status_code == 403
    assert _post(flask_client, headers=EDITOR, path="report.txt").status_code == 403
    assert _post(flask_client, headers=EDITOR, confirmation=confirmation).status_code == 403
    assert _post(flask_client, "another-codex", confirmation=confirmation).status_code == 403
    assert _post(flask_client, "claude", path="report.txt").status_code == 403
    assert _post(flask_client, "unrecorded", path=str(first)).status_code == 403
    assert _post(flask_client, "no-cwd", path="report.txt").json == {"error": "unknown_cwd"}
    assert _post(flask_client, path="sandbox:/host/report.txt").status_code == 400
    assert _post(flask_client, path="missing.txt").status_code == 404
    assert _post(flask_client, path=str(tmp_path)).status_code == 404

    result = _post(flask_client, confirmation=confirmation)
    assert result.data == b"first private file"
    assert json.loads(result.headers["X-File-Preview"])["preview"] == "code"
    assert result.headers["Cache-Control"] == "no-store"
    assert raw("codex", first).status_code == 403
    assert raw("codex", sibling).status_code == 403
    assert raw("another-codex", first).status_code == 403

    alias.unlink()
    alias.symlink_to(sibling)
    result = _post(flask_client, confirmation=confirmation)
    assert result.status_code == 409
    assert result.json == {"error": "target_changed"}
    assert b"private file" not in result.data

    fresh = _post(flask_client, path="report.txt").json["confirmation"]
    replacement = tmp_path / "replacement.txt"
    replacement.write_text("unconfirmed replacement")
    replacement.replace(sibling)
    assert _post(flask_client, confirmation=fresh).status_code == 409


def test_confirmed_preview_keeps_type_and_size_limits(
        flask_client, traced_session, tmp_path, monkeypatch):
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    monkeypatch.setenv("HOME", str(tmp_path))
    _codex_session(traced_session, "no-cwd", None)
    _codex_session(traced_session, "codex", cwd)
    for name, data, kind, trace_id in [
        ("large.md", b"x" * (TEXT_CAP + 1), "too_large", "codex"),
        ("binary", b"\x00secret", "binary", "no-cwd"),
    ]:
        path = tmp_path / name
        path.write_bytes(data)
        prepared = _post(flask_client, trace_id, path=f"~/{name}")
        assert prepared.status_code == 200
        result = _post(flask_client, trace_id, confirmation=prepared.json["confirmation"])
        assert result.status_code == 200
        assert result.data == b""
        assert json.loads(result.headers["X-File-Preview"])["preview"] == kind
