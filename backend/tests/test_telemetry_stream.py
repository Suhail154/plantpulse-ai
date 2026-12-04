import uuid
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app
from app.models import Equipment, EquipmentType, Factory, Sensor, SensorReading
from app.routers import notifications


@pytest.fixture()
def stream_environment(monkeypatch):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def override_get_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    monkeypatch.setattr(notifications, "SessionLocal", TestingSession)
    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as client:
        registration = client.post("/api/v1/auth/register", json={
            "factory_name": "Stream Test Factory",
            "full_name": "Stream Admin",
            "email": "stream-admin@test.example",
            "password": "Strong-Stream-Password-123!",
        })
        assert registration.status_code == 201
        token = registration.json()["access_token"]
        with TestingSession() as db:
            user_factory = db.get(Factory, uuid.UUID(registration.json()["factory_id"]))
            equipment = Equipment(
                factory_id=user_factory.id,
                equipment_code="STREAM-MTR-01",
                name="Stream test motor",
                equipment_type=EquipmentType.electric_motor,
            )
            db.add(equipment)
            db.flush()
            sensor = Sensor(
                sensor_code="STREAM-MTR-TEMP",
                equipment_id=equipment.id,
                measurement_type="temperature",
                unit="degC",
            )
            db.add(sensor)
            db.flush()
            reading = SensorReading(
                factory_id=user_factory.id,
                event_id="stream-event-001",
                sensor_id=sensor.id,
                recorded_at=datetime.now(timezone.utc),
                value=72.5,
                unit="degC",
                source="mqtt",
            )
            db.add(reading)
            db.commit()
            reading_id = reading.id
            factory_id = user_factory.id
        yield client, token, reading_id, factory_id, TestingSession
    app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def test_telemetry_stream_authenticates_and_delivers_factory_reading(stream_environment):
    client, token, reading_id, factory_id, _ = stream_environment
    with client.websocket_connect("/api/v1/notifications/telemetry-stream") as websocket:
        websocket.send_json({"access_token": token, "since": "2020-01-01T00:00:00Z"})
        ready = websocket.receive_json()
        assert ready["type"] == "ready"
        frame = websocket.receive_json()
        assert frame["type"] == "telemetry"
        event = frame["data"]
        assert event["id"] == str(reading_id)
        assert event["event_id"] == "stream-event-001"
        assert event["equipment_name"] == "Stream test motor"
        assert event["sensor_code"] == "STREAM-MTR-TEMP"
        assert event["value"] == 72.5
        assert event["unit"] == "degC"
        assert event["source"] == "mqtt"


def test_telemetry_stream_rejects_invalid_token(stream_environment):
    client, _, _, _, _ = stream_environment
    with client.websocket_connect("/api/v1/notifications/telemetry-stream") as websocket:
        websocket.send_json({"access_token": "not-a-valid-token"})
        with pytest.raises(Exception):
            websocket.receive_json()


def test_telemetry_stream_does_not_deliver_other_factory_readings(stream_environment):
    client, token, _, factory_id, session_factory = stream_environment
    with session_factory() as db:
        other_factory = Factory(name="Other Stream Factory", slug="other-stream-factory")
        db.add(other_factory)
        db.flush()
        equipment = Equipment(
            factory_id=other_factory.id,
            equipment_code="OTHER-STREAM-MTR",
            name="Other factory motor",
            equipment_type=EquipmentType.electric_motor,
        )
        db.add(equipment)
        db.flush()
        sensor = Sensor(
            sensor_code="OTHER-STREAM-TEMP",
            equipment_id=equipment.id,
            measurement_type="temperature",
            unit="degC",
        )
        db.add(sensor)
        db.flush()
        db.add(SensorReading(
            factory_id=other_factory.id,
            event_id="other-factory-event",
            sensor_id=sensor.id,
            recorded_at=datetime.now(timezone.utc),
            value=99.0,
            unit="degC",
            source="mqtt",
        ))
        db.commit()

    with client.websocket_connect("/api/v1/notifications/telemetry-stream") as websocket:
        websocket.send_json({"access_token": token, "since": "2020-01-01T00:00:00Z"})
        assert websocket.receive_json()["type"] == "ready"
        frame = websocket.receive_json()
        assert frame["type"] == "telemetry"
        assert frame["data"]["event_id"] == "stream-event-001"
        assert frame["data"]["value"] != 99.0
