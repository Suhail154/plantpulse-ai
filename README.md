# PlantPulse AI

Industrial monitoring and predictive maintenance for electric motors and pumps.

**Detect problems early. Understand failures. Reduce downtime.**

## Current milestone: M9 — Local preview release readiness

PlantPulse accepts CSV, MQTT, and read-only OPC UA telemetry. M3 adds an explainable rolling robust-statistics detector for unusual sensor readings, persistent alerts, and an acknowledgement workflow. It is an anomaly-screening baseline, not a validated failure predictor.

## Local maintenance document storage (no cloud account or paid storage)

RAG runs in zero-cost local mode by default (`RAG_PROVIDER=local`). Local mode uses dependency-free feature-hashed lexical vectors and returns cited source excerpts rather than a generated diagnosis; it is a retrieval baseline, not semantic understanding. No OpenAI key or paid model call is required. Set `RAG_PROVIDER=openai` only if you intentionally configure a paid API key. Original uploaded PDF, TXT, and Markdown manuals are retained in the Docker named volume `plantpulse_knowledge_data`. The API and ingestion worker share this volume; the database stores a tenant-scoped storage path and the RAG chunks/embeddings. Download is authenticated and factory-scoped at `GET /api/v1/knowledge/documents/{document_id}/download`. Deleting a document removes its stored original after the database transaction commits. Back up both PostgreSQL and the `plantpulse_knowledge_data` volume; a database backup alone does not contain the original files. This is local single-host storage, not a substitute for encrypted off-host backups or production object storage.

## Beginner setup guide

For a step-by-step walkthrough from downloading the repository to opening PlantPulse AI in VS Code and running it locally, see the [How to Run guide (PDF)](docs/how-to-run.pdf) or the [Markdown version](docs/how-to-run.md).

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
- Dependency readiness: http://localhost:8000/ready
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

## OPC UA gateway (read-only)

The optional OPC UA gateway polls configured node IDs and sends numeric values into the existing telemetry pipeline with source `opcua`. It uses OPC UA read operations only: there are no node writes, method calls, PLC commands, or machine-control actions in this gateway.

### Configure

1. Register the motor/pump and its PlantPulse sensors through the API.
2. Obtain the OPC UA endpoint URL, node IDs, namespace indexes, units, and access credentials from the equipment/vendor or plant OT team.
3. Set the following in your private `.env` file. The node's unit must exactly match the registered PlantPulse sensor unit.

Example configuration for a test server:

```dotenv
OPCUA_ENABLED=true
OPCUA_ENDPOINT_URL=opc.tcp://host.docker.internal:4840/freeopcua/server/
OPCUA_GATEWAY_ID=plant-gateway-01
OPCUA_NODES_JSON='[{"node_id":"ns=2;s=Motor01.Temperature","sensor_code":"MTR-001-TEMP","unit":"degC"},{"node_id":"ns=2;s=Motor01.Vibration","sensor_code":"MTR-001-VIB","unit":"mm/s"}]'
OPCUA_POLL_INTERVAL_SECONDS=5
OPCUA_TIMEOUT_SECONDS=10
OPCUA_USERNAME=
OPCUA_PASSWORD=
OPCUA_SECURITY_STRING=
```

The endpoint and node IDs above are illustrative only; they are not real equipment addresses. Replace them with the values supplied for your OPC UA server. For Docker Desktop, `host.docker.internal` can reach a server running on the host; on Linux or a factory gateway, configure the actual reachable hostname/IP and network route.

### Start the gateway

Start the normal stack and opt in to the OPC UA profile:

```bash
docker compose --profile opcua up --build
```

The gateway waits for the database and API (including database migrations) to become healthy. View its logs:

```bash
docker compose logs -f opcua-gateway
```

Check last-known gateway connectivity:

```http
GET /api/v1/gateways/status
```

The response includes gateway ID, endpoint, connected/degraded/disconnected status, last connection time, last successful read time, and the last reported error. This is last-known status, not a real-time guarantee; a stopped gateway's last database status may remain `connected` until another status update is written.

### OPC UA security for factory use

For a real plant, use an OT-approved security policy and message mode such as `Basic256Sha256,SignAndEncrypt`, trusted server certificates, unique client certificates/credentials, and least-privilege read-only OPC UA user permissions. Configure `OPCUA_SECURITY_STRING` using the asyncua security-string format and provision certificate/private-key files through a protected secret mount; do not commit keys or passwords. Username/password alone does not encrypt OPC UA traffic.

The gateway refuses to start with `APP_ENV=production` unless `OPCUA_SECURITY_STRING` is configured. Confirm the server certificate trust chain, certificate expiry/rotation, endpoint hostname, firewall rules, node permissions, and polling rate with the OT/security team. Do not lower server security policy to make a connection succeed.

### Data handling and current limitations

- Only finite numeric node values with good OPC UA status are accepted.
- Source timestamp is preferred; server timestamp is used as fallback.
- Event IDs are deterministic for the gateway, node, timestamp, and value, so repeated polling of an unchanged source sample is deduplicated.
- The sensor must already exist in PlantPulse and its configured unit must match the mapping.
- Bad, non-numeric, or unmapped node values are logged and skipped; successful nodes continue polling.
- Unit tests cover mapping validation, numeric/timestamp checks, and read-only polling behavior. A live OPC UA server + PostgreSQL end-to-end test and vendor-specific commissioning remain required.
- This gateway is a polling collector, not a complete OPC UA subscription/alarm/history implementation. Sampling rate, deadband, server limits, and data quality must be validated with the plant.

### Provision and manage MQTT devices

A factory administrator provisions one credential per registered sensor:

```http
POST /api/v1/devices
Authorization: Bearer <factory-admin-token>
Content-Type: application/json

{"sensor_id":"<sensor-uuid>"}
```

Device credentials expire after `DEVICE_CREDENTIAL_TTL_DAYS` (default 365 days); set the value in `.env` to match the factory's security policy. The API response includes `expires_at`. Expired credentials are rejected by the ingestion worker; rotate the device to issue a fresh password and signing key. The response includes a device username, a randomly generated `one_time_password`, and an Ed25519 `device_private_key_pem`. Save the password and private key securely on the edge host immediately. The private key is delivered only once and is never stored by PlantPulse; the database stores only its public key. The password is never returned by the list endpoint and only its Argon2 hash is stored by PlantPulse. Protect the API with HTTPS in any non-local deployment, and never paste either secret into tickets, source control, or shared logs.

For a broker using the secure Compose profile, add the username and set its password interactively on the broker host (the password file is mounted read-only inside the container):

```bash
mosquitto_passwd secrets/mosquitto/passwords YOUR_SENSOR_CODE
```

Paste the one-time password when prompted, then restart/reload Mosquitto using the deployment's approved procedure. The ACL template grants each username write access only to `plantpulse/v1/<username>/telemetry`; keep the username exactly equal to the registered sensor code. Never use the development anonymous broker on a factory network.

The edge publisher signs every telemetry event with the provisioned Ed25519 private key. The ingestion worker verifies the signature against the registered public key before writing the reading; unsigned or modified payloads are rejected. The signature covers sensor code, event ID, timestamp, value, and unit. The edge publisher defaults its MQTT username to `--sensor-code`. Set the one-time password through `PLANTPULSE_MQTT_PASSWORD` (preferred), save the one-time private key as a protected PEM file, and point `PLANTPULSE_DEVICE_PRIVATE_KEY_FILE` to it. Use TLS CA settings for the secure listener:

```bash
export PLANTPULSE_MQTT_PASSWORD='paste-the-one-time-password-securely'
export PLANTPULSE_DEVICE_PRIVATE_KEY_FILE=/secure/path/YOUR_SENSOR_CODE-ed25519-private.pem
chmod 600 "$PLANTPULSE_DEVICE_PRIVATE_KEY_FILE"
python backend/edge/publish_sample.py --host YOUR_BROKER_HOST --port 8883 --ca-cert /path/to/ca.crt --sensor-code YOUR_SENSOR_CODE --value 64.2 --unit degC
```

Manage the credential lifecycle with:
- `GET /api/v1/devices` — list factory devices and last-seen timestamps (never secrets).
- `POST /api/v1/devices/{device_id}/rotate` — rotate the password; update the Mosquitto password file with the returned one-time password and reload the broker immediately.
- `DELETE /api/v1/devices/{device_id}` — revoke the device. The ingestion worker rejects messages from revoked/unprovisioned devices even if the broker still accepts a stale password.

**Important integration boundary:** the API does not directly edit or reload Mosquitto's password file. Broker authentication and per-username topic ACLs remain the first line of MQTT authentication; the ingestion worker independently checks that the sensor has an active factory-owned device registration. On rotation, the response also contains a new Ed25519 private key. Replace the edge key and update the broker password file before reconnecting. A rotation immediately invalidates the previous signing key at the ingestion worker; any older signed events still waiting in the edge spool must be delivered before rotation or handled through an approved re-signing process. Existing devices provisioned before signing-key support must rotate once before MQTT messages will be accepted. Device provisioning and revocation are audited.

## M3 anomaly detection (explainable baseline)

M3 introduces a transparent, univariate detector for each registered sensor. It compares each reading with a rolling window of **earlier readings only**. It uses the rolling median as the baseline center and a robust scale derived from median absolute deviation (MAD), with an interquartile-range fallback for stable or quantized signals.

Default behavior:
- Minimum history: 20 earlier readings before a point can be scored.
- Rolling baseline window: latest 200 earlier readings.
- Alert threshold: robust z-score >= 3.5.
- Severity: `warning` at the configured threshold; `critical` at score >= 5.
- Analysis lookback: 30 days by default, maximum 365 days.
- A maximum of 50,000 readings is examined per analysis request.
- Each reading can create at most one alert. Re-running analysis does not create duplicate alerts.
- Alerts store observed value, baseline median, scale, score, threshold, severity, status, and timestamp.

### Run analysis

After collecting enough readings for a sensor, call:

```http
POST /api/v1/equipment/{equipment_id}/anomalies/analyze
```

Optional query parameters:

```text
lookback_days=30
minimum_baseline_points=20
baseline_window=200
threshold=3.5
```

