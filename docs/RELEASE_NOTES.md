# PlantPulse AI — local preview release notes

**Release label:** `0.1.0-local-preview`  
**Release type:** Development preview; not production approved  
**Deployment model validated by repository CI:** Local Docker Compose configuration/build checks and disposable CI smoke-test workflow  
**External services:** No paid cloud resources or paid AI APIs are required for the default local path

## Included capabilities

- Motor and pump equipment registry, sensor definitions, CSV/MQTT telemetry ingestion and optional read-only OPC UA gateway.
- Explainable robust-statistics anomaly screening with human acknowledgement and triage.
- Work orders, maintenance checklists, downtime, SLA workflows, preventive maintenance and spare-parts tracking.
- Factory-scoped accounts, role checks, audit events and notifications.
- Local knowledge-document storage, PDF/text extraction, optional local OCR, document versioning and human approval lifecycle.
- Offline lexical RAG retrieval with source excerpts, page/revision citations, equipment scoping, retrieval evaluation fixtures and discrepancy warnings.
- Equipment maintenance context joining latest readings, unresolved alerts, recent work orders and approved manuals.
- Local synthetic factory simulator, local readiness endpoint, release preflight and CI smoke-test tooling.

## Verification evidence

The repository includes independent GitHub Actions workflows for backend tests, PostgreSQL/pgvector integration, frontend build, production Compose configuration/build, and local Compose smoke testing. Treat each workflow as verified only when its latest relevant run has completed successfully on the candidate commit. Record run IDs and commit SHA in the release evidence.

## Known limitations

- Local RAG is lexical retrieval and excerpt presentation; it is not semantic understanding or an autonomous diagnostic model.
- Synthetic evaluation fixtures do not establish industrial diagnostic accuracy.
- Anomaly events are statistical signals, not confirmed failures or guaranteed remaining-useful-life predictions.
- Source authority classifications are human-entered metadata, not proof of authenticity or correctness.
- Real OEM manuals, labelled operating/failure data, factory network access, live OPC UA/MQTT devices and OT acceptance have not been validated by this preview.
- The production Compose profile is a single-host baseline. High availability, managed secrets, automated certificate renewal, scheduled off-host backups, point-in-time recovery, centralized monitoring, rate limiting and disaster recovery orchestration remain deployment responsibilities.
- No live cloud environment, public domain, production TLS certificates, secret manager or off-host backup has been provisioned or tested.

## Upgrade and go-live rule

Do not treat this preview as production-ready. Follow [RELEASE_READINESS.md](RELEASE_READINESS.md), close the deployment and factory-acceptance blockers, run the production preflight and smoke/restore tests in the target environment, and obtain written approval from the product, security, infrastructure and factory OT/maintenance owners before go-live.
