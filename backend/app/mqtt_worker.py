import base64
import json
import logging
import math
import ssl
import time
from datetime import datetime, timezone

import paho.mqtt.client as mqtt
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from app.config import settings
from app.database import SessionLocal
from app.models import DeviceCredential, Equipment, Sensor, SensorReading

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger("plantpulse.mqtt")


def parse_timestamp(value: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("timestamp is required")
    normalized = value.strip()
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    parsed = datetime.fromisoformat(normalized)
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("timestamp must include a timezone")
    return parsed.astimezone(timezone.utc)


def canonical_telemetry_bytes(sensor_code: str, payload: dict) -> bytes:
    signed_fields = {
        "sensor_code": sensor_code,
        "event_id": payload.get("event_id"),
        "timestamp": payload.get("timestamp"),
        "value": payload.get("value"),
        "unit": payload.get("unit"),
    }
    return json.dumps(signed_fields, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def verify_device_signature(sensor_code: str, payload: dict, public_key_pem: str | None) -> None:
    signature = payload.get("signature")
    if not isinstance(signature, str) or not signature:
        raise ValueError("device signature is required")
    if not public_key_pem:
        raise ValueError("device has no registered signing key; rotate its credentials")
    try:
        public_key = serialization.load_pem_public_key(public_key_pem.encode("ascii"))
        signature_bytes = base64.b64decode(signature, validate=True)
        public_key.verify(signature_bytes, canonical_telemetry_bytes(sensor_code, payload))
    except (ValueError, TypeError, UnicodeError, InvalidSignature) as exc:
        raise ValueError("invalid device signature") from exc
    if public_key.__class__.__name__ != "Ed25519PublicKey":
        raise ValueError("registered device key must be Ed25519")


def persist_message(topic: str, payload: dict, source: str = "mqtt") -> bool:
    parts = topic.split("/")
    if len(parts) != 4 or parts[0:2] != ["plantpulse", "v1"] or parts[3] != "telemetry":
        raise ValueError("topic must match plantpulse/v1/{sensor_code}/telemetry")
    sensor_code = parts[2]
    event_id = payload.get("event_id")
    unit = payload.get("unit")
    if not isinstance(event_id, str) or not event_id.strip() or len(event_id) > 100:
        raise ValueError("event_id must be a non-empty string up to 100 characters")
    if not isinstance(unit, str) or not unit.strip() or len(unit) > 32:
        raise ValueError("unit must be a non-empty string up to 32 characters")

    recorded_at = parse_timestamp(payload.get("timestamp"))
    try:
        value = float(payload.get("value"))
    except (TypeError, ValueError):
        raise ValueError("value must be numeric")
    if not math.isfinite(value):
        raise ValueError("value must be finite")

    with SessionLocal() as db:
        sensor_record = db.execute(
            select(Sensor, Equipment.factory_id, DeviceCredential)
            .join(Equipment, Sensor.equipment_id == Equipment.id)
            .join(DeviceCredential, DeviceCredential.sensor_id == Sensor.id)
            .where(
                Sensor.sensor_code == sensor_code,
                DeviceCredential.device_code == sensor_code,
                DeviceCredential.is_active.is_(True),
            )
        ).one_or_none()
        if sensor_record is None:
            raise ValueError(f"unknown or unprovisioned device: {sensor_code}")
        sensor, factory_id, device = sensor_record
        if device.expires_at is not None:
            expiry = device.expires_at
            if expiry.tzinfo is None:
                expiry = expiry.replace(tzinfo=timezone.utc)
            if expiry <= datetime.now(timezone.utc):
                raise ValueError("device credential has expired; rotate device credentials")
        verify_device_signature(sensor_code, payload, device.public_key_pem)
        if unit != sensor.unit:
            raise ValueError(f"unit mismatch: expected {sensor.unit}, received {unit}")

        row = {
            "factory_id": factory_id,
            "event_id": event_id.strip(),
            "sensor_id": sensor.id,
            "recorded_at": recorded_at,
            "value": value,
            "unit": unit,
            "source": source,
        }
        dialect = db.bind.dialect.name
        if dialect == "postgresql":
            statement = pg_insert(SensorReading).values(**row).on_conflict_do_nothing(
                index_elements=["factory_id", "event_id"]
            )
        elif dialect == "sqlite":
            statement = sqlite_insert(SensorReading).values(**row).on_conflict_do_nothing(
                index_elements=["factory_id", "event_id"]
            )
        else:
            raise RuntimeError(f"unsupported database dialect: {dialect}")
        result = db.execute(statement)
        device.last_seen_at = datetime.now(timezone.utc)
        db.commit()
        return (result.rowcount or 0) == 1


def configure_mqtt_security(client: mqtt.Client) -> None:
    if settings.mqtt_username:
        client.username_pw_set(settings.mqtt_username, settings.mqtt_password)
    elif settings.mqtt_password:
        raise ValueError("MQTT_PASSWORD requires MQTT_USERNAME")

    if settings.mqtt_tls_enabled:
        if settings.mqtt_tls_ca_pem:
            context = ssl.create_default_context(cadata=settings.mqtt_tls_ca_pem)
            context.minimum_version = ssl.TLSVersion.TLSv1_2
            client.tls_set_context(context)
        elif settings.mqtt_tls_ca_cert:
            client.tls_set(
                ca_certs=settings.mqtt_tls_ca_cert,
                certfile=settings.mqtt_tls_certfile,
                keyfile=settings.mqtt_tls_keyfile,
                tls_version=ssl.PROTOCOL_TLS_CLIENT,
            )
        else:
            raise ValueError(
                "MQTT_TLS_CA_CERT or MQTT_TLS_CA_PEM is required when MQTT_TLS_ENABLED=true"
            )


def on_connect(client, userdata, flags, reason_code, properties):
    if getattr(reason_code, "is_failure", False):
        logger.error("MQTT connection refused: %s", reason_code)
        return
    logger.info("Connected to MQTT broker; subscribing to %s", settings.mqtt_topic)
    result, _ = client.subscribe(settings.mqtt_topic, qos=1)
    if result != mqtt.MQTT_ERR_SUCCESS:
        logger.error("Failed to subscribe; MQTT result=%s", result)
        client.disconnect()


def on_message(client, userdata, message):
    try:
        payload = json.loads(message.payload.decode("utf-8"))
        if not isinstance(payload, dict):
            raise ValueError("JSON payload must be an object")
        inserted = persist_message(message.topic, payload)
        logger.info(
            "Processed MQTT event topic=%s event_id=%s inserted=%s",
            message.topic,
            payload.get("event_id"),
            inserted,
        )
        client.ack(message.mid, message.qos)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        logger.warning("Rejected MQTT message topic=%s reason=%s", message.topic, exc)
        client.ack(message.mid, message.qos)
    except Exception:
        logger.exception("Transient telemetry processing failure; disconnecting for redelivery")
        client.disconnect()


def main():
    client = mqtt.Client(
        callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
        client_id=settings.mqtt_client_id,
        protocol=mqtt.MQTTv311,
        clean_session=False,
        manual_ack=True,
    )
    configure_mqtt_security(client)
    client.on_connect = on_connect
    client.on_message = on_message
    client.reconnect_delay_set(min_delay=1, max_delay=30)
    while True:
        try:
            logger.info("Connecting to MQTT broker %s:%s", settings.mqtt_host, settings.mqtt_port)
            client.connect(settings.mqtt_host, settings.mqtt_port, settings.mqtt_keepalive)
            client.loop_forever(retry_first_connection=True)
        except Exception:
            logger.exception("MQTT worker connection failed; retrying in 5 seconds")
            time.sleep(5)


if __name__ == "__main__":
    main()
