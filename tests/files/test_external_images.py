"""Acceptance tests for the authenticated external Markdown image proxy."""

from email.message import Message
from io import BytesIO
from types import SimpleNamespace

from lib.auth import create_token
from web.blueprints import files


def _response(data=b"png", mime="image/png", status=200, headers=None):
    response = BytesIO(data)
    response.status = status
    response.headers = Message()
    response.headers["Content-Type"] = mime
    for key, value in (headers or {}).items():
        response.headers[key] = value
    response.close = lambda: None
    return response


def _admin_headers():
    token = create_token(1, "ad", "admin")
    return {"Authorization": f"Bearer {token}"}


def test_external_image_proxy_serves_image_and_requires_auth(flask_client, monkeypatch):
    monkeypatch.setattr(files, "_public_url", lambda _url: True)
    monkeypatch.setattr(files, "build_opener", lambda _handler: _Opener(
        _response(b"image-bytes", headers={"Content-Length": "11"})))
    url = "/api/files/external-image?url=https%3A%2F%2Fexample.com%2Fa.png"

    response = flask_client.get(url, headers=_admin_headers())
    assert response.status_code == 200
    assert response.mimetype == "image/png"
    assert response.data == b"image-bytes"


def test_external_image_proxy_rejects_non_images(flask_client, monkeypatch):
    monkeypatch.setattr(files, "_public_url", lambda _url: True)
    monkeypatch.setattr(files, "build_opener", lambda _handler: _Opener(
        _response(b"not image", mime="text/html")))

    response = flask_client.get(
        "/api/files/external-image?url=https%3A%2F%2Fexample.com%2Fa",
        headers=_admin_headers(),
    )
    assert response.status_code == 400
    assert response.get_json() == {"error": "external image unavailable"}


def test_external_image_proxy_refuses_private_addresses():
    assert not files._public_url("http://127.0.0.1/image.png")
    assert not files._public_url("http://[::1]/image.png")


def test_session_attachment_proxy_uses_attributed_feature(flask_client, monkeypatch):
    fetched = SimpleNamespace(data=b"attachment-bytes", media_type="image/png",
                              kind="image", filename="shot.png")
    monkeypatch.setattr(files.attribution, "attributions_for_session",
                        lambda _trace: [SimpleNamespace(feature_id=215)])
    monkeypatch.setattr(files.feature_attachments, "get_bytes",
                        lambda feature_id, idx: fetched if (feature_id, idx) == (215, 1) else None)

    response = flask_client.get(
        "/api/files/session-attachment?session=S&idx=1",
        headers=_admin_headers(),
    )
    assert response.status_code == 200
    assert response.mimetype == "image/png"
    assert response.data == b"attachment-bytes"


class _Opener:
    def __init__(self, response):
        self.response = response

    def open(self, _request, timeout):
        assert timeout == 8
        return self.response
