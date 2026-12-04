import uuid
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit import record_audit
from app.database import get_db
from app.models import PartInventory, PurchaseOrder, PurchaseOrderLine, Supplier, User
from app.routers.auth import get_current_user, require_knowledge_editor

router = APIRouter(tags=["purchasing"])
PO_STATUSES = {"draft", "ordered", "partially_received", "received", "cancelled"}


class SupplierCreate(BaseModel):
    name: str = Field(min_length=2, max_length=180)
    contact_name: str | None = Field(default=None, max_length=160)
    email: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=40)


class PurchaseOrderLineCreate(BaseModel):
    part_id: uuid.UUID
    quantity_ordered: Decimal = Field(gt=0, max_digits=14, decimal_places=3)
    unit_cost: Decimal = Field(ge=0, max_digits=12, decimal_places=2)


class PurchaseOrderCreate(BaseModel):
    supplier_id: uuid.UUID
    expected_at: datetime | None = None
    notes: str | None = Field(default=None, max_length=2000)
    lines: list[PurchaseOrderLineCreate] = Field(min_length=1, max_length=200)

    @model_validator(mode="after")
    def validate_order(self):
        if self.expected_at is not None and (
            self.expected_at.tzinfo is None or self.expected_at.utcoffset() is None
        ):
            raise ValueError("expected_at must include a timezone")
        part_ids = [line.part_id for line in self.lines]
        if len(part_ids) != len(set(part_ids)):
            raise ValueError("A part can appear only once in a purchase order")
        return self


class ReceiptLine(BaseModel):
    line_id: uuid.UUID
    quantity_received: Decimal = Field(gt=0, max_digits=14, decimal_places=3)


class PurchaseReceipt(BaseModel):
    lines: list[ReceiptLine] = Field(min_length=1, max_length=200)

    @model_validator(mode="after")
    def unique_lines(self):
        ids = [line.line_id for line in self.lines]
        if len(ids) != len(set(ids)):
            raise ValueError("A purchase order line can appear only once per receipt")
        return self


def _supplier_row(supplier):
    return {
        "id": str(supplier.id), "name": supplier.name, "contact_name": supplier.contact_name,
        "email": supplier.email, "phone": supplier.phone, "is_active": supplier.is_active,
        "created_at": supplier.created_at,
    }


def _order_row(db, order):
    lines = db.scalars(select(PurchaseOrderLine).where(
        PurchaseOrderLine.factory_id == order.factory_id,
        PurchaseOrderLine.purchase_order_id == order.id,
    ).order_by(PurchaseOrderLine.id)).all()
    return {
        "id": str(order.id), "supplier_id": str(order.supplier_id),
        "status": order.status, "expected_at": order.expected_at, "notes": order.notes,
        "created_at": order.created_at, "updated_at": order.updated_at,
        "lines": [{
            "id": str(line.id), "part_id": str(line.part_id),
            "quantity_ordered": float(line.quantity_ordered),
            "quantity_received": float(line.quantity_received),
            "quantity_remaining": float(Decimal(line.quantity_ordered) - Decimal(line.quantity_received)),
            "unit_cost": float(line.unit_cost),
            "line_total": round(float(Decimal(line.quantity_ordered) * Decimal(line.unit_cost)), 2),
        } for line in lines],
    }


@router.post("/suppliers", status_code=201)
def create_supplier(
    payload: SupplierCreate, user: User = Depends(require_knowledge_editor),
    db: Session = Depends(get_db),
):
    supplier = Supplier(
        factory_id=user.factory_id, name=payload.name.strip(),
        contact_name=payload.contact_name.strip() if payload.contact_name else None,
        email=payload.email.strip().lower() if payload.email else None,
        phone=payload.phone.strip() if payload.phone else None,
    )
    if not supplier.name:
        raise HTTPException(status_code=422, detail="Supplier name cannot be blank.")
    db.add(supplier)
    try:
        db.flush()
        record_audit(db, factory_id=user.factory_id, actor_user_id=user.id,
            action="supplier.created", resource_type="supplier", resource_id=str(supplier.id),
            details={"name": supplier.name})
        db.commit()
    except Exception as exc:
        db.rollback()
        if "uq_suppliers_factory_name" in str(exc) or "UNIQUE constraint failed" in str(exc):
            raise HTTPException(status_code=409, detail="A supplier with this name already exists in this factory.")
        raise
    db.refresh(supplier)
    return _supplier_row(supplier)


