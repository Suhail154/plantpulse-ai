from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import AnomalyEvent, DowntimeEvent, Equipment, GatewayStatus, PreventiveMaintenancePlan, Sensor, SensorReading, User, WorkOrder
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
    closed = [
        event for event in events
        if event.restored_at is not None and start <= _utc(event.started_at) < end
    ]
    mttr_values = [
        (_utc(event.restored_at) - _utc(event.started_at)).total_seconds() / 3600
        for event in closed
    ]
    mttr = sum(mttr_values) / len(mttr_values) if mttr_values else None
    ordered = sorted(closed, key=lambda event: _utc(event.started_at))
    intervals = [
        (_utc(ordered[i + 1].started_at) - _utc(ordered[i].restored_at)).total_seconds() / 3600
        for i in range(len(ordered) - 1)
        if _utc(ordered[i + 1].started_at) >= _utc(ordered[i].restored_at)
    ]
    mtbf = sum(intervals) / len(intervals) if intervals else None
    return {
        "downtime_hours": round(sum(overlap), 2),
        "downtime_events": sum(start <= _utc(event.started_at) < end for event in events),
        "open_downtime_events": sum(event.restored_at is None for event in events),
        "mttr_hours": round(mttr, 2) if mttr is not None else None,
        "mtbf_hours": round(mtbf, 2) if mtbf is not None else None,
        "mtbf_status": "estimated_from_recorded_restoration_intervals" if mtbf is not None else "insufficient_closed_event_history",
    }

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


