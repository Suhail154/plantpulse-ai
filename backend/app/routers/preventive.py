import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit import record_audit
from app.database import get_db
from app.models import Equipment, PreventiveMaintenancePlan, PreventiveMaintenanceRun, Sensor, User, WorkOrder
from app.routers.auth import get_current_user, require_knowledge_editor

router = APIRouter(tags=["preventive maintenance"])
PRIORITIES = {"low", "medium", "high", "critical"}


class MaintenancePlanCreate(BaseModel):
    equipment_id: uuid.UUID
    name: str = Field(min_length=3, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    priority: str = "medium"
    assigned_to_user_id: uuid.UUID | None = None
    interval_days: int | None = Field(default=None, gt=0, le=3650)
    interval_runtime_hours: float | None = Field(default=None, gt=0, le=10000000)
    runtime_sensor_id: uuid.UUID | None = None
    next_due_at: datetime | None = None
    next_due_runtime_hours: float | None = Field(default=None, ge=0, le=100000000)
    checklist: list[str] = Field(default_factory=list, max_length=50)

    @model_validator(mode="after")
    def validate_schedule(self):
        if self.priority not in PRIORITIES:
            raise ValueError("priority must be low, medium, high, or critical")
        if self.interval_days is None and self.interval_runtime_hours is None:
            raise ValueError("At least one calendar or runtime interval is required.")
        if self.interval_days is not None and self.next_due_at is None:
            raise ValueError("next_due_at is required for calendar schedules.")
        if self.interval_runtime_hours is not None and self.runtime_sensor_id is None:
            raise ValueError("runtime_sensor_id is required for runtime schedules.")
        if self.interval_runtime_hours is None and self.runtime_sensor_id is not None:
            raise ValueError("runtime_sensor_id requires interval_runtime_hours.")
        if self.interval_runtime_hours is not None and self.next_due_runtime_hours is None:
            raise ValueError("next_due_runtime_hours is required for runtime schedules.")
        if self.next_due_at is not None and (self.next_due_at.tzinfo is None or self.next_due_at.utcoffset() is None):
            raise ValueError("next_due_at must include a timezone.")
        if any(not item.strip() or len(item) > 300 for item in self.checklist):
            raise ValueError("Checklist items must be non-empty and at most 300 characters.")
        return self


class MaintenancePlanUpdate(BaseModel):
    is_active: bool | None = None
    assigned_to_user_id: uuid.UUID | None = None
    next_due_at: datetime | None = None
    next_due_runtime_hours: float | None = Field(default=None, ge=0, le=100000000)


class ChecklistCompletion(BaseModel):
    completed_items: list[str] = Field(default_factory=list, max_length=50)
    notes: str | None = Field(default=None, max_length=1000)


def _plan_row(plan):
    return {
        "id": str(plan.id), "equipment_id": str(plan.equipment_id), "name": plan.name,
        "description": plan.description, "priority": plan.priority,
        "assigned_to_user_id": str(plan.assigned_to_user_id) if plan.assigned_to_user_id else None,
        "interval_days": plan.interval_days, "interval_runtime_hours": plan.interval_runtime_hours, "runtime_sensor_id": str(plan.runtime_sensor_id) if plan.runtime_sensor_id else None,
        "next_due_at": plan.next_due_at, "next_due_runtime_hours": plan.next_due_runtime_hours,
        "checklist": plan.checklist, "is_active": plan.is_active,
        "last_generated_at": plan.last_generated_at, "created_at": plan.created_at,
    }


def _get_plan(db, plan_id, factory_id):
    plan = db.scalar(select(PreventiveMaintenancePlan).where(
        PreventiveMaintenancePlan.id == plan_id,
        PreventiveMaintenancePlan.factory_id == factory_id,
    ))
    if plan is None:
        raise HTTPException(status_code=404, detail="Preventive maintenance plan not found.")
    return plan


@router.post("/maintenance-plans", status_code=201)
def create_maintenance_plan(payload: MaintenancePlanCreate,
    user: User = Depends(require_knowledge_editor), db: Session = Depends(get_db)):
    equipment = db.scalar(select(Equipment).where(
        Equipment.id == payload.equipment_id, Equipment.factory_id == user.factory_id
    ))
    if equipment is None:
        raise HTTPException(status_code=404, detail="Equipment not found.")
    if payload.interval_runtime_hours is not None:
        runtime_sensor = db.scalar(select(Sensor).where(
            Sensor.id == payload.runtime_sensor_id, Sensor.equipment_id == equipment.id))
        if runtime_sensor is None or runtime_sensor.measurement_type.lower() not in {"runtime_hours", "operating_hours", "run_hours"} or runtime_sensor.unit.lower() not in {"h", "hr", "hrs", "hour", "hours"}:
            raise HTTPException(status_code=422, detail="Runtime sensor must belong to this equipment and measure operating hours.")
    if payload.assigned_to_user_id:
        assignee = db.scalar(select(User).where(
            User.id == payload.assigned_to_user_id, User.factory_id == user.factory_id,
            User.is_active.is_(True),
        ))
        if assignee is None:
            raise HTTPException(status_code=422, detail="Assignee must be active and belong to this factory.")
    plan = PreventiveMaintenancePlan(
        factory_id=user.factory_id, equipment_id=equipment.id, created_by_user_id=user.id,
        assigned_to_user_id=payload.assigned_to_user_id, name=payload.name.strip(),
        description=payload.description.strip() if payload.description else None,
        priority=payload.priority, interval_days=payload.interval_days,
        interval_runtime_hours=payload.interval_runtime_hours, runtime_sensor_id=payload.runtime_sensor_id, next_due_at=payload.next_due_at,
        next_due_runtime_hours=payload.next_due_runtime_hours,
        checklist=[item.strip() for item in payload.checklist],
    )
    db.add(plan)
    db.flush()
    record_audit(db, factory_id=user.factory_id, actor_user_id=user.id,
        action="maintenance_plan.created", resource_type="maintenance_plan",
        resource_id=str(plan.id), details={"equipment_id": str(equipment.id), "priority": plan.priority})
    db.commit()
    db.refresh(plan)
    return _plan_row(plan)


@router.get("/maintenance-plans")
def list_maintenance_plans(
    equipment_id: uuid.UUID | None = None, active_only: bool = False,
    limit: int = Query(default=100, ge=1, le=500), offset: int = Query(default=0, ge=0),
    user: User = Depends(get_current_user), db: Session = Depends(get_db),
):
    statement = select(PreventiveMaintenancePlan).where(
        PreventiveMaintenancePlan.factory_id == user.factory_id)
    if equipment_id:
        statement = statement.where(PreventiveMaintenancePlan.equipment_id == equipment_id)
    if active_only:
        statement = statement.where(PreventiveMaintenancePlan.is_active.is_(True))
    plans = db.scalars(statement.order_by(PreventiveMaintenancePlan.next_due_at.asc().nullslast())
                       .limit(limit).offset(offset)).all()
    return [_plan_row(plan) for plan in plans]


@router.get("/maintenance-plans/{plan_id}")
def get_maintenance_plan(plan_id: uuid.UUID, user: User = Depends(get_current_user),
                          db: Session = Depends(get_db)):
    return _plan_row(_get_plan(db, plan_id, user.factory_id))


@router.patch("/maintenance-plans/{plan_id}")
def update_maintenance_plan(plan_id: uuid.UUID, payload: MaintenancePlanUpdate,
    user: User = Depends(require_knowledge_editor), db: Session = Depends(get_db)):
    plan = _get_plan(db, plan_id, user.factory_id)
    changes = payload.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(status_code=400, detail="At least one field must be supplied.")
    if "assigned_to_user_id" in changes and changes["assigned_to_user_id"] is not None:
        assignee = db.scalar(select(User).where(
            User.id == changes["assigned_to_user_id"], User.factory_id == user.factory_id,
            User.is_active.is_(True)))
        if assignee is None:
            raise HTTPException(status_code=422, detail="Assignee must be active and belong to this factory.")
    if changes.get("next_due_at") is not None and (
        changes["next_due_at"].tzinfo is None or changes["next_due_at"].utcoffset() is None
    ):
        raise HTTPException(status_code=422, detail="next_due_at must include a timezone.")
    for field, value in changes.items():
        setattr(plan, field, value)
    record_audit(db, factory_id=user.factory_id, actor_user_id=user.id,
        action="maintenance_plan.updated", resource_type="maintenance_plan",
        resource_id=str(plan.id), details={"fields": sorted(changes)})
    db.commit()
    db.refresh(plan)
    return _plan_row(plan)


@router.get("/maintenance-plans/{plan_id}/runs")
def list_maintenance_runs(plan_id: uuid.UUID, limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0), user: User = Depends(get_current_user),
    db: Session = Depends(get_db)):
    _get_plan(db, plan_id, user.factory_id)
    rows = db.scalars(select(PreventiveMaintenanceRun).where(
        PreventiveMaintenanceRun.plan_id == plan_id,
        PreventiveMaintenanceRun.factory_id == user.factory_id,
    ).order_by(PreventiveMaintenanceRun.created_at.desc()).limit(limit).offset(offset)).all()
    return [{"id": str(row.id), "work_order_id": str(row.work_order_id),
             "cycle_key": row.cycle_key, "trigger_type": row.trigger_type,
             "measured_runtime_hours": row.measured_runtime_hours, "created_at": row.created_at}
            for row in rows]


