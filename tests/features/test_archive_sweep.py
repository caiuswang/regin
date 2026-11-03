"""F200 S3 — `regin archive sweep`: explicit scope, eligibility, streaming."""

from __future__ import annotations

import json
import shutil
import tracemalloc
import zipfile
from pathlib import Path

import pytest
from sqlmodel import text
from typer.testing import CliRunner

import lib.orm.engine as engine
from cli.app import app
from lib.features import attribution
from lib.orm import SessionLocal
from tests.features.test_archive_cold import _end, _spans
from tests.perf import sessions_dataset as dataset

runner = CliRunner()

_DETAIL = ("session_spans", "session_trace_map", "prompt_images",
           "bridge_messages")


def _sql(sql: str, **binds):
    with SessionLocal() as session:
        result = session.execute(text(sql).bindparams(**binds))
        rows = result.all() if result.returns_rows else None
        session.commit()
    return rows


def _detail(trace: str) -> dict:
    return {t: _sql(f"SELECT COUNT(*) FROM {t} WHERE trace_id = :t",
                    t=trace)[0][0] for t in _DETAIL}


def _cold(trace: str):
    return _sql("SELECT cold_package_id FROM sessions WHERE trace_id = :t",
                t=trace)[0][0]


@pytest.fixture
def archive_dir(tmp_path, monkeypatch):
    from lib.settings import settings
    directory = tmp_path / "archive"
    monkeypatch.setattr(settings.archive, "dir", directory)
    return directory


@pytest.fixture
def four_sessions(tmp_db, archive_dir, session_row, feature_row):
    """Unowned ended, unowned active, a live feature's ended, a test's ended;
    all last seen in August."""
    live = feature_row("still building").id
    names = ("unowned-ended", "unowned-active", "live-owned", "test-ended")
    for trace in names:
        session_row(trace, started="2026-08-01 10:00:00")
        _spans(trace)
        if trace != "unowned-active":
            _end(trace)
    _sql("UPDATE sessions SET status = 'active' WHERE trace_id = 'unowned-active'")
    _sql("UPDATE sessions SET is_test = 1 WHERE trace_id = 'test-ended'")
    attribution.attribute(live, "live-owned", attributing_trace="live-owned")
    return names


def _packages() -> int:
    return _sql("SELECT COUNT(*) FROM archive_packages")[0][0]


def test_archive_sweep_requires_selection(four_sessions, archive_dir):
    before = {t: _detail(t) for t in four_sessions}
    for args in (["archive", "sweep", "--yes"],
                 ["archive", "sweep", "--dry-run"]):
        result = runner.invoke(app, args)
        assert result.exit_code == 1, result.output
        assert "needs a scope" in result.output
    assert _packages() == 0
    assert not list(archive_dir.rglob("*.zip"))
    assert {t: _detail(t) for t in four_sessions} == before
    assert all(_cold(t) is None for t in four_sessions)


def test_archive_sweep_without_yes_is_a_dry_run(four_sessions, archive_dir):
    result = runner.invoke(app, ["archive", "sweep", "--before",
                                 "2026-10-01", "--json"])
    assert result.exit_code == 0, result.output
    body = json.loads(result.stdout)
    assert body["dry_run"] and body["sessions"] == ["unowned-ended"]
    assert _packages() == 0 and _detail("unowned-ended")["session_spans"] == 3


def _assert_sweep_manifest(path: str, trace: str) -> None:
    with zipfile.ZipFile(path) as z:
        manifest = json.loads(z.read("manifest.json"))
    assert manifest["kind"] == "sweep"
    assert manifest["sessions"] == [trace]
    assert manifest["tables"]["session_spans"]["rows"] == 3


def _assert_untouched(before: dict) -> None:
    assert {t: _detail(t) for t in before} == before
    assert [_cold(t) for t in before] == [None] * len(before)


def test_archive_sweep_selects_only_eligible(four_sessions, archive_dir):
    untouched = {t: _detail(t) for t in four_sessions[1:]}
    result = runner.invoke(app, ["archive", "sweep", "--before", "2026-10-01",
                                 "--yes", "--json"])
    assert result.exit_code == 0, result.output
    body = json.loads(result.stdout)
    assert body["sessions"] == ["unowned-ended"]
    assert sorted(body["held_sessions"]) == sorted(four_sessions[1:])

    [(package_id, kind, subject)] = _sql(
        "SELECT id, kind, subject FROM archive_packages")
    assert (kind, subject[:6]) == ("sweep", "sweep:")
    assert _cold("unowned-ended") == package_id
    assert set(_detail("unowned-ended").values()) == {0}
    _assert_untouched(untouched)
    _assert_sweep_manifest(body["path"], "unowned-ended")


