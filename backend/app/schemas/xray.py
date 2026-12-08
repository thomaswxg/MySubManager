from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field


class XrayInboundCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=128)
    protocol: str = Field(..., pattern=r"^(vless|vmess|trojan|ss|socks5)$")
    server: str = Field(..., min_length=1, max_length=255)
    port: int = Field(..., ge=1, le=65535)
    network: str = Field(default="tcp", pattern=r"^(tcp|ws|grpc)$")
    security: str = Field(default="none", pattern=r"^(none|tls|reality)$")
    server_name: Optional[str] = Field(default=None, max_length=255)
    path: Optional[str] = Field(default=None, max_length=512)
    grpc_service_name: Optional[str] = Field(default=None, max_length=255)
    reality_public_key: Optional[str] = Field(default=None, max_length=255)
    reality_short_id: Optional[str] = Field(default=None, max_length=64)
    flow: Optional[str] = Field(default=None, max_length=64)
    fingerprint: Optional[str] = Field(default=None, max_length=64)
    enabled: bool = True
    remark: Optional[str] = Field(default=None, max_length=512)


class XrayInboundUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=128)
    protocol: Optional[str] = Field(default=None, pattern=r"^(vless|vmess|trojan|ss|socks5)$")
    server: Optional[str] = Field(default=None, min_length=1, max_length=255)
    port: Optional[int] = Field(default=None, ge=1, le=65535)
    network: Optional[str] = Field(default=None, pattern=r"^(tcp|ws|grpc)$")
    security: Optional[str] = Field(default=None, pattern=r"^(none|tls|reality)$")
    server_name: Optional[str] = Field(default=None, max_length=255)
    path: Optional[str] = Field(default=None, max_length=512)
    grpc_service_name: Optional[str] = Field(default=None, max_length=255)
    reality_public_key: Optional[str] = Field(default=None, max_length=255)
    reality_short_id: Optional[str] = Field(default=None, max_length=64)
    flow: Optional[str] = Field(default=None, max_length=64)
    fingerprint: Optional[str] = Field(default=None, max_length=64)
    enabled: Optional[bool] = None
    remark: Optional[str] = Field(default=None, max_length=512)


class XrayInboundOut(BaseModel):
    id: int
    user_id: int
    name: str
    protocol: str
    server: str
    port: int
    network: str
    security: str
    server_name: Optional[str] = None
    path: Optional[str] = None
    grpc_service_name: Optional[str] = None
    reality_public_key: Optional[str] = None
    reality_short_id: Optional[str] = None
    flow: Optional[str] = None
    fingerprint: Optional[str] = None
    enabled: bool
    remark: Optional[str] = None
    clients_total: int = 0
    clients_active: int = 0
    upload_bytes: int = 0
    download_bytes: int = 0
    traffic_used_bytes: int = 0
    status: str = "empty"
    created_at: datetime
    updated_at: datetime


class XrayClientCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=128)
    enabled: bool = True
    traffic_limit_bytes: Optional[int] = Field(default=None, ge=0)
    expires_at: Optional[datetime] = None
    ip_limit: int = Field(default=0, ge=0, le=10000)
    uuid: Optional[str] = Field(default=None, min_length=8, max_length=128)
    password: Optional[str] = Field(default=None, min_length=1, max_length=256)
    username: Optional[str] = Field(default=None, min_length=1, max_length=128)
    method: str = Field(default="aes-256-gcm", min_length=1, max_length=64)


class XrayClientUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=128)
    enabled: Optional[bool] = None
    traffic_limit_bytes: Optional[int] = Field(default=None, ge=0)
    expires_at: Optional[datetime] = None
    ip_limit: Optional[int] = Field(default=None, ge=0, le=10000)


class XrayClientRotateRequest(BaseModel):
    uuid: Optional[str] = Field(default=None, min_length=8, max_length=128)
    password: Optional[str] = Field(default=None, min_length=1, max_length=256)
    username: Optional[str] = Field(default=None, min_length=1, max_length=128)
    method: str = Field(default="aes-256-gcm", min_length=1, max_length=64)


class XrayClientTrafficReport(BaseModel):
    upload_bytes: int = Field(..., ge=0)
    download_bytes: int = Field(..., ge=0)
    ip: Optional[str] = Field(default=None, max_length=64)
    mark_online: bool = True


class XrayClientOut(BaseModel):
    id: int
    inbound_id: int
    inbound_name: str
    user_id: int
    name: str
    enabled: bool
    traffic_limit_bytes: Optional[int] = None
    upload_bytes: int = 0
    download_bytes: int = 0
    traffic_used_bytes: int = 0
    traffic_remaining_bytes: Optional[int] = None
    traffic_percent: Optional[float] = None
    expires_at: Optional[datetime] = None
    ip_limit: int = 0
    status: str
    online: bool = False
    last_seen_at: Optional[datetime] = None
    last_ip: Optional[str] = None
    last_subscription_at: Optional[datetime] = None
    token_prefix: str
    sub_path: str
    share_link: str
    created_at: datetime
    updated_at: datetime


class XrayClientLinksOut(BaseModel):
    client_id: int
    share_link: str
    sub_path: str


class XrayClientTokenOut(BaseModel):
    client_id: int
    token_prefix: str
    sub_path: str
