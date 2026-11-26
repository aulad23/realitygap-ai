from __future__ import annotations

import httpx
import pytest

from app.ingestion import (
    FetchError,
    FetchLimits,
    UnsafeURLError,
    fetch_url,
    is_allowed_by_robots,
)
from app.ingestion.fetcher import USER_AGENT, FetchResult

PUBLIC = "93.184.216.34"
HTML = b"<html><body><p>hello</p></body></html>"


def html_response(body: bytes = HTML, **headers: str) -> httpx.Response:
    return httpx.Response(200, content=body, headers={"content-type": "text/html; charset=utf-8", **headers})


def make_transport(routes: dict[str, httpx.Response | Exception | callable], log: list[httpx.Request] | None = None):
    """Route on ``host_header + path`` (requests are pinned to IPs, Host header is the original)."""

    def handler(request: httpx.Request) -> httpx.Response:
        if log is not None:
            log.append(request)
        key = request.headers["host"] + request.url.path
        outcome = routes.get(key)
        if outcome is None:
            return httpx.Response(404, content=b"nope", headers={"content-type": "text/plain"})
        if isinstance(outcome, Exception):
            raise outcome
        if callable(outcome):
            return outcome(request)
        return outcome

    return httpx.MockTransport(handler)


def fetch(url, routes, resolver, **kw):
    kw.setdefault("respect_robots", False)
    return fetch_url(url, resolver=resolver, transport=make_transport(routes, kw.pop("log", None)), **kw)


def test_success_and_request_shape(public_resolver) -> None:
    log: list[httpx.Request] = []
    result = fetch("https://example.com/page?x=1#f", {"example.com/page": html_response()}, public_resolver, log=log)
    assert isinstance(result, FetchResult)
    assert result.body == HTML
    assert result.http_status == 200
    assert result.content_type == "text/html"
    assert result.final_url == "https://example.com/page?x=1"
    assert result.submitted_url == "https://example.com/page?x=1#f"
    assert result.redirect_chain == []
    assert result.retrieved_at.utcoffset().total_seconds() == 0
    req = log[0]
    assert req.headers["user-agent"] == USER_AGENT == "RealityGapBot/0.1 (+local MVP)"
    assert req.method == "GET"
    # DNS pinning: connection target is the validated IP, Host / SNI keep the original name.
    assert req.url.host == PUBLIC
    assert req.headers["host"] == "example.com"
    assert req.extensions["sni_hostname"] == "example.com"
    assert req.url.query == b"x=1"


def test_nondefault_port_in_host_header(public_resolver) -> None:
    log: list[httpx.Request] = []
    fetch("http://example.com:8080/p", {"example.com:8080/p": html_response()}, public_resolver, log=log)
    assert log[0].headers["host"] == "example.com:8080"
    assert log[0].url.port == 8080


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost/",
        "http://127.0.0.1/",
        "http://10.1.2.3/",
        "http://172.16.5.5/",
        "http://192.168.0.10/",
        "http://169.254.169.254/latest/meta-data/",
        "http://[::1]/",
        "http://[fd00::1]/",
        "http://[::ffff:127.0.0.1]/",
        "http://2130706433/",
        "http://0x7f.1/",
        "file:///etc/passwd",
        "ftp://example.com/",
        "javascript:alert(1)",
        "data:text/plain,hi",
    ],
)
def test_unsafe_url_never_hits_transport(url: str, public_resolver) -> None:
    log: list[httpx.Request] = []
    with pytest.raises(UnsafeURLError):
        fetch(url, {}, public_resolver, log=log)
    assert log == []


def test_redirect_followed_and_chain_recorded(public_resolver) -> None:
    routes = {
        "example.com/a": httpx.Response(301, headers={"location": "/b"}),
        "example.com/b": httpx.Response(302, headers={"location": "https://other.example.org/c#frag"}),
        "other.example.org/c": html_response(),
    }
    r = fetch("https://example.com/a", routes, public_resolver)
    assert r.final_url == "https://other.example.org/c"
    assert r.redirect_chain == ["https://example.com/a", "https://example.com/b"]