@router.put("/work-orders/{work_order_id}/maintenance-checklist")
def complete_maintenance_checklist(work_order_id: uuid.UUID, payload: ChecklistCompletion,
    user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    order = db.scalar(select(WorkOrder).where(
        WorkOrder.id == work_order_id, WorkOrder.factory_id == user.factory_id))
    if order is None:
        raise HTTPException(status_code=404, detail="Work order not found.")
    if user.role not in {"factory_admin", "maintenance_engineer"} and not (
        user.role == "technician" and order.assigned_to_user_id == user.id
    ):
        raise HTTPException(status_code=403, detail="You cannot update this maintenance checklist.")
    expected = set(order.maintenance_checklist or [])
    supplied = set(payload.completed_items)
    if len(supplied) != len(payload.completed_items) or not supplied.issubset(expected):
        raise HTTPException(status_code=422, detail="Completed items must be unique items from the work-order checklist.")
    order.maintenance_checklist_completed_items = sorted(supplied)
    order.maintenance_checklist_notes = payload.notes.strip() if payload.notes else None
    record_audit(db, factory_id=user.factory_id, actor_user_id=user.id,
        action="maintenance_checklist.updated", resource_type="work_order",
        resource_id=str(order.id), details={"completed_count": len(supplied), "total_count": len(expected)})
    db.commit()
    return {"work_order_id": str(order.id), "completed_items": sorted(supplied),
            "remaining_items": sorted(expected - supplied), "notes_recorded": bool(order.maintenance_checklist_notes), "notes": order.maintenance_checklist_notes}
