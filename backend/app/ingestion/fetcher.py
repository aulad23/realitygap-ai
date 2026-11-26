"""SSRF-hardened HTTP fetcher.

Design decisions
----------------
* ``follow_redirects=False``; redirects are followed manually and EVERY hop (including the
  first) goes through ``validate_url`` again, so a redirect to a private address is refused.
* DNS rebinding protection: **IP pinning**. Each hop is resolved exactly once by
  ``validate_url``; the request is then sent to the validated IP literal while the original
  ``Host`` header is kept and the original hostname is passed as the TLS SNI / certificate
  verification name (``sni_hostname`` request extension). There is therefore no second DNS
  lookup that an attacker-controlled resolver could answer differently. This was chosen over
  "re-resolve and compare" because the compare approach still has a time-of-check/time-of-use
  window between the second lookup and the actual connect.
* Environment proxies are ignored (``trust_env=False``): a proxy would resolve names itself and
  bypass the pinning.
* Body is streamed (decoded bytes are counted, so compression bombs are bounded), aborted past
  ``max_bytes`` and ``Content-Length`` is checked up front. Connect/read timeouts are set on the
  httpx client and a total deadline is enforced across hops and chunks.
* Only whitelisted content types are accepted. Nothing is ever executed or rendered.
* robots.txt is fetched through the same safe path (``is_allowed_by_robots``).
"""

from __future__ import annotations

import time
import zlib
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from urllib.parse import urldefrag, urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import httpx

from .errors import FetchError, IngestionError
from .url_validator import Resolver, ValidatedURL, validate_url

USER_AGENT = "RealityGapBot/0.1 (+local MVP)"
ROBOTS_TOKEN = "RealityGapBot"
ALLOWED_CONTENT_TYPES = frozenset(
    {"text/html", "application/xhtml+xml", "application/pdf", "text/plain"}
)
_REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})
_ROBOTS_MAX_BYTES = 512_000
_IDENTITY_ENCODINGS = frozenset({"", "identity"})
_ZLIB_ENCODINGS = frozenset({"gzip", "x-gzip", "deflate"})


@dataclass(frozen=True)
class FetchLimits:
    max_bytes: int = 5_000_000
    connect_timeout: float = 5
    read_timeout: float = 10
    total_timeout: float = 20
    max_redirects: int = 5


@dataclass(frozen=True)
class FetchResult:
    submitted_url: str
    final_url: str
    http_status: int
    content_type: str
    body: bytes
    retrieved_at: datetime  # UTC
    # URLs that answered with a redirect, in order (empty when there was no redirect).
    redirect_chain: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


RobotsFetch = Callable[[str], FetchResult]
_BeforeHop = Callable[[str], None]


def _host_header(validated: ValidatedURL, scheme: str) -> str:
    host = f"[{validated.host}]" if ":" in validated.host else validated.host
    default = 443 if scheme == "https" else 80
    return host if validated.port == default else f"{host}:{validated.port}"


def _pinned_url(current: str, ip: str, port: int) -> httpx.URL:
    parts = urlsplit(current)
    path = parts.path or "/"
    target = path + (f"?{parts.query}" if parts.query else "")
    host = f"[{ip}]" if ":" in ip else ip
    return httpx.URL(f"{parts.scheme.lower()}://{host}:{port}{target}")


def _map_httpx_error(exc: Exception) -> FetchError:
    if isinstance(exc, httpx.TimeoutException):
        return FetchError("fetch_timeout", "request timed out")
    if isinstance(exc, httpx.InvalidURL):
        return FetchError("unsafe_url", "invalid URL")
    return FetchError("network_error", f"network error: {type(exc).__name__}")


