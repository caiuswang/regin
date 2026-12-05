"""旧来源、封存 trace 与可重跑事务的验收。"""
import json

import pytest
from alembic import command
from sqlalchemy import text
from sqlmodel import select

from lib import db_migrate
from lib.orm import SessionLocal
from lib.orm.models.trace import Session, SessionSpan
from lib.orm.models.workbench import (
    Discussion, DiscussionTrace,
)
from lib.workbench import discussion_trace_migration as migration


def legacy_tables():
    import importlib.util
    from pathlib import Path
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from lib.orm import engine

    path = Path(__file__).resolve().parents[2] / 'alembic/versions/0062_discussion_sessions.py'
    spec = importlib.util.spec_from_file_location('legacy_discussion_schema', path)
    revision = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(revision)
    with engine.get_engine().begin() as connection:
        with Operations.context(MigrationContext.configure(connection)):
            revision.upgrade()


def _seed():
    legacy_tables()
    decisions = [{'id': f'decision-{i}', 'sourceMessageIds': [f'request-{i}', 'message'],
                  'status': status, 'confirmedBy': 'human', 'history': [{'status': 'proposed'}]}
                 for i, status in enumerate(('proposed', 'confirmed', 'superseded', 'rejected'))]
    value = {'messages': [{'id': 'message', 'role': 'user', 'body': '旧消息'}],
             'decisions': decisions}
    with SessionLocal() as db:
        db.add(Discussion(id=1, project_id=1, identity='legacy', origin='core',
                          value=json.dumps(value), updated_at='original'))
        db.flush()
        db.add(DiscussionTrace(trace_id='new-session', discussion_id=1, ordinal=0))
        db.execute(text("INSERT INTO discussion_sessions VALUES "
                        "('old-session', 1, 'claude', 'model', '', '[]', 1, '[]')"))
        for i in range(24):
            trace_id = f'disc-{i}'
            db.execute(text("INSERT INTO discussion_requests "
                "(id, discussion_id, session_id, request_id, ordinal, trace_id, body, context, excluded, status, channel_closed) "
                "VALUES (:id, 1, 'old-session', :client, :ordinal, :trace, '旧正文', :context, '[]', 'completed', 1)"),
                {'id': f'request-{i}', 'client': f'client-{i}', 'ordinal': i,
                 'trace': trace_id, 'context': '[{"kind":"file","id":"a"}]'})
            db.add(Session(trace_id=trace_id, title='旧标题', started_at='old', last_seen='old'))
            db.add(SessionSpan(trace_id=trace_id, span_id=f'prompt-{i}', name='prompt',
                               start_time='old', attributes='{"text":"本轮消息（JSON）："}'))
            db.execute(text("INSERT INTO discussion_events (request_id, identity, trace_id, span_id, name) "
                            "VALUES (:request, 'prompt', :trace, :span, 'prompt')"),
                       {'request': f'request-{i}', 'trace': trace_id, 'span': f'prompt-{i}'})
        db.commit()
    return value


def _snapshot():
    tables = ('discussion_sessions', 'discussion_requests', 'discussion_events', 'session_spans')
    with SessionLocal() as db:
        return {table: [tuple(row) for row in db.execute(text(f'SELECT * FROM {table}'))]
                for table in tables}


def _assert_decisions(db, decisions, originals):
    for i, decision in enumerate(decisions):
        assert decision['sources'] == [
            {'kind': 'span', 'traceId': f'disc-{i}', 'spanId': f'prompt-{i}'},
            {'kind': 'legacy_message', 'messageId': 'message'}]
        assert {key: val for key, val in decision.items() if key != 'sources'} == originals[i]
        assert db.exec(select(SessionSpan).where(
            SessionSpan.trace_id == f'disc-{i}', SessionSpan.span_id == f'prompt-{i}')).one()