@router.get("/suppliers")
def list_suppliers(
    user: User = Depends(get_current_user), db: Session = Depends(get_db),
):
    rows = db.scalars(select(Supplier).where(
        Supplier.factory_id == user.factory_id
    ).order_by(Supplier.name)).all()
    return [_supplier_row(row) for row in rows]


@router.post("/purchase-orders", status_code=201)
def create_purchase_order(
    payload: PurchaseOrderCreate, user: User = Depends(require_knowledge_editor),
    db: Session = Depends(get_db),
):
    supplier = db.scalar(select(Supplier).where(
        Supplier.id == payload.supplier_id,
        Supplier.factory_id == user.factory_id,
        Supplier.is_active.is_(True),
    ))
    if supplier is None:
        raise HTTPException(status_code=404, detail="Active supplier not found.")
    part_ids = [line.part_id for line in payload.lines]
    parts = db.scalars(select(PartInventory).where(
        PartInventory.factory_id == user.factory_id,
        PartInventory.id.in_(part_ids),
    )).all()
    if len(parts) != len(set(part_ids)):
        raise HTTPException(status_code=404, detail="One or more parts were not found in this factory.")
    order = PurchaseOrder(
        factory_id=user.factory_id, supplier_id=supplier.id, created_by_user_id=user.id,
        status="draft", expected_at=payload.expected_at,
        notes=payload.notes.strip() if payload.notes else None,
    )
    db.add(order)
    db.flush()
    for line in payload.lines:
        db.add(PurchaseOrderLine(
            factory_id=user.factory_id, purchase_order_id=order.id, part_id=line.part_id,
            quantity_ordered=line.quantity_ordered, quantity_received=Decimal("0"),
            unit_cost=line.unit_cost,
        ))
    record_audit(db, factory_id=user.factory_id, actor_user_id=user.id,
        action="purchase_order.created", resource_type="purchase_order", resource_id=str(order.id),
        details={"supplier_id": str(supplier.id), "line_count": len(payload.lines)})
    db.commit()
    db.refresh(order)
    return _order_row(db, order)


@router.get("/purchase-orders")
def list_purchase_orders(
    status: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(get_current_user), db: Session = Depends(get_db),
):
    if status is not None and status not in PO_STATUSES:
        raise HTTPException(status_code=422, detail="Invalid purchase-order status.")
    statement = select(PurchaseOrder).where(PurchaseOrder.factory_id == user.factory_id)
    if status:
        statement = statement.where(PurchaseOrder.status == status)
    orders = db.scalars(statement.order_by(PurchaseOrder.created_at.desc()).limit(limit).offset(offset)).all()
    return [_order_row(db, order) for order in orders]


