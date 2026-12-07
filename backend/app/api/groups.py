from __future__ import annotations

from typing import List

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.api.deps import ensure_owner_or_admin, get_client_ip, get_current_user, require_writable_user
from app.database.database import get_db
from app.database.models import Node, NodeGroup, NodeGroupItem, Subscription, User
from app.schemas.common import MessageResponse
from app.schemas.group import (
    GroupCreate,
    GroupDetailOut,
    GroupNodesAssign,
    GroupOut,
    GroupUpdate,
)
from app.services.audit_service import record_log
from app.services.node_service import node_to_out

router = APIRouter(prefix="/groups", tags=["Groups"])


def _get_authorized_group(db: Session, group_id: int, user: User) -> NodeGroup:
    group = db.query(NodeGroup).filter(NodeGroup.id == group_id).first()
    if not group:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Node group not found")
    ensure_owner_or_admin(group.user_id, user)
    return group


def _to_group_out(group: NodeGroup) -> GroupOut:
    return GroupOut(
        id=group.id,
        user_id=group.user_id,
        name=group.name,
        description=group.description,
        node_count=len(group.items),
        created_at=group.created_at,
        updated_at=group.updated_at,
    )


@router.post("", response_model=GroupOut, status_code=status.HTTP_201_CREATED)
def create_group(
    payload: GroupCreate,
    request: Request,
    current_user: User = Depends(require_writable_user),
    db: Session = Depends(get_db),
):
    name = payload.name.strip()
    exists = (
        db.query(NodeGroup)
        .filter(NodeGroup.user_id == current_user.id, NodeGroup.name == name)
        .first()
    )
    if exists:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Group name already exists")

    group = NodeGroup(
        user_id=current_user.id,
        name=name,
        description=payload.description,
    )
    db.add(group)
    db.commit()
    db.refresh(group)

    record_log(
        db,
        action="group.create",
        resource_type="group",
        resource_id=str(group.id),
        user_id=current_user.id,
        username=current_user.username,
        detail=f"Created group '{group.name}'",
        ip_address=get_client_ip(request),
    )
    return _to_group_out(group)


@router.get("", response_model=List[GroupOut])
def list_groups(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    q = db.query(NodeGroup)
    if current_user.role != "admin":
        q = q.filter(NodeGroup.user_id == current_user.id)
    groups = q.order_by(NodeGroup.id.asc()).all()
    return [_to_group_out(g) for g in groups]


@router.get("/{group_id}", response_model=GroupDetailOut)
def get_group(
    group_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    group = _get_authorized_group(db, group_id, current_user)
    nodes = [item.node for item in sorted(group.items, key=lambda x: (x.sort_order, x.id)) if item.node]
    sub_ids = list({n.subscription_id for n in nodes})
    sub_names = (
        {r[0]: r[1] for r in db.query(Subscription.id, Subscription.name).filter(Subscription.id.in_(sub_ids)).all()}
        if sub_ids
        else {}
    )
    return GroupDetailOut(
        id=group.id,
        user_id=group.user_id,
        name=group.name,
        description=group.description,
        node_count=len(nodes),
        created_at=group.created_at,
        updated_at=group.updated_at,
        nodes=[node_to_out(n, sub_names) for n in nodes],
    )


@router.put("/{group_id}", response_model=GroupOut)
def update_group(
    group_id: int,
    payload: GroupUpdate,
    request: Request,
    current_user: User = Depends(require_writable_user),
    db: Session = Depends(get_db),
):
    group = _get_authorized_group(db, group_id, current_user)
    if payload.name is not None:
        new_name = payload.name.strip()
        dup = (
            db.query(NodeGroup)
            .filter(NodeGroup.user_id == group.user_id, NodeGroup.name == new_name, NodeGroup.id != group.id)
            .first()
        )
        if dup:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Group name already exists")
        group.name = new_name
    if payload.description is not None:
        group.description = payload.description
    db.commit()
    db.refresh(group)

    record_log(
        db,
        action="group.update",
        resource_type="group",
        resource_id=str(group.id),
        user_id=current_user.id,
        username=current_user.username,
        detail=f"Updated group '{group.name}'",
        ip_address=get_client_ip(request),
    )
    return _to_group_out(group)


@router.delete("/{group_id}", response_model=MessageResponse)
def delete_group(
    group_id: int,
    request: Request,
    current_user: User = Depends(require_writable_user),
    db: Session = Depends(get_db),
):
    group = _get_authorized_group(db, group_id, current_user)
    name = group.name
    db.delete(group)
    db.commit()

    record_log(
        db,
        action="group.delete",
        resource_type="group",
        resource_id=str(group_id),
        user_id=current_user.id,
        username=current_user.username,
        detail=f"Deleted group '{name}'",
        ip_address=get_client_ip(request),
    )
    return MessageResponse(message=f"Group '{name}' deleted")


@router.post("/{group_id}/nodes", response_model=GroupDetailOut)
def add_nodes_to_group(
    group_id: int,
    payload: GroupNodesAssign,
    request: Request,
    current_user: User = Depends(require_writable_user),
    db: Session = Depends(get_db),
):
    group = _get_authorized_group(db, group_id, current_user)
    target_ids = payload.resolved_node_ids()
    if not target_ids:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No node IDs provided")

    q = db.query(Node).filter(Node.id.in_(target_ids))
    if current_user.role != "admin":
        q = q.filter(Node.user_id == current_user.id)
    nodes = q.all()
    if len(nodes) != len(target_ids):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="One or more nodes were not found or access denied")

    existing_ids = {item.node_id for item in group.items}
    added = 0
    for node in nodes:
        if node.id not in existing_ids:
            db.add(NodeGroupItem(group_id=group.id, node_id=node.id))
            added += 1
    db.commit()
    db.refresh(group)

    record_log(
        db,
        action="group.add_nodes",
        resource_type="group",
        resource_id=str(group.id),
        user_id=current_user.id,
        username=current_user.username,
        detail=f"Added {added} node(s) to group '{group.name}'",
        ip_address=get_client_ip(request),
    )
    return get_group(group.id, current_user, db)


@router.delete("/{group_id}/nodes/{node_id}", response_model=MessageResponse)
def remove_node_from_group(
    group_id: int,
    node_id: int,
    request: Request,
    current_user: User = Depends(require_writable_user),
    db: Session = Depends(get_db),
):
    group = _get_authorized_group(db, group_id, current_user)
    item = (
        db.query(NodeGroupItem)
        .filter(NodeGroupItem.group_id == group.id, NodeGroupItem.node_id == node_id)
        .first()
    )
    if not item:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Node is not in this group")
    db.delete(item)
    db.commit()

    record_log(
        db,
        action="group.remove_node",
        resource_type="group",
        resource_id=str(group.id),
        user_id=current_user.id,
        username=current_user.username,
        detail=f"Removed node {node_id} from group '{group.name}'",
        ip_address=get_client_ip(request),
    )
    return MessageResponse(message="Node removed from group")