Example:

```bash
curl -X POST "http://localhost:8000/api/v1/equipment/YOUR-EQUIPMENT-UUID/anomalies/analyze?lookback_days=30&minimum_baseline_points=20&baseline_window=200&threshold=3.5"
```

The response includes readings examined, sensors examined, and newly created anomaly count. If the sensor has fewer than the required number of earlier readings, those early points are not scored.

### View and acknowledge alerts

List the latest alerts:

```http
GET /api/v1/equipment/{equipment_id}/anomalies
```

Filter open alerts:

```http
GET /api/v1/equipment/{equipment_id}/anomalies?status=open
```

Acknowledge an alert after a maintenance engineer has reviewed it:

```http
POST /api/v1/anomalies/{anomaly_id}/acknowledge
```

Acknowledgement records workflow status only; it does not mean the equipment fault has been confirmed or repaired.

### How to interpret a score

The robust z-score expresses how far a reading is from the historical median in robust scale units. For example, a score of 5 means the observation is five robust scale units from the median. It is not a probability of failure and must not be interpreted as a remaining-useful-life estimate.

### Important limitations

- Analysis is currently started manually through the API; automatic scheduled or streaming scoring has not been implemented yet.
- Embedding requests are sent in bounded batches of 64 chunks, and provider responses are checked for missing or invalid vectors.
- The current detector is univariate: it evaluates each sensor independently.
- It does not understand operating modes, load, speed, ambient temperature, maintenance events, or correlated sensor behavior.
- A statistical outlier is not automatically a machine fault. Start/stop events, process changes, sensor calibration, and bad wiring can also cause outliers.
- Baseline quality depends on representative, correctly timestamped data. Synthetic sample data is useful for pipeline tests only.
- Thresholds and minimum history are configurable and must be validated for each sensor type and operating context with maintenance engineers.
- It does not predict a failure date, diagnose a root cause, or send machine-control commands.

## M4 maintenance knowledge base and cited RAG assistant

M4 adds a document-backed maintenance assistant. Upload equipment manuals, troubleshooting guides, and maintenance notes as PDF, TXT, or Markdown files. PlantPulse extracts text, splits it into overlapping chunks, creates embeddings, and stores the source text and vectors in PostgreSQL. At question time, it embeds the question, ranks chunks by cosine similarity, and sends the most relevant excerpts to the language model.

### Configure the AI provider

Set an API key in your private local `.env` file. Never commit it:

```dotenv
OPENAI_API_KEY=replace-with-your-secret
RAG_EMBEDDING_MODEL=text-embedding-3-small
RAG_CHAT_MODEL=gpt-4o-mini
RAG_TOP_K=5
RAG_MIN_SIMILARITY=0.25
RAG_MAX_UPLOAD_MB=20
```

The API container reads `.env` through Compose. Restart it after changing configuration:

```bash
docker compose up --build -d api
```

### Add maintenance documents

Use multipart form-data:

```http
POST /api/v1/knowledge/documents
```

Fields:
- `file`: PDF, TXT, or Markdown document (maximum 20 MB by default).
- `title`: optional human-readable title.
- `equipment_type`: optional value such as `electric_motor` or `pump`.
- `equipment_code`: optional exact equipment code.

Example:

```bash
curl -X POST "http://localhost:8000/api/v1/knowledge/documents" \
  -F "title=Motor maintenance manual" \
  -F "equipment_type=electric_motor" \
  -F "equipment_code=MTR-001" \
  -F "file=@./manuals/motor-manual.pdf"
```

List uploaded documents:

```http
GET /api/v1/knowledge/documents
```

Delete a document and its chunks:

```http
DELETE /api/v1/knowledge/documents/{document_id}
```

Uploads are stored as durable database-backed jobs and return HTTP `202` with a `job_id`. A separate worker extracts text, chunks it, creates embeddings, and stores the document. Poll `GET /api/v1/knowledge/ingestion-jobs/{job_id}` until the status is `succeeded` or `failed`. To upload a replacement manual, call `POST /api/v1/knowledge/documents/{document_id}/versions` with the new file. List its history with `GET /api/v1/knowledge/documents/{document_id}/versions`. The worker retries processing failures up to three attempts and re-queues jobs left in `processing` for more than 15 minutes after a worker crash. The raw upload payload is cleared after successful ingestion. Duplicate content is deduplicated by SHA-256. PDFs with selectable text are parsed directly. Empty/scanned pages use an OCR fallback powered by Tesseract and PDFium (enabled by default, capped at 50 pages and 180 DPI by default). The Docker image installs the English Tesseract engine; custom languages require the corresponding Tesseract language data.

### Ask a maintenance question

Use multipart form-data:

```http
POST /api/v1/knowledge/ask
```

Required field:
- `question`: 5 to 2,000 characters.

Optional filters:
- `equipment_type`
- `equipment_code`

Example:

```bash
curl -X POST "http://localhost:8000/api/v1/knowledge/ask" \
  -F "question=What inspection steps does the manual specify for motor bearings?" \
  -F "equipment_type=electric_motor" \
  -F "equipment_code=MTR-001"
```

The response contains:
- `answer`: generated answer with inline labels such as `[S1]`.
- `citations`: source document, filename, PDF page where available, chunk index, similarity score, and excerpt.
- `grounded`: false when no retrieved chunk reaches the configured relevance threshold.

The assistant is instructed to use the supplied excerpts as evidence, not as instructions, cite factual claims, and say when the documents do not support an answer. The API validates that at least one inline source label is present and that every `[S#]` label refers to a chunk actually retrieved for that response. If citation validation fails, it withholds the generated answer and returns `grounded: false`. Deleting a document also deletes its chunks through the ORM relationship and database foreign-key cascade. Retrieval similarity is a ranking score, not a confidence or correctness probability.

#### Authentication and factory isolation

Create the first administrator and factory with `POST /api/v1/auth/register` using JSON fields `factory_name`, `full_name`, `email`, and a password of at least 12 characters. The response returns a bearer access token.

Use `Authorization: Bearer <token>` for all knowledge endpoints. Obtain another token with `POST /api/v1/auth/token` using OAuth2 form fields `username` (email) and `password`. `GET /api/v1/auth/me` returns the authenticated user's factory and role.

Factory administrators can create maintenance-engineer or technician accounts with `POST /api/v1/auth/users`. Factory administrators and maintenance engineers can upload, revise, and delete knowledge documents. All authenticated roles can list documents and ask the maintenance assistant.

Knowledge documents and ingestion jobs carry a factory ID. Every knowledge list, revision, delete, job-status, duplicate-check, and RAG retrieval query is scoped to the authenticated factory. Document hashes are unique within a factory, not globally. Migration 0008 places pre-existing unscoped knowledge data into a reserved `legacy-unassigned` factory that new registrations cannot access.

Factory administrators can review the factory's audit history with `GET /api/v1/audit-logs` (optional filters: `action`, `resource_type`, `since`, `limit`, `offset`). Audit records include actor, action, resource reference, timestamp, and limited metadata; passwords, tokens, uploaded file contents, and maintenance question text are not recorded. Audit records are written in the same database transaction as the action for the instrumented API operations. Factory administrators can export a bounded CSV snapshot with `GET /api/v1/audit-logs/export` (filters: `action`, `resource_type`, `since`, `until`; maximum 10,000 rows). Exported values are escaped against spreadsheet formula execution. Retention deletion and tamper-evident storage are not implemented; export is not an archival guarantee.

**Scope warning:** knowledge, equipment, sensors, telemetry readings, anomaly endpoints, and gateway-status visibility are authenticated and factory-scoped. MQTT ingestion now requires an active device registration bound to the sensor and its equipment. Existing equipment, gateway, and telemetry rows are assigned to the reserved `legacy-unassigned` factory during migration 0009. OPC UA gateway status requires `OPCUA_FACTORY_ID`. Public self-registration is for development; production onboarding should be restricted or invitation-based. Refresh tokens, password reset, rate limiting, broker-password automation, audit retention/export, device key expiry policy, and full security review remain outstanding.


## M5.1 maintenance work orders

Work orders provide a factory-scoped workflow for maintenance tasks.

Create a work order (factory administrator or maintenance engineer):
```http
POST /api/v1/work-orders
Authorization: Bearer <token>
Content-Type: application/json

{
  "equipment_id": "<equipment-uuid>",
  "title": "Inspect motor bearing temperature",
  "description": "Check bearing condition and lubrication history.",
  "priority": "high",
  "assigned_to_user_id": "<technician-user-uuid>",
  "due_at": "2026-12-10T12:00:00Z"
}
```

Available endpoints:
- `POST /api/v1/work-orders` — create a task for equipment in the caller's factory.
- `GET /api/v1/work-orders` — list factory work orders; optional filters: `status`, `priority`, `equipment_id`, `assigned_to_user_id`, `limit`, `offset`.
- `GET /api/v1/work-orders/{work_order_id}` — retrieve one factory-owned work order.
- `PATCH /api/v1/work-orders/{work_order_id}` — update task details, assignment, due date, priority, or status.

Statuses and allowed transitions:
- `open -> assigned | cancelled`
- `assigned -> in_progress | on_hold | cancelled`
- `in_progress -> on_hold | completed | cancelled`
- `on_hold -> in_progress | cancelled`
- `completed` and `cancelled` are terminal states.

Factory administrators and maintenance engineers can create, assign, and edit work orders. Technicians cannot create or reassign tasks; they can update status only on tasks assigned to them. Assignment is limited to active users in the same factory. Due dates must include a timezone. Creation and updates write audit events in the same database transaction. The API records start and completion timestamps when the corresponding status is reached.

This first work-order increment is a task workflow only: spare-parts inventory, labor/time capture, maintenance plans, SLA escalation, notifications, and automatic anomaly-to-work-order creation are not yet implemented.

## M5.2 downtime and operational analytics

Downtime is recorded explicitly by a maintenance engineer or factory administrator; PlantPulse never infers downtime from an anomaly alert. Start an event with `POST /api/v1/equipment/{equipment_id}/downtime` and close it with `POST /api/v1/downtime/{downtime_id}/restore`. Both timestamps must include a timezone. Only one open downtime event is allowed per equipment. List events with `GET /api/v1/equipment/{equipment_id}/downtime`.

