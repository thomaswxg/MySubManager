from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Dict

from sqlalchemy.orm import Session

from app.database.models import Node, NodeGroup, NodeGroupItem, Subscription, SubscriptionUsage, User


def export_backup_payload(db: Session) -> Dict[str, Any]:
    """Export core configuration and metadata (with encrypted URLs/credentials preserved)."""
    users = db.query(User).order_by(User.id.asc()).all()
    subs = db.query(Subscription).order_by(Subscription.id.asc()).all()
    nodes = db.query(Node).order_by(Node.id.asc()).all()
    groups = db.query(NodeGroup).order_by(NodeGroup.id.asc()).all()
    group_items = db.query(NodeGroupItem).order_by(NodeGroupItem.id.asc()).all()
    usages = db.query(SubscriptionUsage).order_by(SubscriptionUsage.id.asc()).all()

    return {
        "version": "1.0",
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "users": [
            {
                "id": u.id,
                "username": u.username,
                "email": u.email,
                "role": u.role,
                "is_active": u.is_active,
                "created_at": u.created_at.isoformat() if u.created_at else None,
            }
            for u in users
        ],
        "subscriptions": [
            {
                "id": s.id,
                "user_id": s.user_id,
                "name": s.name,
                "url_encrypted": s.url_encrypted,
                "url_masked": s.url_masked,
                "status": s.status,
                "update_interval": s.update_interval,
                "auto_update": s.auto_update,
                "enabled": s.enabled,
                "node_count": s.node_count,
                "last_updated_at": s.last_updated_at.isoformat() if s.last_updated_at else None,
            }
            for s in subs
        ],
        "nodes": [
            {
                "id": n.id,
                "subscription_id": n.subscription_id,
                "user_id": n.user_id,
                "name": n.name,
                "server": n.server,
                "port": n.port,
                "protocol": n.protocol,
                "region": n.region,
                "enabled": n.enabled,
                "fingerprint": n.fingerprint,
                "credentials_encrypted": n.credentials_encrypted,
                "params_json": n.params_json,
            }
            for n in nodes
        ],
        "node_groups": [
            {
                "id": g.id,
                "user_id": g.user_id,
                "name": g.name,
                "description": g.description,
            }
            for g in groups
        ],
        "node_group_items": [
            {
                "group_id": gi.group_id,
                "node_id": gi.node_id,
                "sort_order": gi.sort_order,
            }
            for gi in group_items
        ],
        "subscription_usage_count": len(usages),
    }


def validate_backup_payload(payload: Dict[str, Any]) -> bool:
    if not isinstance(payload, dict):
        return False
    for key in ("version", "subscriptions", "nodes", "node_groups"):
        if key not in payload:
            return False
    return True