def _decoded_chunks(response: httpx.Response, max_bytes: int) -> Iterator[bytes]:
    """Body chunks, decompressed *incrementally*: never inflates more than ``max_bytes + 1``
    bytes in one step, so small compressed bodies (incl. stacked encodings) cannot blow up
    memory before the size check runs. Only one gzip/deflate layer is accepted."""
    if response.is_stream_consumed:  # in-memory response (tests): already decoded
        yield response.content
        return
    codings = [c.strip().lower() for c in response.headers.get("content-encoding", "").split(",")]
    codings = [c for c in codings if c not in _IDENTITY_ENCODINGS]
    if len(codings) > 1 or (codings and codings[0] not in _ZLIB_ENCODINGS):
        raise FetchError(
            "unsupported_content_type", f"content encoding {', '.join(codings)!r} is not supported"
        )
    if not codings:
        yield from response.iter_raw()
        return
    # gzip: wbits 31; deflate: zlib-wrapped (15) - raw deflate (-15) fallback is decided below.
    decomp = zlib.decompressobj(31 if codings[0] != "deflate" else 15)
    first = codings[0] == "deflate"
    produced = 0
    try:
        for raw in response.iter_raw():
            if first and raw:
                first = False
                if raw[0] & 0x0F != 8:  # no zlib header: raw deflate stream
                    decomp = zlib.decompressobj(-15)
            data = raw
            while data and not decomp.eof:
                out = decomp.decompress(data, max_bytes - produced + 1)
                produced += len(out)
                if out:
                    yield out
                if produced > max_bytes:
                    return
                data = decomp.unconsumed_tail
    except zlib.error as exc:
        raise FetchError("network_error", "response body could not be decompressed") from exc


