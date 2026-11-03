"""F200 S4 — `/api/archive/packages` and the `archive` settings block."""

from __future__ import annotations

from tests.features.test_archive_cold import (  # noqa: F401  (fixtures)
    EDITOR, _sql, archive_dir, cold_world,
)


_URL = "/api/archive/packages"


def _post_ok(client, path, body=None):
    resp = client.post(path, json=body, headers=EDITOR)
    assert resp.status_code == 200, resp.get_json()
    return resp.get_json()


def _pack_twice(client, fid: int) -> int:
    dry = _post_ok(client, _URL, {"kind": "feature", "subject": fid,
                                  "dry_run": True})
    assert dry["dry_run"] is True
    assert client.get(_URL).get_json()["packages"] == []
    pid = _post_ok(client, _URL, {"kind": "feature", "subject": fid})["package_id"]
    again = client.post(_URL, json={"kind": "feature", "subject": fid},
                        headers=EDITOR)
    assert again.status_code == 409
    return pid


def _check_listed(client, pid: int, fid: int, trace: str) -> None:
    listed = client.get(f"{_URL}?verify=1").get_json()
    assert [(p["id"], p["status"]) for p in listed["packages"]] == [(pid, "ok")]
    assert client.get(f"{_URL}/{pid}").get_json()["subject"] == f"feature:{fid}"
    assert client.get(f"/api/sessions/{trace}/map").status_code == 409


def test_archive_api_pack_restore_rm(cold_world, flask_client):
    w = cold_world()
    pid = _pack_twice(flask_client, w["fid"])
    _check_listed(flask_client, pid, w["fid"], w["declared"])
    assert flask_client.delete(f"{_URL}/{pid}", headers=EDITOR).status_code == 409
    _post_ok(flask_client, f"{_URL}/{pid}/restore")
    assert flask_client.get(f"/api/sessions/{w['declared']}/map").status_code == 200
    assert flask_client.delete(f"{_URL}/{pid}", headers=EDITOR).status_code == 200
    assert flask_client.get(f"{_URL}/{pid}").status_code == 404


def test_archive_api_rejects_bad_requests(cold_world, flask_client):
    url = "/api/archive/packages"
    cases = [
        ({"kind": "bogus"}, 400),
        ({"kind": "feature", "subject": "x"}, 400),
        ({"kind": "feature", "subject": 999999}, 404),
        ({"kind": "sweep", "selection": {}}, 400),
        ({"kind": "sweep"}, 400),
        ({"kind": "sweep", "selection": {"trace_ids": "abc"}}, 400),
        ({"kind": "sweep", "selection": {"before": 123}}, 400),
    ]
    for body, status in cases:
        assert flask_client.post(url, json=body, headers=EDITOR).status_code \
            == status, body
    assert flask_client.post(f"{url}/424242/restore",
                             headers=EDITOR).status_code == 404
    live = cold_world("live one")["fid"]
    _sql("UPDATE features SET archived_at = NULL WHERE id = :f", f=live)
    assert flask_client.post(url, json={"kind": "feature", "subject": live},
                             headers=EDITOR).status_code == 409


def test_archive_api_writes_need_an_editor(flask_client):
    from lib.auth import create_token
    viewer = {"Authorization": f"Bearer {create_token(3, 'vi', 'viewer')}"}
    for method, path in (("post", "/api/archive/packages"),
                         ("post", "/api/archive/packages/1/restore"),
                         ("delete", "/api/archive/packages/1")):
        resp = getattr(flask_client, method)(path, json={}, headers=viewer)
        assert resp.status_code == 403, (method, path, resp.status_code)


def test_archive_api_sweep_by_trace(cold_world, flask_client, session_row):
    session_row("orphan-ended")
    _sql("UPDATE sessions SET status = 'ended' WHERE trace_id = 'orphan-ended'")
    body = {"kind": "sweep", "selection": {"trace_ids": ["orphan-ended"]}}
    resp = flask_client.post("/api/archive/packages", json=body, headers=EDITOR)
    assert resp.status_code == 200, resp.get_json()
    assert resp.get_json()["sessions"] == ["orphan-ended"]


def test_archive_settings_block_round_trips_dir(flask_client, monkeypatch,
                                                tmp_path):
    from lib.settings import settings
    monkeypatch.setattr(settings.archive, "dir", None)
    got = flask_client.get("/api/settings/archive").get_json()
    assert [(f["key"], f["value"]) for f in got["fields"]] == [("dir", "")]

    saved = []
    monkeypatch.setattr("web.blueprints.settings.save_settings",
                        lambda body, scope: saved.append((body, scope)))
    target = str(tmp_path / "cold")
    resp = flask_client.put("/api/settings/archive", json={"dir": target},
                            headers=EDITOR)
    assert resp.status_code == 200, resp.get_json()
    assert saved[-1] == ({"archive": {"dir": target}}, "local")
    monkeypatch.setattr(settings.archive, "dir", tmp_path / "cold")
    got = flask_client.get("/api/settings/archive").get_json()
    assert got["fields"][0]["value"] == target

    assert flask_client.put("/api/settings/archive", json={"dir": ""},
                            headers=EDITOR).status_code == 200
    from lib.settings import ArchiveConfig
    assert ArchiveConfig(**saved[-1][0]["archive"]).dir is None
