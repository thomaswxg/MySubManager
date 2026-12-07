from __future__ import annotations

import json
from typing import Dict, List, Optional, Tuple

from sqlalchemy import asc, desc, or_
from sqlalchemy.orm import Session

from app.core.logging_utils import mask_secret
from app.core.security import CryptoManager
from app.database.models import Node, NodeGroup, NodeGroupItem, Subscription, User
from app.schemas.node import NodeBatchAction, NodeDetailOut, NodeOut, NodeUpdate


def node_to_out(node: Node, sub_names: Optional[Dict[int, str]] = None) -> NodeOut:
    return NodeOut(
        id=node.id,
        subscription_id=node.subscription_id,
        subscription_name=(sub_names or {}).get(node.subscription_id),
        user_id=node.user_id,
        name=node.name,
        server=node.server,
        port=node.port,
        protocol=node.protocol,
        region=node.region,
        enabled=node.enabled,
        latency=node.latency,
        status=node.status,
        last_error=node.last_error,
        last_tested_at=node.last_tested_at,
        group_ids=[item.group_id for item in node.group_items],
        created_at=node.created_at,
        updated_at=node.updated_at,
    )


def node_to_detail(node: Node, crypto: CryptoManager, sub_name: Optional[str] = None) -> NodeDetailOut:
    params = json.loads(node.params_json) if node.params_json else {}
    creds_masked: Dict[str, str] = {}
    if node.credentials_encrypted:
        raw_creds = json.loads(crypto.decrypt(node.credentials_encrypted))
        for k, v in raw_creds.items():
            if k in {"method", "cipher", "alter_id"}:
                creds_masked[k] = str(v)
            else:
                creds_masked[k] = mask_secret(str(v))

    return NodeDetailOut(
        id=node.id,
        subscription_id=node.subscription_id,
        subscription_name=sub_name,
        user_id=node.user_id,
        name=node.name,
        server=node.server,
        port=node.port,
        protocol=node.protocol,
        region=node.region,
        enabled=node.enabled,
        latency=node.latency,
        status=node.status,
        last_error=node.last_error,
        last_tested_at=node.last_tested_at,
        group_ids=[item.group_id for item in node.group_items],
        created_at=node.created_at,
        updated_at=node.updated_at,
        params=params,
        credentials_masked=creds_masked,
    )


def query_nodes(
    db: Session,
    user: User,
    *,
    subscription_id: Optional[int] = None,
    group_id: Optional[int] = None,
    region: Optional[str] = None,
    protocol: Optional[str] = None,
    status: Optional[str] = None,
    enabled: Optional[bool] = None,
    search: Optional[str] = None,
    sort_by: str = "id",
    sort_order: str = "asc",
    page: int = 1,
    page_size: int = 50,
) -> Tuple[List[Node], int]:
    q = db.query(Node)
    if user.role != "admin":
        q = q.filter(Node.user_id == user.id)

    if subscription_id is not None:
        q = q.filter(Node.subscription_id == subscription_id)
    if group_id is not None:
        q = q.join(NodeGroupItem, NodeGroupItem.node_id == Node.id).filter(NodeGroupItem.group_id == group_id)
    if region:
        q = q.filter(Node.region == region)
    if protocol:
        q = q.filter(Node.protocol == protocol.lower())
    if status:
        q = q.filter(Node.status == status)
    if enabled is not None:
        q = q.filter(Node.enabled == enabled)
    if search:
        term = f"%{search.strip()}%"
        q = q.filter(or_(Node.name.ilike(term), Node.server.ilike(term), Node.region.ilike(term)))

    total = q.count()

    sort_col_map = {
        "id": Node.id,
        "name": Node.name,
        "latency": Node.latency,
        "created_at": Node.created_at,
        "port": Node.port,
    }
    col = sort_col_map.get(sort_by, Node.id)
    order_fn = desc if sort_order.lower() == "desc" else asc
    if sort_by == "latency":
        # Push untested (NULL latency) to bottom on asc sort
        if sort_order.lower() == "asc":
            q = q.order_by(Node.latency.is_(None), asc(Node.latency), asc(Node.id))
        else:
            q = q.order_by(Node.latency.is_(None), desc(Node.latency), asc(Node.id))
    else:
        q = q.order_by(order_fn(col))

    offset = (max(page, 1) - 1) * page_size
    items = q.offset(offset).limit(page_size).all()
    return items, total


def update_node(db: Session, node: Node, data: NodeUpdate) -> Node:
    if data.name is not None:
        node.name = data.name.strip()
    if data.region is not None:
        node.region = data.region.strip()
    if data.enabled is not None:
        node.enabled = data.enabled
    db.commit()
    db.refresh(node)
    return node


def execute_batch_action(db: Session, user: User, payload: NodeBatchAction) -> int:
    q = db.query(Node).filter(Node.id.in_(payload.node_ids))
    if user.role != "admin":
        q = q.filter(Node.user_id == user.id)
    nodes = q.all()
    if not nodes:
        return 0

    if payload.action == "enable":
        for n in nodes:
            n.enabled = True
    elif payload.action == "disable":
        for n in nodes:
            n.enabled = False
    elif payload.action == "delete":
        sub_ids = {n.subscription_id for n in nodes}
        for n in nodes:
            db.delete(n)
        db.flush()
        for sid in sub_ids:
            sub = db.query(Subscription).filter(Subscription.id == sid).first()
            if sub:
                sub.node_count = db.query(Node).filter(Node.subscription_id == sid).count()
    elif payload.action == "add_to_group":
        if payload.group_id is None:
            raise ValueError("group_id is required for add_to_group action")
        group = db.query(NodeGroup).filter(NodeGroup.id == payload.group_id).first()
        if not group or (user.role != "admin" and group.user_id != user.id):
            raise ValueError("Target node group not found or access denied")
        existing_node_ids = {
            row.node_id
            for row in db.query(NodeGroupItem).filter(NodeGroupItem.group_id == group.id).all()
        }
        for n in nodes:
            if n.id not in existing_node_ids:
                db.add(NodeGroupItem(group_id=group.id, node_id=n.id))

    db.commit()
    return len(nodes)
