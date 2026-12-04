import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit import record_audit
from app.database import get_db
from app.models import Equipment, User, WorkOrder, WorkOrderPartReservation, WorkOrderSLAPolicy
from app.routers.auth import get_current_user, require_knowledge_editor
from app.routers.notifications import create_notification

router = APIRouter(tags=["work orders"])

PRIORITIES = {"low", "medium", "high", "critical"}
STATUSES = {"open", "assigned", "in_progress", "on_hold", "completed", "cancelled"}
TRANSITIONS = {
    "open": {"assigned", "cancelled"},
    "assigned": {"in_progress", "on_hold", "cancelled"},
    "in_progress": {"on_hold", "completed", "cancelled"},
    "on_hold": {"in_progress", "cancelled"},
    "completed": set(),
    "cancelled": set(),
}


class WorkOrderCreate(BaseModel):
    equipment_id: uuid.UUID
    title: str = Field(min_length=3, max_length=200)
    description: str | None = Field(default=None, max_length=4000)
    priority: str = "medium"
    assigned_to_user_id: uuid.UUID | None = None
    due_at: datetime | None = None

    @model_validator(mode="after")
    def validate_fields(self):
        if self.priority not in PRIORITIES:
            raise ValueError("priority must be low, medium, high, or critical")
        if self.due_at is not None and (self.due_at.tzinfo is None or self.due_at.utcoffset() is None):
            raise ValueError("due_at must include a timezone")
        return self


class WorkOrderUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str | None = Field(default=None, min_length=3, max_length=200)
    description: str | None = Field(default=None, max_length=4000)
    priority: str | None = None
    assigned_to_user_id: uuid.UUID | None = None
    due_at: datetime | None = None
    status: str | None = None

    @model_validator(mode="after")
    def validate_fields(self):
        if self.priority is not None and self.priority not in PRIORITIES:
            raise ValueError("priority must be low, medium, high, or critical")
        if self.status is not None and self.status not in STATUSES:
            raise ValueError("invalid work order status")
        if self.due_at is not None and (self.due_at.tzinfo is None or self.due_at.utcoffset() is None):
            raise ValueError("due_at must include a timezone")
        return self


def _response(order: WorkOrder) -> dict:
    return {
        "id": str(order.id),
        "factory_id": str(order.factory_id),
        "equipment_id": str(order.equipment_id),
        "created_by_user_id": str(order.created_by_user_id) if order.created_by_user_id else None,
        "assigned_to_user_id": str(order.assigned_to_user_id) if order.assigned_to_user_id else None,
        "title": order.title,
        "description": order.description,
        "priority": order.priority,
        "status": order.status,
        "due_at": order.due_at,
        "sla_response_due_at": order.sla_response_due_at,
        "sla_resolution_due_at": order.sla_resolution_due_at,
        "sla_escalation_at": order.sla_escalation_at,
        "preventive_plan_id": str(order.preventive_plan_id) if order.preventive_plan_id else None,
        "anomaly_event_id": str(order.anomaly_event_id) if order.anomaly_event_id else None,
        "maintenance_checklist": order.maintenance_checklist or [],
        "maintenance_checklist_completed_items": order.maintenance_checklist_completed_items or [],
        "maintenance_checklist_notes": order.maintenance_checklist_notes,
        "first_response_at": order.first_response_at,
        "response_sla_status": ("met" if order.first_response_at and order.sla_response_due_at and order.first_response_at <= order.sla_response_due_at else "breached" if order.first_response_at and order.sla_response_due_at else "pending"),
        "resolution_sla_status": ("met" if order.completed_at and order.sla_resolution_due_at and order.completed_at <= order.sla_resolution_due_at else "breached" if order.completed_at and order.sla_resolution_due_at else "pending"),
        "started_at": order.started_at,
        "completed_at": order.completed_at,
        "created_at": order.created_at,
        "updated_at": order.updated_at,
    }


def _validate_assignee(db: Session, factory_id, user_id):
    if user_id is None:
        return
    assignee = db.scalar(select(User).where(
        User.id == user_id, User.factory_id == factory_id, User.is_active.is_(True)
    ))
    if assignee is None:
        raise HTTPException(status_code=422, detail="Assignee must be an active user in this factory.")