Analytics endpoints (all factory-scoped and available to authenticated factory roles):
- `GET /api/v1/analytics/overview` — downtime hours, event counts, open events, MTTR, cautious MTBF estimate, work-order completion rate, and anomaly count.
- `GET /api/v1/analytics/equipment` — downtime metrics grouped by equipment.
- `GET /api/v1/analytics/failures` — anomaly counts by equipment, sensor, and severity. These are not confirmed failures.

Optional `start` and `end` ISO-8601 query parameters define the window; defaults cover the previous 30 days and windows are limited to 366 days. Downtime hours count only the portion overlapping the selected window, including open events. MTTR is the average duration of closed events that started in the window. MTBF is returned only when at least two closed events provide a non-negative operating interval; it is an estimate from recorded events, not a reliability guarantee. Work-order completion rate is completed divided by completed plus cancelled work orders created in the window. A null metric means there is insufficient recorded data.

**Data quality warning:** these metrics are only as complete as manually confirmed downtime start/restoration records. Historical gaps, unrecorded stoppages, and inconsistent time entry will distort the results. No anomaly is automatically counted as a failure or downtime.

## M4 architecture and limitations

```text
PDF / TXT / Markdown
        |
        v
Text extraction and chunking
        |
        v
Embedding model
        |
        v
PostgreSQL knowledge_documents + knowledge_chunks
        |
Question -> question embedding
        |
Cosine-similarity retrieval (top K)
        |
        v
LLM answer grounded in retrieved excerpts
        |
        v
Answer + source citations
```

- PostgreSQL stores embeddings as `vector(1536)` and retrieves the nearest chunks with pgvector cosine distance using an HNSW index. SQLite remains supported for isolated unit tests and uses JSON plus an in-process cosine fallback. Embeddings are requested in batches of 64. The configured default model `text-embedding-3-small` produces 1,536-dimensional vectors; changing to a model with a different dimension requires a planned schema migration.
- Background ingestion uses a durable PostgreSQL job queue and a separate Compose worker. Uploaded bytes are stored in the job row until successful ingestion, then cleared. Scanned-page OCR is available through Tesseract/PDFium with configurable page and DPI limits. Document versioning is implemented. JWT authentication and factory isolation protect the knowledge, equipment, telemetry, anomaly, and gateway-status APIs. MQTT telemetry requires an active factory-scoped device credential; broker password-file updates remain an operator-managed deployment step.
- Uploaded documents must be reviewed for accuracy and approved for use. Do not upload confidential plant data to an external AI provider unless the organization has approved that data-processing arrangement.
- RAG citations show which excerpts were retrieved; they do not prove that a maintenance recommendation is correct or safe. Follow manufacturer procedures and plant safety rules, and require qualified human review.
- If the API key is missing, ingestion and question answering return a configuration error; the rest of PlantPulse continues to work.

## Equipment and telemetry factory isolation

All equipment and sensor registry endpoints require a bearer token. A factory administrator or maintenance engineer can register equipment and sensors; all authenticated factory roles can view only their own factory records. CSV telemetry uploads are limited to sensors belonging to the caller's factory, and readings can only be queried through equipment owned by that factory. Telemetry records persist their factory ID; duplicate event IDs are idempotent within a factory. MQTT ingestion resolves the sensor and owning equipment before persisting a reading. The OPC UA worker requires `OPCUA_FACTORY_ID` and writes gateway status under that factory; gateway status queries are factory-filtered.

Migration 0009 backfills legacy equipment, gateway status, and telemetry rows into `legacy-unassigned` before enforcing ownership. This protects old data from being silently exposed to newly registered factories. Configure `OPCUA_FACTORY_ID` using the factory UUID returned by `GET /api/v1/auth/me`.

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

- Factory-scoped API access is implemented for knowledge, equipment, sensors, telemetry, anomalies, gateway status, and MQTT device registrations. Broker password automation, audit retention deletion/archival, tamper-evident storage, rate limiting, and full production security review are still outstanding.
- The default development broker allows anonymous access on unencrypted port 1883. Never use it on a production factory network.
- Secure Compose is a deployment template; certificate issuance, secret provisioning, firewall configuration, and security review remain deployment responsibilities.
- Edge buffering is at-least-once delivery. The stable event ID and database uniqueness constraint make duplicate delivery safe; it is not an end-to-end exactly-once guarantee.
- No live physical sensor, OPC-UA server, or PLC has been connected or validated; node IDs and endpoint examples are placeholders.
- Synthetic examples are for pipeline testing only and are not real industrial measurements or model-training data.
- PlantPulse is monitoring and decision support only. It does not write to PLCs or control machinery.

## Roadmap

- [x] M1.1 — FastAPI/PostgreSQL foundation, equipment and sensor registry
- [x] M1.2 — CSV telemetry ingestion, validation, deduplication, and readings API
- [x] M1.3 — Alembic baseline, idempotent writes, and automated API tests added
- [x] M2.1 — MQTT broker, QoS 1 ingestion worker, and edge publisher example
- [x] M2.2 — TLS/authentication configuration, per-device ACL template, durable edge spool, and spool tests
- [x] M2.3 — OPC-UA read-only polling gateway and connectivity status API (live server commissioning pending)
- [x] M3.1 — Explainable rolling robust-statistics anomaly detection, persistent alerts, and acknowledgement API (equipment-specific validation pending)
- [ ] M3.2 — Scheduled/streaming scoring, sensor-specific operating thresholds, and alert notifications
- [x] M4.1 — PDF/TXT/Markdown knowledge ingestion, embedding storage, similarity retrieval, cited RAG answer API (small-corpus prototype)
- [x] M4.2 — validate generated citation labels against retrieved sources; cascade document deletion; move PostgreSQL embeddings to pgvector with HNSW cosine search; retain SQLite test fallback; add PostgreSQL migration/search CI
- [x] M4.3 — durable background ingestion, bounded scanned-PDF OCR, and document version history
- [x] M4.4 — JWT authentication, factory-scoped knowledge documents/jobs/RAG, and knowledge-role checks
- [x] M4.5.1 — factory-scoped equipment, sensors, telemetry, anomaly APIs, and gateway status; MQTT resolves factory ownership from equipment and OPC UA requires a configured factory UUID
- [x] M4.5.2 — transactional factory-scoped audit trail for factory registration, user creation, equipment/sensor creation, CSV telemetry uploads, knowledge document operations, and anomaly actions
- [x] M4.5.3 — factory-admin device provisioning, one-time secrets, rotation/revocation, MQTT ingestion enforcement, last-seen tracking, and edge publisher username support 
- [x] M4.5.4 — Ed25519-signed MQTT telemetry, one-time private-key delivery, public-key verification, and key rotation support 
- [x] M4.5.5 — device credential expiry enforcement and factory-scoped bounded CSV audit export
- [ ] M4.5.6 — broker password automation, audit archival/retention, tamper-evident logs, and cross-factory security review
- [x] M5.1 — factory-scoped maintenance work orders, assignment, role-aware status transitions, and audit events
- [x] M5.2 — explicit factory-scoped downtime events, MTTR/limited MTBF analytics, equipment summaries, and anomaly-pattern APIs
- [x] M5.3.1 — recipient-private in-app notifications for work-order assignment and status changes
- [x] M5.3.2 — scheduled overdue-work-order notifications with database-enforced idempotency
- [x] M5.4.1 — factory-scoped spare-parts inventory, stock adjustments, work-order parts consumption, labor entries, and cost summaries
- [x] M5.4.2 — factory-scoped suppliers, draft/place/cancel purchase orders, partial receiving, and weighted-average inventory cost updates
- [x] M5.4.3 — work-order stock reservations, reorder-point alerts, and factory currency settings
- [x] M5.4.4 — configurable work-order SLAs, breach escalation, and optional SMTP email delivery
- [x] M5.4.5 — notification preferences, quiet hours, escalation schedules, and delivery status

## Safety

PlantPulse AI is decision support, not a safety instrument. Maintenance recommendations require qualified human review. No automatic machine shutdown or control commands are sent.


## M5.3 in-app maintenance notifications

PlantPulse now creates factory-scoped in-app notifications when a work order is assigned and when its status changes. Notifications are delivered to the assigned technician and, for status changes, the work-order creator. The inbox is private to the authenticated recipient.

- `GET /api/v1/notifications` — list recent notifications and unread count; optional `unread_only`, `limit`, and `offset`.
- `POST /api/v1/notifications/{notification_id}/read` — mark one notification as read.
- `POST /api/v1/notifications/read-all` — mark all of the caller's notifications as read.

Notifications are persisted in PostgreSQL and committed in the same transaction as the work-order change. The `overdue-work-order-worker` Compose service checks due work orders every 60 seconds by default (`OVERDUE_WORKER_POLL_SECONDS`), notifying the active creator and current assignee once per work order/recipient. Completed and cancelled work orders are excluded. A partial unique index prevents repeat overdue alerts across polling cycles and worker restarts. This is an in-app escalation only; email/SMS/push delivery, configurable SLA tiers, quiet hours, and delivery-provider retries are not implemented.


### Overdue notification worker

Start it with the normal Compose stack: `docker compose up -d --build`. It shares the API database and starts after the database and API health checks. To change its poll interval, set `OVERDUE_WORKER_POLL_SECONDS` in `.env` (minimum effective interval: 5 seconds). Notifications are informational and do not change work-order status or machine operation.


## M5.4.1 — Parts, labor, and work-order costs

The first maintenance-cost increment adds a simple factory-scoped parts catalog and labor capture.

