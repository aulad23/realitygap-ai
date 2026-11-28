"""Source submission: limits, URL safety, PDF validation, idempotency."""

import pytest

from app.core.config import settings

from .conftest import (
    MANUFACTURER_HTML,
    TEARDOWN_PDF_TEXT,
    add_urls,
    create_investigation,
    make_pdf,
    run,
    upload_pdf,
)


def _err(r):
    return r.json()["error"]["code"]


def test_at_most_five_sources(client):
    inv = create_investigation(client)
    urls = [f"https://site{i}.example/page" for i in range(5)]
    add_urls(client, inv["id"], urls[:4])
    r = client.post(
        f"/api/v1/investigations/{inv['id']}/sources",
        json={"urls": ["https://a.example/1", "https://a.example/2"]},
    )
    assert r.status_code == 422 and _err(r) == "source_limit_exceeded"
    add_urls(client, inv["id"], urls[4:])
    r = upload_pdf(client, inv["id"], make_pdf([TEARDOWN_PDF_TEXT]))
    assert r.status_code == 422 and _err(r) == "source_limit_exceeded"
    # more than 5 in one request is rejected by the schema
    inv2 = create_investigation(client)
    r = client.post(
        f"/api/v1/investigations/{inv2['id']}/sources",
        json={"urls": [f"https://b.example/{i}" for i in range(6)]},
    )
    assert r.status_code == 422
    assert client.get(f"/api/v1/investigations/{inv2['id']}").json()["source_count"] == 0


def test_empty_url_list_rejected(client):
    inv = create_investigation(client)
    r = client.post(f"/api/v1/investigations/{inv['id']}/sources", json={"urls": []})
    assert r.status_code == 422 and _err(r) == "validation_error"


def test_run_needs_two_sources(client, web):
    inv = create_investigation(client)
    r = run(client, inv["id"])
    assert r.status_code == 422 and _err(r) == "not_enough_sources"
    add_urls(client, inv["id"], [web.add("https://acme.example/x", MANUFACTURER_HTML)])
    r = run(client, inv["id"])
    assert r.status_code == 422 and _err(r) == "not_enough_sources"
    assert client.get(f"/api/v1/investigations/{inv['id']}").json()["latest_job"] is None


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/admin",
        "http://localhost:8000/",
        "http://169.254.169.254/latest/meta-data/",
        "http://[::1]/",
        "http://10.0.0.5/",
        "ftp://example.com/file",
        "file:///etc/passwd",
        "https://user:pw@example.com/",
        "not a url",
    ],
)
def test_unsafe_or_invalid_urls_rejected_at_submission(client, url):
    """Syntactically unsafe URLs (scheme, credentials, literal private IPs, blocked host names)
    are rejected with 422 when submitted; nothing is stored."""
    inv = create_investigation(client)
    r = client.post(f"/api/v1/investigations/{inv['id']}/sources", json={"urls": [url]})
    assert r.status_code == 422, r.text
    assert _err(r) == "unsafe_url"
    assert client.get(f"/api/v1/investigations/{inv['id']}").json()["source_count"] == 0


def test_hostname_resolving_to_private_ip_fails_at_fetch_time(client, web, work):
    """A public-looking hostname that resolves to 127.0.0.1 passes submission (no DNS there) and
    is recorded as a per-source failure (unsafe_url) by the worker; the other source still runs."""
    inv = create_investigation(client)
    evil = "http://rebind.example/secret"
    web.dns["rebind.example"] = ["127.0.0.1"]
    good = web.add("https://acme.example/x", MANUFACTURER_HTML)
    add_urls(client, inv["id"], [evil, good])
    r = run(client, inv["id"])
    assert work() == "partial"
    job = client.get(f"/api/v1/jobs/{r.json()['job_id']}").json()
    assert job["status"] == "partial" and job["error_code"] == "some_sources_failed"
    sources = {s["submitted_url"]: s for s in client.get(f"/api/v1/investigations/{inv['id']}").json()["sources"]}
    assert sources[evil]["status"] == "failed"
    assert sources[evil]["error_code"] == "unsafe_url"
    assert sources[evil]["error_message"] == "URL resolves to a non-public network address"
    assert "127.0.0.1" not in sources[evil]["error_message"]
    assert sources[good]["status"] == "extracted"
    assert not any("rebind" in u or "127.0.0.1" in u for u in web.requests)


def test_duplicate_urls_rejected(client):
    inv = create_investigation(client)
    r = client.post(
        f"/api/v1/investigations/{inv['id']}/sources",
        json={"urls": ["https://a.example/x", "https://a.example/x"]},
    )
    assert r.status_code == 409 and _err(r) == "duplicate_source"
    add_urls(client, inv["id"], ["https://a.example/x"])
    r = client.post(f"/api/v1/investigations/{inv['id']}/sources", json={"urls": ["https://a.example/x"]})
    assert r.status_code == 409 and _err(r) == "duplicate_source"


