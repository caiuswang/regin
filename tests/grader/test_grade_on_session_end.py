"""SessionEnd launches a detached screen-tier grade of the ended session."""

from __future__ import annotations

import subprocess

import pytest

from hook_manager.core import HookPayload
from hook_manager.handlers import session_grade
from hook_manager.registry import REGISTRY


def _end(session_id='sess-1'):
    return HookPayload.from_stdin_json('SessionEnd', {
        'hook_event_name': 'SessionEnd', 'session_id': session_id, 'reason': 'other'})


@pytest.fixture
def popen_calls(monkeypatch):
    calls = []
    monkeypatch.setattr(subprocess, 'Popen', lambda argv, **kw: calls.append((argv, kw)))
    return calls


def test_session_end_spawns_detached_screen_grade(popen_calls):
    assert session_grade.handle_end(_end()) is None
    (argv, kw), = popen_calls
    assert argv[-6:] == ['grade', 'run', 'sess-1', '--tier', 'screen', '--no-distill']
    assert kw['start_new_session'] is True


def test_grade_on_end_respects_its_switch(popen_calls, monkeypatch):
    from lib.settings import settings
    monkeypatch.setattr(settings.grader, 'grade_on_session_end', False)
    session_grade.handle_end(_end())
    monkeypatch.setattr(settings.grader, 'grade_on_session_end', True)
    monkeypatch.setattr(settings.grader, 'enabled', False)
    session_grade.handle_end(_end())
    assert popen_calls == []


def test_handler_is_registered_on_session_end():
    h = next(h for h in REGISTRY if h.name == 'session_grade')
    assert h.events == ['SessionEnd']