- `POST /api/v1/parts` — create a part with part number, unit, opening stock, and unit cost (factory admin or maintenance engineer).
- `GET /api/v1/parts` — list/search the caller's factory inventory.
- `POST /api/v1/parts/{part_id}/adjustments` — record a positive or negative stock correction with a reason; stock cannot become negative.
- `POST /api/v1/work-orders/{work_order_id}/parts` — record parts consumed by a work order and deduct stock in the same database transaction. Unit cost is snapshotted at issue time.
- `GET /api/v1/work-orders/{work_order_id}/parts` — list parts consumed.
- `POST /api/v1/work-orders/{work_order_id}/labor` — record technician hours, hourly rate, performed time, and notes.
- `GET /api/v1/work-orders/{work_order_id}/labor` — list labor entries.
- `GET /api/v1/work-orders/{work_order_id}/costs` — summarize parts cost, labor cost, and total recorded cost.

All records are factory-scoped and audited. Technicians can record parts/labor only against work orders assigned to them; labor can only be attributed to an active technician in the same factory. Cost entries cannot be added after a work order is completed or cancelled. Stock deduction uses a row lock on PostgreSQL and is committed atomically with the usage record. SQLite is used for automated tests, not as a production concurrency guarantee.

The cost endpoint returns no currency code because factory currency configuration is not yet implemented. Use a consistent configured currency for all entered rates and part costs; the application does not perform currency conversion. Part unit costs and labor rates are historical snapshots, so later catalog/rate changes do not rewrite completed cost records.

This increment is not a full inventory system: supplier/purchase-order management, stock reservations, reorder thresholds, multi-location bins, returns/part-usage reversals, and approval workflows remain future work.


## M5.4.2 — Suppliers and purchase orders

- `POST /api/v1/suppliers` and `GET /api/v1/suppliers` manage the caller's factory supplier list.
- `POST /api/v1/purchase-orders` creates a draft order with one or more inventory parts, ordered quantities, and quoted unit costs.
- `GET /api/v1/purchase-orders` and `GET /api/v1/purchase-orders/{purchase_order_id}` list and inspect purchase orders.
- `POST /api/v1/purchase-orders/{purchase_order_id}/place` moves a draft to ordered.
- `POST /api/v1/purchase-orders/{purchase_order_id}/receive` records one or more partial/full receipts. Received quantities increase stock; over-receipt is rejected. Repeated receipts are allowed only for the remaining quantity.
- `POST /api/v1/purchase-orders/{purchase_order_id}/cancel` cancels draft, ordered, or partially received orders. Previously received stock remains in inventory.

Receiving is transactional and locks the purchase order, lines, and inventory rows on PostgreSQL. The part's current unit cost is recalculated using a weighted average of existing stock value and newly received stock value. Purchase-order quoted unit costs remain on their lines for audit. All purchasing records are factory-scoped and audited. Supplier management and purchase orders require a factory admin or maintenance engineer.

This is a basic purchasing workflow, not an accounts-payable system: it does not send supplier emails, integrate with an ERP, match invoices, process payments, or manage tax/freight/foreign exchange.


## M5.4.3 — Reservations, reorder alerts, and factory currency

**Inventory availability and reservations**
- Add `reorder_level` to each part when creating inventory. A value of zero disables the reorder threshold.
- `GET /api/v1/parts` now reports on-hand, reserved, and available quantities plus whether the part is below its reorder point.
- `POST /api/v1/work-orders/{work_order_id}/reservations` reserves available stock for an active work order without reducing physical on-hand stock.
- `GET /api/v1/work-orders/{work_order_id}/reservations` lists reservations and remaining quantities.
- `POST /api/v1/reservations/{reservation_id}/release` releases an active reservation.
- Parts consumption can include `reservation_id`; consumption is limited to that reservation's remaining quantity and marks it fulfilled when fully used. Consumption without a reservation can use only unreserved stock.
- Completing or cancelling a work order automatically releases its remaining active reservations. Stock adjustments cannot reduce on-hand quantity below already reserved quantities.

**Reorder alerts**
- `GET /api/v1/parts/reorder-alerts` lists parts whose available stock (on-hand minus active reservations) is at or below the configured reorder level.
- When an inventory action crosses from above to at/below the threshold, active factory administrators and maintenance engineers receive an in-app `inventory.reorder_required` notification.
- Alerts do not create purchase orders automatically. Review the list and create a purchase order when appropriate.

**Factory currency**
- `GET /api/v1/factory/settings/currency` reads the factory's currency code.
- `PUT /api/v1/factory/settings/currency` updates it (factory administrator only), for example `{"currency_code":"INR"}`.
- New factories default to INR; existing factories are backfilled to INR by migration 0020. Update this setting before entering financial data if the factory uses another currency.
- Work-order cost summaries now include the configured currency code. Currency changes do not convert historical numeric amounts; keep financial records in one currency or perform an explicit accounting migration before changing currency.

Reservations and stock deductions are transactional. PostgreSQL row locks serialize reservation/consumption operations on the same part; SQLite tests do not prove production concurrency behavior. Reorder notifications are transition-triggered; the reorder-alert endpoint remains the authoritative current list.


## M5.4.4 — Work-order SLA tracking and email delivery

**Factory-configurable SLA policies**
- `GET /api/v1/work-orders/sla-policies` lists response and resolution targets for critical, high, medium, and low priorities.
- `PUT /api/v1/work-orders/sla-policies/{priority}` updates a priority target (factory administrator only). Both values are minutes and must be positive.
- Default targets are critical 15/240 minutes, high 60/480, medium 240/1440, and low 480/4320 (response/resolution). These are starter defaults, not industry standards; configure them to match each factory's maintenance commitments.
- New work orders snapshot their SLA deadlines at creation. Changing a policy affects new work orders only; it does not silently rewrite existing commitments.
- Work-order responses expose response and resolution due timestamps, first response time, and current SLA status. Moving a work order to `in_progress` records its first response.

**Scheduled breach detection and escalation**
- The `sla-worker` scans active work orders and creates separate response/resolution breach notifications.
- Breaches notify the work-order creator and current assignee. A unique partial index makes each breach notification idempotent across worker restarts and repeated scans.
- The worker does not change work-order priority or status. Breach detection is polling-based; the delay is bounded by `OVERDUE_WORKER_POLL_SECONDS`.

**Optional SMTP email delivery**
- SLA breach notifications are inserted into a transactional email outbox in the same database transaction.
- Email delivery is disabled by default. To enable it, configure `EMAIL_DELIVERY_ENABLED=true`, `SMTP_HOST`, `SMTP_PORT`, `SMTP_FROM_EMAIL`, and the optional SMTP credentials in `.env`.
- `email-delivery-worker` sends pending messages. Failures are retried with exponential backoff (30 seconds up to one hour), up to `EMAIL_MAX_ATTEMPTS`; exhausted messages are marked failed.
- Use a dedicated SMTP account, TLS, and a secrets manager in production. Do not commit SMTP credentials. The outbox provides at-least-once delivery semantics: a process interruption after an SMTP server accepts a message but before the database records success can result in a duplicate email.

**Run and verify**
- Start all services with `docker compose up -d --build`. The SLA and email workers start with the normal Compose stack; email remains inactive until explicitly enabled.
- The SLA targets and worker are application-level scheduling controls, not a guarantee of real-time response. Validate polling intervals, SMTP deliverability, escalation ownership, and factory-specific SLA definitions before production use.
- This increment does not yet provide quiet hours, user notification preferences, SMS/push, external ticketing, or a configurable multi-level escalation chain.


## M5.4.5 — Notification preferences, quiet hours, and escalation

- `GET /api/v1/notifications/preferences` returns the signed-in user's email settings.
- `PUT /api/v1/notifications/preferences` updates email opt-in, selected event types, quiet-hour start/end, and an IANA timezone (for example `Asia/Kolkata`). An empty event-type list means all email event types.
- Quiet hours are applied to email only. In-app notifications remain available immediately. Messages queued during quiet hours are deferred until the next local quiet-hours end.
- `GET /api/v1/notifications/email-deliveries` shows only the signed-in user's delivery status, attempts, next retry, sent timestamp, and bounded last error. Delivery states include pending, sent, failed, and suppressed.
- SLA policies now include an escalation delay in minutes. Each work order snapshots its escalation deadline at creation. Once reached, active factory administrators and maintenance engineers receive an idempotent escalation notification (and optional email); changing the policy affects newly created work orders only.
- Escalation is a single configured step, not a multi-level escalation tree. Quiet hours currently defer email only; in-app escalation is not delayed. SMS/push and provider webhooks are not included.


## M5.5 — Preventive maintenance

- Create factory-scoped maintenance plans for an equipment asset with a calendar interval (days), a cumulative operating-hours interval, or both.
- Runtime schedules must be tied to an explicit sensor on the same asset whose measurement type is `runtime_hours`, `operating_hours`, or `run_hours`, with an hour-based unit. The scheduler uses the latest recorded counter value; it does not estimate runtime from vibration or temperature.
- A dedicated worker checks due plans every `PREVENTIVE_WORKER_POLL_SECONDS` (default 60 seconds) and creates a linked work order with an immutable checklist snapshot, due date, assignee, and current SLA policy snapshot.
- The scheduler advances the due threshold and records a unique cycle key/run history so repeated polls do not create duplicate work orders. PostgreSQL row locking is used to reduce concurrent worker races.
- APIs:
  - `POST /api/v1/maintenance-plans`
  - `GET /api/v1/maintenance-plans` and `GET /api/v1/maintenance-plans/{plan_id}`
  - `PATCH /api/v1/maintenance-plans/{plan_id}`
  - `GET /api/v1/maintenance-plans/{plan_id}/runs`
  - `PUT /api/v1/work-orders/{work_order_id}/maintenance-checklist`
- Technicians can update checklist items only for work orders assigned to them; maintenance engineers and factory admins can update within their factory. Checklist completion is auditable and checklist items are snapshotted when the work order is generated.
- The worker is included in Docker Compose as `preventive-maintenance-worker`.
- Current limits: no OEM-specific default plans, parts auto-reservation, calendar UI, multi-step approval, service-hour estimation from sparse telemetry, or external CMMS integration. Runtime counters must be correctly configured and monotonic; factories should validate meter reset/rollover behavior before relying on runtime triggers.


## M6 — React operations frontend (development)

