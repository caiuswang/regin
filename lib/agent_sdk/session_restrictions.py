"""Keep historical restricted traces out of ordinary session operations."""

from sqlmodel import select

from lib.orm import SessionLocal
from lib.orm.models.agent_runs import AgentRunSession
from lib.orm.models.workbench import DiscussionTrace


def is_restricted(trace_id: str) -> bool:
    aliases = select(AgentRunSession.trace_id).where(
        AgentRunSession.cli_session_id == trace_id)
    restricted = select(DiscussionTrace.trace_id).where(
        (DiscussionTrace.trace_id == trace_id)
        | DiscussionTrace.trace_id.in_(aliases)).limit(1)
    with SessionLocal() as db:
        return db.exec(restricted).first() is not None