@pytest.mark.parametrize(
    "target",
    [
        "http://127.0.0.1/admin",
        "http://169.254.169.254/latest/meta-data/",
        "http://localhost:8000/",
        "http://[::1]/",
        "file:///etc/passwd",
        "http://2130706433/",
        "http://internal.corp.test/",  # resolves to a private IP below
    ],
)
def test_redirect_to_unsafe_target_rejected(target: str) -> None:
    def resolver(host: str) -> list[str]:
        return ["10.0.0.9"] if host == "internal.corp.test" else [PUBLIC]

    log: list[httpx.Request] = []
    routes = {"example.com/start": httpx.Response(302, headers={"location": target})}
    with pytest.raises(UnsafeURLError):
        fetch("https://example.com/start", routes, resolver, log=log)
    assert len(log) == 1  # only the first (public) hop was ever requested


def test_too_many_redirects(public_resolver) -> None:
    routes = {"example.com/loop": httpx.Response(302, headers={"location": "/loop"})}
    log: list[httpx.Request] = []
    with pytest.raises(FetchError) as exc:
        fetch("https://example.com/loop", routes, public_resolver, limits=FetchLimits(max_redirects=3), log=log)
    assert exc.value.code == "too_many_redirects"
    assert len(log) == 4  # initial request + 3 allowed redirects


def test_exactly_max_redirects_is_allowed(public_resolver) -> None:
    routes = {
        "example.com/0": httpx.Response(302, headers={"location": "/1"}),
        "example.com/1": httpx.Response(302, headers={"location": "/2"}),
        "example.com/2": html_response(),
    }
    r = fetch("https://example.com/0", routes, public_resolver, limits=FetchLimits(max_redirects=2))
    assert r.final_url == "https://example.com/2"


def test_redirect_without_location_is_http_error(public_resolver) -> None:
    with pytest.raises(FetchError) as exc:
        fetch("https://example.com/a", {"example.com/a": httpx.Response(302)}, public_resolver)
    assert exc.value.code == "http_error"


def test_dns_rebinding_connects_only_to_validated_ip() -> None:
    """Resolver answers public first, then private. The fetcher resolves once per hop and pins."""
    calls: list[str] = []

    def rebinding_resolver(host: str) -> list[str]:
        calls.append(host)
        return [PUBLIC] if len(calls) == 1 else ["127.0.0.1"]

    log: list[httpx.Request] = []
    r = fetch("https://rebind.example.com/", {"rebind.example.com/": html_response()}, rebinding_resolver, log=log)
    assert r.http_status == 200
    assert calls == ["rebind.example.com"]  # no second lookup between check and connect
    assert [req.url.host for req in log] == [PUBLIC]


def test_dns_rebinding_second_hop_private_is_rejected() -> None:
    answers = iter([[PUBLIC], ["127.0.0.1"]])

    def resolver(host: str) -> list[str]:
        return next(answers)

    routes = {"a.example.com/": httpx.Response(302, headers={"location": "https://b.example.com/"})}
    log: list[httpx.Request] = []
    with pytest.raises(UnsafeURLError):
        fetch("https://a.example.com/", routes, resolver, log=log)
    assert [req.url.host for req in log] == [PUBLIC]


def test_mixed_public_private_resolution_rejected() -> None:
    with pytest.raises(UnsafeURLError):
        fetch("https://example.com/", {}, lambda h: [PUBLIC, "192.168.1.1"])


def test_falls_back_to_next_validated_ip_on_connect_error() -> None:
    other = "93.184.216.35"
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.host)
        if request.url.host == PUBLIC:
            raise httpx.ConnectError("refused")
        return html_response()

    r = fetch_url(
        "https://example.com/",
        resolver=lambda h: [PUBLIC, other],
        transport=httpx.MockTransport(handler),
        respect_robots=False,
    )
    assert r.http_status == 200
    assert seen == [PUBLIC, other]


def test_oversize_body_streamed_and_aborted(public_resolver) -> None:
    big = b"<p>" + b"a" * 5000 + b"</p>"
    with pytest.raises(FetchError) as exc:
        fetch("https://example.com/", {"example.com/": html_response(big)}, public_resolver, limits=FetchLimits(max_bytes=1000))
    assert exc.value.code == "too_large"


def test_content_length_header_checked_early(public_resolver) -> None:
    # Content-Length is overridden by httpx for real bodies, so use a stream that lies.
    class LyingStream(httpx.SyncByteStream):
        def __iter__(self):
            raise AssertionError("body must not be read when Content-Length is too large")
            yield b""  # pragma: no cover

    resp = httpx.Response(
        200, stream=LyingStream(), headers={"content-type": "text/html", "content-length": "999999999"}
    )
    with pytest.raises(FetchError) as exc:
        fetch("https://example.com/", {"example.com/": resp}, public_resolver)
    assert exc.value.code == "too_large"