@router.post("/work-orders", status_code=201)
def create_work_order(
    payload: WorkOrderCreate,
    user: User = Depends(require_knowledge_editor),
    db: Session = Depends(get_db),
):
    equipment = db.scalar(select(Equipment).where(
        Equipment.id == payload.equipment_id, Equipment.factory_id == user.factory_id
    ))
    if equipment is None:
        raise HTTPException(status_code=404, detail="Equipment not found.")
    _validate_assignee(db, user.factory_id, payload.assigned_to_user_id)
    policy = db.scalar(select(WorkOrderSLAPolicy).where(
        WorkOrderSLAPolicy.factory_id == user.factory_id,
        WorkOrderSLAPolicy.priority == payload.priority,
    ))
    defaults = {"critical": (15, 240, 30), "high": (60, 480, 60), "medium": (240, 1440, 240), "low": (480, 4320, 480)}
    response_minutes, resolution_minutes, escalation_minutes = (
        (policy.response_minutes, policy.resolution_minutes, policy.escalation_minutes)
        if policy else defaults[payload.priority]
    )
    created_time = datetime.now(timezone.utc)
    order = WorkOrder(
        factory_id=user.factory_id,
        equipment_id=equipment.id,
        created_by_user_id=user.id,
        assigned_to_user_id=payload.assigned_to_user_id,
        title=payload.title.strip(),
        description=payload.description.strip() if payload.description else None,
        priority=payload.priority,
        status="assigned" if payload.assigned_to_user_id else "open",
        due_at=payload.due_at,
        sla_response_due_at=created_time + timedelta(minutes=response_minutes),
        sla_resolution_due_at=created_time + timedelta(minutes=resolution_minutes),
        sla_escalation_at=created_time + timedelta(minutes=escalation_minutes),
    )
    db.add(order)
    db.flush()
    if order.assigned_to_user_id:
        create_notification(
            db, factory_id=user.factory_id, recipient_user_id=order.assigned_to_user_id,
            event_type="work_order.assigned", title="Work order assigned",
            message=f"{order.title} has been assigned to you.",
            resource_type="work_order", resource_id=order.id,
        )
    record_audit(db, factory_id=user.factory_id, actor_user_id=user.id,
        action="work_order.created", resource_type="work_order", resource_id=str(order.id),
        details={"equipment_id": str(equipment.id), "priority": order.priority, "status": order.status})
    db.commit()
    db.refresh(order)
    return _response(order)


