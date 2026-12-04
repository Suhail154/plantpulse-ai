# PlantPulse AI release-readiness checklist

**Current release state: NOT APPROVED FOR PRODUCTION**

This checklist distinguishes code-level checks from tasks that require an actual deployment owner, factory environment, security review, and operational evidence. The repository is being developed and tested with free/local resources. No paid cloud infrastructure or live factory equipment has been provisioned as part of this work.

## 1. Repository and automated checks

- [x] Backend unit/API test workflow exists.
- [x] PostgreSQL/pgvector integration workflow exists.
- [x] Frontend TypeScript/Vite build workflow exists.
- [x] Local synthetic factory simulator and demo workflow exist.
- [x] Local knowledge-document storage has path-containment regression tests.
- [x] Original document downloads verify SHA-256 against the ingestion hash.
- [x] Knowledge lifecycle has approval, revision, archive, supersede and controlled purge paths.
- [x] Equipment context is factory-scoped and read-only.
- [x] Local dependency readiness endpoint checks database and document storage.
- [x] Non-destructive release configuration preflight script exists.
- [x] Backend CI runs the local release preflight before the test suite.
- [x] Docker Compose API health checks use dependency readiness (database and document storage), not only process liveness.
- [x] Production Compose mounts a shared persistent knowledge-document volume into the API and ingestion worker.
- [x] A helper archives the production knowledge volume and writes a SHA-256 checksum.
- [x] Automated disposable restore checks verify a synthetic PostgreSQL/pgvector backup and a synthetic knowledge-volume archive/restore in CI.
- [ ] Validate a complete application restore on a separate test deployment and move real backups off-host encrypted.
- [x] Both local and production PostgreSQL services use a pgvector-enabled PostgreSQL 16 image.
- [x] Disposable local Compose smoke-test workflow and black-box API test script exist.
- [x] Free scheduled Python and frontend dependency audits are configured; weekly Dependabot updates cover pip, npm and GitHub Actions.
- [x] Latest dependency audit passed after upgrading FastAPI and cryptography constraints (workflow run `47415249365`).
- [x] Local preview release notes document included capabilities and limitations.
- [x] Release-candidate verification evidence recorded: backend + PostgreSQL/pgvector run `47414037396`; frontend build run `47412600430`; production Compose config/build run `47413856360`; local Compose smoke run `47414037507`.
- [x] Local Compose smoke test passed: GitHub Actions run `47414037507` on commit `b93e7bcaebc34d5ddfffbbd0339374614f469629`.
- [x] Release-candidate CI evidence recorded below; backend, PostgreSQL/pgvector, frontend build, local Compose smoke, production Compose validation and both production image builds passed on the latest relevant code/config commits.
- [ ] Run the production Docker Compose configuration validation on the target host (CI validates the checked-in config; no target host is provisioned).

## CI evidence for local preview candidate

| Workflow | Run ID | Result | Commit |
|---|---:|---|---|
| Backend tests + PostgreSQL/pgvector integration | `47414037396` | Passed | `b93e7bcaebc34d5ddfffbbd0339374614f469629` |
| Frontend TypeScript/Vite build | `47412600430` | Passed | `14fdd83411304d8102463c6c54ee82b5cb012b9a` |
| Local Compose black-box smoke test | `47414037507` | Passed | `b93e7bcaebc34d5ddfffbbd0339374614f469629` |
| Production Compose config, backup-script syntax and backend/frontend image builds | `47414430772` | Passed | `63ad9cbc4776d5ac6d0e413aee87bda82bc9b4e4` |

| Backend tests + PostgreSQL/pgvector integration (post-dependency updates) | `47425940273` | Passed | `eeffc210dad720cb1b9e29563ae5d13ac5f2c973` |
| Local Compose black-box smoke test (post-dependency updates) | `47425940294` | Passed | `eeffc210dad720cb1b9e29563ae5d13ac5f2c973` |
| Dependency security audit (post-dependency updates) | `47425940312` | Passed | `eeffc210dad720cb1b9e29563ae5d13ac5f2c973` |
| Secret scanning (post-dependency updates) | `47425940307` | Passed | `eeffc210dad720cb1b9e29563ae5d13ac5f2c973` |
| Production Compose validation, disposable restore checks and backend/frontend image builds | `47424844556` | Passed | `2e410caad054e04f06fa22fd20d445f7e771d889` |

