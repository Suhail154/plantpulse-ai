"""Generate clearly synthetic motor/pump telemetry and publish signed MQTT events.

Each configured sensor uses its own provisioned device username/password and
Ed25519 private key. This is a demonstration simulator, not a physical sensor.
"""
import argparse
import json
import logging
import math
import os
import random
import ssl
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import paho.mqtt.client as mqtt

try:
    from .publish_sample import sign_telemetry
except ImportError:  # Direct execution from backend/edge
    from publish_sample import sign_telemetry

SCENARIOS = {"normal", "degradation", "spikes"}


def load_config(path: str) -> dict:
    config = json.loads(Path(path).read_text(encoding="utf-8"))
    sensors = config.get("sensors")
    if not isinstance(sensors, list) or not sensors:
        raise ValueError("config must contain a non-empty sensors array")
    seen = set()
    for sensor in sensors:
        required = {"sensor_code", "unit", "baseline", "private_key_file"}
        missing = required - sensor.keys()
        if missing:
            raise ValueError(f"sensor config missing fields: {', '.join(sorted(missing))}")
        code = sensor["sensor_code"]
        if not isinstance(code, str) or not code or code in seen:
            raise ValueError("sensor_code values must be non-empty and unique")
        seen.add(code)
        for field, default in (("noise_std", 0.5), ("drift_per_min", 1.5),
                               ("spike_probability", 0.04), ("spike_magnitude", 12.0)):
            value = float(sensor.get(field, default))
            if not math.isfinite(value) or value < 0:
                raise ValueError(f"{field} for {code} must be finite and non-negative")
            sensor[field] = value
        sensor["baseline"] = float(sensor["baseline"])
        if not math.isfinite(sensor["baseline"]):
            raise ValueError(f"baseline for {code} must be finite")
        sensor["private_key_pem"] = Path(sensor["private_key_file"]).read_text(encoding="ascii")
    return config


def connect_sensor(sensor: dict, args) -> mqtt.Client:
    client = mqtt.Client(
        callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
        client_id=f"plantpulse-sim-{sensor['sensor_code']}-{uuid.uuid4().hex[:8]}",
        protocol=mqtt.MQTTv311,
    )
    username = sensor.get("broker_username", sensor["sensor_code"])
    password = sensor.get("broker_password")
    if username:
        client.username_pw_set(username, password)
    if args.ca_cert:
        client.tls_set(ca_certs=args.ca_cert, tls_version=ssl.PROTOCOL_TLS_CLIENT)
    client.connect(args.host, args.port, keepalive=60)
    client.loop_start()
    return client


def simulated_value(sensor: dict, scenario: str, elapsed_seconds: float, rng) -> float:
    baseline = sensor["baseline"]
    value = baseline + rng.gauss(0, sensor["noise_std"])
    if scenario == "degradation":
        value += sensor["drift_per_min"] * (elapsed_seconds / 60.0)
    elif scenario == "spikes" and rng.random() < sensor["spike_probability"]:
        value += sensor["spike_magnitude"]
    return round(value, 4)


def main():
    parser = argparse.ArgumentParser(description="Publish synthetic PlantPulse motor/pump telemetry.")
    parser.add_argument("--config", default=os.getenv("PLANTPULSE_SIMULATOR_CONFIG", "simulator_config.json"))
    parser.add_argument("--host", default=os.getenv("PLANTPULSE_MQTT_HOST", "localhost"))
    parser.add_argument("--port", type=int, default=1883)
    parser.add_argument("--ca-cert", default=None, help="CA certificate for a TLS broker")
    parser.add_argument("--scenario", choices=sorted(SCENARIOS), default="normal")
    parser.add_argument("--duration-seconds", type=int, default=300)
    parser.add_argument("--interval-seconds", type=float, default=2.0)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    if args.duration_seconds < 1 or args.interval_seconds <= 0:
        parser.error("duration and interval must be positive")

    config = load_config(args.config)
    rng = random.Random(args.seed)
    clients = {}
    try:
        for sensor in config["sensors"]:
            clients[sensor["sensor_code"]] = connect_sensor(sensor, args)
        logging.info(
            "Starting SYNTHETIC scenario=%s sensors=%d duration=%ds",
            args.scenario, len(clients), args.duration_seconds,
        )
        started = time.monotonic()
        sent = 0
        while time.monotonic() - started < args.duration_seconds:
            elapsed = time.monotonic() - started
            for sensor in config["sensors"]:
                value = simulated_value(sensor, args.scenario, elapsed, rng)
                payload = {
                    "event_id": str(uuid.uuid4()),
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "value": value,
                    "unit": sensor["unit"],
                }
                signed = sign_telemetry(sensor["sensor_code"], payload, sensor["private_key_pem"])
                topic = f"plantpulse/v1/{sensor['sensor_code']}/telemetry"
                info = clients[sensor["sensor_code"]].publish(
                    topic, json.dumps(signed, allow_nan=False), qos=1
                )
                info.wait_for_publish(timeout=10)
                if not info.is_published():
                    raise RuntimeError(f"broker did not confirm {sensor['sensor_code']} event")
                sent += 1
                logging.info(
                    "SYNTHETIC scenario=%s sensor=%s value=%s %s",
                    args.scenario, sensor["sensor_code"], value, sensor["unit"],
                )
            remaining = args.interval_seconds - (time.monotonic() - started - elapsed)
            if remaining > 0:
                time.sleep(remaining)
        logging.info("Simulation finished; published %d synthetic events", sent)
    finally:
        for client in clients.values():
            client.loop_stop()
            client.disconnect()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    main()
