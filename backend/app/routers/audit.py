from datetime import datetime, timezone
import csv
import io
import json
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import AuditLog, User
from app.routers.auth import require_factory_admin

router = APIRouter(tags=["audit"])


def _base_statement(user: User, action: str | None, resource_type: str | None, since: datetime | None, until: datetime | None):
    statement = select(AuditLog).where(AuditLog.factory_id == user.factory_id)
    if action:
        statement = statement.where(AuditLog.action == action)
    if resource_type:
        statement = statement.where(AuditLog.resource_type == resource_type)
    for label, value in (("since", since), ("until", until)):
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise HTTPException(status_code=400, detail=f"{label} must include a timezone.")
    if since:
        statement = statement.where(AuditLog.created_at >= since)
    if until:
        statement = statement.where(AuditLog.created_at <= until)
    if since and until and since > until:
        raise HTTPException(status_code=400, detail="since must be earlier than or equal to until.")
    return statement


def _row(row: AuditLog) -> dict:
    return {
        "id": str(row.id),
        "factory_id": str(row.factory_id),
        "actor_user_id": str(row.actor_user_id) if row.actor_user_id else None,
        "action": row.action,
        "resource_type": row.resource_type,
        "resource_id": row.resource_id,
        "details": row.details,
        "created_at": row.created_at,
    }


@router.get("/audit-logs")
def list_audit_logs(
    action: str | None = Query(default=None, max_length=80),
    resource_type: str | None = Query(default=None, max_length=80),
    since: datetime | None = None,
    until: datetime | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(require_factory_admin),
    db: Session = Depends(get_db),
):
    statement = _base_statement(user, action, resource_type, since, until)
    rows = db.scalars(statement.order_by(AuditLog.created_at.desc()).limit(limit).offset(offset)).all()
    return [_row(row) for row in rows]


@router.get("/audit-logs/export")
def export_audit_logs(
    action: str | None = Query(default=None, max_length=80),
    resource_type: str | None = Query(default=None, max_length=80),
    since: datetime | None = None,
    until: datetime | None = None,
    limit: int = Query(default=10000, ge=1, le=10000),
    user: User = Depends(require_factory_admin),
    db: Session = Depends(get_db),
):
    statement = _base_statement(user, action, resource_type, since, until)
    rows = db.scalars(statement.order_by(AuditLog.created_at.asc()).limit(limit)).all()
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["id", "factory_id", "actor_user_id", "action", "resource_type", "resource_id", "details_json", "created_at"])
    for row in rows:
        values = [
            str(row.id), str(row.factory_id),
            str(row.actor_user_id) if row.actor_user_id else "",
            row.action, row.resource_type, row.resource_id or "",
            json.dumps(row.details or {}, sort_keys=True, default=str),
            row.created_at.isoformat() if row.created_at else "",
        ]
        # Prevent spreadsheet formula execution when an exported field is opened in Excel.
        writer.writerow([("'" + value) if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r")) else value for value in values])
    output.seek(0)
    filename = "plantpulse-audit-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + ".csv"
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"', "Cache-Control": "no-store"},
    )
