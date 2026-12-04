from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    app_name: str = "PlantPulse AI"
    app_env: str = "development"
    api_v1_prefix: str = "/api/v1"
    database_url: str = "postgresql+psycopg://plantpulse:plantpulse_dev_password@localhost:5432/plantpulse"
    cors_origins: str = "http://localhost:5173"
    mqtt_host: str = "localhost"
    mqtt_port: int = 1883
    mqtt_topic: str = "plantpulse/v1/+/telemetry"
    mqtt_client_id: str = "plantpulse-telemetry-ingestor"
    mqtt_keepalive: int = 60
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @property
    def allowed_origins(self) -> list[str]:
        return [item.strip() for item in self.cors_origins.split(",") if item.strip()]

@lru_cache
def get_settings() -> Settings:
    return Settings()

settings = get_settings()
