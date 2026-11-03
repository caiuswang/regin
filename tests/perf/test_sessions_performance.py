"""F198 S1 — the sessions read-path fix keeps its semantics and its evidence.

Timing is not measured here: the p95 gate is a dedicated run on a quiet
machine (`python -m tests.perf.sessions_bench run`), and this test checks the
committed result of that run against the spec's thresholds. Everything else
is semantic and runs on the small fixed-seed dataset: the same responses with
and without the new index, keyset traversal with no duplicate and no gap
across tied `last_seen`, runner aliases folded, a late span visible on the
next read, and the page query streaming off the index instead of sorting.
"""

from __future__ import annotations

import json
import shutil
import sqlite3
from pathlib import Path

import pytest

import lib.orm.engine as engine
from tests.perf import sessions_bench as bench
from tests.perf import sessions_dataset as dataset

RESULTS = Path(__file__).parent / "results"
FILTERS = ("", "&status=ended", "&repo=atlas", "&tag=bench-a", "&q=migrate")


@pytest.fixture(scope="module")
def small_dataset(tmp_path_factory):
    return dataset.ensure(tmp_path_factory.mktemp("bench"), dataset.SMALL,
                          engine.load_schema_sql())


def _use(db: Path, src: Path):
    from lib.trace.trace_service import projection_cache
    engine.dispose_engine()
    for suffix in ("-wal", "-shm"):
        Path(str(db) + suffix).unlink(missing_ok=True)
    shutil.copyfile(src, db)
    projection_cache.clear()


def _as_original_schema(db: Path):
    conn = sqlite3.connect(str(db))
    conn.execute("DROP INDEX idx_sessions_last_seen_trace")
    conn.execute("CREATE INDEX idx_sessions_last_seen ON sessions(last_seen DESC)")
    conn.commit()
    conn.close()


UNFILTERED = "/api/sessions?size=50&kind=all"


def _walk(client, extra="", base=bench.LIST):
    rows, cursor, first = [], None, None
    while True:
        url = base + extra + (f"&cursor={cursor}" if cursor else "")
        body = client.get(url).get_json()
        first = first or body
        rows += [r["trace_id"] for r in body["sessions"]]
        cursor = body["pagination"]["next_cursor"]
        if not cursor:
            return rows, first


def _responses(client, meta):
    ctx = bench._context(client, Path(engine.DB_PATH), meta)
    out = {}
    for sc in bench.HOT_SCENARIOS:
        if sc.before:
            continue
        out[sc.name] = bench.normalized(client.get(sc.url(ctx)).get_json())
    out["walks"] = {f: _walk(client, f)[0] for f in FILTERS}
    return out


def _page_plan(client):
    captured = []
    from sqlalchemy import event
    from lib.orm.engine import get_engine

    def grab(conn, cur, stmt, params, ctx, many):
        if "ORDER BY sessions.last_seen DESC" in stmt:
            captured.append((stmt, params))
    event.listen(get_engine(), "before_cursor_execute", grab)
    try:
        client.get(bench.LIST)
    finally:
        event.remove(get_engine(), "before_cursor_execute", grab)
    stmt, params = captured[0]
    conn = sqlite3.connect(engine.DB_PATH)
    try:
        # Top-level steps only: a correlated subquery's own ORDER BY sorts its
        # handful of rows and says nothing about the outer page.
        return [r[3] for r in conn.execute("EXPLAIN QUERY PLAN " + stmt, params)
                if r[1] == 0]
    finally:
        conn.close()


def _late_span(meta):
    conn = sqlite3.connect(engine.DB_PATH)
    try:
        conn.execute(
            "INSERT INTO session_spans (trace_id, span_id, parent_id, name,"
            " kind, start_time, end_time, attributes, created_at, source)"
            " VALUES (?, 'late-00001', NULL, 'prompt', 'internal',"
            " '2027-01-01T00:00:00.000', '2027-01-01T00:00:01.000',"
            " '{\"text\": \"late\"}', '2027-01-01T00:00:00.000', 'transcript')",
            (meta["big"],))
        conn.commit()
    finally:
        conn.close()


def _assert_traversal(client, meta):
    rows, first = _walk(client, base=UNFILTERED)
    assert len(rows) == len(set(rows)) == first["total_count"]
    listed = set(rows)
    assert {t for pair in meta["tie_groups"] for t in pair} <= listed
    assert not {runner for runner, _ in meta["aliases"]} & listed


def _assert_late_span_served(client, meta):
    detail = f"/api/sessions/{meta['big']}/map?shallow=1&limit=50"
    before = client.get(detail).get_json()
    _late_span(meta)
    after = client.get(detail).get_json()
    assert after["span_count_total"] == before["span_count_total"] + 1
    assert "late-00001" in {s["span_id"] for s in after["spans"]}


