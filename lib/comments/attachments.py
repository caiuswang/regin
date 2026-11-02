"""Files posted with a comment — `comment_attachments`.

The storage, the ceilings and the `idx` discipline are `lib.attachments`;
this binds them to the comment table and adds what is specific to a comment:
it is written once, with its attachments, in one request.

So there is no attach-after-the-fact here. The browser stages pasted or
dropped bytes, writes `![](image:N)` or `[name](attachment:N)` at the caret
with an `N` it chose, and posts the body and the files together; `check_post`
refuses the whole comment before any row exists when one file is unusable or
the body cites an `N` the post did not carry.
"""

from __future__ import annotations

import re
from typing import NamedTuple, Optional

from sqlalchemy import and_, or_, select

from lib.activity_log import get_activity_logger
from lib.attachments import (
    KIND_IMAGE, AttachmentSet, Checked, Fetched, b64_payload, check_usable)
from lib.image_payload import decoded_image
from lib.orm import SessionLocal
from lib.orm.models.comments import Comment, CommentAttachment
from lib.refs.grammar import code_ranges

log = get_activity_logger("tasks")

_attachments = AttachmentSet(
    CommentAttachment, Comment, "comment_id", "comment", log)

_REF = re.compile(
    r"!\[[^\]\n]*\]\(image:([0-9]+)\)|\[[^\]\n]*\]\(attachment:([0-9]+)\)")

# Past SQLite's INTEGER range the insert fails after the thread is opened, so
# an out-of-range index has to be refused with the rest of the post.
_IDX_MAX = 2**31 - 1


class AttachmentsRejected(ValueError):
    """The post's attachments, or the body's citations of them, are
    unusable."""


class Staged(NamedTuple):
    idx: int
    data: bytes
    checked: Checked


def cited(body: str) -> set[int]:
    """Every `N` an `![](image:N)` or `[…](attachment:N)` outside code in
    `body` names."""
    code = code_ranges(body or "")
    return {int(m.group(1) or m.group(2)) for m in _REF.finditer(body or "")
            if not any(lo < m.end() and m.start() < hi for lo, hi in code)}


def _staged_idx(entry) -> int:
    raw = entry.get("idx") if isinstance(entry, dict) else None
    if not isinstance(raw, int) or isinstance(raw, bool) \
            or not 1 <= raw <= _IDX_MAX:
        raise AttachmentsRejected(
            f"each attachment needs an integer idx from 1 to {_IDX_MAX}")
    return raw


def _decoded(entry, held: list[str]) -> tuple[bytes, Checked]:
    try:
        data = decoded_image(entry)
        return data, check_usable(data, entry.get("filename"), held,
                                  "comment")
    except ValueError as exc:
        raise AttachmentsRejected(
            f"attachment {entry.get('idx')}: {exc}") from None


def check_post(body: str, attachments) -> list[Staged]:
    """One `Staged` per posted attachment, or AttachmentsRejected.

    Pure: nothing is written, so a refusal leaves no thread, comment or
    file behind. An attachment the body does not cite is accepted — it is
    shown under the text.
    """
    if attachments is None:
        attachments = []
    if not isinstance(attachments, list):
        raise AttachmentsRejected("attachments must be a list")
    staged: list[Staged] = []
    for entry in attachments:
        idx = _staged_idx(entry)
        if any(idx == seen.idx for seen in staged):
            raise AttachmentsRejected(f"attachment:{idx} is posted twice")
        data, checked = _decoded(entry, [s.checked.kind for s in staged])
        staged.append(Staged(idx, data, checked))
    missing = sorted(cited(body) - {s.idx for s in staged})
    if missing:
        names = ", ".join(f"attachment:{n}" for n in missing)
        raise AttachmentsRejected(
            f"the body cites {names}, which was not posted with the comment")
    return staged


def stage_in(session, comment_id: int, staged: list[Staged]) -> None:
    """Add `check_post`'s files to the transaction writing the comment."""
    for item in staged:
        _attachments.stage_in(session, comment_id, item.idx, item.data,
                              item.checked)


def summaries_for(comment_ids) -> dict[int, list[dict]]:
    return _attachments.summaries_for(comment_ids)


def views_for(comment_ids) -> dict[int, list[dict]]:
    """`{comment_id: [{idx, kind, filename, media_type, byte_size}, …]}` —
    what a comment carries in the API, the bytes being a separate GET."""
    keys = ("idx", "kind", "filename", "media_type", "byte_size")
    return {cid: [{k: item[k] for k in keys} for item in rows]
            for cid, rows in _attachments.summaries_for(comment_ids).items()}


def list_for(comment_id: int) -> list[dict]:
    return _attachments.list_for(comment_id)


def get_bytes(comment_id: int, idx: int) -> Optional[Fetched]:
    return _attachments.get_bytes(comment_id, idx)


def exists(comment_id: int) -> bool:
    with SessionLocal() as session:
        return session.get(Comment, comment_id) is not None


def payloads(pairs: list[tuple[int, int]]) -> list[dict]:
    """`{media_type, data_b64}` for each `(comment_id, idx)` that is an
    image, in the order given — the shape `AttachmentSet.payload_for` hands
    a launch."""
    if not pairs:
        return []
    with SessionLocal() as session:
        rows = session.execute(
            select(CommentAttachment).where(
                CommentAttachment.kind == KIND_IMAGE,
                or_(*(and_(CommentAttachment.comment_id == cid,
                           CommentAttachment.idx == idx)
                      for cid, idx in pairs)))).scalars().all()
    by_key = {(row.comment_id, row.idx): row for row in rows}
    return [b64_payload(by_key[key]) for key in pairs if key in by_key]


def delete_for_comments(session, comment_ids) -> None:
    """Remove these comments' attachments in the caller's transaction — the
    comment delete paths do not rely on `ON DELETE CASCADE`."""
    ids = list(comment_ids)
    if ids:
        session.execute(CommentAttachment.__table__.delete().where(
            CommentAttachment.comment_id.in_(ids)))