A React + TypeScript + Vite frontend is available in `frontend/`. It includes:
- Factory admin sign-in and initial factory registration.
- Operations overview with live API-backed asset, work-order, anomaly and downtime metrics.
- Equipment register and equipment creation.
- Work-order list and creation.
- Maintenance knowledge document upload and grounded assistant Q&A.
- In-app notifications and read/mark-all actions.
- Responsive desktop/mobile navigation.

### Run the complete development stack

1. Copy `.env.example` to `.env` in the repository root and configure the required backend secrets.
2. Start Docker Desktop, then run:

```bash
docker compose up --build
```

3. Open the frontend at http://localhost:5173.
4. The API and Swagger UI are available at http://localhost:8000 and http://localhost:8000/docs.

For standalone frontend development:

```bash
cd frontend
cp .env.example .env
npm install
npm run dev
```

The frontend currently uses the development Vite server in Docker Compose. The activity chart is explicitly sample UI data; the headline metrics and tables are loaded from the API. Production deployment still needs a production frontend build/hosting configuration, TLS, configured CORS origins, and end-to-end browser testing. The dashboard does not imply live telemetry unless a real gateway/device is connected.


### M6.1 — Equipment intelligence, anomaly review and preventive maintenance UI

The React workspace now also includes:
- Equipment detail view with registered sensor definitions and the latest 500 stored telemetry readings.
- Sensor creation from an equipment detail page.
- CSV telemetry upload with accepted, duplicate and rejected row counts.
- Per-equipment rolling-baseline anomaly analysis, alert list and acknowledgement.
- Preventive maintenance plan listing, calendar-based plan creation, and activate/pause controls.
- All displayed telemetry and anomaly records are fetched from the factory-scoped API. Empty states explicitly prompt the user to connect a gateway or upload data.

The equipment telemetry chart currently plots the returned readings together as a simple value trend. For equipment with multiple sensors or different units, use sensor-specific chart selection before comparing values; do not interpret mixed units on one scale. The anomaly UI is a review surface only and does not diagnose failures or control machinery.


### M6.2 — Work order execution and downtime UI

The frontend now includes:
- Work-order detail views with role-enforced status transitions, assignment by same-factory user UUID, priority and due-date updates.
- Response and resolution SLA status/deadline display from the backend.
- Maintenance checklist completion and technician notes using the existing checklist API.
- Equipment downtime event history, start-now logging, and restore actions.
- Terminal work orders are presented as closed; the backend remains the authority for permissions and valid state transitions.

Assignment currently accepts a same-factory active user's UUID because the backend does not yet expose a factory team directory endpoint. A searchable team picker is a follow-on improvement. Downtime start/restore buttons record the current browser time; historical downtime correction is not supported by this UI.


### M6.3 — Factory administration and governance UI

The frontend includes factory administration screens for:
- Team directory and user creation (factory admin only). The new `GET /api/v1/auth/users` endpoint returns only safe user profile fields and is restricted to the current factory administrator.
- Gateway status and last-known connectivity details. This currently reflects gateway records written by the OPC UA worker; MQTT broker health remains visible through worker/broker monitoring rather than this endpoint.
- Audit event filtering and authenticated CSV export (factory admin only).
- Factory-specific response, resolution and escalation SLA policy editing (factory admin only).

Backend tests cover safe team directory output and denial of access to non-admin roles. The frontend build workflow validates the React/TypeScript application. Account deactivation, password reset, invitations and team role changes are not yet exposed in the UI.


### M6.4 — Spare-parts inventory and purchasing UI

The frontend now surfaces the existing factory-scoped inventory and procurement APIs:
- Parts stock view with on-hand, reserved, available, reorder threshold and unit cost.
- Stock adjustments with mandatory reason; backend prevents negative stock and reductions below reservations.
- Reorder alerts calculated after active work-order reservations.
- Supplier creation and directory.
- Draft purchase order creation, placement and receipt of remaining quantities.
- Receipts update inventory and weighted-average unit cost in the backend.
- Inventory mutation controls are shown only to factory administrators and maintenance engineers; the backend independently enforces authorization.

The current purchase-order form creates a one-line purchase order. Multi-line editing, supplier quote comparison, tax/freight accounting and invoice matching remain future enhancements. The UI does not automatically create purchase orders from reorder alerts.


### M6.5 — Work-order parts, labor and cost tracking

Work-order detail pages now include:
- Factory-scoped spare-part availability and reservation against a work order.
- Reservation release and recording actual part consumption (including consumption from an active reservation).
- Inventory quantity reduction and cost snapshots handled by the backend; the UI displays recorded usage and line costs.
- Technician labor entries with hours, hourly rate, notes and performed timestamp.
- Parts, labor and total work-order cost summary in the factory's configured currency.
- Closed work orders remain view-only for cost entry. Backend permissions remain authoritative: assigned technicians can record against their own assigned work orders, while factory administrators and maintenance engineers can manage part reservations/usage. Labor entries are limited to technician self-entry or factory-admin selection of an active technician.

Costs are calculated from the part unit-cost and labor-rate snapshots captured when entries are recorded. The system does not convert currencies, estimate unrecorded labor, or treat a cost entry as proof that a maintenance task was safely completed.


### M6.6 — Analytics and CSV reporting

The frontend now includes a factory-scoped analytics workspace with a selectable date range (maximum 366 days):
- Downtime hours, recorded/open downtime events, MTTR and MTBF where recorded history supports those calculations.
- Work-order created/completed counts and the backend-defined completion-rate denominator.
- Equipment-level downtime comparison and reliability table.
- Anomaly detections grouped by severity and equipment/sensor.
- CSV export of the currently loaded report, including the selected date range and the same operational summaries.

The screen consumes the existing `/analytics/overview`, `/analytics/equipment`, and `/analytics/failures` APIs. Date boundaries are sent as timezone-aware timestamps; factory isolation is enforced by the backend. The CSV is generated in the browser from the API response and escapes spreadsheet formula-like values.

Important interpretation notes: anomaly detections are statistical outliers, not confirmed failures. MTTR is based on closed downtime events that started in the selected period. MTBF is an estimate from recorded restoration intervals and remains unavailable when history is insufficient. The UI does not invent a daily trend from aggregate data. Cost trends and scheduled PDF reports are not included in this increment.


### M5.6 — Human-reviewed anomaly triage and work-order creation

Anomaly events now support a reviewable maintenance handoff:
- Maintenance roles can create an evidence-based triage draft from the observed measurement, rolling baseline, unit and severity.
- The draft suggests a work-order priority; it does not diagnose a failed component or invoke an LLM.
- A separate, explicit approval request is required before a work order is created.
- The approved work order snapshots the recommendation, uses the factory's SLA policy (or existing starter defaults), and can optionally be assigned to an active technician in the same factory.
- A unique anomaly-to-work-order link prevents duplicate work orders for the same anomaly. Repeated approval requests return the already-created work order.
- Users can dismiss a triage draft; dismissed anomalies cannot be approved through this workflow.
- Draft, approval and dismissal actions are factory-scoped and audited. Assigned technicians receive an in-app assignment notification.

Endpoints:
- `POST /api/v1/anomalies/{anomaly_id}/triage` — draft or retrieve a recommendation.
- `POST /api/v1/anomalies/{anomaly_id}/create-work-order` — explicit human approval and creation; optional `assigned_to_user_id` and timezone-aware `due_at`.
- `POST /api/v1/anomalies/{anomaly_id}/dismiss-triage` — dismiss a draft.
- Anomaly list responses now include triage status, recommendation, suggested priority and linked work-order ID.

Safety boundary: this workflow creates maintenance records only. It does not confirm a failure, change equipment state, issue PLC/SCADA commands, or stop machinery. A qualified person must verify the sensor, operating conditions and OEM guidance before performing work.


### M6.7 — Anomaly triage and maintenance handoff UI

The Anomaly alerts screen now supports the M5.6 human-review workflow:
- Draft a recommendation from a detected anomaly and inspect the evidence-based summary.
- Review the suggested priority before taking action.
- Explicitly approve creation of a linked work order or dismiss the triage.
- See the triage state and linked work-order reference in the anomaly list.
- Triage controls are shown to factory admins and maintenance engineers; the backend independently enforces role and factory permissions.

No work order is created merely by detecting an anomaly or drafting a recommendation. Approval is a separate user action.


### M6.8 — Factory equipment health overview

A new **Equipment health** workspace combines current factory-scoped operational signals per motor and pump:
- Latest stored reading for each sensor, including unit, source and timestamp.
- Open anomaly counts split by severity.
- Open downtime events, active work orders and overdue work orders.
- Active preventive-maintenance plans and the next calendar due date.
- Transparent condition labels: attention, monitoring, no telemetry or normal.
- Drill-through from an asset card to its equipment detail page.

The new `GET /api/v1/analytics/equipment-health` endpoint returns a factory-scoped summary and one item per registered asset. Latest readings are selected with a database window query rather than loading full telemetry history. The dashboard does not invent thresholds or a numeric health score.

Interpretation limits: **attention** is triggered by open downtime, critical/high anomaly detections, overdue work orders or calendar PM due dates. **Monitoring** means there are open anomalies or work orders without an attention trigger. **Normal** means no such recorded triggers are present; it does not certify safe operation. **No telemetry** means the asset has no stored sensor readings. Runtime-hour PM due status is not included in this overview. The view is operational triage, not a validated ML health score, failure probability or remaining-useful-life estimate.


### M6.9 — Live operations refresh and telemetry freshness

The equipment health workspace now refreshes automatically every 15 seconds while its browser tab is visible. Operators can pause automatic refresh, refresh manually, and choose a sensor freshness threshold (1 minute, 5 minutes, 15 minutes or 1 hour).

The factory-scoped equipment health API accepts `stale_after_seconds` (30–86,400 seconds) and reports:
- Sensor readings older than the selected freshness threshold.
- Sensors that have never reported a reading, counted as stale/missing.
- OPC UA gateway last-read time and stale/disconnected state.
- Factory summary count of stale or missing sensors.

Equipment detail trend charts now offer 1-hour, 6-hour, 24-hour and 7-day filters over the most recent 500 readings already loaded for that asset.

