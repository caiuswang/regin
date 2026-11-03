"""F198 S2 — feature archiving: eligibility, the transaction, derived state,
the read/write boundary, prune protection and the default lists."""

from __future__ import annotations

import hashlib
import json
import threading

import pytest
from sqlmodel import text
from typer.testing import CliRunner

from cli.app import app
from lib.auth import create_token
from lib.features import archive, attribution
from lib.orm import SessionLocal

EDITOR = {"Authorization": f"Bearer {create_token(2, 'ed', 'editor')}"}
runner = CliRunner()


def _sql(sql: str, **binds):
    with SessionLocal() as session:
        result = session.execute(text(sql).bindparams(**binds))
        rows = result.all() if result.returns_rows else None
        session.commit()
    return rows


def _end(trace_id: str, last_seen: str = "2026-09-01 10:00:00") -> None:
    _sql("UPDATE sessions SET status = 'ended', ended_at = :s, last_seen = :s"
         " WHERE trace_id = :t", t=trace_id, s=last_seen)


@pytest.fixture
def shipped(tmp_db, feature_row, session_row, native_task, task_run_row,
            defect_row):
    """An archivable feature: shipped, a done task with a done run, a closed
    defect, an attachment, one ended declared session and one ended run
    session. Returns `(feature_id, task_id, declared_trace, run_trace)`."""
    counter = {"n": 0}

    def _make(title: str = "done work"):
        from lib.features import attachments as attachments_module
        counter["n"] += 1
        n = counter["n"]
        fid = feature_row(title, stage="shipped").id
        task = native_task(title=f"{title} task", status="done",
                           feature_id=fid)
        declared, run = f"decl-{fid}-{n}", f"run-{fid}-{n}"
        for trace in (declared, run):
            session_row(trace, cost=1.5, title=f"{title} {trace}")
            _end(trace)
        attribution.attribute(fid, declared, attributing_trace=declared)
        task_run_row(task, trace_id=run, status="done")
        defect_row(fid, status="closed", symptom=f"{title} bug")
        _sql("UPDATE defects SET missing_check = 'a test', closed_at ="
             " '2026-09-01 11:00:00' WHERE feature_id = :f", f=fid)
        attachments_module.attach(fid, filename="spec.txt",
                                  data=b"the spec bytes")
        return fid, task, declared, run
    return _make


_SNAPSHOT_TABLES = {
    "features": "SELECT id, title, body, origin, external_ref, project_id,"
                " branch, created_at FROM features ORDER BY id",
    "feature_events": "SELECT * FROM feature_events ORDER BY id",
    "feature_attachments": "SELECT id, feature_id, idx, sha256, bytes"
                           " FROM feature_attachments ORDER BY id",
    "agent_tasks": "SELECT id, title, body, status, feature_id"
                   " FROM agent_tasks ORDER BY id",
    "agent_task_runs": "SELECT * FROM agent_task_runs ORDER BY id",
    "defects": "SELECT * FROM defects ORDER BY id",
    "session_features": "SELECT * FROM session_features"
                        " ORDER BY trace_id, feature_id",
    "sessions": "SELECT * FROM sessions ORDER BY trace_id",
    "session_spans": "SELECT * FROM session_spans ORDER BY trace_id, span_id",
}


def _snapshot() -> dict[str, str]:
    out = {}
    for name, sql in _SNAPSHOT_TABLES.items():
        rows = [tuple(r) for r in _sql(sql)]
        out[name] = hashlib.sha256(repr(rows).encode()).hexdigest()
    return out


def _archived_at(fid: int):
    return _sql("SELECT archived_at FROM features WHERE id = :f", f=fid)[0][0]


def _listed_sessions(client, **params) -> list[str]:
    """Every trace id the session list pages through under `params`."""
    seen, cursor = [], None
    while True:
        query = {"size": 2, **params, **({"cursor": cursor} if cursor else {})}
        body = client.get("/api/sessions", query_string=query).get_json()
        seen += [row["trace_id"] for row in body["items"]]
        cursor = body["pagination"]["next_cursor"]
        if not cursor:
            return seen


