"""Outbound URL validation and DNS-rebinding-safe HTTP dispatch (SSRF defense).

Rules:
* HTTPS only, no embedded credentials.
* Hostname must resolve and every resolved IP must be globally routable
  (no loopback, RFC1918, link-local / cloud metadata, CGNAT, multicast,
  reserved or IPv4-mapped private addresses).
* ``safe_outbound_post`` pins the resolved IP address at connect time via an
  explicit SNI / Host-header connection so DNS cannot change between check
  and TCP connect (DNS rebinding defense), and disables redirects.
"""
from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlparse

import httpx


class UnsafeUrlError(ValueError):
    """Raised when an outbound URL could reach a non-public target."""


def _resolved_addresses(host: str, port: int, resolver) -> list[str]:
    try:
        infos = resolver(host, port, type=socket.SOCK_STREAM)
    except TypeError:  # resolver without the socket type kwarg
        try:
            infos = resolver(host, port)
        except OSError as exc:
            raise UnsafeUrlError(f"webhook host could not be resolved: {host}") from exc
    except OSError as exc:
        raise UnsafeUrlError(f"webhook host could not be resolved: {host}") from exc

    addresses: list[str] = []
    for info in infos or []:
        sockaddr = info[4] if len(info) > 4 else ()
        if sockaddr:
            addresses.append(str(sockaddr[0]))
    if not addresses:
        raise UnsafeUrlError(f"webhook host could not be resolved: {host}")
    return addresses


def _is_public_address(address: str) -> bool:
    try:
        ip = ipaddress.ip_address(str(address).split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return bool(ip.is_global)


def resolve_pinned_outbound_target(url: str, *, resolver=socket.getaddrinfo) -> tuple[str, str, str, int]:
    """Validate URL and return ``(validated_url, pinned_ip, host, port)``."""
    raw = str(url or "").strip()
    if not raw:
        raise UnsafeUrlError("webhook URL is required")

    parsed = urlparse(raw)
    if parsed.scheme.lower() != "https":
        raise UnsafeUrlError("webhook URL must use https")
    if parsed.username or parsed.password:
        raise UnsafeUrlError("credentials in the webhook URL are not allowed")

    host = (parsed.hostname or "").strip().rstrip(".").lower()
    if not host:
        raise UnsafeUrlError("webhook URL must include a host")
    try:
        port = parsed.port or 443
    except ValueError as exc:
        raise UnsafeUrlError("webhook URL has an invalid port") from exc

    addresses = _resolved_addresses(host, port, resolver)
    for address in addresses:
        if not _is_public_address(address):
            raise UnsafeUrlError(
                f"webhook host resolves to a non-public address: {address}"
            )
    pinned_ip = str(addresses[0]).split("%", 1)[0]
    return raw, pinned_ip, host, port


def validate_outbound_webhook_url(url: str, *, resolver=socket.getaddrinfo) -> str:
    """Return the URL unchanged when safe; raise ``UnsafeUrlError`` otherwise."""
    raw, _, _, _ = resolve_pinned_outbound_target(url, resolver=resolver)
    return raw


def _build_pinned_url(raw_url: str, pinned_ip: str, port: int) -> tuple[str, str]:
    parsed = urlparse(raw_url)
    host_lit = f"[{pinned_ip}]" if ":" in pinned_ip else pinned_ip
    default_port = parsed.port is None
    netloc = host_lit if default_port else f"{host_lit}:{port}"
    pinned_url = parsed._replace(netloc=netloc).geturl()
    host_header = parsed.hostname or ""
    if not default_port:
        host_header = f"{host_header}:{port}"
    return pinned_url, host_header


def safe_outbound_post(
    url: str,
    *,
    json_body: dict | None = None,
    content: bytes | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 8.0,
    resolver=socket.getaddrinfo,
    transport=None,
) -> httpx.Response:
    """Validate and POST to a resolved, IP-pinned public HTTPS endpoint."""
    raw, pinned_ip, host, port = resolve_pinned_outbound_target(url, resolver=resolver)
    pinned_url, host_header = _build_pinned_url(raw, pinned_ip, port)
    req_headers = dict(headers or {})
    req_headers.setdefault("Host", host_header)
    extensions = {"sni_hostname": host}
    kwargs: dict = {
        "headers": req_headers,
        "timeout": timeout,
        "follow_redirects": False,
        "extensions": extensions,
    }
    if content is not None:
        kwargs["content"] = content
    elif json_body is not None:
        kwargs["json"] = json_body

    with httpx.Client(transport=transport, follow_redirects=False, timeout=timeout) as client:
        return client.post(pinned_url, **kwargs)
