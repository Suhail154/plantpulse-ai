from collections import defaultdict
from datetime import datetime, timedelta, timezone
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError

from app.anomaly_detection import detect_sequential_anomalies
from app.database import get_db
from app.audit import record_audit
from app.models import AnomalyEvent, Equipment, Sensor, SensorReading, User, WorkOrder, WorkOrderSLAPolicy
from app.routers.auth import get_current_user, require_knowledge_editor
from app.routers.notifications import create_notification

router = APIRouter(tags=["anomalies"])


@router.post("/equipment/{equipment_id}/anomalies/analyze")
def analyze_equipment(
    equipment_id: uuid.UUID,
    lookback_days: int = Query(default=30, ge=1, le=365),
    minimum_baseline_points: int = Query(default=20, ge=5, le=1000),
    baseline_window: int = Query(default=200, ge=20, le=2000),
    threshold: float = Query(default=3.5, gt=0, le=20),
    user: User = Depends(require_knowledge_editor),
    db: Session = Depends(get_db),
):
    """Run a causal rolling baseline; each reading is compared only with earlier data."""
    equipment = db.scalar(select(Equipment).where(Equipment.id == equipment_id, Equipment.factory_id == user.factory_id))
    if equipment is None:
        raise HTTPException(status_code=404, detail="Equipment not found.")
    if baseline_window < minimum_baseline_points:
        raise HTTPException(
            status_code=400,
            detail="baseline_window must be greater than or equal to minimum_baseline_points.",
        )

    start = datetime.now(timezone.utc) - timedelta(days=lookback_days)
    readings = db.scalars(
        select(SensorReading)
        .join(Sensor, SensorReading.sensor_id == Sensor.id)
        .where(Sensor.equipment_id == equipment_id, SensorReading.recorded_at >= start)
        .order_by(SensorReading.sensor_id, SensorReading.recorded_at, SensorReading.id)
        .limit(50000)
    ).all()

    by_sensor = defaultdict(list)
    for reading in readings:
        by_sensor[reading.sensor_id].append(reading)

    candidates = []
    sensors_examined = 0
    for sensor_id, sensor_readings in by_sensor.items():
        sensors_examined += 1
        points = [(reading, reading.value) for reading in sensor_readings]
        detections = detect_sequential_anomalies(
            points,
            minimum_baseline_points=minimum_baseline_points,
            baseline_window=baseline_window,
            threshold=threshold,
        )
        for reading, value, score, severity in detections:
            candidates.append({
                "id": uuid.uuid4(),
                "reading_id": reading.id,
                "sensor_id": sensor_id,
                "observed_value": value,
                "baseline_median": score.baseline_median,
                "baseline_scale": score.baseline_scale,
                "robust_z_score": score.robust_z_score,
                "threshold": threshold,
                "severity": severity,
                "status": "open",
            })

    created = 0
    if candidates:
        dialect = db.bind.dialect.name
        if dialect == "postgresql":
            statement = pg_insert(AnomalyEvent).values(candidates).on_conflict_do_nothing(
                index_elements=["reading_id"]
            )
        elif dialect == "sqlite":
            statement = sqlite_insert(AnomalyEvent).values(candidates).on_conflict_do_nothing(
                index_elements=["reading_id"]
            )
        else:
            raise HTTPException(status_code=500, detail="Anomaly detection is not supported by this database dialect.")
        result = db.execute(statement)
        created = result.rowcount or 0

    record_audit(db, factory_id=user.factory_id, actor_user_id=user.id, action="anomaly.analysis_run", resource_type="equipment", resource_id=str(equipment_id), details={"readings_examined": len(readings), "sensors_examined": sensors_examined, "new_anomalies": created, "lookback_days": lookback_days})
    db.commit()

    return {
        "equipment_id": str(equipment_id),
        "lookback_days": lookback_days,
        "readings_examined": len(readings),
        "sensors_examined": sensors_examined,
        "minimum_baseline_points": minimum_baseline_points,
        "baseline_window": baseline_window,
        "threshold": threshold,
        "new_anomalies": created,
        "note": "Statistical outliers for human review; not a failure diagnosis or remaining-useful-life estimate.",
    }


