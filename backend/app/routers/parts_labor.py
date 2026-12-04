import uuid
from datetime import datetime, timezone
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.audit import record_audit
from app.database import get_db
from app.models import PartInventory, User, WorkOrder, WorkOrderLaborEntry, WorkOrderPartUsage
from app.routers.auth import get_current_user, require_knowledge_editor

router = APIRouter(tags=["parts and labor"])


class PartCreate(BaseModel):
    part_number: str = Field(min_length=1, max_length=80)
    name: str = Field(min_length=2, max_length=160)
    description: str | None = Field(default=None, max_length=1000)
    unit: str = Field(default="each", min_length=1, max_length=24)
    quantity_on_hand: Decimal = Field(default=Decimal("0"), ge=0, max_digits=14, decimal_places=3)
    unit_cost: Decimal = Field(default=Decimal("0"), ge=0, max_digits=12, decimal_places=2)


class StockAdjustment(BaseModel):
    quantity_delta: Decimal
    reason: str = Field(min_length=3, max_length=500)

    @model_validator(mode="after")
    def validate_delta(self):
        if self.quantity_delta == 0 or self.quantity_delta.as_tuple().exponent < -3:
            raise ValueError("quantity_delta must be non-zero and use at most 3 decimal places")
        return self


class PartUsageCreate(BaseModel):
    part_id: uuid.UUID
    quantity: Decimal = Field(gt=0, max_digits=14, decimal_places=3)
    notes: str | None = Field(default=None, max_length=1000)


class LaborEntryCreate(BaseModel):
    technician_user_id: uuid.UUID | None = None
    hours: Decimal = Field(gt=0, max_digits=8, decimal_places=2)
    hourly_rate: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    notes: str | None = Field(default=None, max_length=1000)
    performed_at: datetime | None = None

    @model_validator(mode="after")
    def validate_time(self):
        if self.performed_at is not None and (
            self.performed_at.tzinfo is None or self.performed_at.utcoffset() is None
        ):
            raise ValueError("performed_at must include a timezone")
        return self


def _part_row(part):
    return {
        "id": str(part.id), "part_number": part.part_number, "name": part.name,
        "description": part.description, "unit": part.unit,
        "quantity_on_hand": float(part.quantity_on_hand), "unit_cost": float(part.unit_cost),
        "created_at": part.created_at, "updated_at": part.updated_at,
    }


def _order_for_factory(db, work_order_id, factory_id):
    order = db.scalar(select(WorkOrder).where(
        WorkOrder.id == work_order_id, WorkOrder.factory_id == factory_id
    ))
    if order is None:
        raise HTTPException(status_code=404, detail="Work order not found.")
    return order


def _can_record_for_order(user, order):
    if user.role in {"factory_admin", "maintenance_engineer"}:
        return
    if user.role == "technician" and order.assigned_to_user_id == user.id:
        return
    raise HTTPException(status_code=403, detail="You cannot record costs for this work order.")


def _ensure_order_active(order):
    if order.status in {"completed", "cancelled"}:
        raise HTTPException(status_code=409, detail="Costs cannot be added to a completed or cancelled work order.")


@router.post("/parts", status_code=201)
def create_part(payload: PartCreate, user: User = Depends(require_knowledge_editor), db: Session = Depends(get_db)):
    part = PartInventory(
        factory_id=user.factory_id, part_number=payload.part_number.strip().upper(),
        name=payload.name.strip(), description=payload.description.strip() if payload.description else None,
        unit=payload.unit.strip(), quantity_on_hand=payload.quantity_on_hand, unit_cost=payload.unit_cost,
    )
    if not part.part_number or not part.name or not part.unit:
        raise HTTPException(status_code=422, detail="Part number, name, and unit cannot be blank.")
    db.add(part)
    try:
        db.flush()
        record_audit(db, factory_id=user.factory_id, actor_user_id=user.id,
            action="part.created", resource_type="part", resource_id=str(part.id),
            details={"part_number": part.part_number, "initial_quantity": str(part.quantity_on_hand)})
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="A part with this number already exists in this factory.")
    db.refresh(part)
    return _part_row(part)