@router.get("/purchase-orders/{purchase_order_id}")
def get_purchase_order(
    purchase_order_id: uuid.UUID, user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    order = db.scalar(select(PurchaseOrder).where(
        PurchaseOrder.id == purchase_order_id, PurchaseOrder.factory_id == user.factory_id
    ))
    if order is None:
        raise HTTPException(status_code=404, detail="Purchase order not found.")
    return _order_row(db, order)


@router.post("/purchase-orders/{purchase_order_id}/place")
def place_purchase_order(
    purchase_order_id: uuid.UUID, user: User = Depends(require_knowledge_editor),
    db: Session = Depends(get_db),
):
    order = db.scalar(select(PurchaseOrder).where(
        PurchaseOrder.id == purchase_order_id, PurchaseOrder.factory_id == user.factory_id
    ).with_for_update())
    if order is None:
        raise HTTPException(status_code=404, detail="Purchase order not found.")
    if order.status != "draft":
        raise HTTPException(status_code=409, detail="Only draft purchase orders can be placed.")
    order.status = "ordered"
    record_audit(db, factory_id=user.factory_id, actor_user_id=user.id,
        action="purchase_order.placed", resource_type="purchase_order", resource_id=str(order.id))
    db.commit()
    db.refresh(order)
    return _order_row(db, order)


@router.post("/purchase-orders/{purchase_order_id}/receive")
def receive_purchase_order(
    purchase_order_id: uuid.UUID, payload: PurchaseReceipt,
    user: User = Depends(require_knowledge_editor), db: Session = Depends(get_db),
):
    order = db.scalar(select(PurchaseOrder).where(
        PurchaseOrder.id == purchase_order_id, PurchaseOrder.factory_id == user.factory_id
    ).with_for_update())
    if order is None:
        raise HTTPException(status_code=404, detail="Purchase order not found.")
    if order.status not in {"ordered", "partially_received"}:
        raise HTTPException(status_code=409, detail="Only placed, not-yet-complete purchase orders can be received.")

    all_lines = db.scalars(select(PurchaseOrderLine).where(
        PurchaseOrderLine.factory_id == user.factory_id,
        PurchaseOrderLine.purchase_order_id == order.id,
    ).with_for_update()).all()
    by_id = {line.id: line for line in all_lines}
    received_details = []
    for receipt in payload.lines:
        line = by_id.get(receipt.line_id)
        if line is None:
            raise HTTPException(status_code=404, detail="Purchase-order line not found.")
        remaining = Decimal(line.quantity_ordered) - Decimal(line.quantity_received)
        if receipt.quantity_received > remaining:
            raise HTTPException(status_code=409, detail="Receipt quantity exceeds the outstanding quantity.")
        part = db.scalar(select(PartInventory).where(
            PartInventory.id == line.part_id, PartInventory.factory_id == user.factory_id
        ).with_for_update())
        if part is None:
            raise HTTPException(status_code=409, detail="The linked inventory part is no longer available.")

        old_qty = Decimal(part.quantity_on_hand)
        incoming_qty = receipt.quantity_received
        old_value = old_qty * Decimal(part.unit_cost)
        incoming_value = incoming_qty * Decimal(line.unit_cost)
        new_qty = old_qty + incoming_qty
        weighted_cost = ((old_value + incoming_value) / new_qty).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        part.quantity_on_hand = new_qty
        part.unit_cost = weighted_cost
        line.quantity_received = Decimal(line.quantity_received) + incoming_qty
        received_details.append({
            "line_id": str(line.id), "part_id": str(part.id),
            "quantity_received": str(incoming_qty), "new_stock": str(new_qty),
            "weighted_unit_cost": str(weighted_cost),
        })

    if all(Decimal(line.quantity_received) == Decimal(line.quantity_ordered) for line in all_lines):
        order.status = "received"
    else:
        order.status = "partially_received"
    record_audit(db, factory_id=user.factory_id, actor_user_id=user.id,
        action="purchase_order.received", resource_type="purchase_order", resource_id=str(order.id),
        details={"receipts": received_details, "status": order.status})
    db.commit()
    db.refresh(order)
    return _order_row(db, order)


@router.post("/purchase-orders/{purchase_order_id}/cancel")
def cancel_purchase_order(
    purchase_order_id: uuid.UUID, user: User = Depends(require_knowledge_editor),
    db: Session = Depends(get_db),
):
    order = db.scalar(select(PurchaseOrder).where(
        PurchaseOrder.id == purchase_order_id, PurchaseOrder.factory_id == user.factory_id
    ).with_for_update())
    if order is None:
        raise HTTPException(status_code=404, detail="Purchase order not found.")
    if order.status not in {"draft", "ordered", "partially_received"}:
        raise HTTPException(status_code=409, detail="This purchase order cannot be cancelled.")
    order.status = "cancelled"
    record_audit(db, factory_id=user.factory_id, actor_user_id=user.id,
        action="purchase_order.cancelled", resource_type="purchase_order", resource_id=str(order.id))
    db.commit()
    db.refresh(order)
    return _order_row(db, order)
