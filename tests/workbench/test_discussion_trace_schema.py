"""Discussion trace identity is identical on fresh and upgraded installs."""

import pytest
from alembic import command
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from lib import db_migrate
from lib.orm import SessionLocal, engine
from lib.orm.models.workbench import DiscussionTrace


def _shape():
    inspector = inspect(engine.get_engine())
    return {
        'columns': [(c['name'], str(c['type']), c['nullable'], c['default'])
                    for c in inspector.get_columns('discussion_traces')],
        'indexes': inspector.get_indexes('discussion_traces'),
        'foreign_keys': [(fk['constrained_columns'], fk['referred_table'],
                          fk['referred_columns'])
                         for fk in inspector.get_foreign_keys('discussion_traces')],
    }


def test_discussion_trace_migration_matches_fresh_schema(tmp_db):
    expected = _shape()
    from tests.workbench.test_discussion_trace_migration import legacy_tables
    with engine.get_engine().begin() as conn:
        conn.execute(text('DROP TABLE discussion_traces'))
    legacy_tables()
    command.stamp(db_migrate._config(), '0062')
    command.upgrade(db_migrate._config(), '0065')
    assert _shape() == expected


def test_discussion_trace_ordinal_unique_within_discussion(tmp_db):
    with SessionLocal() as db:
        db.exec(text("INSERT INTO discussions (id, project_id, identity, origin, value, updated_at) "
                     "VALUES (1, 1, 'one', 'core', '{}', 'now'), (2, 1, 'two', 'core', '{}', 'now')"))
        db.add(DiscussionTrace(trace_id='a', discussion_id=1, ordinal=0))
        db.add(DiscussionTrace(trace_id='b', discussion_id=2, ordinal=0))
        db.commit()
        first = db.get(DiscussionTrace, 'a')
        assert first.context == '[]'
        assert first.sealed is False
        db.add(DiscussionTrace(trace_id='c', discussion_id=1, ordinal=0))
        with pytest.raises(IntegrityError):
            db.commit()
