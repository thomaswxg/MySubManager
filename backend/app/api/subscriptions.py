from __future__ import annotations

from typing import List

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.api.deps import ensure_owner_or_admin, get_client_ip, get_current_user, require_writable_user
from app.core.security import SSRFError
from app.database.database import get_db
from app.database.models import Subscription, SubscriptionUsage, User
from app.schemas.common import MessageResponse
from app.schemas.subscription import (
    SubscriptionCreate,
    SubscriptionOut,
    SubscriptionRefreshResponse,
    SubscriptionUpdate,
    SubscriptionUsageOut,
    UpdateTaskOut,
)
from app.services.audit_service import record_log
from app.services.subscription_service import SubscriptionService, build_usage_out

router = APIRouter(prefix="/subscriptions", tags=["Subscriptions"])


def _to_subscription_out(db: Session, sub: Subscription) -> SubscriptionOut:
    latest_usage = (
        db.query(SubscriptionUsage)
        .filter(SubscriptionUsage.subscription_id == sub.id)
        .order_by(SubscriptionUsage.recorded_at.desc(), SubscriptionUsage.id.desc())
        .first()
    )
    return SubscriptionOut(
        id=sub.id,
        user_id=sub.user_id,
        name=sub.name,
        url_masked=sub.url_masked,
        status=sub.status,
        update_interval=sub.update_interval,
        auto_update=sub.auto_update,
        enabled=sub.enabled,
        node_count=sub.node_count,
        last_error=sub.last_error,
        last_updated_at=sub.last_updated_at,
        next_update_at=sub.next_update_at,
        retry_count=sub.retry_count,
        created_at=sub.created_at,
        updated_at=sub.updated_at,
        usage=build_usage_out(sub.id, latest_usage),
    )


def _get_authorized_sub(db: Session, sub_id: int, user: User) -> Subscription:
    sub = db.query(Subscription).filter(Subscription.id == sub_id).first()
    if not sub:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Subscription not found")
    ensure_owner_or_admin(sub.user_id, user)
    return sub


@router.post("", response_model=SubscriptionOut, status_code=status.HTTP_201_CREATED)
def create_subscription(
    payload: SubscriptionCreate,
    request: Request,
    current_user: User = Depends(require_writable_user),
    db: Session = Depends(get_db),
):
    service = SubscriptionService()
    try:
        sub = service.create_subscription(db, current_user, payload)
    except SSRFError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    record_log(
        db,
        action="subscription.create",
        resource_type="subscription",
        resource_id=str(sub.id),
        user_id=current_user.id,
        username=current_user.username,
        detail=f"Created subscription '{sub.name}' ({sub.url_masked})",
        ip_address=get_client_ip(request),
    )
    return _to_subscription_out(db, sub)


@router.get("", response_model=List[SubscriptionOut])
def list_subscriptions(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    q = db.query(Subscription)
    if current_user.role != "admin":
        q = q.filter(Subscription.user_id == current_user.id)
    subs = q.order_by(Subscription.id.desc()).all()
    return [_to_subscription_out(db, s) for s in subs]


@router.get("/{sub_id}", response_model=SubscriptionOut)
def get_subscription(
    sub_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    sub = _get_authorized_sub(db, sub_id, current_user)
    return _to_subscription_out(db, sub)


@router.put("/{sub_id}", response_model=SubscriptionOut)
def update_subscription(
    sub_id: int,
    payload: SubscriptionUpdate,
    request: Request,
    current_user: User = Depends(require_writable_user),
    db: Session = Depends(get_db),
):
    sub = _get_authorized_sub(db, sub_id, current_user)
    service = SubscriptionService()
    try:
        sub = service.update_subscription(db, sub, payload)
    except SSRFError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    record_log(
        db,
        action="subscription.update",
        resource_type="subscription",
        resource_id=str(sub.id),
        user_id=current_user.id,
        username=current_user.username,
        detail=f"Updated subscription '{sub.name}'",
        ip_address=get_client_ip(request),
    )
    return _to_subscription_out(db, sub)


@router.delete("/{sub_id}", response_model=MessageResponse)
def delete_subscription(
    sub_id: int,
    request: Request,
    current_user: User = Depends(require_writable_user),
    db: Session = Depends(get_db),
):
    sub = _get_authorized_sub(db, sub_id, current_user)
    name = sub.name
    service = SubscriptionService()
    service.delete_subscription(db, sub)

    record_log(
        db,
        action="subscription.delete",
        resource_type="subscription",
        resource_id=str(sub_id),
        user_id=current_user.id,
        username=current_user.username,
        detail=f"Deleted subscription '{name}'",
        ip_address=get_client_ip(request),
    )
    return MessageResponse(message=f"Subscription '{name}' deleted")


@router.post("/{sub_id}/refresh", response_model=SubscriptionRefreshResponse)
async def refresh_subscription(
    sub_id: int,
    request: Request,
    current_user: User = Depends(require_writable_user),
    db: Session = Depends(get_db),
):
    sub = _get_authorized_sub(db, sub_id, current_user)
    service = SubscriptionService()
    sub, task, warnings = await service.refresh_subscription(db, sub, trigger_type="manual")

    record_log(
        db,
        action="subscription.refresh",
        resource_type="subscription",
        resource_id=str(sub.id),
        user_id=current_user.id,
        username=current_user.username,
        status=task.status,
        detail=f"Refreshed subscription '{sub.name}': {task.status} ({task.nodes_total} nodes)",
        ip_address=get_client_ip(request),
    )

    return SubscriptionRefreshResponse(
        subscription=_to_subscription_out(db, sub),
        task=UpdateTaskOut(
            id=task.id,
            subscription_id=task.subscription_id,
            subscription_name=sub.name,
            trigger_type=task.trigger_type,
            status=task.status,
            detected_format=task.detected_format,
            nodes_total=task.nodes_total,
            nodes_added=task.nodes_added,
            nodes_updated=task.nodes_updated,
            error_message=task.error_message,
            started_at=task.started_at,
            finished_at=task.finished_at,
        ),
        warnings=warnings,
    )


@router.get("/{sub_id}/usage", response_model=SubscriptionUsageOut)
def get_subscription_usage(
    sub_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    sub = _get_authorized_sub(db, sub_id, current_user)
    latest = (
        db.query(SubscriptionUsage)
        .filter(SubscriptionUsage.subscription_id == sub.id)
        .order_by(SubscriptionUsage.recorded_at.desc(), SubscriptionUsage.id.desc())
        .first()
    )
    return build_usage_out(sub.id, latest)
