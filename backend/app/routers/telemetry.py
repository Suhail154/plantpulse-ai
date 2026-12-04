import csv
import io
import math
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Equipment, Sensor, SensorReading
from app.schemas import SensorReadingRead

router = APIRouter(tags=["telemetry"])

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_CSV_ROWS = 50000
REQUIRED_COLUMNS = {"event_id", "sensor_code", "timestamp", "value", "unit"}


def parse_timestamp(raw_value: str) -> datetime:
    value = raw_value.strip()
    if value.endswith("Z"):
        value = value[:-1] + "+00:00"
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("timestamp must include a timezone, for example +00:00 or Z")
    return parsed.astimezone(timezone.utc)


@router.post("/telemetry/upload-csv", status_code=status.HTTP_200_OK)
async def upload_telemetry_csv(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    if not file.filename or not file.filename.lower().endswith(".csv"):
        raise HTTPException(status_code=400, detail="Upload a .csv file.")

    raw = await file.read(MAX_UPLOAD_BYTES + 1)
    await file.close()
    if len(raw) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="CSV file exceeds the 10 MB upload limit.")

    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HTTPException(status_code=400, detail="CSV must be UTF-8 encoded.")

    reader = csv.DictReader(io.StringIO(text))
    headers = set(reader.fieldnames or [])
    missing = sorted(REQUIRED_COLUMNS - headers)
    if missing:
        raise HTTPException(
            status_code=400,
            detail={"message": "CSV is missing required columns.", "missing_columns": missing},
        )

    rows = list(reader)
    if len(rows) > MAX_CSV_ROWS:
        raise HTTPException(status_code=413, detail=f"CSV exceeds the {MAX_CSV_ROWS} row limit.")

    sensors = db.scalars(select(Sensor)).all()
    sensors_by_code = {sensor.sensor_code: sensor for sensor in sensors}
    candidate_readings = []
    seen_event_ids = set()
    errors = []
    duplicate_count = 0
    valid_count = 0

    for row_number, row in enumerate(rows, start=2):
        try:
            event_id = (row.get("event_id") or "").strip()
            sensor_code = (row.get("sensor_code") or "").strip()
            unit = (row.get("unit") or "").strip()
            if not event_id or len(event_id) > 100:
                raise ValueError("event_id is required and must be at most 100 characters")
            sensor = sensors_by_code.get(sensor_code)
            if sensor is None:
                raise ValueError(f"unknown sensor_code: {sensor_code or '(blank)'}")
            if unit != sensor.unit:
                raise ValueError(f"unit mismatch: sensor expects '{sensor.unit}', received '{unit}'")

            recorded_at = parse_timestamp(row.get("timestamp") or "")
            value = float((row.get("value") or "").strip())
            if not math.isfinite(value):
                raise ValueError("value must be a finite number")

            if event_id in seen_event_ids:
                duplicate_count += 1
                continue
            seen_event_ids.add(event_id)
            candidate_readings.append(
                SensorReading(
                    event_id=event_id,
                    sensor_id=sensor.id,
                    recorded_at=recorded_at,
                    value=value,
                    unit=unit,
                    source="csv",
                )
            )
        except (ValueError, TypeError) as exc:
            if len(errors) < 100:
                errors.append({"row": row_number, "error": str(exc)})

    candidate_ids = [item.event_id for item in candidate_readings]
    existing_ids = set()
    if candidate_ids:
        existing_ids = set(
            db.scalars(select(SensorReading.event_id).where(SensorReading.event_id.in_(candidate_ids))).all()
        )

    new_readings = []
    for reading in candidate_readings:
        if reading.event_id in existing_ids:
            duplicate_count += 1
        else:
            new_readings.append(reading)

    if new_readings:
        db.add_all(new_readings)
        try:
            db.commit()
        except Exception:
            db.rollback()
            raise HTTPException(
                status_code=409,
                detail="Telemetry batch could not be committed. Check event IDs and retry the upload.",
            )
    valid_count = len(new_readings)

    return {
        "filename": file.filename,
        "rows_seen": len(rows),
        "accepted": valid_count,
        "duplicates": duplicate_count,
        "rejected": len(rows) - valid_count - duplicate_count,
        "errors_returned": len(errors),
        "errors_truncated": max(0, len(rows) - valid_count - duplicate_count - len(errors)),
        "row_errors": errors,
    }


@router.get("/equipment/{equipment_id}/readings", response_model=list[SensorReadingRead])
def get_equipment_readings(
    equipment_id: uuid.UUID,
    start: datetime | None = Query(default=None, description="Inclusive ISO-8601 timestamp with timezone"),
    end: datetime | None = Query(default=None, description="Exclusive ISO-8601 timestamp with timezone"),
    limit: int = Query(default=500, ge=1, le=5000),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
):
    equipment = db.get(Equipment, equipment_id)
    if equipment is None:
        raise HTTPException(status_code=404, detail="Equipment not found.")
    for name, value in (("start", start), ("end", end)):
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise HTTPException(status_code=400, detail=f"{name} must include a timezone.")
    if start is not None and end is not None and start >= end:
        raise HTTPException(status_code=400, detail="start must be earlier than end.")

    statement = (
        select(SensorReading)
        .join(Sensor, SensorReading.sensor_id == Sensor.id)
        .where(Sensor.equipment_id == equipment_id)
        .order_by(SensorReading.recorded_at.desc())
        .limit(limit)
        .offset(offset)
    )
    if start is not None:
        statement = statement.where(SensorReading.recorded_at >= start)
    if end is not None:
        statement = statement.where(SensorReading.recorded_at < end)
    return db.scalars(statement).all()
