from __future__ import annotations

import re
from urllib.parse import urlsplit

_URL_REGEX = re.compile(r"(https?://[^\s'\"<>]+)", re.IGNORECASE)
_SENSITIVE_QUERY_KEYS = ("token", "key", "secret", "pass", "password", "auth", "uuid", "sid")
_UUID_REGEX = re.compile(
    r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"
)


def mask_url(url: str) -> str:
    """Mask path/query/credentials in a URL while keeping scheme and host recognizable."""
    if not url:
        return ""
    try:
        parts = urlsplit(url)
        host = parts.hostname or "***"
        port_part = f":{parts.port}" if parts.port else ""
        scheme = parts.scheme or "https"
        path = parts.path or ""
        if len(path) > 8:
            masked_path = f"{path[:4]}***"
        elif path:
            masked_path = "/***"
        else:
            masked_path = ""
        query_hint = "?***" if parts.query else ""
        return f"{scheme}://{host}{port_part}{masked_path}{query_hint}"
    except Exception:
        return "***"


def mask_secret(value: str, visible: int = 3) -> str:
    """Mask a secret credential such as a UUID or password."""
    if not value:
        return ""
    if len(value) <= visible * 2:
        return "***"
    return f"{value[:visible]}***{value[-visible:]}"


def redact_sensitive(text: str) -> str:
    """Redact URLs, UUIDs, and credential tokens from log or error messages."""
    if not text:
        return ""
    redacted = _URL_REGEX.sub(lambda m: mask_url(m.group(1)), text)
    redacted = _UUID_REGEX.sub("***-uuid-***", redacted)
    for key in _SENSITIVE_QUERY_KEYS:
        redacted = re.sub(
            rf"({key}\s*[:=]\s*)([^\s,;\"'&]+)",
            r"\1***",
            redacted,
            flags=re.IGNORECASE,
        )
    return redacted