def test_idempotent_url_submission(client):
    inv = create_investigation(client)
    headers = {"Idempotency-Key": "add-sources-1"}
    body = {"urls": ["https://a.example/1", "https://b.example/2"]}
    r1 = client.post(f"/api/v1/investigations/{inv['id']}/sources", json=body, headers=headers)
    r2 = client.post(f"/api/v1/investigations/{inv['id']}/sources", json=body, headers=headers)
    assert r1.status_code == r2.status_code == 201
    assert [s["id"] for s in r1.json()["items"]] == [s["id"] for s in r2.json()["items"]]
    assert client.get(f"/api/v1/investigations/{inv['id']}").json()["source_count"] == 2
    # same key, different payload -> conflict
    r3 = client.post(
        f"/api/v1/investigations/{inv['id']}/sources",
        json={"urls": ["https://c.example/3"]},
        headers=headers,
    )
    assert r3.status_code == 409 and _err(r3) == "idempotency_conflict"
    bad = client.post(
        f"/api/v1/investigations/{inv['id']}/sources", json=body, headers={"Idempotency-Key": "x" * 101}
    )
    assert bad.status_code == 422 and _err(bad) == "invalid_idempotency_key"


def test_idempotent_file_upload(client, storage_dir):
    inv = create_investigation(client)
    pdf = make_pdf([TEARDOWN_PDF_TEXT])
    h = {"Idempotency-Key": "upload-1"}
    r1 = upload_pdf(client, inv["id"], pdf, headers=h)
    r2 = upload_pdf(client, inv["id"], pdf, headers=h)
    assert r1.status_code == r2.status_code == 201
    assert r1.json()["items"][0]["id"] == r2.json()["items"][0]["id"]
    assert client.get(f"/api/v1/investigations/{inv['id']}").json()["source_count"] == 1
    assert len(list((storage_dir / "uploads").rglob("*.pdf"))) == 1


def test_multiple_files_in_one_request(client):
    inv = create_investigation(client)
    r = client.post(
        f"/api/v1/investigations/{inv['id']}/files",
        files=[
            ("files", ("a.pdf", make_pdf(["Alpha"]), "application/pdf")),
            ("files", ("b.PDF", make_pdf(["Beta"]), "application/pdf")),
        ],
    )
    assert r.status_code == 201, r.text
    assert [s["filename"] for s in r.json()["items"]] == ["a.pdf", "b.PDF"]


@pytest.mark.parametrize(
    ("filename", "content_type", "data", "status", "code"),
    [
        ("notes.txt", "application/pdf", None, 415, "unsupported_media_type"),
        ("report.pdf", "text/plain", None, 415, "unsupported_media_type"),
        ("report.pdf", "application/pdf", b"<html>not a pdf</html>" * 10, 422, "bad_pdf"),
        ("report.pdf", "application/pdf", b"", 422, "bad_pdf"),
        ("evil.pdf.exe", "application/pdf", None, 415, "unsupported_media_type"),
    ],
)
def test_upload_validation(client, storage_dir, filename, content_type, data, status, code):
    inv = create_investigation(client)
    payload = make_pdf([TEARDOWN_PDF_TEXT]) if data is None else data
    r = upload_pdf(client, inv["id"], payload, filename=filename, content_type=content_type)
    assert r.status_code == status, r.text
    assert _err(r) == code
    assert client.get(f"/api/v1/investigations/{inv['id']}").json()["source_count"] == 0
    assert not list(storage_dir.rglob("*.pdf"))


def test_upload_oversize_rejected(client, storage_dir, monkeypatch):
    pdf = make_pdf([TEARDOWN_PDF_TEXT])
    monkeypatch.setattr(settings, "max_upload_bytes", len(pdf) - 1)
    inv = create_investigation(client)
    r = upload_pdf(client, inv["id"], pdf)
    assert r.status_code == 413 and _err(r) == "too_large"
    assert not list(storage_dir.rglob("*.pdf"))


def test_upload_filename_is_sanitized(client):
    inv = create_investigation(client)
    r = upload_pdf(client, inv["id"], make_pdf(["x"]), filename="..\\..\\dir/evil.pdf")
    assert r.status_code == 201
    assert r.json()["items"][0]["filename"] == "evil.pdf"
    # control characters (the HTTP client would percent-encode them) are stripped server-side
    from app.services.source_service import _safe_filename

    assert _safe_filename("a\x07b\x00.pdf") == "ab.pdf"
    assert _safe_filename(None) == "upload.pdf"


def test_signature_ok_but_corrupt_pdf_fails_in_worker(client, web, work):
    inv = create_investigation(client)
    add_urls(client, inv["id"], [web.add("https://acme.example/x", MANUFACTURER_HTML)])
    r = upload_pdf(client, inv["id"], b"%PDF-1.7\n garbage garbage garbage")
    assert r.status_code == 201
    run(client, inv["id"])
    assert work() == "partial"
    srcs = client.get(f"/api/v1/investigations/{inv['id']}").json()["sources"]
    pdf = next(s for s in srcs if s["source_type"] == "pdf")
    assert pdf["status"] == "failed" and pdf["error_code"] == "bad_pdf"
