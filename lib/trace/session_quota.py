"""Persist quota observations from provider trace events."""
from __future__ import annotations

import json
from datetime import datetime
from sqlmodel import select
from sqlalchemy import text
from lib.activity_log import get_activity_logger
from lib.orm import SessionLocal
from lib.orm.models import Session as TraceSession, SessionSpan
from lib.orm.models.session_quota import SessionQuota, SessionRetry
from lib.providers.base import provider_for_agent_type
from lib.trace.session_quota_detect import classify

log = get_activity_logger('trace_ingest')


def _attrs(span):
    try:
        return json.loads(span.attributes)
    except (ValueError, TypeError):
        return {}


def _later(stamp, earlier):
    try:
        return datetime.fromisoformat(stamp.replace('Z', '+00:00')) > datetime.fromisoformat(
            earlier.replace('Z', '+00:00'))
    except (ValueError, TypeError):
        return False


def _observe(value, spans):
    prompt_id = None
    failure_prompt = None
    for span in spans:
        attrs = _attrs(span)
        if attrs.get('agent_id') or span.agent_id:
            continue
        if span.name in ('user.prompt', 'turn.prompt', 'prompt'):
            prompt_id = span.span_id
        message = attrs.get('error') if span.name == 'tool.failure' else (
            attrs.get('text') if span.name == 'assistant_response' else None)
        signal = classify(value.provider, message, span.start_time) if isinstance(message, str) else None
        if signal:
            if (span.name == 'assistant_response' and value.state == 'limited'
                    and failure_prompt == prompt_id):
                continue
            if span.name == 'tool.failure':
                failure_prompt = prompt_id
            value.state = 'limited'
            value.source_span_id = span.span_id
            value.detected_at = span.start_time
            value.retry_prompt_id = prompt_id
            for key, field in signal.items():
                setattr(value, key, field)
        elif (span.name == 'assistant_response' and message
              and span.status_code == 'OK' and not attrs.get('is_error')):
            if value.state == 'limited' and _later(span.start_time, value.detected_at):
                value.state = 'reset'


def _settle_retries(db, value):
    retries = db.exec(select(SessionRetry).where(SessionRetry.trace_id == value.trace_id)
                      .where(SessionRetry.status.in_(['scheduled', 'claiming']))).all()
    for retry in retries:
        if value.state == 'reset':
            retry.status = 'resolved'
            value.retry_state = 'none'
        elif retry.limit_span_id != value.source_span_id:
            retry.status = 'limited' if retry.status == 'claiming' else 'cancelled'
            value.retry_state = 'none'
        db.add(retry)


def _group(trace_id):
    from lib.orm.engine import get_connection
    from lib.trace.alias import trace_group
    conn = get_connection()
    try:
        return trace_group(conn, trace_id)
    finally:
        conn.close()


def refresh(trace_id: str) -> dict | None:
    group = _group(trace_id)
    trace_id = group[0]
    with SessionLocal() as db:
        db.execute(text('BEGIN IMMEDIATE'))
        source = db.get(TraceSession, trace_id)
        if source is None:
            source = next((db.get(TraceSession, item) for item in group
                           if db.get(TraceSession, item) is not None), None)
        if source is None:
            return None
        provider = provider_for_agent_type(source.agent_type).provider_id
        spans = db.exec(select(SessionSpan).where(SessionSpan.trace_id.in_(group))
                        .where(SessionSpan.name.in_(["prompt", "turn.prompt", "user.prompt",
                                                     "tool.failure", "assistant_response"]))
                        .order_by(SessionSpan.start_time, SessionSpan.id)).all()
        current = db.get(SessionQuota, trace_id)
        value = SessionQuota(trace_id=trace_id, provider=provider, model=source.model)
        _observe(value, spans)
        if current and current.source_span_id == value.source_span_id:
            for key in ('retry_consent', 'retry_state', 'retry_error'):
                setattr(value, key, getattr(current, key))
        if current:
            for key, field in value.model_dump().items():
                setattr(current, key, field)
            value = current
        db.add(value)
        _settle_retries(db, value)
        db.commit()
        return value.model_dump()


def refresh_batch(trace_ids):
    for trace_id in trace_ids:
        refresh(trace_id)


def consent(trace_id: str, enabled: bool) -> dict:
    value = refresh(trace_id)
    if value is None:
        raise ValueError('Session not found')
    trace_id = value['trace_id']
    with SessionLocal() as db:
        db.execute(text('BEGIN IMMEDIATE'))
        quota = db.get(SessionQuota, trace_id)
        retry = db.exec(select(SessionRetry).where(SessionRetry.trace_id == trace_id)
                        .where(SessionRetry.limit_span_id == quota.source_span_id)).first()
        if not enabled:
            if retry and retry.status == 'claiming':
                raise ValueError('The retry has already been claimed')
            if retry and retry.status == 'scheduled':
                retry.status = 'cancelled'
                db.add(retry)
            quota.retry_consent = 'cancelled' if retry else 'declined'
            quota.retry_state = 'none'
        else:
            _schedule(db, quota, retry)
        db.add(quota)
        db.commit()
    from lib.tasks.schedules import WAKE
    WAKE.set()
    log.write('quota_retry_consent', trace_id=trace_id, enabled=enabled)
    return refresh(trace_id)


def _schedule(db, quota, retry):
    if retry:
        if retry.status == 'scheduled':
            return
        raise ValueError('This limit incident already has a retry; wait for a new provider limit signal')
    if quota.state != 'limited' or not quota.reset_at:
        raise ValueError('Automatic retry requires a limited session with a known reset time')
    prompt = db.exec(select(SessionSpan).where(SessionSpan.trace_id.in_(_group(quota.trace_id)))
                     .where(SessionSpan.span_id == quota.retry_prompt_id)).first()
    text = _attrs(prompt).get('text') if prompt else None
    if not text:
        raise ValueError('The blocked prompt is unavailable')
    provider_session_id = quota.trace_id
    db.add(SessionRetry(trace_id=quota.trace_id, provider_session_id=provider_session_id,
                        prompt=text, run_at=quota.reset_at, run_timezone=quota.reset_timezone,
                        limit_span_id=quota.source_span_id))
    quota.retry_consent = 'enabled'
    quota.retry_state = 'scheduled'
