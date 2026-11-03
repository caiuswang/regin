"""One-shot quota retry worker on the shared scheduler wake loop."""
from __future__ import annotations

from datetime import datetime, timezone
from sqlalchemy import update, func
from sqlmodel import select
from lib.activity_log import get_activity_logger
from lib.orm import SessionLocal
from lib.orm.models import Session as TraceSession
from lib.orm.models.session_quota import SessionQuota, SessionRetry

log = get_activity_logger('trace_ingest')


def earliest() -> datetime | None:
    with SessionLocal() as db:
        value = db.exec(select(func.min(SessionRetry.run_at)).where(
            SessionRetry.status == 'scheduled')).one()
    return datetime.fromisoformat(value) if value else None


def _launch(retry, quota, source):
    from pathlib import Path
    from lib.agent_sdk import supervisor, registry
    from lib.agent_bridge import delivery
    from lib.features.archive import refuse_archived_session
    refuse_archived_session(retry.trace_id)
    if registry.is_sdk_owned(retry.trace_id):
        queued, detail = supervisor.send_prompt(retry.trace_id, retry.prompt)
        if not queued:
            raise ValueError(detail)
        return retry.trace_id
    if delivery.session_is_live(retry.provider_session_id):
        raise ValueError("Session is still live in a terminal; retry manually")
    from lib.providers.registry import build_provider
    from lib.settings import settings
    provider = build_provider(quota.provider)
    runner = provider.channel_launcher()
    params = dict(cwd=source.cwd, model=source.model or '',
                  resume=retry.provider_session_id)
    if runner:
        provider.prepare_workspace(Path(source.cwd or settings.project_root).resolve())
        return supervisor.launch_channel(runner, retry.prompt, **params)
    return supervisor.launch(retry.prompt, trace_id=retry.trace_id, **params)


def _attempt(retry_id):
    with SessionLocal() as db:
        claimed = db.execute(update(SessionRetry).where(SessionRetry.id == retry_id)
                             .where(SessionRetry.status == 'scheduled')
                             .values(status='claiming')).rowcount
        if not claimed:
            db.rollback()
            return
        retry = db.get(SessionRetry, retry_id)
        quota = db.get(SessionQuota, retry.trace_id)
        source = db.get(TraceSession, retry.trace_id)
        if quota.state != 'limited' or quota.source_span_id != retry.limit_span_id:
            retry.status = 'cancelled'
            db.add(retry)
            db.commit()
            return
        quota.retry_state = 'attempting'
        db.add(quota)
        db.commit()
        try:
            _launch(retry, quota, source)
            log.write('quota_retry_launched', trace_id=retry.trace_id, retry_id=retry.id)
        except Exception as exc:
            retry.status = 'limited'
            quota.retry_state = 'none'
            quota.retry_error = str(exc)
            db.add(retry)
            db.add(quota)
            db.commit()
            log.error('quota_retry_launch_failed', retry_id=retry.id, exc_info=True)


def process_due(now: datetime | None = None):
    now = now or datetime.now(timezone.utc)
    with SessionLocal() as db:
        ids = db.exec(select(SessionRetry.id).where(SessionRetry.status == 'scheduled')
                      .where(SessionRetry.run_at <= now.isoformat())).all()
    for retry_id in ids:
        _attempt(retry_id)
    return len(ids)
