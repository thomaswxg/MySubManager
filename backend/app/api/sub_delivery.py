from __future__ import annotations

import base64
import hashlib
import secrets
from datetime import datetime, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import get_client_ip, get_current_user, require_writable_user
from app.core.security import CryptoManager
from app.database.database import get_db
from app.database.models import SubToken, Subscription, SubscriptionUsage, User
from app.schemas.common import MessageResponse
from app.schemas.config import ConvertRequest
from app.services.audit_service import record_log
from app.services.convert_service import ConvertService

api_router = APIRouter(prefix="/sub-tokens", tags=["Subscription Delivery"])
public_router = APIRouter(tags=["Subscription Delivery"])


class SubTokenCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    group_id: Optional[int] = None
    subscription_id: Optional[int] = None
    default_client: str = Field(default="auto", pattern=r"^(auto|clash|singbox|uri)$")


class SubTokenOut(BaseModel):
    id: int
    name: str
    token_prefix: str
    sub_path: str
    group_id: Optional[int] = None
    subscription_id: Optional[int] = None
    default_client: str
    is_active: bool
    last_used_at: Optional[datetime] = None
    created_at: datetime


def _hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def detect_client_format(
    client_param: Optional[str],
    user_agent: str,
    default_client: Optional[str],
) -> str:
    """Resolve output format from ?client= override, User-Agent, or token default."""
    if client_param:
        cp = client_param.strip().lower()
        if cp in {"clash", "mihomo", "stash", "clashmeta"}:
            return "clash"
        if cp in {"singbox", "sing-box", "nb4a", "nekobox-android", "nekobox"}:
            return "singbox"
        if cp in {"uri", "v2ray", "v2rayn", "shadowrocket", "base64"}:
            return "uri"

    ua = (user_agent or "").lower()
    if any(k in ua for k in ("sing-box", "singbox", "sfa", "sfi", "sfm", "nekobox", "nb4a", "hiddify")):
        return "singbox"
    if any(k in ua for k in ("clash", "mihomo", "stash", "verge", "flclash")):
        return "clash"
    if any(k in ua for k in ("v2ray", "shadowrocket", "quantumult", "streisand", "karing")):
        return "uri"

    if default_client and default_client != "auto":
        return default_client
    return "clash"


def _aggregate_userinfo_header(db: Session, user: User) -> Optional[str]:
    subs = db.query(Subscription).filter(Subscription.user_id == user.id, Subscription.enabled.is_(True)).all()
    upload = 0
    download = 0
    total = 0
    has_usage = False
    earliest_expire: Optional[int] = None

    for s in subs:
        rec = (
            db.query(SubscriptionUsage)
            .filter(SubscriptionUsage.subscription_id == s.id)
            .order_by(SubscriptionUsage.recorded_at.desc(), SubscriptionUsage.id.desc())
            .first()
        )
        if rec is None:
            continue
        has_usage = True
        upload += rec.upload_bytes or 0
        download += rec.download_bytes or 0
        total += rec.total_bytes or 0
        if rec.expire_at:
            dt = rec.expire_at if rec.expire_at.tzinfo else rec.expire_at.replace(tzinfo=timezone.utc)
            ts = int(dt.timestamp())
            if earliest_expire is None or ts < earliest_expire:
                earliest_expire = ts

    if not has_usage:
        return None

    parts = [f"upload={upload}", f"download={download}", f"total={total}"]
    if earliest_expire is not None:
        parts.append(f"expire={earliest_expire}")
    return "; ".join(parts)


