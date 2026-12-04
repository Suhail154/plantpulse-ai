import logging
import time
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit import record_audit
from app.config import settings
from app.database import SessionLocal
from app.models import (
    Equipment, PreventiveMaintenancePlan, PreventiveMaintenanceRun,
    Sensor, SensorReading, User, WorkOrder, WorkOrderSLAPolicy,
)
from app.routers.notifications import create_notification

logger = logging.getLogger(__name__)
DEFAULT_SLA = {
    "critical": (15, 240, 30), "high": (60, 480, 60),
    "medium": (240, 1440, 240), "low": (480, 4320, 480),
}


def _utc(value):
    if value is None:
        return None
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _latest_runtime(db: Session, sensor_id):
    reading = db.scalar(select(SensorReading).where(
        SensorReading.sensor_id == sensor_id,
    ).order_by(SensorReading.recorded_at.desc()).limit(1))
    return float(reading.value) if reading is not None else None


def process_due_maintenance_plans(db: Session, now: datetime | None = None) -> int:
    now = _utc(now or datetime.now(timezone.utc))
    plans = db.scalars(select(PreventiveMaintenancePlan).where(
        PreventiveMaintenancePlan.is_active.is_(True),
    ).order_by(PreventiveMaintenancePlan.created_at).with_for_update(skip_locked=True)).all()
    created = 0
    for plan in plans:
        calendar_due = plan.next_due_at is not None and _utc(plan.next_due_at) <= now
        runtime_value = _latest_runtime(db, plan.runtime_sensor_id) if plan.runtime_sensor_id else None
        runtime_due = (
            runtime_value is not None and plan.next_due_runtime_hours is not None
            and runtime_value >= float(plan.next_due_runtime_hours)
        )
        if not calendar_due and not runtime_due:
            continue
        if runtime_due and calendar_due:
            trigger_type = "calendar_and_runtime"
        elif runtime_due:
            trigger_type = "runtime"
        else:
            trigger_type = "calendar"
        calendar_key = _utc(plan.next_due_at).isoformat() if calendar_due else "-"
        runtime_key = str(plan.next_due_runtime_hours) if runtime_due else "-"
        cycle_key = f"{trigger_type}:{calendar_key}:{runtime_key}"[:120]
        existing = db.scalar(select(PreventiveMaintenanceRun.id).where(
            PreventiveMaintenanceRun.plan_id == plan.id,
            PreventiveMaintenanceRun.cycle_key == cycle_key,
        ))
        if existing:
            continue
        equipment = db.scalar(select(Equipment).where(
            Equipment.id == plan.equipment_id, Equipment.factory_id == plan.factory_id))
        if equipment is None:
            plan.is_active = False
            db.commit()
            continue
        assignee = None
        if plan.assigned_to_user_id:
            assignee = db.scalar(select(User).where(
                User.id == plan.assigned_to_user_id,
                User.factory_id == plan.factory_id, User.is_active.is_(True)))
        policy = db.scalar(select(WorkOrderSLAPolicy).where(
            WorkOrderSLAPolicy.factory_id == plan.factory_id,
            WorkOrderSLAPolicy.priority == plan.priority))
        response_min, resolution_min, escalation_min = (
            (policy.response_minutes, policy.resolution_minutes, policy.escalation_minutes)
            if policy else DEFAULT_SLA[plan.priority]
        )
        due_at = plan.next_due_at if calendar_due else now
        order = WorkOrder(
            factory_id=plan.factory_id, equipment_id=plan.equipment_id,
            created_by_user_id=plan.created_by_user_id,
            assigned_to_user_id=assignee.id if assignee else None,
            title=f"Preventive maintenance: {plan.name}"[:200],
            description=plan.description, priority=plan.priority,
            status="assigned" if assignee else "open", due_at=due_at,
            sla_response_due_at=now + timedelta(minutes=response_min),
            sla_resolution_due_at=now + timedelta(minutes=resolution_min),
            sla_escalation_at=now + timedelta(minutes=escalation_min),
            preventive_plan_id=plan.id,
            maintenance_checklist=list(plan.checklist or []),
            maintenance_checklist_completed_items=[],
        )
        db.add(order)
        db.flush()
        run = PreventiveMaintenanceRun(
            factory_id=plan.factory_id, plan_id=plan.id, work_order_id=order.id,
            cycle_key=cycle_key, trigger_type=trigger_type,
            measured_runtime_hours=runtime_value if runtime_due else None,
        )
        db.add(run)
        if calendar_due and plan.interval_days:
            next_due = _utc(plan.next_due_at)
            while next_due <= now:
                next_due += timedelta(days=plan.interval_days)
            plan.next_due_at = next_due
        if runtime_due and plan.interval_runtime_hours:
            plan.next_due_runtime_hours = runtime_value + float(plan.interval_runtime_hours)
        plan.last_generated_at = now
        if assignee:
            create_notification(
                db, factory_id=plan.factory_id, recipient_user_id=assignee.id,
                event_type="preventive_maintenance.work_order_created",
                title="Preventive maintenance assigned",
                message=f"{order.title} has been assigned to you.",
                resource_type="work_order", resource_id=order.id,
            )
        record_audit(
            db, factory_id=plan.factory_id, actor_user_id=None,
            action="preventive_maintenance.work_order_generated",
            resource_type="work_order", resource_id=str(order.id),
            details={"plan_id": str(plan.id), "trigger_type": trigger_type,
                     "measured_runtime_hours": runtime_value if runtime_due else None},
        )
        db.commit()
        created += 1
    return created


def run_once() -> int:
    with SessionLocal() as db:
        return process_due_maintenance_plans(db)


def main():
    logging.basicConfig(level=logging.INFO)
    while True:
        try:
            created = run_once()
            if created:
                logger.info("Generated %s preventive maintenance work orders", created)
        except Exception:
            logger.exception("Preventive maintenance scheduler iteration failed")
        time.sleep(max(10.0, settings.preventive_worker_poll_seconds))


if __name__ == "__main__":
    main()
