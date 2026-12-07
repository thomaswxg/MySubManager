from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.api.deps import (
    get_client_ip,
    get_current_token_payload,
    get_current_user,
    login_rate_limiter,
)
from app.core.config import get_settings
from app.core.security import create_access_token, hash_password, verify_password
from app.database.database import get_db
from app.database.models import RevokedToken, User
from app.schemas.common import MessageResponse
from app.schemas.user import TokenResponse, UserLogin, UserOut, UserRegister
from app.services.audit_service import record_log

router = APIRouter(prefix="/auth", tags=["Authentication"])


@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def register(
    payload: UserRegister,
    request: Request,
    db: Session = Depends(get_db),
):
    ip = get_client_ip(request)
    settings = get_settings()
    login_rate_limiter.check(f"register:{ip}", settings.login_rate_limit_attempts, settings.login_rate_limit_window_seconds)

    existing = db.query(User).filter(User.username == payload.username).first()
    if existing:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Username already exists")

    if payload.email:
        email_exists = db.query(User).filter(User.email == payload.email).first()
        if email_exists:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email already registered")

    user = User(
        username=payload.username,
        email=payload.email,
        password_hash=hash_password(payload.password),
        role="user",
        is_active=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    record_log(
        db,
        action="auth.register",
        resource_type="user",
        resource_id=str(user.id),
        user_id=user.id,
        username=user.username,
        detail="User registered",
        ip_address=ip,
    )
    return user


@router.post("/login", response_model=TokenResponse)
def login(
    payload: UserLogin,
    request: Request,
    db: Session = Depends(get_db),
):
    ip = get_client_ip(request)
    settings = get_settings()
    limiter_key = f"login:{ip}:{payload.username}"
    login_rate_limiter.check(
        limiter_key,
        settings.login_rate_limit_attempts,
        settings.login_rate_limit_window_seconds,
    )

    user = db.query(User).filter(User.username == payload.username).first()
    if user is None or not verify_password(payload.password, user.password_hash):
        record_log(
            db,
            action="auth.login",
            resource_type="user",
            username=payload.username,
            status="failed",
            detail="Invalid username or password",
            ip_address=ip,
        )
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid username or password")

    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="User account is disabled")

    login_rate_limiter.reset(limiter_key)
    token, _jti, expire_at = create_access_token(
        user_id=user.id,
        username=user.username,
        role=user.role,
        token_version=user.token_version,
    )

    record_log(
        db,
        action="auth.login",
        resource_type="user",
        resource_id=str(user.id),
        user_id=user.id,
        username=user.username,
        detail="User logged in",
        ip_address=ip,
    )

    return TokenResponse(access_token=token, expires_at=expire_at, user=UserOut.model_validate(user))


@router.post("/logout", response_model=MessageResponse)
def logout(
    request: Request,
    payload: dict = Depends(get_current_token_payload),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    jti = payload.get("jti")
    exp = payload.get("exp")
    if jti:
        exists = db.query(RevokedToken).filter(RevokedToken.jti == jti).first()
        if not exists:
            expires_at = (
                datetime.fromtimestamp(exp, tz=timezone.utc)
                if isinstance(exp, (int, float))
                else datetime.now(timezone.utc)
            )
            db.add(RevokedToken(jti=jti, expires_at=expires_at))
            db.commit()

    record_log(
        db,
        action="auth.logout",
        resource_type="user",
        resource_id=str(current_user.id),
        user_id=current_user.id,
        username=current_user.username,
        detail="User logged out",
        ip_address=get_client_ip(request),
    )
    return MessageResponse(message="Logged out successfully")
