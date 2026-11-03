"""Sessions read-path benchmark: fixed scenarios, cold/warm, per-layer time.

    python -m tests.perf.sessions_bench run --out after.json [--runs 30]
    python -m tests.perf.sessions_bench compare baseline.json after.json
    python -m tests.perf.sessions_bench run --archive-fraction 0.9 --out archived.json
    python -m tests.perf.sessions_bench benefit live.json archived.json
    python -m tests.perf.sessions_bench run --cold-fraction 0.9 --out cold.json

`run` builds (or reuses) the fixed-seed dataset, copies it to a scratch file
— the late-event scenario writes — and drives each scenario through the real
Flask app. Cold = the app's projection cache cleared and the engine's pooled
connections disposed before every request (SQLite's per-connection page cache
goes with them); warm = one untimed priming request, then the same request
repeated. Each request records wall time, SQL time (execute + fetch across
both the SQLModel engine and the raw `get_connection()` reads), projection
time (`trace_service` merge entry points, their SQL included), JSON
serialization time and response bytes.

`--archive-fraction` marks that share of the dataset's features archived on
the scratch copy before measuring, so `benefit` can report what archiving
alone buys the default (`archive=hide`) list against an all-live run of the
same build. The synthetic features carry no lifecycle, so the mark is written
directly rather than through the eligibility rules — eligibility decides
*whether* a feature may archive, not what the archived rows cost to read.

`--cold-fraction` instead selects the oldest share of the dataset's sessions
(the 10k-span session the detail scenarios read stays hot) and runs the real
`regin archive sweep` over them by explicit `--trace` scope, then VACUUMs.
Sweep eligibility decides what actually goes cold — the dataset's live-owned,
active and test sessions are held — so the run records the selected, cold
and held counts beside the dry-run byte estimate and the file size before and
after. A cold run adds `detail_cold`: the map of a cold session, which must
answer 409.

Timing numbers are a dedicated acceptance run on a quiet machine, not part of
the ordinary suite; `test_sessions_performance_regression` only checks the
recorded evidence and the semantics.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import sqlite3
import statistics
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from tests.perf import sessions_dataset as dataset

DEFAULT_CACHE = Path(os.environ.get("REGIN_BENCH_CACHE", "/tmp/regin-bench"))
LIST = "/api/sessions?size=50&workflow=hide&empty=hide"
VOLATILE_KEYS = ("server_now", "server_now_utc")


class _Clock:
    sql = 0.0
    projection = 0.0
    serialize = 0.0

    @classmethod
    def reset(cls):
        cls.sql = cls.projection = cls.serialize = 0.0


def _timed(fn, slot):
    def wrapper(*a, **k):
        t = time.perf_counter()
        try:
            return fn(*a, **k)
        finally:
            setattr(_Clock, slot, getattr(_Clock, slot)
                    + time.perf_counter() - t)
    return wrapper


class _TimedCursor(sqlite3.Cursor):
    execute = _timed(sqlite3.Cursor.execute, "sql")
    executemany = _timed(sqlite3.Cursor.executemany, "sql")
    fetchone = _timed(sqlite3.Cursor.fetchone, "sql")
    fetchmany = _timed(sqlite3.Cursor.fetchmany, "sql")
    fetchall = _timed(sqlite3.Cursor.fetchall, "sql")
    __next__ = _timed(sqlite3.Cursor.__next__, "sql")


class _TimedConnection(sqlite3.Connection):
    def cursor(self, factory=_TimedCursor):
        return super().cursor(factory)

    def execute(self, *a):
        return self.cursor().execute(*a)

    def executemany(self, *a):
        return self.cursor().executemany(*a)


def _install_probes(app):
    import sqlite3.dbapi2 as dbapi2
    real_connect = sqlite3.connect

    def connect(*a, **k):
        k.setdefault("factory", _TimedConnection)
        return real_connect(*a, **k)
    # SQLAlchemy's pysqlite dialect connects through `sqlite3.dbapi2`, the raw
    # reads through `sqlite3`: both names must be wrapped.
    sqlite3.connect = dbapi2.connect = connect
    from lib.trace import trace_service
    for name in ("fetch_session_paginated", "fetch_session_projection"):
        setattr(trace_service, name,
                _timed(getattr(trace_service, name), "projection"))
    app.json.dumps = _timed(app.json.dumps, "serialize")
    import lib.trace.live_rescan as live_rescan
    # A transcript rescan reads files that do not exist for synthetic ids and
    # runs on a thread: it would add noise, never signal.
    live_rescan.trigger_rescan = lambda *a, **k: None


@dataclass
class Scenario:
    name: str
    url: Callable[[dict], str]
    before: Callable[[dict], None] | None = None
    status: int = 200
    cold_only: bool = False


def _late_event(ctx):
    conn = sqlite3.connect(ctx["db"])
    try:
        ctx["late_seq"] = ctx.get("late_seq", 0) + 1
        conn.execute(
            "INSERT INTO session_spans (trace_id, span_id, parent_id, name,"
            " kind, start_time, end_time, attributes, created_at, source)"
            " VALUES (?, ?, NULL, 'harness.task_reminder', 'internal',"
            " '2027-01-01T00:00:00.000', '2027-01-01T00:00:00.000', '{}',"
            " '2027-01-01T00:00:00.000', 'hook')",
            (ctx["big"], f"late-{ctx['late_seq']:05d}"))
        conn.commit()
    finally:
        conn.close()


SCENARIOS = (
    Scenario("list_first", lambda c: LIST),
    Scenario("list_page2", lambda c: f"{LIST}&cursor={c['cursor']}"),
    Scenario("list_window", lambda c: f"{LIST}&since={c['since']}&until={c['until']}"),
    Scenario("list_status", lambda c: f"{LIST}&status=ended"),
    Scenario("list_repo", lambda c: f"{LIST}&repo=atlas"),
    Scenario("list_tag", lambda c: f"{LIST}&tag=bench-a"),
    Scenario("list_search", lambda c: f"{LIST}&q=migrate"),
    Scenario("detail_first", lambda c: f"/api/sessions/{c['big']}/map?shallow=1&limit=50"),
    Scenario("detail_history", lambda c: f"/api/sessions/{c['big']}/map?shallow=1&limit=50&before_id={c['oldest']}"),
    Scenario("detail_expand", lambda c: f"/api/sessions/{c['big']}/spans/{c['prompt']}/children"),
    Scenario("detail_late_refresh", lambda c: f"/api/sessions/{c['big']}/map?shallow=1&limit=50", _late_event),
    Scenario("detail_cold", lambda c: f"/api/sessions/{c['cold']}/map?shallow=1&limit=50",
             status=409, cold_only=True),
)


#: What an all-live run measures; a cold run adds the `cold_only` ones.
HOT_SCENARIOS = tuple(s for s in SCENARIOS if not s.cold_only)


def _selected(only: tuple, cold: bool):
    for sc in SCENARIOS if cold else HOT_SCENARIOS:
        if not only or sc.name in only:
            yield sc


def _build_bench_engine(original, url: str):
    """Wrap the engine builder to use DELETE journal mode for measurement.

    `_cold_reset()` disposes the pool before every cold request, so each
    new connection re-enters WAL mode and triggers a passive checkpoint on
    close. The first warm request then pays that checkpoint cost as a
    0.6-1.2s SQL stall (D390). The benchmark is almost entirely read-only
    and short-lived, so WAL checkpoint churn is a measurement artifact, not
    representative of the long-lived production engine. Use DELETE mode for
    the scratch DB during measurement.
    """
    from sqlalchemy import event
    engine = original(url)

    @event.listens_for(engine, "connect")
    def _delete_mode_pragmas(dbapi_conn, _record):
        dbapi_conn.execute("PRAGMA journal_mode = DELETE")
        dbapi_conn.execute("PRAGMA synchronous = NORMAL")
        dbapi_conn.execute("PRAGMA busy_timeout = 5000")
        dbapi_conn.execute("PRAGMA foreign_keys = ON")

    return engine


_BENCH_ENGINE_ORIGINAL = None
_BENCH_GET_CONNECTION_ORIGINAL = None


def _bench_get_connection():
    """Raw connection using the same DELETE-mode pragmas as the bench engine."""
    import lib.orm.engine as engine
    conn = sqlite3.connect(engine.DB_PATH, factory=_TimedConnection)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = DELETE")
    conn.execute("PRAGMA synchronous = NORMAL")
    conn.execute("PRAGMA busy_timeout = 5000")
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _client(db: Path):
    global _BENCH_ENGINE_ORIGINAL, _BENCH_GET_CONNECTION_ORIGINAL
    os.environ["REGIN_TRACE_DB_PATH"] = str(db)
    os.environ["REGIN_WORKFLOW_WATCH"] = "false"
    from lib.settings import reload_settings
    reload_settings()
    import lib.orm.engine as engine
    engine.DB_PATH = str(db)
    engine.dispose_engine()
    # Patch before create_app() so every connection uses DELETE mode.
    if _BENCH_ENGINE_ORIGINAL is None:
        _BENCH_ENGINE_ORIGINAL = engine._build_engine
        engine._build_engine = lambda url: _build_bench_engine(
            _BENCH_ENGINE_ORIGINAL, url)
    if _BENCH_GET_CONNECTION_ORIGINAL is None:
        _BENCH_GET_CONNECTION_ORIGINAL = engine.get_connection
        engine.get_connection = _bench_get_connection
    from web.app import create_app
    from lib.auth import create_token
    app = create_app()
    app.config["TESTING"] = True
    client = app.test_client()
    client.environ_base["HTTP_AUTHORIZATION"] = (
        "Bearer " + create_token(1, "bench", "admin"))
    return app, client


def _context(client, db: Path, meta: dict) -> dict:
    """The ids each scenario's URL needs, read off the dataset itself."""
    from tests.perf.sessions_dataset import _BASE
    first = client.get(LIST).get_json()
    detail = client.get(f"/api/sessions/{meta['big']}/map?shallow=1&limit=50").get_json()
    prompt = next(s["span_id"] for s in reversed(detail["spans"])
                  if s["name"] == "prompt")
    return {"db": str(db), "big": meta["big"],
            "cursor": first["pagination"]["next_cursor"],
            "oldest": detail["oldest_loaded_id"], "prompt": prompt,
            "since": (_BASE.replace(month=7)).strftime("%Y-%m-%dT%H:%M:%S"),
            "until": (_BASE.replace(month=7, day=2)).strftime("%Y-%m-%dT%H:%M:%S")}