def _assert_recorded_gate():
    evidence = {name: json.loads((RESULTS / f"sessions_{name}.json").read_text())
                for name in ("baseline", "after")}
    verdict = bench.compare(evidence["baseline"], evidence["after"])
    assert verdict["slowest_ok"], verdict["slowest"]
    assert not verdict["regressions"], verdict["regressions"]
    full = dataset.DatasetSpec().__dict__
    assert all(e["runs"] >= 30 and e["environment"]["dataset"] == full
               for e in evidence.values())


def test_sessions_performance_regression(tmp_db, flask_client, small_dataset):
    src, meta = small_dataset
    db = Path(tmp_db)

    _use(db, src)
    _as_original_schema(db)
    original = _responses(flask_client, meta)
    _use(db, src)
    assert _responses(flask_client, meta) == original

    _assert_traversal(flask_client, meta)
    plan = _page_plan(flask_client)
    assert any("idx_sessions_last_seen_trace" in step for step in plan)
    assert "USE TEMP B-TREE FOR ORDER BY" not in plan
    _assert_late_span_served(flask_client, meta)
    _assert_recorded_gate()


def _assert_archive_share(name, archived, full):
    if not name.endswith("archived90"):
        assert archived is None, name
        return
    assert archived["fraction"] == 0.9
    assert archived["archived_features"] == round(0.9 * full["features"])
    assert archived["hidden_sessions"] > 0


def test_sessions_rerun_evidence_recorded():
    """S3's re-run: the all-live and 90%-archived runs, server and browser,
    each on the full fixed dataset and the spec's sample count."""
    full = dataset.DatasetSpec().__dict__
    runs = {name: json.loads((RESULTS / f"sessions_s3_{name}.json").read_text())
            for name in ("live", "archived90", "browser_live", "browser_archived90")}
    for name, evidence in runs.items():
        assert evidence["runs"] >= 30, name
        assert evidence["environment"]["dataset"] == full, name
        _assert_archive_share(name, evidence["environment"].get("archive"), full)
    assert set(runs["live"]["scenarios"]) == {s.name for s in bench.HOT_SCENARIOS}
    assert len(bench.benefit(runs["live"], runs["archived90"])) == 2 * len(bench.HOT_SCENARIOS)
    assert set(runs["browser_live"]["scenarios"]) == {
        "list_first_readable", "detail_first_readable", "detail_expand"}


#: F200's gate on cold archiving: the file shrinks by at least this share of
#: the dry-run estimate once VACUUMed, and no hot scenario's p95 regresses
#: more than `bench.MAX_REGRESSION` against the all-live run of the same build.
MIN_SHRINK_OF_ESTIMATE = 0.80
#: Above this 1-min load average a p95 over 30 samples swung ±60% between
#: identical runs (F200 S3), so the timing comparison says nothing.
QUIET_LOAD = 2.0


def _f200_runs() -> dict:
    return {name: json.loads((RESULTS / f"sessions_f200_{name}.json").read_text())
            for name in ("live", "cold90")}


def _assert_shrink(cold: dict) -> None:
    shrink = cold["db_bytes_before"] - cold["db_bytes_after"]
    assert cold["estimated_bytes"], cold
    assert shrink >= MIN_SHRINK_OF_ESTIMATE * cold["estimated_bytes"], cold


def _assert_same_build(runs: dict) -> None:
    full = dataset.DatasetSpec().__dict__
    for name, evidence in runs.items():
        assert evidence["runs"] >= 30, name
        assert evidence["environment"]["dataset"] == full, name
    assert runs["live"]["environment"]["git"] == runs["cold90"]["environment"]["git"]


def _assert_cold_map_cheap(scenarios: dict) -> None:
    for mode in ("cold", "warm"):
        assert (scenarios["detail_cold"][mode]["wall"]["p95"]
                <= scenarios["list_first"][mode]["wall"]["p95"]), mode


def test_archive_cold_benefit():
    """The committed cold-archive run: 90% of the sessions selected for a
    real sweep + VACUUM, against an all-live run of the same build."""
    runs = _f200_runs()
    _assert_same_build(runs)
    cold = runs["cold90"]["environment"]["cold"]
    assert cold["fraction"] == 0.9 and cold["cold_sessions"] > 0
    _assert_shrink(cold)
    rows = bench.benefit(runs["live"], runs["cold90"])
    assert len(rows) == 2 * len(bench.HOT_SCENARIOS)
    _assert_cold_map_cheap(runs["cold90"]["scenarios"])
    loads = {n: r["environment"]["load_avg"][0] for n, r in runs.items()}
    if max(loads.values()) > QUIET_LOAD:
        pytest.skip(f"p95 regression gate not evaluable: runs recorded under"
                    f" 1-min load {loads}; re-run both on a quiet machine")
    regressed = [r for r in rows if r["p95_change"] > bench.MAX_REGRESSION]
    assert not regressed, regressed
