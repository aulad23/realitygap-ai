"""Request-size caps: rejected before the body is spooled (Content-Length) or while streaming."""

from __future__ import annotations

import asyncio

import pytest

from app.core.config import settings
from app.core.request_limits import RequestSizeLimitMiddleware, request_limit_for
from tests.api.conftest import create_investigation, make_pdf, upload_pdf

BOUNDARY = "rgtestboundary"
MULTIPART = {"Content-Type": f"multipart/form-data; boundary={BOUNDARY}"}


def _small_limits(monkeypatch, upload=1000, files=2, overhead=100):
    monkeypatch.setattr(settings, "max_upload_bytes", upload)
    monkeypatch.setattr(settings, "max_sources_per_investigation", files)
    monkeypatch.setattr(settings, "upload_overhead_bytes", overhead)
    return upload * files + overhead


def test_limit_for_upload_route_and_default(monkeypatch):
    cap = _small_limits(monkeypatch)
    assert request_limit_for("POST", "/api/v1/investigations/abc/files") == cap
    assert request_limit_for("POST", "/api/v1/investigations/abc/sources") == settings.max_request_bytes


def test_declared_content_length_rejected_without_reading_body():
    """Unit level: the middleware answers 413 from the header alone; receive() is never called."""
    sent: list[dict] = []

    async def inner(scope, receive, send):  # pragma: no cover - must not run
        raise AssertionError("app must not be called")

    async def receive():  # pragma: no cover - must not run
        raise AssertionError("body must not be read")

    async def send(message):
        sent.append(message)

    limit = request_limit_for("POST", "/api/v1/investigations/x/files")
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/api/v1/investigations/x/files",
        "headers": [(b"content-length", str(limit + 1).encode())],
    }
    asyncio.run(RequestSizeLimitMiddleware(inner)(scope, receive, send))
    assert sent[0]["status"] == 413
    assert b'"too_large"' in sent[1]["body"]


def test_oversized_content_length_returns_413_envelope(client, monkeypatch, storage_dir):
    cap = _small_limits(monkeypatch)
    inv = create_investigation(client)
    r = client.post(
        f"/api/v1/investigations/{inv['id']}/files", content=b"x" * (cap + 1), headers=MULTIPART
    )
    assert r.status_code == 413
    err = r.json()["error"]
    assert err["code"] == "too_large" and err["request_id"]
    assert r.headers["x-request-id"] == err["request_id"]
    assert client.get(f"/api/v1/investigations/{inv['id']}").json()["source_count"] == 0
    assert not list(storage_dir.rglob("*.pdf"))


def test_chunked_body_without_content_length_is_capped_while_streaming(client, monkeypatch):
    cap = _small_limits(monkeypatch)
    inv = create_investigation(client)
    chunk = b"x" * 100
    produced = 0

    def body():
        nonlocal produced
        for _ in range(10 * (cap // len(chunk) + 1)):
            produced += 1
            yield chunk

    r = client.post(f"/api/v1/investigations/{inv['id']}/files", content=body(), headers=MULTIPART)
    assert "content-length" not in r.request.headers
    assert r.request.headers.get("transfer-encoding") == "chunked"
    assert r.status_code == 413 and r.json()["error"]["code"] == "too_large"


def test_upload_within_cap_still_accepted(client, monkeypatch):
    pdf = make_pdf(["Battery capacity: 4,500 mAh"])
    monkeypatch.setattr(settings, "max_upload_bytes", len(pdf) + 10)
    inv = create_investigation(client)
    assert upload_pdf(client, inv["id"], pdf).status_code == 201


def test_json_routes_capped_by_max_request_bytes(client, monkeypatch):
    monkeypatch.setattr(settings, "max_request_bytes", 200)
    r = client.post("/api/v1/investigations", json={"title": "t" * 500, "topic": "x"})
    assert r.status_code == 413 and r.json()["error"]["code"] == "too_large"
    r = client.post("/api/v1/investigations", json={"title": "ok", "topic": "x"})
    assert r.status_code == 201


@pytest.mark.parametrize("method", ["GET", "OPTIONS"])
def test_bodyless_methods_unaffected(client, monkeypatch, method):
    monkeypatch.setattr(settings, "max_request_bytes", 1)
    assert client.request(method, "/api/v1/health").status_code != 413
