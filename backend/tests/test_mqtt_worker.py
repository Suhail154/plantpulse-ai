from datetime import datetime, timezone
import uuid

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base
from app.models import DeviceCredential, Equipment, EquipmentType, Factory, Sensor
from app import mqtt_worker


@pytest.fixture()
def mqtt_db(monkeypatch):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    with TestingSession() as db:
        factory = Factory(name="MQTT Test Factory", slug="mqtt-test-factory")
        db.add(factory)
        db.flush()
        equipment = Equipment(
            factory_id=factory.id,
            equipment_code="MQTT-MTR-01",
            name="MQTT test motor",
            equipment_type=EquipmentType.electric_motor,
        )
        db.add(equipment)
        db.flush()
        sensor = Sensor(
            sensor_code="MQTT-MTR-TEMP",
            equipment_id=equipment.id,
            measurement_type="temperature",
            unit="degC",
        )
        db.add(sensor)
        db.flush()
        db.add(DeviceCredential(
            factory_id=factory.id,
            sensor_id=sensor.id,
            device_code=sensor.sensor_code,
            password_hash="test-hash",
        ))
        db.commit()
        sensor_id = sensor.id

    monkeypatch.setattr(mqtt_worker, "SessionLocal", TestingSession)
    yield sensor_id
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def test_mqtt_payload_persists_and_duplicate_is_ignored(mqtt_db):
    payload = {
        "event_id": "mqtt-event-001",
        "timestamp": "2026-12-04T10:00:00Z",
        "value": 64.2,
        "unit": "degC",
    }
    topic = "plantpulse/v1/MQTT-MTR-TEMP/telemetry"

    assert mqtt_worker.persist_message(topic, payload) is True
    assert mqtt_worker.persist_message(topic, payload) is False


def test_mqtt_rejects_unknown_sensor_and_wrong_unit(mqtt_db):
    payload = {
        "event_id": "mqtt-event-002",
        "timestamp": "2026-12-04T10:00:00Z",
        "value": 64.2,
        "unit": "F",
    }
    with pytest.raises(ValueError, match="unit mismatch"):
        mqtt_worker.persist_message("plantpulse/v1/MQTT-MTR-TEMP/telemetry", payload)

    with pytest.raises(ValueError, match="unknown sensor_code"):
        mqtt_worker.persist_message(
            "plantpulse/v1/NOT-REGISTERED/telemetry",
            {**payload, "unit": "degC"},
        )


def test_mqtt_rejects_naive_timestamp(mqtt_db):
    payload = {
        "event_id": "mqtt-event-003",
        "timestamp": "2026-12-04T10:00:00",
        "value": 64.2,
        "unit": "degC",
    }
    with pytest.raises(ValueError, match="timezone"):
        mqtt_worker.persist_message("plantpulse/v1/MQTT-MTR-TEMP/telemetry", payload)


def test_mqtt_rejects_invalid_topic_and_non_finite_value(mqtt_db):
    payload = {
        "event_id": "mqtt-event-004",
        "timestamp": "2026-12-04T10:00:00Z",
        "value": float("nan"),
        "unit": "degC",
    }
    with pytest.raises(ValueError, match="topic"):
        mqtt_worker.persist_message("other/topic", payload)
    with pytest.raises(ValueError, match="finite"):
        mqtt_worker.persist_message("plantpulse/v1/MQTT-MTR-TEMP/telemetry", payload)

def test_mqtt_security_configures_credentials_and_ca(monkeypatch):
    calls = {}
    monkeypatch.setattr(mqtt_worker.settings, "mqtt_username", "ingestor")
    monkeypatch.setattr(mqtt_worker.settings, "mqtt_password", "secret")
    monkeypatch.setattr(mqtt_worker.settings, "mqtt_tls_enabled", True)
    monkeypatch.setattr(mqtt_worker.settings, "mqtt_tls_ca_cert", "/certs/ca.crt")
    monkeypatch.setattr(mqtt_worker.settings, "mqtt_tls_certfile", None)
    monkeypatch.setattr(mqtt_worker.settings, "mqtt_tls_keyfile", None)

    class FakeClient:
        def username_pw_set(self, username, password):
            calls["credentials"] = (username, password)

        def tls_set(self, **kwargs):
            calls["tls"] = kwargs

    mqtt_worker.configure_mqtt_security(FakeClient())
    assert calls["credentials"] == ("ingestor", "secret")
    assert calls["tls"]["ca_certs"] == "/certs/ca.crt"


def test_mqtt_tls_requires_ca_certificate(monkeypatch):
    monkeypatch.setattr(mqtt_worker.settings, "mqtt_username", None)
    monkeypatch.setattr(mqtt_worker.settings, "mqtt_password", None)
    monkeypatch.setattr(mqtt_worker.settings, "mqtt_tls_enabled", True)
    monkeypatch.setattr(mqtt_worker.settings, "mqtt_tls_ca_cert", None)

    with pytest.raises(ValueError, match="MQTT_TLS_CA_CERT"):
        mqtt_worker.configure_mqtt_security(object())



def test_mqtt_rejects_unprovisioned_sensor(mqtt_db):
    from app.database import SessionLocal
    from app.models import DeviceCredential

    with SessionLocal() as db:
        device = db.query(DeviceCredential).filter_by(device_code="MQTT-MTR-TEMP").one()
        device.is_active = False
        db.commit()
    payload = {
        "event_id": "mqtt-revoked-event",
        "timestamp": "2026-12-04T10:00:00Z",
        "value": 64.2,
        "unit": "degC",
    }
    with pytest.raises(ValueError, match="unprovisioned device"):
        mqtt_worker.persist_message("plantpulse/v1/MQTT-MTR-TEMP/telemetry", payload)


def test_mqtt_updates_device_last_seen(mqtt_db):
    from app.database import SessionLocal
    from app.models import DeviceCredential

    payload = {
        "event_id": "mqtt-last-seen-event",
        "timestamp": "2026-12-04T10:00:00Z",
        "value": 64.2,
        "unit": "degC",
    }
    assert mqtt_worker.persist_message("plantpulse/v1/MQTT-MTR-TEMP/telemetry", payload) is True
    with SessionLocal() as db:
        device = db.query(DeviceCredential).filter_by(device_code="MQTT-MTR-TEMP").one()
        assert device.last_seen_at is not None
