"""The image a Read span's `tool_output` holds.

Claude's Read answers an image with content blocks rather than text. Only the
SDK stream records them, so on a run traced twice the row the session serves
(the hook's) has no bytes of its own: they sit on its twin under the run's `sdk-`
id, reachable by `tool_use_id`.
"""

from __future__ import annotations

import base64
import binascii
import json
from dataclasses import dataclass

from sqlalchemy import func
from sqlmodel import select

from lib.orm import SessionLocal
from lib.orm.models import SessionSpan
from lib.trace.codex_artifacts import image_mime


@dataclass(frozen=True)
class SpanImage:
    data: bytes
    mime: str


def _base64_payload(block) -> str | None:
    if not isinstance(block, dict) or block.get("type") != "image":
        return None
    source = block.get("source")
    if not isinstance(source, dict) or source.get("type") != "base64":
        return None
    data = source.get("data")
    return data if isinstance(data, str) and data else None


def decode_image(tool_output) -> SpanImage | None:
    """The first image block, typed by its bytes: the block's `media_type` and
    the file's extension both disagree with them on a real Read (a `.png` the
    harness re-encoded as JPEG), and SVG never qualifies as an inline image."""
    if not isinstance(tool_output, list):
        return None
    payload = next(filter(None, map(_base64_payload, tool_output)), None)
    if payload is None:
        return None
    try:
        raw = base64.b64decode(payload, validate=True)
    except (binascii.Error, ValueError):
        return None
    mime = image_mime(raw)
    return SpanImage(raw, mime) if mime else None


def twin_image(group: list[str], tool_use_id) -> SpanImage | None:
    """The image another writer's row recorded for the same tool call."""
    if not isinstance(tool_use_id, str) or not tool_use_id:
        return None
    with SessionLocal() as session:
        rows = session.exec(
            select(SessionSpan.attributes)
            .where(SessionSpan.trace_id.in_(group))
            .where(SessionSpan.name == "tool.Read")
            .where(func.json_extract(SessionSpan.attributes, "$.tool_use_id")
                   == tool_use_id)
        ).all()
    for raw in rows:
        image = decode_image(_attrs(raw).get("tool_output"))
        if image is not None:
            return image
    return None


def _attrs(raw: str | None) -> dict:
    try:
        attrs = json.loads(raw or "{}")
    except ValueError:
        return {}
    return attrs if isinstance(attrs, dict) else {}