def test_feature_archive_roundtrip(flask_client, shipped):
    fid, task, declared, run = shipped()
    before = _snapshot()

    resp = flask_client.post(f"/api/features/{fid}/archive", headers=EDITOR)
    assert resp.status_code == 200, resp.get_json()
    assert resp.get_json()["state"] == "archived"

    # A restart: drop every pooled connection and build a fresh app, so the
    # state can only come from the database.
    from lib.orm import engine as engine_module
    from web.app import create_app
    engine_module.get_engine().dispose()
    fresh = create_app()
    fresh.config["TESTING"] = True
    with fresh.test_client() as client:
        client.environ_base["HTTP_AUTHORIZATION"] = EDITOR["Authorization"]
        ledger = client.get(f"/api/features/{fid}").get_json()
    assert ledger["archive_state"] == "archived"

    out = runner.invoke(app, ["feature", "unarchive", str(fid), "--json"])
    assert out.exit_code == 0, out.output
    assert json.loads(out.output)["state"] == "live"
    assert _archived_at(fid) is None
    assert _snapshot() == before


@pytest.mark.parametrize("blocker", [
    "feature", "defect", "session", "task", "run", "schedule", "dependency",
])
def test_feature_archive_blockers(flask_client, shipped, native_task,
                                  defect_row, feature_row, task_run_row,
                                  blocker):
    fid, task, declared, run = shipped()
    expected = {
        "feature": lambda: _sql(
            "INSERT INTO feature_events (feature_id, kind, declared_by)"
            " VALUES (:f, 'restarted', 'operator')", f=fid) or str(fid),
        "defect": lambda: (defect_row(fid, symptom="still broken"), _sql(
            "SELECT id FROM defects WHERE feature_id = :f AND status ="
            " 'open'", f=fid)[0][0])[1],
        "session": lambda: _sql(
            "UPDATE sessions SET status = 'active' WHERE trace_id = :t",
            t=declared) or declared,
        "task": lambda: native_task(title="pending", status="queued",
                                    feature_id=fid),
        "run": lambda: task_run_row(task, attempt=2, status="running",
                                    ended_at=None),
        "schedule": lambda: _sql(
            "INSERT INTO agent_task_schedules (task_id, kind, run_at, tz,"
            " enabled) VALUES (:t, 'at', '2030-01-01T00:00:00Z', 'UTC', 1)",
            t=task) or task,
        "dependency": lambda: _depend_on(native_task, feature_row, task),
    }[blocker]()

    category = {"feature": "stage_blocker", "run": "blockers",
                "dependency": "blockers"}.get(blocker, "cascadable")

    dry = runner.invoke(app, ["feature", "archive", str(fid), "--dry-run",
                              "--json"])
    assert dry.exit_code == 0, dry.output
    preview = json.loads(dry.output)
    assert (blocker, str(expected)) in _named(preview)[category]
    api_preview = flask_client.get(
        f"/api/features/{fid}/archive-preview").get_json()
    assert api_preview == preview

    resp = flask_client.post(f"/api/features/{fid}/archive", headers=EDITOR)
    assert resp.status_code == 409
    assert (blocker, str(expected)) in _named(
        resp.get_json()["preview"])[category]
    assert _archived_at(fid) is None
    assert flask_client.post("/api/features/999999/archive",
                             headers=EDITOR).status_code == 404


def _named(preview: dict) -> dict[str, set]:
    """Each preview category as a set of `(kind, id)`."""
    stage = preview["stage_blocker"]
    return {"stage_blocker": {(stage["kind"], stage["id"])} if stage else set(),
            **{key: {(b["kind"], b["id"]) for b in preview[key]}
               for key in ("blockers", "cascadable")}}


def _depend_on(native_task, feature_row, task: int) -> int:
    other = feature_row("still live").id
    down = native_task(title="waits", status="idea", feature_id=other)
    _sql("INSERT INTO agent_task_deps (task_id, depends_on_id, kind)"
         " VALUES (:d, :u, 'requires')", d=down, u=task)
    return down


