"""Black-box smoke test for a running local PlantPulse Compose stack."""
from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone


BASE_URL = os.environ.get("PLANTPULSE_BASE_URL", "http://127.0.0.1:8000").rstrip("/")
API = BASE_URL + "/api/v1"


def request_json(path: str, method: str = "GET", payload=None, token: str | None = None):
    headers = {"Accept": "application/json"}
    body = None
    if payload is not None:
        body = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = "Bearer " + token
    request = urllib.request.Request(API + path, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            raw = response.read()
            return response.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:500]
        raise RuntimeError(f"{method} {path} returned HTTP {exc.code}: {detail}") from exc


def request_csv(path: str, filename: str, content: str, token: str):
    boundary = "PlantPulseSmoke" + uuid.uuid4().hex
    body = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
        "Content-Type: text/csv\r\n\r\n"
        f"{content}\r\n"
        f"--{boundary}--\r\n"
    ).encode("utf-8")
    request = urllib.request.Request(
        API + path,
        data=body,
        headers={
            "Authorization": "Bearer " + token,
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "Accept": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:500]
        raise RuntimeError(f"POST {path} returned HTTP {exc.code}: {detail}") from exc


def main() -> int:
    for path in ("/health", "/ready"):
        with urllib.request.urlopen(BASE_URL + path, timeout=5) as response:
            if response.status != 200:
                raise RuntimeError(f"{path} did not return HTTP 200")
    print("PASS: API liveness and dependency readiness")

    unique = uuid.uuid4().hex[:10]
    _, registered = request_json("/auth/register", "POST", {
        "factory_name": "Local Smoke Factory " + unique,
        "full_name": "Local Smoke Admin",
        "email": f"smoke-{unique}@example.invalid",
        "password": "Local-Smoke-Only-Password-123!",
    })
    token = registered.get("access_token")
    if not token:
        raise RuntimeError("Registration did not return an access token")
    print("PASS: factory administrator registration")

    _, equipment = request_json("/equipment", "POST", {
        "equipment_code": "SMOKE-MTR-" + unique.upper(),
        "name": "Synthetic smoke-test motor",
        "equipment_type": "electric_motor",
    }, token)
    equipment_id = equipment["id"]
    sensor_code = "SMOKE-TEMP-" + unique.upper()
    request_json(f"/equipment/{equipment_id}/sensors", "POST", {
        "sensor_code": sensor_code,
        "measurement_type": "temperature",
        "unit": "degC",
    }, token)
    print("PASS: equipment and sensor registration")

    timestamp = datetime.now(timezone.utc).isoformat()
    csv = (
        "event_id,sensor_code,timestamp,value,unit\n"
        f"smoke-{unique},{sensor_code},{timestamp},61.5,degC\n"
    )
    telemetry = request_csv("/telemetry/upload-csv", "smoke.csv", csv, token)
    if telemetry.get("accepted") != 1:
        raise RuntimeError(f"Expected one accepted telemetry row, got {telemetry}")
    print("PASS: CSV telemetry ingestion")

    request_json("/work-orders", "POST", {
        "equipment_id": equipment_id,
        "title": "Smoke test inspection",
        "description": "Synthetic work order created by the CI smoke test.",
        "priority": "medium",
    }, token)
    print("PASS: work-order creation")

    _, context = request_json(f"/knowledge/equipment/{equipment_id}/context", token=token)
    readings = {item["sensor_code"]: item for item in context["latest_readings"]}
    if readings.get(sensor_code, {}).get("value") != 61.5:
        raise RuntimeError("Equipment context did not return the ingested sensor value")
    if not context["recent_work_orders"] or context["recent_work_orders"][0]["title"] != "Smoke test inspection":
        raise RuntimeError("Equipment context did not return the created work order")
    print("PASS: factory-scoped equipment maintenance context")
    print("Local Compose smoke test passed. Synthetic data only; no live equipment was contacted.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        raise SystemExit(1)
