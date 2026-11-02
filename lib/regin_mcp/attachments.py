"""Attachment tools: attach, remove and fetch the files a feature, task or
defect carries — the same `AttachmentSet` rows the web composer writes. A
comment's attachments can be fetched but not attached: a comment is written
once, by its author, with its files in the same post.

A feature's or task's attachment is cited from its body — an image as
`![](image:N)`, any other file as `[name](attachment:N)` — so attaching one
can also place that reference; a defect's attachment is evidence on its row
and is never referenced from the symptom.
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal, Optional

from lib.regin_mcp import _common

Owner = Literal["feature", "task", "defect"]
ReadOwner = Literal["feature", "task", "defect", "comment"]
Place = Literal["append", "none"]

_CITED = ("feature", "task")


def _store(owner: str):
    if owner == "feature":
        from lib.features import attachments
    elif owner == "comment":
        from lib.comments import attachments
    elif owner == "task":
        from lib.tasks import attachments
    else:
        from lib.defects import attachments
    return attachments


def _require_comment(comment_id: int) -> None:
    from lib.comments import attachments
    if not attachments.exists(comment_id):
        raise ValueError(f"no comment {comment_id}")


def _require_owner(owner: str, owner_id: int) -> None:
    {"feature": _common.feature, "task": _common.task,
     "defect": _common.defect, "comment": _require_comment}[owner](owner_id)


def _read_input(path: Optional[str], data_b64: Optional[str]) -> bytes:
    from lib.image_payload import decoded_image
    if (path is None) == (data_b64 is None):
        raise ValueError("path, data_b64: give exactly one of them")
    if data_b64 is not None:
        return decoded_image({"data_b64": data_b64})
    try:
        return Path(path).expanduser().read_bytes()
    except OSError as exc:
        raise ValueError(f"path: cannot read {path!r} ({exc.strerror})") from None


def _body(owner: str, owner_id: int) -> str:
    if owner == "feature":
        return _common.feature(owner_id).body or ""
    return _common.task(owner_id).get("body") or ""


def _write_body(owner: str, owner_id: int, body: str) -> None:
    if owner == "feature":
        from lib.features import store
        store.set_body(owner_id, body)
        return
    from lib.tasks import capture, store
    store.update_task(owner_id, capture.parse_update({"body": body}))


def _place_ref(owner: str, owner_id: int, ref: str) -> bool:
    body = _body(owner, owner_id)
    if ref in body:
        return False
    sep = "" if not body or body.endswith("\n") else "\n"
    _write_body(owner, owner_id, f"{body}{sep}{ref}\n")
    return True


def reference(row: dict) -> str:
    """How a body cites `row`: a picture for an image, a link for a file."""
    if row["kind"] == "image":
        return f"![](image:{row['idx']})"
    return f"[{row['filename']}](attachment:{row['idx']})"


def attach_bytes(owner: str, owner_id: int, data: bytes,
                 idx: Optional[int] = None, place: str = "append",
                 filename: Optional[str] = None) -> dict:
    """Attach `data` and, for a cited owner, place its reference per `place`.

    A reference the body cannot take (it would overflow the body's cap) undoes
    the attach, so a refusal never leaves an orphan file behind.
    """
    from lib.image_payload import wanted_idx
    store = _store(owner)
    try:
        row = store.attach(owner_id, data, wanted_idx({"idx": idx}), filename)
    except ValueError as exc:
        raise ValueError(f"attachment: {exc}") from None
    ref = reference(row) if owner in _CITED else None
    placed = False
    if ref and place == "append":
        try:
            placed = _place_ref(owner, owner_id, ref)
        except ValueError as exc:
            store.remove(owner_id, row["idx"])
            raise _common.refused(exc, "body") from None
    return {"idx": row["idx"], "kind": row["kind"],
            "filename": row["filename"], "media_type": row["media_type"],
            "byte_size": row["byte_size"], "ref": ref, "placed": placed,
            "requested_idx": idx}


def read_paths(owner: str, paths) -> list[tuple[bytes, str]]:
    """`(bytes, filename)` for every file in `paths`, each checked as an
    attachment the new `owner` row could take — run before that row is
    created, so a bad path refuses the whole call instead of leaving a row
    behind that a retry would duplicate."""
    from lib.attachments import check_usable
    out: list[tuple[bytes, str]] = []
    held: list[str] = []
    for path in paths or ():
        data = _read_input(path, None)
        name = Path(path).name
        try:
            held.append(check_usable(data, name, held, owner).kind)
        except ValueError as exc:
            raise ValueError(f"attachment_paths: {path}: {exc}") from None
        out.append((data, name))
    return out


def attach_all(owner: str, owner_id: int, blobs) -> list[dict]:
    return [attach_bytes(owner, owner_id, data, filename=name)
            for data, name in blobs]


def attachment_attach(owner: Owner, owner_id: int, path: Optional[str] = None,
                      data_b64: Optional[str] = None,
                      filename: Optional[str] = None,
                      idx: Optional[int] = None,
                      place: Place = "append") -> dict:
    """Attach one file to a feature, task or defect. Images (png, jpeg, gif,
    webp — recognised by their bytes) become `kind="image"`; anything else is
    `kind="file"`.

    On a feature or task, `place="append"` appends the reference to the body
    — `![](image:N)` for an image, `[filename](attachment:N)` for a file —
    unless the body already holds it; `"none"` leaves the body alone (the
    `ref` is still returned). A defect's attachment sits on its row — `ref`
    is null and the symptom is never touched.

    Args:
        owner: feature, task or defect.
        owner_id: The owning row's id.
        path: A local file to read. Give exactly one of path / data_b64.
        data_b64: The bytes, base64-encoded.
        filename: The stored name. Defaults to the path's basename; required
            for a non-image given as data_b64.
        idx: The N you want — e.g. the N a body already cites. A proposal: if
            it is taken or was used before, the next free N is issued and
            `requested_idx` differs from the returned `idx`.
        place: append (default) or none.
    """
    _require_owner(owner, owner_id)
    data = _read_input(path, data_b64)
    if filename is None and path is not None:
        filename = Path(path).name
    return attach_bytes(owner, owner_id, data, idx, place, filename)


def attachment_remove(owner: Owner, owner_id: int, idx: int) -> dict:
    """Detach one attachment. Its N is never reissued, so a reference to it
    in a body reads as detached rather than as a different file.

    Args:
        owner: feature, task or defect.
        owner_id: The owning row's id.
        idx: The attachment's N.
    """
    _require_owner(owner, owner_id)
    if not _store(owner).remove(owner_id, idx):
        raise ValueError(f"idx: {owner} {owner_id} has no attachment {idx}")
    return {"removed": True, "idx": idx}


def attachment_get(owner: ReadOwner, owner_id: int, idx: int):
    """One attachment, written to a local file whose path is returned. An
    image is also returned as the picture itself.

    Args:
        owner: feature, task, defect or comment (a `<followup>` line names
            the comment id of an attachment that was not sent with the
            launch).
        owner_id: The owning row's id.
        idx: The attachment's N.
    """
    from mcp.server.fastmcp import Image
    from lib.attachments import write_file
    _require_owner(owner, owner_id)
    store = _store(owner)
    found = store.get_bytes(owner_id, idx)
    if found is None:
        held = ", ".join(str(r["idx"]) for r in store.list_for(owner_id))
        raise ValueError(f"idx: {owner} {owner_id} has no attachment {idx} "
                         f"(it has: {held or 'none'})")
    path = write_file(owner, owner_id, idx, found.data, found.filename)
    meta = {"idx": idx, "kind": found.kind, "filename": found.filename,
            "media_type": found.media_type, "byte_size": len(found.data),
            "path": str(path)}
    if found.kind != "image":
        return meta
    return [Image(data=found.data,
                  format=found.media_type.split("/", 1)[-1]), meta]


TOOLS = (attachment_attach, attachment_remove, attachment_get)
