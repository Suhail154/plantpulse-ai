from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.config import settings
from app.routers.equipment import router as equipment_router
from app.routers.telemetry import router as telemetry_router
from app.routers.gateways import router as gateways_router
from app.routers.anomalies import router as anomalies_router
from app.routers.knowledge import router as knowledge_router
from app.routers.auth import router as auth_router
from app.routers.audit import router as audit_router
from app.routers.devices import router as devices_router
from app.routers.work_orders import router as work_orders_router
from app.routers.downtime import router as downtime_router
from app.routers.analytics import router as analytics_router
from app.routers.notifications import router as notifications_router
from app.routers.parts_labor import router as parts_labor_router
from app.routers.purchasing import router as purchasing_router
from app.routers.factory_settings import router as factory_settings_router
from app.routers.sla import router as sla_router
from app.routers.preventive import router as preventive_router

if settings.app_env == "production" and (
    len(settings.jwt_secret_key) < 32
    or settings.jwt_secret_key in {
        "development-only-change-this-secret-before-deploying",
        "replace-with-a-long-random-secret",
    }
):
    raise RuntimeError("JWT_SECRET_KEY must be set to a unique secret in production.")

app = FastAPI(\n    title=settings.app_name,\n    version="1.0.0",\n    docs_url=None if settings.app_env == "production" else "/docs",\n    redoc_url=None if settings.app_env == "production" else "/redoc",\n    openapi_url=None if settings.app_env == "production" else "/openapi.json",\n)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)

@app.get("/health", tags=["system"])
def health():
    return {"status": "ok", "service": "plantpulse-api", "version": "1.0.0"}

app.include_router(equipment_router, prefix=settings.api_v1_prefix)
app.include_router(telemetry_router, prefix=settings.api_v1_prefix)
app.include_router(gateways_router, prefix=settings.api_v1_prefix)
app.include_router(anomalies_router, prefix=settings.api_v1_prefix)
app.include_router(knowledge_router, prefix=settings.api_v1_prefix)
app.include_router(auth_router, prefix=settings.api_v1_prefix)
app.include_router(audit_router, prefix=settings.api_v1_prefix)
app.include_router(devices_router, prefix=settings.api_v1_prefix)
app.include_router(sla_router, prefix=settings.api_v1_prefix)
app.include_router(preventive_router, prefix=settings.api_v1_prefix)
app.include_router(work_orders_router, prefix=settings.api_v1_prefix)
app.include_router(downtime_router, prefix=settings.api_v1_prefix)
app.include_router(analytics_router, prefix=settings.api_v1_prefix)
app.include_router(notifications_router, prefix=settings.api_v1_prefix)
app.include_router(parts_labor_router, prefix=settings.api_v1_prefix)
app.include_router(purchasing_router, prefix=settings.api_v1_prefix)
app.include_router(factory_settings_router, prefix=settings.api_v1_prefix)
