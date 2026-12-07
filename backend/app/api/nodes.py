from __future__ import annotations

from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.orm import Session

from app.api.deps import (
    RateLimiter,
    ensure_owner_or_admin,
    get_client_ip,
    get_current_user,
    require_writable_user,
)
from app.core.security import CryptoManager
from app.database.database import get_db
from app.database.models import Node, NodeTest, Subscription, User
from app.schemas.common import MessageResponse, PaginatedResponse
from app.schemas.node import (
    NodeBatchAction,
    NodeBatchTestRequest,
    NodeDetailOut,
    NodeOut,
    NodeTestOut,
    NodeTestRequest,
    NodeUpdate,
)
from app.services.audit_service import record_log
from app.services.node_service import (
    execute_batch_action,
    node_to_detail,
    node_to_out,
    query_nodes,
    update_node,
)
from app.services.speedtest_service import SpeedtestService

router = APIRouter(prefix="/nodes", tags=["Nodes"])
_speedtest_limiter = RateLimiter()


def _sub_name_map(db: Session, nodes: List[Node]) -> Dict[int, str]:
    sub_ids = list({n.subscription_id for n in nodes})
    if not sub_ids:
        return {}
    rows = db.query(Subscription.id, Subscription.name).filter(Subscription.id.in_(sub_ids)).all()
    return {row[0]: row[1] for row in rows}


def _get_authorized_node(db: Session, node_id: int, user: User) -> Node:
    node = db.query(Node).filter(Node.id == node_id).first()
    if not node:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Node not found")
    ensure_owner_or_admin(node.user_id, user)
    return node


@router.get("", response_model=PaginatedResponse[NodeOut])
def list_nodes(
    subscription_id: Optional[int] = Query(default=None),
    group_id: Optional[int] = Query(default=None),
    region: Optional[str] = Query(default=None),
    protocol: Optional[str] = Query(default=None),
    status_filter: Optional[str] = Query(default=None, alias="status"),
    enabled: Optional[bool] = Query(default=None),
    search: Optional[str] = Query(default=None),
    sort_by: str = Query(default="id", pattern=r"^(id|name|latency|created_at|port)$"),
    sort_order: str = Query(default="asc", pattern=r"^(asc|desc)$"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=500),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    items, total = query_nodes(
        db,
        current_user,
        subscription_id=subscription_id,
        group_id=group_id,
        region=region,
        protocol=protocol,
        status=status_filter,
        enabled=enabled,
        search=search,
        sort_by=sort_by,
        sort_order=sort_order,
        page=page,
        page_size=page_size,
    )
    sub_names = _sub_name_map(db, items)
    return PaginatedResponse(
        items=[node_to_out(n, sub_names) for n in items],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.post("/batch", response_model=MessageResponse)
def batch_nodes(
    payload: NodeBatchAction,
    request: Request,
    current_user: User = Depends(require_writable_user),
    db: Session = Depends(get_db),
):
    try:
        affected = execute_batch_action(db, current_user, payload)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    record_log(
        db,
        action=f"node.batch_{payload.action}",
        resource_type="node",
        user_id=current_user.id,
        username=current_user.username,
        detail=f"Batch action '{payload.action}' applied to {affected} nodes",
        ip_address=get_client_ip(request),
    )
    return MessageResponse(message=f"Updated {affected} node(s)")


@router.post("/test-batch", response_model=List[NodeTestOut])
async def test_nodes_batch(
    payload: NodeBatchTestRequest,
    request: Request,
    current_user: User = Depends(require_writable_user),
    db: Session = Depends(get_db),
):
    _speedtest_limiter.check(f"batch_test:{current_user.id}", max_attempts=10, window_seconds=60)
    q = db.query(Node).filter(Node.id.in_(payload.node_ids))
    if current_user.role != "admin":
        q = q.filter(Node.user_id == current_user.id)
    nodes = q.all()
    if not nodes:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No accessible nodes found for testing")

    service = SpeedtestService()
    try:
        records = await service.test_batch(
            db,
            current_user,
            nodes,
            mode=payload.mode,
            target_url=payload.target_url,
            timeout=payload.timeout,
            concurrency=payload.concurrency,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    record_log(
        db,
        action="node.test_batch",
        resource_type="node",
        user_id=current_user.id,
        username=current_user.username,
        detail=f"Tested {len(records)} nodes (mode={payload.mode})",
        ip_address=get_client_ip(request),
    )
    return records


@router.get("/{node_id}", response_model=NodeDetailOut)
def get_node(
    node_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    node = _get_authorized_node(db, node_id, current_user)
    sub = db.query(Subscription).filter(Subscription.id == node.subscription_id).first()
    return node_to_detail(node, CryptoManager(), sub_name=sub.name if sub else None)


@router.put("/{node_id}", response_model=NodeOut)
def modify_node(
    node_id: int,
    payload: NodeUpdate,
    request: Request,
    current_user: User = Depends(require_writable_user),
    db: Session = Depends(get_db),
):
    node = _get_authorized_node(db, node_id, current_user)
    updated = update_node(db, node, payload)
    record_log(
        db,
        action="node.update",
        resource_type="node",
        resource_id=str(node.id),
        user_id=current_user.id,
        username=current_user.username,
        detail=f"Updated node '{updated.name}'",
        ip_address=get_client_ip(request),
    )
    return node_to_out(updated, _sub_name_map(db, [updated]))


@router.delete("/{node_id}", response_model=MessageResponse)
def delete_node(
    node_id: int,
    request: Request,
    current_user: User = Depends(require_writable_user),
    db: Session = Depends(get_db),
):
    node = _get_authorized_node(db, node_id, current_user)
    sub_id = node.subscription_id
    name = node.name
    db.delete(node)
    db.flush()
    sub = db.query(Subscription).filter(Subscription.id == sub_id).first()
    if sub:
        sub.node_count = db.query(Node).filter(Node.subscription_id == sub_id).count()
    db.commit()

    record_log(
        db,
        action="node.delete",
        resource_type="node",
        resource_id=str(node_id),
        user_id=current_user.id,
        username=current_user.username,
        detail=f"Deleted node '{name}'",
        ip_address=get_client_ip(request),
    )
    return MessageResponse(message=f"Node '{name}' deleted")


@router.post("/{node_id}/test", response_model=NodeTestOut)
async def test_single_node(
    node_id: int,
    request: Request,
    payload: NodeTestRequest = NodeTestRequest(),
    current_user: User = Depends(require_writable_user),
    db: Session = Depends(get_db),
):
    _speedtest_limiter.check(f"single_test:{current_user.id}", max_attempts=60, window_seconds=60)
    node = _get_authorized_node(db, node_id, current_user)
    service = SpeedtestService()
    try:
        record = await service.test_single_node(
            db,
            current_user,
            node,
            mode=payload.mode,
            target_url=payload.target_url,
            timeout=payload.timeout,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    record_log(
        db,
        action="node.test",
        resource_type="node",
        resource_id=str(node.id),
        user_id=current_user.id,
        username=current_user.username,
        detail=f"Tested node '{node.name}' ({record.test_type}): {record.status}",
        ip_address=get_client_ip(request),
    )
    return record


@router.get("/{node_id}/tests", response_model=List[NodeTestOut])
def list_node_tests(
    node_id: int,
    limit: int = Query(default=20, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    node = _get_authorized_node(db, node_id, current_user)
    return (
        db.query(NodeTest)
        .filter(NodeTest.node_id == node.id)
        .order_by(NodeTest.tested_at.desc(), NodeTest.id.desc())
        .limit(limit)
        .all()
    )
