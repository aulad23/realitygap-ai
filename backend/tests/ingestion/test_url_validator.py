from __future__ import annotations

import pytest

from app.ingestion import FetchError, UnsafeURLError, validate_url


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost/",
        "http://LOCALHOST:8000/x",
        "http://app.localhost/",
        "http://printer.local/",
        "http://metadata.google.internal/computeMetadata/v1/",
        "http://intranet/",
        "http://127.0.0.1/",
        "http://127.1/",
        "http://10.0.0.5/",
        "http://172.16.0.1/",
        "http://172.31.255.255/",
        "http://192.168.1.1/",
        "http://169.254.169.254/latest/meta-data/",
        "http://100.64.0.1/",
        "http://0.0.0.0/",
        "http://0.1.2.3/",
        "http://224.0.0.1/",
        "http://240.0.0.1/",
        "http://[::1]/",
        "http://[::]/",
        "http://[fd00::1]/",
        "http://[fd00:ec2::254]/",
        "http://[fe80::1]/",
        "http://[::ffff:127.0.0.1]/",
        "http://[::ffff:7f00:1]/",
        "http://[::ffff:10.0.0.1]/",
        "http://[::ffff:169.254.169.254]/",
        "http://[64:ff9b::7f00:1]/",
        "http://[2002:7f00:1::]/",
        "http://2130706433/",  # decimal 127.0.0.1
        "http://0x7f000001/",  # hex
        "http://0x7f.1/",  # mixed hex/short
        "http://0177.0.0.1/",  # octal
        "http://017700000001/",  # octal whole
        "http://127.0.0.1./",  # trailing dot
        "http://2852039166/",  # decimal 169.254.169.254
    ],
)
def test_unsafe_hosts_rejected(url: str, public_resolver) -> None:
    with pytest.raises(UnsafeURLError) as exc:
        validate_url(url, resolver=public_resolver)
    assert exc.value.code == "unsafe_url"


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "ftp://example.com/x",
        "javascript:alert(1)",
        "data:text/html,<script>1</script>",
        "gopher://example.com/",
        "//example.com/path",
        "example.com/path",
        "",
        "   ",
        "http://",
        "http:///path",
        "http://user:pass@example.com/",
        "http://example.com@127.0.0.1/",
        "http://example.com\\@127.0.0.1/",
        "http://exa mple.com/",
        "http://example.com:0/",
        "http://example.com:99999/",
        "http://[::1/",
        "http://999.1.1.1/",
        "http://1.2.3.4.5/",
        "http://0x/",
        "http://08.1.1.1/",
        "http://%7f.0.0.1/",
        "http://example.com\n.evil.com/",
    ],
)
def test_malformed_or_forbidden_urls_rejected(url: str, public_resolver) -> None:
    with pytest.raises(UnsafeURLError):
        validate_url(url, resolver=public_resolver)


def test_any_unsafe_resolved_ip_rejects() -> None:
    mixed = lambda host: ["93.184.216.34", "10.0.0.7"]
    with pytest.raises(UnsafeURLError):
        validate_url("https://example.com/", resolver=mixed)
    v6 = lambda host: ["93.184.216.34", "::1"]
    with pytest.raises(UnsafeURLError):
        validate_url("https://example.com/", resolver=v6)


def test_resolver_returning_garbage_rejected() -> None:
    with pytest.raises(UnsafeURLError):
        validate_url("https://example.com/", resolver=lambda h: ["not-an-ip"])


def test_dns_failure_is_network_error() -> None:
    def boom(host: str) -> list[str]:
        raise OSError("nxdomain")

    with pytest.raises(FetchError) as exc:
        validate_url("https://example.com/", resolver=boom)
    assert exc.value.code == "network_error"
    with pytest.raises(FetchError):
        validate_url("https://example.com/", resolver=lambda h: [])


def test_valid_public_url(public_resolver) -> None:
    v = validate_url("https://Example.COM/a/b?q=1#frag", resolver=public_resolver)
    assert v.host == "example.com"
    assert v.port == 443
    assert v.resolved_ips == ["93.184.216.34"]
    assert v.url.startswith("https://Example.COM/")


def test_explicit_port_and_http_default(public_resolver) -> None:
    assert validate_url("http://example.com/", resolver=public_resolver).port == 80
    assert validate_url("http://example.com:8080/", resolver=public_resolver).port == 8080


def test_ipv6_public_literal_allowed_without_resolver() -> None:
    v = validate_url("http://[2606:4700:4700::1111]/")
    assert v.resolved_ips == ["2606:4700:4700::1111"]


def test_public_ipv4_literal_decimal_allowed() -> None:
    v = validate_url("http://1572395042/")  # 93.184.216.34
    assert v.resolved_ips == ["93.184.216.34"]


def test_resolver_is_not_called_for_ip_literals() -> None:
    def resolver(host: str) -> list[str]:  # pragma: no cover - must not be called
        raise AssertionError("resolver must not be used for IP literals")

    validate_url("http://93.184.216.34/", resolver=resolver)


def test_idna_host_is_punycoded(public_resolver) -> None:
    seen: list[str] = []

    def resolver(host: str) -> list[str]:
        seen.append(host)
        return ["93.184.216.34"]

    validate_url("https://bücher.example/", resolver=resolver)
    assert seen == ["xn--bcher-kva.example"]
