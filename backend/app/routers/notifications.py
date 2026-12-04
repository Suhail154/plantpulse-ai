import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Notification, User
from app.routers.auth import get_current_user

router = APIRouter(prefix="/notifications", tags=["notifications"])


def create_notification(db: Session, *, factory_id, recipient_user_id, event_type: str,
                        title: str, message: str, resource_type: str, resource_id) -> None:
    if recipient_user_id is None:
        return
    db.add(Notification(
        factory_id=factory_id, recipient_user_id=recipient_user_id,
        event_type=event_type, title=title, message=message,
        resource_type=resource_type, resource_id=str(resource_id),
    ))


def _serialize(item: Notification) -> dict:
    return {
        "id": str(item.id), "event_type": item.event_type, "title": item.title,
        "message": item.message, "resource_type": item.resource_type,
        "resource_id": item.resource_id, "is_read": item.is_read,
        "created_at": item.created_at, "read_at": item.read_at,
    }


@router.get("")
def list_notifications(
    unread_only: bool = False,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    statement = select(Notification).where(
        Notification.factory_id == user.factory_id,
        Notification.recipient_user_id == user.id,
    )
    if unread_only:
        statement = statement.where(Notification.is_read.is_(False))
    rows = db.scalars(statement.order_by(Notification.created_at.desc()).limit(limit).offset(offset)).all()
    unread_count = db.scalar(select(__import__("sqlalchemy").func.count()).select_from(Notification).where(
        Notification.factory_id == user.factory_id,
        Notification.recipient_user_id == user.id,
        Notification.is_read.is_(False),
    )) or 0
    return {"items": [_serialize(row) for row in rows], "unread_count": unread_count}


@router.post("/{notification_id}/read")
def mark_notification_read(
    notification_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    item = db.scalar(select(Notification).where(
        Notification.id == notification_id,
        Notification.factory_id == user.factory_id,
        Notification.recipient_user_id == user.id,
    ))
    if item is None:
        raise HTTPException(status_code=404, detail="Notification not found.")
    if not item.is_read:
        item.is_read = True
        item.read_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(item)
    return _serialize(item)


@router.post("/read-all")
def mark_all_notifications_read(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    rows = db.scalars(select(Notification).where(
        Notification.factory_id == user.factory_id,
        Notification.recipient_user_id == user.id,
        Notification.is_read.is_(False),
    )).all()
    now = datetime.now(timezone.utc)
    for item in rows:
        item.is_read = True
        item.read_at = now
    db.commit()
    return {"updated": len(rows)}