def _paused(patch, module, name):
    """Wrap `module.name` so the first call blocks inside its transaction
    until released. Returns `(reached, release)` events."""
    reached, release = threading.Event(), threading.Event()
    original = getattr(module, name)

    def waiting(*args, **kwargs):
        reached.set()
        assert release.wait(10)
        return original(*args, **kwargs)
    patch.setattr(module, name, waiting)
    return reached, release


def test_feature_archive_concurrent_write(tmp_db, shipped):
    from lib.tasks import runs

    # Archive first: it holds the lock while checking, the attribution queues
    # behind it and is then refused.
    fid, task, declared, _ = shipped("first")
    patch = pytest.MonkeyPatch()
    reached, release = _paused(patch, archive, "_preview")
    outcome: dict = {}
    archiver = threading.Thread(target=lambda: outcome.setdefault(
        "archive", archive.archive(fid)))
    archiver.start()
    assert reached.wait(10)

    def attach():
        try:
            attribution.attribute(fid, declared, attributing_trace=declared,
                                  primary=True)
            outcome["attribute"] = "ok"
        except archive.FeatureArchived:
            outcome["attribute"] = "refused"
    writer = threading.Thread(target=attach)
    writer.start()
    writer.join(0.3)
    assert writer.is_alive(), "the guarded write must wait for the archive"
    release.set()
    archiver.join(10)
    writer.join(10)
    assert outcome == {"archive": outcome["archive"], "attribute": "refused"}
    assert outcome["archive"]["state"] == "archived"
    patch.undo()

    # Task start first: it holds the lock, the archive queues and then sees
    # the new attempt as a blocker. Exactly one of the two takes effect.
    fid2, task2, _, _ = shipped("second")
    reached, release = _paused(patch, runs, "_next_attempt")
    starter = threading.Thread(target=lambda: outcome.setdefault(
        "run", runs.open_attempt(task2)))
    starter.start()
    assert reached.wait(10)

    def try_archive():
        try:
            archive.archive(fid2)
            outcome["archive2"] = "archived"
        except archive.ArchiveBlocked as exc:
            outcome["archive2"] = exc.preview.blockers
    archiver = threading.Thread(target=try_archive)
    archiver.start()
    archiver.join(0.3)
    assert archiver.is_alive(), "the archive must wait for the open attempt"
    release.set()
    starter.join(10)
    archiver.join(10)
    assert outcome["run"]["status"] == "starting"
    assert ("run", str(outcome["run"]["id"])) in {
        (b["kind"], b["id"]) for b in outcome["archive2"]}
    assert _archived_at(fid2) is None
    patch.undo()


def test_feature_archive_shared_session(flask_client, shipped, session_row,
                                        run_alias, task_run_row):
    f1, _, conversation, _ = shipped("one")
    f2, task2, _, _ = shipped("two")
    # The same conversation reaches f2 through a run whose own trace is an
    # alias of it — one session, two owners, two provenances.
    run_alias("sdk-alias-run", conversation)
    task_run_row(task2, trace_id="sdk-alias-run", attempt=2, status="done")
    owners = {row.feature_id
              for row in attribution.attributions_for_session(conversation)}
    assert owners == {f1, f2}

    def listed(mode):
        return _listed_sessions(flask_client, archive=mode)

    archive.archive(f1)
    assert listed("hide").count(conversation) == 1
    archive.archive(f2)
    assert conversation not in listed("hide")
    assert listed("only").count(conversation) == 1
    archive.unarchive(f1)
    assert listed("hide").count(conversation) == 1
    assert "sdk-alias-run" not in listed("show")

    body = flask_client.get(f"/api/sessions/{conversation}/features").get_json()
    assert body["archive_state"] == "live"
    assert {(f["feature_id"], f["archived"]) for f in body["features"]} == {
        (f1, False), (f2, True)}


