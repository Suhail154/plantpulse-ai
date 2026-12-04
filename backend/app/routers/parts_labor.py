import uuid
from datetime import datetime, timezone
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.audit import record_audit
from app.database import get_db
from app.models import Factory, PartInventory, User, WorkOrder, WorkOrderLaborEntry, WorkOrderPartUsage, WorkOrderPartReservation
from app.inventory import notify_if_reorder_crossed, reserved_quantity
from app.routers.auth import get_current_user, require_knowledge_editor

router = APIRouter(tags=["parts and labor"])


class PartCreate(BaseModel):
    part_number: str = Field(min_length=1, max_length=80)
    name: str = Field(min_length=2, max_length=160)
    description: str | None = Field(default=None, max_length=1000)
    unit: str = Field(default="each", min_length=1, max_length=24)
    quantity_on_hand: Decimal = Field(default=Decimal("0"), ge=0, max_digits=14, decimal_places=3)
    unit_cost: Decimal = Field(default=Decimal("0"), ge=0, max_digits=12, decimal_places=2)
    reorder_level: Decimal = Field(default=Decimal("0"), ge=0, max_digits=14, decimal_places=3)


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
    reservation_id: uuid.UUID | None = None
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
        "reorder_level": float(part.reorder_level),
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
        reorder_level=payload.reorder_level,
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
    result = []
    for part in parts:
        row = _part_row(part)
        reserved = reserved_quantity(db, user.factory_id, part.id)
        available = Decimal(part.quantity_on_hand) - reserved
        row.update({"reserved_quantity": float(reserved), "available_quantity": float(available),
                    "below_reorder_point": Decimal(part.reorder_level) > 0 and available <= Decimal(part.reorder_level)})
        result.append(row)
    return result


@router.get("/parts/reorder-alerts")
def list_reorder_alerts(
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(get_current_user), db: Session = Depends(get_db),
):
    reserved_expr = select(func.coalesce(func.sum(
        WorkOrderPartReservation.quantity_reserved - WorkOrderPartReservation.quantity_consumed
    ), 0)).where(
        WorkOrderPartReservation.factory_id == user.factory_id,
        WorkOrderPartReservation.part_id == PartInventory.id,
        WorkOrderPartReservation.status == "active",
    ).scalar_subquery()
    parts = db.scalars(select(PartInventory).where(
        PartInventory.factory_id == user.factory_id,
        PartInventory.reorder_level > 0,
        PartInventory.quantity_on_hand - reserved_expr <= PartInventory.reorder_level,
    ).order_by(PartInventory.name).limit(limit).offset(offset)).all()
    alerts = []
    for part in parts:
        reserved = reserved_quantity(db, user.factory_id, part.id)
        available = Decimal(part.quantity_on_hand) - reserved
        alerts.append({
            "part_id": str(part.id), "part_number": part.part_number,
            "name": part.name, "unit": part.unit,
            "quantity_on_hand": float(part.quantity_on_hand),
            "reserved_quantity": float(reserved), "available_quantity": float(available),
            "reorder_level": float(part.reorder_level),
            "shortfall": float(max(Decimal("0"), Decimal(part.reorder_level) - available)),
        })
    return {"items": alerts, "count": len(alerts),
            "note": "Available quantity excludes active work-order reservations. These are reorder-point alerts, not automatically generated purchase orders."}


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
    previous_available = Decimal(part.quantity_on_hand) - reserved_quantity(db, user.factory_id, part.id)
    updated = Decimal(part.quantity_on_hand) + payload.quantity_delta
    if updated < 0:
        raise HTTPException(status_code=409, detail="Adjustment would make inventory negative.")
    if updated < reserved_quantity(db, user.factory_id, part.id):
        raise HTTPException(status_code=409, detail="Adjustment cannot reduce stock below already reserved quantities.")
    part.quantity_on_hand = updated
    current_available = updated - reserved_quantity(db, user.factory_id, part.id)
    notify_if_reorder_crossed(db, part=part, previous_available=previous_available, current_available=current_available)
    record_audit(db, factory_id=user.factory_id, actor_user_id=user.id,
        action="part.stock_adjusted", resource_type="part", resource_id=str(part.id),
        details={"quantity_delta": str(payload.quantity_delta), "reason": payload.reason})
    db.commit()
    db.refresh(part)
    return _part_row(part)


class PartReservationCreate(BaseModel):
    part_id: uuid.UUID
    quantity: Decimal = Field(gt=0, max_digits=14, decimal_places=3)


