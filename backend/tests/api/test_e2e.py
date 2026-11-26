"""End-to-end: create -> add URL + PDF -> run -> worker -> claims/evidence/findings/report."""

from sqlalchemy import func, select

from app.models import SourceSnapshot

from .conftest import (
    MANUFACTURER_HTML,
    REVIEW_HTML,
    TEARDOWN_PDF_TEXT,
    add_urls,
    create_investigation,
    make_pdf,
    run,
    upload_pdf,
)

CLASSES = {
    "conflict", "consistent", "outdated_or_temporal_change", "not_comparable", "unverified",
    "insufficient_evidence",
}


def test_full_flow_url_plus_pdf_battery_conflict(client, web, work, storage_dir):
    inv = create_investigation(client, description="Does the battery claim hold up?")
    assert inv["status"] == "draft"
    assert inv["source_count"] == 0
    assert set(inv["finding_counts"]) == CLASSES and not any(inv["finding_counts"].values())

    url = web.add("https://acme.example/model-x", MANUFACTURER_HTML)
    [src_url] = add_urls(client, inv["id"], [url])
    assert src_url["status"] == "pending" and src_url["source_type"] == "url"
    r = upload_pdf(client, inv["id"], make_pdf([TEARDOWN_PDF_TEXT], title="Teardown lab report"))
    assert r.status_code == 201, r.text
    [src_pdf] = r.json()["items"]
    assert src_pdf["source_type"] == "pdf" and src_pdf["filename"] == "teardown.pdf"

    r = run(client, inv["id"])
    assert r.status_code == 202
    body = r.json()
    assert body["status"] == "queued"
    job_id = body["job_id"]
    assert client.get(f"/api/v1/investigations/{inv['id']}").json()["status"] == "queued"

    assert work() == "succeeded"
    assert work() is None  # queue drained

    job = client.get(f"/api/v1/jobs/{job_id}").json()
    assert job["status"] == "succeeded"
    assert job["stage"] == "done" and job["progress"] == 100
    assert job["attempts"] == 1 and job["error_code"] is None
    assert job["started_at"] and job["finished_at"] and job["investigation_id"] == inv["id"]
    assert job["created_at"].endswith("Z")

    detail = client.get(f"/api/v1/investigations/{inv['id']}").json()
    assert detail["status"] == "completed"
    assert detail["source_count"] == 2
    assert detail["latest_job"]["id"] == job_id
    by_type = {s["source_type"]: s for s in detail["sources"]}
    assert by_type["url"]["status"] == "extracted"
    assert by_type["url"]["title"] == "Acme Model X - Official"
    assert by_type["url"]["canonical_url"] == url
    assert by_type["url"]["published_at"] == "2026-01-15"
    assert by_type["pdf"]["status"] == "extracted"
    assert by_type["pdf"]["title"] == "Teardown lab report"
    for s in detail["sources"]:
        assert len(s["content_hash"]) == 64 and s["retrieved_at"]
        assert s["error_code"] is None
    assert detail["finding_counts"]["conflict"] >= 1

    # Claims carry the engine's exact excerpt with page/url linkage.
    claims = client.get(f"/api/v1/investigations/{inv['id']}/claims?limit=100").json()
    assert claims["total"] == len(claims["items"]) >= 2
    assert claims["limit"] == 100 and claims["offset"] == 0
    battery = [c for c in claims["items"] if c["attribute"] == "battery_capacity"]
    assert {c["value_normalized"] for c in battery} == {5000.0, 4500.0}
    for c in battery:
        [ev] = c["evidence"]
        if c["source_id"] == by_type["url"]["id"]:
            assert ev["excerpt"] == "It packs a 5,000 mAh battery."
            assert ev["excerpt"] in MANUFACTURER_HTML.decode()
            assert ev["url"] == url and ev["page_number"] is None
            assert ev["source_label"] == "Acme Model X - Official"
        else:
            assert ev["excerpt"] == TEARDOWN_PDF_TEXT
            assert ev["page_number"] == 1 and ev["url"] is None
            assert ev["source_label"] == "Teardown lab report"
        assert ev["retrieved_at"]
        assert c["unit"] == "mAh" and c["value_type"] == "number"
        assert set(c["context"]) >= {
            "geography", "version", "condition", "period", "method", "measure_basis"
        }

    # Findings include the conflict, linked to both claims.
    findings = client.get(f"/api/v1/investigations/{inv['id']}/findings").json()
    conflicts = [f for f in findings["items"] if f["finding_type"] == "conflict"]
    assert len(conflicts) == 1
    conflict = conflicts[0]
    assert conflict["investigation_id"] == inv["id"]
    assert conflict["attribute"] == "battery_capacity" and conflict["subject"] == "Acme Model X"
    assert conflict["status"] == "open"
    assert sorted(conflict["claim_ids"]) == sorted(c["id"] for c in battery)
    only = client.get(f"/api/v1/investigations/{inv['id']}/findings?finding_type=conflict").json()
    assert [f["id"] for f in only["items"]] == [conflict["id"]] and only["total"] == 1

    fd = client.get(f"/api/v1/findings/{conflict['id']}").json()
    assert fd["reason"] and isinstance(fd["limitations"], list) and fd["reviews"] == []
    assert {c["id"] for c in fd["claims"]} == set(conflict["claim_ids"])
    # engine temp ids were mapped to DB claim ids inside comparison_inputs
    assert fd["comparison_inputs"]["claim_a"]["claim_id"] in conflict["claim_ids"]
    assert "temp_id" not in str(fd["comparison_inputs"])
    assert "FALSE" not in fd["summary"] and "TRUE" not in fd["summary"]

    # Report JSON + download.
    rep = client.get(f"/api/v1/investigations/{inv['id']}/report")
    assert rep.status_code == 200 and "content-disposition" not in rep.headers
    report = rep.json()
    assert report["disclaimer"] == (
        "Findings are discrepancies between sources requiring human review, not truth verdicts."
    )
    assert report["investigation"]["id"] == inv["id"]
    assert report["summary"]["total_claims"] == claims["total"]
    assert report["summary"]["by_classification"]["conflict"] == 1
    assert set(report["summary"]["by_classification"]) == CLASSES
    assert len(report["findings"]) == findings["total"]
    assert {s["id"] for s in report["sources"]} == {src_url["id"], src_pdf["id"]}
    assert report["limitations"] and report["generated_at"].endswith("Z")
    dl = client.get(f"/api/v1/investigations/{inv['id']}/report?download=1")
    assert dl.status_code == 200
    expected = f'attachment; filename="realitygap-report-{inv["id"]}.json"'
    assert dl.headers["content-disposition"] == expected
    assert dl.json()["investigation"]["id"] == inv["id"]

    # Uploaded file lives outside any web root, under uploads/<org_id>/<uuid>.pdf.
    org_id = client.get("/api/v1/organizations/current").json()["organization"]["id"]
    uploads = list((storage_dir / "uploads" / org_id).glob("*.pdf"))
    assert len(uploads) == 1 and uploads[0].read_bytes().startswith(b"%PDF-")
    # Raw fetched HTML stored as snapshot under snapshots/<org>/<source>/<hash>.html
    snaps = list((storage_dir / "snapshots" / org_id / src_url["id"]).glob("*.html"))
    assert len(snaps) == 1 and snaps[0].read_bytes() == MANUFACTURER_HTML


