"""SSRF-safe URL validation.

``validate_url`` is a pure function apart from DNS resolution, which is injectable.
Rules:

* only ``http`` / ``https``; no userinfo; no backslashes / control characters;
* host must be a registered-looking name (contains a dot, not localhost / ``.local`` /
  ``.internal`` ...) or an IP literal;
* IPv4 literals in decimal / octal / hex / short forms (``2130706433``, ``0x7f.1``,
  ``0177.0.0.1``) are parsed the way browsers / ``inet_aton`` do, then checked as IPs;
* EVERY resolved address (A and AAAA) must be globally routable. Loopback, private,
  link-local, multicast, reserved, unspecified, CGNAT (100.64/10), 0.0.0.0/8, cloud metadata
  addresses, and IPv4-mapped / 6to4 / Teredo / NAT64 / IPv4-compatible IPv6 forms of those are
  rejected.

The checks use the ``ipaddress`` module on parsed addresses, never string matching on the URL.
"""

from __future__ import annotations

import ipaddress
import re
import socket
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urlsplit

from .errors import FetchError, UnsafeURLError

Resolver = Callable[[str], list[str]]

MAX_URL_LENGTH = 2048
_ALLOWED_SCHEMES = {"http": 80, "https": 443}
_BLOCKED_SUFFIXES = (
    ".localhost",
    ".local",
    ".localdomain",
    ".internal",
    ".intranet",
    ".lan",
    ".home.arpa",
)
_METADATA_IPS = {
    ipaddress.ip_address("169.254.169.254"),
    ipaddress.ip_address("169.254.170.2"),
    ipaddress.ip_address("100.100.100.200"),
    ipaddress.ip_address("fd00:ec2::254"),
}
_LABEL = r"[a-z0-9_]([a-z0-9_-]{0,61}[a-z0-9_])?"
_HOST_RE = re.compile(rf"^{_LABEL}(\.{_LABEL})*$")
_HEX_RE = re.compile(r"^0[xX][0-9a-fA-F]*$")
_NAT64_HIGH = 0x0064FF9B << 64  # 64:ff9b::/96, as (ip >> 32)


@dataclass(frozen=True)
class ValidatedURL:
    url: str
    host: str
    port: int
    resolved_ips: list[str]


def _unsafe(message: str) -> UnsafeURLError:
    return UnsafeURLError("unsafe_url", message)


def default_resolver(host: str) -> list[str]:
    """Resolve all A/AAAA records via the system resolver."""
    infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    seen: list[str] = []
    for info in infos:
        addr = str(info[4][0]).split("%", 1)[0]
        if addr not in seen:
            seen.append(addr)
    return seen