def _cold_reset():
    import lib.orm.engine as engine
    from lib.trace.trace_service import projection_cache
    projection_cache.clear()
    engine.dispose_engine()


def _measure(client, scenario, ctx, cold: bool) -> dict:
    if scenario.before:
        scenario.before(ctx)
    if cold:
        _cold_reset()
    _Clock.reset()
    t = time.perf_counter()
    resp = client.get(scenario.url(ctx))
    wall = time.perf_counter() - t
    assert resp.status_code == scenario.status, (scenario.name, resp.status_code)
    return {"wall": wall * 1000, "sql": _Clock.sql * 1000,
            "projection": _Clock.projection * 1000,
            "serialize": _Clock.serialize * 1000, "bytes": len(resp.data)}


def _p(values, q):
    values = sorted(values)
    return round(values[min(len(values) - 1, int(q * len(values)))], 2)


def _summary(samples: list[dict]) -> dict:
    out = {"n": len(samples), "bytes": samples[-1]["bytes"]}
    for key in ("wall", "sql", "projection", "serialize"):
        vals = [s[key] for s in samples]
        out[key] = {"p50": _p(vals, 0.5), "p95": _p(vals, 0.95),
                    "mean": round(statistics.fmean(vals), 2)}
    return out


def _session_indexes(db: Path) -> list[str]:
    conn = sqlite3.connect(str(db))
    try:
        return sorted(r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='index'"
            " AND tbl_name='sessions' AND sql IS NOT NULL"))
    finally:
        conn.close()