Earlier local Compose smoke attempts exposed two defects (the plain PostgreSQL image lacked pgvector, and PostgreSQL insert rowcount was not reliable). Both were corrected; the successful smoke run above exercised API readiness, registration, equipment/sensor creation, CSV ingestion, work-order creation and equipment-context retrieval using synthetic records. This is CI evidence for a local preview, not a production deployment or factory acceptance.

## 2. Security and identity — deployment blockers

Automated dependency audits are an early-warning control, not a substitute for a full security assessment. The audit workflow runs `pip-audit` against backend runtime requirements and `npm audit --audit-level=high` against a generated frontend lockfile. Dependabot checks pip, npm and GitHub Actions weekly. Review and test every proposed update before merging; do not auto-deploy dependency updates.

- [ ] Independent security review of authentication, authorization, tenant isolation and audit logging.
- [ ] Decide and implement refresh-token/session revocation and password-reset policies if required by the deployment.
- [x] Add production reverse-proxy rate limits for login and first-factory registration; Nginx image build validates configuration syntax. Runtime 429 behavior and upload throttling still require target-host verification.
- [ ] Review CORS, TLS termination, secure headers, cookie/token handling and WebSocket authorization.
- [ ] Generate unique secrets; store them outside Git in a protected secret manager or host secret store.
- [ ] Verify role permissions with separate factory-admin, engineer, technician and read-only accounts.
- [ ] Review audit-log retention, access, export and tamper-resistance requirements.
- [ ] Perform dependency/container vulnerability review and pin approved image digests.

## 3. Infrastructure and recovery — deployment blockers

- [ ] Select and provision a target host using an approved budget and owner.
- [ ] Configure DNS, trusted HTTPS certificate and certificate renewal.
- [ ] Configure MQTT TLS, password database, per-device ACLs and firewall/VPN boundaries.
- [ ] Confirm PostgreSQL persistence, disk encryption, capacity monitoring and access restrictions.
- [ ] Configure encrypted off-host backups for PostgreSQL, uploaded manuals, MQTT persistence and required secrets/configuration.
- [ ] Define RPO/RTO and demonstrate a restore drill on a separate environment.
- [ ] Configure centralized logs, metrics, alert routing and incident ownership.
- [ ] Verify reboot recovery, worker restart, broker reconnect and edge spool replay.
- [ ] Test a documented rollback and database migration recovery plan.

## 4. Factory acceptance and industrial validation — deployment blockers

- [ ] Obtain written OT/security approval for the network path and read-only integration.
- [ ] Validate OPC UA certificates, read-only permissions, node mappings, sampling rates and failure behavior with the plant owner.
- [ ] Validate MQTT device identity, credential rotation/revocation and replay handling using approved test devices.
- [ ] Obtain manufacturer/site-approved manuals and confirm revision provenance with the equipment owner.
- [ ] Build a labelled, representative telemetry dataset covering normal operation, known faults and operating regimes.
- [ ] Have qualified maintenance personnel review anomaly thresholds, false positives, missed events and alert usefulness.
- [ ] Define escalation, work-order ownership, human approval and safe fallback procedures.
- [ ] Confirm the application never writes to PLCs, controllers, interlocks or machine operating setpoints.
- [ ] Complete privacy, data residency, retention and regulatory review.

## 5. Go-live decision

Production approval requires all applicable blockers above to be closed with evidence and sign-off from the product owner, security owner, infrastructure owner and factory OT/maintenance owner. A passing CI workflow or preflight script is not production approval.

## 6. Current honest limitations

- The local RAG provider is lexical retrieval and excerpt presentation, not a validated semantic diagnostic model.
- Synthetic benchmark scores do not establish industrial accuracy.
- Anomaly events are statistical signals, not confirmed equipment failures or guaranteed remaining-useful-life estimates.
- Source authority labels are human-entered review metadata, not proof of authenticity or correctness.
- No real plant integration, live OEM corpus, production host, domain, TLS certificate, secrets manager or off-host backup has been validated here.
- The single-host Compose profile is a deployment baseline, not high availability or disaster recovery.