def is_unsafe_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """True if connecting to ``ip`` could reach internal / non-public infrastructure."""
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            return is_unsafe_ip(ip.ipv4_mapped)
        if ip.sixtofour is not None or ip.teredo is not None:
            return True
        raw = int(ip)
        if raw >> 32 == 0:  # ::/96 IPv4-compatible (includes :: and ::1)
            return True
        if raw >> 32 == _NAT64_HIGH:  # 64:ff9b::/96 NAT64
            return is_unsafe_ip(ipaddress.IPv4Address(raw & 0xFFFFFFFF))
    if ip in _METADATA_IPS:
        return True
    return (
        not ip.is_global
        or ip.is_loopback
        or ip.is_private
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def _parse_ipv4_number(part: str) -> int:
    if part == "":
        raise ValueError("empty part")
    if _HEX_RE.match(part):
        return int(part[2:] or "0", 16)
    if part.isdigit() and part.isascii():
        if len(part) > 1 and part.startswith("0"):
            return int(part, 8)  # raises ValueError for digits 8/9
        return int(part, 10)
    raise ValueError("not numeric")


def _parse_loose_ipv4(host: str) -> ipaddress.IPv4Address | None:
    """Parse inet_aton-style IPv4. Returns None when ``host`` is not numeric-looking."""
    parts = host.split(".")
    last = parts[-1]
    if not ((last.isdigit() and last.isascii()) or _HEX_RE.match(last)):
        return None
    if len(parts) > 4:
        raise _unsafe("malformed numeric IP address")
    try:
        nums = [_parse_ipv4_number(p) for p in parts]
    except ValueError as exc:
        raise _unsafe("malformed numeric IP address") from exc
    *head, tail = nums
    if any(n > 255 for n in head) or tail >= 256 ** (5 - len(parts)):
        raise _unsafe("numeric IP address out of range")
    value = tail
    for i, n in enumerate(head):
        value |= n << (8 * (3 - i))
    return ipaddress.IPv4Address(value)


def _check_name(host: str) -> None:
    if len(host) > 253 or not _HOST_RE.match(host):
        raise _unsafe("invalid host name")
    if "." not in host:
        raise _unsafe("single-label host names are not allowed")
    if host == "localhost" or host.endswith(_BLOCKED_SUFFIXES):
        raise _unsafe("internal host names are not allowed")


def validate_url(url: str, *, resolver: Resolver | None = None) -> ValidatedURL:
    """Validate ``url`` for safe server-side fetching. Raises ``UnsafeURLError``.

    DNS failures raise ``FetchError`` with code ``network_error``.
    """
    if not isinstance(url, str) or not url.strip():
        raise _unsafe("empty URL")
    url = url.strip()
    if len(url) > MAX_URL_LENGTH:
        raise _unsafe("URL too long")
    if "\\" in url or any(ord(c) <= 0x20 or ord(c) == 0x7F for c in url):
        raise _unsafe("URL contains illegal characters")
    try:
        parts = urlsplit(url)
        port = parts.port
        raw_host = parts.hostname
    except ValueError as exc:
        raise _unsafe(f"malformed URL: {exc}") from exc
    scheme = parts.scheme.lower()
    if scheme not in _ALLOWED_SCHEMES:
        raise _unsafe("only http and https URLs are allowed")
    if "@" in parts.netloc:
        raise _unsafe("credentials in URL are not allowed")
    if not raw_host:
        raise _unsafe("URL has no host")
    if port == 0:
        raise _unsafe("invalid port")
    port = port or _ALLOWED_SCHEMES[scheme]
    if "%" in raw_host:
        raise _unsafe("percent-encoding / zone ids in host are not allowed")

    host = raw_host.rstrip(".")
    if not host:
        raise _unsafe("URL has no host")
    literal: ipaddress.IPv4Address | ipaddress.IPv6Address | None = None
    if ":" in host:
        try:
            literal = ipaddress.IPv6Address(host)
        except ValueError as exc:
            raise _unsafe("malformed IPv6 address") from exc
    else:
        if not host.isascii():
            try:
                host = host.encode("idna").decode("ascii")
            except UnicodeError as exc:
                raise _unsafe("invalid internationalized host name") from exc
        host = host.lower()
        literal = _parse_loose_ipv4(host)
        if literal is None:
            _check_name(host)

    if literal is not None:
        ips = [literal]
        canonical_host = str(literal)
    else:
        canonical_host = host
        resolve = resolver or default_resolver
        try:
            raw_ips = resolve(host)
        except OSError as exc:
            raise FetchError("network_error", f"DNS resolution failed for {host}") from exc
        if not raw_ips:
            raise FetchError("network_error", f"DNS resolution returned no addresses for {host}")
        ips = []
        for raw in raw_ips:
            try:
                ips.append(ipaddress.ip_address(str(raw).split("%", 1)[0]))
            except ValueError as exc:
                raise _unsafe(f"resolver returned an invalid address: {raw!r}") from exc

    for ip in ips:
        if is_unsafe_ip(ip):
            raise _unsafe(f"host resolves to a non-public address ({ip})")
    return ValidatedURL(url=url, host=canonical_host, port=port, resolved_ips=[str(ip) for ip in ips])