def _environment(spec, src: Path) -> dict:
    rev = subprocess.run(["git", "rev-parse", "--short", "HEAD"],
                         capture_output=True, text=True).stdout.strip()
    return {"git": rev, "python": platform.python_version(),
            "sqlite": sqlite3.sqlite_version, "machine": platform.platform(),
            "cpu": platform.processor(), "dataset": spec.__dict__,
            "dataset_version": dataset.DATASET_VERSION, "concurrency": 1,
            "dataset_file": src.name, "session_indexes": _session_indexes(src),
            "load_avg": [round(x, 2) for x in os.getloadavg()]}


def archive_share(db: Path, fraction: float) -> dict:
    """Archive the lowest-id `fraction` of features; report what that hides."""
    from lib.features import archive as archive_module
    conn = sqlite3.connect(str(db))
    try:
        total = conn.execute("SELECT COUNT(*) FROM features").fetchone()[0]
        marked = round(total * fraction)
        conn.execute("UPDATE features SET archived_at = '2026-11-01T00:00:00Z'"
                     " WHERE id IN (SELECT id FROM features ORDER BY id LIMIT ?)",
                     (marked,))
        conn.commit()
        hidden = conn.execute(
            "SELECT COUNT(*) FROM sessions WHERE trace_id IN"
            f" ({archive_module.archived_traces_sql()})"
        ).fetchone()[0]
        sessions = conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0]
    finally:
        conn.close()
    return {"fraction": fraction, "features": total, "archived_features": marked,
            "hidden_sessions": hidden, "sessions": sessions}


