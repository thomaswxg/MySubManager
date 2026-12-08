from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy.orm import Session

from app.api.deps import get_client_ip, get_current_user, require_admin
from app.core.scheduler import scheduler_manager
from app.database.database import get_db
from app.database.models import (
    Node,
    NodeGroup,
    OperationLog,
    Subscription,
    SubscriptionUsage,
    UpdateTask,
    User,
    XrayClient,
    XrayInbound,
)
from app.schemas.common import MessageResponse
from app.schemas.subscription import UpdateTaskOut
from app.services.audit_service import record_log
from app.services.backup_service import export_backup_payload, validate_backup_payload
from app.services.subscription_service import build_usage_out
from app.services.xray_service import ONLINE_WINDOW, as_utc, client_status

router = APIRouter(tags=["System & Dashboard"])


@router.get("/dashboard/stats")
def get_dashboard_stats(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    sub_q = db.query(Subscription)
    node_q = db.query(Node)
    group_q = db.query(NodeGroup)
    xray_inbound_q = db.query(XrayInbound)
    xray_client_q = db.query(XrayClient)

    if current_user.role != "admin":
        sub_q = sub_q.filter(Subscription.user_id == current_user.id)
        node_q = node_q.filter(Node.user_id == current_user.id)
        group_q = group_q.filter(NodeGroup.user_id == current_user.id)
        xray_inbound_q = xray_inbound_q.filter(XrayInbound.user_id == current_user.id)
        xray_client_q = xray_client_q.filter(XrayClient.user_id == current_user.id)

    subs = sub_q.all()
    sub_ids = [s.id for s in subs]
    sub_name_map = {s.id: s.name for s in subs}

    total_nodes = node_q.count()
    available_nodes = node_q.filter(Node.status == "available").count()
    unavailable_nodes = node_q.filter(Node.status.in_(["unavailable", "timeout"])).count()
    untested_nodes = node_q.filter(Node.status == "untested").count()
    now = datetime.now(timezone.utc)
    xray_clients = xray_client_q.all()
    xray_active_clients = sum(
        1
        for client in xray_clients
        if client.inbound is not None and client_status(client, client.inbound, now) == "active"
    )
    xray_online_clients = sum(
        1
        for client in xray_clients
        if as_utc(client.last_seen_at) is not None
        and as_utc(client.last_seen_at) >= now - ONLINE_WINDOW
    )
    xray_traffic_used = sum(
        int(client.upload_bytes or 0) + int(client.download_bytes or 0)
        for client in xray_clients
    )

    recent_tasks: List[Dict[str, Any]] = []
    if sub_ids:
        tasks = (
            db.query(UpdateTask)
            .filter(UpdateTask.subscription_id.in_(sub_ids))
            .order_by(UpdateTask.started_at.desc(), UpdateTask.id.desc())
            .limit(10)
            .all()
        )
        for t in tasks:
            recent_tasks.append(
                UpdateTaskOut(
                    id=t.id,
                    subscription_id=t.subscription_id,
                    subscription_name=sub_name_map.get(t.subscription_id),
                    trigger_type=t.trigger_type,
                    status=t.status,
                    detected_format=t.detected_format,
                    nodes_total=t.nodes_total,
                    nodes_added=t.nodes_added,
                    nodes_updated=t.nodes_updated,
                    error_message=t.error_message,
                    started_at=t.started_at,
                    finished_at=t.finished_at,
                ).model_dump()
            )

    soon_cutoff = now + timedelta(days=7)
    expiring_soon: List[Dict[str, Any]] = []
    usage_summaries: List[Dict[str, Any]] = []

    for s in subs:
        latest_usage = (
            db.query(SubscriptionUsage)
            .filter(SubscriptionUsage.subscription_id == s.id)
            .order_by(SubscriptionUsage.recorded_at.desc(), SubscriptionUsage.id.desc())
            .first()
        )
        usage_out = build_usage_out(s.id, latest_usage)
        usage_summaries.append(
            {
                "subscription_id": s.id,
                "subscription_name": s.name,
                **usage_out.model_dump(),
            }
        )
        if latest_usage and latest_usage.expire_at:
            exp_dt = latest_usage.expire_at
            if exp_dt.tzinfo is None:
                exp_dt = exp_dt.replace(tzinfo=timezone.utc)
            if exp_dt <= soon_cutoff:
                expiring_soon.append(
                    {
                        "subscription_id": s.id,
                        "subscription_name": s.name,
                        "expire_at": exp_dt.isoformat(),
                        "expired": exp_dt <= now,
                    }
                )

    return {
        "subscriptions_total": len(subs),
        "subscriptions_failed": sum(1 for s in subs if s.status == "failed"),
        "nodes_total": total_nodes,
        "nodes_available": available_nodes,
        "nodes_unavailable": unavailable_nodes,
        "nodes_untested": untested_nodes,
        "groups_total": group_q.count(),
        "xray_inbounds_total": xray_inbound_q.count(),
        "xray_clients_total": len(xray_clients),
        "xray_clients_active": xray_active_clients,
        "xray_clients_online": xray_online_clients,
        "xray_traffic_used_bytes": xray_traffic_used,
        "recent_tasks": recent_tasks,
        "expiring_subscriptions": expiring_soon,
        "usage_summaries": usage_summaries,
    }


@router.get("/tasks", response_model=List[UpdateTaskOut])
def list_update_tasks(
    subscription_id: Optional[int] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    sub_q = db.query(Subscription)
    if current_user.role != "admin":
        sub_q = sub_q.filter(Subscription.user_id == current_user.id)
    subs = sub_q.all()
    sub_map = {s.id: s.name for s in subs}
    if not sub_map:
        return []

    q = db.query(UpdateTask).filter(UpdateTask.subscription_id.in_(list(sub_map.keys())))
    if subscription_id is not None:
        if subscription_id not in sub_map:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Subscription not found")
        q = q.filter(UpdateTask.subscription_id == subscription_id)

    tasks = q.order_by(UpdateTask.started_at.desc(), UpdateTask.id.desc()).limit(limit).all()
    return [
        UpdateTaskOut(
            id=t.id,
            subscription_id=t.subscription_id,
            subscription_name=sub_map.get(t.subscription_id),
            trigger_type=t.trigger_type,
            status=t.status,
            detected_format=t.detected_format,
            nodes_total=t.nodes_total,
            nodes_added=t.nodes_added,
            nodes_updated=t.nodes_updated,
            error_message=t.error_message,
            started_at=t.started_at,
            finished_at=t.finished_at,
        )
        for t in tasks
    ]


@router.get("/logs")
def list_operation_logs(
    limit: int = Query(default=100, ge=1, le=500),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    q = db.query(OperationLog)
    if current_user.role != "admin":
        q = q.filter(OperationLog.user_id == current_user.id)
    logs = q.order_by(OperationLog.created_at.desc(), OperationLog.id.desc()).limit(limit).all()
    return [
        {
            "id": log.id,
            "user_id": log.user_id,
            "username": log.username,
            "action": log.action,
            "resource_type": log.resource_type,
            "resource_id": log.resource_id,
            "status": log.status,
            "detail": log.detail,
            "ip_address": log.ip_address,
            "created_at": log.created_at,
        }
        for log in logs
    ]


@router.get("/system/scheduler")
def get_scheduler_status(_admin: User = Depends(require_admin)):
    return scheduler_manager.status()


@router.post("/system/scheduler/run")
async def trigger_scheduler_run(
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    count = await scheduler_manager.run_due_updates()
    record_log(
        db,
        action="system.scheduler_run",
        resource_type="scheduler",
        user_id=admin.id,
        username=admin.username,
        detail=f"Triggered due subscription updates: {count} updated",
        ip_address=get_client_ip(request),
    )
    return {"updated_subscriptions": count}


@router.get("/system/backup")
def download_backup(
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    payload = export_backup_payload(db)
    record_log(
        db,
        action="system.backup_export",
        resource_type="system",
        user_id=admin.id,
        username=admin.username,
        detail="Exported system backup snapshot",
        ip_address=get_client_ip(request),
    )
    content = json.dumps(payload, indent=2, ensure_ascii=False)
    filename = f"mysub-backup-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}.json"
    return Response(
        content=content,
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/system/backup/verify", response_model=MessageResponse)
def verify_backup(
    payload: Dict[str, Any],
    _admin: User = Depends(require_admin),
):
    if not validate_backup_payload(payload):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid backup payload structure")
    return MessageResponse(
        message=(
            f"Backup payload valid: {len(payload.get('subscriptions', []))} subscriptions, "
            f"{len(payload.get('nodes', []))} nodes, {len(payload.get('node_groups', []))} groups"
        )
    )
