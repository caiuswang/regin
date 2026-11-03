"""Fresh and upgraded installs persist the same quota state and retry identity."""
from __future__ import annotations

import sqlite3
from alembic import command
from lib import db_migrate
from lib.orm import engine


def _shape(conn, table):
    columns = conn.execute(f'PRAGMA table_info({table})').fetchall()
    indexes = sorted(
        (bool(row[2]), tuple(field[2] for field in conn.execute(
            f'PRAGMA index_info({row[1]})').fetchall()))
        for row in conn.execute(f'PRAGMA index_list({table})').fetchall())
    return columns, indexes


def test_quota_migration_matches_fresh_schema(tmp_db):
    conn = sqlite3.connect(str(tmp_db))
    expected = {table: _shape(conn, table)
                for table in ('session_quotas', 'session_retries')}
    conn.execute('DROP TABLE session_retries')
    conn.execute('DROP TABLE session_quotas')
    conn.commit()
    conn.close()
    engine.dispose_engine()
    command.stamp(db_migrate._config(), '0054')
    command.upgrade(db_migrate._config(), '0055')
    conn = sqlite3.connect(str(tmp_db))
    try:
        for table, shape in expected.items():
            assert _shape(conn, table) == shape
        conn.execute("INSERT INTO session_retries(trace_id, provider_session_id, prompt, run_at, run_timezone, status, limit_span_id, attempt) VALUES ('trace', 'provider', 'prompt', '2026-11-03T11:20:00+00:00', 'Asia/Dubai', 'scheduled', 'limit', 1)")
        try:
            conn.execute("INSERT INTO session_retries(trace_id, provider_session_id, prompt, run_at, run_timezone, status, limit_span_id, attempt) SELECT trace_id, provider_session_id, prompt, run_at, run_timezone, status, limit_span_id, attempt FROM session_retries")
        except sqlite3.IntegrityError:
            pass
        else:
            raise AssertionError('The same limit incident accepted a second retry')
    finally:
        conn.close()