@router.post("/work-orders/{work_order_id}/reservations", status_code=201)
def reserve_work_order_part(
    work_order_id: uuid.UUID, payload: PartReservationCreate,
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
    previous_available = Decimal(part.quantity_on_hand) - reserved_quantity(db, user.factory_id, part.id)
    if previous_available < payload.quantity:
        raise HTTPException(status_code=409, detail="Insufficient unreserved stock to create this reservation.")
    reservation = WorkOrderPartReservation(
        factory_id=user.factory_id, work_order_id=order.id, part_id=part.id,
        quantity_reserved=payload.quantity, quantity_consumed=Decimal("0"),
        status="active", created_by_user_id=user.id,
    )
    db.add(reservation)
    db.flush()
    current_available = previous_available - payload.quantity
    notify_if_reorder_crossed(db, part=part, previous_available=previous_available, current_available=current_available)
    record_audit(db, factory_id=user.factory_id, actor_user_id=user.id,
        action="work_order.part_reserved", resource_type="work_order_part_reservation",
        resource_id=str(reservation.id),
        details={"work_order_id": str(order.id), "part_number": part.part_number,
                 "quantity": str(payload.quantity)})
    db.commit()
    return {"id": str(reservation.id), "work_order_id": str(order.id),
            "part_id": str(part.id), "part_number": part.part_number,
            "quantity_reserved": float(reservation.quantity_reserved),
            "quantity_consumed": 0.0, "quantity_remaining": float(reservation.quantity_reserved),
            "status": reservation.status}


@router.get("/work-orders/{work_order_id}/reservations")
def list_work_order_reservations(
    work_order_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db),
):
    order = _order_for_factory(db, work_order_id, user.factory_id)
    rows = db.execute(select(WorkOrderPartReservation, PartInventory).join(
        PartInventory, PartInventory.id == WorkOrderPartReservation.part_id
    ).where(
        WorkOrderPartReservation.factory_id == user.factory_id,
        WorkOrderPartReservation.work_order_id == order.id,
    ).order_by(WorkOrderPartReservation.created_at)).all()
    return [{
        "id": str(reservation.id), "part_id": str(part.id), "part_number": part.part_number,
        "part_name": part.name, "quantity_reserved": float(reservation.quantity_reserved),
        "quantity_consumed": float(reservation.quantity_consumed),
        "quantity_remaining": float(Decimal(reservation.quantity_reserved) - Decimal(reservation.quantity_consumed)),
        "status": reservation.status, "created_at": reservation.created_at,
    } for reservation, part in rows]


@router.post("/reservations/{reservation_id}/release")
def release_part_reservation(
    reservation_id: uuid.UUID, user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    reservation = db.scalar(select(WorkOrderPartReservation).where(
        WorkOrderPartReservation.id == reservation_id,
        WorkOrderPartReservation.factory_id == user.factory_id,
    ).with_for_update())
    if reservation is None:
        raise HTTPException(status_code=404, detail="Reservation not found.")
    order = _order_for_factory(db, reservation.work_order_id, user.factory_id)
    _can_record_for_order(user, order)
    if reservation.status != "active":
        raise HTTPException(status_code=409, detail="Only active reservations can be released.")
    reservation.status = "released"
    record_audit(db, factory_id=user.factory_id, actor_user_id=user.id,
        action="work_order.part_reservation_released", resource_type="work_order_part_reservation",
        resource_id=str(reservation.id), details={"work_order_id": str(order.id)})
    db.commit()
    return {"id": str(reservation.id), "status": reservation.status}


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
    current_reserved = reserved_quantity(db, user.factory_id, part.id)
    reservation = None
    if payload.reservation_id:
        reservation = db.scalar(select(WorkOrderPartReservation).where(
            WorkOrderPartReservation.id == payload.reservation_id,
            WorkOrderPartReservation.factory_id == user.factory_id,
            WorkOrderPartReservation.work_order_id == order.id,
            WorkOrderPartReservation.part_id == part.id,
            WorkOrderPartReservation.status == "active",
        ).with_for_update())
        if reservation is None:
            raise HTTPException(status_code=404, detail="Active reservation not found for this work order and part.")
        reservation_remaining = Decimal(reservation.quantity_reserved) - Decimal(reservation.quantity_consumed)
        if quantity > reservation_remaining:
            raise HTTPException(status_code=409, detail="Consumption exceeds the remaining reserved quantity.")
        reservation.quantity_consumed = Decimal(reservation.quantity_consumed) + quantity
        if reservation.quantity_consumed == reservation.quantity_reserved:
            reservation.status = "fulfilled"
    else:
        available = Decimal(part.quantity_on_hand) - current_reserved
        if available < quantity:
            raise HTTPException(status_code=409, detail="Insufficient unreserved part inventory.")
    previous_available = Decimal(part.quantity_on_hand) - current_reserved
    if Decimal(part.quantity_on_hand) < quantity:
        raise HTTPException(status_code=409, detail="Insufficient physical part inventory.")
    part.quantity_on_hand = Decimal(part.quantity_on_hand) - quantity
    remaining_reserved = reserved_quantity(db, user.factory_id, part.id)
    current_available = Decimal(part.quantity_on_hand) - remaining_reserved
    notify_if_reorder_crossed(db, part=part, previous_available=previous_available, current_available=current_available)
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
        "work_order_id": str(order.id), "currency": db.get(Factory, user.factory_id).currency_code,
        "parts_cost": round(float(part_total), 2), "labor_cost": round(float(labor_total), 2),
        "total_cost": round(float(part_total + labor_total), 2),
        "parts_lines": len(part_rows), "labor_entries": len(labor_rows),
        "note": "Costs use the unit-cost and hourly-rate snapshots recorded when each entry was created. Currency is not converted; configure a consistent factory currency before comparing costs.",
    }