def _file_bytes(db: Path) -> int:
    return sum(p.stat().st_size for p in (db, db.with_name(db.name + "-wal"))
               if p.exists())


def cold_share(db: Path, fraction: float, meta: dict) -> dict:
    """Sweep the oldest `fraction` of sessions cold through the real path."""
    from lib.archive.sweep import SweepSelection, sweep
    conn = sqlite3.connect(str(db))
    try:
        traces = [r[0] for r in conn.execute(
            "SELECT trace_id FROM sessions WHERE trace_id <> ?"
            " ORDER BY last_seen, trace_id", (meta["big"],))]
    finally:
        conn.close()
    picked = tuple(traces[:round((len(traces) + 1) * fraction)])
    selection = SweepSelection(trace_ids=picked)
    estimate = sweep(selection, dry_run=True)
    before = _file_bytes(db)
    result = sweep(selection, vacuum=True)
    assert result["vacuumed"], "VACUUM was skipped"
    return {"fraction": fraction, "sessions": len(traces) + 1,
            "selected": len(picked), "cold_sessions": len(result["sessions"]),
            "held_sessions": len(result["held_sessions"]),
            "estimated_bytes": estimate["estimated_bytes"],
            "db_bytes_before": before, "db_bytes_after": _file_bytes(db),
            "rows": result["tables"], "sample_cold": result["sessions"][0]}


def prepare(spec: dataset.DatasetSpec, cache_dir: Path = DEFAULT_CACHE,
            archive_fraction: float = 0.0) -> tuple[Path, Path, dict, dict | None]:
    """A fresh scratch copy of the cached dataset, archived as asked."""
    from lib.orm.engine import load_schema_sql
    src, meta = dataset.ensure(cache_dir, spec, load_schema_sql())
    work = cache_dir / f"work-{src.name}"
    for stale in (work, work.with_name(work.name + "-wal"),
                  work.with_name(work.name + "-shm")):
        stale.unlink(missing_ok=True)
    shutil.copyfile(src, work)
    archived = archive_share(work, archive_fraction) if archive_fraction else None
    return src, work, meta, archived


def _cold_setup(work: Path, fraction: float, meta: dict) -> dict:
    import tempfile
    from lib.settings import settings
    settings.archive.dir = Path(tempfile.mkdtemp(prefix="regin-bench-archive-"))
    return cold_share(work, fraction, meta)


def run(spec: dataset.DatasetSpec, runs: int, cache_dir: Path = DEFAULT_CACHE,
        only: tuple = (), archive_fraction: float = 0.0,
        cold_fraction: float = 0.0) -> dict:
    src, work, meta, archived = prepare(spec, cache_dir, archive_fraction)
    app, client = _client(work)
    cold = _cold_setup(work, cold_fraction, meta) if cold_fraction else None
    _install_probes(app)
    ctx = _context(client, work, meta)
    environment = _environment(spec, src)
    if archived:
        environment["archive"] = archived
    if cold:
        environment["cold"] = cold
        ctx["cold"] = cold["sample_cold"]
    results = {"environment": environment, "runs": runs, "scenarios": {}}
    for sc in _selected(only, bool(cold)):
        cold = [_measure(client, sc, ctx, True) for _ in range(runs)]
        _measure(client, sc, ctx, False)
        warm = [_measure(client, sc, ctx, False) for _ in range(runs)]
        results["scenarios"][sc.name] = {"cold": _summary(cold),
                                         "warm": _summary(warm)}
        print(f"{sc.name:22s} cold p95 {results['scenarios'][sc.name]['cold']['wall']['p95']:8.1f}ms"
              f"  warm p95 {results['scenarios'][sc.name]['warm']['wall']['p95']:8.1f}ms", file=sys.stderr)
    return results


