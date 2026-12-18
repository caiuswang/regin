"""新装与升级均不再保留旧讨论存储及页面。"""
from pathlib import Path

from alembic import command
from sqlalchemy import inspect, text

from lib import db_migrate
from lib.orm import engine
from lib.orm.models import workbench
from tests.workbench.test_discussion_trace_migration import _seed, _assert_migrated

LEGACY = {'discussion_requests', 'discussion_events', 'discussion_sessions'}


def test_discussion_legacy_retired(tmp_db):
    assert not LEGACY & set(inspect(engine.get_engine()).get_table_names())
    assert not LEGACY & set(workbench.Base.metadata.tables)
    for name in ('DiscussionRequest', 'DiscussionEvent', 'DiscussionSession'):
        assert not hasattr(workbench, name)
    root = Path(__file__).resolve().parents[2]
    for path in ('lib/workbench/discussion_timeline.py',
                 'frontend/src/views/DiscussionsView.vue',
                 'frontend/src/components/discussions/DiscussionTimeline.vue',
                 'frontend/src/components/discussions/DiscussionMessage.vue',
                 'frontend/src/components/discussions/DiscussionAgent.vue'):
        assert not (root / path).exists(), path
    original = _seed()
    command.stamp(db_migrate._config(), '0063')
    command.upgrade(db_migrate._config(), '0065')
    assert not LEGACY & set(inspect(engine.get_engine()).get_table_names())
    _assert_migrated(original)


def test_retirement_rejects_unresolvable_migrated_source(tmp_db):
    _seed()
    command.stamp(db_migrate._config(), '0063')
    command.upgrade(db_migrate._config(), '0064')
    with engine.get_engine().begin() as connection:
        connection.execute(text("DELETE FROM session_spans WHERE trace_id = 'disc-0'"))
    import pytest
    with pytest.raises(ValueError, match='无法解析'):
        command.upgrade(db_migrate._config(), 'head')
    assert LEGACY <= set(inspect(engine.get_engine()).get_table_names())
    with engine.get_engine().connect() as connection:
        assert connection.execute(text('SELECT version_num FROM alembic_version')).scalar_one() == '0064'
