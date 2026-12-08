from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship

from app.database.database import Base


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    username = Column(String(64), unique=True, nullable=False, index=True)
    email = Column(String(255), unique=True, nullable=True, index=True)
    password_hash = Column(String(255), nullable=False)
    role = Column(String(20), nullable=False, default="user", index=True)  # admin | user | readonly
    is_active = Column(Boolean, nullable=False, default=True)
    token_version = Column(Integer, nullable=False, default=1)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now)

    subscriptions = relationship("Subscription", back_populates="owner", cascade="all, delete-orphan")
    node_groups = relationship("NodeGroup", back_populates="owner", cascade="all, delete-orphan")
    sub_tokens = relationship("SubToken", back_populates="owner", cascade="all, delete-orphan")
    xray_inbounds = relationship("XrayInbound", back_populates="owner", cascade="all, delete-orphan")
    xray_clients = relationship("XrayClient", back_populates="owner", cascade="all, delete-orphan")
    operation_logs = relationship("OperationLog", back_populates="user")


class RevokedToken(Base):
    __tablename__ = "revoked_tokens"

    id = Column(Integer, primary_key=True)
    jti = Column(String(64), unique=True, nullable=False, index=True)
    expires_at = Column(DateTime(timezone=True), nullable=False, index=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utc_now)


class Subscription(Base):
    __tablename__ = "subscriptions"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(128), nullable=False)
    url_encrypted = Column(Text, nullable=False)
    url_masked = Column(String(512), nullable=False, default="")
    status = Column(String(20), nullable=False, default="pending", index=True)  # pending|updating|success|failed|expired
    update_interval = Column(Integer, nullable=False, default=1440)  # minutes; 0 disables auto update
    auto_update = Column(Boolean, nullable=False, default=True)
    enabled = Column(Boolean, nullable=False, default=True)
    node_count = Column(Integer, nullable=False, default=0)
    last_error = Column(Text, nullable=True)
    last_updated_at = Column(DateTime(timezone=True), nullable=True)
    next_update_at = Column(DateTime(timezone=True), nullable=True, index=True)
    retry_count = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now)

    owner = relationship("User", back_populates="subscriptions")
    nodes = relationship("Node", back_populates="subscription", cascade="all, delete-orphan")
    usage_records = relationship(
        "SubscriptionUsage",
        back_populates="subscription",
        cascade="all, delete-orphan",
        order_by="desc(SubscriptionUsage.recorded_at)",
    )
    update_tasks = relationship(
        "UpdateTask",
        back_populates="subscription",
        cascade="all, delete-orphan",
        order_by="desc(UpdateTask.started_at)",
    )


class Node(Base):
    __tablename__ = "nodes"
    __table_args__ = (
        Index("ix_nodes_sub_enabled", "subscription_id", "enabled"),
        Index("ix_nodes_user_protocol_region", "user_id", "protocol", "region"),
    )

    id = Column(Integer, primary_key=True, index=True)
    subscription_id = Column(Integer, ForeignKey("subscriptions.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(255), nullable=False, index=True)
    server = Column(String(255), nullable=False)
    port = Column(Integer, nullable=False)
    protocol = Column(String(32), nullable=False, index=True)  # vmess|vless|trojan|ss|socks5
    region = Column(String(64), nullable=False, default="Unknown", index=True)
    enabled = Column(Boolean, nullable=False, default=True, index=True)
    latency = Column(Float, nullable=True, index=True)  # ms
    status = Column(String(20), nullable=False, default="untested", index=True)  # untested|available|unavailable|timeout
    last_error = Column(String(512), nullable=True)
    last_tested_at = Column(DateTime(timezone=True), nullable=True)
    fingerprint = Column(String(64), nullable=False, index=True)
    credentials_encrypted = Column(Text, nullable=False, default="")
    params_json = Column(Text, nullable=False, default="{}")
    created_at = Column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now)

    subscription = relationship("Subscription", back_populates="nodes")
    group_items = relationship("NodeGroupItem", back_populates="node", cascade="all, delete-orphan")
    tests = relationship(
        "NodeTest",
        back_populates="node",
        cascade="all, delete-orphan",
        order_by="desc(NodeTest.tested_at)",
    )


class NodeGroup(Base):
    __tablename__ = "node_groups"
    __table_args__ = (UniqueConstraint("user_id", "name", name="uq_user_group_name"),)

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(100), nullable=False)
    description = Column(String(512), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now)

    owner = relationship("User", back_populates="node_groups")
    items = relationship("NodeGroupItem", back_populates="group", cascade="all, delete-orphan")


