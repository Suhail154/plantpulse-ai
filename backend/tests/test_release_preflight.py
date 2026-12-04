from pathlib import Path

from scripts.release_preflight import check_local, check_production


def test_local_preflight_checks_required_project_paths(tmp_path):
    for relative in (
        "docker-compose.yml",
        "backend/Dockerfile",
        "frontend/package.json",
        "backend/migrations",
        ".env.example",
    ):
        path = tmp_path / relative
        if relative.endswith("migrations"):
            path.mkdir(parents=True)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("fixture", encoding="utf-8")

    errors, warnings = check_local(tmp_path)
    assert errors == []
    assert any("development/demo only" in warning for warning in warnings)


def test_production_preflight_accepts_explicit_secure_baseline(tmp_path):
    storage = tmp_path / "knowledge"
    storage.mkdir()
    env = {
        "APP_ENV": "production",
        "JWT_SECRET_KEY": "a-unique-test-secret-with-more-than-32-characters",
        "DATABASE_URL": "postgresql+psycopg://app:secret@db.example:5432/plantpulse",
        "CORS_ORIGINS": "https://plantpulse.example",
        "RAG_PROVIDER": "local",
        "MQTT_HOST": "mosquitto",
        "RAG_STORAGE_DIR": str(storage),
    }

    errors, warnings = check_production(env, tmp_path)
    assert errors == []
    assert any("not a penetration test" in warning for warning in warnings)


def test_production_preflight_rejects_placeholder_secrets_and_insecure_defaults(tmp_path):
    env = {
        "APP_ENV": "development",
        "JWT_SECRET_KEY": "development-only-change-this-secret-before-deploying",
        "DATABASE_URL": "sqlite:///./plantpulse.db",
        "CORS_ORIGINS": "*",
        "RAG_PROVIDER": "openai",
        "MQTT_HOST": "broker.example",
        "MQTT_TLS_ENABLED": "false",
        "RAG_STORAGE_DIR": "relative/knowledge",
    }

    errors, _ = check_production(env, tmp_path)
    assert len(errors) >= 7
    assert any("JWT_SECRET_KEY" in error for error in errors)
    assert any("PostgreSQL" in error for error in errors)
    assert any("CORS_ORIGINS" in error for error in errors)
    assert any("OPENAI_API_KEY" in error for error in errors)
    assert any("MQTT_TLS_ENABLED" in error for error in errors)