def _fetch_core(
    url: str,
    *,
    limits: FetchLimits,
    resolver: Resolver | None,
    transport: httpx.BaseTransport | None,
    allowed_types: frozenset[str] | None,
    before_hop: _BeforeHop | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> FetchResult:
    deadline = clock() + limits.total_timeout
    timeout = httpx.Timeout(
        connect=limits.connect_timeout,
        read=limits.read_timeout,
        write=limits.read_timeout,
        pool=limits.connect_timeout,
    )
    current = urldefrag(url.strip())[0]
    chain: list[str] = []
    with httpx.Client(
        transport=transport,
        timeout=timeout,
        follow_redirects=False,
        trust_env=False,
        headers={"User-Agent": USER_AGENT, "Accept-Encoding": "gzip, deflate"},
    ) as client:
        for _hop in range(limits.max_redirects + 1):
            validated = validate_url(current, resolver=resolver)  # raises UnsafeURLError
            if before_hop is not None:
                before_hop(current)
            if clock() > deadline:
                raise FetchError("fetch_timeout", "total fetch time exceeded")
            scheme = urlsplit(current).scheme.lower()
            headers = {
                "Host": _host_header(validated, scheme),
                "Accept": "text/html,application/xhtml+xml,application/pdf,text/plain;q=0.8",
            }
            extensions = {"sni_hostname": validated.host} if scheme == "https" else {}
            last_error: FetchError | None = None
            for ip in validated.resolved_ips:
                request = client.build_request(
                    "GET", _pinned_url(current, ip, validated.port), headers=headers, extensions=extensions
                )
                try:
                    response = client.send(request, stream=True)
                except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
                    last_error = _map_httpx_error(exc)
                    continue
                except httpx.HTTPError as exc:
                    raise _map_httpx_error(exc) from exc
                break
            else:
                assert last_error is not None
                raise last_error

            try:
                status = response.status_code
                if status in _REDIRECT_STATUSES:
                    location = response.headers.get("location")
                    if not location:
                        raise FetchError("http_error", f"HTTP {status} redirect without Location", http_status=status)
                    chain.append(current)
                    if len(chain) > limits.max_redirects:
                        raise FetchError("too_many_redirects", f"more than {limits.max_redirects} redirects")
                    current = urldefrag(urljoin(current, location.strip()))[0]
                    continue
                if status >= 300:
                    raise FetchError("http_error", f"HTTP {status}", http_status=status)

                content_type = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
                if allowed_types is not None and content_type not in allowed_types:
                    raise FetchError(
                        "unsupported_content_type", f"content type {content_type or 'missing'!r} is not supported"
                    )
                declared = response.headers.get("content-length")
                if declared and declared.isdigit() and int(declared) > limits.max_bytes:
                    raise FetchError("too_large", f"declared size {declared} exceeds {limits.max_bytes} bytes")
                body = bytearray()
                for piece in _decoded_chunks(response, limits.max_bytes):
                    body.extend(piece)
                    if len(body) > limits.max_bytes:
                        raise FetchError("too_large", f"response exceeds {limits.max_bytes} bytes")
                    if clock() > deadline:
                        raise FetchError("fetch_timeout", "total fetch time exceeded")
                return FetchResult(
                    submitted_url=url,
                    final_url=current,
                    http_status=status,
                    content_type=content_type,
                    body=bytes(body),
                    retrieved_at=datetime.now(UTC),
                    redirect_chain=chain,
                )
            except httpx.HTTPError as exc:
                raise _map_httpx_error(exc) from exc
            finally:
                response.close()
        raise FetchError("too_many_redirects", f"more than {limits.max_redirects} redirects")


def _default_robots_fetch(
    limits: FetchLimits, resolver: Resolver | None, transport: httpx.BaseTransport | None
) -> RobotsFetch:
    robots_limits = FetchLimits(
        max_bytes=min(limits.max_bytes, _ROBOTS_MAX_BYTES),
        connect_timeout=limits.connect_timeout,
        read_timeout=limits.read_timeout,
        total_timeout=limits.total_timeout,
        max_redirects=min(limits.max_redirects, 3),
    )

    def fetch(robots_url: str) -> FetchResult:
        return _fetch_core(
            robots_url, limits=robots_limits, resolver=resolver, transport=transport, allowed_types=None
        )

    return fetch


def is_allowed_by_robots(
    url: str,
    *,
    fetch: RobotsFetch | None = None,
    user_agent: str = ROBOTS_TOKEN,
    warnings: list[str] | None = None,
) -> bool:
    """Check ``url`` against its origin's robots.txt.

    ``fetch(robots_url)`` must return a ``FetchResult`` (the default uses the same SSRF-safe
    fetcher). Policy: a 4xx robots.txt means "no rules" (allowed); any other failure
    (network error, 5xx, timeout, unsafe redirect...) is treated as allowed but a warning is
    appended to ``warnings``.
    """
    parts = urlsplit(url)
    robots_url = f"{parts.scheme}://{parts.netloc}/robots.txt"
    if fetch is None:
        fetch = _default_robots_fetch(FetchLimits(), None, None)

    def warn(message: str) -> None:
        if warnings is not None and message not in warnings:
            warnings.append(message)

    try:
        result = fetch(robots_url)
    except FetchError as exc:
        if exc.code == "http_error" and exc.http_status is not None and 400 <= exc.http_status < 500:
            return True
        warn(f"robots.txt could not be fetched ({exc.code}); proceeding as allowed")
        return True
    except IngestionError as exc:
        warn(f"robots.txt could not be fetched ({exc.code}); proceeding as allowed")
        return True
    if result.http_status >= 500:
        warn(f"robots.txt returned HTTP {result.http_status}; proceeding as allowed")
        return True
    if result.http_status >= 400:
        return True
    parser = RobotFileParser()
    parser.parse(result.body.decode("utf-8", errors="replace").splitlines())
    return parser.can_fetch(user_agent, url)


def fetch_url(
    url: str,
    *,
    limits: FetchLimits = FetchLimits(),
    resolver: Resolver | None = None,
    transport: httpx.BaseTransport | None = None,
    respect_robots: bool = True,
    robots_fetch: RobotsFetch | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> FetchResult:
    """Safely fetch ``url``. Raises ``UnsafeURLError`` / ``FetchError``."""
    warnings: list[str] = []
    hook: _BeforeHop | None = None
    if respect_robots:
        raw_fetch = robots_fetch or _default_robots_fetch(limits, resolver, transport)
        cache: dict[str, FetchResult | FetchError] = {}

        def cached_fetch(robots_url: str) -> FetchResult:
            if robots_url not in cache:
                try:
                    cache[robots_url] = raw_fetch(robots_url)
                except FetchError as exc:
                    cache[robots_url] = exc
            outcome = cache[robots_url]
            if isinstance(outcome, FetchError):
                raise outcome
            return outcome

        def robots_hook(hop_url: str) -> None:
            if not is_allowed_by_robots(hop_url, fetch=cached_fetch, warnings=warnings):
                raise FetchError("robots_disallowed", f"robots.txt disallows fetching {hop_url}")

        hook = robots_hook

    result = _fetch_core(
        url,
        limits=limits,
        resolver=resolver,
        transport=transport,
        allowed_types=ALLOWED_CONTENT_TYPES,
        before_hop=hook,
        clock=clock,
    )
    if warnings:
        result = FetchResult(**{**result.__dict__, "warnings": warnings})
    return result
