from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "PlantPulse AI"
    jwt_secret_key: str = "development-only-change-this-secret-before-deploying"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 60
    device_credential_ttl_days: int = 365
    app_env: str = "development"
    api_v1_prefix: str = "/api/v1"
    database_url: str = "postgresql+psycopg://plantpulse:plantpulse_dev_password@localhost:5432/plantpulse"
    cors_origins: str = "http://localhost:5173"
    mqtt_host: str = "localhost"
    mqtt_port: int = 1883
    mqtt_topic: str = "plantpulse/v1/+/telemetry"
    mqtt_client_id: str = "plantpulse-telemetry-ingestor"
    mqtt_keepalive: int = 60
    mqtt_username: str | None = None
    mqtt_password: str | None = None
    mqtt_tls_enabled: bool = False
    mqtt_tls_ca_cert: str | None = None
    mqtt_tls_ca_pem: str | None = None
    mqtt_tls_certfile: str | None = None
    mqtt_tls_keyfile: str | None = None
    opcua_enabled: bool = False
    opcua_endpoint_url: str | None = None
    opcua_gateway_id: str = "plant-gateway-01"
    opcua_factory_id: str | None = None
    opcua_nodes_json: str = "[]"
    opcua_poll_interval_seconds: float = 5.0
    opcua_security_string: str | None = None
    opcua_username: str | None = None
    opcua_password: str | None = None
    opcua_timeout_seconds: float = 10.0
    openai_api_key: str | None = None
    rag_provider: str = "local"
    rag_embedding_model: str = "text-embedding-3-small"
    rag_chat_model: str = "gpt-4o-mini"
    rag_top_k: int = 5
    rag_min_similarity: float = 0.25
    rag_max_upload_mb: int = 20
    rag_storage_dir: str = "./data/knowledge"
    rag_worker_poll_seconds: float = 2.0
    rag_worker_max_attempts: int = 3
    overdue_worker_poll_seconds: float = 60.0
    preventive_worker_poll_seconds: float = 60.0
    email_delivery_enabled: bool = False
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_username: str | None = None
    smtp_password: str | None = None
    smtp_from_email: str | None = None
    smtp_starttls: bool = True
    email_worker_poll_seconds: float = 15.0
    email_max_attempts: int = 5
    rag_ocr_enabled: bool = True
    rag_ocr_max_pages: int = 50
    rag_ocr_min_text_chars: int = 40
    rag_ocr_dpi: int = 180
    rag_ocr_language: str = "eng"
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @property
    def allowed_origins(self) -> list[str]:
        return [item.strip() for item in self.cors_origins.split(",") if item.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