@api_router.post("", response_model=SubTokenOut, status_code=status.HTTP_201_CREATED)
def create_sub_token(
    payload: SubTokenCreate,
    request: Request,
    current_user: User = Depends(require_writable_user),
    db: Session = Depends(get_db),
):
    raw_token = secrets.token_urlsafe(24)
    crypto = CryptoManager()
    row = SubToken(
        user_id=current_user.id,
        name=payload.name.strip(),
        token_hash=_hash_token(raw_token),
        token_prefix=raw_token[:8],
        token_encrypted=crypto.encrypt(raw_token),
        group_id=payload.group_id,
        subscription_id=payload.subscription_id,
        default_client=payload.default_client,
        is_active=True,
    )
    db.add(row)
    db.commit()
    db.refresh(row)

    record_log(
        db,
        action="sub_token.create",
        resource_type="sub_token",
        resource_id=str(row.id),
        user_id=current_user.id,
        username=current_user.username,
        detail=f"Created subscription delivery token '{row.name}' ({row.token_prefix}***)",
        ip_address=get_client_ip(request),
    )

    return SubTokenOut(
        id=row.id,
        name=row.name,
        token_prefix=row.token_prefix,
        sub_path=f"/sub/{raw_token}",
        group_id=row.group_id,
        subscription_id=row.subscription_id,
        default_client=row.default_client or "auto",
        is_active=row.is_active,
        last_used_at=row.last_used_at,
        created_at=row.created_at,
    )


@api_router.get("", response_model=List[SubTokenOut])
def list_sub_tokens(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    crypto = CryptoManager()
    rows = (
        db.query(SubToken)
        .filter(SubToken.user_id == current_user.id)
        .order_by(SubToken.id.desc())
        .all()
    )
    out: List[SubTokenOut] = []
    for row in rows:
        raw_token = crypto.decrypt(row.token_encrypted) if row.token_encrypted else f"{row.token_prefix}***"
        out.append(
            SubTokenOut(
                id=row.id,
                name=row.name,
                token_prefix=row.token_prefix,
                sub_path=f"/sub/{raw_token}",
                group_id=row.group_id,
                subscription_id=row.subscription_id,
                default_client=row.default_client or "auto",
                is_active=row.is_active,
                last_used_at=row.last_used_at,
                created_at=row.created_at,
            )
        )
    return out


@api_router.delete("/{token_id}", response_model=MessageResponse)
def revoke_sub_token(
    token_id: int,
    request: Request,
    current_user: User = Depends(require_writable_user),
    db: Session = Depends(get_db),
):
    row = db.query(SubToken).filter(SubToken.id == token_id).first()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Subscription token not found")
    if current_user.role != "admin" and row.user_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")

    name = row.name
    db.delete(row)
    db.commit()

    record_log(
        db,
        action="sub_token.delete",
        resource_type="sub_token",
        resource_id=str(token_id),
        user_id=current_user.id,
        username=current_user.username,
        detail=f"Revoked subscription delivery token '{name}'",
        ip_address=get_client_ip(request),
    )
    return MessageResponse(message=f"Subscription token '{name}' revoked")


@public_router.get("/sub/{token}")
def deliver_subscription(
    token: str,
    request: Request,
    client: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
):
    token_hash = _hash_token(token.strip())
    row = db.query(SubToken).filter(SubToken.token_hash == token_hash).first()
    if not row or not row.is_active:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Invalid or revoked subscription token")

    owner = db.query(User).filter(User.id == row.user_id).first()
    if not owner or not owner.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="account disabled")

    target_format = detect_client_format(
        client,
        request.headers.get("user-agent", ""),
        row.default_client,
    )

    service = ConvertService()
    try:
        result = service.convert(
            db,
            owner,
            ConvertRequest(
                target_format=target_format,
                group_id=row.group_id,
                subscription_id=row.subscription_id,
                group_name=row.name or "Proxy",
            ),
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    row.last_used_at = datetime.now(timezone.utc)
    db.commit()

    profile_title_b64 = base64.b64encode(f"MySub - {row.name}".encode("utf-8")).decode("ascii")
    headers = {
        "Content-Disposition": f'attachment; filename="{result.filename}"',
        "Profile-Update-Interval": "24",
        "Profile-Title": f"base64:{profile_title_b64}",
        "Cache-Control": "no-store",
    }
    userinfo = _aggregate_userinfo_header(db, owner)
    if userinfo:
        headers["Subscription-Userinfo"] = userinfo

    return Response(content=result.content, media_type=result.content_type, headers=headers)
