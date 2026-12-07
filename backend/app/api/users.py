from __future__ import annotations

from typing import List

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.api.deps import get_client_ip, get_current_user, require_admin, require_writable_user
from app.core.security import hash_password, verify_password
from app.database.database import get_db
from app.database.models import User
from app.schemas.common import MessageResponse
from app.schemas.user import PasswordChange, UserCreate, UserOut, UserUpdate
from app.services.audit_service import record_log

router = APIRouter(prefix="/users", tags=["Users"])


@router.get("/me", response_model=UserOut)
def get_me(current_user: User = Depends(get_current_user)):
    return current_user


@router.put("/me/password", response_model=MessageResponse)
def change_my_password(
    payload: PasswordChange,
    request: Request,
    current_user: User = Depends(require_writable_user),
    db: Session = Depends(get_db),
):
    if not verify_password(payload.current_password, current_user.password_hash):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Current password is incorrect")

    current_user.password_hash = hash_password(payload.new_password)
    current_user.token_version += 1
    db.commit()

    record_log(
        db,
        action="user.password_change",
        resource_type="user",
        resource_id=str(current_user.id),
        user_id=current_user.id,
        username=current_user.username,
        detail="Password updated",
        ip_address=get_client_ip(request),
    )
    return MessageResponse(message="Password updated successfully. Please log in again.")


@router.get("", response_model=List[UserOut])
def list_users(
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    return db.query(User).order_by(User.id.asc()).all()


@router.post("", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def create_user(
    payload: UserCreate,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    if db.query(User).filter(User.username == payload.username).first():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Username already exists")
    if payload.email and db.query(User).filter(User.email == payload.email).first():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email already exists")

    user = User(
        username=payload.username,
        email=payload.email,
        password_hash=hash_password(payload.password),
        role=payload.role.value,
        is_active=payload.is_active,
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    record_log(
        db,
        action="admin.user_create",
        resource_type="user",
        resource_id=str(user.id),
        user_id=admin.id,
        username=admin.username,
        detail=f"Created user '{user.username}' with role '{user.role}'",
        ip_address=get_client_ip(request),
    )
    return user


@router.put("/{user_id}", response_model=UserOut)
def update_user(
    user_id: int,
    payload: UserUpdate,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    if payload.email is not None:
        user.email = payload.email
    if payload.role is not None:
        if user.id == admin.id and payload.role.value != "admin":
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Cannot downgrade your own admin role")
        user.role = payload.role.value
    if payload.is_active is not None:
        if user.id == admin.id and not payload.is_active:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Cannot disable your own account")
        user.is_active = payload.is_active
        if not payload.is_active:
            user.token_version += 1

    db.commit()
    db.refresh(user)

    record_log(
        db,
        action="admin.user_update",
        resource_type="user",
        resource_id=str(user.id),
        user_id=admin.id,
        username=admin.username,
        detail=f"Updated user '{user.username}'",
        ip_address=get_client_ip(request),
    )
    return user


@router.delete("/{user_id}", response_model=MessageResponse)
def delete_user(
    user_id: int,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    if user_id == admin.id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Cannot delete your own admin account")

    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    username = user.username
    db.delete(user)
    db.commit()

    record_log(
        db,
        action="admin.user_delete",
        resource_type="user",
        resource_id=str(user_id),
        user_id=admin.id,
        username=admin.username,
        detail=f"Deleted user '{username}'",
        ip_address=get_client_ip(request),
    )
    return MessageResponse(message=f"User '{username}' deleted")
