from __future__ import annotations

import json
from datetime import datetime, timezone
import pytest
from sqlmodel import select
from lib.orm import SessionLocal
from lib.orm.models import Session, SessionSpan
from lib.orm.models.session_quota import SessionRetry
from lib.trace import session_quota as quota
from lib.trace import session_quota_retry as worker
from lib.trace.session_quota_detect import classify

STAMP = '2026-11-03T10:00:00+00:00'
LIMIT = "You've hit your 5-hour limit · resets 3:20 PM (Asia/Dubai)"


def seed(provider='claude', message=LIMIT):
    with SessionLocal() as db:
        db.add(Session(trace_id='quota-test', started_at=STAMP, last_seen=STAMP,
                       agent_type=provider))
        db.add(SessionSpan(trace_id='quota-test', span_id='prompt-1', name='prompt',
                           start_time=STAMP, attributes=json.dumps({'text': 'Continue'})))
        db.add(SessionSpan(trace_id='quota-test', span_id='limit-1', name='tool.failure',
                           start_time='2026-11-03T10:01:00+00:00',
                           attributes=json.dumps({'error': message})))
        db.commit()


@pytest.mark.parametrize('provider,text,kind', [
    ('claude', LIMIT, 'five_hour'),
    ('kimi', "You've reached your 5-hour usage limit", 'five_hour'),
    ('kimi', "You've reached your weekly (7-day) usage limit", 'weekly'),
    ('kimi', "You've reached your monthly usage limit", 'monthly'),
])
def test_provider_classification(provider, text, kind):
    assert classify(provider, text, STAMP)['limit_kind'] == kind


@pytest.mark.parametrize('text', [
    'QUOTA_EXHAUSTED',
    'Quota exceeded for this model',
    '429 rate limited',
    'HTTP 429',
    '429',
    'Rate limit error',
    '{"error":{"code":429}}',
    'RATE_LIMIT_EXCEEDED',
    'Too many requests',
])
def test_agy_limit_without_reset(text):
    assert classify('agy', text, STAMP) == {
        'limit_kind': 'other', 'reset_at': None, 'reset_timezone': None,
    }


def test_agy_reset_hint():
    text = 'QUOTA_EXHAUSTED: 429 rate limited · resets at 3:20 PM (Asia/Dubai)'
    assert classify('agy', text, STAMP) == {
        'limit_kind': 'other', 'reset_at': '2026-11-03T11:20:00+00:00',
        'reset_timezone': 'Asia/Dubai',
    }


@pytest.mark.parametrize('text', ['', 'connection reset', 'processed 429 tokens', '429 tokens processed', 'HTTP 4290'])
def test_agy_unrelated_text(text):
    assert classify('agy', text, STAMP) is None


def test_normalizes_reset_timezone():
    result = classify('claude', LIMIT, STAMP)
    assert result['reset_at'] == '2026-11-03T11:20:00+00:00'
    assert result['reset_timezone'] == 'Asia/Dubai'


def test_no_zone_no_reset():
    assert classify('claude', "You've hit your 5-hour limit resets 3pm", STAMP)['reset_at'] is None
    assert classify('codex', LIMIT, STAMP) is None
    assert classify('kimi', 'context_tokens=100 max_context_tokens=100', STAMP) is None


def test_requires_observed_recovery(tmp_db):
    seed()
    first = quota.refresh('quota-test')
    assert first['state'] == 'limited'
    assert quota.refresh('quota-test')['source_span_id'] == 'limit-1'
    with SessionLocal() as db:
        db.add(SessionSpan(trace_id='quota-test', span_id='success', name='assistant_response',
                           start_time='2026-11-04T10:00:00+00:00',
                           attributes=json.dumps({'text': 'Completed'}), status_code='OK'))
        db.commit()
    assert quota.refresh('quota-test')['state'] == 'reset'


def test_retry_opt_in_claim_once(tmp_db, monkeypatch):
    seed()
    quota.refresh('quota-test')
    assert worker.process_due(datetime(2027, 1, 1, tzinfo=timezone.utc)) == 0
    quota.consent('quota-test', True)
    quota.consent('quota-test', True)
    calls = []
    monkeypatch.setattr(worker, '_launch', lambda *args: calls.append(args[0].prompt))
    worker.process_due(datetime(2027, 1, 1, tzinfo=timezone.utc))
    worker.process_due(datetime(2027, 1, 1, tzinfo=timezone.utc))
    assert calls == ['Continue']
    assert quota.refresh('quota-test')['state'] == 'limited'
    assert quota.refresh('quota-test')['retry_state'] == 'attempting'
    with SessionLocal() as db:
        assert len(db.exec(select(SessionRetry)).all()) == 1


