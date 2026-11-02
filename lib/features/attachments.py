"""Attachments on a feature — `feature_attachments`.

The storage, the ceilings and the `idx` discipline are `lib.attachments`;
this binds them to the feature table.

What is specific to a feature is the delivery: these bytes are never attached
to a run's launch, nor copied onto the slices when the spec is transcribed.
The spec cites them as `![](image:N)` / `[name](attachment:N)`, the prompt
lists them by name, and a run that needs one fetches it
(`regin feature attachment <F> <N>`) — so a corrected mockup reaches every
slice already cut, and a run that never opens a file never pays for it.
"""

from __future__ import annotations

from typing import Optional

from lib.activity_log import get_activity_logger
from lib.attachments import AttachmentSet, Fetched, summarize
from lib.orm.models.features import Feature, FeatureAttachment

log = get_activity_logger("features")

_attachments = AttachmentSet(
    FeatureAttachment, Feature, "feature_id", "feature", log)

__all__ = ["attach", "get_bytes", "list_for", "payload_for",
           "remove", "summaries_for", "summarize"]


def attach(feature_id: int, data: bytes, want_idx: Optional[int] = None,
           filename: Optional[str] = None) -> dict:
    return _attachments.attach(feature_id, data, want_idx, filename)


def list_for(feature_id: int) -> list[dict]:
    return _attachments.list_for(feature_id)


def summaries_for(feature_ids) -> dict[int, list[dict]]:
    return _attachments.summaries_for(feature_ids)


def get_bytes(feature_id: int, idx: int) -> Optional[Fetched]:
    return _attachments.get_bytes(feature_id, idx)


def remove(feature_id: int, idx: int) -> bool:
    return _attachments.remove(feature_id, idx)


def payload_for(feature_id: int) -> list[dict]:
    return _attachments.payload_for(feature_id)
