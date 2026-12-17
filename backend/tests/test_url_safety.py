"""SSRF validation for recruiter-supplied outbound webhook URLs."""
import socket

import pytest

from core.url_safety import UnsafeUrlError, validate_outbound_webhook_url


def _resolver(*addresses):
    def resolve(host, port, type=None):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (addr, port)) for addr in addresses]
    return resolve


@pytest.mark.parametrize("address", [
    "127.0.0.1",
    "10.1.2.3",
    "192.168.1.10",
    "172.16.5.5",
    "169.254.169.254",   # cloud metadata
    "::1",
    "::ffff:127.0.0.1",  # IPv4-mapped loopback
    "100.64.0.1",       # CGNAT
    "0.0.0.0",
])
def test_rejects_non_public_targets(address):
    with pytest.raises(UnsafeUrlError):
        validate_outbound_webhook_url("https://hooks.example.com/x", resolver=_resolver(address))


def test_accepts_public_target():
    url = "https://hooks.example.com/x"
    assert validate_outbound_webhook_url(url, resolver=_resolver("93.184.216.34")) == url


def test_requires_https():
    with pytest.raises(UnsafeUrlError):
        validate_outbound_webhook_url("http://hooks.example.com/x", resolver=_resolver("93.184.216.34"))


def test_rejects_credentials_and_empty_host():
    with pytest.raises(UnsafeUrlError):
        validate_outbound_webhook_url("https://user:pass@hooks.example.com/x", resolver=_resolver("93.184.216.34"))
    with pytest.raises(UnsafeUrlError):
        validate_outbound_webhook_url("https:///x", resolver=_resolver("93.184.216.34"))
    with pytest.raises(UnsafeUrlError):
        validate_outbound_webhook_url("", resolver=_resolver("93.184.216.34"))


def test_rejects_unresolvable_host():
    def failing(host, port, type=None):
        raise socket.gaierror("nope")

    with pytest.raises(UnsafeUrlError):
        validate_outbound_webhook_url("https://hooks.example.com/x", resolver=failing)


def test_direct_metadata_ip_is_rejected_without_dns():
    with pytest.raises(UnsafeUrlError):
        validate_outbound_webhook_url("https://169.254.169.254/latest/meta-data/")


def test_recruiter_helper_uses_the_validator():
    from routes import recruiter_routes

    assert recruiter_routes._is_safe_external_url("http://169.254.169.254/") is False
    assert recruiter_routes._is_safe_external_url("https://127.0.0.1/") is False
    assert recruiter_routes._is_safe_external_url("https://93.184.216.34/") is True
