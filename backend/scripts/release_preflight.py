"""Non-destructive release preflight checks for local and production deployments.

This script validates configuration only. It never creates cloud resources,
connects to external services, or prints secret values.
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
from typing import Mapping


ROOT = Path(__file__).resolve().parents[2]
PLACEHOLDER_SECRETS = {
    "",
    "development-only-change-this-secret-before-deploying",
    "replace-with-a-long-random-secret",
}


def check_local(root: Path) -> tuple[list[str], list[str]]:
    required = [
        root / "docker-compose.yml",
        root / "backend" / "Dockerfile",
        root / "frontend" / "package.json",
        root / "backend" / "migrations",
        root / ".env.example",
    ]
    errors = [f"Missing required local project path: {item.relative_to(root)}" for item in required if not item.exists()]
    warnings = [
        "Local mode is for development/demo only; do not expose its default credentials or anonymous MQTT broker to a network.",
        "Use synthetic telemetry until a factory-approved data source is configured.",
    ]
    return errors, warnings


def check_production(env: Mapping[str, str], root: Path) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []

    if env.get("APP_ENV", "").lower() != "production":
        errors.append("APP_ENV must be set to production.")
    secret = env.get("JWT_SECRET_KEY", "")
    if len(secret) < 32 or secret in PLACEHOLDER_SECRETS:
        errors.append("JWT_SECRET_KEY must be a unique secret with at least 32 characters.")
    database_url = env.get("DATABASE_URL", "")
    if not database_url.startswith(("postgresql://", "postgresql+psycopg://")):
        errors.append("DATABASE_URL must use PostgreSQL for this production baseline.")
    origins = [value.strip() for value in env.get("CORS_ORIGINS", "").split(",") if value.strip()]
    if not origins or "*" in origins:
        errors.append("CORS_ORIGINS must contain explicit trusted origins; wildcard is not allowed.")
    elif any("localhost" in value or "127.0.0.1" in value for value in origins):
        errors.append("Production CORS_ORIGINS must not contain localhost origins.")

    provider = env.get("RAG_PROVIDER", "local").lower()
    if provider not in {"local", "openai"}:
        errors.append("RAG_PROVIDER must be local or openai.")
    if provider == "openai" and not env.get("OPENAI_API_KEY"):
        errors.append("OPENAI_API_KEY is required when RAG_PROVIDER=openai.")

    mqtt_host = env.get("MQTT_HOST", "localhost").lower()
    local_mqtt_hosts = {"localhost", "127.0.0.1", "::1", "mosquitto"}
    if mqtt_host not in local_mqtt_hosts and env.get("MQTT_TLS_ENABLED", "").lower() != "true":
        errors.append("MQTT_TLS_ENABLED=true is required for a non-local MQTT host.")

    storage_value = env.get("RAG_STORAGE_DIR", "")
    if not storage_value:
        errors.append("RAG_STORAGE_DIR must be explicitly configured for production.")
    else:
        storage = Path(storage_value).expanduser()
        if not storage.is_absolute():
            errors.append("RAG_STORAGE_DIR must be an absolute path in production.")
        elif not storage.is_dir():
            errors.append("RAG_STORAGE_DIR must already exist and be mounted before deployment.")
        elif not os.access(storage, os.R_OK | os.W_OK):
            errors.append("RAG_STORAGE_DIR must be readable and writable by the application user.")

    warnings.extend([
        "This is a configuration preflight, not a penetration test or compliance certification.",
        "Verify TLS certificates, encrypted off-host backups, restore drills, monitoring, alerting, secret rotation, rate limits, and a tested rollback before go-live.",
        "Validate read-only OPC UA node permissions with the factory controls owner before connecting to live equipment.",
    ])
    return errors, warnings


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("local", "production"), default="local")
    args = parser.parse_args()

    if args.mode == "local":
        errors, warnings = check_local(ROOT)
    else:
        errors, warnings = check_production(os.environ, ROOT)

    print(f"PlantPulse AI release preflight ({args.mode})")
    for warning in warnings:
        print(f"WARNING: {warning}")
    for error in errors:
        print(f"BLOCKER: {error}")
    if errors:
        print(f"Result: BLOCKED ({len(errors)} blocker(s))")
        return 1
    print("Result: configuration checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
