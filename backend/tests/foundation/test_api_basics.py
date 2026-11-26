import logging

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import BaseModel

from app.core.errors import NotFoundError
from app.core.logging import JsonFormatter
from app.main import create_app


@pytest.fixture
def client():
    app = create_app()

    class Body(BaseModel):
        n: int

    @app.get("/_boom")
    def boom():
        raise RuntimeError("secret internals")

    @app.get("/_missing")
    def missing():
        raise NotFoundError("Investigation not found")

    @app.get("/_http")
    def http():
        raise HTTPException(status_code=418, detail="teapot")

    @app.post("/_body")
    def body(b: Body):
        return b

    return TestClient(app)


def test_health(client):
    r = client.get("/api/v1/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "version": "0.1.0"}


def test_request_id_generated_and_echoed(client):
    r = client.get("/api/v1/health")
    assert len(r.headers["X-Request-ID"]) >= 16
    r2 = client.get("/api/v1/health", headers={"X-Request-ID": "abc-123"})
    assert r2.headers["X-Request-ID"] == "abc-123"
    r3 = client.get("/api/v1/health", headers={"X-Request-ID": "bad id with spaces!"})
    assert r3.headers["X-Request-ID"] != "bad id with spaces!"


def test_app_error_shape(client):
    r = client.get("/_missing", headers={"X-Request-ID": "rid-1"})
    assert r.status_code == 404
    assert r.json() == {
        "error": {"code": "not_found", "message": "Investigation not found", "request_id": "rid-1"}
    }


def test_unknown_route_and_http_exception_shape(client):
    r = client.get("/nope")
    assert r.status_code == 404
    err = r.json()["error"]
    assert err["code"] == "not_found" and err["request_id"] == r.headers["X-Request-ID"]
    r = client.get("/_http")
    assert r.status_code == 418 and r.json()["error"]["message"] == "teapot"


def test_validation_error_shape_does_not_echo_input(client):
    r = client.post("/_body", json={"n": "SENSITIVE-DOCUMENT-TEXT"})
    assert r.status_code == 422
    err = r.json()["error"]
    assert err["code"] == "validation_error"
    assert "SENSITIVE-DOCUMENT-TEXT" not in err["message"]
    assert err["request_id"] == r.headers["X-Request-ID"]


def test_unhandled_exception_is_500_without_leaking(client):
    safe = TestClient(client.app, raise_server_exceptions=False)
    r = safe.get("/_boom")
    assert r.status_code == 500
    err = r.json()["error"]
    assert err["code"] == "internal_error" and "secret" not in err["message"]
    assert err["request_id"] == r.headers["X-Request-ID"]


def test_cors_allows_local_frontend(client):
    r = client.options(
        "/api/v1/health",
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert r.headers["access-control-allow-origin"] == "http://localhost:3000"
    r = client.get("/api/v1/health", headers={"Origin": "http://evil.test"})
    assert "access-control-allow-origin" not in r.headers


def test_logging_redacts_sensitive_fields():
    record = logging.LogRecord("t", logging.INFO, __file__, 1, "msg", None, None)
    record.api_key = "sk-123"
    record.text = "full document text"
    record.job_id = "j1"
    out = JsonFormatter().format(record)
    assert "sk-123" not in out and "full document text" not in out
    assert '"job_id": "j1"' in out
