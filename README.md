# PlantPulse AI

Industrial monitoring and predictive maintenance for electric motors and pumps.

**Detect problems early. Understand failures. Reduce downtime.**

## Current milestone: M2 — Live MQTT telemetry

PlantPulse now has a development MQTT broker and a separate ingestion worker. The worker validates live sensor messages and stores them in PostgreSQL using the same `sensor_readings` table and event-ID deduplication as CSV ingestion.

## Run locally

1. Install Docker Desktop / Docker Engine with the Compose plugin.
2. Clone the repository and enter its directory.
3. Copy `.env.example` to `.env`.
4. Start the stack:

```bash
docker compose up --build
```

Services:
- FastAPI: http://localhost:8000
- Swagger docs: http://localhost:8000/docs
- Health check: http://localhost:8000/health
- MQTT broker: `localhost:1883` (development only)
- PostgreSQL: `localhost:5432`

The API container runs `alembic upgrade head` before startup. The MQTT worker runs as a separate service. View its logs with:

```bash
docker compose logs -f telemetry-ingestor
```

## Register equipment and sensors first

The MQTT worker only accepts registered sensor codes. Use Swagger or the REST API:

1. `POST /api/v1/equipment` to register a motor or pump.
2. `POST /api/v1/equipment/{id}/sensors` to register sensors.
3. Keep each sensor's configured unit exactly aligned with the device payload.

Example motor sensor:
- Sensor code: `MTR-001-TEMP`
- Measurement type: `temperature`
- Unit: `degC`

## MQTT topic and payload contract

Subscribe pattern:

`plantpulse/v1/+/telemetry`

Each sensor publishes to its own topic:

`plantpulse/v1/{sensor_code}/telemetry`

Example JSON payload:

```json
{
  "event_id": "device-serial-001-000045",
  "timestamp": "2026-12-04T10:15:00Z",
  "value": 64.2,
  "unit": "degC"
}
```

Requirements:
- `event_id` must be stable and unique per measurement. Reuse it when retrying the same reading.
- `timestamp` must be ISO-8601 with a timezone.
- `value` must be a finite number.
- `unit` must exactly match the registered sensor unit.
- The sensor code is taken from the topic and must already exist in PlantPulse.
- Publish at QoS 1. The ingestion worker subscribes at QoS 1.

The worker uses a stable MQTT client ID, a persistent MQTT 3.1.1 session, and manual acknowledgements. A message is acknowledged after its database transaction commits. Invalid messages are logged and acknowledged so a malformed payload cannot block the queue; transient database failures are logged and cause the worker to disconnect without acknowledging, allowing QoS 1 redelivery. Duplicate event IDs are safely ignored by the database unique constraint.

## Send a test message from the edge publisher

The included publisher is a small example for a gateway or development laptop. It sends one reading; it is not a production hardware driver.

Install its dependency:

```bash
cd backend/edge
python -m venv .venv
# Windows: .venv\\Scripts\\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
```

After registering sensor `MTR-001-TEMP` with unit `degC`, publish:

```bash
python publish_sample.py --sensor-code MTR-001-TEMP --value 64.2 --unit degC
```

If the publisher runs on another computer, set `--host` to the reachable broker address. The example publishes a single test reading and uses a generated event ID.

## CSV telemetry remains supported

Required CSV columns:

`event_id,sensor_code,timestamp,value,unit`

Upload using `POST /api/v1/telemetry/upload-csv` with multipart field `file`. CSV uploads are limited to 10 MB and 50,000 rows.

Read stored data using:

`GET /api/v1/equipment/{id}/readings`

Optional query parameters: `start`, `end`, `limit`, and `offset`.

## Tests

Use Python 3.12:

```bash
cd backend
python -m venv .venv
# Windows: .venv\\Scripts\\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements-dev.txt
PYTHONPATH=. pytest -q
```

Tests use an isolated SQLite database. PostgreSQL and broker integration testing is still required before production deployment. GitHub Actions runs the backend tests on pushes and pull requests that change backend files.

## Security and deployment warning

The checked-in Mosquitto configuration is for local development only:
- Anonymous MQTT access is enabled.
- Port 1883 is unencrypted.
- Do not expose this broker to the public internet or a production factory network.

Before real equipment is connected, configure TLS, per-device credentials, topic ACLs, broker firewall/network segmentation, secret rotation, and monitoring. Use unique client identities per gateway/device. Review retention and message-expiry policy against the plant's data requirements. Edge devices should buffer locally during WAN/cloud outages and replay using the original event IDs.

The current publisher is a protocol example, not an OPC-UA/PLC driver. Any industrial protocol adapter must be read-only by default and validated with the equipment vendor and plant OT/security team.

## Current limitations

- Single-factory prototype; authentication, user roles, and multi-tenant isolation are not implemented.
- The MQTT development broker currently allows anonymous connections; production security configuration is not included.
- This milestone does not yet include a durable edge-side disk queue, OPC-UA connector, MQTT TLS provisioning, broker ACLs, or per-device identity management.
- Synthetic examples are for pipeline testing only and are not real industrial measurements or model-training data.
- PlantPulse is monitoring and decision support only. It does not write to PLCs or control machinery.

## Roadmap

- [x] M1.1 — FastAPI/PostgreSQL foundation, equipment and sensor registry
- [x] M1.2 — CSV telemetry ingestion, validation, deduplication, and readings API
- [x] M1.3 — Alembic baseline, idempotent writes, and automated API tests added
- [x] M2.1 — MQTT broker, QoS 1 ingestion worker, and edge publisher example
- [ ] M2.2 — Authenticated TLS broker, per-device ACLs, edge buffering, and integration tests
- [ ] M2.3 — OPC-UA read-only gateway and connectivity monitoring
- [ ] M3 — Baseline anomaly detection for motors and pumps
- [ ] M4 — Maintenance knowledge base and cited RAG assistant
- [ ] M5 — Work orders, analytics, and cloud + factory deployment

## Safety

PlantPulse AI is decision support, not a safety instrument. Maintenance recommendations require qualified human review. No automatic machine shutdown or control commands are sent.
