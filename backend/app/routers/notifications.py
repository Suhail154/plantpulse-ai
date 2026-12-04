import asyncio
import uuid
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import jwt
from fastapi.encoders import jsonable_encoder
from fastapi import APIRouter, Depends, HTTPException, Query, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from app.config import settings
from app.database import SessionLocal, get_db
from app.models import EmailOutbox, Equipment, Factory, Notification, Sensor, SensorReading, User, UserNotificationPreference
from app.routers.auth import get_current_user

router = APIRouter(prefix="/notifications", tags=["notifications"])


def create_notification(db: Session, *, factory_id, recipient_user_id, event_type: str,
                        title: str, message: str, resource_type: str, resource_id) -> None:
    if recipient_user_id is None:
        return
    db.add(Notification(
        factory_id=factory_id, recipient_user_id=recipient_user_id,
        event_type=event_type, title=title, message=message,
        resource_type=resource_type, resource_id=str(resource_id),
    ))


def _serialize(item: Notification) -> dict:
    return {
        "id": str(item.id), "event_type": item.event_type, "title": item.title,
        "message": item.message, "resource_type": item.resource_type,
        "resource_id": item.resource_id, "is_read": item.is_read,
        "created_at": item.created_at, "read_at": item.read_at,
    }


@router.get("")
def list_notifications(
    unread_only: bool = False,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    statement = select(Notification).where(
        Notification.factory_id == user.factory_id,
        Notification.recipient_user_id == user.id,
    )
    if unread_only:
        statement = statement.where(Notification.is_read.is_(False))
    rows = db.scalars(statement.order_by(Notification.created_at.desc()).limit(limit).offset(offset)).all()
    unread_count = db.scalar(select(__import__("sqlalchemy").func.count()).select_from(Notification).where(
        Notification.factory_id == user.factory_id,
        Notification.recipient_user_id == user.id,
        Notification.is_read.is_(False),
    )) or 0
    return {"items": [_serialize(row) for row in rows], "unread_count": unread_count}


@router.post("/{notification_id}/read")
def mark_notification_read(
    notification_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    item = db.scalar(select(Notification).where(
        Notification.id == notification_id,
        Notification.factory_id == user.factory_id,
        Notification.recipient_user_id == user.id,
    ))
    if item is None:
        raise HTTPException(status_code=404, detail="Notification not found.")
    if not item.is_read:
        item.is_read = True
        item.read_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(item)
    return _serialize(item)


@router.post("/read-all")
def mark_all_notifications_read(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    rows = db.scalars(select(Notification).where(
        Notification.factory_id == user.factory_id,
        Notification.recipient_user_id == user.id,
        Notification.is_read.is_(False),
    )).all()
    now = datetime.now(timezone.utc)
    for item in rows:
        item.is_read = True
        item.read_at = now
    db.commit()
    return {"updated": len(rows)}


class NotificationPreferenceUpdate(BaseModel):
    email_enabled: bool = True
    email_event_types: list[str] = Field(default_factory=list, max_length=50)
    quiet_hours_start: str | None = None
    quiet_hours_end: str | None = None
    timezone_name: str = Field(default="UTC", max_length=64)


def _validate_clock(value: str | None) -> None:
    if value is None:
        return
    try:
        parsed = datetime.strptime(value, "%H:%M")
    except ValueError:
        raise HTTPException(status_code=422, detail="Quiet-hour values must use HH:MM 24-hour time.")
    if parsed.strftime("%H:%M") != value:
        raise HTTPException(status_code=422, detail="Quiet-hour values must use HH:MM 24-hour time.")


@router.get("/preferences")
def get_notification_preferences(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    row = db.get(UserNotificationPreference, user.id)
    if row is None:
        return {"email_enabled": True, "email_event_types": [], "quiet_hours_start": None,
                "quiet_hours_end": None, "timezone_name": "UTC"}
    return {"email_enabled": row.email_enabled, "email_event_types": row.email_event_types,
            "quiet_hours_start": row.quiet_hours_start, "quiet_hours_end": row.quiet_hours_end,
            "timezone_name": row.timezone_name}


@router.put("/preferences")
def update_notification_preferences(payload: NotificationPreferenceUpdate,
    user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _validate_clock(payload.quiet_hours_start)
    _validate_clock(payload.quiet_hours_end)
    if bool(payload.quiet_hours_start) != bool(payload.quiet_hours_end):
        raise HTTPException(status_code=422, detail="Set both quiet-hours start and end, or neither.")
    if payload.quiet_hours_start == payload.quiet_hours_end and payload.quiet_hours_start is not None:
        raise HTTPException(status_code=422, detail="Quiet-hours start and end must be different.")
    try:
        ZoneInfo(payload.timezone_name)
    except (ZoneInfoNotFoundError, ValueError):
        raise HTTPException(status_code=422, detail="Unknown IANA timezone name.")
    if any(not item or len(item) > 64 for item in payload.email_event_types):
        raise HTTPException(status_code=422, detail="Event types must be non-empty strings of at most 64 characters.")
    row = db.get(UserNotificationPreference, user.id)
    if row is None:
        row = UserNotificationPreference(user_id=user.id)
        db.add(row)
    row.email_enabled = payload.email_enabled
    row.email_event_types = sorted(set(payload.email_event_types))
    row.quiet_hours_start = payload.quiet_hours_start
    row.quiet_hours_end = payload.quiet_hours_end
    row.timezone_name = payload.timezone_name
    db.commit()
    return {"email_enabled": row.email_enabled, "email_event_types": row.email_event_types,
            "quiet_hours_start": row.quiet_hours_start, "quiet_hours_end": row.quiet_hours_end,
            "timezone_name": row.timezone_name}


@router.get("/email-deliveries")
def list_email_deliveries(limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0), user: User = Depends(get_current_user),
    db: Session = Depends(get_db)):
    rows = db.scalars(select(EmailOutbox).where(
        EmailOutbox.factory_id == user.factory_id,
        EmailOutbox.recipient_user_id == user.id,
    ).order_by(EmailOutbox.created_at.desc()).limit(limit).offset(offset)).all()
    return {"items": [{
        "id": str(row.id), "notification_id": str(row.notification_id) if row.notification_id else None,
        "status": row.status, "attempts": row.attempts, "next_attempt_at": row.next_attempt_at,
        "sent_at": row.sent_at, "last_error": row.last_error, "created_at": row.created_at,
    } for row in rows]}



@router.websocket("/stream")
async def notification_stream(websocket: WebSocket):
    """Authenticated, factory- and recipient-scoped notification stream.

    The client sends its bearer token in the first WebSocket message rather
    than in the URL, avoiding token leakage through URL/access logs.
    """
    await websocket.accept()
    try:
        auth_message = await asyncio.wait_for(websocket.receive_json(), timeout=10)
        token = auth_message.get("access_token") if isinstance(auth_message, dict) else None
        if not isinstance(token, str) or not token:
            await websocket.close(code=4401, reason="Authentication required")
            return
        try:
            claims = jwt.decode(token, settings.jwt_secret_key, algorithms=[settings.jwt_algorithm])
            user_id = uuid.UUID(claims["sub"])
            factory_id = uuid.UUID(claims["factory_id"])
        except (jwt.PyJWTError, KeyError, ValueError, TypeError):
            await websocket.close(code=4401, reason="Invalid or expired token")
            return

        db = SessionLocal()
        try:
            user = db.get(User, user_id)
            factory = db.get(Factory, factory_id)
            if not user or not user.is_active or user.factory_id != factory_id or not factory or not factory.is_active:
                await websocket.close(code=4401, reason="Account is inactive")
                return
        finally:
            db.close()

        cursor_value = auth_message.get("since")
        if cursor_value:
            try:
                cursor = datetime.fromisoformat(str(cursor_value).replace("Z", "+00:00"))
                if cursor.tzinfo is None:
                    raise ValueError("Timezone required")
                cursor = cursor.astimezone(timezone.utc)
            except ValueError:
                await websocket.close(code=4400, reason="Invalid event cursor")
                return
        else:
            cursor = datetime.now(timezone.utc) - timedelta(seconds=30)
        cursor_id = uuid.UUID(int=0)
        await websocket.send_json({"type": "ready", "server_time": datetime.now(timezone.utc).isoformat()})
        last_heartbeat = datetime.now(timezone.utc)

        while True:
            db = SessionLocal()
            try:
                active_user = db.get(User, user_id)
                active_factory = db.get(Factory, factory_id)
                if not active_user or not active_user.is_active or active_user.factory_id != factory_id or not active_factory or not active_factory.is_active:
                    await websocket.close(code=4401, reason="Account access revoked")
                    return
                statement = select(Notification).where(
                    Notification.factory_id == factory_id,
                    Notification.recipient_user_id == user_id,
                    or_(
                        Notification.created_at > cursor,
                        and_(Notification.created_at == cursor, Notification.id > cursor_id),
                    ),
                ).order_by(Notification.created_at, Notification.id).limit(100)
                rows = db.scalars(statement).all()
                payloads = [jsonable_encoder(_serialize(row)) for row in rows]
            finally:
                db.close()

            for payload in payloads:
                await websocket.send_json({"type": "notification", "data": payload})
                cursor = datetime.fromisoformat(payload["created_at"].replace("Z", "+00:00")).astimezone(timezone.utc)
                cursor_id = uuid.UUID(payload["id"])

            now = datetime.now(timezone.utc)
            if (now - last_heartbeat).total_seconds() >= 20:
                await websocket.send_json({"type": "heartbeat", "server_time": now.isoformat()})
                last_heartbeat = now
            await asyncio.sleep(2)
    except WebSocketDisconnect:
        return
    except asyncio.TimeoutError:
        await websocket.close(code=4408, reason="Authentication timeout")


@router.websocket("/telemetry-stream")
async def telemetry_stream(websocket: WebSocket):
    """Near-live, durable telemetry stream backed by committed sensor readings."""
    await websocket.accept()
    try:
        auth = await asyncio.wait_for(websocket.receive_json(), timeout=10)
        token = auth.get("access_token") if isinstance(auth, dict) else None
        if not isinstance(token, str) or not token:
            await websocket.close(code=4401, reason="Authentication required")
            return
        try:
            claims = jwt.decode(token, settings.jwt_secret_key, algorithms=[settings.jwt_algorithm])
            user_id = uuid.UUID(claims["sub"])
            factory_id = uuid.UUID(claims["factory_id"])
        except (jwt.PyJWTError, KeyError, ValueError, TypeError):
            await websocket.close(code=4401, reason="Invalid or expired token")
            return

        with SessionLocal() as db:
            user = db.get(User, user_id)
            factory = db.get(Factory, factory_id)
            if not user or not user.is_active or user.factory_id != factory_id or not factory or not factory.is_active:
                await websocket.close(code=4401, reason="Account is inactive")
                return

        cursor_time = datetime.now(timezone.utc) - timedelta(seconds=30)
        cursor_id = uuid.UUID(int=0)
        supplied_cursor = auth.get("since")
        supplied_id = auth.get("since_id")
        if supplied_cursor:
            try:
                cursor_time = datetime.fromisoformat(str(supplied_cursor).replace("Z", "+00:00"))
                if cursor_time.tzinfo is None:
                    raise ValueError("Timezone required")
                cursor_time = cursor_time.astimezone(timezone.utc)
                if supplied_id:
                    cursor_id = uuid.UUID(str(supplied_id))
            except ValueError:
                await websocket.close(code=4400, reason="Invalid event cursor")
                return

        await websocket.send_json({"type": "ready", "stream": "telemetry", "server_time": datetime.now(timezone.utc).isoformat()})
        last_heartbeat = datetime.now(timezone.utc)
        while True:
            with SessionLocal() as db:
                active_user = db.get(User, user_id)
                active_factory = db.get(Factory, factory_id)
                if not active_user or not active_user.is_active or active_user.factory_id != factory_id or not active_factory or not active_factory.is_active:
                    await websocket.close(code=4401, reason="Account access revoked")
                    return
                rows = db.execute(
                    select(SensorReading, Sensor.sensor_code, Sensor.measurement_type, Equipment.id, Equipment.name)
                    .join(Sensor, SensorReading.sensor_id == Sensor.id)
                    .join(Equipment, Sensor.equipment_id == Equipment.id)
                    .where(
                        SensorReading.factory_id == factory_id,
                        or_(
                            SensorReading.ingested_at > cursor_time,
                            and_(SensorReading.ingested_at == cursor_time, SensorReading.id > cursor_id),
                        ),
                    )
                    .order_by(SensorReading.ingested_at, SensorReading.id)
                    .limit(200)
                ).all()
                events = [{
                    "id": str(reading.id),
                    "event_id": reading.event_id,
                    "equipment_id": str(equipment_id),
                    "equipment_name": equipment_name,
                    "sensor_code": sensor_code,
                    "measurement_type": measurement_type,
                    "recorded_at": reading.recorded_at.isoformat(),
                    "ingested_at": reading.ingested_at.isoformat() if reading.ingested_at else datetime.now(timezone.utc).isoformat(),
                    "value": reading.value,
                    "unit": reading.unit,
                    "source": reading.source,
                } for reading, sensor_code, measurement_type, equipment_id, equipment_name in rows]
            for event in events:
                await websocket.send_json({"type": "telemetry", "data": event})
                cursor_time = datetime.fromisoformat(event["ingested_at"].replace("Z", "+00:00")).astimezone(timezone.utc)
                cursor_id = uuid.UUID(event["id"])
            now = datetime.now(timezone.utc)
            if (now - last_heartbeat).total_seconds() >= 20:
                await websocket.send_json({"type": "heartbeat", "server_time": now.isoformat()})
                last_heartbeat = now
            await asyncio.sleep(2)
    except WebSocketDisconnect:
        return
    except asyncio.TimeoutError:
        await websocket.close(code=4408, reason="Authentication timeout")
