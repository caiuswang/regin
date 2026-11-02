"""Files hung off a row that outlives them — features, tasks, defects, comments.

The composer's problem here is the mirror of the bridge's. `BridgeAttachment`
holds bytes that have no prompt *yet* and are spent by the first one that
claims them; a pipeline row's attachments have a row to hang off from the
moment it exists, and they are re-read by every attempt. So nothing is claimed,
nothing is swept, and `idx` is a plain per-owner order rather than an
`[Image #N]` marker some text has to carry.

An attachment's `kind` is decided by its bytes: `sniff_media_type` (magic
bytes, not the name or a `Content-Type` a paste event claimed) recognising
png/jpeg/gif/webp makes it an `image`, anything else a `file`. Only images can
reach a model's context, so only they answer to the bridge composer's
`prompt_image_max_bytes` / `prompt_images_max_count`; a file answers to
`attachment_max_bytes`, and both to the per-owner `attachments_max_count`.

One `AttachmentSet` per owning table. The owners are separate tables rather
than one with a nullable owner column, because they differ in what the bytes
are FOR: a task's image is delivered with that task alone, a feature's is
fetched on demand by every slice cut from it, a defect's is evidence the
reporter saw, and a comment's belongs to that one comment.
"""

from __future__ import annotations

import base64
import hashlib
import mimetypes
import re
import tempfile
from pathlib import Path
from typing import NamedTuple, Optional

from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError

from lib.agent_bridge.attachments import sniff_media_type
from lib.orm import SessionLocal

KIND_IMAGE = "image"
KIND_FILE = "file"

# Attempts to win a free `idx` before giving up. Concurrency here is two
# browser tabs on one row, not a fleet.
_ALLOC_ATTEMPTS = 5
_NAME_MAX_BYTES = 255
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_SUMMARY_KEYS = ("id", "idx", "kind", "filename", "media_type", "byte_size")


class Checked(NamedTuple):
    """An upload that passed the ceilings. `filename` is None for an image
    that came without one — its name needs the `idx` it is given."""
    kind: str
    media_type: str
    filename: Optional[str]


class Fetched(NamedTuple):
    data: bytes
    media_type: str
    kind: str
    filename: str


def summarize(row) -> dict:
    """The metadata a page needs. Never the bytes — those are a separate GET,
    so a 50-row list does not carry a megabyte of base64."""
    return {key: getattr(row, key) for key in _SUMMARY_KEYS}


def sanitize_filename(raw) -> str:
    """The last path segment of `raw`, without control characters, cut to
    255 UTF-8 bytes with the extension kept. Empty when nothing usable is
    left."""
    name = _CONTROL.sub("", str(raw or ""))
    name = re.split(r"[/\\]", name)[-1].strip()
    if name in (".", ".."):
        return ""
    if len(name.encode("utf-8")) <= _NAME_MAX_BYTES:
        return name
    stem, dot, ext = name.rpartition(".")
    if not dot or len(ext.encode("utf-8")) > 32:
        stem, ext = name, ""
    suffix = f".{ext}" if ext else ""
    room = _NAME_MAX_BYTES - len(suffix.encode("utf-8"))
    cut = stem.encode("utf-8")[:room].decode("utf-8", "ignore")
    return cut + suffix


def image_filename(idx: int, media_type: str) -> str:
    return f"image-{idx}.{media_type.split('/', 1)[-1]}"


def _file_media_type(filename: str) -> str:
    return mimetypes.guess_type(filename, strict=False)[0] \
        or "application/octet-stream"


def check_usable(data: bytes, filename, held: list[str],
                 noun: str) -> Checked:
    """What `data` would be as one more attachment beside the `held` kinds of
    a `noun`, or ValueError with a sentence the operator can read.

    Callable before the owning row exists, so a caller attaching files to a
    row it is about to create can refuse the whole request up front.
    """
    from lib.settings import settings  # noqa: PLC0415

    if len(held) >= settings.attachments_max_count:
        raise ValueError(
            f"at most {settings.attachments_max_count} attachments per {noun}")
    name = sanitize_filename(filename) or None
    media_type = sniff_media_type(data)
    if media_type is not None:
        if len(data) > settings.prompt_image_max_bytes:
            raise ValueError(
                f"image is larger than {settings.prompt_image_max_bytes} bytes")
        if held.count(KIND_IMAGE) >= settings.prompt_images_max_count:
            raise ValueError(
                f"at most {settings.prompt_images_max_count} images per {noun}")
        return Checked(KIND_IMAGE, media_type, name)
    if name is None:
        raise ValueError("filename required")
    if len(data) > settings.attachment_max_bytes:
        raise ValueError(
            f"file is larger than {settings.attachment_max_bytes} bytes")
    return Checked(KIND_FILE, _file_media_type(name), name)


