import argparse
import json
import time
import uuid
from datetime import datetime, timezone

import paho.mqtt.client as mqtt


def main():
    parser = argparse.ArgumentParser(description="Publish one MQTT telemetry sample.")
    parser.add_argument("--host", default="localhost")
    parser.add_argument("--port", type=int, default=1883)
    parser.add_argument("--sensor-code", required=True, help="Registered PlantPulse sensor code")
    parser.add_argument("--value", type=float, required=True)
    parser.add_argument("--unit", required=True)
    parser.add_argument("--event-id", default=None)
    args = parser.parse_args()

    event_id = args.event_id or str(uuid.uuid4())
    topic = f"plantpulse/v1/{args.sensor_code}/telemetry"
    payload = {
        "event_id": event_id,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "value": args.value,
        "unit": args.unit,
    }

    client = mqtt.Client(
        callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
        client_id=f"plantpulse-edge-{uuid.uuid4().hex[:8]}",
        protocol=mqtt.MQTTv311,
    )
    client.connect(args.host, args.port, keepalive=60)
    client.loop_start()
    try:
        info = client.publish(topic, json.dumps(payload), qos=1)
        info.wait_for_publish(timeout=10)
        if not info.is_published():
            raise RuntimeError("MQTT publish was not confirmed by the broker")
        print(f"Published event {event_id} to {topic}")
    finally:
        client.loop_stop()
        client.disconnect()


if __name__ == "__main__":
    main()
