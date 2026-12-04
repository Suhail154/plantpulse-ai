# PlantPulse AI

Industrial monitoring and predictive maintenance for electric motors and pumps.

**Detect problems early. Understand failures. Reduce downtime.**

## Current milestone: M2.2 — Secure live telemetry and edge buffering

PlantPulse accepts CSV telemetry and live MQTT readings. The MQTT worker validates messages and stores them in PostgreSQL using event-ID deduplication. M2.2 adds an optional TLS/authenticated broker profile and a durable SQLite queue on the edge publisher.

## Run locally (development)

1. Install Docker Desktop / Docker Engine with the Compose plugin.
2. Clone the repository and enter its directory.
3. Copy `.env.example` to `.env`.
4. Start the development stack:

```bash
docker compose up --build
```

Services:
- FastAPI: http://localhost:8000
- Swagger docs: http://localhost:8000/docs
- Health check: http://localhost:8000/health
- MQTT broker: `localhost:1883` (development only; anonymous and unencrypted)
- PostgreSQL: `localhost:5432`

The API container runs `alembic upgrade head` before startup. The MQTT worker runs separately:

```bash
docker compose logs -f telemetry-ingestor
```

## Register equipment and sensors first

The MQTT worker only accepts registered sensor codes. Use Swagger or the REST API:

1. `POST /api/v1/equipment` to register a motor or pump.
2. `POST /api/v1/equipment/{equipment_id}/sensors` to register sensors.
3. Keep each sensor's configured unit exactly aligned with the device payload.

Example motor sensor:
- Sensor code: `MTR-001-TEMP`
- Measurement type: `temperature`
- Unit: `degC`

## MQTT topic and payload contract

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
- The sensor code in the topic must already exist in PlantPulse.
- Publish at QoS 1. The ingestion worker subscribes at QoS 1.

The worker uses a stable MQTT client ID, a persistent MQTT 3.1.1 session, and manual acknowledgements. A message is acknowledged only after its database transaction commits. Invalid messages are logged and acknowledged to avoid poison-message loops. Transient database failures cause the worker to disconnect without acknowledging, allowing QoS 1 redelivery. Duplicate event IDs are ignored by the database unique constraint.

## Edge publisher: durable local queue

The publisher writes each new reading to a local SQLite spool **before** connecting to MQTT. It removes a reading only after Paho confirms the QoS 1 publish (PUBACK). If the network or broker is unavailable, the event stays on disk and is retried on the next run. The same spool path must be retained across restarts.

Install the publisher dependency:

```bash
cd backend/edge
python -m venv .venv
# Windows: .venv\\Scripts\\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
```

Publish a sample (after registering sensor `MTR-001-TEMP` with unit `degC`):

```bash
python publish_sample.py --sensor-code MTR-001-TEMP --value 64.2 --unit degC
```

Useful options:
- `--spool-db`: persistent SQLite queue path (default: `plantpulse-edge-spool.sqlite3`).
- `--max-spool-mb`: disk limit (default: 512 MB). When full, the publisher fails without deleting queued events; alert an operator and preserve the spool.
- `--max-events`: maximum queued events sent per run.
- `--attempts`: retry attempts in the current run.

The spool is a local delivery buffer, not a substitute for backups, disk monitoring, or a managed gateway. Protect the spool file because it contains operational telemetry. Provision adequate disk space and monitor pending queue count and disk usage. Do not delete the spool to resolve a connectivity problem.

## Secure MQTT deployment profile (TLS + password + topic ACL)

The default Compose stack is intentionally for local development only. To test the authenticated TLS profile, prepare a private deployment directory. Do not commit anything under `secrets/`; it is ignored by Git.

Expected private files:

```text
secrets/mosquitto/
  passwords
  certs/
    ca.crt
    server.crt
    server.key
```

Use certificates issued by your organization's trusted CA. The broker certificate must contain the broker DNS name (normally `mqtt` for Compose clients) in its Subject Alternative Name. Keep the CA private key offline and never copy it to the broker or edge device. The broker private key should be readable only by the broker process.

Create the password file using the Mosquitto utility (for example, from a trusted Mosquitto 2 environment):

```bash
mkdir -p secrets/mosquitto/certs
# Copy your CA certificate, broker certificate, and broker private key into certs/.
# Create the first account; -c creates/replaces the password file.
mosquitto_passwd -c secrets/mosquitto/passwords plantpulse-ingestor
# Add one account per sensor identity. The username must equal the sensor_code.
mosquitto_passwd secrets/mosquitto/passwords MTR-001-TEMP
```

