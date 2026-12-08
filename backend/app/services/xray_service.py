from __future__ import annotations

import hashlib
import json
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional, Tuple

from sqlalchemy.orm import Session

from app.converters.base import ConvertResult
from app.converters.clash_converter import ClashConverter
from app.converters.singbox_converter import SingboxConverter
from app.converters.uri_converter import UriConverter
from app.core.security import CryptoManager
from app.database.models import XrayClient, XrayInbound
from app.parsers.base import UnifiedNode, infer_region
from app.schemas.xray import (
    XrayClientCreate,
    XrayClientOut,
    XrayClientRotateRequest,
    XrayClientUpdate,
    XrayInboundCreate,
    XrayInboundOut,
    XrayInboundUpdate,
)

ONLINE_WINDOW = timedelta(minutes=5)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def as_utc(value: Optional[datetime]) -> Optional[datetime]:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def _new_token(crypto: CryptoManager) -> Tuple[str, str, str]:
    raw = secrets.token_urlsafe(24)
    return raw, hash_token(raw), crypto.encrypt(raw)


def _build_credentials(
    payload: XrayClientCreate | XrayClientRotateRequest,
    inbound: XrayInbound,
) -> dict[str, str]:
    if inbound.protocol in {"vless", "vmess"}:
        return {"uuid": payload.uuid or str(uuid.uuid4())}
    if inbound.protocol in {"trojan", "ss"}:
        return {
            ("method" if inbound.protocol == "ss" else "password"): (
                payload.method if inbound.protocol == "ss" else payload.password
            )
            or ("aes-256-gcm" if inbound.protocol == "ss" else secrets.token_urlsafe(24)),
            **(
                {"password": payload.password or secrets.token_urlsafe(24)}
                if inbound.protocol == "ss"
                else {}
            ),
        }
    if inbound.protocol == "socks5":
        return {
            "username": payload.username or f"u_{secrets.token_hex(4)}",
            "password": payload.password or secrets.token_urlsafe(18),
        }
    raise ValueError(f"Unsupported Xray protocol: {inbound.protocol}")


def create_inbound(db: Session, user_id: int, payload: XrayInboundCreate) -> XrayInbound:
    inbound = XrayInbound(user_id=user_id, **payload.model_dump())
    inbound.name = inbound.name.strip()
    inbound.server = inbound.server.strip()
    if inbound.security == "reality" and not inbound.reality_public_key:
        raise ValueError("reality_public_key is required when security is reality")
    db.add(inbound)
    db.flush()
    return inbound


def update_inbound(db: Session, inbound: XrayInbound, payload: XrayInboundUpdate) -> XrayInbound:
    values = payload.model_dump(exclude_unset=True)
    for key, value in values.items():
        if key in {"name", "server"} and isinstance(value, str):
            value = value.strip()
        setattr(inbound, key, value)
    if inbound.security == "reality" and not inbound.reality_public_key:
        raise ValueError("reality_public_key is required when security is reality")
    db.flush()
    return inbound


def create_client(
    db: Session,
    crypto: CryptoManager,
    inbound: XrayInbound,
    payload: XrayClientCreate,
) -> XrayClient:
    raw_token, token_hash, token_encrypted = _new_token(crypto)
    credentials = _build_credentials(payload, inbound)
    client = XrayClient(
        inbound_id=inbound.id,
        user_id=inbound.user_id,
        name=payload.name.strip(),
        enabled=payload.enabled,
        credentials_encrypted=crypto.encrypt(json.dumps(credentials, ensure_ascii=False)),
        traffic_limit_bytes=payload.traffic_limit_bytes,
        expires_at=payload.expires_at,
        ip_limit=payload.ip_limit,
        token_hash=token_hash,
        token_prefix=raw_token[:8],
        token_encrypted=token_encrypted,
    )
    db.add(client)
    db.flush()
    return client


def update_client(db: Session, client: XrayClient, payload: XrayClientUpdate) -> XrayClient:
    values = payload.model_dump(exclude_unset=True)
    for key, value in values.items():
        if key == "name" and isinstance(value, str):
            value = value.strip()
        setattr(client, key, value)
    db.flush()
    return client