def write_file(noun: str, owner_id: int, idx: int, data: bytes,
               filename: str, out: Optional[str] = None) -> Path:
    """Write one attachment where a run can open it, and return the path.

    `<tmp>/regin-<noun>-attachments/<owner>-<idx>/<filename>` unless `out`
    names a file, so the same attachment asked for twice lands on the same
    path and keeps the name it was uploaded with.
    """
    target = (Path(out) if out else Path(tempfile.gettempdir())
              / f"regin-{noun}-attachments" / f"{owner_id}-{idx}"
              / (sanitize_filename(filename) or f"attachment-{idx}"))
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    return target


def b64_payload(row) -> dict:
    return {"media_type": row.media_type,
            "data_b64": base64.b64encode(row.bytes_).decode("ascii")}


class AttachmentSet:
    """The attachment table of one owning entity, named by `noun`."""

    def __init__(self, model, owner_model, owner_field: str, noun: str, log):
        self.model = model
        self.owner_model = owner_model
        self.owner_field = owner_field
        self.noun = noun
        self.log = log

    @property
    def _owner(self):
        return getattr(self.model, self.owner_field)

    def kinds_held(self, owner_id: int) -> list[str]:
        with SessionLocal() as session:
            return list(session.execute(
                select(self.model.kind)
                .where(self._owner == owner_id)).scalars().all())

    def check(self, owner_id: int, data: bytes, filename=None) -> Checked:
        return check_usable(data, filename, self.kinds_held(owner_id),
                            self.noun)

    def attach(self, owner_id: int, data: bytes,
               want_idx: Optional[int] = None, filename=None) -> dict:
        """Record `data` against `owner_id`. Raises ValueError with the
        reason.

        `want_idx` is a *proposal*, and exists for the composer case: bytes
        pasted before the row existed already have an `![](image:N)` or
        `[name](attachment:N)` reference written into the body at the caret,
        so the upload that finally lands them has to be able to ask for the N
        the text already names. A taken index falls back to the next free one
        rather than refusing — the allocator stays total, and a reference left
        pointing at nothing renders as visible text.
        """
        checked = self.check(owner_id, data, filename)
        row = self._insert_with_next_idx(owner_id, checked, data, want_idx)
        self.log.write(f"{self.noun}_attachment_attached",
                       **{self.owner_field: owner_id}, idx=row["idx"],
                       byte_size=row["byte_size"], kind=checked.kind,
                       media_type=checked.media_type)
        return row

    def _high_water(self, session, owner_id: int) -> int:
        """The highest `idx` ever issued to this owner, freed or not."""
        marked = session.execute(
            select(self.owner_model.attachment_high_water)
            .where(self.owner_model.id == owner_id)).scalar() or 0
        used = session.execute(
            select(func.max(self.model.idx)).where(self._owner == owner_id)
        ).scalar() or 0
        return max(marked, used)

    def _next_idx(self, session, owner_id: int) -> int:
        return self._high_water(session, owner_id) + 1

    def _free_idx(self, session, owner_id: int,
                  want_idx: Optional[int]) -> int:
        if want_idx is None or want_idx < 1:
            return self._next_idx(session, owner_id)
        taken = session.execute(
            select(self.model.id).where(self._owner == owner_id,
                                        self.model.idx == want_idx)
        ).scalars().first()
        spent = want_idx <= self._high_water(session, owner_id) and not taken
        return (self._next_idx(session, owner_id)
                if taken or spent else want_idx)

    def _row(self, owner_id: int, idx: int, checked: Checked, data: bytes):
        return self.model(
            **{self.owner_field: owner_id}, idx=idx, kind=checked.kind,
            filename=checked.filename
            or image_filename(idx, checked.media_type),
            media_type=checked.media_type, bytes_=data, byte_size=len(data),
            sha256=hashlib.sha256(data).hexdigest())

    def _raise_high_water(self, session, owner_id: int, idx: int) -> None:
        session.execute(
            update(self.owner_model)
            .where(self.owner_model.id == owner_id)
            .values(attachment_high_water=func.max(
                self.owner_model.attachment_high_water, idx)))

    def _insert_with_next_idx(self, owner_id: int, checked: Checked,
                              data: bytes,
                              want_idx: Optional[int] = None) -> dict:
        """Insert, taking `want_idx` when it is free and the next free `idx`
        otherwise.

        Reading the high-water mark and inserting are two statements and the
        edit sheet can be open in two tabs, so `UNIQUE(owner, idx)` is the real
        allocator — this just loses the race gracefully instead of turning a
        second paste into a 500. A proposal that loses that race is dropped on
        the retry, not re-proposed, or a permanently taken index would spin.
        """
        for _ in range(_ALLOC_ATTEMPTS):
            with SessionLocal() as session:
                idx = self._free_idx(session, owner_id, want_idx)
                want_idx = None
                row = self._row(owner_id, idx, checked, data)
                session.add(row)
                self._raise_high_water(session, owner_id, idx)
                try:
                    session.commit()
                except IntegrityError:
                    session.rollback()
                    continue
                session.refresh(row)
                return summarize(row)
        raise ValueError(
            "too many attachments being added at once — try again")

    def stage_in(self, session, owner_id: int, idx: int, data: bytes,
                 checked: Checked) -> None:
        """Add one already-checked attachment at `idx` to the caller's
        transaction, for an owner row created in that same transaction.

        No allocator: an owner nobody else can see yet has no taken index to
        lose a race to, and the caller's `idx` is the one its text already
        cites. The commit is the caller's, so the files land with the owner
        or not at all.
        """
        session.add(self._row(owner_id, idx, checked, data))
        self._raise_high_water(session, owner_id, idx)

    def list_for(self, owner_id: int) -> list[dict]:
        """This owner's attachments in `idx` order."""
        return self.summaries_for([owner_id]).get(owner_id, [])

    def summaries_for(self, owner_ids) -> dict[int, list[dict]]:
        """`{owner_id: [summary, …]}` for a whole page in one query.

        A per-row read would be an N+1 against a BLOB table — the bytes column
        is excluded here for the same reason.
        """
        ids = list(owner_ids)
        if not ids:
            return {}
        columns = [getattr(self.model, key) for key in _SUMMARY_KEYS]
        with SessionLocal() as session:
            rows = session.execute(
                select(self._owner, *columns)
                .where(self._owner.in_(ids))
                .order_by(self._owner, self.model.idx)
            ).all()
        out: dict[int, list[dict]] = {}
        for row in rows:
            out.setdefault(row[0], []).append(
                dict(zip(_SUMMARY_KEYS, row[1:])))
        return out

    def get_bytes(self, owner_id: int, idx: int) -> Optional[Fetched]:
        with SessionLocal() as session:
            row = session.execute(
                select(self.model).where(self._owner == owner_id,
                                         self.model.idx == idx)
            ).scalars().first()
        return (Fetched(row.bytes_, row.media_type, row.kind, row.filename)
                if row else None)

    def remove(self, owner_id: int, idx: int) -> bool:
        """Drop one attachment. False when there was nothing at that index.

        A freed `idx` is never reissued, whether it sat in the middle or at
        the top: the owner row's `attachment_high_water` outlives the file, so
        a reference already sitting in some prose keeps reading as detached
        instead of resolving to different bytes.
        """
        with SessionLocal() as session:
            result = session.execute(
                delete(self.model).where(self._owner == owner_id,
                                         self.model.idx == idx))
            session.commit()
        removed = bool(result.rowcount)
        if removed:
            self.log.write(f"{self.noun}_attachment_removed",
                           **{self.owner_field: owner_id}, idx=idx)
        return removed

    def payload_for(self, owner_id: int) -> list[dict]:
        """This owner's *images* as `runner._query_payload` wants them.

        `{media_type, data_b64}` per entry, in `idx` order — the shape the
        bridge composer's staged images are handed to a turn in. A `file`
        never rides a launch: a model cannot read arbitrary bytes, so the
        prompt names it and the run fetches it.
        """
        with SessionLocal() as session:
            rows = session.execute(
                select(self.model)
                .where(self._owner == owner_id,
                       self.model.kind == KIND_IMAGE)
                .order_by(self.model.idx)
            ).scalars().all()
        return [b64_payload(row) for row in rows]


def fetch_to_file(store, noun: str, owner_id: int, idx: int,
                  out: Optional[str] = None) -> Path:
    """Write attachment `idx` of `store`'s owner to disk (`write_file`), or
    LookupError naming the indices it does hold."""
    found = store.get_bytes(owner_id, idx)
    if found is None:
        held = ", ".join(str(r["idx"]) for r in store.list_for(owner_id))
        raise LookupError(f"{noun} #{owner_id} has no attachment {idx} "
                          f"(it has: {held or 'none'})")
    return write_file(noun, owner_id, idx, found.data, found.filename, out)
