import importlib.util
import json

import pytest
from alembic import command

from lib import db_migrate
from lib.agent_bridge import launch as terminal_launch
from lib.agent_sdk import registry, session_config, supervisor
from lib.agent_sdk.session_restrictions import is_restricted
from lib.auth import create_token
from lib.orm import SessionLocal
from lib.orm.models.agent_runs import AgentRunSession
from lib.orm.models.trace import Session
from lib.orm.models.workbench import Discussion, DiscussionTrace
from tests.workbench.test_discussion_trace_migration import _assert_migrated, _seed


def test_f217_core_has_no_active_discussion_surface(flask_client):
    for method, path in (
        ('GET', '/api/discussions?project=1'),
        ('POST', '/api/discussions?project=1'),
        ('GET', '/api/discussions/trace/old'),
        ('POST', '/api/discussions/example/actions?project=1'),
        ('GET', '/api/extensions/notebook/discussions?project=1'),
        ('POST', '/api/extensions/notebook/discussions/example/actions?project=1'),
    ):
        response = flask_client.open(path, method=method)
        assert response.status_code == 404, path
    assert all('discussion' not in rule.rule for rule in flask_client.application.url_map.iter_rules())
    for name in (
        'web.discussion_access', 'web.blueprints.extension_discussions',
        'lib.workbench.discussion_sessions', 'lib.workbench.discussion_results',
    ):
        assert importlib.util.find_spec(name) is None


def test_f217_core_preserves_shared_workflows_and_data(flask_client, monkeypatch):
    ordinary = 'ordinary'
    terminal_alias = 'c2165cb4-447c-459e-882d-31339e59374b'
    with SessionLocal() as db:
        assert db.get(Discussion, 1) is None
        db.add(Session(trace_id=ordinary, title='普通会话', started_at='old', last_seen='old'))
        db.commit()

    original = _seed()
    command.stamp(db_migrate._config(), '0063')
    command.upgrade(db_migrate._config(), 'head')
    _assert_migrated(original)

    with SessionLocal() as db:
        db.add(AgentRunSession(trace_id=ordinary, cli_session_id='shared-child'))
        db.add(AgentRunSession(trace_id='disc-0', cli_session_id='shared-child'))
        db.add(AgentRunSession(trace_id='disc-0', cli_session_id=terminal_alias))
        db.commit()
        assert db.get(DiscussionTrace, 'disc-0').sealed

    assert not is_restricted(ordinary)
    assert is_restricted('shared-child')
    with pytest.raises(supervisor.LaunchRefused, match='历史讨论会话不可恢复'):
        supervisor.refuse_restricted_resume('shared-child')
    assert not registry.submit_prompt('disc-0', '继续')[0]
    assert not session_config.apply('disc-0', 'model', 'sonnet')['applied']

    monkeypatch.setattr(terminal_launch, 'unavailable_reason', lambda role: None)
    with pytest.raises(terminal_launch.TerminalLaunchRefused, match='历史讨论会话不可恢复'):
        terminal_launch.launch_terminal(role='admin', cwd=None, resume=terminal_alias.upper())

    with SessionLocal() as db:
        assert json.loads(db.get(Discussion, 1).value)['messages'] == original['messages']
    assert flask_client.get(f'/api/sessions/{ordinary}').status_code == 200
    viewer = {'Authorization': f'Bearer {create_token(2, "viewer", "viewer")}'}
    assert flask_client.get('/api/sessions/disc-0', headers=viewer).status_code == 403
