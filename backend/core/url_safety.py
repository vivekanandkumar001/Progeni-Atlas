"""Outbound URL validation for user-supplied webhook targets (SSRF defense).

Rules: https only, no embedded credentials, the hostname must resolve, and every
resolved address must be globally routable (no loopback, RFC1918, link-local /
cloud metadata, CGNAT, multicast, reserved or IPv4-mapped-private addresses).

Residual risk: DNS can change between validation and the actual connection
(rebinding). Callers must also disable redirects so a public URL cannot bounce
to an internal one.
"""
from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlparse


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

    addresses = []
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


def validate_outbound_webhook_url(url: str, *, resolver=socket.getaddrinfo) -> str:
    """Return the URL unchanged when safe; raise ``UnsafeUrlError`` otherwise."""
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

    for address in _resolved_addresses(host, port, resolver):
        if not _is_public_address(address):
            raise UnsafeUrlError(
                f"webhook host resolves to a non-public address: {address}"
            )
    return raw
