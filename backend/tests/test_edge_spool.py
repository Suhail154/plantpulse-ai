import json
import pytest

"""Regression tests for the persistent edge-side telemetry queue."""

from edge.publish_sample import Spool


def test_spool_survives_reopen_and_removes_only_acknowledged_events(tmp_path):
    path = str(tmp_path / "edge-spool.sqlite3")
    payload = {
        "event_id": "edge-event-001",
        "timestamp": "2026-12-04T10:00:00+00:00",
        "value": 62.5,
        "unit": "degC",
    }
    topic = "plantpulse/v1/MTR-001-TEMP/telemetry"

    first_process = Spool(path)
    first_process.enqueue(topic, payload)
    first_process.enqueue(topic, payload)  # stable event ID makes enqueue idempotent
    assert first_process.count() == 1

    restarted_process = Spool(path)
    queued = restarted_process.pending()
    assert len(queued) == 1
    assert queued[0][0] == "edge-event-001"
    assert queued[0][1] == topic
    assert json.loads(queued[0][2]) == payload

    restarted_process.mark_attempt("edge-event-001")
    assert restarted_process.count() == 1  # failed/unconfirmed publish stays queued
    restarted_process.acknowledge("edge-event-001")
    assert restarted_process.count() == 0


def test_spool_keeps_distinct_event_ids(tmp_path):
    spool = Spool(str(tmp_path / "edge-spool.sqlite3"))
    for event_id in ("event-a", "event-b"):
        spool.enqueue(
            "plantpulse/v1/MTR-001-TEMP/telemetry",
            {"event_id": event_id, "timestamp": "2026-12-04T10:00:00Z", "value": 1, "unit": "degC"},
        )
    assert [row[0] for row in spool.pending()] == ["event-a", "event-b"]

def test_spool_capacity_fails_without_discarding_events(tmp_path):
    spool = Spool(str(tmp_path / "small-spool.sqlite3"), max_size_mb=0.000001)
    payload = {
        "event_id": "capacity-event",
        "timestamp": "2026-12-04T10:00:00Z",
        "value": 12.0,
        "unit": "degC",
    }
    import pytest

    with pytest.raises(RuntimeError, match="spool reached"):
        spool.enqueue("plantpulse/v1/MTR-001-TEMP/telemetry", payload)
    assert spool.count() == 0



def test_edge_signing_is_verifiable_and_detects_payload_tampering():
    import base64
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from edge.publish_sample import sign_telemetry
    from app.mqtt_worker import canonical_telemetry_bytes, verify_device_signature

    private_key = Ed25519PrivateKey.generate()
    private_pem = private_key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode("ascii")
    public_pem = private_key.public_key().public_bytes(
        serialization.Encoding.PEM,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode("ascii")
    payload = {"event_id": "signed-edge-001", "timestamp": "2026-12-04T10:00:00Z", "value": 25.4, "unit": "degC"}
    signed = sign_telemetry("MTR-001-TEMP", payload, private_pem)
    verify_device_signature("MTR-001-TEMP", signed, public_pem)
    with pytest.raises(ValueError, match="invalid device signature"):
        verify_device_signature("MTR-001-TEMP", {**signed, "value": 26.4}, public_pem)