@router.get("/parts")
def list_parts(
    search: str | None = Query(default=None, max_length=160),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(get_current_user), db: Session = Depends(get_db),
):
    statement = select(PartInventory).where(PartInventory.factory_id == user.factory_id)
    if search:
        term = f"%{search.strip()}%"
        statement = statement.where((PartInventory.name.ilike(term)) | (PartInventory.part_number.ilike(term)))
    parts = db.scalars(statement.order_by(PartInventory.name).limit(limit).offset(offset)).all()
    return [_part_row(part) for part in parts]


@router.post("/parts/{part_id}/adjustments")
def adjust_stock(
    part_id: uuid.UUID, payload: StockAdjustment,
    user: User = Depends(require_knowledge_editor), db: Session = Depends(get_db),
):
    part = db.scalar(select(PartInventory).where(
        PartInventory.id == part_id, PartInventory.factory_id == user.factory_id
    ).with_for_update())
    if part is None:
        raise HTTPException(status_code=404, detail="Part not found.")
    updated = Decimal(part.quantity_on_hand) + payload.quantity_delta
    if updated < 0:
        raise HTTPException(status_code=409, detail="Adjustment would make inventory negative.")
    part.quantity_on_hand = updated
    record_audit(db, factory_id=user.factory_id, actor_user_id=user.id,
        action="part.stock_adjusted", resource_type="part", resource_id=str(part.id),
        details={"quantity_delta": str(payload.quantity_delta), "reason": payload.reason})
    db.commit()
    db.refresh(part)
    return _part_row(part)


@router.post("/work-orders/{work_order_id}/parts", status_code=201)
def record_part_usage(
    work_order_id: uuid.UUID, payload: PartUsageCreate,
    user: User = Depends(get_current_user), db: Session = Depends(get_db),
):
    order = _order_for_factory(db, work_order_id, user.factory_id)
    _can_record_for_order(user, order)
    _ensure_order_active(order)
    part = db.scalar(select(PartInventory).where(
        PartInventory.id == payload.part_id, PartInventory.factory_id == user.factory_id
    ).with_for_update())
    if part is None:
        raise HTTPException(status_code=404, detail="Part not found.")
    quantity = payload.quantity
    if Decimal(part.quantity_on_hand) < quantity:
        raise HTTPException(status_code=409, detail="Insufficient part inventory.")
    part.quantity_on_hand = Decimal(part.quantity_on_hand) - quantity
    usage = WorkOrderPartUsage(
        factory_id=user.factory_id, work_order_id=order.id, part_id=part.id,
        quantity=quantity, unit_cost_snapshot=part.unit_cost,
        notes=payload.notes.strip() if payload.notes else None, recorded_by_user_id=user.id,
    )
    db.add(usage)
    db.flush()
    record_audit(db, factory_id=user.factory_id, actor_user_id=user.id,
        action="work_order.part_used", resource_type="work_order_part_usage", resource_id=str(usage.id),
        details={"work_order_id": str(order.id), "part_number": part.part_number,
                 "quantity": str(quantity), "unit_cost_snapshot": str(part.unit_cost)})
    db.commit()
    return {
        "id": str(usage.id), "work_order_id": str(order.id), "part_id": str(part.id),
        "part_number": part.part_number, "part_name": part.name, "quantity": float(quantity),
        "unit": part.unit, "unit_cost": float(usage.unit_cost_snapshot),
        "line_cost": round(float(quantity * Decimal(usage.unit_cost_snapshot)), 2),
        "notes": usage.notes, "created_at": usage.created_at,
    }


@router.get("/work-orders/{work_order_id}/parts")
def list_part_usage(
    work_order_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db),
):
    order = _order_for_factory(db, work_order_id, user.factory_id)
    rows = db.execute(
        select(WorkOrderPartUsage, PartInventory)
        .join(PartInventory, PartInventory.id == WorkOrderPartUsage.part_id)
        .where(WorkOrderPartUsage.factory_id == user.factory_id,
               WorkOrderPartUsage.work_order_id == order.id)
        .order_by(WorkOrderPartUsage.created_at)
    ).all()
    return [{
        "id": str(usage.id), "part_id": str(part.id), "part_number": part.part_number,
        "part_name": part.name, "quantity": float(usage.quantity), "unit": part.unit,
        "unit_cost": float(usage.unit_cost_snapshot),
        "line_cost": round(float(Decimal(usage.quantity) * Decimal(usage.unit_cost_snapshot)), 2),
        "notes": usage.notes, "created_at": usage.created_at,
    } for usage, part in rows]


