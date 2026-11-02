"""The HTTP halves every attachment route shares — tasks, features, defects,
comments: decode-and-attach for the POST, and the byte-serving GET."""

from __future__ import annotations

from urllib.parse import quote

from flask import Response, jsonify

from lib.image_payload import decoded_image, wanted_idx


def attach(store, owner_id: int, payload):
    """POST body → `{attachment}` 201, or a 400 naming the reason."""
    try:
        data = decoded_image(payload)
        row = store.attach(owner_id, data, wanted_idx(payload),
                           (payload or {}).get("filename"))
    except ValueError as exc:
        return jsonify({"error": str(exc), "field": "data_b64"}), 400
    return jsonify({"attachment": row}), 201


def remove(store, owner_id: int, idx: int):
    if not store.remove(owner_id, idx):
        return jsonify({"error": "unknown attachment"}), 404
    return jsonify({"removed": True, "idx": idx})


def serve(found):
    """The bytes of one attachment: inline for an image (a thumbnail), a
    download under its own name for a file.

    Cached hard because `(owner, idx)` never changes bytes — a freed `idx` is
    never reissued (`AttachmentSet.remove`).
    """
    if found is None:
        return jsonify({"error": "unknown attachment"}), 404
    disposition = ("inline" if found.kind == "image" else
                   f"attachment; filename*=UTF-8''{quote(found.filename)}")
    return Response(found.data, mimetype=found.media_type,
                    headers={"Cache-Control": "private, max-age=86400",
                             "Content-Disposition": disposition})