def test_archive_sweep_scope_kinds_narrow(four_sessions, archive_dir):
    """`--trace` and `--before` together: both must hold."""
    result = runner.invoke(app, ["archive", "sweep", "--before", "2026-01-01",
                                 "--trace", "unowned-ended", "--yes"])
    assert result.exit_code == 1, result.output
    assert _packages() == 0 and _cold("unowned-ended") is None


def test_archive_sweep_refuses_owner_gained_under_lock(
        four_sessions, archive_dir, feature_row, monkeypatch):
    from lib.archive import pack, sweep
    plan = sweep.plan_sweep(sweep.SweepSelection(before="2026-10-01"))
    other = feature_row("grabbed it").id
    attribution.attribute(other, "unowned-ended",
                          attributing_trace="unowned-ended")
    with pytest.raises(sweep.ArchiveRefused, match="live owner"):
        pack.execute(plan)
    assert _cold("unowned-ended") is None
    assert _detail("unowned-ended")["session_spans"] == 3
    assert _packages() == 0
    assert len(list(archive_dir.glob("sweep-*.regin.zip"))) == 1


def test_archive_sweep_feature_scope_requires_archived(
        four_sessions, archive_dir, feature_row):
    fid = feature_row("live").id
    result = runner.invoke(app, ["archive", "sweep", "--feature", str(fid),
                                 "--yes"])
    assert result.exit_code == 1
    assert "not archived" in result.output


# ── streaming ─────────────────────────────────────────────────

_STREAM_SPEC = dataset.DatasetSpec(sessions=60, spans=30_000,
                                   big_session_spans=10_000, features=4,
                                   seed=200)
_PEAK_BUDGET = 64 * 1024 * 1024


@pytest.fixture
def streaming_db(tmp_db, archive_dir, tmp_path):
    src, meta = dataset.ensure(tmp_path / "bench", _STREAM_SPEC,
                               engine.load_schema_sql())
    engine.dispose_engine()
    for suffix in ("-wal", "-shm"):
        Path(str(tmp_db) + suffix).unlink(missing_ok=True)
    shutil.copyfile(src, tmp_db)
    big = meta["big"]
    # Make the 10k-span session sweepable whatever the seed dealt it.
    _sql("DELETE FROM session_features WHERE trace_id = :t", t=big)
    _sql("DELETE FROM agent_task_runs WHERE trace_id = :t", t=big)
    _sql("UPDATE sessions SET status = 'ended', is_test = 0"
         " WHERE trace_id = :t", t=big)
    return meta


def test_archive_pack_streams_large_dataset(streaming_db):
    from lib.archive.sweep import SweepSelection, sweep
    big = streaming_db["big"]
    selection = SweepSelection(before="2100-01-01")
    spans_before = _sql("SELECT COUNT(*) FROM session_spans")[0][0]
    tracemalloc.start()
    try:
        base, _ = tracemalloc.get_traced_memory()
        result = sweep(selection)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    print(f"tracemalloc peak delta {(peak - base) / 2**20:.1f} MB")
    assert big in result["sessions"]
    assert result["tables"]["session_spans"] >= 10_000
    assert peak - base < _PEAK_BUDGET, f"peak grew {(peak - base) >> 20} MB"

    spans_after = _sql("SELECT COUNT(*) FROM session_spans")[0][0]
    assert spans_before - spans_after == result["tables"]["session_spans"]
    with SessionLocal() as session:
        left = session.execute(text(
            "SELECT COUNT(*) FROM session_spans WHERE trace_id IN"
            " (SELECT value FROM json_each(:t))"
        ).bindparams(t=json.dumps(result["sessions"]))).scalar()
    assert left == 0
    with zipfile.ZipFile(result["path"]) as z:
        manifest = json.loads(z.read("manifest.json"))
        lines = sum(1 for line in z.open("tables/session_spans.ndjson")
                    if line.strip())
    assert manifest["tables"]["session_spans"]["rows"] == lines \
        == result["tables"]["session_spans"]