def reset_client_traffic(db: Session, client: XrayClient) -> XrayClient:
    client.upload_bytes = 0
    client.download_bytes = 0
    db.flush()
    return client


def rotate_client(
    db: Session,
    crypto: CryptoManager,
    inbound: XrayInbound,
    client: XrayClient,
    payload: XrayClientCreate | XrayClientRotateRequest,
) -> XrayClient:
    raw_token, token_hash, token_encrypted = _new_token(crypto)
    credentials = _build_credentials(payload, inbound)
    client.credentials_encrypted = crypto.encrypt(json.dumps(credentials, ensure_ascii=False))
    client.token_hash = token_hash
    client.token_prefix = raw_token[:8]
    client.token_encrypted = token_encrypted
    client.last_seen_at = None
    client.last_ip = None
    db.flush()
    return client


def rotate_client_token(
    db: Session,
    crypto: CryptoManager,
    client: XrayClient,
) -> str:
    raw_token, token_hash, token_encrypted = _new_token(crypto)
    client.token_hash = token_hash
    client.token_prefix = raw_token[:8]
    client.token_encrypted = token_encrypted
    db.flush()
    return raw_token


def _client_credentials(client: XrayClient, crypto: CryptoManager) -> dict[str, str]:
    raw = crypto.decrypt(client.credentials_encrypted)
    return json.loads(raw) if raw else {}


def client_to_unified(
    client: XrayClient,
    inbound: XrayInbound,
    crypto: CryptoManager,
) -> UnifiedNode:
    credentials = _client_credentials(client, crypto)
    transport = inbound.network or "tcp"
    params: dict = {
        "transport": transport,
        "udp": True,
        "tls": inbound.security in {"tls", "reality"} or inbound.protocol == "trojan",
        "sni": inbound.server_name or inbound.server,
        "ws_path": inbound.path or "/",
        "ws_host": inbound.server_name or "",
        "grpc_service_name": inbound.grpc_service_name or "",
        "fingerprint": inbound.fingerprint or "chrome",
        "flow": inbound.flow,
    }
    if inbound.security == "reality":
        params["reality"] = {
            "public_key": inbound.reality_public_key or "",
            "short_id": inbound.reality_short_id or "",
        }
    if inbound.protocol == "vmess":
        credentials = {**credentials, "alter_id": 0, "cipher": "auto"}
    if inbound.protocol == "vless":
        params["encryption"] = "none"

    node = UnifiedNode(
        name=f"{inbound.name} / {client.name}",
        server=inbound.server,
        port=inbound.port,
        protocol=inbound.protocol,
        region=infer_region(f"{inbound.name} {inbound.remark or ''}"),
        credentials=credentials,
        params={
            key: value
            for key, value in params.items()
            if value is not None and value != ""
        },
    )
    node.validate()
    return node


def _traffic_used(client: XrayClient) -> int:
    return int(client.upload_bytes or 0) + int(client.download_bytes or 0)


def client_status(client: XrayClient, inbound: XrayInbound, now: Optional[datetime] = None) -> str:
    current = now or utc_now()
    if not inbound.enabled:
        return "inbound_disabled"
    if not client.enabled:
        return "disabled"
    expires_at = as_utc(client.expires_at)
    if expires_at is not None and expires_at <= current:
        return "expired"
    if client.traffic_limit_bytes is not None and _traffic_used(client) >= client.traffic_limit_bytes:
        return "quota_exceeded"
    return "active"