class NodeGroupItem(Base):
    __tablename__ = "node_group_items"
    __table_args__ = (UniqueConstraint("group_id", "node_id", name="uq_group_node"),)

    id = Column(Integer, primary_key=True)
    group_id = Column(Integer, ForeignKey("node_groups.id", ondelete="CASCADE"), nullable=False, index=True)
    node_id = Column(Integer, ForeignKey("nodes.id", ondelete="CASCADE"), nullable=False, index=True)
    sort_order = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utc_now)

    group = relationship("NodeGroup", back_populates="items")
    node = relationship("Node", back_populates="group_items")


class NodeTest(Base):
    __tablename__ = "node_tests"

    id = Column(Integer, primary_key=True, index=True)
    node_id = Column(Integer, ForeignKey("nodes.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    test_type = Column(String(20), nullable=False, default="tcp")  # tcp | proxy
    target_url = Column(String(512), nullable=True)
    latency = Column(Float, nullable=True)
    status = Column(String(20), nullable=False)  # available | unavailable | timeout
    error_message = Column(String(512), nullable=True)
    tested_at = Column(DateTime(timezone=True), nullable=False, default=utc_now, index=True)

    node = relationship("Node", back_populates="tests")


class SubscriptionUsage(Base):
    __tablename__ = "subscription_usage"

    id = Column(Integer, primary_key=True, index=True)
    subscription_id = Column(Integer, ForeignKey("subscriptions.id", ondelete="CASCADE"), nullable=False, index=True)
    upload_bytes = Column(BigInteger, nullable=True)
    download_bytes = Column(BigInteger, nullable=True)
    total_bytes = Column(BigInteger, nullable=True)
    remaining_bytes = Column(BigInteger, nullable=True)
    expire_at = Column(DateTime(timezone=True), nullable=True)
    source = Column(String(64), nullable=False, default="subscription-userinfo")
    recorded_at = Column(DateTime(timezone=True), nullable=False, default=utc_now, index=True)

    subscription = relationship("Subscription", back_populates="usage_records")


class UpdateTask(Base):
    __tablename__ = "update_tasks"

    id = Column(Integer, primary_key=True, index=True)
    subscription_id = Column(Integer, ForeignKey("subscriptions.id", ondelete="CASCADE"), nullable=False, index=True)
    trigger_type = Column(String(20), nullable=False, default="manual")  # manual | scheduled | retry
    status = Column(String(20), nullable=False, default="running", index=True)  # running | success | failed
    detected_format = Column(String(64), nullable=True)
    nodes_total = Column(Integer, nullable=False, default=0)
    nodes_added = Column(Integer, nullable=False, default=0)
    nodes_updated = Column(Integer, nullable=False, default=0)
    error_message = Column(Text, nullable=True)
    started_at = Column(DateTime(timezone=True), nullable=False, default=utc_now, index=True)
    finished_at = Column(DateTime(timezone=True), nullable=True)

    subscription = relationship("Subscription", back_populates="update_tasks")


class OperationLog(Base):
    __tablename__ = "operation_logs"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    username = Column(String(64), nullable=True)
    action = Column(String(64), nullable=False, index=True)
    resource_type = Column(String(64), nullable=False, index=True)
    resource_id = Column(String(64), nullable=True)
    status = Column(String(20), nullable=False, default="success")
    detail = Column(Text, nullable=True)
    ip_address = Column(String(64), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utc_now, index=True)

    user = relationship("User", back_populates="operation_logs")


class SubToken(Base):
    """Per-user revocable subscription delivery token (inspired by zeptop-dev/captain /sub/<token>)."""

    __tablename__ = "sub_tokens"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(100), nullable=False)
    token_hash = Column(String(64), unique=True, nullable=False, index=True)
    token_prefix = Column(String(16), nullable=False)
    token_encrypted = Column(Text, nullable=False, default="")
    group_id = Column(Integer, ForeignKey("node_groups.id", ondelete="SET NULL"), nullable=True)
    subscription_id = Column(Integer, ForeignKey("subscriptions.id", ondelete="SET NULL"), nullable=True)
    default_client = Column(String(32), nullable=True)  # auto | clash | singbox | uri
    is_active = Column(Boolean, nullable=False, default=True)
    last_used_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utc_now)

    owner = relationship("User", back_populates="sub_tokens")


