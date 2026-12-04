from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import AnomalyEvent, DowntimeEvent, Equipment, Sensor, User, WorkOrder
from app.routers.auth import get_current_user

router = APIRouter(prefix="/analytics", tags=["analytics"])


def _window(start, end):
    if start.tzinfo is None or start.utcoffset() is None or end.tzinfo is None or end.utcoffset() is None:
        raise HTTPException(status_code=400, detail="start and end must include a timezone.")
    if start >= end:
        raise HTTPException(status_code=400, detail="start must be earlier than end.")
    if (end - start).days > 366:
        raise HTTPException(status_code=422, detail="Analytics window cannot exceed 366 days.")
    return start.astimezone(timezone.utc), end.astimezone(timezone.utc)


def _utc(value):
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _duration_hours(event, start, end):
    event_start = _utc(event.started_at)
    event_end = _utc(event.restored_at) if event.restored_at else end
    return max(0.0, (min(event_end, end) - max(event_start, start)).total_seconds() / 3600)


def _metrics(events, start, end):
    overlap = [_duration_hours(event, start, end) for event in events]
    closed = [event for event in events if event.restored_at is not None
        and start <= _utc(event.started_at) < end]
    mttr = (sum((_utc(event.restored_at) - event.started_at.astimezone(timezone.utc)).total_seconds() / 3600 for event in closed) / len(closed)) if closed else None
    ordered = sorted([event for event in events if event.restored_at is not None and start <= event.started_at.astimezone(timezone.utc) < end], key=lambda e: e.started_at)
    intervals = [(_utc(ordered[i + 1].started_at) - _utc(ordered[i].restored_at)).total_seconds() / 3600 for i in range(len(ordered) - 1) if ordered[i + 1].started_at.astimezone(timezone.utc) >= ordered[i].restored_at.astimezone(timezone.utc)]
    mtbf = sum(intervals) / len(intervals) if intervals else None
    return {"downtime_hours": round(sum(overlap), 2), "downtime_events": len([e for e in events if start <= e.started_at.astimezone(timezone.utc) < end]),
        "open_downtime_events": sum(e.restored_at is None for e in events),
        "mttr_hours": round(mttr, 2) if mttr is not None else None,
        "mtbf_hours": round(mtbf, 2) if mtbf is not None else None,
        "mtbf_status": "estimated_from_recorded_restoration_intervals" if mtbf is not None else "insufficient_closed_event_history"}


def _load_events(db, factory_id, start, end):
    # Include events that began before the window but overlap it.
    return db.scalars(select(DowntimeEvent).where(DowntimeEvent.factory_id == factory_id,
        DowntimeEvent.started_at < end,
        (DowntimeEvent.restored_at.is_(None)) | (DowntimeEvent.restored_at > start)).limit(10000)).all()


def _range(start, end):
    return _window(start or datetime.now(timezone.utc) - timedelta(days=30), end or datetime.now(timezone.utc))


@router.get("/overview")
def analytics_overview(start: datetime | None = None, end: datetime | None = None,
    user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    start, end = _range(start, end)
    events = _load_events(db, user.factory_id, start, end)
    work_orders = db.scalars(select(WorkOrder).where(WorkOrder.factory_id == user.factory_id,
        WorkOrder.created_at >= start, WorkOrder.created_at < end)).all()
    terminal = [order for order in work_orders if order.status in {"completed", "cancelled"}]
    completed = sum(order.status == "completed" for order in terminal)
    anomalies = db.scalar(select(AnomalyEvent.id).join(Sensor, AnomalyEvent.sensor_id == Sensor.id)
        .join(Equipment, Sensor.equipment_id == Equipment.id)
        .where(Equipment.factory_id == user.factory_id, AnomalyEvent.detected_at >= start,
            AnomalyEvent.detected_at < end).count()) if False else None
    anomaly_count = len(db.scalars(select(AnomalyEvent.id).join(Sensor, AnomalyEvent.sensor_id == Sensor.id)
        .join(Equipment, Sensor.equipment_id == Equipment.id)
        .where(Equipment.factory_id == user.factory_id, AnomalyEvent.detected_at >= start,
            AnomalyEvent.detected_at < end).limit(100000)).all())
    return {"factory_id": str(user.factory_id), "start": start, "end": end,
        **_metrics(events, start, end), "work_orders_created": len(work_orders),
        "work_orders_completed": completed, "work_order_completion_rate": round(completed / len(terminal), 4) if terminal else None,
        "work_order_completion_rate_denominator": "completed plus cancelled work orders created in the selected window",
        "anomaly_events": anomaly_count,
        "note": "Anomaly events are statistical outliers, not confirmed failures. MTBF is only an estimate from recorded closed downtime events; missing event history makes it unavailable."}


@router.get("/equipment")
def analytics_equipment(start: datetime | None = None, end: datetime | None = None,
    user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    start, end = _range(start, end)
    equipment_rows = db.scalars(select(Equipment).where(Equipment.factory_id == user.factory_id).order_by(Equipment.equipment_code)).all()
    events = _load_events(db, user.factory_id, start, end)
    result = []
    for equipment in equipment_rows:
        own = [event for event in events if event.equipment_id == equipment.id]
        result.append({"equipment_id": str(equipment.id), "equipment_code": equipment.equipment_code,
            "name": equipment.name, **_metrics(own, start, end)})
    return {"start": start, "end": end, "equipment": result}


@router.get("/failures")
def analytics_failures(start: datetime | None = None, end: datetime | None = None,
    user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    start, end = _range(start, end)
    rows = db.execute(select(Equipment.equipment_code, Equipment.name, Sensor.sensor_code,
        AnomalyEvent.severity).join(Sensor, Sensor.equipment_id == Equipment.id)
        .join(AnomalyEvent, AnomalyEvent.sensor_id == Sensor.id)
        .where(Equipment.factory_id == user.factory_id, AnomalyEvent.detected_at >= start,
            AnomalyEvent.detected_at < end)).all()
    grouped = {}
    for code, name, sensor_code, severity in rows:
        key = (code, name, sensor_code, severity)
        grouped[key] = grouped.get(key, 0) + 1
    return {"start": start, "end": end, "items": [
        {"equipment_code": code, "equipment_name": name, "sensor_code": sensor, "severity": severity, "anomaly_count": count}
        for (code, name, sensor, severity), count in sorted(grouped.items())],
        "note": "Counts are anomaly detections, not confirmed equipment failures."}
