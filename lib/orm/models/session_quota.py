"""Observed account limits and consented one-shot session retries."""
from __future__ import annotations

from typing import Optional
from sqlalchemy import UniqueConstraint
from sqlmodel import Field
from lib.orm.base import Base


class SessionQuota(Base, table=True):
    __tablename__ = 'session_quotas'
    trace_id: str = Field(primary_key=True)
    state: str = 'unknown'
    provider: Optional[str] = None
    model: Optional[str] = None
    limit_kind: Optional[str] = None
    reset_at: Optional[str] = None
    reset_timezone: Optional[str] = None
    source_span_id: Optional[str] = None
    detected_at: Optional[str] = None
    retry_consent: str = 'not_offered'
    retry_state: str = 'none'
    retry_prompt_id: Optional[str] = None
    retry_error: Optional[str] = None


class SessionRetry(Base, table=True):
    __tablename__ = 'session_retries'
    __table_args__ = (UniqueConstraint('trace_id', 'limit_span_id'),)
    id: Optional[int] = Field(default=None, primary_key=True)
    trace_id: str = Field(index=True)
    provider_session_id: str
    prompt: str
    run_at: str = Field(index=True)
    run_timezone: str
    status: str = 'scheduled'
    limit_span_id: str
    attempt: int = 1