def _seed_mixed(shipped, native_task) -> tuple[list[int], list[int]]:
    """Three live and three archived features, every session ended at one
    shared `last_seen` and filed under one repo, plus an unfeatured task."""
    from lib.orm.models import Repo
    with SessionLocal() as session:
        session.add(Repo(name="repo-a", path="/tmp/repo-a"))
        session.commit()
    repo_id = _sql("SELECT id FROM repos WHERE name = 'repo-a'")[0][0]
    live_ids = [shipped(f"live {n}")[0] for n in range(3)]
    archived_ids = [shipped(f"gone {n}")[0] for n in range(3)]
    native_task(title="backlog idea")
    for (trace,) in _sql("SELECT trace_id FROM sessions"):
        _end(trace, "2026-09-02 09:00:00")
        _sql("INSERT INTO session_repos (trace_id, repo_id) VALUES (:t, :r)",
             t=trace, r=repo_id)
    for fid in archived_ids:
        archive.archive(fid)
    return live_ids, archived_ids


def _check_session_pages(client, extra: dict, archived_traces: set) -> None:
    pages = {mode: _listed_sessions(client, archive=mode, **extra)
             for mode in archive.ARCHIVE_FILTERS}
    assert all(len(rows) == len(set(rows)) for rows in pages.values())
    assert set(pages["hide"]).isdisjoint(archived_traces)
    assert set(pages["only"]) <= archived_traces
    assert set(pages["hide"]) | set(pages["only"]) == set(pages["show"])
    head = client.get("/api/sessions", query_string={
        "archive": "hide", **extra}).get_json()
    assert head["total_count"] == len(pages["hide"])
    assert head["archived_hidden_count"] == len(pages["only"])
    assert sum(head["status_counts"].values()) == len(pages["hide"])
    assert head["repo_counts"].get("repo-a", 0) == len(pages["hide"])


def _counts(client, path: str) -> tuple:
    body = client.get(path).get_json()
    return (body["pagination"]["total"], body["population"],
            body["extras"].get("archived_hidden_count"))


def test_feature_archive_list_facets(flask_client, shipped, native_task):
    live_ids, archived_ids = _seed_mixed(shipped, native_task)

    archived_traces = {r[0] for r in _sql(archive.archived_traces_sql())}
    assert len(archived_traces) == 6
    for extra in ({}, {"repo": "repo-a"}, {"status": "ended"},
                  {"q": "gone"}):
        _check_session_pages(flask_client, extra, archived_traces)
    assert set(_listed_sessions(flask_client)) == set(
        _listed_sessions(flask_client, archive="hide"))

    feats = flask_client.get("/api/features").get_json()
    assert {row["id"] for row in feats["items"]} == set(live_ids)
    assert _counts(flask_client, "/api/features") == (3, 3, 3)
    assert feats["extras"]["stage_counts"]["all"] == 3
    only = flask_client.get("/api/features?archive=only").get_json()
    assert {row["id"] for row in only["items"]} == set(archived_ids)
    assert {row["archive_state"] for row in only["items"]} == {"archived"}

    tasks = flask_client.get("/api/tasks").get_json()
    assert not {t["feature_id"] for t in tasks["items"]} & set(archived_ids)
    assert _counts(flask_client, "/api/tasks") == (4, 4, 3)
    assert _counts(flask_client, "/api/tasks?archive=show")[:2] == (7, 7)
    assert _counts(flask_client,
                   f"/api/tasks?feature_id={archived_ids[0]}")[0] == 1

    assert _counts(flask_client, "/api/defects") == (3, 3, 3)
    assert _counts(flask_client, "/api/defects?archive=only")[:2] == (3, 3)
    assert _counts(flask_client,
                   f"/api/defects?feature_id={archived_ids[0]}")[0] == 1

    counts = flask_client.get("/api/pipeline/counts").get_json()["counts"]
    assert (counts["features"], counts["tasks"], counts["defects"]) == (3, 4, 3)

    for path in ("/api/sessions", "/api/features", "/api/tasks",
                 "/api/defects"):
        assert flask_client.get(f"{path}?archive=maybe").status_code == 400


