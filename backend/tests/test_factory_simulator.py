import json
import random

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from edge.simulate_factory import load_config, simulated_value
from edge.publish_sample import sign_telemetry


def _private_key_file(tmp_path):
    key = Ed25519PrivateKey.generate()
    pem = key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    path = tmp_path / "device.pem"
    path.write_bytes(pem)
    return path


def test_simulator_loads_sensor_config_and_generates_signed_payload(tmp_path):
    key_path = _private_key_file(tmp_path)
    config_path = tmp_path / "config.json"
    config_path.write_text(json.dumps({
        "sensors": [{
            "sensor_code": "SIM-MOTOR-TEMP",
            "unit": "degC",
            "baseline": 60,
            "private_key_file": str(key_path),
        }]
    }))
    sensor = load_config(str(config_path))["sensors"][0]
    assert sensor["sensor_code"] == "SIM-MOTOR-TEMP"
    signed = sign_telemetry(sensor["sensor_code"], {
        "event_id": "sim-event-1",
        "timestamp": "2026-12-04T12:00:00+00:00",
        "value": 60.0,
        "unit": "degC",
    }, sensor["private_key_pem"])
    assert signed["signature"]


def test_degradation_scenario_increases_value_over_time():
    sensor = {
        "baseline": 50.0,
        "noise_std": 0.0,
        "drift_per_min": 2.0,
        "spike_probability": 0.0,
        "spike_magnitude": 10.0,
    }
    rng = random.Random(1)
    early = simulated_value(sensor, "degradation", 0, rng)
    later = simulated_value(sensor, "degradation", 120, rng)
    assert later > early
    assert later == 54.0


def test_spike_scenario_can_generate_abnormal_reading():
    sensor = {
        "baseline": 10.0,
        "noise_std": 0.0,
        "drift_per_min": 0.0,
        "spike_probability": 1.0,
        "spike_magnitude": 7.5,
    }
    assert simulated_value(sensor, "spikes", 1, random.Random(3)) == 17.5


def test_simulator_rejects_duplicate_sensor_codes(tmp_path):
    key_path = _private_key_file(tmp_path)
    sensor = {
        "sensor_code": "DUPLICATE",
        "unit": "degC",
        "baseline": 20,
        "private_key_file": str(key_path),
    }
    config_path = tmp_path / "duplicate.json"
    config_path.write_text(json.dumps({"sensors": [sensor, sensor]}))
    with pytest.raises(ValueError, match="unique"):
        load_config(str(config_path))