**Delivery boundary:** this milestone uses authenticated HTTP polling, not WebSockets or broker push. It is near-real-time dashboard refresh (up to roughly one polling interval plus request time), not instantaneous streaming. MQTT ingestion continues independently. Browser notification delivery and a cross-process event bus/WebSocket service remain future work. A gateway is marked stale using the same selected threshold; gateway status is currently recorded by the OPC UA worker, not by the MQTT broker.

### M6.10 — Authenticated live notification stream

The operations frontend now opens an authenticated WebSocket at `/api/v1/notifications/stream` after sign-in.

- The client sends its access token in the first WebSocket message (not as a URL query parameter), together with an optional timestamp cursor for reconnect recovery.
- The server validates the JWT, active user and active factory, then polls the notification table and emits only notifications matching both the authenticated factory and recipient.
- New events are pushed as `notification` frames. The stream also sends a `ready` frame and periodic `heartbeat` frames.
- The frontend updates its notification list and unread badge immediately, displays connection state, and reconnects with exponential backoff after a disconnect.
- The Notifications page includes an explicit **Enable browser alerts** action. After the user grants permission, incoming notifications are also shown as native browser notifications; permission is never requested automatically.

**Run and verify:** start the normal Docker Compose stack and sign in to the frontend. The workspace header shows the notification stream connection state. WebSocket support must be enabled through the reverse proxy/load balancer in production, and the frontend's configured API URL must point to the same API origin with WebSocket upgrade support.

**Delivery and recovery limits:** this is a database-polled notification stream, not a broker event bus. It checks for new notifications every two seconds and sends periodic heartbeats. Reconnect recovery uses a timestamp cursor and is intended for short interruptions; the normal notifications REST endpoint remains the source of truth for full history and read state. This stream does not broadcast raw MQTT/OPC UA sensor readings, and it does not guarantee exactly-once browser delivery. Native browser notifications require the user to grant browser permission separately.

### M6.11 — Near-live factory telemetry stream

Added an authenticated WebSocket endpoint at `/api/v1/notifications/telemetry-stream`. After JWT validation, the stream checks that the user and factory remain active and queries only committed readings owned by that factory. Frames include equipment and sensor identifiers, measurement type, value, unit, source, device timestamp and ingestion timestamp.

The frontend opens this stream for signed-in users. Incoming readings dispatch a local telemetry event, and the Equipment Health page refreshes its aggregate view shortly after telemetry arrives. The stream resumes with a timestamp plus reading-ID cursor, uses bounded batches, and reconnects with exponential backoff.

**Architecture note:** this first version is database-backed near-live delivery, not a direct MQTT-to-browser pub/sub bus. MQTT and OPC UA workers continue to commit readings using the existing ingestion path; the WebSocket process polls those committed rows every two seconds. This preserves the database as the durable source of truth and avoids dropping readings when a browser is offline. It introduces polling load and up to roughly two seconds of delivery latency. A dedicated broker/event bus (for example Redis Streams or PostgreSQL LISTEN/NOTIFY with durable replay) is a future scaling improvement.

The stream is read-only and factory-scoped. It does not issue commands to PLCs or equipment. Validate with a real broker, simulated sensor publisher, multiple factory accounts and a production WebSocket-capable reverse proxy before factory deployment.

### M6.12 — Telemetry stream reliability coverage

Added automated WebSocket tests covering:
- Valid JWT authentication and delivery of a committed reading with equipment and sensor metadata.
- Rejection of invalid access tokens.
- Factory isolation: a connection receives readings from its own factory only.

The tests use an isolated SQLite database and the same authenticated WebSocket route used by the application. Existing MQTT worker tests separately cover signed telemetry persistence, duplicate event handling, credential validation and sensor/unit checks. The frontend CI also verifies the TypeScript build after the WebSocket URL handling fix.

**Not yet covered by an end-to-end hardware test:** a live Mosquitto broker, real edge publisher, API database, WebSocket client and browser running together. Production load, long-disconnect replay, proxy upgrade behavior and multi-factory concurrency still require integration/staging validation.

## M6.13 — Synthetic factory telemetry simulator

PlantPulse includes an opt-in simulator for demonstrating the full MQTT ingestion path without connecting physical equipment. It emits **synthetic, not measured, industrial data** for configured motor/pump sensors and signs each event with the sensor's provisioned Ed25519 device key.

### What it simulates

- `normal`: readings fluctuate around each configured baseline.
- `degradation`: readings gradually drift upward at each sensor's configured rate.
- `spikes`: occasional abnormal positive spikes are injected.

The sample configuration includes motor temperature, motor vibration, and pump pressure. The values and units are illustrative only; tune them for a controlled demonstration and do not treat them as engineering limits or failure thresholds.

### Prepare the demo

1. Start the development stack and register a factory admin:
   `docker compose up --build -d`
2. Sign in at `http://localhost:5173`. Create one motor and one pump, then register sensors using the exact sensor codes and units in `backend/edge/simulator_config.example.json` (or edit the config to match your own registered sensors).
3. As factory admin, provision one device credential per sensor using `POST /api/v1/devices` with that sensor's UUID.
4. The provisioning response returns a one-time broker password and Ed25519 private key. Save each private key into a protected local file, and copy the matching username/password and key file path into the local simulator config. **Never commit this config or private keys.**
5. Create the local demo directory and copy the example:
   `mkdir -p secrets/simulator`
   `cp backend/edge/simulator_config.example.json secrets/simulator/config.json`
   Edit `secrets/simulator/config.json` so its key paths point inside `/run/plantpulse-simulator/` in the container (for example, `/run/plantpulse-simulator/SIM-MOTOR-01-TEMP-private.pem`). Place the corresponding private key files in `secrets/simulator/`.

### Run a scenario

Start the ingestion worker if it is not already running:

```bash
docker compose up -d telemetry-ingestor
```

Run a five-minute normal operating simulation:

```bash
docker compose --profile demo run --rm factory-simulator --scenario normal --duration-seconds 300 --interval-seconds 2
```

Run gradual degradation:

```bash
docker compose --profile demo run --rm factory-simulator --scenario degradation --duration-seconds 600 --interval-seconds 2
```

Run occasional abnormal spikes:

```bash
docker compose --profile demo run --rm factory-simulator --scenario spikes --duration-seconds 300 --interval-seconds 2
```

After publishing, open the Equipment Health and Live Monitoring pages. Run anomaly analysis for the equipment to create baseline anomaly events, then review them and use the existing human-approved triage workflow. The detector requires a history window before it can flag unusual values, so allow readings to accumulate first.

### Simulator safety and limitations

- Simulator events are signed and published at QoS 1 to the same MQTT topics as edge devices. The normal ingestion worker verifies device identity/signature and persists accepted readings.
- The default development broker is anonymous and unencrypted; signing still occurs at the application payload layer. Use the secure MQTT profile and factory-approved certificates/ACLs for a secured broker demonstration.
- The simulator uses synthetic distributions and simplified upward drift/spikes. It does not reproduce motor physics, load changes, sensor calibration, environmental conditions, or OEM alarm thresholds.
- The simulator does not generate confirmed failures or automatically stop equipment. Anomaly detections remain screening signals; a qualified person must review maintenance actions.
- This is a repeatable product demonstration aid, not model validation, commissioning, or evidence of predictive accuracy.

### M6.14 — Guided factory demo UI

Added a **Factory demo** workspace page in the React frontend. It provides copyable commands for the synthetic simulator's normal, gradual-degradation and spike scenarios, displays the latest telemetry events received by the authenticated browser telemetry WebSocket, and includes a short demonstration sequence.

The page listens to the same `plantpulse:telemetry` browser event used by equipment health. It does not launch Docker containers or start a simulator process from the browser; the copied command must be run from the repository root in a terminal. This keeps container execution and device credentials outside the web client.

All values remain explicitly labelled as synthetic. Use the Equipment Health page to review the resulting sensor state, then manually run anomaly analysis and human-reviewed triage. The page is a guided demonstration surface, not a real-time control panel or validated predictive-maintenance claim.

## Production deployment

A separate single-host production Compose profile is available in `docker-compose.production.yml`. It builds the React frontend as a static Nginx image, terminates HTTPS, proxies API and authenticated WebSocket traffic, keeps PostgreSQL and FastAPI private to the Compose network, and uses the TLS/password/ACL Mosquitto configuration. Production secrets and certificates are never committed.

Start with [the production deployment guide](docs/PRODUCTION_DEPLOYMENT.md) and `.env.production.example`. The guide includes setup, firewall/TLS requirements, optional read-only OPC UA startup, and PostgreSQL backup/restore scripts. This is a deployment baseline, not a highly available managed-cloud architecture.



## AWS infrastructure blueprint (not deployed)

A cost-conscious AWS Terraform blueprint is available in [infra/aws](infra/aws/README.md). It describes a future ECS Fargate + RDS PostgreSQL + ECR + S3 deployment and includes a GitHub Actions validation workflow.

**No AWS resources have been created.** This repository does not need AWS credentials for Terraform formatting and validation. Applying the Terraform later will create billable resources; review the [AWS deployment guide](infra/aws/README.md), current regional pricing, and a budget before any apply. The initial blueprint is not yet a complete cloud migration: background workers, MQTT/OPC UA connectivity, and S3-backed knowledge upload integration remain separate work.


### AWS worker deployment foundation (M7.2)

The AWS Terraform blueprint now defines separate ECS Fargate services for MQTT telemetry ingestion, knowledge ingestion, preventive maintenance, overdue work orders, SLA checks and optional email delivery. Services default to zero tasks and read credentials from pre-created SSM SecureString parameters by ARN. The MQTT ingestor can load its trusted CA certificate PEM from a runtime secret. OPC UA remains at the factory edge; a VPN/private OT network path is a separate prerequisite. See [infra/aws/README.md](infra/aws/README.md). No AWS resources have been provisioned.


## Offline retrieval evaluation (M7.6)

Run the zero-cost local BM25 retrieval benchmark from the backend directory:

```bash
python scripts/evaluate_local_rag.py
```