@router.get("/equipment/{equipment_id}/anomalies")
def list_equipment_anomalies(
    equipment_id: uuid.UUID,
    status: str | None = Query(default=None, pattern="^(open|acknowledged)$"),
    limit: int = Query(default=100, ge=1, le=1000),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if db.scalar(select(Equipment).where(Equipment.id == equipment_id, Equipment.factory_id == user.factory_id)) is None:
        raise HTTPException(status_code=404, detail="Equipment not found.")
    statement = (
        select(AnomalyEvent, Sensor.sensor_code, Sensor.measurement_type)
        .join(Sensor, AnomalyEvent.sensor_id == Sensor.id)
        .where(Sensor.equipment_id == equipment_id)
        .order_by(AnomalyEvent.detected_at.desc())
        .limit(limit)
    )
    if status:
        statement = statement.where(AnomalyEvent.status == status)
    rows = db.execute(statement).all()
    return [
        {
            "id": str(event.id),
            "reading_id": str(event.reading_id),
            "sensor_code": sensor_code,
            "measurement_type": measurement_type,
            "observed_value": event.observed_value,
            "baseline_median": event.baseline_median,
            "baseline_scale": event.baseline_scale,
            "robust_z_score": event.robust_z_score,
            "threshold": event.threshold,
            "severity": event.severity,
            "status": event.status,
            "detected_at": event.detected_at,
            "triage_status": event.triage_status,
            "triage_recommendation": event.triage_recommendation,
            "triage_priority": event.triage_priority,
            "work_order_id": (str(db.scalar(select(WorkOrder.id).where(WorkOrder.anomaly_event_id == event.id))) if db.scalar(select(WorkOrder.id).where(WorkOrder.anomaly_event_id == event.id)) else None),
        }
        for event, sensor_code, measurement_type in rows
    ]


@router.post("/anomalies/{anomaly_id}/acknowledge")
def acknowledge_anomaly(anomaly_id: uuid.UUID, user: User = Depends(require_knowledge_editor), db: Session = Depends(get_db)):
    event = db.scalar(select(AnomalyEvent).join(Sensor, AnomalyEvent.sensor_id == Sensor.id).join(Equipment, Sensor.equipment_id == Equipment.id).where(AnomalyEvent.id == anomaly_id, Equipment.factory_id == user.factory_id))
    if event is None:
        raise HTTPException(status_code=404, detail="Anomaly not found.")
    event.status = "acknowledged"
    record_audit(db, factory_id=user.factory_id, actor_user_id=user.id, action="anomaly.acknowledged", resource_type="anomaly", resource_id=str(event.id), details={"status": event.status})
    db.commit()
    return {"id": str(event.id), "status": event.status}


class AnomalyWorkOrderApproval(BaseModel):
    assigned_to_user_id: uuid.UUID | None = None
    due_at: datetime | None = None

    @model_validator(mode="after")
    def timezone_required(self):
        if self.due_at is not None and (self.due_at.tzinfo is None or self.due_at.utcoffset() is None):
            raise ValueError("due_at must include a timezone")
        return self


def _triage_priority(severity: str) -> str:
    return severity if severity in {"critical", "high", "medium", "low"} else "medium"


def _draft_recommendation(measurement_type: str, severity: str, observed: float, median: float, unit: str) -> str:
    measurement = measurement_type.replace("_", " ")
    return (
        f"A {severity} statistical deviation was detected in {measurement}: "
        f"{observed:g} {unit} versus a rolling baseline median of {median:g} {unit}. "
        "A qualified maintenance engineer should verify the sensor reading, operating load, "
        "recent process changes, and relevant OEM guidance before deciding on inspection or repair. "
        "This is a review prompt, not a confirmed failure diagnosis or an instruction to stop equipment."
    )


@router.post("/anomalies/{anomaly_id}/triage")
def draft_anomaly_triage(
    anomaly_id: uuid.UUID,
    user: User = Depends(require_knowledge_editor),
    db: Session = Depends(get_db),
):
    event = db.scalar(
        select(AnomalyEvent).join(Sensor, AnomalyEvent.sensor_id == Sensor.id)
        .join(Equipment, Sensor.equipment_id == Equipment.id)
        .where(AnomalyEvent.id == anomaly_id, Equipment.factory_id == user.factory_id)
        .with_for_update()
    )
    if event is None:
        raise HTTPException(status_code=404, detail="Anomaly not found.")
    existing_order = db.scalar(select(WorkOrder).where(
        WorkOrder.factory_id == user.factory_id, WorkOrder.anomaly_event_id == event.id
    ))
    if existing_order:
        return {"anomaly_id": str(event.id), "triage_status": "work_order_created",
                "recommendation": event.triage_recommendation, "priority": event.triage_priority,
                "work_order_id": str(existing_order.id)}
    if event.triage_status == "dismissed":
        raise HTTPException(status_code=409, detail="Dismissed anomaly triage cannot be reopened.")
    if event.triage_status == "not_reviewed":
        sensor = db.get(Sensor, event.sensor_id)
        event.triage_recommendation = _draft_recommendation(
            sensor.measurement_type, event.severity, event.observed_value,
            event.baseline_median, sensor.unit,
        )
        event.triage_priority = _triage_priority(event.severity)
        event.triage_status = "pending_review"
        event.triaged_by_user_id = user.id
        event.triaged_at = datetime.now(timezone.utc)
        record_audit(db, factory_id=user.factory_id, actor_user_id=user.id,
            action="anomaly.triage_drafted", resource_type="anomaly", resource_id=str(event.id),
            details={"severity": event.severity, "suggested_priority": event.triage_priority})
        db.commit()
        db.refresh(event)
    return {"anomaly_id": str(event.id), "triage_status": event.triage_status,
            "recommendation": event.triage_recommendation, "priority": event.triage_priority,
            "work_order_id": None}


@router.post("/anomalies/{anomaly_id}/create-work-order", status_code=201)
def approve_anomaly_work_order(
    anomaly_id: uuid.UUID,
    payload: AnomalyWorkOrderApproval = AnomalyWorkOrderApproval(),
    user: User = Depends(require_knowledge_editor),
    db: Session = Depends(get_db),
):
    event = db.scalar(
        select(AnomalyEvent).join(Sensor, AnomalyEvent.sensor_id == Sensor.id)
        .join(Equipment, Sensor.equipment_id == Equipment.id)
        .where(AnomalyEvent.id == anomaly_id, Equipment.factory_id == user.factory_id)
        .with_for_update()
    )
    if event is None:
        raise HTTPException(status_code=404, detail="Anomaly not found.")
    existing = db.scalar(select(WorkOrder).where(
        WorkOrder.factory_id == user.factory_id, WorkOrder.anomaly_event_id == event.id
    ))
    if existing:
        return {"work_order_id": str(existing.id), "anomaly_id": str(event.id),
                "status": existing.status, "created": False}
    if event.triage_status != "pending_review" or not event.triage_recommendation:
        raise HTTPException(status_code=409, detail="Draft and review the anomaly recommendation before approving a work order.")
    if payload.assigned_to_user_id is not None:
        assignee = db.scalar(select(User).where(
            User.id == payload.assigned_to_user_id, User.factory_id == user.factory_id,
            User.is_active.is_(True), User.role == "technician"
        ))
        if assignee is None:
            raise HTTPException(status_code=422, detail="Assignee must be an active technician in this factory.")
    sensor = db.get(Sensor, event.sensor_id)
    equipment = db.get(Equipment, sensor.equipment_id)
    priority = event.triage_priority or _triage_priority(event.severity)
    policy = db.scalar(select(WorkOrderSLAPolicy).where(
        WorkOrderSLAPolicy.factory_id == user.factory_id, WorkOrderSLAPolicy.priority == priority
    ))
    defaults = {"critical": (15, 240, 30), "high": (60, 480, 60),
                "medium": (240, 1440, 240), "low": (480, 4320, 480)}
    response_minutes, resolution_minutes, escalation_minutes = (
        (policy.response_minutes, policy.resolution_minutes, policy.escalation_minutes)
        if policy else defaults[priority]
    )
    now = datetime.now(timezone.utc)
    order = WorkOrder(
        factory_id=user.factory_id, equipment_id=equipment.id,
        created_by_user_id=user.id, assigned_to_user_id=payload.assigned_to_user_id,
        anomaly_event_id=event.id,
        title=f"Review {sensor.measurement_type.replace('_', ' ')} anomaly on {equipment.equipment_code}",
        description=event.triage_recommendation, priority=priority,
        status="assigned" if payload.assigned_to_user_id else "open",
        due_at=payload.due_at,
        sla_response_due_at=now + timedelta(minutes=response_minutes),
        sla_resolution_due_at=now + timedelta(minutes=resolution_minutes),
        sla_escalation_at=now + timedelta(minutes=escalation_minutes),
    )
    db.add(order)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        existing = db.scalar(select(WorkOrder).where(
            WorkOrder.factory_id == user.factory_id, WorkOrder.anomaly_event_id == event.id
        ))
        if existing:
            return {"work_order_id": str(existing.id), "anomaly_id": str(event.id),
                    "status": existing.status, "created": False}
        raise HTTPException(status_code=409, detail="A work order could not be created for this anomaly.")
    event.triage_status = "work_order_created"
    event.triaged_by_user_id = user.id
    event.triaged_at = now
    if order.assigned_to_user_id:
        create_notification(
            db, factory_id=user.factory_id, recipient_user_id=order.assigned_to_user_id,
            event_type="work_order.assigned", title="Anomaly review work order assigned",
            message=f"{order.title} has been assigned to you.",
            resource_type="work_order", resource_id=order.id,
        )
    record_audit(db, factory_id=user.factory_id, actor_user_id=user.id,
        action="anomaly.work_order_created", resource_type="anomaly", resource_id=str(event.id),
        details={"work_order_id": str(order.id), "priority": priority, "equipment_id": str(equipment.id)})
    db.commit()
    return {"work_order_id": str(order.id), "anomaly_id": str(event.id),
            "status": order.status, "created": True}


@router.post("/anomalies/{anomaly_id}/dismiss-triage")
def dismiss_anomaly_triage(
    anomaly_id: uuid.UUID,
    user: User = Depends(require_knowledge_editor),
    db: Session = Depends(get_db),
):
    event = db.scalar(
        select(AnomalyEvent).join(Sensor, AnomalyEvent.sensor_id == Sensor.id)
        .join(Equipment, Sensor.equipment_id == Equipment.id)
        .where(AnomalyEvent.id == anomaly_id, Equipment.factory_id == user.factory_id)
        .with_for_update()
    )
    if event is None:
        raise HTTPException(status_code=404, detail="Anomaly not found.")
    if event.triage_status == "work_order_created":
        raise HTTPException(status_code=409, detail="A work order already exists for this anomaly.")
    if event.triage_status == "dismissed":
        return {"anomaly_id": str(event.id), "triage_status": "dismissed"}
    event.triage_status = "dismissed"
    event.triaged_by_user_id = user.id
    event.triaged_at = datetime.now(timezone.utc)
    record_audit(db, factory_id=user.factory_id, actor_user_id=user.id,
        action="anomaly.triage_dismissed", resource_type="anomaly", resource_id=str(event.id),
        details={"severity": event.severity})
    db.commit()
    return {"anomaly_id": str(event.id), "triage_status": event.triage_status}
