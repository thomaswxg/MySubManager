from __future__ import annotations

import socket

import httpx
import pytest
from cryptography.fernet import Fernet

from app.core.logging_utils import mask_secret, mask_url, redact_sensitive
from app.core.security import CryptoManager, EncryptionError, SSRFError, validate_subscription_url
from app.services.subscription_service import fetch_subscription_content


def test_crypto_roundtrip_and_invalid_keys():
    key1 = Fernet.generate_key().decode("utf-8")
    key2 = Fernet.generate_key().decode("utf-8")

    cm1 = CryptoManager(key=key1)
    cm2 = CryptoManager(key=key2)

    secret = "https://sub.example.com/api/v1/client/subscribe?token=supersecret123"
    encrypted = cm1.encrypt(secret)
    assert encrypted != secret
    assert cm1.decrypt(encrypted) == secret

    # Wrong key fails cleanly
    with pytest.raises(EncryptionError):
        cm2.decrypt(encrypted)

    # Missing or malformed key fails cleanly
    with pytest.raises(EncryptionError):
        CryptoManager(key="")
    with pytest.raises(EncryptionError):
        CryptoManager(key="not-a-valid-fernet-key")


def test_redaction_and_masking():
    url = "https://airport.example.com/sub/abcdef123456?token=secret999"
    masked = mask_url(url)
    assert "airport.example.com" in masked
    assert "secret999" not in masked
    assert "abcdef123456" not in masked

    assert mask_secret("12345678-1234-1234-1234-1234567890ab") == "123***0ab"
    assert mask_secret("short") == "***"

    log_line = "Failed fetching https://my.sub/feed?token=abc123 uuid=123e4567-e89b-12d3-a456-426614174000"
    redacted = redact_sensitive(log_line)
    assert "abc123" not in redacted
    assert "123e4567-e89b-12d3-a456-426614174000" not in redacted


@pytest.mark.parametrize(
    "bad_url",
    [
        "",
        "file:///etc/passwd",
        "ftp://example.com/sub",
        "http://localhost/sub",
        "https://127.0.0.1/sub",
        "https://10.0.0.1/sub",
        "https://192.168.1.10/sub",
        "https://172.16.5.4/sub",
        "http://169.254.169.254/latest/meta-data/",
        "https://100.64.0.10/sub",
        "https://[::1]/sub",
        "https://internal.local/sub",
    ],
)
def test_ssrf_blocks_disallowed_urls(bad_url: str):
    with pytest.raises(SSRFError):
        validate_subscription_url(bad_url, allow_private=False, resolve_dns=False)


def test_ssrf_blocks_dns_resolving_to_private_ip(monkeypatch: pytest.MonkeyPatch):
    def fake_getaddrinfo(host, port, type=0):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.168.0.55", port))]

    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)
    with pytest.raises(SSRFError):
        validate_subscription_url("https://rebind.example.com/sub", allow_private=False, resolve_dns=True)


@pytest.mark.asyncio
async def test_fetch_subscription_blocks_redirect_to_private_ip_and_oversize(monkeypatch: pytest.MonkeyPatch):
    def fake_getaddrinfo(host, port, type=0):
        if host == "public.example.com":
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port))]

    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)

    def redirect_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"Location": "http://127.0.0.1:8080/admin"})

    transport = httpx.MockTransport(redirect_handler)
    orig_async_client = httpx.AsyncClient

    def patched_client(*args, **kwargs):
        kwargs["transport"] = transport
        return orig_async_client(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", patched_client)

    with pytest.raises(SSRFError):
        await fetch_subscription_content("https://public.example.com/sub")


@pytest.mark.asyncio
async def test_fetch_subscription_blocks_oversized_response(monkeypatch: pytest.MonkeyPatch):
    def fake_getaddrinfo(host, port, type=0):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]

    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)
    monkeypatch.setenv("SUBSCRIPTION_MAX_BYTES", "128")
    from app.core.config import get_settings

    get_settings.cache_clear()

    def large_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"A" * 512)

    transport = httpx.MockTransport(large_handler)
    orig_async_client = httpx.AsyncClient

    def patched_client(*args, **kwargs):
        kwargs["transport"] = transport
        return orig_async_client(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", patched_client)

    try:
        with pytest.raises(ValueError, match="maximum allowed size"):
            await fetch_subscription_content("https://public.example.com/sub")
    finally:
        get_settings.cache_clear()