@router.post("/work-orders/{work_order_id}/labor", status_code=201)
def record_labor(
    work_order_id: uuid.UUID, payload: LaborEntryCreate,
    user: User = Depends(get_current_user), db: Session = Depends(get_db),
):
    order = _order_for_factory(db, work_order_id, user.factory_id)
    _can_record_for_order(user, order)
    _ensure_order_active(order)
    technician_id = payload.technician_user_id or user.id
    if user.role == "technician" and technician_id != user.id:
        raise HTTPException(status_code=403, detail="Technicians can record only their own labor.")
    technician = db.scalar(select(User).where(
        User.id == technician_id, User.factory_id == user.factory_id, User.is_active.is_(True)
    ))
    if technician is None or technician.role != "technician":
        raise HTTPException(status_code=422, detail="Labor must be assigned to an active technician in this factory.")
    performed_at = payload.performed_at or datetime.now(timezone.utc)
    entry = WorkOrderLaborEntry(
        factory_id=user.factory_id, work_order_id=order.id, technician_user_id=technician_id,
        hours=payload.hours, hourly_rate=payload.hourly_rate,
        notes=payload.notes.strip() if payload.notes else None,
        recorded_by_user_id=user.id, performed_at=performed_at,
    )
    db.add(entry)
    db.flush()
    record_audit(db, factory_id=user.factory_id, actor_user_id=user.id,
        action="work_order.labor_recorded", resource_type="work_order_labor_entry", resource_id=str(entry.id),
        details={"work_order_id": str(order.id), "technician_user_id": str(technician_id),
                 "hours": str(payload.hours), "hourly_rate": str(payload.hourly_rate)})
    db.commit()
    return {
        "id": str(entry.id), "work_order_id": str(order.id),
        "technician_user_id": str(technician_id), "technician_name": technician.full_name,
        "hours": float(entry.hours), "hourly_rate": float(entry.hourly_rate),
        "line_cost": round(float(payload.hours * payload.hourly_rate), 2),
        "notes": entry.notes, "performed_at": entry.performed_at,
    }


@router.get("/work-orders/{work_order_id}/labor")
def list_labor(
    work_order_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db),
):
    order = _order_for_factory(db, work_order_id, user.factory_id)
    rows = db.execute(
        select(WorkOrderLaborEntry, User)
        .join(User, User.id == WorkOrderLaborEntry.technician_user_id)
        .where(WorkOrderLaborEntry.factory_id == user.factory_id,
               WorkOrderLaborEntry.work_order_id == order.id)
        .order_by(WorkOrderLaborEntry.performed_at)
    ).all()
    return [{
        "id": str(entry.id), "technician_user_id": str(technician.id),
        "technician_name": technician.full_name, "hours": float(entry.hours),
        "hourly_rate": float(entry.hourly_rate),
        "line_cost": round(float(Decimal(entry.hours) * Decimal(entry.hourly_rate)), 2),
        "notes": entry.notes, "performed_at": entry.performed_at,
    } for entry, technician in rows]


@router.get("/work-orders/{work_order_id}/costs")
def work_order_costs(
    work_order_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db),
):
    order = _order_for_factory(db, work_order_id, user.factory_id)
    part_rows = db.scalars(select(WorkOrderPartUsage).where(
        WorkOrderPartUsage.factory_id == user.factory_id,
        WorkOrderPartUsage.work_order_id == order.id,
    )).all()
    labor_rows = db.scalars(select(WorkOrderLaborEntry).where(
        WorkOrderLaborEntry.factory_id == user.factory_id,
        WorkOrderLaborEntry.work_order_id == order.id,
    )).all()
    part_total = sum((Decimal(row.quantity) * Decimal(row.unit_cost_snapshot) for row in part_rows), Decimal("0"))
    labor_total = sum((Decimal(row.hours) * Decimal(row.hourly_rate) for row in labor_rows), Decimal("0"))
    return {
        "work_order_id": str(order.id), "currency": None,
        "parts_cost": round(float(part_total), 2), "labor_cost": round(float(labor_total), 2),
        "total_cost": round(float(part_total + labor_total), 2),
        "parts_lines": len(part_rows), "labor_entries": len(labor_rows),
        "note": "Costs use the unit-cost and hourly-rate snapshots recorded when each entry was created. Currency is not converted; configure a consistent factory currency before comparing costs.",
    }