@router.get("/equipment-health")
def equipment_health(stale_after_seconds: int = Query(default=300, ge=30, le=86400), user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Operational condition summary; deliberately not a predictive health score."""
    now = datetime.now(timezone.utc)
    equipment_rows = db.scalars(
        select(Equipment).where(Equipment.factory_id == user.factory_id)
        .order_by(Equipment.equipment_code)
    ).all()
    if not equipment_rows:
        return {"generated_at": now, "items": [], "summary": {
            "total": 0, "attention": 0, "monitoring": 0, "no_telemetry": 0, "normal": 0,
            "open_anomalies": 0, "open_downtime": 0, "open_work_orders": 0,
            "overdue_work_orders": 0, "preventive_due": 0, "stale_sensors": 0},
            "gateways": [], "stale_after_seconds": stale_after_seconds}

    equipment_ids = [item.id for item in equipment_rows]
    ranked_readings = (
        select(
            SensorReading.sensor_id.label("sensor_id"),
            SensorReading.value.label("value"),
            SensorReading.recorded_at.label("recorded_at"),
            SensorReading.source.label("source"),
            func.row_number().over(
                partition_by=SensorReading.sensor_id,
                order_by=(SensorReading.recorded_at.desc(), SensorReading.id.desc()),
            ).label("row_num"),
        )
        .subquery()
    )
    latest_readings = db.execute(
        select(Sensor.equipment_id, Sensor.id, Sensor.sensor_code, Sensor.measurement_type,
               Sensor.unit, ranked_readings.c.value, ranked_readings.c.recorded_at,
               ranked_readings.c.source)
        .join(ranked_readings, ranked_readings.c.sensor_id == Sensor.id)
        .where(Sensor.equipment_id.in_(equipment_ids), ranked_readings.c.row_num == 1)
    ).all()
    latest_by_sensor = {row.id: row for row in latest_readings}

    anomaly_rows = db.execute(
        select(Sensor.equipment_id, AnomalyEvent.severity, func.count(AnomalyEvent.id))
        .join(Sensor, Sensor.id == AnomalyEvent.sensor_id)
        .where(Sensor.equipment_id.in_(equipment_ids), AnomalyEvent.status == "open")
        .group_by(Sensor.equipment_id, AnomalyEvent.severity)
    ).all()
    anomalies_by_equipment = {}
    for equipment_id, severity, count in anomaly_rows:
        anomalies_by_equipment.setdefault(equipment_id, {"total": 0, "critical": 0, "high": 0, "medium": 0, "low": 0})
        anomalies_by_equipment[equipment_id]["total"] += count
        if severity in anomalies_by_equipment[equipment_id]:
            anomalies_by_equipment[equipment_id][severity] += count

    downtime_rows = db.execute(
        select(DowntimeEvent.equipment_id, func.count(DowntimeEvent.id))
        .where(DowntimeEvent.factory_id == user.factory_id,
               DowntimeEvent.equipment_id.in_(equipment_ids), DowntimeEvent.restored_at.is_(None))
        .group_by(DowntimeEvent.equipment_id)
    ).all()
    downtime_by_equipment = dict(downtime_rows)

    active_orders = db.scalars(select(WorkOrder).where(
        WorkOrder.factory_id == user.factory_id, WorkOrder.equipment_id.in_(equipment_ids),
        WorkOrder.status.notin_({"completed", "cancelled"})
    )).all()
    orders_by_equipment = {}
    for order in active_orders:
        bucket = orders_by_equipment.setdefault(order.equipment_id, {"open": 0, "overdue": 0, "high_priority": 0})
        bucket["open"] += 1
        if order.due_at is not None and _utc(order.due_at) < now:
            bucket["overdue"] += 1
        if order.priority in {"critical", "high"}:
            bucket["high_priority"] += 1

    plans = db.scalars(select(PreventiveMaintenancePlan).where(
        PreventiveMaintenancePlan.factory_id == user.factory_id,
        PreventiveMaintenancePlan.equipment_id.in_(equipment_ids),
        PreventiveMaintenancePlan.is_active.is_(True),
    )).all()
    plans_by_equipment = {}
    for plan in plans:
        bucket = plans_by_equipment.setdefault(plan.equipment_id, {"active": 0, "calendar_due": 0, "next_due_at": None})
        bucket["active"] += 1
        if plan.next_due_at is not None:
            due = _utc(plan.next_due_at)
            if due <= now:
                bucket["calendar_due"] += 1
            if bucket["next_due_at"] is None or due < bucket["next_due_at"]:
                bucket["next_due_at"] = due.isoformat()

    gateways = db.scalars(select(GatewayStatus).where(
        GatewayStatus.factory_id == user.factory_id
    ).order_by(GatewayStatus.gateway_id)).all()
    gateway_payload = [{
        "gateway_id": gateway.gateway_id, "protocol": gateway.protocol,
        "status": gateway.status, "last_read_at": gateway.last_read_at,
        "last_connected_at": gateway.last_connected_at,
        "stale": gateway.last_read_at is None or
            (now - _utc(gateway.last_read_at)).total_seconds() > stale_after_seconds,
        "last_error": gateway.last_error,
    } for gateway in gateways]

    items = []
    summary = {"total": len(equipment_rows), "attention": 0, "monitoring": 0,
               "no_telemetry": 0, "normal": 0, "open_anomalies": 0,
               "open_downtime": 0, "open_work_orders": 0,
               "overdue_work_orders": 0, "preventive_due": 0, "stale_sensors": 0}
    for equipment in equipment_rows:
        sensors = [row for row in latest_by_sensor.values() if row.equipment_id == equipment.id]
        anomaly = anomalies_by_equipment.get(equipment.id, {"total": 0, "critical": 0, "high": 0, "medium": 0, "low": 0})
        downtime = downtime_by_equipment.get(equipment.id, 0)
        orders = orders_by_equipment.get(equipment.id, {"open": 0, "overdue": 0, "high_priority": 0})
        maintenance = plans_by_equipment.get(equipment.id, {"active": 0, "calendar_due": 0, "next_due_at": None})
        reasons = []
        if downtime:
            reasons.append("open_downtime")
        if anomaly["critical"]:
            reasons.append("critical_anomaly")
        if anomaly["high"]:
            reasons.append("high_anomaly")
        if orders["overdue"]:
            reasons.append("overdue_work_order")
        if maintenance["calendar_due"]:
            reasons.append("preventive_maintenance_due")
        if reasons:
            status = "attention"
        elif not sensors:
            status = "no_telemetry"
            reasons.append("no_sensor_readings")
        elif anomaly["total"] or orders["open"]:
            status = "monitoring"
            if anomaly["total"]:
                reasons.append("open_anomaly")
            if orders["open"]:
                reasons.append("open_work_order")
        else:
            status = "normal"

        latest = max(sensors, key=lambda row: _utc(row.recorded_at)) if sensors else None
        stale_sensors = sum(
            (now - _utc(row.recorded_at)).total_seconds() > stale_after_seconds
            for row in sensors
        )
        sensor_count = len(equipment.sensors)
        missing_readings = max(0, sensor_count - len(sensors))
        stale_sensor_count = stale_sensors + missing_readings
        summary["stale_sensors"] += stale_sensor_count
        items.append({
            "equipment_id": str(equipment.id), "equipment_code": equipment.equipment_code,
            "name": equipment.name, "equipment_type": equipment.equipment_type.value if hasattr(equipment.equipment_type, "value") else str(equipment.equipment_type),
            "location": equipment.location, "equipment_status": equipment.status.value if hasattr(equipment.status, "value") else str(equipment.status),
            "condition_status": status, "reason_codes": reasons,
            "sensor_count": sensor_count, "sensors_with_readings": len(sensors),
            "stale_sensor_count": stale_sensor_count,
            "stale_after_seconds": stale_after_seconds,
            "latest_reading_at": latest.recorded_at if latest else None,
            "latest_reading_source": latest.source if latest else None,
            "latest_sensors": [{"sensor_code": row.sensor_code, "measurement_type": row.measurement_type,
                                "value": row.value, "unit": row.unit, "recorded_at": row.recorded_at,
                                "source": row.source,
                                "stale": (now - _utc(row.recorded_at)).total_seconds() > stale_after_seconds}
                               for row in sorted(sensors, key=lambda x: x.sensor_code)],
            "open_anomalies": anomaly, "open_downtime_events": downtime,
            "work_orders": orders, "preventive_maintenance": maintenance,
        })
        summary[status] += 1
        summary["open_anomalies"] += anomaly["total"]
        summary["open_downtime"] += downtime
        summary["open_work_orders"] += orders["open"]
        summary["overdue_work_orders"] += orders["overdue"]
        summary["preventive_due"] += maintenance["calendar_due"]

    return {"generated_at": now, "items": items, "summary": summary,
            "gateways": gateway_payload, "stale_after_seconds": stale_after_seconds,
            "interpretation": "Condition status is a transparent operational attention indicator, not an ML health score, failure probability, or remaining-useful-life estimate. Only calendar preventive due dates are included; runtime-hour plans are not inferred here."}
