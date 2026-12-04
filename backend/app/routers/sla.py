from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit import record_audit
from app.database import get_db
from app.models import User, WorkOrderSLAPolicy
from app.routers.auth import get_current_user, require_factory_admin

router = APIRouter(prefix="/work-orders/sla-policies", tags=["work-order SLA"])

DEFAULTS = {
    "critical": (15, 240, 30),
    "high": (60, 480, 60),
    "medium": (240, 1440, 240),
    "low": (480, 4320, 480),
}


class SLAPolicyUpdate(BaseModel):
    response_minutes: int = Field(gt=0, le=10080)
    resolution_minutes: int = Field(gt=0, le=43200)
    escalation_minutes: int = Field(default=60, gt=0, le=43200)


@router.get("")
def list_sla_policies(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(WorkOrderSLAPolicy).where(
        WorkOrderSLAPolicy.factory_id == user.factory_id
    )).all()
    configured = {row.priority: row for row in rows}
    return [{
        "priority": priority,
        "response_minutes": configured[priority].response_minutes if priority in configured else values[0],
        "resolution_minutes": configured[priority].resolution_minutes if priority in configured else values[1],
        "escalation_minutes": configured[priority].escalation_minutes if priority in configured else values[2],
        "is_custom": priority in configured,
    } for priority, values in DEFAULTS.items()]


@router.put("/{priority}")
def update_sla_policy(
    priority: str, payload: SLAPolicyUpdate,
    user: User = Depends(require_factory_admin), db: Session = Depends(get_db),
):
    if priority not in DEFAULTS:
        raise HTTPException(status_code=422, detail="Priority must be low, medium, high, or critical.")
    row = db.scalar(select(WorkOrderSLAPolicy).where(
        WorkOrderSLAPolicy.factory_id == user.factory_id,
        WorkOrderSLAPolicy.priority == priority,
    ).with_for_update())
    previous = None
    if row is None:
        row = WorkOrderSLAPolicy(
            factory_id=user.factory_id, priority=priority,
            response_minutes=payload.response_minutes,
            resolution_minutes=payload.resolution_minutes,
            escalation_minutes=payload.escalation_minutes,
        )
        db.add(row)
    else:
        previous = {"response_minutes": row.response_minutes, "resolution_minutes": row.resolution_minutes, "escalation_minutes": row.escalation_minutes}
        row.response_minutes = payload.response_minutes
        row.resolution_minutes = payload.resolution_minutes
        row.escalation_minutes = payload.escalation_minutes
    record_audit(db, factory_id=user.factory_id, actor_user_id=user.id,
        action="work_order.sla_policy_updated", resource_type="work_order_sla_policy",
        resource_id=str(row.id),
        details={"priority": priority, "previous": previous,
                 "response_minutes": payload.response_minutes,
                 "resolution_minutes": payload.resolution_minutes,
                 "escalation_minutes": payload.escalation_minutes})
    db.commit()
    return {"priority": priority, "response_minutes": row.response_minutes,
            "resolution_minutes": row.resolution_minutes,
            "escalation_minutes": row.escalation_minutes, "is_custom": True}