def test_two_url_sources_and_rerun_keeps_snapshots(client, web, work, session_factory):
    inv = create_investigation(client)
    a = web.add("https://acme.example/x", MANUFACTURER_HTML)
    b = web.add("https://reviews.example/x", REVIEW_HTML)
    add_urls(client, inv["id"], [a, b])
    run(client, inv["id"])
    assert work() == "succeeded"
    first = client.get(f"/api/v1/investigations/{inv['id']}/claims").json()
    detail1 = client.get(f"/api/v1/investigations/{inv['id']}").json()
    assert detail1["finding_counts"]["conflict"] == 1
    hashes1 = {s["id"]: s["content_hash"] for s in detail1["sources"]}

    # Re-run with identical content: no new snapshots, analysis replaced (not duplicated).
    r = run(client, inv["id"])
    assert r.status_code == 202
    assert work() == "succeeded"
    second = client.get(f"/api/v1/investigations/{inv['id']}/claims").json()
    assert second["total"] == first["total"]
    assert {c["id"] for c in second["items"]}.isdisjoint({c["id"] for c in first["items"]})
    with session_factory() as s:
        assert s.execute(select(func.count(SourceSnapshot.id))).scalar_one() == 2

    # The manufacturer changes the page: a new snapshot is added, the old one is kept.
    web.add(a, MANUFACTURER_HTML.replace(b"5,000 mAh", b"4,500 mAh"))
    run(client, inv["id"])
    assert work() == "succeeded"
    detail = client.get(f"/api/v1/investigations/{inv['id']}").json()
    hashes3 = {s["id"]: s["content_hash"] for s in detail["sources"]}
    changed = [sid for sid in hashes1 if hashes1[sid] != hashes3[sid]]
    assert len(changed) == 1
    with session_factory() as s:
        assert s.execute(select(func.count(SourceSnapshot.id))).scalar_one() == 3
    assert detail["finding_counts"]["conflict"] == 0
    assert detail["finding_counts"]["consistent"] >= 1