@router.get("/work-orders")
def list_work_orders(
    status: str | None = Query(default=None),
    priority: str | None = Query(default=None),
    equipment_id: uuid.UUID | None = None,
    assigned_to_user_id: uuid.UUID | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if status is not None and status not in STATUSES:
        raise HTTPException(status_code=422, detail="Invalid status filter.")
    if priority is not None and priority not in PRIORITIES:
        raise HTTPException(status_code=422, detail="Invalid priority filter.")
    statement = select(WorkOrder).where(WorkOrder.factory_id == user.factory_id)
    if status:
        statement = statement.where(WorkOrder.status == status)
    if priority:
        statement = statement.where(WorkOrder.priority == priority)
    if equipment_id:
        statement = statement.where(WorkOrder.equipment_id == equipment_id)
    if assigned_to_user_id:
        statement = statement.where(WorkOrder.assigned_to_user_id == assigned_to_user_id)
    rows = db.scalars(statement.order_by(WorkOrder.created_at.desc()).limit(limit).offset(offset)).all()
    return [_response(order) for order in rows]


@router.get("/work-orders/{work_order_id}")
def get_work_order(
    work_order_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    order = db.scalar(select(WorkOrder).where(
        WorkOrder.id == work_order_id, WorkOrder.factory_id == user.factory_id
    ))
    if order is None:
        raise HTTPException(status_code=404, detail="Work order not found.")
    return _response(order)


@router.patch("/work-orders/{work_order_id}")
def update_work_order(
    work_order_id: uuid.UUID,
    payload: WorkOrderUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    order = db.scalar(select(WorkOrder).where(
        WorkOrder.id == work_order_id, WorkOrder.factory_id == user.factory_id
    ))
    if order is None:
        raise HTTPException(status_code=404, detail="Work order not found.")
    changes = payload.model_dump(exclude_unset=True)
    previous_assignee = order.assigned_to_user_id
    previous_status = order.status
    if not changes:
        raise HTTPException(status_code=400, detail="At least one field must be supplied.")

    if user.role == "technician":
        if order.assigned_to_user_id != user.id:
            raise HTTPException(status_code=403, detail="Technicians can update only work orders assigned to them.")
        if set(changes) != {"status"} or changes["status"] not in {"in_progress", "on_hold", "completed"}:
            raise HTTPException(status_code=403, detail="Technicians can only update the status of their assigned work orders.")
    elif user.role not in {"factory_admin", "maintenance_engineer"}:
        raise HTTPException(status_code=403, detail="Maintenance role required.")

    if "assigned_to_user_id" in changes:
        _validate_assignee(db, user.factory_id, changes["assigned_to_user_id"])
    if "status" in changes:
        next_status = changes["status"]
        if next_status not in TRANSITIONS[order.status]:
            raise HTTPException(status_code=409, detail=f"Invalid status transition: {order.status} -> {next_status}.")
        if next_status == "assigned" and not (changes.get("assigned_to_user_id", order.assigned_to_user_id)):
            raise HTTPException(status_code=422, detail="An assignee is required before setting status to assigned.")
        order.status = next_status
        if next_status == "in_progress" and order.started_at is None:
            order.started_at = datetime.now(timezone.utc)
            if order.first_response_at is None:
                order.first_response_at = order.started_at
        if next_status == "completed":
            order.completed_at = datetime.now(timezone.utc)
    elif "assigned_to_user_id" in changes and changes["assigned_to_user_id"] is not None and order.status == "open":
        order.status = "assigned"

    for field in ("title", "description", "priority", "assigned_to_user_id", "due_at"):
        if field in changes:
            value = changes[field]
            if field == "title":
                value = value.strip()
                if not value:
                    raise HTTPException(status_code=422, detail="title cannot be empty.")
            if field == "description" and value is not None:
                value = value.strip() or None
            setattr(order, field, value)
    if "assigned_to_user_id" in changes and changes["assigned_to_user_id"] is None and order.status == "assigned":
        order.status = "open"

    if order.status in {"completed", "cancelled"} and order.status != previous_status:
        active_reservations = db.scalars(select(WorkOrderPartReservation).where(
            WorkOrderPartReservation.factory_id == user.factory_id,
            WorkOrderPartReservation.work_order_id == order.id,
            WorkOrderPartReservation.status == "active",
        ).with_for_update()).all()
        for reservation in active_reservations:
            reservation.status = "released"
        if active_reservations:
            record_audit(db, factory_id=user.factory_id, actor_user_id=user.id,
                action="work_order.part_reservations_auto_released",
                resource_type="work_order", resource_id=str(order.id),
                details={"reservation_count": len(active_reservations), "terminal_status": order.status})

    if order.assigned_to_user_id and order.assigned_to_user_id != previous_assignee:
        create_notification(
            db, factory_id=user.factory_id, recipient_user_id=order.assigned_to_user_id,
            event_type="work_order.assigned", title="Work order assigned",
            message=f"{order.title} has been assigned to you.",
            resource_type="work_order", resource_id=order.id,
        )
    if order.status != previous_status:
        for recipient_id in {order.created_by_user_id, order.assigned_to_user_id} - {None}:
            create_notification(
                db, factory_id=user.factory_id, recipient_user_id=recipient_id,
                event_type=f"work_order.{order.status}",
                title=f"Work order {order.status.replace('_', ' ')}",
                message=f"{order.title} is now {order.status.replace('_', ' ')}.",
                resource_type="work_order", resource_id=order.id,
            )
    record_audit(db, factory_id=user.factory_id, actor_user_id=user.id,
        action="work_order.updated", resource_type="work_order", resource_id=str(order.id),
        details={"changed_fields": sorted(changes.keys()), "status": order.status})
    db.commit()
    db.refresh(order)
    return _response(order)