Set these values in the local `.env` file (use strong unique passwords):

```dotenv
PLANTPULSE_INGESTOR_USERNAME=plantpulse-ingestor
PLANTPULSE_INGESTOR_PASSWORD=replace-with-a-long-random-secret
```

The checked-in `infrastructure/mosquitto/acl.example` allows the ingestion account to read telemetry topics and each device username to write only to `plantpulse/v1/{its-username}/telemetry`. Review this policy against your naming convention and OT security requirements before deployment.

Start the secure profile:

```bash
docker compose -f docker-compose.yml -f docker-compose.secure.yml up --build
```

The secure profile listens on TLS port `8883`. The ingestion worker validates the broker certificate using the mounted CA file. It uses password authentication and does not disable certificate verification. The edge publisher can use TLS and credentials via environment variables:

```bash
# Set these in the gateway's protected service environment, not in source control.
export PLANTPULSE_MQTT_USERNAME=MTR-001-TEMP
export PLANTPULSE_MQTT_PASSWORD='your-device-specific-secret'
export PLANTPULSE_MQTT_HOST=your-broker-hostname
export PLANTPULSE_MQTT_PORT=8883
export PLANTPULSE_MQTT_CA_CERT=/etc/plantpulse/certs/ca.crt
export PLANTPULSE_SPOOL_DB=/var/lib/plantpulse/edge-spool.sqlite3

python publish_sample.py --sensor-code MTR-001-TEMP --value 64.2 --unit degC
```

If mutual TLS is required by the plant, provision a unique client certificate and key for each gateway and set `PLANTPULSE_MQTT_CLIENT_CERT` and `PLANTPULSE_MQTT_CLIENT_KEY` on the edge publisher. The broker example currently uses TLS server authentication plus per-device passwords; client-certificate enforcement must be explicitly configured and tested with your PKI.

Security checklist before any real factory connection:
- Replace example certificates and passwords with organization-managed credentials.
- Restrict broker ingress to trusted factory/VPN networks; do not expose it publicly.
- Use unique device accounts, least-privilege ACLs, credential rotation, and secure secret storage.
- Restrict file permissions on private keys, password files, and edge spool storage.
- Set disk quotas/alerts and test edge recovery after power loss and WAN outages.
- Coordinate certificate lifecycle, firewall rules, retention, incident response, and monitoring with OT/security teams.

## CSV telemetry remains supported

Required CSV columns:

`event_id,sensor_code,timestamp,value,unit`

Upload using `POST /api/v1/telemetry/upload-csv` with multipart field `file`. CSV uploads are limited to 10 MB and 50,000 rows.

Read stored data using:

`GET /api/v1/equipment/{equipment_id}/readings`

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

Tests use an isolated SQLite database. The edge-spool tests verify persistence across process-style reopen, duplicate enqueue handling, and retaining events until explicit acknowledgement. A full Docker-based Mosquitto + PostgreSQL fault-injection test is still required before production rollout.

## Current limitations

- Single-factory prototype; application authentication, user roles, and multi-tenant isolation are not implemented.
- The default development broker allows anonymous access on unencrypted port 1883. Never use it on a production factory network.
- Secure Compose is a deployment template; certificate issuance, secret provisioning, firewall configuration, and security review remain deployment responsibilities.
- Edge buffering is at-least-once delivery. The stable event ID and database uniqueness constraint make duplicate delivery safe; it is not an end-to-end exactly-once guarantee.
- No live physical sensor, OPC-UA device, or PLC has been connected or validated.
- Synthetic examples are for pipeline testing only and are not real industrial measurements or model-training data.
- PlantPulse is monitoring and decision support only. It does not write to PLCs or control machinery.

## Roadmap

- [x] M1.1 — FastAPI/PostgreSQL foundation, equipment and sensor registry
- [x] M1.2 — CSV telemetry ingestion, validation, deduplication, and readings API
- [x] M1.3 — Alembic baseline, idempotent writes, and automated API tests added
- [x] M2.1 — MQTT broker, QoS 1 ingestion worker, and edge publisher example
- [x] M2.2 — TLS/authentication configuration, per-device ACL template, durable edge spool, and spool tests
- [ ] M2.3 — OPC-UA read-only gateway and connectivity monitoring
- [ ] M3 — Baseline anomaly detection for motors and pumps
- [ ] M4 — Maintenance knowledge base and cited RAG assistant
- [ ] M5 — Work orders, analytics, and cloud + factory deployment

## Safety

PlantPulse AI is decision support, not a safety instrument. Maintenance recommendations require qualified human review. No automatic machine shutdown or control commands are sent.
