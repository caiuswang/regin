"""/api/files — read-only file meta and bytes for the viewer.

Role gates vary by source kind (editor for a project, admin for a session or
span), so they are checked here per request rather than by a route decorator.
There is deliberately no write route.
"""

from __future__ import annotations

import ipaddress
import socket
from io import BytesIO
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlsplit
from urllib.request import Request, build_opener

from flask import Blueprint, jsonify, request, send_file

from lib.auth import get_current_user, require_auth
from lib.files.confine import authorize
from lib.files.errors import FileAccessError
from lib.files.reader import read_meta, read_raw
from lib.files.sources import parse_source
from lib.features import attribution
from lib.features import attachments as feature_attachments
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
