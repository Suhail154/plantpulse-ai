from collections import defaultdict
from datetime import datetime, timedelta, timezone
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from app.anomaly_detection import detect_sequential_anomalies
from app.database import get_db
from app.audit import record_audit
from app.models import AnomalyEvent, Equipment, Sensor, SensorReading, User
from app.routers.auth import get_current_user, require_knowledge_editor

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
