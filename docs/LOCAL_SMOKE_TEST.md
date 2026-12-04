# Local release-candidate smoke test

Run this checklist against a disposable local development stack. It uses local Docker services and synthetic data only. Do not point the simulator at live factory equipment.

## 1. Start and inspect the stack

From the repository root:

\`\`\`bash
cp .env.example .env
docker compose config --quiet
docker compose up --build -d
docker compose ps
docker compose logs --tail=100 api
\`\`\`

Wait until the API container is healthy. Then:

\`\`\`bash
curl --fail http://localhost:8000/health
curl --fail http://localhost:8000/ready
\`\`\`

Expected: \`/health\` returns process liveness; \`/ready\` returns HTTP 200 with database and document storage both marked \`ready\`. If readiness returns 503, inspect the dependency status and container logs before proceeding.

## 2. Check the application UI and authentication

1. Open http://localhost:5173.
2. Register a disposable local factory administrator account.
3. Sign in and confirm the equipment, alerts, work orders, knowledge and analytics areas load.
4. Create one synthetic electric motor and register temperature and vibration sensors with their units.

Do not reuse real factory credentials in a local demo.

## 3. Verify telemetry and maintenance context

1. Upload a small CSV using the documented telemetry columns: \`event_id,sensor_code,timestamp,value,unit\`.
2. Confirm the accepted/duplicate/rejected row counts match the fixture.
3. Open the equipment detail page and confirm latest readings, timestamp and source are shown.
4. Confirm a registered sensor with no readings is shown as having no reading, not as zero.
5. Create a work order and confirm its priority, status and due date appear in equipment context.
6. If a synthetic anomaly exists, confirm its severity and human triage note are displayed as an alert, not as a confirmed failure.

## 4. Verify the local knowledge workflow

1. Upload a synthetic TXT or Markdown maintenance fixture.
2. Confirm ingestion completes and the document appears as pending review.
3. Ask a question while it is pending and confirm standard retrieval does not use it.
4. Approve it as the factory administrator.
5. Ask a matching equipment-scoped question and verify citations include document revision and page/source metadata.
6. Download the original manual from the equipment context or knowledge library; confirm the integrity check permits the unchanged file.
7. Upload a new revision and confirm it is not used by standard retrieval until approved.

Use only synthetic or approved test manuals. A citation is traceability, not proof that the maintenance instruction is correct.

## 5. Check workers and logs

\`\`\`bash
docker compose logs --tail=100 telemetry-ingestor
docker compose logs --tail=100 knowledge-ingestion-worker
docker compose logs --tail=100 preventive-maintenance-worker
docker compose logs --tail=100 overdue-work-order-worker
docker compose logs --tail=100 sla-worker
docker compose logs --tail=100 email-delivery-worker
\`\`\`

Email delivery is optional and remains disabled unless explicitly configured. Check that disabled optional integrations do not block local core workflows.

## 6. Stop and preserve test evidence

\`\`\`bash
docker compose ps
docker compose down
\`\`\`

Do not use \`docker compose down -v\` unless you intentionally want to delete the local database, MQTT persistence and knowledge-document volume.

Record the Git commit, CI run URLs, smoke-test date, test account role, and any failures in the release evidence log. A local smoke test is not a production acceptance test and does not validate industrial accuracy, security, backup recovery, or live OT integration.
