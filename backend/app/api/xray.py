from __future__ import annotations

import base64
import hashlib
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy.orm import Session

from app.api.deps import (
    ensure_owner_or_admin,
    get_client_ip,
    get_current_user,
    require_writable_user,
)
from app.core.security import CryptoManager
from app.database.database import get_db
from app.database.models import User, XrayClient, XrayInbound
from app.schemas.common import MessageResponse
from app.schemas.xray import (
    XrayClientCreate,
    XrayClientLinksOut,
    XrayClientOut,
    XrayClientRotateRequest,
    XrayClientTokenOut,
    XrayClientTrafficReport,
    XrayClientUpdate,
    XrayInboundCreate,
    XrayInboundOut,
    XrayInboundUpdate,
)
from app.services.audit_service import record_log
from app.services.xray_service import (
    as_utc,
    build_client_subscription,
    client_status,
    client_to_out,
    create_client,
    create_inbound,
    detect_client_format,
    inbound_to_out,
    reset_client_traffic,
    rotate_client,
    rotate_client_token,
    update_client,
    update_inbound,
    utc_now,
)

router = APIRouter(prefix="/xray", tags=["Xray Management"])
public_router = APIRouter(tags=["Xray Subscription Delivery"])


def _get_inbound(db: Session, inbound_id: int, user: User) -> XrayInbound:
    inbound = db.query(XrayInbound).filter(XrayInbound.id == inbound_id).first()
    if inbound is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Xray inbound not found")
    ensure_owner_or_admin(inbound.user_id, user)
    return inbound


def _get_client(db: Session, client_id: int, user: User) -> XrayClient:
    client = db.query(XrayClient).filter(XrayClient.id == client_id).first()
    if client is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Xray client not found")
    ensure_owner_or_admin(client.user_id, user)
    return client


def _ensure_inbound_unique(
    db: Session,
    user_id: int,
    *,
    name: str,
    server: str,
    port: int,
    protocol: str,
    exclude_id: Optional[int] = None,
) -> None:
    name_q = db.query(XrayInbound).filter(
        XrayInbound.user_id == user_id,
        XrayInbound.name == name,
    )
    endpoint_q = db.query(XrayInbound).filter(
        XrayInbound.user_id == user_id,
        XrayInbound.server == server,
        XrayInbound.port == port,
        XrayInbound.protocol == protocol,
    )
    if exclude_id is not None:
        name_q = name_q.filter(XrayInbound.id != exclude_id)
        endpoint_q = endpoint_q.filter(XrayInbound.id != exclude_id)
    if name_q.first() is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Xray inbound name already exists")
    if endpoint_q.first() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An inbound with the same server, port and protocol already exists",
        )


def _ensure_client_unique(
    db: Session,
    inbound_id: int,
    name: str,
    exclude_id: Optional[int] = None,
) -> None:
    q = db.query(XrayClient).filter(
        XrayClient.inbound_id == inbound_id,
        XrayClient.name == name,
    )
    if exclude_id is not None:
        q = q.filter(XrayClient.id != exclude_id)
    if q.first() is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Xray client name already exists")