def _assert_migrated(original):
    with SessionLocal() as db:
        row = db.get(Discussion, 1)
        value = json.loads(row.value)
        assert value['messages'] == original['messages']
        assert row.updated_at == 'original'
        _assert_decisions(db, value['decisions'], original['decisions'])
        traces = db.exec(select(DiscussionTrace).order_by(DiscussionTrace.ordinal)).all()
        assert len(traces) == 25
        assert traces[0].trace_id == 'new-session' and not traces[0].sealed
        assert [trace.ordinal for trace in traces] == list(range(25))
        assert all(trace.sealed and json.loads(trace.context) == [{'kind': 'file', 'id': 'a'}]
                   for trace in traces[1:])
        assert all(db.get(Session, f'disc-{i}').origin == 'discussion' for i in range(24))
        assert all(db.get(Session, f'disc-{i}').title == '旧标题' for i in range(24))
        return row.value, [(trace.trace_id, trace.ordinal) for trace in traces]


def test_discussion_migration_sources(tmp_db, monkeypatch):
    original = _seed()
    snapshot = _snapshot()
    resolve = migration._source
    calls = []

    def interrupt(*args):
        calls.append(True)
        if len(calls) == 3:
            raise RuntimeError('interruption')
        return resolve(*args)

    with monkeypatch.context() as patch:
        patch.setattr(migration, '_source', interrupt)
        with pytest.raises(RuntimeError, match='interruption'):
            with SessionLocal() as db:
                migration.migrate(db.connection())
                db.commit()
    with SessionLocal() as db:
        assert len(db.exec(select(DiscussionTrace)).all()) == 1
        assert json.loads(db.get(Discussion, 1).value) == original
        assert db.get(Session, 'disc-0').origin == 'session'
    command.stamp(db_migrate._config(), '0063')
    command.upgrade(db_migrate._config(), '0064')
    migrated = _assert_migrated(original)
    with SessionLocal() as db:
        migration.migrate(db.connection())
        db.commit()
    command.upgrade(db_migrate._config(), '0064')
    assert _assert_migrated(original) == migrated
    assert _snapshot() == snapshot


@pytest.mark.parametrize('broken', ['missing-message', 'missing-prompt', 'ambiguous-prompt'])
def test_unresolvable_source_rolls_back(tmp_db, broken):
    _seed()
    with SessionLocal() as db:
        if broken == 'missing-message':
            value = json.loads(db.get(Discussion, 1).value)
            value['decisions'][0]['sourceMessageIds'] = ['absent']
            db.get(Discussion, 1).value = json.dumps(value)
        elif broken == 'missing-prompt':
            db.execute(text("DELETE FROM session_spans WHERE trace_id = 'disc-0'"))
        else:
            db.add(SessionSpan(trace_id='disc-0', span_id='other', name='prompt', start_time='old'))
            db.execute(text("INSERT INTO discussion_events (request_id, identity, trace_id, span_id, name) "
                            "VALUES ('request-0', 'other', 'disc-0', 'other', 'prompt')"))
        db.commit()
    with pytest.raises(ValueError):
        with SessionLocal() as db:
            migration.migrate(db.connection())
            db.commit()
    with SessionLocal() as db:
        assert len(db.exec(select(DiscussionTrace)).all()) == 1
        assert db.get(Session, 'disc-0').origin == 'session'


def test_partial_trace_migration_rerun(tmp_db):
    original = _seed()
    with SessionLocal() as db:
        requests = db.execute(text(
            'SELECT * FROM discussion_requests ORDER BY ordinal LIMIT 5')).mappings().all()
        for request in requests:
            migration._trace(db.connection(), request)
        db.commit()
    with SessionLocal() as db:
        migration.migrate(db.connection())
        db.commit()
    _assert_migrated(original)


def test_alembic_source_failure_keeps_revision(tmp_db):
    _seed()
    with SessionLocal() as db:
        db.execute(text("DELETE FROM session_spans WHERE trace_id = 'disc-0'"))
        db.commit()
    command.stamp(db_migrate._config(), '0063')
    with pytest.raises(ValueError):
        command.upgrade(db_migrate._config(), 'head')
    with SessionLocal() as db:
        assert db.execute(text('SELECT version_num FROM alembic_version')).scalar_one() == '0063'
        assert len(db.exec(select(DiscussionTrace)).all()) == 1
        assert db.get(Session, 'disc-0').origin == 'session'
