"""Durable edge publisher: persist readings locally before MQTT delivery.

A queued reading is deleted only after the broker confirms QoS 1 delivery.
Use the same spool database across restarts so unsent readings are replayed.
"""
import argparse
import base64
import json
import os
import sqlite3
import ssl
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import paho.mqtt.client as mqtt
from cryptography.hazmat.primitives import serialization


class Spool:
    def __init__(self, path: str, max_size_mb: float = 512):
        self.path = path
        self.max_size_bytes = int(max_size_mb * 1024 * 1024)
        if self.max_size_bytes < 1:
            raise ValueError("max spool size must be at least 1 byte")
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS pending_events (
                    event_id TEXT PRIMARY KEY,
                    topic TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    attempts INTEGER NOT NULL DEFAULT 0
                )
            """)
            db.execute("CREATE INDEX IF NOT EXISTS ix_pending_created ON pending_events(created_at)")

    def _connect(self):
        db = sqlite3.connect(self.path, timeout=30)
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA synchronous=FULL")
        return db

    def enqueue(self, topic: str, payload: dict) -> None:
        with self._connect() as db:
            existing = db.execute(
                "SELECT 1 FROM pending_events WHERE event_id = ?", (payload["event_id"],)
            ).fetchone()
            if existing:
                return
            disk_bytes = sum(
                Path(candidate).stat().st_size
                for candidate in (self.path, self.path + "-wal", self.path + "-shm")
                if Path(candidate).exists()
            )
            if disk_bytes >= self.max_size_bytes:
                raise RuntimeError(
                    f"edge spool reached its {self.max_size_bytes} byte limit; "
                    "preserve the queue and investigate connectivity/storage"
                )
            db.execute(
                "INSERT OR IGNORE INTO pending_events(event_id, topic, payload, created_at) VALUES (?, ?, ?, ?)",
                (
                    payload["event_id"],
                    topic,
                    json.dumps(payload, separators=(",", ":")),
                    datetime.now(timezone.utc).isoformat(),
                ),
            )

    def pending(self, limit: int = 500):
        with self._connect() as db:
            return db.execute(
                "SELECT event_id, topic, payload FROM pending_events ORDER BY created_at LIMIT ?",
                (limit,),
            ).fetchall()

    def mark_attempt(self, event_id: str) -> None:
        with self._connect() as db:
            db.execute("UPDATE pending_events SET attempts = attempts + 1 WHERE event_id = ?", (event_id,))

    def acknowledge(self, event_id: str) -> None:
        with self._connect() as db:
            db.execute("DELETE FROM pending_events WHERE event_id = ?", (event_id,))

    def count(self) -> int:
        with self._connect() as db:
            return db.execute("SELECT COUNT(*) FROM pending_events").fetchone()[0]


def canonical_telemetry_bytes(sensor_code: str, payload: dict) -> bytes:
    signed_fields = {
        "sensor_code": sensor_code,
        "event_id": payload.get("event_id"),
        "timestamp": payload.get("timestamp"),
        "value": payload.get("value"),
        "unit": payload.get("unit"),
    }
    return json.dumps(signed_fields, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def sign_telemetry(sensor_code: str, payload: dict, private_key_pem: str) -> dict:
    private_key = serialization.load_pem_private_key(private_key_pem.encode("ascii"), password=None)
    signature = private_key.sign(canonical_telemetry_bytes(sensor_code, payload))
    return {**payload, "signature": base64.b64encode(signature).decode("ascii")}


def build_client(args) -> mqtt.Client:
    client = mqtt.Client(
        callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
        client_id=f"plantpulse-edge-{args.client_id}",
        protocol=mqtt.MQTTv311,
    )
    username = args.username or os.getenv("PLANTPULSE_MQTT_USERNAME") or args.sensor_code
    password = args.password or os.getenv("PLANTPULSE_MQTT_PASSWORD")
    if username:
        client.username_pw_set(username, password)
    elif password:
        raise ValueError("MQTT password requires a username")

    if args.ca_cert:
        client.tls_set(
            ca_certs=args.ca_cert,
            certfile=args.client_cert,
            keyfile=args.client_key,
            tls_version=ssl.PROTOCOL_TLS_CLIENT,
        )
    elif args.client_cert or args.client_key:
        raise ValueError("--client-cert and --client-key require --ca-cert")
    if args.tls_insecure:
        raise ValueError("Insecure TLS verification is intentionally unsupported")
    return client


def main():
    parser = argparse.ArgumentParser(description="Queue and publish PlantPulse MQTT telemetry.")
    parser.add_argument("--host", default=os.getenv("PLANTPULSE_MQTT_HOST", "localhost"))
    parser.add_argument("--port", type=int, default=int(os.getenv("PLANTPULSE_MQTT_PORT", "1883")))
    parser.add_argument("--sensor-code", required=True, help="Registered PlantPulse sensor code")
    parser.add_argument("--value", type=float, required=True)
    parser.add_argument("--unit", required=True)
    parser.add_argument("--event-id", default=None)
    parser.add_argument("--spool-db", default=os.getenv("PLANTPULSE_SPOOL_DB", "plantpulse-edge-spool.sqlite3"))
    parser.add_argument("--max-spool-mb", type=float, default=512.0)
    parser.add_argument("--username", default=None, help="Provisioned device username (defaults to --sensor-code)")
    parser.add_argument("--password", default=None, help="Prefer PLANTPULSE_MQTT_PASSWORD environment variable")
    parser.add_argument("--ca-cert", default=os.getenv("PLANTPULSE_MQTT_CA_CERT"))
    parser.add_argument("--client-cert", default=os.getenv("PLANTPULSE_MQTT_CLIENT_CERT"))
    parser.add_argument("--client-key", default=os.getenv("PLANTPULSE_MQTT_CLIENT_KEY"))
    parser.add_argument("--client-id", default=os.getenv("PLANTPULSE_MQTT_CLIENT_ID", "gateway-01"))
    parser.add_argument("--device-private-key", default=os.getenv("PLANTPULSE_DEVICE_PRIVATE_KEY_FILE"), help="Path to one-time provisioned Ed25519 private key PEM")
    parser.add_argument("--max-events", type=int, default=500)
    parser.add_argument("--attempts", type=int, default=3)
    parser.add_argument("--retry-delay", type=float, default=2.0)
    args = parser.parse_args()

    if args.max_events < 1 or args.attempts < 1:
        parser.error("--max-events and --attempts must be positive")

    spool = Spool(args.spool_db, max_size_mb=args.max_spool_mb)
    event_id = args.event_id or str(uuid.uuid4())
    topic = f"plantpulse/v1/{args.sensor_code}/telemetry"
    payload = {
        "event_id": event_id,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "value": args.value,
        "unit": args.unit,
    }
    if not args.device_private_key:
        parser.error("--device-private-key or PLANTPULSE_DEVICE_PRIVATE_KEY_FILE is required")
    private_key_pem = Path(args.device_private_key).read_text(encoding="ascii")
    payload = sign_telemetry(args.sensor_code, payload, private_key_pem)
    spool.enqueue(topic, payload)
    print(f"Saved event {event_id} locally. Pending queue: {spool.count()}")

    client = build_client(args)
    client.connect(args.host, args.port, keepalive=60)
    client.loop_start()
    try:
        for attempt in range(args.attempts):
            pending = spool.pending(args.max_events)
            if not pending:
                break
            for queued_id, queued_topic, queued_payload in pending:
                spool.mark_attempt(queued_id)
                info = client.publish(queued_topic, queued_payload, qos=1)
                info.wait_for_publish(timeout=15)
                if info.is_published():
                    spool.acknowledge(queued_id)
                    print(f"Broker confirmed event {queued_id}")
                else:
                    print(f"Event {queued_id} remains queued; broker confirmation timed out")
                    break
            if spool.count() and attempt + 1 < args.attempts:
                time.sleep(args.retry_delay)
    finally:
        client.loop_stop()
        client.disconnect()

    remaining = spool.count()
    print(f"Pending local events after this run: {remaining}")
    if remaining:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