@pytest.mark.parametrize(
    "exc_type", [httpx.ReadTimeout, httpx.ConnectTimeout, httpx.WriteTimeout, httpx.PoolTimeout]
)
def test_timeouts_map_to_fetch_timeout(exc_type, public_resolver) -> None:
    with pytest.raises(FetchError) as exc:
        fetch("https://example.com/", {"example.com/": exc_type("slow")}, public_resolver)
    assert exc.value.code == "fetch_timeout"


def test_total_timeout_enforced_while_streaming(public_resolver) -> None:
    now = [0.0]

    def clock() -> float:
        now[0] += 10.0  # every check advances the clock
        return now[0]

    with pytest.raises(FetchError) as exc:
        fetch(
            "https://example.com/",
            {"example.com/": html_response()},
            public_resolver,
            limits=FetchLimits(total_timeout=15),
            clock=clock,
        )
    assert exc.value.code == "fetch_timeout"


def test_other_network_errors_map_to_network_error(public_resolver) -> None:
    for err in (httpx.ConnectError("x"), httpx.ReadError("x"), httpx.RemoteProtocolError("x")):
        with pytest.raises(FetchError) as exc:
            fetch("https://example.com/", {"example.com/": err}, public_resolver)
        assert exc.value.code == "network_error"


@pytest.mark.parametrize("status", [400, 403, 404, 410, 500, 503])
def test_http_errors(status: int, public_resolver) -> None:
    with pytest.raises(FetchError) as exc:
        fetch("https://example.com/", {"example.com/": httpx.Response(status)}, public_resolver)
    assert exc.value.code == "http_error"
    assert exc.value.http_status == status


@pytest.mark.parametrize("ctype", ["application/json", "image/png", "application/octet-stream", "text/css", ""])
def test_unsupported_content_type(ctype: str, public_resolver) -> None:
    resp = httpx.Response(200, content=b"{}", headers={"content-type": ctype} if ctype else {})
    with pytest.raises(FetchError) as exc:
        fetch("https://example.com/", {"example.com/": resp}, public_resolver)
    assert exc.value.code == "unsupported_content_type"


@pytest.mark.parametrize(
    "ctype,expected",
    [
        ("text/html", "text/html"),
        ("TEXT/HTML; charset=ISO-8859-1", "text/html"),
        ("application/xhtml+xml", "application/xhtml+xml"),
        ("application/pdf", "application/pdf"),
        ("text/plain", "text/plain"),
    ],
)
def test_supported_content_types(ctype: str, expected: str, public_resolver) -> None:
    resp = httpx.Response(200, content=b"data", headers={"content-type": ctype})
    assert fetch("https://example.com/", {"example.com/": resp}, public_resolver).content_type == expected


# ---------------------------------------------------------------- robots


def robots_routes(robots: httpx.Response | Exception) -> dict:
    return {"example.com/robots.txt": robots, "example.com/private/page": html_response(), "example.com/ok": html_response()}


ROBOTS_BODY = b"User-agent: *\nDisallow: /private/\n"


def test_robots_disallow_raises(public_resolver) -> None:
    routes = robots_routes(httpx.Response(200, content=ROBOTS_BODY, headers={"content-type": "text/plain"}))
    log: list[httpx.Request] = []
    with pytest.raises(FetchError) as exc:
        fetch("https://example.com/private/page", routes, public_resolver, respect_robots=True, log=log)
    assert exc.value.code == "robots_disallowed"
    assert [r.url.path for r in log] == ["/robots.txt"]  # the page itself was never requested


def test_robots_specific_agent_rule(public_resolver) -> None:
    body = b"User-agent: RealityGapBot\nDisallow: /\n\nUser-agent: *\nAllow: /\n"
    routes = robots_routes(httpx.Response(200, content=body, headers={"content-type": "text/plain"}))
    with pytest.raises(FetchError) as exc:
        fetch("https://example.com/ok", routes, public_resolver, respect_robots=True)
    assert exc.value.code == "robots_disallowed"


def test_robots_allows_other_paths(public_resolver) -> None:
    routes = robots_routes(httpx.Response(200, content=ROBOTS_BODY, headers={"content-type": "text/plain"}))
    r = fetch("https://example.com/ok", routes, public_resolver, respect_robots=True)
    assert r.http_status == 200
    assert r.warnings == []