def test_feature_archive_read_write_boundary(flask_client, shipped,
                                             feature_row):
    fid, task, declared, run = shipped("frozen")
    defect_id = _sql("SELECT id FROM defects WHERE feature_id = :f",
                     f=fid)[0][0]
    other = feature_row("still live").id
    attribution.attribute(other, declared, attributing_trace=None)
    archive.archive(fid)

    ledger = flask_client.get(f"/api/features/{fid}")
    assert ledger.status_code == 200
    assert ledger.get_json()["archive_state"] == "archived"
    assert flask_client.get(f"/api/tasks/{task}").status_code == 200
    assert flask_client.get(f"/api/defects/{defect_id}").status_code == 200
    assert flask_client.get(f"/api/sessions/{run}/map").status_code == 200
    assert flask_client.get(
        f"/api/sessions?trace_id={run}").get_json()["items"][0][
            "trace_id"] == run

    refusals = [
        flask_client.patch(f"/api/features/{fid}", json={"title": "renamed"},
                           headers=EDITOR),
        flask_client.post(f"/api/features/{fid}/reopen", headers=EDITOR),
        flask_client.post(f"/api/defects/{defect_id}/reopen", headers=EDITOR),
        flask_client.patch(f"/api/tasks/{task}", json={"title": "x"},
                           headers=EDITOR),
        flask_client.post(f"/api/features/{fid}/attribute",
                          json={"trace_id": run}, headers=EDITOR),
    ]
    assert [r.status_code for r in refusals] == [409] * len(refusals), [
        r.get_json() for r in refusals]
    from lib.tasks import runs
    with pytest.raises(archive.FeatureArchived):
        runs.open_attempt(task)
    assert archive.archived_session_owner(run) == fid
    assert archive.archived_session_owner(declared) is None
    with pytest.raises(archive.FeatureArchived):
        archive.refuse_archived_session(run)
    with pytest.raises(archive.FeatureArchived):
        runs.arm(task, params={}, autorun=0)

    # The shared session's live owner keeps working through it.
    ok = flask_client.post(f"/api/features/{other}/attribute",
                           json={"trace_id": declared, "primary": True},
                           headers=EDITOR)
    assert ok.status_code in (200, 201), ok.get_json()
    assert _sql("SELECT title FROM features WHERE id = :f",
                f=fid)[0][0] == "frozen"


def test_feature_archive_late_ingest(flask_client, shipped):
    from lib.features import ledger as ledger_module
    from lib.trace.trace_service import ingest_session_spans

    fid, task, declared, run = shipped("late")
    stats_before = ledger_module.build(fid).to_dict()
    first = archive.archive(fid)
    assert archive.archive(fid) == first
    assert ledger_module.build(fid).to_dict() == stats_before

    span = {"trace_id": declared, "span_id": "late-1", "parent_id": None,
            "name": "prompt", "kind": "internal",
            "start_time": "2026-09-01T10:05:00", "end_time": None,
            "duration_ms": 0, "status_code": "OK", "status_message": None}
    assert ingest_session_spans([(span, {"text": "late"})]) == (1, 0)
    assert ingest_session_spans([(span, {"text": "late"})]) == (0, 1)
    usage = [{"trace_id": declared, "turn_uuid": "late-turn", "turn_index": 0,
              "timestamp": "2026-09-01T10:05:00Z", "model": "claude-x",
              "input_tokens": 10, "output_tokens": 5, "cache_read_tokens": 0,
              "cache_creation_tokens": 0, "context_used_tokens": 10}]
    for _ in range(2):
        assert flask_client.post("/api/turn-usage",
                                 json=usage).status_code == 200
    assert _sql("SELECT COUNT(*) FROM turn_usage WHERE trace_id = :t",
                t=declared)[0][0] == 1
    assert _archived_at(fid) == first["archived_at"]

    events_before = _sql("SELECT COUNT(*) FROM feature_events")[0][0]
    stats_archived = ledger_module.build(fid).to_dict()
    assert archive.unarchive(fid)["state"] == "live"
    assert archive.unarchive(fid)["state"] == "live"
    assert ledger_module.build(fid).to_dict() == stats_archived
    assert _sql("SELECT COUNT(*) FROM feature_events")[0][0] == events_before