def test_cancelled_retry_never_runs(tmp_db, monkeypatch):
    seed()
    quota.consent('quota-test', True)
    quota.consent('quota-test', False)
    monkeypatch.setattr(worker, '_launch', lambda *args: pytest.fail('cancelled launch'))
    assert worker.process_due(datetime(2027, 1, 1, tzinfo=timezone.utc)) == 0


def test_no_auto_retry_without_reset_time(tmp_db):
    seed(message="You've hit your 5-hour limit")
    with pytest.raises(ValueError, match='known reset'):
        quota.consent('quota-test', True)


def test_retry_rejection_requires_fresh_incident(tmp_db, monkeypatch):
    seed()
    quota.consent('quota-test', True)
    monkeypatch.setattr(worker, '_launch', lambda *args: None)
    worker.process_due(datetime(2027, 1, 1, tzinfo=timezone.utc))
    with SessionLocal() as db:
        db.add(SessionSpan(trace_id='quota-test', span_id='limit-2', name='tool.failure',
                           start_time='2026-11-04T10:01:00+00:00',
                           attributes=json.dumps({'error': LIMIT})))
        db.commit()
    observed = quota.refresh('quota-test')
    assert observed['state'] == 'limited'
    assert observed['retry_consent'] == 'not_offered'
    assert observed['retry_state'] == 'none'
    assert worker.process_due(datetime(2027, 1, 1, tzinfo=timezone.utc)) == 0


def test_quota_api_validates_consent(flask_client):
    seed()
    response = flask_client.get('/api/sessions/quota-test/quota')
    assert response.json['state'] == 'limited'
    assert flask_client.put('/api/sessions/quota-test/quota', json={'enabled': 'true'}).status_code == 400
    assert flask_client.put('/api/sessions/quota-test/quota', json={'enabled': True}).json['retry_state'] == 'scheduled'


def test_rejects_unsupported_reset_date():
    assert classify('claude', LIMIT.replace('3:20 PM', 'on November 8'), STAMP)['reset_at'] is None


def test_alias_group_shares_one_quota_and_prompt(tmp_db):
    from lib.orm.models import AgentRun
    seed()
    with SessionLocal() as db:
        db.add(AgentRun(trace_id='sdk-quota', cli_session_id='quota-test'))
        db.add(Session(trace_id='sdk-quota', started_at=STAMP, last_seen=STAMP,
                       agent_type='claude'))
        db.add(SessionSpan(trace_id='sdk-quota', span_id='later-prompt', name='prompt',
                           start_time='2026-11-03T10:00:30+00:00',
                           attributes=json.dumps({'text': 'Preserved SDK prompt'})))
        db.commit()
    assert quota.refresh('sdk-quota')['trace_id'] == 'quota-test'
    assert quota.refresh('quota-test')['retry_prompt_id'] == 'later-prompt'
    quota.consent('sdk-quota', True)
    with SessionLocal() as db:
        retry = db.exec(select(SessionRetry)).one()
        assert retry.prompt == 'Preserved SDK prompt'
        assert retry.provider_session_id == 'quota-test'


def test_live_retry_submits_to_owned_session(tmp_db, monkeypatch):
    from lib.agent_sdk import registry, supervisor
    seed()
    quota.consent('quota-test', True)
    monkeypatch.setattr(registry, 'is_sdk_owned', lambda trace_id: True)
    calls = []
    monkeypatch.setattr(supervisor, 'send_prompt', lambda trace_id, prompt: (
        calls.append((trace_id, prompt)) or (True, 'queued')))
    monkeypatch.setattr(supervisor, 'launch', lambda *a, **k: pytest.fail('new launch'))
    worker.process_due(datetime(2027, 1, 1, tzinfo=timezone.utc))
    assert calls == [('quota-test', 'Continue')]


def test_same_timestamp_response_does_not_clear_limit(tmp_db):
    seed()
    with SessionLocal() as db:
        db.add(SessionSpan(trace_id='quota-test', span_id='same-time', name='assistant_response',
                           start_time='2026-11-03T10:01:00+00:00',
                           attributes=json.dumps({'text': 'Completed'}), status_code='OK'))
        db.commit()
    assert quota.refresh('quota-test')['state'] == 'limited'


def test_rejects_suffix_reset_date():
    text = LIMIT.replace('PM (', 'PM on November 10 (')
    assert classify('claude', text, STAMP)['reset_at'] is None


def test_assistant_fallback_cannot_replace_failure_incident(tmp_db):
    seed()
    quota.consent('quota-test', True)
    with SessionLocal() as db:
        db.add(SessionSpan(trace_id='quota-test', span_id='fallback', name='assistant_response',
                           start_time='2026-11-03T10:01:01+00:00',
                           attributes=json.dumps({'text': LIMIT}), status_code='OK'))
        db.commit()
    observed = quota.refresh('quota-test')
    assert observed['source_span_id'] == 'limit-1'
    assert observed['retry_state'] == 'scheduled'
    assert observed['retry_consent'] == 'enabled'