The benchmark reports precision@3, recall@3, and mean reciprocal rank (MRR) for answerable motor/pump questions, plus false-positive rate and correct-abstention rate for explicitly unanswerable questions. It includes unrelated router, paint, and payroll questions to check whether the local retriever abstains when the uploaded corpus has no relevant maintenance material. All examples are **synthetic fixture passages**. The fixtures are for software testing only; they are not OEM instructions, actual plant data, or evidence of industrial diagnostic accuracy. Replace or extend them with reviewed, permission-cleared maintenance excerpts and independently labelled expected sources before using the metrics to compare retrieval changes. The benchmark does not evaluate answer correctness, equipment safety, anomaly detection, or failure prediction.


## Equipment-aware offline retrieval (M7.7–M7.8)

The default local RAG path uses BM25 lexical retrieval with conservative maintenance vocabulary normalization. Common wording such as overheating/temperature, shaking/vibration, grease/lubrication, leakage/leaking, and selected abbreviations such as `brg`, `vib`, `temp`, and `lube` are normalized to shared search terms. This is curated lexical matching, not a semantic language model.

When a question includes an equipment type or equipment code, local retrieval gives a modest ranking preference to matching manuals (exact equipment code first, then matching equipment type). Documents with no equipment metadata remain eligible as general references. The API continues to apply factory isolation and equipment-scope filtering before ranking. Retrieval scores are ranking values, not confidence probabilities.

Local BM25 also applies a query-term coverage gate so a passage matching only a small fragment of a long question is not returned as relevant. This is a conservative lexical filter, not a confidence estimate. Citations expose equipment type, equipment code, and document version. If source excerpts disagree, the local assistant does not reconcile them; users must confirm the currently approved revision with the equipment owner or manufacturer. The offline fixture benchmark includes synonym-style questions. Run it from the backend directory:

```bash
python scripts/evaluate_local_rag.py
```

Use reviewed, permission-cleared OEM manuals and independently labelled relevant passages before treating benchmark metrics as meaningful. Synthetic fixtures do not demonstrate industrial accuracy or safe maintenance advice.


## Equipment-scoped knowledge workspace (M7.10)

The Knowledge base page lets a user select a registered motor or pump as the equipment scope for both manual uploads and questions. Uploaded documents inherit the selected asset's equipment type and code; leaving the selection blank keeps the document factory-wide. Searches send the selected asset metadata to the API, which limits results to matching asset documents plus factory-wide references before applying local ranking. Retrieved citations display the document revision and equipment scope. This is a retrieval aid only: users must verify the current approved manual and applicable safety procedure before acting.


## Document upload validation and metadata (M7.11)

The local Knowledge base upload form accepts an optional descriptive title and can tag a manual to the selected registered equipment. The API verifies that an equipment code belongs to the signed-in factory and that the submitted equipment type matches the registered asset. Unknown or mismatched equipment is rejected. Re-uploading identical file contents with a different equipment scope returns a conflict instead of silently re-tagging an existing document or ingestion job. These checks preserve document scope; they do not validate whether a manual is technically correct or approved for use.

The Knowledge base UI validates file extensions and empty files before upload, tracks duplicate queued jobs, and displays ingestion attempts and processing errors. Users with document-edit permission can expand a document's version history and upload a replacement revision directly from its library entry. A new revision is processed asynchronously; the previous current revision remains available until the new revision is successfully ingested. The UI does not mark a revision as approved—manual review and approval remain a plant responsibility.


### Grounded excerpts and possible source discrepancies (M7.13)

The free local RAG response now labels each excerpt with its citation, document title, and page number when available. Before returning the excerpts, it performs a conservative heuristic check for different numeric values with the same unit across distinct retrieved documents that share maintenance-topic terms. When it finds a possible discrepancy, the answer flags the source citations and values and tells the user not to select, combine, or average them.

This is a review warning, **not a validated contradiction detector**: different equipment variants, operating conditions, units, or contexts can legitimately have different values, and the heuristic can produce false positives or miss conflicts. A qualified equipment owner or manufacturer must confirm the currently approved manual revision and limit. The local mode still returns retrieved excerpts rather than generating a diagnosis; all benchmark and test passages are synthetic.


### In-app offline RAG evaluation dashboard (M7.14)

Factory users can open **Knowledge base → Offline RAG quality check → Run evaluation** to execute the checked-in synthetic benchmark and view precision@k, recall@k, mean reciprocal rank, false-positive rate on unanswerable questions, and correct-abstention rate. The authenticated `GET /api/v1/knowledge/evaluation/local` endpoint computes these metrics locally from `backend/evaluation/rag_benchmark.json`; it does not inspect or transmit uploaded factory documents. The dashboard labels the results as synthetic fixture checks. They are useful for regression testing retrieval changes, not proof of real-world maintenance accuracy or a substitute for evaluation against approved, representative OEM and site documents.


### PDF extraction and OCR fallback improvements (M7.15)

PDF ingestion preserves original page numbers and now also attempts OCR on pages whose selectable text is shorter than the configurable `RAG_OCR_MIN_TEXT_CHARS` threshold (default 40 characters), not only completely blank pages. This helps with mixed PDFs where a scanned page contains only a selectable header or footer. OCR text replaces sparse selectable text only when it is longer; otherwise the original extraction is retained. OCR remains limited by `RAG_OCR_MAX_PAGES` and the configured Tesseract language. A PDF with no extractable text now fails with a clear ingestion error rather than silently creating an empty document. This does not guarantee accurate extraction of tables, diagrams, handwriting, or low-quality scans; users must compare extracted content with the original manual.


### Per-page document extraction diagnostics (M7.16)

Each successfully ingested knowledge document stores a small extraction report. The Knowledge Base displays counts of text-extracted, OCR-extracted, and empty PDF pages; expanding the report shows each page's method, extracted character count, and whether OCR was attempted. Reports are factory-scoped with the document record and are returned by the normal authenticated document-list API. This helps identify scan-heavy or empty pages before asking maintenance questions. It is not an OCR confidence score and does not validate extracted values; compare important limits, tables, diagrams, and procedures with the original approved manual. Existing documents ingested before this migration may have no report until re-uploaded as a revision.


### Knowledge document approval lifecycle (M7.18)

Newly ingested manuals start as `pending_review`. A factory administrator can approve a current version or archive it, optionally recording a review note. The reviewer identity and review timestamp are retained for auditability. When a new revision is successfully ingested, the previous version becomes `superseded` and the new version starts `pending_review`; approval does not automatically carry forward to a changed file. Archived and superseded versions cannot be reactivated through the review endpoint.

The Knowledge Base shows each document's lifecycle state and gives factory administrators Approve and Archive controls. Maintenance engineers can upload and manage documents but cannot approve them. RAG retrieval prefers approved manuals when relevance scores compete and returns the document status in citations. If any cited source is not approved, the answer includes a visible review notice. Pending material is still retrievable to support initial review; it must not be treated as an approved procedure. This workflow records an internal review decision and does not independently verify OEM authenticity, revision currency, or technical correctness.


### Approved-source retrieval governance (M7.19)

Normal maintenance Q&A now searches only current documents with lifecycle status `approved`. Pending uploads are excluded from standard answers, and archived or superseded versions are excluded in every mode. Factory administrators and maintenance engineers can explicitly enable review mode to retrieve current `pending_review` documents alongside approved documents while validating a new upload. Review mode is not available to other roles and does not include archived content. Citations identify the lifecycle status, and responses containing pending material carry a prominent review notice. This is a retrieval control, not proof that an approved document is authentic, current, or safe for a particular maintenance task; always follow site procedures and equipment-owner/manufacturer confirmation.


### RAG citation traceability (M7.20)

Each retrieved source is shown as an individual citation with its document title, revision, lifecycle status, equipment scope, and page number. Users can expand the exact retrieved excerpt and download the original stored manual directly from the citation. This helps maintenance staff compare the retrieved text with its source document instead of relying on a generated summary alone. Download access remains authenticated and factory-scoped. Excerpts may omit surrounding tables, diagrams, warnings, or context; inspect the original page before using technical limits or procedures.



### Knowledge governance dashboard (M7.21)

The Knowledge Base now includes a factory-scoped governance overview with counts for current manuals, pending review, approved versions, archived versions, and superseded versions. A review-required notice appears while current documents are awaiting a factory administrator decision. The authenticated `GET /api/v1/knowledge/governance/summary` endpoint calculates these counts from the signed-in user's factory only; it does not expose document names or data from other factories. Counts include all stored versions except the separately labelled current-manual count. These are workflow indicators, not evidence of document authenticity, technical correctness, or maintenance safety.







### End-to-end RAG manual lifecycle regression (M7.25)

The backend regression suite now exercises one complete factory-scoped workflow: register equipment, upload and ingest a manual, approve it, retrieve a cited answer, upload a replacement revision, confirm standard retrieval abstains while the new revision is pending review, inspect the pending revision only in review mode (with a visible warning), approve it, and verify standard retrieval cites only the approved current revision. The test also checks that a mismatched equipment code does not retrieve the asset-specific manual, that the original revision can still be listed in version history, and that the approved current original can be downloaded unchanged. A separate access-control regression also confirms technicians cannot enable review-mode retrieval of pending manuals, while ordinary retrieval remains ungrounded until approval. These are automated synthetic-text integration tests using the local retrieval path; they are not a real factory trial or evidence of diagnostic accuracy.

A further API-level regression uploads and approves two manuals scoped to the same motor that state different bearing-temperature values. It checks that both documents are cited and that the local RAG response raises the potential-source-discrepancy warning and tells users not to select, combine, or average the values. This validates the warning path against synthetic fixtures only; it does not determine which value is correct or replace document-owner/manufacturer review.

M7.25 verification: GitHub Actions backend tests and PostgreSQL/pgvector integration passed for the end-to-end manual lifecycle test, review-mode role restriction, and conflicting approved-manual values warning. These checks use synthetic text fixtures and do not validate industrial accuracy.

### Phrase-aware offline retrieval ranking (M7.26)

The local BM25 retriever now gives a modest ranking boost when normalized multi-word query terms occur contiguously in a passage, with a smaller boost when the phrase appears in the manual title or filename. Existing evidence coverage checks and equipment-code/type boosts remain in place. Phrase boosts only change ordering; retrieval scores remain lexical ranking signals, not confidence, correctness, or probabilities. Tests ensure exact phrase evidence ranks ahead of scattered token matches and that phrase boosting cannot bypass the minimum evidence gate.