def test_feature_archive_prune_protection(flask_client, shipped):
    from lib.trace.prune import prune_trace_data
    from lib.trace.trace_service import ingest_session_spans

    fid, task, declared, run = shipped("kept")
    _sql("UPDATE sessions SET started_at = '2020-01-01 00:00:00'")
    ingest_session_spans([({
        "trace_id": declared, "span_id": "old-1", "parent_id": None,
        "name": "prompt", "kind": "internal",
        "start_time": "2020-01-01T00:00:00", "end_time": None,
        "duration_ms": 0, "status_code": "OK", "status_message": None,
    }, {"text": "old"})])
    archive.archive(fid)

    dry = prune_trace_data(days=30, drop_sessions=True, dry_run=True)
    assert declared in dry["blocked"]
    with pytest.raises(archive.ProtectedByArchive) as refused:
        prune_trace_data(days=30, drop_sessions=True, dry_run=False)
    assert declared in refused.value.trace_ids
    assert _sql("SELECT COUNT(*) FROM session_spans WHERE trace_id = :t",
                t=declared)[0][0] == 1
    assert _sql("SELECT COUNT(*) FROM sessions WHERE trace_id = :t",
                t=declared)[0][0] == 1
    assert _sql("SELECT COUNT(*) FROM session_features WHERE trace_id = :t",
                t=declared)[0][0] == 1

    single = flask_client.delete(f"/api/sessions/{declared}")
    assert single.status_code == 409
    assert {"kind": "session", "id": declared} in single.get_json()["blockers"]
    batch = flask_client.post("/api/sessions/batch-delete",
                              json={"trace_ids": [run]})
    assert batch.status_code == 409
    task_delete = flask_client.delete(f"/api/tasks/{task}", headers=EDITOR)
    assert task_delete.status_code == 409
    assert _sql("SELECT COUNT(*) FROM sessions")[0][0] == 2

    archive.unarchive(fid)
    assert flask_client.delete(f"/api/sessions/{declared}").status_code == 200


def test_feature_archive_prune_cli_refuses_cleanly(tmp_db, shipped):
    fid, _, declared, _ = shipped("cli")
    _sql("UPDATE sessions SET started_at = '2020-01-01 00:00:00'")
    archive.archive(fid)
    out = runner.invoke(app, ["trace", "prune", "--days", "30",
                              "--drop-sessions", "--yes"])
    assert out.exit_code == 1, out.output
    assert out.exception is None or isinstance(out.exception, SystemExit)
    assert _sql("SELECT COUNT(*) FROM sessions")[0][0] == 2


def test_session_clause_with_no_archived_ids_adds_nothing():
    from sqlalchemy import literal_column, select
    col = literal_column("trace_id")
    assert archive.session_clause(col, archive.HIDE, []) is None
    assert archive.session_clause(col, archive.SHOW, ["t1"]) is None
    sql = str(select(col).where(
        archive.session_clause(col, archive.ONLY, [])).compile(
            compile_kwargs={"literal_binds": True}))
    assert "owners" not in sql
    bound = str(archive.session_clause(col, archive.HIDE, ["t1"]))
    assert "json_each" in bound and "owners" not in bound


# ── F200 S1: the abandon path and `--cascade` ─────────────────


def _cascade(client, fid: int):
    return client.post(f"/api/features/{fid}/archive", headers=EDITOR,
                       json={"cascade": True})


def _abandoned(feature_row, title: str = "given up") -> int:
    from lib.features import store
    fid = feature_row(title, stage="restarted").id
    store.abandon(fid)
    return fid


def test_feature_archive_from_abandoned(flask_client, feature_row,
                                        native_task, defect_row):
    fid = feature_row("half done", stage="restarted").id
    task = native_task(title="never started", status="idea", feature_id=fid)
    defect_row(fid, symptom="still broken")
    defect = _sql("SELECT id FROM defects WHERE feature_id = :f", f=fid)[0][0]

    before = _named(archive.preview(fid).to_dict())
    assert before["stage_blocker"] == {("feature", str(fid))}

    abandon = runner.invoke(app, ["feature", "abandon", str(fid)])
    assert abandon.exit_code == 0, abandon.output
    dry = runner.invoke(app, ["feature", "archive", str(fid), "--dry-run",
                              "--json"])
    assert dry.exit_code == 0, dry.output
    named = _named(json.loads(dry.output))
    assert named == {"stage_blocker": set(), "blockers": set(),
                     "cascadable": {("task", str(task)),
                                    ("defect", str(defect))}}
    assert _archived_at(fid) is None

    # Without --cascade the cascadable items still refuse, and nothing moves.
    plain = runner.invoke(app, ["feature", "archive", str(fid)])
    assert plain.exit_code == 1
    assert "--cascade settles task" in plain.output
    assert _archived_at(fid) is None
    assert _sql("SELECT status FROM agent_tasks WHERE id = :t",
                t=task)[0][0] == "idea"