def test_robots_404_means_allowed_without_warning(public_resolver) -> None:
    routes = robots_routes(httpx.Response(404))
    r = fetch("https://example.com/private/page", routes, public_resolver, respect_robots=True)
    assert r.warnings == []


@pytest.mark.parametrize(
    "robots",
    [httpx.Response(503), httpx.ReadTimeout("slow"), httpx.ConnectError("down")],
)
def test_robots_fetch_failure_allows_with_warning(robots, public_resolver) -> None:
    r = fetch("https://example.com/private/page", robots_routes(robots), public_resolver, respect_robots=True)
    assert r.http_status == 200
    assert len(r.warnings) == 1
    assert "robots.txt" in r.warnings[0]


def test_robots_not_followed_into_private_network(public_resolver) -> None:
    routes = robots_routes(httpx.Response(302, headers={"location": "http://127.0.0.1/robots.txt"}))
    log: list[httpx.Request] = []
    r = fetch("https://example.com/ok", routes, public_resolver, respect_robots=True, log=log)
    assert r.warnings  # robots unavailable -> warning, still no private request
    assert all(req.url.host == PUBLIC for req in log)


def test_is_allowed_by_robots_with_injected_fetch() -> None:
    def make(body: bytes, status: int = 200):
        def fetcher(url: str) -> FetchResult:
            assert url == "https://example.com/robots.txt"
            from datetime import UTC, datetime

            return FetchResult(url, url, status, "text/plain", body, datetime.now(UTC), [])

        return fetcher

    warnings: list[str] = []
    assert is_allowed_by_robots("https://example.com/a", fetch=make(b"User-agent: *\nDisallow: /a\n")) is False
    assert is_allowed_by_robots("https://example.com/b", fetch=make(b"User-agent: *\nDisallow: /a\n")) is True
    assert is_allowed_by_robots("https://example.com/a", fetch=make(b"", 404), warnings=warnings) is True
    assert warnings == []
    assert is_allowed_by_robots("https://example.com/a", fetch=make(b"", 500), warnings=warnings) is True
    assert len(warnings) == 1

    def failing(url: str) -> FetchResult:
        raise FetchError("fetch_timeout", "slow")

    assert is_allowed_by_robots("https://example.com/a", fetch=failing, warnings=warnings) is True
    assert len(warnings) == 2


# ---------------------------------------------------------------- QA: decompression bombs
def _gzip_zeros(n_bytes: int) -> bytes:
    import zlib

    comp = zlib.compressobj(9, zlib.DEFLATED, 31)
    block = b"\0" * (1 << 20)
    out = bytearray()
    for _ in range(n_bytes // len(block)):
        out += comp.compress(block)
    out += comp.flush()
    return bytes(out)


class _RawStream(httpx.SyncByteStream):
    def __init__(self, data: bytes, chunk: int = 65536) -> None:
        self.data, self.chunk = data, chunk

    def __iter__(self):
        for i in range(0, len(self.data), self.chunk):
            yield self.data[i : i + self.chunk]


@pytest.mark.parametrize("layers", [1, 2])
def test_qa_compression_bomb_bounded_memory(layers: int, public_resolver) -> None:
    """A small compressed body must not be inflated far beyond ``max_bytes`` in memory."""
    import tracemalloc
    import zlib

    body = _gzip_zeros(64 << 20)  # 64 MiB of zeros, ~64 KB compressed
    for _ in range(layers - 1):
        comp = zlib.compressobj(9, zlib.DEFLATED, 31)
        body = comp.compress(body) + comp.flush()
    encoding = ", ".join(["gzip"] * layers)
    resp = httpx.Response(
        200, stream=_RawStream(body), headers={"content-type": "text/html", "content-encoding": encoding}
    )
    tracemalloc.start()
    try:
        with pytest.raises(FetchError) as exc:
            fetch("https://example.com/", {"example.com/": resp}, public_resolver,
                  limits=FetchLimits(max_bytes=1_000_000))
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert exc.value.code in {"too_large", "unsupported_content_type"}
    assert peak < 16_000_000, f"peak memory {peak} bytes while inflating"


def test_qa_gzip_body_still_decoded(public_resolver) -> None:
    import gzip

    resp = httpx.Response(
        200,
        stream=_RawStream(gzip.compress(HTML), chunk=7),
        headers={"content-type": "text/html", "content-encoding": "gzip"},
    )
    assert fetch("https://example.com/", {"example.com/": resp}, public_resolver).body == HTML
