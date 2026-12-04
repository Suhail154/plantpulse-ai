import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.audit import record_audit
from app.database import get_db
from app.models import DowntimeEvent, Equipment, User
from app.routers.auth import get_current_user, require_knowledge_editor

router = APIRouter(tags=["downtime"])


class DowntimeCreate(BaseModel):
    started_at: datetime
    category: str = Field(default="unclassified", min_length=2, max_length=64)
    description: str | None = Field(default=None, max_length=2000)
    source_work_order_id: uuid.UUID | None = None

    @model_validator(mode="after")
    def timezone_required(self):
        if self.started_at.tzinfo is None or self.started_at.utcoffset() is None:
            raise ValueError("started_at must include a timezone")
        return self


class RestoreRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    restored_at: datetime

    @model_validator(mode="after")
    def timezone_required(self):
        if self.restored_at.tzinfo is None or self.restored_at.utcoffset() is None:
            raise ValueError("restored_at must include a timezone")
        return self


def _as_utc(value):
    """SQLite may return naive datetimes for timezone-aware columns; stored values are UTC."""
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _row(event):
    return {"id": str(event.id), "equipment_id": str(event.equipment_id),
        "source_work_order_id": str(event.source_work_order_id) if event.source_work_order_id else None,
        "started_at": event.started_at, "restored_at": event.restored_at,
        "status": "open" if event.restored_at is None else "closed",
        "category": event.category, "description": event.description,
        "created_at": event.created_at, "updated_at": event.updated_at}


@router.post("/equipment/{equipment_id}/downtime", status_code=201)
def start_downtime(equipment_id: uuid.UUID, payload: DowntimeCreate,
    user: User = Depends(require_knowledge_editor), db: Session = Depends(get_db)):
    equipment = db.scalar(select(Equipment).where(Equipment.id == equipment_id, Equipment.factory_id == user.factory_id))
    if equipment is None:
        raise HTTPException(status_code=404, detail="Equipment not found.")
    if payload.started_at.astimezone(timezone.utc) > datetime.now(timezone.utc):
        raise HTTPException(status_code=422, detail="started_at cannot be in the future.")
    event = DowntimeEvent(factory_id=user.factory_id, equipment_id=equipment_id,
        started_at=payload.started_at, category=payload.category.strip(),
        description=payload.description.strip() if payload.description else None,
        source_work_order_id=payload.source_work_order_id, created_by_user_id=user.id)
    db.add(event)
    try:
        db.flush()
        record_audit(db, factory_id=user.factory_id, actor_user_id=user.id,
            action="downtime.started", resource_type="downtime_event", resource_id=str(event.id),
            details={"equipment_id": str(equipment_id), "category": event.category})
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="This equipment already has an open downtime event.")
    db.refresh(event)
    return _row(event)


@router.get("/equipment/{equipment_id}/downtime")
def list_downtime(equipment_id: uuid.UUID, limit: int = Query(default=100, ge=1, le=500),
    user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if db.scalar(select(Equipment.id).where(Equipment.id == equipment_id, Equipment.factory_id == user.factory_id)) is None:
        raise HTTPException(status_code=404, detail="Equipment not found.")
    rows = db.scalars(select(DowntimeEvent).where(
        DowntimeEvent.factory_id == user.factory_id, DowntimeEvent.equipment_id == equipment_id
    ).order_by(DowntimeEvent.started_at.desc()).limit(limit)).all()
    return [_row(row) for row in rows]


@router.post("/downtime/{downtime_id}/restore")
def restore_downtime(downtime_id: uuid.UUID, payload: RestoreRequest,
    user: User = Depends(require_knowledge_editor), db: Session = Depends(get_db)):
    event = db.scalar(select(DowntimeEvent).where(
        DowntimeEvent.id == downtime_id, DowntimeEvent.factory_id == user.factory_id))
    if event is None:
        raise HTTPException(status_code=404, detail="Downtime event not found.")
    if event.restored_at is not None:
        raise HTTPException(status_code=409, detail="Downtime event is already closed.")
    if _as_utc(payload.restored_at) < _as_utc(event.started_at):
        raise HTTPException(status_code=422, detail="restored_at cannot be earlier than started_at.")
    if payload.restored_at.astimezone(timezone.utc) > datetime.now(timezone.utc):
        raise HTTPException(status_code=422, detail="restored_at cannot be in the future.")
    event.restored_at = payload.restored_at.astimezone(timezone.utc)
    record_audit(db, factory_id=user.factory_id, actor_user_id=user.id,
        action="downtime.restored", resource_type="downtime_event", resource_id=str(event.id),
        details={"equipment_id": str(event.equipment_id)})
    db.commit()
    db.refresh(event)
    return _row(event)