def test_feature_archive_cascade_commits_atomically(
        flask_client, feature_row, native_task, defect_row, session_row,
        monkeypatch):
    fid = _abandoned(feature_row)
    task = native_task(title="idle", status="idea", feature_id=fid)
    _sql("INSERT INTO agent_task_schedules (task_id, kind, run_at, tz,"
         " enabled) VALUES (:t, 'at', '2030-01-01T00:00:00Z', 'UTC', 1)",
         t=task)
    defect_row(fid, symptom="never fixed")
    defect = _sql("SELECT id FROM defects WHERE feature_id = :f", f=fid)[0][0]
    session_row("orphan-session", title="crashed")
    _sql("UPDATE sessions SET status = NULL, ended_at = NULL"
         " WHERE trace_id = 'orphan-session'")
    attribution.attribute(fid, "orphan-session",
                          attributing_trace="orphan-session")
    events: list = []

    class _Recorder:
        def write(self, event, **kw):
            events.append((event, kw))

        def read(self, event, **kw):
            pass
    monkeypatch.setattr(archive, "log", _Recorder())

    resp = _cascade(flask_client, fid)
    assert resp.status_code == 200, resp.get_json()
    body = resp.get_json()
    assert body["state"] == "archived"
    assert body["cascaded"] == {"tasks": 1, "schedules": 1, "defects": 1,
                                "sessions": 1}
    assert _sql("SELECT status FROM agent_tasks WHERE id = :t",
                t=task)[0][0] == "archived"
    assert _sql("SELECT enabled FROM agent_task_schedules WHERE task_id = :t",
                t=task)[0][0] == 0
    assert tuple(_sql(
        "SELECT status, triage_state, triage_reason, closed_at IS NOT NULL"
        " FROM defects WHERE id = :d", d=defect)[0]) == (
        "closed", "declined", f"archived with feature #{fid}", 1)
    assert tuple(_sql(
        "SELECT status, ended_reason, ended_at IS NOT NULL FROM sessions"
        " WHERE trace_id = 'orphan-session'")[0]) == ("ended", "manual", 1)
    assert _archived_at(fid) is not None
    assert ("feature_archive_cascaded",
            {"feature_id": fid, **body["cascaded"]}) in events

    # A failure after the cascade writes but before commit leaves nothing.
    fid2 = _abandoned(feature_row, "second")
    task2 = native_task(title="idle 2", status="queued", feature_id=fid2)
    settle = archive._settle

    def settle_then_fail(session, *args):
        settle(session, *args)
        assert session.execute(text(
            "SELECT status FROM agent_tasks WHERE id = :t"
        ).bindparams(t=task2)).scalar() == "archived"
        raise RuntimeError("injected")
    with pytest.MonkeyPatch.context() as scoped:
        scoped.setattr(archive, "_settle", settle_then_fail)
        with pytest.raises(RuntimeError, match="injected"):
            archive.archive(fid2, cascade=True)
    assert _archived_at(fid2) is None
    assert _sql("SELECT status FROM agent_tasks WHERE id = :t",
                t=task2)[0][0] == "queued"

    # Idempotent: a second cascade on an archived feature settles nothing.
    again = _cascade(flask_client, fid).get_json()
    assert again["archived_at"] == body["archived_at"]
    assert set(again["cascaded"].values()) == {0}


