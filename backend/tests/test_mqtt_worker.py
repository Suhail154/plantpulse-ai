from datetime import datetime, timezone
import base64
import uuid

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from app.database import Base
from app.models import DeviceCredential, Equipment, EquipmentType, Factory, Sensor
from app import mqtt_worker

TEST_PRIVATE_KEYS = {}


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
        private_key = Ed25519PrivateKey.generate()
        TEST_PRIVATE_KEYS[sensor.sensor_code] = private_key
        public_pem = private_key.public_key().public_bytes(
            serialization.Encoding.PEM,
            serialization.PublicFormat.SubjectPublicKeyInfo,
        ).decode("ascii")
        db.add(DeviceCredential(
            factory_id=factory.id,
            sensor_id=sensor.id,
            device_code=sensor.sensor_code,
            password_hash="test-hash",
            public_key_pem=public_pem,
        ))
        db.commit()
        sensor_id = sensor.id

    monkeypatch.setattr(mqtt_worker, "SessionLocal", TestingSession)
    yield sensor_id
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def test_mqtt_payload_persists_and_duplicate_is_ignored(mqtt_db):
    payload = signed_payload("MQTT-MTR-TEMP", "mqtt-event-001")
    topic = "plantpulse/v1/MQTT-MTR-TEMP/telemetry"

    assert mqtt_worker.persist_message(topic, payload) is True
    assert mqtt_worker.persist_message(topic, payload) is False


def test_mqtt_rejects_unknown_sensor_and_wrong_unit(mqtt_db):
    payload = signed_payload("MQTT-MTR-TEMP", "mqtt-event-002", unit="F")
    with pytest.raises(ValueError, match="unit mismatch"):
        mqtt_worker.persist_message("plantpulse/v1/MQTT-MTR-TEMP/telemetry", payload)

    with pytest.raises(ValueError, match="unknown or unprovisioned device"):
        mqtt_worker.persist_message(
            "plantpulse/v1/NOT-REGISTERED/telemetry",
            signed_payload("MQTT-MTR-TEMP", "mqtt-event-002", unit="degC"),
        )


def test_mqtt_rejects_naive_timestamp(mqtt_db):
    payload = signed_payload("MQTT-MTR-TEMP", "mqtt-event-003", timestamp="2026-12-04T10:00:00")
    with pytest.raises(ValueError, match="timezone"):
        mqtt_worker.persist_message("plantpulse/v1/MQTT-MTR-TEMP/telemetry", payload)


def test_mqtt_rejects_invalid_topic_and_non_finite_value(mqtt_db):
    payload = signed_payload("MQTT-MTR-TEMP", "mqtt-event-004", value="nan")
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
    with mqtt_worker.SessionLocal() as db:
        device = db.query(DeviceCredential).filter_by(device_code="MQTT-MTR-TEMP").one()
        device.is_active = False
        db.commit()
    payload = signed_payload("MQTT-MTR-TEMP", "mqtt-revoked-event")
    with pytest.raises(ValueError, match="unprovisioned device"):
        mqtt_worker.persist_message("plantpulse/v1/MQTT-MTR-TEMP/telemetry", payload)


def test_mqtt_updates_device_last_seen(mqtt_db):
    payload = signed_payload("MQTT-MTR-TEMP", "mqtt-last-seen-event")
    assert mqtt_worker.persist_message("plantpulse/v1/MQTT-MTR-TEMP/telemetry", payload) is True
    with mqtt_worker.SessionLocal() as db:
        device = db.query(DeviceCredential).filter_by(device_code="MQTT-MTR-TEMP").one()
        assert device.last_seen_at is not None



def signed_payload(sensor_code, event_id, timestamp="2026-12-04T10:00:00Z", value=64.2, unit="degC"):
    private_key = TEST_PRIVATE_KEYS[sensor_code]
    payload = {"event_id": event_id, "timestamp": timestamp, "value": value, "unit": unit}
    signature = private_key.sign(mqtt_worker.canonical_telemetry_bytes(sensor_code, payload))
    return {**payload, "signature": base64.b64encode(signature).decode("ascii")}


def test_mqtt_rejects_missing_and_tampered_signatures(mqtt_db):
    payload = signed_payload("MQTT-MTR-TEMP", "mqtt-signed-event")
    topic = "plantpulse/v1/MQTT-MTR-TEMP/telemetry"
    assert mqtt_worker.persist_message(topic, payload) is True
    tampered = {**payload, "value": 99.9}
    with pytest.raises(ValueError, match="invalid device signature"):
        mqtt_worker.persist_message(topic, tampered)
    unsigned = {key: value for key, value in payload.items() if key != "signature"}
    with pytest.raises(ValueError, match="signature is required"):
        mqtt_worker.persist_message(topic, unsigned)



def test_mqtt_rejects_expired_device_credential(mqtt_db):
    with mqtt_worker.SessionLocal() as db:
        device = db.query(DeviceCredential).filter_by(device_code="MQTT-MTR-TEMP").one()
        device.expires_at = datetime(2020, 1, 1, tzinfo=timezone.utc)
        db.commit()
    payload = signed_payload("MQTT-MTR-TEMP", "mqtt-expired-event")
    with pytest.raises(ValueError, match="credential has expired"):
        mqtt_worker.persist_message("plantpulse/v1/MQTT-MTR-TEMP/telemetry", payload)



def test_mqtt_security_accepts_ca_pem_from_secret(monkeypatch):
    calls = {}
    monkeypatch.setattr(mqtt_worker.settings, "mqtt_username", "ingestor")
    monkeypatch.setattr(mqtt_worker.settings, "mqtt_password", "secret")
    monkeypatch.setattr(mqtt_worker.settings, "mqtt_tls_enabled", True)
    monkeypatch.setattr(mqtt_worker.settings, "mqtt_tls_ca_cert", None)
    monkeypatch.setattr(
        mqtt_worker.settings,
        "mqtt_tls_ca_pem",
        "-----BEGIN CERTIFICATE-----\\nMIIBfake\\n-----END CERTIFICATE-----",
    )

    class FakeContext:
        minimum_version = None

    def fake_default_context(cadata):
        calls["cadata"] = cadata
        return FakeContext()

    class FakeClient:
        def username_pw_set(self, username, password):
            calls["credentials"] = (username, password)

        def tls_set_context(self, context):
            calls["context"] = context

    monkeypatch.setattr(mqtt_worker.ssl, "create_default_context", fake_default_context)
    mqtt_worker.configure_mqtt_security(FakeClient())
    assert calls["credentials"] == ("ingestor", "secret")
    assert "BEGIN CERTIFICATE" in calls["cadata"]
    assert calls["context"].minimum_version == mqtt_worker.ssl.TLSVersion.TLSv1_2


def test_mqtt_tls_rejects_missing_path_and_pem(monkeypatch):
    monkeypatch.setattr(mqtt_worker.settings, "mqtt_username", None)
    monkeypatch.setattr(mqtt_worker.settings, "mqtt_password", None)
    monkeypatch.setattr(mqtt_worker.settings, "mqtt_tls_enabled", True)
    monkeypatch.setattr(mqtt_worker.settings, "mqtt_tls_ca_cert", None)
    monkeypatch.setattr(mqtt_worker.settings, "mqtt_tls_ca_pem", None)

    with pytest.raises(ValueError, match="MQTT_TLS_CA_CERT or MQTT_TLS_CA_PEM"):
        mqtt_worker.configure_mqtt_security(object())
