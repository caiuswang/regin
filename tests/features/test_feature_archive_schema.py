"""F198 S1 — the archive column and the session-list index, fresh vs upgraded.

A database written before 0052 and carried to head must match a fresh
`db/schema.sql` build column-for-column and index-for-index, read every
pre-existing feature as live, and keep every row it held. An archived
feature's marker must survive a further `regin migrate` and read back through
the SQLModel layer.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from alembic import command

import lib.orm.engine as engine
from cli.commands import db as db_cmd
from lib import db_migrate

_FIXTURE_0008 = (Path(__file__).resolve().parents[1]
                 / "fixtures" / "schema" / "schema_0008.sql")

_ROWS = {
    "features": "SELECT id, title, body, branch FROM features ORDER BY id",
    "feature_events": "SELECT feature_id, kind FROM feature_events ORDER BY id",
    "agent_tasks": "SELECT id, title, status, feature_id FROM agent_tasks",
    "sessions": "SELECT trace_id, status, last_seen FROM sessions",
    "session_features": "SELECT trace_id, feature_id FROM session_features",
}


def _shape(path):
    from tests.core.test_db_migrate import _shape as shape
    return shape(path)


def _seed_pre_archive(conn):
    conn.execute("INSERT INTO features (id, title, body, branch)"
                 " VALUES (7, 'shipped one', 'spec', 'f7/integration'),"
                 " (8, 'in flight', NULL, NULL)")
    conn.execute("INSERT INTO feature_events (feature_id, kind, declared_by)"
                 " VALUES (7, 'shipped', 'operator')")
    conn.execute("INSERT INTO agent_tasks (id, title, status, source, feature_id)"
                 " VALUES (3, 'build it', 'done', 'native', 7)")
    conn.execute("INSERT INTO sessions (trace_id, status, started_at, last_seen,"
                 " span_count, skill_reads, file_edits, rule_checks, plan_enters,"
                 " prompts, tool_calls, is_test)"
                 " VALUES ('t-1', 'ended', '2026-10-01T00:00:00',"
                 " '2026-10-01T01:00:00', 0, 0, 0, 0, 0, 0, 0, 0)")
    conn.execute("INSERT INTO session_features (trace_id, feature_id)"
                 " VALUES ('t-1', 7)")


def _snapshot(path):
    conn = sqlite3.connect(str(path))
    try:
        return {t: conn.execute(sql).fetchall() for t, sql in _ROWS.items()}
    finally:
        conn.close()


def _db_at_0051(db: Path):
    engine.dispose_engine()
    db.unlink()
    conn = sqlite3.connect(str(db))
    conn.executescript(_FIXTURE_0008.read_text())
    conn.commit()
    conn.close()
    command.stamp(db_migrate._config(), "0008")
    command.upgrade(db_migrate._config(), "0051")
    conn = sqlite3.connect(str(db))
    _seed_pre_archive(conn)
    conn.commit()
    conn.close()


def _index_names(path):
    conn = sqlite3.connect(str(path))
    try:
        return {r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='index'"
            " AND tbl_name='sessions'")}
    finally:
        conn.close()


def test_feature_archive_schema_upgrade(tmp_db, tmp_path):
    db = Path(tmp_db)
    _db_at_0051(db)
    before = _snapshot(db)
    assert "idx_sessions_last_seen" in _index_names(db)

    db_cmd.cmd_migrate()

    fresh = tmp_path / "fresh.db"
    conn = sqlite3.connect(str(fresh))
    conn.executescript(engine.load_schema_sql())
    conn.commit()
    conn.close()
    assert _shape(str(db)) == _shape(str(fresh))
    assert _snapshot(db) == before
    names = _index_names(db)
    assert "idx_sessions_last_seen_trace" in names
    assert "idx_sessions_last_seen" not in names

    from lib.orm import SessionLocal
    from lib.orm.models.features import Feature
    engine.dispose_engine()
    with SessionLocal() as s:
        assert [s.get(Feature, i).archived_at for i in (7, 8)] == [None, None]
        s.get(Feature, 7).archived_at = "2026-11-02T10:00:00"
        s.commit()

    db_cmd.cmd_migrate()

    engine.dispose_engine()
    with SessionLocal() as s:
        assert s.get(Feature, 7).archived_at == "2026-11-02T10:00:00"
        assert s.get(Feature, 8).archived_at is None
    assert _snapshot(db) == before
