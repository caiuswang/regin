"""/api/files — read-only file meta and bytes for the viewer.

Role gates vary by source kind (editor for a project, admin for a session or
span), so they are checked here per request rather than by a route decorator.
There is deliberately no write route.
"""

from __future__ import annotations

import ipaddress
import json
import socket
from io import BytesIO
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlsplit
from urllib.request import Request, build_opener

from flask import Blueprint, Response, jsonify, request, send_file
from itsdangerous import BadSignature, URLSafeSerializer

from lib.auth import _get_secret, get_current_user, require_auth, require_role
from lib.files import conversation
from lib.files.confine import authorize, confine
from lib.files.errors import FileAccessError
from lib.files.reader import read_meta, read_raw
from lib.files.sources import SessionRoot, parse_source
from lib.features import attribution
from lib.features import attachments as feature_attachments
from lib.providers.base import session_agent_type
from lib.providers.registry import canonical_agent_kind
from web import attachment_http

files_bp = Blueprint("files", __name__)

_EXTERNAL_IMAGE_MAX_BYTES = 10 * 1024 * 1024
_EXTERNAL_IMAGE_MAX_REDIRECTS = 3
_EXTERNAL_IMAGE_TIMEOUT_SECONDS = 8
_EXTERNAL_IMAGE_HEADERS = {"User-Agent": "regin-markdown-image/1"}


def _public_url(url: str) -> bool:
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        return False
    try:
        addresses = socket.getaddrinfo(
            parts.hostname, parts.port or (443 if parts.scheme == "https" else 80),
                                       type=socket.SOCK_STREAM)
    except (OSError, ValueError):
        return False
    return bool(addresses) and all(ipaddress.ip_address(address[4][0]).is_global
                                   for address in addresses)


class _NoRedirect:
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _fetch_external_image(url: str):
    current = url
    opener = build_opener(_NoRedirect)
    for _ in range(_EXTERNAL_IMAGE_MAX_REDIRECTS + 1):
        if not _public_url(current):
            raise ValueError("external image URL is not public")
        try:
            response = opener.open(
                Request(current, headers=_EXTERNAL_IMAGE_HEADERS),
                timeout=_EXTERNAL_IMAGE_TIMEOUT_SECONDS,
            )
        except HTTPError as exc:
            if exc.code not in {301, 302, 303, 307, 308}:
                raise
            response = exc
        if response.status in {301, 302, 303, 307, 308}:
            location = response.headers.get("Location")
            response.close()
            if not location:
                raise ValueError("external image redirect has no location")
            current = urljoin(current, location)
            continue
        content_type = response.headers.get_content_type()
        if not content_type.startswith("image/"):
            response.close()
            raise ValueError("external resource is not an image")
        length = response.headers.get("Content-Length")
        if length and int(length) > _EXTERNAL_IMAGE_MAX_BYTES:
            response.close()
            raise ValueError("external image is too large")
        data = response.read(_EXTERNAL_IMAGE_MAX_BYTES + 1)
        response.close()
        if len(data) > _EXTERNAL_IMAGE_MAX_BYTES:
            raise ValueError("external image is too large")
        return data, content_type
    raise ValueError("too many external image redirects")


def _authorized_source():
    source = parse_source(request.args)
    user = get_current_user() or {}
    authorize(source, user.get("role"))
    return source


def _error(exc: FileAccessError):
    return jsonify({"error": exc.error}), exc.status


@files_bp.post("/api/files/conversation-preview")
@require_role("admin")
def api_conversation_preview():
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return _error(FileAccessError("bad_source"))
    trace_id = body.get("session")
    if not isinstance(trace_id, str) or not trace_id:
        return _error(FileAccessError("bad_source"))
    if canonical_agent_kind(session_agent_type(trace_id)) != "codex":
        return _error(FileAccessError("forbidden"))
    scope = {"session": trace_id, "user": get_current_user()["id"]}
    signer = URLSafeSerializer(_get_secret(), salt="conversation-file-preview")
    try:
        if "confirmation" in body:
            if not isinstance(body["confirmation"], str):
                raise FileAccessError("forbidden")
            confirmed = signer.loads(body["confirmation"])
            if confirmed["scope"] != scope:
                raise FileAccessError("forbidden")
            try:
                path = conversation.resolve(trace_id, confirmed["path"])
            except FileAccessError:
                raise FileAccessError("target_changed") from None
            if str(path) != confirmed["canonical"]:
                raise FileAccessError("target_changed")
            with conversation.open_regular(path) as (fd, info):
                if (conversation.identity(info) != confirmed["identity"]
                        or conversation.resolve(trace_id, confirmed["path"]) != path):
                    raise FileAccessError("target_changed")
                meta, data = conversation.read_preview(fd, path, info.st_size)
            return Response(data, mimetype="application/octet-stream", headers={
                "X-File-Preview": json.dumps(meta),
                "X-Content-Type-Options": "nosniff",
                "Cache-Control": "no-store",
            })

        path = conversation.resolve(trace_id, body.get("path"))
        try:
            confine(SessionRoot(trace_id), str(path))
        except FileAccessError as exc:
            if exc.error != "outside_root":
                raise
        else:
            return jsonify({"path": str(path)})
        with conversation.open_regular(path) as (_, info):
            confirmation = signer.dumps({"scope": scope, "path": body["path"],
                                         "canonical": str(path),
                                         "identity": conversation.identity(info)})
        response = jsonify({"path": str(path), "confirmation": confirmation})
        response.headers["Cache-Control"] = "no-store"
        return response
    except BadSignature:
        return _error(FileAccessError("forbidden"))
    except FileAccessError as exc:
        return _error(exc)


@files_bp.route("/api/files/meta")
def api_files_meta():
    try:
        return jsonify(read_meta(_authorized_source()))
    except FileAccessError as exc:
        return _error(exc)


@files_bp.route("/api/files/raw")
def api_files_raw():
    try:
        loaded, mime = read_raw(_authorized_source())
    except FileAccessError as exc:
        return _error(exc)
    download = request.args.get("download") == "1"
    body = loaded.path if loaded.path is not None else BytesIO(loaded.data)
    resp = send_file(body, mimetype=mime, as_attachment=download,
                     download_name=loaded.name, conditional=True,
                     etag=loaded.path is not None, max_age=0)
    # A raw URL opened directly in a tab must not run its content in regin's
    # origin: no MIME sniffing, and a sandbox with no allowances.
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Content-Security-Policy"] = "sandbox"
    resp.headers["Cache-Control"] = "private, no-cache"
    return resp


@files_bp.route("/api/files/external-image")
@require_auth
def api_files_external_image():
    url = request.args.get("url", "")
    try:
        data, mime = _fetch_external_image(url)
    except (HTTPError, URLError, TimeoutError, ValueError, OSError):
        return jsonify({"error": "external image unavailable"}), 400
    return send_file(BytesIO(data), mimetype=mime, max_age=300,
                     etag=False, conditional=False)


@files_bp.route("/api/files/session-attachment")
@require_auth
def api_files_session_attachment():
    trace_id = request.args.get("session", "")
    try:
        idx = int(request.args.get("idx", ""))
    except ValueError:
        return jsonify({"error": "missing attachment"}), 404
    features = attribution.attributions_for_session(trace_id)
    if not features:
        return jsonify({"error": "missing attachment"}), 404
    feature_id = features[0].feature_id
    return attachment_http.serve(feature_attachments.get_bytes(feature_id, idx))
