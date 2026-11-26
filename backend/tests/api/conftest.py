"""API/worker integration fixtures (fully offline).

* Each test gets a fresh SQLite database built by the real Alembic migrations and its own
  storage directory; the app's ``get_session`` dependency is overridden to use it.
* ``web`` is a fake internet: an ``httpx.MockTransport`` plus a fake DNS resolver, plugged into the
  real SSRF-hardened ``fetch_url`` - so worker runs exercise the production fetch path.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

import httpx
import pymupdf
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import settings
from app.core.database import create_db_engine, create_session_factory, get_session
from app.ingestion import FetchResult, fetch_url
from app.main import create_app
from app.models import Role
from app.repositories import organizations as org_repo
from app.workers import runner
from app.workers.job_handlers import HandlerDeps

BACKEND_DIR = Path(__file__).resolve().parents[2]
PUBLIC_IP = "93.184.216.34"
TOPIC = "Acme Model X"

MANUFACTURER_HTML = b"""<!doctype html><html><head><title>Acme Model X - Official</title>
<meta property="article:published_time" content="2026-01-15"></head>
<body><article><h1>Acme Model X</h1>
<p>The Model X is our thinnest phone yet. It packs a 5,000 mAh battery.</p>
</article></body></html>"""

REVIEW_HTML = b"""<!doctype html><html><head><title>Model X teardown</title></head>
<body><article><h1>Teardown results</h1>
<p>Battery capacity: 4,500 mAh</p><p>Screen size: 6.1 inches</p>
</article></body></html>"""


def make_pdf(pages: list[str], *, title: str | None = None) -> bytes:
    doc = pymupdf.open()
    for text in pages:
        page = doc.new_page()
        page.insert_text((72, 100), text, fontsize=12)
    if title:
        doc.set_metadata({"title": title})
    data = doc.tobytes()
    doc.close()
    return data


TEARDOWN_PDF_TEXT = "Battery capacity: 4,500 mAh"


@dataclass
class FakeWeb:
    """``pages[url] = (status, content_type, body)``; ``dns[host] = [ips]`` (default public);
    ``errors[url] = exception`` raised by the transport (e.g. ``httpx.ConnectError``)."""

    pages: dict[str, tuple[int, str, bytes]] = field(default_factory=dict)
    dns: dict[str, list[str]] = field(default_factory=dict)
    errors: dict[str, Exception] = field(default_factory=dict)
    requests: list[str] = field(default_factory=list)

    def add(self, url: str, body: bytes, content_type: str = "text/html; charset=utf-8", status: int = 200) -> str:
        self.pages[url] = (status, content_type, body)
        return url

    def resolve(self, host: str) -> list[str]:
        return self.dns.get(host, [PUBLIC_IP])

    def _handler(self, request: httpx.Request) -> httpx.Response:
        host = request.headers.get("host", "")
        url = f"{request.url.scheme}://{host}{request.url.raw_path.decode()}"
        self.requests.append(url)
        if url in self.errors:
            raise self.errors[url]
        if url.endswith("/robots.txt") and url not in self.pages:
            return httpx.Response(404, text="not found")
        if url not in self.pages:
            return httpx.Response(404, text="not found")
        status, ctype, body = self.pages[url]
        return httpx.Response(status, headers={"content-type": ctype}, content=body)

    def fetch(self, url: str) -> FetchResult:
        return fetch_url(url, resolver=self.resolve, transport=httpx.MockTransport(self._handler))


@pytest.fixture
def web() -> FakeWeb:
    return FakeWeb()


@pytest.fixture
def deps(web: FakeWeb) -> HandlerDeps:
    return HandlerDeps(fetcher=web.fetch)


@pytest.fixture
def storage_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "storage"
    monkeypatch.setattr(settings, "storage_dir", path)
    return path


@pytest.fixture
def session_factory(tmp_path: Path) -> Iterator[sessionmaker[Session]]:
    url = f"sqlite:///{(tmp_path / 'api.db').as_posix()}"
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", url)
    command.upgrade(cfg, "head")
    engine = create_db_engine(url)
    yield create_session_factory(engine)
    engine.dispose()


@pytest.fixture
def client(session_factory, storage_dir) -> Iterator[TestClient]:
    app = create_app()

    def _session() -> Iterator[Session]:
        session = session_factory()
        try:
            yield session
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    app.dependency_overrides[get_session] = _session
    with TestClient(app) as c:
        yield c


@pytest.fixture
def make_user(session_factory) -> Callable[..., dict[str, str]]:
    """Create ``email`` in a new organization (or as a member of ``org_id``); returns headers."""

    def _make(email: str, *, org_name: str | None = None, org_id: str | None = None,
              role: Role = Role.OWNER) -> dict[str, str]:
        with session_factory() as s:
            if org_id is None:
                org_id = org_repo.create_organization(s, name=org_name or f"Org of {email}").id
            user = org_repo.create_user(s, email=email)
            org_repo.add_membership(s, org_id=org_id, user_id=user.id, role=role)
            s.commit()
        return {"X-RG-User": email}

    return _make


@pytest.fixture
def work(session_factory, deps) -> Callable[..., str | None]:
    """Run the worker for one job (same code path as ``py -m app.workers.runner --once``)."""

    def _work(**kw) -> str | None:
        return runner.run_once(session_factory, deps=deps, **kw)

    return _work


# ---------------------------------------------------------------- API helpers
def create_investigation(client: TestClient, headers: dict | None = None, **body) -> dict:
    payload = {"title": "Model X battery", "topic": TOPIC, **body}
    r = client.post("/api/v1/investigations", json=payload, headers=headers or {})
    assert r.status_code == 201, r.text
    return r.json()


def add_urls(client: TestClient, inv_id: str, urls: list[str], headers: dict | None = None) -> list[dict]:
    r = client.post(f"/api/v1/investigations/{inv_id}/sources", json={"urls": urls}, headers=headers or {})
    assert r.status_code == 201, r.text
    return r.json()["items"]


def upload_pdf(client: TestClient, inv_id: str, data: bytes, filename: str = "teardown.pdf",
               headers: dict | None = None, content_type: str = "application/pdf"):
    return client.post(
        f"/api/v1/investigations/{inv_id}/files",
        files=[("files", (filename, data, content_type))],
        headers=headers or {},
    )


def run(client: TestClient, inv_id: str, headers: dict | None = None):
    return client.post(f"/api/v1/investigations/{inv_id}/run", headers=headers or {})


@pytest.fixture
def completed(client, web, work) -> dict:
    """An investigation (local dev org) with 1 URL + 1 PDF that has been run successfully."""
    inv = create_investigation(client)
    url = web.add("https://acme.example/model-x", MANUFACTURER_HTML)
    add_urls(client, inv["id"], [url])
    r = upload_pdf(client, inv["id"], make_pdf([TEARDOWN_PDF_TEXT], title="Teardown lab report"))
    assert r.status_code == 201, r.text
    r = run(client, inv["id"])
    assert r.status_code == 202, r.text
    assert work() == "succeeded"
    return {"investigation": inv, "job_id": r.json()["job_id"], "url": url}