class XrayInbound(Base):
    """A managed Xray/3X-UI-style inbound definition.

    The panel owns the desired state and client inventory. Applying it to a
    remote Xray process is intentionally handled by a separate deployment or
    agent integration.
    """

    __tablename__ = "xray_inbounds"
    __table_args__ = (
        UniqueConstraint("user_id", "name", name="uq_xray_inbound_user_name"),
        UniqueConstraint("user_id", "server", "port", "protocol", name="uq_xray_inbound_endpoint"),
        Index("ix_xray_inbounds_user_enabled", "user_id", "enabled"),
    )

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(128), nullable=False)
    protocol = Column(String(20), nullable=False, index=True)  # vless|vmess|trojan|ss|socks5
    server = Column(String(255), nullable=False, index=True)
    port = Column(Integer, nullable=False)
    network = Column(String(20), nullable=False, default="tcp")  # tcp|ws|grpc
    security = Column(String(20), nullable=False, default="none")  # none|tls|reality
    server_name = Column(String(255), nullable=True)
    path = Column(String(512), nullable=True)
    grpc_service_name = Column(String(255), nullable=True)
    reality_public_key = Column(String(255), nullable=True)
    reality_short_id = Column(String(64), nullable=True)
    flow = Column(String(64), nullable=True)
    fingerprint = Column(String(64), nullable=True)
    enabled = Column(Boolean, nullable=False, default=True, index=True)
    remark = Column(String(512), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now)

    owner = relationship("User", back_populates="xray_inbounds")
    clients = relationship("XrayClient", back_populates="inbound", cascade="all, delete-orphan")


class XrayClient(Base):
    """A per-user proxy identity attached to a managed Xray inbound."""

    __tablename__ = "xray_clients"
    __table_args__ = (
        UniqueConstraint("inbound_id", "name", name="uq_xray_client_inbound_name"),
        Index("ix_xray_clients_user_enabled", "user_id", "enabled"),
        Index("ix_xray_clients_inbound_enabled", "inbound_id", "enabled"),
    )

    id = Column(Integer, primary_key=True, index=True)
    inbound_id = Column(Integer, ForeignKey("xray_inbounds.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(128), nullable=False, index=True)
    enabled = Column(Boolean, nullable=False, default=True, index=True)
    credentials_encrypted = Column(Text, nullable=False)
    traffic_limit_bytes = Column(BigInteger, nullable=True)
    upload_bytes = Column(BigInteger, nullable=False, default=0)
    download_bytes = Column(BigInteger, nullable=False, default=0)
    expires_at = Column(DateTime(timezone=True), nullable=True, index=True)
    ip_limit = Column(Integer, nullable=False, default=0)  # 0 means unlimited
    last_seen_at = Column(DateTime(timezone=True), nullable=True, index=True)
    last_ip = Column(String(64), nullable=True)
    token_hash = Column(String(64), unique=True, nullable=False, index=True)
    token_prefix = Column(String(16), nullable=False)
    token_encrypted = Column(Text, nullable=False)
    last_subscription_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now)

    inbound = relationship("XrayInbound", back_populates="clients")
    owner = relationship("User", back_populates="xray_clients")
