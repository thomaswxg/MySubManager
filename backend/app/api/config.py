from __future__ import annotations

from typing import List

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.orm import Session

from app.api.deps import get_client_ip, get_current_user
from app.database.database import get_db
from app.database.models import User
from app.schemas.config import ConvertRequest, ConvertResponse, FormatInfo
from app.services.audit_service import record_log
from app.services.convert_service import ConvertService

router = APIRouter(prefix="/config", tags=["Config Conversion"])


@router.get("/formats", response_model=List[FormatInfo])
def get_supported_formats(current_user: User = Depends(get_current_user)):
    service = ConvertService()
    return service.list_formats()


@router.post("/convert", response_model=ConvertResponse)
def convert_config(
    payload: ConvertRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    service = ConvertService()
    try:
        result = service.convert(db, current_user, payload)
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    record_log(
        db,
        action="config.convert",
        resource_type="config",
        user_id=current_user.id,
        username=current_user.username,
        detail=f"Converted {result.node_count} nodes to {result.target_format}",
        ip_address=get_client_ip(request),
    )
    return ConvertResponse(
        target_format=result.target_format,
        filename=result.filename,
        content_type=result.content_type,
        node_count=result.node_count,
        content=result.content,
        warnings=result.warnings,
    )


@router.post("/export")
def export_config(
    payload: ConvertRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    service = ConvertService()
    try:
        result = service.convert(db, current_user, payload)
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    record_log(
        db,
        action="config.export",
        resource_type="config",
        user_id=current_user.id,
        username=current_user.username,
        detail=f"Exported {result.node_count} nodes as {result.filename}",
        ip_address=get_client_ip(request),
    )
    return Response(
        content=result.content,
        media_type=result.content_type,
        headers={
            "Content-Disposition": f'attachment; filename="{result.filename}"',
        },
    )
