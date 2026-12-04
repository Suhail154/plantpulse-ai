from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import AuditLog, User
from app.routers.auth import require_factory_admin

router = APIRouter(tags=["audit"])


@router.get("/audit-logs")
def list_audit_logs(
    action: str | None = Query(default=None, max_length=80),
    resource_type: str | None = Query(default=None, max_length=80),
    since: datetime | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(require_factory_admin),
    db: Session = Depends(get_db),
):
    statement = select(AuditLog).where(AuditLog.factory_id == user.factory_id)
    if action:
        statement = statement.where(AuditLog.action == action)
    if resource_type:
        statement = statement.where(AuditLog.resource_type == resource_type)
    if since:
        if since.tzinfo is None or since.utcoffset() is None:
            from fastapi import HTTPException
            raise HTTPException(status_code=400, detail="since must include a timezone.")
        statement = statement.where(AuditLog.created_at >= since)
    rows = db.scalars(
        statement.order_by(AuditLog.created_at.desc()).limit(limit).offset(offset)
    ).all()
    return [
        {
            "id": str(row.id),
            "factory_id": str(row.factory_id),
            "actor_user_id": str(row.actor_user_id) if row.actor_user_id else None,
            "action": row.action,
            "resource_type": row.resource_type,
            "resource_id": row.resource_id,
            "details": row.details,
            "created_at": row.created_at,
        }
        for row in rows
    ]