def client_to_out(
    client: XrayClient,
    inbound: XrayInbound,
    crypto: CryptoManager,
    *,
    now: Optional[datetime] = None,
) -> XrayClientOut:
    current = now or utc_now()
    used = _traffic_used(client)
    remaining = (
        max(int(client.traffic_limit_bytes or 0) - used, 0)
        if client.traffic_limit_bytes is not None
        else None
    )
    percent = (
        round(min(used / client.traffic_limit_bytes * 100, 100), 2)
        if client.traffic_limit_bytes
        else None
    )
    last_seen = as_utc(client.last_seen_at)
    raw_token = crypto.decrypt(client.token_encrypted)
    node = client_to_unified(client, inbound, crypto)
    share_link = UriConverter().node_to_uri(node, node.name)
    return XrayClientOut(
        id=client.id,
        inbound_id=client.inbound_id,
        inbound_name=inbound.name,
        user_id=client.user_id,
        name=client.name,
        enabled=client.enabled,
        traffic_limit_bytes=client.traffic_limit_bytes,
        upload_bytes=int(client.upload_bytes or 0),
        download_bytes=int(client.download_bytes or 0),
        traffic_used_bytes=used,
        traffic_remaining_bytes=remaining,
        traffic_percent=percent,
        expires_at=client.expires_at,
        ip_limit=client.ip_limit,
        status=client_status(client, inbound, current),
        online=bool(last_seen and last_seen >= current - ONLINE_WINDOW),
        last_seen_at=client.last_seen_at,
        last_ip=client.last_ip,
        last_subscription_at=client.last_subscription_at,
        token_prefix=client.token_prefix,
        sub_path=f"/sub/client/{raw_token}",
        share_link=share_link,
        created_at=client.created_at,
        updated_at=client.updated_at,
    )


def inbound_to_out(
    inbound: XrayInbound,
    *,
    now: Optional[datetime] = None,
) -> XrayInboundOut:
    current = now or utc_now()
    clients = list(inbound.clients)
    active = sum(1 for client in clients if client_status(client, inbound, current) == "active")
    upload = sum(int(client.upload_bytes or 0) for client in clients)
    download = sum(int(client.download_bytes or 0) for client in clients)
    if not inbound.enabled:
        status = "disabled"
    elif not clients:
        status = "empty"
    elif active:
        status = "active"
    else:
        status = "suspended"
    return XrayInboundOut(
        id=inbound.id,
        user_id=inbound.user_id,
        name=inbound.name,
        protocol=inbound.protocol,
        server=inbound.server,
        port=inbound.port,
        network=inbound.network,
        security=inbound.security,
        server_name=inbound.server_name,
        path=inbound.path,
        grpc_service_name=inbound.grpc_service_name,
        reality_public_key=inbound.reality_public_key,
        reality_short_id=inbound.reality_short_id,
        flow=inbound.flow,
        fingerprint=inbound.fingerprint,
        enabled=inbound.enabled,
        remark=inbound.remark,
        clients_total=len(clients),
        clients_active=active,
        upload_bytes=upload,
        download_bytes=download,
        traffic_used_bytes=upload + download,
        status=status,
        created_at=inbound.created_at,
        updated_at=inbound.updated_at,
    )


def detect_client_format(
    client_param: Optional[str],
    user_agent: str,
) -> str:
    if client_param:
        cp = client_param.strip().lower()
        if cp in {"clash", "mihomo", "stash", "clashmeta"}:
            return "clash"
        if cp in {"singbox", "sing-box", "nb4a", "nekobox-android", "nekobox"}:
            return "singbox"
        if cp in {"uri", "v2ray", "v2rayn", "shadowrocket", "base64"}:
            return "uri"

    ua = (user_agent or "").lower()
    if any(key in ua for key in ("sing-box", "singbox", "sfa", "sfi", "sfm", "nekobox", "nb4a", "hiddify")):
        return "singbox"
    if any(key in ua for key in ("clash", "mihomo", "stash", "verge", "flclash")):
        return "clash"
    return "uri"


def build_client_subscription(
    client: XrayClient,
    inbound: XrayInbound,
    crypto: CryptoManager,
    target_format: str,
) -> ConvertResult:
    node = client_to_unified(client, inbound, crypto)
    converters = {
        "clash": ClashConverter(),
        "singbox": SingboxConverter(),
        "uri": UriConverter(),
    }
    converter = converters.get(target_format)
    if converter is None:
        raise ValueError(f"Unsupported subscription format: {target_format}")
    return converter.convert([node], group_name=inbound.name)
