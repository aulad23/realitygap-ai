import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.core import security
from app.core.bootstrap import ensure_local_dev_context
from app.core.config import settings
from app.core.database import get_session
from app.core.errors import AuthenticationError
from app.main import create_app
from app.models import Membership, Organization, Role, User
from app.repositories import organizations as org_repo


def _count(session, model):
    return session.execute(select(func.count()).select_from(model)).scalar_one()


def test_bootstrap_is_idempotent(session):
    org1, user1 = ensure_local_dev_context(session)
    session.commit()
    org2, user2 = ensure_local_dev_context(session)
    session.commit()
    assert (org1.id, user1.id) == (org2.id, user2.id)
    assert org1.name == "Local Organization" and org1.slug == "local"
    assert user1.email == "local@localhost"
    assert _count(session, Organization) == 1
    assert _count(session, User) == 1
    assert _count(session, Membership) == 1
    assert org_repo.get_membership(session, org1.id, user1.id).role == "owner"


@pytest.fixture
def client(session_factory):
    app = create_app()
    probe = APIProbe(app)

    def override():
        with session_factory() as s:
            yield s

    app.dependency_overrides[get_session] = override
    return TestClient(app), probe


class APIProbe:
    """Registers test-only routes using the security dependencies."""

    def __init__(self, app: FastAPI):
        @app.get("/_ctx")
        def ctx(c: security.RequestContext = Depends(security.get_request_context)):
            return {"email": c.user.email, "org": c.organization.slug, "role": c.role}

        @app.get("/_admin")
        def admin(c: security.RequestContext = Depends(security.require_role("owner", "admin"))):
            return {"role": c.role}

        @app.get("/_analyst")
        def analyst(c: security.RequestContext = Depends(security.require_min_role("analyst"))):
            return {"role": c.role}


def test_default_user_when_header_absent(client):
    c, _ = client
    r = c.get("/_ctx")
    assert r.status_code == 200
    assert r.json() == {"email": "local@localhost", "org": "local", "role": "owner"}


def test_header_selects_user_and_org_from_membership(client, session_factory):
    with session_factory() as s:
        org = org_repo.create_organization(s, name="Acme")
        user = org_repo.create_user(s, email="viewer@acme.test")
        org_repo.add_membership(s, org_id=org.id, user_id=user.id, role=Role.VIEWER)
        s.commit()
    c, _ = client
    r = c.get("/_ctx", headers={"X-RG-User": "viewer@acme.test"})
    assert r.json() == {"email": "viewer@acme.test", "org": "acme", "role": "viewer"}
    # A client-supplied org id is ignored.
    r = c.get("/_ctx?organization_id=x", headers={"X-RG-User": "viewer@acme.test"})
    assert r.json()["org"] == "acme"


def test_unknown_user_is_401_with_error_shape(client):
    c, _ = client
    r = c.get("/_ctx", headers={"X-RG-User": "nobody@example.test"})
    assert r.status_code == 401
    body = r.json()["error"]
    assert body["code"] == "unauthenticated"
    assert body["request_id"] == r.headers["X-Request-ID"]


def test_role_helpers(client, session_factory):
    with session_factory() as s:
        org = org_repo.create_organization(s, name="Acme")
        user = org_repo.create_user(s, email="v@acme.test")
        org_repo.add_membership(s, org_id=org.id, user_id=user.id, role=Role.VIEWER)
        s.commit()
    c, _ = client
    assert c.get("/_admin").status_code == 200  # local owner
    assert c.get("/_admin", headers={"X-RG-User": "v@acme.test"}).status_code == 403
    assert c.get("/_analyst", headers={"X-RG-User": "v@acme.test"}).status_code == 403
    assert c.get("/_analyst").status_code == 200
    assert security.has_min_role("admin", "analyst")
    assert not security.has_min_role("viewer", "analyst")


def test_dev_auth_disabled_rejects(session, monkeypatch):
    monkeypatch.setattr(settings, "dev_auth_enabled", False)
    with pytest.raises(AuthenticationError):
        security.resolve_context(session, None)
    with pytest.raises(AuthenticationError):
        security.resolve_context(session, "local@localhost")