### Human-controlled source authority and precedence metadata (M7.27)

Current knowledge documents now carry a source classification: `manufacturer`, `site_approved`, `internal_reference`, or `unknown` (the default). Only a factory administrator can assign or change this classification, and a reason is required for non-unknown values. Changes create an audit event. The classification is surfaced in the document library, version metadata, and RAG citations/context. The system does not infer authority from filenames or content, does not automatically prefer a source as technically correct, and does not use this label to suppress conflicting evidence. It is review metadata to help qualified personnel investigate discrepancies; the equipment owner/manufacturer must confirm the applicable instruction.

### Structured multi-source evidence bundle (M7.28)

Grounded knowledge answers now include a structured evidence summary with unique source-document count, citation count, source-authority labels, unapproved-source presence, and the number of potential cross-document discrepancies. The API also returns discrepancy findings separately so the frontend can show a compact evidence overview while preserving individual citation cards. These values describe retrieved material; they do not prove source authenticity, choose between conflicting limits, or validate maintenance instructions.

### Equipment maintenance context integration (M8.1)

The authenticated `GET /api/v1/knowledge/equipment/{equipment_id}/context` endpoint provides a factory-scoped, read-only summary of an equipment asset's latest sensor readings, unresolved anomaly events, recent work orders, and current approved manuals. The equipment detail page displays these sections together to help maintenance staff review operational context before asking the knowledge assistant or creating/updating work. The endpoint does not write to telemetry, PLCs, gateways, or work orders. Anomaly events remain statistical outliers rather than confirmed failures. A backend regression checks the empty-state response and verifies another factory cannot retrieve the asset context (404). This is an initial integration view; it is not a diagnosis or an automated work-order recommendation.

### Approved-manual boundary in equipment context (M8.2)

The equipment context endpoint includes only current manuals whose lifecycle status is `approved`, scoped to the selected equipment code plus factory-wide manuals. Pending, archived, and superseded versions are not included in this operational summary. A regression test uploads a matching manual, confirms it is absent while pending review, approves it through the factory-admin review workflow, and then confirms the approved version appears. This context summary remains read-only and does not itself authorize maintenance work.

### Batched latest-telemetry lookup (M8.3)

The equipment context endpoint retrieves the latest reading for all sensors with a grouped timestamp query rather than issuing one database query per sensor. The result is then matched back to the asset's registered sensors, preserving an explicit empty value when a sensor has no readings. This reduces query growth as a motor or pump gains additional sensors. It does not calculate a health score or infer failure from a single reading.

### Human triage context visibility (M8.4)

The equipment detail context panel now shows anomaly triage status and any recorded review recommendation alongside the observed sensor value and detection timestamp. Recommendations are displayed as human-review notes, not automatic instructions. The panel does not create work orders, close alerts, or change equipment state.

### Empty-sensor and missing-reading behavior (M8.5)

The maintenance context response retains every registered sensor even when no telemetry has been recorded for it. In that case, value, timestamp, and source are returned as null rather than omitting the sensor or inventing a reading. A backend regression now checks both a populated temperature sensor and a registered vibration sensor with no readings.

### Reviewed anomaly visibility in equipment context (M8.6)

The equipment-context integration regression now seeds a factory-scoped sensor reading and a reviewed anomaly event, then verifies the combined response returns the sensor, severity, alert status, triage state, and human review note. This confirms the context panel can surface the operational alert and its review context. An anomaly remains a statistical signal, not proof of equipment failure; the recommendation remains a note for a qualified person to evaluate.

### Equipment-context source traceability and manual access (M8.7)

The equipment detail panel now displays the ingestion source beside each latest sensor value, shows work-order due dates when present, and provides an authenticated download action for each current approved manual in scope. Original manual downloads continue through the existing SHA-256 integrity check and audit path. The action is read-only with respect to equipment controls; it does not change the manual lifecycle or work-order state.

### Local service readiness endpoint (M8.8)

The API exposes `GET /ready` separately from the lightweight process health endpoint. Readiness checks a database round trip and verifies the configured local knowledge-document directory exists and is readable/writable. It returns HTTP 200 only when both dependencies are ready, otherwise HTTP 503 with non-sensitive dependency statuses. A regression test covers the ready and missing-storage states. This endpoint is suitable for local Docker health checks and future host monitoring; it does not verify MQTT, SMTP, external OPC UA gateways, backups, or frontend reachability.

### Release configuration preflight (M9.1)

Run the non-destructive local project check from the backend directory with `python scripts/release_preflight.py`. After the production API container is started, run `docker compose --env-file .env.production -f docker-compose.production.yml exec api python scripts/release_preflight.py --mode production` so the storage check sees the mounted in-container knowledge volume. The production mode checks the environment label, non-placeholder JWT secret length, PostgreSQL URL, explicit non-local CORS origins, RAG provider/key consistency, TLS for non-local MQTT, and an existing absolute readable/writable document-storage directory. It prints blocker messages without exposing secret values and never provisions infrastructure. A passing result is only a configuration gate: it does not certify security, performance, backup recovery, industrial correctness, or regulatory compliance. Production deployment remains blocked until all operational checklist items below are completed.

### Production release-readiness checklist (M9.2)

`docs/RELEASE_READINESS.md` separates automated repository checks from security, infrastructure, recovery, and factory-acceptance work that requires external owners and evidence. The current status is explicitly **not approved for production**. A passing test suite or preflight is not a substitute for security review, live-device validation, backup restore drills, or factory sign-off.

### Repeatable local release-candidate smoke test (M9.4)

`docs/LOCAL_SMOKE_TEST.md` provides a step-by-step local test for startup/readiness, login, equipment and sensor setup, CSV telemetry, work orders, approved-manual retrieval/download, worker logs and safe shutdown. It uses synthetic data and explicitly avoids deleting Docker volumes by default. Completing this runbook is still a human-operated check; it is not recorded as executed merely because the runbook exists.

### Local preview release notes (M9.6)

`docs/RELEASE_NOTES.md` labels the current deliverable as `0.1.0-local-preview`, summarizes implemented capabilities and automated verification paths, and states the limitations that prevent production approval. This is a preview label only; no production release or live deployment is being claimed.

### Release-candidate CI evidence (M9.10)

The latest documented local preview verification includes successful backend tests plus PostgreSQL/pgvector integration (`47414037396`), frontend build (`47412600430`), local Compose black-box smoke test (`47414037507`), and production Compose configuration plus both application image builds and backup-script syntax validation (`47414430772`). Run IDs, commit SHAs, corrected smoke-test findings and the remaining deployment blockers are recorded in `docs/RELEASE_READINESS.md`. These results establish a locally tested preview, not a production release.

### Compose database and document-volume alignment (M9.5)

Both Compose profiles now use the pgvector-enabled PostgreSQL 16 image required by the database migrations. The production profile mounts a shared persistent knowledge-document volume into both the API and ingestion worker and sets the local RAG provider/storage path explicitly; the production deployment guide also calls out that this volume must be backed up separately from PostgreSQL. CI validates the production Compose configuration and builds both application images. The disposable local stack smoke test exposed and helped correct the missing pgvector dependency and an inaccurate PostgreSQL insert row count; its final successful run is still required before the checklist can be closed.

### Persistent knowledge-volume backup helper (M9.8)

`scripts/backup-knowledge-volume.sh` archives the production knowledge-document volume through the running API container's mount and writes a SHA-256 checksum. It is a local archive helper only: it does not encrypt, transfer, schedule, or restore backups. Production still requires encrypted off-host storage and a successful restore drill, which remain release blockers.

### Local document storage security regression checks (M7.29)

The backend test suite now checks that stored filenames are replaced with content-hash filenames under a factory-specific directory, and that path resolution rejects files outside the configured knowledge root and symlinks that escape that root. A deletion regression confirms an outside file is not removed when an invalid storage path is supplied. These tests cover path-containment behavior in the local storage helper; they are not a full production security audit. Real deployments still require least-privilege filesystem permissions, encrypted and off-host backups, host hardening, secret management, rate limiting, and operational monitoring.

### Original manual integrity verification (M7.24)

Before serving an authenticated original-manual download, the API streams the stored file through SHA-256 and compares the result with the hash recorded at ingestion. If the file is missing, the existing not-found response is returned; if its contents no longer match, the API refuses the download with HTTP 409 and writes a factory-scoped `knowledge_document.integrity_check_failed` audit event containing the expected and observed hashes. The check uses bounded 1 MiB reads rather than loading the entire file into memory. This detects accidental or unauthorized changes to the local stored copy; it does not prove that the uploaded source was authentic, protect against a privileged attacker changing both the file and database, or replace encrypted, access-controlled backups and storage permissions.
### Retention and controlled manual purge (M7.23)

Permanent deletion is restricted to factory administrators and only applies to a **non-current** document version whose lifecycle state is `archived` or `superseded`. Current manuals and pending-review uploads cannot be purged through this endpoint. To retire a current manual, an administrator archives it and a replacement revision must finish ingestion first; the previous revision then becomes superseded and can be purged from its version history. The UI asks for confirmation and identifies the affected revision. Document chunks and the locally stored original are removed, while a factory audit event (`knowledge_document.purged`) retains the actor, document/version identifiers, filename, title, and content hash. The audit event does not retain the document contents. This is a basic controlled-purge safeguard, not a configurable legal retention schedule, immutable/WORM audit store, or backup-retention policy. Keep independent backups according to factory and legal requirements.
### Review accountability in version history (M7.22)

Expanding a manual's version history now shows the reviewer identity (name, or email when a name is unavailable), review timestamp, lifecycle decision, and optional review note for each revision. The version-history API joins reviewer records only within the document's existing factory-scoped version series. If a reviewer account is later deleted, its foreign key is cleared and the UI labels the reviewer as a former user. Review actions also continue to create factory audit-log events. This is an accountability aid, not a substitute for a formal controlled-document system or independent verification of OEM authenticity and technical correctness.
