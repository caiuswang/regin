"""Attachments on a captured idea — `agent_task_attachments`.

The storage, the ceilings and the `idx` discipline are `lib.attachments`;
this binds them to the task table. What is specific to a task is only where
the bytes go: its images ride attempts at *this* task as content blocks, its
files are named in the prompt and fetched with `regin task attachment`.
"""

from __future__ import annotations

from typing import Optional

from lib.activity_log import get_activity_logger
from lib.attachments import AttachmentSet, Fetched, summarize
from lib.orm.models.tasks import AgentTask, AgentTaskAttachment

log = get_activity_logger("tasks")

_attachments = AttachmentSet(
    AgentTaskAttachment, AgentTask, "task_id", "task", log)

__all__ = ["attach", "get_bytes", "list_for", "payload_for",
           "remove", "summaries_for", "summarize"]


def attach(task_id: int, data: bytes, want_idx: Optional[int] = None,
           filename: Optional[str] = None) -> dict:
    return _attachments.attach(task_id, data, want_idx, filename)


def list_for(task_id: int) -> list[dict]:
    return _attachments.list_for(task_id)


def summaries_for(task_ids) -> dict[int, list[dict]]:
    return _attachments.summaries_for(task_ids)


def get_bytes(task_id: int, idx: int) -> Optional[Fetched]:
    return _attachments.get_bytes(task_id, idx)


def remove(task_id: int, idx: int) -> bool:
    return _attachments.remove(task_id, idx)


def payload_for(task_id: int) -> list[dict]:
    return _attachments.payload_for(task_id)
