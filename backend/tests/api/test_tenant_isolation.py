"""Tenant isolation: a member of org B must get 404 for every org-A resource, and lists
must never leak org-A rows."""

import pytest

from .conftest import make_pdf

pytestmark = pytest.mark.usefixtures("completed")


@pytest.fixture
def b_headers(make_user):
    return make_user("bob@org-b.test", org_name="Org B")


@pytest.fixture
def a_ids(client, completed):
    inv_id = completed["investigation"]["id"]
    detail = client.get(f"/api/v1/investigations/{inv_id}").json()
    findings = client.get(f"/api/v1/investigations/{inv_id}/findings").json()["items"]
    return {
        "investigation": inv_id,
        "job": completed["job_id"],
        "finding": findings[0]["id"],
        "source": detail["sources"][0]["id"],
    }


def _endpoints(ids):
    inv, job, finding = ids["investigation"], ids["job"], ids["finding"]
    return [
        ("GET", f"/api/v1/investigations/{inv}", None),
        ("POST", f"/api/v1/investigations/{inv}/sources", {"json": {"urls": ["https://b.example/x"]}}),
        ("POST", f"/api/v1/investigations/{inv}/files",
         {"files": [("files", ("b.pdf", make_pdf(["hi"]), "application/pdf"))]}),
        ("POST", f"/api/v1/investigations/{inv}/run", None),
        ("GET", f"/api/v1/investigations/{inv}/claims", None),
        ("GET", f"/api/v1/investigations/{inv}/findings", None),
        ("GET", f"/api/v1/investigations/{inv}/report", None),
        ("GET", f"/api/v1/investigations/{inv}/report?download=1", None),
        ("GET", f"/api/v1/jobs/{job}", None),
        ("GET", f"/api/v1/findings/{finding}", None),
        ("POST", f"/api/v1/findings/{finding}/review", {"json": {"action": "false_match"}}),
        ("DELETE", f"/api/v1/investigations/{inv}", None),
    ]


@pytest.mark.parametrize("index", range(12))
def test_other_tenant_gets_404(client, a_ids, b_headers, index):
    method, path, kwargs = _endpoints(a_ids)[index]
    r = client.request(method, path, headers=b_headers, **(kwargs or {}))
    assert r.status_code == 404, (method, path, r.text)
    assert r.json()["error"]["code"] == "not_found"
    assert "Content-Disposition" not in r.headers


def test_other_tenant_changes_nothing(client, a_ids, b_headers):
    for method, path, kwargs in _endpoints(a_ids):
        client.request(method, path, headers=b_headers, **(kwargs or {}))
    inv = a_ids["investigation"]
    detail = client.get(f"/api/v1/investigations/{inv}").json()  # org A (dev user) still sees it
    assert detail["source_count"] == 2 and detail["status"] == "completed"
    assert detail["latest_job"]["id"] == a_ids["job"]
    finding = client.get(f"/api/v1/findings/{a_ids['finding']}").json()
    assert finding["status"] == "open" and finding["reviews"] == []


def test_lists_do_not_leak(client, a_ids, b_headers):
    r = client.get("/api/v1/investigations", headers=b_headers)
    assert r.status_code == 200
    assert r.json() == {"items": [], "total": 0, "limit": 20, "offset": 0}
    own = client.post("/api/v1/investigations", json={"title": "B", "topic": "T"}, headers=b_headers)
    assert own.status_code == 201
    page = client.get("/api/v1/investigations", headers=b_headers).json()
    assert [i["id"] for i in page["items"]] == [own.json()["id"]] and page["total"] == 1
    # org A's list does not contain B's investigation either
    a_page = client.get("/api/v1/investigations").json()
    assert own.json()["id"] not in {i["id"] for i in a_page["items"]}
    assert a_ids["investigation"] in {i["id"] for i in a_page["items"]}
    # B's own (empty) sub-lists are empty
    b_inv = own.json()["id"]
    assert client.get(f"/api/v1/investigations/{b_inv}/claims", headers=b_headers).json()["total"] == 0
    assert client.get(f"/api/v1/investigations/{b_inv}/findings", headers=b_headers).json()["total"] == 0


def test_current_organization_is_from_membership(client, b_headers):
    a = client.get("/api/v1/organizations/current").json()
    b = client.get("/api/v1/organizations/current", headers=b_headers).json()
    assert a["organization"]["slug"] == "local" and a["role"] == "owner"
    assert b["organization"]["name"] == "Org B" and b["role"] == "owner"
    assert a["organization"]["id"] != b["organization"]["id"]


def test_unknown_user_is_401(client):
    r = client.get("/api/v1/investigations", headers={"X-RG-User": "nobody@nowhere.test"})
    assert r.status_code == 401
