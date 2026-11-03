"""F200 S2 — cold archive packages: schema, pack, restore, guards."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import zipfile
from pathlib import Path

import pytest
from sqlmodel import text
from typer.testing import CliRunner

from cli.app import app
from lib.auth import create_token
from lib.features import archive, attribution
from lib.orm import SessionLocal

EDITOR = {"Authorization": f"Bearer {create_token(2, 'ed', 'editor')}"}
runner = CliRunner()

_SAME_BYTES = b"shared attachment bytes"


def _sql(sql: str, **binds):
    with SessionLocal() as session:
        result = session.execute(text(sql).bindparams(**binds))
        rows = result.all() if result.returns_rows else None
        session.commit()
    return rows


def _one(sql: str, **binds):
    return _sql(sql, **binds)[0][0]


def _end(trace_id: str) -> None:
    _sql("UPDATE sessions SET status = 'ended', ended_at = '2026-09-01 10:00:00'"
         " WHERE trace_id = :t", t=trace_id)


def _spans(trace_id: str, n: int = 3) -> None:
    for i in range(n):
        _sql("INSERT INTO session_spans (trace_id, span_id, name, start_time,"
             " attributes) VALUES (:t, :s, 'tool.Read', '2026-09-01 10:00:00',"
             " '{\"k\": 1}')", t=trace_id, s=f"{trace_id}-s{i}")
        _sql("INSERT INTO session_trace_map (trace_id, span_id, name,"
             " start_time) VALUES (:t, :s, 'tool.Read', '2026-09-01 10:00:00')",
             t=trace_id, s=f"{trace_id}-s{i}")
    _sql("INSERT INTO prompt_images (trace_id, prompt_span_id, idx, media_type,"
         " bytes, byte_size, sha256) VALUES (:t, 'p1', 0, 'image/png', :b, :n,"
         " :h)", t=trace_id, b=b"\x89PNG" + trace_id.encode(),
         n=4 + len(trace_id), h=hashlib.sha256(trace_id.encode()).hexdigest())
    _sql("INSERT INTO bridge_messages (trace_id, body) VALUES (:t, 'steer')",
         t=trace_id)
    _sql("INSERT INTO turn_usage (trace_id, turn_uuid, turn_index, timestamp,"
         " output_tokens) VALUES (:t, :u, 0, '2026-09-01 10:00:00', 7)",
         t=trace_id, u=f"{trace_id}-turn")


def _attachment(table: str, owner_col: str, owner, data: bytes) -> None:
    _sql(f"INSERT INTO {table} ({owner_col}, idx, kind, filename, media_type,"
         " bytes, byte_size, sha256) VALUES (:o, (SELECT COUNT(*) FROM"
         f" {table}), 'file', 'a.txt', 'text/plain', :b, :n, :h)",
         o=owner, b=data, n=len(data), h=hashlib.sha256(data).hexdigest())


@pytest.fixture
def archive_dir(tmp_path, monkeypatch):
    from lib.settings import settings
    directory = tmp_path / "archive"
    monkeypatch.setattr(settings.archive, "dir", directory)
    return directory


@pytest.fixture
def cold_world(tmp_db, archive_dir, feature_row, session_row, native_task,
               task_run_row, defect_row):
    """An archived feature with attachments everywhere, comments, two
    exclusive ended sessions with detail, and one session a live feature
    shares. Returns a dict of the ids."""
    counter = {"n": 0}

    def _make(title: str = "done work") -> dict:
        from lib.features import attachments
        counter["n"] += 1
        fid = feature_row(title, stage="shipped").id
        task = native_task(title=f"{title} task", status="done", feature_id=fid)
        declared, run = f"decl-{fid}", f"run-{fid}"
        shared = f"shared-{fid}"
        for trace in (declared, run, shared):
            session_row(trace, cost=1.5, title=trace)
            _end(trace)
            _spans(trace)
        attribution.attribute(fid, declared, attributing_trace=declared)
        attribution.attribute(fid, shared, attributing_trace=shared)
        live = feature_row(f"{title} still live").id
        attribution.attribute(live, shared, attributing_trace=shared)
        task_run_row(task, trace_id=run, status="done")
        defect_row(fid, status="closed", symptom=f"{title} bug")
        defect = _one("SELECT id FROM defects WHERE feature_id = :f", f=fid)
        attachments.attach(fid, filename="spec.txt", data=_SAME_BYTES)
        _attachment("agent_task_attachments", "task_id", task, _SAME_BYTES)
        _attachment("defect_attachments", "defect_id", defect, b"defect shot")
        _sql("INSERT INTO comment_threads (subject_kind, subject_id, created_at,"
             " updated_at) VALUES ('task', :t, 'x', 'x')", t=str(task))
        thread = _one("SELECT MAX(id) FROM comment_threads")
        _sql("INSERT INTO comments (thread_id, body, created_at, updated_at)"
             " VALUES (:t, 'looks good', 'x', 'x')", t=thread)
        comment = _one("SELECT MAX(id) FROM comments")
        _attachment("comment_attachments", "comment_id", comment, b"comment pic")
        archive.archive(fid)
        return {"fid": fid, "task": task, "defect": defect, "declared": declared,
                "run": run, "shared": shared, "comment": comment}
    return _make


_MOVED = {
    "feature_attachments": "feature_id = :fid",
    "agent_task_attachments": "task_id = :task",
    "defect_attachments": "defect_id = :defect",
    "comment_attachments": "comment_id = :comment",
    "session_spans": "trace_id IN (:declared, :run)",
    "session_trace_map": "trace_id IN (:declared, :run)",
    "prompt_images": "trace_id IN (:declared, :run)",
    "bridge_messages": "trace_id IN (:declared, :run)",
}


def _binds(w: dict, where: str) -> dict:
    return {k: v for k, v in w.items() if f":{k}" in where}


def _moved_counts(w: dict) -> dict:
    return {t: _one(f"SELECT COUNT(*) FROM {t} WHERE {where}",
                    **_binds(w, where)) for t, where in _MOVED.items()}


def _moved_hash(w: dict, skip_span: str | None = None) -> dict:
    out = {}
    for table, where in _MOVED.items():
        rows = _sql(f"SELECT * FROM {table} WHERE {where} ORDER BY rowid",
                    **_binds(w, where))
        rows = [tuple(r) for r in rows if skip_span is None
                or table != "session_trace_map" or r[2] != skip_span]
        out[table] = hashlib.sha256(repr(rows).encode()).hexdigest()
    return out


def _pack(fid: int) -> dict:
    out = runner.invoke(app, ["archive", "pack", "feature", str(fid), "--json"])
    assert out.exit_code == 0, out.output
    return json.loads(out.output)


_HOT = ("features", "feature_events", "sessions", "turn_usage", "agent_tasks",
        "agent_task_runs", "defects", "comments")


def _hot_counts(w: dict) -> dict:
    out = {t: _one(f"SELECT COUNT(*) FROM {t}") for t in _HOT}
    out["shared spans"] = _one(
        "SELECT COUNT(*) FROM session_spans WHERE trace_id = :t", t=w["shared"])
    return out


def _read_package(path: str) -> tuple[dict, list[str]]:
    """The manifest and the blob names, each blob checked against its name."""
    with zipfile.ZipFile(path) as zf:
        blobs = [n for n in zf.namelist() if n.startswith("blobs/")]
        bad = [n for n in blobs
               if hashlib.sha256(zf.read(n)).hexdigest() != n[6:]]
        assert not bad
        return json.loads(zf.read("manifest.json")), blobs


def _cold_pointers(w: dict) -> dict:
    rows = _sql("SELECT trace_id, cold_package_id FROM sessions WHERE trace_id"
                " IN (:a, :b, :c)", a=w["declared"], b=w["run"], c=w["shared"])
    return {"feature": _one("SELECT cold_package_id FROM features WHERE id = :f",
                            f=w["fid"]), **{r[0]: r[1] for r in rows}}


def _check_manifest(path: str, before: dict, w: dict) -> None:
    manifest, blobs = _read_package(path)
    assert manifest["format"] == "regin-archive/1"
    assert {t: manifest["tables"][t]["rows"] for t in before} == before
    assert min(before.values()) > 0
    attachments = sum(n for t, n in before.items() if "attachments" in t)
    # The feature's and the task's attachment carry the same bytes: one blob.
    assert len(blobs) == attachments - 1 + before["prompt_images"]
    assert manifest["shared_sessions"] == [w["shared"]]
    assert sorted(manifest["sessions"]) == sorted([w["declared"], w["run"]])


def test_archive_pack_feature_closure(cold_world):
    w = cold_world()
    before, hot_before = _moved_counts(w), _hot_counts(w)

    result = _pack(w["fid"])

    _check_manifest(result["path"], before, w)
    assert set(_moved_counts(w).values()) == {0}
    assert _hot_counts(w) == hot_before
    pid = result["package_id"]
    assert _cold_pointers(w) == {"feature": pid, w["declared"]: pid,
                                 w["run"]: pid, w["shared"]: None}
    assert _one("SELECT COUNT(*) FROM archive_packages") == 1


def test_archive_pack_verifies_before_delete(cold_world, archive_dir,
                                             monkeypatch):
    w = cold_world()
    before = _moved_counts(w)
    import lib.archive.pack as pack_module

    def _boom(*_a, **_k):
        raise RuntimeError("injected registration failure")
    monkeypatch.setattr(pack_module, "_delete_moved", _boom)

    out = runner.invoke(app, ["archive", "pack", "feature", str(w["fid"])])
    assert out.exit_code != 0

    assert _moved_counts(w) == before
    assert _one("SELECT COUNT(*) FROM archive_packages") == 0
    assert _one("SELECT cold_package_id FROM features WHERE id = :f",
                f=w["fid"]) is None
    assert _one("SELECT COUNT(*) FROM sessions WHERE cold_package_id IS NOT"
                " NULL") == 0
    files = list(archive_dir.glob("*.regin.zip"))
    assert len(files) == 1
    from lib.archive.fmt import PackageReader
    with PackageReader(files[0]) as reader:
        reader.check()
    verify = runner.invoke(app, ["archive", "verify"])
    assert verify.exit_code == 1
    assert f"unregistered {files[0].resolve()}" in verify.output


def _restore(package_id: int):
    return runner.invoke(app, ["archive", "restore", str(package_id), "--json"])


def test_archive_restore_roundtrip(cold_world):
    w = cold_world()
    late = f"{w['declared']}-s0"
    before = _moved_hash(w, skip_span=late)
    result = _pack(w["fid"])
    # A late span re-records one packed map row while the session is cold.
    _sql("INSERT INTO session_trace_map (trace_id, span_id, name, start_time)"
         " VALUES (:t, :s, 'tool.Read', '2026-09-01 10:00:00')",
         t=w["declared"], s=late)

    out = _restore(result["package_id"])
    assert out.exit_code == 0, out.output
    report = json.loads(out.output)
    assert (report["already_present"],
            report["tables"]["session_trace_map"]["already_present"]) == (1, 1)
    assert _moved_hash(w, skip_span=late) == before
    assert _one("SELECT COUNT(*) FROM session_trace_map WHERE span_id = :s",
                s=late) == 1
    assert _one("SELECT restored_at FROM archive_packages WHERE id = :p",
                p=result["package_id"]) is not None
    assert set(_cold_pointers(w).values()) == {None}
    assert Path(result["path"]).is_file()
    # Restoring twice is refused, not repeated.
    assert _restore(result["package_id"]).exit_code == 1


def _rewrite_manifest(path: str, **changes) -> None:
    src = Path(path)
    tmp = src.with_suffix(".tmp")
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(tmp, "w") as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "manifest.json":
                manifest = json.loads(data)
                for key, fn in changes.items():
                    manifest[key] = fn(manifest[key])
                data = json.dumps(manifest).encode()
            zout.writestr(item, data)
    tmp.replace(src)
    _sql("UPDATE archive_packages SET sha256 = :h WHERE path = :p",
         h=hashlib.sha256(src.read_bytes()).hexdigest(), p=src.name)


def _add_column(tables: dict) -> dict:
    tables["feature_attachments"]["columns"].append("bogus")
    return tables


@pytest.mark.parametrize("damage, reason", [
    ("byte", "does not match its registered sha256"),
    ("revision", "newer than this database's head"),
    ("column", "feature_attachments has no column(s) bogus"),
])
def test_archive_restore_refuses_bad_package(cold_world, monkeypatch,
                                             damage, reason):
    w = cold_world()
    result = _pack(w["fid"])
    path = Path(result["path"])
    if damage == "byte":
        raw = bytearray(path.read_bytes())
        raw[len(raw) // 2] ^= 0xFF
        path.write_bytes(bytes(raw))
    elif damage == "revision":
        _rewrite_manifest(result["path"], schema_revision=lambda _r: "9999")
    else:
        _rewrite_manifest(result["path"], tables=_add_column)
    counts = _moved_counts(w)
    events: list = []

    class _Recorder:
        def write(self, event, **kw):
            events.append((event, kw))

        def read(self, event, **kw):
            pass

        def error(self, event, **kw):
            pass
    import lib.archive.restore as restore_module
    monkeypatch.setattr(restore_module, "log", _Recorder())

    out = runner.invoke(app, ["archive", "restore", str(result["package_id"])])
    assert out.exit_code == 1
    assert reason in out.output
    assert _moved_counts(w) == counts
    assert _one("SELECT restored_at FROM archive_packages WHERE id = :p",
                p=result["package_id"]) is None
    assert _one("SELECT cold_package_id FROM features WHERE id = :f",
                f=w["fid"]) == result["package_id"]
    assert [e for e, _ in events] == ["archive_restore_refused"]


def test_feature_unarchive_restores_cold(cold_world):
    w = cold_world()
    before = _moved_counts(w)
    _pack(w["fid"])

    out = runner.invoke(app, ["feature", "unarchive", str(w["fid"]), "--json"])
    assert out.exit_code == 0, out.output
    assert json.loads(out.output)["state"] == "live"
    assert _moved_counts(w) == before
    assert _one("SELECT cold_package_id FROM features WHERE id = :f",
                f=w["fid"]) is None

    archive.archive(w["fid"])
    moved = _pack(w["fid"])
    Path(moved["path"]).rename(Path(moved["path"]).with_suffix(".away"))
    archived_at = _one("SELECT archived_at FROM features WHERE id = :f",
                       f=w["fid"])
    out = runner.invoke(app, ["feature", "unarchive", str(w["fid"])])
    assert out.exit_code == 1
    assert "is missing" in out.output
    assert _one("SELECT archived_at FROM features WHERE id = :f",
                f=w["fid"]) == archived_at
    assert _one("SELECT cold_package_id FROM features WHERE id = :f",
                f=w["fid"]) == moved["package_id"]


def _check_cold_reads(client, w: dict, pid: int) -> None:
    sid = w["declared"]
    for method, url in (("get", f"/api/sessions/{sid}/map"),
                        ("get", f"/api/sessions/{sid}"),
                        ("get", f"/api/sessions/{sid}/tool-rollup"),
                        ("post", f"/api/sessions/{sid}/materialize")):
        resp = getattr(client, method)(url)
        assert (resp.status_code, resp.get_json()["cold"]["package_id"]) \
            == (409, pid), url
    assert client.get(f"/api/sessions/{w['shared']}/map").status_code == 200
    listed = client.get(
        f"/api/sessions?trace_id={w['declared']}&archive=show").get_json()
    assert [r["trace_id"] for r in listed["items"]] == [w["declared"]]


def _check_stub_deletes(client, pid: int) -> None:
    """A sweep-style stub no archived feature owns is still the only
    pointer to its package: every delete path refuses it."""
    _sql("UPDATE sessions SET cold_package_id = :p WHERE trace_id = 'swept'",
         p=pid)
    out = runner.invoke(app, ["trace", "prune", "--days", "1",
                              "--drop-sessions", "--yes"])
    assert out.exit_code != 0, out.output
    from lib.archive.core import ProtectedByColdPackage
    from lib.trace.prune import prune_trace_data
    with pytest.raises(ProtectedByColdPackage):
        prune_trace_data(days=1, drop_sessions=True, dry_run=False)
    assert client.delete("/api/sessions/swept").status_code == 409
    assert client.post("/api/sessions/batch-delete",
                       json={"trace_ids": ["swept"]}).status_code == 409
    assert _one("SELECT COUNT(*) FROM sessions WHERE trace_id = 'swept'") == 1


def test_archive_cold_reads_and_guards(cold_world, flask_client, session_row):
    w = cold_world()
    session_row("swept", started="2020-01-01 00:00:00")
    ledger_before = flask_client.get(f"/api/features/{w['fid']}").get_json()
    result = _pack(w["fid"])
    pid = result["package_id"]

    _check_cold_reads(flask_client, w, pid)
    ledger = flask_client.get(f"/api/features/{w['fid']}")
    assert ledger.status_code == 200
    assert [ledger.get_json()[k] for k in ("cost", "stage")] \
        == [ledger_before[k] for k in ("cost", "stage")]
    assert flask_client.patch(f"/api/features/{w['fid']}",
                              json={"title": "renamed"},
                              headers=EDITOR).status_code == 409
    _check_stub_deletes(flask_client, pid)

    rm = runner.invoke(app, ["archive", "rm", str(pid)])
    assert (rm.exit_code, "only copy" in rm.output) == (1, True)
    assert Path(result["path"]).is_file()


def test_archive_pack_holds_an_unfit_alias_group(cold_world, run_alias,
                                                 session_row):
    w = cold_world()
    session_row("alias-live")
    _spans("alias-live")
    run_alias("alias-live", w["declared"])
    spans = _one("SELECT COUNT(*) FROM session_spans WHERE trace_id IN"
                 " (:a, :d)", a="alias-live", d=w["declared"])

    result = _pack(w["fid"])

    assert result["held_sessions"] == [w["declared"]]
    assert result["sessions"] == [w["run"]]
    assert _one("SELECT COUNT(*) FROM session_spans WHERE trace_id IN"
                " (:a, :d)", a="alias-live", d=w["declared"]) == spans
    assert _one("SELECT COUNT(*) FROM sessions WHERE cold_package_id IS NOT"
                " NULL AND trace_id IN ('alias-live', :d)", d=w["declared"]) == 0


def test_archive_rowless_alias_reads_cold(cold_world, run_alias,
                                          flask_client):
    w = cold_world()
    _spans("alias-rowless")
    run_alias("alias-rowless", w["declared"])

    result = _pack(w["fid"])

    assert "alias-rowless" in result["sessions"]
    resp = flask_client.get("/api/sessions/alias-rowless/map")
    assert (resp.status_code, resp.get_json()["cold"]["package_id"]) \
        == (409, result["package_id"])


def test_archive_pack_refuses_a_session_resumed_midway(cold_world,
                                                       archive_dir):
    from lib.archive import pack as pack_module
    from lib.archive.core import ArchiveRefused
    w = cold_world()
    before = _moved_counts(w)
    plan = pack_module.plan_feature(w["fid"])
    _sql("UPDATE sessions SET status = 'active' WHERE trace_id = :t",
         t=w["declared"])

    with pytest.raises(ArchiveRefused, match="resumed"):
        pack_module.execute(plan)

    assert _moved_counts(w) == before
    assert set(_cold_pointers(w).values()) == {None}
    assert _one("SELECT COUNT(*) FROM archive_packages") == 0
    assert len(list(archive_dir.glob("*.regin.zip"))) == 1


def test_archive_dir_containment(cold_world, archive_dir, tmp_path,
                                 monkeypatch):
    w = cold_world()
    result = _pack(w["fid"])
    pid, name = result["package_id"], Path(result["path"]).name
    outside = tmp_path / "outside.regin.zip"
    outside.write_bytes(Path(result["path"]).read_bytes())
    (archive_dir / "link.regin.zip").symlink_to(outside)

    for bad in ("../outside.regin.zip", str(outside), "link.regin.zip"):
        _sql("UPDATE archive_packages SET path = :p WHERE id = :i", p=bad, i=pid)
        out = runner.invoke(app, ["archive", "restore", str(pid)])
        assert out.exit_code == 1, bad
        assert f"archive package {pid}" in out.output
        verify = runner.invoke(app, ["archive", "verify", "--json"])
        status = json.loads(verify.output)["packages"][0]
        assert (status["id"], status["status"]) == (pid, "refused"), bad
        assert _moved_counts(w)["session_spans"] == 0

    _sql("UPDATE archive_packages SET path = :p WHERE id = :i", p=name, i=pid)
    from lib.settings import settings
    monkeypatch.setattr(settings.archive, "dir", tmp_path / "elsewhere")
    out = runner.invoke(app, ["archive", "restore", str(pid)])
    assert out.exit_code == 0, out.output
    assert _moved_counts(w)["session_spans"] == 6


def test_archive_schema_upgrade(tmp_db, tmp_path):
    from alembic import command

    import lib.orm.engine as engine
    from cli.commands import db as db_cmd
    from lib import db_migrate
    from tests.core.test_db_migrate import _FIXTURE_0008, _shape

    engine.dispose_engine()
    Path(tmp_db).unlink()
    conn = sqlite3.connect(str(tmp_db))
    conn.executescript(_FIXTURE_0008.read_text())
    conn.commit()
    conn.close()
    command.stamp(db_migrate._config(), "0008")
    command.upgrade(db_migrate._config(), "0052")
    conn = sqlite3.connect(str(tmp_db))
    conn.execute("INSERT INTO features (id, title) VALUES (5, 'f')")
    conn.execute("INSERT INTO sessions (trace_id, started_at, last_seen)"
                 " VALUES ('t', 'x', 'x')")
    conn.commit()
    conn.close()

    db_cmd.cmd_migrate()

    fresh = tmp_path / "fresh.db"
    conn = sqlite3.connect(str(fresh))
    conn.executescript(engine.load_schema_sql())
    conn.close()
    upgraded = _shape(str(tmp_db))
    assert upgraded == _shape(str(fresh))
    assert "archive_packages" in upgraded
    for table in ("features", "sessions"):
        assert "cold_package_id" in [c[0] for c in upgraded[table][0]]
    conn = sqlite3.connect(str(tmp_db))
    try:
        assert conn.execute("SELECT cold_package_id FROM features").fetchall() \
            == [(None,)]
        assert conn.execute("SELECT cold_package_id FROM sessions").fetchall() \
            == [(None,)]
    finally:
        conn.close()