def test_feature_archive_cascade_refuses_whole(flask_client, feature_row,
                                               native_task, defect_row,
                                               task_run_row):
    fid = _abandoned(feature_row)
    task = native_task(title="busy", status="idea", feature_id=fid)
    run = task_run_row(task, status="running", ended_at=None)
    run_id = run if isinstance(run, int) else run.id
    defect_row(fid, symptom="open bug")
    snapshot = _snapshot()

    resp = _cascade(flask_client, fid)
    assert resp.status_code == 409
    named = _named(resp.get_json()["preview"])
    assert ("run", str(run_id)) in named["blockers"]
    assert ("defect", _sql("SELECT id FROM defects WHERE feature_id = :f",
                           f=fid)[0][0].__str__()) in named["cascadable"]
    assert _sql("SELECT status FROM defects WHERE feature_id = :f",
                f=fid)[0][0] == "open"
    assert _archived_at(fid) is None
    assert _snapshot() == snapshot

    cli = runner.invoke(app, ["feature", "archive", str(fid), "--cascade"])
    assert cli.exit_code == 1
    assert f"blocked by run {run_id}" in cli.output
    assert _snapshot() == snapshot


def test_feature_archive_cascade_spares_shared(flask_client, feature_row,
                                               native_task, session_row):
    a = _abandoned(feature_row, "A")
    b = feature_row("B still live", stage="restarted").id
    up = native_task(title="A's task", status="idea", feature_id=a)
    down = native_task(title="B waits", status="armed", feature_id=b)
    _sql("INSERT INTO agent_task_deps (task_id, depends_on_id, kind)"
         " VALUES (:d, :u, 'requires')", d=down, u=up)
    session_row("shared-live", title="both")
    _sql("UPDATE sessions SET status = 'active' WHERE trace_id = 'shared-live'")
    for fid in (a, b):
        attribution.attribute(fid, "shared-live",
                              attributing_trace="shared-live")

    preview = archive.preview(a).to_dict()
    named = _named(preview)
    assert ("dependency", str(down)) in named["blockers"]
    assert not any(kind == "session" for kind, _ in
                   named["blockers"] | named["cascadable"])
    assert preview["shared_sessions"] == 1

    resp = _cascade(flask_client, a)
    assert resp.status_code == 409
    assert ("dependency", str(down)) in _named(
        resp.get_json()["preview"])["blockers"]
    assert _sql("SELECT status FROM sessions WHERE trace_id = 'shared-live'"
                )[0][0] == "active"
    assert _sql("SELECT status FROM agent_tasks WHERE id = :t",
                t=up)[0][0] == "idea"
    assert _archived_at(a) is None

    # With the edge gone, the cascade archives A and still leaves the
    # session B shares exactly as it was.
    _sql("DELETE FROM agent_task_deps WHERE task_id = :d", d=down)
    resp = _cascade(flask_client, a)
    assert resp.status_code == 200, resp.get_json()
    assert resp.get_json()["cascaded"]["sessions"] == 0
    assert _sql("SELECT status FROM sessions WHERE trace_id = 'shared-live'"
                )[0][0] == "active"


def test_feature_unarchive_keeps_cascade(flask_client, feature_row,
                                         native_task, defect_row, session_row):
    fid = _abandoned(feature_row)
    task = native_task(title="idle", status="armed", feature_id=fid)
    defect_row(fid, symptom="dropped")
    session_row("solo", title="solo")
    _sql("UPDATE sessions SET status = 'active' WHERE trace_id = 'solo'")
    attribution.attribute(fid, "solo", attributing_trace="solo")
    cli = runner.invoke(app, ["feature", "archive", str(fid), "--cascade"])
    assert cli.exit_code == 0, cli.output
    assert "cascaded:" in cli.output

    out = runner.invoke(app, ["feature", "unarchive", str(fid), "--json"])
    assert out.exit_code == 0, out.output
    assert json.loads(out.output)["state"] == "live"
    assert _archived_at(fid) is None
    assert _sql("SELECT status FROM defects WHERE feature_id = :f",
                f=fid)[0][0] == "closed"
    assert _sql("SELECT status FROM agent_tasks WHERE id = :t",
                t=task)[0][0] == "archived"
    assert _sql("SELECT status FROM sessions WHERE trace_id = 'solo'"
                )[0][0] == "ended"
