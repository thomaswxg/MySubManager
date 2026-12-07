from __future__ import annotations

from typing import Optional

from sqlalchemy.orm import Session

from app.core.logging_utils import redact_sensitive
from app.database.models import OperationLog


def record_log(
    db: Session,
    *,
    action: str,
    resource_type: str,
    user_id: Optional[int] = None,
    username: Optional[str] = None,
    resource_id: Optional[str] = None,
    status: str = "success",
    detail: Optional[str] = None,
    ip_address: Optional[str] = None,
) -> OperationLog:
    """Persist an audit log entry with sensitive values redacted."""
    entry = OperationLog(
        user_id=user_id,
        username=username,
        action=action,
        resource_type=resource_type,
        resource_id=str(resource_id) if resource_id is not None else None,
        status=status,
        detail=redact_sensitive(detail or "")[:2000] if detail else None,
        ip_address=ip_address,
    )
    db.add(entry)
    db.commit()
    db.refresh(entry)
    return entry
