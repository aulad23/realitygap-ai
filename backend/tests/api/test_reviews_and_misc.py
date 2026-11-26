"""Reviews (status transitions, audit), roles, pagination, organizations, deletion."""

from sqlalchemy import select

from app.models import AuditEvent, Role

from .conftest import create_investigation


def _first_finding(client, inv_id, finding_type=None):
    q = f"?finding_type={finding_type}" if finding_type else ""
    return client.get(f"/api/v1/investigations/{inv_id}/findings{q}").json()["items"][0]


def _review(client, fid, **body):
    return client.post(f"/api/v1/findings/{fid}/review", json=body)


def test_review_actions_update_status(client, completed, session_factory):
    inv_id = completed["investigation"]["id"]
    conflict = _first_finding(client, inv_id, "conflict")
    fid = conflict["id"]

    r = _review(client, fid, action="note", note="Checked the teardown method.")
    assert r.status_code == 201, r.text
    review = r.json()
    assert review["finding_id"] == fid and review["action"] == "note"
    assert review["note"] == "Checked the teardown method."
    assert review["actor"] == "local@localhost" and review["created_at"].endswith("Z")
    assert client.get(f"/api/v1/findings/{fid}").json()["status"] == "reviewed"

    assert _review(client, fid, action="false_match").status_code == 201
    assert client.get(f"/api/v1/findings/{fid}").json()["status"] == "dismissed"
    # a note never un-dismisses
    assert _review(client, fid, action="note", note="still dismissed").status_code == 201
    assert client.get(f"/api/v1/findings/{fid}").json()["status"] == "dismissed"

    assert _review(client, fid, action="confirm_context").status_code == 201
    detail = client.get(f"/api/v1/findings/{fid}").json()
    assert detail["status"] == "reviewed"
    assert [rv["action"] for rv in detail["reviews"]] == [
        "note", "false_match", "note", "confirm_context"
    ]
    listed = client.get(f"/api/v1/investigations/{inv_id}/findings?finding_type=conflict").json()
    assert listed["items"][0]["status"] == "reviewed"
    with session_factory() as s:
        events = [e for e in s.execute(select(AuditEvent)).scalars() if e.event_type == "finding.reviewed"]
    assert len(events) == 4 and {e.entity_id for e in events} == {fid}
    assert {e.details["status_after"] for e in events} == {"reviewed", "dismissed"}


def test_review_validation(client, completed):
    fid = _first_finding(client, completed["investigation"]["id"])["id"]
    assert _review(client, fid, action="note").status_code == 422
    assert _review(client, fid, action="note", note="   ").status_code == 422
    assert _review(client, fid, action="TRUE").status_code == 422
    assert _review(client, fid, action="confirm_context", extra=1).status_code == 422
    assert client.post("/api/v1/findings/nope/review", json={"action": "note", "note": "x"}).status_code == 404


def test_viewer_cannot_mutate(client, completed, make_user, session_factory):
    org_id = client.get("/api/v1/organizations/current").json()["organization"]["id"]
    viewer = make_user("viewer@local.test", org_id=org_id, role=Role.VIEWER)
    inv_id = completed["investigation"]["id"]
    fid = _first_finding(client, inv_id)["id"]
    assert client.get(f"/api/v1/investigations/{inv_id}", headers=viewer).status_code == 200
    assert client.get(f"/api/v1/findings/{fid}", headers=viewer).status_code == 200
    r = client.post("/api/v1/investigations", json={"title": "t", "topic": "x"}, headers=viewer)
    assert r.status_code == 403 and r.json()["error"]["code"] == "forbidden"
    assert client.post(f"/api/v1/investigations/{inv_id}/run", headers=viewer).status_code == 403
    assert client.post(f"/api/v1/findings/{fid}/review", json={"action": "false_match"},
                       headers=viewer).status_code == 403
    assert client.delete(f"/api/v1/investigations/{inv_id}", headers=viewer).status_code == 403


def test_pagination_envelope_and_limits(client):
    ids = [create_investigation(client, title=f"Inv {i}")["id"] for i in range(3)]
    page = client.get("/api/v1/investigations?limit=2&offset=0").json()
    assert page["total"] == 3 and page["limit"] == 2 and page["offset"] == 0
    assert len(page["items"]) == 2
    rest = client.get("/api/v1/investigations?limit=2&offset=2").json()
    assert len(rest["items"]) == 1
    assert {i["id"] for i in page["items"] + rest["items"]} == set(ids)
    assert page["items"][0]["id"] == ids[-1]  # newest first
    assert client.get("/api/v1/investigations?limit=100").status_code == 200
    assert client.get("/api/v1/investigations?limit=101").status_code == 422
    assert client.get("/api/v1/investigations?limit=0").status_code == 422
    assert client.get("/api/v1/investigations?offset=-1").status_code == 422
    assert client.get(f"/api/v1/investigations/{ids[0]}/findings?finding_type=FALSE").status_code == 422


def test_create_investigation_validation(client):
    assert client.post("/api/v1/investigations", json={"title": " ", "topic": "x"}).status_code == 422
    assert client.post("/api/v1/investigations", json={"title": "x"}).status_code == 422
    r = client.post("/api/v1/investigations", json={"title": " T ", "topic": " P "})
    assert r.status_code == 201
    assert r.json()["title"] == "T" and r.json()["description"] is None


def test_create_organization(client):
    r = client.post("/api/v1/organizations", json={"name": "Second Team"})
    assert r.status_code == 201
    org = r.json()
    assert org["name"] == "Second Team" and org["slug"] == "second-team" and org["id"]
    # current org is unchanged (oldest membership)
    assert client.get("/api/v1/organizations/current").json()["organization"]["slug"] == "local"


def test_delete_investigation(client, completed, storage_dir, session_factory):
    inv_id = completed["investigation"]["id"]
    assert list(storage_dir.rglob("*.pdf"))
    r = client.delete(f"/api/v1/investigations/{inv_id}")
    assert r.status_code == 204
    assert client.get(f"/api/v1/investigations/{inv_id}").status_code == 404
    assert client.get(f"/api/v1/jobs/{completed['job_id']}").status_code == 404
    assert not list(storage_dir.rglob("*.pdf")) and not list(storage_dir.rglob("*.html"))
    with session_factory() as s:
        types = {e.event_type for e in s.execute(select(AuditEvent)).scalars()}
    assert "investigation.deleted" in types
    assert client.delete(f"/api/v1/investigations/{inv_id}").status_code == 404


def test_responses_have_request_id(client):
    r = client.get("/api/v1/investigations/does-not-exist", headers={"X-Request-ID": "rid-42"})
    assert r.status_code == 404
    assert r.headers["X-Request-ID"] == "rid-42"
    assert r.json() == {"error": {"code": "not_found", "message": "Investigation not found",
                                  "request_id": "rid-42"}}
