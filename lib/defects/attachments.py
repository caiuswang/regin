"""Attachments on a defect — `defect_attachments`.

The storage, the ceilings and the `idx` discipline are `lib.attachments`;
this binds them to the defect table.

What is specific to a defect is that nothing delivers these bytes to a model.
They are evidence of what the reporter saw, listed by name in a fix task's
prompt and fetched with `regin defects attachment <D> <N>`.
"""

from __future__ import annotations

from typing import Optional

from lib.activity_log import get_activity_logger
from lib.attachments import AttachmentSet, Fetched, summarize
from lib.orm.models.defects import Defect, DefectAttachment

log = get_activity_logger("defects")

_attachments = AttachmentSet(
    DefectAttachment, Defect, "defect_id", "defect", log)

__all__ = ["attach", "get_bytes", "list_for",
           "remove", "summaries_for", "summarize"]


def attach(defect_id: int, data: bytes, want_idx: Optional[int] = None,
           filename: Optional[str] = None) -> dict:
    return _attachments.attach(defect_id, data, want_idx, filename)


def list_for(defect_id: int) -> list[dict]:
    return _attachments.list_for(defect_id)


def summaries_for(defect_ids) -> dict[int, list[dict]]:
    return _attachments.summaries_for(defect_ids)


def get_bytes(defect_id: int, idx: int) -> Optional[Fetched]:
    return _attachments.get_bytes(defect_id, idx)


def remove(defect_id: int, idx: int) -> bool:
    return _attachments.remove(defect_id, idx)
