from __future__ import annotations

import ipaddress
import socket
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlsplit

import bcrypt
import jwt
from cryptography.fernet import Fernet, InvalidToken

from app.core.config import get_settings
from app.core.logging_utils import mask_url

_CGNAT_NETWORK = ipaddress.ip_network("100.64.0.0/10")
_BLOCKED_HOSTNAMES = {
    "localhost",
    "localhost.localdomain",
    "metadata.google.internal",
    "metadata",
    "169.254.169.254",
}


class EncryptionError(Exception):
    """Raised when encryption or decryption fails due to missing or invalid key/ciphertext."""


class SSRFError(ValueError):
    """Raised when a URL fails SSRF validation."""


class CryptoManager:
    """Encrypts and decrypts subscription URLs and sensitive credentials using Fernet."""

    def __init__(self, key: Optional[str] = None) -> None:
        raw_key = key if key is not None else get_settings().resolve_encryption_key()
        if not raw_key or not raw_key.strip():
            raise EncryptionError("Encryption key is missing")
        try:
            self._fernet = Fernet(raw_key.strip().encode("utf-8"))
        except Exception as exc:
            raise EncryptionError("Invalid Fernet encryption key") from exc

    def encrypt(self, plaintext: str) -> str:
        if not plaintext:
            return ""
        try:
            return self._fernet.encrypt(plaintext.encode("utf-8")).decode("utf-8")
        except Exception as exc:
            raise EncryptionError("Failed to encrypt payload") from exc

    def decrypt(self, ciphertext: str) -> str:
        if not ciphertext:
            return ""
        try:
            return self._fernet.decrypt(ciphertext.encode("utf-8")).decode("utf-8")
        except InvalidToken as exc:
            raise EncryptionError("Failed to decrypt payload with the configured key") from exc
        except Exception as exc:
            raise EncryptionError("Decryption error") from exc


def hash_password(password: str) -> str:
    salt = bcrypt.gensalt(rounds=12)
    return bcrypt.hashpw(password.encode("utf-8"), salt).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except Exception:
        return False


def create_access_token(
    user_id: int,
    username: str,
    role: str,
    token_version: int = 1,
    expires_delta: Optional[timedelta] = None,
) -> Tuple[str, str, datetime]:
    settings = get_settings()
    now = datetime.now(timezone.utc)
    expire = now + (expires_delta or timedelta(minutes=settings.jwt_expire_minutes))
    jti = uuid.uuid4().hex
    payload: Dict[str, Any] = {
        "sub": str(user_id),
        "username": username,
        "role": role,
        "ver": token_version,
        "jti": jti,
        "iat": int(now.timestamp()),
        "exp": int(expire.timestamp()),
    }
    token = jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)
    return token, jti, expire


def decode_access_token(token: str) -> Dict[str, Any]:
    settings = get_settings()
    return jwt.decode(token, settings.jwt_secret_key, algorithms=[settings.jwt_algorithm])


def is_ip_blocked(ip_str: str) -> bool:
    """Check whether an IP address is private, loopback, link-local, CGNAT, or otherwise unsafe."""
    try:
        ip_obj = ipaddress.ip_address(ip_str)
    except ValueError:
        return True

    if (
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
    ):
        return True

    if isinstance(ip_obj, ipaddress.IPv4Address) and ip_obj in _CGNAT_NETWORK:
        return True

    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
        return is_ip_blocked(str(ip_obj.ipv4_mapped))

    return False


def validate_subscription_url(
    url: str,
    *,
    allow_private: Optional[bool] = None,
    allow_http: Optional[bool] = None,
    resolve_dns: bool = True,
) -> Tuple[str, List[str]]:
    """
    Validate a subscription URL against SSRF rules.

    Returns (normalized_url, resolved_ips). Raises SSRFError on violation.
    """
    settings = get_settings()
    if allow_private is None:
        allow_private = settings.allow_private_subscription_urls
    if allow_http is None:
        allow_http = settings.allow_http_subscription_urls

    raw = (url or "").strip()
    if not raw:
        raise SSRFError("Subscription URL cannot be empty")
    if len(raw) > 2048:
        raise SSRFError("Subscription URL is too long")

    parts = urlsplit(raw)
    scheme = (parts.scheme or "").lower()
    allowed_schemes = {"https", "http"} if allow_http else {"https"}
    if scheme not in allowed_schemes:
        raise SSRFError(f"Unsupported URL scheme: {scheme or 'none'}")

    hostname = (parts.hostname or "").strip().lower()
    if not hostname:
        raise SSRFError("Subscription URL must include a valid host")

    if not allow_private:
        if hostname in _BLOCKED_HOSTNAMES or hostname.endswith((".local", ".internal", ".localhost")):
            raise SSRFError(f"Blocked subscription host: {mask_url(raw)}")

        # Direct IP literal check
        try:
            ipaddress.ip_address(hostname)
        except ValueError:
            pass
        else:
            if is_ip_blocked(hostname):
                raise SSRFError(f"Blocked private or reserved IP address: {mask_url(raw)}")
            return raw, [hostname]

    resolved_ips: List[str] = []
    if resolve_dns:
        port = parts.port or (443 if scheme == "https" else 80)
        try:
            infos = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
        except socket.gaierror as exc:
            raise SSRFError(f"Failed to resolve subscription host: {hostname}") from exc

        for info in infos:
            ip_str = info[4][0]
            # Strip IPv6 zone index if present
            ip_clean = ip_str.split("%")[0]
            if not allow_private and is_ip_blocked(ip_clean):
                raise SSRFError(f"Subscription host resolved to blocked IP: {mask_url(raw)}")
            if ip_clean not in resolved_ips:
                resolved_ips.append(ip_clean)

        if not resolved_ips:
            raise SSRFError(f"No IP addresses resolved for host: {hostname}")

    return raw, resolved_ips