@router.get("/inbounds", response_model=List[XrayInboundOut])
def list_inbounds(
    enabled: Optional[bool] = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    q = db.query(XrayInbound)
    if current_user.role != "admin":
        q = q.filter(XrayInbound.user_id == current_user.id)
    if enabled is not None:
        q = q.filter(XrayInbound.enabled == enabled)
    now = utc_now()
    rows = q.order_by(XrayInbound.id.desc()).all()
    return [inbound_to_out(row, now=now) for row in rows]


@router.post("/inbounds", response_model=XrayInboundOut, status_code=status.HTTP_201_CREATED)
def add_inbound(
    payload: XrayInboundCreate,
    request: Request,
    current_user: User = Depends(require_writable_user),
    db: Session = Depends(get_db),
):
    name = payload.name.strip()
    server = payload.server.strip()
    _ensure_inbound_unique(
        db,
        current_user.id,
        name=name,
        server=server,
        port=payload.port,
        protocol=payload.protocol,
    )
    try:
        inbound = create_inbound(
            db,
            current_user.id,
            payload.model_copy(update={"name": name, "server": server}),
        )
        db.commit()
        db.refresh(inbound)
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    record_log(
        db,
        action="xray_inbound.create",
        resource_type="xray_inbound",
        resource_id=str(inbound.id),
        user_id=current_user.id,
        username=current_user.username,
        detail=f"Created Xray inbound '{inbound.name}' ({inbound.protocol} {inbound.server}:{inbound.port})",
        ip_address=get_client_ip(request),
    )
    return inbound_to_out(inbound)


@router.get("/inbounds/{inbound_id}", response_model=XrayInboundOut)
def get_inbound(
    inbound_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return inbound_to_out(_get_inbound(db, inbound_id, current_user))


@router.put("/inbounds/{inbound_id}", response_model=XrayInboundOut)
def modify_inbound(
    inbound_id: int,
    payload: XrayInboundUpdate,
    request: Request,
    current_user: User = Depends(require_writable_user),
    db: Session = Depends(get_db),
):
    inbound = _get_inbound(db, inbound_id, current_user)
    new_name = payload.name.strip() if payload.name is not None else inbound.name
    new_server = payload.server.strip() if payload.server is not None else inbound.server
    new_port = payload.port if payload.port is not None else inbound.port
    new_protocol = payload.protocol if payload.protocol is not None else inbound.protocol
    if payload.protocol is not None and payload.protocol != inbound.protocol and inbound.clients:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Inbound protocol cannot be changed while clients exist",
        )
    _ensure_inbound_unique(
        db,
        inbound.user_id,
        name=new_name,
        server=new_server,
        port=new_port,
        protocol=new_protocol,
        exclude_id=inbound.id,
    )
    try:
        inbound = update_inbound(
            db,
            inbound,
            payload.model_copy(update={"name": new_name, "server": new_server}),
        )
        db.commit()
        db.refresh(inbound)
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    record_log(
        db,
        action="xray_inbound.update",
        resource_type="xray_inbound",
        resource_id=str(inbound.id),
        user_id=current_user.id,
        username=current_user.username,
        detail=f"Updated Xray inbound '{inbound.name}'",
        ip_address=get_client_ip(request),
    )
    return inbound_to_out(inbound)


@router.delete("/inbounds/{inbound_id}", response_model=MessageResponse)
def delete_inbound(
    inbound_id: int,
    request: Request,
    current_user: User = Depends(require_writable_user),
    db: Session = Depends(get_db),
):
    inbound = _get_inbound(db, inbound_id, current_user)
    name = inbound.name
    client_count = len(inbound.clients)
    db.delete(inbound)
    db.commit()
    record_log(
        db,
        action="xray_inbound.delete",
        resource_type="xray_inbound",
        resource_id=str(inbound_id),
        user_id=current_user.id,
        username=current_user.username,
        detail=f"Deleted Xray inbound '{name}' and {client_count} client(s)",
        ip_address=get_client_ip(request),
    )
    return MessageResponse(message=f"Xray inbound '{name}' deleted")


@router.get("/inbounds/{inbound_id}/clients", response_model=List[XrayClientOut])
def list_inbound_clients(
    inbound_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    inbound = _get_inbound(db, inbound_id, current_user)
    crypto = CryptoManager()
    now = utc_now()
    clients = sorted(inbound.clients, key=lambda row: row.id)
    return [client_to_out(row, inbound, crypto, now=now) for row in clients]


@router.post(
    "/inbounds/{inbound_id}/clients",
    response_model=XrayClientOut,
    status_code=status.HTTP_201_CREATED,
)
def add_client(
    inbound_id: int,
    payload: XrayClientCreate,
    request: Request,
    current_user: User = Depends(require_writable_user),
    db: Session = Depends(get_db),
):
    inbound = _get_inbound(db, inbound_id, current_user)
    name = payload.name.strip()
    _ensure_client_unique(db, inbound.id, name)
    crypto = CryptoManager()
    client = create_client(
        db,
        crypto,
        inbound,
        payload.model_copy(update={"name": name}),
    )
    db.commit()
    db.refresh(client)
    db.refresh(inbound)
    record_log(
        db,
        action="xray_client.create",
        resource_type="xray_client",
        resource_id=str(client.id),
        user_id=current_user.id,
        username=current_user.username,
        detail=f"Created Xray client '{client.name}' on inbound '{inbound.name}'",
        ip_address=get_client_ip(request),
    )
    return client_to_out(client, inbound, crypto)


@router.get("/clients/{client_id}", response_model=XrayClientOut)
def get_client(
    client_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    client = _get_client(db, client_id, current_user)
    return client_to_out(client, client.inbound, CryptoManager())


@router.put("/clients/{client_id}", response_model=XrayClientOut)
def modify_client(
    client_id: int,
    payload: XrayClientUpdate,
    request: Request,
    current_user: User = Depends(require_writable_user),
    db: Session = Depends(get_db),
):
    client = _get_client(db, client_id, current_user)
    new_name = payload.name.strip() if payload.name is not None else client.name
    _ensure_client_unique(db, client.inbound_id, new_name, exclude_id=client.id)
    client = update_client(db, client, payload.model_copy(update={"name": new_name}))
    db.commit()
    db.refresh(client)
    record_log(
        db,
        action="xray_client.update",
        resource_type="xray_client",
        resource_id=str(client.id),
        user_id=current_user.id,
        username=current_user.username,
        detail=f"Updated Xray client '{client.name}'",
        ip_address=get_client_ip(request),
    )
    return client_to_out(client, client.inbound, CryptoManager())


@router.delete("/clients/{client_id}", response_model=MessageResponse)
def delete_client(
    client_id: int,
    request: Request,
    current_user: User = Depends(require_writable_user),
    db: Session = Depends(get_db),
):
    client = _get_client(db, client_id, current_user)
    name = client.name
    db.delete(client)
    db.commit()
    record_log(
        db,
        action="xray_client.delete",
        resource_type="xray_client",
        resource_id=str(client_id),
        user_id=current_user.id,
        username=current_user.username,
        detail=f"Deleted Xray client '{name}'",
        ip_address=get_client_ip(request),
    )
    return MessageResponse(message=f"Xray client '{name}' deleted")


@router.post("/clients/{client_id}/reset-traffic", response_model=XrayClientOut)
def reset_traffic(
    client_id: int,
    request: Request,
    current_user: User = Depends(require_writable_user),
    db: Session = Depends(get_db),
):
    client = _get_client(db, client_id, current_user)
    reset_client_traffic(db, client)
    db.commit()
    db.refresh(client)
    record_log(
        db,
        action="xray_client.reset_traffic",
        resource_type="xray_client",
        resource_id=str(client.id),
        user_id=current_user.id,
        username=current_user.username,
        detail=f"Reset traffic counters for Xray client '{client.name}'",
        ip_address=get_client_ip(request),
    )
    return client_to_out(client, client.inbound, CryptoManager())


@router.post("/clients/{client_id}/rotate", response_model=XrayClientOut)
def rotate_credentials(
    client_id: int,
    payload: XrayClientRotateRequest,
    request: Request,
    current_user: User = Depends(require_writable_user),
    db: Session = Depends(get_db),
):
    client = _get_client(db, client_id, current_user)
    client = rotate_client(db, CryptoManager(), client.inbound, client, payload)
    db.commit()
    db.refresh(client)
    record_log(
        db,
        action="xray_client.rotate",
        resource_type="xray_client",
        resource_id=str(client.id),
        user_id=current_user.id,
        username=current_user.username,
        detail=f"Rotated credentials and subscription token for Xray client '{client.name}'",
        ip_address=get_client_ip(request),
    )
    return client_to_out(client, client.inbound, CryptoManager())


@router.post("/clients/{client_id}/traffic", response_model=XrayClientOut)
def report_client_traffic(
    client_id: int,
    payload: XrayClientTrafficReport,
    current_user: User = Depends(require_writable_user),
    db: Session = Depends(get_db),
):
    client = _get_client(db, client_id, current_user)
    client.upload_bytes = payload.upload_bytes
    client.download_bytes = payload.download_bytes
    if payload.mark_online:
        client.last_seen_at = utc_now()
        client.last_ip = payload.ip
    db.commit()
    db.refresh(client)
    return client_to_out(client, client.inbound, CryptoManager())


@router.get("/clients/{client_id}/links", response_model=XrayClientLinksOut)
def get_client_links(
    client_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    client = _get_client(db, client_id, current_user)
    crypto = CryptoManager()
    out = client_to_out(client, client.inbound, crypto)
    return XrayClientLinksOut(
        client_id=client.id,
        share_link=out.share_link,
        sub_path=out.sub_path,
    )


@router.post("/clients/{client_id}/rotate-token", response_model=XrayClientTokenOut)
def rotate_subscription_token(
    client_id: int,
    request: Request,
    current_user: User = Depends(require_writable_user),
    db: Session = Depends(get_db),
):
    client = _get_client(db, client_id, current_user)
    raw_token = rotate_client_token(db, CryptoManager(), client)
    db.commit()
    db.refresh(client)
    record_log(
        db,
        action="xray_client.rotate_token",
        resource_type="xray_client",
        resource_id=str(client.id),
        user_id=current_user.id,
        username=current_user.username,
        detail=f"Rotated subscription token for Xray client '{client.name}'",
        ip_address=get_client_ip(request),
    )
    return XrayClientTokenOut(
        client_id=client.id,
        token_prefix=client.token_prefix,
        sub_path=f"/sub/client/{raw_token}",
    )


@public_router.get("/sub/client/{token}")
def deliver_xray_client_subscription(
    token: str,
    request: Request,
    client_format: Optional[str] = Query(default=None, alias="client"),
    db: Session = Depends(get_db),
):
    token_hash = hashlib.sha256(token.strip().encode("utf-8")).hexdigest()
    client = db.query(XrayClient).filter(XrayClient.token_hash == token_hash).first()
    if client is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Invalid Xray client subscription")

    inbound = client.inbound
    owner = client.owner
    if inbound is None or owner is None or not owner.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Xray client account is unavailable")

    state = client_status(client, inbound)
    if state != "active":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Xray client subscription is unavailable: {state}",
        )

    target_format = detect_client_format(client_format, request.headers.get("user-agent", ""))
    crypto = CryptoManager()
    try:
        result = build_client_subscription(client, inbound, crypto, target_format)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    client.last_subscription_at = utc_now()
    db.commit()

    title = base64.b64encode(f"MySub - {client.name}".encode("utf-8")).decode("ascii")
    headers = {
        "Content-Disposition": f'attachment; filename="{result.filename}"',
        "Profile-Update-Interval": "24",
        "Profile-Title": f"base64:{title}",
        "Cache-Control": "no-store",
    }
    info = [f"upload={int(client.upload_bytes or 0)}", f"download={int(client.download_bytes or 0)}"]
    if client.traffic_limit_bytes is not None:
        info.append(f"total={client.traffic_limit_bytes}")
    expires_at = as_utc(client.expires_at)
    if expires_at is not None:
        info.append(f"expire={int(expires_at.timestamp())}")
    headers["Subscription-Userinfo"] = "; ".join(info)

    return Response(content=result.content, media_type=result.content_type, headers=headers)