def normalized(body: dict) -> dict:
    return {k: v for k, v in body.items() if k not in VOLATILE_KEYS}


#: The spec's gate: the slowest reproducible path improves ≥30% at p95, and
#: no other scenario regresses more than 10%.
SLOWEST_GAIN = 0.30
MAX_REGRESSION = 0.10


def compare(baseline: dict, after: dict) -> dict:
    rows = []
    for name, modes in baseline["scenarios"].items():
        for mode in ("cold", "warm"):
            b = modes[mode]["wall"]["p95"]
            a = after["scenarios"][name][mode]["wall"]["p95"]
            rows.append({"scenario": name, "mode": mode, "baseline_p95": b,
                         "after_p95": a, "change": round(a / b - 1, 3)})
    slowest = max(rows, key=lambda r: r["baseline_p95"])
    others = [r for r in rows if r is not slowest]
    return {
        "rows": rows,
        "slowest": slowest,
        "slowest_ok": slowest["change"] <= -SLOWEST_GAIN,
        "regressions": [r for r in others if r["change"] > MAX_REGRESSION],
    }


def benefit(live: dict, archived: dict) -> list[dict]:
    """Per scenario and mode: p95 wall and response bytes, live → archived."""
    rows = []
    for name, modes in live["scenarios"].items():
        if name not in archived["scenarios"]:
            continue
        for mode in ("cold", "warm"):
            a, b = modes[mode], archived["scenarios"][name][mode]
            rows.append({
                "scenario": name, "mode": mode,
                "live_p95": a["wall"]["p95"], "archived_p95": b["wall"]["p95"],
                "p95_change": round(b["wall"]["p95"] / a["wall"]["p95"] - 1, 3),
                "live_bytes": a["bytes"], "archived_bytes": b["bytes"],
                "bytes_change": round(b["bytes"] / a["bytes"] - 1, 3)})
    return rows


def _main(argv=None):
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--out", required=True)
    r.add_argument("--runs", type=int, default=30)
    r.add_argument("--small", action="store_true")
    r.add_argument("--only", nargs="*", default=())
    r.add_argument("--archive-fraction", type=float, default=0.0)
    r.add_argument("--cold-fraction", type=float, default=0.0)
    c = sub.add_parser("compare")
    c.add_argument("baseline")
    c.add_argument("after")
    b = sub.add_parser("benefit")
    b.add_argument("live")
    b.add_argument("archived")
    args = ap.parse_args(argv)
    if args.cmd == "run":
        spec = dataset.SMALL if args.small else dataset.DatasetSpec()
        result = run(spec, args.runs, only=tuple(args.only),
                     archive_fraction=args.archive_fraction,
                     cold_fraction=args.cold_fraction)
        Path(args.out).write_text(json.dumps(result, indent=1) + "\n")
        return 0
    if args.cmd == "benefit":
        for row in benefit(json.loads(Path(args.live).read_text()),
                           json.loads(Path(args.archived).read_text())):
            print(f"{row['scenario']:22s} {row['mode']:4s} {row['live_p95']:9.1f}"
                  f" → {row['archived_p95']:9.1f}ms  {row['p95_change']:+.1%}"
                  f"   bytes {row['live_bytes']} → {row['archived_bytes']}"
                  f" {row['bytes_change']:+.1%}")
        return 0
    verdict = compare(json.loads(Path(args.baseline).read_text()),
                      json.loads(Path(args.after).read_text()))
    for row in verdict["rows"]:
        print(f"{row['scenario']:22s} {row['mode']:4s} {row['baseline_p95']:9.1f}"
              f" → {row['after_p95']:9.1f}ms  {row['change']:+.1%}")
    print("slowest:", verdict["slowest"]["scenario"], verdict["slowest"]["mode"],
          "OK" if verdict["slowest_ok"] else "FAIL",
          "| regressions:", [(r["scenario"], r["mode"]) for r in verdict["regressions"]])
    return 0 if verdict["slowest_ok"] and not verdict["regressions"] else 1


if __name__ == "__main__":
    sys.exit(_main())
