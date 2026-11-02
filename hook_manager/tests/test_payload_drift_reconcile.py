"""Drift findings converge on the schemas: envelope keys, alias twins,
loosened types, and the reconcile pass that closes covered pending rows."""

from __future__ import annotations

import sqlite3

import pytest

from hook_manager.core import _normalize_payload
import lib.orm.engine as _engine
from lib.trace.payload_validation import _load_schema, validate, validate_event


@pytest.fixture(autouse=True)
def _fresh_schemas(tmp_path, monkeypatch):
    from lib.settings import settings
    monkeypatch.setattr(settings, 'payload_schemas_overlay_dir', str(tmp_path / 'overlay'))
    _load_schema.cache_clear()
    yield
    _load_schema.cache_clear()


def _bash(**response) -> dict:
    return _normalize_payload({
        'hook_event_name': 'PostToolUse', 'tool_name': 'Bash',
        'session_id': 's', 'scratchpad_dir': '/tmp/x/scratchpad',
        'tool_input': {'command': 'ls'},
        'tool_response': {'stdout': '', **response},
    })


def test_scratchpad_dir_is_envelope_on_both_axes():
    assert validate('Bash', _bash()) == []
    assert validate_event('Stop', {'hook_event_name': 'Stop', 'scratchpad_dir': '/tmp/x'}) == []


def test_camel_and_snake_twin_report_one_snake_finding():
    findings = validate('Bash', _bash(fooBarBaz={'a': 1}))
    assert [f.field_path for f in findings] == ['tool_response.foo_bar_baz']


def test_new_bash_response_fields_are_known():
    payload = _bash(bashEditDiff={'files': []}, staleReadFileStateHint='x',
                    backgroundEndsWithFinalResponse=True)
    assert validate('Bash', payload) == []


@pytest.mark.parametrize('tool', ['Artifact', 'DesignSync', 'EnterWorktree', 'ListAgents',
                                  'SendUserFile', 'EnterPlanMode', 'ExitWorktree'])
def test_new_claude_tools_have_schemas(tool):
    payload = {'hook_event_name': 'PostToolUse', 'tool_name': tool,
               'tool_input': {'anything': 1}, 'tool_response': {'whatever': 2}}
    assert validate(tool, payload) == []


def test_structured_output_accepts_bare_string_response():
    payload = {'hook_event_name': 'PostToolUse', 'tool_name': 'StructuredOutput',
               'tool_input': {}, 'tool_response': 'Structured output provided successfully'}
    assert validate('StructuredOutput', payload) == []


def test_precompact_accepts_null_custom_instructions():
    payload = {'hook_event_name': 'PreCompact', 'trigger': 'auto', 'custom_instructions': None}
    assert validate_event('PreCompact', payload) == []


# ── reconcile_pending ───────────────────────────────────────────────


@pytest.fixture
def drift_db():
    conn = sqlite3.connect(_engine.DB_PATH)
    conn.execute('DELETE FROM payload_schema_drift')
    conn.commit()
    yield conn
    conn.execute('DELETE FROM payload_schema_drift')
    conn.commit()
    conn.close()


def _seed(conn, tool, kind, path, sample='"v"', subject='tool', version='2.1.300'):
    conn.execute(
        "INSERT INTO payload_schema_drift (agent, subject_kind, tool_name, drift_kind,"
        " field_path, sample_value, claude_version) VALUES ('claude', ?, ?, ?, ?, ?, ?)",
        (subject, tool, kind, path, sample, version))
    conn.commit()


def _rows(conn):
    return sorted(conn.execute(
        'SELECT tool_name, drift_kind, field_path, status FROM payload_schema_drift').fetchall())


def test_reconcile_ratifies_rows_the_schemas_now_cover(drift_db):
    from lib.trace.payload_drift_store import reconcile_pending
    _seed(drift_db, 'Bash', 'unknown_field', 'scratchpad_dir')
    _seed(drift_db, 'Artifact', 'unknown_tool', '(root)')
    _seed(drift_db, 'StructuredOutput', 'type_mismatch', 'tool_response',
          sample='"Structured output provided successfully"')
    _seed(drift_db, 'PreCompact', 'type_mismatch', 'custom_instructions',
          sample='null', subject='hook_event')
    _seed(drift_db, 'Bash', 'unknown_field', 'tool_response.never_declared_anywhere')

    result = reconcile_pending()

    assert result == {'checked': 5, 'folded': 0, 'ratified': 4, 'pending': 1}
    assert _rows(drift_db) == [
        ('Artifact', 'unknown_tool', '(root)', 'ratified'),
        ('Bash', 'unknown_field', 'scratchpad_dir', 'ratified'),
        ('Bash', 'unknown_field', 'tool_response.never_declared_anywhere', 'pending'),
        ('PreCompact', 'type_mismatch', 'custom_instructions', 'ratified'),
        ('StructuredOutput', 'type_mismatch', 'tool_response', 'ratified'),
    ]


def test_reconcile_folds_camel_twin_into_snake_row(drift_db):
    from lib.trace.payload_drift_store import reconcile_pending
    _seed(drift_db, 'Bash', 'unknown_field', 'tool_response.someNewThing')
    _seed(drift_db, 'Bash', 'unknown_field', 'tool_response.some_new_thing')
    _seed(drift_db, 'Bash', 'unknown_field', 'tool_response.otherNewThing')

    result = reconcile_pending()

    assert result['folded'] == 2
    assert _rows(drift_db) == [
        ('Bash', 'unknown_field', 'tool_response.other_new_thing', 'pending'),
        ('Bash', 'unknown_field', 'tool_response.some_new_thing', 'pending'),
    ]


def test_reconcile_keeps_truncated_type_sample_pending(drift_db):
    from lib.trace.payload_drift_store import reconcile_pending
    _seed(drift_db, 'Bash', 'type_mismatch', 'tool_input.command', sample='{"a": "b…')
    assert reconcile_pending()['pending'] == 1


def test_versionless_finding_bumps_instead_of_inserting(drift_db, monkeypatch):
    from lib.trace import payload_drift_store as store
    from lib.trace.payload_validation import DriftFinding
    monkeypatch.setattr(store, '_client_version_for', lambda agent: None)
    finding = DriftFinding(agent='kimi', tool_name='Bash', drift_kind='unknown_field',
                           field_path='tool_input.y', expected=None, actual_sample='1')
    store.record_findings([finding], {})
    store.record_findings([finding], {})
    assert drift_db.execute(
        'SELECT COUNT(*), SUM(occurrence_count) FROM payload_schema_drift').fetchone() == (1, 2)


def test_reconcile_merges_versionless_duplicates(drift_db):
    from lib.trace.payload_drift_store import reconcile_pending
    for _ in range(3):
        _seed(drift_db, 'Bash', 'unknown_field', 'tool_response.never_declared', version=None)
    result = reconcile_pending()
    assert result['folded'] == 2
    assert drift_db.execute(
        'SELECT COUNT(*), SUM(occurrence_count) FROM payload_schema_drift').fetchone() == (1, 3)
